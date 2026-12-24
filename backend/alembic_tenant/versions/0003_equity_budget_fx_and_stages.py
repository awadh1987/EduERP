"""Phase 8: FX rates, multi-currency snapshots, budget lines, equity/custodian ledgers, and Pre-0 to Postgrad academic hierarchy.

Revision ID: 0003_equity_budget_fx_and_stages
Revises: 0001_init_tenant_schema
Create Date: 2026-07-01 00:00:00
"""
from __future__ import annotations

from alembic import op

revision: str = "0003_equity_budget_fx_and_stages"
down_revision: str | None = "0001_init_tenant_schema"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. FX Rates Registry (Multi-Currency & Locked Rate Snapshots)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS fx_rates (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            base_currency   VARCHAR(3) NOT NULL,
            quote_currency  VARCHAR(3) NOT NULL,
            rate            NUMERIC(14,6) NOT NULL CHECK (rate > 0),
            effective_date  DATE NOT NULL,
            locked_at       TIMESTAMPTZ,
            notes           TEXT,
            created_by      UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (base_currency, quote_currency, effective_date),
            CHECK (base_currency <> quote_currency)
        );
        CREATE INDEX IF NOT EXISTS idx_fx_rates_pair_date
            ON fx_rates (base_currency, quote_currency, effective_date DESC);
        """
    )

    # ------------------------------------------------------------------
    # 2. Annual & Monthly Budget Lines (H1/H2, OPEX vs CAPEX, Gender Scope)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS budget_lines (
            id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            academic_year_id      UUID NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            campus_id             UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            gl_account_id         UUID REFERENCES gl_accounts(id) ON DELETE RESTRICT,
            gl_code               VARCHAR(30) NOT NULL,
            category              VARCHAR(80) NOT NULL,
            cost_class            VARCHAR(10) NOT NULL CHECK (cost_class IN ('OPEX', 'CAPEX')),
            period_half           VARCHAR(2) NOT NULL CHECK (period_half IN ('H1', 'H2')),
            currency_code         VARCHAR(3) NOT NULL DEFAULT 'YER',
            month_num             SMALLINT NOT NULL CHECK (month_num BETWEEN 1 AND 12),
            fx_rate_used          NUMERIC(14,6) NOT NULL DEFAULT 530.000000 CHECK (fx_rate_used > 0),
            planned_amount        NUMERIC(14,2) NOT NULL CHECK (planned_amount >= 0),
            base_currency_amount  NUMERIC(14,2) NOT NULL CHECK (base_currency_amount >= 0),
            gender_scope          VARCHAR(10) NOT NULL DEFAULT 'ALL'
                                  CHECK (gender_scope IN ('MALE', 'FEMALE', 'ALL')),
            line_description_en   VARCHAR(200),
            line_description_ar   VARCHAR(200),
            created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (academic_year_id, campus_id, gl_code, category, cost_class, month_num, gender_scope)
        );
        CREATE INDEX IF NOT EXISTS idx_budget_lines_year_campus
            ON budget_lines (academic_year_id, campus_id, period_half, month_num);
        CREATE INDEX IF NOT EXISTS idx_budget_lines_gl_cost
            ON budget_lines (gl_code, cost_class);
        """
    )

    # ------------------------------------------------------------------
    # 3. Shareholders Equity Sub-Ledger (GL 3100) & Custodian Clearing (GL 1150)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS shareholders_equity (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            partner_code      VARCHAR(30) NOT NULL UNIQUE,
            partner_name_en   VARCHAR(160) NOT NULL,
            partner_name_ar   VARCHAR(160) NOT NULL,
            role_type         VARCHAR(30) NOT NULL
                              CHECK (role_type IN ('FOUNDER', 'MANAGING_PARTNER', 'INVESTOR', 'CUSTODIAN_PARTNER', 'INSTITUTIONAL')),
            shares_count      NUMERIC(10,2) NOT NULL DEFAULT 0 CHECK (shares_count >= 0),
            capital_amount    NUMERIC(14,2) NOT NULL CHECK (capital_amount >= 0),
            currency_code     VARCHAR(3) NOT NULL DEFAULT 'YER',
            fx_rate_used      NUMERIC(14,6) NOT NULL DEFAULT 530.000000 CHECK (fx_rate_used > 0),
            ownership_pct     NUMERIC(6,3) NOT NULL CHECK (ownership_pct >= 0 AND ownership_pct <= 100),
            direction         VARCHAR(20) NOT NULL DEFAULT 'CONTRIBUTION'
                              CHECK (direction IN ('CONTRIBUTION', 'DISTRIBUTION', 'BUYBACK', 'ADJUSTMENT')),
            status            VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
                              CHECK (status IN ('ACTIVE', 'PENDING', 'SETTLED', 'EXITED')),
            gl_account_code   VARCHAR(30) NOT NULL DEFAULT '3100',
            effective_date    DATE NOT NULL DEFAULT CURRENT_DATE,
            notes             TEXT,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_shareholders_equity_status
            ON shareholders_equity (status, gl_account_code);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS custodian_clearing_entries (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            entry_code        VARCHAR(40) NOT NULL UNIQUE,
            partner_code      VARCHAR(30) NOT NULL,
            custodian_name_en VARCHAR(160) NOT NULL,
            custodian_name_ar VARCHAR(160) NOT NULL,
            role_type         VARCHAR(30) NOT NULL DEFAULT 'COLLECTOR'
                              CHECK (role_type IN ('PARTNER', 'COLLECTOR', 'CAMPUS_CASHIER', 'AGENT')),
            campus_id         UUID REFERENCES campuses(id) ON DELETE SET NULL,
            capital_amount    NUMERIC(14,2) NOT NULL CHECK (capital_amount >= 0),
            settled_amount    NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (settled_amount >= 0),
            currency_code     VARCHAR(3) NOT NULL DEFAULT 'YER',
            fx_rate_used      NUMERIC(14,6) NOT NULL DEFAULT 530.000000 CHECK (fx_rate_used > 0),
            ownership_pct     NUMERIC(6,3) NOT NULL DEFAULT 0.000 CHECK (ownership_pct >= 0 AND ownership_pct <= 100),
            direction         VARCHAR(20) NOT NULL
                              CHECK (direction IN ('HOLDING', 'REMITTED_TO_BANK', 'DISBURSED', 'OFFSET')),
            status            VARCHAR(20) NOT NULL DEFAULT 'OPEN'
                              CHECK (status IN ('OPEN', 'PARTIAL', 'SETTLED', 'DISPUTED')),
            gl_account_code   VARCHAR(30) NOT NULL DEFAULT '1150',
            journal_entry_id  UUID REFERENCES journal_entries(id) ON DELETE SET NULL,
            recorded_date     DATE NOT NULL DEFAULT CURRENT_DATE,
            settled_at        TIMESTAMPTZ,
            notes             TEXT,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (settled_amount <= capital_amount)
        );
        CREATE INDEX IF NOT EXISTS idx_custodian_clearing_status
            ON custodian_clearing_entries (status, partner_code, gl_account_code);
        """
    )

    # ------------------------------------------------------------------
    # 4. Multi-Currency FX Snapshots on Invoices, Receipts, and GL Lines
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE student_invoices
            ADD COLUMN IF NOT EXISTS currency_code VARCHAR(3) NOT NULL DEFAULT 'YER',
            ADD COLUMN IF NOT EXISTS fx_rate_used NUMERIC(14,6) NOT NULL DEFAULT 1.000000,
            ADD COLUMN IF NOT EXISTS base_currency_amount NUMERIC(14,2);

        UPDATE student_invoices
        SET base_currency_amount = net_amount
        WHERE base_currency_amount IS NULL;

        ALTER TABLE student_invoices
            DROP CONSTRAINT IF EXISTS chk_student_invoices_fx_positive,
            ADD CONSTRAINT chk_student_invoices_fx_positive CHECK (fx_rate_used > 0);
        """
    )

    op.execute(
        """
        ALTER TABLE payment_receipts
            ADD COLUMN IF NOT EXISTS currency_code VARCHAR(3) NOT NULL DEFAULT 'YER',
            ADD COLUMN IF NOT EXISTS fx_rate_used NUMERIC(14,6) NOT NULL DEFAULT 1.000000,
            ADD COLUMN IF NOT EXISTS base_currency_amount NUMERIC(14,2);

        UPDATE payment_receipts
        SET base_currency_amount = amount
        WHERE base_currency_amount IS NULL;

        ALTER TABLE payment_receipts
            DROP CONSTRAINT IF EXISTS chk_payment_receipts_fx_positive,
            ADD CONSTRAINT chk_payment_receipts_fx_positive CHECK (fx_rate_used > 0);
        """
    )

    op.execute(
        """
        ALTER TABLE journal_lines
            ADD COLUMN IF NOT EXISTS currency_code VARCHAR(3) NOT NULL DEFAULT 'YER',
            ADD COLUMN IF NOT EXISTS fx_rate_used NUMERIC(14,6) NOT NULL DEFAULT 1.000000,
            ADD COLUMN IF NOT EXISTS base_currency_amount NUMERIC(14,2);

        UPDATE journal_lines
        SET base_currency_amount = GREATEST(debit, credit)
        WHERE base_currency_amount IS NULL;

        ALTER TABLE journal_lines
            DROP CONSTRAINT IF EXISTS chk_journal_lines_fx_positive,
            ADD CONSTRAINT chk_journal_lines_fx_positive CHECK (fx_rate_used > 0);
        """
    )

    # ------------------------------------------------------------------
    # 5. Separated Education Hierarchy: Pre-0 -> K-12 -> College -> Postgrad
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE programs_or_grades
            ADD COLUMN IF NOT EXISTS stage_name_en VARCHAR(80),
            ADD COLUMN IF NOT EXISTS stage_name_ar VARCHAR(80);

        ALTER TABLE programs_or_grades
            DROP CONSTRAINT IF EXISTS chk_programs_stage_code,
            ADD CONSTRAINT chk_programs_stage_code CHECK (
                stage_code IS NULL
                OR stage_code IN ('PRE_K', 'PRIMARY', 'PREP', 'SECONDARY', 'COLLEGE', 'POSTGRAD')
            );

        CREATE INDEX IF NOT EXISTS idx_programs_stage_sequence
            ON programs_or_grades (stage_code, sequence_order);
        """
    )

    op.execute(
        """
        ALTER TABLE sections
            ADD COLUMN IF NOT EXISTS section_code VARCHAR(30),
            ADD COLUMN IF NOT EXISTS gender_scope VARCHAR(10) NOT NULL DEFAULT 'MIXED';

        ALTER TABLE sections
            DROP CONSTRAINT IF EXISTS chk_sections_gender_scope,
            ADD CONSTRAINT chk_sections_gender_scope CHECK (
                gender_scope IN ('MALE', 'FEMALE', 'MIXED')
            );

        CREATE UNIQUE INDEX IF NOT EXISTS uq_sections_program_section_code
            ON sections (program_grade_id, section_code)
            WHERE section_code IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 6. Attach Immutable Audit Triggers to New Financial Tables
    # ------------------------------------------------------------------
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_fx_rates ON fx_rates;
        CREATE TRIGGER trg_audit_fx_rates
            AFTER INSERT OR UPDATE OR DELETE ON fx_rates
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_budget_lines ON budget_lines;
        CREATE TRIGGER trg_audit_budget_lines
            AFTER INSERT OR UPDATE OR DELETE ON budget_lines
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_shareholders_equity ON shareholders_equity;
        CREATE TRIGGER trg_audit_shareholders_equity
            AFTER INSERT OR UPDATE OR DELETE ON shareholders_equity
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_custodian_clearing ON custodian_clearing_entries;
        CREATE TRIGGER trg_audit_custodian_clearing
            AFTER INSERT OR UPDATE OR DELETE ON custodian_clearing_entries
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_custodian_clearing ON custodian_clearing_entries;
        DROP TRIGGER IF EXISTS trg_audit_shareholders_equity ON shareholders_equity;
        DROP TRIGGER IF EXISTS trg_audit_budget_lines ON budget_lines;
        DROP TRIGGER IF EXISTS trg_audit_fx_rates ON fx_rates;

        DROP INDEX IF EXISTS uq_sections_program_section_code;
        ALTER TABLE sections
            DROP CONSTRAINT IF EXISTS chk_sections_gender_scope,
            DROP COLUMN IF EXISTS gender_scope,
            DROP COLUMN IF EXISTS section_code;

        DROP INDEX IF EXISTS idx_programs_stage_sequence;
        ALTER TABLE programs_or_grades
            DROP CONSTRAINT IF EXISTS chk_programs_stage_code,
            DROP COLUMN IF EXISTS stage_name_ar,
            DROP COLUMN IF EXISTS stage_name_en;

        ALTER TABLE journal_lines
            DROP CONSTRAINT IF EXISTS chk_journal_lines_fx_positive,
            DROP COLUMN IF EXISTS base_currency_amount,
            DROP COLUMN IF EXISTS fx_rate_used,
            DROP COLUMN IF EXISTS currency_code;

        ALTER TABLE payment_receipts
            DROP CONSTRAINT IF EXISTS chk_payment_receipts_fx_positive,
            DROP COLUMN IF EXISTS base_currency_amount,
            DROP COLUMN IF EXISTS fx_rate_used,
            DROP COLUMN IF EXISTS currency_code;

        ALTER TABLE student_invoices
            DROP CONSTRAINT IF EXISTS chk_student_invoices_fx_positive,
            DROP COLUMN IF EXISTS base_currency_amount,
            DROP COLUMN IF EXISTS fx_rate_used,
            DROP COLUMN IF EXISTS currency_code;

        DROP TABLE IF EXISTS custodian_clearing_entries CASCADE;
        DROP TABLE IF EXISTS shareholders_equity CASCADE;
        DROP TABLE IF EXISTS budget_lines CASCADE;
        DROP TABLE IF EXISTS fx_rates CASCADE;
        """
    )
