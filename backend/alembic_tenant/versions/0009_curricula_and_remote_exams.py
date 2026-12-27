"""Scientific Curricula Control Panels & Full Remote Exams / Proctoring Suite (Phase E3).

Revision ID: 0009_curricula_and_remote_exams
Revises: 0008_document_lifecycle_and_import_jobs
Create Date: 2026-12-26 11:30:00.000000

Tables created in each tenant database:
  Scientific Curricula:
    - curriculum_frameworks       (NATIONAL, IB, BRITISH, AMERICAN, CUSTOM)
    - curricula                   (Linked to programs_or_grades, subjects_courses, lms_courses across PRE0..PG-PHD)
    - curriculum_units            (Ordered units with lesson-plan sign-off workflow & study packets)
    - learning_outcomes           (Standard codes, Bloom levels, LMS lesson & Question Bank links)
    - pacing_guides               (Weekly teacher pacing tracker scoped to campus/section)

  Remote Exams & Proctoring Package:
    - remote_exam_policies        (Per-tenant, per-grade proctoring tier, IEP extra time, PUBLIC exemptions, fee gate)
    - remote_exam_sessions        (Server-authoritative exam window/duration, Maker-Checker publish, audited)
    - remote_exam_submissions     (Idempotent student attempts, auto-save checkpoints, Maker-Checker review, QR permit, audited)
    - remote_exam_events          (Proctoring & session telemetry ledger, immutable row-audit trigger)

  Cross-Module Extensions:
    - document_records.doc_type   -> adds EXAM_ADMISSION_PERMIT
    - bulk_import_jobs.entity_type -> adds EXAM_ROSTER
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0009_curricula_and_remote_exams"
down_revision: Union[str, None] = "0008_document_lifecycle_and_import_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Scientific Curricula Schema
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS curriculum_frameworks (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(40) UNIQUE NOT NULL,
            framework_type VARCHAR(24) NOT NULL
                CHECK (framework_type IN ('NATIONAL', 'IB', 'BRITISH', 'AMERICAN', 'CUSTOM')),
            name_ar VARCHAR(180) NOT NULL,
            name_en VARCHAR(180) NOT NULL,
            authority_name VARCHAR(180),
            description_ar TEXT,
            description_en TEXT,
            is_default BOOLEAN NOT NULL DEFAULT FALSE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS curricula (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            framework_id UUID NOT NULL REFERENCES curriculum_frameworks(id) ON DELETE RESTRICT,
            program_grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            subject_id UUID REFERENCES subjects_courses(id) ON DELETE SET NULL,
            lms_course_id UUID REFERENCES lms_courses(id) ON DELETE SET NULL,
            academic_year_id UUID REFERENCES academic_years(id) ON DELETE SET NULL,
            grade_code VARCHAR(24) NOT NULL,
            sector_scope VARCHAR(16) NOT NULL DEFAULT 'BOTH'
                CHECK (sector_scope IN ('PRIVATE', 'PUBLIC', 'BOTH')),
            code VARCHAR(60) UNIQUE NOT NULL,
            title_ar VARCHAR(220) NOT NULL,
            title_en VARCHAR(220) NOT NULL,
            overview_ar TEXT,
            overview_en TEXT,
            study_packet_media_url TEXT,
            approval_status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
                CHECK (approval_status IN ('DRAFT', 'SUBMITTED', 'APPROVED', 'ARCHIVED')),
            submitted_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            submitted_at TIMESTAMPTZ,
            approved_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            approved_at TIMESTAMPTZ,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (
                approved_by_user_id IS NULL
                OR submitted_by_user_id IS NULL
                OR approved_by_user_id <> submitted_by_user_id
            )
        );
        CREATE INDEX IF NOT EXISTS idx_curricula_grade_campus
            ON curricula (grade_code, campus_id, approval_status);

        CREATE TABLE IF NOT EXISTS curriculum_units (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            curriculum_id UUID NOT NULL REFERENCES curricula(id) ON DELETE CASCADE,
            lms_module_id UUID REFERENCES lms_modules(id) ON DELETE SET NULL,
            unit_no INT NOT NULL CHECK (unit_no >= 1),
            title_ar VARCHAR(220) NOT NULL,
            title_en VARCHAR(220) NOT NULL,
            planned_week_start INT NOT NULL DEFAULT 1 CHECK (planned_week_start >= 1 AND planned_week_start <= 52),
            planned_week_end INT NOT NULL DEFAULT 2 CHECK (planned_week_end >= planned_week_start AND planned_week_end <= 52),
            actual_completion_pct NUMERIC(5,2) NOT NULL DEFAULT 0.00
                CHECK (actual_completion_pct >= 0 AND actual_completion_pct <= 100),
            lesson_plan_status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
                CHECK (lesson_plan_status IN ('DRAFT', 'SUBMITTED', 'SIGNED_OFF')),
            submitted_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            signed_off_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            signed_off_at TIMESTAMPTZ,
            study_packet_media_url TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (curriculum_id, unit_no)
        );
        CREATE INDEX IF NOT EXISTS idx_curriculum_units_curriculum
            ON curriculum_units (curriculum_id, unit_no);

        CREATE TABLE IF NOT EXISTS learning_outcomes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            unit_id UUID NOT NULL REFERENCES curriculum_units(id) ON DELETE CASCADE,
            standard_code VARCHAR(64) NOT NULL,
            statement_ar TEXT NOT NULL,
            statement_en TEXT NOT NULL,
            bloom_level VARCHAR(20) NOT NULL DEFAULT 'UNDERSTAND'
                CHECK (bloom_level IN ('REMEMBER', 'UNDERSTAND', 'APPLY', 'ANALYZE', 'EVALUATE', 'CREATE')),
            ministry_required BOOLEAN NOT NULL DEFAULT TRUE,
            lms_lesson_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            question_bank_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            mastery_pct NUMERIC(5,2) NOT NULL DEFAULT 0.00
                CHECK (mastery_pct >= 0 AND mastery_pct <= 100),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_learning_outcomes_unit_std
            ON learning_outcomes (unit_id, standard_code);

        CREATE TABLE IF NOT EXISTS pacing_guides (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            curriculum_id UUID NOT NULL REFERENCES curricula(id) ON DELETE CASCADE,
            unit_id UUID NOT NULL REFERENCES curriculum_units(id) ON DELETE CASCADE,
            section_id UUID REFERENCES sections(id) ON DELETE SET NULL,
            teacher_id UUID REFERENCES users(id) ON DELETE SET NULL,
            week_number INT NOT NULL CHECK (week_number >= 1 AND week_number <= 52),
            planned_date DATE,
            completed_date DATE,
            status VARCHAR(16) NOT NULL DEFAULT 'ON_TRACK'
                CHECK (status IN ('ON_TRACK', 'AHEAD', 'DELAYED', 'COMPLETED')),
            notes TEXT,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_pacing_guides_teacher_week
            ON pacing_guides (curriculum_id, week_number, status);
        """
    )

    # ------------------------------------------------------------------
    # 2. Remote Exams & Grade-Tiered Proctoring Schema
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS remote_exam_policies (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            grade_code VARCHAR(24) NOT NULL,
            proctoring_tier VARCHAR(32) NOT NULL
                CHECK (proctoring_tier IN ('LIGHT_GUIDED', 'BROWSER_LOCK_TELEMETRY', 'STRICT_IDENTITY_SEB')),
            require_fullscreen BOOLEAN NOT NULL DEFAULT FALSE,
            track_tab_focus BOOLEAN NOT NULL DEFAULT FALSE,
            max_tab_switches INT NOT NULL DEFAULT 5 CHECK (max_tab_switches >= 0 AND max_tab_switches <= 50),
            require_identity_check BOOLEAN NOT NULL DEFAULT FALSE,
            require_webcam_snapshot BOOLEAN NOT NULL DEFAULT FALSE,
            require_screen_guard BOOLEAN NOT NULL DEFAULT FALSE,
            require_seb_token BOOLEAN NOT NULL DEFAULT FALSE,
            disconnect_grace_seconds INT NOT NULL DEFAULT 180 CHECK (disconnect_grace_seconds >= 30 AND disconnect_grace_seconds <= 1800),
            default_iep_extra_pct INT NOT NULL DEFAULT 50 CHECK (default_iep_extra_pct >= 0 AND default_iep_extra_pct <= 200),
            public_ministry_exempt BOOLEAN NOT NULL DEFAULT FALSE,
            require_fee_clearance BOOLEAN NOT NULL DEFAULT FALSE,
            retake_fee_amount NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (retake_fee_amount >= 0),
            retake_fee_currency VARCHAR(8) NOT NULL DEFAULT 'YER',
            maker_checker_required BOOLEAN NOT NULL DEFAULT TRUE,
            updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (campus_id, grade_code)
        );
        CREATE INDEX IF NOT EXISTS idx_remote_exam_policies_grade
            ON remote_exam_policies (grade_code, proctoring_tier);

        CREATE TABLE IF NOT EXISTS remote_exam_sessions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            policy_id UUID REFERENCES remote_exam_policies(id) ON DELETE SET NULL,
            lms_assessment_id UUID REFERENCES lms_assessments(id) ON DELETE SET NULL,
            program_grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            section_id UUID REFERENCES sections(id) ON DELETE SET NULL,
            subject_id UUID REFERENCES subjects_courses(id) ON DELETE SET NULL,
            grade_code VARCHAR(24) NOT NULL,
            exam_code VARCHAR(60) UNIQUE NOT NULL,
            title_ar VARCHAR(220) NOT NULL,
            title_en VARCHAR(220) NOT NULL,
            window_start_at TIMESTAMPTZ NOT NULL,
            window_end_at TIMESTAMPTZ NOT NULL,
            duration_minutes INT NOT NULL CHECK (duration_minutes >= 5 AND duration_minutes <= 360),
            disconnect_grace_seconds INT NOT NULL DEFAULT 180 CHECK (disconnect_grace_seconds >= 30 AND disconnect_grace_seconds <= 1800),
            shuffle_seed VARCHAR(64) NOT NULL,
            require_fee_clearance BOOLEAN NOT NULL DEFAULT FALSE,
            retake_fee_amount NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (retake_fee_amount >= 0),
            status VARCHAR(20) NOT NULL DEFAULT 'SCHEDULED'
                CHECK (status IN ('DRAFT', 'SCHEDULED', 'OPEN', 'CLOSED', 'PUBLISHED')),
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            maker_checker_published_by UUID REFERENCES users(id) ON DELETE SET NULL,
            published_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (window_end_at > window_start_at)
        );
        CREATE INDEX IF NOT EXISTS idx_remote_exam_sessions_campus_grade
            ON remote_exam_sessions (campus_id, grade_code, status);

        DROP TRIGGER IF EXISTS trg_audit_remote_exam_sessions ON remote_exam_sessions;
        CREATE TRIGGER trg_audit_remote_exam_sessions
            AFTER INSERT OR UPDATE OR DELETE ON remote_exam_sessions
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS remote_exam_submissions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            session_id UUID NOT NULL REFERENCES remote_exam_sessions(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            attempt_no INT NOT NULL DEFAULT 1 CHECK (attempt_no >= 1),
            idempotency_key VARCHAR(64) UNIQUE,
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            server_deadline_at TIMESTAMPTZ NOT NULL,
            submitted_at TIMESTAMPTZ,
            iep_extra_minutes INT NOT NULL DEFAULT 0 CHECK (iep_extra_minutes >= 0 AND iep_extra_minutes <= 240),
            fee_clearance_status VARCHAR(28) NOT NULL DEFAULT 'CLEARED'
                CHECK (fee_clearance_status IN ('CLEARED', 'MINISTRY_GRANT_EXEMPT', 'RETAKE_FEE_REQUIRED', 'BLOCKED')),
            permit_document_id UUID REFERENCES document_records(id) ON DELETE SET NULL,
            permit_verification_token VARCHAR(128),
            shuffled_question_order_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            answers_checkpoint_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            auto_saved_at TIMESTAMPTZ,
            raw_score NUMERIC(8,2),
            max_score NUMERIC(8,2) NOT NULL DEFAULT 100.00 CHECK (max_score > 0),
            pct_score NUMERIC(5,2),
            tab_switch_count INT NOT NULL DEFAULT 0 CHECK (tab_switch_count >= 0),
            status VARCHAR(20) NOT NULL DEFAULT 'IN_PROGRESS'
                CHECK (status IN ('NOT_STARTED', 'IN_PROGRESS', 'SUBMITTED', 'FLAGGED', 'INVALIDATED', 'GRADED', 'PUBLISHED')),
            flagged_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            flag_reason TEXT,
            mc_reviewed_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            mc_decision VARCHAR(20) NOT NULL DEFAULT 'PENDING'
                CHECK (mc_decision IN ('PENDING', 'CLEARED', 'INVALIDATED')),
            mc_reviewed_at TIMESTAMPTZ,
            synced_lms_attempt_id UUID REFERENCES lms_assessment_attempts(id) ON DELETE SET NULL,
            synced_exam_result_id UUID REFERENCES exam_results(id) ON DELETE SET NULL,
            gradebook_synced_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (session_id, student_id, attempt_no),
            CHECK (
                mc_reviewed_by_user_id IS NULL
                OR flagged_by_user_id IS NULL
                OR mc_reviewed_by_user_id <> flagged_by_user_id
            )
        );
        CREATE INDEX IF NOT EXISTS idx_remote_exam_submissions_session_status
            ON remote_exam_submissions (session_id, status);

        DROP TRIGGER IF EXISTS trg_audit_remote_exam_submissions ON remote_exam_submissions;
        CREATE TRIGGER trg_audit_remote_exam_submissions
            AFTER INSERT OR UPDATE OR DELETE ON remote_exam_submissions
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS remote_exam_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            session_id UUID NOT NULL REFERENCES remote_exam_sessions(id) ON DELETE CASCADE,
            submission_id UUID NOT NULL REFERENCES remote_exam_submissions(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            event_type VARCHAR(36) NOT NULL
                CHECK (event_type IN (
                    'PREFLIGHT_PASSED', 'SESSION_STARTED', 'AUTOSAVE_CHECKPOINT',
                    'TAB_SWITCH', 'FULLSCREEN_EXIT', 'DISCONNECT', 'RECONNECT',
                    'WEBCAM_CHECK', 'SEB_TOKEN_VERIFIED', 'SEB_TOKEN_MISMATCH',
                    'SUBMITTED', 'FLAGGED', 'MAKER_CHECKER_DECISION'
                )),
            severity VARCHAR(12) NOT NULL DEFAULT 'INFO'
                CHECK (severity IN ('INFO', 'WARN', 'CRITICAL')),
            metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_remote_exam_events_submission_time
            ON remote_exam_events (submission_id, recorded_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_remote_exam_events ON remote_exam_events;
        CREATE TRIGGER trg_audit_remote_exam_events
            AFTER INSERT OR UPDATE OR DELETE ON remote_exam_events
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 3. Cross-Module Check Extensions (QR Exam Admission Permits & Exam Roster Bulk Import)
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE document_records DROP CONSTRAINT IF EXISTS document_records_doc_type_check;
        ALTER TABLE document_records
            ADD CONSTRAINT document_records_doc_type_check
            CHECK (doc_type IN (
                'REPORT_CARD', 'TRANSCRIPT', 'ENROLLMENT_CERTIFICATE',
                'FEE_RECEIPT', 'STAFF_CONTRACT', 'MINISTRY_RETURN',
                'EXAM_ADMISSION_PERMIT', 'CUSTOM_LETTER'
            ));

        ALTER TABLE bulk_import_jobs DROP CONSTRAINT IF EXISTS bulk_import_jobs_entity_type_check;
        ALTER TABLE bulk_import_jobs
            ADD CONSTRAINT bulk_import_jobs_entity_type_check
            CHECK (entity_type IN (
                'STUDENTS', 'GUARDIANS', 'GRADES', 'FEES', 'STAFF', 'TIMETABLES', 'EXAM_ROSTER'
            ));
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_remote_exam_events ON remote_exam_events;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_remote_exam_submissions ON remote_exam_submissions;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_remote_exam_sessions ON remote_exam_sessions;")
    op.execute("DROP TABLE IF EXISTS remote_exam_events;")
    op.execute("DROP TABLE IF EXISTS remote_exam_submissions;")
    op.execute("DROP TABLE IF EXISTS remote_exam_sessions;")
    op.execute("DROP TABLE IF EXISTS remote_exam_policies;")
    op.execute("DROP TABLE IF EXISTS pacing_guides;")
    op.execute("DROP TABLE IF EXISTS learning_outcomes;")
    op.execute("DROP TABLE IF EXISTS curriculum_units;")
    op.execute("DROP TABLE IF EXISTS curricula;")
    op.execute("DROP TABLE IF EXISTS curriculum_frameworks;")
