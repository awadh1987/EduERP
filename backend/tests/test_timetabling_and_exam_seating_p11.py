"""Real PostgreSQL Integration Tests: Platform Refinement Phase P11 (ZERO Mocks).

Verifies end-to-end against isolated live PostgreSQL databases (Control Plane `0014` +
isolated University `msu` & K-12 `alwaha` Tenant DBs at rev `0044_fixed_assets_custody_store_and_qr_maintenance`):
  1. Tenant migration head `0044_fixed_assets_custody_store_and_qr_maintenance` and table count parity +
     strict cross-tenant isolation (`msu` vs `alwaha`).
  2. Hard 4-Way Conflict Prevention Engine (`HTTP 409 Conflict` with exact `conflict_type`):
     - `ROOM_CONFLICT` (same room overlapping time)
     - `INSTRUCTOR_CONFLICT` (same instructor across different rooms overlapping time)
     - `SECTION_CONFLICT` (same student section overlapping time)
     - `ROOM_UNAVAILABLE` (room `maintenance_status != 'OPERATIONAL'`)
     - `CAPACITY_EXCEEDED` (`enrolled_count > seating_capacity`)
     - `GENDER_POLICY_CONFLICT` (`MALE_ONLY` section in `FEMALE_ONLY` building)
  3. Smart Free-Room Finder (`GET /api/v1/timetabling-exams/free-rooms`):
     - Excludes occupied rooms during overlapping times and includes them outside the window.
  4. Automated Spaced Exam-Hall Seating Engine (`POST /exam-sessions/{id}/auto-seat`):
     - Distributes 5 students across Hall A (`seating_capacity=20, exam_capacity=3`) and
       Hall B (`seating_capacity=20, exam_capacity=3`), strictly respecting `exam_capacity`
       (3 seated in Hall A, 2 overflowed cleanly into Hall B).
     - Rejects double-booked proctors (`409` `PROCTOR_CONFLICT` and `PROCTOR_TEACHING_CONFLICT`).
     - Syncs Phase-P10 `security_access_passes` (`assigned_room_id`, `seat_number`).
     - Verifies Phase-P10 `POST /api/v1/facilities-security/gates/{exam_gate_id}/verify-scan`
       DENIES (`DENIED_WRONG_EXAM_HALL`) a Hall-A student at Hall B's checkpoint and
       GRANTS (`GRANTED`) them at Hall A's checkpoint!
  5. Branded WeasyPrint PDFs (`schedule.pdf`, `door-roster.pdf`, `exam-permit.pdf`) return valid `%PDF` bytes.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from datetime import date, timedelta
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


class TestTimetablingAndExamSeatingP11(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p11_ctrl_{self.suffix}"
        self.msu_db = f"test_p11_msu_{self.suffix}"
        self.alwaha_db = f"test_p11_alwaha_{self.suffix}"
        self.msu_slug = f"msu-p11-{self.suffix}"
        self.alwaha_slug = f"alwaha-p11-{self.suffix}"

        for dbn in (self.ctrl_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University P11",
            name_ar="الجامعة التخصصية الحديثة P11",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            name_en="Al-Waha International School P11",
            name_ar="مدارس الواحة الدولية P11",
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
                            :slug, 'Modern Specialized University P11', 'الجامعة التخصصية الحديثة P11',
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
                            :slug, 'Al-Waha International School P11', 'مدارس الواحة الدولية P11',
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

        self.msu_admin_uid, self.msu_token, self.msu_inst2_uid = await self._setup_users(
            self.msu_db, self.msu_tid, self.msu_slug
        )
        self.alwaha_admin_uid, self.alwaha_token, _ = await self._setup_users(
            self.alwaha_db, self.alwaha_tid, self.alwaha_slug
        )

    async def _setup_users(
        self, db_name: str, tenant_id: str, slug: str
    ) -> tuple[str, str, str]:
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
                            VALUES (:u, :e, :p, 'Dr. Ahmed Admin', 'د. أحمد المدير', TRUE)
                            RETURNING id::text
                            """
                        ),
                        {
                            "u": f"p11admin_{self.suffix}",
                            "e": f"p11admin_{self.suffix}@{slug}.edu.ye",
                            "p": hash_password("P11StrongPass!2026"),
                        },
                    )
                ).scalar_one()
                uid2 = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES (:u, :e, :p, 'Dr. Fatima Lecturer', 'د. فاطمة المحاضرة', TRUE)
                            RETURNING id::text
                            """
                        ),
                        {
                            "u": f"p11lect_{self.suffix}",
                            "e": f"p11lect_{self.suffix}@{slug}.edu.ye",
                            "p": hash_password("P11StrongPass!2026"),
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

        token, _jti, _exp = create_access_token(
            tenant_id=tenant_id,
            user_id=uid,
            campus_ids=[],
            roles=[role_code],
            extra_claims={"tenant_slug": slug},
        )
        return uid, token, uid2

    async def _seed_students(self, db_name: str, count: int = 5) -> list[str]:
        eng = create_async_engine(
            _db_url_for(db_name),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        sids: list[str] = []
        try:
            async with eng.begin() as conn:
                for i in range(1, count + 1):
                    sid = (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO students (
                                    admission_no, full_name_en, full_name_ar,
                                    date_of_birth, gender, qr_badge_token, status
                                )
                                VALUES (
                                    :adm, :en, :ar,
                                    '2004-05-10', 'MALE', :qr, 'ACTIVE'
                                )
                                RETURNING id::text
                                """
                            ),
                            {
                                "adm": f"MSU-2026-{i:03d}",
                                "en": f"Student {i:02d} Al-Yemeni",
                                "ar": f"الطالب رقم {i:02d} اليمني",
                                "qr": f"QR-P11-{self.suffix}-{i:03d}",
                            },
                        )
                    ).scalar_one()
                    sids.append(sid)
        finally:
            await eng.dispose()
        return sids

    async def asyncTearDown(self) -> None:
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm
        await invalidate_tenant_cache(self.msu_slug)
        await invalidate_tenant_cache(self.alwaha_slug)
        await dispose_all_engines()
        await self.test_ctrl_engine.dispose()
        for dbn in (self.msu_db, self.alwaha_db, self.ctrl_db):
            _drop_temp_db(dbn)

    def _headers(self, slug: str, token: str) -> dict[str, str]:
        return {
            "Host": f"{slug}.edu-ye.online",
            "Authorization": f"Bearer {token}",
        }

    async def test_p11_full_conflict_engine_free_rooms_spaced_seating_p10_gatekeeper_and_pdfs(self) -> None:
        msu_h = self._headers(self.msu_slug, self.msu_token)
        alw_h = self._headers(self.alwaha_slug, self.alwaha_token)
        transport = ASGITransport(app=app)

        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Verify schema head 0040 and cross-tenant DB parity
            r_msu_db = await client.get("/api/v1/tenant-settings/database-status", headers=msu_h)
            r_alw_db = await client.get("/api/v1/tenant-settings/database-status", headers=alw_h)
            self.assertEqual(r_msu_db.status_code, 200, r_msu_db.text)
            self.assertEqual(r_alw_db.status_code, 200, r_alw_db.text)
            self.assertEqual(r_msu_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_alw_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_msu_db.json()["table_count"], r_alw_db.json()["table_count"])

            # 2. Provision Phase-P10 Buildings & Rooms on MSU
            b_coed = (
                await client.post(
                    "/api/v1/facilities-security/buildings",
                    headers=msu_h,
                    json={
                        "code": "BLD-ENG",
                        "name_ar": "مبنى كلية الهندسة",
                        "name_en": "Engineering Building",
                        "floors_count": 3,
                        "gender_policy": "COED",
                    },
                )
            )
            self.assertEqual(b_coed.status_code, 201, b_coed.text)
            bld_coed_id = b_coed.json()["id"]

            b_female = (
                await client.post(
                    "/api/v1/facilities-security/buildings",
                    headers=msu_h,
                    json={
                        "code": "BLD-FEM",
                        "name_ar": "مبنى الطالبات",
                        "name_en": "Female Campus Building",
                        "floors_count": 2,
                        "gender_policy": "FEMALE_ONLY",
                    },
                )
            )
            self.assertEqual(b_female.status_code, 201, b_female.text)
            bld_female_id = b_female.json()["id"]

            # Hall A (seating=20, exam=3), Hall B (seating=20, exam=3), Maintenance Room, Female Room
            async def _mk_room(bid: str, code: str, rtype: str, seat: int, exam: int, mstatus: str = "OPERATIONAL") -> str:
                rr = await client.post(
                    "/api/v1/facilities-security/rooms",
                    headers=msu_h,
                    json={
                        "building_id": bid,
                        "room_code": code,
                        "name_ar": f"قاعة {code}",
                        "name_en": f"Hall {code}",
                        "room_type": rtype,
                        "floor_number": 1,
                        "seating_capacity": seat,
                        "exam_capacity": exam,
                        "maintenance_status": mstatus,
                    },
                )
                self.assertEqual(rr.status_code, 201, rr.text)
                return rr.json()["id"]

            hall_a_id = await _mk_room(bld_coed_id, "EXAM-A", "EXAM_HALL", 20, 3)
            hall_b_id = await _mk_room(bld_coed_id, "EXAM-B", "EXAM_HALL", 20, 3)
            maint_room_id = await _mk_room(bld_coed_id, "MAINT-01", "LECTURE_HALL", 40, 20, "MAINTENANCE")
            female_room_id = await _mk_room(bld_female_id, "FEM-101", "CLASSROOM", 30, 15)

            # 3. Create Bell Periods (Saturday..Thursday)
            r_bp = await client.post(
                "/api/v1/timetabling-exams/bell-periods",
                headers=msu_h,
                json={
                    "period_code": "L1",
                    "name_ar": "المحاضرة الأولى",
                    "name_en": "Lecture 1",
                    "apply_days": [0, 1, 2, 3, 4, 5],
                    "start_time": "08:00",
                    "end_time": "09:30",
                },
            )
            self.assertEqual(r_bp.status_code, 201, r_bp.text)
            self.assertEqual(r_bp.json()["created_count"], 6)

            # 4. Book base valid slot on Saturday 08:00-09:30 in Hall A
            r_slot1 = await client.post(
                "/api/v1/timetabling-exams/slots",
                headers=msu_h,
                json={
                    "term_label": "2026-2027-T1",
                    "room_id": hall_a_id,
                    "instructor_user_id": self.msu_admin_uid,
                    "course_code": "CS-201",
                    "course_name_ar": "تراكيب البيانات",
                    "course_name_en": "Data Structures",
                    "section_code": "CS-L2-A",
                    "slot_type": "LECTURE",
                    "day_of_week": 0,
                    "start_time": "08:00",
                    "end_time": "09:30",
                    "enrolled_count": 18,
                },
            )
            self.assertEqual(r_slot1.status_code, 201, r_slot1.text)

            # 4a. ROOM_CONFLICT (overlapping in Hall A with different instructor & section)
            r_room_conf = await client.post(
                "/api/v1/timetabling-exams/slots",
                headers=msu_h,
                json={
                    "term_label": "2026-2027-T1",
                    "room_id": hall_a_id,
                    "instructor_user_id": self.msu_inst2_uid,
                    "course_code": "CS-202",
                    "course_name_ar": "قواعد البيانات",
                    "course_name_en": "Databases",
                    "section_code": "CS-L2-B",
                    "slot_type": "LECTURE",
                    "day_of_week": 0,
                    "start_time": "08:30",
                    "end_time": "10:00",
                    "enrolled_count": 15,
                },
            )
            self.assertEqual(r_room_conf.status_code, 409, r_room_conf.text)
            self.assertEqual(r_room_conf.json()["detail"]["conflict_type"], "ROOM_CONFLICT")

            # 4b. INSTRUCTOR_CONFLICT (same instructor in Hall B at overlapping time)
            r_inst_conf = await client.post(
                "/api/v1/timetabling-exams/slots",
                headers=msu_h,
                json={
                    "term_label": "2026-2027-T1",
                    "room_id": hall_b_id,
                    "instructor_user_id": self.msu_admin_uid,
                    "course_code": "CS-301",
                    "course_name_ar": "الشبكات",
                    "course_name_en": "Networks",
                    "section_code": "CS-L3-A",
                    "slot_type": "LECTURE",
                    "day_of_week": 0,
                    "start_time": "09:00",
                    "end_time": "10:30",
                    "enrolled_count": 15,
                },
            )
            self.assertEqual(r_inst_conf.status_code, 409, r_inst_conf.text)
            self.assertEqual(r_inst_conf.json()["detail"]["conflict_type"], "INSTRUCTOR_CONFLICT")

            # 4c. SECTION_CONFLICT (same section CS-L2-A in Hall B with different instructor)
            r_sec_conf = await client.post(
                "/api/v1/timetabling-exams/slots",
                headers=msu_h,
                json={
                    "term_label": "2026-2027-T1",
                    "room_id": hall_b_id,
                    "instructor_user_id": self.msu_inst2_uid,
                    "course_code": "MATH-201",
                    "course_name_ar": "رياضيات متقطعة",
                    "course_name_en": "Discrete Math",
                    "section_code": "CS-L2-A",
                    "slot_type": "LECTURE",
                    "day_of_week": 0,
                    "start_time": "08:15",
                    "end_time": "09:15",
                    "enrolled_count": 15,
                },
            )
            self.assertEqual(r_sec_conf.status_code, 409, r_sec_conf.text)
            self.assertEqual(r_sec_conf.json()["detail"]["conflict_type"], "SECTION_CONFLICT")

            # 4d. ROOM_UNAVAILABLE (MAINTENANCE room)
            r_unavail = await client.post(
                "/api/v1/timetabling-exams/slots",
                headers=msu_h,
                json={
                    "term_label": "2026-2027-T1",
                    "room_id": maint_room_id,
                    "instructor_user_id": self.msu_inst2_uid,
                    "course_code": "ENG-101",
                    "course_name_ar": "لغة إنجليزية",
                    "course_name_en": "English 101",
                    "section_code": "ENG-A",
                    "slot_type": "LECTURE",
                    "day_of_week": 1,
                    "start_time": "08:00",
                    "end_time": "09:30",
                    "enrolled_count": 20,
                },
            )
            self.assertEqual(r_unavail.status_code, 409, r_unavail.text)
            self.assertEqual(r_unavail.json()["detail"]["conflict_type"], "ROOM_UNAVAILABLE")

            # 4e. CAPACITY_EXCEEDED (enrolled_count=25 > seating_capacity=20)
            r_cap = await client.post(
                "/api/v1/timetabling-exams/slots",
                headers=msu_h,
                json={
                    "term_label": "2026-2027-T1",
                    "room_id": hall_b_id,
                    "instructor_user_id": self.msu_inst2_uid,
                    "course_code": "CS-401",
                    "course_name_ar": "الذكاء الاصطناعي",
                    "course_name_en": "Artificial Intelligence",
                    "section_code": "CS-L4-A",
                    "slot_type": "LECTURE",
                    "day_of_week": 1,
                    "start_time": "08:00",
                    "end_time": "09:30",
                    "enrolled_count": 25,
                },
            )
            self.assertEqual(r_cap.status_code, 409, r_cap.text)
            self.assertEqual(r_cap.json()["detail"]["conflict_type"], "CAPACITY_EXCEEDED")

            # 4f. GENDER_POLICY_CONFLICT (MALE_ONLY section inside FEMALE_ONLY building)
            r_gp = await client.post(
                "/api/v1/timetabling-exams/slots",
                headers=msu_h,
                json={
                    "term_label": "2026-2027-T1",
                    "room_id": female_room_id,
                    "instructor_user_id": self.msu_inst2_uid,
                    "course_code": "ISL-101",
                    "course_name_ar": "الثقافة الإسلامية",
                    "course_name_en": "Islamic Culture",
                    "section_code": "M-101",
                    "section_gender_policy": "MALE_ONLY",
                    "slot_type": "LECTURE",
                    "day_of_week": 1,
                    "start_time": "10:00",
                    "end_time": "11:00",
                    "enrolled_count": 15,
                },
            )
            self.assertEqual(r_gp.status_code, 409, r_gp.text)
            self.assertEqual(r_gp.json()["detail"]["conflict_type"], "GENDER_POLICY_CONFLICT")

            # 5. Smart Free-Room Finder: Hall A occupied Sat 08:00-09:30, free Sat 10:00-11:30
            r_free_busy = await client.get(
                "/api/v1/timetabling-exams/free-rooms?day_of_week=0&start_time=08:30&end_time=09:00&min_capacity=15",
                headers=msu_h,
            )
            self.assertEqual(r_free_busy.status_code, 200, r_free_busy.text)
            busy_codes = {r["room_code"] for r in r_free_busy.json()["rooms"]}
            self.assertNotIn("EXAM-A", busy_codes)
            self.assertNotIn("MAINT-01", busy_codes)
            self.assertIn("EXAM-B", busy_codes)

            r_free_open = await client.get(
                "/api/v1/timetabling-exams/free-rooms?day_of_week=0&start_time=10:00&end_time=11:30&min_capacity=15",
                headers=msu_h,
            )
            self.assertEqual(r_free_open.status_code, 200, r_free_open.text)
            open_codes = {r["room_code"] for r in r_free_open.json()["rooms"]}
            self.assertIn("EXAM-A", open_codes)
            self.assertIn("EXAM-B", open_codes)

            # 6. Automated Spaced Exam-Hall Seating Engine across Hall A (exam_cap=3) & Hall B (exam_cap=3)
            student_ids = await self._seed_students(self.msu_db, count=5)
            # Pick next Sunday (dow=1) for Exam 1 so it doesn't collide with Saturday lecture
            today = date.today()
            days_ahead = (6 - today.weekday()) % 7  # Python Sunday = 6
            if days_ahead == 0:
                days_ahead = 7
            exam_date_sun = today + timedelta(days=days_ahead)

            r_ex1 = await client.post(
                "/api/v1/timetabling-exams/exam-sessions",
                headers=msu_h,
                json={
                    "term_label": "2026-2027-T1",
                    "exam_title_ar": "الاختبار النهائي لتراكيب البيانات",
                    "exam_title_en": "Data Structures Final Exam",
                    "course_code": "CS-201",
                    "exam_date": exam_date_sun.isoformat(),
                    "start_time": "09:00",
                    "end_time": "11:00",
                    "exclude_financially_held": False,
                    "exclude_deprived_dn": True,
                },
            )
            self.assertEqual(r_ex1.status_code, 201, r_ex1.text)
            exam1_id = r_ex1.json()["id"]

            r_seat = await client.post(
                f"/api/v1/timetabling-exams/exam-sessions/{exam1_id}/auto-seat",
                headers=msu_h,
                json={
                    "room_ids": [hall_a_id, hall_b_id],
                    "student_ids": student_ids,
                    "seat_prefix_mode": "ROOM_CODE",
                    "publish_and_sync_passes": True,
                },
            )
            self.assertEqual(r_seat.status_code, 200, r_seat.text)
            seat_body = r_seat.json()
            self.assertEqual(seat_body["seated_count"], 5)
            self.assertEqual(seat_body["synced_passes_count"], 5)
            self.assertEqual(seat_body["session"]["status"], "PUBLISHED")

            halls_alloc = {h["room_code"]: h["seated_count"] for h in seat_body["halls_allocated"]}
            # Strict exam_capacity=3 enforcement: 3 in Hall A, 2 overflowed cleanly to Hall B!
            self.assertEqual(halls_alloc, {"EXAM-A": 3, "EXAM-B": 2})

            # 7. Proctor assignment & double-booking rejection (HTTP 409)
            r_proc1 = await client.post(
                f"/api/v1/timetabling-exams/exam-sessions/{exam1_id}/proctors",
                headers=msu_h,
                json={
                    "room_id": hall_a_id,
                    "proctor_user_id": self.msu_admin_uid,
                    "role": "CHIEF_INVIGILATOR",
                },
            )
            self.assertEqual(r_proc1.status_code, 201, r_proc1.text)

            # Same proctor in Hall B of same session -> 409 PROCTOR_CONFLICT
            r_proc_dup = await client.post(
                f"/api/v1/timetabling-exams/exam-sessions/{exam1_id}/proctors",
                headers=msu_h,
                json={
                    "room_id": hall_b_id,
                    "proctor_user_id": self.msu_admin_uid,
                    "role": "INVIGILATOR",
                },
            )
            self.assertEqual(r_proc_dup.status_code, 409, r_proc_dup.text)
            self.assertEqual(r_proc_dup.json()["detail"]["conflict_type"], "PROCTOR_CONFLICT")

            # Overlapping exam session on same date/time -> proctor double-booked -> 409
            r_ex2 = await client.post(
                "/api/v1/timetabling-exams/exam-sessions",
                headers=msu_h,
                json={
                    "term_label": "2026-2027-T1",
                    "exam_title_ar": "اختبار الشبكات المتزامن",
                    "exam_title_en": "Concurrent Networks Exam",
                    "course_code": "CS-301",
                    "exam_date": exam_date_sun.isoformat(),
                    "start_time": "10:00",
                    "end_time": "12:00",
                },
            )
            self.assertEqual(r_ex2.status_code, 201, r_ex2.text)
            exam2_id = r_ex2.json()["id"]

            r_proc_ov = await client.post(
                f"/api/v1/timetabling-exams/exam-sessions/{exam2_id}/proctors",
                headers=msu_h,
                json={
                    "room_id": female_room_id,
                    "proctor_user_id": self.msu_admin_uid,
                    "role": "INVIGILATOR",
                },
            )
            self.assertEqual(r_proc_ov.status_code, 409, r_proc_ov.text)
            self.assertEqual(r_proc_ov.json()["detail"]["conflict_type"], "PROCTOR_CONFLICT")

            # Proctor teaching conflict (Saturday 08:00-09:30 lecture by msu_admin_uid)
            days_to_sat = (5 - today.weekday()) % 7
            if days_to_sat == 0:
                days_to_sat = 7
            exam_date_sat = today + timedelta(days=days_to_sat)
            r_ex_sat = await client.post(
                "/api/v1/timetabling-exams/exam-sessions",
                headers=msu_h,
                json={
                    "term_label": "2026-2027-T1",
                    "exam_title_ar": "اختبار السبت الصباحي",
                    "exam_title_en": "Saturday Morning Exam",
                    "course_code": "SE-305",
                    "exam_date": exam_date_sat.isoformat(),
                    "start_time": "08:30",
                    "end_time": "10:00",
                },
            )
            self.assertEqual(r_ex_sat.status_code, 201, r_ex_sat.text)
            r_proc_teach = await client.post(
                f"/api/v1/timetabling-exams/exam-sessions/{r_ex_sat.json()['id']}/proctors",
                headers=msu_h,
                json={
                    "room_id": hall_b_id,
                    "proctor_user_id": self.msu_admin_uid,
                    "role": "INVIGILATOR",
                },
            )
            self.assertEqual(r_proc_teach.status_code, 409, r_proc_teach.text)
            self.assertEqual(r_proc_teach.json()["detail"]["conflict_type"], "PROCTOR_TEACHING_CONFLICT")

            # 8. Phase-P10 Exam Gatekeeper Integration:
            #    Create EXAM_HALL_CHECKPOINT gates for Hall A and Hall B
            r_gate_a = await client.post(
                "/api/v1/facilities-security/gates",
                headers=msu_h,
                json={
                    "building_id": bld_coed_id,
                    "room_id": hall_a_id,
                    "gate_code": "GATE-EXAM-A",
                    "name_ar": "بوابة قاعة الاختبار A",
                    "name_en": "Exam Hall A Checkpoint",
                    "gate_type": "EXAM_HALL_CHECKPOINT",
                    "enforce_financial_clearance": True,
                    "enforce_deprivation_check": True,
                },
            )
            self.assertEqual(r_gate_a.status_code, 201, r_gate_a.text)
            gate_a_id = r_gate_a.json()["id"]

            r_gate_b = await client.post(
                "/api/v1/facilities-security/gates",
                headers=msu_h,
                json={
                    "building_id": bld_coed_id,
                    "room_id": hall_b_id,
                    "gate_code": "GATE-EXAM-B",
                    "name_ar": "بوابة قاعة الاختبار B",
                    "name_en": "Exam Hall B Checkpoint",
                    "gate_type": "EXAM_HALL_CHECKPOINT",
                    "enforce_financial_clearance": True,
                    "enforce_deprivation_check": True,
                },
            )
            self.assertEqual(r_gate_b.status_code, 201, r_gate_b.text)
            gate_b_id = r_gate_b.json()["id"]

            # Pick a student seated in Hall A and verify synced signed QR token at Gate B vs Gate A!
            hall_a_seat = next(s for s in seat_body["seat_assignments"] if s["room_code"] == "EXAM-A")
            self.assertIsNotNone(hall_a_seat["signed_qr_token"])
            self.assertTrue(hall_a_seat["signed_qr_token"].startswith(f"eduerp-pass://v1/{self.msu_slug}/STUDENT/"))

            # Scanning at WRONG Hall B -> DENIED_WRONG_EXAM_HALL
            r_scan_wrong = await client.post(
                f"/api/v1/facilities-security/gates/{gate_b_id}/verify-scan",
                headers=msu_h,
                json={
                    "qr_token": hall_a_seat["signed_qr_token"],
                    "direction": "ENTRY",
                    "client_event_uuid": f"p11-wrong-{self.suffix}",
                },
            )
            self.assertEqual(r_scan_wrong.status_code, 200, r_scan_wrong.text)
            self.assertFalse(r_scan_wrong.json()["allowed"])
            self.assertEqual(r_scan_wrong.json()["decision"], "DENIED_WRONG_EXAM_HALL")

            # Scanning at ASSIGNED Hall A -> GRANTED!
            r_scan_ok = await client.post(
                f"/api/v1/facilities-security/gates/{gate_a_id}/verify-scan",
                headers=msu_h,
                json={
                    "qr_token": hall_a_seat["signed_qr_token"],
                    "direction": "ENTRY",
                    "client_event_uuid": f"p11-ok-{self.suffix}",
                },
            )
            self.assertEqual(r_scan_ok.status_code, 200, r_scan_ok.text)
            self.assertTrue(r_scan_ok.json()["allowed"])
            self.assertEqual(r_scan_ok.json()["decision"], "GRANTED")

            # 9. Verify WeasyPrint Branded Bilingual PDFs return valid %PDF bytes
            r_pdf_sched = await client.get("/api/v1/timetabling-exams/schedule.pdf?locale=ar", headers=msu_h)
            self.assertEqual(r_pdf_sched.status_code, 200)
            self.assertEqual(r_pdf_sched.headers.get("content-type"), "application/pdf")
            self.assertTrue(r_pdf_sched.content.startswith(b"%PDF"))

            r_pdf_roster = await client.get(
                f"/api/v1/timetabling-exams/exam-sessions/{exam1_id}/door-roster.pdf?locale=ar",
                headers=msu_h,
            )
            self.assertEqual(r_pdf_roster.status_code, 200)
            self.assertEqual(r_pdf_roster.headers.get("content-type"), "application/pdf")
            self.assertTrue(r_pdf_roster.content.startswith(b"%PDF"))

            r_pdf_permit = await client.get(
                f"/api/v1/timetabling-exams/exam-sessions/{exam1_id}/students/{hall_a_seat['student_id']}/exam-permit.pdf?locale=ar",
                headers=msu_h,
            )
            self.assertEqual(r_pdf_permit.status_code, 200)
            self.assertEqual(r_pdf_permit.headers.get("content-type"), "application/pdf")
            self.assertTrue(r_pdf_permit.content.startswith(b"%PDF"))

            # 10. Strict Cross-Tenant Isolation (`alwaha` must see ZERO of `msu`'s slots or exam sessions)
            r_alw_slots = await client.get("/api/v1/timetabling-exams/slots", headers=alw_h)
            self.assertEqual(r_alw_slots.status_code, 200)
            self.assertEqual(len(r_alw_slots.json()), 0)

            r_alw_exams = await client.get("/api/v1/timetabling-exams/exam-sessions", headers=alw_h)
            self.assertEqual(r_alw_exams.status_code, 200)
            self.assertEqual(len(r_alw_exams.json()), 0)


if __name__ == "__main__":
    unittest.main()
