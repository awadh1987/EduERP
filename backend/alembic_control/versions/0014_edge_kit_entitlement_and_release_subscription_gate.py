"""Control Plane Migration 0014: Campus Edge Entitlement & Client Release Subscription Gating (Phase P9.1).

Revision ID: 0014_edge_kit_entitlement_and_release_subscription_gate
Revises: 0013_oxengl_custom_domains_and_extended_branding
Create Date: 2026-12-28

Additions in `erp_control_plane`:
  1. `platform_client_releases.requires_active_subscription` (BOOLEAN NOT NULL DEFAULT TRUE)
     to flag native client packages (.apk / .exe) that require an active institution subscription.
  2. `tenants.edge_kit_entitled` (BOOLEAN NOT NULL DEFAULT FALSE) allowing Super-Admin to
     explicitly grant Campus Edge Server Kit entitlement per tenant.
  3. `edge_kit_issuance_logs` audit ledger recording every provisioned/renewed 14-day
     cryptographic Offline License Lease (`kit_jti`, tenant, issuer, expiry, and watermark SHA-256).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0014_edge_kit_entitlement_and_release_subscription_gate"
down_revision: Union[str, None] = "0013_oxengl_custom_domains_and_extended_branding"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- 1. Subscription requirement badge/toggle on client releases
        ALTER TABLE platform_client_releases
            ADD COLUMN IF NOT EXISTS requires_active_subscription BOOLEAN NOT NULL DEFAULT TRUE;

        -- 2. Explicit Super-Admin Campus Edge Kit entitlement flag per tenant
        ALTER TABLE tenants
            ADD COLUMN IF NOT EXISTS edge_kit_entitled BOOLEAN NOT NULL DEFAULT FALSE;

        -- 3. Cryptographic Campus Edge Kit & 14-day Offline License Lease issuance audit table
        CREATE TABLE IF NOT EXISTS edge_kit_issuance_logs (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id           UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            tenant_slug         VARCHAR(100) NOT NULL,
            kit_jti             VARCHAR(64) NOT NULL,
            action              VARCHAR(24) NOT NULL DEFAULT 'PROVISION'
                                CHECK (action IN ('PROVISION', 'RENEW', 'REVOKED')),
            plan_code           VARCHAR(64) NOT NULL,
            subscription_status VARCHAR(32) NOT NULL,
            issued_by_user_id   VARCHAR(64),
            issued_by_email     VARCHAR(255),
            kit_sha256          VARCHAR(64),
            issued_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            expires_at          TIMESTAMPTZ NOT NULL,
            revoked_at          TIMESTAMPTZ,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_edge_kit_issuance_tenant
            ON edge_kit_issuance_logs (tenant_id, created_at DESC);
        CREATE UNIQUE INDEX IF NOT EXISTS uq_edge_kit_issuance_jti
            ON edge_kit_issuance_logs (kit_jti);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS uq_edge_kit_issuance_jti;
        DROP INDEX IF EXISTS idx_edge_kit_issuance_tenant;
        DROP TABLE IF EXISTS edge_kit_issuance_logs;

        ALTER TABLE tenants
            DROP COLUMN IF EXISTS edge_kit_entitled;

        ALTER TABLE platform_client_releases
            DROP COLUMN IF EXISTS requires_active_subscription;
        """
    )
