"""Stackable Credentials & Public Verification Upgrade Phase U3: Global Credential Registry.

Revision ID: 0010_global_credential_registry
Revises: 0009_sector_policy_and_nonprofit
Create Date: 2026-12-27

Creates `global_credential_registry` in `erp_control_plane` so public instant verification
(`/api/v1/public/credentials/verify` and `/verify`) works seamlessly on BOTH tenant subdomains
(`https://<slug>.edu-ye.online/verify`) AND the root platform domain (`https://edu-ye.online/verify`)
without exposing raw holder PII in the Control Plane.
"""
from __future__ import annotations

from alembic import op

revision = "0010_global_credential_registry"
down_revision = "0009_sector_policy_and_nonprofit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS global_credential_registry (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            verification_code VARCHAR(48) NOT NULL UNIQUE,
            tenant_id         UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            tenant_slug       VARCHAR(64) NOT NULL,
            credential_kind   VARCHAR(40) NOT NULL,
            holder_email_hash VARCHAR(128) NULL,
            issued_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            revoked_at        TIMESTAMPTZ NULL
        );

        CREATE INDEX IF NOT EXISTS idx_global_credential_registry_email_hash
            ON global_credential_registry (holder_email_hash)
            WHERE holder_email_hash IS NOT NULL;

        CREATE INDEX IF NOT EXISTS idx_global_credential_registry_tenant_slug
            ON global_credential_registry (tenant_slug, issued_at DESC);

        CREATE INDEX IF NOT EXISTS idx_global_credential_registry_tenant_id
            ON global_credential_registry (tenant_id, issued_at DESC);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS idx_global_credential_registry_tenant_id;
        DROP INDEX IF EXISTS idx_global_credential_registry_tenant_slug;
        DROP INDEX IF EXISTS idx_global_credential_registry_email_hash;
        DROP TABLE IF EXISTS global_credential_registry CASCADE;
        """
    )
