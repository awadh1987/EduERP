"""Enterprise Multi-Stage Approval Engine Schema & Audit Triggers (Phase E8.1).

Revision ID: 0014_enterprise_approval_engine
Revises: 0013_student_teacher_dossiers
Create Date: 2026-12-26 15:00:00.000000

Adds isolated tenant tables for the configurable multi-stage Approval Engine:
  1. approval_workflows      - Tenant/campus/sector-scoped workflow definitions per entity_type.
  2. approval_workflow_steps - Ordered SEQUENTIAL / PARALLEL_QUORUM stages with role/user targets,
                               SLA hours, escalation roles, and declarative condition_json thresholds.
  3. approval_instances      - Live approval instances tracking status, maker_user_id, campus_id,
                               canonical payload_snapshot_json, tamper-evident payload_sha256,
                               current_step_order, due_at, and executed_at.
  4. approval_step_tasks     - Per-step reviewer tasks, decisions, bilingual remarks, decided_at,
                               idempotency_key uniqueness, and attachment URLs confined to
                               /media/{tenant_slug}/approvals/.
  5. approval_delegations    - Time-bounded out-of-office delegations scoped by workflow/campus.
  6. Append-only row-level audit triggers on approval_workflows, approval_instances,
     approval_step_tasks, and approval_delegations.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0014_enterprise_approval_engine"
down_revision: Union[str, None] = "0013_student_teacher_dossiers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. approval_workflows
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS approval_workflows (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code VARCHAR(64) NOT NULL UNIQUE,
            name_en VARCHAR(180) NOT NULL,
            name_ar VARCHAR(180) NOT NULL,
            description_en TEXT,
            description_ar TEXT,
            entity_type VARCHAR(48) NOT NULL CHECK (
                entity_type IN (
                    'FEE_DISCOUNT',
                    'RECEIPT_VOID',
                    'BANK_RECEIPT_VERIFY',
                    'MANUAL_JOURNAL',
                    'PAYROLL_RUN',
                    'GRADE_PUBLISH',
                    'CURRICULUM_SIGN_OFF',
                    'REMOTE_EXAM_ADJUDICATION',
                    'STAFF_LEAVE',
                    'ADMISSION_OVERRIDE',
                    'DOCUMENT_SIGN',
                    'AI_MUTATION_PROPOSAL'
                )
            ),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            sector_scope VARCHAR(20) NOT NULL DEFAULT 'ALL' CHECK (
                sector_scope IN ('ALL', 'PRIVATE', 'PUBLIC')
            ),
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_approval_workflows_lookup
            ON approval_workflows (entity_type, is_active, campus_id, sector_scope);
        """
    )

    # ------------------------------------------------------------------
    # 2. approval_workflow_steps
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS approval_workflow_steps (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            workflow_id UUID NOT NULL REFERENCES approval_workflows(id) ON DELETE CASCADE,
            step_order INTEGER NOT NULL CHECK (step_order >= 1),
            step_name_en VARCHAR(160) NOT NULL,
            step_name_ar VARCHAR(160) NOT NULL,
            execution_mode VARCHAR(24) NOT NULL DEFAULT 'SEQUENTIAL' CHECK (
                execution_mode IN ('SEQUENTIAL', 'PARALLEL_QUORUM')
            ),
            required_approvals INTEGER NOT NULL DEFAULT 1 CHECK (required_approvals >= 1),
            target_role_code VARCHAR(64),
            target_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            sla_hours INTEGER NOT NULL DEFAULT 24 CHECK (sla_hours >= 1 AND sla_hours <= 8760),
            escalation_role_code VARCHAR(64),
            condition_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            allow_delegation BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_approval_workflow_step_order UNIQUE (workflow_id, step_order),
            CONSTRAINT chk_approval_step_target CHECK (
                target_role_code IS NOT NULL OR target_user_id IS NOT NULL
            )
        );

        CREATE INDEX IF NOT EXISTS idx_approval_workflow_steps_workflow
            ON approval_workflow_steps (workflow_id, step_order ASC);
        """
    )

    # ------------------------------------------------------------------
    # 3. approval_instances
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS approval_instances (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            workflow_id UUID NOT NULL REFERENCES approval_workflows(id) ON DELETE RESTRICT,
            entity_type VARCHAR(48) NOT NULL CHECK (
                entity_type IN (
                    'FEE_DISCOUNT',
                    'RECEIPT_VOID',
                    'BANK_RECEIPT_VERIFY',
                    'MANUAL_JOURNAL',
                    'PAYROLL_RUN',
                    'GRADE_PUBLISH',
                    'CURRICULUM_SIGN_OFF',
                    'REMOTE_EXAM_ADJUDICATION',
                    'STAFF_LEAVE',
                    'ADMISSION_OVERRIDE',
                    'DOCUMENT_SIGN',
                    'AI_MUTATION_PROPOSAL'
                )
            ),
            entity_id VARCHAR(120) NOT NULL,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            maker_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            status VARCHAR(24) NOT NULL DEFAULT 'PENDING' CHECK (
                status IN (
                    'PENDING',
                    'IN_REVIEW',
                    'CHANGES_REQUESTED',
                    'APPROVED',
                    'REJECTED',
                    'CANCELLED',
                    'EXPIRED'
                )
            ),
            payload_snapshot_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            payload_sha256 CHAR(64) NOT NULL,
            current_step_order INTEGER NOT NULL DEFAULT 1 CHECK (current_step_order >= 1),
            resubmission_count INTEGER NOT NULL DEFAULT 0 CHECK (resubmission_count >= 0),
            due_at TIMESTAMPTZ,
            executed_at TIMESTAMPTZ,
            execution_result_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_approval_instances_status_campus
            ON approval_instances (status, campus_id, created_at DESC);

        CREATE INDEX IF NOT EXISTS idx_approval_instances_entity
            ON approval_instances (entity_type, entity_id, created_at DESC);

        CREATE INDEX IF NOT EXISTS idx_approval_instances_maker
            ON approval_instances (maker_user_id, status, created_at DESC);

        CREATE INDEX IF NOT EXISTS idx_approval_instances_due
            ON approval_instances (due_at)
            WHERE status IN ('PENDING', 'IN_REVIEW') AND due_at IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 4. approval_step_tasks
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS approval_step_tasks (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            instance_id UUID NOT NULL REFERENCES approval_instances(id) ON DELETE CASCADE,
            step_id UUID REFERENCES approval_workflow_steps(id) ON DELETE SET NULL,
            step_order INTEGER NOT NULL CHECK (step_order >= 1),
            cycle_number INTEGER NOT NULL DEFAULT 1 CHECK (cycle_number >= 1),
            assigned_role_code VARCHAR(64),
            assigned_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            acted_by_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            delegated_from_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            decision VARCHAR(24) NOT NULL DEFAULT 'PENDING' CHECK (
                decision IN ('PENDING', 'APPROVED', 'REJECTED', 'CHANGES_REQUESTED', 'SKIPPED', 'EXPIRED')
            ),
            remarks_en TEXT,
            remarks_ar TEXT,
            attachment_urls_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            idempotency_key VARCHAR(64),
            decided_at TIMESTAMPTZ,
            due_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS idx_approval_step_tasks_instance_step
            ON approval_step_tasks (instance_id, cycle_number, step_order);

        CREATE INDEX IF NOT EXISTS idx_approval_step_tasks_inbox
            ON approval_step_tasks (decision, assigned_role_code, assigned_user_id);

        CREATE UNIQUE INDEX IF NOT EXISTS uq_approval_step_tasks_idempotency
            ON approval_step_tasks (instance_id, idempotency_key)
            WHERE idempotency_key IS NOT NULL;
        """
    )

    # ------------------------------------------------------------------
    # 5. approval_delegations
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS approval_delegations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            delegator_user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            delegate_user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            workflow_id UUID REFERENCES approval_workflows(id) ON DELETE CASCADE,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            starts_at TIMESTAMPTZ NOT NULL,
            ends_at TIMESTAMPTZ NOT NULL,
            reason_en TEXT,
            reason_ar TEXT,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_by UUID REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT chk_approval_delegation_distinct_users CHECK (
                delegator_user_id <> delegate_user_id
            ),
            CONSTRAINT chk_approval_delegation_window CHECK (
                ends_at > starts_at
            )
        );

        CREATE INDEX IF NOT EXISTS idx_approval_delegations_active_window
            ON approval_delegations (delegate_user_id, is_active, starts_at, ends_at);

        CREATE INDEX IF NOT EXISTS idx_approval_delegations_delegator
            ON approval_delegations (delegator_user_id, is_active, starts_at, ends_at);
        """
    )

    # ------------------------------------------------------------------
    # 6. Append-Only Row-Level Audit Triggers
    # ------------------------------------------------------------------
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event'
            ) THEN
                DROP TRIGGER IF EXISTS trg_audit_approval_workflows ON approval_workflows;
                CREATE TRIGGER trg_audit_approval_workflows
                    AFTER INSERT OR UPDATE OR DELETE ON approval_workflows
                    FOR EACH ROW
                    EXECUTE FUNCTION record_row_audit_event();

                DROP TRIGGER IF EXISTS trg_audit_approval_instances ON approval_instances;
                CREATE TRIGGER trg_audit_approval_instances
                    AFTER INSERT OR UPDATE OR DELETE ON approval_instances
                    FOR EACH ROW
                    EXECUTE FUNCTION record_row_audit_event();

                DROP TRIGGER IF EXISTS trg_audit_approval_step_tasks ON approval_step_tasks;
                CREATE TRIGGER trg_audit_approval_step_tasks
                    AFTER INSERT OR UPDATE OR DELETE ON approval_step_tasks
                    FOR EACH ROW
                    EXECUTE FUNCTION record_row_audit_event();

                DROP TRIGGER IF EXISTS trg_audit_approval_delegations ON approval_delegations;
                CREATE TRIGGER trg_audit_approval_delegations
                    AFTER INSERT OR UPDATE OR DELETE ON approval_delegations
                    FOR EACH ROW
                    EXECUTE FUNCTION record_row_audit_event();
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_approval_delegations ON approval_delegations;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_approval_step_tasks ON approval_step_tasks;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_approval_instances ON approval_instances;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_approval_workflows ON approval_workflows;")
    op.execute("DROP TABLE IF EXISTS approval_delegations CASCADE;")
    op.execute("DROP TABLE IF EXISTS approval_step_tasks CASCADE;")
    op.execute("DROP TABLE IF EXISTS approval_instances CASCADE;")
    op.execute("DROP TABLE IF EXISTS approval_workflow_steps CASCADE;")
    op.execute("DROP TABLE IF EXISTS approval_workflows CASCADE;")
