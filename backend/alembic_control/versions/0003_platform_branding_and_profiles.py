"""Platform Branding Singleton, Platform User Profiles & Control-Plane Password Reset Tokens (Phase E7.1).

Revision ID: 0003_platform_branding_and_profiles
Revises: 0002_external_db_and_domains
Create Date: 2026-12-26 13:50:00.000000

Extends erp_control_plane:
  1. platform_branding singleton table (id = 1 CHECK constraint) storing isolated
     ERP platform identity & asset URLs strictly confined to /media/platform/branding/.
  2. platform_users profile columns: avatar_url, theme_preference (default 'obsidian-midnight'),
     preferred_locale, and password_changed_at.
  3. platform_password_reset_tokens table for hashed, single-use, 15-minute expiry
     control-plane password resets.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0003_platform_branding_and_profiles"
down_revision: Union[str, None] = "0002_external_db_and_domains"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Platform Branding Singleton Table
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_branding (
            id SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            platform_name_en VARCHAR(255) NOT NULL DEFAULT 'School Education Cloud',
            platform_name_ar VARCHAR(255) NOT NULL DEFAULT 'سحابة التعليم المدرسي',
            logo_light_url TEXT,
            logo_dark_url TEXT,
            favicon_url TEXT,
            apple_touch_icon_url TEXT,
            primary_color VARCHAR(7) NOT NULL DEFAULT '#1E3A8A'
                CHECK (primary_color ~ '^#[0-9A-Fa-f]{6}$'),
            secondary_color VARCHAR(7) NOT NULL DEFAULT '#0F766E'
                CHECK (secondary_color ~ '^#[0-9A-Fa-f]{6}$'),
            accent_color VARCHAR(7) NOT NULL DEFAULT '#D97706'
                CHECK (accent_color ~ '^#[0-9A-Fa-f]{6}$'),
            support_email VARCHAR(255),
            support_phone VARCHAR(50),
            updated_by UUID REFERENCES platform_users(id) ON DELETE SET NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT chk_platform_logo_light_confined CHECK (
                logo_light_url IS NULL OR logo_light_url LIKE '/media/platform/branding/%'
            ),
            CONSTRAINT chk_platform_logo_dark_confined CHECK (
                logo_dark_url IS NULL OR logo_dark_url LIKE '/media/platform/branding/%'
            ),
            CONSTRAINT chk_platform_favicon_confined CHECK (
                favicon_url IS NULL OR favicon_url LIKE '/media/platform/branding/%'
            ),
            CONSTRAINT chk_platform_touch_icon_confined CHECK (
                apple_touch_icon_url IS NULL OR apple_touch_icon_url LIKE '/media/platform/branding/%'
            )
        );

        INSERT INTO platform_branding (id, platform_name_en, platform_name_ar)
        VALUES (1, 'School Education Cloud', 'سحابة التعليم المدرسي')
        ON CONFLICT (id) DO NOTHING;
        """
    )

    # ------------------------------------------------------------------
    # 2. Extend platform_users with Profile, Avatar & Password Security Columns
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE platform_users
            ADD COLUMN IF NOT EXISTS avatar_url TEXT,
            ADD COLUMN IF NOT EXISTS theme_preference VARCHAR(40) NOT NULL DEFAULT 'obsidian-midnight',
            ADD COLUMN IF NOT EXISTS preferred_locale VARCHAR(10) NOT NULL DEFAULT 'ar'
                CHECK (preferred_locale IN ('ar', 'en')),
            ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ;
        """
    )

    # ------------------------------------------------------------------
    # 3. Control-Plane Password Reset Tokens (Hashed, Single-Use, 15m TTL)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_password_reset_tokens (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            platform_user_id UUID NOT NULL REFERENCES platform_users(id) ON DELETE CASCADE,
            token_hash CHAR(64) NOT NULL UNIQUE,
            otp_hash CHAR(64),
            channel VARCHAR(20) NOT NULL DEFAULT 'EMAIL'
                CHECK (channel IN ('EMAIL', 'SMS', 'WHATSAPP')),
            requested_ip INET,
            expires_at TIMESTAMPTZ NOT NULL,
            used_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_platform_pwd_reset_user_active
            ON platform_password_reset_tokens (platform_user_id, expires_at DESC)
            WHERE used_at IS NULL;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS platform_password_reset_tokens CASCADE;")
    op.execute(
        """
        ALTER TABLE platform_users
            DROP COLUMN IF EXISTS password_changed_at,
            DROP COLUMN IF EXISTS preferred_locale,
            DROP COLUMN IF EXISTS theme_preference,
            DROP COLUMN IF EXISTS avatar_url;
        """
    )
    op.execute("DROP TABLE IF EXISTS platform_branding CASCADE;")
