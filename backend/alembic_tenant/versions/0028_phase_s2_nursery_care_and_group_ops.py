"""Phase S2: Nursery Daily Care Logs & Cross-Campus Executive Analytics Permissions.

Revision ID: 0028_phase_s2_nursery_care_and_group_ops
Revises: 0027_sector_institution_workspace_settings
Create Date: 2026-12-27

Schema extensions in each tenant database:
  1. `nursery_daily_care_logs`:
     Audited daily care & authorized pickup log for Kindergarten / Nursery tenants
     (meals, nap times & duration, mood, activities, authorized pickup verification,
     caregiver notes) synced directly to the Parent Portal (`PARENT_CARE_LOG`).
  2. Backfill role permissions (`academics.nursery_care.read/write`,
     `analytics.cross_campus.read`) for appropriate staff roles.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0028_phase_s2_nursery_care_and_group_ops"
down_revision: Union[str, None] = "0027_sector_institution_workspace_settings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Audited Nursery Daily Care & Pickup Logs (KINDERGARTEN_NURSERY)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS nursery_daily_care_logs (
            id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id                UUID REFERENCES campuses(id) ON DELETE SET NULL,
            student_id               UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            log_date                 DATE NOT NULL DEFAULT CURRENT_DATE,
            meals_json               JSONB NOT NULL DEFAULT '[]'::jsonb,
            nap_start_time           TIME,
            nap_end_time             TIME,
            nap_duration_minutes     INTEGER CHECK (nap_duration_minutes IS NULL OR nap_duration_minutes >= 0),
            nap_notes                TEXT,
            mood                     VARCHAR(30) NOT NULL DEFAULT 'HAPPY'
                CHECK (mood IN ('HAPPY', 'CALM', 'ENERGETIC', 'SLEEPY', 'FUSSY', 'UNWELL')),
            activities_text          TEXT,
            pickup_authorized_person VARCHAR(200),
            pickup_verified          BOOLEAN NOT NULL DEFAULT FALSE,
            pickup_verified_at       TIMESTAMPTZ,
            pickup_verified_by       UUID REFERENCES users(id) ON DELETE SET NULL,
            caregiver_notes          TEXT,
            logged_by                UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_nursery_care_logs_student_date
            ON nursery_daily_care_logs (student_id, log_date DESC, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_nursery_care_logs_campus_date
            ON nursery_daily_care_logs (campus_id, log_date DESC);

        DROP TRIGGER IF EXISTS trg_audit_nursery_daily_care_logs ON nursery_daily_care_logs;
        CREATE TRIGGER trg_audit_nursery_daily_care_logs
            AFTER INSERT OR UPDATE OR DELETE ON nursery_daily_care_logs
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 2. Backfill Role Permissions for Nursery Care & Cross-Campus Analytics
        -- ------------------------------------------------------------------
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (
            VALUES
                ('PRINCIPAL', 'academics.nursery_care.read'),
                ('PRINCIPAL', 'academics.nursery_care.write'),
                ('TEACHER', 'academics.nursery_care.read'),
                ('TEACHER', 'academics.nursery_care.write'),
                ('REGISTRAR', 'academics.nursery_care.read'),
                ('REGISTRAR', 'academics.nursery_care.write'),
                ('PRINCIPAL', 'analytics.cross_campus.read'),
                ('FINANCE_MANAGER', 'analytics.cross_campus.read'),
                ('MINISTRY_AUDITOR', 'analytics.cross_campus.read')
        ) AS p(role_code, perm)
        WHERE r.code = p.role_code
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_nursery_daily_care_logs ON nursery_daily_care_logs;
        DROP TABLE IF EXISTS nursery_daily_care_logs CASCADE;

        DELETE FROM role_permissions
        WHERE permission_code IN (
            'academics.nursery_care.read',
            'academics.nursery_care.write',
            'analytics.cross_campus.read'
        );
        """
    )
