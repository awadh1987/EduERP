"""Education Upgrade Phase 2: Structured LMS Course Studio, Video Media Studio & Live Video Classrooms.

Revision ID: 0024_edu_phase2_lms_live_video_studio
Revises: 0023_edu_phase1_curriculum_subjects_timetable
Create Date: 2026-12-27

Schema extensions in each tenant database:
  1. Video Media Studio:
     - Creates `media_studio_videos` (title AR/EN, subject_id -> subjects_courses, grade_id,
       teacher_id, campus_id, source_type UPLOAD_MP4 | HLS_STREAM | YOUTUBE | VIMEO, storage_path
       under `/media/{tenant_slug}/videos/`, thumbnail_url, duration_seconds, chapters_json,
       subtitle_path, transcript_text, visibility, view_count, total_watch_seconds, audited).
     - Creates `media_studio_watch_logs` (per-user watch heartbeats, last position, completion, audited).
  2. Structured LMS Course Studio extensions:
     - Extends `lms_courses` with `academic_year_id`, nullable `academic_term_id`, audited.
     - Audits `lms_modules` (`record_row_audit_event()`).
     - Extends `lms_lessons` with lesson types (`VIDEO`, `DOCUMENT`, `RICH_TEXT`, `LIVE_SESSION`,
       `ASSIGNMENT`, `QUIZ`, plus legacy `TEXT_RICH`, `SLIDE`, `AUDIO`, `LINK`, `SCORM_H5P`),
       `media_video_id`, `vault_doc_id`, `curriculum_resource_id`, `live_session_id`,
       `assignment_id`, `assessment_id`, audited.
     - Extends `lms_assignments` with `attachment_url`, `vault_doc_id`, audited.
     - Extends `lms_assignment_submissions` with file metadata (`original_filename`, `mime_type`,
       `size_bytes`, `sha256_hash`).
     - Extends `lms_lesson_progress` with `completion_pct`, audited.
     - Audits `lms_discussions` and `lms_discussion_replies`.
  3. Live Video Classrooms upgrade:
     - Extends `lms_live_sessions` (nullable `course_id`, adds `grade_id`, `section_id`,
       `subject_id`, `teacher_id`, `room_code`, `join_url`, `host_controls_json`,
       `recording_video_id`, `started_at`, `ended_at`, `notes`, adds `JITSI_EMBED` provider,
       backfills `teacher_id` & `join_url`, audited).
     - Extends `lms_live_attendance` with `user_id`, `last_heartbeat_at`, `heartbeat_count`,
       `is_online`, audited.
  4. Role Permission backfills for existing tenants (`PRINCIPAL`, `STUDENT`, `PARENT`).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0024_edu_phase2_lms_live_video_studio"
down_revision: Union[str, None] = "0023_edu_phase1_curriculum_subjects_timetable"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Video Media Studio (`media_studio_videos` & `media_studio_watch_logs`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS media_studio_videos (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            subject_id UUID REFERENCES subjects_courses(id) ON DELETE SET NULL,
            grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            teacher_id UUID REFERENCES users(id) ON DELETE SET NULL,
            title_en VARCHAR(255) NOT NULL,
            title_ar VARCHAR(255) NOT NULL,
            description_en TEXT,
            description_ar TEXT,
            source_type VARCHAR(24) NOT NULL DEFAULT 'UPLOAD_MP4'
                CHECK (source_type IN ('UPLOAD_MP4', 'HLS_STREAM', 'YOUTUBE', 'VIMEO')),
            storage_path TEXT,
            external_url TEXT,
            original_filename VARCHAR(255),
            mime_type VARCHAR(128),
            size_bytes BIGINT NOT NULL DEFAULT 0 CHECK (size_bytes >= 0),
            sha256_hash VARCHAR(64),
            thumbnail_url TEXT,
            duration_seconds INT NOT NULL DEFAULT 0 CHECK (duration_seconds >= 0),
            chapters_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            subtitle_path TEXT,
            transcript_text TEXT,
            visibility VARCHAR(24) NOT NULL DEFAULT 'STUDENT_PARENT'
                CHECK (visibility IN ('ADMIN_ONLY', 'TEACHER_ONLY', 'STUDENT_PARENT', 'PUBLIC')),
            view_count INT NOT NULL DEFAULT 0 CHECK (view_count >= 0),
            total_watch_seconds BIGINT NOT NULL DEFAULT 0 CHECK (total_watch_seconds >= 0),
            is_published BOOLEAN NOT NULL DEFAULT TRUE,
            uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (storage_path IS NOT NULL OR external_url IS NOT NULL),
            CHECK (
                storage_path IS NULL
                OR (storage_path LIKE '/media/%' AND storage_path NOT LIKE '%..%')
            ),
            CHECK (
                subtitle_path IS NULL
                OR (subtitle_path LIKE '/media/%' AND subtitle_path NOT LIKE '%..%')
            ),
            CHECK (
                external_url IS NULL
                OR external_url LIKE 'https://%'
            )
        );

        CREATE INDEX IF NOT EXISTS idx_media_studio_videos_scope
            ON media_studio_videos (subject_id, grade_id, teacher_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_media_studio_videos_campus_vis
            ON media_studio_videos (campus_id, visibility, is_published);
        CREATE INDEX IF NOT EXISTS idx_media_studio_videos_source
            ON media_studio_videos (source_type, created_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_media_studio_videos ON media_studio_videos;
        CREATE TRIGGER trg_audit_media_studio_videos
            AFTER INSERT OR UPDATE OR DELETE ON media_studio_videos
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS media_studio_watch_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            video_id UUID NOT NULL REFERENCES media_studio_videos(id) ON DELETE CASCADE,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            student_id UUID REFERENCES students(id) ON DELETE SET NULL,
            watched_seconds INT NOT NULL DEFAULT 0 CHECK (watched_seconds >= 0),
            last_position_seconds INT NOT NULL DEFAULT 0 CHECK (last_position_seconds >= 0),
            completion_pct NUMERIC(5,2) NOT NULL DEFAULT 0.00
                CHECK (completion_pct >= 0 AND completion_pct <= 100),
            completed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (video_id, user_id)
        );

        CREATE INDEX IF NOT EXISTS idx_media_studio_watch_logs_video
            ON media_studio_watch_logs (video_id, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_media_studio_watch_logs_student
            ON media_studio_watch_logs (student_id, video_id)
            WHERE student_id IS NOT NULL;

        DROP TRIGGER IF EXISTS trg_audit_media_studio_watch_logs ON media_studio_watch_logs;
        CREATE TRIGGER trg_audit_media_studio_watch_logs
            AFTER INSERT OR UPDATE OR DELETE ON media_studio_watch_logs
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 2. Structured LMS Courses, Modules, Lessons, Assignments, Progress & Discussions
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE lms_courses
            ADD COLUMN IF NOT EXISTS academic_year_id UUID REFERENCES academic_years(id) ON DELETE SET NULL;
        ALTER TABLE lms_courses
            ALTER COLUMN academic_term_id DROP NOT NULL;

        UPDATE lms_courses c
        SET academic_year_id = t.academic_year_id
        FROM academic_terms t
        WHERE c.academic_year_id IS NULL
          AND c.academic_term_id = t.id;

        CREATE INDEX IF NOT EXISTS idx_lms_courses_year_subject
            ON lms_courses (academic_year_id, subject_id, program_grade_id, section_id);

        DROP TRIGGER IF EXISTS trg_audit_lms_courses ON lms_courses;
        CREATE TRIGGER trg_audit_lms_courses
            AFTER INSERT OR UPDATE OR DELETE ON lms_courses
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_lms_modules ON lms_modules;
        CREATE TRIGGER trg_audit_lms_modules
            AFTER INSERT OR UPDATE OR DELETE ON lms_modules
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        ALTER TABLE lms_lessons
            DROP CONSTRAINT IF EXISTS lms_lessons_lesson_type_check;
        ALTER TABLE lms_lessons
            ADD CONSTRAINT lms_lessons_lesson_type_check
            CHECK (lesson_type IN (
                'VIDEO', 'DOCUMENT', 'RICH_TEXT', 'TEXT_RICH',
                'LIVE_SESSION', 'ASSIGNMENT', 'QUIZ',
                'SLIDE', 'AUDIO', 'LINK', 'SCORM_H5P'
            ));

        ALTER TABLE lms_lessons
            ADD COLUMN IF NOT EXISTS media_video_id UUID REFERENCES media_studio_videos(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS vault_doc_id UUID REFERENCES vault_documents(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS curriculum_resource_id UUID REFERENCES curriculum_resources(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS live_session_id UUID REFERENCES lms_live_sessions(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS assignment_id UUID REFERENCES lms_assignments(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS assessment_id UUID REFERENCES lms_assessments(id) ON DELETE SET NULL;

        CREATE INDEX IF NOT EXISTS idx_lms_lessons_media_video
            ON lms_lessons (media_video_id)
            WHERE media_video_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_lms_lessons_vault_doc
            ON lms_lessons (vault_doc_id)
            WHERE vault_doc_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_lms_lessons_cur_res
            ON lms_lessons (curriculum_resource_id)
            WHERE curriculum_resource_id IS NOT NULL;

        DROP TRIGGER IF EXISTS trg_audit_lms_lessons ON lms_lessons;
        CREATE TRIGGER trg_audit_lms_lessons
            AFTER INSERT OR UPDATE OR DELETE ON lms_lessons
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        ALTER TABLE lms_assignments
            ADD COLUMN IF NOT EXISTS attachment_url VARCHAR(500),
            ADD COLUMN IF NOT EXISTS vault_doc_id UUID REFERENCES vault_documents(id) ON DELETE SET NULL;

        DROP TRIGGER IF EXISTS trg_audit_lms_assignments ON lms_assignments;
        CREATE TRIGGER trg_audit_lms_assignments
            AFTER INSERT OR UPDATE OR DELETE ON lms_assignments
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        ALTER TABLE lms_assignment_submissions
            ADD COLUMN IF NOT EXISTS original_filename VARCHAR(255),
            ADD COLUMN IF NOT EXISTS mime_type VARCHAR(128),
            ADD COLUMN IF NOT EXISTS size_bytes BIGINT NOT NULL DEFAULT 0 CHECK (size_bytes >= 0),
            ADD COLUMN IF NOT EXISTS sha256_hash VARCHAR(64);

        ALTER TABLE lms_lesson_progress
            ADD COLUMN IF NOT EXISTS completion_pct NUMERIC(5,2) NOT NULL DEFAULT 0.00
                CHECK (completion_pct >= 0 AND completion_pct <= 100);

        UPDATE lms_lesson_progress
        SET completion_pct = CASE
            WHEN status = 'COMPLETED' THEN 100.00
            WHEN status = 'IN_PROGRESS' AND completion_pct = 0 THEN 50.00
            ELSE completion_pct
        END;

        DROP TRIGGER IF EXISTS trg_audit_lms_lesson_progress ON lms_lesson_progress;
        CREATE TRIGGER trg_audit_lms_lesson_progress
            AFTER INSERT OR UPDATE OR DELETE ON lms_lesson_progress
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_lms_discussions ON lms_discussions;
        CREATE TRIGGER trg_audit_lms_discussions
            AFTER INSERT OR UPDATE OR DELETE ON lms_discussions
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_lms_discussion_replies ON lms_discussion_replies;
        CREATE TRIGGER trg_audit_lms_discussion_replies
            AFTER INSERT OR UPDATE OR DELETE ON lms_discussion_replies
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 3. Live Video Classrooms (`lms_live_sessions` & `lms_live_attendance`)
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE lms_live_sessions
            ALTER COLUMN course_id DROP NOT NULL;

        ALTER TABLE lms_live_sessions
            DROP CONSTRAINT IF EXISTS lms_live_sessions_provider_check;
        ALTER TABLE lms_live_sessions
            ADD CONSTRAINT lms_live_sessions_provider_check
            CHECK (provider IN (
                'JITSI_EMBED', 'JITSI_SELF_HOSTED', 'JITSI',
                'ZOOM', 'TEAMS', 'MS_TEAMS', 'GOOGLE_MEET',
                'BIGBLUEBUTTON', 'CUSTOM_WEBRTC', 'CUSTOM_URL'
            ));

        ALTER TABLE lms_live_sessions
            ADD COLUMN IF NOT EXISTS grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS section_id UUID REFERENCES sections(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS subject_id UUID REFERENCES subjects_courses(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS teacher_id UUID REFERENCES users(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS room_code VARCHAR(120),
            ADD COLUMN IF NOT EXISTS join_url VARCHAR(500),
            ADD COLUMN IF NOT EXISTS host_controls_json JSONB NOT NULL
                DEFAULT '{"lobby": false, "mute_on_entry": true, "allow_screen_share": true, "allow_chat": true, "record_session": false}'::jsonb,
            ADD COLUMN IF NOT EXISTS recording_video_id UUID REFERENCES media_studio_videos(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS ended_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS notes TEXT;

        UPDATE lms_live_sessions ls
        SET teacher_id = COALESCE(ls.teacher_id, ls.host_teacher_id),
            join_url = COALESCE(ls.join_url, ls.meeting_url),
            grade_id = COALESCE(ls.grade_id, c.program_grade_id),
            section_id = COALESCE(ls.section_id, c.section_id),
            subject_id = COALESCE(ls.subject_id, c.subject_id)
        FROM lms_courses c
        WHERE ls.course_id = c.id;

        UPDATE lms_live_sessions
        SET teacher_id = COALESCE(teacher_id, host_teacher_id),
            join_url = COALESCE(join_url, meeting_url)
        WHERE teacher_id IS NULL OR join_url IS NULL;

        CREATE INDEX IF NOT EXISTS idx_lms_live_sessions_edu_scope
            ON lms_live_sessions (campus_id, grade_id, section_id, subject_id, teacher_id, status);
        CREATE INDEX IF NOT EXISTS idx_lms_live_sessions_status_start
            ON lms_live_sessions (status, scheduled_start DESC);

        DROP TRIGGER IF EXISTS trg_audit_lms_live_sessions ON lms_live_sessions;
        CREATE TRIGGER trg_audit_lms_live_sessions
            AFTER INSERT OR UPDATE OR DELETE ON lms_live_sessions
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        ALTER TABLE lms_live_attendance
            ADD COLUMN IF NOT EXISTS user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS last_heartbeat_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS heartbeat_count INT NOT NULL DEFAULT 0 CHECK (heartbeat_count >= 0),
            ADD COLUMN IF NOT EXISTS is_online BOOLEAN NOT NULL DEFAULT FALSE;

        DROP TRIGGER IF EXISTS trg_audit_lms_live_attendance ON lms_live_attendance;
        CREATE TRIGGER trg_audit_lms_live_attendance
            AFTER INSERT OR UPDATE OR DELETE ON lms_live_attendance
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 4. Backfill LMS & Video Studio Permissions for Default Roles
    # ------------------------------------------------------------------
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (VALUES ('lms.*')) AS p(perm)
        WHERE r.code = 'PRINCIPAL'
        ON CONFLICT DO NOTHING;

        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (VALUES ('lms.courses.read'), ('lms.live.join'), ('lms.videos.read')) AS p(perm)
        WHERE r.code IN ('STUDENT', 'PARENT')
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_lms_live_attendance ON lms_live_attendance;
        DROP TRIGGER IF EXISTS trg_audit_lms_live_sessions ON lms_live_sessions;
        DROP TRIGGER IF EXISTS trg_audit_lms_discussion_replies ON lms_discussion_replies;
        DROP TRIGGER IF EXISTS trg_audit_lms_discussions ON lms_discussions;
        DROP TRIGGER IF EXISTS trg_audit_lms_lesson_progress ON lms_lesson_progress;
        DROP TRIGGER IF EXISTS trg_audit_lms_assignments ON lms_assignments;
        DROP TRIGGER IF EXISTS trg_audit_lms_lessons ON lms_lessons;
        DROP TRIGGER IF EXISTS trg_audit_lms_modules ON lms_modules;
        DROP TRIGGER IF EXISTS trg_audit_lms_courses ON lms_courses;

        ALTER TABLE lms_live_sessions DROP COLUMN IF EXISTS recording_video_id;
        ALTER TABLE lms_lessons DROP COLUMN IF EXISTS media_video_id;

        DROP TRIGGER IF EXISTS trg_audit_media_studio_watch_logs ON media_studio_watch_logs;
        DROP TABLE IF EXISTS media_studio_watch_logs CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_media_studio_videos ON media_studio_videos;
        DROP TABLE IF EXISTS media_studio_videos CASCADE;
        """
    )
