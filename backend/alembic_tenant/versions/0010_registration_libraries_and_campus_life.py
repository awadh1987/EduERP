"""Enhanced Registration, Multi-Scope Libraries & Extended Campus-Life Modules (Phase E4).

Revision ID: 0010_registration_libraries_and_campus_life
Revises: 0009_curricula_and_remote_exams
Create Date: 2026-12-26 12:15:00.000000

Tables & Extensions in each tenant database:
  1. Enhanced Registration:
     - admission_applications extensions (status_tracking_token, medical_allergies_json,
       transport_stop_code, linked_sibling_student_id, waitlist_position,
       interview_scheduled_at, seat_deposit_amount, seat_deposit_status)
     - admission_waitlist_entries
     - bulk_import_jobs.entity_type -> adds MINISTRY_INTAKE
     - document_records.doc_type    -> adds ALUMNI_TRANSCRIPT, QA_EVIDENCE_PACK

  2. Multi-Scope Libraries (Tenant, Campus, Grade & Digital E-Library):
     - library_collections, library_items, library_copies, library_reservations, library_fines
     - Immutable row-audit trigger on library_fines

  3. Extended Campus-Life & Operational Modules (Toggleable via enabled_modules):
     - teacher_substitutions (Smart Timetable & HR leave integration)
     - student_health_profiles, clinic_visits, counseling_safeguarding_cases (strict ABAC + audit trigger)
     - student_wallets, canteen_pos_transactions (Double-Entry GL liability + allergy block + audit triggers)
     - hostel_allocations, campus_events_ptc, alumni_transcript_requests, qa_accreditation_packs
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0010_registration_libraries_and_campus_life"
down_revision: Union[str, None] = "0009_curricula_and_remote_exams"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Enhanced Registration Extensions & Waitlist
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE admission_applications
            ADD COLUMN IF NOT EXISTS status_tracking_token VARCHAR(80) UNIQUE,
            ADD COLUMN IF NOT EXISTS medical_allergies_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS transport_stop_code VARCHAR(60),
            ADD COLUMN IF NOT EXISTS linked_sibling_student_id UUID REFERENCES students(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS waitlist_position INT,
            ADD COLUMN IF NOT EXISTS interview_scheduled_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS seat_deposit_amount NUMERIC(14, 2) NOT NULL DEFAULT 0,
            ADD COLUMN IF NOT EXISTS seat_deposit_status VARCHAR(24) NOT NULL DEFAULT 'NOT_REQUIRED';

        CREATE TABLE IF NOT EXISTS admission_waitlist_entries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            application_id UUID NOT NULL UNIQUE REFERENCES admission_applications(id) ON DELETE CASCADE,
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            program_grade_id UUID NOT NULL REFERENCES programs_or_grades(id) ON DELETE CASCADE,
            priority_rank INT NOT NULL CHECK (priority_rank >= 1),
            sibling_priority BOOLEAN NOT NULL DEFAULT FALSE,
            status VARCHAR(24) NOT NULL DEFAULT 'WAITING'
                CHECK (status IN ('WAITING', 'OFFERED', 'PROMOTED', 'EXPIRED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.table_constraints
                WHERE table_name = 'document_records'
                  AND constraint_name = 'document_records_doc_type_check'
            ) THEN
                ALTER TABLE document_records DROP CONSTRAINT document_records_doc_type_check;
            END IF;

            ALTER TABLE document_records
                ADD CONSTRAINT document_records_doc_type_check
                CHECK (doc_type IN (
                    'REPORT_CARD', 'TRANSCRIPT', 'ENROLLMENT_CERTIFICATE',
                    'FEE_RECEIPT', 'STAFF_CONTRACT', 'MINISTRY_RETURN',
                    'EXAM_ADMISSION_PERMIT', 'ALUMNI_TRANSCRIPT', 'QA_EVIDENCE_PACK'
                ));

            IF EXISTS (
                SELECT 1 FROM information_schema.table_constraints
                WHERE table_name = 'bulk_import_jobs'
                  AND constraint_name = 'bulk_import_jobs_entity_type_check'
            ) THEN
                ALTER TABLE bulk_import_jobs DROP CONSTRAINT bulk_import_jobs_entity_type_check;
            END IF;

            ALTER TABLE bulk_import_jobs
                ADD CONSTRAINT bulk_import_jobs_entity_type_check
                CHECK (entity_type IN (
                    'STUDENTS', 'GUARDIANS', 'GRADES', 'FEES', 'STAFF',
                    'TIMETABLES', 'EXAM_ROSTER', 'MINISTRY_INTAKE'
                ));
        END $$;
        """
    )

    # ------------------------------------------------------------------
    # 2. Multi-Scope Libraries (Tenant, Campus, Grade & Digital E-Library)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS library_collections (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(40) UNIQUE NOT NULL,
            scope_type VARCHAR(20) NOT NULL
                CHECK (scope_type IN ('TENANT', 'CAMPUS', 'GRADE', 'DIGITAL')),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            grade_code VARCHAR(24),
            name_ar VARCHAR(180) NOT NULL,
            name_en VARCHAR(180) NOT NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS library_items (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            collection_id UUID NOT NULL REFERENCES library_collections(id) ON DELETE CASCADE,
            ddc_code VARCHAR(32) NOT NULL,
            marc_record_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            isbn VARCHAR(32),
            title_ar VARCHAR(255) NOT NULL,
            title_en VARCHAR(255) NOT NULL,
            author_name VARCHAR(180) NOT NULL,
            media_type VARCHAR(20) NOT NULL DEFAULT 'PRINT'
                CHECK (media_type IN ('PRINT', 'EBOOK_PDF', 'EPUB', 'AUDIO', 'VIDEO')),
            digital_asset_url VARCHAR(500),
            linked_curriculum_code VARCHAR(40),
            linked_exam_code VARCHAR(40),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS library_copies (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id UUID NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
            barcode VARCHAR(64) UNIQUE NOT NULL,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            shelf_location VARCHAR(80),
            copy_status VARCHAR(20) NOT NULL DEFAULT 'AVAILABLE'
                CHECK (copy_status IN ('AVAILABLE', 'LOANED', 'RESERVED', 'LOST', 'DAMAGED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS library_reservations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id UUID NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            queue_position INT NOT NULL DEFAULT 1,
            status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('ACTIVE', 'FULFILLED', 'CANCELLED', 'EXPIRED')),
            expires_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS library_fines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            loan_id UUID,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            amount NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
            currency_code VARCHAR(8) NOT NULL DEFAULT 'YER',
            debit_gl_code VARCHAR(20) NOT NULL DEFAULT '1200',
            credit_gl_code VARCHAR(20) NOT NULL DEFAULT '4150',
            invoice_id UUID,
            journal_entry_id UUID,
            status VARCHAR(20) NOT NULL DEFAULT 'POSTED'
                CHECK (status IN ('POSTED', 'WAIVED', 'PAID')),
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    # ------------------------------------------------------------------
    # 3. Extended Campus-Life & Operational Modules
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS teacher_substitutions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            timetable_slot_id UUID,
            absent_teacher_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            substitute_teacher_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            leave_request_id UUID,
            sub_date DATE NOT NULL,
            period_no INT NOT NULL CHECK (period_no BETWEEN 1 AND 12),
            status VARCHAR(20) NOT NULL DEFAULT 'ASSIGNED'
                CHECK (status IN ('ASSIGNED', 'ACCEPTED', 'COMPLETED', 'CANCELLED')),
            notified_outbox_id UUID,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT ck_sub_not_same_teacher CHECK (absent_teacher_id <> substitute_teacher_id)
        );

        CREATE TABLE IF NOT EXISTS student_health_profiles (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL UNIQUE REFERENCES students(id) ON DELETE CASCADE,
            blood_group VARCHAR(8),
            allergies_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            immunizations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            chronic_conditions_ar TEXT,
            chronic_conditions_en TEXT,
            emergency_contact_phone VARCHAR(50),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS clinic_visits (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            visit_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            complaint TEXT NOT NULL,
            action_taken TEXT NOT NULL,
            parent_alert_sent BOOLEAN NOT NULL DEFAULT FALSE,
            recorded_by UUID REFERENCES users(id) ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS counseling_safeguarding_cases (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            case_type VARCHAR(24) NOT NULL
                CHECK (case_type IN ('COUNSELING', 'SAFEGUARDING', 'IEP_ACCOMMODATION')),
            confidentiality_level VARCHAR(32) NOT NULL DEFAULT 'RESTRICTED_COUNSELOR'
                CHECK (confidentiality_level IN ('RESTRICTED_COUNSELOR', 'SAFEGUARDING_LEAD_ONLY')),
            iep_extra_exam_minutes INT NOT NULL DEFAULT 0 CHECK (iep_extra_exam_minutes BETWEEN 0 AND 240),
            encrypted_notes_ciphertext TEXT NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'OPEN'
                CHECK (status IN ('OPEN', 'MONITORING', 'CLOSED')),
            created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS student_wallets (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL UNIQUE REFERENCES students(id) ON DELETE CASCADE,
            currency_code VARCHAR(8) NOT NULL DEFAULT 'YER',
            balance_amount NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (balance_amount >= 0),
            daily_spend_cap NUMERIC(14, 2) NOT NULL DEFAULT 5000 CHECK (daily_spend_cap >= 0),
            liability_gl_code VARCHAR(20) NOT NULL DEFAULT '2150',
            rfid_badge_uid VARCHAR(64) UNIQUE,
            is_frozen BOOLEAN NOT NULL DEFAULT FALSE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS canteen_pos_transactions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            wallet_id UUID NOT NULL REFERENCES student_wallets(id) ON DELETE RESTRICT,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
            tx_type VARCHAR(16) NOT NULL CHECK (tx_type IN ('TOPUP', 'PURCHASE', 'REFUND')),
            amount NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
            items_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            allergen_check_passed BOOLEAN NOT NULL DEFAULT TRUE,
            journal_entry_id UUID,
            idempotency_key VARCHAR(64) UNIQUE NOT NULL,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS hostel_allocations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            building_name VARCHAR(80) NOT NULL,
            room_no VARCHAR(30) NOT NULL,
            bed_no VARCHAR(20) NOT NULL,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            gender_scope VARCHAR(16) NOT NULL CHECK (gender_scope IN ('MALE', 'FEMALE')),
            status VARCHAR(20) NOT NULL DEFAULT 'OCCUPIED'
                CHECK (status IN ('OCCUPIED', 'RESERVED', 'VACATED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (campus_id, building_name, room_no, bed_no)
        );

        CREATE TABLE IF NOT EXISTS campus_events_ptc (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
            event_type VARCHAR(32) NOT NULL
                CHECK (event_type IN ('SCHOOL_EVENT', 'PARENT_TEACHER_CONFERENCE')),
            title_ar VARCHAR(200) NOT NULL,
            title_en VARCHAR(200) NOT NULL,
            starts_at TIMESTAMPTZ NOT NULL,
            ends_at TIMESTAMPTZ NOT NULL,
            jitsi_room_url VARCHAR(500),
            max_slots INT NOT NULL DEFAULT 30,
            status VARCHAR(20) NOT NULL DEFAULT 'SCHEDULED'
                CHECK (status IN ('SCHEDULED', 'OPEN', 'COMPLETED', 'CANCELLED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS alumni_transcript_requests (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            graduation_year VARCHAR(12) NOT NULL,
            request_type VARCHAR(32) NOT NULL DEFAULT 'OFFICIAL_TRANSCRIPT',
            document_record_id UUID,
            verification_token VARCHAR(120),
            status VARCHAR(24) NOT NULL DEFAULT 'REQUESTED'
                CHECK (status IN ('REQUESTED', 'APPROVED', 'ISSUED', 'DELIVERED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS qa_accreditation_packs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            framework_code VARCHAR(40) NOT NULL,
            title_ar VARCHAR(200) NOT NULL,
            title_en VARCHAR(200) NOT NULL,
            evidence_urls_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            compliance_score_pct NUMERIC(5, 2) NOT NULL DEFAULT 0,
            document_record_id UUID,
            status VARCHAR(24) NOT NULL DEFAULT 'DRAFT'
                CHECK (status IN ('DRAFT', 'UNDER_REVIEW', 'VERIFIED', 'PUBLISHED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )

    # ------------------------------------------------------------------
    # 4. Append-Only Audit Triggers (Wallet/POS, Counseling, Library Fines)
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event') THEN
                DROP TRIGGER IF EXISTS trg_audit_library_fines ON library_fines;
                CREATE TRIGGER trg_audit_library_fines
                    AFTER INSERT OR UPDATE OR DELETE ON library_fines
                    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

                DROP TRIGGER IF EXISTS trg_audit_counseling_safeguarding_cases ON counseling_safeguarding_cases;
                CREATE TRIGGER trg_audit_counseling_safeguarding_cases
                    AFTER INSERT OR UPDATE OR DELETE ON counseling_safeguarding_cases
                    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

                DROP TRIGGER IF EXISTS trg_audit_student_wallets ON student_wallets;
                CREATE TRIGGER trg_audit_student_wallets
                    AFTER INSERT OR UPDATE OR DELETE ON student_wallets
                    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

                DROP TRIGGER IF EXISTS trg_audit_canteen_pos_transactions ON canteen_pos_transactions;
                CREATE TRIGGER trg_audit_canteen_pos_transactions
                    AFTER INSERT OR UPDATE OR DELETE ON canteen_pos_transactions
                    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_canteen_pos_transactions ON canteen_pos_transactions;
        DROP TRIGGER IF EXISTS trg_audit_student_wallets ON student_wallets;
        DROP TRIGGER IF EXISTS trg_audit_counseling_safeguarding_cases ON counseling_safeguarding_cases;
        DROP TRIGGER IF EXISTS trg_audit_library_fines ON library_fines;

        DROP TABLE IF EXISTS qa_accreditation_packs;
        DROP TABLE IF EXISTS alumni_transcript_requests;
        DROP TABLE IF EXISTS campus_events_ptc;
        DROP TABLE IF EXISTS hostel_allocations;
        DROP TABLE IF EXISTS canteen_pos_transactions;
        DROP TABLE IF EXISTS student_wallets;
        DROP TABLE IF EXISTS counseling_safeguarding_cases;
        DROP TABLE IF EXISTS clinic_visits;
        DROP TABLE IF EXISTS student_health_profiles;
        DROP TABLE IF EXISTS teacher_substitutions;
        DROP TABLE IF EXISTS library_fines;
        DROP TABLE IF EXISTS library_reservations;
        DROP TABLE IF EXISTS library_copies;
        DROP TABLE IF EXISTS library_items;
        DROP TABLE IF EXISTS library_collections;
        DROP TABLE IF EXISTS admission_waitlist_entries;
        """
    )
