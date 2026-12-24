# AI Studio Starter Files Bundle (`school-erp-saas`)

> **Purpose:** Consolidated, text-native Markdown bundle of all 10 attached starter files for **Google AI Studio** (which rejects raw `.sql`, `.sh`, or `.example` uploads). Every file below is included verbatim with its exact target monorepo path under `school-erp-saas/`.

## File Index & Target Paths
1. `backend/alembic_tenant/versions/0002_cms_comms_and_audit.sql`
2. `backend/backup_all_tenants.py`
3. `backend/backup_and_recovery_manager.py`
4. `backend/app/modules/backups/backup_router.py`
5. `backend/app/modules/branding/branding_router.py`
6. `backend/.env.example`
7. `frontend/src/components/public/SchoolLandingPage.tsx`
8. `backend/seed_tenant.py` *(from `seed_tenant (1).py`)*
9. `deploy/setup_backup_cron.sh`
10. `frontend/src/components/super-admin/SuperAdminDashboard.tsx`

---

## 1. `backend/alembic_tenant/versions/0002_cms_comms_and_audit.sql`

```sql
-- ============================================================================
-- Migration: 0002_cms_comms_and_audit.sql
-- Scope: Isolated School Tenant Database (tenant_{school_id})
-- Description: Adds client-first omnichannel communications, standalone school
--              landing page CMS, per-school media manager, Maker-Checker
--              approvals, and immutable financial/academic audit logs.
-- ============================================================================

BEGIN;

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ----------------------------------------------------------------------------
-- 1. Client-First Omnichannel Communications (WhatsApp, SMS, Email, Push)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS communication_channels (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel VARCHAR(20) UNIQUE NOT NULL,        -- 'WHATSAPP', 'SMS', 'EMAIL', 'PUSH'
    provider_name VARCHAR(60) NOT NULL,         -- 'META_WHATSAPP', 'TWILIO', 'LOCAL_HTTP_SMS', 'SMTP', 'FCM'
    endpoint_url TEXT,
    sender_id VARCHAR(100),
    api_key_encrypted TEXT,
    extra_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS communication_templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_code VARCHAR(60) NOT NULL,            -- 'ABSENCE_ALERT', 'FEE_RECEIPT', 'FEE_REMINDER', 'EXAM_PUBLISHED'
    channel VARCHAR(20) NOT NULL,               -- 'WHATSAPP', 'SMS', 'EMAIL', 'PUSH'
    subject_en VARCHAR(255),
    subject_ar VARCHAR(255),
    body_en TEXT NOT NULL,
    body_ar TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (event_code, channel)
);

CREATE TABLE IF NOT EXISTS notification_outbox (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel VARCHAR(20) NOT NULL,
    recipient VARCHAR(255) NOT NULL,
    subject VARCHAR(255),
    body TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'QUEUED', -- 'QUEUED', 'SENT', 'DELIVERED', 'FAILED'
    retry_count INT NOT NULL DEFAULT 0,
    provider_message_id VARCHAR(150),
    error_message TEXT,
    scheduled_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sent_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_notification_outbox_queue
    ON notification_outbox (status, scheduled_at)
    WHERE status IN ('QUEUED', 'FAILED');

-- ----------------------------------------------------------------------------
-- 2. Standalone School Public Landing Page (CMS)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS school_landing_pages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campus_id UUID UNIQUE REFERENCES campuses(id) ON DELETE CASCADE, -- NULL = Main school site
    hero_title_en VARCHAR(255) NOT NULL,
    hero_title_ar VARCHAR(255) NOT NULL,
    hero_subtitle_en TEXT,
    hero_subtitle_ar TEXT,
    about_en TEXT,
    about_ar TEXT,
    admissions_open BOOLEAN NOT NULL DEFAULT TRUE,
    sections_json JSONB NOT NULL DEFAULT '[]'::jsonb,   -- Gallery, Programs, News, Testimonials
    contact_json JSONB NOT NULL DEFAULT '{}'::jsonb,    -- Phone, WhatsApp, Email, Map coordinates, Socials
    seo_meta_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_published BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ----------------------------------------------------------------------------
-- 3. Per-School Media Control Plane
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS media_assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    folder VARCHAR(60) NOT NULL DEFAULT 'general',      -- 'branding', 'admissions', 'lms', 'receipts', 'cms'
    original_filename VARCHAR(255) NOT NULL,
    public_url TEXT NOT NULL,
    mime_type VARCHAR(100) NOT NULL,
    size_bytes BIGINT NOT NULL DEFAULT 0,
    checksum_sha256 VARCHAR(64),
    uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_media_assets_folder ON media_assets (folder, created_at DESC);

-- ----------------------------------------------------------------------------
-- 4. Maker-Checker Dual Approval Workflow (Sensitive Financial/Academic Actions)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS approval_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campus_id UUID REFERENCES campuses(id) ON DELETE CASCADE,
    request_type VARCHAR(60) NOT NULL,          -- 'FEE_DISCOUNT', 'RECEIPT_VOID', 'GRADE_OVERRIDE', 'PAYROLL_APPROVE'
    target_table VARCHAR(100) NOT NULL,
    target_id UUID NOT NULL,
    payload_json JSONB NOT NULL,
    reason TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING', -- 'PENDING', 'APPROVED', 'REJECTED'
    requested_by UUID NOT NULL REFERENCES users(id),
    reviewed_by UUID REFERENCES users(id),
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_approval_requests_status ON approval_requests (status, created_at DESC);

-- ----------------------------------------------------------------------------
-- 5. Immutable Financial & Academic Audit Trail
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_user_id UUID,
    actor_ip INET,
    action VARCHAR(20) NOT NULL,                -- 'INSERT', 'UPDATE', 'DELETE', 'APPROVE', 'LOGIN'
    entity_table VARCHAR(100) NOT NULL,
    entity_id UUID,
    old_values JSONB,
    new_values JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_entity ON audit_logs (entity_table, entity_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_logs_actor ON audit_logs (actor_user_id, created_at DESC);

-- Prevent UPDATE or DELETE on audit_logs to enforce immutability
CREATE OR REPLACE FUNCTION prevent_audit_log_modification()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only; UPDATE and DELETE operations are forbidden.';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;
CREATE TRIGGER trg_audit_logs_immutable
    BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW
    EXECUTE FUNCTION prevent_audit_log_modification();

-- Generic row-level audit trigger for sensitive tables
CREATE OR REPLACE FUNCTION record_row_audit_event()
RETURNS TRIGGER AS $$
DECLARE
    v_actor UUID;
    v_entity_id UUID;
BEGIN
    BEGIN
        v_actor := NULLIF(current_setting('app.current_user_id', TRUE), '')::UUID;
    EXCEPTION WHEN OTHERS THEN
        v_actor := NULL;
    END;

    IF TG_OP = 'DELETE' THEN
        v_entity_id := OLD.id;
        INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, old_values)
        VALUES (v_actor, 'DELETE', TG_TABLE_NAME, v_entity_id, to_jsonb(OLD));
        RETURN OLD;
    ELSIF TG_OP = 'UPDATE' THEN
        v_entity_id := NEW.id;
        INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, old_values, new_values)
        VALUES (v_actor, 'UPDATE', TG_TABLE_NAME, v_entity_id, to_jsonb(OLD), to_jsonb(NEW));
        RETURN NEW;
    ELSIF TG_OP = 'INSERT' THEN
        v_entity_id := NEW.id;
        INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, new_values)
        VALUES (v_actor, 'INSERT', TG_TABLE_NAME, v_entity_id, to_jsonb(NEW));
        RETURN NEW;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

-- Attach automatic audit triggers to critical financial & grading tables
DROP TRIGGER IF EXISTS trg_audit_student_invoices ON student_invoices;
CREATE TRIGGER trg_audit_student_invoices
    AFTER INSERT OR UPDATE OR DELETE ON student_invoices
    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

DROP TRIGGER IF EXISTS trg_audit_payment_receipts ON payment_receipts;
CREATE TRIGGER trg_audit_payment_receipts
    AFTER INSERT OR UPDATE OR DELETE ON payment_receipts
    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

DROP TRIGGER IF EXISTS trg_audit_journal_entries ON journal_entries;
CREATE TRIGGER trg_audit_journal_entries
    AFTER INSERT OR UPDATE OR DELETE ON journal_entries
    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

DROP TRIGGER IF EXISTS trg_audit_exam_results ON exam_results;
CREATE TRIGGER trg_audit_exam_results
    AFTER INSERT OR UPDATE OR DELETE ON exam_results
    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

-- ----------------------------------------------------------------------------
-- 6. Seed Default Bilingual Communication Templates
-- ----------------------------------------------------------------------------
INSERT INTO communication_templates (event_code, channel, subject_en, subject_ar, body_en, body_ar)
VALUES
(
    'ABSENCE_ALERT',
    'WHATSAPP',
    NULL,
    NULL,
    'Dear Parent, {{student_name}} was marked {{attendance_status}} today ({{date}}). Please contact the school administration if excused.',
    'ولي الأمر الفاضل، نود إشعاركم بأن الطالب/ة {{student_name}} تم تسجيله {{attendance_status}} اليوم ({{date}}). يرجى التواصل مع إدارة المدرسة في حال وجود عذر.'
),
(
    'FEE_RECEIPT',
    'WHATSAPP',
    NULL,
    NULL,
    'Payment Received: Receipt #{{receipt_no}} for {{student_name}} — Amount: {{amount}} {{currency}}. Remaining Balance: {{balance}} {{currency}}.',
    'إيصال سداد: تم استلام مبلغ {{amount}} {{currency}} للطالب/ة {{student_name}} بموجب سند رقم {{receipt_no}}. المتبقي: {{balance}} {{currency}}.'
),
(
    'FEE_REMINDER',
    'SMS',
    NULL,
    NULL,
    'Reminder: Tuition installment of {{amount}} {{currency}} for {{student_name}} is due on {{due_date}}.',
    'تذكير: قسط الرسوم الدراسية بمبلغ {{amount}} {{currency}} للطالب/ة {{student_name}} يستحق بتاريخ {{due_date}}.'
),
(
    'EXAM_PUBLISHED',
    'EMAIL',
    'Term Report Card Published — {{student_name}}',
    'تم إصدار كشف الدرجات — {{student_name}}',
    'Dear Parent, the academic report card for {{student_name}} ({{term_name}}) is now available on the parent portal.',
    'ولي الأمر الفاضل، تم نشر كشف درجات الطالب/ة {{student_name}} للفصل ({{term_name}}) على بوابة أولياء الأمور.'
)
ON CONFLICT (event_code, channel) DO NOTHING;

COMMIT;
```

---

## 2. `backend/backup_all_tenants.py`

```python
#!/usr/bin/env python3
"""
Automated Nightly Backup & Restore CLI for Multi-Tenant School ERP.
- Dumps `erp_control_plane` and every isolated school PostgreSQL database
  (both internal managed DBs and external dedicated DB hosts).
- Compresses with custom pg_dump format (-Fc), encrypts via AES-256 (Fernet/OpenSSL),
  and prunes backups older than RETENTION_DAYS.
- Supports single-school point-in-time restore (`restore --slug ... --file ...`).

Cron example (run daily at 02:30 AM):
30 2 * * * /opt/school-erp/.venv/bin/python /opt/school-erp/backend/backup_all_tenants.py backup >> /var/log/erp_backup.log 2>&1
"""
from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import text

from app.core.tenancy import ControlSessionLocal, decrypt_secret, settings

BACKUP_ROOT = Path(os.getenv("BACKUP_ROOT", "/var/backups/school-erp"))
RETENTION_DAYS = int(os.getenv("BACKUP_RETENTION_DAYS", "14"))
BACKUP_ENCRYPTION_PASSPHRASE = os.getenv(
    "BACKUP_ENCRYPTION_PASSPHRASE", settings.TENANT_DB_ENCRYPTION_KEY
)


def run_pg_dump_encrypted(
    *,
    host: str,
    port: int,
    db_name: str,
    db_user: str,
    db_password: str,
    output_enc_path: Path,
) -> None:
    output_enc_path.parent.mkdir(parents=True, exist_ok=True)
    raw_dump_path = output_enc_path.with_suffix("")  # .dump before .enc

    env = os.environ.copy()
    env["PGPASSWORD"] = db_password

    subprocess.run(
        [
            "pg_dump",
            "-h",
            host,
            "-p",
            str(port),
            "-U",
            db_user,
            "-Fc",
            "-f",
            str(raw_dump_path),
            db_name,
        ],
        env=env,
        check=True,
    )

    # Encrypt dump with AES-256-CBC + PBKDF2 via OpenSSL
    subprocess.run(
        [
            "openssl",
            "enc",
            "-aes-256-cbc",
            "-salt",
            "-pbkdf2",
            "-in",
            str(raw_dump_path),
            "-out",
            str(output_enc_path),
            "-pass",
            f"pass:{BACKUP_ENCRYPTION_PASSPHRASE}",
        ],
        check=True,
    )
    raw_dump_path.unlink(missing_ok=True)


def prune_old_backups(base_dir: Path, retention_days: int) -> int:
    if not base_dir.exists():
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    removed = 0
    for file_path in base_dir.rglob("*.dump.enc"):
        mtime = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc)
        if mtime < cutoff:
            file_path.unlink(missing_ok=True)
            removed += 1
    return removed


async def backup_all() -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    day_folder = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    target_dir = BACKUP_ROOT / day_folder

    # 1. Backup Control Plane DB (direct port 5432, bypassing PgBouncer)
    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = admin_parsed.hostname or "postgres"
    pg_port = admin_parsed.port or 5432
    pg_user = admin_parsed.username or "erp_admin"
    pg_pass = admin_parsed.password or ""

    ctrl_out = target_dir / f"erp_control_plane_{stamp}.dump.enc"
    print(f"[BACKUP] Control Plane -> {ctrl_out}")
    run_pg_dump_encrypted(
        host=pg_host,
        port=pg_port,
        db_name="erp_control_plane",
        db_user=pg_user,
        db_password=pg_pass,
        output_enc_path=ctrl_out,
    )

    # 2. Query all ACTIVE tenants (both internal and external DB servers)
    async with ControlSessionLocal() as session:
        tenants = (
            await session.execute(
                text(
                    """
                    SELECT slug, db_host, db_port, db_name, db_user, db_password_encrypted
                    FROM tenants
                    WHERE status = 'ACTIVE'
                    ORDER BY slug ASC
                    """
                )
            )
        ).mappings().all()

    success_count = 0
    for t in tenants:
        # Route internal pgbouncer tenants to direct postgres host for pg_dump
        t_host = pg_host if t["db_host"] == "pgbouncer" else t["db_host"]
        t_port = pg_port if t["db_host"] == "pgbouncer" else t["db_port"]
        t_pass = decrypt_secret(t["db_password_encrypted"])

        out_file = target_dir / f"tenant_{t['slug']}_{stamp}.dump.enc"
        try:
            print(f"[BACKUP] School '{t['slug']}' ({t['db_name']}@{t_host}) -> {out_file}")
            run_pg_dump_encrypted(
                host=t_host,
                port=t_port,
                db_name=t["db_name"],
                db_user=t["db_user"],
                db_password=t_pass,
                output_enc_path=out_file,
            )
            success_count += 1
        except Exception as exc:
            print(f"[ERROR] Failed backing up '{t['slug']}': {exc}", file=sys.stderr)

    pruned = prune_old_backups(BACKUP_ROOT, RETENTION_DAYS)
    print(
        f"[DONE] Backed up {success_count}/{len(tenants)} schools. Pruned {pruned} expired files."
    )


async def restore_tenant(slug: str, encrypted_file: Path) -> None:
    if not encrypted_file.exists():
        raise FileNotFoundError(f"Backup file not found: {encrypted_file}")

    async with ControlSessionLocal() as session:
        row = (
            await session.execute(
                text(
                    """
                    SELECT db_host, db_port, db_name, db_user, db_password_encrypted
                    FROM tenants
                    WHERE slug = :slug
                    LIMIT 1
                    """
                ),
                {"slug": slug.lower()},
            )
        ).mappings().first()

    if not row:
        raise ValueError(f"Tenant '{slug}' not found in Control Plane.")

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = (admin_parsed.hostname or "postgres") if row["db_host"] == "pgbouncer" else row["db_host"]
    pg_port = (admin_parsed.port or 5432) if row["db_host"] == "pgbouncer" else row["db_port"]
    db_pass = decrypt_secret(row["db_password_encrypted"])

    temp_dump = encrypted_file.with_suffix(".restoring.dump")
    try:
        subprocess.run(
            [
                "openssl",
                "enc",
                "-d",
                "-aes-256-cbc",
                "-pbkdf2",
                "-in",
                str(encrypted_file),
                "-out",
                str(temp_dump),
                "-pass",
                f"pass:{BACKUP_ENCRYPTION_PASSPHRASE}",
            ],
            check=True,
        )

        env = os.environ.copy()
        env["PGPASSWORD"] = db_pass

        print(f"[RESTORE] Restoring '{slug}' into {row['db_name']}@{pg_host}...")
        subprocess.run(
            [
                "pg_restore",
                "-h",
                pg_host,
                "-p",
                str(pg_port),
                "-U",
                row["db_user"],
                "--clean",
                "--if-exists",
                "--no-owner",
                "-d",
                row["db_name"],
                str(temp_dump),
            ],
            env=env,
            check=True,
        )
        print(f"[OK] Restore completed for '{slug}'.")
    finally:
        temp_dump.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="School ERP Backup & Restore Tool")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("backup", help="Encrypted backup of Control Plane + all school DBs")

    p_restore = sub.add_parser("restore", help="Decrypt and restore a single school DB")
    p_restore.add_argument("--slug", required=True, help="School slug")
    p_restore.add_argument("--file", required=True, type=Path, help="Path to .dump.enc file")

    args = parser.parse_args()
    if args.cmd == "backup":
        asyncio.run(backup_all())
    elif args.cmd == "restore":
        asyncio.run(restore_tenant(args.slug, args.file))


if __name__ == "__main__":
    main()
```

---

## 3. `backend/backup_and_recovery_manager.py`

```python
#!/usr/bin/env python3
"""
Enterprise System & Per-School Backup, GFS Retention (Daily / Weekly / Monthly),
Weekly Automatic Disk Cleanup, and Disaster Recovery CLI.

Features:
1. Full System Backup (`backup-system`):
   - Backs up `erp_control_plane` + ALL active schools (internal & external DBs)
     + per-school `/media/{slug}` assets into a timestamped recovery bundle.
2. Per-School Backup (`backup-school --slug <school>`):
   - Backs up a single school's isolated PostgreSQL DB + its `/media/{slug}` files
     (ideal before academic year rollover, bulk imports, or school self-export).
3. GFS (Grandfather-Father-Son) Tiered Retention:
   - `daily/`   -> Kept for DAILY_KEEP_DAYS (default: 7 days)
   - `weekly/`  -> Captured every Sunday (or configurable weekday), kept for WEEKLY_KEEP_WEEKS (default: 4 weeks)
   - `monthly/` -> Captured on the 1st of each month, kept for MONTHLY_KEEP_MONTHS (default: 12 months)
4. Weekly Automatic Cleanup (`cleanup`):
   - Automatically prunes expired daily/weekly/monthly archives, orphaned temp files,
     and unreferenced media/temp artifacts to reclaim server disk space.
5. Full System & Per-School Recovery (`restore-system` & `restore-school`):
   - Decrypts AES-256 archives, verifies SHA-256 checksums before touching live data,
     restores PostgreSQL databases cleanly, and restores school media files.

Cron Setup on Ubuntu SSH Server (`crontab -e`):
  # Daily backup at 02:00 AM (automatically tags Sunday as weekly & 1st of month as monthly)
  0 2 * * * /opt/school-erp/.venv/bin/python /opt/school-erp/backend/backup_and_recovery_manager.py backup-system >> /var/log/erp_backup.log 2>&1

  # Every week (Sunday at 04:00 AM) automatic deep cleanup to save server disk space
  0 4 * * 0 /opt/school-erp/.venv/bin/python /opt/school-erp/backend/backup_and_recovery_manager.py cleanup >> /var/log/erp_cleanup.log 2>&1
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import text

from app.core.tenancy import ControlSessionLocal, decrypt_secret, settings

BACKUP_ROOT = Path(os.getenv("BACKUP_ROOT", "/var/backups/school-erp"))
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
ENCRYPTION_PASSPHRASE = os.getenv(
    "BACKUP_ENCRYPTION_PASSPHRASE", settings.TENANT_DB_ENCRYPTION_KEY
)

# GFS Retention Policies
DAILY_KEEP_DAYS = int(os.getenv("BACKUP_DAILY_KEEP_DAYS", "7"))
WEEKLY_KEEP_WEEKS = int(os.getenv("BACKUP_WEEKLY_KEEP_WEEKS", "4"))
MONTHLY_KEEP_MONTHS = int(os.getenv("BACKUP_MONTHLY_KEEP_MONTHS", "12"))
WEEKLY_BACKUP_WEEKDAY = int(os.getenv("BACKUP_WEEKLY_WEEKDAY", "6"))  # 6 = Sunday


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def encrypt_file_aes256(src_path: Path, dst_enc_path: Path) -> str:
    dst_enc_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "openssl",
            "enc",
            "-aes-256-cbc",
            "-salt",
            "-pbkdf2",
            "-in",
            str(src_path),
            "-out",
            str(dst_enc_path),
            "-pass",
            f"pass:{ENCRYPTION_PASSPHRASE}",
        ],
        check=True,
    )
    src_path.unlink(missing_ok=True)
    checksum = sha256_file(dst_enc_path)
    dst_enc_path.with_suffix(dst_enc_path.suffix + ".sha256").write_text(
        f"{checksum}  {dst_enc_path.name}\n", encoding="utf-8"
    )
    return checksum


def decrypt_file_aes256(src_enc_path: Path, dst_path: Path) -> None:
    sha_sidecar = src_enc_path.with_suffix(src_enc_path.suffix + ".sha256")
    if sha_sidecar.exists():
        expected = sha_sidecar.read_text(encoding="utf-8").split()[0].strip()
        actual = sha256_file(src_enc_path)
        if expected != actual:
            raise RuntimeError(
                f"Checksum mismatch on {src_enc_path.name}! Expected {expected}, got {actual}"
            )

    subprocess.run(
        [
            "openssl",
            "enc",
            "-d",
            "-aes-256-cbc",
            "-pbkdf2",
            "-in",
            str(src_enc_path),
            "-out",
            str(dst_path),
            "-pass",
            f"pass:{ENCRYPTION_PASSPHRASE}",
        ],
        check=True,
    )


def pg_dump_to_encrypted(
    *,
    host: str,
    port: int,
    db_name: str,
    db_user: str,
    db_password: str,
    out_enc_path: Path,
) -> dict[str, Any]:
    out_enc_path.parent.mkdir(parents=True, exist_ok=True)
    raw_dump = out_enc_path.with_suffix("")  # strips .enc -> .dump

    env = os.environ.copy()
    env["PGPASSWORD"] = db_password

    subprocess.run(
        [
            "pg_dump",
            "-h",
            host,
            "-p",
            str(port),
            "-U",
            db_user,
            "-Fc",
            "-Z",
            "6",
            "-f",
            str(raw_dump),
            db_name,
        ],
        env=env,
        check=True,
    )
    checksum = encrypt_file_aes256(raw_dump, out_enc_path)
    return {
        "file": out_enc_path.name,
        "size_bytes": out_enc_path.stat().st_size,
        "sha256": checksum,
    }


def archive_school_media(slug: str, out_enc_path: Path) -> dict[str, Any] | None:
    school_media_dir = MEDIA_ROOT / slug
    if not school_media_dir.exists() or not any(school_media_dir.iterdir()):
        return None

    out_enc_path.parent.mkdir(parents=True, exist_ok=True)
    raw_tar = out_enc_path.with_suffix("")  # .tar.gz
    with tarfile.open(raw_tar, "w:gz") as tar:
        tar.add(school_media_dir, arcname=slug)

    checksum = encrypt_file_aes256(raw_tar, out_enc_path)
    return {
        "file": out_enc_path.name,
        "size_bytes": out_enc_path.stat().st_size,
        "sha256": checksum,
    }


def determine_tiers_for_today(now: datetime) -> list[str]:
    tiers = ["daily"]
    if now.weekday() == WEEKLY_BACKUP_WEEKDAY:
        tiers.append("weekly")
    if now.day == 1:
        tiers.append("monthly")
    return tiers


def replicate_to_tiers(daily_bundle_dir: Path, tiers: list[str], bundle_name: str) -> None:
    for tier in tiers:
        if tier == "daily":
            continue
        tier_dir = BACKUP_ROOT / tier / bundle_name
        if tier_dir.exists():
            shutil.rmtree(tier_dir)
        shutil.copytree(daily_bundle_dir, tier_dir)
        print(f"[TIER] Replicated snapshot to {tier.upper()} -> {tier_dir}")


async def backup_single_school(
    slug: str,
    tier: str = "manual",
    include_media: bool = True,
) -> Path:
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    bundle_dir = BACKUP_ROOT / "per_school" / slug / f"{tier}_{stamp}"
    bundle_dir.mkdir(parents=True, exist_ok=True)

    async with ControlSessionLocal() as session:
        row = (
            await session.execute(
                text(
                    """
                    SELECT id::text, slug, name_en, name_ar, db_host, db_port,
                           db_name, db_user, db_password_encrypted
                    FROM tenants
                    WHERE slug = :slug
                    LIMIT 1
                    """
                ),
                {"slug": slug.lower()},
            )
        ).mappings().first()

    if not row:
        raise ValueError(f"School tenant '{slug}' not found.")

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = (admin_parsed.hostname or "postgres") if row["db_host"] == "pgbouncer" else row["db_host"]
    pg_port = (admin_parsed.port or 5432) if row["db_host"] == "pgbouncer" else row["db_port"]
    db_pass = decrypt_secret(row["db_password_encrypted"])

    db_meta = pg_dump_to_encrypted(
        host=pg_host,
        port=pg_port,
        db_name=row["db_name"],
        db_user=row["db_user"],
        db_password=db_pass,
        out_enc_path=bundle_dir / f"db_{slug}_{stamp}.dump.enc",
    )

    media_meta = None
    if include_media:
        media_meta = archive_school_media(
            slug=slug,
            out_enc_path=bundle_dir / f"media_{slug}_{stamp}.tar.gz.enc",
        )

    manifest = {
        "backup_type": "PER_SCHOOL",
        "tier": tier,
        "created_at_utc": now.isoformat(),
        "tenant": {
            "id": row["id"],
            "slug": row["slug"],
            "name_en": row["name_en"],
            "name_ar": row["name_ar"],
            "db_name": row["db_name"],
        },
        "database_archive": db_meta,
        "media_archive": media_meta,
    }
    (bundle_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"[OK] Per-school recovery bundle created -> {bundle_dir}")
    return bundle_dir


async def backup_full_system(force_tier: str | None = None) -> Path:
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    tiers = [force_tier] if force_tier else determine_tiers_for_today(now)

    bundle_name = f"system_{now.strftime('%Y-%m-%d')}_{stamp}"
    daily_dir = BACKUP_ROOT / "daily" / bundle_name
    daily_dir.mkdir(parents=True, exist_ok=True)

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = admin_parsed.hostname or "postgres"
    pg_port = admin_parsed.port or 5432
    pg_user = admin_parsed.username or "erp_admin"
    pg_pass = admin_parsed.password or ""

    # 1. Control Plane DB
    ctrl_meta = pg_dump_to_encrypted(
        host=pg_host,
        port=pg_port,
        db_name="erp_control_plane",
        db_user=pg_user,
        db_password=pg_pass,
        out_enc_path=daily_dir / f"control_plane_{stamp}.dump.enc",
    )

    # 2. All Active Schools (DB + Media)
    async with ControlSessionLocal() as session:
        tenants = (
            await session.execute(
                text(
                    """
                    SELECT slug, name_en, db_host, db_port, db_name, db_user, db_password_encrypted
                    FROM tenants
                    WHERE status = 'ACTIVE'
                    ORDER BY slug ASC
                    """
                )
            )
        ).mappings().all()

    schools_manifest: list[dict[str, Any]] = []
    for t in tenants:
        t_host = pg_host if t["db_host"] == "pgbouncer" else t["db_host"]
        t_port = pg_port if t["db_host"] == "pgbouncer" else t["db_port"]
        t_pass = decrypt_secret(t["db_password_encrypted"])

        school_subdir = daily_dir / "schools" / t["slug"]
        try:
            db_meta = pg_dump_to_encrypted(
                host=t_host,
                port=t_port,
                db_name=t["db_name"],
                db_user=t["db_user"],
                db_password=t_pass,
                out_enc_path=school_subdir / f"db_{t['slug']}_{stamp}.dump.enc",
            )
            media_meta = archive_school_media(
                slug=t["slug"],
                out_enc_path=school_subdir / f"media_{t['slug']}_{stamp}.tar.gz.enc",
            )
            schools_manifest.append(
                {
                    "slug": t["slug"],
                    "db_name": t["db_name"],
                    "status": "OK",
                    "database_archive": db_meta,
                    "media_archive": media_meta,
                }
            )
        except Exception as exc:
            print(f"[ERROR] Failed backing up '{t['slug']}': {exc}", file=sys.stderr)
            schools_manifest.append({"slug": t["slug"], "status": "FAILED", "error": str(exc)})

    manifest = {
        "backup_type": "FULL_SYSTEM",
        "tiers": tiers,
        "created_at_utc": now.isoformat(),
        "control_plane": ctrl_meta,
        "schools_total": len(tenants),
        "schools": schools_manifest,
    }
    (daily_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    replicate_to_tiers(daily_dir, tiers, bundle_name)
    print(f"[OK] Full system backup completed ({len(tenants)} schools) -> {daily_dir}")
    return daily_dir


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def weekly_cleanup() -> dict[str, Any]:
    """
    Weekly automated cleanup task:
    1. Prunes `daily/` bundles older than DAILY_KEEP_DAYS (default 7 days).
    2. Prunes `weekly/` bundles older than WEEKLY_KEEP_WEEKS (default 4 weeks).
    3. Prunes `monthly/` bundles older than MONTHLY_KEEP_MONTHS (default 12 months).
    4. Prunes manual `per_school/` snapshots older than 14 days.
    5. Removes stale `.restoring` temp files and old WeasyPrint temp PDFs.
    """
    now = datetime.now(timezone.utc)
    reclaimed_bytes = 0
    removed_bundles = 0

    policies: list[tuple[Path, timedelta]] = [
        (BACKUP_ROOT / "daily", timedelta(days=DAILY_KEEP_DAYS)),
        (BACKUP_ROOT / "weekly", timedelta(weeks=WEEKLY_KEEP_WEEKS)),
        (BACKUP_ROOT / "monthly", timedelta(days=MONTHLY_KEEP_MONTHS * 30)),
    ]

    for tier_dir, max_age in policies:
        if not tier_dir.exists():
            continue
        cutoff = now - max_age
        for bundle in tier_dir.iterdir():
            if not bundle.is_dir():
                continue
            mtime = datetime.fromtimestamp(bundle.stat().st_mtime, tz=timezone.utc)
            if mtime < cutoff:
                size = _dir_size_bytes(bundle)
                shutil.rmtree(bundle, ignore_errors=True)
                reclaimed_bytes += size
                removed_bundles += 1
                print(f"[CLEANUP] Removed expired backup bundle: {bundle}")

    # Clean per-school ad-hoc backups older than 14 days
    per_school_root = BACKUP_ROOT / "per_school"
    if per_school_root.exists():
        cutoff_manual = now - timedelta(days=14)
        for school_dir in per_school_root.iterdir():
            if not school_dir.is_dir():
                continue
            for bundle in school_dir.iterdir():
                if not bundle.is_dir():
                    continue
                mtime = datetime.fromtimestamp(bundle.stat().st_mtime, tz=timezone.utc)
                if mtime < cutoff_manual:
                    size = _dir_size_bytes(bundle)
                    shutil.rmtree(bundle, ignore_errors=True)
                    reclaimed_bytes += size
                    removed_bundles += 1

    # Clean leftover temporary restore files or temp PDFs
    for temp_pattern in ["*.restoring.dump", "*.restoring.tar.gz", "*.tmp"]:
        for tmp_file in BACKUP_ROOT.rglob(temp_pattern):
            reclaimed_bytes += tmp_file.stat().st_size
            tmp_file.unlink(missing_ok=True)

    reclaimed_mb = round(reclaimed_bytes / (1024 * 1024), 2)
    print(
        f"[CLEANUP DONE] Removed {removed_bundles} expired backup bundles. Reclaimed {reclaimed_mb} MB."
    )
    return {"removed_bundles": removed_bundles, "reclaimed_mb": reclaimed_mb}


async def restore_school_from_bundle(slug: str, bundle_dir: Path) -> None:
    if not bundle_dir.exists():
        raise FileNotFoundError(f"Recovery bundle directory not found: {bundle_dir}")

    db_enc_files = list(bundle_dir.glob(f"db_{slug}_*.dump.enc"))
    if not db_enc_files:
        raise FileNotFoundError(f"No encrypted DB dump found for '{slug}' in {bundle_dir}")
    db_enc_file = db_enc_files[0]

    async with ControlSessionLocal() as session:
        row = (
            await session.execute(
                text(
                    """
                    SELECT db_host, db_port, db_name, db_user, db_password_encrypted
                    FROM tenants
                    WHERE slug = :slug
                    LIMIT 1
                    """
                ),
                {"slug": slug.lower()},
            )
        ).mappings().first()

    if not row:
        raise ValueError(f"Tenant '{slug}' not found in Control Plane.")

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = (admin_parsed.hostname or "postgres") if row["db_host"] == "pgbouncer" else row["db_host"]
    pg_port = (admin_parsed.port or 5432) if row["db_host"] == "pgbouncer" else row["db_port"]
    db_pass = decrypt_secret(row["db_password_encrypted"])

    temp_dump = bundle_dir / f"{slug}.restoring.dump"
    try:
        decrypt_file_aes256(db_enc_file, temp_dump)
        env = os.environ.copy()
        env["PGPASSWORD"] = db_pass

        print(f"[RECOVER] Restoring DB '{row['db_name']}' for school '{slug}'...")
        subprocess.run(
            [
                "pg_restore",
                "-h",
                pg_host,
                "-p",
                str(pg_port),
                "-U",
                row["db_user"],
                "--clean",
                "--if-exists",
                "--no-owner",
                "-d",
                row["db_name"],
                str(temp_dump),
            ],
            env=env,
            check=True,
        )
    finally:
        temp_dump.unlink(missing_ok=True)

    # Restore school media folder if present in bundle
    media_enc_files = list(bundle_dir.glob(f"media_{slug}_*.tar.gz.enc"))
    if media_enc_files:
        temp_tar = bundle_dir / f"{slug}.restoring.tar.gz"
        try:
            decrypt_file_aes256(media_enc_files[0], temp_tar)
            MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
            with tarfile.open(temp_tar, "r:gz") as tar:
                tar.extractall(path=MEDIA_ROOT)
            print(f"[RECOVER] Restored media assets for '{slug}' -> {MEDIA_ROOT / slug}")
        finally:
            temp_tar.unlink(missing_ok=True)

    print(f"[OK] School '{slug}' full recovery complete.")


async def restore_full_system(system_bundle_dir: Path) -> None:
    manifest_path = system_bundle_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest.json missing in {system_bundle_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ctrl_file = system_bundle_dir / manifest["control_plane"]["file"]

    admin_parsed = urlparse(settings.POSTGRES_ADMIN_URL.replace("+asyncpg", ""))
    pg_host = admin_parsed.hostname or "postgres"
    pg_port = admin_parsed.port or 5432
    pg_user = admin_parsed.username or "erp_admin"
    pg_pass = admin_parsed.password or ""

    # 1. Restore Control Plane first
    temp_ctrl = system_bundle_dir / "control_plane.restoring.dump"
    try:
        decrypt_file_aes256(ctrl_file, temp_ctrl)
        env = os.environ.copy()
        env["PGPASSWORD"] = pg_pass
        print("[RECOVER] Restoring erp_control_plane...")
        subprocess.run(
            [
                "pg_restore",
                "-h",
                pg_host,
                "-p",
                str(pg_port),
                "-U",
                pg_user,
                "--clean",
                "--if-exists",
                "--no-owner",
                "-d",
                "erp_control_plane",
                str(temp_ctrl),
            ],
            env=env,
            check=True,
        )
    finally:
        temp_ctrl.unlink(missing_ok=True)

    # 2. Restore each school inside the system bundle
    for school_entry in manifest.get("schools", []):
        if school_entry.get("status") != "OK":
            continue
        slug = school_entry["slug"]
        school_bundle = system_bundle_dir / "schools" / slug
        await restore_school_from_bundle(slug=slug, bundle_dir=school_bundle)

    print("[OK] Full system disaster recovery completed.")


def main() -> None:
    parser = argparse.ArgumentParser(description="School ERP System & Per-School Backup/Recovery")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sys = sub.add_parser("backup-system", help="Backup Control Plane + all schools (DB + Media)")
    p_sys.add_argument("--tier", choices=["daily", "weekly", "monthly"], default=None)

    p_sch = sub.add_parser("backup-school", help="Backup a single school (DB + Media)")
    p_sch.add_argument("--slug", required=True)
    p_sch.add_argument("--tier", default="manual")

    sub.add_parser("cleanup", help="Run weekly automatic retention cleanup to free disk space")

    p_res_sch = sub.add_parser("restore-school", help="Restore a single school from a bundle folder")
    p_res_sch.add_argument("--slug", required=True)
    p_res_sch.add_argument("--bundle", required=True, type=Path)

    p_res_sys = sub.add_parser("restore-system", help="Full system disaster recovery from bundle folder")
    p_res_sys.add_argument("--bundle", required=True, type=Path)

    args = parser.parse_args()
    if args.cmd == "backup-system":
        asyncio.run(backup_full_system(force_tier=args.tier))
    elif args.cmd == "backup-school":
        asyncio.run(backup_single_school(slug=args.slug, tier=args.tier))
    elif args.cmd == "cleanup":
        weekly_cleanup()
    elif args.cmd == "restore-school":
        asyncio.run(restore_school_from_bundle(slug=args.slug, bundle_dir=args.bundle))
    elif args.cmd == "restore-system":
        asyncio.run(restore_full_system(system_bundle_dir=args.bundle))


if __name__ == "__main__":
    main()
```

---

## 4. `backend/app/modules/backups/backup_router.py`

```python
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app.core.tenancy import TenantContext, resolve_tenant
from backup_and_recovery_manager import (
    BACKUP_ROOT,
    backup_full_system,
    backup_single_school,
    restore_school_from_bundle,
    weekly_cleanup,
)
from super_admin_and_cms_router import require_platform_super_admin

school_backup_router = APIRouter(
    prefix="/api/v1/system/backups", tags=["School Backup & Recovery"]
)
super_admin_backup_router = APIRouter(
    prefix="/control/v1/super-admin/backups",
    tags=["Platform System Backups"],
    dependencies=[Depends(require_platform_super_admin)],
)


def _list_bundles_in_dir(base: Path) -> list[dict[str, Any]]:
    if not base.exists():
        return []
    items: list[dict[str, Any]] = []
    for bundle in sorted(base.iterdir(), reverse=True):
        if not bundle.is_dir():
            continue
        manifest_file = bundle / "manifest.json"
        meta = {}
        if manifest_file.exists():
            meta = json.loads(manifest_file.read_text(encoding="utf-8"))
        total_bytes = sum(f.stat().st_size for f in bundle.rglob("*") if f.is_file())
        items.append(
            {
                "bundle_name": bundle.name,
                "bundle_path": str(bundle),
                "size_mb": round(total_bytes / (1024 * 1024), 2),
                "created_at_utc": meta.get("created_at_utc"),
                "tier": meta.get("tier") or meta.get("tiers"),
            }
        )
    return items


# --- Per-School Self-Service Backup & Recovery Endpoints ---

@school_backup_router.get("")
async def list_my_school_backups(
    tenant: TenantContext = Depends(resolve_tenant),
) -> dict[str, Any]:
    per_school_dir = BACKUP_ROOT / "per_school" / tenant.slug
    return {
        "school": tenant.slug,
        "snapshots": _list_bundles_in_dir(per_school_dir),
    }


@school_backup_router.post("/trigger")
async def trigger_my_school_backup(
    background_tasks: BackgroundTasks,
    tenant: TenantContext = Depends(resolve_tenant),
) -> dict[str, str]:
    background_tasks.add_task(backup_single_school, tenant.slug, "manual", True)
    return {
        "status": "scheduled",
        "message": f"Encrypted DB + Media backup started for {tenant.slug}.",
    }


@school_backup_router.post("/restore")
async def restore_my_school_snapshot(
    bundle_name: str,
    tenant: TenantContext = Depends(resolve_tenant),
) -> dict[str, str]:
    safe_name = os.path.basename(bundle_name)
    bundle_path = BACKUP_ROOT / "per_school" / tenant.slug / safe_name
    if not bundle_path.exists():
        raise HTTPException(status_code=404, detail="Backup snapshot not found.")
    await restore_school_from_bundle(slug=tenant.slug, bundle_dir=bundle_path)
    return {"status": "restored", "bundle": safe_name}


# --- Platform Super Admin System-Wide GFS Backups & Cleanup ---

@super_admin_backup_router.get("")
async def list_system_backups() -> dict[str, Any]:
    return {
        "daily": _list_bundles_in_dir(BACKUP_ROOT / "daily"),
        "weekly": _list_bundles_in_dir(BACKUP_ROOT / "weekly"),
        "monthly": _list_bundles_in_dir(BACKUP_ROOT / "monthly"),
    }


@super_admin_backup_router.post("/trigger-system")
async def trigger_full_system_backup(
    background_tasks: BackgroundTasks,
    tier: str | None = None,
) -> dict[str, str]:
    background_tasks.add_task(backup_full_system, tier)
    return {"status": "scheduled", "tier": tier or "auto-gfs"}


@super_admin_backup_router.post("/cleanup-now")
async def run_weekly_disk_cleanup_now() -> dict[str, Any]:
    result = weekly_cleanup()
    return {"status": "cleaned", **result}
```

---

## 5. `backend/app/modules/branding/branding_router.py`

```python
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    get_tenant_db,
    redis_client,
    resolve_tenant,
)

branding_router = APIRouter(prefix="/api/v1/branding", tags=["White-Label Branding"])

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")
ALLOWED_IMAGE_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "image/x-icon": ".ico",
    "image/vnd.microsoft.icon": ".ico",
}
MAX_ASSET_BYTES = 2 * 1024 * 1024  # 2 MB


class BrandingUpdateRequest(BaseModel):
    brand_name_en: str = Field(min_length=2, max_length=255)
    brand_name_ar: str = Field(min_length=2, max_length=255)
    primary_color: str = Field(pattern="^#[0-9A-Fa-f]{6}$", default="#1E3A8A")
    secondary_color: str = Field(pattern="^#[0-9A-Fa-f]{6}$", default="#0D9488")
    accent_color: str = Field(pattern="^#[0-9A-Fa-f]{6}$", default="#D97706")
    report_header_en: str | None = None
    report_header_ar: str | None = None
    report_footer_en: str | None = None
    report_footer_ar: str | None = None
    support_email: str | None = None
    support_phone: str | None = None


@branding_router.get("/public")
async def get_public_branding(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                       favicon_url, apple_touch_icon_url, login_banner_url,
                       primary_color, secondary_color, accent_color,
                       hide_platform_branding
                FROM school_branding_settings
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    if not row:
        return {
            "slug": tenant.slug,
            "brand_name_en": tenant.slug.replace("-", " ").title(),
            "brand_name_ar": tenant.slug,
            "logo_light_url": "/assets/default-school-logo.svg",
            "favicon_url": "/assets/default-favicon.ico",
            "primary_color": "#1E3A8A",
            "secondary_color": "#0D9488",
            "accent_color": "#D97706",
            "hide_platform_branding": False,
        }

    return {"slug": tenant.slug, **dict(row)}


@branding_router.put("")
async def update_school_branding(
    payload: BrandingUpdateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    updated = (
        await db.execute(
            text(
                """
                UPDATE school_branding_settings
                SET brand_name_en = :brand_name_en,
                    brand_name_ar = :brand_name_ar,
                    primary_color = :primary_color,
                    secondary_color = :secondary_color,
                    accent_color = :accent_color,
                    report_header_en = :report_header_en,
                    report_header_ar = :report_header_ar,
                    report_footer_en = :report_footer_en,
                    report_footer_ar = :report_footer_ar,
                    updated_at = NOW()
                WHERE campus_id IS NULL
                RETURNING brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                          favicon_url, apple_touch_icon_url, primary_color,
                          secondary_color, accent_color, hide_platform_branding
                """
            ),
            payload.model_dump(),
        )
    ).mappings().first()

    if not updated:
        raise HTTPException(status_code=404, detail="Branding settings row not initialized.")

    # Mirror public branding snapshot to Control Plane for fast pre-login rendering
    control_payload = {
        **dict(updated),
        "support_email": payload.support_email,
        "support_phone": payload.support_phone,
    }
    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET branding_config = CAST(:cfg AS jsonb),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {"cfg": json.dumps(control_payload), "tid": tenant.tenant_id},
        )
        await ctrl_db.commit()

    await redis_client.delete(f"tenant:meta:{tenant.slug}")
    return {"status": "updated", "branding": control_payload}


@branding_router.post("/assets/{asset_type}")
async def upload_brand_asset(
    asset_type: str,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    column_map = {
        "logo-light": "logo_light_url",
        "logo-dark": "logo_dark_url",
        "favicon": "favicon_url",
        "touch-icon": "apple_touch_icon_url",
        "login-banner": "login_banner_url",
        "stamp": "official_stamp_url",
        "signature": "principal_signature_url",
    }
    if asset_type not in column_map:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid asset_type. Allowed: {sorted(column_map.keys())}",
        )

    ext = ALLOWED_IMAGE_TYPES.get(file.content_type or "")
    if not ext:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported image format. Use PNG, SVG, WEBP, JPG, or ICO.",
        )

    raw_bytes = await file.read()
    if len(raw_bytes) > MAX_ASSET_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File exceeds 2 MB limit.",
        )

    tenant_dir = MEDIA_ROOT / tenant.slug / "branding"
    tenant_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{asset_type}-{uuid.uuid4().hex[:10]}{ext}"
    (tenant_dir / filename).write_bytes(raw_bytes)

    public_url = f"{MEDIA_BASE_URL}/{tenant.slug}/branding/{filename}"
    column_name = column_map[asset_type]

    await db.execute(
        text(
            f"""
            UPDATE school_branding_settings
            SET {column_name} = :url, updated_at = NOW()
            WHERE campus_id IS NULL
            """
        ),
        {"url": public_url},
    )

    if column_name in {
        "logo_light_url",
        "logo_dark_url",
        "favicon_url",
        "apple_touch_icon_url",
        "login_banner_url",
    }:
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenants
                    SET branding_config = jsonb_set(
                        branding_config,
                        ARRAY[:key],
                        to_jsonb(CAST(:url AS text)),
                        true
                    )
                    WHERE id = CAST(:tid AS uuid)
                    """
                ),
                {"key": column_name, "url": public_url, "tid": tenant.tenant_id},
            )
            await ctrl_db.commit()

    await redis_client.delete(f"tenant:meta:{tenant.slug}")
    return {"asset_type": asset_type, "url": public_url}


@branding_router.get("/manifest.webmanifest")
async def dynamic_pwa_manifest(
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> JSONResponse:
    row = (
        await db.execute(
            text(
                """
                SELECT brand_name_en, brand_name_ar, apple_touch_icon_url,
                       favicon_url, primary_color
                FROM school_branding_settings
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    name = (
        (row["brand_name_ar"] if tenant.default_locale == "ar" else row["brand_name_en"])
        if row
        else tenant.slug
    )
    icon_192 = (row["apple_touch_icon_url"] or row["favicon_url"]) if row else "/assets/default-touch-icon.png"
    theme_color = row["primary_color"] if row else "#1E3A8A"

    manifest = {
        "name": name,
        "short_name": name[:20],
        "start_url": "/",
        "display": "standalone",
        "background_color": "#FFFFFF",
        "theme_color": theme_color,
        "dir": "rtl" if tenant.default_locale == "ar" else "ltr",
        "lang": tenant.default_locale,
        "icons": [
            {"src": icon_192, "sizes": "192x192", "type": "image/png"},
            {"src": icon_192, "sizes": "512x512", "type": "image/png"},
        ],
    }
    return JSONResponse(content=manifest, media_type="application/manifest+json")
```

---

## 6. `backend/.env.example`

```env
# --- Control Plane & PostgreSQL ---
POSTGRES_USER=erp_admin
POSTGRES_PASSWORD=CHANGE_ME_STRONG_DB_PASSWORD
CONTROL_DATABASE_URL=postgresql+asyncpg://erp_admin:CHANGE_ME_STRONG_DB_PASSWORD@pgbouncer:6432/erp_control_plane
POSTGRES_ADMIN_URL=postgresql+asyncpg://erp_admin:CHANGE_ME_STRONG_DB_PASSWORD@postgres:5432/postgres

# --- Redis & Celery ---
REDIS_URL=redis://redis:6379/0

# --- Security & Multi-Tenant Encryption ---
JWT_SECRET_KEY=CHANGE_ME_64_CHAR_RANDOM_JWT_SECRET
TENANT_DB_ENCRYPTION_KEY=CHANGE_ME_32_BYTE_FERNET_KEY_HERE!!

# --- SaaS Domain & Localization ---
BASE_DOMAIN=erpdomain.com
DEFAULT_LOCALE=ar

# --- Campus Local Edge Mode (Set EDGE_MODE=true only on local campus offline server) ---
EDGE_MODE=false
EDGE_TENANT_DB_URL=
CLOUD_SYNC_URL=https://schoolslug.erpdomain.com
EDGE_NODE_ID=campus-01-edge
EDGE_SYNC_TOKEN=
```

---

## 7. `frontend/src/components/public/SchoolLandingPage.tsx`

```tsx
"use client";

import React from "react";
import Link from "next/link";

export interface LandingSection {
  type: "PROGRAMS" | "GALLERY" | "NEWS" | "STATS";
  title_en: string;
  title_ar: string;
  items: Array<{
    title_en: string;
    title_ar: string;
    description_en?: string;
    description_ar?: string;
    image_url?: string;
    badge?: string;
  }>;
}

export interface SchoolLandingProps {
  locale: "ar" | "en";
  brand: {
    brand_name_en: string;
    brand_name_ar: string;
    logo_light_url: string;
    login_banner_url?: string | null;
    primary_color: string;
    secondary_color: string;
    accent_color: string;
    hide_platform_branding?: boolean;
  };
  page: {
    hero_title_en: string;
    hero_title_ar: string;
    hero_subtitle_en?: string | null;
    hero_subtitle_ar?: string | null;
    about_en?: string | null;
    about_ar?: string | null;
    admissions_open: boolean;
    sections_json: LandingSection[];
    contact_json: {
      phone?: string;
      whatsapp?: string;
      email?: string;
      address_en?: string;
      address_ar?: string;
    };
  };
}

export default function SchoolLandingPage({
  locale,
  brand,
  page,
}: SchoolLandingProps) {
  const isAr = locale === "ar";
  const dir = isAr ? "rtl" : "ltr";

  const schoolName = isAr ? brand.brand_name_ar : brand.brand_name_en;
  const heroTitle = isAr ? page.hero_title_ar : page.hero_title_en;
  const heroSubtitle = isAr ? page.hero_subtitle_ar : page.hero_subtitle_en;
  const aboutText = isAr ? page.about_ar : page.about_en;
  const addressText = isAr
    ? page.contact_json?.address_ar
    : page.contact_json?.address_en;

  return (
    <div dir={dir} className="min-h-screen bg-white text-slate-900">
      {/* Top Navigation */}
      <nav className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-4">
          <div className="flex items-center gap-3">
            <img
              src={brand.logo_light_url}
              alt={schoolName}
              className="h-11 w-auto object-contain"
            />
            <div>
              <h1
                style={{ color: brand.primary_color }}
                className="text-lg font-extrabold leading-tight"
              >
                {schoolName}
              </h1>
              <p className="text-xs text-slate-500">
                {isAr ? brand.brand_name_en : brand.brand_name_ar}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {page.admissions_open && (
              <Link
                href="/apply"
                style={{ backgroundColor: brand.accent_color }}
                className="rounded-lg px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:opacity-90"
              >
                {isAr ? "التقديم الإلكتروني" : "Online Admission"}
              </Link>
            )}
            <Link
              href="/login"
              style={{ backgroundColor: brand.primary_color }}
              className="rounded-lg px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:opacity-90"
            >
              {isAr ? "بوابة الدخول" : "ERP Portal Login"}
            </Link>
          </div>
        </div>
      </nav>

      {/* Hero Section */}
      <section
        style={{
          background: brand.login_banner_url
            ? `linear-gradient(rgba(15, 23, 42, 0.72), rgba(15, 23, 42, 0.72)), url(${brand.login_banner_url}) center/cover`
            : `linear-gradient(135deg, ${brand.primary_color}, ${brand.secondary_color})`,
        }}
        className="px-6 py-24 text-white"
      >
        <div className="mx-auto max-w-4xl text-center">
          {page.admissions_open && (
            <span
              style={{ backgroundColor: brand.accent_color }}
              className="mb-4 inline-block rounded-full px-4 py-1 text-xs font-bold uppercase tracking-wider text-white"
            >
              {isAr
                ? "باب القبول والتسجيل مفتوح للعام الدراسي الجديد"
                : "Admissions Open for the New Academic Year"}
            </span>
          )}
          <h2 className="text-3xl font-extrabold tracking-tight sm:text-5xl">
            {heroTitle}
          </h2>
          {heroSubtitle && (
            <p className="mx-auto mt-5 max-w-2xl text-base text-slate-100 sm:text-lg">
              {heroSubtitle}
            </p>
          )}
          <div className="mt-8 flex flex-wrap justify-center gap-4">
            {page.admissions_open && (
              <Link
                href="/apply"
                style={{ backgroundColor: brand.accent_color }}
                className="rounded-xl px-6 py-3 text-base font-bold text-white shadow-lg transition hover:opacity-95"
              >
                {isAr ? "قدّم طلب التحاق الآن" : "Apply Now"}
              </Link>
            )}
            <Link
              href="/login"
              className="rounded-xl border border-white/40 bg-white/10 px-6 py-3 text-base font-semibold text-white backdrop-blur transition hover:bg-white/20"
            >
              {isAr
                ? "دخول أولياء الأمور والطلاب والمعلمين"
                : "Parent, Student & Staff Login"}
            </Link>
          </div>
        </div>
      </section>

      {/* About Section */}
      {aboutText && (
        <section className="mx-auto max-w-5xl px-6 py-16 text-center">
          <h3
            style={{ color: brand.primary_color }}
            className="text-2xl font-bold"
          >
            {isAr ? "عن المؤسسة التعليمية" : "About Our Institution"}
          </h3>
          <p className="mt-4 text-base leading-relaxed text-slate-600">
            {aboutText}
          </p>
        </section>
      )}

      {/* Dynamic CMS Sections (Programs, News, Gallery, Stats) */}
      {page.sections_json?.map((section, idx) => (
        <section
          key={idx}
          className={idx % 2 === 0 ? "bg-slate-50 px-6 py-16" : "px-6 py-16"}
        >
          <div className="mx-auto max-w-7xl">
            <h3
              style={{ color: brand.primary_color }}
              className="mb-8 text-center text-2xl font-bold"
            >
              {isAr ? section.title_ar : section.title_en}
            </h3>
            <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
              {section.items?.map((item, itemIdx) => (
                <div
                  key={itemIdx}
                  className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm transition hover:shadow-md"
                >
                  {item.image_url && (
                    <img
                      src={item.image_url}
                      alt={isAr ? item.title_ar : item.title_en}
                      className="h-48 w-full object-cover"
                    />
                  )}
                  <div className="p-6">
                    {item.badge && (
                      <span
                        style={{ color: brand.secondary_color }}
                        className="text-xs font-bold uppercase"
                      >
                        {item.badge}
                      </span>
                    )}
                    <h4 className="mt-1 text-lg font-bold text-slate-900">
                      {isAr ? item.title_ar : item.title_en}
                    </h4>
                    {(item.description_ar || item.description_en) && (
                      <p className="mt-2 text-sm text-slate-600">
                        {isAr ? item.description_ar : item.description_en}
                      </p>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      ))}

      {/* Contact & Footer */}
      <footer
        style={{ backgroundColor: brand.primary_color }}
        className="px-6 py-12 text-white"
      >
        <div className="mx-auto flex max-w-7xl flex-col justify-between gap-6 sm:flex-row sm:items-center">
          <div>
            <h4 className="text-lg font-bold">{schoolName}</h4>
            {addressText && (
              <p className="mt-1 text-sm text-white/80">{addressText}</p>
            )}
            <div className="mt-2 flex flex-wrap gap-4 text-sm text-white/90">
              {page.contact_json?.phone && (
                <span>
                  {isAr ? "الهاتف:" : "Phone:"} {page.contact_json.phone}
                </span>
              )}
              {page.contact_json?.email && (
                <span>
                  {isAr ? "البريد:" : "Email:"} {page.contact_json.email}
                </span>
              )}
            </div>
          </div>

          <div className="text-sm text-white/75">
            © {new Date().getFullYear()} {schoolName}.{" "}
            {isAr ? "جميع الحقوق محفوظة." : "All rights reserved."}
            {!brand.hide_platform_branding && (
              <div className="mt-1 text-xs text-white/60">
                Powered by EduERP Multi-Tenant Cloud
              </div>
            )}
          </div>
        </div>
      </footer>
    </div>
  );
}
```

---

## 8. `backend/seed_tenant.py`

```python
from __future__ import annotations

import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

BILINGUAL_CHART_OF_ACCOUNTS = [
    ("1000", "Assets", "الأصول", "ASSET", None),
    ("1101", "Main Cash Box", "الصندوق الرئيسي", "ASSET", "1000"),
    ("1102", "Bank Current Accounts", "الحسابات البنكية الجارية", "ASSET", "1000"),
    ("1103", "Online Payment Gateway Clearing", "تسوية بوابات الدفع الإلكتروني", "ASSET", "1000"),
    ("1200", "Student Tuition Receivable", "ذمم الرسوم الدراسية للطلاب", "ASSET", "1000"),
    ("1210", "Ministry Grants Receivable", "ذمم المنح والمخصصات الحكومية", "ASSET", "1000"),
    ("1300", "Books & Uniforms Inventory", "مخزون الكتب والزي المدرسي", "ASSET", "1000"),
    ("2000", "Liabilities", "الخصوم والالتزامات", "LIABILITY", None),
    ("2100", "Unearned Tuition Revenue", "إيرادات رسوم دراسية مقدمة", "LIABILITY", "2000"),
    ("2200", "Salaries & Payroll Payable", "رواتب وأجور مستحقة", "LIABILITY", "2000"),
    ("2300", "Student Security Deposits", "تأمينات مستردة للطلاب", "LIABILITY", "2000"),
    ("3000", "Equity & Capital", "حقوق الملكية ورأس المال", "EQUITY", None),
    ("3100", "Retained Surplus / Earnings", "الفائض / الأرباح المحتجزة", "EQUITY", "3000"),
    ("4000", "Operating Revenue", "الإيرادات التشغيلية", "REVENUE", None),
    ("4100", "Tuition Fee Revenue", "إيرادات الرسوم الدراسية", "REVENUE", "4000"),
    ("4200", "Transport & Bus Fee Revenue", "إيرادات النقل والحافلات", "REVENUE", "4000"),
    ("4300", "Books & Uniform Sales", "مبيعات الكتب والزي المدرسي", "REVENUE", "4000"),
    ("4400", "Government Capitation Grants", "المنح والدعم الحكومي", "REVENUE", "4000"),
    ("5000", "Operating Expenses", "المصروفات التشغيلية", "EXPENSE", None),
    ("5100", "Scholarships & Sibling Discounts", "المنح الدراسية وخصومات الإخوة", "EXPENSE", "5000"),
    ("5200", "Academic & Admin Salaries", "رواتب الكادر التعليمي والإداري", "EXPENSE", "5000"),
    ("5300", "Fleet Fuel & Maintenance", "وقود وصيانة الحافلات", "EXPENSE", "5000"),
    ("5400", "Utilities & Campus Maintenance", "الكهرباء والمياه وصيانة المباني", "EXPENSE", "5000"),
]

DEFAULT_ROLES_AND_PERMISSIONS: dict[str, tuple[str, str, list[str]]] = {
    "SUPER_ADMIN": (
        "Institution Super Admin",
        "مدير النظام العام للمؤسسة",
        ["*"],
    ),
    "MINISTRY_AUDITOR": (
        "Ministry / District Auditor",
        "مراقب الوزارة / المنطقة التعليمية",
        [
            "reports.compliance.read",
            "sis.students.read",
            "attendance.summary.read",
            "finance.grants.read",
        ],
    ),
    "PRINCIPAL": (
        "Campus Principal / Dean",
        "مدير المدرسة / عميد الكلية",
        [
            "sis.*",
            "academics.*",
            "attendance.*",
            "behavior.*",
            "hr.attendance.read",
            "reports.*",
        ],
    ),
    "REGISTRAR": (
        "Admissions & Registrar",
        "مسؤول القبول والتسجيل",
        [
            "sis.admissions.*",
            "sis.students.*",
            "sis.enrollments.*",
            "sis.transfers.*",
        ],
    ),
    "ACCOUNTANT": (
        "Accountant / Bursar",
        "المحاسب / أمين الصندوق",
        [
            "finance.invoices.*",
            "finance.receipts.*",
            "finance.gl.*",
            "finance.scholarships.*",
            "hr.payroll.read",
        ],
    ),
    "HR_MANAGER": (
        "HR & Payroll Manager",
        "مدير الموارد البشرية والرواتب",
        [
            "hr.staff.*",
            "hr.leaves.*",
            "hr.attendance.*",
            "hr.payroll.*",
        ],
    ),
    "TEACHER": (
        "Teacher / Lecturer",
        "معلم / عضو هيئة تدريس",
        [
            "academics.timetable.read",
            "academics.lessons.*",
            "academics.marks.write",
            "lms.*",
            "attendance.mark",
            "behavior.log.create",
        ],
    ),
    "TRANSPORT_MANAGER": (
        "Transport & Fleet Officer",
        "مشرف النقل والحافلات",
        [
            "operations.transport.*",
            "attendance.bus_boarding.*",
        ],
    ),
    "LIBRARIAN_STORE": (
        "Librarian & Storekeeper",
        "أمين المكتبة والمخازن",
        [
            "operations.library.*",
            "operations.inventory.*",
        ],
    ),
    "PARENT": (
        "Parent / Guardian",
        "ولي الأمر",
        [
            "portal.children.read",
            "portal.invoices.read",
            "portal.receipts.upload",
            "portal.messages.*",
        ],
    ),
    "STUDENT": (
        "Student",
        "طالب",
        [
            "portal.self.read",
            "lms.assignments.submit",
            "lms.quizzes.attempt",
        ],
    ),
}


async def seed_tenant_database(
    tenant_db_url: str,
    institution_sector: str,
    institution_type: str,
    name_en: str,
    name_ar: str,
) -> None:
    engine = create_async_engine(tenant_db_url)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO campuses (code, name_en, name_ar)
                VALUES ('MAIN', :name_en, :name_ar)
                ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                """
            ),
            {"name_en": f"{name_en} - Main Campus", "name_ar": f"{name_ar} - الفرع الرئيسي"},
        )

        code_to_id: dict[str, str] = {}
        for code, acc_en, acc_ar, acc_type, parent_code in BILINGUAL_CHART_OF_ACCOUNTS:
            parent_id = code_to_id.get(parent_code) if parent_code else None
            acc_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO gl_accounts (code, name_en, name_ar, account_type, parent_id)
                        VALUES (:code, :name_en, :name_ar, :account_type, :parent_id)
                        ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                        RETURNING id::text
                        """
                    ),
                    {
                        "code": code,
                        "name_en": acc_en,
                        "name_ar": acc_ar,
                        "account_type": acc_type,
                        "parent_id": parent_id,
                    },
                )
            ).scalar_one()
            code_to_id[code] = acc_id

        for role_code, (role_en, role_ar, perms) in DEFAULT_ROLES_AND_PERMISSIONS.items():
            role_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO roles (code, name_en, name_ar, is_system)
                        VALUES (:code, :name_en, :name_ar, TRUE)
                        ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                        RETURNING id
                        """
                    ),
                    {"code": role_code, "name_en": role_en, "name_ar": role_ar},
                )
            ).scalar_one()

            for perm in perms:
                await conn.execute(
                    text(
                        """
                        INSERT INTO role_permissions (role_id, permission_code)
                        VALUES (:role_id, :perm)
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"role_id": role_id, "perm": perm},
                )

        await conn.execute(
            text(
                """
                INSERT INTO academic_years (code, name_en, name_ar, start_date, end_date, is_current)
                VALUES ('2026-2027', 'Academic Year 2026-2027', 'العام الدراسي 2026-2027', '2026-09-01', '2027-06-30', TRUE)
                ON CONFLICT (code) DO NOTHING
                """
            )
        )

    await engine.dispose()


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python seed_tenant.py <postgresql+asyncpg://...>")
        sys.exit(1)
    asyncio.run(
        seed_tenant_database(
            tenant_db_url=sys.argv[1],
            institution_sector="PRIVATE",
            institution_type="K12",
            name_en="Demo School",
            name_ar="مدرسة تجريبية",
        )
    )
```

---

## 9. `deploy/setup_backup_cron.sh`

```bash
#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/opt/school-erp"
PYTHON_BIN="${APP_DIR}/.venv/bin/python"
SCRIPT_PATH="${APP_DIR}/backend/backup_and_recovery_manager.py"
BACKUP_DIR="/var/backups/school-erp"

mkdir -p "${BACKUP_DIR}" /var/log
chmod 700 "${BACKUP_DIR}"

# Install Daily/Weekly/Monthly GFS Backup (02:00 AM daily) + Weekly Disk Space Cleanup (Sunday 04:00 AM)
(
  crontab -l 2>/dev/null | grep -v "backup_and_recovery_manager.py" || true
  echo "0 2 * * * ${PYTHON_BIN} ${SCRIPT_PATH} backup-system >> /var/log/erp_backup.log 2>&1"
  echo "0 4 * * 0 ${PYTHON_BIN} ${SCRIPT_PATH} cleanup >> /var/log/erp_cleanup.log 2>&1"
) | crontab -

echo "[OK] Installed automated Daily/Weekly/Monthly backup & Sunday cleanup cron jobs."
crontab -l | grep "backup_and_recovery_manager.py"
```

---

## 10. `frontend/src/components/super-admin/SuperAdminDashboard.tsx`

```tsx
"use client";

import React, { useState } from "react";

export interface SchoolTenantSummary {
  id: string;
  slug: string;
  custom_domain: string | null;
  name_en: string;
  name_ar: string;
  institution_type: "K12" | "COLLEGE" | "MULTI_CAMPUS";
  institution_sector: "PRIVATE" | "PUBLIC";
  db_host: string;
  db_name: string;
  status: "ACTIVE" | "SUSPENDED" | "PROVISIONING";
  hide_platform_branding: boolean;
  storage_quota_mb: number;
  created_at: string;
}

interface SuperAdminDashboardProps {
  initialSchools: SchoolTenantSummary[];
  adminApiKey: string;
}

export default function SuperAdminDashboard({
  initialSchools,
  adminApiKey,
}: SuperAdminDashboardProps) {
  const [schools, setSchools] = useState<SchoolTenantSummary[]>(initialSchools);
  const [showProvisionModal, setShowProvisionModal] = useState(false);
  const [useExternalDb, setUseExternalDb] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [form, setForm] = useState({
    slug: "",
    custom_domain: "",
    name_en: "",
    name_ar: "",
    institution_type: "K12",
    institution_sector: "PRIVATE",
    default_locale: "ar",
    currency_code: "YER",
    hide_platform_branding: false,
    storage_quota_mb: 5120,
    ext_db_host: "",
    ext_db_port: 5432,
    ext_db_name: "",
    ext_db_user: "",
    ext_db_password: "",
    ext_db_ssl_mode: "require",
  });

  async function handleProvision(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);

    const payload: Record<string, unknown> = {
      slug: form.slug.trim().toLowerCase(),
      custom_domain: form.custom_domain.trim() || null,
      name_en: form.name_en.trim(),
      name_ar: form.name_ar.trim(),
      institution_type: form.institution_type,
      institution_sector: form.institution_sector,
      default_locale: form.default_locale,
      currency_code: form.currency_code,
      hide_platform_branding: form.hide_platform_branding,
      storage_quota_mb: Number(form.storage_quota_mb),
      external_db: useExternalDb
        ? {
            db_host: form.ext_db_host.trim(),
            db_port: Number(form.ext_db_port),
            db_name: form.ext_db_name.trim(),
            db_user: form.ext_db_user.trim(),
            db_password: form.ext_db_password,
            db_ssl_mode: form.ext_db_ssl_mode,
          }
        : null,
    };

    try {
      const res = await fetch("/control/v1/super-admin/tenants", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Platform-Admin-Key": adminApiKey,
        },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Failed to provision school tenant.");
      }

      setSchools((prev) => [
        {
          id: data.tenant_id,
          slug: data.slug,
          custom_domain: data.custom_domain,
          name_en: form.name_en,
          name_ar: form.name_ar,
          institution_type: form.institution_type as SchoolTenantSummary["institution_type"],
          institution_sector: form.institution_sector as SchoolTenantSummary["institution_sector"],
          db_host: data.db_host,
          db_name: data.db_name,
          status: "ACTIVE",
          hide_platform_branding: form.hide_platform_branding,
          storage_quota_mb: Number(form.storage_quota_mb),
          created_at: new Date().toISOString(),
        },
        ...prev,
      ]);
      setShowProvisionModal(false);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Unexpected error");
    } finally {
      setSubmitting(false);
    }
  }

  async function toggleStatus(slug: string, currentStatus: string) {
    const nextStatus = currentStatus === "ACTIVE" ? "SUSPENDED" : "ACTIVE";
    const res = await fetch(
      `/control/v1/super-admin/tenants/${slug}/status?new_status=${nextStatus}`,
      {
        method: "PATCH",
        headers: { "X-Platform-Admin-Key": adminApiKey },
      }
    );
    if (res.ok) {
      setSchools((prev) =>
        prev.map((s) =>
          s.slug === slug
            ? { ...s, status: nextStatus as SchoolTenantSummary["status"] }
            : s
        )
      );
    }
  }

  return (
    <div className="min-h-screen bg-slate-100 p-8 text-slate-900">
      <div className="mx-auto max-w-7xl">
        {/* Header */}
        <div className="mb-8 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-extrabold text-slate-900">
              Platform Super Admin Control Plane
            </h1>
            <p className="text-sm text-slate-600">
              Manage isolated school PostgreSQL databases, custom domains, white-label settings, and SaaS quotas.
            </p>
          </div>
          <button
            onClick={() => setShowProvisionModal(true)}
            className="rounded-xl bg-blue-900 px-5 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-blue-800"
          >
            + Provision New School / University
          </button>
        </div>

        {/* Summary KPI Cards */}
        <div className="mb-8 grid gap-4 sm:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-semibold uppercase text-slate-500">Total Institutions</div>
            <div className="mt-1 text-3xl font-extrabold">{schools.length}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-semibold uppercase text-slate-500">Private Sector</div>
            <div className="mt-1 text-3xl font-extrabold text-blue-700">
              {schools.filter((s) => s.institution_sector === "PRIVATE").length}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-semibold uppercase text-slate-500">Public / Gov Schools</div>
            <div className="mt-1 text-3xl font-extrabold text-teal-700">
              {schools.filter((s) => s.institution_sector === "PUBLIC").length}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-semibold uppercase text-slate-500">External DB Hosts</div>
            <div className="mt-1 text-3xl font-extrabold text-amber-600">
              {schools.filter((s) => s.db_host !== "pgbouncer" && s.db_host !== "postgres").length}
            </div>
          </div>
        </div>

        {/* Tenants Table */}
        <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs font-bold uppercase text-slate-600">
              <tr>
                <th className="px-5 py-3.5">Institution</th>
                <th className="px-5 py-3.5">Domain / Subdomain</th>
                <th className="px-5 py-3.5">Sector & Type</th>
                <th className="px-5 py-3.5">Isolated PostgreSQL DB</th>
                <th className="px-5 py-3.5">White-Label</th>
                <th className="px-5 py-3.5">Status</th>
                <th className="px-5 py-3.5">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {schools.map((school) => (
                <tr key={school.id} className="hover:bg-slate-50">
                  <td className="px-5 py-4">
                    <div className="font-bold text-slate-900">{school.name_en}</div>
                    <div className="text-xs text-slate-500">{school.name_ar}</div>
                  </td>
                  <td className="px-5 py-4 font-mono text-xs">
                    <div>{school.slug}.erpdomain.com</div>
                    {school.custom_domain && (
                      <div className="font-semibold text-blue-700">{school.custom_domain}</div>
                    )}
                  </td>
                  <td className="px-5 py-4">
                    <span
                      className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-bold ${
                        school.institution_sector === "PUBLIC"
                          ? "bg-teal-100 text-teal-800"
                          : "bg-blue-100 text-blue-800"
                      }`}
                    >
                      {school.institution_sector}
                    </span>
                    <span className="ml-1.5 text-xs text-slate-600">
                      {school.institution_type}
                    </span>
                  </td>
                  <td className="px-5 py-4 font-mono text-xs text-slate-700">
                    <div>{school.db_name}</div>
                    <div className="text-slate-400">@{school.db_host}</div>
                  </td>
                  <td className="px-5 py-4 text-xs">
                    {school.hide_platform_branding ? (
                      <span className="font-semibold text-emerald-700">Full White-Label</span>
                    ) : (
                      <span className="text-slate-500">Co-Branded</span>
                    )}
                  </td>
                  <td className="px-5 py-4">
                    <span
                      className={`rounded-full px-2.5 py-1 text-xs font-bold ${
                        school.status === "ACTIVE"
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-rose-100 text-rose-800"
                      }`}
                    >
                      {school.status}
                    </span>
                  </td>
                  <td className="px-5 py-4">
                    <button
                      onClick={() => toggleStatus(school.slug, school.status)}
                      className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold hover:bg-slate-100"
                    >
                      {school.status === "ACTIVE" ? "Suspend" : "Activate"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Provisioning Modal */}
        {showProvisionModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
            <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-6 shadow-xl">
              <h2 className="text-xl font-bold">Provision Isolated School Tenant</h2>
              {errorMsg && (
                <div className="mt-3 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">
                  {errorMsg}
                </div>
              )}

              <form onSubmit={handleProvision} className="mt-4 space-y-4 text-sm">
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="font-semibold">Subdomain Slug *</label>
                    <input
                      required
                      placeholder="alnoor-academy"
                      value={form.slug}
                      onChange={(e) => setForm({ ...form, slug: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="font-semibold">Custom Domain (Optional)</label>
                    <input
                      placeholder="erp.alnoor.edu.ye"
                      value={form.custom_domain}
                      onChange={(e) => setForm({ ...form, custom_domain: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="font-semibold">Institution Name (English) *</label>
                    <input
                      required
                      value={form.name_en}
                      onChange={(e) => setForm({ ...form, name_en: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="font-semibold">Institution Name (Arabic) *</label>
                    <input
                      required
                      dir="rtl"
                      value={form.name_ar}
                      onChange={(e) => setForm({ ...form, name_ar: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="font-semibold">Sector</label>
                    <select
                      value={form.institution_sector}
                      onChange={(e) =>
                        setForm({ ...form, institution_sector: e.target.value })
                      }
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    >
                      <option value="PRIVATE">Private / Commercial</option>
                      <option value="PUBLIC">Public / Government</option>
                    </select>
                  </div>
                  <div>
                    <label className="font-semibold">Institution Type</label>
                    <select
                      value={form.institution_type}
                      onChange={(e) =>
                        setForm({ ...form, institution_type: e.target.value })
                      }
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    >
                      <option value="K12">K-12 School</option>
                      <option value="COLLEGE">College / University</option>
                      <option value="MULTI_CAMPUS">Multi-Campus Network</option>
                    </select>
                  </div>
                </div>

                <div className="flex items-center gap-6 pt-2">
                  <label className="flex items-center gap-2 font-semibold">
                    <input
                      type="checkbox"
                      checked={form.hide_platform_branding}
                      onChange={(e) =>
                        setForm({ ...form, hide_platform_branding: e.target.checked })
                      }
                    />
                    Hide Platform Footer (Full White-Label)
                  </label>

                  <label className="flex items-center gap-2 font-semibold text-amber-700">
                    <input
                      type="checkbox"
                      checked={useExternalDb}
                      onChange={(e) => setUseExternalDb(e.target.checked)}
                    />
                    Use Dedicated External PostgreSQL Host
                  </label>
                </div>

                {useExternalDb && (
                  <div className="grid gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 sm:grid-cols-2">
                    <input
                      required
                      placeholder="External DB Host (e.g. db.school.edu.ye)"
                      value={form.ext_db_host}
                      onChange={(e) => setForm({ ...form, ext_db_host: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <input
                      required
                      type="number"
                      placeholder="Port (5432)"
                      value={form.ext_db_port}
                      onChange={(e) =>
                        setForm({ ...form, ext_db_port: Number(e.target.value) })
                      }
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <input
                      required
                      placeholder="Database Name"
                      value={form.ext_db_name}
                      onChange={(e) => setForm({ ...form, ext_db_name: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <input
                      required
                      placeholder="Database User"
                      value={form.ext_db_user}
                      onChange={(e) => setForm({ ...form, ext_db_user: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <input
                      required
                      type="password"
                      placeholder="Database Password"
                      value={form.ext_db_password}
                      onChange={(e) =>
                        setForm({ ...form, ext_db_password: e.target.value })
                      }
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <select
                      value={form.ext_db_ssl_mode}
                      onChange={(e) =>
                        setForm({ ...form, ext_db_ssl_mode: e.target.value })
                      }
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    >
                      <option value="require">SSL: require</option>
                      <option value="verify-full">SSL: verify-full</option>
                      <option value="prefer">SSL: prefer</option>
                      <option value="disable">SSL: disable</option>
                    </select>
                  </div>
                )}

                <div className="flex justify-end gap-3 pt-4">
                  <button
                    type="button"
                    onClick={() => setShowProvisionModal(false)}
                    className="rounded-lg border border-slate-300 px-4 py-2 font-semibold"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={submitting}
                    className="rounded-lg bg-blue-900 px-5 py-2 font-bold text-white hover:bg-blue-800 disabled:opacity-50"
                  >
                    {submitting ? "Provisioning DB..." : "Create Isolated School"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
```