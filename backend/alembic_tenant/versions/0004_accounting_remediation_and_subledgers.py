"""Accounting remediation: GL triggers, immutability, CoA separation, AP 3-way match, Fixed Assets, and Fiscal Period controls.

Revision ID: 0004_accounting_remediation
Revises: 0003_equity_budget_fx_and_stages
Create Date: 2026-08-01 00:00:00
"""
from __future__ import annotations

from alembic import op

revision: str = "0004_accounting_remediation"
down_revision: str | None = "0003_equity_budget_fx_and_stages"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Chart of Accounts Remediation (GL 2150 vs 2200, Header Control, Subledger Accounts)
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE gl_accounts
            ADD COLUMN IF NOT EXISTS allow_posting BOOLEAN NOT NULL DEFAULT TRUE;

        UPDATE gl_accounts
        SET allow_posting = FALSE
        WHERE code IN ('1000', '2000', '3000', '4000', '5000');

        UPDATE gl_accounts
        SET name_en = 'Unearned Tuition Revenue',
            name_ar = 'إيرادات رسوم دراسية مقدمة'
        WHERE code = '2100';

        INSERT INTO gl_accounts (code, name_en, name_ar, account_type, parent_id, allow_posting)
        VALUES
            ('1590', 'Accumulated Depreciation - Fixed Assets', 'مجمع إهلاك الأصول الثابتة', 'ASSET',
                (SELECT id FROM gl_accounts WHERE code = '1000' LIMIT 1), TRUE),
            ('2010', 'Accounts Payable - Vendors', 'الذمم الدائنة للموردين', 'LIABILITY',
                (SELECT id FROM gl_accounts WHERE code = '2000' LIMIT 1), TRUE),
            ('2150', 'Salaries & Wages Payable', 'الرواتب والأجور المستحقة', 'LIABILITY',
                (SELECT id FROM gl_accounts WHERE code = '2000' LIMIT 1), TRUE),
            ('4190', 'Scholarships & Discounts Contra-Revenue', 'خصومات ومنح دراسية (حساب مقابل للإيراد)', 'REVENUE',
                (SELECT id FROM gl_accounts WHERE code = '4000' LIMIT 1), TRUE),
            ('4410', 'Foreign Exchange Gain', 'أرباح فروق العملة', 'REVENUE',
                (SELECT id FROM gl_accounts WHERE code = '4000' LIMIT 1), TRUE),
            ('5050', 'Cost of Goods Sold (Books & Uniforms)', 'تكلفة البضاعة المباعة (الكتب والزي)', 'EXPENSE',
                (SELECT id FROM gl_accounts WHERE code = '5000' LIMIT 1), TRUE),
            ('5450', 'Foreign Exchange Loss', 'خسائر فروق العملة', 'EXPENSE',
                (SELECT id FROM gl_accounts WHERE code = '5000' LIMIT 1), TRUE),
            ('5500', 'Depreciation Expense', 'مصروف إهلاك الأصول الثابتة', 'EXPENSE',
                (SELECT id FROM gl_accounts WHERE code = '5000' LIMIT 1), TRUE)
        ON CONFLICT (code) DO UPDATE
        SET name_en = EXCLUDED.name_en,
            name_ar = EXCLUDED.name_ar,
            allow_posting = EXCLUDED.allow_posting;
        """
    )

    # ------------------------------------------------------------------
    # 2. Journal Entries & Lines: Expanded Reference Types, Reversals, Cost Center, ON DELETE RESTRICT
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE journal_entries
            ADD COLUMN IF NOT EXISTS reversed_entry_id UUID REFERENCES journal_entries(id) ON DELETE RESTRICT;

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
                    'REVERSAL', 'FX_REVAL'
                )
            );

        ALTER TABLE journal_lines
            ADD COLUMN IF NOT EXISTS program_grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL;

        DO $$
        DECLARE
            fk_name TEXT;
        BEGIN
            FOR fk_name IN
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'journal_lines'::regclass
                  AND contype = 'f'
                  AND confrelid = 'journal_entries'::regclass
            LOOP
                EXECUTE format('ALTER TABLE journal_lines DROP CONSTRAINT IF EXISTS %I', fk_name);
            END LOOP;
        END $$;

        ALTER TABLE journal_lines
            ADD CONSTRAINT fk_journal_lines_entry_restrict
            FOREIGN KEY (journal_entry_id) REFERENCES journal_entries(id) ON DELETE RESTRICT;
        """
    )

    # ------------------------------------------------------------------
    # 3. PostgreSQL Database-Enforced GL Double-Entry & Immutability Triggers
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_journal_entry_balanced()
        RETURNS TRIGGER AS $$
        DECLARE
            v_entry_id UUID;
            v_status VARCHAR(20);
            v_line_count INTEGER;
            v_debit NUMERIC(14,2);
            v_credit NUMERIC(14,2);
            v_base_debit NUMERIC(14,2);
            v_base_credit NUMERIC(14,2);
            v_disallowed_count INTEGER;
        BEGIN
            v_entry_id := COALESCE(NEW.journal_entry_id, OLD.journal_entry_id);
            IF v_entry_id IS NULL THEN
                RETURN NULL;
            END IF;

            SELECT status INTO v_status FROM journal_entries WHERE id = v_entry_id;
            IF v_status IS NULL OR v_status = 'DRAFT' THEN
                RETURN NULL;
            END IF;

            SELECT
                COUNT(*),
                COALESCE(SUM(jl.debit), 0),
                COALESCE(SUM(jl.credit), 0),
                COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN ga.allow_posting = FALSE THEN 1 ELSE 0 END), 0)
            INTO
                v_line_count, v_debit, v_credit, v_base_debit, v_base_credit, v_disallowed_count
            FROM journal_lines jl
            JOIN gl_accounts ga ON ga.id = jl.account_id
            WHERE jl.journal_entry_id = v_entry_id;

            IF v_line_count < 2 THEN
                RAISE EXCEPTION 'GL integrity violation: posted journal entry % must have at least 2 lines.', v_entry_id;
            END IF;

            IF v_disallowed_count > 0 THEN
                RAISE EXCEPTION 'GL integrity violation: journal entry % posts directly to a non-posting header account.', v_entry_id;
            END IF;

            IF v_debit <> v_credit THEN
                RAISE EXCEPTION 'GL double-entry imbalance on %: debit (%) <> credit (%)', v_entry_id, v_debit, v_credit;
            END IF;

            IF v_base_debit <> v_base_credit THEN
                RAISE EXCEPTION 'GL base-currency imbalance on %: base_debit (%) <> base_credit (%)', v_entry_id, v_base_debit, v_base_credit;
            END IF;

            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_gl_entry_balanced ON journal_lines;
        CREATE CONSTRAINT TRIGGER trg_gl_entry_balanced
            AFTER INSERT OR UPDATE OR DELETE ON journal_lines
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION enforce_journal_entry_balanced();

        CREATE OR REPLACE FUNCTION prevent_posted_journal_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status IN ('POSTED', 'REVERSED') THEN
                    RAISE EXCEPTION 'GL immutability violation: cannot DELETE posted/reversed journal entry %.', OLD.id;
                END IF;
                RETURN OLD;
            END IF;

            IF TG_OP = 'UPDATE' AND OLD.status IN ('POSTED', 'REVERSED') THEN
                -- Only allow controlled reversal flag transition POSTED -> REVERSED with immutable monetary metadata.
                IF OLD.status = 'POSTED'
                   AND NEW.status = 'REVERSED'
                   AND NEW.entry_no = OLD.entry_no
                   AND NEW.entry_date = OLD.entry_date
                   AND NEW.reference_type = OLD.reference_type
                   AND NEW.reference_id IS NOT DISTINCT FROM OLD.reference_id
                   AND NEW.campus_id IS NOT DISTINCT FROM OLD.campus_id
                THEN
                    RETURN NEW;
                END IF;
                RAISE EXCEPTION 'GL immutability violation: cannot mutate posted/reversed journal entry %. Create a REVERSAL entry instead.', OLD.id;
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_prevent_posted_je_mutation ON journal_entries;
        CREATE TRIGGER trg_prevent_posted_je_mutation
            BEFORE UPDATE OR DELETE ON journal_entries
            FOR EACH ROW EXECUTE FUNCTION prevent_posted_journal_mutation();

        CREATE OR REPLACE FUNCTION prevent_posted_journal_line_mutation()
        RETURNS TRIGGER AS $$
        DECLARE
            v_status VARCHAR(20);
        BEGIN
            SELECT status INTO v_status
            FROM journal_entries
            WHERE id = OLD.journal_entry_id;

            IF v_status IN ('POSTED', 'REVERSED') THEN
                RAISE EXCEPTION 'GL immutability violation: cannot % line on posted/reversed journal entry %.', TG_OP, OLD.journal_entry_id;
            END IF;

            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_prevent_posted_jl_mutation ON journal_lines;
        CREATE TRIGGER trg_prevent_posted_jl_mutation
            BEFORE UPDATE OR DELETE ON journal_lines
            FOR EACH ROW EXECUTE FUNCTION prevent_posted_journal_line_mutation();
        """
    )

    # ------------------------------------------------------------------
    # 4. Integrity Constraints: Budget Class, SoD, AR Overpayment, Equity/Custodian GL Links, Inventory Cost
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
                WHERE conrelid = 'budget_lines'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%cost_class%'
            LOOP
                EXECUTE format('ALTER TABLE budget_lines DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE budget_lines
            ADD CONSTRAINT chk_budget_lines_cost_class
            CHECK (cost_class IN ('REVENUE', 'OPEX', 'CAPEX'));

        ALTER TABLE approval_requests
            DROP CONSTRAINT IF EXISTS chk_approval_maker_checker,
            ADD CONSTRAINT chk_approval_maker_checker
            CHECK (reviewed_by IS NULL OR requested_by <> reviewed_by);

        ALTER TABLE student_invoices
            DROP CONSTRAINT IF EXISTS chk_student_invoices_paid_bounds,
            ADD CONSTRAINT chk_student_invoices_paid_bounds
            CHECK (paid_amount >= 0 AND paid_amount <= net_amount);

        ALTER TABLE shareholders_equity
            ADD COLUMN IF NOT EXISTS journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE RESTRICT;

        ALTER TABLE custodian_clearing_entries
            ADD COLUMN IF NOT EXISTS journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE RESTRICT;

        ALTER TABLE custodian_clearing_entries
            DROP CONSTRAINT IF EXISTS chk_custodian_settled_bounds,
            ADD CONSTRAINT chk_custodian_settled_bounds
            CHECK (settled_amount >= 0 AND settled_amount <= capital_amount);

        ALTER TABLE inventory_items
            ADD COLUMN IF NOT EXISTS unit_cost NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (unit_cost >= 0);
        """
    )

    # ------------------------------------------------------------------
    # 5. Fiscal Periods & Closing Controls
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS fiscal_periods (
            id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            academic_year_id         UUID REFERENCES academic_years(id) ON DELETE RESTRICT,
            period_code              VARCHAR(30) UNIQUE NOT NULL,
            name_en                  VARCHAR(120) NOT NULL,
            name_ar                  VARCHAR(120) NOT NULL,
            start_date               DATE NOT NULL,
            end_date                 DATE NOT NULL,
            status                   VARCHAR(20) NOT NULL DEFAULT 'OPEN'
                                     CHECK (status IN ('OPEN', 'SOFT_CLOSED', 'LOCKED')),
            closed_by                UUID REFERENCES users(id) ON DELETE SET NULL,
            closed_at                TIMESTAMPTZ,
            closing_journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            notes                    TEXT,
            created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (end_date >= start_date)
        );
        CREATE INDEX IF NOT EXISTS idx_fiscal_periods_dates
            ON fiscal_periods (start_date, end_date, status);
        """
    )

    # ------------------------------------------------------------------
    # 6. Accounts Payable & 3-Way Match Subledger
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vendors (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            vendor_code     VARCHAR(40) UNIQUE NOT NULL,
            name_en         VARCHAR(180) NOT NULL,
            name_ar         VARCHAR(180) NOT NULL,
            tax_id          VARCHAR(60),
            phone           VARCHAR(40),
            email           VARCHAR(160),
            currency_code   VARCHAR(3) NOT NULL DEFAULT 'YER',
            payment_terms_days SMALLINT NOT NULL DEFAULT 30 CHECK (payment_terms_days >= 0),
            is_active       BOOLEAN NOT NULL DEFAULT TRUE,
            created_by      UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS purchase_orders (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            po_no           VARCHAR(60) UNIQUE NOT NULL,
            vendor_id       UUID NOT NULL REFERENCES vendors(id) ON DELETE RESTRICT,
            campus_id       UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            order_date      DATE NOT NULL DEFAULT CURRENT_DATE,
            expected_date   DATE,
            currency_code   VARCHAR(3) NOT NULL DEFAULT 'YER',
            fx_rate_used    NUMERIC(14,6) NOT NULL DEFAULT 1.000000 CHECK (fx_rate_used > 0),
            total_amount    NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (total_amount >= 0),
            status          VARCHAR(25) NOT NULL DEFAULT 'ISSUED'
                            CHECK (status IN ('DRAFT', 'ISSUED', 'PARTIALLY_RECEIVED', 'RECEIVED', 'CANCELLED')),
            notes           TEXT,
            created_by      UUID REFERENCES users(id) ON DELETE SET NULL,
            approved_by     UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (approved_by IS NULL OR created_by IS NULL OR approved_by <> created_by)
        );

        CREATE TABLE IF NOT EXISTS po_lines (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            po_id           UUID NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
            line_no         SMALLINT NOT NULL CHECK (line_no >= 1),
            description     VARCHAR(255) NOT NULL,
            expense_gl_code VARCHAR(30) NOT NULL,
            inventory_item_id UUID REFERENCES inventory_items(id) ON DELETE SET NULL,
            quantity_ordered NUMERIC(12,2) NOT NULL CHECK (quantity_ordered > 0),
            unit_price      NUMERIC(14,2) NOT NULL CHECK (unit_price >= 0),
            line_total      NUMERIC(14,2) NOT NULL CHECK (line_total >= 0),
            UNIQUE (po_id, line_no)
        );

        CREATE TABLE IF NOT EXISTS goods_received_notes (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            grn_no          VARCHAR(60) UNIQUE NOT NULL,
            po_id           UUID NOT NULL REFERENCES purchase_orders(id) ON DELETE RESTRICT,
            campus_id       UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            received_date   DATE NOT NULL DEFAULT CURRENT_DATE,
            received_by     UUID REFERENCES users(id) ON DELETE SET NULL,
            notes           TEXT,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS grn_lines (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            grn_id            UUID NOT NULL REFERENCES goods_received_notes(id) ON DELETE CASCADE,
            po_line_id        UUID NOT NULL REFERENCES po_lines(id) ON DELETE RESTRICT,
            quantity_received NUMERIC(12,2) NOT NULL CHECK (quantity_received > 0)
        );

        CREATE TABLE IF NOT EXISTS ap_invoices (
            id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            bill_no               VARCHAR(60) UNIQUE NOT NULL,
            vendor_id             UUID NOT NULL REFERENCES vendors(id) ON DELETE RESTRICT,
            campus_id             UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            po_id                 UUID REFERENCES purchase_orders(id) ON DELETE RESTRICT,
            grn_id                UUID REFERENCES goods_received_notes(id) ON DELETE RESTRICT,
            vendor_invoice_ref    VARCHAR(100) NOT NULL,
            bill_date             DATE NOT NULL DEFAULT CURRENT_DATE,
            due_date              DATE NOT NULL,
            expense_gl_code       VARCHAR(30) NOT NULL,
            currency_code         VARCHAR(3) NOT NULL DEFAULT 'YER',
            fx_rate_used          NUMERIC(14,6) NOT NULL DEFAULT 1.000000 CHECK (fx_rate_used > 0),
            subtotal_amount       NUMERIC(14,2) NOT NULL CHECK (subtotal_amount > 0),
            tax_amount            NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (tax_amount >= 0),
            total_amount          NUMERIC(14,2) NOT NULL CHECK (total_amount > 0),
            base_currency_amount  NUMERIC(14,2) NOT NULL CHECK (base_currency_amount > 0),
            paid_amount           NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            match_status          VARCHAR(25) NOT NULL DEFAULT 'MATCHED'
                                  CHECK (match_status IN ('MATCHED', 'DIRECT_EXPENSE', 'VARIANCE_HOLD')),
            status                VARCHAR(20) NOT NULL DEFAULT 'POSTED'
                                  CHECK (status IN ('DRAFT', 'POSTED', 'PARTIAL', 'PAID', 'VOID')),
            journal_entry_id      UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            created_by            UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (paid_amount >= 0 AND paid_amount <= total_amount)
        );
        CREATE INDEX IF NOT EXISTS idx_ap_invoices_vendor_status
            ON ap_invoices (vendor_id, campus_id, status, due_date);

        CREATE TABLE IF NOT EXISTS ap_payments (
            id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            payment_no            VARCHAR(60) UNIQUE NOT NULL,
            ap_invoice_id         UUID NOT NULL REFERENCES ap_invoices(id) ON DELETE RESTRICT,
            campus_id             UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            payment_date          DATE NOT NULL DEFAULT CURRENT_DATE,
            payment_method        VARCHAR(25) NOT NULL
                                  CHECK (payment_method IN ('BANK_TRANSFER', 'CASH', 'CHEQUE')),
            external_reference    VARCHAR(120),
            currency_code         VARCHAR(3) NOT NULL DEFAULT 'YER',
            fx_rate_used          NUMERIC(14,6) NOT NULL DEFAULT 1.000000 CHECK (fx_rate_used > 0),
            amount                NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            base_currency_amount  NUMERIC(14,2) NOT NULL CHECK (base_currency_amount > 0),
            idempotency_key       UUID UNIQUE,
            journal_entry_id      UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            approved_by           UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    # ------------------------------------------------------------------
    # 7. Fixed Assets Register & IAS 16 Straight-Line Depreciation
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS fixed_assets (
            id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            asset_tag                VARCHAR(60) UNIQUE NOT NULL,
            campus_id                UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            name_en                  VARCHAR(180) NOT NULL,
            name_ar                  VARCHAR(180) NOT NULL,
            category                 VARCHAR(60) NOT NULL,
            acquisition_date         DATE NOT NULL,
            currency_code            VARCHAR(3) NOT NULL DEFAULT 'YER',
            fx_rate_used             NUMERIC(14,6) NOT NULL DEFAULT 1.000000 CHECK (fx_rate_used > 0),
            acquisition_cost         NUMERIC(14,2) NOT NULL CHECK (acquisition_cost > 0),
            base_acquisition_cost    NUMERIC(14,2) NOT NULL CHECK (base_acquisition_cost > 0),
            residual_value           NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (residual_value >= 0),
            useful_life_months       INTEGER NOT NULL CHECK (useful_life_months > 0),
            accumulated_depreciation NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (accumulated_depreciation >= 0),
            asset_gl_code            VARCHAR(30) NOT NULL DEFAULT '1500',
            accum_depr_gl_code       VARCHAR(30) NOT NULL DEFAULT '1590',
            depr_expense_gl_code     VARCHAR(30) NOT NULL DEFAULT '5500',
            status                   VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
                                     CHECK (status IN ('ACTIVE', 'FULLY_DEPRECIATED', 'DISPOSED')),
            acquisition_je_id        UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            disposal_date            DATE,
            disposal_proceeds        NUMERIC(14,2),
            disposal_je_id           UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            created_by               UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (residual_value <= acquisition_cost)
        );

        CREATE TABLE IF NOT EXISTS asset_depreciation_entries (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            asset_id            UUID NOT NULL REFERENCES fixed_assets(id) ON DELETE RESTRICT,
            period_month        VARCHAR(7) NOT NULL,
            depreciation_amount NUMERIC(14,2) NOT NULL CHECK (depreciation_amount > 0),
            base_currency_amount NUMERIC(14,2) NOT NULL CHECK (base_currency_amount > 0),
            journal_entry_id    UUID NOT NULL REFERENCES journal_entries(id) ON DELETE RESTRICT,
            created_by          UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (asset_id, period_month)
        );
        """
    )

    # ------------------------------------------------------------------
    # 8. Attach Immutable Audit Triggers Across All Financial & Subledger Tables
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        DECLARE
            tbl TEXT;
            trig_name TEXT;
        BEGIN
            FOREACH tbl IN ARRAY ARRAY[
                'journal_lines',
                'gl_accounts',
                'payroll_runs',
                'payroll_items',
                'staff_profiles',
                'fee_structures',
                'inventory_transactions',
                'fiscal_periods',
                'vendors',
                'purchase_orders',
                'ap_invoices',
                'ap_payments',
                'fixed_assets',
                'asset_depreciation_entries'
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
        DROP TRIGGER IF EXISTS trg_prevent_posted_jl_mutation ON journal_lines;
        DROP TRIGGER IF EXISTS trg_prevent_posted_je_mutation ON journal_entries;
        DROP TRIGGER IF EXISTS trg_gl_entry_balanced ON journal_lines;
        DROP FUNCTION IF EXISTS prevent_posted_journal_line_mutation();
        DROP FUNCTION IF EXISTS prevent_posted_journal_mutation();
        DROP FUNCTION IF EXISTS enforce_journal_entry_balanced();

        DROP TABLE IF EXISTS asset_depreciation_entries CASCADE;
        DROP TABLE IF EXISTS fixed_assets CASCADE;
        DROP TABLE IF EXISTS ap_payments CASCADE;
        DROP TABLE IF EXISTS ap_invoices CASCADE;
        DROP TABLE IF EXISTS grn_lines CASCADE;
        DROP TABLE IF EXISTS goods_received_notes CASCADE;
        DROP TABLE IF EXISTS po_lines CASCADE;
        DROP TABLE IF EXISTS purchase_orders CASCADE;
        DROP TABLE IF EXISTS vendors CASCADE;
        DROP TABLE IF EXISTS fiscal_periods CASCADE;

        ALTER TABLE inventory_items DROP COLUMN IF EXISTS unit_cost;
        ALTER TABLE custodian_clearing_entries
            DROP CONSTRAINT IF EXISTS chk_custodian_settled_bounds,
            DROP COLUMN IF EXISTS journal_entry_id;
        ALTER TABLE shareholders_equity DROP COLUMN IF EXISTS journal_entry_id;
        ALTER TABLE student_invoices DROP CONSTRAINT IF EXISTS chk_student_invoices_paid_bounds;
        ALTER TABLE approval_requests DROP CONSTRAINT IF EXISTS chk_approval_maker_checker;
        ALTER TABLE journal_lines DROP COLUMN IF EXISTS program_grade_id;
        ALTER TABLE journal_entries DROP COLUMN IF EXISTS reversed_entry_id;
        ALTER TABLE gl_accounts DROP COLUMN IF EXISTS allow_posting;
        """
    )
