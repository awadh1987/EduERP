"""Scientific Curricula & Role-Scoped Per-Party Control Panels Router (Phase E3).

Covers all 23 canonical grades / 35 separated grade-section entries (PRE0 through PG-PHD),
both PRIVATE and PUBLIC institution sectors, linked to programs_or_grades, subjects_courses,
and lms_courses, with strict RBAC/campus ABAC and Maker-Checker unit sign-off.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.grade_matrix import GRADE_BY_CODE, SEPARATED_35_GRADE_MATRIX
from app.core.security import AuthenticatedUser, require_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant

curricula_router = APIRouter(
    prefix="/api/v1/curricula",
    tags=["Scientific Curricula & Per-Party Control Panels"],
)

VALID_FRAMEWORK_TYPES: frozenset[str] = frozenset(
    {"NATIONAL", "IB", "BRITISH", "AMERICAN", "CUSTOM"}
)
VALID_BLOOM_LEVELS: frozenset[str] = frozenset(
    {"REMEMBER", "UNDERSTAND", "APPLY", "ANALYZE", "EVALUATE", "CREATE"}
)
VALID_PACING_STATUSES: frozenset[str] = frozenset(
    {"ON_TRACK", "AHEAD", "DELAYED", "COMPLETED"}
)


# ------------------------------------------------------------------
# Pure Domain Helpers (Unit-Testable)
# ------------------------------------------------------------------
def resolve_curriculum_panel_permissions(role: str) -> dict[str, Any]:
    """Maps institutional RBAC roles to exact per-party Curriculum Control Panel capabilities."""
    norm = (role or "").strip().upper()
    if norm in {"MINISTRY_AUDITOR", "AUDITOR", "INSPECTOR", "MINISTRY"}:
        return {
            "panel": "MINISTRY_AUDITOR",
            "read_only": True,
            "can_view_compliance_heatmap": True,
            "can_approve_units": False,
            "can_edit_pacing": False,
            "can_tag_outcomes": False,
            "can_download_study_packets": True,
        }
    if norm in {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL", "HOD", "ACADEMIC_DIRECTOR"}:
        return {
            "panel": "PRINCIPAL_HOD",
            "read_only": False,
            "can_view_compliance_heatmap": True,
            "can_approve_units": True,
            "can_edit_pacing": True,
            "can_tag_outcomes": True,
            "can_download_study_packets": True,
        }
    if norm in {"TEACHER", "INSTRUCTOR", "FACULTY"}:
        return {
            "panel": "TEACHER",
            "read_only": False,
            "can_view_compliance_heatmap": False,
            "can_approve_units": False,
            "can_edit_pacing": True,
            "can_tag_outcomes": True,
            "can_download_study_packets": True,
        }
    if norm in {"PARENT", "GUARDIAN", "STUDENT"}:
        return {
            "panel": "PARENT_STUDENT",
            "read_only": True,
            "can_view_compliance_heatmap": False,
            "can_approve_units": False,
            "can_edit_pacing": False,
            "can_tag_outcomes": False,
            "can_download_study_packets": True,
        }
    raise ValueError(f"Unsupported role '{role}' for Curriculum Control Panel access.")


def validate_curriculum_grade_code(grade_code: str) -> str:
    """Validates grade_code against the canonical 23-grade / 35-separated-entry matrix (PRE0..PG-PHD)."""
    norm = (grade_code or "").strip().upper()
    if norm not in GRADE_BY_CODE:
        raise ValueError(
            f"Unknown grade_code '{grade_code}'. Must be one of canonical PRE0..PG-PHD codes."
        )
    return norm


def validate_curriculum_unit_signoff(
    *,
    current_status: str,
    submitted_by_user_id: str | None,
    approver_user_id: str,
    approver_role: str,
) -> dict[str, Any]:
    """Enforces Maker-Checker separation and RBAC before signing off curriculum units or lesson plans."""
    perms = resolve_curriculum_panel_permissions(approver_role)
    if not perms["can_approve_units"]:
        raise PermissionError(
            f"Role '{approver_role}' does not have unit approval/sign-off authority."
        )
    cur = (current_status or "").strip().upper()
    if cur not in {"DRAFT", "SUBMITTED"}:
        raise ValueError(f"Unit in status '{cur}' cannot be signed off.")
    if submitted_by_user_id and submitted_by_user_id == approver_user_id:
        raise PermissionError(
            "[MAKER_CHECKER_VIOLATION] Approver cannot self-approve a unit or lesson plan they submitted."
        )
    return {
        "previous_status": cur,
        "next_status": "SIGNED_OFF",
        "signed_off_by_user_id": approver_user_id,
        "signed_off_at": datetime.now(timezone.utc).isoformat(),
    }


def validate_study_packet_media_url(media_url: str | None, tenant_slug: str) -> str | None:
    """Confines curriculum study packet links strictly inside /media/<tenant_slug>/."""
    if not media_url or not media_url.strip():
        return None
    cleaned = media_url.strip()
    prefix = f"/media/{tenant_slug.strip().lower()}/"
    if not cleaned.startswith(prefix) or ".." in cleaned or "\\" in cleaned:
        raise ValueError(f"Study packet URL must remain confined to '{prefix}'.")
    return cleaned


def compute_ministry_compliance_heatmap(
    curricula_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Aggregates national/ministry standard coverage across all 6 stages & 35 separated entries."""
    stage_totals: dict[str, dict[str, Any]] = {}
    for entry in SEPARATED_35_GRADE_MATRIX:
        bucket = stage_totals.setdefault(
            entry.stage_code,
            {
                "stage_code": entry.stage_code,
                "separated_entries_count": 0,
                "covered_grade_codes": set(),
                "approved_units": 0,
                "total_units": 0,
                "ministry_outcomes_covered": 0,
                "ministry_outcomes_total": 0,
            },
        )
        bucket["separated_entries_count"] += 1

    for item in curricula_items:
        gcode = (item.get("grade_code") or "").strip().upper()
        grade_def = GRADE_BY_CODE.get(gcode)
        if not grade_def:
            continue
        bucket = stage_totals[grade_def.stage_code]
        bucket["covered_grade_codes"].add(gcode)
        bucket["approved_units"] += int(item.get("signed_off_units", 0))
        bucket["total_units"] += int(item.get("total_units", 0))
        bucket["ministry_outcomes_covered"] += int(item.get("ministry_outcomes_covered", 0))
        bucket["ministry_outcomes_total"] += int(item.get("ministry_outcomes_total", 0))

    stages_out: list[dict[str, Any]] = []
    total_outcomes = 0
    total_covered = 0
    for st_code in ("PRE_K", "PRIMARY", "PREP", "SECONDARY", "COLLEGE", "POSTGRAD"):
        b = stage_totals[st_code]
        o_tot = b["ministry_outcomes_total"]
        o_cov = b["ministry_outcomes_covered"]
        total_outcomes += o_tot
        total_covered += o_cov
        coverage_pct = round((o_cov / o_tot) * 100.0, 2) if o_tot > 0 else 0.0
        stages_out.append(
            {
                "stage_code": st_code,
                "separated_entries_count": b["separated_entries_count"],
                "active_grades_count": len(b["covered_grade_codes"]),
                "approved_units": b["approved_units"],
                "total_units": b["total_units"],
                "ministry_outcomes_covered": o_cov,
                "ministry_outcomes_total": o_tot,
                "coverage_pct": coverage_pct,
                "compliance_band": (
                    "COMPLIANT"
                    if coverage_pct >= 85.0
                    else "IN_PROGRESS"
                    if coverage_pct >= 60.0
                    else "NEEDS_ATTENTION"
                ),
            }
        )

    overall_pct = round((total_covered / total_outcomes) * 100.0, 2) if total_outcomes > 0 else 0.0
    return {
        "total_separated_grade_entries": len(SEPARATED_35_GRADE_MATRIX),
        "overall_compliance_pct": overall_pct,
        "stages": stages_out,
    }


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class CreateFrameworkRequest(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    framework_type: str = Field(pattern="^(NATIONAL|IB|BRITISH|AMERICAN|CUSTOM)$")
    name_ar: str = Field(min_length=2, max_length=180)
    name_en: str = Field(min_length=2, max_length=180)
    authority_name: str | None = Field(default=None, max_length=180)
    description_ar: str | None = None
    description_en: str | None = None
    is_default: bool = False


class CreateCurriculumRequest(BaseModel):
    campus_id: str | None = None
    framework_id: str
    program_grade_id: str | None = None
    subject_id: str | None = None
    lms_course_id: str | None = None
    academic_year_id: str | None = None
    grade_code: str = Field(min_length=2, max_length=24)
    sector_scope: str = Field(default="BOTH", pattern="^(PRIVATE|PUBLIC|BOTH)$")
    code: str = Field(min_length=3, max_length=60)
    title_ar: str = Field(min_length=2, max_length=220)
    title_en: str = Field(min_length=2, max_length=220)
    overview_ar: str | None = None
    overview_en: str | None = None
    study_packet_media_url: str | None = None


class CreateUnitRequest(BaseModel):
    unit_no: int = Field(ge=1, le=50)
    lms_module_id: str | None = None
    title_ar: str = Field(min_length=2, max_length=220)
    title_en: str = Field(min_length=2, max_length=220)
    planned_week_start: int = Field(default=1, ge=1, le=52)
    planned_week_end: int = Field(default=2, ge=1, le=52)
    study_packet_media_url: str | None = None


class CreateLearningOutcomeRequest(BaseModel):
    standard_code: str = Field(min_length=3, max_length=64)
    statement_ar: str = Field(min_length=4)
    statement_en: str = Field(min_length=4)
    bloom_level: str = Field(
        default="UNDERSTAND",
        pattern="^(REMEMBER|UNDERSTAND|APPLY|ANALYZE|EVALUATE|CREATE)$",
    )
    ministry_required: bool = True
    lms_lesson_ids: list[str] = Field(default_factory=list)
    question_bank_ids: list[str] = Field(default_factory=list)


class UpsertPacingGuideRequest(BaseModel):
    campus_id: str | None = None
    curriculum_id: str
    unit_id: str
    section_id: str | None = None
    week_number: int = Field(ge=1, le=52)
    planned_date: str | None = None
    completed_date: str | None = None
    status: str = Field(default="ON_TRACK", pattern="^(ON_TRACK|AHEAD|DELAYED|COMPLETED)$")
    notes: str | None = Field(default=None, max_length=1000)


# ------------------------------------------------------------------
# FastAPI Endpoints
# ------------------------------------------------------------------
@curricula_router.get("/frameworks")
async def list_curriculum_frameworks(
    user: AuthenticatedUser = Depends(require_permission("academics:curricula:read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text, code, framework_type, name_ar, name_en,
                       authority_name, is_default, is_active
                FROM curriculum_frameworks
                WHERE is_active = TRUE
                ORDER BY is_default DESC, code ASC
                """
            )
        )
    ).mappings().all()
    return {"frameworks": [dict(r) for r in rows], "actor_role": (user.roles[0] if user.roles else "SCHOOL_ADMIN")}


@curricula_router.post("/frameworks", status_code=status.HTTP_201_CREATED)
async def create_curriculum_framework(
    payload: CreateFrameworkRequest,
    user: AuthenticatedUser = Depends(require_permission("academics:curricula:write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(user.roles[0] if user.roles else "SCHOOL_ADMIN")
    if perms["read_only"] or not perms["can_approve_units"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Principal / HoD / School Admin may register curriculum frameworks.",
        )
    fw_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO curriculum_frameworks (
                id, code, framework_type, name_ar, name_en,
                authority_name, description_ar, description_en, is_default, created_by
            )
            VALUES (
                :id, :code, :ftype, :name_ar, :name_en,
                :authority, :desc_ar, :desc_en, :is_default, :uid
            )
            """
        ),
        {
            "id": fw_id,
            "code": payload.code.strip().upper(),
            "ftype": payload.framework_type,
            "name_ar": payload.name_ar.strip(),
            "name_en": payload.name_en.strip(),
            "authority": payload.authority_name,
            "desc_ar": payload.description_ar,
            "desc_en": payload.description_en,
            "is_default": payload.is_default,
            "uid": user.user_id,
        },
    )
    await db.commit()
    return {"id": fw_id, "code": payload.code.strip().upper(), "framework_type": payload.framework_type}


@curricula_router.post("", status_code=status.HTTP_201_CREATED)
async def create_curriculum(
    payload: CreateCurriculumRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(require_permission("academics:curricula:write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(user.roles[0] if user.roles else "SCHOOL_ADMIN")
    if perms["read_only"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Read-only role cannot create curricula.")

    try:
        grade_code = validate_curriculum_grade_code(payload.grade_code)
        packet_url = validate_study_packet_media_url(payload.study_packet_media_url, tenant.slug)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    cur_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO curricula (
                id, campus_id, framework_id, program_grade_id, subject_id, lms_course_id,
                academic_year_id, grade_code, sector_scope, code, title_ar, title_en,
                overview_ar, overview_en, study_packet_media_url, created_by
            )
            VALUES (
                :id, :campus_id, :fw_id, :pg_id, :subj_id, :lms_id,
                :ay_id, :grade_code, :sector_scope, :code, :title_ar, :title_en,
                :ov_ar, :ov_en, :packet_url, :uid
            )
            """
        ),
        {
            "id": cur_id,
            "campus_id": payload.campus_id or user.campus_id,
            "fw_id": payload.framework_id,
            "pg_id": payload.program_grade_id,
            "subj_id": payload.subject_id,
            "lms_id": payload.lms_course_id,
            "ay_id": payload.academic_year_id,
            "grade_code": grade_code,
            "sector_scope": payload.sector_scope,
            "code": payload.code.strip().upper(),
            "title_ar": payload.title_ar.strip(),
            "title_en": payload.title_en.strip(),
            "ov_ar": payload.overview_ar,
            "ov_en": payload.overview_en,
            "packet_url": packet_url,
            "uid": user.user_id,
        },
    )
    await db.commit()
    return {"id": cur_id, "grade_code": grade_code, "code": payload.code.strip().upper()}


@curricula_router.post("/{curriculum_id}/units", status_code=status.HTTP_201_CREATED)
async def add_curriculum_unit(
    curriculum_id: str,
    payload: CreateUnitRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(require_permission("academics:curricula:write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(user.roles[0] if user.roles else "SCHOOL_ADMIN")
    if perms["read_only"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Read-only role cannot add units.")
    if payload.planned_week_end < payload.planned_week_start:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="planned_week_end must be >= planned_week_start.")

    try:
        packet_url = validate_study_packet_media_url(payload.study_packet_media_url, tenant.slug)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    unit_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO curriculum_units (
                id, curriculum_id, lms_module_id, unit_no, title_ar, title_en,
                planned_week_start, planned_week_end, submitted_by_user_id, study_packet_media_url
            )
            VALUES (
                :id, :cid, :lms_mod, :unit_no, :title_ar, :title_en,
                :w_start, :w_end, :uid, :packet_url
            )
            """
        ),
        {
            "id": unit_id,
            "cid": curriculum_id,
            "lms_mod": payload.lms_module_id,
            "unit_no": payload.unit_no,
            "title_ar": payload.title_ar.strip(),
            "title_en": payload.title_en.strip(),
            "w_start": payload.planned_week_start,
            "w_end": payload.planned_week_end,
            "uid": user.user_id,
            "packet_url": packet_url,
        },
    )
    await db.commit()
    return {"id": unit_id, "curriculum_id": curriculum_id, "unit_no": payload.unit_no}


@curricula_router.post("/units/{unit_id}/sign-off")
async def sign_off_curriculum_unit(
    unit_id: str,
    user: AuthenticatedUser = Depends(require_permission("academics:curricula:approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text, lesson_plan_status, submitted_by_user_id::text
                FROM curriculum_units
                WHERE id = :uid
                """
            ),
            {"uid": unit_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum unit not found.")

    try:
        result = validate_curriculum_unit_signoff(
            current_status=row["lesson_plan_status"],
            submitted_by_user_id=row["submitted_by_user_id"],
            approver_user_id=user.user_id,
            approver_role=user.role,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    await db.execute(
        text(
            """
            UPDATE curriculum_units
            SET lesson_plan_status = 'SIGNED_OFF',
                signed_off_by_user_id = :approver,
                signed_off_at = NOW(),
                updated_at = NOW()
            WHERE id = :uid
            """
        ),
        {"approver": user.user_id, "uid": unit_id},
    )
    await db.commit()
    return {"unit_id": unit_id, **result}


@curricula_router.post("/units/{unit_id}/outcomes", status_code=status.HTTP_201_CREATED)
async def add_learning_outcome(
    unit_id: str,
    payload: CreateLearningOutcomeRequest,
    user: AuthenticatedUser = Depends(require_permission("academics:curricula:write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(user.roles[0] if user.roles else "SCHOOL_ADMIN")
    if not perms["can_tag_outcomes"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role cannot tag learning outcomes.")
    outcome_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO learning_outcomes (
                id, unit_id, standard_code, statement_ar, statement_en,
                bloom_level, ministry_required, lms_lesson_ids_json, question_bank_ids_json
            )
            VALUES (
                :id, :unit_id, :std_code, :st_ar, :st_en,
                :bloom, :ministry_req, CAST(:lms_ids AS jsonb), CAST(:qb_ids AS jsonb)
            )
            """
        ),
        {
            "id": outcome_id,
            "unit_id": unit_id,
            "std_code": payload.standard_code.strip().upper(),
            "st_ar": payload.statement_ar.strip(),
            "st_en": payload.statement_en.strip(),
            "bloom": payload.bloom_level,
            "ministry_req": payload.ministry_required,
            "lms_ids": json.dumps(payload.lms_lesson_ids),
            "qb_ids": json.dumps(payload.question_bank_ids),
        },
    )
    await db.commit()
    return {"id": outcome_id, "unit_id": unit_id, "standard_code": payload.standard_code.strip().upper()}


@curricula_router.post("/pacing", status_code=status.HTTP_201_CREATED)
async def record_pacing_guide_entry(
    payload: UpsertPacingGuideRequest,
    user: AuthenticatedUser = Depends(require_permission("academics:curricula:write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    perms = resolve_curriculum_panel_permissions(user.roles[0] if user.roles else "SCHOOL_ADMIN")
    if not perms["can_edit_pacing"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role cannot update pacing guides.")
    pacing_id = str(uuid.uuid4())
    await db.execute(
        text(
            """
            INSERT INTO pacing_guides (
                id, campus_id, curriculum_id, unit_id, section_id,
                teacher_id, week_number, planned_date, completed_date, status, notes
            )
            VALUES (
                :id, :campus_id, :cid, :uid, :sid,
                :tid, :week_no, CAST(:pdate AS date), CAST(:cdate AS date), :status, :notes
            )
            """
        ),
        {
            "id": pacing_id,
            "campus_id": payload.campus_id or user.campus_id,
            "cid": payload.curriculum_id,
            "uid": payload.unit_id,
            "sid": payload.section_id,
            "tid": user.user_id,
            "week_no": payload.week_number,
            "pdate": payload.planned_date,
            "cdate": payload.completed_date,
            "status": payload.status,
            "notes": payload.notes,
        },
    )
    await db.commit()
    return {"id": pacing_id, "status": payload.status, "week_number": payload.week_number}


@curricula_router.get("/panels/{panel_role}")
async def get_role_curriculum_panel(
    panel_role: str,
    grade_code: str | None = Query(default=None),
    user: AuthenticatedUser = Depends(require_permission("academics:curricula:read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns RBAC-enforced Curriculum Control Panel payload for Ministry, Principal/HoD, Teacher, or Parent/Student."""
    perms = resolve_curriculum_panel_permissions(user.roles[0] if user.roles else "SCHOOL_ADMIN")
    requested = panel_role.strip().upper().replace("-", "_")
    allowed_map = {
        "MINISTRY": "MINISTRY_AUDITOR",
        "MINISTRY_AUDITOR": "MINISTRY_AUDITOR",
        "PRINCIPAL": "PRINCIPAL_HOD",
        "PRINCIPAL_HOD": "PRINCIPAL_HOD",
        "TEACHER": "TEACHER",
        "PARENT_STUDENT": "PARENT_STUDENT",
    }
    target_panel = allowed_map.get(requested)
    if not target_panel:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown panel '{panel_role}'.")

    # Enforce strict RBAC scoping so lower roles cannot access Principal/Ministry panels
    if target_panel == "PRINCIPAL_HOD" and perms["panel"] != "PRINCIPAL_HOD":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Principal/HoD panel requires leadership role.")
    if target_panel == "MINISTRY_AUDITOR" and perms["panel"] not in {"MINISTRY_AUDITOR", "PRINCIPAL_HOD"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Ministry compliance heatmap requires Auditor or Principal role.")

    params: dict[str, Any] = {}
    where_clauses = ["1=1"]
    if grade_code:
        where_clauses.append("c.grade_code = :grade_code")
        params["grade_code"] = validate_curriculum_grade_code(grade_code)
    if user.campus_id and perms["panel"] not in {"MINISTRY_AUDITOR"}:
        where_clauses.append("(c.campus_id IS NULL OR c.campus_id = :campus_id)")
        params["campus_id"] = user.campus_id

    rows = (
        await db.execute(
            text(
                f"""
                SELECT c.id::text, c.code, c.grade_code, c.sector_scope, c.title_ar, c.title_en,
                       c.approval_status, c.study_packet_media_url,
                       f.framework_type, f.name_ar AS framework_ar, f.name_en AS framework_en,
                       COUNT(DISTINCT u.id) AS total_units,
                       COUNT(DISTINCT u.id) FILTER (WHERE u.lesson_plan_status = 'SIGNED_OFF') AS signed_off_units,
                       COUNT(DISTINCT lo.id) FILTER (WHERE lo.ministry_required) AS ministry_outcomes_total,
                       COUNT(DISTINCT lo.id) FILTER (WHERE lo.ministry_required AND lo.mastery_pct >= 70) AS ministry_outcomes_covered
                FROM curricula c
                JOIN curriculum_frameworks f ON f.id = c.framework_id
                LEFT JOIN curriculum_units u ON u.curriculum_id = c.id
                LEFT JOIN learning_outcomes lo ON lo.unit_id = u.id
                WHERE {' AND '.join(where_clauses)}
                GROUP BY c.id, f.id
                ORDER BY c.grade_code ASC, c.code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    items = [dict(r) for r in rows]
    response: dict[str, Any] = {
        "panel": target_panel,
        "permissions": perms,
        "curricula": items,
    }
    if target_panel in {"MINISTRY_AUDITOR", "PRINCIPAL_HOD"}:
        response["compliance_heatmap"] = compute_ministry_compliance_heatmap(items)
    return response


@curricula_router.get("")
async def list_curricula(
    _user: AuthenticatedUser = Depends(require_permission("curricula.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, grade_code, sector_scope,
                       title_en, title_ar, approval_status, created_at
                FROM curricula
                ORDER BY created_at DESC
                LIMIT 200
                """
            )
        )
    ).mappings().all()
    return [{**dict(r), "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"])} for r in rows]


@curricula_router.get("/units")
async def list_curriculum_units(
    curriculum_id: str | None = None,
    _user: AuthenticatedUser = Depends(require_permission("curricula.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if curriculum_id:
        conds.append("u.curriculum_id = CAST(:cid AS uuid)")
        params["cid"] = curriculum_id
    rows = (
        await db.execute(
            text(
                f"""
                SELECT u.id::text AS id, u.curriculum_id::text AS curriculum_id,
                       c.code AS curriculum_code, c.grade_code,
                       u.unit_no, u.title_en, u.title_ar,
                       u.planned_week_start, u.planned_week_end,
                       u.actual_completion_pct::float AS actual_completion_pct,
                       u.lesson_plan_status
                FROM curriculum_units u
                JOIN curricula c ON c.id = u.curriculum_id
                WHERE {' AND '.join(conds)}
                ORDER BY c.code, u.unit_no
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@curricula_router.delete("/frameworks/{framework_id}")
async def delete_curriculum_framework(
    framework_id: str,
    _user: AuthenticatedUser = Depends(require_permission("academics:curricula:write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("UPDATE curriculum_frameworks SET is_active = FALSE WHERE id = CAST(:fid AS uuid) RETURNING id::text"),
        {"fid": framework_id},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Framework not found.")
    await db.commit()
    return {"status": "deactivated", "framework_id": framework_id}


@curricula_router.delete("/{curriculum_id}")
async def delete_curriculum(
    curriculum_id: str,
    _user: AuthenticatedUser = Depends(require_permission("academics:curricula:write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM curricula WHERE id = CAST(:cid AS uuid) RETURNING id::text"),
        {"cid": curriculum_id},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Curriculum not found.")
    await db.commit()
    return {"status": "deleted", "curriculum_id": curriculum_id}
