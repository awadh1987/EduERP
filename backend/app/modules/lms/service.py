"""Business services for Online Learning Suite: timers, attempt isolation, randomization, gradebook sync & moderation.

Pure logic helpers remain stdlib-only so unit tests run directly without external DB drivers.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.modules.lms.domain import Q2, auto_grade_assessment_attempt

_SCRIPT_TAG_RE = re.compile(r"<\s*/?\s*(script|iframe|object|embed)\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# 1. Course Progress Percentage
# ---------------------------------------------------------------------------
def compute_course_progress_percentage(
    *,
    total_mandatory_lessons: int,
    completed_mandatory_lessons: int,
) -> Decimal:
    if total_mandatory_lessons <= 0:
        return Decimal("0.00")
    clamped = max(0, min(completed_mandatory_lessons, total_mandatory_lessons))
    pct = (Decimal(clamped) / Decimal(total_mandatory_lessons)) * Decimal("100")
    return pct.quantize(Q2, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------------
# 2. Assessment Attempt Isolation, Server-Authoritative Timer & Randomization
# ---------------------------------------------------------------------------
def assert_attempt_owner(
    *,
    attempt_student_id: str,
    caller_student_id: str | None,
    caller_permissions: set[str] | list[str],
    allow_grader_read: bool = False,
) -> None:
    """Enforces strict student attempt isolation so students cannot view or mutate peers' attempts."""
    if caller_student_id and str(attempt_student_id) == str(caller_student_id):
        return
    if allow_grader_read:
        perms = set(caller_permissions)
        if (
            "*" in perms
            or "lms.*" in perms
            or "lms.submissions.grade" in perms
            or "lms.submissions.read" in perms
        ):
            return
    raise PermissionError("Access denied: cannot access another student's assessment attempt.")


def validate_attempt_start(
    *,
    existing_attempts_count: int,
    max_attempts: int,
    available_from: datetime | None,
    available_until: datetime | None,
    now_utc: datetime | None = None,
) -> int:
    """Validates availability window & max_attempts; returns the next 1-based attempt_number."""
    now = now_utc or datetime.now(timezone.utc)
    if available_from is not None and now < available_from:
        raise ValueError("Assessment is not yet available.")
    if available_until is not None and now > available_until:
        raise ValueError("Assessment availability window has closed.")
    if existing_attempts_count >= max_attempts:
        raise ValueError(
            f"Maximum attempts reached ({existing_attempts_count}/{max_attempts})."
        )
    return existing_attempts_count + 1


def validate_attempt_timer(
    *,
    started_at: datetime,
    time_limit_minutes: int | None,
    now_utc: datetime | None = None,
    grace_seconds: int = 30,
) -> int | None:
    """Server-authoritative timer guard; returns remaining seconds or raises ValueError if expired."""
    if time_limit_minutes is None:
        return None
    now = now_utc or datetime.now(timezone.utc)
    deadline = started_at + timedelta(minutes=int(time_limit_minutes))
    hard_deadline = deadline + timedelta(seconds=max(0, int(grace_seconds)))
    if now > hard_deadline:
        raise ValueError("Assessment time limit has expired.")
    remaining = int((deadline - now).total_seconds())
    return max(0, remaining)


def select_randomized_questions(
    questions: list[dict[str, Any]],
    *,
    shuffle_questions: bool,
    shuffle_options: bool,
    seed_key: str,
) -> list[dict[str, Any]]:
    """Deterministically shuffles question order and option order per attempt seed."""
    rng = random.Random(seed_key)
    cloned: list[dict[str, Any]] = []
    for q in questions:
        item = dict(q)
        opts = item.get("options_json")
        if isinstance(opts, list):
            opts_copy = [dict(o) if isinstance(o, dict) else o for o in opts]
            if shuffle_options and len(opts_copy) > 1:
                rng.shuffle(opts_copy)
            item["options_json"] = opts_copy
        cloned.append(item)
    if shuffle_questions and len(cloned) > 1:
        rng.shuffle(cloned)
    return cloned


def grade_attempt_with_manual_queue(
    questions: list[dict[str, Any]],
    submitted_answers: dict[str, Any],
    *,
    manual_queue_short_answer: bool = True,
) -> dict[str, Any]:
    """Auto-grades objective items and routes ESSAY (and SHORT_ANSWER when queued) to manual review."""
    objective_subset: list[dict[str, Any]] = []
    manual_items: list[dict[str, Any]] = []

    for q in questions:
        qtype = str(q.get("question_type", "")).upper()
        if qtype == "ESSAY" or (qtype == "SHORT_ANSWER" and manual_queue_short_answer):
            manual_items.append(q)
        else:
            objective_subset.append(q)

    auto_res = auto_grade_assessment_attempt(objective_subset, submitted_answers)
    breakdown = list(auto_res.breakdown)
    total_possible = auto_res.max_possible_score

    for mq in manual_items:
        pts = Decimal(str(mq.get("points", mq.get("default_points", "1.00")))).quantize(
            Q2, rounding=ROUND_HALF_UP
        )
        total_possible += pts
        breakdown.append(
            {
                "question_id": str(mq["id"]),
                "question_type": str(mq["question_type"]).upper(),
                "points_possible": str(pts),
                "points_earned": "0.00",
                "is_correct": None,
                "manual_review": True,
            }
        )

    needs_manual = auto_res.needs_manual_review or bool(manual_items)
    status = "MANUAL_REVIEW_REQUIRED" if needs_manual else "AUTO_GRADED"
    return {
        "status": status,
        "raw_score": auto_res.raw_score,
        "max_possible_score": total_possible.quantize(Q2, rounding=ROUND_HALF_UP),
        "needs_manual_review": needs_manual,
        "manual_review_question_ids": [str(m["id"]) for m in manual_items],
        "breakdown": breakdown,
    }


# ---------------------------------------------------------------------------
# 3. Gradebook Sync (`exam_results`) & Maker-Checker Publication Guard
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GradebookSyncEntry:
    marks_obtained: Decimal
    percentage: Decimal
    grade_letter: str
    gpa_points: Decimal
    is_approved: bool


def _letter_and_gpa(pct: Decimal) -> tuple[str, Decimal]:
    if pct >= Decimal("95"):
        return "A+", Decimal("4.00")
    if pct >= Decimal("90"):
        return "A", Decimal("3.75")
    if pct >= Decimal("85"):
        return "B+", Decimal("3.50")
    if pct >= Decimal("80"):
        return "B", Decimal("3.00")
    if pct >= Decimal("75"):
        return "C+", Decimal("2.50")
    if pct >= Decimal("70"):
        return "C", Decimal("2.00")
    if pct >= Decimal("60"):
        return "D", Decimal("1.50")
    return "F", Decimal("0.00")


def build_gradebook_sync_entry(
    *,
    score: Decimal,
    max_score: Decimal,
    exam_max_marks: Decimal | None = None,
    require_maker_checker: bool = True,
) -> GradebookSyncEntry:
    if max_score <= Decimal("0"):
        raise ValueError("max_score must be positive")
    if score < Decimal("0") or score > max_score:
        raise ValueError("score must be between 0 and max_score")

    ratio = score / max_score
    target_max = exam_max_marks if (exam_max_marks is not None and exam_max_marks > 0) else max_score
    scaled_marks = (ratio * target_max).quantize(Q2, rounding=ROUND_HALF_UP)
    pct = (ratio * Decimal("100")).quantize(Q2, rounding=ROUND_HALF_UP)
    letter, gpa = _letter_and_gpa(pct)
    return GradebookSyncEntry(
        marks_obtained=scaled_marks,
        percentage=pct,
        grade_letter=letter,
        gpa_points=gpa,
        is_approved=not require_maker_checker,
    )


def validate_gradebook_publish_approval(*, requested_by: str, reviewer_id: str) -> None:
    if str(requested_by) == str(reviewer_id):
        raise PermissionError(
            "Maker-Checker violation: requester cannot self-approve gradebook publication."
        )


# ---------------------------------------------------------------------------
# 4. Live Attendance Duration & Campus-Edge Safe Status Derivation
# ---------------------------------------------------------------------------
def compute_live_attendance_metrics(
    *,
    joined_at: datetime,
    left_at: datetime | None,
    scheduled_start: datetime,
    late_threshold_minutes: int = 10,
) -> tuple[int, str]:
    """Computes `(duration_seconds, student_attendance_status)` for live classroom sync."""
    if left_at is not None and left_at < joined_at:
        raise ValueError("left_at cannot be earlier than joined_at.")
    duration_seconds = int((left_at - joined_at).total_seconds()) if left_at is not None else 0
    late_cutoff = scheduled_start + timedelta(minutes=max(0, late_threshold_minutes))
    att_status = "LATE" if joined_at > late_cutoff else "PRESENT"
    return max(0, duration_seconds), att_status


# ---------------------------------------------------------------------------
# 5. Discussion Moderation Guardrails
# ---------------------------------------------------------------------------
def can_moderate_discussion(permissions: set[str] | list[str]) -> bool:
    perms = set(permissions)
    return bool(
        perms.intersection(
            {
                "*",
                "lms.*",
                "lms.discussions.moderate",
                "academics.*",
            }
        )
    )


def validate_discussion_content(body: str, *, is_locked: bool = False) -> str:
    if is_locked:
        raise ValueError("Discussion thread is locked by instructor/moderator.")
    cleaned = (body or "").strip()
    if not cleaned:
        raise ValueError("Discussion content cannot be empty.")
    if _SCRIPT_TAG_RE.search(cleaned):
        raise ValueError("Active HTML script/embed tags are forbidden in discussion posts.")
    return cleaned
