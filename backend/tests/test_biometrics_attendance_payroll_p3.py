"""Real PostgreSQL Integration Tests: Platform Refinement Phase P3 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + isolated University & K-12 Tenant DBs):
  1. Tenant migration `0035_biometrics_attendance_deprivation_and_payroll_sync` applies cleanly with audit triggers
     on all 6 new tables and RBAC permissions (`biometrics.*`, `attendance.lectures.*`, `hr.payroll_biometrics.*`).
  2. Biometric Device Registry + Real-time Webhook + ZKTeco `attlog.dat` File Import:
     - Registering a biometric terminal returns a one-time `device_api_key` + ZKTeco ADMS URL.
     - Invalid device secret is strictly rejected with HTTP 401.
     - Ingesting webhook punches AND an offline ZKTeco `attlog.dat` file for a Student and Faculty/Teacher
       reconciles both `student_attendance` and `staff_daily_attendance`, and re-submitting duplicates is
       100% idempotent (`duplicate_skipped_count > 0`, `inserted_count == 0`).
  3. Student 30-Day Monthly Presence Matrix (`YYYY-MM`) + University Exam-Deprivation (`DN`):
     - Student biometric punches populate the `YYYY-MM` Monthly Matrix + valid `.xlsx` and `%PDF-` exports.
     - University course lecture sessions trigger deterministic `WARNING_15` at >=15% absence (e.g. 2/10 = 20%)
       and `DEPRIVED_DN` at >=25% absence (e.g. 3/10 = 30%), plus valid `.xlsx` and `%PDF-` deprivation report.
  4. Biometric-Driven Monthly Salary & Payroll Engine + Double-Entry GL Posting + QR Payslip PDF:
     - Faculty/Teacher biometric punches across a month (with late minutes, 2 absent days, overtime hours, and
       extra teaching credit hours) compute exact `absence_deduction`, `lateness_deduction`,
       `overtime_and_teaching_bonus`, and `net_payable_salary`.
     - `POST /api/v1/hr/biometric-payroll/approve-and-post-gl` creates a balanced `POSTED` GL Journal Entry
       (`DR 5110`, `CR 2120`) and links `journal_entry_id`.
     - Valid `%PDF-` QR-Verified Payslip PDF & `.xlsx` Monthly Payroll export.
  5. Automated Contract Test iterating over EVERY frontend `BulkImportExportWizard` / `bulkModuleKey`
     and asserting HTTP 200 on template download and export!
"""
from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import psycopg2
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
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
import app.modules.onboarding.router as onboarding_router_mod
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
        [sys.executable, "-m", "alembic", "-c", "alembic_control.ini", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Control alembic upgrade failed:\n{proc.stdout}\n{proc.stderr}")


def _run_alembic_tenant_head(db_name: str) -> None:
    env = os.environ.copy()
    env["TENANT_DATABASE_URL"] = _db_url_for(db_name, driver="postgresql+psycopg2")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic_tenant.ini", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Tenant alembic upgrade failed:\n{proc.stdout}\n{proc.stderr}")


class BiometricsAttendancePayrollP3IntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.control_db = f"test_p3_ctrl_{self.suffix}"
        self.uni_db = f"test_p3_uni_{self.suffix}"
        self.k12_db = f"test_p3_k12_{self.suffix}"

        self.uni_slug = f"uni-p3-{self.suffix}"
        self.k12_slug = f"k12-p3-{self.suffix}"

        for dbn in (self.control_db, self.uni_db, self.k12_db):
            _create_temp_db(dbn)

        _run_alembic_control_head(self.control_db)
        _run_alembic_tenant_head(self.uni_db)
        _run_alembic_tenant_head(self.k12_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.uni_db),
            tenant_slug=self.uni_slug,
            name_en="Modern Sciences University P3",
            name_ar="جامعة العلوم الحديثة P3",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.k12_db),
            tenant_slug=self.k12_slug,
            name_en="Al-Waha Modern School P3",
            name_ar="مدرسة الواحة الحديثة P3",
            institution_type="K12_SCHOOL",
            institution_sector="PRIVATE",
        )

        self._orig_ctrl_engine = tenancy_mod.control_engine
        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_billing_sm = billing_gate_mod.ControlSessionLocal
        self._orig_onb_sm = onboarding_router_mod.ControlSessionLocal

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.control_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)
        tenancy_mod.control_engine = self.test_ctrl_engine
        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        onboarding_router_mod.ControlSessionLocal = self.test_ctrl_sm

        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(u.password or "")

        async with self.test_ctrl_sm() as cdb:
            for slug, dbn, name_en, name_ar, itype in (
                (self.uni_slug, self.uni_db, "Modern Sciences University P3", "جامعة العلوم الحديثة P3", "COLLEGE_UNIVERSITY"),
                (self.k12_slug, self.k12_db, "Al-Waha Modern School P3", "مدرسة الواحة الحديثة P3", "K12_SCHOOL"),
            ):
                tid = (
                    await cdb.execute(
                        text(
                            """
                            INSERT INTO tenants (
                                slug, name_en, name_ar,
                                institution_type, institution_sector,
                                deployment_mode, db_provisioning_mode,
                                db_host, db_port, db_name, db_user, db_password_encrypted, db_ssl_mode,
                                status, enabled_modules, workspace_policy_json,
                                default_locale, currency_code, schema_version,
                                branding_config, hide_platform_branding
                            )
                            VALUES (
                                :slug, :en, :ar,
                                :itype, 'PRIVATE', 'CLOUD', 'MANAGED_CLUSTER',
                                :host, :port, :dbname, :dbuser, :dbpwd, 'disable',
                                'ACTIVE', '{}'::jsonb, '{}'::jsonb,
                                'ar', 'YER', '0035_biometrics_attendance_deprivation_and_payroll_sync',
                                '{}'::jsonb, FALSE
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "slug": slug,
                            "en": name_en,
                            "ar": name_ar,
                            "itype": itype,
                            "host": u.host or "127.0.0.1",
                            "port": int(u.port or 5432),
                            "dbname": dbn,
                            "dbuser": u.username,
                            "dbpwd": enc_pwd,
                        },
                    )
                ).scalar_one()
                if slug == self.uni_slug:
                    self.uni_tid = tid
                else:
                    self.k12_tid = tid
            await cdb.commit()

        self.uni_token = await self._make_admin_token(self.uni_db, self.uni_tid, self.uni_slug)
        self.k12_token = await self._make_admin_token(self.k12_db, self.k12_tid, self.k12_slug)

    async def _make_admin_token(self, db_name: str, tid: str, slug: str) -> str:
        eng = create_async_engine(_db_url_for(db_name), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
        try:
            async with eng.begin() as conn:
                row = (
                    await conn.execute(
                        text(
                            """
                            SELECT u.id::text AS uid
                            FROM users u
                            JOIN user_role_assignments ur ON ur.user_id = u.id
                            JOIN roles r ON r.id = ur.role_id
                            WHERE r.code = 'SUPER_ADMIN'
                            LIMIT 1
                            """
                        )
                    )
                ).mappings().first()
                if row:
                    uid = row["uid"]
                else:
                    uid = str(uuid4())
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (id, username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES (CAST(:id AS uuid), :un, :em, :ph, 'Admin', 'مدير', TRUE)
                            """
                        ),
                        {
                            "id": uid,
                            "un": f"adm_{self.suffix}",
                            "em": f"admin@{slug}.edu-ye.online",
                            "ph": hash_password("TestPass123!"),
                        },
                    )
                    rid = (await conn.execute(text("SELECT id::text FROM roles WHERE code = 'SUPER_ADMIN' LIMIT 1"))).scalar_one()
                    await conn.execute(
                        text("INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:u AS uuid), CAST(:r AS uuid), NULL) ON CONFLICT DO NOTHING"),
                        {"u": uid, "r": rid},
                    )
            token, _, _ = create_access_token(
                user_id=uid,
                tenant_id=tid,
                campus_ids=[],
                roles=["SUPER_ADMIN"],
            )
            return token
        finally:
            await eng.dispose()

    async def asyncTearDown(self) -> None:
        # Strict Test-Pool Hygiene: invalidate caches BEFORE dispose_all_engines()!
        for slug in (self.uni_slug, self.k12_slug):
            try:
                await invalidate_tenant_cache(slug, None)
            except Exception:
                pass
        await dispose_all_engines()

        tenancy_mod.control_engine = self._orig_ctrl_engine
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_sm
        onboarding_router_mod.ControlSessionLocal = self._orig_onb_sm
        await self.test_ctrl_engine.dispose()

        for dbn in (self.uni_db, self.k12_db, self.control_db):
            _drop_temp_db(dbn)

    def _headers(self, slug: str, token: str) -> dict[str, str]:
        return {
            "Host": f"{slug}.edu-ye.online",
            "Authorization": f"Bearer {token}",
            "X-Requested-With": "school-erp-web",
        }

    async def test_phase_p3_biometrics_matrix_deprivation_payroll_gl_and_bulk_contract(self) -> None:
        # ------------------------------------------------------------------
        # 0. Verify Migration 0035 Head, Audit Triggers, and GL Account 2120
        # ------------------------------------------------------------------
        uni_eng = create_async_engine(_db_url_for(self.uni_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
        try:
            async with uni_eng.begin() as conn:
                ver = (await conn.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
                self.assertIn(
                    ver,
                    {
                        "0035_biometrics_attendance_deprivation_and_payroll_sync",
                        "0036_user_profiles_avatars_and_password_recovery",
                        "0037_tenant_payment_methods_and_payment_submissions",
                        "0038_oxengl_org_hierarchy_and_api_keys",
                        "0039_facilities_and_campus_security",
                        "0040_timetabling_and_exam_seating",
                        "0041_digital_clearance_and_document_release",
                        "0042_transport_library_dorms_and_clinic",
                        "0043_academic_hr_workload_and_payroll_gl",
                        "0044_fixed_assets_custody_store_and_qr_maintenance",
                    },
                )
                for tbl in (
                    "biometric_devices",
                    "biometric_raw_punches",
                    "staff_daily_attendance",
                    "payroll_attendance_summaries",
                    "course_lecture_attendance_sessions",
                    "course_lecture_attendance_records",
                ):
                    cnt = int(
                        (
                            await conn.execute(
                                text(
                                    """
                                    SELECT COUNT(*) FROM pg_trigger t
                                    JOIN pg_class c ON c.oid = t.tgrelid
                                    WHERE c.relname = :tbl AND t.tgname = :tg
                                    """
                                ),
                                {"tbl": tbl, "tg": f"trg_audit_{tbl}"},
                            )
                        ).scalar_one()
                    )
                    self.assertEqual(cnt, 1, f"Missing audit trigger on {tbl}")

                # Seed 2 University students + 1 subject course for DN & matrix tests
                campus_id = (await conn.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
                ay_id = (await conn.execute(text("SELECT id::text FROM academic_years LIMIT 1"))).scalar_one()
                pg_id = (await conn.execute(text("SELECT id::text FROM programs_or_grades LIMIT 1"))).scalar_one()
                sec_id = (await conn.execute(text("SELECT id::text FROM sections LIMIT 1"))).scalar_one()

                stu_a_id = str(uuid4())
                stu_b_id = str(uuid4())
                for sid, adm, name_en, name_ar, enroll_id in (
                    (stu_a_id, "202610101", "Omar Al-Mansoor", "عمر المنصور", "STU-101"),
                    (stu_b_id, "202610102", "Noor Al-Haddad", "نور الحداد", "STU-102"),
                ):
                    await conn.execute(
                        text(
                            """
                            INSERT INTO students (
                                id, admission_no, full_name_en, full_name_ar,
                                date_of_birth, gender, qr_badge_token, status,
                                biometric_enroll_id
                            )
                            VALUES (
                                CAST(:id AS uuid), :adm, :en, :ar,
                                DATE '2005-05-10', 'MALE', :qr, 'ACTIVE', :bio
                            )
                            """
                        ),
                        {"id": sid, "adm": adm, "en": name_en, "ar": name_ar, "qr": f"QR-{adm}", "bio": enroll_id},
                    )
                    await conn.execute(
                        text(
                            """
                            INSERT INTO student_enrollments (
                                student_id, campus_id, academic_year_id, program_grade_id, section_id, enrollment_status
                            )
                            VALUES (
                                CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay AS uuid),
                                CAST(:pg AS uuid), CAST(:sec AS uuid), 'ENROLLED'
                            )
                            """
                        ),
                        {"sid": sid, "cid": campus_id, "ay": ay_id, "pg": pg_id, "sec": sec_id},
                    )

                course_id = str(uuid4())
                await conn.execute(
                    text(
                        """
                        INSERT INTO subjects_courses (id, program_grade_id, code, name_en, name_ar, credit_hours)
                        VALUES (CAST(:id AS uuid), CAST(:pg AS uuid), 'CS301', 'Algorithms', 'الخوارزميات', 3.00)
                        """
                    ),
                    {"id": course_id, "pg": pg_id},
                )
        finally:
            await uni_eng.dispose()

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            uni_hdr = self._headers(self.uni_slug, self.uni_token)
            k12_hdr = self._headers(self.k12_slug, self.k12_token)

            # ------------------------------------------------------------------
            # 1. Create Faculty Member with Biometric Enroll ID & Shift/Rates
            # ------------------------------------------------------------------
            stf_res = await client.post(
                "/api/v1/hr/staff",
                headers=uni_hdr,
                json={
                    "email": "dr.saleh@msu.edu-ye.online",
                    "full_name_en": "Dr. Saleh Al-Yemeni",
                    "full_name_ar": "د. صالح اليمني",
                    "designation_en": "Assistant Professor",
                    "designation_ar": "أستاذ مساعد",
                    "academic_rank": "ASST_PROFESSOR",
                    "contract_type": "FULL_TIME",
                    "basic_salary": 260000,
                    "allowances_json": {"housing": 20000},
                    "biometric_enroll_id": "FAC-201",
                    "shift_start_time": "08:00",
                    "shift_end_time": "14:00",
                    "grace_minutes": 15,
                    "working_days_per_month": 26,
                    "hourly_overtime_rate": 5000,
                    "credit_hour_teaching_rate": 10000,
                },
            )
            self.assertEqual(stf_res.status_code, 201, stf_res.text)
            faculty_id = stf_res.json()["id"]
            self.assertEqual(stf_res.json()["biometric_enroll_id"], "FAC-201")
            self.assertEqual(stf_res.json()["academic_rank"], "ASST_PROFESSOR")

            # ------------------------------------------------------------------
            # 2. Register Biometric Terminal -> Test Invalid Secret (401) ->
            #    Ingest Webhook Punches + ZKTeco attlog.dat (Idempotency)
            # ------------------------------------------------------------------
            dev_res = await client.post(
                "/api/v1/biometrics/devices",
                headers=uni_hdr,
                json={
                    "device_code": "HALL-A1",
                    "device_name": "Lecture Hall A1 Terminal",
                    "vendor_protocol": "ZKTECO_ADMS",
                    "location_type": "LECTURE_HALL",
                    "serial_number": "ZK-MSU-001",
                },
            )
            self.assertEqual(dev_res.status_code, 201, dev_res.text)
            dev_body = dev_res.json()
            device_id = dev_body["id"]
            api_key = dev_body["device_api_key"]
            self.assertTrue(api_key.startswith("bio_"))
            self.assertIn("/api/v1/biometrics/iclock/cdata", dev_body["zkteco_adms_url"])

            # Invalid device secret must return 401
            bad_wh = await client.post(
                "/api/v1/biometrics/webhook/punches",
                headers={"Host": f"{self.uni_slug}.edu-ye.online", "X-Device-Key": "bio_invalid_wrong_secret"},
                json={
                    "device_code": "HALL-A1",
                    "punches": [
                        {"biometric_enroll_id": "STU-101", "punch_timestamp": "2026-10-05T07:55:00Z", "punch_direction": "IN"}
                    ],
                },
            )
            self.assertEqual(bad_wh.status_code, 401, bad_wh.text)

            # Valid webhook push: Student STU-101 on time (07:55), Faculty FAC-201 late (08:45 -> 30m late beyond 08:15 grace) + OUT 16:00 (2h OT)
            ok_wh = await client.post(
                "/api/v1/biometrics/webhook/punches",
                headers={"Host": f"{self.uni_slug}.edu-ye.online", "X-Device-Key": api_key},
                json={
                    "device_code": "HALL-A1",
                    "punches": [
                        {"biometric_enroll_id": "STU-101", "punch_timestamp": "2026-10-05T07:55:00Z", "punch_direction": "IN", "verify_mode": "FINGERPRINT"},
                        {"biometric_enroll_id": "FAC-201", "punch_timestamp": "2026-10-05T08:45:00Z", "punch_direction": "IN", "verify_mode": "FACE"},
                        {"biometric_enroll_id": "FAC-201", "punch_timestamp": "2026-10-05T16:00:00Z", "punch_direction": "OUT", "verify_mode": "FACE"},
                    ],
                },
            )
            self.assertEqual(ok_wh.status_code, 200, ok_wh.text)
            wh_data = ok_wh.json()
            self.assertEqual(wh_data["inserted_count"], 3)
            self.assertEqual(wh_data["reconciled_students"], 1)
            self.assertEqual(wh_data["reconciled_staff"], 1)

            # Re-sending identical webhook payload -> 100% deduplicated!
            dup_wh = await client.post(
                "/api/v1/biometrics/webhook/punches",
                headers={"Host": f"{self.uni_slug}.edu-ye.online", "X-Device-Key": api_key},
                json={
                    "device_code": "HALL-A1",
                    "punches": [
                        {"biometric_enroll_id": "STU-101", "punch_timestamp": "2026-10-05T07:55:00Z", "punch_direction": "IN", "verify_mode": "FINGERPRINT"},
                    ],
                },
            )
            self.assertEqual(dup_wh.status_code, 200)
            self.assertEqual(dup_wh.json()["inserted_count"], 0)
            self.assertEqual(dup_wh.json()["duplicate_skipped_count"], 1)

            # Offline USB ZKTeco attlog.dat import (Day 6: STU-101 late 08:30, FAC-201 08:00-14:00)
            attlog_content = (
                "STU-101\t2026-10-06 08:30:00\t0\t1\t0\t0\n"
                "FAC-201\t2026-10-06 08:00:00\t0\t1\t0\t0\n"
                "FAC-201\t2026-10-06 14:00:00\t1\t1\t0\t0\n"
            ).encode("utf-8")
            imp1 = await client.post(
                "/api/v1/biometrics/punches/import-file",
                headers=uni_hdr,
                files={"file": ("attlog.dat", attlog_content, "text/plain")},
                data={"device_id": device_id},
            )
            self.assertEqual(imp1.status_code, 200, imp1.text)
            self.assertEqual(imp1.json()["inserted_count"], 3)
            self.assertEqual(imp1.json()["duplicate_skipped_count"], 0)

            # Re-importing the exact same attlog.dat file -> 3 duplicates skipped!
            imp2 = await client.post(
                "/api/v1/biometrics/punches/import-file",
                headers=uni_hdr,
                files={"file": ("attlog.dat", attlog_content, "text/plain")},
                data={"device_id": device_id},
            )
            self.assertEqual(imp2.status_code, 200)
            self.assertEqual(imp2.json()["inserted_count"], 0)
            self.assertEqual(imp2.json()["duplicate_skipped_count"], 3)

            # ------------------------------------------------------------------
            # 3. Verify 30-Day Student Monthly Matrix + XLSX & PDF Exports
            # ------------------------------------------------------------------
            mat_res = await client.get(
                "/api/v1/academics/attendance/monthly-matrix?year_month=2026-10",
                headers=uni_hdr,
            )
            self.assertEqual(mat_res.status_code, 200, mat_res.text)
            mat = mat_res.json()
            self.assertEqual(mat["days_in_month"], 31)
            stu_a_row = next(r for r in mat["rows"] if r["student_id"] == stu_a_id)
            self.assertEqual(stu_a_row["daily_statuses"]["05"], "P")
            self.assertEqual(stu_a_row["daily_statuses"]["06"], "L")
            self.assertEqual(stu_a_row["present_count"], 1)
            self.assertEqual(stu_a_row["late_count"], 1)

            mat_xlsx = await client.get(
                "/api/v1/academics/attendance/monthly-matrix/export?year_month=2026-10&format=xlsx",
                headers=uni_hdr,
            )
            self.assertEqual(mat_xlsx.status_code, 200)
            wb_mat = load_workbook(io.BytesIO(mat_xlsx.content))
            self.assertGreaterEqual(wb_mat.active.max_row, 2)

            mat_pdf = await client.get(
                "/api/v1/academics/attendance/monthly-matrix/export?year_month=2026-10&format=pdf",
                headers=uni_hdr,
            )
            self.assertEqual(mat_pdf.status_code, 200)
            self.assertTrue(mat_pdf.content.startswith(b"%PDF-"))

            # ------------------------------------------------------------------
            # 4. University Course Lecture Sessions -> Deterministic WARNING_15 & DEPRIVED_DN
            #    Create 10 sessions:
            #      - STU-101 absent in 2/10 (20.0%) -> WARNING_15
            #      - STU-102 absent in 3/10 (30.0%) -> DEPRIVED_DN
            # ------------------------------------------------------------------
            for idx in range(1, 11):
                s_res = await client.post(
                    "/api/v1/academics/lecture-attendance/sessions",
                    headers=uni_hdr,
                    json={
                        "subject_course_id": course_id,
                        "program_grade_id": pg_id,
                        "section_id": sec_id,
                        "session_date": f"2026-10-{idx:02d}",
                        "session_type": "LECTURE",
                        "topic_title": f"Lecture {idx}",
                        "contact_hours": 2,
                    },
                )
                self.assertEqual(s_res.status_code, 201, s_res.text)
                lec_sid = s_res.json()["id"]

                exceptions = []
                if idx <= 2:
                    exceptions.append({"student_id": stu_a_id, "status": "ABSENT"})
                if idx <= 3:
                    exceptions.append({"student_id": stu_b_id, "status": "ABSENT"})

                mk_res = await client.post(
                    f"/api/v1/academics/lecture-attendance/sessions/{lec_sid}/mark-bulk",
                    headers=uni_hdr,
                    json={"mark_all_present": True, "exceptions": exceptions},
                )
                self.assertEqual(mk_res.status_code, 200, mk_res.text)

            dn_res = await client.get(
                f"/api/v1/academics/lecture-attendance/deprivation-report?subject_course_id={course_id}",
                headers=uni_hdr,
            )
            self.assertEqual(dn_res.status_code, 200, dn_res.text)
            dn_data = dn_res.json()
            self.assertEqual(dn_data["summary"]["warning_15"], 1)
            self.assertEqual(dn_data["summary"]["deprived_dn"], 1)

            dn_a = next(r for r in dn_data["rows"] if r["student_id"] == stu_a_id)
            dn_b = next(r for r in dn_data["rows"] if r["student_id"] == stu_b_id)
            self.assertEqual(dn_a["absence_percent"], 20.0)
            self.assertEqual(dn_a["deprivation_status"], "WARNING_15")
            self.assertEqual(dn_b["absence_percent"], 30.0)
            self.assertEqual(dn_b["deprivation_status"], "DEPRIVED_DN")

            dn_xlsx = await client.get(
                f"/api/v1/academics/lecture-attendance/deprivation-report/export?format=xlsx&subject_course_id={course_id}",
                headers=uni_hdr,
            )
            self.assertEqual(dn_xlsx.status_code, 200)
            wb_dn = load_workbook(io.BytesIO(dn_xlsx.content))
            self.assertGreaterEqual(wb_dn.active.max_row, 3)

            dn_pdf = await client.get(
                f"/api/v1/academics/lecture-attendance/deprivation-report/export?format=pdf&subject_course_id={course_id}",
                headers=uni_hdr,
            )
            self.assertEqual(dn_pdf.status_code, 200)
            self.assertTrue(dn_pdf.content.startswith(b"%PDF-"))

            # ------------------------------------------------------------------
            # 5. Biometric Payroll Calculation -> Exact Math -> Balanced GL Post ->
            #    QR Payslip PDF & XLSX Export
            #    FAC-201 math:
            #      base_salary = 260,000, working_days = 26 => daily_rate = 10,000
            #      allowances = 20,000
            #      shift_duration = 08:00-14:00 = 360 min
            #      Day 05: 30m late, 120m (2.0h) overtime
            #      Day 07 & Day 08: manually overridden to ABSENT (2 absent days)
            #      extra_teaching_credit_hours = 4.0 * 10,000 = 40,000
            #      overtime bonus = 2.0 * 5,000 = 10,000 => total bonus = 50,000
            #      absence_deduction = 2 * 10,000 = 20,000
            #      lateness_deduction = round((30 / 360) * 10,000, 2) = 833.33
            #      net_payable_salary = 260,000 + 20,000 + 50,000 - 20,000 - 833.33 = 309,166.67
            # ------------------------------------------------------------------
            for abs_dt in ("2026-10-07", "2026-10-08"):
                ov = await client.patch(
                    f"/api/v1/hr/biometric-payroll/staff-daily/{faculty_id}/{abs_dt}",
                    headers=uni_hdr,
                    json={"status": "ABSENT", "notes": "Unexcused absence"},
                )
                self.assertEqual(ov.status_code, 200, ov.text)

            calc_res = await client.post(
                "/api/v1/hr/biometric-payroll/calculate-month",
                headers=uni_hdr,
                json={
                    "year_month": "2026-10",
                    "mark_unpunched_weekdays_absent": False,
                    "apply_lateness_deduction": True,
                    "extra_teaching_credit_hours_by_staff": {faculty_id: 4},
                },
            )
            self.assertEqual(calc_res.status_code, 200, calc_res.text)
            fac_sum = next(s for s in calc_res.json()["summaries"] if s["staff_id"] == faculty_id)
            self.assertEqual(fac_sum["present_days"], 2)
            self.assertEqual(fac_sum["absent_days"], 2)
            self.assertEqual(fac_sum["total_late_minutes"], 30)
            self.assertEqual(fac_sum["total_overtime_hours"], 2.0)
            self.assertEqual(fac_sum["extra_teaching_credit_hours"], 4.0)
            self.assertEqual(fac_sum["absence_deduction"], 20000.0)
            self.assertEqual(fac_sum["lateness_deduction"], 833.33)
            self.assertEqual(fac_sum["overtime_and_teaching_bonus"], 50000.0)
            self.assertEqual(fac_sum["net_payable_salary"], 309166.67)

            # Approve & Post to GL (DR 5110 / CR 2120)
            post_res = await client.post(
                "/api/v1/hr/biometric-payroll/approve-and-post-gl",
                headers=uni_hdr,
                json={"year_month": "2026-10", "credit_account_code": "2120"},
            )
            self.assertEqual(post_res.status_code, 200, post_res.text)
            post_body = post_res.json()
            self.assertEqual(post_body["status"], "POSTED_GL")
            self.assertEqual(post_body["journal_status"], "POSTED")
            je_id = post_body["journal_entry_id"]
            self.assertIsNotNone(je_id)

            # Verify balanced double-entry journal entry in PostgreSQL
            uni_eng2 = create_async_engine(_db_url_for(self.uni_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
            try:
                async with uni_eng2.begin() as conn:
                    je_check = (
                        await conn.execute(
                            text(
                                """
                                SELECT je.status,
                                       SUM(jl.debit) AS total_dr,
                                       SUM(jl.credit) AS total_cr,
                                       ARRAY_AGG(ga.code ORDER BY ga.code) AS codes
                                FROM journal_entries je
                                JOIN journal_lines jl ON jl.journal_entry_id = je.id
                                JOIN gl_accounts ga ON ga.id = jl.account_id
                                WHERE je.id = CAST(:id AS uuid)
                                GROUP BY je.status
                                """
                            ),
                            {"id": je_id},
                        )
                    ).mappings().one()
                    self.assertEqual(je_check["status"], "POSTED")
                    self.assertEqual(Decimal(str(je_check["total_dr"])), Decimal(str(je_check["total_cr"])))
                    self.assertGreaterEqual(Decimal(str(je_check["total_dr"])), Decimal("309166.67"))
                    self.assertEqual(set(je_check["codes"]), {"2120", "5110"})
            finally:
                await uni_eng2.dispose()

            # Download QR-Verified Payslip PDF & Monthly Payroll XLSX
            slip_pdf = await client.get(
                f"/api/v1/hr/biometric-payroll/payslip/{fac_sum['id']}/pdf?locale=ar",
                headers=uni_hdr,
            )
            self.assertEqual(slip_pdf.status_code, 200, slip_pdf.text)
            self.assertTrue(slip_pdf.content.startswith(b"%PDF-"))

            pay_xlsx = await client.get(
                "/api/v1/hr/biometric-payroll/export?year_month=2026-10&format=xlsx",
                headers=uni_hdr,
            )
            self.assertEqual(pay_xlsx.status_code, 200)
            wb_pay = load_workbook(io.BytesIO(pay_xlsx.content))
            self.assertGreaterEqual(wb_pay.active.max_row, 2)

            # ------------------------------------------------------------------
            # 6. Automated Contract Test: Every Frontend BulkImportExportWizard
            #    moduleKey MUST return HTTP 200 on /templates/{key} & /export/{key}!
            # ------------------------------------------------------------------
            fe_keys: set[str] = set()
            for tsx_path in (REPO_ROOT / "frontend" / "src" / "components").rglob("*.tsx"):
                src = tsx_path.read_text(encoding="utf-8")
                for m in re.finditer(r'(?:bulkModuleKey|initialModule)="([a-z0-9_]+)"', src):
                    fe_keys.add(m.group(1))
            self.assertGreaterEqual(len(fe_keys), 12)

            for mod_key in sorted(fe_keys):
                tpl_resp = await client.get(
                    f"/api/v1/documents/bulk/templates/{mod_key}?format=XLSX",
                    headers=k12_hdr,
                )
                self.assertEqual(
                    tpl_resp.status_code,
                    200,
                    f"Bulk template failed for moduleKey={mod_key}: {tpl_resp.status_code} {tpl_resp.text[:200]}",
                )
                exp_resp = await client.post(
                    f"/api/v1/documents/bulk/export/{mod_key}",
                    headers=k12_hdr,
                    json={"format": "XLSX"},
                )
                self.assertEqual(
                    exp_resp.status_code,
                    200,
                    f"Bulk export failed for moduleKey={mod_key}: {exp_resp.status_code} {exp_resp.text[:200]}",
                )


if __name__ == "__main__":
    unittest.main()
