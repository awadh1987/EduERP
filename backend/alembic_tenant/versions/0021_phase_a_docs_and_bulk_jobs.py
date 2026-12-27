"""Phase A: Enterprise Document Branding, QR Verification Registry & Smart Bulk Import Jobs.

Revision ID: 0021_phase_a_docs_and_bulk_jobs
Revises: 0020_phase3_cost_centers_and_core_accounting
Create Date: 2026-12-27

Schema additions / upgrades in each tenant database:
  1. `bulk_import_jobs` (upgraded from 0008):
     Adds `module_key`, `file_name`, `academic_year_id`, `created_count`, `updated_count`,
     `preview_payload` (JSONB), `error_report_path`, `completed_at`, extends format/status
     checks (`ZIP`, `PREVIEWED`, `PROCESSING`, `COMPLETED`, `FAILED`, `ROLLED_BACK`), and
     attaches the immutable row-audit trigger.
  2. `tenant_document_branding`:
     Stores per-tenant / per-campus print & PDF branding metadata: official stamp URL,
     Principal & Accountant signature URLs and bilingual titles, official footer notes (AR/EN),
     ministry/license number, watermark toggle & text, and paper size (`A4`/`LETTER`),
     wired to `record_row_audit_event()`.
  3. `document_verifications`:
     Cryptographic QR verification ledger for all rendered official PDFs (`token`, `doc_type`,
     `entity_id`, `campus_id`, `section_id`, `title`, `issued_to`, `issued_at`, `sha256_hash`,
     `metadata_json`, `is_revoked`), wired to `record_row_audit_event()`.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0021_phase_a_docs_and_bulk_jobs"
down_revision: Union[str, None] = "0020_phase3_cost_centers_and_core_accounting"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Upgrade `bulk_import_jobs` (backwards-compatible with 0008)
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE bulk_import_jobs
            ALTER COLUMN entity_type DROP NOT NULL;

        ALTER TABLE bulk_import_jobs
            ADD COLUMN IF NOT EXISTS module_key VARCHAR(64),
            ADD COLUMN IF NOT EXISTS file_name VARCHAR(255),
            ADD COLUMN IF NOT EXISTS academic_year_id UUID REFERENCES academic_years(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS created_count INT NOT NULL DEFAULT 0,
            ADD COLUMN IF NOT EXISTS updated_count INT NOT NULL DEFAULT 0,
            ADD COLUMN IF NOT EXISTS preview_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS error_report_path TEXT,
            ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;

        UPDATE bulk_import_jobs
        SET module_key = LOWER(entity_type)
        WHERE module_key IS NULL AND entity_type IS NOT NULL;

        ALTER TABLE bulk_import_jobs
            DROP CONSTRAINT IF EXISTS bulk_import_jobs_entity_type_check,
            DROP CONSTRAINT IF EXISTS bulk_import_jobs_file_format_check,
            DROP CONSTRAINT IF EXISTS bulk_import_jobs_status_check,
            DROP CONSTRAINT IF EXISTS bulk_import_jobs_created_count_check,
            DROP CONSTRAINT IF EXISTS bulk_import_jobs_updated_count_check;

        ALTER TABLE bulk_import_jobs
            ADD CONSTRAINT bulk_import_jobs_file_format_check
                CHECK (file_format IN ('XLSX', 'CSV', 'JSON', 'ZIP')),
            ADD CONSTRAINT bulk_import_jobs_status_check
                CHECK (status IN (
                    'PREVIEWED', 'PROCESSING', 'COMPLETED', 'FAILED', 'ROLLED_BACK',
                    'VALIDATED', 'COMMITTED'
                )),
            ADD CONSTRAINT bulk_import_jobs_created_count_check
                CHECK (created_count >= 0),
            ADD CONSTRAINT bulk_import_jobs_updated_count_check
                CHECK (updated_count >= 0);

        CREATE INDEX IF NOT EXISTS idx_bulk_import_jobs_module_created
            ON bulk_import_jobs (module_key, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_bulk_import_jobs_campus_status
            ON bulk_import_jobs (campus_id, status, created_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_bulk_import_jobs ON bulk_import_jobs;
        CREATE TRIGGER trg_audit_bulk_import_jobs
            AFTER INSERT OR UPDATE OR DELETE ON bulk_import_jobs
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 2. Tenant Document & Print Branding Settings (`tenant_document_branding`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_document_branding (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID UNIQUE REFERENCES campuses(id) ON DELETE CASCADE,
            official_stamp_url TEXT,
            principal_signature_url TEXT,
            principal_title_en VARCHAR(160) NOT NULL DEFAULT 'School Principal',
            principal_title_ar VARCHAR(160) NOT NULL DEFAULT 'مدير المدرسة',
            accountant_signature_url TEXT,
            accountant_title_en VARCHAR(160) NOT NULL DEFAULT 'Chief Accountant',
            accountant_title_ar VARCHAR(160) NOT NULL DEFAULT 'المحاسب المالي',
            footer_note_en TEXT,
            footer_note_ar TEXT,
            license_ministry_no VARCHAR(120),
            watermark_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            watermark_text_en VARCHAR(120),
            watermark_text_ar VARCHAR(120),
            paper_size VARCHAR(10) NOT NULL DEFAULT 'A4'
                CHECK (paper_size IN ('A4', 'LETTER')),
            updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        -- Ensure singleton global row (campus_id IS NULL) is unique
        CREATE UNIQUE INDEX IF NOT EXISTS uq_tenant_document_branding_global
            ON tenant_document_branding ((campus_id IS NULL))
            WHERE campus_id IS NULL;

        -- Backfill a global row from existing school_branding_settings if present
        INSERT INTO tenant_document_branding (
            campus_id,
            official_stamp_url,
            principal_signature_url,
            footer_note_en,
            footer_note_ar
        )
        SELECT
            NULL,
            s.official_stamp_url,
            s.principal_signature_url,
            s.report_footer_en,
            s.report_footer_ar
        FROM school_branding_settings s
        WHERE s.campus_id IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM tenant_document_branding d WHERE d.campus_id IS NULL
          )
        LIMIT 1;

        DROP TRIGGER IF EXISTS trg_audit_tenant_document_branding ON tenant_document_branding;
        CREATE TRIGGER trg_audit_tenant_document_branding
            AFTER INSERT OR UPDATE OR DELETE ON tenant_document_branding
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 3. Cryptographic Document Verification Registry (`document_verifications`)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS document_verifications (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            token VARCHAR(128) UNIQUE NOT NULL,
            doc_type VARCHAR(60) NOT NULL,
            entity_id UUID,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            section_id UUID REFERENCES sections(id) ON DELETE SET NULL,
            title VARCHAR(255) NOT NULL,
            title_ar VARCHAR(255),
            issued_to VARCHAR(255),
            issued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            sha256_hash VARCHAR(64) NOT NULL,
            metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            is_revoked BOOLEAN NOT NULL DEFAULT FALSE,
            revoked_at TIMESTAMPTZ,
            revoked_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL
        );

        CREATE INDEX IF NOT EXISTS idx_document_verifications_token
            ON document_verifications (token);
        CREATE INDEX IF NOT EXISTS idx_document_verifications_type_entity
            ON document_verifications (doc_type, entity_id);
        CREATE INDEX IF NOT EXISTS idx_document_verifications_campus_issued
            ON document_verifications (campus_id, issued_at DESC);

        DROP TRIGGER IF EXISTS trg_audit_document_verifications ON document_verifications;
        CREATE TRIGGER trg_audit_document_verifications
            AFTER INSERT OR UPDATE OR DELETE ON document_verifications
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_document_verifications ON document_verifications;
        DROP TABLE IF EXISTS document_verifications CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_tenant_document_branding ON tenant_document_branding;
        DROP TABLE IF EXISTS tenant_document_branding CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_bulk_import_jobs ON bulk_import_jobs;
        DROP INDEX IF EXISTS idx_bulk_import_jobs_module_created;
        DROP INDEX IF EXISTS idx_bulk_import_jobs_campus_status;
        ALTER TABLE bulk_import_jobs
            DROP COLUMN IF EXISTS completed_at,
            DROP COLUMN IF EXISTS error_report_path,
            DROP COLUMN IF EXISTS preview_payload,
            DROP COLUMN IF EXISTS updated_count,
            DROP COLUMN IF EXISTS created_count,
            DROP COLUMN IF EXISTS academic_year_id,
            DROP COLUMN IF EXISTS file_name,
            DROP COLUMN IF EXISTS module_key;
        """
    )
