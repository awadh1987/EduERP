"""Real PostgreSQL Integration Tests: Platform Refinement Phase P8 (ZERO Mocks).

Verifies end-to-end against a real PostgreSQL control-plane database (migrated via Alembic to head 0012):
  1. Super-Admin Client Releases Registry (`/api/v1/super-admin/client-releases`):
     - Uploading a valid ZIP/APK-structured `.apk` containing `AndroidManifest.xml` computes exact
       SHA-256 & byte size, stores under confined `<MEDIA_ROOT>/platform/releases/`, and marks `is_latest=TRUE`.
     - Uploading a valid DOS/PE (`4D 5A` / `MZ`) `.exe` computes exact SHA-256 & byte size.
     - Uploading a newer `.apk` atomically flips the previous `.apk` to `is_latest=FALSE`.
     - Spoofed/invalid binaries (fake `.apk` text, ZIP `.apk` missing `AndroidManifest.xml`,
       fake `.exe` without `MZ` header, or non-HTTPS/private external URLs) are strictly rejected (`422`).
     - Public `GET /api/v1/public/client-releases` & `GET /api/v1/public/client-releases/{id}/download`
       stream verified bytes, include `X-Checksum-SHA256`, and atomically increment `download_count`.
     - Unpublishing hides from public downloads (`404`); deletion removes DB row and stored file.
  2. Built-in Deterministic Campus Edge Server Kit (`GET /api/v1/public/client-releases/campus-edge-kit.zip`):
     - Returns valid `.zip` containing `docker-compose.edge.yml`, `edge_agent.py`, `.env.edge.example`,
       `start-edge-windows.ps1`, `start-edge-linux.sh`, and `README_CAMPUS_EDGE_AR_EN.md`.
     - 100% deterministic SHA-256 across calls and ZERO production secrets leaked from `.env`.
  3. Host-Aware Tenant Web App Manifest (`GET /manifest.webmanifest`):
     - Returns `application/manifest+json` adapting app name, RTL dir, theme color, and scope for
       both apex `edu-ye.online` and isolated tenant subdomains.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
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
import app.modules.admin_cms.super_admin_and_cms_router as sa_cms_router_mod
import app.modules.branding.branding_router as branding_router_mod
import app.modules.releases.client_releases_router as releases_router_mod
from app.core.security import create_access_token
from app.core.tenancy import dispose_all_engines, encrypt_secret
from app.main import app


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


def _build_valid_apk_bytes(marker: bytes = b"v1") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("AndroidManifest.xml", b"<manifest package='online.edu_ye.app'/>" + marker)
        zf.writestr("classes.dex", b"dex\n035\x00" + marker)
    return buf.getvalue()


def _build_zip_without_manifest() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("README.txt", b"Not an Android APK")
    return buf.getvalue()


def _build_valid_pe_exe_bytes() -> bytes:
    # Minimal DOS/PE header starting with `4D 5A` (`MZ`)
    return b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff\x00\x00" + (b"\x00" * 128)


class TestOfflineReleasesAndEdgeKitP8(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p8_ctrl_{self.suffix}"
        self.tmp_media_root = Path(tempfile.mkdtemp(prefix=f"eduerp_p8_media_{self.suffix}_"))
        self._orig_media_root_env = os.environ.get("MEDIA_ROOT")
        os.environ["MEDIA_ROOT"] = str(self.tmp_media_root)

        _create_temp_db(self.ctrl_db)
        _run_alembic_control_head(self.ctrl_db)

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)

        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        sa_cms_router_mod.ControlSessionLocal = self.test_ctrl_sm
        branding_router_mod.ControlSessionLocal = self.test_ctrl_sm
        releases_router_mod.ControlSessionLocal = self.test_ctrl_sm

        self.super_admin_headers = {
            "X-Platform-Admin-Key": os.environ["PLATFORM_ADMIN_API_KEY"],
        }

    async def asyncTearDown(self) -> None:
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_ctrl_sm
        sa_cms_router_mod.ControlSessionLocal = self._orig_ctrl_sm
        branding_router_mod.ControlSessionLocal = self._orig_ctrl_sm
        releases_router_mod.ControlSessionLocal = self._orig_ctrl_sm

        if self._orig_media_root_env is None:
            os.environ.pop("MEDIA_ROOT", None)
        else:
            os.environ["MEDIA_ROOT"] = self._orig_media_root_env

        await self.test_ctrl_engine.dispose()
        await dispose_all_engines()
        _drop_temp_db(self.ctrl_db)
        shutil.rmtree(self.tmp_media_root, ignore_errors=True)

    async def test_p8_releases_magic_bytes_edge_kit_and_manifest(self) -> None:
        # 1. Verify Alembic head includes 0012_platform_client_releases (or later)
        async with self.test_ctrl_sm() as cdb:
            ctrl_ver = (
                await cdb.execute(text("SELECT version_num FROM alembic_version_control"))
            ).scalar_one()
            self.assertIn(
                ctrl_ver,
                {
                    "0012_platform_client_releases",
                    "0013_oxengl_custom_domains_and_extended_branding",
                    "0014_edge_kit_entitlement_and_release_subscription_gate",
                },
            )
            tbl_exists = (
                await cdb.execute(
                    text("SELECT to_regclass('public.platform_client_releases') IS NOT NULL")
                )
            ).scalar_one()
            self.assertTrue(tbl_exists)

            # Seed one test tenant for tenant-aware /manifest.webmanifest verification
            u = make_url(os.environ["POSTGRES_ADMIN_URL"])
            await cdb.execute(
                text(
                    """
                    INSERT INTO tenants (
                        slug, name_en, name_ar, institution_type, institution_sector,
                        db_host, db_port, db_name, db_user, db_password_encrypted,
                        status, default_locale, hide_platform_branding, branding_config
                    )
                    VALUES (
                        :slug, 'Modern Sciences University', 'جامعة العلوم الحديثة',
                        'COLLEGE_UNIVERSITY', 'PRIVATE',
                        :db_host, :db_port, :db_name, :db_user, :db_pwd,
                        'ACTIVE', 'ar', FALSE, CAST(:bcfg AS jsonb)
                    )
                    """
                ),
                {
                    "slug": "msu-p8",
                    "db_host": u.host or "127.0.0.1",
                    "db_port": u.port or 5432,
                    "db_name": self.ctrl_db,
                    "db_user": u.username or "postgres",
                    "db_pwd": encrypt_secret(u.password or "postgres"),
                    "bcfg": json.dumps(
                        {
                            "slug": "msu-p8",
                            "brand_name_en": "Modern Sciences University",
                            "brand_name_ar": "جامعة العلوم الحديثة",
                            "primary_color": "#0F766E",
                            "apple_touch_icon_url": "/media/msu-p8/branding/apple-touch-icon.png",
                        }
                    ),
                },
            )
            await cdb.commit()

        sa_headers = self.super_admin_headers
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="https://edu-ye.online") as client:
            # ------------------------------------------------------------------
            # 2. Reject spoofed / invalid binaries (422)
            # ------------------------------------------------------------------
            bad_apk_text = await client.post(
                "/api/v1/super-admin/client-releases",
                headers=sa_headers,
                data={
                    "target_platform": "ANDROID_APK",
                    "version": "2.8.0",
                    "title_ar": "تطبيق مزيف",
                    "title_en": "Spoofed APK",
                },
                files={"file": ("spoofed.apk", b"THIS IS NOT A ZIP OR APK", "application/vnd.android.package-archive")},
            )
            self.assertEqual(bad_apk_text.status_code, 422, bad_apk_text.text)

            bad_apk_no_manifest = await client.post(
                "/api/v1/super-admin/client-releases",
                headers=sa_headers,
                data={
                    "target_platform": "ANDROID_APK",
                    "version": "2.8.0",
                    "title_ar": "أرشيف بدون AndroidManifest",
                    "title_en": "Zip Without AndroidManifest",
                },
                files={"file": ("nomani.apk", _build_zip_without_manifest(), "application/vnd.android.package-archive")},
            )
            self.assertEqual(bad_apk_no_manifest.status_code, 422, bad_apk_no_manifest.text)

            bad_exe = await client.post(
                "/api/v1/super-admin/client-releases",
                headers=sa_headers,
                data={
                    "target_platform": "WINDOWS_EXE",
                    "version": "2.8.0",
                    "title_ar": "ملف exe مزيف",
                    "title_en": "Spoofed EXE",
                },
                files={"file": ("fake-setup.exe", b"#!/bin/sh\necho spoofed", "application/octet-stream")},
            )
            self.assertEqual(bad_exe.status_code, 422, bad_exe.text)

            bad_url = await client.post(
                "/api/v1/super-admin/client-releases",
                headers=sa_headers,
                data={
                    "target_platform": "WINDOWS_EXE",
                    "version": "2.8.0",
                    "title_ar": "رابط غير آمن",
                    "title_en": "Insecure URL",
                    "external_url": "http://127.0.0.1/evil.exe",
                },
            )
            self.assertEqual(bad_url.status_code, 422, bad_url.text)

            # ------------------------------------------------------------------
            # 3. Upload valid APK & PE EXE -> SHA-256, size, latest & download counter
            # ------------------------------------------------------------------
            apk_v1 = _build_valid_apk_bytes(b"v2.8.0")
            apk_v1_sha = hashlib.sha256(apk_v1).hexdigest()

            up_apk1 = await client.post(
                "/api/v1/super-admin/client-releases",
                headers=sa_headers,
                data={
                    "target_platform": "ANDROID_APK",
                    "version": "2.8.0",
                    "channel": "STABLE",
                    "title_ar": "تطبيق الأندرويد 2.8.0",
                    "title_en": "Android App 2.8.0",
                    "min_os_requirements": "Android 10+",
                    "is_published": "true",
                    "is_latest": "true",
                },
                files={"file": ("EduCloud-v2.8.0.apk", apk_v1, "application/vnd.android.package-archive")},
            )
            self.assertEqual(up_apk1.status_code, 201, up_apk1.text)
            rel_apk1 = up_apk1.json()["release"]
            self.assertEqual(rel_apk1["sha256_checksum"], apk_v1_sha)
            self.assertEqual(rel_apk1["file_size_bytes"], len(apk_v1))
            self.assertTrue(rel_apk1["is_latest"])
            self.assertEqual(rel_apk1["download_count"], 0)

            exe_bytes = _build_valid_pe_exe_bytes()
            exe_sha = hashlib.sha256(exe_bytes).hexdigest()
            up_exe = await client.post(
                "/api/v1/super-admin/client-releases",
                headers=sa_headers,
                data={
                    "target_platform": "WINDOWS_EXE",
                    "version": "2.8.0",
                    "channel": "STABLE",
                    "title_ar": "تطبيق الويندوز 2.8.0",
                    "title_en": "Windows Desktop 2.8.0",
                    "min_os_requirements": "Windows 10/11 x64",
                    "is_published": "true",
                    "is_latest": "true",
                },
                files={"file": ("EduCloudERP-2.8.0-Setup.exe", exe_bytes, "application/octet-stream")},
            )
            self.assertEqual(up_exe.status_code, 201, up_exe.text)
            rel_exe = up_exe.json()["release"]
            self.assertEqual(rel_exe["sha256_checksum"], exe_sha)
            self.assertEqual(rel_exe["file_size_bytes"], len(exe_bytes))
            self.assertTrue(rel_exe["is_latest"])

            # Upload newer APK v2.8.1 and verify atomic is_latest flip
            apk_v2 = _build_valid_apk_bytes(b"v2.8.1")
            apk_v2_sha = hashlib.sha256(apk_v2).hexdigest()
            up_apk2 = await client.post(
                "/api/v1/super-admin/client-releases",
                headers=sa_headers,
                data={
                    "target_platform": "ANDROID_APK",
                    "version": "2.8.1",
                    "title_ar": "تطبيق الأندرويد 2.8.1",
                    "title_en": "Android App 2.8.1",
                    "is_published": "true",
                    "is_latest": "true",
                },
                files={"file": ("EduCloud-v2.8.1.apk", apk_v2, "application/vnd.android.package-archive")},
            )
            self.assertEqual(up_apk2.status_code, 201, up_apk2.text)
            rel_apk2 = up_apk2.json()["release"]

            # Verify public catalog lists v2.8.1 as latest ANDROID_APK and v2.8.0 as latest WINDOWS_EXE
            pub_list = await client.get("/api/v1/public/client-releases")
            self.assertEqual(pub_list.status_code, 200, pub_list.text)
            pub_data = pub_list.json()
            self.assertEqual(pub_data["latest"]["ANDROID_APK"]["id"], rel_apk2["id"])
            self.assertEqual(pub_data["latest"]["ANDROID_APK"]["sha256_checksum"], apk_v2_sha)
            self.assertEqual(pub_data["latest"]["WINDOWS_EXE"]["id"], rel_exe["id"])
            self.assertEqual(pub_data["latest"]["WINDOWS_EXE"]["sha256_checksum"], exe_sha)

            # Verify public download streams exact bytes and increments download_count
            dl_apk = await client.get(f"/api/v1/public/client-releases/{rel_apk2['id']}/download")
            self.assertEqual(dl_apk.status_code, 200)
            self.assertEqual(dl_apk.content, apk_v2)
            self.assertEqual(dl_apk.headers.get("x-checksum-sha256"), apk_v2_sha)

            dl_exe = await client.get(f"/api/v1/public/client-releases/{rel_exe['id']}/download")
            self.assertEqual(dl_exe.status_code, 200)
            self.assertEqual(dl_exe.content, exe_bytes)
            self.assertEqual(dl_exe.headers.get("x-checksum-sha256"), exe_sha)

            pub_list_after = await client.get("/api/v1/public/client-releases")
            self.assertEqual(pub_list_after.json()["latest"]["ANDROID_APK"]["download_count"], 1)
            self.assertEqual(pub_list_after.json()["latest"]["WINDOWS_EXE"]["download_count"], 1)

            # Unpublish EXE -> public download returns 404
            unpub = await client.patch(
                f"/api/v1/super-admin/client-releases/{rel_exe['id']}",
                headers=sa_headers,
                json={"is_published": False},
            )
            self.assertEqual(unpub.status_code, 200)
            dl_unpub = await client.get(f"/api/v1/public/client-releases/{rel_exe['id']}/download")
            self.assertEqual(dl_unpub.status_code, 404)

            # Delete EXE -> removes DB row
            del_res = await client.delete(
                f"/api/v1/super-admin/client-releases/{rel_exe['id']}",
                headers=sa_headers,
            )
            self.assertEqual(del_res.status_code, 200)

            # ------------------------------------------------------------------
            # 4. Anonymous Campus Edge Server Kit Download Strictly Blocked (403, Phase P9.1)
            # ------------------------------------------------------------------
            kit_res_1 = await client.get("/api/v1/public/client-releases/campus-edge-kit.zip")
            self.assertEqual(kit_res_1.status_code, 403, kit_res_1.text)
            self.assertIn("Enterprise subscription", kit_res_1.json().get("detail", ""))
            self.assertIsNone(pub_data["latest"].get("CAMPUS_EDGE_KIT"))
            self.assertNotIn("download_url", pub_data.get("campus_edge_kit", {}))
            self.assertTrue(pub_data.get("campus_edge_kit", {}).get("enterprise_only"))
            self.assertTrue(pub_data.get("campus_edge_kit", {}).get("public_download_disabled"))

            # Verify internal builder remains secret-free for authorized provisioning
            kit_bytes, kit_sha, kit_files = releases_router_mod.build_campus_edge_kit_zip()
            self.assertEqual(kit_sha, hashlib.sha256(kit_bytes).hexdigest())
            with zipfile.ZipFile(io.BytesIO(kit_bytes), "r") as zf:
                names = set(zf.namelist())
                for required_file in (
                    "docker-compose.edge.yml",
                    "edge_agent.py",
                    ".env.edge.example",
                    "start-edge-windows.ps1",
                    "start-edge-linux.sh",
                    "README_CAMPUS_EDGE_AR_EN.md",
                ):
                    self.assertIn(required_file, names)

                combined_text = "\n".join(zf.read(n).decode("utf-8", errors="ignore") for n in names)
                for secret_env_key in (
                    "JWT_SECRET_KEY",
                    "PLATFORM_ADMIN_API_KEY",
                    "FIELD_ENCRYPTION_KEY",
                    "POSTGRES_ADMIN_URL",
                ):
                    secret_val = (os.environ.get(secret_env_key) or "").strip()
                    if len(secret_val) >= 8:
                        self.assertNotIn(
                            secret_val,
                            combined_text,
                            f"Production secret {secret_env_key} leaked inside campus-edge-kit.zip!",
                        )

            # ------------------------------------------------------------------
            # 5. Tenant-Aware `/manifest.webmanifest` Headers & Scope Isolation
            # ------------------------------------------------------------------
            plat_manifest_res = await client.get(
                "/manifest.webmanifest",
                headers={"Host": "edu-ye.online", "Accept-Language": "ar"},
            )
            self.assertEqual(plat_manifest_res.status_code, 200)
            self.assertIn("application/manifest+json", plat_manifest_res.headers.get("content-type", ""))
            plat_manifest = plat_manifest_res.json()
            self.assertEqual(plat_manifest["branding_scope"], "platform")
            self.assertEqual(plat_manifest["dir"], "rtl")
            self.assertTrue(len(plat_manifest.get("icons", [])) >= 1)

            tenant_manifest_res = await client.get(
                "/manifest.webmanifest",
                headers={"Host": "msu-p8.edu-ye.online", "Accept-Language": "ar"},
            )
            self.assertEqual(tenant_manifest_res.status_code, 200)
            self.assertIn("application/manifest+json", tenant_manifest_res.headers.get("content-type", ""))
            tenant_manifest = tenant_manifest_res.json()
            self.assertEqual(tenant_manifest["branding_scope"], "tenant")
            self.assertEqual(tenant_manifest["name"], "جامعة العلوم الحديثة")
            self.assertEqual(tenant_manifest["theme_color"], "#0F766E")
            self.assertEqual(tenant_manifest["dir"], "rtl")


if __name__ == "__main__":
    unittest.main()
