"""FastAPI Router for Phase E5 Full ERP AI Package (/api/v1/ai/*).

Enforces:
  - Tenant-isolated DB sessions (`get_tenant_db`, PgBouncer statement_cache_size=0)
  - `enabled_modules` feature gating (`ai` / `ai_copilot`)
  - Role RBAC & Campus ABAC filtering on every endpoint (HTTP 403 on denial)
  - Direct SQL block & Maker-Checker (`approval_requests`) routing for proposed mutations
  - Mandatory pre-egress PII redaction before external Gemini calls
  - Immutable audit logging into `ai_audit_events`
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing_gate import enforce_ai_token_quota_for_tenant
from app.core.security import AuthenticatedUser, require_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant, settings
from app.modules.ai.privacy_and_guardrails import (
    AutonomousMutationBlockedError,
    DirectSQLBlockedError,
    build_ai_audit_record,
    compute_prompt_sha256,
    enforce_ai_execution_guardrails,
    redact_pii_before_egress,
)
from app.modules.ai.providers import (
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

ai_router = APIRouter(prefix="/api/v1/ai", tags=["AI Copilot & Dual-Engine Assistants"])
_SHARED_AI_ROUTER = DualEngineAIRouter()


# ------------------------------------------------------------------
# Request Payloads
# ------------------------------------------------------------------
class AIPolicyUpdatePayload(BaseModel):
    routing_policy: Literal["CLOUD_GEMINI", "SELF_HOSTED_OLLAMA", "EDGE_OLLAMA_ONLY", "HYBRID_FALLBACK"]
    gemini_model: str = Field(default="gemini-helium", max_length=80)
    ollama_model: str = Field(default="qwen2.5:7b-instruct", max_length=80)
    daily_request_quota: int = Field(default=2500, ge=10, le=100000)
    daily_token_quota: int = Field(default=1_500_000, ge=10_000, le=100_000_000)
    request_timeout_ms: int = Field(default=15_000, ge=1_000, le=120_000)


class CopilotQueryPayload(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=4000)
    module_scope: str | None = None
    locale: Literal["ar", "en"] = "ar"
    requested_action: str | None = None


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


def _policy_from_tenant(tenant: TenantContext) -> TenantAIPolicyConfig:
    return TenantAIPolicyConfig(
        tenant_id=tenant.tenant_id,
        institution_sector=tenant.institution_sector,
        edge_mode=bool(settings.EDGE_MODE),
    )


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


# ------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------
@ai_router.get("/policy")
async def get_tenant_ai_policy(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("ai.copilot.use")),
) -> dict[str, Any]:
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    cfg = _policy_from_tenant(tenant)
    effective = cfg.effective_routing_policy()
    return {
        "tenant_id": tenant.tenant_id,
        "institution_sector": tenant.institution_sector,
        "edge_mode": cfg.edge_mode,
        "effective_routing_policy": effective.value,
        "zero_external_egress": effective in {AIRoutingPolicy.EDGE_OLLAMA_ONLY, AIRoutingPolicy.SELF_HOSTED_OLLAMA},
        "enforce_pii_redaction": True,
        "gemini_model": cfg.gemini_model,
        "ollama_model": cfg.ollama_model,
        "daily_request_quota": cfg.daily_request_quota,
        "daily_token_quota": cfg.daily_token_quota,
        "usage": _SHARED_AI_ROUTER.quota_tracker.get_usage(tenant.tenant_id),
        "circuit_breakers": {
            "GEMINI": _SHARED_AI_ROUTER.circuit_breaker.status_snapshot("GEMINI"),
            "OLLAMA": _SHARED_AI_ROUTER.circuit_breaker.status_snapshot("OLLAMA"),
        },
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
    current_user: AuthenticatedUser = Depends(require_permission("ai.copilot.use")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        assert_ai_module_enabled(tenant.enabled_modules)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    await enforce_ai_token_quota_for_tenant(tenant.tenant_id, db, requested_tokens=max(1, len(body.prompt) // 4))

    cfg = _policy_from_tenant(tenant)
    effective = cfg.effective_routing_policy()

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
            endpoint_action="copilot_query",
            prompt_text=body.prompt,
            latency_ms=int((time.perf_counter() - started) * 1000),
            blocked_reason=str(exc)[:150],
        )
        await _persist_ai_audit(db, audit)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    # Load tenant-scoped RAG rows (already isolated by database-per-tenant + explicit filter)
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
    )
    redacted = redact_pii_before_egress(body.prompt)

    if guard["maker_checker_required"]:
        audit = build_ai_audit_record(
            provider="MAKER_CHECKER_GATE",
            model=cfg.ollama_model if effective == AIRoutingPolicy.EDGE_OLLAMA_ONLY else cfg.gemini_model,
            routing_policy=effective.value,
            tenant_id=tenant.tenant_id,
            user_id=current_user.user_id,
            endpoint_action="copilot_query",
            prompt_text=body.prompt,
            latency_ms=int((time.perf_counter() - started) * 1000),
            retrieved_source_ids=[c["source_id"] for c in citations],
            pii_redacted_count=redacted.redaction_count,
            redacted_categories=redacted.redacted_categories,
            maker_checker_required=True,
        )
        await _persist_ai_audit(db, audit)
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
            from datetime import datetime, timedelta, timezone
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

        await db.commit()
        return {
            "answer": (
                "تم حظر التنفيذ التلقائي لأي تعديل مالي أو أكاديمي. تم تجهيز مسودة إجراء وإرسالها إلى محرك الاعتماد متعدد المراحل (Maker-Checker)."
                if body.locale == "ar"
                else "Autonomous financial, gradebook, or enrollment mutations are blocked. A draft proposal has been routed to the Multi-Stage Approval Engine (AI_MUTATION_PROPOSAL)."
            ),
            "citations": citations,
            "maker_checker_required": True,
            "autonomous_commit_blocked": True,
            "approval_instance_id": approval_instance_id,
            "routing_policy": effective.value,
            "pii_redacted_count": redacted.redaction_count,
            "prompt_sha256": audit["prompt_sha256"],
        }

    # Load live tenant operational snapshot for grounded, zero-hallucination Copilot context
    snapshot_counts = {"students": 0, "staff": 0, "admissions": 0, "pending_receipts": 0, "pending_approvals": 0}
    try:
        snapshot_counts["students"] = int((await db.execute(text("SELECT COUNT(*) FROM students WHERE status = 'ACTIVE'"))).scalar_one() or 0)
        snapshot_counts["staff"] = int((await db.execute(text("SELECT COUNT(*) FROM staff_profiles WHERE is_active = TRUE"))).scalar_one() or 0)
        snapshot_counts["admissions"] = int((await db.execute(text("SELECT COUNT(*) FROM admission_applications WHERE status IN ('APPLIED','UNDER_REVIEW')"))).scalar_one() or 0)
        snapshot_counts["pending_receipts"] = int((await db.execute(text("SELECT COUNT(*) FROM payment_receipts WHERE verification_status = 'PENDING_VERIFICATION'"))).scalar_one() or 0)
        snapshot_counts["pending_approvals"] = int((await db.execute(text("SELECT COUNT(*) FROM approval_instances WHERE status = 'PENDING'"))).scalar_one() or 0)
    except Exception:
        pass

    school_name = (
        tenant.branding_config.get("brand_name_ar" if body.locale == "ar" else "brand_name_en")
        or tenant.slug
    )
    rag_context_lines = [f"- [{c['source_id']}] {c.get('title_en') or c.get('title_ar')}: {c.get('snippet', '')}" for c in citations[:5]]
    system_prompt = (
        f"You are the bilingual School ERP Copilot for '{school_name}' (slug: {tenant.slug}, sector: {tenant.institution_sector}). "
        f"Respond strictly in {'Arabic' if body.locale == 'ar' else 'English'}. "
        f"Live tenant metrics: active_students={snapshot_counts['students']}, active_staff={snapshot_counts['staff']}, "
        f"open_admissions={snapshot_counts['admissions']}, pending_receipts={snapshot_counts['pending_receipts']}, "
        f"pending_approvals={snapshot_counts['pending_approvals']}. "
        + ("Cited tenant documents:\n" + "\n".join(rag_context_lines) if rag_context_lines else "No RAG documents matched.")
    )

    # Invoke dual-engine router with real LLM execution (Gemini / Ollama) and transparent unconfigured notice
    try:
        ai_res = await _SHARED_AI_ROUTER.invoke(
            policy=cfg,
            user_id=current_user.user_id,
            req=AIRequest(
                prompt=body.prompt,
                system_instruction=system_prompt,
                locale=body.locale,
                endpoint_action="copilot_query",
                retrieved_source_ids=[c["source_id"] for c in citations],
            ),
        )
        assert ai_res.audit_record is not None
        await _persist_ai_audit(db, ai_res.audit_record)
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
            "configuration_required": False,
            "prompt_sha256": ai_res.audit_record["prompt_sha256"],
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
        notice_ar = (
            f"تنبيه إعداد مزوّد الذكاء الاصطناعي: لم يتم العثور على مزوّد LLM فعّال على الخادم ({exc}). "
            f"يرجى إضافة المتغير `GEMINI_API_KEY` أو تشغيل خادم Ollama وتعيين `OLLAMA_BASE_URL` في ملف `backend/.env` ثم إعادة تشغيل `school-erp-api`.\n"
            f"ملخص مباشر من قاعدة بيانات {school_name}: الطلاب النشطون ({snapshot_counts['students']})، الكادر ({snapshot_counts['staff']})، "
            f"طلبات القبول المفتوحة ({snapshot_counts['admissions']})، الإيصالات المعلّقة ({snapshot_counts['pending_receipts']})، الاعتمادات المعلّقة ({snapshot_counts['pending_approvals']})."
        )
        notice_en = (
            f"AI Provider Configuration Required: No active LLM backend is configured or reachable ({exc}). "
            f"Set `GEMINI_API_KEY` (for Gemini API) or configure a running Ollama server via `OLLAMA_BASE_URL` in `backend/.env` and restart `school-erp-api`.\n"
            f"Live DB snapshot for {school_name}: Active Students={snapshot_counts['students']}, Active Staff={snapshot_counts['staff']}, "
            f"Open Admissions={snapshot_counts['admissions']}, Pending Receipts={snapshot_counts['pending_receipts']}, Pending Approvals={snapshot_counts['pending_approvals']}."
        )
        return {
            "answer": notice_ar if body.locale == "ar" else notice_en,
            "provider": "UNCONFIGURED",
            "model": "none",
            "routing_policy": effective.value,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "pii_redacted_count": redacted.redaction_count,
            "citations": citations,
            "maker_checker_required": False,
            "configuration_required": True,
            "missing_env_vars": missing_vars or ["GEMINI_API_KEY", "OLLAMA_BASE_URL"],
            "tenant_snapshot": snapshot_counts,
        }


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
    current_user: AuthenticatedUser = Depends(require_permission("ai.copilot.use")),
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
