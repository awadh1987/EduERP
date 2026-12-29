"""ADK-Style Humanized Agentic Reasoning & Dynamic Multi-Tool Orchestrator (Phase P17.2).

Replaces the rigid "dump KPIs on every message" flow with a true ReAct / native
function-calling agent loop for `edu-ye.online`:
  - Dynamic humanized bilingual persona tailored to (institution_type, caller_scope,
    user_name, active_campus, academic_year, active_module).
  - Strict conversational restraint on greetings & small talk (zero unsolicited KPIs).
  - 9 RBAC-guarded live PostgreSQL tools with cross-module root-cause reasoning.
  - Interactive multi-turn slot-filling before preparing any Maker-Checker proposal card.
  - Mandatory pre-egress PII redaction on prompts, history, system prompt, AND tool outputs.
  - Strict `EDGE_OLLAMA_ONLY` / `SELF_HOSTED_OLLAMA` air-gap enforcement with clean Ollama fallback.
  - Preserves Gemini 3.8 / 4.0 `thoughtSignature` verbatim across function-call turns.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser
from app.core.tenancy import TenantContext
from app.modules.ai.intent_engine import (
    IntentDecision,
    _fmt_money,
    _load_single_student_360,
    _safe_query_mappings,
    _safe_query_scalar,
    analyze_action_slot_state,
    can_view_finance_kpis,
    classify_caller_scope,
    get_active_module_label,
    get_sector_terminology,
    is_complex_analytical_query,
    _extract_student_hint,
    _build_proposal_spec,
)
from app.modules.ai.privacy_and_guardrails import (
    build_ai_audit_record,
    compute_prompt_sha256,
    redact_pii_before_egress,
    redact_structured_payload_before_egress,
)
from app.modules.ai.providers import (
    DEFAULT_GEMINI_COMPLEX_MODEL,
    DEFAULT_GEMINI_FALLBACK_MODEL,
    DEFAULT_GEMINI_MODEL,
    AIRequest,
    AIRoutingPolicy,
    DualEngineAIRouter,
    TenantAIPolicyConfig,
)
from app.modules.ai.session_memory import store_pending_proposal

_FOLLOW_UPS_BLOCK_RE = re.compile(
    r"<<<FOLLOW_UPS>>>\s*(.*?)\s*<<<END_FOLLOW_UPS>>>",
    re.DOTALL | re.IGNORECASE,
)


@dataclass
class AgentExecutionResult:
    answer: str
    provider: str
    model: str
    routing_policy: str
    latency_ms: int
    pii_redacted_count: int
    redacted_categories: list[str]
    intent_category: str
    intent_code: str
    reasoning_steps: list[str] = field(default_factory=list)
    follow_up_suggestions: list[str] = field(default_factory=list)
    kpi_cards: list[dict[str, Any]] = field(default_factory=list)
    structured_tables: list[dict[str, Any]] = field(default_factory=list)
    suggested_actions: list[dict[str, Any]] = field(default_factory=list)
    pending_action: dict[str, Any] | None = None
    maker_checker_required: bool = False
    requires_confirmation: bool = False
    tools_used: list[str] = field(default_factory=list)
    configuration_required: bool = False
    missing_env_vars: list[str] = field(default_factory=list)
    audit_record: dict[str, Any] | None = None


# ------------------------------------------------------------------
# Caller & Workspace Profile Context
# ------------------------------------------------------------------
async def _load_caller_workspace_profile(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    user: AuthenticatedUser,
    caller_scope: str,
    active_module: str | None,
    locale: str,
) -> dict[str, Any]:
    is_ar = locale != "en"
    user_rows = await _safe_query_mappings(
        db,
        """
        SELECT full_name_ar, full_name_en, job_title_ar, job_title_en
        FROM users WHERE id = CAST(:uid AS uuid) LIMIT 1
        """,
        {"uid": user.user_id},
    )
    user_name = ""
    job_title = ""
    if user_rows:
        ur = user_rows[0]
        user_name = str(ur.get("full_name_ar" if is_ar else "full_name_en") or ur.get("full_name_en") or ur.get("full_name_ar") or "").strip()
        job_title = str(ur.get("job_title_ar" if is_ar else "job_title_en") or "").strip()

    campus_name = ""
    if user.campus_ids:
        c_rows = await _safe_query_mappings(
            db,
            "SELECT name_ar, name_en FROM campuses WHERE id = CAST(:cid AS uuid) LIMIT 1",
            {"cid": user.campus_ids[0]},
        )
        if c_rows:
            campus_name = str(c_rows[0].get("name_ar" if is_ar else "name_en") or "").strip()
    if not campus_name:
        c_rows = await _safe_query_mappings(
            db,
            "SELECT name_ar, name_en FROM campuses WHERE is_active = TRUE ORDER BY created_at ASC LIMIT 1",
        )
        if c_rows:
            campus_name = str(c_rows[0].get("name_ar" if is_ar else "name_en") or "").strip()

    yr_rows = await _safe_query_mappings(
        db,
        """
        SELECT code, name_ar, name_en
        FROM academic_years
        ORDER BY is_current DESC, start_date DESC NULLS LAST
        LIMIT 1
        """,
    )
    academic_year = ""
    if yr_rows:
        yr = yr_rows[0]
        academic_year = str(yr.get("name_ar" if is_ar else "name_en") or yr.get("code") or "").strip()

    school_name = (
        tenant.branding_config.get("brand_name_ar" if is_ar else "brand_name_en")
        or (tenant.name_ar if is_ar else tenant.name_en)
        or tenant.slug
    )

    return {
        "school_name": str(school_name),
        "institution_type": tenant.institution_type,
        "institution_sector": tenant.institution_sector,
        "currency": tenant.currency_code or "YER",
        "caller_scope": caller_scope,
        "user_name": user_name,
        "job_title": job_title,
        "active_campus": campus_name,
        "academic_year": academic_year,
        "active_module": (active_module or "general").strip().lower(),
        "active_module_label": get_active_module_label(active_module, locale),
        "can_view_finance": can_view_finance_kpis(user.roles),
    }


# ------------------------------------------------------------------
# Dynamic RBAC-Guarded Tool Schemas & Implementations
# ------------------------------------------------------------------
_TOOL_DECLARATIONS: dict[str, dict[str, Any]] = {
    "get_institution_executive_pulse": {
        "description": (
            "Inspect overall institution pulse: active students, staff, open admissions, "
            "setup readiness gaps (campuses, academic years, grades/programs, sections, fee structures, rooms), "
            "attendance trend, pending approvals, and active operational alerts."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    "analyze_finance_and_receivables": {
        "description": (
            "Analyze tuition collection rate, total billed vs collected, overdue receivables, "
            "unbilled active students (explaining why revenue/billing may be low), fee structure count, "
            "pending payment receipts, pending approval requests, active bank accounts, and latest payroll run."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    "lookup_student_360_diagnostic": {
        "description": (
            "Run a Student 360 diagnostic across attendance/DN deprivation risk, grades/GPA, "
            "tuition balance due, P11 assigned exam hall & seat, P12 digital clearance station holds, "
            "and open library/lab custody items with actionable resolution advice."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "student_query": {
                    "type": "STRING",
                    "description": "Student admission number (e.g. STU-A-101) or Arabic/English name. Leave empty if referring to the student mentioned previously or current student user.",
                }
            },
        },
    },
    "analyze_timetable_and_exam_readiness": {
        "description": (
            "Inspect P11 timetable & exam readiness: active schedule slots, room/instructor clashes, "
            "unscheduled sections, room capacity bottlenecks, exam sessions, seat assignment coverage "
            "vs active students, and proctor coverage gaps."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    "inspect_clearance_and_service_bottlenecks": {
        "description": (
            "Inspect P12 digital clearance requests and department hold bottlenecks across Library, "
            "Labs/Custody, Dorms, Transport, and Finance, plus overdue library loans and active custody items."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    "inspect_facilities_assets_and_maintenance": {
        "description": (
            "Inspect P10 campus security gate passes/scans/incidents and P15 fixed assets, "
            "open QR room maintenance tickets by room/priority/category, and low-stock campus store items."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    "inspect_hr_workload_and_payroll": {
        "description": (
            "Inspect P14 HR & academic workload: active faculty/staff contracts, weekly quorum hours "
            "vs scheduled teaching slots, visiting/hourly lecturer hours, and latest payroll run status."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    "inspect_ministry_compliance_and_quotas": {
        "description": (
            "Inspect P18 Yemeni Ministry compliance (MoE / MoHESR / YCIT-HE OAS / CAQAY): "
            "license expiry status, statistical code, remaining approved OAS seat capacity per specialization/grade, "
            "CAQAY readiness score & gaps (for universities), Grade 9/12 exam candidate & seat-number readiness "
            "(for K-12 schools), and active Ministry API gateway client count (zero secrets exposed)."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    "get_my_portal_summary": {
        "description": (
            "Retrieve strictly self-scoped personal summary for the logged-in STUDENT (own seat, clearance, "
            "balance, attendance), PARENT (linked children only), or TEACHER (own courses, timetable, "
            "weekly quorum, own payslip summary, own reported tickets)."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    "prepare_governed_action_proposal": {
        "description": (
            "Stage a Maker-Checker confirmation card (Confirm / Reject) WITHOUT mutating the database. "
            "ONLY call this when ALL required details are clearly provided by the user. "
            "For OPEN_MAINTENANCE_TICKET, both room_code and issue_category/issue_description are mandatory. "
            "For DRAFT_QUIZ_ASSESSMENT, subject_name is mandatory. "
            "For FEE_REMINDER_CAMPAIGN, target_cohort is mandatory. "
            "For REPROBE_CLEARANCE, student_hint is mandatory."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action_kind": {
                    "type": "STRING",
                    "description": "One of: OPEN_MAINTENANCE_TICKET, DRAFT_QUIZ_ASSESSMENT, FEE_REMINDER_CAMPAIGN, REPROBE_CLEARANCE, PROPOSE_TIMETABLE_SEATING",
                },
                "room_code": {"type": "STRING", "description": "Room/hall/lab code (e.g. EXAM-101, 101)."},
                "issue_category": {
                    "type": "STRING",
                    "description": "One of: AC_HVAC, PROJECTOR, ELECTRICAL, LAB_INSTRUMENT, PLUMBING, IT_NETWORK, FURNITURE, GENERAL_MAINTENANCE",
                },
                "issue_description": {"type": "STRING", "description": "Clear defect description."},
                "subject_name": {"type": "STRING", "description": "Subject or course name for quiz draft."},
                "target_cohort": {"type": "STRING", "description": "Target student cohort for fee reminder."},
                "student_hint": {"type": "STRING", "description": "Student ID or name for clearance re-probe."},
            },
            "required": ["action_kind"],
        },
    },
}


def get_allowed_tool_names(user: AuthenticatedUser, caller_scope: str) -> list[str]:
    if caller_scope == "STUDENT":
        return ["get_my_portal_summary", "lookup_student_360_diagnostic", "prepare_governed_action_proposal"]
    if caller_scope == "PARENT":
        return ["get_my_portal_summary", "lookup_student_360_diagnostic"]
    if caller_scope == "TEACHER":
        return [
            "get_my_portal_summary",
            "analyze_timetable_and_exam_readiness",
            "prepare_governed_action_proposal",
        ]
    tools = [
        "get_institution_executive_pulse",
        "lookup_student_360_diagnostic",
        "analyze_timetable_and_exam_readiness",
        "inspect_clearance_and_service_bottlenecks",
        "inspect_facilities_assets_and_maintenance",
        "inspect_ministry_compliance_and_quotas",
        "prepare_governed_action_proposal",
    ]
    if can_view_finance_kpis(user.roles):
        tools.insert(1, "analyze_finance_and_receivables")
    if caller_scope == "ADMIN_FINANCE":
        tools.append("inspect_hr_workload_and_payroll")
    return tools


async def _run_tool_get_executive_pulse(
    db: AsyncSession, *, tenant: TenantContext, locale: str
) -> dict[str, Any]:
    is_ar = locale != "en"
    terms = get_sector_terminology(tenant.institution_type, locale)
    active_students = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM students WHERE status = 'ACTIVE'", default=0))
    active_staff = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM staff_profiles WHERE is_active = TRUE", default=0))
    open_admissions = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM admission_applications WHERE status IN ('APPLIED','UNDER_REVIEW')", default=0))
    pending_inst = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM approval_instances WHERE status = 'PENDING'", default=0))
    pending_req = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM approval_requests WHERE status = 'PENDING'", default=0))
    pending_approvals = pending_inst + pending_req

    campuses_cnt = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM campuses WHERE is_active = TRUE", default=0))
    years_cnt = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM academic_years", default=0))
    grades_cnt = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM programs_or_grades", default=0))
    sections_cnt = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM sections", default=0))
    fee_struct_cnt = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM fee_structures WHERE is_active = TRUE", default=0))
    rooms_cnt = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM facility_rooms WHERE is_active = TRUE", default=0))
    slots_cnt = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM timetable_schedule_slots WHERE status = 'ACTIVE'", default=0))

    att_rows = await _safe_query_mappings(
        db,
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status IN ('PRESENT','LATE','EXCUSED') THEN 1 ELSE 0 END) AS present_cnt
        FROM course_lecture_attendance_records
        """,
    )
    att_total = int((att_rows[0]["total"] if att_rows else 0) or 0)
    att_present = int((att_rows[0]["present_cnt"] if att_rows else 0) or 0)
    att_rate = round((att_present / att_total) * 100.0, 1) if att_total > 0 else None

    open_tickets = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM room_maintenance_tickets WHERE status IN ('OPEN','IN_PROGRESS')", default=0))
    low_stock = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM campus_store_items WHERE is_active = TRUE AND stock_on_hand <= reorder_threshold", default=0))
    clr_holds = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM student_clearance_requests WHERE status IN ('ON_HOLD','IN_REVIEW')", default=0))

    gaps: list[str] = []
    if fee_struct_cnt == 0:
        gaps.append("لا توجد هياكل رسوم مفعّلة بعد" if is_ar else "No active fee structures configured")
    if rooms_cnt == 0:
        gaps.append("لم تُسجّل قاعات دراسية بعد" if is_ar else "No active facility rooms registered")
    if slots_cnt == 0:
        gaps.append("لم يتم بناء جدول دراسي نشط بعد" if is_ar else "No active timetable slots built")
    if sections_cnt == 0:
        gaps.append("لا توجد شعب دراسية بعد" if is_ar else "No academic sections created")

    data = {
        "active_students": active_students,
        "active_staff": active_staff,
        "open_admissions": open_admissions,
        "pending_approvals": pending_approvals,
        "attendance_rate_pct": att_rate,
        "attendance_records_count": att_total,
        "setup_counts": {
            "campuses": campuses_cnt,
            "academic_years": years_cnt,
            "programs_or_grades": grades_cnt,
            "sections": sections_cnt,
            "active_fee_structures": fee_struct_cnt,
            "active_rooms": rooms_cnt,
            "active_timetable_slots": slots_cnt,
        },
        "setup_readiness_gaps": gaps,
        "active_alerts": {
            "open_maintenance_tickets": open_tickets,
            "low_stock_store_items": low_stock,
            "clearance_requests_on_hold": clr_holds,
        },
    }
    kpis = [
        {"label": f"إجمالي {terms['learner_plural']}" if is_ar else f"Active {terms['learner_plural'].title()}", "value": str(active_students), "tone": "info"},
        {"label": f"الكادر النشط" if is_ar else "Active Staff", "value": str(active_staff), "tone": "info"},
        {"label": "طلبات قبول مفتوحة" if is_ar else "Open Admissions", "value": str(open_admissions), "tone": "warn" if open_admissions else "ok"},
        {"label": "تنبيهات / اعتمادات معلّقة" if is_ar else "Alerts / Pending Approvals", "value": f"{open_tickets + low_stock + clr_holds} / {pending_approvals}", "tone": "warn" if (pending_approvals or open_tickets or clr_holds) else "ok"},
    ]
    actions = [
        {"id": "nav-admissions", "kind": "module", "label": "القبول والتسجيل" if is_ar else "Admissions", "target": "admissions"},
        {"id": "nav-approvals", "kind": "module", "label": "بوابة الاعتمادات" if is_ar else "Approvals Hub", "target": "approvals"},
    ]
    return {
        "data": data,
        "reasoning_label": "فحص النبض التنفيذي وجاهزية المؤسسة" if is_ar else "Checked institution executive pulse & readiness gaps",
        "kpis": kpis,
        "tables": [],
        "actions": actions,
    }


async def _run_tool_analyze_finance(
    db: AsyncSession, *, tenant: TenantContext, locale: str
) -> dict[str, Any]:
    is_ar = locale != "en"
    currency = tenant.currency_code or "YER"
    terms = get_sector_terminology(tenant.institution_type, locale)

    active_students = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM students WHERE status = 'ACTIVE'", default=0))
    fin_rows = await _safe_query_mappings(
        db,
        """
        SELECT COUNT(*) AS total_invoices,
               COALESCE(SUM(net_amount), 0) AS total_net,
               COALESCE(SUM(paid_amount), 0) AS total_paid,
               COALESCE(SUM(GREATEST(net_amount - paid_amount, 0)), 0) AS overdue_amount,
               SUM(CASE WHEN status IN ('OVERDUE','PARTIAL','ISSUED','UNPAID') AND net_amount > paid_amount THEN 1 ELSE 0 END) AS unpaid_count,
               SUM(CASE WHEN status = 'OVERDUE' AND net_amount > paid_amount THEN 1 ELSE 0 END) AS strictly_overdue_count
        FROM student_invoices
        WHERE status NOT IN ('VOID', 'CANCELLED')
        """,
    )
    fr = fin_rows[0] if fin_rows else {}
    t_net = float(fr.get("total_net") or 0)
    t_paid = float(fr.get("total_paid") or 0)
    t_due = float(fr.get("overdue_amount") or 0)
    unpaid_cnt = int(fr.get("unpaid_count") or 0)
    strictly_overdue = int(fr.get("strictly_overdue_count") or 0)
    collection_rate = round((t_paid / t_net) * 100.0, 1) if t_net > 0 else 0.0

    unbilled_students = int(
        await _safe_query_scalar(
            db,
            """
            SELECT COUNT(*)
            FROM students s
            WHERE s.status = 'ACTIVE'
              AND NOT EXISTS (
                  SELECT 1 FROM student_invoices si
                  WHERE si.student_id = s.id AND si.status NOT IN ('VOID', 'CANCELLED')
              )
            """,
            default=0,
        )
    )
    active_fee_structures = int(
        await _safe_query_scalar(db, "SELECT COUNT(*) FROM fee_structures WHERE is_active = TRUE", default=0)
    )
    pending_receipts = int(
        await _safe_query_scalar(db, "SELECT COUNT(*) FROM payment_receipts WHERE verification_status = 'PENDING_VERIFICATION'", default=0)
    )
    pending_approvals = int(
        await _safe_query_scalar(db, "SELECT COUNT(*) FROM approval_requests WHERE status = 'PENDING'", default=0)
    ) + int(
        await _safe_query_scalar(db, "SELECT COUNT(*) FROM approval_instances WHERE status = 'PENDING'", default=0)
    )
    bank_summary = await _safe_query_mappings(
        db,
        "SELECT COUNT(*) AS bank_cnt, COALESCE(SUM(opening_balance), 0) AS total_opening FROM bank_accounts WHERE is_active = TRUE",
    )
    latest_payroll = await _safe_query_mappings(
        db,
        "SELECT run_code, period_month, status, total_net, currency_code FROM hr_payroll_runs ORDER BY created_at DESC LIMIT 1",
    )

    why_signals: list[str] = []
    if active_fee_structures == 0:
        why_signals.append("لا توجد هياكل رسوم مفعّلة، مما يمنع الفوترة الآلية للطلاب." if is_ar else "Zero active fee structures configured, blocking automated billing.")
    if unbilled_students > 0:
        why_signals.append(
            f"يوجد {unbilled_students} من {terms['learner_plural']} النشطين لم تُصدر لهم فواتير بعد."
            if is_ar
            else f"{unbilled_students} active {terms['learner_plural']} have no issued tuition invoices yet."
        )
    if pending_receipts > 0:
        why_signals.append(
            f"{pending_receipts} إيصالات دفع بانتظار التحقق المحاسبي (تُخفض نسبة التحصيل الظاهرة)."
            if is_ar
            else f"{pending_receipts} payment receipts are awaiting verification (suppressing realized collection rate)."
        )
    if strictly_overdue > 0:
        why_signals.append(
            f"{strictly_overdue} فواتير متأخرة عن تاريخ الاستحقاق."
            if is_ar
            else f"{strictly_overdue} invoices are strictly past due date."
        )

    data = {
        "currency": currency,
        "active_students": active_students,
        "total_invoices": int(fr.get("total_invoices") or 0),
        "total_billed": t_net,
        "total_collected": t_paid,
        "collection_rate_pct": collection_rate,
        "receivables_due": t_due,
        "unpaid_invoices_count": unpaid_cnt,
        "strictly_overdue_invoices_count": strictly_overdue,
        "unbilled_active_students_count": unbilled_students,
        "active_fee_structures_count": active_fee_structures,
        "pending_receipts": pending_receipts,
        "pending_approvals": pending_approvals,
        "active_bank_accounts": int((bank_summary[0]["bank_cnt"] if bank_summary else 0) or 0),
        "bank_opening_total": float((bank_summary[0]["total_opening"] if bank_summary else 0) or 0),
        "latest_payroll_run": latest_payroll[0] if latest_payroll else None,
        "root_cause_signals": why_signals,
    }
    kpis = [
        {"label": f"إجمالي {terms['learner_plural']}" if is_ar else f"Active {terms['learner_plural'].title()}", "value": str(active_students), "tone": "info"},
        {"label": "نسبة التحصيل" if is_ar else "Collection Rate", "value": f"{collection_rate}%", "tone": "ok" if collection_rate >= 70 else "warn"},
        {"label": "الذمم المستحقة" if is_ar else "Receivables Due", "value": _fmt_money(t_due, currency), "tone": "warn" if t_due > 0 else "ok"},
        {"label": "إيصالات / اعتمادات معلقة" if is_ar else "Pending Receipts / Approvals", "value": f"{pending_receipts} / {pending_approvals}", "tone": "warn" if (pending_receipts or pending_approvals) else "ok"},
    ]
    tables: list[dict[str, Any]] = []
    if latest_payroll:
        pr = latest_payroll[0]
        tables.append(
            {
                "title": "آخر مسير رواتب (P14)" if is_ar else "Latest Payroll Run (P14)",
                "columns": ["الرمز", "الفترة", "الصافي", "الحالة"] if is_ar else ["Code", "Period", "Net", "Status"],
                "rows": [[str(pr["run_code"]), str(pr["period_month"]), _fmt_money(float(pr["total_net"] or 0), str(pr["currency_code"] or currency)), str(pr["status"])]],
            }
        )
    actions = [
        {"id": "nav-finance", "kind": "module", "label": "الرسوم والمالية" if is_ar else "Tuition & Finance", "target": "finance"},
        {"id": "nav-approvals", "kind": "module", "label": "بوابة الاعتمادات" if is_ar else "Approvals Hub", "target": "approvals"},
    ]
    return {
        "data": data,
        "reasoning_label": "تحليل مؤشرات التحصيل والرسوم والطلاب غير المفوترين" if is_ar else "Analyzed fee collection, receivables & unbilled students",
        "kpis": kpis,
        "tables": tables,
        "actions": actions,
    }


async def _run_tool_lookup_student_360(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    user: AuthenticatedUser,
    caller_scope: str,
    locale: str,
    prompt: str,
    history: list[dict[str, str]],
    student_query: str | None = None,
) -> dict[str, Any]:
    is_ar = locale != "en"
    currency = tenant.currency_code or "YER"

    # Strict RBAC: STUDENT/PARENT can ONLY ever look up themselves or their own children
    if caller_scope == "STUDENT":
        stu_rows = await _safe_query_mappings(
            db,
            "SELECT id::text AS id FROM students WHERE user_id = CAST(:uid AS uuid) LIMIT 1",
            {"uid": user.user_id},
        )
        if not stu_rows:
            return {"data": {"found": False, "note": "No linked student record."}, "reasoning_label": "التحقق من ملف الطالب الشخصي" if is_ar else "Checked own student record", "kpis": [], "tables": [], "actions": []}
        prof, k, t, a = await _load_single_student_360(db, student_id=stu_rows[0]["id"], currency=currency, is_ar=is_ar, surface_prefix="portal")
        return {"data": prof, "reasoning_label": "فحص ملفي الأكاديمي ومقعد الاختبار وموانع الإخلاء" if is_ar else "Checked own academic standing, exam seat & clearance holds", "kpis": k, "tables": t, "actions": a}

    if caller_scope == "PARENT":
        child_rows = await _safe_query_mappings(
            db,
            """
            SELECT s.id::text AS id FROM guardians g
            JOIN student_guardians sg ON sg.guardian_id = g.id
            JOIN students s ON s.id = sg.student_id
            WHERE g.user_id = CAST(:uid AS uuid) LIMIT 5
            """,
            {"uid": user.user_id},
        )
        if not child_rows:
            return {"data": {"found": False, "children": []}, "reasoning_label": "التحقق من ملفات الأبناء المرتبطين" if is_ar else "Checked linked children profiles", "kpis": [], "tables": [], "actions": []}
        children_data = []
        k_all, t_all, a_all = [], [], []
        for idx, ch in enumerate(child_rows):
            prof, k, t, a = await _load_single_student_360(db, student_id=ch["id"], currency=currency, is_ar=is_ar, surface_prefix="portal")
            children_data.append(prof)
            if idx == 0:
                k_all, t_all, a_all = k, t, a
        return {"data": {"children": children_data}, "reasoning_label": "فحص الحالة الأكاديمية والمالية للأبناء" if is_ar else "Checked linked children academic & clearance status", "kpis": k_all, "tables": t_all, "actions": a_all}

    hint = (student_query or "").strip() or _extract_student_hint(prompt)
    if not hint and history:
        for prev in reversed(history[-6:]):
            h_found = _extract_student_hint(str(prev.get("text") or ""))
            if h_found:
                hint = h_found
                break

    matched_id = None
    if hint:
        found = await _safe_query_mappings(
            db,
            """
            SELECT id::text AS id FROM students
            WHERE UPPER(admission_no) = UPPER(:exact)
               OR full_name_ar ILIKE :pat OR full_name_en ILIKE :pat
            ORDER BY created_at DESC LIMIT 1
            """,
            {"exact": hint, "pat": f"%{hint}%"},
        )
        if found:
            matched_id = found[0]["id"]
    if not matched_id:
        any_stu = await _safe_query_mappings(
            db, "SELECT id::text AS id FROM students WHERE status = 'ACTIVE' ORDER BY created_at DESC LIMIT 1"
        )
        if any_stu:
            matched_id = any_stu[0]["id"]

    if not matched_id:
        return {"data": {"found": False, "hint": hint}, "reasoning_label": "البحث في سجل الطلاب" if is_ar else "Searched student records", "kpis": [], "tables": [], "actions": []}

    prof, k, t, a = await _load_single_student_360(db, student_id=matched_id, currency=currency, is_ar=is_ar, surface_prefix="admin")
    blockers = [
        f"{h.get('station_code')}: {h.get('auto_detected_hold_detail') or h.get('decision')}"
        for h in (prof.get("clearance_holds") or [])
        if str(h.get("decision") or "").upper() in {"HOLD", "HOLD_ACTIVE", "REJECTED"}
    ]
    prof["active_clearance_blockers"] = blockers
    prof["diagnostic_summary"] = {
        "has_deprivation_risk": bool(prof.get("deprivation_risk")),
        "has_overdue_balance": float(prof.get("invoice_balance_due") or 0) > 0,
        "has_clearance_holds": len(blockers) > 0,
        "has_exam_seat": len(prof.get("exam_seats") or []) > 0,
    }
    label_name = prof.get("admission_no") or hint or ""
    return {
        "data": prof,
        "reasoning_label": f"تشخيص ملف الطالب الشامل ({label_name})" if is_ar else f"Diagnosed Student 360 profile ({label_name})",
        "kpis": k,
        "tables": t,
        "actions": a,
    }


async def _run_tool_timetable_and_exam_readiness(
    db: AsyncSession, *, locale: str
) -> dict[str, Any]:
    is_ar = locale != "en"
    active_students = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM students WHERE status = 'ACTIVE'", default=0))
    total_sections = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM sections", default=0))
    slots_cnt = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM timetable_schedule_slots WHERE status = 'ACTIVE'", default=0))
    room_clashes = int(
        await _safe_query_scalar(
            db,
            """
            SELECT COUNT(*) FROM (
                SELECT day_of_week, room_id, start_time
                FROM timetable_schedule_slots
                WHERE status = 'ACTIVE' AND room_id IS NOT NULL
                GROUP BY day_of_week, room_id, start_time
                HAVING COUNT(*) > 1
            ) c
            """,
            default=0,
        )
    )
    inst_clashes = int(
        await _safe_query_scalar(
            db,
            """
            SELECT COUNT(*) FROM (
                SELECT day_of_week, instructor_user_id, start_time
                FROM timetable_schedule_slots
                WHERE status = 'ACTIVE' AND instructor_user_id IS NOT NULL
                GROUP BY day_of_week, instructor_user_id, start_time
                HAVING COUNT(*) > 1
            ) c
            """,
            default=0,
        )
    )
    unscheduled_sections = int(
        await _safe_query_scalar(
            db,
            """
            SELECT COUNT(*) FROM sections sec
            WHERE NOT EXISTS (
                SELECT 1 FROM timetable_schedule_slots ts
                WHERE ts.status = 'ACTIVE'
                  AND (ts.section_code = sec.section_code OR ts.section_code = sec.name_en OR ts.section_code = sec.name_ar)
            )
            """,
            default=0,
        )
    )
    overcrowded = await _safe_query_mappings(
        db,
        """
        SELECT ts.course_code, ts.section_code, ts.enrolled_count, fr.room_code, fr.seating_capacity
        FROM timetable_schedule_slots ts
        JOIN facility_rooms fr ON fr.id = ts.room_id
        WHERE ts.status = 'ACTIVE' AND ts.enrolled_count > fr.seating_capacity
        LIMIT 6
        """,
    )
    exam_sessions = await _safe_query_mappings(
        db,
        """
        SELECT ets.id::text AS id, ets.course_code, ets.exam_title_ar, ets.exam_title_en,
               ets.exam_date::text AS exam_date, ets.status,
               (SELECT COUNT(*) FROM exam_seat_assignments esa WHERE esa.exam_session_id = ets.id) AS seated_cnt,
               (SELECT COUNT(*) FROM exam_proctor_assignments epa WHERE epa.exam_session_id = ets.id) AS proctor_cnt
        FROM exam_timetable_sessions ets
        ORDER BY ets.exam_date ASC NULLS LAST
        LIMIT 8
        """,
    )
    total_seated = int(await _safe_query_scalar(db, "SELECT COUNT(DISTINCT student_id) FROM exam_seat_assignments", default=0))
    proctor_gap_sessions = [s for s in exam_sessions if int(s.get("proctor_cnt") or 0) == 0]
    coverage_pct = round((total_seated / active_students) * 100.0, 1) if active_students > 0 else 0.0

    data = {
        "active_timetable_slots": slots_cnt,
        "room_clashes": room_clashes,
        "instructor_clashes": inst_clashes,
        "total_sections": total_sections,
        "unscheduled_sections_count": unscheduled_sections,
        "room_capacity_bottlenecks": overcrowded,
        "exam_sessions_count": len(exam_sessions),
        "seated_students_distinct": total_seated,
        "active_students": active_students,
        "exam_seating_coverage_pct": coverage_pct,
        "sessions_missing_proctors_count": len(proctor_gap_sessions),
        "exam_sessions": exam_sessions,
    }
    kpis = [
        {"label": "حصص / محاضرات نشطة (P11)" if is_ar else "Active Slots (P11)", "value": str(slots_cnt), "tone": "info"},
        {"label": "تعارضات قاعة / مدرس" if is_ar else "Room / Staff Clashes", "value": f"{room_clashes} / {inst_clashes}", "tone": "danger" if (room_clashes or inst_clashes) else "ok"},
        {"label": "تغطية مقاعد الاختبار" if is_ar else "Exam Seating Coverage", "value": f"{coverage_pct}%", "tone": "ok" if coverage_pct >= 90 else "warn"},
        {"label": "جلسات بلا مراقبين" if is_ar else "Proctor Gaps", "value": str(len(proctor_gap_sessions)), "tone": "warn" if proctor_gap_sessions else "ok"},
    ]
    tables: list[dict[str, Any]] = []
    if exam_sessions:
        tables.append(
            {
                "title": "جاهزية جلسات الاختبارات والمراقبة (P11)" if is_ar else "Exam Sessions & Proctor Readiness (P11)",
                "columns": ["المقرر", "التاريخ", "المسكنون", "المراقبون", "الحالة"] if is_ar else ["Course", "Date", "Seated", "Proctors", "Status"],
                "rows": [
                    [
                        str(s.get("course_code") or s.get("exam_title_ar" if is_ar else "exam_title_en") or "-"),
                        str(s.get("exam_date") or "-"),
                        str(s.get("seated_cnt") or 0),
                        str(s.get("proctor_cnt") or 0),
                        str(s.get("status") or "-"),
                    ]
                    for s in exam_sessions[:6]
                ],
            }
        )
    actions = [
        {"id": "nav-timetable", "kind": "module", "label": "الجداول وتسكين الاختبارات (P11)" if is_ar else "Timetable & Exams (P11)", "target": "timetable"},
        {"id": "pdf-schedule", "kind": "pdf", "label": "تحميل الجدول الدراسي PDF" if is_ar else "Download Timetable PDF", "target": "/api/v1/timetabling-exams/schedule.pdf"},
    ]
    return {
        "data": data,
        "reasoning_label": "فحص جاهزية الجداول وتسكين قاعات الاختبارات والمراقبين" if is_ar else "Analyzed timetable clashes, exam seating coverage & proctor gaps",
        "kpis": kpis,
        "tables": tables,
        "actions": actions,
    }


async def _run_tool_clearance_bottlenecks(
    db: AsyncSession, *, locale: str
) -> dict[str, Any]:
    is_ar = locale != "en"
    req_by_status = await _safe_query_mappings(
        db,
        "SELECT status, COUNT(*) AS cnt FROM student_clearance_requests GROUP BY status",
    )
    holds_by_station = await _safe_query_mappings(
        db,
        """
        SELECT scs.station_code,
               COALESCE(cws.name_ar, scs.station_code) AS name_ar,
               COALESCE(cws.name_en, scs.station_code) AS name_en,
               COUNT(*) AS hold_count,
               COALESCE(SUM(scs.hold_amount), 0) AS total_hold_amount
        FROM student_clearance_signoffs scs
        LEFT JOIN clearance_workflow_stations cws ON cws.id = scs.station_id
        WHERE scs.decision IN ('HOLD', 'HOLD_ACTIVE', 'REJECTED', 'PENDING')
        GROUP BY scs.station_code, cws.name_ar, cws.name_en
        ORDER BY hold_count DESC
        LIMIT 8
        """,
    )
    overdue_loans = int(
        await _safe_query_scalar(
            db,
            "SELECT COUNT(*) FROM library_circulation_loans WHERE status = 'OVERDUE' OR (status = 'CHECKED_OUT' AND due_at < NOW())",
            default=0,
        )
    )
    open_custody = int(
        await _safe_query_scalar(
            db,
            "SELECT COUNT(*) FROM asset_custody_assignments WHERE status IN ('ACTIVE', 'DAMAGED_UNSETTLED')",
            default=0,
        )
    )
    active_dorms = int(
        await _safe_query_scalar(db, "SELECT COUNT(*) FROM dorm_allocations WHERE status = 'ACTIVE'", default=0)
    )
    active_routes = int(
        await _safe_query_scalar(db, "SELECT COUNT(*) FROM transport_routes WHERE is_active = TRUE", default=0)
    )

    total_stuck = sum(int(h.get("hold_count") or 0) for h in holds_by_station)
    data = {
        "clearance_requests_by_status": req_by_status,
        "stuck_holds_by_station": holds_by_station,
        "total_stuck_station_holds": total_stuck,
        "cross_module_blockers": {
            "overdue_library_loans": overdue_loans,
            "open_lab_custody_items": open_custody,
            "active_dorm_allocations": active_dorms,
            "active_transport_routes": active_routes,
        },
    }
    kpis = [
        {"label": "موانع إخلاء معلّقة (P12)" if is_ar else "Stuck Clearance Holds (P12)", "value": str(total_stuck), "tone": "warn" if total_stuck else "ok"},
        {"label": "إعارات مكتبة متأخرة" if is_ar else "Overdue Library Loans", "value": str(overdue_loans), "tone": "warn" if overdue_loans else "ok"},
        {"label": "عُهد مختبرات مفتوحة" if is_ar else "Open Lab Custody", "value": str(open_custody), "tone": "info"},
        {"label": "خطوط نقل نشطة" if is_ar else "Active Bus Routes", "value": str(active_routes), "tone": "info"},
    ]
    tables = []
    if holds_by_station:
        tables.append(
            {
                "title": "اختناقات محطات إخلاء الطرف (P12)" if is_ar else "Clearance Station Bottlenecks (P12)",
                "columns": ["المحطة", "الموانع المعلقة", "إجمالي المبلغ"] if is_ar else ["Station", "Held Count", "Hold Amount"],
                "rows": [
                    [
                        str(h.get("name_ar" if is_ar else "name_en") or h.get("station_code")),
                        str(h.get("hold_count") or 0),
                        f"{float(h.get('total_hold_amount') or 0):,.0f}",
                    ]
                    for h in holds_by_station
                ],
            }
        )
    actions = [
        {"id": "nav-clearance", "kind": "module", "label": "إخلاء الطرف (P12)" if is_ar else "Clearance Hub (P12)", "target": "clearance_release"},
    ]
    return {
        "data": data,
        "reasoning_label": "فحص اختناقات محطات إخلاء الطرف والمكتبة والعُهد" if is_ar else "Inspected clearance station bottlenecks, library loans & custody",
        "kpis": kpis,
        "tables": tables,
        "actions": actions,
    }


async def _run_tool_facilities_and_maintenance(
    db: AsyncSession, *, locale: str
) -> dict[str, Any]:
    is_ar = locale != "en"
    p10_passes = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM security_access_passes WHERE status = 'ACTIVE'", default=0))
    p10_scans_today = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM security_gate_logs WHERE scanned_at >= CURRENT_DATE", default=0))
    p10_denied_today = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM security_gate_logs WHERE scanned_at >= CURRENT_DATE AND decision = 'DENIED'", default=0))
    p10_incidents = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM security_incidents WHERE status IN ('OPEN','INVESTIGATING')", default=0))
    p11_slots = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM timetable_schedule_slots WHERE status = 'ACTIVE'", default=0))
    p11_clashes = int(
        await _safe_query_scalar(
            db,
            """
            SELECT COUNT(*) FROM (
                SELECT day_of_week, room_id, start_time FROM timetable_schedule_slots
                WHERE status = 'ACTIVE' AND room_id IS NOT NULL
                GROUP BY day_of_week, room_id, start_time HAVING COUNT(*) > 1
            ) c
            """,
            default=0,
        )
    )
    p13_routes = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM transport_routes WHERE is_active = TRUE", default=0))
    p13_overdue_loans = int(
        await _safe_query_scalar(
            db,
            "SELECT COUNT(*) FROM library_circulation_loans WHERE status = 'OVERDUE' OR (status = 'CHECKED_OUT' AND due_at < NOW())",
            default=0,
        )
    )
    p15_assets = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM fixed_assets WHERE status = 'ACTIVE'", default=0))
    p15_low_stock = await _safe_query_mappings(
        db,
        """
        SELECT sku, name_ar, name_en, stock_on_hand, reorder_threshold
        FROM campus_store_items
        WHERE is_active = TRUE AND stock_on_hand <= reorder_threshold
        ORDER BY stock_on_hand ASC LIMIT 6
        """,
    )
    p15_open_tickets = await _safe_query_mappings(
        db,
        """
        SELECT t.ticket_number, t.issue_category, t.priority, t.status, t.title, fr.room_code
        FROM room_maintenance_tickets t
        LEFT JOIN facility_rooms fr ON fr.id = t.room_id
        WHERE t.status IN ('OPEN', 'IN_PROGRESS')
        ORDER BY t.created_at DESC LIMIT 8
        """,
    )

    data = {
        "p10_active_passes": p10_passes,
        "p10_gate_scans_today": p10_scans_today,
        "p10_denied_scans_today": p10_denied_today,
        "p10_open_incidents": p10_incidents,
        "p11_active_slots": p11_slots,
        "p11_room_clashes": p11_clashes,
        "p13_active_bus_routes": p13_routes,
        "p13_overdue_library_loans": p13_overdue_loans,
        "p15_active_fixed_assets": p15_assets,
        "p15_low_stock_items": p15_low_stock,
        "p15_open_maintenance_tickets": p15_open_tickets,
    }
    kpis = [
        {"label": "تصاريح البوابة النشطة (P10)" if is_ar else "Active Gate Passes (P10)", "value": f"{p10_passes} ({p10_scans_today} today)", "tone": "info"},
        {"label": "الجداول / التعارضات (P11)" if is_ar else "Timetable / Clashes (P11)", "value": f"{p11_slots} / {p11_clashes}", "tone": "danger" if p11_clashes else "ok"},
        {"label": "حافلات / إعارات متأخرة (P13)" if is_ar else "Bus Routes / Overdue Loans", "value": f"{p13_routes} / {p13_overdue_loans}", "tone": "warn" if p13_overdue_loans else "ok"},
        {"label": "نقص المخزن / صيانة مفتوحة (P15)" if is_ar else "Low Stock / Open Tickets", "value": f"{len(p15_low_stock)} / {len(p15_open_tickets)}", "tone": "warn" if (p15_low_stock or p15_open_tickets) else "ok"},
    ]
    tables: list[dict[str, Any]] = []
    if p15_low_stock:
        tables.append(
            {
                "title": "أصناف مخزن وصلت حد إعادة الطلب (P15)" if is_ar else "Low-Stock Campus Store Items (P15)",
                "columns": ["SKU", "الصنف", "الرصيد", "الحد الأدنى"] if is_ar else ["SKU", "Item", "On Hand", "Threshold"],
                "rows": [
                    [str(i["sku"]), str(i["name_ar" if is_ar else "name_en"]), str(i["stock_on_hand"]), str(i["reorder_threshold"])]
                    for i in p15_low_stock
                ],
            }
        )
    if p15_open_tickets:
        tables.append(
            {
                "title": "بلاغات صيانة القاعات المفتوحة (P15)" if is_ar else "Open Room Maintenance Tickets (P15)",
                "columns": ["الرقم", "القاعة", "الفئة", "الأولوية", "الحالة"] if is_ar else ["Ticket", "Room", "Category", "Priority", "Status"],
                "rows": [
                    [str(t["ticket_number"]), str(t.get("room_code") or "-"), str(t["issue_category"]), str(t["priority"]), str(t["status"])]
                    for t in p15_open_tickets
                ],
            }
        )
    actions = [
        {"id": "nav-assets", "kind": "module", "label": "الأصول والصيانة (P15)" if is_ar else "Assets & Maintenance (P15)", "target": "assets_maintenance"},
        {"id": "pdf-assets", "kind": "pdf", "label": "سجل الأصول الثابتة PDF" if is_ar else "Assets Register PDF", "target": "/api/v1/assets-maintenance/assets/register.pdf"},
    ]
    return {
        "data": data,
        "reasoning_label": "فحص تصاريح الأمن وبلاغات الصيانة ونقص المخزن" if is_ar else "Inspected security gate passes, maintenance tickets & low-stock items",
        "kpis": kpis,
        "tables": tables,
        "actions": actions,
    }


async def _run_tool_hr_workload_and_payroll(
    db: AsyncSession, *, tenant: TenantContext, user: AuthenticatedUser, locale: str
) -> dict[str, Any]:
    is_ar = locale != "en"
    currency = tenant.currency_code or "YER"
    contracts_cnt = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM hr_staff_contracts WHERE status = 'ACTIVE'", default=0))
    quorum_sum = float(await _safe_query_scalar(db, "SELECT COALESCE(SUM(weekly_quorum_hours), 0) FROM hr_staff_contracts WHERE status = 'ACTIVE'", default=0))
    visiting_cnt = int(await _safe_query_scalar(db, "SELECT COUNT(*) FROM hr_staff_contracts WHERE status = 'ACTIVE' AND contract_type ILIKE '%HOURLY%' OR (status = 'ACTIVE' AND contract_type ILIKE '%VISITING%')", default=0))
    delivered_hours = float(await _safe_query_scalar(db, "SELECT COALESCE(SUM(delivered_teaching_hours), 0) FROM hr_staff_attendance_adjustments", default=0))

    workload_rows = await _safe_query_mappings(
        db,
        """
        SELECT c.contract_number, u.full_name_ar, u.full_name_en, c.weekly_quorum_hours,
               COUNT(ts.id) AS scheduled_slots
        FROM hr_staff_contracts c
        LEFT JOIN users u ON u.id = c.user_id
        LEFT JOIN timetable_schedule_slots ts ON ts.instructor_user_id = c.user_id AND ts.status = 'ACTIVE'
        WHERE c.status = 'ACTIVE'
        GROUP BY c.contract_number, u.full_name_ar, u.full_name_en, c.weekly_quorum_hours
        ORDER BY scheduled_slots DESC LIMIT 8
        """,
    )
    latest_payroll = []
    if can_view_finance_kpis(user.roles):
        latest_payroll = await _safe_query_mappings(
            db,
            "SELECT run_code, period_month, status, total_gross, total_deductions, total_net, currency_code FROM hr_payroll_runs ORDER BY created_at DESC LIMIT 2",
        )

    data = {
        "active_contracts": contracts_cnt,
        "total_weekly_quorum_hours": quorum_sum,
        "visiting_or_hourly_contracts": visiting_cnt,
        "delivered_teaching_hours_logged": delivered_hours,
        "faculty_workload_sample": workload_rows,
        "latest_payroll_runs": latest_payroll if can_view_finance_kpis(user.roles) else "RESTRICTED",
    }
    kpis = [
        {"label": "العقود النشطة (P14)" if is_ar else "Active Contracts (P14)", "value": str(contracts_cnt), "tone": "info"},
        {"label": "إجمالي النصاب الأسبوعي" if is_ar else "Total Weekly Quorum", "value": f"{quorum_sum:g} hrs", "tone": "info"},
        {"label": "عقود ساعات / زائرون" if is_ar else "Visiting / Hourly", "value": str(visiting_cnt), "tone": "info"},
        {"label": "ساعات تدريس مسجلة" if is_ar else "Logged Teaching Hours", "value": f"{delivered_hours:g} hrs", "tone": "ok"},
    ]
    tables = []
    if latest_payroll and can_view_finance_kpis(user.roles):
        tables.append(
            {
                "title": "آخر مسيرات الرواتب (P14)" if is_ar else "Latest Payroll Runs (P14)",
                "columns": ["الرمز", "الفترة", "الصافي", "الحالة"] if is_ar else ["Code", "Period", "Net", "Status"],
                "rows": [
                    [str(p["run_code"]), str(p["period_month"]), _fmt_money(float(p["total_net"] or 0), str(p["currency_code"] or currency)), str(p["status"])]
                    for p in latest_payroll
                ],
            }
        )
    actions = [
        {"id": "nav-hr", "kind": "module", "label": "الموارد البشرية والرواتب (P14)" if is_ar else "HR & Payroll (P14)", "target": "hr"},
    ]
    return {
        "data": data,
        "reasoning_label": "مراجعة النصاب التدريسي والعقود وحالة الرواتب" if is_ar else "Reviewed faculty workload quorum, contracts & payroll runs",
        "kpis": kpis,
        "tables": tables,
        "actions": actions,
    }


async def _run_tool_ministry_compliance_and_quotas(
    db: AsyncSession, *, tenant: TenantContext, locale: str
) -> dict[str, Any]:
    """RBAC-guarded 10th live tool (P18): Ministry license, OAS seat quotas, CAQAY & MoE exam readiness."""
    is_ar = locale != "en"
    from app.modules.ministry_integration.service import (
        compute_caqay_readiness,
        get_current_academic_year_id,
        load_ministry_profile,
    )
    from app.modules.ministry_integration.router import _is_higher_ed_type, _list_enriched_quotas

    profile = await load_ministry_profile(db, include_secrets=False)
    # Strip any masked secret strings from LLM tool context so zero credential hints ever egress
    safe_profile = None
    if profile:
        safe_profile = {
            k: v
            for k, v in profile.items()
            if not k.endswith("_masked") and not k.startswith("_")
        }

    ay_id = await get_current_academic_year_id(db)
    quotas = await _list_enriched_quotas(db, ay_id)
    total_approved = sum(int(q["approved_seat_capacity"] or 0) for q in quotas)
    total_enrolled = sum(int(q["enrolled_count"] or 0) for q in quotas)
    total_remaining = sum(int(q["remaining_seats"] or 0) for q in quotas)
    active_clients = int(
        await _safe_query_scalar(db, "SELECT COUNT(*) FROM ministry_api_clients WHERE is_active = TRUE", default=0)
    )
    is_he = _is_higher_ed_type(tenant.institution_type)
    caqay = await compute_caqay_readiness(db, ay_id) if is_he else None

    g9_12 = None
    if not is_he:
        rows = await _safe_query_mappings(
            db,
            """
            SELECT COUNT(*)::int AS total_candidates,
                   SUM(CASE WHEN grade9_or_12_candidate_seat_no IS NOT NULL THEN 1 ELSE 0 END)::int AS with_seat_no,
                   SUM(CASE WHEN continuous_assessment_locked = TRUE THEN 1 ELSE 0 END)::int AS locked_scores
            FROM ministry_student_records
            WHERE ministry_exam_grade_level IN ('GRADE_9', 'GRADE_12')
            """,
        )
        g9_12 = rows[0] if rows else {"total_candidates": 0, "with_seat_no": 0, "locked_scores": 0}

    lic_days = safe_profile.get("license_days_remaining") if safe_profile else None
    data = {
        "profile": safe_profile,
        "quota_summary": {
            "programs_configured": len(quotas),
            "total_approved_seats": total_approved,
            "total_enrolled_seats": total_enrolled,
            "total_remaining_seats": total_remaining,
        },
        "quotas": [
            {
                "ministry_program_code": q["ministry_program_code"],
                "program_name_ar": q["program_name_ar"],
                "program_name_en": q["program_name_en"],
                "approved_seat_capacity": q["approved_seat_capacity"],
                "enrolled_count": q["enrolled_count"],
                "remaining_seats": q["remaining_seats"],
                "ministry_scholarship_seats": q["ministry_scholarship_seats"],
            }
            for q in quotas[:15]
        ],
        "active_api_clients": active_clients,
        "caqay_readiness": caqay,
        "moe_exam_candidates_summary": g9_12,
    }
    kpis = [
        {
            "label": "الجهة الوزارية" if is_ar else "Ministry Authority",
            "value": str((safe_profile or {}).get("ministry_authority") or "UNCONFIGURED"),
            "tone": "info" if safe_profile else "warn",
        },
        {
            "label": "الطاقة الاستيعابية المتبقية" if is_ar else "Remaining Seat Quota",
            "value": f"{total_remaining} / {total_approved}",
            "tone": "ok" if total_remaining > 0 else "warn",
        },
        {
            "label": "صلاحية الترخيص" if is_ar else "License Validity",
            "value": f"{lic_days} يوم" if (is_ar and lic_days is not None) else (f"{lic_days}d" if lic_days is not None else "—"),
            "tone": "ok" if (lic_days is not None and lic_days > 90) else "warn",
        },
        {
            "label": ("جاهزية CAQAY" if is_he else "مرشحو التاسع/الثانوية") if is_ar else ("CAQAY Readiness" if is_he else "G9/G12 Candidates"),
            "value": f"{caqay['overall_readiness_pct']}%" if (is_he and caqay) else str((g9_12 or {}).get("total_candidates", 0)),
            "tone": "ok" if (is_he and caqay and caqay["overall_readiness_pct"] >= 80) else "info",
        },
    ]
    tables = []
    if quotas:
        tables.append(
            {
                "title": "الطاقة الاستيعابية المعتمدة لكل تخصص (P18)" if is_ar else "Approved Ministry Seat Quotas (P18)",
                "columns": ["الرمز", "البرنامج", "المعتمد", "المسجل", "المتبقي"] if is_ar else ["Code", "Program", "Approved", "Enrolled", "Remaining"],
                "rows": [
                    [
                        str(q["ministry_program_code"]),
                        str(q["program_name_ar"] if is_ar else q["program_name_en"]),
                        str(q["approved_seat_capacity"]),
                        str(q["enrolled_count"]),
                        str(q["remaining_seats"]),
                    ]
                    for q in quotas[:10]
                ],
            }
        )
    return {
        "data": data,
        "reasoning_label": (
            "فحص الامتثال الوزاري، صلاحية الترخيص، الطاقة الاستيعابية، وجاهزية الاعتماد"
            if is_ar
            else "Inspected Ministry license status, approved OAS seat quotas & CAQAY/MoE readiness"
        ),
        "kpis": kpis,
        "tables": tables,
        "actions": [
            {
                "id": "nav-ministry",
                "kind": "module",
                "label": "بوابة الربط الوزاري (P18)" if is_ar else "Ministry Integration Hub (P18)",
                "target": "ministry_integration",
            }
        ],
    }


async def _run_tool_my_portal_summary(
    db: AsyncSession, *, tenant: TenantContext, user: AuthenticatedUser, caller_scope: str, locale: str
) -> dict[str, Any]:
    is_ar = locale != "en"
    currency = tenant.currency_code or "YER"
    if caller_scope in {"STUDENT", "PARENT"}:
        return await _run_tool_lookup_student_360(
            db, tenant=tenant, user=user, caller_scope=caller_scope, locale=locale, prompt="", history=[]
        )

    # TEACHER (or staff self-summary)
    my_courses = await _safe_query_mappings(
        db,
        "SELECT code, title_ar, title_en, is_published FROM lms_courses WHERE teacher_id = CAST(:uid AS uuid) ORDER BY updated_at DESC NULLS LAST LIMIT 10",
        {"uid": user.user_id},
    )
    my_slots = await _safe_query_mappings(
        db,
        """
        SELECT ts.course_code, ts.course_name_ar, ts.course_name_en, ts.day_of_week,
               ts.start_time::text AS start_time, ts.end_time::text AS end_time,
               fr.room_code, ts.section_code
        FROM timetable_schedule_slots ts
        LEFT JOIN facility_rooms fr ON fr.id = ts.room_id
        WHERE ts.instructor_user_id = CAST(:uid AS uuid) AND ts.status = 'ACTIVE'
        ORDER BY ts.day_of_week, ts.start_time LIMIT 12
        """,
        {"uid": user.user_id},
    )
    my_contract = await _safe_query_mappings(
        db,
        "SELECT contract_number, academic_rank, weekly_quorum_hours, contract_type FROM hr_staff_contracts WHERE user_id = CAST(:uid AS uuid) AND status = 'ACTIVE' LIMIT 1",
        {"uid": user.user_id},
    )
    my_tickets = await _safe_query_mappings(
        db,
        "SELECT ticket_number, title, priority, status FROM room_maintenance_tickets WHERE reported_by_user_id = CAST(:uid AS uuid) ORDER BY created_at DESC LIMIT 6",
        {"uid": user.user_id},
    )
    my_payslip = await _safe_query_mappings(
        db,
        """
        SELECT pi.payslip_serial, pi.net_pay, pr.period_month, pr.currency_code
        FROM hr_payslip_items pi
        JOIN hr_payroll_runs pr ON pr.id = pi.payroll_run_id
        WHERE pi.user_id = CAST(:uid AS uuid)
        ORDER BY pr.created_at DESC LIMIT 1
        """,
        {"uid": user.user_id},
    )
    quorum = float((my_contract[0]["weekly_quorum_hours"] if my_contract else 0) or 0)
    kpis = [
        {"label": "مقرراتي" if is_ar else "My Courses", "value": str(len(my_courses)), "tone": "info"},
        {"label": "محاضرات / حصص مجدولة" if is_ar else "Scheduled Slots", "value": str(len(my_slots)), "tone": "ok"},
        {"label": "النصاب الأسبوعي" if is_ar else "Weekly Quorum", "value": f"{quorum:g} hrs", "tone": "info"},
        {"label": "بلاغات الصيانة الخاصة بي" if is_ar else "My Maintenance Tickets", "value": str(len(my_tickets)), "tone": "warn" if my_tickets else "ok"},
    ]
    tables = []
    if my_slots:
        tables.append(
            {
                "title": "جدولي التدريسي (P11)" if is_ar else "My Teaching Timetable (P11)",
                "columns": ["المقرر", "القاعة", "اليوم", "الوقت"] if is_ar else ["Course", "Room", "Day", "Time"],
                "rows": [
                    [
                        str(s.get("course_code") or s.get("course_name_ar" if is_ar else "course_name_en") or "-"),
                        str(s.get("room_code") or "-"),
                        str(s.get("day_of_week") or "-"),
                        f"{str(s.get('start_time') or '')[:5]}-{str(s.get('end_time') or '')[:5]}",
                    ]
                    for s in my_slots[:8]
                ],
            }
        )
    actions = [
        {"id": "nav-lms", "kind": "module", "label": "استوديو المقررات (LMS)" if is_ar else "LMS Studio", "target": "online_learning"},
        {"id": "nav-timetable", "kind": "module", "label": "الجداول والقاعات (P11)" if is_ar else "Timetable (P11)", "target": "timetable"},
        {"id": "nav-maint", "kind": "module", "label": "بلاغات صيانة القاعات (P15)" if is_ar else "Room Maintenance (P15)", "target": "assets_maintenance"},
    ]
    return {
        "data": {
            "my_courses": my_courses,
            "my_timetable_slots": my_slots,
            "my_workload_contract": my_contract[0] if my_contract else None,
            "my_latest_payslip": my_payslip[0] if my_payslip else None,
            "my_maintenance_tickets": my_tickets,
            "currency": currency,
        },
        "reasoning_label": "فحص جدولي التدريسي ونصابي ومقرراتي وبلاغاتي" if is_ar else "Checked my timetable, teaching quorum, courses & tickets",
        "kpis": kpis,
        "tables": tables,
        "actions": actions,
    }


async def _run_tool_prepare_proposal(
    *,
    tenant: TenantContext,
    user: AuthenticatedUser,
    caller_scope: str,
    locale: str,
    prompt: str,
    args: dict[str, Any],
    precomputed_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    is_ar = locale != "en"
    if precomputed_spec is not None:
        spec = dict(precomputed_spec)
    else:
        action_kind = str(args.get("action_kind") or "").strip().upper()
        if action_kind == "OPEN_MAINTENANCE_TICKET":
            room_code = str(args.get("room_code") or "").strip().upper()
            issue_cat = str(args.get("issue_category") or "").strip().upper()
            issue_desc = str(args.get("issue_description") or "").strip()
            missing = []
            if not room_code:
                missing.append("room_code")
            if not issue_cat and not issue_desc:
                missing.append("issue_category")
            if missing:
                return {
                    "data": {"ok": False, "needs_clarification": True, "missing_fields": missing},
                    "reasoning_label": "طلب توضيح تفاصيل البلاغ قبل تجهيز بطاقة الاعتماد" if is_ar else "Requested missing ticket details before staging proposal",
                    "kpis": [], "tables": [], "actions": [], "pending_action": None,
                }
            if not issue_cat:
                issue_cat = "GENERAL_MAINTENANCE"
            spec = _build_proposal_spec(
                action_kind,
                {"room_code": room_code, "issue_category": issue_cat, "issue_description": issue_desc or prompt},
                issue_desc or prompt,
                locale,
            )
        elif action_kind == "DRAFT_QUIZ_ASSESSMENT":
            if caller_scope not in {"ADMIN_FINANCE", "TEACHER"}:
                return {"data": {"ok": False, "error": "RBAC_FORBIDDEN"}, "reasoning_label": "", "kpis": [], "tables": [], "actions": [], "pending_action": None}
            subj = str(args.get("subject_name") or "").strip()
            if not subj:
                return {"data": {"ok": False, "needs_clarification": True, "missing_fields": ["subject_name"]}, "reasoning_label": "", "kpis": [], "tables": [], "actions": [], "pending_action": None}
            spec = _build_proposal_spec(action_kind, {"subject_name": subj, "question_count": 5}, prompt, locale)
        elif action_kind == "FEE_REMINDER_CAMPAIGN":
            if caller_scope != "ADMIN_FINANCE":
                return {"data": {"ok": False, "error": "RBAC_FORBIDDEN"}, "reasoning_label": "", "kpis": [], "tables": [], "actions": [], "pending_action": None}
            cohort = str(args.get("target_cohort") or "").strip()
            if not cohort:
                return {"data": {"ok": False, "needs_clarification": True, "missing_fields": ["target_cohort"]}, "reasoning_label": "", "kpis": [], "tables": [], "actions": [], "pending_action": None}
            spec = _build_proposal_spec(action_kind, {"target_cohort": cohort}, prompt, locale)
        elif action_kind == "REPROBE_CLEARANCE":
            if caller_scope != "ADMIN_FINANCE":
                return {"data": {"ok": False, "error": "RBAC_FORBIDDEN"}, "reasoning_label": "", "kpis": [], "tables": [], "actions": [], "pending_action": None}
            s_hint = str(args.get("student_hint") or "").strip()
            if not s_hint:
                return {"data": {"ok": False, "needs_clarification": True, "missing_fields": ["student_hint"]}, "reasoning_label": "", "kpis": [], "tables": [], "actions": [], "pending_action": None}
            spec = _build_proposal_spec(action_kind, {"student_hint": s_hint}, prompt, locale)
        elif action_kind == "PROPOSE_TIMETABLE_SEATING":
            if caller_scope != "ADMIN_FINANCE":
                return {"data": {"ok": False, "error": "RBAC_FORBIDDEN"}, "reasoning_label": "", "kpis": [], "tables": [], "actions": [], "pending_action": None}
            spec = _build_proposal_spec(action_kind, {"request_summary": prompt[:180]}, prompt, locale)
        else:
            return {"data": {"ok": False, "error": f"Unknown action_kind: {action_kind}"}, "reasoning_label": "", "kpis": [], "tables": [], "actions": [], "pending_action": None}

    proposal_id = await store_pending_proposal(
        tenant_id=tenant.tenant_id,
        user_id=user.user_id,
        proposal={
            **spec,
            "prompt_sha256": compute_prompt_sha256(prompt),
            "locale": locale,
        },
    )
    pending_action = {
        "proposal_id": proposal_id,
        "action_kind": spec["action_kind"],
        "title": spec["title_ar"] if is_ar else spec["title_en"],
        "summary": spec["summary_ar"] if is_ar else spec["summary_en"],
        "target_module": spec["target_module"],
        "target_endpoint": spec["target_endpoint"],
        "target_queue": "approval_requests",
        "risk_level": spec["risk_level"],
        "requires_confirmation": True,
        "preview_payload": spec["preview_payload"],
        "status": "PENDING_CONFIRMATION",
    }
    return {
        "data": {"ok": True, "staged_for_confirmation": True, "pending_action": pending_action},
        "reasoning_label": (
            f"تجهيز بطاقة اقتراح خاضعة للاعتماد: {spec['title_ar']}"
            if is_ar
            else f"Staged approval-gated proposal: {spec['title_en']}"
        ),
        "kpis": [],
        "tables": [],
        "actions": [],
        "pending_action": pending_action,
    }


async def _dispatch_tool(
    tool_name: str,
    args: dict[str, Any],
    *,
    db: AsyncSession,
    tenant: TenantContext,
    user: AuthenticatedUser,
    caller_scope: str,
    locale: str,
    prompt: str,
    history: list[dict[str, str]],
    allowed_tools: set[str],
) -> dict[str, Any]:
    if tool_name not in allowed_tools:
        return {
            "data": {"ok": False, "error": "RBAC_TOOL_DENIED", "tool": tool_name},
            "reasoning_label": "",
            "kpis": [],
            "tables": [],
            "actions": [],
            "pending_action": None,
        }
    if tool_name == "get_institution_executive_pulse":
        return await _run_tool_get_executive_pulse(db, tenant=tenant, locale=locale)
    if tool_name == "analyze_finance_and_receivables":
        return await _run_tool_analyze_finance(db, tenant=tenant, locale=locale)
    if tool_name == "lookup_student_360_diagnostic":
        return await _run_tool_lookup_student_360(
            db, tenant=tenant, user=user, caller_scope=caller_scope, locale=locale,
            prompt=prompt, history=history, student_query=str(args.get("student_query") or ""),
        )
    if tool_name == "analyze_timetable_and_exam_readiness":
        return await _run_tool_timetable_and_exam_readiness(db, locale=locale)
    if tool_name == "inspect_clearance_and_service_bottlenecks":
        return await _run_tool_clearance_bottlenecks(db, locale=locale)
    if tool_name == "inspect_facilities_assets_and_maintenance":
        return await _run_tool_facilities_and_maintenance(db, locale=locale)
    if tool_name == "inspect_hr_workload_and_payroll":
        return await _run_tool_hr_workload_and_payroll(db, tenant=tenant, user=user, locale=locale)
    if tool_name == "inspect_ministry_compliance_and_quotas":
        return await _run_tool_ministry_compliance_and_quotas(db, tenant=tenant, locale=locale)
    if tool_name == "get_my_portal_summary":
        return await _run_tool_my_portal_summary(db, tenant=tenant, user=user, caller_scope=caller_scope, locale=locale)
    if tool_name == "prepare_governed_action_proposal":
        return await _run_tool_prepare_proposal(
            tenant=tenant, user=user, caller_scope=caller_scope, locale=locale, prompt=prompt, args=args
        )
    return {"data": {"ok": False, "error": f"Unknown tool: {tool_name}"}, "reasoning_label": "", "kpis": [], "tables": [], "actions": [], "pending_action": None}


# ------------------------------------------------------------------
# Humanized Role- & Sector-Aware Persona Prompt
# ------------------------------------------------------------------
def build_humanized_system_persona(
    profile: dict[str, Any],
    *,
    locale: str,
    rag_lines: list[str],
    slot_state: dict[str, Any],
    intent: IntentDecision,
) -> str:
    is_ar = locale != "en"
    terms = get_sector_terminology(profile["institution_type"], locale)
    school = profile["school_name"]
    caller_scope = profile["caller_scope"]
    user_name = profile.get("user_name") or ""
    campus = profile.get("active_campus") or ""
    yr = profile.get("academic_year") or ""
    mod_label = profile.get("active_module_label") or ""

    if caller_scope in {"ADMIN_FINANCE", "OPS_STAFF"}:
        persona_desc = (
            "You are a warm, sharp, seasoned Chief Academic & Financial Advisor working side-by-side with institutional leadership. "
            "Speak like a trusted human colleague—clear, analytical, natural, never stiff corporate boilerplate."
        )
    elif caller_scope == "TEACHER":
        persona_desc = (
            "You are a practical, encouraging Academic & Classroom Co-Teacher. "
            "Help naturally with teaching schedules, workload/quorum, lesson/quiz ideation, and classroom facility issues."
        )
    else:
        persona_desc = (
            "You are a supportive, empathetic Academic Advisor talking directly to a student or parent. "
            "Explain exam halls/seats, attendance, clearance blockers, and fee next steps clearly and warmly."
        )

    lang_rule = (
        "Respond naturally in warm, crisp Modern Standard Arabic (RTL) suitable for Yemeni/Arab educational leaders, teachers, or students."
        if is_ar
        else "Respond naturally in warm, crisp, human English (LTR)."
    )

    slot_guidance = ""
    if slot_state["mode"] == "NEEDS_CLARIFICATION":
        slot_guidance = (
            f"\nSLOT-FILLING DIRECTIVE: The user wants to perform `{slot_state['action_kind']}`, "
            f"but required details are missing: {slot_state['missing_slots']}. "
            "Do NOT call `prepare_governed_action_proposal` yet! Ask ONE friendly, concise clarifying question "
            "so the user can reply with those exact details in the next turn."
        )
    elif slot_state["mode"] == "READY_PROPOSAL":
        slot_guidance = (
            f"\nSLOT-FILLING DIRECTIVE: All required details for `{slot_state['action_kind']}` are now available: "
            f"{json.dumps(slot_state['slots'], ensure_ascii=False)}. "
            "Call `prepare_governed_action_proposal` with these exact values, and explain clearly that zero DB changes "
            "have been committed yet — the user must press Confirm/Reject."
        )
    elif intent.intent_code == "GREETING_SMALLTALK":
        slot_guidance = (
            "\nCONVERSATIONAL RESTRAINT DIRECTIVE: This is a greeting or small talk. "
            "Reply warmly in 2–3 natural sentences referencing the user's role/institution/active screen naturally, "
            "and briefly invite 2–3 helpful things you can explore together. Do NOT dump statistics or KPIs."
        )

    rag_block = ("\nAuthorized Reference Notes:\n" + "\n".join(rag_lines[:4])) if rag_lines else ""

    return f"""{persona_desc}
You serve **{school}** ({terms['institution_label']} · sector: {profile['institution_sector']}).
Always use native educational terminology ({terms['learner_plural']}, {terms['instructor_plural']}, {terms['course_label']}).
NEVER use wholesale, retail, or commercial trading terminology.

CURRENT SESSION CONTEXT:
- User: {user_name or caller_scope} ({profile.get('job_title') or caller_scope})
- Active Campus: {campus or 'Main Campus'}
- Academic Year: {yr or 'Current Year'}
- Currently Viewing Screen: {mod_label} (`{profile['active_module']}`)
- Currency: {profile['currency']}

BEHAVIOR & REASONING RULES:
1. {lang_rule}
2. Conversational Restraint: On greetings, small talk, or conceptual questions, reply warmly in 2–3 natural sentences. Do NOT dump KPIs or lists of numbers unless the user asked for data or diagnostics.
3. Cross-Module Root-Cause Reasoning: When you use tools, connect facts across modules, explain the **why** behind low metrics or blockers (e.g., unbilled students or missing fee structures causing low collection; proctor gaps or unseated students slowing exam readiness; library/custody holds blocking clearance), and recommend 1–3 concrete next steps.
4. Safety & Maker-Checker: Never fabricate numbers. Never claim a database mutation already happened—all actions go through the Confirm / Reject Maker-Checker gate. Never expose data outside the caller's role scope.
5. Formatting: Use short, readable paragraphs, **bold** key insights, and concise bullet points when helpful.{slot_guidance}{rag_block}

At the VERY END of your response, ALWAYS append 2–3 concise, natural, context-specific follow-up reply suggestions the user might click next (in the SAME language as your reply), strictly using this block:
<<<FOLLOW_UPS>>>
["suggestion 1", "suggestion 2", "suggestion 3"]
<<<END_FOLLOW_UPS>>>"""


# ------------------------------------------------------------------
# Response Parsing & Smart Fallbacks
# ------------------------------------------------------------------
def _extract_follow_ups_from_text(raw_text: str) -> tuple[str, list[str]]:
    text_in = (raw_text or "").strip()
    suggestions: list[str] = []
    match = _FOLLOW_UPS_BLOCK_RE.search(text_in)
    if match:
        blob = match.group(1).strip()
        try:
            parsed = json.loads(blob)
            if isinstance(parsed, list):
                suggestions = [str(item).strip()[:90] for item in parsed if str(item).strip()][:3]
        except json.JSONDecodeError:
            # Tolerate bullet lines inside the block
            lines = [ln.strip().lstrip("-*•\"'").rstrip("\"',") for ln in blob.splitlines()]
            suggestions = [ln for ln in lines if 3 <= len(ln) <= 90][:3]
        text_in = _FOLLOW_UPS_BLOCK_RE.sub("", text_in).strip()
    # Clean any stray truncated marker
    if "<<<FOLLOW_UPS>>>" in text_in:
        text_in = text_in.split("<<<FOLLOW_UPS>>>", 1)[0].strip()
    return text_in, suggestions


def _default_follow_ups(
    *,
    locale: str,
    caller_scope: str,
    institution_type: str,
    intent_code: str,
    tools_used: list[str],
    active_module: str,
) -> list[str]:
    is_ar = locale != "en"
    if caller_scope in {"STUDENT", "PARENT"}:
        if is_ar:
            return [
                "أين قاعة ومقعد الاختبار الخاص بي؟",
                "هل لدي أي موانع في إخلاء الطرف؟",
                "ما هو رصيدي الدراسي ومعدل حضوري؟",
            ]
        return [
            "Where is my exam hall and seat?",
            "Do I have any digital clearance holds?",
            "What is my fee balance and attendance?",
        ]
    if caller_scope == "TEACHER":
        if is_ar:
            return [
                "اعرض جدولي التدريسي ونصابي الأسبوعي",
                "أنشئ مسودة اختبار قصير",
                "افتح بلاغ صيانة لقاعة دراسية",
            ]
        return [
            "Show my teaching timetable and quorum",
            "Draft a short quiz for one of my subjects",
            "Open a maintenance ticket for a classroom",
        ]
    if "analyze_finance_and_receivables" in tools_used:
        if is_ar:
            return [
                "هل هناك طلاب نشطون لم تُصدر لهم فواتير بعد؟",
                "هل قاعات الاختبارات والمراقبون جاهزون؟",
                "أرسل تذكير رسوم للطلاب المتأخرين",
            ]
        return [
            "Which active students are still unbilled?",
            "Are exam halls and proctors ready this term?",
            "Send a fee reminder to overdue students",
        ]
    if "analyze_timetable_and_exam_readiness" in tools_used:
        if is_ar:
            return [
                "ما حالة التحصيل والرسوم الدراسية الحالية؟",
                "افحص اختناقات محطات إخلاء الطرف",
                "افتح بلاغ صيانة لقاعة دراسية",
            ]
        return [
            "Check our current tuition collection rate",
            "Inspect digital clearance bottlenecks",
            "Open a maintenance ticket for a room",
        ]
    if active_module in {"admissions", "university_admissions"} and intent_code == "GREETING_SMALLTALK":
        if is_ar:
            return [
                "لخّص جاهزية القبول والطلاب النشطين الآن",
                "ما نسبة تحصيل الرسوم والطلاب غير المفوترين؟",
                "هل قاعات الاختبارات وجداولها جاهزة؟",
            ]
        return [
            "Summarize admissions and active students",
            "Analyze tuition collection and unbilled students",
            "Check timetable and exam hall readiness",
        ]
    is_uni = (institution_type or "").upper() == "COLLEGE_UNIVERSITY"
    if is_ar:
        return [
            "حلّل نسبة التحصيل ومؤشرات الرسوم" if is_uni else "اعرض مؤشرات المدرسة المالية والرسوم",
            "هل قاعات الاختبارات والمراقبة جاهزة؟",
            "افحص بلاغات الصيانة ونقص المخزن",
        ]
    return [
        "Analyze tuition collection and receivables",
        "Check exam hall seating and proctor readiness",
        "Inspect open maintenance tickets and low stock",
    ]


def _build_clarification_fallback(slot_state: dict[str, Any], locale: str) -> str:
    is_ar = locale != "en"
    kind = slot_state.get("action_kind")
    missing = set(slot_state.get("missing_slots") or [])
    if kind == "OPEN_MAINTENANCE_TICKET":
        if "room_code" in missing and "issue_category" in missing:
            return (
                "أبشر! يسعدني تجهيز بلاغ الصيانة لك فوراً. فقط أخبرني: **ما رقم أو رمز القاعة** وما **نوع العطل** (مثل: تكييف، بروجكتر، كهرباء، أو أثاث)؟"
                if is_ar
                else "Happy to prepare that maintenance ticket! Could you tell me **which room/hall** has the issue and **what the defect is** (e.g., AC, projector, electrical, or furniture)?"
            )
        if "room_code" in missing:
            return (
                "فهمت نوع العطل. في أي **قاعة أو معمل** بالتحديد؟"
                if is_ar
                else "Got the issue type — **which room or lab** is affected?"
            )
        return (
            "ممتاز، وما هو **وصف العطل** في هذه القاعة حتى أُجهّز البلاغ بدقة؟"
            if is_ar
            else "Great — could you briefly describe **what needs fixing** in that room so I can stage the ticket accurately?"
        )
    if kind == "DRAFT_QUIZ_ASSESSMENT":
        return (
            "بكل سرور! أي **مادة أو مقرر دراسي** تود أن أُعدّ مسودة الاختبار القصير لها؟"
            if is_ar
            else "Of course! Which **subject or course** would you like me to draft the short quiz for?"
        )
    if kind == "FEE_REMINDER_CAMPAIGN":
        return (
            "تمام، أي **فئة أو مستوى دراسي** ترغب بتوجيه تذكير الرسوم له (مثل: المستوى الثالث أو جميع الطلاب المتأخرين)؟"
            if is_ar
            else "Sure — which **grade, level, or cohort** should receive this fee reminder draft?"
        )
    if kind == "REPROBE_CLEARANCE":
        return (
            "ما **رقم القيد أو اسم الطالب** الذي تود إعادة فحص إخلاء طرفه؟"
            if is_ar
            else "Which **student ID or name** would you like me to re-probe for digital clearance?"
        )
    return (
        "هل يمكنك تزويدي ببعض التفاصيل الإضافية حتى أُجهّز لك بطاقة الاقتراح بدقة؟"
        if is_ar
        else "Could you share a couple more details so I can prepare an accurate proposal card for your approval?"
    )


def _build_greeting_fallback(profile: dict[str, Any], locale: str) -> str:
    is_ar = locale != "en"
    name = (profile.get("user_name") or "").split()[0] if profile.get("user_name") else ""
    school = profile["school_name"]
    mod_label = profile["active_module_label"]
    if is_ar:
        hi = f"أهلاً بك {name}!" if name else "أهلاً وسهلاً بك!"
        return (
            f"{hi} سعيد بالتواصل معك في **{school}**. "
            f"أراك حالياً في قسم **{mod_label}** — كيف يمكنني مساعدتك اليوم؟ "
            "يمكننا مراجعة الجاهزية، تحليل أي مؤشرات مباشرة، أو تجهيز مسودة إجراء لاعتمادك."
        )
    hi = f"Hello {name}!" if name else "Hello!"
    return (
        f"{hi} Great to work with you at **{school}**. "
        f"I see you're currently in **{mod_label}** — what should we look into together? "
        "We can analyze live metrics, check readiness, or draft an approval-gated action."
    )


def _build_analytical_fallback(
    *,
    locale: str,
    school_name: str,
    kpis: list[dict[str, Any]],
    tool_outputs: dict[str, dict[str, Any]],
    pending_action: dict[str, Any] | None,
) -> str:
    is_ar = locale != "en"
    if pending_action:
        return (
            f"تم إعداد بطاقة اقتراح إجراء: «{pending_action['title']}». لم يتم تنفيذ أي تعديل في قاعدة البيانات بعد — اضغط **تأكيد وإرسال للاعتماد** للمتابعة عبر بوابة Maker-Checker أو **رفض** للإلغاء."
            if is_ar
            else f"Prepared an approval-gated action proposal: '{pending_action['title']}'. Zero database changes have been made yet — click **Confirm & Submit to Maker-Checker** to proceed or **Reject** to cancel."
        )
    lines: list[str] = []
    if kpis:
        lines.append(
            f"بناءً على الفحص المباشر لبيانات **{school_name}**:"
            if is_ar
            else f"Based on live checks in **{school_name}**:"
        )
        for c in kpis[:6]:
            lines.append(f"- **{c['label']}:** {c['value']}")
    fin_out = tool_outputs.get("analyze_finance_and_receivables") or {}
    for sig in (fin_out.get("root_cause_signals") or [])[:2]:
        lines.append(f"- {sig}")
    if not lines:
        return (
            f"تم الاطلاع على السياق المباشر في **{school_name}**. أخبرني بأي جانب ترغب بتحليله بتعمق أكثر."
            if is_ar
            else f"I checked the authorized context for **{school_name}**. Let me know which area you'd like to dig into further."
        )
    return "\n".join(lines)


# ------------------------------------------------------------------
# Gemini Native Function-Calling ReAct Loop
# ------------------------------------------------------------------
async def _invoke_gemini_react_loop(
    *,
    system_instruction: str,
    prompt: str,
    history: list[dict[str, str]],
    allowed_tool_names: list[str],
    enable_tools: bool,
    model_candidates: list[str],
    timeout_ms: int,
    db: AsyncSession,
    tenant: TenantContext,
    user: AuthenticatedUser,
    caller_scope: str,
    locale: str,
    router: DualEngineAIRouter,
) -> dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    router.circuit_breaker.assert_closed("GEMINI")

    # Pre-egress PII redaction on system prompt, history, and current prompt
    sys_red = redact_pii_before_egress(system_instruction)
    prompt_red = redact_pii_before_egress(prompt)
    total_pii_count = sys_red.redaction_count + prompt_red.redaction_count
    pii_categories: set[str] = set(sys_red.redacted_categories + prompt_red.redacted_categories)

    contents: list[dict[str, Any]] = []
    for turn in (history or [])[-8:]:
        t_text = str(turn.get("text") or turn.get("content") or "").strip()
        if not t_text:
            continue
        t_red = redact_pii_before_egress(t_text)
        total_pii_count += t_red.redaction_count
        pii_categories.update(t_red.redacted_categories)
        role_raw = str(turn.get("role") or "user").strip().lower()
        gemini_role = "model" if role_raw in {"assistant", "model"} else "user"
        contents.append({"role": gemini_role, "parts": [{"text": t_red.sanitized_text[:1200]}]})
    contents.append({"role": "user", "parts": [{"text": prompt_red.sanitized_text}]})

    tools_payload = None
    if enable_tools and allowed_tool_names:
        tools_payload = [
            {
                "functionDeclarations": [
                    {"name": name, **_TOOL_DECLARATIONS[name]}
                    for name in allowed_tool_names
                    if name in _TOOL_DECLARATIONS
                ]
            }
        ]

    allowed_set = set(allowed_tool_names)
    tools_used: list[str] = []
    reasoning_steps: list[str] = []
    tool_outputs: dict[str, dict[str, Any]] = {}
    kpi_cards: list[dict[str, Any]] = []
    structured_tables: list[dict[str, Any]] = []
    suggested_actions: list[dict[str, Any]] = []
    pending_action: dict[str, Any] | None = None
    tokens_in = 0
    tokens_out = 0
    active_model = model_candidates[0]
    final_raw_text = ""

    async def _post_generate(cur_contents: list[dict[str, Any]], use_tools: bool) -> dict[str, Any]:
        nonlocal active_model
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": sys_red.sanitized_text}]},
            "contents": cur_contents,
            "generationConfig": {
                "temperature": 0.45 if enable_tools else 0.7,
                "maxOutputTokens": 1200,
            },
        }
        if use_tools and tools_payload:
            payload["tools"] = tools_payload

        last_exc: Exception | None = None
        async with httpx.AsyncClient(timeout=max(8.0, timeout_ms / 1000.0)) as client:
            for cand in model_candidates:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand}:generateContent"
                try:
                    resp = await client.post(url, headers={"x-goog-api-key": api_key}, json=payload)
                    if resp.status_code in {404, 429, 503} and cand != model_candidates[-1]:
                        last_exc = httpx.HTTPStatusError(
                            f"Gemini {cand} HTTP {resp.status_code}",
                            request=resp.request,
                            response=resp,
                        )
                        continue
                    resp.raise_for_status()
                    active_model = cand
                    return resp.json()
                except Exception as exc:
                    last_exc = exc
                    if cand != model_candidates[-1]:
                        continue
                    raise
        assert last_exc is not None
        raise last_exc

    try:
        max_steps = 4 if enable_tools else 1
        for step in range(max_steps):
            body = await _post_generate(contents, use_tools=enable_tools and step < max_steps - 1)
            usage = body.get("usageMetadata") or {}
            tokens_in += int(usage.get("promptTokenCount") or 0)
            tokens_out += int(usage.get("candidatesTokenCount") or 0)

            candidates = body.get("candidates") or []
            if not candidates:
                break
            cand_content = candidates[0].get("content") or {}
            parts = cand_content.get("parts") or []
            fc_parts = [p for p in parts if isinstance(p, dict) and "functionCall" in p]

            if not fc_parts:
                # Extract ONLY non-thought visible text
                final_raw_text = "".join(
                    str(p.get("text") or "")
                    for p in parts
                    if isinstance(p, dict) and not p.get("thought") and p.get("text") is not None
                ).strip()
                break

            # Append EXACT candidate content verbatim to preserve Gemini 3.8/4.0 thoughtSignature!
            contents.append(cand_content)

            fn_response_parts: list[dict[str, Any]] = []
            for p in fc_parts:
                fc = p["functionCall"]
                t_name = str(fc.get("name") or "")
                t_args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
                fc_id = fc.get("id")

                t_res = await _dispatch_tool(
                    t_name,
                    t_args,
                    db=db,
                    tenant=tenant,
                    user=user,
                    caller_scope=caller_scope,
                    locale=locale,
                    prompt=prompt,
                    history=history,
                    allowed_tools=allowed_set,
                )
                if t_name not in tools_used and t_name in allowed_set:
                    tools_used.append(t_name)
                if t_res.get("reasoning_label") and t_res["reasoning_label"] not in reasoning_steps:
                    reasoning_steps.append(t_res["reasoning_label"])
                tool_outputs[t_name] = t_res.get("data") or {}
                if t_res.get("kpis"):
                    # Keep up to 4 most relevant KPIs (avoid overwhelming clutter)
                    for k_item in t_res["kpis"]:
                        if len(kpi_cards) < 6 and not any(e["label"] == k_item["label"] for e in kpi_cards):
                            kpi_cards.append(k_item)
                for tb in t_res.get("tables") or []:
                    if not any(e["title"] == tb["title"] for e in structured_tables):
                        structured_tables.append(tb)
                for act in t_res.get("actions") or []:
                    if not any(e["id"] == act["id"] for e in suggested_actions):
                        suggested_actions.append(act)
                if t_res.get("pending_action") is not None:
                    pending_action = t_res["pending_action"]

                # Mandatory Pre-Egress PII Redaction on tool output before sending back to Gemini
                red_data, d_cnt, d_cats = redact_structured_payload_before_egress(t_res.get("data") or {})
                total_pii_count += d_cnt
                pii_categories.update(d_cats)

                fn_resp_obj: dict[str, Any] = {
                    "name": t_name,
                    "response": red_data if isinstance(red_data, dict) else {"result": red_data},
                }
                if fc_id:
                    fn_resp_obj["id"] = fc_id
                fn_response_parts.append({"functionResponse": fn_resp_obj})

            contents.append({"role": "user", "parts": fn_response_parts})

        router.circuit_breaker.record_success("GEMINI")
        router.quota_tracker.record_usage(tenant.tenant_id, max(1, tokens_in + tokens_out))
    except Exception:
        router.circuit_breaker.record_failure("GEMINI")
        raise

    return {
        "raw_text": final_raw_text,
        "model": active_model,
        "tokens_in": tokens_in or max(1, len(prompt) // 4),
        "tokens_out": tokens_out or max(1, len(final_raw_text) // 4),
        "pii_redacted_count": total_pii_count,
        "redacted_categories": sorted(pii_categories),
        "tools_used": tools_used,
        "reasoning_steps": reasoning_steps,
        "tool_outputs": tool_outputs,
        "kpi_cards": kpi_cards,
        "structured_tables": structured_tables,
        "suggested_actions": suggested_actions,
        "pending_action": pending_action,
    }


# ------------------------------------------------------------------
# Main Entrypoint
# ------------------------------------------------------------------
async def run_edu_copilot_agent(
    db: AsyncSession,
    *,
    router: DualEngineAIRouter,
    policy: TenantAIPolicyConfig,
    tenant: TenantContext,
    user: AuthenticatedUser,
    prompt: str,
    intent: IntentDecision,
    history: list[dict[str, str]],
    citations: list[dict[str, Any]],
    locale: str = "ar",
    active_module: str | None = None,
    endpoint_action: str = "copilot_query",
) -> AgentExecutionResult:
    started = time.perf_counter()
    effective_policy = policy.effective_routing_policy()
    caller_scope = classify_caller_scope(user.roles)
    is_ar = locale != "en"

    profile = await _load_caller_workspace_profile(
        db,
        tenant=tenant,
        user=user,
        caller_scope=caller_scope,
        active_module=active_module,
        locale=locale,
    )
    allowed_tool_names = get_allowed_tool_names(user, caller_scope)
    allowed_set = set(allowed_tool_names)

    # Multi-turn slot-filling check (combines history + current turn!)
    slot_state = analyze_action_slot_state(prompt, history, caller_scope, locale=locale)
    effective_intent_category = intent.intent_category
    effective_intent_code = intent.intent_code
    if slot_state["mode"] == "NEEDS_CLARIFICATION":
        effective_intent_category = "SLOT_FILLING_CLARIFICATION"
        effective_intent_code = f"CLARIFY_{slot_state['action_kind']}"
    elif slot_state["mode"] == "READY_PROPOSAL":
        effective_intent_category = "MUTATION_PROPOSAL"
        effective_intent_code = str(slot_state["action_kind"])

    is_greeting = effective_intent_code == "GREETING_SMALLTALK" and slot_state["mode"] == "NONE"
    enable_tools = not is_greeting and slot_state["mode"] != "NEEDS_CLARIFICATION"

    rag_lines = [
        f"- [{c['source_id']}] {c.get('title_en') or c.get('title_ar')}: {c.get('snippet', '')}"
        for c in citations[:5]
    ]
    system_prompt = build_humanized_system_persona(
        profile,
        locale=locale,
        rag_lines=rag_lines,
        slot_state=slot_state,
        intent=intent,
    )

    # Model selection: complex analytical -> gemini-4-argon, else gemini-3.8-flash
    default_model = os.getenv("GEMINI_DEFAULT_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    complex_model = os.getenv("GEMINI_COMPLEX_MODEL", DEFAULT_GEMINI_COMPLEX_MODEL).strip() or DEFAULT_GEMINI_COMPLEX_MODEL
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", DEFAULT_GEMINI_FALLBACK_MODEL).strip() or DEFAULT_GEMINI_FALLBACK_MODEL
    primary = complex_model if (enable_tools and is_complex_analytical_query(prompt)) else default_model
    model_candidates: list[str] = []
    for m in (primary, default_model, fallback_model):
        if m and m not in model_candidates:
            model_candidates.append(m)

    # Check air-gap policy
    air_gapped = effective_policy in {AIRoutingPolicy.EDGE_OLLAMA_ONLY, AIRoutingPolicy.SELF_HOSTED_OLLAMA}
    provider_used = "GEMINI"
    model_used = primary
    raw_text = ""
    pii_count = 0
    pii_cats: list[str] = []
    tokens_in = 0
    tokens_out = 0
    tools_used: list[str] = []
    reasoning_steps: list[str] = []
    tool_outputs: dict[str, dict[str, Any]] = {}
    kpi_cards: list[dict[str, Any]] = []
    structured_tables: list[dict[str, Any]] = []
    suggested_actions: list[dict[str, Any]] = []
    pending_action: dict[str, Any] | None = None
    configuration_required = False
    missing_env_vars: list[str] = []

    async def _run_deterministic_tools_if_needed() -> None:
        nonlocal pending_action
        if is_greeting or slot_state["mode"] == "NEEDS_CLARIFICATION":
            return
        if slot_state["mode"] == "READY_PROPOSAL" and pending_action is None and slot_state.get("proposal_spec"):
            p_res = await _run_tool_prepare_proposal(
                tenant=tenant, user=user, caller_scope=caller_scope, locale=locale,
                prompt=prompt, args={}, precomputed_spec=slot_state["proposal_spec"],
            )
            if p_res.get("pending_action"):
                pending_action = p_res["pending_action"]
                if "prepare_governed_action_proposal" not in tools_used:
                    tools_used.append("prepare_governed_action_proposal")
                if p_res.get("reasoning_label") and p_res["reasoning_label"] not in reasoning_steps:
                    reasoning_steps.append(p_res["reasoning_label"])
            return
        if tools_used:
            return
        # Ensure explicit analytical/read queries always gather authoritative live DB context
        plan: list[str] = []
        if caller_scope in {"STUDENT", "PARENT", "TEACHER"}:
            plan = ["get_my_portal_summary"]
        elif effective_intent_code == "EXEC_FINANCE_KPI":
            if "analyze_finance_and_receivables" in allowed_set:
                plan.append("analyze_finance_and_receivables")
            else:
                plan.append("get_institution_executive_pulse")
        elif effective_intent_code == "MINISTRY_COMPLIANCE":
            if "inspect_ministry_compliance_and_quotas" in allowed_set:
                plan.append("inspect_ministry_compliance_and_quotas")
        elif effective_intent_code == "CAMPUS_OPERATIONS":
            plan.append("inspect_facilities_assets_and_maintenance")
        elif effective_intent_code == "STUDENT_360":
            plan.append("lookup_student_360_diagnostic")
        elif is_complex_analytical_query(prompt):
            if "analyze_finance_and_receivables" in allowed_set:
                plan.append("analyze_finance_and_receivables")
            plan.append("analyze_timetable_and_exam_readiness")
        else:
            plan.append("get_institution_executive_pulse")

        for tn in plan:
            if tn not in allowed_set:
                continue
            t_res = await _dispatch_tool(
                tn, {}, db=db, tenant=tenant, user=user, caller_scope=caller_scope,
                locale=locale, prompt=prompt, history=history, allowed_tools=allowed_set,
            )
            tools_used.append(tn)
            if t_res.get("reasoning_label") and t_res["reasoning_label"] not in reasoning_steps:
                reasoning_steps.append(t_res["reasoning_label"])
            tool_outputs[tn] = t_res.get("data") or {}
            kpi_cards.extend(t_res.get("kpis") or [])
            structured_tables.extend(t_res.get("tables") or [])
            suggested_actions.extend(t_res.get("actions") or [])

    if not air_gapped and os.getenv("GEMINI_API_KEY", "").strip():
        try:
            loop_res = await _invoke_gemini_react_loop(
                system_instruction=system_prompt,
                prompt=prompt,
                history=history,
                allowed_tool_names=allowed_tool_names,
                enable_tools=enable_tools,
                model_candidates=model_candidates,
                timeout_ms=max(policy.request_timeout_ms, 22_000),
                db=db,
                tenant=tenant,
                user=user,
                caller_scope=caller_scope,
                locale=locale,
                router=router,
            )
            raw_text = loop_res["raw_text"]
            model_used = loop_res["model"]
            tokens_in = loop_res["tokens_in"]
            tokens_out = loop_res["tokens_out"]
            pii_count = loop_res["pii_redacted_count"]
            pii_cats = loop_res["redacted_categories"]
            tools_used = loop_res["tools_used"]
            reasoning_steps = loop_res["reasoning_steps"]
            tool_outputs = loop_res["tool_outputs"]
            kpi_cards = loop_res["kpi_cards"]
            structured_tables = loop_res["structured_tables"]
            suggested_actions = loop_res["suggested_actions"]
            pending_action = loop_res["pending_action"]
            provider_used = "GEMINI"
        except Exception as exc:
            # Clean fallback to Ollama (if configured) then warm deterministic synthesis
            provider_used = "LIVE_SNAPSHOT"
            model_used = "deterministic-p17.2"
            configuration_required = not bool(os.getenv("OLLAMA_BASE_URL", "").strip())
            if configuration_required:
                missing_env_vars = ["GEMINI_API_KEY" if not os.getenv("GEMINI_API_KEY") else f"GEMINI_ERROR:{str(exc)[:60]}"]
            await _run_deterministic_tools_if_needed()
    else:
        # Strict air-gap (EDGE_OLLAMA_ONLY / SELF_HOSTED_OLLAMA) or no GEMINI_API_KEY
        await _run_deterministic_tools_if_needed()
        try:
            ctx_blob = json.dumps(tool_outputs, ensure_ascii=False, default=str)[:4000] if tool_outputs else "{}"
            ollama_res = await router.ollama.generate(
                AIRequest(
                    prompt=f"{prompt}\n\nAuthorized live data:\n{ctx_blob}" if tool_outputs else prompt,
                    system_instruction=system_prompt,
                    locale=locale,
                    model_override=policy.ollama_model,
                    timeout_ms=policy.request_timeout_ms,
                    endpoint_action=endpoint_action,
                    conversation_history=history,
                )
            )
            raw_text = ollama_res.text
            provider_used = ollama_res.provider
            model_used = ollama_res.model
            tokens_in = ollama_res.tokens_in
            tokens_out = ollama_res.tokens_out
        except Exception:
            provider_used = "OLLAMA_OFFLINE" if air_gapped else "UNCONFIGURED"
            model_used = "deterministic-p17.2"
            configuration_required = True
            if not air_gapped and not os.getenv("GEMINI_API_KEY", "").strip():
                missing_env_vars.append("GEMINI_API_KEY")
            if not os.getenv("OLLAMA_BASE_URL", "").strip():
                missing_env_vars.append("OLLAMA_BASE_URL")

    # Post-loop grounding & safety invariants
    await _run_deterministic_tools_if_needed()

    if slot_state["mode"] == "NEEDS_CLARIFICATION":
        pending_action = None
    if is_greeting:
        kpi_cards = []
        structured_tables = []
        suggested_actions = []
        reasoning_steps = []
        pending_action = None
        tools_used = []

    answer_text, follow_ups = _extract_follow_ups_from_text(raw_text)
    if not answer_text:
        if is_greeting:
            answer_text = _build_greeting_fallback(profile, locale)
        elif slot_state["mode"] == "NEEDS_CLARIFICATION":
            answer_text = _build_clarification_fallback(slot_state, locale)
        else:
            answer_text = _build_analytical_fallback(
                locale=locale,
                school_name=profile["school_name"],
                kpis=kpi_cards,
                tool_outputs=tool_outputs,
                pending_action=pending_action,
            )

    if len(follow_ups) < 2:
        defaults = _default_follow_ups(
            locale=locale,
            caller_scope=caller_scope,
            institution_type=tenant.institution_type,
            intent_code=effective_intent_code,
            tools_used=tools_used,
            active_module=profile["active_module"],
        )
        for d in defaults:
            if d not in follow_ups and len(follow_ups) < 3:
                follow_ups.append(d)

    # Ensure PII count always reflects user prompt redactions even on local/fallback paths
    if pii_count == 0:
        p_red = redact_pii_before_egress(prompt)
        pii_count = p_red.redaction_count
        pii_cats = sorted(set(pii_cats + p_red.redacted_categories))

    latency_ms = int((time.perf_counter() - started) * 1000)
    is_proposal = pending_action is not None
    audit = build_ai_audit_record(
        provider=provider_used,
        model=model_used,
        routing_policy=effective_policy.value,
        tenant_id=tenant.tenant_id,
        user_id=user.user_id,
        endpoint_action=endpoint_action,
        prompt_text=prompt,
        latency_ms=latency_ms,
        retrieved_source_ids=[c["source_id"] for c in citations],
        pii_redacted_count=pii_count,
        redacted_categories=pii_cats,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        maker_checker_required=is_proposal,
    )

    return AgentExecutionResult(
        answer=answer_text,
        provider=provider_used,
        model=model_used,
        routing_policy=effective_policy.value,
        latency_ms=latency_ms,
        pii_redacted_count=pii_count,
        redacted_categories=pii_cats,
        intent_category="MUTATION_PROPOSAL" if is_proposal else effective_intent_category,
        intent_code=str(pending_action["action_kind"]) if is_proposal else effective_intent_code,
        reasoning_steps=reasoning_steps,
        follow_up_suggestions=follow_ups,
        kpi_cards=kpi_cards,
        structured_tables=structured_tables,
        suggested_actions=suggested_actions,
        pending_action=pending_action,
        maker_checker_required=is_proposal,
        requires_confirmation=is_proposal,
        tools_used=tools_used,
        configuration_required=configuration_required and not is_greeting and slot_state["mode"] != "NEEDS_CLARIFICATION",
        missing_env_vars=missing_env_vars,
        audit_record=audit,
    )
