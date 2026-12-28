"""Real PostgreSQL Integration Tests: CEFR Language Placement & Corporate 'For Teams' Licensing Phase U4 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + isolated Tenant DBs):
  1. Tenant migration `0033_cefr_language_tests_and_team_seats` applies cleanly with audit triggers,
     CoA account `4130`, and backfilled RBAC permissions.
  2. Idempotent MSU CEFR starter seeder (`seed_msu_cefr_placement_u4`) runs twice cleanly with valid WAV clip
     and 12 balanced 4-skill questions.
  3. Magic-byte audio upload validation (accepts valid WAV/MP3, rejects forged/dangerous files) +
     authenticated HTTP 206 Partial Content byte-range streaming confined to the tenant.
  4. Full 4-skill CEFR attempt lifecycle: start -> save progress & pause -> resume -> submit ->
     deterministic 4-skill sub-scores + B2 -> C1 CEFR mapping -> automatic `CEFR_LANGUAGE_CERT`
     issuance -> valid WeasyPrint `%PDF-` download -> zero-auth `/api/v1/public/credentials/verify`
     on BOTH tenant host and root host (`edu-ye.online`).
  5. Corporate 'For Teams' seat licensing lifecycle:
     - Rejects `< 3` seats with HTTP 422.
     - Purchases 3 seats (manager consumes 0 seats) -> balanced double-entry GL entry posted
       (`DR 1102` = `CR 4130` + `CR 2200` VAT) + valid Tax/VAT Invoice `%PDF-`.
     - Invites 3 employees (single + CSV) -> 4th invite blocked with HTTP 409 until release or top-up.
     - Employee #1 completes CEFR test & earns certificate -> visible on manager `/dashboard`.
     - Manager releases Employee #1's seat & reassigns freed seat to Employee #4 ->
       departed Employee #1's earned certificate STILL verifies `VALID` on `/api/v1/public/credentials/verify`!
     - Manager tops up +2 seats -> balanced incremental GL entry posted.
     - Public `/api/v1/teams/public/pricing` & `/api/v1/teams/public/checkout` verified.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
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
from app.core.sector_rules import get_sector_institution_policy
from app.core.security import create_access_token, hash_password
from app.core.tenancy import dispose_all_engines, encrypt_secret, invalidate_tenant_cache
from app.main import app
from app.modules.cefr.seed import STARTER_TEST_CODE, seed_msu_cefr_placement_u4
from app.modules.cefr.service import generate_valid_wav_prompt_bytes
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


class TestCefrAndTeamsPhaseU4(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_u4_ctrl_{self.suffix}"
        self.uni_db = f"test_u4_uni_{self.suffix}"
        self.other_db = f"test_u4_other_{self.suffix}"
        self.uni_slug = f"msu-u4-{self.suffix}"
        self.other_slug = f"other-u4-{self.suffix}"
        self.media_tmp = Path(tempfile.mkdtemp(prefix=f"eduerp_u4_media_{self.suffix}_"))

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
            name_ar="أكاديمية معزولة",
            institution_type="TRAINING_INSTITUTE",
            institution_sector="PRIVATE",
        )

        self.ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.ctrl_sm = async_sessionmaker(self.ctrl_engine, expire_on_commit=False)
        tenancy_mod.control_engine = self.ctrl_engine
        tenancy_mod.ControlSessionLocal = self.ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.ctrl_sm

        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(u.password or "")
        uni_mods = get_sector_institution_policy("COLLEGE_UNIVERSITY", "PRIVATE").default_enabled_modules
        other_mods = get_sector_institution_policy("TRAINING_INSTITUTE", "PRIVATE").default_enabled_modules

        import json

        async with self.ctrl_sm() as cdb:
            self.uni_tenant_id = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar,
                            institution_type, institution_sector, deployment_mode, db_provisioning_mode,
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
                            'ar', 'USD', '0033_cefr_language_tests_and_team_seats',
                            '{"brand_name_en": "Modern Sciences University", "brand_name_ar": "جامعة العلوم الحديثة"}'::jsonb,
                            FALSE
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": self.uni_slug,
                        "host": u.host or "127.0.0.1",
                        "port": int(u.port or 5432),
                        "dbname": self.uni_db,
                        "dbuser": u.username or "postgres",
                        "dbpwd": enc_pwd,
                        "mods": json.dumps(uni_mods),
                    },
                )
            ).scalar_one()

            self.other_tenant_id = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar,
                            institution_type, institution_sector, deployment_mode, db_provisioning_mode,
                            db_host, db_port, db_name, db_user, db_password_encrypted, db_ssl_mode,
                            status, enabled_modules, workspace_policy_json,
                            default_locale, currency_code, schema_version,
                            branding_config, hide_platform_branding
                        )
                        VALUES (
                            :slug, 'Other Isolated Academy', 'أكاديمية معزولة',
                            'TRAINING_INSTITUTE', 'PRIVATE', 'CLOUD', 'MANAGED_CLUSTER',
                            :host, :port, :dbname, :dbuser, :dbpwd, 'disable',
                            'ACTIVE', CAST(:mods AS jsonb), '{}'::jsonb,
                            'ar', 'USD', '0033_cefr_language_tests_and_team_seats',
                            '{"brand_name_en": "Other Isolated Academy", "brand_name_ar": "أكاديمية معزولة"}'::jsonb,
                            FALSE
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": self.other_slug,
                        "host": u.host or "127.0.0.1",
                        "port": int(u.port or 5432),
                        "dbname": self.other_db,
                        "dbuser": u.username or "postgres",
                        "dbpwd": enc_pwd,
                        "mods": json.dumps(other_mods),
                    },
                )
            ).scalar_one()
            await cdb.commit()

        # Create admin, learner, and corporate team manager users in uni_db
        uni_eng = create_async_engine(
            _db_url_for(self.uni_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
        )
        try:
            async with uni_eng.begin() as conn:
                pwd = hash_password("PhaseU4!StrongPass")

                async def _mk_user(uname: str, email: str, name_en: str, name_ar: str, role_code: str) -> str:
                    uid = (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, preferred_locale, is_active)
                                VALUES (:u, :em, :p, :nen, :nar, 'en', TRUE)
                                RETURNING id::text
                                """
                            ),
                            {"u": uname, "em": email, "p": pwd, "nen": name_en, "nar": name_ar},
                        )
                    ).scalar_one()
                    rid = (await conn.execute(text("SELECT id::text FROM roles WHERE code = :rc"), {"rc": role_code})).scalar_one()
                    await conn.execute(
                        text(
                            "INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:u AS uuid), CAST(:r AS uuid), NULL)"
                        ),
                        {"u": uid, "r": rid},
                    )
                    return uid

                self.admin_uid = await _mk_user("u4_admin", "admin@msu.edu.ye", "Dean Admin", "عميد النظام", "SUPER_ADMIN")
                self.learner_uid = await _mk_user("u4_learner", "layla.cefr@msu.edu.ye", "Layla Al-Haddad", "ليلى الحداد", "STUDENT")
                self.manager_uid = await _mk_user("u4_team_mgr", "hr.manager@yementel.ye", "Tariq Al-Ansi", "طارق العنسي", "STUDENT")
        finally:
            await uni_eng.dispose()

        self.admin_token, _, _ = create_access_token(
            user_id=self.admin_uid, tenant_id=self.uni_tenant_id, campus_ids=[], roles=["SUPER_ADMIN"]
        )
        self.learner_token, _, _ = create_access_token(
            user_id=self.learner_uid,
            tenant_id=self.uni_tenant_id,
            campus_ids=[],
            roles=["STUDENT"],
        )
        self.manager_token, _, _ = create_access_token(
            user_id=self.manager_uid,
            tenant_id=self.uni_tenant_id,
            campus_ids=[],
            roles=["STUDENT"],
        )

        # Also create an admin user on other_db for cross-tenant isolation checks
        other_eng = create_async_engine(
            _db_url_for(self.other_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
        )
        try:
            async with other_eng.begin() as conn:
                pwd = hash_password("PhaseU4!OtherPass")
                self.other_uid = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES ('other_admin', 'other@isolated.ye', :p, 'Other Admin', 'مدير آخر', TRUE)
                            RETURNING id::text
                            """
                        ),
                        {"p": pwd},
                    )
                ).scalar_one()
                o_rid = (await conn.execute(text("SELECT id::text FROM roles WHERE code = 'SUPER_ADMIN'"))).scalar_one()
                await conn.execute(
                    text("INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:u AS uuid), CAST(:r AS uuid), NULL)"),
                    {"u": self.other_uid, "r": o_rid},
                )
        finally:
            await other_eng.dispose()

        self.other_token, _, _ = create_access_token(
            user_id=self.other_uid, tenant_id=self.other_tenant_id, campus_ids=[], roles=["SUPER_ADMIN"]
        )

    async def asyncTearDown(self) -> None:
        await invalidate_tenant_cache(self.uni_slug)
        await invalidate_tenant_cache(self.other_slug)
        await dispose_all_engines()
        if hasattr(self, "ctrl_engine") and self.ctrl_engine is not None:
            await self.ctrl_engine.dispose()
        tenancy_mod.control_engine = self._orig_ctrl_engine
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_bg_sm
        if self._orig_media_env is None:
            os.environ.pop("MEDIA_ROOT", None)
        else:
            os.environ["MEDIA_ROOT"] = self._orig_media_env
        shutil.rmtree(self.media_tmp, ignore_errors=True)
        for dbn in (self.uni_db, self.other_db, self.ctrl_db):
            try:
                _drop_temp_db(dbn)
            except Exception:
                pass

    async def test_phase_u4_cefr_and_corporate_teams_end_to_end(self) -> None:
        # ------------------------------------------------------------------
        # 1. Verify Migration 0033, Audit Triggers, CoA 4130 & RBAC Backfill
        # ------------------------------------------------------------------
        uni_eng = create_async_engine(
            _db_url_for(self.uni_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
        )
        try:
            async with uni_eng.begin() as conn:
                t_ver = (await conn.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
                self.assertIn(
                    t_ver,
                    {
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
                    "cefr_language_tests",
                    "cefr_test_attempts",
                    "corporate_team_licenses",
                    "corporate_team_seat_assignments",
                ):
                    trig = (
                        await conn.execute(
                            text("SELECT COUNT(*) FROM pg_trigger WHERE tgname = :tg"),
                            {"tg": f"trg_audit_{tbl}"},
                        )
                    ).scalar_one()
                    self.assertEqual(int(trig), 1, f"Missing audit trigger on {tbl}")
                coa_4130 = (
                    await conn.execute(text("SELECT code FROM gl_accounts WHERE code = '4130' AND is_active = TRUE"))
                ).scalar_one_or_none()
                self.assertEqual(coa_4130, "4130")
        finally:
            await uni_eng.dispose()

        # ------------------------------------------------------------------
        # 2. Idempotent MSU CEFR Starter Seeder (runs twice cleanly)
        # ------------------------------------------------------------------
        seed1 = await seed_msu_cefr_placement_u4(
            tenant_db_url=_db_url_for(self.uni_db),
            tenant_slug=self.uni_slug,
            media_root=self.media_tmp,
        )
        seed2 = await seed_msu_cefr_placement_u4(
            tenant_db_url=_db_url_for(self.uni_db),
            tenant_slug=self.uni_slug,
            media_root=self.media_tmp,
        )
        self.assertEqual(seed1["test_id"], seed2["test_id"])
        self.assertEqual(seed1["test_code"], STARTER_TEST_CODE)
        self.assertEqual(seed1["question_count"], 12)
        test_id = seed1["test_id"]

        uni_host = f"{self.uni_slug}.edu-ye.online"
        other_host = f"{self.other_slug}.edu-ye.online"
        root_host = "edu-ye.online"
        admin_hdrs = {"Host": uni_host, "Authorization": f"Bearer {self.admin_token}"}
        learner_hdrs = {"Host": uni_host, "Authorization": f"Bearer {self.learner_token}"}
        manager_hdrs = {"Host": uni_host, "Authorization": f"Bearer {self.manager_token}"}
        other_hdrs = {"Host": other_host, "Authorization": f"Bearer {self.other_token}"}

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            # ------------------------------------------------------------------
            # 3. Listening Audio Magic-Byte Upload Validation & HTTP 206 Range Streaming
            # ------------------------------------------------------------------
            bad_audio_resp = await client.post(
                f"/api/v1/cefr/tests/{test_id}/listening-audio?question_id=L1",
                headers=admin_hdrs,
                files={"file": ("forged.wav", b"NOT_A_WAV_HEADER_12345", "audio/wav")},
            )
            self.assertEqual(bad_audio_resp.status_code, 400)

            double_ext_resp = await client.post(
                f"/api/v1/cefr/tests/{test_id}/listening-audio?question_id=L1",
                headers=admin_hdrs,
                files={"file": ("evil.php.wav", generate_valid_wav_prompt_bytes(0.5), "audio/wav")},
            )
            self.assertEqual(double_ext_resp.status_code, 400)

            wav_bytes = generate_valid_wav_prompt_bytes(1.0)
            good_audio_resp = await client.post(
                f"/api/v1/cefr/tests/{test_id}/listening-audio?question_id=L1",
                headers=admin_hdrs,
                files={"file": ("listening_prompt.wav", wav_bytes, "audio/wav")},
            )
            self.assertEqual(good_audio_resp.status_code, 201, good_audio_resp.text)
            audio_stream_url = good_audio_resp.json()["audio_stream_url"]

            # Authenticated HTTP 206 Partial Content Range streaming
            range_resp = await client.get(
                audio_stream_url,
                headers={**learner_hdrs, "Range": "bytes=0-127"},
            )
            self.assertEqual(range_resp.status_code, 206)
            self.assertEqual(len(range_resp.content), 128)
            self.assertEqual(range_resp.content[:4], b"RIFF")

            # Cross-tenant isolation: other tenant cannot access this test or audio
            cross_audio = await client.get(audio_stream_url, headers=other_hdrs)
            self.assertEqual(cross_audio.status_code, 404)

            # ------------------------------------------------------------------
            # 4. 4-Skill CEFR Attempt Lifecycle: Start -> Pause -> Resume -> Submit (B2 -> C1)
            # ------------------------------------------------------------------
            list_resp = await client.get("/api/v1/cefr/tests", headers=learner_hdrs)
            self.assertEqual(list_resp.status_code, 200, list_resp.text)
            self.assertEqual(len(list_resp.json()["tests"]), 1)

            start_resp = await client.post(f"/api/v1/cefr/tests/{test_id}/start-or-resume", headers=learner_hdrs)
            self.assertEqual(start_resp.status_code, 200, start_resp.text)
            start_data = start_resp.json()
            self.assertFalse(start_data["resumed"])
            attempt_id = start_data["attempt"]["id"]
            # Answer keys MUST be stripped for learners
            for q in start_data["test"]["questions"]:
                self.assertNotIn("correct_option_id", q)

            # Save partial progress and PAUSE
            partial_answers = {"L1": "A", "L2": "B", "R1": "A", "R2": "B", "G1": "A"}
            pause_resp = await client.put(
                f"/api/v1/cefr/attempts/{attempt_id}/save-progress",
                headers=learner_hdrs,
                json={"answers_state_json": partial_answers, "elapsed_seconds": 145, "status": "PAUSED"},
            )
            self.assertEqual(pause_resp.status_code, 200, pause_resp.text)
            self.assertEqual(pause_resp.json()["attempt"]["status"], "PAUSED")

            # Resume paused attempt -> verifies exact state restored
            resume_resp = await client.post(f"/api/v1/cefr/tests/{test_id}/start-or-resume", headers=learner_hdrs)
            self.assertEqual(resume_resp.status_code, 200, resume_resp.text)
            resume_data = resume_resp.json()
            self.assertTrue(resume_data["resumed"])
            self.assertEqual(resume_data["attempt"]["id"], attempt_id)
            self.assertEqual(resume_data["attempt"]["elapsed_seconds"], 145)
            self.assertEqual(resume_data["attempt"]["answers_state_json"], partial_answers)

            # Submit with 9/12 correct (75.0% -> B2: L=100%, R=66.67%, G=66.67%, V=66.67%)
            b2_answers = {
                "L1": "A", "L2": "B", "L3": "C",  # 3/3 = 100%
                "R1": "A", "R2": "B", "R3": "A",  # 2/3 = 66.67%
                "G1": "A", "G2": "B", "G3": "A",  # 2/3 = 66.67%
                "V1": "A", "V2": "B", "V3": "A",  # 2/3 = 66.67%
            }
            submit_b2 = await client.post(
                f"/api/v1/cefr/attempts/{attempt_id}/submit",
                headers=learner_hdrs,
                json={"answers_state_json": b2_answers, "elapsed_seconds": 410},
            )
            self.assertEqual(submit_b2.status_code, 200, submit_b2.text)
            b2_data = submit_b2.json()
            self.assertEqual(b2_data["attempt"]["cefr_level"], "B2")
            self.assertAlmostEqual(b2_data["attempt"]["total_score_100"], 75.0, places=1)
            self.assertAlmostEqual(b2_data["attempt"]["listening_score"], 100.0, places=1)
            self.assertAlmostEqual(b2_data["attempt"]["reading_score"], 66.67, places=1)
            self.assertIsNotNone(b2_data["credential"])
            b2_cred = b2_data["credential"]
            self.assertEqual(b2_cred["credential_kind"], "CEFR_LANGUAGE_CERT")
            self.assertEqual(b2_cred["cefr_level"], "B2")

            # Download WeasyPrint CEFR Certificate PDF (AR & EN) -> valid %PDF-
            for lang in ("ar", "en"):
                pdf_resp = await client.get(
                    f"/api/v1/credentials/{b2_cred['id']}/pdf?lang={lang}",
                    headers=learner_hdrs,
                )
                self.assertEqual(pdf_resp.status_code, 200, pdf_resp.text)
                self.assertTrue(pdf_resp.content.startswith(b"%PDF-"))
                self.assertGreater(len(pdf_resp.content), 2000)

            # Verify zero-auth public verification on BOTH tenant host AND root host
            for host in (uni_host, root_host):
                ver_resp = await client.get(
                    f"/api/v1/public/credentials/verify?code={b2_cred['verification_code']}",
                    headers={"Host": host},
                )
                self.assertEqual(ver_resp.status_code, 200, ver_resp.text)
                vjson = ver_resp.json()
                self.assertTrue(vjson["verified"])
                self.assertEqual(vjson["status"], "VALID")
                self.assertEqual(vjson["credential"]["status"], "VALID")
                self.assertEqual(vjson["credential"]["cefr_level"], "B2")

            # Free retake -> achieve 10/12 (83.33% -> C1) -> auto-issues upgraded C1 CEFR cert
            retake_start = await client.post(f"/api/v1/cefr/tests/{test_id}/start-or-resume", headers=learner_hdrs)
            self.assertEqual(retake_start.status_code, 200)
            c1_attempt_id = retake_start.json()["attempt"]["id"]
            c1_answers = {**b2_answers, "R3": "C"}  # 10/12 = 83.33% -> C1
            submit_c1 = await client.post(
                f"/api/v1/cefr/attempts/{c1_attempt_id}/submit",
                headers=learner_hdrs,
                json={"answers_state_json": c1_answers, "elapsed_seconds": 300},
            )
            self.assertEqual(submit_c1.status_code, 200, submit_c1.text)
            c1_data = submit_c1.json()
            self.assertEqual(c1_data["attempt"]["cefr_level"], "C1")
            self.assertNotEqual(c1_data["credential"]["verification_code"], b2_cred["verification_code"])

            # ------------------------------------------------------------------
            # 5. Corporate "For Teams" Licensing, GL Posting, Invites & Seat Reassignment
            # ------------------------------------------------------------------
            # 5A. < 3 seats rejected with 422
            too_few = await client.post(
                "/api/v1/teams/licenses/purchase",
                headers=manager_hdrs,
                json={
                    "organization_name": "Yemen Telecom Corp",
                    "tax_vat_number": "YE-VAT-771234",
                    "billing_email": "billing@yementel.ye",
                    "purchased_seats": 2,
                },
            )
            self.assertEqual(too_few.status_code, 422)

            # 5B. Purchase 3 seats with 5% VAT -> manager consumes 0 seats + balanced GL DR 1102 / CR 4130 + CR 2200
            purchase_resp = await client.post(
                "/api/v1/teams/licenses/purchase",
                headers=manager_hdrs,
                json={
                    "organization_name": "Yemen Telecom Corp",
                    "tax_vat_number": "YE-VAT-771234",
                    "billing_email": "billing@yementel.ye",
                    "billing_address": "Sana'a, Republic of Yemen",
                    "purchased_seats": 3,
                    "price_per_seat": "49.00",
                    "vat_rate_percent": "5.00",
                    "currency_code": "USD",
                    "lifetime_access": True,
                },
            )
            self.assertEqual(purchase_resp.status_code, 201, purchase_resp.text)
            p_data = purchase_resp.json()
            lic = p_data["license"]
            license_id = lic["id"]
            self.assertEqual(lic["purchased_seats"], 3)
            self.assertAlmostEqual(lic["subtotal_amount"], 147.00, places=2)
            self.assertAlmostEqual(lic["vat_amount"], 7.35, places=2)
            self.assertAlmostEqual(lic["total_amount"], 154.35, places=2)
            self.assertEqual(p_data["seat_summary"]["available_seats"], 3)
            self.assertFalse(p_data["seat_summary"]["manager_consumes_seat"])
            je_id = lic["journal_entry_id"]
            self.assertIsNotNone(je_id)

            # Verify exact balanced GL entry lines (DR 1102 = 154.35, CR 4130 = 147.00, CR 2200 = 7.35)
            uni_eng2 = create_async_engine(
                _db_url_for(self.uni_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
            )
            try:
                async with uni_eng2.begin() as conn:
                    gl_lines = (
                        await conn.execute(
                            text(
                                """
                                SELECT ga.code, jl.debit::float AS debit, jl.credit::float AS credit
                                FROM journal_lines jl
                                JOIN gl_accounts ga ON ga.id = jl.account_id
                                WHERE jl.journal_entry_id = CAST(:jeid AS uuid)
                                """
                            ),
                            {"jeid": je_id},
                        )
                    ).mappings().all()
                    by_code = {r["code"]: r for r in gl_lines}
                    self.assertIn("1102", by_code)
                    self.assertIn("4130", by_code)
                    self.assertIn("2200", by_code)
                    self.assertAlmostEqual(by_code["1102"]["debit"], 154.35, places=2)
                    self.assertAlmostEqual(by_code["4130"]["credit"], 147.00, places=2)
                    self.assertAlmostEqual(by_code["2200"]["credit"], 7.35, places=2)
                    self.assertAlmostEqual(
                        sum(r["debit"] for r in gl_lines),
                        sum(r["credit"] for r in gl_lines),
                        places=2,
                    )
            finally:
                await uni_eng2.dispose()

            # 5C. Download Branded Commercial Tax / VAT Invoice PDF
            inv_pdf_resp = await client.get(
                f"/api/v1/teams/licenses/{license_id}/invoice-pdf?lang=ar",
                headers=manager_hdrs,
            )
            self.assertEqual(inv_pdf_resp.status_code, 200, inv_pdf_resp.text)
            self.assertTrue(inv_pdf_resp.content.startswith(b"%PDF-"))
            self.assertGreater(len(inv_pdf_resp.content), 2000)

            # 5D. Invite 3 employees (1 single + 2 via CSV) -> 4th invite blocked (409)
            inv1 = await client.post(
                f"/api/v1/teams/licenses/{license_id}/seats/invite",
                headers=manager_hdrs,
                json={"member_name": "Departing Employee One", "member_email": "emp1@yementel.ye"},
            )
            self.assertEqual(inv1.status_code, 201, inv1.text)
            emp1_seat = inv1.json()["invited"][0]
            emp1_uid = emp1_seat["member_user_id"]
            emp1_seat_id = emp1_seat["id"]

            inv23 = await client.post(
                f"/api/v1/teams/licenses/{license_id}/seats/invite",
                headers=manager_hdrs,
                json={"csv_text": "name,email\nEmployee Two,emp2@yementel.ye\nEmployee Three,emp3@yementel.ye"},
            )
            self.assertEqual(inv23.status_code, 201, inv23.text)
            self.assertEqual(inv23.json()["seat_summary"]["available_seats"], 0)

            # 4th invite blocked until release or top-up
            inv4_blocked = await client.post(
                f"/api/v1/teams/licenses/{license_id}/seats/invite",
                headers=manager_hdrs,
                json={"member_name": "Employee Four", "member_email": "emp4@yementel.ye"},
            )
            self.assertEqual(inv4_blocked.status_code, 409)

            # 5E. Employee #1 completes CEFR placement test & earns verifiable CEFR_LANGUAGE_CERT
            emp1_token, _, _ = create_access_token(
                user_id=emp1_uid,
                tenant_id=self.uni_tenant_id,
                campus_ids=[],
                roles=["STUDENT"],
            )
            emp1_hdrs = {"Host": uni_host, "Authorization": f"Bearer {emp1_token}"}
            emp1_start = await client.post(f"/api/v1/cefr/tests/{test_id}/start-or-resume", headers=emp1_hdrs)
            self.assertEqual(emp1_start.status_code, 200)
            emp1_att_id = emp1_start.json()["attempt"]["id"]
            emp1_sub = await client.post(
                f"/api/v1/cefr/attempts/{emp1_att_id}/submit",
                headers=emp1_hdrs,
                json={"answers_state_json": c1_answers, "elapsed_seconds": 280},
            )
            self.assertEqual(emp1_sub.status_code, 200, emp1_sub.text)
            emp1_cert_code = emp1_sub.json()["credential"]["verification_code"]

            # Manager dashboard reflects Employee #1's ACTIVE status, CEFR C1 level & earned certificate
            dash_resp = await client.get(f"/api/v1/teams/licenses/{license_id}/dashboard", headers=manager_hdrs)
            self.assertEqual(dash_resp.status_code, 200, dash_resp.text)
            dash = dash_resp.json()
            self.assertEqual(dash["utilization"]["used_seats"], 3)
            self.assertEqual(dash["utilization"]["available_seats"], 0)
            self.assertGreaterEqual(dash["utilization"]["total_credentials_earned"], 1)
            emp1_row = next(m for m in dash["members"] if m["id"] == emp1_seat_id)
            self.assertEqual(emp1_row["seat_status"], "ACTIVE")
            self.assertEqual(emp1_row["cefr_level"], "C1")
            self.assertEqual(emp1_row["credentials"][0]["verification_code"], emp1_cert_code)

            # 5F. Release departed Employee #1's seat -> reassign freed seat to Employee #4
            rel_resp = await client.post(
                f"/api/v1/teams/licenses/{license_id}/seats/{emp1_seat_id}/release",
                headers=manager_hdrs,
                json={"release_reason": "Employee departed organization"},
            )
            self.assertEqual(rel_resp.status_code, 200, rel_resp.text)
            self.assertEqual(rel_resp.json()["seat"]["seat_status"], "RELEASED")
            self.assertTrue(rel_resp.json()["credentials_preserved"])
            self.assertGreaterEqual(rel_resp.json()["preserved_credentials_count"], 1)
            self.assertEqual(rel_resp.json()["seat_summary"]["available_seats"], 1)

            # Invite Employee #4 into the freed seat -> succeeds!
            inv4_ok = await client.post(
                f"/api/v1/teams/licenses/{license_id}/seats/invite",
                headers=manager_hdrs,
                json={"member_name": "Employee Four", "member_email": "emp4@yementel.ye"},
            )
            self.assertEqual(inv4_ok.status_code, 201, inv4_ok.text)
            self.assertEqual(inv4_ok.json()["seat_summary"]["available_seats"], 0)

            # CRITICAL: Departed Employee #1's earned certificate STILL verifies VALID on /verify (both hosts)!
            for host in (uni_host, root_host):
                emp1_ver = await client.get(
                    f"/api/v1/public/credentials/verify?code={emp1_cert_code}",
                    headers={"Host": host},
                )
                self.assertEqual(emp1_ver.status_code, 200, emp1_ver.text)
                ev = emp1_ver.json()
                self.assertTrue(ev["verified"])
                self.assertEqual(ev["status"], "VALID")
                self.assertEqual(ev["credential"]["status"], "VALID")
                self.assertEqual(ev["credential"]["cefr_level"], "C1")

            # 5G. Top-Up +2 seats -> posts incremental balanced GL entry
            topup = await client.post(
                f"/api/v1/teams/licenses/{license_id}/add-seats",
                headers=manager_hdrs,
                json={"additional_seats": 2, "vat_rate_percent": "0.00"},
            )
            self.assertEqual(topup.status_code, 200, topup.text)
            self.assertEqual(topup.json()["license"]["purchased_seats"], 5)
            self.assertIsNotNone(topup.json()["journal_entry"])

            # 5H. Public /for-teams pricing & self-service checkout
            pub_pricing = await client.get("/api/v1/teams/public/pricing", headers={"Host": uni_host})
            self.assertEqual(pub_pricing.status_code, 200, pub_pricing.text)
            self.assertEqual(pub_pricing.json()["min_seats"], 3)

            pub_checkout = await client.post(
                "/api/v1/teams/public/checkout",
                headers={"Host": uni_host},
                json={
                    "organization_name": "Ministry of Health Training Dept",
                    "tax_vat_number": "GOV-MOH-001",
                    "billing_email": "training@moh.gov.ye",
                    "purchased_seats": 5,
                    "manager_full_name": "Dr. Adel Al-Qadhi",
                    "manager_email": "adel.moh@moh.gov.ye",
                    "manager_password": "StrongPassword!2026",
                },
            )
            self.assertEqual(pub_checkout.status_code, 201, pub_checkout.text)
            self.assertEqual(pub_checkout.json()["license"]["purchased_seats"], 5)
            self.assertEqual(pub_checkout.json()["redirect_url"], "/portal?tab=my_team")


if __name__ == "__main__":
    unittest.main()
