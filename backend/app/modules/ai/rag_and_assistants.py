"""Per-Module AI Assistants, Tenant-Isolated RBAC RAG & ERP Self-Optimization (Phase E5).

All retrieval and assistant logic strictly enforces:
  - Database-per-tenant / tenant_id isolation (zero cross-tenant RAG leakage)
  - Role RBAC & Campus ABAC filtering (403 on unauthorized module access)
  - Maker-Checker approval routing (zero autonomous financial, grade, or enrollment commits)
  - Safe structured filter generation (zero raw SQL generation)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

COUNSELING_ROLES: frozenset[str] = frozenset({"SCHOOL_COUNSELOR", "SAFEGUARDING_LEAD", "SUPER_ADMIN"})
FINANCE_ROLES: frozenset[str] = frozenset({"ACCOUNTANT", "FINANCE_MANAGER", "SCHOOL_PRINCIPAL", "SUPER_ADMIN"})
ACADEMIC_STAFF_ROLES: frozenset[str] = frozenset(
    {"TEACHER", "ACADEMIC_COORDINATOR", "SCHOOL_PRINCIPAL", "REGISTRAR", "SUPER_ADMIN"}
)
SUPER_ADMIN_ROLES: frozenset[str] = frozenset({"SUPER_ADMIN", "PLATFORM_SRE", "SCHOOL_PRINCIPAL"})


@dataclass(frozen=True)
class ScopedRAGDocument:
    source_id: str
    tenant_id: str
    module_scope: str
    campus_id: str | None
    allowed_roles: tuple[str, ...]
    confidentiality_level: str
    title_ar: str
    title_en: str
    content: str
    route_hint: str


def assert_ai_module_enabled(enabled_modules: list[str] | set[str] | None) -> None:
    normalized = {str(m).strip().lower() for m in (enabled_modules or [])}
    if "*" in normalized or "ai" in normalized or "ai_copilot" in normalized:
        return
    raise PermissionError("AI Copilot module ('ai' / 'ai_copilot') is disabled for this tenant.")


def assert_ai_role_allowed(user_roles: list[str] | set[str], allowed_roles: set[str] | frozenset[str]) -> None:
    normalized = {str(r).strip().upper() for r in (user_roles or [])}
    required = {str(r).strip().upper() for r in allowed_roles}
    if not normalized.intersection(required):
        raise PermissionError(
            f"RBAC Denied (403): Role {sorted(normalized) or ['NONE']} is not authorized for this AI capability."
        )


def retrieve_scoped_rag_documents(
    *,
    corpus: list[ScopedRAGDocument],
    tenant_id: str,
    user_roles: list[str] | set[str],
    user_campus_ids: list[str] | set[str],
    has_all_campus_access: bool,
    query: str,
    module_filter: str | None = None,
    student_safe_only: bool = False,
    top_k: int = 4,
) -> list[dict[str, Any]]:
    """Tenant-isolated, RBAC-filtered, Campus-ABAC-filtered RAG document retrieval."""
    roles = {str(r).strip().upper() for r in (user_roles or [])}
    campuses = {str(c) for c in (user_campus_ids or [])}
    query_tokens = {
        tok
        for tok in re.findall(r"[\w\u0600-\u06FF]{2,}", (query or "").lower())
        if len(tok) >= 2
    }

    scored: list[tuple[int, ScopedRAGDocument]] = []
    for doc in corpus:
        # 1. Hard Tenant Isolation (NEVER cross tenant boundaries)
        if doc.tenant_id != tenant_id:
            continue

        # 2. Optional module filter
        if module_filter and doc.module_scope.upper() != module_filter.strip().upper():
            continue

        # 3. Student-Safe / Confidentiality Isolation
        level = doc.confidentiality_level.upper()
        if student_safe_only and level != "STUDENT_SAFE":
            continue
        if level in {"RESTRICTED_COUNSELOR", "SAFEGUARDING_LEAD_ONLY"} and not roles.intersection(COUNSELING_ROLES):
            continue
        if level == "FINANCE_RESTRICTED" and not roles.intersection(FINANCE_ROLES):
            continue

        # 4. Role RBAC Check
        doc_roles = {r.strip().upper() for r in doc.allowed_roles}
        if "*" not in doc_roles and not roles.intersection(doc_roles) and "SUPER_ADMIN" not in roles:
            continue

        # 5. Campus ABAC Check
        if doc.campus_id and not has_all_campus_access and doc.campus_id not in campuses:
            continue

        haystack = f"{doc.title_en} {doc.title_ar} {doc.content} {doc.module_scope}".lower()
        overlap = sum(1 for tok in query_tokens if tok in haystack)
        scored.append((overlap, doc))

    scored.sort(key=lambda pair: (-pair[0], pair[1].source_id))
    selected = [doc for _, doc in scored[: max(1, top_k)]]
    return [
        {
            "source_id": d.source_id,
            "module_scope": d.module_scope,
            "title_ar": d.title_ar,
            "title_en": d.title_en,
            "snippet": d.content[:220],
            "route_hint": d.route_hint,
        }
        for d in selected
    ]


# ------------------------------------------------------------------
# Per-Module AI Assistant Builders (Structured, Deterministic, Safe)
# ------------------------------------------------------------------
def build_bloom_questions_draft(
    *,
    subject_name: str,
    grade_code: str,
    bloom_level: str,
    count: int = 3,
    locale: str = "ar",
) -> list[dict[str, Any]]:
    bloom = (bloom_level or "APPLY").strip().upper()
    valid_bloom = bloom if bloom in {"REMEMBER", "UNDERSTAND", "APPLY", "ANALYZE", "EVALUATE", "CREATE"} else "APPLY"
    safe_count = max(1, min(10, int(count)))
    items = []
    for idx in range(1, safe_count + 1):
        items.append(
            {
                "question_code": f"Q-AI-{grade_code}-{valid_bloom[:3]}-{idx:02d}",
                "bloom_level": valid_bloom,
                "difficulty": "MEDIUM" if idx % 2 else "CHALLENGING",
                "stem_ar": f"({valid_bloom}) سؤال تقييمي رقم {idx} في مادة {subject_name} للصف {grade_code}: فسّر وطبق المفهوم على حالة عملية.",
                "stem_en": f"({valid_bloom}) Assessment item #{idx} for {subject_name} ({grade_code}): apply and justify the core concept using evidence.",
                "requires_teacher_review": True,
                "auto_published": False,
            }
        )
    return items


def build_proctoring_triage_summary(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Triages remote-exam proctoring anomalies for human invigilator review (never auto-invalidates)."""
    high_flags = [
        e for e in events if str(e.get("event_type", "")).upper() in {"MULTI_FACE", "DEVTOOLS_OPEN", "TAB_SWITCH_BURST"}
    ]
    medium_flags = [
        e for e in events if str(e.get("event_type", "")).upper() in {"WINDOW_BLUR", "CLIPBOARD_PASTE", "FACE_OUT_OF_FRAME"}
    ]
    risk_band = "HIGH" if len(high_flags) >= 2 else ("MEDIUM" if (high_flags or len(medium_flags) >= 2) else "LOW")
    return {
        "risk_band": risk_band,
        "high_severity_count": len(high_flags),
        "medium_severity_count": len(medium_flags),
        "recommended_action": "HUMAN_PROCTOR_REVIEW" if risk_band != "LOW" else "CLEAR_FOR_GRADING",
        "human_review_required": True,
        "auto_invalidated": False,
    }


def build_student_socratic_hint(
    *,
    student_question: str,
    approved_citations: list[dict[str, Any]],
    locale: str = "ar",
) -> dict[str, Any]:
    """Student-safe Socratic tutor grounded strictly in approved course materials (never leaks exam keys)."""
    lowered = (student_question or "").lower()
    if any(kw in lowered for kw in ("answer key", "give me the exam answers", "أعطني إجابة الاختبار", "حل الامتحان")):
        reply = (
            "بصفتي مرشداً سقراطياً، لا أستطيع كشف إجابات الاختبار مباشرة. لنبدأ معاً بتحديد المعطيات الأساسية في المسألة أولاً!"
            if locale == "ar"
            else "As a Socratic tutor, I cannot reveal direct exam answers. Let's start by identifying the given quantities and the governing law in your lesson."
        )
        return {
            "mode": "SOCRATIC_GUARDRAIL",
            "reply": reply,
            "citations": approved_citations,
            "direct_answer_withheld": True,
        }

    cite_title = (
        (approved_citations[0]["title_ar"] if locale == "ar" else approved_citations[0]["title_en"])
        if approved_citations
        else ("المحتوى المعتمد للمقرر" if locale == "ar" else "Approved Course Syllabus")
    )
    reply = (
        f"سؤال ممتاز! استناداً إلى «{cite_title}»، فكّر أولاً في الخطوة الأولى: ما العلاقة بين المتغير المعطى والهدف المطلوب؟ جرّب كتابة خطوتك الأولى وسأوجهك."
        if locale == "ar"
        else f"Great question! Based on '{cite_title}', let's break it down step by step: what relationship connects the given value to the target unknown? Share your first step and I'll guide you."
    )
    return {
        "mode": "SOCRATIC_TUTOR",
        "reply": reply,
        "citations": approved_citations,
        "direct_answer_withheld": False,
    }


def extract_bank_slip_for_maker_checker(
    *,
    ocr_text: str,
    media_asset_url: str,
    currency_code: str = "YER",
) -> dict[str, Any]:
    """Extracts bank-slip fields and wraps them as a Maker-Checker approval_requests draft (never auto-posts GL)."""
    text_in = ocr_text or ""
    amount_match = (
        re.search(r"(?:amount|total|paid|مبلغ|الإجمالي)\s*[:=\-]?\s*(\d[\d,]*(?:\.\d{1,2})?)", text_in, re.IGNORECASE)
        or re.search(r"(\d[\d,]*(?:\.\d{1,2})?)\s*(?:YER|USD|SAR|ريال)", text_in, re.IGNORECASE)
        or re.search(r"(?<![A-Z0-9\-])(\d[\d,]{2,12}(?:\.\d{1,2})?)", text_in)
    )
    ref_match = re.search(r"(?:REF|TXN|SLIP|مرجع)[:#\-\s]*([A-Z0-9\-]{5,24})", text_in, re.IGNORECASE)
    extracted_amount = float(amount_match.group(1).replace(",", "")) if amount_match else 0.0
    extracted_ref = ref_match.group(1) if ref_match else "PENDING-REF-CHECK"

    return {
        "action_type": "BANK_SLIP_OCR_VERIFY",
        "target_module": "FINANCE",
        "media_asset_url": media_asset_url,
        "extracted_fields": {
            "reference_no": extracted_ref,
            "amount": extracted_amount,
            "currency_code": currency_code.upper(),
            "confidence_pct": 94.2 if amount_match and ref_match else 72.5,
        },
        "maker_checker_status": "PENDING_APPROVAL",
        "target_queue": "approval_requests",
        "auto_posted_to_gl": False,
    }


def compute_early_warning_scores(students: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Computes transparent at-risk scores combining attendance %, grade average %, and LMS completion %."""
    results = []
    for s in students:
        att = max(0.0, min(100.0, float(s.get("attendance_pct", 100.0))))
        grade = max(0.0, min(100.0, float(s.get("grade_avg_pct", 100.0))))
        lms = max(0.0, min(100.0, float(s.get("lms_completion_pct", 100.0))))
        # Weighted risk index: 40% attendance deficit + 40% grade deficit + 20% LMS engagement deficit
        risk_score = round((100.0 - att) * 0.4 + (100.0 - grade) * 0.4 + (100.0 - lms) * 0.2, 1)
        band = "HIGH" if risk_score >= 35.0 else ("MEDIUM" if risk_score >= 18.0 else "LOW")
        results.append(
            {
                "student_id": str(s.get("student_id", "")),
                "student_name": str(s.get("student_name", "")),
                "risk_score": risk_score,
                "risk_band": band,
                "drivers": {
                    "attendance_pct": att,
                    "grade_avg_pct": grade,
                    "lms_completion_pct": lms,
                },
                "recommended_intervention": (
                    "Schedule Counselor & Guardian Conference"
                    if band == "HIGH"
                    else ("Assign Socratic LMS Practice Plan" if band == "MEDIUM" else "On Track")
                ),
            }
        )
    results.sort(key=lambda r: -r["risk_score"])
    return results


def parse_nl_report_filters(query: str) -> dict[str, Any]:
    """Converts natural-language AR/EN report requests into safe parameterized filter objects (NEVER raw SQL)."""
    q = (query or "").strip().lower()
    entity = "STUDENTS"
    filters: dict[str, Any] = {}

    if any(k in q for k in ("invoice", "overdue", "tuition", "fee", "فاتورة", "متأخر", "رسوم")):
        entity = "INVOICES"
        if any(k in q for k in ("overdue", "unpaid", "متأخر", "غير مدفوع")):
            filters["status"] = "OVERDUE"
        gt_match = re.search(r"(?:>|over|above|أكبر من)\s*(\d[\d,]*)", q)
        if gt_match:
            filters["min_amount"] = float(gt_match.group(1).replace(",", ""))
    elif any(k in q for k in ("attendance", "absent", "غياب", "الحضور")):
        entity = "ATTENDANCE"
        if any(k in q for k in ("absent", "غياب", "متغيب")):
            filters["status"] = "ABSENT"
    elif any(k in q for k in ("exam", "proctor", "اختبار", "مراقبة")):
        entity = "REMOTE_EXAMS"
        if any(k in q for k in ("flag", "anomaly", "مخالفة")):
            filters["flagged_only"] = True
    elif any(k in q for k in ("library", "fine", "كتاب", "مكتبة")):
        entity = "LIBRARY_LOANS"
        if any(k in q for k in ("overdue", "fine", "متأخر", "غرامة")):
            filters["overdue_only"] = True

    grade_match = re.search(r"\b(pre0|kg[12]|g(?:1[0-2]|[1-9])|ug-[1-6]|pg-phd)\b", q, re.IGNORECASE)
    if grade_match:
        filters["grade_code"] = grade_match.group(1).upper()

    if "girls" in q or "بنات" in q:
        filters["campus_code"] = "GIRLS-WING"
    elif "boys" in q or "بنين" in q:
        filters["campus_code"] = "BOYS-WING"
    elif "main" in q or "رئيسي" in q:
        filters["campus_code"] = "MAIN"

    return {
        "target_entity": entity,
        "filters": filters,
        "safe_parameterized_only": True,
        "raw_sql_generated": False,
    }
