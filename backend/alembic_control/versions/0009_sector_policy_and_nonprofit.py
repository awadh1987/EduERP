"""Allow NON_PROFIT sector and add workspace_policy_json on tenants (Phase S1).

Revision ID: 0009_sector_policy_and_nonprofit
Revises: 0008_expanded_institution_types
Create Date: 2026-12-27
"""
from __future__ import annotations

from alembic import op

revision = "0009_sector_policy_and_nonprofit"
down_revision = "0008_expanded_institution_types"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- 1. Expand tenants.institution_sector to support NON_PROFIT alongside PRIVATE & PUBLIC
        DO $$
        DECLARE
            c_name text;
        BEGIN
            FOR c_name IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'tenants'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%institution_sector%'
            LOOP
                EXECUTE format('ALTER TABLE tenants DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE tenants
            ADD CONSTRAINT tenants_institution_sector_check
            CHECK (institution_sector IN ('PRIVATE', 'PUBLIC', 'NON_PROFIT'));

        -- 2. Add Super Admin workspace_policy_json override column on tenants
        ALTER TABLE tenants
            ADD COLUMN IF NOT EXISTS workspace_policy_json JSONB NOT NULL DEFAULT '{}'::jsonb;

        CREATE INDEX IF NOT EXISTS idx_tenants_inst_type_sector
            ON tenants (institution_type, institution_sector);

        -- 3. Expand tenant_registrations.institution_sector to support NON_PROFIT
        DO $$
        DECLARE
            c_name text;
        BEGIN
            FOR c_name IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'tenant_registrations'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%institution_sector%'
            LOOP
                EXECUTE format('ALTER TABLE tenant_registrations DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE tenant_registrations
            ADD CONSTRAINT tenant_registrations_institution_sector_check
            CHECK (institution_sector IN ('PRIVATE', 'PUBLIC', 'NON_PROFIT'));

        -- 4. Expand saas_plans.sector_scope to support NON_PROFIT & ALL
        DO $$
        DECLARE
            c_name text;
        BEGIN
            FOR c_name IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'saas_plans'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%sector_scope%'
            LOOP
                EXECUTE format('ALTER TABLE saas_plans DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE saas_plans
            ADD CONSTRAINT saas_plans_sector_scope_check
            CHECK (sector_scope IN ('PRIVATE', 'PUBLIC', 'NON_PROFIT', 'BOTH', 'ALL'));
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE tenants SET institution_sector = 'PRIVATE' WHERE institution_sector = 'NON_PROFIT';
        UPDATE tenant_registrations SET institution_sector = 'PRIVATE' WHERE institution_sector = 'NON_PROFIT';
        UPDATE saas_plans SET sector_scope = 'BOTH' WHERE sector_scope IN ('NON_PROFIT', 'ALL');

        DROP INDEX IF EXISTS idx_tenants_inst_type_sector;
        ALTER TABLE tenants DROP COLUMN IF EXISTS workspace_policy_json;

        ALTER TABLE tenants DROP CONSTRAINT IF EXISTS tenants_institution_sector_check;
        ALTER TABLE tenants
            ADD CONSTRAINT tenants_institution_sector_check
            CHECK (institution_sector IN ('PRIVATE', 'PUBLIC'));

        ALTER TABLE tenant_registrations DROP CONSTRAINT IF EXISTS tenant_registrations_institution_sector_check;
        ALTER TABLE tenant_registrations
            ADD CONSTRAINT tenant_registrations_institution_sector_check
            CHECK (institution_sector IN ('PRIVATE', 'PUBLIC'));

        ALTER TABLE saas_plans DROP CONSTRAINT IF EXISTS saas_plans_sector_scope_check;
        ALTER TABLE saas_plans
            ADD CONSTRAINT saas_plans_sector_scope_check
            CHECK (sector_scope IN ('PRIVATE', 'PUBLIC', 'BOTH'));
        """
    )
