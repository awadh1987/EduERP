"""Initialize Control Plane database schema (erp_control_plane).

Revision ID: 0001_init_control_plane
Revises: None
Create Date: 2026-12-24 06:00:00.000000

Tables created:
  - public_districts        (Ministry / Regional Directorate oversight hierarchy)
  - tenants                 (Isolated school PostgreSQL registry, custom domains,
                             external DB SSL mode, white-label branding & quotas)
  - tenant_subscriptions    (Commercial SaaS plan limits, feature gates & SMS credits)
  - global_user_directory   (Cross-tenant SSO / login discovery index)
  - platform_users          (Platform Super Admins, Support Staff & Ministry Auditors)
  - edge_sync_nodes         (Registered Campus Local Offline Edge servers)
  - tenant_migrations       (Fleet Alembic migration execution & version audit)
  - platform_audit_logs     (Immutable append-only control-plane security audit trail)
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0001_init_control_plane"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto";')

    # ------------------------------------------------------------------
    # 1. Public School Ministry / Regional District Hierarchy
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS public_districts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(40) UNIQUE NOT NULL,
            name_en VARCHAR(255) NOT NULL,
            name_ar VARCHAR(255) NOT NULL,
            parent_district_id UUID REFERENCES public_districts(id) ON DELETE SET NULL,
            region_level VARCHAR(30) NOT NULL DEFAULT 'DISTRICT'
                CHECK (region_level IN ('MINISTRY', 'GOVERNORATE', 'DISTRICT')),
            contact_email VARCHAR(255),
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    # ------------------------------------------------------------------
    # 2. Tenants Registry (Isolated Database-per-School Routing)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenants (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            slug VARCHAR(63) UNIQUE NOT NULL,
            custom_domain VARCHAR(255) UNIQUE,
            name_en VARCHAR(255) NOT NULL,
            name_ar VARCHAR(255) NOT NULL,
            institution_type VARCHAR(30) NOT NULL
                CHECK (institution_type IN ('K12', 'COLLEGE', 'MULTI_CAMPUS')),
            institution_sector VARCHAR(20) NOT NULL
                CHECK (institution_sector IN ('PRIVATE', 'PUBLIC')),
            deployment_mode VARCHAR(20) NOT NULL DEFAULT 'CLOUD'
                CHECK (deployment_mode IN ('CLOUD', 'SELF_HOSTED', 'HYBRID_EDGE')),
            db_provisioning_mode VARCHAR(30) NOT NULL DEFAULT 'MANAGED_CLUSTER'
                CHECK (db_provisioning_mode IN ('MANAGED_CLUSTER', 'EXTERNAL_DEDICATED')),
            district_id UUID REFERENCES public_districts(id) ON DELETE SET NULL,

            -- Isolated PostgreSQL connection parameters (password encrypted with AES-256 Fernet)
            db_host VARCHAR(255) NOT NULL,
            db_port INT NOT NULL DEFAULT 5432 CHECK (db_port BETWEEN 1 AND 65535),
            db_name VARCHAR(100) UNIQUE NOT NULL,
            db_user VARCHAR(100) NOT NULL,
            db_password_encrypted TEXT NOT NULL,
            db_ssl_mode VARCHAR(20) NOT NULL DEFAULT 'prefer'
                CHECK (db_ssl_mode IN ('disable', 'allow', 'prefer', 'require', 'verify-ca', 'verify-full')),

            -- Lifecycle & feature configuration
            status VARCHAR(20) NOT NULL DEFAULT 'PROVISIONING'
                CHECK (status IN ('PROVISIONING', 'ACTIVE', 'SUSPENDED', 'ARCHIVED')),
            enabled_modules JSONB NOT NULL DEFAULT '{"lms": true, "transport": true, "library": true, "inventory": true, "hr": true, "public_school_mode": false}'::jsonb,
            default_locale VARCHAR(5) NOT NULL DEFAULT 'ar'
                CHECK (default_locale IN ('ar', 'en')),
            timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Aden',
            currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',

            -- White-label pre-login branding & storage quota
            hide_platform_branding BOOLEAN NOT NULL DEFAULT FALSE,
            storage_quota_mb INT NOT NULL DEFAULT 5120 CHECK (storage_quota_mb >= 256),
            branding_config JSONB NOT NULL DEFAULT '{
                "brand_name_en": null,
                "brand_name_ar": null,
                "logo_light_url": "/assets/default-school-logo.svg",
                "logo_dark_url": "/assets/default-school-logo-dark.svg",
                "favicon_url": "/assets/default-favicon.ico",
                "apple_touch_icon_url": "/assets/default-touch-icon.png",
                "login_banner_url": null,
                "primary_color": "#1E3A8A",
                "secondary_color": "#0D9488",
                "accent_color": "#D97706",
                "support_email": null,
                "support_phone": null
            }'::jsonb,

            schema_version VARCHAR(64),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_tenants_status
            ON tenants (status);
        CREATE INDEX IF NOT EXISTS idx_tenants_custom_domain
            ON tenants (LOWER(custom_domain))
            WHERE custom_domain IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_tenants_district
            ON tenants (district_id)
            WHERE district_id IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 3. Tenant Subscriptions, Feature Gates & Quotas
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_subscriptions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            plan_code VARCHAR(50) NOT NULL DEFAULT 'STANDARD',
            max_students INT NOT NULL DEFAULT 500 CHECK (max_students > 0),
            max_campuses INT NOT NULL DEFAULT 1 CHECK (max_campuses > 0),
            custom_domain_allowed BOOLEAN NOT NULL DEFAULT FALSE,
            external_db_allowed BOOLEAN NOT NULL DEFAULT FALSE,
            white_label_allowed BOOLEAN NOT NULL DEFAULT FALSE,
            sms_credits_balance INT NOT NULL DEFAULT 0 CHECK (sms_credits_balance >= 0),
            valid_until DATE NOT NULL,
            billing_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
                CHECK (billing_status IN ('TRIAL', 'ACTIVE', 'PAST_DUE', 'CANCELLED', 'EXPIRED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_tenant_subscriptions_tenant
            ON tenant_subscriptions (tenant_id, billing_status);
        """
    )

    # ------------------------------------------------------------------
    # 4. Global User Directory (Cross-Tenant SSO / Mobile Discovery)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS global_user_directory (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            identifier VARCHAR(255) NOT NULL,
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            role_summary VARCHAR(50) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (identifier, tenant_id)
        );

        CREATE INDEX IF NOT EXISTS idx_global_user_directory_identifier
            ON global_user_directory (LOWER(identifier));
        """
    )

    # ------------------------------------------------------------------
    # 5. Platform Users (SaaS Super Admins, Support & Ministry Auditors)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_users (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            email VARCHAR(255) UNIQUE NOT NULL,
            phone VARCHAR(50) UNIQUE,
            password_hash TEXT NOT NULL,
            full_name_en VARCHAR(255) NOT NULL,
            full_name_ar VARCHAR(255) NOT NULL,
            platform_role VARCHAR(30) NOT NULL DEFAULT 'SUPPORT_ENGINEER'
                CHECK (platform_role IN ('PLATFORM_SUPER_ADMIN', 'SUPPORT_ENGINEER', 'BILLING_ADMIN', 'MINISTRY_AUDITOR')),
            assigned_district_id UUID REFERENCES public_districts(id) ON DELETE SET NULL,
            mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            mfa_secret_encrypted TEXT,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            last_login_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_platform_users_role
            ON platform_users (platform_role, is_active);
        """
    )

    # ------------------------------------------------------------------
    # 6. Edge Sync Nodes (Campus Local Offline Servers)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS edge_sync_nodes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            node_identifier VARCHAR(64) NOT NULL,
            campus_code VARCHAR(30) NOT NULL DEFAULT 'MAIN',
            sequence_prefix VARCHAR(20) NOT NULL,
            sync_token_hash TEXT NOT NULL,
            software_version VARCHAR(40),
            last_pulled_seq BIGINT NOT NULL DEFAULT 0,
            last_pushed_seq BIGINT NOT NULL DEFAULT 0,
            last_heartbeat_at TIMESTAMPTZ,
            last_ip INET,
            status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('PENDING', 'ACTIVE', 'PAUSED', 'REVOKED')),
            metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (tenant_id, node_identifier),
            UNIQUE (tenant_id, sequence_prefix)
        );

        CREATE INDEX IF NOT EXISTS idx_edge_sync_nodes_tenant_status
            ON edge_sync_nodes (tenant_id, status);
        """
    )

    # ------------------------------------------------------------------
    # 7. Fleet Tenant Migration Tracking
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_migrations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            from_revision VARCHAR(64),
            to_revision VARCHAR(64) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'RUNNING'
                CHECK (status IN ('RUNNING', 'SUCCEEDED', 'FAILED', 'ROLLED_BACK')),
            duration_ms INT,
            error_message TEXT,
            executed_by UUID REFERENCES platform_users(id) ON DELETE SET NULL,
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            finished_at TIMESTAMPTZ
        );

        CREATE INDEX IF NOT EXISTS idx_tenant_migrations_tenant
            ON tenant_migrations (tenant_id, started_at DESC);
        """
    )

    # ------------------------------------------------------------------
    # 8. Platform Audit Logs (Immutable Append-Only Control Plane Audit)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_audit_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            actor_platform_user_id UUID REFERENCES platform_users(id) ON DELETE SET NULL,
            actor_label VARCHAR(150),
            actor_ip INET,
            tenant_id UUID REFERENCES tenants(id) ON DELETE SET NULL,
            action VARCHAR(60) NOT NULL,
            resource_type VARCHAR(60) NOT NULL,
            resource_id VARCHAR(100),
            reason TEXT,
            old_values JSONB,
            new_values JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_platform_audit_logs_tenant
            ON platform_audit_logs (tenant_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_platform_audit_logs_actor
            ON platform_audit_logs (actor_platform_user_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_platform_audit_logs_action
            ON platform_audit_logs (action, created_at DESC);

        CREATE OR REPLACE FUNCTION prevent_platform_audit_modification()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'platform_audit_logs is append-only; UPDATE and DELETE operations are forbidden.';
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_platform_audit_logs_immutable ON platform_audit_logs;
        CREATE TRIGGER trg_platform_audit_logs_immutable
            BEFORE UPDATE OR DELETE ON platform_audit_logs
            FOR EACH ROW
            EXECUTE FUNCTION prevent_platform_audit_modification();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_platform_audit_logs_immutable ON platform_audit_logs;")
    op.execute("DROP FUNCTION IF EXISTS prevent_platform_audit_modification();")
    op.execute("DROP TABLE IF EXISTS platform_audit_logs CASCADE;")
    op.execute("DROP TABLE IF EXISTS tenant_migrations CASCADE;")
    op.execute("DROP TABLE IF EXISTS edge_sync_nodes CASCADE;")
    op.execute("DROP TABLE IF EXISTS platform_users CASCADE;")
    op.execute("DROP TABLE IF EXISTS global_user_directory CASCADE;")
    op.execute("DROP TABLE IF EXISTS tenant_subscriptions CASCADE;")
    op.execute("DROP TABLE IF EXISTS tenants CASCADE;")
    op.execute("DROP TABLE IF EXISTS public_districts CASCADE;")
