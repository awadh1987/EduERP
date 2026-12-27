"""Full ERP AI Package — Dual-Engine Gemini & Self-Hosted Ollama Suite (Phase E5).

Revision ID: 0011_ai_copilot_suite
Revises: 0010_registration_libraries_and_campus_life
Create Date: 2026-12-26 12:45:00.000000

Tables & Security Controls in each tenant database:
  1. ai_tenant_policies     - Per-tenant routing policy (CLOUD_GEMINI, SELF_HOSTED_OLLAMA,
                              EDGE_OLLAMA_ONLY, HYBRID_FALLBACK), quotas, timeouts, PII redaction.
  2. ai_rag_documents       - Tenant-isolated, RBAC/campus-ABAC scoped RAG corpus chunks.
  3. ai_copilot_sessions    - Bilingual Copilot & Student-Safe Socratic Tutor sessions.
  4. ai_copilot_messages    - Messages with citations, provider provenance, and prompt_sha256.
  5. ai_proposed_actions    - Maker-Checker bridge (approval_requests) blocking autonomous mutations.
  6. ai_audit_events        - Append-only AI audit log (provider, model, tenant_id, user_id,
                              prompt_sha256, latency_ms, retrieved_source_ids) + immutability triggers.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0011_ai_copilot_suite"
down_revision: Union[str, None] = "0010_registration_libraries_and_campus_life"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS ai_tenant_policies (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            routing_policy VARCHAR(32) NOT NULL DEFAULT 'HYBRID_FALLBACK'
                CHECK (routing_policy IN (
                    'CLOUD_GEMINI', 'SELF_HOSTED_OLLAMA', 'EDGE_OLLAMA_ONLY', 'HYBRID_FALLBACK'
                )),
            gemini_model VARCHAR(80) NOT NULL DEFAULT 'gemini-helium',
            ollama_model VARCHAR(80) NOT NULL DEFAULT 'qwen2.5:7b-instruct',
            ollama_embed_model VARCHAR(80) NOT NULL DEFAULT 'nomic-embed-text',
            enforce_pii_redaction BOOLEAN NOT NULL DEFAULT TRUE,
            allow_external_egress BOOLEAN NOT NULL DEFAULT TRUE,
            daily_request_quota INT NOT NULL DEFAULT 2500 CHECK (daily_request_quota >= 10),
            daily_token_quota BIGINT NOT NULL DEFAULT 1500000 CHECK (daily_token_quota >= 10000),
            request_timeout_ms INT NOT NULL DEFAULT 15000 CHECK (request_timeout_ms BETWEEN 1000 AND 120000),
            circuit_breaker_threshold INT NOT NULL DEFAULT 5 CHECK (circuit_breaker_threshold BETWEEN 2 AND 50),
            updated_by UUID REFERENCES users(id) ON DELETE SET NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS ai_rag_documents (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            module_scope VARCHAR(32) NOT NULL
                CHECK (module_scope IN (
                    'SIS', 'FINANCE', 'CURRICULA', 'REMOTE_EXAMS',
                    'LIBRARIES', 'CAMPUS_LIFE', 'LMS', 'SYSTEM_OPS'
                )),
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            allowed_roles_json JSONB NOT NULL DEFAULT '["SCHOOL_PRINCIPAL"]'::jsonb,
            confidentiality_level VARCHAR(32) NOT NULL DEFAULT 'STANDARD'
                CHECK (confidentiality_level IN (
                    'STUDENT_SAFE', 'STANDARD', 'FINANCE_RESTRICTED',
                    'RESTRICTED_COUNSELOR', 'SAFEGUARDING_LEAD_ONLY'
                )),
            source_entity_type VARCHAR(64) NOT NULL,
            source_entity_id VARCHAR(120) NOT NULL,
            title_ar VARCHAR(255) NOT NULL,
            title_en VARCHAR(255) NOT NULL,
            content_text TEXT NOT NULL,
            embedding_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS ix_ai_rag_documents_module_campus
            ON ai_rag_documents (module_scope, campus_id);

        CREATE TABLE IF NOT EXISTS ai_copilot_sessions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            campus_id UUID REFERENCES campuses(id) ON DELETE SET NULL,
            assistant_mode VARCHAR(40) NOT NULL DEFAULT 'ERP_COPILOT'
                CHECK (assistant_mode IN (
                    'ERP_COPILOT', 'SOCRATIC_TUTOR', 'CURRICULA_ASSISTANT',
                    'FINANCE_OCR', 'EARLY_WARNING', 'SYSTEM_OPTIMIZER'
                )),
            locale VARCHAR(8) NOT NULL DEFAULT 'ar',
            title VARCHAR(200),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS ai_copilot_messages (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            session_id UUID NOT NULL REFERENCES ai_copilot_sessions(id) ON DELETE CASCADE,
            role VARCHAR(16) NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
            content_text TEXT NOT NULL,
            provider VARCHAR(32),
            model_name VARCHAR(80),
            prompt_sha256 VARCHAR(64),
            citations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            pii_redacted_count INT NOT NULL DEFAULT 0,
            latency_ms INT NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS ai_proposed_actions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            action_type VARCHAR(48) NOT NULL
                CHECK (action_type IN (
                    'BANK_SLIP_OCR_VERIFY', 'INVOICE_OCR_DRAFT',
                    'GRADEBOOK_RUBRIC_DRAFT', 'TIMETABLE_SUBSTITUTION',
                    'EARLY_WARNING_INTERVENTION', 'ANNOUNCEMENT_TRANSLATION'
                )),
            target_module VARCHAR(32) NOT NULL,
            proposed_payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            approval_request_id UUID,
            status VARCHAR(24) NOT NULL DEFAULT 'PENDING_APPROVAL'
                CHECK (status IN ('PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'EXPIRED')),
            requested_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            reviewed_by UUID REFERENCES users(id) ON DELETE SET NULL,
            prompt_sha256 VARCHAR(64) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            reviewed_at TIMESTAMPTZ
        );

        CREATE TABLE IF NOT EXISTS ai_audit_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id VARCHAR(80) NOT NULL,
            user_id UUID REFERENCES users(id) ON DELETE SET NULL,
            provider VARCHAR(32) NOT NULL,
            model VARCHAR(80) NOT NULL,
            routing_policy VARCHAR(32) NOT NULL,
            endpoint_action VARCHAR(64) NOT NULL,
            prompt_sha256 VARCHAR(64) NOT NULL,
            latency_ms INT NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
            tokens_in INT NOT NULL DEFAULT 0 CHECK (tokens_in >= 0),
            tokens_out INT NOT NULL DEFAULT 0 CHECK (tokens_out >= 0),
            pii_redacted_count INT NOT NULL DEFAULT 0 CHECK (pii_redacted_count >= 0),
            redacted_categories_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            retrieved_source_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            maker_checker_required BOOLEAN NOT NULL DEFAULT FALSE,
            blocked_reason VARCHAR(160),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX IF NOT EXISTS ix_ai_audit_events_tenant_created
            ON ai_audit_events (tenant_id, created_at DESC);
        """
    )

    # Append-only audit triggers & immutability safeguard on ai_audit_events and ai_proposed_actions
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_ai_audit_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'ai_audit_events is append-only; UPDATE and DELETE are prohibited.';
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trg_immutable_ai_audit_events ON ai_audit_events;
        CREATE TRIGGER trg_immutable_ai_audit_events
            BEFORE UPDATE OR DELETE ON ai_audit_events
            FOR EACH ROW EXECUTE FUNCTION prevent_ai_audit_mutation();

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'record_row_audit_event') THEN
                DROP TRIGGER IF EXISTS trg_audit_ai_tenant_policies ON ai_tenant_policies;
                CREATE TRIGGER trg_audit_ai_tenant_policies
                    AFTER INSERT OR UPDATE OR DELETE ON ai_tenant_policies
                    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

                DROP TRIGGER IF EXISTS trg_audit_ai_proposed_actions ON ai_proposed_actions;
                CREATE TRIGGER trg_audit_ai_proposed_actions
                    AFTER INSERT OR UPDATE OR DELETE ON ai_proposed_actions
                    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();

                DROP TRIGGER IF EXISTS trg_audit_ai_audit_events ON ai_audit_events;
                CREATE TRIGGER trg_audit_ai_audit_events
                    AFTER INSERT ON ai_audit_events
                    FOR EACH ROW EXECUTE FUNCTION record_row_audit_event();
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_audit_ai_audit_events ON ai_audit_events;
        DROP TRIGGER IF EXISTS trg_audit_ai_proposed_actions ON ai_proposed_actions;
        DROP TRIGGER IF EXISTS trg_audit_ai_tenant_policies ON ai_tenant_policies;
        DROP TRIGGER IF EXISTS trg_immutable_ai_audit_events ON ai_audit_events;
        DROP FUNCTION IF EXISTS prevent_ai_audit_mutation();

        DROP TABLE IF EXISTS ai_audit_events;
        DROP TABLE IF EXISTS ai_proposed_actions;
        DROP TABLE IF EXISTS ai_copilot_messages;
        DROP TABLE IF EXISTS ai_copilot_sessions;
        DROP TABLE IF EXISTS ai_rag_documents;
        DROP TABLE IF EXISTS ai_tenant_policies;
        """
    )
