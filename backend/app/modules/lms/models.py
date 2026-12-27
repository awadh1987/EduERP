"""SQLAlchemy 2.0 Async ORM models for the Enterprise Online Learning Suite.

Mirrors `backend/alembic_tenant/versions/0006_online_learning_suite.py` and the
legacy `lms_activities` / `lms_submissions` tables from `0001_init_tenant_schema.py`
so every FastAPI router, service, and Celery worker interacts with strictly typed,
PgBouncer-safe ORM entities.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class LmsBase(DeclarativeBase):
    """Declarative base for tenant-scoped LMS & Virtual Classroom ORM models."""


class LmsCourse(LmsBase):
    __tablename__ = "lms_courses"
    __table_args__ = (
        UniqueConstraint("academic_term_id", "code", name="uq_lms_courses_term_code"),
        CheckConstraint(
            "completion_rule IN ('ALL_LESSONS', 'ALL_LESSONS_AND_ASSESSMENTS', 'MIN_SCORE_THRESHOLD', 'TEACHER_SIGN_OFF')",
            name="ck_lms_courses_completion_rule",
        ),
        CheckConstraint(
            "prerequisite_course_id IS NULL OR prerequisite_course_id <> id",
            name="ck_lms_courses_no_self_prereq",
        ),
        CheckConstraint(
            "cover_image_url IS NULL OR (cover_image_url LIKE '/media/%' AND cover_image_url NOT LIKE '%..%')",
            name="ck_lms_courses_cover_media",
        ),
        Index("idx_lms_courses_scope", "campus_id", "academic_term_id", "program_grade_id", "is_published"),
        Index("idx_lms_courses_teacher", "teacher_id", "academic_term_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    campus_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("campuses.id", ondelete="RESTRICT"))
    program_grade_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("programs_or_grades.id", ondelete="RESTRICT"), nullable=False
    )
    section_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("sections.id", ondelete="SET NULL"))
    subject_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("subjects_courses.id", ondelete="RESTRICT"), nullable=False
    )
    teacher_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    academic_term_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("academic_terms.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    title_ar: Mapped[str] = mapped_column(String(240), nullable=False)
    title_en: Mapped[str] = mapped_column(String(240), nullable=False)
    description_ar: Mapped[str | None] = mapped_column(Text)
    description_en: Mapped[str | None] = mapped_column(Text)
    cover_image_url: Mapped[str | None] = mapped_column(String(500))
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    completion_rule: Mapped[str] = mapped_column(String(32), nullable=False, default="ALL_LESSONS_AND_ASSESSMENTS")
    prerequisite_course_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="SET NULL")
    )
    offline_bundle_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    delivery_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="BLENDED_HYBRID")
    estimated_hours: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("10.00"))
    self_paced_retakes_unlimited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    mastery_pass_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("70.00"))
    mastery_exam_template_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("exam_templates.id", ondelete="SET NULL")
    )
    lifetime_access: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    price_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    currency_code: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    modules: Mapped[list[LmsModule]] = relationship(back_populates="course", cascade="all, delete-orphan")
    self_paced_chapters: Mapped[list[SelfPacedChapter]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )


class LmsModule(LmsBase):
    __tablename__ = "lms_modules"
    __table_args__ = (
        UniqueConstraint("course_id", "sequence_order", name="uq_lms_modules_course_order"),
        CheckConstraint("sequence_order >= 1", name="ck_lms_modules_sequence_order"),
        CheckConstraint(
            "prerequisite_module_id IS NULL OR prerequisite_module_id <> id",
            name="ck_lms_modules_no_self_prereq",
        ),
        Index("idx_lms_modules_course_order", "course_id", "sequence_order"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="CASCADE"), nullable=False
    )
    sequence_order: Mapped[int] = mapped_column(Integer, nullable=False)
    title_ar: Mapped[str] = mapped_column(String(240), nullable=False)
    title_en: Mapped[str] = mapped_column(String(240), nullable=False)
    summary_ar: Mapped[str | None] = mapped_column(Text)
    summary_en: Mapped[str | None] = mapped_column(Text)
    unlock_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    prerequisite_module_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_modules.id", ondelete="SET NULL")
    )
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    course: Mapped[LmsCourse] = relationship(back_populates="modules")
    lessons: Mapped[list[LmsLesson]] = relationship(back_populates="module", cascade="all, delete-orphan")


class LmsLesson(LmsBase):
    __tablename__ = "lms_lessons"
    __table_args__ = (
        UniqueConstraint("module_id", "sequence_order", name="uq_lms_lessons_module_order"),
        CheckConstraint("sequence_order >= 1", name="ck_lms_lessons_sequence_order"),
        CheckConstraint("duration_seconds >= 0", name="ck_lms_lessons_duration_nonneg"),
        CheckConstraint(
            "lesson_type IN ('VIDEO', 'DOCUMENT', 'SLIDE', 'AUDIO', 'LINK', 'SCORM_H5P', 'TEXT_RICH')",
            name="ck_lms_lessons_type",
        ),
        CheckConstraint(
            "content_media_url IS NULL OR (content_media_url LIKE '/media/%' AND content_media_url NOT LIKE '%..%')",
            name="ck_lms_lessons_media_url",
        ),
        CheckConstraint(
            "external_url IS NULL OR external_url LIKE 'https://%'",
            name="ck_lms_lessons_external_https",
        ),
        Index("idx_lms_lessons_course_module", "course_id", "module_id", "sequence_order"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    module_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_modules.id", ondelete="CASCADE"), nullable=False
    )
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="CASCADE"), nullable=False
    )
    sequence_order: Mapped[int] = mapped_column(Integer, nullable=False)
    title_ar: Mapped[str] = mapped_column(String(240), nullable=False)
    title_en: Mapped[str] = mapped_column(String(240), nullable=False)
    lesson_type: Mapped[str] = mapped_column(String(20), nullable=False)
    content_media_url: Mapped[str | None] = mapped_column(String(500))
    external_url: Mapped[str | None] = mapped_column(String(500))
    body_html_ar: Mapped[str | None] = mapped_column(Text)
    body_html_en: Mapped[str | None] = mapped_column(Text)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_downloadable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    transcript_ar: Mapped[str | None] = mapped_column(Text)
    transcript_en: Mapped[str | None] = mapped_column(Text)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    module: Mapped[LmsModule] = relationship(back_populates="lessons")


class LmsLessonProgress(LmsBase):
    __tablename__ = "lms_lesson_progress"
    __table_args__ = (
        UniqueConstraint("lesson_id", "student_id", name="uq_lms_lesson_progress_student"),
        CheckConstraint("status IN ('NOT_STARTED', 'IN_PROGRESS', 'COMPLETED')", name="ck_lms_lesson_progress_status"),
        CheckConstraint(
            "watched_seconds >= 0 AND last_position_seconds >= 0",
            name="ck_lms_lesson_progress_nonneg",
        ),
        CheckConstraint(
            "(status = 'COMPLETED' AND completed_at IS NOT NULL) OR (status <> 'COMPLETED')",
            name="ck_lms_lesson_progress_completed_ts",
        ),
        Index("idx_lms_lesson_progress_student_course", "student_id", "course_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    lesson_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_lessons.id", ondelete="CASCADE"), nullable=False
    )
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="NOT_STARTED")
    watched_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_position_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LmsQuestionBankItem(LmsBase):
    __tablename__ = "lms_question_bank"
    __table_args__ = (
        CheckConstraint(
            "bloom_level IN ('REMEMBER', 'UNDERSTAND', 'APPLY', 'ANALYZE', 'EVALUATE', 'CREATE')",
            name="ck_lms_question_bank_bloom",
        ),
        CheckConstraint("difficulty IN ('EASY', 'MEDIUM', 'HARD')", name="ck_lms_question_bank_difficulty"),
        CheckConstraint(
            "question_type IN ('MCQ_SINGLE', 'MCQ_MULTI', 'TRUE_FALSE', 'SHORT_ANSWER', 'ESSAY', 'MATCHING')",
            name="ck_lms_question_bank_type",
        ),
        CheckConstraint("default_points > 0", name="ck_lms_question_bank_points"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    campus_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("campuses.id", ondelete="RESTRICT"))
    subject_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("subjects_courses.id", ondelete="RESTRICT"), nullable=False
    )
    program_grade_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("programs_or_grades.id", ondelete="SET NULL")
    )
    author_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    topic: Mapped[str] = mapped_column(String(160), nullable=False)
    bloom_level: Mapped[str] = mapped_column(String(20), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM")
    question_type: Mapped[str] = mapped_column(String(20), nullable=False)
    prompt_ar: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_en: Mapped[str] = mapped_column(Text, nullable=False)
    options_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    correct_answer_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    explanation_ar: Mapped[str | None] = mapped_column(Text)
    explanation_en: Mapped[str | None] = mapped_column(Text)
    default_points: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("1.00"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LmsAssessment(LmsBase):
    __tablename__ = "lms_assessments"
    __table_args__ = (
        CheckConstraint("assessment_type IN ('QUIZ', 'MIDTERM', 'FINAL', 'PRACTICE')", name="ck_lms_assessments_type"),
        CheckConstraint("time_limit_minutes IS NULL OR time_limit_minutes > 0", name="ck_lms_assessments_time_limit"),
        CheckConstraint("max_attempts >= 1", name="ck_lms_assessments_max_attempts"),
        CheckConstraint("max_score > 0 AND pass_score >= 0 AND pass_score <= max_score", name="ck_lms_assessments_score"),
        CheckConstraint(
            "show_answers_after IN ('NEVER', 'IMMEDIATELY', 'AFTER_DUE_DATE', 'AFTER_GRADING')",
            name="ck_lms_assessments_show_answers",
        ),
        Index("idx_lms_assessments_course", "course_id", "assessment_type", "is_published"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="CASCADE"), nullable=False
    )
    module_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("lms_modules.id", ondelete="SET NULL"))
    exam_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("exams.id", ondelete="SET NULL"))
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title_ar: Mapped[str] = mapped_column(String(240), nullable=False)
    title_en: Mapped[str] = mapped_column(String(240), nullable=False)
    assessment_type: Mapped[str] = mapped_column(String(20), nullable=False)
    question_items_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    time_limit_minutes: Mapped[int | None] = mapped_column(Integer)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    shuffle_questions: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    shuffle_options: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    max_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("100.00"))
    pass_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("50.00"))
    show_answers_after: Mapped[str] = mapped_column(String(24), nullable=False, default="AFTER_GRADING")
    available_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    available_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LmsAssessmentAttempt(LmsBase):
    __tablename__ = "lms_assessment_attempts"
    __table_args__ = (
        UniqueConstraint("assessment_id", "student_id", "attempt_number", name="uq_lms_assessment_attempts_number"),
        CheckConstraint("attempt_number >= 1", name="ck_lms_assessment_attempts_number"),
        CheckConstraint(
            "status IN ('IN_PROGRESS', 'SUBMITTED', 'AUTO_GRADED', 'MANUAL_REVIEW_REQUIRED', 'GRADED')",
            name="ck_lms_assessment_attempts_status",
        ),
        Index("idx_lms_assessment_attempts_lookup", "assessment_id", "student_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    assessment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_assessments.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(28), nullable=False, default="IN_PROGRESS")
    answers_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    grading_breakdown_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    graded_by: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    raw_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    final_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    instructor_feedback: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LmsAssignment(LmsBase):
    __tablename__ = "lms_assignments"
    __table_args__ = (
        CheckConstraint("max_score > 0", name="ck_lms_assignments_max_score"),
        CheckConstraint(
            "late_policy IN ('REJECT_LATE', 'ALLOW_NO_PENALTY', 'PENALTY_PER_DAY')",
            name="ck_lms_assignments_late_policy",
        ),
        CheckConstraint(
            "late_penalty_pct_per_day >= 0 AND late_penalty_pct_per_day <= 100",
            name="ck_lms_assignments_late_penalty",
        ),
        CheckConstraint("max_late_days >= 0", name="ck_lms_assignments_max_late_days"),
        Index("idx_lms_assignments_course_due", "course_id", "due_at"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="CASCADE"), nullable=False
    )
    module_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("lms_modules.id", ondelete="SET NULL"))
    lesson_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("lms_lessons.id", ondelete="SET NULL"))
    exam_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("exams.id", ondelete="SET NULL"))
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title_ar: Mapped[str] = mapped_column(String(240), nullable=False)
    title_en: Mapped[str] = mapped_column(String(240), nullable=False)
    instructions_ar: Mapped[str | None] = mapped_column(Text)
    instructions_en: Mapped[str | None] = mapped_column(Text)
    rubric_criteria_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    max_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("100.00"))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    late_policy: Mapped[str] = mapped_column(String(24), nullable=False, default="PENALTY_PER_DAY")
    late_penalty_pct_per_day: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("10.00"))
    max_late_days: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    allow_resubmission: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    plagiarism_check_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LmsAssignmentSubmission(LmsBase):
    __tablename__ = "lms_assignment_submissions"
    __table_args__ = (
        UniqueConstraint("assignment_id", "student_id", "version_number", name="uq_lms_assignment_submissions_ver"),
        CheckConstraint("version_number >= 1", name="ck_lms_assignment_submissions_ver"),
        CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED', 'GRADED', 'RESUBMITTED')",
            name="ck_lms_assignment_submissions_status",
        ),
        CheckConstraint(
            "file_media_url IS NULL OR (file_media_url LIKE '/media/%' AND file_media_url NOT LIKE '%..%')",
            name="ck_lms_assignment_submissions_media",
        ),
        Index("idx_lms_assignment_submissions_lookup", "assignment_id", "student_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    assignment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_assignments.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="DRAFT")
    submission_text: Mapped[str | None] = mapped_column(Text)
    file_media_url: Mapped[str | None] = mapped_column(String(500))
    rubric_scores_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    similarity_score_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    plagiarism_report_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    is_late: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    late_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    raw_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    final_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    instructor_feedback: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    graded_by: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LmsLiveSession(LmsBase):
    __tablename__ = "lms_live_sessions"
    __table_args__ = (
        CheckConstraint(
            "provider IN ('JITSI_SELF_HOSTED', 'JITSI', 'ZOOM', 'GOOGLE_MEET', 'MS_TEAMS', 'TEAMS', 'BIGBLUEBUTTON', 'CUSTOM_WEBRTC', 'CUSTOM_URL')",
            name="ck_lms_live_sessions_provider",
        ),
        CheckConstraint(
            "status IN ('SCHEDULED', 'LIVE', 'ENDED', 'CANCELLED')",
            name="ck_lms_live_sessions_status",
        ),
        CheckConstraint("scheduled_end > scheduled_start", name="ck_lms_live_sessions_window"),
        CheckConstraint("meeting_url LIKE 'https://%'", name="ck_lms_live_sessions_https"),
        Index("idx_lms_live_sessions_course_schedule", "course_id", "scheduled_start", "status"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    campus_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("campuses.id", ondelete="RESTRICT"))
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="CASCADE"), nullable=False
    )
    module_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("lms_modules.id", ondelete="SET NULL"))
    host_teacher_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title_ar: Mapped[str] = mapped_column(String(240), nullable=False)
    title_en: Mapped[str] = mapped_column(String(240), nullable=False)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    meeting_url: Mapped[str] = mapped_column(String(500), nullable=False)
    recording_url: Mapped[str | None] = mapped_column(String(500))
    scheduled_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="SCHEDULED")
    attendance_auto_sync: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LmsLiveAttendance(LmsBase):
    __tablename__ = "lms_live_attendance"
    __table_args__ = (
        UniqueConstraint("live_session_id", "student_id", name="uq_lms_live_attendance_session_student"),
        CheckConstraint("duration_seconds >= 0", name="ck_lms_live_attendance_duration"),
        CheckConstraint("left_at IS NULL OR left_at >= joined_at", name="ck_lms_live_attendance_window"),
        Index("idx_lms_live_attendance_student", "student_id", "live_session_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    live_session_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_live_sessions.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    synced_attendance_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("student_attendance.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LmsDiscussion(LmsBase):
    __tablename__ = "lms_discussions"
    __table_args__ = (
        CheckConstraint("title_ar IS NOT NULL OR title_en IS NOT NULL", name="ck_lms_discussions_title"),
        Index("idx_lms_discussions_course_lesson", "course_id", "lesson_id", "is_pinned", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="CASCADE"), nullable=False
    )
    lesson_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("lms_lessons.id", ondelete="SET NULL"))
    author_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title_ar: Mapped[str | None] = mapped_column(String(240))
    title_en: Mapped[str | None] = mapped_column(String(240))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    replies: Mapped[list[LmsDiscussionReply]] = relationship(back_populates="discussion", cascade="all, delete-orphan")


class LmsDiscussionReply(LmsBase):
    __tablename__ = "lms_discussion_replies"
    __table_args__ = (
        CheckConstraint("parent_reply_id IS NULL OR parent_reply_id <> id", name="ck_lms_discussion_replies_no_self"),
        Index("idx_lms_discussion_replies_thread", "discussion_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    discussion_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_discussions.id", ondelete="CASCADE"), nullable=False
    )
    parent_reply_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_discussion_replies.id", ondelete="CASCADE")
    )
    author_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_teacher_endorsed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    discussion: Mapped[LmsDiscussion] = relationship(back_populates="replies")


class LmsCertificate(LmsBase):
    __tablename__ = "lms_certificates"
    __table_args__ = (
        UniqueConstraint("course_id", "student_id", name="uq_lms_certificates_course_student"),
        CheckConstraint(
            "final_grade_pct IS NULL OR (final_grade_pct >= 0 AND final_grade_pct <= 100)",
            name="ck_lms_certificates_grade_pct",
        ),
        CheckConstraint(
            "certificate_pdf_url IS NULL OR (certificate_pdf_url LIKE '/media/%' AND certificate_pdf_url NOT LIKE '%..%')",
            name="ck_lms_certificates_pdf_media",
        ),
        Index("idx_lms_certificates_student", "student_id", "issued_at"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    campus_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("campuses.id", ondelete="RESTRICT"))
    course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="RESTRICT"), nullable=False
    )
    student_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("students.id", ondelete="RESTRICT"), nullable=False
    )
    issued_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    certificate_no: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    verification_token: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    title_ar: Mapped[str] = mapped_column(String(240), nullable=False)
    title_en: Mapped[str] = mapped_column(String(240), nullable=False)
    final_grade_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    certificate_pdf_url: Mapped[str | None] = mapped_column(String(500))
    template_metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revocation_reason: Mapped[str | None] = mapped_column(Text)


class LmsActivity(LmsBase):
    """Legacy `lms_activities` table cleanly extended with nullable course_id and lesson_id."""

    __tablename__ = "lms_activities"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    section_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("sections.id"), nullable=False)
    subject_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("subjects_courses.id"), nullable=False)
    teacher_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    course_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="SET NULL"))
    lesson_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("lms_lessons.id", ondelete="SET NULL"))
    activity_type: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    instructions: Mapped[str | None] = mapped_column(Text)
    attachment_url: Mapped[str | None] = mapped_column(String(500))
    max_score: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("100.00"))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class LmsSubmission(LmsBase):
    """Legacy `lms_submissions` table preserved without breaking modifications."""

    __tablename__ = "lms_submissions"
    __table_args__ = (UniqueConstraint("activity_id", "student_id", name="uq_lms_submissions_activity_student"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    activity_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_activities.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("students.id"), nullable=False)
    submission_text: Mapped[str | None] = mapped_column(Text)
    file_url: Mapped[str | None] = mapped_column(String(500))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    feedback: Mapped[str | None] = mapped_column(Text)
    graded_by: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"))


class SelfPacedChapter(LmsBase):
    """Phase U2 self-paced learning chapter with mental-model process steps and bilingual audio."""

    __tablename__ = "self_paced_chapters"
    __table_args__ = (
        CheckConstraint("chapter_order >= 1", name="ck_self_paced_chapters_order"),
        CheckConstraint("estimated_minutes >= 1", name="ck_self_paced_chapters_minutes"),
        Index("idx_self_paced_chapters_course_order", "lms_course_id", "chapter_order", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    lms_course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="CASCADE"), nullable=False
    )
    chapter_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    title_ar: Mapped[str] = mapped_column(String(240), nullable=False)
    title_en: Mapped[str] = mapped_column(String(240), nullable=False)
    estimated_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    summary_ar: Mapped[str | None] = mapped_column(Text)
    summary_en: Mapped[str | None] = mapped_column(Text)
    process_steps_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    audio_file_path_ar: Mapped[str | None] = mapped_column(String(500))
    audio_file_path_en: Mapped[str | None] = mapped_column(String(500))
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    course: Mapped[LmsCourse] = relationship(back_populates="self_paced_chapters")
    topics: Mapped[list[SelfPacedTopic]] = relationship(back_populates="chapter", cascade="all, delete-orphan")


class SelfPacedTopic(LmsBase):
    """Phase U2 self-paced topic with bilingual markdown, real-world case study, and bilingual audio."""

    __tablename__ = "self_paced_topics"
    __table_args__ = (
        CheckConstraint("topic_order >= 1", name="ck_self_paced_topics_order"),
        Index("idx_self_paced_topics_chapter_order", "chapter_id", "topic_order", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    chapter_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("self_paced_chapters.id", ondelete="CASCADE"), nullable=False
    )
    topic_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    title_ar: Mapped[str] = mapped_column(String(240), nullable=False)
    title_en: Mapped[str] = mapped_column(String(240), nullable=False)
    body_markdown_ar: Mapped[str] = mapped_column(Text, nullable=False, default="")
    body_markdown_en: Mapped[str] = mapped_column(Text, nullable=False, default="")
    real_world_case_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    audio_file_path_ar: Mapped[str | None] = mapped_column(String(500))
    audio_file_path_en: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    chapter: Mapped[SelfPacedChapter] = relationship(back_populates="topics")


class LearnerChapterProgress(LmsBase):
    """Phase U2 cloud auto-save resume state and mastery final quiz progress per user & course."""

    __tablename__ = "learner_chapter_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "lms_course_id", name="uq_learner_chapter_progress_user_course"),
        Index("idx_learner_chapter_progress_course", "lms_course_id", "quiz_passed", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    lms_course_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lms_courses.id", ondelete="CASCADE"), nullable=False
    )
    last_chapter_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("self_paced_chapters.id", ondelete="SET NULL")
    )
    last_topic_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("self_paced_topics.id", ondelete="SET NULL")
    )
    completed_topic_ids_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    audio_position_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    scroll_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    progress_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    quiz_attempts_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quiz_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    best_quiz_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
