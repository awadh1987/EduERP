"""Enterprise Online Learning Suite (LMS + Virtual Classroom).

Adds structured bilingual courses, ordered modules, multi-format lessons with
offline edge download flags, granular student lesson progress, Bloom's taxonomy
question bank, timed/shuffled online assessments & idempotent attempts,
rubric-backed assignments & submissions, live virtual classroom sessions &
attendance sync, course/lesson Q&A discussions, and QR-verifiable completion
certificates — while cleanly extending existing `lms_activities` without
breaking Phase 1-9 routes, RBAC/campus ABAC, PgBouncer transaction pooling, or
`audit_logs` immutability triggers.

Revision ID: 0006_online_learning_suite
Revises: 0005_state_machines_and_35_grades
Create Date: 2026-12-26
"""

from __future__ import annotations

from alembic import op

revision: str = "0006_online_learning_suite"
down_revision: str | None = "0005_state_machines_and_35_grades"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- =========================================================================
        -- 1. STRUCTURED COURSES, MODULES, LESSONS & PROGRESS
        -- =========================================================================
        CREATE TABLE IF NOT EXISTS lms_courses (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE RESTRICT,
            program_grade_id UUID NOT NULL REFERENCES programs_or_grades(id) ON DELETE RESTRICT,
            section_id UUID REFERENCES sections(id) ON DELETE SET NULL,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id) ON DELETE RESTRICT,
            teacher_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            academic_term_id UUID NOT NULL REFERENCES academic_terms(id) ON DELETE RESTRICT,
            code VARCHAR(40) NOT NULL,
            title_ar VARCHAR(240) NOT NULL,
            title_en VARCHAR(240) NOT NULL,
            description_ar TEXT,
            description_en TEXT,
            cover_image_url VARCHAR(500),
            is_published BOOLEAN NOT NULL DEFAULT FALSE,
            completion_rule VARCHAR(32) NOT NULL DEFAULT 'ALL_LESSONS_AND_ASSESSMENTS',
            prerequisite_course_id UUID REFERENCES lms_courses(id) ON DELETE SET NULL,
            offline_bundle_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (academic_term_id, code),
            CHECK (
                completion_rule IN (
                    'ALL_LESSONS',
                    'ALL_LESSONS_AND_ASSESSMENTS',
                    'MIN_SCORE_THRESHOLD',
                    'TEACHER_SIGN_OFF'
                )
            ),
            CHECK (prerequisite_course_id IS NULL OR prerequisite_course_id <> id),
            CHECK (
                cover_image_url IS NULL
                OR (
                    cover_image_url LIKE '/media/%'
                    AND cover_image_url NOT LIKE '%..%'
                )
            )
        );
        CREATE INDEX IF NOT EXISTS idx_lms_courses_scope
            ON lms_courses (campus_id, academic_term_id, program_grade_id, is_published);
        CREATE INDEX IF NOT EXISTS idx_lms_courses_teacher
            ON lms_courses (teacher_id, academic_term_id);

        CREATE TABLE IF NOT EXISTS lms_modules (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            course_id UUID NOT NULL REFERENCES lms_courses(id) ON DELETE CASCADE,
            sequence_order INT NOT NULL,
            title_ar VARCHAR(240) NOT NULL,
            title_en VARCHAR(240) NOT NULL,
            summary_ar TEXT,
            summary_en TEXT,
            unlock_at TIMESTAMPTZ,
            prerequisite_module_id UUID REFERENCES lms_modules(id) ON DELETE SET NULL,
            is_published BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (course_id, sequence_order),
            CHECK (sequence_order >= 1),
            CHECK (prerequisite_module_id IS NULL OR prerequisite_module_id <> id)
        );
        CREATE INDEX IF NOT EXISTS idx_lms_modules_course_order
            ON lms_modules (course_id, sequence_order);

        CREATE TABLE IF NOT EXISTS lms_lessons (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            module_id UUID NOT NULL REFERENCES lms_modules(id) ON DELETE CASCADE,
            course_id UUID NOT NULL REFERENCES lms_courses(id) ON DELETE CASCADE,
            sequence_order INT NOT NULL,
            title_ar VARCHAR(240) NOT NULL,
            title_en VARCHAR(240) NOT NULL,
            lesson_type VARCHAR(20) NOT NULL,
            content_media_url VARCHAR(500),
            external_url VARCHAR(500),
            body_html_ar TEXT,
            body_html_en TEXT,
            duration_seconds INT NOT NULL DEFAULT 0,
            is_downloadable BOOLEAN NOT NULL DEFAULT FALSE,
            transcript_ar TEXT,
            transcript_en TEXT,
            is_mandatory BOOLEAN NOT NULL DEFAULT TRUE,
            is_published BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (module_id, sequence_order),
            CHECK (sequence_order >= 1),
            CHECK (duration_seconds >= 0),
            CHECK (
                lesson_type IN (
                    'VIDEO',
                    'DOCUMENT',
                    'SLIDE',
                    'AUDIO',
                    'LINK',
                    'SCORM_H5P',
                    'TEXT_RICH'
                )
            ),
            CHECK (
                content_media_url IS NULL
                OR (
                    content_media_url LIKE '/media/%'
                    AND content_media_url NOT LIKE '%..%'
                )
            ),
            CHECK (
                external_url IS NULL
                OR external_url LIKE 'https://%'
            )
        );
        CREATE INDEX IF NOT EXISTS idx_lms_lessons_course_module
            ON lms_lessons (course_id, module_id, sequence_order);

        CREATE TABLE IF NOT EXISTS lms_lesson_progress (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            lesson_id UUID NOT NULL REFERENCES lms_lessons(id) ON DELETE CASCADE,
            course_id UUID NOT NULL REFERENCES lms_courses(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            status VARCHAR(20) NOT NULL DEFAULT 'NOT_STARTED',
            watched_seconds INT NOT NULL DEFAULT 0,
            last_position_seconds INT NOT NULL DEFAULT 0,
            completed_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (lesson_id, student_id),
            CHECK (status IN ('NOT_STARTED', 'IN_PROGRESS', 'COMPLETED')),
            CHECK (watched_seconds >= 0 AND last_position_seconds >= 0),
            CHECK (
                (status = 'COMPLETED' AND completed_at IS NOT NULL)
                OR (status <> 'COMPLETED')
            )
        );
        CREATE INDEX IF NOT EXISTS idx_lms_lesson_progress_student_course
            ON lms_lesson_progress (student_id, course_id, status);

        -- Cleanly extend legacy lms_activities without breaking existing rows/routes
        ALTER TABLE lms_activities
            ADD COLUMN IF NOT EXISTS course_id UUID REFERENCES lms_courses(id) ON DELETE SET NULL;
        ALTER TABLE lms_activities
            ADD COLUMN IF NOT EXISTS lesson_id UUID REFERENCES lms_lessons(id) ON DELETE SET NULL;
        CREATE INDEX IF NOT EXISTS idx_lms_activities_course_lesson
            ON lms_activities (course_id, lesson_id);

        -- =========================================================================
        -- 2. QUESTION BANK, ASSESSMENTS & RUBRIC ASSIGNMENTS
        -- =========================================================================
        CREATE TABLE IF NOT EXISTS lms_question_bank (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE RESTRICT,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id) ON DELETE RESTRICT,
            program_grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            author_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            topic VARCHAR(160) NOT NULL,
            bloom_level VARCHAR(20) NOT NULL,
            difficulty VARCHAR(16) NOT NULL DEFAULT 'MEDIUM',
            question_type VARCHAR(20) NOT NULL,
            prompt_ar TEXT NOT NULL,
            prompt_en TEXT NOT NULL,
            options_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            correct_answer_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            explanation_ar TEXT,
            explanation_en TEXT,
            default_points NUMERIC(6,2) NOT NULL DEFAULT 1.00,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (
                bloom_level IN (
                    'REMEMBER',
                    'UNDERSTAND',
                    'APPLY',
                    'ANALYZE',
                    'EVALUATE',
                    'CREATE'
                )
            ),
            CHECK (difficulty IN ('EASY', 'MEDIUM', 'HARD')),
            CHECK (
                question_type IN (
                    'MCQ_SINGLE',
                    'MCQ_MULTI',
                    'TRUE_FALSE',
                    'SHORT_ANSWER',
                    'ESSAY',
                    'MATCHING'
                )
            ),
            CHECK (default_points > 0)
        );
        CREATE INDEX IF NOT EXISTS idx_lms_question_bank_filter
            ON lms_question_bank (subject_id, bloom_level, difficulty, question_type)
            WHERE is_active = TRUE;

        CREATE TABLE IF NOT EXISTS lms_assessments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            course_id UUID NOT NULL REFERENCES lms_courses(id) ON DELETE CASCADE,
            module_id UUID REFERENCES lms_modules(id) ON DELETE SET NULL,
            exam_id UUID REFERENCES exams(id) ON DELETE SET NULL,
            created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            title_ar VARCHAR(240) NOT NULL,
            title_en VARCHAR(240) NOT NULL,
            assessment_type VARCHAR(20) NOT NULL,
            question_items_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            time_limit_minutes INT,
            max_attempts INT NOT NULL DEFAULT 1,
            shuffle_questions BOOLEAN NOT NULL DEFAULT TRUE,
            shuffle_options BOOLEAN NOT NULL DEFAULT TRUE,
            max_score NUMERIC(6,2) NOT NULL DEFAULT 100.00,
            pass_score NUMERIC(6,2) NOT NULL DEFAULT 50.00,
            show_answers_after VARCHAR(24) NOT NULL DEFAULT 'AFTER_GRADING',
            available_from TIMESTAMPTZ,
            available_until TIMESTAMPTZ,
            is_published BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (assessment_type IN ('QUIZ', 'MIDTERM', 'FINAL', 'PRACTICE')),
            CHECK (time_limit_minutes IS NULL OR time_limit_minutes > 0),
            CHECK (max_attempts >= 1),
            CHECK (max_score > 0 AND pass_score >= 0 AND pass_score <= max_score),
            CHECK (
                show_answers_after IN (
                    'NEVER',
                    'IMMEDIATELY',
                    'AFTER_DUE_DATE',
                    'AFTER_GRADING'
                )
            ),
            CHECK (
                available_from IS NULL
                OR available_until IS NULL
                OR available_until > available_from
            )
        );
        CREATE INDEX IF NOT EXISTS idx_lms_assessments_course
            ON lms_assessments (course_id, assessment_type, is_published);

        CREATE TABLE IF NOT EXISTS lms_assessment_attempts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            assessment_id UUID NOT NULL REFERENCES lms_assessments(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            attempt_number INT NOT NULL,
            idempotency_key UUID NOT NULL UNIQUE,
            status VARCHAR(28) NOT NULL DEFAULT 'IN_PROGRESS',
            answers_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            grading_breakdown_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            submitted_at TIMESTAMPTZ,
            graded_at TIMESTAMPTZ,
            graded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            raw_score NUMERIC(6,2),
            final_score NUMERIC(6,2),
            instructor_feedback TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (assessment_id, student_id, attempt_number),
            CHECK (attempt_number >= 1),
            CHECK (
                status IN (
                    'IN_PROGRESS',
                    'SUBMITTED',
                    'AUTO_GRADED',
                    'MANUAL_REVIEW_REQUIRED',
                    'GRADED'
                )
            ),
            CHECK (raw_score IS NULL OR raw_score >= 0),
            CHECK (final_score IS NULL OR final_score >= 0),
            CHECK (submitted_at IS NULL OR submitted_at >= started_at)
        );
        CREATE INDEX IF NOT EXISTS idx_lms_assessment_attempts_lookup
            ON lms_assessment_attempts (assessment_id, student_id, status);

        CREATE TABLE IF NOT EXISTS lms_assignments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            course_id UUID NOT NULL REFERENCES lms_courses(id) ON DELETE CASCADE,
            module_id UUID REFERENCES lms_modules(id) ON DELETE SET NULL,
            lesson_id UUID REFERENCES lms_lessons(id) ON DELETE SET NULL,
            exam_id UUID REFERENCES exams(id) ON DELETE SET NULL,
            created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            title_ar VARCHAR(240) NOT NULL,
            title_en VARCHAR(240) NOT NULL,
            instructions_ar TEXT,
            instructions_en TEXT,
            rubric_criteria_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            max_score NUMERIC(6,2) NOT NULL DEFAULT 100.00,
            due_at TIMESTAMPTZ NOT NULL,
            late_policy VARCHAR(24) NOT NULL DEFAULT 'PENALTY_PER_DAY',
            late_penalty_pct_per_day NUMERIC(5,2) NOT NULL DEFAULT 10.00,
            max_late_days INT NOT NULL DEFAULT 5,
            allow_resubmission BOOLEAN NOT NULL DEFAULT TRUE,
            plagiarism_check_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            is_published BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (max_score > 0),
            CHECK (late_policy IN ('REJECT_LATE', 'ALLOW_NO_PENALTY', 'PENALTY_PER_DAY')),
            CHECK (late_penalty_pct_per_day >= 0 AND late_penalty_pct_per_day <= 100),
            CHECK (max_late_days >= 0)
        );
        CREATE INDEX IF NOT EXISTS idx_lms_assignments_course_due
            ON lms_assignments (course_id, due_at);

        CREATE TABLE IF NOT EXISTS lms_assignment_submissions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            assignment_id UUID NOT NULL REFERENCES lms_assignments(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            version_number INT NOT NULL DEFAULT 1,
            status VARCHAR(20) NOT NULL DEFAULT 'DRAFT',
            submission_text TEXT,
            file_media_url VARCHAR(500),
            rubric_scores_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            similarity_score_pct NUMERIC(5,2),
            plagiarism_report_json JSONB,
            is_late BOOLEAN NOT NULL DEFAULT FALSE,
            late_days INT NOT NULL DEFAULT 0,
            raw_score NUMERIC(6,2),
            final_score NUMERIC(6,2),
            instructor_feedback TEXT,
            submitted_at TIMESTAMPTZ,
            graded_at TIMESTAMPTZ,
            graded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (assignment_id, student_id, version_number),
            CHECK (version_number >= 1),
            CHECK (status IN ('DRAFT', 'SUBMITTED', 'GRADED', 'RESUBMITTED')),
            CHECK (late_days >= 0),
            CHECK (similarity_score_pct IS NULL OR (similarity_score_pct >= 0 AND similarity_score_pct <= 100)),
            CHECK (raw_score IS NULL OR raw_score >= 0),
            CHECK (final_score IS NULL OR final_score >= 0),
            CHECK (
                file_media_url IS NULL
                OR (
                    file_media_url LIKE '/media/%'
                    AND file_media_url NOT LIKE '%..%'
                )
            )
        );
        CREATE INDEX IF NOT EXISTS idx_lms_assignment_submissions_lookup
            ON lms_assignment_submissions (assignment_id, student_id, status);

        -- =========================================================================
        -- 3. LIVE VIRTUAL CLASSROOMS, DISCUSSIONS & CERTIFICATES
        -- =========================================================================
        CREATE TABLE IF NOT EXISTS lms_live_sessions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE RESTRICT,
            course_id UUID NOT NULL REFERENCES lms_courses(id) ON DELETE CASCADE,
            module_id UUID REFERENCES lms_modules(id) ON DELETE SET NULL,
            host_teacher_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            title_ar VARCHAR(240) NOT NULL,
            title_en VARCHAR(240) NOT NULL,
            provider VARCHAR(24) NOT NULL,
            meeting_url VARCHAR(500) NOT NULL,
            recording_url VARCHAR(500),
            scheduled_start TIMESTAMPTZ NOT NULL,
            scheduled_end TIMESTAMPTZ NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'SCHEDULED',
            attendance_auto_sync BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (
                provider IN (
                    'JITSI_SELF_HOSTED',
                    'JITSI',
                    'ZOOM',
                    'GOOGLE_MEET',
                    'MS_TEAMS',
                    'TEAMS',
                    'BIGBLUEBUTTON',
                    'CUSTOM_WEBRTC',
                    'CUSTOM_URL'
                )
            ),
            CHECK (status IN ('SCHEDULED', 'LIVE', 'ENDED', 'CANCELLED')),
            CHECK (scheduled_end > scheduled_start),
            CHECK (meeting_url LIKE 'https://%'),
            CHECK (
                recording_url IS NULL
                OR recording_url LIKE 'https://%'
                OR (
                    recording_url LIKE '/media/%'
                    AND recording_url NOT LIKE '%..%'
                )
            )
        );
        CREATE INDEX IF NOT EXISTS idx_lms_live_sessions_course_schedule
            ON lms_live_sessions (course_id, scheduled_start, status);

        CREATE TABLE IF NOT EXISTS lms_live_attendance (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            live_session_id UUID NOT NULL REFERENCES lms_live_sessions(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            joined_at TIMESTAMPTZ NOT NULL,
            left_at TIMESTAMPTZ,
            duration_seconds INT NOT NULL DEFAULT 0,
            synced_attendance_id UUID REFERENCES student_attendance(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (live_session_id, student_id),
            CHECK (duration_seconds >= 0),
            CHECK (left_at IS NULL OR left_at >= joined_at)
        );
        CREATE INDEX IF NOT EXISTS idx_lms_live_attendance_student
            ON lms_live_attendance (student_id, live_session_id);

        CREATE TABLE IF NOT EXISTS lms_discussions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            course_id UUID NOT NULL REFERENCES lms_courses(id) ON DELETE CASCADE,
            lesson_id UUID REFERENCES lms_lessons(id) ON DELETE SET NULL,
            author_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            title_ar VARCHAR(240),
            title_en VARCHAR(240),
            body TEXT NOT NULL,
            is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
            is_resolved BOOLEAN NOT NULL DEFAULT FALSE,
            is_locked BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (title_ar IS NOT NULL OR title_en IS NOT NULL)
        );
        CREATE INDEX IF NOT EXISTS idx_lms_discussions_course_lesson
            ON lms_discussions (course_id, lesson_id, is_pinned DESC, created_at DESC);

        CREATE TABLE IF NOT EXISTS lms_discussion_replies (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            discussion_id UUID NOT NULL REFERENCES lms_discussions(id) ON DELETE CASCADE,
            parent_reply_id UUID REFERENCES lms_discussion_replies(id) ON DELETE CASCADE,
            author_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            body TEXT NOT NULL,
            is_teacher_endorsed BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (parent_reply_id IS NULL OR parent_reply_id <> id)
        );
        CREATE INDEX IF NOT EXISTS idx_lms_discussion_replies_thread
            ON lms_discussion_replies (discussion_id, created_at ASC);

        CREATE TABLE IF NOT EXISTS lms_certificates (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE RESTRICT,
            course_id UUID NOT NULL REFERENCES lms_courses(id) ON DELETE RESTRICT,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
            issued_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            certificate_no VARCHAR(80) NOT NULL UNIQUE,
            verification_token VARCHAR(128) NOT NULL UNIQUE,
            title_ar VARCHAR(240) NOT NULL,
            title_en VARCHAR(240) NOT NULL,
            final_grade_pct NUMERIC(5,2),
            certificate_pdf_url VARCHAR(500),
            template_metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            issued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            revoked_at TIMESTAMPTZ,
            revocation_reason TEXT,
            UNIQUE (course_id, student_id),
            CHECK (final_grade_pct IS NULL OR (final_grade_pct >= 0 AND final_grade_pct <= 100)),
            CHECK (
                certificate_pdf_url IS NULL
                OR (
                    certificate_pdf_url LIKE '/media/%'
                    AND certificate_pdf_url NOT LIKE '%..%'
                )
            )
        );
        CREATE INDEX IF NOT EXISTS idx_lms_certificates_student
            ON lms_certificates (student_id, issued_at DESC);

        -- =========================================================================
        -- 4. IMMUTABLE AUDIT LOG TRIGGERS FOR ACADEMIC INTEGRITY TABLES
        -- =========================================================================
        DROP TRIGGER IF EXISTS trg_audit_lms_assessments ON lms_assessments;
        CREATE TRIGGER trg_audit_lms_assessments
            AFTER INSERT OR UPDATE OR DELETE ON lms_assessments
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_lms_assessment_attempts ON lms_assessment_attempts;
        CREATE TRIGGER trg_audit_lms_assessment_attempts
            AFTER INSERT OR UPDATE OR DELETE ON lms_assessment_attempts
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_lms_assignment_submissions ON lms_assignment_submissions;
        CREATE TRIGGER trg_audit_lms_assignment_submissions
            AFTER INSERT OR UPDATE OR DELETE ON lms_assignment_submissions
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_lms_certificates ON lms_certificates;
        CREATE TRIGGER trg_audit_lms_certificates
            AFTER INSERT OR UPDATE OR DELETE ON lms_certificates
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_lms_certificates ON lms_certificates;
        DROP TRIGGER IF EXISTS trg_audit_lms_assignment_submissions ON lms_assignment_submissions;
        DROP TRIGGER IF EXISTS trg_audit_lms_assessment_attempts ON lms_assessment_attempts;
        DROP TRIGGER IF EXISTS trg_audit_lms_assessments ON lms_assessments;

        DROP INDEX IF EXISTS idx_lms_activities_course_lesson;
        ALTER TABLE lms_activities DROP COLUMN IF EXISTS lesson_id;
        ALTER TABLE lms_activities DROP COLUMN IF EXISTS course_id;

        DROP TABLE IF EXISTS lms_certificates;
        DROP TABLE IF EXISTS lms_discussion_replies;
        DROP TABLE IF EXISTS lms_discussions;
        DROP TABLE IF EXISTS lms_live_attendance;
        DROP TABLE IF EXISTS lms_live_sessions;
        DROP TABLE IF EXISTS lms_assignment_submissions;
        DROP TABLE IF EXISTS lms_assignments;
        DROP TABLE IF EXISTS lms_assessment_attempts;
        DROP TABLE IF EXISTS lms_assessments;
        DROP TABLE IF EXISTS lms_question_bank;
        DROP TABLE IF EXISTS lms_lesson_progress;
        DROP TABLE IF EXISTS lms_lessons;
        DROP TABLE IF EXISTS lms_modules;
        DROP TABLE IF EXISTS lms_courses;
        """
    )
