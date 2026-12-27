"""Pydantic v2 request schemas for the Enterprise Online Learning Suite (LMS + Virtual Classroom)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class CourseCreate(BaseModel):
    campus_id: UUID | None = None
    program_grade_id: UUID
    section_id: UUID | None = None
    subject_id: UUID
    teacher_id: UUID | None = None
    academic_year_id: UUID | None = None
    academic_term_id: UUID | None = None
    code: str = Field(..., min_length=2, max_length=40)
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    description_ar: str | None = None
    description_en: str | None = None
    cover_image_url: str | None = Field(default=None, max_length=500)
    is_published: bool = False
    completion_rule: Literal[
        "ALL_LESSONS",
        "ALL_LESSONS_AND_ASSESSMENTS",
        "MIN_SCORE_THRESHOLD",
        "TEACHER_SIGN_OFF",
    ] = "ALL_LESSONS_AND_ASSESSMENTS"
    prerequisite_course_id: UUID | None = None
    offline_bundle_enabled: bool = False
    delivery_mode: Literal["LIVE_COHORT", "SELF_PACED_CHAPTERS", "BLENDED_HYBRID"] = "BLENDED_HYBRID"
    estimated_hours: Decimal = Field(default=Decimal("10.00"), ge=Decimal("0"), le=Decimal("9999.99"))
    self_paced_retakes_unlimited: bool = True
    mastery_pass_percent: Decimal = Field(default=Decimal("70.00"), ge=Decimal("0"), le=Decimal("100"))
    mastery_exam_template_id: UUID | None = None
    lifetime_access: bool = True
    price_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    currency_code: str = Field(default="USD", min_length=2, max_length=8)


class CourseUpdate(BaseModel):
    program_grade_id: UUID | None = None
    section_id: UUID | None = None
    subject_id: UUID | None = None
    teacher_id: UUID | None = None
    academic_year_id: UUID | None = None
    academic_term_id: UUID | None = None
    title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    title_en: str | None = Field(default=None, min_length=2, max_length=240)
    description_ar: str | None = None
    description_en: str | None = None
    cover_image_url: str | None = Field(default=None, max_length=500)
    is_published: bool | None = None
    completion_rule: Literal[
        "ALL_LESSONS",
        "ALL_LESSONS_AND_ASSESSMENTS",
        "MIN_SCORE_THRESHOLD",
        "TEACHER_SIGN_OFF",
    ] | None = None
    prerequisite_course_id: UUID | None = None
    offline_bundle_enabled: bool | None = None
    delivery_mode: Literal["LIVE_COHORT", "SELF_PACED_CHAPTERS", "BLENDED_HYBRID"] | None = None
    estimated_hours: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("9999.99"))
    self_paced_retakes_unlimited: bool | None = None
    mastery_pass_percent: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    mastery_exam_template_id: UUID | None = None
    lifetime_access: bool | None = None
    price_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    currency_code: str | None = Field(default=None, min_length=2, max_length=8)


class ModuleCreate(BaseModel):
    sequence_order: int = Field(..., ge=1)
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    summary_ar: str | None = None
    summary_en: str | None = None
    unlock_at: datetime | None = None
    prerequisite_module_id: UUID | None = None
    is_published: bool = True


class ModuleUpdate(BaseModel):
    sequence_order: int | None = Field(default=None, ge=1)
    title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    title_en: str | None = Field(default=None, min_length=2, max_length=240)
    summary_ar: str | None = None
    summary_en: str | None = None
    unlock_at: datetime | None = None
    prerequisite_module_id: UUID | None = None
    is_published: bool | None = None


class LessonCreate(BaseModel):
    sequence_order: int = Field(default=1, ge=1)
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    lesson_type: Literal[
        "VIDEO",
        "DOCUMENT",
        "RICH_TEXT",
        "TEXT_RICH",
        "LIVE_SESSION",
        "ASSIGNMENT",
        "QUIZ",
        "SLIDE",
        "AUDIO",
        "LINK",
        "SCORM_H5P",
    ]
    media_video_id: UUID | None = None
    vault_doc_id: UUID | None = None
    curriculum_resource_id: UUID | None = None
    live_session_id: UUID | None = None
    assignment_id: UUID | None = None
    assessment_id: UUID | None = None
    content_media_url: str | None = Field(default=None, max_length=500)
    external_url: str | None = Field(default=None, max_length=500)
    body_html_ar: str | None = None
    body_html_en: str | None = None
    duration_seconds: int = Field(default=0, ge=0)
    is_downloadable: bool = False
    transcript_ar: str | None = None
    transcript_en: str | None = None
    is_mandatory: bool = True
    is_published: bool = True


class LessonUpdate(BaseModel):
    sequence_order: int | None = Field(default=None, ge=1)
    title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    title_en: str | None = Field(default=None, min_length=2, max_length=240)
    lesson_type: Literal[
        "VIDEO",
        "DOCUMENT",
        "RICH_TEXT",
        "TEXT_RICH",
        "LIVE_SESSION",
        "ASSIGNMENT",
        "QUIZ",
        "SLIDE",
        "AUDIO",
        "LINK",
        "SCORM_H5P",
    ] | None = None
    media_video_id: UUID | None = None
    vault_doc_id: UUID | None = None
    curriculum_resource_id: UUID | None = None
    live_session_id: UUID | None = None
    assignment_id: UUID | None = None
    assessment_id: UUID | None = None
    content_media_url: str | None = Field(default=None, max_length=500)
    external_url: str | None = Field(default=None, max_length=500)
    body_html_ar: str | None = None
    body_html_en: str | None = None
    duration_seconds: int | None = Field(default=None, ge=0)
    is_downloadable: bool | None = None
    is_mandatory: bool | None = None
    is_published: bool | None = None


class LessonProgressUpsert(BaseModel):
    status: Literal["NOT_STARTED", "IN_PROGRESS", "COMPLETED"] = "IN_PROGRESS"
    watched_seconds: int = Field(default=0, ge=0)
    last_position_seconds: int = Field(default=0, ge=0)
    completion_pct: float | None = Field(default=None, ge=0.0, le=100.0)


class QuestionBankCreate(BaseModel):
    campus_id: UUID | None = None
    subject_id: UUID
    program_grade_id: UUID | None = None
    topic: str = Field(..., min_length=2, max_length=160)
    bloom_level: Literal[
        "REMEMBER", "UNDERSTAND", "APPLY", "ANALYZE", "EVALUATE", "CREATE"
    ]
    difficulty: Literal["EASY", "MEDIUM", "HARD"] = "MEDIUM"
    question_type: Literal[
        "MCQ_SINGLE", "MCQ_MULTI", "TRUE_FALSE", "SHORT_ANSWER", "ESSAY", "MATCHING"
    ]
    prompt_ar: str = Field(..., min_length=2)
    prompt_en: str = Field(..., min_length=2)
    options_json: list[dict[str, Any]] = Field(default_factory=list)
    correct_answer_json: dict[str, Any] = Field(default_factory=dict)
    explanation_ar: str | None = None
    explanation_en: str | None = None
    default_points: Decimal = Field(default=Decimal("1.00"), gt=Decimal("0"))


class AssessmentCreate(BaseModel):
    course_id: UUID
    module_id: UUID | None = None
    exam_id: UUID | None = None
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    assessment_type: Literal["QUIZ", "MIDTERM", "FINAL", "PRACTICE"]
    question_items_json: list[dict[str, Any]] = Field(default_factory=list)
    time_limit_minutes: int | None = Field(default=None, gt=0)
    max_attempts: int = Field(default=1, ge=1)
    shuffle_questions: bool = True
    shuffle_options: bool = True
    max_score: Decimal = Field(default=Decimal("100.00"), gt=Decimal("0"))
    pass_score: Decimal = Field(default=Decimal("50.00"), ge=Decimal("0"))
    show_answers_after: Literal[
        "NEVER", "IMMEDIATELY", "AFTER_DUE_DATE", "AFTER_GRADING"
    ] = "AFTER_GRADING"
    available_from: datetime | None = None
    available_until: datetime | None = None
    is_published: bool = False


class StartAttemptPayload(BaseModel):
    idempotency_key: UUID


class SaveAnswerPayload(BaseModel):
    answers_json: dict[str, Any] = Field(default_factory=dict)


class SubmitAttemptPayload(BaseModel):
    answers_json: dict[str, Any] | None = None
    manual_queue_short_answer: bool = True


class ManualGradeAttemptPayload(BaseModel):
    final_score: Decimal = Field(..., ge=Decimal("0"))
    instructor_feedback: str | None = Field(default=None, max_length=2000)
    notify_student_recipient: str | None = None
    notify_channel: Literal["WHATSAPP", "SMS", "EMAIL", "PUSH"] = "EMAIL"


class AssignmentCreate(BaseModel):
    course_id: UUID
    module_id: UUID | None = None
    lesson_id: UUID | None = None
    exam_id: UUID | None = None
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    instructions_ar: str | None = None
    instructions_en: str | None = None
    rubric_criteria_json: list[dict[str, Any]] = Field(default_factory=list)
    max_score: Decimal = Field(default=Decimal("100.00"), gt=Decimal("0"))
    due_at: datetime
    late_policy: Literal["REJECT_LATE", "ALLOW_NO_PENALTY", "PENALTY_PER_DAY"] = "PENALTY_PER_DAY"
    late_penalty_pct_per_day: Decimal = Field(default=Decimal("10.00"), ge=Decimal("0"), le=Decimal("100"))
    max_late_days: int = Field(default=5, ge=0)
    allow_resubmission: bool = True
    plagiarism_check_enabled: bool = False
    is_published: bool = False


class AssignmentSubmissionPayload(BaseModel):
    status: Literal["DRAFT", "SUBMITTED", "RESUBMITTED"] = "SUBMITTED"
    submission_text: str | None = None
    file_media_url: str | None = Field(default=None, max_length=500)


class GradeAssignmentPayload(BaseModel):
    raw_score: Decimal = Field(..., ge=Decimal("0"))
    rubric_scores_json: list[dict[str, Any]] = Field(default_factory=list)
    instructor_feedback: str | None = Field(default=None, max_length=2000)


class GradebookSyncPayload(BaseModel):
    source_type: Literal["ASSESSMENT", "ASSIGNMENT"]
    source_id: UUID
    exam_id: UUID | None = None
    require_maker_checker: bool = True
    reason: str | None = Field(default=None, max_length=500)


class AssignmentUpdate(BaseModel):
    title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    title_en: str | None = Field(default=None, min_length=2, max_length=240)
    instructions_ar: str | None = None
    instructions_en: str | None = None
    rubric_criteria_json: list[dict[str, Any]] | None = None
    max_score: Decimal | None = Field(default=None, gt=Decimal("0"))
    due_at: datetime | None = None
    late_policy: Literal["REJECT_LATE", "ALLOW_NO_PENALTY", "PENALTY_PER_DAY"] | None = None
    late_penalty_pct_per_day: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    max_late_days: int | None = Field(default=None, ge=0)
    allow_resubmission: bool | None = None
    is_published: bool | None = None
    vault_doc_id: UUID | None = None


class ReorderIdsPayload(BaseModel):
    ordered_ids: list[UUID] = Field(..., min_length=1, max_length=200)


class LiveSessionCreate(BaseModel):
    campus_id: UUID | None = None
    course_id: UUID | None = None
    module_id: UUID | None = None
    grade_id: UUID | None = None
    section_id: UUID | None = None
    subject_id: UUID | None = None
    teacher_id: UUID | None = None
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    provider: Literal[
        "JITSI_EMBED",
        "JITSI_SELF_HOSTED",
        "JITSI",
        "ZOOM",
        "GOOGLE_MEET",
        "MS_TEAMS",
        "TEAMS",
        "BIGBLUEBUTTON",
        "CUSTOM_WEBRTC",
        "CUSTOM_URL",
    ] = "JITSI_EMBED"
    room_code: str | None = Field(default=None, max_length=120)
    meeting_url: str | None = Field(default=None, max_length=500)
    join_url: str | None = Field(default=None, max_length=500)
    host_controls_json: dict[str, Any] | None = None
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    start_now: bool = False
    attendance_auto_sync: bool = True
    notes: str | None = Field(default=None, max_length=2000)


class LiveSessionToggleControlPayload(BaseModel):
    control: Literal[
        "lobby",
        "mute_on_entry",
        "allow_screen_share",
        "allow_chat",
        "record_session",
    ]
    enabled: bool | None = None


class LiveSessionAttachRecordingPayload(BaseModel):
    recording_video_id: UUID | None = None
    title_en: str | None = Field(default=None, min_length=2, max_length=255)
    title_ar: str | None = Field(default=None, min_length=2, max_length=255)
    source_type: Literal["UPLOAD_MP4", "HLS_STREAM", "YOUTUBE", "VIMEO"] = "HLS_STREAM"
    external_url: str | None = Field(default=None, max_length=1000)
    duration_seconds: int = Field(default=0, ge=0)
    attach_to_course_id: UUID | None = None
    attach_to_module_id: UUID | None = None
    lesson_title_en: str | None = None
    lesson_title_ar: str | None = None


class LiveSessionHeartbeatPayload(BaseModel):
    student_id: UUID | None = None


class VideoChapterItem(BaseModel):
    time_seconds: int = Field(..., ge=0)
    title_en: str = Field(..., min_length=1, max_length=200)
    title_ar: str = Field(..., min_length=1, max_length=200)


class MediaVideoCreate(BaseModel):
    campus_id: UUID | None = None
    subject_id: UUID | None = None
    grade_id: UUID | None = None
    teacher_id: UUID | None = None
    title_en: str = Field(..., min_length=2, max_length=255)
    title_ar: str = Field(..., min_length=2, max_length=255)
    description_en: str | None = None
    description_ar: str | None = None
    source_type: Literal["HLS_STREAM", "YOUTUBE", "VIMEO"]
    external_url: str = Field(..., min_length=8, max_length=1000)
    thumbnail_url: str | None = Field(default=None, max_length=500)
    duration_seconds: int = Field(default=0, ge=0)
    chapters_json: list[VideoChapterItem] = Field(default_factory=list)
    transcript_text: str | None = None
    visibility: Literal["ADMIN_ONLY", "TEACHER_ONLY", "STUDENT_PARENT", "PUBLIC"] = "STUDENT_PARENT"
    is_published: bool = True


class MediaVideoUpdate(BaseModel):
    subject_id: UUID | None = None
    grade_id: UUID | None = None
    teacher_id: UUID | None = None
    title_en: str | None = Field(default=None, min_length=2, max_length=255)
    title_ar: str | None = Field(default=None, min_length=2, max_length=255)
    description_en: str | None = None
    description_ar: str | None = None
    external_url: str | None = Field(default=None, max_length=1000)
    thumbnail_url: str | None = Field(default=None, max_length=500)
    duration_seconds: int | None = Field(default=None, ge=0)
    chapters_json: list[VideoChapterItem] | None = None
    transcript_text: str | None = None
    visibility: Literal["ADMIN_ONLY", "TEACHER_ONLY", "STUDENT_PARENT", "PUBLIC"] | None = None
    is_published: bool | None = None


class VideoWatchHeartbeatPayload(BaseModel):
    watched_seconds: int = Field(..., ge=0)
    last_position_seconds: int = Field(..., ge=0)
    duration_seconds: int | None = Field(default=None, ge=0)
    completed: bool = False
    lesson_id: UUID | None = None


class LiveAttendanceEventPayload(BaseModel):
    action: Literal["JOIN", "LEAVE"]
    event_time: datetime | None = None
    student_id: UUID | None = None  # Only honored for teachers/admins; students resolve self


class DiscussionCreate(BaseModel):
    lesson_id: UUID | None = None
    title_ar: str | None = Field(default=None, max_length=240)
    title_en: str | None = Field(default=None, max_length=240)
    body: str = Field(..., min_length=1, max_length=5000)


class DiscussionReplyCreate(BaseModel):
    parent_reply_id: UUID | None = None
    body: str = Field(..., min_length=1, max_length=4000)


class DiscussionModeratePayload(BaseModel):
    is_pinned: bool | None = None
    is_resolved: bool | None = None
    is_locked: bool | None = None
    endorse_reply_id: UUID | None = None


class IssueCertificatePayload(BaseModel):
    student_id: UUID
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    final_grade_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    notify_recipient: str | None = None
    notify_channel: Literal["WHATSAPP", "SMS", "EMAIL", "PUSH"] = "EMAIL"
