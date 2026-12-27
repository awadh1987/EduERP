"""Student & Teacher/Staff 360° Profiles, Personal Photos & Official Dossiers (Phase E7.2).

Revision ID: 0013_student_teacher_dossiers
Revises: 0012_user_profiles_and_security
Create Date: 2026-12-26 14:00:00.000000

Extends each isolated tenant database:
  1. students: adds photo_url, nationality, blood_group, emergency_contact_json, address.
  2. student_documents: standard cumulative dossier records (Birth Certificate, National ID/Passport,
     Previous Transcript, Immunization/Medical Record, Transfer Certificate, Custody/Guardian Proof)
     with verification_status (PENDING/VERIFIED/REJECTED), expires_at, verified_by, and append-only audit trigger.
  3. staff_profiles: adds photo_url, qualifications_json, specializations_json, max_weekly_periods,
     emergency_contact_json, plus ensures employee_code, contract_type, civil_service_grade, hire_date.
  4. staff_documents: standard HR personnel dossier records (National ID/Passport, Academic Degrees,
     Teaching License, Signed Employment Contract, Background/Medical Clearance) with expiry flags
     and append-only audit trigger.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0013_student_teacher_dossiers"
down_revision: Union[str, None] = "0012_user_profiles_and_security"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Extend students with 360° Profile & Personal Photo Columns
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE students
            ADD COLUMN IF NOT EXISTS photo_url TEXT,
            ADD COLUMN IF NOT EXISTS nationality VARCHAR(80),
            ADD COLUMN IF NOT EXISTS blood_group VARCHAR(10),
            ADD COLUMN IF NOT EXISTS emergency_contact_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS address TEXT;
        """
    )

    # ------------------------------------------------------------------
    # 2. Student Official Cumulative Dossier (`student_documents`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS student_documents (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            document_type VARCHAR(50) NOT NULL CHECK (
                document_type IN (
                    'BIRTH_CERTIFICATE',
                    'NATIONAL_ID_PASSPORT',
                    'PREVIOUS_TRANSCRIPT',
                    'IMMUNIZATION_MEDICAL',
                    'TRANSFER_CERTIFICATE',
                    'CUSTODY_GUARDIAN_PROOF',
                    'OTHER'
                )
            ),
            title_en VARCHAR(180) NOT NULL,
            title_ar VARCHAR(180) NOT NULL,
            file_url TEXT NOT NULL,
            file_mime_type VARCHAR(80) NOT NULL DEFAULT 'application/pdf',
            file_size_bytes BIGINT NOT NULL DEFAULT 0 CHECK (file_size_bytes >= 0),
            sha256_hash CHAR(64),
            verification_status VARCHAR(20) NOT NULL DEFAULT 'PENDING' CHECK (
                verification_status IN ('PENDING', 'VERIFIED', 'REJECTED')
            ),
            rejection_reason TEXT,
            issued_at DATE,
            expires_at DATE,
            uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            verified_by UUID REFERENCES users(id) ON DELETE SET NULL,
            verified_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_student_documents_student_type
            ON student_documents (student_id, document_type, created_at DESC);

        CREATE INDEX IF NOT EXISTS idx_student_documents_expiry
            ON student_documents (expires_at)
            WHERE expires_at IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 3. Extend staff_profiles with 360° Personnel & Load Columns
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE staff_profiles
            ADD COLUMN IF NOT EXISTS photo_url TEXT,
            ADD COLUMN IF NOT EXISTS employee_code VARCHAR(40),
            ADD COLUMN IF NOT EXISTS qualifications_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN IF NOT EXISTS specializations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN IF NOT EXISTS max_weekly_periods INTEGER NOT NULL DEFAULT 24,
            ADD COLUMN IF NOT EXISTS contract_type VARCHAR(30) NOT NULL DEFAULT 'FULL_TIME',
            ADD COLUMN IF NOT EXISTS civil_service_grade VARCHAR(30),
            ADD COLUMN IF NOT EXISTS hire_date DATE,
            ADD COLUMN IF NOT EXISTS emergency_contact_json JSONB NOT NULL DEFAULT '{}'::jsonb;
        """
    )

    # ------------------------------------------------------------------
    # 4. Staff Official Personnel Dossier (`staff_documents`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staff_documents (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            staff_id UUID NOT NULL REFERENCES staff_profiles(id) ON DELETE CASCADE,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            document_type VARCHAR(50) NOT NULL CHECK (
                document_type IN (
                    'NATIONAL_ID_PASSPORT',
                    'ACADEMIC_DEGREE',
                    'TEACHING_LICENSE',
                    'EMPLOYMENT_CONTRACT',
                    'BACKGROUND_MEDICAL_CLEARANCE',
                    'OTHER'
                )
            ),
            title_en VARCHAR(180) NOT NULL,
            title_ar VARCHAR(180) NOT NULL,
            file_url TEXT NOT NULL,
            file_mime_type VARCHAR(80) NOT NULL DEFAULT 'application/pdf',
            file_size_bytes BIGINT NOT NULL DEFAULT 0 CHECK (file_size_bytes >= 0),
            sha256_hash CHAR(64),
            verification_status VARCHAR(20) NOT NULL DEFAULT 'PENDING' CHECK (
                verification_status IN ('PENDING', 'VERIFIED', 'REJECTED')
            ),
            rejection_reason TEXT,
            issued_at DATE,
            expires_at DATE,
            uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            verified_by UUID REFERENCES users(id) ON DELETE SET NULL,
            verified_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_staff_documents_staff_type
            ON staff_documents (staff_id, document_type, created_at DESC);

        CREATE INDEX IF NOT EXISTS idx_staff_documents_expiry
            ON staff_documents (expires_at)
            WHERE expires_at IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 5. Append-Only Audit Triggers on `student_documents` & `staff_documents`
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                DROP TRIGGER IF EXISTS trg_audit_student_documents ON student_documents;
                CREATE TRIGGER trg_audit_student_documents
                    AFTER INSERT OR UPDATE OR DELETE ON student_documents
                    FOR EACH ROW
                    EXECUTE FUNCTION record_row_audit_event();

                DROP TRIGGER IF EXISTS trg_audit_staff_documents ON staff_documents;
                CREATE TRIGGER trg_audit_staff_documents
                    AFTER INSERT OR UPDATE OR DELETE ON staff_documents
                    FOR EACH ROW
                    EXECUTE FUNCTION record_row_audit_event();
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_staff_documents ON staff_documents;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_student_documents ON student_documents;")
    op.execute("DROP TABLE IF EXISTS staff_documents CASCADE;")
    op.execute("DROP TABLE IF EXISTS student_documents CASCADE;")
    op.execute(
        """
        ALTER TABLE staff_profiles
            DROP COLUMN IF EXISTS emergency_contact_json,
            DROP COLUMN IF EXISTS max_weekly_periods,
            DROP COLUMN IF EXISTS specializations_json,
            DROP COLUMN IF EXISTS qualifications_json,
            DROP COLUMN IF EXISTS photo_url;
        """
    )
    op.execute(
        """
        ALTER TABLE students
            DROP COLUMN IF EXISTS address,
            DROP COLUMN IF EXISTS emergency_contact_json,
            DROP COLUMN IF EXISTS blood_group,
            DROP COLUMN IF EXISTS nationality,
            DROP COLUMN IF EXISTS photo_url;
        """
    )
