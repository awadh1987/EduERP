"""Sector × Institution Policy Engine: workspace settings & government appropriations/grants (Phase S1).

Revision ID: 0027_sector_institution_workspace_settings
Revises: 0026_edu_phase4_library_and_textbooks_inventory
Create Date: 2026-12-27

Schema extensions in each tenant database:
  1. `institution_workspace_settings`:
     Stores active `institution_type`, `sector_type`, `accounting_mode`, `equity_module_mode`,
     `budget_enforcement`, `tuition_billing_mode`, `portal_mode`, `enabled_modules_json`,
     `ministry_license_no`, `tax_or_treasury_id`, `accreditation_body`, `allow_late_fees`,
     `default_grading_scale_code`, `updated_by`, `updated_at` with audit trigger.
  2. `government_appropriations_and_grants`:
     Audited ledger for `PUBLIC` & `NON_PROFIT` government appropriations, ministry budgets,
     endowments, and donor grants linked to GL `journal_entries` (`DR 1102 / CR 4115 or 3115`).
  3. Expand `approval_workflows.sector_scope` and `student_invoices.funding_source` CHECK
     constraints for `NON_PROFIT` / `DONOR_SPONSORED` / `ENDOWMENT`, and backfill role permissions.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0027_sector_institution_workspace_settings"
down_revision: Union[str, None] = "0026_edu_phase4_library_and_textbooks_inventory"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Audited Institution & Sector Workspace Settings
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS institution_workspace_settings (
            id                         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            institution_type           VARCHAR(40) NOT NULL DEFAULT 'K12_SCHOOL'
                CHECK (institution_type IN (
                    'K12_SCHOOL', 'COLLEGE_UNIVERSITY', 'MULTI_CAMPUS_GROUP',
                    'TRAINING_INSTITUTE', 'KINDERGARTEN_NURSERY',
                    'K12', 'COLLEGE', 'MULTI_CAMPUS'
                )),
            sector_type                VARCHAR(20) NOT NULL DEFAULT 'PRIVATE'
                CHECK (sector_type IN ('PRIVATE', 'PUBLIC', 'NON_PROFIT')),
            accounting_mode            VARCHAR(40) NOT NULL DEFAULT 'IFRS_COMMERCIAL'
                CHECK (accounting_mode IN ('IFRS_COMMERCIAL', 'IPSAS_PUBLIC_BUDGET', 'NON_PROFIT_FUND')),
            equity_module_mode         VARCHAR(40) NOT NULL DEFAULT 'SHAREHOLDERS_EQUITY'
                CHECK (equity_module_mode IN (
                    'SHAREHOLDERS_EQUITY', 'GOVERNMENT_APPROPRIATIONS', 'ENDOWMENTS_AND_DONORS'
                )),
            budget_enforcement         VARCHAR(40) NOT NULL DEFAULT 'ADVISORY'
                CHECK (budget_enforcement IN ('ADVISORY', 'STRICT_ENCUMBRANCE_BLOCK', 'FUND_RESTRICTED')),
            tuition_billing_mode       VARCHAR(40) NOT NULL DEFAULT 'COMMERCIAL_INSTALLMENTS'
                CHECK (tuition_billing_mode IN (
                    'COMMERCIAL_INSTALLMENTS', 'STATUTORY_AND_SUBSIDY',
                    'CREDIT_HOUR_AND_PROGRAM', 'COHORT_PER_COURSE', 'MONTHLY_SUBSCRIPTION'
                )),
            portal_mode                VARCHAR(40) NOT NULL DEFAULT 'PARENT_AND_STUDENT'
                CHECK (portal_mode IN (
                    'PARENT_AND_STUDENT', 'STUDENT_SELF_SERVICE',
                    'TRAINEE_PORTAL', 'PARENT_CARE_LOG'
                )),
            enabled_modules_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
            ministry_license_no        VARCHAR(120),
            tax_or_treasury_id         VARCHAR(120),
            accreditation_body         VARCHAR(200),
            allow_late_fees            BOOLEAN NOT NULL DEFAULT TRUE,
            default_grading_scale_code VARCHAR(60) NOT NULL DEFAULT 'STANDARD_4_0',
            updated_by                 UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        DROP TRIGGER IF EXISTS trg_audit_institution_workspace_settings ON institution_workspace_settings;
        CREATE TRIGGER trg_audit_institution_workspace_settings
            AFTER INSERT OR UPDATE OR DELETE ON institution_workspace_settings
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 2. Audited Government Appropriations & Donor Grants Sub-Ledger
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS government_appropriations_and_grants (
            id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id              UUID REFERENCES campuses(id) ON DELETE SET NULL,
            grant_code             VARCHAR(60) NOT NULL UNIQUE,
            title_en               VARCHAR(220) NOT NULL,
            title_ar               VARCHAR(220) NOT NULL,
            source_entity_en       VARCHAR(220) NOT NULL,
            source_entity_ar       VARCHAR(220) NOT NULL,
            source_type            VARCHAR(30) NOT NULL DEFAULT 'MINISTRY'
                CHECK (source_type IN ('MINISTRY', 'DONOR', 'ENDOWMENT', 'NGO', 'MUNICIPALITY')),
            fiscal_year            VARCHAR(20) NOT NULL,
            restricted_fund_flag   BOOLEAN NOT NULL DEFAULT FALSE,
            currency_code          VARCHAR(3) NOT NULL DEFAULT 'USD',
            fx_rate_used           NUMERIC(14, 6) NOT NULL DEFAULT 1.000000 CHECK (fx_rate_used > 0),
            allocated_amount       NUMERIC(14, 2) NOT NULL CHECK (allocated_amount >= 0),
            disbursed_amount       NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (disbursed_amount >= 0),
            remaining_balance      NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (remaining_balance >= 0),
            status                 VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
                CHECK (status IN ('DRAFT', 'APPROVED', 'PARTIAL', 'DISBURSED', 'CLOSED', 'CANCELLED')),
            gl_credit_account_code VARCHAR(30) NOT NULL DEFAULT '4115',
            journal_entry_id       UUID REFERENCES journal_entries(id) ON DELETE SET NULL,
            notes                  TEXT,
            created_by             UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT ck_gov_grants_disbursed_lte_allocated
                CHECK (disbursed_amount <= allocated_amount)
        );

        CREATE INDEX IF NOT EXISTS idx_gov_grants_fiscal_status
            ON government_appropriations_and_grants (fiscal_year, status, restricted_fund_flag);
        CREATE INDEX IF NOT EXISTS idx_gov_grants_campus
            ON government_appropriations_and_grants (campus_id);

        DROP TRIGGER IF EXISTS trg_audit_government_appropriations_and_grants ON government_appropriations_and_grants;
        CREATE TRIGGER trg_audit_government_appropriations_and_grants
            AFTER INSERT OR UPDATE OR DELETE ON government_appropriations_and_grants
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 3. Expand sector_scope & funding_source CHECK constraints for NON_PROFIT
        -- ------------------------------------------------------------------
        DO $$
        DECLARE
            c_name text;
        BEGIN
            IF to_regclass('public.approval_workflows') IS NOT NULL THEN
                FOR c_name IN
                    SELECT conname FROM pg_constraint
                    WHERE conrelid = 'approval_workflows'::regclass
                      AND contype = 'c'
                      AND pg_get_constraintdef(oid) ILIKE '%sector_scope%'
                LOOP
                    EXECUTE format('ALTER TABLE approval_workflows DROP CONSTRAINT IF EXISTS %I', c_name);
                END LOOP;
                ALTER TABLE approval_workflows
                    ADD CONSTRAINT ck_approval_workflows_sector_scope
                    CHECK (sector_scope IN ('ALL', 'PRIVATE', 'PUBLIC', 'NON_PROFIT'));
            END IF;

            IF to_regclass('public.student_invoices') IS NOT NULL THEN
                FOR c_name IN
                    SELECT conname FROM pg_constraint
                    WHERE conrelid = 'student_invoices'::regclass
                      AND contype = 'c'
                      AND pg_get_constraintdef(oid) ILIKE '%funding_source%'
                LOOP
                    EXECUTE format('ALTER TABLE student_invoices DROP CONSTRAINT IF EXISTS %I', c_name);
                END LOOP;
                ALTER TABLE student_invoices
                    ADD CONSTRAINT ck_student_invoices_funding_source
                    CHECK (funding_source IN ('PARENT', 'MINISTRY_GRANT', 'SCHOLARSHIP', 'DONOR_SPONSORED', 'ENDOWMENT'));
            END IF;
        END $$;

        -- ------------------------------------------------------------------
        -- 4. Backfill Workspace Settings & Grants Role Permissions
        -- ------------------------------------------------------------------
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (
            VALUES
                ('PRINCIPAL', 'tenant.settings.read'),
                ('FINANCE_MANAGER', 'tenant.settings.read'),
                ('MINISTRY_AUDITOR', 'tenant.settings.read'),
                ('FINANCE_MANAGER', 'finance.grants.read'),
                ('FINANCE_MANAGER', 'finance.grants.write'),
                ('ACCOUNTANT', 'finance.grants.read'),
                ('ACCOUNTANT', 'finance.grants.write'),
                ('PRINCIPAL', 'finance.grants.read'),
                ('MINISTRY_AUDITOR', 'finance.grants.read')
        ) AS p(role_code, perm)
        WHERE r.code = p.role_code
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_government_appropriations_and_grants ON government_appropriations_and_grants;
        DROP TABLE IF EXISTS government_appropriations_and_grants CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_institution_workspace_settings ON institution_workspace_settings;
        DROP TABLE IF EXISTS institution_workspace_settings CASCADE;

        DELETE FROM role_permissions
        WHERE permission_code IN ('tenant.settings.read', 'tenant.settings.write', 'finance.grants.write');
        """
    )
