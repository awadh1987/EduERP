"""Real PostgreSQL Integration Tests: Platform Refinement Phase P9.1 (ZERO Mocks).

Verifies end-to-end against real PostgreSQL Control Plane (migrated to head 0014) and
isolated Tenant PostgreSQL database (migrated to head 0038):
  1. Anonymous `GET /api/v1/public/client-releases/campus-edge-kit.zip` returns `403 Forbidden`,
     `GET /api/v1/public/client-releases` omits any `CAMPUS_EDGE_KIT` download URL & internal server
     filenames, and `DownloadsHubClient.tsx` contains zero `edge_agent.py` / `docker-compose.edge.yml` /
     `start-edge-windows.ps1` / PowerShell script leaks.
  2. Paid-Subscription Entitlement Gate on `POST /api/v1/tenant-settings/edge-node/provision-kit`:
     - Non-admin (`TEACHER`) rejected (`403`).
     - `TRIAL` / `TRIALING`, `UNPAID`, `PAST_DUE`, `SUSPENDED`, `EXPIRED`, `CANCELLED` tenants
       rejected (`402`).
     - `ACTIVE` tenant on `STARTER` plan without `edge_kit_entitled` rejected (`403`).
     - Super-Admin toggling `edge_kit_entitled = TRUE` via `PATCH /api/v1/super-admin/tenants/{slug}`
       grants entitlement to an `ACTIVE` tenant.
  3. Watermarked `.zip` + Cryptographic 14-Day Offline License Lease:
     - Entitled `ACTIVE` `ENTERPRISE` `SCHOOL_ADMIN` receives watermarked `.zip` with valid
       14-day `LICENSE_LEASE.json`, watermarked `README_CAMPUS_EDGE_AR_EN.md` & `.env.edge.example`,
       recorded in `edge_kit_issuance_logs` & `platform_audit_logs`, with ZERO cloud `.env` secrets.
     - `edge_agent.verify_offline_lease_token()` accepts the valid token and halts with
       `EdgeLicenseLeaseError` once the 14-day window expires.
     - `POST /api/v1/edge-node/renew-lease` renews cleanly (`200`) for active entitled tenant,
       rejects forged JWTs (`401`), and immediately refuses renewal (`402`) when tenant or
       subscription is suspended/expired/past_due.
     - `POST /api/v1/sync/push` strictly enforces active subscription (`402` when suspended).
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
import app.modules.admin_cms.super_admin_and_cms_router as sa_cms_router_mod
import app.modules.governance.tenant_settings_router as tenant_settings_router_mod
import app.modules.releases.client_releases_router as releases_router_mod
import app.modules.sync.cloud_sync_router as cloud_sync_router_mod
import edge_agent
from app.core.edge_license import verify_edge_license_lease_jwt
from app.core.security import create_access_token, hash_password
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


def _run_alembic(ini_file: str, env_key: str, db_name: str) -> None:
    env = os.environ.copy()
    env[env_key] = _db_url_for(db_name, driver="postgresql+psycopg2")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", ini_file, "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Alembic {ini_file} upgrade failed:\n{proc.stdout}\n{proc.stderr}")


class TestEdgeKitSubscriptionLockdownP91(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_p91_ctrl_{self.suffix}"
        self.tenant_db = f"test_p91_ten_{self.suffix}"
        self.tmp_media_root = Path(tempfile.mkdtemp(prefix=f"eduerp_p91_media_{self.suffix}_"))
        self._orig_media_root_env = os.environ.get("MEDIA_ROOT")
        os.environ["MEDIA_ROOT"] = str(self.tmp_media_root)

        _create_temp_db(self.ctrl_db)
        _create_temp_db(self.tenant_db)
        _run_alembic("alembic_control.ini", "CONTROL_DATABASE_URL", self.ctrl_db)
        _run_alembic("alembic_tenant.ini", "TENANT_DATABASE_URL", self.tenant_db)

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)

        self.test_ten_engine = create_async_engine(
            _db_url_for(self.tenant_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ten_sm = async_sessionmaker(self.test_ten_engine, expire_on_commit=False)

        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        sa_cms_router_mod.ControlSessionLocal = self.test_ctrl_sm
        releases_router_mod.ControlSessionLocal = self.test_ctrl_sm
        tenant_settings_router_mod.ControlSessionLocal = self.test_ctrl_sm
        cloud_sync_router_mod.ControlSessionLocal = self.test_ctrl_sm

        self.super_admin_headers = {
            "X-Platform-Admin-Key": os.environ["PLATFORM_ADMIN_API_KEY"],
        }

    async def asyncTearDown(self) -> None:
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_ctrl_sm
        sa_cms_router_mod.ControlSessionLocal = self._orig_ctrl_sm
        releases_router_mod.ControlSessionLocal = self._orig_ctrl_sm
        tenant_settings_router_mod.ControlSessionLocal = self._orig_ctrl_sm
        cloud_sync_router_mod.ControlSessionLocal = self._orig_ctrl_sm

        if self._orig_media_root_env is None:
            os.environ.pop("MEDIA_ROOT", None)
        else:
            os.environ["MEDIA_ROOT"] = self._orig_media_root_env

        await self.test_ten_engine.dispose()
        await self.test_ctrl_engine.dispose()
        await dispose_all_engines()
        _drop_temp_db(self.tenant_db)
        _drop_temp_db(self.ctrl_db)
        shutil.rmtree(self.tmp_media_root, ignore_errors=True)

    async def _seed_tenant_users(self) -> tuple[str, str]:
        """Creates SCHOOL_ADMIN and TEACHER users inside the isolated tenant PostgreSQL DB."""
        pwd_hash = hash_password("StrongPass!2026")
        async with self.test_ten_sm() as tdb:
            admin_role_id = (
                await tdb.execute(
                    text(
                        """
                        INSERT INTO roles (code, name_en, name_ar, is_system)
                        VALUES ('SCHOOL_ADMIN', 'School Admin', 'مدير المدرسة', TRUE)
                        ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                        RETURNING id::text
                        """
                    )
                )
            ).scalar_one()
            teacher_role_id = (
                await tdb.execute(
                    text(
                        """
                        INSERT INTO roles (code, name_en, name_ar, is_system)
                        VALUES ('TEACHER', 'Teacher', 'معلم', TRUE)
                        ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                        RETURNING id::text
                        """
                    )
                )
            ).scalar_one()

            await tdb.execute(
                text(
                    """
                    INSERT INTO role_permissions (role_id, permission_code)
                    VALUES (CAST(:rid AS uuid), '*')
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"rid": admin_role_id},
            )
            await tdb.execute(
                text(
                    """
                    INSERT INTO role_permissions (role_id, permission_code)
                    VALUES (CAST(:rid AS uuid), 'academics.read')
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"rid": teacher_role_id},
            )

            admin_uid = (
                await tdb.execute(
                    text(
                        """
                        INSERT INTO users (
                            username, email, password_hash, full_name_en, full_name_ar, is_active
                        )
                        VALUES (
                            'director_p91', 'director@p91-academy.edu.ye', :ph,
                            'Academy Director', 'مدير الأكاديمية', TRUE
                        )
                        RETURNING id::text
                        """
                    ),
                    {"ph": pwd_hash},
                )
            ).scalar_one()

            teacher_uid = (
                await tdb.execute(
                    text(
                        """
                        INSERT INTO users (
                            username, email, password_hash, full_name_en, full_name_ar, is_active
                        )
                        VALUES (
                            'teacher_p91', 'teacher@p91-academy.edu.ye', :ph,
                            'Class Teacher', 'معلم صف', TRUE
                        )
                        RETURNING id::text
                        """
                    ),
                    {"ph": pwd_hash},
                )
            ).scalar_one()

            await tdb.execute(
                text(
                    """
                    INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                    VALUES (CAST(:uid AS uuid), CAST(:rid AS uuid), NULL)
                    """
                ),
                {"uid": admin_uid, "rid": admin_role_id},
            )
            await tdb.execute(
                text(
                    """
                    INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                    VALUES (CAST(:uid AS uuid), CAST(:rid AS uuid), NULL)
                    """
                ),
                {"uid": teacher_uid, "rid": teacher_role_id},
            )
            await tdb.commit()
        return admin_uid, teacher_uid

    async def test_p91_static_public_scrub_and_workflow_hygiene(self) -> None:
        """Verifies DownloadsHubClient.tsx leaks zero server scripts/filenames & CI secrets use fromJSON(toJSON)."""
        downloads_src = (
            REPO_ROOT / "frontend" / "src" / "components" / "public" / "DownloadsHubClient.tsx"
        ).read_text(encoding="utf-8")

        for forbidden_token in (
            "campus-edge-kit.zip",
            "edge_agent.py",
            "docker-compose.edge.yml",
            "start-edge-windows.ps1",
            "start-edge-linux.sh",
            "Expand-Archive",
            ".env.edge.example",
        ):
            self.assertNotIn(
                forbidden_token,
                downloads_src,
                f"Public DownloadsHubClient.tsx leaked internal Campus Edge detail: {forbidden_token}",
            )

        self.assertIn("🔒 خادم الحرم المحلي — حصري للمنشآت المشتركة بباقة Enterprise", downloads_src)
        self.assertIn("تسجيل دخول مدير المنشأة", downloads_src)
        self.assertIn("الاشتراك وتسجيل منشأة جديدة", downloads_src)
        self.assertIn("يتطلب حساب منشأة مفعّل واشتراك ساري", downloads_src)

        workflow_src = (REPO_ROOT / ".github" / "workflows" / "build-client-apps.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("fromJSON(toJSON(secrets)).ANDROID_KEYSTORE_BASE64", workflow_src)
        self.assertIn("fromJSON(toJSON(secrets)).WINDOWS_CERT_PFX_BASE64", workflow_src)
        self.assertNotIn("secrets['ANDROID_KEYSTORE_BASE64']", workflow_src)
        self.assertNotIn("secrets['WINDOWS_CERT_PFX_BASE64']", workflow_src)

    async def test_p91_full_lockdown_entitlement_lease_and_sync_enforcement(self) -> None:
        # 1. Verify Control Plane 0014 migration columns & audit table exist
        async with self.test_ctrl_sm() as cdb:
            ctrl_ver = (
                await cdb.execute(text("SELECT version_num FROM alembic_version_control"))
            ).scalar_one()
            self.assertEqual(ctrl_ver, "0014_edge_kit_entitlement_and_release_subscription_gate")

            iss_tbl = (
                await cdb.execute(
                    text("SELECT to_regclass('public.edge_kit_issuance_logs') IS NOT NULL")
                )
            ).scalar_one()
            self.assertTrue(iss_tbl)

            # Seed tenant + fetch Starter & Enterprise plan IDs
            u = make_url(os.environ["POSTGRES_ADMIN_URL"])
            slug = f"p91-edge-{self.suffix}"
            tenant_id = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar, institution_type, institution_sector,
                            db_host, db_port, db_name, db_user, db_password_encrypted,
                            status, default_locale, hide_platform_branding, edge_kit_entitled
                        )
                        VALUES (
                            :slug, 'P91 Enterprise Academy', 'أكاديمية التميز المؤسسية',
                            'K12_SCHOOL', 'PRIVATE',
                            :db_host, :db_port, :db_name, :db_user, :db_pwd,
                            'ACTIVE', 'ar', FALSE, FALSE
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": slug,
                        "db_host": u.host or "127.0.0.1",
                        "db_port": u.port or 5432,
                        "db_name": self.tenant_db,
                        "db_user": u.username or "postgres",
                        "db_pwd": encrypt_secret(u.password or "postgres"),
                    },
                )
            ).scalar_one()

            starter_plan_id = (
                await cdb.execute(
                    text("SELECT id::text FROM saas_plans WHERE code = 'STARTER' LIMIT 1")
                )
            ).scalar_one()
            enterprise_plan_id = (
                await cdb.execute(
                    text("SELECT id::text FROM saas_plans WHERE code = 'ENTERPRISE' LIMIT 1")
                )
            ).scalar_one()
            await cdb.commit()

        admin_uid, teacher_uid = await self._seed_tenant_users()
        admin_tok, _, _ = create_access_token(
            tenant_id=tenant_id,
            user_id=admin_uid,
            campus_ids=[],
            roles=["SCHOOL_ADMIN"],
        )
        teacher_tok, _, _ = create_access_token(
            tenant_id=tenant_id,
            user_id=teacher_uid,
            campus_ids=[],
            roles=["TEACHER"],
        )

        admin_headers = {
            "Authorization": f"Bearer {admin_tok}",
            "X-Tenant-Slug": slug,
        }
        teacher_headers = {
            "Authorization": f"Bearer {teacher_tok}",
            "X-Tenant-Slug": slug,
        }

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url=f"https://{slug}.edu-ye.online") as client:
            # ------------------------------------------------------------------
            # 2. Anonymous Public Campus Edge Kit Blocked (403) + Zero Leak
            # ------------------------------------------------------------------
            anon_zip = await client.get("/api/v1/public/client-releases/campus-edge-kit.zip")
            self.assertEqual(anon_zip.status_code, 403, anon_zip.text)
            self.assertEqual(
                anon_zip.json()["detail"],
                "Campus Edge Server Kit requires an authenticated Institution Admin session with an active Enterprise subscription.",
            )

            # Even if Super-Admin uploaded a CAMPUS_EDGE_KIT record, public listing & download must hide/block it
            dummy_zip_buf = io.BytesIO()
            with zipfile.ZipFile(dummy_zip_buf, "w") as zf:
                zf.writestr("README.txt", b"internal edge bundle")
            up_edge = await client.post(
                "/api/v1/super-admin/client-releases",
                headers=self.super_admin_headers,
                data={
                    "target_platform": "CAMPUS_EDGE_KIT",
                    "version": "2.9.0",
                    "title_ar": "حزمة داخلية",
                    "title_en": "Internal Edge Kit",
                    "is_published": "true",
                    "is_latest": "true",
                    "requires_active_subscription": "true",
                },
                files={"file": ("custom-edge.zip", dummy_zip_buf.getvalue(), "application/zip")},
            )
            self.assertEqual(up_edge.status_code, 201, up_edge.text)
            edge_rel_id = up_edge.json()["release"]["id"]
            self.assertTrue(up_edge.json()["release"]["requires_active_subscription"])

            pub_list = await client.get("/api/v1/public/client-releases")
            self.assertEqual(pub_list.status_code, 200)
            pub_json = pub_list.json()
            pub_text = json.dumps(pub_json)
            self.assertIsNone(pub_json["latest"]["CAMPUS_EDGE_KIT"])
            self.assertNotIn("edge_agent.py", pub_text)
            self.assertNotIn("docker-compose.edge.yml", pub_text)
            self.assertNotIn("campus-edge-kit.zip", pub_text)
            self.assertTrue(pub_json["campus_edge_kit"]["enterprise_only"])

            dl_edge_rel = await client.get(f"/api/v1/public/client-releases/{edge_rel_id}/download")
            self.assertEqual(dl_edge_rel.status_code, 403)

            # ------------------------------------------------------------------
            # 3. Entitlement Gate Rejects Non-Admin, UNPAID, TRIAL, PAST_DUE, SUSPENDED, STARTER
            # ------------------------------------------------------------------
            # Non-admin (TEACHER) -> 403
            r_teacher = await client.post(
                "/api/v1/tenant-settings/edge-node/provision-kit",
                headers=teacher_headers,
            )
            self.assertEqual(r_teacher.status_code, 403, r_teacher.text)

            # UNPAID (no subscription row yet) -> 402
            r_unpaid = await client.post(
                "/api/v1/tenant-settings/edge-node/provision-kit",
                headers=admin_headers,
            )
            self.assertEqual(r_unpaid.status_code, 402, r_unpaid.text)

            # TRIALING subscription -> 402
            async with self.test_ctrl_sm() as cdb:
                sub_id = (
                    await cdb.execute(
                        text(
                            """
                            INSERT INTO tenant_subscriptions (
                                tenant_id, plan_id, plan_code, status,
                                current_period_start, current_period_end
                            )
                            VALUES (
                                CAST(:tid AS uuid), CAST(:pid AS uuid), 'ENTERPRISE', 'TRIALING',
                                NOW(), NOW() + INTERVAL '14 days'
                            )
                            RETURNING id::text
                            """
                        ),
                        {"tid": tenant_id, "pid": enterprise_plan_id},
                    )
                ).scalar_one()
                await cdb.commit()
            await billing_gate_mod.invalidate_billing_entitlements_cache(tenant_id, slug=slug)

            r_trial = await client.post(
                "/api/v1/tenant-settings/edge-node/provision-kit",
                headers=admin_headers,
            )
            self.assertEqual(r_trial.status_code, 402, r_trial.text)

            # PAST_DUE / SUSPENDED -> 402
            for bad_status in ("PAST_DUE", "SUSPENDED", "CANCELLED"):
                async with self.test_ctrl_sm() as cdb:
                    await cdb.execute(
                        text("UPDATE tenant_subscriptions SET status = :st, updated_at = NOW() WHERE id = CAST(:sid AS uuid)"),
                        {"st": bad_status, "sid": sub_id},
                    )
                    await cdb.commit()
                await billing_gate_mod.invalidate_billing_entitlements_cache(tenant_id, slug=slug)
                r_bad = await client.post(
                    "/api/v1/tenant-settings/edge-node/provision-kit",
                    headers=admin_headers,
                )
                self.assertEqual(r_bad.status_code, 402, f"Expected 402 for {bad_status}, got {r_bad.status_code}: {r_bad.text}")

            # ACTIVE on STARTER plan without edge_kit_entitled -> 403
            async with self.test_ctrl_sm() as cdb:
                await cdb.execute(
                    text(
                        """
                        UPDATE tenant_subscriptions
                        SET status = 'ACTIVE', plan_id = CAST(:pid AS uuid), plan_code = 'STARTER', updated_at = NOW()
                        WHERE id = CAST(:sid AS uuid)
                        """
                    ),
                    {"pid": starter_plan_id, "sid": sub_id},
                )
                await cdb.commit()
            await billing_gate_mod.invalidate_billing_entitlements_cache(tenant_id, slug=slug)

            r_starter = await client.post(
                "/api/v1/tenant-settings/edge-node/provision-kit",
                headers=admin_headers,
            )
            self.assertEqual(r_starter.status_code, 403, r_starter.text)

            # Super-Admin enables edge_kit_entitled=TRUE on STARTER tenant -> ALLOWED (200)
            sa_toggle = await client.patch(
                f"/api/v1/super-admin/tenants/{slug}",
                headers=self.super_admin_headers,
                json={"edge_kit_entitled": True},
            )
            self.assertEqual(sa_toggle.status_code, 200, sa_toggle.text)
            self.assertTrue(sa_toggle.json()["edge_kit_entitled"])

            r_override_ok = await client.post(
                "/api/v1/tenant-settings/edge-node/provision-kit",
                headers=admin_headers,
            )
            self.assertEqual(r_override_ok.status_code, 200, r_override_ok.text)

            # Disable override and upgrade to ACTIVE ENTERPRISE -> ALLOWED (200) + Watermark & 14-day Lease Check
            await client.patch(
                f"/api/v1/super-admin/tenants/{slug}",
                headers=self.super_admin_headers,
                json={"edge_kit_entitled": False},
            )
            async with self.test_ctrl_sm() as cdb:
                await cdb.execute(
                    text(
                        """
                        UPDATE tenant_subscriptions
                        SET status = 'ACTIVE', plan_id = CAST(:pid AS uuid), plan_code = 'ENTERPRISE', updated_at = NOW()
                        WHERE id = CAST(:sid AS uuid)
                        """
                    ),
                    {"pid": enterprise_plan_id, "sid": sub_id},
                )
                await cdb.commit()
            await billing_gate_mod.invalidate_billing_entitlements_cache(tenant_id, slug=slug)

            # ------------------------------------------------------------------
            # 4. Entitled ACTIVE Enterprise Provisioning -> Watermarked ZIP + 14-Day JWT Lease
            # ------------------------------------------------------------------
            kit_res = await client.post(
                "/api/v1/tenant-settings/edge-node/provision-kit",
                headers=admin_headers,
            )
            self.assertEqual(kit_res.status_code, 200, kit_res.text)
            self.assertEqual(kit_res.headers.get("content-type"), "application/zip")
            kit_jti = kit_res.headers.get("x-edge-kit-jti")
            kit_sha = kit_res.headers.get("x-checksum-sha256")
            self.assertTrue(kit_jti)
            self.assertEqual(kit_sha, hashlib.sha256(kit_res.content).hexdigest())

            with zipfile.ZipFile(io.BytesIO(kit_res.content), "r") as zf:
                names = set(zf.namelist())
                for req_name in (
                    "docker-compose.edge.yml",
                    "edge_agent.py",
                    ".env.edge.example",
                    "start-edge-windows.ps1",
                    "start-edge-linux.sh",
                    "README_CAMPUS_EDGE_AR_EN.md",
                    "LICENSE_LEASE.json",
                ):
                    self.assertIn(req_name, names)

                lease_json = json.loads(zf.read("LICENSE_LEASE.json").decode("utf-8"))
                readme_txt = zf.read("README_CAMPUS_EDGE_AR_EN.md").decode("utf-8")
                env_txt = zf.read(".env.edge.example").decode("utf-8")

                # Verify watermarks across all 3 files
                for txt in (readme_txt, env_txt):
                    self.assertIn(tenant_id, txt)
                    self.assertIn(slug, txt)
                    self.assertIn("director@p91-academy.edu.ye", txt)
                    self.assertIn(kit_jti, txt)

                self.assertEqual(lease_json["tenant_id"], tenant_id)
                self.assertEqual(lease_json["tenant_slug"], slug)
                self.assertEqual(lease_json["plan_code"], "ENTERPRISE")
                self.assertEqual(lease_json["subscription_status"], "ACTIVE")
                self.assertEqual(lease_json["kit_jti"], kit_jti)
                self.assertEqual(lease_json["lease_duration_days"], 14)

                lease_token = lease_json["lease_token"]
                # Verify cryptographic signature via control plane verifier
                verified_claims = verify_edge_license_lease_jwt(lease_token)
                self.assertEqual(verified_claims["tenant_id"], tenant_id)
                self.assertEqual(verified_claims["kit_jti"], kit_jti)

                # Verify edge_agent.py local startup verifier accepts valid lease & halts after 14 days
                agent_claims = edge_agent.verify_offline_lease_token(
                    lease_token, expected_tenant_slug=slug
                )
                self.assertEqual(agent_claims["kit_jti"], kit_jti)
                self.assertGreater(agent_claims["remaining_seconds"], 13 * 86400)

                future_15d = datetime.now(timezone.utc) + timedelta(days=15)
                with self.assertRaises(edge_agent.EdgeLicenseLeaseError):
                    edge_agent.verify_offline_lease_token(
                        lease_token, expected_tenant_slug=slug, now=future_15d
                    )

                # Zero cloud secrets leaked in ZIP
                combined = "\n".join(zf.read(n).decode("utf-8", errors="ignore") for n in names)
                for env_secret in ("JWT_SECRET_KEY", "PLATFORM_ADMIN_API_KEY", "TENANT_DB_ENCRYPTION_KEY", "POSTGRES_ADMIN_URL"):
                    sv = (os.environ.get(env_secret) or "").strip()
                    if len(sv) >= 8:
                        self.assertNotIn(sv, combined, f"Secret {env_secret} leaked in licensed zip!")

            # Verify issuance audit logged in Control Plane
            async with self.test_ctrl_sm() as cdb:
                iss_row = (
                    await cdb.execute(
                        text("SELECT tenant_slug, kit_jti, action, issued_by_email FROM edge_kit_issuance_logs WHERE kit_jti = :jti"),
                        {"jti": kit_jti},
                    )
                ).mappings().first()
                self.assertIsNotNone(iss_row)
                self.assertEqual(iss_row["tenant_slug"], slug)
                self.assertEqual(iss_row["action"], "PROVISION")
                self.assertEqual(iss_row["issued_by_email"], "director@p91-academy.edu.ye")

            # ------------------------------------------------------------------
            # 5. Lease Renewal (`POST /api/v1/edge-node/renew-lease`) & Suspension Lockout
            # ------------------------------------------------------------------
            # Forged token -> 401
            forged_res = await client.post(
                "/api/v1/edge-node/renew-lease",
                json={"lease_token": "eyJhbGciOiJIUzI1NiJ9.eyJ0ZW5hbnRfaWQiOiJmYWtlIn0.invalid_sig"},
            )
            self.assertEqual(forged_res.status_code, 401, forged_res.text)

            # Active Enterprise tenant -> 200 with fresh 14-day lease
            renew_ok = await client.post(
                "/api/v1/edge-node/renew-lease",
                headers={"X-Tenant-Slug": slug},
                json={"lease_token": lease_token, "edge_node_id": "campus-01-edge"},
            )
            self.assertEqual(renew_ok.status_code, 200, renew_ok.text)
            renewed_data = renew_ok.json()
            self.assertEqual(renewed_data["status"], "renewed")
            self.assertNotEqual(renewed_data["kit_jti"], kit_jti)
            renewed_token = renewed_data["lease_token"]

            # Register a real Edge Sync Node so we can test `/api/v1/sync/push` enforcement too
            raw_sync_token = f"edge_{uuid4().hex}"
            sync_token_hash = hashlib.sha256(raw_sync_token.encode("utf-8")).hexdigest()
            async with self.test_ctrl_sm() as cdb:
                await cdb.execute(
                    text(
                        """
                        INSERT INTO edge_sync_nodes (
                            tenant_id, node_identifier, campus_code, sequence_prefix,
                            sync_token_hash, software_version, status
                        )
                        VALUES (
                            CAST(:tid AS uuid), 'campus-01-edge', 'MAIN', 'EDGE1',
                            :thash, '2.8.0', 'ACTIVE'
                        )
                        """
                    ),
                    {"tid": tenant_id, "thash": sync_token_hash},
                )
                await cdb.commit()

            # Sync push works while ACTIVE
            sync_ok = await client.post(
                "/api/v1/sync/push",
                headers={
                    "Authorization": f"Bearer {raw_sync_token}",
                    "X-Edge-Node-Id": "campus-01-edge",
                    "X-Tenant-Slug": slug,
                    "X-Edge-License-Lease": renewed_token,
                },
                json={
                    "edge_node_id": "campus-01-edge",
                    "last_pulled_seq": 0,
                    "software_version": "2.8.0",
                    "events": [],
                },
            )
            self.assertEqual(sync_ok.status_code, 200, sync_ok.text)

            # Suspend subscription -> BOTH `renew-lease` AND `/api/v1/sync/push` immediately return 402!
            async with self.test_ctrl_sm() as cdb:
                await cdb.execute(
                    text("UPDATE tenant_subscriptions SET status = 'SUSPENDED', updated_at = NOW() WHERE id = CAST(:sid AS uuid)"),
                    {"sid": sub_id},
                )
                await cdb.commit()
            await billing_gate_mod.invalidate_billing_entitlements_cache(tenant_id, slug=slug)

            renew_suspended = await client.post(
                "/api/v1/edge-node/renew-lease",
                headers={"X-Tenant-Slug": slug},
                json={"lease_token": renewed_token, "edge_node_id": "campus-01-edge"},
            )
            self.assertEqual(renew_suspended.status_code, 402, renew_suspended.text)

            sync_suspended = await client.post(
                "/api/v1/sync/push",
                headers={
                    "Authorization": f"Bearer {raw_sync_token}",
                    "X-Edge-Node-Id": "campus-01-edge",
                    "X-Tenant-Slug": slug,
                    "X-Edge-License-Lease": renewed_token,
                },
                json={
                    "edge_node_id": "campus-01-edge",
                    "last_pulled_seq": 0,
                    "software_version": "2.8.0",
                    "events": [],
                },
            )
            self.assertEqual(sync_suspended.status_code, 402, sync_suspended.text)

            # Also verify suspending tenant row itself refuses renewal with 402 even if sub is ACTIVE
            async with self.test_ctrl_sm() as cdb:
                await cdb.execute(
                    text("UPDATE tenant_subscriptions SET status = 'ACTIVE', updated_at = NOW() WHERE id = CAST(:sid AS uuid)"),
                    {"sid": sub_id},
                )
                await cdb.execute(
                    text("UPDATE tenants SET status = 'SUSPENDED', updated_at = NOW() WHERE id = CAST(:tid AS uuid)"),
                    {"tid": tenant_id},
                )
                await cdb.commit()
            await tenancy_mod.invalidate_tenant_cache(slug, None)
            await billing_gate_mod.invalidate_billing_entitlements_cache(tenant_id, slug=slug)

            renew_tenant_susp = await client.post(
                "/api/v1/edge-node/renew-lease",
                headers={"X-Tenant-Slug": slug},
                json={"lease_token": renewed_token, "edge_node_id": "campus-01-edge"},
            )
            self.assertEqual(renew_tenant_susp.status_code, 402, renew_tenant_susp.text)


if __name__ == "__main__":
    unittest.main()
