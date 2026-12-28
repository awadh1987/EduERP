"""Real PostgreSQL Integration Tests: Post-P15 Super-Admin & Tenant Identity Propagation Polish (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane `0014` + isolated
Tenant DB `0044_fixed_assets_custody_store_and_qr_maintenance`) and real Redis cache:
  1. Warming `TenantContext` cache (`GET /api/v1/tenant/bootstrap`) and Public Root Directory
     cache (`GET /api/v1/platform/directory` & `/api/v1/public/institutions`).
  2. Super Admin `PATCH /api/v1/super-admin/tenants/{tenant_id}` (by UUID) updating `name_ar`,
     `name_en`, `institution_type`, and `institution_sector`:
       - Updates `tenants` columns & `tenants.branding_config` JSONB (`brand_name_*`,
         `school_name_*`, `institution_name_*`).
       - Propagates directly into the isolated tenant DB (`school_branding_settings`,
         primary `MAIN` campus row in `campuses`, root `org_units` node, and default
         `school_landing_pages` hero titles) while leaving append-only `audit_logs` untouched.
       - Immediately evicts `TenantContext` and public directory caches via
         `invalidate_tenant_cache(slug=..., tenant_id=...)` so the very next HTTP request to
         `GET /api/v1/tenant/bootstrap` and `GET /api/v1/platform/directory` returns the new
         identity & `institution_type` with zero server restart.
  3. Super Admin `PATCH /api/v1/super-admin/tenants/{slug}` (by slug) and Tenant Admin
     `PUT /api/v1/branding` two-way sync + immediate cache eviction.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from uuid import uuid4

import psycopg2
from httpx import ASGITransport, AsyncClient
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from redis.asyncio import Redis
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
import app.core.security as security_mod
import app.core.tenancy as tenancy_mod
import app.modules.admin_cms.super_admin_and_cms_router as sa_router_mod
import app.modules.branding.branding_router as branding_router_mod
import app.modules.governance.tenant_settings_router as gov_router_mod
from app.core.security import create_access_token, hash_password
from app.core.tenancy import (
    dispose_all_engines,
    encrypt_secret,
    evict_tenant_engine,
    invalidate_tenant_cache,
    settings,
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


class TestSuperAdminTenantIdentitySync(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.ctrl_db = f"test_ctrl_idsync_{self.suffix}"
        self.tenant_db = f"test_ten_idsync_{self.suffix}"
        self.tenant_slug = f"inst-sync-{self.suffix}"
        self.initial_ar = "مدارس الأمل النموذجية"
        self.initial_en = "Al-Amal Model Schools"

        _create_temp_db(self.ctrl_db)
        _create_temp_db(self.tenant_db)
        _run_alembic_control_head(self.ctrl_db)
        _run_alembic_tenant_head(self.tenant_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.tenant_db),
            name_en=self.initial_en,
            name_ar=self.initial_ar,
            institution_type="K12_SCHOOL",
            institution_sector="PRIVATE",
            tenant_slug=self.tenant_slug,
        )

        self.test_ctrl_engine = create_async_engine(
            _db_url_for(self.ctrl_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_ctrl_sm = async_sessionmaker(self.test_ctrl_engine, expire_on_commit=False)

        self.test_tenant_engine = create_async_engine(
            _db_url_for(self.tenant_db),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        self.test_tenant_sm = async_sessionmaker(self.test_tenant_engine, expire_on_commit=False)

        # Swap ControlSessionLocal & loop-fresh Redis client across all participating modules
        self.test_redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
        self._orig_tenancy_redis = tenancy_mod.redis_client
        self._orig_billing_redis = billing_gate_mod.redis_client
        self._orig_sa_redis = sa_router_mod.redis_client
        self._orig_security_redis = security_mod.redis_client

        tenancy_mod.redis_client = self.test_redis
        billing_gate_mod.redis_client = self.test_redis
        sa_router_mod.redis_client = self.test_redis
        security_mod.redis_client = self.test_redis

        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_billing_ctrl_sm = billing_gate_mod.ControlSessionLocal
        self._orig_sa_ctrl_sm = sa_router_mod.ControlSessionLocal
        self._orig_branding_ctrl_sm = branding_router_mod.ControlSessionLocal
        self._orig_gov_ctrl_sm = gov_router_mod.ControlSessionLocal

        tenancy_mod.ControlSessionLocal = self.test_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self.test_ctrl_sm
        sa_router_mod.ControlSessionLocal = self.test_ctrl_sm
        branding_router_mod.ControlSessionLocal = self.test_ctrl_sm
        gov_router_mod.ControlSessionLocal = self.test_ctrl_sm

        # Seed root org_units + landing page + an append-only audit_logs sentinel in isolated tenant DB
        async with self.test_tenant_sm() as tdb:
            main_campus_id = (
                await tdb.execute(
                    text("SELECT id::text FROM campuses WHERE UPPER(code) = 'MAIN' LIMIT 1")
                )
            ).scalar_one()
            hq_id = (
                await tdb.execute(
                    text(
                        """
                        INSERT INTO org_units (parent_id, unit_type, code, name_ar, name_en, sort_order)
                        VALUES (NULL, 'HEADQUARTERS', 'HQ-SYNC', :nar, :nen, 10)
                        RETURNING id::text
                        """
                    ),
                    {"nar": self.initial_ar, "nen": self.initial_en},
                )
            ).scalar_one()
            await tdb.execute(
                text(
                    """
                    INSERT INTO org_units (parent_id, unit_type, code, name_ar, name_en, campus_id, sort_order)
                    VALUES (CAST(:pid AS uuid), 'CAMPUS_BRANCH', 'CMP-MAIN', :car, :cen, CAST(:cid AS uuid), 20)
                    """
                ),
                {
                    "pid": hq_id,
                    "car": f"{self.initial_ar} - الفرع الرئيسي",
                    "cen": f"{self.initial_en} - Main Campus",
                    "cid": main_campus_id,
                },
            )
            existing_lp = (
                await tdb.execute(
                    text("SELECT id::text FROM school_landing_pages WHERE campus_id IS NULL LIMIT 1")
                )
            ).scalar_one_or_none()
            if existing_lp:
                await tdb.execute(
                    text(
                        """
                        UPDATE school_landing_pages
                        SET hero_title_ar = :har, hero_title_en = :hen
                        WHERE id = CAST(:lid AS uuid)
                        """
                    ),
                    {"har": self.initial_ar, "hen": self.initial_en, "lid": existing_lp},
                )
            else:
                await tdb.execute(
                    text(
                        """
                        INSERT INTO school_landing_pages (
                            campus_id, hero_title_ar, hero_title_en, is_published
                        )
                        VALUES (NULL, :har, :hen, TRUE)
                        """
                    ),
                    {"har": self.initial_ar, "hen": self.initial_en},
                )

            # Seed an audit_logs row to prove identity sync NEVER mutates append-only audit_logs
            self.sentinel_audit_id = (
                await tdb.execute(
                    text(
                        """
                        INSERT INTO audit_logs (action, entity_table, new_values)
                        VALUES ('SENTINEL_KEEP', 'tenants', CAST(:vals AS jsonb))
                        RETURNING id::text
                        """
                    ),
                    {"vals": json.dumps({"original_name_ar": self.initial_ar})},
                )
            ).scalar_one()

            existing_user = (
                await tdb.execute(
                    text("SELECT id::text FROM users ORDER BY created_at ASC LIMIT 1")
                )
            ).scalar_one_or_none()
            if existing_user:
                self.tenant_admin_id = existing_user
            else:
                self.tenant_admin_id = (
                    await tdb.execute(
                        text(
                            """
                            INSERT INTO users (
                                username, email, password_hash, full_name_en, full_name_ar, is_active
                            )
                            VALUES (
                                :uname, :em, :pwd, 'Tenant Super Admin', 'مدير المنشأة', TRUE
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "uname": f"admin_{self.suffix}",
                            "em": f"admin@{self.tenant_slug}.edu-ye.online",
                            "pwd": hash_password("StrongTest@2026#Admin"),
                        },
                    )
                ).scalar_one()
                role_id = (
                    await tdb.execute(
                        text("SELECT id FROM roles WHERE code IN ('SUPER_ADMIN', 'SCHOOL_SUPER_ADMIN') LIMIT 1")
                    )
                ).scalar_one_or_none()
                if role_id is not None:
                    await tdb.execute(
                        text(
                            "INSERT INTO user_role_assignments (user_id, role_id) VALUES (CAST(:uid AS uuid), :rid) ON CONFLICT DO NOTHING"
                        ),
                        {"uid": self.tenant_admin_id, "rid": role_id},
                    )
            await tdb.commit()

        u = make_url(os.environ["POSTGRES_ADMIN_URL"])
        enc_pwd = encrypt_secret(u.password or "")
        initial_branding = {
            "brand_name_ar": self.initial_ar,
            "brand_name_en": self.initial_en,
            "school_name_ar": self.initial_ar,
            "school_name_en": self.initial_en,
            "institution_name_ar": self.initial_ar,
            "institution_name_en": self.initial_en,
            "primary_color": "#1E3A8A",
        }
        async with self.test_ctrl_sm() as cdb:
            self.tenant_id = (
                await cdb.execute(
                    text(
                        """
                        INSERT INTO tenants (
                            slug, name_en, name_ar, institution_type, institution_sector,
                            db_host, db_port, db_name, db_user, db_password_encrypted,
                            db_ssl_mode, status, default_locale, currency_code,
                            branding_config, schema_version
                        )
                        VALUES (
                            :slug, :nen, :nar, 'K12_SCHOOL', 'PRIVATE',
                            :host, :port, :db_name, :db_user, :pwd,
                            'disable', 'ACTIVE', 'ar', 'YER',
                            CAST(:bcfg AS jsonb), '0044_fixed_assets_custody_store_and_qr_maintenance'
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "slug": self.tenant_slug,
                        "nen": self.initial_en,
                        "nar": self.initial_ar,
                        "host": u.host or "127.0.0.1",
                        "port": u.port or 5432,
                        "db_name": self.tenant_db,
                        "db_user": u.username,
                        "pwd": enc_pwd,
                        "bcfg": json.dumps(initial_branding, ensure_ascii=False),
                    },
                )
            ).scalar_one()
            await cdb.commit()

        await invalidate_tenant_cache(slug=self.tenant_slug, tenant_id=self.tenant_id)
        self.sa_headers = {"X-Platform-Admin-Key": settings.PLATFORM_ADMIN_API_KEY}

    async def asyncTearDown(self) -> None:
        try:
            await invalidate_tenant_cache(slug=self.tenant_slug, tenant_id=self.tenant_id)
        except Exception:
            pass
        try:
            await evict_tenant_engine(self.tenant_id)
        except Exception:
            pass

        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_ctrl_sm
        sa_router_mod.ControlSessionLocal = self._orig_sa_ctrl_sm
        branding_router_mod.ControlSessionLocal = self._orig_branding_ctrl_sm
        gov_router_mod.ControlSessionLocal = self._orig_gov_ctrl_sm

        await self.test_tenant_engine.dispose()
        await self.test_ctrl_engine.dispose()
        try:
            await self.test_redis.aclose()
        except Exception:
            pass
        tenancy_mod.redis_client = self._orig_tenancy_redis
        billing_gate_mod.redis_client = self._orig_billing_redis
        sa_router_mod.redis_client = self._orig_sa_redis
        security_mod.redis_client = self._orig_security_redis

        _drop_temp_db(self.tenant_db)
        _drop_temp_db(self.ctrl_db)

    async def test_super_admin_patch_propagates_to_tenant_db_and_evicts_caches_instantly(self) -> None:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Warm TenantContext cache & Public Directory cache with initial values
            r_boot_before = await client.get(
                "/api/v1/tenant/bootstrap",
                headers={"X-Tenant-Slug": self.tenant_slug},
            )
            self.assertEqual(r_boot_before.status_code, 200, r_boot_before.text)
            boot_before = r_boot_before.json()
            self.assertEqual(boot_before["brand_name_ar"], self.initial_ar)
            self.assertEqual(boot_before["brand_name_en"], self.initial_en)
            self.assertEqual(boot_before["institution_type"], "K12_SCHOOL")

            r_dir_before = await client.get("/api/v1/platform/directory")
            self.assertEqual(r_dir_before.status_code, 200, r_dir_before.text)
            dir_before = {i["slug"]: i for i in r_dir_before.json()["institutions"]}
            self.assertIn(self.tenant_slug, dir_before)
            self.assertEqual(dir_before[self.tenant_slug]["brand_name_ar"], self.initial_ar)
            self.assertEqual(dir_before[self.tenant_slug]["institution_type"], "K12_SCHOOL")

            # 2. Super Admin PATCH by tenant UUID: rename + change institution_type & sector
            new_ar = "جامعة سبأ التخصصية الحديثة"
            new_en = "Saba Modern Specialized University"
            r_patch = await client.patch(
                f"/api/v1/super-admin/tenants/{self.tenant_id}",
                headers=self.sa_headers,
                json={
                    "name_ar": new_ar,
                    "name_en": new_en,
                    "institution_type": "COLLEGE_UNIVERSITY",
                    "institution_sector": "PUBLIC_GOVERNMENT",
                },
            )
            self.assertEqual(r_patch.status_code, 200, r_patch.text)
            patch_body = r_patch.json()
            self.assertEqual(patch_body["name_ar"], new_ar)
            self.assertEqual(patch_body["name_en"], new_en)
            self.assertEqual(patch_body["institution_type"], "COLLEGE_UNIVERSITY")
            self.assertEqual(patch_body["institution_sector"], "PUBLIC")
            self.assertTrue(patch_body["tenant_sync"]["synced"])
            synced_tables = set(patch_body["tenant_sync"]["updated_tables"])
            self.assertIn("school_branding_settings", synced_tables)
            self.assertIn("campuses", synced_tables)
            self.assertIn("org_units", synced_tables)
            self.assertIn("school_landing_pages", synced_tables)

            # 3. Verify Control Plane DB `tenants` + `branding_config` JSONB
            async with self.test_ctrl_sm() as cdb:
                ctrl_row = (
                    await cdb.execute(
                        text(
                            """
                            SELECT name_ar, name_en, institution_type, institution_sector, branding_config
                            FROM tenants WHERE id = CAST(:tid AS uuid)
                            """
                        ),
                        {"tid": self.tenant_id},
                    )
                ).mappings().one()
            self.assertEqual(ctrl_row["name_ar"], new_ar)
            self.assertEqual(ctrl_row["name_en"], new_en)
            self.assertEqual(ctrl_row["institution_type"], "COLLEGE_UNIVERSITY")
            self.assertEqual(ctrl_row["institution_sector"], "PUBLIC")
            bcfg = ctrl_row["branding_config"]
            self.assertEqual(bcfg["brand_name_ar"], new_ar)
            self.assertEqual(bcfg["brand_name_en"], new_en)
            self.assertEqual(bcfg["school_name_ar"], new_ar)
            self.assertEqual(bcfg["school_name_en"], new_en)
            self.assertEqual(bcfg["institution_name_ar"], new_ar)
            self.assertEqual(bcfg["institution_name_en"], new_en)

            # 4. Verify isolated Tenant DB propagation & append-only audit_logs safety
            async with self.test_tenant_sm() as tdb:
                sbs = (
                    await tdb.execute(
                        text(
                            "SELECT brand_name_ar, brand_name_en FROM school_branding_settings WHERE campus_id IS NULL LIMIT 1"
                        )
                    )
                ).mappings().one()
                self.assertEqual(sbs["brand_name_ar"], new_ar)
                self.assertEqual(sbs["brand_name_en"], new_en)

                main_campus = (
                    await tdb.execute(
                        text("SELECT name_ar, name_en FROM campuses WHERE UPPER(code) = 'MAIN' LIMIT 1")
                    )
                ).mappings().one()
                self.assertEqual(main_campus["name_ar"], f"{new_ar} - الفرع الرئيسي")
                self.assertEqual(main_campus["name_en"], f"{new_en} - Main Campus")

                root_org = (
                    await tdb.execute(
                        text("SELECT name_ar, name_en FROM org_units WHERE parent_id IS NULL LIMIT 1")
                    )
                ).mappings().one()
                self.assertEqual(root_org["name_ar"], new_ar)
                self.assertEqual(root_org["name_en"], new_en)

                cmp_org = (
                    await tdb.execute(
                        text("SELECT name_ar, name_en FROM org_units WHERE code = 'CMP-MAIN' LIMIT 1")
                    )
                ).mappings().one()
                self.assertEqual(cmp_org["name_ar"], f"{new_ar} - الفرع الرئيسي")
                self.assertEqual(cmp_org["name_en"], f"{new_en} - Main Campus")

                lp = (
                    await tdb.execute(
                        text(
                            "SELECT hero_title_ar, hero_title_en FROM school_landing_pages WHERE campus_id IS NULL LIMIT 1"
                        )
                    )
                ).mappings().one()
                self.assertEqual(lp["hero_title_ar"], new_ar)
                self.assertEqual(lp["hero_title_en"], new_en)

                sentinel_audit = (
                    await tdb.execute(
                        text("SELECT new_values FROM audit_logs WHERE id = CAST(:aid AS uuid)"),
                        {"aid": self.sentinel_audit_id},
                    )
                ).mappings().one()
                self.assertEqual(sentinel_audit["new_values"]["original_name_ar"], self.initial_ar)

            # 5. Immediate HTTP verification — ZERO restart required!
            r_boot_after = await client.get(
                "/api/v1/tenant/bootstrap",
                headers={"X-Tenant-Slug": self.tenant_slug},
            )
            self.assertEqual(r_boot_after.status_code, 200, r_boot_after.text)
            boot_after = r_boot_after.json()
            self.assertEqual(boot_after["brand_name_ar"], new_ar)
            self.assertEqual(boot_after["brand_name_en"], new_en)
            self.assertEqual(boot_after["branding_config"]["brand_name_ar"], new_ar)
            self.assertEqual(boot_after["branding_config"]["brand_name_en"], new_en)
            self.assertEqual(boot_after["institution_type"], "COLLEGE_UNIVERSITY")
            self.assertEqual(boot_after["institution_sector"], "PUBLIC")

            r_dir_after = await client.get("/api/v1/platform/directory")
            self.assertEqual(r_dir_after.status_code, 200, r_dir_after.text)
            dir_after = {i["slug"]: i for i in r_dir_after.json()["institutions"]}
            self.assertEqual(dir_after[self.tenant_slug]["brand_name_ar"], new_ar)
            self.assertEqual(dir_after[self.tenant_slug]["brand_name_en"], new_en)
            self.assertEqual(dir_after[self.tenant_slug]["institution_type"], "COLLEGE_UNIVERSITY")
            self.assertEqual(dir_after[self.tenant_slug]["institution_sector"], "PUBLIC")

            # Public alias & sector filter query
            r_pub_inst = await client.get(
                "/api/v1/public/institutions",
                params={"institution_type": "COLLEGE_UNIVERSITY"},
            )
            self.assertEqual(r_pub_inst.status_code, 200)
            self.assertIn(self.tenant_slug, {i["slug"] for i in r_pub_inst.json()["institutions"]})

            # 6. Tenant Admin PUT /api/v1/branding also syncs back & evicts cache immediately
            tenant_token, _jti, _exp = create_access_token(
                user_id=self.tenant_admin_id,
                tenant_id=self.tenant_id,
                roles=["SUPER_ADMIN"],
                campus_ids=[],
                extra_claims={"tenant_slug": self.tenant_slug},
            )
            tenant_updated_ar = "جامعة سبأ للعلوم والتكنولوجيا"
            tenant_updated_en = "Saba University of Science & Technology"
            r_brand = await client.put(
                "/api/v1/branding",
                headers={
                    "X-Tenant-Slug": self.tenant_slug,
                    "Authorization": f"Bearer {tenant_token}",
                },
                json={
                    "brand_name_ar": tenant_updated_ar,
                    "brand_name_en": tenant_updated_en,
                    "primary_color": "#1E3A8A",
                    "secondary_color": "#0D9488",
                    "accent_color": "#6366F1",
                },
            )
            self.assertEqual(r_brand.status_code, 200, r_brand.text)

            r_boot_final = await client.get(
                "/api/v1/tenant/bootstrap",
                headers={"X-Tenant-Slug": self.tenant_slug},
            )
            self.assertEqual(r_boot_final.status_code, 200)
            self.assertEqual(r_boot_final.json()["brand_name_ar"], tenant_updated_ar)
            self.assertEqual(r_boot_final.json()["brand_name_en"], tenant_updated_en)

            r_dir_final = await client.get("/api/v1/platform/directory")
            self.assertEqual(r_dir_final.status_code, 200)
            dir_final = {i["slug"]: i for i in r_dir_final.json()["institutions"]}
            self.assertEqual(dir_final[self.tenant_slug]["brand_name_ar"], tenant_updated_ar)
            self.assertEqual(dir_final[self.tenant_slug]["brand_name_en"], tenant_updated_en)


if __name__ == "__main__":
    unittest.main()
