"""Academics Router: Structure, Clash-Free Timetable Builder, Exam Marks, GPA & Bilingual WeasyPrint PDFs."""
from __future__ import annotations

import html
import ipaddress
import json
import os
import re
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal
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
    describe_program_level_metadata,
    get_allowed_level_types_for_institution,
    validate_stage_code,
)
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
    require_permission,
    resolve_campus_scope,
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


def resolve_grade_from_scale(
    percentage: float,
    bands: list[dict[str, Any]] | None = None,
) -> tuple[str, float]:
    """Maps a 0-100 percentage using configurable tenant `grading_scales.bands_json`."""
    pct = max(0.0, min(100.0, float(percentage)))
    if not bands:
        return compute_grade_and_gpa(pct)
    sorted_bands = sorted(
        [b for b in bands if isinstance(b, dict)],
        key=lambda b: float(b.get("min_pct", 0)),
        reverse=True,
    )
    for b in sorted_bands:
        if pct >= float(b.get("min_pct", 0)):
            return str(b.get("letter") or "F"), round(float(b.get("gpa", 0.0)), 2)
    last = sorted_bands[-1] if sorted_bands else None
    if last:
        return str(last.get("letter") or "F"), round(float(last.get("gpa", 0.0)), 2)
    return compute_grade_and_gpa(pct)


async def _load_active_grading_scale(
    db: AsyncSession,
    scale_id: str | None = None,
) -> dict[str, Any]:
    row = None
    has_tbl = (await db.execute(text("SELECT to_regclass('public.grading_scales') IS NOT NULL"))).scalar_one()
    if has_tbl:
        if scale_id:
            row = (
                await db.execute(
                    text(
                        """
                        SELECT id::text AS id, code, name_en, name_ar, is_default, bands_json
                        FROM grading_scales WHERE id = CAST(:sid AS uuid) LIMIT 1
                        """
                    ),
                    {"sid": scale_id},
                )
            ).mappings().first()
        if not row:
            row = (
                await db.execute(
                    text(
                        """
                        SELECT id::text AS id, code, name_en, name_ar, is_default, bands_json
                        FROM grading_scales ORDER BY is_default DESC, created_at ASC LIMIT 1
                        """
                    )
                )
            ).mappings().first()
    if row:
        return dict(row)
    return {
        "id": None,
        "code": "STANDARD_4_0",
        "name_en": "Standard 4.0 GPA Scale",
        "name_ar": "مقياس التقديرات القياسي (4.0)",
        "is_default": True,
        "bands_json": [
            {"letter": "A+", "min_pct": 95, "max_pct": 100, "gpa": 4.00, "label_en": "Distinction", "label_ar": "ممتاز مرتفع"},
            {"letter": "A", "min_pct": 90, "max_pct": 94.99, "gpa": 3.75, "label_en": "Excellent", "label_ar": "ممتاز"},
            {"letter": "B+", "min_pct": 85, "max_pct": 89.99, "gpa": 3.50, "label_en": "Very Good High", "label_ar": "جيد جداً مرتفع"},
            {"letter": "B", "min_pct": 80, "max_pct": 84.99, "gpa": 3.00, "label_en": "Very Good", "label_ar": "جيد جداً"},
            {"letter": "C+", "min_pct": 75, "max_pct": 79.99, "gpa": 2.50, "label_en": "Good High", "label_ar": "جيد مرتفع"},
            {"letter": "C", "min_pct": 70, "max_pct": 74.99, "gpa": 2.00, "label_en": "Good", "label_ar": "جيد"},
            {"letter": "D", "min_pct": 60, "max_pct": 69.99, "gpa": 1.00, "label_en": "Pass", "label_ar": "مقبول"},
            {"letter": "F", "min_pct": 0, "max_pct": 59.99, "gpa": 0.00, "label_en": "Fail", "label_ar": "راسب"},
        ],
    }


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
    level_type: Literal[
        "K12_GRADE",
        "COLLEGE_PROGRAM",
        "UNIVERSITY_PROGRAM",
        "TRAINING_PROGRAM",
        "EARLY_CHILDHOOD",
    ]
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
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("academics.structure.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    where = ["pg.campus_id IN (SELECT id FROM campuses WHERE is_active = TRUE)"]
    params: dict[str, Any] = {}
    if campus_id:
        assert_campus_access(current_user, str(campus_id))
        where.append("pg.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)
    elif not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("pg.campus_id = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    inst_type = getattr(tenant, "institution_type", None)
    allowed_levels = get_allowed_level_types_for_institution(inst_type) if inst_type else None
    if allowed_levels is not None:
        where.append("pg.level_type = ANY(CAST(:allowed_levels AS text[]))")
        params["allowed_levels"] = list(allowed_levels)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT pg.id::text AS id, pg.campus_id::text AS campus_id, pg.level_type, pg.stage_code,
                       pg.code, pg.name_en, pg.name_ar, pg.required_credit_hours, pg.sequence_order
                FROM programs_or_grades pg
                WHERE {" AND ".join(where)}
                ORDER BY pg.sequence_order ASC, pg.code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item.update(describe_program_level_metadata(inst_type, item.get("level_type")))
        out.append(item)
    return out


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
                       t.academic_year_id::text AS academic_year_id,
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

    scale = await _load_active_grading_scale(db)
    scale_bands = list(scale.get("bands_json") or [])

    subjects_summary: list[dict[str, Any]] = []
    seen_subject_codes: set[str] = set()
    sum_obtained = 0.0
    sum_max = 0.0
    weighted_gpa_num = 0.0
    total_credits = 0.0
    weighted_pct_sum = 0.0
    weighted_pct_credits = 0.0

    # 1. Enterprise Weighted Gradebook subjects (Phase 3)
    has_gb = (await db.execute(text("SELECT to_regclass('public.gradebook_scores') IS NOT NULL"))).scalar_one()
    if has_gb:
        gb_rows = (
            await db.execute(
                text(
                    """
                    SELECT sc.id::text AS subject_id, sc.code AS subject_code,
                           sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                           sc.credit_hours,
                           gc.id::text AS category_id, gc.name_en AS cat_en, gc.name_ar AS cat_ar,
                           gc.weight_pct::float AS weight_pct,
                           SUM(gs.raw_score)::float AS cat_obtained,
                           SUM(ge.max_score)::float AS cat_max
                    FROM gradebook_scores gs
                    JOIN gradebook_entries ge ON ge.id = gs.entry_id
                    JOIN gradebook_categories gc ON gc.id = ge.category_id
                    JOIN subjects_courses sc ON sc.id = ge.subject_id
                    WHERE gs.student_id = CAST(:sid AS uuid)
                      AND gs.excused = FALSE
                      AND gs.raw_score IS NOT NULL
                      AND ge.academic_year_id = CAST(:ay_id AS uuid)
                      AND (ge.academic_term_id IS NULL OR ge.academic_term_id = CAST(:term_id AS uuid))
                    GROUP BY sc.id, sc.code, sc.name_en, sc.name_ar, sc.credit_hours,
                             gc.id, gc.name_en, gc.name_ar, gc.weight_pct
                    ORDER BY sc.code ASC
                    """
                ),
                {"sid": student_id, "ay_id": term["academic_year_id"], "term_id": term_id},
            )
        ).mappings().all()

        gb_by_subj: dict[str, dict[str, Any]] = {}
        for gr in gb_rows:
            s_code = gr["subject_code"]
            bucket = gb_by_subj.setdefault(
                s_code,
                {
                    "subject_code": s_code,
                    "subject_name_en": gr["subject_name_en"],
                    "subject_name_ar": gr["subject_name_ar"],
                    "credit_hours": float(gr["credit_hours"] or 1.0),
                    "weighted_num": 0.0,
                    "active_weight": 0.0,
                    "categories": [],
                },
            )
            c_obt = float(gr["cat_obtained"] or 0.0)
            c_max = float(gr["cat_max"] or 0.0)
            c_pct = (c_obt / c_max) * 100.0 if c_max > 0 else 0.0
            w = float(gr["weight_pct"] or 0.0)
            bucket["weighted_num"] += c_pct * w
            bucket["active_weight"] += w
            bucket["categories"].append(
                {
                    "name_en": gr["cat_en"],
                    "name_ar": gr["cat_ar"],
                    "weight_pct": w,
                    "percentage": round(c_pct, 2),
                }
            )

        for s_code, b in gb_by_subj.items():
            seen_subject_codes.add(s_code)
            pct = (b["weighted_num"] / b["active_weight"]) if b["active_weight"] > 0 else 0.0
            letter, gpa = resolve_grade_from_scale(pct, scale_bands)
            credits = b["credit_hours"]
            sum_obtained += pct
            sum_max += 100.0
            weighted_gpa_num += gpa * credits
            total_credits += credits
            weighted_pct_sum += pct * credits
            weighted_pct_credits += credits
            subjects_summary.append(
                {
                    "subject_code": s_code,
                    "subject_name_en": b["subject_name_en"],
                    "subject_name_ar": b["subject_name_ar"],
                    "credit_hours": credits,
                    "marks_obtained": round(pct, 2),
                    "max_marks": 100.0,
                    "percentage": round(pct, 2),
                    "grade_letter": letter,
                    "gpa_points": round(gpa, 2),
                    "source": "WEIGHTED_GRADEBOOK",
                    "categories": b["categories"],
                }
            )

    # 2. Legacy exam_results for any subject not already represented by Weighted Gradebook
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

    for row in rows:
        if row["subject_code"] in seen_subject_codes:
            continue
        obtained = float(row["total_obtained"] or 0.0)
        max_m = float(row["total_max"] or 0.0)
        credits = float(row["credit_hours"] or 1.0)
        pct = (obtained / max_m) * 100.0 if max_m > 0 else 0.0
        letter, gpa = resolve_grade_from_scale(pct, scale_bands)

        sum_obtained += obtained
        sum_max += max_m
        weighted_gpa_num += gpa * credits
        total_credits += credits
        weighted_pct_sum += pct * credits
        weighted_pct_credits += credits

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
                "source": "EXAM_RESULTS",
            }
        )

    overall_pct = (
        (weighted_pct_sum / weighted_pct_credits)
        if weighted_pct_credits > 0
        else ((sum_obtained / sum_max) * 100.0 if sum_max > 0 else 0.0)
    )
    term_gpa = (weighted_gpa_num / total_credits) if total_credits > 0 else 0.0
    overall_letter, _ = resolve_grade_from_scale(overall_pct, scale_bands)

    return {
        "student": dict(student),
        "term": dict(term),
        "grading_scale": {"code": scale["code"], "name_en": scale["name_en"], "name_ar": scale["name_ar"]},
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

    from app.core.sector_rules import normalize_institution_type

    inst_type = normalize_institution_type(tenant.institution_type or "K12_SCHOOL")
    is_uni = inst_type == "COLLEGE_UNIVERSITY"
    is_training = inst_type == "TRAINING_INSTITUTE"
    labels = (
        {
            "document_title": "كشف الدرجات الجامعي" if is_uni else ("كشف تقييم الدورات" if is_training else "كشف الدرجات الفصلي"),
            "issued_on": "تاريخ الإصدار",
            "student_name": "اسم المتدرب/ة" if is_training else "اسم الطالب/ة",
            "admission_no": "الرقم الجامعي" if is_uni else "الرقم الأكاديمي",
            "program_grade": "التخصص / البرنامج" if is_uni else ("البرنامج التدريبي" if is_training else "الصف / المرحلة"),
            "section_roll": "المجموعة / القاعة" if is_uni else ("الدفعة / الرقم" if is_training else "الشعبة / الرقم"),
            "subject_code": "رمز المقرر" if is_uni else "الرمز",
            "subject_name": "المقرر الدراسي" if is_uni else ("الوحدة التدريبية" if is_training else "المادة الدراسية"),
            "credit_hours": "الساعات المعتمدة" if is_uni else "الساعات",
            "marks_obtained": "الدرجة",
            "max_marks": "العظمى",
            "percentage": "النسبة",
            "grade": "التقدير",
            "gpa": "المعدل",
            "overall_percentage": "النسبة الإجمالية",
            "term_gpa": "المعدل الفصلي",
            "total_credits": "إجمالي الساعات المعتمدة" if is_uni else "إجمالي الساعات",
            "overall_grade": "التقدير العام",
            "registrar_signature": "توقيع عمادة القبول والتسجيل" if is_uni else "توقيع شؤون الطلاب",
            "official_stamp": "الختم الرسمي للجامعة" if is_uni else ("الختم الرسمي للمعهد" if is_training else "الختم الرسمي للمؤسسة"),
            "principal_signature": "توقيع رئيس الجامعة / العميد" if is_uni else ("توقيع مدير المعهد" if is_training else "توقيع المدير"),
            "generated_electronically": "تم إصدار هذا الكشف إلكترونياً عبر سحابة التعليم المؤسسي (EduCloud ERP).",
            "page": "صفحة",
        }
        if is_ar
        else {
            "document_title": "Academic Transcript" if is_uni else ("Training Assessment Report" if is_training else "Academic Report Card"),
            "issued_on": "Issued Date",
            "student_name": "Trainee Name" if is_training else "Student Name",
            "admission_no": "University ID" if is_uni else "Admission No",
            "program_grade": "Program / Major" if is_uni else ("Training Program" if is_training else "Grade / Stage"),
            "section_roll": "Cohort / Hall" if is_uni else ("Cohort / Roll" if is_training else "Section / Roll"),
            "subject_code": "Course Code" if is_uni else "Code",
            "subject_name": "Course" if is_uni else ("Module" if is_training else "Subject"),
            "credit_hours": "Credit Hours" if is_uni else "Credits",
            "marks_obtained": "Obtained",
            "max_marks": "Max",
            "percentage": "Percent",
            "grade": "Grade",
            "gpa": "GPA",
            "overall_percentage": "Overall Percentage",
            "term_gpa": "Semester GPA" if is_uni else "Term GPA",
            "total_credits": "Total Credit Hours" if is_uni else "Total Credits",
            "overall_grade": "Overall Grade",
            "registrar_signature": "University Registrar" if is_uni else "Registrar Signature",
            "official_stamp": "Official University Stamp" if is_uni else ("Official Institute Stamp" if is_training else "Official School Stamp"),
            "principal_signature": "University President / Dean" if is_uni else ("Institute Director" if is_training else "Principal Signature"),
            "generated_electronically": "Electronically generated official academic record · Powered by EduCloud ERP.",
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



# ==============================================================================
# EDUCATION UPGRADE PHASE 3: ENTERPRISE WEIGHTED GRADEBOOK, SCALES & AUTO-SYNC
# ==============================================================================

def _require_gradebook_read(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if not (
        has_permission(user.permissions, "academics.gradebook.read")
        or has_permission(user.permissions, "academics.gradebook.write")
        or has_permission(user.permissions, "academics.reports.read")
        or has_permission(user.permissions, "academics.marks.write")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Gradebook read permission required.")
    return user


def _require_gradebook_write(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if not (
        has_permission(user.permissions, "academics.gradebook.write")
        or has_permission(user.permissions, "academics.marks.write")
        or has_permission(user.permissions, "academics.*")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Gradebook write permission required.")
    return user


class GradingScaleBand(BaseModel):
    letter: str = Field(min_length=1, max_length=8)
    min_pct: float = Field(ge=0.0, le=100.0)
    max_pct: float = Field(ge=0.0, le=100.0)
    gpa: float = Field(ge=0.0, le=5.0)
    label_en: str = Field(default="", max_length=80)
    label_ar: str = Field(default="", max_length=80)


class GradingScaleCreate(BaseModel):
    campus_id: UUID | None = None
    code: str = Field(min_length=2, max_length=40)
    name_en: str = Field(min_length=2, max_length=180)
    name_ar: str = Field(min_length=2, max_length=180)
    is_default: bool = False
    bands_json: list[GradingScaleBand] = Field(min_length=2, max_length=20)


class GradingScaleUpdate(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=180)
    name_ar: str | None = Field(default=None, min_length=2, max_length=180)
    is_default: bool | None = None
    bands_json: list[GradingScaleBand] | None = Field(default=None, min_length=2, max_length=20)


class GradebookCategoryCreate(BaseModel):
    campus_id: UUID | None = None
    subject_id: UUID
    academic_year_id: UUID
    academic_term_id: UUID | None = None
    program_grade_id: UUID | None = None
    code: str | None = Field(default=None, max_length=40)
    name_en: str = Field(min_length=2, max_length=160)
    name_ar: str = Field(min_length=2, max_length=160)
    weight_pct: float = Field(gt=0.0, le=100.0)
    drop_lowest_count: int = Field(default=0, ge=0, le=10)
    display_order: int = Field(default=1, ge=0, le=100)


class GradebookCategoryUpdate(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=160)
    name_ar: str | None = Field(default=None, min_length=2, max_length=160)
    weight_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    drop_lowest_count: int | None = Field(default=None, ge=0, le=10)
    display_order: int | None = Field(default=None, ge=0, le=100)


class GradebookCategoryPresetRequest(BaseModel):
    campus_id: UUID | None = None
    subject_id: UUID
    academic_year_id: UUID
    academic_term_id: UUID | None = None
    program_grade_id: UUID | None = None


class GradebookEntryCreate(BaseModel):
    campus_id: UUID | None = None
    category_id: UUID
    subject_id: UUID
    academic_year_id: UUID
    academic_term_id: UUID | None = None
    section_id: UUID | None = None
    title_en: str = Field(min_length=2, max_length=220)
    title_ar: str = Field(min_length=2, max_length=220)
    max_score: float = Field(default=100.0, gt=0.0, le=1000.0)
    entry_date: date | None = None
    exam_session_id: UUID | None = None
    lms_assignment_id: UUID | None = None
    display_order: int = Field(default=1, ge=0, le=500)


class GradebookEntryUpdate(BaseModel):
    category_id: UUID | None = None
    title_en: str | None = Field(default=None, min_length=2, max_length=220)
    title_ar: str | None = Field(default=None, min_length=2, max_length=220)
    max_score: float | None = Field(default=None, gt=0.0, le=1000.0)
    entry_date: date | None = None
    exam_session_id: UUID | None = None
    lms_assignment_id: UUID | None = None
    is_published: bool | None = None
    is_locked: bool | None = None
    display_order: int | None = None


class GradebookScoreUpsertItem(BaseModel):
    entry_id: UUID
    student_id: UUID
    raw_score: float | None = Field(default=None, ge=0.0)
    excused: bool = False
    comment: str | None = Field(default=None, max_length=1000)


class GradebookBulkScoresRequest(BaseModel):
    items: list[GradebookScoreUpsertItem] = Field(min_length=1, max_length=1000)


class GradebookSyncSourceRequest(BaseModel):
    entry_id: UUID | None = None
    source_type: Literal["REMOTE_EXAM", "LMS_ASSIGNMENT"] | None = None
    source_id: UUID | None = None
    category_id: UUID | None = None
    subject_id: UUID | None = None
    academic_year_id: UUID | None = None
    academic_term_id: UUID | None = None
    section_id: UUID | None = None
    campus_id: UUID | None = None


class GradebookModerateLockRequest(BaseModel):
    entry_ids: list[UUID] | None = None
    subject_id: UUID | None = None
    academic_year_id: UUID | None = None
    section_id: UUID | None = None
    lock: bool = True


class GradebookPublishRequest(BaseModel):
    entry_ids: list[UUID] | None = None
    subject_id: UUID | None = None
    academic_year_id: UUID | None = None
    section_id: UUID | None = None
    publish: bool = True


# ------------------------------------------------------------------
# 1. Grading Scales CRUD
# ------------------------------------------------------------------
@academics_router.get("/gradebook/scales")
async def list_grading_scales(
    _user: AuthenticatedUser = Depends(_require_gradebook_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, code,
                       name_en, name_ar, is_default, bands_json,
                       created_at::text AS created_at
                FROM grading_scales
                ORDER BY is_default DESC, created_at ASC
                """
            )
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@academics_router.post("/gradebook/scales", status_code=status.HTTP_201_CREATED)
async def create_grading_scale(
    payload: GradingScaleCreate,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cid = str(payload.campus_id) if payload.campus_id else current_user.campus_id
    if cid:
        assert_campus_access(current_user, cid)
    if payload.is_default:
        await db.execute(text("UPDATE grading_scales SET is_default = FALSE WHERE is_default = TRUE"))
    sid = str(uuid.uuid4())
    bands = [b.model_dump() for b in payload.bands_json]
    row = (
        await db.execute(
            text(
                """
                INSERT INTO grading_scales (
                    id, campus_id, code, name_en, name_ar, is_default, bands_json, created_by
                )
                VALUES (
                    CAST(:id AS uuid), CAST(:cid AS uuid), :code, :nen, :nar,
                    :def, CAST(:bands AS jsonb), CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, code, name_en, name_ar, is_default, bands_json
                """
            ),
            {
                "id": sid,
                "cid": cid,
                "code": payload.code.strip().upper(),
                "nen": payload.name_en.strip(),
                "nar": payload.name_ar.strip(),
                "def": payload.is_default,
                "bands": json.dumps(bands, ensure_ascii=False),
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@academics_router.patch("/gradebook/scales/{scale_id}")
async def update_grading_scale(
    scale_id: UUID,
    payload: GradingScaleUpdate,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, campus_id::text FROM grading_scales WHERE id = CAST(:id AS uuid)"),
            {"id": str(scale_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grading scale not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])
    if payload.is_default:
        await db.execute(text("UPDATE grading_scales SET is_default = FALSE WHERE id <> CAST(:id AS uuid)"), {"id": str(scale_id)})

    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"id": str(scale_id)}
    if payload.name_en is not None:
        sets.append("name_en = :nen")
        params["nen"] = payload.name_en.strip()
    if payload.name_ar is not None:
        sets.append("name_ar = :nar")
        params["nar"] = payload.name_ar.strip()
    if payload.is_default is not None:
        sets.append("is_default = :def")
        params["def"] = payload.is_default
    if payload.bands_json is not None:
        sets.append("bands_json = CAST(:bands AS jsonb)")
        params["bands"] = json.dumps([b.model_dump() for b in payload.bands_json], ensure_ascii=False)

    row = (
        await db.execute(
            text(
                f"""
                UPDATE grading_scales SET {', '.join(sets)}
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, code, name_en, name_ar, is_default, bands_json
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@academics_router.delete("/gradebook/scales/{scale_id}")
async def delete_grading_scale(
    scale_id: UUID,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, campus_id::text, is_default FROM grading_scales WHERE id = CAST(:id AS uuid)"),
            {"id": str(scale_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grading scale not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])
    if existing["is_default"]:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot delete the active default grading scale.")
    await db.execute(text("DELETE FROM grading_scales WHERE id = CAST(:id AS uuid)"), {"id": str(scale_id)})
    await db.commit()
    return {"status": "deleted", "scale_id": str(scale_id)}


# ------------------------------------------------------------------
# 2. Gradebook Assessment Categories (with 100% Weight Enforcement)
# ------------------------------------------------------------------
async def _sum_category_weights(
    db: AsyncSession,
    *,
    subject_id: str,
    academic_year_id: str,
    academic_term_id: str | None = None,
    exclude_category_id: str | None = None,
) -> float:
    conds = [
        "subject_id = CAST(:subj AS uuid)",
        "academic_year_id = CAST(:ay AS uuid)",
    ]
    params: dict[str, Any] = {"subj": subject_id, "ay": academic_year_id}
    if academic_term_id:
        conds.append("academic_term_id = CAST(:tid AS uuid)")
        params["tid"] = academic_term_id
    else:
        conds.append("academic_term_id IS NULL")
    if exclude_category_id:
        conds.append("id <> CAST(:ex AS uuid)")
        params["ex"] = exclude_category_id

    val = (
        await db.execute(
            text(f"SELECT COALESCE(SUM(weight_pct), 0)::float FROM gradebook_categories WHERE {' AND '.join(conds)}"),
            params,
        )
    ).scalar_one()
    return round(float(val or 0.0), 2)


@academics_router.get("/gradebook/categories")
async def list_gradebook_categories(
    subject_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    academic_term_id: UUID | None = None,
    campus_id: UUID | None = None,
    current_user: AuthenticatedUser = Depends(_require_gradebook_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("(gc.campus_id IS NULL OR gc.campus_id = CAST(:cid AS uuid))")
        params["cid"] = str(eff_campus)
    elif allowed_campuses is not None and allowed_campuses:
        conds.append("(gc.campus_id IS NULL OR gc.campus_id = ANY(CAST(:acids AS uuid[])))")
        params["acids"] = [str(c) for c in allowed_campuses]
    if subject_id:
        conds.append("gc.subject_id = CAST(:subj AS uuid)")
        params["subj"] = str(subject_id)
    if academic_year_id:
        conds.append("gc.academic_year_id = CAST(:ay AS uuid)")
        params["ay"] = str(academic_year_id)
    if academic_term_id:
        conds.append("(gc.academic_term_id IS NULL OR gc.academic_term_id = CAST(:tid AS uuid))")
        params["tid"] = str(academic_term_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT gc.id::text AS id, gc.campus_id::text AS campus_id,
                       gc.subject_id::text AS subject_id,
                       sc.code AS subject_code, sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       gc.academic_year_id::text AS academic_year_id,
                       gc.academic_term_id::text AS academic_term_id,
                       gc.program_grade_id::text AS program_grade_id,
                       gc.code, gc.name_en, gc.name_ar,
                       gc.weight_pct::float AS weight_pct,
                       gc.drop_lowest_count, gc.display_order,
                       (SELECT COUNT(*) FROM gradebook_entries ge WHERE ge.category_id = gc.id)::int AS entry_count
                FROM gradebook_categories gc
                JOIN subjects_courses sc ON sc.id = gc.subject_id
                WHERE {' AND '.join(conds)}
                ORDER BY gc.display_order ASC, gc.created_at ASC
                """
            ),
            params,
        )
    ).mappings().all()
    items = [dict(r) for r in rows]
    total_w = round(sum(float(i["weight_pct"]) for i in items), 2)
    return {
        "categories": items,
        "total_weight_pct": total_w,
        "is_valid_100_pct": abs(total_w - 100.0) < 0.01,
    }


@academics_router.post("/gradebook/categories", status_code=status.HTTP_201_CREATED)
async def create_gradebook_category(
    payload: GradebookCategoryCreate,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cid = str(payload.campus_id) if payload.campus_id else current_user.campus_id
    if cid:
        assert_campus_access(current_user, cid)

    existing_sum = await _sum_category_weights(
        db,
        subject_id=str(payload.subject_id),
        academic_year_id=str(payload.academic_year_id),
        academic_term_id=str(payload.academic_term_id) if payload.academic_term_id else None,
    )
    projected = round(existing_sum + float(payload.weight_pct), 2)
    if projected > 100.01:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Category weights cannot exceed 100% (current={existing_sum}%, adding={payload.weight_pct}%, total={projected}%).",
        )

    cat_id = str(uuid.uuid4())
    code = (payload.code or re.sub(r"[^A-Za-z0-9]+", "_", payload.name_en.upper())).strip("_")[:40] or f"CAT_{cat_id[:6].upper()}"
    row = (
        await db.execute(
            text(
                """
                INSERT INTO gradebook_categories (
                    id, campus_id, subject_id, academic_year_id, academic_term_id,
                    program_grade_id, code, name_en, name_ar, weight_pct,
                    drop_lowest_count, display_order, created_by
                )
                VALUES (
                    CAST(:id AS uuid), CAST(:cid AS uuid), CAST(:subj AS uuid),
                    CAST(:ay AS uuid), CAST(:tid AS uuid), CAST(:gid AS uuid),
                    :code, :nen, :nar, :w, :drop, :ord, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, subject_id::text AS subject_id,
                          academic_year_id::text AS academic_year_id,
                          academic_term_id::text AS academic_term_id,
                          code, name_en, name_ar, weight_pct::float AS weight_pct,
                          drop_lowest_count, display_order
                """
            ),
            {
                "id": cat_id,
                "cid": cid,
                "subj": str(payload.subject_id),
                "ay": str(payload.academic_year_id),
                "tid": str(payload.academic_term_id) if payload.academic_term_id else None,
                "gid": str(payload.program_grade_id) if payload.program_grade_id else None,
                "code": code,
                "nen": payload.name_en.strip(),
                "nar": payload.name_ar.strip(),
                "w": Decimal(str(round(payload.weight_pct, 2))),
                "drop": payload.drop_lowest_count,
                "ord": payload.display_order,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "total_weight_pct": projected,
        "is_valid_100_pct": abs(projected - 100.0) < 0.01,
    }


@academics_router.post("/gradebook/categories/apply-preset", status_code=status.HTTP_201_CREATED)
async def apply_standard_gradebook_preset(
    payload: GradebookCategoryPresetRequest,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """One-click preset creating Homework 15%, Quizzes 15%, Midterm 25%, Final 45% (100% total)."""
    cid = str(payload.campus_id) if payload.campus_id else current_user.campus_id
    if cid:
        assert_campus_access(current_user, cid)
    existing_sum = await _sum_category_weights(
        db,
        subject_id=str(payload.subject_id),
        academic_year_id=str(payload.academic_year_id),
        academic_term_id=str(payload.academic_term_id) if payload.academic_term_id else None,
    )
    if existing_sum > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Categories already exist for this subject/year scope. Edit or remove them before applying preset.",
        )

    presets = [
        ("HW", "Homework & Assignments", "الواجبات المنزلية والمهام", 15.0, 1),
        ("QUIZ", "Quizzes & Classwork", "الاختبارات القصيرة والمشاركة", 15.0, 2),
        ("MID", "Midterm Exam", "الاختبار النصفي", 25.0, 3),
        ("FINAL", "Final Exam", "الاختبار النهائي", 45.0, 4),
    ]
    created: list[dict[str, Any]] = []
    for code, nen, nar, w, ord_i in presets:
        cat_id = str(uuid.uuid4())
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO gradebook_categories (
                        id, campus_id, subject_id, academic_year_id, academic_term_id,
                        program_grade_id, code, name_en, name_ar, weight_pct,
                        drop_lowest_count, display_order, created_by
                    )
                    VALUES (
                        CAST(:id AS uuid), CAST(:cid AS uuid), CAST(:subj AS uuid),
                        CAST(:ay AS uuid), CAST(:tid AS uuid), CAST(:gid AS uuid),
                        :code, :nen, :nar, :w, 0, :ord, CAST(:uid AS uuid)
                    )
                    RETURNING id::text AS id, code, name_en, name_ar, weight_pct::float AS weight_pct, display_order
                    """
                ),
                {
                    "id": cat_id,
                    "cid": cid,
                    "subj": str(payload.subject_id),
                    "ay": str(payload.academic_year_id),
                    "tid": str(payload.academic_term_id) if payload.academic_term_id else None,
                    "gid": str(payload.program_grade_id) if payload.program_grade_id else None,
                    "code": code,
                    "nen": nen,
                    "nar": nar,
                    "w": Decimal(str(w)),
                    "ord": ord_i,
                    "uid": current_user.user_id,
                },
            )
        ).mappings().one()
        created.append(dict(row))
    await db.commit()
    return {"categories": created, "total_weight_pct": 100.0, "is_valid_100_pct": True}


@academics_router.patch("/gradebook/categories/{category_id}")
async def update_gradebook_category(
    category_id: UUID,
    payload: GradebookCategoryUpdate,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                """
                SELECT id::text, campus_id::text, subject_id::text, academic_year_id::text,
                       academic_term_id::text, weight_pct::float AS weight_pct
                FROM gradebook_categories WHERE id = CAST(:id AS uuid)
                """
            ),
            {"id": str(category_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gradebook category not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    other_sum = await _sum_category_weights(
        db,
        subject_id=existing["subject_id"],
        academic_year_id=existing["academic_year_id"],
        academic_term_id=existing["academic_term_id"],
        exclude_category_id=str(category_id),
    )
    new_w = float(payload.weight_pct) if payload.weight_pct is not None else float(existing["weight_pct"])
    projected = round(other_sum + new_w, 2)
    if projected > 100.01:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Updated category weights cannot exceed 100% (projected={projected}%).",
        )

    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"id": str(category_id)}
    if payload.name_en is not None:
        sets.append("name_en = :nen")
        params["nen"] = payload.name_en.strip()
    if payload.name_ar is not None:
        sets.append("name_ar = :nar")
        params["nar"] = payload.name_ar.strip()
    if payload.weight_pct is not None:
        sets.append("weight_pct = :w")
        params["w"] = Decimal(str(round(payload.weight_pct, 2)))
    if payload.drop_lowest_count is not None:
        sets.append("drop_lowest_count = :drop")
        params["drop"] = payload.drop_lowest_count
    if payload.display_order is not None:
        sets.append("display_order = :ord")
        params["ord"] = payload.display_order

    row = (
        await db.execute(
            text(
                f"""
                UPDATE gradebook_categories SET {', '.join(sets)}
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, code, name_en, name_ar, weight_pct::float AS weight_pct,
                          drop_lowest_count, display_order
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "total_weight_pct": projected, "is_valid_100_pct": abs(projected - 100.0) < 0.01}


@academics_router.delete("/gradebook/categories/{category_id}")
async def delete_gradebook_category(
    category_id: UUID,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, campus_id::text FROM gradebook_categories WHERE id = CAST(:id AS uuid)"),
            {"id": str(category_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gradebook category not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])
    await db.execute(text("DELETE FROM gradebook_categories WHERE id = CAST(:id AS uuid)"), {"id": str(category_id)})
    await db.commit()
    return {"status": "deleted", "category_id": str(category_id)}


# ------------------------------------------------------------------
# 3. Gradebook Columns / Entries CRUD
# ------------------------------------------------------------------
@academics_router.get("/gradebook/entries")
async def list_gradebook_entries(
    subject_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    academic_term_id: UUID | None = None,
    section_id: UUID | None = None,
    category_id: UUID | None = None,
    current_user: AuthenticatedUser = Depends(_require_gradebook_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if subject_id:
        conds.append("ge.subject_id = CAST(:subj AS uuid)")
        params["subj"] = str(subject_id)
    if academic_year_id:
        conds.append("ge.academic_year_id = CAST(:ay AS uuid)")
        params["ay"] = str(academic_year_id)
    if academic_term_id:
        conds.append("(ge.academic_term_id IS NULL OR ge.academic_term_id = CAST(:tid AS uuid))")
        params["tid"] = str(academic_term_id)
    if section_id:
        conds.append("(ge.section_id IS NULL OR ge.section_id = CAST(:sec AS uuid))")
        params["sec"] = str(section_id)
    if category_id:
        conds.append("ge.category_id = CAST(:cat AS uuid)")
        params["cat"] = str(category_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ge.id::text AS id, ge.campus_id::text AS campus_id,
                       ge.category_id::text AS category_id,
                       gc.name_en AS category_name_en, gc.name_ar AS category_name_ar,
                       gc.weight_pct::float AS category_weight_pct,
                       ge.subject_id::text AS subject_id,
                       ge.academic_year_id::text AS academic_year_id,
                       ge.academic_term_id::text AS academic_term_id,
                       ge.section_id::text AS section_id,
                       ge.title_en, ge.title_ar, ge.max_score::float AS max_score,
                       ge.entry_date::text AS entry_date,
                       ge.exam_session_id::text AS exam_session_id,
                       ge.lms_assignment_id::text AS lms_assignment_id,
                       ge.is_published, ge.published_at::text AS published_at,
                       ge.is_locked, ge.locked_at::text AS locked_at,
                       ge.display_order
                FROM gradebook_entries ge
                JOIN gradebook_categories gc ON gc.id = ge.category_id
                WHERE {' AND '.join(conds)}
                ORDER BY gc.display_order ASC, ge.display_order ASC, ge.entry_date ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@academics_router.post("/gradebook/entries", status_code=status.HTTP_201_CREATED)
async def create_gradebook_entry(
    payload: GradebookEntryCreate,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cid = str(payload.campus_id) if payload.campus_id else current_user.campus_id
    if cid:
        assert_campus_access(current_user, cid)
    cat = (
        await db.execute(
            text("SELECT id::text FROM gradebook_categories WHERE id = CAST(:cat AS uuid)"),
            {"cat": str(payload.category_id)},
        )
    ).scalar_one_or_none()
    if not cat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gradebook category not found.")

    eid = str(uuid.uuid4())
    row = (
        await db.execute(
            text(
                """
                INSERT INTO gradebook_entries (
                    id, campus_id, category_id, subject_id, academic_year_id,
                    academic_term_id, section_id, title_en, title_ar, max_score,
                    entry_date, exam_session_id, lms_assignment_id, display_order, created_by
                )
                VALUES (
                    CAST(:id AS uuid), CAST(:cid AS uuid), CAST(:cat AS uuid),
                    CAST(:subj AS uuid), CAST(:ay AS uuid), CAST(:tid AS uuid),
                    CAST(:sec AS uuid), :ten, :tar, :ms,
                    :edate, CAST(:esid AS uuid), CAST(:laid AS uuid), :ord, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, category_id::text AS category_id,
                          subject_id::text AS subject_id, academic_year_id::text AS academic_year_id,
                          academic_term_id::text AS academic_term_id, section_id::text AS section_id,
                          title_en, title_ar, max_score::float AS max_score,
                          entry_date::text AS entry_date,
                          exam_session_id::text AS exam_session_id,
                          lms_assignment_id::text AS lms_assignment_id,
                          is_published, is_locked, display_order
                """
            ),
            {
                "id": eid,
                "cid": cid,
                "cat": str(payload.category_id),
                "subj": str(payload.subject_id),
                "ay": str(payload.academic_year_id),
                "tid": str(payload.academic_term_id) if payload.academic_term_id else None,
                "sec": str(payload.section_id) if payload.section_id else None,
                "ten": payload.title_en.strip(),
                "tar": payload.title_ar.strip(),
                "ms": Decimal(str(round(payload.max_score, 2))),
                "edate": payload.entry_date or date.today(),
                "esid": str(payload.exam_session_id) if payload.exam_session_id else None,
                "laid": str(payload.lms_assignment_id) if payload.lms_assignment_id else None,
                "ord": payload.display_order,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@academics_router.patch("/gradebook/entries/{entry_id}")
async def update_gradebook_entry(
    entry_id: UUID,
    payload: GradebookEntryUpdate,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, campus_id::text, is_locked FROM gradebook_entries WHERE id = CAST(:id AS uuid)"),
            {"id": str(entry_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gradebook entry not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])
    if existing["is_locked"] and payload.is_locked is not False:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Gradebook column is locked. Unlock before editing.")

    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"id": str(entry_id)}
    if payload.category_id is not None:
        sets.append("category_id = CAST(:cat AS uuid)")
        params["cat"] = str(payload.category_id)
    if payload.title_en is not None:
        sets.append("title_en = :ten")
        params["ten"] = payload.title_en.strip()
    if payload.title_ar is not None:
        sets.append("title_ar = :tar")
        params["tar"] = payload.title_ar.strip()
    if payload.max_score is not None:
        sets.append("max_score = :ms")
        params["ms"] = Decimal(str(round(payload.max_score, 2)))
    if payload.entry_date is not None:
        sets.append("entry_date = :edate")
        params["edate"] = payload.entry_date
    if payload.exam_session_id is not None:
        sets.append("exam_session_id = CAST(:esid AS uuid)")
        params["esid"] = str(payload.exam_session_id)
    if payload.lms_assignment_id is not None:
        sets.append("lms_assignment_id = CAST(:laid AS uuid)")
        params["laid"] = str(payload.lms_assignment_id)
    if payload.is_published is not None:
        sets.append("is_published = :pub")
        params["pub"] = payload.is_published
        sets.append("published_at = CASE WHEN :pub THEN NOW() ELSE NULL END")
    if payload.is_locked is not None:
        sets.append("is_locked = :lck")
        params["lck"] = payload.is_locked
        sets.append("locked_at = CASE WHEN :lck THEN NOW() ELSE NULL END")
        sets.append("locked_by = CASE WHEN :lck THEN CAST(:uid AS uuid) ELSE NULL END")
        params["uid"] = current_user.user_id
    if payload.display_order is not None:
        sets.append("display_order = :ord")
        params["ord"] = payload.display_order

    row = (
        await db.execute(
            text(
                f"""
                UPDATE gradebook_entries SET {', '.join(sets)}
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, category_id::text AS category_id,
                          title_en, title_ar, max_score::float AS max_score,
                          entry_date::text AS entry_date, is_published, is_locked
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@academics_router.delete("/gradebook/entries/{entry_id}")
async def delete_gradebook_entry(
    entry_id: UUID,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, campus_id::text, is_locked FROM gradebook_entries WHERE id = CAST(:id AS uuid)"),
            {"id": str(entry_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gradebook entry not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])
    if existing["is_locked"]:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot delete a locked gradebook column.")
    await db.execute(text("DELETE FROM gradebook_entries WHERE id = CAST(:id AS uuid)"), {"id": str(entry_id)})
    await db.commit()
    return {"status": "deleted", "entry_id": str(entry_id)}


# ------------------------------------------------------------------
# 4. Weighted Gradebook Spreadsheet Grid (Auto-Calc %, Letter, GPA, Rank)
# ------------------------------------------------------------------
@academics_router.get("/gradebook/grid")
async def get_weighted_gradebook_grid(
    subject_id: UUID = Query(...),
    academic_year_id: UUID = Query(...),
    section_id: UUID | None = None,
    academic_term_id: UUID | None = None,
    campus_id: UUID | None = None,
    grading_scale_id: UUID | None = None,
    current_user: AuthenticatedUser = Depends(_require_gradebook_read),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus, allowed_campuses = resolve_campus_scope(current_user, campus_id)

    scale = await _load_active_grading_scale(db, str(grading_scale_id) if grading_scale_id else None)
    scale_bands = list(scale.get("bands_json") or [])

    # Categories for subject/year(/term)
    cat_conds = [
        "subject_id = CAST(:subj AS uuid)",
        "academic_year_id = CAST(:ay AS uuid)",
    ]
    cat_params: dict[str, Any] = {"subj": str(subject_id), "ay": str(academic_year_id)}
    if academic_term_id:
        cat_conds.append("(academic_term_id IS NULL OR academic_term_id = CAST(:tid AS uuid))")
        cat_params["tid"] = str(academic_term_id)

    categories = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    f"""
                    SELECT id::text AS id, code, name_en, name_ar,
                           weight_pct::float AS weight_pct, drop_lowest_count, display_order
                    FROM gradebook_categories
                    WHERE {' AND '.join(cat_conds)}
                    ORDER BY display_order ASC, created_at ASC
                    """
                ),
                cat_params,
            )
        ).mappings().all()
    ]
    total_weight_pct = round(sum(float(c["weight_pct"]) for c in categories), 2)

    # Entries
    ent_conds = [
        "ge.subject_id = CAST(:subj AS uuid)",
        "ge.academic_year_id = CAST(:ay AS uuid)",
    ]
    ent_params: dict[str, Any] = {"subj": str(subject_id), "ay": str(academic_year_id)}
    if academic_term_id:
        ent_conds.append("(ge.academic_term_id IS NULL OR ge.academic_term_id = CAST(:tid AS uuid))")
        ent_params["tid"] = str(academic_term_id)
    if section_id:
        ent_conds.append("(ge.section_id IS NULL OR ge.section_id = CAST(:sec AS uuid))")
        ent_params["sec"] = str(section_id)

    entries = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    f"""
                    SELECT ge.id::text AS id, ge.category_id::text AS category_id,
                           ge.title_en, ge.title_ar, ge.max_score::float AS max_score,
                           ge.entry_date::text AS entry_date,
                           ge.exam_session_id::text AS exam_session_id,
                           ge.lms_assignment_id::text AS lms_assignment_id,
                           ge.is_published, ge.is_locked, ge.display_order
                    FROM gradebook_entries ge
                    JOIN gradebook_categories gc ON gc.id = ge.category_id
                    WHERE {' AND '.join(ent_conds)}
                    ORDER BY gc.display_order ASC, ge.display_order ASC, ge.entry_date ASC
                    """
                ),
                ent_params,
            )
        ).mappings().all()
    ]

    # Enrolled students in scope (strict Campus ABAC)
    st_conds = ["se.academic_year_id = CAST(:ay AS uuid)"]
    st_params: dict[str, Any] = {"ay": str(academic_year_id)}
    if section_id:
        st_conds.append("se.section_id = CAST(:sec AS uuid)")
        st_params["sec"] = str(section_id)
    if eff_campus is not None:
        st_conds.append("se.campus_id = CAST(:cid AS uuid)")
        st_params["cid"] = str(eff_campus)
    elif allowed_campuses is not None:
        if not allowed_campuses:
            st_conds.append("1=0")
        else:
            st_conds.append("se.campus_id = ANY(CAST(:acids AS uuid[]))")
            st_params["acids"] = [str(c) for c in allowed_campuses]

    students = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    f"""
                    SELECT DISTINCT ON (s.id)
                           s.id::text AS student_id, s.admission_no,
                           s.full_name_en, s.full_name_ar,
                           COALESCE(se.roll_number, '') AS roll_number,
                           se.section_id::text AS section_id,
                           sec.name_en AS section_name_en, sec.name_ar AS section_name_ar
                    FROM student_enrollments se
                    JOIN students s ON s.id = se.student_id
                    LEFT JOIN sections sec ON sec.id = se.section_id
                    WHERE {' AND '.join(st_conds)}
                    ORDER BY s.id, se.enrolled_at DESC
                    """
                ),
                st_params,
            )
        ).mappings().all()
    ]
    students.sort(key=lambda x: (x.get("roll_number") or "", x.get("full_name_en") or ""))

    # Load scores for entries
    entry_ids = [e["id"] for e in entries]
    scores_map: dict[tuple[str, str], dict[str, Any]] = {}
    if entry_ids:
        sc_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, entry_id::text AS entry_id, student_id::text AS student_id,
                           raw_score::float AS raw_score, excused, comment,
                           moderated_by::text AS moderated_by,
                           locked_at::text AS locked_at, source_type
                    FROM gradebook_scores
                    WHERE entry_id = ANY(CAST(:eids AS uuid[]))
                    """
                ),
                {"eids": entry_ids},
            )
        ).mappings().all()
        for sr in sc_rows:
            scores_map[(sr["student_id"], sr["entry_id"])] = dict(sr)

    entries_by_cat: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        entries_by_cat.setdefault(e["category_id"], []).append(e)

    # Calculate weighted %, letter grade, GPA per student
    student_rows: list[dict[str, Any]] = []
    for st in students:
        sid = st["student_id"]
        st_scores: dict[str, dict[str, Any]] = {}
        cat_avgs: dict[str, float | None] = {}
        weighted_num = 0.0
        active_weight = 0.0

        for cat in categories:
            cid_key = cat["id"]
            c_entries = entries_by_cat.get(cid_key, [])
            scored_pairs: list[tuple[float, float, float]] = []  # (pct, raw, max)
            for ent in c_entries:
                eid = ent["id"]
                sc = scores_map.get((sid, eid))
                if sc:
                    st_scores[eid] = sc
                    if not sc["excused"] and sc["raw_score"] is not None:
                        ms = float(ent["max_score"])
                        rs = float(sc["raw_score"])
                        scored_pairs.append(((rs / ms) * 100.0 if ms > 0 else 0.0, rs, ms))

            drop_n = int(cat.get("drop_lowest_count") or 0)
            if drop_n > 0 and len(scored_pairs) > drop_n:
                scored_pairs.sort(key=lambda t: t[0])
                scored_pairs = scored_pairs[drop_n:]

            if scored_pairs:
                sum_r = sum(t[1] for t in scored_pairs)
                sum_m = sum(t[2] for t in scored_pairs)
                c_pct = round((sum_r / sum_m) * 100.0, 2) if sum_m > 0 else 0.0
                cat_avgs[cid_key] = c_pct
                w = float(cat["weight_pct"])
                weighted_num += c_pct * w
                active_weight += w
            else:
                cat_avgs[cid_key] = None

        weighted_pct = round(weighted_num / active_weight, 2) if active_weight > 0 else 0.0
        letter, gpa = resolve_grade_from_scale(weighted_pct, scale_bands) if active_weight > 0 else ("—", 0.0)
        student_rows.append(
            {
                **st,
                "scores": st_scores,
                "category_averages": cat_avgs,
                "active_weight_pct": round(active_weight, 2),
                "weighted_percentage": weighted_pct,
                "letter_grade": letter,
                "gpa_points": gpa,
                "class_rank": None,
            }
        )

    # Standard competition rank (1, 2, 2, 4...) among students who have at least one score
    ranked_vals = sorted(
        [r["weighted_percentage"] for r in student_rows if r["active_weight_pct"] > 0],
        reverse=True,
    )
    rank_map: dict[float, int] = {}
    for idx_r, v in enumerate(ranked_vals, start=1):
        rank_map.setdefault(v, idx_r)
    for r in student_rows:
        if r["active_weight_pct"] > 0:
            r["class_rank"] = rank_map.get(r["weighted_percentage"])

    # Syncable Online Exam Sessions & LMS Assignments for this subject
    exam_sources = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id, s.exam_code, s.title_en, s.title_ar,
                           s.grading_category_id::text AS grading_category_id,
                           (SELECT COUNT(*) FROM exam_attempts a
                            WHERE a.session_id = s.id AND a.status IN ('SUBMITTED','AUTO_SUBMITTED','GRADED'))::int AS graded_count
                    FROM remote_exam_sessions s
                    WHERE s.subject_id = CAST(:subj AS uuid)
                    ORDER BY s.created_at DESC
                    LIMIT 50
                    """
                ),
                {"subj": str(subject_id)},
            )
        ).mappings().all()
    ]
    lms_sources = [
        dict(r)
        for r in (
            await db.execute(
                text(
                    """
                    SELECT a.id::text AS id, a.title_en, a.title_ar,
                           a.max_score::float AS max_score,
                           c.code AS course_code,
                           (SELECT COUNT(*) FROM lms_assignment_submissions sub
                            WHERE sub.assignment_id = a.id AND COALESCE(sub.final_score, sub.raw_score) IS NOT NULL)::int AS graded_count
                    FROM lms_assignments a
                    JOIN lms_courses c ON c.id = a.course_id
                    WHERE c.subject_id = CAST(:subj AS uuid)
                    ORDER BY a.created_at DESC
                    LIMIT 50
                    """
                ),
                {"subj": str(subject_id)},
            )
        ).mappings().all()
    ]

    return {
        "subject_id": str(subject_id),
        "academic_year_id": str(academic_year_id),
        "academic_term_id": str(academic_term_id) if academic_term_id else None,
        "section_id": str(section_id) if section_id else None,
        "grading_scale": scale,
        "categories": categories,
        "total_weight_pct": total_weight_pct,
        "is_valid_100_pct": abs(total_weight_pct - 100.0) < 0.01,
        "entries": entries,
        "students": student_rows,
        "available_exam_sessions": exam_sources,
        "available_lms_assignments": lms_sources,
    }


# ------------------------------------------------------------------
# 5. Bulk Score Upsert, Auto-Sync from Exam/LMS, Lock & Publish
# ------------------------------------------------------------------
@academics_router.post("/gradebook/scores/bulk")
async def bulk_upsert_gradebook_scores(
    payload: GradebookBulkScoresRequest,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    entry_ids = list({str(item.entry_id) for item in payload.items})
    erows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id,
                       max_score::float AS max_score, is_locked
                FROM gradebook_entries
                WHERE id = ANY(CAST(:eids AS uuid[]))
                """
            ),
            {"eids": entry_ids},
        )
    ).mappings().all()
    entry_map = {r["id"]: dict(r) for r in erows}

    saved = 0
    for item in payload.items:
        eid = str(item.entry_id)
        ent = entry_map.get(eid)
        if not ent:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Gradebook entry '{eid}' not found.")
        if ent["campus_id"]:
            assert_campus_access(current_user, ent["campus_id"])
        if ent["is_locked"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Gradebook column '{eid}' is locked for moderation and cannot be modified.",
            )
        if item.raw_score is not None and float(item.raw_score) > float(ent["max_score"]):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"raw_score ({item.raw_score}) exceeds column max_score ({ent['max_score']}).",
            )

        await db.execute(
            text(
                """
                INSERT INTO gradebook_scores (
                    id, entry_id, student_id, raw_score, excused, comment,
                    source_type, updated_by, updated_at
                )
                VALUES (
                    CAST(:id AS uuid), CAST(:eid AS uuid), CAST(:sid AS uuid),
                    :rs, :ex, :cmt, 'MANUAL', CAST(:uid AS uuid), NOW()
                )
                ON CONFLICT (entry_id, student_id) DO UPDATE SET
                    raw_score = EXCLUDED.raw_score,
                    excused = EXCLUDED.excused,
                    comment = EXCLUDED.comment,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                WHERE gradebook_scores.locked_at IS NULL
                """
            ),
            {
                "id": str(uuid.uuid4()),
                "eid": eid,
                "sid": str(item.student_id),
                "rs": Decimal(str(round(item.raw_score, 2))) if item.raw_score is not None else None,
                "ex": item.excused,
                "cmt": item.comment,
                "uid": current_user.user_id,
            },
        )
        saved += 1

    await db.commit()
    return {"saved_count": saved}


@academics_router.post("/gradebook/sync-source")
async def sync_scores_from_exam_or_lms(
    payload: GradebookSyncSourceRequest,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """One-click sync of student scores from an Online Exam session or LMS Assignment into Gradebook."""
    entry_row = None
    if payload.entry_id:
        entry_row = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, campus_id::text AS campus_id,
                           max_score::float AS max_score, is_locked,
                           exam_session_id::text AS exam_session_id,
                           lms_assignment_id::text AS lms_assignment_id
                    FROM gradebook_entries
                    WHERE id = CAST(:eid AS uuid)
                    """
                ),
                {"eid": str(payload.entry_id)},
            )
        ).mappings().first()
        if not entry_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gradebook entry not found.")
        if entry_row["campus_id"]:
            assert_campus_access(current_user, entry_row["campus_id"])
        if entry_row["is_locked"]:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Gradebook column is locked.")

    source_type = payload.source_type
    source_id = str(payload.source_id) if payload.source_id else None
    if entry_row and not source_id:
        if entry_row["exam_session_id"]:
            source_type = "REMOTE_EXAM"
            source_id = entry_row["exam_session_id"]
        elif entry_row["lms_assignment_id"]:
            source_type = "LMS_ASSIGNMENT"
            source_id = entry_row["lms_assignment_id"]

    if not source_type or not source_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either a linked entry_id or (source_type + source_id).",
        )

    # Auto-create or resolve Gradebook Entry if entry_id was omitted
    target_entry_id = entry_row["id"] if entry_row else None
    target_max_score = float(entry_row["max_score"]) if entry_row else 100.0

    if not target_entry_id:
        if source_type == "REMOTE_EXAM":
            existing_ent = (
                await db.execute(
                    text("SELECT id::text, max_score::float AS max_score, is_locked FROM gradebook_entries WHERE exam_session_id = CAST(:sid AS uuid) LIMIT 1"),
                    {"sid": source_id},
                )
            ).mappings().first()
        else:
            existing_ent = (
                await db.execute(
                    text("SELECT id::text, max_score::float AS max_score, is_locked FROM gradebook_entries WHERE lms_assignment_id = CAST(:sid AS uuid) LIMIT 1"),
                    {"sid": source_id},
                )
            ).mappings().first()

        if existing_ent:
            if existing_ent["is_locked"]:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Linked gradebook column is locked.")
            target_entry_id = existing_ent["id"]
            target_max_score = float(existing_ent["max_score"])
        else:
            # Resolve metadata from exam session or LMS assignment
            if source_type == "REMOTE_EXAM":
                src_meta = (
                    await db.execute(
                        text(
                            """
                            SELECT s.id::text, s.campus_id::text, s.subject_id::text, s.section_id::text,
                                   s.grading_category_id::text, s.title_en, s.title_ar,
                                   COALESCE(t.total_marks, 100.0)::float AS max_score
                            FROM remote_exam_sessions s
                            LEFT JOIN exam_templates t ON t.id = s.template_id
                            WHERE s.id = CAST(:sid AS uuid)
                            """
                        ),
                        {"sid": source_id},
                    )
                ).mappings().first()
                if not src_meta:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Online exam session not found.")
                resolved_cat = str(payload.category_id) if payload.category_id else src_meta["grading_category_id"]
                resolved_subj = str(payload.subject_id) if payload.subject_id else src_meta["subject_id"]
                resolved_sec = str(payload.section_id) if payload.section_id else src_meta["section_id"]
                resolved_cid = str(payload.campus_id) if payload.campus_id else (src_meta["campus_id"] or current_user.campus_id)
                title_en, title_ar = src_meta["title_en"], src_meta["title_ar"]
                target_max_score = max(1.0, float(src_meta["max_score"] or 100.0))
            else:
                src_meta = (
                    await db.execute(
                        text(
                            """
                            SELECT a.id::text, a.title_en, a.title_ar, a.max_score::float AS max_score,
                                   c.campus_id::text, c.subject_id::text, c.section_id::text,
                                   c.academic_year_id::text, c.academic_term_id::text
                            FROM lms_assignments a
                            JOIN lms_courses c ON c.id = a.course_id
                            WHERE a.id = CAST(:sid AS uuid)
                            """
                        ),
                        {"sid": source_id},
                    )
                ).mappings().first()
                if not src_meta:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="LMS assignment not found.")
                resolved_cat = str(payload.category_id) if payload.category_id else None
                resolved_subj = str(payload.subject_id) if payload.subject_id else src_meta["subject_id"]
                resolved_sec = str(payload.section_id) if payload.section_id else src_meta["section_id"]
                resolved_cid = str(payload.campus_id) if payload.campus_id else (src_meta["campus_id"] or current_user.campus_id)
                title_en, title_ar = src_meta["title_en"], src_meta["title_ar"]
                target_max_score = max(1.0, float(src_meta["max_score"] or 100.0))

            if resolved_cid:
                assert_campus_access(current_user, resolved_cid)

            resolved_ay = str(payload.academic_year_id) if payload.academic_year_id else None
            if not resolved_ay:
                resolved_ay = (
                    await db.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1"))
                ).scalar_one_or_none()
            if not resolved_cat and resolved_subj and resolved_ay:
                resolved_cat = (
                    await db.execute(
                        text(
                            """
                            SELECT id::text FROM gradebook_categories
                            WHERE subject_id = CAST(:subj AS uuid) AND academic_year_id = CAST(:ay AS uuid)
                            ORDER BY display_order ASC LIMIT 1
                            """
                        ),
                        {"subj": resolved_subj, "ay": resolved_ay},
                    )
                ).scalar_one_or_none()
            if not resolved_cat or not resolved_subj or not resolved_ay:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Create at least one Gradebook Category for this subject & academic year before syncing.",
                )

            target_entry_id = str(uuid.uuid4())
            await db.execute(
                text(
                    """
                    INSERT INTO gradebook_entries (
                        id, campus_id, category_id, subject_id, academic_year_id,
                        academic_term_id, section_id, title_en, title_ar, max_score,
                        exam_session_id, lms_assignment_id, created_by
                    )
                    VALUES (
                        CAST(:id AS uuid), CAST(:cid AS uuid), CAST(:cat AS uuid),
                        CAST(:subj AS uuid), CAST(:ay AS uuid), CAST(:tid AS uuid),
                        CAST(:sec AS uuid), :ten, :tar, :ms,
                        CAST(:esid AS uuid), CAST(:laid AS uuid), CAST(:uid AS uuid)
                    )
                    """
                ),
                {
                    "id": target_entry_id,
                    "cid": resolved_cid,
                    "cat": resolved_cat,
                    "subj": resolved_subj,
                    "ay": resolved_ay,
                    "tid": str(payload.academic_term_id) if payload.academic_term_id else None,
                    "sec": resolved_sec,
                    "ten": title_en[:220],
                    "tar": title_ar[:220],
                    "ms": Decimal(str(round(target_max_score, 2))),
                    "esid": source_id if source_type == "REMOTE_EXAM" else None,
                    "laid": source_id if source_type == "LMS_ASSIGNMENT" else None,
                    "uid": current_user.user_id,
                },
            )

    synced_count = 0
    if source_type == "REMOTE_EXAM":
        attempts = (
            await db.execute(
                text(
                    """
                    SELECT DISTINCT ON (student_id)
                           id::text AS ref_id, student_id::text AS student_id,
                           total_score::float AS score, max_score::float AS src_max
                    FROM exam_attempts
                    WHERE session_id = CAST(:sid AS uuid)
                      AND status IN ('SUBMITTED', 'AUTO_SUBMITTED', 'GRADED')
                    ORDER BY student_id, attempt_no DESC
                    """
                ),
                {"sid": source_id},
            )
        ).mappings().all()
        for a in attempts:
            src_max = float(a["src_max"] or target_max_score)
            scaled = (float(a["score"]) / src_max) * target_max_score if src_max > 0 else float(a["score"])
            scaled = round(min(target_max_score, max(0.0, scaled)), 2)
            await db.execute(
                text(
                    """
                    INSERT INTO gradebook_scores (
                        id, entry_id, student_id, raw_score, excused,
                        source_type, source_ref_id, updated_by, updated_at
                    )
                    VALUES (
                        CAST(:id AS uuid), CAST(:eid AS uuid), CAST(:stid AS uuid),
                        :rs, FALSE, 'REMOTE_EXAM', CAST(:ref AS uuid), CAST(:uid AS uuid), NOW()
                    )
                    ON CONFLICT (entry_id, student_id) DO UPDATE SET
                        raw_score = EXCLUDED.raw_score,
                        source_type = 'REMOTE_EXAM',
                        source_ref_id = EXCLUDED.source_ref_id,
                        updated_by = EXCLUDED.updated_by,
                        updated_at = NOW()
                    WHERE gradebook_scores.locked_at IS NULL
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "eid": target_entry_id,
                    "stid": a["student_id"],
                    "rs": Decimal(str(scaled)),
                    "ref": a["ref_id"],
                    "uid": current_user.user_id,
                },
            )
            await db.execute(
                text("UPDATE exam_attempts SET gradebook_synced_at = NOW(), updated_at = NOW() WHERE id = CAST(:aid AS uuid)"),
                {"aid": a["ref_id"]},
            )
            synced_count += 1
    else:
        subs = (
            await db.execute(
                text(
                    """
                    SELECT DISTINCT ON (sub.student_id)
                           sub.id::text AS ref_id, sub.student_id::text AS student_id,
                           COALESCE(sub.final_score, sub.raw_score)::float AS score, a.max_score::float AS src_max
                    FROM lms_assignment_submissions sub
                    JOIN lms_assignments a ON a.id = sub.assignment_id
                    WHERE sub.assignment_id = CAST(:aid AS uuid)
                      AND COALESCE(sub.final_score, sub.raw_score) IS NOT NULL
                    ORDER BY sub.student_id, sub.version_number DESC
                    """
                ),
                {"aid": source_id},
            )
        ).mappings().all()
        for s_row in subs:
            src_max = float(s_row["src_max"] or target_max_score)
            scaled = (float(s_row["score"]) / src_max) * target_max_score if src_max > 0 else float(s_row["score"])
            scaled = round(min(target_max_score, max(0.0, scaled)), 2)
            await db.execute(
                text(
                    """
                    INSERT INTO gradebook_scores (
                        id, entry_id, student_id, raw_score, excused,
                        source_type, source_ref_id, updated_by, updated_at
                    )
                    VALUES (
                        CAST(:id AS uuid), CAST(:eid AS uuid), CAST(:stid AS uuid),
                        :rs, FALSE, 'LMS_ASSIGNMENT', CAST(:ref AS uuid), CAST(:uid AS uuid), NOW()
                    )
                    ON CONFLICT (entry_id, student_id) DO UPDATE SET
                        raw_score = EXCLUDED.raw_score,
                        source_type = 'LMS_ASSIGNMENT',
                        source_ref_id = EXCLUDED.source_ref_id,
                        updated_by = EXCLUDED.updated_by,
                        updated_at = NOW()
                    WHERE gradebook_scores.locked_at IS NULL
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "eid": target_entry_id,
                    "stid": s_row["student_id"],
                    "rs": Decimal(str(scaled)),
                    "ref": s_row["ref_id"],
                    "uid": current_user.user_id,
                },
            )
            synced_count += 1

    await db.commit()
    return {
        "entry_id": target_entry_id,
        "source_type": source_type,
        "source_id": source_id,
        "synced_count": synced_count,
    }


@academics_router.post("/gradebook/moderate-lock")
async def moderate_lock_gradebook(
    payload: GradebookModerateLockRequest,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {"lck": payload.lock, "uid": current_user.user_id}
    if payload.entry_ids:
        conds.append("id = ANY(CAST(:eids AS uuid[]))")
        params["eids"] = [str(x) for x in payload.entry_ids]
    else:
        if not payload.subject_id or not payload.academic_year_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide entry_ids or (subject_id + academic_year_id).")
        conds.append("subject_id = CAST(:subj AS uuid) AND academic_year_id = CAST(:ay AS uuid)")
        params["subj"] = str(payload.subject_id)
        params["ay"] = str(payload.academic_year_id)
        if payload.section_id:
            conds.append("(section_id IS NULL OR section_id = CAST(:sec AS uuid))")
            params["sec"] = str(payload.section_id)

    res = await db.execute(
        text(
            f"""
            UPDATE gradebook_entries
            SET is_locked = :lck,
                locked_at = CASE WHEN :lck THEN NOW() ELSE NULL END,
                locked_by = CASE WHEN :lck THEN CAST(:uid AS uuid) ELSE NULL END,
                updated_at = NOW()
            WHERE {' AND '.join(conds)}
            RETURNING id::text
            """
        ),
        params,
    )
    affected_ids = [r[0] for r in res.fetchall()]
    if affected_ids:
        await db.execute(
            text(
                """
                UPDATE gradebook_scores
                SET moderated_by = CASE WHEN :lck THEN CAST(:uid AS uuid) ELSE moderated_by END,
                    moderated_at = CASE WHEN :lck THEN NOW() ELSE moderated_at END,
                    locked_at = CASE WHEN :lck THEN NOW() ELSE NULL END,
                    updated_at = NOW()
                WHERE entry_id = ANY(CAST(:eids AS uuid[]))
                """
            ),
            {"lck": payload.lock, "uid": current_user.user_id, "eids": affected_ids},
        )
    await db.commit()
    return {"locked": payload.lock, "affected_entry_count": len(affected_ids)}


@academics_router.post("/gradebook/publish")
async def publish_gradebook_to_portal(
    payload: GradebookPublishRequest,
    current_user: AuthenticatedUser = Depends(_require_gradebook_write),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {"pub": payload.publish}
    if payload.entry_ids:
        conds.append("id = ANY(CAST(:eids AS uuid[]))")
        params["eids"] = [str(x) for x in payload.entry_ids]
    else:
        if not payload.subject_id or not payload.academic_year_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide entry_ids or (subject_id + academic_year_id).")
        conds.append("subject_id = CAST(:subj AS uuid) AND academic_year_id = CAST(:ay AS uuid)")
        params["subj"] = str(payload.subject_id)
        params["ay"] = str(payload.academic_year_id)
        if payload.section_id:
            conds.append("(section_id IS NULL OR section_id = CAST(:sec AS uuid))")
            params["sec"] = str(payload.section_id)

    res = await db.execute(
        text(
            f"""
            UPDATE gradebook_entries
            SET is_published = :pub,
                published_at = CASE WHEN :pub THEN NOW() ELSE NULL END,
                updated_at = NOW()
            WHERE {' AND '.join(conds)}
            RETURNING id::text
            """
        ),
        params,
    )
    affected_ids = [r[0] for r in res.fetchall()]
    await db.commit()
    return {"published": payload.publish, "affected_entry_count": len(affected_ids)}


@academics_router.get("/gradebook/portal/student/{student_id}")
async def get_portal_student_weighted_gradebook(
    student_id: UUID,
    academic_year_id: UUID | None = None,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns published Weighted Gradebook breakdown for a student (Parent/Student Portal safe)."""
    roles = {r.strip().upper() for r in (current_user.roles or [])}
    is_staff = bool(roles - {"STUDENT", "PARENT"}) or "*" in set(current_user.permissions or [])
    if not is_staff:
        if "STUDENT" in roles:
            own_id = (
                await db.execute(
                    text("SELECT id::text FROM students WHERE user_id = CAST(:uid AS uuid) LIMIT 1"),
                    {"uid": current_user.user_id},
                )
            ).scalar_one_or_none()
            if str(own_id) != str(student_id):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-student access forbidden.")
        elif "PARENT" in roles:
            linked = (
                await db.execute(
                    text(
                        """
                        SELECT 1 FROM student_guardians sg
                        JOIN guardians g ON g.id = sg.guardian_id
                        WHERE g.user_id = CAST(:uid AS uuid) AND sg.student_id = CAST(:sid AS uuid)
                        LIMIT 1
                        """
                    ),
                    {"uid": current_user.user_id, "sid": str(student_id)},
                )
            ).scalar_one_or_none()
            if not linked:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-student access forbidden.")
        else:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden.")

    ay_id = str(academic_year_id) if academic_year_id else (
        await db.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1"))
    ).scalar_one_or_none()
    if not ay_id:
        return {"student_id": str(student_id), "subjects": [], "overall_percentage": 0.0, "overall_gpa": 0.0, "overall_letter": "—"}

    scale = await _load_active_grading_scale(db)
    scale_bands = list(scale.get("bands_json") or [])

    rows = (
        await db.execute(
            text(
                """
                SELECT sc.id::text AS subject_id, sc.code AS subject_code,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       sc.credit_hours::float AS credit_hours,
                       gc.id::text AS category_id, gc.name_en AS cat_en, gc.name_ar AS cat_ar,
                       gc.weight_pct::float AS weight_pct,
                       ge.id::text AS entry_id, ge.title_en AS entry_en, ge.title_ar AS entry_ar,
                       ge.max_score::float AS max_score, ge.entry_date::text AS entry_date,
                       gs.raw_score::float AS raw_score, gs.excused, gs.comment
                FROM gradebook_scores gs
                JOIN gradebook_entries ge ON ge.id = gs.entry_id
                JOIN gradebook_categories gc ON gc.id = ge.category_id
                JOIN subjects_courses sc ON sc.id = ge.subject_id
                WHERE gs.student_id = CAST(:sid AS uuid)
                  AND ge.academic_year_id = CAST(:ay AS uuid)
                  AND ge.is_published = TRUE
                ORDER BY sc.code ASC, gc.display_order ASC, ge.entry_date ASC
                """
            ),
            {"sid": str(student_id), "ay": ay_id},
        )
    ).mappings().all()

    by_subj: dict[str, dict[str, Any]] = {}
    for r in rows:
        sb = by_subj.setdefault(
            r["subject_id"],
            {
                "subject_id": r["subject_id"],
                "subject_code": r["subject_code"],
                "subject_name_en": r["subject_name_en"],
                "subject_name_ar": r["subject_name_ar"],
                "credit_hours": float(r["credit_hours"] or 1.0),
                "categories": {},
            },
        )
        cat = sb["categories"].setdefault(
            r["category_id"],
            {
                "category_id": r["category_id"],
                "name_en": r["cat_en"],
                "name_ar": r["cat_ar"],
                "weight_pct": float(r["weight_pct"]),
                "entries": [],
                "sum_raw": 0.0,
                "sum_max": 0.0,
            },
        )
        cat["entries"].append(
            {
                "entry_id": r["entry_id"],
                "title_en": r["entry_en"],
                "title_ar": r["entry_ar"],
                "raw_score": r["raw_score"],
                "max_score": r["max_score"],
                "excused": r["excused"],
                "comment": r["comment"],
                "entry_date": r["entry_date"],
            }
        )
        if not r["excused"] and r["raw_score"] is not None:
            cat["sum_raw"] += float(r["raw_score"])
            cat["sum_max"] += float(r["max_score"])

    subjects_out: list[dict[str, Any]] = []
    tot_w_pct = 0.0
    tot_gpa = 0.0
    tot_cred = 0.0
    for sb in by_subj.values():
        w_num = 0.0
        act_w = 0.0
        cat_list = []
        for cat in sb["categories"].values():
            c_pct = round((cat["sum_raw"] / cat["sum_max"]) * 100.0, 2) if cat["sum_max"] > 0 else None
            if c_pct is not None:
                w_num += c_pct * cat["weight_pct"]
                act_w += cat["weight_pct"]
            cat_list.append(
                {
                    "category_id": cat["category_id"],
                    "name_en": cat["name_en"],
                    "name_ar": cat["name_ar"],
                    "weight_pct": cat["weight_pct"],
                    "average_pct": c_pct,
                    "entries": cat["entries"],
                }
            )
        subj_pct = round(w_num / act_w, 2) if act_w > 0 else 0.0
        letter, gpa = resolve_grade_from_scale(subj_pct, scale_bands) if act_w > 0 else ("—", 0.0)
        cred = sb["credit_hours"]
        if act_w > 0:
            tot_w_pct += subj_pct * cred
            tot_gpa += gpa * cred
            tot_cred += cred
        subjects_out.append(
            {
                "subject_id": sb["subject_id"],
                "subject_code": sb["subject_code"],
                "subject_name_en": sb["subject_name_en"],
                "subject_name_ar": sb["subject_name_ar"],
                "credit_hours": cred,
                "weighted_percentage": subj_pct,
                "letter_grade": letter,
                "gpa_points": gpa,
                "categories": cat_list,
            }
        )

    overall_pct = round(tot_w_pct / tot_cred, 2) if tot_cred > 0 else 0.0
    overall_gpa = round(tot_gpa / tot_cred, 2) if tot_cred > 0 else 0.0
    overall_letter, _ = resolve_grade_from_scale(overall_pct, scale_bands) if tot_cred > 0 else ("—", 0.0)

    return {
        "student_id": str(student_id),
        "academic_year_id": ay_id,
        "grading_scale": {"code": scale["code"], "name_en": scale["name_en"], "name_ar": scale["name_ar"]},
        "subjects": subjects_out,
        "overall_percentage": overall_pct,
        "overall_gpa": overall_gpa,
        "overall_letter": overall_letter,
    }


# ------------------------------------------------------------------
# Phase S2: University Credit-Hour Transcript Summary & Branded PDF
# ------------------------------------------------------------------
async def _assert_student_read_access(
    db: AsyncSession,
    current_user: AuthenticatedUser,
    student_id: UUID,
    *,
    staff_permissions: tuple[str, ...] = ("academics.reports.read", "academics.gradebook.read", "sis.students.read"),
) -> dict[str, Any]:
    st_row = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.admission_no, s.full_name_en, s.full_name_ar,
                       s.user_id::text AS user_id, s.status,
                       se.campus_id::text AS campus_id,
                       se.program_grade_id::text AS program_grade_id,
                       se.section_id::text AS section_id,
                       se.academic_year_id::text AS academic_year_id,
                       pg.code AS program_code, pg.name_en AS program_en, pg.name_ar AS program_ar,
                       pg.required_credit_hours::float AS required_credit_hours,
                       sec.name_en AS section_en, sec.name_ar AS section_ar,
                       c.name_en AS campus_en, c.name_ar AS campus_ar
                FROM students s
                LEFT JOIN student_enrollments se
                  ON se.student_id = s.id AND se.enrollment_status IN ('ENROLLED', 'PROMOTED', 'GRADUATED')
                LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                LEFT JOIN sections sec ON sec.id = se.section_id
                LEFT JOIN campuses c ON c.id = se.campus_id
                WHERE s.id = CAST(:sid AS uuid)
                ORDER BY se.enrolled_at DESC NULLS LAST
                LIMIT 1
                """
            ),
            {"sid": str(student_id)},
        )
    ).mappings().first()
    if not st_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found.")

    roles = {r.strip().upper() for r in (current_user.roles or [])}
    is_staff_perm = any(has_permission(current_user.permissions, p) for p in staff_permissions)
    if is_staff_perm:
        if st_row["campus_id"]:
            assert_campus_access(current_user, st_row["campus_id"])
        return dict(st_row)

    if "STUDENT" in roles and str(st_row["user_id"] or "") == str(current_user.user_id):
        return dict(st_row)

    if "PARENT" in roles:
        linked = (
            await db.execute(
                text(
                    """
                    SELECT 1 FROM student_guardians sg
                    JOIN guardians g ON g.id = sg.guardian_id
                    WHERE g.user_id = CAST(:uid AS uuid) AND sg.student_id = CAST(:sid AS uuid)
                    LIMIT 1
                    """
                ),
                {"uid": current_user.user_id, "sid": str(student_id)},
            )
        ).scalar_one_or_none()
        if linked:
            return dict(st_row)

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access to this student record is forbidden.")


async def _build_university_transcript_data(
    db: AsyncSession,
    *,
    student: dict[str, Any],
    academic_year_id: UUID | None = None,
    include_unpublished: bool = True,
) -> dict[str, Any]:
    scale = await _load_active_grading_scale(db)
    bands = list(scale.get("bands_json") or [])
    sid = student["id"]

    # 1. Pull weighted gradebook scores across courses
    gb_cond = "gs.student_id = CAST(:sid AS uuid)"
    params: dict[str, Any] = {"sid": sid}
    if academic_year_id:
        gb_cond += " AND ge.academic_year_id = CAST(:ay AS uuid)"
        params["ay"] = str(academic_year_id)
    if not include_unpublished:
        gb_cond += " AND ge.is_published = TRUE"

    gb_rows = (
        await db.execute(
            text(
                f"""
                SELECT sc.id::text AS subject_id, sc.code AS course_code,
                       sc.name_en AS course_name_en, sc.name_ar AS course_name_ar,
                       COALESCE(sc.credit_hours, 3.0)::float AS credit_hours,
                       COALESCE(sc.pass_mark, 60.0)::float AS pass_mark,
                       ay.code AS year_code, ay.name_en AS year_en, ay.name_ar AS year_ar,
                       gc.id::text AS category_id, gc.weight_pct::float AS weight_pct,
                       ge.max_score::float AS max_score,
                       gs.raw_score::float AS raw_score, gs.excused
                FROM gradebook_scores gs
                JOIN gradebook_entries ge ON ge.id = gs.entry_id
                JOIN gradebook_categories gc ON gc.id = ge.category_id
                JOIN subjects_courses sc ON sc.id = ge.subject_id
                LEFT JOIN academic_years ay ON ay.id = ge.academic_year_id
                WHERE {gb_cond}
                ORDER BY ay.start_date ASC NULLS LAST, sc.code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    courses_map: dict[str, dict[str, Any]] = {}
    for r in gb_rows:
        key = f"{r['year_code'] or 'CUR'}::{r['subject_id']}"
        c = courses_map.setdefault(
            key,
            {
                "subject_id": r["subject_id"],
                "course_code": r["course_code"],
                "course_name_en": r["course_name_en"],
                "course_name_ar": r["course_name_ar"],
                "credit_hours": float(r["credit_hours"] or 3.0),
                "pass_mark": float(r["pass_mark"] or 60.0),
                "year_code": r["year_code"] or "",
                "year_en": r["year_en"] or "",
                "year_ar": r["year_ar"] or "",
                "cats": {},
            },
        )
        cat = c["cats"].setdefault(
            r["category_id"],
            {"weight": float(r["weight_pct"]), "raw": 0.0, "max": 0.0},
        )
        if not r["excused"] and r["raw_score"] is not None:
            cat["raw"] += float(r["raw_score"])
            cat["max"] += float(r["max_score"])

    # 2. Fallback / supplement with legacy exam_results for courses not already graded in gradebook
    ex_cond = "er.student_id = CAST(:sid AS uuid)"
    ex_params: dict[str, Any] = {"sid": sid}
    if academic_year_id:
        ex_cond += " AND at.academic_year_id = CAST(:ay AS uuid)"
        ex_params["ay"] = str(academic_year_id)

    ex_rows = (
        await db.execute(
            text(
                f"""
                SELECT sc.id::text AS subject_id, sc.code AS course_code,
                       sc.name_en AS course_name_en, sc.name_ar AS course_name_ar,
                       COALESCE(sc.credit_hours, 3.0)::float AS credit_hours,
                       COALESCE(sc.pass_mark, 60.0)::float AS pass_mark,
                       ay.code AS year_code, ay.name_en AS year_en, ay.name_ar AS year_ar,
                       SUM(COALESCE(er.marks_obtained, 0))::float AS sum_raw,
                       SUM(COALESCE(e.max_marks, 100))::float AS sum_max
                FROM exam_results er
                JOIN exams e ON e.id = er.exam_id
                JOIN subjects_courses sc ON sc.id = e.subject_id
                LEFT JOIN academic_terms at ON at.id = e.academic_term_id
                LEFT JOIN academic_years ay ON ay.id = at.academic_year_id
                WHERE {ex_cond}
                GROUP BY sc.id, sc.code, sc.name_en, sc.name_ar, sc.credit_hours, sc.pass_mark,
                         ay.code, ay.name_en, ay.name_ar
                ORDER BY ay.code ASC NULLS LAST, sc.code ASC
                """
            ),
            ex_params,
        )
    ).mappings().all()

    for r in ex_rows:
        key = f"{r['year_code'] or 'CUR'}::{r['subject_id']}"
        if key in courses_map:
            continue
        courses_map[key] = {
            "subject_id": r["subject_id"],
            "course_code": r["course_code"],
            "course_name_en": r["course_name_en"],
            "course_name_ar": r["course_name_ar"],
            "credit_hours": float(r["credit_hours"] or 3.0),
            "pass_mark": float(r["pass_mark"] or 60.0),
            "year_code": r["year_code"] or "",
            "year_en": r["year_en"] or "",
            "year_ar": r["year_ar"] or "",
            "cats": {"exam": {"weight": 100.0, "raw": float(r["sum_raw"] or 0.0), "max": float(r["sum_max"] or 0.0)}},
        }

    # 3. Include currently enrolled program subjects with 0 scores (in-progress registered credits)
    prog_id = student.get("program_grade_id")
    if prog_id:
        prog_subjs = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS subject_id, code AS course_code,
                           name_en AS course_name_en, name_ar AS course_name_ar,
                           COALESCE(credit_hours, 3.0)::float AS credit_hours,
                           COALESCE(pass_mark, 60.0)::float AS pass_mark
                    FROM subjects_courses
                    WHERE program_grade_id = CAST(:pid AS uuid)
                    ORDER BY code ASC
                    """
                ),
                {"pid": prog_id},
            )
        ).mappings().all()
        existing_sids = {v["subject_id"] for v in courses_map.values()}
        for ps in prog_subjs:
            if ps["subject_id"] in existing_sids:
                continue
            courses_map[f"REG::{ps['subject_id']}"] = {
                "subject_id": ps["subject_id"],
                "course_code": ps["course_code"],
                "course_name_en": ps["course_name_en"],
                "course_name_ar": ps["course_name_ar"],
                "credit_hours": float(ps["credit_hours"] or 3.0),
                "pass_mark": float(ps["pass_mark"] or 60.0),
                "year_code": "",
                "year_en": "In Progress",
                "year_ar": "مسجل حالياً",
                "cats": {},
            }

    courses_out: list[dict[str, Any]] = []
    enrolled_credits = 0.0
    graded_credits = 0.0
    earned_credits = 0.0
    total_quality_points = 0.0

    for c in courses_map.values():
        w_num = 0.0
        act_w = 0.0
        for cat in c["cats"].values():
            if cat["max"] > 0:
                pct = (cat["raw"] / cat["max"]) * 100.0
                w_num += pct * cat["weight"]
                act_w += cat["weight"]
        cred = round(float(c["credit_hours"]), 2)
        enrolled_credits += cred

        if act_w > 0:
            pct = round(w_num / act_w, 2)
            letter, gpa = resolve_grade_from_scale(pct, bands)
            qp = round(gpa * cred, 2)
            passed = pct >= float(c["pass_mark"]) and gpa > 0.0
            graded_credits += cred
            total_quality_points += qp
            if passed:
                earned_credits += cred
            status_str = "PASSED" if passed else "FAILED"
        else:
            pct = None
            letter = "IP"
            gpa = None
            qp = 0.0
            status_str = "IN_PROGRESS"

        courses_out.append(
            {
                "subject_id": c["subject_id"],
                "course_code": c["course_code"],
                "course_name_en": c["course_name_en"],
                "course_name_ar": c["course_name_ar"],
                "credit_hours": cred,
                "year_code": c["year_code"],
                "year_en": c["year_en"],
                "year_ar": c["year_ar"],
                "percentage": pct,
                "letter_grade": letter,
                "gpa_points": gpa,
                "quality_points": qp,
                "status": status_str,
            }
        )

    cum_gpa = round(total_quality_points / graded_credits, 2) if graded_credits > 0 else 0.0
    if cum_gpa >= 3.5:
        standing_en, standing_ar = "Dean's Honors List", "لوحة الشرف / امتياز"
    elif cum_gpa >= 2.0 or graded_credits == 0:
        standing_en, standing_ar = "Good Academic Standing", "وضع أكاديمي منتظم"
    else:
        standing_en, standing_ar = "Academic Probation", "إنذار أكاديمي"

    return {
        "student": {
            "id": student["id"],
            "admission_no": student["admission_no"],
            "full_name_en": student["full_name_en"],
            "full_name_ar": student["full_name_ar"],
            "campus_id": student["campus_id"],
            "campus_en": student["campus_en"],
            "campus_ar": student["campus_ar"],
            "program_code": student["program_code"],
            "program_en": student["program_en"],
            "program_ar": student["program_ar"],
            "section_en": student["section_en"],
            "section_ar": student["section_ar"],
            "required_credit_hours": student["required_credit_hours"] or 120.0,
        },
        "grading_scale": {"code": scale["code"], "name_en": scale["name_en"], "name_ar": scale["name_ar"]},
        "enrolled_credit_hours": round(enrolled_credits, 2),
        "graded_credit_hours": round(graded_credits, 2),
        "earned_credit_hours": round(earned_credits, 2),
        "total_quality_points": round(total_quality_points, 2),
        "cumulative_gpa": cum_gpa,
        "academic_standing_en": standing_en,
        "academic_standing_ar": standing_ar,
        "courses": courses_out,
    }


@academics_router.get("/students/{student_id}/transcript-summary")
async def get_student_transcript_summary(
    student_id: UUID,
    academic_year_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Computes credit-hour registration summary and cumulative GPA for University/College transcripts."""
    student = await _assert_student_read_access(db, current_user, student_id)
    roles = {r.strip().upper() for r in (current_user.roles or [])}
    is_staff = bool(roles - {"STUDENT", "PARENT"}) or "*" in set(current_user.permissions or [])
    return await _build_university_transcript_data(
        db,
        student=student,
        academic_year_id=academic_year_id,
        include_unpublished=is_staff,
    )


@academics_router.get("/students/{student_id}/transcript-pdf")
async def export_official_transcript_pdf(
    student_id: UUID,
    academic_year_id: UUID | None = Query(default=None),
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Renders a Tenant-Branded Bilingual Official Academic Transcript PDF with QR verification."""
    student = await _assert_student_read_access(db, current_user, student_id)
    roles = {r.strip().upper() for r in (current_user.roles or [])}
    is_staff = bool(roles - {"STUDENT", "PARENT"}) or "*" in set(current_user.permissions or [])
    summary = await _build_university_transcript_data(
        db,
        student=student,
        academic_year_id=academic_year_id,
        include_unpublished=is_staff,
    )

    is_ar = lang == "ar"
    st = summary["student"]
    kv_pairs = [
        ("اسم الطالب" if is_ar else "Student Name", (st["full_name_ar"] if is_ar else st["full_name_en"]) or "—"),
        ("الرقم الجامعي / الأكاديمي" if is_ar else "University / Student ID", st["admission_no"] or "—"),
        (
            "الكلية / التخصص" if is_ar else "Faculty / Program",
            (st["program_ar"] if is_ar else st["program_en"]) or "—",
        ),
        (
            "الحرم الجامعي / الفرع" if is_ar else "Campus",
            (st["campus_ar"] if is_ar else st["campus_en"]) or "—",
        ),
        (
            "الوضع الأكاديمي" if is_ar else "Academic Standing",
            summary["academic_standing_ar"] if is_ar else summary["academic_standing_en"],
        ),
        ("مقياس التقدير" if is_ar else "Grading Scale", summary["grading_scale"]["code"]),
    ]

    summary_cards = [
        {
            "label": "الساعات المسجلة" if is_ar else "Enrolled Credits",
            "value": f"{summary['enrolled_credit_hours']:.1f}",
        },
        {
            "label": "الساعات المكتسبة" if is_ar else "Earned Credits",
            "value": f"{summary['earned_credit_hours']:.1f}",
        },
        {
            "label": "المعدل التراكمي (CGPA)" if is_ar else "Cumulative GPA",
            "value": f"{summary['cumulative_gpa']:.2f} / 4.00",
        },
        {
            "label": "نقاط الجودة" if is_ar else "Quality Points",
            "value": f"{summary['total_quality_points']:.2f}",
        },
    ]

    cols = (
        ["الرمز", "المقرر الدراسي", "الساعات", "النسبة %", "التقدير", "النقاط", "نقاط الجودة", "الحالة"]
        if is_ar
        else ["Code", "Course Title", "Credits", "Score %", "Grade", "GPA", "Quality Pts", "Status"]
    )
    rows = [
        [
            c["course_code"],
            c["course_name_ar"] if is_ar else c["course_name_en"],
            f"{c['credit_hours']:.1f}",
            f"{c['percentage']:.1f}%" if c["percentage"] is not None else "—",
            c["letter_grade"],
            f"{c['gpa_points']:.2f}" if c["gpa_points"] is not None else "—",
            f"{c['quality_points']:.2f}",
            c["status"],
        ]
        for c in summary["courses"]
    ]

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="OFFICIAL_TRANSCRIPT",
        title_en="Official Academic Transcript",
        title_ar="السجل الأكاديمي الرسمي وكشف الساعات المعتمدة",
        subtitle_en="Credit-Hour Registration & Cumulative GPA Record",
        subtitle_ar="سجل الساعات المعتمدة والمعدل التراكمي الرسمي",
        locale=lang,
        issued_to=(st["full_name_ar"] if is_ar else st["full_name_en"]),
        document_no=f"TR-{st['admission_no']}",
        entity_id=st["id"],
        campus_id=st["campus_id"],
        academic_year_id=str(academic_year_id) if academic_year_id else student.get("academic_year_id"),
        section_id=student.get("section_id"),
        key_values=kv_pairs,
        summary_cards=summary_cards,
        table_columns=cols,
        table_rows=rows,
        include_signatures=True,
        show_accountant_signature=False,
        created_by=current_user.user_id,
        metadata={
            "student_id": st["id"],
            "admission_no": st["admission_no"],
            "cumulative_gpa": summary["cumulative_gpa"],
            "enrolled_credit_hours": summary["enrolled_credit_hours"],
            "earned_credit_hours": summary["earned_credit_hours"],
        },
    )

    headers = {
        "Content-Disposition": f'inline; filename="{rendered.filename}"',
        "X-Document-SHA256": rendered.sha256_hash,
    }
    if rendered.verification_token:
        headers["X-Document-Verification-Token"] = rendered.verification_token
    return Response(content=rendered.pdf_bytes, media_type="application/pdf", headers=headers)


# ------------------------------------------------------------------
# Phase S2: Kindergarten / Nursery Daily Care & Pickup Logs CRUD
# ------------------------------------------------------------------
class NurseryMealEntry(BaseModel):
    meal_type: str = Field(..., min_length=1, max_length=40)  # BREAKFAST, LUNCH, SNACK, MILK
    status: str = Field(default="ATE_WELL", max_length=40)  # ATE_ALL, ATE_WELL, ATE_SOME, REFUSED
    notes: str | None = Field(default=None, max_length=300)


class NurseryCareLogCreate(BaseModel):
    student_id: UUID
    campus_id: UUID | None = None
    log_date: date | None = None
    meals_json: list[NurseryMealEntry] = Field(default_factory=list)
    nap_start_time: time | None = None
    nap_end_time: time | None = None
    nap_duration_minutes: int | None = Field(default=None, ge=0, le=600)
    nap_notes: str | None = Field(default=None, max_length=500)
    mood: Literal["HAPPY", "CALM", "ENERGETIC", "SLEEPY", "FUSSY", "UNWELL"] = "HAPPY"
    activities_text: str | None = Field(default=None, max_length=1000)
    pickup_authorized_person: str | None = Field(default=None, max_length=200)
    pickup_verified: bool = False
    caregiver_notes: str | None = Field(default=None, max_length=1000)


class NurseryCareLogPatch(BaseModel):
    meals_json: list[NurseryMealEntry] | None = None
    nap_start_time: time | None = None
    nap_end_time: time | None = None
    nap_duration_minutes: int | None = Field(default=None, ge=0, le=600)
    nap_notes: str | None = Field(default=None, max_length=500)
    mood: Literal["HAPPY", "CALM", "ENERGETIC", "SLEEPY", "FUSSY", "UNWELL"] | None = None
    activities_text: str | None = Field(default=None, max_length=1000)
    pickup_authorized_person: str | None = Field(default=None, max_length=200)
    pickup_verified: bool | None = None
    caregiver_notes: str | None = Field(default=None, max_length=1000)


def _serialize_care_log_row(r: Any) -> dict[str, Any]:
    item = dict(r)
    for dt_key in ("log_date", "nap_start_time", "nap_end_time"):
        if item.get(dt_key) is not None:
            item[dt_key] = str(item[dt_key])
    for ts_key in ("pickup_verified_at", "created_at", "updated_at"):
        if item.get(ts_key) is not None and hasattr(item[ts_key], "isoformat"):
            item[ts_key] = item[ts_key].isoformat()
    return item


@academics_router.get("/nursery-care-logs")
async def list_nursery_care_logs(
    student_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    log_date: date | None = Query(default=None),
    limit: int = Query(default=60, ge=1, le=200),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """Lists Kindergarten/Nursery daily care & pickup logs (staff campus-scoped OR parent child-scoped)."""
    roles = {r.strip().upper() for r in (current_user.roles or [])}
    is_staff = (
        has_permission(current_user.permissions, "academics.nursery_care.read")
        or has_permission(current_user.permissions, "academics.attendance.read")
        or has_permission(current_user.permissions, "sis.students.read")
    )

    conds = ["1=1"]
    params: dict[str, Any] = {"lim": limit}

    if is_staff:
        if campus_id is not None:
            assert_campus_access(current_user, campus_id)
            conds.append("nc.campus_id = CAST(:cid AS uuid)")
            params["cid"] = str(campus_id)
        elif current_user.campus_ids and "*" not in set(current_user.permissions or []):
            conds.append("nc.campus_id = ANY(:allowed_campuses)")
            params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]
        if student_id is not None:
            conds.append("nc.student_id = CAST(:sid AS uuid)")
            params["sid"] = str(student_id)
    elif "PARENT" in roles:
        conds.append(
            """
            nc.student_id IN (
                SELECT sg.student_id FROM student_guardians sg
                JOIN guardians g ON g.id = sg.guardian_id
                WHERE g.user_id = CAST(:uid AS uuid)
            )
            """
        )
        params["uid"] = current_user.user_id
        if student_id is not None:
            conds.append("nc.student_id = CAST(:sid AS uuid)")
            params["sid"] = str(student_id)
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permission 'academics.nursery_care.read' or guardian link required.",
        )

    if log_date is not None:
        conds.append("nc.log_date = :ld")
        params["ld"] = log_date

    rows = (
        await db.execute(
            text(
                f"""
                SELECT nc.id::text AS id, nc.campus_id::text AS campus_id,
                       nc.student_id::text AS student_id,
                       s.admission_no, s.full_name_en AS student_name_en, s.full_name_ar AS student_name_ar,
                       nc.log_date, nc.meals_json, nc.nap_start_time, nc.nap_end_time,
                       nc.nap_duration_minutes, nc.nap_notes, nc.mood, nc.activities_text,
                       nc.pickup_authorized_person, nc.pickup_verified, nc.pickup_verified_at,
                       nc.pickup_verified_by::text AS pickup_verified_by,
                       nc.caregiver_notes, nc.logged_by::text AS logged_by,
                       u.full_name_en AS logged_by_en, u.full_name_ar AS logged_by_ar,
                       nc.created_at, nc.updated_at
                FROM nursery_daily_care_logs nc
                JOIN students s ON s.id = nc.student_id
                LEFT JOIN users u ON u.id = nc.logged_by
                WHERE {' AND '.join(conds)}
                ORDER BY nc.log_date DESC, nc.created_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()
    return [_serialize_care_log_row(r) for r in rows]


@academics_router.post("/nursery-care-logs", status_code=status.HTTP_201_CREATED)
async def create_nursery_care_log(
    payload: NurseryCareLogCreate,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Creates a Kindergarten/Nursery daily care & authorized pickup entry."""
    can_write = (
        has_permission(current_user.permissions, "academics.nursery_care.write")
        or has_permission(current_user.permissions, "academics.attendance.write")
    )
    if not can_write:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permission 'academics.nursery_care.write' required.",
        )

    st = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, se.campus_id::text AS campus_id,
                       s.admission_no, s.full_name_en, s.full_name_ar
                FROM students s
                LEFT JOIN student_enrollments se ON se.student_id = s.id
                WHERE s.id = CAST(:sid AS uuid)
                ORDER BY se.enrolled_at DESC NULLS LAST
                LIMIT 1
                """
            ),
            {"sid": str(payload.student_id)},
        )
    ).mappings().first()
    if not st:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found.")

    effective_campus_id = str(payload.campus_id) if payload.campus_id else st["campus_id"]
    if not effective_campus_id:
        effective_campus_id = (
            await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
        ).scalar_one_or_none()
    if effective_campus_id:
        assert_campus_access(current_user, effective_campus_id)

    nap_dur = payload.nap_duration_minutes
    if nap_dur is None and payload.nap_start_time and payload.nap_end_time:
        start_m = payload.nap_start_time.hour * 60 + payload.nap_start_time.minute
        end_m = payload.nap_end_time.hour * 60 + payload.nap_end_time.minute
        if end_m >= start_m:
            nap_dur = end_m - start_m

    meals_payload = [m.model_dump() for m in payload.meals_json]
    verified_at = datetime.now(timezone.utc) if payload.pickup_verified else None
    verified_by = current_user.user_id if payload.pickup_verified else None

    row = (
        await db.execute(
            text(
                """
                INSERT INTO nursery_daily_care_logs (
                    campus_id, student_id, log_date, meals_json,
                    nap_start_time, nap_end_time, nap_duration_minutes, nap_notes,
                    mood, activities_text, pickup_authorized_person,
                    pickup_verified, pickup_verified_at, pickup_verified_by,
                    caregiver_notes, logged_by
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:sid AS uuid), :ld, CAST(:meals AS jsonb),
                    :ns, :ne, :nd, :nn,
                    :mood, :act, :pickup_person,
                    :pv, :pvat, CAST(:pvby AS uuid),
                    :notes, CAST(:lby AS uuid)
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          student_id::text AS student_id, log_date, meals_json,
                          nap_start_time, nap_end_time, nap_duration_minutes, nap_notes,
                          mood, activities_text, pickup_authorized_person,
                          pickup_verified, pickup_verified_at,
                          pickup_verified_by::text AS pickup_verified_by,
                          caregiver_notes, logged_by::text AS logged_by,
                          created_at, updated_at
                """
            ),
            {
                "cid": effective_campus_id,
                "sid": str(payload.student_id),
                "ld": payload.log_date or date.today(),
                "meals": json.dumps(meals_payload, ensure_ascii=False),
                "ns": payload.nap_start_time,
                "ne": payload.nap_end_time,
                "nd": nap_dur,
                "nn": payload.nap_notes,
                "mood": payload.mood,
                "act": payload.activities_text,
                "pickup_person": payload.pickup_authorized_person,
                "pv": payload.pickup_verified,
                "pvat": verified_at,
                "pvby": verified_by,
                "notes": payload.caregiver_notes,
                "lby": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    out = _serialize_care_log_row(row)
    out["admission_no"] = st["admission_no"]
    out["student_name_en"] = st["full_name_en"]
    out["student_name_ar"] = st["full_name_ar"]
    return out


@academics_router.patch("/nursery-care-logs/{log_id}")
async def update_nursery_care_log(
    log_id: UUID,
    payload: NurseryCareLogPatch,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Updates a nursery care log entry or marks authorized pickup as verified."""
    can_write = (
        has_permission(current_user.permissions, "academics.nursery_care.write")
        or has_permission(current_user.permissions, "academics.attendance.write")
    )
    if not can_write:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission 'academics.nursery_care.write' required.")

    existing = (
        await db.execute(
            text("SELECT id, campus_id::text AS campus_id FROM nursery_daily_care_logs WHERE id = CAST(:lid AS uuid) FOR UPDATE"),
            {"lid": str(log_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nursery care log not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")

    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"lid": str(log_id)}
    if "meals_json" in data and data["meals_json"] is not None:
        sets.append("meals_json = CAST(:meals AS jsonb)")
        params["meals"] = json.dumps(data.pop("meals_json"), ensure_ascii=False)
    if "pickup_verified" in data:
        pv = bool(data.pop("pickup_verified"))
        sets.append("pickup_verified = :pv")
        params["pv"] = pv
        if pv:
            sets.append("pickup_verified_at = NOW()")
            sets.append("pickup_verified_by = CAST(:pvby AS uuid)")
            params["pvby"] = current_user.user_id
        else:
            sets.append("pickup_verified_at = NULL")
            sets.append("pickup_verified_by = NULL")

    for k, v in data.items():
        sets.append(f"{k} = :{k}")
        params[k] = v

    row = (
        await db.execute(
            text(
                f"""
                UPDATE nursery_daily_care_logs
                SET {', '.join(sets)}
                WHERE id = CAST(:lid AS uuid)
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          student_id::text AS student_id, log_date, meals_json,
                          nap_start_time, nap_end_time, nap_duration_minutes, nap_notes,
                          mood, activities_text, pickup_authorized_person,
                          pickup_verified, pickup_verified_at,
                          pickup_verified_by::text AS pickup_verified_by,
                          caregiver_notes, logged_by::text AS logged_by,
                          created_at, updated_at
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return _serialize_care_log_row(row)


@academics_router.delete("/nursery-care-logs/{log_id}")
async def delete_nursery_care_log(
    log_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    can_write = (
        has_permission(current_user.permissions, "academics.nursery_care.write")
        or has_permission(current_user.permissions, "academics.attendance.write")
    )
    if not can_write:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission 'academics.nursery_care.write' required.")

    existing = (
        await db.execute(
            text("SELECT id, campus_id::text AS campus_id FROM nursery_daily_care_logs WHERE id = CAST(:lid AS uuid)"),
            {"lid": str(log_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nursery care log not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    await db.execute(text("DELETE FROM nursery_daily_care_logs WHERE id = CAST(:lid AS uuid)"), {"lid": str(log_id)})
    await db.commit()
    return {"status": "deleted", "log_id": str(log_id)}
