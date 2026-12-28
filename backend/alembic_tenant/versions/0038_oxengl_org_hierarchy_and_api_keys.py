"""Platform Refinement Phase P9: OxenGL Enterprise Org Hierarchy & Tenant Scoped API Keys.

Revision ID: 0038_oxengl_org_hierarchy_and_api_keys
Revises: 0037_tenant_payment_methods_and_payment_submissions
Create Date: 2026-12-28

Schema additions in each isolated tenant database (`tenant_{slug}`):
  1. `org_units`:
       Self-referencing Enterprise Organizational Management tree supporting sector-aware
       hierarchies (HQ / University Presidency -> Campuses/Branches -> Faculties/Stages ->
       Academic/Admin Departments -> Cost Centers).
  2. `tenant_api_keys`:
       Scoped SHA-256 hashed API keys (`eduerp_live_...`) with expiration, IP/last-used
       telemetry, and instant revocation.
  3. Extended `school_branding_settings` columns:
       `logo_scale_pct`, `sidebar_tone_preset`, `sidebar_bg_hex`, `org_legal_metadata`.
  4. Attach immutable `record_row_audit_event()` triggers to `org_units` and `tenant_api_keys`.
  5. Backfill governance permissions (`admin.settings.read`, `admin.settings.write`,
     `admin.org.manage`, `admin.api_keys.manage`) to administrative roles.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0038_oxengl_org_hierarchy_and_api_keys"
down_revision: Union[str, None] = "0037_tenant_payment_methods_and_payment_submissions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Extend `school_branding_settings` for OxenGL Branding Studio
        -- ------------------------------------------------------------------
        ALTER TABLE school_branding_settings
            ADD COLUMN IF NOT EXISTS logo_scale_pct INTEGER NOT NULL DEFAULT 100,
            ADD COLUMN IF NOT EXISTS sidebar_tone_preset VARCHAR(32) NOT NULL DEFAULT 'edu_midnight',
            ADD COLUMN IF NOT EXISTS sidebar_bg_hex VARCHAR(16),
            ADD COLUMN IF NOT EXISTS org_legal_metadata JSONB NOT NULL DEFAULT '{}'::jsonb;

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_school_branding_logo_scale_pct'
            ) THEN
                ALTER TABLE school_branding_settings
                    ADD CONSTRAINT ck_school_branding_logo_scale_pct
                    CHECK (logo_scale_pct >= 50 AND logo_scale_pct <= 150);
            END IF;
        END $$;

        -- ------------------------------------------------------------------
        -- 2. Enterprise Organizational Hierarchy (`org_units`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS org_units (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            parent_id           UUID REFERENCES org_units(id) ON DELETE RESTRICT,
            unit_type           VARCHAR(32) NOT NULL
                                CHECK (unit_type IN (
                                    'HEADQUARTERS',
                                    'CAMPUS_BRANCH',
                                    'FACULTY_STAGE',
                                    'ACADEMIC_DEPT',
                                    'ADMIN_DEPT',
                                    'COST_CENTER'
                                )),
            code                VARCHAR(64) NOT NULL UNIQUE,
            name_ar             VARCHAR(200) NOT NULL,
            name_en             VARCHAR(200) NOT NULL,
            campus_id           UUID REFERENCES campuses(id) ON DELETE SET NULL,
            faculty_id          UUID REFERENCES university_faculties(id) ON DELETE SET NULL,
            manager_user_id     UUID REFERENCES users(id) ON DELETE SET NULL,
            cost_center_code    VARCHAR(64),
            phone               VARCHAR(64),
            email               VARCHAR(160),
            location_text       TEXT,
            is_active           BOOLEAN NOT NULL DEFAULT TRUE,
            sort_order          INTEGER NOT NULL DEFAULT 100,
            metadata_json       JSONB NOT NULL DEFAULT '{}'::jsonb
                                CHECK (jsonb_typeof(metadata_json) = 'object'),
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT ck_org_units_no_self_parent CHECK (parent_id IS NULL OR parent_id <> id)
        );

        CREATE INDEX IF NOT EXISTS idx_org_units_parent_sort
            ON org_units (parent_id, sort_order, code);
        CREATE INDEX IF NOT EXISTS idx_org_units_type_active
            ON org_units (unit_type, is_active);

        -- ------------------------------------------------------------------
        -- 3. Scoped Tenant API Keys (`tenant_api_keys`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS tenant_api_keys (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            name                VARCHAR(160) NOT NULL,
            key_prefix          VARCHAR(32) NOT NULL,
            key_hash            VARCHAR(64) NOT NULL UNIQUE,
            scopes              JSONB NOT NULL DEFAULT '[]'::jsonb
                                CHECK (jsonb_typeof(scopes) = 'array'),
            expires_at          TIMESTAMPTZ,
            last_used_at        TIMESTAMPTZ,
            last_used_ip        VARCHAR(64),
            is_active           BOOLEAN NOT NULL DEFAULT TRUE,
            created_by_user_id  UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            revoked_at          TIMESTAMPTZ
        );

        CREATE INDEX IF NOT EXISTS idx_tenant_api_keys_active_created
            ON tenant_api_keys (is_active, created_at DESC);

        -- ------------------------------------------------------------------
        -- 4. Attach Immutable Audit Triggers (`record_row_audit_event`)
        -- ------------------------------------------------------------------
        DO $$
        DECLARE
            tbl TEXT;
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                FOREACH tbl IN ARRAY ARRAY['org_units', 'tenant_api_keys']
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
        -- 5. Backfill Governance RBAC Permissions
        -- ------------------------------------------------------------------
        DO $$
        BEGIN
            IF to_regclass('public.permissions') IS NOT NULL
               AND to_regclass('public.roles') IS NOT NULL
               AND to_regclass('public.role_permissions') IS NOT NULL THEN
                INSERT INTO permissions (code, module, description)
                VALUES
                    ('admin.settings.read', 'admin', 'View tenant settings, custom domains & telemetry'),
                    ('admin.settings.write', 'admin', 'Manage tenant settings, branding & custom domains'),
                    ('admin.org.manage', 'admin', 'Manage enterprise organizational hierarchy tree'),
                    ('admin.api_keys.manage', 'admin', 'Issue and revoke scoped tenant API keys')
                ON CONFLICT (code) DO NOTHING;

                INSERT INTO role_permissions (role_id, permission_id)
                SELECT r.id, p.id
                FROM roles r
                CROSS JOIN permissions p
                WHERE r.code IN ('SCHOOL_ADMIN', 'SUPER_ADMIN', 'PRINCIPAL', 'ADMIN', 'OWNER')
                  AND p.code IN (
                      'admin.settings.read',
                      'admin.settings.write',
                      'admin.org.manage',
                      'admin.api_keys.manage'
                  )
                ON CONFLICT DO NOTHING;
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_tenant_api_keys ON tenant_api_keys;
        DROP TRIGGER IF EXISTS trg_audit_org_units ON org_units;

        DROP INDEX IF EXISTS idx_tenant_api_keys_active_created;
        DROP TABLE IF EXISTS tenant_api_keys;

        DROP INDEX IF EXISTS idx_org_units_type_active;
        DROP INDEX IF EXISTS idx_org_units_parent_sort;
        DROP TABLE IF EXISTS org_units;

        ALTER TABLE school_branding_settings
            DROP CONSTRAINT IF EXISTS ck_school_branding_logo_scale_pct,
            DROP COLUMN IF EXISTS org_legal_metadata,
            DROP COLUMN IF EXISTS sidebar_bg_hex,
            DROP COLUMN IF EXISTS sidebar_tone_preset,
            DROP COLUMN IF EXISTS logo_scale_pct;
        """
    )
