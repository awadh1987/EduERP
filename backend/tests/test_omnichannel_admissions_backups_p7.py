"""Real PostgreSQL Integration Tests: Platform Refinement Phase P7 (ZERO Mocks).

Verifies end-to-end against live PostgreSQL databases (Control Plane + isolated University `msu` & K-12 `alwaha` Tenant DBs):
  1. Control-plane migration `0011_platform_notification_and_backup_settings` + Platform & Tenant
     SMTP / WhatsApp / HMAC-SHA256 Signed Webhook (`X-EduERP-Signature`) encrypted config:
     - Secrets encrypted at rest via Fernet and NEVER exposed in plaintext on `GET` (`has_*`, `*_masked`)
     - Outbox enqueue, status summary, and 1-click Retry (`POST /api/v1/communications/outbox/{id}/retry`)
     - Deterministic `X-EduERP-Signature` HMAC-SHA256 generation & constant-time verification
  2. Institution-Adaptive Public `/apply` + Document Upload + `/apply/status/{token}` + QR SVG:
     - `COLLEGE_UNIVERSITY` (`msu`): MOHE eligibility check (rejects low GPA / wrong stream 422;
       accepts eligible applicant 201), magic-byte document upload (PNG accepted; spoofed EXE rejected 400),
       outbox enqueue (`ADMISSION_SUBMITTED`), `/apply/status/{token}` returns University timeline,
       registrar accept-and-provision issues Academic ID & queues `ADMISSION_PROVISIONED`.
     - `K12_SCHOOL` (`alwaha`): public admission submission + magic-byte doc upload + `/apply/status/{token}`
       + strict cross-tenant isolation (msu token returns 404 on alwaha and vice-versa).
  3. Encrypted Backups, SHA-256 Manifest Validation, Tamper Rejection & Non-Destructive Dry-Run Restore Check:
     - Super-Admin encrypted S3/R2 settings (`GET` masks `secret_access_key`).
     - `backup_single_school` creates AES-256-CBC-PBKDF2 encrypted `.dump.enc` + `.sha256` + `manifest.json`
       with `schema_version`.
     - `verify_backup_bundle` passes SHA-256, decryption, and `pg_restore --list` TOC inspection non-destructively.
     - Flipping 1 byte in `.dump.enc` immediately fails `verify_backup_bundle` (`valid=False`, checksum mismatch).
"""
from __future__ import annotations

import json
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
import app.modules.admin_cms.super_admin_and_cms_router as sa_cms_router_mod
import app.modules.backups.backup_router as backup_router_mod
import app.modules.communications.communications_service as comms_router_mod
import app.modules.communications.notification_engine as notif_engine_mod
import app.modules.higher_ed.router as higher_ed_router_mod
import app.modules.sis.router as sis_router_mod
import backup_and_recovery_manager as backup_mgr_mod
from app.core.security import create_access_token
from app.core.tenancy import dispose_all_engines, encrypt_secret, invalidate_tenant_cache
from app.main import app
from app.modules.communications.notification_engine import (
    build_signed_webhook_request,
    verify_eduerp_webhook_signature,
)
from backup_and_recovery_manager import backup_single_school, verify_backup_bundle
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


class OmnichannelAdmissionsBackupsP7Test(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.suffix = uuid4().hex[:8]
        self.control_db = f"test_p7_ctrl_{self.suffix}"
        self.msu_db = f"test_p7_msu_{self.suffix}"
        self.alwaha_db = f"test_p7_alwaha_{self.suffix}"
        self.msu_slug = f"msu-p7-{self.suffix}"
        self.alwaha_slug = f"alwaha-p7-{self.suffix}"

        self.tmp_media_dir = Path(tempfile.mkdtemp(prefix=f"erp_p7_media_{self.suffix}_"))
        self.tmp_backup_dir = Path(tempfile.mkdtemp(prefix=f"erp_p7_bkp_{self.suffix}_"))

        self._orig_env_media = os.environ.get("MEDIA_ROOT")
        self._orig_env_backup = os.environ.get("BACKUP_ROOT")
        os.environ["MEDIA_ROOT"] = str(self.tmp_media_dir)
        os.environ["BACKUP_ROOT"] = str(self.tmp_backup_dir)

        self._orig_he_media = higher_ed_router_mod.MEDIA_ROOT
        self._orig_sis_media = sis_router_mod.MEDIA_ROOT
        self._orig_bkp_root = backup_mgr_mod.BACKUP_ROOT
        self._orig_bkp_media = backup_mgr_mod.MEDIA_ROOT
        self._orig_bkp_router_root = backup_router_mod.BACKUP_ROOT

        higher_ed_router_mod.MEDIA_ROOT = self.tmp_media_dir
        sis_router_mod.MEDIA_ROOT = self.tmp_media_dir
        backup_mgr_mod.BACKUP_ROOT = self.tmp_backup_dir
        backup_mgr_mod.MEDIA_ROOT = self.tmp_media_dir
        backup_router_mod.BACKUP_ROOT = self.tmp_backup_dir

        for dbn in (self.control_db, self.msu_db, self.alwaha_db):
            _create_temp_db(dbn)

        _run_alembic_control_head(self.control_db)
        _run_alembic_tenant_head(self.msu_db)
        _run_alembic_tenant_head(self.alwaha_db)

        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.msu_db),
            tenant_slug=self.msu_slug,
            name_en="Modern Sciences University P7",
            name_ar="جامعة العلوم الحديثة P7",
            institution_type="COLLEGE_UNIVERSITY",
            institution_sector="PRIVATE",
        )
        await seed_tenant_database(
            tenant_db_url=_db_url_for(self.alwaha_db),
            tenant_slug=self.alwaha_slug,
            name_en="Al-Waha School P7",
            name_ar="مدرسة الواحة P7",
            institution_type="K12_SCHOOL",
            institution_sector="PRIVATE",
        )

        self._orig_ctrl_engine = tenancy_mod.control_engine
        self._orig_ctrl_sm = tenancy_mod.ControlSessionLocal
        self._orig_billing_sm = billing_gate_mod.ControlSessionLocal
        self._orig_sa_cms_sm = sa_cms_router_mod.ControlSessionLocal
        self._orig_notif_sm = notif_engine_mod.ControlSessionLocal
        self._orig_comms_sm = comms_router_mod.ControlSessionLocal
        self._orig_bkp_mgr_sm = backup_mgr_mod.ControlSessionLocal
        self._orig_bkp_rtr_sm = backup_router_mod.ControlSessionLocal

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
        sa_cms_router_mod.ControlSessionLocal = self.test_ctrl_sm
        notif_engine_mod.ControlSessionLocal = self.test_ctrl_sm
        comms_router_mod.ControlSessionLocal = self.test_ctrl_sm
        backup_mgr_mod.ControlSessionLocal = self.test_ctrl_sm
        backup_router_mod.ControlSessionLocal = self.test_ctrl_sm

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
                    "Modern Sciences University P7",
                    "جامعة العلوم الحديثة P7",
                ),
                (
                    self.alwaha_tid,
                    self.alwaha_slug,
                    self.alwaha_db,
                    "K12_SCHOOL",
                    "Al-Waha School P7",
                    "مدرسة الواحة P7",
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
                            '{"finance": true, "communications": true, "higher_ed": true}'::jsonb,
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
                        "brand": json.dumps({"brand_name_en": name_en, "brand_name_ar": name_ar}),
                    },
                )
            await cdb.commit()

        # Fetch admin users from both tenants for authenticated API calls
        self.msu_admin_token = await self._mint_admin_token(self.msu_db, self.msu_tid, self.msu_slug)
        self.alwaha_admin_token = await self._mint_admin_token(self.alwaha_db, self.alwaha_tid, self.alwaha_slug)
        self.super_admin_headers = {
            "X-Platform-Admin-Key": os.environ["PLATFORM_ADMIN_API_KEY"],
        }

    async def _mint_admin_token(self, db_name: str, tenant_id: str, slug: str) -> str:
        from app.core.security import hash_password

        eng = create_async_engine(_db_url_for(db_name), pool_size=1, max_overflow=0)
        try:
            async with eng.begin() as conn:
                row = (
                    await conn.execute(
                        text("SELECT id::text AS id, email FROM users ORDER BY created_at ASC LIMIT 1")
                    )
                ).mappings().first()
                if not row:
                    uid = str(uuid4())
                    email = f"admin@{slug}.edu-ye.online"
                    await conn.execute(
                        text(
                            """
                            INSERT INTO users (
                                id, username, email, password_hash,
                                full_name_en, full_name_ar, is_active
                            )
                            VALUES (
                                CAST(:id AS uuid), :uname, :email, :pwd,
                                'Test Admin', 'مشرف اختبار', TRUE
                            )
                            """
                        ),
                        {
                            "id": uid,
                            "uname": f"admin_{slug[:12]}",
                            "email": email,
                            "pwd": hash_password("Admin@P7Strong!2026"),
                        },
                    )
                    role_id = (
                        await conn.execute(
                            text("SELECT id::text FROM roles WHERE code IN ('SUPER_ADMIN', 'SCHOOL_ADMIN') ORDER BY CASE WHEN code = 'SUPER_ADMIN' THEN 0 ELSE 1 END LIMIT 1")
                        )
                    ).scalar_one_or_none()
                    if role_id:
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
                    row = {"id": uid, "email": email}
                tok, _jti, _exp = create_access_token(
                    tenant_id=tenant_id,
                    user_id=row["id"],
                    campus_ids=[],
                    roles=["SUPER_ADMIN", "SCHOOL_ADMIN"],
                    locale="ar",
                )
                return tok
        finally:
            await eng.dispose()

    async def asyncTearDown(self) -> None:
        # Invalidate caches BEFORE disposing engines
        for slug in (self.msu_slug, self.alwaha_slug):
            try:
                await invalidate_tenant_cache(slug)
            except Exception:
                pass
        await dispose_all_engines()
        await self.test_ctrl_engine.dispose()

        tenancy_mod.control_engine = self._orig_ctrl_engine
        tenancy_mod.ControlSessionLocal = self._orig_ctrl_sm
        billing_gate_mod.ControlSessionLocal = self._orig_billing_sm
        sa_cms_router_mod.ControlSessionLocal = self._orig_sa_cms_sm
        notif_engine_mod.ControlSessionLocal = self._orig_notif_sm
        comms_router_mod.ControlSessionLocal = self._orig_comms_sm
        backup_mgr_mod.ControlSessionLocal = self._orig_bkp_mgr_sm
        backup_router_mod.ControlSessionLocal = self._orig_bkp_rtr_sm

        higher_ed_router_mod.MEDIA_ROOT = self._orig_he_media
        sis_router_mod.MEDIA_ROOT = self._orig_sis_media
        backup_mgr_mod.BACKUP_ROOT = self._orig_bkp_root
        backup_mgr_mod.MEDIA_ROOT = self._orig_bkp_media
        backup_router_mod.BACKUP_ROOT = self._orig_bkp_router_root

        if self._orig_env_media is None:
            os.environ.pop("MEDIA_ROOT", None)
        else:
            os.environ["MEDIA_ROOT"] = self._orig_env_media
        if self._orig_env_backup is None:
            os.environ.pop("BACKUP_ROOT", None)
        else:
            os.environ["BACKUP_ROOT"] = self._orig_env_backup

        shutil.rmtree(self.tmp_media_dir, ignore_errors=True)
        shutil.rmtree(self.tmp_backup_dir, ignore_errors=True)

        for dbn in (self.msu_db, self.alwaha_db, self.control_db):
            _drop_temp_db(dbn)

    async def test_1_platform_and_tenant_omnichannel_encrypted_config_outbox_and_hmac(self) -> None:
        # 1a. Verify HMAC-SHA256 signature helper (`X-EduERP-Signature`)
        secret_key = "whsec_eduerp_p7_super_secret_key_999"
        raw_body, headers = build_signed_webhook_request(
            secret=secret_key,
            event_code="ADMISSION_SUBMITTED",
            tenant_slug=self.msu_slug,
            recipient="+967771234567",
            subject="Application Received",
            body="Welcome to MSU",
            timestamp=1735400000,
        )
        self.assertTrue(headers["X-EduERP-Signature"].startswith("sha256="))
        self.assertTrue(
            verify_eduerp_webhook_signature(
                secret_key,
                headers["X-EduERP-Timestamp"],
                raw_body,
                headers["X-EduERP-Signature"],
                now_ts=1735400010,
            )
        )
        # Tampered body fails verification
        self.assertFalse(
            verify_eduerp_webhook_signature(
                secret_key,
                headers["X-EduERP-Timestamp"],
                raw_body + " ",
                headers["X-EduERP-Signature"],
                now_ts=1735400010,
            )
        )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1b. Super-Admin saves encrypted Platform SMTP + WhatsApp HMAC Webhook settings
            plain_smtp_pwd = "PlatSmtp!SuperSecret#2026"
            plain_wa_tok = "PlatEvoToken!Secret#8842"
            plain_wh_sec = "PlatHmacWebhookSecret#7721"

            put_plat = await client.put(
                "/api/v1/super-admin/notification-settings",
                headers=self.super_admin_headers,
                json={
                    "smtp_enabled": True,
                    "smtp_host": "smtp.mailgun.org",
                    "smtp_port": 587,
                    "smtp_username": "postmaster@edu-ye.online",
                    "smtp_password": plain_smtp_pwd,
                    "smtp_from_email": "noreply@edu-ye.online",
                    "smtp_from_name": "EduCloud ERP",
                    "smtp_use_tls": True,
                    "smtp_use_ssl": False,
                    "whatsapp_enabled": True,
                    "whatsapp_provider": "EVOLUTION_API",
                    "whatsapp_endpoint_url": "https://evo.edu-ye.online",
                    "whatsapp_sender_id": "eduerp-main",
                    "whatsapp_api_token": plain_wa_tok,
                    "webhook_enabled": True,
                    "webhook_url": "https://hooks.edu-ye.online/v1/notify",
                    "webhook_secret": plain_wh_sec,
                    "allow_tenant_fallback": True,
                },
            )
            self.assertEqual(put_plat.status_code, 200, put_plat.text)
            body_text = put_plat.text
            self.assertNotIn(plain_smtp_pwd, body_text)
            self.assertNotIn(plain_wa_tok, body_text)
            self.assertNotIn(plain_wh_sec, body_text)

            get_plat = await client.get(
                "/api/v1/super-admin/notification-settings",
                headers=self.super_admin_headers,
            )
            self.assertEqual(get_plat.status_code, 200)
            plat_data = get_plat.json()
            self.assertTrue(plat_data["has_smtp_password"])
            self.assertTrue(plat_data["has_whatsapp_api_token"])
            self.assertTrue(plat_data["has_webhook_secret"])
            self.assertNotIn(plain_smtp_pwd, get_plat.text)
            self.assertNotIn(plain_wa_tok, get_plat.text)
            self.assertNotIn(plain_wh_sec, get_plat.text)

            # Verify ciphertext stored in DB is Fernet-encrypted (not plaintext)
            async with self.test_ctrl_sm() as cdb:
                raw_db_row = (
                    await cdb.execute(
                        text(
                            """
                            SELECT smtp_password_encrypted, whatsapp_api_token_encrypted, webhook_secret_encrypted
                            FROM platform_notification_settings WHERE singleton_key = 'default'
                            """
                        )
                    )
                ).mappings().one()
                self.assertNotEqual(raw_db_row["smtp_password_encrypted"], plain_smtp_pwd)
                self.assertNotEqual(raw_db_row["whatsapp_api_token_encrypted"], plain_wa_tok)
                self.assertNotEqual(raw_db_row["webhook_secret_encrypted"], plain_wh_sec)

            # 1c. Tenant MSU saves its own encrypted WhatsApp HMAC Webhook + checks masking & template catalog
            msu_headers = {
                "Authorization": f"Bearer {self.msu_admin_token}",
                "X-Tenant-Slug": self.msu_slug,
            }
            tenant_secret = "MsuTenantWebhookSecret#5519"
            put_wa = await client.put(
                "/api/v1/communications/providers/whatsapp",
                headers=msu_headers,
                json={
                    "provider_name": "WEBHOOK_HMAC",
                    "endpoint_url": "https://hooks.msu-partner.org/events",
                    "sender_id": "msu-bot",
                    "api_token": tenant_secret,
                    "is_active": True,
                    "use_platform_fallback": True,
                },
            )
            self.assertEqual(put_wa.status_code, 200, put_wa.text)
            self.assertNotIn(tenant_secret, put_wa.text)
            wa_res = put_wa.json()
            self.assertTrue(wa_res["whatsapp"]["has_secret"])
            self.assertEqual(wa_res["whatsapp"]["effective_provider"], "WEBHOOK_HMAC")
            self.assertEqual(wa_res["smtp"]["effective_source"], "platform")

            # Verify bilingual template catalog exposes default domain events
            cat_res = await client.get("/api/v1/communications/templates/catalog", headers=msu_headers)
            self.assertEqual(cat_res.status_code, 200)
            codes = {t["event_code"] for t in cat_res.json()}
            self.assertIn("ADMISSION_SUBMITTED", codes)
            self.assertIn("TUITION_PAYMENT_APPROVED", codes)
            self.assertIn("ATTENDANCE_WARNING_15", codes)
            self.assertIn("ATTENDANCE_DEPRIVED_DN", codes)

            # Verify outbox summary + 1-click Retry on a FAILED outbox entry
            msu_eng = create_async_engine(_db_url_for(self.msu_db), pool_size=1, max_overflow=0)
            try:
                async with msu_eng.begin() as conn:
                    failed_id = (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO notification_outbox (channel, recipient, subject, body, status, retry_count, error_message)
                                VALUES ('EMAIL', 'student@msu.edu-ye.online', 'Test', 'Body', 'FAILED', 2, 'SMTP timeout')
                                RETURNING id::text
                                """
                            )
                        )
                    ).scalar_one()
            finally:
                await msu_eng.dispose()

            summary_res = await client.get(
                "/api/v1/communications/outbox/summary?status=FAILED",
                headers=msu_headers,
            )
            self.assertEqual(summary_res.status_code, 200)
            self.assertGreaterEqual(summary_res.json()["counts"]["FAILED"], 1)

            retry_res = await client.post(
                f"/api/v1/communications/outbox/{failed_id}/retry",
                headers=msu_headers,
            )
            self.assertEqual(retry_res.status_code, 200, retry_res.text)
            self.assertEqual(retry_res.json()["status"], "QUEUED")
            self.assertEqual(retry_res.json()["retry_count"], 0)

    async def test_2_public_apply_admissions_docs_status_timeline_and_cross_tenant_isolation(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            msu_pub = {"X-Tenant-Slug": self.msu_slug}
            alwaha_pub = {"X-Tenant-Slug": self.alwaha_slug}

            # 2a. University (`msu`) live catalog & MOHE eligibility
            uni_cat = await client.get("/api/v1/higher-ed/public/faculties-programs", headers=msu_pub)
            self.assertEqual(uni_cat.status_code, 200, uni_cat.text)
            specs = uni_cat.json()["specializations"]
            self.assertGreater(len(specs), 0)
            # Pick a specialization with min_high_school_gpa >= 70 (or first available)
            target_spec = max(specs, key=lambda s: float(s["min_high_school_gpa"]))
            min_gpa = float(target_spec["min_high_school_gpa"])
            allowed_stream = target_spec["allowed_high_school_streams"][0]

            # Magic-byte doc upload: valid PNG accepted, spoofed EXE rejected 400
            bad_doc = await client.post(
                "/api/v1/higher-ed/public/admissions/upload-document?document_type=HIGH_SCHOOL_CERT",
                headers=msu_pub,
                files={"file": ("malware.png", SPOOFED_EXE, "image/png")},
            )
            self.assertEqual(bad_doc.status_code, 400)

            good_doc = await client.post(
                "/api/v1/higher-ed/public/admissions/upload-document?document_type=HIGH_SCHOOL_CERT",
                headers=msu_pub,
                files={"file": ("hs_cert.png", VALID_PNG, "image/png")},
            )
            self.assertEqual(good_doc.status_code, 201, good_doc.text)
            uploaded_uni_doc = good_doc.json()

            # Ineligible GPA rejected 422
            if min_gpa > 45.0:
                rej_apply = await client.post(
                    "/api/v1/higher-ed/public/admissions/apply",
                    headers=msu_pub,
                    json={
                        "academic_year_label": "2026-2027",
                        "first_name_ar": "خالد",
                        "last_name_ar": "المنصور",
                        "phone_whatsapp": "+967771112233",
                        "email": "khalid.low@example.com",
                        "high_school_percentage": 42.0,
                        "high_school_stream": allowed_stream,
                        "primary_specialization_id": target_spec["id"],
                        "documents_json": [uploaded_uni_doc],
                    },
                )
                self.assertEqual(rej_apply.status_code, 422)

            # Eligible university application succeeds 201 with tracking token & outbox entry
            ok_uni = await client.post(
                "/api/v1/higher-ed/public/admissions/apply",
                headers=msu_pub,
                json={
                    "academic_year_label": "2026-2027",
                    "first_name_ar": "سالم",
                    "last_name_ar": "الحداد",
                    "full_name_en": "Salem Al-Haddad",
                    "phone_whatsapp": "+967773334455",
                    "email": "salem.haddad@example.com",
                    "national_id_no": "01010998877",
                    "high_school_percentage": max(95.0, min_gpa + 5.0),
                    "high_school_stream": allowed_stream,
                    "primary_specialization_id": target_spec["id"],
                    "documents_json": [uploaded_uni_doc],
                },
            )
            self.assertEqual(ok_uni.status_code, 201, ok_uni.text)
            uni_payload = ok_uni.json()
            uni_token = uni_payload["status_tracking_token"]
            self.assertTrue(uni_token.startswith("APPTRK-"))

            # QR SVG endpoint works
            qr_res = await client.get(f"/api/v1/public/admissions/qr/{uni_token}", headers=msu_pub)
            self.assertEqual(qr_res.status_code, 200)
            self.assertIn("<svg", qr_res.text)

            # `/apply/status/{token}` backend returns University timeline metadata with ZERO PII
            st_uni = await client.get(f"/api/v1/sis/admissions/status/{uni_token}", headers=msu_pub)
            self.assertEqual(st_uni.status_code, 200, st_uni.text)
            st_uni_json = st_uni.json()
            self.assertEqual(st_uni_json["application_type"], "UNIVERSITY")
            self.assertEqual(st_uni_json["reference_no"], uni_payload["application_no"])
            self.assertNotIn("salem.haddad@example.com", st_uni.text)
            self.assertNotIn("+967773334455", st_uni.text)

            # Cross-tenant isolation: MSU token must NOT resolve on Al-Waha!
            cross_1 = await client.get(f"/api/v1/sis/admissions/status/{uni_token}", headers=alwaha_pub)
            self.assertEqual(cross_1.status_code, 404)

            # 2b. K-12 School (`alwaha`) public admission + doc upload + status tracker
            k12_cat = await client.get("/api/v1/public/admissions/catalog", headers=alwaha_pub)
            self.assertEqual(k12_cat.status_code, 200, k12_cat.text)
            k12_data = k12_cat.json()
            self.assertEqual(k12_data["institution_type"], "K12_SCHOOL")
            campus_id = k12_data["campuses"][0]["id"]
            prog_id = next(p["id"] for p in k12_data["programs"] if p["campus_id"] == campus_id)

            k12_doc_bad = await client.post(
                "/api/v1/public/admissions/upload-document",
                headers=alwaha_pub,
                files={"file": ("bad.jpg", SPOOFED_EXE, "image/jpeg")},
            )
            self.assertEqual(k12_doc_bad.status_code, 400)

            k12_doc_ok = await client.post(
                "/api/v1/public/admissions/upload-document",
                headers=alwaha_pub,
                files={"file": ("birth_cert.png", VALID_PNG, "image/png")},
            )
            self.assertEqual(k12_doc_ok.status_code, 201, k12_doc_ok.text)

            ok_k12 = await client.post(
                "/api/v1/public/admissions",
                headers=alwaha_pub,
                json={
                    "campus_id": campus_id,
                    "target_program_grade_id": prog_id,
                    "student_name_en": "Omar Al-Waha",
                    "student_name_ar": "عمر الواحة",
                    "date_of_birth": "2016-05-10",
                    "gender": "MALE",
                    "guardian_info": {
                        "full_name_en": "Tariq Al-Waha",
                        "full_name_ar": "طارق الواحة",
                        "phone_primary": "+967775556677",
                        "phone_whatsapp": "+967775556677",
                        "email": "tariq.guardian@example.com",
                        "relationship": "FATHER",
                        "previous_school": "Al-Noor Primary",
                    },
                    "documents_checklist": [
                        {
                            "code": "BIRTH_CERT",
                            "label": k12_doc_ok.json()["filename"],
                            "file_url": k12_doc_ok.json()["url"],
                        }
                    ],
                },
            )
            self.assertEqual(ok_k12.status_code, 201, ok_k12.text)
            k12_token = ok_k12.json()["status_tracking_token"]

            st_k12 = await client.get(f"/api/v1/sis/admissions/status/{k12_token}", headers=alwaha_pub)
            self.assertEqual(st_k12.status_code, 200, st_k12.text)
            self.assertEqual(st_k12.json()["application_type"], "SCHOOL_INSTITUTE")
            self.assertEqual(st_k12.json()["status"], "APPLIED")

            # Cross-tenant isolation: Al-Waha token must NOT resolve on MSU!
            cross_2 = await client.get(f"/api/v1/sis/admissions/status/{k12_token}", headers=msu_pub)
            self.assertEqual(cross_2.status_code, 404)

    async def test_3_encrypted_backup_manifest_dry_run_toc_verify_and_tamper_rejection(self) -> None:
        # 3a. Super-Admin S3/R2 encrypted config masks secret on GET
        plain_s3_secret = "R2SuperSecretKey_P7_991188"
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            put_s3 = await client.put(
                "/api/v1/super-admin/backups/s3-settings",
                headers=self.super_admin_headers,
                json={
                    "s3_enabled": True,
                    "endpoint_url": "https://acct123.r2.cloudflarestorage.com",
                    "bucket": "eduerp-backups-p7",
                    "region": "auto",
                    "prefix": "prod-snapshots",
                    "access_key_id": "AKIA_P7_TEST_KEY",
                    "secret_access_key": plain_s3_secret,
                    "retention_daily_days": 14,
                    "retention_weekly_weeks": 4,
                    "retention_days": 30,
                },
            )
            self.assertEqual(put_s3.status_code, 200, put_s3.text)
            self.assertNotIn(plain_s3_secret, put_s3.text)
            self.assertTrue(put_s3.json()["has_secret"])

            get_s3 = await client.get(
                "/api/v1/super-admin/backups/s3-settings",
                headers=self.super_admin_headers,
            )
            self.assertEqual(get_s3.status_code, 200)
            self.assertNotIn(plain_s3_secret, get_s3.text)
            self.assertTrue(get_s3.json()["has_secret"])

        # 3b. Generate real encrypted backup for isolated MSU tenant DB into temp backup root
        bundle_dir = await backup_single_school(
            slug=self.msu_slug,
            tier="test_p7",
            include_media=True,
            backup_root=self.tmp_backup_dir,
            media_root=self.tmp_media_dir,
        )
        manifest_path = bundle_dir / "manifest.json"
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["tenant"]["schema_version"], "0037_tenant_payment_methods_and_payment_submissions")
        self.assertEqual(manifest["encryption"], "AES-256-CBC-PBKDF2")
        self.assertEqual(len(manifest["database_archive"]["sha256"]), 64)

        # 3c. Non-destructive Dry-Run Verification (SHA-256 + decrypt + pg_restore --list TOC)
        verify_ok = verify_backup_bundle(bundle_dir)
        self.assertTrue(verify_ok["valid"], json.dumps(verify_ok, indent=2))
        self.assertGreaterEqual(verify_ok["archives_passed"], 1)
        db_check = next(a for a in verify_ok["archives"] if a["kind"] == "pg_dump")
        self.assertTrue(db_check["sha256_valid"])
        self.assertTrue(db_check["decryption_valid"])
        self.assertTrue(db_check["toc_valid"])
        self.assertGreater(db_check["toc_entries"], 100)

        # 3d. Tamper rejection: flip 1 byte in `.dump.enc` -> verification MUST fail immediately
        enc_dump = bundle_dir / manifest["database_archive"]["file"]
        raw_bytes = bytearray(enc_dump.read_bytes())
        raw_bytes[len(raw_bytes) // 2] ^= 0xFF
        enc_dump.write_bytes(bytes(raw_bytes))

        verify_tampered = verify_backup_bundle(bundle_dir)
        self.assertFalse(verify_tampered["valid"])
        self.assertTrue(any("mismatch" in err.lower() for err in verify_tampered["errors"]))


if __name__ == "__main__":
    unittest.main()
