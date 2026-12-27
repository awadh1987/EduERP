"""Tenant School Landing Panoramic Motion & PowerPoint Slide Deck Config (Phase E9.1).

Revision ID: 0015_tenant_landing_motion
Revises: 0014_enterprise_approval_engine
Create Date: 2026-12-26 16:06:00.000000

Extends school_landing_pages in every isolated tenant database with:
  - `landing_motion_config JSONB NOT NULL DEFAULT '{}'::jsonb`
  - `chk_school_landing_motion_is_object` CHECK constraint
  - Immutable `audit_logs` trigger (`trg_audit_school_landing_pages`) using the
    existing `record_row_audit_event()` function.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0015_tenant_landing_motion"
down_revision: Union[str, None] = "0014_enterprise_approval_engine"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE school_landing_pages
            ADD COLUMN IF NOT EXISTS landing_motion_config JSONB NOT NULL DEFAULT '{}'::jsonb;
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_school_landing_motion_is_object'
            ) THEN
                ALTER TABLE school_landing_pages
                    ADD CONSTRAINT chk_school_landing_motion_is_object
                    CHECK (jsonb_typeof(landing_motion_config) = 'object');
            END IF;
        END $$;
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                DROP TRIGGER IF EXISTS trg_audit_school_landing_pages ON school_landing_pages;
                CREATE TRIGGER trg_audit_school_landing_pages
                    AFTER INSERT OR UPDATE OR DELETE ON school_landing_pages
                    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_school_landing_pages ON school_landing_pages;
        """
    )
    op.execute(
        """
        ALTER TABLE school_landing_pages
            DROP CONSTRAINT IF EXISTS chk_school_landing_motion_is_object;
        """
    )
    op.execute(
        """
        ALTER TABLE school_landing_pages
            DROP COLUMN IF EXISTS landing_motion_config;
        """
    )
