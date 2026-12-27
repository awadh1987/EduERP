"""Education Upgrade Phase 4: Smart Library OPAC, Circulation & Inventory / Textbooks Fulfillment.

Revision ID: 0026_edu_phase4_library_and_textbooks_inventory
Revises: 0025_edu_phase3_exams_ai_proctoring_gradebook
Create Date: 2026-12-27

Schema extensions in each tenant database:
  1. Library OPAC & Circulation:
     - Extends `library_collections` with `description_en/ar`, `campus_id`, `grade_id`,
       `loan_days_default`, `daily_fine_amount`, `max_loans_per_student`, `is_digital_enabled`.
     - Extends `library_items` with `isbn_13`, `publisher`, `publish_year`, `edition`, `language`,
       `ddc_call_number`, `cover_image_url`, `digital_file_path`, `subjects_tags`, `summary_en/ar`,
       plus digital file metadata (`digital_mime_type`, `digital_original_filename`,
       `digital_size_bytes`, `digital_page_count`, `is_downloadable`).
     - Extends `library_copies` with `accession_no`, `aisle_location`, `condition`
       (`NEW|GOOD|WORN|DAMAGED|LOST`), `status` (`AVAILABLE|LOANED|RESERVED|MAINTENANCE`),
       `notes`, `acquired_date`, `updated_at`.
     - Adds `library_copy_loans` (copy-level circulation ledger with active-copy uniqueness,
       renewals, overdue days, return condition, and Phase 2 GL `library_fines` linkage).
     - Extends `library_reservations` with `copy_id`, `campus_id`, `borrower_type`,
       `staff_user_id`, `fulfilled_loan_id`, `fulfilled_at`, `cancelled_at`, `notes`.
     - Extends `library_fines` to optionally reference `staff_user_id` while preserving Phase 2
       `DR 1200 / CR 4150` & `DR 1101 / CR 1200` GL columns.
  2. Inventory & Textbooks Fulfillment:
     - Extends `inventory_items` with `item_type`
       (`TEXTBOOK|UNIFORM|LAB_SUPPLY|IT_EQUIPMENT|STATIONERY|GENERAL`), `grade_id`,
       `subject_id` (-> `subjects_courses`), `isbn_or_sku`, `warehouse_location`,
       `unit_of_measure`, `sale_price`, `supplier_vendor_id`, `cover_or_photo_url`,
       `spec_sheet_url`, `description_en/ar`, `is_active`, `updated_at`.
     - Adds `inventory_stock_movements` (immutable append-only stock ledger:
       `STOCK_IN`, `STOCK_OUT`, `TRANSFER`, `ADJUSTMENT`, `STUDENT_ISSUE`, `STUDENT_RETURN`).
     - Adds `textbook_kits`, `textbook_kit_items`, and `student_kit_distributions`.
  3. Audit Triggers (`record_row_audit_event()`) & Role Permission backfills.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0026_edu_phase4_library_and_textbooks_inventory"
down_revision: Union[str, None] = "0025_edu_phase3_exams_ai_proctoring_gradebook"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Library OPAC & Circulation Extensions
    # ------------------------------------------------------------------
    op.execute(
        """
        -- 1A. Extend library_collections
        ALTER TABLE library_collections
            ADD COLUMN IF NOT EXISTS description_en TEXT,
            ADD COLUMN IF NOT EXISTS description_ar TEXT,
            ADD COLUMN IF NOT EXISTS campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS loan_days_default INT NOT NULL DEFAULT 14,
            ADD COLUMN IF NOT EXISTS daily_fine_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS max_loans_per_student INT NOT NULL DEFAULT 3,
            ADD COLUMN IF NOT EXISTS is_digital_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_lib_col_loan_days') THEN
                ALTER TABLE library_collections
                    ADD CONSTRAINT ck_lib_col_loan_days CHECK (loan_days_default >= 1 AND loan_days_default <= 365);
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_lib_col_daily_fine') THEN
                ALTER TABLE library_collections
                    ADD CONSTRAINT ck_lib_col_daily_fine CHECK (daily_fine_amount >= 0);
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_lib_col_max_loans') THEN
                ALTER TABLE library_collections
                    ADD CONSTRAINT ck_lib_col_max_loans CHECK (max_loans_per_student >= 1 AND max_loans_per_student <= 50);
            END IF;
        END $$;

        CREATE INDEX IF NOT EXISTS idx_library_collections_campus_grade
            ON library_collections (campus_id, grade_id, is_active);

        DROP TRIGGER IF EXISTS trg_audit_library_collections ON library_collections;
        CREATE TRIGGER trg_audit_library_collections
            AFTER INSERT OR UPDATE OR DELETE ON library_collections
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- 1B. Extend library_items (Cataloged Titles)
        ALTER TABLE library_items
            ADD COLUMN IF NOT EXISTS isbn_13 VARCHAR(32),
            ADD COLUMN IF NOT EXISTS publisher VARCHAR(180),
            ADD COLUMN IF NOT EXISTS publish_year INT,
            ADD COLUMN IF NOT EXISTS edition VARCHAR(60),
            ADD COLUMN IF NOT EXISTS language VARCHAR(32) NOT NULL DEFAULT 'ar',
            ADD COLUMN IF NOT EXISTS ddc_call_number VARCHAR(64),
            ADD COLUMN IF NOT EXISTS cover_image_url VARCHAR(500),
            ADD COLUMN IF NOT EXISTS digital_file_path VARCHAR(500),
            ADD COLUMN IF NOT EXISTS digital_mime_type VARCHAR(100),
            ADD COLUMN IF NOT EXISTS digital_original_filename VARCHAR(255),
            ADD COLUMN IF NOT EXISTS digital_size_bytes BIGINT,
            ADD COLUMN IF NOT EXISTS digital_page_count INT,
            ADD COLUMN IF NOT EXISTS is_downloadable BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS subjects_tags JSONB NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN IF NOT EXISTS summary_en TEXT,
            ADD COLUMN IF NOT EXISTS summary_ar TEXT,
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        UPDATE library_items
        SET ddc_call_number = COALESCE(ddc_call_number, ddc_code),
            isbn_13 = COALESCE(isbn_13, isbn),
            digital_file_path = COALESCE(digital_file_path, digital_asset_url)
        WHERE ddc_call_number IS NULL OR isbn_13 IS NULL OR digital_file_path IS NULL;

        CREATE INDEX IF NOT EXISTS idx_library_items_collection_lang
            ON library_items (collection_id, language, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_library_items_isbn13
            ON library_items (isbn_13) WHERE isbn_13 IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_library_items_ddc_call
            ON library_items (ddc_call_number) WHERE ddc_call_number IS NOT NULL;

        DROP TRIGGER IF EXISTS trg_audit_library_items ON library_items;
        CREATE TRIGGER trg_audit_library_items
            AFTER INSERT OR UPDATE OR DELETE ON library_items
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- 1C. Extend library_copies (Physical Barcode / Accession Copies)
        CREATE TABLE IF NOT EXISTS library_copies (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id UUID NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
            barcode VARCHAR(64) UNIQUE NOT NULL,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            shelf_location VARCHAR(80),
            copy_status VARCHAR(20) NOT NULL DEFAULT 'AVAILABLE',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        DO $$
        DECLARE
            r RECORD;
        BEGIN
            FOR r IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'library_copies'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%copy_status%'
            LOOP
                EXECUTE 'ALTER TABLE library_copies DROP CONSTRAINT ' || quote_ident(r.conname);
            END LOOP;
        END $$;

        ALTER TABLE library_copies
            ADD COLUMN IF NOT EXISTS accession_no VARCHAR(64),
            ADD COLUMN IF NOT EXISTS aisle_location VARCHAR(80),
            ADD COLUMN IF NOT EXISTS condition VARCHAR(20) NOT NULL DEFAULT 'GOOD',
            ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'AVAILABLE',
            ADD COLUMN IF NOT EXISTS notes TEXT,
            ADD COLUMN IF NOT EXISTS acquired_date DATE,
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        UPDATE library_copies
        SET accession_no = COALESCE(accession_no, barcode),
            status = CASE
                WHEN copy_status IN ('AVAILABLE', 'LOANED', 'RESERVED', 'MAINTENANCE') THEN copy_status
                ELSE 'MAINTENANCE'
            END,
            condition = CASE
                WHEN copy_status = 'DAMAGED' THEN 'DAMAGED'
                WHEN copy_status = 'LOST' THEN 'LOST'
                ELSE COALESCE(condition, 'GOOD')
            END;

        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_library_copies_copy_status') THEN
                ALTER TABLE library_copies
                    ADD CONSTRAINT ck_library_copies_copy_status
                    CHECK (copy_status IN ('AVAILABLE', 'LOANED', 'RESERVED', 'MAINTENANCE', 'LOST', 'DAMAGED'));
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_library_copies_condition') THEN
                ALTER TABLE library_copies
                    ADD CONSTRAINT ck_library_copies_condition
                    CHECK (condition IN ('NEW', 'GOOD', 'WORN', 'DAMAGED', 'LOST'));
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_library_copies_status') THEN
                ALTER TABLE library_copies
                    ADD CONSTRAINT ck_library_copies_status
                    CHECK (status IN ('AVAILABLE', 'LOANED', 'RESERVED', 'MAINTENANCE'));
            END IF;
        END $$;

        CREATE UNIQUE INDEX IF NOT EXISTS uq_library_copies_accession_no
            ON library_copies (accession_no) WHERE accession_no IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_library_copies_item_status
            ON library_copies (item_id, status);
        CREATE INDEX IF NOT EXISTS idx_library_copies_campus_status
            ON library_copies (campus_id, status);

        DROP TRIGGER IF EXISTS trg_audit_library_copies ON library_copies;
        CREATE TRIGGER trg_audit_library_copies
            AFTER INSERT OR UPDATE OR DELETE ON library_copies
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- 1D. Allow staff fines alongside student fines in library_fines (preserving Phase 2 GL schema)
        ALTER TABLE library_fines
            ADD COLUMN IF NOT EXISTS staff_user_id UUID REFERENCES users(id) ON DELETE SET NULL;
        ALTER TABLE library_fines
            ALTER COLUMN student_id DROP NOT NULL;

        -- 1E. Copy-level Circulation Loans Ledger (`library_copy_loans`)
        CREATE TABLE IF NOT EXISTS library_copy_loans (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            copy_id UUID NOT NULL REFERENCES library_copies(id) ON DELETE RESTRICT,
            item_id UUID NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
            collection_id UUID NOT NULL REFERENCES library_collections(id) ON DELETE CASCADE,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            borrower_type VARCHAR(16) NOT NULL DEFAULT 'STUDENT'
                CHECK (borrower_type IN ('STUDENT', 'STAFF')),
            student_id UUID REFERENCES students(id) ON DELETE SET NULL,
            staff_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            borrower_code VARCHAR(64),
            borrower_name_en VARCHAR(180),
            borrower_name_ar VARCHAR(180),
            checked_out_by UUID REFERENCES users(id) ON DELETE SET NULL,
            checked_out_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            due_date DATE NOT NULL,
            renewed_count INT NOT NULL DEFAULT 0 CHECK (renewed_count >= 0),
            returned_at TIMESTAMPTZ,
            checked_in_by UUID REFERENCES users(id) ON DELETE SET NULL,
            return_condition VARCHAR(20)
                CHECK (return_condition IS NULL OR return_condition IN ('NEW', 'GOOD', 'WORN', 'DAMAGED', 'LOST')),
            overdue_days INT NOT NULL DEFAULT 0 CHECK (overdue_days >= 0),
            fine_amount NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (fine_amount >= 0),
            fine_id UUID REFERENCES library_fines(id) ON DELETE SET NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('ACTIVE', 'RETURNED', 'OVERDUE', 'LOST')),
            notes TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT ck_library_copy_loans_borrower
                CHECK (
                    (borrower_type = 'STUDENT' AND student_id IS NOT NULL)
                    OR (borrower_type = 'STAFF' AND staff_user_id IS NOT NULL)
                )
        );

        CREATE UNIQUE INDEX IF NOT EXISTS uq_library_copy_loans_active_copy
            ON library_copy_loans (copy_id) WHERE returned_at IS NULL;
        CREATE INDEX IF NOT EXISTS idx_library_copy_loans_student_status
            ON library_copy_loans (student_id, status, due_date) WHERE student_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_library_copy_loans_staff_status
            ON library_copy_loans (staff_user_id, status, due_date) WHERE staff_user_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_library_copy_loans_campus_due
            ON library_copy_loans (campus_id, status, due_date);

        DROP TRIGGER IF EXISTS trg_audit_library_copy_loans ON library_copy_loans;
        CREATE TRIGGER trg_audit_library_copy_loans
            AFTER INSERT OR UPDATE OR DELETE ON library_copy_loans
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- 1F. Extend library_reservations (Student & Staff holds queue with expiry)
        CREATE TABLE IF NOT EXISTS library_reservations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id UUID NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,
            student_id UUID REFERENCES students(id) ON DELETE CASCADE,
            queue_position INT NOT NULL DEFAULT 1,
            status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('ACTIVE', 'FULFILLED', 'CANCELLED', 'EXPIRED')),
            expires_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        ALTER TABLE library_reservations
            ALTER COLUMN student_id DROP NOT NULL;

        ALTER TABLE library_reservations
            ADD COLUMN IF NOT EXISTS copy_id UUID REFERENCES library_copies(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS borrower_type VARCHAR(16) NOT NULL DEFAULT 'STUDENT',
            ADD COLUMN IF NOT EXISTS staff_user_id UUID REFERENCES users(id) ON DELETE CASCADE,
            ADD COLUMN IF NOT EXISTS fulfilled_loan_id UUID REFERENCES library_copy_loans(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS fulfilled_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS notes TEXT,
            ADD COLUMN IF NOT EXISTS created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_library_res_borrower_type') THEN
                ALTER TABLE library_reservations
                    ADD CONSTRAINT ck_library_res_borrower_type
                    CHECK (borrower_type IN ('STUDENT', 'STAFF'));
            END IF;
        END $$;

        CREATE INDEX IF NOT EXISTS idx_library_reservations_item_queue
            ON library_reservations (item_id, status, queue_position, created_at);
        CREATE INDEX IF NOT EXISTS idx_library_reservations_student
            ON library_reservations (student_id, status) WHERE student_id IS NOT NULL;

        DROP TRIGGER IF EXISTS trg_audit_library_reservations ON library_reservations;
        CREATE TRIGGER trg_audit_library_reservations
            AFTER INSERT OR UPDATE OR DELETE ON library_reservations
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 2. Inventory & Textbooks Fulfillment Extensions
    # ------------------------------------------------------------------
    op.execute(
        """
        -- 2A. Extend inventory_items
        DO $$
        DECLARE
            r RECORD;
        BEGIN
            FOR r IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'inventory_items'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%item_category%'
            LOOP
                EXECUTE 'ALTER TABLE inventory_items DROP CONSTRAINT ' || quote_ident(r.conname);
            END LOOP;
        END $$;

        ALTER TABLE inventory_items
            ADD COLUMN IF NOT EXISTS item_type VARCHAR(24) NOT NULL DEFAULT 'GENERAL',
            ADD COLUMN IF NOT EXISTS grade_id UUID REFERENCES programs_or_grades(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS subject_id UUID REFERENCES subjects_courses(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS isbn_or_sku VARCHAR(64),
            ADD COLUMN IF NOT EXISTS warehouse_location VARCHAR(120),
            ADD COLUMN IF NOT EXISTS unit_of_measure VARCHAR(32) NOT NULL DEFAULT 'PCS',
            ADD COLUMN IF NOT EXISTS sale_price NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS supplier_vendor_id UUID REFERENCES vendors(id) ON DELETE SET NULL,
            ADD COLUMN IF NOT EXISTS cover_or_photo_url VARCHAR(500),
            ADD COLUMN IF NOT EXISTS spec_sheet_url VARCHAR(500),
            ADD COLUMN IF NOT EXISTS description_en TEXT,
            ADD COLUMN IF NOT EXISTS description_ar TEXT,
            ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

        UPDATE inventory_items
        SET item_type = CASE item_category
                WHEN 'TEXTBOOK' THEN 'TEXTBOOK'
                WHEN 'UNIFORM' THEN 'UNIFORM'
                WHEN 'LAB_ASSET' THEN 'LAB_SUPPLY'
                WHEN 'LAB_SUPPLY' THEN 'LAB_SUPPLY'
                WHEN 'IT_EQUIPMENT' THEN 'IT_EQUIPMENT'
                WHEN 'STATIONERY' THEN 'STATIONERY'
                ELSE 'GENERAL'
            END,
            isbn_or_sku = COALESCE(isbn_or_sku, isbn, sku),
            sale_price = CASE WHEN sale_price = 0 AND unit_price > 0 THEN unit_price ELSE sale_price END;

        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_inventory_items_item_category') THEN
                ALTER TABLE inventory_items
                    ADD CONSTRAINT ck_inventory_items_item_category
                    CHECK (item_category IN (
                        'UNIFORM', 'TEXTBOOK', 'LIBRARY_BOOK', 'LAB_ASSET',
                        'LAB_SUPPLY', 'IT_EQUIPMENT', 'STATIONERY', 'GENERAL'
                    ));
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_inventory_items_item_type') THEN
                ALTER TABLE inventory_items
                    ADD CONSTRAINT ck_inventory_items_item_type
                    CHECK (item_type IN (
                        'TEXTBOOK', 'UNIFORM', 'LAB_SUPPLY', 'IT_EQUIPMENT', 'STATIONERY', 'GENERAL'
                    ));
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_inventory_items_sale_price') THEN
                ALTER TABLE inventory_items
                    ADD CONSTRAINT ck_inventory_items_sale_price CHECK (sale_price >= 0);
            END IF;
        END $$;

        CREATE INDEX IF NOT EXISTS idx_inventory_items_type_grade
            ON inventory_items (campus_id, item_type, grade_id, is_active);
        CREATE INDEX IF NOT EXISTS idx_inventory_items_subject
            ON inventory_items (subject_id) WHERE subject_id IS NOT NULL;

        DROP TRIGGER IF EXISTS trg_audit_inventory_items ON inventory_items;
        CREATE TRIGGER trg_audit_inventory_items
            AFTER INSERT OR UPDATE OR DELETE ON inventory_items
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- 2B. Textbook Kits & Kit Items (per Grade & Academic Year)
        CREATE TABLE IF NOT EXISTS textbook_kits (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            code VARCHAR(50) NOT NULL UNIQUE,
            name_en VARCHAR(200) NOT NULL,
            name_ar VARCHAR(200) NOT NULL,
            grade_id UUID NOT NULL REFERENCES programs_or_grades(id) ON DELETE RESTRICT,
            academic_year_id UUID NOT NULL REFERENCES academic_years(id) ON DELETE RESTRICT,
            description_en TEXT,
            description_ar TEXT,
            is_returnable BOOLEAN NOT NULL DEFAULT TRUE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_textbook_kits_grade_ay
            ON textbook_kits (grade_id, academic_year_id, is_active);

        DROP TRIGGER IF EXISTS trg_audit_textbook_kits ON textbook_kits;
        CREATE TRIGGER trg_audit_textbook_kits
            AFTER INSERT OR UPDATE OR DELETE ON textbook_kits
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        CREATE TABLE IF NOT EXISTS textbook_kit_items (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            kit_id UUID NOT NULL REFERENCES textbook_kits(id) ON DELETE CASCADE,
            inventory_item_id UUID NOT NULL REFERENCES inventory_items(id) ON DELETE RESTRICT,
            quantity_per_student INT NOT NULL DEFAULT 1 CHECK (quantity_per_student >= 1 AND quantity_per_student <= 50),
            is_mandatory BOOLEAN NOT NULL DEFAULT TRUE,
            notes TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (kit_id, inventory_item_id)
        );

        CREATE INDEX IF NOT EXISTS idx_textbook_kit_items_kit
            ON textbook_kit_items (kit_id);

        DROP TRIGGER IF EXISTS trg_audit_textbook_kit_items ON textbook_kit_items;
        CREATE TRIGGER trg_audit_textbook_kit_items
            AFTER INSERT OR UPDATE OR DELETE ON textbook_kit_items
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- 2C. Student Textbook Kit Distributions
        CREATE TABLE IF NOT EXISTS student_kit_distributions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            distribution_no VARCHAR(60) NOT NULL UNIQUE,
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            kit_id UUID NOT NULL REFERENCES textbook_kits(id) ON DELETE RESTRICT,
            academic_year_id UUID NOT NULL REFERENCES academic_years(id) ON DELETE RESTRICT,
            student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            section_id UUID REFERENCES sections(id) ON DELETE SET NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'ISSUED'
                CHECK (status IN ('ISSUED', 'PARTIALLY_RETURNED', 'RETURNED', 'CANCELLED')),
            issue_condition VARCHAR(20) NOT NULL DEFAULT 'NEW'
                CHECK (issue_condition IN ('NEW', 'GOOD', 'WORN', 'DAMAGED', 'LOST')),
            return_condition VARCHAR(20)
                CHECK (return_condition IS NULL OR return_condition IN ('NEW', 'GOOD', 'WORN', 'DAMAGED', 'LOST')),
            items_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            issued_by UUID REFERENCES users(id) ON DELETE SET NULL,
            issued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            returned_by UUID REFERENCES users(id) ON DELETE SET NULL,
            returned_at TIMESTAMPTZ,
            receipt_verification_token VARCHAR(120),
            receipt_pdf_sha256 VARCHAR(64),
            notes TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_student_kit_dist_student_ay
            ON student_kit_distributions (student_id, academic_year_id, status);
        CREATE INDEX IF NOT EXISTS idx_student_kit_dist_kit_section
            ON student_kit_distributions (kit_id, section_id, status);

        DROP TRIGGER IF EXISTS trg_audit_student_kit_distributions ON student_kit_distributions;
        CREATE TRIGGER trg_audit_student_kit_distributions
            AFTER INSERT OR UPDATE OR DELETE ON student_kit_distributions
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

        -- 2D. Immutable Inventory Stock Movements Ledger
        CREATE TABLE IF NOT EXISTS inventory_stock_movements (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            item_id UUID NOT NULL REFERENCES inventory_items(id) ON DELETE RESTRICT,
            campus_id UUID NOT NULL REFERENCES campuses(id) ON DELETE RESTRICT,
            target_campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            movement_type VARCHAR(24) NOT NULL
                CHECK (movement_type IN (
                    'STOCK_IN', 'STOCK_OUT', 'TRANSFER', 'ADJUSTMENT',
                    'STUDENT_ISSUE', 'STUDENT_RETURN'
                )),
            quantity_delta INT NOT NULL CHECK (quantity_delta <> 0),
            balance_after INT NOT NULL,
            unit_cost NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (unit_cost >= 0),
            unit_price NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (unit_price >= 0),
            reference_doc VARCHAR(120),
            reference_student_id UUID REFERENCES students(id) ON DELETE SET NULL,
            distribution_id UUID REFERENCES student_kit_distributions(id) ON DELETE SET NULL,
            notes TEXT,
            actor_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_inv_stock_movements_item_created
            ON inventory_stock_movements (item_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_inv_stock_movements_campus_type
            ON inventory_stock_movements (campus_id, movement_type, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_inv_stock_movements_student
            ON inventory_stock_movements (reference_student_id, created_at DESC)
            WHERE reference_student_id IS NOT NULL;

        CREATE OR REPLACE FUNCTION prevent_inventory_movement_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'inventory_stock_movements is an immutable append-only stock ledger; % is forbidden.', TG_OP;
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_immutable_inventory_stock_movements ON inventory_stock_movements;
        CREATE TRIGGER trg_immutable_inventory_stock_movements
            BEFORE UPDATE OR DELETE ON inventory_stock_movements
            FOR EACH ROW EXECUTE FUNCTION prevent_inventory_movement_mutation();

        DROP TRIGGER IF EXISTS trg_audit_inventory_stock_movements ON inventory_stock_movements;
        CREATE TRIGGER trg_audit_inventory_stock_movements
            AFTER INSERT ON inventory_stock_movements
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )

    # ------------------------------------------------------------------
    # 3. Backfill Phase 4 Role Permissions for Existing Tenants
    # ------------------------------------------------------------------
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (VALUES
            ('operations.library.*'),
            ('operations.inventory.*'),
            ('library.read')
        ) AS p(perm)
        WHERE r.code IN ('PRINCIPAL', 'LIBRARIAN_STORE')
        ON CONFLICT DO NOTHING;

        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (VALUES
            ('operations.library.read'),
            ('library.read'),
            ('portal.library.read'),
            ('portal.library.reserve')
        ) AS p(perm)
        WHERE r.code = 'TEACHER'
        ON CONFLICT DO NOTHING;

        INSERT INTO role_permissions (role_id, permission_code)
        SELECT r.id, p.perm
        FROM roles r
        CROSS JOIN (VALUES
            ('portal.library.read'),
            ('portal.library.reserve'),
            ('portal.textbooks.read')
        ) AS p(perm)
        WHERE r.code IN ('STUDENT', 'PARENT')
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_inventory_stock_movements ON inventory_stock_movements;
        DROP TRIGGER IF EXISTS trg_immutable_inventory_stock_movements ON inventory_stock_movements;
        DROP FUNCTION IF EXISTS prevent_inventory_movement_mutation();
        DROP TABLE IF EXISTS inventory_stock_movements CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_student_kit_distributions ON student_kit_distributions;
        DROP TABLE IF EXISTS student_kit_distributions CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_textbook_kit_items ON textbook_kit_items;
        DROP TABLE IF EXISTS textbook_kit_items CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_textbook_kits ON textbook_kits;
        DROP TABLE IF EXISTS textbook_kits CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_inventory_items ON inventory_items;
        ALTER TABLE inventory_items
            DROP COLUMN IF EXISTS item_type,
            DROP COLUMN IF EXISTS grade_id,
            DROP COLUMN IF EXISTS subject_id,
            DROP COLUMN IF EXISTS isbn_or_sku,
            DROP COLUMN IF EXISTS warehouse_location,
            DROP COLUMN IF EXISTS unit_of_measure,
            DROP COLUMN IF EXISTS sale_price,
            DROP COLUMN IF EXISTS supplier_vendor_id,
            DROP COLUMN IF EXISTS cover_or_photo_url,
            DROP COLUMN IF EXISTS spec_sheet_url,
            DROP COLUMN IF EXISTS description_en,
            DROP COLUMN IF EXISTS description_ar,
            DROP COLUMN IF EXISTS is_active,
            DROP COLUMN IF EXISTS updated_at;

        DROP TRIGGER IF EXISTS trg_audit_library_reservations ON library_reservations;
        ALTER TABLE library_reservations
            DROP COLUMN IF EXISTS copy_id,
            DROP COLUMN IF EXISTS campus_id,
            DROP COLUMN IF EXISTS borrower_type,
            DROP COLUMN IF EXISTS staff_user_id,
            DROP COLUMN IF EXISTS fulfilled_loan_id,
            DROP COLUMN IF EXISTS fulfilled_at,
            DROP COLUMN IF EXISTS cancelled_at,
            DROP COLUMN IF EXISTS notes,
            DROP COLUMN IF EXISTS created_by,
            DROP COLUMN IF EXISTS updated_at;

        DROP TRIGGER IF EXISTS trg_audit_library_copy_loans ON library_copy_loans;
        DROP TABLE IF EXISTS library_copy_loans CASCADE;

        DROP TRIGGER IF EXISTS trg_audit_library_copies ON library_copies;
        ALTER TABLE library_copies
            DROP COLUMN IF EXISTS accession_no,
            DROP COLUMN IF EXISTS aisle_location,
            DROP COLUMN IF EXISTS condition,
            DROP COLUMN IF EXISTS status,
            DROP COLUMN IF EXISTS notes,
            DROP COLUMN IF EXISTS acquired_date,
            DROP COLUMN IF EXISTS updated_at;

        DROP TRIGGER IF EXISTS trg_audit_library_items ON library_items;
        ALTER TABLE library_items
            DROP COLUMN IF EXISTS isbn_13,
            DROP COLUMN IF EXISTS publisher,
            DROP COLUMN IF EXISTS publish_year,
            DROP COLUMN IF EXISTS edition,
            DROP COLUMN IF EXISTS language,
            DROP COLUMN IF EXISTS ddc_call_number,
            DROP COLUMN IF EXISTS cover_image_url,
            DROP COLUMN IF EXISTS digital_file_path,
            DROP COLUMN IF EXISTS digital_mime_type,
            DROP COLUMN IF EXISTS digital_original_filename,
            DROP COLUMN IF EXISTS digital_size_bytes,
            DROP COLUMN IF EXISTS digital_page_count,
            DROP COLUMN IF EXISTS is_downloadable,
            DROP COLUMN IF EXISTS subjects_tags,
            DROP COLUMN IF EXISTS summary_en,
            DROP COLUMN IF EXISTS summary_ar,
            DROP COLUMN IF EXISTS updated_at;

        DROP TRIGGER IF EXISTS trg_audit_library_collections ON library_collections;
        ALTER TABLE library_collections
            DROP COLUMN IF EXISTS description_en,
            DROP COLUMN IF EXISTS description_ar,
            DROP COLUMN IF EXISTS grade_id,
            DROP COLUMN IF EXISTS loan_days_default,
            DROP COLUMN IF EXISTS daily_fine_amount,
            DROP COLUMN IF EXISTS max_loans_per_student,
            DROP COLUMN IF EXISTS is_digital_enabled,
            DROP COLUMN IF EXISTS updated_at;
        """
    )
