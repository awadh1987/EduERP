"""Real PostgreSQL Integration Tests: Higher-Ed & Academy Upgrade Phase U2 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + Tenant DB):
  1. Migration `0031_self_paced_chapters_audio_and_mastery` applies cleanly from `0030`,
     extends `lms_courses`, wires `record_row_audit_event()` triggers on all 3 new tables,
     and backfills RBAC permissions.
  2. Course `delivery_mode` + Self-Paced Chapter & Topic CRUD + `process_steps_json` &
     `real_world_case_json` persistence + reordering + AI chapter generator fallback.
  3. Strict magic-byte audio upload validation (rejects spoofed binaries & double extensions,
     accepts real RIFF/WAVE and ID3 MP3 headers confined under `/media/{slug}/lms_audio/`)
     + authenticated `HTTP 206 Partial Content` byte-range streaming (`Accept-Ranges: bytes`).
  4. Cloud auto-save progress (`PUT /player-state`) and exact cross-device resume
     (`GET /player-state` restoring chapter, topic, completed topics, scroll %, audio timestamp,
     server-computed `progress_percent`, and live virtual classroom banner).
  5. Mastery Final Quiz lifecycle: learner fetch (no answer key leak) -> fail -> unlimited free
     retake -> pass (`quiz_passed = True`, `best_quiz_score` persisted, `completed_at` set),
     plus limited-retake enforcement (HTTP 403 when `self_paced_retakes_unlimited = False`).
  6. Idempotent starter course seeder (`seed_starter_self_paced_course`) runs twice cleanly.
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
from datetime import datetime, timedelta, timezone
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
import app.modules.lms.self_paced_router as sp_router_mod
from app.core.sector_rules import get_sector_institution_policy
from app.core.security import create_access_token, hash_password
from app.core.tenancy import (
    dispose_all_engines,
    encrypt_secret,
    invalidate_tenant_cache,
)
from app.main import app
from app.modules.lms.self_paced_seed import (
    _build_valid_wav_bytes,
    seed_starter_self_paced_course,
)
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
        raise RuntimeError(f"Control Alembic failed:\n{proc.stdout}\n{proc.stderr}")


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
        raise RuntimeError(f"Tenant Alembic failed:\n{proc.stdout}\n{proc.stderr}")


class TestSelfPacedChaptersPhaseU2(unittest.TestCase):
    def setUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_u2_ctrl_{self.suffix}"
        self.uni_db = f"test_u2_uni_{self.suffix}"
        self.uni_slug = f"msu-u2-{self.suffix}"
        self.tmp_media = Path(tempfile.mkdtemp(prefix=f"erp_u2_media_{self.suffix}_"))

        _create_temp_db(self.ctrl_db)
        _create_temp_db(self.uni_db)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.uni_db)

        self.orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self.orig_billing_sm = billing_gate_mod.ControlSessionLocal
        self.orig_media_root = sp_router_mod.MEDIA_ROOT

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)
        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        sp_router_mod.MEDIA_ROOT = self.tmp_media

    def tearDown(self) -> None:
        tenancy_mod.ControlSessionLocal = self.orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.orig_billing_sm
        sp_router_mod.MEDIA_ROOT = self.orig_media_root
        try:
            asyncio.run(self._async_dispose())
        except Exception:
            pass
        shutil.rmtree(self.tmp_media, ignore_errors=True)
        for db_name in (self.uni_db, self.ctrl_db):
            try:
                _drop_temp_db(db_name)
            except Exception:
                pass

    async def _async_dispose(self) -> None:
        await invalidate_tenant_cache(self.uni_slug)
        await dispose_all_engines()
        await self.test_ctrl_engine.dispose()

    async def _register_tenant(self) -> str:
        tid = str(uuid4())
        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        policy = get_sector_institution_policy("COLLEGE_UNIVERSITY", "PRIVATE")
        async with self.test_ctrl_sm() as cdb:
            await cdb.execute(
                text(
                    """
                    INSERT INTO tenants (
                        id, slug, name_en, name_ar, institution_type, institution_sector,
                        deployment_mode, db_provisioning_mode, db_host, db_port,
                        db_name, db_user, db_password_encrypted, db_ssl_mode,
                        status, enabled_modules, workspace_policy_json,
                        default_locale, currency_code, schema_version, branding_config
                    )
                    VALUES (
                        CAST(:tid AS uuid), :slug, 'Modern Specialized University', 'الجامعة التخصصية الحديثة',
                        'COLLEGE_UNIVERSITY', 'PRIVATE',
                        'CLOUD', 'MANAGED_CLUSTER', :host, :port,
                        :db_name, :db_user, :db_pwd, 'prefer',
                        'ACTIVE', CAST(:mods AS jsonb), '{}'::jsonb,
                        'ar', 'USD', '0031_self_paced_chapters_audio_and_mastery',
                        '{"brand_name_en": "MSU", "brand_name_ar": "الجامعة التخصصية"}'::jsonb
                    )
                    """
                ),
                {
                    "tid": tid,
                    "slug": self.uni_slug,
                    "host": u.host or "127.0.0.1",
                    "port": u.port or 5432,
                    "db_name": self.uni_db,
                    "db_user": u.username,
                    "db_pwd": encrypt_secret(u.password or ""),
                    "mods": json.dumps(policy.default_enabled_modules),
                },
            )
            await cdb.commit()

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.uni_db),
            institution_sector="PRIVATE",
            institution_type="COLLEGE_UNIVERSITY",
            name_en="Modern Specialized University",
            name_ar="الجامعة التخصصية الحديثة",
            tenant_slug=self.uni_slug,
        )
        return tid

    async def _create_user_with_role(
        self,
        tenant_id: str,
        username: str,
        role_code: str,
    ) -> tuple[str, str]:
        eng = create_async_engine(
            _db_url_for(self.uni_db),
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
                            INSERT INTO users (
                                username, email, password_hash, full_name_en, full_name_ar,
                                preferred_locale, is_active
                            )
                            VALUES (
                                :uname, :email, :pwd, :fn_en, :fn_ar, 'ar', TRUE
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "uname": username,
                            "email": f"{username}@msu.test",
                            "pwd": hash_password("SecurePass@2026!"),
                            "fn_en": f"Test {role_code}",
                            "fn_ar": f"مستخدم {role_code}",
                        },
                    )
                ).scalar_one()
                role_id = (
                    await conn.execute(
                        text("SELECT id::text FROM roles WHERE code = :rc LIMIT 1"),
                        {"rc": role_code},
                    )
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
            roles=[role_code],
            locale="ar",
        )
        return uid, token

    def test_end_to_end_self_paced_chapters_audio_resume_and_mastery_quiz(self) -> None:
        async def _run_with_cleanup() -> None:
            try:
                await _run()
            finally:
                await invalidate_tenant_cache(self.uni_slug)
                await dispose_all_engines()
                await self.test_ctrl_engine.dispose()

        async def _run() -> None:
            tenant_id = await self._register_tenant()
            _instructor_id, instructor_token = await self._create_user_with_role(
                tenant_id, "prof_u2", "TEACHER"
            )
            _learner_id, learner_token = await self._create_user_with_role(
                tenant_id, "student_u2", "STUDENT"
            )

            # 0. Verify migration 0031 head, audit triggers, and seed academic anchors
            eng = create_async_engine(
                _db_url_for(self.uni_db),
                pool_size=1,
                max_overflow=0,
                connect_args={"statement_cache_size": 0},
            )
            try:
                async with eng.begin() as conn:
                    ver = (await conn.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
                    self.assertIn(
                        ver,
                        {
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

                    for tbl in ("self_paced_chapters", "self_paced_topics", "learner_chapter_progress"):
                        t_cnt = int(
                            (
                                await conn.execute(
                                    text("SELECT COUNT(*) FROM pg_trigger WHERE tgname = :tg"),
                                    {"tg": f"trg_audit_{tbl}"},
                                )
                            ).scalar_one()
                        )
                        self.assertEqual(t_cnt, 1, f"Missing audit trigger on {tbl}")

                    prog_id = (
                        await conn.execute(text("SELECT id::text FROM programs_or_grades ORDER BY sequence_order ASC, id ASC LIMIT 1"))
                    ).scalar_one()
                    sub_id = (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO subjects_courses (program_grade_id, code, name_en, name_ar, credit_hours)
                                VALUES (CAST(:pid AS uuid), 'LEAD-201', 'Executive Leadership', 'القيادة التنفيذية', 3.00)
                                RETURNING id::text
                                """
                            ),
                            {"pid": prog_id},
                        )
                    ).scalar_one()
                    ay_id = (
                        await conn.execute(text("SELECT id::text FROM academic_years ORDER BY start_date DESC LIMIT 1"))
                    ).scalar_one()
            finally:
                await eng.dispose()

            host_headers_prof = {
                "Host": f"{self.uni_slug}.edu-ye.online",
                "Authorization": f"Bearer {instructor_token}",
            }
            host_headers_student = {
                "Host": f"{self.uni_slug}.edu-ye.online",
                "Authorization": f"Bearer {learner_token}",
            }

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url=f"http://{self.uni_slug}.edu-ye.online") as client:
                # 1. Create Course with delivery_mode = BLENDED_HYBRID & Mastery settings
                r_course = await client.post(
                    "/api/v1/lms/courses",
                    headers=host_headers_prof,
                    json={
                        "program_grade_id": prog_id,
                        "subject_id": sub_id,
                        "academic_year_id": ay_id,
                        "code": "LEAD-201-U2",
                        "title_ar": "القيادة التنفيذية وصنع القرار",
                        "title_en": "Executive Leadership & Decision Making",
                        "is_published": True,
                        "delivery_mode": "BLENDED_HYBRID",
                        "estimated_hours": 14.5,
                        "self_paced_retakes_unlimited": True,
                        "mastery_pass_percent": 75.0,
                        "lifetime_access": True,
                        "price_amount": 120.0,
                        "currency_code": "USD",
                    },
                )
                self.assertEqual(r_course.status_code, 201, r_course.text)
                course = r_course.json()
                course_id = course["id"]
                self.assertEqual(course["delivery_mode"], "BLENDED_HYBRID")
                self.assertAlmostEqual(course["estimated_hours"], 14.5)
                self.assertAlmostEqual(course["mastery_pass_percent"], 75.0)
                self.assertTrue(course["self_paced_retakes_unlimited"])

                # Schedule a Live Virtual Classroom session for this hybrid course
                now_utc = datetime.now(timezone.utc)
                r_live = await client.post(
                    "/api/v1/lms/live-sessions",
                    headers=host_headers_prof,
                    json={
                        "course_id": course_id,
                        "title_ar": "ورشة القيادة الحية",
                        "title_en": "Live Executive Workshop",
                        "provider": "JITSI_SELF_HOSTED",
                        "meeting_url": "https://meet.jit.si/msu-lead-201-live",
                        "scheduled_start": (now_utc + timedelta(hours=2)).isoformat(),
                        "scheduled_end": (now_utc + timedelta(hours=3)).isoformat(),
                    },
                )
                self.assertEqual(r_live.status_code, 201, r_live.text)

                # 2. Create Chapters with process_steps_json & Topics with real_world_case_json
                r_ch1 = await client.post(
                    f"/api/v1/lms/courses/{course_id}/chapters",
                    headers=host_headers_prof,
                    json={
                        "title_ar": "الفصل الأول: إطار القرار",
                        "title_en": "Chapter 1: Decision Framework",
                        "estimated_minutes": 18,
                        "process_steps_json": ["Plan", "Ask", "Rate", "Decide"],
                        "is_published": True,
                    },
                )
                self.assertEqual(r_ch1.status_code, 201, r_ch1.text)
                ch1 = r_ch1.json()
                ch1_id = ch1["id"]
                self.assertEqual(ch1["process_steps_json"], ["Plan", "Ask", "Rate", "Decide"])

                r_ch2 = await client.post(
                    f"/api/v1/lms/courses/{course_id}/chapters",
                    headers=host_headers_prof,
                    json={
                        "title_ar": "الفصل الثاني: التنفيذ القيادي",
                        "title_en": "Chapter 2: Executive Execution",
                        "estimated_minutes": 20,
                        "process_steps_json": ["Align", "Execute", "Review"],
                        "is_published": True,
                    },
                )
                self.assertEqual(r_ch2.status_code, 201, r_ch2.text)
                ch2_id = r_ch2.json()["id"]

                r_tp1 = await client.post(
                    f"/api/v1/lms/chapters/{ch1_id}/topics",
                    headers=host_headers_prof,
                    json={
                        "title_ar": "تحديد المشكلة الاستراتيجية",
                        "title_en": "Framing the Strategic Problem",
                        "body_markdown_ar": "### المبدأ الأول\nالتشخيص يسبق الحل دائماً.",
                        "body_markdown_en": "### First Principle\nDiagnosis always precedes prescription.",
                        "real_world_case_json": {
                            "title_ar": "حالة عملية",
                            "title_en": "Real Case",
                            "scenario_ar": "تحليل أسباب تراجع الإيرادات.",
                            "scenario_en": "Diagnosing revenue dip.",
                            "takeaway_ar": "اسأل لماذا خمس مرات.",
                            "takeaway_en": "Apply the Five Whys.",
                        },
                    },
                )
                self.assertEqual(r_tp1.status_code, 201, r_tp1.text)
                tp1_id = r_tp1.json()["id"]

                r_tp2 = await client.post(
                    f"/api/v1/lms/chapters/{ch2_id}/topics",
                    headers=host_headers_prof,
                    json={
                        "title_ar": "مؤشرات الأداء القيادية",
                        "title_en": "Leadership KPIs",
                        "body_markdown_ar": "المؤشرات الرائدة تتيح التدخل المبكر.",
                        "body_markdown_en": "Leading indicators unlock early intervention.",
                    },
                )
                self.assertEqual(r_tp2.status_code, 201, r_tp2.text)
                tp2_id = r_tp2.json()["id"]

                # Test AI Chapter Draft Helper (non-persisted preview -> deterministic bilingual outline)
                r_ai = await client.post(
                    f"/api/v1/lms/courses/{course_id}/ai-generate-chapters",
                    headers=host_headers_prof,
                    json={"chapter_count": 2, "topics_per_chapter": 2, "persist": False},
                )
                self.assertEqual(r_ai.status_code, 200, r_ai.text)
                self.assertEqual(len(r_ai.json()["chapters"]), 2)

                # 3. Magic-Byte Audio Upload Validation + Authenticated HTTP 206 Partial Content Streaming
                # 3a. Spoofed binary disguised as .mp3 MUST be rejected (HTTP 400)
                r_spoof = await client.post(
                    f"/api/v1/lms/topics/{tp1_id}/audio?lang=ar",
                    headers=host_headers_prof,
                    files={"file": ("spoof.mp3", b"<html><script>alert(1)</script></html>", "audio/mpeg")},
                )
                self.assertEqual(r_spoof.status_code, 400, r_spoof.text)

                # 3b. Double active extension MUST be rejected (HTTP 400)
                r_dbl = await client.post(
                    f"/api/v1/lms/topics/{tp1_id}/audio?lang=ar",
                    headers=host_headers_prof,
                    files={"file": ("evil.php.wav", _build_valid_wav_bytes(0.5), "audio/wav")},
                )
                self.assertEqual(r_dbl.status_code, 400, r_dbl.text)

                # 3c. Valid WAV header accepted & confined under /media/{slug}/lms_audio/
                wav_bytes = _build_valid_wav_bytes(0.5, 440.0)
                r_wav = await client.post(
                    f"/api/v1/lms/topics/{tp1_id}/audio?lang=ar",
                    headers=host_headers_prof,
                    files={"file": ("topic1_ar.wav", wav_bytes, "audio/wav")},
                )
                self.assertEqual(r_wav.status_code, 200, r_wav.text)
                wav_meta = r_wav.json()
                self.assertTrue(wav_meta["audio_file_path"].startswith(f"/media/{self.uni_slug}/lms_audio/"))

                # 3d. Valid MP3 ID3 header accepted at chapter level (EN)
                mp3_bytes = b"ID3\x03\x00\x00\x00\x00\x00\x0a" + (b"\x00" * 512)
                r_mp3 = await client.post(
                    f"/api/v1/lms/chapters/{ch1_id}/audio?lang=en",
                    headers=host_headers_prof,
                    files={"file": ("chapter1_en.mp3", mp3_bytes, "audio/mpeg")},
                )
                self.assertEqual(r_mp3.status_code, 200, r_mp3.text)

                # 3e. Authenticated HTTP 206 Partial Content byte-range streaming as learner
                r_206 = await client.get(
                    f"/api/v1/lms/topics/{tp1_id}/audio/stream?lang=ar",
                    headers={**host_headers_student, "Range": "bytes=0-63"},
                )
                self.assertEqual(r_206.status_code, 206, r_206.text)
                self.assertEqual(r_206.headers.get("accept-ranges"), "bytes")
                self.assertEqual(r_206.headers.get("content-range"), f"bytes 0-63/{len(wav_bytes)}")
                self.assertEqual(r_206.content, wav_bytes[:64])

                # Unauthenticated streaming must be denied
                r_unauth = await client.get(
                    f"/api/v1/lms/topics/{tp1_id}/audio/stream?lang=ar",
                    headers={"Host": f"{self.uni_slug}.edu-ye.online"},
                )
                self.assertEqual(r_unauth.status_code, 401)

                # 4. Cloud Auto-Save Progress & Exact Cross-Device Resume
                r_put = await client.put(
                    f"/api/v1/lms/courses/{course_id}/player-state",
                    headers=host_headers_student,
                    json={
                        "last_chapter_id": ch1_id,
                        "last_topic_id": tp1_id,
                        "completed_topic_ids": [tp1_id],
                        "audio_position_seconds": 42,
                        "scroll_percent": 68.5,
                    },
                )
                self.assertEqual(r_put.status_code, 200, r_put.text)
                saved = r_put.json()
                self.assertAlmostEqual(saved["progress_percent"], 50.0)  # 1 of 2 published topics
                self.assertEqual(saved["audio_position_seconds"], 42)

                # Fresh GET /player-state simulates resuming on another device
                r_get = await client.get(
                    f"/api/v1/lms/courses/{course_id}/player-state",
                    headers=host_headers_student,
                )
                self.assertEqual(r_get.status_code, 200, r_get.text)
                ps = r_get.json()
                self.assertEqual(ps["progress"]["last_chapter_id"], ch1_id)
                self.assertEqual(ps["progress"]["last_topic_id"], tp1_id)
                self.assertEqual(ps["progress"]["completed_topic_ids"], [tp1_id])
                self.assertEqual(ps["progress"]["audio_position_seconds"], 42)
                self.assertAlmostEqual(ps["progress"]["scroll_percent"], 68.5)
                self.assertAlmostEqual(ps["progress"]["progress_percent"], 50.0)
                self.assertIsNotNone(ps["live_session"])
                self.assertEqual(ps["live_session"]["title_en"], "Live Executive Workshop")

                # 5. Mastery Final Quiz: Configure -> Fetch (no answer leak) -> Fail -> Unlimited Free Retake -> Pass
                r_cfg = await client.post(
                    f"/api/v1/lms/courses/{course_id}/mastery-quiz/configure",
                    headers=host_headers_prof,
                    json={
                        "title_ar": "اختبار القيادة النهائي",
                        "title_en": "Leadership Mastery Quiz",
                        "mastery_pass_percent": 75.0,
                        "self_paced_retakes_unlimited": True,
                        "questions": [
                            {
                                "prompt_ar": "ما الخطوة الأولى في حل المشكلة؟",
                                "prompt_en": "What is the first step in problem solving?",
                                "options": [
                                    {"key": "A", "label_ar": "التشخيص", "label_en": "Diagnosis"},
                                    {"key": "B", "label_ar": "التخمين", "label_en": "Guessing"},
                                ],
                                "correct_key": "A",
                                "marks": 50.0,
                            },
                            {
                                "prompt_ar": "ما فائدة المؤشرات الرائدة؟",
                                "prompt_en": "What is the value of leading indicators?",
                                "options": [
                                    {"key": "A", "label_ar": "التدخل المبكر", "label_en": "Early intervention"},
                                    {"key": "B", "label_ar": "لا شيء", "label_en": "None"},
                                ],
                                "correct_key": "A",
                                "marks": 50.0,
                            },
                        ],
                    },
                )
                self.assertEqual(r_cfg.status_code, 200, r_cfg.text)
                self.assertEqual(r_cfg.json()["question_count"], 2)

                r_q = await client.get(
                    f"/api/v1/lms/courses/{course_id}/mastery-quiz?include_answers=true",
                    headers=host_headers_student,
                )
                self.assertEqual(r_q.status_code, 200, r_q.text)
                q_body = r_q.json()
                self.assertEqual(len(q_body["questions"]), 2)
                # Learner MUST NEVER receive correct_key even if include_answers=true
                for q_item in q_body["questions"]:
                    self.assertNotIn("correct_key", q_item)

                q1_id, q2_id = q_body["questions"][0]["id"], q_body["questions"][1]["id"]

                # Attempt 1: Fail (50% < 75%)
                r_fail = await client.post(
                    f"/api/v1/lms/courses/{course_id}/mastery-quiz/submit",
                    headers=host_headers_student,
                    json={"answers": {q1_id: "A", q2_id: "B"}},
                )
                self.assertEqual(r_fail.status_code, 200, r_fail.text)
                fail_res = r_fail.json()
                self.assertFalse(fail_res["passed"])
                self.assertFalse(fail_res["quiz_passed"])
                self.assertAlmostEqual(fail_res["score_percent"], 50.0)
                self.assertEqual(fail_res["quiz_attempts_count"], 1)
                self.assertTrue(fail_res["can_retake"])

                # Attempt 2: Unlimited free retake -> Pass (100% >= 75%)
                r_pass = await client.post(
                    f"/api/v1/lms/courses/{course_id}/mastery-quiz/submit",
                    headers=host_headers_student,
                    json={"answers": {q1_id: "A", q2_id: "A"}},
                )
                self.assertEqual(r_pass.status_code, 200, r_pass.text)
                pass_res = r_pass.json()
                self.assertTrue(pass_res["passed"])
                self.assertTrue(pass_res["quiz_passed"])
                self.assertAlmostEqual(pass_res["score_percent"], 100.0)
                self.assertAlmostEqual(pass_res["best_quiz_score"], 100.0)
                self.assertEqual(pass_res["quiz_attempts_count"], 2)
                self.assertIsNotNone(pass_res["completed_at"])

                # Test attempt cap enforcement when unlimited retakes disabled (max_attempts = 2 already reached)
                r_cap_cfg = await client.post(
                    f"/api/v1/lms/courses/{course_id}/mastery-quiz/configure",
                    headers=host_headers_prof,
                    json={
                        "mastery_pass_percent": 75.0,
                        "self_paced_retakes_unlimited": False,
                        "max_attempts": 2,
                    },
                )
                self.assertEqual(r_cap_cfg.status_code, 200, r_cap_cfg.text)
                r_blocked = await client.post(
                    f"/api/v1/lms/courses/{course_id}/mastery-quiz/submit",
                    headers=host_headers_student,
                    json={"answers": {q1_id: "A", q2_id: "A"}},
                )
                self.assertEqual(r_blocked.status_code, 403, r_blocked.text)

            # 6. Verify Starter Seeder idempotency (run twice -> zero duplicates)
            s1 = await seed_starter_self_paced_course(
                _db_url_for(self.uni_db),
                tenant_slug=self.uni_slug,
                media_root=self.tmp_media,
            )
            self.assertEqual(s1["chapters_created"], 3)
            self.assertEqual(s1["topics_created"], 6)

            s2 = await seed_starter_self_paced_course(
                _db_url_for(self.uni_db),
                tenant_slug=self.uni_slug,
                media_root=self.tmp_media,
            )
            self.assertEqual(s2["course_id"], s1["course_id"])
            self.assertEqual(s2["chapters_created"], 0)
            self.assertEqual(s2["topics_created"], 0)

        asyncio.run(_run_with_cleanup())

    def test_jitsi_self_hosted_resolves_to_absolute_https_never_nextjs_wildcard(self) -> None:
        """Regression test: JITSI_SELF_HOSTED without a local Jitsi server must resolve to an absolute https:// room URL."""
        from app.modules.lms.video_provider import VideoProviderAdapter

        prev_jitsi_base = os.environ.pop("JITSI_BASE_URL", None)
        prev_jitsi_domain = os.environ.pop("JITSI_DOMAIN", None)
        try:
            # 1. Explicit https://meet.jit.si room URL must be preserved (never rewritten to meet.<BASE_DOMAIN>)
            payload = VideoProviderAdapter.build_join_payload(
                provider="JITSI_SELF_HOSTED",
                meeting_url="https://meet.jit.si/msu-exec-strat-101",
                tenant_slug="msu",
                session_id="369ad454-37a1-4b68-b1e7-52ef0307cfa4",
                title_en="Live Executive Coaching",
                title_ar="جلسة النقاش المباشرة",
                user_display_name="Prof. Safwan",
                is_moderator=True,
            )
            self.assertEqual(payload.mode, "EMBED")
            self.assertTrue(payload.launch_url.startswith("https://meet.jit.si/msu-exec-strat-101"))
            self.assertNotIn("edu-ye.online", payload.launch_url)
            self.assertIn("config.prejoinPageEnabled=", payload.launch_url)
            self.assertIsNotNone(payload.embed_config)
            self.assertEqual(payload.embed_config["external_open_url"], "https://meet.jit.si/msu-exec-strat-101")
            self.assertIn("clipboard-write", payload.embed_config["iframe_allow"])

            # 2. Even if legacy DB row holds a stale wildcard meet.edu-ye.online or relative path, fallback cleanly
            stale_payload = VideoProviderAdapter.build_join_payload(
                provider="JITSI_SELF_HOSTED",
                meeting_url="https://meet.edu-ye.online/msu-legacy-room",
                tenant_slug="msu",
                session_id="11111111-1111-1111-1111-111111111111",
                title_en="Legacy Room",
                title_ar="قاعة سابقة",
                user_display_name="Student",
                is_moderator=False,
            )
            self.assertTrue(stale_payload.launch_url.startswith("https://meet.jit.si/msu-legacy-room"))
            self.assertNotIn("edu-ye.online", stale_payload.launch_url)

            # 3. Relative path input never produces a relative iframe URL
            rel_payload = VideoProviderAdapter.build_join_payload(
                provider="JITSI_EMBED",
                meeting_url="/msu-relative-room",
                tenant_slug="msu",
                session_id="22222222-2222-2222-2222-222222222222",
                title_en="Relative Guard",
                title_ar="اختبار المسار",
                user_display_name="Student",
                is_moderator=False,
            )
            self.assertTrue(rel_payload.launch_url.startswith("https://meet.jit.si/msu-relative-room"))
        finally:
            if prev_jitsi_base is not None:
                os.environ["JITSI_BASE_URL"] = prev_jitsi_base
            if prev_jitsi_domain is not None:
                os.environ["JITSI_DOMAIN"] = prev_jitsi_domain


if __name__ == "__main__":
    unittest.main()
