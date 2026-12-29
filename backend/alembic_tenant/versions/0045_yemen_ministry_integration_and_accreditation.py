"""Phase P18: Yemeni Ministry of Education (MoE), Ministry of Higher Education
(MoHESR / YCIT-HE OAS) & CAQAY Accreditation Integration Hub + Sovereign Verification Gateway.

Revision ID: 0045_yemen_ministry_integration_and_accreditation
Revises: 0044_fixed_assets_custody_store_and_qr_maintenance
Create Date: 2026-12-29

Schema additions in each isolated tenant database (`tenant_{slug}`):
  1. `ministry_institution_profiles` — Regulatory profile, statistical institution code,
     license validity, governorate/directorate, CAQAY/accreditation status, transport mode,
     and Fernet-encrypted API credentials / HMAC secret.
  2. `ministry_program_quotas` — Per-academic-year specialization/grade seat quotas,
     scholarship seat allocation, minimum secondary GPA, allowed streams, and CAQAY/NARS flags.
  3. `ministry_student_records` — Official 4-part Arabic names, national/birth cert ID,
     secondary/basic seat no & PSN pin, OAS coordination no, admission channel, Grade 9/12
     candidate seat no, continuous assessment & Ministry exam scores, and attestation number.
  4. `ministry_sync_batches` & `ministry_sync_items` — Staging & reconciliation pipeline
     for inbound imports and outbound dispatches with SHA-256 payload hashes & retry logs.
  5. `ministry_api_clients` — Scoped machine-to-machine sovereign verification gateway clients
     with SHA-256 hashed API keys, encrypted HMAC secrets, and optional IP allowlists.
  6. Attach immutable `record_row_audit_event()` triggers to all 6 tables and backfill
     P18 RBAC permissions.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0045_yemen_ministry_integration_and_accreditation"
down_revision: Union[str, None] = "0044_fixed_assets_custody_store_and_qr_maintenance"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Ministry Institution Regulatory Profile
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS ministry_institution_profiles (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            ministry_authority          VARCHAR(32) NOT NULL DEFAULT 'MOE_YEMEN'
                                        CHECK (ministry_authority IN (
                                            'MOE_YEMEN',
                                            'MOHESR_YEMEN',
                                            'TEVT_YEMEN',
                                            'DUAL'
                                        )),
            statistical_institution_code VARCHAR(80),
            license_number              VARCHAR(100),
            license_issue_date          DATE,
            license_expiry_date         DATE,
            governorate_code            VARCHAR(32),
            governorate_name_ar         VARCHAR(120),
            governorate_name_en         VARCHAR(120),
            directorate_code            VARCHAR(32),
            directorate_name_ar         VARCHAR(160),
            directorate_name_en         VARCHAR(160),
            accreditation_status        VARCHAR(48) NOT NULL DEFAULT 'LICENSED'
                                        CHECK (accreditation_status IN (
                                            'LICENSED',
                                            'PROVISIONAL',
                                            'CAQAY_INSTITUTIONAL_ACCREDITED',
                                            'RENEWAL_PENDING'
                                        )),
            sync_transport_mode         VARCHAR(32) NOT NULL DEFAULT 'OFFICIAL_BATCH'
                                        CHECK (sync_transport_mode IN (
                                            'OFFICIAL_BATCH',
                                            'DIRECT_API',
                                            'HYBRID'
                                        )),
            api_base_url                TEXT,
            api_credentials_encrypted   TEXT,
            hmac_secret_encrypted       TEXT,
            enforce_ministry_seat_quota BOOLEAN NOT NULL DEFAULT TRUE,
            notes                       TEXT,
            updated_by_user_id          UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_ministry_inst_profiles_updated_by
            ON ministry_institution_profiles (updated_by_user_id);

        -- ------------------------------------------------------------------
        -- 2. Program / Grade Ministry Quotas & CAQAY Mapping
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS ministry_program_quotas (
            id                              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            academic_year_id                UUID NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            specialization_id               UUID REFERENCES university_specializations(id) ON DELETE CASCADE,
            program_grade_id                UUID REFERENCES programs_or_grades(id) ON DELETE CASCADE,
            ministry_program_code           VARCHAR(64) NOT NULL,
            approved_seat_capacity          INTEGER NOT NULL DEFAULT 0
                                            CHECK (approved_seat_capacity >= 0),
            ministry_scholarship_seats      INTEGER NOT NULL DEFAULT 0
                                            CHECK (ministry_scholarship_seats >= 0),
            min_high_school_average         NUMERIC(5, 2) NOT NULL DEFAULT 60.00
                                            CHECK (min_high_school_average >= 0 AND min_high_school_average <= 100),
            allowed_secondary_streams_json  JSONB NOT NULL DEFAULT '["SCIENTIFIC","LITERARY","TECHNICAL"]'::jsonb,
            caqay_accreditation_ref         VARCHAR(120),
            caqay_nars_mapped               BOOLEAN NOT NULL DEFAULT FALSE,
            notes                           TEXT,
            created_at                      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (specialization_id IS NOT NULL OR program_grade_id IS NOT NULL),
            CHECK (ministry_scholarship_seats <= approved_seat_capacity)
        );

        CREATE UNIQUE INDEX IF NOT EXISTS uq_ministry_quota_year_spec
            ON ministry_program_quotas (academic_year_id, specialization_id)
            WHERE specialization_id IS NOT NULL;
        CREATE UNIQUE INDEX IF NOT EXISTS uq_ministry_quota_year_grade
            ON ministry_program_quotas (academic_year_id, program_grade_id)
            WHERE program_grade_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_ministry_program_quotas_year
            ON ministry_program_quotas (academic_year_id);
        CREATE INDEX IF NOT EXISTS idx_ministry_program_quotas_spec
            ON ministry_program_quotas (specialization_id);
        CREATE INDEX IF NOT EXISTS idx_ministry_program_quotas_grade
            ON ministry_program_quotas (program_grade_id);
        CREATE INDEX IF NOT EXISTS idx_ministry_program_quotas_code
            ON ministry_program_quotas (ministry_program_code);

        -- ------------------------------------------------------------------
        -- 3. Student Official Ministry & OAS Registry
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS ministry_student_records (
            id                                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id                          UUID NOT NULL UNIQUE REFERENCES students(id) ON DELETE CASCADE,
            academic_year_id                    UUID REFERENCES academic_years(id) ON DELETE SET NULL,
            first_name_ar                       VARCHAR(100),
            father_name_ar                      VARCHAR(100),
            grandfather_name_ar                 VARCHAR(100),
            family_name_ar                      VARCHAR(100),
            title_surname_ar                    VARCHAR(100),
            national_id_or_birth_cert_no        VARCHAR(80),
            secondary_or_basic_seat_no          VARCHAR(64),
            secondary_psn_pin                   VARCHAR(64),
            secondary_graduation_year           INTEGER,
            secondary_stream                    VARCHAR(32),
            secondary_percentage                NUMERIC(5, 2)
                                                CHECK (secondary_percentage IS NULL OR (secondary_percentage >= 0 AND secondary_percentage <= 100)),
            oas_coordination_no                 VARCHAR(80),
            admission_channel                   VARCHAR(32) NOT NULL DEFAULT 'OAS_GENERAL'
                                                CHECK (admission_channel IN (
                                                    'OAS_GENERAL',
                                                    'MOHESR_SCHOLARSHIP',
                                                    'PARALLEL_PRIVATE',
                                                    'MOE_ZONING',
                                                    'TRANSFER_EQUIVALENCY'
                                                )),
            grade9_or_12_candidate_seat_no      VARCHAR(64),
            ministry_exam_grade_level           VARCHAR(16)
                                                CHECK (ministry_exam_grade_level IS NULL OR ministry_exam_grade_level IN ('GRADE_9', 'GRADE_12')),
            continuous_assessment_score         NUMERIC(6, 2)
                                                CHECK (continuous_assessment_score IS NULL OR (continuous_assessment_score >= 0 AND continuous_assessment_score <= 100)),
            ministry_final_exam_score           NUMERIC(6, 2)
                                                CHECK (ministry_final_exam_score IS NULL OR (ministry_final_exam_score >= 0 AND ministry_final_exam_score <= 100)),
            continuous_assessment_locked        BOOLEAN NOT NULL DEFAULT FALSE,
            ministry_graduation_attestation_no  VARCHAR(100),
            ministry_attested_at                TIMESTAMPTZ,
            metadata_json                       JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at                          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE UNIQUE INDEX IF NOT EXISTS uq_ministry_student_oas_no
            ON ministry_student_records (oas_coordination_no)
            WHERE oas_coordination_no IS NOT NULL;
        CREATE UNIQUE INDEX IF NOT EXISTS uq_ministry_student_attestation_no
            ON ministry_student_records (ministry_graduation_attestation_no)
            WHERE ministry_graduation_attestation_no IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_ministry_student_records_year
            ON ministry_student_records (academic_year_id);
        CREATE INDEX IF NOT EXISTS idx_ministry_student_records_sec_seat
            ON ministry_student_records (secondary_or_basic_seat_no);
        CREATE INDEX IF NOT EXISTS idx_ministry_student_records_exam_seat
            ON ministry_student_records (grade9_or_12_candidate_seat_no);
        CREATE INDEX IF NOT EXISTS idx_ministry_student_records_channel
            ON ministry_student_records (admission_channel);

        -- ------------------------------------------------------------------
        -- 4. Ministry Data-Exchange Batches & Staging Items
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS ministry_sync_batches (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            batch_code              VARCHAR(80) NOT NULL UNIQUE,
            direction               VARCHAR(24) NOT NULL
                                    CHECK (direction IN ('INBOUND_IMPORT', 'OUTBOUND_EXPORT')),
            exchange_type           VARCHAR(48) NOT NULL
                                    CHECK (exchange_type IN (
                                        'OAS_NOMINATION_INTAKE',
                                        'MOHESR_ENROLLED_ROSTER',
                                        'MOHESR_GRADUATION_ATTESTATION',
                                        'CAQAY_SELF_STUDY_PACK',
                                        'MOE_EXAM_CANDIDATES_G9_G12',
                                        'MOE_SEAT_NUMBERS_AND_RESULTS',
                                        'MOE_ANNUAL_CENSUS',
                                        'MOE_CIVIL_SERVICE_ATTENDANCE'
                                    )),
            status                  VARCHAR(32) NOT NULL DEFAULT 'DRAFT'
                                    CHECK (status IN (
                                        'DRAFT',
                                        'VALIDATED',
                                        'APPROVED_FOR_DISPATCH',
                                        'DISPATCHED_OR_IMPORTED',
                                        'RECONCILED',
                                        'FAILED'
                                    )),
            academic_year_id        UUID REFERENCES academic_years(id) ON DELETE SET NULL,
            transport_mode          VARCHAR(32) NOT NULL DEFAULT 'OFFICIAL_BATCH',
            source_filename         VARCHAR(255),
            payload_sha256          CHAR(64),
            total_records           INTEGER NOT NULL DEFAULT 0,
            valid_records           INTEGER NOT NULL DEFAULT 0,
            error_records           INTEGER NOT NULL DEFAULT 0,
            validation_report_json  JSONB NOT NULL DEFAULT '{}'::jsonb,
            summary_json            JSONB NOT NULL DEFAULT '{}'::jsonb,
            retry_count             INTEGER NOT NULL DEFAULT 0,
            last_error              TEXT,
            remote_response_json    JSONB,
            created_by_user_id      UUID REFERENCES users(id) ON DELETE SET NULL,
            approved_by_user_id     UUID REFERENCES users(id) ON DELETE SET NULL,
            dispatched_at           TIMESTAMPTZ,
            reconciled_at           TIMESTAMPTZ,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_ministry_sync_batches_year
            ON ministry_sync_batches (academic_year_id);
        CREATE INDEX IF NOT EXISTS idx_ministry_sync_batches_created_by
            ON ministry_sync_batches (created_by_user_id);
        CREATE INDEX IF NOT EXISTS idx_ministry_sync_batches_approved_by
            ON ministry_sync_batches (approved_by_user_id);
        CREATE INDEX IF NOT EXISTS idx_ministry_sync_batches_type_status
            ON ministry_sync_batches (exchange_type, status, created_at DESC);

        CREATE TABLE IF NOT EXISTS ministry_sync_items (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            batch_id        UUID NOT NULL REFERENCES ministry_sync_batches(id) ON DELETE CASCADE,
            row_index       INTEGER NOT NULL DEFAULT 0,
            student_id      UUID REFERENCES students(id) ON DELETE SET NULL,
            external_ref    VARCHAR(120),
            item_status     VARCHAR(24) NOT NULL DEFAULT 'PENDING'
                            CHECK (item_status IN (
                                'PENDING',
                                'VALID',
                                'ERROR',
                                'IMPORTED',
                                'EXPORTED',
                                'RECONCILED',
                                'SKIPPED'
                            )),
            payload_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
            errors_json     JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_ministry_sync_items_batch
            ON ministry_sync_items (batch_id);
        CREATE INDEX IF NOT EXISTS idx_ministry_sync_items_student
            ON ministry_sync_items (student_id);
        CREATE INDEX IF NOT EXISTS idx_ministry_sync_items_batch_status
            ON ministry_sync_items (batch_id, item_status);
        CREATE INDEX IF NOT EXISTS idx_ministry_sync_items_ext_ref
            ON ministry_sync_items (external_ref);

        -- ------------------------------------------------------------------
        -- 5. Scoped Sovereign Ministry Gateway API Clients
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS ministry_api_clients (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            client_name             VARCHAR(160) NOT NULL,
            authority_code          VARCHAR(32) NOT NULL DEFAULT 'MOHESR_YEMEN'
                                    CHECK (authority_code IN (
                                        'MOE_YEMEN',
                                        'MOHESR_YEMEN',
                                        'YCIT_HE_OAS',
                                        'CAQAY',
                                        'GOVERNORATE_OFFICE'
                                    )),
            api_key_prefix          VARCHAR(24) NOT NULL,
            api_key_sha256          CHAR(64) NOT NULL UNIQUE,
            hmac_secret_encrypted   TEXT NOT NULL,
            allowed_scopes_json     JSONB NOT NULL DEFAULT '["VERIFY_CREDENTIAL"]'::jsonb,
            ip_allowlist_json       JSONB NOT NULL DEFAULT '[]'::jsonb,
            is_active               BOOLEAN NOT NULL DEFAULT TRUE,
            last_used_at            TIMESTAMPTZ,
            created_by_user_id      UUID REFERENCES users(id) ON DELETE SET NULL,
            revoked_at              TIMESTAMPTZ,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_ministry_api_clients_created_by
            ON ministry_api_clients (created_by_user_id);
        CREATE INDEX IF NOT EXISTS idx_ministry_api_clients_active_auth
            ON ministry_api_clients (is_active, authority_code);

        -- ------------------------------------------------------------------
        -- 6. Attach Immutable Audit Triggers (`record_row_audit_event`)
        -- ------------------------------------------------------------------
        DO $$
        DECLARE
            tbl TEXT;
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                FOREACH tbl IN ARRAY ARRAY[
                    'ministry_institution_profiles',
                    'ministry_program_quotas',
                    'ministry_student_records',
                    'ministry_sync_batches',
                    'ministry_sync_items',
                    'ministry_api_clients'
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
        -- 7. Backfill Phase-P18 RBAC Permissions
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
                        ('SUPER_ADMIN', 'ministry.profile.read'),
                        ('SUPER_ADMIN', 'ministry.profile.manage'),
                        ('SUPER_ADMIN', 'ministry.quotas.manage'),
                        ('SUPER_ADMIN', 'ministry.batches.manage'),
                        ('SUPER_ADMIN', 'ministry.gateway.manage'),
                        ('SUPER_ADMIN', 'ministry.attestation.manage'),
                        ('SUPER_ADMIN', 'ministry.exams.manage'),
                        ('SUPER_ADMIN', 'ministry.census.export'),
                        ('SCHOOL_ADMIN', 'ministry.profile.read'),
                        ('SCHOOL_ADMIN', 'ministry.profile.manage'),
                        ('SCHOOL_ADMIN', 'ministry.quotas.manage'),
                        ('SCHOOL_ADMIN', 'ministry.batches.manage'),
                        ('SCHOOL_ADMIN', 'ministry.gateway.manage'),
                        ('SCHOOL_ADMIN', 'ministry.attestation.manage'),
                        ('SCHOOL_ADMIN', 'ministry.exams.manage'),
                        ('SCHOOL_ADMIN', 'ministry.census.export'),
                        ('PRINCIPAL', 'ministry.profile.read'),
                        ('PRINCIPAL', 'ministry.profile.manage'),
                        ('PRINCIPAL', 'ministry.quotas.manage'),
                        ('PRINCIPAL', 'ministry.batches.manage'),
                        ('PRINCIPAL', 'ministry.gateway.manage'),
                        ('PRINCIPAL', 'ministry.attestation.manage'),
                        ('PRINCIPAL', 'ministry.exams.manage'),
                        ('PRINCIPAL', 'ministry.census.export'),
                        ('ADMIN', 'ministry.profile.read'),
                        ('ADMIN', 'ministry.profile.manage'),
                        ('ADMIN', 'ministry.quotas.manage'),
                        ('ADMIN', 'ministry.batches.manage'),
                        ('ADMIN', 'ministry.gateway.manage'),
                        ('ADMIN', 'ministry.attestation.manage'),
                        ('ADMIN', 'ministry.exams.manage'),
                        ('ADMIN', 'ministry.census.export'),
                        ('OWNER', 'ministry.profile.read'),
                        ('OWNER', 'ministry.profile.manage'),
                        ('OWNER', 'ministry.quotas.manage'),
                        ('OWNER', 'ministry.batches.manage'),
                        ('OWNER', 'ministry.gateway.manage'),
                        ('OWNER', 'ministry.attestation.manage'),
                        ('OWNER', 'ministry.exams.manage'),
                        ('OWNER', 'ministry.census.export'),
                        ('REGISTRAR', 'ministry.profile.read'),
                        ('REGISTRAR', 'ministry.quotas.manage'),
                        ('REGISTRAR', 'ministry.batches.manage'),
                        ('REGISTRAR', 'ministry.attestation.manage'),
                        ('REGISTRAR', 'ministry.exams.manage'),
                        ('REGISTRAR', 'ministry.census.export'),
                        ('ACADEMIC_COORDINATOR', 'ministry.profile.read'),
                        ('ACADEMIC_COORDINATOR', 'ministry.quotas.manage'),
                        ('ACADEMIC_COORDINATOR', 'ministry.exams.manage'),
                        ('ACADEMIC_COORDINATOR', 'ministry.census.export'),
                        ('HR_MANAGER', 'ministry.profile.read'),
                        ('HR_MANAGER', 'ministry.census.export')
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
        DROP TRIGGER IF EXISTS trg_audit_ministry_api_clients ON ministry_api_clients;
        DROP TRIGGER IF EXISTS trg_audit_ministry_sync_items ON ministry_sync_items;
        DROP TRIGGER IF EXISTS trg_audit_ministry_sync_batches ON ministry_sync_batches;
        DROP TRIGGER IF EXISTS trg_audit_ministry_student_records ON ministry_student_records;
        DROP TRIGGER IF EXISTS trg_audit_ministry_program_quotas ON ministry_program_quotas;
        DROP TRIGGER IF EXISTS trg_audit_ministry_institution_profiles ON ministry_institution_profiles;

        DROP TABLE IF EXISTS ministry_api_clients;
        DROP TABLE IF EXISTS ministry_sync_items;
        DROP TABLE IF EXISTS ministry_sync_batches;
        DROP TABLE IF EXISTS ministry_student_records;
        DROP TABLE IF EXISTS ministry_program_quotas;
        DROP TABLE IF EXISTS ministry_institution_profiles;
        """
    )
