"""Tenant User Profiles, Avatar Confinement, Theme Preference & Password Reset Tokens (Phase E7.1).

Revision ID: 0012_user_profiles_and_security
Revises: 0011_ai_copilot_suite
Create Date: 2026-12-26 13:52:00.000000

Extends each isolated tenant database:
  1. users: adds avatar_url, theme_preference (default 'obsidian-midnight'),
     phone (ensured IF NOT EXISTS), and password_changed_at.
  2. password_reset_tokens: SHA-256 hashed single-use tokens with 15-minute expiry,
     channel tracking, and IP metadata for rate limiting & anti-enumeration.
  3. Row audit trigger on password_reset_tokens preserving audit_logs immutability.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0012_user_profiles_and_security"
down_revision: Union[str, None] = "0011_ai_copilot_suite"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Extend tenant users with Profile, Theme & Password Metadata
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE users
            ADD COLUMN IF NOT EXISTS avatar_url TEXT,
            ADD COLUMN IF NOT EXISTS theme_preference VARCHAR(40) NOT NULL DEFAULT 'obsidian-midnight',
            ADD COLUMN IF NOT EXISTS phone VARCHAR(50),
            ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ;
        """
    )

    # ------------------------------------------------------------------
    # 2. Hashed Single-Use Password Reset Tokens (15-Minute Expiry)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash CHAR(64) NOT NULL UNIQUE,
            otp_hash CHAR(64),
            channel VARCHAR(20) NOT NULL DEFAULT 'EMAIL'
                CHECK (channel IN ('EMAIL', 'SMS', 'WHATSAPP')),
            requested_ip VARCHAR(64),
            expires_at TIMESTAMPTZ NOT NULL,
            used_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_password_reset_tokens_user_active
            ON password_reset_tokens (user_id, expires_at DESC)
            WHERE used_at IS NULL;

        CREATE INDEX IF NOT EXISTS idx_password_reset_tokens_expires
            ON password_reset_tokens (expires_at);
        """
    )

    # ------------------------------------------------------------------
    # 3. Audit Trail Trigger (Preserves audit_logs Immutability)
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                DROP TRIGGER IF EXISTS trg_audit_password_reset_tokens ON password_reset_tokens;
                CREATE TRIGGER trg_audit_password_reset_tokens
                    AFTER INSERT OR UPDATE ON password_reset_tokens
                    FOR EACH ROW
                    EXECUTE FUNCTION record_row_audit_event();
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_password_reset_tokens ON password_reset_tokens;")
    op.execute("DROP TABLE IF EXISTS password_reset_tokens CASCADE;")
    op.execute(
        """
        ALTER TABLE users
            DROP COLUMN IF EXISTS password_changed_at,
            DROP COLUMN IF EXISTS theme_preference,
            DROP COLUMN IF EXISTS avatar_url;
        """
    )
