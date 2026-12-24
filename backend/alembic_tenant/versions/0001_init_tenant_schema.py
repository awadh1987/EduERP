"""Initialize Isolated School Tenant database schema (tenant_{school_id}).

Revision ID: 0001_init_tenant_schema
Revises: None
Create Date: 2026-12-24 06:00:00.000000

Modules included:
  1. Campuses & White-Label Branding Settings
  2. Users & RBAC (Roles, Permissions, Campus-Scoped Role Assignments)
  3. Admissions & SIS (Academic Years/Terms, K-12 Grades & College Programs,
     Sections, Guardians, Applications, Students, Enrollments, Transfers)
  4. K-12 & College Academics & Optional LMS (Subjects/Credit Courses,
     Timetables, Exams, Results, Lesson Plans, LMS Activities & Submissions)
  5. Attendance & Behavior Logs
  6. Double-Entry General Ledger (Chart of Accounts, Journal Entries & Lines)
  7. Tuition, Installment Schedules, Scholarships/Grants, Invoices & Receipts
  8. HR & Payroll (Staff Profiles, Attendance, Leaves, Payroll Runs & Items)
  9. Transport & Fleet (Routes, Student Assignments, Boarding Logs)
 10. Library & Store Inventory (Items/ISBN, Circulation Loans, Stock Ledger)
 11. Offline Edge Outbox Sync (Outbox Events & Idempotent Processed Events)
 12. Omnichannel Comms, Standalone CMS, Media Manager, Maker-Checker Approvals
     & Immutable Row-Level Audit Trail (from 0002_cms_comms_and_audit.sql)
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0001_init_tenant_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto";')

    # ==================================================================
    # 1. Campuses & Per-School / Per-Campus White-Label Branding
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS campuses (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(20) UNIQUE NOT NULL,
            name_en VARCHAR(255) NOT NULL,
            name_ar VARCHAR(255) NOT NULL,
            address_en TEXT,
            address_ar TEXT,
            phone VARCHAR(50),
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS school_branding_settings (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID UNIQUE REFERENCES campuses(id) ON DELETE CASCADE,
            brand_name_en VARCHAR(255) NOT NULL,
            brand_name_ar VARCHAR(255) NOT NULL,
            logo_light_url TEXT NOT NULL DEFAULT '/assets/default-school-logo.svg',
            logo_dark_url TEXT,
            favicon_url TEXT NOT NULL DEFAULT '/assets/default-favicon.ico',
            apple_touch_icon_url TEXT,
            login_banner_url TEXT,
            official_stamp_url TEXT,
            principal_signature_url TEXT,
            primary_color VARCHAR(7) NOT NULL DEFAULT '#1E3A8A',
            secondary_color VARCHAR(7) NOT NULL DEFAULT '#0D9488',
            accent_color VARCHAR(7) NOT NULL DEFAULT '#D97706',
            report_header_en TEXT,
            report_header_ar TEXT,
            report_footer_en TEXT,
            report_footer_ar TEXT,
            hide_platform_branding BOOLEAN NOT NULL DEFAULT FALSE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    # ==================================================================
    # 2. Users & RBAC (Role-Based + Campus-Scoped Access Control)
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            username VARCHAR(100) UNIQUE NOT NULL,
            email VARCHAR(255) UNIQUE,
            phone VARCHAR(50) UNIQUE,
            password_hash TEXT NOT NULL,
            full_name_en VARCHAR(255) NOT NULL,
            full_name_ar VARCHAR(255) NOT NULL,
            preferred_locale VARCHAR(5) NOT NULL DEFAULT 'ar'
                CHECK (preferred_locale IN ('ar', 'en')),
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            last_login_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS roles (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(50) UNIQUE NOT NULL,
            name_en VARCHAR(100) NOT NULL,
            name_ar VARCHAR(100) NOT NULL,
            is_system BOOLEAN NOT NULL DEFAULT FALSE
        );

        CREATE TABLE IF NOT EXISTS role_permissions (
            role_id UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
            permission_code VARCHAR(100) NOT NULL,
            PRIMARY KEY (role_id, permission_code)
        );

        CREATE TABLE IF NOT EXISTS user_role_assignments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role_id UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
            campus_id UUID REFERENCES campuses(id) ON DELETE CASCADE,
            assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_user_role_campus_unique
            ON user_role_assignments (user_id, role_id, COALESCE(campus_id, '00000000-0000-0000-0000-000000000000'::uuid));
        """
    )

    # ==================================================================
    # 3. Admissions, SIS & Multi-Campus Enrollment
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS academic_years (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(20) UNIQUE NOT NULL,
            name_en VARCHAR(100) NOT NULL,
            name_ar VARCHAR(100) NOT NULL,
            start_date DATE NOT NULL,
            end_date DATE NOT NULL,
            is_current BOOLEAN NOT NULL DEFAULT FALSE,
            CHECK (end_date > start_date)
        );

        CREATE TABLE IF NOT EXISTS academic_terms (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            academic_year_id UUID NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            name_en VARCHAR(100) NOT NULL,
            name_ar VARCHAR(100) NOT NULL,
            start_date DATE NOT NULL,
            end_date DATE NOT NULL,
            weight_percent NUMERIC(5,2) NOT NULL DEFAULT 50.00 CHECK (weight_percent >= 0 AND weight_percent <= 100),
            CHECK (end_date >= start_date)
        );

        CREATE TABLE IF NOT EXISTS programs_or_grades (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            level_type VARCHAR(20) NOT NULL CHECK (level_type IN ('K12_GRADE', 'COLLEGE_PROGRAM')),
            stage_code VARCHAR(30),
            code VARCHAR(30) NOT NULL,
            name_en VARCHAR(150) NOT NULL,
            name_ar VARCHAR(150) NOT NULL,
            required_credit_hours NUMERIC(6,2),
            sequence_order INT NOT NULL DEFAULT 1,
            UNIQUE (campus_id, code)
        );

        CREATE TABLE IF NOT EXISTS sections (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            program_grade_id UUID NOT NULL REFERENCES programs_or_grades(id) ON DELETE CASCADE,
            academic_year_id UUID NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            name_en VARCHAR(50) NOT NULL,
            name_ar VARCHAR(50) NOT NULL,
            capacity INT NOT NULL DEFAULT 30 CHECK (capacity > 0),
            homeroom_teacher_id UUID REFERENCES users(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS guardians (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID UNIQUE REFERENCES users(id) ON DELETE SET NULL,
            national_id VARCHAR(50),
            full_name_en VARCHAR(255) NOT NULL,
            full_name_ar VARCHAR(255) NOT NULL,
            phone_primary VARCHAR(50) NOT NULL,
            phone_whatsapp VARCHAR(50),
            occupation VARCHAR(100),
            address TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS admission_applications (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            application_no VARCHAR(40) UNIQUE NOT NULL,
            campus_id UUID NOT NULL REFERENCES campuses(id),
            target_academic_year_id UUID NOT NULL REFERENCES academic_years(id),
            target_program_grade_id UUID NOT NULL REFERENCES programs_or_grades(id),
            student_name_en VARCHAR(255) NOT NULL,
            student_name_ar VARCHAR(255) NOT NULL,
            date_of_birth DATE NOT NULL,
            gender VARCHAR(10) NOT NULL CHECK (gender IN ('MALE', 'FEMALE')),
            guardian_info JSONB NOT NULL,
            documents_checklist JSONB NOT NULL DEFAULT '[]'::jsonb,
            status VARCHAR(30) NOT NULL DEFAULT 'APPLIED'
                CHECK (status IN ('INQUIRY', 'APPLIED', 'DOC_REVIEW', 'EXAM', 'ACCEPTED', 'REJECTED', 'ENROLLED')),
            public_zoning_code VARCHAR(50),
            reviewed_by UUID REFERENCES users(id) ON DELETE SET NULL,
            submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_admission_applications_status
            ON admission_applications (campus_id, status, submitted_at DESC);

        CREATE TABLE IF NOT EXISTS students (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID UNIQUE REFERENCES users(id) ON DELETE SET NULL,
            admission_no VARCHAR(40) UNIQUE NOT NULL,
            national_id VARCHAR(50),
            full_name_en VARCHAR(255) NOT NULL,
            full_name_ar VARCHAR(255) NOT NULL,
            date_of_birth DATE NOT NULL,
            gender VARCHAR(10) NOT NULL CHECK (gender IN ('MALE', 'FEMALE')),
            qr_badge_token VARCHAR(128) UNIQUE NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('ACTIVE', 'TRANSFERRED', 'GRADUATED', 'WITHDRAWN')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS student_guardians (
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            guardian_id UUID NOT NULL REFERENCES guardians(id) ON DELETE CASCADE,
            relationship VARCHAR(30) NOT NULL
                CHECK (relationship IN ('FATHER', 'MOTHER', 'GUARDIAN', 'SPONSOR')),
            is_financial_sponsor BOOLEAN NOT NULL DEFAULT TRUE,
            PRIMARY KEY (student_id, guardian_id)
        );

        CREATE TABLE IF NOT EXISTS student_enrollments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            campus_id UUID NOT NULL REFERENCES campuses(id),
            academic_year_id UUID NOT NULL REFERENCES academic_years(id),
            program_grade_id UUID NOT NULL REFERENCES programs_or_grades(id),
            section_id UUID REFERENCES sections(id) ON DELETE SET NULL,
            roll_number VARCHAR(30),
            enrollment_status VARCHAR(20) NOT NULL DEFAULT 'ENROLLED'
                CHECK (enrollment_status IN ('ENROLLED', 'PROMOTED', 'RETAINED', 'TRANSFERRED', 'GRADUATED')),
            enrolled_at DATE NOT NULL DEFAULT CURRENT_DATE,
            UNIQUE (student_id, academic_year_id)
        );

        CREATE INDEX IF NOT EXISTS idx_student_enrollments_section
            ON student_enrollments (academic_year_id, campus_id, section_id);

        CREATE TABLE IF NOT EXISTS student_transfers (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            transfer_type VARCHAR(20) NOT NULL CHECK (transfer_type IN ('INTERNAL_CAMPUS', 'EXTERNAL_TC')),
            from_campus_id UUID NOT NULL REFERENCES campuses(id),
            to_campus_id UUID REFERENCES campuses(id),
            destination_school_name VARCHAR(255),
            certificate_no VARCHAR(50) UNIQUE,
            financial_clearance BOOLEAN NOT NULL DEFAULT FALSE,
            library_clearance BOOLEAN NOT NULL DEFAULT FALSE,
            reason TEXT,
            approved_by UUID REFERENCES users(id) ON DELETE SET NULL,
            effective_date DATE NOT NULL DEFAULT CURRENT_DATE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    # ==================================================================
    # 4. K-12 & College Academics, Timetables, Exams & Optional LMS
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS subjects_courses (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            program_grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            code VARCHAR(30) NOT NULL,
            name_en VARCHAR(150) NOT NULL,
            name_ar VARCHAR(150) NOT NULL,
            credit_hours NUMERIC(4,2) NOT NULL DEFAULT 1.00 CHECK (credit_hours > 0),
            prerequisite_course_id UUID REFERENCES subjects_courses(id) ON DELETE SET NULL,
            is_elective BOOLEAN NOT NULL DEFAULT FALSE
        );

        CREATE TABLE IF NOT EXISTS timetable_slots (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID NOT NULL REFERENCES campuses(id),
            academic_year_id UUID NOT NULL REFERENCES academic_years(id),
            section_id UUID NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id),
            teacher_id UUID NOT NULL REFERENCES users(id),
            day_of_week SMALLINT NOT NULL CHECK (day_of_week BETWEEN 0 AND 6),
            start_time TIME NOT NULL,
            end_time TIME NOT NULL,
            room_code VARCHAR(50),
            CHECK (end_time > start_time)
        );

        CREATE INDEX IF NOT EXISTS idx_timetable_teacher_day
            ON timetable_slots (academic_year_id, teacher_id, day_of_week, start_time);
        CREATE INDEX IF NOT EXISTS idx_timetable_section_day
            ON timetable_slots (academic_year_id, section_id, day_of_week, start_time);

        CREATE TABLE IF NOT EXISTS lesson_plans (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            section_id UUID NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id),
            teacher_id UUID NOT NULL REFERENCES users(id),
            week_number SMALLINT NOT NULL CHECK (week_number > 0),
            topic_en VARCHAR(255) NOT NULL,
            topic_ar VARCHAR(255) NOT NULL,
            objectives_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            approval_status VARCHAR(20) NOT NULL DEFAULT 'SUBMITTED'
                CHECK (approval_status IN ('DRAFT', 'SUBMITTED', 'APPROVED', 'REVISION_REQUESTED')),
            approved_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS exams (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            academic_term_id UUID NOT NULL REFERENCES academic_terms(id) ON DELETE CASCADE,
            program_grade_id UUID NOT NULL REFERENCES programs_or_grades(id),
            subject_id UUID NOT NULL REFERENCES subjects_courses(id),
            title_en VARCHAR(150) NOT NULL,
            title_ar VARCHAR(150) NOT NULL,
            max_marks NUMERIC(6,2) NOT NULL CHECK (max_marks > 0),
            weight_percent NUMERIC(5,2) NOT NULL CHECK (weight_percent >= 0 AND weight_percent <= 100),
            exam_date DATE
        );

        CREATE TABLE IF NOT EXISTS exam_results (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            exam_id UUID NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            marks_obtained NUMERIC(6,2) CHECK (marks_obtained >= 0),
            grade_letter VARCHAR(10),
            gpa_points NUMERIC(4,2),
            remarks TEXT,
            is_approved BOOLEAN NOT NULL DEFAULT FALSE,
            entered_by UUID REFERENCES users(id) ON DELETE SET NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (exam_id, student_id)
        );

        CREATE INDEX IF NOT EXISTS idx_exam_results_student
            ON exam_results (student_id, exam_id);

        CREATE TABLE IF NOT EXISTS lms_activities (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            section_id UUID NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
            subject_id UUID NOT NULL REFERENCES subjects_courses(id),
            teacher_id UUID NOT NULL REFERENCES users(id),
            activity_type VARCHAR(20) NOT NULL CHECK (activity_type IN ('HOMEWORK', 'QUIZ', 'MATERIAL')),
            title_en VARCHAR(255) NOT NULL,
            title_ar VARCHAR(255) NOT NULL,
            content_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            due_at TIMESTAMPTZ,
            max_score NUMERIC(6,2),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS lms_submissions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            activity_id UUID NOT NULL REFERENCES lms_activities(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            submission_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            attachment_url TEXT,
            score_awarded NUMERIC(6,2),
            feedback TEXT,
            submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            graded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            graded_at TIMESTAMPTZ,
            UNIQUE (activity_id, student_id)
        );
        """
    )

    # ==================================================================
    # 5. Attendance & Behavior Logs
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS student_attendance (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            section_id UUID NOT NULL REFERENCES sections(id),
            timetable_slot_id UUID REFERENCES timetable_slots(id) ON DELETE SET NULL,
            attendance_date DATE NOT NULL,
            status VARCHAR(20) NOT NULL CHECK (status IN ('PRESENT', 'ABSENT', 'LATE', 'EXCUSED')),
            check_in_method VARCHAR(20) NOT NULL
                CHECK (check_in_method IN ('MANUAL', 'QR_SCAN', 'BIOMETRIC', 'MOBILE')),
            check_in_time TIMESTAMPTZ,
            recorded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            alert_sent BOOLEAN NOT NULL DEFAULT FALSE,
            sync_id UUID NOT NULL DEFAULT gen_random_uuid(),
            origin_node_id VARCHAR(64) NOT NULL DEFAULT 'cloud',
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (student_id, attendance_date, timetable_slot_id)
        );

        CREATE INDEX IF NOT EXISTS idx_student_attendance_date
            ON student_attendance (section_id, attendance_date DESC);

        CREATE TABLE IF NOT EXISTS behavior_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            recorded_by UUID NOT NULL REFERENCES users(id),
            log_type VARCHAR(20) NOT NULL CHECK (log_type IN ('MERIT', 'INFRACTION')),
            severity VARCHAR(20) NOT NULL DEFAULT 'LOW' CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH')),
            points INT NOT NULL DEFAULT 0,
            description_en TEXT NOT NULL,
            description_ar TEXT,
            parent_notified BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    # ==================================================================
    # 6. Double-Entry General Ledger (GL)
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS gl_accounts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(30) UNIQUE NOT NULL,
            name_en VARCHAR(150) NOT NULL,
            name_ar VARCHAR(150) NOT NULL,
            account_type VARCHAR(20) NOT NULL
                CHECK (account_type IN ('ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE')),
            parent_id UUID REFERENCES gl_accounts(id) ON DELETE SET NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE
        );

        CREATE TABLE IF NOT EXISTS journal_entries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            entry_no VARCHAR(40) UNIQUE NOT NULL,
            campus_id UUID NOT NULL REFERENCES campuses(id),
            entry_date DATE NOT NULL,
            reference_type VARCHAR(40)
                CHECK (reference_type IN ('INVOICE', 'PAYMENT', 'REFUND', 'PAYROLL', 'INVENTORY', 'GRANT', 'MANUAL')),
            reference_id UUID,
            description TEXT NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'POSTED'
                CHECK (status IN ('DRAFT', 'POSTED', 'REVERSED')),
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_journal_entries_date
            ON journal_entries (campus_id, entry_date DESC);

        CREATE TABLE IF NOT EXISTS journal_lines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            journal_entry_id UUID NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE,
            account_id UUID NOT NULL REFERENCES gl_accounts(id),
            debit NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            credit NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            CHECK (debit >= 0 AND credit >= 0 AND (debit > 0 OR credit > 0) AND NOT (debit > 0 AND credit > 0))
        );

        CREATE INDEX IF NOT EXISTS idx_journal_lines_account
            ON journal_lines (account_id, journal_entry_id);
        """
    )

    # ==================================================================
    # 7. Tuition, Installments, Grants, Invoices & Payment Receipts
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS fee_structures (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            academic_year_id UUID NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            program_grade_id UUID REFERENCES programs_or_grades(id) ON DELETE CASCADE,
            fee_category VARCHAR(30) NOT NULL
                CHECK (fee_category IN ('TUITION', 'REGISTRATION', 'TRANSPORT', 'BOOKS', 'UNIFORM', 'ACTIVITY', 'MINISTRY_CAPITATION')),
            name_en VARCHAR(150) NOT NULL,
            name_ar VARCHAR(150) NOT NULL,
            amount NUMERIC(14,2) NOT NULL CHECK (amount >= 0),
            revenue_account_id UUID REFERENCES gl_accounts(id) ON DELETE SET NULL,
            is_mandatory BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS fee_installment_schedules (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            fee_structure_id UUID NOT NULL REFERENCES fee_structures(id) ON DELETE CASCADE,
            installment_no SMALLINT NOT NULL CHECK (installment_no > 0),
            label_en VARCHAR(100) NOT NULL,
            label_ar VARCHAR(100) NOT NULL,
            percentage NUMERIC(5,2) NOT NULL CHECK (percentage > 0 AND percentage <= 100),
            due_date DATE NOT NULL,
            late_fee_amount NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (late_fee_amount >= 0),
            UNIQUE (fee_structure_id, installment_no)
        );

        CREATE TABLE IF NOT EXISTS scholarships_and_grants (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(40) UNIQUE NOT NULL,
            name_en VARCHAR(150) NOT NULL,
            name_ar VARCHAR(150) NOT NULL,
            grant_type VARCHAR(30) NOT NULL
                CHECK (grant_type IN ('SCHOLARSHIP', 'SIBLING_DISCOUNT', 'FINANCIAL_AID', 'MINISTRY_GRANT', 'STAFF_CHILD')),
            discount_mode VARCHAR(20) NOT NULL CHECK (discount_mode IN ('PERCENT', 'FIXED')),
            discount_value NUMERIC(14,2) NOT NULL CHECK (discount_value >= 0),
            funding_gl_account_id UUID REFERENCES gl_accounts(id) ON DELETE SET NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE
        );

        CREATE TABLE IF NOT EXISTS student_invoices (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            invoice_no VARCHAR(40) UNIQUE NOT NULL,
            student_id UUID NOT NULL REFERENCES students(id),
            campus_id UUID NOT NULL REFERENCES campuses(id),
            academic_year_id UUID NOT NULL REFERENCES academic_years(id),
            funding_source VARCHAR(20) NOT NULL DEFAULT 'PARENT'
                CHECK (funding_source IN ('PARENT', 'MINISTRY_GRANT', 'SCHOLARSHIP')),
            scholarship_grant_id UUID REFERENCES scholarships_and_grants(id) ON DELETE SET NULL,
            gross_amount NUMERIC(14,2) NOT NULL CHECK (gross_amount >= 0),
            discount_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (discount_amount >= 0),
            net_amount NUMERIC(14,2) NOT NULL CHECK (net_amount >= 0),
            paid_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (paid_amount >= 0),
            due_date DATE NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'UNPAID'
                CHECK (status IN ('UNPAID', 'PARTIAL', 'PAID', 'CANCELLED')),
            idempotency_key VARCHAR(64) UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_student_invoices_student_status
            ON student_invoices (student_id, status, due_date);

        CREATE TABLE IF NOT EXISTS payment_receipts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            receipt_no VARCHAR(40) UNIQUE NOT NULL,
            invoice_id UUID NOT NULL REFERENCES student_invoices(id),
            student_id UUID NOT NULL REFERENCES students(id),
            amount NUMERIC(14,2) NOT NULL CHECK (amount > 0),
            payment_method VARCHAR(30) NOT NULL
                CHECK (payment_method IN ('CASH', 'BANK_TRANSFER', 'CHEQUE', 'ONLINE_GATEWAY', 'MOBILE_WALLET')),
            external_reference VARCHAR(150),
            proof_attachment_url TEXT,
            verification_status VARCHAR(25) NOT NULL DEFAULT 'VERIFIED'
                CHECK (verification_status IN ('PENDING_VERIFICATION', 'VERIFIED', 'REJECTED', 'VOIDED')),
            received_by UUID REFERENCES users(id) ON DELETE SET NULL,
            verified_by UUID REFERENCES users(id) ON DELETE SET NULL,
            idempotency_key VARCHAR(64) UNIQUE,
            origin_node_id VARCHAR(64) NOT NULL DEFAULT 'cloud',
            paid_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_payment_receipts_invoice
            ON payment_receipts (invoice_id, verification_status);
        """
    )

    # ==================================================================
    # 8. HR & Payroll (Private & Public Civil-Service Scales)
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staff_profiles (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            campus_id UUID NOT NULL REFERENCES campuses(id),
            employee_code VARCHAR(40) UNIQUE NOT NULL,
            designation_en VARCHAR(100) NOT NULL,
            designation_ar VARCHAR(100) NOT NULL,
            contract_type VARCHAR(20) NOT NULL DEFAULT 'FULL_TIME'
                CHECK (contract_type IN ('FULL_TIME', 'PART_TIME', 'ADJUNCT', 'CIVIL_SERVICE')),
            civil_service_grade VARCHAR(30),
            basic_salary NUMERIC(14,2) NOT NULL DEFAULT 0.00 CHECK (basic_salary >= 0),
            allowances_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            bank_iban VARCHAR(64),
            hire_date DATE NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE
        );

        CREATE TABLE IF NOT EXISTS staff_attendance (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            staff_id UUID NOT NULL REFERENCES staff_profiles(id) ON DELETE CASCADE,
            attendance_date DATE NOT NULL,
            check_in_at TIMESTAMPTZ,
            check_out_at TIMESTAMPTZ,
            status VARCHAR(20) NOT NULL DEFAULT 'PRESENT'
                CHECK (status IN ('PRESENT', 'ABSENT', 'LATE', 'ON_LEAVE')),
            source VARCHAR(20) NOT NULL DEFAULT 'MANUAL'
                CHECK (source IN ('MANUAL', 'BIOMETRIC', 'MOBILE_GEOFENCE')),
            UNIQUE (staff_id, attendance_date)
        );

        CREATE TABLE IF NOT EXISTS staff_leaves (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            staff_id UUID NOT NULL REFERENCES staff_profiles(id) ON DELETE CASCADE,
            leave_type VARCHAR(20) NOT NULL
                CHECK (leave_type IN ('ANNUAL', 'SICK', 'EMERGENCY', 'MATERNITY', 'UNPAID')),
            start_date DATE NOT NULL,
            end_date DATE NOT NULL,
            reason TEXT,
            status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
                CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
            approved_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (end_date >= start_date)
        );

        CREATE TABLE IF NOT EXISTS payroll_runs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID NOT NULL REFERENCES campuses(id),
            period_month DATE NOT NULL,
            status VARCHAR(25) NOT NULL DEFAULT 'DRAFT'
                CHECK (status IN ('DRAFT', 'APPROVED', 'PAID', 'EXPORTED_MINISTRY')),
            total_gross NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            total_deductions NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            total_net NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            journal_entry_id UUID REFERENCES journal_entries(id) ON DELETE SET NULL,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (campus_id, period_month)
        );

        CREATE TABLE IF NOT EXISTS payroll_items (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            payroll_run_id UUID NOT NULL REFERENCES payroll_runs(id) ON DELETE CASCADE,
            staff_id UUID NOT NULL REFERENCES staff_profiles(id),
            basic_salary NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            allowances_total NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            overtime_amount NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            deductions_total NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            net_salary NUMERIC(14,2) NOT NULL DEFAULT 0.00,
            breakdown_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            UNIQUE (payroll_run_id, staff_id)
        );
        """
    )

    # ==================================================================
    # 9. Transport & Fleet Management
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS transport_routes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID NOT NULL REFERENCES campuses(id),
            route_code VARCHAR(30) UNIQUE NOT NULL,
            name_en VARCHAR(150) NOT NULL,
            name_ar VARCHAR(150) NOT NULL,
            vehicle_plate VARCHAR(30),
            seat_capacity INT NOT NULL DEFAULT 30 CHECK (seat_capacity > 0),
            driver_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            stops_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            is_active BOOLEAN NOT NULL DEFAULT TRUE
        );

        CREATE TABLE IF NOT EXISTS student_transport_assignments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            route_id UUID NOT NULL REFERENCES transport_routes(id) ON DELETE CASCADE,
            academic_year_id UUID NOT NULL REFERENCES academic_years(id),
            pickup_stop VARCHAR(150),
            dropoff_stop VARCHAR(150),
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            UNIQUE (student_id, academic_year_id)
        );

        CREATE TABLE IF NOT EXISTS transport_boarding_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            route_id UUID NOT NULL REFERENCES transport_routes(id) ON DELETE CASCADE,
            direction VARCHAR(20) NOT NULL CHECK (direction IN ('PICKUP', 'DROPOFF')),
            scan_method VARCHAR(20) NOT NULL DEFAULT 'QR_SCAN'
                CHECK (scan_method IN ('QR_SCAN', 'RFID', 'MANUAL')),
            latitude NUMERIC(9,6),
            longitude NUMERIC(9,6),
            boarded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            recorded_by UUID REFERENCES users(id) ON DELETE SET NULL
        );
        """
    )

    # ==================================================================
    # 10. Library & Store Inventory
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS inventory_items (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID NOT NULL REFERENCES campuses(id),
            sku VARCHAR(50) UNIQUE NOT NULL,
            item_category VARCHAR(30) NOT NULL
                CHECK (item_category IN ('UNIFORM', 'TEXTBOOK', 'LIBRARY_BOOK', 'LAB_ASSET', 'STATIONERY')),
            isbn VARCHAR(20),
            name_en VARCHAR(255) NOT NULL,
            name_ar VARCHAR(255) NOT NULL,
            quantity_on_hand INT NOT NULL DEFAULT 0,
            reorder_level INT NOT NULL DEFAULT 5,
            unit_price NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (unit_price >= 0),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS library_loans (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id UUID NOT NULL REFERENCES inventory_items(id) ON DELETE CASCADE,
            borrower_user_id UUID NOT NULL REFERENCES users(id),
            loan_type VARCHAR(20) NOT NULL DEFAULT 'LIBRARY'
                CHECK (loan_type IN ('LIBRARY', 'PUBLIC_TEXTBOOK_LOAN')),
            issued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            due_date DATE NOT NULL,
            returned_at TIMESTAMPTZ,
            return_condition VARCHAR(30),
            fine_amount NUMERIC(10,2) NOT NULL DEFAULT 0.00 CHECK (fine_amount >= 0)
        );

        CREATE TABLE IF NOT EXISTS inventory_transactions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id UUID NOT NULL REFERENCES inventory_items(id) ON DELETE CASCADE,
            campus_id UUID NOT NULL REFERENCES campuses(id),
            tx_type VARCHAR(25) NOT NULL
                CHECK (tx_type IN ('STOCK_IN', 'STOCK_OUT', 'STUDENT_SALE', 'TEXTBOOK_LOAN', 'ADJUSTMENT')),
            stock_delta INT NOT NULL,
            unit_price NUMERIC(12,2) NOT NULL DEFAULT 0.00,
            reference_student_id UUID REFERENCES students(id) ON DELETE SET NULL,
            notes TEXT,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    # ==================================================================
    # 11. Offline Edge Outbox & Idempotent Sync Ledger
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS outbox_sync_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            seq_no BIGSERIAL UNIQUE NOT NULL,
            origin_node_id VARCHAR(64) NOT NULL,
            entity_table VARCHAR(100) NOT NULL,
            entity_id UUID NOT NULL,
            operation VARCHAR(10) NOT NULL CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE')),
            payload JSONB NOT NULL,
            synced_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_outbox_sync_unsynced
            ON outbox_sync_events (seq_no)
            WHERE synced_at IS NULL;

        CREATE TABLE IF NOT EXISTS processed_sync_events (
            event_id UUID PRIMARY KEY,
            edge_node_id VARCHAR(64) NOT NULL,
            entity_table VARCHAR(100) NOT NULL,
            processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    # ==================================================================
    # 12. Omnichannel Comms, Standalone CMS, Media Manager,
    #     Maker-Checker Approvals & Immutable Audit Trail
    #     (Consolidated from 0002_cms_comms_and_audit.sql)
    # ==================================================================
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS communication_channels (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            channel VARCHAR(20) UNIQUE NOT NULL,
            provider_name VARCHAR(60) NOT NULL,
            endpoint_url TEXT,
            sender_id VARCHAR(100),
            api_key_encrypted TEXT,
            extra_config JSONB NOT NULL DEFAULT '{}'::jsonb,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS communication_templates (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            event_code VARCHAR(60) NOT NULL,
            channel VARCHAR(20) NOT NULL,
            subject_en VARCHAR(255),
            subject_ar VARCHAR(255),
            body_en TEXT NOT NULL,
            body_ar TEXT NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (event_code, channel)
        );

        CREATE TABLE IF NOT EXISTS notification_outbox (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            channel VARCHAR(20) NOT NULL,
            recipient VARCHAR(255) NOT NULL,
            subject VARCHAR(255),
            body TEXT NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'QUEUED',
            retry_count INT NOT NULL DEFAULT 0,
            provider_message_id VARCHAR(150),
            error_message TEXT,
            scheduled_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            sent_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_notification_outbox_queue
            ON notification_outbox (status, scheduled_at)
            WHERE status IN ('QUEUED', 'FAILED');

        CREATE TABLE IF NOT EXISTS school_landing_pages (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID UNIQUE REFERENCES campuses(id) ON DELETE CASCADE,
            hero_title_en VARCHAR(255) NOT NULL,
            hero_title_ar VARCHAR(255) NOT NULL,
            hero_subtitle_en TEXT,
            hero_subtitle_ar TEXT,
            about_en TEXT,
            about_ar TEXT,
            admissions_open BOOLEAN NOT NULL DEFAULT TRUE,
            sections_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            contact_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            seo_meta_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            is_published BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS media_assets (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            folder VARCHAR(60) NOT NULL DEFAULT 'general',
            original_filename VARCHAR(255) NOT NULL,
            public_url TEXT NOT NULL,
            mime_type VARCHAR(100) NOT NULL,
            size_bytes BIGINT NOT NULL DEFAULT 0,
            checksum_sha256 VARCHAR(64),
            uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_media_assets_folder
            ON media_assets (folder, created_at DESC);

        CREATE TABLE IF NOT EXISTS approval_requests (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE CASCADE,
            request_type VARCHAR(60) NOT NULL,
            target_table VARCHAR(100) NOT NULL,
            target_id UUID NOT NULL,
            payload_json JSONB NOT NULL,
            reason TEXT,
            status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
            requested_by UUID NOT NULL REFERENCES users(id),
            reviewed_by UUID REFERENCES users(id),
            reviewed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_approval_requests_status
            ON approval_requests (status, created_at DESC);

        CREATE TABLE IF NOT EXISTS audit_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            actor_user_id UUID,
            actor_ip INET,
            action VARCHAR(20) NOT NULL,
            entity_table VARCHAR(100) NOT NULL,
            entity_id UUID,
            old_values JSONB,
            new_values JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_audit_logs_entity
            ON audit_logs (entity_table, entity_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_audit_logs_actor
            ON audit_logs (actor_user_id, created_at DESC);

        CREATE OR REPLACE FUNCTION prevent_audit_log_modification()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only; UPDATE and DELETE operations are forbidden.';
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;
        CREATE TRIGGER trg_audit_logs_immutable
            BEFORE UPDATE OR DELETE ON audit_logs
            FOR EACH ROW
            EXECUTE FUNCTION prevent_audit_log_modification();

        CREATE OR REPLACE FUNCTION record_row_audit_event()
        RETURNS TRIGGER AS $$
        DECLARE
            v_actor UUID;
            v_entity_id UUID;
        BEGIN
            BEGIN
                v_actor := NULLIF(current_setting('app.current_user_id', TRUE), '')::UUID;
            EXCEPTION WHEN OTHERS THEN
                v_actor := NULL;
            END;

            IF TG_OP = 'DELETE' THEN
                v_entity_id := OLD.id;
                INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, old_values)
                VALUES (v_actor, 'DELETE', TG_TABLE_NAME, v_entity_id, to_jsonb(OLD));
                RETURN OLD;
            ELSIF TG_OP = 'UPDATE' THEN
                v_entity_id := NEW.id;
                INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, old_values, new_values)
                VALUES (v_actor, 'UPDATE', TG_TABLE_NAME, v_entity_id, to_jsonb(OLD), to_jsonb(NEW));
                RETURN NEW;
            ELSIF TG_OP = 'INSERT' THEN
                v_entity_id := NEW.id;
                INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, new_values)
                VALUES (v_actor, 'INSERT', TG_TABLE_NAME, v_entity_id, to_jsonb(NEW));
                RETURN NEW;
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_audit_student_invoices ON student_invoices;
        CREATE TRIGGER trg_audit_student_invoices
            AFTER INSERT OR UPDATE OR DELETE ON student_invoices
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_payment_receipts ON payment_receipts;
        CREATE TRIGGER trg_audit_payment_receipts
            AFTER INSERT OR UPDATE OR DELETE ON payment_receipts
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_journal_entries ON journal_entries;
        CREATE TRIGGER trg_audit_journal_entries
            AFTER INSERT OR UPDATE OR DELETE ON journal_entries
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        DROP TRIGGER IF EXISTS trg_audit_exam_results ON exam_results;
        CREATE TRIGGER trg_audit_exam_results
            AFTER INSERT OR UPDATE OR DELETE ON exam_results
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        INSERT INTO communication_templates (event_code, channel, subject_en, subject_ar, body_en, body_ar)
        VALUES
        (
            'ABSENCE_ALERT',
            'WHATSAPP',
            NULL,
            NULL,
            'Dear Parent, {{student_name}} was marked {{attendance_status}} today ({{date}}). Please contact the school administration if excused.',
            'ولي الأمر الفاضل، نود إشعاركم بأن الطالب/ة {{student_name}} تم تسجيله {{attendance_status}} اليوم ({{date}}). يرجى التواصل مع إدارة المدرسة في حال وجود عذر.'
        ),
        (
            'FEE_RECEIPT',
            'WHATSAPP',
            NULL,
            NULL,
            'Payment Received: Receipt #{{receipt_no}} for {{student_name}} — Amount: {{amount}} {{currency}}. Remaining Balance: {{balance}} {{currency}}.',
            'إيصال سداد: تم استلام مبلغ {{amount}} {{currency}} للطالب/ة {{student_name}} بموجب سند رقم {{receipt_no}}. المتبقي: {{balance}} {{currency}}.'
        ),
        (
            'FEE_REMINDER',
            'SMS',
            NULL,
            NULL,
            'Reminder: Tuition installment of {{amount}} {{currency}} for {{student_name}} is due on {{due_date}}.',
            'تذكير: قسط الرسوم الدراسية بمبلغ {{amount}} {{currency}} للطالب/ة {{student_name}} يستحق بتاريخ {{due_date}}.'
        ),
        (
            'EXAM_PUBLISHED',
            'EMAIL',
            'Term Report Card Published — {{student_name}}',
            'تم إصدار كشف الدرجات — {{student_name}}',
            'Dear Parent, the academic report card for {{student_name}} ({{term_name}}) is now available on the parent portal.',
            'ولي الأمر الفاضل، تم نشر كشف درجات الطالب/ة {{student_name}} للفصل ({{term_name}}) على بوابة أولياء الأمور.'
        )
        ON CONFLICT (event_code, channel) DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_exam_results ON exam_results;
        DROP TRIGGER IF EXISTS trg_audit_journal_entries ON journal_entries;
        DROP TRIGGER IF EXISTS trg_audit_payment_receipts ON payment_receipts;
        DROP TRIGGER IF EXISTS trg_audit_student_invoices ON student_invoices;
        DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;
        DROP FUNCTION IF EXISTS record_row_audit_event();
        DROP FUNCTION IF EXISTS prevent_audit_log_modification();

        DROP TABLE IF EXISTS audit_logs CASCADE;
        DROP TABLE IF EXISTS approval_requests CASCADE;
        DROP TABLE IF EXISTS media_assets CASCADE;
        DROP TABLE IF EXISTS school_landing_pages CASCADE;
        DROP TABLE IF EXISTS notification_outbox CASCADE;
        DROP TABLE IF EXISTS communication_templates CASCADE;
        DROP TABLE IF EXISTS communication_channels CASCADE;

        DROP TABLE IF EXISTS processed_sync_events CASCADE;
        DROP TABLE IF EXISTS outbox_sync_events CASCADE;

        DROP TABLE IF EXISTS inventory_transactions CASCADE;
        DROP TABLE IF EXISTS library_loans CASCADE;
        DROP TABLE IF EXISTS inventory_items CASCADE;

        DROP TABLE IF EXISTS transport_boarding_logs CASCADE;
        DROP TABLE IF EXISTS student_transport_assignments CASCADE;
        DROP TABLE IF EXISTS transport_routes CASCADE;

        DROP TABLE IF EXISTS payroll_items CASCADE;
        DROP TABLE IF EXISTS payroll_runs CASCADE;
        DROP TABLE IF EXISTS staff_leaves CASCADE;
        DROP TABLE IF EXISTS staff_attendance CASCADE;
        DROP TABLE IF EXISTS staff_profiles CASCADE;

        DROP TABLE IF EXISTS payment_receipts CASCADE;
        DROP TABLE IF EXISTS student_invoices CASCADE;
        DROP TABLE IF EXISTS scholarships_and_grants CASCADE;
        DROP TABLE IF EXISTS fee_installment_schedules CASCADE;
        DROP TABLE IF EXISTS fee_structures CASCADE;

        DROP TABLE IF EXISTS journal_lines CASCADE;
        DROP TABLE IF EXISTS journal_entries CASCADE;
        DROP TABLE IF EXISTS gl_accounts CASCADE;

        DROP TABLE IF EXISTS behavior_logs CASCADE;
        DROP TABLE IF EXISTS student_attendance CASCADE;

        DROP TABLE IF EXISTS lms_submissions CASCADE;
        DROP TABLE IF EXISTS lms_activities CASCADE;
        DROP TABLE IF EXISTS exam_results CASCADE;
        DROP TABLE IF EXISTS exams CASCADE;
        DROP TABLE IF EXISTS lesson_plans CASCADE;
        DROP TABLE IF EXISTS timetable_slots CASCADE;
        DROP TABLE IF EXISTS subjects_courses CASCADE;

        DROP TABLE IF EXISTS student_transfers CASCADE;
        DROP TABLE IF EXISTS student_enrollments CASCADE;
        DROP TABLE IF EXISTS student_guardians CASCADE;
        DROP TABLE IF EXISTS students CASCADE;
        DROP TABLE IF EXISTS admission_applications CASCADE;
        DROP TABLE IF EXISTS guardians CASCADE;
        DROP TABLE IF EXISTS sections CASCADE;
        DROP TABLE IF EXISTS programs_or_grades CASCADE;
        DROP TABLE IF EXISTS academic_terms CASCADE;
        DROP TABLE IF EXISTS academic_years CASCADE;

        DROP TABLE IF EXISTS user_role_assignments CASCADE;
        DROP TABLE IF EXISTS role_permissions CASCADE;
        DROP TABLE IF EXISTS roles CASCADE;
        DROP TABLE IF EXISTS users CASCADE;

        DROP TABLE IF EXISTS school_branding_settings CASCADE;
        DROP TABLE IF EXISTS campuses CASCADE;
        """
    )
