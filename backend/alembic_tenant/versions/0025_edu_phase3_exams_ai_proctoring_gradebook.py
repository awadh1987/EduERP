"""Education Upgrade Phase 3: Online Exams, AI Multi-Exam Generator, Live Proctoring & Weighted Gradebook.

Revision ID: 0025_edu_phase3_exams_ai_proctoring_gradebook
Revises: 0024_edu_phase2_lms_live_video_studio
Create Date: 2026-12-27

Schema extensions in each tenant database:
  1. Enterprise Weighted Gradebook:
     - `grading_scales` (configurable letter grades & GPA points per tenant, seeded with default 4.0 scale)
     - `gradebook_categories` (per Subject / Academic Year / Term weights, 100% validation in API)
     - `gradebook_entries` (columns optionally linked to `remote_exam_sessions` or `lms_assignments`)
     - `gradebook_scores` (student raw score, excused flag, comment, moderation & lock timestamps)
  2. Question Bank & Multi-Version Exam Templates:
     - `exam_question_bank` (8 question types, bilingual prompts, options, correct answers, rubrics,
       difficulty, Bloom's taxonomy, media attachment)
     - `exam_templates` & `exam_template_questions` (`MANUAL` | `AI_GENERATED`, blueprint JSON,
       version A/B/C, shuffle toggles, proctoring config JSON, grading category link)
     - Extends `remote_exam_sessions` with template/version/proctoring/accommodations/publish columns
  3. Proctored Sessions & Attempts:
     - `exam_attempts` (server-side timer, objective/manual/total score, risk score, status)
     - `exam_attempt_answers` (autosaved answers, file upload path, auto/manual rubric grading)
     - `exam_proctor_events` (`TAB_SWITCH|FULLSCREEN_EXIT|COPY_ATTEMPT|WEBCAM_SNAPSHOT|MULTIPLE_FACES|PROCTOR_WARNING`)
  4. Audit Triggers (`record_row_audit_event()`) & Role Permission backfills.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0025_edu_phase3_exams_ai_proctoring_gradebook"
down_revision: Union[str, None] = "0024_edu_phase2_lms_live_video_studio"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Enterprise Weighted Gradebook (`grading_scales`, `gradebook_categories`,
    #    `gradebook_entries`, `gradebook_scores`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS grading_scales (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            code VARCHAR(40) NOT NULL UNIQUE,
            name_en VARCHAR(180) NOT NULL,
            name_ar VARCHAR(180) NOT NULL,
            is_default BOOLEAN NOT NULL DEFAULT FALSE,
            bands_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_grading_scales_default
            ON grading_scales (is_default DESC, created_at ASC);

        DROP TRIGGER IF EXISTS trg_audit_grading_scales ON grading_scales;
        CREATE TRIGGER trg_audit_grading_scales
            AFTER INSERT OR UPDATE OR DELETE ON grading_scales
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        INSERT INTO grading_scales (code, name_en, name_ar, is_default, bands_json)
        SELECT
            'STANDARD_4_0',
            'Standard 4.0 GPA Scale',
            'مقياس التقديرات القياسي (4.0)',
            TRUE,
            '[
                {"letter": "A+", "min_pct": 95, "max_pct": 100, "gpa": 4.00, "label_en": "Distinction", "label_ar": "ممتاز مرتفع"},
                {"letter": "A",  "min_pct": 90, "max_pct": 94.99, "gpa": 3.75, "label_en": "Excellent", "label_ar": "ممتاز"},
                {"letter": "B+", "min_pct": 85, "max_pct": 89.99, "gpa": 3.50, "label_en": "Very Good High", "label_ar": "جيد جداً مرتفع"},
                {"letter": "B",  "min_pct": 80, "max_pct": 84.99, "gpa": 3.00, "label_en": "Very Good", "label_ar": "جيد جداً"},
                {"letter": "C+", "min_pct": 75, "max_pct": 79.99, "gpa": 2.50, "label_en": "Good High", "label_ar": "جيد مرتفع"},
                {"letter": "C",  "min_pct": 70, "max_pct": 74.99, "gpa": 2.00, "label_en": "Good", "label_ar": "جيد"},
                {"letter": "D",  "min_pct": 60, "max_pct": 69.99, "gpa": 1.00, "label_en": "Pass", "label_ar": "مقبول"},
                {"letter": "F",  "min_pct": 0,  "max_pct": 59.99, "gpa": 0.00, "label_en": "Fail", "label_ar": "راسب"}
            ]'::jsonb
        WHERE NOT EXISTS (SELECT 1 FROM grading_scales WHERE code = 'STANDARD_4_0');

        CREATE TABLE IF NOT EXISTS gradebook_categories (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id) ON DELETE CASCADE,
            academic_year_id UUID NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            academic_term_id UUID REFERENCES academic_terms(id) ON DELETE SET NULL,
            program_grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            code VARCHAR(40) NOT NULL,
            name_en VARCHAR(160) NOT NULL,
            name_ar VARCHAR(160) NOT NULL,
            weight_pct NUMERIC(5,2) NOT NULL CHECK (weight_pct > 0 AND weight_pct <= 100),
            drop_lowest_count INT NOT NULL DEFAULT 0 CHECK (drop_lowest_count >= 0),
            display_order INT NOT NULL DEFAULT 1 CHECK (display_order >= 0),
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_gradebook_categories_scope
            ON gradebook_categories (subject_id, academic_year_id, academic_term_id, display_order);

        DROP TRIGGER IF EXISTS trg_audit_gradebook_categories ON gradebook_categories;
        CREATE TRIGGER trg_audit_gradebook_categories
            AFTER INSERT OR UPDATE OR DELETE ON gradebook_categories
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS gradebook_entries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            category_id UUID NOT NULL REFERENCES gradebook_categories(id) ON DELETE CASCADE,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id) ON DELETE CASCADE,
            academic_year_id UUID NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            academic_term_id UUID REFERENCES academic_terms(id) ON DELETE SET NULL,
            section_id UUID REFERENCES sections(id) ON DELETE SET NULL,
            title_en VARCHAR(220) NOT NULL,
            title_ar VARCHAR(220) NOT NULL,
            max_score NUMERIC(8,2) NOT NULL DEFAULT 100.00 CHECK (max_score > 0),
            entry_date DATE NOT NULL DEFAULT CURRENT_DATE,
            exam_session_id UUID REFERENCES remote_exam_sessions(id) ON DELETE SET NULL,
            lms_assignment_id UUID REFERENCES lms_assignments(id) ON DELETE SET NULL,
            is_published BOOLEAN NOT NULL DEFAULT FALSE,
            published_at TIMESTAMPTZ,
            is_locked BOOLEAN NOT NULL DEFAULT FALSE,
            locked_at TIMESTAMPTZ,
            locked_by UUID REFERENCES users(id) ON DELETE SET NULL,
            display_order INT NOT NULL DEFAULT 1,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_gradebook_entries_scope
            ON gradebook_entries (subject_id, academic_year_id, academic_term_id, section_id, category_id);
        CREATE INDEX IF NOT EXISTS idx_gradebook_entries_links
            ON gradebook_entries (exam_session_id, lms_assignment_id);

        DROP TRIGGER IF EXISTS trg_audit_gradebook_entries ON gradebook_entries;
        CREATE TRIGGER trg_audit_gradebook_entries
            AFTER INSERT OR UPDATE OR DELETE ON gradebook_entries
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS gradebook_scores (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            entry_id UUID NOT NULL REFERENCES gradebook_entries(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            raw_score NUMERIC(8,2) CHECK (raw_score IS NULL OR raw_score >= 0),
            excused BOOLEAN NOT NULL DEFAULT FALSE,
            comment TEXT,
            moderated_by UUID REFERENCES users(id) ON DELETE SET NULL,
            moderated_at TIMESTAMPTZ,
            locked_at TIMESTAMPTZ,
            source_type VARCHAR(24) NOT NULL DEFAULT 'MANUAL'
                CHECK (source_type IN ('MANUAL', 'REMOTE_EXAM', 'LMS_ASSIGNMENT')),
            source_ref_id UUID,
            updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (entry_id, student_id)
        );

        CREATE INDEX IF NOT EXISTS idx_gradebook_scores_entry
            ON gradebook_scores (entry_id, student_id);
        CREATE INDEX IF NOT EXISTS idx_gradebook_scores_student
            ON gradebook_scores (student_id, updated_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_gradebook_scores ON gradebook_scores;
        CREATE TRIGGER trg_audit_gradebook_scores
            AFTER INSERT OR UPDATE OR DELETE ON gradebook_scores
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 2. Question Bank & Multi-Version Exam Templates
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS exam_question_bank (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id) ON DELETE CASCADE,
            grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            curriculum_unit_id UUID REFERENCES curriculum_units(id) ON DELETE SET NULL,
            question_type VARCHAR(24) NOT NULL
                CHECK (question_type IN (
                    'MCQ', 'MULTI_SELECT', 'TRUE_FALSE', 'SHORT_ANSWER',
                    'ESSAY', 'MATCHING', 'FILL_BLANK', 'FILE_UPLOAD'
                )),
            prompt_en TEXT NOT NULL,
            prompt_ar TEXT NOT NULL,
            options_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            correct_answer_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            rubric_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            difficulty VARCHAR(12) NOT NULL DEFAULT 'MEDIUM'
                CHECK (difficulty IN ('EASY', 'MEDIUM', 'HARD')),
            blooms_level VARCHAR(20) NOT NULL DEFAULT 'UNDERSTAND'
                CHECK (blooms_level IN ('REMEMBER', 'UNDERSTAND', 'APPLY', 'ANALYZE', 'EVALUATE', 'CREATE')),
            default_marks NUMERIC(6,2) NOT NULL DEFAULT 1.00 CHECK (default_marks > 0),
            media_attachment_id UUID,
            tags_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_exam_question_bank_scope
            ON exam_question_bank (subject_id, grade_id, curriculum_unit_id, question_type, difficulty);
        CREATE INDEX IF NOT EXISTS idx_exam_question_bank_active
            ON exam_question_bank (is_active, created_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_exam_question_bank ON exam_question_bank;
        CREATE TRIGGER trg_audit_exam_question_bank
            AFTER INSERT OR UPDATE OR DELETE ON exam_question_bank
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS exam_templates (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id) ON DELETE CASCADE,
            grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            academic_year_id UUID REFERENCES academic_years(id) ON DELETE SET NULL,
            academic_term_id UUID REFERENCES academic_terms(id) ON DELETE SET NULL,
            code VARCHAR(64) NOT NULL,
            title_en VARCHAR(240) NOT NULL,
            title_ar VARCHAR(240) NOT NULL,
            instructions_en TEXT,
            instructions_ar TEXT,
            generation_mode VARCHAR(20) NOT NULL DEFAULT 'MANUAL'
                CHECK (generation_mode IN ('MANUAL', 'AI_GENERATED')),
            blueprint_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            version_code VARCHAR(8) NOT NULL DEFAULT 'A',
            parent_group_id UUID,
            shuffle_questions BOOLEAN NOT NULL DEFAULT TRUE,
            shuffle_options BOOLEAN NOT NULL DEFAULT TRUE,
            duration_minutes INT NOT NULL DEFAULT 60 CHECK (duration_minutes >= 5 AND duration_minutes <= 360),
            total_marks NUMERIC(8,2) NOT NULL DEFAULT 0.00 CHECK (total_marks >= 0),
            proctoring_config_json JSONB NOT NULL DEFAULT '{
                "require_fullscreen": true,
                "block_copy_paste": true,
                "max_tab_switches": 3,
                "webcam_interval_sec": 0,
                "ip_lock": false
            }'::jsonb,
            grading_category_id UUID REFERENCES gradebook_categories(id) ON DELETE SET NULL,
            ai_meta_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            status VARCHAR(20) NOT NULL DEFAULT 'PUBLISHED'
                CHECK (status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')),
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_exam_templates_scope
            ON exam_templates (subject_id, grade_id, parent_group_id, version_code, created_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_exam_templates ON exam_templates;
        CREATE TRIGGER trg_audit_exam_templates
            AFTER INSERT OR UPDATE OR DELETE ON exam_templates
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS exam_template_questions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            template_id UUID NOT NULL REFERENCES exam_templates(id) ON DELETE CASCADE,
            question_id UUID REFERENCES exam_question_bank(id) ON DELETE SET NULL,
            version_code VARCHAR(8) NOT NULL DEFAULT 'A',
            sequence_order INT NOT NULL DEFAULT 1 CHECK (sequence_order >= 1),
            marks NUMERIC(6,2) NOT NULL DEFAULT 1.00 CHECK (marks > 0),
            question_type VARCHAR(24) NOT NULL
                CHECK (question_type IN (
                    'MCQ', 'MULTI_SELECT', 'TRUE_FALSE', 'SHORT_ANSWER',
                    'ESSAY', 'MATCHING', 'FILL_BLANK', 'FILE_UPLOAD'
                )),
            prompt_en TEXT NOT NULL,
            prompt_ar TEXT NOT NULL,
            options_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            correct_answer_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            rubric_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            difficulty VARCHAR(12) NOT NULL DEFAULT 'MEDIUM'
                CHECK (difficulty IN ('EASY', 'MEDIUM', 'HARD')),
            blooms_level VARCHAR(20) NOT NULL DEFAULT 'UNDERSTAND',
            media_attachment_id UUID,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_exam_template_questions_tpl
            ON exam_template_questions (template_id, sequence_order ASC);

        DROP TRIGGER IF EXISTS trg_audit_exam_template_questions ON exam_template_questions;
        CREATE TRIGGER trg_audit_exam_template_questions
            AFTER INSERT OR UPDATE OR DELETE ON exam_template_questions
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- Extend existing `remote_exam_sessions` for Phase 3 multi-version templates & proctoring
        ALTER TABLE remote_exam_sessions
            ADD COLUMN IF NOT EXISTS template_id UUID REFERENCES exam_templates(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS generation_mode VARCHAR(20) NOT NULL DEFAULT 'MANUAL',
            ADD COLUMN IF NOT EXISTS blueprint_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS version_code VARCHAR(16) NOT NULL DEFAULT 'A',
            ADD COLUMN IF NOT EXISTS version_template_map_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS shuffle_questions BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS shuffle_options BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS proctoring_config_json JSONB NOT NULL DEFAULT '{
                "require_fullscreen": true,
                "block_copy_paste": true,
                "max_tab_switches": 3,
                "webcam_interval_sec": 0,
                "ip_lock": false
            }'::jsonb,
            ADD COLUMN IF NOT EXISTS grading_category_id UUID REFERENCES gradebook_categories(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS late_entry_cutoff_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS accommodations_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS results_published BOOLEAN NOT NULL DEFAULT FALSE,
            ADD COLUMN IF NOT EXISTS results_published_at TIMESTAMPTZ;

        ALTER TABLE remote_exam_sessions
            DROP CONSTRAINT IF EXISTS remote_exam_sessions_generation_mode_check;
        ALTER TABLE remote_exam_sessions
            ADD CONSTRAINT remote_exam_sessions_generation_mode_check
            CHECK (generation_mode IN ('MANUAL', 'AI_GENERATED'));

        CREATE INDEX IF NOT EXISTS idx_remote_exam_sessions_template
            ON remote_exam_sessions (template_id, subject_id, section_id);
        """
    )

    # ------------------------------------------------------------------
    # 3. Proctored Exam Attempts, Answers & Proctor Events
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS exam_attempts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            session_id UUID NOT NULL REFERENCES remote_exam_sessions(id) ON DELETE CASCADE,
            template_id UUID REFERENCES exam_templates(id) ON DELETE SET NULL,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            version_code VARCHAR(8) NOT NULL DEFAULT 'A',
            attempt_no INT NOT NULL DEFAULT 1 CHECK (attempt_no >= 1),
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            deadline_at TIMESTAMPTZ NOT NULL,
            extra_minutes INT NOT NULL DEFAULT 0 CHECK (extra_minutes >= 0 AND extra_minutes <= 300),
            submitted_at TIMESTAMPTZ,
            status VARCHAR(20) NOT NULL DEFAULT 'IN_PROGRESS'
                CHECK (status IN ('IN_PROGRESS', 'SUBMITTED', 'AUTO_SUBMITTED', 'GRADED', 'FLAGGED')),
            question_order_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            option_order_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            objective_score NUMERIC(8,2) NOT NULL DEFAULT 0.00 CHECK (objective_score >= 0),
            manual_score NUMERIC(8,2) NOT NULL DEFAULT 0.00 CHECK (manual_score >= 0),
            total_score NUMERIC(8,2) NOT NULL DEFAULT 0.00 CHECK (total_score >= 0),
            max_score NUMERIC(8,2) NOT NULL DEFAULT 100.00 CHECK (max_score > 0),
            risk_score INT NOT NULL DEFAULT 0 CHECK (risk_score >= 0 AND risk_score <= 100),
            tab_switch_count INT NOT NULL DEFAULT 0 CHECK (tab_switch_count >= 0),
            fullscreen_exit_count INT NOT NULL DEFAULT 0 CHECK (fullscreen_exit_count >= 0),
            copy_attempt_count INT NOT NULL DEFAULT 0 CHECK (copy_attempt_count >= 0),
            warning_count INT NOT NULL DEFAULT 0 CHECK (warning_count >= 0),
            last_activity_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            client_ip VARCHAR(64),
            gradebook_synced_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (session_id, student_id, attempt_no)
        );

        CREATE INDEX IF NOT EXISTS idx_exam_attempts_session_status
            ON exam_attempts (session_id, status, risk_score DESC);
        CREATE INDEX IF NOT EXISTS idx_exam_attempts_student
            ON exam_attempts (student_id, started_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_exam_attempts ON exam_attempts;
        CREATE TRIGGER trg_audit_exam_attempts
            AFTER INSERT OR UPDATE OR DELETE ON exam_attempts
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS exam_attempt_answers (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            attempt_id UUID NOT NULL REFERENCES exam_attempts(id) ON DELETE CASCADE,
            template_question_id UUID NOT NULL REFERENCES exam_template_questions(id) ON DELETE CASCADE,
            answer_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            file_storage_path TEXT,
            original_filename VARCHAR(255),
            mime_type VARCHAR(128),
            is_auto_graded BOOLEAN NOT NULL DEFAULT FALSE,
            auto_score NUMERIC(8,2) CHECK (auto_score IS NULL OR auto_score >= 0),
            manual_score NUMERIC(8,2) CHECK (manual_score IS NULL OR manual_score >= 0),
            final_score NUMERIC(8,2) CHECK (final_score IS NULL OR final_score >= 0),
            max_marks NUMERIC(8,2) NOT NULL DEFAULT 1.00 CHECK (max_marks > 0),
            grader_feedback TEXT,
            rubric_scores_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            graded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            graded_at TIMESTAMPTZ,
            answered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (attempt_id, template_question_id),
            CHECK (
                file_storage_path IS NULL
                OR (file_storage_path LIKE '/media/%' AND file_storage_path NOT LIKE '%..%')
            )
        );

        CREATE INDEX IF NOT EXISTS idx_exam_attempt_answers_attempt
            ON exam_attempt_answers (attempt_id, is_auto_graded);

        DROP TRIGGER IF EXISTS trg_audit_exam_attempt_answers ON exam_attempt_answers;
        CREATE TRIGGER trg_audit_exam_attempt_answers
            AFTER INSERT OR UPDATE OR DELETE ON exam_attempt_answers
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS exam_proctor_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            attempt_id UUID NOT NULL REFERENCES exam_attempts(id) ON DELETE CASCADE,
            session_id UUID NOT NULL REFERENCES remote_exam_sessions(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            event_type VARCHAR(32) NOT NULL
                CHECK (event_type IN (
                    'TAB_SWITCH', 'FULLSCREEN_EXIT', 'COPY_ATTEMPT',
                    'WEBCAM_SNAPSHOT', 'MULTIPLE_FACES', 'PROCTOR_WARNING'
                )),
            severity VARCHAR(12) NOT NULL DEFAULT 'MEDIUM'
                CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
            risk_delta INT NOT NULL DEFAULT 0 CHECK (risk_delta >= 0),
            snapshot_path TEXT,
            payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            actor_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (
                snapshot_path IS NULL
                OR (snapshot_path LIKE '/media/%' AND snapshot_path NOT LIKE '%..%')
            )
        );

        CREATE INDEX IF NOT EXISTS idx_exam_proctor_events_attempt
            ON exam_proctor_events (attempt_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_exam_proctor_events_session
            ON exam_proctor_events (session_id, created_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_exam_proctor_events ON exam_proctor_events;
        CREATE TRIGGER trg_audit_exam_proctor_events
            AFTER INSERT OR UPDATE OR DELETE ON exam_proctor_events
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 4. Backfill Phase 3 Role Permissions for Existing Tenants
    # ------------------------------------------------------------------
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (VALUES
            ('remote_exams.*'),
            ('academics:exams:read'),
            ('academics:exams:write'),
            ('academics:exams:approve'),
            ('academics.gradebook.*')
        ) AS p(perm)
        WHERE r.code = 'PRINCIPAL'
        ON CONFLICT DO NOTHING;

        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (VALUES
            ('remote_exams.read'),
            ('remote_exams.write'),
            ('academics:exams:read'),
            ('academics:exams:write'),
            ('academics.gradebook.read'),
            ('academics.gradebook.write'),
            ('academics.reports.read')
        ) AS p(perm)
        WHERE r.code = 'TEACHER'
        ON CONFLICT DO NOTHING;

        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (VALUES
            ('academics:exams:take'),
            ('remote_exams.take'),
            ('academics.gradebook.portal.read')
        ) AS p(perm)
        WHERE r.code = 'STUDENT'
        ON CONFLICT DO NOTHING;

        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (VALUES
            ('academics.gradebook.portal.read'),
            ('remote_exams.portal.read')
        ) AS p(perm)
        WHERE r.code = 'PARENT'
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_exam_proctor_events ON exam_proctor_events;
        DROP TABLE IF EXISTS exam_proctor_events CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_exam_attempt_answers ON exam_attempt_answers;
        DROP TABLE IF EXISTS exam_attempt_answers CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_exam_attempts ON exam_attempts;
        DROP TABLE IF EXISTS exam_attempts CASCADE;

        ALTER TABLE remote_exam_sessions
            DROP COLUMN IF EXISTS template_id,
            DROP COLUMN IF EXISTS grading_category_id;

        DROP TRIGGER IF EXISTS trg_audit_exam_template_questions ON exam_template_questions;
        DROP TABLE IF EXISTS exam_template_questions CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_exam_templates ON exam_templates;
        DROP TABLE IF EXISTS exam_templates CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_exam_question_bank ON exam_question_bank;
        DROP TABLE IF EXISTS exam_question_bank CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_gradebook_scores ON gradebook_scores;
        DROP TABLE IF EXISTS gradebook_scores CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_gradebook_entries ON gradebook_entries;
        DROP TABLE IF EXISTS gradebook_entries CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_gradebook_categories ON gradebook_categories;
        DROP TABLE IF EXISTS gradebook_categories CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_grading_scales ON grading_scales;
        DROP TABLE IF EXISTS grading_scales CASCADE;
        """
    )
