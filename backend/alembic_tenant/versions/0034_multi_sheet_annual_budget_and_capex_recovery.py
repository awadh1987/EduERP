"""Platform Refinement Phase P2: 6-Sheet Annual Budget Workbench & Founding CapEx Recovery.

Revision ID: 0034_multi_sheet_annual_budget_and_capex_recovery
Revises: 0033_cefr_language_tests_and_team_seats
Create Date: 2026-12-27

Schema additions in each tenant database:
  1. Backward-compatible extension of `budget_lines` with 12-month Jan-Dec JSONB matrix,
     H1/H2/Annual/USD FX totals, `budget_category`, `program_grade_id`, `gender_segment`,
     `planned_headcount`, `rate_mode`, `encumbered_amount`, `fiscal_year_label`, and audit trigger.
  2. Audited table `founding_capex_recovery_items` for PRIVATE Founding CapEx & Capital Recovery
     schedules (or Capital Projects tracking).
  3. Backfill RBAC permissions (`finance.budgets.*`, `finance.capex_recovery.*`) across roles.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0034_multi_sheet_annual_budget_and_capex_recovery"
down_revision: Union[str, None] = "0033_cefr_language_tests_and_team_seats"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Extend `budget_lines` cleanly (preserving backward compatibility)
        -- ------------------------------------------------------------------
        ALTER TABLE budget_lines
            ALTER COLUMN currency_code TYPE VARCHAR(8),
            ALTER COLUMN period_half TYPE VARCHAR(12),
            ALTER COLUMN planned_amount TYPE NUMERIC(16, 2),
            ALTER COLUMN base_currency_amount TYPE NUMERIC(16, 2);

        DO $$
        DECLARE
            cname TEXT;
        BEGIN
            -- Drop legacy single-month uniqueness constraint so multi-line 12-month budgets
            -- can hold multiple programs/items under the same GL account (e.g. 4100 or 5300).
            FOR cname IN
                SELECT con.conname
                FROM pg_constraint con
                JOIN pg_class rel ON rel.oid = con.conrelid
                WHERE rel.relname = 'budget_lines'
                  AND con.contype = 'u'
                  AND pg_get_constraintdef(con.oid) LIKE '%month_num%'
            LOOP
                EXECUTE format('ALTER TABLE budget_lines DROP CONSTRAINT IF EXISTS %I', cname);
            END LOOP;

            -- Widen legacy CHECK constraints on cost_class and period_half
            FOR cname IN
                SELECT con.conname
                FROM pg_constraint con
                JOIN pg_class rel ON rel.oid = con.conrelid
                WHERE rel.relname = 'budget_lines'
                  AND con.contype = 'c'
                  AND (
                      pg_get_constraintdef(con.oid) LIKE '%cost_class%'
                      OR pg_get_constraintdef(con.oid) LIKE '%period_half%'
                  )
            LOOP
                EXECUTE format('ALTER TABLE budget_lines DROP CONSTRAINT IF EXISTS %I', cname);
            END LOOP;
        END $$;

        ALTER TABLE budget_lines
            ADD COLUMN IF NOT EXISTS budget_category VARCHAR(32) NOT NULL DEFAULT 'OPERATING_EXPENSES',
            ADD COLUMN IF NOT EXISTS line_name_ar VARCHAR(240),
            ADD COLUMN IF NOT EXISTS line_name_en VARCHAR(240),
            ADD COLUMN IF NOT EXISTS fiscal_year_label VARCHAR(32) NOT NULL DEFAULT '2026-2027',
            ADD COLUMN IF NOT EXISTS program_grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS gender_segment VARCHAR(16) NOT NULL DEFAULT 'ALL',
            ADD COLUMN IF NOT EXISTS planned_headcount INTEGER,
            ADD COLUMN IF NOT EXISTS monthly_amounts_json JSONB NOT NULL DEFAULT '{"1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6": 0, "7": 0, "8": 0, "9": 0, "10": 0, "11": 0, "12": 0}'::jsonb,
            ADD COLUMN IF NOT EXISTS rate_mode VARCHAR(24) NOT NULL DEFAULT 'DIRECT_AMOUNT',
            ADD COLUMN IF NOT EXISTS h1_total NUMERIC(16, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS h2_total NUMERIC(16, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS annual_total NUMERIC(16, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS encumbered_amount NUMERIC(16, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS fx_rate_to_usd NUMERIC(14, 4) NOT NULL DEFAULT 530.0000,
            ADD COLUMN IF NOT EXISTS annual_total_usd NUMERIC(16, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS notes TEXT;

        ALTER TABLE budget_lines
            DROP CONSTRAINT IF EXISTS chk_budget_lines_cost_class,
            ADD CONSTRAINT chk_budget_lines_cost_class
                CHECK (cost_class IN ('OPEX', 'CAPEX', 'REVENUE')),
            DROP CONSTRAINT IF EXISTS chk_budget_lines_period_half,
            ADD CONSTRAINT chk_budget_lines_period_half
                CHECK (period_half IN ('H1', 'H2', 'ANNUAL')),
            DROP CONSTRAINT IF EXISTS chk_budget_lines_category,
            ADD CONSTRAINT chk_budget_lines_category
                CHECK (budget_category IN ('REVENUE_TUITION', 'PROCUREMENT_CAPEX', 'PAYROLL_WAGES', 'OPERATING_EXPENSES')),
            DROP CONSTRAINT IF EXISTS chk_budget_lines_gender_segment,
            ADD CONSTRAINT chk_budget_lines_gender_segment
                CHECK (gender_segment IN ('ALL', 'MALE', 'FEMALE')),
            DROP CONSTRAINT IF EXISTS chk_budget_lines_rate_mode,
            ADD CONSTRAINT chk_budget_lines_rate_mode
                CHECK (rate_mode IN ('DIRECT_AMOUNT', 'PER_STUDENT_MONTHLY')),
            DROP CONSTRAINT IF EXISTS chk_budget_lines_fx_to_usd,
            ADD CONSTRAINT chk_budget_lines_fx_to_usd
                CHECK (fx_rate_to_usd > 0),
            DROP CONSTRAINT IF EXISTS chk_budget_lines_headcount,
            ADD CONSTRAINT chk_budget_lines_headcount
                CHECK (planned_headcount IS NULL OR planned_headcount >= 0);

        -- Backfill existing legacy rows cleanly without altering their planned_amount
        UPDATE budget_lines bl
        SET
            line_name_ar = COALESCE(NULLIF(bl.line_name_ar, ''), NULLIF(bl.line_description_ar, ''), bl.category),
            line_name_en = COALESCE(NULLIF(bl.line_name_en, ''), NULLIF(bl.line_description_en, ''), bl.category),
            fiscal_year_label = COALESCE(
                (SELECT ay.code FROM academic_years ay WHERE ay.id = bl.academic_year_id LIMIT 1),
                bl.fiscal_year_label,
                '2026-2027'
            ),
            gender_segment = CASE
                WHEN UPPER(COALESCE(bl.gender_scope, 'ALL')) IN ('MALE', 'FEMALE', 'ALL')
                    THEN UPPER(COALESCE(bl.gender_scope, 'ALL'))
                ELSE 'ALL'
            END,
            budget_category = CASE
                WHEN bl.gl_code LIKE '4%' OR UPPER(bl.category) LIKE '%REVENUE%' OR UPPER(bl.category) LIKE '%TUITION%'
                    THEN 'REVENUE_TUITION'
                WHEN UPPER(bl.cost_class) = 'CAPEX' OR UPPER(bl.category) LIKE '%CAPEX%' OR UPPER(bl.category) LIKE '%PROCUREMENT%'
                    THEN 'PROCUREMENT_CAPEX'
                WHEN bl.gl_code LIKE '51%' OR UPPER(bl.category) LIKE '%PAYROLL%' OR UPPER(bl.category) LIKE '%SALAR%' OR UPPER(bl.category) LIKE '%WAGE%'
                    THEN 'PAYROLL_WAGES'
                ELSE 'OPERATING_EXPENSES'
            END,
            monthly_amounts_json = CASE
                WHEN bl.annual_total = 0 AND bl.planned_amount > 0 THEN
                    jsonb_set(
                        '{"1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6": 0, "7": 0, "8": 0, "9": 0, "10": 0, "11": 0, "12": 0}'::jsonb,
                        ARRAY[GREATEST(1, LEAST(12, COALESCE(bl.month_num, 1)))::text],
                        to_jsonb(bl.planned_amount)
                    )
                ELSE bl.monthly_amounts_json
            END,
            h1_total = CASE
                WHEN bl.annual_total = 0 AND bl.planned_amount > 0 THEN
                    CASE WHEN COALESCE(bl.month_num, 1) <= 6 THEN bl.planned_amount ELSE 0.00 END
                ELSE bl.h1_total
            END,
            h2_total = CASE
                WHEN bl.annual_total = 0 AND bl.planned_amount > 0 THEN
                    CASE WHEN COALESCE(bl.month_num, 1) > 6 THEN bl.planned_amount ELSE 0.00 END
                ELSE bl.h2_total
            END,
            annual_total = CASE
                WHEN bl.annual_total = 0 AND bl.planned_amount > 0 THEN bl.planned_amount
                ELSE bl.annual_total
            END,
            fx_rate_to_usd = CASE
                WHEN bl.fx_rate_used > 1 THEN ROUND(bl.fx_rate_used, 4)
                ELSE 530.0000
            END,
            annual_total_usd = CASE
                WHEN bl.annual_total = 0 AND bl.planned_amount > 0 THEN
                    CASE
                        WHEN UPPER(bl.currency_code) = 'USD' THEN bl.planned_amount
                        ELSE ROUND(bl.planned_amount / (CASE WHEN bl.fx_rate_used > 1 THEN bl.fx_rate_used ELSE 530.0000 END), 2)
                    END
                ELSE bl.annual_total_usd
            END;

        CREATE INDEX IF NOT EXISTS idx_budget_lines_fiscal_cat
            ON budget_lines (fiscal_year_label, budget_category, campus_id);

        CREATE INDEX IF NOT EXISTS idx_budget_lines_program_grade
            ON budget_lines (program_grade_id)
            WHERE program_grade_id IS NOT NULL;

        DROP TRIGGER IF EXISTS trg_audit_budget_lines ON budget_lines;
        CREATE TRIGGER trg_audit_budget_lines
            AFTER INSERT OR UPDATE OR DELETE ON budget_lines
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 2. Founding CapEx & Capital Recovery Schedule (`founding_capex_recovery_items`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS founding_capex_recovery_items (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id               UUID REFERENCES campuses(id) ON DELETE SET NULL,
            fiscal_year_label       VARCHAR(32) NOT NULL DEFAULT '2026-2027',
            item_name_ar            VARCHAR(240) NOT NULL,
            item_name_en            VARCHAR(240),
            funded_from_capital     NUMERIC(16, 2) NOT NULL DEFAULT 0.00 CHECK (funded_from_capital >= 0),
            funded_from_revenue     NUMERIC(16, 2) NOT NULL DEFAULT 0.00 CHECK (funded_from_revenue >= 0),
            total_cost              NUMERIC(16, 2) NOT NULL DEFAULT 0.00 CHECK (total_cost >= 0),
            recovery_years          NUMERIC(5, 2) NOT NULL DEFAULT 5.00 CHECK (recovery_years > 0),
            annual_recovery_target  NUMERIC(16, 2) NOT NULL DEFAULT 0.00 CHECK (annual_recovery_target >= 0),
            recovered_to_date       NUMERIC(16, 2) NOT NULL DEFAULT 0.00 CHECK (recovered_to_date >= 0),
            asset_id                UUID REFERENCES fixed_assets(id) ON DELETE SET NULL,
            notes                   TEXT,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_founding_capex_recovery_fy
            ON founding_capex_recovery_items (fiscal_year_label, campus_id, created_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_founding_capex_recovery_items ON founding_capex_recovery_items;
        CREATE TRIGGER trg_audit_founding_capex_recovery_items
            AFTER INSERT OR UPDATE OR DELETE ON founding_capex_recovery_items
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 3. Backfill RBAC Permissions for Budgets & Founding CapEx Recovery
        -- ------------------------------------------------------------------
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (
            VALUES
                ('PRINCIPAL', 'finance.budgets.read'),
                ('PRINCIPAL', 'finance.budgets.write'),
                ('PRINCIPAL', 'finance.capex_recovery.read'),
                ('PRINCIPAL', 'finance.capex_recovery.write'),
                ('FINANCE_MANAGER', 'finance.budgets.read'),
                ('FINANCE_MANAGER', 'finance.budgets.write'),
                ('FINANCE_MANAGER', 'finance.capex_recovery.read'),
                ('FINANCE_MANAGER', 'finance.capex_recovery.write'),
                ('ACCOUNTANT', 'finance.budgets.read'),
                ('ACCOUNTANT', 'finance.budgets.write'),
                ('ACCOUNTANT', 'finance.capex_recovery.read'),
                ('ACCOUNTANT', 'finance.capex_recovery.write'),
                ('ACADEMIC_COORDINATOR', 'finance.budgets.read')
        ) AS p(role_code, perm)
        WHERE r.code = p.role_code
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_founding_capex_recovery_items ON founding_capex_recovery_items;
        DROP TABLE IF EXISTS founding_capex_recovery_items;
        DROP TRIGGER IF EXISTS trg_audit_budget_lines ON budget_lines;
        DROP INDEX IF EXISTS idx_budget_lines_program_grade;
        DROP INDEX IF EXISTS idx_budget_lines_fiscal_cat;
        """
    )
