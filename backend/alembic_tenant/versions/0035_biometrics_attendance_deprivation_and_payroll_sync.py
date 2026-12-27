"""Platform Refinement Phase P3: Biometrics, Daily/Monthly Attendance, Deprivation (DN) & Payroll Sync.

Revision ID: 0035_biometrics_attendance_deprivation_and_payroll_sync
Revises: 0034_multi_sheet_annual_budget_and_capex_recovery
Create Date: 2026-12-27

Schema additions in each tenant database:
  1. Biometric identity (`biometric_enroll_id`, `rfid_card_uid`) on `students` and `staff_profiles`,
     plus shift schedules, overtime/credit-hour rates, and `academic_rank` on `staff_profiles`.
  2. Audited `biometric_devices` & `biometric_raw_punches` tables for ZKTeco ADMS, Hikvision ISAPI,
     generic webhooks, and offline USB `.dat`/`.csv`/`.xlsx` punch ingestion.
  3. Audited `staff_daily_attendance` & `payroll_attendance_summaries` tables for biometric-driven
     monthly payroll calculation and double-entry GL posting.
  4. Audited `course_lecture_attendance_sessions` & `course_lecture_attendance_records` tables for
     University/Institute lecture & lab roll-call and deterministic 15% warning / 25% DN deprivation.
  5. Seed GL account `2120` (Accrued Salaries Payable) if missing & backfill RBAC permissions.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0035_biometrics_attendance_deprivation_and_payroll_sync"
down_revision: Union[str, None] = "0034_multi_sheet_annual_budget_and_capex_recovery"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Biometric Identity & Shift Rules on `students` and `staff_profiles`
        -- ------------------------------------------------------------------
        ALTER TABLE students
            ADD COLUMN IF NOT EXISTS biometric_enroll_id VARCHAR(64),
            ADD COLUMN IF NOT EXISTS rfid_card_uid VARCHAR(64);

        CREATE UNIQUE INDEX IF NOT EXISTS uq_students_biometric_enroll_id
            ON students (biometric_enroll_id)
            WHERE biometric_enroll_id IS NOT NULL;

        CREATE UNIQUE INDEX IF NOT EXISTS uq_students_rfid_card_uid
            ON students (rfid_card_uid)
            WHERE rfid_card_uid IS NOT NULL;

        ALTER TABLE staff_profiles
            ADD COLUMN IF NOT EXISTS biometric_enroll_id VARCHAR(64),
            ADD COLUMN IF NOT EXISTS rfid_card_uid VARCHAR(64),
            ADD COLUMN IF NOT EXISTS shift_start_time TIME NOT NULL DEFAULT '08:00',
            ADD COLUMN IF NOT EXISTS shift_end_time TIME NOT NULL DEFAULT '14:00',
            ADD COLUMN IF NOT EXISTS grace_minutes INTEGER NOT NULL DEFAULT 15,
            ADD COLUMN IF NOT EXISTS working_days_per_month INTEGER NOT NULL DEFAULT 26,
            ADD COLUMN IF NOT EXISTS hourly_overtime_rate NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS credit_hour_teaching_rate NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS academic_rank VARCHAR(48);

        CREATE UNIQUE INDEX IF NOT EXISTS uq_staff_profiles_biometric_enroll_id
            ON staff_profiles (biometric_enroll_id)
            WHERE biometric_enroll_id IS NOT NULL;

        CREATE UNIQUE INDEX IF NOT EXISTS uq_staff_profiles_rfid_card_uid
            ON staff_profiles (rfid_card_uid)
            WHERE rfid_card_uid IS NOT NULL;

        ALTER TABLE staff_profiles
            DROP CONSTRAINT IF EXISTS chk_staff_profiles_grace_minutes,
            ADD CONSTRAINT chk_staff_profiles_grace_minutes
                CHECK (grace_minutes >= 0 AND grace_minutes <= 180),
            DROP CONSTRAINT IF EXISTS chk_staff_profiles_working_days,
            ADD CONSTRAINT chk_staff_profiles_working_days
                CHECK (working_days_per_month >= 1 AND working_days_per_month <= 31),
            DROP CONSTRAINT IF EXISTS chk_staff_profiles_overtime_rate,
            ADD CONSTRAINT chk_staff_profiles_overtime_rate
                CHECK (hourly_overtime_rate >= 0),
            DROP CONSTRAINT IF EXISTS chk_staff_profiles_credit_hour_rate,
            ADD CONSTRAINT chk_staff_profiles_credit_hour_rate
                CHECK (credit_hour_teaching_rate >= 0),
            DROP CONSTRAINT IF EXISTS chk_staff_profiles_academic_rank,
            ADD CONSTRAINT chk_staff_profiles_academic_rank
                CHECK (
                    academic_rank IS NULL
                    OR academic_rank IN (
                        'PROFESSOR',
                        'ASSOC_PROFESSOR',
                        'ASST_PROFESSOR',
                        'LECTURER',
                        'TEACHING_ASSISTANT',
                        'TEACHER',
                        'ADMIN_STAFF'
                    )
                );

        -- ------------------------------------------------------------------
        -- 2. Biometric Terminals & Raw Punches
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS biometric_devices (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id           UUID REFERENCES campuses(id) ON DELETE SET NULL,
            device_code         VARCHAR(48) NOT NULL UNIQUE,
            device_name         VARCHAR(160) NOT NULL,
            vendor_protocol     VARCHAR(32) NOT NULL DEFAULT 'ZKTECO_ADMS'
                                CHECK (vendor_protocol IN ('ZKTECO_ADMS', 'HIKVISION_ISAPI', 'GENERIC_WEBHOOK', 'USB_FILE_IMPORT')),
            location_type       VARCHAR(32) NOT NULL DEFAULT 'MAIN_GATE'
                                CHECK (location_type IN ('MAIN_GATE', 'STAFF_TERMINAL', 'LECTURE_HALL', 'LAB', 'DORM_GATE')),
            serial_number       VARCHAR(96) UNIQUE,
            api_secret_hash     VARCHAR(128) NOT NULL,
            last_heartbeat_at   TIMESTAMPTZ,
            is_active           BOOLEAN NOT NULL DEFAULT TRUE,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_biometric_devices_campus
            ON biometric_devices (campus_id, is_active);

        DROP TRIGGER IF EXISTS trg_audit_biometric_devices ON biometric_devices;
        CREATE TRIGGER trg_audit_biometric_devices
            AFTER INSERT OR UPDATE OR DELETE ON biometric_devices
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS biometric_raw_punches (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            device_id           UUID REFERENCES biometric_devices(id) ON DELETE SET NULL,
            biometric_enroll_id VARCHAR(64) NOT NULL,
            person_type         VARCHAR(16) NOT NULL
                                CHECK (person_type IN ('STUDENT', 'STAFF')),
            student_id          UUID REFERENCES students(id) ON DELETE SET NULL,
            staff_id            UUID REFERENCES staff_profiles(id) ON DELETE SET NULL,
            punch_timestamp     TIMESTAMPTZ NOT NULL,
            punch_direction     VARCHAR(16) NOT NULL DEFAULT 'AUTO'
                                CHECK (punch_direction IN ('IN', 'OUT', 'AUTO')),
            verify_mode         VARCHAR(24) NOT NULL DEFAULT 'FINGERPRINT'
                                CHECK (verify_mode IN ('FINGERPRINT', 'FACE', 'RFID_CARD', 'PIN')),
            dedupe_hash         VARCHAR(96) NOT NULL UNIQUE,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_biometric_raw_punches_ts
            ON biometric_raw_punches (punch_timestamp DESC, person_type);

        CREATE INDEX IF NOT EXISTS idx_biometric_raw_punches_student
            ON biometric_raw_punches (student_id, punch_timestamp DESC)
            WHERE student_id IS NOT NULL;

        CREATE INDEX IF NOT EXISTS idx_biometric_raw_punches_staff
            ON biometric_raw_punches (staff_id, punch_timestamp DESC)
            WHERE staff_id IS NOT NULL;

        DROP TRIGGER IF EXISTS trg_audit_biometric_raw_punches ON biometric_raw_punches;
        CREATE TRIGGER trg_audit_biometric_raw_punches
            AFTER INSERT OR UPDATE OR DELETE ON biometric_raw_punches
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 3. Staff Daily Attendance & Monthly Biometric Payroll Summary
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS staff_daily_attendance (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            staff_id            UUID NOT NULL REFERENCES staff_profiles(id) ON DELETE CASCADE,
            attendance_date     DATE NOT NULL,
            first_in_at         TIMESTAMPTZ,
            last_out_at         TIMESTAMPTZ,
            worked_minutes      INTEGER NOT NULL DEFAULT 0 CHECK (worked_minutes >= 0),
            late_minutes        INTEGER NOT NULL DEFAULT 0 CHECK (late_minutes >= 0),
            early_leave_minutes INTEGER NOT NULL DEFAULT 0 CHECK (early_leave_minutes >= 0),
            overtime_minutes    INTEGER NOT NULL DEFAULT 0 CHECK (overtime_minutes >= 0),
            status              VARCHAR(24) NOT NULL DEFAULT 'PRESENT'
                                CHECK (status IN ('PRESENT', 'LATE', 'ABSENT', 'ON_LEAVE', 'HOLIDAY', 'WEEKEND')),
            source              VARCHAR(24) NOT NULL DEFAULT 'BIOMETRIC',
            notes               TEXT,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (staff_id, attendance_date)
        );

        CREATE INDEX IF NOT EXISTS idx_staff_daily_attendance_date
            ON staff_daily_attendance (attendance_date DESC, staff_id);

        DROP TRIGGER IF EXISTS trg_audit_staff_daily_attendance ON staff_daily_attendance;
        CREATE TRIGGER trg_audit_staff_daily_attendance
            AFTER INSERT OR UPDATE OR DELETE ON staff_daily_attendance
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS payroll_attendance_summaries (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            staff_id                    UUID NOT NULL REFERENCES staff_profiles(id) ON DELETE CASCADE,
            year_month                  VARCHAR(7) NOT NULL CHECK (year_month ~ '^[0-9]{4}-[0-9]{2}$'),
            working_days_expected       INTEGER NOT NULL DEFAULT 26 CHECK (working_days_expected >= 1 AND working_days_expected <= 31),
            present_days                INTEGER NOT NULL DEFAULT 0 CHECK (present_days >= 0),
            absent_days                 INTEGER NOT NULL DEFAULT 0 CHECK (absent_days >= 0),
            paid_leave_days             INTEGER NOT NULL DEFAULT 0 CHECK (paid_leave_days >= 0),
            total_late_minutes          INTEGER NOT NULL DEFAULT 0 CHECK (total_late_minutes >= 0),
            total_overtime_hours        NUMERIC(7, 2) NOT NULL DEFAULT 0.00 CHECK (total_overtime_hours >= 0),
            extra_teaching_credit_hours NUMERIC(7, 2) NOT NULL DEFAULT 0.00 CHECK (extra_teaching_credit_hours >= 0),
            base_salary                 NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (base_salary >= 0),
            allowances_amount           NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (allowances_amount >= 0),
            overtime_and_teaching_bonus NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (overtime_and_teaching_bonus >= 0),
            absence_deduction           NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (absence_deduction >= 0),
            lateness_deduction          NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (lateness_deduction >= 0),
            other_deductions            NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (other_deductions >= 0),
            net_payable_salary          NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (net_payable_salary >= 0),
            currency_code               VARCHAR(8) NOT NULL DEFAULT 'YER',
            journal_entry_id            UUID REFERENCES journal_entries(id) ON DELETE SET NULL,
            status                      VARCHAR(24) NOT NULL DEFAULT 'DRAFT'
                                        CHECK (status IN ('DRAFT', 'APPROVED', 'POSTED_GL', 'PAID')),
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (staff_id, year_month)
        );

        CREATE INDEX IF NOT EXISTS idx_payroll_attendance_summaries_ym
            ON payroll_attendance_summaries (year_month DESC, status);

        DROP TRIGGER IF EXISTS trg_audit_payroll_attendance_summaries ON payroll_attendance_summaries;
        CREATE TRIGGER trg_audit_payroll_attendance_summaries
            AFTER INSERT OR UPDATE OR DELETE ON payroll_attendance_summaries
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 4. University/Institute Course Lecture Sessions & Deprivation (DN)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS course_lecture_attendance_sessions (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            subject_course_id           UUID REFERENCES subjects_courses(id) ON DELETE SET NULL,
            lms_course_id               UUID REFERENCES lms_courses(id) ON DELETE SET NULL,
            program_grade_id            UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            section_id                  UUID REFERENCES sections(id) ON DELETE SET NULL,
            instructor_user_id          UUID REFERENCES users(id) ON DELETE SET NULL,
            live_session_id             UUID REFERENCES lms_live_sessions(id) ON DELETE SET NULL,
            session_date                DATE NOT NULL,
            session_type                VARCHAR(24) NOT NULL DEFAULT 'LECTURE'
                                        CHECK (session_type IN ('LECTURE', 'LAB', 'TUTORIAL', 'SEMINAR')),
            topic_title                 VARCHAR(240),
            contact_hours               NUMERIC(4, 2) NOT NULL DEFAULT 2.00 CHECK (contact_hours > 0),
            first_warning_pct           NUMERIC(5, 2) NOT NULL DEFAULT 15.00 CHECK (first_warning_pct > 0 AND first_warning_pct < 100),
            max_absence_deprivation_pct NUMERIC(5, 2) NOT NULL DEFAULT 25.00 CHECK (max_absence_deprivation_pct > 0 AND max_absence_deprivation_pct <= 100),
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_course_lecture_sessions_lookup
            ON course_lecture_attendance_sessions (session_date DESC, subject_course_id, lms_course_id, section_id);

        DROP TRIGGER IF EXISTS trg_audit_course_lecture_attendance_sessions ON course_lecture_attendance_sessions;
        CREATE TRIGGER trg_audit_course_lecture_attendance_sessions
            AFTER INSERT OR UPDATE OR DELETE ON course_lecture_attendance_sessions
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS course_lecture_attendance_records (
            id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            session_id  UUID NOT NULL REFERENCES course_lecture_attendance_sessions(id) ON DELETE CASCADE,
            student_id  UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            status      VARCHAR(24) NOT NULL DEFAULT 'PRESENT'
                        CHECK (status IN ('PRESENT', 'ABSENT', 'LATE', 'EXCUSED_MEDICAL')),
            source      VARCHAR(24) NOT NULL DEFAULT 'MANUAL',
            excuse_note TEXT,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (session_id, student_id)
        );

        CREATE INDEX IF NOT EXISTS idx_course_lecture_records_student
            ON course_lecture_attendance_records (student_id, status);

        DROP TRIGGER IF EXISTS trg_audit_course_lecture_attendance_records ON course_lecture_attendance_records;
        CREATE TRIGGER trg_audit_course_lecture_attendance_records
            AFTER INSERT OR UPDATE OR DELETE ON course_lecture_attendance_records
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 5. Ensure Accrued Salaries Payable (2120) & Salaries Expense (5110) Exist
        -- ------------------------------------------------------------------
        INSERT INTO gl_accounts (code, name_en, name_ar, account_type, is_active, allow_posting, is_control_account)
        VALUES
            ('5110', 'Salaries & Academic Wages', 'الرواتب والأجور الأكاديمية', 'EXPENSE', TRUE, TRUE, FALSE),
            ('2120', 'Accrued Salaries Payable', 'الرواتب والأجور المستحقة', 'LIABILITY', TRUE, TRUE, FALSE)
        ON CONFLICT (code) DO NOTHING;

        -- ------------------------------------------------------------------
        -- 6. Backfill RBAC Permissions (`biometrics.*`, `attendance.lectures.*`, `hr.payroll_biometrics.*`)
        -- ------------------------------------------------------------------
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (
            VALUES
                ('PRINCIPAL', 'biometrics.*'),
                ('PRINCIPAL', 'biometrics.devices.read'),
                ('PRINCIPAL', 'biometrics.devices.write'),
                ('PRINCIPAL', 'biometrics.punches.read'),
                ('PRINCIPAL', 'biometrics.punches.write'),
                ('PRINCIPAL', 'attendance.lectures.*'),
                ('PRINCIPAL', 'attendance.lectures.read'),
                ('PRINCIPAL', 'attendance.lectures.write'),
                ('PRINCIPAL', 'hr.payroll_biometrics.*'),
                ('PRINCIPAL', 'hr.payroll_biometrics.read'),
                ('PRINCIPAL', 'hr.payroll_biometrics.write'),
                ('PRINCIPAL', 'hr.payroll_biometrics.post'),
                ('REGISTRAR', 'biometrics.devices.read'),
                ('REGISTRAR', 'biometrics.punches.read'),
                ('REGISTRAR', 'attendance.lectures.read'),
                ('REGISTRAR', 'attendance.lectures.write'),
                ('HR_MANAGER', 'biometrics.*'),
                ('HR_MANAGER', 'biometrics.devices.read'),
                ('HR_MANAGER', 'biometrics.devices.write'),
                ('HR_MANAGER', 'biometrics.punches.read'),
                ('HR_MANAGER', 'biometrics.punches.write'),
                ('HR_MANAGER', 'hr.payroll_biometrics.*'),
                ('HR_MANAGER', 'hr.payroll_biometrics.read'),
                ('HR_MANAGER', 'hr.payroll_biometrics.write'),
                ('HR_MANAGER', 'hr.payroll_biometrics.post'),
                ('FINANCE_MANAGER', 'hr.payroll_biometrics.read'),
                ('FINANCE_MANAGER', 'hr.payroll_biometrics.write'),
                ('FINANCE_MANAGER', 'hr.payroll_biometrics.post'),
                ('ACCOUNTANT', 'hr.payroll_biometrics.read'),
                ('ACCOUNTANT', 'hr.payroll_biometrics.post'),
                ('ACADEMIC_COORDINATOR', 'attendance.lectures.read'),
                ('ACADEMIC_COORDINATOR', 'attendance.lectures.write'),
                ('ACADEMIC_COORDINATOR', 'biometrics.punches.read'),
                ('TEACHER', 'attendance.lectures.read'),
                ('TEACHER', 'attendance.lectures.write'),
                ('STUDENT', 'attendance.lectures.read'),
                ('PARENT', 'attendance.lectures.read')
        ) AS p(role_code, perm)
        WHERE r.code = p.role_code
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_course_lecture_attendance_records ON course_lecture_attendance_records;
        DROP TABLE IF EXISTS course_lecture_attendance_records;
        DROP TRIGGER IF EXISTS trg_audit_course_lecture_attendance_sessions ON course_lecture_attendance_sessions;
        DROP TABLE IF EXISTS course_lecture_attendance_sessions;
        DROP TRIGGER IF EXISTS trg_audit_payroll_attendance_summaries ON payroll_attendance_summaries;
        DROP TABLE IF EXISTS payroll_attendance_summaries;
        DROP TRIGGER IF EXISTS trg_audit_staff_daily_attendance ON staff_daily_attendance;
        DROP TABLE IF EXISTS staff_daily_attendance;
        DROP TRIGGER IF EXISTS trg_audit_biometric_raw_punches ON biometric_raw_punches;
        DROP TABLE IF EXISTS biometric_raw_punches;
        DROP TRIGGER IF EXISTS trg_audit_biometric_devices ON biometric_devices;
        DROP TABLE IF EXISTS biometric_devices;
        DROP INDEX IF EXISTS uq_staff_profiles_rfid_card_uid;
        DROP INDEX IF EXISTS uq_staff_profiles_biometric_enroll_id;
        DROP INDEX IF EXISTS uq_students_rfid_card_uid;
        DROP INDEX IF EXISTS uq_students_biometric_enroll_id;
        """
    )
