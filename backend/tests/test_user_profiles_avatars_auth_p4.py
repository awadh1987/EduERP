"""Real PostgreSQL Integration Tests: Platform Refinement Phase P4 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + isolated University `msu` & K-12 `alwaha` Tenant DBs):
  1. Migration `0036_user_profiles_avatars_and_password_recovery` applies cleanly with audit triggers on
     `user_password_reset_tokens` and `tenant_smtp_settings`, plus RBAC permissions (`users.*`, `roles.assign`).
  2. Admin creating a user with multi-roles + 1-click invite link -> user setting password via
     `/api/v1/auth/reset-password` -> logging in with the new password -> replay of invite token rejected (`400`).
  3. Multipart avatar upload (`PNG` and `WEBP` served `200` with `Cache-Control: public, max-age=86400`;
     invalid magic bytes rejected `400`; cross-tenant avatar access blocked `403`) +
     `/api/v1/users/me/profile` update + `/api/v1/users/me/change-password` + `DELETE /api/v1/users/me/avatar`.
  4. Generating a Personal Recovery Key via `POST /api/v1/users/me/recovery-code` (stored hashed ONLY, never plaintext)
     -> resetting forgotten password self-service WITHOUT SMTP via `/api/v1/auth/reset-password-with-recovery-code`
     -> logging in with new password -> replay of old recovery key strictly rejected (`400`)!
  5. Creating a faculty member via `POST /api/v1/hr/staff` with `role_codes` + `initial_password`
     (`must_change_password=True`) and verifying strict cross-tenant isolation (`msu` vs `alwaha`) +
     tenant SMTP config save/encryption (never returning plaintext password).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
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
import app.modules.auth.router as auth_router_mod
import app.modules.onboarding.router as onboarding_router_mod
import app.modules.users.service as users_service_mod
from app.core.security import create_access_token, hash_password
from app.core.tenancy import dispose_all_engines, encrypt_secret, invalidate_tenant_cache
from app.main import app
from seed_tenant import seed_tenant_database

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"P" * 48
VALID_WEBP = b"RIFF\x38\x00\x00\x00WEBP" + b"W" * 44
FAKE_IMAGE = b"<html><script>alert(1)</script></html>"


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


class UserProfilesAvatarsAuthP4IntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.control_db = f"test_p4_ctrl_{self.suffix}"
        self.msu_db = f"test_p4_msu_{self.suffix}"
        self.alwaha_db = f"test_p4_alwaha_{self.suffix}"

        self.msu_slug = f"msu-p4-{self.suffix}"
        self.alwaha_slug = f"alwaha-p4-{self.suffix}"

        self.tmp_media_dir = Path(tempfile.mkdtemp(prefix=f"erp_p4_media_{self.suffix}_"))
        self._orig_users_media_root = users_service_mod.MEDIA_ROOT
        users_service_mod.MEDIA_ROOT = self.tmp_media_dir
        auth_router_mod._forgot_password_limiter.reset()

        for dbn in (self.control_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)

        _run_alembic_control_head(self.control_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            tenant_slug=self.msu_slug,
            name_en="Modern Sciences University P4",
            name_ar="جامعة العلوم الحديثة P4",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            tenant_slug=self.alwaha_slug,
            name_en="Al-Waha Modern School P4",
            name_ar="مدرسة الواحة الحديثة P4",
            institution_type="K12_SCHOOL",
            institution_sector="PRIVATE",
        )

        self._orig_ctrl_engine = tenancy_mod.control_engine
        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_billing_sm = billing_gate_mod.ControlSessionLocal
        self._orig_onb_sm = onboarding_router_mod.ControlSessionLocal
        self._orig_users_ctrl_sm = users_service_mod.ControlSessionLocal
        self._orig_auth_ctrl_sm = auth_router_mod.ControlSessionLocal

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
        users_service_mod.ControlSessionLocal = self.test_ctrl_sm
        auth_router_mod.ControlSessionLocal = self.test_ctrl_sm

        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(u.password or "")

        async with self.test_ctrl_sm() as cdb:
            self.msu_tid = str(uuid4())
            self.alwaha_tid = str(uuid4())
            for tid, slug, dbname, inst_type, name_en, name_ar in (
                (
                    self.msu_tid,
                    self.msu_slug,
                    self.msu_db,
                    "COLLEGE_UNIVERSITY",
                    "Modern Sciences University P4",
                    "جامعة العلوم الحديثة P4",
                ),
                (
                    self.alwaha_tid,
                    self.alwaha_slug,
                    self.alwaha_db,
                    "K12_SCHOOL",
                    "Al-Waha Modern School P4",
                    "مدرسة الواحة الحديثة P4",
                ),
            ):
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            id, slug, name_en, name_ar, institution_type, institution_sector, status,
                            db_host, db_port, db_name, db_user, db_password_encrypted,
                            default_locale, currency_code, schema_version,
                            enabled_modules, workspace_policy_json, branding_config
                        )
                        VALUES (
                            CAST(:id AS uuid), :slug, :name_en, :name_ar, :itype, 'PRIVATE', 'ACTIVE',
                            :host, :port, :dbname, :dbuser, :dbpwd,
                            'ar', 'YER', '0036_user_profiles_avatars_and_password_recovery',
                            '{"lms": true, "biometric_attendance": true}'::jsonb,
                            '{}'::jsonb,
                            CAST(:brand AS jsonb)
                        )
                        """
                    ),
                    {
                        "id": tid,
                        "slug": slug,
                        "name_en": name_en,
                        "name_ar": name_ar,
                        "itype": inst_type,
                        "host": u.host or "127.0.0.1",
                        "port": int(u.port or 5432),
                        "dbname": dbname,
                        "dbuser": u.username,
                        "dbpwd": enc_pwd,
                        "brand": f'{{"brand_name_en": "{name_en}", "brand_name_ar": "{name_ar}"}}',
                    },
                )
            await cdb.commit()

        self.msu_admin_id, self.msu_admin_token, self.msu_campus_id = await self._provision_admin(
            self.msu_db, self.msu_tid, self.msu_slug, "admin@msu-p4.edu"
        )
        self.alwaha_admin_id, self.alwaha_admin_token, self.alwaha_campus_id = await self._provision_admin(
            self.alwaha_db, self.alwaha_tid, self.alwaha_slug, "admin@alwaha-p4.edu"
        )

    async def _provision_admin(self, db_name: str, tenant_id: str, slug: str, email: str) -> tuple[str, str, str]:
        eng = create_async_engine(
            _db_url_for(db_name),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        try:
            async with eng.begin() as conn:
                campus_id = str((await conn.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one())
                uid = str(
                    (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                                VALUES (:un, :em, :pw, 'Super Admin', 'مدير النظام', TRUE)
                                RETURNING id::text
                                """
                            ),
                            {"un": f"admin_{self.suffix}", "em": email, "pw": hash_password("AdminP4#2026!")},
                        )
                    ).scalar_one()
                )
                role_id = (await conn.execute(text("SELECT id FROM roles WHERE code = 'SUPER_ADMIN'"))).scalar_one()
                await conn.execute(
                    text(
                        """
                        INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                        VALUES (CAST(:uid AS uuid), :rid, NULL)
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"uid": uid, "rid": role_id},
                )
        finally:
            await eng.dispose()

        token, _, _ = create_access_token(
            tenant_id=tenant_id,
            user_id=uid,
            campus_ids=[],
            roles=["SUPER_ADMIN"],
            locale="ar",
            extra_claims={"tenant_slug": slug},
        )
        return uid, token, campus_id

    async def asyncTearDown(self) -> None:
        # Strict test-pool hygiene: invalidate tenant caches BEFORE dispose_all_engines()
        await invalidate_tenant_cache(self.msu_slug)
        await invalidate_tenant_cache(self.alwaha_slug)
        await dispose_all_engines()

        tenancy_mod.control_engine = self._orig_ctrl_engine
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_sm
        onboarding_router_mod.ControlSessionLocal = self._orig_onb_sm
        users_service_mod.ControlSessionLocal = self._orig_users_ctrl_sm
        auth_router_mod.ControlSessionLocal = self._orig_auth_ctrl_sm
        users_service_mod.MEDIA_ROOT = self._orig_users_media_root

        await self.test_ctrl_engine.dispose()
        shutil.rmtree(self.tmp_media_dir, ignore_errors=True)
        for dbn in (self.msu_db, self.alwaha_db, self.control_db):
            _drop_temp_db(dbn)

    def _headers(self, slug: str, token: str | None = None) -> dict[str, str]:
        h = {
            "Host": f"{slug}.edu-ye.online",
            "X-Requested-With": "school-erp-web",
        }
        if token:
            h["Authorization"] = f"Bearer {token}"
        return h

    async def test_phase_p4_users_avatars_recovery_key_hr_and_isolation(self) -> None:
        # ------------------------------------------------------------------
        # 0. Verify Migration 0036 Schema, Audit Triggers & RBAC Permissions
        # ------------------------------------------------------------------
        eng = create_async_engine(
            _db_url_for(self.msu_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0}
        )
        try:
            async with eng.begin() as conn:
                ver = (await conn.execute(text("SELECT version_num FROM alembic_version_tenant"))).scalar_one()
                self.assertIn(
                    ver,
                    {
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
                for tbl in ("user_password_reset_tokens", "tenant_smtp_settings"):
                    cnt = int(
                        (
                            await conn.execute(
                                text(
                                    """
                                    SELECT COUNT(*) FROM pg_trigger t
                                    JOIN pg_class c ON c.oid = t.tgrelid
                                    WHERE c.relname = :tbl AND NOT t.tgisinternal
                                    """
                                ),
                                {"tbl": tbl},
                            )
                        ).scalar_one()
                    )
                    self.assertGreaterEqual(cnt, 1, f"Expected audit trigger on {tbl}")
                perms = set(
                    (
                        await conn.execute(
                            text(
                                """
                                SELECT DISTINCT rp.permission_code
                                FROM role_permissions rp
                                JOIN roles r ON r.id = rp.role_id
                                WHERE r.code = 'PRINCIPAL'
                                """
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for req_perm in ("users.read", "users.create", "users.update", "users.reset_password", "roles.assign"):
                    self.assertIn(req_perm, perms)
        finally:
            await eng.dispose()

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            # ------------------------------------------------------------------
            # 1. Admin creates a user with multi-roles + 1-click invite link ->
            #    User sets password via /reset-password -> logs in -> token replay rejected
            # ------------------------------------------------------------------
            roles_resp = await client.get("/api/v1/users/roles", headers=self._headers(self.msu_slug, self.msu_admin_token))
            self.assertEqual(roles_resp.status_code, 200, roles_resp.text)
            role_codes = {r["code"]: r for r in roles_resp.json()}
            self.assertIn("PRINCIPAL", role_codes)
            self.assertIn("جامعة", role_codes["PRINCIPAL"]["name_ar"])  # University-adapted title!

            create_resp = await client.post(
                "/api/v1/users",
                headers=self._headers(self.msu_slug, self.msu_admin_token),
                json={
                    "full_name_ar": "د. أمل المنصور",
                    "full_name_en": "Dr. Amal Al-Mansoor",
                    "email": "amal.mansoor@msu-p4.edu",
                    "phone": "+967771234567",
                    "job_title_ar": "رئيس قسم الحاسوب",
                    "job_title_en": "Chair of Computer Science",
                    "role_codes": ["REGISTRAR", "TEACHER"],
                    "generate_invite_link": True,
                },
            )
            self.assertEqual(create_resp.status_code, 201, create_resp.text)
            created = create_resp.json()
            amal_id = created["id"]
            self.assertEqual(sorted(created["role_codes"]), ["REGISTRAR", "TEACHER"])
            self.assertTrue(created["must_change_password"])
            invite_url = created["invite_url"]
            self.assertIn("/reset-password?token=", invite_url)
            self.assertIn("https://wa.me/967771234567?text=", created["whatsapp_url"])

            parsed_qs = parse_qs(urlparse(invite_url).query)
            invite_token = parsed_qs["token"][0]
            self.assertTrue(len(invite_token) >= 20)

            # Verify plaintext invite token is NOT stored in DB
            eng = create_async_engine(_db_url_for(self.msu_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
            try:
                async with eng.begin() as conn:
                    raw_match = (
                        await conn.execute(
                            text("SELECT COUNT(*) FROM user_password_reset_tokens WHERE token_hash = :raw"),
                            {"raw": invite_token},
                        )
                    ).scalar_one()
                    self.assertEqual(int(raw_match), 0, "Plaintext reset token must NEVER be stored in DB!")
            finally:
                await eng.dispose()

            # User consumes invite token via /api/v1/auth/reset-password
            reset_resp = await client.post(
                "/api/v1/auth/reset-password",
                headers=self._headers(self.msu_slug),
                json={"token": invite_token, "new_password": "AmalStrong#2026!"},
            )
            self.assertEqual(reset_resp.status_code, 200, reset_resp.text)

            # Replay of same invite token MUST be rejected
            replay_resp = await client.post(
                "/api/v1/auth/reset-password",
                headers=self._headers(self.msu_slug),
                json={"token": invite_token, "new_password": "AnotherStrong#2026!"},
            )
            self.assertIn(replay_resp.status_code, (400, 422), replay_resp.text)

            # User logs in with newly set password
            login_resp = await client.post(
                "/api/v1/auth/login",
                headers=self._headers(self.msu_slug),
                json={"identifier": "amal.mansoor@msu-p4.edu", "password": "AmalStrong#2026!"},
            )
            self.assertEqual(login_resp.status_code, 200, login_resp.text)
            login_data = login_resp.json()
            self.assertFalse(login_data["must_change_password"])
            amal_token = login_data["access_token"]

            # ------------------------------------------------------------------
            # 2. Multipart Avatar Upload (PNG & WEBP -> 200, fake bytes -> 400,
            #    cross-tenant -> 403), Profile PATCH & Change Password
            # ------------------------------------------------------------------
            bad_avatar = await client.post(
                "/api/v1/users/me/avatar",
                headers=self._headers(self.msu_slug, amal_token),
                files={"file": ("evil.png", FAKE_IMAGE, "image/png")},
            )
            self.assertIn(bad_avatar.status_code, (400, 422), bad_avatar.text)

            png_avatar = await client.post(
                "/api/v1/users/me/avatar",
                headers=self._headers(self.msu_slug, amal_token),
                files={"file": ("photo.png", VALID_PNG, "image/png")},
            )
            self.assertEqual(png_avatar.status_code, 200, png_avatar.text)
            png_url = png_avatar.json()["avatar_url"]
            self.assertTrue(png_url.startswith(f"/api/v1/users/avatars/{self.msu_slug}/u_"))

            # Fetch served PNG avatar on same tenant -> 200 + Cache-Control
            serve_png = await client.get(png_url, headers=self._headers(self.msu_slug))
            self.assertEqual(serve_png.status_code, 200)
            self.assertEqual(serve_png.content, VALID_PNG)
            self.assertIn("max-age=86400", serve_png.headers.get("cache-control", ""))

            # Cross-tenant avatar fetch MUST be rejected with 403!
            cross_serve = await client.get(png_url, headers=self._headers(self.alwaha_slug))
            self.assertEqual(cross_serve.status_code, 403, cross_serve.text)

            # Replace with WEBP avatar -> 200 & old PNG cleaned up
            webp_avatar = await client.post(
                "/api/v1/users/me/avatar",
                headers=self._headers(self.msu_slug, amal_token),
                files={"file": ("photo.webp", VALID_WEBP, "image/webp")},
            )
            self.assertEqual(webp_avatar.status_code, 200, webp_avatar.text)
            self.assertTrue(webp_avatar.json()["previous_avatar_cleaned"])
            webp_url = webp_avatar.json()["avatar_url"]
            serve_webp = await client.get(webp_url, headers=self._headers(self.msu_slug))
            self.assertEqual(serve_webp.status_code, 200)
            self.assertEqual(serve_webp.content, VALID_WEBP)

            # Update bilingual profile
            patch_me = await client.patch(
                "/api/v1/users/me/profile",
                headers=self._headers(self.msu_slug, amal_token),
                json={
                    "job_title_ar": "عميدة كلية علوم الحاسوب",
                    "job_title_en": "Dean of Computer Science",
                    "bio_ar": "أستاذة الذكاء الاصطناعي وتعلم الآلة",
                    "bio_en": "Professor of Artificial Intelligence & Machine Learning",
                    "preferred_locale": "ar",
                },
            )
            self.assertEqual(patch_me.status_code, 200, patch_me.text)
            me_data = patch_me.json()
            self.assertEqual(me_data["job_title_en"], "Dean of Computer Science")
            self.assertEqual(me_data["avatar_url"], webp_url)

            # Change password via /api/v1/users/me/change-password
            chg_pwd = await client.post(
                "/api/v1/users/me/change-password",
                headers=self._headers(self.msu_slug, amal_token),
                json={"current_password": "AmalStrong#2026!", "new_password": "AmalUpdated#2027!"},
            )
            self.assertEqual(chg_pwd.status_code, 200, chg_pwd.text)

            # Delete avatar via DELETE /api/v1/users/me/avatar
            del_av = await client.delete("/api/v1/users/me/avatar", headers=self._headers(self.msu_slug, amal_token))
            self.assertEqual(del_av.status_code, 200, del_av.text)
            self.assertIsNone(del_av.json()["avatar_url"])

            # ------------------------------------------------------------------
            # 3. Personal Recovery Key (Zero-SMTP Self Password Reset + Replay Rejected)
            # ------------------------------------------------------------------
            rk_resp = await client.post(
                "/api/v1/users/me/recovery-code",
                headers=self._headers(self.msu_slug, amal_token),
            )
            self.assertEqual(rk_resp.status_code, 200, rk_resp.text)
            recovery_key = rk_resp.json()["recovery_code"]
            self.assertTrue(len(recovery_key) >= 12)

            # Verify plaintext recovery key is NOT stored in DB
            eng = create_async_engine(_db_url_for(self.msu_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
            try:
                async with eng.begin() as conn:
                    stored_hash = (
                        await conn.execute(
                            text("SELECT recovery_code_hash FROM users WHERE id = CAST(:uid AS uuid)"),
                            {"uid": amal_id},
                        )
                    ).scalar_one()
                    self.assertIsNotNone(stored_hash)
                    self.assertNotIn(recovery_key, stored_hash)
                    self.assertTrue(stored_hash.startswith("$2"))
            finally:
                await eng.dispose()

            # Self-service reset WITHOUT SMTP using recovery key (case/hyphen insensitive)
            rk_reset = await client.post(
                "/api/v1/auth/reset-password-with-recovery-code",
                headers=self._headers(self.msu_slug),
                json={
                    "identifier": "amal.mansoor@msu-p4.edu",
                    "recovery_code": recovery_key.lower(),
                    "new_password": "AmalRecovered#2028!",
                },
            )
            self.assertEqual(rk_reset.status_code, 200, rk_reset.text)
            self.assertTrue(rk_reset.json().get("new_recovery_code"))
            self.assertNotEqual(rk_reset.json()["new_recovery_code"], recovery_key)

            # Login with recovered password succeeds
            login_after_rk = await client.post(
                "/api/v1/auth/login",
                headers=self._headers(self.msu_slug),
                json={"identifier": "amal.mansoor@msu-p4.edu", "password": "AmalRecovered#2028!"},
            )
            self.assertEqual(login_after_rk.status_code, 200, login_after_rk.text)

            # Replay of old recovery key MUST be strictly rejected!
            rk_replay = await client.post(
                "/api/v1/auth/reset-password-with-recovery-code",
                headers=self._headers(self.msu_slug),
                json={
                    "identifier": "amal.mansoor@msu-p4.edu",
                    "recovery_code": recovery_key,
                    "new_password": "ReplayAttempt#2029!",
                },
            )
            self.assertEqual(rk_replay.status_code, 400, rk_replay.text)

            # Admin issue-password-reset link + Tenant SMTP settings encryption check
            admin_reset = await client.post(
                f"/api/v1/users/{amal_id}/issue-password-reset",
                headers=self._headers(self.msu_slug, self.msu_admin_token),
            )
            self.assertEqual(admin_reset.status_code, 200, admin_reset.text)
            self.assertEqual(admin_reset.json()["expires_in_minutes"], 60)
            self.assertIn("https://wa.me/", admin_reset.json()["whatsapp_url"])

            smtp_put = await client.put(
                "/api/v1/users/smtp-settings",
                headers=self._headers(self.msu_slug, self.msu_admin_token),
                json={
                    "host": "smtp.example.org",
                    "port": 587,
                    "username": "noreply@msu-p4.edu",
                    "password": "SuperSecretSmtpPassword!99",
                    "from_email": "noreply@msu-p4.edu",
                    "from_name": "MSU Mailer",
                    "use_tls": True,
                    "is_enabled": True,
                },
            )
            self.assertEqual(smtp_put.status_code, 200, smtp_put.text)
            self.assertTrue(smtp_put.json()["has_password"])
            self.assertNotIn("SuperSecretSmtpPassword!99", smtp_put.text)

            # ------------------------------------------------------------------
            # 4. HR Staff Creation with role_codes + initial_password (must_change_password=True)
            #    & Strict Cross-Tenant Isolation (MSU vs Al-Waha)
            # ------------------------------------------------------------------
            hr_create = await client.post(
                "/api/v1/hr/staff",
                headers=self._headers(self.msu_slug, self.msu_admin_token),
                json={
                    "campus_id": self.msu_campus_id,
                    "email": "dr.saeed@msu-p4.edu",
                    "full_name_en": "Dr. Saeed Al-Haddad",
                    "full_name_ar": "د. سعيد الحداد",
                    "phone": "+967770001122",
                    "designation_en": "Associate Professor",
                    "designation_ar": "أستاذ مشارك",
                    "academic_rank": "ASSOC_PROFESSOR",
                    "basic_salary": 220000,
                    "role_codes": ["TEACHER", "REGISTRAR"],
                    "initial_password": "TempFaculty#2026!",
                    "must_change_password": True,
                },
            )
            self.assertEqual(hr_create.status_code, 201, hr_create.text)
            hr_data = hr_create.json()
            self.assertEqual(sorted(hr_data["role_codes"]), ["REGISTRAR", "TEACHER"])
            self.assertTrue(hr_data["must_change_password"])

            # Faculty member logs in on MSU -> must_change_password is True
            fac_login = await client.post(
                "/api/v1/auth/login",
                headers=self._headers(self.msu_slug),
                json={"identifier": "dr.saeed@msu-p4.edu", "password": "TempFaculty#2026!"},
            )
            self.assertEqual(fac_login.status_code, 200, fac_login.text)
            self.assertTrue(fac_login.json()["must_change_password"])

            # Strict Cross-Tenant Isolation: MSU users MUST NOT appear in Al-Waha & cannot log in on Al-Waha
            alwaha_users = await client.get(
                "/api/v1/users",
                headers=self._headers(self.alwaha_slug, self.alwaha_admin_token),
            )
            self.assertEqual(alwaha_users.status_code, 200, alwaha_users.text)
            alwaha_emails = {u["email"] for u in alwaha_users.json()["items"]}
            self.assertNotIn("amal.mansoor@msu-p4.edu", alwaha_emails)
            self.assertNotIn("dr.saeed@msu-p4.edu", alwaha_emails)

            cross_login = await client.post(
                "/api/v1/auth/login",
                headers=self._headers(self.alwaha_slug),
                json={"identifier": "dr.saeed@msu-p4.edu", "password": "TempFaculty#2026!"},
            )
            self.assertEqual(cross_login.status_code, 401, cross_login.text)

            # ------------------------------------------------------------------
            # 5. Phase P5: Institution-Adapted /api/v1/users/roles & Zero K-12 Leakage
            # ------------------------------------------------------------------
            msu_roles_resp = await client.get(
                "/api/v1/users/roles",
                headers=self._headers(self.msu_slug, self.msu_admin_token),
            )
            self.assertEqual(msu_roles_resp.status_code, 200, msu_roles_resp.text)
            msu_roles = msu_roles_resp.json()
            msu_roles_by_code = {r["code"]: r for r in msu_roles}

            # Zero K-12 textbook leakage anywhere on COLLEGE_UNIVERSITY
            for r in msu_roles:
                self.assertNotIn("الكتب المدرسية", r["description_ar"], f"K-12 leakage in {r['code']}")
                self.assertNotIn("الكتب المدرسية", r["name_ar"], f"K-12 leakage in {r['code']}")

            self.assertIn("LIBRARIAN_STORE", msu_roles_by_code)
            self.assertIn(
                "إدارة المكتبة الجامعية والإعارة والمراجع الأكاديمية والمستودعات",
                msu_roles_by_code["LIBRARIAN_STORE"]["description_ar"],
            )
            # Transport is disabled by default on COLLEGE_UNIVERSITY -> hidden when unused
            self.assertNotIn("TRANSPORT_MANAGER", msu_roles_by_code)

            # When include_disabled=true, TRANSPORT_MANAGER is returned marked module_enabled=False
            msu_roles_all_resp = await client.get(
                "/api/v1/users/roles?include_disabled=true",
                headers=self._headers(self.msu_slug, self.msu_admin_token),
            )
            self.assertEqual(msu_roles_all_resp.status_code, 200, msu_roles_all_resp.text)
            msu_all_by_code = {r["code"]: r for r in msu_roles_all_resp.json()}
            self.assertIn("TRANSPORT_MANAGER", msu_all_by_code)
            self.assertFalse(msu_all_by_code["TRANSPORT_MANAGER"]["module_enabled"])

            # On K12_SCHOOL (Al-Waha), K-12 textbook copy & TRANSPORT_MANAGER remain enabled
            alwaha_roles_resp = await client.get(
                "/api/v1/users/roles",
                headers=self._headers(self.alwaha_slug, self.alwaha_admin_token),
            )
            self.assertEqual(alwaha_roles_resp.status_code, 200, alwaha_roles_resp.text)
            alwaha_roles_by_code = {r["code"]: r for r in alwaha_roles_resp.json()}
            self.assertIn("LIBRARIAN_STORE", alwaha_roles_by_code)
            self.assertIn("الكتب المدرسية", alwaha_roles_by_code["LIBRARIAN_STORE"]["description_ar"])
            self.assertIn("TRANSPORT_MANAGER", alwaha_roles_by_code)
            self.assertTrue(alwaha_roles_by_code["TRANSPORT_MANAGER"]["module_enabled"])

            # Also verify TRAINING_INSTITUTE & LIBRARIAN alias via adapt_role_metadata
            inst_lib = users_service_mod.adapt_role_metadata(
                "LIBRARIAN", "Librarian", "أمين المكتبة", "TRAINING_INSTITUTE"
            )
            self.assertIn(
                "إدارة المكتبة الجامعية والإعارة والمراجع الأكاديمية والمستودعات",
                inst_lib["description_ar"],
            )
            self.assertNotIn("الكتب المدرسية", inst_lib["description_ar"])


if __name__ == "__main__":
    unittest.main()
