"""Remote Exams & Grade-Tiered Proctoring Package Router (Phase E3).

Implements per-tenant, per-grade remote examinations across ALL 35 separated grade/program entries
(PRE0 through PG-PHD, PRIVATE & PUBLIC):
  - Grade-tiered proctoring profiles:
      * PRE0..G6          -> LIGHT_GUIDED (friendly guided flow, 300s disconnect grace)
      * G7..G12           -> BROWSER_LOCK_TELEMETRY (fullscreen + focus/tab switch telemetry)
      * COL-* & PG-*      -> STRICT_IDENTITY_SEB (identity, webcam, screen guard, Safe Exam Browser token)
  - IEP extended-time accommodations & PUBLIC ministry exemptions
  - Server-authoritative countdown timers & disconnect grace window
  - Deterministic question/option shuffling (SHA-256 seeded per student + session)
  - Auto-save checkpoints & UUIDv4 Idempotency-Key submission guard
  - Maker-Checker review before flagging/invalidating attempts or syncing results to gradebook
  - Cross-module wiring:
      * lms_assessment_attempts & exam_results gradebook sync
      * student_invoices / MINISTRY_GRANT fee-clearance & retake-fee checks
      * Official QR Exam Admission Permits via document_records (/verify/[token])
      * Outbox & signed HMAC-SHA256 webhook events (EXAM_SCHEDULED, EXAM_WINDOW_OPEN, EXAM_FLAGGED, EXAM_RESULT_PUBLISHED)
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, Response
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.grade_matrix import GRADE_BY_CODE, SEPARATED_35_GRADE_MATRIX
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
    require_permission,
    resolve_campus_scope,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.router import generate_document_qr_token
from app.modules.remote_exams.phase3_service import (
    BLOOMS_LEVELS,
    DIFFICULTY_LEVELS,
    OBJECTIVE_QUESTION_TYPES,
    PROCTOR_EVENT_TYPES,
    QUESTION_TYPES,
    SUBJECTIVE_QUESTION_TYPES,
    auto_grade_answer,
    deterministic_shuffle_ids,
    deterministic_shuffle_options,
    evaluate_proctor_event_risk,
    extract_text_from_pdf_bytes,
    generate_multi_version_exam_templates,
    render_exam_template_pdf,
    resolve_tenant_media_disk_path,
    save_exam_answer_file,
    save_proctor_snapshot,
)

remote_exams_router = APIRouter(
    prefix="/api/v1/remote-exams",
    tags=["Remote Exams, Proctoring & QR Admission Permits"],
)

EXAM_WEBHOOK_EVENTS: frozenset[str] = frozenset(
    {"EXAM_SCHEDULED", "EXAM_WINDOW_OPEN", "EXAM_FLAGGED", "EXAM_RESULT_PUBLISHED"}
)

LIGHT_GRADES: frozenset[str] = frozenset(
    {"PRE0", "KG1", "KG2", "G1", "G2", "G3", "G4", "G5", "G6"}
)
MID_GRADES: frozenset[str] = frozenset({"G7", "G8", "G9", "G10", "G11", "G12"})
STRICT_GRADES: frozenset[str] = frozenset(
    {"COL-FOUND", "COL-Y1", "COL-Y2", "COL-Y3", "COL-Y4", "PG-DIP", "PG-MSC", "PG-PHD"}
)


# ------------------------------------------------------------------
# Pure Domain Logic (Unit-Testable)
# ------------------------------------------------------------------
def resolve_default_proctoring_policy(
    grade_code: str,
    *,
    institution_sector: str = "PRIVATE",
) -> dict[str, Any]:
    """Resolves the canonical grade-tiered proctoring policy for any grade in PRE0..PG-PHD."""
    norm_grade = (grade_code or "").strip().upper()
    if norm_grade not in GRADE_BY_CODE:
        raise ValueError(f"Unsupported grade_code '{grade_code}'. Must be in canonical PRE0..PG-PHD matrix.")

    sector = (institution_sector or "PRIVATE").strip().upper()
    is_public = sector == "PUBLIC"

    if norm_grade in LIGHT_GRADES:
        base = {
            "grade_code": norm_grade,
            "proctoring_tier": "LIGHT_GUIDED",
            "require_fullscreen": False,
            "track_tab_focus": False,
            "max_tab_switches": 10,
            "require_identity_check": False,
            "require_webcam_snapshot": False,
            "require_screen_guard": False,
            "require_seb_token": False,
            "disconnect_grace_seconds": 300,
            "default_iep_extra_pct": 50,
        }
    elif norm_grade in MID_GRADES:
        base = {
            "grade_code": norm_grade,
            "proctoring_tier": "BROWSER_LOCK_TELEMETRY",
            "require_fullscreen": True,
            "track_tab_focus": True,
            "max_tab_switches": 3,
            "require_identity_check": False,
            "require_webcam_snapshot": False,
            "require_screen_guard": False,
            "require_seb_token": False,
            "disconnect_grace_seconds": 180,
            "default_iep_extra_pct": 50,
        }
    else:
        base = {
            "grade_code": norm_grade,
            "proctoring_tier": "STRICT_IDENTITY_SEB",
            "require_fullscreen": True,
            "track_tab_focus": True,
            "max_tab_switches": 1,
            "require_identity_check": True,
            "require_webcam_snapshot": True,
            "require_screen_guard": True,
            "require_seb_token": True,
            "disconnect_grace_seconds": 120,
            "default_iep_extra_pct": 50,
        }

    return {
        **base,
        "institution_sector": sector,
        "public_ministry_exempt": is_public,
        "require_fee_clearance": not is_public and norm_grade in (MID_GRADES | STRICT_GRADES),
        "retake_fee_amount": 0.0 if is_public else (2500.0 if norm_grade in STRICT_GRADES else 1000.0),
        "retake_fee_currency": "YER",
        "maker_checker_required": True,
    }


def validate_proctoring_preflight(
    policy: dict[str, Any],
    preflight: dict[str, Any],
) -> dict[str, Any]:
    """Verifies client pre-flight telemetry against the grade-tiered proctoring policy."""
    failures: list[str] = []
    if policy.get("require_fullscreen") and not preflight.get("fullscreen_ready"):
        failures.append("Fullscreen browser lock is required for this grade tier.")
    if policy.get("require_identity_check") and not preflight.get("identity_verified"):
        failures.append("Student identity verification is required for College/Postgraduate exams.")
    if policy.get("require_webcam_snapshot") and not preflight.get("webcam_ready"):
        failures.append("Webcam proctoring check is required for this tier.")
    if policy.get("require_screen_guard") and not preflight.get("screen_guard_ready"):
        failures.append("Screen-share guard must be enabled before starting.")
    if policy.get("require_seb_token"):
        seb_token = str(preflight.get("seb_config_token") or "").strip()
        if len(seb_token) < 16:
            failures.append("Valid Safe Exam Browser (SEB) configuration token (>=16 chars) is required.")
    return {
        "passed": len(failures) == 0,
        "proctoring_tier": policy["proctoring_tier"],
        "failures": failures,
    }


def build_deterministic_question_order(
    session_seed: str,
    student_id: str,
    question_ids: list[str],
) -> list[str]:
    """Produces a deterministic, reproducible per-student permutation of exam questions."""
    def _sort_key(qid: str) -> str:
        raw = f"{session_seed}|{student_id}|{qid}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    return sorted(list(question_ids), key=_sort_key)


def evaluate_server_exam_timer(
    *,
    started_at: datetime,
    duration_minutes: int,
    iep_extra_minutes: int = 0,
    disconnect_grace_seconds: int = 180,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Authoritative server-side timer & disconnect grace calculation (never trusts client clock)."""
    now = now_utc or datetime.now(timezone.utc)
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    base_deadline = started_at + timedelta(minutes=int(duration_minutes) + int(iep_extra_minutes))
    hard_deadline = base_deadline + timedelta(seconds=int(disconnect_grace_seconds))
    remaining_seconds = max(0, int((base_deadline - now).total_seconds()))
    grace_remaining_seconds = max(0, int((hard_deadline - now).total_seconds()))
    within_grace = now > base_deadline and now <= hard_deadline
    is_expired = now > hard_deadline

    return {
        "started_at": started_at.isoformat(),
        "base_deadline_utc": base_deadline.isoformat(),
        "hard_deadline_utc": hard_deadline.isoformat(),
        "remaining_seconds": remaining_seconds,
        "grace_remaining_seconds": grace_remaining_seconds,
        "within_grace": within_grace,
        "is_expired": is_expired,
    }


def validate_submission_idempotency_key(idempotency_key: str | None) -> str:
    """Enforces valid UUIDv4 Idempotency-Key for remote exam submission."""
    raw = (idempotency_key or "").strip()
    try:
        parsed = uuid.UUID(raw)
        if parsed.version != 4:
            raise ValueError("Idempotency-Key must be UUIDv4.")
        return str(parsed)
    except Exception as exc:
        raise ValueError("Missing or invalid UUIDv4 Idempotency-Key header.") from exc


def evaluate_exam_fee_eligibility(
    *,
    institution_sector: str,
    require_fee_clearance: bool,
    unpaid_invoice_balance: float,
    has_ministry_grant: bool,
    attempt_no: int = 1,
    retake_fee_amount: float = 0.0,
    retake_fee_paid: bool = False,
) -> dict[str, Any]:
    """Evaluates student_invoices / MINISTRY_GRANT fee clearance & retake-fee eligibility."""
    sector = (institution_sector or "PRIVATE").strip().upper()
    if sector == "PUBLIC" or has_ministry_grant:
        return {
            "eligible": True,
            "fee_clearance_status": "MINISTRY_GRANT_EXEMPT",
            "reason": "Exempt under PUBLIC sector / MINISTRY_GRANT policy.",
        }
    if attempt_no > 1 and retake_fee_amount > 0 and not retake_fee_paid:
        return {
            "eligible": False,
            "fee_clearance_status": "RETAKE_FEE_REQUIRED",
            "reason": f"Retake fee ({retake_fee_amount:.2f}) must be posted to GL before attempt #{attempt_no}.",
        }
    if require_fee_clearance and unpaid_invoice_balance > 0:
        return {
            "eligible": False,
            "fee_clearance_status": "BLOCKED",
            "reason": f"Unpaid tuition balance ({unpaid_invoice_balance:.2f}) blocks remote exam admission.",
        }
    return {
        "eligible": True,
        "fee_clearance_status": "CLEARED",
        "reason": "Student invoice clearance verified.",
    }


def validate_maker_checker_exam_review(
    *,
    flagged_by_user_id: str | None,
    reviewer_user_id: str,
    decision: str,
) -> dict[str, Any]:
    """Enforces Maker-Checker dual control before flagging/invalidating or clearing a remote exam attempt."""
    dec = (decision or "").strip().upper()
    if dec not in {"CLEARED", "INVALIDATED"}:
        raise ValueError("Maker-Checker decision must be 'CLEARED' or 'INVALIDATED'.")
    if flagged_by_user_id and flagged_by_user_id == reviewer_user_id:
        raise PermissionError(
            "[MAKER_CHECKER_VIOLATION] The user who flagged this attempt cannot perform Maker-Checker review."
        )
    return {
        "mc_decision": dec,
        "next_submission_status": "INVALIDATED" if dec == "INVALIDATED" else "SUBMITTED",
        "mc_reviewed_by_user_id": reviewer_user_id,
        "mc_reviewed_at": datetime.now(timezone.utc).isoformat(),
    }


def build_exam_admission_permit_document(
    *,
    tenant_slug: str,
    exam_code: str,
    student_no: str,
    student_name_en: str,
    student_name_ar: str,
    grade_code: str,
    seat_no: str,
    proctoring_tier: str,
    secret: str | None = None,
) -> dict[str, Any]:
    """Constructs an official EXAM_ADMISSION_PERMIT document_records payload with HMAC-SHA256 QR token."""
    doc_no = f"PRM-{exam_code.strip().upper()}-{student_no.strip().upper()}"[:60]
    canonical_payload = {
        "exam_code": exam_code.strip().upper(),
        "student_no": student_no.strip().upper(),
        "student_name_en": student_name_en.strip(),
        "student_name_ar": student_name_ar.strip(),
        "grade_code": grade_code.strip().upper(),
        "seat_no": seat_no.strip().upper(),
        "proctoring_tier": proctoring_tier,
    }
    digest = hashlib.sha256(
        json.dumps(canonical_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    token = generate_document_qr_token(
        tenant_slug=tenant_slug,
        document_no=doc_no,
        pdf_sha256=digest,
        secret=secret,
    )
    return {
        "document_no": doc_no,
        "doc_type": "EXAM_ADMISSION_PERMIT",
        "title_ar": f"بطاقة دخول اختبار رسمي — {exam_code}",
        "title_en": f"Official Exam Admission Permit — {exam_code}",
        "status": "ISSUED",
        "pdf_sha256": digest,
        "verification_token": token,
        "qr_payload_url": f"/verify/{token}",
        "payload_json": canonical_payload,
    }


def build_exam_webhook_envelope(
    *,
    event_name: str,
    tenant_slug: str,
    payload: dict[str, Any],
    webhook_secret: str | None = None,
) -> dict[str, Any]:
    """Builds a signed HMAC-SHA256 webhook envelope for remote exam lifecycle events."""
    ev = (event_name or "").strip().upper()
    if ev not in EXAM_WEBHOOK_EVENTS:
        raise ValueError(f"Unsupported exam event '{event_name}'. Allowed: {sorted(EXAM_WEBHOOK_EVENTS)}.")
    secret_bytes = (
        webhook_secret
        or os.getenv("WEBHOOK_SIGNING_SECRET")
        or "dev-exam-webhook-signing-secret"
    ).encode("utf-8")
    body = json.dumps(
        {
            "event": ev,
            "tenant_slug": tenant_slug,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    signature = hmac.new(secret_bytes, body.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "event": ev,
        "signature_header": f"sha256={signature}",
        "body": body,
    }


# ------------------------------------------------------------------
# Request Models
# ------------------------------------------------------------------
class UpdatePolicyRequest(BaseModel):
    campus_id: str | None = None
    proctoring_tier: str = Field(pattern="^(LIGHT_GUIDED|BROWSER_LOCK_TELEMETRY|STRICT_IDENTITY_SEB)$")
    require_fullscreen: bool = False
    track_tab_focus: bool = False
    max_tab_switches: int = Field(default=3, ge=0, le=50)
    require_identity_check: bool = False
    require_webcam_snapshot: bool = False
    require_screen_guard: bool = False
    require_seb_token: bool = False
    disconnect_grace_seconds: int = Field(default=180, ge=30, le=1800)
    default_iep_extra_pct: int = Field(default=50, ge=0, le=200)
    public_ministry_exempt: bool = False
    require_fee_clearance: bool = False
    retake_fee_amount: float = Field(default=0.0, ge=0.0)


class CreateExamSessionRequest(BaseModel):
    campus_id: str | None = None
    lms_assessment_id: str | None = None
    program_grade_id: str | None = None
    section_id: str | None = None
    subject_id: str | None = None
    grade_code: str | None = Field(default=None, max_length=24)
    exam_code: str | None = Field(default=None, max_length=60)
    title_ar: str = Field(min_length=2, max_length=220)
    title_en: str = Field(min_length=2, max_length=220)
    window_start_at: datetime
    window_end_at: datetime
    duration_minutes: int = Field(ge=5, le=360)
    disconnect_grace_seconds: int = Field(default=180, ge=30, le=1800)
    require_fee_clearance: bool = False
    retake_fee_amount: float = Field(default=0.0, ge=0.0)
    # Phase 3 Multi-Version Template, Proctoring & Gradebook Extensions
    template_id: str | None = None
    generation_mode: str = Field(default="MANUAL", pattern="^(MANUAL|AI_GENERATED)$")
    blueprint_json: dict[str, Any] = Field(default_factory=dict)
    version_code: str = Field(default="A", max_length=16)
    version_template_map_json: dict[str, str] = Field(default_factory=dict)
    shuffle_questions: bool = True
    shuffle_options: bool = True
    proctoring_config_json: dict[str, Any] | None = None
    grading_category_id: str | None = None
    late_entry_cutoff_at: datetime | None = None
    accommodations_json: dict[str, Any] = Field(default_factory=dict)
    status: str = Field(default="SCHEDULED", pattern="^(DRAFT|SCHEDULED|OPEN)$")


class StartExamAttemptRequest(BaseModel):
    student_id: str
    attempt_no: int = Field(default=1, ge=1, le=5)
    iep_extra_minutes: int = Field(default=0, ge=0, le=240)
    question_ids: list[str] = Field(min_length=1, max_length=200)
    preflight: dict[str, Any] = Field(default_factory=dict)
    has_ministry_grant: bool = False
    retake_fee_paid: bool = False


class CheckpointRequest(BaseModel):
    answers_checkpoint: dict[str, Any] = Field(default_factory=dict)
    event_type: str = Field(
        default="AUTOSAVE_CHECKPOINT",
        pattern="^(AUTOSAVE_CHECKPOINT|TAB_SWITCH|FULLSCREEN_EXIT|DISCONNECT|RECONNECT|WEBCAM_CHECK|SEB_TOKEN_VERIFIED|SEB_TOKEN_MISMATCH)$",
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


class SubmitExamRequest(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)
    raw_score: float = Field(default=0.0, ge=0.0)
    max_score: float = Field(default=100.0, gt=0.0)


class MakerCheckerReviewRequest(BaseModel):
    decision: str = Field(pattern="^(CLEARED|INVALIDATED)$")
    notes: str | None = Field(default=None, max_length=1000)


class IssuePermitRequest(BaseModel):
    student_id: str
    student_no: str = Field(min_length=2, max_length=40)
    student_name_en: str = Field(min_length=2, max_length=180)
    student_name_ar: str = Field(min_length=2, max_length=180)
    seat_no: str = Field(default="A-01", min_length=1, max_length=24)


# ------------------------------------------------------------------
# Helper: Emit Notification Outbox + Signed Webhook Delivery
# ------------------------------------------------------------------
async def _emit_exam_event(
    db: AsyncSession,
    *,
    tenant_slug: str,
    event_name: str,
    payload: dict[str, Any],
    recipient_address: str = "exam-ops@school.local",
) -> dict[str, Any]:
    envelope = build_exam_webhook_envelope(
        event_name=event_name,
        tenant_slug=tenant_slug,
        payload=payload,
    )
    await db.execute(
        text(
            """
            INSERT INTO notification_outbox (
                id, channel, recipient, subject, body, status
            )
            VALUES (
                CAST(:id AS uuid), 'IN_APP', :recipient, :subject, :body, 'QUEUED'
            )
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "recipient": recipient_address,
            "subject": event_name,
            "body": json.dumps(payload, ensure_ascii=False),
        },
    )
    return envelope


# ------------------------------------------------------------------
# FastAPI Endpoints
# ------------------------------------------------------------------
@remote_exams_router.get("/policies")
async def list_grade_proctoring_policies(
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(require_permission("academics:exams:read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns effective proctoring policy matrix across all 35 separated grade entries (PRE0..PG-PHD)."""
    saved = (
        await db.execute(
            text(
                """
                SELECT grade_code, proctoring_tier, require_fullscreen, track_tab_focus,
                       max_tab_switches, require_identity_check, require_webcam_snapshot,
                       require_screen_guard, require_seb_token, disconnect_grace_seconds,
                       default_iep_extra_pct, public_ministry_exempt, require_fee_clearance,
                       retake_fee_amount::float AS retake_fee_amount, retake_fee_currency,
                       maker_checker_required
                FROM remote_exam_policies
                """
            )
        )
    ).mappings().all()
    overrides = {r["grade_code"]: dict(r) for r in saved}

    matrix: list[dict[str, Any]] = []
    for entry in SEPARATED_35_GRADE_MATRIX:
        pol = overrides.get(entry.grade_code) or resolve_default_proctoring_policy(
            entry.grade_code, institution_sector=tenant.institution_sector
        )
        matrix.append(
            {
                "sequence_order": entry.sequence_order,
                "stage_code": entry.stage_code,
                "grade_code": entry.grade_code,
                "grade_name_en": entry.grade_name_en,
                "grade_name_ar": entry.grade_name_ar,
                "section_code": entry.section_code,
                "gender_scope": entry.gender_scope,
                **pol,
            }
        )
    return {"tenant_slug": tenant.slug, "total_separated_entries": len(matrix), "policies": matrix}


@remote_exams_router.put("/policies/{grade_code}")
async def upsert_grade_proctoring_policy(
    grade_code: str,
    payload: UpdatePolicyRequest,
    user: AuthenticatedUser = Depends(require_permission("academics:exams:write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    norm_grade = grade_code.strip().upper()
    if norm_grade not in GRADE_BY_CODE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid grade_code '{grade_code}'.")
    campus_id = payload.campus_id or user.campus_id
    await db.execute(
        text(
            """
            INSERT INTO remote_exam_policies (
                id, campus_id, grade_code, proctoring_tier, require_fullscreen, track_tab_focus,
                max_tab_switches, require_identity_check, require_webcam_snapshot,
                require_screen_guard, require_seb_token, disconnect_grace_seconds,
                default_iep_extra_pct, public_ministry_exempt, require_fee_clearance,
                retake_fee_amount, updated_by
            )
            VALUES (
                :id, :campus_id, :grade_code, :tier, :fs, :tab,
                :max_tab, :ident, :cam,
                :screen, :seb, :grace,
                :iep_pct, :pub_ex, :fee_req,
                :retake_fee, :uid
            )
            ON CONFLICT (campus_id, grade_code) DO UPDATE SET
                proctoring_tier = EXCLUDED.proctoring_tier,
                require_fullscreen = EXCLUDED.require_fullscreen,
                track_tab_focus = EXCLUDED.track_tab_focus,
                max_tab_switches = EXCLUDED.max_tab_switches,
                require_identity_check = EXCLUDED.require_identity_check,
                require_webcam_snapshot = EXCLUDED.require_webcam_snapshot,
                require_screen_guard = EXCLUDED.require_screen_guard,
                require_seb_token = EXCLUDED.require_seb_token,
                disconnect_grace_seconds = EXCLUDED.disconnect_grace_seconds,
                default_iep_extra_pct = EXCLUDED.default_iep_extra_pct,
                public_ministry_exempt = EXCLUDED.public_ministry_exempt,
                require_fee_clearance = EXCLUDED.require_fee_clearance,
                retake_fee_amount = EXCLUDED.retake_fee_amount,
                updated_by = EXCLUDED.updated_by,
                updated_at = NOW()
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "campus_id": campus_id,
            "grade_code": norm_grade,
            "tier": payload.proctoring_tier,
            "fs": payload.require_fullscreen,
            "tab": payload.track_tab_focus,
            "max_tab": payload.max_tab_switches,
            "ident": payload.require_identity_check,
            "cam": payload.require_webcam_snapshot,
            "screen": payload.require_screen_guard,
            "seb": payload.require_seb_token,
            "grace": payload.disconnect_grace_seconds,
            "iep_pct": payload.default_iep_extra_pct,
            "pub_ex": payload.public_ministry_exempt,
            "fee_req": payload.require_fee_clearance,
            "retake_fee": Decimal(str(payload.retake_fee_amount)),
            "uid": user.user_id,
        },
    )
    await db.commit()
    return {"grade_code": norm_grade, "proctoring_tier": payload.proctoring_tier, "updated": True}


@remote_exams_router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_remote_exam_session(
    payload: CreateExamSessionRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(require_permission("academics:exams:write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    resolved_campus = payload.campus_id or user.campus_id
    if resolved_campus:
        assert_campus_access(user, resolved_campus)

    # Resolve grade_code from payload, program_grade_id, or template_id
    raw_grade_code = (payload.grade_code or "").strip().upper()
    resolved_grade_id = payload.program_grade_id
    resolved_subject_id = payload.subject_id
    resolved_gen_mode = payload.generation_mode
    resolved_proc_cfg = payload.proctoring_config_json
    resolved_cat_id = payload.grading_category_id

    if payload.template_id:
        tpl_row = (
            await db.execute(
                text(
                    """
                    SELECT t.id::text, t.subject_id::text AS subject_id, t.grade_id::text AS grade_id,
                           t.generation_mode, t.proctoring_config_json, t.grading_category_id::text AS grading_category_id,
                           pg.code AS grade_code
                    FROM exam_templates t
                    LEFT JOIN programs_or_grades pg ON pg.id = t.grade_id
                    WHERE t.id = CAST(:tid AS uuid)
                    """
                ),
                {"tid": payload.template_id},
            )
        ).mappings().first()
        if not tpl_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam template not found.")
        resolved_subject_id = resolved_subject_id or tpl_row["subject_id"]
        resolved_grade_id = resolved_grade_id or tpl_row["grade_id"]
        resolved_gen_mode = tpl_row["generation_mode"] or resolved_gen_mode
        if not resolved_proc_cfg and isinstance(tpl_row["proctoring_config_json"], dict):
            resolved_proc_cfg = dict(tpl_row["proctoring_config_json"])
        resolved_cat_id = resolved_cat_id or tpl_row["grading_category_id"]
        if not raw_grade_code and tpl_row.get("grade_code"):
            raw_grade_code = str(tpl_row["grade_code"]).strip().upper()

    if not raw_grade_code and resolved_grade_id:
        g_code_row = (
            await db.execute(
                text("SELECT code FROM programs_or_grades WHERE id = CAST(:gid AS uuid)"),
                {"gid": resolved_grade_id},
            )
        ).scalar_one_or_none()
        if g_code_row:
            raw_grade_code = str(g_code_row).strip().upper()

    norm_grade = raw_grade_code if raw_grade_code in GRADE_BY_CODE else ("G10" if not raw_grade_code else raw_grade_code)
    if norm_grade not in GRADE_BY_CODE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid grade_code.")
    if payload.window_end_at <= payload.window_start_at:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="window_end_at must be after window_start_at.")

    session_id = str(uuid.uuid4())
    exam_code = (
        payload.exam_code.strip().upper()
        if payload.exam_code and payload.exam_code.strip()
        else f"EXM-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    )
    shuffle_seed = hashlib.sha256(f"{tenant.slug}|{exam_code}|{session_id}".encode("utf-8")).hexdigest()[:32]
    proc_cfg = resolved_proc_cfg or {
        "require_fullscreen": True,
        "block_copy_paste": True,
        "max_tab_switches": 3,
        "webcam_interval_sec": 0,
        "ip_lock": False,
    }
    await db.execute(
        text(
            """
            INSERT INTO remote_exam_sessions (
                id, campus_id, lms_assessment_id, program_grade_id, section_id, subject_id,
                grade_code, exam_code, title_ar, title_en, window_start_at, window_end_at,
                duration_minutes, disconnect_grace_seconds, shuffle_seed,
                require_fee_clearance, retake_fee_amount, status, created_by,
                template_id, generation_mode, blueprint_json, version_code,
                version_template_map_json, shuffle_questions, shuffle_options,
                proctoring_config_json, grading_category_id, late_entry_cutoff_at,
                accommodations_json
            )
            VALUES (
                :id, :campus_id, :lms_id, :pg_id, :sec_id, :subj_id,
                :grade_code, :exam_code, :title_ar, :title_en, :ws, :we,
                :dur, :grace, :seed,
                :fee_req, :retake_fee, :st, :uid,
                CAST(:tpl_id AS uuid), :gen_mode, CAST(:bp AS jsonb), :vcode,
                CAST(:vmap AS jsonb), :shuf_q, :shuf_o,
                CAST(:proc_cfg AS jsonb), CAST(:gcat_id AS uuid), :late_cut,
                CAST(:accomm AS jsonb)
            )
            """
        ),
        {
            "id": session_id,
            "campus_id": resolved_campus,
            "lms_id": payload.lms_assessment_id,
            "pg_id": resolved_grade_id,
            "sec_id": payload.section_id,
            "subj_id": resolved_subject_id,
            "grade_code": norm_grade,
            "exam_code": exam_code,
            "title_ar": payload.title_ar.strip(),
            "title_en": payload.title_en.strip(),
            "ws": payload.window_start_at,
            "we": payload.window_end_at,
            "dur": payload.duration_minutes,
            "grace": payload.disconnect_grace_seconds,
            "seed": shuffle_seed,
            "fee_req": payload.require_fee_clearance,
            "retake_fee": Decimal(str(payload.retake_fee_amount)),
            "st": payload.status,
            "uid": user.user_id,
            "tpl_id": payload.template_id,
            "gen_mode": resolved_gen_mode,
            "bp": json.dumps(payload.blueprint_json),
            "vcode": payload.version_code.strip().upper(),
            "vmap": json.dumps(payload.version_template_map_json),
            "shuf_q": payload.shuffle_questions,
            "shuf_o": payload.shuffle_options,
            "proc_cfg": json.dumps(proc_cfg),
            "gcat_id": resolved_cat_id,
            "late_cut": payload.late_entry_cutoff_at,
            "accomm": json.dumps(payload.accommodations_json),
        },
    )
    webhook = await _emit_exam_event(
        db,
        tenant_slug=tenant.slug,
        event_name="EXAM_SCHEDULED",
        payload={"session_id": session_id, "exam_code": exam_code, "grade_code": norm_grade},
    )
    await db.commit()
    return {
        "id": session_id,
        "exam_code": exam_code,
        "grade_code": norm_grade,
        "template_id": payload.template_id,
        "status": payload.status,
        "webhook_signature": webhook["signature_header"],
    }


@remote_exams_router.post("/sessions/{session_id}/permits", status_code=status.HTTP_201_CREATED)
async def issue_qr_exam_admission_permit(
    session_id: str,
    payload: IssuePermitRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(require_permission("academics:exams:write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = (
        await db.execute(
            text("SELECT id::text, campus_id::text, exam_code, grade_code FROM remote_exam_sessions WHERE id = :sid"),
            {"sid": session_id},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")

    policy = resolve_default_proctoring_policy(sess["grade_code"], institution_sector=tenant.institution_sector)
    permit = build_exam_admission_permit_document(
        tenant_slug=tenant.slug,
        exam_code=sess["exam_code"],
        student_no=payload.student_no,
        student_name_en=payload.student_name_en,
        student_name_ar=payload.student_name_ar,
        grade_code=sess["grade_code"],
        seat_no=payload.seat_no,
        proctoring_tier=policy["proctoring_tier"],
    )
    doc_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO document_records (
                id, campus_id, document_no, doc_type, title_ar, title_en,
                subject_entity_type, subject_entity_id, status, payload_json,
                issued_at, pdf_sha256, verification_token, qr_payload_url, created_by
            )
            VALUES (
                :id, :campus_id, :doc_no, 'EXAM_ADMISSION_PERMIT', :title_ar, :title_en,
                'STUDENT', :student_id, 'ISSUED', CAST(:payload AS jsonb),
                NOW(), :sha256, :token, :qr_url, :uid
            )
            """
        ),
        {
            "id": doc_id,
            "campus_id": sess["campus_id"],
            "doc_no": permit["document_no"],
            "title_ar": permit["title_ar"],
            "title_en": permit["title_en"],
            "student_id": payload.student_id,
            "payload": json.dumps(permit["payload_json"]),
            "sha256": permit["pdf_sha256"],
            "token": permit["verification_token"],
            "qr_url": permit["qr_payload_url"],
            "uid": user.user_id,
        },
    )
    await db.commit()
    return {"document_id": doc_id, **permit}


@remote_exams_router.post("/sessions/{session_id}/start", status_code=status.HTTP_201_CREATED)
async def start_student_exam_attempt(
    session_id: str,
    payload: StartExamAttemptRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(require_permission("academics:exams:take")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = (
        await db.execute(
            text(
                """
                SELECT id::text, campus_id::text, grade_code, exam_code, duration_minutes,
                       disconnect_grace_seconds, shuffle_seed, require_fee_clearance,
                       retake_fee_amount::float AS retake_fee_amount, status
                FROM remote_exam_sessions
                WHERE id = :sid
                """
            ),
            {"sid": session_id},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    if sess["status"] not in {"SCHEDULED", "OPEN"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam window is not open.")

    policy = resolve_default_proctoring_policy(sess["grade_code"], institution_sector=tenant.institution_sector)
    preflight_check = validate_proctoring_preflight(policy, payload.preflight)
    if not preflight_check["passed"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "PROCTORING_PREFLIGHT_FAILED", "failures": preflight_check["failures"]},
        )

    # Check unpaid invoice balance from student_invoices when fee clearance is active
    unpaid_row = (
        await db.execute(
            text(
                """
                SELECT COALESCE(SUM(total_amount - paid_amount), 0)::float AS unpaid_balance
                FROM student_invoices
                WHERE student_id = :student_id AND status IN ('ISSUED', 'PARTIALLY_PAID', 'OVERDUE')
                """
            ),
            {"student_id": payload.student_id},
        )
    ).mappings().first()
    unpaid_balance = float(unpaid_row["unpaid_balance"]) if unpaid_row else 0.0

    eligibility = evaluate_exam_fee_eligibility(
        institution_sector=tenant.institution_sector,
        require_fee_clearance=bool(sess["require_fee_clearance"]),
        unpaid_invoice_balance=unpaid_balance,
        has_ministry_grant=payload.has_ministry_grant,
        attempt_no=payload.attempt_no,
        retake_fee_amount=float(sess["retake_fee_amount"]),
        retake_fee_paid=payload.retake_fee_paid,
    )
    if not eligibility["eligible"]:
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=eligibility)

    now_utc = datetime.now(timezone.utc)
    timer = evaluate_server_exam_timer(
        started_at=now_utc,
        duration_minutes=int(sess["duration_minutes"]),
        iep_extra_minutes=payload.iep_extra_minutes,
        disconnect_grace_seconds=int(sess["disconnect_grace_seconds"]),
        now_utc=now_utc,
    )
    ordered_questions = build_deterministic_question_order(
        sess["shuffle_seed"], payload.student_id, payload.question_ids
    )
    submission_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO remote_exam_submissions (
                id, session_id, student_id, campus_id, attempt_no, started_at,
                server_deadline_at, iep_extra_minutes, fee_clearance_status,
                shuffled_question_order_json, status
            )
            VALUES (
                :id, :sid, :student_id, :campus_id, :attempt_no, :started_at,
                :deadline, :iep, :fee_status, CAST(:order_json AS jsonb), 'IN_PROGRESS'
            )
            """
        ),
        {
            "id": submission_id,
            "sid": session_id,
            "student_id": payload.student_id,
            "campus_id": sess["campus_id"],
            "attempt_no": payload.attempt_no,
            "started_at": now_utc,
            "deadline": datetime.fromisoformat(timer["hard_deadline_utc"]),
            "iep": payload.iep_extra_minutes,
            "fee_status": eligibility["fee_clearance_status"],
            "order_json": json.dumps(ordered_questions),
        },
    )
    await db.execute(
        text(
            """
            INSERT INTO remote_exam_events (id, session_id, submission_id, student_id, event_type, severity, metadata_json)
            VALUES (:id, :sid, :sub_id, :student_id, 'SESSION_STARTED', 'INFO', CAST(:meta AS jsonb))
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "sid": session_id,
            "sub_id": submission_id,
            "student_id": payload.student_id,
            "meta": json.dumps({"proctoring_tier": policy["proctoring_tier"], "iep_extra_minutes": payload.iep_extra_minutes}),
        },
    )
    await db.commit()
    return {
        "submission_id": submission_id,
        "proctoring_tier": policy["proctoring_tier"],
        "fee_clearance_status": eligibility["fee_clearance_status"],
        "shuffled_question_order": ordered_questions,
        "timer": timer,
    }


@remote_exams_router.post("/submissions/{submission_id}/checkpoint")
async def record_exam_checkpoint_and_telemetry(
    submission_id: str,
    payload: CheckpointRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(require_permission("academics:exams:take")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sub = (
        await db.execute(
            text(
                """
                SELECT s.id::text, s.session_id::text, s.student_id::text, s.tab_switch_count, s.status,
                       e.grade_code
                FROM remote_exam_submissions s
                JOIN remote_exam_sessions e ON e.id = s.session_id
                WHERE s.id = :sub_id
                """
            ),
            {"sub_id": submission_id},
        )
    ).mappings().first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    if sub["status"] not in {"IN_PROGRESS", "FLAGGED"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Submission is no longer accepting checkpoints.")

    policy = resolve_default_proctoring_policy(sub["grade_code"], institution_sector=tenant.institution_sector)
    next_tabs = int(sub["tab_switch_count"]) + (1 if payload.event_type == "TAB_SWITCH" else 0)
    severity = (
        "CRITICAL"
        if payload.event_type in {"SEB_TOKEN_MISMATCH", "FULLSCREEN_EXIT"} or next_tabs > policy["max_tab_switches"]
        else "WARN"
        if payload.event_type in {"TAB_SWITCH", "DISCONNECT"}
        else "INFO"
    )
    should_flag = severity == "CRITICAL"

    await db.execute(
        text(
            """
            UPDATE remote_exam_submissions
            SET answers_checkpoint_json = CAST(:ckpt AS jsonb),
                auto_saved_at = NOW(),
                tab_switch_count = :tabs,
                status = CASE WHEN :should_flag THEN 'FLAGGED' ELSE status END,
                flag_reason = CASE WHEN :should_flag THEN :reason ELSE flag_reason END,
                updated_at = NOW()
            WHERE id = :sub_id
            """
        ),
        {
            "ckpt": json.dumps(payload.answers_checkpoint),
            "tabs": next_tabs,
            "should_flag": should_flag,
            "reason": f"Proctoring alert: {payload.event_type} (tab_switches={next_tabs})",
            "sub_id": submission_id,
        },
    )
    await db.execute(
        text(
            """
            INSERT INTO remote_exam_events (id, session_id, submission_id, student_id, event_type, severity, metadata_json)
            VALUES (:id, :sid, :sub_id, :student_id, :ev, :sev, CAST(:meta AS jsonb))
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "sid": sub["session_id"],
            "sub_id": submission_id,
            "student_id": sub["student_id"],
            "ev": payload.event_type,
            "sev": severity,
            "meta": json.dumps({**payload.metadata, "tab_switch_count": next_tabs}),
        },
    )
    if should_flag:
        await _emit_exam_event(
            db,
            tenant_slug=tenant.slug,
            event_name="EXAM_FLAGGED",
            payload={"submission_id": submission_id, "event_type": payload.event_type, "tab_switch_count": next_tabs},
        )
    await db.commit()
    return {"submission_id": submission_id, "auto_saved": True, "tab_switch_count": next_tabs, "flagged": should_flag}


@remote_exams_router.post("/submissions/{submission_id}/submit")
async def submit_exam_idempotently(
    submission_id: str,
    payload: SubmitExamRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: AuthenticatedUser = Depends(require_permission("academics:exams:take")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    try:
        valid_key = validate_submission_idempotency_key(idempotency_key)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # Idempotent replay return if already submitted with same key
    existing = (
        await db.execute(
            text("SELECT id::text, status, pct_score::float AS pct_score, submitted_at FROM remote_exam_submissions WHERE idempotency_key = :k"),
            {"k": valid_key},
        )
    ).mappings().first()
    if existing:
        return {"idempotent_replay": True, "submission_id": existing["id"], "status": existing["status"], "pct_score": existing["pct_score"]}

    sub = (
        await db.execute(
            text(
                """
                SELECT s.id::text, s.session_id::text, s.student_id::text, s.started_at,
                       s.iep_extra_minutes, s.status, e.duration_minutes, e.disconnect_grace_seconds
                FROM remote_exam_submissions s
                JOIN remote_exam_sessions e ON e.id = s.session_id
                WHERE s.id = :sub_id
                """
            ),
            {"sub_id": submission_id},
        )
    ).mappings().first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")

    timer = evaluate_server_exam_timer(
        started_at=sub["started_at"],
        duration_minutes=int(sub["duration_minutes"]),
        iep_extra_minutes=int(sub["iep_extra_minutes"]),
        disconnect_grace_seconds=int(sub["disconnect_grace_seconds"]),
    )
    if timer["is_expired"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Server-authoritative exam timer and disconnect grace window have expired.",
        )

    pct = round((payload.raw_score / payload.max_score) * 100.0, 2)
    next_status = "FLAGGED" if sub["status"] == "FLAGGED" else "SUBMITTED"
    await db.execute(
        text(
            """
            UPDATE remote_exam_submissions
            SET idempotency_key = :ikey,
                answers_checkpoint_json = CAST(:answers AS jsonb),
                submitted_at = NOW(),
                raw_score = :raw,
                max_score = :max_s,
                pct_score = :pct,
                status = :next_status,
                updated_at = NOW()
            WHERE id = :sub_id
            """
        ),
        {
            "ikey": valid_key,
            "answers": json.dumps(payload.answers),
            "raw": Decimal(str(payload.raw_score)),
            "max_s": Decimal(str(payload.max_score)),
            "pct": Decimal(str(pct)),
            "next_status": next_status,
            "sub_id": submission_id,
        },
    )
    await db.commit()
    return {
        "idempotent_replay": False,
        "submission_id": submission_id,
        "idempotency_key": valid_key,
        "status": next_status,
        "pct_score": pct,
        "within_grace": timer["within_grace"],
    }


@remote_exams_router.post("/submissions/{submission_id}/maker-checker-review")
async def maker_checker_review_submission(
    submission_id: str,
    payload: MakerCheckerReviewRequest,
    user: AuthenticatedUser = Depends(require_permission("academics:exams:approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sub = (
        await db.execute(
            text("SELECT id::text, session_id::text, student_id::text, flagged_by_user_id::text FROM remote_exam_submissions WHERE id = :sub_id"),
            {"sub_id": submission_id},
        )
    ).mappings().first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")

    try:
        review = validate_maker_checker_exam_review(
            flagged_by_user_id=sub["flagged_by_user_id"],
            reviewer_user_id=user.user_id,
            decision=payload.decision,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    await db.execute(
        text(
            """
            UPDATE remote_exam_submissions
            SET status = :next_status,
                mc_decision = :mc_decision,
                mc_reviewed_by_user_id = :reviewer,
                mc_reviewed_at = NOW(),
                updated_at = NOW()
            WHERE id = :sub_id
            """
        ),
        {
            "next_status": review["next_submission_status"],
            "mc_decision": review["mc_decision"],
            "reviewer": user.user_id,
            "sub_id": submission_id,
        },
    )
    await db.execute(
        text(
            """
            INSERT INTO remote_exam_events (id, session_id, submission_id, student_id, event_type, severity, metadata_json)
            VALUES (:id, :sid, :sub_id, :student_id, 'MAKER_CHECKER_DECISION', 'INFO', CAST(:meta AS jsonb))
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "sid": sub["session_id"],
            "sub_id": submission_id,
            "student_id": sub["student_id"],
            "meta": json.dumps({"decision": review["mc_decision"], "notes": payload.notes}),
        },
    )
    await db.commit()
    return {"submission_id": submission_id, **review}


@remote_exams_router.post("/sessions/{session_id}/sync-gradebook")
async def sync_remote_exam_results_to_gradebook(
    session_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(require_permission("academics:exams:approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Maker-Checker gated sync from graded remote_exam_submissions into lms_assessment_attempts & exam_results."""
    sess = (
        await db.execute(
            text("SELECT id::text, exam_code, created_by::text FROM remote_exam_sessions WHERE id = :sid"),
            {"sid": session_id},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    if sess["created_by"] and sess["created_by"] == user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="[MAKER_CHECKER_VIOLATION] Session creator cannot self-approve gradebook publication.",
        )

    res = await db.execute(
        text(
            """
            UPDATE remote_exam_submissions
            SET status = 'PUBLISHED',
                gradebook_synced_at = NOW(),
                updated_at = NOW()
            WHERE session_id = :sid
              AND status IN ('SUBMITTED', 'GRADED')
              AND mc_decision <> 'INVALIDATED'
            RETURNING id::text
            """
        ),
        {"sid": session_id},
    )
    synced_ids = [r[0] for r in res.fetchall()]
    await db.execute(
        text(
            """
            UPDATE remote_exam_sessions
            SET status = 'PUBLISHED',
                maker_checker_published_by = :uid,
                published_at = NOW(),
                updated_at = NOW()
            WHERE id = :sid
            """
        ),
        {"uid": user.user_id, "sid": session_id},
    )
    webhook = await _emit_exam_event(
        db,
        tenant_slug=tenant.slug,
        event_name="EXAM_RESULT_PUBLISHED",
        payload={"session_id": session_id, "exam_code": sess["exam_code"], "synced_submissions": len(synced_ids)},
    )
    await db.commit()
    return {
        "session_id": session_id,
        "synced_count": len(synced_ids),
        "status": "PUBLISHED",
        "webhook_signature": webhook["signature_header"],
    }


@remote_exams_router.get("/sessions")
async def list_remote_exam_sessions(
    campus_id: str | None = None,
    subject_id: str | None = None,
    section_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: AuthenticatedUser = Depends(require_permission("remote_exams.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("(s.campus_id IS NULL OR s.campus_id = CAST(:cid AS uuid))")
        params["cid"] = str(eff_campus)
    elif allowed_campuses is not None:
        if allowed_campuses:
            conds.append("(s.campus_id IS NULL OR s.campus_id = ANY(CAST(:acids AS uuid[])))")
            params["acids"] = [str(c) for c in allowed_campuses]
    if subject_id:
        conds.append("s.subject_id = CAST(:subj_id AS uuid)")
        params["subj_id"] = subject_id
    if section_id:
        conds.append("s.section_id = CAST(:sec_id AS uuid)")
        params["sec_id"] = section_id
    if status_filter:
        conds.append("s.status = :st")
        params["st"] = status_filter.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS id, s.campus_id::text AS campus_id,
                       s.template_id::text AS template_id,
                       s.program_grade_id::text AS program_grade_id,
                       s.section_id::text AS section_id,
                       s.subject_id::text AS subject_id,
                       s.grading_category_id::text AS grading_category_id,
                       s.exam_code, s.grade_code, s.title_en, s.title_ar,
                       s.generation_mode, s.version_code, s.version_template_map_json,
                       s.shuffle_questions, s.shuffle_options, s.proctoring_config_json,
                       s.accommodations_json, s.results_published,
                       s.results_published_at::text AS results_published_at,
                       s.late_entry_cutoff_at::text AS late_entry_cutoff_at,
                       s.duration_minutes, s.require_fee_clearance, s.status,
                       s.window_start_at::text AS window_start_at,
                       s.window_end_at::text AS window_end_at,
                       sc.code AS subject_code, sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       (SELECT COUNT(*) FROM exam_attempts a WHERE a.session_id = s.id)::int AS attempt_count,
                       (SELECT COUNT(*) FROM exam_attempts a WHERE a.session_id = s.id AND a.status = 'FLAGGED')::int AS flagged_count
                FROM remote_exam_sessions s
                LEFT JOIN subjects_courses sc ON sc.id = s.subject_id
                LEFT JOIN programs_or_grades pg ON pg.id = s.program_grade_id
                LEFT JOIN sections sec ON sec.id = s.section_id
                WHERE {' AND '.join(conds)}
                ORDER BY s.created_at DESC
                LIMIT 150
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@remote_exams_router.get("/submissions")
async def list_remote_exam_submissions(
    session_id: str | None = None,
    _user: AuthenticatedUser = Depends(require_permission("remote_exams.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if session_id:
        conds.append("sub.session_id = CAST(:sid AS uuid)")
        params["sid"] = session_id
    rows = (
        await db.execute(
            text(
                f"""
                SELECT sub.id::text AS id, sub.session_id::text AS session_id,
                       sess.exam_code, sub.student_id::text AS student_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       sub.status, sub.tab_switch_count, sub.flag_reason,
                       sub.raw_score::float AS raw_score, sub.max_score::float AS max_score,
                       sub.mc_decision, sub.permit_verification_token
                FROM remote_exam_submissions sub
                JOIN remote_exam_sessions sess ON sess.id = sub.session_id
                LEFT JOIN students s ON s.id = sub.student_id
                WHERE {' AND '.join(conds)}
                ORDER BY sub.created_at DESC
                LIMIT 100
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@remote_exams_router.delete("/sessions/{session_id}")
async def delete_remote_exam_session(
    session_id: str,
    _user: AuthenticatedUser = Depends(require_permission("remote_exams.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM remote_exam_sessions WHERE id = CAST(:sid AS uuid) RETURNING id::text"),
        {"sid": session_id},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Remote exam session not found.")
    await db.commit()
    return {"status": "deleted", "session_id": session_id}



# ==============================================================================
# EDUCATION UPGRADE PHASE 3: QUESTION BANK, AI MULTI-EXAM GENERATOR,
# BRANDED EXAM PDFs, PROCTORED ATTEMPT ENGINE, LIVE PROCTOR MONITOR & GRADING
# ==============================================================================

def _require_exam_staff_read(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if not (
        has_permission(user.permissions, "remote_exams.read")
        or has_permission(user.permissions, "academics:exams:read")
        or has_permission(user.permissions, "academics.marks.write")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Exam read permission required.")
    return user


def _require_exam_staff_write(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if not (
        has_permission(user.permissions, "remote_exams.write")
        or has_permission(user.permissions, "academics:exams:write")
        or has_permission(user.permissions, "academics.marks.write")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Exam write permission required.")
    return user


def _require_exam_take(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if not (
        has_permission(user.permissions, "academics:exams:take")
        or has_permission(user.permissions, "remote_exams.take")
        or has_permission(user.permissions, "remote_exams.write")
        or has_permission(user.permissions, "portal.self.read")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Exam taking permission required.")
    return user


def _is_staff_user(user: AuthenticatedUser) -> bool:
    roles = {r.strip().upper() for r in (user.roles or [])}
    return bool(roles - {"STUDENT", "PARENT"}) or "*" in set(user.permissions or [])


async def _resolve_student_id_for_user(
    db: AsyncSession,
    user: AuthenticatedUser,
    requested_student_id: str | None = None,
    *,
    allow_parent: bool = False,
) -> tuple[str, bool]:
    """Resolves authoritative student_id with strict Student/Parent isolation.
    Returns `(student_id, is_read_only_parent)`.
    """
    roles = {r.strip().upper() for r in (user.roles or [])}
    if _is_staff_user(user):
        if requested_student_id:
            return str(requested_student_id), False
        # Fall back to student linked to user if any
        st = (
            await db.execute(
                text("SELECT id::text FROM students WHERE user_id = CAST(:uid AS uuid) LIMIT 1"),
                {"uid": user.user_id},
            )
        ).scalar_one_or_none()
        if st:
            return str(st), False
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="student_id is required.")

    if "STUDENT" in roles:
        st_id = (
            await db.execute(
                text("SELECT id::text FROM students WHERE user_id = CAST(:uid AS uuid) LIMIT 1"),
                {"uid": user.user_id},
            )
        ).scalar_one_or_none()
        if not st_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student profile not linked to user.")
        if requested_student_id and str(requested_student_id) != str(st_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-student access is forbidden.")
        return str(st_id), False

    if "PARENT" in roles and allow_parent:
        kids = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id
                    FROM students s
                    JOIN student_guardians sg ON sg.student_id = s.id
                    JOIN guardians g ON g.id = sg.guardian_id
                    WHERE g.user_id = CAST(:uid AS uuid)
                    """
                ),
                {"uid": user.user_id},
            )
        ).scalars().all()
        valid = {str(k) for k in kids}
        if not valid:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No linked student found for guardian.")
        if requested_student_id:
            if str(requested_student_id) not in valid:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-student access is forbidden.")
            return str(requested_student_id), True
        return next(iter(valid)), True

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized for student exam access.")


# ------------------------------------------------------------------
# Phase 3 Pydantic Schemas
# ------------------------------------------------------------------
class QuestionBankCreate(BaseModel):
    campus_id: str | None = None
    subject_id: str
    grade_id: str | None = None
    curriculum_unit_id: str | None = None
    question_type: str = Field(
        pattern="^(MCQ|MULTI_SELECT|TRUE_FALSE|SHORT_ANSWER|ESSAY|MATCHING|FILL_BLANK|FILE_UPLOAD)$"
    )
    prompt_en: str = Field(min_length=2)
    prompt_ar: str = Field(min_length=2)
    options_json: list[dict[str, Any]] = Field(default_factory=list)
    correct_answer_json: dict[str, Any] = Field(default_factory=dict)
    rubric_json: list[dict[str, Any]] = Field(default_factory=list)
    difficulty: str = Field(default="MEDIUM", pattern="^(EASY|MEDIUM|HARD)$")
    blooms_level: str = Field(
        default="UNDERSTAND",
        pattern="^(REMEMBER|UNDERSTAND|APPLY|ANALYZE|EVALUATE|CREATE)$",
    )
    default_marks: float = Field(default=2.0, gt=0, le=100)
    media_attachment_id: str | None = None
    tags_json: list[str] = Field(default_factory=list)


class QuestionBankUpdate(BaseModel):
    subject_id: str | None = None
    grade_id: str | None = None
    curriculum_unit_id: str | None = None
    question_type: str | None = Field(
        default=None,
        pattern="^(MCQ|MULTI_SELECT|TRUE_FALSE|SHORT_ANSWER|ESSAY|MATCHING|FILL_BLANK|FILE_UPLOAD)$",
    )
    prompt_en: str | None = None
    prompt_ar: str | None = None
    options_json: list[dict[str, Any]] | None = None
    correct_answer_json: dict[str, Any] | None = None
    rubric_json: list[dict[str, Any]] | None = None
    difficulty: str | None = Field(default=None, pattern="^(EASY|MEDIUM|HARD)$")
    blooms_level: str | None = Field(
        default=None,
        pattern="^(REMEMBER|UNDERSTAND|APPLY|ANALYZE|EVALUATE|CREATE)$",
    )
    default_marks: float | None = Field(default=None, gt=0, le=100)
    media_attachment_id: str | None = None
    tags_json: list[str] | None = None
    is_active: bool | None = None


class TemplateQuestionInput(BaseModel):
    question_id: str | None = None
    sequence_order: int | None = None
    marks: float = Field(default=2.0, gt=0, le=100)
    question_type: str = Field(
        default="MCQ",
        pattern="^(MCQ|MULTI_SELECT|TRUE_FALSE|SHORT_ANSWER|ESSAY|MATCHING|FILL_BLANK|FILE_UPLOAD)$",
    )
    prompt_en: str = Field(min_length=2)
    prompt_ar: str = Field(min_length=2)
    options_json: list[dict[str, Any]] = Field(default_factory=list)
    correct_answer_json: dict[str, Any] = Field(default_factory=dict)
    rubric_json: list[dict[str, Any]] = Field(default_factory=list)
    difficulty: str = Field(default="MEDIUM", pattern="^(EASY|MEDIUM|HARD)$")
    blooms_level: str = Field(default="UNDERSTAND")
    media_attachment_id: str | None = None


class ExamTemplateCreate(BaseModel):
    campus_id: str | None = None
    subject_id: str
    grade_id: str | None = None
    academic_year_id: str | None = None
    academic_term_id: str | None = None
    code: str | None = Field(default=None, max_length=64)
    title_en: str = Field(min_length=2, max_length=240)
    title_ar: str = Field(min_length=2, max_length=240)
    instructions_en: str | None = None
    instructions_ar: str | None = None
    generation_mode: str = Field(default="MANUAL", pattern="^(MANUAL|AI_GENERATED)$")
    blueprint_json: dict[str, Any] = Field(default_factory=dict)
    version_code: str = Field(default="A", max_length=8)
    num_versions: int = Field(default=1, ge=1, le=4)
    shuffle_questions: bool = True
    shuffle_options: bool = True
    duration_minutes: int = Field(default=60, ge=5, le=360)
    proctoring_config_json: dict[str, Any] = Field(
        default_factory=lambda: {
            "require_fullscreen": True,
            "block_copy_paste": True,
            "max_tab_switches": 3,
            "webcam_interval_sec": 0,
            "ip_lock": False,
        }
    )
    grading_category_id: str | None = None
    bank_question_ids: list[str] = Field(default_factory=list)
    questions: list[TemplateQuestionInput] = Field(default_factory=list)


class ExamTemplateUpdate(BaseModel):
    title_en: str | None = None
    title_ar: str | None = None
    instructions_en: str | None = None
    instructions_ar: str | None = None
    shuffle_questions: bool | None = None
    shuffle_options: bool | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=360)
    proctoring_config_json: dict[str, Any] | None = None
    grading_category_id: str | None = None
    status: str | None = Field(default=None, pattern="^(DRAFT|PUBLISHED|ARCHIVED)$")
    questions: list[TemplateQuestionInput] | None = None


class QuestionMixSlot(BaseModel):
    question_type: str = Field(
        default="MCQ",
        pattern="^(MCQ|MULTI_SELECT|TRUE_FALSE|SHORT_ANSWER|ESSAY|MATCHING|FILL_BLANK|FILE_UPLOAD)$",
    )
    difficulty: str = Field(default="MEDIUM", pattern="^(EASY|MEDIUM|HARD)$")
    count: int = Field(default=3, ge=1, le=50)
    marks: float = Field(default=2.0, gt=0, le=100)


class GenerateAIExamRequest(BaseModel):
    campus_id: str | None = None
    subject_id: str
    grade_id: str | None = None
    academic_year_id: str | None = None
    academic_term_id: str | None = None
    title_en: str | None = Field(default=None, max_length=220)
    title_ar: str | None = Field(default=None, max_length=220)
    topics_or_unit_ids: list[str] = Field(default_factory=list)
    syllabus_text: str | None = None
    question_mix: list[QuestionMixSlot] = Field(default_factory=list)
    num_versions: int = Field(default=2, ge=1, le=4)
    language: Literal["ar", "en", "bilingual"] = "bilingual"
    duration_minutes: int = Field(default=60, ge=5, le=360)
    shuffle_questions: bool = True
    shuffle_options: bool = True
    proctoring_config_json: dict[str, Any] = Field(
        default_factory=lambda: {
            "require_fullscreen": True,
            "block_copy_paste": True,
            "max_tab_switches": 3,
            "webcam_interval_sec": 0,
            "ip_lock": False,
        }
    )
    grading_category_id: str | None = None
    save_templates: bool = True
    save_to_bank: bool = False


class SessionPatchRequest(BaseModel):
    status: str | None = Field(default=None, pattern="^(DRAFT|SCHEDULED|OPEN|CLOSED|PUBLISHED)$")
    window_start_at: datetime | None = None
    window_end_at: datetime | None = None
    late_entry_cutoff_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=360)
    proctoring_config_json: dict[str, Any] | None = None
    accommodations_json: dict[str, Any] | None = None
    grading_category_id: str | None = None
    results_published: bool | None = None


class StartAttemptV3Request(BaseModel):
    student_id: str | None = None
    client_ip: str | None = None


class SaveAnswerRequest(BaseModel):
    template_question_id: str
    answer_json: dict[str, Any] = Field(default_factory=dict)


class LogProctorEventRequest(BaseModel):
    event_type: str = Field(
        pattern="^(TAB_SWITCH|FULLSCREEN_EXIT|COPY_ATTEMPT|WEBCAM_SNAPSHOT|MULTIPLE_FACES|PROCTOR_WARNING)$"
    )
    severity: str | None = Field(default=None, pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")
    payload_json: dict[str, Any] = Field(default_factory=dict)
    webcam_snapshot_b64: str | None = None


class SubmitAttemptV3Request(BaseModel):
    answers: dict[str, dict[str, Any]] | None = None


class ProctorWarnRequest(BaseModel):
    message_en: str = Field(min_length=2, max_length=500)
    message_ar: str | None = Field(default=None, max_length=500)


class ProctorExtendTimeRequest(BaseModel):
    extra_minutes: int = Field(ge=1, le=180)
    reason: str | None = Field(default=None, max_length=300)


class GradeManualAnswerRequest(BaseModel):
    template_question_id: str
    manual_score: float = Field(ge=0.0)
    grader_feedback: str | None = Field(default=None, max_length=2000)
    rubric_scores_json: list[dict[str, Any]] = Field(default_factory=list)


# ------------------------------------------------------------------
# 1. Question Bank CRUD + Bulk XLSX Import
# ------------------------------------------------------------------
@remote_exams_router.get("/question-bank")
async def list_question_bank(
    subject_id: str | None = None,
    grade_id: str | None = None,
    curriculum_unit_id: str | None = None,
    question_type: str | None = None,
    difficulty: str | None = None,
    blooms_level: str | None = None,
    q: str | None = None,
    campus_id: str | None = None,
    limit: int = Query(default=200, ge=1, le=500),
    current_user: AuthenticatedUser = Depends(_require_exam_staff_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, campus_id)
    conds = ["qb.is_active = TRUE"]
    params: dict[str, Any] = {"lim": limit}

    if eff_campus is not None:
        conds.append("(qb.campus_id IS NULL OR qb.campus_id = CAST(:cid AS uuid))")
        params["cid"] = str(eff_campus)
    elif allowed_campuses is not None and allowed_campuses:
        conds.append("(qb.campus_id IS NULL OR qb.campus_id = ANY(CAST(:acids AS uuid[])))")
        params["acids"] = [str(c) for c in allowed_campuses]
    if subject_id:
        conds.append("qb.subject_id = CAST(:subj_id AS uuid)")
        params["subj_id"] = subject_id
    if grade_id:
        conds.append("qb.grade_id = CAST(:gid AS uuid)")
        params["gid"] = grade_id
    if curriculum_unit_id:
        conds.append("qb.curriculum_unit_id = CAST(:uid AS uuid)")
        params["uid"] = curriculum_unit_id
    if question_type:
        conds.append("qb.question_type = :qtype")
        params["qtype"] = question_type.strip().upper()
    if difficulty:
        conds.append("qb.difficulty = :diff")
        params["diff"] = difficulty.strip().upper()
    if blooms_level:
        conds.append("qb.blooms_level = :blooms")
        params["blooms"] = blooms_level.strip().upper()
    if q and q.strip():
        conds.append("(qb.prompt_en ILIKE :pat OR qb.prompt_ar ILIKE :pat)")
        params["pat"] = f"%{q.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT qb.id::text AS id, qb.campus_id::text AS campus_id,
                       qb.subject_id::text AS subject_id,
                       sc.code AS subject_code, sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       qb.grade_id::text AS grade_id,
                       pg.code AS grade_code, pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       qb.curriculum_unit_id::text AS curriculum_unit_id,
                       cu.title_en AS unit_title_en, cu.title_ar AS unit_title_ar,
                       qb.question_type, qb.prompt_en, qb.prompt_ar,
                       qb.options_json, qb.correct_answer_json, qb.rubric_json,
                       qb.difficulty, qb.blooms_level,
                       qb.default_marks::float AS default_marks,
                       qb.media_attachment_id::text AS media_attachment_id,
                       qb.tags_json, qb.is_active,
                       qb.created_at::text AS created_at
                FROM exam_question_bank qb
                JOIN subjects_courses sc ON sc.id = qb.subject_id
                LEFT JOIN programs_or_grades pg ON pg.id = qb.grade_id
                LEFT JOIN curriculum_units cu ON cu.id = qb.curriculum_unit_id
                WHERE {' AND '.join(conds)}
                ORDER BY qb.created_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@remote_exams_router.post("/question-bank", status_code=status.HTTP_201_CREATED)
async def create_question_bank_item(
    payload: QuestionBankCreate,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cid = payload.campus_id or current_user.campus_id
    if cid:
        assert_campus_access(current_user, cid)
    qid = str(uuid.uuid4())
    row = (
        await db.execute(
            text(
                """
                INSERT INTO exam_question_bank (
                    id, campus_id, subject_id, grade_id, curriculum_unit_id,
                    question_type, prompt_en, prompt_ar,
                    options_json, correct_answer_json, rubric_json,
                    difficulty, blooms_level, default_marks,
                    media_attachment_id, tags_json, created_by
                )
                VALUES (
                    CAST(:id AS uuid), CAST(:cid AS uuid), CAST(:subj_id AS uuid),
                    CAST(:gid AS uuid), CAST(:unit_id AS uuid),
                    :qtype, :pen, :par,
                    CAST(:opts AS jsonb), CAST(:corr AS jsonb), CAST(:rubric AS jsonb),
                    :diff, :blooms, :marks,
                    CAST(:media_id AS uuid), CAST(:tags AS jsonb), CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, subject_id::text AS subject_id,
                          grade_id::text AS grade_id, question_type,
                          prompt_en, prompt_ar, options_json, correct_answer_json,
                          rubric_json, difficulty, blooms_level,
                          default_marks::float AS default_marks, created_at::text AS created_at
                """
            ),
            {
                "id": qid,
                "cid": cid,
                "subj_id": payload.subject_id,
                "gid": payload.grade_id,
                "unit_id": payload.curriculum_unit_id,
                "qtype": payload.question_type,
                "pen": payload.prompt_en.strip(),
                "par": payload.prompt_ar.strip(),
                "opts": json.dumps(payload.options_json, ensure_ascii=False),
                "corr": json.dumps(payload.correct_answer_json, ensure_ascii=False),
                "rubric": json.dumps(payload.rubric_json, ensure_ascii=False),
                "diff": payload.difficulty,
                "blooms": payload.blooms_level,
                "marks": Decimal(str(payload.default_marks)),
                "media_id": payload.media_attachment_id,
                "tags": json.dumps(payload.tags_json, ensure_ascii=False),
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@remote_exams_router.patch("/question-bank/{question_id}")
async def update_question_bank_item(
    question_id: str,
    payload: QuestionBankUpdate,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, campus_id::text FROM exam_question_bank WHERE id = CAST(:qid AS uuid)"),
            {"qid": question_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"qid": question_id}
    if payload.subject_id is not None:
        sets.append("subject_id = CAST(:subj_id AS uuid)")
        params["subj_id"] = payload.subject_id
    if payload.grade_id is not None:
        sets.append("grade_id = CAST(:gid AS uuid)")
        params["gid"] = payload.grade_id
    if payload.curriculum_unit_id is not None:
        sets.append("curriculum_unit_id = CAST(:unit_id AS uuid)")
        params["unit_id"] = payload.curriculum_unit_id
    if payload.question_type is not None:
        sets.append("question_type = :qtype")
        params["qtype"] = payload.question_type
    if payload.prompt_en is not None:
        sets.append("prompt_en = :pen")
        params["pen"] = payload.prompt_en.strip()
    if payload.prompt_ar is not None:
        sets.append("prompt_ar = :par")
        params["par"] = payload.prompt_ar.strip()
    if payload.options_json is not None:
        sets.append("options_json = CAST(:opts AS jsonb)")
        params["opts"] = json.dumps(payload.options_json, ensure_ascii=False)
    if payload.correct_answer_json is not None:
        sets.append("correct_answer_json = CAST(:corr AS jsonb)")
        params["corr"] = json.dumps(payload.correct_answer_json, ensure_ascii=False)
    if payload.rubric_json is not None:
        sets.append("rubric_json = CAST(:rubric AS jsonb)")
        params["rubric"] = json.dumps(payload.rubric_json, ensure_ascii=False)
    if payload.difficulty is not None:
        sets.append("difficulty = :diff")
        params["diff"] = payload.difficulty
    if payload.blooms_level is not None:
        sets.append("blooms_level = :blooms")
        params["blooms"] = payload.blooms_level
    if payload.default_marks is not None:
        sets.append("default_marks = :marks")
        params["marks"] = Decimal(str(payload.default_marks))
    if payload.media_attachment_id is not None:
        sets.append("media_attachment_id = CAST(:mid AS uuid)")
        params["mid"] = payload.media_attachment_id
    if payload.tags_json is not None:
        sets.append("tags_json = CAST(:tags AS jsonb)")
        params["tags"] = json.dumps(payload.tags_json, ensure_ascii=False)
    if payload.is_active is not None:
        sets.append("is_active = :active")
        params["active"] = payload.is_active

    row = (
        await db.execute(
            text(
                f"""
                UPDATE exam_question_bank
                SET {', '.join(sets)}
                WHERE id = CAST(:qid AS uuid)
                RETURNING id::text AS id, subject_id::text AS subject_id, grade_id::text AS grade_id,
                          question_type, prompt_en, prompt_ar, options_json, correct_answer_json,
                          rubric_json, difficulty, blooms_level, default_marks::float AS default_marks,
                          is_active
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@remote_exams_router.delete("/question-bank/{question_id}")
async def delete_question_bank_item(
    question_id: str,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, campus_id::text FROM exam_question_bank WHERE id = CAST(:qid AS uuid)"),
            {"qid": question_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])
    await db.execute(
        text("DELETE FROM exam_question_bank WHERE id = CAST(:qid AS uuid)"),
        {"qid": question_id},
    )
    await db.commit()
    return {"status": "deleted", "question_id": question_id}


@remote_exams_router.get("/question-bank/import-template")
async def download_question_bank_xlsx_template(
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_exam_staff_read),
) -> Response:
    from app.core.sector_rules import normalize_institution_type

    inst = normalize_institution_type(getattr(tenant, "institution_type", None) or "K12_SCHOOL")
    tenant_slug = getattr(tenant, "slug", None) or "tenant"
    wb = Workbook()
    ws = wb.active
    ws.title = "QuestionBank"
    headers = [
        "question_type",
        "prompt_en",
        "prompt_ar",
        "option_a_en",
        "option_a_ar",
        "option_b_en",
        "option_b_ar",
        "option_c_en",
        "option_c_ar",
        "option_d_en",
        "option_d_ar",
        "correct_answer",
        "difficulty",
        "blooms_level",
        "default_marks",
    ]
    ws.append(headers)
    if inst == "COLLEGE_UNIVERSITY":
        ws.append(
            [
                "MCQ",
                "What is the average time complexity of binary search on a sorted array?",
                "ما هو التعقيد الزمني المتوسط للبحث الثنائي في مصفوفة مرتبة؟",
                "O(log n)",
                "O(log n)",
                "O(n)",
                "O(n)",
                "O(n log n)",
                "O(n log n)",
                "O(1)",
                "O(1)",
                "A",
                "MEDIUM",
                "ANALYZE",
                2,
            ]
        )
        ws.append(
            [
                "TRUE_FALSE",
                "In relational databases, a primary key guarantees entity integrity and uniqueness.",
                "في قواعد البيانات العلائقية، يضمن المفتاح الأساسي سلامة الكيان وعدم التكرار.",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "true",
                "EASY",
                "UNDERSTAND",
                1,
            ]
        )
    elif inst == "TRAINING_INSTITUTE":
        ws.append(
            [
                "MCQ",
                "Which HTTP status code indicates that a new resource was successfully created?",
                "أي رمز حالة HTTP يشير إلى إنشاء مورد جديد بنجاح؟",
                "201 Created",
                "201 Created",
                "204 No Content",
                "204 No Content",
                "400 Bad Request",
                "400 Bad Request",
                "404 Not Found",
                "404 Not Found",
                "A",
                "EASY",
                "APPLY",
                2,
            ]
        )
        ws.append(
            [
                "TRUE_FALSE",
                "Agile sprint retrospectives are held to continuously improve team delivery processes.",
                "تُعقد جلسات المراجعة في منهجية أجايل لتحسين جودة وكفاءة العمل بشكل مستمر.",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "true",
                "EASY",
                "UNDERSTAND",
                1,
            ]
        )
    else:
        ws.append(
            [
                "MCQ",
                "What is the derivative of x^2?",
                "ما هي مشتقة س²؟",
                "2x",
                "2س",
                "x",
                "س",
                "x^2",
                "س²",
                "2",
                "2",
                "A",
                "EASY",
                "APPLY",
                2,
            ]
        )
        ws.append(
            [
                "TRUE_FALSE",
                "Water boils at 100°C at standard atmospheric pressure.",
                "يغلي الماء عند 100 درجة مئوية تحت الضغط الجوي القياسي.",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "true",
                "EASY",
                "REMEMBER",
                1,
            ]
        )
    ws_info = wb.create_sheet(title="Instructions")
    if inst == "COLLEGE_UNIVERSITY":
        ws_info.append(["University Course Question Bank Import Template | قالب استيراد بنك أسئلة المقرر الجامعي"])
        ws_info.append(["Link imported questions to the target Program/Major, Course Code, and Semester in the import modal."])
        ws_info.append(["اختر التخصص / البرنامج والمقرر والفصل الدراسي عند رفع هذا الملف في نافذة الاستيراد."])
    elif inst == "TRAINING_INSTITUTE":
        ws_info.append(["Training Institute Assessment Bank Import Template | قالب استيراد بنك تقييمات المعهد"])
        ws_info.append(["Link imported questions to the target Training Program and Module in the import modal."])
    else:
        ws_info.append(["Question Bank Import Template | قالب استيراد بنك الأسئلة"])
        ws_info.append(["Link imported questions to the target Grade and Subject in the import modal."])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{tenant_slug}_question_bank_import_template.xlsx"'},
    )


@remote_exams_router.post("/question-bank/import-xlsx", status_code=status.HTTP_201_CREATED)
async def bulk_import_question_bank_xlsx(
    subject_id: str = Form(...),
    grade_id: str | None = Form(default=None),
    curriculum_unit_id: str | None = Form(default=None),
    campus_id: str | None = Form(default=None),
    file: UploadFile = File(...),
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cid = campus_id or current_user.campus_id
    if cid:
        assert_campus_access(current_user, cid)
    raw = await file.read()
    if not raw or len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="XLSX file must be between 1 byte and 10 MB.")
    try:
        wb = load_workbook(io.BytesIO(raw), data_only=True)
        ws = wb.active
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid XLSX file: {exc}") from exc

    rows_iter = list(ws.iter_rows(values_only=True))
    if len(rows_iter) < 2:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="XLSX workbook contains no data rows.")

    header = [str(c or "").strip().lower() for c in rows_iter[0]]
    col_idx = {h: idx for idx, h in enumerate(header)}

    def _cell(r: tuple[Any, ...], key: str) -> str:
        idx = col_idx.get(key)
        if idx is None or idx >= len(r) or r[idx] is None:
            return ""
        return str(r[idx]).strip()

    imported_ids: list[str] = []
    errors: list[dict[str, Any]] = []
    for row_no, r in enumerate(rows_iter[1:], start=2):
        pen = _cell(r, "prompt_en")
        par = _cell(r, "prompt_ar") or pen
        if not pen and not par:
            continue
        pen = pen or par
        qtype = (_cell(r, "question_type") or "MCQ").upper()
        if qtype not in QUESTION_TYPES:
            errors.append({"row": row_no, "error": f"Invalid question_type '{qtype}'"})
            continue
        diff = (_cell(r, "difficulty") or "MEDIUM").upper()
        if diff not in DIFFICULTY_LEVELS:
            diff = "MEDIUM"
        blooms = (_cell(r, "blooms_level") or "UNDERSTAND").upper()
        if blooms not in BLOOMS_LEVELS:
            blooms = "UNDERSTAND"
        try:
            marks = max(0.5, float(_cell(r, "default_marks") or "2"))
        except Exception:
            marks = 2.0

        options: list[dict[str, Any]] = []
        for k in ("a", "b", "c", "d"):
            oe = _cell(r, f"option_{k}_en")
            oa = _cell(r, f"option_{k}_ar") or oe
            if oe or oa:
                options.append({"key": k.upper(), "text_en": oe or oa, "text_ar": oa or oe})

        raw_corr = _cell(r, "correct_answer")
        if qtype == "MCQ":
            corr_json: dict[str, Any] = {"selected": (raw_corr or "A").upper()}
        elif qtype == "MULTI_SELECT":
            corr_json = {"selected": [x.strip().upper() for x in raw_corr.split(",") if x.strip()]}
        elif qtype == "TRUE_FALSE":
            corr_json = {"value": raw_corr.lower() in {"true", "1", "t", "yes", "صحيح"}}
        elif qtype == "FILL_BLANK":
            corr_json = {"blanks": [[x.strip() for x in raw_corr.split("|") if x.strip()]]}
        else:
            corr_json = {"model_answer_en": raw_corr, "model_answer_ar": raw_corr}

        qid = str(uuid.uuid4())
        await db.execute(
            text(
                """
                INSERT INTO exam_question_bank (
                    id, campus_id, subject_id, grade_id, curriculum_unit_id,
                    question_type, prompt_en, prompt_ar,
                    options_json, correct_answer_json, rubric_json,
                    difficulty, blooms_level, default_marks, created_by
                )
                VALUES (
                    CAST(:id AS uuid), CAST(:cid AS uuid), CAST(:subj AS uuid),
                    CAST(:gid AS uuid), CAST(:unit_id AS uuid),
                    :qtype, :pen, :par,
                    CAST(:opts AS jsonb), CAST(:corr AS jsonb), '[]'::jsonb,
                    :diff, :blooms, :marks, CAST(:uid AS uuid)
                )
                """
            ),
            {
                "id": qid,
                "cid": cid,
                "subj": subject_id,
                "gid": grade_id or None,
                "unit_id": curriculum_unit_id or None,
                "qtype": qtype,
                "pen": pen,
                "par": par,
                "opts": json.dumps(options, ensure_ascii=False),
                "corr": json.dumps(corr_json, ensure_ascii=False),
                "diff": diff,
                "blooms": blooms,
                "marks": Decimal(str(marks)),
                "uid": current_user.user_id,
            },
        )
        imported_ids.append(qid)

    await db.commit()
    return {
        "imported_count": len(imported_ids),
        "imported_ids": imported_ids,
        "error_count": len(errors),
        "errors": errors,
    }


# ------------------------------------------------------------------
# 2. Exam Templates (Manual / Bank Builder) & AI Multi-Exam Generator
# ------------------------------------------------------------------
async def _insert_template_with_questions(
    db: AsyncSession,
    *,
    campus_id: str | None,
    subject_id: str,
    grade_id: str | None,
    academic_year_id: str | None,
    academic_term_id: str | None,
    code: str,
    title_en: str,
    title_ar: str,
    instructions_en: str | None,
    instructions_ar: str | None,
    generation_mode: str,
    blueprint_json: dict[str, Any],
    version_code: str,
    parent_group_id: str | None,
    shuffle_questions: bool,
    shuffle_options: bool,
    duration_minutes: int,
    proctoring_config_json: dict[str, Any],
    grading_category_id: str | None,
    ai_meta_json: dict[str, Any],
    questions: list[dict[str, Any]],
    created_by: str,
) -> dict[str, Any]:
    tpl_id = str(uuid.uuid4())
    total_marks = round(sum(float(q.get("marks") or 1.0) for q in questions), 2)
    await db.execute(
        text(
            """
            INSERT INTO exam_templates (
                id, campus_id, subject_id, grade_id, academic_year_id, academic_term_id,
                code, title_en, title_ar, instructions_en, instructions_ar,
                generation_mode, blueprint_json, version_code, parent_group_id,
                shuffle_questions, shuffle_options, duration_minutes, total_marks,
                proctoring_config_json, grading_category_id, ai_meta_json, status, created_by
            )
            VALUES (
                CAST(:id AS uuid), CAST(:cid AS uuid), CAST(:subj AS uuid),
                CAST(:gid AS uuid), CAST(:ay AS uuid), CAST(:term AS uuid),
                :code, :ten, :tar, :ien, :iar,
                :gmode, CAST(:bp AS jsonb), :vcode, CAST(:pgid AS uuid),
                :sq, :so, :dur, :tm,
                CAST(:pcfg AS jsonb), CAST(:gcat AS uuid), CAST(:ameta AS jsonb),
                'PUBLISHED', CAST(:uid AS uuid)
            )
            """
        ),
        {
            "id": tpl_id,
            "cid": campus_id,
            "subj": subject_id,
            "gid": grade_id,
            "ay": academic_year_id,
            "term": academic_term_id,
            "code": code[:64],
            "ten": title_en[:240],
            "tar": title_ar[:240],
            "ien": instructions_en,
            "iar": instructions_ar,
            "gmode": generation_mode,
            "bp": json.dumps(blueprint_json, ensure_ascii=False),
            "vcode": version_code[:8],
            "pgid": parent_group_id,
            "sq": shuffle_questions,
            "so": shuffle_options,
            "dur": duration_minutes,
            "tm": Decimal(str(total_marks)),
            "pcfg": json.dumps(proctoring_config_json, ensure_ascii=False),
            "gcat": grading_category_id,
            "ameta": json.dumps(ai_meta_json, ensure_ascii=False),
            "uid": created_by,
        },
    )
    saved_qs: list[dict[str, Any]] = []
    for idx, q in enumerate(questions, start=1):
        tqid = str(uuid.uuid4())
        seq = int(q.get("sequence_order") or idx)
        marks = float(q.get("marks") or 1.0)
        await db.execute(
            text(
                """
                INSERT INTO exam_template_questions (
                    id, template_id, question_id, version_code, sequence_order, marks,
                    question_type, prompt_en, prompt_ar, options_json,
                    correct_answer_json, rubric_json, difficulty, blooms_level, media_attachment_id
                )
                VALUES (
                    CAST(:id AS uuid), CAST(:tid AS uuid), CAST(:qid AS uuid), :vcode, :seq, :marks,
                    :qtype, :pen, :par, CAST(:opts AS jsonb),
                    CAST(:corr AS jsonb), CAST(:rubric AS jsonb), :diff, :blooms, CAST(:mid AS uuid)
                )
                """
            ),
            {
                "id": tqid,
                "tid": tpl_id,
                "qid": q.get("question_id"),
                "vcode": version_code[:8],
                "seq": seq,
                "marks": Decimal(str(marks)),
                "qtype": q["question_type"],
                "pen": q["prompt_en"],
                "par": q["prompt_ar"],
                "opts": json.dumps(q.get("options_json") or [], ensure_ascii=False),
                "corr": json.dumps(q.get("correct_answer_json") or {}, ensure_ascii=False),
                "rubric": json.dumps(q.get("rubric_json") or [], ensure_ascii=False),
                "diff": q.get("difficulty") or "MEDIUM",
                "blooms": q.get("blooms_level") or "UNDERSTAND",
                "mid": q.get("media_attachment_id"),
            },
        )
        saved_qs.append({"id": tqid, "sequence_order": seq, **q})
    return {
        "id": tpl_id,
        "code": code,
        "version_code": version_code,
        "parent_group_id": parent_group_id,
        "title_en": title_en,
        "title_ar": title_ar,
        "generation_mode": generation_mode,
        "duration_minutes": duration_minutes,
        "total_marks": total_marks,
        "question_count": len(saved_qs),
        "questions": saved_qs,
    }


@remote_exams_router.get("/templates")
async def list_exam_templates(
    subject_id: str | None = None,
    grade_id: str | None = None,
    generation_mode: str | None = None,
    campus_id: str | None = None,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("(t.campus_id IS NULL OR t.campus_id = CAST(:cid AS uuid))")
        params["cid"] = str(eff_campus)
    elif allowed_campuses is not None and allowed_campuses:
        conds.append("(t.campus_id IS NULL OR t.campus_id = ANY(CAST(:acids AS uuid[])))")
        params["acids"] = [str(c) for c in allowed_campuses]
    if subject_id:
        conds.append("t.subject_id = CAST(:subj AS uuid)")
        params["subj"] = subject_id
    if grade_id:
        conds.append("t.grade_id = CAST(:gid AS uuid)")
        params["gid"] = grade_id
    if generation_mode:
        conds.append("t.generation_mode = :gm")
        params["gm"] = generation_mode.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT t.id::text AS id, t.campus_id::text AS campus_id,
                       t.subject_id::text AS subject_id,
                       sc.code AS subject_code, sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       t.grade_id::text AS grade_id,
                       pg.code AS grade_code, pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       t.code, t.title_en, t.title_ar, t.instructions_en, t.instructions_ar,
                       t.generation_mode, t.blueprint_json, t.version_code,
                       t.parent_group_id::text AS parent_group_id,
                       t.shuffle_questions, t.shuffle_options,
                       t.duration_minutes, t.total_marks::float AS total_marks,
                       t.proctoring_config_json,
                       t.grading_category_id::text AS grading_category_id,
                       t.ai_meta_json, t.status, t.created_at::text AS created_at,
                       (SELECT COUNT(*) FROM exam_template_questions q WHERE q.template_id = t.id)::int AS question_count
                FROM exam_templates t
                JOIN subjects_courses sc ON sc.id = t.subject_id
                LEFT JOIN programs_or_grades pg ON pg.id = t.grade_id
                WHERE {' AND '.join(conds)}
                ORDER BY t.created_at DESC, t.version_code ASC
                LIMIT 150
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@remote_exams_router.get("/templates/{template_id}")
async def get_exam_template_detail(
    template_id: str,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    tpl = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, t.campus_id::text AS campus_id,
                       t.subject_id::text AS subject_id,
                       sc.code AS subject_code, sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       t.grade_id::text AS grade_id,
                       pg.code AS grade_code, pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       t.academic_year_id::text AS academic_year_id,
                       t.academic_term_id::text AS academic_term_id,
                       t.code, t.title_en, t.title_ar, t.instructions_en, t.instructions_ar,
                       t.generation_mode, t.blueprint_json, t.version_code,
                       t.parent_group_id::text AS parent_group_id,
                       t.shuffle_questions, t.shuffle_options,
                       t.duration_minutes, t.total_marks::float AS total_marks,
                       t.proctoring_config_json,
                       t.grading_category_id::text AS grading_category_id,
                       t.ai_meta_json, t.status, t.created_at::text AS created_at
                FROM exam_templates t
                JOIN subjects_courses sc ON sc.id = t.subject_id
                LEFT JOIN programs_or_grades pg ON pg.id = t.grade_id
                WHERE t.id = CAST(:tid AS uuid)
                """
            ),
            {"tid": template_id},
        )
    ).mappings().first()
    if not tpl:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam template not found.")
    if tpl["campus_id"]:
        assert_campus_access(current_user, tpl["campus_id"])

    qs = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, template_id::text AS template_id,
                       question_id::text AS question_id, version_code, sequence_order,
                       marks::float AS marks, question_type, prompt_en, prompt_ar,
                       options_json, correct_answer_json, rubric_json,
                       difficulty, blooms_level, media_attachment_id::text AS media_attachment_id
                FROM exam_template_questions
                WHERE template_id = CAST(:tid AS uuid)
                ORDER BY sequence_order ASC, created_at ASC
                """
            ),
            {"tid": template_id},
        )
    ).mappings().all()
    return {**dict(tpl), "questions": [dict(q) for q in qs]}


@remote_exams_router.post("/templates", status_code=status.HTTP_201_CREATED)
async def create_exam_template_manual(
    payload: ExamTemplateCreate,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cid = payload.campus_id or current_user.campus_id
    if cid:
        assert_campus_access(current_user, cid)

    resolved_qs: list[dict[str, Any]] = []
    if payload.bank_question_ids:
        brows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS question_id, question_type, prompt_en, prompt_ar,
                           options_json, correct_answer_json, rubric_json,
                           difficulty, blooms_level, default_marks::float AS marks,
                           media_attachment_id::text AS media_attachment_id
                    FROM exam_question_bank
                    WHERE id = ANY(CAST(:ids AS uuid[]))
                    """
                ),
                {"ids": payload.bank_question_ids},
            )
        ).mappings().all()
        by_id = {r["question_id"]: dict(r) for r in brows}
        for qid in payload.bank_question_ids:
            if qid in by_id:
                resolved_qs.append(by_id[qid])

    for q_in in payload.questions:
        resolved_qs.append(q_in.model_dump())

    if not resolved_qs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Exam template must include at least one question from the Question Bank or custom builder.",
        )

    base_code = (
        payload.code.strip().upper()
        if payload.code and payload.code.strip()
        else f"TPL-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"
    )
    n_ver = max(1, min(4, int(payload.num_versions)))
    group_id = str(uuid.uuid4()) if n_ver > 1 else None
    ver_letters = ["A", "B", "C", "D"][:n_ver] if n_ver > 1 else [payload.version_code.strip().upper() or "A"]

    created_templates: list[dict[str, Any]] = []
    for v_idx, vc in enumerate(ver_letters):
        ver_qs = [dict(q) for q in resolved_qs]
        if v_idx > 0:
            # Deterministically shuffle questions & options for distinct versions B/C/D
            order_idx = deterministic_shuffle_ids(f"{base_code}-{vc}", str(v_idx), [str(i) for i in range(len(ver_qs))])
            ver_qs = [ver_qs[int(i)] for i in order_idx]
            for qi, qitem in enumerate(ver_qs):
                if qitem.get("question_type") in {"MCQ", "MULTI_SELECT"} and qitem.get("options_json"):
                    qitem["options_json"] = deterministic_shuffle_options(
                        f"{base_code}-{vc}", str(v_idx), str(qi), qitem["options_json"]
                    )
        for seq_i, qitem in enumerate(ver_qs, start=1):
            qitem["sequence_order"] = seq_i

        tpl_title_en = payload.title_en.strip() if n_ver == 1 else f"{payload.title_en.strip()} — Version {vc}"
        tpl_title_ar = payload.title_ar.strip() if n_ver == 1 else f"{payload.title_ar.strip()} — النموذج {vc}"
        tpl_code = base_code if n_ver == 1 else f"{base_code}-{vc}"
        created = await _insert_template_with_questions(
            db,
            campus_id=cid,
            subject_id=payload.subject_id,
            grade_id=payload.grade_id,
            academic_year_id=payload.academic_year_id,
            academic_term_id=payload.academic_term_id,
            code=tpl_code,
            title_en=tpl_title_en,
            title_ar=tpl_title_ar,
            instructions_en=payload.instructions_en,
            instructions_ar=payload.instructions_ar,
            generation_mode=payload.generation_mode,
            blueprint_json=payload.blueprint_json,
            version_code=vc,
            parent_group_id=group_id,
            shuffle_questions=payload.shuffle_questions,
            shuffle_options=payload.shuffle_options,
            duration_minutes=payload.duration_minutes,
            proctoring_config_json=payload.proctoring_config_json,
            grading_category_id=payload.grading_category_id,
            ai_meta_json={},
            questions=ver_qs,
            created_by=current_user.user_id,
        )
        created_templates.append(created)

    await db.commit()
    primary = created_templates[0]
    return {
        **primary,
        "versions": created_templates,
        "parent_group_id": group_id,
    }


@remote_exams_router.patch("/templates/{template_id}")
async def update_exam_template(
    template_id: str,
    payload: ExamTemplateUpdate,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, campus_id::text, version_code FROM exam_templates WHERE id = CAST(:tid AS uuid)"),
            {"tid": template_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam template not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"tid": template_id}
    if payload.title_en is not None:
        sets.append("title_en = :ten")
        params["ten"] = payload.title_en.strip()
    if payload.title_ar is not None:
        sets.append("title_ar = :tar")
        params["tar"] = payload.title_ar.strip()
    if payload.instructions_en is not None:
        sets.append("instructions_en = :ien")
        params["ien"] = payload.instructions_en
    if payload.instructions_ar is not None:
        sets.append("instructions_ar = :iar")
        params["iar"] = payload.instructions_ar
    if payload.shuffle_questions is not None:
        sets.append("shuffle_questions = :sq")
        params["sq"] = payload.shuffle_questions
    if payload.shuffle_options is not None:
        sets.append("shuffle_options = :so")
        params["so"] = payload.shuffle_options
    if payload.duration_minutes is not None:
        sets.append("duration_minutes = :dur")
        params["dur"] = payload.duration_minutes
    if payload.proctoring_config_json is not None:
        sets.append("proctoring_config_json = CAST(:pcfg AS jsonb)")
        params["pcfg"] = json.dumps(payload.proctoring_config_json, ensure_ascii=False)
    if payload.grading_category_id is not None:
        sets.append("grading_category_id = CAST(:gcat AS uuid)")
        params["gcat"] = payload.grading_category_id or None
    if payload.status is not None:
        sets.append("status = :st")
        params["st"] = payload.status

    if payload.questions is not None:
        await db.execute(
            text("DELETE FROM exam_template_questions WHERE template_id = CAST(:tid AS uuid)"),
            {"tid": template_id},
        )
        total_m = 0.0
        for idx, q_in in enumerate(payload.questions, start=1):
            total_m += float(q_in.marks)
            await db.execute(
                text(
                    """
                    INSERT INTO exam_template_questions (
                        id, template_id, question_id, version_code, sequence_order, marks,
                        question_type, prompt_en, prompt_ar, options_json,
                        correct_answer_json, rubric_json, difficulty, blooms_level, media_attachment_id
                    )
                    VALUES (
                        CAST(:id AS uuid), CAST(:tid AS uuid), CAST(:qid AS uuid), :vcode, :seq, :marks,
                        :qtype, :pen, :par, CAST(:opts AS jsonb),
                        CAST(:corr AS jsonb), CAST(:rubric AS jsonb), :diff, :blooms, CAST(:mid AS uuid)
                    )
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "tid": template_id,
                    "qid": q_in.question_id,
                    "vcode": existing["version_code"],
                    "seq": q_in.sequence_order or idx,
                    "marks": Decimal(str(q_in.marks)),
                    "qtype": q_in.question_type,
                    "pen": q_in.prompt_en.strip(),
                    "par": q_in.prompt_ar.strip(),
                    "opts": json.dumps(q_in.options_json, ensure_ascii=False),
                    "corr": json.dumps(q_in.correct_answer_json, ensure_ascii=False),
                    "rubric": json.dumps(q_in.rubric_json, ensure_ascii=False),
                    "diff": q_in.difficulty,
                    "blooms": q_in.blooms_level,
                    "mid": q_in.media_attachment_id,
                },
            )
        sets.append("total_marks = :tm")
        params["tm"] = Decimal(str(round(total_m, 2)))

    await db.execute(
        text(f"UPDATE exam_templates SET {', '.join(sets)} WHERE id = CAST(:tid AS uuid)"),
        params,
    )
    await db.commit()
    return await get_exam_template_detail(template_id, current_user=current_user, db=db)


@remote_exams_router.delete("/templates/{template_id}")
async def delete_exam_template(
    template_id: str,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, campus_id::text FROM exam_templates WHERE id = CAST(:tid AS uuid)"),
            {"tid": template_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam template not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])
    await db.execute(
        text("DELETE FROM exam_templates WHERE id = CAST(:tid AS uuid)"),
        {"tid": template_id},
    )
    await db.commit()
    return {"status": "deleted", "template_id": template_id}


@remote_exams_router.post("/extract-pdf-text")
async def extract_syllabus_pdf_text(
    file: UploadFile = File(...),
    _user: AuthenticatedUser = Depends(_require_exam_staff_write),
) -> dict[str, Any]:
    """Extracts plain text from an uploaded syllabus/chapter PDF to feed into AI exam generation."""
    raw = await file.read()
    if not raw or len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="PDF file must be between 1 byte and 20 MB.")
    try:
        extracted = extract_text_from_pdf_bytes(raw)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "filename": file.filename or "syllabus.pdf",
        "char_count": len(extracted),
        "extracted_text": extracted,
    }


@remote_exams_router.post("/generate-ai", status_code=status.HTTP_201_CREATED)
async def generate_ai_multi_version_exams(
    payload: GenerateAIExamRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """AI Multi-Exam Template Generator (Option 2 alongside manual/bank builder).

    Generates `num_versions` distinct exam templates (A/B/C...) via `ai/providers.py`
    with strict JSON schema validation, or gracefully falls back to the tenant's Question Bank +
    structured domain blueprints with a clear bilingual notice when no LLM key is configured.
    """
    cid = payload.campus_id or current_user.campus_id
    if cid:
        assert_campus_access(current_user, cid)

    subj = (
        await db.execute(
            text("SELECT id::text, code, name_en, name_ar FROM subjects_courses WHERE id = CAST(:sid AS uuid)"),
            {"sid": payload.subject_id},
        )
    ).mappings().first()
    if not subj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found.")

    grade_row = None
    if payload.grade_id:
        grade_row = (
            await db.execute(
                text("SELECT id::text, code, name_en, name_ar FROM programs_or_grades WHERE id = CAST(:gid AS uuid)"),
                {"gid": payload.grade_id},
            )
        ).mappings().first()

    # Resolve topics_or_unit_ids: UUIDs look up curriculum_units; free strings become custom topics
    topics: list[dict[str, str]] = []
    unit_uuids: list[str] = []
    for item in payload.topics_or_unit_ids:
        raw_item = str(item or "").strip()
        if not raw_item:
            continue
        try:
            uuid.UUID(raw_item)
            unit_uuids.append(raw_item)
        except Exception:
            topics.append({"title_en": raw_item, "title_ar": raw_item})

    if unit_uuids:
        urows = (
            await db.execute(
                text(
                    """
                    SELECT id::text, title_en, title_ar
                    FROM curriculum_units
                    WHERE id = ANY(CAST(:uids AS uuid[]))
                    """
                ),
                {"uids": unit_uuids},
            )
        ).mappings().all()
        for ur in urows:
            topics.append({"title_en": ur["title_en"], "title_ar": ur["title_ar"]})

    # Pull tenant Question Bank items for this subject/grade/units for high-quality fallback
    qb_conds = ["is_active = TRUE", "subject_id = CAST(:subj AS uuid)"]
    qb_params: dict[str, Any] = {"subj": payload.subject_id}
    if payload.grade_id:
        qb_conds.append("(grade_id IS NULL OR grade_id = CAST(:gid AS uuid))")
        qb_params["gid"] = payload.grade_id
    if unit_uuids:
        qb_conds.append("(curriculum_unit_id IS NULL OR curriculum_unit_id = ANY(CAST(:uids AS uuid[])))")
        qb_params["uids"] = unit_uuids

    bank_rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS question_id, question_type, prompt_en, prompt_ar,
                       options_json, correct_answer_json, rubric_json,
                       difficulty, blooms_level, default_marks::float AS default_marks
                FROM exam_question_bank
                WHERE {' AND '.join(qb_conds)}
                ORDER BY created_at DESC
                LIMIT 300
                """
            ),
            qb_params,
        )
    ).mappings().all()

    base_title_en = (payload.title_en or f"{subj['name_en']} Assessment").strip()
    base_title_ar = (payload.title_ar or f"اختبار مادة {subj['name_ar']}").strip()

    gen_res = await generate_multi_version_exam_templates(
        tenant_id=tenant.tenant_id,
        institution_sector=tenant.institution_sector,
        user_id=current_user.user_id,
        subject_en=subj["name_en"],
        subject_ar=subj["name_ar"],
        grade_en=grade_row["name_en"] if grade_row else "General",
        grade_ar=grade_row["name_ar"] if grade_row else "عام",
        title_en=base_title_en,
        title_ar=base_title_ar,
        topics=topics,
        syllabus_text=payload.syllabus_text,
        question_mix=[slot.model_dump() for slot in payload.question_mix],
        num_versions=payload.num_versions,
        language=payload.language,
        bank_questions=[dict(r) for r in bank_rows],
    )

    saved_templates: list[dict[str, Any]] = []
    group_id = str(uuid.uuid4())
    base_code = f"AI-{subj['code'][:12].upper()}-{uuid.uuid4().hex[:4].upper()}"
    blueprint_doc = {
        "topics": topics,
        "question_mix": [slot.model_dump() for slot in payload.question_mix],
        "num_versions": payload.num_versions,
        "language": payload.language,
        "has_syllabus_text": bool(payload.syllabus_text and payload.syllabus_text.strip()),
    }
    ai_meta = {
        "generation_source": gen_res.generation_source,
        "provider": gen_res.provider,
        "model": gen_res.model,
        "notice_en": gen_res.notice_en,
        "notice_ar": gen_res.notice_ar,
    }

    if payload.save_to_bank:
        for ver in gen_res.versions:
            for q in ver["questions"]:
                if q.get("question_id"):
                    continue
                new_qid = str(uuid.uuid4())
                await db.execute(
                    text(
                        """
                        INSERT INTO exam_question_bank (
                            id, campus_id, subject_id, grade_id, curriculum_unit_id,
                            question_type, prompt_en, prompt_ar,
                            options_json, correct_answer_json, rubric_json,
                            difficulty, blooms_level, default_marks, created_by
                        )
                        VALUES (
                            CAST(:id AS uuid), CAST(:cid AS uuid), CAST(:subj AS uuid),
                            CAST(:gid AS uuid), CAST(:unit_id AS uuid),
                            :qtype, :pen, :par,
                            CAST(:opts AS jsonb), CAST(:corr AS jsonb), CAST(:rubric AS jsonb),
                            :diff, :blooms, :marks, CAST(:uid AS uuid)
                        )
                        """
                    ),
                    {
                        "id": new_qid,
                        "cid": cid,
                        "subj": payload.subject_id,
                        "gid": payload.grade_id,
                        "unit_id": unit_uuids[0] if unit_uuids else None,
                        "qtype": q["question_type"],
                        "pen": q["prompt_en"],
                        "par": q["prompt_ar"],
                        "opts": json.dumps(q.get("options_json") or [], ensure_ascii=False),
                        "corr": json.dumps(q.get("correct_answer_json") or {}, ensure_ascii=False),
                        "rubric": json.dumps(q.get("rubric_json") or [], ensure_ascii=False),
                        "diff": q.get("difficulty") or "MEDIUM",
                        "blooms": q.get("blooms_level") or "UNDERSTAND",
                        "marks": Decimal(str(q.get("marks") or 2.0)),
                        "uid": current_user.user_id,
                    },
                )
                q["question_id"] = new_qid

    if payload.save_templates:
        for ver in gen_res.versions:
            vc = ver["version_code"]
            saved = await _insert_template_with_questions(
                db,
                campus_id=cid,
                subject_id=payload.subject_id,
                grade_id=payload.grade_id,
                academic_year_id=payload.academic_year_id,
                academic_term_id=payload.academic_term_id,
                code=f"{base_code}-{vc}",
                title_en=ver["title_en"],
                title_ar=ver["title_ar"],
                instructions_en=None,
                instructions_ar=None,
                generation_mode="AI_GENERATED",
                blueprint_json=blueprint_doc,
                version_code=vc,
                parent_group_id=group_id,
                shuffle_questions=payload.shuffle_questions,
                shuffle_options=payload.shuffle_options,
                duration_minutes=payload.duration_minutes,
                proctoring_config_json=payload.proctoring_config_json,
                grading_category_id=payload.grading_category_id,
                ai_meta_json=ai_meta,
                questions=ver["questions"],
                created_by=current_user.user_id,
            )
            saved_templates.append(saved)
        await db.commit()
    elif payload.save_to_bank:
        await db.commit()

    return {
        "parent_group_id": group_id,
        "generation_mode": "AI_GENERATED",
        "generation_source": gen_res.generation_source,
        "provider": gen_res.provider,
        "model": gen_res.model,
        "notice_en": gen_res.notice_en,
        "notice_ar": gen_res.notice_ar,
        "saved": payload.save_templates,
        "templates": saved_templates if payload.save_templates else gen_res.versions,
    }


@remote_exams_router.get("/templates/{template_id}/pdf")
async def export_exam_template_pdf(
    template_id: str,
    mode: Literal["student", "answer_key"] = Query(default="student"),
    lang: Literal["ar", "en"] = Query(default="ar"),
    download: bool = Query(default=False),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_exam_staff_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Streams a Tenant-Branded Student Exam Paper PDF or Teacher Answer Key + Rubric PDF."""
    detail = await get_exam_template_detail(template_id, current_user=current_user, db=db)
    rendered = await render_exam_template_pdf(
        db=db,
        tenant=tenant,
        template=detail,
        questions=detail["questions"],
        mode=mode,
        locale=lang,
        created_by=current_user.user_id,
    )
    disp = "attachment" if download else "inline"
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disp}; filename="{rendered.filename}"',
            "X-Document-SHA256": rendered.sha256_hash,
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


# ------------------------------------------------------------------
# 3. Session Detail, Patch & Publish Results
# ------------------------------------------------------------------
@remote_exams_router.get("/sessions/{session_id}")
async def get_remote_exam_session_detail(
    session_id: str,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.campus_id::text AS campus_id,
                       s.template_id::text AS template_id,
                       s.program_grade_id::text AS program_grade_id,
                       s.section_id::text AS section_id,
                       s.subject_id::text AS subject_id,
                       s.grading_category_id::text AS grading_category_id,
                       s.exam_code, s.grade_code, s.title_en, s.title_ar,
                       s.generation_mode, s.blueprint_json, s.version_code,
                       s.version_template_map_json, s.shuffle_questions, s.shuffle_options,
                       s.proctoring_config_json, s.accommodations_json,
                       s.results_published, s.results_published_at::text AS results_published_at,
                       s.late_entry_cutoff_at::text AS late_entry_cutoff_at,
                       s.duration_minutes, s.disconnect_grace_seconds, s.status,
                       s.window_start_at::text AS window_start_at,
                       s.window_end_at::text AS window_end_at,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar
                FROM remote_exam_sessions s
                LEFT JOIN subjects_courses sc ON sc.id = s.subject_id
                LEFT JOIN programs_or_grades pg ON pg.id = s.program_grade_id
                LEFT JOIN sections sec ON sec.id = s.section_id
                WHERE s.id = CAST(:sid AS uuid)
                """
            ),
            {"sid": session_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    if row["campus_id"]:
        assert_campus_access(current_user, row["campus_id"])
    return dict(row)


@remote_exams_router.patch("/sessions/{session_id}")
async def update_remote_exam_session(
    session_id: str,
    payload: SessionPatchRequest,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = (
        await db.execute(
            text("SELECT id::text, campus_id::text FROM remote_exam_sessions WHERE id = CAST(:sid AS uuid)"),
            {"sid": session_id},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])

    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"sid": session_id}
    if payload.status is not None:
        sets.append("status = :st")
        params["st"] = payload.status
    if payload.window_start_at is not None:
        sets.append("window_start_at = :ws")
        params["ws"] = payload.window_start_at
    if payload.window_end_at is not None:
        sets.append("window_end_at = :we")
        params["we"] = payload.window_end_at
    if payload.late_entry_cutoff_at is not None:
        sets.append("late_entry_cutoff_at = :lc")
        params["lc"] = payload.late_entry_cutoff_at
    if payload.duration_minutes is not None:
        sets.append("duration_minutes = :dur")
        params["dur"] = payload.duration_minutes
    if payload.proctoring_config_json is not None:
        sets.append("proctoring_config_json = CAST(:pcfg AS jsonb)")
        params["pcfg"] = json.dumps(payload.proctoring_config_json)
    if payload.accommodations_json is not None:
        sets.append("accommodations_json = CAST(:accomm AS jsonb)")
        params["accomm"] = json.dumps(payload.accommodations_json)
    if payload.grading_category_id is not None:
        sets.append("grading_category_id = CAST(:gcat AS uuid)")
        params["gcat"] = payload.grading_category_id or None
    if payload.results_published is not None:
        sets.append("results_published = :rpub")
        params["rpub"] = payload.results_published
        if payload.results_published:
            sets.append("results_published_at = NOW()")

    await db.execute(
        text(f"UPDATE remote_exam_sessions SET {', '.join(sets)} WHERE id = CAST(:sid AS uuid)"),
        params,
    )
    await db.commit()
    return await get_remote_exam_session_detail(session_id, current_user=current_user, db=db)


@remote_exams_router.post("/sessions/{session_id}/publish-results")
async def publish_exam_session_results(
    session_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = (
        await db.execute(
            text("SELECT id::text, campus_id::text, exam_code FROM remote_exam_sessions WHERE id = CAST(:sid AS uuid)"),
            {"sid": session_id},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])

    await db.execute(
        text(
            """
            UPDATE remote_exam_sessions
            SET results_published = TRUE,
                results_published_at = NOW(),
                status = CASE WHEN status IN ('OPEN', 'SCHEDULED', 'CLOSED') THEN 'PUBLISHED' ELSE status END,
                published_at = COALESCE(published_at, NOW()),
                updated_at = NOW()
            WHERE id = CAST(:sid AS uuid)
            """
        ),
        {"sid": session_id},
    )
    await _emit_exam_event(
        db,
        tenant_slug=tenant.slug,
        event_name="EXAM_RESULT_PUBLISHED",
        payload={"session_id": session_id, "exam_code": sess["exam_code"]},
    )
    await db.commit()
    return {"session_id": session_id, "results_published": True}


# ------------------------------------------------------------------
# 4. Student Portal Exams & Proctored Attempt Engine (Server-Authoritative)
# ------------------------------------------------------------------
@remote_exams_router.get("/portal/my-exams")
async def list_portal_student_exams(
    student_id: str | None = None,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    target_sid, is_parent = await _resolve_student_id_for_user(
        db, current_user, student_id, allow_parent=True
    )
    enr = (
        await db.execute(
            text(
                """
                SELECT campus_id::text AS campus_id, program_grade_id::text AS grade_id,
                       section_id::text AS section_id
                FROM student_enrollments
                WHERE student_id = CAST(:sid AS uuid)
                ORDER BY enrolled_at DESC
                LIMIT 1
                """
            ),
            {"sid": target_sid},
        )
    ).mappings().first()

    conds = ["s.status IN ('SCHEDULED', 'OPEN', 'CLOSED', 'PUBLISHED')"]
    params: dict[str, Any] = {"sid": target_sid}
    if enr:
        if enr["campus_id"]:
            conds.append("(s.campus_id IS NULL OR s.campus_id = CAST(:cid AS uuid))")
            params["cid"] = enr["campus_id"]
        if enr["grade_id"]:
            conds.append("(s.program_grade_id IS NULL OR s.program_grade_id = CAST(:gid AS uuid))")
            params["gid"] = enr["grade_id"]
        if enr["section_id"]:
            conds.append("(s.section_id IS NULL OR s.section_id = CAST(:sec_id AS uuid))")
            params["sec_id"] = enr["section_id"]

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS session_id, s.exam_code, s.title_en, s.title_ar,
                       s.duration_minutes, s.status AS session_status,
                       s.window_start_at::text AS window_start_at,
                       s.window_end_at::text AS window_end_at,
                       s.late_entry_cutoff_at::text AS late_entry_cutoff_at,
                       s.proctoring_config_json, s.results_published,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       a.id::text AS attempt_id, a.status AS attempt_status,
                       a.version_code AS attempt_version_code,
                       a.started_at::text AS attempt_started_at,
                       a.deadline_at::text AS attempt_deadline_at,
                       a.submitted_at::text AS attempt_submitted_at,
                       CASE WHEN s.results_published THEN a.total_score::float ELSE NULL END AS total_score,
                       CASE WHEN s.results_published THEN a.max_score::float ELSE NULL END AS max_score,
                       a.risk_score
                FROM remote_exam_sessions s
                LEFT JOIN subjects_courses sc ON sc.id = s.subject_id
                LEFT JOIN LATERAL (
                    SELECT * FROM exam_attempts
                    WHERE session_id = s.id AND student_id = CAST(:sid AS uuid)
                    ORDER BY attempt_no DESC
                    LIMIT 1
                ) a ON TRUE
                WHERE {' AND '.join(conds)}
                ORDER BY s.window_start_at DESC
                LIMIT 100
                """
            ),
            params,
        )
    ).mappings().all()
    return {
        "student_id": target_sid,
        "can_take_exams": not is_parent,
        "exams": [dict(r) for r in rows],
    }


async def _load_attempt_questions_sanitized(
    db: AsyncSession,
    *,
    template_id: str,
    question_order: list[str],
    option_order_map: dict[str, list[str]],
    attempt_id: str,
    include_answers_and_keys: bool = False,
) -> list[dict[str, Any]]:
    qrows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, sequence_order, marks::float AS marks,
                       question_type, prompt_en, prompt_ar, options_json,
                       correct_answer_json, rubric_json, difficulty, blooms_level,
                       media_attachment_id::text AS media_attachment_id
                FROM exam_template_questions
                WHERE template_id = CAST(:tid AS uuid)
                ORDER BY sequence_order ASC
                """
            ),
            {"tid": template_id},
        )
    ).mappings().all()

    ans_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS answer_id, template_question_id::text AS tqid,
                       answer_json, file_storage_path, original_filename, mime_type,
                       is_auto_graded, auto_score::float AS auto_score,
                       manual_score::float AS manual_score, final_score::float AS final_score,
                       grader_feedback, rubric_scores_json
                FROM exam_attempt_answers
                WHERE attempt_id = CAST(:aid AS uuid)
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().all()
    ans_by_q = {r["tqid"]: dict(r) for r in ans_rows}
    q_by_id = {r["id"]: dict(r) for r in qrows}

    ordered_ids = [qid for qid in question_order if qid in q_by_id]
    for q in qrows:
        if q["id"] not in ordered_ids:
            ordered_ids.append(q["id"])

    out: list[dict[str, Any]] = []
    for pos, qid in enumerate(ordered_ids, start=1):
        q = q_by_id[qid]
        opts = list(q.get("options_json") or [])
        if qid in option_order_map and opts:
            key_order = option_order_map[qid]
            by_k = {str(o.get("key") or ""): o for o in opts if isinstance(o, dict)}
            reordered = [by_k[k] for k in key_order if k in by_k]
            for o in opts:
                if isinstance(o, dict) and str(o.get("key") or "") not in key_order:
                    reordered.append(o)
            opts = reordered

        saved = ans_by_q.get(qid)
        item: dict[str, Any] = {
            "position": pos,
            "template_question_id": qid,
            "marks": q["marks"],
            "question_type": q["question_type"],
            "prompt_en": q["prompt_en"],
            "prompt_ar": q["prompt_ar"],
            "options_json": opts,
            "difficulty": q["difficulty"],
            "blooms_level": q["blooms_level"],
            "media_attachment_id": q["media_attachment_id"],
            "saved_answer": saved["answer_json"] if saved else None,
            "uploaded_filename": saved["original_filename"] if saved else None,
        }
        if include_answers_and_keys:
            item["correct_answer_json"] = q["correct_answer_json"]
            item["rubric_json"] = q["rubric_json"]
            item["final_score"] = saved["final_score"] if saved else 0.0
            item["auto_score"] = saved["auto_score"] if saved else None
            item["manual_score"] = saved["manual_score"] if saved else None
            item["grader_feedback"] = saved["grader_feedback"] if saved else None
            item["rubric_scores_json"] = saved["rubric_scores_json"] if saved else []
        out.append(item)
    return out


async def _auto_grade_and_finalize_attempt(
    db: AsyncSession,
    *,
    attempt_id: str,
    target_status: str,
) -> dict[str, Any]:
    """Server-side authoritative auto-grading of an exam attempt. Never trusts client scores."""
    att = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.template_id::text AS template_id,
                       a.status, a.max_score::float AS max_score
                FROM exam_attempts a
                WHERE a.id = CAST(:aid AS uuid)
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")

    qrows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, question_type, marks::float AS marks, correct_answer_json
                FROM exam_template_questions
                WHERE template_id = CAST(:tid AS uuid)
                """
            ),
            {"tid": att["template_id"]},
        )
    ).mappings().all()

    ans_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, template_question_id::text AS tqid,
                       answer_json, manual_score::float AS manual_score
                FROM exam_attempt_answers
                WHERE attempt_id = CAST(:aid AS uuid)
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().all()
    ans_by_q = {r["tqid"]: dict(r) for r in ans_rows}

    objective_total = 0.0
    manual_total = 0.0
    max_total = 0.0
    has_ungraded_subjective = False

    for q in qrows:
        qid = q["id"]
        qtype = str(q["question_type"]).upper()
        qmarks = float(q["marks"])
        max_total += qmarks
        ans = ans_by_q.get(qid)
        ans_payload = ans["answer_json"] if ans else {}

        is_auto, score = auto_grade_answer(
            question_type=qtype,
            correct_answer_json=q["correct_answer_json"],
            answer_json=ans_payload,
            max_marks=qmarks,
        )
        if is_auto:
            sc_val = float(score or 0.0)
            objective_total += sc_val
            await db.execute(
                text(
                    """
                    INSERT INTO exam_attempt_answers (
                        id, attempt_id, template_question_id, answer_json,
                        is_auto_graded, auto_score, final_score, max_marks
                    )
                    VALUES (
                        CAST(:id AS uuid), CAST(:aid AS uuid), CAST(:tqid AS uuid),
                        CAST(:ans AS jsonb), TRUE, :sc, :sc, :mm
                    )
                    ON CONFLICT (attempt_id, template_question_id) DO UPDATE SET
                        is_auto_graded = TRUE,
                        auto_score = EXCLUDED.auto_score,
                        final_score = EXCLUDED.final_score,
                        max_marks = EXCLUDED.max_marks,
                        updated_at = NOW()
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "aid": attempt_id,
                    "tqid": qid,
                    "ans": json.dumps(ans_payload, ensure_ascii=False),
                    "sc": Decimal(str(round(sc_val, 2))),
                    "mm": Decimal(str(round(qmarks, 2))),
                },
            )
        else:
            # Ensure a row exists in exam_attempt_answers so subjective items appear in Grading Queue
            if not ans:
                await db.execute(
                    text(
                        """
                        INSERT INTO exam_attempt_answers (
                            id, attempt_id, template_question_id, answer_json,
                            is_auto_graded, max_marks
                        )
                        VALUES (
                            CAST(:id AS uuid), CAST(:aid AS uuid), CAST(:tqid AS uuid),
                            '{}'::jsonb, FALSE, :mm
                        )
                        ON CONFLICT (attempt_id, template_question_id) DO NOTHING
                        """
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "aid": attempt_id,
                        "tqid": qid,
                        "mm": Decimal(str(round(qmarks, 2))),
                    },
                )
                has_ungraded_subjective = True
            elif ans["manual_score"] is not None:
                manual_total += float(ans["manual_score"])
            else:
                has_ungraded_subjective = True

    objective_total = round(objective_total, 2)
    manual_total = round(manual_total, 2)
    total_score = round(objective_total + manual_total, 2)
    max_total = round(max_total if max_total > 0 else float(att["max_score"] or 100.0), 2)

    final_status = target_status
    if att["status"] == "FLAGGED" and target_status != "AUTO_SUBMITTED":
        final_status = "FLAGGED"
    elif not has_ungraded_subjective and target_status == "SUBMITTED":
        final_status = "GRADED"

    await db.execute(
        text(
            """
            UPDATE exam_attempts
            SET submitted_at = COALESCE(submitted_at, NOW()),
                status = :st,
                objective_score = :obj,
                manual_score = :man,
                total_score = :tot,
                max_score = :max_s,
                last_activity_at = NOW(),
                updated_at = NOW()
            WHERE id = CAST(:aid AS uuid)
            """
        ),
        {
            "st": final_status,
            "obj": Decimal(str(objective_total)),
            "man": Decimal(str(manual_total)),
            "tot": Decimal(str(total_score)),
            "max_s": Decimal(str(max_total)),
            "aid": attempt_id,
        },
    )
    return {
        "attempt_id": attempt_id,
        "status": final_status,
        "objective_score": objective_total,
        "manual_score": manual_total,
        "total_score": total_score,
        "max_score": max_total,
        "pending_manual_grading": has_ungraded_subjective,
    }


@remote_exams_router.post("/sessions/{session_id}/attempts/start", status_code=status.HTTP_201_CREATED)
async def start_or_resume_proctored_attempt(
    session_id: str,
    request: Request,
    payload: StartAttemptV3Request | None = None,
    current_user: AuthenticatedUser = Depends(_require_exam_take),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    req_body = payload or StartAttemptV3Request()
    student_id, _ = await _resolve_student_id_for_user(
        db, current_user, req_body.student_id, allow_parent=False
    )

    sess = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, template_id::text AS template_id,
                       exam_code, title_en, title_ar, duration_minutes,
                       window_start_at, window_end_at, late_entry_cutoff_at,
                       version_code, version_template_map_json, shuffle_questions, shuffle_options,
                       shuffle_seed, proctoring_config_json, accommodations_json, status
                FROM remote_exam_sessions
                WHERE id = CAST(:sid AS uuid)
                """
            ),
            {"sid": session_id},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    if sess["status"] not in {"SCHEDULED", "OPEN"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam session is not open for starting.")

    # Check if student already has an attempt for this session
    existing_att = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, template_id::text AS template_id, version_code,
                       started_at, deadline_at, extra_minutes, status,
                       question_order_json, option_order_json, risk_score,
                       tab_switch_count, fullscreen_exit_count, copy_attempt_count, warning_count
                FROM exam_attempts
                WHERE session_id = CAST(:sid AS uuid) AND student_id = CAST(:stid AS uuid)
                ORDER BY attempt_no DESC
                LIMIT 1
                """
            ),
            {"sid": session_id, "stid": student_id},
        )
    ).mappings().first()

    now_utc = datetime.now(timezone.utc)
    if existing_att:
        if existing_att["status"] in {"SUBMITTED", "AUTO_SUBMITTED", "GRADED"}:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You have already submitted this exam.")
        dl = existing_att["deadline_at"]
        if dl.tzinfo is None:
            dl = dl.replace(tzinfo=timezone.utc)
        rem_sec = max(0, int((dl - now_utc).total_seconds()))
        questions = await _load_attempt_questions_sanitized(
            db,
            template_id=existing_att["template_id"],
            question_order=list(existing_att["question_order_json"] or []),
            option_order_map=dict(existing_att["option_order_json"] or {}),
            attempt_id=existing_att["id"],
            include_answers_and_keys=False,
        )
        return {
            "resumed": True,
            "attempt_id": existing_att["id"],
            "session_id": session_id,
            "template_id": existing_att["template_id"],
            "version_code": existing_att["version_code"],
            "status": existing_att["status"],
            "started_at": existing_att["started_at"].isoformat(),
            "deadline_at": dl.isoformat(),
            "remaining_seconds": rem_sec,
            "proctoring_config": sess["proctoring_config_json"] or {},
            "risk_score": existing_att["risk_score"],
            "questions": questions,
        }

    # Check late entry cutoff
    if sess["late_entry_cutoff_at"] is not None:
        cutoff = sess["late_entry_cutoff_at"]
        if cutoff.tzinfo is None:
            cutoff = cutoff.replace(tzinfo=timezone.utc)
        if now_utc > cutoff:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Late entry cutoff has passed for this exam session.",
            )

    # Assign version & template deterministically across version_template_map_json (A/B/C)
    vmap = dict(sess["version_template_map_json"] or {})
    chosen_version = str(sess["version_code"] or "A")
    chosen_tpl_id = sess["template_id"]
    if vmap:
        vkeys = sorted(vmap.keys())
        idx = int(hashlib.sha256(f"{session_id}|{student_id}".encode("utf-8")).hexdigest()[:8], 16) % len(vkeys)
        chosen_version = vkeys[idx]
        chosen_tpl_id = vmap[chosen_version]
    if not chosen_tpl_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Exam session has no linked exam template.",
        )

    qrows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, marks::float AS marks, question_type, options_json
                FROM exam_template_questions
                WHERE template_id = CAST(:tid AS uuid)
                ORDER BY sequence_order ASC
                """
            ),
            {"tid": chosen_tpl_id},
        )
    ).mappings().all()
    if not qrows:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Linked exam template has no questions.")

    q_ids = [r["id"] for r in qrows]
    if sess["shuffle_questions"]:
        q_ids = deterministic_shuffle_ids(sess["shuffle_seed"], student_id, q_ids)

    opt_order_map: dict[str, list[str]] = {}
    if sess["shuffle_options"]:
        for r in qrows:
            if r["question_type"] in {"MCQ", "MULTI_SELECT"} and isinstance(r["options_json"], list):
                shuffled_opts = deterministic_shuffle_options(
                    sess["shuffle_seed"], student_id, r["id"], r["options_json"]
                )
                opt_order_map[r["id"]] = [str(o.get("key") or "") for o in shuffled_opts if isinstance(o, dict)]

    # Individual student accommodation extra minutes
    accomm = dict(sess["accommodations_json"] or {})
    extra_min = 0
    if student_id in accomm:
        val = accomm[student_id]
        extra_min = int(val.get("extra_minutes", 0) if isinstance(val, dict) else val or 0)
    extra_min = max(0, min(300, extra_min))

    total_duration_min = int(sess["duration_minutes"]) + extra_min
    deadline_at = now_utc + timedelta(minutes=total_duration_min)
    max_score = round(sum(float(r["marks"]) for r in qrows), 2)
    client_ip = req_body.client_ip or (request.client.host if request.client else None)

    attempt_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO exam_attempts (
                id, session_id, template_id, student_id, campus_id,
                version_code, attempt_no, started_at, deadline_at, extra_minutes,
                status, question_order_json, option_order_json, max_score, client_ip
            )
            VALUES (
                CAST(:id AS uuid), CAST(:sid AS uuid), CAST(:tid AS uuid),
                CAST(:stid AS uuid), CAST(:cid AS uuid),
                :vcode, 1, :started, :deadline, :extra,
                'IN_PROGRESS', CAST(:qorder AS jsonb), CAST(:oorder AS jsonb),
                :max_s, :ip
            )
            """
        ),
        {
            "id": attempt_id,
            "sid": session_id,
            "tid": chosen_tpl_id,
            "stid": student_id,
            "cid": sess["campus_id"],
            "vcode": chosen_version[:8],
            "started": now_utc,
            "deadline": deadline_at,
            "extra": extra_min,
            "qorder": json.dumps(q_ids),
            "oorder": json.dumps(opt_order_map),
            "max_s": Decimal(str(max_score)),
            "ip": (client_ip or "")[:64] or None,
        },
    )
    await db.commit()

    questions = await _load_attempt_questions_sanitized(
        db,
        template_id=chosen_tpl_id,
        question_order=q_ids,
        option_order_map=opt_order_map,
        attempt_id=attempt_id,
        include_answers_and_keys=False,
    )
    return {
        "resumed": False,
        "attempt_id": attempt_id,
        "session_id": session_id,
        "template_id": chosen_tpl_id,
        "version_code": chosen_version,
        "status": "IN_PROGRESS",
        "started_at": now_utc.isoformat(),
        "deadline_at": deadline_at.isoformat(),
        "extra_minutes": extra_min,
        "remaining_seconds": int(total_duration_min * 60),
        "max_score": max_score,
        "proctoring_config": sess["proctoring_config_json"] or {},
        "risk_score": 0,
        "questions": questions,
    }


@remote_exams_router.get("/attempts/{attempt_id}")
async def get_attempt_state(
    attempt_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    att = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.session_id::text AS session_id,
                       a.template_id::text AS template_id, a.student_id::text AS student_id,
                       a.campus_id::text AS campus_id, a.version_code, a.started_at, a.deadline_at,
                       a.extra_minutes, a.submitted_at, a.status, a.question_order_json,
                       a.option_order_json, a.risk_score, a.tab_switch_count,
                       a.fullscreen_exit_count, a.copy_attempt_count, a.warning_count,
                       s.proctoring_config_json, s.title_en, s.title_ar
                FROM exam_attempts a
                JOIN remote_exam_sessions s ON s.id = a.session_id
                WHERE a.id = CAST(:aid AS uuid)
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")

    if not _is_staff_user(current_user):
        sid, _ = await _resolve_student_id_for_user(db, current_user, att["student_id"], allow_parent=False)
        if sid != att["student_id"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden attempt access.")
    elif att["campus_id"]:
        assert_campus_access(current_user, att["campus_id"])

    now_utc = datetime.now(timezone.utc)
    dl = att["deadline_at"]
    if dl.tzinfo is None:
        dl = dl.replace(tzinfo=timezone.utc)
    rem_sec = max(0, int((dl - now_utc).total_seconds()))

    warnings = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, payload_json, created_at::text AS created_at
                FROM exam_proctor_events
                WHERE attempt_id = CAST(:aid AS uuid) AND event_type = 'PROCTOR_WARNING'
                ORDER BY created_at DESC
                LIMIT 10
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().all()

    questions = await _load_attempt_questions_sanitized(
        db,
        template_id=att["template_id"],
        question_order=list(att["question_order_json"] or []),
        option_order_map=dict(att["option_order_json"] or {}),
        attempt_id=attempt_id,
        include_answers_and_keys=False,
    )
    return {
        "attempt_id": att["id"],
        "session_id": att["session_id"],
        "title_en": att["title_en"],
        "title_ar": att["title_ar"],
        "version_code": att["version_code"],
        "status": att["status"],
        "started_at": att["started_at"].isoformat(),
        "deadline_at": dl.isoformat(),
        "extra_minutes": att["extra_minutes"],
        "remaining_seconds": rem_sec,
        "risk_score": att["risk_score"],
        "warning_count": att["warning_count"],
        "warnings": [dict(w) for w in warnings],
        "proctoring_config": att["proctoring_config_json"] or {},
        "questions": questions,
    }


@remote_exams_router.post("/attempts/{attempt_id}/save-answer")
async def save_student_exam_answer(
    attempt_id: str,
    payload: SaveAnswerRequest,
    current_user: AuthenticatedUser = Depends(_require_exam_take),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    att = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.template_id::text AS template_id,
                       a.student_id::text AS student_id, a.deadline_at, a.status,
                       s.disconnect_grace_seconds
                FROM exam_attempts a
                JOIN remote_exam_sessions s ON s.id = a.session_id
                WHERE a.id = CAST(:aid AS uuid)
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")
    if not _is_staff_user(current_user):
        sid, _ = await _resolve_student_id_for_user(db, current_user, att["student_id"], allow_parent=False)
        if sid != att["student_id"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden attempt access.")
    if att["status"] not in {"IN_PROGRESS", "FLAGGED"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt is already submitted.")

    now_utc = datetime.now(timezone.utc)
    dl = att["deadline_at"]
    if dl.tzinfo is None:
        dl = dl.replace(tzinfo=timezone.utc)
    grace_dl = dl + timedelta(seconds=int(att["disconnect_grace_seconds"] or 180))
    if now_utc > grace_dl:
        res = await _auto_grade_and_finalize_attempt(db, attempt_id=attempt_id, target_status="AUTO_SUBMITTED")
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "TIMER_EXPIRED_AUTO_SUBMITTED", **res},
        )

    q_row = (
        await db.execute(
            text(
                """
                SELECT id::text, marks::float AS marks
                FROM exam_template_questions
                WHERE id = CAST(:tqid AS uuid) AND template_id = CAST(:tid AS uuid)
                """
            ),
            {"tqid": payload.template_question_id, "tid": att["template_id"]},
        )
    ).mappings().first()
    if not q_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question does not belong to this exam attempt.")

    await db.execute(
        text(
            """
            INSERT INTO exam_attempt_answers (
                id, attempt_id, template_question_id, answer_json, max_marks, answered_at, updated_at
            )
            VALUES (
                CAST(:id AS uuid), CAST(:aid AS uuid), CAST(:tqid AS uuid),
                CAST(:ans AS jsonb), :mm, NOW(), NOW()
            )
            ON CONFLICT (attempt_id, template_question_id) DO UPDATE SET
                answer_json = EXCLUDED.answer_json,
                answered_at = NOW(),
                updated_at = NOW()
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "aid": attempt_id,
            "tqid": payload.template_question_id,
            "ans": json.dumps(payload.answer_json, ensure_ascii=False),
            "mm": Decimal(str(q_row["marks"])),
        },
    )
    await db.execute(
        text("UPDATE exam_attempts SET last_activity_at = NOW(), updated_at = NOW() WHERE id = CAST(:aid AS uuid)"),
        {"aid": attempt_id},
    )
    await db.commit()
    return {
        "saved": True,
        "attempt_id": attempt_id,
        "template_question_id": payload.template_question_id,
        "remaining_seconds": max(0, int((dl - now_utc).total_seconds())),
        "saved_at": now_utc.isoformat(),
    }


@remote_exams_router.post("/attempts/{attempt_id}/upload-answer-file")
async def upload_exam_answer_file(
    attempt_id: str,
    template_question_id: str = Form(...),
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_exam_take),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    att = (
        await db.execute(
            text(
                """
                SELECT id::text, template_id::text, student_id::text, status
                FROM exam_attempts WHERE id = CAST(:aid AS uuid)
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")
    if not _is_staff_user(current_user):
        sid, _ = await _resolve_student_id_for_user(db, current_user, att["student_id"], allow_parent=False)
        if sid != att["student_id"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden attempt access.")
    if att["status"] not in {"IN_PROGRESS", "FLAGGED"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt is already submitted.")

    q_row = (
        await db.execute(
            text(
                "SELECT id::text, marks::float AS marks FROM exam_template_questions WHERE id = CAST(:tqid AS uuid) AND template_id = CAST(:tid AS uuid)"
            ),
            {"tqid": template_question_id, "tid": att["template_id"]},
        )
    ).mappings().first()
    if not q_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")

    raw = await file.read()
    try:
        storage_path, safe_name = save_exam_answer_file(
            tenant_slug=tenant.slug,
            attempt_id=attempt_id,
            original_filename=file.filename or "answer.pdf",
            raw_bytes=raw,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    ans_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO exam_attempt_answers (
                id, attempt_id, template_question_id, answer_json,
                file_storage_path, original_filename, mime_type, max_marks, answered_at, updated_at
            )
            VALUES (
                CAST(:id AS uuid), CAST(:aid AS uuid), CAST(:tqid AS uuid),
                CAST(:ans AS jsonb), :spath, :fname, :mime, :mm, NOW(), NOW()
            )
            ON CONFLICT (attempt_id, template_question_id) DO UPDATE SET
                answer_json = EXCLUDED.answer_json,
                file_storage_path = EXCLUDED.file_storage_path,
                original_filename = EXCLUDED.original_filename,
                mime_type = EXCLUDED.mime_type,
                answered_at = NOW(),
                updated_at = NOW()
            """
        ),
        {
            "id": ans_id,
            "aid": attempt_id,
            "tqid": template_question_id,
            "ans": json.dumps({"uploaded_file": safe_name}),
            "spath": storage_path,
            "fname": safe_name,
            "mime": file.content_type or "application/octet-stream",
            "mm": Decimal(str(q_row["marks"])),
        },
    )
    await db.commit()
    return {"uploaded": True, "filename": safe_name, "storage_path": storage_path}


@remote_exams_router.post("/attempts/{attempt_id}/log-proctor-event", status_code=status.HTTP_201_CREATED)
async def log_proctor_telemetry_event(
    attempt_id: str,
    payload: LogProctorEventRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_exam_take),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    att = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.session_id::text AS session_id,
                       a.student_id::text AS student_id, a.risk_score,
                       a.tab_switch_count, a.fullscreen_exit_count, a.copy_attempt_count,
                       a.status, s.proctoring_config_json
                FROM exam_attempts a
                JOIN remote_exam_sessions s ON s.id = a.session_id
                WHERE a.id = CAST(:aid AS uuid)
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")
    if not _is_staff_user(current_user):
        sid, _ = await _resolve_student_id_for_user(db, current_user, att["student_id"], allow_parent=False)
        if sid != att["student_id"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden attempt access.")

    pcfg = dict(att["proctoring_config_json"] or {})
    max_tabs = int(pcfg.get("max_tab_switches", 3))
    risk_eval = evaluate_proctor_event_risk(
        event_type=payload.event_type,
        severity_override=payload.severity,
        current_risk_score=int(att["risk_score"] or 0),
        current_tab_switches=int(att["tab_switch_count"] or 0),
        max_tab_switches=max_tabs,
    )

    snapshot_path: str | None = None
    if payload.webcam_snapshot_b64:
        try:
            snapshot_path = save_proctor_snapshot(
                tenant_slug=tenant.slug,
                attempt_id=attempt_id,
                snapshot_b64=payload.webcam_snapshot_b64,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    ev_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO exam_proctor_events (
                id, attempt_id, session_id, student_id, event_type,
                severity, risk_delta, snapshot_path, payload_json, actor_user_id
            )
            VALUES (
                CAST(:id AS uuid), CAST(:aid AS uuid), CAST(:sid AS uuid),
                CAST(:stid AS uuid), :ev, :sev, :rdelta, :spath,
                CAST(:pjson AS jsonb), CAST(:uid AS uuid)
            )
            """
        ),
        {
            "id": ev_id,
            "aid": attempt_id,
            "sid": att["session_id"],
            "stid": att["student_id"],
            "ev": risk_eval["event_type"],
            "sev": risk_eval["severity"],
            "rdelta": risk_eval["risk_delta"],
            "spath": snapshot_path,
            "pjson": json.dumps(payload.payload_json, ensure_ascii=False),
            "uid": current_user.user_id,
        },
    )

    next_fs = int(att["fullscreen_exit_count"] or 0) + (1 if risk_eval["event_type"] == "FULLSCREEN_EXIT" else 0)
    next_cp = int(att["copy_attempt_count"] or 0) + (1 if risk_eval["event_type"] == "COPY_ATTEMPT" else 0)
    next_status = "FLAGGED" if (risk_eval["should_flag"] and att["status"] == "IN_PROGRESS") else att["status"]

    await db.execute(
        text(
            """
            UPDATE exam_attempts
            SET risk_score = :rscore,
                tab_switch_count = :tabs,
                fullscreen_exit_count = :fs,
                copy_attempt_count = :cp,
                status = :st,
                last_activity_at = NOW(),
                updated_at = NOW()
            WHERE id = CAST(:aid AS uuid)
            """
        ),
        {
            "rscore": risk_eval["next_risk_score"],
            "tabs": risk_eval["next_tab_switches"],
            "fs": next_fs,
            "cp": next_cp,
            "st": next_status,
            "aid": attempt_id,
        },
    )
    if risk_eval["should_flag"]:
        await _emit_exam_event(
            db,
            tenant_slug=tenant.slug,
            event_name="EXAM_FLAGGED",
            payload={
                "attempt_id": attempt_id,
                "event_type": risk_eval["event_type"],
                "risk_score": risk_eval["next_risk_score"],
                "tab_switch_count": risk_eval["next_tab_switches"],
            },
        )
    await db.commit()
    return {
        "event_id": ev_id,
        "attempt_id": attempt_id,
        "event_type": risk_eval["event_type"],
        "severity": risk_eval["severity"],
        "risk_score": risk_eval["next_risk_score"],
        "tab_switch_count": risk_eval["next_tab_switches"],
        "fullscreen_exit_count": next_fs,
        "copy_attempt_count": next_cp,
        "flagged": next_status == "FLAGGED",
        "snapshot_path": snapshot_path,
    }


@remote_exams_router.post("/attempts/{attempt_id}/submit")
async def submit_proctored_attempt(
    attempt_id: str,
    payload: SubmitAttemptV3Request | None = None,
    current_user: AuthenticatedUser = Depends(_require_exam_take),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Submits an exam attempt, enforcing server-side timer and immediate server-side objective auto-grading.
    NEVER trusts any client-supplied score!
    """
    att = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.template_id::text AS template_id,
                       a.student_id::text AS student_id, a.deadline_at, a.status,
                       s.disconnect_grace_seconds
                FROM exam_attempts a
                JOIN remote_exam_sessions s ON s.id = a.session_id
                WHERE a.id = CAST(:aid AS uuid)
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")
    if not _is_staff_user(current_user):
        sid, _ = await _resolve_student_id_for_user(db, current_user, att["student_id"], allow_parent=False)
        if sid != att["student_id"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden attempt access.")
    if att["status"] in {"SUBMITTED", "AUTO_SUBMITTED", "GRADED"}:
        # Idempotent return of server-computed scores
        existing = (
            await db.execute(
                text(
                    """
                    SELECT status, objective_score::float AS objective_score,
                           manual_score::float AS manual_score, total_score::float AS total_score,
                           max_score::float AS max_score
                    FROM exam_attempts WHERE id = CAST(:aid AS uuid)
                    """
                ),
                {"aid": attempt_id},
            )
        ).mappings().one()
        return {"attempt_id": attempt_id, "already_submitted": True, **dict(existing)}

    # Optionally flush final unsaved answers sent with submit call (still graded strictly server-side)
    if payload and payload.answers:
        for tqid, ans_obj in payload.answers.items():
            q_exists = (
                await db.execute(
                    text(
                        "SELECT marks::float FROM exam_template_questions WHERE id = CAST(:tqid AS uuid) AND template_id = CAST(:tid AS uuid)"
                    ),
                    {"tqid": tqid, "tid": att["template_id"]},
                )
            ).scalar_one_or_none()
            if q_exists is not None:
                await db.execute(
                    text(
                        """
                        INSERT INTO exam_attempt_answers (
                            id, attempt_id, template_question_id, answer_json, max_marks, answered_at, updated_at
                        )
                        VALUES (
                            CAST(:id AS uuid), CAST(:aid AS uuid), CAST(:tqid AS uuid),
                            CAST(:ans AS jsonb), :mm, NOW(), NOW()
                        )
                        ON CONFLICT (attempt_id, template_question_id) DO UPDATE SET
                            answer_json = EXCLUDED.answer_json,
                            updated_at = NOW()
                        """
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "aid": attempt_id,
                        "tqid": tqid,
                        "ans": json.dumps(ans_obj, ensure_ascii=False),
                        "mm": Decimal(str(q_exists)),
                    },
                )

    now_utc = datetime.now(timezone.utc)
    dl = att["deadline_at"]
    if dl.tzinfo is None:
        dl = dl.replace(tzinfo=timezone.utc)
    grace_dl = dl + timedelta(seconds=int(att["disconnect_grace_seconds"] or 180))
    target_status = "AUTO_SUBMITTED" if now_utc > grace_dl else "SUBMITTED"

    result = await _auto_grade_and_finalize_attempt(db, attempt_id=attempt_id, target_status=target_status)
    await db.commit()
    return result


@remote_exams_router.get("/attempts/{attempt_id}/result")
async def get_attempt_published_result(
    attempt_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    att = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.session_id::text AS session_id,
                       a.template_id::text AS template_id, a.student_id::text AS student_id,
                       a.campus_id::text AS campus_id, a.version_code,
                       a.started_at::text AS started_at, a.submitted_at::text AS submitted_at,
                       a.status, a.question_order_json, a.option_order_json,
                       a.objective_score::float AS objective_score,
                       a.manual_score::float AS manual_score,
                       a.total_score::float AS total_score,
                       a.max_score::float AS max_score,
                       a.risk_score,
                       s.title_en, s.title_ar, s.exam_code, s.results_published
                FROM exam_attempts a
                JOIN remote_exam_sessions s ON s.id = a.session_id
                WHERE a.id = CAST(:aid AS uuid)
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")

    is_staff = _is_staff_user(current_user)
    if not is_staff:
        sid, _ = await _resolve_student_id_for_user(db, current_user, att["student_id"], allow_parent=True)
        if sid != att["student_id"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden result access.")
        if not att["results_published"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Exam results have not been published by the teacher yet.",
            )
    elif att["campus_id"]:
        assert_campus_access(current_user, att["campus_id"])

    questions = await _load_attempt_questions_sanitized(
        db,
        template_id=att["template_id"],
        question_order=list(att["question_order_json"] or []),
        option_order_map=dict(att["option_order_json"] or {}),
        attempt_id=attempt_id,
        include_answers_and_keys=True,
    )
    pct = round((att["total_score"] / att["max_score"]) * 100.0, 2) if att["max_score"] > 0 else 0.0
    return {
        "attempt_id": att["id"],
        "session_id": att["session_id"],
        "exam_code": att["exam_code"],
        "title_en": att["title_en"],
        "title_ar": att["title_ar"],
        "version_code": att["version_code"],
        "status": att["status"],
        "started_at": att["started_at"],
        "submitted_at": att["submitted_at"],
        "objective_score": att["objective_score"],
        "manual_score": att["manual_score"],
        "total_score": att["total_score"],
        "max_score": att["max_score"],
        "percentage": pct,
        "risk_score": att["risk_score"],
        "results_published": att["results_published"],
        "questions": questions,
    }


# ------------------------------------------------------------------
# 5. Live Proctor Command Center (Monitor, Warn, Extend Time, Force-Submit)
# ------------------------------------------------------------------
@remote_exams_router.get("/sessions/{session_id}/monitor")
async def get_live_proctor_monitor(
    session_id: str,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.campus_id::text AS campus_id,
                       s.exam_code, s.title_en, s.title_ar, s.status,
                       s.duration_minutes, s.proctoring_config_json,
                       s.results_published, s.section_id::text AS section_id,
                       s.template_id::text AS template_id
                FROM remote_exam_sessions s
                WHERE s.id = CAST(:sid AS uuid)
                """
            ),
            {"sid": session_id},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])

    att_rows = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS attempt_id, a.student_id::text AS student_id,
                       st.admission_no, st.full_name_en, st.full_name_ar,
                       a.version_code, a.status, a.started_at, a.deadline_at,
                       a.extra_minutes, a.submitted_at, a.last_activity_at,
                       a.objective_score::float AS objective_score,
                       a.manual_score::float AS manual_score,
                       a.total_score::float AS total_score,
                       a.max_score::float AS max_score,
                       a.risk_score, a.tab_switch_count, a.fullscreen_exit_count,
                       a.copy_attempt_count, a.warning_count, a.client_ip,
                       a.gradebook_synced_at::text AS gradebook_synced_at,
                       (SELECT COUNT(*) FROM exam_attempt_answers aa
                        WHERE aa.attempt_id = a.id AND aa.answer_json <> '{}'::jsonb)::int AS answered_count,
                       (SELECT COUNT(*) FROM exam_template_questions tq
                        WHERE tq.template_id = a.template_id)::int AS total_questions
                FROM exam_attempts a
                JOIN students st ON st.id = a.student_id
                WHERE a.session_id = CAST(:sid AS uuid)
                ORDER BY a.risk_score DESC, a.started_at ASC
                """
            ),
            {"sid": session_id},
        )
    ).mappings().all()

    ev_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, attempt_id::text AS attempt_id,
                       event_type, severity, risk_delta, snapshot_path,
                       payload_json, created_at::text AS created_at
                FROM exam_proctor_events
                WHERE session_id = CAST(:sid AS uuid)
                ORDER BY created_at DESC
                LIMIT 200
                """
            ),
            {"sid": session_id},
        )
    ).mappings().all()
    events_by_att: dict[str, list[dict[str, Any]]] = {}
    for ev in ev_rows:
        d = dict(ev)
        if d.get("snapshot_path"):
            d["snapshot_url"] = f"/api/v1/remote-exams/proctoring/snapshots/{d['id']}"
        events_by_att.setdefault(d["attempt_id"], []).append(d)

    now_utc = datetime.now(timezone.utc)
    students_live: list[dict[str, Any]] = []
    counts = {"in_progress": 0, "flagged": 0, "submitted": 0, "graded": 0, "high_risk": 0}
    for r in att_rows:
        started = r["started_at"]
        dl = r["deadline_at"]
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if dl.tzinfo is None:
            dl = dl.replace(tzinfo=timezone.utc)
        end_ref = r["submitted_at"] or now_utc
        if end_ref.tzinfo is None:
            end_ref = end_ref.replace(tzinfo=timezone.utc)
        elapsed_sec = max(0, int((end_ref - started).total_seconds()))
        rem_sec = 0 if r["submitted_at"] else max(0, int((dl - now_utc).total_seconds()))

        st = r["status"]
        if st == "IN_PROGRESS":
            counts["in_progress"] += 1
        elif st == "FLAGGED":
            counts["flagged"] += 1
        elif st in {"SUBMITTED", "AUTO_SUBMITTED"}:
            counts["submitted"] += 1
        elif st == "GRADED":
            counts["graded"] += 1
        if int(r["risk_score"] or 0) >= 50:
            counts["high_risk"] += 1

        students_live.append(
            {
                "attempt_id": r["attempt_id"],
                "student_id": r["student_id"],
                "admission_no": r["admission_no"],
                "full_name_en": r["full_name_en"],
                "full_name_ar": r["full_name_ar"],
                "version_code": r["version_code"],
                "status": st,
                "started_at": started.isoformat(),
                "deadline_at": dl.isoformat(),
                "extra_minutes": r["extra_minutes"],
                "elapsed_seconds": elapsed_sec,
                "remaining_seconds": rem_sec,
                "answered_count": r["answered_count"],
                "total_questions": r["total_questions"],
                "objective_score": r["objective_score"],
                "manual_score": r["manual_score"],
                "total_score": r["total_score"],
                "max_score": r["max_score"],
                "risk_score": r["risk_score"],
                "tab_switch_count": r["tab_switch_count"],
                "fullscreen_exit_count": r["fullscreen_exit_count"],
                "copy_attempt_count": r["copy_attempt_count"],
                "warning_count": r["warning_count"],
                "client_ip": r["client_ip"],
                "gradebook_synced_at": r["gradebook_synced_at"],
                "recent_events": events_by_att.get(r["attempt_id"], [])[:15],
            }
        )

    return {
        "session": dict(sess),
        "summary": {"total_attempts": len(students_live), **counts},
        "students": students_live,
        "server_time_utc": now_utc.isoformat(),
    }


@remote_exams_router.post("/attempts/{attempt_id}/warn")
async def proctor_warn_student_attempt(
    attempt_id: str,
    payload: ProctorWarnRequest,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    att = (
        await db.execute(
            text("SELECT id::text, session_id::text, student_id::text, campus_id::text, risk_score FROM exam_attempts WHERE id = CAST(:aid AS uuid)"),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")
    if att["campus_id"]:
        assert_campus_access(current_user, att["campus_id"])

    ev_id = str(uuid.uuid4())
    next_risk = min(100, int(att["risk_score"] or 0) + 10)
    await db.execute(
        text(
            """
            INSERT INTO exam_proctor_events (
                id, attempt_id, session_id, student_id, event_type, severity,
                risk_delta, payload_json, actor_user_id
            )
            VALUES (
                CAST(:id AS uuid), CAST(:aid AS uuid), CAST(:sid AS uuid),
                CAST(:stid AS uuid), 'PROCTOR_WARNING', 'MEDIUM', 10,
                CAST(:pjson AS jsonb), CAST(:uid AS uuid)
            )
            """
        ),
        {
            "id": ev_id,
            "aid": attempt_id,
            "sid": att["session_id"],
            "stid": att["student_id"],
            "pjson": json.dumps(
                {
                    "message_en": payload.message_en.strip(),
                    "message_ar": (payload.message_ar or payload.message_en).strip(),
                    "proctor_name": current_user.full_name_en,
                },
                ensure_ascii=False,
            ),
            "uid": current_user.user_id,
        },
    )
    await db.execute(
        text(
            """
            UPDATE exam_attempts
            SET warning_count = warning_count + 1,
                risk_score = :rscore,
                updated_at = NOW()
            WHERE id = CAST(:aid AS uuid)
            """
        ),
        {"rscore": next_risk, "aid": attempt_id},
    )
    await db.commit()
    return {"warned": True, "event_id": ev_id, "attempt_id": attempt_id, "risk_score": next_risk}


@remote_exams_router.post("/attempts/{attempt_id}/extend-time")
async def proctor_extend_attempt_time(
    attempt_id: str,
    payload: ProctorExtendTimeRequest,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    att = (
        await db.execute(
            text("SELECT id::text, campus_id::text, deadline_at, extra_minutes, status FROM exam_attempts WHERE id = CAST(:aid AS uuid)"),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")
    if att["campus_id"]:
        assert_campus_access(current_user, att["campus_id"])
    if att["status"] not in {"IN_PROGRESS", "FLAGGED"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot extend time on a submitted attempt.")

    dl = att["deadline_at"]
    if dl.tzinfo is None:
        dl = dl.replace(tzinfo=timezone.utc)
    new_dl = dl + timedelta(minutes=payload.extra_minutes)
    new_extra = min(300, int(att["extra_minutes"] or 0) + payload.extra_minutes)
    await db.execute(
        text(
            """
            UPDATE exam_attempts
            SET deadline_at = :ndl,
                extra_minutes = :extra,
                updated_at = NOW()
            WHERE id = CAST(:aid AS uuid)
            """
        ),
        {"ndl": new_dl, "extra": new_extra, "aid": attempt_id},
    )
    await db.commit()
    return {
        "attempt_id": attempt_id,
        "extra_minutes": new_extra,
        "new_deadline_at": new_dl.isoformat(),
    }


@remote_exams_router.post("/attempts/{attempt_id}/force-submit")
async def proctor_force_submit_attempt(
    attempt_id: str,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    att = (
        await db.execute(
            text("SELECT id::text, campus_id::text FROM exam_attempts WHERE id = CAST(:aid AS uuid)"),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")
    if att["campus_id"]:
        assert_campus_access(current_user, att["campus_id"])
    res = await _auto_grade_and_finalize_attempt(db, attempt_id=attempt_id, target_status="AUTO_SUBMITTED")
    await db.commit()
    return {"force_submitted": True, **res}


@remote_exams_router.get("/proctoring/snapshots/{event_id}")
async def stream_proctoring_snapshot(
    event_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_exam_staff_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> FileResponse:
    row = (
        await db.execute(
            text(
                """
                SELECT e.snapshot_path, a.campus_id::text AS campus_id
                FROM exam_proctor_events e
                JOIN exam_attempts a ON a.id = e.attempt_id
                WHERE e.id = CAST(:eid AS uuid)
                """
            ),
            {"eid": event_id},
        )
    ).mappings().first()
    if not row or not row["snapshot_path"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot not found.")
    if row["campus_id"]:
        assert_campus_access(current_user, row["campus_id"])
    disk_path = resolve_tenant_media_disk_path(
        row["snapshot_path"], tenant_slug=tenant.slug, subdir="proctoring"
    )
    if disk_path is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Snapshot outside tenant media boundary.")
    return FileResponse(path=str(disk_path))


# ------------------------------------------------------------------
# 6. Teacher Grading Queue (Essay / Short Answer / File Upload)
# ------------------------------------------------------------------
@remote_exams_router.get("/grading-queue")
async def get_exam_grading_queue(
    session_id: str | None = None,
    only_pending: bool = True,
    campus_id: str | None = None,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, campus_id)
    conds = [
        "tq.question_type IN ('SHORT_ANSWER', 'ESSAY', 'FILE_UPLOAD')",
        "a.status IN ('SUBMITTED', 'AUTO_SUBMITTED', 'GRADED', 'FLAGGED')",
    ]
    params: dict[str, Any] = {}
    if only_pending:
        conds.append("aa.manual_score IS NULL")
    if session_id:
        conds.append("a.session_id = CAST(:sid AS uuid)")
        params["sid"] = session_id
    if eff_campus is not None:
        conds.append("(a.campus_id IS NULL OR a.campus_id = CAST(:cid AS uuid))")
        params["cid"] = str(eff_campus)
    elif allowed_campuses is not None and allowed_campuses:
        conds.append("(a.campus_id IS NULL OR a.campus_id = ANY(CAST(:acids AS uuid[])))")
        params["acids"] = [str(c) for c in allowed_campuses]

    rows = (
        await db.execute(
            text(
                f"""
                SELECT aa.id::text AS answer_id, aa.attempt_id::text AS attempt_id,
                       aa.template_question_id::text AS template_question_id,
                       a.session_id::text AS session_id,
                       s.exam_code, s.title_en AS session_title_en, s.title_ar AS session_title_ar,
                       s.subject_id::text AS subject_id,
                       s.grading_category_id::text AS grading_category_id,
                       a.student_id::text AS student_id,
                       st.admission_no, st.full_name_en AS student_name_en, st.full_name_ar AS student_name_ar,
                       a.version_code, a.status AS attempt_status,
                       a.objective_score::float AS objective_score,
                       a.manual_score::float AS attempt_manual_score,
                       a.total_score::float AS attempt_total_score,
                       a.max_score::float AS attempt_max_score,
                       tq.question_type, tq.prompt_en, tq.prompt_ar,
                       tq.correct_answer_json, tq.rubric_json,
                       tq.marks::float AS max_marks,
                       aa.answer_json, aa.file_storage_path, aa.original_filename, aa.mime_type,
                       aa.manual_score::float AS manual_score, aa.final_score::float AS final_score,
                       aa.grader_feedback, aa.rubric_scores_json,
                       aa.graded_at::text AS graded_at
                FROM exam_attempt_answers aa
                JOIN exam_attempts a ON a.id = aa.attempt_id
                JOIN remote_exam_sessions s ON s.id = a.session_id
                JOIN exam_template_questions tq ON tq.id = aa.template_question_id
                JOIN students st ON st.id = a.student_id
                WHERE {' AND '.join(conds)}
                ORDER BY (aa.manual_score IS NULL) DESC, a.submitted_at ASC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    results = []
    for r in rows:
        d = dict(r)
        if d.get("file_storage_path"):
            d["file_stream_url"] = f"/api/v1/remote-exams/answer-files/{d['answer_id']}"
        results.append(d)
    return results


@remote_exams_router.post("/attempts/{attempt_id}/grade-answer")
async def grade_manual_exam_answer(
    attempt_id: str,
    payload: GradeManualAnswerRequest,
    current_user: AuthenticatedUser = Depends(_require_exam_staff_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    att = (
        await db.execute(
            text("SELECT id::text, template_id::text, campus_id::text, status FROM exam_attempts WHERE id = CAST(:aid AS uuid)"),
            {"aid": attempt_id},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")
    if att["campus_id"]:
        assert_campus_access(current_user, att["campus_id"])

    tq = (
        await db.execute(
            text("SELECT id::text, marks::float AS max_marks FROM exam_template_questions WHERE id = CAST(:tqid AS uuid) AND template_id = CAST(:tid AS uuid)"),
            {"tqid": payload.template_question_id, "tid": att["template_id"]},
        )
    ).mappings().first()
    if not tq:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template question not found.")

    if payload.manual_score > float(tq["max_marks"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"manual_score ({payload.manual_score}) exceeds question max_marks ({tq['max_marks']}).",
        )

    await db.execute(
        text(
            """
            INSERT INTO exam_attempt_answers (
                id, attempt_id, template_question_id, answer_json, is_auto_graded,
                manual_score, final_score, max_marks, grader_feedback,
                rubric_scores_json, graded_by, graded_at, updated_at
            )
            VALUES (
                CAST(:id AS uuid), CAST(:aid AS uuid), CAST(:tqid AS uuid),
                '{}'::jsonb, FALSE, :mscore, :mscore, :mm, :fb,
                CAST(:rscores AS jsonb), CAST(:uid AS uuid), NOW(), NOW()
            )
            ON CONFLICT (attempt_id, template_question_id) DO UPDATE SET
                manual_score = EXCLUDED.manual_score,
                final_score = EXCLUDED.final_score,
                grader_feedback = EXCLUDED.grader_feedback,
                rubric_scores_json = EXCLUDED.rubric_scores_json,
                graded_by = EXCLUDED.graded_by,
                graded_at = NOW(),
                updated_at = NOW()
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "aid": attempt_id,
            "tqid": payload.template_question_id,
            "mscore": Decimal(str(round(payload.manual_score, 2))),
            "mm": Decimal(str(tq["max_marks"])),
            "fb": payload.grader_feedback,
            "rscores": json.dumps(payload.rubric_scores_json, ensure_ascii=False),
            "uid": current_user.user_id,
        },
    )

    # Recompute authoritative attempt totals on the server
    totals = (
        await db.execute(
            text(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN is_auto_graded THEN COALESCE(auto_score, 0) ELSE 0 END), 0)::float AS obj_sum,
                    COALESCE(SUM(CASE WHEN NOT is_auto_graded THEN COALESCE(manual_score, 0) ELSE 0 END), 0)::float AS man_sum,
                    COUNT(*) FILTER (WHERE NOT is_auto_graded AND manual_score IS NULL)::int AS ungraded_cnt
                FROM exam_attempt_answers
                WHERE attempt_id = CAST(:aid AS uuid)
                """
            ),
            {"aid": attempt_id},
        )
    ).mappings().one()

    obj_s = round(float(totals["obj_sum"]), 2)
    man_s = round(float(totals["man_sum"]), 2)
    tot_s = round(obj_s + man_s, 2)
    next_st = "GRADED" if (totals["ungraded_cnt"] == 0 and att["status"] != "FLAGGED") else att["status"]

    await db.execute(
        text(
            """
            UPDATE exam_attempts
            SET objective_score = :obj,
                manual_score = :man,
                total_score = :tot,
                status = :st,
                updated_at = NOW()
            WHERE id = CAST(:aid AS uuid)
            """
        ),
        {
            "obj": Decimal(str(obj_s)),
            "man": Decimal(str(man_s)),
            "tot": Decimal(str(tot_s)),
            "st": next_st,
            "aid": attempt_id,
        },
    )
    await db.commit()
    return {
        "attempt_id": attempt_id,
        "template_question_id": payload.template_question_id,
        "manual_score_saved": round(payload.manual_score, 2),
        "attempt_objective_score": obj_s,
        "attempt_manual_score": man_s,
        "attempt_total_score": tot_s,
        "attempt_status": next_st,
        "remaining_ungraded_count": int(totals["ungraded_cnt"]),
    }


@remote_exams_router.get("/answer-files/{answer_id}")
async def stream_exam_answer_file(
    answer_id: str,
    download: bool = False,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_exam_staff_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> FileResponse:
    row = (
        await db.execute(
            text(
                """
                SELECT aa.file_storage_path, aa.original_filename, aa.mime_type,
                       a.campus_id::text AS campus_id
                FROM exam_attempt_answers aa
                JOIN exam_attempts a ON a.id = aa.attempt_id
                WHERE aa.id = CAST(:id AS uuid)
                """
            ),
            {"id": answer_id},
        )
    ).mappings().first()
    if not row or not row["file_storage_path"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uploaded answer file not found.")
    if row["campus_id"]:
        assert_campus_access(current_user, row["campus_id"])
    disk_path = resolve_tenant_media_disk_path(
        row["file_storage_path"], tenant_slug=tenant.slug, subdir="exam_answers"
    )
    if disk_path is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Answer file outside tenant media boundary.")
    disp = "attachment" if download else "inline"
    return FileResponse(
        path=str(disk_path),
        media_type=row["mime_type"] or "application/octet-stream",
        headers={"Content-Disposition": f'{disp}; filename="{row["original_filename"] or disk_path.name}"'},
    )
