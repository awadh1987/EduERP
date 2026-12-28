"""Platform Refinement Phase P14: Academic HR, Staff Contracts, Teaching Workload Engine
Synced with Phase-P11 Timetables & Biometric Attendance, and Automated Monthly Payroll-to-GL Posting.

Revision ID: 0043_academic_hr_workload_and_payroll_gl
Revises: 0042_transport_library_dorms_and_clinic
Create Date: 2026-12-28

Schema additions in each isolated tenant database (`tenant_{slug}`):
  1. `hr_staff_contracts` — Full-time salaried + overload credit-hour contracts and
     visiting / adjunct hourly contracts linked to `users` and `org_units`.
  2. `hr_staff_attendance_adjustments` — Monthly (`YYYY-MM`) delivered teaching hours override,
     absence days, salary advance deductions, and bonuses.
  3. `hr_payroll_runs` — Monthly payroll run headers (`DRAFT`, `CALCULATED`, `APPROVED`, `POSTED_TO_GL`)
     with immutable `gl_journal_ref` and balanced `gl_journal_payload`.
  4. `hr_payslip_items` — Individual itemized employee/faculty payslips with scheduled weekly hours,
     overload/hourly payable hours, earnings, statutory & advance deductions, and unique `payslip_serial`.
  5. Attach immutable `record_row_audit_event()` triggers, ensure payroll GL accounts
     (`5200`, `5205`, `2120`, `2200`) exist, and backfill RBAC permissions
     (`hr.contracts.manage`, `hr.workload.view`, `hr.payroll.manage`, `hr.payroll.post_gl`).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0043_academic_hr_workload_and_payroll_gl"
down_revision: Union[str, None] = "0042_transport_library_dorms_and_clinic"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Academic & Institutional Staff Contracts (`hr_staff_contracts`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS hr_staff_contracts (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            contract_number         VARCHAR(64) NOT NULL UNIQUE,
            user_id                 UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            org_unit_id             UUID REFERENCES org_units(id) ON DELETE SET NULL,
            employment_category     VARCHAR(32) NOT NULL DEFAULT 'FACULTY'
                                    CHECK (employment_category IN (
                                        'FACULTY',
                                        'TEACHER',
                                        'TRAINER',
                                        'CAREGIVER',
                                        'ADMINISTRATIVE',
                                        'SECURITY_OPERATIONS'
                                    )),
            academic_rank           VARCHAR(64),
            contract_type           VARCHAR(32) NOT NULL DEFAULT 'FULL_TIME_SALARIED'
                                    CHECK (contract_type IN (
                                        'FULL_TIME_SALARIED',
                                        'VISITING_HOURLY',
                                        'PART_TIME'
                                    )),
            currency_code           VARCHAR(8) NOT NULL DEFAULT 'YER',
            base_monthly_salary     NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                    CHECK (base_monthly_salary >= 0),
            housing_allowance       NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                    CHECK (housing_allowance >= 0),
            transport_allowance     NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                    CHECK (transport_allowance >= 0),
            weekly_quorum_hours     NUMERIC(6, 2) NOT NULL DEFAULT 12.00
                                    CHECK (weekly_quorum_hours >= 0),
            hourly_rate             NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                    CHECK (hourly_rate >= 0),
            overload_hourly_rate    NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                    CHECK (overload_hourly_rate >= 0),
            tax_deduction_pct       NUMERIC(5, 2) NOT NULL DEFAULT 0.00
                                    CHECK (tax_deduction_pct >= 0 AND tax_deduction_pct <= 100),
            social_insurance_pct    NUMERIC(5, 2) NOT NULL DEFAULT 0.00
                                    CHECK (social_insurance_pct >= 0 AND social_insurance_pct <= 100),
            bank_account_iban       VARCHAR(64),
            start_date              DATE NOT NULL DEFAULT CURRENT_DATE,
            end_date                DATE,
            status                  VARCHAR(24) NOT NULL DEFAULT 'ACTIVE'
                                    CHECK (status IN ('ACTIVE', 'SUSPENDED', 'TERMINATED')),
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (end_date IS NULL OR end_date >= start_date)
        );

        CREATE INDEX IF NOT EXISTS idx_hr_staff_contracts_user_status
            ON hr_staff_contracts (user_id, status);
        CREATE INDEX IF NOT EXISTS idx_hr_staff_contracts_org_status
            ON hr_staff_contracts (org_unit_id, status);
        CREATE INDEX IF NOT EXISTS idx_hr_staff_contracts_type_currency_status
            ON hr_staff_contracts (contract_type, currency_code, status);

        -- ------------------------------------------------------------------
        -- 2. Monthly Attendance, Workload & Deduction Adjustments
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS hr_staff_attendance_adjustments (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            contract_id                 UUID NOT NULL REFERENCES hr_staff_contracts(id) ON DELETE CASCADE,
            period_month                VARCHAR(7) NOT NULL CHECK (period_month ~ '^[0-9]{4}-[0-9]{2}$'),
            delivered_teaching_hours    NUMERIC(7, 2)
                                        CHECK (delivered_teaching_hours IS NULL OR delivered_teaching_hours >= 0),
            absence_days                NUMERIC(5, 2) NOT NULL DEFAULT 0.00
                                        CHECK (absence_days >= 0),
            advance_deduction           NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                        CHECK (advance_deduction >= 0),
            bonus_amount                NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                        CHECK (bonus_amount >= 0),
            notes                       TEXT,
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (contract_id, period_month)
        );

        CREATE INDEX IF NOT EXISTS idx_hr_staff_att_adj_period
            ON hr_staff_attendance_adjustments (period_month, contract_id);

        -- ------------------------------------------------------------------
        -- 3. Monthly Payroll Runs (`hr_payroll_runs`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS hr_payroll_runs (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            run_code            VARCHAR(64) NOT NULL UNIQUE,
            period_month        VARCHAR(7) NOT NULL CHECK (period_month ~ '^[0-9]{4}-[0-9]{2}$'),
            currency_code       VARCHAR(8) NOT NULL DEFAULT 'YER',
            title_ar            VARCHAR(240) NOT NULL,
            title_en            VARCHAR(240) NOT NULL,
            status              VARCHAR(24) NOT NULL DEFAULT 'DRAFT'
                                CHECK (status IN ('DRAFT', 'CALCULATED', 'APPROVED', 'POSTED_TO_GL')),
            total_gross         NUMERIC(16, 2) NOT NULL DEFAULT 0.00 CHECK (total_gross >= 0),
            total_deductions    NUMERIC(16, 2) NOT NULL DEFAULT 0.00 CHECK (total_deductions >= 0),
            total_net           NUMERIC(16, 2) NOT NULL DEFAULT 0.00 CHECK (total_net >= 0),
            gl_journal_ref      VARCHAR(64),
            gl_journal_payload  JSONB,
            posted_by_user_id   UUID REFERENCES users(id) ON DELETE SET NULL,
            posted_at           TIMESTAMPTZ,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (period_month, currency_code)
        );

        CREATE INDEX IF NOT EXISTS idx_hr_payroll_runs_period_status
            ON hr_payroll_runs (period_month DESC, status);

        -- ------------------------------------------------------------------
        -- 4. Individual Monthly Payslip Items (`hr_payslip_items`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS hr_payslip_items (
            id                                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            payroll_run_id                      UUID NOT NULL REFERENCES hr_payroll_runs(id) ON DELETE CASCADE,
            contract_id                         UUID NOT NULL REFERENCES hr_staff_contracts(id) ON DELETE RESTRICT,
            user_id                             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            scheduled_weekly_hours              NUMERIC(6, 2) NOT NULL DEFAULT 0.00
                                                CHECK (scheduled_weekly_hours >= 0),
            payable_overload_or_hourly_hours    NUMERIC(7, 2) NOT NULL DEFAULT 0.00
                                                CHECK (payable_overload_or_hourly_hours >= 0),
            base_pay                            NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                                CHECK (base_pay >= 0),
            allowances_pay                      NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                                CHECK (allowances_pay >= 0),
            workload_hourly_pay                 NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                                CHECK (workload_hourly_pay >= 0),
            bonus_pay                           NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                                CHECK (bonus_pay >= 0),
            gross_pay                           NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                                CHECK (gross_pay >= 0),
            absence_deduction                   NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                                CHECK (absence_deduction >= 0),
            statutory_deduction                 NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                                CHECK (statutory_deduction >= 0),
            advance_deduction                   NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                                CHECK (advance_deduction >= 0),
            total_deductions                    NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                                CHECK (total_deductions >= 0),
            net_pay                             NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                                CHECK (net_pay >= 0),
            payslip_serial                      VARCHAR(80) NOT NULL UNIQUE,
            created_at                          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (payroll_run_id, contract_id)
        );

        CREATE INDEX IF NOT EXISTS idx_hr_payslip_items_run
            ON hr_payslip_items (payroll_run_id, user_id);
        CREATE INDEX IF NOT EXISTS idx_hr_payslip_items_user
            ON hr_payslip_items (user_id, created_at DESC);

        -- ------------------------------------------------------------------
        -- 5. Attach Immutable Audit Triggers (`record_row_audit_event`)
        -- ------------------------------------------------------------------
        DO $$
        DECLARE
            tbl TEXT;
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                FOREACH tbl IN ARRAY ARRAY[
                    'hr_staff_contracts',
                    'hr_staff_attendance_adjustments',
                    'hr_payroll_runs',
                    'hr_payslip_items'
                ]
                LOOP
                    EXECUTE format('DROP TRIGGER IF EXISTS trg_audit_%I ON %I;', tbl, tbl);
                    EXECUTE format(
                        'CREATE TRIGGER trg_audit_%I '
                        'AFTER INSERT OR UPDATE OR DELETE ON %I '
                        'FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();',
                        tbl, tbl
                    );
                END LOOP;
            END IF;
        END $$;

        -- ------------------------------------------------------------------
        -- 6. Ensure Payroll-to-GL Chart of Accounts Entries Exist
        -- ------------------------------------------------------------------
        DO $$
        BEGIN
            IF to_regclass('public.gl_accounts') IS NOT NULL THEN
                INSERT INTO gl_accounts (code, name_en, name_ar, account_type, is_active, allow_posting, is_control_account)
                VALUES
                    ('5200', 'Academic & Admin Salaries Expense', 'مصروف الرواتب والأجور الأكاديمية', 'EXPENSE', TRUE, TRUE, FALSE),
                    ('5205', 'Allowances & Overload Teaching Expense', 'مصروف البدلات والساعات الإضافية', 'EXPENSE', TRUE, TRUE, FALSE),
                    ('2120', 'Net Salaries Payable / Bank Disbursement', 'رواتب مستحقة الدفع / البنك', 'LIABILITY', TRUE, TRUE, FALSE),
                    ('2200', 'Statutory Tax, Social Insurance & Advance Deductions', 'استقطاعات ضريبية وتأمينات وسلف', 'LIABILITY', TRUE, TRUE, FALSE)
                ON CONFLICT (code) DO NOTHING;
            END IF;
        END $$;

        -- ------------------------------------------------------------------
        -- 7. Backfill Phase-P14 RBAC Permissions
        -- ------------------------------------------------------------------
        DO $$
        BEGIN
            IF to_regclass('public.roles') IS NOT NULL
               AND to_regclass('public.role_permissions') IS NOT NULL THEN
                INSERT INTO role_permissions (role_id, permission_code)
                SELECT r.id, p.perm
                FROM roles r
                CROSS JOIN (
                    VALUES
                        ('SUPER_ADMIN', 'hr.contracts.manage'),
                        ('SUPER_ADMIN', 'hr.workload.view'),
                        ('SUPER_ADMIN', 'hr.payroll.manage'),
                        ('SUPER_ADMIN', 'hr.payroll.post_gl'),
                        ('SCHOOL_ADMIN', 'hr.contracts.manage'),
                        ('SCHOOL_ADMIN', 'hr.workload.view'),
                        ('SCHOOL_ADMIN', 'hr.payroll.manage'),
                        ('SCHOOL_ADMIN', 'hr.payroll.post_gl'),
                        ('PRINCIPAL', 'hr.contracts.manage'),
                        ('PRINCIPAL', 'hr.workload.view'),
                        ('PRINCIPAL', 'hr.payroll.manage'),
                        ('PRINCIPAL', 'hr.payroll.post_gl'),
                        ('ADMIN', 'hr.contracts.manage'),
                        ('ADMIN', 'hr.workload.view'),
                        ('ADMIN', 'hr.payroll.manage'),
                        ('ADMIN', 'hr.payroll.post_gl'),
                        ('OWNER', 'hr.contracts.manage'),
                        ('OWNER', 'hr.workload.view'),
                        ('OWNER', 'hr.payroll.manage'),
                        ('OWNER', 'hr.payroll.post_gl'),
                        ('HR_MANAGER', 'hr.contracts.manage'),
                        ('HR_MANAGER', 'hr.workload.view'),
                        ('HR_MANAGER', 'hr.payroll.manage'),
                        ('HR_MANAGER', 'hr.payroll.post_gl'),
                        ('FINANCE_MANAGER', 'hr.workload.view'),
                        ('FINANCE_MANAGER', 'hr.payroll.manage'),
                        ('FINANCE_MANAGER', 'hr.payroll.post_gl'),
                        ('ACCOUNTANT', 'hr.workload.view'),
                        ('ACCOUNTANT', 'hr.payroll.manage'),
                        ('ACCOUNTANT', 'hr.payroll.post_gl'),
                        ('ACADEMIC_COORDINATOR', 'hr.workload.view'),
                        ('REGISTRAR', 'hr.workload.view'),
                        ('TEACHER', 'hr.workload.view'),
                        ('INSTRUCTOR', 'hr.workload.view'),
                        ('FACULTY', 'hr.workload.view')
                ) AS p(role_code, perm)
                WHERE r.code = p.role_code
                ON CONFLICT DO NOTHING;
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_hr_payslip_items ON hr_payslip_items;
        DROP TRIGGER IF EXISTS trg_audit_hr_payroll_runs ON hr_payroll_runs;
        DROP TRIGGER IF EXISTS trg_audit_hr_staff_attendance_adjustments ON hr_staff_attendance_adjustments;
        DROP TRIGGER IF EXISTS trg_audit_hr_staff_contracts ON hr_staff_contracts;

        DROP TABLE IF EXISTS hr_payslip_items;
        DROP TABLE IF EXISTS hr_payroll_runs;
        DROP TABLE IF EXISTS hr_staff_attendance_adjustments;
        DROP TABLE IF EXISTS hr_staff_contracts;
        """
    )
