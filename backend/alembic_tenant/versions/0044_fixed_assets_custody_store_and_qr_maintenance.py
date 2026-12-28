"""Platform Refinement Phase P15: Facility Fixed Assets, Lab Equipment Custody
Wired to Phase-P12 Clearance, Textbook & Uniform Store Inventory, and
Scan-to-Report QR Classroom/Hall Maintenance Helpdesk.

Revision ID: 0044_fixed_assets_custody_store_and_qr_maintenance
Revises: 0043_academic_hr_workload_and_payroll_gl
Create Date: 2026-12-28

Schema additions in each isolated tenant database (`tenant_{slug}`):
  1. `facility_fixed_assets` — Fixed assets & scientific/classroom equipment linked to
     Phase-P10 `facility_rooms` with straight-line depreciation parameters.
  2. `asset_custody_assignments` — Student & staff lab/equipment custody checkout, return,
     and damage fee tracking (with partial unique index preventing duplicate active custody),
     wired live to Phase-P12 `LABS_CUSTODY` / `LABS` clearance sign-off holds.
  3. `room_maintenance_tickets` — Scan-to-Report QR & manual room/asset maintenance helpdesk
     tickets bound to `facility_rooms` and optional `facility_fixed_assets`.
  4. `campus_store_items` & `campus_store_movements` — Textbook, uniform, lab consumable,
     stationery, and maintenance spare-part SKUs with idempotent stock movements.
  5. Attach immutable `record_row_audit_event()` triggers to all 5 tables and backfill
     RBAC permissions (`assets.manage`, `assets.custody.manage`, `store.inventory.manage`,
     `maintenance.tickets.report`, `maintenance.tickets.manage`).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0044_fixed_assets_custody_store_and_qr_maintenance"
down_revision: Union[str, None] = "0043_academic_hr_workload_and_payroll_gl"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        -- ------------------------------------------------------------------
        -- 1. Facility Fixed Assets & Equipment (`facility_fixed_assets`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS facility_fixed_assets (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            asset_tag           VARCHAR(64) NOT NULL UNIQUE,
            serial_number       VARCHAR(128),
            name_ar             VARCHAR(200) NOT NULL,
            name_en             VARCHAR(200) NOT NULL,
            category            VARCHAR(32) NOT NULL DEFAULT 'LAB_EQUIPMENT'
                                CHECK (category IN (
                                    'LAB_EQUIPMENT',
                                    'IT_AUDIOVISUAL',
                                    'FURNITURE',
                                    'HVAC_ELECTRICAL',
                                    'VEHICLE',
                                    'SAFETY_MEDICAL'
                                )),
            room_id             UUID REFERENCES facility_rooms(id) ON DELETE SET NULL,
            purchase_date       DATE,
            purchase_cost       NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                CHECK (purchase_cost >= 0),
            salvage_value       NUMERIC(14, 2) NOT NULL DEFAULT 0.00
                                CHECK (salvage_value >= 0),
            useful_life_months  INTEGER NOT NULL DEFAULT 60
                                CHECK (useful_life_months > 0),
            condition_status    VARCHAR(32) NOT NULL DEFAULT 'OPERATIONAL'
                                CHECK (condition_status IN (
                                    'OPERATIONAL',
                                    'UNDER_MAINTENANCE',
                                    'DAMAGED',
                                    'RETIRED'
                                )),
            custody_eligible    BOOLEAN NOT NULL DEFAULT TRUE,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_facility_fixed_assets_room_status
            ON facility_fixed_assets (room_id, condition_status, category);
        CREATE INDEX IF NOT EXISTS idx_facility_fixed_assets_custody
            ON facility_fixed_assets (custody_eligible, condition_status);

        -- ------------------------------------------------------------------
        -- 2. Lab & Equipment Custody Assignments (`asset_custody_assignments`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS asset_custody_assignments (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            asset_id            UUID NOT NULL REFERENCES facility_fixed_assets(id) ON DELETE RESTRICT,
            holder_type         VARCHAR(16) NOT NULL
                                CHECK (holder_type IN ('STUDENT', 'STAFF')),
            student_id          UUID REFERENCES students(id) ON DELETE CASCADE,
            user_id             UUID REFERENCES users(id) ON DELETE SET NULL,
            assigned_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            due_back_at         TIMESTAMPTZ,
            returned_at         TIMESTAMPTZ,
            return_condition    VARCHAR(32),
            damage_fee_due      NUMERIC(12, 2) NOT NULL DEFAULT 0.00
                                CHECK (damage_fee_due >= 0),
            damage_fee_paid     BOOLEAN NOT NULL DEFAULT FALSE,
            status              VARCHAR(32) NOT NULL DEFAULT 'ACTIVE'
                                CHECK (status IN ('ACTIVE', 'RETURNED', 'DAMAGED_UNSETTLED')),
            notes               TEXT,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CHECK (
                (holder_type = 'STUDENT' AND student_id IS NOT NULL)
                OR (holder_type = 'STAFF' AND user_id IS NOT NULL)
            )
        );

        CREATE UNIQUE INDEX IF NOT EXISTS uq_asset_custody_active_asset
            ON asset_custody_assignments (asset_id)
            WHERE status = 'ACTIVE';
        CREATE INDEX IF NOT EXISTS idx_asset_custody_student_status
            ON asset_custody_assignments (student_id, status)
            WHERE student_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_asset_custody_user_status
            ON asset_custody_assignments (user_id, status)
            WHERE user_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_asset_custody_asset_assigned
            ON asset_custody_assignments (asset_id, assigned_at DESC);

        -- ------------------------------------------------------------------
        -- 3. Room & Asset Maintenance Tickets (`room_maintenance_tickets`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS room_maintenance_tickets (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            ticket_number       VARCHAR(64) NOT NULL UNIQUE,
            room_id             UUID NOT NULL REFERENCES facility_rooms(id) ON DELETE CASCADE,
            asset_id            UUID REFERENCES facility_fixed_assets(id) ON DELETE SET NULL,
            issue_category      VARCHAR(32) NOT NULL DEFAULT 'ELECTRICAL'
                                CHECK (issue_category IN (
                                    'PROJECTOR',
                                    'AC_HVAC',
                                    'LAB_INSTRUMENT',
                                    'ELECTRICAL',
                                    'FURNITURE',
                                    'PLUMBING',
                                    'IT_NETWORK'
                                )),
            priority            VARCHAR(24) NOT NULL DEFAULT 'MEDIUM'
                                CHECK (priority IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL_SAFETY')),
            title               VARCHAR(200) NOT NULL,
            description         TEXT,
            reported_via_qr     BOOLEAN NOT NULL DEFAULT FALSE,
            reported_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            reporter_name       VARCHAR(120),
            assigned_to_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            repair_cost         NUMERIC(12, 2) NOT NULL DEFAULT 0.00
                                CHECK (repair_cost >= 0),
            status              VARCHAR(24) NOT NULL DEFAULT 'OPEN'
                                CHECK (status IN ('OPEN', 'IN_PROGRESS', 'RESOLVED', 'VERIFIED_CLOSED')),
            resolved_at         TIMESTAMPTZ,
            resolution_notes    TEXT,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_room_maintenance_tickets_room_status
            ON room_maintenance_tickets (room_id, status, priority, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_room_maintenance_tickets_asset_status
            ON room_maintenance_tickets (asset_id, status)
            WHERE asset_id IS NOT NULL;

        -- ------------------------------------------------------------------
        -- 4. Textbook, Uniform & Spare-Parts Store (`campus_store_items` & `campus_store_movements`)
        -- ------------------------------------------------------------------
        CREATE TABLE IF NOT EXISTS campus_store_items (
            id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            sku                 VARCHAR(64) NOT NULL UNIQUE,
            name_ar             VARCHAR(200) NOT NULL,
            name_en             VARCHAR(200) NOT NULL,
            item_category       VARCHAR(32) NOT NULL DEFAULT 'TEXTBOOK'
                                CHECK (item_category IN (
                                    'TEXTBOOK',
                                    'UNIFORM',
                                    'LAB_CONSUMABLE',
                                    'STATIONERY',
                                    'MAINTENANCE_SPARE'
                                )),
            unit_price          NUMERIC(12, 2) NOT NULL DEFAULT 0.00
                                CHECK (unit_price >= 0),
            stock_on_hand       INTEGER NOT NULL DEFAULT 0
                                CHECK (stock_on_hand >= 0),
            reorder_threshold   INTEGER NOT NULL DEFAULT 10
                                CHECK (reorder_threshold >= 0),
            is_active           BOOLEAN NOT NULL DEFAULT TRUE,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_campus_store_items_category_active
            ON campus_store_items (item_category, is_active, stock_on_hand);

        CREATE TABLE IF NOT EXISTS campus_store_movements (
            id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id                 UUID NOT NULL REFERENCES campus_store_items(id) ON DELETE RESTRICT,
            movement_type           VARCHAR(32) NOT NULL
                                    CHECK (movement_type IN (
                                        'STOCK_IN',
                                        'ISSUE_SALE',
                                        'MAINTENANCE_CONSUME',
                                        'ADJUSTMENT'
                                    )),
            quantity                INTEGER NOT NULL CHECK (quantity <> 0),
            recipient_student_id    UUID REFERENCES students(id) ON DELETE SET NULL,
            recipient_user_id       UUID REFERENCES users(id) ON DELETE SET NULL,
            ticket_id               UUID REFERENCES room_maintenance_tickets(id) ON DELETE SET NULL,
            client_event_uuid       VARCHAR(64) UNIQUE,
            notes                   TEXT,
            created_by_user_id      UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_campus_store_movements_item_time
            ON campus_store_movements (item_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_campus_store_movements_ticket
            ON campus_store_movements (ticket_id)
            WHERE ticket_id IS NOT NULL;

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
                    'facility_fixed_assets',
                    'asset_custody_assignments',
                    'campus_store_items',
                    'campus_store_movements',
                    'room_maintenance_tickets'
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
        -- 6. Backfill Phase-P15 RBAC Permissions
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
                        ('SUPER_ADMIN', 'assets.manage'),
                        ('SUPER_ADMIN', 'assets.custody.manage'),
                        ('SUPER_ADMIN', 'store.inventory.manage'),
                        ('SUPER_ADMIN', 'maintenance.tickets.report'),
                        ('SUPER_ADMIN', 'maintenance.tickets.manage'),
                        ('SCHOOL_ADMIN', 'assets.manage'),
                        ('SCHOOL_ADMIN', 'assets.custody.manage'),
                        ('SCHOOL_ADMIN', 'store.inventory.manage'),
                        ('SCHOOL_ADMIN', 'maintenance.tickets.report'),
                        ('SCHOOL_ADMIN', 'maintenance.tickets.manage'),
                        ('PRINCIPAL', 'assets.manage'),
                        ('PRINCIPAL', 'assets.custody.manage'),
                        ('PRINCIPAL', 'store.inventory.manage'),
                        ('PRINCIPAL', 'maintenance.tickets.report'),
                        ('PRINCIPAL', 'maintenance.tickets.manage'),
                        ('ADMIN', 'assets.manage'),
                        ('ADMIN', 'assets.custody.manage'),
                        ('ADMIN', 'store.inventory.manage'),
                        ('ADMIN', 'maintenance.tickets.report'),
                        ('ADMIN', 'maintenance.tickets.manage'),
                        ('OWNER', 'assets.manage'),
                        ('OWNER', 'assets.custody.manage'),
                        ('OWNER', 'store.inventory.manage'),
                        ('OWNER', 'maintenance.tickets.report'),
                        ('OWNER', 'maintenance.tickets.manage'),
                        ('FINANCE_MANAGER', 'assets.manage'),
                        ('FINANCE_MANAGER', 'store.inventory.manage'),
                        ('FINANCE_MANAGER', 'maintenance.tickets.report'),
                        ('ACCOUNTANT', 'assets.manage'),
                        ('ACCOUNTANT', 'store.inventory.manage'),
                        ('LIBRARIAN_STORE', 'assets.custody.manage'),
                        ('LIBRARIAN_STORE', 'store.inventory.manage'),
                        ('LIBRARIAN_STORE', 'maintenance.tickets.report'),
                        ('LIBRARIAN', 'store.inventory.manage'),
                        ('LIBRARIAN', 'maintenance.tickets.report'),
                        ('ACADEMIC_COORDINATOR', 'assets.custody.manage'),
                        ('ACADEMIC_COORDINATOR', 'maintenance.tickets.report'),
                        ('REGISTRAR', 'assets.custody.manage'),
                        ('REGISTRAR', 'maintenance.tickets.report'),
                        ('TRANSPORT_MANAGER', 'maintenance.tickets.report'),
                        ('TRANSPORT_MANAGER', 'maintenance.tickets.manage'),
                        ('TEACHER', 'maintenance.tickets.report'),
                        ('INSTRUCTOR', 'maintenance.tickets.report'),
                        ('FACULTY', 'maintenance.tickets.report'),
                        ('STUDENT', 'maintenance.tickets.report')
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
        DROP TRIGGER IF EXISTS trg_audit_room_maintenance_tickets ON room_maintenance_tickets;
        DROP TRIGGER IF EXISTS trg_audit_campus_store_movements ON campus_store_movements;
        DROP TRIGGER IF EXISTS trg_audit_campus_store_items ON campus_store_items;
        DROP TRIGGER IF EXISTS trg_audit_asset_custody_assignments ON asset_custody_assignments;
        DROP TRIGGER IF EXISTS trg_audit_facility_fixed_assets ON facility_fixed_assets;

        DROP TABLE IF EXISTS campus_store_movements;
        DROP TABLE IF EXISTS campus_store_items;
        DROP TABLE IF EXISTS room_maintenance_tickets;
        DROP TABLE IF EXISTS asset_custody_assignments;
        DROP TABLE IF EXISTS facility_fixed_assets;
        """
    )
