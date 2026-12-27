"""Phase C: Enterprise Document Management System (DMS / Vault) & Requirement Checklists.

Revision ID: 0022_phase_c_document_vault
Revises: 0021_phase_a_docs_and_bulk_jobs
Create Date: 2026-12-27

Schema additions in each tenant database:
  1. `vault_documents`:
     Multi-file versioned document repository scoped by campus, academic year, grade, section,
     and owner (`STUDENT`, `STAFF`, `GUARDIAN`, `SECTION`, `CAMPUS`, `FINANCE_VOUCHER`,
     `ADMISSION`, `GENERAL`), with SHA-256 content hashes, approval workflow (`PENDING`,
     `APPROVED`, `REJECTED` + `rejection_reason`), expiry tracking (`expires_at`), visibility
     controls (`ADMIN_ONLY`, `STAFF`, `STUDENT_PARENT`, `PUBLIC_VERIFIED`), and immutable
     `record_row_audit_event()` trigger.
  2. `document_requirement_checklists`:
     Configurable required-document checklists per role (`STUDENT`, `ADMISSION`, `STAFF`)
     and optional grade/stage, seeded with sensible bilingual defaults and wired to
     `record_row_audit_event()`.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0022_phase_c_document_vault"
down_revision: Union[str, None] = "0021_phase_a_docs_and_bulk_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. `vault_documents` — Scoped, Versioned, Audited Document Vault
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vault_documents (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            academic_year_id UUID REFERENCES academic_years(id) ON DELETE SET NULL,
            grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            section_id UUID REFERENCES sections(id) ON DELETE SET NULL,
            owner_type VARCHAR(30) NOT NULL
                CHECK (owner_type IN (
                    'STUDENT', 'STAFF', 'GUARDIAN', 'SECTION',
                    'CAMPUS', 'FINANCE_VOUCHER', 'ADMISSION', 'GENERAL'
                )),
            owner_id UUID,
            category VARCHAR(30) NOT NULL
                CHECK (category IN (
                    'ID_PASSPORT', 'BIRTH_CERT', 'TRANSCRIPT', 'MEDICAL',
                    'CONTRACT', 'BANK_SLIP', 'CERTIFICATE', 'CURRICULUM',
                    'POLICY', 'OTHER'
                )),
            title VARCHAR(255) NOT NULL,
            original_filename VARCHAR(255) NOT NULL,
            storage_path TEXT NOT NULL,
            mime_type VARCHAR(128) NOT NULL,
            size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
            sha256_hash VARCHAR(64) NOT NULL,
            version_no INT NOT NULL DEFAULT 1 CHECK (version_no >= 1),
            parent_doc_id UUID REFERENCES vault_documents(id) ON DELETE SET NULL,
            approval_status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
                CHECK (approval_status IN ('PENDING', 'APPROVED', 'REJECTED')),
            rejection_reason TEXT,
            expires_at TIMESTAMPTZ,
            visibility VARCHAR(24) NOT NULL DEFAULT 'ADMIN_ONLY'
                CHECK (visibility IN (
                    'ADMIN_ONLY', 'STAFF', 'STUDENT_PARENT', 'PUBLIC_VERIFIED'
                )),
            uploaded_by UUID REFERENCES users(id) ON DELETE SET NULL,
            approved_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_vault_documents_owner
            ON vault_documents (owner_type, owner_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_vault_documents_scope
            ON vault_documents (campus_id, grade_id, section_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_vault_documents_category_status
            ON vault_documents (category, approval_status);
        CREATE INDEX IF NOT EXISTS idx_vault_documents_expires_at
            ON vault_documents (expires_at)
            WHERE expires_at IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_vault_documents_parent
            ON vault_documents (parent_doc_id)
            WHERE parent_doc_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_vault_documents_sha256
            ON vault_documents (sha256_hash);

        DROP TRIGGER IF EXISTS trg_audit_vault_documents ON vault_documents;
        CREATE TRIGGER trg_audit_vault_documents
            AFTER INSERT OR UPDATE OR DELETE ON vault_documents
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 2. `document_requirement_checklists` — Mandatory & Optional Checklists
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS document_requirement_checklists (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            target_role VARCHAR(20) NOT NULL
                CHECK (target_role IN ('STUDENT', 'ADMISSION', 'STAFF')),
            stage_or_grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            category VARCHAR(30) NOT NULL
                CHECK (category IN (
                    'ID_PASSPORT', 'BIRTH_CERT', 'TRANSCRIPT', 'MEDICAL',
                    'CONTRACT', 'BANK_SLIP', 'CERTIFICATE', 'CURRICULUM',
                    'POLICY', 'OTHER'
                )),
            title_en VARCHAR(200) NOT NULL,
            title_ar VARCHAR(200) NOT NULL,
            is_mandatory BOOLEAN NOT NULL DEFAULT TRUE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE UNIQUE INDEX IF NOT EXISTS uq_doc_checklists_role_grade_cat_title
            ON document_requirement_checklists (
                target_role,
                COALESCE(stage_or_grade_id, '00000000-0000-0000-0000-000000000000'::uuid),
                category,
                title_en
            );

        CREATE INDEX IF NOT EXISTS idx_doc_checklists_role_active
            ON document_requirement_checklists (target_role, is_active);

        DROP TRIGGER IF EXISTS trg_audit_document_requirement_checklists ON document_requirement_checklists;
        CREATE TRIGGER trg_audit_document_requirement_checklists
            AFTER INSERT OR UPDATE OR DELETE ON document_requirement_checklists
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- Seed sensible default checklists idempotently
        INSERT INTO document_requirement_checklists (
            target_role, stage_or_grade_id, category, title_en, title_ar, is_mandatory, is_active
        )
        SELECT v.target_role, NULL, v.category, v.title_en, v.title_ar, v.is_mandatory, TRUE
        FROM (VALUES
            ('STUDENT',   'BIRTH_CERT',  'Birth Certificate',                       'شهادة الميلاد',                           TRUE),
            ('STUDENT',   'ID_PASSPORT', 'Student National ID / Passport',          'الهوية الوطنية أو جواز السفر للطالب',      TRUE),
            ('STUDENT',   'OTHER',       'Personal Passport Photo',                 'صورة شخصية حديثة',                        TRUE),
            ('STUDENT',   'MEDICAL',     'Medical Fitness & Vaccination Record',    'البطاقة الصحية وسجل التطعيم',             FALSE),
            ('ADMISSION', 'BIRTH_CERT',  'Applicant Birth Certificate',             'شهادة ميلاد المتقدم',                     TRUE),
            ('ADMISSION', 'TRANSCRIPT',  'Previous School Transcript / Transfer',   'الشهادة المدرسية السابقة / وثيقة الانتقال', TRUE),
            ('STAFF',     'ID_PASSPORT', 'National ID / Passport Copy',             'صورة البطاقة الشخصية / جواز السفر',       TRUE),
            ('STAFF',     'CERTIFICATE', 'Academic Degree & Qualification',         'المؤهل العلمي والشهادات الأكاديمية',      TRUE),
            ('STAFF',     'CONTRACT',    'Signed Employment Contract',              'عقد العمل الموقع',                        TRUE)
        ) AS v(target_role, category, title_en, title_ar, is_mandatory)
        WHERE NOT EXISTS (
            SELECT 1
            FROM document_requirement_checklists existing
            WHERE existing.target_role = v.target_role
              AND existing.stage_or_grade_id IS NULL
              AND existing.category = v.category
              AND existing.title_en = v.title_en
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_document_requirement_checklists ON document_requirement_checklists;
        DROP TABLE IF EXISTS document_requirement_checklists CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_vault_documents ON vault_documents;
        DROP TABLE IF EXISTS vault_documents CASCADE;
        """
    )
