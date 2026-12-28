"""Platform Refinement Phase P10: Unified Physical Facilities Registry & Campus Security.

Revision ID: 0039_facilities_and_campus_security
Revises: 0038_oxengl_org_hierarchy_and_api_keys
Create Date: 2026-12-28

Schema additions in each isolated tenant database (`tenant_{slug}`):
  1. `facility_buildings` — Campus buildings linked to `campuses` and `org_units`.
  2. `facility_rooms` — Lecture halls, classrooms, labs, exam halls, control rooms, nursery rooms.
  3. `security_gates` — Pedestrian, vehicle, college entrance, exam checkpoint, dismissal & restricted doors.
  4. `security_access_passes` — HMAC-signed Student, Staff, Visitor, Vehicle, Exam & Early-Exit passes.
  5. `authorized_pickup_escorts` — Whitelisted guardian/escort QR & hashed-PIN pickup verification.
  6. `security_visitors` — Temporary visitor badges, check-in/out & live campus occupancy.
  7. `security_gate_logs` — Immutable idempotent gate scan ledger (`client_event_uuid` unique).
  8. `security_incidents` — Campus security incident reporting and resolution workflow.
  9. Attach immutable `record_row_audit_event()` triggers and backfill RBAC permissions
     (`facilities.manage`, `security.gates.scan`, `security.passes.manage`, `security.incidents.manage`).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0039_facilities_and_campus_security"
down_revision: Union[str, None] = "0038_oxengl_org_hierarchy_and_api_keys"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Physical Facility Buildings (`facility_buildings`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS facility_buildings (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id           UUID REFERENCES campuses(id) ON DELETE SET NULL,
            org_unit_id         UUID REFERENCES org_units(id) ON DELETE SET NULL,
            code                VARCHAR(64) NOT NULL UNIQUE,
            name_ar             VARCHAR(200) NOT NULL,
            name_en             VARCHAR(200) NOT NULL,
            floors_count        INTEGER NOT NULL DEFAULT 1
                                CHECK (floors_count >= 1 AND floors_count <= 200),
            gender_policy       VARCHAR(24) NOT NULL DEFAULT 'COED'
                                CHECK (gender_policy IN ('COED', 'MALE_ONLY', 'FEMALE_ONLY')),
            is_active           BOOLEAN NOT NULL DEFAULT TRUE,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_facility_buildings_campus_org
            ON facility_buildings (campus_id, org_unit_id, is_active);

        -- ------------------------------------------------------------------
        -- 2. Halls, Classrooms, Labs & Restricted Rooms (`facility_rooms`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS facility_rooms (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            building_id         UUID NOT NULL REFERENCES facility_buildings(id) ON DELETE CASCADE,
            org_unit_id         UUID REFERENCES org_units(id) ON DELETE SET NULL,
            room_code           VARCHAR(64) NOT NULL,
            name_ar             VARCHAR(200) NOT NULL,
            name_en             VARCHAR(200) NOT NULL,
            room_type           VARCHAR(32) NOT NULL DEFAULT 'CLASSROOM'
                                CHECK (room_type IN (
                                    'LECTURE_HALL',
                                    'CLASSROOM',
                                    'SCIENCE_LAB',
                                    'COMPUTER_LAB',
                                    'EXAM_HALL',
                                    'LIBRARY',
                                    'CONTROL_ROOM',
                                    'NURSERY_ROOM',
                                    'ADMIN_OFFICE'
                                )),
            floor_number        INTEGER NOT NULL DEFAULT 0,
            seating_capacity    INTEGER NOT NULL DEFAULT 30
                                CHECK (seating_capacity >= 0),
            exam_capacity       INTEGER NOT NULL DEFAULT 15
                                CHECK (exam_capacity >= 0),
            equipment_tags      JSONB NOT NULL DEFAULT '[]'::jsonb
                                CHECK (jsonb_typeof(equipment_tags) = 'array'),
            access_level        VARCHAR(32) NOT NULL DEFAULT 'OPEN_CAMPUS'
                                CHECK (access_level IN (
                                    'OPEN_CAMPUS',
                                    'ENROLLED_ONLY',
                                    'EXAM_PERMIT_ONLY',
                                    'STAFF_RESTRICTED'
                                )),
            maintenance_status  VARCHAR(24) NOT NULL DEFAULT 'OPERATIONAL'
                                CHECK (maintenance_status IN ('OPERATIONAL', 'MAINTENANCE', 'CLOSED')),
            is_active           BOOLEAN NOT NULL DEFAULT TRUE,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (building_id, room_code)
        );

        CREATE INDEX IF NOT EXISTS idx_facility_rooms_lookup
            ON facility_rooms (building_id, org_unit_id, room_type, is_active);

        -- ------------------------------------------------------------------
        -- 3. Security Gates & Checkpoints (`security_gates`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS security_gates (
            id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id                   UUID REFERENCES campuses(id) ON DELETE SET NULL,
            building_id                 UUID REFERENCES facility_buildings(id) ON DELETE SET NULL,
            room_id                     UUID REFERENCES facility_rooms(id) ON DELETE SET NULL,
            gate_code                   VARCHAR(64) NOT NULL UNIQUE,
            name_ar                     VARCHAR(200) NOT NULL,
            name_en                     VARCHAR(200) NOT NULL,
            gate_type                   VARCHAR(32) NOT NULL DEFAULT 'MAIN_PEDESTRIAN'
                                        CHECK (gate_type IN (
                                            'MAIN_PEDESTRIAN',
                                            'VEHICLE_PARKING',
                                            'COLLEGE_ENTRANCE',
                                            'EXAM_HALL_CHECKPOINT',
                                            'DISMISSAL_PICKUP',
                                            'RESTRICTED_DOOR'
                                        )),
            direction_mode              VARCHAR(24) NOT NULL DEFAULT 'BIDIRECTIONAL'
                                        CHECK (direction_mode IN ('BIDIRECTIONAL', 'ENTRY_ONLY', 'EXIT_ONLY')),
            enforce_financial_clearance BOOLEAN NOT NULL DEFAULT FALSE,
            enforce_deprivation_check   BOOLEAN NOT NULL DEFAULT FALSE,
            enforce_guardian_pickup     BOOLEAN NOT NULL DEFAULT FALSE,
            enforce_early_exit_pass     BOOLEAN NOT NULL DEFAULT FALSE,
            school_day_end_local_time   VARCHAR(8),
            device_serial               VARCHAR(64),
            is_active                   BOOLEAN NOT NULL DEFAULT TRUE,
            created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_security_gates_campus_type
            ON security_gates (campus_id, gate_type, is_active);

        -- ------------------------------------------------------------------
        -- 4. Cryptographic Smart Passes & Early-Exit Permits (`security_access_passes`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS security_access_passes (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            subject_type        VARCHAR(24) NOT NULL
                                CHECK (subject_type IN ('STUDENT', 'STAFF', 'VISITOR', 'VEHICLE', 'EARLY_EXIT')),
            student_id          UUID REFERENCES students(id) ON DELETE CASCADE,
            user_id             UUID REFERENCES users(id) ON DELETE SET NULL,
            assigned_room_id    UUID REFERENCES facility_rooms(id) ON DELETE SET NULL,
            seat_number         VARCHAR(24),
            pass_code           VARCHAR(96) NOT NULL UNIQUE,
            hmac_token_hint     VARCHAR(64),
            vehicle_plate       VARCHAR(40),
            valid_from          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            valid_until         TIMESTAMPTZ,
            status              VARCHAR(24) NOT NULL DEFAULT 'ACTIVE'
                                CHECK (status IN ('ACTIVE', 'SUSPENDED', 'EXPIRED', 'USED')),
            approved_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            reason_notes        TEXT,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_security_access_passes_lookup
            ON security_access_passes (subject_type, status, student_id, user_id);

        -- ------------------------------------------------------------------
        -- 5. Authorized Guardian Pickup Escorts (`authorized_pickup_escorts`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS authorized_pickup_escorts (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            student_id          UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            full_name           VARCHAR(200) NOT NULL,
            relation_ar         VARCHAR(80) NOT NULL,
            phone               VARCHAR(48) NOT NULL,
            national_id_masked  VARCHAR(48),
            photo_url           TEXT,
            pickup_pin_hash     VARCHAR(128) NOT NULL,
            qr_pass_code        VARCHAR(96) NOT NULL UNIQUE,
            is_active           BOOLEAN NOT NULL DEFAULT TRUE,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_authorized_pickup_escorts_student
            ON authorized_pickup_escorts (student_id, is_active);

        -- ------------------------------------------------------------------
        -- 6. Campus Visitors & Temporary Badges (`security_visitors`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS security_visitors (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            full_name           VARCHAR(200) NOT NULL,
            phone               VARCHAR(48) NOT NULL,
            national_id         VARCHAR(64),
            visitor_type        VARCHAR(24) NOT NULL DEFAULT 'GUEST'
                                CHECK (visitor_type IN ('PARENT', 'GUEST', 'CONTRACTOR', 'OFFICIAL')),
            host_org_unit_id    UUID REFERENCES org_units(id) ON DELETE SET NULL,
            purpose             TEXT NOT NULL,
            vehicle_plate       VARCHAR(40),
            qr_badge_code       VARCHAR(96) NOT NULL UNIQUE,
            entry_gate_id       UUID REFERENCES security_gates(id) ON DELETE SET NULL,
            checked_in_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            checked_out_at      TIMESTAMPTZ,
            status              VARCHAR(24) NOT NULL DEFAULT 'INSIDE'
                                CHECK (status IN ('INSIDE', 'CHECKED_OUT', 'OVERSTAYED'))
        );

        CREATE INDEX IF NOT EXISTS idx_security_visitors_status_time
            ON security_visitors (status, checked_in_at DESC);

        -- ------------------------------------------------------------------
        -- 7. Immutable Gate Verification Logs (`security_gate_logs`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS security_gate_logs (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            gate_id             UUID NOT NULL REFERENCES security_gates(id) ON DELETE CASCADE,
            direction           VARCHAR(16) NOT NULL DEFAULT 'ENTRY'
                                CHECK (direction IN ('ENTRY', 'EXIT')),
            subject_type        VARCHAR(24) NOT NULL
                                CHECK (subject_type IN ('STUDENT', 'STAFF', 'VISITOR', 'VEHICLE', 'EARLY_EXIT', 'UNKNOWN')),
            student_id          UUID REFERENCES students(id) ON DELETE SET NULL,
            user_id             UUID REFERENCES users(id) ON DELETE SET NULL,
            visitor_id          UUID REFERENCES security_visitors(id) ON DELETE SET NULL,
            escort_id           UUID REFERENCES authorized_pickup_escorts(id) ON DELETE SET NULL,
            scan_method         VARCHAR(24) NOT NULL DEFAULT 'QR_BADGE'
                                CHECK (scan_method IN ('QR_BADGE', 'BIOMETRIC', 'PIN_OTP', 'MANUAL_GUARD')),
            decision            VARCHAR(40) NOT NULL
                                CHECK (decision IN (
                                    'GRANTED',
                                    'DENIED_SUSPENDED',
                                    'DENIED_FINANCIAL_HOLD',
                                    'DENIED_DEPRIVED_DN',
                                    'DENIED_WRONG_EXAM_HALL',
                                    'DENIED_NO_EARLY_EXIT_PASS',
                                    'DENIED_UNAUTHORIZED_ESCORT',
                                    'DENIED_STAFF_ONLY',
                                    'DENIED_INVALID_SIGNATURE'
                                )),
            denial_reason       TEXT,
            client_event_uuid   VARCHAR(96) NOT NULL UNIQUE,
            scanned_by_user_id  UUID REFERENCES users(id) ON DELETE SET NULL,
            scanned_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_security_gate_logs_gate_time
            ON security_gate_logs (gate_id, scanned_at DESC);
        CREATE INDEX IF NOT EXISTS idx_security_gate_logs_student_time
            ON security_gate_logs (student_id, scanned_at DESC)
            WHERE student_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_security_gate_logs_decision_time
            ON security_gate_logs (decision, scanned_at DESC);

        -- ------------------------------------------------------------------
        -- 8. Campus Security Incidents (`security_incidents`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS security_incidents (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            gate_id             UUID REFERENCES security_gates(id) ON DELETE SET NULL,
            room_id             UUID REFERENCES facility_rooms(id) ON DELETE SET NULL,
            severity            VARCHAR(16) NOT NULL DEFAULT 'MEDIUM'
                                CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
            category            VARCHAR(64) NOT NULL DEFAULT 'UNAUTHORIZED_ACCESS',
            title               VARCHAR(240) NOT NULL,
            description         TEXT,
            status              VARCHAR(24) NOT NULL DEFAULT 'OPEN'
                                CHECK (status IN ('OPEN', 'INVESTIGATING', 'RESOLVED')),
            reported_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            resolved_at         TIMESTAMPTZ,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_security_incidents_status_severity
            ON security_incidents (status, severity, created_at DESC);

        -- ------------------------------------------------------------------
        -- 9. Attach Immutable Audit Triggers (`record_row_audit_event`)
        -- ------------------------------------------------------------------
        DO $$
        DECLARE
            tbl TEXT;
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                FOREACH tbl IN ARRAY ARRAY[
                    'facility_buildings',
                    'facility_rooms',
                    'security_gates',
                    'security_access_passes',
                    'authorized_pickup_escorts',
                    'security_visitors',
                    'security_gate_logs',
                    'security_incidents'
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
        -- 10. Backfill RBAC Permissions (`facilities.manage`, `security.*`)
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
                        ('SUPER_ADMIN', 'facilities.manage'),
                        ('SUPER_ADMIN', 'security.gates.scan'),
                        ('SUPER_ADMIN', 'security.passes.manage'),
                        ('SUPER_ADMIN', 'security.incidents.manage'),
                        ('SCHOOL_ADMIN', 'facilities.manage'),
                        ('SCHOOL_ADMIN', 'security.gates.scan'),
                        ('SCHOOL_ADMIN', 'security.passes.manage'),
                        ('SCHOOL_ADMIN', 'security.incidents.manage'),
                        ('PRINCIPAL', 'facilities.manage'),
                        ('PRINCIPAL', 'security.gates.scan'),
                        ('PRINCIPAL', 'security.passes.manage'),
                        ('PRINCIPAL', 'security.incidents.manage'),
                        ('ADMIN', 'facilities.manage'),
                        ('ADMIN', 'security.gates.scan'),
                        ('ADMIN', 'security.passes.manage'),
                        ('ADMIN', 'security.incidents.manage'),
                        ('OWNER', 'facilities.manage'),
                        ('OWNER', 'security.gates.scan'),
                        ('OWNER', 'security.passes.manage'),
                        ('OWNER', 'security.incidents.manage'),
                        ('REGISTRAR', 'facilities.manage'),
                        ('REGISTRAR', 'security.gates.scan'),
                        ('REGISTRAR', 'security.passes.manage'),
                        ('ACADEMIC_COORDINATOR', 'facilities.manage'),
                        ('ACADEMIC_COORDINATOR', 'security.gates.scan'),
                        ('TRANSPORT_MANAGER', 'security.gates.scan'),
                        ('TRANSPORT_MANAGER', 'security.incidents.manage')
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
        DROP TRIGGER IF EXISTS trg_audit_security_incidents ON security_incidents;
        DROP TRIGGER IF EXISTS trg_audit_security_gate_logs ON security_gate_logs;
        DROP TRIGGER IF EXISTS trg_audit_security_visitors ON security_visitors;
        DROP TRIGGER IF EXISTS trg_audit_authorized_pickup_escorts ON authorized_pickup_escorts;
        DROP TRIGGER IF EXISTS trg_audit_security_access_passes ON security_access_passes;
        DROP TRIGGER IF EXISTS trg_audit_security_gates ON security_gates;
        DROP TRIGGER IF EXISTS trg_audit_facility_rooms ON facility_rooms;
        DROP TRIGGER IF EXISTS trg_audit_facility_buildings ON facility_buildings;

        DROP TABLE IF EXISTS security_incidents;
        DROP TABLE IF EXISTS security_gate_logs;
        DROP TABLE IF EXISTS security_visitors;
        DROP TABLE IF EXISTS authorized_pickup_escorts;
        DROP TABLE IF EXISTS security_access_passes;
        DROP TABLE IF EXISTS security_gates;
        DROP TABLE IF EXISTS facility_rooms;
        DROP TABLE IF EXISTS facility_buildings;
        """
    )
