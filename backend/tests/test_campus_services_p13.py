"""Real PostgreSQL Integration Tests: Platform Refinement Phase P13 (ZERO Mocks).

Verifies end-to-end against isolated live PostgreSQL databases (Control Plane `0014` +
isolated University `msu` & K-12 `alwaha` Tenant DBs at rev `0044_fixed_assets_custody_store_and_qr_maintenance`):
  1. Tenant migration head `0044_fixed_assets_custody_store_and_qr_maintenance`, table count parity,
     sector-adaptive UI scope (`msu` has `show_dorms=True`, `alwaha` K-12 has `show_dorms=False`),
     and strict cross-tenant isolation (`msu` vs `alwaha`).
  2. Student Transport & Bus Boarding:
     - Route CRUD, student assignment, capacity enforcement, idempotent `client_event_uuid`
       boarding scan replay (returns exact same log row without duplicate inserts), and
       branded WeasyPrint `%PDF-` manifest download (`GET /transport/routes/{id}/manifest.pdf`).
  3. Barcode Library Lending Wired Directly to Phase-P12 Clearance:
     - Register barcode, check out to student, reject duplicate checkout (`409 BARCODE_UNAVAILABLE`).
     - Open Phase-P12 clearance request -> `LIBRARY` station automatically gets `HOLD_ACTIVE`;
       attempting to mark `LIBRARY` as `CLEARED` fails with `409 LIBRARY_LOAN_UNRETURNED`.
     - Return book with unpaid fine -> `LIBRARY` still blocked (`409 LIBRARY_LOAN_UNRETURNED`).
     - Settle fine + `POST /clearance-release/requests/{id}/reprobe` -> `LIBRARY` automatically clears!
  4. University Dormitory & Room Allocation:
     - Room CRUD with `gender_policy` (`MALE_ONLY`), rejecting opposite-gender student (`409 DORM_GENDER_POLICY_VIOLATION`).
     - Bed capacity enforcement (`409 DORM_ROOM_FULL` once `occupied_beds == bed_capacity`).
     - Unreturned dorm key / unpaid dorm fee blocks Phase-P12 `TRANSPORT_DORMS` & `FINANCE_BALANCE` clearance.
     - Checkout & key return restores room capacity (`OPEN`) and clears Phase-P12 holds on `reprobe`.
  5. Campus Clinic Health Profiles, Allergy Alerts & Strict RBAC Privacy Guardrails:
     - `SCHOOL_ADMIN` / `NURSE_DOCTOR` can upsert health profile (`blood_type`, `allergies_summary`,
       `severe_allergy_flag`, `chronic_conditions`), log encounters, and read `GET /clinic/students/{id}/summary`.
     - Non-clinical user (`TEACHER` / `TRANSPORT_MANAGER`) receives `403 CLINIC_PHI_FORBIDDEN` on clinic endpoints
       and never sees clinical counts or allergy details in `/overview`.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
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


class TestCampusServicesP13(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p13_ctrl_{self.suffix}"
        self.msu_db = f"test_p13_msu_{self.suffix}"
        self.alwaha_db = f"test_p13_alwaha_{self.suffix}"
        self.msu_slug = f"msu-p13-{self.suffix}"
        self.alwaha_slug = f"alwaha-p13-{self.suffix}"

        for dbn in (self.ctrl_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University P13",
            name_ar="الجامعة التخصصية الحديثة P13",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            name_en="Al-Waha International School P13",
            name_ar="مدارس الواحة الدولية P13",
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
                            :slug, 'Modern Specialized University P13', 'الجامعة التخصصية الحديثة P13',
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
                            :slug, 'Al-Waha International School P13', 'مدارس الواحة الدولية P13',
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

        self.msu_engine = create_async_engine(
            _db_url_for(self.msu_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.alwaha_engine = create_async_engine(
            _db_url_for(self.alwaha_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.msu_sm = async_sessionmaker(self.msu_engine, expire_on_commit=False)
        self.alwaha_sm = async_sessionmaker(self.alwaha_engine, expire_on_commit=False)

        self.msu_admin_id = await self._seed_user(self.msu_sm, "admin@msu.edu", "SUPER_ADMIN")
        self.msu_nurse_id = await self._seed_user(self.msu_sm, "nurse@msu.edu", "NURSE_DOCTOR")
        self.msu_transport_id = await self._seed_user(self.msu_sm, "bus@msu.edu", "TRANSPORT_MANAGER")
        self.alwaha_admin_id = await self._seed_user(self.alwaha_sm, "admin@alwaha.edu", "SUPER_ADMIN")

        self.msu_token, _, _ = create_access_token(
            tenant_id=self.msu_tid,
            user_id=self.msu_admin_id,
            campus_ids=[],
            roles=["SUPER_ADMIN", "SCHOOL_ADMIN"],
            extra_claims={"tenant_slug": self.msu_slug},
        )
        self.msu_nurse_token, _, _ = create_access_token(
            tenant_id=self.msu_tid,
            user_id=self.msu_nurse_id,
            campus_ids=[],
            roles=["NURSE_DOCTOR"],
            extra_claims={"tenant_slug": self.msu_slug},
        )
        self.msu_transport_token, _, _ = create_access_token(
            tenant_id=self.msu_tid,
            user_id=self.msu_transport_id,
            campus_ids=[],
            roles=["TRANSPORT_MANAGER"],
            extra_claims={"tenant_slug": self.msu_slug},
        )
        self.alwaha_token, _, _ = create_access_token(
            tenant_id=self.alwaha_tid,
            user_id=self.alwaha_admin_id,
            campus_ids=[],
            roles=["SUPER_ADMIN", "SCHOOL_ADMIN"],
            extra_claims={"tenant_slug": self.alwaha_slug},
        )

    async def _seed_user(self, sm: async_sessionmaker, email: str, role_code: str) -> str:
        async with sm() as db:
            uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (
                            username, email, password_hash, full_name_en, full_name_ar, is_active
                        )
                        VALUES (:uname, :email, :pw, :en, :ar, TRUE)
                        RETURNING id::text
                        """
                    ),
                    {
                        "uname": email.split("@")[0] + "_" + uuid4().hex[:6],
                        "email": email,
                        "pw": hash_password("CampusP13!2026"),
                        "en": f"User {role_code}",
                        "ar": f"مستخدم {role_code}",
                    },
                )
            ).scalar_one()
            role_row = (
                await db.execute(text("SELECT id FROM roles WHERE code = :rc LIMIT 1"), {"rc": role_code})
            ).mappings().first()
            if role_row:
                await db.execute(
                    text(
                        "INSERT INTO user_role_assignments (user_id, role_id) VALUES (CAST(:uid AS uuid), :rid) ON CONFLICT DO NOTHING"
                    ),
                    {"uid": uid, "rid": role_row["id"]},
                )
            await db.commit()
            return uid

    async def _seed_student(
        self,
        sm: async_sessionmaker,
        *,
        adm_no: str,
        name_ar: str,
        name_en: str,
        gender: str = "MALE",
    ) -> str:
        async with sm() as db:
            sid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO students (
                            admission_no, full_name_ar, full_name_en,
                            date_of_birth, gender, qr_badge_token, status
                        )
                        VALUES (
                            :adm, :ar, :en, DATE '2004-06-12', :gen, :qr, 'ACTIVE'
                        )
                        RETURNING id::text
                        """
                    ),
                    {"adm": adm_no, "ar": name_ar, "en": name_en, "gen": gender, "qr": f"QR-{adm_no}"},
                )
            ).scalar_one()
            await db.commit()
            return sid

    async def asyncTearDown(self) -> None:
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm

        await invalidate_tenant_cache(self.msu_slug)
        await invalidate_tenant_cache(self.alwaha_slug)
        await dispose_all_engines()
        await self.msu_engine.dispose()
        await self.alwaha_engine.dispose()
        await self.test_ctrl_engine.dispose()

        for dbn in (self.msu_db, self.alwaha_db, self.ctrl_db):
            _drop_temp_db(dbn)

    async def test_e2e_transport_barcode_library_p12_dorms_clinic_and_isolation(self) -> None:
        msu_headers = {
            "Host": f"{self.msu_slug}.edu-ye.online",
            "Authorization": f"Bearer {self.msu_token}",
        }
        msu_nurse_headers = {
            "Host": f"{self.msu_slug}.edu-ye.online",
            "Authorization": f"Bearer {self.msu_nurse_token}",
        }
        msu_transport_headers = {
            "Host": f"{self.msu_slug}.edu-ye.online",
            "Authorization": f"Bearer {self.msu_transport_token}",
        }
        alwaha_headers = {
            "Host": f"{self.alwaha_slug}.edu-ye.online",
            "Authorization": f"Bearer {self.alwaha_token}",
        }

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Verify rev 0042, table count parity & sector-adaptive dorm visibility
            r_msu_db = await client.get("/api/v1/tenant-settings/database-status", headers=msu_headers)
            r_alw_db = await client.get("/api/v1/tenant-settings/database-status", headers=alwaha_headers)
            self.assertEqual(r_msu_db.status_code, 200, r_msu_db.text)
            self.assertEqual(r_alw_db.status_code, 200, r_alw_db.text)
            self.assertEqual(r_msu_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_alw_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_msu_db.json()["table_count"], r_alw_db.json()["table_count"])

            r_ov_msu = await client.get("/api/v1/campus-services/overview", headers=msu_headers)
            r_ov_alw = await client.get("/api/v1/campus-services/overview", headers=alwaha_headers)
            self.assertEqual(r_ov_msu.status_code, 200, r_ov_msu.text)
            self.assertEqual(r_ov_alw.status_code, 200, r_ov_alw.text)
            self.assertTrue(r_ov_msu.json()["sector"]["show_dorms"])
            self.assertFalse(r_ov_alw.json()["sector"]["show_dorms"])

            # Seed students on MSU (male + female) and Al-Waha
            stu_male_1 = await self._seed_student(
                self.msu_sm, adm_no="MSU-P13-001", name_ar="أحمد صالح", name_en="Ahmed Saleh", gender="MALE"
            )
            stu_male_2 = await self._seed_student(
                self.msu_sm, adm_no="MSU-P13-002", name_ar="خالد منصور", name_en="Khaled Mansour", gender="MALE"
            )
            stu_female = await self._seed_student(
                self.msu_sm, adm_no="MSU-P13-003", name_ar="سارة الحبيشي", name_en="Sarah Al-Hubaishi", gender="FEMALE"
            )
            alwaha_stu = await self._seed_student(
                self.alwaha_sm, adm_no="ALW-P13-001", name_ar="عمر النجار", name_en="Omar Al-Najjar", gender="MALE"
            )

            # 2. TRANSPORT: route CRUD, student assignment, idempotent boarding replay, & %PDF manifest
            r_route = await client.post(
                "/api/v1/campus-services/transport/routes",
                headers=msu_headers,
                json={
                    "route_code": "BUS-P13-X1",
                    "name_ar": "خط كلية الطب السريع",
                    "name_en": "Medical College Express",
                    "vehicle_plate": "YE-99881",
                    "driver_name": "أ. ناصر القباطي",
                    "driver_phone": "+967-777-112233",
                    "capacity": 25,
                    "monthly_fee": 15000,
                    "stops": ["حدة", "الستين", "الحرم الجامعي"],
                },
            )
            self.assertEqual(r_route.status_code, 201, r_route.text)
            route_id = r_route.json()["id"]

            r_asg = await client.post(
                "/api/v1/campus-services/transport/assignments",
                headers=msu_headers,
                json={
                    "route_id": route_id,
                    "student_id": stu_male_1,
                    "pickup_stop": "حدة",
                    "dropoff_stop": "الحرم الجامعي",
                    "direction_scope": "BOTH",
                },
            )
            self.assertEqual(r_asg.status_code, 201, r_asg.text)

            ev_uuid = f"p13-board-{uuid4().hex}"
            r_scan1 = await client.post(
                "/api/v1/campus-services/transport/boarding-scans",
                headers=msu_transport_headers,
                json={
                    "route_id": route_id,
                    "student_id": stu_male_1,
                    "direction": "BOARD",
                    "stop_name": "حدة",
                    "client_event_uuid": ev_uuid,
                },
            )
            self.assertEqual(r_scan1.status_code, 201, r_scan1.text)
            self.assertFalse(r_scan1.json()["idempotent_replay"])
            scan_id = r_scan1.json()["id"]

            # Replay exact same client_event_uuid -> 200 idempotent replay with identical ID
            r_scan2 = await client.post(
                "/api/v1/campus-services/transport/boarding-scans",
                headers=msu_transport_headers,
                json={
                    "route_id": route_id,
                    "student_id": stu_male_1,
                    "direction": "BOARD",
                    "stop_name": "حدة",
                    "client_event_uuid": ev_uuid,
                },
            )
            self.assertEqual(r_scan2.status_code, 200, r_scan2.text)
            self.assertTrue(r_scan2.json()["idempotent_replay"])
            self.assertEqual(r_scan2.json()["id"], scan_id)

            # Branded WeasyPrint Manifest PDF
            r_pdf = await client.get(
                f"/api/v1/campus-services/transport/routes/{route_id}/manifest.pdf?locale=ar",
                headers=msu_headers,
            )
            self.assertEqual(r_pdf.status_code, 200, r_pdf.text)
            self.assertTrue(r_pdf.content.startswith(b"%PDF-"))

            # 3. BARCODE LIBRARY + DIRECT PHASE-P12 CLEARANCE HOLD INTEGRATION
            bc_code = f"BC-P13-{uuid4().hex[:6].upper()}"
            r_bc = await client.post(
                "/api/v1/campus-services/library/barcodes",
                headers=msu_headers,
                json={
                    "barcode": bc_code,
                    "title_ar": "مرجع الذكاء الاصطناعي الحديث",
                    "title_en": "Modern Artificial Intelligence",
                    "call_number": "Q335.R87",
                },
            )
            self.assertEqual(r_bc.status_code, 201, r_bc.text)

            chk_uuid = f"p13-chk-{uuid4().hex}"
            r_chk = await client.post(
                "/api/v1/campus-services/library/loans/checkout",
                headers=msu_headers,
                json={
                    "barcode": bc_code,
                    "student_id": stu_male_1,
                    "due_days": 7,
                    "client_event_uuid": chk_uuid,
                },
            )
            self.assertEqual(r_chk.status_code, 201, r_chk.text)
            loan_id = r_chk.json()["id"]

            # Idempotent replay on checkout
            r_chk_replay = await client.post(
                "/api/v1/campus-services/library/loans/checkout",
                headers=msu_headers,
                json={
                    "barcode": bc_code,
                    "student_id": stu_male_1,
                    "due_days": 7,
                    "client_event_uuid": chk_uuid,
                },
            )
            self.assertEqual(r_chk_replay.status_code, 200, r_chk_replay.text)
            self.assertTrue(r_chk_replay.json()["idempotent_replay"])
            self.assertEqual(r_chk_replay.json()["id"], loan_id)

            # Second checkout with different event UUID while CHECKED_OUT MUST return 409
            r_chk_dup = await client.post(
                "/api/v1/campus-services/library/loans/checkout",
                headers=msu_headers,
                json={
                    "barcode": bc_code,
                    "student_id": stu_male_2,
                    "due_days": 7,
                },
            )
            self.assertEqual(r_chk_dup.status_code, 409, r_chk_dup.text)
            self.assertEqual(r_chk_dup.json()["detail"]["code"], "BARCODE_UNAVAILABLE")

            # Open Phase-P12 Clearance Request -> LIBRARY must auto-detect HOLD_ACTIVE!
            r_clr = await client.post(
                "/api/v1/clearance-release/requests",
                headers=msu_headers,
                json={"student_id": stu_male_1, "clearance_type": "GRADUATION"},
            )
            self.assertEqual(r_clr.status_code, 201, r_clr.text)
            clr_id = r_clr.json()["id"]
            lib_so = next(s for s in r_clr.json()["signoffs"] if s["station_code"] == "LIBRARY")
            self.assertEqual(lib_so["decision"], "HOLD_ACTIVE")

            # Attempting to mark LIBRARY CLEARED while book is out MUST return 409 LIBRARY_LOAN_UNRETURNED
            r_lib_block = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/stations/LIBRARY/decide",
                headers=msu_headers,
                json={"decision": "CLEARED"},
            )
            self.assertEqual(r_lib_block.status_code, 409, r_lib_block.text)
            self.assertEqual(r_lib_block.json()["detail"]["code"], "LIBRARY_LOAN_UNRETURNED")

            # Return book WITH unpaid fine -> still blocked until fine settled!
            r_ret = await client.post(
                "/api/v1/campus-services/library/loans/return",
                headers=msu_headers,
                json={"barcode": bc_code, "fine_amount": 2500, "settle_fine": False},
            )
            self.assertEqual(r_ret.status_code, 200, r_ret.text)
            self.assertEqual(r_ret.json()["barcode_status"], "AVAILABLE")
            self.assertFalse(r_ret.json()["fine_paid"])

            r_lib_still_blocked = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/stations/LIBRARY/decide",
                headers=msu_headers,
                json={"decision": "CLEARED"},
            )
            self.assertEqual(r_lib_still_blocked.status_code, 409, r_lib_still_blocked.text)
            self.assertEqual(r_lib_still_blocked.json()["detail"]["code"], "LIBRARY_LOAN_UNRETURNED")

            # Settle fine -> Phase-P12 reprobe automatically clears LIBRARY!
            r_settle = await client.post(
                f"/api/v1/campus-services/library/loans/{loan_id}/settle-fine",
                headers=msu_headers,
            )
            self.assertEqual(r_settle.status_code, 200, r_settle.text)
            self.assertTrue(r_settle.json()["fine_paid"])

            r_reprobe = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/reprobe",
                headers=msu_headers,
            )
            self.assertEqual(r_reprobe.status_code, 200, r_reprobe.text)
            lib_so_after = next(s for s in r_reprobe.json()["signoffs"] if s["station_code"] == "LIBRARY")
            self.assertEqual(lib_so_after["decision"], "CLEARED")

            # 4. DORMITORIES: Gender policy guard (409), Capacity guard (409), Clearance hold & Checkout/Key-return
            r_dorm = await client.post(
                "/api/v1/campus-services/dorms/rooms",
                headers=msu_headers,
                json={
                    "room_code": "DORM-P13-M1",
                    "name_ar": "غرفة فردية طلاب 1",
                    "name_en": "Single Men's Room 1",
                    "gender_policy": "MALE_ONLY",
                    "bed_capacity": 1,
                    "term_fee": 30000,
                },
            )
            self.assertEqual(r_dorm.status_code, 201, r_dorm.text)
            dorm_id = r_dorm.json()["id"]

            # Female student into MALE_ONLY room -> 409 DORM_GENDER_POLICY_VIOLATION
            r_gen_err = await client.post(
                "/api/v1/campus-services/dorms/allocations",
                headers=msu_headers,
                json={"dorm_room_id": dorm_id, "student_id": stu_female, "bed_label": "B1"},
            )
            self.assertEqual(r_gen_err.status_code, 409, r_gen_err.text)
            self.assertEqual(r_gen_err.json()["detail"]["code"], "DORM_GENDER_POLICY_VIOLATION")

            # Allocate male student 1 -> fills room to 1/1 (FULL)
            r_alloc1 = await client.post(
                "/api/v1/campus-services/dorms/allocations",
                headers=msu_headers,
                json={"dorm_room_id": dorm_id, "student_id": stu_male_1, "bed_label": "B1", "fee_paid": False},
            )
            self.assertEqual(r_alloc1.status_code, 201, r_alloc1.text)
            self.assertEqual(r_alloc1.json()["room_status"], "FULL")
            alloc_id = r_alloc1.json()["id"]

            # Allocate male student 2 into full room -> 409 DORM_ROOM_FULL
            r_cap_err = await client.post(
                "/api/v1/campus-services/dorms/allocations",
                headers=msu_headers,
                json={"dorm_room_id": dorm_id, "student_id": stu_male_2, "bed_label": "B2"},
            )
            self.assertEqual(r_cap_err.status_code, 409, r_cap_err.text)
            self.assertEqual(r_cap_err.json()["detail"]["code"], "DORM_ROOM_FULL")

            # Reprobe clearance while student has unreturned dorm key & unpaid fee -> TRANSPORT_DORMS & FINANCE_GL ON HOLD
            r_reprobe_dorm = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/reprobe",
                headers=msu_headers,
            )
            self.assertEqual(r_reprobe_dorm.status_code, 200, r_reprobe_dorm.text)
            td_so = next(s for s in r_reprobe_dorm.json()["signoffs"] if s["station_code"] == "TRANSPORT_DORMS")
            fin_so = next(s for s in r_reprobe_dorm.json()["signoffs"] if s["station_code"] == "FINANCE_GL")
            self.assertEqual(td_so["decision"], "HOLD_ACTIVE")
            self.assertEqual(fin_so["decision"], "HOLD_ACTIVE")

            # Checkout dorm & return key + pay fee -> room reopens (OPEN) & reprobe clears holds!
            r_co = await client.post(
                f"/api/v1/campus-services/dorms/allocations/{alloc_id}/checkout",
                headers=msu_headers,
                json={"key_returned": True, "fee_paid": True},
            )
            self.assertEqual(r_co.status_code, 200, r_co.text)
            self.assertEqual(r_co.json()["room_status"], "OPEN")
            self.assertEqual(r_co.json()["room_occupied_beds"], 0)

            r_reprobe_clear = await client.post(
                f"/api/v1/clearance-release/requests/{clr_id}/reprobe",
                headers=msu_headers,
            )
            self.assertEqual(r_reprobe_clear.status_code, 200, r_reprobe_clear.text)
            td_after = next(s for s in r_reprobe_clear.json()["signoffs"] if s["station_code"] == "TRANSPORT_DORMS")
            fin_after = next(s for s in r_reprobe_clear.json()["signoffs"] if s["station_code"] == "FINANCE_GL")
            self.assertEqual(td_after["decision"], "CLEARED")
            self.assertEqual(fin_after["decision"], "CLEARED")

            # 5. CLINIC PRIVACY, HEALTH PROFILES, ENCOUNTERS & STRICT RBAC + CROSS-TENANT ISOLATION
            r_hp = await client.put(
                f"/api/v1/campus-services/clinic/students/{stu_male_1}/profile",
                headers=msu_nurse_headers,
                json={
                    "blood_type": "O+",
                    "allergies_summary": "Penicillin, Peanuts",
                    "severe_allergy_flag": True,
                    "chronic_conditions": "Mild Asthma",
                    "emergency_contact_phone": "+967-770-998877",
                    "emergency_notes": "Carry EpiPen",
                },
            )
            self.assertEqual(r_hp.status_code, 200, r_hp.text)
            self.assertTrue(r_hp.json()["severe_allergy_flag"])

            r_enc = await client.post(
                "/api/v1/campus-services/clinic/encounters",
                headers=msu_nurse_headers,
                json={
                    "student_id": stu_male_1,
                    "encounter_type": "ALLERGY_ALERT",
                    "chief_complaint": "Mild hives after cafeteria snack",
                    "treatment_notes": "Antihistamine administered; monitored 30m",
                    "referral_required": False,
                    "parent_notified": True,
                },
            )
            self.assertEqual(r_enc.status_code, 201, r_enc.text)

            # Authorized NURSE_DOCTOR summary read succeeds
            r_sum_ok = await client.get(
                f"/api/v1/campus-services/clinic/students/{stu_male_1}/summary",
                headers=msu_nurse_headers,
            )
            self.assertEqual(r_sum_ok.status_code, 200, r_sum_ok.text)
            self.assertTrue(r_sum_ok.json()["severe_allergy_alert"])
            self.assertEqual(r_sum_ok.json()["health_profile"]["blood_type"], "O+")
            self.assertEqual(len(r_sum_ok.json()["encounters"]), 1)

            # Non-clinical TRANSPORT_MANAGER MUST be rejected with 403 on clinic endpoints & sees no clinical counts
            r_sum_403 = await client.get(
                f"/api/v1/campus-services/clinic/students/{stu_male_1}/summary",
                headers=msu_transport_headers,
            )
            self.assertEqual(r_sum_403.status_code, 403, r_sum_403.text)

            r_ov_tr = await client.get("/api/v1/campus-services/overview", headers=msu_transport_headers)
            self.assertEqual(r_ov_tr.status_code, 200, r_ov_tr.text)
            self.assertIsNone(r_ov_tr.json()["kpis"]["severe_allergy_alerts_count"])
            self.assertFalse(r_ov_tr.json()["capabilities"]["can_view_clinic"])

            # Strict cross-tenant isolation: Al-Waha cannot see MSU's route, barcode, dorm, or student clinic summary
            r_alw_routes = await client.get("/api/v1/campus-services/transport/routes", headers=alwaha_headers)
            self.assertNotIn("BUS-P13-X1", [r["route_code"] for r in r_alw_routes.json()["items"]])
            r_alw_bcs = await client.get("/api/v1/campus-services/library/barcodes", headers=alwaha_headers)
            self.assertNotIn(bc_code, [b["barcode"] for b in r_alw_bcs.json()["items"]])
            r_alw_cross_clinic = await client.get(
                f"/api/v1/campus-services/clinic/students/{stu_male_1}/summary",
                headers=alwaha_headers,
            )
            self.assertEqual(r_alw_cross_clinic.status_code, 404)
            # Al-Waha student exists cleanly inside Al-Waha only
            r_alw_own = await client.get(
                f"/api/v1/campus-services/clinic/students/{alwaha_stu}/summary",
                headers=alwaha_headers,
            )
            self.assertEqual(r_alw_own.status_code, 200)


if __name__ == "__main__":
    unittest.main()
