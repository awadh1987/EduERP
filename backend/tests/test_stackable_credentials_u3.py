"""Real PostgreSQL Integration Tests: Stackable Credentials & Public Verification Upgrade Phase U3 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + isolated Tenant DBs):
  1. Control migration `0010_global_credential_registry` and Tenant migration
     `0032_stackable_programs_and_verifiable_credentials` apply cleanly with audit triggers & RBAC.
  2. Retroactive / out-of-order stacking:
     Learner passes Course B BEFORE Stackable Program exists -> Admin creates EXECUTIVE_MASTER
     Program (Course A + Course B) -> Learner passes Course A -> automatically issues
     COURSE_CERT (A), MASTER_TRACK_CERT, AND CONFIRMATION_LETTER with accurate 2-course score breakdown.
  3. Dynamic name-correction PDF re-download:
     Learner corrects a spelling typo in their full name -> re-downloads PDF -> new PDF bytes
     reflect the updated name while `verification_code` and cryptographic signature stay intact
     (verifies `%PDF-` bytes across all 3 museum-grade templates: Course Cert, Master Cert, Confirmation Letter).
  4. Public zero-auth `/api/v1/public/credentials/verify` works on BOTH tenant host AND root host
     (`edu-ye.online`) by dashed verification code and by email, enforces cross-tenant isolation,
     and immediately reports `REVOKED` after admin revocation.
  5. LinkedIn 1-click deep-link & W3C Open Badges 3.0 JSON-LD endpoint validation on both hosts.
  6. Idempotent MSU starter seeder (`seed_msu_stackable_program_u3`) runs twice cleanly.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from urllib.parse import parse_qs, urlparse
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
from app.core.sector_rules import get_sector_institution_policy
from app.core.security import create_access_token, hash_password
from app.core.tenancy import (
    dispose_all_engines,
    encrypt_secret,
    invalidate_tenant_cache,
)
from app.main import app
from app.modules.credentials.seed import seed_msu_stackable_program_u3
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
    )
    if proc.returncode != 0:
        raise RuntimeError(f"alembic_control failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")


def _run_alembic_tenant_head(db_name: str) -> None:
    env = os.environ.copy()
    env["TENANT_DATABASE_URL"] = _db_url_for(db_name, driver="postgresql+psycopg2")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic_tenant.ini", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"alembic_tenant failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")


class TestStackableCredentialsPhaseU3(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_u3_ctrl_{self.suffix}"
        self.uni_db = f"test_u3_uni_{self.suffix}"
        self.other_db = f"test_u3_other_{self.suffix}"
        self.uni_slug = f"msu-u3-{self.suffix}"
        self.other_slug = f"other-u3-{self.suffix}"
        self.media_tmp = Path(tempfile.mkdtemp(prefix=f"eduerp_u3_media_{self.suffix}_"))

        self._orig_ctrl_engine = tenancy_mod.control_engine
        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_bg_sm = billing_gate_mod.ControlSessionLocal
        self._orig_media_env = os.environ.get("MEDIA_ROOT")
        os.environ["MEDIA_ROOT"] = str(self.media_tmp)

        _create_temp_db(self.ctrl_db)
        _create_temp_db(self.uni_db)
        _create_temp_db(self.other_db)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.uni_db)
        _run_alembic_tenant_head(self.other_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.uni_db),
            tenant_slug=self.uni_slug,
            name_en="Modern Sciences University",
            name_ar="جامعة العلوم الحديثة",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.other_db),
            tenant_slug=self.other_slug,
            name_en="Other Isolated Academy",
            name_ar="أكاديمية أخرى معزولة",
            institution_type="TRAINING_INSTITUTE",
            institution_sector="PRIVATE",
        )

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)
        tenancy_mod.control_engine = self.test_ctrl_engine
        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm

        u_pg = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(str(u_pg.password or ""))
        uni_policy = get_sector_institution_policy("COLLEGE_UNIVERSITY", "PRIVATE")
        other_policy = get_sector_institution_policy("TRAINING_INSTITUTE", "PRIVATE")

        async with self.test_ctrl_sm() as cdb:
            self.uni_tenant_id = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar, institution_type, institution_sector,
                            deployment_mode, db_provisioning_mode,
                            db_host, db_port, db_name, db_user, db_password_encrypted, db_ssl_mode,
                            status, enabled_modules, workspace_policy_json,
                            default_locale, currency_code, schema_version,
                            branding_config, hide_platform_branding
                        )
                        VALUES (
                            :slug, 'Modern Sciences University', 'جامعة العلوم الحديثة',
                            'COLLEGE_UNIVERSITY', 'PRIVATE', 'CLOUD', 'MANAGED_CLUSTER',
                            :host, :port, :dbname, :dbuser, :dbpwd, 'disable',
                            'ACTIVE', CAST(:mods AS jsonb), '{}'::jsonb,
                            'ar', 'USD', '0032_stackable_programs_and_verifiable_credentials',
                            '{"brand_name_en": "Modern Sciences University", "brand_name_ar": "جامعة العلوم الحديثة"}'::jsonb,
                            FALSE
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": self.uni_slug,
                        "host": u_pg.host or "127.0.0.1",
                        "port": int(u_pg.port or 5432),
                        "dbname": self.uni_db,
                        "dbuser": u_pg.username,
                        "dbpwd": enc_pwd,
                        "mods": json.dumps(uni_policy.default_enabled_modules),
                    },
                )
            ).scalar_one()

            self.other_tenant_id = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar, institution_type, institution_sector,
                            deployment_mode, db_provisioning_mode,
                            db_host, db_port, db_name, db_user, db_password_encrypted, db_ssl_mode,
                            status, enabled_modules, workspace_policy_json,
                            default_locale, currency_code, schema_version,
                            branding_config, hide_platform_branding
                        )
                        VALUES (
                            :slug, 'Other Isolated Academy', 'أكاديمية أخرى معزولة',
                            'TRAINING_INSTITUTE', 'PRIVATE', 'CLOUD', 'MANAGED_CLUSTER',
                            :host, :port, :dbname, :dbuser, :dbpwd, 'disable',
                            'ACTIVE', CAST(:mods AS jsonb), '{}'::jsonb,
                            'ar', 'USD', '0032_stackable_programs_and_verifiable_credentials',
                            '{"brand_name_en": "Other Isolated Academy", "brand_name_ar": "أكاديمية أخرى معزولة"}'::jsonb,
                            FALSE
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": self.other_slug,
                        "host": u_pg.host or "127.0.0.1",
                        "port": int(u_pg.port or 5432),
                        "dbname": self.other_db,
                        "dbuser": u_pg.username,
                        "dbpwd": enc_pwd,
                        "mods": json.dumps(other_policy.default_enabled_modules),
                    },
                )
            ).scalar_one()
            await cdb.commit()

        await invalidate_tenant_cache(self.uni_slug)
        await invalidate_tenant_cache(self.other_slug)

    async def asyncTearDown(self) -> None:
        try:
            await invalidate_tenant_cache(self.uni_slug)
            await invalidate_tenant_cache(self.other_slug)
        except Exception:
            pass
        for eng in list(tenancy_mod._tenant_engines.values()):
            await eng.dispose()
        tenancy_mod._tenant_engines.clear()
        tenancy_mod._tenant_sessionmakers.clear()
        await self.test_ctrl_engine.dispose()

        tenancy_mod.control_engine = self._orig_ctrl_engine
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_bg_sm
        if self._orig_media_env is None:
            os.environ.pop("MEDIA_ROOT", None)
        else:
            os.environ["MEDIA_ROOT"] = self._orig_media_env

        shutil.rmtree(self.media_tmp, ignore_errors=True)
        _drop_temp_db(self.other_db)
        _drop_temp_db(self.uni_db)
        _drop_temp_db(self.ctrl_db)

    async def _create_user_and_token(
        self,
        db_name: str,
        tenant_id: str,
        tenant_slug: str,
        username: str,
        role_code: str,
        *,
        full_name_en: str,
        full_name_ar: str,
        email: str,
    ) -> tuple[str, str]:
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
                role_id = (
                    await conn.execute(
                        text("SELECT id::text FROM roles WHERE code = :rc LIMIT 1"),
                        {"rc": role_code},
                    )
                ).scalar_one()
                uid = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, preferred_locale, is_active)
                            VALUES (:u, :e, :p, :en, :ar, 'en', TRUE)
                            RETURNING id::text
                            """
                        ),
                        {
                            "u": username,
                            "e": email,
                            "p": hash_password("SecurePass#2026!"),
                            "en": full_name_en,
                            "ar": full_name_ar,
                        },
                    )
                ).scalar_one()
                await conn.execute(
                    text(
                        """
                        INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                        VALUES (CAST(:uid AS uuid), CAST(:rid AS uuid), CAST(:cid AS uuid))
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"uid": uid, "rid": role_id, "cid": campus_id},
                )
        finally:
            await eng.dispose()

        token, _jti, _ttl = create_access_token(
            tenant_id=tenant_id,
            user_id=uid,
            campus_ids=[campus_id],
            roles=[role_code],
            locale="en",
            extra_claims={"tenant_slug": tenant_slug},
        )
        return uid, token

    async def test_phase_u3_stackable_credentials_end_to_end(self) -> None:
        # 1. Verify Control 0010 & Tenant 0032 heads and audit triggers
        async with self.test_ctrl_sm() as cdb:
            ctrl_ver = (await cdb.execute(text("SELECT version_num FROM alembic_version_control"))).scalar_one()
            self.assertIn(
                ctrl_ver,
                {
                    "0010_global_credential_registry",
                    "0011_platform_notification_and_backup_settings",
                    "0012_platform_client_releases",
                    "0013_oxengl_custom_domains_and_extended_branding",
                    "0014_edge_kit_entitlement_and_release_subscription_gate",
                },
            )
            reg_exists = (await cdb.execute(text("SELECT to_regclass('public.global_credential_registry') IS NOT NULL"))).scalar_one()
            self.assertTrue(reg_exists)

        uni_eng = create_async_engine(
            _db_url_for(self.uni_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        try:
            async with uni_eng.begin() as conn:
                t_ver = (await conn.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
                self.assertIn(
                    t_ver,
                    {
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
                    "stackable_credential_programs",
                    "stackable_program_courses",
                    "issued_verifiable_credentials",
                ):
                    trg = int(
                        (
                            await conn.execute(
                                text("SELECT COUNT(*) FROM pg_trigger WHERE tgname = :tg"),
                                {"tg": f"trg_audit_{tbl}"},
                            )
                        ).scalar_one()
                    )
                    self.assertEqual(trg, 1, f"Missing audit trigger on {tbl}")
        finally:
            await uni_eng.dispose()

        # 2. Create Admin and Learner (with intentional typo in Learner's initial name!)
        _admin_uid, admin_token = await self._create_user_and_token(
            self.uni_db,
            self.uni_tenant_id,
            self.uni_slug,
            f"admin_u3_{self.suffix}",
            "PRINCIPAL",
            full_name_en="Dean Academic Admin",
            full_name_ar="عميد الشؤون الأكاديمية",
            email=f"dean-{self.suffix}@msu.edu.ye",
        )
        learner_email = f"learner-{self.suffix}@msu.edu.ye"
        learner_uid, learner_token = await self._create_user_and_token(
            self.uni_db,
            self.uni_tenant_id,
            self.uni_slug,
            f"learner_u3_{self.suffix}",
            "STUDENT",
            full_name_en="Ahmd Al-Mansoor Typo",
            full_name_ar="أحمد المنصور (خطأ إملائي)",
            email=learner_email,
        )

        # 3. Run Idempotent MSU Phase U3 Seeder TWICE (EXEC-STRAT-101 + EXEC-FIN-102 + MINI-MBA-EXEC)
        seed1 = await seed_msu_stackable_program_u3(
            _db_url_for(self.uni_db), tenant_slug=self.uni_slug, media_root=self.media_tmp
        )
        seed2 = await seed_msu_stackable_program_u3(
            _db_url_for(self.uni_db), tenant_slug=self.uni_slug, media_root=self.media_tmp
        )
        self.assertEqual(seed1["strat_course_id"], seed2["strat_course_id"])
        self.assertEqual(seed1["fin_course_id"], seed2["fin_course_id"])
        self.assertEqual(seed1["program_id"], seed2["program_id"])

        course_a_id = seed1["strat_course_id"]
        course_b_id = seed1["fin_course_id"]

        uni_host = f"{self.uni_slug}.edu-ye.online"
        other_host = f"{self.other_slug}.edu-ye.online"
        root_host = "edu-ye.online"

        admin_hdrs = {"Authorization": f"Bearer {admin_token}", "Host": uni_host}
        learner_hdrs = {"Authorization": f"Bearer {learner_token}", "Host": uni_host}

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            # ------------------------------------------------------------------
            # SCENARIO 1: Retroactive Out-of-Order Stacking
            #   Step 1A: Learner passes Course B (EXEC-FIN-102) BEFORE Executive Master Program exists!
            # ------------------------------------------------------------------
            quiz_b_res = await client.get(
                f"/api/v1/lms/courses/{course_b_id}/mastery-quiz?include_answers=true",
                headers=admin_hdrs,
            )
            self.assertEqual(quiz_b_res.status_code, 200, quiz_b_res.text)
            answers_b = {q["id"]: q["correct_key"] for q in quiz_b_res.json()["questions"]}
            self.assertEqual(len(answers_b), 3)

            submit_b = await client.post(
                f"/api/v1/lms/courses/{course_b_id}/mastery-quiz/submit",
                headers=learner_hdrs,
                json={"answers": answers_b},
            )
            self.assertEqual(submit_b.status_code, 200, submit_b.text)
            sub_b_body = submit_b.json()
            self.assertTrue(sub_b_body["quiz_passed"])
            self.assertEqual(sub_b_body["score_percent"], 100.0)
            self.assertIsNotNone(sub_b_body["course_credential"])
            cert_b = sub_b_body["course_credential"]
            self.assertEqual(cert_b["credential_kind"], "COURSE_CERT")
            self.assertRegex(cert_b["verification_code"], r"^[A-Z0-9]{2,5}-\d{3}-\d{3}-\d{3}$")
            self.assertEqual(len(sub_b_body["unlocked_programs"]), 0)

            # Step 1B: Admin NOW creates an EXECUTIVE_MASTER Stackable Program bundling Course A + Course B
            #          (AFTER Learner already passed Course B!)
            create_prog = await client.post(
                "/api/v1/credentials/programs",
                headers=admin_hdrs,
                json={
                    "code": f"EXEC-MASTER-{self.suffix.upper()}",
                    "program_type": "EXECUTIVE_MASTER",
                    "title_ar": "الماجستير التنفيذي في القيادة الاستراتيجية والمالية",
                    "title_en": "Executive Master in Strategic & Financial Leadership",
                    "badge_color": "amber",
                    "estimated_total_hours": 22.0,
                    "auto_issue_on_completion": True,
                    "include_confirmation_letter": True,
                    "is_active": True,
                    "courses": [
                        {"lms_course_id": course_a_id, "sort_order": 1, "is_required": True},
                        {"lms_course_id": course_b_id, "sort_order": 2, "is_required": True},
                    ],
                },
            )
            self.assertEqual(create_prog.status_code, 201, create_prog.text)
            exec_master_prog_id = create_prog.json()["id"]

            # Step 1C: Learner passes Course A (EXEC-STRAT-101) with 4/5 = 80% (>= 70% pass)
            quiz_a_res = await client.get(
                f"/api/v1/lms/courses/{course_a_id}/mastery-quiz?include_answers=true",
                headers=admin_hdrs,
            )
            self.assertEqual(quiz_a_res.status_code, 200, quiz_a_res.text)
            q_a_list = quiz_a_res.json()["questions"]
            self.assertEqual(len(q_a_list), 5)
            answers_a = {}
            for idx, q in enumerate(q_a_list):
                if idx == 4:
                    # Deliberately pick wrong answer on Q5 so score is 80.0%
                    wrong_opt = next(o["key"] for o in q["options"] if o["key"] != q["correct_key"])
                    answers_a[q["id"]] = wrong_opt
                else:
                    answers_a[q["id"]] = q["correct_key"]

            submit_a = await client.post(
                f"/api/v1/lms/courses/{course_a_id}/mastery-quiz/submit",
                headers=learner_hdrs,
                json={"answers": answers_a},
            )
            self.assertEqual(submit_a.status_code, 200, submit_a.text)
            sub_a_body = submit_a.json()
            self.assertTrue(sub_a_body["quiz_passed"])
            self.assertEqual(sub_a_body["score_percent"], 80.0)
            cert_a = sub_a_body["course_credential"]
            self.assertIsNotNone(cert_a)
            self.assertEqual(cert_a["credential_kind"], "COURSE_CERT")

            # Passing Course A must retroactively count Course B and unlock BOTH MINI-MBA-EXEC & EXEC-MASTER!
            unlocked = sub_a_body["unlocked_programs"]
            self.assertGreaterEqual(len(unlocked), 2)
            master_unlock = next(u for u in unlocked if u["program_id"] == exec_master_prog_id)
            master_cert = master_unlock["program_credential"]
            conf_letter = master_unlock["confirmation_letter"]
            self.assertIsNotNone(master_cert)
            self.assertIsNotNone(conf_letter)
            self.assertEqual(master_cert["credential_kind"], "MASTER_TRACK_CERT")
            self.assertEqual(conf_letter["credential_kind"], "CONFIRMATION_LETTER")
            self.assertEqual(conf_letter["score_percent"], 90.0)  # Avg(80%, 100%) = 90.0%
            self.assertEqual(len(conf_letter["course_breakdown_json"]), 2)
            breakdown_scores = {
                item["lms_course_id"]: item["score_percent"]
                for item in conf_letter["course_breakdown_json"]
            }
            self.assertEqual(breakdown_scores[course_a_id], 80.0)
            self.assertEqual(breakdown_scores[course_b_id], 100.0)

            # Verify idempotency via POST /api/v1/credentials/reconcile-my-stack
            reconcile_res = await client.post("/api/v1/credentials/reconcile-my-stack", headers=learner_hdrs)
            self.assertEqual(reconcile_res.status_code, 200, reconcile_res.text)
            self.assertEqual(len(reconcile_res.json()["newly_issued"]), 0)

            # Verify /api/v1/credentials/my returns full wallet + 100% progress
            my_res = await client.get("/api/v1/credentials/my", headers=learner_hdrs)
            self.assertEqual(my_res.status_code, 200, my_res.text)
            my_body = my_res.json()
            self.assertGreaterEqual(len(my_body["credentials"]), 6)

            # ------------------------------------------------------------------
            # SCENARIO 2: Museum-Grade PDFs + Dynamic Name-Correction Re-Download
            # ------------------------------------------------------------------
            # Download all 3 templates before correction
            pdf_course_before = await client.get(
                f"/api/v1/credentials/{cert_a['id']}/pdf?lang=en",
                headers=learner_hdrs,
            )
            self.assertEqual(pdf_course_before.status_code, 200)
            self.assertTrue(pdf_course_before.content.startswith(b"%PDF-"))
            self.assertEqual(
                pdf_course_before.headers["X-Credential-Verification-Code"],
                cert_a["verification_code"],
            )

            pdf_master_before = await client.get(
                f"/api/v1/credentials/{master_cert['id']}/pdf?lang=en",
                headers=learner_hdrs,
            )
            self.assertEqual(pdf_master_before.status_code, 200)
            self.assertTrue(pdf_master_before.content.startswith(b"%PDF-"))
            self.assertEqual(
                pdf_master_before.headers["X-Credential-Verification-Code"],
                master_cert["verification_code"],
            )

            pdf_letter_before = await client.get(
                f"/api/v1/credentials/{conf_letter['id']}/pdf?lang=ar",
                headers=learner_hdrs,
            )
            self.assertEqual(pdf_letter_before.status_code, 200)
            self.assertTrue(pdf_letter_before.content.startswith(b"%PDF-"))

            # Learner fixes the spelling typo in their profile name!
            corrected_en = "Ahmed Al-Mansoor"
            corrected_ar = "أحمد المنصور"
            patch_profile = await client.patch(
                "/api/v1/auth/me/profile",
                headers=learner_hdrs,
                json={"full_name_en": corrected_en, "full_name_ar": corrected_ar},
            )
            self.assertEqual(patch_profile.status_code, 200, patch_profile.text)

            # Re-download Master Certificate PDF -> must reflect corrected name while preserving Verification ID!
            pdf_master_after = await client.get(
                f"/api/v1/credentials/{master_cert['id']}/pdf?lang=en",
                headers=learner_hdrs,
            )
            self.assertEqual(pdf_master_after.status_code, 200)
            self.assertTrue(pdf_master_after.content.startswith(b"%PDF-"))
            self.assertEqual(
                pdf_master_after.headers["X-Credential-Verification-Code"],
                master_cert["verification_code"],
            )
            self.assertEqual(pdf_master_after.headers["X-Credential-Holder-Name"], corrected_en)
            self.assertNotEqual(pdf_master_before.content, pdf_master_after.content)
            # WeasyPrint embeds <meta name="author"> / <title> inside PDF ObjStm FlateDecode streams
            pdf_decompressed = bytearray(pdf_master_after.content)
            for stream_bytes in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf_master_after.content, re.S):
                try:
                    pdf_decompressed.extend(zlib.decompress(stream_bytes))
                except Exception:
                    pass
            has_updated_name = (
                corrected_en.encode("utf-8") in pdf_decompressed
                or corrected_en.encode("utf-16-be") in pdf_decompressed
            )
            self.assertTrue(
                has_updated_name,
                "Updated holder name not found in regenerated PDF streams/metadata.",
            )

            # ------------------------------------------------------------------
            # SCENARIO 3: Zero-Auth Public Verification (Tenant Host & Root Host) + Revocation
            # ------------------------------------------------------------------
            master_code = master_cert["verification_code"]

            # 3A: Verify by dashed code on TENANT host (no Authorization header!)
            v_tenant_code = await client.get(
                f"/api/v1/public/credentials/verify?query={master_code}",
                headers={"Host": uni_host},
            )
            self.assertEqual(v_tenant_code.status_code, 200, v_tenant_code.text)
            vt_body = v_tenant_code.json()
            self.assertEqual(vt_body["status"], "VALID")
            self.assertTrue(vt_body["verified"])
            self.assertTrue(vt_body["signature_valid"])
            self.assertEqual(vt_body["credential"]["holder_full_name"], corrected_en)
            self.assertEqual(vt_body["credential"]["verification_code"], master_code)
            self.assertNotIn("holder_email", vt_body["credential"])
            self.assertIn("@msu.edu.ye", vt_body["credential"]["holder_email_masked"])

            # 3B: Verify by dashed code on ROOT platform host (`edu-ye.online`, zero auth!)
            v_root_code = await client.get(
                f"/api/v1/public/credentials/verify?code={conf_letter['verification_code']}",
                headers={"Host": root_host},
            )
            self.assertEqual(v_root_code.status_code, 200, v_root_code.text)
            vr_body = v_root_code.json()
            self.assertEqual(vr_body["status"], "VALID")
            self.assertTrue(vr_body["verified"])
            self.assertTrue(vr_body["signature_valid"])
            self.assertEqual(vr_body["credential"]["tenant_slug"], self.uni_slug)
            self.assertEqual(len(vr_body["credential"]["course_breakdown_json"]), 2)

            # 3C: Verify by EMAIL on ROOT host (resolves via SHA-256 holder_email_hash in global_credential_registry)
            v_root_email = await client.get(
                f"/api/v1/public/credentials/verify?email={learner_email}",
                headers={"Host": root_host},
            )
            self.assertEqual(v_root_email.status_code, 200, v_root_email.text)
            ve_body = v_root_email.json()
            self.assertEqual(ve_body["lookup_mode"], "EMAIL")
            self.assertEqual(ve_body["status"], "VALID")
            self.assertGreaterEqual(ve_body["total_matches"], 6)

            # 3D: Strict cross-tenant isolation on another tenant's subdomain
            v_other = await client.get(
                f"/api/v1/public/credentials/verify?code={master_code}",
                headers={"Host": other_host},
            )
            self.assertEqual(v_other.status_code, 200)
            self.assertEqual(v_other.json()["status"], "NOT_FOUND")
            self.assertFalse(v_other.json()["verified"])

            # ------------------------------------------------------------------
            # SCENARIO 4: LinkedIn 1-Click Share & W3C Open Badges 3.0 JSON-LD
            # ------------------------------------------------------------------
            li_url = vt_body["credential"]["linkedin_add_url"]
            parsed_li = urlparse(li_url)
            self.assertEqual(parsed_li.netloc, "www.linkedin.com")
            self.assertEqual(parsed_li.path, "/profile/add")
            qs_li = parse_qs(parsed_li.query)
            self.assertEqual(qs_li["startTask"], ["CERTIFICATION_NAME"])
            self.assertEqual(qs_li["certId"], [master_code])
            self.assertIn(f"/verify?code={master_code}", qs_li["certUrl"][0])

            ob_root = await client.get(
                f"/api/v1/public/credentials/openbadge/{master_code}",
                headers={"Host": root_host},
            )
            self.assertEqual(ob_root.status_code, 200, ob_root.text)
            ob_body = ob_root.json()
            self.assertIn("https://www.w3.org/ns/credentials/v2", ob_body["@context"])
            self.assertIn("OpenBadgeCredential", ob_body["type"])
            self.assertEqual(ob_body["credentialSubject"]["name"], corrected_en)
            self.assertTrue(ob_body["proof"]["signatureValid"])

            # 3E: Admin revokes Master Certificate -> Public /verify reports REVOKED on BOTH hosts
            revoke_res = await client.post(
                f"/api/v1/credentials/issued/{master_cert['id']}/revoke",
                headers=admin_hdrs,
                json={"reason": "Academic audit test revocation"},
            )
            self.assertEqual(revoke_res.status_code, 200, revoke_res.text)
            self.assertEqual(revoke_res.json()["status"], "REVOKED")

            v_after_rev_tenant = await client.get(
                f"/api/v1/public/credentials/verify?code={master_code}",
                headers={"Host": uni_host},
            )
            self.assertEqual(v_after_rev_tenant.status_code, 200)
            self.assertEqual(v_after_rev_tenant.json()["status"], "REVOKED")
            self.assertFalse(v_after_rev_tenant.json()["verified"])
            self.assertEqual(
                v_after_rev_tenant.json()["credential"]["revoke_reason"],
                "Academic audit test revocation",
            )

            v_after_rev_root = await client.get(
                f"/api/v1/public/credentials/verify?code={master_code}",
                headers={"Host": root_host},
            )
            self.assertEqual(v_after_rev_root.status_code, 200)
            self.assertEqual(v_after_rev_root.json()["status"], "REVOKED")
            self.assertFalse(v_after_rev_root.json()["verified"])


if __name__ == "__main__":
    unittest.main()
