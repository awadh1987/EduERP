"""Academics Router: Structure, Clash-Free Timetable Builder, Exam Marks, GPA & Bilingual WeasyPrint PDFs."""
from __future__ import annotations

import ipaddress
import os
import re
from datetime import date, time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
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
    require_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant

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


class SubjectCourseCreate(BaseModel):
    program_grade_id: UUID | None = None
    code: str = Field(..., min_length=2, max_length=30)
    name_en: str = Field(..., min_length=2, max_length=150)
    name_ar: str = Field(..., min_length=2, max_length=150)
    credit_hours: float = Field(default=1.0, gt=0.0, le=20.0)
    prerequisite_course_id: UUID | None = None
    is_elective: bool = False


class TimetableSlotCreate(BaseModel):
    campus_id: UUID
    academic_year_id: UUID
    section_id: UUID
    subject_id: UUID
    teacher_id: UUID
    day_of_week: int = Field(..., ge=0, le=6)
    start_time: time
    end_time: time
    room_code: str | None = Field(default=None, max_length=50)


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
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if program_grade_id:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, program_grade_id::text AS program_grade_id,
                           code, name_en, name_ar, credit_hours,
                           prerequisite_course_id::text AS prerequisite_course_id, is_elective
                    FROM subjects_courses
                    WHERE program_grade_id = CAST(:pgid AS uuid)
                    ORDER BY code ASC
                    """
                ),
                {"pgid": str(program_grade_id)},
            )
        ).mappings().all()
    else:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, program_grade_id::text AS program_grade_id,
                           code, name_en, name_ar, credit_hours,
                           prerequisite_course_id::text AS prerequisite_course_id, is_elective
                    FROM subjects_courses
                    ORDER BY code ASC
                    """
                )
            )
        ).mappings().all()
    return [dict(r) for r in rows]


@academics_router.post("/subjects", status_code=status.HTTP_201_CREATED)
async def create_subject_course(
    payload: SubjectCourseCreate,
    _user: AuthenticatedUser = Depends(require_permission("academics.structure.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                INSERT INTO subjects_courses (
                    program_grade_id, code, name_en, name_ar, credit_hours,
                    prerequisite_course_id, is_elective
                )
                VALUES (
                    CAST(:pgid AS uuid), :code, :name_en, :name_ar, :credit_hours,
                    CAST(:prereq AS uuid), :is_elective
                )
                RETURNING id::text AS id, program_grade_id::text AS program_grade_id,
                          code, name_en, name_ar, credit_hours,
                          prerequisite_course_id::text AS prerequisite_course_id, is_elective
                """
            ),
            {
                "pgid": str(payload.program_grade_id) if payload.program_grade_id else None,
                "code": payload.code.strip().upper(),
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "credit_hours": payload.credit_hours,
                "prereq": str(payload.prerequisite_course_id) if payload.prerequisite_course_id else None,
                "is_elective": payload.is_elective,
            },
        )
    ).mappings().one()
    return dict(row)


# ------------------------------------------------------------------
# 2. Timetable Builder with Teacher, Room & Section Clash Detection
# ------------------------------------------------------------------
@academics_router.post("/timetable/slots", status_code=status.HTTP_201_CREATED)
async def create_timetable_slot(
    payload: TimetableSlotCreate,
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Creates a timetable slot after checking for teacher, room, and section time overlaps."""
    assert_campus_access(current_user, str(payload.campus_id))

    if payload.end_time <= payload.start_time:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_time must be strictly after start_time.",
        )

    room_code = payload.room_code.strip().upper() if payload.room_code else None

    clashes = (
        await db.execute(
            text(
                """
                SELECT ts.id::text AS id, ts.section_id::text AS section_id,
                       ts.teacher_id::text AS teacher_id, ts.room_code,
                       ts.start_time, ts.end_time,
                       u.full_name_en AS teacher_name_en,
                       sec.name_en AS section_name_en
                FROM timetable_slots ts
                JOIN users u ON u.id = ts.teacher_id
                JOIN sections sec ON sec.id = ts.section_id
                WHERE ts.academic_year_id = CAST(:yid AS uuid)
                  AND ts.day_of_week = :dow
                  AND ts.start_time < :end_t
                  AND ts.end_time > :start_t
                  AND (
                      ts.teacher_id = CAST(:teacher_id AS uuid)
                      OR ts.section_id = CAST(:section_id AS uuid)
                      OR (
                          :room_code IS NOT NULL
                          AND ts.campus_id = CAST(:campus_id AS uuid)
                          AND UPPER(ts.room_code) = :room_code
                      )
                  )
                """
            ),
            {
                "yid": str(payload.academic_year_id),
                "dow": payload.day_of_week,
                "start_t": payload.start_time,
                "end_t": payload.end_time,
                "teacher_id": str(payload.teacher_id),
                "section_id": str(payload.section_id),
                "campus_id": str(payload.campus_id),
                "room_code": room_code,
            },
        )
    ).mappings().all()

    if clashes:
        conflict_reasons: list[dict[str, Any]] = []
        for clash in clashes:
            if clash["teacher_id"] == str(payload.teacher_id):
                conflict_reasons.append(
                    {
                        "type": "TEACHER_CLASH",
                        "message": f"Teacher {clash['teacher_name_en']} is already scheduled ({clash['start_time']}–{clash['end_time']}).",
                        "slot_id": clash["id"],
                    }
                )
            if clash["section_id"] == str(payload.section_id):
                conflict_reasons.append(
                    {
                        "type": "SECTION_CLASH",
                        "message": f"Section {clash['section_name_en']} already has a class ({clash['start_time']}–{clash['end_time']}).",
                        "slot_id": clash["id"],
                    }
                )
            if room_code and clash["room_code"] and clash["room_code"].upper() == room_code:
                conflict_reasons.append(
                    {
                        "type": "ROOM_CLASH",
                        "message": f"Room {room_code} is already booked ({clash['start_time']}–{clash['end_time']}).",
                        "slot_id": clash["id"],
                    }
                )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Timetable clash detected.", "conflicts": conflict_reasons},
        )

    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO timetable_slots (
                    campus_id, academic_year_id, section_id, subject_id,
                    teacher_id, day_of_week, start_time, end_time, room_code
                )
                VALUES (
                    CAST(:campus_id AS uuid), CAST(:yid AS uuid), CAST(:section_id AS uuid),
                    CAST(:subject_id AS uuid), CAST(:teacher_id AS uuid),
                    :dow, :start_t, :end_t, :room_code
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          section_id::text AS section_id, subject_id::text AS subject_id,
                          teacher_id::text AS teacher_id, day_of_week, start_time, end_time, room_code
                """
            ),
            {
                "campus_id": str(payload.campus_id),
                "yid": str(payload.academic_year_id),
                "section_id": str(payload.section_id),
                "subject_id": str(payload.subject_id),
                "teacher_id": str(payload.teacher_id),
                "dow": payload.day_of_week,
                "start_t": payload.start_time,
                "end_t": payload.end_time,
                "room_code": room_code,
            },
        )
    ).mappings().one()
    return dict(inserted)


@academics_router.get("/timetable")
async def get_timetable(
    academic_year_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    teacher_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("academics.timetable.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_year_id = str(academic_year_id) if academic_year_id else (
        await db.execute(text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1"))
    ).scalar_one_or_none()
    if not eff_year_id:
        return []
    where = ["ts.academic_year_id = CAST(:yid AS uuid)"]
    params: dict[str, Any] = {"yid": eff_year_id}

    if campus_id:
        assert_campus_access(current_user, str(campus_id))
        where.append("ts.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)
    elif not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return []
        where.append("ts.campus_id = ANY(CAST(:allowed AS uuid[]))")
        params["allowed"] = current_user.campus_ids

    if section_id:
        where.append("ts.section_id = CAST(:sid AS uuid)")
        params["sid"] = str(section_id)
    if teacher_id:
        where.append("ts.teacher_id = CAST(:tid AS uuid)")
        params["tid"] = str(teacher_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ts.id::text AS id, ts.campus_id::text AS campus_id,
                       ts.section_id::text AS section_id, sec.name_en AS section_name_en,
                       sec.name_ar AS section_name_ar,
                       ts.subject_id::text AS subject_id, sc.code AS subject_code,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       ts.teacher_id::text AS teacher_id,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       ts.day_of_week, ts.start_time, ts.end_time, ts.room_code
                FROM timetable_slots ts
                JOIN sections sec ON sec.id = ts.section_id
                JOIN subjects_courses sc ON sc.id = ts.subject_id
                JOIN users u ON u.id = ts.teacher_id
                WHERE {" AND ".join(where)}
                ORDER BY ts.day_of_week ASC, ts.start_time ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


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
    code: str | None = Field(default=None, min_length=1, max_length=40)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    credit_hours: float | None = Field(default=None, ge=0.0, le=30.0)


@academics_router.patch("/subjects/{subject_id}")
async def update_subject(
    subject_id: UUID,
    payload: SubjectPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("academics.subjects.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data]
    row = (
        await db.execute(
            text(f"UPDATE subjects_courses SET {', '.join(sets)} WHERE id = CAST(:sid AS uuid) RETURNING id::text AS id, code, name_en, name_ar"),
            {**data, "sid": str(subject_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Subject not found.")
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
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    start_time: str | None = None
    end_time: str | None = None
    room_code: str | None = None


@academics_router.patch("/timetable/slots/{slot_id}")
async def update_timetable_slot(
    slot_id: UUID,
    payload: TimetableSlotPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("academics.timetable.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data]
    row = (
        await db.execute(
            text(f"UPDATE timetable_slots SET {', '.join(sets)} WHERE id = CAST(:sid AS uuid) RETURNING id::text AS id, day_of_week, start_time::text AS start_time, end_time::text AS end_time, room_code"),
            {**data, "sid": str(slot_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Timetable slot not found.")
    await db.commit()
    return dict(row)
