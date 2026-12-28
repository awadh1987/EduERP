"""Real PostgreSQL Integration Tests for Adaptive Sector & Institution Workspaces & Portals (Phase S2 — ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + 4 isolated Tenant DBs):
  1. Bootstrap & module visibility across:
       - `PRIVATE K12_SCHOOL` (`SHAREHOLDERS_EQUITY`, `COMMERCIAL_INSTALLMENTS`, `PARENT_AND_STUDENT`, late fees ON)
       - `PUBLIC COLLEGE_UNIVERSITY` (`GOVERNMENT_APPROPRIATIONS`, `STATUTORY_AND_SUBSIDY`, `STUDENT_SELF_SERVICE`, late fees OFF)
       - `NON_PROFIT TRAINING_INSTITUTE` (`ENDOWMENTS_AND_DONORS`, `COHORT_PER_COURSE`, `TRAINEE_PORTAL`, late fees OFF)
       - `PRIVATE KINDERGARTEN_NURSERY` (`SHAREHOLDERS_EQUITY`, `MONTHLY_SUBSCRIPTION`, `PARENT_CARE_LOG`, nursery_care_log ON, lms/library OFF)
  2. Appropriations & Donor Grants GL workflow (`DR 1102 / CR 4115` for PUBLIC, `CR 3115` & `CR 4125` for NON_PROFIT)
     plus Late-Fee Policy Gate (`403 LATE_FEES_DISABLED_BY_POLICY` on PUBLIC unless enabled in workspace settings).
  3. University Credit-Hour Registration & Transcript Summary (`GET /api/v1/academics/students/{id}/transcript-summary`)
     and Tenant-Branded Official Transcript PDF (`GET /api/v1/academics/students/{id}/transcript-pdf`) with WeasyPrint
     `%PDF-` output and cryptographic QR token persistence in `document_verifications`.
  4. Kindergarten Nursery Daily Care & Pickup Logs CRUD (`GET/POST/PATCH/DELETE /api/v1/academics/nursery-care-logs`),
     migration `0028_phase_s2_nursery_care_and_group_ops` audit trigger verification, cross-parent isolation,
     and live Parent Portal sync (`/api/v1/portal/me/overview`).
  5. Multi-Campus Group HQ Cross-Campus Executive Overview (`GET /api/v1/analytics/cross-campus-overview`)
     comparing enrollment, attendance, collections, and budget execution across multiple campuses, plus campus ABAC.
  6. Unregistered-subdomain 404 handling on `/api/v1/tenant/bootstrap` (`404 School tenant not found.`).
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import unittest
from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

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
import app.modules.admin_cms.super_admin_and_cms_router as sa_router_mod
import app.modules.onboarding.router as onboarding_router_mod
from app.core.sector_rules import get_sector_institution_policy
from app.core.security import create_access_token
from app.core.tenancy import (
    dispose_all_engines,
    encrypt_secret,
    invalidate_tenant_cache,
)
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
        raise RuntimeError(f"Control Alembic upgrade failed:\n{proc.stdout}\n{proc.stderr}")


def _run_alembic_tenant_head(db_name: str) -> None:
    env = os.environ.copy()
    env["TENANT_DATABASE_URL"] = _db_url_for(db_name, driver="postgresql+asyncpg")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic_tenant.ini", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Tenant Alembic upgrade failed:\n{proc.stdout}\n{proc.stderr}")


class TestSectorInstitutionWorkspacesPhaseS2(unittest.TestCase):
    """End-to-end real PostgreSQL test suite for Phase S2 adaptive workspaces, portals & 404 screen."""

    def setUp(self) -> None:
        tag = uuid4().hex[:8]
        self.ctrl_db = f"test_s2_ctrl_{tag}"
        self.k12_db = f"test_s2_k12_{tag}"
        self.uni_db = f"test_s2_uni_{tag}"
        self.trn_db = f"test_s2_trn_{tag}"
        self.kg_db = f"test_s2_kg_{tag}"

        self.k12_slug = f"k12-priv-{tag}"
        self.uni_slug = f"uni-pub-{tag}"
        self.trn_slug = f"trn-np-{tag}"
        self.kg_slug = f"kg-priv-{tag}"
        self.unknown_slug = f"unregistered-school-{tag}"

        self._dbs = [self.ctrl_db, self.k12_db, self.uni_db, self.trn_db, self.kg_db]
        for dbn in self._dbs:
            _create_temp_db(dbn)

        _run_alembic_control_head(self.ctrl_db)
        for dbn in (self.k12_db, self.uni_db, self.trn_db, self.kg_db):
            _run_alembic_tenant_head(dbn)

    def tearDown(self) -> None:
        for dbn in self._dbs:
            try:
                _drop_temp_db(dbn)
            except Exception:
                pass

    async def _cleanup_async(self) -> None:
        for slug in (self.k12_slug, self.uni_slug, self.trn_slug, self.kg_slug, self.unknown_slug):
            try:
                await invalidate_tenant_cache(slug)
            except Exception:
                pass
        for eng in list(tenancy_mod._tenant_engines.values()):
            try:
                await eng.dispose()
            except Exception:
                pass
        tenancy_mod._tenant_engines.clear()
        tenancy_mod._tenant_sessionmakers.clear()

    def test_phase_s2_end_to_end_real_postgres(self) -> None:
        asyncio.run(self._run_full_s2_suite())

    async def _seed_admin_user(
        self, db: Any, role_code: str = "SUPER_ADMIN", campus_id: str | None = None
    ) -> str:
        uid = str(uuid4())
        await db.execute(
            text(
                """
                INSERT INTO users (id, username, email, full_name_en, full_name_ar, password_hash, is_active)
                VALUES (CAST(:id AS uuid), :u, :e, :en, :ar, 'hash', TRUE)
                """
            ),
            {
                "id": uid,
                "u": f"admin_{uid[:8]}",
                "e": f"admin_{uid[:8]}@s2.test",
                "en": f"Test {role_code}",
                "ar": f"مدير {role_code}",
            },
        )
        await db.execute(
            text(
                """
                INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                SELECT CAST(:uid AS uuid), id, CAST(:cid AS uuid) FROM roles WHERE code = :rc
                ON CONFLICT DO NOTHING
                """
            ),
            {"uid": uid, "rc": role_code, "cid": campus_id},
        )
        return uid

    async def _seed_and_register_tenant(
        self,
        ctrl_sm: async_sessionmaker,
        *,
        slug: str,
        db_name: str,
        name_en: str,
        name_ar: str,
        institution_type: str,
        sector_type: str,
    ) -> str:
        await seed_tenant_database(
            tenant_db_url=_db_url_for(db_name),
            name_en=name_en,
            name_ar=name_ar,
            institution_type=institution_type,
            institution_sector=sector_type,
        )
        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(u.password or "")
        pol = get_sector_institution_policy(institution_type, sector_type)
        tid = str(uuid4())
        async with ctrl_sm() as cdb:
            await cdb.execute(
                text(
                    """
                    INSERT INTO tenants (
                        id, slug, name_en, name_ar, institution_type, institution_sector,
                        status, db_host, db_port, db_name, db_user, db_password_encrypted,
                        default_locale, currency_code, enabled_modules, workspace_policy_json,
                        branding_config, schema_version
                    )
                    VALUES (
                        CAST(:id AS uuid), :slug, :en, :ar, :itype, :sec,
                        'ACTIVE', :host, :port, :dbname, :user, :pwd,
                        'ar', 'USD', CAST(:mods AS jsonb), CAST(:pol AS jsonb),
                        CAST(:brand AS jsonb), '0028_phase_s2_nursery_care_and_group_ops'
                    )
                    """
                ),
                {
                    "id": tid,
                    "slug": slug,
                    "en": name_en,
                    "ar": name_ar,
                    "itype": institution_type,
                    "sec": sector_type,
                    "host": u.host or "127.0.0.1",
                    "port": u.port or 5432,
                    "dbname": db_name,
                    "user": u.username,
                    "pwd": enc_pwd,
                    "mods": json.dumps(pol.default_enabled_modules),
                    "pol": json.dumps(pol.to_dict()),
                    "brand": json.dumps({"brand_name_en": name_en, "brand_name_ar": name_ar}),
                },
            )
            await cdb.commit()
        await invalidate_tenant_cache(slug)
        return tid

    async def _run_full_s2_suite(self) -> None:
        ctrl_engine = create_async_engine(_db_url_for(self.ctrl_db), connect_args={"statement_cache_size": 0})
        ctrl_sm = async_sessionmaker(ctrl_engine, expire_on_commit=False)

        orig_tenancy_csm = tenancy_mod.ControlSessionLocal
        orig_bg_csm = billing_gate_mod.ControlSessionLocal
        orig_onb_csm = onboarding_router_mod.ControlSessionLocal
        orig_sa_csm = sa_router_mod.ControlSessionLocal
        tenancy_mod.ControlSessionLocal = ctrl_sm
        billing_gate_mod.ControlSessionLocal = ctrl_sm
        onboarding_router_mod.ControlSessionLocal = ctrl_sm
        sa_router_mod.ControlSessionLocal = ctrl_sm

        try:
            k12_tid = await self._seed_and_register_tenant(
                ctrl_sm,
                slug=self.k12_slug,
                db_name=self.k12_db,
                name_en="Al-Waha Private K12",
                name_ar="مدارس الواحة الخاصة",
                institution_type="K12_SCHOOL",
                sector_type="PRIVATE",
            )
            uni_tid = await self._seed_and_register_tenant(
                ctrl_sm,
                slug=self.uni_slug,
                db_name=self.uni_db,
                name_en="National Public University",
                name_ar="الجامعة الوطنية الحكومية",
                institution_type="COLLEGE_UNIVERSITY",
                sector_type="PUBLIC",
            )
            trn_tid = await self._seed_and_register_tenant(
                ctrl_sm,
                slug=self.trn_slug,
                db_name=self.trn_db,
                name_en="Charity Technical Institute",
                name_ar="المعهد التقني الخيري",
                institution_type="TRAINING_INSTITUTE",
                sector_type="NON_PROFIT",
            )
            kg_tid = await self._seed_and_register_tenant(
                ctrl_sm,
                slug=self.kg_slug,
                db_name=self.kg_db,
                name_en="Future Buds Kindergarten",
                name_ar="روضة براعم المستقبل",
                institution_type="KINDERGARTEN_NURSERY",
                sector_type="PRIVATE",
            )

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://testserver") as client:
                # ------------------------------------------------------------------
                # 1. Bootstrap & Module Visibility across all 4 Sector × Institution combinations
                # ------------------------------------------------------------------
                r_k12 = await client.get("/api/v1/tenant/bootstrap", headers={"X-Tenant-Slug": self.k12_slug})
                self.assertEqual(r_k12.status_code, 200, r_k12.text)
                b_k12 = r_k12.json()
                self.assertEqual(b_k12["policy"]["equity_module_mode"], "SHAREHOLDERS_EQUITY")
                self.assertEqual(b_k12["policy"]["tuition_billing_mode"], "COMMERCIAL_INSTALLMENTS")
                self.assertEqual(b_k12["policy"]["portal_mode"], "PARENT_AND_STUDENT")
                self.assertTrue(b_k12["policy"]["allow_commercial_late_fees"])
                self.assertTrue(b_k12["enabled_modules"]["shareholders_equity"])
                self.assertFalse(b_k12["enabled_modules"]["nursery_care_log"])

                r_uni = await client.get("/api/v1/tenant/bootstrap", headers={"X-Tenant-Slug": self.uni_slug})
                self.assertEqual(r_uni.status_code, 200, r_uni.text)
                b_uni = r_uni.json()
                self.assertEqual(b_uni["policy"]["equity_module_mode"], "GOVERNMENT_APPROPRIATIONS")
                self.assertEqual(b_uni["policy"]["tuition_billing_mode"], "STATUTORY_AND_SUBSIDY")
                self.assertEqual(b_uni["policy"]["portal_mode"], "STUDENT_SELF_SERVICE")
                self.assertFalse(b_uni["policy"]["allow_commercial_late_fees"])
                self.assertTrue(b_uni["enabled_modules"]["government_appropriations"])
                self.assertTrue(b_uni["enabled_modules"]["credit_hour_registration"])
                self.assertFalse(b_uni["enabled_modules"]["shareholders_equity"])

                r_trn = await client.get("/api/v1/tenant/bootstrap", headers={"X-Tenant-Slug": self.trn_slug})
                self.assertEqual(r_trn.status_code, 200, r_trn.text)
                b_trn = r_trn.json()
                self.assertEqual(b_trn["policy"]["equity_module_mode"], "ENDOWMENTS_AND_DONORS")
                self.assertEqual(b_trn["policy"]["tuition_billing_mode"], "COHORT_PER_COURSE")
                self.assertEqual(b_trn["policy"]["portal_mode"], "TRAINEE_PORTAL")
                self.assertFalse(b_trn["policy"]["allow_commercial_late_fees"])
                self.assertTrue(b_trn["enabled_modules"]["donor_funds"])
                self.assertFalse(b_trn["enabled_modules"]["transport"])

                r_kg = await client.get("/api/v1/tenant/bootstrap", headers={"X-Tenant-Slug": self.kg_slug})
                self.assertEqual(r_kg.status_code, 200, r_kg.text)
                b_kg = r_kg.json()
                self.assertEqual(b_kg["policy"]["equity_module_mode"], "SHAREHOLDERS_EQUITY")
                self.assertEqual(b_kg["policy"]["tuition_billing_mode"], "MONTHLY_SUBSCRIPTION")
                self.assertEqual(b_kg["policy"]["portal_mode"], "PARENT_CARE_LOG")
                self.assertTrue(b_kg["enabled_modules"]["nursery_care_log"])
                self.assertFalse(b_kg["enabled_modules"]["lms"])
                self.assertFalse(b_kg["enabled_modules"]["library"])
                self.assertFalse(b_kg["enabled_modules"]["remote_exams"])

                # ------------------------------------------------------------------
                # 2. Unregistered Subdomain 404 Handling
                # ------------------------------------------------------------------
                r_404 = await client.get(
                    "/api/v1/tenant/bootstrap",
                    headers={"Host": f"{self.unknown_slug}.edu-ye.online"},
                )
                self.assertEqual(r_404.status_code, 404, r_404.text)
                self.assertIn("not found", r_404.json()["detail"].lower())

                # ------------------------------------------------------------------
                # 3. PUBLIC University: Appropriations GL + Late-Fee Block + Credit-Hour Transcript PDF
                # ------------------------------------------------------------------
                uni_engine = create_async_engine(_db_url_for(self.uni_db), connect_args={"statement_cache_size": 0})
                uni_sm = async_sessionmaker(uni_engine, expire_on_commit=False)
                try:
                    async with uni_sm() as udb:
                        ver = (await udb.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
                        self.assertIn(
                            ver,
                            {
                                "0028_phase_s2_nursery_care_and_group_ops",
                                "0029_institution_program_level_types",
                                "0030_higher_ed_admissions_and_student_affairs",
                                "0031_self_paced_chapters_audio_and_mastery",
                                "0032_stackable_programs_and_verifiable_credentials",
                                "0033_cefr_language_tests_and_team_seats",
                                "0034_multi_sheet_annual_budget_and_capex_recovery",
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
                        uni_admin = await self._seed_admin_user(udb, "SUPER_ADMIN")
                        uni_campus = (
                            await udb.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
                        ).scalar_one()
                        uni_ay = (
                            await udb.execute(text("SELECT id::text FROM academic_years ORDER BY start_date DESC LIMIT 1"))
                        ).scalar_one()

                        # Seed University program, student, 2 credit-hour courses & published gradebook scores
                        prog_id = (
                            await udb.execute(
                                text(
                                    """
                                    INSERT INTO programs_or_grades (
                                        campus_id, level_type, code, name_en, name_ar,
                                        required_credit_hours, sequence_order
                                    )
                                    VALUES (
                                        CAST(:cid AS uuid), 'COLLEGE_PROGRAM', 'BSC-CS',
                                        'B.Sc. Computer Science', 'بكالوريوس علوم الحاسوب', 132, 1
                                    )
                                    RETURNING id::text
                                    """
                                ),
                                {"cid": uni_campus},
                            )
                        ).scalar_one()
                        sec_id = (
                            await udb.execute(
                                text(
                                    """
                                    INSERT INTO sections (program_grade_id, academic_year_id, name_en, name_ar, capacity)
                                    VALUES (CAST(:pid AS uuid), CAST(:ay AS uuid), 'Cohort A', 'الدفعة أ', 60)
                                    RETURNING id::text
                                    """
                                ),
                                {"pid": prog_id, "ay": uni_ay},
                            )
                        ).scalar_one()
                        stu_id = (
                            await udb.execute(
                                text(
                                    """
                                    INSERT INTO students (
                                        admission_no, qr_badge_token, full_name_en, full_name_ar,
                                        date_of_birth, gender, status
                                    )
                                    VALUES ('UNI-2026-001', 'QR-UNI-2026-001', 'Tariq Al-Mansoor', 'طارق المنصور', '2004-05-12', 'MALE', 'ACTIVE')
                                    RETURNING id::text
                                    """
                                )
                            )
                        ).scalar_one()
                        await udb.execute(
                            text(
                                """
                                INSERT INTO student_enrollments (
                                    student_id, campus_id, academic_year_id, program_grade_id, section_id,
                                    enrollment_status
                                )
                                VALUES (
                                    CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay AS uuid),
                                    CAST(:pid AS uuid), CAST(:sec AS uuid), 'ENROLLED'
                                )
                                """
                            ),
                            {"sid": stu_id, "cid": uni_campus, "ay": uni_ay, "pid": prog_id, "sec": sec_id},
                        )
                        subj1 = (
                            await udb.execute(
                                text(
                                    """
                                    INSERT INTO subjects_courses (
                                        program_grade_id, code, name_en, name_ar, credit_hours, pass_mark, max_mark
                                    )
                                    VALUES (CAST(:pid AS uuid), 'CS101', 'Algorithms', 'الخوارزميات', 4.0, 60, 100)
                                    RETURNING id::text
                                    """
                                ),
                                {"pid": prog_id},
                            )
                        ).scalar_one()
                        subj2 = (
                            await udb.execute(
                                text(
                                    """
                                    INSERT INTO subjects_courses (
                                        program_grade_id, code, name_en, name_ar, credit_hours, pass_mark, max_mark
                                    )
                                    VALUES (CAST(:pid AS uuid), 'MATH201', 'Linear Algebra', 'الجبر الخطي', 3.0, 60, 100)
                                    RETURNING id::text
                                    """
                                ),
                                {"pid": prog_id},
                            )
                        ).scalar_one()
                        for sid_course, score in ((subj1, 96.0), (subj2, 86.0)):
                            cat_id = (
                                await udb.execute(
                                    text(
                                        """
                                        INSERT INTO gradebook_categories (
                                            subject_id, academic_year_id, code, name_en, name_ar, weight_pct, display_order
                                        )
                                        VALUES (
                                            CAST(:sub AS uuid), CAST(:ay AS uuid), 'FINAL', 'Final Exam', 'الاختبار النهائي', 100.0, 1
                                        )
                                        RETURNING id::text
                                        """
                                    ),
                                    {"sub": sid_course, "ay": uni_ay},
                                )
                            ).scalar_one()
                            ent_id = (
                                await udb.execute(
                                    text(
                                        """
                                        INSERT INTO gradebook_entries (
                                            category_id, subject_id, academic_year_id, title_en, title_ar,
                                            max_score, entry_date, is_published
                                        )
                                        VALUES (
                                            CAST(:cat AS uuid), CAST(:sub AS uuid), CAST(:ay AS uuid),
                                            'Final', 'النهائي', 100.0, CURRENT_DATE, TRUE
                                        )
                                        RETURNING id::text
                                        """
                                    ),
                                    {"cat": cat_id, "sub": sid_course, "ay": uni_ay},
                                )
                            ).scalar_one()
                            await udb.execute(
                                text(
                                    """
                                    INSERT INTO gradebook_scores (entry_id, student_id, raw_score, excused)
                                    VALUES (CAST(:ent AS uuid), CAST(:sid AS uuid), :sc, FALSE)
                                    """
                                ),
                                {"ent": ent_id, "sid": stu_id, "sc": score},
                            )
                        await udb.commit()

                    uni_token, _, _ = create_access_token(
                        user_id=uni_admin,
                        tenant_id=uni_tid,
                        roles=["SUPER_ADMIN"],
                        campus_ids=[],
                    )
                    uni_hdrs = {"Authorization": f"Bearer {uni_token}", "X-Tenant-Slug": self.uni_slug}

                    # 3A. Public Appropriation CRUD + GL posting DR 1102 / CR 4115
                    g_res = await client.post(
                        "/api/v1/finance/appropriations-grants",
                        headers=uni_hdrs,
                        json={
                            "grant_code": "MOHE-2026-S2",
                            "title_en": "Higher Education Operations Grant",
                            "title_ar": "اعتماد تشغيل التعليم العالي",
                            "source_entity_en": "Ministry of Higher Education",
                            "source_entity_ar": "وزارة التعليم العالي",
                            "source_type": "MINISTRY",
                            "fiscal_year": "2026-2027",
                            "restricted_fund_flag": False,
                            "currency_code": "USD",
                            "allocated_amount": "100000.00",
                        },
                    )
                    self.assertEqual(g_res.status_code, 201, g_res.text)
                    grant_id = g_res.json()["id"]

                    p_res = await client.post(
                        f"/api/v1/finance/appropriations-grants/{grant_id}/post-gl",
                        headers=uni_hdrs,
                        json={"disbursement_amount": "40000.00", "debit_account_code": "1102"},
                    )
                    self.assertEqual(p_res.status_code, 200, p_res.text)
                    p_body = p_res.json()
                    self.assertEqual(p_body["gl_credit_account_code"], "4115")
                    self.assertAlmostEqual(p_body["disbursed_amount"], 40000.0, places=2)
                    self.assertAlmostEqual(p_body["remaining_balance"], 60000.0, places=2)
                    self.assertEqual(p_body["status"], "PARTIAL")

                    # 3B. Commercial Late-Fee Block on PUBLIC sector
                    lf_res = await client.post(
                        "/api/v1/finance/tuition/late-fees/apply",
                        headers=uni_hdrs,
                        json={"campus_id": uni_campus, "late_fee_amount": "25.00", "grace_days": 7},
                    )
                    self.assertEqual(lf_res.status_code, 403, lf_res.text)
                    self.assertIn("LATE_FEES_DISABLED_BY_POLICY", lf_res.text)

                    # 3C. University Credit-Hour Transcript Summary & Branded Official Transcript PDF
                    tr_res = await client.get(
                        f"/api/v1/academics/students/{stu_id}/transcript-summary",
                        headers=uni_hdrs,
                    )
                    self.assertEqual(tr_res.status_code, 200, tr_res.text)
                    tr = tr_res.json()
                    # CS101 (4 cr, 96% -> 4.00) + MATH201 (3 cr, 86% -> 3.50) => (16 + 10.5) / 7 = 3.79
                    self.assertAlmostEqual(tr["enrolled_credit_hours"], 7.0, places=1)
                    self.assertAlmostEqual(tr["earned_credit_hours"], 7.0, places=1)
                    self.assertAlmostEqual(tr["cumulative_gpa"], 3.79, places=2)
                    self.assertEqual(len(tr["courses"]), 2)

                    pdf_res = await client.get(
                        f"/api/v1/academics/students/{stu_id}/transcript-pdf?lang=ar",
                        headers=uni_hdrs,
                    )
                    self.assertEqual(pdf_res.status_code, 200, pdf_res.text)
                    self.assertEqual(pdf_res.headers.get("content-type"), "application/pdf")
                    self.assertTrue(pdf_res.content.startswith(b"%PDF-"))
                    self.assertTrue(pdf_res.headers.get("x-document-verification-token", "").startswith("VER-"))
                finally:
                    await uni_engine.dispose()

                # ------------------------------------------------------------------
                # 4. NON_PROFIT Training: Restricted (CR 3115) vs Unrestricted (CR 4125) Grants
                # ------------------------------------------------------------------
                trn_engine = create_async_engine(_db_url_for(self.trn_db), connect_args={"statement_cache_size": 0})
                trn_sm = async_sessionmaker(trn_engine, expire_on_commit=False)
                try:
                    async with trn_sm() as tdb:
                        trn_admin = await self._seed_admin_user(tdb, "SUPER_ADMIN")
                        await tdb.commit()
                    trn_token, _, _ = create_access_token(
                        user_id=trn_admin,
                        tenant_id=trn_tid,
                        roles=["SUPER_ADMIN"],
                        campus_ids=[],
                    )
                    trn_hdrs = {"Authorization": f"Bearer {trn_token}", "X-Tenant-Slug": self.trn_slug}
                    np_g = await client.post(
                        "/api/v1/finance/appropriations-grants",
                        headers=trn_hdrs,
                        json={
                            "grant_code": "WAQF-SCHOL-01",
                            "title_en": "Restricted Waqf Scholarship Fund",
                            "title_ar": "صندوق وقف كفالة المتدربين",
                            "source_entity_en": "Al-Khair Endowment",
                            "source_entity_ar": "وقف الخير التعليمي",
                            "source_type": "ENDOWMENT",
                            "fiscal_year": "2026-2027",
                            "restricted_fund_flag": True,
                            "currency_code": "USD",
                            "allocated_amount": "25000.00",
                            "gl_credit_account_code": "3115",
                        },
                    )
                    self.assertEqual(np_g.status_code, 201, np_g.text)
                    np_gid = np_g.json()["id"]
                    np_post = await client.post(
                        f"/api/v1/finance/appropriations-grants/{np_gid}/post-gl",
                        headers=trn_hdrs,
                        json={"disbursement_amount": "25000.00", "debit_account_code": "1102", "credit_account_code": "3115"},
                    )
                    self.assertEqual(np_post.status_code, 200, np_post.text)
                    self.assertEqual(np_post.json()["gl_credit_account_code"], "3115")
                    self.assertEqual(np_post.json()["status"], "DISBURSED")
                finally:
                    await trn_engine.dispose()

                # ------------------------------------------------------------------
                # 5. PRIVATE Kindergarten: Nursery Daily Care Log CRUD, Audit Trigger & Parent Portal Sync
                # ------------------------------------------------------------------
                kg_engine = create_async_engine(_db_url_for(self.kg_db), connect_args={"statement_cache_size": 0})
                kg_sm = async_sessionmaker(kg_engine, expire_on_commit=False)
                try:
                    async with kg_sm() as kdb:
                        trig_exists = (
                            await kdb.execute(
                                text("SELECT COUNT(*) FROM pg_trigger WHERE tgname = 'trg_audit_nursery_daily_care_logs'")
                            )
                        ).scalar_one()
                        self.assertEqual(int(trig_exists), 1)

                        kg_admin = await self._seed_admin_user(kdb, "SUPER_ADMIN")
                        kg_campus = (
                            await kdb.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
                        ).scalar_one()
                        kg_ay = (
                            await kdb.execute(text("SELECT id::text FROM academic_years ORDER BY start_date DESC LIMIT 1"))
                        ).scalar_one()
                        kg_pg = (
                            await kdb.execute(text("SELECT id::text FROM programs_or_grades LIMIT 1"))
                        ).scalar_one_or_none()
                        if not kg_pg:
                            kg_pg = (
                                await kdb.execute(
                                    text(
                                        """
                                        INSERT INTO programs_or_grades (
                                            campus_id, level_type, code, name_en, name_ar, sequence_order
                                        )
                                        VALUES (CAST(:cid AS uuid), 'K12_GRADE', 'KG1', 'KG 1', 'روضة 1', 1)
                                        RETURNING id::text
                                        """
                                    ),
                                    {"cid": kg_campus},
                                )
                            ).scalar_one()
                        kg_sec = (
                            await kdb.execute(
                                text(
                                    """
                                    INSERT INTO sections (program_grade_id, academic_year_id, name_en, name_ar, capacity)
                                    VALUES (CAST(:pg AS uuid), CAST(:ay AS uuid), 'KG1-Butterflies', 'روضة1-الفراشات', 20)
                                    RETURNING id::text
                                    """
                                ),
                                {"pg": kg_pg, "ay": kg_ay},
                            )
                        ).scalar_one()

                        child_id = (
                            await kdb.execute(
                                text(
                                    """
                                    INSERT INTO students (
                                        admission_no, qr_badge_token, full_name_en, full_name_ar, date_of_birth, gender, status
                                    )
                                    VALUES ('KG-2026-01', 'QR-KG-2026-01', 'Lina Ahmed', 'لينا أحمد', '2022-03-10', 'FEMALE', 'ACTIVE')
                                    RETURNING id::text
                                    """
                                )
                            )
                        ).scalar_one()
                        await kdb.execute(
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
                            {"sid": child_id, "cid": kg_campus, "ay": kg_ay, "pg": kg_pg, "sec": kg_sec},
                        )

                        # Create Parent user linked to child + another unrelated parent to verify isolation
                        parent_uid = await self._seed_admin_user(kdb, "PARENT")
                        other_parent_uid = await self._seed_admin_user(kdb, "PARENT")
                        guard_id = (
                            await kdb.execute(
                                text(
                                    """
                                    INSERT INTO guardians (user_id, full_name_en, full_name_ar, phone_primary)
                                    VALUES (CAST(:uid AS uuid), 'Ahmed Guardian', 'أحمد ولي الأمر', '+967771112223')
                                    RETURNING id::text
                                    """
                                ),
                                {"uid": parent_uid},
                            )
                        ).scalar_one()
                        await kdb.execute(
                            text(
                                """
                                INSERT INTO student_guardians (student_id, guardian_id, relationship, is_financial_sponsor)
                                VALUES (CAST(:sid AS uuid), CAST(:gid AS uuid), 'FATHER', TRUE)
                                """
                            ),
                            {"sid": child_id, "gid": guard_id},
                        )
                        await kdb.commit()

                    kg_admin_token, _, _ = create_access_token(
                        user_id=kg_admin,
                        tenant_id=kg_tid,
                        roles=["SUPER_ADMIN"],
                        campus_ids=[],
                    )
                    kg_admin_hdrs = {"Authorization": f"Bearer {kg_admin_token}", "X-Tenant-Slug": self.kg_slug}

                    c_res = await client.post(
                        "/api/v1/academics/nursery-care-logs",
                        headers=kg_admin_hdrs,
                        json={
                            "student_id": child_id,
                            "log_date": date.today().isoformat(),
                            "meals_json": [
                                {"meal_type": "BREAKFAST", "status": "ATE_ALL"},
                                {"meal_type": "LUNCH", "status": "ATE_WELL"},
                            ],
                            "nap_start_time": "12:30:00",
                            "nap_end_time": "13:45:00",
                            "mood": "HAPPY",
                            "activities_text": "Finger painting and story circle",
                            "pickup_authorized_person": "Ahmed Guardian (ID #8821)",
                            "pickup_verified": False,
                            "caregiver_notes": "Wonderful morning!",
                        },
                    )
                    self.assertEqual(c_res.status_code, 201, c_res.text)
                    care_log = c_res.json()
                    care_log_id = care_log["id"]
                    self.assertEqual(care_log["nap_duration_minutes"], 75)
                    self.assertFalse(care_log["pickup_verified"])

                    # Verify authorized pickup via PATCH
                    u_res = await client.patch(
                        f"/api/v1/academics/nursery-care-logs/{care_log_id}",
                        headers=kg_admin_hdrs,
                        json={"pickup_verified": True},
                    )
                    self.assertEqual(u_res.status_code, 200, u_res.text)
                    self.assertTrue(u_res.json()["pickup_verified"])
                    self.assertIsNotNone(u_res.json()["pickup_verified_at"])

                    # Linked Parent can read care log & sees it synced in /api/v1/portal/me/overview
                    parent_token, _, _ = create_access_token(
                        user_id=parent_uid,
                        tenant_id=kg_tid,
                        roles=["PARENT"],
                        campus_ids=[],
                    )
                    parent_hdrs = {"Authorization": f"Bearer {parent_token}", "X-Tenant-Slug": self.kg_slug}
                    p_logs = await client.get("/api/v1/academics/nursery-care-logs", headers=parent_hdrs)
                    self.assertEqual(p_logs.status_code, 200, p_logs.text)
                    self.assertEqual(len(p_logs.json()), 1)
                    self.assertEqual(p_logs.json()[0]["id"], care_log_id)

                    p_ov = await client.get("/api/v1/portal/me/overview", headers=parent_hdrs)
                    self.assertEqual(p_ov.status_code, 200, p_ov.text)
                    self.assertEqual(len(p_ov.json()["children"]), 1)
                    self.assertEqual(len(p_ov.json()["children"][0]["nursery_care_logs"]), 1)
                    self.assertTrue(p_ov.json()["children"][0]["nursery_care_logs"][0]["pickup_verified"])

                    # Unrelated Parent sees zero logs for Lina (strict parent isolation)
                    other_token, _, _ = create_access_token(
                        user_id=other_parent_uid,
                        tenant_id=kg_tid,
                        roles=["PARENT"],
                        campus_ids=[],
                    )
                    other_logs = await client.get(
                        "/api/v1/academics/nursery-care-logs",
                        headers={"Authorization": f"Bearer {other_token}", "X-Tenant-Slug": self.kg_slug},
                    )
                    self.assertEqual(other_logs.status_code, 200)
                    self.assertEqual(other_logs.json(), [])
                finally:
                    await kg_engine.dispose()

                # ------------------------------------------------------------------
                # 6. Cross-Campus Executive Overview & Campus ABAC
                # ------------------------------------------------------------------
                k12_engine = create_async_engine(_db_url_for(self.k12_db), connect_args={"statement_cache_size": 0})
                k12_sm = async_sessionmaker(k12_engine, expire_on_commit=False)
                try:
                    async with k12_sm() as mdb:
                        k12_admin = await self._seed_admin_user(mdb, "SUPER_ADMIN")
                        c1_id = (
                            await mdb.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
                        ).scalar_one()
                        c2_id = (
                            await mdb.execute(
                                text(
                                    """
                                    INSERT INTO campuses (code, name_en, name_ar, address_en, is_active)
                                    VALUES ('BR-NORTH', 'North Branch Campus', 'فرع الشمال', 'Sanaa', TRUE)
                                    RETURNING id::text
                                    """
                                )
                            )
                        ).scalar_one()
                        ay_id = (
                            await mdb.execute(text("SELECT id::text FROM academic_years ORDER BY start_date DESC LIMIT 1"))
                        ).scalar_one()
                        pg_id = (
                            await mdb.execute(text("SELECT id::text FROM programs_or_grades LIMIT 1"))
                        ).scalar_one_or_none()
                        if not pg_id:
                            pg_id = (
                                await mdb.execute(
                                    text(
                                        """
                                        INSERT INTO programs_or_grades (
                                            campus_id, level_type, code, name_en, name_ar, sequence_order
                                        )
                                        VALUES (CAST(:cid AS uuid), 'K12_GRADE', 'G1', 'Grade 1', 'الصف الأول', 1)
                                        RETURNING id::text
                                        """
                                    ),
                                    {"cid": c1_id},
                                )
                            ).scalar_one()
                        sec_id = (
                            await mdb.execute(
                                text(
                                    """
                                    INSERT INTO sections (program_grade_id, academic_year_id, name_en, name_ar, capacity)
                                    VALUES (CAST(:pg AS uuid), CAST(:ay AS uuid), 'G1-A', 'الصف 1-أ', 30)
                                    RETURNING id::text
                                    """
                                ),
                                {"pg": pg_id, "ay": ay_id},
                            )
                        ).scalar_one()

                        # Enroll 1 student in c1, 1 in c2 + attendance + invoices
                        for idx, cid in enumerate((c1_id, c2_id), start=1):
                            sid = (
                                await mdb.execute(
                                    text(
                                        """
                                        INSERT INTO students (
                                            admission_no, qr_badge_token, full_name_en, full_name_ar, date_of_birth, gender, status
                                        )
                                        VALUES (:adm, :qr, :en, :ar, '2016-01-01', 'MALE', 'ACTIVE')
                                        RETURNING id::text
                                        """
                                    ),
                                    {"adm": f"GRP-S{idx}", "qr": f"QR-GRP-S{idx}", "en": f"Student {idx}", "ar": f"طالب {idx}"},
                                )
                            ).scalar_one()
                            await mdb.execute(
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
                                {"sid": sid, "cid": cid, "ay": ay_id, "pg": pg_id, "sec": sec_id},
                            )
                            await mdb.execute(
                                text(
                                    """
                                    INSERT INTO student_attendance (
                                        student_id, section_id, attendance_date, status, check_in_method
                                    )
                                    VALUES (CAST(:sid AS uuid), CAST(:sec AS uuid), CURRENT_DATE, :st, 'MANUAL')
                                    """
                                ),
                                {"sid": sid, "sec": sec_id, "st": "PRESENT" if idx == 1 else "ABSENT"},
                            )
                            await mdb.execute(
                                text(
                                    """
                                    INSERT INTO student_invoices (
                                        invoice_no, student_id, campus_id, academic_year_id,
                                        funding_source, gross_amount, discount_amount, net_amount, paid_amount,
                                        due_date, currency_code, fx_rate_used, base_currency_amount, status
                                    )
                                    VALUES (
                                        :ino, CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay AS uuid),
                                        'PARENT', 1000.00, 0.00, 1000.00, :paid,
                                        CURRENT_DATE, 'USD', 1.000000, 1000.00, :st
                                    )
                                    """
                                ),
                                {
                                    "ino": f"INV-GRP-{idx}",
                                    "sid": sid,
                                    "cid": cid,
                                    "ay": ay_id,
                                    "paid": 800.00 if idx == 1 else 500.00,
                                    "st": "PARTIALLY_PAID",
                                },
                            )
                        await mdb.commit()

                    hq_token, _, _ = create_access_token(
                        user_id=k12_admin,
                        tenant_id=k12_tid,
                        roles=["SUPER_ADMIN"],
                        campus_ids=[],
                    )
                    ov_res = await client.get(
                        "/api/v1/analytics/cross-campus-overview",
                        headers={"Authorization": f"Bearer {hq_token}", "X-Tenant-Slug": self.k12_slug},
                    )
                    self.assertEqual(ov_res.status_code, 200, ov_res.text)
                    ov = ov_res.json()
                    self.assertEqual(ov["totals"]["total_campuses"], 2)
                    self.assertEqual(ov["totals"]["total_enrolled_students"], 2)
                    self.assertAlmostEqual(ov["totals"]["avg_attendance_rate_pct"], 50.0, places=1)
                    self.assertAlmostEqual(ov["totals"]["total_invoiced_net"], 2000.0, places=2)
                    self.assertAlmostEqual(ov["totals"]["total_collected_amount"], 1300.0, places=2)

                    # Campus-scoped Principal only sees their assigned campus (strict ABAC)
                    async with k12_sm() as mdb2:
                        branch_uid = await self._seed_admin_user(mdb2, "PRINCIPAL", campus_id=c2_id)
                        await mdb2.commit()
                    branch_token, _, _ = create_access_token(
                        user_id=branch_uid,
                        tenant_id=k12_tid,
                        roles=["PRINCIPAL"],
                        campus_ids=[c2_id],
                    )
                    ov_branch = await client.get(
                        "/api/v1/analytics/cross-campus-overview",
                        headers={"Authorization": f"Bearer {branch_token}", "X-Tenant-Slug": self.k12_slug},
                    )
                    self.assertEqual(ov_branch.status_code, 200, ov_branch.text)
                    self.assertEqual(ov_branch.json()["totals"]["total_campuses"], 1)
                    self.assertEqual(ov_branch.json()["campuses"][0]["campus_id"], c2_id)
                finally:
                    await k12_engine.dispose()
        finally:
            tenancy_mod.ControlSessionLocal = orig_tenancy_csm
            billing_gate_mod.ControlSessionLocal = orig_bg_csm
            onboarding_router_mod.ControlSessionLocal = orig_onb_csm
            sa_router_mod.ControlSessionLocal = orig_sa_csm
            await self._cleanup_async()
            await ctrl_engine.dispose()


if __name__ == "__main__":
    unittest.main()
