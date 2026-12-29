"""Higher-Ed Phase U1 FastAPI Router: Public University Portal, MOHE Admissions, Registrar Provisioning & Student Affairs."""
from __future__ import annotations

import html
import json
import os
import secrets
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
    hash_password,
    require_permission,
    resolve_campus_scope,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.academics.attendance_matrix_router import build_deprivation_report
from app.modules.documents.pdf_engine import render_branded_pdf
from app.modules.ministry_integration.service import (
    check_and_lock_ministry_quota,
    split_arabic_four_part_name,
)
from app.modules.higher_ed.service import (
    ALLOWED_HIGH_SCHOOL_STREAMS,
    evaluate_student_financial_clearance,
    evaluate_yemeni_university_eligibility,
    generate_next_academic_no,
    generate_unique_application_no,
    normalize_phone_digits,
    resolve_initial_student_password,
    validate_and_store_admission_document,
)

higher_ed_router = APIRouter(
    prefix="/api/v1/higher-ed",
    tags=["Higher-Ed Portal, Admissions & Student Affairs"],
)

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")

STUDENT_SERVICE_REQUEST_LABELS: dict[str, tuple[str, str]] = {
    "ENROLLMENT_PROOF": ("University Enrollment Proof", "إفادة قيد جامعية"),
    "FREEZE_SEMESTER": ("Freeze Registration / Semester", "طلب وقف قيد"),
    "POSTPONE_TERM": ("Postpone Academic Term", "طلب تأجيل فصل دراسي"),
    "MAJOR_TRANSFER": ("Major / Specialization Transfer", "طلب تحويل تخصص"),
    "GRADE_APPEAL": ("Grade Review / Appeal", "طلب تظلم درجات"),
    "EXAM_ENTRY_CARD": ("Exam Entry Permit Card", "بطاقة دخول الامتحان"),
    "FINANCIAL_CLEARANCE": ("Financial Clearance Certificate", "طلب إخلاء طرف مالي"),
}


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class EligibilityCheckIn(BaseModel):
    specialization_id: str | None = None
    high_school_percentage: Decimal = Field(..., ge=Decimal("0.00"), le=Decimal("100.00"))
    high_school_stream: str = Field(default="SCIENTIFIC")
    min_high_school_gpa: Decimal | None = Field(default=None, ge=Decimal("0.00"), le=Decimal("100.00"))
    allowed_high_school_streams: list[str] | None = None


class PublicAdmissionApplyIn(BaseModel):
    academic_year_label: str = Field(default="2026-2027", min_length=4, max_length=32)
    first_name_ar: str = Field(..., min_length=2, max_length=120)
    last_name_ar: str = Field(..., min_length=2, max_length=120)
    full_name_en: str | None = Field(default=None, max_length=220)
    phone_whatsapp: str = Field(..., min_length=7, max_length=40)
    email: str | None = Field(default=None, max_length=180)
    national_id_no: str | None = Field(default=None, max_length=60)
    high_school_seat_no: str | None = Field(default=None, max_length=60)
    high_school_grad_year: int | None = Field(default=2026, ge=1985, le=2035)
    high_school_percentage: Decimal = Field(..., ge=Decimal("40.00"), le=Decimal("100.00"))
    high_school_stream: Literal["SCIENTIFIC", "LITERARY", "TECHNICAL"] = "SCIENTIFIC"
    high_school_name: str | None = Field(default=None, max_length=220)
    primary_specialization_id: str
    secondary_specialization_id: str | None = None
    documents_json: list[dict[str, Any]] = Field(default_factory=list)


class FacultyCreateIn(BaseModel):
    campus_id: str | None = None
    code: str = Field(..., min_length=2, max_length=32)
    name_ar: str = Field(..., min_length=2, max_length=200)
    name_en: str = Field(..., min_length=2, max_length=200)
    dean_name_ar: str | None = Field(default=None, max_length=160)
    dean_name_en: str | None = Field(default=None, max_length=160)
    description_ar: str | None = None
    description_en: str | None = None
    is_active: bool = True


class FacultyUpdateIn(BaseModel):
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    dean_name_ar: str | None = None
    dean_name_en: str | None = None
    description_ar: str | None = None
    description_en: str | None = None
    is_active: bool | None = None


class SpecializationCreateIn(BaseModel):
    faculty_id: str
    code: str = Field(..., min_length=2, max_length=32)
    name_ar: str = Field(..., min_length=2, max_length=200)
    name_en: str = Field(..., min_length=2, max_length=200)
    degree_level: Literal["DIPLOMA", "BACHELOR", "MASTER", "PHD", "PROFESSIONAL_CERT"] = "BACHELOR"
    allowed_high_school_streams: list[Literal["SCIENTIFIC", "LITERARY", "TECHNICAL"]] = Field(
        default_factory=lambda: ["SCIENTIFIC", "LITERARY", "TECHNICAL"]
    )
    min_high_school_gpa: Decimal = Field(default=Decimal("60.00"), ge=Decimal("0.00"), le=Decimal("100.00"))
    total_credit_hours: int = Field(default=132, ge=12, le=300)
    credit_hour_fee: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    annual_tuition_fee: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    seat_capacity: int = Field(default=120, ge=0, le=5000)
    is_published_online: bool = True


class SpecializationUpdateIn(BaseModel):
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    degree_level: Literal["DIPLOMA", "BACHELOR", "MASTER", "PHD", "PROFESSIONAL_CERT"] | None = None
    allowed_high_school_streams: list[Literal["SCIENTIFIC", "LITERARY", "TECHNICAL"]] | None = None
    min_high_school_gpa: Decimal | None = Field(default=None, ge=Decimal("0.00"), le=Decimal("100.00"))
    total_credit_hours: int | None = Field(default=None, ge=12, le=300)
    credit_hour_fee: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    annual_tuition_fee: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    seat_capacity: int | None = Field(default=None, ge=0, le=5000)
    is_published_online: bool | None = None


class AdmissionReviewIn(BaseModel):
    status: Literal["UNDER_REVIEW", "ACCEPTED", "REJECTED"]
    reviewer_notes: str | None = Field(default=None, max_length=2000)


class AdmissionProvisionIn(BaseModel):
    gender: Literal["MALE", "FEMALE"] = "MALE"
    date_of_birth: date | None = None
    reviewer_notes: str | None = Field(default=None, max_length=2000)
    academic_year_id: str | None = None


class StudentServiceRequestCreateIn(BaseModel):
    student_id: str | None = None
    request_type: Literal[
        "ENROLLMENT_PROOF",
        "FREEZE_SEMESTER",
        "POSTPONE_TERM",
        "MAJOR_TRANSFER",
        "GRADE_APPEAL",
        "EXAM_ENTRY_CARD",
        "FINANCIAL_CLEARANCE",
    ]
    semester_label: str | None = Field(default="Fall 2026-2027", max_length=64)
    payload_json: dict[str, Any] = Field(default_factory=dict)


class StudentServiceRequestDecideIn(BaseModel):
    status: Literal["APPROVED", "REJECTED"]
    decision_notes: str | None = Field(default=None, max_length=2000)


def _serialize_spec(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "faculty_id": str(row["faculty_id"]),
        "faculty_code": row.get("faculty_code"),
        "faculty_name_ar": row.get("faculty_name_ar"),
        "faculty_name_en": row.get("faculty_name_en"),
        "program_grade_id": str(row["program_grade_id"]) if row.get("program_grade_id") else None,
        "code": row["code"],
        "name_ar": row["name_ar"],
        "name_en": row["name_en"],
        "degree_level": row["degree_level"],
        "allowed_high_school_streams": list(row.get("allowed_high_school_streams") or []),
        "min_high_school_gpa": float(row["min_high_school_gpa"]),
        "total_credit_hours": int(row["total_credit_hours"]),
        "credit_hour_fee": float(row["credit_hour_fee"]),
        "annual_tuition_fee": float(row["annual_tuition_fee"]),
        "seat_capacity": int(row["seat_capacity"]),
        "is_published_online": bool(row["is_published_online"]),
    }


async def _resolve_target_student(
    db: AsyncSession,
    *,
    current_user: AuthenticatedUser,
    requested_student_id: str | None,
) -> dict[str, Any]:
    """Resolves student record with strict self-only enforcement for students and campus ABAC for staff."""
    is_staff = has_permission(current_user.permissions, "higher_ed.student_affairs.read")

    if requested_student_id and is_staff:
        row = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id, s.user_id::text AS user_id, s.admission_no,
                           s.national_id, s.full_name_en, s.full_name_ar, s.status,
                           se.campus_id::text AS campus_id,
                           se.academic_year_id::text AS academic_year_id,
                           se.program_grade_id::text AS program_grade_id,
                           se.section_id::text AS section_id,
                           pg.code AS program_code, pg.name_en AS program_name_en, pg.name_ar AS program_name_ar,
                           ay.code AS academic_year_code, ay.name_en AS academic_year_en, ay.name_ar AS academic_year_ar,
                           us.name_en AS spec_name_en, us.name_ar AS spec_name_ar,
                           uf.name_en AS faculty_name_en, uf.name_ar AS faculty_name_ar
                    FROM students s
                    LEFT JOIN LATERAL (
                        SELECT campus_id, academic_year_id, program_grade_id, section_id
                        FROM student_enrollments
                        WHERE student_id = s.id
                        ORDER BY enrolled_at DESC
                        LIMIT 1
                    ) se ON TRUE
                    LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                    LEFT JOIN academic_years ay ON ay.id = se.academic_year_id
                    LEFT JOIN university_specializations us ON us.program_grade_id = se.program_grade_id
                    LEFT JOIN university_faculties uf ON uf.id = us.faculty_id
                    WHERE s.id = CAST(:sid AS uuid)
                    LIMIT 1
                    """
                ),
                {"sid": requested_student_id},
            )
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found.")
        if row["campus_id"]:
            assert_campus_access(current_user, row["campus_id"])
        return dict(row)

    # Self lookup for STUDENT (or staff without explicit student_id)
    row = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.user_id::text AS user_id, s.admission_no,
                       s.national_id, s.full_name_en, s.full_name_ar, s.status,
                       se.campus_id::text AS campus_id,
                       se.academic_year_id::text AS academic_year_id,
                       se.program_grade_id::text AS program_grade_id,
                       se.section_id::text AS section_id,
                       pg.code AS program_code, pg.name_en AS program_name_en, pg.name_ar AS program_name_ar,
                       ay.code AS academic_year_code, ay.name_en AS academic_year_en, ay.name_ar AS academic_year_ar,
                       us.name_en AS spec_name_en, us.name_ar AS spec_name_ar,
                       uf.name_en AS faculty_name_en, uf.name_ar AS faculty_name_ar
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT campus_id, academic_year_id, program_grade_id, section_id
                    FROM student_enrollments
                    WHERE student_id = s.id
                    ORDER BY enrolled_at DESC
                    LIMIT 1
                ) se ON TRUE
                LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                LEFT JOIN academic_years ay ON ay.id = se.academic_year_id
                LEFT JOIN university_specializations us ON us.program_grade_id = se.program_grade_id
                LEFT JOIN university_faculties uf ON uf.id = us.faculty_id
                WHERE s.user_id = CAST(:uid AS uuid)
                LIMIT 1
                """
            ),
            {"uid": current_user.user_id},
        )
    ).mappings().first()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No student academic profile is linked to this account.",
        )
    if requested_student_id and str(requested_student_id) != str(row["id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Students may only access their own academic and student affairs records.",
        )
    return dict(row)


# ------------------------------------------------------------------
# 1. Public University Catalog & MOHE Electronic Admission
# ------------------------------------------------------------------
@higher_ed_router.get("/public/faculties-programs")
async def public_list_faculties_and_programs(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns live published faculties, MOHE specializations, fees, and required admission documents."""
    fac_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, code,
                       name_ar, name_en, dean_name_ar, dean_name_en,
                       description_ar, description_en, is_active
                FROM university_faculties
                WHERE is_active = TRUE
                ORDER BY code ASC
                """
            )
        )
    ).mappings().all()

    spec_rows = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.faculty_id::text AS faculty_id,
                       f.code AS faculty_code, f.name_ar AS faculty_name_ar, f.name_en AS faculty_name_en,
                       s.program_grade_id::text AS program_grade_id,
                       s.code, s.name_ar, s.name_en, s.degree_level,
                       s.allowed_high_school_streams, s.min_high_school_gpa,
                       s.total_credit_hours, s.credit_hour_fee, s.annual_tuition_fee,
                       s.seat_capacity, s.is_published_online
                FROM university_specializations s
                JOIN university_faculties f ON f.id = s.faculty_id
                WHERE f.is_active = TRUE AND s.is_published_online = TRUE
                ORDER BY f.code ASC, s.min_high_school_gpa DESC, s.code ASC
                """
            )
        )
    ).mappings().all()

    req_docs_rows = (
        await db.execute(
            text(
                """
                SELECT category, title_en, title_ar, is_mandatory
                FROM document_requirement_checklists
                WHERE target_role = 'ADMISSION' AND is_active = TRUE
                ORDER BY is_mandatory DESC, title_en ASC
                """
            )
        )
    ).mappings().all()

    required_documents = [dict(r) for r in req_docs_rows] or [
        {
            "category": "TRANSCRIPT",
            "title_en": "Original High School Certificate (MOE Accredited)",
            "title_ar": "أصل استمارة الثانوية العامة (معتمدة من وزارة التربية)",
            "is_mandatory": True,
        },
        {
            "category": "ID_PASSPORT",
            "title_en": "Copy of National ID / Passport",
            "title_ar": "صورة البطاقة الشخصية أو جواز السفر",
            "is_mandatory": True,
        },
        {
            "category": "OTHER",
            "title_en": "6 Recent Passport-Size Photos (White Background)",
            "title_ar": "6 صور شخصية حديثة خلفية بيضاء",
            "is_mandatory": True,
        },
    ]

    specs = [_serialize_spec(dict(r)) for r in spec_rows]
    specs_by_fac: dict[str, list[dict[str, Any]]] = {}
    for sp in specs:
        specs_by_fac.setdefault(sp["faculty_id"], []).append(sp)

    faculties = [
        {
            **dict(f),
            "specializations": specs_by_fac.get(str(f["id"]), []),
        }
        for f in fac_rows
    ]

    return {
        "tenant_slug": tenant.slug,
        "institution_type": tenant.institution_type,
        "currency_code": tenant.currency_code,
        "faculties": faculties,
        "specializations": specs,
        "required_documents": required_documents,
    }


@higher_ed_router.post("/public/admissions/check-eligibility")
async def public_check_admission_eligibility(
    payload: EligibilityCheckIn,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Real-time MOHE GPA & High-School Stream eligibility verification."""
    stream = payload.high_school_stream.strip().upper()
    if stream not in ALLOWED_HIGH_SCHOOL_STREAMS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="high_school_stream must be one of SCIENTIFIC, LITERARY, or TECHNICAL.",
        )

    spec_dict: dict[str, Any]
    if payload.specialization_id:
        row = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id, s.faculty_id::text AS faculty_id,
                           f.code AS faculty_code, f.name_ar AS faculty_name_ar, f.name_en AS faculty_name_en,
                           s.program_grade_id::text AS program_grade_id,
                           s.code, s.name_ar, s.name_en, s.degree_level,
                           s.allowed_high_school_streams, s.min_high_school_gpa,
                           s.total_credit_hours, s.credit_hour_fee, s.annual_tuition_fee,
                           s.seat_capacity, s.is_published_online
                    FROM university_specializations s
                    JOIN university_faculties f ON f.id = s.faculty_id
                    WHERE s.id = CAST(:sid AS uuid) AND f.is_active = TRUE
                    LIMIT 1
                    """
                ),
                {"sid": payload.specialization_id},
            )
        ).mappings().first()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Requested specialization was not found.",
            )
        spec_dict = _serialize_spec(dict(row))
    else:
        spec_dict = {
            "min_high_school_gpa": float(payload.min_high_school_gpa or Decimal("60.00")),
            "allowed_high_school_streams": payload.allowed_high_school_streams
            or ["SCIENTIFIC", "LITERARY", "TECHNICAL"],
            "name_ar": "التخصص المحدد",
            "name_en": "Selected Specialization",
        }

    result = evaluate_yemeni_university_eligibility(
        high_school_percentage=payload.high_school_percentage,
        high_school_stream=stream,
        specialization=spec_dict,
    )
    return {
        **result,
        "specialization": spec_dict if payload.specialization_id else None,
        "tenant_slug": tenant.slug,
    }


@higher_ed_router.post("/public/admissions/upload-document", status_code=status.HTTP_201_CREATED)
async def public_upload_admission_document(
    request: Request,
    file: UploadFile = File(...),
    document_type: str = Query(default="HIGH_SCHOOL_CERT", max_length=60),
    tenant: TenantContext = Depends(resolve_tenant),
) -> dict[str, Any]:
    """Uploads an applicant admission document (.pdf/.png/.jpg/.webp) with magic-byte validation."""
    from app.core.tenancy import redis_client
    from app.modules.auth.password_policy import check_redis_rate_limit

    client_ip = (request.headers.get("X-Real-IP") or (request.client.host if request.client else "unknown")).strip()
    allowed, _ = await check_redis_rate_limit(redis_client, f"pub_upload_he:{tenant.tenant_id}:{client_ip}", 20, 300)
    if not allowed:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many document uploads. Please wait.")

    raw_bytes = await file.read()
    try:
        stored = validate_and_store_admission_document(
            media_root=MEDIA_ROOT,
            tenant_slug=tenant.slug,
            raw_bytes=raw_bytes,
            content_type=file.content_type or "",
            original_filename=file.filename,
            media_base_url=MEDIA_BASE_URL,
        )
    except ValueError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "exceeds maximum" in str(exc).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    return {
        **stored,
        "document_type": document_type.strip().upper(),
    }


@higher_ed_router.post("/public/admissions/apply", status_code=status.HTTP_201_CREATED)
async def public_submit_university_admission(
    request: Request,
    background_tasks: BackgroundTasks,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Submits a Yemeni electronic admission application (JSON or multipart with optional documents)."""
    content_type = (request.headers.get("content-type") or "").lower()
    uploaded_docs: list[dict[str, Any]] = []

    if "multipart/form-data" in content_type:
        form = await request.form()
        raw_data: dict[str, Any] = {}
        for key, val in form.multi_items():
            if hasattr(val, "read") and hasattr(val, "filename"):
                raw_bytes = await val.read()
                if raw_bytes:
                    try:
                        doc_meta = validate_and_store_admission_document(
                            media_root=MEDIA_ROOT,
                            tenant_slug=tenant.slug,
                            raw_bytes=raw_bytes,
                            content_type=getattr(val, "content_type", "") or "",
                            original_filename=getattr(val, "filename", None),
                            media_base_url=MEDIA_BASE_URL,
                        )
                    except ValueError as exc:
                        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
                    uploaded_docs.append({**doc_meta, "document_type": key.upper()})
            else:
                if key == "documents_json" and isinstance(val, str) and val.strip():
                    try:
                        parsed_docs = json.loads(val)
                        if isinstance(parsed_docs, list):
                            uploaded_docs.extend(parsed_docs)
                    except json.JSONDecodeError:
                        pass
                else:
                    raw_data[key] = val
        raw_data["documents_json"] = uploaded_docs
        try:
            payload = PublicAdmissionApplyIn.model_validate(raw_data)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    else:
        try:
            body = await request.json()
            payload = PublicAdmissionApplyIn.model_validate(body)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    spec_row = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.faculty_id::text AS faculty_id,
                       f.code AS faculty_code, f.name_ar AS faculty_name_ar, f.name_en AS faculty_name_en,
                       s.program_grade_id::text AS program_grade_id,
                       s.code, s.name_ar, s.name_en, s.degree_level,
                       s.allowed_high_school_streams, s.min_high_school_gpa,
                       s.total_credit_hours, s.credit_hour_fee, s.annual_tuition_fee,
                       s.seat_capacity, s.is_published_online
                FROM university_specializations s
                JOIN university_faculties f ON f.id = s.faculty_id
                WHERE s.id = CAST(:sid AS uuid) AND f.is_active = TRUE AND s.is_published_online = TRUE
                LIMIT 1
                """
            ),
            {"sid": payload.primary_specialization_id},
        )
    ).mappings().first()
    if not spec_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected primary specialization is not available for online admission.",
        )

    spec_dict = _serialize_spec(dict(spec_row))
    eligibility = evaluate_yemeni_university_eligibility(
        high_school_percentage=payload.high_school_percentage,
        high_school_stream=payload.high_school_stream,
        specialization=spec_dict,
    )
    if not eligibility["eligible"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "MOHE_ELIGIBILITY_FAILED",
                "message_ar": " ".join(eligibility["reasons_ar"]),
                "message_en": " ".join(eligibility["reasons_en"]),
                "reasons_ar": eligibility["reasons_ar"],
                "reasons_en": eligibility["reasons_en"],
                "min_high_school_gpa": eligibility["min_high_school_gpa"],
                "allowed_high_school_streams": eligibility["allowed_high_school_streams"],
            },
        )

    secondary_spec_id: str | None = None
    if payload.secondary_specialization_id:
        sec_exists = (
            await db.execute(
                text(
                    "SELECT id::text FROM university_specializations WHERE id = CAST(:sid AS uuid) LIMIT 1"
                ),
                {"sid": payload.secondary_specialization_id},
            )
        ).scalar_one_or_none()
        if sec_exists:
            secondary_spec_id = sec_exists

    application_no = await generate_unique_application_no(
        db, academic_year_label=payload.academic_year_label
    )

    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO university_admission_applications (
                    application_no, academic_year_label,
                    first_name_ar, last_name_ar, full_name_en,
                    phone_whatsapp, email, national_id_no,
                    high_school_seat_no, high_school_grad_year,
                    high_school_percentage, high_school_stream, high_school_name,
                    primary_specialization_id, secondary_specialization_id,
                    eligibility_passed, documents_json, status
                )
                VALUES (
                    :app_no, :ay_label,
                    :first_ar, :last_ar, :full_en,
                    :phone, :email, :nid,
                    :seat_no, :grad_year,
                    CAST(:hs_pct AS numeric), :hs_stream, :hs_name,
                    CAST(:prim_spec AS uuid), CAST(:sec_spec AS uuid),
                    TRUE, CAST(:docs AS jsonb), 'SUBMITTED'
                )
                RETURNING id::text AS id, application_no, status, eligibility_passed, created_at
                """
            ),
            {
                "app_no": application_no,
                "ay_label": payload.academic_year_label.strip(),
                "first_ar": payload.first_name_ar.strip(),
                "last_ar": payload.last_name_ar.strip(),
                "full_en": payload.full_name_en.strip() if payload.full_name_en else None,
                "phone": payload.phone_whatsapp.strip(),
                "email": payload.email.strip().lower() if payload.email else None,
                "nid": payload.national_id_no.strip() if payload.national_id_no else None,
                "seat_no": payload.high_school_seat_no.strip() if payload.high_school_seat_no else None,
                "grad_year": payload.high_school_grad_year,
                "hs_pct": str(payload.high_school_percentage),
                "hs_stream": payload.high_school_stream,
                "hs_name": payload.high_school_name.strip() if payload.high_school_name else None,
                "prim_spec": spec_dict["id"],
                "sec_spec": secondary_spec_id,
                "docs": json.dumps(payload.documents_json or [], ensure_ascii=False),
            },
        )
    ).mappings().first()

    from app.modules.communications.notification_engine import enqueue_domain_event_notifications
    from app.modules.sis.router import build_application_status_token
    from app.modules.users.service import tenant_public_base_url

    tracking_token = build_application_status_token(tenant.slug, inserted["application_no"])
    base_url = tenant_public_base_url(tenant.slug, tenant.custom_domain)
    tracking_url = f"{base_url}/apply/status/{tracking_token}"
    applicant_name = f"{payload.first_name_ar.strip()} {payload.last_name_ar.strip()}".strip()

    await enqueue_domain_event_notifications(
        db,
        tenant,
        event_code="ADMISSION_SUBMITTED",
        email=payload.email.strip().lower() if payload.email else None,
        phone=payload.phone_whatsapp.strip(),
        locale=tenant.default_locale or "ar",
        variables={
            "student_name": applicant_name,
            "application_no": inserted["application_no"],
            "tracking_url": tracking_url,
            "course_name": spec_dict["name_ar"],
        },
        metadata={
            "application_id": inserted["id"],
            "application_no": inserted["application_no"],
            "status_tracking_token": tracking_token,
        },
        background_tasks=background_tasks,
    )

    return {
        "id": inserted["id"],
        "application_no": inserted["application_no"],
        "status_tracking_token": tracking_token,
        "tracking_url": tracking_url,
        "status": inserted["status"],
        "eligibility_passed": bool(inserted["eligibility_passed"]),
        "specialization": spec_dict,
        "documents_count": len(payload.documents_json or []),
        "created_at": inserted["created_at"].isoformat() if inserted["created_at"] else None,
    }


@higher_ed_router.get("/public/admissions/track")
async def public_track_admission_application(
    application_no: str = Query(..., min_length=4, max_length=40),
    phone: str = Query(..., min_length=6, max_length=40),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Public admission status & issued Academic ID lookup (requires matching application_no + phone)."""
    row = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.application_no, a.academic_year_label,
                       a.first_name_ar, a.last_name_ar, a.full_name_en,
                       a.phone_whatsapp, a.high_school_percentage, a.high_school_stream,
                       a.eligibility_passed, a.status, a.issued_academic_no,
                       a.reviewer_notes, a.created_at, a.updated_at,
                       s.code AS specialization_code, s.name_ar AS specialization_name_ar,
                       s.name_en AS specialization_name_en,
                       f.name_ar AS faculty_name_ar, f.name_en AS faculty_name_en
                FROM university_admission_applications a
                JOIN university_specializations s ON s.id = a.primary_specialization_id
                JOIN university_faculties f ON f.id = s.faculty_id
                WHERE LOWER(a.application_no) = LOWER(:app_no)
                LIMIT 1
                """
            ),
            {"app_no": application_no.strip()},
        )
    ).mappings().first()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Admission application not found. Check your application number and phone.",
        )

    stored_digits = normalize_phone_digits(row["phone_whatsapp"])
    provided_digits = normalize_phone_digits(phone)
    if not stored_digits or not provided_digits or stored_digits != provided_digits:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Admission application not found. Check your application number and phone.",
        )

    return {
        "tenant_slug": tenant.slug,
        "application_no": row["application_no"],
        "academic_year_label": row["academic_year_label"],
        "applicant_name_ar": f"{row['first_name_ar']} {row['last_name_ar']}".strip(),
        "full_name_en": row["full_name_en"],
        "high_school_percentage": float(row["high_school_percentage"]),
        "high_school_stream": row["high_school_stream"],
        "eligibility_passed": bool(row["eligibility_passed"]),
        "status": row["status"],
        "issued_academic_no": row["issued_academic_no"],
        "specialization_code": row["specialization_code"],
        "specialization_name_ar": row["specialization_name_ar"],
        "specialization_name_en": row["specialization_name_en"],
        "faculty_name_ar": row["faculty_name_ar"],
        "faculty_name_en": row["faculty_name_en"],
        "reviewer_notes": row["reviewer_notes"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


# ------------------------------------------------------------------
# 2. Admin Catalog Management (Faculties & Specializations)
# ------------------------------------------------------------------
@higher_ed_router.get("/faculties")
async def list_faculties(
    campus_id: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("higher_ed.catalog.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    from uuid import UUID as _UUID

    eff_campus, allowed_campuses = resolve_campus_scope(
        current_user, _UUID(campus_id) if campus_id else None
    )
    where_clauses = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus:
        where_clauses.append("(campus_id = CAST(:cid AS uuid) OR campus_id IS NULL)")
        params["cid"] = str(eff_campus)
    elif allowed_campuses is not None:
        where_clauses.append("(campus_id = ANY(CAST(:cids AS uuid[])) OR campus_id IS NULL)")
        params["cids"] = [str(c) for c in allowed_campuses]

    rows = (
        await db.execute(
            text(
                f"""
                SELECT f.id::text AS id, f.campus_id::text AS campus_id, f.code,
                       f.name_ar, f.name_en, f.dean_name_ar, f.dean_name_en,
                       f.description_ar, f.description_en, f.is_active,
                       (SELECT COUNT(*)::int FROM university_specializations s WHERE s.faculty_id = f.id) AS specializations_count
                FROM university_faculties f
                WHERE {' AND '.join(where_clauses)}
                ORDER BY f.code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@higher_ed_router.post("/faculties", status_code=status.HTTP_201_CREATED)
async def create_faculty(
    payload: FacultyCreateIn,
    current_user: AuthenticatedUser = Depends(require_permission("higher_ed.catalog.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    target_campus = payload.campus_id
    if target_campus:
        assert_campus_access(current_user, target_campus)
    else:
        target_campus = (
            await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
        ).scalar_one_or_none()

    existing = (
        await db.execute(
            text("SELECT 1 FROM university_faculties WHERE UPPER(code) = UPPER(:code) LIMIT 1"),
            {"code": payload.code.strip()},
        )
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Faculty code already exists.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO university_faculties (
                    campus_id, code, name_ar, name_en,
                    dean_name_ar, dean_name_en, description_ar, description_en, is_active
                )
                VALUES (
                    CAST(:cid AS uuid), :code, :name_ar, :name_en,
                    :dean_ar, :dean_en, :desc_ar, :desc_en, :is_active
                )
                RETURNING id::text AS id, campus_id::text AS campus_id, code,
                          name_ar, name_en, dean_name_ar, dean_name_en,
                          description_ar, description_en, is_active
                """
            ),
            {
                "cid": target_campus,
                "code": payload.code.strip().upper(),
                "name_ar": payload.name_ar.strip(),
                "name_en": payload.name_en.strip(),
                "dean_ar": payload.dean_name_ar,
                "dean_en": payload.dean_name_en,
                "desc_ar": payload.description_ar,
                "desc_en": payload.description_en,
                "is_active": payload.is_active,
            },
        )
    ).mappings().first()
    return dict(row)


@higher_ed_router.patch("/faculties/{faculty_id}")
async def update_faculty(
    faculty_id: str,
    payload: FacultyUpdateIn,
    current_user: AuthenticatedUser = Depends(require_permission("higher_ed.catalog.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, campus_id::text AS campus_id FROM university_faculties WHERE id = CAST(:fid AS uuid)"),
            {"fid": faculty_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Faculty not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    updates: list[str] = []
    params: dict[str, Any] = {"fid": faculty_id}
    for col in ("name_ar", "name_en", "dean_name_ar", "dean_name_en", "description_ar", "description_en", "is_active"):
        val = getattr(payload, col)
        if val is not None:
            updates.append(f"{col} = :{col}")
            params[col] = val.strip() if isinstance(val, str) else val
    if updates:
        updates.append("updated_at = NOW()")
        await db.execute(
            text(f"UPDATE university_faculties SET {', '.join(updates)} WHERE id = CAST(:fid AS uuid)"),
            params,
        )
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, code,
                       name_ar, name_en, dean_name_ar, dean_name_en,
                       description_ar, description_en, is_active
                FROM university_faculties
                WHERE id = CAST(:fid AS uuid)
                """
            ),
            {"fid": faculty_id},
        )
    ).mappings().first()
    return dict(row)


@higher_ed_router.get("/specializations")
async def list_specializations(
    faculty_id: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("higher_ed.catalog.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    _eff, allowed_campuses = resolve_campus_scope(current_user, None)
    where_clauses = ["1=1"]
    params: dict[str, Any] = {}
    if faculty_id:
        where_clauses.append("s.faculty_id = CAST(:fid AS uuid)")
        params["fid"] = faculty_id
    if allowed_campuses is not None:
        where_clauses.append("(f.campus_id = ANY(CAST(:cids AS uuid[])) OR f.campus_id IS NULL)")
        params["cids"] = [str(c) for c in allowed_campuses]

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS id, s.faculty_id::text AS faculty_id,
                       f.code AS faculty_code, f.name_ar AS faculty_name_ar, f.name_en AS faculty_name_en,
                       s.program_grade_id::text AS program_grade_id,
                       s.code, s.name_ar, s.name_en, s.degree_level,
                       s.allowed_high_school_streams, s.min_high_school_gpa,
                       s.total_credit_hours, s.credit_hour_fee, s.annual_tuition_fee,
                       s.seat_capacity, s.is_published_online
                FROM university_specializations s
                JOIN university_faculties f ON f.id = s.faculty_id
                WHERE {' AND '.join(where_clauses)}
                ORDER BY f.code ASC, s.min_high_school_gpa DESC, s.code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [_serialize_spec(dict(r)) for r in rows]


@higher_ed_router.post("/specializations", status_code=status.HTTP_201_CREATED)
async def create_specialization(
    payload: SpecializationCreateIn,
    current_user: AuthenticatedUser = Depends(require_permission("higher_ed.catalog.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    fac = (
        await db.execute(
            text(
                "SELECT id::text AS id, campus_id::text AS campus_id, code, name_ar, name_en FROM university_faculties WHERE id = CAST(:fid AS uuid)"
            ),
            {"fid": payload.faculty_id},
        )
    ).mappings().first()
    if not fac:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Faculty not found.")
    if fac["campus_id"]:
        assert_campus_access(current_user, fac["campus_id"])

    campus_id = fac["campus_id"] or (
        await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
    ).scalar_one()

    code_upper = payload.code.strip().upper()
    exists = (
        await db.execute(
            text("SELECT 1 FROM university_specializations WHERE UPPER(code) = :code LIMIT 1"),
            {"code": code_upper},
        )
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Specialization code already exists.")

    # Auto-link cleanly to `programs_or_grades` with `level_type = 'UNIVERSITY_PROGRAM'`
    pg_id = (
        await db.execute(
            text(
                """
                INSERT INTO programs_or_grades (
                    campus_id, level_type, stage_code, code,
                    name_en, name_ar, required_credit_hours, sequence_order
                )
                VALUES (
                    CAST(:cid AS uuid), 'UNIVERSITY_PROGRAM', 'UNIVERSITY', :code,
                    :name_en, :name_ar, :credits, 50
                )
                ON CONFLICT (campus_id, code) DO UPDATE
                SET level_type = 'UNIVERSITY_PROGRAM',
                    required_credit_hours = EXCLUDED.required_credit_hours
                RETURNING id::text
                """
            ),
            {
                "cid": campus_id,
                "code": code_upper,
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "credits": payload.total_credit_hours,
            },
        )
    ).scalar_one()

    row = (
        await db.execute(
            text(
                """
                INSERT INTO university_specializations (
                    faculty_id, program_grade_id, code, name_ar, name_en,
                    degree_level, allowed_high_school_streams, min_high_school_gpa,
                    total_credit_hours, credit_hour_fee, annual_tuition_fee,
                    seat_capacity, is_published_online
                )
                VALUES (
                    CAST(:fid AS uuid), CAST(:pg_id AS uuid), :code, :name_ar, :name_en,
                    :deg, CAST(:streams AS jsonb), CAST(:min_gpa AS numeric),
                    :credits, CAST(:ch_fee AS numeric), CAST(:annual_fee AS numeric),
                    :cap, :pub
                )
                RETURNING id::text AS id, faculty_id::text AS faculty_id,
                          program_grade_id::text AS program_grade_id,
                          code, name_ar, name_en, degree_level,
                          allowed_high_school_streams, min_high_school_gpa,
                          total_credit_hours, credit_hour_fee, annual_tuition_fee,
                          seat_capacity, is_published_online
                """
            ),
            {
                "fid": payload.faculty_id,
                "pg_id": pg_id,
                "code": code_upper,
                "name_ar": payload.name_ar.strip(),
                "name_en": payload.name_en.strip(),
                "deg": payload.degree_level,
                "streams": json.dumps(list(payload.allowed_high_school_streams)),
                "min_gpa": str(payload.min_high_school_gpa),
                "credits": payload.total_credit_hours,
                "ch_fee": str(payload.credit_hour_fee),
                "annual_fee": str(payload.annual_tuition_fee),
                "cap": payload.seat_capacity,
                "pub": payload.is_published_online,
            },
        )
    ).mappings().first()
    return _serialize_spec(
        {
            **dict(row),
            "faculty_code": fac["code"],
            "faculty_name_ar": fac["name_ar"],
            "faculty_name_en": fac["name_en"],
        }
    )


@higher_ed_router.patch("/specializations/{spec_id}")
async def update_specialization(
    spec_id: str,
    payload: SpecializationUpdateIn,
    current_user: AuthenticatedUser = Depends(require_permission("higher_ed.catalog.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, f.campus_id::text AS campus_id
                FROM university_specializations s
                JOIN university_faculties f ON f.id = s.faculty_id
                WHERE s.id = CAST(:sid AS uuid)
                """
            ),
            {"sid": spec_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Specialization not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    updates: list[str] = []
    params: dict[str, Any] = {"sid": spec_id}
    if payload.name_ar is not None:
        updates.append("name_ar = :name_ar")
        params["name_ar"] = payload.name_ar.strip()
    if payload.name_en is not None:
        updates.append("name_en = :name_en")
        params["name_en"] = payload.name_en.strip()
    if payload.degree_level is not None:
        updates.append("degree_level = :degree_level")
        params["degree_level"] = payload.degree_level
    if payload.allowed_high_school_streams is not None:
        updates.append("allowed_high_school_streams = CAST(:streams AS jsonb)")
        params["streams"] = json.dumps(list(payload.allowed_high_school_streams))
    if payload.min_high_school_gpa is not None:
        updates.append("min_high_school_gpa = CAST(:min_gpa AS numeric)")
        params["min_gpa"] = str(payload.min_high_school_gpa)
    if payload.total_credit_hours is not None:
        updates.append("total_credit_hours = :credits")
        params["credits"] = payload.total_credit_hours
    if payload.credit_hour_fee is not None:
        updates.append("credit_hour_fee = CAST(:ch_fee AS numeric)")
        params["ch_fee"] = str(payload.credit_hour_fee)
    if payload.annual_tuition_fee is not None:
        updates.append("annual_tuition_fee = CAST(:annual_fee AS numeric)")
        params["annual_fee"] = str(payload.annual_tuition_fee)
    if payload.seat_capacity is not None:
        updates.append("seat_capacity = :cap")
        params["cap"] = payload.seat_capacity
    if payload.is_published_online is not None:
        updates.append("is_published_online = :pub")
        params["pub"] = payload.is_published_online

    if updates:
        updates.append("updated_at = NOW()")
        await db.execute(
            text(f"UPDATE university_specializations SET {', '.join(updates)} WHERE id = CAST(:sid AS uuid)"),
            params,
        )

    row = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.faculty_id::text AS faculty_id,
                       f.code AS faculty_code, f.name_ar AS faculty_name_ar, f.name_en AS faculty_name_en,
                       s.program_grade_id::text AS program_grade_id,
                       s.code, s.name_ar, s.name_en, s.degree_level,
                       s.allowed_high_school_streams, s.min_high_school_gpa,
                       s.total_credit_hours, s.credit_hour_fee, s.annual_tuition_fee,
                       s.seat_capacity, s.is_published_online
                FROM university_specializations s
                JOIN university_faculties f ON f.id = s.faculty_id
                WHERE s.id = CAST(:sid AS uuid)
                """
            ),
            {"sid": spec_id},
        )
    ).mappings().first()
    return _serialize_spec(dict(row))


# ------------------------------------------------------------------
# 3. Registrar Admissions Review & 1-Click Student Provisioning
# ------------------------------------------------------------------
@higher_ed_router.get("/admissions/applications")
async def list_university_admission_applications(
    status_filter: str | None = Query(default=None, alias="status"),
    specialization_id: str | None = Query(default=None),
    search: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("higher_ed.admissions.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    _eff, allowed_campuses = resolve_campus_scope(current_user, None)
    where_clauses = ["1=1"]
    params: dict[str, Any] = {}
    if status_filter:
        where_clauses.append("a.status = :st")
        params["st"] = status_filter.strip().upper()
    if specialization_id:
        where_clauses.append("a.primary_specialization_id = CAST(:sid AS uuid)")
        params["sid"] = specialization_id
    if search and search.strip():
        where_clauses.append(
            "(a.application_no ILIKE :q OR a.first_name_ar ILIKE :q OR a.last_name_ar ILIKE :q "
            "OR COALESCE(a.full_name_en, '') ILIKE :q OR a.phone_whatsapp ILIKE :q "
            "OR COALESCE(a.issued_academic_no, '') ILIKE :q)"
        )
        params["q"] = f"%{search.strip()}%"
    if allowed_campuses is not None:
        where_clauses.append("(f.campus_id = ANY(CAST(:cids AS uuid[])) OR f.campus_id IS NULL)")
        params["cids"] = [str(c) for c in allowed_campuses]

    rows = (
        await db.execute(
            text(
                f"""
                SELECT a.id::text AS id, a.application_no, a.academic_year_label,
                       a.first_name_ar, a.last_name_ar, a.full_name_en,
                       a.phone_whatsapp, a.email, a.national_id_no,
                       a.high_school_seat_no, a.high_school_grad_year,
                       a.high_school_percentage, a.high_school_stream, a.high_school_name,
                       a.primary_specialization_id::text AS primary_specialization_id,
                       a.secondary_specialization_id::text AS secondary_specialization_id,
                       a.eligibility_passed, a.documents_json, a.status,
                       a.issued_academic_no, a.provisioned_student_id::text AS provisioned_student_id,
                       a.reviewer_notes, a.created_at, a.updated_at,
                       s.code AS specialization_code, s.name_ar AS specialization_name_ar,
                       s.name_en AS specialization_name_en, s.min_high_school_gpa,
                       f.name_ar AS faculty_name_ar, f.name_en AS faculty_name_en
                FROM university_admission_applications a
                JOIN university_specializations s ON s.id = a.primary_specialization_id
                JOIN university_faculties f ON f.id = s.faculty_id
                WHERE {' AND '.join(where_clauses)}
                ORDER BY a.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()

    items: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["high_school_percentage"] = float(d["high_school_percentage"])
        d["min_high_school_gpa"] = float(d["min_high_school_gpa"])
        d["created_at"] = d["created_at"].isoformat() if d.get("created_at") else None
        d["updated_at"] = d["updated_at"].isoformat() if d.get("updated_at") else None
        items.append(d)
    return items


@higher_ed_router.patch("/admissions/applications/{application_id}/review")
async def review_university_admission_application(
    application_id: str,
    payload: AdmissionReviewIn,
    current_user: AuthenticatedUser = Depends(require_permission("higher_ed.admissions.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    app_row = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.status, f.campus_id::text AS campus_id
                FROM university_admission_applications a
                JOIN university_specializations s ON s.id = a.primary_specialization_id
                JOIN university_faculties f ON f.id = s.faculty_id
                WHERE a.id = CAST(:aid AS uuid)
                """
            ),
            {"aid": application_id},
        )
    ).mappings().first()
    if not app_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admission application not found.")
    if app_row["campus_id"]:
        assert_campus_access(current_user, app_row["campus_id"])
    if app_row["status"] == "PROVISIONED_STUDENT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Application is already provisioned into an active university student account.",
        )

    updated = (
        await db.execute(
            text(
                """
                UPDATE university_admission_applications
                SET status = :st,
                    reviewer_notes = COALESCE(:notes, reviewer_notes),
                    updated_at = NOW()
                WHERE id = CAST(:aid AS uuid)
                RETURNING id::text AS id, application_no, status, reviewer_notes, updated_at
                """
            ),
            {
                "aid": application_id,
                "st": payload.status,
                "notes": payload.reviewer_notes,
            },
        )
    ).mappings().first()
    d = dict(updated)
    d["updated_at"] = d["updated_at"].isoformat() if d.get("updated_at") else None
    return d


@higher_ed_router.post("/admissions/applications/{application_id}/accept-and-provision")
async def accept_and_provision_university_student(
    application_id: str,
    background_tasks: BackgroundTasks,
    payload: AdmissionProvisionIn | None = None,
    current_user: AuthenticatedUser = Depends(require_permission("higher_ed.admissions.provision")),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Atomically accepts an applicant, generates sequential Academic ID, creates user+student+enrollment."""
    opts = payload or AdmissionProvisionIn()
    app_row = (
        await db.execute(
            text(
                """
                SELECT a.*, s.id::text AS spec_id, s.code AS spec_code,
                       s.name_ar AS spec_name_ar, s.name_en AS spec_name_en,
                       s.program_grade_id::text AS program_grade_id,
                       s.total_credit_hours,
                       f.campus_id::text AS campus_id,
                       f.name_ar AS faculty_name_ar, f.name_en AS faculty_name_en
                FROM university_admission_applications a
                JOIN university_specializations s ON s.id = a.primary_specialization_id
                JOIN university_faculties f ON f.id = s.faculty_id
                WHERE a.id = CAST(:aid AS uuid)
                FOR UPDATE OF a
                """
            ),
            {"aid": application_id},
        )
    ).mappings().first()

    if not app_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admission application not found.")
    if app_row["campus_id"]:
        assert_campus_access(current_user, app_row["campus_id"])
    if app_row["status"] == "PROVISIONED_STUDENT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Application already provisioned with Academic ID {app_row['issued_academic_no']}.",
        )
    if app_row["status"] == "REJECTED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Rejected applications cannot be provisioned without reopening.",
        )

    campus_id = app_row["campus_id"] or (
        await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
    ).scalar_one()

    # Ensure specialization is linked to a UNIVERSITY_PROGRAM in programs_or_grades
    program_grade_id = app_row["program_grade_id"]
    if not program_grade_id:
        program_grade_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO programs_or_grades (
                        campus_id, level_type, stage_code, code,
                        name_en, name_ar, required_credit_hours, sequence_order
                    )
                    VALUES (
                        CAST(:cid AS uuid), 'UNIVERSITY_PROGRAM', 'UNIVERSITY', :code,
                        :name_en, :name_ar, :credits, 50
                    )
                    ON CONFLICT (campus_id, code) DO UPDATE
                    SET level_type = 'UNIVERSITY_PROGRAM'
                    RETURNING id::text
                    """
                ),
                {
                    "cid": campus_id,
                    "code": app_row["spec_code"],
                    "name_en": app_row["spec_name_en"],
                    "name_ar": app_row["spec_name_ar"],
                    "credits": app_row["total_credit_hours"],
                },
            )
        ).scalar_one()
        await db.execute(
            text(
                "UPDATE university_specializations SET program_grade_id = CAST(:pg_id AS uuid) WHERE id = CAST(:sid AS uuid)"
            ),
            {"pg_id": program_grade_id, "sid": app_row["spec_id"]},
        )

    academic_year_id = opts.academic_year_id or (
        await db.execute(
            text("SELECT id::text FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1")
        )
    ).scalar_one_or_none()
    if not academic_year_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active academic year exists in tenant database.",
        )

    # Phase P18: Row-locked Yemeni Ministry (MoHESR / OAS) seat quota & eligibility gate
    quota_verdict = await check_and_lock_ministry_quota(
        db,
        academic_year_id=academic_year_id,
        specialization_id=app_row["spec_id"],
        program_grade_id=program_grade_id,
        admission_channel="OAS_GENERAL",
        high_school_percentage=app_row["high_school_percentage"],
        high_school_stream=app_row["high_school_stream"],
        requested_seats=1,
        lock_row=True,
    )
    if quota_verdict.get("has_quota") and not quota_verdict.get("ok"):
        quota_codes = [e["code"] for e in (quota_verdict.get("errors") or [])]
        if quota_verdict.get("enforce"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": quota_codes[0] if quota_codes else "MINISTRY_SEAT_QUOTA_EXCEEDED",
                    "errors": quota_verdict.get("errors") or [],
                    "approved_seat_capacity": quota_verdict.get("approved_seat_capacity"),
                    "enrolled_count": quota_verdict.get("enrolled_count"),
                    "remaining_seats": quota_verdict.get("remaining_seats"),
                },
            )
        # Advisory mode: log explicit Maker-Checker quota exception request
        try:
            existing_exc = (
                await db.execute(
                    text(
                        """
                        SELECT status FROM approval_requests
                        WHERE request_type = 'MINISTRY_QUOTA_EXCEPTION'
                          AND target_id = CAST(:aid AS uuid)
                        ORDER BY created_at DESC LIMIT 1
                        """
                    ),
                    {"aid": application_id},
                )
            ).scalar_one_or_none()
            if not existing_exc:
                await db.execute(
                    text(
                        """
                        INSERT INTO approval_requests (
                            campus_id, request_type, target_table, target_id,
                            payload_json, reason, status, requested_by
                        )
                        VALUES (
                            CAST(:cid AS uuid), 'MINISTRY_QUOTA_EXCEPTION',
                            'university_admission_applications', CAST(:aid AS uuid),
                            CAST(:p AS jsonb), :reason, 'PENDING', CAST(:uid AS uuid)
                        )
                        """
                    ),
                    {
                        "cid": campus_id,
                        "aid": application_id,
                        "p": json.dumps(quota_verdict, ensure_ascii=False, default=str),
                        "reason": f"Ministry quota advisory exception: {', '.join(quota_codes)}",
                        "uid": current_user.user_id,
                    },
                )
        except Exception:
            pass

    section_id = (
        await db.execute(
            text(
                """
                SELECT id::text FROM sections
                WHERE program_grade_id = CAST(:pg_id AS uuid)
                  AND academic_year_id = CAST(:ay_id AS uuid)
                ORDER BY section_code ASC
                LIMIT 1
                """
            ),
            {"pg_id": program_grade_id, "ay_id": academic_year_id},
        )
    ).scalar_one_or_none()

    # 1. Sequential Academic ID (`الرقم الأكاديمي`, e.g., 202610001)
    academic_no = await generate_next_academic_no(
        db, academic_year_label=app_row["academic_year_label"]
    )
    initial_password, credential_source = resolve_initial_student_password(
        national_id_no=app_row["national_id_no"],
        high_school_seat_no=app_row["high_school_seat_no"],
        phone_whatsapp=app_row["phone_whatsapp"],
    )

    full_name_ar = f"{app_row['first_name_ar']} {app_row['last_name_ar']}".strip()
    full_name_en = (app_row["full_name_en"] or "").strip() or full_name_ar

    # Avoid unique collision on email / phone in `users` if an applicant reused a family phone/email
    candidate_email = (app_row["email"] or "").strip().lower() or None
    if candidate_email:
        email_taken = (
            await db.execute(
                text("SELECT 1 FROM users WHERE LOWER(email) = LOWER(:em) LIMIT 1"),
                {"em": candidate_email},
            )
        ).scalar_one_or_none()
        if email_taken:
            candidate_email = f"{academic_no}@{tenant.slug}.edu-ye.online"
    else:
        candidate_email = f"{academic_no}@{tenant.slug}.edu-ye.online"

    candidate_phone = (app_row["phone_whatsapp"] or "").strip() or None
    if candidate_phone:
        phone_taken = (
            await db.execute(
                text("SELECT 1 FROM users WHERE phone = :ph LIMIT 1"),
                {"ph": candidate_phone},
            )
        ).scalar_one_or_none()
        if phone_taken:
            candidate_phone = None

    # 2. Create `users` account with `must_change_password = TRUE`
    user_id = (
        await db.execute(
            text(
                """
                INSERT INTO users (
                    username, email, phone, password_hash,
                    full_name_en, full_name_ar, preferred_locale,
                    is_active, must_change_password
                )
                VALUES (
                    :uname, :email, :phone, :pwd_hash,
                    :name_en, :name_ar, 'ar',
                    TRUE, TRUE
                )
                RETURNING id::text
                """
            ),
            {
                "uname": academic_no,
                "email": candidate_email,
                "phone": candidate_phone,
                "pwd_hash": hash_password(initial_password),
                "name_en": full_name_en,
                "name_ar": full_name_ar,
            },
        )
    ).scalar_one()

    # 3. Assign STUDENT role scoped to campus
    student_role_id = (
        await db.execute(text("SELECT id::text FROM roles WHERE code = 'STUDENT' LIMIT 1"))
    ).scalar_one_or_none()
    if student_role_id:
        await db.execute(
            text(
                """
                INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                VALUES (CAST(:uid AS uuid), CAST(:rid AS uuid), CAST(:cid AS uuid))
                ON CONFLICT DO NOTHING
                """
            ),
            {"uid": user_id, "rid": student_role_id, "cid": campus_id},
        )

    # 4. Create `students` record storing Academic ID in `admission_no`
    dob = opts.date_of_birth or date(2007, 1, 1)
    qr_token = f"STU-{academic_no}-{secrets.token_hex(4).upper()}"
    student_id = (
        await db.execute(
            text(
                """
                INSERT INTO students (
                    user_id, admission_no, national_id,
                    full_name_en, full_name_ar, date_of_birth,
                    gender, qr_badge_token, status,
                    emergency_contact_json
                )
                VALUES (
                    CAST(:uid AS uuid), :adm_no, :nid,
                    :name_en, :name_ar, :dob,
                    :gender, :qr_tok, 'ACTIVE',
                    CAST(:ec AS jsonb)
                )
                RETURNING id::text
                """
            ),
            {
                "uid": user_id,
                "adm_no": academic_no,
                "nid": app_row["national_id_no"],
                "name_en": full_name_en,
                "name_ar": full_name_ar,
                "dob": dob,
                "gender": opts.gender,
                "qr_tok": qr_token,
                "ec": json.dumps(
                    {
                        "phone_whatsapp": app_row["phone_whatsapp"],
                        "high_school_seat_no": app_row["high_school_seat_no"],
                        "high_school_percentage": float(app_row["high_school_percentage"]),
                        "high_school_stream": app_row["high_school_stream"],
                        "application_no": app_row["application_no"],
                    },
                    ensure_ascii=False,
                ),
            },
        )
    ).scalar_one()

    # 5. Create active `student_enrollments` record in specialization's `program_grade_id`
    enrollment_id = (
        await db.execute(
            text(
                """
                INSERT INTO student_enrollments (
                    student_id, campus_id, academic_year_id,
                    program_grade_id, section_id, roll_number,
                    enrollment_status, enrolled_at
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:ay_id AS uuid),
                    CAST(:pg_id AS uuid), CAST(:sec_id AS uuid), :roll_no,
                    'ENROLLED', CURRENT_DATE
                )
                RETURNING id::text
                """
            ),
            {
                "sid": student_id,
                "cid": campus_id,
                "ay_id": academic_year_id,
                "pg_id": program_grade_id,
                "sec_id": section_id,
                "roll_no": academic_no,
            },
        )
    ).scalar_one()

    # 5b. Sync official Ministry student record (P18)
    try:
        has_msr = (
            await db.execute(text("SELECT to_regclass('public.ministry_student_records') IS NOT NULL"))
        ).scalar_one()
        if has_msr:
            name_parts = split_arabic_four_part_name(full_name_ar)
            await db.execute(
                text(
                    """
                    INSERT INTO ministry_student_records (
                        student_id, academic_year_id,
                        first_name_ar, father_name_ar, grandfather_name_ar, family_name_ar, title_surname_ar,
                        national_id_or_birth_cert_no, secondary_or_basic_seat_no,
                        secondary_graduation_year, secondary_stream, secondary_percentage,
                        admission_channel
                    )
                    VALUES (
                        CAST(:sid AS uuid), CAST(:ay AS uuid),
                        :fn, :fa, :gf, :fam, :title,
                        :nid, :seat, :gyear, :stream, :pct, 'OAS_GENERAL'
                    )
                    ON CONFLICT (student_id) DO NOTHING
                    """
                ),
                {
                    "sid": student_id,
                    "ay": academic_year_id,
                    "fn": name_parts["first_name_ar"] or app_row["first_name_ar"],
                    "fa": name_parts["father_name_ar"],
                    "gf": name_parts["grandfather_name_ar"],
                    "fam": name_parts["family_name_ar"] or app_row["last_name_ar"],
                    "title": name_parts["title_surname_ar"],
                    "nid": app_row["national_id_no"],
                    "seat": app_row["high_school_seat_no"],
                    "gyear": app_row["high_school_grad_year"],
                    "stream": app_row["high_school_stream"],
                    "pct": app_row["high_school_percentage"],
                },
            )
    except Exception:
        pass

    # 6. Mark application PROVISIONED_STUDENT with issued Academic ID & student FK
    await db.execute(
        text(
            """
            UPDATE university_admission_applications
            SET status = 'PROVISIONED_STUDENT',
                issued_academic_no = :acad_no,
                provisioned_student_id = CAST(:sid AS uuid),
                reviewer_notes = COALESCE(:notes, reviewer_notes),
                updated_at = NOW()
            WHERE id = CAST(:aid AS uuid)
            """
        ),
        {
            "aid": application_id,
            "acad_no": academic_no,
            "sid": student_id,
            "notes": opts.reviewer_notes,
        },
    )

    # 7. Queue bilingual welcome dispatch (Email + WhatsApp) to notification_outbox + background dispatch
    from app.modules.communications.notification_engine import enqueue_domain_event_notifications
    from app.modules.users.service import tenant_public_base_url

    portal_login_url = f"{tenant_public_base_url(tenant.slug, tenant.custom_domain)}/login"
    await enqueue_domain_event_notifications(
        db,
        tenant,
        event_code="ADMISSION_PROVISIONED",
        email=app_row["email"] or candidate_email,
        phone=app_row["phone_whatsapp"],
        locale=tenant.default_locale or "ar",
        variables={
            "student_name": full_name_ar,
            "application_no": app_row["application_no"],
            "academic_no": academic_no,
            "tracking_url": portal_login_url,
            "course_name": app_row["spec_name_ar"],
        },
        metadata={
            "application_id": application_id,
            "application_no": app_row["application_no"],
            "academic_no": academic_no,
            "student_id": student_id,
        },
        background_tasks=background_tasks,
    )

    return {
        "status": "PROVISIONED_STUDENT",
        "application_id": application_id,
        "application_no": app_row["application_no"],
        "issued_academic_no": academic_no,
        "initial_password": initial_password,
        "initial_password_source": credential_source,
        "must_change_password": True,
        "user_id": user_id,
        "student_id": student_id,
        "enrollment_id": enrollment_id,
        "program_grade_id": program_grade_id,
        "campus_id": campus_id,
        "full_name_ar": full_name_ar,
        "full_name_en": full_name_en,
        "faculty_name_ar": app_row["faculty_name_ar"],
        "faculty_name_en": app_row["faculty_name_en"],
        "specialization_name_ar": app_row["spec_name_ar"],
        "specialization_name_en": app_row["spec_name_en"],
    }


# ------------------------------------------------------------------
# 4. Student Affairs Self-Service, Clearance & Branded Permit PDFs
# ------------------------------------------------------------------
@higher_ed_router.get("/student-affairs/clearance")
async def get_student_financial_clearance(
    student_id: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns real-time Financial Clearance (`إخلاء الطرف المالي`) status for a student."""
    student = await _resolve_target_student(
        db, current_user=current_user, requested_student_id=student_id
    )
    clearance = await evaluate_student_financial_clearance(
        db, student_id=student["id"], default_currency=tenant.currency_code
    )
    dep_courses: list[dict[str, Any]] = []
    has_lec_tbl = (
        await db.execute(text("SELECT to_regclass('public.course_lecture_attendance_records') IS NOT NULL"))
    ).scalar_one()
    if has_lec_tbl:
        dep_rep = await build_deprivation_report(db, student_id=UUID(student["id"]))
        dep_courses = [r for r in dep_rep["rows"] if r["deprivation_status"] == "DEPRIVED_DN"]

    return {
        **clearance,
        "academic_no": student["admission_no"],
        "student_name_ar": student["full_name_ar"],
        "student_name_en": student["full_name_en"],
        "faculty_name_ar": student.get("faculty_name_ar"),
        "faculty_name_en": student.get("faculty_name_en"),
        "specialization_name_ar": student.get("spec_name_ar") or student.get("program_name_ar"),
        "specialization_name_en": student.get("spec_name_en") or student.get("program_name_en"),
        "deprived_dn_count": len(dep_courses),
        "deprived_courses": dep_courses,
        "exam_attendance_clearance_ok": len(dep_courses) == 0,
    }


@higher_ed_router.get("/student-affairs/requests")
async def list_student_service_requests(
    student_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    request_type: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """Lists Student Affairs service requests (own for student; campus-scoped for registrar/admin)."""
    is_staff = has_permission(current_user.permissions, "higher_ed.student_affairs.read")
    where_clauses = ["1=1"]
    params: dict[str, Any] = {}

    if is_staff:
        _eff, allowed_campuses = resolve_campus_scope(current_user, None)
        if student_id:
            where_clauses.append("r.student_id = CAST(:sid AS uuid)")
            params["sid"] = student_id
        if allowed_campuses is not None:
            where_clauses.append("(se.campus_id = ANY(CAST(:cids AS uuid[])) OR se.campus_id IS NULL)")
            params["cids"] = [str(c) for c in allowed_campuses]
    else:
        student = await _resolve_target_student(
            db, current_user=current_user, requested_student_id=student_id
        )
        where_clauses.append("r.student_id = CAST(:sid AS uuid)")
        params["sid"] = student["id"]

    if status_filter:
        where_clauses.append("r.status = :st")
        params["st"] = status_filter.strip().upper()
    if request_type:
        where_clauses.append("r.request_type = :rtype")
        params["rtype"] = request_type.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT r.id::text AS id, r.student_id::text AS student_id,
                       r.request_type, r.semester_label, r.payload_json,
                       r.financial_clearance_ok, r.status, r.decision_notes,
                       r.created_at, r.updated_at,
                       s.admission_no AS academic_no,
                       s.full_name_ar AS student_name_ar,
                       s.full_name_en AS student_name_en,
                       pg.name_ar AS program_name_ar,
                       pg.name_en AS program_name_en
                FROM university_student_service_requests r
                JOIN students s ON s.id = r.student_id
                LEFT JOIN LATERAL (
                    SELECT campus_id, program_grade_id
                    FROM student_enrollments
                    WHERE student_id = s.id
                    ORDER BY enrolled_at DESC
                    LIMIT 1
                ) se ON TRUE
                LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                WHERE {' AND '.join(where_clauses)}
                ORDER BY r.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        lbl_en, lbl_ar = STUDENT_SERVICE_REQUEST_LABELS.get(d["request_type"], (d["request_type"], d["request_type"]))
        d["request_label_en"] = lbl_en
        d["request_label_ar"] = lbl_ar
        d["created_at"] = d["created_at"].isoformat() if d.get("created_at") else None
        d["updated_at"] = d["updated_at"].isoformat() if d.get("updated_at") else None
        out.append(d)
    return out


@higher_ed_router.post("/student-affairs/requests", status_code=status.HTTP_201_CREATED)
async def create_student_service_request(
    payload: StudentServiceRequestCreateIn,
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Submits a Student Affairs service request (`وقف قيد`, `تأجيل فصل`, `إفادة قيد`, `تحويل تخصص`, `تظلم درجات`, etc.)."""
    can_write = (
        has_permission(current_user.permissions, "higher_ed.student_affairs.write")
        or has_permission(current_user.permissions, "portal.student_affairs.write")
        or "STUDENT" in current_user.roles
    )
    if not can_write:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing permission to submit Student Affairs service requests.",
        )

    student = await _resolve_target_student(
        db, current_user=current_user, requested_student_id=payload.student_id
    )
    clearance = await evaluate_student_financial_clearance(
        db, student_id=student["id"], default_currency=tenant.currency_code
    )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO university_student_service_requests (
                    student_id, request_type, semester_label,
                    payload_json, financial_clearance_ok, status
                )
                VALUES (
                    CAST(:sid AS uuid), :rtype, :sem,
                    CAST(:pjson AS jsonb), :fc_ok, 'PENDING'
                )
                RETURNING id::text AS id, student_id::text AS student_id,
                          request_type, semester_label, payload_json,
                          financial_clearance_ok, status, decision_notes,
                          created_at, updated_at
                """
            ),
            {
                "sid": student["id"],
                "rtype": payload.request_type,
                "sem": payload.semester_label,
                "pjson": json.dumps(payload.payload_json or {}, ensure_ascii=False),
                "fc_ok": bool(clearance["financial_clearance_ok"]),
            },
        )
    ).mappings().first()

    d = dict(row)
    lbl_en, lbl_ar = STUDENT_SERVICE_REQUEST_LABELS.get(d["request_type"], (d["request_type"], d["request_type"]))
    d["request_label_en"] = lbl_en
    d["request_label_ar"] = lbl_ar
    d["academic_no"] = student["admission_no"]
    d["student_name_ar"] = student["full_name_ar"]
    d["student_name_en"] = student["full_name_en"]
    d["clearance_summary"] = clearance
    d["created_at"] = d["created_at"].isoformat() if d.get("created_at") else None
    d["updated_at"] = d["updated_at"].isoformat() if d.get("updated_at") else None
    return d


@higher_ed_router.patch("/student-affairs/requests/{request_id}/decide")
async def decide_student_service_request(
    request_id: str,
    payload: StudentServiceRequestDecideIn,
    current_user: AuthenticatedUser = Depends(require_permission("higher_ed.student_affairs.decide")),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Approves or rejects a Student Affairs request, refreshing real-time financial clearance."""
    existing = (
        await db.execute(
            text(
                """
                SELECT r.id::text AS id, r.student_id::text AS student_id,
                       se.campus_id::text AS campus_id
                FROM university_student_service_requests r
                LEFT JOIN LATERAL (
                    SELECT campus_id FROM student_enrollments
                    WHERE student_id = r.student_id
                    ORDER BY enrolled_at DESC LIMIT 1
                ) se ON TRUE
                WHERE r.id = CAST(:rid AS uuid)
                """
            ),
            {"rid": request_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service request not found.")
    if existing["campus_id"]:
        assert_campus_access(current_user, existing["campus_id"])

    clearance = await evaluate_student_financial_clearance(
        db, student_id=existing["student_id"], default_currency=tenant.currency_code
    )

    updated = (
        await db.execute(
            text(
                """
                UPDATE university_student_service_requests
                SET status = :st,
                    decision_notes = :notes,
                    financial_clearance_ok = :fc_ok,
                    updated_at = NOW()
                WHERE id = CAST(:rid AS uuid)
                RETURNING id::text AS id, student_id::text AS student_id,
                          request_type, semester_label, payload_json,
                          financial_clearance_ok, status, decision_notes,
                          created_at, updated_at
                """
            ),
            {
                "rid": request_id,
                "st": payload.status,
                "notes": payload.decision_notes,
                "fc_ok": bool(clearance["financial_clearance_ok"]),
            },
        )
    ).mappings().first()
    d = dict(updated)
    d["clearance_summary"] = clearance
    d["created_at"] = d["created_at"].isoformat() if d.get("created_at") else None
    d["updated_at"] = d["updated_at"].isoformat() if d.get("updated_at") else None
    return d


@higher_ed_router.get("/student-affairs/exam-entry-permit-pdf")
async def download_exam_entry_permit_or_enrollment_proof_pdf(
    request: Request,
    doc_kind: Literal["EXAM_ENTRY_CARD", "ENROLLMENT_PROOF"] = Query(default="EXAM_ENTRY_CARD"),
    student_id: str | None = Query(default=None),
    semester_label: str = Query(default="Fall Semester 2026-2027", max_length=80),
    locale: Literal["ar", "en"] | None = Query(default=None),
    allow_financial_override: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Generates a QR-verified branded Exam Entry Permit (`بطاقة دخول الامتحان`) or Enrollment Proof (`إفادة قيد`) PDF."""
    student = await _resolve_target_student(
        db, current_user=current_user, requested_student_id=student_id
    )
    clearance = await evaluate_student_financial_clearance(
        db, student_id=student["id"], default_currency=tenant.currency_code
    )
    dep_courses: list[dict[str, Any]] = []
    has_lec_tbl = (
        await db.execute(text("SELECT to_regclass('public.course_lecture_attendance_records') IS NOT NULL"))
    ).scalar_one()
    if has_lec_tbl:
        dep_rep = await build_deprivation_report(db, student_id=UUID(student["id"]))
        dep_courses = [r for r in dep_rep["rows"] if r["deprivation_status"] == "DEPRIVED_DN"]

    can_override = allow_financial_override and (
        has_permission(current_user.permissions, "higher_ed.student_affairs.decide")
        or has_permission(current_user.permissions, "finance.approvals.*")
    )
    if doc_kind == "EXAM_ENTRY_CARD" and not clearance["financial_clearance_ok"] and not can_override:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FINANCIAL_CLEARANCE_REQUIRED",
                "outstanding_balance": clearance["outstanding_balance"],
                "currency_code": clearance["currency_code"],
                "message_ar": (
                    f"لا يمكن إصدار بطاقة دخول الامتحان قبل استكمال إخلاء الطرف المالي. "
                    f"الرصيد المستحق: {clearance['outstanding_balance']} {clearance['currency_code']}."
                ),
                "message_en": (
                    f"Exam Entry Permit requires financial clearance. "
                    f"Outstanding balance: {clearance['outstanding_balance']} {clearance['currency_code']}."
                ),
            },
        )

    eff_locale = locale or getattr(request.state, "locale", None) or tenant.default_locale or "ar"
    spec_ar = student.get("spec_name_ar") or student.get("program_name_ar") or "برنامج جامعي"
    spec_en = student.get("spec_name_en") or student.get("program_name_en") or "University Program"
    fac_ar = student.get("faculty_name_ar") or "عمادة القبول والتسجيل"
    fac_en = student.get("faculty_name_en") or "Deanship of Admissions & Registration"
    ay_label = student.get("academic_year_code") or "2026-2027"
    issued_date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if doc_kind == "EXAM_ENTRY_CARD":
        doc_type = "EXAM_ENTRY_PERMIT"
        title_ar = "بطاقة دخول الامتحان النهائي"
        title_en = "Official Exam Entry Permit"
        subtitle_ar = f"الفصل الدراسي: {semester_label} • العام الجامعي {ay_label}"
        subtitle_en = f"Semester: {semester_label} • Academic Year {ay_label}"
        doc_no = f"EXM-{student['admission_no']}-{datetime.now(timezone.utc).strftime('%Y%m')}"
        dn_notice_html = ""
        if dep_courses:
            dn_list = ", ".join(
                html.escape(f"{c['course_code']} ({c['absence_percent']}%)") for c in dep_courses
            )
            dn_notice_html = (
                f"<div style='border:1px solid #991b1b;border-radius:8px;padding:10px;background:#fef2f2;margin-top:8px;color:#991b1b;font-size:11px;'>"
                f"<strong>{'تنبيه حرمان غياب (DN) في المقررات التالية:' if eff_locale == 'ar' else 'Exam Deprivation (DN) Notice for Courses:'}</strong> {dn_list}"
                f"</div>"
            )
        body_html = (
            f"<div style='border:1px solid #0f766e;border-radius:10px;padding:14px;background:#f0fdfa;margin-top:10px;'>"
            f"<div style='font-weight:700;color:#0f766e;margin-bottom:6px;'>"
            f"{'تعليمات دخول قاعة الامتحان وحالة إخلاء الطرف المالي' if eff_locale == 'ar' else 'Examination Hall Rules & Financial Clearance Status'}"
            f"</div>"
            f"<p style='margin:0 0 6px 0;font-size:12px;'>"
            f"{html.escape(str(clearance['status_label_ar'] if eff_locale == 'ar' else clearance['status_label_en']))}"
            f"</p>"
            f"<ul style='margin:6px 0 0 0;padding-inline-start:18px;font-size:11px;color:#334155;'>"
            f"<li>{'يجب إبراز هذه البطاقة والبطاقة الجامعية عند دخول قاعة الامتحان.' if eff_locale == 'ar' else 'Present this QR-verified permit and University ID at the exam hall.'}</li>"
            f"<li>{'الحضور قبل موعد الامتحان بـ 15 دقيقة على الأقل.' if eff_locale == 'ar' else 'Arrive at least 15 minutes prior to exam start time.'}</li>"
            f"<li>{'يُمنع إدخال الهواتف المحمولة أو الأجهزة الذكية داخل القاعة.' if eff_locale == 'ar' else 'Mobile phones and smart devices are strictly prohibited inside the exam hall.'}</li>"
            f"</ul></div>{dn_notice_html}"
        )
    else:
        doc_type = "ENROLLMENT_PROOF"
        title_ar = "إفادة قيد جامعية رسمية"
        title_en = "Official University Enrollment Proof"
        subtitle_ar = f"صادرة عن عمادة شؤون الطلاب والقبول والتسجيل — {ay_label}"
        subtitle_en = f"Issued by Deanship of Student Affairs & Registration — {ay_label}"
        doc_no = f"ENR-{student['admission_no']}-{datetime.now(timezone.utc).strftime('%Y%m')}"
        safe_name_ar = html.escape(str(student["full_name_ar"]))
        safe_name_en = html.escape(str(student["full_name_en"]))
        safe_adm_no = html.escape(str(student["admission_no"]))
        safe_fac_ar = html.escape(str(fac_ar))
        safe_fac_en = html.escape(str(fac_en))
        safe_spec_ar = html.escape(str(spec_ar))
        safe_spec_en = html.escape(str(spec_en))
        safe_ay = html.escape(str(ay_label))
        if eff_locale == "ar":
            statement_html = (
                f"تشهد عمادة القبول والتسجيل وشؤون الطلاب بأن الطالب/ـة "
                f"<strong>{safe_name_ar}</strong>، صاحب الرقم الأكاديمي "
                f"<strong>{safe_adm_no}</strong>، مقيد/ة لدينا حالياً بصفة طالب/ة منتظم/ة في "
                f"<strong>{safe_fac_ar}</strong> — تخصص <strong>{safe_spec_ar}</strong> "
                f"للعام الجامعي <strong>{safe_ay}</strong>، وقد أُعطيت له/ـا هذه الإفادة بناءً على طلبه/ـا "
                f"دون أدنى مسؤولية مالية على الجامعة."
            )
        else:
            statement_html = (
                f"This is to certify that <strong>{safe_name_en}</strong> "
                f"(Academic ID: <strong>{safe_adm_no}</strong>) is officially enrolled as an active student in "
                f"<strong>{safe_fac_en}</strong> — Specialization: <strong>{safe_spec_en}</strong> "
                f"for Academic Year <strong>{safe_ay}</strong>. Issued upon student request."
            )
        body_html = (
            f"<div style='border:1px solid #1e3a8a;border-radius:10px;padding:16px;"
            f"background:#f8fafc;margin-top:10px;line-height:1.9;font-size:13px;'>"
            f"{statement_html}</div>"
        )

    key_values = [
        ("الرقم الأكاديمي" if eff_locale == "ar" else "Academic ID", str(student["admission_no"])),
        (
            "اسم الطالب / الطالبة" if eff_locale == "ar" else "Student Name",
            student["full_name_ar"] if eff_locale == "ar" else student["full_name_en"],
        ),
        ("الكلية" if eff_locale == "ar" else "Faculty", fac_ar if eff_locale == "ar" else fac_en),
        ("التخصص الأكاديمي" if eff_locale == "ar" else "Specialization", spec_ar if eff_locale == "ar" else spec_en),
        ("العام الجامعي" if eff_locale == "ar" else "Academic Year", ay_label),
        ("الفصل الدراسي" if eff_locale == "ar" else "Semester", semester_label),
        ("حالة القيد" if eff_locale == "ar" else "Enrollment Status", "منتظم / نشط" if eff_locale == "ar" else str(student["status"])),
        (
            "حالة إخلاء الطرف المالي" if eff_locale == "ar" else "Financial Clearance",
            ("مُخلى مالياً ✓" if clearance["financial_clearance_ok"] else f"مستحق {clearance['outstanding_balance']} {clearance['currency_code']}")
            if eff_locale == "ar"
            else ("Cleared ✓" if clearance["financial_clearance_ok"] else f"Due {clearance['outstanding_balance']} {clearance['currency_code']}"),
        ),
        ("تاريخ الإصدار" if eff_locale == "ar" else "Issue Date", issued_date_str),
    ]

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type=doc_type,
        title_en=title_en,
        title_ar=title_ar,
        subtitle_en=subtitle_en,
        subtitle_ar=subtitle_ar,
        locale=eff_locale,
        issued_to=student["full_name_ar"] if eff_locale == "ar" else student["full_name_en"],
        document_no=doc_no,
        entity_id=student["id"],
        campus_id=student.get("campus_id"),
        academic_year_id=student.get("academic_year_id"),
        section_id=student.get("section_id"),
        key_values=key_values,
        body_html=body_html,
        include_signatures=True,
        show_accountant_signature=(doc_kind == "EXAM_ENTRY_CARD"),
        record_verification=True,
        created_by=current_user.user_id,
        metadata={
            "doc_kind": doc_kind,
            "academic_no": student["admission_no"],
            "semester_label": semester_label,
            "financial_clearance_ok": clearance["financial_clearance_ok"],
        },
        media_root=MEDIA_ROOT,
    )

    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{rendered.filename}"',
            "X-Verification-Token": rendered.verification_token or "",
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )
