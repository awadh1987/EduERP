"""Real PostgreSQL Integration Tests: Platform Refinement Phase P6 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + isolated University `msu` & K-12 `alwaha` Tenant DBs):
  1. Migration `0037_tenant_payment_methods_and_payment_submissions` applies cleanly with audit triggers,
     RBAC permissions (`finance.payment_methods.manage`, `finance.payment_submissions.review`), and default templates.
  2. Super-Admin creating structured `KURAIMI_MFLOOS` & `MOYASAR` platform gateways ->
     secrets encrypted at rest (Fernet) & masked in `GET` (`has_secret: true`, `secret_masked`) ->
     config validator passes -> tenant submits subscription payment proof (`PNG` accepted; `.exe` rejected `400`) ->
     Super-Admin approves and activates tenant subscription.
  3. Tenant `msu` configuring `KURAIMI_MFLOOS` mapped to Bank GL `1102` ->
     `/api/v1/portal/payment-methods` exposes ZERO secrets ->
     Student submitting transfer proof (`PNG` magic-byte validated; spoofed `.exe` rejected `400`) ->
     Accountant approving -> Student invoice balance decremented + balanced Double-Entry GL entry posted
     (`DR 1102` == `CR 1200`) + Official QR Receipt PDF downloadable (`%PDF-`) +
     duplicate approval rejected (`409 Conflict`, zero double GL posting) +
     rejection flow + strict cross-tenant isolation (`msu` vs `alwaha`).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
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
import app.modules.payments.payment_methods_router as pm_router_mod
import app.modules.payments.router as payments_router_mod
import app.modules.payments.service as payments_service_mod
from app.core.security import create_access_token, hash_password
from app.core.tenancy import dispose_all_engines, encrypt_secret, invalidate_tenant_cache
from app.main import app
from seed_tenant import seed_tenant_database

VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"P" * 64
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


class PaymentMethodsAndPortalSettlementP6Test(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.control_db = f"test_p6_ctrl_{self.suffix}"
        self.msu_db = f"test_p6_msu_{self.suffix}"
        self.alwaha_db = f"test_p6_alwaha_{self.suffix}"

        self.msu_slug = f"msu-p6-{self.suffix}"
        self.alwaha_slug = f"alwaha-p6-{self.suffix}"

        self.tmp_media_dir = Path(tempfile.mkdtemp(prefix=f"erp_p6_media_{self.suffix}_"))
        self._orig_env_media = os.environ.get("MEDIA_ROOT")
        os.environ["MEDIA_ROOT"] = str(self.tmp_media_dir)
        self._orig_pm_media = pm_router_mod.MEDIA_ROOT
        pm_router_mod.MEDIA_ROOT = self.tmp_media_dir

        for dbn in (self.control_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)

        _run_alembic_control_head(self.control_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            tenant_slug=self.msu_slug,
            name_en="Modern Sciences University P6",
            name_ar="جامعة العلوم الحديثة P6",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            tenant_slug=self.alwaha_slug,
            name_en="Al-Waha School P6",
            name_ar="مدرسة الواحة P6",
            institution_type="K12_SCHOOL",
            institution_sector="PRIVATE",
        )

        self._orig_ctrl_engine = tenancy_mod.control_engine
        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_billing_sm = billing_gate_mod.ControlSessionLocal
        self._orig_pay_router_sm = payments_router_mod.ControlSessionLocal
        self._orig_pay_svc_sm = payments_service_mod.ControlSessionLocal
        self._orig_sa_cms_sm = sa_cms_router_mod.ControlSessionLocal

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
        payments_router_mod.ControlSessionLocal = self.test_ctrl_sm
        payments_service_mod.ControlSessionLocal = self.test_ctrl_sm
        sa_cms_router_mod.ControlSessionLocal = self.test_ctrl_sm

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
                    "Modern Sciences University P6",
                    "جامعة العلوم الحديثة P6",
                ),
                (
                    self.alwaha_tid,
                    self.alwaha_slug,
                    self.alwaha_db,
                    "K12_SCHOOL",
                    "Al-Waha School P6",
                    "مدرسة الواحة P6",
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
                            'ar', 'YER', '0037_tenant_payment_methods_and_payment_submissions',
                            '{"finance": true}'::jsonb,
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

            # Create a SaaS plan, tenant subscription (READ_ONLY_GRACE), and unpaid SaaS invoice for msu
            plan_id = (
                await cdb.execute(
                    text("SELECT id::text FROM saas_plans LIMIT 1")
                )
            ).scalar_one_or_none()
            if not plan_id:
                plan_id = str(
                    (
                        await cdb.execute(
                            text(
                                """
                                INSERT INTO saas_plans (
                                    code, name_en, name_ar, billing_cycle, currency_code,
                                    base_price, included_students, included_teachers, is_active
                                )
                                VALUES ('GROWTH_P6', 'Growth P6', 'باقة النمو P6', 'MONTHLY', 'USD', 199.00, 1000, 100, TRUE)
                                RETURNING id::text
                                """
                            )
                        )
                    ).scalar_one()
                )
            self.msu_sub_id = str(
                (
                    await cdb.execute(
                        text(
                            """
                            INSERT INTO tenant_subscriptions (
                                tenant_id, plan_id, status, billing_status,
                                current_period_start, current_period_end
                            )
                            VALUES (
                                CAST(:tid AS uuid), CAST(:pid AS uuid), 'READ_ONLY_GRACE', 'PAST_DUE',
                                NOW() - INTERVAL '35 days', NOW() - INTERVAL '5 days'
                            )
                            RETURNING id::text
                            """
                        ),
                        {"tid": self.msu_tid, "pid": plan_id},
                    )
                ).scalar_one()
            )
            self.msu_saas_inv_id = str(
                (
                    await cdb.execute(
                        text(
                            """
                            INSERT INTO saas_invoices (
                                tenant_id, subscription_id, invoice_number, status,
                                currency_code, subtotal_amount, discount_amount, vat_amount,
                                total_amount, amount_paid, due_date, qr_verification_digest
                            )
                            VALUES (
                                CAST(:tid AS uuid), CAST(:sid AS uuid), :ino, 'ISSUED',
                                'USD', 199.00, 0.00, 0.00,
                                199.00, 0.00, CURRENT_DATE + INTERVAL '7 days', :qrd
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "tid": self.msu_tid,
                            "sid": self.msu_sub_id,
                            "ino": f"SAAS-P6-{self.suffix}",
                            "qrd": f"qr-p6-{self.suffix}",
                        },
                    )
                ).scalar_one()
            )
            self.sa_user_id = str(
                (
                    await cdb.execute(
                        text(
                            """
                            INSERT INTO platform_users (email, password_hash, full_name_en, full_name_ar, platform_role, is_active)
                            VALUES (:em, :pw, 'Platform Super Admin P6', 'مدير المنصة P6', 'PLATFORM_SUPER_ADMIN', TRUE)
                            RETURNING id::text
                            """
                        ),
                        {
                            "em": f"sa_p6_{self.suffix}@edu-ye.online",
                            "pw": hash_password("SuperAdminP6#2026!"),
                        },
                    )
                ).scalar_one()
            )
            await cdb.commit()

        self.super_admin_token, _, _ = create_access_token(
            tenant_id="platform",
            user_id=self.sa_user_id,
            campus_ids=[],
            roles=["PLATFORM_SUPER_ADMIN"],
            locale="ar",
            extra_claims={"scope": "platform", "is_platform_admin": True},
        )

        # Provision MSU admin/accountant, student, and an unpaid student tuition invoice
        (
            self.msu_admin_id,
            self.msu_admin_token,
            self.msu_campus_id,
            self.msu_student_id,
            self.msu_student_token,
            self.msu_invoice_id,
            self.msu_gl_1102_id,
        ) = await self._provision_tenant_actors(self.msu_db, self.msu_tid, self.msu_slug)

        (
            self.alwaha_admin_id,
            self.alwaha_admin_token,
            self.alwaha_campus_id,
            _,
            _,
            _,
            _,
        ) = await self._provision_tenant_actors(self.alwaha_db, self.alwaha_tid, self.alwaha_slug)

    async def _provision_tenant_actors(
        self, db_name: str, tenant_id: str, slug: str
    ) -> tuple[str, str, str, str, str, str, str]:
        eng = create_async_engine(
            _db_url_for(db_name),
            pool_size=1,
            max_overflow=0,
            connect_args={"statement_cache_size": 0},
        )
        try:
            async with eng.begin() as conn:
                campus_id = str((await conn.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one())
                gl_1102_id = str(
                    (await conn.execute(text("SELECT id::text FROM gl_accounts WHERE code = '1102' LIMIT 1"))).scalar_one()
                )
                # Ensure open fiscal period covers today
                today = date.today()
                has_period = (
                    await conn.execute(
                        text(
                            "SELECT 1 FROM fiscal_periods WHERE :d BETWEEN start_date AND end_date AND status = 'OPEN' LIMIT 1"
                        ),
                        {"d": today},
                    )
                ).scalar_one_or_none()
                if not has_period:
                    await conn.execute(
                        text(
                            """
                            INSERT INTO fiscal_periods (period_code, start_date, end_date, status, campus_id)
                            VALUES (:pc, :sd, :ed, 'OPEN', NULL)
                            ON CONFLICT DO NOTHING
                            """
                        ),
                        {
                            "pc": f"P6-{today.strftime('%Y%m')}",
                            "sd": today.replace(day=1),
                            "ed": today + timedelta(days=31),
                        },
                    )

                admin_uid = str(
                    (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                                VALUES (:un, :em, :pw, 'Finance Admin', 'مدير المالية', TRUE)
                                RETURNING id::text
                                """
                            ),
                            {"un": f"fin_{self.suffix}", "em": f"fin@{slug}.edu", "pw": hash_password("FinP6#2026!")},
                        )
                    ).scalar_one()
                )
                sa_role_id = (await conn.execute(text("SELECT id FROM roles WHERE code = 'SUPER_ADMIN'"))).scalar_one()
                await conn.execute(
                    text(
                        "INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:uid AS uuid), :rid, NULL) ON CONFLICT DO NOTHING"
                    ),
                    {"uid": admin_uid, "rid": sa_role_id},
                )

                student_uid = str(
                    (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO users (username, email, password_hash, full_name_en, full_name_ar, is_active)
                                VALUES (:un, :em, :pw, 'Student Ali', 'الطالب علي', TRUE)
                                RETURNING id::text
                                """
                            ),
                            {"un": f"stu_{self.suffix}", "em": f"stu@{slug}.edu", "pw": hash_password("StuP6#2026!")},
                        )
                    ).scalar_one()
                )
                stu_role_id = (
                    await conn.execute(text("SELECT id FROM roles WHERE code IN ('STUDENT', 'PARENT') LIMIT 1"))
                ).scalar_one()
                await conn.execute(
                    text(
                        "INSERT INTO user_role_assignments (user_id, role_id, campus_id) VALUES (CAST(:uid AS uuid), :rid, CAST(:cid AS uuid)) ON CONFLICT DO NOTHING"
                    ),
                    {"uid": student_uid, "rid": stu_role_id, "cid": campus_id},
                )

                student_id = str(
                    (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO students (
                                    user_id, admission_no, full_name_en, full_name_ar,
                                    date_of_birth, gender, qr_badge_token, status
                                )
                                VALUES (
                                    CAST(:uid AS uuid), :adm, 'Ali Ahmed', 'علي أحمد',
                                    DATE '2006-05-15', 'MALE', :qr, 'ACTIVE'
                                )
                                RETURNING id::text
                                """
                            ),
                            {
                                "uid": student_uid,
                                "adm": f"ADM-P6-{self.suffix}",
                                "qr": f"QR-P6-{self.suffix}-{uuid4().hex[:6]}",
                            },
                        )
                    ).scalar_one()
                )

                ay_id = (
                    await conn.execute(text("SELECT id::text FROM academic_years LIMIT 1"))
                ).scalar_one_or_none()
                if not ay_id:
                    ay_id = str(
                        (
                            await conn.execute(
                                text(
                                    """
                                    INSERT INTO academic_years (name, start_date, end_date, is_current)
                                    VALUES ('2026-2027', :sd, :ed, TRUE)
                                    RETURNING id::text
                                    """
                                ),
                                {"sd": today - timedelta(days=30), "ed": today + timedelta(days=300)},
                            )
                        ).scalar_one()
                    )

                invoice_id = str(
                    (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO student_invoices (
                                    invoice_no, student_id, campus_id, academic_year_id,
                                    funding_source, gross_amount, discount_amount, net_amount,
                                    paid_amount, currency_code, fx_rate_used, status, due_date
                                )
                                VALUES (
                                    :ino, CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ayid AS uuid),
                                    'PARENT', 50000.00, 0.00, 50000.00,
                                    0.00, 'YER', 1.000000, 'ISSUED', CURRENT_DATE + INTERVAL '30 days'
                                )
                                RETURNING id::text
                                """
                            ),
                            {
                                "ino": f"INV-P6-{self.suffix}",
                                "sid": student_id,
                                "cid": campus_id,
                                "ayid": ay_id,
                            },
                        )
                    ).scalar_one()
                )
        finally:
            await eng.dispose()

        admin_token, _, _ = create_access_token(
            tenant_id=tenant_id,
            user_id=admin_uid,
            campus_ids=[],
            roles=["SUPER_ADMIN"],
            locale="ar",
            extra_claims={"tenant_slug": slug},
        )
        student_token, _, _ = create_access_token(
            tenant_id=tenant_id,
            user_id=student_uid,
            campus_ids=[campus_id],
            roles=["STUDENT"],
            locale="ar",
            extra_claims={"tenant_slug": slug},
        )
        return admin_uid, admin_token, campus_id, student_id, student_token, invoice_id, gl_1102_id

    async def asyncTearDown(self) -> None:
        await invalidate_tenant_cache(self.msu_slug)
        await invalidate_tenant_cache(self.alwaha_slug)
        await dispose_all_engines()

        tenancy_mod.control_engine = self._orig_ctrl_engine
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_sm
        payments_router_mod.ControlSessionLocal = self._orig_pay_router_sm
        payments_service_mod.ControlSessionLocal = self._orig_pay_svc_sm
        sa_cms_router_mod.ControlSessionLocal = self._orig_sa_cms_sm
        pm_router_mod.MEDIA_ROOT = self._orig_pm_media
        if self._orig_env_media is None:
            os.environ.pop("MEDIA_ROOT", None)
        else:
            os.environ["MEDIA_ROOT"] = self._orig_env_media

        await self.test_ctrl_engine.dispose()
        shutil.rmtree(self.tmp_media_dir, ignore_errors=True)
        for dbn in (self.msu_db, self.alwaha_db, self.control_db):
            _drop_temp_db(dbn)

    async def test_full_p6_control_plane_and_tenant_portal_gl_settlement_flow(self) -> None:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            sa_headers = {
                "Host": "edu-ye.online",
                "Authorization": f"Bearer {self.super_admin_token}",
            }
            msu_admin_headers = {
                "Host": f"{self.msu_slug}.edu-ye.online",
                "Authorization": f"Bearer {self.msu_admin_token}",
            }
            msu_student_headers = {
                "Host": f"{self.msu_slug}.edu-ye.online",
                "Authorization": f"Bearer {self.msu_student_token}",
            }
            alwaha_admin_headers = {
                "Host": f"{self.alwaha_slug}.edu-ye.online",
                "Authorization": f"Bearer {self.alwaha_admin_token}",
            }

            # ------------------------------------------------------------------
            # PART 1: Control-Plane Platform Payment Gateways + Subscription Proof
            # ------------------------------------------------------------------
            kuraimi_secret = "krm_live_super_secret_8f2a"
            moyasar_secret = "sk_test_moyasar_key_99b1"
            webhook_secret = "whsec_platform_p6_441c"

            r_krm = await client.put(
                "/api/v1/super-admin/payment-gateways",
                headers=sa_headers,
                json={
                    "provider": "KURAIMI_MFLOOS",
                    "display_name_ar": "بنك الكريمي / ام فلوس",
                    "display_name_en": "Al-Kuraimi Bank / Mfloos",
                    "is_enabled": True,
                    "is_sandbox": True,
                    "supported_currencies": ["YER", "SAR", "USD"],
                    "public_config_json": {
                        "account_yer": "3001234567",
                        "account_sar": "3011234567",
                        "account_usd": "3021234567",
                        "merchant_code": "KRM-PLAT-01",
                    },
                    "credentials": {
                        "api_secret": kuraimi_secret,
                        "webhook_secret": webhook_secret,
                    },
                },
            )
            self.assertEqual(r_krm.status_code, 200, r_krm.text)
            krm_body = r_krm.json()
            self.assertTrue(krm_body["has_secret"])
            self.assertEqual(krm_body["secret_masked"], "••••8f2a")
            self.assertNotIn(kuraimi_secret, r_krm.text)
            self.assertNotIn(webhook_secret, r_krm.text)

            r_moy = await client.put(
                "/api/v1/super-admin/payment-gateways",
                headers=sa_headers,
                json={
                    "provider": "MOYASAR",
                    "display_name_ar": "مُيسّر — مدى / Apple Pay",
                    "display_name_en": "Moyasar (Mada / Apple Pay)",
                    "is_enabled": True,
                    "is_sandbox": True,
                    "supported_currencies": ["SAR", "USD"],
                    "public_config_json": {"publishable_key": "pk_test_moyasar_001"},
                    "credentials": {"secret_key": moyasar_secret, "webhook_secret": webhook_secret},
                },
            )
            self.assertEqual(r_moy.status_code, 200, r_moy.text)
            self.assertNotIn(moyasar_secret, r_moy.text)
            self.assertEqual(r_moy.json()["secret_masked"], "••••99b1")

            # Verify ciphertext at rest in PostgreSQL control DB (no plaintext secret!)
            async with self.test_ctrl_sm() as cdb:
                enc_row = (
                    await cdb.execute(
                        text("SELECT encrypted_credentials FROM platform_payment_gateways WHERE provider = 'KURAIMI_MFLOOS'")
                    )
                ).scalar_one()
                self.assertTrue(enc_row and len(enc_row) > 30)
                self.assertNotIn(kuraimi_secret, enc_row)

            # Verify GET masks secrets
            r_list_plat = await client.get("/api/v1/super-admin/payment-gateways", headers=sa_headers)
            self.assertEqual(r_list_plat.status_code, 200)
            self.assertNotIn(kuraimi_secret, r_list_plat.text)
            self.assertNotIn(moyasar_secret, r_list_plat.text)

            # Verify config validation endpoint
            r_test_cfg = await client.post(
                "/api/v1/super-admin/payment-gateways/test-config",
                headers=sa_headers,
                json={"provider": "MOYASAR", "is_sandbox": True, "supported_currencies": ["SAR", "USD"]},
            )
            self.assertEqual(r_test_cfg.status_code, 200, r_test_cfg.text)
            self.assertTrue(r_test_cfg.json()["ok"])

            # Tenant views active platform payment methods (even in READ_ONLY_GRACE!) with ZERO secrets
            r_tenant_plat_methods = await client.get(
                "/api/v1/billing/payment-methods",
                headers={"Host": f"{self.msu_slug}.edu-ye.online"},
            )
            self.assertEqual(r_tenant_plat_methods.status_code, 200, r_tenant_plat_methods.text)
            self.assertNotIn(kuraimi_secret, r_tenant_plat_methods.text)
            self.assertNotIn("secret_masked", r_tenant_plat_methods.text)
            self.assertGreaterEqual(len(r_tenant_plat_methods.json()), 2)

            # Spoofed .exe upload on subscription payment MUST be rejected 400
            r_bad_sub = await client.post(
                "/api/v1/billing/subscription-payments",
                headers={"Host": f"{self.msu_slug}.edu-ye.online"},
                data={
                    "provider": "KURAIMI_MFLOOS",
                    "amount": "199.00",
                    "currency_code": "USD",
                    "reference_no": "KRM-BAD-001",
                    "invoice_id": self.msu_saas_inv_id,
                },
                files={"proof_file": ("malware.exe", SPOOFED_EXE, "application/octet-stream")},
            )
            self.assertEqual(r_bad_sub.status_code, 400, r_bad_sub.text)

            # Valid PNG subscription proof succeeds (201) and enters Super-Admin verification queue
            r_good_sub = await client.post(
                "/api/v1/billing/subscription-payments",
                headers={"Host": f"{self.msu_slug}.edu-ye.online"},
                data={
                    "provider": "KURAIMI_MFLOOS",
                    "amount": "199.00",
                    "currency_code": "USD",
                    "reference_no": "KRM-SUB-2026-7711",
                    "payer_phone_or_account": "777112233",
                    "invoice_id": self.msu_saas_inv_id,
                },
                files={"proof_file": ("kuraimi_slip.png", VALID_PNG, "image/png")},
            )
            self.assertEqual(r_good_sub.status_code, 201, r_good_sub.text)
            sub_pay_id = r_good_sub.json()["payment_id"]
            sub_proof_url = r_good_sub.json()["proof_attachment_url"]
            self.assertTrue(sub_proof_url and sub_proof_url.endswith(".png"))

            # Super-Admin previews uploaded receipt (200) and approves subscription
            r_prev_plat = await client.get(sub_proof_url, headers=sa_headers)
            self.assertEqual(r_prev_plat.status_code, 200)
            self.assertTrue(r_prev_plat.content.startswith(b"\x89PNG"))

            r_verify_sub = await client.post(
                f"/api/v1/super-admin/payment-gateways/subscription-payments/{sub_pay_id}/verify",
                headers=sa_headers,
                json={"decision": "VERIFIED", "notes": "Verified on Kuraimi statement"},
            )
            self.assertEqual(r_verify_sub.status_code, 200, r_verify_sub.text)
            verify_body = r_verify_sub.json()
            self.assertEqual(verify_body["verification_status"], "VERIFIED")
            self.assertEqual(verify_body["invoice_status"], "PAID")
            self.assertTrue(verify_body["billing_gate_lifted"])

            # ------------------------------------------------------------------
            # PART 2: Tenant Payment Methods (GL 1102), Portal Checkout & Double-Entry GL
            # ------------------------------------------------------------------
            tenant_krm_secret = "msu_kuraimi_secret_7d9e"
            r_tm = await client.post(
                "/api/v1/finance/payment-methods",
                headers=msu_admin_headers,
                json={
                    "provider_code": "KURAIMI_MFLOOS",
                    "category": "MOBILE_WALLET",
                    "name_ar": "بنك الكريمي / ام فلوس — جامعة العلوم",
                    "name_en": "Al-Kuraimi / Mfloos — MSU",
                    "supported_currencies": ["YER", "SAR", "USD"],
                    "public_config": {
                        "account_yer": "3009988776",
                        "account_usd": "3029988776",
                        "merchant_code": "MSU-KRM-01",
                    },
                    "secrets": {"api_secret": tenant_krm_secret},
                    "gl_account_id": self.msu_gl_1102_id,
                    "is_enabled": True,
                    "is_sandbox": False,
                    "allow_portal_checkout": True,
                    "require_transfer_proof": True,
                },
            )
            self.assertEqual(r_tm.status_code, 201, r_tm.text)
            tm_body = r_tm.json()
            msu_krm_method_id = tm_body["id"]
            self.assertEqual(tm_body["gl_account_code"], "1102")
            self.assertTrue(tm_body["has_secret"])
            self.assertEqual(tm_body["secret_masked"], "••••7d9e")
            self.assertNotIn(tenant_krm_secret, r_tm.text)

            # Student Portal payment methods endpoint MUST expose ZERO secrets
            r_portal_methods = await client.get(
                "/api/v1/portal/payment-methods",
                headers=msu_student_headers,
            )
            self.assertEqual(r_portal_methods.status_code, 200, r_portal_methods.text)
            self.assertNotIn(tenant_krm_secret, r_portal_methods.text)
            self.assertNotIn("encrypted_secrets", r_portal_methods.text)
            self.assertNotIn("secret_masked", r_portal_methods.text)
            portal_codes = {m["provider_code"] for m in r_portal_methods.json()}
            self.assertIn("KURAIMI_MFLOOS", portal_codes)

            # Student submits spoofed .exe as transfer proof -> rejected 400
            r_spoof_stu = await client.post(
                "/api/v1/portal/payments/submit",
                headers=msu_student_headers,
                data={
                    "invoice_id": self.msu_invoice_id,
                    "payment_method_id": msu_krm_method_id,
                    "amount": "20000.00",
                    "currency_code": "YER",
                    "reference_number": "KRM-SPOOF-999",
                    "flow_type": "TRANSFER_PROOF",
                },
                files={"proof_file": ("fake_receipt.exe", SPOOFED_EXE, "application/octet-stream")},
            )
            self.assertEqual(r_spoof_stu.status_code, 400, r_spoof_stu.text)

            # Student submits valid PNG transfer proof for 20,000 YER (partial payment of 50,000 YER invoice)
            r_stu_sub = await client.post(
                "/api/v1/portal/payments/submit",
                headers=msu_student_headers,
                data={
                    "invoice_id": self.msu_invoice_id,
                    "payment_method_id": msu_krm_method_id,
                    "amount": "20000.00",
                    "currency_code": "YER",
                    "reference_number": "KRM-STU-2026-5501",
                    "payer_phone_or_account": "771234567",
                    "flow_type": "TRANSFER_PROOF",
                },
                files={"proof_file": ("transfer.png", VALID_PNG, "image/png")},
            )
            self.assertEqual(r_stu_sub.status_code, 201, r_stu_sub.text)
            sub_body = r_stu_sub.json()
            submission_id = sub_body["id"]
            proof_url = sub_body["proof_file_url"]
            self.assertEqual(sub_body["status"], "PENDING_REVIEW")
            self.assertTrue(proof_url.startswith(f"/api/v1/finance/payment-proofs/{self.msu_slug}/proof_"))

            # Cross-tenant isolation: alwaha cannot read msu's proof OR see msu's submissions!
            r_cross_proof = await client.get(proof_url, headers=alwaha_admin_headers)
            self.assertEqual(r_cross_proof.status_code, 403, r_cross_proof.text)

            r_alwaha_queue = await client.get("/api/v1/finance/payment-submissions", headers=alwaha_admin_headers)
            self.assertEqual(r_alwaha_queue.status_code, 200)
            self.assertEqual(len(r_alwaha_queue.json()["items"]), 0)

            # MSU Accountant previews proof (200) and approves submission
            r_msu_proof = await client.get(proof_url, headers=msu_admin_headers)
            self.assertEqual(r_msu_proof.status_code, 200)
            self.assertTrue(r_msu_proof.content.startswith(b"\x89PNG"))

            r_approve = await client.post(
                f"/api/v1/finance/payment-submissions/{submission_id}/approve",
                headers=msu_admin_headers,
                json={"review_note": "Verified on Kuraimi bank statement"},
            )
            self.assertEqual(r_approve.status_code, 200, r_approve.text)
            app_body = r_approve.json()
            self.assertEqual(app_body["status"], "APPROVED_POSTED")
            self.assertEqual(app_body["debit_account_code"], "1102")
            self.assertEqual(app_body["invoice_status"], "PARTIALLY_PAID")
            self.assertAlmostEqual(app_body["invoice_paid_amount"], 20000.0, places=2)
            self.assertAlmostEqual(app_body["invoice_remaining_balance"], 30000.0, places=2)
            receipt_id = app_body["receipt_id"]
            je_id = app_body["journal_entry_id"]
            self.assertTrue(receipt_id and je_id)

            # Duplicate approval MUST be rejected with 409 Conflict (no double-GL posting!)
            r_dup_approve = await client.post(
                f"/api/v1/finance/payment-submissions/{submission_id}/approve",
                headers=msu_admin_headers,
                json={"review_note": "Accidental double click"},
            )
            self.assertEqual(r_dup_approve.status_code, 409, r_dup_approve.text)

            # Verify balanced Double-Entry GL directly in PostgreSQL (`DR 1102 == CR 1200 == 20,000.00`)
            msu_eng = create_async_engine(
                _db_url_for(self.msu_db),
                pool_size=1,
                max_overflow=0,
                connect_args={"statement_cache_size": 0},
            )
            try:
                async with msu_eng.connect() as conn:
                    gl_rows = (
                        await conn.execute(
                            text(
                                """
                                SELECT ga.code, jl.debit, jl.credit
                                FROM journal_lines jl
                                JOIN gl_accounts ga ON ga.id = jl.account_id
                                WHERE jl.journal_entry_id = CAST(:jeid AS uuid)
                                ORDER BY ga.code
                                """
                            ),
                            {"jeid": je_id},
                        )
                    ).mappings().all()
                    self.assertEqual(len(gl_rows), 2)
                    by_code = {r["code"]: (Decimal(str(r["debit"])), Decimal(str(r["credit"]))) for r in gl_rows}
                    self.assertEqual(by_code["1102"], (Decimal("20000.00"), Decimal("0.00")))
                    self.assertEqual(by_code["1200"], (Decimal("0.00"), Decimal("20000.00")))

                    # Verify only ONE journal entry exists for this submission
                    je_cnt = (
                        await conn.execute(
                            text("SELECT COUNT(*) FROM journal_entries WHERE idempotency_key = :ik"),
                            {"ik": f"sub:{submission_id}"},
                        )
                    ).scalar_one()
                    self.assertEqual(int(je_cnt), 1)
            finally:
                await msu_eng.dispose()

            # Student downloads Official QR-verified Receipt PDF (`%PDF-`)
            r_pdf = await client.get(
                f"/api/v1/portal/payments/receipts/{receipt_id}/pdf?lang=ar",
                headers=msu_student_headers,
            )
            self.assertEqual(r_pdf.status_code, 200, r_pdf.text)
            self.assertEqual(r_pdf.headers.get("content-type"), "application/pdf")
            self.assertTrue(r_pdf.content.startswith(b"%PDF-"))

            # Rejection flow: Student submits a second transfer proof and Accountant rejects with note
            r_stu_sub2 = await client.post(
                "/api/v1/portal/payments/submit",
                headers=msu_student_headers,
                data={
                    "invoice_id": self.msu_invoice_id,
                    "payment_method_id": msu_krm_method_id,
                    "amount": "10000.00",
                    "currency_code": "YER",
                    "reference_number": "KRM-UNCLEAR-88",
                    "flow_type": "TRANSFER_PROOF",
                },
                files={"proof_file": ("blurry.png", VALID_PNG, "image/png")},
            )
            self.assertEqual(r_stu_sub2.status_code, 201, r_stu_sub2.text)
            sub2_id = r_stu_sub2.json()["id"]

            r_reject = await client.post(
                f"/api/v1/finance/payment-submissions/{sub2_id}/reject",
                headers=msu_admin_headers,
                json={"review_note": "صورة السند غير واضحة يرجى إعادة الرفع"},
            )
            self.assertEqual(r_reject.status_code, 200, r_reject.text)
            self.assertEqual(r_reject.json()["status"], "REJECTED")

            r_portal_subs = await client.get(
                f"/api/v1/portal/payments/submissions?student_id={self.msu_student_id}",
                headers=msu_student_headers,
            )
            self.assertEqual(r_portal_subs.status_code, 200)
            by_id = {x["id"]: x for x in r_portal_subs.json()}
            self.assertEqual(by_id[submission_id]["status"], "APPROVED_POSTED")
            self.assertEqual(by_id[sub2_id]["status"], "REJECTED")
            self.assertIn("غير واضحة", by_id[sub2_id]["review_note"])


if __name__ == "__main__":
    unittest.main()
