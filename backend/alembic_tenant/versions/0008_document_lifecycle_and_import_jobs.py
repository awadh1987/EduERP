"""Document Lifecycle State Machine, Batch Print Jobs, QR Verification & Bulk Import/Export Audit.

Revision ID: 0008_document_lifecycle_and_import_jobs
Revises: 0007_comms_webhooks_chat_media
Create Date: 2026-12-26 11:05:00.000000

Tables created in each tenant database:
  - document_records            (DRAFT -> REVIEW -> APPROVED -> SIGNED -> ISSUED -> ARCHIVED,
                                 stamp/signature overlays confined to /media/<tenant>/,
                                 HMAC-SHA256 verification_token & public QR URL,
                                 wired to immutable audit_logs trigger)
  - document_batch_print_jobs   (Batch WeasyPrint PDF/ZIP archive jobs with SHA-256 digests)
  - bulk_import_jobs            (XLSX/CSV/JSON multi-entity dry-run & atomic rollback commit log)
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0008_document_lifecycle_and_import_jobs"
down_revision: Union[str, None] = "0007_comms_webhooks_chat_media"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Document Lifecycle & Public QR Verification Registry
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS document_records (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            document_no VARCHAR(60) UNIQUE NOT NULL,
            doc_type VARCHAR(40) NOT NULL
                CHECK (doc_type IN (
                    'REPORT_CARD', 'TRANSCRIPT', 'ENROLLMENT_CERTIFICATE',
                    'FEE_RECEIPT', 'STAFF_CONTRACT', 'MINISTRY_RETURN', 'CUSTOM_LETTER'
                )),
            title_ar VARCHAR(255) NOT NULL,
            title_en VARCHAR(255) NOT NULL,
            subject_entity_type VARCHAR(40) NOT NULL DEFAULT 'STUDENT',
            subject_entity_id UUID,
            status VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
                CHECK (status IN ('DRAFT', 'REVIEW', 'APPROVED', 'SIGNED', 'ISSUED', 'ARCHIVED')),
            payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            stamp_overlay_url TEXT,
            signature_overlay_url TEXT,
            reviewed_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            reviewed_at TIMESTAMPTZ,
            approved_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            approved_at TIMESTAMPTZ,
            signed_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            signed_at TIMESTAMPTZ,
            issued_at TIMESTAMPTZ,
            archived_at TIMESTAMPTZ,
            pdf_media_url TEXT,
            pdf_sha256 VARCHAR(64),
            verification_token VARCHAR(128) UNIQUE NOT NULL,
            qr_payload_url TEXT,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_document_records_campus_status
            ON document_records (campus_id, status, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_document_records_token
            ON document_records (verification_token);

        DROP TRIGGER IF EXISTS trg_audit_document_records ON document_records;
        CREATE TRIGGER trg_audit_document_records
            AFTER INSERT OR UPDATE OR DELETE ON document_records
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 2. Batch WeasyPrint PDF / ZIP Print Jobs
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS document_batch_print_jobs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            doc_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            output_format VARCHAR(10) NOT NULL DEFAULT 'ZIP'
                CHECK (output_format IN ('PDF', 'ZIP')),
            archive_media_url TEXT,
            archive_sha256 VARCHAR(64),
            document_count INT NOT NULL DEFAULT 0 CHECK (document_count >= 0),
            status VARCHAR(20) NOT NULL DEFAULT 'COMPLETED'
                CHECK (status IN ('QUEUED', 'PROCESSING', 'COMPLETED', 'FAILED')),
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_doc_batch_print_campus_created
            ON document_batch_print_jobs (campus_id, created_at DESC);
        """
    )

    # ------------------------------------------------------------------
    # 3. Multi-Entity Bulk Import / Export Dry-Run & Atomic Rollback Log
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS bulk_import_jobs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            entity_type VARCHAR(24) NOT NULL
                CHECK (entity_type IN ('STUDENTS', 'GUARDIANS', 'GRADES', 'FEES', 'STAFF', 'TIMETABLES')),
            file_format VARCHAR(10) NOT NULL
                CHECK (file_format IN ('XLSX', 'CSV', 'JSON')),
            mode VARCHAR(12) NOT NULL DEFAULT 'DRY_RUN'
                CHECK (mode IN ('DRY_RUN', 'COMMIT')),
            total_rows INT NOT NULL DEFAULT 0 CHECK (total_rows >= 0),
            valid_rows INT NOT NULL DEFAULT 0 CHECK (valid_rows >= 0),
            error_rows INT NOT NULL DEFAULT 0 CHECK (error_rows >= 0),
            committed_rows INT NOT NULL DEFAULT 0 CHECK (committed_rows >= 0),
            errors_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            rolled_back BOOLEAN NOT NULL DEFAULT FALSE,
            status VARCHAR(20) NOT NULL DEFAULT 'VALIDATED'
                CHECK (status IN ('VALIDATED', 'COMMITTED', 'ROLLED_BACK', 'FAILED')),
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_bulk_import_jobs_entity_created
            ON bulk_import_jobs (entity_type, created_at DESC);
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_document_records ON document_records;")
    op.execute("DROP TABLE IF EXISTS bulk_import_jobs;")
    op.execute("DROP TABLE IF EXISTS document_batch_print_jobs;")
    op.execute("DROP TABLE IF EXISTS document_records;")
