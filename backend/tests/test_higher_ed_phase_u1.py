"""Real PostgreSQL Integration Tests: Higher-Ed Upgrade Phase U1 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + University DB + K-12 DB):
  1. Migration `0030_higher_ed_admissions_and_student_affairs` applies cleanly from `0029`,
     adds audited tables with `record_row_audit_event()` triggers, and seeds 3 authentic Yemeni
     faculties & 16 specializations linked to `programs_or_grades` (`UNIVERSITY_PROGRAM`) ONLY
     for `COLLEGE_UNIVERSITY` (zero leakage into `K12_SCHOOL`).
  2. MOHE GPA & Stream Eligibility Engine:
       - Blocks a 68% Literary applicant from 80% Scientific Clinical Pharmacy (`PHARM-CL`)
         on both `POST /public/admissions/check-eligibility` and `POST /public/admissions/apply` (HTTP 422).
       - Allows a 68% Literary applicant into Business Administration (`BUS-BBA`, 60%, Literary allowed).
  3. Public Electronic Admission -> Document Magic-Byte Validation -> Tracking -> Registrar 1-Click
     Accept & Provision -> Sequential Academic IDs (`202610001`, `202610002`) -> Academic-ID Login
     with Role Assertion -> Mandatory First-Login Personal Password Activation (`must_change_password`).
  4. Student Affairs Service Request Lifecycle + Real-Time AR Financial Clearance Gate + QR-Verified
     WeasyPrint Branded PDF Generation (`EXAM_ENTRY_CARD` blocked when unpaid, allowed when paid;
     `ENROLLMENT_PROOF` generated with valid `%PDF-`, `X-Verification-Token`, and `document_verifications` row).
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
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
import app.modules.higher_ed.router as higher_ed_router_mod
from app.core.sector_rules import get_sector_institution_policy
from app.core.security import create_access_token, hash_password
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


class TestHigherEdPhaseU1Integration(unittest.TestCase):
    """End-to-end real PostgreSQL test suite for Higher-Ed Phase U1."""

    def setUp(self) -> None:
        tag = uuid4().hex[:8]
        self.ctrl_db = f"test_u1_ctrl_{tag}"
        self.uni_db = f"test_u1_uni_{tag}"
        self.k12_db = f"test_u1_k12_{tag}"
        self.uni_slug = f"msu-test-{tag}"
        self.k12_slug = f"alwaha-test-{tag}"
        self.tmp_media = Path(tempfile.mkdtemp(prefix=f"u1_media_{tag}_"))

        for dbn in (self.ctrl_db, self.uni_db, self.k12_db):
            _create_temp_db(dbn)

        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.uni_db)
        _run_alembic_tenant_head(self.k12_db)

        self._orig_ctrl_engine = tenancy_mod.control_engine
        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_bg_ctrl_sm = billing_gate_mod.ControlSessionLocal
        self._orig_media_root = higher_ed_router_mod.MEDIA_ROOT

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db), connect_args={"statement_cache_size": 0}
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)

        tenancy_mod.control_engine = self.test_ctrl_engine
        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        higher_ed_router_mod.MEDIA_ROOT = self.tmp_media

    def tearDown(self) -> None:
        tenancy_mod.control_engine = self._orig_ctrl_engine
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_bg_ctrl_sm
        higher_ed_router_mod.MEDIA_ROOT = self._orig_media_root
        shutil.rmtree(self.tmp_media, ignore_errors=True)

        for dbn in (self.uni_db, self.k12_db, self.ctrl_db):
            _drop_temp_db(dbn)

    async def _register_tenant(
        self,
        *,
        slug: str,
        db_name: str,
        inst_type: str,
        sector: str,
        name_en: str,
        name_ar: str,
    ) -> str:
        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        policy = get_sector_institution_policy(inst_type, sector)
        tid = str(uuid4())
        async with self.test_ctrl_sm() as cdb:
            await cdb.execute(
                text(
                    """
                    INSERT INTO tenants (
                        id, slug, name_en, name_ar, institution_type, institution_sector,
                        deployment_mode, db_provisioning_mode, db_host, db_port,
                        db_name, db_user, db_password_encrypted, db_ssl_mode,
                        status, enabled_modules, workspace_policy_json,
                        default_locale, currency_code, schema_version,
                        branding_config
                    )
                    VALUES (
                        CAST(:tid AS uuid), :slug, :name_en, :name_ar, :inst_type, :sector,
                        'CLOUD', 'MANAGED_CLUSTER', :host, :port,
                        :db_name, :db_user, :db_pwd, 'prefer',
                        'ACTIVE', CAST(:mods AS jsonb), '{}'::jsonb,
                        'ar', 'USD', '0031_self_paced_chapters_audio_and_mastery',
                        CAST(:brand AS jsonb)
                    )
                    """
                ),
                {
                    "tid": tid,
                    "slug": slug,
                    "name_en": name_en,
                    "name_ar": name_ar,
                    "inst_type": inst_type,
                    "sector": sector,
                    "host": u.host or "127.0.0.1",
                    "port": u.port or 5432,
                    "db_name": db_name,
                    "db_user": u.username,
                    "db_pwd": encrypt_secret(u.password or ""),
                    "mods": json.dumps(policy.default_enabled_modules),
                    "brand": json.dumps({"brand_name_en": name_en, "brand_name_ar": name_ar}),
                },
            )
            await cdb.commit()

        await seed_tenant_database(
            tenant_db_url=_db_url_for(db_name),
            institution_sector=sector,
            institution_type=inst_type,
            name_en=name_en,
            name_ar=name_ar,
            tenant_slug=slug,
        )
        return tid

    async def _seed_registrar_user(self, db_name: str, tenant_id: str) -> tuple[str, str]:
        eng = create_async_engine(_db_url_for(db_name), connect_args={"statement_cache_size": 0})
        try:
            async with eng.begin() as conn:
                uid = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (
                                username, email, password_hash, full_name_en, full_name_ar,
                                preferred_locale, is_active
                            )
                            VALUES (
                                'registrar_u1', 'registrar@msu.test', :pwd,
                                'University Registrar', 'مسجل الجامعة', 'ar', TRUE
                            )
                            RETURNING id::text
                            """
                        ),
                        {"pwd": hash_password("Registrar@2026!")},
                    )
                ).scalar_one()
                role_id = (
                    await conn.execute(text("SELECT id::text FROM roles WHERE code = 'REGISTRAR' LIMIT 1"))
                ).scalar_one()
                await conn.execute(
                    text(
                        """
                        INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                        VALUES (CAST(:uid AS uuid), CAST(:rid AS uuid), NULL)
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"uid": uid, "rid": role_id},
                )
        finally:
            await eng.dispose()

        token, _jti, _ttl = create_access_token(
            tenant_id=tenant_id,
            user_id=uid,
            campus_ids=[],
            roles=["REGISTRAR"],
            locale="ar",
        )
        return uid, token

    def test_end_to_end_higher_ed_phase_u1_and_k12_isolation(self) -> None:
        async def _run_with_cleanup() -> None:
            try:
                await _run()
            finally:
                await invalidate_tenant_cache(self.uni_slug)
                await invalidate_tenant_cache(self.k12_slug)
                await dispose_all_engines()
                await self.test_ctrl_engine.dispose()

        async def _run() -> None:
            uni_tid = await self._register_tenant(
                slug=self.uni_slug,
                db_name=self.uni_db,
                inst_type="COLLEGE_UNIVERSITY",
                sector="PRIVATE",
                name_en="Modern Specialized University",
                name_ar="الجامعة التخصصية الحديثة",
            )
            _k12_tid = await self._register_tenant(
                slug=self.k12_slug,
                db_name=self.k12_db,
                inst_type="K12_SCHOOL",
                sector="PRIVATE",
                name_en="Alwaha Model Schools",
                name_ar="مدارس الواحة الأهلية",
            )

            # 0. Verify migration 0030 head, audit triggers, and strict K-12 isolation
            uni_eng = create_async_engine(_db_url_for(self.uni_db), connect_args={"statement_cache_size": 0})
            k12_eng = create_async_engine(_db_url_for(self.k12_db), connect_args={"statement_cache_size": 0})
            try:
                async with uni_eng.connect() as conn:
                    ver = (await conn.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
                    self.assertIn(
                        ver,
                        {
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

                    for tbl in (
                        "university_faculties",
                        "university_specializations",
                        "university_admission_applications",
                        "university_student_service_requests",
                    ):
                        trig_cnt = (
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
                        self.assertEqual(trig_cnt, 1, f"Missing audit trigger on {tbl}")

                    fac_cnt = (await conn.execute(text("SELECT COUNT(*) FROM university_faculties"))).scalar_one()
                    spec_cnt = (await conn.execute(text("SELECT COUNT(*) FROM university_specializations"))).scalar_one()
                    linked_cnt = (
                        await conn.execute(
                            text(
                                """
                                SELECT COUNT(*) FROM university_specializations us
                                JOIN programs_or_grades pg ON pg.id = us.program_grade_id
                                WHERE pg.level_type = 'UNIVERSITY_PROGRAM'
                                """
                            )
                        )
                    ).scalar_one()
                    self.assertEqual(fac_cnt, 3)
                    self.assertEqual(spec_cnt, 16)
                    self.assertEqual(linked_cnt, 16)

                async with k12_eng.connect() as conn:
                    k12_fac_cnt = (await conn.execute(text("SELECT COUNT(*) FROM university_faculties"))).scalar_one()
                    k12_spec_cnt = (await conn.execute(text("SELECT COUNT(*) FROM university_specializations"))).scalar_one()
                    k12_grades_cnt = (
                        await conn.execute(
                            text("SELECT COUNT(*) FROM programs_or_grades WHERE level_type = 'K12_GRADE'")
                        )
                    ).scalar_one()
                    self.assertEqual(k12_fac_cnt, 0, "K-12 tenant must not receive university faculties")
                    self.assertEqual(k12_spec_cnt, 0, "K-12 tenant must not receive university specializations")
                    self.assertGreaterEqual(k12_grades_cnt, 12)
            finally:
                await uni_eng.dispose()
                await k12_eng.dispose()

            _reg_uid, reg_token = await self._seed_registrar_user(self.uni_db, uni_tid)
            uni_headers = {"X-Tenant-Slug": self.uni_slug}
            reg_headers = {"X-Tenant-Slug": self.uni_slug, "Authorization": f"Bearer {reg_token}"}

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url=f"https://{self.uni_slug}.edu-ye.online") as client:
                # 1. Public catalog lists all 3 faculties & 16 specializations
                cat_resp = await client.get("/api/v1/higher-ed/public/faculties-programs", headers=uni_headers)
                self.assertEqual(cat_resp.status_code, 200, cat_resp.text)
                cat_data = cat_resp.json()
                self.assertEqual(len(cat_data["faculties"]), 3)
                self.assertEqual(len(cat_data["specializations"]), 16)

                specs_by_code = {s["code"]: s for s in cat_data["specializations"]}
                clin_pharm = specs_by_code["PHARM-CL"]
                bus_bba = specs_by_code["BUS-BBA"]
                self.assertEqual(clin_pharm["min_high_school_gpa"], 80.0)
                self.assertEqual(clin_pharm["allowed_high_school_streams"], ["SCIENTIFIC"])
                self.assertEqual(bus_bba["min_high_school_gpa"], 60.0)

                # 2. MOHE Eligibility: 68% Literary BLOCKED from 80% Scientific Clinical Pharmacy
                chk_bad = await client.post(
                    "/api/v1/higher-ed/public/admissions/check-eligibility",
                    headers=uni_headers,
                    json={
                        "specialization_id": clin_pharm["id"],
                        "high_school_percentage": 68.0,
                        "high_school_stream": "LITERARY",
                    },
                )
                self.assertEqual(chk_bad.status_code, 200)
                chk_bad_data = chk_bad.json()
                self.assertFalse(chk_bad_data["eligible"])
                self.assertFalse(chk_bad_data["gpa_ok"])
                self.assertFalse(chk_bad_data["stream_ok"])
                self.assertEqual(len(chk_bad_data["reasons_ar"]), 2)

                # Submitting ineligible application to Clinical Pharmacy must fail with 422
                apply_bad = await client.post(
                    "/api/v1/higher-ed/public/admissions/apply",
                    headers=uni_headers,
                    json={
                        "first_name_ar": "خالد",
                        "last_name_ar": "العبسي",
                        "phone_whatsapp": "+967771112233",
                        "high_school_percentage": 68.0,
                        "high_school_stream": "LITERARY",
                        "primary_specialization_id": clin_pharm["id"],
                    },
                )
                self.assertEqual(apply_bad.status_code, 422, apply_bad.text)

                # 68% Literary ALLOWED into Business Administration (60%)
                chk_ok = await client.post(
                    "/api/v1/higher-ed/public/admissions/check-eligibility",
                    headers=uni_headers,
                    json={
                        "specialization_id": bus_bba["id"],
                        "high_school_percentage": 68.0,
                        "high_school_stream": "LITERARY",
                    },
                )
                self.assertEqual(chk_ok.status_code, 200)
                self.assertTrue(chk_ok.json()["eligible"])

                # 3. Magic-byte document validation: reject spoofed executable disguised as PDF
                bad_upload = await client.post(
                    "/api/v1/higher-ed/public/admissions/upload-document",
                    headers=uni_headers,
                    files={"file": ("fake.pdf", b"NOT_A_PDF_PAYLOAD", "application/pdf")},
                )
                self.assertEqual(bad_upload.status_code, 400)

                # Accept genuine PDF magic bytes and store under /media/{slug}/admissions/
                good_upload = await client.post(
                    "/api/v1/higher-ed/public/admissions/upload-document",
                    headers=uni_headers,
                    files={"file": ("hs_cert.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF", "application/pdf")},
                )
                self.assertEqual(good_upload.status_code, 201, good_upload.text)
                uploaded_doc = good_upload.json()
                self.assertTrue(uploaded_doc["url"].startswith(f"/media/{self.uni_slug}/admissions/"))

                # 4. Submit eligible electronic admission application
                apply_ok = await client.post(
                    "/api/v1/higher-ed/public/admissions/apply",
                    headers=uni_headers,
                    json={
                        "academic_year_label": "2026-2027",
                        "first_name_ar": "سارة أحمد",
                        "last_name_ar": "المقطري",
                        "full_name_en": "Sarah Ahmed Al-Maqtari",
                        "phone_whatsapp": "+967 771234567",
                        "email": "sarah.applicant@example.com",
                        "national_id_no": "01019988776",
                        "high_school_seat_no": "202699112",
                        "high_school_grad_year": 2026,
                        "high_school_percentage": 68.0,
                        "high_school_stream": "LITERARY",
                        "high_school_name": "ثانوية بلقيس",
                        "primary_specialization_id": bus_bba["id"],
                        "documents_json": [uploaded_doc],
                    },
                )
                self.assertEqual(apply_ok.status_code, 201, apply_ok.text)
                app_data = apply_ok.json()
                app_id = app_data["id"]
                app_no = app_data["application_no"]
                self.assertTrue(app_no.startswith("ADM-2026-"))
                self.assertEqual(app_data["status"], "SUBMITTED")

                # Track publicly with normalized phone match
                track_r1 = await client.get(
                    "/api/v1/higher-ed/public/admissions/track",
                    headers=uni_headers,
                    params={"application_no": app_no, "phone": "771234567"},
                )
                self.assertEqual(track_r1.status_code, 200, track_r1.text)
                self.assertEqual(track_r1.json()["status"], "SUBMITTED")
                self.assertIsNone(track_r1.json()["issued_academic_no"])

                # Wrong phone must return 404
                track_wrong = await client.get(
                    "/api/v1/higher-ed/public/admissions/track",
                    headers=uni_headers,
                    params={"application_no": app_no, "phone": "779999999"},
                )
                self.assertEqual(track_wrong.status_code, 404)

                # 5. Registrar 1-click Accept & Provision -> sequential Academic ID `202610001`
                prov_r1 = await client.post(
                    f"/api/v1/higher-ed/admissions/applications/{app_id}/accept-and-provision",
                    headers=reg_headers,
                    json={"gender": "FEMALE", "reviewer_notes": "Verified original MOHE transcript"},
                )
                self.assertEqual(prov_r1.status_code, 200, prov_r1.text)
                prov1 = prov_r1.json()
                self.assertEqual(prov1["status"], "PROVISIONED_STUDENT")
                self.assertEqual(prov1["issued_academic_no"], "202610001")
                self.assertEqual(prov1["initial_password"], "01019988776")
                self.assertTrue(prov1["must_change_password"])
                student1_id = prov1["student_id"]

                # Submit & provision a 2nd student to verify sequential Academic ID `202610002`
                apply_ok2 = await client.post(
                    "/api/v1/higher-ed/public/admissions/apply",
                    headers=uni_headers,
                    json={
                        "academic_year_label": "2026-2027",
                        "first_name_ar": "عمر يحيى",
                        "last_name_ar": "الشامي",
                        "phone_whatsapp": "+967772223344",
                        "high_school_seat_no": "202655443",
                        "high_school_percentage": 88.5,
                        "high_school_stream": "SCIENTIFIC",
                        "primary_specialization_id": clin_pharm["id"],
                    },
                )
                self.assertEqual(apply_ok2.status_code, 201)
                prov_r2 = await client.post(
                    f"/api/v1/higher-ed/admissions/applications/{apply_ok2.json()['id']}/accept-and-provision",
                    headers=reg_headers,
                    json={"gender": "MALE"},
                )
                self.assertEqual(prov_r2.status_code, 200, prov_r2.text)
                self.assertEqual(prov_r2.json()["issued_academic_no"], "202610002")

                # Public tracker now reveals issued Academic ID
                track_r2 = await client.get(
                    "/api/v1/higher-ed/public/admissions/track",
                    headers=uni_headers,
                    params={"application_no": app_no, "phone": "+967771234567"},
                )
                self.assertEqual(track_r2.status_code, 200)
                self.assertEqual(track_r2.json()["status"], "PROVISIONED_STUDENT")
                self.assertEqual(track_r2.json()["issued_academic_no"], "202610001")

                # 6. Academic-ID Login: role mismatch rejected, STUDENT role succeeds with must_change_password=True
                login_bad_role = await client.post(
                    "/api/v1/auth/login",
                    headers=uni_headers,
                    json={"identifier": "202610001", "password": prov1["initial_password"], "role": "ADMIN"},
                )
                self.assertEqual(login_bad_role.status_code, 403, login_bad_role.text)

                login_ok = await client.post(
                    "/api/v1/auth/login",
                    headers=uni_headers,
                    json={"identifier": "202610001", "password": prov1["initial_password"], "role": "STUDENT"},
                )
                self.assertEqual(login_ok.status_code, 200, login_ok.text)
                login_data = login_ok.json()
                self.assertTrue(login_data["must_change_password"])
                self.assertTrue(login_data["user"]["must_change_password"])
                stu_token = login_data["access_token"]
                stu_headers = {"X-Tenant-Slug": self.uni_slug, "Authorization": f"Bearer {stu_token}"}

                # Complete mandatory first-login personal password setup
                new_pwd = "SarahUni#2026!"
                act_resp = await client.post(
                    "/api/v1/auth/complete-first-login-password",
                    headers=stu_headers,
                    json={"new_password": new_pwd},
                )
                self.assertEqual(act_resp.status_code, 200, act_resp.text)
                self.assertFalse(act_resp.json()["must_change_password"])

                # Re-login using Academic ID + new personal password -> must_change_password=False
                login_after = await client.post(
                    "/api/v1/auth/login",
                    headers=uni_headers,
                    json={"identifier": "202610001", "password": new_pwd, "role": "STUDENT"},
                )
                self.assertEqual(login_after.status_code, 200, login_after.text)
                self.assertFalse(login_after.json()["must_change_password"])
                stu_headers = {
                    "X-Tenant-Slug": self.uni_slug,
                    "Authorization": f"Bearer {login_after.json()['access_token']}",
                }

                # 7. Student Affairs Request Lifecycle + Financial Clearance Gate + Branded QR PDFs
                # Insert an unpaid student invoice to verify Exam Entry Permit block
                uni_eng2 = create_async_engine(_db_url_for(self.uni_db), connect_args={"statement_cache_size": 0})
                try:
                    async with uni_eng2.begin() as conn:
                        campus_id = (await conn.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
                        ay_id = (await conn.execute(text("SELECT id::text FROM academic_years LIMIT 1"))).scalar_one()
                        inv_id = (
                            await conn.execute(
                                text(
                                    """
                                    INSERT INTO student_invoices (
                                        invoice_no, student_id, campus_id, academic_year_id,
                                        gross_amount, discount_amount, net_amount, paid_amount,
                                        due_date, status, currency_code
                                    )
                                    VALUES (
                                        'INV-U1-0001', CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay AS uuid),
                                        850.00, 0.00, 850.00, 0.00,
                                        :due, 'ISSUED', 'USD'
                                    )
                                    RETURNING id::text
                                    """
                                ),
                                {
                                    "sid": student1_id,
                                    "cid": campus_id,
                                    "ay": ay_id,
                                    "due": date.today() - timedelta(days=5),
                                },
                            )
                        ).scalar_one()
                finally:
                    await uni_eng2.dispose()

                clr_unpaid = await client.get("/api/v1/higher-ed/student-affairs/clearance", headers=stu_headers)
                self.assertEqual(clr_unpaid.status_code, 200)
                self.assertFalse(clr_unpaid.json()["financial_clearance_ok"])
                self.assertEqual(clr_unpaid.json()["outstanding_balance"], 850.0)

                # Exam Entry Permit PDF MUST be blocked (403 FINANCIAL_CLEARANCE_REQUIRED) while unpaid
                pdf_blocked = await client.get(
                    "/api/v1/higher-ed/student-affairs/exam-entry-permit-pdf",
                    headers=stu_headers,
                    params={"doc_kind": "EXAM_ENTRY_CARD"},
                )
                self.assertEqual(pdf_blocked.status_code, 403, pdf_blocked.text)
                self.assertEqual(pdf_blocked.json()["detail"]["code"], "FINANCIAL_CLEARANCE_REQUIRED")

                # Student submits Enrollment Proof & Exam Entry Card requests
                req_create = await client.post(
                    "/api/v1/higher-ed/student-affairs/requests",
                    headers=stu_headers,
                    json={
                        "request_type": "EXAM_ENTRY_CARD",
                        "semester_label": "Fall Semester 2026-2027",
                        "payload_json": {"reason": "Final exams entry permit"},
                    },
                )
                self.assertEqual(req_create.status_code, 201, req_create.text)
                req_id = req_create.json()["id"]
                self.assertFalse(req_create.json()["financial_clearance_ok"])

                # Settle the invoice in full -> Financial Clearance becomes TRUE
                uni_eng3 = create_async_engine(_db_url_for(self.uni_db), connect_args={"statement_cache_size": 0})
                try:
                    async with uni_eng3.begin() as conn:
                        await conn.execute(
                            text(
                                """
                                UPDATE student_invoices
                                SET paid_amount = 850.00, status = 'PAID', updated_at = NOW()
                                WHERE id = CAST(:iid AS uuid)
                                """
                            ),
                            {"iid": inv_id},
                        )
                finally:
                    await uni_eng3.dispose()

                # Registrar approves Student Affairs request -> refreshes financial_clearance_ok=True
                decide_r = await client.patch(
                    f"/api/v1/higher-ed/student-affairs/requests/{req_id}/decide",
                    headers=reg_headers,
                    json={"status": "APPROVED", "decision_notes": "Cleared & approved"},
                )
                self.assertEqual(decide_r.status_code, 200, decide_r.text)
                self.assertEqual(decide_r.json()["status"], "APPROVED")
                self.assertTrue(decide_r.json()["financial_clearance_ok"])

                # Now Exam Entry Permit PDF & Enrollment Proof PDF both succeed with valid %PDF- & QR tokens
                for kind in ("EXAM_ENTRY_CARD", "ENROLLMENT_PROOF"):
                    pdf_ok = await client.get(
                        "/api/v1/higher-ed/student-affairs/exam-entry-permit-pdf",
                        headers=stu_headers,
                        params={"doc_kind": kind, "locale": "ar"},
                    )
                    self.assertEqual(pdf_ok.status_code, 200, pdf_ok.text)
                    self.assertEqual(pdf_ok.headers.get("content-type"), "application/pdf")
                    self.assertTrue(pdf_ok.content.startswith(b"%PDF-"))
                    ver_tok = pdf_ok.headers.get("x-verification-token")
                    self.assertTrue(ver_tok and ver_tok.startswith("VER-"))

                    # Verify QR token persisted in document_verifications
                    uni_eng4 = create_async_engine(_db_url_for(self.uni_db), connect_args={"statement_cache_size": 0})
                    try:
                        async with uni_eng4.connect() as conn:
                            exists = (
                                await conn.execute(
                                    text("SELECT 1 FROM document_verifications WHERE token = :tok"),
                                    {"tok": ver_tok},
                                )
                            ).scalar_one_or_none()
                            self.assertEqual(exists, 1)
                    finally:
                        await uni_eng4.dispose()

                # 8. K-12 tenant public bootstrap still works untouched with institution_type=K12_SCHOOL
                k12_boot = await client.get(
                    "/api/v1/tenant/bootstrap",
                    headers={"X-Tenant-Slug": self.k12_slug},
                )
                self.assertEqual(k12_boot.status_code, 200)
                self.assertEqual(k12_boot.json()["institution_type"], "K12_SCHOOL")

        asyncio.run(_run_with_cleanup())


if __name__ == "__main__":
    unittest.main()
