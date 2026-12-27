"""Platform Refinement Phase P4: User Profiles, Avatars, Password Recovery & Tenant SMTP Settings.

Revision ID: 0036_user_profiles_avatars_and_password_recovery
Revises: 0035_biometrics_attendance_deprivation_and_payroll_sync
Create Date: 2026-12-27

Schema additions in each isolated tenant database:
  1. Extend `users` with bilingual profile fields (`job_title_ar`, `job_title_en`, `bio_ar`, `bio_en`),
     hashed personal recovery key (`recovery_code_hash`, `recovery_code_updated_at`), and ensure
     `avatar_url`, `preferred_locale`, `must_change_password`, `last_login_at`, `password_changed_at`.
  2. Widen `audit_logs.action` to `VARCHAR(64)` so descriptive security audit actions persist cleanly.
  3. Create audited `user_password_reset_tokens` supporting `SELF_RESET`, `ADMIN_INVITE`, and
     `ADMIN_RESET` workflows with hashed single-use tokens, creator audit, and expiry.
  4. Create audited `tenant_smtp_settings` so each tenant can optionally configure its own outbound
     SMTP server (with encrypted password) when platform SMTP is not configured.
  5. Backfill RBAC permissions (`users.read`, `users.create`, `users.update`, `users.reset_password`,
     `roles.assign`) onto tenant roles.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0036_user_profiles_avatars_and_password_recovery"
down_revision: Union[str, None] = "0035_biometrics_attendance_deprivation_and_payroll_sync"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Extend `users` with Rich Bilingual Profile & Personal Recovery Key
        -- ------------------------------------------------------------------
        ALTER TABLE users
            ADD COLUMN IF NOT EXISTS avatar_url VARCHAR(512),
            ADD COLUMN IF NOT EXISTS job_title_ar VARCHAR(160),
            ADD COLUMN IF NOT EXISTS job_title_en VARCHAR(160),
            ADD COLUMN IF NOT EXISTS bio_ar TEXT,
            ADD COLUMN IF NOT EXISTS bio_en TEXT,
            ADD COLUMN IF NOT EXISTS preferred_locale VARCHAR(8) NOT NULL DEFAULT 'ar',
            ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE,
            ADD COLUMN IF NOT EXISTS recovery_code_hash VARCHAR(255),
            ADD COLUMN IF NOT EXISTS recovery_code_updated_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ;

        -- Ensure audit_logs.action accommodates full security action names
        ALTER TABLE audit_logs
            ALTER COLUMN action TYPE VARCHAR(64);

        -- ------------------------------------------------------------------
        -- 2. Audited `user_password_reset_tokens` (Self Reset, Admin Invite & Admin Reset)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS user_password_reset_tokens (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash          VARCHAR(128) NOT NULL UNIQUE,
            otp_hash            VARCHAR(128),
            purpose             VARCHAR(24) NOT NULL DEFAULT 'SELF_RESET'
                                CHECK (purpose IN ('SELF_RESET', 'ADMIN_INVITE', 'ADMIN_RESET')),
            channel             VARCHAR(20) NOT NULL DEFAULT 'EMAIL'
                                CHECK (channel IN ('EMAIL', 'SMS', 'WHATSAPP', 'LINK')),
            requested_ip        VARCHAR(64),
            expires_at          TIMESTAMPTZ NOT NULL,
            used_at             TIMESTAMPTZ,
            created_by_user_id  UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_user_password_reset_tokens_user_active
            ON user_password_reset_tokens (user_id, expires_at DESC)
            WHERE used_at IS NULL;

        CREATE INDEX IF NOT EXISTS idx_user_password_reset_tokens_expires
            ON user_password_reset_tokens (expires_at);

        DROP TRIGGER IF EXISTS trg_audit_user_password_reset_tokens ON user_password_reset_tokens;
        CREATE TRIGGER trg_audit_user_password_reset_tokens
            AFTER INSERT OR UPDATE OR DELETE ON user_password_reset_tokens
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 3. Per-Tenant Outbound SMTP Settings (`tenant_smtp_settings`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS tenant_smtp_settings (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            singleton_key       VARCHAR(32) NOT NULL UNIQUE DEFAULT 'default',
            host                VARCHAR(255) NOT NULL DEFAULT '',
            port                INTEGER NOT NULL DEFAULT 587 CHECK (port >= 1 AND port <= 65535),
            username            VARCHAR(255),
            password_encrypted  TEXT,
            from_email          VARCHAR(255),
            from_name           VARCHAR(160),
            use_tls             BOOLEAN NOT NULL DEFAULT TRUE,
            use_ssl             BOOLEAN NOT NULL DEFAULT FALSE,
            is_enabled          BOOLEAN NOT NULL DEFAULT FALSE,
            last_tested_at      TIMESTAMPTZ,
            last_test_status    VARCHAR(32),
            updated_by_user_id  UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        DROP TRIGGER IF EXISTS trg_audit_tenant_smtp_settings ON tenant_smtp_settings;
        CREATE TRIGGER trg_audit_tenant_smtp_settings
            AFTER INSERT OR UPDATE OR DELETE ON tenant_smtp_settings
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 4. Backfill RBAC Permissions (`users.*`, `roles.assign`)
        -- ------------------------------------------------------------------
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (
            VALUES
                ('SUPER_ADMIN', 'users.read'),
                ('SUPER_ADMIN', 'users.create'),
                ('SUPER_ADMIN', 'users.update'),
                ('SUPER_ADMIN', 'users.reset_password'),
                ('SUPER_ADMIN', 'roles.assign'),
                ('PRINCIPAL', 'users.read'),
                ('PRINCIPAL', 'users.create'),
                ('PRINCIPAL', 'users.update'),
                ('PRINCIPAL', 'users.reset_password'),
                ('PRINCIPAL', 'roles.assign'),
                ('HR_MANAGER', 'users.read'),
                ('HR_MANAGER', 'users.create'),
                ('HR_MANAGER', 'users.update'),
                ('HR_MANAGER', 'users.reset_password'),
                ('HR_MANAGER', 'roles.assign'),
                ('REGISTRAR', 'users.read'),
                ('REGISTRAR', 'users.create'),
                ('REGISTRAR', 'users.reset_password'),
                ('FINANCE_MANAGER', 'users.read')
        ) AS p(role_code, perm)
        WHERE r.code = p.role_code
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_tenant_smtp_settings ON tenant_smtp_settings;
        DROP TABLE IF EXISTS tenant_smtp_settings CASCADE;
        DROP TRIGGER IF EXISTS trg_audit_user_password_reset_tokens ON user_password_reset_tokens;
        DROP TABLE IF EXISTS user_password_reset_tokens CASCADE;
        ALTER TABLE users
            DROP COLUMN IF EXISTS recovery_code_updated_at,
            DROP COLUMN IF EXISTS recovery_code_hash,
            DROP COLUMN IF EXISTS bio_en,
            DROP COLUMN IF EXISTS bio_ar,
            DROP COLUMN IF EXISTS job_title_en,
            DROP COLUMN IF EXISTS job_title_ar;
        """
    )
