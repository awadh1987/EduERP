"""FastAPI Router for Dual-Engine Educational AI Copilot & Assistants (/api/v1/ai/*).

Phase E5 + Phase P17 Additive ADK-Style Upgrade:
  - 100% backwards-compatible with all existing `/api/v1/ai/*` endpoints & payloads
  - Tenant-isolated DB sessions (`get_tenant_db`, PgBouncer statement_cache_size=0)
  - `enabled_modules` feature gating (`ai` / `ai_copilot`)
  - Strict RBAC Context Firewalls (STUDENT / PARENT / TEACHER never see unauthorized
    institution-wide finance, payroll, or another student's data)
  - Deterministic separation between READ_ONLY_QUERY/NAVIGATION and approval-gated
    MUTATION_PROPOSAL cards (`requires_confirmation: True`, zero unapproved writes)
  - Maker-Checker (`approval_requests` / `approval_instances`) + immutable `audit_logs`
  - Mandatory pre-egress PII redaction before external Gemini calls
  - Multi-turn conversation session memory scoped strictly by `(tenant_id, user_id, session_id)`
  - Voice-to-Intent (Gemini multimodal audio STT + transcript routing)
  - Multimodal Document Assist (tuition receipt / student ID / syllabus draft extraction)
  - Platform Super-Admin control-plane AI router (`/api/v1/super-admin/ai/copilot/query`)
"""
from __future__ import annotations

import base64
import json
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing_gate import enforce_ai_token_quota_for_tenant
from app.core.security import AuthenticatedUser, get_current_user, has_permission, require_permission
from app.core.tenancy import ControlSessionLocal, TenantContext, get_tenant_db, resolve_tenant, settings
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin
from app.modules.ai.intent_engine import (
    ADMIN_FINANCE_ROLES,
    classify_caller_scope,
    classify_educational_intent,
    gather_role_scoped_educational_context,
    gather_super_admin_fleet_context,
    get_sector_terminology,
    get_smart_starter_prompts,
)
from app.modules.ai.privacy_and_guardrails import (
    AutonomousMutationBlockedError,
    DirectSQLBlockedError,
    build_ai_audit_record,
    compute_prompt_sha256,
    enforce_ai_execution_guardrails,
    redact_pii_before_egress,
)
from app.modules.ai.providers import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_OLLAMA_MODEL,
    AICircuitOpenError,
    AIExternalEgressBlockedError,
    AIQuotaExceededError,
    AIRequest,
    AIRoutingPolicy,
    DualEngineAIRouter,
    TenantAIPolicyConfig,
)
from app.modules.ai.rag_and_assistants import (
    ACADEMIC_STAFF_ROLES,
    FINANCE_ROLES,
    SUPER_ADMIN_ROLES,
    ScopedRAGDocument,
    assert_ai_module_enabled,
    assert_ai_role_allowed,
    build_bloom_questions_draft,
    build_proctoring_triage_summary,
    build_student_socratic_hint,
    compute_early_warning_scores,
    extract_bank_slip_for_maker_checker,
    parse_nl_report_filters,
    retrieve_scoped_rag_documents,
)
from app.modules.ai.session_memory import (
    append_session_turn,
    delete_user_session,
    ensure_copilot_session,
    get_pending_proposal,
    get_user_session_messages,
    list_user_sessions,
    load_session_history,
    store_pending_proposal,
    update_pending_proposal_status,
)
from app.modules.ai.tts_service import (
    TTSEdgeOnlyError,
    TTSSynthesisError,
    synthesize_speech,
)

ai_router = APIRouter(prefix="/api/v1/ai", tags=["AI Copilot & Dual-Engine Assistants"])
super_admin_ai_router = APIRouter(
    prefix="/api/v1/super-admin/ai",
    tags=["Platform Super-Admin AI Copilot"],
)
_SHARED_AI_ROUTER = DualEngineAIRouter()

COPILOT_ALLOWED_ROLES: frozenset[str] = frozenset(
    {
        "SUPER_ADMIN",
        "SCHOOL_ADMIN",
        "UNIVERSITY_ADMIN",
        "SCHOOL_PRINCIPAL",
        "PRINCIPAL",
        "ADMIN",
        "OWNER",
        "ACCOUNTANT",
        "FINANCE_MANAGER",
        "REGISTRAR",
        "HR_MANAGER",
        "TEACHER",
        "LECTURER",
        "INSTRUCTOR",
        "ACADEMIC_COORDINATOR",
        "STUDENT",
        "PARENT",
        "GUARDIAN",
        "LIBRARIAN_STORE",
        "TRANSPORT_MANAGER",
        "NURSE_DOCTOR",
        "MINISTRY_AUDITOR",
    }
)

_ALLOWED_MULTIMODAL_MIMES: frozenset[str] = frozenset(
    {"image/jpeg", "image/jpg", "image/png", "image/webp", "application/pdf"}
)
_ALLOWED_AUDIO_MIMES: frozenset[str] = frozenset(
    {
        "audio/webm",
        "audio/ogg",
        "audio/wav",
        "audio/x-wav",
        "audio/mp3",
        "audio/mpeg",
        "audio/mp4",
        "audio/m4a",
        "audio/aac",
    }
)
_MAX_UPLOAD_BYTES = 6 * 1024 * 1024


def _require_copilot_user(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    if has_permission(current_user.permissions or [], "ai.copilot.use"):
        return current_user
    roles_upper = {str(r).strip().upper() for r in (current_user.roles or [])}
    if roles_upper & COPILOT_ALLOWED_ROLES:
        return current_user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Missing required permission: ai.copilot.use",
    )


# ------------------------------------------------------------------
# Request Payloads
# ------------------------------------------------------------------
class AIPolicyUpdatePayload(BaseModel):
    routing_policy: Literal["CLOUD_GEMINI", "SELF_HOSTED_OLLAMA", "EDGE_OLLAMA_ONLY", "HYBRID_FALLBACK"]
    gemini_model: str = Field(default_factory=lambda: os.getenv("GEMINI_DEFAULT_MODEL", DEFAULT_GEMINI_MODEL), max_length=80)
    ollama_model: str = Field(default_factory=lambda: os.getenv("OLLAMA_DEFAULT_MODEL", DEFAULT_OLLAMA_MODEL), max_length=80)
    daily_request_quota: int = Field(default=2500, ge=10, le=100000)
    daily_token_quota: int = Field(default=1_500_000, ge=10_000, le=100_000_000)
    request_timeout_ms: int = Field(default=15_000, ge=1_000, le=120_000)


class CopilotQueryPayload(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=4000)
    module_scope: str | None = None
    locale: Literal["ar", "en"] = "ar"
    requested_action: str | None = None
    session_id: str | None = None
    conversation_history: list[dict[str, str]] | None = None
    input_mode: Literal["text", "voice"] = "text"


class ConfirmProposalPayload(BaseModel):
    proposal_id: str = Field(..., min_length=4, max_length=120)
    decision: Literal["CONFIRM", "REJECT"]
    note: str | None = Field(default=None, max_length=500)
    edited_payload: dict[str, Any] | None = None


class CurriculaDraftPayload(BaseModel):
    subject_name: str = Field(..., min_length=2, max_length=140)
    grade_code: str = Field(..., min_length=2, max_length=24)
    bloom_level: str = Field(default="APPLY")
    question_count: int = Field(default=3, ge=1, le=10)
    locale: Literal["ar", "en"] = "ar"


class BankSlipOCRPayload(BaseModel):
    ocr_text: str = Field(..., min_length=4, max_length=8000)
    media_asset_url: str = Field(..., min_length=5, max_length=500)
    currency_code: str = Field(default="YER", max_length=8)


class EarlyWarningPayload(BaseModel):
    students: list[dict[str, Any]] = Field(..., min_length=1, max_length=500)


class ProctoringTriagePayload(BaseModel):
    exam_attempt_id: str = Field(..., min_length=2, max_length=80)
    events: list[dict[str, Any]] = Field(default_factory=list)


class SocraticTutorPayload(BaseModel):
    course_code: str = Field(..., min_length=2, max_length=48)
    question: str = Field(..., min_length=2, max_length=2000)
    locale: Literal["ar", "en"] = "ar"


class TranslatePayload(BaseModel):
    text: str = Field(..., min_length=2, max_length=4000)
    source_locale: Literal["ar", "en"] = "ar"
    target_locale: Literal["ar", "en"] = "en"


class NLReportFilterPayload(BaseModel):
    query: str = Field(..., min_length=2, max_length=1000)


class SuperAdminCopilotPayload(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=4000)
    locale: Literal["ar", "en"] = "ar"
    conversation_history: list[dict[str, str]] | None = None


class CopilotTTSPayload(BaseModel):
    text: str = Field(..., min_length=1, max_length=6000)
    dialect: Literal["ar-YE", "ar-SA", "en-US"] | None = None
    voice_gender: Literal["FEMALE", "MALE"] = "FEMALE"


def _policy_from_tenant(tenant: TenantContext) -> TenantAIPolicyConfig:
    env_policy_raw = (os.getenv("AI_DEFAULT_ROUTING_POLICY") or "").strip().upper()
    env_policy: AIRoutingPolicy | None = None
    if env_policy_raw in {p.value for p in AIRoutingPolicy}:
        env_policy = AIRoutingPolicy(env_policy_raw)
    return TenantAIPolicyConfig(
        tenant_id=tenant.tenant_id,
        institution_sector=tenant.institution_sector,
        edge_mode=bool(settings.EDGE_MODE),
        routing_policy=None if (tenant.institution_sector or "").upper() == "PUBLIC" else env_policy,
        gemini_model=os.getenv("GEMINI_DEFAULT_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL,
        ollama_model=os.getenv("OLLAMA_DEFAULT_MODEL", DEFAULT_OLLAMA_MODEL).strip() or DEFAULT_OLLAMA_MODEL,
    )


def _is_live_gemini_configured() -> bool:
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


async def _load_effective_tenant_policy(tenant: TenantContext, db: AsyncSession) -> TenantAIPolicyConfig:
    cfg = _policy_from_tenant(tenant)
    try:
        row = (
            await db.execute(
                text(
                    """
                    SELECT routing_policy, enforce_pii_redaction, gemini_model, ollama_model,
                           daily_request_quota, daily_token_quota, request_timeout_ms
                    FROM ai_tenant_policies
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()
        if row:
            raw_rp = str(row.get("routing_policy") or "").strip().upper()
            if raw_rp in {p.value for p in AIRoutingPolicy}:
                cfg.routing_policy = AIRoutingPolicy(raw_rp)
            if row.get("enforce_pii_redaction") is not None:
                cfg.enforce_pii_redaction = bool(row["enforce_pii_redaction"])
            if row.get("gemini_model"):
                cfg.gemini_model = str(row["gemini_model"])
            if row.get("ollama_model"):
                cfg.ollama_model = str(row["ollama_model"])
            if row.get("daily_request_quota"):
                cfg.daily_request_quota = int(row["daily_request_quota"])
            if row.get("daily_token_quota"):
                cfg.daily_token_quota = int(row["daily_token_quota"])
            if row.get("request_timeout_ms"):
                cfg.request_timeout_ms = int(row["request_timeout_ms"])
    except Exception:
        pass
    return cfg


def _build_tts_http_response(res: Any) -> Response:
    return Response(
        content=res.audio_bytes,
        media_type=res.mime_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-TTS-Provider": res.provider,
            "X-TTS-Voice": res.voice,
            "X-TTS-Cache": res.cache_status,
            "X-TTS-Dialect": res.dialect,
            "X-TTS-PII-Redacted": str(res.pii_redacted_count),
        },
    )


def _safe_uuid_or_new(raw: str | None) -> str:
    if raw:
        try:
            return str(UUID(str(raw).strip()))
        except (ValueError, TypeError):
            pass
    return str(uuid4())


async def _persist_ai_audit(db: AsyncSession, audit: dict[str, Any]) -> None:
    await db.execute(
        text(
            """
            INSERT INTO ai_audit_events (
                tenant_id, user_id, provider, model, routing_policy, endpoint_action,
                prompt_sha256, latency_ms, tokens_in, tokens_out, pii_redacted_count,
                redacted_categories_json, retrieved_source_ids_json,
                maker_checker_required, blocked_reason
            ) VALUES (
                :tid, CAST(:uid AS uuid), :provider, :model, :policy, :action,
                :sha, :lat, :tin, :tout, :pii_cnt,
                CAST(:pii_cats AS jsonb), CAST(:srcs AS jsonb),
                :mc_req, :blocked
            )
            """
        ),
        {
            "tid": audit["tenant_id"],
            "uid": audit["user_id"],
            "provider": audit["provider"],
            "model": audit["model"],
            "policy": audit["routing_policy"],
            "action": audit["endpoint_action"],
            "sha": audit["prompt_sha256"],
            "lat": audit["latency_ms"],
            "tin": audit["tokens_in"],
            "tout": audit["tokens_out"],
            "pii_cnt": audit["pii_redacted_count"],
            "pii_cats": json.dumps(audit["redacted_categories"]),
            "srcs": json.dumps(audit["retrieved_source_ids"]),
            "mc_req": audit["maker_checker_required"],
            "blocked": audit["blocked_reason"],
        },
    )


def _build_deterministic_summary(
    *,
    school_name: str,
    locale: str,
    caller_scope: str,
    kpi_cards: list[dict[str, Any]],
    context_data: dict[str, Any],
) -> str:
    is_ar = locale != "en"
    if kpi_cards:
        lines = [f"• {c['label']}: {c['value']}" for c in kpi_cards[:6]]
        header = (
            f"ملخص مباشر من قاعدة بيانات {school_name}:"
            if is_ar
            else f"Live summary from {school_name}:"
        )
        return header + "\n" + "\n".join(lines)
    if caller_scope == "STUDENT":
        prof = context_data.get("my_student_profile") or {}
        if is_ar:
            return (
                f"ملخصك الشخصي في {school_name}: "
                f"الرصيد المستحق {prof.get('invoice_balance_due', 0):,.0f}، "
                f"المعدل {prof.get('avg_marks', 0)}%، "
                f"مقاعد الاختبارات ({len(prof.get('exam_seats') or [])})."
            )
        return (
            f"Your personal summary at {school_name}: "
            f"Balance due {prof.get('invoice_balance_due', 0):,.0f}, "
            f"Avg marks {prof.get('avg_marks', 0)}%, "
            f"Exam seats ({len(prof.get('exam_seats') or [])})."
        )
    enr = context_data.get("enrollment") or {}
    if is_ar:
        return (
            f"ملخص مباشر من قاعدة بيانات {school_name}: "
            f"الطلاب النشطون ({enr.get('active_students', 0)})، "
            f"الكادر ({enr.get('active_staff', 0)})، "
            f"طلبات القبول المفتوحة ({enr.get('open_admissions', 0)})، "
            f"الاعتمادات المعلّقة ({enr.get('pending_approvals', 0)})."
        )
    return (
        f"Live DB snapshot for {school_name}: "
        f"Active Students={enr.get('active_students', 0)}, "
        f"Active Staff={enr.get('active_staff', 0)}, "
        f"Open Admissions={enr.get('open_admissions', 0)}, "
        f"Pending Approvals={enr.get('pending_approvals', 0)}."
    )


async def _execute_copilot_query(
    *,
    body: CopilotQueryPayload,
    tenant: TenantContext,
    current_user: AuthenticatedUser,
    db: AsyncSession,
    endpoint_action: str = "copilot_query",
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    await enforce_ai_token_quota_for_tenant(tenant.tenant_id, db, requested_tokens=max(1, len(body.prompt) // 4))

    cfg = _policy_from_tenant(tenant)
    effective = cfg.effective_routing_policy()
    caller_scope = classify_caller_scope(current_user.roles)
    starter_prompts = get_smart_starter_prompts(tenant.institution_type, caller_scope, body.locale)

    try:
        guard = enforce_ai_execution_guardrails(
            body.prompt,
            requested_action=body.requested_action,
            allow_maker_checker_draft=True,
        )
    except (DirectSQLBlockedError, AutonomousMutationBlockedError) as exc:
        audit = build_ai_audit_record(
            provider="GUARDRAIL",
            model="policy-enforcer",
            routing_policy=effective.value,
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            endpoint_action=endpoint_action,
            prompt_text=body.prompt,
            latency_ms=int((time.perf_counter() - started) * 1000),
            blocked_reason=str(exc)[:150],
        )
        await _persist_ai_audit(db, audit)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    # Ensure user-scoped multi-turn session
    try:
        session_id = await ensure_copilot_session(
            db,
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            session_id=body.session_id,
            locale=body.locale,
            title=body.prompt[:80],
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to another user's AI Copilot session.",
        ) from exc

    persisted_history = await load_session_history(
        db,
        tenant_id=tenant.tenant_id,
        user_id=current_user.user_id,
        session_id=session_id,
        limit=8,
    )
    history = persisted_history if persisted_history else (body.conversation_history or [])[-8:]

    # Load tenant-scoped RAG rows (isolated by DB-per-tenant + RBAC/ABAC filter)
    student_safe = caller_scope in {"STUDENT", "PARENT"}
    rows = (
        await db.execute(
            text(
                """
                SELECT source_entity_id, module_scope, campus_id::text AS campus_id,
                       allowed_roles_json, confidentiality_level, title_ar, title_en, content_text
                FROM ai_rag_documents
                LIMIT 100
                """
            )
        )
    ).mappings().all()

    corpus = [
        ScopedRAGDocument(
            source_id=str(r["source_entity_id"]),
            tenant_id=tenant.tenant_id,
            module_scope=str(r["module_scope"]),
            campus_id=r["campus_id"],
            allowed_roles=tuple(r["allowed_roles_json"] or ["SCHOOL_PRINCIPAL"]),
            confidentiality_level=str(r["confidentiality_level"]),
            title_ar=str(r["title_ar"]),
            title_en=str(r["title_en"]),
            content=str(r["content_text"]),
            route_hint=f"/dashboard?module={str(r['module_scope']).lower()}",
        )
        for r in rows
    ]

    citations = retrieve_scoped_rag_documents(
        corpus=corpus,
        tenant_id=tenant.tenant_id,
        user_roles=current_user.roles,
        user_campus_ids=current_user.campus_ids,
        has_all_campus_access=current_user.has_all_campus_access,
        query=body.prompt,
        module_filter=body.module_scope,
        student_safe_only=student_safe,
    )
    redacted = redact_pii_before_egress(body.prompt)

    intent = classify_educational_intent(body.prompt, caller_scope, locale=body.locale)
    school_name = (
        tenant.branding_config.get("brand_name_ar" if body.locale == "ar" else "brand_name_en")
        or tenant.name_ar
        if body.locale == "ar"
        else (tenant.branding_config.get("brand_name_en") or tenant.name_en or tenant.slug)
    ) or tenant.slug

    # --- A. Strict RBAC Context Firewall refusal (zero unauthorized figures leaked) ---
    if intent.rbac_firewall_triggered:
        refusal = intent.firewall_reason_ar if body.locale == "ar" else intent.firewall_reason_en
        safe_actions = (
            [
                {"id": "nav-portal-acad", "kind": "portal_tab", "label": "درجاتي وجدولي" if body.locale == "ar" else "My Grades & Schedule", "target": "academics"},
                {"id": "nav-portal-affairs", "kind": "portal_tab", "label": "إخلاء الطرف" if body.locale == "ar" else "My Clearance", "target": "student_affairs"},
                {"id": "nav-portal-fin", "kind": "portal_tab", "label": "رصيدي الشخصي" if body.locale == "ar" else "My Fee Balance", "target": "finance"},
            ]
            if caller_scope in {"STUDENT", "PARENT"}
            else [
                {"id": "nav-lms", "kind": "module", "label": "مقرراتي (LMS)" if body.locale == "ar" else "My Courses (LMS)", "target": "online_learning"},
                {"id": "nav-timetable", "kind": "module", "label": "جدولي التدريسي" if body.locale == "ar" else "My Timetable", "target": "timetable"},
            ]
        )
        audit = build_ai_audit_record(
            provider="RBAC_FIREWALL",
            model="context-firewall-p17",
            routing_policy=effective.value,
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            endpoint_action=endpoint_action,
            prompt_text=body.prompt,
            latency_ms=int((time.perf_counter() - started) * 1000),
            retrieved_source_ids=[],
            pii_redacted_count=redacted.redaction_count,
            redacted_categories=redacted.redacted_categories,
            blocked_reason="RBAC_CONTEXT_FIREWALL",
        )
        await _persist_ai_audit(db, audit)
        await append_session_turn(
            db,
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            session_id=session_id,
            user_text=body.prompt,
            assistant_text=refusal,
            provider="RBAC_FIREWALL",
            model="context-firewall-p17",
            prompt_sha256=audit["prompt_sha256"],
            citations=[],
            pii_redacted_count=redacted.redaction_count,
            latency_ms=audit["latency_ms"],
        )
        await db.commit()
        return {
            "answer": refusal,
            "provider": "RBAC_FIREWALL",
            "model": "context-firewall-p17",
            "routing_policy": effective.value,
            "latency_ms": audit["latency_ms"],
            "pii_redacted_count": redacted.redaction_count,
            "citations": [],
            "maker_checker_required": False,
            "autonomous_commit_blocked": False,
            "rbac_blocked": True,
            "configuration_required": False,
            "prompt_sha256": audit["prompt_sha256"],
            "session_id": session_id,
            "intent_category": intent.intent_category,
            "intent_code": intent.intent_code,
            "role_scope": caller_scope,
            "institution_type": tenant.institution_type,
            "kpi_cards": [],
            "structured_tables": [],
            "suggested_actions": safe_actions,
            "pending_action": None,
            "starter_prompts": starter_prompts,
            "input_mode": body.input_mode,
        }

    # --- B. Approval-Gated Mutation Proposals (ZERO unapproved DB writes) ---
    if guard["maker_checker_required"] or intent.intent_category == "MUTATION_PROPOSAL":
        spec = intent.proposal_spec or {
            "action_kind": "FINANCIAL_OR_GRADE_MUTATION",
            "target_module": (body.module_scope or "APPROVALS").upper(),
            "target_table": "approval_requests",
            "target_endpoint": "/api/v1/approvals",
            "risk_level": "HIGH",
            "title_ar": "طلب اعتماد عملية حساسة (Maker-Checker)",
            "title_en": "Sensitive Action Approval Proposal (Maker-Checker)",
            "summary_ar": "تم حظر التنفيذ التلقائي وتجهيز بطاقة اقتراح بانتظار تأكيدك الصريح.",
            "summary_en": "Autonomous execution is blocked. A proposal card has been staged awaiting your explicit confirmation.",
            "preview_payload": {
                "requested_action": body.requested_action or "copilot_mutation_draft",
                "module_scope": body.module_scope or "general",
                "instruction": redacted.sanitized_text[:180],
            },
            "allowed_scopes": ["ADMIN_FINANCE", "TEACHER"],
        }
        proposal_id = await store_pending_proposal(
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            proposal={
                **spec,
                "prompt_sha256": compute_prompt_sha256(body.prompt),
                "locale": body.locale,
            },
        )
        pending_action_card = {
            "proposal_id": proposal_id,
            "action_kind": spec["action_kind"],
            "title": spec["title_ar"] if body.locale == "ar" else spec["title_en"],
            "summary": spec["summary_ar"] if body.locale == "ar" else spec["summary_en"],
            "target_module": spec["target_module"],
            "target_endpoint": spec["target_endpoint"],
            "target_queue": "approval_requests",
            "risk_level": spec["risk_level"],
            "requires_confirmation": True,
            "preview_payload": spec["preview_payload"],
            "status": "PENDING_CONFIRMATION",
        }

        audit = build_ai_audit_record(
            provider="MAKER_CHECKER_GATE",
            model=cfg.ollama_model if effective == AIRoutingPolicy.EDGE_OLLAMA_ONLY else cfg.gemini_model,
            routing_policy=effective.value,
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            endpoint_action=endpoint_action,
            prompt_text=body.prompt,
            latency_ms=int((time.perf_counter() - started) * 1000),
            retrieved_source_ids=[c["source_id"] for c in citations],
            pii_redacted_count=redacted.redaction_count,
            redacted_categories=redacted.redacted_categories,
            maker_checker_required=True,
        )
        await _persist_ai_audit(db, audit)

        # Preserve legacy Phase E8.2 `AI_MUTATION_PROPOSAL` approval_instances routing
        # for explicit legacy autonomous mutation calls (`guard["maker_checker_required"]`).
        approval_instance_id: str | None = None
        if guard["maker_checker_required"]:
            ai_wf = (
                await db.execute(
                    text(
                        """
                        SELECT w.id::text AS wf_id, s.step_order, s.sla_hours
                        FROM approval_workflows w
                        JOIN approval_workflow_steps s ON s.workflow_id = w.id
                        WHERE w.entity_type = 'AI_MUTATION_PROPOSAL' AND w.is_active = TRUE
                        ORDER BY s.step_order ASC
                        LIMIT 1
                        """
                    )
                )
            ).mappings().first()
            if ai_wf:
                from app.modules.approvals.service import compute_payload_sha256

                proposal_payload = {
                    "requested_action": body.requested_action or "copilot_mutation_draft",
                    "module_scope": body.module_scope or "general",
                    "prompt_sha256": audit["prompt_sha256"],
                    "locale": body.locale,
                }
                inst_row = (
                    await db.execute(
                        text(
                            """
                            INSERT INTO approval_instances (
                                workflow_id, entity_type, entity_id, maker_user_id,
                                status, payload_snapshot_json, payload_sha256,
                                current_step_order, due_at
                            )
                            VALUES (
                                CAST(:wf_id AS uuid), 'AI_MUTATION_PROPOSAL', :eid,
                                CAST(:maker_id AS uuid), 'PENDING',
                                CAST(:payload_json AS jsonb), :payload_sha256,
                                :step_order, :due_at
                            )
                            RETURNING id::text
                            """
                        ),
                        {
                            "wf_id": ai_wf["wf_id"],
                            "eid": audit["prompt_sha256"][:36],
                            "maker_id": current_user.user_id,
                            "payload_json": json.dumps(proposal_payload),
                            "payload_sha256": compute_payload_sha256(proposal_payload),
                            "step_order": int(ai_wf["step_order"]),
                            "due_at": datetime.now(timezone.utc) + timedelta(hours=int(ai_wf["sla_hours"])),
                        },
                    )
                ).scalar_one_or_none()
                approval_instance_id = str(inst_row) if inst_row else None

        answer_text = (
            (
                "تم حظر التنفيذ التلقائي لأي تعديل مالي أو أكاديمي. تم تجهيز مسودة إجراء وإرسالها إلى محرك الاعتماد متعدد المراحل (Maker-Checker)."
                if guard["maker_checker_required"]
                else f"تم إعداد بطاقة اقتراح إجراء: «{pending_action_card['title']}». لم يتم تنفيذ أي تعديل في قاعدة البيانات بعد — اضغط **تأكيد وإرسال للاعتماد** للمتابعة عبر بوابة Maker-Checker أو **رفض** للإلغاء."
            )
            if body.locale == "ar"
            else (
                "Autonomous financial, gradebook, or enrollment mutations are blocked. A draft proposal has been routed to the Multi-Stage Approval Engine (AI_MUTATION_PROPOSAL)."
                if guard["maker_checker_required"]
                else f"Prepared an approval-gated action proposal: '{pending_action_card['title']}'. Zero database changes have been made yet — click **Confirm & Submit to Maker-Checker** to proceed or **Reject** to cancel."
            )
        )

        await append_session_turn(
            db,
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            session_id=session_id,
            user_text=body.prompt,
            assistant_text=answer_text,
            provider="MAKER_CHECKER_GATE",
            model="approval-gate-p17",
            prompt_sha256=audit["prompt_sha256"],
            citations=citations,
            pii_redacted_count=redacted.redaction_count,
            latency_ms=audit["latency_ms"],
        )
        await db.commit()
        return {
            "answer": answer_text,
            "provider": "MAKER_CHECKER_GATE",
            "model": "approval-gate-p17",
            "citations": citations,
            "maker_checker_required": True,
            "autonomous_commit_blocked": True,
            "approval_instance_id": approval_instance_id,
            "routing_policy": effective.value,
            "latency_ms": audit["latency_ms"],
            "pii_redacted_count": redacted.redaction_count,
            "prompt_sha256": audit["prompt_sha256"],
            "session_id": session_id,
            "intent_category": "MUTATION_PROPOSAL",
            "intent_code": spec["action_kind"],
            "role_scope": caller_scope,
            "institution_type": tenant.institution_type,
            "kpi_cards": [],
            "structured_tables": [],
            "suggested_actions": [],
            "pending_action": pending_action_card,
            "starter_prompts": starter_prompts,
            "input_mode": body.input_mode,
        }

    # --- C. Live RBAC-Scoped Read-Only / Navigation Context + Dual-Engine LLM ---
    scoped_ctx = await gather_role_scoped_educational_context(
        db,
        tenant=tenant,
        user=current_user,
        intent=intent,
        prompt=body.prompt,
        locale=body.locale,
        history=history,
    )
    terms = get_sector_terminology(tenant.institution_type, body.locale)
    rag_context_lines = [
        f"- [{c['source_id']}] {c.get('title_en') or c.get('title_ar')}: {c.get('snippet', '')}"
        for c in citations[:5]
    ]
    system_prompt = (
        f"You are the bilingual Educational ERP Copilot for '{school_name}' "
        f"(slug: {tenant.slug}, type: {tenant.institution_type}, sector: {tenant.institution_sector}). "
        f"Use native {terms['institution_label']} terminology ({terms['learner_plural']}, {terms['instructor_plural']}, {terms['course_label']}). "
        "NEVER use wholesale, retail, commercial trading, or inventory-invoice terminology outside the educational campus store. "
        f"Caller role scope: {caller_scope}. Only reference facts present in the authorized live JSON snapshot below; never fabricate numbers. "
        f"Respond concisely and clearly in {'Arabic (RTL)' if body.locale == 'ar' else 'English (LTR)'}.\n"
        f"AUTHORIZED LIVE DB SNAPSHOT:\n{json.dumps(scoped_ctx['context_data'], ensure_ascii=False, default=str)}\n"
        + ("Cited tenant documents:\n" + "\n".join(rag_context_lines) if rag_context_lines else "No RAG documents matched.")
    )

    try:
        ai_res = await _SHARED_AI_ROUTER.invoke(
            policy=cfg,
            user_id=current_user.user_id,
            req=AIRequest(
                prompt=body.prompt,
                system_instruction=system_prompt,
                locale=body.locale,
                endpoint_action=endpoint_action,
                retrieved_source_ids=[c["source_id"] for c in citations],
                conversation_history=history,
            ),
        )
        assert ai_res.audit_record is not None
        await _persist_ai_audit(db, ai_res.audit_record)
        await append_session_turn(
            db,
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            session_id=session_id,
            user_text=body.prompt,
            assistant_text=ai_res.text,
            provider=ai_res.provider,
            model=ai_res.model,
            prompt_sha256=ai_res.audit_record["prompt_sha256"],
            citations=citations,
            pii_redacted_count=ai_res.pii_redacted_count,
            latency_ms=ai_res.latency_ms,
        )
        await db.commit()
        return {
            "answer": ai_res.text,
            "provider": ai_res.provider,
            "model": ai_res.model,
            "routing_policy": ai_res.routing_policy,
            "latency_ms": ai_res.latency_ms,
            "pii_redacted_count": ai_res.pii_redacted_count,
            "citations": citations,
            "maker_checker_required": False,
            "autonomous_commit_blocked": False,
            "configuration_required": False,
            "prompt_sha256": ai_res.audit_record["prompt_sha256"],
            "session_id": session_id,
            "intent_category": intent.intent_category,
            "intent_code": intent.intent_code,
            "role_scope": caller_scope,
            "institution_type": tenant.institution_type,
            "kpi_cards": scoped_ctx["kpi_cards"],
            "structured_tables": scoped_ctx["structured_tables"],
            "suggested_actions": scoped_ctx["suggested_actions"],
            "pending_action": None,
            "starter_prompts": starter_prompts,
            "input_mode": body.input_mode,
        }
    except (AIQuotaExceededError, AICircuitOpenError) as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except AIExternalEgressBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except Exception as exc:
        missing_vars: list[str] = []
        if not os.getenv("GEMINI_API_KEY", "").strip():
            missing_vars.append("GEMINI_API_KEY")
        if not os.getenv("OLLAMA_BASE_URL", "").strip():
            missing_vars.append("OLLAMA_BASE_URL")
        summary = _build_deterministic_summary(
            school_name=school_name,
            locale=body.locale,
            caller_scope=caller_scope,
            kpi_cards=scoped_ctx["kpi_cards"],
            context_data=scoped_ctx["context_data"],
        )
        notice = (
            f"ملاحظة: تعذر الوصول إلى مزوّد LLM الخارجي/المحلي حالياً ({str(exc)[:140]}). إليك القراءة المباشرة المصرح بها:\n{summary}"
            if body.locale == "ar"
            else f"Note: Live LLM backend is currently unreachable ({str(exc)[:140]}). Here is your authorized live snapshot:\n{summary}"
        )
        prompt_sha = compute_prompt_sha256(body.prompt)
        await append_session_turn(
            db,
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            session_id=session_id,
            user_text=body.prompt,
            assistant_text=notice,
            provider="LIVE_SNAPSHOT",
            model="deterministic-p17",
            prompt_sha256=prompt_sha,
            citations=citations,
            pii_redacted_count=redacted.redaction_count,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        await db.commit()
        return {
            "answer": notice,
            "provider": "UNCONFIGURED",
            "model": "none",
            "routing_policy": effective.value,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "pii_redacted_count": redacted.redaction_count,
            "citations": citations,
            "maker_checker_required": False,
            "autonomous_commit_blocked": False,
            "configuration_required": True,
            "missing_env_vars": missing_vars or ["GEMINI_API_KEY", "OLLAMA_BASE_URL"],
            "prompt_sha256": prompt_sha,
            "session_id": session_id,
            "intent_category": intent.intent_category,
            "intent_code": intent.intent_code,
            "role_scope": caller_scope,
            "institution_type": tenant.institution_type,
            "kpi_cards": scoped_ctx["kpi_cards"],
            "structured_tables": scoped_ctx["structured_tables"],
            "suggested_actions": scoped_ctx["suggested_actions"],
            "pending_action": None,
            "starter_prompts": starter_prompts,
            "input_mode": body.input_mode,
        }


# ------------------------------------------------------------------
# Core Endpoints (100% Backwards-Compatible + Additive P17 Fields)
# ------------------------------------------------------------------
@ai_router.get("/policy")
async def get_tenant_ai_policy(
    locale: Literal["ar", "en"] = "ar",
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_copilot_user),
) -> dict[str, Any]:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    cfg = _policy_from_tenant(tenant)
    effective = cfg.effective_routing_policy()
    caller_scope = classify_caller_scope(current_user.roles)
    return {
        "tenant_id": tenant.tenant_id,
        "institution_sector": tenant.institution_sector,
        "institution_type": tenant.institution_type,
        "edge_mode": cfg.edge_mode,
        "effective_routing_policy": effective.value,
        "zero_external_egress": effective in {AIRoutingPolicy.EDGE_OLLAMA_ONLY, AIRoutingPolicy.SELF_HOSTED_OLLAMA},
        "enforce_pii_redaction": True,
        "live_gemini_configured": _is_live_gemini_configured() and effective not in {AIRoutingPolicy.EDGE_OLLAMA_ONLY, AIRoutingPolicy.SELF_HOSTED_OLLAMA},
        "gemini_model": cfg.gemini_model,
        "ollama_model": cfg.ollama_model,
        "daily_request_quota": cfg.daily_request_quota,
        "daily_token_quota": cfg.daily_token_quota,
        "usage": _SHARED_AI_ROUTER.quota_tracker.get_usage(tenant.tenant_id),
        "circuit_breakers": {
            "GEMINI": _SHARED_AI_ROUTER.circuit_breaker.status_snapshot("GEMINI"),
            "OLLAMA": _SHARED_AI_ROUTER.circuit_breaker.status_snapshot("OLLAMA"),
        },
        "role_scope": caller_scope,
        "starter_prompts": get_smart_starter_prompts(tenant.institution_type, caller_scope, locale),
        "actor_id": current_user.user_id,
    }


@ai_router.put("/policy")
async def update_tenant_ai_policy(
    body: AIPolicyUpdatePayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("ai.policy.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
        assert_ai_role_allowed(current_user.roles, SUPER_ADMIN_ROLES)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    requested = AIRoutingPolicy(body.routing_policy)
    cfg = TenantAIPolicyConfig(
        tenant_id=tenant.tenant_id,
        institution_sector=tenant.institution_sector,
        edge_mode=bool(settings.EDGE_MODE),
        routing_policy=requested,
        gemini_model=body.gemini_model,
        ollama_model=body.ollama_model,
        daily_request_quota=body.daily_request_quota,
        daily_token_quota=body.daily_token_quota,
        request_timeout_ms=body.request_timeout_ms,
    )
    effective = cfg.effective_routing_policy()

    await db.execute(
        text(
            """
            INSERT INTO ai_tenant_policies (
                routing_policy, gemini_model, ollama_model,
                enforce_pii_redaction, allow_external_egress,
                daily_request_quota, daily_token_quota, request_timeout_ms, updated_by
            ) VALUES (
                :rp, :gm, :om, TRUE, :egress, :req_q, :tok_q, :timeout, CAST(:actor AS uuid)
            )
            """
        ),
        {
            "rp": effective.value,
            "gm": body.gemini_model,
            "om": body.ollama_model,
            "egress": effective in {AIRoutingPolicy.CLOUD_GEMINI, AIRoutingPolicy.HYBRID_FALLBACK},
            "req_q": body.daily_request_quota,
            "tok_q": body.daily_token_quota,
            "timeout": body.request_timeout_ms,
            "actor": current_user.user_id,
        },
    )
    await db.commit()
    return {
        "tenant_id": tenant.tenant_id,
        "effective_routing_policy": effective.value,
        "enforce_pii_redaction": True,
        "daily_request_quota": body.daily_request_quota,
        "daily_token_quota": body.daily_token_quota,
    }


@ai_router.post("/copilot/query")
async def copilot_rag_query(
    body: CopilotQueryPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_copilot_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return await _execute_copilot_query(
        body=body,
        tenant=tenant,
        current_user=current_user,
        db=db,
        endpoint_action="copilot_query",
    )


# ------------------------------------------------------------------
# Phase P17: Confirmation Gate, Voice-Intent, Multimodal & Sessions
# ------------------------------------------------------------------
@ai_router.post("/copilot/confirm-proposal")
async def confirm_or_reject_ai_proposal(
    body: ConfirmProposalPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_copilot_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    proposal = await get_pending_proposal(
        tenant_id=tenant.tenant_id,
        user_id=current_user.user_id,
        proposal_id=body.proposal_id,
    )
    if not proposal:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Proposal not found, expired, or belongs to another user/tenant.",
        )

    if str(proposal.get("status")) not in {"PENDING_CONFIRMATION"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Proposal already processed (status={proposal.get('status')}).",
        )

    caller_scope = classify_caller_scope(current_user.roles)
    allowed_scopes = set(proposal.get("allowed_scopes") or ["ADMIN_FINANCE"])
    if caller_scope not in allowed_scopes and not ({r.upper() for r in current_user.roles} & ADMIN_FINANCE_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role is not authorized to submit this action proposal.",
        )

    proposal_uuid = _safe_uuid_or_new(body.proposal_id)
    merged_payload = dict(proposal.get("preview_payload") or {})
    if body.edited_payload:
        for k, v in body.edited_payload.items():
            if str(k) not in {"auto_commit", "auto_posted_to_gl", "bypass_approval"}:
                merged_payload[k] = v

    if body.decision == "REJECT":
        await update_pending_proposal_status(
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            proposal_id=body.proposal_id,
            new_status="REJECTED",
            extra={"note": body.note or ""},
        )
        await db.execute(
            text(
                """
                INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, new_values)
                VALUES (CAST(:uid AS uuid), 'AI_PROPOSAL_REJECTED', 'approval_requests', CAST(:eid AS uuid), CAST(:vals AS jsonb))
                """
            ),
            {
                "uid": current_user.user_id,
                "eid": proposal_uuid,
                "vals": json.dumps(
                    {
                        "proposal_id": body.proposal_id,
                        "action_kind": proposal.get("action_kind"),
                        "note": body.note or "",
                    },
                    ensure_ascii=False,
                ),
            },
        )
        await db.commit()
        return {
            "status": "REJECTED",
            "proposal_id": body.proposal_id,
            "approval_request_id": None,
            "audit_logged": True,
        }

    # CONFIRM -> Create real Maker-Checker `approval_requests` row + immutable `audit_logs`
    request_type = f"AI_{str(proposal.get('action_kind') or 'ACTION').upper()}"[:60]
    target_table = str(proposal.get("target_table") or "approval_requests")[:100]
    reason_text = (body.note or proposal.get("summary_en") or proposal.get("summary_ar") or request_type)[:500]
    campus_id = current_user.campus_ids[0] if current_user.campus_ids else None

    approval_request_id = (
        await db.execute(
            text(
                """
                INSERT INTO approval_requests (
                    campus_id, request_type, target_table, target_id,
                    payload_json, reason, status, requested_by
                ) VALUES (
                    CAST(:cid AS uuid), :rtype, :ttable, CAST(:tid AS uuid),
                    CAST(:payload AS jsonb), :reason, 'PENDING', CAST(:uid AS uuid)
                )
                RETURNING id::text
                """
            ),
            {
                "cid": campus_id,
                "rtype": request_type,
                "ttable": target_table,
                "tid": proposal_uuid,
                "payload": json.dumps(
                    {
                        **merged_payload,
                        "source_proposal_id": body.proposal_id,
                        "target_endpoint": proposal.get("target_endpoint"),
                        "auto_posted_to_gl": False,
                    },
                    ensure_ascii=False,
                ),
                "reason": reason_text,
                "uid": current_user.user_id,
            },
        )
    ).scalar_one()

    approval_instance_id: str | None = None
    ai_wf = (
        await db.execute(
            text(
                """
                SELECT w.id::text AS wf_id, s.step_order, s.sla_hours
                FROM approval_workflows w
                JOIN approval_workflow_steps s ON s.workflow_id = w.id
                WHERE w.entity_type = 'AI_MUTATION_PROPOSAL' AND w.is_active = TRUE
                ORDER BY s.step_order ASC
                LIMIT 1
                """
            )
        )
    ).mappings().first()
    if ai_wf:
        from app.modules.approvals.service import compute_payload_sha256

        snap = {
            "approval_request_id": str(approval_request_id),
            "action_kind": proposal.get("action_kind"),
            "payload": merged_payload,
        }
        inst_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO approval_instances (
                        workflow_id, entity_type, entity_id, maker_user_id,
                        status, payload_snapshot_json, payload_sha256,
                        current_step_order, due_at
                    ) VALUES (
                        CAST(:wf_id AS uuid), 'AI_MUTATION_PROPOSAL', :eid,
                        CAST(:uid AS uuid), 'PENDING',
                        CAST(:payload AS jsonb), :sha,
                        :step_order, :due_at
                    )
                    RETURNING id::text
                    """
                ),
                {
                    "wf_id": ai_wf["wf_id"],
                    "eid": str(approval_request_id)[:36],
                    "uid": current_user.user_id,
                    "payload": json.dumps(snap, ensure_ascii=False),
                    "sha": compute_payload_sha256(snap),
                    "step_order": int(ai_wf["step_order"]),
                    "due_at": datetime.now(timezone.utc) + timedelta(hours=int(ai_wf["sla_hours"])),
                },
            )
        ).scalar_one_or_none()
        approval_instance_id = str(inst_row) if inst_row else None

    await db.execute(
        text(
            """
            INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, new_values)
            VALUES (CAST(:uid AS uuid), 'AI_PROPOSAL_CONFIRMED_TO_MAKER_CHECKER', 'approval_requests', CAST(:eid AS uuid), CAST(:vals AS jsonb))
            """
        ),
        {
            "uid": current_user.user_id,
            "eid": str(approval_request_id),
            "vals": json.dumps(
                {
                    "proposal_id": body.proposal_id,
                    "request_type": request_type,
                    "target_table": target_table,
                    "approval_instance_id": approval_instance_id,
                },
                ensure_ascii=False,
            ),
        },
    )
    await update_pending_proposal_status(
        tenant_id=tenant.tenant_id,
        user_id=current_user.user_id,
        proposal_id=body.proposal_id,
        new_status="SUBMITTED_TO_MAKER_CHECKER",
        extra={"approval_request_id": str(approval_request_id)},
    )
    await db.commit()
    return {
        "status": "SUBMITTED_TO_MAKER_CHECKER",
        "proposal_id": body.proposal_id,
        "approval_request_id": str(approval_request_id),
        "approval_instance_id": approval_instance_id,
        "target_queue": "approval_requests",
        "audit_logged": True,
    }


@ai_router.post("/copilot/voice-intent")
async def voice_to_educational_intent(
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_copilot_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Accepts JSON transcript/audio_base64 OR multipart audio upload, transcribes via Gemini if needed, and routes intent."""
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    ctype = (request.headers.get("content-type") or "").lower()
    transcript = ""
    locale: Literal["ar", "en"] = "ar"
    module_scope: str | None = None
    session_id: str | None = None
    audio_b64: str | None = None
    audio_mime: str | None = None

    if "multipart/form-data" in ctype:
        form = await request.form()
        transcript = str(form.get("transcript") or "").strip()
        raw_loc = str(form.get("locale") or "ar").strip().lower()
        locale = "en" if raw_loc == "en" else "ar"
        module_scope = str(form.get("module_scope") or "").strip() or None
        session_id = str(form.get("session_id") or "").strip() or None
        upload = form.get("audio")
        if upload is not None and hasattr(upload, "read"):
            raw_bytes = await upload.read()
            if len(raw_bytes) > _MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="Audio file exceeds 6 MB limit.")
            if raw_bytes:
                audio_mime = (getattr(upload, "content_type", None) or "audio/webm").split(";")[0].strip().lower()
                audio_b64 = base64.b64encode(raw_bytes).decode("ascii")
    else:
        data = await request.json()
        transcript = str(data.get("transcript") or "").strip()
        locale = "en" if str(data.get("locale") or "ar").strip().lower() == "en" else "ar"
        module_scope = str(data.get("module_scope") or "").strip() or None
        session_id = str(data.get("session_id") or "").strip() or None
        raw_b64 = str(data.get("audio_base64") or "").strip()
        if raw_b64:
            if "," in raw_b64 and raw_b64.startswith("data:"):
                raw_b64 = raw_b64.split(",", 1)[1]
            audio_b64 = raw_b64
            audio_mime = str(data.get("audio_mime_type") or "audio/webm").split(";")[0].strip().lower()

    if not transcript and audio_b64:
        if audio_mime not in _ALLOWED_AUDIO_MIMES:
            raise HTTPException(status_code=415, detail=f"Unsupported audio MIME type: {audio_mime}")
        cfg = _policy_from_tenant(tenant)
        effective = cfg.effective_routing_policy()
        if effective in {AIRoutingPolicy.EDGE_OLLAMA_ONLY, AIRoutingPolicy.SELF_HOSTED_OLLAMA}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="External cloud audio transcription is blocked by zero-egress policy. Use browser Web Speech STT.",
            )
        stt_prompt = (
            "Transcribe this educational ERP voice command accurately (Yemeni/MSA Arabic or English). "
            "Output ONLY the verbatim transcript text without commentary."
        )
        stt_res = await _SHARED_AI_ROUTER.invoke(
            policy=cfg,
            user_id=current_user.user_id,
            req=AIRequest(
                prompt=stt_prompt,
                locale=locale,
                audio_bytes_b64=audio_b64,
                audio_mime_type=audio_mime,
                endpoint_action="voice_stt",
            ),
            force_provider="GEMINI",
        )
        transcript = (stt_res.text or "").strip()

    if len(transcript) < 2:
        raise HTTPException(status_code=400, detail="Provide a valid voice transcript or audio clip.")

    result = await _execute_copilot_query(
        body=CopilotQueryPayload(
            prompt=transcript,
            module_scope=module_scope,
            locale=locale,
            session_id=session_id,
            input_mode="voice",
        ),
        tenant=tenant,
        current_user=current_user,
        db=db,
        endpoint_action="voice_intent",
    )
    return {"transcript": transcript, **result}


@ai_router.post("/copilot/multimodal-assist")
async def multimodal_document_assist(
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_copilot_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Extracts structured bilingual fields from uploaded tuition receipt / student ID / syllabus into a reviewable Maker-Checker draft card (NEVER auto-posts to GL)."""
    started = time.perf_counter()
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    cfg = _policy_from_tenant(tenant)
    effective = cfg.effective_routing_policy()
    if effective in {AIRoutingPolicy.EDGE_OLLAMA_ONLY, AIRoutingPolicy.SELF_HOSTED_OLLAMA}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"External cloud multimodal analysis is blocked by tenant policy '{effective.value}'.",
        )

    ctype = (request.headers.get("content-type") or "").lower()
    file_b64 = ""
    mime_type = "image/jpeg"
    file_name = "document"
    doc_hint = "auto"
    user_prompt = ""
    locale: Literal["ar", "en"] = "ar"
    session_id: str | None = None

    if "multipart/form-data" in ctype:
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(status_code=400, detail="Missing 'file' field in multipart upload.")
        raw_bytes = await upload.read()
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        if len(raw_bytes) > _MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded file exceeds 6 MB limit.")
        mime_type = (getattr(upload, "content_type", None) or "image/jpeg").split(";")[0].strip().lower()
        file_name = str(getattr(upload, "filename", None) or "document")[:120]
        file_b64 = base64.b64encode(raw_bytes).decode("ascii")
        doc_hint = str(form.get("document_hint") or "auto").strip()
        user_prompt = str(form.get("prompt") or "").strip()
        locale = "en" if str(form.get("locale") or "ar").strip().lower() == "en" else "ar"
        session_id = str(form.get("session_id") or "").strip() or None
    else:
        data = await request.json()
        raw_b64 = str(data.get("file_base64") or "").strip()
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        file_b64 = raw_b64
        mime_type = str(data.get("mime_type") or "image/jpeg").split(";")[0].strip().lower()
        file_name = str(data.get("file_name") or "document")[:120]
        doc_hint = str(data.get("document_hint") or "auto").strip()
        user_prompt = str(data.get("prompt") or "").strip()
        locale = "en" if str(data.get("locale") or "ar").strip().lower() == "en" else "ar"
        session_id = str(data.get("session_id") or "").strip() or None

    if not file_b64:
        raise HTTPException(status_code=400, detail="File bytes or base64 payload required.")
    if mime_type not in _ALLOWED_MULTIMODAL_MIMES:
        raise HTTPException(status_code=415, detail=f"Unsupported document MIME type: {mime_type}")

    extraction_schema = {
        "type": "OBJECT",
        "properties": {
            "document_type": {"type": "STRING"},
            "confidence_pct": {"type": "NUMBER"},
            "summary_ar": {"type": "STRING"},
            "summary_en": {"type": "STRING"},
            "extracted_fields": {"type": "OBJECT"},
            "warnings": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
    }
    instruction = (
        "Analyze this educational ERP attachment (tuition bank-transfer receipt, student ID document, or course syllabus page). "
        f"Hint: {doc_hint}. Extra user note: {redact_pii_before_egress(user_prompt).sanitized_text}. "
        "Return strict JSON with keys: document_type (TUITION_RECEIPT | STUDENT_ID | SYLLABUS | GENERAL_EDU_DOC), "
        "confidence_pct (0-100), summary_ar, summary_en, extracted_fields (key-value bilingual fields like reference_no, amount, currency_code, bank_name, student_name, admission_no, subject_title, topics), warnings (array of strings)."
    )

    try:
        ai_res = await _SHARED_AI_ROUTER.invoke(
            policy=cfg,
            user_id=current_user.user_id,
            req=AIRequest(
                prompt=instruction,
                locale=locale,
                response_json_schema=extraction_schema,
                image_bytes_b64=file_b64,
                image_mime_type=mime_type,
                endpoint_action="multimodal_assist",
            ),
            force_provider="GEMINI",
        )
        extracted = ai_res.structured_json if isinstance(ai_res.structured_json, dict) else {}
        doc_type = str(extracted.get("document_type") or "GENERAL_EDU_DOC").upper()
        fields_dict = extracted.get("extracted_fields") if isinstance(extracted.get("extracted_fields"), dict) else {}
        conf = float(extracted.get("confidence_pct") or 75.0)
        summary_ar = str(extracted.get("summary_ar") or f"تم استخراج بيانات المرفق ({file_name}) كمسودة للمراجعة.")
        summary_en = str(extracted.get("summary_en") or f"Extracted draft fields from ({file_name}) for human review.")
        warnings_list = list(extracted.get("warnings") or [])
        provider_used = ai_res.provider
        model_used = ai_res.model
        assert ai_res.audit_record is not None
        await _persist_ai_audit(db, ai_res.audit_record)
    except Exception as exc:
        # Graceful deterministic draft card if upstream vision API fails
        doc_type = "TUITION_RECEIPT" if "receipt" in doc_hint.lower() else "GENERAL_EDU_DOC"
        fields_dict = {"file_name": file_name, "mime_type": mime_type, "note": "Manual field review required"}
        conf = 50.0
        summary_ar = f"تم حفظ المرفق ({file_name}) كمسودة للمراجعة البشرية (تعذر التحليل البصري الآلي: {str(exc)[:100]})."
        summary_en = f"Staged ({file_name}) as a draft for manual review (vision analysis unavailable: {str(exc)[:100]})."
        warnings_list = ["Upstream vision extraction unavailable; please verify fields manually."]
        provider_used = "UNCONFIGURED"
        model_used = "none"

    caller_scope = classify_caller_scope(current_user.roles)
    proposal_id = await store_pending_proposal(
        tenant_id=tenant.tenant_id,
        user_id=current_user.user_id,
        proposal={
            "action_kind": f"DOC_DRAFT_{doc_type}",
            "target_module": "FINANCE" if doc_type == "TUITION_RECEIPT" else "DOCUMENTS",
            "target_table": "payment_receipts" if doc_type == "TUITION_RECEIPT" else "document_records",
            "target_endpoint": "/api/v1/ai/finance/ocr-bank-slip" if doc_type == "TUITION_RECEIPT" else "/api/v1/documents",
            "risk_level": "HIGH" if doc_type == "TUITION_RECEIPT" else "MEDIUM",
            "title_ar": f"مسودة مراجعة مرفق ({file_name})",
            "title_en": f"Attachment Review Draft ({file_name})",
            "summary_ar": summary_ar,
            "summary_en": summary_en,
            "preview_payload": {
                "document_type": doc_type,
                "confidence_pct": conf,
                "file_name": file_name,
                **fields_dict,
                "auto_posted_to_gl": False,
            },
            "allowed_scopes": ["ADMIN_FINANCE", "TEACHER", "STUDENT", "PARENT", "OPS_STAFF"],
        },
    )
    pending_action = {
        "proposal_id": proposal_id,
        "action_kind": f"DOC_DRAFT_{doc_type}",
        "title": f"مسودة مراجعة مرفق ({file_name})" if locale == "ar" else f"Attachment Review Draft ({file_name})",
        "summary": summary_ar if locale == "ar" else summary_en,
        "target_module": "FINANCE" if doc_type == "TUITION_RECEIPT" else "DOCUMENTS",
        "target_endpoint": "/api/v1/ai/finance/ocr-bank-slip" if doc_type == "TUITION_RECEIPT" else "/api/v1/documents",
        "target_queue": "approval_requests",
        "risk_level": "HIGH" if doc_type == "TUITION_RECEIPT" else "MEDIUM",
        "requires_confirmation": True,
        "auto_posted_to_gl": False,
        "preview_payload": {
            "document_type": doc_type,
            "confidence_pct": conf,
            **fields_dict,
        },
        "status": "PENDING_CONFIRMATION",
    }

    session_resolved = await ensure_copilot_session(
        db,
        tenant_id=tenant.tenant_id,
        user_id=current_user.user_id,
        session_id=session_id,
        locale=locale,
        assistant_mode="FINANCE_OCR" if doc_type == "TUITION_RECEIPT" else "ERP_COPILOT",
        title=file_name,
    )
    answer_text = summary_ar if locale == "ar" else summary_en
    await append_session_turn(
        db,
        tenant_id=tenant.tenant_id,
        user_id=current_user.user_id,
        session_id=session_resolved,
        user_text=f"[Attachment: {file_name}] {user_prompt}".strip(),
        assistant_text=answer_text,
        provider=provider_used,
        model=model_used,
        prompt_sha256=compute_prompt_sha256(file_name),
        citations=[],
        pii_redacted_count=0,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    await db.commit()
    return {
        "answer": answer_text,
        "provider": provider_used,
        "model": model_used,
        "routing_policy": effective.value,
        "session_id": session_resolved,
        "role_scope": caller_scope,
        "multimodal_extraction": {
            "document_type": doc_type,
            "confidence_pct": conf,
            "summary_ar": summary_ar,
            "summary_en": summary_en,
            "extracted_fields": fields_dict,
            "warnings": warnings_list,
            "auto_posted_to_gl": False,
            "requires_confirmation": True,
        },
        "pending_action": pending_action,
        "maker_checker_required": True,
        "auto_posted_to_gl": False,
    }


@ai_router.get("/copilot/sessions")
async def get_my_copilot_sessions(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_copilot_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sessions = await list_user_sessions(db, user_id=current_user.user_id)
    return {"tenant_id": tenant.tenant_id, "sessions": sessions}


@ai_router.get("/copilot/sessions/{session_id}")
async def get_my_copilot_session_history(
    session_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_copilot_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    try:
        messages = await get_user_session_messages(db, user_id=current_user.user_id, session_id=session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Copilot session not found.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Access denied to another user's Copilot session.") from exc
    return {"tenant_id": tenant.tenant_id, "session_id": session_id, "messages": messages}


@ai_router.delete("/copilot/sessions/{session_id}")
async def delete_my_copilot_session(
    session_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_copilot_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    try:
        await delete_user_session(
            db,
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            session_id=session_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Copilot session not found.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Access denied to another user's Copilot session.") from exc
    await db.commit()
    return {"deleted": True, "session_id": session_id}


# ------------------------------------------------------------------
# Phase P17.1: Server-Side Bilingual Neural TTS Endpoints
# ------------------------------------------------------------------
@ai_router.post("/copilot/tts")
async def synthesize_copilot_tts(
    body: CopilotTTSPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_copilot_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    await enforce_ai_token_quota_for_tenant(tenant.tenant_id, db, requested_tokens=max(1, len(body.text) // 4))

    cfg = await _load_effective_tenant_policy(tenant, db)
    effective = cfg.effective_routing_policy()
    try:
        res = await synthesize_speech(
            text=body.text,
            dialect=body.dialect,
            voice_gender=body.voice_gender,
            routing_policy=effective,
            enforce_pii_redaction=cfg.enforce_pii_redaction,
        )
    except TTSEdgeOnlyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "EDGE_LOCAL_TTS_ONLY",
                "message_ar": "سياسة المنشأة (EDGE_OLLAMA_ONLY) تمنع إرسال النصوص لمحركات النطق السحابية. سيتم التبديل للنطق المحلي.",
                "message_en": "Tenant policy is EDGE_OLLAMA_ONLY; external cloud TTS egress is blocked. Falling back to local browser speech synthesis.",
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except TTSSynthesisError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    return _build_tts_http_response(res)


# ------------------------------------------------------------------
# Platform Super-Admin Control-Plane AI Copilot
# ------------------------------------------------------------------
@super_admin_ai_router.post("/copilot/tts")
async def super_admin_copilot_tts(
    body: CopilotTTSPayload,
    platform_actor: str = Depends(require_platform_super_admin),
) -> Response:
    del platform_actor
    try:
        res = await synthesize_speech(
            text=body.text,
            dialect=body.dialect,
            voice_gender=body.voice_gender,
            routing_policy=AIRoutingPolicy.HYBRID_FALLBACK,
            enforce_pii_redaction=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except TTSSynthesisError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    return _build_tts_http_response(res)


@super_admin_ai_router.post("/copilot/query")
async def super_admin_fleet_copilot(
    body: SuperAdminCopilotPayload,
    platform_actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    started = time.perf_counter()
    async with ControlSessionLocal() as ctrl_db:
        fleet = await gather_super_admin_fleet_context(ctrl_db, locale=body.locale)

    starter_prompts = get_smart_starter_prompts("PLATFORM_CONTROL_PLANE", "PLATFORM_SUPER_ADMIN", body.locale)
    system_prompt = (
        "You are the Platform Super-Admin AI Copilot for EduCloud ERP (`edu-ye.online`). "
        "Scope is STRICTLY the control plane (`erp_control_plane`). Never fabricate tenant-internal student/financial data. "
        f"Respond concisely in {'Arabic (RTL)' if body.locale == 'ar' else 'English (LTR)'}.\n"
        f"CONTROL-PLANE FLEET SNAPSHOT:\n{json.dumps(fleet, ensure_ascii=False, default=str)}"
    )
    policy = TenantAIPolicyConfig(
        tenant_id="platform",
        institution_sector="PRIVATE",
        routing_policy=AIRoutingPolicy.HYBRID_FALLBACK,
        gemini_model=os.getenv("GEMINI_DEFAULT_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL,
    )
    try:
        ai_res = await _SHARED_AI_ROUTER.invoke(
            policy=policy,
            user_id=platform_actor,
            req=AIRequest(
                prompt=body.prompt,
                system_instruction=system_prompt,
                locale=body.locale,
                endpoint_action="super_admin_copilot",
                conversation_history=(body.conversation_history or [])[-8:],
            ),
        )
        return {
            "answer": ai_res.text,
            "provider": ai_res.provider,
            "model": ai_res.model,
            "routing_policy": ai_res.routing_policy,
            "latency_ms": ai_res.latency_ms,
            "pii_redacted_count": ai_res.pii_redacted_count,
            "role_scope": "PLATFORM_SUPER_ADMIN",
            "cross_tenant_db_accessed": False,
            "kpi_cards": fleet["kpi_cards"],
            "structured_tables": fleet["structured_tables"],
            "suggested_actions": fleet["suggested_actions"],
            "starter_prompts": starter_prompts,
            "pending_action": None,
        }
    except Exception as exc:
        summary = (
            f"ملخص أسطول المنصة: إجمالي المنشآت ({fleet['total_tenants']})، النشطة ({fleet['active_tenants']})، المعلّقة ({fleet['suspended_tenants']})، مشرفو المنصة ({fleet['platform_admins']})."
            if body.locale == "ar"
            else f"Control-plane fleet summary: Total={fleet['total_tenants']}, Active={fleet['active_tenants']}, Suspended={fleet['suspended_tenants']}, Platform Admins={fleet['platform_admins']}."
        )
        return {
            "answer": f"{summary} (LLM fallback: {str(exc)[:100]})",
            "provider": "LIVE_SNAPSHOT",
            "model": "control-plane-p17",
            "routing_policy": AIRoutingPolicy.HYBRID_FALLBACK.value,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "pii_redacted_count": 0,
            "role_scope": "PLATFORM_SUPER_ADMIN",
            "cross_tenant_db_accessed": False,
            "kpi_cards": fleet["kpi_cards"],
            "structured_tables": fleet["structured_tables"],
            "suggested_actions": fleet["suggested_actions"],
            "starter_prompts": starter_prompts,
            "pending_action": None,
        }


# ------------------------------------------------------------------
# Existing Specialized Module AI Endpoints (100% Unchanged Contracts)
# ------------------------------------------------------------------
@ai_router.post("/curricula/draft")
async def generate_curricula_and_bloom_draft(
    body: CurriculaDraftPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("curricula.manage")),
) -> dict[str, Any]:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
        assert_ai_role_allowed(current_user.roles, ACADEMIC_STAFF_ROLES)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    questions = build_bloom_questions_draft(
        subject_name=body.subject_name,
        grade_code=body.grade_code,
        bloom_level=body.bloom_level,
        count=body.question_count,
        locale=body.locale,
    )
    return {
        "subject_name": body.subject_name,
        "grade_code": body.grade_code,
        "questions": questions,
        "requires_maker_checker": True,
        "prompt_sha256": compute_prompt_sha256(f"{body.subject_name}:{body.grade_code}:{body.bloom_level}"),
    }


@ai_router.post("/exams/proctor-triage")
async def triage_remote_exam_proctoring(
    body: ProctoringTriagePayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("remote_exams.proctor")),
) -> dict[str, Any]:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
        assert_ai_role_allowed(current_user.roles, ACADEMIC_STAFF_ROLES)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    summary = build_proctoring_triage_summary(body.events)
    return {"exam_attempt_id": body.exam_attempt_id, **summary}


@ai_router.post("/tutor/socratic")
async def student_socratic_tutor(
    body: SocraticTutorPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.view")),
) -> dict[str, Any]:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return build_student_socratic_hint(
        student_question=body.question,
        approved_citations=[
            {
                "source_id": f"LMS-{body.course_code}",
                "module_scope": "LMS",
                "title_ar": f"المحتوى المعتمد للمقرر {body.course_code}",
                "title_en": f"Approved Course Unit {body.course_code}",
                "route_hint": "/portal?tab=my_courses",
            }
        ],
        locale=body.locale,
    )


@ai_router.post("/finance/ocr-bank-slip", status_code=201)
async def ocr_bank_slip_to_maker_checker(
    body: BankSlipOCRPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.manage")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
        assert_ai_role_allowed(current_user.roles, FINANCE_ROLES)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    if not body.media_asset_url.startswith(f"/media/{tenant.slug}/"):
        raise HTTPException(status_code=422, detail="media_asset_url must remain confined to tenant /media/<slug>/ path.")

    redacted = redact_pii_before_egress(body.ocr_text)
    draft = extract_bank_slip_for_maker_checker(
        ocr_text=body.ocr_text,
        media_asset_url=body.media_asset_url,
        currency_code=body.currency_code,
    )
    prompt_hash = compute_prompt_sha256(body.ocr_text)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO ai_proposed_actions (
                    action_type, target_module, proposed_payload_json,
                    status, requested_by, prompt_sha256
                ) VALUES (
                    'BANK_SLIP_OCR_VERIFY', 'FINANCE', CAST(:payload AS jsonb),
                    'PENDING_APPROVAL', CAST(:actor AS uuid), :sha
                )
                RETURNING id::text AS proposal_id, status
                """
            ),
            {
                "payload": json.dumps(draft),
                "actor": current_user.user_id,
                "sha": prompt_hash,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **draft,
        "proposal_id": row["proposal_id"],
        "status": row["status"],
        "pii_redacted_before_cloud": redacted.redaction_count,
    }


@ai_router.post("/analytics/early-warning")
async def early_warning_student_scores(
    body: EarlyWarningPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("academics.analytics.view")),
) -> dict[str, Any]:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
        assert_ai_role_allowed(current_user.roles, ACADEMIC_STAFF_ROLES)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    scores = compute_early_warning_scores(body.students)
    return {"tenant_id": tenant.tenant_id, "at_risk_students": scores}


@ai_router.post("/comms/translate")
async def translate_bilingual_message(
    body: TranslatePayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("communications.send")),
) -> dict[str, Any]:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    redacted = redact_pii_before_egress(body.text)
    prefix = "[AR→EN Draft] " if body.target_locale == "en" else "[مسودة ترجمة EN→AR] "
    return {
        "source_locale": body.source_locale,
        "target_locale": body.target_locale,
        "translated_text": f"{prefix}{redacted.sanitized_text}",
        "pii_redacted_count": redacted.redaction_count,
        "actor_id": current_user.user_id,
    }


@ai_router.post("/system/nl-report-filters")
async def natural_language_report_filters(
    body: NLReportFilterPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_copilot_user),
) -> dict[str, Any]:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
        enforce_ai_execution_guardrails(body.query, allow_maker_checker_draft=False)
    except (PermissionError, DirectSQLBlockedError, AutonomousMutationBlockedError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return {
        "tenant_id": tenant.tenant_id,
        "actor_id": current_user.user_id,
        **parse_nl_report_filters(body.query),
    }
