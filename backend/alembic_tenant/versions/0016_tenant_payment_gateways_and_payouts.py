"""Per-Tenant Payment Gateways, Webhook Replay Protection & Staff Payout Methods (Phase E10.3).

Revision ID: 0016_tenant_payment_gateways_and_payouts
Revises: 0015_tenant_landing_motion
Create Date: 2026-12-27 02:35:00.000000

Isolated Tenant-Plane Schema additions:
  - tenant_payment_gateways:
      Per-school merchant/bank/mobile-wallet gateway configurations encrypted with
      `DB_ENCRYPTION_KEY` so every school collects tuition, installments, canteen wallet
      top-ups, and remote exam / registration fees directly into its own accounts.
  - tenant_payment_webhook_events:
      Durable `UNIQUE (provider, event_id)` deduplication & audit log for per-tenant
      payment callbacks wired to balanced Double-Entry GL journal entries.
  - staff_payout_methods:
      Per-teacher & per-staff payout method preferences (`BANK_WPS`, `MOBILE_WALLET`,
      `CASH_VOUCHER`, `CHEQUE`) with Fernet-encrypted IBAN/wallet destination details.
  - payroll_disbursement_batches:
      Idempotent payroll disbursement batch ledger linking WPS CSV exports, mobile wallet
      payout payloads, and balanced Payroll GL disbursement journal entries.

All tables attach the immutable `record_row_audit_event()` audit trigger when present.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0016_tenant_payment_gateways_and_payouts"
down_revision: Union[str, None] = "0015_tenant_landing_motion"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Per-School Payment Gateways Credential Vault (`tenant_payment_gateways`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_payment_gateways (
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
            supported_purposes JSONB NOT NULL
                DEFAULT '["STUDENT_INVOICE","INSTALLMENT","CANTEEN_WALLET","REMOTE_EXAM","REGISTRATION_FEE"]'::jsonb
                CHECK (jsonb_typeof(supported_purposes) = 'array'),
            supported_currencies JSONB NOT NULL DEFAULT '["YER","SAR","USD"]'::jsonb
                CHECK (jsonb_typeof(supported_currencies) = 'array'),
            public_config_json JSONB NOT NULL DEFAULT '{}'::jsonb
                CHECK (jsonb_typeof(public_config_json) = 'object'),
            encrypted_credentials TEXT,
            gl_clearing_account_code VARCHAR(20) NOT NULL DEFAULT '1103',
            updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_tenant_payment_gateways_enabled
            ON tenant_payment_gateways (is_enabled, adapter_type);
        """
    )

    # ------------------------------------------------------------------
    # 2. Per-Tenant Inbound Webhook Deduplication Ledger (`tenant_payment_webhook_events`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_payment_webhook_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            provider VARCHAR(50) NOT NULL,
            event_id VARCHAR(180) NOT NULL,
            event_type VARCHAR(100) NOT NULL,
            payment_purpose VARCHAR(40) NOT NULL DEFAULT 'STUDENT_INVOICE'
                CHECK (payment_purpose IN (
                    'STUDENT_INVOICE', 'INSTALLMENT', 'CANTEEN_WALLET',
                    'REMOTE_EXAM', 'REGISTRATION_FEE'
                )),
            student_id UUID REFERENCES students(id) ON DELETE SET NULL,
            invoice_id UUID REFERENCES student_invoices(id) ON DELETE SET NULL,
            receipt_id UUID REFERENCES payment_receipts(id) ON DELETE SET NULL,
            journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE SET NULL,
            signature_verified BOOLEAN NOT NULL DEFAULT FALSE,
            processing_status VARCHAR(30) NOT NULL DEFAULT 'PROCESSED'
                CHECK (processing_status IN (
                    'RECEIVED', 'PROCESSED', 'DUPLICATE_IGNORED', 'REJECTED', 'FAILED'
                )),
            payload_sha256 VARCHAR(64) NOT NULL,
            payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_tenant_payment_webhook_events_provider_event UNIQUE (provider, event_id)
        );

        CREATE INDEX IF NOT EXISTS idx_tenant_webhook_events_student
            ON tenant_payment_webhook_events (student_id, created_at DESC)
            WHERE student_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_tenant_webhook_events_invoice
            ON tenant_payment_webhook_events (invoice_id)
            WHERE invoice_id IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 3. Per-Teacher & Per-Staff Encrypted Payout Methods (`staff_payout_methods`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staff_payout_methods (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            staff_id UUID UNIQUE NOT NULL REFERENCES staff_profiles(id) ON DELETE CASCADE,
            payout_method VARCHAR(30) NOT NULL
                CHECK (payout_method IN (
                    'BANK_WPS', 'MOBILE_WALLET', 'CASH_VOUCHER', 'CHEQUE'
                )),
            bank_code VARCHAR(32),
            bank_name VARCHAR(150),
            wallet_provider VARCHAR(50),
            account_holder_name VARCHAR(200) NOT NULL,
            masked_destination VARCHAR(64) NOT NULL,
            encrypted_account_details TEXT NOT NULL,
            currency_code VARCHAR(8) NOT NULL DEFAULT 'YER',
            is_verified BOOLEAN NOT NULL DEFAULT FALSE,
            updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_staff_payout_methods_method
            ON staff_payout_methods (payout_method, wallet_provider);
        """
    )

    # ------------------------------------------------------------------
    # 4. Idempotent Payroll Disbursement Batches (`payroll_disbursement_batches`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS payroll_disbursement_batches (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            payroll_run_id UUID NOT NULL REFERENCES payroll_runs(id) ON DELETE RESTRICT,
            idempotency_key VARCHAR(128) UNIQUE NOT NULL,
            disbursement_date DATE NOT NULL DEFAULT CURRENT_DATE,
            currency_code VARCHAR(8) NOT NULL DEFAULT 'YER',
            total_amount NUMERIC(14,2) NOT NULL CHECK (total_amount > 0),
            staff_count INT NOT NULL DEFAULT 0 CHECK (staff_count >= 0),
            channel_breakdown_json JSONB NOT NULL DEFAULT '{}'::jsonb
                CHECK (jsonb_typeof(channel_breakdown_json) = 'object'),
            wps_csv_checksum_sha256 VARCHAR(64),
            wallet_batch_payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE SET NULL,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_payroll_disbursement_batches_run
            ON payroll_disbursement_batches (payroll_run_id, created_at DESC);
        """
    )

    # ------------------------------------------------------------------
    # 5. Attach Immutable Audit Triggers (`record_row_audit_event`)
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        DECLARE
            tbl TEXT;
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                FOREACH tbl IN ARRAY ARRAY[
                    'tenant_payment_gateways',
                    'tenant_payment_webhook_events',
                    'staff_payout_methods',
                    'payroll_disbursement_batches'
                ]
                LOOP
                    EXECUTE format('DROP TRIGGER IF EXISTS trg_audit_%I ON %I;', tbl, tbl);
                    EXECUTE format(
                        'CREATE TRIGGER trg_audit_%I AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();',
                        tbl, tbl
                    );
                END LOOP;
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_payroll_disbursement_batches ON payroll_disbursement_batches;
        DROP TRIGGER IF EXISTS trg_audit_staff_payout_methods ON staff_payout_methods;
        DROP TRIGGER IF EXISTS trg_audit_tenant_payment_webhook_events ON tenant_payment_webhook_events;
        DROP TRIGGER IF EXISTS trg_audit_tenant_payment_gateways ON tenant_payment_gateways;
        """
    )
    op.execute("DROP TABLE IF EXISTS payroll_disbursement_batches CASCADE;")
    op.execute("DROP TABLE IF EXISTS staff_payout_methods CASCADE;")
    op.execute("DROP TABLE IF EXISTS tenant_payment_webhook_events CASCADE;")
    op.execute("DROP TABLE IF EXISTS tenant_payment_gateways CASCADE;")
