"""LMS Router: Homework Assignments, Secure File Submissions, Auto-Graded Quizzes & Lesson Plans."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import Response, APIRouter, Depends, File, HTTPException, Query, UploadFile, status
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


# ==============================================================================
# 4. ENTERPRISE ONLINE LEARNING SUITE (Migration 0006)
#    Courses, Modules, Lessons, Progress, Question Bank, Timed Assessments,
#    Rubric Assignments, Gradebook Sync, Dual-Mode Live Classrooms & Discussions
# ==============================================================================
from datetime import timezone as _tz
from decimal import Decimal as _Decimal

from app.modules.communications.communications_service import enqueue_lms_event_notification
from app.modules.lms.domain import (
    compute_late_assignment_score,
    generate_certificate_verification_token,
    validate_assessment_attempt_transition,
    validate_assignment_submission_transition,
    validate_idempotency_key,
    validate_lesson_progress_transition,
    validate_lms_media_url,
)
from app.modules.lms.schemas import (
    AssessmentCreate,
    AssignmentCreate,
    AssignmentSubmissionPayload,
    CourseCreate,
    CourseUpdate,
    DiscussionCreate,
    DiscussionModeratePayload,
    DiscussionReplyCreate,
    GradeAssignmentPayload,
    GradebookSyncPayload,
    IssueCertificatePayload,
    LessonCreate,
    LessonProgressUpsert,
    LessonUpdate,
    LiveAttendanceEventPayload,
    LiveSessionCreate,
    ManualGradeAttemptPayload,
    ModuleCreate,
    ModuleUpdate,
    QuestionBankCreate,
    SaveAnswerPayload,
    StartAttemptPayload,
    SubmitAttemptPayload,
)
from app.modules.lms.service import (
    assert_attempt_owner,
    build_gradebook_sync_entry,
    can_moderate_discussion,
    compute_course_progress_percentage,
    compute_live_attendance_metrics,
    grade_attempt_with_manual_queue,
    select_randomized_questions,
    validate_attempt_start,
    validate_attempt_timer,
    validate_discussion_content,
    validate_gradebook_publish_approval,
)
from app.modules.lms.video_provider import VideoProviderAdapter

LESSON_MEDIA_EXTENSIONS = ALLOWED_EXTENSIONS | {".mp4", ".webm", ".mp3", ".ogg", ".wav", ".vtt"}


async def _resolve_course_with_campus(db: AsyncSession, course_id: str) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT c.id::text AS id,
                       COALESCE(c.campus_id, pg.campus_id)::text AS campus_id,
                       c.section_id::text AS section_id,
                       c.subject_id::text AS subject_id,
                       c.teacher_id::text AS teacher_id,
                       c.academic_term_id::text AS academic_term_id,
                       c.code, c.title_ar, c.title_en, c.completion_rule, c.is_published
                FROM lms_courses c
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                WHERE c.id = CAST(:cid AS uuid)
                LIMIT 1
                """
            ),
            {"cid": course_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found.")
    return dict(row)


# ------------------------------------------------------------------
# 4.1 Structured Courses, Modules, Lessons & Safe Media Upload
# ------------------------------------------------------------------
@lms_router.post("/courses", status_code=status.HTTP_201_CREATED)
async def create_lms_course(
    payload: CourseCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    campus_id = (
        str(payload.campus_id)
        if payload.campus_id
        else (
            await _get_section_campus(db, str(payload.section_id))
            if payload.section_id
            else (
                await db.execute(
                    text("SELECT campus_id::text FROM programs_or_grades WHERE id = CAST(:gid AS uuid)"),
                    {"gid": str(payload.program_grade_id)},
                )
            ).scalar_one_or_none()
        )
    )
    if campus_id:
        assert_campus_access(current_user, campus_id)

    cover_url = payload.cover_image_url
    if cover_url:
        try:
            cover_url = validate_lms_media_url(cover_url, tenant.slug)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_courses (
                    campus_id, program_grade_id, section_id, subject_id, teacher_id,
                    academic_term_id, code, title_ar, title_en, description_ar, description_en,
                    cover_image_url, is_published, completion_rule, prerequisite_course_id,
                    offline_bundle_enabled
                )
                VALUES (
                    CAST(:campus_id AS uuid), CAST(:gid AS uuid), CAST(:sec_id AS uuid),
                    CAST(:sub_id AS uuid), CAST(:tid AS uuid), CAST(:term_id AS uuid),
                    :code, :title_ar, :title_en, :desc_ar, :desc_en,
                    :cover_url, :is_published, :completion_rule, CAST(:prereq AS uuid),
                    :offline_bundle
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          program_grade_id::text AS program_grade_id,
                          section_id::text AS section_id, subject_id::text AS subject_id,
                          teacher_id::text AS teacher_id, academic_term_id::text AS academic_term_id,
                          code, title_ar, title_en, cover_image_url, is_published,
                          completion_rule, prerequisite_course_id::text AS prerequisite_course_id,
                          offline_bundle_enabled, created_at
                """
            ),
            {
                "campus_id": campus_id,
                "gid": str(payload.program_grade_id),
                "sec_id": str(payload.section_id) if payload.section_id else None,
                "sub_id": str(payload.subject_id),
                "tid": current_user.user_id,
                "term_id": str(payload.academic_term_id),
                "code": payload.code.strip().upper(),
                "title_ar": payload.title_ar.strip(),
                "title_en": payload.title_en.strip(),
                "desc_ar": payload.description_ar,
                "desc_en": payload.description_en,
                "cover_url": cover_url,
                "is_published": payload.is_published,
                "completion_rule": payload.completion_rule,
                "prereq": str(payload.prerequisite_course_id) if payload.prerequisite_course_id else None,
                "offline_bundle": payload.offline_bundle_enabled,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.get("/courses")
async def list_lms_courses(
    program_grade_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    academic_term_id: UUID | None = Query(default=None),
    published_only: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if program_grade_id:
        where.append("c.program_grade_id = CAST(:gid AS uuid)")
        params["gid"] = str(program_grade_id)
    if section_id:
        where.append("c.section_id = CAST(:sec_id AS uuid)")
        params["sec_id"] = str(section_id)
    if academic_term_id:
        where.append("c.academic_term_id = CAST(:term_id AS uuid)")
        params["term_id"] = str(academic_term_id)
    if published_only:
        where.append("c.is_published = TRUE")
    if not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("COALESCE(c.campus_id, pg.campus_id) = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT c.id::text AS id, COALESCE(c.campus_id, pg.campus_id)::text AS campus_id,
                       c.program_grade_id::text AS program_grade_id, pg.code AS grade_code,
                       c.section_id::text AS section_id, c.subject_id::text AS subject_id,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       c.teacher_id::text AS teacher_id, c.academic_term_id::text AS academic_term_id,
                       c.code, c.title_ar, c.title_en, c.cover_image_url, c.is_published,
                       c.completion_rule, c.prerequisite_course_id::text AS prerequisite_course_id,
                       c.offline_bundle_enabled, c.created_at
                FROM lms_courses c
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                JOIN subjects_courses sc ON sc.id = c.subject_id
                WHERE {" AND ".join(where)}
                ORDER BY c.created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@lms_router.patch("/courses/{course_id}")
async def update_lms_course(
    course_id: UUID,
    payload: CourseUpdate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])

    updates = payload.model_dump(exclude_unset=True)
    if "cover_image_url" in updates and updates["cover_image_url"]:
        try:
            updates["cover_image_url"] = validate_lms_media_url(updates["cover_image_url"], tenant.slug)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if "prerequisite_course_id" in updates and str(updates["prerequisite_course_id"]) == str(course_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Course cannot depend on itself.")

    row = (
        await db.execute(
            text(
                """
                UPDATE lms_courses
                SET title_ar = COALESCE(:title_ar, title_ar),
                    title_en = COALESCE(:title_en, title_en),
                    description_ar = COALESCE(:description_ar, description_ar),
                    description_en = COALESCE(:description_en, description_en),
                    cover_image_url = COALESCE(:cover_image_url, cover_image_url),
                    is_published = COALESCE(:is_published, is_published),
                    completion_rule = COALESCE(:completion_rule, completion_rule),
                    prerequisite_course_id = COALESCE(CAST(:prereq AS uuid), prerequisite_course_id),
                    offline_bundle_enabled = COALESCE(:offline_bundle, offline_bundle_enabled),
                    updated_at = NOW()
                WHERE id = CAST(:cid AS uuid)
                RETURNING id::text AS id, code, title_ar, title_en, is_published,
                          completion_rule, offline_bundle_enabled, updated_at
                """
            ),
            {
                "cid": str(course_id),
                "title_ar": updates.get("title_ar"),
                "title_en": updates.get("title_en"),
                "description_ar": updates.get("description_ar"),
                "description_en": updates.get("description_en"),
                "cover_image_url": updates.get("cover_image_url"),
                "is_published": updates.get("is_published"),
                "completion_rule": updates.get("completion_rule"),
                "prereq": str(updates["prerequisite_course_id"]) if updates.get("prerequisite_course_id") else None,
                "offline_bundle": updates.get("offline_bundle_enabled"),
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.delete("/courses/{course_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_lms_course(
    course_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
):
    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])
    await db.execute(text("DELETE FROM lms_courses WHERE id = CAST(:cid AS uuid)"), {"cid": str(course_id)})
    await db.commit()


@lms_router.post("/courses/{course_id}/modules", status_code=status.HTTP_201_CREATED)
async def create_lms_module(
    course_id: UUID,
    payload: ModuleCreate,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])
    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_modules (
                    course_id, sequence_order, title_ar, title_en, summary_ar, summary_en,
                    unlock_at, prerequisite_module_id, is_published
                )
                VALUES (
                    CAST(:cid AS uuid), :seq, :title_ar, :title_en, :sum_ar, :sum_en,
                    :unlock_at, CAST(:prereq AS uuid), :is_published
                )
                RETURNING id::text AS id, course_id::text AS course_id, sequence_order,
                          title_ar, title_en, unlock_at,
                          prerequisite_module_id::text AS prerequisite_module_id,
                          is_published, created_at
                """
            ),
            {
                "cid": str(course_id),
                "seq": payload.sequence_order,
                "title_ar": payload.title_ar.strip(),
                "title_en": payload.title_en.strip(),
                "sum_ar": payload.summary_ar,
                "sum_en": payload.summary_en,
                "unlock_at": payload.unlock_at,
                "prereq": str(payload.prerequisite_module_id) if payload.prerequisite_module_id else None,
                "is_published": payload.is_published,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.get("/courses/{course_id}/modules")
async def list_course_modules(
    course_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])
    modules = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, course_id::text AS course_id, sequence_order,
                       title_ar, title_en, summary_ar, summary_en, unlock_at,
                       prerequisite_module_id::text AS prerequisite_module_id, is_published
                FROM lms_modules
                WHERE course_id = CAST(:cid AS uuid)
                ORDER BY sequence_order ASC
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().all()
    lessons = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, module_id::text AS module_id, sequence_order,
                       title_ar, title_en, lesson_type, content_media_url, external_url,
                       duration_seconds, is_downloadable, is_mandatory, is_published
                FROM lms_lessons
                WHERE course_id = CAST(:cid AS uuid)
                ORDER BY sequence_order ASC
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().all()
    by_mod: dict[str, list[dict[str, Any]]] = {}
    for l in lessons:
        by_mod.setdefault(l["module_id"], []).append(dict(l))
    return [{**dict(m), "lessons": by_mod.get(m["id"], [])} for m in modules]


@lms_router.patch("/modules/{module_id}")
async def update_lms_module(
    module_id: UUID,
    payload: ModuleUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    mod = (
        await db.execute(
            text("SELECT id::text AS id, course_id::text AS course_id FROM lms_modules WHERE id = CAST(:mid AS uuid)"),
            {"mid": str(module_id)},
        )
    ).mappings().first()
    if not mod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found.")
    course = await _resolve_course_with_campus(db, mod["course_id"])
    assert_campus_access(current_user, course["campus_id"])

    upd = payload.model_dump(exclude_unset=True)
    row = (
        await db.execute(
            text(
                """
                UPDATE lms_modules
                SET sequence_order = COALESCE(:seq, sequence_order),
                    title_ar = COALESCE(:title_ar, title_ar),
                    title_en = COALESCE(:title_en, title_en),
                    summary_ar = COALESCE(:sum_ar, summary_ar),
                    summary_en = COALESCE(:sum_en, summary_en),
                    unlock_at = COALESCE(:unlock_at, unlock_at),
                    prerequisite_module_id = COALESCE(CAST(:prereq AS uuid), prerequisite_module_id),
                    is_published = COALESCE(:is_published, is_published),
                    updated_at = NOW()
                WHERE id = CAST(:mid AS uuid)
                RETURNING id::text AS id, sequence_order, title_ar, title_en, is_published, updated_at
                """
            ),
            {
                "mid": str(module_id),
                "seq": upd.get("sequence_order"),
                "title_ar": upd.get("title_ar"),
                "title_en": upd.get("title_en"),
                "sum_ar": upd.get("summary_ar"),
                "sum_en": upd.get("summary_en"),
                "unlock_at": upd.get("unlock_at"),
                "prereq": str(upd["prerequisite_module_id"]) if upd.get("prerequisite_module_id") else None,
                "is_published": upd.get("is_published"),
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.delete("/modules/{module_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_lms_module(
    module_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
):
    mod = (
        await db.execute(
            text("SELECT course_id::text AS course_id FROM lms_modules WHERE id = CAST(:mid AS uuid)"),
            {"mid": str(module_id)},
        )
    ).mappings().first()
    if not mod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found.")
    course = await _resolve_course_with_campus(db, mod["course_id"])
    assert_campus_access(current_user, course["campus_id"])
    await db.execute(text("DELETE FROM lms_modules WHERE id = CAST(:mid AS uuid)"), {"mid": str(module_id)})
    await db.commit()


@lms_router.post("/modules/{module_id}/lessons", status_code=status.HTTP_201_CREATED)
async def create_lms_lesson(
    module_id: UUID,
    payload: LessonCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    mod = (
        await db.execute(
            text("SELECT id::text AS id, course_id::text AS course_id FROM lms_modules WHERE id = CAST(:mid AS uuid)"),
            {"mid": str(module_id)},
        )
    ).mappings().first()
    if not mod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found.")
    course = await _resolve_course_with_campus(db, mod["course_id"])
    assert_campus_access(current_user, course["campus_id"])

    media_url = payload.content_media_url
    external_url = payload.external_url
    try:
        if media_url:
            media_url = validate_lms_media_url(media_url, tenant.slug)
        if external_url:
            external_url = VideoProviderAdapter.validate_external_url("CUSTOM_URL", external_url)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_lessons (
                    module_id, course_id, sequence_order, title_ar, title_en, lesson_type,
                    content_media_url, external_url, body_html_ar, body_html_en,
                    duration_seconds, is_downloadable, transcript_ar, transcript_en,
                    is_mandatory, is_published
                )
                VALUES (
                    CAST(:mid AS uuid), CAST(:cid AS uuid), :seq, :title_ar, :title_en, :ltype,
                    :media_url, :ext_url, :body_ar, :body_en, :dur, :dl, :tr_ar, :tr_en, :mand, :pub
                )
                RETURNING id::text AS id, module_id::text AS module_id, course_id::text AS course_id,
                          sequence_order, title_ar, title_en, lesson_type, content_media_url,
                          external_url, duration_seconds, is_downloadable, is_mandatory, is_published
                """
            ),
            {
                "mid": str(module_id),
                "cid": mod["course_id"],
                "seq": payload.sequence_order,
                "title_ar": payload.title_ar.strip(),
                "title_en": payload.title_en.strip(),
                "ltype": payload.lesson_type,
                "media_url": media_url,
                "ext_url": external_url,
                "body_ar": payload.body_html_ar,
                "body_en": payload.body_html_en,
                "dur": payload.duration_seconds,
                "dl": payload.is_downloadable,
                "tr_ar": payload.transcript_ar,
                "tr_en": payload.transcript_en,
                "mand": payload.is_mandatory,
                "pub": payload.is_published,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.patch("/lessons/{lesson_id}")
async def update_lms_lesson(
    lesson_id: UUID,
    payload: LessonUpdate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT course_id::text AS course_id FROM lms_lessons WHERE id = CAST(:lid AS uuid)"),
            {"lid": str(lesson_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found.")
    course = await _resolve_course_with_campus(db, existing["course_id"])
    assert_campus_access(current_user, course["campus_id"])

    upd = payload.model_dump(exclude_unset=True)
    try:
        if upd.get("content_media_url"):
            upd["content_media_url"] = validate_lms_media_url(upd["content_media_url"], tenant.slug)
        if upd.get("external_url"):
            upd["external_url"] = VideoProviderAdapter.validate_external_url("CUSTOM_URL", upd["external_url"])
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                UPDATE lms_lessons
                SET sequence_order = COALESCE(:seq, sequence_order),
                    title_ar = COALESCE(:title_ar, title_ar),
                    title_en = COALESCE(:title_en, title_en),
                    content_media_url = COALESCE(:media_url, content_media_url),
                    external_url = COALESCE(:ext_url, external_url),
                    duration_seconds = COALESCE(:dur, duration_seconds),
                    is_downloadable = COALESCE(:dl, is_downloadable),
                    is_mandatory = COALESCE(:mand, is_mandatory),
                    is_published = COALESCE(:pub, is_published),
                    updated_at = NOW()
                WHERE id = CAST(:lid AS uuid)
                RETURNING id::text AS id, sequence_order, title_ar, title_en,
                          content_media_url, external_url, is_downloadable, is_published
                """
            ),
            {
                "lid": str(lesson_id),
                "seq": upd.get("sequence_order"),
                "title_ar": upd.get("title_ar"),
                "title_en": upd.get("title_en"),
                "media_url": upd.get("content_media_url"),
                "ext_url": upd.get("external_url"),
                "dur": upd.get("duration_seconds"),
                "dl": upd.get("is_downloadable"),
                "mand": upd.get("is_mandatory"),
                "pub": upd.get("is_published"),
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.delete("/lessons/{lesson_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_lms_lesson(
    lesson_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
):
    existing = (
        await db.execute(
            text("SELECT course_id::text AS course_id FROM lms_lessons WHERE id = CAST(:lid AS uuid)"),
            {"lid": str(lesson_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found.")
    course = await _resolve_course_with_campus(db, existing["course_id"])
    assert_campus_access(current_user, course["campus_id"])
    await db.execute(text("DELETE FROM lms_lessons WHERE id = CAST(:lid AS uuid)"), {"lid": str(lesson_id)})
    await db.commit()


@lms_router.post("/lessons/{lesson_id}/media", status_code=status.HTTP_201_CREATED)
async def upload_lesson_media(
    lesson_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Safely stores lesson media inside tenant-confined MEDIA_ROOT/<slug>/lms/ using extension allowlist."""
    existing = (
        await db.execute(
            text("SELECT course_id::text AS course_id FROM lms_lessons WHERE id = CAST(:lid AS uuid)"),
            {"lid": str(lesson_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found.")
    course = await _resolve_course_with_campus(db, existing["course_id"])
    assert_campus_access(current_user, course["campus_id"])

    orig_name = Path(file.filename or "lesson.pdf").name
    ext = Path(orig_name).suffix.lower()
    if ext not in LESSON_MEDIA_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported lesson media extension '{ext}'.",
        )
    raw_bytes = await file.read()
    if len(raw_bytes) > MAX_SUBMISSION_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Media file exceeds 15 MB upload limit.",
        )

    safe_slug = "".join(ch for ch in tenant.slug if ch.isalnum() or ch in {"-", "_"}) or "tenant"
    base_dir = (MEDIA_ROOT / safe_slug / "lms" / "lessons").resolve()
    if not base_dir.is_relative_to(MEDIA_ROOT):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid media storage path.")
    base_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"{uuid4().hex}{ext}"
    dest_path = (base_dir / stored_name).resolve()
    if not dest_path.is_relative_to(base_dir):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid destination path.")

    dest_path.write_bytes(raw_bytes)
    public_url = validate_lms_media_url(f"/media/{safe_slug}/lms/lessons/{stored_name}", safe_slug)
    checksum = hashlib.sha256(raw_bytes).hexdigest()

    await db.execute(
        text("UPDATE lms_lessons SET content_media_url = :url, updated_at = NOW() WHERE id = CAST(:lid AS uuid)"),
        {"url": public_url, "lid": str(lesson_id)},
    )
    await db.commit()
    return {
        "lesson_id": str(lesson_id),
        "content_media_url": public_url,
        "size_bytes": len(raw_bytes),
        "checksum_sha256": checksum,
    }


@lms_router.post("/lessons/{lesson_id}/progress")
async def upsert_lesson_progress(
    lesson_id: UUID,
    payload: LessonProgressUpsert,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Idempotently records watched_seconds and computes course completion percentage."""
    lesson = (
        await db.execute(
            text("SELECT id::text AS id, course_id::text AS course_id FROM lms_lessons WHERE id = CAST(:lid AS uuid)"),
            {"lid": str(lesson_id)},
        )
    ).mappings().first()
    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found.")

    student_id = await _resolve_student_id_for_user(db, current_user.user_id)
    prev = (
        await db.execute(
            text(
                """
                SELECT status FROM lms_lesson_progress
                WHERE lesson_id = CAST(:lid AS uuid) AND student_id = CAST(:sid AS uuid)
                """
            ),
            {"lid": str(lesson_id), "sid": student_id},
        )
    ).scalar_one_or_none()
    if prev:
        try:
            validate_lesson_progress_transition(prev, payload.status)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    now_utc = datetime.now(_tz.utc)
    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_lesson_progress (
                    lesson_id, course_id, student_id, status,
                    watched_seconds, last_position_seconds, completed_at, updated_at
                )
                VALUES (
                    CAST(:lid AS uuid), CAST(:cid AS uuid), CAST(:sid AS uuid), :st,
                    :watched, :pos, CASE WHEN :st = 'COMPLETED' THEN :now_ts ELSE NULL END, :now_ts
                )
                ON CONFLICT (lesson_id, student_id) DO UPDATE
                SET status = EXCLUDED.status,
                    watched_seconds = GREATEST(lms_lesson_progress.watched_seconds, EXCLUDED.watched_seconds),
                    last_position_seconds = EXCLUDED.last_position_seconds,
                    completed_at = COALESCE(lms_lesson_progress.completed_at, EXCLUDED.completed_at),
                    updated_at = EXCLUDED.updated_at
                RETURNING id::text AS id, lesson_id::text AS lesson_id, course_id::text AS course_id,
                          student_id::text AS student_id, status, watched_seconds,
                          last_position_seconds, completed_at, updated_at
                """
            ),
            {
                "lid": str(lesson_id),
                "cid": lesson["course_id"],
                "sid": student_id,
                "st": payload.status,
                "watched": payload.watched_seconds,
                "pos": payload.last_position_seconds,
                "now_ts": now_utc,
            },
        )
    ).mappings().one()

    totals = (
        await db.execute(
            text(
                """
                SELECT
                    COUNT(*) FILTER (WHERE l.is_mandatory = TRUE) AS total_mandatory,
                    COUNT(*) FILTER (WHERE l.is_mandatory = TRUE AND p.status = 'COMPLETED') AS completed_mandatory
                FROM lms_lessons l
                LEFT JOIN lms_lesson_progress p
                  ON p.lesson_id = l.id AND p.student_id = CAST(:sid AS uuid)
                WHERE l.course_id = CAST(:cid AS uuid) AND l.is_published = TRUE
                """
            ),
            {"cid": lesson["course_id"], "sid": student_id},
        )
    ).mappings().one()
    pct = compute_course_progress_percentage(
        total_mandatory_lessons=int(totals["total_mandatory"] or 0),
        completed_mandatory_lessons=int(totals["completed_mandatory"] or 0),
    )
    await db.commit()
    return {**dict(row), "course_completion_pct": float(pct)}


# ------------------------------------------------------------------
# 4.2 Question Bank, Randomized Assessments, Timed Attempts & Gradebook Sync
# ------------------------------------------------------------------
@lms_router.post("/question-bank", status_code=status.HTTP_201_CREATED)
async def create_question_bank_item(
    payload: QuestionBankCreate,
    current_user: AuthenticatedUser = Depends(require_permission("lms.assessments.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.campus_id:
        assert_campus_access(current_user, str(payload.campus_id))
    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_question_bank (
                    campus_id, subject_id, program_grade_id, author_id,
                    topic, bloom_level, difficulty, question_type,
                    prompt_ar, prompt_en, options_json, correct_answer_json,
                    explanation_ar, explanation_en, default_points
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:sub_id AS uuid), CAST(:gid AS uuid), CAST(:uid AS uuid),
                    :topic, :bloom, :diff, :qtype, :p_ar, :p_en,
                    CAST(:opts AS jsonb), CAST(:ans AS jsonb), :exp_ar, :exp_en, :pts
                )
                RETURNING id::text AS id, subject_id::text AS subject_id, topic,
                          bloom_level, difficulty, question_type, default_points, created_at
                """
            ),
            {
                "cid": str(payload.campus_id) if payload.campus_id else None,
                "sub_id": str(payload.subject_id),
                "gid": str(payload.program_grade_id) if payload.program_grade_id else None,
                "uid": current_user.user_id,
                "topic": payload.topic.strip(),
                "bloom": payload.bloom_level,
                "diff": payload.difficulty,
                "qtype": payload.question_type,
                "p_ar": payload.prompt_ar.strip(),
                "p_en": payload.prompt_en.strip(),
                "opts": json.dumps(payload.options_json, ensure_ascii=False),
                "ans": json.dumps(payload.correct_answer_json, ensure_ascii=False),
                "exp_ar": payload.explanation_ar,
                "exp_en": payload.explanation_en,
                "pts": str(payload.default_points),
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.get("/question-bank")
async def list_question_bank(
    subject_id: UUID | None = Query(default=None),
    bloom_level: str | None = Query(default=None),
    difficulty: str | None = Query(default=None),
    question_type: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("lms.assessments.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["is_active = TRUE"]
    params: dict[str, Any] = {}
    if subject_id:
        where.append("subject_id = CAST(:sub_id AS uuid)")
        params["sub_id"] = str(subject_id)
    if bloom_level:
        where.append("bloom_level = :bloom")
        params["bloom"] = bloom_level.upper()
    if difficulty:
        where.append("difficulty = :diff")
        params["diff"] = difficulty.upper()
    if question_type:
        where.append("question_type = :qtype")
        params["qtype"] = question_type.upper()
    if not current_user.has_all_campus_access and current_user.campus_ids:
        where.append("(campus_id IS NULL OR campus_id = ANY(CAST(:allowed AS uuid[])))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, subject_id::text AS subject_id, topic, bloom_level,
                       difficulty, question_type, prompt_ar, prompt_en, options_json,
                       default_points, created_at
                FROM lms_question_bank
                WHERE {" AND ".join(where)}
                ORDER BY created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@lms_router.post("/assessments", status_code=status.HTTP_201_CREATED)
async def create_lms_assessment(
    payload: AssessmentCreate,
    current_user: AuthenticatedUser = Depends(require_permission("lms.assessments.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _resolve_course_with_campus(db, str(payload.course_id))
    assert_campus_access(current_user, course["campus_id"])
    if payload.pass_score > payload.max_score:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="pass_score cannot exceed max_score.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_assessments (
                    course_id, module_id, exam_id, created_by, title_ar, title_en,
                    assessment_type, question_items_json, time_limit_minutes, max_attempts,
                    shuffle_questions, shuffle_options, max_score, pass_score,
                    show_answers_after, available_from, available_until, is_published
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:mid AS uuid), CAST(:eid AS uuid), CAST(:uid AS uuid),
                    :t_ar, :t_en, :atype, CAST(:qitems AS jsonb), :tlim, :max_att,
                    :sq, :so, :max_sc, :pass_sc, :show_after, :avail_from, :avail_until, :pub
                )
                RETURNING id::text AS id, course_id::text AS course_id, exam_id::text AS exam_id,
                          title_ar, title_en, assessment_type, time_limit_minutes, max_attempts,
                          shuffle_questions, shuffle_options, max_score, pass_score, is_published
                """
            ),
            {
                "cid": str(payload.course_id),
                "mid": str(payload.module_id) if payload.module_id else None,
                "eid": str(payload.exam_id) if payload.exam_id else None,
                "uid": current_user.user_id,
                "t_ar": payload.title_ar.strip(),
                "t_en": payload.title_en.strip(),
                "atype": payload.assessment_type,
                "qitems": json.dumps(payload.question_items_json, ensure_ascii=False),
                "tlim": payload.time_limit_minutes,
                "max_att": payload.max_attempts,
                "sq": payload.shuffle_questions,
                "so": payload.shuffle_options,
                "max_sc": str(payload.max_score),
                "pass_sc": str(payload.pass_score),
                "show_after": payload.show_answers_after,
                "avail_from": payload.available_from,
                "avail_until": payload.available_until,
                "pub": payload.is_published,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.post("/assessments/{assessment_id}/attempts/start", status_code=status.HTTP_201_CREATED)
async def start_assessment_attempt(
    assessment_id: UUID,
    payload: StartAttemptPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.quizzes.attempt")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Starts an idempotent, server-timed, randomized assessment attempt for the authenticated student."""
    try:
        idem_key = validate_idempotency_key(str(payload.idempotency_key))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    student_id = await _resolve_student_id_for_user(db, current_user.user_id)
    existing_idem = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, assessment_id::text AS assessment_id,
                       student_id::text AS student_id, attempt_number, status, started_at
                FROM lms_assessment_attempts
                WHERE idempotency_key = CAST(:ikey AS uuid)
                LIMIT 1
                """
            ),
            {"ikey": str(idem_key)},
        )
    ).mappings().first()
    if existing_idem:
        try:
            assert_attempt_owner(
                attempt_student_id=existing_idem["student_id"],
                caller_student_id=student_id,
                caller_permissions=current_user.permissions,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        return {**dict(existing_idem), "idempotent_replay": True}

    assessment = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.course_id::text AS course_id,
                       a.question_items_json, a.time_limit_minutes, a.max_attempts,
                       a.shuffle_questions, a.shuffle_options, a.available_from,
                       a.available_until, a.is_published
                FROM lms_assessments a
                WHERE a.id = CAST(:aid AS uuid)
                LIMIT 1
                """
            ),
            {"aid": str(assessment_id)},
        )
    ).mappings().first()
    if not assessment or not assessment["is_published"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Published assessment not found.")

    prior_count = (
        await db.execute(
            text(
                """
                SELECT COUNT(*) FROM lms_assessment_attempts
                WHERE assessment_id = CAST(:aid AS uuid) AND student_id = CAST(:sid AS uuid)
                """
            ),
            {"aid": str(assessment_id), "sid": student_id},
        )
    ).scalar_one()

    try:
        attempt_no = validate_attempt_start(
            existing_attempts_count=int(prior_count),
            max_attempts=int(assessment["max_attempts"]),
            available_from=assessment["available_from"],
            available_until=assessment["available_until"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_assessment_attempts (
                    assessment_id, student_id, attempt_number, idempotency_key, status
                )
                VALUES (
                    CAST(:aid AS uuid), CAST(:sid AS uuid), :att_no, CAST(:ikey AS uuid), 'IN_PROGRESS'
                )
                RETURNING id::text AS id, assessment_id::text AS assessment_id,
                          student_id::text AS student_id, attempt_number, status, started_at
                """
            ),
            {
                "aid": str(assessment_id),
                "sid": student_id,
                "att_no": attempt_no,
                "ikey": str(idem_key),
            },
        )
    ).mappings().one()

    q_refs = assessment["question_items_json"] or []
    q_ids = [str(item.get("question_id")) for item in q_refs if isinstance(item, dict) and item.get("question_id")]
    questions_sanitized: list[dict[str, Any]] = []
    if q_ids:
        q_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, question_type, prompt_ar, prompt_en,
                           options_json, default_points
                    FROM lms_question_bank
                    WHERE id = ANY(CAST(:qids AS uuid[]))
                    """
                ),
                {"qids": q_ids},
            )
        ).mappings().all()
        questions_sanitized = select_randomized_questions(
            [dict(r) for r in q_rows],
            shuffle_questions=bool(assessment["shuffle_questions"]),
            shuffle_options=bool(assessment["shuffle_options"]),
            seed_key=f"{row['id']}:{student_id}",
        )

    await db.commit()
    return {
        **dict(row),
        "time_limit_minutes": assessment["time_limit_minutes"],
        "questions": questions_sanitized,
    }


@lms_router.post("/attempts/{attempt_id}/save-answer")
async def save_assessment_attempt_answer(
    attempt_id: UUID,
    payload: SaveAnswerPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.quizzes.attempt")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    student_id = await _resolve_student_id_for_user(db, current_user.user_id)
    att = (
        await db.execute(
            text(
                """
                SELECT att.id::text AS id, att.student_id::text AS student_id, att.status,
                       att.started_at, att.answers_json, a.time_limit_minutes
                FROM lms_assessment_attempts att
                JOIN lms_assessments a ON a.id = att.assessment_id
                WHERE att.id = CAST(:att_id AS uuid)
                LIMIT 1
                """
            ),
            {"att_id": str(attempt_id)},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found.")
    try:
        assert_attempt_owner(
            attempt_student_id=att["student_id"],
            caller_student_id=student_id,
            caller_permissions=current_user.permissions,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if att["status"] != "IN_PROGRESS":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt is no longer in progress.")

    try:
        remaining = validate_attempt_timer(
            started_at=att["started_at"],
            time_limit_minutes=att["time_limit_minutes"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    merged_answers = {**(att["answers_json"] or {}), **payload.answers_json}
    row = (
        await db.execute(
            text(
                """
                UPDATE lms_assessment_attempts
                SET answers_json = CAST(:ans AS jsonb), updated_at = NOW()
                WHERE id = CAST(:att_id AS uuid)
                RETURNING id::text AS id, status, updated_at
                """
            ),
            {"att_id": str(attempt_id), "ans": json.dumps(merged_answers, ensure_ascii=False)},
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "remaining_seconds": remaining}


@lms_router.post("/attempts/{attempt_id}/submit")
async def submit_assessment_attempt(
    attempt_id: UUID,
    payload: SubmitAttemptPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.quizzes.attempt")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    student_id = await _resolve_student_id_for_user(db, current_user.user_id)
    att = (
        await db.execute(
            text(
                """
                SELECT att.id::text AS id, att.assessment_id::text AS assessment_id,
                       att.student_id::text AS student_id, att.status, att.started_at,
                       att.answers_json, a.question_items_json, a.time_limit_minutes
                FROM lms_assessment_attempts att
                JOIN lms_assessments a ON a.id = att.assessment_id
                WHERE att.id = CAST(:att_id AS uuid)
                FOR UPDATE
                """
            ),
            {"att_id": str(attempt_id)},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found.")
    try:
        assert_attempt_owner(
            attempt_student_id=att["student_id"],
            caller_student_id=student_id,
            caller_permissions=current_user.permissions,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    if att["status"] != "IN_PROGRESS":
        return {"id": att["id"], "status": att["status"], "idempotent_replay": True}

    try:
        validate_attempt_timer(started_at=att["started_at"], time_limit_minutes=att["time_limit_minutes"])
        validate_assessment_attempt_transition(att["status"], "SUBMITTED")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    final_answers = {**(att["answers_json"] or {}), **(payload.answers_json or {})}
    q_refs = att["question_items_json"] or []
    pts_map = {str(x["question_id"]): x.get("points") for x in q_refs if isinstance(x, dict) and x.get("question_id")}
    q_rows = (
        (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, question_type, correct_answer_json, default_points
                    FROM lms_question_bank
                    WHERE id = ANY(CAST(:qids AS uuid[]))
                    """
                ),
                {"qids": list(pts_map.keys())},
            )
        ).mappings().all()
        if pts_map
        else []
    )
    questions_for_grading = [
        {**dict(r), "points": pts_map.get(r["id"]) or r["default_points"]}
        for r in q_rows
    ]
    graded = grade_attempt_with_manual_queue(
        questions_for_grading,
        final_answers,
        manual_queue_short_answer=payload.manual_queue_short_answer,
    )
    next_status = validate_assessment_attempt_transition("SUBMITTED", graded["status"])
    row = (
        await db.execute(
            text(
                """
                UPDATE lms_assessment_attempts
                SET status = :st,
                    answers_json = CAST(:ans AS jsonb),
                    grading_breakdown_json = CAST(:brk AS jsonb),
                    submitted_at = NOW(),
                    raw_score = :raw_sc,
                    final_score = CASE WHEN :st = 'AUTO_GRADED' THEN :raw_sc ELSE NULL END,
                    graded_at = CASE WHEN :st = 'AUTO_GRADED' THEN NOW() ELSE NULL END,
                    updated_at = NOW()
                WHERE id = CAST(:att_id AS uuid)
                RETURNING id::text AS id, status, raw_score, final_score, submitted_at, graded_at
                """
            ),
            {
                "att_id": str(attempt_id),
                "st": next_status,
                "ans": json.dumps(final_answers, ensure_ascii=False),
                "brk": json.dumps(graded["breakdown"], ensure_ascii=False),
                "raw_sc": str(graded["raw_score"]),
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "needs_manual_review": graded["needs_manual_review"],
        "manual_review_question_ids": graded["manual_review_question_ids"],
    }


@lms_router.get("/assessments/{assessment_id}/manual-grading-queue")
async def list_manual_grading_queue(
    assessment_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.submissions.grade")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    a_row = (
        await db.execute(
            text("SELECT course_id::text AS course_id FROM lms_assessments WHERE id = CAST(:aid AS uuid)"),
            {"aid": str(assessment_id)},
        )
    ).mappings().first()
    if not a_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assessment not found.")
    course = await _resolve_course_with_campus(db, a_row["course_id"])
    assert_campus_access(current_user, course["campus_id"])

    rows = (
        await db.execute(
            text(
                """
                SELECT att.id::text AS id, att.student_id::text AS student_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       att.status, att.raw_score, att.answers_json,
                       att.grading_breakdown_json, att.submitted_at
                FROM lms_assessment_attempts att
                JOIN students s ON s.id = att.student_id
                WHERE att.assessment_id = CAST(:aid AS uuid)
                  AND att.status = 'MANUAL_REVIEW_REQUIRED'
                ORDER BY att.submitted_at ASC
                """
            ),
            {"aid": str(assessment_id)},
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@lms_router.patch("/attempts/{attempt_id}/grade")
async def manual_grade_assessment_attempt(
    attempt_id: UUID,
    payload: ManualGradeAttemptPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.submissions.grade")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    att = (
        await db.execute(
            text(
                """
                SELECT att.id::text AS id, att.status, a.course_id::text AS course_id,
                       a.max_score, a.title_en, a.title_ar
                FROM lms_assessment_attempts att
                JOIN lms_assessments a ON a.id = att.assessment_id
                WHERE att.id = CAST(:att_id AS uuid)
                FOR UPDATE
                """
            ),
            {"att_id": str(attempt_id)},
        )
    ).mappings().first()
    if not att:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found.")
    course = await _resolve_course_with_campus(db, att["course_id"])
    assert_campus_access(current_user, course["campus_id"])
    if payload.final_score > _Decimal(str(att["max_score"])):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="final_score exceeds max_score.")

    try:
        next_status = validate_assessment_attempt_transition(att["status"], "GRADED")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                UPDATE lms_assessment_attempts
                SET status = :st,
                    final_score = :fsc,
                    instructor_feedback = :fb,
                    graded_by = CAST(:uid AS uuid),
                    graded_at = NOW(),
                    updated_at = NOW()
                WHERE id = CAST(:att_id AS uuid)
                RETURNING id::text AS id, status, final_score, instructor_feedback, graded_at
                """
            ),
            {
                "att_id": str(attempt_id),
                "st": next_status,
                "fsc": str(payload.final_score),
                "fb": payload.instructor_feedback,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()

    if payload.notify_student_recipient:
        await enqueue_lms_event_notification(
            db,
            event_code="ASSESSMENT_GRADED",
            channel=payload.notify_channel,
            recipient=payload.notify_student_recipient,
            locale="ar",
            variables={
                "assessment_title": att["title_ar"] or att["title_en"],
                "score": str(payload.final_score),
                "max_score": str(att["max_score"]),
            },
        )
    await db.commit()
    return dict(row)


@lms_router.post("/assignments", status_code=status.HTTP_201_CREATED)
async def create_lms_assignment(
    payload: AssignmentCreate,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _resolve_course_with_campus(db, str(payload.course_id))
    assert_campus_access(current_user, course["campus_id"])
    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_assignments (
                    course_id, module_id, lesson_id, exam_id, created_by,
                    title_ar, title_en, instructions_ar, instructions_en,
                    rubric_criteria_json, max_score, due_at, late_policy,
                    late_penalty_pct_per_day, max_late_days, allow_resubmission,
                    plagiarism_check_enabled, is_published
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:mid AS uuid), CAST(:lid AS uuid), CAST(:eid AS uuid),
                    CAST(:uid AS uuid), :t_ar, :t_en, :i_ar, :i_en, CAST(:rub AS jsonb),
                    :max_sc, :due_at, :lpol, :lpen, :max_ld, :resub, :plag, :pub
                )
                RETURNING id::text AS id, course_id::text AS course_id, exam_id::text AS exam_id,
                          title_ar, title_en, max_score, due_at, late_policy, is_published
                """
            ),
            {
                "cid": str(payload.course_id),
                "mid": str(payload.module_id) if payload.module_id else None,
                "lid": str(payload.lesson_id) if payload.lesson_id else None,
                "eid": str(payload.exam_id) if payload.exam_id else None,
                "uid": current_user.user_id,
                "t_ar": payload.title_ar.strip(),
                "t_en": payload.title_en.strip(),
                "i_ar": payload.instructions_ar,
                "i_en": payload.instructions_en,
                "rub": json.dumps(payload.rubric_criteria_json, ensure_ascii=False),
                "max_sc": str(payload.max_score),
                "due_at": payload.due_at,
                "lpol": payload.late_policy,
                "lpen": str(payload.late_penalty_pct_per_day),
                "max_ld": payload.max_late_days,
                "resub": payload.allow_resubmission,
                "plag": payload.plagiarism_check_enabled,
                "pub": payload.is_published,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.post("/assignments/{assignment_id}/submissions", status_code=status.HTTP_201_CREATED)
async def submit_lms_assignment(
    assignment_id: UUID,
    payload: AssignmentSubmissionPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.assignments.submit")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    asgn = (
        await db.execute(
            text("SELECT id::text AS id, due_at, late_policy, max_late_days, allow_resubmission FROM lms_assignments WHERE id = CAST(:aid AS uuid)"),
            {"aid": str(assignment_id)},
        )
    ).mappings().first()
    if not asgn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found.")
    student_id = await _resolve_student_id_for_user(db, current_user.user_id)

    media_url = payload.file_media_url
    if media_url:
        try:
            media_url = validate_lms_media_url(media_url, tenant.slug)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    prev = (
        await db.execute(
            text(
                """
                SELECT version_number, status FROM lms_assignment_submissions
                WHERE assignment_id = CAST(:aid AS uuid) AND student_id = CAST(:sid AS uuid)
                ORDER BY version_number DESC LIMIT 1
                """
            ),
            {"aid": str(assignment_id), "sid": student_id},
        )
    ).mappings().first()
    if prev:
        if not asgn["allow_resubmission"] and prev["status"] in {"SUBMITTED", "GRADED"}:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Resubmission is disabled.")
        try:
            validate_assignment_submission_transition(prev["status"], payload.status)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    ver = int(prev["version_number"]) + 1 if prev else 1
    now_utc = datetime.now(_tz.utc)
    is_late = now_utc > asgn["due_at"]
    if is_late and asgn["late_policy"] == "REJECT_LATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Late submissions are rejected.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_assignment_submissions (
                    assignment_id, student_id, version_number, status,
                    submission_text, file_media_url, is_late, submitted_at
                )
                VALUES (
                    CAST(:aid AS uuid), CAST(:sid AS uuid), :ver, :st,
                    :txt, :murl, :late, CASE WHEN :st <> 'DRAFT' THEN :now_ts ELSE NULL END
                )
                RETURNING id::text AS id, version_number, status, is_late, submitted_at
                """
            ),
            {
                "aid": str(assignment_id),
                "sid": student_id,
                "ver": ver,
                "st": payload.status,
                "txt": payload.submission_text,
                "murl": media_url,
                "late": is_late,
                "now_ts": now_utc,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.patch("/assignment-submissions/{submission_id}/grade")
async def grade_lms_assignment_submission(
    submission_id: UUID,
    payload: GradeAssignmentPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.submissions.grade")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sub = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.status, s.submitted_at, a.course_id::text AS course_id,
                       a.due_at, a.max_score, a.late_policy, a.late_penalty_pct_per_day, a.max_late_days
                FROM lms_assignment_submissions s
                JOIN lms_assignments a ON a.id = s.assignment_id
                WHERE s.id = CAST(:sub_id AS uuid)
                FOR UPDATE
                """
            ),
            {"sub_id": str(submission_id)},
        )
    ).mappings().first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment submission not found.")
    course = await _resolve_course_with_campus(db, sub["course_id"])
    assert_campus_access(current_user, course["campus_id"])

    try:
        next_status = validate_assignment_submission_transition(sub["status"], "GRADED")
        late_eval = compute_late_assignment_score(
            raw_score=payload.raw_score,
            due_at=sub["due_at"],
            submitted_at=sub["submitted_at"] or datetime.now(_tz.utc),
            late_policy=sub["late_policy"],
            late_penalty_pct_per_day=_Decimal(str(sub["late_penalty_pct_per_day"])),
            max_late_days=int(sub["max_late_days"]),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                UPDATE lms_assignment_submissions
                SET status = :st,
                    rubric_scores_json = CAST(:rub AS jsonb),
                    is_late = :late,
                    late_days = :ldays,
                    raw_score = :raw_sc,
                    final_score = :fin_sc,
                    instructor_feedback = :fb,
                    graded_by = CAST(:uid AS uuid),
                    graded_at = NOW(),
                    updated_at = NOW()
                WHERE id = CAST(:sub_id AS uuid)
                RETURNING id::text AS id, status, is_late, late_days, raw_score, final_score, graded_at
                """
            ),
            {
                "sub_id": str(submission_id),
                "st": next_status,
                "rub": json.dumps(payload.rubric_scores_json, ensure_ascii=False),
                "late": late_eval.is_late,
                "ldays": late_eval.late_days,
                "raw_sc": str(payload.raw_score),
                "fin_sc": str(late_eval.final_score),
                "fb": payload.instructor_feedback,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.post("/gradebook-sync")
async def sync_lms_grades_to_exam_results(
    payload: GradebookSyncPayload,
    current_user: AuthenticatedUser = Depends(require_permission("academics.marks.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Syncs graded LMS assessments or assignments into `exam_results` with Maker-Checker publication gate."""
    if payload.source_type == "ASSESSMENT":
        src = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, course_id::text AS course_id, exam_id::text AS exam_id, max_score
                    FROM lms_assessments WHERE id = CAST(:sid AS uuid)
                    """
                ),
                {"sid": str(payload.source_id)},
            )
        ).mappings().first()
        score_rows = (
            await db.execute(
                text(
                    """
                    SELECT student_id::text AS student_id, MAX(COALESCE(final_score, raw_score)) AS best_score
                    FROM lms_assessment_attempts
                    WHERE assessment_id = CAST(:sid AS uuid) AND status IN ('AUTO_GRADED', 'GRADED')
                    GROUP BY student_id
                    """
                ),
                {"sid": str(payload.source_id)},
            )
        ).mappings().all()
    else:
        src = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, course_id::text AS course_id, exam_id::text AS exam_id, max_score
                    FROM lms_assignments WHERE id = CAST(:sid AS uuid)
                    """
                ),
                {"sid": str(payload.source_id)},
            )
        ).mappings().first()
        score_rows = (
            await db.execute(
                text(
                    """
                    SELECT student_id::text AS student_id, MAX(final_score) AS best_score
                    FROM lms_assignment_submissions
                    WHERE assignment_id = CAST(:sid AS uuid) AND status = 'GRADED' AND final_score IS NOT NULL
                    GROUP BY student_id
                    """
                ),
                {"sid": str(payload.source_id)},
            )
        ).mappings().all()

    if not src:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="LMS grading source not found.")
    course = await _resolve_course_with_campus(db, src["course_id"])
    assert_campus_access(current_user, course["campus_id"])

    target_exam_id = str(payload.exam_id) if payload.exam_id else src["exam_id"]
    if not target_exam_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target exam_id is required to sync LMS scores into exam_results.",
        )

    exam_max = (
        await db.execute(
            text("SELECT max_marks FROM exams WHERE id = CAST(:eid AS uuid)"),
            {"eid": target_exam_id},
        )
    ).scalar_one_or_none()
    if exam_max is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target exam not found.")

    synced_count = 0
    for sr in score_rows:
        if sr["best_score"] is None:
            continue
        entry = build_gradebook_sync_entry(
            score=_Decimal(str(sr["best_score"])),
            max_score=_Decimal(str(src["max_score"])),
            exam_max_marks=_Decimal(str(exam_max)),
            require_maker_checker=payload.require_maker_checker,
        )
        await db.execute(
            text(
                """
                INSERT INTO exam_results (
                    exam_id, student_id, marks_obtained, grade_letter, gpa_points,
                    remarks, is_approved, entered_by, updated_at
                )
                VALUES (
                    CAST(:eid AS uuid), CAST(:sid AS uuid), :marks, :letter, :gpa,
                    :remarks, :approved, CAST(:uid AS uuid), NOW()
                )
                ON CONFLICT (exam_id, student_id) DO UPDATE
                SET marks_obtained = EXCLUDED.marks_obtained,
                    grade_letter = EXCLUDED.grade_letter,
                    gpa_points = EXCLUDED.gpa_points,
                    remarks = EXCLUDED.remarks,
                    is_approved = EXCLUDED.is_approved,
                    entered_by = EXCLUDED.entered_by,
                    updated_at = NOW()
                """
            ),
            {
                "eid": target_exam_id,
                "sid": sr["student_id"],
                "marks": str(entry.marks_obtained),
                "letter": entry.grade_letter,
                "gpa": str(entry.gpa_points),
                "remarks": f"Synced from LMS {payload.source_type} ({payload.source_id})",
                "approved": entry.is_approved,
                "uid": current_user.user_id,
            },
        )
        synced_count += 1

    approval_request_id: str | None = None
    if payload.require_maker_checker and synced_count > 0:
        approval_request_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO approval_requests (
                        campus_id, request_type, target_table, target_id,
                        payload_json, reason, status, requested_by
                    )
                    VALUES (
                        CAST(:cid AS uuid), 'LMS_GRADEBOOK_PUBLISH', 'exams', CAST(:eid AS uuid),
                        CAST(:pjson AS jsonb), :reason, 'PENDING', CAST(:uid AS uuid)
                    )
                    RETURNING id::text
                    """
                ),
                {
                    "cid": course["campus_id"],
                    "eid": target_exam_id,
                    "pjson": json.dumps(
                        {
                            "source_type": payload.source_type,
                            "source_id": str(payload.source_id),
                            "synced_students": synced_count,
                        }
                    ),
                    "reason": payload.reason or "LMS gradebook sync awaiting Maker-Checker approval",
                    "uid": current_user.user_id,
                },
            )
        ).scalar_one()

    await db.commit()
    return {
        "exam_id": target_exam_id,
        "synced_count": synced_count,
        "published_immediately": not payload.require_maker_checker,
        "approval_request_id": approval_request_id,
    }


@lms_router.post("/gradebook-sync/{approval_request_id}/approve")
async def approve_lms_gradebook_publish(
    approval_request_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("academics.marks.approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    req = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, target_id::text AS exam_id,
                       status, requested_by::text AS requested_by
                FROM approval_requests
                WHERE id = CAST(:rid AS uuid) AND request_type = 'LMS_GRADEBOOK_PUBLISH'
                FOR UPDATE
                """
            ),
            {"rid": str(approval_request_id)},
        )
    ).mappings().first()
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gradebook approval request not found.")
    if req["campus_id"]:
        assert_campus_access(current_user, req["campus_id"])
    if req["status"] != "PENDING":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Approval request already decided.")

    try:
        validate_gradebook_publish_approval(
            requested_by=req["requested_by"],
            reviewer_id=current_user.user_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    await db.execute(
        text(
            """
            UPDATE approval_requests
            SET status = 'APPROVED', reviewed_by = CAST(:uid AS uuid), reviewed_at = NOW()
            WHERE id = CAST(:rid AS uuid)
            """
        ),
        {"uid": current_user.user_id, "rid": str(approval_request_id)},
    )
    updated_res = await db.execute(
        text(
            """
            UPDATE exam_results
            SET is_approved = TRUE, updated_at = NOW()
            WHERE exam_id = CAST(:eid AS uuid)
            """
        ),
        {"eid": req["exam_id"]},
    )
    await db.commit()
    return {
        "approval_request_id": str(approval_request_id),
        "exam_id": req["exam_id"],
        "status": "APPROVED",
        "approved_results_count": updated_res.rowcount,
    }


# ------------------------------------------------------------------
# 4.3 Dual-Mode Live Virtual Classrooms & Campus-Edge Safe Attendance Sync
# ------------------------------------------------------------------
@lms_router.post("/live-sessions", status_code=status.HTTP_201_CREATED)
async def create_live_session(
    payload: LiveSessionCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _resolve_course_with_campus(db, str(payload.course_id))
    assert_campus_access(current_user, course["campus_id"])
    if payload.scheduled_end <= payload.scheduled_start:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="scheduled_end must be after scheduled_start.")

    try:
        resolved_url = VideoProviderAdapter.prepare_session_url(
            provider=payload.provider,
            meeting_url=payload.meeting_url,
            tenant_slug=tenant.slug,
            room_key=f"{course['code']}-{uuid4().hex[:8]}",
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_live_sessions (
                    campus_id, course_id, module_id, host_teacher_id,
                    title_ar, title_en, provider, meeting_url,
                    scheduled_start, scheduled_end, status, attendance_auto_sync
                )
                VALUES (
                    CAST(:campus_id AS uuid), CAST(:cid AS uuid), CAST(:mid AS uuid),
                    CAST(:uid AS uuid), :t_ar, :t_en, :prov, :murl,
                    :s_start, :s_end, 'SCHEDULED', :auto_sync
                )
                RETURNING id::text AS id, campus_id::text AS campus_id, course_id::text AS course_id,
                          title_ar, title_en, provider, meeting_url,
                          scheduled_start, scheduled_end, status, attendance_auto_sync
                """
            ),
            {
                "campus_id": course["campus_id"],
                "cid": str(payload.course_id),
                "mid": str(payload.module_id) if payload.module_id else None,
                "uid": current_user.user_id,
                "t_ar": payload.title_ar.strip(),
                "t_en": payload.title_en.strip(),
                "prov": payload.provider,
                "murl": resolved_url,
                "s_start": payload.scheduled_start,
                "s_end": payload.scheduled_end,
                "auto_sync": payload.attendance_auto_sync,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.get("/live-sessions")
async def list_live_sessions(
    course_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.join")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if course_id:
        where.append("ls.course_id = CAST(:cid AS uuid)")
        params["cid"] = str(course_id)
    if not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("COALESCE(ls.campus_id, c.campus_id, pg.campus_id) = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ls.id::text AS id, ls.course_id::text AS course_id,
                       ls.title_ar, ls.title_en, ls.provider, ls.scheduled_start,
                       ls.scheduled_end, ls.status, ls.attendance_auto_sync
                FROM lms_live_sessions ls
                JOIN lms_courses c ON c.id = ls.course_id
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                WHERE {" AND ".join(where)}
                ORDER BY ls.scheduled_start DESC
                LIMIT 100
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@lms_router.get("/live-sessions/{session_id}/join")
async def join_live_session(
    session_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.join")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns dual-mode launch payload (EMBED for JITSI_SELF_HOSTED or EXTERNAL_LINK) with RBAC/campus ABAC."""
    sess = (
        await db.execute(
            text(
                """
                SELECT ls.id::text AS id,
                       COALESCE(ls.campus_id, c.campus_id, pg.campus_id)::text AS campus_id,
                       ls.course_id::text AS course_id, ls.host_teacher_id::text AS host_teacher_id,
                       ls.title_ar, ls.title_en, ls.provider, ls.meeting_url,
                       ls.scheduled_start, ls.scheduled_end, ls.status, ls.attendance_auto_sync
                FROM lms_live_sessions ls
                JOIN lms_courses c ON c.id = ls.course_id
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                WHERE ls.id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(session_id)},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Live session not found.")
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])
    if sess["status"] == "CANCELLED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Live session has been cancelled.")

    is_moderator = (
        current_user.user_id == sess["host_teacher_id"]
        or can_moderate_discussion(current_user.permissions)
    )
    try:
        join_payload = VideoProviderAdapter.build_join_payload(
            provider=sess["provider"],
            meeting_url=sess["meeting_url"],
            tenant_slug=tenant.slug,
            session_id=sess["id"],
            title_en=sess["title_en"],
            title_ar=sess["title_ar"],
            user_display_name=current_user.email or current_user.user_id,
            is_moderator=is_moderator,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return {
        "session_id": sess["id"],
        "course_id": sess["course_id"],
        "status": sess["status"],
        "mode": join_payload.mode,
        "provider": join_payload.provider,
        "launch_url": join_payload.launch_url,
        "embed_config": join_payload.embed_config,
        "attendance_auto_sync": sess["attendance_auto_sync"],
    }


@lms_router.post("/live-sessions/{session_id}/attendance")
async def record_live_session_attendance(
    session_id: UUID,
    payload: LiveAttendanceEventPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.join")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Idempotently records join/leave attendance and syncs to `student_attendance` using GREATEST() timestamps."""
    sess = (
        await db.execute(
            text(
                """
                SELECT ls.id::text AS id,
                       COALESCE(ls.campus_id, c.campus_id, pg.campus_id)::text AS campus_id,
                       c.section_id::text AS section_id, ls.scheduled_start, ls.attendance_auto_sync
                FROM lms_live_sessions ls
                JOIN lms_courses c ON c.id = ls.course_id
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                WHERE ls.id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(session_id)},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Live session not found.")
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])

    if payload.student_id and can_moderate_discussion(current_user.permissions):
        student_id = str(payload.student_id)
    else:
        student_id = await _resolve_student_id_for_user(db, current_user.user_id)

    ev_time = payload.event_time or datetime.now(_tz.utc)
    if payload.action == "JOIN":
        att_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO lms_live_attendance (live_session_id, student_id, joined_at, updated_at)
                    VALUES (CAST(:lsid AS uuid), CAST(:sid AS uuid), :ev_ts, :ev_ts)
                    ON CONFLICT (live_session_id, student_id) DO UPDATE
                    SET joined_at = LEAST(lms_live_attendance.joined_at, EXCLUDED.joined_at),
                        updated_at = GREATEST(lms_live_attendance.updated_at, EXCLUDED.updated_at)
                    RETURNING id::text AS id, joined_at, left_at, duration_seconds, updated_at
                    """
                ),
                {"lsid": str(session_id), "sid": student_id, "ev_ts": ev_time},
            )
        ).mappings().one()
    else:
        existing = (
            await db.execute(
                text(
                    """
                    SELECT joined_at FROM lms_live_attendance
                    WHERE live_session_id = CAST(:lsid AS uuid) AND student_id = CAST(:sid AS uuid)
                    """
                ),
                {"lsid": str(session_id), "sid": student_id},
            )
        ).mappings().first()
        joined_at = existing["joined_at"] if existing else ev_time
        duration_sec, _ = compute_live_attendance_metrics(
            joined_at=joined_at,
            left_at=ev_time,
            scheduled_start=sess["scheduled_start"],
        )
        att_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO lms_live_attendance (
                        live_session_id, student_id, joined_at, left_at, duration_seconds, updated_at
                    )
                    VALUES (
                        CAST(:lsid AS uuid), CAST(:sid AS uuid), :j_ts, :l_ts, :dur, :l_ts
                    )
                    ON CONFLICT (live_session_id, student_id) DO UPDATE
                    SET left_at = GREATEST(COALESCE(lms_live_attendance.left_at, EXCLUDED.left_at), EXCLUDED.left_at),
                        duration_seconds = GREATEST(lms_live_attendance.duration_seconds, EXCLUDED.duration_seconds),
                        updated_at = GREATEST(lms_live_attendance.updated_at, EXCLUDED.updated_at)
                    RETURNING id::text AS id, joined_at, left_at, duration_seconds, updated_at
                    """
                ),
                {
                    "lsid": str(session_id),
                    "sid": student_id,
                    "j_ts": joined_at,
                    "l_ts": ev_time,
                    "dur": duration_sec,
                },
            )
        ).mappings().one()

    synced_attendance_id: str | None = None
    if sess["attendance_auto_sync"] and sess["section_id"]:
        _, derived_status = compute_live_attendance_metrics(
            joined_at=att_row["joined_at"],
            left_at=att_row["left_at"],
            scheduled_start=sess["scheduled_start"],
        )
        sa_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO student_attendance (
                        student_id, section_id, timetable_slot_id, attendance_date,
                        status, check_in_method, check_in_time, recorded_by, updated_at
                    )
                    VALUES (
                        CAST(:sid AS uuid), CAST(:sec_id AS uuid), NULL, :att_date,
                        :st, 'MOBILE', :chk_ts, CAST(:uid AS uuid), :upd_ts
                    )
                    ON CONFLICT (student_id, attendance_date, timetable_slot_id) DO UPDATE
                    SET status = EXCLUDED.status,
                        check_in_time = LEAST(COALESCE(student_attendance.check_in_time, EXCLUDED.check_in_time), EXCLUDED.check_in_time),
                        updated_at = GREATEST(student_attendance.updated_at, EXCLUDED.updated_at)
                    WHERE EXCLUDED.updated_at >= student_attendance.updated_at
                    RETURNING id::text AS id
                    """
                ),
                {
                    "sid": student_id,
                    "sec_id": sess["section_id"],
                    "att_date": sess["scheduled_start"].date(),
                    "st": derived_status,
                    "chk_ts": att_row["joined_at"],
                    "uid": current_user.user_id,
                    "upd_ts": att_row["updated_at"],
                },
            )
        ).mappings().first()
        if sa_row:
            synced_attendance_id = sa_row["id"]
            await db.execute(
                text(
                    """
                    UPDATE lms_live_attendance
                    SET synced_attendance_id = CAST(:sa_id AS uuid)
                    WHERE id = CAST(:la_id AS uuid)
                    """
                ),
                {"sa_id": synced_attendance_id, "la_id": att_row["id"]},
            )

    await db.commit()
    return {**dict(att_row), "synced_attendance_id": synced_attendance_id}


# ------------------------------------------------------------------
# 4.4 Course Discussions, Moderation & Completion Certificates
# ------------------------------------------------------------------
@lms_router.post("/courses/{course_id}/discussions", status_code=status.HTTP_201_CREATED)
async def create_course_discussion(
    course_id: UUID,
    payload: DiscussionCreate,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])
    if not (payload.title_ar or payload.title_en):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="title_ar or title_en is required.")
    try:
        safe_body = validate_discussion_content(payload.body, is_locked=False)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_discussions (
                    course_id, lesson_id, author_user_id, title_ar, title_en, body
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:lid AS uuid), CAST(:uid AS uuid),
                    :t_ar, :t_en, :body
                )
                RETURNING id::text AS id, course_id::text AS course_id,
                          lesson_id::text AS lesson_id, title_ar, title_en,
                          is_pinned, is_resolved, is_locked, created_at
                """
            ),
            {
                "cid": str(course_id),
                "lid": str(payload.lesson_id) if payload.lesson_id else None,
                "uid": current_user.user_id,
                "t_ar": payload.title_ar,
                "t_en": payload.title_en,
                "body": safe_body,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.post("/discussions/{discussion_id}/replies", status_code=status.HTTP_201_CREATED)
async def create_discussion_reply(
    discussion_id: UUID,
    payload: DiscussionReplyCreate,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    disc = (
        await db.execute(
            text("SELECT course_id::text AS course_id, is_locked FROM lms_discussions WHERE id = CAST(:did AS uuid)"),
            {"did": str(discussion_id)},
        )
    ).mappings().first()
    if not disc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Discussion not found.")
    course = await _resolve_course_with_campus(db, disc["course_id"])
    assert_campus_access(current_user, course["campus_id"])
    try:
        safe_body = validate_discussion_content(payload.body, is_locked=bool(disc["is_locked"]))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_discussion_replies (
                    discussion_id, parent_reply_id, author_user_id, body
                )
                VALUES (CAST(:did AS uuid), CAST(:prid AS uuid), CAST(:uid AS uuid), :body)
                RETURNING id::text AS id, discussion_id::text AS discussion_id,
                          is_teacher_endorsed, created_at
                """
            ),
            {
                "did": str(discussion_id),
                "prid": str(payload.parent_reply_id) if payload.parent_reply_id else None,
                "uid": current_user.user_id,
                "body": safe_body,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.patch("/discussions/{discussion_id}/moderate")
async def moderate_discussion(
    discussion_id: UUID,
    payload: DiscussionModeratePayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if not can_moderate_discussion(current_user.permissions):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient moderation permissions.")
    disc = (
        await db.execute(
            text("SELECT course_id::text AS course_id FROM lms_discussions WHERE id = CAST(:did AS uuid)"),
            {"did": str(discussion_id)},
        )
    ).mappings().first()
    if not disc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Discussion not found.")
    course = await _resolve_course_with_campus(db, disc["course_id"])
    assert_campus_access(current_user, course["campus_id"])

    row = (
        await db.execute(
            text(
                """
                UPDATE lms_discussions
                SET is_pinned = COALESCE(:pinned, is_pinned),
                    is_resolved = COALESCE(:resolved, is_resolved),
                    is_locked = COALESCE(:locked, is_locked),
                    updated_at = NOW()
                WHERE id = CAST(:did AS uuid)
                RETURNING id::text AS id, is_pinned, is_resolved, is_locked, updated_at
                """
            ),
            {
                "did": str(discussion_id),
                "pinned": payload.is_pinned,
                "resolved": payload.is_resolved,
                "locked": payload.is_locked,
            },
        )
    ).mappings().one()
    if payload.endorse_reply_id:
        await db.execute(
            text(
                """
                UPDATE lms_discussion_replies
                SET is_teacher_endorsed = TRUE, updated_at = NOW()
                WHERE id = CAST(:rid AS uuid) AND discussion_id = CAST(:did AS uuid)
                """
            ),
            {"rid": str(payload.endorse_reply_id), "did": str(discussion_id)},
        )
    await db.commit()
    return dict(row)


@lms_router.get("/courses/{course_id}/discussions")
async def list_course_discussions(
    course_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, course_id::text AS course_id, lesson_id::text AS lesson_id,
                       author_user_id::text AS author_user_id, title_ar, title_en, body,
                       is_pinned, is_resolved, is_locked, created_at
                FROM lms_discussions
                WHERE course_id = CAST(:cid AS uuid)
                ORDER BY is_pinned DESC, created_at DESC
                LIMIT 100
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@lms_router.post("/courses/{course_id}/certificates/issue", status_code=status.HTTP_201_CREATED)
async def issue_course_certificate(
    course_id: UUID,
    payload: IssueCertificatePayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    import secrets as _secrets

    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])
    cert_no = f"CERT-{course['code']}-{uuid4().hex[:8].upper()}"
    signing_key = os.getenv("CERT_SIGNING_SECRET") or os.getenv("JWT_SECRET_KEY")
    if not signing_key:
        if os.getenv("ENVIRONMENT", "development").lower() == "production":
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Certificate signing secret is not configured in production.",
            )
        signing_key = _secrets.token_hex(32)
    token = generate_certificate_verification_token(
        tenant_slug=tenant.slug,
        certificate_no=cert_no,
        student_id=str(payload.student_id),
        secret_key=signing_key,
    )
    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_certificates (
                    campus_id, course_id, student_id, issued_by,
                    certificate_no, verification_token, title_ar, title_en, final_grade_pct
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:course_id AS uuid), CAST(:sid AS uuid),
                    CAST(:uid AS uuid), :cno, :vtok, :t_ar, :t_en, :fg
                )
                ON CONFLICT (course_id, student_id) DO UPDATE
                SET final_grade_pct = COALESCE(EXCLUDED.final_grade_pct, lms_certificates.final_grade_pct)
                RETURNING id::text AS id, certificate_no, verification_token, title_ar, title_en, issued_at
                """
            ),
            {
                "cid": course["campus_id"],
                "course_id": str(course_id),
                "sid": str(payload.student_id),
                "uid": current_user.user_id,
                "cno": cert_no,
                "vtok": token,
                "t_ar": payload.title_ar.strip(),
                "t_en": payload.title_en.strip(),
                "fg": str(payload.final_grade_pct) if payload.final_grade_pct is not None else None,
            },
        )
    ).mappings().one()

    if payload.notify_recipient:
        await enqueue_lms_event_notification(
            db,
            event_code="CERTIFICATE_ISSUED",
            channel=payload.notify_channel,
            recipient=payload.notify_recipient,
            locale="ar",
            variables={
                "certificate_no": row["certificate_no"],
                "course_title": payload.title_ar,
                "verification_token": row["verification_token"],
            },
        )
    await db.commit()
    return dict(row)


@lms_router.get("/insights")
async def get_lms_insights(
    _user: AuthenticatedUser = Depends(require_permission("lms.courses.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Live LMS engagement & completion metrics aggregated directly from PostgreSQL."""
    total_courses = int((await db.execute(text("SELECT COUNT(*) FROM lms_courses"))).scalar_one() or 0)
    published_courses = int((await db.execute(text("SELECT COUNT(*) FROM lms_courses WHERE is_published = TRUE"))).scalar_one() or 0)
    total_lessons = int((await db.execute(text("SELECT COUNT(*) FROM lms_lessons"))).scalar_one() or 0)
    completed_progress = int((await db.execute(text("SELECT COUNT(*) FROM lms_lesson_progress WHERE status = 'COMPLETED'"))).scalar_one() or 0)
    total_progress = int((await db.execute(text("SELECT COUNT(*) FROM lms_lesson_progress"))).scalar_one() or 0)
    live_sessions_count = int((await db.execute(text("SELECT COUNT(*) FROM lms_live_sessions"))).scalar_one() or 0)
    submissions_count = int((await db.execute(text("SELECT COUNT(*) FROM lms_assignment_submissions"))).scalar_one() or 0)
    return {
        "total_courses": total_courses,
        "published_courses": published_courses,
        "total_lessons": total_lessons,
        "completion_rate_pct": round((completed_progress / total_progress) * 100.0, 1) if total_progress else 0.0,
        "live_sessions_count": live_sessions_count,
        "submissions_count": submissions_count,
    }


@lms_router.delete("/live-sessions/{session_id}")
async def delete_lms_live_session(
    session_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM lms_live_sessions WHERE id = CAST(:sid AS uuid) RETURNING id::text"),
        {"sid": str(session_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Live session not found.")
    await db.commit()
    return {"status": "deleted", "session_id": str(session_id)}

