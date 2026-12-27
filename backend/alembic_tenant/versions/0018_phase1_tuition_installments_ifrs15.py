"""Phase 1 Accounting: Per-Grade & Per-Student Tuition Pricing, Multi-Part Installments,
Complete AR Lifecycle (Credit Notes, Refunds, Advances, Late Fees) & IFRS 15 Revenue Recognition.

Revision ID: 0018_phase1_tuition_installments_ifrs15
Revises: 0017_accounting_phase0_controls
Create Date: 2026-12-27 00:00:00
"""
from __future__ import annotations

from alembic import op

revision: str = "0018_phase1_tuition_installments_ifrs15"
down_revision: str | None = "0017_accounting_phase0_controls"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Extend fee_structures, student_invoices & journal_entries reference_type
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE fee_structures
            ADD COLUMN IF NOT EXISTS currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',
            ADD COLUMN IF NOT EXISTS is_deferred_revenue BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS recognition_months SMALLINT NOT NULL DEFAULT 10,
            ADD COLUMN IF NOT EXISTS description_en TEXT,
            ADD COLUMN IF NOT EXISTS description_ar TEXT,
            ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        ALTER TABLE fee_structures
            DROP CONSTRAINT IF EXISTS chk_fee_structures_rec_months,
            ADD CONSTRAINT chk_fee_structures_rec_months
            CHECK (recognition_months BETWEEN 1 AND 24);

        ALTER TABLE student_invoices
            ADD COLUMN IF NOT EXISTS service_start_date DATE,
            ADD COLUMN IF NOT EXISTS service_end_date DATE,
            ADD COLUMN IF NOT EXISTS recognition_months SMALLINT NOT NULL DEFAULT 10,
            ADD COLUMN IF NOT EXISTS deferred_revenue BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS credited_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS late_fee_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00;

        ALTER TABLE student_invoices
            DROP CONSTRAINT IF EXISTS chk_student_invoices_rec_months,
            ADD CONSTRAINT chk_student_invoices_rec_months
            CHECK (recognition_months BETWEEN 1 AND 24);

        ALTER TABLE student_invoices
            DROP CONSTRAINT IF EXISTS chk_student_invoices_credited_nonneg,
            ADD CONSTRAINT chk_student_invoices_credited_nonneg
            CHECK (credited_amount >= 0 AND late_fee_amount >= 0);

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
                    'CREDIT_NOTE', 'REVENUE_RECOGNITION', 'LATE_FEE', 'ADVANCE'
                )
            );
        """
    )

    # ------------------------------------------------------------------
    # 2. Installment Plan Templates
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS installment_plan_templates (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id           UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            academic_year_id    UUID NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            code                VARCHAR(40) UNIQUE NOT NULL,
            name_en             VARCHAR(160) NOT NULL,
            name_ar             VARCHAR(160) NOT NULL,
            plan_type           VARCHAR(20) NOT NULL
                                CHECK (plan_type IN ('ANNUAL', 'SEMESTER', 'TERMLY', 'QUARTERLY', 'MONTHLY', 'CUSTOM')),
            parts_count         SMALLINT NOT NULL CHECK (parts_count BETWEEN 1 AND 24),
            late_fee_amount     NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (late_fee_amount >= 0),
            late_fee_grace_days SMALLINT NOT NULL DEFAULT 7 CHECK (late_fee_grace_days >= 0),
            schedule_spec_json  JSONB NOT NULL DEFAULT '[]'::jsonb,
            is_default          BOOLEAN NOT NULL DEFAULT FALSE,
            is_active           BOOLEAN NOT NULL DEFAULT TRUE,
            created_by          UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_installment_plan_templates_campus_year
            ON installment_plan_templates (campus_id, academic_year_id, is_active);
        """
    )

    # ------------------------------------------------------------------
    # 3. Student Tuition Assignments, Invoice Lines & Multi-Part Installments
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS student_tuition_assignments (
            id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id            UUID NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
            campus_id             UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            academic_year_id      UUID NOT NULL REFERENCES academic_years(id) ON DELETE RESTRICT,
            program_grade_id      UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            installment_plan_id   UUID REFERENCES installment_plan_templates(id) ON DELETE SET NULL,
            gross_amount          NUMERIC(14,2) NOT NULL CHECK (gross_amount >= 0),
            discount_amount       NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (discount_amount >= 0),
            net_amount            NUMERIC(14,2) NOT NULL CHECK (net_amount >= 0),
            scholarship_grant_id  UUID REFERENCES scholarships_and_grants(id) ON DELETE SET NULL,
            custom_discount_mode  VARCHAR(20) CHECK (custom_discount_mode IS NULL OR custom_discount_mode IN ('PERCENT', 'FIXED')),
            custom_discount_value NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (custom_discount_value >= 0),
            discount_reason       TEXT,
            currency_code         VARCHAR(3) NOT NULL DEFAULT 'USD',
            fx_rate_used          NUMERIC(14,6) NOT NULL DEFAULT 1.000000 CHECK (fx_rate_used > 0),
            base_currency_amount  NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (base_currency_amount >= 0),
            invoice_id            UUID REFERENCES student_invoices(id) ON DELETE RESTRICT,
            status                VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
                                  CHECK (status IN ('ACTIVE', 'CANCELLED', 'COMPLETED')),
            notes                 TEXT,
            created_by            UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_student_tuition_assignments_student_year
            ON student_tuition_assignments (student_id, academic_year_id, status);
        CREATE INDEX IF NOT EXISTS idx_student_tuition_assignments_campus_year
            ON student_tuition_assignments (campus_id, academic_year_id, status);

        CREATE TABLE IF NOT EXISTS student_invoice_lines (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            invoice_id          UUID NOT NULL REFERENCES student_invoices(id) ON DELETE CASCADE,
            fee_structure_id    UUID REFERENCES fee_structures(id) ON DELETE SET NULL,
            fee_category        VARCHAR(30) NOT NULL,
            description_en      VARCHAR(200) NOT NULL,
            description_ar      VARCHAR(200) NOT NULL,
            quantity            NUMERIC(10,2) NOT NULL DEFAULT 1.00 CHECK (quantity > 0),
            unit_amount         NUMERIC(14,2) NOT NULL CHECK (unit_amount >= 0),
            line_total          NUMERIC(14,2) NOT NULL CHECK (line_total >= 0),
            revenue_gl_code     VARCHAR(30) NOT NULL DEFAULT '4100',
            is_deferred_revenue BOOLEAN NOT NULL DEFAULT TRUE
        );
        CREATE INDEX IF NOT EXISTS idx_student_invoice_lines_invoice
            ON student_invoice_lines (invoice_id);

        CREATE TABLE IF NOT EXISTS student_installments (
            id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            invoice_id       UUID NOT NULL REFERENCES student_invoices(id) ON DELETE CASCADE,
            student_id       UUID NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
            campus_id        UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            installment_no   SMALLINT NOT NULL CHECK (installment_no > 0),
            label_en         VARCHAR(120) NOT NULL,
            label_ar         VARCHAR(120) NOT NULL,
            due_date         DATE NOT NULL,
            amount           NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            paid_amount      NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            late_fee_accrued NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (late_fee_accrued >= 0),
            status           VARCHAR(20) NOT NULL DEFAULT 'UNPAID'
                             CHECK (status IN ('UNPAID', 'PARTIALLY_PAID', 'PAID', 'OVERDUE', 'VOIDED')),
            amended_at       TIMESTAMPTZ,
            amended_by       UUID REFERENCES users(id) ON DELETE SET NULL,
            amendment_notes  TEXT,
            created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (paid_amount >= 0 AND paid_amount <= amount)
        );
        CREATE INDEX IF NOT EXISTS idx_student_installments_student_due
            ON student_installments (student_id, due_date, status);
        CREATE INDEX IF NOT EXISTS idx_student_installments_invoice
            ON student_installments (invoice_id, installment_no);

        CREATE TABLE IF NOT EXISTS payment_allocations (
            id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            receipt_id       UUID NOT NULL REFERENCES payment_receipts(id) ON DELETE RESTRICT,
            installment_id   UUID NOT NULL REFERENCES student_installments(id) ON DELETE RESTRICT,
            invoice_id       UUID NOT NULL REFERENCES student_invoices(id) ON DELETE RESTRICT,
            allocated_amount NUMERIC(14,2) NOT NULL CHECK (allocated_amount > 0),
            created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_payment_allocations_receipt
            ON payment_allocations (receipt_id);
        CREATE INDEX IF NOT EXISTS idx_payment_allocations_installment
            ON payment_allocations (installment_id);
        """
    )

    # ------------------------------------------------------------------
    # 4. Credit Notes, Refunds, Advances & IFRS 15 Revenue Recognition
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS student_credit_notes (
            id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            credit_note_no       VARCHAR(60) UNIQUE NOT NULL,
            invoice_id           UUID NOT NULL REFERENCES student_invoices(id) ON DELETE RESTRICT,
            student_id           UUID NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
            campus_id            UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            issue_date           DATE NOT NULL DEFAULT CURRENT_DATE,
            amount               NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            currency_code        VARCHAR(3) NOT NULL DEFAULT 'USD',
            fx_rate_used         NUMERIC(14,6) NOT NULL DEFAULT 1.000000 CHECK (fx_rate_used > 0),
            base_currency_amount NUMERIC(14,2) NOT NULL CHECK (base_currency_amount > 0),
            reason               TEXT NOT NULL,
            status               VARCHAR(20) NOT NULL DEFAULT 'POSTED'
                                 CHECK (status IN ('POSTED', 'VOIDED')),
            journal_entry_id     UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            idempotency_key      VARCHAR(160) UNIQUE,
            created_by           UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_student_credit_notes_student
            ON student_credit_notes (student_id, issue_date DESC);

        CREATE TABLE IF NOT EXISTS student_refunds (
            id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            refund_no            VARCHAR(60) UNIQUE NOT NULL,
            student_id           UUID NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
            invoice_id           UUID REFERENCES student_invoices(id) ON DELETE SET NULL,
            credit_note_id       UUID REFERENCES student_credit_notes(id) ON DELETE SET NULL,
            campus_id            UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            refund_date          DATE NOT NULL DEFAULT CURRENT_DATE,
            amount               NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            currency_code        VARCHAR(3) NOT NULL DEFAULT 'USD',
            fx_rate_used         NUMERIC(14,6) NOT NULL DEFAULT 1.000000 CHECK (fx_rate_used > 0),
            base_currency_amount NUMERIC(14,2) NOT NULL CHECK (base_currency_amount > 0),
            refund_method        VARCHAR(30) NOT NULL DEFAULT 'BANK_TRANSFER'
                                 CHECK (refund_method IN ('CASH', 'BANK_TRANSFER', 'CHEQUE', 'ONLINE_GATEWAY')),
            external_reference   VARCHAR(150),
            reason               TEXT NOT NULL,
            status               VARCHAR(20) NOT NULL DEFAULT 'POSTED'
                                 CHECK (status IN ('POSTED', 'VOIDED')),
            journal_entry_id     UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            idempotency_key      VARCHAR(160) UNIQUE,
            created_by           UUID REFERENCES users(id) ON DELETE SET NULL,
            approved_by          UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_student_refunds_student
            ON student_refunds (student_id, refund_date DESC);

        CREATE TABLE IF NOT EXISTS student_advances (
            id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id       UUID NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
            campus_id        UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            receipt_id       UUID REFERENCES payment_receipts(id) ON DELETE SET NULL,
            currency_code    VARCHAR(3) NOT NULL DEFAULT 'USD',
            original_amount  NUMERIC(14,2) NOT NULL CHECK (original_amount > 0),
            remaining_amount NUMERIC(14,2) NOT NULL CHECK (remaining_amount >= 0 AND remaining_amount <= original_amount),
            status           VARCHAR(20) NOT NULL DEFAULT 'OPEN'
                             CHECK (status IN ('OPEN', 'APPLIED', 'REFUNDED')),
            journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_student_advances_student_status
            ON student_advances (student_id, status);

        CREATE TABLE IF NOT EXISTS tuition_revenue_recognition_runs (
            id                        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id                 UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            academic_year_id          UUID REFERENCES academic_years(id) ON DELETE SET NULL,
            period_month              VARCHAR(7) NOT NULL,
            run_date                  DATE NOT NULL DEFAULT CURRENT_DATE,
            invoices_processed        INT NOT NULL DEFAULT 0 CHECK (invoices_processed >= 0),
            total_gross_recognized    NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (total_gross_recognized >= 0),
            total_discount_recognized NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (total_discount_recognized >= 0),
            total_net_recognized      NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (total_net_recognized >= 0),
            journal_entry_id          UUID REFERENCES journal_entries(id) ON DELETE RESTRICT,
            idempotency_key           VARCHAR(160) UNIQUE,
            created_by                UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (campus_id, period_month)
        );

        CREATE TABLE IF NOT EXISTS tuition_revenue_recognition_items (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            run_id          UUID NOT NULL REFERENCES tuition_revenue_recognition_runs(id) ON DELETE CASCADE,
            invoice_id      UUID NOT NULL REFERENCES student_invoices(id) ON DELETE RESTRICT,
            period_month    VARCHAR(7) NOT NULL,
            gross_amount    NUMERIC(14,2) NOT NULL CHECK (gross_amount >= 0),
            discount_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (discount_amount >= 0),
            net_amount      NUMERIC(14,2) NOT NULL CHECK (net_amount >= 0),
            UNIQUE (invoice_id, period_month)
        );
        CREATE INDEX IF NOT EXISTS idx_revrec_items_invoice
            ON tuition_revenue_recognition_items (invoice_id, period_month);
        """
    )

    # ------------------------------------------------------------------
    # 5. Seed default installment templates if academic year & campus exist
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        DECLARE
            v_campus UUID;
            v_ay UUID;
        BEGIN
            SELECT id INTO v_campus FROM campuses ORDER BY created_at ASC LIMIT 1;
            SELECT id INTO v_ay FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1;
            IF v_campus IS NOT NULL AND v_ay IS NOT NULL THEN
                INSERT INTO installment_plan_templates (
                    campus_id, academic_year_id, code, name_en, name_ar, plan_type,
                    parts_count, late_fee_amount, late_fee_grace_days, schedule_spec_json, is_default
                )
                VALUES
                    (
                        v_campus, v_ay, 'PLAN-ANNUAL-1', 'Annual Lump Sum (1 Payment)',
                        'دفعة سنوية كاملة (قسط واحد)', 'ANNUAL', 1, 0.00, 14,
                        '[{"part_no": 1, "label_en": "Annual Tuition", "label_ar": "الرسوم السنوية الكاملة", "percentage": 100, "offset_days": 0}]'::jsonb,
                        FALSE
                    ),
                    (
                        v_campus, v_ay, 'PLAN-TERMLY-3', '3-Term Installment Plan (40% / 30% / 30%)',
                        'خطة 3 أقساط فصلية (40% / 30% / 30%)', 'TERMLY', 3, 25.00, 7,
                        '[{"part_no": 1, "label_en": "Term 1 Installment", "label_ar": "قسط الفصل الأول", "percentage": 40, "offset_days": 0}, {"part_no": 2, "label_en": "Term 2 Installment", "label_ar": "قسط الفصل الثاني", "percentage": 30, "offset_days": 90}, {"part_no": 3, "label_en": "Term 3 Installment", "label_ar": "قسط الفصل الثالث", "percentage": 30, "offset_days": 180}]'::jsonb,
                        TRUE
                    ),
                    (
                        v_campus, v_ay, 'PLAN-MONTHLY-10', '10 Monthly Installments',
                        'خطة 10 أقساط شهرية', 'MONTHLY', 10, 10.00, 5,
                        '[{"part_no": 1, "label_en": "Month 1", "label_ar": "القسط الشهري 1", "percentage": 10, "offset_days": 0}, {"part_no": 2, "label_en": "Month 2", "label_ar": "القسط الشهري 2", "percentage": 10, "offset_days": 30}, {"part_no": 3, "label_en": "Month 3", "label_ar": "القسط الشهري 3", "percentage": 10, "offset_days": 60}, {"part_no": 4, "label_en": "Month 4", "label_ar": "القسط الشهري 4", "percentage": 10, "offset_days": 90}, {"part_no": 5, "label_en": "Month 5", "label_ar": "القسط الشهري 5", "percentage": 10, "offset_days": 120}, {"part_no": 6, "label_en": "Month 6", "label_ar": "القسط الشهري 6", "percentage": 10, "offset_days": 150}, {"part_no": 7, "label_en": "Month 7", "label_ar": "القسط الشهري 7", "percentage": 10, "offset_days": 180}, {"part_no": 8, "label_en": "Month 8", "label_ar": "القسط الشهري 8", "percentage": 10, "offset_days": 210}, {"part_no": 9, "label_en": "Month 9", "label_ar": "القسط الشهري 9", "percentage": 10, "offset_days": 240}, {"part_no": 10, "label_en": "Month 10", "label_ar": "القسط الشهري 10", "percentage": 10, "offset_days": 270}]'::jsonb,
                        FALSE
                    )
                ON CONFLICT (code) DO NOTHING;
            END IF;
        END $$;
        """
    )

    # ------------------------------------------------------------------
    # 6. Attach Immutable Row-Audit Triggers to all 10 new tables
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        DECLARE
            tbl TEXT;
            trig_name TEXT;
        BEGIN
            FOREACH tbl IN ARRAY ARRAY[
                'installment_plan_templates',
                'student_tuition_assignments',
                'student_invoice_lines',
                'student_installments',
                'payment_allocations',
                'student_credit_notes',
                'student_refunds',
                'student_advances',
                'tuition_revenue_recognition_runs',
                'tuition_revenue_recognition_items'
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
        DROP TABLE IF EXISTS tuition_revenue_recognition_items CASCADE;
        DROP TABLE IF EXISTS tuition_revenue_recognition_runs CASCADE;
        DROP TABLE IF EXISTS student_advances CASCADE;
        DROP TABLE IF EXISTS student_refunds CASCADE;
        DROP TABLE IF EXISTS student_credit_notes CASCADE;
        DROP TABLE IF EXISTS payment_allocations CASCADE;
        DROP TABLE IF EXISTS student_installments CASCADE;
        DROP TABLE IF EXISTS student_invoice_lines CASCADE;
        DROP TABLE IF EXISTS student_tuition_assignments CASCADE;
        DROP TABLE IF EXISTS installment_plan_templates CASCADE;

        ALTER TABLE student_invoices
            DROP CONSTRAINT IF EXISTS chk_student_invoices_credited_nonneg,
            DROP CONSTRAINT IF EXISTS chk_student_invoices_rec_months,
            DROP COLUMN IF EXISTS late_fee_amount,
            DROP COLUMN IF EXISTS credited_amount,
            DROP COLUMN IF EXISTS deferred_revenue,
            DROP COLUMN IF EXISTS recognition_months,
            DROP COLUMN IF EXISTS service_end_date,
            DROP COLUMN IF EXISTS service_start_date;

        ALTER TABLE fee_structures
            DROP CONSTRAINT IF EXISTS chk_fee_structures_rec_months,
            DROP COLUMN IF EXISTS updated_at,
            DROP COLUMN IF EXISTS is_active,
            DROP COLUMN IF EXISTS description_ar,
            DROP COLUMN IF EXISTS description_en,
            DROP COLUMN IF EXISTS recognition_months,
            DROP COLUMN IF EXISTS is_deferred_revenue,
            DROP COLUMN IF EXISTS currency_code;
        """
    )
