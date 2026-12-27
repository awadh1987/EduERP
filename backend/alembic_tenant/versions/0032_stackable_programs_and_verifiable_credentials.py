"""Stackable Credentials & Public Verification Upgrade Phase U3.

Revision ID: 0032_stackable_programs_and_verifiable_credentials
Revises: 0031_self_paced_chapters_audio_and_mastery
Create Date: 2026-12-27

Schema additions in each tenant database:
  1. Audited tables (wired to `record_row_audit_event()`):
       - `stackable_credential_programs`
       - `stackable_program_courses`
       - `issued_verifiable_credentials`
  2. Backfill RBAC permissions (`credentials.programs.*`, `credentials.issue.*`, `credentials.my.read`)
     across PRINCIPAL, ACADEMIC_COORDINATOR, REGISTRAR, TEACHER, STUDENT, and PARENT.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0032_stackable_programs_and_verifiable_credentials"
down_revision: Union[str, None] = "0031_self_paced_chapters_audio_and_mastery"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Stackable Credential Programs (`stackable_credential_programs`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS stackable_credential_programs (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code                        VARCHAR(40) NOT NULL UNIQUE,
            program_type                VARCHAR(40) NOT NULL DEFAULT 'PROGRAM_CERTIFICATE'
                CHECK (program_type IN ('PROGRAM_CERTIFICATE', 'MINI_MBA', 'EXECUTIVE_MASTER', 'PROFESSIONAL_DIPLOMA')),
            title_ar                    VARCHAR(240) NOT NULL,
            title_en                    VARCHAR(240) NOT NULL,
            description_ar              TEXT,
            description_en              TEXT,
            badge_color                 VARCHAR(24) NOT NULL DEFAULT 'amber',
            estimated_total_hours       NUMERIC(7, 2) NOT NULL DEFAULT 0.00 CHECK (estimated_total_hours >= 0),
            auto_issue_on_completion    BOOLEAN NOT NULL DEFAULT TRUE,
            include_confirmation_letter BOOLEAN NOT NULL DEFAULT TRUE,
            is_active                   BOOLEAN NOT NULL DEFAULT TRUE,
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_stackable_programs_active_type
            ON stackable_credential_programs (is_active, program_type, created_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_stackable_credential_programs ON stackable_credential_programs;
        CREATE TRIGGER trg_audit_stackable_credential_programs
            AFTER INSERT OR UPDATE OR DELETE ON stackable_credential_programs
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 2. Stackable Program Courses (`stackable_program_courses`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS stackable_program_courses (
            id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            program_id    UUID NOT NULL REFERENCES stackable_credential_programs(id) ON DELETE CASCADE,
            lms_course_id UUID NOT NULL REFERENCES lms_courses(id) ON DELETE CASCADE,
            sort_order    INTEGER NOT NULL DEFAULT 1 CHECK (sort_order >= 1),
            is_required   BOOLEAN NOT NULL DEFAULT TRUE,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_stackable_program_courses_program_course UNIQUE (program_id, lms_course_id)
        );

        CREATE INDEX IF NOT EXISTS idx_stackable_program_courses_program_order
            ON stackable_program_courses (program_id, sort_order ASC, created_at ASC);

        CREATE INDEX IF NOT EXISTS idx_stackable_program_courses_course
            ON stackable_program_courses (lms_course_id);

        DROP TRIGGER IF EXISTS trg_audit_stackable_program_courses ON stackable_program_courses;
        CREATE TRIGGER trg_audit_stackable_program_courses
            AFTER INSERT OR UPDATE OR DELETE ON stackable_program_courses
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 3. Issued Verifiable Credentials (`issued_verifiable_credentials`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS issued_verifiable_credentials (
            id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            verification_code     VARCHAR(48) NOT NULL UNIQUE,
            credential_kind       VARCHAR(40) NOT NULL
                CHECK (credential_kind IN (
                    'COURSE_CERT',
                    'PROGRAM_CERT',
                    'MASTER_TRACK_CERT',
                    'CONFIRMATION_LETTER',
                    'CEFR_LANGUAGE_CERT'
                )),
            user_id               UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            holder_full_name      VARCHAR(220) NOT NULL,
            holder_email          VARCHAR(180),
            title_ar              VARCHAR(240) NOT NULL,
            title_en              VARCHAR(240) NOT NULL,
            lms_course_id         UUID REFERENCES lms_courses(id) ON DELETE SET NULL,
            program_id            UUID REFERENCES stackable_credential_programs(id) ON DELETE SET NULL,
            paired_credential_id  UUID REFERENCES issued_verifiable_credentials(id) ON DELETE SET NULL,
            score_percent         NUMERIC(5, 2)
                CHECK (score_percent IS NULL OR (score_percent >= 0 AND score_percent <= 100)),
            total_hours           NUMERIC(7, 2)
                CHECK (total_hours IS NULL OR total_hours >= 0),
            cefr_level            VARCHAR(8),
            course_breakdown_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            signature_sha256      VARCHAR(128) NOT NULL,
            issued_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            revoked_at            TIMESTAMPTZ,
            revoke_reason         TEXT,
            updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_issued_verifiable_credentials_user
            ON issued_verifiable_credentials (user_id, issued_at DESC);

        CREATE INDEX IF NOT EXISTS idx_issued_verifiable_credentials_email_lower
            ON issued_verifiable_credentials (LOWER(holder_email))
            WHERE holder_email IS NOT NULL;

        CREATE INDEX IF NOT EXISTS idx_issued_verifiable_credentials_course_active
            ON issued_verifiable_credentials (user_id, lms_course_id, credential_kind)
            WHERE revoked_at IS NULL;

        CREATE INDEX IF NOT EXISTS idx_issued_verifiable_credentials_program_active
            ON issued_verifiable_credentials (user_id, program_id, credential_kind)
            WHERE revoked_at IS NULL;

        DROP TRIGGER IF EXISTS trg_audit_issued_verifiable_credentials ON issued_verifiable_credentials;
        CREATE TRIGGER trg_audit_issued_verifiable_credentials
            AFTER INSERT OR UPDATE OR DELETE ON issued_verifiable_credentials
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 4. Backfill RBAC Permissions for Stackable Credentials
        -- ------------------------------------------------------------------
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (
            VALUES
                ('PRINCIPAL', 'credentials.programs.read'),
                ('PRINCIPAL', 'credentials.programs.write'),
                ('PRINCIPAL', 'credentials.issue.read'),
                ('PRINCIPAL', 'credentials.issue.write'),
                ('PRINCIPAL', 'credentials.issue.revoke'),
                ('PRINCIPAL', 'credentials.my.read'),
                ('ACADEMIC_COORDINATOR', 'credentials.programs.read'),
                ('ACADEMIC_COORDINATOR', 'credentials.programs.write'),
                ('ACADEMIC_COORDINATOR', 'credentials.issue.read'),
                ('ACADEMIC_COORDINATOR', 'credentials.issue.write'),
                ('ACADEMIC_COORDINATOR', 'credentials.issue.revoke'),
                ('ACADEMIC_COORDINATOR', 'credentials.my.read'),
                ('REGISTRAR', 'credentials.programs.read'),
                ('REGISTRAR', 'credentials.programs.write'),
                ('REGISTRAR', 'credentials.issue.read'),
                ('REGISTRAR', 'credentials.issue.write'),
                ('REGISTRAR', 'credentials.issue.revoke'),
                ('REGISTRAR', 'credentials.my.read'),
                ('TEACHER', 'credentials.programs.read'),
                ('TEACHER', 'credentials.issue.read'),
                ('TEACHER', 'credentials.my.read'),
                ('STUDENT', 'credentials.programs.read'),
                ('STUDENT', 'credentials.my.read'),
                ('PARENT', 'credentials.programs.read'),
                ('PARENT', 'credentials.my.read')
        ) AS p(role_code, perm)
        WHERE r.code = p.role_code
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_issued_verifiable_credentials ON issued_verifiable_credentials;
        DROP TABLE IF EXISTS issued_verifiable_credentials CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_stackable_program_courses ON stackable_program_courses;
        DROP TABLE IF EXISTS stackable_program_courses CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_stackable_credential_programs ON stackable_credential_programs;
        DROP TABLE IF EXISTS stackable_credential_programs CASCADE;

        DELETE FROM role_permissions
        WHERE permission_code IN (
            'credentials.programs.read',
            'credentials.programs.write',
            'credentials.issue.read',
            'credentials.issue.write',
            'credentials.issue.revoke',
            'credentials.my.read'
        );
        """
    )
