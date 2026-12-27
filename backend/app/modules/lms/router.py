"""LMS Router: Homework Assignments, Secure File Submissions, Auto-Graded Quizzes & Lesson Plans."""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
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
    validate_live_session_transition,
    validate_lms_media_url,
)
from app.modules.lms.schemas import (
    AssessmentCreate,
    AssignmentCreate,
    AssignmentSubmissionPayload,
    AssignmentUpdate,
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
    LiveSessionAttachRecordingPayload,
    LiveSessionCreate,
    LiveSessionHeartbeatPayload,
    LiveSessionToggleControlPayload,
    ManualGradeAttemptPayload,
    MediaVideoCreate,
    MediaVideoUpdate,
    ModuleCreate,
    ModuleUpdate,
    QuestionBankCreate,
    ReorderIdsPayload,
    SaveAnswerPayload,
    StartAttemptPayload,
    SubmitAttemptPayload,
    VideoWatchHeartbeatPayload,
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

    academic_year_id = str(payload.academic_year_id) if payload.academic_year_id else None
    academic_term_id = str(payload.academic_term_id) if payload.academic_term_id else None
    if academic_term_id and not academic_year_id:
        academic_year_id = (
            await db.execute(
                text("SELECT academic_year_id::text FROM academic_terms WHERE id = CAST(:tid AS uuid)"),
                {"tid": academic_term_id},
            )
        ).scalar_one_or_none()
    if not academic_term_id and academic_year_id:
        academic_term_id = (
            await db.execute(
                text(
                    "SELECT id::text FROM academic_terms WHERE academic_year_id = CAST(:ay AS uuid) ORDER BY start_date ASC LIMIT 1"
                ),
                {"ay": academic_year_id},
            )
        ).scalar_one_or_none()
    if not academic_year_id:
        academic_year_id = (
            await db.execute(
                text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1")
            )
        ).scalar_one_or_none()
    teacher_id = str(payload.teacher_id) if payload.teacher_id else current_user.user_id

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_courses (
                    campus_id, program_grade_id, section_id, subject_id, teacher_id,
                    academic_year_id, academic_term_id, code, title_ar, title_en,
                    description_ar, description_en, cover_image_url, is_published,
                    completion_rule, prerequisite_course_id, offline_bundle_enabled,
                    delivery_mode, estimated_hours, self_paced_retakes_unlimited,
                    mastery_pass_percent, mastery_exam_template_id, lifetime_access,
                    price_amount, currency_code
                )
                VALUES (
                    CAST(:campus_id AS uuid), CAST(:gid AS uuid), CAST(:sec_id AS uuid),
                    CAST(:sub_id AS uuid), CAST(:tid AS uuid), CAST(:ay_id AS uuid),
                    CAST(:term_id AS uuid), :code, :title_ar, :title_en, :desc_ar, :desc_en,
                    :cover_url, :is_published, :completion_rule, CAST(:prereq AS uuid),
                    :offline_bundle,
                    :delivery_mode, CAST(:estimated_hours AS numeric), :retakes_unlimited,
                    CAST(:mastery_pass_percent AS numeric), CAST(:mastery_tpl_id AS uuid), :lifetime_access,
                    CAST(:price_amount AS numeric), :currency_code
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          program_grade_id::text AS program_grade_id,
                          section_id::text AS section_id, subject_id::text AS subject_id,
                          teacher_id::text AS teacher_id,
                          academic_year_id::text AS academic_year_id,
                          academic_term_id::text AS academic_term_id,
                          code, title_ar, title_en, description_ar, description_en,
                          cover_image_url, is_published,
                          completion_rule, prerequisite_course_id::text AS prerequisite_course_id,
                          offline_bundle_enabled,
                          delivery_mode, estimated_hours::float AS estimated_hours,
                          self_paced_retakes_unlimited,
                          mastery_pass_percent::float AS mastery_pass_percent,
                          mastery_exam_template_id::text AS mastery_exam_template_id,
                          lifetime_access, price_amount::float AS price_amount, currency_code,
                          created_at
                """
            ),
            {
                "campus_id": campus_id,
                "gid": str(payload.program_grade_id),
                "sec_id": str(payload.section_id) if payload.section_id else None,
                "sub_id": str(payload.subject_id),
                "tid": teacher_id,
                "ay_id": academic_year_id,
                "term_id": academic_term_id,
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
                "delivery_mode": payload.delivery_mode,
                "estimated_hours": float(payload.estimated_hours),
                "retakes_unlimited": payload.self_paced_retakes_unlimited,
                "mastery_pass_percent": float(payload.mastery_pass_percent),
                "mastery_tpl_id": str(payload.mastery_exam_template_id) if payload.mastery_exam_template_id else None,
                "lifetime_access": payload.lifetime_access,
                "price_amount": float(payload.price_amount),
                "currency_code": payload.currency_code.strip().upper(),
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.get("/courses")
async def list_lms_courses(
    program_grade_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    subject_id: UUID | None = Query(default=None),
    teacher_id: UUID | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    academic_term_id: UUID | None = Query(default=None),
    published_only: bool = Query(default=False),
    search: str | None = Query(default=None),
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
    if subject_id:
        where.append("c.subject_id = CAST(:sub_id AS uuid)")
        params["sub_id"] = str(subject_id)
    if teacher_id:
        where.append("c.teacher_id = CAST(:tid AS uuid)")
        params["tid"] = str(teacher_id)
    if academic_year_id:
        where.append("c.academic_year_id = CAST(:ay_id AS uuid)")
        params["ay_id"] = str(academic_year_id)
    if academic_term_id:
        where.append("c.academic_term_id = CAST(:term_id AS uuid)")
        params["term_id"] = str(academic_term_id)
    if published_only:
        where.append("c.is_published = TRUE")
    if search and search.strip():
        where.append(
            "(c.code ILIKE :q OR c.title_en ILIKE :q OR c.title_ar ILIKE :q OR sc.name_en ILIKE :q OR sc.name_ar ILIKE :q)"
        )
        params["q"] = f"%{search.strip()}%"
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
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       c.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       c.subject_id::text AS subject_id,
                       sc.code AS subject_code,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex,
                       c.teacher_id::text AS teacher_id,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       c.academic_year_id::text AS academic_year_id,
                       ay.name_en AS academic_year_en, ay.name_ar AS academic_year_ar,
                       c.academic_term_id::text AS academic_term_id,
                       c.code, c.title_ar, c.title_en, c.description_ar, c.description_en,
                       c.cover_image_url, c.is_published,
                       c.completion_rule, c.prerequisite_course_id::text AS prerequisite_course_id,
                       c.offline_bundle_enabled,
                       c.delivery_mode, c.estimated_hours::float AS estimated_hours,
                       c.self_paced_retakes_unlimited,
                       c.mastery_pass_percent::float AS mastery_pass_percent,
                       c.mastery_exam_template_id::text AS mastery_exam_template_id,
                       c.lifetime_access, c.price_amount::float AS price_amount, c.currency_code,
                       c.created_at,
                       (SELECT COUNT(*) FROM lms_modules m WHERE m.course_id = c.id) AS module_count,
                       (SELECT COUNT(*) FROM lms_lessons l WHERE l.course_id = c.id) AS lesson_count,
                       (SELECT COUNT(*) FROM lms_assignments a WHERE a.course_id = c.id) AS assignment_count,
                       (SELECT COUNT(*) FROM self_paced_chapters spc WHERE spc.lms_course_id = c.id) AS chapter_count,
                       (SELECT COUNT(*) FROM self_paced_topics spt JOIN self_paced_chapters spc2 ON spc2.id = spt.chapter_id WHERE spc2.lms_course_id = c.id) AS topic_count
                FROM lms_courses c
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                JOIN subjects_courses sc ON sc.id = c.subject_id
                LEFT JOIN sections sec ON sec.id = c.section_id
                LEFT JOIN users u ON u.id = c.teacher_id
                LEFT JOIN academic_years ay ON ay.id = c.academic_year_id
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
                SET program_grade_id = COALESCE(CAST(:gid AS uuid), program_grade_id),
                    section_id = CASE WHEN :sec_set THEN CAST(:sec_id AS uuid) ELSE section_id END,
                    subject_id = COALESCE(CAST(:sub_id AS uuid), subject_id),
                    teacher_id = COALESCE(CAST(:tid AS uuid), teacher_id),
                    academic_year_id = COALESCE(CAST(:ay_id AS uuid), academic_year_id),
                    academic_term_id = COALESCE(CAST(:term_id AS uuid), academic_term_id),
                    title_ar = COALESCE(:title_ar, title_ar),
                    title_en = COALESCE(:title_en, title_en),
                    description_ar = COALESCE(:description_ar, description_ar),
                    description_en = COALESCE(:description_en, description_en),
                    cover_image_url = COALESCE(:cover_image_url, cover_image_url),
                    is_published = COALESCE(:is_published, is_published),
                    completion_rule = COALESCE(:completion_rule, completion_rule),
                    prerequisite_course_id = COALESCE(CAST(:prereq AS uuid), prerequisite_course_id),
                    offline_bundle_enabled = COALESCE(:offline_bundle, offline_bundle_enabled),
                    delivery_mode = COALESCE(:delivery_mode, delivery_mode),
                    estimated_hours = COALESCE(CAST(:estimated_hours AS numeric), estimated_hours),
                    self_paced_retakes_unlimited = COALESCE(:retakes_unlimited, self_paced_retakes_unlimited),
                    mastery_pass_percent = COALESCE(CAST(:mastery_pass_percent AS numeric), mastery_pass_percent),
                    mastery_exam_template_id = CASE WHEN :mastery_tpl_set THEN CAST(:mastery_tpl_id AS uuid) ELSE mastery_exam_template_id END,
                    lifetime_access = COALESCE(:lifetime_access, lifetime_access),
                    price_amount = COALESCE(CAST(:price_amount AS numeric), price_amount),
                    currency_code = COALESCE(:currency_code, currency_code),
                    updated_at = NOW()
                WHERE id = CAST(:cid AS uuid)
                RETURNING id::text AS id, code, title_ar, title_en, description_ar, description_en,
                          program_grade_id::text AS program_grade_id,
                          section_id::text AS section_id,
                          subject_id::text AS subject_id,
                          teacher_id::text AS teacher_id,
                          academic_year_id::text AS academic_year_id,
                          cover_image_url, is_published,
                          completion_rule, offline_bundle_enabled,
                          delivery_mode, estimated_hours::float AS estimated_hours,
                          self_paced_retakes_unlimited,
                          mastery_pass_percent::float AS mastery_pass_percent,
                          mastery_exam_template_id::text AS mastery_exam_template_id,
                          lifetime_access, price_amount::float AS price_amount, currency_code,
                          updated_at
                """
            ),
            {
                "cid": str(course_id),
                "gid": str(updates["program_grade_id"]) if updates.get("program_grade_id") else None,
                "sec_set": "section_id" in updates,
                "sec_id": str(updates["section_id"]) if updates.get("section_id") else None,
                "sub_id": str(updates["subject_id"]) if updates.get("subject_id") else None,
                "tid": str(updates["teacher_id"]) if updates.get("teacher_id") else None,
                "ay_id": str(updates["academic_year_id"]) if updates.get("academic_year_id") else None,
                "term_id": str(updates["academic_term_id"]) if updates.get("academic_term_id") else None,
                "title_ar": updates.get("title_ar"),
                "title_en": updates.get("title_en"),
                "description_ar": updates.get("description_ar"),
                "description_en": updates.get("description_en"),
                "cover_image_url": updates.get("cover_image_url"),
                "is_published": updates.get("is_published"),
                "completion_rule": updates.get("completion_rule"),
                "prereq": str(updates["prerequisite_course_id"]) if updates.get("prerequisite_course_id") else None,
                "offline_bundle": updates.get("offline_bundle_enabled"),
                "delivery_mode": updates.get("delivery_mode"),
                "estimated_hours": float(updates["estimated_hours"]) if updates.get("estimated_hours") is not None else None,
                "retakes_unlimited": updates.get("self_paced_retakes_unlimited"),
                "mastery_pass_percent": float(updates["mastery_pass_percent"]) if updates.get("mastery_pass_percent") is not None else None,
                "mastery_tpl_set": "mastery_exam_template_id" in updates,
                "mastery_tpl_id": str(updates["mastery_exam_template_id"]) if updates.get("mastery_exam_template_id") else None,
                "lifetime_access": updates.get("lifetime_access"),
                "price_amount": float(updates["price_amount"]) if updates.get("price_amount") is not None else None,
                "currency_code": updates["currency_code"].strip().upper() if updates.get("currency_code") else None,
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
                SELECT l.id::text AS id, l.module_id::text AS module_id, l.sequence_order,
                       l.title_ar, l.title_en, l.lesson_type, l.content_media_url, l.external_url,
                       l.body_html_ar, l.body_html_en, l.duration_seconds, l.is_downloadable,
                       l.is_mandatory, l.is_published,
                       l.media_video_id::text AS media_video_id,
                       l.vault_doc_id::text AS vault_doc_id,
                       l.curriculum_resource_id::text AS curriculum_resource_id,
                       l.live_session_id::text AS live_session_id,
                       l.assignment_id::text AS assignment_id,
                       l.assessment_id::text AS assessment_id,
                       mv.title_en AS video_title_en, mv.title_ar AS video_title_ar,
                       mv.source_type AS video_source_type, mv.duration_seconds AS video_duration_seconds,
                       cr.title_en AS curriculum_resource_title_en, cr.title_ar AS curriculum_resource_title_ar,
                       vd.title AS vault_doc_title_en, vd.title AS vault_doc_title_ar
                FROM lms_lessons l
                LEFT JOIN media_studio_videos mv ON mv.id = l.media_video_id
                LEFT JOIN curriculum_resources cr ON cr.id = l.curriculum_resource_id
                LEFT JOIN vault_documents vd ON vd.id = l.vault_doc_id
                WHERE l.course_id = CAST(:cid AS uuid)
                ORDER BY l.sequence_order ASC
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

    seq_order = payload.sequence_order
    # If caller omitted sequence_order or collided, ensure valid sequence_order
    existing_seq = (
        await db.execute(
            text("SELECT 1 FROM lms_lessons WHERE module_id = CAST(:mid AS uuid) AND sequence_order = :seq"),
            {"mid": str(module_id), "seq": seq_order},
        )
    ).scalar_one_or_none()
    if existing_seq is not None:
        max_seq = int(
            (
                await db.execute(
                    text("SELECT COALESCE(MAX(sequence_order), 0) FROM lms_lessons WHERE module_id = CAST(:mid AS uuid)"),
                    {"mid": str(module_id)},
                )
            ).scalar_one()
            or 0
        )
        seq_order = max_seq + 1

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_lessons (
                    module_id, course_id, sequence_order, title_ar, title_en, lesson_type,
                    media_video_id, vault_doc_id, curriculum_resource_id, live_session_id,
                    assignment_id, assessment_id,
                    content_media_url, external_url, body_html_ar, body_html_en,
                    duration_seconds, is_downloadable, transcript_ar, transcript_en,
                    is_mandatory, is_published
                )
                VALUES (
                    CAST(:mid AS uuid), CAST(:cid AS uuid), :seq, :title_ar, :title_en, :ltype,
                    CAST(:mv_id AS uuid), CAST(:vd_id AS uuid), CAST(:cr_id AS uuid), CAST(:ls_id AS uuid),
                    CAST(:asgn_id AS uuid), CAST(:assm_id AS uuid),
                    :media_url, :ext_url, :body_ar, :body_en, :dur, :dl, :tr_ar, :tr_en, :mand, :pub
                )
                RETURNING id::text AS id, module_id::text AS module_id, course_id::text AS course_id,
                          sequence_order, title_ar, title_en, lesson_type,
                          media_video_id::text AS media_video_id,
                          vault_doc_id::text AS vault_doc_id,
                          curriculum_resource_id::text AS curriculum_resource_id,
                          live_session_id::text AS live_session_id,
                          assignment_id::text AS assignment_id,
                          assessment_id::text AS assessment_id,
                          content_media_url, external_url, duration_seconds,
                          is_downloadable, is_mandatory, is_published
                """
            ),
            {
                "mid": str(module_id),
                "cid": mod["course_id"],
                "seq": seq_order,
                "title_ar": payload.title_ar.strip(),
                "title_en": payload.title_en.strip(),
                "ltype": payload.lesson_type,
                "mv_id": str(payload.media_video_id) if payload.media_video_id else None,
                "vd_id": str(payload.vault_doc_id) if payload.vault_doc_id else None,
                "cr_id": str(payload.curriculum_resource_id) if payload.curriculum_resource_id else None,
                "ls_id": str(payload.live_session_id) if payload.live_session_id else None,
                "asgn_id": str(payload.assignment_id) if payload.assignment_id else None,
                "assm_id": str(payload.assessment_id) if payload.assessment_id else None,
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
                    lesson_type = COALESCE(:ltype, lesson_type),
                    media_video_id = CASE WHEN :mv_set THEN CAST(:mv_id AS uuid) ELSE media_video_id END,
                    vault_doc_id = CASE WHEN :vd_set THEN CAST(:vd_id AS uuid) ELSE vault_doc_id END,
                    curriculum_resource_id = CASE WHEN :cr_set THEN CAST(:cr_id AS uuid) ELSE curriculum_resource_id END,
                    live_session_id = CASE WHEN :ls_set THEN CAST(:ls_id AS uuid) ELSE live_session_id END,
                    assignment_id = CASE WHEN :asgn_set THEN CAST(:asgn_id AS uuid) ELSE assignment_id END,
                    assessment_id = CASE WHEN :assm_set THEN CAST(:assm_id AS uuid) ELSE assessment_id END,
                    content_media_url = COALESCE(:media_url, content_media_url),
                    external_url = COALESCE(:ext_url, external_url),
                    body_html_ar = COALESCE(:body_ar, body_html_ar),
                    body_html_en = COALESCE(:body_en, body_html_en),
                    duration_seconds = COALESCE(:dur, duration_seconds),
                    is_downloadable = COALESCE(:dl, is_downloadable),
                    is_mandatory = COALESCE(:mand, is_mandatory),
                    is_published = COALESCE(:pub, is_published),
                    updated_at = NOW()
                WHERE id = CAST(:lid AS uuid)
                RETURNING id::text AS id, sequence_order, title_ar, title_en, lesson_type,
                          media_video_id::text AS media_video_id,
                          vault_doc_id::text AS vault_doc_id,
                          curriculum_resource_id::text AS curriculum_resource_id,
                          live_session_id::text AS live_session_id,
                          assignment_id::text AS assignment_id,
                          content_media_url, external_url, duration_seconds, is_downloadable, is_published
                """
            ),
            {
                "lid": str(lesson_id),
                "seq": upd.get("sequence_order"),
                "title_ar": upd.get("title_ar"),
                "title_en": upd.get("title_en"),
                "ltype": upd.get("lesson_type"),
                "mv_set": "media_video_id" in upd,
                "mv_id": str(upd["media_video_id"]) if upd.get("media_video_id") else None,
                "vd_set": "vault_doc_id" in upd,
                "vd_id": str(upd["vault_doc_id"]) if upd.get("vault_doc_id") else None,
                "cr_set": "curriculum_resource_id" in upd,
                "cr_id": str(upd["curriculum_resource_id"]) if upd.get("curriculum_resource_id") else None,
                "ls_set": "live_session_id" in upd,
                "ls_id": str(upd["live_session_id"]) if upd.get("live_session_id") else None,
                "asgn_set": "assignment_id" in upd,
                "asgn_id": str(upd["assignment_id"]) if upd.get("assignment_id") else None,
                "assm_set": "assessment_id" in upd,
                "assm_id": str(upd["assessment_id"]) if upd.get("assessment_id") else None,
                "media_url": upd.get("content_media_url"),
                "ext_url": upd.get("external_url"),
                "body_ar": upd.get("body_html_ar"),
                "body_en": upd.get("body_html_en"),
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
    """Idempotently records watched_seconds, completion_pct and computes course completion percentage."""
    lesson = (
        await db.execute(
            text(
                "SELECT id::text AS id, course_id::text AS course_id, duration_seconds FROM lms_lessons WHERE id = CAST(:lid AS uuid)"
            ),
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

    if payload.completion_pct is not None:
        comp_pct = round(min(100.0, max(0.0, float(payload.completion_pct))), 2)
    elif payload.status == "COMPLETED":
        comp_pct = 100.0
    elif lesson["duration_seconds"] and int(lesson["duration_seconds"]) > 0:
        comp_pct = round(min(100.0, (payload.watched_seconds / int(lesson["duration_seconds"])) * 100.0), 2)
    else:
        comp_pct = 50.0 if payload.status == "IN_PROGRESS" else 0.0

    now_utc = datetime.now(_tz.utc)
    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_lesson_progress (
                    lesson_id, course_id, student_id, status,
                    watched_seconds, last_position_seconds, completion_pct, completed_at, updated_at
                )
                VALUES (
                    CAST(:lid AS uuid), CAST(:cid AS uuid), CAST(:sid AS uuid), :st,
                    :watched, :pos, :comp_pct, CASE WHEN :st = 'COMPLETED' THEN :now_ts ELSE NULL END, :now_ts
                )
                ON CONFLICT (lesson_id, student_id) DO UPDATE
                SET status = EXCLUDED.status,
                    watched_seconds = GREATEST(lms_lesson_progress.watched_seconds, EXCLUDED.watched_seconds),
                    last_position_seconds = EXCLUDED.last_position_seconds,
                    completion_pct = GREATEST(lms_lesson_progress.completion_pct, EXCLUDED.completion_pct),
                    completed_at = COALESCE(lms_lesson_progress.completed_at, EXCLUDED.completed_at),
                    updated_at = EXCLUDED.updated_at
                RETURNING id::text AS id, lesson_id::text AS lesson_id, course_id::text AS course_id,
                          student_id::text AS student_id, status, watched_seconds,
                          last_position_seconds, completion_pct::float AS completion_pct,
                          completed_at, updated_at
                """
            ),
            {
                "lid": str(lesson_id),
                "cid": lesson["course_id"],
                "sid": student_id,
                "st": payload.status,
                "watched": payload.watched_seconds,
                "pos": payload.last_position_seconds,
                "comp_pct": comp_pct,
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
DEFAULT_HOST_CONTROLS: dict[str, bool] = {
    "lobby": False,
    "mute_on_entry": True,
    "allow_screen_share": True,
    "allow_chat": True,
    "record_session": False,
}


@lms_router.post("/live-sessions", status_code=status.HTTP_201_CREATED)
async def create_live_session(
    payload: LiveSessionCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course: dict[str, Any] | None = None
    campus_id: str | None = str(payload.campus_id) if payload.campus_id else None
    grade_id: str | None = str(payload.grade_id) if payload.grade_id else None
    section_id: str | None = str(payload.section_id) if payload.section_id else None
    subject_id: str | None = str(payload.subject_id) if payload.subject_id else None
    teacher_id: str = str(payload.teacher_id) if payload.teacher_id else current_user.user_id

    if payload.course_id:
        course = await _resolve_course_with_campus(db, str(payload.course_id))
        campus_id = campus_id or course["campus_id"]
        section_id = section_id or course["section_id"]
        subject_id = subject_id or course["subject_id"]
        if not grade_id:
            grade_id = (
                await db.execute(
                    text("SELECT program_grade_id::text FROM lms_courses WHERE id = CAST(:cid AS uuid)"),
                    {"cid": str(payload.course_id)},
                )
            ).scalar_one_or_none()
    if section_id and not campus_id:
        campus_id = await _get_section_campus(db, section_id)
    if section_id and not grade_id:
        grade_id = (
            await db.execute(
                text("SELECT program_grade_id::text FROM sections WHERE id = CAST(:sid AS uuid)"),
                {"sid": section_id},
            )
        ).scalar_one_or_none()
    if grade_id and not campus_id:
        campus_id = (
            await db.execute(
                text("SELECT campus_id::text FROM programs_or_grades WHERE id = CAST(:gid AS uuid)"),
                {"gid": grade_id},
            )
        ).scalar_one_or_none()
    if not campus_id:
        campus_id = (
            await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
        ).scalar_one_or_none()
    if campus_id:
        assert_campus_access(current_user, campus_id)

    now_utc = datetime.now(_tz.utc)
    sched_start = payload.scheduled_start or now_utc
    sched_end = payload.scheduled_end or (sched_start + timedelta(minutes=60))
    if sched_end <= sched_start:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="scheduled_end must be after scheduled_start.")

    room_code = (payload.room_code or f"{(course['code'] if course else 'CLASS')}-{uuid4().hex[:8]}").strip()
    raw_url = payload.join_url or payload.meeting_url
    try:
        resolved_url = VideoProviderAdapter.prepare_session_url(
            provider=payload.provider,
            meeting_url=raw_url,
            tenant_slug=tenant.slug,
            room_key=room_code,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    controls = {**DEFAULT_HOST_CONTROLS, **(payload.host_controls_json or {})}
    initial_status = "LIVE" if payload.start_now else "SCHEDULED"

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_live_sessions (
                    campus_id, course_id, module_id, grade_id, section_id, subject_id,
                    host_teacher_id, teacher_id, title_ar, title_en, provider,
                    room_code, meeting_url, join_url, host_controls_json,
                    scheduled_start, scheduled_end, started_at, status,
                    attendance_auto_sync, notes
                )
                VALUES (
                    CAST(:campus_id AS uuid), CAST(:cid AS uuid), CAST(:mid AS uuid),
                    CAST(:gid AS uuid), CAST(:sec_id AS uuid), CAST(:sub_id AS uuid),
                    CAST(:host_tid AS uuid), CAST(:tid AS uuid), :t_ar, :t_en, :prov,
                    :room_code, :murl, :murl, CAST(:controls AS jsonb),
                    :s_start, :s_end, CASE WHEN :st = 'LIVE' THEN NOW() ELSE NULL END, :st,
                    :auto_sync, :notes
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          course_id::text AS course_id, grade_id::text AS grade_id,
                          section_id::text AS section_id, subject_id::text AS subject_id,
                          teacher_id::text AS teacher_id,
                          title_ar, title_en, provider, room_code,
                          meeting_url, join_url, host_controls_json,
                          scheduled_start, scheduled_end, started_at, ended_at,
                          status, attendance_auto_sync, recording_video_id::text AS recording_video_id,
                          recording_url, notes
                """
            ),
            {
                "campus_id": campus_id,
                "cid": str(payload.course_id) if payload.course_id else None,
                "mid": str(payload.module_id) if payload.module_id else None,
                "gid": grade_id,
                "sec_id": section_id,
                "sub_id": subject_id,
                "host_tid": current_user.user_id,
                "tid": teacher_id,
                "t_ar": payload.title_ar.strip(),
                "t_en": payload.title_en.strip(),
                "prov": payload.provider,
                "room_code": room_code,
                "murl": resolved_url,
                "controls": json.dumps(controls),
                "s_start": sched_start,
                "s_end": sched_end,
                "st": initial_status,
                "auto_sync": payload.attendance_auto_sync,
                "notes": payload.notes,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.get("/live-sessions")
async def list_live_sessions(
    course_id: UUID | None = Query(default=None),
    grade_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    subject_id: UUID | None = Query(default=None),
    teacher_id: UUID | None = Query(default=None),
    session_status: Literal["SCHEDULED", "LIVE", "ENDED", "CANCELLED"] | None = Query(default=None, alias="status"),
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.join")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if course_id:
        where.append("ls.course_id = CAST(:cid AS uuid)")
        params["cid"] = str(course_id)
    if grade_id:
        where.append("COALESCE(ls.grade_id, c.program_grade_id) = CAST(:gid AS uuid)")
        params["gid"] = str(grade_id)
    if section_id:
        where.append("COALESCE(ls.section_id, c.section_id) = CAST(:sec_id AS uuid)")
        params["sec_id"] = str(section_id)
    if subject_id:
        where.append("COALESCE(ls.subject_id, c.subject_id) = CAST(:sub_id AS uuid)")
        params["sub_id"] = str(subject_id)
    if teacher_id:
        where.append("COALESCE(ls.teacher_id, ls.host_teacher_id) = CAST(:tid AS uuid)")
        params["tid"] = str(teacher_id)
    if session_status:
        where.append("ls.status = :st")
        params["st"] = session_status
    if not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("COALESCE(ls.campus_id, c.campus_id, pg.campus_id) = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ls.id::text AS id, ls.campus_id::text AS campus_id,
                       ls.course_id::text AS course_id, c.code AS course_code,
                       c.title_en AS course_title_en, c.title_ar AS course_title_ar,
                       COALESCE(ls.grade_id, c.program_grade_id)::text AS grade_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       COALESCE(ls.section_id, c.section_id)::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       COALESCE(ls.subject_id, c.subject_id)::text AS subject_id,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex,
                       COALESCE(ls.teacher_id, ls.host_teacher_id)::text AS teacher_id,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       ls.title_ar, ls.title_en, ls.provider, ls.room_code,
                       ls.meeting_url, COALESCE(ls.join_url, ls.meeting_url) AS join_url,
                       ls.host_controls_json, ls.scheduled_start, ls.scheduled_end,
                       ls.started_at, ls.ended_at, ls.status, ls.attendance_auto_sync,
                       ls.recording_video_id::text AS recording_video_id, ls.recording_url,
                       ls.notes,
                       (SELECT COUNT(*) FROM lms_live_attendance la WHERE la.live_session_id = ls.id) AS attendee_count,
                       (SELECT COUNT(*) FROM lms_live_attendance la WHERE la.live_session_id = ls.id AND la.is_online = TRUE) AS online_count
                FROM lms_live_sessions ls
                LEFT JOIN lms_courses c ON c.id = ls.course_id
                LEFT JOIN programs_or_grades pg ON pg.id = COALESCE(ls.grade_id, c.program_grade_id)
                LEFT JOIN sections sec ON sec.id = COALESCE(ls.section_id, c.section_id)
                LEFT JOIN subjects_courses sc ON sc.id = COALESCE(ls.subject_id, c.subject_id)
                LEFT JOIN users u ON u.id = COALESCE(ls.teacher_id, ls.host_teacher_id)
                WHERE {" AND ".join(where)}
                ORDER BY CASE WHEN ls.status = 'LIVE' THEN 0 WHEN ls.status = 'SCHEDULED' THEN 1 ELSE 2 END,
                         ls.scheduled_start DESC
                LIMIT 150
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
    """Returns dual-mode launch payload (EMBED for JITSI_SELF_HOSTED/JITSI_EMBED or EXTERNAL_LINK) with RBAC/campus ABAC."""
    sess = (
        await db.execute(
            text(
                """
                SELECT ls.id::text AS id,
                       COALESCE(ls.campus_id, c.campus_id, pg.campus_id)::text AS campus_id,
                       ls.course_id::text AS course_id, ls.host_teacher_id::text AS host_teacher_id,
                       ls.teacher_id::text AS teacher_id,
                       ls.title_ar, ls.title_en, ls.provider, ls.room_code,
                       COALESCE(ls.join_url, ls.meeting_url) AS meeting_url,
                       ls.host_controls_json,
                       ls.scheduled_start, ls.scheduled_end, ls.status, ls.attendance_auto_sync
                FROM lms_live_sessions ls
                LEFT JOIN lms_courses c ON c.id = ls.course_id
                LEFT JOIN programs_or_grades pg ON pg.id = COALESCE(ls.grade_id, c.program_grade_id)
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
        current_user.user_id in {sess["host_teacher_id"], sess["teacher_id"]}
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
            user_display_name=current_user.full_name_en or current_user.email or current_user.user_id,
            is_moderator=is_moderator,
            host_controls=sess["host_controls_json"] or {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return {
        "session_id": sess["id"],
        "course_id": sess["course_id"],
        "room_code": sess["room_code"],
        "status": sess["status"],
        "mode": join_payload.mode,
        "provider": join_payload.provider,
        "launch_url": join_payload.launch_url,
        "embed_url": join_payload.launch_url,
        "external_open_url": (join_payload.embed_config or {}).get("external_open_url") or join_payload.launch_url,
        "embed_config": join_payload.embed_config,
        "host_controls": sess["host_controls_json"] or DEFAULT_HOST_CONTROLS,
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
                       COALESCE(ls.section_id, c.section_id)::text AS section_id,
                       ls.scheduled_start, ls.attendance_auto_sync
                FROM lms_live_sessions ls
                LEFT JOIN lms_courses c ON c.id = ls.course_id
                LEFT JOIN programs_or_grades pg ON pg.id = COALESCE(ls.grade_id, c.program_grade_id)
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
    lesson_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])
    where = ["d.course_id = CAST(:cid AS uuid)"]
    params: dict[str, Any] = {"cid": str(course_id)}
    if lesson_id:
        where.append("d.lesson_id = CAST(:lid AS uuid)")
        params["lid"] = str(lesson_id)
    rows = (
        await db.execute(
            text(
                f"""
                SELECT d.id::text AS id, d.course_id::text AS course_id, d.lesson_id::text AS lesson_id,
                       d.author_user_id::text AS author_user_id,
                       u.full_name_en AS author_name_en, u.full_name_ar AS author_name_ar,
                       d.title_ar, d.title_en, d.body,
                       d.is_pinned, d.is_resolved, d.is_locked, d.created_at
                FROM lms_discussions d
                LEFT JOIN users u ON u.id = d.author_user_id
                WHERE {" AND ".join(where)}
                ORDER BY d.is_pinned DESC, d.created_at DESC
                LIMIT 100
                """
            ),
            params,
        )
    ).mappings().all()
    disc_ids = [r["id"] for r in rows]
    replies_by_disc: dict[str, list[dict[str, Any]]] = {}
    if disc_ids:
        rep_rows = (
            await db.execute(
                text(
                    """
                    SELECT r.id::text AS id, r.discussion_id::text AS discussion_id,
                           r.parent_reply_id::text AS parent_reply_id,
                           r.author_user_id::text AS author_user_id,
                           u.full_name_en AS author_name_en, u.full_name_ar AS author_name_ar,
                           r.body, r.is_teacher_endorsed, r.created_at
                    FROM lms_discussion_replies r
                    LEFT JOIN users u ON u.id = r.author_user_id
                    WHERE r.discussion_id = ANY(CAST(:dids AS uuid[]))
                    ORDER BY r.created_at ASC
                    """
                ),
                {"dids": disc_ids},
            )
        ).mappings().all()
        for rr in rep_rows:
            replies_by_disc.setdefault(rr["discussion_id"], []).append(dict(rr))
    return [{**dict(r), "replies": replies_by_disc.get(r["id"], [])} for r in rows]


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



# ==============================================================================
# 5. EDUCATION UPGRADE PHASE 2 (Migration 0024)
#    Rich Course Builder, Assignments & Grading Queue, Course Analytics,
#    Live Video Classroom Host Control Panel & Attendance Heartbeats,
#    Video Media Studio (Magic-Byte Validation + HTTP 206 Byte-Range Streaming)
# ==============================================================================

MAX_VIDEO_UPLOAD_BYTES = 500 * 1024 * 1024  # 500 MB per lecture video
MAX_THUMBNAIL_BYTES = 8 * 1024 * 1024       # 8 MB cover/thumbnail
MAX_SUBTITLE_BYTES = 2 * 1024 * 1024        # 2 MB VTT/SRT subtitle

_BLOCKED_ACTIVE_EXTS: frozenset[str] = frozenset(
    {
        ".php", ".phtml", ".phar", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx",
        ".html", ".htm", ".xhtml", ".svg", ".xml", ".sh", ".bash", ".py", ".rb",
        ".pl", ".cgi", ".exe", ".dll", ".bat", ".cmd", ".msi", ".ps1", ".vbs",
        ".jar", ".jsp", ".asp", ".aspx", ".htaccess",
    }
)
_DISALLOWED_UPLOAD_MIMES: frozenset[str] = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "application/javascript",
        "text/javascript",
        "application/x-httpd-php",
        "text/x-php",
        "image/svg+xml",
        "application/x-msdownload",
        "application/x-sh",
    }
)
_SCRIPT_SNIPPET_RE = re.compile(r"<\s*/?\s*(script|iframe|object|embed|svg)\b", re.IGNORECASE)
_RANGE_HEADER_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _safe_tenant_slug(slug: str) -> str:
    cleaned = "".join(ch for ch in (slug or "").strip().lower() if ch.isalnum() or ch in {"-", "_"})
    if not cleaned or cleaned in {".", ".."}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid tenant slug.")
    return cleaned


def _is_student_or_parent_only(user: AuthenticatedUser) -> bool:
    roles = {r.strip().upper() for r in (user.roles or [])}
    return bool(roles) and roles.issubset({"STUDENT", "PARENT", "GUARDIAN"})


def _is_teacher_only(user: AuthenticatedUser) -> bool:
    roles = {r.strip().upper() for r in (user.roles or [])}
    return bool(roles) and roles.issubset({"TEACHER", "INSTRUCTOR", "FACULTY"})


def _require_lms_access(*permission_codes: str):
    async def _guard(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        for perm in permission_codes:
            if has_permission(user.permissions, perm):
                return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required LMS permission ({' or '.join(permission_codes)}).",
        )

    return _guard


def _check_filename_safety(filename: str | None) -> tuple[str, str]:
    orig = Path(filename or "").name
    if not orig or "\x00" in orig or "/" in orig or "\\" in orig:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename.")
    suffixes = [s.lower() for s in Path(orig).suffixes]
    if not suffixes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Filename must include an extension.")
    for suf in suffixes:
        if suf in _BLOCKED_ACTIVE_EXTS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Dangerous or double file extension '{suf}' is forbidden.",
            )
    return orig, suffixes[-1]


def _validate_video_magic(filename: str | None, content_type: str | None, raw: bytes) -> tuple[str, str, str]:
    orig, ext = _check_filename_safety(filename)
    claimed_mime = (content_type or "").split(";")[0].strip().lower()
    if claimed_mime in _DISALLOWED_UPLOAD_MIMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Disallowed video MIME type.")
    if ext not in {".mp4", ".webm"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only MP4 (.mp4) and WebM (.webm) video files are permitted.",
        )
    if len(raw) < 12:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Video file is empty or truncated.")
    if len(raw) > MAX_VIDEO_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Video file exceeds the 500 MB upload limit.",
        )

    if ext == ".mp4":
        # ISO Base Media File Format: 4-byte size + 'ftyp' box header
        if raw[4:8] != b"ftyp":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid MP4 file signature (missing ISO BMFF 'ftyp' magic bytes).",
            )
        return orig, ".mp4", "video/mp4"

    # WebM / Matroska EBML magic bytes: 0x1A 0x45 0xDF 0xA3
    if not raw.startswith(b"\x1a\x45\xdf\xa3"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid WebM file signature (missing EBML magic bytes).",
        )
    return orig, ".webm", "video/webm"


def _validate_image_magic(filename: str | None, content_type: str | None, raw: bytes) -> tuple[str, str, str]:
    orig, ext = _check_filename_safety(filename)
    claimed_mime = (content_type or "").split(";")[0].strip().lower()
    if claimed_mime in _DISALLOWED_UPLOAD_MIMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Disallowed image MIME type.")
    if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PNG, JPEG, and WebP images are permitted.",
        )
    if len(raw) < 12 or len(raw) > MAX_THUMBNAIL_BYTES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid image file size.")
    if ext == ".png" and raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return orig, ".png", "image/png"
    if ext in {".jpg", ".jpeg"} and raw.startswith(b"\xff\xd8\xff"):
        return orig, ".jpg", "image/jpeg"
    if ext == ".webp" and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return orig, ".webp", "image/webp"
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Image file signature does not match its declared extension.",
    )


def _validate_subtitle_bytes(filename: str | None, raw: bytes) -> tuple[str, str, bytes]:
    orig, ext = _check_filename_safety(filename)
    if ext not in {".vtt", ".srt"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Subtitles must be .vtt or .srt.")
    if not raw or len(raw) > MAX_SUBTITLE_BYTES or b"\x00" in raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid subtitle file.")
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Subtitles must be UTF-8 text.") from exc
    if _SCRIPT_SNIPPET_RE.search(decoded):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Active HTML/script tags forbidden in subtitles.")
    if ext == ".vtt":
        if not decoded.lstrip().startswith("WEBVTT"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid WebVTT file (must start with WEBVTT).")
        return orig, ".vtt", decoded.encode("utf-8")
    # Convert SRT timestamps (00:00:01,000 -> 00:00:01.000) to valid WebVTT on storage
    vtt_body = "WEBVTT\n\n" + re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", decoded.replace("\r\n", "\n"))
    return orig, ".vtt", vtt_body.encode("utf-8")


def _validate_submission_magic(filename: str | None, content_type: str | None, raw: bytes) -> tuple[str, str, str]:
    orig, ext = _check_filename_safety(filename)
    claimed_mime = (content_type or "").split(";")[0].strip().lower()
    if claimed_mime in _DISALLOWED_UPLOAD_MIMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Disallowed submission MIME type.")
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext}'.",
        )
    if not raw or len(raw) > MAX_SUBMISSION_BYTES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Submission file is empty or exceeds 15 MB.")
    if ext == ".pdf":
        if not raw.startswith(b"%PDF-"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid PDF signature.")
        return orig, ext, "application/pdf"
    if ext in {".png", ".jpg", ".jpeg", ".webp"}:
        return _validate_image_magic(orig, content_type, raw)
    if ext in {".docx", ".xlsx", ".pptx", ".zip"}:
        if not raw.startswith(b"PK\x03\x04"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid archive/OOXML signature for {ext}.")
        mime_map = {
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            ".zip": "application/zip",
        }
        return orig, ext, mime_map[ext]
    if ext == ".txt":
        if b"\x00" in raw:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Binary content rejected in .txt upload.")
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Text submission must be UTF-8.") from exc
        if _SCRIPT_SNIPPET_RE.search(txt):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Script tags forbidden in text submission.")
        return orig, ".txt", "text/plain; charset=utf-8"
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported extension '{ext}'.")


def _validate_video_external_url(source_type: str, raw_url: str) -> str:
    url = VideoProviderAdapter.validate_external_url("CUSTOM_URL", raw_url)
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    if source_type == "YOUTUBE":
        allowed = ("youtube.com", "youtu.be", "youtube-nocookie.com")
        if not any(host == d or host.endswith(f".{d}") for d in allowed):
            raise ValueError("YOUTUBE source_type requires a youtube.com or youtu.be HTTPS URL.")
    elif source_type == "VIMEO":
        allowed = ("vimeo.com", "player.vimeo.com")
        if not any(host == d or host.endswith(f".{d}") for d in allowed):
            raise ValueError("VIMEO source_type requires a vimeo.com HTTPS URL.")
    return url


def _store_tenant_media_file(tenant_slug: str, subdir_parts: tuple[str, ...], ext: str, raw: bytes) -> tuple[str, str]:
    safe_slug = _safe_tenant_slug(tenant_slug)
    root = MEDIA_ROOT.resolve()
    base_dir = root.joinpath(safe_slug, *subdir_parts).resolve()
    if not base_dir.is_relative_to(root):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid media directory.")
    base_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}{ext}"
    dest = (base_dir / stored_name).resolve()
    if not dest.is_relative_to(base_dir):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path escape detected.")
    dest.write_bytes(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    public_url = "/media/" + "/".join((safe_slug, *subdir_parts, stored_name))
    return public_url, checksum


def _resolve_tenant_media_file(storage_path: str | None, tenant_slug: str) -> Path:
    if not storage_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found.")
    safe_slug = _safe_tenant_slug(tenant_slug)
    prefix = f"/media/{safe_slug}/"
    if not storage_path.startswith(prefix) or ".." in storage_path or "\\" in storage_path:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-tenant media access forbidden.")
    rel = storage_path[len("/media/"):]
    root = MEDIA_ROOT.resolve()
    tenant_root = (root / safe_slug).resolve()
    full_path = (root / rel).resolve()
    if not full_path.is_relative_to(tenant_root) or not full_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media file not found on storage.")
    return full_path


async def _sync_live_attendance_to_daily(
    db: AsyncSession,
    *,
    live_attendance_id: str,
    student_id: str,
    section_id: str | None,
    scheduled_start: datetime,
    joined_at: datetime,
    left_at: datetime | None,
    updated_at: datetime,
    actor_user_id: str,
    attendance_auto_sync: bool,
) -> str | None:
    if not attendance_auto_sync or not section_id:
        return None
    _, derived_status = compute_live_attendance_metrics(
        joined_at=joined_at,
        left_at=left_at,
        scheduled_start=scheduled_start,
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
                "sec_id": section_id,
                "att_date": scheduled_start.date(),
                "st": derived_status,
                "chk_ts": joined_at,
                "uid": actor_user_id,
                "upd_ts": updated_at,
            },
        )
    ).mappings().first()
    if not sa_row:
        return None
    await db.execute(
        text(
            "UPDATE lms_live_attendance SET synced_attendance_id = CAST(:sa_id AS uuid) WHERE id = CAST(:la_id AS uuid)"
        ),
        {"sa_id": sa_row["id"], "la_id": live_attendance_id},
    )
    return sa_row["id"]


# ------------------------------------------------------------------
# 5.1 Rich LMS Course Detail, Cover Image, Reordering, Assignments, Grading Queue & Analytics
# ------------------------------------------------------------------
@lms_router.get("/courses/{course_id}")
async def get_lms_course_detail(
    course_id: UUID,
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns full course structure: metadata, ordered modules & lessons (with linked video/doc/live/assignment), assignments, discussions, and student progress."""
    course = (
        await db.execute(
            text(
                """
                SELECT c.id::text AS id, COALESCE(c.campus_id, pg.campus_id)::text AS campus_id,
                       c.program_grade_id::text AS program_grade_id, pg.code AS grade_code,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       c.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       c.subject_id::text AS subject_id, sc.code AS subject_code,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex,
                       c.teacher_id::text AS teacher_id,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       c.academic_year_id::text AS academic_year_id,
                       c.academic_term_id::text AS academic_term_id,
                       c.code, c.title_ar, c.title_en, c.description_ar, c.description_en,
                       c.cover_image_url, c.is_published, c.completion_rule,
                       c.prerequisite_course_id::text AS prerequisite_course_id,
                       c.offline_bundle_enabled,
                       c.delivery_mode, c.estimated_hours::float AS estimated_hours,
                       c.self_paced_retakes_unlimited,
                       c.mastery_pass_percent::float AS mastery_pass_percent,
                       c.mastery_exam_template_id::text AS mastery_exam_template_id,
                       c.lifetime_access, c.price_amount::float AS price_amount, c.currency_code,
                       (SELECT COUNT(*) FROM self_paced_chapters spc WHERE spc.lms_course_id = c.id AND spc.is_published = TRUE) AS chapter_count,
                       c.created_at
                FROM lms_courses c
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                JOIN subjects_courses sc ON sc.id = c.subject_id
                LEFT JOIN sections sec ON sec.id = c.section_id
                LEFT JOIN users u ON u.id = c.teacher_id
                WHERE c.id = CAST(:cid AS uuid)
                LIMIT 1
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().first()
    if not course:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found.")
    if course["campus_id"] and not _is_student_or_parent_only(current_user):
        assert_campus_access(current_user, course["campus_id"])
    if _is_student_or_parent_only(current_user) and not course["is_published"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Course is not published.")

    student_id = (
        await db.execute(
            text("SELECT id::text FROM students WHERE user_id = CAST(:uid AS uuid) LIMIT 1"),
            {"uid": current_user.user_id},
        )
    ).scalar_one_or_none()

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
                SELECT l.id::text AS id, l.module_id::text AS module_id, l.sequence_order,
                       l.title_ar, l.title_en, l.lesson_type, l.content_media_url, l.external_url,
                       l.body_html_ar, l.body_html_en, l.duration_seconds, l.is_downloadable,
                       l.transcript_ar, l.transcript_en, l.is_mandatory, l.is_published,
                       l.media_video_id::text AS media_video_id,
                       l.vault_doc_id::text AS vault_doc_id,
                       l.curriculum_resource_id::text AS curriculum_resource_id,
                       l.live_session_id::text AS live_session_id,
                       l.assignment_id::text AS assignment_id,
                       l.assessment_id::text AS assessment_id,
                       mv.title_en AS video_title_en, mv.title_ar AS video_title_ar,
                       mv.source_type AS video_source_type, mv.external_url AS video_external_url,
                       mv.duration_seconds AS video_duration_seconds, mv.chapters_json AS video_chapters_json,
                       mv.subtitle_path AS video_subtitle_path, mv.thumbnail_url AS video_thumbnail_url,
                       cr.title_en AS curriculum_resource_title_en, cr.title_ar AS curriculum_resource_title_ar,
                       cr.mime_type AS curriculum_resource_mime, cr.original_filename AS curriculum_resource_filename,
                       cr.page_count AS curriculum_resource_pages, cr.is_downloadable AS curriculum_resource_downloadable,
                       vd.title AS vault_doc_title_en, vd.title AS vault_doc_title_ar,
                       vd.mime_type AS vault_doc_mime, vd.original_filename AS vault_doc_filename,
                       ls.title_en AS live_title_en, ls.title_ar AS live_title_ar, ls.status AS live_status,
                       ls.provider AS live_provider, ls.scheduled_start AS live_scheduled_start
                FROM lms_lessons l
                LEFT JOIN media_studio_videos mv ON mv.id = l.media_video_id
                LEFT JOIN curriculum_resources cr ON cr.id = l.curriculum_resource_id
                LEFT JOIN vault_documents vd ON vd.id = l.vault_doc_id
                LEFT JOIN lms_live_sessions ls ON ls.id = l.live_session_id
                WHERE l.course_id = CAST(:cid AS uuid)
                ORDER BY l.sequence_order ASC
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().all()

    progress_by_lesson: dict[str, dict[str, Any]] = {}
    if student_id:
        p_rows = (
            await db.execute(
                text(
                    """
                    SELECT lesson_id::text AS lesson_id, status, watched_seconds,
                           last_position_seconds, completion_pct::float AS completion_pct,
                           completed_at, updated_at
                    FROM lms_lesson_progress
                    WHERE course_id = CAST(:cid AS uuid) AND student_id = CAST(:sid AS uuid)
                    """
                ),
                {"cid": str(course_id), "sid": student_id},
            )
        ).mappings().all()
        progress_by_lesson = {p["lesson_id"]: dict(p) for p in p_rows}

    by_mod: dict[str, list[dict[str, Any]]] = {}
    for l in lessons:
        ld = dict(l)
        if ld["media_video_id"]:
            ld["video_stream_url"] = (
                f"/api/v1/lms/videos/{ld['media_video_id']}/stream"
                if ld.get("video_source_type") == "UPLOAD_MP4"
                else None
            )
            ld["video_subtitle_url"] = (
                f"/api/v1/lms/videos/{ld['media_video_id']}/subtitles"
                if ld.get("video_subtitle_path")
                else None
            )
        if ld["curriculum_resource_id"]:
            ld["document_stream_url"] = f"/api/v1/curricula/resources/{ld['curriculum_resource_id']}/stream"
        elif ld["vault_doc_id"]:
            ld["document_stream_url"] = f"/api/v1/documents/vault/{ld['vault_doc_id']}/download?inline=true"
        ld["progress"] = progress_by_lesson.get(ld["id"])
        by_mod.setdefault(ld["module_id"], []).append(ld)

    assignments = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.course_id::text AS course_id,
                       a.module_id::text AS module_id, a.lesson_id::text AS lesson_id,
                       a.title_ar, a.title_en, a.instructions_ar, a.instructions_en,
                       a.rubric_criteria_json, a.max_score::float AS max_score,
                       a.due_at, a.late_policy, a.late_penalty_pct_per_day::float AS late_penalty_pct_per_day,
                       a.max_late_days, a.allow_resubmission, a.is_published, a.created_at,
                       (SELECT COUNT(*) FROM lms_assignment_submissions s WHERE s.assignment_id = a.id) AS submission_count,
                       (SELECT COUNT(*) FROM lms_assignment_submissions s WHERE s.assignment_id = a.id AND s.status IN ('SUBMITTED', 'RESUBMITTED')) AS pending_grading_count
                FROM lms_assignments a
                WHERE a.course_id = CAST(:cid AS uuid)
                ORDER BY a.due_at ASC
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().all()

    my_subs_by_asgn: dict[str, dict[str, Any]] = {}
    if student_id:
        s_rows = (
            await db.execute(
                text(
                    """
                    SELECT DISTINCT ON (assignment_id)
                           id::text AS id, assignment_id::text AS assignment_id,
                           version_number, status, submission_text, file_media_url,
                           original_filename, raw_score::float AS raw_score,
                           final_score::float AS final_score, instructor_feedback,
                           is_late, submitted_at, graded_at
                    FROM lms_assignment_submissions
                    WHERE student_id = CAST(:sid AS uuid)
                      AND assignment_id IN (SELECT id FROM lms_assignments WHERE course_id = CAST(:cid AS uuid))
                    ORDER BY assignment_id, version_number DESC
                    """
                ),
                {"sid": student_id, "cid": str(course_id)},
            )
        ).mappings().all()
        my_subs_by_asgn = {s["assignment_id"]: dict(s) for s in s_rows}

    total_mandatory = sum(1 for l in lessons if l["is_mandatory"] and l["is_published"])
    done_mandatory = sum(
        1
        for l in lessons
        if l["is_mandatory"]
        and l["is_published"]
        and (progress_by_lesson.get(l["id"], {}).get("status") == "COMPLETED")
    )
    completion_pct = float(
        compute_course_progress_percentage(
            total_mandatory_lessons=total_mandatory,
            completed_mandatory_lessons=done_mandatory,
        )
    )

    return {
        **dict(course),
        "modules": [{**dict(m), "lessons": by_mod.get(m["id"], [])} for m in modules],
        "assignments": [{**dict(a), "my_submission": my_subs_by_asgn.get(a["id"])} for a in assignments],
        "student_completion_pct": completion_pct,
    }


@lms_router.post("/courses/{course_id}/cover")
async def upload_course_cover_image(
    course_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])
    raw = await file.read()
    _, ext, mime = _validate_image_magic(file.filename, file.content_type, raw)
    public_url, sha = _store_tenant_media_file(tenant.slug, ("lms", "covers"), ext, raw)
    await db.execute(
        text("UPDATE lms_courses SET cover_image_url = :u, updated_at = NOW() WHERE id = CAST(:cid AS uuid)"),
        {"u": public_url, "cid": str(course_id)},
    )
    await db.commit()
    return {"course_id": str(course_id), "cover_image_url": public_url, "mime_type": mime, "sha256_hash": sha}


@lms_router.post("/courses/{course_id}/modules/reorder")
async def reorder_course_modules(
    course_id: UUID,
    payload: ReorderIdsPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])
    # Two-phase update avoids UNIQUE(course_id, sequence_order) collisions (with CHECK >= 1 -> offset +10000)
    ids = [str(x) for x in payload.ordered_ids]
    for idx, mid in enumerate(ids, start=1):
        await db.execute(
            text(
                "UPDATE lms_modules SET sequence_order = :tmp, updated_at = NOW() WHERE id = CAST(:mid AS uuid) AND course_id = CAST(:cid AS uuid)"
            ),
            {"tmp": 10000 + idx, "mid": mid, "cid": str(course_id)},
        )
    for idx, mid in enumerate(ids, start=1):
        await db.execute(
            text(
                "UPDATE lms_modules SET sequence_order = :seq, updated_at = NOW() WHERE id = CAST(:mid AS uuid) AND course_id = CAST(:cid AS uuid)"
            ),
            {"seq": idx, "mid": mid, "cid": str(course_id)},
        )
    await db.commit()
    return {"course_id": str(course_id), "reordered_count": len(ids)}


@lms_router.post("/modules/{module_id}/lessons/reorder")
async def reorder_module_lessons(
    module_id: UUID,
    payload: ReorderIdsPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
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
    ids = [str(x) for x in payload.ordered_ids]
    for idx, lid in enumerate(ids, start=1):
        await db.execute(
            text(
                "UPDATE lms_lessons SET sequence_order = :tmp, updated_at = NOW() WHERE id = CAST(:lid AS uuid) AND module_id = CAST(:mid AS uuid)"
            ),
            {"tmp": 10000 + idx, "lid": lid, "mid": str(module_id)},
        )
    for idx, lid in enumerate(ids, start=1):
        await db.execute(
            text(
                "UPDATE lms_lessons SET sequence_order = :seq, updated_at = NOW() WHERE id = CAST(:lid AS uuid) AND module_id = CAST(:mid AS uuid)"
            ),
            {"seq": idx, "lid": lid, "mid": str(module_id)},
        )
    await db.commit()
    return {"module_id": str(module_id), "reordered_count": len(ids)}


@lms_router.get("/assignments")
async def list_lms_assignments(
    course_id: UUID | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if course_id:
        where.append("a.course_id = CAST(:cid AS uuid)")
        params["cid"] = str(course_id)
    if overdue_only:
        where.append("a.due_at < NOW()")
    if _is_student_or_parent_only(current_user):
        where.append("a.is_published = TRUE AND c.is_published = TRUE")
    elif not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("COALESCE(c.campus_id, pg.campus_id) = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT a.id::text AS id, a.course_id::text AS course_id,
                       c.code AS course_code, c.title_en AS course_title_en, c.title_ar AS course_title_ar,
                       a.module_id::text AS module_id, a.lesson_id::text AS lesson_id,
                       a.title_ar, a.title_en, a.instructions_ar, a.instructions_en,
                       a.rubric_criteria_json, a.max_score::float AS max_score,
                       a.due_at, a.late_policy, a.late_penalty_pct_per_day::float AS late_penalty_pct_per_day,
                       a.max_late_days, a.allow_resubmission, a.is_published, a.created_at,
                       (SELECT COUNT(*) FROM lms_assignment_submissions s WHERE s.assignment_id = a.id) AS submission_count,
                       (SELECT COUNT(*) FROM lms_assignment_submissions s WHERE s.assignment_id = a.id AND s.status IN ('SUBMITTED', 'RESUBMITTED')) AS pending_grading_count
                FROM lms_assignments a
                JOIN lms_courses c ON c.id = a.course_id
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                WHERE {" AND ".join(where)}
                ORDER BY a.due_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@lms_router.patch("/assignments/{assignment_id}")
async def update_lms_assignment(
    assignment_id: UUID,
    payload: AssignmentUpdate,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT course_id::text AS course_id FROM lms_assignments WHERE id = CAST(:aid AS uuid)"),
            {"aid": str(assignment_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found.")
    course = await _resolve_course_with_campus(db, existing["course_id"])
    assert_campus_access(current_user, course["campus_id"])
    upd = payload.model_dump(exclude_unset=True)
    row = (
        await db.execute(
            text(
                """
                UPDATE lms_assignments
                SET title_ar = COALESCE(:t_ar, title_ar),
                    title_en = COALESCE(:t_en, title_en),
                    instructions_ar = COALESCE(:i_ar, instructions_ar),
                    instructions_en = COALESCE(:i_en, instructions_en),
                    rubric_criteria_json = COALESCE(CAST(:rub AS jsonb), rubric_criteria_json),
                    max_score = COALESCE(:max_sc, max_score),
                    due_at = COALESCE(:due_at, due_at),
                    late_policy = COALESCE(:lpol, late_policy),
                    late_penalty_pct_per_day = COALESCE(:lpen, late_penalty_pct_per_day),
                    max_late_days = COALESCE(:max_ld, max_late_days),
                    allow_resubmission = COALESCE(:resub, allow_resubmission),
                    is_published = COALESCE(:pub, is_published),
                    vault_doc_id = COALESCE(CAST(:vd_id AS uuid), vault_doc_id),
                    updated_at = NOW()
                WHERE id = CAST(:aid AS uuid)
                RETURNING id::text AS id, course_id::text AS course_id, title_ar, title_en,
                          max_score::float AS max_score, due_at, late_policy, is_published, updated_at
                """
            ),
            {
                "aid": str(assignment_id),
                "t_ar": upd.get("title_ar"),
                "t_en": upd.get("title_en"),
                "i_ar": upd.get("instructions_ar"),
                "i_en": upd.get("instructions_en"),
                "rub": json.dumps(upd["rubric_criteria_json"], ensure_ascii=False) if "rubric_criteria_json" in upd else None,
                "max_sc": str(upd["max_score"]) if upd.get("max_score") is not None else None,
                "due_at": upd.get("due_at"),
                "lpol": upd.get("late_policy"),
                "lpen": str(upd["late_penalty_pct_per_day"]) if upd.get("late_penalty_pct_per_day") is not None else None,
                "max_ld": upd.get("max_late_days"),
                "resub": upd.get("allow_resubmission"),
                "pub": upd.get("is_published"),
                "vd_id": str(upd["vault_doc_id"]) if upd.get("vault_doc_id") else None,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.delete("/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_lms_assignment(
    assignment_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
):
    existing = (
        await db.execute(
            text("SELECT course_id::text AS course_id FROM lms_assignments WHERE id = CAST(:aid AS uuid)"),
            {"aid": str(assignment_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found.")
    course = await _resolve_course_with_campus(db, existing["course_id"])
    assert_campus_access(current_user, course["campus_id"])
    await db.execute(text("DELETE FROM lms_assignments WHERE id = CAST(:aid AS uuid)"), {"aid": str(assignment_id)})
    await db.commit()


@lms_router.post("/assignments/{assignment_id}/submissions/upload", status_code=status.HTTP_201_CREATED)
async def upload_assignment_submission_file(
    assignment_id: UUID,
    file: UploadFile = File(...),
    submission_text: str | None = Form(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.assignments.submit")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Uploads a magic-byte validated assignment submission file into tenant-confined /media/<slug>/lms/submissions/."""
    asgn = (
        await db.execute(
            text(
                "SELECT id::text AS id, due_at, late_policy, max_late_days, allow_resubmission FROM lms_assignments WHERE id = CAST(:aid AS uuid)"
            ),
            {"aid": str(assignment_id)},
        )
    ).mappings().first()
    if not asgn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found.")

    student_id = await _resolve_student_id_for_user(db, current_user.user_id)
    raw = await file.read()
    orig_name, ext, canonical_mime = _validate_submission_magic(file.filename, file.content_type, raw)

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
    next_status = "RESUBMITTED" if prev and prev["status"] in {"SUBMITTED", "GRADED"} else "SUBMITTED"
    if prev:
        if not asgn["allow_resubmission"] and prev["status"] in {"SUBMITTED", "GRADED"}:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Resubmission is disabled.")
        try:
            validate_assignment_submission_transition(prev["status"], next_status)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    now_utc = datetime.now(_tz.utc)
    is_late = now_utc > asgn["due_at"]
    if is_late and asgn["late_policy"] == "REJECT_LATE":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Late submissions are rejected.")

    public_url, checksum = _store_tenant_media_file(tenant.slug, ("lms", "submissions"), ext, raw)
    ver = int(prev["version_number"]) + 1 if prev else 1

    row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_assignment_submissions (
                    assignment_id, student_id, version_number, status,
                    submission_text, file_media_url, original_filename, mime_type,
                    size_bytes, sha256_hash, is_late, submitted_at
                )
                VALUES (
                    CAST(:aid AS uuid), CAST(:sid AS uuid), :ver, :st,
                    :txt, :murl, :orig, :mime, :sz, :sha, :late, :now_ts
                )
                RETURNING id::text AS id, assignment_id::text AS assignment_id,
                          student_id::text AS student_id, version_number, status,
                          submission_text, file_media_url, original_filename,
                          mime_type, size_bytes, sha256_hash, is_late, submitted_at
                """
            ),
            {
                "aid": str(assignment_id),
                "sid": student_id,
                "ver": ver,
                "st": next_status,
                "txt": submission_text,
                "murl": public_url,
                "orig": orig_name[:255],
                "mime": canonical_mime[:128],
                "sz": len(raw),
                "sha": checksum,
                "late": is_late,
                "now_ts": now_utc,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.get("/assignments/{assignment_id}/submissions")
async def list_lms_assignment_submissions(
    assignment_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.submissions.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    asgn = (
        await db.execute(
            text("SELECT course_id::text AS course_id FROM lms_assignments WHERE id = CAST(:aid AS uuid)"),
            {"aid": str(assignment_id)},
        )
    ).mappings().first()
    if not asgn:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found.")
    course = await _resolve_course_with_campus(db, asgn["course_id"])
    assert_campus_access(current_user, course["campus_id"])

    rows = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.assignment_id::text AS assignment_id,
                       s.student_id::text AS student_id,
                       st.admission_no, st.full_name_en, st.full_name_ar,
                       s.version_number, s.status, s.submission_text, s.file_media_url,
                       s.original_filename, s.mime_type, s.size_bytes,
                       s.rubric_scores_json, s.is_late, s.late_days,
                       s.raw_score::float AS raw_score, s.final_score::float AS final_score,
                       s.instructor_feedback, s.submitted_at, s.graded_at
                FROM lms_assignment_submissions s
                JOIN students st ON st.id = s.student_id
                WHERE s.assignment_id = CAST(:aid AS uuid)
                ORDER BY s.submitted_at DESC NULLS LAST, s.created_at DESC
                """
            ),
            {"aid": str(assignment_id)},
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@lms_router.get("/assignment-submissions/{submission_id}/download")
async def download_assignment_submission_file(
    submission_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.submissions.read", "lms.assignments.submit", "portal.self.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    row = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.student_id::text AS student_id,
                       st.user_id::text AS student_user_id,
                       s.file_media_url, s.original_filename, s.mime_type,
                       COALESCE(c.campus_id, pg.campus_id)::text AS campus_id
                FROM lms_assignment_submissions s
                JOIN students st ON st.id = s.student_id
                JOIN lms_assignments a ON a.id = s.assignment_id
                JOIN lms_courses c ON c.id = a.course_id
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                WHERE s.id = CAST(:sub_id AS uuid)
                LIMIT 1
                """
            ),
            {"sub_id": str(submission_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    if _is_student_or_parent_only(current_user):
        if row["student_user_id"] != current_user.user_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot access another student's submission.")
    elif row["campus_id"]:
        assert_campus_access(current_user, row["campus_id"])
    file_path = _resolve_tenant_media_file(row["file_media_url"], tenant.slug)
    return Response(
        content=file_path.read_bytes(),
        media_type=row["mime_type"] or "application/octet-stream",
        headers={
            "Content-Disposition": f'inline; filename="{row["original_filename"] or file_path.name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@lms_router.get("/grading-queue")
async def get_lms_grading_queue(
    course_id: UUID | None = Query(default=None),
    status_filter: Literal["PENDING", "GRADED", "ALL"] = Query(default="PENDING"),
    current_user: AuthenticatedUser = Depends(require_permission("lms.submissions.grade")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if course_id:
        where.append("a.course_id = CAST(:cid AS uuid)")
        params["cid"] = str(course_id)
    if status_filter == "PENDING":
        where.append("s.status IN ('SUBMITTED', 'RESUBMITTED')")
    elif status_filter == "GRADED":
        where.append("s.status = 'GRADED'")
    if not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("COALESCE(c.campus_id, pg.campus_id) = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS id, s.assignment_id::text AS assignment_id,
                       a.course_id::text AS course_id, c.code AS course_code,
                       c.title_en AS course_title_en, c.title_ar AS course_title_ar,
                       a.title_en AS assignment_title_en, a.title_ar AS assignment_title_ar,
                       a.max_score::float AS max_score, a.due_at, a.rubric_criteria_json,
                       s.student_id::text AS student_id,
                       st.admission_no, st.full_name_en AS student_name_en, st.full_name_ar AS student_name_ar,
                       s.version_number, s.status, s.submission_text, s.file_media_url,
                       s.original_filename, s.mime_type, s.is_late, s.late_days,
                       s.raw_score::float AS raw_score, s.final_score::float AS final_score,
                       s.instructor_feedback, s.submitted_at, s.graded_at
                FROM lms_assignment_submissions s
                JOIN lms_assignments a ON a.id = s.assignment_id
                JOIN lms_courses c ON c.id = a.course_id
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                JOIN students st ON st.id = s.student_id
                WHERE {" AND ".join(where)}
                ORDER BY CASE WHEN s.status IN ('SUBMITTED', 'RESUBMITTED') THEN 0 ELSE 1 END,
                         s.submitted_at ASC NULLS LAST
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@lms_router.get("/courses/{course_id}/analytics")
async def get_course_analytics(
    course_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    course = await _resolve_course_with_campus(db, str(course_id))
    assert_campus_access(current_user, course["campus_id"])

    summary = (
        await db.execute(
            text(
                """
                SELECT
                    (SELECT COUNT(*) FROM lms_modules WHERE course_id = CAST(:cid AS uuid)) AS modules_count,
                    (SELECT COUNT(*) FROM lms_lessons WHERE course_id = CAST(:cid AS uuid)) AS lessons_count,
                    (SELECT COUNT(*) FROM lms_lessons WHERE course_id = CAST(:cid AS uuid) AND is_mandatory = TRUE) AS mandatory_lessons_count,
                    (SELECT COUNT(DISTINCT student_id) FROM lms_lesson_progress WHERE course_id = CAST(:cid AS uuid)) AS active_students,
                    (SELECT COALESCE(SUM(watched_seconds), 0) FROM lms_lesson_progress WHERE course_id = CAST(:cid AS uuid)) AS total_watch_seconds,
                    (SELECT COALESCE(AVG(completion_pct), 0) FROM lms_lesson_progress WHERE course_id = CAST(:cid AS uuid)) AS avg_lesson_completion_pct,
                    (SELECT COUNT(*) FROM lms_assignments WHERE course_id = CAST(:cid AS uuid)) AS assignments_count,
                    (SELECT COUNT(*) FROM lms_assignments WHERE course_id = CAST(:cid AS uuid) AND due_at < NOW()) AS overdue_assignments_count,
                    (SELECT COUNT(*) FROM lms_assignment_submissions s JOIN lms_assignments a ON a.id = s.assignment_id WHERE a.course_id = CAST(:cid AS uuid) AND s.status IN ('SUBMITTED', 'RESUBMITTED')) AS pending_grading_count
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().one()

    lesson_heatmap = (
        await db.execute(
            text(
                """
                SELECT l.id::text AS lesson_id, l.title_en, l.title_ar, l.lesson_type,
                       COUNT(p.id) AS learners_started,
                       COUNT(p.id) FILTER (WHERE p.status = 'COMPLETED') AS learners_completed,
                       COALESCE(SUM(p.watched_seconds), 0) AS total_watch_seconds,
                       ROUND(COALESCE(AVG(p.completion_pct), 0)::numeric, 1)::float AS avg_completion_pct
                FROM lms_lessons l
                LEFT JOIN lms_lesson_progress p ON p.lesson_id = l.id
                WHERE l.course_id = CAST(:cid AS uuid)
                GROUP BY l.id, l.title_en, l.title_ar, l.lesson_type, l.sequence_order
                ORDER BY l.sequence_order ASC
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().all()

    student_progress = (
        await db.execute(
            text(
                """
                SELECT st.id::text AS student_id, st.admission_no, st.full_name_en, st.full_name_ar,
                       COUNT(p.id) FILTER (WHERE p.status = 'COMPLETED') AS completed_lessons,
                       COALESCE(SUM(p.watched_seconds), 0) AS watch_seconds,
                       ROUND(COALESCE(AVG(p.completion_pct), 0)::numeric, 1)::float AS avg_completion_pct,
                       MAX(p.updated_at) AS last_activity_at
                FROM lms_lesson_progress p
                JOIN students st ON st.id = p.student_id
                WHERE p.course_id = CAST(:cid AS uuid)
                GROUP BY st.id, st.admission_no, st.full_name_en, st.full_name_ar
                ORDER BY avg_completion_pct DESC, watch_seconds DESC
                LIMIT 100
                """
            ),
            {"cid": str(course_id)},
        )
    ).mappings().all()

    return {
        "course_id": str(course_id),
        "course_code": course["code"],
        "title_en": course["title_en"],
        "title_ar": course["title_ar"],
        "modules_count": int(summary["modules_count"] or 0),
        "lessons_count": int(summary["lessons_count"] or 0),
        "mandatory_lessons_count": int(summary["mandatory_lessons_count"] or 0),
        "active_students": int(summary["active_students"] or 0),
        "total_watch_seconds": int(summary["total_watch_seconds"] or 0),
        "avg_lesson_completion_pct": round(float(summary["avg_lesson_completion_pct"] or 0.0), 1),
        "assignments_count": int(summary["assignments_count"] or 0),
        "overdue_assignments_count": int(summary["overdue_assignments_count"] or 0),
        "pending_grading_count": int(summary["pending_grading_count"] or 0),
        "lesson_heatmap": [dict(r) for r in lesson_heatmap],
        "student_progress": [dict(r) for r in student_progress],
    }


@lms_router.get("/analytics/overview")
async def get_lms_analytics_overview(
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Rich LMS analytics overview: completion %, watch-time, overdue assignments, pending grading & subject heatmap."""
    campus_filter = ""
    params: dict[str, Any] = {}
    if not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return {
                "total_courses": 0,
                "published_courses": 0,
                "total_lessons": 0,
                "active_learners": 0,
                "completion_rate_pct": 0.0,
                "total_watch_seconds": 0,
                "video_studio_count": 0,
                "live_sessions_count": 0,
                "live_now_count": 0,
                "overdue_assignments_count": 0,
                "pending_grading_count": 0,
                "subject_heatmap": [],
            }
        campus_filter = "AND COALESCE(c.campus_id, pg.campus_id) = ANY(CAST(:allowed AS uuid[]))"
        params["allowed"] = current_user.campus_ids

    kpis = (
        await db.execute(
            text(
                f"""
                SELECT
                    COUNT(DISTINCT c.id) AS total_courses,
                    COUNT(DISTINCT c.id) FILTER (WHERE c.is_published = TRUE) AS published_courses,
                    (SELECT COUNT(*) FROM lms_lessons l JOIN lms_courses c2 ON c2.id = l.course_id JOIN programs_or_grades pg2 ON pg2.id = c2.program_grade_id WHERE 1=1 {campus_filter.replace('c.', 'c2.').replace('pg.', 'pg2.')}) AS total_lessons,
                    (SELECT COUNT(DISTINCT p.student_id) FROM lms_lesson_progress p JOIN lms_courses c2 ON c2.id = p.course_id JOIN programs_or_grades pg2 ON pg2.id = c2.program_grade_id WHERE 1=1 {campus_filter.replace('c.', 'c2.').replace('pg.', 'pg2.')}) AS active_learners,
                    (SELECT COALESCE(AVG(p.completion_pct), 0) FROM lms_lesson_progress p JOIN lms_courses c2 ON c2.id = p.course_id JOIN programs_or_grades pg2 ON pg2.id = c2.program_grade_id WHERE 1=1 {campus_filter.replace('c.', 'c2.').replace('pg.', 'pg2.')}) AS avg_completion_pct,
                    (SELECT COALESCE(SUM(p.watched_seconds), 0) FROM lms_lesson_progress p JOIN lms_courses c2 ON c2.id = p.course_id JOIN programs_or_grades pg2 ON pg2.id = c2.program_grade_id WHERE 1=1 {campus_filter.replace('c.', 'c2.').replace('pg.', 'pg2.')}) AS total_watch_seconds,
                    (SELECT COUNT(*) FROM media_studio_videos) AS video_studio_count,
                    (SELECT COUNT(*) FROM lms_live_sessions) AS live_sessions_count,
                    (SELECT COUNT(*) FROM lms_live_sessions WHERE status = 'LIVE') AS live_now_count,
                    (SELECT COUNT(*) FROM lms_assignments a JOIN lms_courses c2 ON c2.id = a.course_id JOIN programs_or_grades pg2 ON pg2.id = c2.program_grade_id WHERE a.due_at < NOW() {campus_filter.replace('c.', 'c2.').replace('pg.', 'pg2.')}) AS overdue_assignments_count,
                    (SELECT COUNT(*) FROM lms_assignment_submissions s JOIN lms_assignments a ON a.id = s.assignment_id JOIN lms_courses c2 ON c2.id = a.course_id JOIN programs_or_grades pg2 ON pg2.id = c2.program_grade_id WHERE s.status IN ('SUBMITTED', 'RESUBMITTED') {campus_filter.replace('c.', 'c2.').replace('pg.', 'pg2.')}) AS pending_grading_count
                FROM lms_courses c
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                WHERE 1=1 {campus_filter}
                """
            ),
            params,
        )
    ).mappings().one()

    heatmap = (
        await db.execute(
            text(
                f"""
                SELECT sc.id::text AS subject_id, sc.code AS subject_code,
                       sc.name_en AS subject_en, sc.name_ar AS subject_ar,
                       COALESCE(sc.color_hex, '#4F46E5') AS color_hex,
                       COUNT(DISTINCT c.id) AS courses_count,
                       COUNT(DISTINCT l.id) AS lessons_count,
                       COUNT(DISTINCT p.student_id) AS active_students,
                       COALESCE(SUM(p.watched_seconds), 0) AS watch_seconds,
                       ROUND(COALESCE(AVG(p.completion_pct), 0)::numeric, 1)::float AS completion_pct
                FROM lms_courses c
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                JOIN subjects_courses sc ON sc.id = c.subject_id
                LEFT JOIN lms_lessons l ON l.course_id = c.id
                LEFT JOIN lms_lesson_progress p ON p.lesson_id = l.id
                WHERE 1=1 {campus_filter}
                GROUP BY sc.id, sc.code, sc.name_en, sc.name_ar, sc.color_hex
                ORDER BY watch_seconds DESC, courses_count DESC
                LIMIT 20
                """
            ),
            params,
        )
    ).mappings().all()

    return {
        "total_courses": int(kpis["total_courses"] or 0),
        "published_courses": int(kpis["published_courses"] or 0),
        "total_lessons": int(kpis["total_lessons"] or 0),
        "active_learners": int(kpis["active_learners"] or 0),
        "completion_rate_pct": round(float(kpis["avg_completion_pct"] or 0.0), 1),
        "total_watch_seconds": int(kpis["total_watch_seconds"] or 0),
        "video_studio_count": int(kpis["video_studio_count"] or 0),
        "live_sessions_count": int(kpis["live_sessions_count"] or 0),
        "live_now_count": int(kpis["live_now_count"] or 0),
        "overdue_assignments_count": int(kpis["overdue_assignments_count"] or 0),
        "pending_grading_count": int(kpis["pending_grading_count"] or 0),
        "subject_heatmap": [dict(r) for r in heatmap],
    }


@lms_router.get("/portal/my-courses")
async def get_portal_my_courses(
    student_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Portal endpoint returning scoped published courses, resume progress, and live/upcoming classrooms."""
    roles = {r.strip().upper() for r in (current_user.roles or [])}
    target_student_id: str | None = None
    grade_ids: list[str] = []
    section_ids: list[str] = []

    if "STUDENT" in roles:
        st = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id, se.program_grade_id::text AS gid, se.section_id::text AS sec_id
                    FROM students s
                    LEFT JOIN student_enrollments se ON se.student_id = s.id AND se.enrollment_status IN ('ENROLLED', 'PROMOTED')
                    WHERE s.user_id = CAST(:uid AS uuid)
                    LIMIT 1
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().first()
        if st:
            target_student_id = st["id"]
            if st["gid"]:
                grade_ids.append(st["gid"])
            if st["sec_id"]:
                section_ids.append(st["sec_id"])
    elif "PARENT" in roles:
        kids = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id, se.program_grade_id::text AS gid, se.section_id::text AS sec_id
                    FROM students s
                    JOIN student_guardians sg ON sg.student_id = s.id
                    JOIN guardians g ON g.id = sg.guardian_id
                    LEFT JOIN student_enrollments se ON se.student_id = s.id AND se.enrollment_status IN ('ENROLLED', 'PROMOTED')
                    WHERE g.user_id = CAST(:uid AS uuid)
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().all()
        valid_ids = {k["id"] for k in kids}
        if student_id and str(student_id) in valid_ids:
            target_student_id = str(student_id)
            for k in kids:
                if k["id"] == target_student_id:
                    if k["gid"]:
                        grade_ids.append(k["gid"])
                    if k["sec_id"]:
                        section_ids.append(k["sec_id"])
        elif kids:
            target_student_id = kids[0]["id"]
            for k in kids:
                if k["gid"]:
                    grade_ids.append(k["gid"])
                if k["sec_id"]:
                    section_ids.append(k["sec_id"])

    where_c = ["c.is_published = TRUE"]
    params_c: dict[str, Any] = {"sid": target_student_id, "uid": current_user.user_id}
    if grade_ids and _is_student_or_parent_only(current_user):
        where_c.append(
            "(c.program_grade_id = ANY(CAST(:gids AS uuid[])) OR (c.delivery_mode = 'SELF_PACED_CHAPTERS' AND c.section_id IS NULL) OR EXISTS (SELECT 1 FROM learner_chapter_progress lcp0 WHERE lcp0.lms_course_id = c.id AND lcp0.user_id = CAST(:uid AS uuid)))"
        )
        params_c["gids"] = grade_ids
    if section_ids and _is_student_or_parent_only(current_user):
        where_c.append("(c.section_id IS NULL OR c.section_id = ANY(CAST(:sec_ids AS uuid[])))")
        params_c["sec_ids"] = section_ids

    course_rows = (
        await db.execute(
            text(
                f"""
                SELECT c.id::text AS id, c.code, c.title_en, c.title_ar,
                       c.description_en, c.description_ar, c.cover_image_url,
                       c.delivery_mode, c.estimated_hours::float AS estimated_hours,
                       c.self_paced_retakes_unlimited,
                       c.mastery_pass_percent::float AS mastery_pass_percent,
                       c.mastery_exam_template_id::text AS mastery_exam_template_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       (SELECT COUNT(*) FROM lms_lessons l WHERE l.course_id = c.id AND l.is_published = TRUE) AS lesson_count,
                       (SELECT COUNT(*) FROM lms_lesson_progress p WHERE p.course_id = c.id AND p.student_id = CAST(:sid AS uuid) AND p.status = 'COMPLETED') AS completed_lessons,
                       (SELECT COALESCE(SUM(p.watched_seconds), 0) FROM lms_lesson_progress p WHERE p.course_id = c.id AND p.student_id = CAST(:sid AS uuid)) AS watched_seconds,
                       (SELECT COUNT(*) FROM self_paced_chapters spc WHERE spc.lms_course_id = c.id AND spc.is_published = TRUE) AS chapter_count,
                       (SELECT COUNT(*) FROM self_paced_topics spt JOIN self_paced_chapters spc2 ON spc2.id = spt.chapter_id WHERE spc2.lms_course_id = c.id AND spc2.is_published = TRUE) AS topic_count,
                       lcp.progress_percent::float AS self_paced_progress_pct,
                       COALESCE(lcp.quiz_passed, FALSE) AS quiz_passed,
                       lcp.best_quiz_score::float AS best_quiz_score
                FROM lms_courses c
                JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                JOIN subjects_courses sc ON sc.id = c.subject_id
                LEFT JOIN sections sec ON sec.id = c.section_id
                LEFT JOIN users u ON u.id = c.teacher_id
                LEFT JOIN learner_chapter_progress lcp ON lcp.lms_course_id = c.id AND lcp.user_id = CAST(:uid AS uuid)
                WHERE {" AND ".join(where_c)}
                ORDER BY c.created_at DESC
                LIMIT 50
                """
            ),
            params_c,
        )
    ).mappings().all()

    courses_out = []
    for r in course_rows:
        lc = int(r["lesson_count"] or 0)
        cc = int(r["completed_lessons"] or 0)
        sp_pct = float(r["self_paced_progress_pct"]) if r["self_paced_progress_pct"] is not None else 0.0
        tc = int(r["topic_count"] or 0)
        if lc > 0:
            pct = round((cc / lc) * 100.0, 1)
        elif tc > 0:
            pct = round(sp_pct, 1)
        else:
            pct = 0.0
        courses_out.append({**dict(r), "completion_pct": pct})

    where_ls = ["ls.status IN ('LIVE', 'SCHEDULED')"]
    params_ls: dict[str, Any] = {}
    if _is_student_or_parent_only(current_user) and (grade_ids or section_ids):
        scope_parts = []
        if section_ids:
            scope_parts.append("COALESCE(ls.section_id, c.section_id) = ANY(CAST(:sec_ids AS uuid[]))")
            params_ls["sec_ids"] = section_ids
        if grade_ids:
            scope_parts.append(
                "(COALESCE(ls.section_id, c.section_id) IS NULL AND COALESCE(ls.grade_id, c.program_grade_id) = ANY(CAST(:gids AS uuid[])))"
            )
            params_ls["gids"] = grade_ids
        scope_parts.append("(ls.grade_id IS NULL AND ls.section_id IS NULL AND ls.course_id IS NULL)")
        where_ls.append("(" + " OR ".join(scope_parts) + ")")

    live_rows = (
        await db.execute(
            text(
                f"""
                SELECT ls.id::text AS id, ls.course_id::text AS course_id,
                       ls.title_en, ls.title_ar, ls.provider, ls.room_code,
                       COALESCE(ls.join_url, ls.meeting_url) AS join_url,
                       ls.status, ls.scheduled_start, ls.scheduled_end, ls.started_at,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar
                FROM lms_live_sessions ls
                LEFT JOIN lms_courses c ON c.id = ls.course_id
                LEFT JOIN programs_or_grades pg ON pg.id = COALESCE(ls.grade_id, c.program_grade_id)
                LEFT JOIN sections sec ON sec.id = COALESCE(ls.section_id, c.section_id)
                LEFT JOIN subjects_courses sc ON sc.id = COALESCE(ls.subject_id, c.subject_id)
                LEFT JOIN users u ON u.id = COALESCE(ls.teacher_id, ls.host_teacher_id)
                WHERE {" AND ".join(where_ls)}
                ORDER BY CASE WHEN ls.status = 'LIVE' THEN 0 ELSE 1 END, ls.scheduled_start ASC
                LIMIT 20
                """
            ),
            params_ls,
        )
    ).mappings().all()

    return {
        "student_id": target_student_id,
        "courses": courses_out,
        "live_sessions": [dict(r) for r in live_rows],
    }


# ------------------------------------------------------------------
# 5.2 Live Video Classroom Control Panel APIs
# ------------------------------------------------------------------
async def _load_live_session_with_campus(db: AsyncSession, session_id: str) -> dict[str, Any]:
    sess = (
        await db.execute(
            text(
                """
                SELECT ls.id::text AS id,
                       COALESCE(ls.campus_id, c.campus_id, pg.campus_id)::text AS campus_id,
                       ls.course_id::text AS course_id,
                       ls.module_id::text AS module_id,
                       COALESCE(ls.grade_id, c.program_grade_id)::text AS grade_id,
                       COALESCE(ls.section_id, c.section_id)::text AS section_id,
                       COALESCE(ls.subject_id, c.subject_id)::text AS subject_id,
                       ls.host_teacher_id::text AS host_teacher_id,
                       COALESCE(ls.teacher_id, ls.host_teacher_id)::text AS teacher_id,
                       ls.title_ar, ls.title_en, ls.provider, ls.room_code,
                       ls.meeting_url, COALESCE(ls.join_url, ls.meeting_url) AS join_url,
                       ls.host_controls_json, ls.scheduled_start, ls.scheduled_end,
                       ls.started_at, ls.ended_at, ls.status, ls.attendance_auto_sync,
                       ls.recording_video_id::text AS recording_video_id, ls.recording_url, ls.notes,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar
                FROM lms_live_sessions ls
                LEFT JOIN lms_courses c ON c.id = ls.course_id
                LEFT JOIN programs_or_grades pg ON pg.id = COALESCE(ls.grade_id, c.program_grade_id)
                LEFT JOIN sections sec ON sec.id = COALESCE(ls.section_id, c.section_id)
                LEFT JOIN subjects_courses sc ON sc.id = COALESCE(ls.subject_id, c.subject_id)
                LEFT JOIN users u ON u.id = COALESCE(ls.teacher_id, ls.host_teacher_id)
                WHERE ls.id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": session_id},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Live session not found.")
    return dict(sess)


@lms_router.get("/live-sessions/{session_id}")
async def get_live_session_detail(
    session_id: UUID,
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.live.join", "lms.live.write", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = await _load_live_session_with_campus(db, str(session_id))
    if sess["campus_id"] and not _is_student_or_parent_only(current_user):
        assert_campus_access(current_user, sess["campus_id"])

    attendees: list[dict[str, Any]] = []
    if not _is_student_or_parent_only(current_user):
        att_rows = (
            await db.execute(
                text(
                    """
                    SELECT la.id::text AS id, la.student_id::text AS student_id,
                           s.admission_no, s.full_name_en AS student_name_en, s.full_name_ar AS student_name_ar,
                           la.joined_at, la.left_at, la.duration_seconds,
                           la.is_online, la.last_heartbeat_at, la.heartbeat_count,
                           la.synced_attendance_id::text AS synced_attendance_id
                    FROM lms_live_attendance la
                    JOIN students s ON s.id = la.student_id
                    WHERE la.live_session_id = CAST(:sid AS uuid)
                    ORDER BY la.is_online DESC, la.joined_at ASC
                    """
                ),
                {"sid": str(session_id)},
            )
        ).mappings().all()
        attendees = [dict(r) for r in att_rows]

    return {**sess, "attendees": attendees}


@lms_router.post("/live-sessions/{session_id}/start")
async def start_live_session(
    session_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = await _load_live_session_with_campus(db, str(session_id))
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])
    if sess["status"] != "LIVE":
        try:
            validate_live_session_transition(sess["status"], "LIVE")
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    row = (
        await db.execute(
            text(
                """
                UPDATE lms_live_sessions
                SET status = 'LIVE',
                    started_at = COALESCE(started_at, NOW()),
                    updated_at = NOW()
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, status, started_at, room_code,
                          COALESCE(join_url, meeting_url) AS join_url, host_controls_json
                """
            ),
            {"sid": str(session_id)},
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.post("/live-sessions/{session_id}/end")
async def end_live_session(
    session_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = await _load_live_session_with_campus(db, str(session_id))
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])
    if sess["status"] != "ENDED":
        try:
            validate_live_session_transition(sess["status"], "ENDED")
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    now_utc = datetime.now(_tz.utc)
    row = (
        await db.execute(
            text(
                """
                UPDATE lms_live_sessions
                SET status = 'ENDED',
                    ended_at = :now_ts,
                    updated_at = :now_ts
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, status, started_at, ended_at
                """
            ),
            {"sid": str(session_id), "now_ts": now_utc},
        )
    ).mappings().one()

    # Close any open student attendance entries and sync daily attendance
    open_atts = (
        await db.execute(
            text(
                """
                UPDATE lms_live_attendance
                SET left_at = COALESCE(left_at, :now_ts),
                    duration_seconds = GREATEST(
                        duration_seconds,
                        GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(left_at, :now_ts) - joined_at))::int)
                    ),
                    is_online = FALSE,
                    updated_at = :now_ts
                WHERE live_session_id = CAST(:sid AS uuid) AND (left_at IS NULL OR is_online = TRUE)
                RETURNING id::text AS id, student_id::text AS student_id, joined_at, left_at, duration_seconds, updated_at
                """
            ),
            {"sid": str(session_id), "now_ts": now_utc},
        )
    ).mappings().all()

    synced_count = 0
    for att in open_atts:
        synced_id = await _sync_live_attendance_to_daily(
            db,
            live_attendance_id=att["id"],
            student_id=att["student_id"],
            section_id=sess["section_id"],
            scheduled_start=sess["scheduled_start"],
            joined_at=att["joined_at"],
            left_at=att["left_at"],
            updated_at=att["updated_at"],
            actor_user_id=current_user.user_id,
            attendance_auto_sync=bool(sess["attendance_auto_sync"]),
        )
        if synced_id:
            synced_count += 1

    await db.commit()
    return {**dict(row), "closed_attendees": len(open_atts), "synced_daily_attendance": synced_count}


@lms_router.post("/live-sessions/{session_id}/cancel")
async def cancel_live_session(
    session_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = await _load_live_session_with_campus(db, str(session_id))
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])
    try:
        validate_live_session_transition(sess["status"], "CANCELLED")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    row = (
        await db.execute(
            text(
                "UPDATE lms_live_sessions SET status = 'CANCELLED', updated_at = NOW() WHERE id = CAST(:sid AS uuid) RETURNING id::text AS id, status"
            ),
            {"sid": str(session_id)},
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.post("/live-sessions/{session_id}/toggle-control")
async def toggle_live_session_control(
    session_id: UUID,
    payload: LiveSessionToggleControlPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = await _load_live_session_with_campus(db, str(session_id))
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])
    controls = {**DEFAULT_HOST_CONTROLS, **(sess.get("host_controls_json") or {})}
    if payload.enabled is None:
        controls[payload.control] = not bool(controls.get(payload.control, False))
    else:
        controls[payload.control] = bool(payload.enabled)

    row = (
        await db.execute(
            text(
                """
                UPDATE lms_live_sessions
                SET host_controls_json = CAST(:ctrl AS jsonb), updated_at = NOW()
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, host_controls_json, updated_at
                """
            ),
            {"sid": str(session_id), "ctrl": json.dumps(controls)},
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@lms_router.post("/live-sessions/{session_id}/attach-recording")
async def attach_live_session_recording(
    session_id: UUID,
    payload: LiveSessionAttachRecordingPayload,
    current_user: AuthenticatedUser = Depends(require_permission("lms.live.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Links an existing or newly registered Video Media Studio recording to a Live Session and optionally adds a Course Lesson."""
    sess = await _load_live_session_with_campus(db, str(session_id))
    if sess["campus_id"]:
        assert_campus_access(current_user, sess["campus_id"])

    video_id: str | None = str(payload.recording_video_id) if payload.recording_video_id else None
    recording_url: str | None = None

    if video_id:
        vid = (
            await db.execute(
                text(
                    "SELECT id::text AS id, storage_path, external_url, title_en, title_ar, duration_seconds FROM media_studio_videos WHERE id = CAST(:vid AS uuid)"
                ),
                {"vid": video_id},
            )
        ).mappings().first()
        if not vid:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recording video not found in Video Media Studio.")
        recording_url = vid["storage_path"] or vid["external_url"]
        vid_title_en = vid["title_en"]
        vid_title_ar = vid["title_ar"]
        vid_dur = int(vid["duration_seconds"] or 0)
    else:
        if not payload.external_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide either recording_video_id or external_url to save a recording into Video Media Studio.",
            )
        try:
            validated_url = _validate_video_external_url(payload.source_type, payload.external_url)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        vid_title_en = (payload.title_en or f"{sess['title_en']} (Recording)").strip()
        vid_title_ar = (payload.title_ar or f"{sess['title_ar']} (تسجيل الحصة)").strip()
        vid_dur = payload.duration_seconds
        vid_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO media_studio_videos (
                        campus_id, subject_id, grade_id, teacher_id,
                        title_en, title_ar, source_type, external_url,
                        duration_seconds, visibility, is_published, uploaded_by
                    )
                    VALUES (
                        CAST(:cid AS uuid), CAST(:sub_id AS uuid), CAST(:gid AS uuid), CAST(:tid AS uuid),
                        :t_en, :t_ar, :stype, :eurl, :dur, 'STUDENT_PARENT', TRUE, CAST(:uid AS uuid)
                    )
                    RETURNING id::text AS id
                    """
                ),
                {
                    "cid": sess["campus_id"],
                    "sub_id": sess["subject_id"],
                    "gid": sess["grade_id"],
                    "tid": sess["teacher_id"],
                    "t_en": vid_title_en,
                    "t_ar": vid_title_ar,
                    "stype": payload.source_type,
                    "eurl": validated_url,
                    "dur": vid_dur,
                    "uid": current_user.user_id,
                },
            )
        ).mappings().one()
        video_id = vid_row["id"]
        recording_url = validated_url

    await db.execute(
        text(
            """
            UPDATE lms_live_sessions
            SET recording_video_id = CAST(:vid AS uuid),
                recording_url = :rurl,
                updated_at = NOW()
            WHERE id = CAST(:sid AS uuid)
            """
        ),
        {"vid": video_id, "rurl": recording_url, "sid": str(session_id)},
    )

    created_lesson_id: str | None = None
    target_course_id = str(payload.attach_to_course_id) if payload.attach_to_course_id else sess["course_id"]
    target_module_id = str(payload.attach_to_module_id) if payload.attach_to_module_id else sess["module_id"]
    if target_course_id and not target_module_id:
        target_module_id = (
            await db.execute(
                text("SELECT id::text FROM lms_modules WHERE course_id = CAST(:cid AS uuid) ORDER BY sequence_order ASC LIMIT 1"),
                {"cid": target_course_id},
            )
        ).scalar_one_or_none()
    if target_course_id and target_module_id:
        max_seq = int(
            (
                await db.execute(
                    text("SELECT COALESCE(MAX(sequence_order), 0) FROM lms_lessons WHERE module_id = CAST(:mid AS uuid)"),
                    {"mid": target_module_id},
                )
            ).scalar_one()
            or 0
        )
        les = (
            await db.execute(
                text(
                    """
                    INSERT INTO lms_lessons (
                        module_id, course_id, sequence_order, title_ar, title_en,
                        lesson_type, media_video_id, live_session_id, duration_seconds,
                        is_mandatory, is_published
                    )
                    VALUES (
                        CAST(:mid AS uuid), CAST(:cid AS uuid), :seq, :t_ar, :t_en,
                        'VIDEO', CAST(:vid AS uuid), CAST(:lsid AS uuid), :dur, TRUE, TRUE
                    )
                    RETURNING id::text AS id
                    """
                ),
                {
                    "mid": target_module_id,
                    "cid": target_course_id,
                    "seq": max_seq + 1,
                    "t_ar": (payload.lesson_title_ar or vid_title_ar)[:240],
                    "t_en": (payload.lesson_title_en or vid_title_en)[:240],
                    "vid": video_id,
                    "lsid": str(session_id),
                    "dur": vid_dur,
                },
            )
        ).mappings().one()
        created_lesson_id = les["id"]

    await db.commit()
    return {
        "session_id": str(session_id),
        "recording_video_id": video_id,
        "recording_url": recording_url,
        "created_lesson_id": created_lesson_id,
    }


@lms_router.post("/live-sessions/{session_id}/join")
async def post_join_live_session(
    session_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.live.join", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Joins a live classroom, auto-logging lms_live_attendance & daily attendance sync, and returns embed/launch config."""
    sess = await _load_live_session_with_campus(db, str(session_id))
    if sess["campus_id"] and not _is_student_or_parent_only(current_user):
        assert_campus_access(current_user, sess["campus_id"])
    if sess["status"] == "CANCELLED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Live session has been cancelled.")

    is_moderator = (
        current_user.user_id in {sess["host_teacher_id"], sess["teacher_id"]}
        or can_moderate_discussion(current_user.permissions)
    )
    try:
        join_payload = VideoProviderAdapter.build_join_payload(
            provider=sess["provider"],
            meeting_url=sess["join_url"],
            tenant_slug=tenant.slug,
            session_id=sess["id"],
            title_en=sess["title_en"],
            title_ar=sess["title_ar"],
            user_display_name=current_user.full_name_en or current_user.email or current_user.user_id,
            is_moderator=is_moderator,
            host_controls=sess.get("host_controls_json") or {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    attendance_record: dict[str, Any] | None = None
    student_id = (
        await db.execute(
            text("SELECT id::text FROM students WHERE user_id = CAST(:uid AS uuid) LIMIT 1"),
            {"uid": current_user.user_id},
        )
    ).scalar_one_or_none()
    if student_id:
        now_utc = datetime.now(_tz.utc)
        att_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO lms_live_attendance (
                        live_session_id, student_id, user_id, joined_at,
                        last_heartbeat_at, heartbeat_count, is_online, updated_at
                    )
                    VALUES (
                        CAST(:lsid AS uuid), CAST(:sid AS uuid), CAST(:uid AS uuid),
                        :now_ts, :now_ts, 1, TRUE, :now_ts
                    )
                    ON CONFLICT (live_session_id, student_id) DO UPDATE
                    SET joined_at = LEAST(lms_live_attendance.joined_at, EXCLUDED.joined_at),
                        last_heartbeat_at = EXCLUDED.last_heartbeat_at,
                        heartbeat_count = lms_live_attendance.heartbeat_count + 1,
                        is_online = TRUE,
                        updated_at = GREATEST(lms_live_attendance.updated_at, EXCLUDED.updated_at)
                    RETURNING id::text AS id, student_id::text AS student_id, joined_at, left_at,
                              duration_seconds, is_online, heartbeat_count, updated_at
                    """
                ),
                {"lsid": str(session_id), "sid": student_id, "uid": current_user.user_id, "now_ts": now_utc},
            )
        ).mappings().one()
        synced_id = await _sync_live_attendance_to_daily(
            db,
            live_attendance_id=att_row["id"],
            student_id=student_id,
            section_id=sess["section_id"],
            scheduled_start=sess["scheduled_start"],
            joined_at=att_row["joined_at"],
            left_at=att_row["left_at"],
            updated_at=att_row["updated_at"],
            actor_user_id=current_user.user_id,
            attendance_auto_sync=bool(sess["attendance_auto_sync"]),
        )
        attendance_record = {**dict(att_row), "synced_attendance_id": synced_id}
        await db.commit()

    return {
        "session_id": sess["id"],
        "course_id": sess["course_id"],
        "room_code": sess["room_code"],
        "status": sess["status"],
        "mode": join_payload.mode,
        "provider": join_payload.provider,
        "launch_url": join_payload.launch_url,
        "embed_url": join_payload.launch_url,
        "external_open_url": (join_payload.embed_config or {}).get("external_open_url") or join_payload.launch_url,
        "embed_config": join_payload.embed_config,
        "host_controls": sess.get("host_controls_json") or DEFAULT_HOST_CONTROLS,
        "attendance_auto_sync": sess["attendance_auto_sync"],
        "attendance": attendance_record,
    }


@lms_router.post("/live-sessions/{session_id}/heartbeat")
async def heartbeat_live_session(
    session_id: UUID,
    payload: LiveSessionHeartbeatPayload | None = None,
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.live.join", "portal.self.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = await _load_live_session_with_campus(db, str(session_id))
    if payload and payload.student_id and can_moderate_discussion(current_user.permissions):
        student_id = str(payload.student_id)
    else:
        student_id = await _resolve_student_id_for_user(db, current_user.user_id)

    now_utc = datetime.now(_tz.utc)
    att_row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_live_attendance (
                    live_session_id, student_id, user_id, joined_at,
                    last_heartbeat_at, heartbeat_count, is_online, duration_seconds, updated_at
                )
                VALUES (
                    CAST(:lsid AS uuid), CAST(:sid AS uuid), CAST(:uid AS uuid),
                    :now_ts, :now_ts, 1, TRUE, 0, :now_ts
                )
                ON CONFLICT (live_session_id, student_id) DO UPDATE
                SET last_heartbeat_at = EXCLUDED.last_heartbeat_at,
                    heartbeat_count = lms_live_attendance.heartbeat_count + 1,
                    is_online = TRUE,
                    duration_seconds = GREATEST(
                        lms_live_attendance.duration_seconds,
                        GREATEST(0, EXTRACT(EPOCH FROM (:now_ts - lms_live_attendance.joined_at))::int)
                    ),
                    updated_at = :now_ts
                RETURNING id::text AS id, student_id::text AS student_id, joined_at,
                          last_heartbeat_at, heartbeat_count, is_online, duration_seconds
                """
            ),
            {"lsid": sess["id"], "sid": student_id, "uid": current_user.user_id, "now_ts": now_utc},
        )
    ).mappings().one()
    await db.commit()
    return dict(att_row)


@lms_router.post("/live-sessions/{session_id}/leave")
async def leave_live_session(
    session_id: UUID,
    payload: LiveSessionHeartbeatPayload | None = None,
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.live.join", "portal.self.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sess = await _load_live_session_with_campus(db, str(session_id))
    if payload and payload.student_id and can_moderate_discussion(current_user.permissions):
        student_id = str(payload.student_id)
    else:
        student_id = await _resolve_student_id_for_user(db, current_user.user_id)

    now_utc = datetime.now(_tz.utc)
    existing = (
        await db.execute(
            text(
                "SELECT joined_at FROM lms_live_attendance WHERE live_session_id = CAST(:lsid AS uuid) AND student_id = CAST(:sid AS uuid)"
            ),
            {"lsid": sess["id"], "sid": student_id},
        )
    ).mappings().first()
    joined_at = existing["joined_at"] if existing else now_utc
    duration_sec, _ = compute_live_attendance_metrics(
        joined_at=joined_at,
        left_at=now_utc,
        scheduled_start=sess["scheduled_start"],
    )

    att_row = (
        await db.execute(
            text(
                """
                INSERT INTO lms_live_attendance (
                    live_session_id, student_id, user_id, joined_at, left_at,
                    duration_seconds, is_online, updated_at
                )
                VALUES (
                    CAST(:lsid AS uuid), CAST(:sid AS uuid), CAST(:uid AS uuid),
                    :j_ts, :l_ts, :dur, FALSE, :l_ts
                )
                ON CONFLICT (live_session_id, student_id) DO UPDATE
                SET left_at = GREATEST(COALESCE(lms_live_attendance.left_at, EXCLUDED.left_at), EXCLUDED.left_at),
                    duration_seconds = GREATEST(lms_live_attendance.duration_seconds, EXCLUDED.duration_seconds),
                    is_online = FALSE,
                    updated_at = :l_ts
                RETURNING id::text AS id, student_id::text AS student_id, joined_at, left_at,
                          duration_seconds, is_online, updated_at
                """
            ),
            {
                "lsid": sess["id"],
                "sid": student_id,
                "uid": current_user.user_id,
                "j_ts": joined_at,
                "l_ts": now_utc,
                "dur": duration_sec,
            },
        )
    ).mappings().one()

    synced_id = await _sync_live_attendance_to_daily(
        db,
        live_attendance_id=att_row["id"],
        student_id=student_id,
        section_id=sess["section_id"],
        scheduled_start=sess["scheduled_start"],
        joined_at=att_row["joined_at"],
        left_at=att_row["left_at"],
        updated_at=att_row["updated_at"],
        actor_user_id=current_user.user_id,
        attendance_auto_sync=bool(sess["attendance_auto_sync"]),
    )
    await db.commit()
    return {**dict(att_row), "synced_attendance_id": synced_id}


# ------------------------------------------------------------------
# 5.3 Video Media Studio APIs (Upload + Magic Bytes + HTTP 206 Byte-Range Streaming)
# ------------------------------------------------------------------
def _format_video_row(row: dict[str, Any]) -> dict[str, Any]:
    vid = row["id"]
    return {
        **row,
        "stream_url": f"/api/v1/lms/videos/{vid}/stream" if row.get("storage_path") else None,
        "subtitle_url": f"/api/v1/lms/videos/{vid}/subtitles" if row.get("subtitle_path") else None,
        "thumbnail_stream_url": (
            f"/api/v1/lms/videos/{vid}/thumbnail"
            if (row.get("thumbnail_url") or "").startswith("/media/")
            else row.get("thumbnail_url")
        ),
    }


async def _load_video_for_access(
    db: AsyncSession,
    video_id: str,
    current_user: AuthenticatedUser,
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT v.id::text AS id, v.campus_id::text AS campus_id,
                       v.subject_id::text AS subject_id, sc.code AS subject_code,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex,
                       v.grade_id::text AS grade_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       v.teacher_id::text AS teacher_id,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       v.title_en, v.title_ar, v.description_en, v.description_ar,
                       v.source_type, v.storage_path, v.external_url,
                       v.original_filename, v.mime_type, v.size_bytes, v.sha256_hash,
                       v.thumbnail_url, v.duration_seconds, v.chapters_json,
                       v.subtitle_path, v.transcript_text, v.visibility,
                       v.view_count, v.total_watch_seconds, v.is_published,
                       v.created_at, v.updated_at
                FROM media_studio_videos v
                LEFT JOIN subjects_courses sc ON sc.id = v.subject_id
                LEFT JOIN programs_or_grades pg ON pg.id = v.grade_id
                LEFT JOIN users u ON u.id = v.teacher_id
                WHERE v.id = CAST(:vid AS uuid)
                LIMIT 1
                """
            ),
            {"vid": video_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found.")
    if _is_student_or_parent_only(current_user):
        if not row["is_published"] or row["visibility"] not in {"STUDENT_PARENT", "PUBLIC"}:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Video is not accessible to students/parents.")
    elif _is_teacher_only(current_user):
        if row["visibility"] == "ADMIN_ONLY":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Video is restricted to administrators.")
        if row["campus_id"]:
            assert_campus_access(current_user, row["campus_id"])
    else:
        if row["campus_id"]:
            assert_campus_access(current_user, row["campus_id"])
    return dict(row)


@lms_router.post("/videos/upload", status_code=status.HTTP_201_CREATED)
async def upload_media_studio_video(
    file: UploadFile = File(...),
    title_en: str = Form(...),
    title_ar: str = Form(...),
    description_en: str | None = Form(default=None),
    description_ar: str | None = Form(default=None),
    subject_id: UUID | None = Form(default=None),
    grade_id: UUID | None = Form(default=None),
    teacher_id: UUID | None = Form(default=None),
    campus_id: UUID | None = Form(default=None),
    duration_seconds: int = Form(default=0),
    chapters_json: str = Form(default="[]"),
    transcript_text: str | None = Form(default=None),
    visibility: Literal["ADMIN_ONLY", "TEACHER_ONLY", "STUDENT_PARENT", "PUBLIC"] = Form(default="STUDENT_PARENT"),
    is_published: bool = Form(default=True),
    thumbnail: UploadFile | None = File(default=None),
    subtitle: UploadFile | None = File(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Uploads an MP4/WebM video with strict magic-byte validation under /media/{tenant_slug}/videos/."""
    eff_campus_id = str(campus_id) if campus_id else None
    if not eff_campus_id and grade_id:
        eff_campus_id = (
            await db.execute(
                text("SELECT campus_id::text FROM programs_or_grades WHERE id = CAST(:gid AS uuid)"),
                {"gid": str(grade_id)},
            )
        ).scalar_one_or_none()
    if eff_campus_id:
        assert_campus_access(current_user, eff_campus_id)

    try:
        parsed_chapters = json.loads(chapters_json) if chapters_json else []
        if not isinstance(parsed_chapters, list):
            raise ValueError("chapters_json must be a JSON array.")
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid chapters_json: {exc}") from exc

    raw_video = await file.read()
    orig_name, ext, canonical_mime = _validate_video_magic(file.filename, file.content_type, raw_video)
    video_storage_path, video_sha = _store_tenant_media_file(tenant.slug, ("videos",), ext, raw_video)

    thumb_url: str | None = None
    if thumbnail is not None and thumbnail.filename:
        raw_thumb = await thumbnail.read()
        _, t_ext, _ = _validate_image_magic(thumbnail.filename, thumbnail.content_type, raw_thumb)
        thumb_url, _ = _store_tenant_media_file(tenant.slug, ("videos", "thumbnails"), t_ext, raw_thumb)

    sub_path: str | None = None
    if subtitle is not None and subtitle.filename:
        raw_sub = await subtitle.read()
        _, s_ext, clean_vtt = _validate_subtitle_bytes(subtitle.filename, raw_sub)
        sub_path, _ = _store_tenant_media_file(tenant.slug, ("videos", "subtitles"), s_ext, clean_vtt)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO media_studio_videos (
                    campus_id, subject_id, grade_id, teacher_id,
                    title_en, title_ar, description_en, description_ar,
                    source_type, storage_path, original_filename, mime_type,
                    size_bytes, sha256_hash, thumbnail_url, duration_seconds,
                    chapters_json, subtitle_path, transcript_text,
                    visibility, is_published, uploaded_by
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:sub_id AS uuid), CAST(:gid AS uuid), CAST(:tid AS uuid),
                    :t_en, :t_ar, :d_en, :d_ar,
                    'UPLOAD_MP4', :spath, :orig, :mime,
                    :sz, :sha, :turl, :dur,
                    CAST(:ch AS jsonb), :sub_path, :transcript,
                    :vis, :pub, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          subject_id::text AS subject_id, grade_id::text AS grade_id,
                          teacher_id::text AS teacher_id, title_en, title_ar,
                          description_en, description_ar, source_type, storage_path,
                          external_url, original_filename, mime_type, size_bytes,
                          sha256_hash, thumbnail_url, duration_seconds, chapters_json,
                          subtitle_path, transcript_text, visibility, view_count,
                          total_watch_seconds, is_published, created_at
                """
            ),
            {
                "cid": eff_campus_id,
                "sub_id": str(subject_id) if subject_id else None,
                "gid": str(grade_id) if grade_id else None,
                "tid": str(teacher_id) if teacher_id else current_user.user_id,
                "t_en": title_en.strip(),
                "t_ar": title_ar.strip(),
                "d_en": description_en,
                "d_ar": description_ar,
                "spath": video_storage_path,
                "orig": orig_name[:255],
                "mime": canonical_mime,
                "sz": len(raw_video),
                "sha": video_sha,
                "turl": thumb_url,
                "dur": max(0, int(duration_seconds)),
                "ch": json.dumps(parsed_chapters, ensure_ascii=False),
                "sub_path": sub_path,
                "transcript": transcript_text,
                "vis": visibility,
                "pub": is_published,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return _format_video_row(dict(row))


@lms_router.post("/videos", status_code=status.HTTP_201_CREATED)
async def register_external_media_video(
    payload: MediaVideoCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Registers an external YouTube, Vimeo, or HLS stream in Video Media Studio with strict HTTPS validation."""
    eff_campus_id = str(payload.campus_id) if payload.campus_id else None
    if not eff_campus_id and payload.grade_id:
        eff_campus_id = (
            await db.execute(
                text("SELECT campus_id::text FROM programs_or_grades WHERE id = CAST(:gid AS uuid)"),
                {"gid": str(payload.grade_id)},
            )
        ).scalar_one_or_none()
    if eff_campus_id:
        assert_campus_access(current_user, eff_campus_id)

    try:
        validated_url = _validate_video_external_url(payload.source_type, payload.external_url)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    thumb_url = payload.thumbnail_url
    if thumb_url:
        if thumb_url.startswith("/media/"):
            try:
                thumb_url = validate_lms_media_url(thumb_url, tenant.slug)
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        else:
            try:
                thumb_url = VideoProviderAdapter.validate_external_url("CUSTOM_URL", thumb_url)
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO media_studio_videos (
                    campus_id, subject_id, grade_id, teacher_id,
                    title_en, title_ar, description_en, description_ar,
                    source_type, external_url, thumbnail_url, duration_seconds,
                    chapters_json, transcript_text, visibility, is_published, uploaded_by
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:sub_id AS uuid), CAST(:gid AS uuid), CAST(:tid AS uuid),
                    :t_en, :t_ar, :d_en, :d_ar,
                    :stype, :eurl, :turl, :dur,
                    CAST(:ch AS jsonb), :transcript, :vis, :pub, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          subject_id::text AS subject_id, grade_id::text AS grade_id,
                          teacher_id::text AS teacher_id, title_en, title_ar,
                          description_en, description_ar, source_type, storage_path,
                          external_url, original_filename, mime_type, size_bytes,
                          sha256_hash, thumbnail_url, duration_seconds, chapters_json,
                          subtitle_path, transcript_text, visibility, view_count,
                          total_watch_seconds, is_published, created_at
                """
            ),
            {
                "cid": eff_campus_id,
                "sub_id": str(payload.subject_id) if payload.subject_id else None,
                "gid": str(payload.grade_id) if payload.grade_id else None,
                "tid": str(payload.teacher_id) if payload.teacher_id else current_user.user_id,
                "t_en": payload.title_en.strip(),
                "t_ar": payload.title_ar.strip(),
                "d_en": payload.description_en,
                "d_ar": payload.description_ar,
                "stype": payload.source_type,
                "eurl": validated_url,
                "turl": thumb_url,
                "dur": payload.duration_seconds,
                "ch": json.dumps([c.model_dump() for c in payload.chapters_json], ensure_ascii=False),
                "transcript": payload.transcript_text,
                "vis": payload.visibility,
                "pub": payload.is_published,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return _format_video_row(dict(row))


@lms_router.get("/videos")
async def list_media_studio_videos(
    subject_id: UUID | None = Query(default=None),
    grade_id: UUID | None = Query(default=None),
    teacher_id: UUID | None = Query(default=None),
    source_type: Literal["UPLOAD_MP4", "HLS_STREAM", "YOUTUBE", "VIMEO"] | None = Query(default=None),
    visibility: Literal["ADMIN_ONLY", "TEACHER_ONLY", "STUDENT_PARENT", "PUBLIC"] | None = Query(default=None),
    search: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.videos.read", "lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if subject_id:
        where.append("v.subject_id = CAST(:sub_id AS uuid)")
        params["sub_id"] = str(subject_id)
    if grade_id:
        where.append("v.grade_id = CAST(:gid AS uuid)")
        params["gid"] = str(grade_id)
    if teacher_id:
        where.append("v.teacher_id = CAST(:tid AS uuid)")
        params["tid"] = str(teacher_id)
    if source_type:
        where.append("v.source_type = :stype")
        params["stype"] = source_type
    if visibility:
        where.append("v.visibility = :vis")
        params["vis"] = visibility
    if search and search.strip():
        where.append("(v.title_en ILIKE :q OR v.title_ar ILIKE :q OR v.description_en ILIKE :q)")
        params["q"] = f"%{search.strip()}%"

    if _is_student_or_parent_only(current_user):
        where.append("v.is_published = TRUE AND v.visibility IN ('STUDENT_PARENT', 'PUBLIC')")
    elif _is_teacher_only(current_user):
        where.append("v.visibility <> 'ADMIN_ONLY'")
        if not current_user.has_all_campus_access and current_user.campus_ids:
            where.append("(v.campus_id IS NULL OR v.campus_id = ANY(CAST(:allowed AS uuid[])))")
            params["allowed"] = current_user.campus_ids
    elif not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("(v.campus_id IS NULL OR v.campus_id = ANY(CAST(:allowed AS uuid[])))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT v.id::text AS id, v.campus_id::text AS campus_id,
                       v.subject_id::text AS subject_id, sc.code AS subject_code,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex,
                       v.grade_id::text AS grade_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       v.teacher_id::text AS teacher_id,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       v.title_en, v.title_ar, v.description_en, v.description_ar,
                       v.source_type, v.storage_path, v.external_url,
                       v.original_filename, v.mime_type, v.size_bytes,
                       v.thumbnail_url, v.duration_seconds, v.chapters_json,
                       v.subtitle_path, v.transcript_text, v.visibility,
                       v.view_count, v.total_watch_seconds, v.is_published,
                       v.created_at, v.updated_at
                FROM media_studio_videos v
                LEFT JOIN subjects_courses sc ON sc.id = v.subject_id
                LEFT JOIN programs_or_grades pg ON pg.id = v.grade_id
                LEFT JOIN users u ON u.id = v.teacher_id
                WHERE {" AND ".join(where)}
                ORDER BY v.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [_format_video_row(dict(r)) for r in rows]


@lms_router.get("/videos/{video_id}")
async def get_media_studio_video(
    video_id: UUID,
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.videos.read", "lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    vid = await _load_video_for_access(db, str(video_id), current_user)
    watch = (
        await db.execute(
            text(
                """
                SELECT watched_seconds, last_position_seconds, completion_pct::float AS completion_pct,
                       completed_at, updated_at
                FROM media_studio_watch_logs
                WHERE video_id = CAST(:vid AS uuid) AND user_id = CAST(:uid AS uuid)
                LIMIT 1
                """
            ),
            {"vid": str(video_id), "uid": current_user.user_id},
        )
    ).mappings().first()
    return {**_format_video_row(vid), "my_watch_progress": dict(watch) if watch else None}


@lms_router.patch("/videos/{video_id}")
async def update_media_studio_video(
    video_id: UUID,
    payload: MediaVideoUpdate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = await _load_video_for_access(db, str(video_id), current_user)
    upd = payload.model_dump(exclude_unset=True)
    if upd.get("external_url"):
        try:
            upd["external_url"] = _validate_video_external_url(existing["source_type"], upd["external_url"])
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if upd.get("thumbnail_url"):
        if upd["thumbnail_url"].startswith("/media/"):
            try:
                upd["thumbnail_url"] = validate_lms_media_url(upd["thumbnail_url"], tenant.slug)
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        else:
            try:
                upd["thumbnail_url"] = VideoProviderAdapter.validate_external_url("CUSTOM_URL", upd["thumbnail_url"])
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                UPDATE media_studio_videos
                SET subject_id = CASE WHEN :sub_set THEN CAST(:sub_id AS uuid) ELSE subject_id END,
                    grade_id = CASE WHEN :g_set THEN CAST(:gid AS uuid) ELSE grade_id END,
                    teacher_id = COALESCE(CAST(:tid AS uuid), teacher_id),
                    title_en = COALESCE(:t_en, title_en),
                    title_ar = COALESCE(:t_ar, title_ar),
                    description_en = COALESCE(:d_en, description_en),
                    description_ar = COALESCE(:d_ar, description_ar),
                    external_url = COALESCE(:eurl, external_url),
                    thumbnail_url = COALESCE(:turl, thumbnail_url),
                    duration_seconds = COALESCE(:dur, duration_seconds),
                    chapters_json = COALESCE(CAST(:ch AS jsonb), chapters_json),
                    transcript_text = COALESCE(:tr, transcript_text),
                    visibility = COALESCE(:vis, visibility),
                    is_published = COALESCE(:pub, is_published),
                    updated_at = NOW()
                WHERE id = CAST(:vid AS uuid)
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          subject_id::text AS subject_id, grade_id::text AS grade_id,
                          teacher_id::text AS teacher_id, title_en, title_ar,
                          description_en, description_ar, source_type, storage_path,
                          external_url, original_filename, mime_type, size_bytes,
                          thumbnail_url, duration_seconds, chapters_json,
                          subtitle_path, transcript_text, visibility, view_count,
                          total_watch_seconds, is_published, updated_at
                """
            ),
            {
                "vid": str(video_id),
                "sub_set": "subject_id" in upd,
                "sub_id": str(upd["subject_id"]) if upd.get("subject_id") else None,
                "g_set": "grade_id" in upd,
                "gid": str(upd["grade_id"]) if upd.get("grade_id") else None,
                "tid": str(upd["teacher_id"]) if upd.get("teacher_id") else None,
                "t_en": upd.get("title_en"),
                "t_ar": upd.get("title_ar"),
                "d_en": upd.get("description_en"),
                "d_ar": upd.get("description_ar"),
                "eurl": upd.get("external_url"),
                "turl": upd.get("thumbnail_url"),
                "dur": upd.get("duration_seconds"),
                "ch": json.dumps(upd["chapters_json"], ensure_ascii=False) if "chapters_json" in upd else None,
                "tr": upd.get("transcript_text"),
                "vis": upd.get("visibility"),
                "pub": upd.get("is_published"),
            },
        )
    ).mappings().one()
    await db.commit()
    return _format_video_row(dict(row))


@lms_router.post("/videos/{video_id}/assets")
async def upload_media_video_assets(
    video_id: UUID,
    thumbnail: UploadFile | None = File(default=None),
    subtitle: UploadFile | None = File(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    await _load_video_for_access(db, str(video_id), current_user)
    if thumbnail is None and subtitle is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide thumbnail and/or subtitle file.")

    thumb_url: str | None = None
    sub_path: str | None = None
    if thumbnail is not None and thumbnail.filename:
        raw_t = await thumbnail.read()
        _, t_ext, _ = _validate_image_magic(thumbnail.filename, thumbnail.content_type, raw_t)
        thumb_url, _ = _store_tenant_media_file(tenant.slug, ("videos", "thumbnails"), t_ext, raw_t)
    if subtitle is not None and subtitle.filename:
        raw_s = await subtitle.read()
        _, s_ext, clean_vtt = _validate_subtitle_bytes(subtitle.filename, raw_s)
        sub_path, _ = _store_tenant_media_file(tenant.slug, ("videos", "subtitles"), s_ext, clean_vtt)

    row = (
        await db.execute(
            text(
                """
                UPDATE media_studio_videos
                SET thumbnail_url = COALESCE(:turl, thumbnail_url),
                    subtitle_path = COALESCE(:spath, subtitle_path),
                    updated_at = NOW()
                WHERE id = CAST(:vid AS uuid)
                RETURNING id::text AS id, storage_path, thumbnail_url, subtitle_path, updated_at
                """
            ),
            {"vid": str(video_id), "turl": thumb_url, "spath": sub_path},
        )
    ).mappings().one()
    await db.commit()
    return _format_video_row(dict(row))


@lms_router.delete("/videos/{video_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_media_studio_video(
    video_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("lms.courses.write")),
    db: AsyncSession = Depends(get_tenant_db),
):
    existing = await _load_video_for_access(db, str(video_id), current_user)
    await db.execute(text("DELETE FROM media_studio_videos WHERE id = CAST(:vid AS uuid)"), {"vid": str(video_id)})
    await db.commit()
    # Best-effort cleanup of tenant-confined files
    for path_key in ("storage_path", "subtitle_path", "thumbnail_url"):
        p_val = existing.get(path_key)
        if p_val and str(p_val).startswith(f"/media/{_safe_tenant_slug(tenant.slug)}/"):
            try:
                fp = _resolve_tenant_media_file(p_val, tenant.slug)
                fp.unlink(missing_ok=True)
            except HTTPException:
                pass


@lms_router.get("/videos/{video_id}/stream")
async def stream_media_studio_video(
    video_id: UUID,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.videos.read", "lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Streams uploaded MP4/WebM videos with full HTTP Range (`206 Partial Content`) byte-range support."""
    vid = await _load_video_for_access(db, str(video_id), current_user)
    file_path = _resolve_tenant_media_file(vid.get("storage_path"), tenant.slug)
    file_size = file_path.stat().st_size
    media_type = vid.get("mime_type") or ("video/webm" if file_path.suffix.lower() == ".webm" else "video/mp4")

    range_header = request.headers.get("range")
    base_headers = {
        "Accept-Ranges": "bytes",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=3600",
    }

    if not range_header:
        def _iter_full():
            with file_path.open("rb") as f:
                while chunk := f.read(256 * 1024):
                    yield chunk

        return StreamingResponse(
            _iter_full(),
            status_code=status.HTTP_200_OK,
            media_type=media_type,
            headers={**base_headers, "Content-Length": str(file_size)},
        )

    m = _RANGE_HEADER_RE.match(range_header.strip())
    if not m:
        raise HTTPException(
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            detail="Invalid Range header.",
            headers={"Content-Range": f"bytes */{file_size}"},
        )
    start_str, end_str = m.group(1), m.group(2)
    if start_str == "" and end_str == "":
        raise HTTPException(
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            detail="Empty byte range.",
            headers={"Content-Range": f"bytes */{file_size}"},
        )
    if start_str == "":
        suffix_len = int(end_str)
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        start = int(start_str)
        # Default chunk up to 2 MB when end is open-ended for responsive scrubbing
        end = int(end_str) if end_str != "" else min(file_size - 1, start + (2 * 1024 * 1024) - 1)

    if start >= file_size or end < start:
        raise HTTPException(
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            detail="Requested range not satisfiable.",
            headers={"Content-Range": f"bytes */{file_size}"},
        )
    end = min(end, file_size - 1)
    content_length = end - start + 1

    def _iter_range():
        remaining = content_length
        with file_path.open("rb") as f:
            f.seek(start)
            while remaining > 0:
                chunk = f.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(
        _iter_range(),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=media_type,
        headers={
            **base_headers,
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(content_length),
        },
    )


@lms_router.get("/videos/{video_id}/subtitles")
async def get_media_video_subtitles(
    video_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.videos.read", "lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    vid = await _load_video_for_access(db, str(video_id), current_user)
    fp = _resolve_tenant_media_file(vid.get("subtitle_path"), tenant.slug)
    return Response(
        content=fp.read_bytes(),
        media_type="text/vtt; charset=utf-8",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@lms_router.get("/videos/{video_id}/thumbnail")
async def get_media_video_thumbnail(
    video_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.videos.read", "lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    vid = await _load_video_for_access(db, str(video_id), current_user)
    fp = _resolve_tenant_media_file(vid.get("thumbnail_url"), tenant.slug)
    ext = fp.suffix.lower()
    mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
    return Response(
        content=fp.read_bytes(),
        media_type=mime,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"},
    )


@lms_router.post("/videos/{video_id}/heartbeat")
async def record_video_watch_heartbeat(
    video_id: UUID,
    payload: VideoWatchHeartbeatPayload,
    current_user: AuthenticatedUser = Depends(
        _require_lms_access("lms.videos.read", "lms.courses.read", "portal.self.read", "portal.children.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Tracks video watch-time heartbeats, increments view_count on first watch, and syncs linked lesson progress."""
    vid = await _load_video_for_access(db, str(video_id), current_user)
    student_id = (
        await db.execute(
            text("SELECT id::text FROM students WHERE user_id = CAST(:uid AS uuid) LIMIT 1"),
            {"uid": current_user.user_id},
        )
    ).scalar_one_or_none()

    prev = (
        await db.execute(
            text(
                "SELECT id::text AS id, watched_seconds FROM media_studio_watch_logs WHERE video_id = CAST(:vid AS uuid) AND user_id = CAST(:uid AS uuid)"
            ),
            {"vid": str(video_id), "uid": current_user.user_id},
        )
    ).mappings().first()

    eff_duration = payload.duration_seconds or int(vid.get("duration_seconds") or 0)
    if payload.completed:
        comp_pct = 100.0
    elif eff_duration > 0:
        comp_pct = round(min(100.0, (payload.watched_seconds / eff_duration) * 100.0), 2)
    else:
        comp_pct = 100.0 if payload.completed else min(99.0, round(payload.watched_seconds / 6.0, 2))

    is_first_view = prev is None
    delta_watch = max(0, payload.watched_seconds - (int(prev["watched_seconds"]) if prev else 0))
    now_utc = datetime.now(_tz.utc)

    is_completed_watch = bool(payload.completed or comp_pct >= 90.0)
    completed_ts = now_utc if is_completed_watch else None
    log_row = (
        await db.execute(
            text(
                """
                INSERT INTO media_studio_watch_logs (
                    video_id, user_id, student_id, watched_seconds, last_position_seconds,
                    completion_pct, completed_at, updated_at
                )
                VALUES (
                    CAST(:vid AS uuid), CAST(:uid AS uuid), CAST(:sid AS uuid),
                    :watched, :pos, CAST(:pct AS numeric),
                    :comp_ts, :now_ts
                )
                ON CONFLICT (video_id, user_id) DO UPDATE
                SET watched_seconds = GREATEST(media_studio_watch_logs.watched_seconds, EXCLUDED.watched_seconds),
                    last_position_seconds = EXCLUDED.last_position_seconds,
                    completion_pct = GREATEST(media_studio_watch_logs.completion_pct, EXCLUDED.completion_pct),
                    completed_at = COALESCE(media_studio_watch_logs.completed_at, EXCLUDED.completed_at),
                    updated_at = EXCLUDED.updated_at
                RETURNING id::text AS id, watched_seconds, last_position_seconds,
                          completion_pct::float AS completion_pct, completed_at
                """
            ),
            {
                "vid": str(video_id),
                "uid": current_user.user_id,
                "sid": student_id,
                "watched": payload.watched_seconds,
                "pos": payload.last_position_seconds,
                "pct": comp_pct,
                "comp_ts": completed_ts,
                "now_ts": now_utc,
            },
        )
    ).mappings().one()

    await db.execute(
        text(
            """
            UPDATE media_studio_videos
            SET view_count = view_count + :vinc,
                total_watch_seconds = total_watch_seconds + :winc,
                duration_seconds = CASE WHEN duration_seconds = 0 AND :dur > 0 THEN :dur ELSE duration_seconds END,
                updated_at = NOW()
            WHERE id = CAST(:vid AS uuid)
            """
        ),
        {"vid": str(video_id), "vinc": 1 if is_first_view else 0, "winc": delta_watch, "dur": eff_duration},
    )

    # Also sync lms_lesson_progress if student & lesson_id supplied (or linked lesson exists)
    if student_id:
        target_lesson_id = str(payload.lesson_id) if payload.lesson_id else None
        if target_lesson_id:
            les = (
                await db.execute(
                    text("SELECT id::text AS id, course_id::text AS course_id FROM lms_lessons WHERE id = CAST(:lid AS uuid)"),
                    {"lid": target_lesson_id},
                )
            ).mappings().first()
            if les:
                next_st = "COMPLETED" if is_completed_watch else "IN_PROGRESS"
                await db.execute(
                    text(
                        """
                        INSERT INTO lms_lesson_progress (
                            lesson_id, course_id, student_id, status, watched_seconds,
                            last_position_seconds, completion_pct, completed_at, updated_at
                        )
                        VALUES (
                            CAST(:lid AS uuid), CAST(:cid AS uuid), CAST(:sid AS uuid),
                            :st, :watched, :pos, CAST(:pct AS numeric),
                            :comp_ts, :now_ts
                        )
                        ON CONFLICT (lesson_id, student_id) DO UPDATE
                        SET status = CASE WHEN lms_lesson_progress.status = 'COMPLETED' THEN 'COMPLETED' ELSE EXCLUDED.status END,
                            watched_seconds = GREATEST(lms_lesson_progress.watched_seconds, EXCLUDED.watched_seconds),
                            last_position_seconds = EXCLUDED.last_position_seconds,
                            completion_pct = GREATEST(lms_lesson_progress.completion_pct, EXCLUDED.completion_pct),
                            completed_at = COALESCE(lms_lesson_progress.completed_at, EXCLUDED.completed_at),
                            updated_at = EXCLUDED.updated_at
                        """
                    ),
                    {
                        "lid": les["id"],
                        "cid": les["course_id"],
                        "sid": student_id,
                        "st": next_st,
                        "watched": payload.watched_seconds,
                        "pos": payload.last_position_seconds,
                        "pct": comp_pct,
                        "comp_ts": completed_ts,
                        "now_ts": now_utc,
                    },
                )

    await db.commit()
    return {
        "video_id": str(video_id),
        **dict(log_row),
        "view_count_incremented": is_first_view,
    }


# Mount Phase U2 Self-Paced Chapter + Audio Player, Auto-Save Resume & Mastery Quiz routes
from app.modules.lms.self_paced_router import self_paced_router as _self_paced_router  # noqa: E402

lms_router.include_router(_self_paced_router)
