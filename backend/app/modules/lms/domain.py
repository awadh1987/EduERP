"""Pure domain rules, state machines, auto-grading, and security validators for the Online Learning Suite.

Intentionally uses Python standard library only so unit tests, CLI tools, and
FastAPI services share a single deterministic source of truth.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import math
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

Q2 = Decimal("0.01")

# ---------------------------------------------------------------------------
# Explicit LMS & Virtual Classroom State Machines
# ---------------------------------------------------------------------------
LESSON_PROGRESS_TRANSITIONS: dict[str, set[str]] = {
    "NOT_STARTED": {"IN_PROGRESS", "COMPLETED"},
    "IN_PROGRESS": {"IN_PROGRESS", "COMPLETED"},
    "COMPLETED": {"COMPLETED"},
}

ASSESSMENT_ATTEMPT_TRANSITIONS: dict[str, set[str]] = {
    "IN_PROGRESS": {"SUBMITTED"},
    "SUBMITTED": {"AUTO_GRADED", "MANUAL_REVIEW_REQUIRED", "GRADED"},
    "AUTO_GRADED": {"GRADED"},
    "MANUAL_REVIEW_REQUIRED": {"GRADED"},
    "GRADED": set(),
}

ASSIGNMENT_SUBMISSION_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"DRAFT", "SUBMITTED"},
    "SUBMITTED": {"GRADED", "RESUBMITTED"},
    "GRADED": {"RESUBMITTED"},
    "RESUBMITTED": {"GRADED"},
}

LIVE_SESSION_TRANSITIONS: dict[str, set[str]] = {
    "SCHEDULED": {"LIVE", "CANCELLED"},
    "LIVE": {"ENDED"},
    "ENDED": set(),
    "CANCELLED": set(),
}

ALLOWED_MEDIA_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".mp4",
        ".webm",
        ".mp3",
        ".ogg",
        ".wav",
        ".pdf",
        ".pptx",
        ".docx",
        ".xlsx",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".zip",
        ".vtt",
    }
)

FORBIDDEN_MEDIA_EXTENSIONS: frozenset[str] = frozenset(
    {".php", ".py", ".sh", ".bash", ".js", ".mjs", ".cjs", ".html", ".htm", ".svg", ".exe", ".dll"}
)

TENANT_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


def _validate_transition(
    table: dict[str, set[str]], entity_name: str, current_status: str, next_status: str
) -> str:
    if current_status not in table:
        raise ValueError(f"Unknown {entity_name} status: {current_status}")
    if next_status not in table[current_status]:
        raise ValueError(
            f"Illegal {entity_name} transition: {current_status} -> {next_status}"
        )
    return next_status


def validate_lesson_progress_transition(current_status: str, next_status: str) -> str:
    return _validate_transition(
        LESSON_PROGRESS_TRANSITIONS, "lms_lesson_progress", current_status, next_status
    )


def validate_assessment_attempt_transition(current_status: str, next_status: str) -> str:
    return _validate_transition(
        ASSESSMENT_ATTEMPT_TRANSITIONS, "lms_assessment_attempts", current_status, next_status
    )


def validate_assignment_submission_transition(current_status: str, next_status: str) -> str:
    return _validate_transition(
        ASSIGNMENT_SUBMISSION_TRANSITIONS, "lms_assignment_submissions", current_status, next_status
    )


def validate_live_session_transition(current_status: str, next_status: str) -> str:
    return _validate_transition(
        LIVE_SESSION_TRANSITIONS, "lms_live_sessions", current_status, next_status
    )


# ---------------------------------------------------------------------------
# Auto-Grading Engine (Bloom's Question Bank + Assessments)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AutoGradeResult:
    status: str  # AUTO_GRADED | MANUAL_REVIEW_REQUIRED
    raw_score: Decimal
    max_possible_score: Decimal
    needs_manual_review: bool
    breakdown: list[dict[str, Any]]


def _normalize_text(value: Any) -> str:
    raw = str(value or "").strip().casefold()
    # Normalize common Arabic orthographic variants (alef / teh marbuta / alef maksura)
    raw = (
        raw.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )
    return re.sub(r"\s+", " ", raw)


def auto_grade_assessment_attempt(
    questions: list[dict[str, Any]],
    submitted_answers: dict[str, Any],
) -> AutoGradeResult:
    """Deterministically grade objective questions and flag subjective essays for manual review."""
    total_earned = Decimal("0.00")
    total_possible = Decimal("0.00")
    needs_manual_review = False
    breakdown: list[dict[str, Any]] = []

    for q in questions:
        qid = str(q["id"])
        qtype = str(q["question_type"]).upper()
        points = Decimal(str(q.get("points", q.get("default_points", "1.00")))).quantize(
            Q2, rounding=ROUND_HALF_UP
        )
        total_possible += points
        correct = q.get("correct_answer_json") or {}
        answer = submitted_answers.get(qid)

        earned = Decimal("0.00")
        is_correct: bool | None = False

        if qtype == "MCQ_SINGLE":
            expected = str(correct.get("option_id", "")).strip()
            actual = str(answer or "").strip()
            if expected and actual == expected:
                earned = points
                is_correct = True

        elif qtype == "MCQ_MULTI":
            expected_set = {str(x).strip() for x in (correct.get("option_ids") or [])}
            actual_set = (
                {str(x).strip() for x in answer}
                if isinstance(answer, (list, tuple, set))
                else set()
            )
            if expected_set and actual_set == expected_set:
                earned = points
                is_correct = True

        elif qtype == "TRUE_FALSE":
            expected_bool = bool(correct.get("value"))
            if isinstance(answer, bool) and answer is expected_bool:
                earned = points
                is_correct = True

        elif qtype == "SHORT_ANSWER":
            accepted = {_normalize_text(v) for v in (correct.get("accepted") or []) if str(v).strip()}
            actual_norm = _normalize_text(answer)
            if actual_norm and actual_norm in accepted:
                earned = points
                is_correct = True

        elif qtype == "MATCHING":
            expected_pairs = correct.get("pairs") or {}
            if isinstance(expected_pairs, dict) and expected_pairs and isinstance(answer, dict):
                matched = sum(
                    1
                    for left_key, right_val in expected_pairs.items()
                    if str(answer.get(left_key, "")).strip() == str(right_val).strip()
                )
                ratio = Decimal(matched) / Decimal(len(expected_pairs))
                earned = (points * ratio).quantize(Q2, rounding=ROUND_HALF_UP)
                is_correct = matched == len(expected_pairs)

        elif qtype == "ESSAY":
            needs_manual_review = True
            is_correct = None
            earned = Decimal("0.00")

        else:
            raise ValueError(f"Unsupported question_type: {qtype}")

        total_earned += earned
        breakdown.append(
            {
                "question_id": qid,
                "question_type": qtype,
                "points_possible": str(points),
                "points_earned": str(earned),
                "is_correct": is_correct,
                "manual_review": qtype == "ESSAY",
            }
        )

    status = "MANUAL_REVIEW_REQUIRED" if needs_manual_review else "AUTO_GRADED"
    return AutoGradeResult(
        status=status,
        raw_score=total_earned.quantize(Q2, rounding=ROUND_HALF_UP),
        max_possible_score=total_possible.quantize(Q2, rounding=ROUND_HALF_UP),
        needs_manual_review=needs_manual_review,
        breakdown=breakdown,
    )


# ---------------------------------------------------------------------------
# Late Assignment Penalty & Course Completion Rules
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LateSubmissionResult:
    is_late: bool
    late_days: int
    penalty_pct: Decimal
    final_score: Decimal


def compute_late_assignment_score(
    *,
    raw_score: Decimal,
    due_at: datetime,
    submitted_at: datetime,
    late_policy: str,
    late_penalty_pct_per_day: Decimal = Decimal("10.00"),
    max_late_days: int = 5,
) -> LateSubmissionResult:
    if raw_score < Decimal("0"):
        raise ValueError("raw_score must be non-negative")
    if submitted_at <= due_at:
        return LateSubmissionResult(
            is_late=False,
            late_days=0,
            penalty_pct=Decimal("0.00"),
            final_score=raw_score.quantize(Q2, rounding=ROUND_HALF_UP),
        )

    elapsed_seconds = (submitted_at - due_at).total_seconds()
    late_days = max(1, math.ceil(elapsed_seconds / 86400.0))

    if late_policy == "REJECT_LATE":
        raise ValueError("Late submissions are rejected by assignment policy")
    if late_policy == "ALLOW_NO_PENALTY":
        return LateSubmissionResult(
            is_late=True,
            late_days=late_days,
            penalty_pct=Decimal("0.00"),
            final_score=raw_score.quantize(Q2, rounding=ROUND_HALF_UP),
        )
    if late_policy != "PENALTY_PER_DAY":
        raise ValueError(f"Unsupported late_policy: {late_policy}")
    if late_days > max_late_days:
        raise ValueError(
            f"Submission exceeds max_late_days ({late_days} > {max_late_days})"
        )

    penalty_pct = min(
        Decimal("100.00"),
        (Decimal(late_days) * late_penalty_pct_per_day).quantize(Q2, rounding=ROUND_HALF_UP),
    )
    multiplier = (Decimal("100.00") - penalty_pct) / Decimal("100.00")
    final_score = (raw_score * multiplier).quantize(Q2, rounding=ROUND_HALF_UP)
    return LateSubmissionResult(
        is_late=True,
        late_days=late_days,
        penalty_pct=penalty_pct,
        final_score=final_score,
    )


def evaluate_course_completion(
    *,
    completion_rule: str,
    mandatory_lessons_total: int,
    mandatory_lessons_completed: int,
    required_assessments_passed: bool,
    aggregate_grade_pct: Decimal | None = None,
    min_score_threshold_pct: Decimal = Decimal("60.00"),
    teacher_signed_off: bool = False,
) -> bool:
    all_lessons_done = (
        mandatory_lessons_total > 0 and mandatory_lessons_completed >= mandatory_lessons_total
    )
    if completion_rule == "ALL_LESSONS":
        return all_lessons_done
    if completion_rule == "ALL_LESSONS_AND_ASSESSMENTS":
        return all_lessons_done and required_assessments_passed
    if completion_rule == "MIN_SCORE_THRESHOLD":
        return (
            all_lessons_done
            and aggregate_grade_pct is not None
            and aggregate_grade_pct >= min_score_threshold_pct
        )
    if completion_rule == "TEACHER_SIGN_OFF":
        return teacher_signed_off
    raise ValueError(f"Unknown completion_rule: {completion_rule}")


# ---------------------------------------------------------------------------
# Security Validators (/media/ Confinement, Live URLs, Idempotency & QR Tokens)
# ---------------------------------------------------------------------------
def validate_lms_media_url(media_url: str, tenant_slug: str) -> str:
    """Enforce tenant-confined `/media/<tenant_slug>/...` paths and block script/traversal attacks."""
    if not TENANT_SLUG_RE.match(tenant_slug):
        raise ValueError(f"Invalid tenant slug: {tenant_slug!r}")
    if not media_url or "\x00" in media_url or "\\" in media_url or "?" in media_url or "#" in media_url:
        raise ValueError("Media URL contains forbidden characters")
    expected_prefix = f"/media/{tenant_slug}/"
    if not media_url.startswith(expected_prefix):
        raise ValueError(f"Media URL must be confined under {expected_prefix}")
    segments = [s for s in media_url.split("/") if s]
    if any(seg in {".", ".."} for seg in segments):
        raise ValueError("Path traversal segments are forbidden in media URL")

    filename = segments[-1].lower()
    if "." not in filename:
        raise ValueError("Media file must include a safe file extension")
    ext = "." + filename.rsplit(".", 1)[-1]
    if ext in FORBIDDEN_MEDIA_EXTENSIONS or ext not in ALLOWED_MEDIA_EXTENSIONS:
        raise ValueError(f"Media file extension {ext!r} is not permitted under /media/")
    return media_url


def validate_live_meeting_url(url: str) -> str:
    """Require HTTPS and block SSRF targets (localhost, loopback, RFC1918, link-local, embedded creds)."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Live meeting URL must use https:// with a valid hostname")
    if parsed.username or parsed.password:
        raise ValueError("Live meeting URL must not embed credentials")

    host = parsed.hostname.lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local") or host.endswith(".internal"):
        raise ValueError("Localhost/internal hostnames are forbidden for live meeting URLs")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError("Private/loopback IP addresses are forbidden for live meeting URLs")
    except ValueError as exc:
        # ip_address() raises ValueError for regular DNS hostnames; re-raise our own SSRF errors
        if "forbidden" in str(exc):
            raise
    return url


def validate_idempotency_key(raw_key: str) -> UUID:
    parsed = UUID(str(raw_key))
    if parsed.version != 4:
        raise ValueError("idempotency_key must be a valid UUIDv4")
    return parsed


def generate_certificate_verification_token(
    *,
    tenant_slug: str,
    certificate_no: str,
    student_id: str,
    secret_key: str,
) -> str:
    if not secret_key or len(secret_key) < 16:
        raise ValueError("Certificate signing secret_key must be at least 16 characters")
    payload = f"{tenant_slug}|{certificate_no}|{student_id}".encode("utf-8")
    digest = hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()[:32].upper()
    return f"CERT-{digest}"


def verify_certificate_token(
    *,
    token: str,
    tenant_slug: str,
    certificate_no: str,
    student_id: str,
    secret_key: str,
) -> bool:
    expected = generate_certificate_verification_token(
        tenant_slug=tenant_slug,
        certificate_no=certificate_no,
        student_id=student_id,
        secret_key=secret_key,
    )
    return hmac.compare_digest(token, expected)
