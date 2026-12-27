"""External PostgreSQL Host Setup, Pool Sizing, CA Cert Encryption & Custom Domain Verification.

Revision ID: 0002_external_db_and_domains
Revises: 0001_init_control_plane
Create Date: 2026-12-26 11:00:00.000000

Extends erp_control_plane:
  - tenants: adds encrypted CA cert, pool sizing, PgBouncer statement_cache_size,
             probe latency/timestamps, credential rotation timestamp, managed-DB
             rollback snapshot, and on-demand custom domain CNAME + TLS status fields.
  - tenant_db_connection_probes: append-only diagnostic history for external DB tests.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0002_external_db_and_domains"
down_revision: Union[str, None] = "0001_init_control_plane"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Extend tenants with External DB & Custom Domain Verification columns
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE tenants
            ADD COLUMN IF NOT EXISTS db_ca_cert_encrypted TEXT,
            ADD COLUMN IF NOT EXISTS db_pool_size INT NOT NULL DEFAULT 10
                CHECK (db_pool_size BETWEEN 2 AND 100),
            ADD COLUMN IF NOT EXISTS db_max_overflow INT NOT NULL DEFAULT 10
                CHECK (db_max_overflow BETWEEN 0 AND 100),
            ADD COLUMN IF NOT EXISTS db_statement_cache_size INT NOT NULL DEFAULT 0
                CHECK (db_statement_cache_size = 0),
            ADD COLUMN IF NOT EXISTS db_last_probe_latency_ms INT,
            ADD COLUMN IF NOT EXISTS db_last_probe_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS db_credentials_rotated_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS db_managed_backup_config JSONB,
            ADD COLUMN IF NOT EXISTS custom_domain_cname_target VARCHAR(255),
            ADD COLUMN IF NOT EXISTS custom_domain_verified BOOLEAN NOT NULL DEFAULT FALSE,
            ADD COLUMN IF NOT EXISTS custom_domain_tls_status VARCHAR(30) NOT NULL DEFAULT 'PENDING'
                CHECK (custom_domain_tls_status IN ('PENDING', 'ISSUED', 'RENEWING', 'FAILED', 'NOT_CONFIGURED')),
            ADD COLUMN IF NOT EXISTS custom_domain_checked_at TIMESTAMPTZ;
        """
    )

    # ------------------------------------------------------------------
    # 2. Append-Only External DB Connection Probes Audit Table
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_db_connection_probes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            probed_host VARCHAR(255) NOT NULL,
            probed_port INT NOT NULL,
            probed_db_name VARCHAR(100) NOT NULL,
            ssl_mode VARCHAR(20) NOT NULL,
            has_custom_ca_cert BOOLEAN NOT NULL DEFAULT FALSE,
            pool_size INT NOT NULL DEFAULT 10,
            max_overflow INT NOT NULL DEFAULT 10,
            statement_cache_size INT NOT NULL DEFAULT 0,
            reachable BOOLEAN NOT NULL DEFAULT FALSE,
            latency_ms INT,
            pg_version VARCHAR(120),
            error_message TEXT,
            actor_label VARCHAR(120) NOT NULL DEFAULT 'platform_super_admin',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_tenant_db_probes_tenant_created
            ON tenant_db_connection_probes (tenant_id, created_at DESC);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tenant_db_connection_probes;")
    op.execute(
        """
        ALTER TABLE tenants
            DROP COLUMN IF EXISTS custom_domain_checked_at,
            DROP COLUMN IF EXISTS custom_domain_tls_status,
            DROP COLUMN IF EXISTS custom_domain_verified,
            DROP COLUMN IF EXISTS custom_domain_cname_target,
            DROP COLUMN IF EXISTS db_managed_backup_config,
            DROP COLUMN IF EXISTS db_credentials_rotated_at,
            DROP COLUMN IF EXISTS db_last_probe_at,
            DROP COLUMN IF EXISTS db_last_probe_latency_ms,
            DROP COLUMN IF EXISTS db_statement_cache_size,
            DROP COLUMN IF EXISTS db_max_overflow,
            DROP COLUMN IF EXISTS db_pool_size,
            DROP COLUMN IF EXISTS db_ca_cert_encrypted;
        """
    )
