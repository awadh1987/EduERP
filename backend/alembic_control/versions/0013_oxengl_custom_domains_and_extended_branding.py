"""Control Plane Migration 0013: OxenGL Custom Domains Registry & Extended Tenant Branding.

Revision ID: 0013_oxengl_custom_domains_and_extended_branding
Revises: 0012_platform_client_releases
Create Date: 2026-12-28

Additions in `erp_control_plane`:
  1. `tenant_custom_domains` table mapping verified custom FQDNs to tenants with DNS/SSL telemetry.
  2. Extended branding & legal identity columns on `tenants`:
       `logo_scale_pct`, `favicon_url`, `sidebar_tone_preset`, `sidebar_bg_hex`,
       `stamp_image_url`, `org_legal_metadata`.
  3. Upgrades default `platform_branding` singleton row from legacy placeholder SVG to
     the official Royal-Indigo Education ERP crest and icons when unmodified.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0013_oxengl_custom_domains_and_extended_branding"
down_revision: Union[str, None] = "0012_platform_client_releases"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- 1. Multi-Domain Registry (`tenant_custom_domains`)
        CREATE TABLE IF NOT EXISTS tenant_custom_domains (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id           UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            domain              VARCHAR(255) NOT NULL,
            is_primary          BOOLEAN NOT NULL DEFAULT FALSE,
            verification_token  VARCHAR(128) NOT NULL,
            dns_status          VARCHAR(24) NOT NULL DEFAULT 'PENDING'
                                CHECK (dns_status IN ('PENDING', 'VERIFIED', 'FAILED')),
            ssl_status          VARCHAR(24) NOT NULL DEFAULT 'PENDING'
                                CHECK (ssl_status IN ('PENDING', 'ACTIVE', 'ERROR')),
            verified_at         TIMESTAMPTZ,
            last_checked_at     TIMESTAMPTZ,
            last_error          TEXT,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT ck_tenant_custom_domains_lower CHECK (domain = LOWER(domain))
        );

        CREATE UNIQUE INDEX IF NOT EXISTS uq_tenant_custom_domains_domain
            ON tenant_custom_domains (LOWER(domain));
        CREATE INDEX IF NOT EXISTS idx_tenant_custom_domains_tenant
            ON tenant_custom_domains (tenant_id, is_primary DESC, created_at DESC);

        -- Backfill any existing tenants.custom_domain into tenant_custom_domains
        INSERT INTO tenant_custom_domains (
            tenant_id, domain, is_primary, verification_token, dns_status, ssl_status, verified_at
        )
        SELECT
            t.id,
            LOWER(TRIM(t.custom_domain)),
            TRUE,
            COALESCE(NULLIF(t.custom_domain_verification_token, ''), 'eduerp-verify-' || SUBSTRING(t.id::text, 1, 12)),
            CASE
                WHEN COALESCE(t.custom_domain_verified, FALSE)
                  OR COALESCE(t.custom_domain_status, '') IN ('DNS_VERIFIED', 'TLS_ACTIVE')
                THEN 'VERIFIED'
                ELSE 'PENDING'
            END,
            CASE
                WHEN COALESCE(t.custom_domain_status, '') = 'TLS_ACTIVE'
                  OR COALESCE(t.custom_domain_tls_status, '') = 'ISSUED'
                THEN 'ACTIVE'
                ELSE 'PENDING'
            END,
            t.custom_domain_verified_at
        FROM tenants t
        WHERE t.custom_domain IS NOT NULL AND TRIM(t.custom_domain) <> ''
        ON CONFLICT DO NOTHING;

        -- 2. Extended Branding & Legal Identity Metadata on `tenants`
        ALTER TABLE tenants
            ADD COLUMN IF NOT EXISTS logo_scale_pct INTEGER NOT NULL DEFAULT 100,
            ADD COLUMN IF NOT EXISTS favicon_url TEXT,
            ADD COLUMN IF NOT EXISTS sidebar_tone_preset VARCHAR(32) NOT NULL DEFAULT 'edu_midnight',
            ADD COLUMN IF NOT EXISTS sidebar_bg_hex VARCHAR(16),
            ADD COLUMN IF NOT EXISTS stamp_image_url TEXT,
            ADD COLUMN IF NOT EXISTS org_legal_metadata JSONB NOT NULL DEFAULT '{}'::jsonb;

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_tenants_logo_scale_pct'
            ) THEN
                ALTER TABLE tenants
                    ADD CONSTRAINT ck_tenants_logo_scale_pct
                    CHECK (logo_scale_pct >= 50 AND logo_scale_pct <= 150);
            END IF;
        END $$;

        -- 3. Upgrade singleton platform_branding to official Royal-Indigo crest (confined under /media/platform/branding/)
        UPDATE platform_branding
        SET logo_light_url = '/media/platform/branding/eduerp-logo.png',
            logo_dark_url = COALESCE(logo_dark_url, '/media/platform/branding/eduerp-logo.png'),
            favicon_url = COALESCE(favicon_url, '/media/platform/branding/favicon.ico'),
            apple_touch_icon_url = COALESCE(apple_touch_icon_url, '/media/platform/branding/apple-touch-icon.png'),
            primary_color = CASE WHEN primary_color = '#1E3A8A' THEN '#3730A3' ELSE primary_color END,
            secondary_color = CASE WHEN secondary_color = '#0F766E' THEN '#1E1B4B' ELSE secondary_color END,
            accent_color = CASE WHEN accent_color = '#D97706' THEN '#6366F1' ELSE accent_color END,
            updated_at = NOW()
        WHERE id = 1
          AND (logo_light_url IS NULL OR logo_light_url = '/media/platform/branding/logo-light.svg');
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE tenants
            DROP CONSTRAINT IF EXISTS ck_tenants_logo_scale_pct,
            DROP COLUMN IF EXISTS org_legal_metadata,
            DROP COLUMN IF EXISTS stamp_image_url,
            DROP COLUMN IF EXISTS sidebar_bg_hex,
            DROP COLUMN IF EXISTS sidebar_tone_preset,
            DROP COLUMN IF EXISTS favicon_url,
            DROP COLUMN IF EXISTS logo_scale_pct;

        DROP INDEX IF EXISTS idx_tenant_custom_domains_tenant;
        DROP INDEX IF EXISTS uq_tenant_custom_domains_domain;
        DROP TABLE IF EXISTS tenant_custom_domains;
        """
    )
