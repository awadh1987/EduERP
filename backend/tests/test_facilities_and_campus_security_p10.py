"""Real PostgreSQL Integration Tests: Platform Refinement Phase P10 (ZERO Mocks).

Verifies end-to-end against isolated live PostgreSQL databases (Control Plane `0014` +
isolated University `msu` & K-12/KG `alwaha` Tenant DBs at rev `0039_facilities_and_campus_security`):
  1. Tenant migration head `0039_facilities_and_campus_security` and table count parity
     (215+ domain tables each) + Buildings, Halls/Classrooms, and Gates CRUD linked to `org_units`
     + strict cross-tenant isolation (`msu` vs `alwaha`).
  2. Cryptographic anti-forgery QR badges (`eduerp-pass://v1/{slug}/{subject_type}/{id}?exp=...&sig=...`):
     forged/tampered signature, expired token, and cross-tenant token all rejected with
     `DENIED_INVALID_SIGNATURE`.
  3. University `EXAM_HALL_CHECKPOINT` & `RESTRICTED_DOOR` rules:
     - Denies student with overdue unpaid tuition invoice (`DENIED_FINANCIAL_HOLD`).
     - Denies student with >= 25% absence deprivation (`DENIED_DEPRIVED_DN`).
     - Denies cleared student at wrong exam hall (`DENIED_WRONG_EXAM_HALL`).
     - Denies student at `CONTROL_ROOM` / `RESTRICTED_DOOR` (`DENIED_STAFF_ONLY`) and grants staff (`GRANTED`).
     - Grants cleared student at assigned exam hall (`GRANTED`) + renders WeasyPrint QR badge PDF (`%PDF`).
  4. K-12 & Kindergarten/Nursery rules:
     - K-12 early-exit attempt during school hours denied without `EARLY_EXIT` pass (`DENIED_NO_EARLY_EXIT_PASS`)
       and granted once digital `EARLY_EXIT` pass is issued (`GRANTED`).
     - Kindergarten safe-pickup gate denied without whitelisted escort (`DENIED_UNAUTHORIZED_ESCORT`)
       and granted with authorized escort QR token and hashed pickup PIN (`GRANTED`).
  5. Offline-idempotent replay (`client_event_uuid`) creates exactly 1 `security_gate_logs` row,
     returns `idempotent_replay=True`, plus offline-clearance-manifest, visitor check-in/out + PDF badge,
     live campus occupancy muster, and security incident resolution.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import psycopg2
from httpx import ASGITransport, AsyncClient
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

_ENV_FILE = BACKEND_ROOT / ".env"
if _ENV_FILE.exists():
    for _raw in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        _line = _raw.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

os.environ.setdefault("BASE_DOMAIN", "edu-ye.online")

import app.core.billing_gate as billing_gate_mod
import app.core.tenancy as tenancy_mod
import app.modules.governance.tenant_settings_router as gov_router_mod
from app.core.security import create_access_token, hash_password
from app.core.tenancy import dispose_all_engines, encrypt_secret, invalidate_tenant_cache
from app.main import app
from app.modules.facilities_security.facilities_security_router import sign_campus_qr_token
from seed_tenant import seed_tenant_database


def _pg_connect_params(db_name: str = "postgres") -> dict[str, object]:
    u = make_url(os.environ["POSTGRES_ADMIN_URL"])
    return {
        "host": u.host or "127.0.0.1",
        "port": u.port or 5432,
        "user": u.username,
        "password": u.password,
        "dbname": db_name,
    }


def _db_url_for(db_name: str, driver: str = "postgresql+asyncpg") -> str:
    u = make_url(os.environ["POSTGRES_ADMIN_URL"])
    return u.set(drivername=driver, database=db_name).render_as_string(hide_password=False)


def _create_temp_db(db_name: str) -> None:
    conn = psycopg2.connect(**_pg_connect_params("postgres"))
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    try:
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        conn.close()


def _drop_temp_db(db_name: str) -> None:
    conn = psycopg2.connect(**_pg_connect_params("postgres"))
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = %s AND pid <> pg_backend_pid()
                """,
                (db_name,),
            )
            cur.execute(f'DROP DATABASE IF EXISTS "{db_name}"')
    finally:
        conn.close()


def _run_alembic_control_head(db_name: str) -> None:
    env = os.environ.copy()
    env["CONTROL_DATABASE_URL"] = _db_url_for(db_name, driver="postgresql+psycopg2")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(BACKEND_ROOT / "alembic_control.ini"), "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"alembic_control failed:\n{proc.stdout}\n{proc.stderr}")


def _run_alembic_tenant_head(db_name: str) -> None:
    env = os.environ.copy()
    env["TENANT_DATABASE_URL"] = _db_url_for(db_name, driver="postgresql+asyncpg")
    env["TENANT_DB_SSL_MODE"] = "disable"
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(BACKEND_ROOT / "alembic_tenant.ini"), "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"alembic_tenant failed:\n{proc.stdout}\n{proc.stderr}")


class TestFacilitiesAndCampusSecurityP10(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p10_ctrl_{self.suffix}"
        self.msu_db = f"test_p10_msu_{self.suffix}"
        self.alwaha_db = f"test_p10_alwaha_{self.suffix}"
        self.msu_slug = f"msu-p10-{self.suffix}"
        self.alwaha_slug = f"alwaha-p10-{self.suffix}"

        for dbn in (self.ctrl_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University P10",
            name_ar="الجامعة التخصصية الحديثة P10",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            name_en="Al-Waha International School P10",
            name_ar="مدارس الواحة الدولية P10",
            institution_type="K12_SCHOOL",
            institution_sector="PRIVATE",
            tenant_slug=self.alwaha_slug,
        )

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)

        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_billing_ctrl_sm = billing_gate_mod.ControlSessionLocal
        self._orig_gov_ctrl_sm = gov_router_mod.ControlSessionLocal

        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        gov_router_mod.ControlSessionLocal = self.test_ctrl_sm

        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(u.password or "")

        async with self.test_ctrl_sm() as cdb:
            self.msu_tid = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar, institution_type, institution_sector,
                            db_host, db_port, db_name, db_user, db_password_encrypted,
                            db_ssl_mode, status, default_locale, currency_code, schema_version
                        )
                        VALUES (
                            :slug, 'Modern Specialized University P10', 'الجامعة التخصصية الحديثة P10',
                            'COLLEGE_UNIVERSITY', 'PRIVATE',
                            :host, :port, :db_name, :db_user, :pwd,
                            'disable', 'ACTIVE', 'ar', 'YER', '0044_fixed_assets_custody_store_and_qr_maintenance'
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": self.msu_slug,
                        "host": u.host or "127.0.0.1",
                        "port": u.port or 5432,
                        "db_name": self.msu_db,
                        "db_user": u.username,
                        "pwd": enc_pwd,
                    },
                )
            ).scalar_one()

            self.alwaha_tid = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar, institution_type, institution_sector,
                            db_host, db_port, db_name, db_user, db_password_encrypted,
                            db_ssl_mode, status, default_locale, currency_code, schema_version
                        )
                        VALUES (
                            :slug, 'Al-Waha International School P10', 'مدارس الواحة الدولية P10',
                            'K12_SCHOOL', 'PRIVATE',
                            :host, :port, :db_name, :db_user, :pwd,
                            'disable', 'ACTIVE', 'ar', 'YER', '0044_fixed_assets_custody_store_and_qr_maintenance'
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": self.alwaha_slug,
                        "host": u.host or "127.0.0.1",
                        "port": u.port or 5432,
                        "db_name": self.alwaha_db,
                        "db_user": u.username,
                        "pwd": enc_pwd,
                    },
                )
            ).scalar_one()
            await cdb.commit()

        self.msu_admin_uid, self.msu_token = await self._make_admin_user_and_token(
            self.msu_db, self.msu_tid, self.msu_slug
        )
        self.alwaha_admin_uid, self.alwaha_token = await self._make_admin_user_and_token(
            self.alwaha_db, self.alwaha_tid, self.alwaha_slug
        )

    async def _make_admin_user_and_token(
        self, db_name: str, tenant_id: str, slug: str
    ) -> tuple[str, str]:
        eng = create_async_engine(
            _db_url_for(db_name),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        try:
            async with eng.begin() as conn:
                uid = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES (:u, :e, :p, 'P10 Security Admin', 'مدير أمن الحرم P10', TRUE)
                            RETURNING id::text
                            """
                        ),
                        {
                            "u": f"p10admin_{self.suffix}",
                            "e": f"p10admin_{self.suffix}@{slug}.edu.ye",
                            "p": hash_password("P10StrongPass!2026"),
                        },
                    )
                ).scalar_one()
                has_ura = (
                    await conn.execute(text("SELECT to_regclass('public.user_role_assignments') IS NOT NULL"))
                ).scalar_one()
                role_code = "SUPER_ADMIN"
                if has_ura:
                    role_row = (
                        await conn.execute(
                            text(
                                "SELECT id, code FROM roles WHERE code IN ('SUPER_ADMIN', 'PRINCIPAL', 'SCHOOL_ADMIN') ORDER BY code ASC LIMIT 1"
                            )
                        )
                    ).mappings().first()
                    if role_row:
                        role_code = role_row["code"]
                        await conn.execute(
                            text(
                                "INSERT INTO user_role_assignments (user_id, role_id) VALUES (CAST(:uid AS uuid), :rid) ON CONFLICT DO NOTHING"
                            ),
                            {"uid": uid, "rid": role_row["id"]},
                        )
        finally:
            await eng.dispose()

        tok, _jti, _exp = create_access_token(
            tenant_id=tenant_id,
            user_id=uid,
            campus_ids=[],
            roles=[role_code],
            extra_claims={"tenant_slug": slug},
        )
        return uid, tok

    async def asyncTearDown(self) -> None:
        await invalidate_tenant_cache(self.msu_slug)
        await invalidate_tenant_cache(self.alwaha_slug)
        await dispose_all_engines()

        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm

        await self.test_ctrl_engine.dispose()
        for dbn in (self.msu_db, self.alwaha_db, self.ctrl_db):
            _drop_temp_db(dbn)

    async def _seed_student(
        self, db_name: str, admission_no: str, name_ar: str, name_en: str
    ) -> tuple[str, str, str]:
        eng = create_async_engine(
            _db_url_for(db_name),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        try:
            async with eng.begin() as conn:
                campus_id = (
                    await conn.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
                ).scalar_one()
                ay_id = (
                    await conn.execute(text("SELECT id::text FROM academic_years LIMIT 1"))
                ).scalar_one()
                sid = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO students (
                                admission_no, full_name_en, full_name_ar,
                                date_of_birth, gender, qr_badge_token, status
                            )
                            VALUES (:adm, :en, :ar, '2005-05-10', 'MALE', :qbt, 'ACTIVE')
                            RETURNING id::text
                            """
                        ),
                        {
                            "adm": admission_no,
                            "en": name_en,
                            "ar": name_ar,
                            "qbt": f"QBT-{admission_no}-{uuid4().hex[:6]}",
                        },
                    )
                ).scalar_one()
                return sid, campus_id, ay_id
        finally:
            await eng.dispose()

    async def test_phase_p10_full_facilities_and_campus_security_lifecycle(self) -> None:
        msu_headers = {
            "Host": f"{self.msu_slug}.edu-ye.online",
            "Authorization": f"Bearer {self.msu_token}",
        }
        alwaha_headers = {
            "Host": f"{self.alwaha_slug}.edu-ye.online",
            "Authorization": f"Bearer {self.alwaha_token}",
        }

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            # ------------------------------------------------------------------
            # 1. Schema Rev 0039 & Table Count Parity (215+ tables each)
            # ------------------------------------------------------------------
            r_msu_db = await client.get("/api/v1/tenant-settings/database-status", headers=msu_headers)
            r_alw_db = await client.get("/api/v1/tenant-settings/database-status", headers=alwaha_headers)
            self.assertEqual(r_msu_db.status_code, 200, r_msu_db.text)
            self.assertEqual(r_alw_db.status_code, 200, r_alw_db.text)
            self.assertEqual(r_msu_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_alw_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertGreaterEqual(r_msu_db.json()["table_count"], 215)
            self.assertEqual(r_msu_db.json()["table_count"], r_alw_db.json()["table_count"])

            # Sync org_units on MSU and Alwaha so buildings link to org_units
            await client.post("/api/v1/tenant-settings/org-tree/sync-defaults", headers=msu_headers)
            await client.post("/api/v1/tenant-settings/org-tree/sync-defaults", headers=alwaha_headers)

            r_msu_org = await client.get("/api/v1/tenant-settings/org-tree", headers=msu_headers)
            msu_org_id = r_msu_org.json()["flat_units"][0]["id"]

            # ------------------------------------------------------------------
            # 2. Buildings, Rooms & Gates CRUD + Strict Cross-Tenant Isolation
            # ------------------------------------------------------------------
            r_bld = await client.post(
                "/api/v1/facilities-security/buildings",
                headers=msu_headers,
                json={
                    "org_unit_id": msu_org_id,
                    "code": "BLD-ENG-P10",
                    "name_ar": "مبنى كلية الهندسة P10",
                    "name_en": "Engineering College Building P10",
                    "floors_count": 4,
                    "gender_policy": "COED",
                },
            )
            self.assertEqual(r_bld.status_code, 201, r_bld.text)
            bld_id = r_bld.json()["id"]

            # Create Exam Hall 101, Exam Hall 102, and Restricted Control Room
            r_exam101 = await client.post(
                "/api/v1/facilities-security/rooms",
                headers=msu_headers,
                json={
                    "building_id": bld_id,
                    "org_unit_id": msu_org_id,
                    "room_code": "EXAM-101",
                    "name_ar": "قاعة الاختبارات 101",
                    "name_en": "Exam Hall 101",
                    "room_type": "EXAM_HALL",
                    "floor_number": 1,
                    "seating_capacity": 100,
                    "exam_capacity": 50,
                    "equipment_tags": ["cctv", "ac"],
                    "access_level": "EXAM_PERMIT_ONLY",
                },
            )
            self.assertEqual(r_exam101.status_code, 201, r_exam101.text)
            exam101_id = r_exam101.json()["id"]

            r_exam102 = await client.post(
                "/api/v1/facilities-security/rooms",
                headers=msu_headers,
                json={
                    "building_id": bld_id,
                    "room_code": "EXAM-102",
                    "name_ar": "قاعة الاختبارات 102",
                    "name_en": "Exam Hall 102",
                    "room_type": "EXAM_HALL",
                    "floor_number": 1,
                    "seating_capacity": 80,
                    "exam_capacity": 40,
                    "access_level": "EXAM_PERMIT_ONLY",
                },
            )
            self.assertEqual(r_exam102.status_code, 201, r_exam102.text)
            exam102_id = r_exam102.json()["id"]

            r_ctrl_room = await client.post(
                "/api/v1/facilities-security/rooms",
                headers=msu_headers,
                json={
                    "building_id": bld_id,
                    "room_code": "CTRL-SEC-01",
                    "name_ar": "غرفة الكنترول السرية",
                    "name_en": "Restricted Control Room",
                    "room_type": "CONTROL_ROOM",
                    "floor_number": 3,
                    "seating_capacity": 10,
                    "exam_capacity": 0,
                    "access_level": "STAFF_RESTRICTED",
                },
            )
            self.assertEqual(r_ctrl_room.status_code, 201, r_ctrl_room.text)
            ctrl_room_id = r_ctrl_room.json()["id"]

            # Cross-tenant isolation: Alwaha must NOT see MSU's BLD-ENG-P10
            r_alw_blds = await client.get("/api/v1/facilities-security/buildings", headers=alwaha_headers)
            self.assertEqual(r_alw_blds.status_code, 200)
            self.assertNotIn("BLD-ENG-P10", {b["code"] for b in r_alw_blds.json()})

            # Create MSU Exam Hall 101 Checkpoint & Control Room Restricted Door
            r_exam_gate = await client.post(
                "/api/v1/facilities-security/gates",
                headers=msu_headers,
                json={
                    "building_id": bld_id,
                    "room_id": exam101_id,
                    "gate_code": "MSU-EXAM-101-P10",
                    "name_ar": "نقطة فحص قاعة الاختبار 101",
                    "name_en": "Exam Hall 101 Checkpoint",
                    "gate_type": "EXAM_HALL_CHECKPOINT",
                    "direction_mode": "ENTRY_ONLY",
                    "enforce_financial_clearance": True,
                    "enforce_deprivation_check": True,
                },
            )
            self.assertEqual(r_exam_gate.status_code, 201, r_exam_gate.text)
            exam_gate_id = r_exam_gate.json()["id"]

            r_ctrl_gate = await client.post(
                "/api/v1/facilities-security/gates",
                headers=msu_headers,
                json={
                    "building_id": bld_id,
                    "room_id": ctrl_room_id,
                    "gate_code": "MSU-CTRL-DOOR-P10",
                    "name_ar": "باب غرفة الكنترول",
                    "name_en": "Control Room Door",
                    "gate_type": "RESTRICTED_DOOR",
                    "direction_mode": "BIDIRECTIONAL",
                },
            )
            self.assertEqual(r_ctrl_gate.status_code, 201, r_ctrl_gate.text)
            ctrl_gate_id = r_ctrl_gate.json()["id"]

            # ------------------------------------------------------------------
            # 3. Cryptographic Anti-Forgery QR Rejection (`DENIED_INVALID_SIGNATURE`)
            # ------------------------------------------------------------------
            forged_qr = f"eduerp-pass://v1/{self.msu_slug}/STUDENT/{uuid4()}?exp=4102444800&sig=0000deadbeef11112222333344445555"
            r_forged = await client.post(
                f"/api/v1/facilities-security/gates/{exam_gate_id}/verify-scan",
                headers=msu_headers,
                json={"qr_token": forged_qr, "direction": "ENTRY"},
            )
            self.assertEqual(r_forged.status_code, 200, r_forged.text)
            self.assertFalse(r_forged.json()["allowed"])
            self.assertEqual(r_forged.json()["decision"], "DENIED_INVALID_SIGNATURE")

            # Expired QR token must also be rejected
            expired_qr, _, _ = sign_campus_qr_token(
                tenant_slug=self.msu_slug,
                subject_type="STUDENT",
                entity_id=str(uuid4()),
                valid_until=datetime.now(timezone.utc) - timedelta(hours=2),
            )
            r_exp = await client.post(
                f"/api/v1/facilities-security/gates/{exam_gate_id}/verify-scan",
                headers=msu_headers,
                json={"qr_token": expired_qr, "direction": "ENTRY"},
            )
            self.assertEqual(r_exp.json()["decision"], "DENIED_INVALID_SIGNATURE")

            # Cross-tenant QR token (signed for Alwaha, scanned at MSU) rejected
            cross_qr, _, _ = sign_campus_qr_token(
                tenant_slug=self.alwaha_slug,
                subject_type="STUDENT",
                entity_id=str(uuid4()),
            )
            r_cross = await client.post(
                f"/api/v1/facilities-security/gates/{exam_gate_id}/verify-scan",
                headers=msu_headers,
                json={"qr_token": cross_qr, "direction": "ENTRY"},
            )
            self.assertEqual(r_cross.json()["decision"], "DENIED_INVALID_SIGNATURE")

            # ------------------------------------------------------------------
            # 4. University Exam Hall Gatekeeper: Financial Hold, DN, Wrong Hall,
            #    Control Room Staff-Only & Cleared Student + WeasyPrint QR PDF
            # ------------------------------------------------------------------
            stu_cleared, msu_campus_id, msu_ay_id = await self._seed_student(
                self.msu_db, "MSU-P10-001", "أحمد سليم المصفّى", "Ahmed Cleared"
            )
            stu_fin_hold, _, _ = await self._seed_student(
                self.msu_db, "MSU-P10-002", "خالد الموقوف مالياً", "Khaled Overdue"
            )
            stu_dn, _, _ = await self._seed_student(
                self.msu_db, "MSU-P10-003", "سالم المحروم أكاديمياً", "Salem Deprived"
            )

            # Seed overdue unpaid invoice for stu_fin_hold & 40% absence DN for stu_dn
            msu_eng = create_async_engine(
                _db_url_for(self.msu_db),
                pool_size=1,
                max_overflow=0,
                connect_args={"statement_cache_size": 0},
            )
            try:
                async with msu_eng.begin() as conn:
                    await conn.execute(
                        text(
                            """
                            INSERT INTO student_invoices (
                                invoice_no, student_id, campus_id, academic_year_id,
                                gross_amount, discount_amount, net_amount, paid_amount,
                                due_date, status, currency_code
                            )
                            VALUES (
                                :ino, CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ayid AS uuid),
                                50000, 0, 50000, 10000, :due_d, 'OVERDUE', 'YER'
                            )
                            """
                        ),
                        {
                            "ino": f"INV-P10-{self.suffix}",
                            "sid": stu_fin_hold,
                            "cid": msu_campus_id,
                            "ayid": msu_ay_id,
                            "due_d": date.today() - timedelta(days=15),
                        },
                    )

                    # Seed 4 lecture sessions where stu_dn is ABSENT in 2 (50% >= 25% DN)
                    for idx in range(4):
                        sess_id = (
                            await conn.execute(
                                text(
                                    """
                                    INSERT INTO course_lecture_attendance_sessions (
                                        session_date, session_type, topic_title,
                                        contact_hours, first_warning_pct, max_absence_deprivation_pct
                                    )
                                    VALUES (:sdate, 'LECTURE', :topic, 2.0, 15.0, 25.0)
                                    RETURNING id::text
                                    """
                                ),
                                {
                                    "sdate": date.today() - timedelta(days=10 - idx),
                                    "topic": f"Algorithms Lecture {idx + 1}",
                                },
                            )
                        ).scalar_one()
                        await conn.execute(
                            text(
                                """
                                INSERT INTO course_lecture_attendance_records (session_id, student_id, status, source)
                                VALUES (CAST(:sess AS uuid), CAST(:sid AS uuid), :st, 'MANUAL')
                                """
                            ),
                            {
                                "sess": sess_id,
                                "sid": stu_dn,
                                "st": "ABSENT" if idx < 2 else "PRESENT",
                            },
                        )
            finally:
                await msu_eng.dispose()

            # Issue passes for all 3 MSU students + 1 staff badge
            r_p_hold = await client.post(
                "/api/v1/facilities-security/passes",
                headers=msu_headers,
                json={"subject_type": "STUDENT", "student_id": stu_fin_hold, "assigned_room_id": exam101_id, "seat_number": "A-02"},
            )
            r_p_dn = await client.post(
                "/api/v1/facilities-security/passes",
                headers=msu_headers,
                json={"subject_type": "STUDENT", "student_id": stu_dn, "assigned_room_id": exam101_id, "seat_number": "A-03"},
            )
            r_p_wrong_hall = await client.post(
                "/api/v1/facilities-security/passes",
                headers=msu_headers,
                json={"subject_type": "STUDENT", "student_id": stu_cleared, "assigned_room_id": exam102_id, "seat_number": "B-09"},
            )
            r_p_cleared = await client.post(
                "/api/v1/facilities-security/passes",
                headers=msu_headers,
                json={"subject_type": "STUDENT", "student_id": stu_cleared, "assigned_room_id": exam101_id, "seat_number": "A-01"},
            )
            r_p_staff = await client.post(
                "/api/v1/facilities-security/passes",
                headers=msu_headers,
                json={"subject_type": "STAFF", "user_id": self.msu_admin_uid},
            )
            for resp in (r_p_hold, r_p_dn, r_p_wrong_hall, r_p_cleared, r_p_staff):
                self.assertEqual(resp.status_code, 201, resp.text)

            # Financial Hold -> DENIED_FINANCIAL_HOLD
            r_chk_hold = await client.post(
                f"/api/v1/facilities-security/gates/{exam_gate_id}/verify-scan",
                headers=msu_headers,
                json={"qr_token": r_p_hold.json()["signed_qr_token"], "direction": "ENTRY"},
            )
            self.assertEqual(r_chk_hold.json()["decision"], "DENIED_FINANCIAL_HOLD")

            # Academic Deprivation DN -> DENIED_DEPRIVED_DN
            r_chk_dn = await client.post(
                f"/api/v1/facilities-security/gates/{exam_gate_id}/verify-scan",
                headers=msu_headers,
                json={"qr_token": r_p_dn.json()["signed_qr_token"], "direction": "ENTRY"},
            )
            self.assertEqual(r_chk_dn.json()["decision"], "DENIED_DEPRIVED_DN")

            # Wrong Exam Hall -> DENIED_WRONG_EXAM_HALL
            r_chk_wrong = await client.post(
                f"/api/v1/facilities-security/gates/{exam_gate_id}/verify-scan",
                headers=msu_headers,
                json={"qr_token": r_p_wrong_hall.json()["signed_qr_token"], "direction": "ENTRY"},
            )
            self.assertEqual(r_chk_wrong.json()["decision"], "DENIED_WRONG_EXAM_HALL")

            # Control Room Restricted Door -> denies student, grants staff
            r_ctrl_stu = await client.post(
                f"/api/v1/facilities-security/gates/{ctrl_gate_id}/verify-scan",
                headers=msu_headers,
                json={"qr_token": r_p_cleared.json()["signed_qr_token"], "direction": "ENTRY"},
            )
            self.assertEqual(r_ctrl_stu.json()["decision"], "DENIED_STAFF_ONLY")

            r_ctrl_stf = await client.post(
                f"/api/v1/facilities-security/gates/{ctrl_gate_id}/verify-scan",
                headers=msu_headers,
                json={"qr_token": r_p_staff.json()["signed_qr_token"], "direction": "ENTRY"},
            )
            self.assertTrue(r_ctrl_stf.json()["allowed"])
            self.assertEqual(r_ctrl_stf.json()["decision"], "GRANTED")

            # Cleared Student at Assigned Exam Hall 101 -> GRANTED + idempotent replay check
            idem_uuid = f"p10-exam-replay-{uuid4().hex}"
            r_ok1 = await client.post(
                f"/api/v1/facilities-security/gates/{exam_gate_id}/verify-scan",
                headers=msu_headers,
                json={
                    "qr_token": r_p_cleared.json()["signed_qr_token"],
                    "direction": "ENTRY",
                    "client_event_uuid": idem_uuid,
                },
            )
            self.assertTrue(r_ok1.json()["allowed"])
            self.assertEqual(r_ok1.json()["decision"], "GRANTED")
            self.assertFalse(r_ok1.json()["idempotent_replay"])

            r_ok2 = await client.post(
                f"/api/v1/facilities-security/gates/{exam_gate_id}/verify-scan",
                headers=msu_headers,
                json={
                    "qr_token": r_p_cleared.json()["signed_qr_token"],
                    "direction": "ENTRY",
                    "client_event_uuid": idem_uuid,
                },
            )
            self.assertTrue(r_ok2.json()["allowed"])
            self.assertTrue(r_ok2.json()["idempotent_replay"])
            self.assertEqual(r_ok1.json()["log"]["id"], r_ok2.json()["log"]["id"])

            # Verify exactly 1 row in security_gate_logs for idem_uuid
            r_logs = await client.get("/api/v1/facilities-security/logs?limit=100", headers=msu_headers)
            matching_logs = [lg for lg in r_logs.json() if lg["client_event_uuid"] == idem_uuid]
            self.assertEqual(len(matching_logs), 1)

            # Printable WeasyPrint QR Exam Permit PDF (`%PDF`)
            r_pdf = await client.get(
                f"/api/v1/facilities-security/passes/{r_p_cleared.json()['id']}/badge.pdf?locale=ar",
                headers=msu_headers,
            )
            self.assertEqual(r_pdf.status_code, 200)
            self.assertTrue(r_pdf.content.startswith(b"%PDF"))

            # Offline-clearance-manifest check
            r_manifest = await client.get(
                "/api/v1/facilities-security/offline-clearance-manifest",
                headers=msu_headers,
            )
            self.assertEqual(r_manifest.status_code, 200, r_manifest.text)
            manifest = r_manifest.json()
            self.assertEqual(manifest["offline_lease_max_days"], 14)
            by_pid = {p["id"]: p for p in manifest["passes"]}
            self.assertTrue(by_pid[r_p_hold.json()["id"]]["has_financial_hold"])
            self.assertTrue(by_pid[r_p_dn.json()["id"]]["has_dn_deprivation"])
            self.assertFalse(by_pid[r_p_cleared.json()["id"]]["has_financial_hold"])

            # ------------------------------------------------------------------
            # 5. K-12 Early-Exit Pass & Kindergarten Guardian Pickup Verification
            # ------------------------------------------------------------------
            stu_k12, _, _ = await self._seed_student(
                self.alwaha_db, "ALW-P10-001", "يوسف طالب المرحلة الابتدائية", "Youssef K12"
            )
            r_k12_gate = await client.post(
                "/api/v1/facilities-security/gates",
                headers=alwaha_headers,
                json={
                    "gate_code": "ALW-MAIN-EE-P10",
                    "name_ar": "بوابة المدرسة الرئيسية (الخروج المبكر)",
                    "name_en": "Main School Gate (Early Exit)",
                    "gate_type": "MAIN_PEDESTRIAN",
                    "direction_mode": "BIDIRECTIONAL",
                    "enforce_early_exit_pass": True,
                    "school_day_end_local_time": "13:30",
                },
            )
            self.assertEqual(r_k12_gate.status_code, 201, r_k12_gate.text)
            k12_gate_id = r_k12_gate.json()["id"]

            r_kg_gate = await client.post(
                "/api/v1/facilities-security/gates",
                headers=alwaha_headers,
                json={
                    "gate_code": "ALW-KG-PICKUP-P10",
                    "name_ar": "بوابة استلام أطفال الروضة",
                    "name_en": "Kindergarten Safe Pickup Gate",
                    "gate_type": "DISMISSAL_PICKUP",
                    "direction_mode": "EXIT_ONLY",
                    "enforce_guardian_pickup": True,
                },
            )
            self.assertEqual(r_kg_gate.status_code, 201, r_kg_gate.text)
            kg_gate_id = r_kg_gate.json()["id"]

            r_k12_pass = await client.post(
                "/api/v1/facilities-security/passes",
                headers=alwaha_headers,
                json={"subject_type": "STUDENT", "student_id": stu_k12},
            )
            self.assertEqual(r_k12_pass.status_code, 201, r_k12_pass.text)
            k12_qr = r_k12_pass.json()["signed_qr_token"]

            # Attempt mid-day exit at 10:15 (before 13:30) WITHOUT EARLY_EXIT pass -> DENIED_NO_EARLY_EXIT_PASS
            r_ee_deny = await client.post(
                f"/api/v1/facilities-security/gates/{k12_gate_id}/verify-scan",
                headers=alwaha_headers,
                json={"qr_token": k12_qr, "direction": "EXIT", "local_time_hhmm": "10:15"},
            )
            self.assertFalse(r_ee_deny.json()["allowed"])
            self.assertEqual(r_ee_deny.json()["decision"], "DENIED_NO_EARLY_EXIT_PASS")

            # Issue approved EARLY_EXIT pass -> EXIT at 10:20 GRANTED
            r_ee_pass = await client.post(
                "/api/v1/facilities-security/passes",
                headers=alwaha_headers,
                json={
                    "subject_type": "EARLY_EXIT",
                    "student_id": stu_k12,
                    "reason_notes": "موعد طبي بموافقة ولي الأمر",
                },
            )
            self.assertEqual(r_ee_pass.status_code, 201, r_ee_pass.text)

            r_ee_grant = await client.post(
                f"/api/v1/facilities-security/gates/{k12_gate_id}/verify-scan",
                headers=alwaha_headers,
                json={"qr_token": k12_qr, "direction": "EXIT", "local_time_hhmm": "10:20"},
            )
            self.assertTrue(r_ee_grant.json()["allowed"])
            self.assertEqual(r_ee_grant.json()["decision"], "GRANTED")

            # Kindergarten Safe Pickup Gate: unauthorized escort -> DENIED_UNAUTHORIZED_ESCORT
            r_kg_deny = await client.post(
                f"/api/v1/facilities-security/gates/{kg_gate_id}/verify-scan",
                headers=alwaha_headers,
                json={"qr_token": k12_qr, "direction": "EXIT", "escort_pin": "9999"},
            )
            self.assertFalse(r_kg_deny.json()["allowed"])
            self.assertEqual(r_kg_deny.json()["decision"], "DENIED_UNAUTHORIZED_ESCORT")

            # Register whitelisted guardian escort with PIN 4829 -> granted by PIN & by Escort QR
            r_esc = await client.post(
                "/api/v1/facilities-security/pickup-escorts",
                headers=alwaha_headers,
                json={
                    "student_id": stu_k12,
                    "full_name": "والدة الطالب المعتمدة",
                    "relation_ar": "الأم",
                    "phone": "+967777123456",
                    "pickup_pin": "4829",
                },
            )
            self.assertEqual(r_esc.status_code, 201, r_esc.text)
            escort_qr = r_esc.json()["signed_qr_token"]

            r_kg_pin_ok = await client.post(
                f"/api/v1/facilities-security/gates/{kg_gate_id}/verify-scan",
                headers=alwaha_headers,
                json={"qr_token": k12_qr, "direction": "EXIT", "escort_pin": "4829"},
            )
            self.assertTrue(r_kg_pin_ok.json()["allowed"])
            self.assertEqual(r_kg_pin_ok.json()["decision"], "GRANTED")

            r_kg_qr_ok = await client.post(
                f"/api/v1/facilities-security/gates/{kg_gate_id}/verify-scan",
                headers=alwaha_headers,
                json={"qr_token": k12_qr, "direction": "EXIT", "escort_qr_token": escort_qr},
            )
            self.assertTrue(r_kg_qr_ok.json()["allowed"])
            self.assertEqual(r_kg_qr_ok.json()["decision"], "GRANTED")

            # ------------------------------------------------------------------
            # 6. Visitors Check-in/Out + PDF Badge, Occupancy & Security Incidents
            # ------------------------------------------------------------------
            r_vis = await client.post(
                "/api/v1/facilities-security/visitors/check-in",
                headers=msu_headers,
                json={
                    "full_name": "مهندس صيانة المختبرات",
                    "phone": "+967771002003",
                    "visitor_type": "CONTRACTOR",
                    "purpose": "صيانة أجهزة معمل الحاسوب",
                    "vehicle_plate": "YE-44210",
                    "entry_gate_id": exam_gate_id,
                },
            )
            self.assertEqual(r_vis.status_code, 201, r_vis.text)
            vis_id = r_vis.json()["id"]

            r_vis_pdf = await client.get(
                f"/api/v1/facilities-security/visitors/{vis_id}/badge.pdf?locale=ar",
                headers=msu_headers,
            )
            self.assertEqual(r_vis_pdf.status_code, 200)
            self.assertTrue(r_vis_pdf.content.startswith(b"%PDF"))

            r_ov = await client.get("/api/v1/facilities-security/overview", headers=msu_headers)
            self.assertEqual(r_ov.status_code, 200)
            self.assertGreaterEqual(r_ov.json()["kpis"]["currently_inside_total"], 2)

            r_vis_out = await client.post(
                f"/api/v1/facilities-security/visitors/{vis_id}/check-out",
                headers=msu_headers,
            )
            self.assertEqual(r_vis_out.status_code, 200)
            self.assertEqual(r_vis_out.json()["status"], "CHECKED_OUT")

            r_inc = await client.post(
                "/api/v1/facilities-security/incidents",
                headers=msu_headers,
                json={
                    "gate_id": exam_gate_id,
                    "room_id": exam101_id,
                    "severity": "HIGH",
                    "category": "FORGED_PASS_ATTEMPT",
                    "title": "محاولة دخول ببطاقة اختبار مزورة",
                    "description": "تم رفض الرمز آلياً عبر التحقق التشفيري.",
                },
            )
            self.assertEqual(r_inc.status_code, 201, r_inc.text)
            inc_id = r_inc.json()["id"]

            r_inc_res = await client.patch(
                f"/api/v1/facilities-security/incidents/{inc_id}",
                headers=msu_headers,
                json={"status": "RESOLVED"},
            )
            self.assertEqual(r_inc_res.status_code, 200)
            self.assertEqual(r_inc_res.json()["status"], "RESOLVED")
            self.assertIsNotNone(r_inc_res.json()["resolved_at"])


if __name__ == "__main__":
    unittest.main()
