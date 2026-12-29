"""Real PostgreSQL, Redis & Live Neural TTS Integration Tests — Phase P17.1 (ZERO Mocks).

Verifies end-to-end against isolated temporary PostgreSQL databases, real Redis,
and live server-side bilingual neural TTS synthesis:
  1. `POST /api/v1/ai/copilot/tts` synthesizes real non-empty playable audio
     (`audio/mpeg` or `audio/wav` with valid MP3 sync/ID3 or RIFF/WAVE magic bytes > 1,000 bytes)
     for both Arabic (`ar-YE`) and English (`en-US`).
  2. `prepare_text_for_tts` strips Markdown symbols, tables/pipes, URLs, and emojis,
     expands abbreviations/currencies (`USD`, `YER`, `SAR`, `%`, `P11`, `P15`), caps cleanly
     at sentence boundaries (~1,600 chars), and redacts phone numbers, national IDs, and emails
     prior to cloud synthesis (also verified over HTTP via `X-TTS-PII-Redacted`).
  3. Second identical TTS request hits the Redis binary audio cache (`X-TTS-Cache: HIT`).
  4. `EDGE_OLLAMA_ONLY` tenant policy (both PUBLIC sector default and private explicit policy
     update via `PUT /api/v1/ai/policy`) blocks external cloud TTS egress with HTTP 422
     and `detail.code == "EDGE_LOCAL_TTS_ONLY"`.
  5. `POST /api/v1/super-admin/ai/copilot/tts` succeeds for an authenticated Platform
     Super-Admin and rejects unauthenticated or regular tenant callers (`401/403`).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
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
os.environ.setdefault("TENANT_DB_POOL_SIZE", "1")
os.environ.setdefault("TENANT_DB_MAX_OVERFLOW", "0")

import app.core.billing_gate as billing_gate_mod
import app.core.tenancy as tenancy_mod
import app.modules.admin_cms.super_admin_and_cms_router as sa_router_mod
import app.modules.ai.router as ai_router_mod
import app.modules.governance.tenant_settings_router as gov_router_mod
from app.core.security import create_access_token, hash_password
from app.core.tenancy import (
    dispose_all_engines,
    encrypt_secret,
    invalidate_tenant_cache,
    redis_client,
)
from app.main import app
from app.modules.ai.tts_service import (
    EDGE_TTS_VOICES,
    TTS_MAX_CHARS,
    build_tts_cache_key,
    prepare_text_for_tts,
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


def _has_valid_audio_magic(data: bytes, content_type: str) -> bool:
    if len(data) <= 1000:
        return False
    ct = content_type.split(";", 1)[0].strip().lower()
    if ct == "audio/mpeg":
        return data[:3] == b"ID3" or (data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)
    if ct == "audio/wav":
        return data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    return False


class TestAiCopilotTtsP17_1(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p171_ctrl_{self.suffix}"
        self.msu_db = f"test_p171_msu_{self.suffix}"
        self.pub_db = f"test_p171_pub_{self.suffix}"

        self.msu_slug = f"msu-p171-{self.suffix}"
        self.pub_slug = f"pub-p171-{self.suffix}"
        self._created_redis_keys: list[str] = []

        for dbn in (self.ctrl_db, self.msu_db, self.pub_db):
            _create_temp_db(dbn)

        _run_alembic_control_head(self.ctrl_db)
        for dbn in (self.msu_db, self.pub_db):
            _run_alembic_tenant_head(dbn)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University TTS",
            name_ar="الجامعة التخصصية الحديثة",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.pub_db),
            name_en="Public Edge School TTS",
            name_ar="المدرسة الحكومية",
            institution_type="K12_SCHOOL",
            institution_sector="PUBLIC",
            tenant_slug=self.pub_slug,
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
        self._orig_ai_ctrl_sm = ai_router_mod.ControlSessionLocal
        self._orig_sa_ctrl_sm = sa_router_mod.ControlSessionLocal

        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        gov_router_mod.ControlSessionLocal = self.test_ctrl_sm
        ai_router_mod.ControlSessionLocal = self.test_ctrl_sm
        sa_router_mod.ControlSessionLocal = self.test_ctrl_sm

        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(u.password or "")

        async with self.test_ctrl_sm() as cdb:
            async def _ins_tenant(slug: str, ne: str, na: str, itype: str, sector: str, dbname: str) -> str:
                return (
                    await cdb.execute(
                        text(
                            """
                            INSERT INTO tenants (
                                slug, name_en, name_ar, institution_type, institution_sector,
                                db_host, db_port, db_name, db_user, db_password_encrypted,
                                db_ssl_mode, status, default_locale, currency_code, schema_version,
                                enabled_modules
                            ) VALUES (
                                :slug, :ne, :na, :it, :sec,
                                :host, :port, :dbn, :dbu, :pwd,
                                'disable', 'ACTIVE', 'ar', 'YER', '0044_fixed_assets_custody_store_and_qr_maintenance',
                                '{"ai": true, "ai_copilot": true, "sis": true, "finance": true, "lms": true}'::jsonb
                            ) RETURNING id::text
                            """
                        ),
                        {
                            "slug": slug,
                            "ne": ne,
                            "na": na,
                            "it": itype,
                            "sec": sector,
                            "host": u.host or "127.0.0.1",
                            "port": u.port or 5432,
                            "dbn": dbname,
                            "dbu": u.username,
                            "pwd": enc_pwd,
                        },
                    )
                ).scalar_one()

            self.msu_tid = await _ins_tenant(
                self.msu_slug, "Modern Specialized University TTS", "الجامعة التخصصية الحديثة", "COLLEGE_UNIVERSITY", "PRIVATE", self.msu_db
            )
            self.pub_tid = await _ins_tenant(
                self.pub_slug, "Public Edge School TTS", "المدرسة الحكومية", "K12_SCHOOL", "PUBLIC", self.pub_db
            )
            self.platform_sa_uid = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO platform_users (
                            email, password_hash, full_name_en, full_name_ar, platform_role, is_active
                        ) VALUES (
                            :e, :p, 'Platform Super Admin TTS', 'مشرف المنصة', 'PLATFORM_SUPER_ADMIN', TRUE
                        ) RETURNING id::text
                        """
                    ),
                    {"e": f"psa_{self.suffix}@edu-ye.online", "p": hash_password("TestPsa#1234")},
                )
            ).scalar_one()
            await cdb.commit()

        self.msu_engine = create_async_engine(_db_url_for(self.msu_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
        self.msu_sm = async_sessionmaker(self.msu_engine, expire_on_commit=False)
        self.pub_engine = create_async_engine(_db_url_for(self.pub_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
        self.pub_sm = async_sessionmaker(self.pub_engine, expire_on_commit=False)

        pwd_hash = hash_password("TestP171#Pass")
        async with self.msu_sm() as db:
            cid = (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
            self.msu_admin_uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                        VALUES (:u, :e, :p, 'MSU Admin', 'عميد الجامعة', TRUE) RETURNING id::text
                        """
                    ),
                    {"u": f"admin_{self.suffix}", "e": f"admin_{self.suffix}@msu.edu-ye.online", "p": pwd_hash},
                )
            ).scalar_one()
            rid = (await db.execute(text("SELECT id::text FROM roles WHERE code = 'SUPER_ADMIN' LIMIT 1"))).scalar_one()
            await db.execute(
                text("INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:u AS uuid), CAST(:r AS uuid), CAST(:c AS uuid))"),
                {"u": self.msu_admin_uid, "r": rid, "c": cid},
            )
            await db.commit()

        async with self.pub_sm() as db:
            cid = (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one()
            self.pub_admin_uid = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                        VALUES (:u, :e, :p, 'Public Admin', 'مدير المدرسة الحكومية', TRUE) RETURNING id::text
                        """
                    ),
                    {"u": f"padmin_{self.suffix}", "e": f"padmin_{self.suffix}@pub.edu-ye.online", "p": pwd_hash},
                )
            ).scalar_one()
            rid = (await db.execute(text("SELECT id::text FROM roles WHERE code = 'SUPER_ADMIN' LIMIT 1"))).scalar_one()
            await db.execute(
                text("INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:u AS uuid), CAST(:r AS uuid), CAST(:c AS uuid))"),
                {"u": self.pub_admin_uid, "r": rid, "c": cid},
            )
            await db.commit()

        self.msu_token = create_access_token(
            user_id=self.msu_admin_uid,
            tenant_id=self.msu_tid,
            roles=["SUPER_ADMIN"],
            campus_ids=[],
        )[0]
        self.pub_token = create_access_token(
            user_id=self.pub_admin_uid,
            tenant_id=self.pub_tid,
            roles=["SUPER_ADMIN"],
            campus_ids=[],
        )[0]
        self.platform_sa_token = create_access_token(
            user_id=self.platform_sa_uid,
            tenant_id="platform",
            roles=["PLATFORM_SUPER_ADMIN"],
            campus_ids=[],
            extra_claims={"scope": "platform", "is_platform_admin": True},
        )[0]

    async def asyncTearDown(self) -> None:
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm
        ai_router_mod.ControlSessionLocal = self._orig_ai_ctrl_sm
        sa_router_mod.ControlSessionLocal = self._orig_sa_ctrl_sm

        for key in self._created_redis_keys:
            try:
                await redis_client.delete(key)
            except Exception:
                pass
        try:
            await invalidate_tenant_cache(self.msu_slug)
            await invalidate_tenant_cache(self.pub_slug)
        except Exception:
            pass

        await self.msu_engine.dispose()
        await self.pub_engine.dispose()
        await self.test_ctrl_engine.dispose()
        await dispose_all_engines()

        for dbn in (self.msu_db, self.pub_db, self.ctrl_db):
            _drop_temp_db(dbn)

    def _track_cache_key(self, voice_id: str, text_raw: str, dialect: str | None) -> None:
        prep = prepare_text_for_tts(text_raw, locale_hint=dialect, enforce_pii_redaction=True)
        self._created_redis_keys.append(build_tts_cache_key(voice_id, prep.text))

    async def test_01_prepare_text_strips_markdown_normalizes_and_redacts_pii(self) -> None:
        raw_ar = (
            "# **تقرير الأداء** `P11` و `P15`\n"
            "| البند | القيمة |\n"
            "| --- | --- |\n"
            "| التحصيل | **85%** بعملة `YER` و `USD` و `SAR` |\n"
            "• راجع الرابط https://msu.edu-ye.online/report\n"
            "🔊 للتواصل: +967 777 123 456 أو البريد student@msu.edu-ye.online والهوية 12345678901"
        )
        prep_ar = prepare_text_for_tts(raw_ar, locale_hint="ar-YE", enforce_pii_redaction=True)
        self.assertEqual(prep_ar.detected_language, "ar")
        self.assertGreaterEqual(prep_ar.pii_redacted_count, 3)
        for forbidden in ("**", "#", "`", "|", "https://", "777 123 456", "student@msu.edu-ye.online", "12345678901", "🔊", "[REDACTED_"):
            self.assertNotIn(forbidden, prep_ar.text, f"Forbidden token leaked into TTS text: {forbidden}")
        self.assertIn("المرحلة 11", prep_ar.text)
        self.assertIn("المرحلة 15", prep_ar.text)
        self.assertIn("بالمئة", prep_ar.text)
        self.assertIn("ريال يمني", prep_ar.text)
        self.assertIn("دولار أمريكي", prep_ar.text)
        self.assertIn("ريال سعودي", prep_ar.text)

        long_en = " ".join([f"Sentence number {i} reports 92% collection in USD and SAR for P15." for i in range(60)])
        prep_en = prepare_text_for_tts(long_en, locale_hint="en-US", enforce_pii_redaction=True)
        self.assertEqual(prep_en.detected_language, "en")
        self.assertLessEqual(len(prep_en.text), TTS_MAX_CHARS)
        self.assertTrue(prep_en.text.endswith("."), "Truncated TTS text should end cleanly on a sentence boundary")

    async def test_02_live_arabic_english_tts_and_redis_cache_hit(self) -> None:
        ar_text = f"مرحباً بك في الجامعة التخصصية الحديثة، نسبة التحصيل 85%، رمز الاختبار {self.suffix}"
        en_text = f"Welcome to Modern Specialized University. Tuition collection rate is 85% ref {self.suffix}."

        self._track_cache_key(EDGE_TTS_VOICES[("ar-YE", "FEMALE")], ar_text, "ar-YE")
        self._track_cache_key(EDGE_TTS_VOICES[("en-US", "FEMALE")], en_text, "en-US")

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Host": f"{self.msu_slug}.edu-ye.online", "Authorization": f"Bearer {self.msu_token}"}

            # First Arabic synthesis -> cache MISS
            r1 = await client.post("/api/v1/ai/copilot/tts", headers=headers, json={"text": ar_text, "dialect": "ar-YE"})
            self.assertEqual(r1.status_code, 200, r1.text)
            self.assertIn(r1.headers.get("content-type", "").split(";")[0], {"audio/mpeg", "audio/wav"})
            self.assertTrue(_has_valid_audio_magic(r1.content, r1.headers.get("content-type", "")))
            self.assertEqual(r1.headers.get("x-tts-cache"), "MISS")
            self.assertTrue(r1.headers.get("x-tts-provider"))
            self.assertTrue(r1.headers.get("x-tts-voice"))
            self.assertIn("max-age=3600", r1.headers.get("cache-control", ""))

            # Second identical Arabic synthesis -> Redis cache HIT
            t0 = time.perf_counter()
            r2 = await client.post("/api/v1/ai/copilot/tts", headers=headers, json={"text": ar_text, "dialect": "ar-YE"})
            hit_ms = (time.perf_counter() - t0) * 1000
            self.assertEqual(r2.status_code, 200, r2.text)
            self.assertEqual(r2.headers.get("x-tts-cache"), "HIT")
            self.assertEqual(r1.content, r2.content)
            self.assertLess(hit_ms, 500.0)

            # English synthesis -> valid audio
            r_en = await client.post("/api/v1/ai/copilot/tts", headers=headers, json={"text": en_text, "dialect": "en-US"})
            self.assertEqual(r_en.status_code, 200, r_en.text)
            self.assertIn(r_en.headers.get("content-type", "").split(";")[0], {"audio/mpeg", "audio/wav"})
            self.assertTrue(_has_valid_audio_magic(r_en.content, r_en.headers.get("content-type", "")))

            # PII redaction header check over HTTP
            pii_text = f"تواصل على +967 777 123 456 أو student@msu.edu-ye.online أو 12345678901 رمز {self.suffix}"
            self._track_cache_key(EDGE_TTS_VOICES[("ar-YE", "FEMALE")], pii_text, "ar-YE")
            r_pii = await client.post("/api/v1/ai/copilot/tts", headers=headers, json={"text": pii_text, "dialect": "ar-YE"})
            self.assertEqual(r_pii.status_code, 200, r_pii.text)
            self.assertGreaterEqual(int(r_pii.headers.get("x-tts-pii-redacted", "0")), 3)

    async def test_03_edge_ollama_only_blocks_cloud_tts_with_422(self) -> None:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # A. PUBLIC sector tenant defaults strictly to EDGE_OLLAMA_ONLY
            pub_headers = {"Host": f"{self.pub_slug}.edu-ye.online", "Authorization": f"Bearer {self.pub_token}"}
            r_pub = await client.post(
                "/api/v1/ai/copilot/tts",
                headers=pub_headers,
                json={"text": "مرحباً بكم في المدرسة الحكومية", "dialect": "ar-YE"},
            )
            self.assertEqual(r_pub.status_code, 422, r_pub.text)
            self.assertEqual(r_pub.json().get("detail", {}).get("code"), "EDGE_LOCAL_TTS_ONLY")

            # B. Private tenant explicitly switched to EDGE_OLLAMA_ONLY via PUT /api/v1/ai/policy
            msu_headers = {"Host": f"{self.msu_slug}.edu-ye.online", "Authorization": f"Bearer {self.msu_token}"}
            r_pol = await client.put(
                "/api/v1/ai/policy",
                headers=msu_headers,
                json={"routing_policy": "EDGE_OLLAMA_ONLY"},
            )
            self.assertEqual(r_pol.status_code, 200, r_pol.text)
            self.assertEqual(r_pol.json().get("effective_routing_policy"), "EDGE_OLLAMA_ONLY")

            r_priv_edge = await client.post(
                "/api/v1/ai/copilot/tts",
                headers=msu_headers,
                json={"text": "مرحباً بكم في الجامعة", "dialect": "ar-YE"},
            )
            self.assertEqual(r_priv_edge.status_code, 422, r_priv_edge.text)
            self.assertEqual(r_priv_edge.json().get("detail", {}).get("code"), "EDGE_LOCAL_TTS_ONLY")

    async def test_04_super_admin_tts_endpoint_auth_and_audio(self) -> None:
        sa_text = f"ملخص أسطول المنصة للمنشآت النشطة، مرجع {self.suffix}"
        self._track_cache_key(EDGE_TTS_VOICES[("ar-SA", "FEMALE")], sa_text, "ar-SA")

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Unauthenticated -> 401/403
            r_unauth = await client.post(
                "/api/v1/super-admin/ai/copilot/tts",
                headers={"Host": "admin.edu-ye.online"},
                json={"text": sa_text, "dialect": "ar-SA"},
            )
            self.assertIn(r_unauth.status_code, {401, 403}, r_unauth.text)

            # Regular tenant admin JWT -> 401/403
            r_tenant = await client.post(
                "/api/v1/super-admin/ai/copilot/tts",
                headers={"Host": "admin.edu-ye.online", "Authorization": f"Bearer {self.msu_token}"},
                json={"text": sa_text, "dialect": "ar-SA"},
            )
            self.assertIn(r_tenant.status_code, {401, 403}, r_tenant.text)

            # Authenticated Platform Super-Admin JWT -> 200 valid audio
            r_ok = await client.post(
                "/api/v1/super-admin/ai/copilot/tts",
                headers={"Host": "admin.edu-ye.online", "Authorization": f"Bearer {self.platform_sa_token}"},
                json={"text": sa_text, "dialect": "ar-SA"},
            )
            self.assertEqual(r_ok.status_code, 200, r_ok.text)
            self.assertIn(r_ok.headers.get("content-type", "").split(";")[0], {"audio/mpeg", "audio/wav"})
            self.assertTrue(_has_valid_audio_magic(r_ok.content, r_ok.headers.get("content-type", "")))

            # Authenticated via X-Platform-Admin-Key -> 200 valid audio (Redis cache HIT)
            r_key = await client.post(
                "/api/v1/super-admin/ai/copilot/tts",
                headers={"Host": "admin.edu-ye.online", "X-Platform-Admin-Key": os.environ["PLATFORM_ADMIN_API_KEY"]},
                json={"text": sa_text, "dialect": "ar-SA"},
            )
            self.assertEqual(r_key.status_code, 200, r_key.text)
            self.assertEqual(r_key.headers.get("x-tts-cache"), "HIT")


if __name__ == "__main__":
    unittest.main()
