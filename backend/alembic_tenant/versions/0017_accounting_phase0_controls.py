"""Accounting Phase 0 controls: ledger statuses, manual-journal approval, control accounts,
strict fiscal periods, unallocated receipts suspense, wallet liability and audit coverage.

Revision ID: 0017_accounting_phase0_controls
Revises: 0016_tenant_payment_gateways_and_payouts
Create Date: 2026-12-27 00:00:00

Remediates (docs/accounting-audit/05-Accounting-Defects-and-Risks.md):
  - ACC-C01  Journal statuses & balance trigger aware of POSTED + REVERSED ledger rows
  - ACC-C05  DRAFT / PENDING_APPROVAL / REJECTED manual journals, SoD CHECK, control accounts
  - ACC-C06  unallocated_receipts suspense (GL 2320) for webhook captures on void/draft invoices
  - ACC-H02  Student wallet liability GL 2310 (no longer 2150 Salaries Payable)
  - ACC-H03  Library fines revenue GL 4150 / canteen sales GL 4160
  - ACC-H06  Non-overlapping fiscal periods + monthly period generator
  - ACC-H07  Header accounts (1000..5000) are non-posting on every tenant
  - ACC-L09  Posted journal header without lines is rejected at commit
"""
from __future__ import annotations

from alembic import op

revision: str = "0017_accounting_phase0_controls"
down_revision: str | None = "0016_tenant_payment_gateways_and_payouts"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Chart of Accounts: headers, control accounts, new sub-ledger accounts, hierarchy
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE gl_accounts
            ADD COLUMN IF NOT EXISTS is_control_account BOOLEAN NOT NULL DEFAULT FALSE;

        INSERT INTO gl_accounts (code, name_en, name_ar, account_type, parent_id, allow_posting)
        VALUES
            ('2310', 'Student Wallet Deposits', 'ودائع محافظ الطلاب', 'LIABILITY',
                (SELECT id FROM gl_accounts WHERE code = '2000' LIMIT 1), TRUE),
            ('2320', 'Unallocated Customer Receipts (Suspense)', 'مقبوضات غير مخصصة (حساب معلق)', 'LIABILITY',
                (SELECT id FROM gl_accounts WHERE code = '2000' LIMIT 1), TRUE),
            ('4150', 'Library Fines Revenue', 'إيرادات غرامات المكتبة', 'REVENUE',
                (SELECT id FROM gl_accounts WHERE code = '4000' LIMIT 1), TRUE),
            ('4160', 'Canteen Sales Revenue', 'إيرادات مبيعات المقصف', 'REVENUE',
                (SELECT id FROM gl_accounts WHERE code = '4000' LIMIT 1), TRUE)
        ON CONFLICT (code) DO NOTHING;

        UPDATE gl_accounts
        SET allow_posting = FALSE
        WHERE code IN ('1000', '2000', '3000', '4000', '5000');

        UPDATE gl_accounts
        SET is_control_account = TRUE
        WHERE code IN ('1101', '1102', '1103', '1150', '1200', '1210', '2010', '2150', '2310', '2320');

        UPDATE gl_accounts child
        SET parent_id = hdr.id
        FROM gl_accounts hdr
        WHERE child.parent_id IS NULL
          AND child.code NOT IN ('1000', '2000', '3000', '4000', '5000')
          AND hdr.code = LEFT(child.code, 1) || '000';
        """
    )

    # ------------------------------------------------------------------
    # 2. Journal entries: approval lifecycle, idempotency, SoD, adjustment type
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
                  AND pg_get_constraintdef(oid) ILIKE '%status%'
            LOOP
                EXECUTE format('ALTER TABLE journal_entries DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE journal_entries
            ADD CONSTRAINT chk_journal_entries_status_v2
            CHECK (status IN ('DRAFT', 'PENDING_APPROVAL', 'POSTED', 'REVERSED', 'REJECTED'));

        ALTER TABLE journal_entries
            ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(160),
            ADD COLUMN IF NOT EXISTS adjustment_type VARCHAR(30) NOT NULL DEFAULT 'STANDARD',
            ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS approved_by UUID REFERENCES users(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS posted_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS rejected_by UUID REFERENCES users(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS rejected_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS rejection_reason TEXT;

        UPDATE journal_entries SET posted_at = created_at WHERE posted_at IS NULL AND status IN ('POSTED', 'REVERSED');

        CREATE UNIQUE INDEX IF NOT EXISTS uq_journal_entries_idempotency_key
            ON journal_entries (idempotency_key)
            WHERE idempotency_key IS NOT NULL;

        CREATE INDEX IF NOT EXISTS idx_journal_entries_status_date
            ON journal_entries (status, entry_date);

        CREATE INDEX IF NOT EXISTS idx_journal_entries_reference
            ON journal_entries (reference_type, reference_id);

        ALTER TABLE journal_entries
            DROP CONSTRAINT IF EXISTS chk_journal_entries_adjustment_type,
            ADD CONSTRAINT chk_journal_entries_adjustment_type
            CHECK (adjustment_type IN ('STANDARD', 'OPENING_BALANCE', 'SYSTEM_ADJUSTMENT'));

        ALTER TABLE journal_entries
            DROP CONSTRAINT IF EXISTS chk_journal_entries_sod,
            ADD CONSTRAINT chk_journal_entries_sod
            CHECK (approved_by IS NULL OR created_by IS NULL OR approved_by <> created_by);
        """
    )

    # ------------------------------------------------------------------
    # 3. Balance / immutability triggers (ledger statuses = POSTED + REVERSED)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION gl_assert_entry_balanced(p_entry_id UUID)
        RETURNS VOID AS $$
        DECLARE
            v_status VARCHAR(20);
            v_line_count INTEGER;
            v_currency_count INTEGER;
            v_debit NUMERIC(18,2);
            v_credit NUMERIC(18,2);
            v_base_debit NUMERIC(18,2);
            v_base_credit NUMERIC(18,2);
            v_disallowed_count INTEGER;
            v_null_base INTEGER;
        BEGIN
            SELECT status INTO v_status FROM journal_entries WHERE id = p_entry_id;
            IF v_status IS NULL OR v_status NOT IN ('POSTED', 'REVERSED') THEN
                RETURN;
            END IF;

            SELECT
                COUNT(*),
                COUNT(DISTINCT jl.currency_code),
                COALESCE(SUM(jl.debit), 0),
                COALESCE(SUM(jl.credit), 0),
                COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN ga.allow_posting = FALSE THEN 1 ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN jl.base_currency_amount IS NULL THEN 1 ELSE 0 END), 0)
            INTO
                v_line_count, v_currency_count, v_debit, v_credit,
                v_base_debit, v_base_credit, v_disallowed_count, v_null_base
            FROM journal_lines jl
            JOIN gl_accounts ga ON ga.id = jl.account_id
            WHERE jl.journal_entry_id = p_entry_id;

            IF v_line_count < 2 THEN
                RAISE EXCEPTION 'GL integrity violation: posted journal entry % must have at least 2 lines.', p_entry_id;
            END IF;
            IF v_disallowed_count > 0 THEN
                RAISE EXCEPTION 'GL integrity violation: journal entry % posts directly to a non-posting header account.', p_entry_id;
            END IF;
            IF v_null_base > 0 THEN
                RAISE EXCEPTION 'GL integrity violation: journal entry % has lines without base_currency_amount.', p_entry_id;
            END IF;
            IF v_currency_count = 1 AND v_debit <> v_credit THEN
                RAISE EXCEPTION 'GL double-entry imbalance on %: debit (%) <> credit (%)', p_entry_id, v_debit, v_credit;
            END IF;
            IF v_base_debit <> v_base_credit THEN
                RAISE EXCEPTION 'GL base-currency imbalance on %: base_debit (%) <> base_credit (%)', p_entry_id, v_base_debit, v_base_credit;
            END IF;
        END;
        $$ LANGUAGE plpgsql;

        CREATE OR REPLACE FUNCTION enforce_journal_entry_balanced()
        RETURNS TRIGGER AS $$
        DECLARE
            v_entry_id UUID;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                v_entry_id := OLD.journal_entry_id;
            ELSE
                v_entry_id := NEW.journal_entry_id;
            END IF;
            IF v_entry_id IS NOT NULL THEN
                PERFORM gl_assert_entry_balanced(v_entry_id);
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;

        CREATE OR REPLACE FUNCTION enforce_journal_header_balanced()
        RETURNS TRIGGER AS $$
        BEGIN
            IF NEW.status = 'POSTED' THEN
                PERFORM gl_assert_entry_balanced(NEW.id);
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_gl_header_balanced ON journal_entries;
        CREATE CONSTRAINT TRIGGER trg_gl_header_balanced
            AFTER INSERT OR UPDATE OF status ON journal_entries
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION enforce_journal_header_balanced();

        CREATE OR REPLACE FUNCTION prevent_posted_journal_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status IN ('POSTED', 'REVERSED', 'PENDING_APPROVAL', 'REJECTED') THEN
                    RAISE EXCEPTION 'GL immutability violation: cannot DELETE % journal entry %.', OLD.status, OLD.id;
                END IF;
                RETURN OLD;
            END IF;

            IF OLD.status IN ('POSTED', 'REVERSED') THEN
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

            IF OLD.status = 'PENDING_APPROVAL' THEN
                IF NEW.status NOT IN ('POSTED', 'REJECTED', 'PENDING_APPROVAL')
                   OR NEW.entry_date <> OLD.entry_date
                   OR NEW.campus_id IS DISTINCT FROM OLD.campus_id
                   OR NEW.created_by IS DISTINCT FROM OLD.created_by
                   OR NEW.adjustment_type <> OLD.adjustment_type
                THEN
                    RAISE EXCEPTION 'GL immutability violation: journal entry % is PENDING_APPROVAL and can only be approved or rejected.', OLD.id;
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'REJECTED' THEN
                RAISE EXCEPTION 'GL immutability violation: rejected journal entry % is final.', OLD.id;
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        CREATE OR REPLACE FUNCTION prevent_posted_journal_line_mutation()
        RETURNS TRIGGER AS $$
        DECLARE
            v_status VARCHAR(20);
            v_entry UUID;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                v_entry := NEW.journal_entry_id;
            ELSE
                v_entry := OLD.journal_entry_id;
            END IF;
            SELECT status INTO v_status FROM journal_entries WHERE id = v_entry;

            IF v_status IN ('POSTED', 'REVERSED', 'PENDING_APPROVAL', 'REJECTED') THEN
                RAISE EXCEPTION 'GL immutability violation: cannot % line on % journal entry %.', TG_OP, v_status, v_entry;
            END IF;

            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_prevent_posted_jl_mutation ON journal_lines;
        CREATE TRIGGER trg_prevent_posted_jl_mutation
            BEFORE INSERT OR UPDATE OR DELETE ON journal_lines
            FOR EACH ROW EXECUTE FUNCTION prevent_posted_journal_line_mutation();
        """
    )

    # ------------------------------------------------------------------
    # 4. Fiscal periods: no overlaps + monthly generator for academic years
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE fiscal_periods
            DROP CONSTRAINT IF EXISTS excl_fiscal_periods_no_overlap,
            ADD CONSTRAINT excl_fiscal_periods_no_overlap
            EXCLUDE USING gist (daterange(start_date, end_date, '[]') WITH &&);

        CREATE OR REPLACE FUNCTION gl_ensure_monthly_fiscal_periods(
            p_academic_year_id UUID,
            p_start DATE,
            p_months INTEGER DEFAULT 12
        )
        RETURNS INTEGER AS $$
        DECLARE
            v_month DATE;
            v_end DATE;
            v_inserted INTEGER := 0;
        BEGIN
            FOR i IN 0 .. GREATEST(p_months, 1) - 1 LOOP
                v_month := (date_trunc('month', p_start) + make_interval(months => i))::date;
                v_end := (v_month + INTERVAL '1 month' - INTERVAL '1 day')::date;
                IF NOT EXISTS (
                    SELECT 1 FROM fiscal_periods fp
                    WHERE daterange(fp.start_date, fp.end_date, '[]') && daterange(v_month, v_end, '[]')
                ) THEN
                    INSERT INTO fiscal_periods (
                        academic_year_id, period_code, name_en, name_ar, start_date, end_date, status
                    )
                    VALUES (
                        p_academic_year_id,
                        'P-' || to_char(v_month, 'YYYY-MM'),
                        'Fiscal Period ' || to_char(v_month, 'YYYY-MM'),
                        'الفترة المالية ' || to_char(v_month, 'YYYY-MM'),
                        v_month,
                        v_end,
                        'OPEN'
                    )
                    ON CONFLICT (period_code) DO NOTHING;
                    IF FOUND THEN
                        v_inserted := v_inserted + 1;
                    END IF;
                END IF;
            END LOOP;
            RETURN v_inserted;
        END;
        $$ LANGUAGE plpgsql;

        SELECT gl_ensure_monthly_fiscal_periods(ay.id, ay.start_date, 12)
        FROM academic_years ay
        ORDER BY ay.start_date;
        """
    )

    # ------------------------------------------------------------------
    # 5. Unallocated receipts suspense (GL 2320) & webhook SUSPENSE status
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS unallocated_receipts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            source VARCHAR(60) NOT NULL,
            reason VARCHAR(60) NOT NULL,
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            invoice_id UUID REFERENCES student_invoices(id) ON DELETE SET NULL,
            student_id UUID REFERENCES students(id) ON DELETE SET NULL,
            amount NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            currency_code VARCHAR(3) NOT NULL,
            fx_rate_used NUMERIC(14,6) NOT NULL CHECK (fx_rate_used > 0),
            base_currency_amount NUMERIC(14,2) NOT NULL CHECK (base_currency_amount > 0),
            payment_method VARCHAR(30) NOT NULL,
            external_reference VARCHAR(180),
            idempotency_key VARCHAR(160) UNIQUE,
            journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            status VARCHAR(20) NOT NULL DEFAULT 'OPEN'
                CHECK (status IN ('OPEN', 'APPLIED', 'REFUNDED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_unallocated_receipts_status
            ON unallocated_receipts (status, created_at DESC);

        DO $$
        DECLARE
            c_name TEXT;
        BEGIN
            FOR c_name IN
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'tenant_payment_webhook_events'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%processing_status%'
            LOOP
                EXECUTE format('ALTER TABLE tenant_payment_webhook_events DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE tenant_payment_webhook_events
            ADD CONSTRAINT chk_tenant_webhook_processing_status_v2
            CHECK (processing_status IN (
                'RECEIVED', 'PROCESSED', 'DUPLICATE_IGNORED', 'REJECTED', 'FAILED', 'SUSPENSE'
            ));
        """
    )

    # ------------------------------------------------------------------
    # 6. Student wallet liability GL 2310 (was 2150 Salaries Payable)
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE student_wallets ALTER COLUMN liability_gl_code SET DEFAULT '2310';
        UPDATE student_wallets SET liability_gl_code = '2310' WHERE liability_gl_code = '2150';
        """
    )

    # ------------------------------------------------------------------
    # 7. Extend immutable row-audit coverage to remaining monetary tables
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        DECLARE
            tbl TEXT;
            trig_name TEXT;
        BEGIN
            FOREACH tbl IN ARRAY ARRAY[
                'unallocated_receipts',
                'student_wallets',
                'canteen_pos_transactions',
                'library_fines',
                'scholarships_and_grants',
                'fee_installment_schedules',
                'payroll_disbursement_batches'
            ]
            LOOP
                IF to_regclass(tbl) IS NOT NULL THEN
                    trig_name := 'trg_audit_' || tbl;
                    EXECUTE format('DROP TRIGGER IF EXISTS %I ON %I', trig_name, tbl);
                    EXECUTE format(
                        'CREATE TRIGGER %I AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION record_row_audit_event()',
                        trig_name,
                        tbl
                    );
                END IF;
            END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_unallocated_receipts ON unallocated_receipts;
        DROP TABLE IF EXISTS unallocated_receipts CASCADE;

        ALTER TABLE tenant_payment_webhook_events DROP CONSTRAINT IF EXISTS chk_tenant_webhook_processing_status_v2;
        ALTER TABLE tenant_payment_webhook_events
            ADD CONSTRAINT chk_tenant_webhook_processing_status_v1
            CHECK (processing_status IN ('RECEIVED', 'PROCESSED', 'DUPLICATE_IGNORED', 'REJECTED', 'FAILED'));

        ALTER TABLE student_wallets ALTER COLUMN liability_gl_code SET DEFAULT '2150';

        DROP FUNCTION IF EXISTS gl_ensure_monthly_fiscal_periods(UUID, DATE, INTEGER);
        ALTER TABLE fiscal_periods DROP CONSTRAINT IF EXISTS excl_fiscal_periods_no_overlap;

        DROP TRIGGER IF EXISTS trg_gl_header_balanced ON journal_entries;
        DROP FUNCTION IF EXISTS enforce_journal_header_balanced();

        DROP TRIGGER IF EXISTS trg_prevent_posted_jl_mutation ON journal_lines;
        CREATE TRIGGER trg_prevent_posted_jl_mutation
            BEFORE UPDATE OR DELETE ON journal_lines
            FOR EACH ROW EXECUTE FUNCTION prevent_posted_journal_line_mutation();

        ALTER TABLE journal_entries
            DROP CONSTRAINT IF EXISTS chk_journal_entries_sod,
            DROP CONSTRAINT IF EXISTS chk_journal_entries_adjustment_type,
            DROP CONSTRAINT IF EXISTS chk_journal_entries_status_v2;
        DROP INDEX IF EXISTS uq_journal_entries_idempotency_key;
        DROP INDEX IF EXISTS idx_journal_entries_status_date;
        DROP INDEX IF EXISTS idx_journal_entries_reference;
        ALTER TABLE journal_entries
            DROP COLUMN IF EXISTS rejection_reason,
            DROP COLUMN IF EXISTS rejected_at,
            DROP COLUMN IF EXISTS rejected_by,
            DROP COLUMN IF EXISTS posted_at,
            DROP COLUMN IF EXISTS approved_at,
            DROP COLUMN IF EXISTS approved_by,
            DROP COLUMN IF EXISTS submitted_at,
            DROP COLUMN IF EXISTS adjustment_type,
            DROP COLUMN IF EXISTS idempotency_key;
        ALTER TABLE journal_entries
            ADD CONSTRAINT chk_journal_entries_status_v1
            CHECK (status IN ('DRAFT', 'POSTED', 'REVERSED'));

        ALTER TABLE gl_accounts DROP COLUMN IF EXISTS is_control_account;
        """
    )
