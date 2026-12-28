"""Real PostgreSQL Integration Tests: Platform Refinement Phase P14 (ZERO Mocks).

Verifies end-to-end against isolated live PostgreSQL databases (Control Plane `0014` +
isolated University `msu` & K-12 `alwaha` Tenant DBs at rev `0044_fixed_assets_custody_store_and_qr_maintenance`):
  1. Tenant migration head `0044_fixed_assets_custody_store_and_qr_maintenance`, table count parity,
     audit triggers on all 4 new tables, and sector-adaptive terminology (`COLLEGE_UNIVERSITY` vs `K12_SCHOOL`).
  2. Live Phase-P11 Timetable Workload Sync & Automated Monthly Payroll Calculation:
     - `FULL_TIME_SALARIED` faculty with Phase-P11 timetable slots exceeding `weekly_quorum_hours`
       computes exact monthly overload hours (`(15 - 12) * 4 = 12h`) and exact overload pay.
     - `VISITING_HOURLY` lecturer with Phase-P11 timetable slots computes exact hourly teaching pay
       (`6 * 4 = 24h * hourly_rate`).
     - Monthly attendance absence, statutory tax/social-insurance, bonus, and advance deductions
       compute exact `net_pay`, and `total_gross - total_deductions == total_net`.
  3. Balanced Double-Entry Payroll-to-GL Posting:
     - `POST /api/v1/academic-hr-payroll/runs/{id}/post-to-gl` writes a real balanced `POSTED`
       double-entry journal into `journal_entries` / `journal_lines` (`SUM(debit) == SUM(credit)`
       across `5200`, `5205`, `2120`, `2200`), persists immutable `gl_journal_ref` & `gl_journal_payload`,
       and transitions run status to `POSTED_TO_GL`.
     - Duplicate replay returns `409 PAYROLL_ALREADY_POSTED`; recalculating a posted run returns `409`.
  4. WeasyPrint Branded Bilingual PDFs:
     - `GET /runs/{id}/payroll-sheet.pdf` and `GET /payslips/{payslip_id}/payslip.pdf` return valid `%PDF-` bytes.
  5. Strict RBAC Enforcement & Cross-Tenant Isolation across `msu` and `alwaha`.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from decimal import Decimal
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


class TestAcademicHrAndPayrollP14(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p14_ctrl_{self.suffix}"
        self.msu_db = f"test_p14_msu_{self.suffix}"
        self.alwaha_db = f"test_p14_alwaha_{self.suffix}"
        self.msu_slug = f"msu-p14-{self.suffix}"
        self.alwaha_slug = f"alwaha-p14-{self.suffix}"

        for dbn in (self.ctrl_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University P14",
            name_ar="الجامعة التخصصية الحديثة P14",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            name_en="Al-Waha International School P14",
            name_ar="مدارس الواحة الدولية P14",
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
                            :slug, 'Modern Specialized University P14', 'الجامعة التخصصية الحديثة P14',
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
                            :slug, 'Al-Waha International School P14', 'مدارس الواحة الدولية P14',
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
        self.msu_sm = async_sessionmaker(self.msu_engine, expire_on_commit=False)

        self.alwaha_engine = create_async_engine(
            _db_url_for(self.alwaha_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.alwaha_sm = async_sessionmaker(self.alwaha_engine, expire_on_commit=False)

        # Create users on MSU: Admin, Full-Time Faculty, Visiting Lecturer, Student
        self.msu_admin_uid = await self._ensure_user(
            self.msu_sm, username="msu_admin", name_ar="مدير الجامعة", name_en="MSU Admin", role_code="SUPER_ADMIN"
        )
        self.msu_ft_uid = await self._ensure_user(
            self.msu_sm, username="dr_ft_cs", name_ar="د. طارق السالمي", name_en="Dr. Tariq Al-Salmi", role_code="TEACHER"
        )
        self.msu_vis_uid = await self._ensure_user(
            self.msu_sm, username="dr_vis_med", name_ar="د. ريم العمري", name_en="Dr. Reem Al-Amri", role_code="TEACHER"
        )
        self.msu_stu_uid = await self._ensure_user(
            self.msu_sm, username="msu_student_p14", name_ar="طالب جامعي", name_en="MSU Student", role_code="STUDENT"
        )

        # Create Admin on Al-Waha
        self.alwaha_admin_uid = await self._ensure_user(
            self.alwaha_sm, username="alwaha_admin", name_ar="مدير الواحة", name_en="Al-Waha Admin", role_code="SUPER_ADMIN"
        )

        self.msu_admin_token, _, _ = create_access_token(
            user_id=self.msu_admin_uid, tenant_id=self.msu_tid, campus_ids=[], roles=["SUPER_ADMIN"]
        )
        self.msu_teacher_token, _, _ = create_access_token(
            user_id=self.msu_ft_uid, tenant_id=self.msu_tid, campus_ids=[], roles=["TEACHER"]
        )
        self.msu_student_token, _, _ = create_access_token(
            user_id=self.msu_stu_uid, tenant_id=self.msu_tid, campus_ids=[], roles=["STUDENT"]
        )
        self.alwaha_admin_token, _, _ = create_access_token(
            user_id=self.alwaha_admin_uid, tenant_id=self.alwaha_tid, campus_ids=[], roles=["SUPER_ADMIN"]
        )

    async def _ensure_user(
        self, sm, *, username: str, name_ar: str, name_en: str, role_code: str
    ) -> str:
        async with sm() as db:
            uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (username, email, password_hash, full_name_ar, full_name_en, is_active)
                        VALUES (:un, :em, :ph, :ar, :en, TRUE)
                        RETURNING id::text
                        """
                    ),
                    {
                        "un": username,
                        "em": f"{username}@test.edu-ye.online",
                        "ph": hash_password("TestPass123!"),
                        "ar": name_ar,
                        "en": name_en,
                    },
                )
            ).scalar_one()
            rid = (
                await db.execute(text("SELECT id::text FROM roles WHERE code = :rc LIMIT 1"), {"rc": role_code})
            ).scalar_one_or_none()
            if rid:
                await db.execute(
                    text(
                        """
                        INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                        VALUES (CAST(:u AS uuid), CAST(:r AS uuid), NULL)
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"u": uid, "r": rid},
                )
            await db.commit()
            return uid

    async def asyncTearDown(self) -> None:
        # Strict Test-Pool Hygiene: invalidate caches BEFORE dispose_all_engines()!
        for slug in (self.msu_slug, self.alwaha_slug):
            try:
                await invalidate_tenant_cache(slug, None)
            except Exception:
                pass
        await dispose_all_engines()

        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm

        await self.msu_engine.dispose()
        await self.alwaha_engine.dispose()
        await self.test_ctrl_engine.dispose()

        for dbn in (self.msu_db, self.alwaha_db, self.ctrl_db):
            _drop_temp_db(dbn)

    async def test_e2e_academic_hr_workload_payroll_gl_pdfs_rbac_and_isolation(self) -> None:
        msu_admin_hdr = {"Host": f"{self.msu_slug}.edu-ye.online", "Authorization": f"Bearer {self.msu_admin_token}"}
        msu_teacher_hdr = {"Host": f"{self.msu_slug}.edu-ye.online", "Authorization": f"Bearer {self.msu_teacher_token}"}
        msu_student_hdr = {"Host": f"{self.msu_slug}.edu-ye.online", "Authorization": f"Bearer {self.msu_student_token}"}
        alwaha_admin_hdr = {"Host": f"{self.alwaha_slug}.edu-ye.online", "Authorization": f"Bearer {self.alwaha_admin_token}"}

        # ------------------------------------------------------------------
        # 1. Verify Migration 0043 Audit Triggers & Seed Phase-P11 Timetable Slots
        # ------------------------------------------------------------------
        async with self.msu_sm() as db:
            for tbl in (
                "hr_staff_contracts",
                "hr_staff_attendance_adjustments",
                "hr_payroll_runs",
                "hr_payslip_items",
            ):
                cnt = int(
                    (
                        await db.execute(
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

            # Clean any pre-seeded contracts so our payroll calculation math is exact
            await db.execute(text("DELETE FROM hr_staff_contracts"))
            # Seed a building + room + Phase-P11 timetable slots
            bldg_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO facility_buildings (code, name_ar, name_en, gender_policy)
                        VALUES ('BLDG-P14', 'مبنى الهندسة P14', 'Engineering Building P14', 'COED')
                        RETURNING id::text
                        """
                    )
                )
            ).scalar_one()
            room_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO facility_rooms (
                            building_id, room_code, name_ar, name_en, room_type,
                            seating_capacity, exam_capacity
                        )
                        VALUES (
                            CAST(:bid AS uuid), 'HALL-P14-1', 'قاعة 101', 'Hall 101', 'LECTURE_HALL',
                            60, 30
                        )
                        RETURNING id::text
                        """
                    ),
                    {"bid": bldg_id},
                )
            ).scalar_one()

            # Full-Time Faculty (`msu_ft_uid`): 5 active slots × 3h = 15.00 scheduled weekly hours
            for day_idx in range(5):
                await db.execute(
                    text(
                        """
                        INSERT INTO timetable_schedule_slots (
                            term_label, room_id, instructor_user_id,
                            course_code, course_name_ar, course_name_en,
                            section_code, slot_type, day_of_week, start_time, end_time, status
                        )
                        VALUES (
                            '2026-2027-T1', CAST(:rid AS uuid), CAST(:uid AS uuid),
                            :cc, 'خوارزميات متقدمة', 'Advanced Algorithms',
                            'SEC-A', 'LECTURE', :dow, TIME '08:00', TIME '11:00', 'ACTIVE'
                        )
                        """
                    ),
                    {"rid": room_id, "uid": self.msu_ft_uid, "cc": f"CS-40{day_idx+1}", "dow": day_idx},
                )

            # Add 1 CANCELLED slot for FT faculty to prove CANCELLED slots are excluded!
            await db.execute(
                text(
                    """
                    INSERT INTO timetable_schedule_slots (
                        term_label, room_id, instructor_user_id,
                        course_code, course_name_ar, course_name_en,
                        section_code, slot_type, day_of_week, start_time, end_time, status
                    )
                    VALUES (
                        '2026-2027-T1', CAST(:rid AS uuid), CAST(:uid AS uuid),
                        'CS-CANCELLED', 'مقرر ملغى', 'Cancelled Course',
                        'SEC-X', 'LECTURE', 5, TIME '08:00', TIME '11:00', 'CANCELLED'
                    )
                    """
                ),
                {"rid": room_id, "uid": self.msu_ft_uid},
            )

            # Visiting Hourly Lecturer (`msu_vis_uid`): 3 active slots × 2h = 6.00 scheduled weekly hours
            for day_idx in range(3):
                await db.execute(
                    text(
                        """
                        INSERT INTO timetable_schedule_slots (
                            term_label, room_id, instructor_user_id,
                            course_code, course_name_ar, course_name_en,
                            section_code, slot_type, day_of_week, start_time, end_time, status
                        )
                        VALUES (
                            '2026-2027-T1', CAST(:rid AS uuid), CAST(:uid AS uuid),
                            :cc, 'طب سريري', 'Clinical Medicine',
                            'MED-A', 'LECTURE', :dow, TIME '12:00', TIME '14:00', 'ACTIVE'
                        )
                        """
                    ),
                    {"rid": room_id, "uid": self.msu_vis_uid, "cc": f"MED-20{day_idx+1}", "dow": day_idx},
                )
            await db.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1b. Schema parity & sector-adaptive terminology
            r_msu_db = await client.get("/api/v1/tenant-settings/database-status", headers=msu_admin_hdr)
            r_alw_db = await client.get("/api/v1/tenant-settings/database-status", headers=alwaha_admin_hdr)
            self.assertEqual(r_msu_db.status_code, 200, r_msu_db.text)
            self.assertEqual(r_alw_db.status_code, 200, r_alw_db.text)
            self.assertEqual(r_msu_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_alw_db.json()["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertEqual(r_msu_db.json()["table_count"], r_alw_db.json()["table_count"])

            r_ov_msu = await client.get("/api/v1/academic-hr-payroll/overview", headers=msu_admin_hdr)
            r_ov_alw = await client.get("/api/v1/academic-hr-payroll/overview", headers=alwaha_admin_hdr)
            self.assertEqual(r_ov_msu.status_code, 200, r_ov_msu.text)
            self.assertEqual(r_ov_alw.status_code, 200, r_ov_alw.text)
            self.assertEqual(r_ov_msu.json()["sector"]["institution_type"], "COLLEGE_UNIVERSITY")
            self.assertEqual(r_ov_alw.json()["sector"]["institution_type"], "K12_SCHOOL")
            self.assertIn("أعضاء هيئة التدريس", r_ov_msu.json()["sector"]["staff_tab_ar"])
            self.assertIn("عقود المعلمين", r_ov_alw.json()["sector"]["staff_tab_ar"])

            # ------------------------------------------------------------------
            # 2. Create Full-Time Salaried & Visiting Hourly Contracts on MSU
            # ------------------------------------------------------------------
            r_ft = await client.post(
                "/api/v1/academic-hr-payroll/contracts",
                headers=msu_admin_hdr,
                json={
                    "contract_number": "CNT-P14-FT-01",
                    "user_id": self.msu_ft_uid,
                    "employment_category": "FACULTY",
                    "academic_rank": "ASSOC_PROFESSOR",
                    "contract_type": "FULL_TIME_SALARIED",
                    "currency_code": "YER",
                    "base_monthly_salary": 300000,
                    "housing_allowance": 30000,
                    "transport_allowance": 20000,
                    "weekly_quorum_hours": 12,
                    "hourly_rate": 0,
                    "overload_hourly_rate": 5000,
                    "tax_deduction_pct": 5,
                    "social_insurance_pct": 5,
                    "bank_account_iban": "YE14-MSU-0001",
                },
            )
            self.assertEqual(r_ft.status_code, 201, r_ft.text)
            ft_contract_id = r_ft.json()["id"]

            r_vis = await client.post(
                "/api/v1/academic-hr-payroll/contracts",
                headers=msu_admin_hdr,
                json={
                    "contract_number": "CNT-P14-VIS-02",
                    "user_id": self.msu_vis_uid,
                    "employment_category": "FACULTY",
                    "academic_rank": "LECTURER",
                    "contract_type": "VISITING_HOURLY",
                    "currency_code": "YER",
                    "base_monthly_salary": 0,
                    "housing_allowance": 0,
                    "transport_allowance": 10000,
                    "weekly_quorum_hours": 0,
                    "hourly_rate": 8000,
                    "overload_hourly_rate": 0,
                    "tax_deduction_pct": 5,
                    "social_insurance_pct": 0,
                    "bank_account_iban": "YE14-MSU-0002",
                },
            )
            self.assertEqual(r_vis.status_code, 201, r_vis.text)
            vis_contract_id = r_vis.json()["id"]

            # Log monthly attendance / advance / bonus adjustment for FT faculty
            r_adj = await client.post(
                "/api/v1/academic-hr-payroll/attendance-adjustments",
                headers=msu_admin_hdr,
                json={
                    "contract_id": ft_contract_id,
                    "period_month": "2026-10",
                    "absence_days": 1.5,
                    "advance_deduction": 25000,
                    "bonus_amount": 10000,
                    "notes": "1.5 days absence + salary advance + accreditation bonus",
                },
            )
            self.assertEqual(r_adj.status_code, 200, r_adj.text)

            # Verify live Phase-P11 workload analyzer
            r_wl = await client.get(
                "/api/v1/academic-hr-payroll/workload-analysis?period_month=2026-10",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_wl.status_code, 200, r_wl.text)
            wl_items = {item["contract_id"]: item for item in r_wl.json()["items"]}
            self.assertEqual(wl_items[ft_contract_id]["scheduled_weekly_hours"], 15.0)
            self.assertTrue(wl_items[ft_contract_id]["is_overloaded"])
            self.assertEqual(wl_items[ft_contract_id]["quorum_utilization_pct"], 125.0)
            self.assertEqual(wl_items[ft_contract_id]["payable_overload_or_hourly_hours"], 12.0)
            self.assertEqual(wl_items[ft_contract_id]["estimated_workload_pay"], 60000.0)

            self.assertEqual(wl_items[vis_contract_id]["scheduled_weekly_hours"], 6.0)
            self.assertEqual(wl_items[vis_contract_id]["payable_overload_or_hourly_hours"], 24.0)
            self.assertEqual(wl_items[vis_contract_id]["estimated_workload_pay"], 192000.0)

            # ------------------------------------------------------------------
            # 3. Create Monthly Payroll Run & Auto-Calculate Exact Payslips
            # ------------------------------------------------------------------
            r_run = await client.post(
                "/api/v1/academic-hr-payroll/runs",
                headers=msu_admin_hdr,
                json={
                    "period_month": "2026-10",
                    "currency_code": "YER",
                    "title_ar": "مسير رواتب هيئة التدريس — أكتوبر 2026",
                    "title_en": "Faculty Monthly Payroll — October 2026",
                },
            )
            self.assertEqual(r_run.status_code, 201, r_run.text)
            run_id = r_run.json()["id"]

            r_calc = await client.post(
                f"/api/v1/academic-hr-payroll/runs/{run_id}/calculate",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_calc.status_code, 200, r_calc.text)
            calc_body = r_calc.json()
            run_info = calc_body["run"]
            slips = {s["contract_id"]: s for s in calc_body["payslips"]}

            # Full-Time Salaried + Overload math
            ft_slip = slips[ft_contract_id]
            self.assertEqual(ft_slip["scheduled_weekly_hours"], 15.0)
            self.assertEqual(ft_slip["payable_overload_or_hourly_hours"], 12.0)
            self.assertEqual(ft_slip["base_pay"], 300000.0)
            self.assertEqual(ft_slip["allowances_pay"], 50000.0)
            self.assertEqual(ft_slip["workload_hourly_pay"], 60000.0)
            self.assertEqual(ft_slip["bonus_pay"], 10000.0)
            self.assertEqual(ft_slip["gross_pay"], 420000.0)
            self.assertEqual(ft_slip["absence_deduction"], 15000.0)
            self.assertEqual(ft_slip["statutory_deduction"], 42000.0)
            self.assertEqual(ft_slip["advance_deduction"], 25000.0)
            self.assertEqual(ft_slip["total_deductions"], 82000.0)
            self.assertEqual(ft_slip["net_pay"], 338000.0)

            # Visiting Hourly Lecturer math
            vis_slip = slips[vis_contract_id]
            self.assertEqual(vis_slip["scheduled_weekly_hours"], 6.0)
            self.assertEqual(vis_slip["payable_overload_or_hourly_hours"], 24.0)
            self.assertEqual(vis_slip["base_pay"], 0.0)
            self.assertEqual(vis_slip["allowances_pay"], 10000.0)
            self.assertEqual(vis_slip["workload_hourly_pay"], 192000.0)
            self.assertEqual(vis_slip["gross_pay"], 202000.0)
            self.assertEqual(vis_slip["statutory_deduction"], 10100.0)
            self.assertEqual(vis_slip["total_deductions"], 10100.0)
            self.assertEqual(vis_slip["net_pay"], 191900.0)

            # Run totals invariant: total_gross - total_deductions == total_net
            self.assertEqual(run_info["status"], "CALCULATED")
            self.assertEqual(run_info["total_gross"], 622000.0)
            self.assertEqual(run_info["total_deductions"], 92100.0)
            self.assertEqual(run_info["total_net"], 529900.0)
            self.assertEqual(
                Decimal(str(run_info["total_gross"])) - Decimal(str(run_info["total_deductions"])),
                Decimal(str(run_info["total_net"])),
            )

            # ------------------------------------------------------------------
            # 4. Balanced Double-Entry Payroll-to-GL Posting + Replay Guard
            # ------------------------------------------------------------------
            r_post = await client.post(
                f"/api/v1/academic-hr-payroll/runs/{run_id}/post-to-gl",
                headers=msu_admin_hdr,
                json={"notes": "October 2026 approved payroll"},
            )
            self.assertEqual(r_post.status_code, 200, r_post.text)
            post_body = r_post.json()
            self.assertEqual(post_body["run"]["status"], "POSTED_TO_GL")
            self.assertTrue(post_body["gl_journal_ref"])
            gl_payload = post_body["gl_journal_payload"]
            self.assertTrue(gl_payload["balanced"])
            self.assertEqual(Decimal(str(gl_payload["total_debit"])), Decimal("622000.00"))
            self.assertEqual(Decimal(str(gl_payload["total_credit"])), Decimal("622000.00"))
            self.assertEqual(
                Decimal(str(gl_payload["total_debit"])),
                Decimal(str(gl_payload["total_credit"])),
            )
            je_id = post_body["journal_entry_id"]
            self.assertIsNotNone(je_id)

            # Verify real balanced journal entry in PostgreSQL `journal_entries` & `journal_lines`
            async with self.msu_sm() as db:
                je_check = (
                    await db.execute(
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
                self.assertEqual(Decimal(str(je_check["total_dr"])), Decimal("622000.00"))
                self.assertEqual(Decimal(str(je_check["total_cr"])), Decimal("622000.00"))
                self.assertEqual(set(je_check["codes"]), {"2120", "2200", "5200", "5205"})

            # Duplicate replay MUST be rejected with 409 PAYROLL_ALREADY_POSTED
            r_dup = await client.post(
                f"/api/v1/academic-hr-payroll/runs/{run_id}/post-to-gl",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_dup.status_code, 409, r_dup.text)
            self.assertEqual(r_dup.json()["detail"]["code"], "PAYROLL_ALREADY_POSTED")

            # Recalculating a posted run MUST also be rejected with 409 PAYROLL_ALREADY_POSTED
            r_recalc = await client.post(
                f"/api/v1/academic-hr-payroll/runs/{run_id}/calculate",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_recalc.status_code, 409, r_recalc.text)
            self.assertEqual(r_recalc.json()["detail"]["code"], "PAYROLL_ALREADY_POSTED")

            # ------------------------------------------------------------------
            # 5. Branded Bilingual WeasyPrint PDFs (Master Sheet & Payslip)
            # ------------------------------------------------------------------
            r_master_pdf = await client.get(
                f"/api/v1/academic-hr-payroll/runs/{run_id}/payroll-sheet.pdf?locale=ar",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_master_pdf.status_code, 200, r_master_pdf.text)
            self.assertTrue(r_master_pdf.content.startswith(b"%PDF-"))
            self.assertGreater(len(r_master_pdf.content), 2000)

            r_slip_pdf = await client.get(
                f"/api/v1/academic-hr-payroll/payslips/{ft_slip['id']}/payslip.pdf?locale=en",
                headers=msu_admin_hdr,
            )
            self.assertEqual(r_slip_pdf.status_code, 200, r_slip_pdf.text)
            self.assertTrue(r_slip_pdf.content.startswith(b"%PDF-"))
            self.assertGreater(len(r_slip_pdf.content), 2000)

            # ------------------------------------------------------------------
            # 6. Strict RBAC & Cross-Tenant Isolation (`msu` vs `alwaha`)
            # ------------------------------------------------------------------
            # Student is strictly forbidden from all Academic HR / Payroll endpoints
            r_stu_ov = await client.get("/api/v1/academic-hr-payroll/overview", headers=msu_student_hdr)
            self.assertEqual(r_stu_ov.status_code, 403, r_stu_ov.text)

            # Teacher can view workload analysis, but CANNOT create contracts or post GL
            r_tch_wl = await client.get(
                "/api/v1/academic-hr-payroll/workload-analysis?period_month=2026-10",
                headers=msu_teacher_hdr,
            )
            self.assertEqual(r_tch_wl.status_code, 200, r_tch_wl.text)

            r_tch_create = await client.post(
                "/api/v1/academic-hr-payroll/contracts",
                headers=msu_teacher_hdr,
                json={"contract_number": "CNT-UNAUTH", "user_id": self.msu_ft_uid},
            )
            self.assertEqual(r_tch_create.status_code, 403, r_tch_create.text)

            r_tch_post = await client.post(
                f"/api/v1/academic-hr-payroll/runs/{run_id}/post-to-gl",
                headers=msu_teacher_hdr,
            )
            self.assertEqual(r_tch_post.status_code, 403, r_tch_post.text)

            # Cross-tenant isolation: Al-Waha never sees MSU contracts, runs, or payslips
            r_alw_contracts = await client.get("/api/v1/academic-hr-payroll/contracts", headers=alwaha_admin_hdr)
            self.assertEqual(r_alw_contracts.status_code, 200)
            alw_cnums = {c["contract_number"] for c in r_alw_contracts.json()["contracts"]}
            self.assertNotIn("CNT-P14-FT-01", alw_cnums)
            self.assertNotIn("CNT-P14-VIS-02", alw_cnums)

            r_alw_run = await client.get(f"/api/v1/academic-hr-payroll/runs/{run_id}", headers=alwaha_admin_hdr)
            self.assertEqual(r_alw_run.status_code, 404)

            r_alw_slip = await client.get(
                f"/api/v1/academic-hr-payroll/payslips/{ft_slip['id']}/payslip.pdf",
                headers=alwaha_admin_hdr,
            )
            self.assertEqual(r_alw_slip.status_code, 404)


if __name__ == "__main__":
    unittest.main()
