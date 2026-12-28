"""Control Plane Migration 0011: Platform Notification Providers & Encrypted S3/R2 Backup Settings.

Revision ID: 0011_platform_notification_and_backup_settings
Revises: 0010_global_credential_registry
Create Date: 2026-12-28

Adds two singleton control-plane tables with Fernet-encrypted secret columns:
1. `platform_notification_settings`:
   - Platform SMTP relay (fallback to `.env` `SMTP_*`)
   - Platform WhatsApp / Outbound Webhook provider supporting:
     `EVOLUTION_API`, `META_CLOUD`, `ULTRAMSG`, `TWILIO`, `WEBHOOK_HMAC`, `NONE`
   - Custom HMAC-SHA256 signed webhook endpoint & encrypted secret (`X-EduERP-Signature`)
   - `allow_tenant_fallback` toggle so tenants can inherit the shared platform relay
2. `platform_backup_settings`:
   - Encrypted S3 / Cloudflare R2 off-site mirror credentials & GFS retention policy
   - Last connection test, off-site sync, and backup health telemetry
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0011_platform_notification_and_backup_settings"
down_revision: Union[str, None] = "0010_global_credential_registry"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_notification_settings (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            singleton_key               VARCHAR(32) NOT NULL UNIQUE DEFAULT 'default',

            -- Platform SMTP Relay
            smtp_enabled                BOOLEAN NOT NULL DEFAULT FALSE,
            smtp_host                   VARCHAR(255) NOT NULL DEFAULT '',
            smtp_port                   INTEGER NOT NULL DEFAULT 587 CHECK (smtp_port >= 1 AND smtp_port <= 65535),
            smtp_username               VARCHAR(255),
            smtp_password_encrypted     TEXT,
            smtp_from_email             VARCHAR(255),
            smtp_from_name              VARCHAR(160) NOT NULL DEFAULT 'EduCloud ERP',
            smtp_use_tls                BOOLEAN NOT NULL DEFAULT TRUE,
            smtp_use_ssl                BOOLEAN NOT NULL DEFAULT FALSE,

            -- Platform WhatsApp / Outbound Webhook Provider
            whatsapp_enabled            BOOLEAN NOT NULL DEFAULT FALSE,
            whatsapp_provider           VARCHAR(32) NOT NULL DEFAULT 'NONE'
                CHECK (whatsapp_provider IN (
                    'NONE', 'EVOLUTION_API', 'META_CLOUD', 'ULTRAMSG', 'TWILIO', 'WEBHOOK_HMAC'
                )),
            whatsapp_endpoint_url       TEXT,
            whatsapp_sender_id          VARCHAR(160),
            whatsapp_api_token_encrypted TEXT,
            whatsapp_extra_config       JSONB NOT NULL DEFAULT '{}'::jsonb,

            -- Optional Custom HMAC-SHA256 Signed JSON Webhook (`X-EduERP-Signature`)
            webhook_enabled             BOOLEAN NOT NULL DEFAULT FALSE,
            webhook_url                 TEXT,
            webhook_secret_encrypted    TEXT,

            -- Shared relay fallback permission for tenants
            allow_tenant_fallback       BOOLEAN NOT NULL DEFAULT TRUE,

            -- Live test telemetry
            last_smtp_test_at           TIMESTAMPTZ,
            last_smtp_test_status       VARCHAR(32),
            last_smtp_test_error        TEXT,
            last_whatsapp_test_at       TIMESTAMPTZ,
            last_whatsapp_test_status   VARCHAR(32),
            last_whatsapp_test_error    TEXT,

            updated_by                  VARCHAR(180),
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        INSERT INTO platform_notification_settings (singleton_key)
        VALUES ('default')
        ON CONFLICT (singleton_key) DO NOTHING;

        CREATE TABLE IF NOT EXISTS platform_backup_settings (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            singleton_key               VARCHAR(32) NOT NULL UNIQUE DEFAULT 'default',

            -- Off-Site S3 / Cloudflare R2 Mirror Config
            s3_enabled                  BOOLEAN NOT NULL DEFAULT FALSE,
            endpoint_url                TEXT,
            bucket                      VARCHAR(128) NOT NULL DEFAULT '',
            region                      VARCHAR(64) NOT NULL DEFAULT 'auto',
            prefix                      VARCHAR(160) NOT NULL DEFAULT 'eduerp-backups',
            access_key_id               VARCHAR(255),
            secret_access_key_encrypted TEXT,
            sse_algorithm               VARCHAR(32) NOT NULL DEFAULT 'AES256',

            -- GFS Retention Policy
            retention_daily_days        INTEGER NOT NULL DEFAULT 14 CHECK (retention_daily_days >= 1 AND retention_daily_days <= 365),
            retention_weekly_weeks      INTEGER NOT NULL DEFAULT 4 CHECK (retention_weekly_weeks >= 1 AND retention_weekly_weeks <= 104),
            retention_monthly_months    INTEGER NOT NULL DEFAULT 12 CHECK (retention_monthly_months >= 1 AND retention_monthly_months <= 120),
            retention_days              INTEGER NOT NULL DEFAULT 30 CHECK (retention_days >= 1 AND retention_days <= 3650),

            -- Telemetry
            last_test_at                TIMESTAMPTZ,
            last_test_status            VARCHAR(32),
            last_test_message           TEXT,
            last_sync_at                TIMESTAMPTZ,
            last_sync_status            VARCHAR(32),
            last_sync_summary_json      JSONB NOT NULL DEFAULT '{}'::jsonb,
            last_verify_at              TIMESTAMPTZ,
            last_verify_status          VARCHAR(32),
            last_verify_summary_json    JSONB NOT NULL DEFAULT '{}'::jsonb,

            updated_by                  VARCHAR(180),
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        INSERT INTO platform_backup_settings (singleton_key)
        VALUES ('default')
        ON CONFLICT (singleton_key) DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS platform_backup_settings;
        DROP TABLE IF EXISTS platform_notification_settings;
        """
    )
