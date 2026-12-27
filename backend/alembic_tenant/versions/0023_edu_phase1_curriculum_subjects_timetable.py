"""Education Upgrade Phase 1: Curriculum & Frameworks Studio, Subjects Studio, and Timetable Conflict Engine.

Revision ID: 0023_edu_phase1_curriculum_subjects_timetable
Revises: 0022_phase_c_document_vault
Create Date: 2026-12-27

Schema extensions in each tenant database:
  1. Curriculum & Frameworks Studio:
     - Extends `curriculum_frameworks` (adds IGCSE & UNIVERSITY framework types, cover_image_url,
       standards_tags_json, immutable audit trigger).
     - Extends `curricula` (adds cover_image_url, standards_tags_json, is_active, audit trigger).
     - Extends `curriculum_units` (parent_unit_id tree hierarchy, sort_order, description_en/ar,
       learning_objectives_json, standards_codes_json, tree-scoped unique unit_no, audit trigger).
     - Creates `curriculum_resources` (multi-file textbooks, teacher guides, slides, worksheets,
       syllabi, audio/video, external links, cover images, page_count, downloadable flag, confined
       to `/media/{tenant_slug}/curricula/`, audited).
  2. Subjects Studio:
     - Extends `subjects_courses` (description_en/ar, weekly_periods, pass_mark, max_mark,
       grading_weights_json, syllabus_doc_id, color_hex, updated_at, audit trigger).
     - Creates `subject_resources` (multi-doc attachments per subject, audited).
     - Creates `subject_teacher_assignments` (teacher <-> subject <-> grade/section, audited).
  3. Interactive Timetable & Conflict Engine:
     - Extends `timetable_slots` (room_name, slot_type, effective_from/to, substitute_teacher_id,
       notes, created_at/updated_at, BREAK-compatible nullable subject/teacher, audit trigger).
     - Installs DB-level BEFORE INSERT/UPDATE conflict trigger `trg_check_timetable_slot_conflicts`
       preventing overlapping double-booking of Teacher (primary or substitute), Section, or Room.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0023_edu_phase1_curriculum_subjects_timetable"
down_revision: Union[str, None] = "0022_phase_c_document_vault"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Curriculum & Frameworks Extensions + `curriculum_resources`
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE curriculum_frameworks
            DROP CONSTRAINT IF EXISTS curriculum_frameworks_framework_type_check;
        ALTER TABLE curriculum_frameworks
            ADD CONSTRAINT curriculum_frameworks_framework_type_check
            CHECK (framework_type IN (
                'NATIONAL', 'IGCSE', 'IB', 'BRITISH', 'AMERICAN', 'UNIVERSITY', 'CUSTOM'
            ));

        ALTER TABLE curriculum_frameworks
            ADD COLUMN IF NOT EXISTS cover_image_url TEXT,
            ADD COLUMN IF NOT EXISTS standards_tags_json JSONB NOT NULL DEFAULT '[]'::jsonb;

        DROP TRIGGER IF EXISTS trg_audit_curriculum_frameworks ON curriculum_frameworks;
        CREATE TRIGGER trg_audit_curriculum_frameworks
            AFTER INSERT OR UPDATE OR DELETE ON curriculum_frameworks
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        ALTER TABLE curricula
            ADD COLUMN IF NOT EXISTS cover_image_url TEXT,
            ADD COLUMN IF NOT EXISTS standards_tags_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;

        DROP TRIGGER IF EXISTS trg_audit_curricula ON curricula;
        CREATE TRIGGER trg_audit_curricula
            AFTER INSERT OR UPDATE OR DELETE ON curricula
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        ALTER TABLE curriculum_units
            ADD COLUMN IF NOT EXISTS parent_unit_id UUID REFERENCES curriculum_units(id) ON DELETE CASCADE,
            ADD COLUMN IF NOT EXISTS sort_order INT NOT NULL DEFAULT 1 CHECK (sort_order >= 1),
            ADD COLUMN IF NOT EXISTS description_en TEXT,
            ADD COLUMN IF NOT EXISTS description_ar TEXT,
            ADD COLUMN IF NOT EXISTS learning_objectives_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN IF NOT EXISTS standards_codes_json JSONB NOT NULL DEFAULT '[]'::jsonb;

        ALTER TABLE curriculum_units
            DROP CONSTRAINT IF EXISTS curriculum_units_curriculum_id_unit_no_key;

        CREATE UNIQUE INDEX IF NOT EXISTS uq_curriculum_units_tree_no
            ON curriculum_units (
                curriculum_id,
                COALESCE(parent_unit_id, '00000000-0000-0000-0000-000000000000'::uuid),
                unit_no
            );

        CREATE INDEX IF NOT EXISTS idx_curriculum_units_parent
            ON curriculum_units (curriculum_id, parent_unit_id, sort_order, unit_no);

        DROP TRIGGER IF EXISTS trg_audit_curriculum_units ON curriculum_units;
        CREATE TRIGGER trg_audit_curriculum_units
            AFTER INSERT OR UPDATE OR DELETE ON curriculum_units
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS curriculum_resources (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            curriculum_id UUID NOT NULL REFERENCES curricula(id) ON DELETE CASCADE,
            unit_id UUID REFERENCES curriculum_units(id) ON DELETE SET NULL,
            resource_type VARCHAR(30) NOT NULL DEFAULT 'TEXTBOOK'
                CHECK (resource_type IN (
                    'TEXTBOOK', 'TEACHER_GUIDE', 'SLIDES', 'WORKSHEET',
                    'SYLLABUS', 'AUDIO', 'VIDEO', 'EXTERNAL_LINK', 'COVER_IMAGE', 'OTHER'
                )),
            title_en VARCHAR(255) NOT NULL,
            title_ar VARCHAR(255) NOT NULL,
            description_en TEXT,
            description_ar TEXT,
            original_filename VARCHAR(255),
            storage_path TEXT,
            external_url TEXT,
            cover_image_url TEXT,
            mime_type VARCHAR(128),
            size_bytes BIGINT NOT NULL DEFAULT 0 CHECK (size_bytes >= 0),
            sha256_hash VARCHAR(64),
            page_count INT CHECK (page_count IS NULL OR page_count >= 0),
            is_downloadable BOOLEAN NOT NULL DEFAULT TRUE,
            visibility VARCHAR(24) NOT NULL DEFAULT 'STUDENT_PARENT'
                CHECK (visibility IN ('ADMIN_ONLY', 'TEACHER_ONLY', 'STUDENT_PARENT', 'PUBLIC')),
            sort_order INT NOT NULL DEFAULT 1,
            uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (storage_path IS NOT NULL OR external_url IS NOT NULL)
        );

        CREATE INDEX IF NOT EXISTS idx_curriculum_resources_cur_unit
            ON curriculum_resources (curriculum_id, unit_id, sort_order, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_curriculum_resources_type_vis
            ON curriculum_resources (resource_type, visibility);
        CREATE INDEX IF NOT EXISTS idx_curriculum_resources_campus
            ON curriculum_resources (campus_id)
            WHERE campus_id IS NOT NULL;

        DROP TRIGGER IF EXISTS trg_audit_curriculum_resources ON curriculum_resources;
        CREATE TRIGGER trg_audit_curriculum_resources
            AFTER INSERT OR UPDATE OR DELETE ON curriculum_resources
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 2. Subjects Studio Extensions + `subject_resources` & `subject_teacher_assignments`
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE subjects_courses
            ADD COLUMN IF NOT EXISTS description_en TEXT,
            ADD COLUMN IF NOT EXISTS description_ar TEXT,
            ADD COLUMN IF NOT EXISTS weekly_periods INT NOT NULL DEFAULT 3
                CHECK (weekly_periods >= 0 AND weekly_periods <= 40),
            ADD COLUMN IF NOT EXISTS pass_mark NUMERIC(6,2) NOT NULL DEFAULT 50.00
                CHECK (pass_mark >= 0),
            ADD COLUMN IF NOT EXISTS max_mark NUMERIC(6,2) NOT NULL DEFAULT 100.00
                CHECK (max_mark > 0),
            ADD COLUMN IF NOT EXISTS grading_weights_json JSONB NOT NULL
                DEFAULT '{"exams": 40, "classwork": 20, "homework": 15, "labs": 15, "attendance": 10}'::jsonb,
            ADD COLUMN IF NOT EXISTS syllabus_doc_id UUID REFERENCES vault_documents(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS color_hex VARCHAR(7) NOT NULL DEFAULT '#4F46E5',
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        ALTER TABLE subjects_courses
            DROP CONSTRAINT IF EXISTS chk_subjects_pass_lte_max;
        ALTER TABLE subjects_courses
            ADD CONSTRAINT chk_subjects_pass_lte_max CHECK (pass_mark <= max_mark);

        DROP TRIGGER IF EXISTS trg_audit_subjects_courses ON subjects_courses;
        CREATE TRIGGER trg_audit_subjects_courses
            AFTER INSERT OR UPDATE OR DELETE ON subjects_courses
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS subject_resources (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id) ON DELETE CASCADE,
            vault_document_id UUID REFERENCES vault_documents(id) ON DELETE SET NULL,
            resource_type VARCHAR(30) NOT NULL DEFAULT 'SYLLABUS'
                CHECK (resource_type IN (
                    'TEXTBOOK', 'SYLLABUS', 'WORKSHEET', 'SLIDES', 'TEACHER_GUIDE', 'REFERENCE', 'OTHER'
                )),
            title_en VARCHAR(255) NOT NULL,
            title_ar VARCHAR(255) NOT NULL,
            original_filename VARCHAR(255) NOT NULL,
            storage_path TEXT NOT NULL,
            mime_type VARCHAR(128) NOT NULL,
            size_bytes BIGINT NOT NULL DEFAULT 0 CHECK (size_bytes >= 0),
            sha256_hash VARCHAR(64) NOT NULL,
            page_count INT CHECK (page_count IS NULL OR page_count >= 0),
            is_downloadable BOOLEAN NOT NULL DEFAULT TRUE,
            visibility VARCHAR(24) NOT NULL DEFAULT 'STUDENT_PARENT'
                CHECK (visibility IN ('ADMIN_ONLY', 'TEACHER_ONLY', 'STUDENT_PARENT')),
            uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_subject_resources_subject
            ON subject_resources (subject_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_subject_resources_vis
            ON subject_resources (subject_id, visibility);

        DROP TRIGGER IF EXISTS trg_audit_subject_resources ON subject_resources;
        CREATE TRIGGER trg_audit_subject_resources
            AFTER INSERT OR UPDATE OR DELETE ON subject_resources
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS subject_teacher_assignments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            academic_year_id UUID REFERENCES academic_years(id) ON DELETE SET NULL,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id) ON DELETE CASCADE,
            teacher_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            program_grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            section_id UUID REFERENCES sections(id) ON DELETE CASCADE,
            is_primary BOOLEAN NOT NULL DEFAULT TRUE,
            weekly_periods INT CHECK (weekly_periods IS NULL OR (weekly_periods >= 0 AND weekly_periods <= 40)),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE UNIQUE INDEX IF NOT EXISTS uq_subject_teacher_assignment_scope
            ON subject_teacher_assignments (
                subject_id,
                teacher_id,
                COALESCE(program_grade_id, '00000000-0000-0000-0000-000000000000'::uuid),
                COALESCE(section_id, '00000000-0000-0000-0000-000000000000'::uuid),
                COALESCE(academic_year_id, '00000000-0000-0000-0000-000000000000'::uuid)
            );

        CREATE INDEX IF NOT EXISTS idx_subject_teacher_assignments_teacher
            ON subject_teacher_assignments (teacher_id, subject_id);
        CREATE INDEX IF NOT EXISTS idx_subject_teacher_assignments_section
            ON subject_teacher_assignments (section_id, subject_id);

        DROP TRIGGER IF EXISTS trg_audit_subject_teacher_assignments ON subject_teacher_assignments;
        CREATE TRIGGER trg_audit_subject_teacher_assignments
            AFTER INSERT OR UPDATE OR DELETE ON subject_teacher_assignments
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 3. Interactive Timetable Extensions + DB-Level Conflict Trigger
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE timetable_slots
            ALTER COLUMN subject_id DROP NOT NULL,
            ALTER COLUMN teacher_id DROP NOT NULL;

        ALTER TABLE timetable_slots
            ADD COLUMN IF NOT EXISTS room_name VARCHAR(120),
            ADD COLUMN IF NOT EXISTS slot_type VARCHAR(20) NOT NULL DEFAULT 'LESSON'
                CHECK (slot_type IN ('LESSON', 'LAB', 'ACTIVITY', 'BREAK', 'EXAM_PREP')),
            ADD COLUMN IF NOT EXISTS effective_from DATE,
            ADD COLUMN IF NOT EXISTS effective_to DATE,
            ADD COLUMN IF NOT EXISTS substitute_teacher_id UUID REFERENCES users(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS notes TEXT,
            ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        ALTER TABLE timetable_slots
            DROP CONSTRAINT IF EXISTS chk_timetable_effective_range;
        ALTER TABLE timetable_slots
            ADD CONSTRAINT chk_timetable_effective_range
            CHECK (effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from);

        ALTER TABLE timetable_slots
            DROP CONSTRAINT IF EXISTS chk_timetable_non_break_requires_subject_teacher;
        ALTER TABLE timetable_slots
            ADD CONSTRAINT chk_timetable_non_break_requires_subject_teacher
            CHECK (slot_type = 'BREAK' OR (subject_id IS NOT NULL AND teacher_id IS NOT NULL));

        CREATE INDEX IF NOT EXISTS idx_timetable_room_day
            ON timetable_slots (academic_year_id, campus_id, UPPER(room_code), day_of_week, start_time)
            WHERE room_code IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_timetable_substitute_day
            ON timetable_slots (academic_year_id, substitute_teacher_id, day_of_week, start_time)
            WHERE substitute_teacher_id IS NOT NULL;

        CREATE OR REPLACE FUNCTION enforce_timetable_slot_no_overlap()
        RETURNS TRIGGER AS $$
        DECLARE
            v_conflict_id UUID;
            v_new_from DATE := COALESCE(NEW.effective_from, DATE '1900-01-01');
            v_new_to   DATE := COALESCE(NEW.effective_to,   DATE '9999-12-31');
            v_new_room TEXT := NULLIF(UPPER(TRIM(COALESCE(NEW.room_code, ''))), '');
        BEGIN
            -- 1. Section overlap check
            SELECT ts.id INTO v_conflict_id
            FROM timetable_slots ts
            WHERE ts.id <> NEW.id
              AND ts.academic_year_id = NEW.academic_year_id
              AND ts.section_id = NEW.section_id
              AND ts.day_of_week = NEW.day_of_week
              AND ts.start_time < NEW.end_time
              AND ts.end_time > NEW.start_time
              AND COALESCE(ts.effective_from, DATE '1900-01-01') <= v_new_to
              AND v_new_from <= COALESCE(ts.effective_to, DATE '9999-12-31')
            LIMIT 1;
            IF v_conflict_id IS NOT NULL THEN
                RAISE EXCEPTION 'SECTION_CONFLICT: Section % already has overlapping slot %', NEW.section_id, v_conflict_id
                    USING ERRCODE = '23P01';
            END IF;

            -- 2. Teacher overlap check (covers primary teacher & substitute teacher)
            IF NEW.teacher_id IS NOT NULL THEN
                SELECT ts.id INTO v_conflict_id
                FROM timetable_slots ts
                WHERE ts.id <> NEW.id
                  AND ts.academic_year_id = NEW.academic_year_id
                  AND ts.day_of_week = NEW.day_of_week
                  AND ts.start_time < NEW.end_time
                  AND ts.end_time > NEW.start_time
                  AND COALESCE(ts.effective_from, DATE '1900-01-01') <= v_new_to
                  AND v_new_from <= COALESCE(ts.effective_to, DATE '9999-12-31')
                  AND (ts.teacher_id = NEW.teacher_id OR ts.substitute_teacher_id = NEW.teacher_id)
                LIMIT 1;
                IF v_conflict_id IS NOT NULL THEN
                    RAISE EXCEPTION 'TEACHER_CONFLICT: Teacher % already booked in slot %', NEW.teacher_id, v_conflict_id
                        USING ERRCODE = '23P01';
                END IF;
            END IF;

            IF NEW.substitute_teacher_id IS NOT NULL THEN
                SELECT ts.id INTO v_conflict_id
                FROM timetable_slots ts
                WHERE ts.id <> NEW.id
                  AND ts.academic_year_id = NEW.academic_year_id
                  AND ts.day_of_week = NEW.day_of_week
                  AND ts.start_time < NEW.end_time
                  AND ts.end_time > NEW.start_time
                  AND COALESCE(ts.effective_from, DATE '1900-01-01') <= v_new_to
                  AND v_new_from <= COALESCE(ts.effective_to, DATE '9999-12-31')
                  AND (ts.teacher_id = NEW.substitute_teacher_id OR ts.substitute_teacher_id = NEW.substitute_teacher_id)
                LIMIT 1;
                IF v_conflict_id IS NOT NULL THEN
                    RAISE EXCEPTION 'TEACHER_CONFLICT: Substitute teacher % already booked in slot %', NEW.substitute_teacher_id, v_conflict_id
                        USING ERRCODE = '23P01';
                END IF;
            END IF;

            -- 3. Room overlap check within same campus
            IF v_new_room IS NOT NULL THEN
                SELECT ts.id INTO v_conflict_id
                FROM timetable_slots ts
                WHERE ts.id <> NEW.id
                  AND ts.academic_year_id = NEW.academic_year_id
                  AND ts.campus_id = NEW.campus_id
                  AND ts.day_of_week = NEW.day_of_week
                  AND ts.start_time < NEW.end_time
                  AND ts.end_time > NEW.start_time
                  AND COALESCE(ts.effective_from, DATE '1900-01-01') <= v_new_to
                  AND v_new_from <= COALESCE(ts.effective_to, DATE '9999-12-31')
                  AND NULLIF(UPPER(TRIM(COALESCE(ts.room_code, ''))), '') = v_new_room
                LIMIT 1;
                IF v_conflict_id IS NOT NULL THEN
                    RAISE EXCEPTION 'ROOM_CONFLICT: Room % already booked in slot %', v_new_room, v_conflict_id
                        USING ERRCODE = '23P01';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_check_timetable_slot_conflicts ON timetable_slots;
        CREATE TRIGGER trg_check_timetable_slot_conflicts
            BEFORE INSERT OR UPDATE ON timetable_slots
            FOR EACH ROW EXECUTE FUNCTION enforce_timetable_slot_no_overlap();

        DROP TRIGGER IF EXISTS trg_audit_timetable_slots ON timetable_slots;
        CREATE TRIGGER trg_audit_timetable_slots
            AFTER INSERT OR UPDATE OR DELETE ON timetable_slots
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_timetable_slots ON timetable_slots;
        DROP TRIGGER IF EXISTS trg_check_timetable_slot_conflicts ON timetable_slots;
        DROP FUNCTION IF EXISTS enforce_timetable_slot_no_overlap();

        DROP TRIGGER IF EXISTS trg_audit_subject_teacher_assignments ON subject_teacher_assignments;
        DROP TABLE IF EXISTS subject_teacher_assignments CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_subject_resources ON subject_resources;
        DROP TABLE IF EXISTS subject_resources CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_subjects_courses ON subjects_courses;

        DROP TRIGGER IF EXISTS trg_audit_curriculum_resources ON curriculum_resources;
        DROP TABLE IF EXISTS curriculum_resources CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_curriculum_units ON curriculum_units;
        DROP TRIGGER IF EXISTS trg_audit_curricula ON curricula;
        DROP TRIGGER IF EXISTS trg_audit_curriculum_frameworks ON curriculum_frameworks;
        """
    )
