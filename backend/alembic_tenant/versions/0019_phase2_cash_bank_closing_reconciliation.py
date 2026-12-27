"""Phase 2 Accounting: Cash & Bank Management (ACC-C07), Per-Campus Fiscal Closing,
Retained Earnings (3200), and GL Integration Columns for Canteen, Library & Equity.

Revision ID: 0019_phase2_cash_bank_closing_reconciliation
Revises: 0018_phase1_tuition_installments_ifrs15
Create Date: 2026-12-27
"""
from __future__ import annotations

from alembic import op

revision = "0019_phase2_cash_bank_closing_reconciliation"
down_revision = "0018_phase1_tuition_installments_ifrs15"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Seed canonical Phase 2 GL accounts (Petty Cash, PDCs, Retained Earnings 3200)
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        DECLARE
            v_assets UUID;
            v_liab UUID;
            v_eq UUID;
            v_rev UUID;
        BEGIN
            SELECT id INTO v_assets FROM gl_accounts WHERE code = '1000' LIMIT 1;
            SELECT id INTO v_liab   FROM gl_accounts WHERE code = '2000' LIMIT 1;
            SELECT id INTO v_eq     FROM gl_accounts WHERE code = '3000' LIMIT 1;
            SELECT id INTO v_rev    FROM gl_accounts WHERE code = '4000' LIMIT 1;

            INSERT INTO gl_accounts (code, name_en, name_ar, account_type, parent_id, allow_posting, is_control_account)
            VALUES
                ('1104', 'Petty Cash Imprest Funds', 'الصندوق النثري والعُهد النثرية', 'ASSET', v_assets, TRUE, FALSE),
                ('1105', 'Cheques Under Collection (PDC Receivable)', 'شيكات تحت التحصيل', 'ASSET', v_assets, TRUE, FALSE),
                ('2020', 'Post-Dated Cheques Payable', 'شيكات مؤجلة الدفع', 'LIABILITY', v_liab, TRUE, FALSE),
                ('2310', 'Student Wallet Deposits', 'ودائع محافظ الطلاب', 'LIABILITY', v_liab, TRUE, FALSE),
                ('3200', 'Retained Earnings', 'الأرباح المحتجزة', 'EQUITY', v_eq, TRUE, FALSE),
                ('4150', 'Library Fines Revenue', 'إيرادات غرامات المكتبة', 'REVENUE', v_rev, TRUE, FALSE),
                ('4160', 'Canteen Sales Revenue', 'إيرادات مبيعات المقصف', 'REVENUE', v_rev, TRUE, FALSE)
            ON CONFLICT (code) DO NOTHING;
        END $$;
        """
    )

    # ------------------------------------------------------------------
    # 2. Expand journal_entries reference_type CHECK + per-campus fiscal_periods
    #    + GL linkage columns on canteen_pos_transactions, library_fines, shareholders_equity
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        DECLARE
            c_name TEXT;
        BEGIN
            FOR c_name IN
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'journal_entries'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%reference_type%'
            LOOP
                EXECUTE format('ALTER TABLE journal_entries DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE journal_entries
            ADD CONSTRAINT chk_journal_entries_reference_type CHECK (
                reference_type IN (
                    'INVOICE', 'PAYMENT', 'REFUND', 'PAYROLL', 'INVENTORY',
                    'GRANT', 'MANUAL', 'EQUITY', 'CUSTODIAN', 'AP_BILL',
                    'AP_PAYMENT', 'FIXED_ASSET', 'DEPRECIATION', 'CLOSING',
                    'REVERSAL', 'FX_REVAL',
                    'CREDIT_NOTE', 'REVENUE_RECOGNITION', 'LATE_FEE', 'ADVANCE',
                    'BANK_TRANSFER', 'CHEQUE', 'PETTY_CASH', 'CANTEEN', 'LIBRARY_FINE', 'OPENING'
                )
            );

        ALTER TABLE fiscal_periods
            ALTER COLUMN period_code TYPE VARCHAR(64),
            ADD COLUMN IF NOT EXISTS campus_id UUID REFERENCES campuses(id) ON DELETE CASCADE;

        ALTER TABLE fiscal_periods
            DROP CONSTRAINT IF EXISTS excl_fiscal_periods_no_overlap;

        CREATE OR REPLACE FUNCTION fn_fiscal_periods_no_overlap()
        RETURNS TRIGGER AS $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM fiscal_periods fp
                WHERE fp.id <> NEW.id
                  AND fp.period_code <> NEW.period_code
                  AND fp.campus_id IS NOT DISTINCT FROM NEW.campus_id
                  AND daterange(fp.start_date, fp.end_date, '[]') && daterange(NEW.start_date, NEW.end_date, '[]')
            ) THEN
                RAISE EXCEPTION 'Overlapping fiscal period for the same campus scope (% to %)', NEW.start_date, NEW.end_date
                    USING ERRCODE = '23P01';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_fiscal_periods_no_overlap ON fiscal_periods;
        CREATE TRIGGER trg_fiscal_periods_no_overlap
            BEFORE INSERT OR UPDATE OF campus_id, start_date, end_date ON fiscal_periods
            FOR EACH ROW EXECUTE FUNCTION fn_fiscal_periods_no_overlap();

        CREATE INDEX IF NOT EXISTS idx_fiscal_periods_campus_dates
            ON fiscal_periods (campus_id, start_date, end_date, status);

        ALTER TABLE canteen_pos_transactions
            ADD COLUMN IF NOT EXISTS journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE SET NULL;

        UPDATE student_wallets
        SET liability_gl_code = '2310'
        WHERE liability_gl_code = '2150' OR liability_gl_code IS NULL;

        ALTER TABLE student_wallets
            ALTER COLUMN liability_gl_code SET DEFAULT '2310';

        ALTER TABLE library_fines
            ADD COLUMN IF NOT EXISTS journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS collected_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS collection_journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE SET NULL;

        ALTER TABLE shareholders_equity
            ADD COLUMN IF NOT EXISTS journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE SET NULL;
        """
    )

    # ------------------------------------------------------------------
    # 3. Cash & Bank Accounts Master (1-to-1 with dedicated GL ASSET sub-account)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS bank_accounts (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id           UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            account_code        VARCHAR(40) UNIQUE NOT NULL,
            name_en             VARCHAR(160) NOT NULL,
            name_ar             VARCHAR(160) NOT NULL,
            account_kind        VARCHAR(20) NOT NULL
                                CHECK (account_kind IN ('BANK', 'CASH', 'PETTY_CASH', 'MOBILE_WALLET')),
            gl_account_id       UUID UNIQUE NOT NULL REFERENCES gl_accounts(id) ON DELETE RESTRICT,
            currency_code       VARCHAR(3) NOT NULL DEFAULT 'USD',
            bank_name           VARCHAR(160),
            iban_or_account_no  VARCHAR(80),
            opening_balance     NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            is_active           BOOLEAN NOT NULL DEFAULT TRUE,
            created_by          UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_bank_accounts_campus ON bank_accounts (campus_id, is_active);
        """
    )

    # ------------------------------------------------------------------
    # 4. Inter-Account Bank & Cash Transfers
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS bank_transfers (
            id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            transfer_no          VARCHAR(50) UNIQUE NOT NULL,
            campus_id            UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            from_bank_account_id UUID NOT NULL REFERENCES bank_accounts(id) ON DELETE RESTRICT,
            to_bank_account_id   UUID NOT NULL REFERENCES bank_accounts(id) ON DELETE RESTRICT,
            transfer_date        DATE NOT NULL,
            amount               NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            currency_code        VARCHAR(3) NOT NULL DEFAULT 'USD',
            fx_rate_used         NUMERIC(14,6) NOT NULL DEFAULT 1.000000 CHECK (fx_rate_used > 0),
            target_amount        NUMERIC(14,2) NOT NULL CHECK (target_amount > 0),
            target_currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',
            reference_no         VARCHAR(120),
            notes                TEXT,
            status               VARCHAR(20) NOT NULL DEFAULT 'POSTED'
                                 CHECK (status IN ('POSTED', 'REVERSED')),
            journal_entry_id     UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            idempotency_key      VARCHAR(120) UNIQUE,
            created_by           UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (from_bank_account_id <> to_bank_account_id)
        );
        CREATE INDEX IF NOT EXISTS idx_bank_transfers_campus_date ON bank_transfers (campus_id, transfer_date DESC);
        """
    )

    # ------------------------------------------------------------------
    # 5. Cheques & Post-Dated Cheques (PDCs)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS cheques (
            id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            cheque_no                VARCHAR(60) NOT NULL,
            direction                VARCHAR(20) NOT NULL CHECK (direction IN ('RECEIVED', 'ISSUED')),
            campus_id                UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            bank_account_id          UUID NOT NULL REFERENCES bank_accounts(id) ON DELETE RESTRICT,
            counterparty_name        VARCHAR(200) NOT NULL,
            student_id               UUID REFERENCES students(id) ON DELETE SET NULL,
            vendor_id                UUID REFERENCES vendors(id) ON DELETE SET NULL,
            issue_date               DATE NOT NULL,
            maturity_date            DATE NOT NULL,
            amount                   NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            currency_code            VARCHAR(3) NOT NULL DEFAULT 'USD',
            fx_rate_used             NUMERIC(14,6) NOT NULL DEFAULT 1.000000 CHECK (fx_rate_used > 0),
            status                   VARCHAR(20) NOT NULL
                                     CHECK (status IN ('RECEIVED', 'ISSUED', 'DEPOSITED', 'CLEARED', 'BOUNCED', 'CANCELLED')),
            deposit_journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            clear_journal_entry_id   UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            bounce_journal_entry_id  UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            notes                    TEXT,
            created_by               UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (campus_id, direction, cheque_no)
        );
        CREATE INDEX IF NOT EXISTS idx_cheques_campus_status ON cheques (campus_id, status, maturity_date);
        """
    )

    # ------------------------------------------------------------------
    # 6. Petty Cash Funds & Imprest Vouchers
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS petty_cash_funds (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id         UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            code              VARCHAR(40) UNIQUE NOT NULL,
            name_en           VARCHAR(160) NOT NULL,
            name_ar           VARCHAR(160) NOT NULL,
            custodian_name    VARCHAR(160) NOT NULL,
            custodian_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            gl_account_id     UUID NOT NULL REFERENCES gl_accounts(id) ON DELETE RESTRICT,
            imprest_limit     NUMERIC(14,2) NOT NULL CHECK (imprest_limit > 0),
            current_balance   NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (current_balance >= 0),
            currency_code     VARCHAR(3) NOT NULL DEFAULT 'USD',
            is_active         BOOLEAN NOT NULL DEFAULT TRUE,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_petty_cash_funds_campus ON petty_cash_funds (campus_id, is_active);

        CREATE TABLE IF NOT EXISTS petty_cash_vouchers (
            id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            voucher_no             VARCHAR(50) UNIQUE NOT NULL,
            fund_id                UUID NOT NULL REFERENCES petty_cash_funds(id) ON DELETE RESTRICT,
            campus_id              UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            voucher_type           VARCHAR(20) NOT NULL CHECK (voucher_type IN ('EXPENSE', 'REPLENISHMENT')),
            voucher_date           DATE NOT NULL,
            amount                 NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            expense_gl_code        VARCHAR(30),
            source_bank_account_id UUID REFERENCES bank_accounts(id) ON DELETE RESTRICT,
            description            TEXT NOT NULL,
            receipt_ref            VARCHAR(120),
            status                 VARCHAR(20) NOT NULL DEFAULT 'POSTED'
                                   CHECK (status IN ('POSTED', 'REVERSED')),
            journal_entry_id       UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            idempotency_key        VARCHAR(120) UNIQUE,
            created_by             UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_petty_cash_vouchers_fund ON petty_cash_vouchers (fund_id, voucher_date DESC);
        """
    )

    # ------------------------------------------------------------------
    # 7. Bank Statements, Statement Lines & Bank Reconciliations
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS bank_statements (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            bank_account_id UUID NOT NULL REFERENCES bank_accounts(id) ON DELETE RESTRICT,
            campus_id       UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            statement_ref   VARCHAR(80) NOT NULL,
            period_start    DATE NOT NULL,
            period_end      DATE NOT NULL,
            opening_balance NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            closing_balance NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            currency_code   VARCHAR(3) NOT NULL DEFAULT 'USD',
            imported_by     UUID REFERENCES users(id) ON DELETE SET NULL,
            imported_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (period_end >= period_start)
        );
        CREATE INDEX IF NOT EXISTS idx_bank_statements_acct ON bank_statements (bank_account_id, period_end DESC);

        CREATE TABLE IF NOT EXISTS bank_statement_lines (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            statement_id            UUID NOT NULL REFERENCES bank_statements(id) ON DELETE CASCADE,
            tx_date                 DATE NOT NULL,
            description             TEXT NOT NULL,
            reference_no            VARCHAR(120),
            debit_amount            NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (debit_amount >= 0),
            credit_amount           NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (credit_amount >= 0),
            running_balance         NUMERIC(14,2),
            match_status            VARCHAR(20) NOT NULL DEFAULT 'UNMATCHED'
                                    CHECK (match_status IN ('UNMATCHED', 'AUTO_MATCHED', 'MANUAL_MATCHED')),
            matched_journal_line_id UUID REFERENCES journal_lines(id) ON DELETE SET NULL,
            matched_at              TIMESTAMPTZ
        );
        CREATE INDEX IF NOT EXISTS idx_bank_statement_lines_stmt ON bank_statement_lines (statement_id, match_status);

        CREATE TABLE IF NOT EXISTS bank_reconciliations (
            id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            bank_account_id       UUID NOT NULL REFERENCES bank_accounts(id) ON DELETE RESTRICT,
            statement_id          UUID NOT NULL REFERENCES bank_statements(id) ON DELETE RESTRICT,
            campus_id             UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            as_of_date            DATE NOT NULL,
            book_balance          NUMERIC(14,2) NOT NULL,
            statement_balance     NUMERIC(14,2) NOT NULL,
            outstanding_deposits  NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            outstanding_cheques   NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            adjusted_bank_balance NUMERIC(14,2) NOT NULL,
            difference            NUMERIC(14,2) NOT NULL,
            status                VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
                                  CHECK (status IN ('DRAFT', 'RECONCILED')),
            signed_off_by         UUID REFERENCES users(id) ON DELETE SET NULL,
            signed_off_at         TIMESTAMPTZ,
            notes                 TEXT,
            created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_bank_reconciliations_acct ON bank_reconciliations (bank_account_id, as_of_date DESC);
        """
    )

    # ------------------------------------------------------------------
    # 8. Attach Immutable Row-Audit Triggers to all 8 new Cash & Bank tables
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        DECLARE
            tbl TEXT;
            trig_name TEXT;
        BEGIN
            FOREACH tbl IN ARRAY ARRAY[
                'bank_accounts',
                'bank_transfers',
                'cheques',
                'petty_cash_funds',
                'petty_cash_vouchers',
                'bank_statements',
                'bank_statement_lines',
                'bank_reconciliations'
            ]
            LOOP
                trig_name := 'trg_audit_' || tbl;
                EXECUTE format('DROP TRIGGER IF EXISTS %I ON %I', trig_name, tbl);
                EXECUTE format(
                    'CREATE TRIGGER %I AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION record_row_audit_event()',
                    trig_name,
                    tbl
                );
            END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS bank_reconciliations CASCADE;
        DROP TABLE IF EXISTS bank_statement_lines CASCADE;
        DROP TABLE IF EXISTS bank_statements CASCADE;
        DROP TABLE IF EXISTS petty_cash_vouchers CASCADE;
        DROP TABLE IF EXISTS petty_cash_funds CASCADE;
        DROP TABLE IF EXISTS cheques CASCADE;
        DROP TABLE IF EXISTS bank_transfers CASCADE;
        DROP TABLE IF EXISTS bank_accounts CASCADE;

        ALTER TABLE shareholders_equity DROP COLUMN IF EXISTS journal_entry_id;
        ALTER TABLE library_fines
            DROP COLUMN IF EXISTS collection_journal_entry_id,
            DROP COLUMN IF EXISTS collected_at,
            DROP COLUMN IF EXISTS journal_entry_id;
        ALTER TABLE canteen_pos_transactions DROP COLUMN IF EXISTS journal_entry_id;
        ALTER TABLE fiscal_periods DROP COLUMN IF EXISTS campus_id;
        """
    )
