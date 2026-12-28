"""Platform Refinement Phase P13: Student Transport & Bus Boarding, Barcode Library Lending,
University Dormitory & Room Allocation, and Campus Clinic / Allergy & Incident Alerts.

Revision ID: 0042_transport_library_dorms_and_clinic
Revises: 0041_digital_clearance_and_document_release
Create Date: 2026-12-28

Schema additions in each isolated tenant database (`tenant_{slug}`):
  1. Transport & Bus Boarding:
     - Enhance `transport_routes` with `driver_name`, `driver_phone`, `capacity`, `monthly_fee`,
       and timestamps (preserving existing `seat_capacity` and `campus_id` compatibility).
     - Create `transport_assignments` (student-to-route stops, direction_scope, balance_due, status).
     - Enhance `transport_boarding_logs` with `BOARD`/`ALIGHT` directions, `stop_name`,
       idempotent `client_event_uuid` UNIQUE, `scanned_by_user_id`, and `scanned_at`.
  2. Barcode Library Lending (Wired to Phase-P12 `LIBRARY_LOANS` Clearance Probe):
     - Create `library_barcodes` (item_id FK nullable, barcode UNIQUE, title_ar/en, call_number, status).
     - Create `library_circulation_loans` (barcode_id, student_id, idempotent event UUIDs,
       due_at, returned_at, fine_amount, fine_paid, status).
  3. University Dormitories & Room Allocation:
     - Create `dorm_rooms` (building_id FK nullable, room_code UNIQUE, gender_policy,
       bed_capacity, occupied_beds, term_fee, status).
     - Create `dorm_allocations` (dorm_room_id, student_id, bed_label, key_issued, key_returned,
       fee_due, fee_paid, status, allocated_at, checked_out_at).
  4. Campus Clinic, Allergies & Incident Alerts:
     - Enhance `student_health_profiles` with `blood_type`, `allergies_summary`,
       `severe_allergy_flag`, `chronic_conditions`, `emergency_notes`, `created_at`.
     - Create `clinic_encounters` (student_id, encounter_type, chief_complaint,
       treatment_notes, referral_required, parent_notified, recorded_by_user_id, recorded_at).
  5. Attach immutable `record_row_audit_event()` triggers, ensure `NURSE_DOCTOR` role exists,
     and backfill RBAC permissions (`transport.manage`, `library.circulation.manage`,
     `dorms.manage`, `clinic.view`, `clinic.manage`).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0042_transport_library_dorms_and_clinic"
down_revision: Union[str, None] = "0041_digital_clearance_and_document_release"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Transport Routes, Assignments & Idempotent Bus Boarding Logs
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS transport_routes (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id       UUID REFERENCES campuses(id) ON DELETE SET NULL,
            route_code      VARCHAR(48) NOT NULL UNIQUE,
            name_en         VARCHAR(150) NOT NULL,
            name_ar         VARCHAR(150) NOT NULL,
            vehicle_plate   VARCHAR(48),
            seat_capacity   INTEGER NOT NULL DEFAULT 30 CHECK (seat_capacity > 0),
            driver_user_id  UUID REFERENCES users(id) ON DELETE SET NULL,
            stops_json      JSONB NOT NULL DEFAULT '[]'::jsonb,
            is_active       BOOLEAN NOT NULL DEFAULT TRUE
        );

        ALTER TABLE transport_routes ALTER COLUMN campus_id DROP NOT NULL;
        ALTER TABLE transport_routes ADD COLUMN IF NOT EXISTS driver_name VARCHAR(150);
        ALTER TABLE transport_routes ADD COLUMN IF NOT EXISTS driver_phone VARCHAR(50);
        ALTER TABLE transport_routes ADD COLUMN IF NOT EXISTS capacity INTEGER NOT NULL DEFAULT 30;
        ALTER TABLE transport_routes ADD COLUMN IF NOT EXISTS monthly_fee NUMERIC(12, 2) NOT NULL DEFAULT 0;
        ALTER TABLE transport_routes ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
        ALTER TABLE transport_routes ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        UPDATE transport_routes
        SET capacity = GREATEST(COALESCE(seat_capacity, capacity, 30), 1)
        WHERE capacity IS NULL OR capacity <= 0 OR capacity <> seat_capacity;

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_transport_routes_capacity_positive'
            ) THEN
                ALTER TABLE transport_routes
                    ADD CONSTRAINT chk_transport_routes_capacity_positive CHECK (capacity > 0);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'chk_transport_routes_monthly_fee_nonneg'
            ) THEN
                ALTER TABLE transport_routes
                    ADD CONSTRAINT chk_transport_routes_monthly_fee_nonneg CHECK (monthly_fee >= 0);
            END IF;
        END $$;

        CREATE TABLE IF NOT EXISTS transport_assignments (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            route_id        UUID NOT NULL REFERENCES transport_routes(id) ON DELETE CASCADE,
            student_id      UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            pickup_stop     VARCHAR(160),
            dropoff_stop    VARCHAR(160),
            direction_scope VARCHAR(24) NOT NULL DEFAULT 'BOTH'
                            CHECK (direction_scope IN (
                                'BOTH',
                                'MORNING_ONLY',
                                'AFTERNOON_ONLY',
                                'PICKUP_ONLY',
                                'DROPOFF_ONLY'
                            )),
            balance_due     NUMERIC(12, 2) NOT NULL DEFAULT 0 CHECK (balance_due >= 0),
            status          VARCHAR(24) NOT NULL DEFAULT 'ACTIVE'
                            CHECK (status IN ('ACTIVE', 'PAUSED', 'ENDED')),
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (route_id, student_id)
        );

        CREATE INDEX IF NOT EXISTS idx_transport_assignments_route_status
            ON transport_assignments (route_id, status);
        CREATE INDEX IF NOT EXISTS idx_transport_assignments_student_status
            ON transport_assignments (student_id, status);

        CREATE TABLE IF NOT EXISTS transport_boarding_logs (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id          UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            route_id            UUID NOT NULL REFERENCES transport_routes(id) ON DELETE CASCADE,
            direction           VARCHAR(20) NOT NULL,
            scan_method         VARCHAR(20) NOT NULL DEFAULT 'QR_SCAN',
            latitude            NUMERIC(9, 6),
            longitude           NUMERIC(9, 6),
            boarded_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            recorded_by         UUID REFERENCES users(id) ON DELETE SET NULL
        );

        ALTER TABLE transport_boarding_logs DROP CONSTRAINT IF EXISTS transport_boarding_logs_direction_check;
        ALTER TABLE transport_boarding_logs
            ADD CONSTRAINT transport_boarding_logs_direction_check
            CHECK (direction IN ('PICKUP', 'DROPOFF', 'BOARD', 'ALIGHT'));

        ALTER TABLE transport_boarding_logs ADD COLUMN IF NOT EXISTS stop_name VARCHAR(160);
        ALTER TABLE transport_boarding_logs ADD COLUMN IF NOT EXISTS client_event_uuid VARCHAR(128);
        ALTER TABLE transport_boarding_logs ADD COLUMN IF NOT EXISTS scanned_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL;
        ALTER TABLE transport_boarding_logs ADD COLUMN IF NOT EXISTS scanned_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'uq_transport_boarding_logs_client_event_uuid'
            ) THEN
                ALTER TABLE transport_boarding_logs
                    ADD CONSTRAINT uq_transport_boarding_logs_client_event_uuid UNIQUE (client_event_uuid);
            END IF;
        END $$;

        CREATE INDEX IF NOT EXISTS idx_transport_boarding_logs_route_scanned
            ON transport_boarding_logs (route_id, scanned_at DESC);
        CREATE INDEX IF NOT EXISTS idx_transport_boarding_logs_student_scanned
            ON transport_boarding_logs (student_id, scanned_at DESC);

        -- ------------------------------------------------------------------
        -- 2. Barcode Library Registry & Circulation Loans
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS library_barcodes (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id         UUID REFERENCES library_items(id) ON DELETE SET NULL,
            barcode         VARCHAR(96) NOT NULL UNIQUE,
            title_ar        VARCHAR(240) NOT NULL,
            title_en        VARCHAR(240) NOT NULL,
            call_number     VARCHAR(80),
            status          VARCHAR(24) NOT NULL DEFAULT 'AVAILABLE'
                            CHECK (status IN ('AVAILABLE', 'CHECKED_OUT', 'LOST', 'DAMAGED')),
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_library_barcodes_status
            ON library_barcodes (status, barcode);

        CREATE TABLE IF NOT EXISTS library_circulation_loans (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            barcode_id              UUID NOT NULL REFERENCES library_barcodes(id) ON DELETE RESTRICT,
            student_id              UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            client_event_uuid       VARCHAR(128) UNIQUE,
            return_event_uuid       VARCHAR(128) UNIQUE,
            checked_out_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            due_at                  TIMESTAMPTZ NOT NULL,
            returned_at             TIMESTAMPTZ,
            fine_amount             NUMERIC(12, 2) NOT NULL DEFAULT 0 CHECK (fine_amount >= 0),
            fine_paid               BOOLEAN NOT NULL DEFAULT FALSE,
            status                  VARCHAR(24) NOT NULL DEFAULT 'ACTIVE'
                                    CHECK (status IN ('ACTIVE', 'RETURNED', 'OVERDUE', 'LOST')),
            notes                   TEXT,
            checked_out_by_user_id  UUID REFERENCES users(id) ON DELETE SET NULL,
            returned_by_user_id     UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_library_circulation_loans_student_status
            ON library_circulation_loans (student_id, status, checked_out_at DESC);
        CREATE INDEX IF NOT EXISTS idx_library_circulation_loans_barcode_status
            ON library_circulation_loans (barcode_id, status);

        -- ------------------------------------------------------------------
        -- 3. University Dormitory Rooms & Student Allocations
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS dorm_rooms (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            building_id     UUID REFERENCES facility_buildings(id) ON DELETE SET NULL,
            room_code       VARCHAR(64) NOT NULL UNIQUE,
            name_ar         VARCHAR(160),
            name_en         VARCHAR(160),
            gender_policy   VARCHAR(24) NOT NULL DEFAULT 'MALE_ONLY'
                            CHECK (gender_policy IN ('MALE_ONLY', 'FEMALE_ONLY', 'COED')),
            bed_capacity    INTEGER NOT NULL DEFAULT 2 CHECK (bed_capacity > 0),
            occupied_beds   INTEGER NOT NULL DEFAULT 0 CHECK (occupied_beds >= 0),
            term_fee        NUMERIC(12, 2) NOT NULL DEFAULT 0 CHECK (term_fee >= 0),
            status          VARCHAR(24) NOT NULL DEFAULT 'OPEN'
                            CHECK (status IN ('OPEN', 'FULL', 'MAINTENANCE')),
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_dorm_rooms_status_gender
            ON dorm_rooms (status, gender_policy, room_code);

        CREATE TABLE IF NOT EXISTS dorm_allocations (
            id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            dorm_room_id    UUID NOT NULL REFERENCES dorm_rooms(id) ON DELETE RESTRICT,
            student_id      UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            bed_label       VARCHAR(48) NOT NULL,
            key_issued      BOOLEAN NOT NULL DEFAULT TRUE,
            key_returned    BOOLEAN NOT NULL DEFAULT FALSE,
            fee_due         NUMERIC(12, 2) NOT NULL DEFAULT 0 CHECK (fee_due >= 0),
            fee_paid        BOOLEAN NOT NULL DEFAULT FALSE,
            status          VARCHAR(24) NOT NULL DEFAULT 'ACTIVE'
                            CHECK (status IN ('ACTIVE', 'CHECKED_OUT')),
            allocated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            checked_out_at  TIMESTAMPTZ,
            notes           TEXT,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_dorm_allocations_room_status
            ON dorm_allocations (dorm_room_id, status);
        CREATE INDEX IF NOT EXISTS idx_dorm_allocations_student_status
            ON dorm_allocations (student_id, status);
        CREATE UNIQUE INDEX IF NOT EXISTS uq_dorm_allocations_active_student
            ON dorm_allocations (student_id)
            WHERE status = 'ACTIVE';
        CREATE UNIQUE INDEX IF NOT EXISTS uq_dorm_allocations_active_room_bed
            ON dorm_allocations (dorm_room_id, bed_label)
            WHERE status = 'ACTIVE';

        -- ------------------------------------------------------------------
        -- 4. Campus Clinic Health Profiles & Encounters (RBAC-Gated PHI)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS student_health_profiles (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id              UUID NOT NULL UNIQUE REFERENCES students(id) ON DELETE CASCADE,
            blood_group             VARCHAR(8),
            allergies_json          JSONB NOT NULL DEFAULT '[]'::jsonb,
            immunizations_json      JSONB NOT NULL DEFAULT '[]'::jsonb,
            chronic_conditions_ar   TEXT,
            chronic_conditions_en   TEXT,
            emergency_contact_phone VARCHAR(50),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        ALTER TABLE student_health_profiles ADD COLUMN IF NOT EXISTS blood_type VARCHAR(16);
        ALTER TABLE student_health_profiles ADD COLUMN IF NOT EXISTS allergies_summary TEXT;
        ALTER TABLE student_health_profiles ADD COLUMN IF NOT EXISTS severe_allergy_flag BOOLEAN NOT NULL DEFAULT FALSE;
        ALTER TABLE student_health_profiles ADD COLUMN IF NOT EXISTS chronic_conditions TEXT;
        ALTER TABLE student_health_profiles ADD COLUMN IF NOT EXISTS emergency_notes TEXT;
        ALTER TABLE student_health_profiles ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        UPDATE student_health_profiles
        SET blood_type = COALESCE(blood_type, blood_group),
            chronic_conditions = COALESCE(chronic_conditions, chronic_conditions_en, chronic_conditions_ar)
        WHERE blood_type IS NULL OR chronic_conditions IS NULL;

        CREATE TABLE IF NOT EXISTS clinic_encounters (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id          UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            encounter_type      VARCHAR(32) NOT NULL DEFAULT 'VISIT'
                                CHECK (encounter_type IN (
                                    'VISIT',
                                    'ALLERGY_ALERT',
                                    'FIRST_AID',
                                    'MEDICATION_ADMIN'
                                )),
            chief_complaint     TEXT NOT NULL,
            treatment_notes     TEXT,
            referral_required   BOOLEAN NOT NULL DEFAULT FALSE,
            parent_notified     BOOLEAN NOT NULL DEFAULT FALSE,
            recorded_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            recorded_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_clinic_encounters_student_recorded
            ON clinic_encounters (student_id, recorded_at DESC);
        CREATE INDEX IF NOT EXISTS idx_clinic_encounters_type_recorded
            ON clinic_encounters (encounter_type, recorded_at DESC);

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
                    'transport_routes',
                    'transport_assignments',
                    'transport_boarding_logs',
                    'library_barcodes',
                    'library_circulation_loans',
                    'dorm_rooms',
                    'dorm_allocations',
                    'student_health_profiles',
                    'clinic_encounters'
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
        -- 6. Ensure NURSE_DOCTOR Role & Backfill Phase-P13 RBAC Permissions
        -- ------------------------------------------------------------------
        DO $$
        BEGIN
            IF to_regclass('public.roles') IS NOT NULL THEN
                INSERT INTO roles (code, name_en, name_ar, is_system)
                VALUES ('NURSE_DOCTOR', 'Campus Nurse / Doctor', 'طبيب / ممرض العيادة', TRUE)
                ON CONFLICT (code) DO NOTHING;
            END IF;

            IF to_regclass('public.roles') IS NOT NULL
               AND to_regclass('public.role_permissions') IS NOT NULL THEN
                INSERT INTO role_permissions (role_id, permission_code)
                SELECT r.id, p.perm
                FROM roles r
                CROSS JOIN (
                    VALUES
                        ('SUPER_ADMIN', 'transport.manage'),
                        ('SUPER_ADMIN', 'library.circulation.manage'),
                        ('SUPER_ADMIN', 'dorms.manage'),
                        ('SUPER_ADMIN', 'clinic.view'),
                        ('SUPER_ADMIN', 'clinic.manage'),
                        ('SCHOOL_ADMIN', 'transport.manage'),
                        ('SCHOOL_ADMIN', 'library.circulation.manage'),
                        ('SCHOOL_ADMIN', 'dorms.manage'),
                        ('SCHOOL_ADMIN', 'clinic.view'),
                        ('SCHOOL_ADMIN', 'clinic.manage'),
                        ('PRINCIPAL', 'transport.manage'),
                        ('PRINCIPAL', 'library.circulation.manage'),
                        ('PRINCIPAL', 'dorms.manage'),
                        ('PRINCIPAL', 'clinic.view'),
                        ('PRINCIPAL', 'clinic.manage'),
                        ('ADMIN', 'transport.manage'),
                        ('ADMIN', 'library.circulation.manage'),
                        ('ADMIN', 'dorms.manage'),
                        ('ADMIN', 'clinic.view'),
                        ('ADMIN', 'clinic.manage'),
                        ('OWNER', 'transport.manage'),
                        ('OWNER', 'library.circulation.manage'),
                        ('OWNER', 'dorms.manage'),
                        ('OWNER', 'clinic.view'),
                        ('OWNER', 'clinic.manage'),
                        ('TRANSPORT_MANAGER', 'transport.manage'),
                        ('TRANSPORT_MANAGER', 'dorms.manage'),
                        ('LIBRARIAN_STORE', 'library.circulation.manage'),
                        ('LIBRARIAN', 'library.circulation.manage'),
                        ('NURSE_DOCTOR', 'clinic.view'),
                        ('NURSE_DOCTOR', 'clinic.manage')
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
        DROP TRIGGER IF EXISTS trg_audit_clinic_encounters ON clinic_encounters;
        DROP TRIGGER IF EXISTS trg_audit_dorm_allocations ON dorm_allocations;
        DROP TRIGGER IF EXISTS trg_audit_dorm_rooms ON dorm_rooms;
        DROP TRIGGER IF EXISTS trg_audit_library_circulation_loans ON library_circulation_loans;
        DROP TRIGGER IF EXISTS trg_audit_library_barcodes ON library_barcodes;
        DROP TRIGGER IF EXISTS trg_audit_transport_assignments ON transport_assignments;

        DROP TABLE IF EXISTS clinic_encounters;
        DROP TABLE IF EXISTS dorm_allocations;
        DROP TABLE IF EXISTS dorm_rooms;
        DROP TABLE IF EXISTS library_circulation_loans;
        DROP TABLE IF EXISTS library_barcodes;
        DROP TABLE IF EXISTS transport_assignments;
        """
    )
