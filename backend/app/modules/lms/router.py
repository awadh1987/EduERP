"""LMS Router: Homework Assignments, Secure File Submissions, Auto-Graded Quizzes & Lesson Plans."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    require_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant

lms_router = APIRouter(prefix="/api/v1/lms", tags=["LMS & Lesson Plans"])

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media")).resolve()
MAX_SUBMISSION_BYTES = 15 * 1024 * 1024  # 15 MB
ALLOWED_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".docx",
    ".xlsx",
    ".pptx",
    ".txt",
    ".zip",
}


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class LessonPlanCreate(BaseModel):
    section_id: UUID
    subject_id: UUID
    week_number: int = Field(..., ge=1, le=52)
    topic_en: str = Field(..., min_length=2, max_length=255)
    topic_ar: str = Field(..., min_length=2, max_length=255)
    objectives: list[str] = Field(default_factory=list)
    approval_status: Literal["DRAFT", "SUBMITTED"] = "SUBMITTED"


class LessonPlanReviewPayload(BaseModel):
    approval_status: Literal["APPROVED", "REVISION_REQUESTED"]


class LmsActivityCreate(BaseModel):
    section_id: UUID
    subject_id: UUID
    activity_type: Literal["HOMEWORK", "QUIZ", "MATERIAL"]
    title_en: str = Field(..., min_length=2, max_length=255)
    title_ar: str = Field(..., min_length=2, max_length=255)
    content_json: dict[str, Any] = Field(default_factory=dict)
    due_at: datetime | None = None
    max_score: float | None = Field(default=None, ge=0.0, le=1000.0)


class LmsSubmissionPayload(BaseModel):
    submission_json: dict[str, Any] = Field(default_factory=dict)
    attachment_url: str | None = Field(default=None, max_length=500)


class GradeSubmissionPayload(BaseModel):
    score_awarded: float = Field(..., ge=0.0, le=1000.0)
    feedback: str | None = Field(default=None, max_length=1500)


# ------------------------------------------------------------------
# Helpers: Section Campus Check & Quiz Auto-Grading
# ------------------------------------------------------------------
async def _get_section_campus(db: AsyncSession, section_id: str) -> str:
    campus_id = (
        await db.execute(
            text(
                """
                SELECT pg.campus_id::text
                FROM sections sec
                JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                WHERE sec.id = CAST(:sec_id AS uuid)
                LIMIT 1
                """
            ),
            {"sec_id": section_id},
        )
    ).scalar_one_or_none()
    if not campus_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")
    return campus_id


def auto_grade_quiz_submission(
    activity_content: dict[str, Any],
    submission_json: dict[str, Any],
    max_score: float | None,
) -> float | None:
    """Computes an automatic score for MCQ quiz submissions when `questions` specify `correct_option`."""
    questions = activity_content.get("questions")
    answers = submission_json.get("answers")
    if not isinstance(questions, list) or not questions or not isinstance(answers, dict):
        return None

    total_points = 0.0
    earned_points = 0.0
    gradable = 0

    for q in questions:
        if not isinstance(q, dict):
            continue
        qid = str(q.get("id", ""))
        correct = q.get("correct_option")
        if not qid or correct is None:
            continue
        gradable += 1
        pts = float(q.get("points", 1.0))
        total_points += pts
        if answers.get(qid) == correct:
            earned_points += pts

    if gradable == 0 or total_points <= 0:
        return None

    if max_score is not None and max_score > 0:
        return round((earned_points / total_points) * float(max_score), 2)
    return round(earned_points, 2)


async def _resolve_student_id_for_user(db: AsyncSession, user_id: str) -> str:
    student_id = (
        await db.execute(
            text("SELECT id::text FROM students WHERE user_id = CAST(:uid AS uuid) LIMIT 1"),
            {"uid": user_id},
        )
    ).scalar_one_or_none()
    if not student_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authenticated account is not linked to an active student record.",
        )
    return student_id


# ------------------------------------------------------------------
# 1. Lesson Plans & Principal Approval
# ------------------------------------------------------------------
@lms_router.post("/lesson-plans", status_code=status.HTTP_201_CREATED)
async def create_lesson_plan(
    payload: LessonPlanCreate,
    current_user: AuthenticatedUser = Depends(require_permission("academics.lessons.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    campus_id = await _get_section_campus(db, str(payload.section_id))
    assert_campus_access(current_user, campus_id)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lesson_plans (
                    section_id, subject_id, teacher_id, week_number,
                    topic_en, topic_ar, objectives_json, approval_status
                )
                VALUES (
                    CAST(:sec_id AS uuid), CAST(:sub_id AS uuid), CAST(:tid AS uuid),
                    :week_no, :topic_en, :topic_ar, CAST(:objectives AS jsonb), :approval_status
                )
                RETURNING id::text AS id, section_id::text AS section_id,
                          subject_id::text AS subject_id, teacher_id::text AS teacher_id,
                          week_number, topic_en, topic_ar, objectives_json, approval_status, created_at
                """
            ),
            {
                "sec_id": str(payload.section_id),
                "sub_id": str(payload.subject_id),
                "tid": current_user.user_id,
                "week_no": payload.week_number,
                "topic_en": payload.topic_en.strip(),
                "topic_ar": payload.topic_ar.strip(),
                "objectives": json.dumps(payload.objectives),
                "approval_status": payload.approval_status,
            },
        )
    ).mappings().one()
    return dict(row)


@lms_router.get("/lesson-plans")
async def list_lesson_plans(
    section_id: UUID | None = Query(default=None),
    subject_id: UUID | None = Query(default=None),
    approval_status: Literal["DRAFT", "SUBMITTED", "APPROVED", "REVISION_REQUESTED"] | None = Query(
        default=None
    ),
    current_user: AuthenticatedUser = Depends(require_permission("academics.lessons.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if section_id:
        where.append("lp.section_id = CAST(:sec_id AS uuid)")
        params["sec_id"] = str(section_id)
    if subject_id:
        where.append("lp.subject_id = CAST(:sub_id AS uuid)")
        params["sub_id"] = str(subject_id)
    if approval_status:
        where.append("lp.approval_status = :st")
        params["st"] = approval_status
    if not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("pg.campus_id = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT lp.id::text AS id, lp.section_id::text AS section_id,
                       sec.name_en AS section_name_en,
                       lp.subject_id::text AS subject_id, sc.name_en AS subject_name_en,
                       lp.teacher_id::text AS teacher_id, u.full_name_en AS teacher_name_en,
                       lp.week_number, lp.topic_en, lp.topic_ar, lp.objectives_json,
                       lp.approval_status, lp.approved_by::text AS approved_by, lp.created_at
                FROM lesson_plans lp
                JOIN sections sec ON sec.id = lp.section_id
                JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                JOIN subjects_courses sc ON sc.id = lp.subject_id
                JOIN users u ON u.id = lp.teacher_id
                WHERE {" AND ".join(where)}
                ORDER BY lp.week_number ASC, lp.created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@lms_router.patch("/lesson-plans/{plan_id}/approve")
async def review_lesson_plan(
    plan_id: UUID,
    payload: LessonPlanReviewPayload,
    current_user: AuthenticatedUser = Depends(require_permission("academics.lessons.approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    plan = (
        await db.execute(
            text(
                """
                SELECT lp.id::text AS id, pg.campus_id::text AS campus_id
                FROM lesson_plans lp
                JOIN sections sec ON sec.id = lp.section_id
                JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                WHERE lp.id = CAST(:pid AS uuid)
                LIMIT 1
                """
            ),
            {"pid": str(plan_id)},
        )
    ).mappings().first()
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson plan not found.")
    assert_campus_access(current_user, plan["campus_id"])

    row = (
        await db.execute(
            text(
                """
                UPDATE lesson_plans
                SET approval_status = :st, approved_by = CAST(:uid AS uuid)
                WHERE id = CAST(:pid AS uuid)
                RETURNING id::text AS id, approval_status, approved_by::text AS approved_by
                """
            ),
            {"st": payload.approval_status, "uid": current_user.user_id, "pid": plan["id"]},
        )
    ).mappings().one()
    return dict(row)


# ------------------------------------------------------------------
# 2. Homework Assignments, Quizzes & Course Materials
# ------------------------------------------------------------------
@lms_router.post("/activities", status_code=status.HTTP_201_CREATED)
async def create_lms_activity(
    payload: LmsActivityCreate,
    current_user: AuthenticatedUser = Depends(require_permission("lms.activities.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    campus_id = await _get_section_campus(db, str(payload.section_id))
    assert_campus_access(current_user, campus_id)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_activities (
                    section_id, subject_id, teacher_id, activity_type,
                    title_en, title_ar, content_json, due_at, max_score
                )
                VALUES (
                    CAST(:sec_id AS uuid), CAST(:sub_id AS uuid), CAST(:tid AS uuid), :atype,
                    :title_en, :title_ar, CAST(:content AS jsonb), :due_at, :max_score
                )
                RETURNING id::text AS id, section_id::text AS section_id,
                          subject_id::text AS subject_id, activity_type,
                          title_en, title_ar, due_at, max_score, created_at
                """
            ),
            {
                "sec_id": str(payload.section_id),
                "sub_id": str(payload.subject_id),
                "tid": current_user.user_id,
                "atype": payload.activity_type,
                "title_en": payload.title_en.strip(),
                "title_ar": payload.title_ar.strip(),
                "content": json.dumps(payload.content_json),
                "due_at": payload.due_at,
                "max_score": payload.max_score,
            },
        )
    ).mappings().one()
    return dict(row)


@lms_router.get("/activities")
async def list_lms_activities(
    section_id: UUID | None = Query(default=None),
    subject_id: UUID | None = Query(default=None),
    activity_type: Literal["HOMEWORK", "QUIZ", "MATERIAL"] | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("lms.activities.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if section_id:
        where.append("a.section_id = CAST(:sec_id AS uuid)")
        params["sec_id"] = str(section_id)
    if subject_id:
        where.append("a.subject_id = CAST(:sub_id AS uuid)")
        params["sub_id"] = str(subject_id)
    if activity_type:
        where.append("a.activity_type = :atype")
        params["atype"] = activity_type
    if not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("pg.campus_id = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT a.id::text AS id, a.section_id::text AS section_id,
                       sec.name_en AS section_name_en,
                       a.subject_id::text AS subject_id, sc.name_en AS subject_name_en,
                       a.activity_type, a.title_en, a.title_ar,
                       a.content_json, a.due_at, a.max_score, a.created_at
                FROM lms_activities a
                JOIN sections sec ON sec.id = a.section_id
                JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                JOIN subjects_courses sc ON sc.id = a.subject_id
                WHERE {" AND ".join(where)}
                ORDER BY a.created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------
# 3. Student Submissions, Secure File Uploads & Quiz Auto-Grading
# ------------------------------------------------------------------
@lms_router.post("/activities/{activity_id}/submissions", status_code=status.HTTP_201_CREATED)
async def submit_lms_activity(
    activity_id: UUID,
    payload: LmsSubmissionPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.assignments.submit")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Submits a homework response or online quiz attempt (auto-grading objective quizzes)."""
    activity = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, activity_type, content_json, max_score
                FROM lms_activities
                WHERE id = CAST(:aid AS uuid)
                LIMIT 1
                """
            ),
            {"aid": str(activity_id)},
        )
    ).mappings().first()
    if not activity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="LMS activity not found.")

    student_id = await _resolve_student_id_for_user(db, current_user.user_id)

    auto_score: float | None = None
    if activity["activity_type"] == "QUIZ":
        auto_score = auto_grade_quiz_submission(
            activity["content_json"] or {},
            payload.submission_json,
            activity["max_score"],
        )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_submissions (
                    activity_id, student_id, submission_json, attachment_url,
                    score_awarded, graded_at
                )
                VALUES (
                    CAST(:aid AS uuid), CAST(:sid AS uuid), CAST(:sub_json AS jsonb),
                    :attachment_url, :score, CASE WHEN :score IS NOT NULL THEN NOW() ELSE NULL END
                )
                ON CONFLICT (activity_id, student_id) DO UPDATE
                SET submission_json = EXCLUDED.submission_json,
                    attachment_url = COALESCE(EXCLUDED.attachment_url, lms_submissions.attachment_url),
                    score_awarded = COALESCE(EXCLUDED.score_awarded, lms_submissions.score_awarded),
                    submitted_at = NOW()
                RETURNING id::text AS id, activity_id::text AS activity_id,
                          student_id::text AS student_id, attachment_url,
                          score_awarded, submitted_at
                """
            ),
            {
                "aid": activity["id"],
                "sid": student_id,
                "sub_json": json.dumps(payload.submission_json),
                "attachment_url": payload.attachment_url,
                "score": auto_score,
            },
        )
    ).mappings().one()
    return dict(row)


@lms_router.post(
    "/activities/{activity_id}/submissions/upload",
    status_code=status.HTTP_201_CREATED,
)
async def upload_homework_submission_file(
    activity_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.assignments.submit")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Uploads a student homework attachment safely inside tenant-isolated MEDIA_ROOT/lms."""
    activity_exists = (
        await db.execute(
            text("SELECT id::text FROM lms_activities WHERE id = CAST(:aid AS uuid)"),
            {"aid": str(activity_id)},
        )
    ).scalar_one_or_none()
    if not activity_exists:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="LMS activity not found.")

    student_id = await _resolve_student_id_for_user(db, current_user.user_id)

    orig_name = Path(file.filename or "submission.pdf").name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    raw_bytes = await file.read()
    if len(raw_bytes) > MAX_SUBMISSION_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Submission attachment exceeds the 15 MB limit.",
        )

    checksum = hashlib.sha256(raw_bytes).hexdigest()
    safe_slug = "".join(ch for ch in tenant.slug if ch.isalnum() or ch in {"-", "_"}) or "tenant"
    base_dir = (MEDIA_ROOT / safe_slug / "lms").resolve()
    if not base_dir.is_relative_to(MEDIA_ROOT):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid media storage path.")
    base_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"{uuid4().hex}{ext}"
    dest_path = (base_dir / stored_name).resolve()
    if not dest_path.is_relative_to(base_dir):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file destination.")

    dest_path.write_bytes(raw_bytes)
    public_url = f"/media/{safe_slug}/lms/{stored_name}"

    await db.execute(
        text(
            """
            INSERT INTO media_assets (
                folder, original_filename, public_url, mime_type,
                size_bytes, checksum_sha256, uploaded_by
            )
            VALUES ('lms', :orig, :url, :mime, :size, :sha, CAST(:uid AS uuid))
            """
        ),
        {
            "orig": orig_name[:255],
            "url": public_url,
            "mime": (file.content_type or "application/octet-stream")[:100],
            "size": len(raw_bytes),
            "sha": checksum,
            "uid": current_user.user_id,
        },
    )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_submissions (activity_id, student_id, submission_json, attachment_url)
                VALUES (CAST(:aid AS uuid), CAST(:sid AS uuid), '{}'::jsonb, :url)
                ON CONFLICT (activity_id, student_id) DO UPDATE
                SET attachment_url = EXCLUDED.attachment_url,
                    submitted_at = NOW()
                RETURNING id::text AS id, activity_id::text AS activity_id,
                          student_id::text AS student_id, attachment_url, submitted_at
                """
            ),
            {"aid": activity_exists, "sid": student_id, "url": public_url},
        )
    ).mappings().one()

    return {**dict(row), "size_bytes": len(raw_bytes), "checksum_sha256": checksum}


@lms_router.get("/activities/{activity_id}/submissions")
async def list_activity_submissions(
    activity_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.submissions.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    act = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, pg.campus_id::text AS campus_id
                FROM lms_activities a
                JOIN sections sec ON sec.id = a.section_id
                JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                WHERE a.id = CAST(:aid AS uuid)
                LIMIT 1
                """
            ),
            {"aid": str(activity_id)},
        )
    ).mappings().first()
    if not act:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="LMS activity not found.")
    assert_campus_access(current_user, act["campus_id"])

    rows = (
        await db.execute(
            text(
                """
                SELECT sub.id::text AS id, sub.student_id::text AS student_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       sub.submission_json, sub.attachment_url,
                       sub.score_awarded, sub.feedback, sub.submitted_at, sub.graded_at
                FROM lms_submissions sub
                JOIN students s ON s.id = sub.student_id
                WHERE sub.activity_id = CAST(:aid AS uuid)
                ORDER BY sub.submitted_at DESC
                """
            ),
            {"aid": act["id"]},
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@lms_router.patch("/submissions/{submission_id}/grade")
async def grade_lms_submission(
    submission_id: UUID,
    payload: GradeSubmissionPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.submissions.grade")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sub = (
        await db.execute(
            text(
                """
                SELECT sub.id::text AS id, a.max_score, pg.campus_id::text AS campus_id
                FROM lms_submissions sub
                JOIN lms_activities a ON a.id = sub.activity_id
                JOIN sections sec ON sec.id = a.section_id
                JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                WHERE sub.id = CAST(:sub_id AS uuid)
                LIMIT 1
                """
            ),
            {"sub_id": str(submission_id)},
        )
    ).mappings().first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    assert_campus_access(current_user, sub["campus_id"])

    if sub["max_score"] is not None and payload.score_awarded > float(sub["max_score"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"score_awarded exceeds activity max_score ({sub['max_score']}).",
        )

    row = (
        await db.execute(
            text(
                """
                UPDATE lms_submissions
                SET score_awarded = :score,
                    feedback = :feedback,
                    graded_by = CAST(:uid AS uuid),
                    graded_at = NOW()
                WHERE id = CAST(:sub_id AS uuid)
                RETURNING id::text AS id, score_awarded, feedback, graded_at
                """
            ),
            {
                "score": payload.score_awarded,
                "feedback": payload.feedback.strip() if payload.feedback else None,
                "uid": current_user.user_id,
                "sub_id": sub["id"],
            },
        )
    ).mappings().one()
    return dict(row)
