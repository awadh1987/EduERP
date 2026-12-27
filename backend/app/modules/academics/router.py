"""Academics Router: Structure, Clash-Free Timetable Builder, Exam Marks, GPA & Bilingual WeasyPrint PDFs."""
from __future__ import annotations

import html
import ipaddress
import json
import os
import re
import uuid
from datetime import date, time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.grade_matrix import (
    SEPARATED_35_GRADE_MATRIX,
    validate_stage_code,
)
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
    require_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.curricula.router import (
    MAX_CURRICULUM_UPLOAD_FILES,
    resolve_confined_curricula_dir,
    resolve_confined_curricula_file,
    sanitize_display_filename,
    validate_curriculum_file_bytes,
)
from app.modules.documents.pdf_engine import render_branded_pdf

academics_router = APIRouter(prefix="/api/v1/academics", tags=["Academics & Report Cards"])

TEMPLATE_DIR = Path(__file__).resolve().parents[2] / "templates" / "pdf"
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media")).resolve()
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


# ------------------------------------------------------------------
# Grading Scale & Safe Asset Resolution Helpers
# ------------------------------------------------------------------
def compute_grade_and_gpa(percentage: float) -> tuple[str, float]:
    """Maps a 0-100 percentage score to letter grade and 4.0 GPA scale."""
    pct = max(0.0, min(100.0, float(percentage)))
    if pct >= 95.0:
        return "A+", 4.00
    if pct >= 90.0:
        return "A", 3.75
    if pct >= 85.0:
        return "B+", 3.50
    if pct >= 80.0:
        return "B", 3.00
    if pct >= 75.0:
        return "C+", 2.50
    if pct >= 70.0:
        return "C", 2.00
    if pct >= 60.0:
        return "D", 1.00
    return "F", 0.00


def _sanitize_hex_color(value: str | None, fallback: str) -> str:
    if value and _HEX_COLOR_RE.match(value.strip()):
        return value.strip()
    return fallback


def _is_safe_public_url(raw_url: str) -> bool:
    parsed = urlparse(raw_url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    except ValueError:
        pass
    return True


def _resolve_branding_asset_for_pdf(raw_url: str | None) -> str | None:
    """Safely resolves local `/media/...` paths inside MEDIA_ROOT or verified public HTTPS URLs."""
    if not raw_url:
        return None
    cleaned = raw_url.strip()
    if cleaned.startswith("/media/"):
        rel = cleaned[len("/media/"):].lstrip("/")
        candidate = (MEDIA_ROOT / rel).resolve()
        if candidate.is_relative_to(MEDIA_ROOT) and candidate.is_file():
            return candidate.as_uri()
        return None
    if _is_safe_public_url(cleaned):
        return cleaned
    return None


def _safe_weasyprint_url_fetcher(url: str) -> dict[str, Any]:
    """Blocks SSRF & arbitrary file reads when WeasyPrint resolves embedded images."""
    from weasyprint import default_url_fetcher

    parsed = urlparse(url)
    if parsed.scheme == "file":
        candidate = Path(parsed.path).resolve()
        if not candidate.is_relative_to(MEDIA_ROOT):
            raise ValueError("Blocked local file access outside MEDIA_ROOT.")
        return default_url_fetcher(url)
    if _is_safe_public_url(url):
        return default_url_fetcher(url)
    raise ValueError("Blocked disallowed URL scheme or private host in PDF asset.")


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class AcademicYearCreate(BaseModel):
    code: str = Field(..., min_length=4, max_length=20)
    name_en: str = Field(..., min_length=2, max_length=100)
    name_ar: str = Field(..., min_length=2, max_length=100)
    start_date: date
    end_date: date
    is_current: bool = False


class AcademicTermCreate(BaseModel):
    academic_year_id: UUID
    name_en: str = Field(..., min_length=2, max_length=100)
    name_ar: str = Field(..., min_length=2, max_length=100)
    start_date: date
    end_date: date
    weight_percent: float = Field(default=50.0, ge=0.0, le=100.0)


class ProgramGradeCreate(BaseModel):
    campus_id: UUID
    level_type: Literal["K12_GRADE", "COLLEGE_PROGRAM"]
    stage_code: str | None = Field(default=None, max_length=30)
    code: str = Field(..., min_length=1, max_length=30)
    name_en: str = Field(..., min_length=2, max_length=150)
    name_ar: str = Field(..., min_length=2, max_length=150)
    required_credit_hours: float | None = Field(default=None, gt=0)
    sequence_order: int = Field(default=1, ge=1)


class SectionCreate(BaseModel):
    program_grade_id: UUID
    academic_year_id: UUID
    name_en: str = Field(..., min_length=1, max_length=50)
    name_ar: str = Field(..., min_length=1, max_length=50)
    capacity: int = Field(default=30, ge=1, le=500)
    homeroom_teacher_id: UUID | None = None


DEFAULT_GRADING_WEIGHTS: dict[str, float] = {
    "exams": 40.0,
    "classwork": 20.0,
    "homework": 15.0,
    "labs": 15.0,
    "attendance": 10.0,
}

VALID_SLOT_TYPES: frozenset[str] = frozenset(
    {"LESSON", "LAB", "ACTIVITY", "BREAK", "EXAM_PREP"}
)
VALID_SUBJECT_RESOURCE_TYPES: frozenset[str] = frozenset(
    {"TEXTBOOK", "SYLLABUS", "WORKSHEET", "SLIDES", "TEACHER_GUIDE", "REFERENCE", "OTHER"}
)

WEEKDAY_LABELS: list[dict[str, Any]] = [
    {"day": 0, "en": "Sunday", "ar": "الأحد"},
    {"day": 1, "en": "Monday", "ar": "الإثنين"},
    {"day": 2, "en": "Tuesday", "ar": "الثلاثاء"},
    {"day": 3, "en": "Wednesday", "ar": "الأربعاء"},
    {"day": 4, "en": "Thursday", "ar": "الخميس"},
    {"day": 5, "en": "Friday", "ar": "الجمعة"},
    {"day": 6, "en": "Saturday", "ar": "السبت"},
]


def _validate_grading_weights(weights: dict[str, float] | None) -> dict[str, float]:
    if weights is None:
        return dict(DEFAULT_GRADING_WEIGHTS)
    cleaned: dict[str, float] = {}
    total = 0.0
    for k, v in weights.items():
        key = str(k).strip().lower()
        if not key:
            continue
        val = float(v)
        if val < 0.0 or val > 100.0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Grading weight '{key}' must be between 0 and 100.",
            )
        cleaned[key] = round(val, 2)
        total += val
    if cleaned and abs(total - 100.0) > 0.05:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Grading weights must total 100% (got {round(total, 2)}%).",
        )
    return cleaned or dict(DEFAULT_GRADING_WEIGHTS)


def _parse_time_value(raw: time | str) -> time:
    if isinstance(raw, time):
        return raw
    txt = str(raw).strip()
    parts = txt.split(":")
    if len(parts) < 2:
        raise HTTPException(status_code=400, detail=f"Invalid time format '{raw}'. Expected HH:MM.")
    try:
        return time(int(parts[0]), int(parts[1]), int(parts[2]) if len(parts) > 2 else 0)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid time value '{raw}'.") from exc


def _parse_optional_date(raw: date | str | None) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid date '{raw}'. Expected YYYY-MM-DD.") from exc


class SubjectCourseCreate(BaseModel):
    program_grade_id: UUID | None = None
    code: str = Field(..., min_length=2, max_length=30)
    name_en: str = Field(..., min_length=2, max_length=150)
    name_ar: str = Field(..., min_length=2, max_length=150)
    description_en: str | None = None
    description_ar: str | None = None
    credit_hours: float = Field(default=1.0, gt=0.0, le=20.0)
    weekly_periods: int = Field(default=3, ge=0, le=40)
    pass_mark: float = Field(default=50.0, ge=0.0, le=1000.0)
    max_mark: float = Field(default=100.0, gt=0.0, le=1000.0)
    grading_weights_json: dict[str, float] | None = None
    syllabus_doc_id: UUID | None = None
    color_hex: str = Field(default="#4F46E5", max_length=7)
    prerequisite_course_id: UUID | None = None
    is_elective: bool = False


class SubjectTeacherAssignmentCreate(BaseModel):
    teacher_id: UUID
    program_grade_id: UUID | None = None
    section_id: UUID | None = None
    academic_year_id: UUID | None = None
    campus_id: UUID | None = None
    is_primary: bool = True
    weekly_periods: int | None = Field(default=None, ge=0, le=40)


class TimetableSlotCreate(BaseModel):
    campus_id: UUID
    academic_year_id: UUID
    section_id: UUID
    subject_id: UUID | None = None
    teacher_id: UUID | None = None
    substitute_teacher_id: UUID | None = None
    day_of_week: int = Field(..., ge=0, le=6)
    start_time: time
    end_time: time
    room_code: str | None = Field(default=None, max_length=50)
    room_name: str | None = Field(default=None, max_length=120)
    slot_type: Literal["LESSON", "LAB", "ACTIVITY", "BREAK", "EXAM_PREP"] = "LESSON"
    effective_from: date | None = None
    effective_to: date | None = None
    notes: str | None = Field(default=None, max_length=500)


class TimetableConflictCheckRequest(BaseModel):
    campus_id: UUID
    academic_year_id: UUID
    section_id: UUID
    teacher_id: UUID | None = None
    substitute_teacher_id: UUID | None = None
    day_of_week: int = Field(..., ge=0, le=6)
    start_time: time
    end_time: time
    room_code: str | None = Field(default=None, max_length=50)
    effective_from: date | None = None
    effective_to: date | None = None
    exclude_slot_id: UUID | None = None


class TimetableBulkCopyRequest(BaseModel):
    academic_year_id: UUID | None = None
    source_section_id: UUID
    target_section_ids: list[UUID] = Field(..., min_length=1, max_length=30)
    source_effective_from: date | None = None
    source_effective_to: date | None = None
    target_effective_from: date | None = None
    target_effective_to: date | None = None
    clear_room_on_copy: bool = True
    skip_conflicts: bool = False


class SubstituteAssignRequest(BaseModel):
    substitute_teacher_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=500)


class ExamCreate(BaseModel):
    academic_term_id: UUID
    program_grade_id: UUID
    subject_id: UUID
    title_en: str = Field(..., min_length=2, max_length=150)
    title_ar: str = Field(..., min_length=2, max_length=150)
    max_marks: float = Field(..., gt=0.0, le=1000.0)
    weight_percent: float = Field(..., ge=0.0, le=100.0)
    exam_date: date | None = None


class StudentMarkEntry(BaseModel):
    student_id: UUID
    marks_obtained: float = Field(..., ge=0.0)
    remarks: str | None = Field(default=None, max_length=500)


class BulkMarksPayload(BaseModel):
    entries: list[StudentMarkEntry] = Field(..., min_length=1, max_length=500)


# ------------------------------------------------------------------
# 1. Academic Years, Terms, Grades/Programs, Sections & Subjects
# ------------------------------------------------------------------
@academics_router.get("/years")
async def list_academic_years(
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, name_en, name_ar, start_date, end_date, is_current
                FROM academic_years
                ORDER BY start_date DESC
                """
            )
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@academics_router.post("/years", status_code=status.HTTP_201_CREATED)
async def create_academic_year(
    payload: AcademicYearCreate,
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.end_date <= payload.start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_date must be strictly after start_date.",
        )

    if payload.is_current:
        await db.execute(text("UPDATE academic_years SET is_current = FALSE WHERE is_current = TRUE"))

    row = (
        await db.execute(
            text(
                """
                INSERT INTO academic_years (code, name_en, name_ar, start_date, end_date, is_current)
                VALUES (:code, :name_en, :name_ar, :start_date, :end_date, :is_current)
                RETURNING id::text AS id, code, name_en, name_ar, start_date, end_date, is_current
                """
            ),
            payload.model_dump(),
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


class AcademicYearPatch(BaseModel):
    code: str | None = Field(default=None, min_length=4, max_length=20)
    name_en: str | None = Field(default=None, min_length=2, max_length=100)
    name_ar: str | None = Field(default=None, min_length=2, max_length=100)
    start_date: date | None = None
    end_date: date | None = None
    is_current: bool | None = None


@academics_router.patch("/years/{year_id}")
async def update_academic_year(
    year_id: UUID,
    payload: AcademicYearPatch,
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.is_current:
        await db.execute(text("UPDATE academic_years SET is_current = FALSE WHERE is_current = TRUE"))
    sets: list[str] = []
    params: dict[str, Any] = {"yid": str(year_id)}
    for col in ("code", "name_en", "name_ar", "start_date", "end_date", "is_current"):
        val = getattr(payload, col)
        if val is not None:
            sets.append(f"{col} = :{col}")
            params[col] = val.strip() if isinstance(val, str) else val
    if not sets:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    row = (
        await db.execute(
            text(
                f"UPDATE academic_years SET {', '.join(sets)} WHERE id = CAST(:yid AS uuid) "
                "RETURNING id::text AS id, code, name_en, name_ar, start_date, end_date, is_current"
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Academic year not found.")
    await db.commit()
    return dict(row)


@academics_router.delete("/years/{year_id}")
async def delete_academic_year(
    year_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM academic_years WHERE id = CAST(:yid AS uuid) AND is_current = FALSE RETURNING id::text"),
        {"yid": str(year_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Cannot delete current or non-existent academic year.")
    await db.commit()
    return {"status": "deleted", "year_id": str(year_id)}


@academics_router.get("/terms")
async def list_academic_terms(
    academic_year_id: UUID | None = Query(default=None),
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if academic_year_id:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, academic_year_id::text AS academic_year_id,
                           name_en, name_ar, start_date, end_date, weight_percent
                    FROM academic_terms
                    WHERE academic_year_id = CAST(:yid AS uuid)
                    ORDER BY start_date ASC
                    """
                ),
                {"yid": str(academic_year_id)},
            )
        ).mappings().all()
    else:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, academic_year_id::text AS academic_year_id,
                           name_en, name_ar, start_date, end_date, weight_percent
                    FROM academic_terms
                    ORDER BY start_date DESC
                    """
                )
            )
        ).mappings().all()
    return [dict(r) for r in rows]


@academics_router.post("/terms", status_code=status.HTTP_201_CREATED)
async def create_academic_term(
    payload: AcademicTermCreate,
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.end_date < payload.start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Term end_date cannot precede start_date.",
        )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO academic_terms (academic_year_id, name_en, name_ar, start_date, end_date, weight_percent)
                VALUES (CAST(:yid AS uuid), :name_en, :name_ar, :start_date, :end_date, :weight_percent)
                RETURNING id::text AS id, academic_year_id::text AS academic_year_id,
                          name_en, name_ar, start_date, end_date, weight_percent
                """
            ),
            {
                "yid": str(payload.academic_year_id),
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "start_date": payload.start_date,
                "end_date": payload.end_date,
                "weight_percent": payload.weight_percent,
            },
        )
    ).mappings().one()
    return dict(row)


@academics_router.get("/programs")
async def list_programs_or_grades(
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("academics.structure.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if campus_id:
        assert_campus_access(current_user, str(campus_id))
        where.append("campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)
    elif not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("campus_id = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, campus_id::text AS campus_id, level_type, stage_code,
                       code, name_en, name_ar, required_credit_hours, sequence_order
                FROM programs_or_grades
                WHERE {" AND ".join(where)}
                ORDER BY sequence_order ASC, code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@academics_router.get("/grades-matrix")
async def get_canonical_35_grades_matrix(
    stage_code: str | None = Query(default=None),
    gender_scope: str | None = Query(default=None),
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.read")),
) -> dict[str, Any]:
    """Returns the canonical 23-grade / 35-separated-section education matrix (Pre-0 to Postgrad)."""
    norm_stage = validate_stage_code(stage_code) if stage_code else None
    norm_gender = gender_scope.strip().upper() if gender_scope else None
    items = [
        {
            "sequence_order": e.sequence_order,
            "stage_code": e.stage_code,
            "level_type": e.level_type,
            "grade_code": e.grade_code,
            "grade_name_en": e.grade_name_en,
            "grade_name_ar": e.grade_name_ar,
            "section_code": e.section_code,
            "section_name_en": e.section_name_en,
            "section_name_ar": e.section_name_ar,
            "gender_scope": e.gender_scope,
            "default_capacity": e.default_capacity,
        }
        for e in SEPARATED_35_GRADE_MATRIX
        if (norm_stage is None or e.stage_code == norm_stage)
        and (norm_gender is None or e.gender_scope == norm_gender)
    ]
    return {
        "total_entries": len(items),
        "distinct_grades": len({i["grade_code"] for i in items}),
        "items": items,
    }


@academics_router.post("/programs", status_code=status.HTTP_201_CREATED)
async def create_program_or_grade(
    payload: ProgramGradeCreate,
    current_user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, str(payload.campus_id))
    normalized_stage = validate_stage_code(
        payload.stage_code, level_type=payload.level_type
    )
    row = (
        await db.execute(
            text(
                """
                INSERT INTO programs_or_grades (
                    campus_id, level_type, stage_code, code, name_en, name_ar,
                    required_credit_hours, sequence_order
                )
                VALUES (
                    CAST(:cid AS uuid), :level_type, :stage_code, :code, :name_en, :name_ar,
                    :required_credit_hours, :sequence_order
                )
                RETURNING id::text AS id, campus_id::text AS campus_id, level_type, stage_code,
                          code, name_en, name_ar, required_credit_hours, sequence_order
                """
            ),
            {
                "cid": str(payload.campus_id),
                "level_type": payload.level_type,
                "stage_code": normalized_stage,
                "code": payload.code.strip().upper(),
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "required_credit_hours": payload.required_credit_hours,
                "sequence_order": payload.sequence_order,
            },
        )
    ).mappings().one()
    return dict(row)


@academics_router.get("/sections")
async def list_sections(
    program_grade_id: UUID | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("academics.structure.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["1=1"]
    params: dict[str, Any] = {}
    if program_grade_id:
        where.append("s.program_grade_id = CAST(:pgid AS uuid)")
        params["pgid"] = str(program_grade_id)
    if academic_year_id:
        where.append("s.academic_year_id = CAST(:yid AS uuid)")
        params["yid"] = str(academic_year_id)
    if not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("pg.campus_id = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS id, s.program_grade_id::text AS program_grade_id,
                       s.academic_year_id::text AS academic_year_id,
                       pg.campus_id::text AS campus_id, pg.name_en AS program_name_en,
                       s.name_en, s.name_ar, s.capacity,
                       s.homeroom_teacher_id::text AS homeroom_teacher_id
                FROM sections s
                JOIN programs_or_grades pg ON pg.id = s.program_grade_id
                WHERE {" AND ".join(where)}
                ORDER BY pg.sequence_order ASC, s.name_en ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@academics_router.post("/sections", status_code=status.HTTP_201_CREATED)
async def create_section(
    payload: SectionCreate,
    current_user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    pg_campus = (
        await db.execute(
            text("SELECT campus_id::text FROM programs_or_grades WHERE id = CAST(:pgid AS uuid)"),
            {"pgid": str(payload.program_grade_id)},
        )
    ).scalar_one_or_none()
    if not pg_campus:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Program/grade not found.")
    assert_campus_access(current_user, pg_campus)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO sections (program_grade_id, academic_year_id, name_en, name_ar, capacity, homeroom_teacher_id)
                VALUES (CAST(:pgid AS uuid), CAST(:yid AS uuid), :name_en, :name_ar, :capacity, CAST(:tid AS uuid))
                RETURNING id::text AS id, program_grade_id::text AS program_grade_id,
                          academic_year_id::text AS academic_year_id, name_en, name_ar, capacity,
                          homeroom_teacher_id::text AS homeroom_teacher_id
                """
            ),
            {
                "pgid": str(payload.program_grade_id),
                "yid": str(payload.academic_year_id),
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "capacity": payload.capacity,
                "tid": str(payload.homeroom_teacher_id) if payload.homeroom_teacher_id else None,
            },
        )
    ).mappings().one()
    return dict(row)


@academics_router.get("/subjects")
async def list_subjects_courses(
    program_grade_id: UUID | None = Query(default=None),
    is_elective: bool | None = Query(default=None),
    search: str | None = Query(default=None),
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if program_grade_id:
        conds.append("sc.program_grade_id = CAST(:pgid AS uuid)")
        params["pgid"] = str(program_grade_id)
    if is_elective is not None:
        conds.append("sc.is_elective = :is_el")
        params["is_el"] = is_elective
    if search and search.strip():
        conds.append("(sc.code ILIKE :q OR sc.name_en ILIKE :q OR sc.name_ar ILIKE :q)")
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT sc.id::text AS id, sc.program_grade_id::text AS program_grade_id,
                       pg.code AS grade_code, pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       sc.code, sc.name_en, sc.name_ar,
                       sc.description_en, sc.description_ar,
                       sc.credit_hours::float AS credit_hours,
                       sc.weekly_periods,
                       sc.pass_mark::float AS pass_mark,
                       sc.max_mark::float AS max_mark,
                       sc.grading_weights_json,
                       sc.syllabus_doc_id::text AS syllabus_doc_id,
                       sc.color_hex,
                       sc.prerequisite_course_id::text AS prerequisite_course_id,
                       sc.is_elective
                FROM subjects_courses sc
                LEFT JOIN programs_or_grades pg ON pg.id = sc.program_grade_id
                WHERE {' AND '.join(conds)}
                ORDER BY sc.code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    if not rows:
        return []

    subject_ids = [r["id"] for r in rows]
    assign_rows = (
        await db.execute(
            text(
                """
                SELECT sta.id::text AS id, sta.subject_id::text AS subject_id,
                       sta.teacher_id::text AS teacher_id,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       sta.program_grade_id::text AS program_grade_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       sta.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       sta.is_primary, sta.weekly_periods
                FROM subject_teacher_assignments sta
                JOIN users u ON u.id = sta.teacher_id
                LEFT JOIN programs_or_grades pg ON pg.id = sta.program_grade_id
                LEFT JOIN sections sec ON sec.id = sta.section_id
                WHERE sta.subject_id = ANY(CAST(:sids AS uuid[]))
                ORDER BY sta.is_primary DESC, u.full_name_en ASC
                """
            ),
            {"sids": subject_ids},
        )
    ).mappings().all()

    res_rows = (
        await db.execute(
            text(
                """
                SELECT sr.id::text AS id, sr.subject_id::text AS subject_id,
                       sr.resource_type, sr.title_en, sr.title_ar,
                       sr.original_filename, sr.storage_path, sr.mime_type,
                       sr.size_bytes, sr.page_count, sr.is_downloadable, sr.visibility,
                       sr.created_at
                FROM subject_resources sr
                WHERE sr.subject_id = ANY(CAST(:sids AS uuid[]))
                ORDER BY sr.created_at DESC
                """
            ),
            {"sids": subject_ids},
        )
    ).mappings().all()

    assign_by_sub: dict[str, list[dict[str, Any]]] = {}
    for a in assign_rows:
        assign_by_sub.setdefault(a["subject_id"], []).append(dict(a))

    res_by_sub: dict[str, list[dict[str, Any]]] = {}
    for r in res_rows:
        res_by_sub.setdefault(r["subject_id"], []).append(
            {
                **dict(r),
                "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"]),
                "stream_url": f"/api/v1/academics/subjects/resources/{r['id']}/stream",
            }
        )

    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        weights = item.get("grading_weights_json")
        if isinstance(weights, str):
            try:
                weights = json.loads(weights)
            except Exception:
                weights = dict(DEFAULT_GRADING_WEIGHTS)
        item["grading_weights_json"] = weights if isinstance(weights, dict) else dict(DEFAULT_GRADING_WEIGHTS)
        item["assigned_teachers"] = assign_by_sub.get(item["id"], [])
        item["resources"] = res_by_sub.get(item["id"], [])
        item["resources_count"] = len(item["resources"])
        out.append(item)
    return out


@academics_router.post("/subjects", status_code=status.HTTP_201_CREATED)
async def create_subject_course(
    payload: SubjectCourseCreate,
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.pass_mark > payload.max_mark:
        raise HTTPException(status_code=400, detail="pass_mark cannot exceed max_mark.")
    weights = _validate_grading_weights(payload.grading_weights_json)
    color = _sanitize_hex_color(payload.color_hex, "#4F46E5")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO subjects_courses (
                    program_grade_id, code, name_en, name_ar,
                    description_en, description_ar,
                    credit_hours, weekly_periods, pass_mark, max_mark,
                    grading_weights_json, syllabus_doc_id, color_hex,
                    prerequisite_course_id, is_elective
                )
                VALUES (
                    CAST(:pgid AS uuid), :code, :name_en, :name_ar,
                    :desc_en, :desc_ar,
                    :credit_hours, :weekly_periods, :pass_mark, :max_mark,
                    CAST(:weights AS jsonb), CAST(:syllabus_doc_id AS uuid), :color_hex,
                    CAST(:prereq AS uuid), :is_elective
                )
                RETURNING id::text AS id, program_grade_id::text AS program_grade_id,
                          code, name_en, name_ar, description_en, description_ar,
                          credit_hours::float AS credit_hours, weekly_periods,
                          pass_mark::float AS pass_mark, max_mark::float AS max_mark,
                          grading_weights_json, syllabus_doc_id::text AS syllabus_doc_id,
                          color_hex, prerequisite_course_id::text AS prerequisite_course_id, is_elective
                """
            ),
            {
                "pgid": str(payload.program_grade_id) if payload.program_grade_id else None,
                "code": payload.code.strip().upper(),
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "desc_en": payload.description_en,
                "desc_ar": payload.description_ar,
                "credit_hours": payload.credit_hours,
                "weekly_periods": payload.weekly_periods,
                "pass_mark": payload.pass_mark,
                "max_mark": payload.max_mark,
                "weights": json.dumps(weights),
                "syllabus_doc_id": str(payload.syllabus_doc_id) if payload.syllabus_doc_id else None,
                "color_hex": color,
                "prereq": str(payload.prerequisite_course_id) if payload.prerequisite_course_id else None,
                "is_elective": payload.is_elective,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "assigned_teachers": [], "resources": [], "resources_count": 0}


@academics_router.get("/subjects/resources/{resource_id}/stream")
async def stream_subject_resource(
    resource_id: UUID,
    download: bool = Query(default=False),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Authenticated inline preview/stream for Subject syllabus, textbook, or worksheet files."""
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id,
                       original_filename, storage_path, mime_type,
                       is_downloadable, visibility, sha256_hash, page_count
                FROM subject_resources
                WHERE id = CAST(:rid AS uuid)
                LIMIT 1
                """
            ),
            {"rid": str(resource_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Subject resource not found.")

    if row["campus_id"]:
        assert_campus_access(user, row["campus_id"])

    roles = {r.strip().upper() for r in (user.roles or [])}
    is_family = bool(roles) and roles.issubset({"PARENT", "GUARDIAN", "STUDENT"})
    is_teacher = bool(roles) and roles.issubset({"TEACHER", "INSTRUCTOR", "FACULTY"})
    vis = str(row["visibility"] or "STUDENT_PARENT").upper()
    if is_family and vis != "STUDENT_PARENT":
        raise HTTPException(status_code=403, detail="Not authorized to access this subject resource.")
    if is_teacher and vis == "ADMIN_ONLY":
        raise HTTPException(status_code=403, detail="Resource is restricted to administration.")
    if download and not bool(row["is_downloadable"]) and is_family:
        raise HTTPException(status_code=403, detail="Download disabled for this resource.")

    try:
        disk_path = resolve_confined_curricula_file(tenant.slug, row["storage_path"])
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not disk_path.is_file():
        raise HTTPException(status_code=404, detail="Stored subject resource file missing.")

    raw_bytes = disk_path.read_bytes()
    disp = "attachment" if download else "inline"
    safe_name = sanitize_display_filename(row["original_filename"] or disk_path.name)
    headers = {
        "Content-Disposition": f'{disp}; filename="{safe_name}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=300",
        "X-Content-SHA256": str(row["sha256_hash"]),
        "X-Resource-Downloadable": "true" if row["is_downloadable"] else "false",
    }
    if row.get("page_count") is not None:
        headers["X-Document-Page-Count"] = str(row["page_count"])
    return Response(content=raw_bytes, media_type=row["mime_type"], headers=headers)


@academics_router.delete("/subjects/resources/{resource_id}")
async def delete_subject_resource(
    resource_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    row = (
        await db.execute(
            text(
                "DELETE FROM subject_resources WHERE id = CAST(:rid AS uuid) "
                "RETURNING id::text AS id, storage_path"
            ),
            {"rid": str(resource_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Subject resource not found.")
    await db.commit()
    try:
        disk_path = resolve_confined_curricula_file(tenant.slug, row["storage_path"])
        disk_path.unlink(missing_ok=True)
    except Exception:
        pass
    return {"status": "deleted", "resource_id": str(resource_id)}


@academics_router.get("/subjects/{subject_id}/resources")
async def list_subject_resources(
    subject_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, subject_id::text AS subject_id,
                       resource_type, title_en, title_ar, original_filename,
                       storage_path, mime_type, size_bytes, sha256_hash,
                       page_count, is_downloadable, visibility, created_at
                FROM subject_resources
                WHERE subject_id = CAST(:sid AS uuid)
                ORDER BY created_at DESC
                """
            ),
            {"sid": str(subject_id)},
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"]),
            "stream_url": f"/api/v1/academics/subjects/resources/{r['id']}/stream",
        }
        for r in rows
    ]


@academics_router.post("/subjects/{subject_id}/resources/upload", status_code=status.HTTP_201_CREATED)
async def upload_subject_resources(
    subject_id: UUID,
    files: list[UploadFile] = File(...),
    resource_type: str = Form(default="SYLLABUS"),
    title_en: str | None = Form(default=None),
    title_ar: str | None = Form(default=None),
    is_downloadable: bool = Form(default=True),
    visibility: str = Form(default="STUDENT_PARENT"),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required.")
    if len(files) > MAX_CURRICULUM_UPLOAD_FILES:
        raise HTTPException(status_code=400, detail=f"Max {MAX_CURRICULUM_UPLOAD_FILES} files per upload.")

    rtype = resource_type.strip().upper()
    if rtype not in VALID_SUBJECT_RESOURCE_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid subject resource_type '{rtype}'.")
    vis = visibility.strip().upper()
    if vis not in {"ADMIN_ONLY", "TEACHER_ONLY", "STUDENT_PARENT"}:
        raise HTTPException(status_code=400, detail=f"Invalid visibility '{vis}'.")

    subj_exists = (
        await db.execute(
            text("SELECT id::text FROM subjects_courses WHERE id = CAST(:sid AS uuid)"),
            {"sid": str(subject_id)},
        )
    ).scalar_one_or_none()
    if not subj_exists:
        raise HTTPException(status_code=404, detail="Subject not found.")

    try:
        disk_dir, url_prefix = resolve_confined_curricula_dir(tenant.slug, "subjects", str(subject_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    disk_dir.mkdir(parents=True, exist_ok=True)

    uploaded: list[dict[str, Any]] = []
    written: list[Path] = []
    try:
        for idx, up in enumerate(files, start=1):
            raw = await up.read()
            try:
                disp_name, disk_name, mime_type, sha256_hex, page_count = validate_curriculum_file_bytes(
                    up.filename or f"subject_doc_{idx}.pdf",
                    raw,
                    up.content_type,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            dest = (disk_dir / disk_name).resolve()
            if not dest.is_relative_to(disk_dir):
                raise HTTPException(status_code=400, detail="Destination escaped tenant curricula dir.")
            dest.write_bytes(raw)
            written.append(dest)

            storage_path = f"{url_prefix}/{disk_name}"
            stem = Path(disp_name).stem.replace("_", " ").replace("-", " ").strip() or disp_name
            eff_en = (title_en.strip() if title_en and len(files) == 1 else stem)[:250]
            eff_ar = (title_ar.strip() if title_ar and len(files) == 1 else eff_en)[:250]
            rid = str(uuid.uuid4())

            await db.execute(
                text(
                    """
                    INSERT INTO subject_resources (
                        id, campus_id, subject_id, resource_type,
                        title_en, title_ar, original_filename, storage_path,
                        mime_type, size_bytes, sha256_hash, page_count,
                        is_downloadable, visibility, uploaded_by
                    )
                    VALUES (
                        CAST(:id AS uuid), CAST(:campus_id AS uuid), CAST(:sid AS uuid), :rtype,
                        :t_en, :t_ar, :orig, :spath,
                        :mime, :sz, :sha, :pages,
                        :dl, :vis, CAST(:uid AS uuid)
                    )
                    """
                ),
                {
                    "id": rid,
                    "campus_id": user.campus_ids[0] if user.campus_ids else None,
                    "sid": str(subject_id),
                    "rtype": rtype,
                    "t_en": eff_en,
                    "t_ar": eff_ar,
                    "orig": disp_name,
                    "spath": storage_path,
                    "mime": mime_type,
                    "sz": len(raw),
                    "sha": sha256_hex,
                    "pages": page_count,
                    "dl": is_downloadable,
                    "vis": vis,
                    "uid": user.user_id,
                },
            )
            uploaded.append(
                {
                    "id": rid,
                    "subject_id": str(subject_id),
                    "resource_type": rtype,
                    "title_en": eff_en,
                    "title_ar": eff_ar,
                    "original_filename": disp_name,
                    "storage_path": storage_path,
                    "mime_type": mime_type,
                    "size_bytes": len(raw),
                    "sha256_hash": sha256_hex,
                    "page_count": page_count,
                    "is_downloadable": is_downloadable,
                    "visibility": vis,
                    "stream_url": f"/api/v1/academics/subjects/resources/{rid}/stream",
                }
            )
        await db.commit()
    except Exception:
        await db.rollback()
        for p in written:
            p.unlink(missing_ok=True)
        raise

    return {"uploaded_count": len(uploaded), "resources": uploaded}


@academics_router.get("/subjects/{subject_id}/teachers")
async def list_subject_teacher_assignments(
    subject_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT sta.id::text AS id, sta.subject_id::text AS subject_id,
                       sta.teacher_id::text AS teacher_id,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       sta.program_grade_id::text AS program_grade_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       sta.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       sta.academic_year_id::text AS academic_year_id,
                       sta.is_primary, sta.weekly_periods
                FROM subject_teacher_assignments sta
                JOIN users u ON u.id = sta.teacher_id
                LEFT JOIN programs_or_grades pg ON pg.id = sta.program_grade_id
                LEFT JOIN sections sec ON sec.id = sta.section_id
                WHERE sta.subject_id = CAST(:sid AS uuid)
                ORDER BY sta.is_primary DESC, u.full_name_en ASC
                """
            ),
            {"sid": str(subject_id)},
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@academics_router.post("/subjects/{subject_id}/teachers", status_code=status.HTTP_201_CREATED)
async def assign_teacher_to_subject(
    subject_id: UUID,
    payload: SubjectTeacherAssignmentCreate,
    current_user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.campus_id:
        assert_campus_access(current_user, str(payload.campus_id))
    eff_year = str(payload.academic_year_id) if payload.academic_year_id else (
        await db.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1"))
    ).scalar_one_or_none()

    aid = str(uuid.uuid4())
    row = (
        await db.execute(
            text(
                """
                INSERT INTO subject_teacher_assignments (
                    id, campus_id, academic_year_id, subject_id, teacher_id,
                    program_grade_id, section_id, is_primary, weekly_periods
                )
                VALUES (
                    CAST(:id AS uuid), CAST(:campus_id AS uuid), CAST(:ay_id AS uuid),
                    CAST(:sid AS uuid), CAST(:tid AS uuid),
                    CAST(:pgid AS uuid), CAST(:sec_id AS uuid),
                    :is_primary, :weekly_periods
                )
                RETURNING id::text AS id, subject_id::text AS subject_id,
                          teacher_id::text AS teacher_id,
                          program_grade_id::text AS program_grade_id,
                          section_id::text AS section_id,
                          academic_year_id::text AS academic_year_id,
                          is_primary, weekly_periods
                """
            ),
            {
                "id": aid,
                "campus_id": str(payload.campus_id) if payload.campus_id else (current_user.campus_ids[0] if current_user.campus_ids else None),
                "ay_id": eff_year,
                "sid": str(subject_id),
                "tid": str(payload.teacher_id),
                "pgid": str(payload.program_grade_id) if payload.program_grade_id else None,
                "sec_id": str(payload.section_id) if payload.section_id else None,
                "is_primary": payload.is_primary,
                "weekly_periods": payload.weekly_periods,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@academics_router.delete("/subjects/{subject_id}/teachers/{assignment_id}")
async def remove_teacher_from_subject(
    subject_id: UUID,
    assignment_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text(
            "DELETE FROM subject_teacher_assignments "
            "WHERE id = CAST(:aid AS uuid) AND subject_id = CAST(:sid AS uuid) RETURNING id::text"
        ),
        {"aid": str(assignment_id), "sid": str(subject_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Teacher assignment not found.")
    await db.commit()
    return {"status": "deleted", "assignment_id": str(assignment_id)}


# ------------------------------------------------------------------
# 2. Interactive Timetable & Conflict Engine (Teacher / Room / Section)
# ------------------------------------------------------------------
async def _detect_timetable_conflicts(
    db: AsyncSession,
    *,
    campus_id: str,
    academic_year_id: str,
    section_id: str,
    teacher_id: str | None,
    substitute_teacher_id: str | None,
    day_of_week: int,
    start_time: time,
    end_time: time,
    room_code: str | None,
    effective_from: date | None = None,
    effective_to: date | None = None,
    exclude_slot_id: str | None = None,
) -> list[dict[str, Any]]:
    """Checks for overlapping Teacher (primary/substitute), Section, and Room bookings."""
    norm_room = room_code.strip().upper() if room_code and room_code.strip() else None
    teacher_ids = [t for t in {teacher_id, substitute_teacher_id} if t]

    conds = [
        "ts.academic_year_id = CAST(:yid AS uuid)",
        "ts.day_of_week = :dow",
        "ts.start_time < :end_t",
        "ts.end_time > :start_t",
        "COALESCE(ts.effective_from, DATE '1900-01-01') <= COALESCE(CAST(:eff_to AS date), DATE '9999-12-31')",
        "COALESCE(CAST(:eff_from AS date), DATE '1900-01-01') <= COALESCE(ts.effective_to, DATE '9999-12-31')",
    ]
    params: dict[str, Any] = {
        "yid": academic_year_id,
        "dow": day_of_week,
        "start_t": start_time,
        "end_t": end_time,
        "eff_from": effective_from,
        "eff_to": effective_to,
        "section_id": section_id,
        "campus_id": campus_id,
        "room_code": norm_room,
    }
    if exclude_slot_id:
        conds.append("ts.id <> CAST(:excl_id AS uuid)")
        params["excl_id"] = exclude_slot_id

    entity_checks = ["ts.section_id = CAST(:section_id AS uuid)"]
    if teacher_ids:
        entity_checks.append(
            "ts.teacher_id = ANY(CAST(:teacher_ids AS uuid[])) OR ts.substitute_teacher_id = ANY(CAST(:teacher_ids AS uuid[]))"
        )
        params["teacher_ids"] = teacher_ids
    if norm_room:
        entity_checks.append(
            "(ts.campus_id = CAST(:campus_id AS uuid) AND UPPER(TRIM(COALESCE(ts.room_code, ''))) = :room_code)"
        )
    conds.append(f"({' OR '.join(entity_checks)})")

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ts.id::text AS id, ts.section_id::text AS section_id,
                       ts.teacher_id::text AS teacher_id,
                       ts.substitute_teacher_id::text AS substitute_teacher_id,
                       ts.room_code, ts.room_name, ts.slot_type,
                       ts.day_of_week, ts.start_time::text AS start_time, ts.end_time::text AS end_time,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       sub_u.full_name_en AS substitute_name_en, sub_u.full_name_ar AS substitute_name_ar,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar
                FROM timetable_slots ts
                LEFT JOIN users u ON u.id = ts.teacher_id
                LEFT JOIN users sub_u ON sub_u.id = ts.substitute_teacher_id
                JOIN sections sec ON sec.id = ts.section_id
                LEFT JOIN subjects_courses sc ON sc.id = ts.subject_id
                WHERE {' AND '.join(conds)}
                """
            ),
            params,
        )
    ).mappings().all()

    conflicts: list[dict[str, Any]] = []
    for c in rows:
        st_str = str(c["start_time"])[:5]
        et_str = str(c["end_time"])[:5]
        if teacher_ids and (c["teacher_id"] in teacher_ids or c["substitute_teacher_id"] in teacher_ids):
            t_en = c["teacher_name_en"] or c["substitute_name_en"] or "Teacher"
            t_ar = c["teacher_name_ar"] or c["substitute_name_ar"] or "المعلم"
            conflicts.append(
                {
                    "type": "TEACHER_CONFLICT",
                    "code": "TEACHER_CONFLICT",
                    "slot_id": c["id"],
                    "day_of_week": c["day_of_week"],
                    "start_time": st_str,
                    "end_time": et_str,
                    "conflicting_entity": t_en,
                    "message": f"Teacher {t_en} is already booked ({st_str}–{et_str}) in {c['section_name_en']}.",
                    "message_ar": f"المعلم {t_ar} لديه حصة متعارضة ({st_str}–{et_str}) في شعبة {c['section_name_ar']}.",
                }
            )
        if c["section_id"] == section_id:
            conflicts.append(
                {
                    "type": "SECTION_CONFLICT",
                    "code": "SECTION_CONFLICT",
                    "slot_id": c["id"],
                    "day_of_week": c["day_of_week"],
                    "start_time": st_str,
                    "end_time": et_str,
                    "conflicting_entity": c["section_name_en"],
                    "message": f"Section {c['section_name_en']} already has a slot ({st_str}–{et_str}).",
                    "message_ar": f"الشعبة {c['section_name_ar']} لديها حصة متعارضة ({st_str}–{et_str}).",
                }
            )
        if norm_room and c["room_code"] and c["room_code"].strip().upper() == norm_room:
            conflicts.append(
                {
                    "type": "ROOM_CONFLICT",
                    "code": "ROOM_CONFLICT",
                    "slot_id": c["id"],
                    "day_of_week": c["day_of_week"],
                    "start_time": st_str,
                    "end_time": et_str,
                    "conflicting_entity": norm_room,
                    "message": f"Room {norm_room} is already booked ({st_str}–{et_str}) by {c['section_name_en']}.",
                    "message_ar": f"القاعة {norm_room} محجوزة مسبقاً ({st_str}–{et_str}) لشعبة {c['section_name_ar']}.",
                }
            )
    return conflicts


@academics_router.post("/timetable/check-conflicts")
async def check_timetable_conflicts(
    payload: TimetableConflictCheckRequest,
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Real-time non-mutating conflict check for the Timetable Studio drawer."""
    assert_campus_access(current_user, str(payload.campus_id))
    if payload.end_time <= payload.start_time:
        return {"has_conflicts": True, "conflicts": [{"type": "INVALID_TIME", "code": "INVALID_TIME", "message": "end_time must be after start_time."}]}
    conflicts = await _detect_timetable_conflicts(
        db,
        campus_id=str(payload.campus_id),
        academic_year_id=str(payload.academic_year_id),
        section_id=str(payload.section_id),
        teacher_id=str(payload.teacher_id) if payload.teacher_id else None,
        substitute_teacher_id=str(payload.substitute_teacher_id) if payload.substitute_teacher_id else None,
        day_of_week=payload.day_of_week,
        start_time=payload.start_time,
        end_time=payload.end_time,
        room_code=payload.room_code,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        exclude_slot_id=str(payload.exclude_slot_id) if payload.exclude_slot_id else None,
    )
    return {"has_conflicts": len(conflicts) > 0, "conflicts": conflicts}


@academics_router.post("/timetable/slots", status_code=status.HTTP_201_CREATED)
async def create_timetable_slot(
    payload: TimetableSlotCreate,
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Creates a timetable slot after checking for Teacher, Room, and Section time/date overlaps."""
    assert_campus_access(current_user, str(payload.campus_id))

    if payload.end_time <= payload.start_time:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_time must be strictly after start_time.",
        )
    if payload.effective_from and payload.effective_to and payload.effective_to < payload.effective_from:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="effective_to must be on or after effective_from.",
        )
    if payload.slot_type != "BREAK" and (not payload.subject_id or not payload.teacher_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="subject_id and teacher_id are required for non-BREAK slots.",
        )

    room_code = payload.room_code.strip().upper() if payload.room_code and payload.room_code.strip() else None
    room_name = payload.room_name.strip() if payload.room_name and payload.room_name.strip() else room_code

    conflicts = await _detect_timetable_conflicts(
        db,
        campus_id=str(payload.campus_id),
        academic_year_id=str(payload.academic_year_id),
        section_id=str(payload.section_id),
        teacher_id=str(payload.teacher_id) if payload.teacher_id else None,
        substitute_teacher_id=str(payload.substitute_teacher_id) if payload.substitute_teacher_id else None,
        day_of_week=payload.day_of_week,
        start_time=payload.start_time,
        end_time=payload.end_time,
        room_code=room_code,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
    )
    if conflicts:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Timetable conflict detected.", "conflicts": conflicts},
        )

    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO timetable_slots (
                    campus_id, academic_year_id, section_id, subject_id,
                    teacher_id, substitute_teacher_id, day_of_week, start_time, end_time,
                    room_code, room_name, slot_type, effective_from, effective_to, notes
                )
                VALUES (
                    CAST(:campus_id AS uuid), CAST(:yid AS uuid), CAST(:section_id AS uuid),
                    CAST(:subject_id AS uuid), CAST(:teacher_id AS uuid), CAST(:sub_tid AS uuid),
                    :dow, :start_t, :end_t, :room_code, :room_name, :slot_type,
                    :eff_from, :eff_to, :notes
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          academic_year_id::text AS academic_year_id,
                          section_id::text AS section_id, subject_id::text AS subject_id,
                          teacher_id::text AS teacher_id,
                          substitute_teacher_id::text AS substitute_teacher_id,
                          day_of_week, start_time::text AS start_time, end_time::text AS end_time,
                          room_code, room_name, slot_type,
                          effective_from::text AS effective_from,
                          effective_to::text AS effective_to, notes
                """
            ),
            {
                "campus_id": str(payload.campus_id),
                "yid": str(payload.academic_year_id),
                "section_id": str(payload.section_id),
                "subject_id": str(payload.subject_id) if payload.subject_id else None,
                "teacher_id": str(payload.teacher_id) if payload.teacher_id else None,
                "sub_tid": str(payload.substitute_teacher_id) if payload.substitute_teacher_id else None,
                "dow": payload.day_of_week,
                "start_t": payload.start_time,
                "end_t": payload.end_time,
                "room_code": room_code,
                "room_name": room_name,
                "slot_type": payload.slot_type,
                "eff_from": payload.effective_from,
                "eff_to": payload.effective_to,
                "notes": payload.notes,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(inserted)


@academics_router.post("/timetable/slots/{slot_id}/substitute")
async def assign_timetable_substitute(
    slot_id: UUID,
    payload: SubstituteAssignRequest,
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id,
                       academic_year_id::text AS academic_year_id,
                       section_id::text AS section_id, teacher_id::text AS teacher_id,
                       day_of_week, start_time, end_time, room_code,
                       effective_from, effective_to
                FROM timetable_slots
                WHERE id = CAST(:sid AS uuid)
                """
            ),
            {"sid": str(slot_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Timetable slot not found.")
    assert_campus_access(current_user, existing["campus_id"])

    if payload.substitute_teacher_id:
        conflicts = await _detect_timetable_conflicts(
            db,
            campus_id=existing["campus_id"],
            academic_year_id=existing["academic_year_id"],
            section_id=existing["section_id"],
            teacher_id=None,
            substitute_teacher_id=str(payload.substitute_teacher_id),
            day_of_week=int(existing["day_of_week"]),
            start_time=existing["start_time"],
            end_time=existing["end_time"],
            room_code=None,
            effective_from=existing["effective_from"],
            effective_to=existing["effective_to"],
            exclude_slot_id=str(slot_id),
        )
        t_conflicts = [c for c in conflicts if c["type"] == "TEACHER_CONFLICT"]
        if t_conflicts:
            raise HTTPException(
                status_code=409,
                detail={"message": "Substitute teacher has a conflicting slot.", "conflicts": t_conflicts},
            )

    row = (
        await db.execute(
            text(
                """
                UPDATE timetable_slots
                SET substitute_teacher_id = CAST(:sub_tid AS uuid),
                    notes = COALESCE(:notes, notes),
                    updated_at = NOW()
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, substitute_teacher_id::text AS substitute_teacher_id, notes
                """
            ),
            {
                "sub_tid": str(payload.substitute_teacher_id) if payload.substitute_teacher_id else None,
                "notes": payload.notes,
                "sid": str(slot_id),
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@academics_router.post("/timetable/bulk-copy")
async def bulk_copy_timetable(
    payload: TimetableBulkCopyRequest,
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Bulk-copies timetable slots from a source section/date-window to one or more target sections."""
    eff_year_id = str(payload.academic_year_id) if payload.academic_year_id else (
        await db.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1"))
    ).scalar_one_or_none()
    if not eff_year_id:
        raise HTTPException(status_code=400, detail="No academic year found.")

    src_conds = ["academic_year_id = CAST(:yid AS uuid)", "section_id = CAST(:src_sec AS uuid)"]
    src_params: dict[str, Any] = {"yid": eff_year_id, "src_sec": str(payload.source_section_id)}
    if payload.source_effective_from:
        src_conds.append("effective_from = :src_from")
        src_params["src_from"] = payload.source_effective_from
    if payload.source_effective_to:
        src_conds.append("effective_to = :src_to")
        src_params["src_to"] = payload.source_effective_to

    src_slots = (
        await db.execute(
            text(
                f"""
                SELECT campus_id::text AS campus_id, subject_id::text AS subject_id,
                       teacher_id::text AS teacher_id, day_of_week, start_time, end_time,
                       room_code, room_name, slot_type, notes
                FROM timetable_slots
                WHERE {' AND '.join(src_conds)}
                ORDER BY day_of_week ASC, start_time ASC
                """
            ),
            src_params,
        )
    ).mappings().all()

    if not src_slots:
        raise HTTPException(status_code=404, detail="No source timetable slots found to copy.")

    created_ids: list[str] = []
    skipped_conflicts: list[dict[str, Any]] = []

    for target_sec in payload.target_section_ids:
        target_sec_str = str(target_sec)
        sec_info = (
            await db.execute(
                text(
                    """
                    SELECT pg.campus_id::text AS campus_id
                    FROM sections s
                    JOIN programs_or_grades pg ON pg.id = s.program_grade_id
                    WHERE s.id = CAST(:sid AS uuid)
                    """
                ),
                {"sid": target_sec_str},
            )
        ).mappings().first()
        if not sec_info:
            raise HTTPException(status_code=404, detail=f"Target section {target_sec_str} not found.")
        assert_campus_access(current_user, sec_info["campus_id"])

        for sl in src_slots:
            copy_room_code = None if payload.clear_room_on_copy else sl["room_code"]
            copy_room_name = None if payload.clear_room_on_copy else sl["room_name"]
            conflicts = await _detect_timetable_conflicts(
                db,
                campus_id=sec_info["campus_id"],
                academic_year_id=eff_year_id,
                section_id=target_sec_str,
                teacher_id=sl["teacher_id"],
                substitute_teacher_id=None,
                day_of_week=int(sl["day_of_week"]),
                start_time=sl["start_time"],
                end_time=sl["end_time"],
                room_code=copy_room_code,
                effective_from=payload.target_effective_from,
                effective_to=payload.target_effective_to,
            )
            if conflicts:
                if payload.skip_conflicts:
                    skipped_conflicts.append(
                        {
                            "target_section_id": target_sec_str,
                            "day_of_week": int(sl["day_of_week"]),
                            "start_time": str(sl["start_time"])[:5],
                            "conflicts": conflicts,
                        }
                    )
                    continue
                await db.rollback()
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "Bulk copy halted due to timetable conflict.",
                        "target_section_id": target_sec_str,
                        "conflicts": conflicts,
                    },
                )

            new_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO timetable_slots (
                            campus_id, academic_year_id, section_id, subject_id,
                            teacher_id, day_of_week, start_time, end_time,
                            room_code, room_name, slot_type, effective_from, effective_to, notes
                        )
                        VALUES (
                            CAST(:cid AS uuid), CAST(:yid AS uuid), CAST(:sid AS uuid),
                            CAST(:sub_id AS uuid), CAST(:tid AS uuid),
                            :dow, :st, :et, :rc, :rn, :stype, :ef, :et_d, :notes
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "cid": sec_info["campus_id"],
                        "yid": eff_year_id,
                        "sid": target_sec_str,
                        "sub_id": sl["subject_id"],
                        "tid": sl["teacher_id"],
                        "dow": sl["day_of_week"],
                        "st": sl["start_time"],
                        "et": sl["end_time"],
                        "rc": copy_room_code,
                        "rn": copy_room_name,
                        "stype": sl["slot_type"],
                        "ef": payload.target_effective_from,
                        "et_d": payload.target_effective_to,
                        "notes": sl["notes"],
                    },
                )
            ).scalar_one()
            created_ids.append(new_id)

    await db.commit()
    return {
        "copied_count": len(created_ids),
        "created_slot_ids": created_ids,
        "skipped_count": len(skipped_conflicts),
        "skipped_conflicts": skipped_conflicts,
    }


async def _fetch_timetable_slots_rich(
    db: AsyncSession,
    *,
    current_user: AuthenticatedUser,
    academic_year_id: UUID | None = None,
    section_id: UUID | None = None,
    teacher_id: UUID | None = None,
    room_code: str | None = None,
    campus_id: UUID | None = None,
    effective_date: date | None = None,
) -> tuple[str | None, list[dict[str, Any]]]:
    eff_year_id = str(academic_year_id) if academic_year_id else (
        await db.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1"))
    ).scalar_one_or_none()
    if not eff_year_id:
        return None, []
    where = ["ts.academic_year_id = CAST(:yid AS uuid)"]
    params: dict[str, Any] = {"yid": eff_year_id}

    if campus_id:
        assert_campus_access(current_user, str(campus_id))
        where.append("ts.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)
    elif not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return eff_year_id, []
        where.append("ts.campus_id = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    if section_id:
        where.append("ts.section_id = CAST(:sid AS uuid)")
        params["sid"] = str(section_id)
    if teacher_id:
        where.append("(ts.teacher_id = CAST(:tid AS uuid) OR ts.substitute_teacher_id = CAST(:tid AS uuid))")
        params["tid"] = str(teacher_id)
    if room_code and room_code.strip():
        where.append("UPPER(TRIM(COALESCE(ts.room_code, ''))) = :rc")
        params["rc"] = room_code.strip().upper()
    if effective_date:
        where.append("COALESCE(ts.effective_from, DATE '1900-01-01') <= :edate AND :edate <= COALESCE(ts.effective_to, DATE '9999-12-31')")
        params["edate"] = effective_date

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ts.id::text AS id, ts.campus_id::text AS campus_id,
                       ts.academic_year_id::text AS academic_year_id,
                       ts.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       pg.code AS grade_code, pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       ts.subject_id::text AS subject_id, sc.code AS subject_code,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex,
                       ts.teacher_id::text AS teacher_id,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       ts.substitute_teacher_id::text AS substitute_teacher_id,
                       sub_u.full_name_en AS substitute_teacher_name_en,
                       sub_u.full_name_ar AS substitute_teacher_name_ar,
                       ts.day_of_week,
                       ts.start_time::text AS start_time,
                       ts.end_time::text AS end_time,
                       ts.room_code, ts.room_name, ts.slot_type,
                       ts.effective_from::text AS effective_from,
                       ts.effective_to::text AS effective_to,
                       ts.notes
                FROM timetable_slots ts
                JOIN sections sec ON sec.id = ts.section_id
                LEFT JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                LEFT JOIN subjects_courses sc ON sc.id = ts.subject_id
                LEFT JOIN users u ON u.id = ts.teacher_id
                LEFT JOIN users sub_u ON sub_u.id = ts.substitute_teacher_id
                WHERE {" AND ".join(where)}
                ORDER BY ts.day_of_week ASC, ts.start_time ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return eff_year_id, [dict(r) for r in rows]


@academics_router.get("/timetable")
async def get_timetable(
    academic_year_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    teacher_id: UUID | None = Query(default=None),
    room_code: str | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    _, rows = await _fetch_timetable_slots_rich(
        db,
        current_user=current_user,
        academic_year_id=academic_year_id,
        section_id=section_id,
        teacher_id=teacher_id,
        room_code=room_code,
        campus_id=campus_id,
    )
    return rows


@academics_router.get("/timetable/view")
async def get_timetable_grid_view(
    mode: Literal["section", "teacher", "room"] = Query(default="section"),
    entity_id: str | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    effective_date: date | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Structured Day x Period weekly grid view switchable by Section, Teacher, or Room."""
    sec_id = UUID(entity_id) if (mode == "section" and entity_id) else None
    t_id = UUID(entity_id) if (mode == "teacher" and entity_id) else None
    r_code = entity_id if (mode == "room" and entity_id) else None

    eff_year_id, slots = await _fetch_timetable_slots_rich(
        db,
        current_user=current_user,
        academic_year_id=academic_year_id,
        section_id=sec_id,
        teacher_id=t_id,
        room_code=r_code,
        campus_id=campus_id,
        effective_date=effective_date,
    )

    # Distinct rooms across this academic year for room selector
    rooms_rows = (
        await db.execute(
            text(
                """
                SELECT DISTINCT UPPER(TRIM(room_code)) AS room_code,
                       MAX(COALESCE(room_name, room_code)) AS room_name
                FROM timetable_slots
                WHERE academic_year_id = CAST(:yid AS uuid)
                  AND room_code IS NOT NULL AND TRIM(room_code) <> ''
                GROUP BY UPPER(TRIM(room_code))
                ORDER BY room_code ASC
                """
            ),
            {"yid": eff_year_id},
        )
    ).mappings().all() if eff_year_id else []

    bands_set = sorted(
        {(str(s["start_time"])[:5], str(s["end_time"])[:5]) for s in slots},
        key=lambda x: (x[0], x[1]),
    )
    time_bands = [
        {"period_no": idx + 1, "start_time": st, "end_time": et, "key": f"{st}-{et}"}
        for idx, (st, et) in enumerate(bands_set)
    ]

    return {
        "mode": mode,
        "entity_id": entity_id,
        "academic_year_id": eff_year_id,
        "days": WEEKDAY_LABELS,
        "time_bands": time_bands,
        "slots": slots,
        "rooms": [dict(r) for r in rooms_rows],
        "summary": {
            "total_slots": len(slots),
            "lessons": sum(1 for s in slots if s.get("slot_type") == "LESSON"),
            "labs": sum(1 for s in slots if s.get("slot_type") == "LAB"),
            "activities": sum(1 for s in slots if s.get("slot_type") == "ACTIVITY"),
            "breaks": sum(1 for s in slots if s.get("slot_type") == "BREAK"),
            "substituted": sum(1 for s in slots if s.get("substitute_teacher_id")),
        },
    }


@academics_router.get("/timetable/export-pdf")
async def export_weekly_timetable_pdf(
    mode: Literal["section", "teacher", "room"] = Query(default="section"),
    entity_id: str | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Exports a Tenant-Branded Landscape Weekly Timetable Grid PDF via `pdf_engine.py`."""
    view = await get_timetable_grid_view(
        mode=mode,
        entity_id=entity_id,
        academic_year_id=academic_year_id,
        campus_id=campus_id,
        effective_date=None,
        current_user=current_user,
        db=db,
    )
    is_ar = lang == "ar"
    esc = html.escape
    slots: list[dict[str, Any]] = view["slots"]
    time_bands: list[dict[str, Any]] = view["time_bands"]

    # Determine active days (default Sun-Thu 0..4 plus any Fri/Sat slots present)
    active_days = [0, 1, 2, 3, 4]
    for extra in (5, 6):
        if any(int(s["day_of_week"]) == extra for s in slots):
            active_days.append(extra)
    day_lookup = {d["day"]: d for d in WEEKDAY_LABELS}

    # Build grid HTML
    cell_map: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for s in slots:
        key = (int(s["day_of_week"]), f"{str(s['start_time'])[:5]}-{str(s['end_time'])[:5]}")
        cell_map.setdefault(key, []).append(s)

    th_cells = f"<th>{'اليوم / الحصة' if is_ar else 'Day / Period'}</th>" + "".join(
        f"<th>P{b['period_no']}<br/><span style='font-size:7.5pt;font-weight:400;'>{esc(b['start_time'])}–{esc(b['end_time'])}</span></th>"
        for b in time_bands
    )
    tr_rows: list[str] = []
    for d_idx in active_days:
        d_lbl = esc(day_lookup[d_idx]["ar" if is_ar else "en"])
        tds = [f"<td style='font-weight:700;background:#f1f5f9;'>{d_lbl}</td>"]
        for b in time_bands:
            matches = cell_map.get((d_idx, b["key"]), [])
            if not matches:
                tds.append("<td style='color:#94a3b8;text-align:center;'>—</td>")
            else:
                chips = []
                for m in matches:
                    color = _sanitize_hex_color(m.get("subject_color_hex"), "#4F46E5")
                    if m.get("slot_type") == "BREAK":
                        title = "استراحة" if is_ar else "Break"
                        sub = ""
                    else:
                        title = str((m.get("subject_name_ar") if is_ar else m.get("subject_name_en")) or m.get("subject_code") or "—")
                        t_name = str((m.get("substitute_teacher_name_ar") or m.get("teacher_name_ar")) if is_ar else (m.get("substitute_teacher_name_en") or m.get("teacher_name_en")) or "")
                        sec_name = str((m.get("section_name_ar") if is_ar else m.get("section_name_en")) or "")
                        room_lbl = str(m.get("room_name") or m.get("room_code") or "")
                        parts = [p for p in [t_name if mode != "teacher" else sec_name, room_lbl if mode != "room" else sec_name] if p]
                        sub = " · ".join(parts)
                    chips.append(
                        f"<div style='border-inline-start:3px solid {color};padding:3px 5px;margin-bottom:2px;background:#f8fafc;border-radius:4px;'>"
                        f"<div style='font-weight:700;font-size:8.5pt;'>{esc(title)}</div>"
                        f"{f'<div style=\"font-size:7.2pt;color:#475569;\">{esc(sub)}</div>' if sub else ''}"
                        f"</div>"
                    )
                tds.append(f"<td style='vertical-align:top;'>{''.join(chips)}</td>")
        tr_rows.append(f"<tr>{''.join(tds)}</tr>")

    if time_bands:
        grid_html = (
            "<table class='data-table' style='margin-top:8px;'>"
            f"<thead><tr>{th_cells}</tr></thead>"
            f"<tbody>{''.join(tr_rows)}</tbody>"
            "</table>"
        )
    else:
        empty_msg = "لا توجد حصص مجدولة للعرض المحدد." if is_ar else "No timetable slots scheduled for the selected filter."
        grid_html = f"<div style='padding:20px;text-align:center;color:#64748b;border:1px dashed #cbd5e1;border-radius:8px;'>{empty_msg}</div>"

    # Determine human subtitle
    subtitle_en = f"View Mode: {mode.title()}"
    subtitle_ar = f"نمط العرض: {'الشعبة' if mode == 'section' else 'المعلم' if mode == 'teacher' else 'القاعة'}"
    if slots:
        first = slots[0]
        if mode == "section" and entity_id:
            subtitle_en = f"{first.get('grade_name_en') or ''} — {first.get('section_name_en') or ''}".strip(" —")
            subtitle_ar = f"{first.get('grade_name_ar') or ''} — {first.get('section_name_ar') or ''}".strip(" —")
        elif mode == "teacher" and entity_id:
            subtitle_en = str(first.get("teacher_name_en") or subtitle_en)
            subtitle_ar = str(first.get("teacher_name_ar") or subtitle_ar)
        elif mode == "room" and entity_id:
            subtitle_en = f"Room {entity_id}"
            subtitle_ar = f"القاعة {entity_id}"

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="WEEKLY_TIMETABLE",
        title_en="Official Weekly Timetable",
        title_ar="الجدول الدراسي الأسبوعي الرسمي",
        subtitle_en=subtitle_en,
        subtitle_ar=subtitle_ar,
        locale=lang,
        document_no=f"TT-{mode.upper()}",
        entity_id=entity_id if (entity_id and mode in {"section", "teacher"}) else None,
        campus_id=str(campus_id) if campus_id else (slots[0]["campus_id"] if slots else None),
        academic_year_id=view["academic_year_id"],
        section_id=entity_id if (mode == "section" and entity_id) else None,
        summary_cards=[
            {"label": "إجمالي الحصص" if is_ar else "Total Slots", "value": str(view["summary"]["total_slots"])},
            {"label": "الدروس" if is_ar else "Lessons", "value": str(view["summary"]["lessons"])},
            {"label": "المختبرات" if is_ar else "Labs", "value": str(view["summary"]["labs"])},
            {"label": "الاحتياط" if is_ar else "Substitutes", "value": str(view["summary"]["substituted"])},
        ],
        body_html=grid_html,
        landscape=True,
        show_accountant_signature=False,
        created_by=current_user.user_id,
        metadata={"mode": mode, "entity_id": entity_id},
    )

    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{rendered.filename}"',
            "X-Content-SHA256": rendered.sha256_hash,
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


# ------------------------------------------------------------------
# 3. Exams, Bulk Mark Entry & GPA / Percentage Calculation
# ------------------------------------------------------------------
@academics_router.post("/exams", status_code=status.HTTP_201_CREATED)
async def create_exam(
    payload: ExamCreate,
    current_user: AuthenticatedUser = Depends(require_permission("academics.exams.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    pg_campus = (
        await db.execute(
            text("SELECT campus_id::text FROM programs_or_grades WHERE id = CAST(:pgid AS uuid)"),
            {"pgid": str(payload.program_grade_id)},
        )
    ).scalar_one_or_none()
    if not pg_campus:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Program/grade not found.")
    assert_campus_access(current_user, pg_campus)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO exams (
                    academic_term_id, program_grade_id, subject_id,
                    title_en, title_ar, max_marks, weight_percent, exam_date
                )
                VALUES (
                    CAST(:term_id AS uuid), CAST(:pgid AS uuid), CAST(:sub_id AS uuid),
                    :title_en, :title_ar, :max_marks, :weight_percent, :exam_date
                )
                RETURNING id::text AS id, academic_term_id::text AS academic_term_id,
                          program_grade_id::text AS program_grade_id, subject_id::text AS subject_id,
                          title_en, title_ar, max_marks, weight_percent, exam_date
                """
            ),
            {
                "term_id": str(payload.academic_term_id),
                "pgid": str(payload.program_grade_id),
                "sub_id": str(payload.subject_id),
                "title_en": payload.title_en.strip(),
                "title_ar": payload.title_ar.strip(),
                "max_marks": payload.max_marks,
                "weight_percent": payload.weight_percent,
                "exam_date": payload.exam_date,
            },
        )
    ).mappings().one()
    return dict(row)


@academics_router.post("/exams/{exam_id}/marks/bulk")
async def bulk_enter_exam_marks(
    exam_id: UUID,
    payload: BulkMarksPayload,
    current_user: AuthenticatedUser = Depends(require_permission("academics.marks.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Batch upserts student exam marks, auto-computing letter grade & 4.0 GPA points."""
    exam = (
        await db.execute(
            text(
                """
                SELECT e.id::text AS id, e.max_marks, pg.campus_id::text AS campus_id
                FROM exams e
                JOIN programs_or_grades pg ON pg.id = e.program_grade_id
                WHERE e.id = CAST(:eid AS uuid)
                LIMIT 1
                """
            ),
            {"eid": str(exam_id)},
        )
    ).mappings().first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found.")

    assert_campus_access(current_user, exam["campus_id"])
    max_marks = float(exam["max_marks"])

    saved_results: list[dict[str, Any]] = []
    for entry in payload.entries:
        if entry.marks_obtained > max_marks:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"marks_obtained ({entry.marks_obtained}) exceeds exam max_marks ({max_marks}).",
            )
        pct = (entry.marks_obtained / max_marks) * 100.0 if max_marks > 0 else 0.0
        grade_letter, gpa_points = compute_grade_and_gpa(pct)

        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO exam_results (
                        exam_id, student_id, marks_obtained, grade_letter,
                        gpa_points, remarks, entered_by
                    )
                    VALUES (
                        CAST(:eid AS uuid), CAST(:sid AS uuid), :marks, :grade,
                        :gpa, :remarks, CAST(:uid AS uuid)
                    )
                    ON CONFLICT (exam_id, student_id) DO UPDATE
                    SET marks_obtained = EXCLUDED.marks_obtained,
                        grade_letter = EXCLUDED.grade_letter,
                        gpa_points = EXCLUDED.gpa_points,
                        remarks = EXCLUDED.remarks,
                        entered_by = EXCLUDED.entered_by,
                        updated_at = NOW()
                    RETURNING id::text AS id, student_id::text AS student_id,
                              marks_obtained, grade_letter, gpa_points, is_approved
                    """
                ),
                {
                    "eid": exam["id"],
                    "sid": str(entry.student_id),
                    "marks": entry.marks_obtained,
                    "grade": grade_letter,
                    "gpa": gpa_points,
                    "remarks": entry.remarks.strip() if entry.remarks else None,
                    "uid": current_user.user_id,
                },
            )
        ).mappings().one()
        saved_results.append(dict(row))

    return {"exam_id": exam["id"], "saved_count": len(saved_results), "results": saved_results}


async def _compute_student_term_report_data(
    db: AsyncSession,
    *,
    student_id: str,
    term_id: str,
) -> dict[str, Any]:
    student = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.admission_no, s.full_name_en, s.full_name_ar,
                       se.campus_id::text AS campus_id,
                       c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       pg.name_en AS program_name_en, pg.name_ar AS program_name_ar,
                       COALESCE(sec.name_en, '—') AS section_name_en,
                       COALESCE(sec.name_ar, '—') AS section_name_ar,
                       COALESCE(se.roll_number, '—') AS roll_number
                FROM students s
                JOIN academic_terms at ON at.id = CAST(:term_id AS uuid)
                LEFT JOIN student_enrollments se
                    ON se.student_id = s.id AND se.academic_year_id = at.academic_year_id
                LEFT JOIN campuses c ON c.id = se.campus_id
                LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                LEFT JOIN sections sec ON sec.id = se.section_id
                WHERE s.id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": student_id, "term_id": term_id},
        )
    ).mappings().first()
    if not student:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found.")

    term = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, t.name_en, t.name_ar,
                       ay.name_en AS academic_year_en, ay.name_ar AS academic_year_ar
                FROM academic_terms t
                JOIN academic_years ay ON ay.id = t.academic_year_id
                WHERE t.id = CAST(:term_id AS uuid)
                LIMIT 1
                """
            ),
            {"term_id": term_id},
        )
    ).mappings().first()
    if not term:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Academic term not found.")

    rows = (
        await db.execute(
            text(
                """
                SELECT sc.code AS subject_code, sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       sc.credit_hours,
                       SUM(er.marks_obtained) AS total_obtained,
                       SUM(e.max_marks) AS total_max
                FROM exam_results er
                JOIN exams e ON e.id = er.exam_id
                JOIN subjects_courses sc ON sc.id = e.subject_id
                WHERE er.student_id = CAST(:sid AS uuid)
                  AND e.academic_term_id = CAST(:term_id AS uuid)
                GROUP BY sc.id, sc.code, sc.name_en, sc.name_ar, sc.credit_hours
                ORDER BY sc.code ASC
                """
            ),
            {"sid": student_id, "term_id": term_id},
        )
    ).mappings().all()

    subjects_summary: list[dict[str, Any]] = []
    sum_obtained = 0.0
    sum_max = 0.0
    weighted_gpa_num = 0.0
    total_credits = 0.0

    for row in rows:
        obtained = float(row["total_obtained"] or 0.0)
        max_m = float(row["total_max"] or 0.0)
        credits = float(row["credit_hours"] or 1.0)
        pct = (obtained / max_m) * 100.0 if max_m > 0 else 0.0
        letter, gpa = compute_grade_and_gpa(pct)

        sum_obtained += obtained
        sum_max += max_m
        weighted_gpa_num += gpa * credits
        total_credits += credits

        subjects_summary.append(
            {
                "subject_code": row["subject_code"],
                "subject_name_en": row["subject_name_en"],
                "subject_name_ar": row["subject_name_ar"],
                "credit_hours": credits,
                "marks_obtained": round(obtained, 2),
                "max_marks": round(max_m, 2),
                "percentage": round(pct, 2),
                "grade_letter": letter,
                "gpa_points": round(gpa, 2),
            }
        )

    overall_pct = (sum_obtained / sum_max) * 100.0 if sum_max > 0 else 0.0
    term_gpa = (weighted_gpa_num / total_credits) if total_credits > 0 else 0.0
    overall_letter, _ = compute_grade_and_gpa(overall_pct)

    return {
        "student": dict(student),
        "term": dict(term),
        "subjects": subjects_summary,
        "summary": {
            "total_marks_obtained": round(sum_obtained, 2),
            "total_max_marks": round(sum_max, 2),
            "overall_percentage": round(overall_pct, 2),
            "term_gpa": round(term_gpa, 2),
            "total_credit_hours": round(total_credits, 2),
            "overall_grade_letter": overall_letter,
        },
    }


@academics_router.get("/students/{student_id}/term-summary")
async def get_student_term_summary(
    student_id: UUID,
    term_id: UUID = Query(...),
    current_user: AuthenticatedUser = Depends(require_permission("academics.reports.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns JSON term marks, weighted percentage, and credit-hour GPA summary."""
    data = await _compute_student_term_report_data(db, student_id=str(student_id), term_id=str(term_id))
    if data["student"].get("campus_id"):
        assert_campus_access(current_user, data["student"]["campus_id"])
    return data


# ------------------------------------------------------------------
# 4. Bilingual WeasyPrint PDF Report Card Export
# ------------------------------------------------------------------
@academics_router.get("/students/{student_id}/report-card")
async def export_bilingual_report_card_pdf(
    student_id: UUID,
    term_id: UUID = Query(...),
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("academics.reports.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Renders and streams a white-label bilingual RTL/LTR PDF report card via WeasyPrint."""
    data = await _compute_student_term_report_data(db, student_id=str(student_id), term_id=str(term_id))
    student_campus_id = data["student"].get("campus_id")
    if student_campus_id:
        assert_campus_access(current_user, student_campus_id)

    branding_row = (
        await db.execute(
            text(
                """
                SELECT brand_name_en, brand_name_ar, logo_light_url,
                       official_stamp_url, principal_signature_url,
                       primary_color, secondary_color, accent_color,
                       report_header_en, report_header_ar,
                       report_footer_en, report_footer_ar,
                       hide_platform_branding
                FROM school_branding_settings
                WHERE campus_id = CAST(:cid AS uuid) OR campus_id IS NULL
                ORDER BY campus_id NULLS LAST
                LIMIT 1
                """
            ),
            {"cid": student_campus_id},
        )
    ).mappings().first()

    is_ar = lang == "ar"
    branding_ctx = {
        "brand_name": (
            (branding_row["brand_name_ar"] if is_ar else branding_row["brand_name_en"])
            if branding_row
            else tenant.slug.upper()
        ),
        "logo_light_url": _resolve_branding_asset_for_pdf(
            branding_row["logo_light_url"] if branding_row else None
        ),
        "official_stamp_url": _resolve_branding_asset_for_pdf(
            branding_row["official_stamp_url"] if branding_row else None
        ),
        "principal_signature_url": _resolve_branding_asset_for_pdf(
            branding_row["principal_signature_url"] if branding_row else None
        ),
        "primary_color": _sanitize_hex_color(
            branding_row["primary_color"] if branding_row else None, "#1E3A8A"
        ),
        "secondary_color": _sanitize_hex_color(
            branding_row["secondary_color"] if branding_row else None, "#0D9488"
        ),
        "accent_color": _sanitize_hex_color(
            branding_row["accent_color"] if branding_row else None, "#D97706"
        ),
        "report_header": (
            (branding_row["report_header_ar"] if is_ar else branding_row["report_header_en"])
            if branding_row
            else None
        ),
        "report_footer": (
            (branding_row["report_footer_ar"] if is_ar else branding_row["report_footer_en"])
            if branding_row
            else None
        ),
        "hide_platform_branding": bool(
            branding_row["hide_platform_branding"] if branding_row else tenant.hide_platform_branding
        ),
    }

    labels = (
        {
            "document_title": "كشف الدرجات الفصلي",
            "issued_on": "تاريخ الإصدار",
            "student_name": "اسم الطالب/ة",
            "admission_no": "الرقم الأكاديمي",
            "program_grade": "الصف / البرنامج",
            "section_roll": "الشعبة / الرقم",
            "subject_code": "الرمز",
            "subject_name": "المادة الدراسية",
            "credit_hours": "الساعات",
            "marks_obtained": "الدرجة",
            "max_marks": "العظمى",
            "percentage": "النسبة",
            "grade": "التقدير",
            "gpa": "المعدل",
            "overall_percentage": "النسبة الإجمالية",
            "term_gpa": "المعدل الفصلي",
            "total_credits": "إجمالي الساعات",
            "overall_grade": "التقدير العام",
            "registrar_signature": "توقيع شؤون الطلاب",
            "official_stamp": "الختم الرسمي للمؤسسة",
            "principal_signature": "توقيع المدير / العميد",
            "generated_electronically": "تم إصدار هذا الكشف إلكترونياً عبر سحابة التعليم المدرسي (School Education Cloud).",
            "page": "صفحة",
        }
        if is_ar
        else {
            "document_title": "Academic Report Card",
            "issued_on": "Issued Date",
            "student_name": "Student Name",
            "admission_no": "Admission No",
            "program_grade": "Grade / Program",
            "section_roll": "Section / Roll",
            "subject_code": "Code",
            "subject_name": "Subject / Course",
            "credit_hours": "Credits",
            "marks_obtained": "Obtained",
            "max_marks": "Max",
            "percentage": "Percent",
            "grade": "Grade",
            "gpa": "GPA",
            "overall_percentage": "Overall Percentage",
            "term_gpa": "Term GPA",
            "total_credits": "Total Credits",
            "overall_grade": "Overall Grade",
            "registrar_signature": "Registrar Signature",
            "official_stamp": "Official School Stamp",
            "principal_signature": "Principal / Dean Signature",
            "generated_electronically": "Electronically generated academic transcript · Powered by School Education Cloud.",
            "page": "Page",
        }
    )

    student_ctx = {
        "admission_no": data["student"]["admission_no"],
        "full_name": data["student"]["full_name_ar"] if is_ar else data["student"]["full_name_en"],
        "campus_name": (
            (data["student"]["campus_name_ar"] if is_ar else data["student"]["campus_name_en"]) or ""
        ),
        "program_name": (
            (data["student"]["program_name_ar"] if is_ar else data["student"]["program_name_en"]) or ""
        ),
        "section_name": (
            data["student"]["section_name_ar"] if is_ar else data["student"]["section_name_en"]
        ),
        "roll_number": data["student"]["roll_number"],
    }
    term_ctx = {
        "name": data["term"]["name_ar"] if is_ar else data["term"]["name_en"],
        "academic_year_name": (
            data["term"]["academic_year_ar"] if is_ar else data["term"]["academic_year_en"]
        ),
    }
    subject_rows = [
        {
            **sub,
            "subject_name": sub["subject_name_ar"] if is_ar else sub["subject_name_en"],
        }
        for sub in data["subjects"]
    ]

    template = _jinja_env.get_template("report_card_template.html")
    rendered_html = template.render(
        lang=lang,
        branding=branding_ctx,
        labels=labels,
        student=student_ctx,
        term=term_ctx,
        subjects=subject_rows,
        summary=data["summary"],
        generated_date=date.today().isoformat(),
    )

    try:
        from weasyprint import HTML

        pdf_bytes = HTML(
            string=rendered_html,
            url_fetcher=_safe_weasyprint_url_fetcher,
        ).write_pdf()
    except ImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WeasyPrint PDF engine is not installed in this runtime.",
        ) from exc

    safe_adm = re.sub(r"[^A-Za-z0-9_-]", "", data["student"]["admission_no"]) or "student"
    filename = f"report-card-{safe_adm}-{lang}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@academics_router.get("/exams")
async def list_exams(
    term_id: UUID | None = None,
    program_grade_id: UUID | None = None,
    _user: AuthenticatedUser = Depends(require_permission("academics.exams.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if term_id:
        conds.append("e.academic_term_id = CAST(:tid AS uuid)")
        params["tid"] = str(term_id)
    if program_grade_id:
        conds.append("e.program_grade_id = CAST(:pgid AS uuid)")
        params["pgid"] = str(program_grade_id)
    rows = (
        await db.execute(
            text(
                f"""
                SELECT e.id::text AS id, e.academic_term_id::text AS academic_term_id,
                       e.program_grade_id::text AS program_grade_id, e.subject_id::text AS subject_id,
                       e.title_en, e.title_ar, e.max_marks::float AS max_marks,
                       e.weight_percent::float AS weight_percent, e.exam_date::text AS exam_date,
                       pg.name_en AS grade_en, pg.name_ar AS grade_ar,
                       sc.name_en AS subject_en, sc.name_ar AS subject_ar
                FROM exams e
                LEFT JOIN programs_or_grades pg ON pg.id = e.program_grade_id
                LEFT JOIN subjects_courses sc ON sc.id = e.subject_id
                WHERE {' AND '.join(conds)}
                ORDER BY e.exam_date DESC NULLS LAST, e.title_en
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@academics_router.get("/exams/{exam_id}/marks")
async def list_exam_marks(
    exam_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("academics.exams.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT er.id::text AS id, er.student_id::text AS student_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       er.marks_obtained::float AS marks_obtained, er.grade_letter,
                       er.is_approved, er.remarks
                FROM exam_results er
                JOIN students s ON s.id = er.student_id
                WHERE er.exam_id = CAST(:eid AS uuid)
                ORDER BY s.admission_no
                """
            ),
            {"eid": str(exam_id)},
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@academics_router.delete("/timetable/slots/{slot_id}")
async def delete_timetable_slot(
    slot_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("academics.timetable.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM timetable_slots WHERE id = CAST(:sid AS uuid) RETURNING id::text"),
        {"sid": str(slot_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Timetable slot not found.")
    await db.commit()
    return {"status": "deleted", "slot_id": str(slot_id)}


class ProgramPatchPayload(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    stage_code: str | None = None


@academics_router.patch("/programs/{program_id}")
async def update_program(
    program_id: UUID,
    payload: ProgramPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("academics.programs.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data]
    row = (
        await db.execute(
            text(f"UPDATE programs_or_grades SET {', '.join(sets)} WHERE id = CAST(:pid AS uuid) RETURNING id::text AS id, code, name_en, name_ar, stage_code"),
            {**data, "pid": str(program_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Program/grade not found.")
    await db.commit()
    return dict(row)


@academics_router.delete("/programs/{program_id}")
async def delete_program(
    program_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("academics.programs.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM programs_or_grades WHERE id = CAST(:pid AS uuid) RETURNING id::text"),
        {"pid": str(program_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Program/grade not found.")
    await db.commit()
    return {"status": "deleted", "program_id": str(program_id)}


class SectionPatchPayload(BaseModel):
    name_en: str | None = Field(default=None, min_length=1, max_length=120)
    name_ar: str | None = Field(default=None, min_length=1, max_length=120)
    capacity: int | None = Field(default=None, ge=1, le=500)
    gender_scope: str | None = None


@academics_router.patch("/sections/{section_id}")
async def update_section(
    section_id: UUID,
    payload: SectionPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("academics.sections.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data]
    row = (
        await db.execute(
            text(f"UPDATE sections SET {', '.join(sets)} WHERE id = CAST(:sid AS uuid) RETURNING id::text AS id, name_en, name_ar, capacity, gender_scope"),
            {**data, "sid": str(section_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Section not found.")
    await db.commit()
    return dict(row)


@academics_router.delete("/sections/{section_id}")
async def delete_section(
    section_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("academics.sections.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM sections WHERE id = CAST(:sid AS uuid) RETURNING id::text"),
        {"sid": str(section_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Section not found.")
    await db.commit()
    return {"status": "deleted", "section_id": str(section_id)}


class SubjectPatchPayload(BaseModel):
    program_grade_id: UUID | None = None
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    description_en: str | None = None
    description_ar: str | None = None
    credit_hours: float | None = Field(default=None, gt=0.0, le=30.0)
    weekly_periods: int | None = Field(default=None, ge=0, le=40)
    pass_mark: float | None = Field(default=None, ge=0.0, le=1000.0)
    max_mark: float | None = Field(default=None, gt=0.0, le=1000.0)
    grading_weights_json: dict[str, float] | None = None
    syllabus_doc_id: UUID | None = None
    color_hex: str | None = Field(default=None, max_length=7)
    is_elective: bool | None = None


@academics_router.patch("/subjects/{subject_id}")
async def update_subject(
    subject_id: UUID,
    payload: SubjectPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("academics.subjects.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, pass_mark::float AS pass_mark, max_mark::float AS max_mark FROM subjects_courses WHERE id = CAST(:sid AS uuid)"),
            {"sid": str(subject_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Subject not found.")

    eff_pass = payload.pass_mark if payload.pass_mark is not None else float(existing["pass_mark"])
    eff_max = payload.max_mark if payload.max_mark is not None else float(existing["max_mark"])
    if eff_pass > eff_max:
        raise HTTPException(status_code=400, detail="pass_mark cannot exceed max_mark.")

    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"sid": str(subject_id)}
    for col in ("code", "name_en", "name_ar", "description_en", "description_ar", "credit_hours", "weekly_periods", "pass_mark", "max_mark", "is_elective"):
        val = getattr(payload, col)
        if val is not None:
            sets.append(f"{col} = :{col}")
            params[col] = val.strip().upper() if col == "code" else (val.strip() if isinstance(val, str) else val)
    if payload.program_grade_id is not None:
        sets.append("program_grade_id = CAST(:pgid AS uuid)")
        params["pgid"] = str(payload.program_grade_id)
    if payload.syllabus_doc_id is not None:
        sets.append("syllabus_doc_id = CAST(:sdoc AS uuid)")
        params["sdoc"] = str(payload.syllabus_doc_id)
    if payload.color_hex is not None:
        sets.append("color_hex = :color_hex")
        params["color_hex"] = _sanitize_hex_color(payload.color_hex, "#4F46E5")
    if payload.grading_weights_json is not None:
        weights = _validate_grading_weights(payload.grading_weights_json)
        sets.append("grading_weights_json = CAST(:weights AS jsonb)")
        params["weights"] = json.dumps(weights)

    if len(sets) == 1:
        raise HTTPException(status_code=400, detail="No fields supplied.")

    row = (
        await db.execute(
            text(
                f"""
                UPDATE subjects_courses SET {', '.join(sets)}
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, program_grade_id::text AS program_grade_id,
                          code, name_en, name_ar, description_en, description_ar,
                          credit_hours::float AS credit_hours, weekly_periods,
                          pass_mark::float AS pass_mark, max_mark::float AS max_mark,
                          grading_weights_json, syllabus_doc_id::text AS syllabus_doc_id,
                          color_hex, is_elective
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@academics_router.delete("/subjects/{subject_id}")
async def delete_subject(
    subject_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("academics.subjects.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM subjects_courses WHERE id = CAST(:sid AS uuid) RETURNING id::text"),
        {"sid": str(subject_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Subject not found.")
    await db.commit()
    return {"status": "deleted", "subject_id": str(subject_id)}


class ExamPatchPayload(BaseModel):
    title_en: str | None = Field(default=None, min_length=2, max_length=200)
    title_ar: str | None = Field(default=None, min_length=2, max_length=200)
    max_marks: float | None = Field(default=None, gt=0)
    weight_percent: float | None = Field(default=None, ge=0, le=100)
    exam_date: date | None = None


@academics_router.patch("/exams/{exam_id}")
async def update_exam(
    exam_id: UUID,
    payload: ExamPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("academics.exams.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data]
    row = (
        await db.execute(
            text(f"UPDATE exams SET {', '.join(sets)} WHERE id = CAST(:eid AS uuid) RETURNING id::text AS id, title_en, title_ar, max_marks::float AS max_marks, exam_date::text AS exam_date"),
            {**data, "eid": str(exam_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Exam not found.")
    await db.commit()
    return dict(row)


@academics_router.delete("/exams/{exam_id}")
async def delete_exam(
    exam_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("academics.exams.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM exams WHERE id = CAST(:eid AS uuid) RETURNING id::text"),
        {"eid": str(exam_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Exam not found.")
    await db.commit()
    return {"status": "deleted", "exam_id": str(exam_id)}


class TimetableSlotPatchPayload(BaseModel):
    section_id: UUID | None = None
    subject_id: UUID | None = None
    teacher_id: UUID | None = None
    substitute_teacher_id: UUID | None = None
    clear_substitute: bool = False
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    start_time: time | str | None = None
    end_time: time | str | None = None
    room_code: str | None = None
    room_name: str | None = None
    slot_type: Literal["LESSON", "LAB", "ACTIVITY", "BREAK", "EXAM_PREP"] | None = None
    effective_from: date | str | None = None
    effective_to: date | str | None = None
    notes: str | None = None


@academics_router.patch("/timetable/slots/{slot_id}")
async def update_timetable_slot(
    slot_id: UUID,
    payload: TimetableSlotPatchPayload,
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id,
                       academic_year_id::text AS academic_year_id,
                       section_id::text AS section_id, subject_id::text AS subject_id,
                       teacher_id::text AS teacher_id,
                       substitute_teacher_id::text AS substitute_teacher_id,
                       day_of_week, start_time, end_time, room_code, room_name,
                       slot_type, effective_from, effective_to, notes
                FROM timetable_slots
                WHERE id = CAST(:sid AS uuid)
                """
            ),
            {"sid": str(slot_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Timetable slot not found.")
    assert_campus_access(current_user, existing["campus_id"])

    eff_section = str(payload.section_id) if payload.section_id is not None else existing["section_id"]
    eff_subject = str(payload.subject_id) if payload.subject_id is not None else existing["subject_id"]
    eff_teacher = str(payload.teacher_id) if payload.teacher_id is not None else existing["teacher_id"]
    eff_sub_teacher = (
        None
        if payload.clear_substitute
        else (str(payload.substitute_teacher_id) if payload.substitute_teacher_id is not None else existing["substitute_teacher_id"])
    )
    eff_dow = payload.day_of_week if payload.day_of_week is not None else int(existing["day_of_week"])
    eff_start = _parse_time_value(payload.start_time) if payload.start_time is not None else existing["start_time"]
    eff_end = _parse_time_value(payload.end_time) if payload.end_time is not None else existing["end_time"]
    eff_room_code = (
        (payload.room_code.strip().upper() or None)
        if payload.room_code is not None
        else existing["room_code"]
    )
    eff_room_name = (
        (payload.room_name.strip() or None)
        if payload.room_name is not None
        else existing["room_name"]
    )
    eff_slot_type = payload.slot_type if payload.slot_type is not None else existing["slot_type"]
    eff_from = (
        _parse_optional_date(payload.effective_from)
        if payload.effective_from is not None
        else existing["effective_from"]
    )
    eff_to = (
        _parse_optional_date(payload.effective_to)
        if payload.effective_to is not None
        else existing["effective_to"]
    )
    eff_notes = payload.notes if payload.notes is not None else existing["notes"]

    if eff_end <= eff_start:
        raise HTTPException(status_code=400, detail="end_time must be strictly after start_time.")
    if eff_from and eff_to and eff_to < eff_from:
        raise HTTPException(status_code=400, detail="effective_to must be on or after effective_from.")
    if eff_slot_type != "BREAK" and (not eff_subject or not eff_teacher):
        raise HTTPException(status_code=400, detail="subject_id and teacher_id are required for non-BREAK slots.")

    conflicts = await _detect_timetable_conflicts(
        db,
        campus_id=existing["campus_id"],
        academic_year_id=existing["academic_year_id"],
        section_id=eff_section,
        teacher_id=eff_teacher,
        substitute_teacher_id=eff_sub_teacher,
        day_of_week=eff_dow,
        start_time=eff_start,
        end_time=eff_end,
        room_code=eff_room_code,
        effective_from=eff_from,
        effective_to=eff_to,
        exclude_slot_id=str(slot_id),
    )
    if conflicts:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Timetable conflict detected.", "conflicts": conflicts},
        )

    row = (
        await db.execute(
            text(
                """
                UPDATE timetable_slots
                SET section_id = CAST(:section_id AS uuid),
                    subject_id = CAST(:subject_id AS uuid),
                    teacher_id = CAST(:teacher_id AS uuid),
                    substitute_teacher_id = CAST(:sub_tid AS uuid),
                    day_of_week = :dow,
                    start_time = :st,
                    end_time = :et,
                    room_code = :rc,
                    room_name = :rn,
                    slot_type = :stype,
                    effective_from = :ef,
                    effective_to = :et_d,
                    notes = :notes,
                    updated_at = NOW()
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, section_id::text AS section_id,
                          subject_id::text AS subject_id, teacher_id::text AS teacher_id,
                          substitute_teacher_id::text AS substitute_teacher_id,
                          day_of_week, start_time::text AS start_time, end_time::text AS end_time,
                          room_code, room_name, slot_type,
                          effective_from::text AS effective_from,
                          effective_to::text AS effective_to, notes
                """
            ),
            {
                "sid": str(slot_id),
                "section_id": eff_section,
                "subject_id": eff_subject,
                "teacher_id": eff_teacher,
                "sub_tid": eff_sub_teacher,
                "dow": eff_dow,
                "st": eff_start,
                "et": eff_end,
                "rc": eff_room_code,
                "rn": eff_room_name,
                "stype": eff_slot_type,
                "ef": eff_from,
                "et_d": eff_to,
                "notes": eff_notes,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)
