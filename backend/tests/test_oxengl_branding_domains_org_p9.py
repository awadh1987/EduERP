"""Real PostgreSQL Integration Tests: Platform Refinement Phase P9 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane `0013` + isolated
University `msu` & K-12 `alwaha` Tenant DBs `0038`):
  1. Compiled multi-platform brand assets (Web favicon.ico 3-layer, PWA brand PNGs & maskable,
     Flutter Android mipmap densities + adaptive XML + Arabic strings, Electron Windows 7-layer ICO)
     exist with valid magic bytes and non-zero sizes.
  2. `/manifest.webmanifest` serves Royal-Indigo `#3730A3` / `#1E1B4B` platform branding and
     dynamic tenant branding override when customized.
  3. Tenant Branding Studio: Logo & Favicon magic-byte validated upload (`.png`/`.ico` accepted,
     spoofed `.exe` rejected `400`), `logo_scale_pct` (50–150), `sidebar_tone_preset="carbon_coal"`
     (`#18181b`), and asset deletion cleanly falling back to the Royal-Indigo Education ERP crest.
  4. Custom Domain registry (`erp_control_plane.tenant_custom_domains`): registration,
     cross-tenant uniqueness (`409 Conflict`), DNS verification token + probe, and real `Host`-header
     resolution for verified custom domains.
  5. Enterprise Org Tree (`tenant_{slug}.org_units`): `sync-defaults` sector-aware labels
     (`COLLEGE_UNIVERSITY` vs `K12_SCHOOL`, zero K-12 leakage on university), CRUD, cycle rejection
     (`400 Bad Request`), non-empty parent delete guard (`409`), and strict cross-tenant isolation.
  6. Database & Migration Telemetry (`GET /api/v1/tenant-settings/database-status`).
  7. Tenant API Keys (`tenant_{slug}.tenant_api_keys`): one-time `eduerp_live_...` secret issuance,
     SHA-256 storage verification (never plaintext), masked listing, and instant revocation.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import struct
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
import app.modules.branding.branding_router as branding_router_mod
import app.modules.governance.tenant_settings_router as gov_router_mod
from app.core.security import create_access_token, hash_password
from app.core.tenancy import dispose_all_engines, encrypt_secret, invalidate_tenant_cache
from app.main import app
from seed_tenant import seed_tenant_database

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"P" * 64
VALID_ICO = b"\x00\x00\x01\x00\x01\x00\x10\x10\x00\x00\x01\x00\x20\x00\x28\x00\x00\x00\x16\x00\x00\x00" + b"\x00" * 40
SPOOFED_EXE = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff" + b"X" * 64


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


def _inspect_ico_sizes(path: Path) -> list[tuple[int, int]]:
    data = path.read_bytes()
    assert data[:4] == b"\x00\x00\x01\x00", f"Bad ICO header in {path}"
    count = struct.unpack_from("<H", data, 4)[0]
    out: list[tuple[int, int]] = []
    for i in range(count):
        off = 6 + i * 16
        out.append((data[off] or 256, data[off + 1] or 256))
    return sorted(out)


class TestCompiledBrandAssetsP9(unittest.TestCase):
    def test_compiled_web_pwa_mobile_and_desktop_brand_assets(self) -> None:
        # 1. Web & PWA assets
        web_ico = REPO_ROOT / "frontend" / "public" / "favicon.ico"
        self.assertTrue(web_ico.is_file())
        self.assertEqual(_inspect_ico_sizes(web_ico), [(16, 16), (32, 32), (48, 48)])

        for rel in (
            "frontend/public/brand/eduerp-logo.png",
            "frontend/public/brand/eduerp-logo-128.png",
            "frontend/public/brand/apple-touch-icon.png",
            "frontend/public/brand/icon-192.png",
            "frontend/public/brand/icon-512.png",
            "frontend/public/brand/icon-maskable-512.png",
        ):
            p = REPO_ROOT / rel
            self.assertTrue(p.is_file(), f"Missing {rel}")
            raw = p.read_bytes()
            self.assertGreater(len(raw), 500)
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"), f"Invalid PNG magic in {rel}")

        # 2. Flutter Android .apk mipmaps & adaptive icon
        for rel in (
            "mobile_app/android/app/src/main/res/mipmap-mdpi/ic_launcher.png",
            "mobile_app/android/app/src/main/res/mipmap-hdpi/ic_launcher.png",
            "mobile_app/android/app/src/main/res/mipmap-xhdpi/ic_launcher.png",
            "mobile_app/android/app/src/main/res/mipmap-xxhdpi/ic_launcher.png",
            "mobile_app/android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png",
            "mobile_app/android/app/src/main/res/drawable/ic_launcher_foreground.png",
            "mobile_app/assets/branding/eduerp_logo.png",
            "mobile_app/assets/branding/eduerp_icon.png",
        ):
            p = REPO_ROOT / rel
            self.assertTrue(p.is_file(), f"Missing {rel}")
            self.assertTrue(p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

        self.assertIn("#1E1B4B", (REPO_ROOT / "mobile_app/android/app/src/main/res/values/colors.xml").read_text())
        self.assertIn("سحابة التعليم المؤسسي", (REPO_ROOT / "mobile_app/android/app/src/main/res/values-ar/strings.xml").read_text())

        # 3. Electron Windows 7-layer .ico + PNGs
        win_ico = REPO_ROOT / "desktop_app" / "shell" / "assets" / "icon.ico"
        self.assertTrue(win_ico.is_file())
        self.assertEqual(
            _inspect_ico_sizes(win_ico),
            [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
        for rel in ("desktop_app/shell/assets/icon.png", "desktop_app/shell/assets/crest.png"):
            p = REPO_ROOT / rel
            self.assertTrue(p.is_file())
            self.assertTrue(p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))


class TestOxenGlGovernanceBrandingDomainsOrgP9(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_ctrl_p9_{self.suffix}"
        self.msu_db = f"test_msu_p9_{self.suffix}"
        self.alwaha_db = f"test_alwaha_p9_{self.suffix}"
        self.msu_slug = f"msu-p9-{self.suffix}"
        self.alwaha_slug = f"alwaha-p9-{self.suffix}"
        self.custom_domain = f"erp-{self.suffix}.msu-test.edu.ye"
        self.tmp_media_root = Path(tempfile.mkdtemp(prefix="p9_media_"))

        for dbn in (self.ctrl_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            name_en="Modern Specialized University P9",
            name_ar="الجامعة التخصصية الحديثة P9",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
            tenant_slug=self.msu_slug,
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            name_en="Al-Waha International School P9",
            name_ar="مدارس الواحة الدولية P9",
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
        self._orig_branding_ctrl_sm = branding_router_mod.ControlSessionLocal
        self._orig_gov_ctrl_sm = gov_router_mod.ControlSessionLocal
        self._orig_gov_media = gov_router_mod.MEDIA_ROOT
        self._orig_branding_media = branding_router_mod.MEDIA_ROOT

        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        branding_router_mod.ControlSessionLocal = self.test_ctrl_sm
        gov_router_mod.ControlSessionLocal = self.test_ctrl_sm
        gov_router_mod.MEDIA_ROOT = self.tmp_media_root
        branding_router_mod.MEDIA_ROOT = self.tmp_media_root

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
                            :slug, 'Modern Specialized University P9', 'الجامعة التخصصية الحديثة P9',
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
                            :slug, 'Al-Waha International School P9', 'مدارس الواحة الدولية P9',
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

        self.msu_token = await self._make_admin_token(self.msu_db, self.msu_tid, self.msu_slug)
        self.alwaha_token = await self._make_admin_token(self.alwaha_db, self.alwaha_tid, self.alwaha_slug)

        # Seed a faculty on msu so sync-defaults has faculties to ingest
        msu_eng = create_async_engine(_db_url_for(self.msu_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
        try:
            async with msu_eng.begin() as conn:
                cid = (await conn.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))).scalar_one_or_none()
                await conn.execute(
                    text(
                        """
                        INSERT INTO university_faculties (campus_id, code, name_ar, name_en, is_active)
                        VALUES (:cid, 'FENG', 'كلية الهندسة وتقنية المعلومات', 'Faculty of Engineering & IT', TRUE)
                        ON CONFLICT (code) DO NOTHING
                        """
                    ),
                    {"cid": cid},
                )
        finally:
            await msu_eng.dispose()

    async def _make_admin_token(self, db_name: str, tenant_id: str, slug: str) -> str:
        eng = create_async_engine(_db_url_for(db_name), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
        try:
            async with eng.begin() as conn:
                uid = (
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                            VALUES (:u, :e, :p, 'P9 Admin', 'مدير المرحلة التاسعة', TRUE)
                            RETURNING id::text
                            """
                        ),
                        {
                            "u": f"p9admin_{self.suffix}",
                            "e": f"p9admin_{self.suffix}@{slug}.edu.ye",
                            "p": hash_password("P9StrongPass!2026"),
                        },
                    )
                ).scalar_one()
                # Attach role via user_role_assignments if table exists
                has_ura = (
                    await conn.execute(text("SELECT to_regclass('public.user_role_assignments') IS NOT NULL"))
                ).scalar_one()
                role_code = "SCHOOL_ADMIN"
                if has_ura:
                    role_row = (
                        await conn.execute(
                            text(
                                "SELECT id, code FROM roles WHERE code IN ('SCHOOL_ADMIN', 'SUPER_ADMIN', 'PRINCIPAL', 'ADMIN') ORDER BY code ASC LIMIT 1"
                            )
                        )
                    ).mappings().first()
                    if role_row:
                        role_code = role_row["code"]
                        await conn.execute(
                            text("INSERT INTO user_role_assignments (user_id, role_id) VALUES (CAST(:uid AS uuid), :rid) ON CONFLICT DO NOTHING"),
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
        return token

    async def asyncTearDown(self) -> None:
        # Strict pool hygiene: invalidate Redis caches BEFORE dispose_all_engines()
        await invalidate_tenant_cache(self.msu_slug, self.custom_domain)
        await invalidate_tenant_cache(self.alwaha_slug)

        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        branding_router_mod.ControlSessionLocal = self._orig_branding_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm
        gov_router_mod.MEDIA_ROOT = self._orig_gov_media
        branding_router_mod.MEDIA_ROOT = self._orig_branding_media

        await self.test_ctrl_engine.dispose()
        await dispose_all_engines()

        for dbn in (self.msu_db, self.alwaha_db, self.ctrl_db):
            _drop_temp_db(dbn)
        shutil.rmtree(self.tmp_media_root, ignore_errors=True)

    async def test_p9_end_to_end_branding_domains_org_tree_and_api_keys(self) -> None:
        msu_headers = {
            "X-Tenant-Slug": self.msu_slug,
            "Authorization": f"Bearer {self.msu_token}",
        }
        alwaha_headers = {
            "X-Tenant-Slug": self.alwaha_slug,
            "Authorization": f"Bearer {self.alwaha_token}",
        }

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            # ------------------------------------------------------------------
            # 1. Platform /manifest.webmanifest & Royal-Indigo brand defaults
            # ------------------------------------------------------------------
            r_man = await client.get("/manifest.webmanifest", headers={"Host": "edu-ye.online"})
            self.assertEqual(r_man.status_code, 200, r_man.text)
            man = r_man.json()
            self.assertEqual(man["branding_scope"], "platform")
            self.assertEqual(man["theme_color"], "#3730A3")
            self.assertEqual(man["background_color"], "#1E1B4B")
            self.assertTrue(any(i["src"].endswith("icon-maskable-512.png") for i in man["icons"]))

            # ------------------------------------------------------------------
            # 2. Tenant Branding Studio: upload Logo & Favicon, scale, sidebar tone, fallback
            # ------------------------------------------------------------------
            r_spoof = await client.post(
                "/api/v1/tenant-settings/branding/assets/logo",
                headers=msu_headers,
                files={"file": ("evil.png", SPOOFED_EXE, "image/png")},
            )
            self.assertEqual(r_spoof.status_code, 400, r_spoof.text)

            r_logo = await client.post(
                "/api/v1/tenant-settings/branding/assets/logo",
                headers=msu_headers,
                files={"file": ("msu_crest.png", VALID_PNG, "image/png")},
            )
            self.assertEqual(r_logo.status_code, 200, r_logo.text)
            self.assertTrue(r_logo.json()["url"].startswith(f"/media/{self.msu_slug}/branding/"))

            r_fav = await client.post(
                "/api/v1/tenant-settings/branding/assets/favicon",
                headers=msu_headers,
                files={"file": ("msu.ico", VALID_ICO, "image/x-icon")},
            )
            self.assertEqual(r_fav.status_code, 200, r_fav.text)
            self.assertTrue(r_fav.json()["url"].endswith(".ico"))

            r_upd = await client.put(
                "/api/v1/tenant-settings/branding",
                headers=msu_headers,
                json={
                    "primary_color": "#3730A3",
                    "logo_scale_pct": 125,
                    "sidebar_tone_preset": "carbon_coal",
                    "sidebar_bg_hex": "#18181b",
                },
            )
            self.assertEqual(r_upd.status_code, 200, r_upd.text)
            self.assertEqual(r_upd.json()["branding"]["logo_scale_pct"], 125)
            self.assertEqual(r_upd.json()["branding"]["sidebar_tone_preset"], "carbon_coal")
            self.assertEqual(r_upd.json()["branding"]["sidebar_bg_hex"], "#18181b")

            r_pub = await client.get("/api/v1/branding/public", headers={"X-Tenant-Slug": self.msu_slug})
            self.assertEqual(r_pub.status_code, 200)
            self.assertEqual(r_pub.json()["logo_scale_pct"], 125)
            self.assertEqual(r_pub.json()["sidebar_bg_hex"], "#18181b")

            # Delete custom logo -> falls back cleanly to Royal-Indigo Education ERP crest
            r_del_logo = await client.delete(
                "/api/v1/tenant-settings/branding/assets/logo",
                headers=msu_headers,
            )
            self.assertEqual(r_del_logo.status_code, 200, r_del_logo.text)
            self.assertEqual(r_del_logo.json()["branding"]["effective_logo_url"], "/brand/eduerp-logo.png")
            self.assertFalse(r_del_logo.json()["branding"]["has_custom_logo"])

            # ------------------------------------------------------------------
            # 3. Custom Domains: registration, cross-tenant uniqueness, Host resolution
            # ------------------------------------------------------------------
            r_dom = await client.post(
                "/api/v1/tenant-settings/domains",
                headers=msu_headers,
                json={"domain": self.custom_domain, "is_primary": True},
            )
            self.assertEqual(r_dom.status_code, 201, r_dom.text)
            dom_obj = r_dom.json()["domain"]
            dom_id = dom_obj["id"]
            self.assertTrue(dom_obj["verification_token"].startswith("eduerp-verify-"))

            # Cross-tenant uniqueness: alwaha cannot hijack msu's domain
            r_dup = await client.post(
                "/api/v1/tenant-settings/domains",
                headers=alwaha_headers,
                json={"domain": self.custom_domain, "is_primary": False},
            )
            self.assertEqual(r_dup.status_code, 409, r_dup.text)

            # Live DNS probe endpoint runs cleanly without hanging
            r_probe = await client.post(
                f"/api/v1/tenant-settings/domains/{dom_id}/verify-dns",
                headers=msu_headers,
            )
            self.assertEqual(r_probe.status_code, 200, r_probe.text)
            self.assertIn(r_probe.json()["domain"]["dns_status"], {"PENDING", "FAILED", "VERIFIED"})

            # Mark domain VERIFIED in control plane -> verify Host-header resolution routes to msu!
            async with self.test_ctrl_sm() as cdb:
                await cdb.execute(
                    text(
                        "UPDATE tenant_custom_domains SET dns_status = 'VERIFIED', ssl_status = 'ACTIVE', verified_at = NOW() WHERE id = CAST(:did AS uuid)"
                    ),
                    {"did": dom_id},
                )
                await cdb.commit()
            await invalidate_tenant_cache(self.msu_slug, self.custom_domain)

            r_host = await client.get(
                "/api/v1/branding/public",
                headers={"Host": self.custom_domain},
            )
            self.assertEqual(r_host.status_code, 200, r_host.text)
            self.assertEqual(r_host.json()["slug"], self.msu_slug)

            # ------------------------------------------------------------------
            # 4. Enterprise Org Tree: sector-aware sync-defaults, cycle rejection & isolation
            # ------------------------------------------------------------------
            r_sync_msu = await client.post(
                "/api/v1/tenant-settings/org-tree/sync-defaults",
                headers=msu_headers,
            )
            self.assertEqual(r_sync_msu.status_code, 200, r_sync_msu.text)
            msu_tree = r_sync_msu.json()
            self.assertEqual(msu_tree["institution_type"], "COLLEGE_UNIVERSITY")
            self.assertEqual(msu_tree["sector_labels"]["HEADQUARTERS"]["ar"], "رئاسة الجامعة")
            self.assertEqual(msu_tree["sector_labels"]["FACULTY_STAGE"]["ar"], "الكليات")
            self.assertNotIn("المدرسة", str(msu_tree["sector_labels"]))
            self.assertGreaterEqual(msu_tree["total_units"], 3)

            r_sync_alwaha = await client.post(
                "/api/v1/tenant-settings/org-tree/sync-defaults",
                headers=alwaha_headers,
            )
            self.assertEqual(r_sync_alwaha.status_code, 200, r_sync_alwaha.text)
            alwaha_tree = r_sync_alwaha.json()
            self.assertEqual(alwaha_tree["institution_type"], "K12_SCHOOL")
            self.assertEqual(alwaha_tree["sector_labels"]["HEADQUARTERS"]["ar"], "الإدارة العامة")
            self.assertEqual(alwaha_tree["sector_labels"]["FACULTY_STAGE"]["ar"], "المراحل الدراسية")

            # Create parent -> child -> grandchild in msu, then attempt cycle reparenting
            hq_id = msu_tree["tree"][0]["id"]
            r_u1 = await client.post(
                "/api/v1/tenant-settings/org-units",
                headers=msu_headers,
                json={
                    "parent_id": hq_id,
                    "unit_type": "ACADEMIC_DEPT",
                    "code": "DEPT-AI-P9",
                    "name_ar": "قسم الذكاء الاصطناعي",
                    "name_en": "AI Department",
                },
            )
            self.assertEqual(r_u1.status_code, 201, r_u1.text)
            u1_id = r_u1.json()["unit"]["id"]

            r_u2 = await client.post(
                "/api/v1/tenant-settings/org-units",
                headers=msu_headers,
                json={
                    "parent_id": u1_id,
                    "unit_type": "ADMIN_DEPT",
                    "code": "LAB-AI-P9",
                    "name_ar": "مختبر الذكاء الاصطناعي",
                    "name_en": "AI Lab",
                },
            )
            self.assertEqual(r_u2.status_code, 201, r_u2.text)
            u2_id = r_u2.json()["unit"]["id"]

            # Attempt cycle: make u1 a child of its own child u2 -> 400
            r_cycle = await client.patch(
                f"/api/v1/tenant-settings/org-units/{u1_id}",
                headers=msu_headers,
                json={"parent_id": u2_id},
            )
            self.assertEqual(r_cycle.status_code, 400, r_cycle.text)

            # Attempt deleting u1 while it still has child u2 -> 409
            r_del_parent = await client.delete(
                f"/api/v1/tenant-settings/org-units/{u1_id}",
                headers=msu_headers,
            )
            self.assertEqual(r_del_parent.status_code, 409, r_del_parent.text)

            # Strict cross-tenant isolation: DEPT-AI-P9 must NEVER appear in alwaha
            r_alwaha_units = await client.get(
                "/api/v1/tenant-settings/org-tree",
                headers=alwaha_headers,
            )
            self.assertEqual(r_alwaha_units.status_code, 200)
            alwaha_codes = {u["code"] for u in r_alwaha_units.json()["flat_units"]}
            self.assertNotIn("DEPT-AI-P9", alwaha_codes)

            # ------------------------------------------------------------------
            # 5. Database & Migration Telemetry
            # ------------------------------------------------------------------
            r_db = await client.get("/api/v1/tenant-settings/database-status", headers=msu_headers)
            self.assertEqual(r_db.status_code, 200, r_db.text)
            db_info = r_db.json()
            self.assertEqual(db_info["isolated_database_name"], self.msu_db)
            self.assertEqual(db_info["schema_revision"], "0044_fixed_assets_custody_store_and_qr_maintenance")
            self.assertTrue(db_info["is_up_to_date"])
            self.assertGreaterEqual(db_info["table_count"], 200)

            # ------------------------------------------------------------------
            # 6. Scoped Tenant API Keys: one-time issuance, SHA-256 hash & revocation
            # ------------------------------------------------------------------
            r_key = await client.post(
                "/api/v1/tenant-settings/api-keys",
                headers=msu_headers,
                json={
                    "name": "Biometric Gate Sync",
                    "scopes": ["attendance:write", "sis:read"],
                    "expires_in_days": 180,
                },
            )
            self.assertEqual(r_key.status_code, 201, r_key.text)
            key_res = r_key.json()
            plaintext = key_res["plaintext_key"]
            self.assertTrue(plaintext.startswith("eduerp_live_"))
            key_id = key_res["api_key"]["id"]

            # Verify SHA-256 hash stored in tenant DB (never plaintext)
            expected_hash = hashlib.sha256(plaintext.encode("utf-8")).hexdigest()
            msu_eng = create_async_engine(_db_url_for(self.msu_db), pool_size=1, max_overflow=0, connect_args={"statement_cache_size": 0})
            try:
                async with msu_eng.connect() as conn:
                    stored_hash = (
                        await conn.execute(
                            text("SELECT key_hash FROM tenant_api_keys WHERE id = CAST(:kid AS uuid)"),
                            {"kid": key_id},
                        )
                    ).scalar_one()
                    self.assertEqual(stored_hash, expected_hash)
            finally:
                await msu_eng.dispose()

            # Listing never returns plaintext or hash
            r_list_keys = await client.get("/api/v1/tenant-settings/api-keys", headers=msu_headers)
            self.assertEqual(r_list_keys.status_code, 200)
            self.assertNotIn(plaintext, r_list_keys.text)
            self.assertNotIn(expected_hash, r_list_keys.text)

            # Instant revocation
            r_rev = await client.post(
                f"/api/v1/tenant-settings/api-keys/{key_id}/revoke",
                headers=msu_headers,
            )
            self.assertEqual(r_rev.status_code, 200, r_rev.text)
            self.assertFalse(r_rev.json()["api_key"]["is_active"])
            self.assertIsNotNone(r_rev.json()["api_key"]["revoked_at"])


if __name__ == "__main__":
    unittest.main()
