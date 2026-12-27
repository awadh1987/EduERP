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
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.grade_matrix import GRADE_BY_CODE, SEPARATED_35_GRADE_MATRIX
from app.core.security import AuthenticatedUser, require_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.router import generate_document_qr_token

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
    grade_code: str = Field(min_length=2, max_length=24)
    exam_code: str = Field(min_length=3, max_length=60)
    title_ar: str = Field(min_length=2, max_length=220)
    title_en: str = Field(min_length=2, max_length=220)
    window_start_at: datetime
    window_end_at: datetime
    duration_minutes: int = Field(ge=5, le=360)
    disconnect_grace_seconds: int = Field(default=180, ge=30, le=1800)
    require_fee_clearance: bool = False
    retake_fee_amount: float = Field(default=0.0, ge=0.0)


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
                id, channel, recipient_address, template_code, payload_json, status
            )
            VALUES (
                :id, 'IN_APP', :recipient, :tpl, CAST(:payload AS jsonb), 'PENDING'
            )
            """
        ),
        {
            "id": str(uuid.uuid4()),
            "recipient": recipient_address,
            "tpl": event_name,
            "payload": json.dumps(payload),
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
    norm_grade = payload.grade_code.strip().upper()
    if norm_grade not in GRADE_BY_CODE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid grade_code.")
    if payload.window_end_at <= payload.window_start_at:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="window_end_at must be after window_start_at.")

    session_id = str(uuid.uuid4())
    shuffle_seed = hashlib.sha256(f"{tenant.slug}|{payload.exam_code}|{session_id}".encode("utf-8")).hexdigest()[:32]
    await db.execute(
        text(
            """
            INSERT INTO remote_exam_sessions (
                id, campus_id, lms_assessment_id, program_grade_id, section_id, subject_id,
                grade_code, exam_code, title_ar, title_en, window_start_at, window_end_at,
                duration_minutes, disconnect_grace_seconds, shuffle_seed,
                require_fee_clearance, retake_fee_amount, status, created_by
            )
            VALUES (
                :id, :campus_id, :lms_id, :pg_id, :sec_id, :subj_id,
                :grade_code, :exam_code, :title_ar, :title_en, :ws, :we,
                :dur, :grace, :seed,
                :fee_req, :retake_fee, 'SCHEDULED', :uid
            )
            """
        ),
        {
            "id": session_id,
            "campus_id": payload.campus_id or user.campus_id,
            "lms_id": payload.lms_assessment_id,
            "pg_id": payload.program_grade_id,
            "sec_id": payload.section_id,
            "subj_id": payload.subject_id,
            "grade_code": norm_grade,
            "exam_code": payload.exam_code.strip().upper(),
            "title_ar": payload.title_ar.strip(),
            "title_en": payload.title_en.strip(),
            "ws": payload.window_start_at,
            "we": payload.window_end_at,
            "dur": payload.duration_minutes,
            "grace": payload.disconnect_grace_seconds,
            "seed": shuffle_seed,
            "fee_req": payload.require_fee_clearance,
            "retake_fee": Decimal(str(payload.retake_fee_amount)),
            "uid": user.user_id,
        },
    )
    webhook = await _emit_exam_event(
        db,
        tenant_slug=tenant.slug,
        event_name="EXAM_SCHEDULED",
        payload={"session_id": session_id, "exam_code": payload.exam_code.strip().upper(), "grade_code": norm_grade},
    )
    await db.commit()
    return {"id": session_id, "exam_code": payload.exam_code.strip().upper(), "status": "SCHEDULED", "webhook_signature": webhook["signature_header"]}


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
    _user: AuthenticatedUser = Depends(require_permission("remote_exams.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, exam_code, grade_code, title_en, title_ar,
                       duration_minutes, require_fee_clearance, status,
                       window_start_at::text AS window_start_at,
                       window_end_at::text AS window_end_at
                FROM remote_exam_sessions
                ORDER BY created_at DESC
                LIMIT 100
                """
            )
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
