"""Higher-Ed Upgrade Phase U1: Yemeni University Public Portal, MOHE Admissions, Academic-ID Auth & Student Affairs.

Revision ID: 0030_higher_ed_admissions_and_student_affairs
Revises: 0029_institution_program_level_types
Create Date: 2026-12-27

Schema extensions in each tenant database:
  1. Add `must_change_password` flag on `users` for forced first-login password setup
     for newly admitted university students provisioned with an Academic ID (`الرقم الأكاديمي`).
  2. Create audited Higher-Ed tables (all wired to `record_row_audit_event()`):
       - `university_faculties`
       - `university_specializations` (linked to `programs_or_grades`)
       - `university_admission_applications` (MOHE GPA/stream eligibility & sequential Academic ID issuance)
       - `university_student_service_requests` (Student Affairs forms & Financial Clearance)
  3. Backfill RBAC permissions for Higher-Ed Catalog, Admissions, and Student Affairs.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0030_higher_ed_admissions_and_student_affairs"
down_revision: Union[str, None] = "0029_institution_program_level_types"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. First-login password activation flag on `users`
        -- ------------------------------------------------------------------
        ALTER TABLE users
            ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE;

        -- ------------------------------------------------------------------
        -- 2. University Faculties (`university_faculties`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS university_faculties (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id       UUID REFERENCES campuses(id) ON DELETE SET NULL,
            code            VARCHAR(32) NOT NULL UNIQUE,
            name_ar         VARCHAR(200) NOT NULL,
            name_en         VARCHAR(200) NOT NULL,
            dean_name_ar    VARCHAR(160),
            dean_name_en    VARCHAR(160),
            description_ar  TEXT,
            description_en  TEXT,
            is_active       BOOLEAN NOT NULL DEFAULT TRUE,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_university_faculties_campus
            ON university_faculties (campus_id, is_active);

        DROP TRIGGER IF EXISTS trg_audit_university_faculties ON university_faculties;
        CREATE TRIGGER trg_audit_university_faculties
            AFTER INSERT OR UPDATE OR DELETE ON university_faculties
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 3. University Specializations (`university_specializations`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS university_specializations (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            faculty_id                  UUID NOT NULL REFERENCES university_faculties(id) ON DELETE CASCADE,
            program_grade_id            UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            code                        VARCHAR(32) NOT NULL UNIQUE,
            name_ar                     VARCHAR(200) NOT NULL,
            name_en                     VARCHAR(200) NOT NULL,
            degree_level                VARCHAR(40) NOT NULL DEFAULT 'BACHELOR'
                CHECK (degree_level IN ('DIPLOMA', 'BACHELOR', 'MASTER', 'PHD', 'PROFESSIONAL_CERT')),
            allowed_high_school_streams JSONB NOT NULL DEFAULT '["SCIENTIFIC", "LITERARY", "TECHNICAL"]'::jsonb,
            min_high_school_gpa         NUMERIC(5, 2) NOT NULL DEFAULT 60.00
                CHECK (min_high_school_gpa >= 0 AND min_high_school_gpa <= 100),
            total_credit_hours          INTEGER NOT NULL DEFAULT 132
                CHECK (total_credit_hours > 0),
            credit_hour_fee             NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                CHECK (credit_hour_fee >= 0),
            annual_tuition_fee          NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                CHECK (annual_tuition_fee >= 0),
            seat_capacity               INTEGER NOT NULL DEFAULT 120
                CHECK (seat_capacity >= 0),
            is_published_online         BOOLEAN NOT NULL DEFAULT TRUE,
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_university_specializations_faculty
            ON university_specializations (faculty_id, is_published_online);
        CREATE INDEX IF NOT EXISTS idx_university_specializations_program
            ON university_specializations (program_grade_id);

        DROP TRIGGER IF EXISTS trg_audit_university_specializations ON university_specializations;
        CREATE TRIGGER trg_audit_university_specializations
            AFTER INSERT OR UPDATE OR DELETE ON university_specializations
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 4. Yemeni Electronic Admission Applications (`university_admission_applications`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS university_admission_applications (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            application_no              VARCHAR(40) NOT NULL UNIQUE,
            academic_year_label         VARCHAR(32) NOT NULL DEFAULT '2026-2027',
            first_name_ar               VARCHAR(120) NOT NULL,
            last_name_ar                VARCHAR(120) NOT NULL,
            full_name_en                VARCHAR(220),
            phone_whatsapp              VARCHAR(40) NOT NULL,
            email                       VARCHAR(180),
            national_id_no              VARCHAR(60),
            high_school_seat_no         VARCHAR(60),
            high_school_grad_year       INTEGER,
            high_school_percentage      NUMERIC(5, 2) NOT NULL
                CHECK (high_school_percentage >= 0 AND high_school_percentage <= 100),
            high_school_stream          VARCHAR(32) NOT NULL DEFAULT 'SCIENTIFIC'
                CHECK (high_school_stream IN ('SCIENTIFIC', 'LITERARY', 'TECHNICAL')),
            high_school_name            VARCHAR(220),
            primary_specialization_id   UUID NOT NULL REFERENCES university_specializations(id) ON DELETE RESTRICT,
            secondary_specialization_id UUID REFERENCES university_specializations(id) ON DELETE SET NULL,
            eligibility_passed          BOOLEAN NOT NULL DEFAULT TRUE,
            documents_json              JSONB NOT NULL DEFAULT '[]'::jsonb,
            status                      VARCHAR(32) NOT NULL DEFAULT 'SUBMITTED'
                CHECK (status IN ('SUBMITTED', 'UNDER_REVIEW', 'ACCEPTED', 'PROVISIONED_STUDENT', 'REJECTED')),
            issued_academic_no          VARCHAR(48) UNIQUE,
            provisioned_student_id      UUID REFERENCES students(id) ON DELETE SET NULL,
            reviewer_notes              TEXT,
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_uni_adm_apps_status_created
            ON university_admission_applications (status, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_uni_adm_apps_spec
            ON university_admission_applications (primary_specialization_id, status);
        CREATE INDEX IF NOT EXISTS idx_uni_adm_apps_phone
            ON university_admission_applications (phone_whatsapp);

        DROP TRIGGER IF EXISTS trg_audit_university_admission_applications ON university_admission_applications;
        CREATE TRIGGER trg_audit_university_admission_applications
            AFTER INSERT OR UPDATE OR DELETE ON university_admission_applications
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 5. Student Affairs Service Requests (`university_student_service_requests`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS university_student_service_requests (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id              UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            request_type            VARCHAR(48) NOT NULL
                CHECK (request_type IN (
                    'ENROLLMENT_PROOF',
                    'FREEZE_SEMESTER',
                    'POSTPONE_TERM',
                    'MAJOR_TRANSFER',
                    'GRADE_APPEAL',
                    'EXAM_ENTRY_CARD',
                    'FINANCIAL_CLEARANCE'
                )),
            semester_label          VARCHAR(64),
            payload_json            JSONB NOT NULL DEFAULT '{}'::jsonb,
            financial_clearance_ok  BOOLEAN NOT NULL DEFAULT FALSE,
            status                  VARCHAR(32) NOT NULL DEFAULT 'PENDING'
                CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
            decision_notes          TEXT,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_uni_student_svc_reqs_student
            ON university_student_service_requests (student_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_uni_student_svc_reqs_status
            ON university_student_service_requests (status, request_type, created_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_university_student_service_requests ON university_student_service_requests;
        CREATE TRIGGER trg_audit_university_student_service_requests
            AFTER INSERT OR UPDATE OR DELETE ON university_student_service_requests
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- ------------------------------------------------------------------
        -- 6. Backfill RBAC Permissions for Higher-Ed Admissions & Student Affairs
        -- ------------------------------------------------------------------
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (
            VALUES
                ('PRINCIPAL', 'higher_ed.catalog.read'),
                ('PRINCIPAL', 'higher_ed.catalog.write'),
                ('PRINCIPAL', 'higher_ed.admissions.read'),
                ('PRINCIPAL', 'higher_ed.admissions.write'),
                ('PRINCIPAL', 'higher_ed.admissions.provision'),
                ('PRINCIPAL', 'higher_ed.student_affairs.read'),
                ('PRINCIPAL', 'higher_ed.student_affairs.write'),
                ('PRINCIPAL', 'higher_ed.student_affairs.decide'),
                ('REGISTRAR', 'higher_ed.catalog.read'),
                ('REGISTRAR', 'higher_ed.catalog.write'),
                ('REGISTRAR', 'higher_ed.admissions.read'),
                ('REGISTRAR', 'higher_ed.admissions.write'),
                ('REGISTRAR', 'higher_ed.admissions.provision'),
                ('REGISTRAR', 'higher_ed.student_affairs.read'),
                ('REGISTRAR', 'higher_ed.student_affairs.write'),
                ('REGISTRAR', 'higher_ed.student_affairs.decide'),
                ('FINANCE_MANAGER', 'higher_ed.admissions.read'),
                ('FINANCE_MANAGER', 'higher_ed.student_affairs.read'),
                ('ACCOUNTANT', 'higher_ed.admissions.read'),
                ('ACCOUNTANT', 'higher_ed.student_affairs.read'),
                ('TEACHER', 'higher_ed.catalog.read'),
                ('STUDENT', 'portal.student_affairs.read'),
                ('STUDENT', 'portal.student_affairs.write')
        ) AS p(role_code, perm)
        WHERE r.code = p.role_code
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_university_student_service_requests ON university_student_service_requests;
        DROP TABLE IF EXISTS university_student_service_requests CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_university_admission_applications ON university_admission_applications;
        DROP TABLE IF EXISTS university_admission_applications CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_university_specializations ON university_specializations;
        DROP TABLE IF EXISTS university_specializations CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_university_faculties ON university_faculties;
        DROP TABLE IF EXISTS university_faculties CASCADE;

        ALTER TABLE users
            DROP COLUMN IF EXISTS must_change_password;

        DELETE FROM role_permissions
        WHERE permission_code IN (
            'higher_ed.catalog.read',
            'higher_ed.catalog.write',
            'higher_ed.admissions.read',
            'higher_ed.admissions.write',
            'higher_ed.admissions.provision',
            'higher_ed.student_affairs.read',
            'higher_ed.student_affairs.write',
            'higher_ed.student_affairs.decide',
            'portal.student_affairs.read',
            'portal.student_affairs.write'
        );
        """
    )
