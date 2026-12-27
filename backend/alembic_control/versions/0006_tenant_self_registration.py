"""Public Tenant Self-Registration, OTP Outbox & Custom Domain Ownership Verification (Phase E10.2).

Revision ID: 0006_tenant_self_registration
Revises: 0005_saas_billing_and_gates
Create Date: 2026-12-27 02:00:00.000000

Control-Plane Schema (`erp_control_plane`) additions:
  - tenant_registrations:
      Tracks public self-registration requests, idempotency keys, hashed admin passwords,
      encrypted external PostgreSQL configs, hashed 6-digit email OTPs, async Celery
      provisioning steps, live tenant URLs, and DNS verification instructions.
  - notification_outbox:
      Control-plane durable outbox for pre-provisioning onboarding OTP / verification
      emails before an isolated tenant database exists.
  - tenants (ALTER TABLE):
      Adds custom_domain_verification_token, custom_domain_status
      (NOT_CONFIGURED | PENDING_DNS | DNS_VERIFIED | TLS_ACTIVE | FAILED),
      custom_domain_verified_at, custom_domain_last_error, and case-insensitive
      unique custom domain index.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0006_tenant_self_registration"
down_revision: Union[str, None] = "0005_saas_billing_and_gates"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Extend `tenants` with Custom Domain Ownership Token & Lifecycle Status
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE tenants
            ADD COLUMN IF NOT EXISTS custom_domain_verification_token VARCHAR(128),
            ADD COLUMN IF NOT EXISTS custom_domain_status VARCHAR(30) NOT NULL DEFAULT 'NOT_CONFIGURED',
            ADD COLUMN IF NOT EXISTS custom_domain_verified_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS custom_domain_last_error TEXT;

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_tenants_custom_domain_status'
            ) THEN
                ALTER TABLE tenants
                    ADD CONSTRAINT chk_tenants_custom_domain_status
                    CHECK (custom_domain_status IN (
                        'NOT_CONFIGURED', 'PENDING_DNS', 'DNS_VERIFIED', 'TLS_ACTIVE', 'FAILED'
                    ));
            END IF;
        END $$;

        -- Backfill existing rows cleanly without disrupting pre-existing verified custom domains
        UPDATE tenants
        SET custom_domain_status = CASE
            WHEN custom_domain IS NULL THEN 'NOT_CONFIGURED'
            WHEN custom_domain_tls_status = 'ISSUED' THEN 'TLS_ACTIVE'
            WHEN custom_domain_verified = TRUE THEN 'DNS_VERIFIED'
            ELSE 'PENDING_DNS'
        END
        WHERE custom_domain IS NOT NULL;

        CREATE UNIQUE INDEX IF NOT EXISTS uq_tenants_custom_domain_lower
            ON tenants (LOWER(custom_domain))
            WHERE custom_domain IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 2. Public Tenant Self-Registration Pipeline (`tenant_registrations`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_registrations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            registration_token VARCHAR(128) UNIQUE NOT NULL,
            idempotency_key VARCHAR(128) UNIQUE NOT NULL,

            -- School identity & topology
            school_name_en VARCHAR(255) NOT NULL,
            school_name_ar VARCHAR(255) NOT NULL,
            slug VARCHAR(63) NOT NULL,
            institution_sector VARCHAR(20) NOT NULL
                CHECK (institution_sector IN ('PRIVATE', 'PUBLIC')),
            institution_type VARCHAR(30) NOT NULL
                CHECK (institution_type IN ('K12', 'COLLEGE', 'MULTI_CAMPUS')),
            default_locale VARCHAR(5) NOT NULL DEFAULT 'ar'
                CHECK (default_locale IN ('ar', 'en')),
            currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',

            -- Initial school admin credentials (password stored strictly as bcrypt hash)
            admin_full_name_en VARCHAR(255) NOT NULL,
            admin_full_name_ar VARCHAR(255) NOT NULL,
            admin_email VARCHAR(255) NOT NULL,
            admin_phone VARCHAR(50),
            admin_password_hash TEXT NOT NULL,

            -- Commercial plan & optional infrastructure add-ons
            saas_plan_code VARCHAR(50) NOT NULL,
            coupon_code VARCHAR(64),
            db_hosting_mode VARCHAR(30) NOT NULL DEFAULT 'MANAGED_CLUSTER'
                CHECK (db_hosting_mode IN ('MANAGED_CLUSTER', 'EXTERNAL_POSTGRES')),
            external_db_config_encrypted TEXT,
            custom_domain VARCHAR(255),
            custom_domain_verification_token VARCHAR(128),

            -- OTP email verification (stored strictly as SHA-256 hash)
            otp_code_hash VARCHAR(128) NOT NULL,
            otp_expires_at TIMESTAMPTZ NOT NULL,
            otp_attempts INT NOT NULL DEFAULT 0 CHECK (otp_attempts >= 0),
            verified_at TIMESTAMPTZ,

            -- Async Celery provisioning progress & result
            status VARCHAR(30) NOT NULL DEFAULT 'PENDING_VERIFICATION'
                CHECK (status IN (
                    'PENDING_VERIFICATION',
                    'VERIFIED',
                    'QUEUED',
                    'PROVISIONING_DB',
                    'MIGRATING_SCHEMA',
                    'SEEDING_TENANT',
                    'INITIALIZING_BILLING',
                    'COMPLETED',
                    'FAILED',
                    'EXPIRED'
                )),
            progress_percent INT NOT NULL DEFAULT 10
                CHECK (progress_percent BETWEEN 0 AND 100),
            current_step VARCHAR(64) NOT NULL DEFAULT 'AWAITING_OTP_VERIFICATION',
            error_message TEXT,
            celery_task_id VARCHAR(128),
            tenant_id UUID REFERENCES tenants(id) ON DELETE SET NULL,
            subscription_status VARCHAR(30),
            live_url VARCHAR(255),
            dns_instructions_json JSONB,
            client_ip VARCHAR(64),

            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_tenant_registrations_slug_status
            ON tenant_registrations (LOWER(slug), status);
        CREATE INDEX IF NOT EXISTS idx_tenant_registrations_email_created
            ON tenant_registrations (LOWER(admin_email), created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_tenant_registrations_custom_domain
            ON tenant_registrations (LOWER(custom_domain))
            WHERE custom_domain IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_tenant_registrations_status
            ON tenant_registrations (status, created_at DESC);
        """
    )

    # ------------------------------------------------------------------
    # 3. Control-Plane Notification Outbox (Pre-Provisioning OTP Verification)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS notification_outbox (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            registration_id UUID REFERENCES tenant_registrations(id) ON DELETE CASCADE,
            channel VARCHAR(20) NOT NULL DEFAULT 'EMAIL'
                CHECK (channel IN ('EMAIL', 'SMS', 'WHATSAPP', 'TELEGRAM', 'PUSH')),
            recipient VARCHAR(255) NOT NULL,
            subject VARCHAR(255),
            body TEXT NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'QUEUED'
                CHECK (status IN ('QUEUED', 'SENT', 'FAILED', 'DEAD_LETTER')),
            retry_count INT NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
            provider_message_id VARCHAR(255),
            error_message TEXT,
            metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            scheduled_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            sent_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_ctrl_notification_outbox_status_sched
            ON notification_outbox (status, scheduled_at ASC);
        CREATE INDEX IF NOT EXISTS idx_ctrl_notification_outbox_registration
            ON notification_outbox (registration_id)
            WHERE registration_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS notification_outbox CASCADE;")
    op.execute("DROP TABLE IF EXISTS tenant_registrations CASCADE;")
    op.execute(
        """
        DROP INDEX IF EXISTS uq_tenants_custom_domain_lower;

        ALTER TABLE tenants
            DROP CONSTRAINT IF EXISTS chk_tenants_custom_domain_status;

        ALTER TABLE tenants
            DROP COLUMN IF EXISTS custom_domain_last_error,
            DROP COLUMN IF EXISTS custom_domain_verified_at,
            DROP COLUMN IF EXISTS custom_domain_status,
            DROP COLUMN IF EXISTS custom_domain_verification_token;
        """
    )
