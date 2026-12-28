"""Platform Refinement Phase P12: E2E Digital Multi-Department Clearance Engine & Official Document Release Gate.

Revision ID: 0041_digital_clearance_and_document_release
Revises: 0040_timetabling_and_exam_seating
Create Date: 2026-12-28

Schema additions in each isolated tenant database (`tenant_{slug}`):
  1. `clearance_workflow_stations` — Sector-adaptive clearance departments/stations
     (Library, Labs/Custody, Transport/Dorms, Campus Security ID, Finance GL, Academic Registrar)
     with live auto-probe hooks (`FINANCE_BALANCE`, `LIBRARY_LOANS`, `SECURITY_PASSES`).
  2. `student_clearance_requests` — Student clearance lifecycle (`GRADUATION`, `TRANSFER_OUT`,
     `WITHDRAWAL`, `TERM_COMPLETION`, `CERTIFICATE_RELEASE`) with finance snapshot and
     security-pass revocation tracking.
  3. `student_clearance_signoffs` — Per-station sign-off ledger with live hold details,
     assessed hold amount, audited waiver overrides, and actor/timestamp immutability.
  4. `official_released_documents` — Hard-gated registry of released official transcripts,
     graduation certificates, transfer certificates, clearance forms, and training diplomas
     with cryptographic HMAC-SHA256 QR verification metadata and revocation support.
  5. Attach immutable `record_row_audit_event()` triggers and backfill RBAC permissions
     (`clearance.request`, `clearance.signoff`, `clearance.override`, `registrar.documents.release`).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0041_digital_clearance_and_document_release"
down_revision: Union[str, None] = "0040_timetabling_and_exam_seating"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Clearance Workflow Stations (`clearance_workflow_stations`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS clearance_workflow_stations (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            station_code            VARCHAR(48) NOT NULL UNIQUE,
            name_ar                 VARCHAR(200) NOT NULL,
            name_en                 VARCHAR(200) NOT NULL,
            responsible_org_unit_id UUID REFERENCES org_units(id) ON DELETE SET NULL,
            required_role_code      VARCHAR(64),
            auto_probe_type         VARCHAR(32) NOT NULL DEFAULT 'NONE'
                                    CHECK (auto_probe_type IN (
                                        'NONE',
                                        'FINANCE_BALANCE',
                                        'LIBRARY_LOANS',
                                        'SECURITY_PASSES'
                                    )),
            applies_to_types        JSONB NOT NULL DEFAULT '["GRADUATION","TRANSFER_OUT","WITHDRAWAL","TERM_COMPLETION","CERTIFICATE_RELEASE"]'::jsonb
                                    CHECK (jsonb_typeof(applies_to_types) = 'array'),
            sort_order              INTEGER NOT NULL DEFAULT 10,
            is_mandatory            BOOLEAN NOT NULL DEFAULT TRUE,
            is_active               BOOLEAN NOT NULL DEFAULT TRUE,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_clearance_workflow_stations_active_sort
            ON clearance_workflow_stations (is_active, sort_order, station_code);

        -- ------------------------------------------------------------------
        -- 2. Student Clearance Requests (`student_clearance_requests`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS student_clearance_requests (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            request_number          VARCHAR(64) NOT NULL UNIQUE,
            student_id              UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            clearance_type          VARCHAR(32) NOT NULL
                                    CHECK (clearance_type IN (
                                        'GRADUATION',
                                        'TRANSFER_OUT',
                                        'WITHDRAWAL',
                                        'TERM_COMPLETION',
                                        'CERTIFICATE_RELEASE'
                                    )),
            target_destination      VARCHAR(255),
            reason_notes            TEXT,
            status                  VARCHAR(32) NOT NULL DEFAULT 'PENDING_STATIONS'
                                    CHECK (status IN (
                                        'PENDING_STATIONS',
                                        'ON_HOLD',
                                        'APPROVED_COMPLETED',
                                        'CANCELLED'
                                    )),
            finance_snapshot_due    NUMERIC(14, 2) NOT NULL DEFAULT 0,
            security_passes_revoked BOOLEAN NOT NULL DEFAULT FALSE,
            requested_by_user_id    UUID REFERENCES users(id) ON DELETE SET NULL,
            completed_at            TIMESTAMPTZ,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_student_clearance_requests_student_status
            ON student_clearance_requests (student_id, status, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_student_clearance_requests_status_type
            ON student_clearance_requests (status, clearance_type, created_at DESC);

        -- ------------------------------------------------------------------
        -- 3. Student Clearance Sign-Off Steps (`student_clearance_signoffs`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS student_clearance_signoffs (
            id                        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            clearance_request_id      UUID NOT NULL REFERENCES student_clearance_requests(id) ON DELETE CASCADE,
            station_id                UUID NOT NULL REFERENCES clearance_workflow_stations(id) ON DELETE RESTRICT,
            station_code              VARCHAR(48) NOT NULL,
            decision                  VARCHAR(32) NOT NULL DEFAULT 'PENDING'
                                      CHECK (decision IN (
                                          'PENDING',
                                          'CLEARED',
                                          'HOLD_ACTIVE',
                                          'WAIVED_OVERRIDE'
                                      )),
            auto_detected_hold_detail TEXT,
            hold_amount               NUMERIC(14, 2) NOT NULL DEFAULT 0,
            officer_notes             TEXT,
            decided_by_user_id        UUID REFERENCES users(id) ON DELETE SET NULL,
            decided_at                TIMESTAMPTZ,
            created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (clearance_request_id, station_id)
        );

        CREATE INDEX IF NOT EXISTS idx_student_clearance_signoffs_request
            ON student_clearance_signoffs (clearance_request_id, decision);
        CREATE INDEX IF NOT EXISTS idx_student_clearance_signoffs_station_decision
            ON student_clearance_signoffs (station_code, decision, updated_at DESC);

        -- ------------------------------------------------------------------
        -- 4. Official Released Documents Registry (`official_released_documents`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS official_released_documents (
            id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            certificate_serial   VARCHAR(96) NOT NULL UNIQUE,
            student_id           UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            clearance_request_id UUID NOT NULL REFERENCES student_clearance_requests(id) ON DELETE RESTRICT,
            document_type        VARCHAR(40) NOT NULL
                                 CHECK (document_type IN (
                                     'OFFICIAL_TRANSCRIPT',
                                     'GRADUATION_CERTIFICATE',
                                     'TRANSFER_CERTIFICATE',
                                     'CLEARANCE_CERTIFICATE',
                                     'TRAINING_DIPLOMA'
                                 )),
            title_ar             VARCHAR(240) NOT NULL,
            title_en             VARCHAR(240) NOT NULL,
            hmac_signature_hint  VARCHAR(64),
            status               VARCHAR(24) NOT NULL DEFAULT 'VALID'
                                 CHECK (status IN ('VALID', 'REVOKED')),
            issued_by_user_id    UUID REFERENCES users(id) ON DELETE SET NULL,
            issued_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            revoked_reason       TEXT,
            metadata_json        JSONB NOT NULL DEFAULT '{}'::jsonb
                                 CHECK (jsonb_typeof(metadata_json) = 'object'),
            created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_official_released_docs_student_type
            ON official_released_documents (student_id, document_type, status, issued_at DESC);
        CREATE INDEX IF NOT EXISTS idx_official_released_docs_clearance
            ON official_released_documents (clearance_request_id, status);

        -- ------------------------------------------------------------------
        -- 5. Attach Immutable Audit Triggers (`record_row_audit_event`)
        -- ------------------------------------------------------------------
        DO $$
        DECLARE
            tbl TEXT;
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                FOREACH tbl IN ARRAY ARRAY[
                    'clearance_workflow_stations',
                    'student_clearance_requests',
                    'student_clearance_signoffs',
                    'official_released_documents'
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
        -- 6. Backfill RBAC Permissions (`clearance.*`, `registrar.documents.release`)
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
                        ('SUPER_ADMIN', 'clearance.request'),
                        ('SUPER_ADMIN', 'clearance.signoff'),
                        ('SUPER_ADMIN', 'clearance.override'),
                        ('SUPER_ADMIN', 'registrar.documents.release'),
                        ('SCHOOL_ADMIN', 'clearance.request'),
                        ('SCHOOL_ADMIN', 'clearance.signoff'),
                        ('SCHOOL_ADMIN', 'clearance.override'),
                        ('SCHOOL_ADMIN', 'registrar.documents.release'),
                        ('PRINCIPAL', 'clearance.request'),
                        ('PRINCIPAL', 'clearance.signoff'),
                        ('PRINCIPAL', 'clearance.override'),
                        ('PRINCIPAL', 'registrar.documents.release'),
                        ('ADMIN', 'clearance.request'),
                        ('ADMIN', 'clearance.signoff'),
                        ('ADMIN', 'clearance.override'),
                        ('ADMIN', 'registrar.documents.release'),
                        ('OWNER', 'clearance.request'),
                        ('OWNER', 'clearance.signoff'),
                        ('OWNER', 'clearance.override'),
                        ('OWNER', 'registrar.documents.release'),
                        ('REGISTRAR', 'clearance.request'),
                        ('REGISTRAR', 'clearance.signoff'),
                        ('REGISTRAR', 'registrar.documents.release'),
                        ('FINANCE_MANAGER', 'clearance.signoff'),
                        ('FINANCE_MANAGER', 'clearance.override'),
                        ('ACCOUNTANT', 'clearance.signoff'),
                        ('LIBRARIAN_STORE', 'clearance.signoff'),
                        ('LIBRARIAN', 'clearance.signoff'),
                        ('TRANSPORT_MANAGER', 'clearance.signoff'),
                        ('ACADEMIC_COORDINATOR', 'clearance.signoff'),
                        ('STUDENT', 'clearance.request'),
                        ('PARENT', 'clearance.request')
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
        DROP TRIGGER IF EXISTS trg_audit_official_released_documents ON official_released_documents;
        DROP TRIGGER IF EXISTS trg_audit_student_clearance_signoffs ON student_clearance_signoffs;
        DROP TRIGGER IF EXISTS trg_audit_student_clearance_requests ON student_clearance_requests;
        DROP TRIGGER IF EXISTS trg_audit_clearance_workflow_stations ON clearance_workflow_stations;

        DROP TABLE IF EXISTS official_released_documents;
        DROP TABLE IF EXISTS student_clearance_signoffs;
        DROP TABLE IF EXISTS student_clearance_requests;
        DROP TABLE IF EXISTS clearance_workflow_stations;
        """
    )
