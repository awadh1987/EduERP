"""Phase 3 Core Accounting: Cost Centers, GL/AP/Asset Cost-Center Tagging,
and IAS 16 Fixed Asset Disposal Gain/Loss Accounts (4420 / 5460).

Revision ID: 0020_phase3_cost_centers_and_core_accounting
Revises: 0019_phase2_cash_bank_closing_reconciliation
Create Date: 2026-12-27
"""
from __future__ import annotations

from alembic import op

revision = "0020_phase3_cost_centers_and_core_accounting"
down_revision = "0019_phase2_cash_bank_closing_reconciliation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Seed canonical IAS 16 Fixed Asset Disposal Gain/Loss GL accounts
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        DECLARE
            v_rev UUID;
            v_exp UUID;
        BEGIN
            SELECT id INTO v_rev FROM gl_accounts WHERE code = '4000' LIMIT 1;
            SELECT id INTO v_exp FROM gl_accounts WHERE code = '5000' LIMIT 1;

            INSERT INTO gl_accounts (code, name_en, name_ar, account_type, parent_id, allow_posting, is_control_account)
            VALUES
                ('4420', 'Gain on Disposal of Fixed Assets', 'أرباح استبعاد الأصول الثابتة', 'REVENUE', v_rev, TRUE, FALSE),
                ('5460', 'Loss on Disposal of Fixed Assets', 'خسائر استبعاد الأصول الثابتة', 'EXPENSE', v_exp, TRUE, FALSE)
            ON CONFLICT (code) DO NOTHING;
        END $$;
        """
    )

    # ------------------------------------------------------------------
    # 2. Cost Centers table + foreign key links on journal_lines, ap_invoices, fixed_assets
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS cost_centers (
            id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code          VARCHAR(40) UNIQUE NOT NULL,
            name_en       VARCHAR(180) NOT NULL,
            name_ar       VARCHAR(180) NOT NULL,
            campus_id     UUID REFERENCES campuses(id) ON DELETE SET NULL,
            center_type   VARCHAR(30) NOT NULL DEFAULT 'DEPARTMENT'
                          CHECK (center_type IN ('CAMPUS', 'DEPARTMENT', 'PROGRAM', 'TRANSPORT', 'FACILITIES', 'ADMIN')),
            manager_name  VARCHAR(160),
            budget_annual NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (budget_annual >= 0),
            is_active     BOOLEAN NOT NULL DEFAULT TRUE,
            created_by    UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_cost_centers_campus ON cost_centers (campus_id, is_active);

        ALTER TABLE journal_lines
            ADD COLUMN IF NOT EXISTS cost_center_id UUID REFERENCES cost_centers(id) ON DELETE SET NULL;
        CREATE INDEX IF NOT EXISTS idx_journal_lines_cost_center
            ON journal_lines (cost_center_id) WHERE cost_center_id IS NOT NULL;

        ALTER TABLE ap_invoices
            ADD COLUMN IF NOT EXISTS cost_center_id UUID REFERENCES cost_centers(id) ON DELETE SET NULL;
        CREATE INDEX IF NOT EXISTS idx_ap_invoices_cost_center
            ON ap_invoices (cost_center_id) WHERE cost_center_id IS NOT NULL;

        ALTER TABLE fixed_assets
            ADD COLUMN IF NOT EXISTS cost_center_id UUID REFERENCES cost_centers(id) ON DELETE SET NULL;
        CREATE INDEX IF NOT EXISTS idx_fixed_assets_cost_center
            ON fixed_assets (cost_center_id) WHERE cost_center_id IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 3. Attach Immutable Row-Audit Trigger to cost_centers
    # ------------------------------------------------------------------
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_cost_centers ON cost_centers;
        CREATE TRIGGER trg_audit_cost_centers
            AFTER INSERT OR UPDATE OR DELETE ON cost_centers
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_cost_centers ON cost_centers;
        ALTER TABLE fixed_assets DROP COLUMN IF EXISTS cost_center_id;
        ALTER TABLE ap_invoices DROP COLUMN IF EXISTS cost_center_id;
        ALTER TABLE journal_lines DROP COLUMN IF EXISTS cost_center_id;
        DROP TABLE IF EXISTS cost_centers CASCADE;
        """
    )
