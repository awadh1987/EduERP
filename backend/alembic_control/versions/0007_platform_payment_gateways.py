"""Platform Payment Gateways, Encrypted Credential Vault & SaaS Webhook Replay Protection (Phase E10.3).

Revision ID: 0007_platform_payment_gateways
Revises: 0006_tenant_self_registration
Create Date: 2026-12-27 02:30:00.000000

Control-Plane Schema (`erp_control_plane`) additions:
  - platform_payment_gateways:
      Stores School Education Cloud (سحابة التعليم المدرسي) platform-level SaaS payment
      gateway configurations (Stripe, Regional Cards, Mobile Wallets, Bank Transfer, Cash, Cheque)
      with secrets Fernet-encrypted using `DB_ENCRYPTION_KEY`.
  - saas_webhook_events:
      Durable deduplication & audit log for inbound SaaS payment webhooks keyed by
      `UNIQUE (provider, event_id)` to enforce idempotent `DUPLICATE_IGNORED` replay protection.
  - saas_payments (ALTER TABLE):
      Extends platform payment records with gateway provider, checkout session reference,
      confined bank-transfer slip path, and Super Admin Maker-Checker verification metadata.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0007_platform_payment_gateways"
down_revision: Union[str, None] = "0006_tenant_self_registration"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Platform SaaS Payment Gateways Credential Vault
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_payment_gateways (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            provider VARCHAR(50) UNIQUE NOT NULL,
            adapter_type VARCHAR(30) NOT NULL
                CHECK (adapter_type IN (
                    'STRIPE', 'REGIONAL_CARD', 'MOBILE_WALLET',
                    'BANK_TRANSFER', 'CASH', 'CHEQUE'
                )),
            display_name_en VARCHAR(150) NOT NULL,
            display_name_ar VARCHAR(150) NOT NULL,
            is_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            is_sandbox BOOLEAN NOT NULL DEFAULT TRUE,
            supported_currencies JSONB NOT NULL DEFAULT '["USD","SAR","YER"]'::jsonb
                CHECK (jsonb_typeof(supported_currencies) = 'array'),
            public_config_json JSONB NOT NULL DEFAULT '{}'::jsonb
                CHECK (jsonb_typeof(public_config_json) = 'object'),
            encrypted_credentials TEXT,
            webhook_url_path VARCHAR(255),
            updated_by VARCHAR(150),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_platform_payment_gateways_enabled
            ON platform_payment_gateways (is_enabled, adapter_type);
        """
    )

    # ------------------------------------------------------------------
    # 2. Extend `saas_payments` with Gateway Checkout & Bank-Slip Verification Fields
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE saas_payments
            ADD COLUMN IF NOT EXISTS gateway_provider VARCHAR(50),
            ADD COLUMN IF NOT EXISTS checkout_session_id VARCHAR(180),
            ADD COLUMN IF NOT EXISTS proof_attachment_url TEXT,
            ADD COLUMN IF NOT EXISTS verification_status VARCHAR(30) NOT NULL DEFAULT 'VERIFIED',
            ADD COLUMN IF NOT EXISTS verified_by VARCHAR(150),
            ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ;

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_saas_payments_verification_status'
            ) THEN
                ALTER TABLE saas_payments
                    ADD CONSTRAINT chk_saas_payments_verification_status
                    CHECK (verification_status IN (
                        'PENDING_VERIFICATION', 'VERIFIED', 'REJECTED', 'VOIDED'
                    ));
            END IF;
        END $$;

        CREATE INDEX IF NOT EXISTS idx_saas_payments_verification_status
            ON saas_payments (verification_status, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_saas_payments_checkout_session
            ON saas_payments (checkout_session_id)
            WHERE checkout_session_id IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 3. Inbound SaaS Payment Webhook Replay Protection Ledger (`saas_webhook_events`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS saas_webhook_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            provider VARCHAR(50) NOT NULL,
            event_id VARCHAR(180) NOT NULL,
            event_type VARCHAR(100) NOT NULL,
            invoice_id UUID REFERENCES saas_invoices(id) ON DELETE SET NULL,
            tenant_id UUID REFERENCES tenants(id) ON DELETE SET NULL,
            payment_id UUID REFERENCES saas_payments(id) ON DELETE SET NULL,
            signature_verified BOOLEAN NOT NULL DEFAULT FALSE,
            processing_status VARCHAR(30) NOT NULL DEFAULT 'PROCESSED'
                CHECK (processing_status IN (
                    'RECEIVED', 'PROCESSED', 'DUPLICATE_IGNORED', 'REJECTED', 'FAILED'
                )),
            payload_sha256 VARCHAR(64) NOT NULL,
            payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_saas_webhook_events_provider_event UNIQUE (provider, event_id)
        );

        CREATE INDEX IF NOT EXISTS idx_saas_webhook_events_tenant_created
            ON saas_webhook_events (tenant_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_saas_webhook_events_invoice
            ON saas_webhook_events (invoice_id)
            WHERE invoice_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS saas_webhook_events CASCADE;")
    op.execute(
        """
        DROP INDEX IF EXISTS idx_saas_payments_checkout_session;
        DROP INDEX IF EXISTS idx_saas_payments_verification_status;

        ALTER TABLE saas_payments
            DROP CONSTRAINT IF EXISTS chk_saas_payments_verification_status;

        ALTER TABLE saas_payments
            DROP COLUMN IF EXISTS verified_at,
            DROP COLUMN IF EXISTS verified_by,
            DROP COLUMN IF EXISTS verification_status,
            DROP COLUMN IF EXISTS proof_attachment_url,
            DROP COLUMN IF EXISTS checkout_session_id,
            DROP COLUMN IF EXISTS gateway_provider;
        """
    )
    op.execute("DROP TABLE IF EXISTS platform_payment_gateways CASCADE;")
