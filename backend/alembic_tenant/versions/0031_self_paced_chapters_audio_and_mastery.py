"""Higher-Ed & Academy Upgrade Phase U2: Self-Paced Chapter + Audio Learning Player, Cloud Auto-Save Resume & Mastery Quizzes.

Revision ID: 0031_self_paced_chapters_audio_and_mastery
Revises: 0030_higher_ed_admissions_and_student_affairs
Create Date: 2026-12-27

Schema extensions in each tenant database:
  1. Extend `lms_courses` with hybrid delivery mode, estimated hours, mastery pass threshold,
     unlimited free retakes policy, linked mastery `exam_templates.id`, lifetime access, and pricing.
  2. Create audited tables (all wired to `record_row_audit_event()`):
       - `self_paced_chapters` (with bilingual audio path & `process_steps_json` mental-model loop pills)
       - `self_paced_topics` (bilingual markdown, `real_world_case_json`, bilingual audio path)
       - `learner_chapter_progress` (exact cloud auto-save resume state & mastery quiz tracking)
  3. Backfill RBAC permissions for self-paced chapter authoring, audio streaming, player state, and mastery quizzes.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0031_self_paced_chapters_audio_and_mastery"
down_revision: Union[str, None] = "0030_higher_ed_admissions_and_student_affairs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Extend `lms_courses` for Self-Paced & Blended Hybrid Delivery
        -- ------------------------------------------------------------------
        ALTER TABLE lms_courses
            ADD COLUMN IF NOT EXISTS delivery_mode VARCHAR(32) NOT NULL DEFAULT 'BLENDED_HYBRID',
            ADD COLUMN IF NOT EXISTS estimated_hours NUMERIC(6, 2) NOT NULL DEFAULT 10.00,
            ADD COLUMN IF NOT EXISTS self_paced_retakes_unlimited BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS mastery_pass_percent NUMERIC(5, 2) NOT NULL DEFAULT 70.00,
            ADD COLUMN IF NOT EXISTS mastery_exam_template_id UUID REFERENCES exam_templates(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS lifetime_access BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS price_amount NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS currency_code VARCHAR(8) NOT NULL DEFAULT 'USD';

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_lms_courses_delivery_mode'
            ) THEN
                ALTER TABLE lms_courses
                    ADD CONSTRAINT ck_lms_courses_delivery_mode
                    CHECK (delivery_mode IN ('LIVE_COHORT', 'SELF_PACED_CHAPTERS', 'BLENDED_HYBRID'));
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_lms_courses_estimated_hours'
            ) THEN
                ALTER TABLE lms_courses
                    ADD CONSTRAINT ck_lms_courses_estimated_hours
                    CHECK (estimated_hours >= 0);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_lms_courses_mastery_pass_percent'
            ) THEN
                ALTER TABLE lms_courses
                    ADD CONSTRAINT ck_lms_courses_mastery_pass_percent
                    CHECK (mastery_pass_percent >= 0 AND mastery_pass_percent <= 100);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_lms_courses_price_amount'
            ) THEN
                ALTER TABLE lms_courses
                    ADD CONSTRAINT ck_lms_courses_price_amount
                    CHECK (price_amount >= 0);
            END IF;
        END $$;

        CREATE INDEX IF NOT EXISTS idx_lms_courses_delivery_mode
            ON lms_courses (delivery_mode, is_published);

        -- ------------------------------------------------------------------
        -- 2. Self-Paced Chapters (`self_paced_chapters`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS self_paced_chapters (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            lms_course_id       UUID NOT NULL REFERENCES lms_courses(id) ON DELETE CASCADE,
            chapter_order       INTEGER NOT NULL DEFAULT 1 CHECK (chapter_order >= 1),
            title_ar            VARCHAR(240) NOT NULL,
            title_en            VARCHAR(240) NOT NULL,
            estimated_minutes   INTEGER NOT NULL DEFAULT 15 CHECK (estimated_minutes >= 1),
            summary_ar          TEXT,
            summary_en          TEXT,
            process_steps_json  JSONB NOT NULL DEFAULT '[]'::jsonb,
            audio_file_path_ar  VARCHAR(500)
                CHECK (audio_file_path_ar IS NULL OR (audio_file_path_ar LIKE '/media/%' AND audio_file_path_ar NOT LIKE '%..%')),
            audio_file_path_en  VARCHAR(500)
                CHECK (audio_file_path_en IS NULL OR (audio_file_path_en LIKE '/media/%' AND audio_file_path_en NOT LIKE '%..%')),
            is_published        BOOLEAN NOT NULL DEFAULT TRUE,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_self_paced_chapters_course_order
            ON self_paced_chapters (lms_course_id, chapter_order ASC, created_at ASC);

        DROP TRIGGER IF EXISTS trg_audit_self_paced_chapters ON self_paced_chapters;
        CREATE TRIGGER trg_audit_self_paced_chapters
            AFTER INSERT OR UPDATE OR DELETE ON self_paced_chapters
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 3. Self-Paced Topics (`self_paced_topics`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS self_paced_topics (
            id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id           UUID NOT NULL REFERENCES self_paced_chapters(id) ON DELETE CASCADE,
            topic_order          INTEGER NOT NULL DEFAULT 1 CHECK (topic_order >= 1),
            title_ar             VARCHAR(240) NOT NULL,
            title_en             VARCHAR(240) NOT NULL,
            body_markdown_ar     TEXT NOT NULL DEFAULT '',
            body_markdown_en     TEXT NOT NULL DEFAULT '',
            real_world_case_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            audio_file_path_ar   VARCHAR(500)
                CHECK (audio_file_path_ar IS NULL OR (audio_file_path_ar LIKE '/media/%' AND audio_file_path_ar NOT LIKE '%..%')),
            audio_file_path_en   VARCHAR(500)
                CHECK (audio_file_path_en IS NULL OR (audio_file_path_en LIKE '/media/%' AND audio_file_path_en NOT LIKE '%..%')),
            created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_self_paced_topics_chapter_order
            ON self_paced_topics (chapter_id, topic_order ASC, created_at ASC);

        DROP TRIGGER IF EXISTS trg_audit_self_paced_topics ON self_paced_topics;
        CREATE TRIGGER trg_audit_self_paced_topics
            AFTER INSERT OR UPDATE OR DELETE ON self_paced_topics
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 4. Learner Cloud Auto-Save Progress & Mastery State (`learner_chapter_progress`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS learner_chapter_progress (
            id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id                  UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            lms_course_id            UUID NOT NULL REFERENCES lms_courses(id) ON DELETE CASCADE,
            last_chapter_id          UUID REFERENCES self_paced_chapters(id) ON DELETE SET NULL,
            last_topic_id            UUID REFERENCES self_paced_topics(id) ON DELETE SET NULL,
            completed_topic_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            audio_position_seconds   INTEGER NOT NULL DEFAULT 0 CHECK (audio_position_seconds >= 0),
            scroll_percent           NUMERIC(5, 2) NOT NULL DEFAULT 0.00
                CHECK (scroll_percent >= 0 AND scroll_percent <= 100),
            progress_percent         NUMERIC(5, 2) NOT NULL DEFAULT 0.00
                CHECK (progress_percent >= 0 AND progress_percent <= 100),
            quiz_attempts_count      INTEGER NOT NULL DEFAULT 0 CHECK (quiz_attempts_count >= 0),
            quiz_passed              BOOLEAN NOT NULL DEFAULT FALSE,
            best_quiz_score          NUMERIC(5, 2)
                CHECK (best_quiz_score IS NULL OR (best_quiz_score >= 0 AND best_quiz_score <= 100)),
            completed_at             TIMESTAMPTZ,
            updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_learner_chapter_progress_user_course UNIQUE (user_id, lms_course_id)
        );

        CREATE INDEX IF NOT EXISTS idx_learner_chapter_progress_course
            ON learner_chapter_progress (lms_course_id, quiz_passed, updated_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_learner_chapter_progress ON learner_chapter_progress;
        CREATE TRIGGER trg_audit_learner_chapter_progress
            AFTER INSERT OR UPDATE OR DELETE ON learner_chapter_progress
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 5. Backfill RBAC Permissions for Self-Paced Chapters, Audio & Mastery Quizzes
        -- ------------------------------------------------------------------
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (
            VALUES
                ('PRINCIPAL', 'lms.chapters.read'),
                ('PRINCIPAL', 'lms.chapters.write'),
                ('PRINCIPAL', 'lms.audio.upload'),
                ('PRINCIPAL', 'lms.audio.stream'),
                ('PRINCIPAL', 'lms.player.read'),
                ('PRINCIPAL', 'lms.player.write'),
                ('PRINCIPAL', 'lms.mastery_quiz.read'),
                ('PRINCIPAL', 'lms.mastery_quiz.write'),
                ('PRINCIPAL', 'lms.mastery_quiz.take'),
                ('TEACHER', 'lms.chapters.read'),
                ('TEACHER', 'lms.chapters.write'),
                ('TEACHER', 'lms.audio.upload'),
                ('TEACHER', 'lms.audio.stream'),
                ('TEACHER', 'lms.player.read'),
                ('TEACHER', 'lms.player.write'),
                ('TEACHER', 'lms.mastery_quiz.read'),
                ('TEACHER', 'lms.mastery_quiz.write'),
                ('TEACHER', 'lms.mastery_quiz.take'),
                ('ACADEMIC_COORDINATOR', 'lms.chapters.read'),
                ('ACADEMIC_COORDINATOR', 'lms.chapters.write'),
                ('ACADEMIC_COORDINATOR', 'lms.audio.upload'),
                ('ACADEMIC_COORDINATOR', 'lms.audio.stream'),
                ('ACADEMIC_COORDINATOR', 'lms.player.read'),
                ('ACADEMIC_COORDINATOR', 'lms.mastery_quiz.read'),
                ('ACADEMIC_COORDINATOR', 'lms.mastery_quiz.write'),
                ('REGISTRAR', 'lms.chapters.read'),
                ('REGISTRAR', 'lms.chapters.write'),
                ('REGISTRAR', 'lms.audio.upload'),
                ('REGISTRAR', 'lms.audio.stream'),
                ('REGISTRAR', 'lms.player.read'),
                ('REGISTRAR', 'lms.mastery_quiz.read'),
                ('REGISTRAR', 'lms.mastery_quiz.write'),
                ('STUDENT', 'lms.chapters.read'),
                ('STUDENT', 'lms.audio.stream'),
                ('STUDENT', 'lms.player.read'),
                ('STUDENT', 'lms.player.write'),
                ('STUDENT', 'lms.mastery_quiz.read'),
                ('STUDENT', 'lms.mastery_quiz.take'),
                ('PARENT', 'lms.chapters.read'),
                ('PARENT', 'lms.audio.stream'),
                ('PARENT', 'lms.player.read'),
                ('PARENT', 'lms.mastery_quiz.read')
        ) AS p(role_code, perm)
        WHERE r.code = p.role_code
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_learner_chapter_progress ON learner_chapter_progress;
        DROP TABLE IF EXISTS learner_chapter_progress CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_self_paced_topics ON self_paced_topics;
        DROP TABLE IF EXISTS self_paced_topics CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_self_paced_chapters ON self_paced_chapters;
        DROP TABLE IF EXISTS self_paced_chapters CASCADE;

        DROP INDEX IF EXISTS idx_lms_courses_delivery_mode;

        ALTER TABLE lms_courses
            DROP CONSTRAINT IF EXISTS ck_lms_courses_price_amount,
            DROP CONSTRAINT IF EXISTS ck_lms_courses_mastery_pass_percent,
            DROP CONSTRAINT IF EXISTS ck_lms_courses_estimated_hours,
            DROP CONSTRAINT IF EXISTS ck_lms_courses_delivery_mode,
            DROP COLUMN IF EXISTS currency_code,
            DROP COLUMN IF EXISTS price_amount,
            DROP COLUMN IF EXISTS lifetime_access,
            DROP COLUMN IF EXISTS mastery_exam_template_id,
            DROP COLUMN IF EXISTS mastery_pass_percent,
            DROP COLUMN IF EXISTS self_paced_retakes_unlimited,
            DROP COLUMN IF EXISTS estimated_hours,
            DROP COLUMN IF EXISTS delivery_mode;

        DELETE FROM role_permissions
        WHERE permission_code IN (
            'lms.chapters.read',
            'lms.chapters.write',
            'lms.audio.upload',
            'lms.audio.stream',
            'lms.player.read',
            'lms.player.write',
            'lms.mastery_quiz.read',
            'lms.mastery_quiz.write',
            'lms.mastery_quiz.take'
        );
        """
    )
