"""0007_comms_webhooks_chat_media

Omnichannel Communications & Multi-Type Media Engine tenant migration:
- Signed outbound webhooks (`webhook_subscriptions`, `webhook_deliveries`) with HMAC-SHA256 & DLQ replay
- Campus-scoped in-app messaging (`chat_threads`, `chat_participants`, `chat_messages`) with teacher office-hour quiet rules, read receipts, and multi-attachment links
- Chunked/resumable media uploads (`media_upload_sessions`), SHA-256 deduplication, and preview/thumbnail metadata extensions on `media_assets`
- Multi-attachment & thread-reference extensions on `notification_outbox`

Preserves PgBouncer transaction pooling compatibility, Database-per-Tenant isolation,
and `audit_logs` immutability triggers (`trg_audit_logs_immutable`).

Revision ID: 0007_comms_webhooks_chat_media
Revises: 0006_online_learning_suite
Create Date: 2026-12-26 10:15:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0007_comms_webhooks_chat_media"
down_revision: Union[str, None] = "0006_online_learning_suite"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- =========================================================================
        -- 1. Signed Outbound Webhooks (HMAC-SHA256 + Exponential Backoff + DLQ)
        -- =========================================================================
        CREATE TABLE IF NOT EXISTS webhook_subscriptions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            name VARCHAR(160) NOT NULL,
            target_url TEXT NOT NULL,
            secret_encrypted TEXT NOT NULL,
            subscribed_events JSONB NOT NULL DEFAULT '[]'::jsonb,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            max_retries INT NOT NULL DEFAULT 5 CHECK (max_retries BETWEEN 1 AND 10),
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_webhook_subscriptions_active
            ON webhook_subscriptions (is_active, campus_id);

        CREATE TABLE IF NOT EXISTS webhook_deliveries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            subscription_id UUID NOT NULL REFERENCES webhook_subscriptions(id) ON DELETE CASCADE,
            event_type VARCHAR(100) NOT NULL,
            payload_json JSONB NOT NULL,
            signature_header VARCHAR(128) NOT NULL,
            timestamp_header VARCHAR(32) NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'PENDING'
                CHECK (status IN ('PENDING', 'RETRYING', 'DELIVERED', 'DEAD_LETTER')),
            attempt_count INT NOT NULL DEFAULT 0,
            http_status INT,
            response_excerpt TEXT,
            error_message TEXT,
            next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            delivered_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_dispatch_queue
            ON webhook_deliveries (status, next_attempt_at)
            WHERE status IN ('PENDING', 'RETRYING');

        CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_subscription
            ON webhook_deliveries (subscription_id, created_at DESC);

        -- =========================================================================
        -- 2. In-App Messaging (RBAC/Campus Scoped + Office Hours + Read Receipts)
        -- =========================================================================
        CREATE TABLE IF NOT EXISTS chat_threads (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            thread_type VARCHAR(30) NOT NULL DEFAULT 'DIRECT'
                CHECK (thread_type IN ('DIRECT', 'CLASS_GROUP', 'SUPPORT', 'ANNOUNCEMENT')),
            subject_ar VARCHAR(220) NOT NULL,
            subject_en VARCHAR(220) NOT NULL,
            section_id UUID REFERENCES sections(id) ON DELETE SET NULL,
            office_hours_json JSONB NOT NULL DEFAULT
                '{"enabled": true, "start_hour": 7, "end_hour": 16, "days": [0, 1, 2, 3, 4], "timezone": "Asia/Aden", "allow_urgent_override": true}'::jsonb,
            is_locked BOOLEAN NOT NULL DEFAULT FALSE,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            last_message_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_chat_threads_campus_recent
            ON chat_threads (campus_id, last_message_at DESC);

        CREATE TABLE IF NOT EXISTS chat_participants (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            thread_id UUID NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            participant_role VARCHAR(40) NOT NULL DEFAULT 'MEMBER',
            muted BOOLEAN NOT NULL DEFAULT FALSE,
            last_read_at TIMESTAMPTZ,
            joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (thread_id, user_id)
        );

        CREATE INDEX IF NOT EXISTS idx_chat_participants_user
            ON chat_participants (user_id, thread_id);

        CREATE TABLE IF NOT EXISTS chat_messages (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            thread_id UUID NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
            sender_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            body TEXT NOT NULL,
            attachments_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            is_urgent BOOLEAN NOT NULL DEFAULT FALSE,
            queued_for_office_hours BOOLEAN NOT NULL DEFAULT FALSE,
            release_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_chat_messages_thread_timeline
            ON chat_messages (thread_id, created_at ASC);

        -- =========================================================================
        -- 3. Multi-Type Chunked/Resumable Uploads & Media Deduplication Metadata
        -- =========================================================================
        CREATE TABLE IF NOT EXISTS media_upload_sessions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            folder VARCHAR(100) NOT NULL DEFAULT 'general',
            original_filename VARCHAR(255) NOT NULL,
            mime_type VARCHAR(120) NOT NULL,
            media_category VARCHAR(30) NOT NULL DEFAULT 'DOCUMENT',
            total_size_bytes BIGINT NOT NULL CHECK (total_size_bytes > 0),
            chunk_size_bytes INT NOT NULL CHECK (chunk_size_bytes > 0),
            total_chunks INT NOT NULL CHECK (total_chunks > 0),
            received_chunks_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            expected_sha256 VARCHAR(64),
            status VARCHAR(24) NOT NULL DEFAULT 'INITIATED'
                CHECK (status IN ('INITIATED', 'UPLOADING', 'COMPLETED', 'EXPIRED', 'ABORTED')),
            completed_asset_id UUID REFERENCES media_assets(id) ON DELETE SET NULL,
            uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_media_upload_sessions_status
            ON media_upload_sessions (status, expires_at);

        -- Extend media_assets for campus scoping, preview/thumbnail metadata, and SHA-256 dedup
        ALTER TABLE media_assets
            ADD COLUMN IF NOT EXISTS campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL;
        ALTER TABLE media_assets
            ADD COLUMN IF NOT EXISTS media_category VARCHAR(30) NOT NULL DEFAULT 'GENERAL';
        ALTER TABLE media_assets
            ADD COLUMN IF NOT EXISTS thumbnail_url TEXT;
        ALTER TABLE media_assets
            ADD COLUMN IF NOT EXISTS preview_meta_json JSONB NOT NULL DEFAULT '{}'::jsonb;
        ALTER TABLE media_assets
            ADD COLUMN IF NOT EXISTS dedup_hit_count INT NOT NULL DEFAULT 0;

        CREATE INDEX IF NOT EXISTS idx_media_assets_checksum_sha256
            ON media_assets (checksum_sha256)
            WHERE checksum_sha256 IS NOT NULL;

        -- Extend notification_outbox for multi-attachment external sharing & email threading
        ALTER TABLE notification_outbox
            ADD COLUMN IF NOT EXISTS attachments_json JSONB NOT NULL DEFAULT '[]'::jsonb;
        ALTER TABLE notification_outbox
            ADD COLUMN IF NOT EXISTS thread_ref VARCHAR(160);
        ALTER TABLE notification_outbox
            ADD COLUMN IF NOT EXISTS metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE notification_outbox DROP COLUMN IF EXISTS metadata_json;
        ALTER TABLE notification_outbox DROP COLUMN IF EXISTS thread_ref;
        ALTER TABLE notification_outbox DROP COLUMN IF EXISTS attachments_json;

        DROP INDEX IF EXISTS idx_media_assets_checksum_sha256;
        ALTER TABLE media_assets DROP COLUMN IF EXISTS dedup_hit_count;
        ALTER TABLE media_assets DROP COLUMN IF EXISTS preview_meta_json;
        ALTER TABLE media_assets DROP COLUMN IF EXISTS thumbnail_url;
        ALTER TABLE media_assets DROP COLUMN IF EXISTS media_category;
        ALTER TABLE media_assets DROP COLUMN IF EXISTS campus_id;

        DROP TABLE IF EXISTS media_upload_sessions;
        DROP TABLE IF EXISTS chat_messages;
        DROP TABLE IF EXISTS chat_participants;
        DROP TABLE IF EXISTS chat_threads;
        DROP TABLE IF EXISTS webhook_deliveries;
        DROP TABLE IF EXISTS webhook_subscriptions;
        """
    )
