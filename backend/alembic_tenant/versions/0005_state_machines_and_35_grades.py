"""Master Baseline v2.0 alignment: explicit state-machine CHECKs, approval_requests void linkage, outbox DELIVERED state, and 6-stage/35-grade constraints.

Revision ID: 0005_state_machines_and_35_grades
Revises: 0004_accounting_remediation
Create Date: 2026-08-15 00:00:00
"""
from __future__ import annotations

from alembic import op

revision: str = "0005_state_machines_and_35_grades"
down_revision: str | None = "0004_accounting_remediation"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Student Invoices: Canonical v2.0 States + Void Approval Linkage
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        DECLARE
            c_name TEXT;
        BEGIN
            FOR c_name IN
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'student_invoices'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%status%'
            LOOP
                EXECUTE format('ALTER TABLE student_invoices DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE student_invoices
            ALTER COLUMN status SET DEFAULT 'ISSUED',
            ADD COLUMN IF NOT EXISTS void_approval_request_id UUID REFERENCES approval_requests(id) ON DELETE RESTRICT;

        ALTER TABLE student_invoices
            ADD CONSTRAINT chk_student_invoices_status_v2 CHECK (
                status IN (
                    'DRAFT', 'ISSUED', 'PARTIALLY_PAID', 'PAID', 'VOIDED',
                    'UNPAID', 'PARTIAL', 'OVERDUE', 'CANCELLED'
                )
            );
        """
    )

    # ------------------------------------------------------------------
    # 2. Notification Outbox: Canonical v2.0 States (QUEUED -> SENT -> DELIVERED | FAILED | DEAD_LETTER)
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE notification_outbox
            ADD COLUMN IF NOT EXISTS delivered_at TIMESTAMPTZ;

        DO $$
        DECLARE
            c_name TEXT;
        BEGIN
            FOR c_name IN
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'notification_outbox'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%status%'
            LOOP
                EXECUTE format('ALTER TABLE notification_outbox DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE notification_outbox
            ADD CONSTRAINT chk_notification_outbox_status_v2 CHECK (
                status IN ('QUEUED', 'SENT', 'DELIVERED', 'FAILED', 'DEAD_LETTER')
            );
        """
    )

    # ------------------------------------------------------------------
    # 3. 35 Separated Grades Matrix Constraints (6 Stages + Gender Scope)
    # ------------------------------------------------------------------
    op.execute(
        """
        ALTER TABLE programs_or_grades
            ADD COLUMN IF NOT EXISTS stage_code VARCHAR(30),
            ADD COLUMN IF NOT EXISTS sequence_order INT NOT NULL DEFAULT 0;

        DO $$
        DECLARE
            c_name TEXT;
        BEGIN
            FOR c_name IN
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'programs_or_grades'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%stage_code%'
            LOOP
                EXECUTE format('ALTER TABLE programs_or_grades DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE programs_or_grades
            ADD CONSTRAINT chk_programs_stage_code_v2 CHECK (
                stage_code IS NULL OR stage_code IN ('PRE_K', 'PRIMARY', 'PREP', 'SECONDARY', 'COLLEGE', 'POSTGRAD')
            );

        ALTER TABLE sections
            ADD COLUMN IF NOT EXISTS gender_scope VARCHAR(16) NOT NULL DEFAULT 'MIXED';

        DO $$
        DECLARE
            c_name TEXT;
        BEGIN
            FOR c_name IN
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'sections'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%gender_scope%'
            LOOP
                EXECUTE format('ALTER TABLE sections DROP CONSTRAINT IF EXISTS %I', c_name);
            END LOOP;
        END $$;

        ALTER TABLE sections
            ADD CONSTRAINT chk_sections_gender_scope_v2 CHECK (
                gender_scope IN ('MALE', 'FEMALE', 'MIXED')
            );
        """
    )

    # ------------------------------------------------------------------
    # 4. Audit Trigger on approval_requests (Maker-Checker Immutability)
    # ------------------------------------------------------------------
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_approval_requests ON approval_requests;
        CREATE TRIGGER trg_audit_approval_requests
            AFTER INSERT OR UPDATE OR DELETE ON approval_requests
            FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_approval_requests ON approval_requests;
        ALTER TABLE sections DROP CONSTRAINT IF EXISTS chk_sections_gender_scope_v2;
        ALTER TABLE programs_or_grades DROP CONSTRAINT IF EXISTS chk_programs_stage_code_v2;
        ALTER TABLE notification_outbox DROP CONSTRAINT IF EXISTS chk_notification_outbox_status_v2;
        ALTER TABLE notification_outbox DROP COLUMN IF EXISTS delivered_at;
        ALTER TABLE student_invoices DROP CONSTRAINT IF EXISTS chk_student_invoices_status_v2;
        ALTER TABLE student_invoices DROP COLUMN IF EXISTS void_approval_request_id;
        """
    )
