"""Control Plane Migration 0012: Platform Client Releases Registry.

Revision ID: 0012_platform_client_releases
Revises: 0011_platform_notification_and_backup_settings
Create Date: 2026-12-28

Creates `platform_client_releases` for managing native Android (.apk), Windows (.exe/.msi),
and Campus Edge Server Kit (.zip) binary releases with verified SHA-256 digests,
magic-byte enforcement, latest-release pointers, and download telemetry.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0012_platform_client_releases"
down_revision: Union[str, None] = "0011_platform_notification_and_backup_settings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_client_releases (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            target_platform     VARCHAR(32) NOT NULL
                CHECK (target_platform IN ('ANDROID_APK', 'WINDOWS_EXE', 'CAMPUS_EDGE_KIT')),
            version             VARCHAR(32) NOT NULL,
            channel             VARCHAR(16) NOT NULL DEFAULT 'STABLE'
                CHECK (channel IN ('STABLE', 'BETA', 'NIGHTLY')),
            title_ar            VARCHAR(200) NOT NULL,
            title_en            VARCHAR(200) NOT NULL,
            notes_ar            TEXT,
            notes_en            TEXT,
            file_name           VARCHAR(255),
            storage_path        TEXT,
            external_url        TEXT,
            file_size_bytes     BIGINT CHECK (file_size_bytes IS NULL OR file_size_bytes >= 0),
            sha256_checksum     VARCHAR(64),
            min_os_requirements VARCHAR(120),
            is_published        BOOLEAN NOT NULL DEFAULT TRUE,
            is_latest           BOOLEAN NOT NULL DEFAULT TRUE,
            download_count      INTEGER NOT NULL DEFAULT 0 CHECK (download_count >= 0),
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_platform_client_releases_platform_latest
            ON platform_client_releases (target_platform, is_latest, is_published, created_at DESC);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS idx_platform_client_releases_platform_latest;
        DROP TABLE IF EXISTS platform_client_releases;
        """
    )
