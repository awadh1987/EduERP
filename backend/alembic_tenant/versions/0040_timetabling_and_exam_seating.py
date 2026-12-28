"""Platform Refinement Phase P11: Master Academic Timetabling, Conflict Engine & Spaced Exam-Hall Seating.

Revision ID: 0040_timetabling_and_exam_seating
Revises: 0039_facilities_and_campus_security
Create Date: 2026-12-28

Schema additions in each isolated tenant database (`tenant_{slug}`):
  1. `timetable_bell_periods` — Saturday–Thursday academic week bell periods & breaks.
  2. `timetable_schedule_slots` — Conflict-checked lecture/class/lab/activity/cohort schedule slots
     referencing `facility_rooms`, `users` (instructor), and `org_units` with gender policy guard.
  3. `exam_timetable_sessions` — Exam schedule sessions with financial-hold & DN-deprivation rules.
  4. `exam_hall_allocations` — Exam rooms assigned to a session respecting `exam_capacity`.
  5. `exam_seat_assignments` — Deterministic spaced seat numbers linked to `security_access_passes`
     for Phase-P10 `EXAM_HALL_CHECKPOINT` verification.
  6. `exam_proctor_assignments` — Chief invigilator & proctor hall assignments with anti-overlap guards.
  7. Immutable `record_row_audit_event()` triggers & RBAC permissions
     (`timetable.manage`, `timetable.view`, `exams.seating.manage`).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0040_timetabling_and_exam_seating"
down_revision: Union[str, None] = "0039_facilities_and_campus_security"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Timetable Bell Periods (`timetable_bell_periods`)
        --    day_of_week: 0=Saturday, 1=Sunday, 2=Monday, 3=Tuesday,
        --                 4=Wednesday, 5=Thursday, 6=Friday
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS timetable_bell_periods (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            org_unit_id         UUID REFERENCES org_units(id) ON DELETE SET NULL,
            period_code         VARCHAR(32) NOT NULL,
            name_ar             VARCHAR(160) NOT NULL,
            name_en             VARCHAR(160) NOT NULL,
            day_of_week         SMALLINT NOT NULL DEFAULT 0
                                CHECK (day_of_week >= 0 AND day_of_week <= 6),
            start_time          TIME NOT NULL,
            end_time            TIME NOT NULL,
            is_break            BOOLEAN NOT NULL DEFAULT FALSE,
            sort_order          INTEGER NOT NULL DEFAULT 10,
            is_active           BOOLEAN NOT NULL DEFAULT TRUE,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (end_time > start_time)
        );

        CREATE INDEX IF NOT EXISTS idx_timetable_bell_periods_day_sort
            ON timetable_bell_periods (day_of_week, sort_order, start_time);

        -- ------------------------------------------------------------------
        -- 2. Master Timetable Schedule Slots (`timetable_schedule_slots`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS timetable_schedule_slots (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            term_label              VARCHAR(64) NOT NULL DEFAULT '2026-2027-T1',
            org_unit_id             UUID REFERENCES org_units(id) ON DELETE SET NULL,
            room_id                 UUID NOT NULL REFERENCES facility_rooms(id) ON DELETE RESTRICT,
            instructor_user_id      UUID REFERENCES users(id) ON DELETE SET NULL,
            course_code             VARCHAR(48) NOT NULL,
            course_name_ar          VARCHAR(200) NOT NULL,
            course_name_en          VARCHAR(200) NOT NULL,
            section_code            VARCHAR(48) NOT NULL,
            section_gender_policy   VARCHAR(24) NOT NULL DEFAULT 'COED'
                                    CHECK (section_gender_policy IN ('COED', 'MALE_ONLY', 'FEMALE_ONLY')),
            slot_type               VARCHAR(32) NOT NULL DEFAULT 'LECTURE'
                                    CHECK (slot_type IN (
                                        'LECTURE',
                                        'CLASS_PERIOD',
                                        'LAB_SESSION',
                                        'ACTIVITY',
                                        'TRAINING_COHORT'
                                    )),
            day_of_week             SMALLINT NOT NULL
                                    CHECK (day_of_week >= 0 AND day_of_week <= 6),
            start_time              TIME NOT NULL,
            end_time                TIME NOT NULL,
            enrolled_count          INTEGER NOT NULL DEFAULT 0
                                    CHECK (enrolled_count >= 0),
            status                  VARCHAR(24) NOT NULL DEFAULT 'ACTIVE'
                                    CHECK (status IN ('ACTIVE', 'CANCELLED')),
            notes                   TEXT,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (end_time > start_time)
        );

        CREATE INDEX IF NOT EXISTS idx_timetable_slots_room_day
            ON timetable_schedule_slots (room_id, day_of_week);
        CREATE INDEX IF NOT EXISTS idx_timetable_slots_instructor_day
            ON timetable_schedule_slots (instructor_user_id, day_of_week);
        CREATE INDEX IF NOT EXISTS idx_timetable_slots_section_day
            ON timetable_schedule_slots (section_code, day_of_week);
        CREATE INDEX IF NOT EXISTS idx_timetable_slots_term_status
            ON timetable_schedule_slots (term_label, status, day_of_week);

        -- ------------------------------------------------------------------
        -- 3. Exam Timetable Sessions (`exam_timetable_sessions`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS exam_timetable_sessions (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            term_label                  VARCHAR(64) NOT NULL DEFAULT '2026-2027-T1',
            org_unit_id                 UUID REFERENCES org_units(id) ON DELETE SET NULL,
            exam_title_ar               VARCHAR(240) NOT NULL,
            exam_title_en               VARCHAR(240) NOT NULL,
            course_code                 VARCHAR(48) NOT NULL,
            section_code                VARCHAR(48),
            exam_date                   DATE NOT NULL,
            start_time                  TIME NOT NULL,
            end_time                    TIME NOT NULL,
            status                      VARCHAR(24) NOT NULL DEFAULT 'DRAFT'
                                        CHECK (status IN ('DRAFT', 'SEATED', 'PUBLISHED', 'COMPLETED')),
            exclude_financially_held    BOOLEAN NOT NULL DEFAULT FALSE,
            exclude_deprived_dn         BOOLEAN NOT NULL DEFAULT TRUE,
            created_by_user_id          UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (end_time > start_time)
        );

        CREATE INDEX IF NOT EXISTS idx_exam_timetable_sessions_date
            ON exam_timetable_sessions (exam_date, start_time, status);

        -- ------------------------------------------------------------------
        -- 4. Exam Hall Allocations (`exam_hall_allocations`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS exam_hall_allocations (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            exam_session_id     UUID NOT NULL REFERENCES exam_timetable_sessions(id) ON DELETE CASCADE,
            room_id             UUID NOT NULL REFERENCES facility_rooms(id) ON DELETE RESTRICT,
            allocated_capacity  INTEGER NOT NULL CHECK (allocated_capacity >= 0),
            seated_count        INTEGER NOT NULL DEFAULT 0 CHECK (seated_count >= 0),
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (exam_session_id, room_id)
        );

        CREATE INDEX IF NOT EXISTS idx_exam_hall_allocations_room
            ON exam_hall_allocations (room_id, exam_session_id);

        -- ------------------------------------------------------------------
        -- 5. Exam Seat Assignments (`exam_seat_assignments`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS exam_seat_assignments (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            exam_session_id     UUID NOT NULL REFERENCES exam_timetable_sessions(id) ON DELETE CASCADE,
            room_id             UUID NOT NULL REFERENCES facility_rooms(id) ON DELETE RESTRICT,
            student_id          UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            seat_number         VARCHAR(24) NOT NULL,
            seat_index          INTEGER NOT NULL CHECK (seat_index >= 1),
            eligibility_flag    VARCHAR(32) NOT NULL DEFAULT 'CLEAR'
                                CHECK (eligibility_flag IN (
                                    'CLEAR',
                                    'FINANCIAL_HOLD_WARNING',
                                    'DEPRIVED_DN_BLOCKED'
                                )),
            access_pass_id      UUID REFERENCES security_access_passes(id) ON DELETE SET NULL,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (exam_session_id, student_id),
            UNIQUE (exam_session_id, room_id, seat_number)
        );

        CREATE INDEX IF NOT EXISTS idx_exam_seat_assignments_session_room
            ON exam_seat_assignments (exam_session_id, room_id, seat_index);
        CREATE INDEX IF NOT EXISTS idx_exam_seat_assignments_student
            ON exam_seat_assignments (student_id, exam_session_id);

        -- ------------------------------------------------------------------
        -- 6. Exam Proctor / Invigilator Assignments (`exam_proctor_assignments`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS exam_proctor_assignments (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            exam_session_id     UUID NOT NULL REFERENCES exam_timetable_sessions(id) ON DELETE CASCADE,
            room_id             UUID NOT NULL REFERENCES facility_rooms(id) ON DELETE RESTRICT,
            proctor_user_id     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role                VARCHAR(32) NOT NULL DEFAULT 'INVIGILATOR'
                                CHECK (role IN ('CHIEF_INVIGILATOR', 'INVIGILATOR')),
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (exam_session_id, proctor_user_id)
        );

        CREATE INDEX IF NOT EXISTS idx_exam_proctor_assignments_user
            ON exam_proctor_assignments (proctor_user_id, exam_session_id);

        -- ------------------------------------------------------------------
        -- 7. Attach Immutable Audit Triggers (`record_row_audit_event`)
        -- ------------------------------------------------------------------
        DO $$
        DECLARE
            tbl TEXT;
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                FOREACH tbl IN ARRAY ARRAY[
                    'timetable_bell_periods',
                    'timetable_schedule_slots',
                    'exam_timetable_sessions',
                    'exam_hall_allocations',
                    'exam_seat_assignments',
                    'exam_proctor_assignments'
                ]
                LOOP
                    EXECUTE format('DROP TRIGGER IF EXISTS trg_audit_%I ON %I;', tbl, tbl);
                    EXECUTE format(
                        'CREATE TRIGGER trg_audit_%I '
                        'AFTER INSERT OR UPDATE OR DELETE ON %I '
                        'FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();',
                        tbl, tbl
                    );
                END LOOP;
            END IF;
        END $$;

        -- ------------------------------------------------------------------
        -- 8. Backfill RBAC Permissions (`timetable.*`, `exams.seating.manage`)
        -- ------------------------------------------------------------------
        DO $$
        BEGIN
            IF to_regclass('public.roles') IS NOT NULL
               AND to_regclass('public.role_permissions') IS NOT NULL THEN
                INSERT INTO role_permissions (role_id, permission_code)
                SELECT r.id, p.perm
                FROM roles r
                CROSS JOIN (
                    VALUES
                        ('SUPER_ADMIN', 'timetable.manage'),
                        ('SUPER_ADMIN', 'timetable.view'),
                        ('SUPER_ADMIN', 'exams.seating.manage'),
                        ('SCHOOL_ADMIN', 'timetable.manage'),
                        ('SCHOOL_ADMIN', 'timetable.view'),
                        ('SCHOOL_ADMIN', 'exams.seating.manage'),
                        ('PRINCIPAL', 'timetable.manage'),
                        ('PRINCIPAL', 'timetable.view'),
                        ('PRINCIPAL', 'exams.seating.manage'),
                        ('ADMIN', 'timetable.manage'),
                        ('ADMIN', 'timetable.view'),
                        ('ADMIN', 'exams.seating.manage'),
                        ('OWNER', 'timetable.manage'),
                        ('OWNER', 'timetable.view'),
                        ('OWNER', 'exams.seating.manage'),
                        ('REGISTRAR', 'timetable.manage'),
                        ('REGISTRAR', 'timetable.view'),
                        ('REGISTRAR', 'exams.seating.manage'),
                        ('ACADEMIC_COORDINATOR', 'timetable.manage'),
                        ('ACADEMIC_COORDINATOR', 'timetable.view'),
                        ('ACADEMIC_COORDINATOR', 'exams.seating.manage'),
                        ('TEACHER', 'timetable.view'),
                        ('INSTRUCTOR', 'timetable.view'),
                        ('FACULTY', 'timetable.view'),
                        ('STUDENT', 'timetable.view'),
                        ('PARENT', 'timetable.view')
                ) AS p(role_code, perm)
                WHERE r.code = p.role_code
                ON CONFLICT DO NOTHING;
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_exam_proctor_assignments ON exam_proctor_assignments;
        DROP TRIGGER IF EXISTS trg_audit_exam_seat_assignments ON exam_seat_assignments;
        DROP TRIGGER IF EXISTS trg_audit_exam_hall_allocations ON exam_hall_allocations;
        DROP TRIGGER IF EXISTS trg_audit_exam_timetable_sessions ON exam_timetable_sessions;
        DROP TRIGGER IF EXISTS trg_audit_timetable_schedule_slots ON timetable_schedule_slots;
        DROP TRIGGER IF EXISTS trg_audit_timetable_bell_periods ON timetable_bell_periods;

        DROP TABLE IF EXISTS exam_proctor_assignments;
        DROP TABLE IF EXISTS exam_seat_assignments;
        DROP TABLE IF EXISTS exam_hall_allocations;
        DROP TABLE IF EXISTS exam_timetable_sessions;
        DROP TABLE IF EXISTS timetable_schedule_slots;
        DROP TABLE IF EXISTS timetable_bell_periods;
        """
    )
