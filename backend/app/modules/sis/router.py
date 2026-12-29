"""SIS & Admissions Router: Public Admissions, Registrar Review/Approval, Transfers & Multi-Campus Directory."""
from __future__ import annotations

import json
import os
import secrets
from datetime import date
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing_gate import enforce_student_seat_limit
from app.core.grade_matrix import validate_section_gender_compatibility
from app.core.sector_rules import validate_admission_sector_rules
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    require_permission,
)
from app.core.state_machines import validate_admission_transition
from app.core.tenancy import (
    TenantContext,
    get_tenant_db,
    resolve_tenant,
)
from app.modules.sis.dossier_service import (
    calculate_dossier_completeness,
    compute_expiry_flag,
    render_student_id_card_and_dossier_html,
    store_entity_dossier_file,
    store_entity_photo,
    validate_document_verification_transition,
)

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")

sis_router = APIRouter(tags=["SIS & Admissions"])


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class GuardianInfoPayload(BaseModel):
    full_name_en: str = Field(..., min_length=2, max_length=255)
    full_name_ar: str = Field(..., min_length=2, max_length=255)
    phone_primary: str = Field(..., min_length=6, max_length=50)
    phone_whatsapp: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=180)
    national_id: str | None = Field(default=None, max_length=50)
    relationship: Literal["FATHER", "MOTHER", "GUARDIAN", "SPONSOR"] = "FATHER"
    occupation: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=500)
    previous_school: str | None = Field(default=None, max_length=220)


class DocumentChecklistItem(BaseModel):
    code: str = Field(..., min_length=2, max_length=60)
    label: str = Field(..., min_length=2, max_length=150)
    file_url: str | None = Field(default=None, max_length=500)
    verified: bool = False


class PublicAdmissionPayload(BaseModel):
    campus_id: UUID
    target_academic_year_id: UUID | None = None
    target_program_grade_id: UUID
    student_name_en: str = Field(..., min_length=2, max_length=255)
    student_name_ar: str = Field(..., min_length=2, max_length=255)
    date_of_birth: date
    gender: Literal["MALE", "FEMALE"]
    guardian_info: GuardianInfoPayload
    documents_checklist: list[DocumentChecklistItem] = Field(default_factory=list)
    public_zoning_code: str | None = Field(default=None, max_length=50)


class ApplicationReviewPayload(BaseModel):
    status: Literal["APPLIED", "DOC_REVIEW", "EXAM", "ACCEPTED", "REJECTED"]
    documents_checklist: list[DocumentChecklistItem] | None = None
    public_zoning_code: str | None = Field(default=None, max_length=50)


class ApplicationApprovePayload(BaseModel):
    section_id: UUID | None = None
    national_id: str | None = Field(default=None, max_length=50)
    roll_number: str | None = Field(default=None, max_length=30)
    is_financial_sponsor: bool = True


class TransferCertificatePayload(BaseModel):
    transfer_type: Literal["INTERNAL_CAMPUS", "EXTERNAL_TC"]
    to_campus_id: UUID | None = None
    to_program_grade_id: UUID | None = None
    to_section_id: UUID | None = None
    destination_school_name: str | None = Field(default=None, max_length=255)
    reason: str | None = Field(default=None, max_length=1000)
    effective_date: date | None = None
    override_clearances: bool = False


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
async def _generate_admission_no(
    db: AsyncSession,
    *,
    academic_year_code: str,
    campus_code: str,
) -> str:
    year_prefix = academic_year_code.split("-")[0][:4]
    clean_campus = "".join(ch for ch in campus_code.upper() if ch.isalnum())[:6] or "MAIN"
    prefix = f"ADM-{year_prefix}-{clean_campus}-"

    existing_count = (
        await db.execute(
            text("SELECT COUNT(*) FROM students WHERE admission_no LIKE :pattern"),
            {"pattern": f"{prefix}%"},
        )
    ).scalar_one()

    for offset in range(1, 50):
        candidate = f"{prefix}{existing_count + offset:04d}"
        exists = (
            await db.execute(
                text("SELECT 1 FROM students WHERE admission_no = :no LIMIT 1"),
                {"no": candidate},
            )
        ).first()
        if not exists:
            return candidate
    return f"{prefix}{secrets.token_hex(3).upper()}"


async def _generate_certificate_no(db: AsyncSession, *, effective: date) -> str:
    prefix = f"TC-{effective.year}-"
    existing_count = (
        await db.execute(
            text("SELECT COUNT(*) FROM student_transfers WHERE certificate_no LIKE :pattern"),
            {"pattern": f"{prefix}%"},
        )
    ).scalar_one()

    for offset in range(1, 50):
        candidate = f"{prefix}{existing_count + offset:04d}"
        exists = (
            await db.execute(
                text("SELECT 1 FROM student_transfers WHERE certificate_no = :no LIMIT 1"),
                {"no": candidate},
            )
        ).first()
        if not exists:
            return candidate
    return f"{prefix}{secrets.token_hex(3).upper()}"


# ------------------------------------------------------------------
# 1. Public Online Admission Application (Unauthenticated)
# ------------------------------------------------------------------
@sis_router.get("/api/v1/public/admissions/catalog")
async def get_public_admissions_catalog(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns live campuses, academic years, and programs/grades for online admissions form."""
    campuses = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, name_en, name_ar
                FROM campuses
                WHERE is_active = TRUE
                ORDER BY code
                """
            )
        )
    ).mappings().all()
    from app.core.grade_matrix import (
        describe_program_level_metadata,
        get_allowed_level_types_for_institution,
    )

    allowed_levels = get_allowed_level_types_for_institution(tenant.institution_type)
    if allowed_levels is not None:
        programs_raw = (
            await db.execute(
                text(
                    """
                    SELECT pg.id::text AS id, pg.campus_id::text AS campus_id,
                           pg.level_type, pg.code, pg.name_en, pg.name_ar
                    FROM programs_or_grades pg
                    JOIN campuses c ON c.id = pg.campus_id AND c.is_active = TRUE
                    WHERE pg.level_type = ANY(CAST(:allowed_levels AS text[]))
                    ORDER BY pg.sequence_order ASC, pg.code ASC
                    """
                ),
                {"allowed_levels": list(allowed_levels)},
            )
        ).mappings().all()
    else:
        programs_raw = (
            await db.execute(
                text(
                    """
                    SELECT pg.id::text AS id, pg.campus_id::text AS campus_id,
                           pg.level_type, pg.code, pg.name_en, pg.name_ar
                    FROM programs_or_grades pg
                    JOIN campuses c ON c.id = pg.campus_id AND c.is_active = TRUE
                    ORDER BY pg.sequence_order ASC, pg.code ASC
                    """
                )
            )
        ).mappings().all()
    programs = [
        {**dict(p), **describe_program_level_metadata(tenant.institution_type, p.get("level_type"))}
        for p in programs_raw
    ]
    years = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, name_en, name_ar, is_current
                FROM academic_years
                ORDER BY is_current DESC, start_date DESC
                """
            )
        )
    ).mappings().all()
    landing = (
        await db.execute(
            text(
                """
                SELECT admissions_open
                FROM school_landing_pages
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()
    return {
        "tenant_slug": tenant.slug,
        "institution_sector": tenant.institution_sector,
        "institution_type": tenant.institution_type,
        "currency_code": tenant.currency_code,
        "admissions_open": bool(landing["admissions_open"]) if landing is not None else True,
        "campuses": [dict(r) for r in campuses],
        "programs": [dict(r) for r in programs],
        "academic_years": [dict(r) for r in years],
    }


@sis_router.get("/api/v1/campuses")
async def list_tenant_campuses(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """Returns active campuses accessible to the authenticated user."""
    if current_user.has_all_campus_access or not current_user.campus_ids:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_en, name_ar, is_active
                    FROM campuses
                    WHERE is_active = TRUE
                    ORDER BY code
                    """
                )
            )
        ).mappings().all()
    else:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_en, name_ar, is_active
                    FROM campuses
                    WHERE is_active = TRUE AND id = ANY(CAST(:cids AS uuid[]))
                    ORDER BY code
                    """
                ),
                {"cids": current_user.campus_ids},
            )
        ).mappings().all()
    return [dict(r) for r in rows]


class CampusCreatePayload(BaseModel):
    code: str = Field(..., min_length=2, max_length=30)
    name_en: str = Field(..., min_length=2, max_length=200)
    name_ar: str = Field(..., min_length=2, max_length=200)
    address_en: str | None = None
    address_ar: str | None = None
    phone: str | None = None


class CampusPatchPayload(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    address_en: str | None = None
    address_ar: str | None = None
    phone: str | None = None
    is_active: bool | None = None


@sis_router.post("/api/v1/campuses", status_code=status.HTTP_201_CREATED)
async def create_tenant_campus(
    payload: CampusCreatePayload,
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                INSERT INTO campuses (code, name_en, name_ar, address_en, address_ar, phone, is_active)
                VALUES (:code, :en, :ar, :aen, :aar, :ph, TRUE)
                RETURNING id::text AS id, code, name_en, name_ar, address_en, address_ar, phone, is_active
                """
            ),
            {
                "code": payload.code.strip().upper(),
                "en": payload.name_en.strip(),
                "ar": payload.name_ar.strip(),
                "aen": payload.address_en,
                "aar": payload.address_ar,
                "ph": payload.phone,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@sis_router.patch("/api/v1/campuses/{campus_id}")
async def update_tenant_campus(
    campus_id: UUID,
    payload: CampusPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data] + ["updated_at = NOW()"]
    row = (
        await db.execute(
            text(f"UPDATE campuses SET {', '.join(sets)} WHERE id = CAST(:cid AS uuid) RETURNING id::text AS id, code, name_en, name_ar, is_active"),
            {**data, "cid": str(campus_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Campus not found.")
    await db.commit()
    return dict(row)


@sis_router.delete("/api/v1/campuses/{campus_id}")
async def deactivate_tenant_campus(
    campus_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("UPDATE campuses SET is_active = FALSE, updated_at = NOW() WHERE id = CAST(:cid AS uuid) RETURNING id::text AS id, is_active"),
            {"cid": str(campus_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Campus not found.")
    await db.commit()
    return dict(row)


@sis_router.post("/api/v1/public/admissions/upload-document", status_code=status.HTTP_201_CREATED)
async def public_upload_school_admission_document(
    request: Request,
    file: UploadFile = File(...),
    document_type: str = Query(default="STUDENT_DOCUMENT", max_length=60),
    tenant: TenantContext = Depends(resolve_tenant),
) -> dict[str, Any]:
    """Uploads an applicant admission document (.pdf/.png/.jpg/.webp) with magic-byte validation for K-12/Kindergarten/Training."""
    from app.core.tenancy import redis_client
    from app.modules.auth.password_policy import check_redis_rate_limit
    from app.modules.higher_ed.service import validate_and_store_admission_document

    client_ip = (request.headers.get("X-Real-IP") or (request.client.host if request.client else "unknown")).strip()
    allowed, _ = await check_redis_rate_limit(redis_client, f"pub_upload_sis:{tenant.tenant_id}:{client_ip}", 20, 300)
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
    return {**stored, "document_type": document_type.strip().upper()}


@sis_router.post("/api/v1/public/admissions", status_code=status.HTTP_201_CREATED)
async def submit_public_admission(
    payload: PublicAdmissionPayload,
    background_tasks: BackgroundTasks,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Accepts a public online student admission application for a school campus."""
    landing = (
        await db.execute(
            text(
                """
                SELECT admissions_open
                FROM school_landing_pages
                WHERE campus_id = CAST(:cid AS uuid) OR campus_id IS NULL
                ORDER BY campus_id NULLS LAST
                LIMIT 1
                """
            ),
            {"cid": str(payload.campus_id)},
        )
    ).mappings().first()
    if landing is not None and not landing["admissions_open"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Online admissions are currently closed for this campus.",
        )

    campus = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, name_en, name_ar
                FROM campuses
                WHERE id = CAST(:cid AS uuid) AND is_active = TRUE
                LIMIT 1
                """
            ),
            {"cid": str(payload.campus_id)},
        )
    ).mappings().first()
    if not campus:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target campus not found.")

    if payload.target_academic_year_id:
        year_row = (
            await db.execute(
                text("SELECT id::text AS id, code FROM academic_years WHERE id = CAST(:yid AS uuid)"),
                {"yid": str(payload.target_academic_year_id)},
            )
        ).mappings().first()
    else:
        year_row = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, code
                    FROM academic_years
                    WHERE is_current = TRUE
                    ORDER BY start_date DESC
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()

    if not year_row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active academic year found for admission.",
        )

    program = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, name_en, name_ar
                FROM programs_or_grades
                WHERE id = CAST(:pgid AS uuid) AND campus_id = CAST(:cid AS uuid)
                LIMIT 1
                """
            ),
            {"pgid": str(payload.target_program_grade_id), "cid": campus["id"]},
        )
    ).mappings().first()
    if not program:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected grade/program does not belong to the chosen campus.",
        )

    year_prefix = year_row["code"].split("-")[0][:4]
    application_no = f"APP-{year_prefix}-{secrets.token_hex(3).upper()}"
    tracking_token = build_application_status_token(tenant.slug, application_no)

    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO admission_applications (
                    application_no, campus_id, target_academic_year_id, target_program_grade_id,
                    student_name_en, student_name_ar, date_of_birth, gender,
                    guardian_info, documents_checklist, status, public_zoning_code,
                    status_tracking_token
                )
                VALUES (
                    :application_no, CAST(:campus_id AS uuid), CAST(:year_id AS uuid), CAST(:pg_id AS uuid),
                    :student_name_en, :student_name_ar, :dob, :gender,
                    CAST(:guardian_info AS jsonb), CAST(:docs AS jsonb), 'APPLIED', :zoning_code,
                    :tracking_token
                )
                RETURNING id::text AS id, application_no, status, submitted_at, status_tracking_token
                """
            ),
            {
                "application_no": application_no,
                "campus_id": campus["id"],
                "year_id": year_row["id"],
                "pg_id": program["id"],
                "student_name_en": payload.student_name_en.strip(),
                "student_name_ar": payload.student_name_ar.strip(),
                "dob": payload.date_of_birth,
                "gender": payload.gender,
                "guardian_info": json.dumps(payload.guardian_info.model_dump()),
                "docs": json.dumps([d.model_dump() for d in payload.documents_checklist]),
                "zoning_code": payload.public_zoning_code.strip() if payload.public_zoning_code else None,
                "tracking_token": tracking_token,
            },
        )
    ).mappings().first()

    # Queue bilingual receipt confirmation to guardian Email & WhatsApp/SMS + non-blocking dispatch
    from app.modules.communications.notification_engine import enqueue_domain_event_notifications
    from app.modules.users.service import tenant_public_base_url

    base_url = tenant_public_base_url(tenant.slug, tenant.custom_domain)
    tracking_url = f"{base_url}/apply/status/{inserted['status_tracking_token']}"
    guardian_contact = payload.guardian_info.phone_whatsapp or payload.guardian_info.phone_primary
    guardian_email = payload.guardian_info.email.strip().lower() if payload.guardian_info.email else None

    await enqueue_domain_event_notifications(
        db,
        tenant,
        event_code="ADMISSION_SUBMITTED",
        email=guardian_email,
        phone=guardian_contact,
        locale=tenant.default_locale or "ar",
        variables={
            "student_name": payload.student_name_ar if (tenant.default_locale or "ar") == "ar" else payload.student_name_en,
            "application_no": application_no,
            "tracking_url": tracking_url,
        },
        metadata={
            "application_id": inserted["id"],
            "application_no": application_no,
            "status_tracking_token": inserted["status_tracking_token"],
        },
        background_tasks=background_tasks,
    )

    return {
        "application_id": inserted["id"],
        "application_no": inserted["application_no"],
        "status_tracking_token": inserted["status_tracking_token"],
        "tracking_url": tracking_url,
        "status": inserted["status"],
        "campus": dict(campus),
        "program_grade": dict(program),
        "submitted_at": inserted["submitted_at"].isoformat(),
    }


@sis_router.get("/api/v1/public/admissions/{application_no}/status")
async def track_public_admission_status(
    application_no: str,
    guardian_phone: str = Query(..., min_length=6, max_length=50),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Allows a guardian to track application status using reference number + guardian phone."""
    row = (
        await db.execute(
            text(
                """
                SELECT a.application_no, a.student_name_en, a.student_name_ar,
                       a.status, a.submitted_at, a.updated_at,
                       c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       pg.name_en AS program_name_en, pg.name_ar AS program_name_ar
                FROM admission_applications a
                JOIN campuses c ON c.id = a.campus_id
                JOIN programs_or_grades pg ON pg.id = a.target_program_grade_id
                WHERE a.application_no = :app_no
                  AND (a.guardian_info->>'phone_primary' = :phone
                       OR a.guardian_info->>'phone_whatsapp' = :phone)
                LIMIT 1
                """
            ),
            {"app_no": application_no.strip().upper(), "phone": guardian_phone.strip()},
        )
    ).mappings().first()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application not found for the provided reference number and guardian phone.",
        )

    return {
        "application_no": row["application_no"],
        "student_name_en": row["student_name_en"],
        "student_name_ar": row["student_name_ar"],
        "status": row["status"],
        "campus_name_en": row["campus_name_en"],
        "campus_name_ar": row["campus_name_ar"],
        "program_name_en": row["program_name_en"],
        "program_name_ar": row["program_name_ar"],
        "submitted_at": row["submitted_at"].isoformat(),
        "updated_at": row["updated_at"].isoformat(),
    }


# ------------------------------------------------------------------
# 2. Registrar Application Review & Approval (Auto-Enrollment)
# ------------------------------------------------------------------
@sis_router.get("/api/v1/sis/admissions")
async def list_admission_applications(
    campus_id: UUID | None = Query(default=None),
    application_status: str | None = Query(default=None, alias="status"),
    academic_year_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(require_permission("sis.admissions.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Lists admission applications scoped to the registrar's authorized campuses."""
    where_clauses: list[str] = ["1=1"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    if campus_id:
        assert_campus_access(current_user, str(campus_id))
        where_clauses.append("a.campus_id = CAST(:campus_id AS uuid)")
        params["campus_id"] = str(campus_id)
    elif not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return {"total": 0, "items": []}
        where_clauses.append("a.campus_id = ANY(CAST(:allowed_campuses AS uuid[]))")
        params["allowed_campuses"] = current_user.campus_ids

    if application_status:
        where_clauses.append("a.status = :status")
        params["status"] = application_status.upper()

    if academic_year_id:
        where_clauses.append("a.target_academic_year_id = CAST(:year_id AS uuid)")
        params["year_id"] = str(academic_year_id)

    if search:
        where_clauses.append(
            "(a.application_no ILIKE :q OR a.student_name_en ILIKE :q OR a.student_name_ar ILIKE :q "
            "OR a.guardian_info->>'phone_primary' ILIKE :q)"
        )
        params["q"] = f"%{search.strip()}%"

    where_sql = " AND ".join(where_clauses)

    total = (
        await db.execute(
            text(f"SELECT COUNT(*) FROM admission_applications a WHERE {where_sql}"),
            params,
        )
    ).scalar_one()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT a.id::text AS id, a.application_no, a.campus_id::text AS campus_id,
                       c.code AS campus_code, c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       a.target_academic_year_id::text AS target_academic_year_id,
                       ay.code AS academic_year_code,
                       a.target_program_grade_id::text AS target_program_grade_id,
                       pg.name_en AS program_name_en, pg.name_ar AS program_name_ar,
                       a.student_name_en, a.student_name_ar, a.date_of_birth, a.gender,
                       a.guardian_info, a.documents_checklist, a.status,
                       a.public_zoning_code, a.reviewed_by::text AS reviewed_by,
                       a.submitted_at, a.updated_at
                FROM admission_applications a
                JOIN campuses c ON c.id = a.campus_id
                JOIN academic_years ay ON ay.id = a.target_academic_year_id
                JOIN programs_or_grades pg ON pg.id = a.target_program_grade_id
                WHERE {where_sql}
                ORDER BY a.submitted_at DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            params,
        )
    ).mappings().all()

    return {"total": total, "items": [dict(r) for r in rows]}


@sis_router.patch("/api/v1/sis/admissions/{application_id}/review")
async def review_admission_application(
    application_id: UUID,
    payload: ApplicationReviewPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("sis.admissions.review")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Updates application review stage enforcing the explicit Admission state machine."""
    app_row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, status, public_zoning_code
                FROM admission_applications
                WHERE id = CAST(:aid AS uuid)
                FOR UPDATE
                """
            ),
            {"aid": str(application_id)},
        )
    ).mappings().first()

    if not app_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admission application not found.")

    assert_campus_access(current_user, app_row["campus_id"])
    next_status = validate_admission_transition(
        app_row["status"],
        payload.status,
        institution_sector=tenant.institution_sector,
    )

    updates = [
        "status = :new_status",
        "reviewed_by = CAST(:reviewer_id AS uuid)",
        "updated_at = NOW()",
    ]
    params: dict[str, Any] = {
        "aid": str(application_id),
        "new_status": next_status,
        "reviewer_id": current_user.user_id,
    }
    if payload.documents_checklist is not None:
        updates.append("documents_checklist = CAST(:docs AS jsonb)")
        params["docs"] = json.dumps([d.model_dump() for d in payload.documents_checklist])
    if payload.public_zoning_code is not None:
        cleaned_zoning = validate_admission_sector_rules(
            tenant.institution_sector,
            public_zoning_code=payload.public_zoning_code,
            require_zoning_now=False,
        )
        updates.append("public_zoning_code = :zoning_code")
        params["zoning_code"] = cleaned_zoning

    updated = (
        await db.execute(
            text(
                f"""
                UPDATE admission_applications
                SET {", ".join(updates)}
                WHERE id = CAST(:aid AS uuid)
                RETURNING id::text AS id, application_no, status, documents_checklist,
                          public_zoning_code, reviewed_by::text AS reviewed_by, updated_at
                """
            ),
            params,
        )
    ).mappings().first()

    return dict(updated)


@sis_router.post(
    "/api/v1/sis/admissions/{application_id}/approve",
    status_code=status.HTTP_201_CREATED,
)
async def approve_and_enroll_application(
    application_id: UUID,
    payload: ApplicationApprovePayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("sis.admissions.approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Approves an ACCEPTED admission application and atomically creates student, guardian link, and enrollment."""
    app_row = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.application_no, a.campus_id::text AS campus_id,
                       a.target_academic_year_id::text AS academic_year_id,
                       a.target_program_grade_id::text AS program_grade_id,
                       a.student_name_en, a.student_name_ar, a.date_of_birth, a.gender,
                       a.guardian_info, a.status, a.public_zoning_code,
                       c.code AS campus_code, ay.code AS academic_year_code
                FROM admission_applications a
                JOIN campuses c ON c.id = a.campus_id
                JOIN academic_years ay ON ay.id = a.target_academic_year_id
                WHERE a.id = CAST(:aid AS uuid)
                FOR UPDATE OF a
                """
            ),
            {"aid": str(application_id)},
        )
    ).mappings().first()

    if not app_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admission application not found.")

    assert_campus_access(current_user, app_row["campus_id"])
    validate_admission_transition(
        app_row["status"],
        "ENROLLED",
        institution_sector=tenant.institution_sector,
    )
    validate_admission_sector_rules(
        tenant.institution_sector,
        public_zoning_code=app_row["public_zoning_code"],
        require_zoning_now=True,
    )
    await enforce_student_seat_limit(tenant.tenant_id, db, adding=1)

    section_id_str: str | None = None
    roll_number = payload.roll_number.strip() if payload.roll_number else None

    if payload.section_id:
        sec_row = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id, s.capacity,
                           COALESCE(s.gender_scope, 'MIXED') AS gender_scope,
                           (SELECT COUNT(*) FROM student_enrollments se
                            WHERE se.section_id = s.id AND se.enrollment_status = 'ENROLLED') AS current_count
                    FROM sections s
                    WHERE s.id = CAST(:sid AS uuid)
                      AND s.program_grade_id = CAST(:pgid AS uuid)
                      AND s.academic_year_id = CAST(:yid AS uuid)
                    LIMIT 1
                    """
                ),
                {
                    "sid": str(payload.section_id),
                    "pgid": app_row["program_grade_id"],
                    "yid": app_row["academic_year_id"],
                },
            )
        ).mappings().first()
        if not sec_row:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Section does not match the application's grade/program and academic year.",
            )
        validate_section_gender_compatibility(app_row["gender"], sec_row["gender_scope"])
        if sec_row["current_count"] >= sec_row["capacity"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Selected section has reached maximum student capacity.",
            )
        section_id_str = sec_row["id"]
        if not roll_number:
            roll_number = f"{sec_row['current_count'] + 1:02d}"

    # 1. Auto-generate Admission Number & QR Badge Token
    admission_no = await _generate_admission_no(
        db,
        academic_year_code=app_row["academic_year_code"],
        campus_code=app_row["campus_code"],
    )
    qr_badge_token = f"STU-{secrets.token_urlsafe(24)}"

    # 2. Insert Student Record
    student_row = (
        await db.execute(
            text(
                """
                INSERT INTO students (
                    admission_no, national_id, full_name_en, full_name_ar,
                    date_of_birth, gender, qr_badge_token, status
                )
                VALUES (
                    :admission_no, :national_id, :full_name_en, :full_name_ar,
                    :dob, :gender, :qr_token, 'ACTIVE'
                )
                RETURNING id::text AS id, admission_no, qr_badge_token, status
                """
            ),
            {
                "admission_no": admission_no,
                "national_id": payload.national_id.strip() if payload.national_id else None,
                "full_name_en": app_row["student_name_en"],
                "full_name_ar": app_row["student_name_ar"],
                "dob": app_row["date_of_birth"],
                "gender": app_row["gender"],
                "qr_token": qr_badge_token,
            },
        )
    ).mappings().first()

    # 3. Create or Re-use Guardian Record (sibling deduplication by national_id or phone_primary)
    g_info = app_row["guardian_info"] or {}
    g_phone = str(g_info.get("phone_primary") or "").strip()
    g_nid = str(g_info.get("national_id") or "").strip() or None
    relationship = str(g_info.get("relationship") or "FATHER").upper()
    if relationship not in {"FATHER", "MOTHER", "GUARDIAN", "SPONSOR"}:
        relationship = "GUARDIAN"

    existing_guardian = None
    if g_nid:
        existing_guardian = (
            await db.execute(
                text("SELECT id::text AS id FROM guardians WHERE national_id = :nid LIMIT 1"),
                {"nid": g_nid},
            )
        ).mappings().first()
    if not existing_guardian and g_phone:
        existing_guardian = (
            await db.execute(
                text("SELECT id::text AS id FROM guardians WHERE phone_primary = :phone LIMIT 1"),
                {"phone": g_phone},
            )
        ).mappings().first()

    if existing_guardian:
        guardian_id = existing_guardian["id"]
    else:
        guardian_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO guardians (
                        national_id, full_name_en, full_name_ar,
                        phone_primary, phone_whatsapp, occupation, address
                    )
                    VALUES (
                        :nid, :name_en, :name_ar,
                        :phone_primary, :phone_whatsapp, :occupation, :address
                    )
                    RETURNING id::text
                    """
                ),
                {
                    "nid": g_nid,
                    "name_en": str(g_info.get("full_name_en") or "Guardian").strip(),
                    "name_ar": str(g_info.get("full_name_ar") or "ولي الأمر").strip(),
                    "phone_primary": g_phone or "N/A",
                    "phone_whatsapp": g_info.get("phone_whatsapp"),
                    "occupation": g_info.get("occupation"),
                    "address": g_info.get("address"),
                },
            )
        ).scalar_one()

    await db.execute(
        text(
            """
            INSERT INTO student_guardians (student_id, guardian_id, relationship, is_financial_sponsor)
            VALUES (CAST(:sid AS uuid), CAST(:gid AS uuid), :rel, :is_sponsor)
            ON CONFLICT (student_id, guardian_id) DO NOTHING
            """
        ),
        {
            "sid": student_row["id"],
            "gid": guardian_id,
            "rel": relationship,
            "is_sponsor": payload.is_financial_sponsor,
        },
    )

    # 4. Create Enrollment Record
    enrollment_row = (
        await db.execute(
            text(
                """
                INSERT INTO student_enrollments (
                    student_id, campus_id, academic_year_id, program_grade_id,
                    section_id, roll_number, enrollment_status
                )
                VALUES (
                    CAST(:student_id AS uuid), CAST(:campus_id AS uuid), CAST(:year_id AS uuid),
                    CAST(:pg_id AS uuid), CAST(:section_id AS uuid), :roll_number, 'ENROLLED'
                )
                RETURNING id::text AS id, enrollment_status, roll_number, enrolled_at
                """
            ),
            {
                "student_id": student_row["id"],
                "campus_id": app_row["campus_id"],
                "year_id": app_row["academic_year_id"],
                "pg_id": app_row["program_grade_id"],
                "section_id": section_id_str,
                "roll_number": roll_number,
            },
        )
    ).mappings().first()

    # 5. Mark Admission Application as ENROLLED
    await db.execute(
        text(
            """
            UPDATE admission_applications
            SET status = 'ENROLLED',
                reviewed_by = CAST(:reviewer_id AS uuid),
                updated_at = NOW()
            WHERE id = CAST(:aid AS uuid)
            """
        ),
        {"reviewer_id": current_user.user_id, "aid": app_row["id"]},
    )

    # 6. Enqueue Bilingual Welcome Notification
    contact = g_info.get("phone_whatsapp") or g_phone
    if contact:
        channel = "WHATSAPP" if g_info.get("phone_whatsapp") else "SMS"
        if tenant.default_locale == "ar":
            welcome_body = (
                f"مبارك! تم قبول وتسجيل الطالب/ة {app_row['student_name_ar']}. "
                f"الرقم الأكاديمي: {admission_no}."
            )
        else:
            welcome_body = (
                f"Congratulations! {app_row['student_name_en']} is officially enrolled. "
                f"Admission No: {admission_no}."
            )
        await db.execute(
            text(
                """
                INSERT INTO notification_outbox (channel, recipient, body, status)
                VALUES (:channel, :recipient, :body, 'QUEUED')
                """
            ),
            {"channel": channel, "recipient": contact, "body": welcome_body},
        )

    return {
        "application_id": app_row["id"],
        "application_no": app_row["application_no"],
        "student_id": student_row["id"],
        "admission_no": student_row["admission_no"],
        "qr_badge_token": student_row["qr_badge_token"],
        "guardian_id": guardian_id,
        "enrollment_id": enrollment_row["id"],
        "roll_number": enrollment_row["roll_number"],
        "enrollment_status": enrollment_row["enrollment_status"],
        "enrolled_at": enrollment_row["enrolled_at"].isoformat(),
    }


# ------------------------------------------------------------------
# 3. Student Transfer Certificates (Internal Campus & External TC)
# ------------------------------------------------------------------
@sis_router.post(
    "/api/v1/sis/students/{student_id}/transfers",
    status_code=status.HTTP_201_CREATED,
)
async def create_student_transfer(
    student_id: UUID,
    payload: TransferCertificatePayload,
    current_user: AuthenticatedUser = Depends(require_permission("sis.transfers.create")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Issues an External Transfer Certificate (TC) or performs an Internal Campus transfer."""
    student_row = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.user_id::text AS user_id, s.admission_no,
                       s.full_name_en, s.full_name_ar, s.status,
                       se.id::text AS enrollment_id, se.campus_id::text AS current_campus_id,
                       se.academic_year_id::text AS academic_year_id,
                       se.program_grade_id::text AS program_grade_id
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT id, campus_id, academic_year_id, program_grade_id
                    FROM student_enrollments
                    WHERE student_id = s.id
                    ORDER BY enrolled_at DESC
                    LIMIT 1
                ) se ON TRUE
                WHERE s.id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(student_id)},
        )
    ).mappings().first()

    if not student_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found.")
    if not student_row["current_campus_id"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Student has no active campus enrollment to transfer from.",
        )

    assert_campus_access(current_user, student_row["current_campus_id"])

    # Compute live financial & library clearances
    unpaid_balance = (
        await db.execute(
            text(
                """
                SELECT COALESCE(SUM(net_amount - paid_amount), 0)
                FROM student_invoices
                WHERE student_id = CAST(:sid AS uuid)
                  AND status IN ('UNPAID', 'PARTIAL')
                """
            ),
            {"sid": student_row["id"]},
        )
    ).scalar_one()

    unreturned_books = 0
    if student_row["user_id"]:
        unreturned_books = (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM library_loans
                    WHERE borrower_user_id = CAST(:uid AS uuid)
                      AND returned_at IS NULL
                    """
                ),
                {"uid": student_row["user_id"]},
            )
        ).scalar_one()

    financial_clearance = float(unpaid_balance) <= 0.0
    library_clearance = int(unreturned_books) == 0

    if payload.transfer_type == "EXTERNAL_TC":
        if not payload.destination_school_name or len(payload.destination_school_name.strip()) < 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="destination_school_name is required for an External Transfer Certificate.",
            )
        if (not financial_clearance or not library_clearance) and not payload.override_clearances:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": "Transfer Certificate blocked pending clearance.",
                    "financial_clearance": financial_clearance,
                    "unpaid_balance": float(unpaid_balance),
                    "library_clearance": library_clearance,
                    "unreturned_books": int(unreturned_books),
                },
            )
    else:
        if not payload.to_campus_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="to_campus_id is required for an INTERNAL_CAMPUS transfer.",
            )
        if str(payload.to_campus_id) == student_row["current_campus_id"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target campus must differ from the student's current campus.",
            )
        target_campus = (
            await db.execute(
                text("SELECT id::text FROM campuses WHERE id = CAST(:cid AS uuid) AND is_active = TRUE"),
                {"cid": str(payload.to_campus_id)},
            )
        ).scalar_one_or_none()
        if not target_campus:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Destination campus not found.")

    eff_date = payload.effective_date or date.today()
    certificate_no = await _generate_certificate_no(db, effective=eff_date)

    transfer_row = (
        await db.execute(
            text(
                """
                INSERT INTO student_transfers (
                    student_id, transfer_type, from_campus_id, to_campus_id,
                    destination_school_name, certificate_no,
                    financial_clearance, library_clearance,
                    reason, approved_by, effective_date
                )
                VALUES (
                    CAST(:student_id AS uuid), :transfer_type, CAST(:from_campus_id AS uuid),
                    CAST(:to_campus_id AS uuid), :destination_school, :certificate_no,
                    :fin_clear, :lib_clear,
                    :reason, CAST(:approved_by AS uuid), :effective_date
                )
                RETURNING id::text AS id, certificate_no, transfer_type,
                          financial_clearance, library_clearance, effective_date, created_at
                """
            ),
            {
                "student_id": student_row["id"],
                "transfer_type": payload.transfer_type,
                "from_campus_id": student_row["current_campus_id"],
                "to_campus_id": str(payload.to_campus_id) if payload.to_campus_id else None,
                "destination_school": (
                    payload.destination_school_name.strip() if payload.destination_school_name else None
                ),
                "certificate_no": certificate_no,
                "fin_clear": financial_clearance,
                "lib_clear": library_clearance,
                "reason": payload.reason.strip() if payload.reason else None,
                "approved_by": current_user.user_id,
                "effective_date": eff_date,
            },
        )
    ).mappings().first()

    if payload.transfer_type == "EXTERNAL_TC":
        await db.execute(
            text("UPDATE students SET status = 'TRANSFERRED', updated_at = NOW() WHERE id = CAST(:sid AS uuid)"),
            {"sid": student_row["id"]},
        )
        from app.modules.facilities_security.facilities_security_router import (
            revoke_active_passes_for_subject,
        )
        await revoke_active_passes_for_subject(db, student_id=student_row["id"], reason="EXTERNAL_TC")
        await db.execute(
            text(
                """
                UPDATE student_enrollments
                SET enrollment_status = 'TRANSFERRED'
                WHERE id = CAST(:eid AS uuid)
                """
            ),
            {"eid": student_row["enrollment_id"]},
        )
    else:
        next_pg_id = str(payload.to_program_grade_id) if payload.to_program_grade_id else student_row["program_grade_id"]
        await db.execute(
            text(
                """
                UPDATE student_enrollments
                SET campus_id = CAST(:to_cid AS uuid),
                    program_grade_id = CAST(:to_pg AS uuid),
                    section_id = CAST(:to_sec AS uuid)
                WHERE id = CAST(:eid AS uuid)
                """
            ),
            {
                "to_cid": str(payload.to_campus_id),
                "to_pg": next_pg_id,
                "to_sec": str(payload.to_section_id) if payload.to_section_id else None,
                "eid": student_row["enrollment_id"],
            },
        )

    return {
        "transfer_id": transfer_row["id"],
        "student_id": student_row["id"],
        "admission_no": student_row["admission_no"],
        "certificate_no": transfer_row["certificate_no"],
        "transfer_type": transfer_row["transfer_type"],
        "financial_clearance": transfer_row["financial_clearance"],
        "library_clearance": transfer_row["library_clearance"],
        "effective_date": transfer_row["effective_date"].isoformat(),
        "created_at": transfer_row["created_at"].isoformat(),
    }


@sis_router.get("/api/v1/sis/transfers")
async def list_student_transfers(
    campus_id: UUID | None = Query(default=None),
    transfer_type: Literal["INTERNAL_CAMPUS", "EXTERNAL_TC"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(require_permission("sis.transfers.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Lists issued Transfer Certificates & internal campus transfers."""
    where_clauses = ["1=1"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    if campus_id:
        assert_campus_access(current_user, str(campus_id))
        where_clauses.append(
            "(t.from_campus_id = CAST(:cid AS uuid) OR t.to_campus_id = CAST(:cid AS uuid))"
        )
        params["cid"] = str(campus_id)
    elif not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return {"total": 0, "items": []}
        where_clauses.append(
            "(t.from_campus_id = ANY(CAST(:allowed AS uuid[])) OR t.to_campus_id = ANY(CAST(:allowed AS uuid[])))"
        )
        params["allowed"] = current_user.campus_ids

    if transfer_type:
        where_clauses.append("t.transfer_type = :ttype")
        params["ttype"] = transfer_type

    where_sql = " AND ".join(where_clauses)
    total = (
        await db.execute(text(f"SELECT COUNT(*) FROM student_transfers t WHERE {where_sql}"), params)
    ).scalar_one()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT t.id::text AS id, t.certificate_no, t.transfer_type,
                       t.student_id::text AS student_id, s.admission_no,
                       s.full_name_en, s.full_name_ar,
                       fc.name_en AS from_campus_en, fc.name_ar AS from_campus_ar,
                       tc.name_en AS to_campus_en, tc.name_ar AS to_campus_ar,
                       t.destination_school_name, t.financial_clearance, t.library_clearance,
                       t.reason, t.effective_date, t.created_at
                FROM student_transfers t
                JOIN students s ON s.id = t.student_id
                JOIN campuses fc ON fc.id = t.from_campus_id
                LEFT JOIN campuses tc ON tc.id = t.to_campus_id
                WHERE {where_sql}
                ORDER BY t.created_at DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            params,
        )
    ).mappings().all()

    return {"total": total, "items": [dict(r) for r in rows]}


# ------------------------------------------------------------------
# 4. Multi-Campus Student Directory & Full Student Profile
# ------------------------------------------------------------------
@sis_router.get("/api/v1/sis/students")
async def list_students_directory(
    campus_id: UUID | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    program_grade_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    student_status: Literal["ACTIVE", "TRANSFERRED", "GRADUATED", "WITHDRAWN"] | None = Query(
        default=None, alias="status"
    ),
    gender: Literal["MALE", "FEMALE"] | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Multi-campus student directory with campus-scoped RBAC enforcement and guardian lookup."""
    where_clauses = ["1=1"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    if campus_id:
        assert_campus_access(current_user, str(campus_id))
        where_clauses.append("se.campus_id = CAST(:campus_id AS uuid)")
        params["campus_id"] = str(campus_id)
    elif not current_user.has_all_campus_access:
        if not current_user.campus_ids:
            return {"total": 0, "items": []}
        where_clauses.append("se.campus_id = ANY(CAST(:allowed_campuses AS uuid[]))")
        params["allowed_campuses"] = current_user.campus_ids

    if academic_year_id:
        where_clauses.append("se.academic_year_id = CAST(:year_id AS uuid)")
        params["year_id"] = str(academic_year_id)
    if program_grade_id:
        where_clauses.append("se.program_grade_id = CAST(:pg_id AS uuid)")
        params["pg_id"] = str(program_grade_id)
    if section_id:
        where_clauses.append("se.section_id = CAST(:section_id AS uuid)")
        params["section_id"] = str(section_id)
    if student_status:
        where_clauses.append("s.status = :student_status")
        params["student_status"] = student_status
    if gender:
        where_clauses.append("s.gender = :gender")
        params["gender"] = gender
    if search:
        where_clauses.append(
            "(s.admission_no ILIKE :q OR s.full_name_en ILIKE :q OR s.full_name_ar ILIKE :q "
            "OR s.national_id ILIKE :q OR g.phone_primary ILIKE :q)"
        )
        params["q"] = f"%{search.strip()}%"

    where_sql = " AND ".join(where_clauses)

    base_joins = """
        FROM students s
        LEFT JOIN LATERAL (
            SELECT se1.*
            FROM student_enrollments se1
            WHERE se1.student_id = s.id
            ORDER BY se1.enrolled_at DESC
            LIMIT 1
        ) se ON TRUE
        LEFT JOIN campuses c ON c.id = se.campus_id
        LEFT JOIN academic_years ay ON ay.id = se.academic_year_id
        LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
        LEFT JOIN sections sec ON sec.id = se.section_id
        LEFT JOIN LATERAL (
            SELECT g1.full_name_en, g1.full_name_ar, g1.phone_primary, sg1.relationship
            FROM student_guardians sg1
            JOIN guardians g1 ON g1.id = sg1.guardian_id
            WHERE sg1.student_id = s.id
            ORDER BY sg1.is_financial_sponsor DESC
            LIMIT 1
        ) g ON TRUE
    """

    total = (
        await db.execute(
            text(f"SELECT COUNT(*) {base_joins} WHERE {where_sql}"),
            params,
        )
    ).scalar_one()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS id, s.admission_no, s.national_id,
                       s.full_name_en, s.full_name_ar, s.date_of_birth, s.gender,
                       s.status, s.qr_badge_token,
                       s.biometric_enroll_id, s.rfid_card_uid,
                       se.campus_id::text AS campus_id, c.code AS campus_code,
                       c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       ay.code AS academic_year_code,
                       pg.name_en AS program_name_en, pg.name_ar AS program_name_ar,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       se.roll_number, se.enrollment_status,
                       g.full_name_en AS guardian_name_en, g.full_name_ar AS guardian_name_ar,
                       g.phone_primary AS guardian_phone, g.relationship AS guardian_relationship
                {base_joins}
                WHERE {where_sql}
                ORDER BY s.created_at DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            params,
        )
    ).mappings().all()

    return {"total": total, "items": [dict(r) for r in rows]}


@sis_router.get("/api/v1/sis/students/{student_id}")
async def get_student_profile(
    student_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns full multi-campus student dossier: identity, enrollments, guardians, and transfers."""
    student = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, user_id::text AS user_id, admission_no, national_id,
                       full_name_en, full_name_ar, date_of_birth, gender,
                       photo_url, nationality, blood_group, emergency_contact_json, address,
                       qr_badge_token, status, created_at, updated_at
                FROM students
                WHERE id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(student_id)},
        )
    ).mappings().first()

    if not student:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found.")

    enrollments = (
        await db.execute(
            text(
                """
                SELECT se.id::text AS id, se.campus_id::text AS campus_id,
                       c.code AS campus_code, c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       ay.code AS academic_year_code,
                       pg.name_en AS program_name_en, pg.name_ar AS program_name_ar,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       se.roll_number, se.enrollment_status, se.enrolled_at
                FROM student_enrollments se
                JOIN campuses c ON c.id = se.campus_id
                JOIN academic_years ay ON ay.id = se.academic_year_id
                JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                LEFT JOIN sections sec ON sec.id = se.section_id
                WHERE se.student_id = CAST(:sid AS uuid)
                ORDER BY se.enrolled_at DESC
                """
            ),
            {"sid": student["id"]},
        )
    ).mappings().all()

    if enrollments and not current_user.has_all_campus_access:
        enrolled_campuses = {e["campus_id"] for e in enrollments}
        if not enrolled_campuses.intersection(set(current_user.campus_ids)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: student does not belong to your assigned campus(es).",
            )

    guardians = (
        await db.execute(
            text(
                """
                SELECT g.id::text AS id, g.national_id, g.full_name_en, g.full_name_ar,
                       g.phone_primary, g.phone_whatsapp, g.occupation, g.address,
                       sg.relationship, sg.is_financial_sponsor
                FROM student_guardians sg
                JOIN guardians g ON g.id = sg.guardian_id
                WHERE sg.student_id = CAST(:sid AS uuid)
                ORDER BY sg.is_financial_sponsor DESC
                """
            ),
            {"sid": student["id"]},
        )
    ).mappings().all()

    transfers = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, transfer_type, certificate_no,
                       destination_school_name, financial_clearance, library_clearance,
                       reason, effective_date, created_at
                FROM student_transfers
                WHERE student_id = CAST(:sid AS uuid)
                ORDER BY created_at DESC
                """
            ),
            {"sid": student["id"]},
        )
    ).mappings().all()

    doc_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, student_id::text AS student_id, campus_id::text AS campus_id,
                       document_type, title_en, title_ar, file_url, file_mime_type,
                       file_size_bytes, sha256_hash, verification_status, rejection_reason,
                       issued_at, expires_at, verified_by::text AS verified_by,
                       verified_at, created_at
                FROM student_documents
                WHERE student_id = CAST(:sid AS uuid)
                ORDER BY created_at DESC
                """
            ),
            {"sid": student["id"]},
        )
    ).mappings().all()
    documents = [
        {**dict(d), "expiry_flag": compute_expiry_flag(d["expires_at"])}
        for d in doc_rows
    ]
    completeness = calculate_dossier_completeness(
        "students",
        documents,
        has_photo=bool(student["photo_url"]),
    )

    return {
        **dict(student),
        "enrollments": [dict(e) for e in enrollments],
        "guardians": [dict(g) for g in guardians],
        "transfers": [dict(t) for t in transfers],
        "documents": documents,
        "dossier_completeness": completeness,
    }


# ------------------------------------------------------------------
# Phase E4: Enhanced Registration, Sibling Auto-Linking, Waitlist,
# Interviews & Zero-PII Public QR Application Status Tracking
# ------------------------------------------------------------------
def build_application_status_token(tenant_slug: str, reference_no: str) -> str:
    """Generates a deterministic URL-safe status tracking token for /apply/status/[token]."""
    import hashlib

    raw = f"{tenant_slug.strip().lower()}|{reference_no.strip().upper()}".encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()[:10].upper()
    clean_ref = "".join(ch for ch in reference_no.upper() if ch.isalnum() or ch == "-")[:24]
    return f"APPTRK-{clean_ref}-{digest}"


def build_public_application_status_view(app_row: dict[str, Any]) -> dict[str, Any]:
    """Returns strictly sanitized public application status metadata with ZERO PII leak."""
    return {
        "valid": True,
        "reference_no": app_row.get("reference_no"),
        "status": app_row.get("status"),
        "institution_sector": app_row.get("institution_sector", "PRIVATE"),
        "grade_label": app_row.get("grade_label") or app_row.get("program_name_en"),
        "campus_code": app_row.get("campus_code"),
        "waitlist_position": app_row.get("waitlist_position"),
        "interview_scheduled_at": app_row.get("interview_scheduled_at"),
        "seat_deposit_status": app_row.get("seat_deposit_status", "NOT_REQUIRED"),
        "sibling_linked": bool(app_row.get("linked_sibling_student_id")),
        "submitted_at": app_row.get("created_at"),
    }


def validate_dynamic_registration_intake(
    *,
    sector: str,
    tenant_slug: str,
    guardian_phone: str,
    existing_guardian_phones: set[str],
    public_zoning_code: str | None,
    seat_deposit_amount: float,
    document_urls: list[str],
    allergies: list[str] | None = None,
) -> dict[str, Any]:
    """Validates Phase E4 dynamic registration rules, tenant-confined media paths, and sibling linking."""
    normalized_sector = (sector or "PRIVATE").strip().upper()
    expected_prefix = f"/media/{tenant_slug.strip().lower()}/"
    for url in document_urls:
        cleaned = (url or "").strip()
        if not cleaned.startswith(expected_prefix) or ".." in cleaned or "\\" in cleaned:
            raise ValueError(
                f"Uploaded checklist document '{cleaned}' must be confined to '{expected_prefix}'."
            )

    if normalized_sector == "PUBLIC":
        if not (public_zoning_code or "").strip():
            raise ValueError("PUBLIC school registration requires a mandatory catchment public_zoning_code.")
        seat_deposit_status = "EXEMPT_PUBLIC"
        effective_deposit = 0.0
    else:
        if seat_deposit_amount < 0:
            raise ValueError("Seat reservation deposit cannot be negative.")
        seat_deposit_status = "PENDING" if seat_deposit_amount > 0 else "NOT_REQUIRED"
        effective_deposit = float(seat_deposit_amount)

    normalized_phone = "".join(ch for ch in (guardian_phone or "") if ch.isdigit())
    normalized_existing = {
        "".join(ch for ch in p if ch.isdigit()) for p in existing_guardian_phones if p
    }
    auto_linked_sibling = bool(normalized_phone and normalized_phone in normalized_existing)

    return {
        "valid": True,
        "sector": normalized_sector,
        "auto_linked_sibling": auto_linked_sibling,
        "sibling_priority": auto_linked_sibling,
        "seat_deposit_amount": effective_deposit,
        "seat_deposit_status": seat_deposit_status,
        "allergies_recorded": [a.strip() for a in (allergies or []) if a and a.strip()],
        "verified_media_count": len(document_urls),
    }


class WaitlistAssignPayload(BaseModel):
    priority_rank: int = Field(..., ge=1, le=5000)
    sibling_priority: bool = False


class InterviewSchedulePayload(BaseModel):
    interview_scheduled_at: str = Field(..., min_length=8, max_length=64)
    jitsi_room_url: str | None = Field(default=None, max_length=500)


@sis_router.get("/api/v1/public/admissions/qr/{tracking_token}")
async def public_admission_tracking_qr_svg(
    tracking_token: str,
    tenant: TenantContext = Depends(resolve_tenant),
) -> HTMLResponse:
    """Returns a self-hosted scannable SVG QR code linking to `/apply/status/{tracking_token}`."""
    import io
    import qrcode
    import qrcode.image.svg
    from app.modules.users.service import tenant_public_base_url

    clean_tok = "".join(ch for ch in tracking_token.strip() if ch.isalnum() or ch in "-_")[:80]
    if not clean_tok:
        raise HTTPException(status_code=400, detail="Invalid tracking token.")
    target_url = f"{tenant_public_base_url(tenant.slug, tenant.custom_domain)}/apply/status/{clean_tok}"
    qr = qrcode.QRCode(version=2, box_size=8, border=2)
    qr.add_data(target_url)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return HTMLResponse(
        content=buf.getvalue().decode("utf-8"),
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@sis_router.get("/api/v1/sis/admissions/status/{tracking_token}")
async def public_track_admission_status(
    tracking_token: str,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Unauthenticated QR application status endpoint supporting both K-12/Institute and Higher-Ed (zero PII)."""
    tok = tracking_token.strip()
    row = (
        await db.execute(
            text(
                """
                SELECT aa.application_no AS reference_no, aa.status, aa.waitlist_position,
                       aa.interview_scheduled_at, aa.seat_deposit_status,
                       aa.linked_sibling_student_id, aa.submitted_at AS created_at,
                       aa.updated_at, aa.status_tracking_token,
                       c.code AS campus_code, c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       pg.code AS grade_code, pg.name_en AS grade_label, pg.name_ar AS grade_label_ar
                FROM admission_applications aa
                LEFT JOIN campuses c ON c.id = aa.campus_id
                LEFT JOIN programs_or_grades pg ON pg.id = aa.target_program_grade_id
                WHERE aa.status_tracking_token = :tok
                   OR UPPER(aa.application_no) = UPPER(:tok)
                LIMIT 1
                """
            ),
            {"tok": tok},
        )
    ).mappings().first()

    if row:
        payload = dict(row)
        payload["institution_sector"] = tenant.institution_sector
        view = build_public_application_status_view(payload)
        view["application_type"] = "SCHOOL_INSTITUTE"
        view["institution_type"] = tenant.institution_type
        view["tracking_token"] = payload.get("status_tracking_token") or tok
        view["grade_code"] = payload.get("grade_code") or view.get("grade_label")
        view["grade_label_ar"] = payload.get("grade_label_ar") or view.get("grade_label")
        view["campus_name_en"] = payload.get("campus_name_en")
        view["campus_name_ar"] = payload.get("campus_name_ar")
        view["sector"] = tenant.institution_sector
        updated_at = payload.get("updated_at")
        view["updated_at"] = updated_at.isoformat() if hasattr(updated_at, "isoformat") else str(updated_at or "")
        if hasattr(view.get("submitted_at"), "isoformat"):
            view["submitted_at"] = view["submitted_at"].isoformat()
        if hasattr(view.get("interview_scheduled_at"), "isoformat"):
            view["interview_scheduled_at"] = view["interview_scheduled_at"].isoformat()
        return view

    # Fallback: resolve Higher-Ed `university_admission_applications` by APPTRK token or application_no
    candidate_app_no = tok
    if tok.upper().startswith("APPTRK-"):
        parts = tok.split("-")
        if len(parts) >= 3:
            candidate_app_no = "-".join(parts[1:-1])

    uni_row = (
        await db.execute(
            text(
                """
                SELECT a.application_no, a.academic_year_label, a.status,
                       a.eligibility_passed, a.issued_academic_no, a.reviewer_notes,
                       a.created_at, a.updated_at,
                       s.code AS specialization_code, s.name_ar AS specialization_name_ar,
                       s.name_en AS specialization_name_en, s.degree_level,
                       f.code AS faculty_code, f.name_ar AS faculty_name_ar, f.name_en AS faculty_name_en
                FROM university_admission_applications a
                JOIN university_specializations s ON s.id = a.primary_specialization_id
                JOIN university_faculties f ON f.id = s.faculty_id
                WHERE UPPER(a.application_no) = UPPER(:app_no)
                   OR UPPER(a.application_no) = UPPER(:raw_tok)
                LIMIT 1
                """
            ),
            {"app_no": candidate_app_no, "raw_tok": tok},
        )
    ).mappings().first()

    if not uni_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application status token not found.",
        )

    expected_token = build_application_status_token(tenant.slug, uni_row["application_no"])
    if tok.upper().startswith("APPTRK-") and tok.upper() != expected_token.upper():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Application status token not found.",
        )

    return {
        "valid": True,
        "application_type": "UNIVERSITY",
        "institution_type": tenant.institution_type,
        "institution_sector": tenant.institution_sector,
        "sector": tenant.institution_sector,
        "reference_no": uni_row["application_no"],
        "tracking_token": expected_token,
        "status": uni_row["status"],
        "academic_year_label": uni_row["academic_year_label"],
        "eligibility_passed": bool(uni_row["eligibility_passed"]),
        "issued_academic_no": uni_row["issued_academic_no"],
        "reviewer_notes": uni_row["reviewer_notes"],
        "campus_code": uni_row["faculty_code"],
        "campus_name_ar": uni_row["faculty_name_ar"],
        "campus_name_en": uni_row["faculty_name_en"],
        "grade_code": uni_row["specialization_code"],
        "grade_label": uni_row["specialization_name_en"],
        "grade_label_ar": uni_row["specialization_name_ar"],
        "faculty_name_ar": uni_row["faculty_name_ar"],
        "faculty_name_en": uni_row["faculty_name_en"],
        "specialization_name_ar": uni_row["specialization_name_ar"],
        "specialization_name_en": uni_row["specialization_name_en"],
        "degree_level": uni_row["degree_level"],
        "seat_deposit_status": "NOT_REQUIRED",
        "interview_scheduled_at": None,
        "submitted_at": uni_row["created_at"].isoformat() if hasattr(uni_row["created_at"], "isoformat") else str(uni_row["created_at"] or ""),
        "updated_at": uni_row["updated_at"].isoformat() if hasattr(uni_row["updated_at"], "isoformat") else str(uni_row["updated_at"] or ""),
    }


@sis_router.post("/api/v1/sis/admissions/{application_id}/waitlist")
async def assign_application_waitlist(
    application_id: UUID,
    body: WaitlistAssignPayload,
    current_user: AuthenticatedUser = Depends(require_permission("sis.admissions.review")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    app_row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id,
                       target_program_grade_id::text AS program_grade_id
                FROM admission_applications
                WHERE id = CAST(:aid AS uuid)
                """
            ),
            {"aid": str(application_id)},
        )
    ).mappings().first()
    if not app_row:
        raise HTTPException(status_code=404, detail="Application not found.")
    assert_campus_access(current_user, app_row["campus_id"])

    await db.execute(
        text(
            """
            INSERT INTO admission_waitlist_entries (
                application_id, campus_id, program_grade_id, priority_rank, sibling_priority
            ) VALUES (
                CAST(:aid AS uuid), CAST(:cid AS uuid), CAST(:pgid AS uuid), :rank, :sib
            )
            ON CONFLICT (application_id) DO UPDATE
            SET priority_rank = EXCLUDED.priority_rank,
                sibling_priority = EXCLUDED.sibling_priority,
                updated_at = NOW()
            """
        ),
        {
            "aid": str(application_id),
            "cid": app_row["campus_id"],
            "pgid": app_row["program_grade_id"],
            "rank": body.priority_rank,
            "sib": body.sibling_priority,
        },
    )
    await db.execute(
        text(
            """
            UPDATE admission_applications
            SET waitlist_position = :rank, updated_at = NOW()
            WHERE id = CAST(:aid AS uuid)
            """
        ),
        {"aid": str(application_id), "rank": body.priority_rank},
    )
    await db.commit()
    return {
        "application_id": str(application_id),
        "waitlist_position": body.priority_rank,
        "sibling_priority": body.sibling_priority,
    }


@sis_router.post("/api/v1/sis/admissions/{application_id}/schedule-interview")
async def schedule_admission_interview(
    application_id: UUID,
    body: InterviewSchedulePayload,
    current_user: AuthenticatedUser = Depends(require_permission("sis.admissions.review")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    app_row = (
        await db.execute(
            text("SELECT campus_id::text AS campus_id FROM admission_applications WHERE id = CAST(:aid AS uuid)"),
            {"aid": str(application_id)},
        )
    ).mappings().first()
    if not app_row:
        raise HTTPException(status_code=404, detail="Application not found.")
    assert_campus_access(current_user, app_row["campus_id"])

    await db.execute(
        text(
            """
            UPDATE admission_applications
            SET interview_scheduled_at = CAST(:dt AS timestamptz),
                status = CASE WHEN status = 'APPLIED' THEN 'EXAM' ELSE status END,
                updated_at = NOW()
            WHERE id = CAST(:aid AS uuid)
            """
        ),
        {"aid": str(application_id), "dt": body.interview_scheduled_at},
    )
    await db.commit()
    return {
        "application_id": str(application_id),
        "interview_scheduled_at": body.interview_scheduled_at,
        "jitsi_room_url": body.jitsi_room_url,
    }


# ------------------------------------------------------------------
# Phase E7.2: Student 360° Profile Updates, Personal Photo & Official Dossier Files
# ------------------------------------------------------------------
class StudentProfileUpdatePayload(BaseModel):
    nationality: str | None = Field(default=None, max_length=80)
    blood_group: str | None = Field(default=None, max_length=10)
    emergency_contact_json: dict[str, Any] | None = None
    address: str | None = Field(default=None, max_length=500)
    biometric_enroll_id: str | None = Field(default=None, max_length=64)
    rfid_card_uid: str | None = Field(default=None, max_length=64)


class StudentDocumentVerifyPayload(BaseModel):
    verification_status: Literal["PENDING", "VERIFIED", "REJECTED"]
    rejection_reason: str | None = Field(default=None, max_length=500)


async def _load_student_and_enforce_campus(
    db: AsyncSession,
    *,
    student_id: UUID,
    current_user: AuthenticatedUser,
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.admission_no, s.full_name_en, s.full_name_ar,
                       s.photo_url, s.nationality, s.blood_group, s.qr_badge_token,
                       s.emergency_contact_json, s.address,
                       se.campus_id::text AS campus_id,
                       c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       pg.name_en AS program_name_en, pg.name_ar AS program_name_ar
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT campus_id, program_grade_id
                    FROM student_enrollments
                    WHERE student_id = s.id
                    ORDER BY enrolled_at DESC
                    LIMIT 1
                ) se ON TRUE
                LEFT JOIN campuses c ON c.id = se.campus_id
                LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                WHERE s.id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(student_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found.")
    if row["campus_id"]:
        assert_campus_access(current_user, row["campus_id"])
    return dict(row)


@sis_router.patch("/api/v1/sis/students/{student_id}/profile")
async def update_student_360_profile(
    student_id: UUID,
    payload: StudentProfileUpdatePayload,
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Updates extended 360° profile fields (nationality, blood group, emergency contact, address)."""
    await _load_student_and_enforce_campus(db, student_id=student_id, current_user=current_user)
    updates = ["updated_at = NOW()"]
    params: dict[str, Any] = {"sid": str(student_id)}
    if payload.nationality is not None:
        updates.append("nationality = :nationality")
        params["nationality"] = payload.nationality.strip()
    if payload.blood_group is not None:
        updates.append("blood_group = :blood_group")
        params["blood_group"] = payload.blood_group.strip().upper()
    if payload.emergency_contact_json is not None:
        updates.append("emergency_contact_json = CAST(:ec AS jsonb)")
        params["ec"] = json.dumps(payload.emergency_contact_json, ensure_ascii=False)
    if payload.address is not None:
        updates.append("address = :address")
        params["address"] = payload.address.strip()
    if payload.biometric_enroll_id is not None:
        updates.append("biometric_enroll_id = :bio_id")
        params["bio_id"] = payload.biometric_enroll_id.strip() or None
    if payload.rfid_card_uid is not None:
        updates.append("rfid_card_uid = :rfid_uid")
        params["rfid_uid"] = payload.rfid_card_uid.strip() or None

    updated = (
        await db.execute(
            text(
                f"""
                UPDATE students
                SET {', '.join(updates)}
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, photo_url, nationality, blood_group,
                          biometric_enroll_id, rfid_card_uid,
                          emergency_contact_json, address, updated_at
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return dict(updated)


@sis_router.post("/api/v1/sis/students/{student_id}/photo")
async def upload_student_personal_photo(
    student_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Uploads student personal photo (PNG/JPG/WebP <= 2 MB) confined to `/media/{slug}/students/{id}/photo.*`."""
    student = await _load_student_and_enforce_campus(db, student_id=student_id, current_user=current_user)
    raw_bytes = await file.read()
    try:
        photo_url, saved_path, cleaned_old = store_entity_photo(
            media_root=MEDIA_ROOT,
            tenant_slug=tenant.slug,
            entity_kind="students",
            entity_id=str(student_id),
            raw_bytes=raw_bytes,
            content_type=file.content_type or "",
            old_photo_url=student.get("photo_url"),
            media_base_url=MEDIA_BASE_URL,
        )
        if not saved_path.resolve().is_relative_to(MEDIA_ROOT.resolve()):
            raise ValueError("Student photo escaped MEDIA_ROOT boundary.")
    except ValueError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "exceeds maximum" in str(exc).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    await db.execute(
        text("UPDATE students SET photo_url = :url, updated_at = NOW() WHERE id = CAST(:sid AS uuid)"),
        {"url": photo_url, "sid": str(student_id)},
    )
    await db.commit()
    return {
        "student_id": str(student_id),
        "photo_url": photo_url,
        "previous_photo_cleaned": cleaned_old,
    }


@sis_router.get("/api/v1/sis/students/{student_id}/documents")
async def list_student_official_documents(
    student_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Lists official student dossier documents with expiry alert flags and completeness score."""
    student = await _load_student_and_enforce_campus(db, student_id=student_id, current_user=current_user)
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, student_id::text AS student_id, campus_id::text AS campus_id,
                       document_type, title_en, title_ar, file_url, file_mime_type,
                       file_size_bytes, sha256_hash, verification_status, rejection_reason,
                       issued_at, expires_at, verified_by::text AS verified_by,
                       verified_at, created_at
                FROM student_documents
                WHERE student_id = CAST(:sid AS uuid)
                ORDER BY created_at DESC
                """
            ),
            {"sid": str(student_id)},
        )
    ).mappings().all()
    items = [{**dict(r), "expiry_flag": compute_expiry_flag(r["expires_at"])} for r in rows]
    return {
        "student_id": str(student_id),
        "items": items,
        "dossier_completeness": calculate_dossier_completeness(
            "students", items, has_photo=bool(student.get("photo_url"))
        ),
    }


@sis_router.post("/api/v1/sis/students/{student_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_student_official_document(
    student_id: UUID,
    document_type: str = Form(...),
    title_en: str = Form(...),
    title_ar: str = Form(...),
    issued_at: date | None = Form(default=None),
    expires_at: date | None = Form(default=None),
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Uploads an official student record strictly under `/media/{slug}/students/{id}/files/`."""
    student = await _load_student_and_enforce_campus(db, student_id=student_id, current_user=current_user)
    raw_bytes = await file.read()
    try:
        file_url, saved_path, sha256_hex, size_bytes, mime = store_entity_dossier_file(
            media_root=MEDIA_ROOT,
            tenant_slug=tenant.slug,
            entity_kind="students",
            entity_id=str(student_id),
            document_type=document_type,
            raw_bytes=raw_bytes,
            content_type=file.content_type or "",
            media_base_url=MEDIA_BASE_URL,
        )
        if not saved_path.resolve().is_relative_to(MEDIA_ROOT.resolve()):
            raise ValueError("Student dossier file escaped MEDIA_ROOT boundary.")
    except ValueError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "exceeds maximum" in str(exc).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO student_documents (
                    student_id, campus_id, document_type, title_en, title_ar,
                    file_url, file_mime_type, file_size_bytes, sha256_hash,
                    verification_status, issued_at, expires_at, uploaded_by
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:cid AS uuid), :doc_type, :title_en, :title_ar,
                    :file_url, :mime, :size_bytes, :sha256,
                    'PENDING', :issued_at, :expires_at, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, student_id::text AS student_id, document_type,
                          title_en, title_ar, file_url, file_mime_type, file_size_bytes,
                          sha256_hash, verification_status, issued_at, expires_at, created_at
                """
            ),
            {
                "sid": str(student_id),
                "cid": student.get("campus_id"),
                "doc_type": document_type.strip().upper(),
                "title_en": title_en.strip(),
                "title_ar": title_ar.strip(),
                "file_url": file_url,
                "mime": mime,
                "size_bytes": size_bytes,
                "sha256": sha256_hex,
                "issued_at": issued_at,
                "expires_at": expires_at,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "expiry_flag": compute_expiry_flag(row["expires_at"])}


@sis_router.patch("/api/v1/sis/students/{student_id}/documents/{document_id}/verify")
async def verify_student_official_document(
    student_id: UUID,
    document_id: UUID,
    payload: StudentDocumentVerifyPayload,
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Transitions a student official document (`PENDING` -> `VERIFIED` / `REJECTED`) with audit trail."""
    await _load_student_and_enforce_campus(db, student_id=student_id, current_user=current_user)
    doc = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, verification_status
                FROM student_documents
                WHERE id = CAST(:did AS uuid) AND student_id = CAST(:sid AS uuid)
                FOR UPDATE
                """
            ),
            {"did": str(document_id), "sid": str(student_id)},
        )
    ).mappings().first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student document not found.")

    try:
        next_status = validate_document_verification_transition(
            doc["verification_status"],
            payload.verification_status,
            rejection_reason=payload.rejection_reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    updated = (
        await db.execute(
            text(
                """
                UPDATE student_documents
                SET verification_status = :next_status,
                    rejection_reason = :reason,
                    verified_by = CAST(:uid AS uuid),
                    verified_at = NOW(),
                    updated_at = NOW()
                WHERE id = CAST(:did AS uuid)
                RETURNING id::text AS id, student_id::text AS student_id, document_type,
                          verification_status, rejection_reason,
                          verified_by::text AS verified_by, verified_at, expires_at
                """
            ),
            {
                "next_status": next_status,
                "reason": payload.rejection_reason.strip() if payload.rejection_reason else None,
                "uid": current_user.user_id,
                "did": str(document_id),
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(updated), "expiry_flag": compute_expiry_flag(updated["expires_at"])}


@sis_router.get("/api/v1/sis/students/{student_id}/id-card-pdf", response_class=HTMLResponse)
async def render_student_id_card_pdf(
    student_id: UUID,
    locale: str = Query(default="ar", pattern="^(ar|en)$"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> HTMLResponse:
    """Returns a printable bilingual RTL/LTR Student ID Card & Cumulative Dossier ready for WeasyPrint."""
    student = await _load_student_and_enforce_campus(db, student_id=student_id, current_user=current_user)
    docs = (
        await db.execute(
            text(
                """
                SELECT title_en, title_ar, verification_status, expires_at
                FROM student_documents
                WHERE student_id = CAST(:sid AS uuid)
                ORDER BY created_at DESC
                """
            ),
            {"sid": str(student_id)},
        )
    ).mappings().all()

    student_payload = {
        **student,
        "grade_label": student.get("program_name_ar") if locale == "ar" else student.get("program_name_en"),
        "campus_label": student.get("campus_name_ar") if locale == "ar" else student.get("campus_name_en"),
        "documents": [dict(d) for d in docs],
    }
    rendered = render_student_id_card_and_dossier_html(
        student_payload,
        tenant_slug=tenant.slug,
        school_name_ar=tenant.branding_config.get("brand_name_ar", tenant.slug),
        school_name_en=tenant.branding_config.get("brand_name_en", tenant.slug),
        locale=locale,
    )
    return HTMLResponse(content=rendered)


# ------------------------------------------------------------------
# Direct Student Create / Delete & Live Parent/Student/Teacher Portal API
# ------------------------------------------------------------------
class DirectStudentCreatePayload(BaseModel):
    campus_id: UUID | None = None
    full_name_en: str = Field(..., min_length=2, max_length=255)
    full_name_ar: str = Field(..., min_length=2, max_length=255)
    date_of_birth: date
    gender: Literal["MALE", "FEMALE"]
    national_id: str | None = Field(default=None, max_length=60)
    blood_group: str | None = Field(default=None, max_length=10)
    program_grade_id: UUID | None = None
    section_id: UUID | None = None


@sis_router.post("/api/v1/sis/students", status_code=status.HTTP_201_CREATED)
async def create_student_direct(
    payload: DirectStudentCreatePayload,
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Creates a student record directly in PostgreSQL and optional active enrollment."""
    campus_id = str(payload.campus_id) if payload.campus_id else None
    if not campus_id:
        row_c = (await db.execute(text("SELECT id::text FROM campuses WHERE is_active = TRUE ORDER BY code LIMIT 1"))).first()
        if not row_c:
            raise HTTPException(status_code=400, detail="No active campus found.")
        campus_id = str(row_c[0])
    assert_campus_access(current_user, campus_id)

    admission_no = f"STU-{date.today().year}-{secrets.token_hex(3).upper()}"
    qr_badge = f"QR-{secrets.token_hex(6).upper()}"
    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO students (
                    admission_no, full_name_en, full_name_ar, date_of_birth, gender,
                    national_id, blood_group, qr_badge_token, status
                )
                VALUES (
                    :adm, :fen, :far, :dob, :gender, :nid, :bg, :qr, 'ACTIVE'
                )
                RETURNING id::text AS id, admission_no, full_name_en, full_name_ar,
                          date_of_birth, gender, status, created_at
                """
            ),
            {
                "adm": admission_no,
                "fen": payload.full_name_en.strip(),
                "far": payload.full_name_ar.strip(),
                "dob": payload.date_of_birth,
                "gender": payload.gender,
                "nid": payload.national_id.strip() if payload.national_id else None,
                "bg": payload.blood_group.strip() if payload.blood_group else None,
                "qr": qr_badge,
            },
        )
    ).mappings().one()

    if payload.program_grade_id and payload.section_id:
        yr = (await db.execute(text("SELECT id::text FROM academic_years WHERE is_current = TRUE LIMIT 1"))).scalar_one_or_none()
        if yr:
            await db.execute(
                text(
                    """
                    INSERT INTO student_enrollments (
                        student_id, campus_id, academic_year_id, program_grade_id, section_id, enrollment_status
                    )
                    VALUES (
                        CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:yid AS uuid),
                        CAST(:pgid AS uuid), CAST(:secid AS uuid), 'ACTIVE'
                    )
                    """
                ),
                {
                    "sid": inserted["id"],
                    "cid": campus_id,
                    "yid": yr,
                    "pgid": str(payload.program_grade_id),
                    "secid": str(payload.section_id),
                },
            )
    await db.commit()
    res = dict(inserted)
    if hasattr(res.get("date_of_birth"), "isoformat"):
        res["date_of_birth"] = res["date_of_birth"].isoformat()
    if hasattr(res.get("created_at"), "isoformat"):
        res["created_at"] = res["created_at"].isoformat()
    return res


@sis_router.delete("/api/v1/sis/students/{student_id}")
async def archive_or_delete_student(
    student_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    await _load_student_and_enforce_campus(db, student_id=student_id, current_user=current_user)
    await db.execute(
        text("UPDATE students SET status = 'WITHDRAWN', updated_at = NOW() WHERE id = CAST(:sid AS uuid)"),
        {"sid": str(student_id)},
    )
    from app.modules.facilities_security.facilities_security_router import (
        revoke_active_passes_for_subject,
    )
    await revoke_active_passes_for_subject(db, student_id=student_id, reason="WITHDRAWN")
    await db.commit()
    return {"status": "withdrawn", "student_id": str(student_id)}


class DirectStudentPatchPayload(BaseModel):
    full_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    date_of_birth: date | None = None
    gender: Literal["MALE", "FEMALE"] | None = None
    national_id: str | None = Field(default=None, max_length=60)
    blood_group: str | None = Field(default=None, max_length=10)
    address: str | None = Field(default=None, max_length=500)
    biometric_enroll_id: str | None = Field(default=None, max_length=64)
    rfid_card_uid: str | None = Field(default=None, max_length=64)
    status: Literal["ACTIVE", "GRADUATED", "TRANSFERRED", "WITHDRAWN", "SUSPENDED"] | None = None


@sis_router.patch("/api/v1/sis/students/{student_id}")
async def update_student_direct(
    student_id: UUID,
    payload: DirectStudentPatchPayload,
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    await _load_student_and_enforce_campus(db, student_id=student_id, current_user=current_user)
    data = payload.model_dump(exclude_none=True)
    for k in ("biometric_enroll_id", "rfid_card_uid"):
        if k in data and isinstance(data[k], str):
            data[k] = data[k].strip() or None
    if not data:
        raise HTTPException(status_code=400, detail="No student fields supplied.")
    sets = [f"{k} = :{k}" for k in data] + ["updated_at = NOW()"]
    row = (
        await db.execute(
            text(
                f"""
                UPDATE students SET {', '.join(sets)}
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, admission_no, full_name_en, full_name_ar,
                          date_of_birth::text AS date_of_birth, gender, national_id, blood_group,
                          biometric_enroll_id, rfid_card_uid, status
                """
            ),
            {**data, "sid": str(student_id)},
        )
    ).mappings().one()
    if data.get("status") in {"WITHDRAWN", "GRADUATED", "TRANSFERRED", "SUSPENDED"}:
        from app.modules.facilities_security.facilities_security_router import (
            revoke_active_passes_for_subject,
        )
        await revoke_active_passes_for_subject(db, student_id=student_id, reason=str(data["status"]))
    await db.commit()
    return dict(row)


class AdmissionPatchPayload(BaseModel):
    student_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    student_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    date_of_birth: date | None = None
    gender: Literal["MALE", "FEMALE"] | None = None
    status: str | None = None


@sis_router.patch("/api/v1/sis/admissions/{application_id}")
async def update_admission_application(
    application_id: UUID,
    payload: AdmissionPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("sis.admissions.review")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data] + ["updated_at = NOW()"]
    row = (
        await db.execute(
            text(
                f"""
                UPDATE admission_applications SET {', '.join(sets)}
                WHERE id = CAST(:aid AS uuid)
                RETURNING id::text AS id, application_no, student_name_en, student_name_ar, status
                """
            ),
            {**data, "aid": str(application_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Admission application not found.")
    await db.commit()
    return dict(row)


@sis_router.delete("/api/v1/sis/admissions/{application_id}")
async def delete_admission_application(
    application_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("sis.admissions.review")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM admission_applications WHERE id = CAST(:aid AS uuid) RETURNING id::text"),
        {"aid": str(application_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Admission application not found.")
    await db.commit()
    return {"status": "deleted", "application_id": str(application_id)}


@sis_router.get("/api/v1/portal/me/overview")
async def get_portal_overview(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Role-scoped live overview for Family/Student/Teacher Portal (zero mock data)."""
    roles = set(current_user.roles or [])
    is_parent = "PARENT" in roles
    is_student = "STUDENT" in roles
    is_staff = bool(roles - {"PARENT", "STUDENT"})

    student_rows: list[dict[str, Any]] = []
    if is_parent:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT DISTINCT s.id::text AS id, s.admission_no, se.campus_id::text AS campus_id,
                           s.full_name_en, s.full_name_ar,
                           s.date_of_birth, s.gender, s.status, s.photo_url,
                           c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                           se.program_grade_id::text AS program_grade_id,
                           pg.code AS grade_code,
                           pg.name_en AS grade_en, pg.name_ar AS grade_ar,
                           sec.name_en AS section_name, sec.id::text AS section_id
                    FROM students s
                    JOIN student_guardians sg ON sg.student_id = s.id
                    JOIN guardians g ON g.id = sg.guardian_id
                    LEFT JOIN student_enrollments se ON se.student_id = s.id AND se.enrollment_status IN ('ENROLLED', 'PROMOTED')
                    LEFT JOIN campuses c ON c.id = se.campus_id
                    LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                    LEFT JOIN sections sec ON sec.id = se.section_id
                    WHERE g.user_id = CAST(:uid AS uuid)
                    ORDER BY s.admission_no
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().all()
        student_rows = [dict(r) for r in rows]
    elif is_student:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id, s.admission_no, se.campus_id::text AS campus_id,
                           s.full_name_en, s.full_name_ar,
                           s.date_of_birth, s.gender, s.status, s.photo_url,
                           c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                           se.program_grade_id::text AS program_grade_id,
                           pg.code AS grade_code,
                           pg.name_en AS grade_en, pg.name_ar AS grade_ar,
                           sec.name_en AS section_name, sec.id::text AS section_id
                    FROM students s
                    LEFT JOIN student_enrollments se ON se.student_id = s.id AND se.enrollment_status IN ('ENROLLED', 'PROMOTED')
                    LEFT JOIN campuses c ON c.id = se.campus_id
                    LEFT JOIN programs_or_grades pg ON pg.id = se.program_grade_id
                    LEFT JOIN sections sec ON sec.id = se.section_id
                    WHERE s.user_id = CAST(:uid AS uuid)
                    LIMIT 1
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().all()
        student_rows = [dict(r) for r in rows]

    cur_term = (
        await db.execute(
            text("SELECT id::text AS id, name_en, name_ar FROM academic_terms ORDER BY start_date DESC LIMIT 1")
        )
    ).mappings().first()

    children: list[dict[str, Any]] = []
    for st in student_rows:
        sid = st["id"]
        att_rows = (
            await db.execute(
                text(
                    """
                    SELECT attendance_date::text AS date, status, COALESCE(check_in_method, '') AS note
                    FROM student_attendance
                    WHERE student_id = CAST(:sid AS uuid)
                    ORDER BY attendance_date DESC
                    LIMIT 15
                    """
                ),
                {"sid": sid},
            )
        ).mappings().all()
        present_cnt = sum(1 for a in att_rows if a["status"] in {"PRESENT", "LATE"})
        att_rate = round((present_cnt / len(att_rows)) * 100.0, 1) if att_rows else 100.0

        grade_rows = (
            await db.execute(
                text(
                    """
                    SELECT e.title_en AS exam_en, e.title_ar AS exam_ar,
                           er.marks_obtained, e.max_marks, er.grade_letter
                    FROM exam_results er
                    JOIN exams e ON e.id = er.exam_id
                    WHERE er.student_id = CAST(:sid AS uuid)
                    ORDER BY er.updated_at DESC
                    LIMIT 15
                    """
                ),
                {"sid": sid},
            )
        ).mappings().all()
        pct_vals = [
            (float(g["marks_obtained"]) / float(g["max_marks"])) * 100.0
            for g in grade_rows
            if g.get("marks_obtained") is not None and g.get("max_marks") and float(g["max_marks"]) > 0
        ]
        gpa_pct = round(sum(pct_vals) / len(pct_vals), 1) if pct_vals else None

        inv_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, invoice_no, status,
                           net_amount::float AS total_amount,
                           paid_amount::float AS paid_amount,
                           currency_code, due_date::text AS due_date
                    FROM student_invoices
                    WHERE student_id = CAST(:sid AS uuid)
                    ORDER BY created_at DESC
                    LIMIT 20
                    """
                ),
                {"sid": sid},
            )
        ).mappings().all()

        wallet = (
            await db.execute(
                text(
                    """
                    SELECT balance_amount::float AS balance, daily_spend_cap::float AS daily_spend_limit, is_frozen
                    FROM student_wallets
                    WHERE student_id = CAST(:sid AS uuid)
                    LIMIT 1
                    """
                ),
                {"sid": sid},
            )
        ).mappings().first()

        health = (
            await db.execute(
                text(
                    """
                    SELECT blood_group AS blood_type, allergies_json AS allergies, chronic_conditions_en AS chronic_conditions
                    FROM student_health_profiles
                    WHERE student_id = CAST(:sid AS uuid)
                    LIMIT 1
                    """
                ),
                {"sid": sid},
            )
        ).mappings().first()

        timetable_rows: list[dict[str, Any]] = []
        if st.get("section_id"):
            t_rows = (
                await db.execute(
                    text(
                        """
                        SELECT ts.id::text AS id, ts.day_of_week,
                               ts.start_time::text AS start_time,
                               ts.end_time::text AS end_time,
                               ts.room_code,
                               COALESCE(ts.room_name, ts.room_code) AS room_name,
                               COALESCE(ts.slot_type, 'LESSON') AS slot_type,
                               sc.code AS subject_code,
                               sc.name_en AS subject_en, sc.name_ar AS subject_ar,
                               COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex,
                               u.full_name_en AS teacher_name_en,
                               u.full_name_ar AS teacher_name_ar,
                               sub_u.full_name_en AS substitute_teacher_name_en,
                               sub_u.full_name_ar AS substitute_teacher_name_ar
                        FROM timetable_slots ts
                        LEFT JOIN subjects_courses sc ON sc.id = ts.subject_id
                        LEFT JOIN users u ON u.id = ts.teacher_id
                        LEFT JOIN users sub_u ON sub_u.id = ts.substitute_teacher_id
                        WHERE ts.section_id = CAST(:sec_id AS uuid)
                        ORDER BY ts.day_of_week, ts.start_time
                        """
                    ),
                    {"sec_id": st["section_id"]},
                )
            ).mappings().all()
            timetable_rows = [
                {**dict(r), "period_number": idx + 1} for idx, r in enumerate(t_rows)
            ]

        # Assigned Textbooks, Syllabi & Curriculum Resources for Student/Parent Portal
        study_resources: list[dict[str, Any]] = []
        pg_id = st.get("program_grade_id")
        g_code = st.get("grade_code")
        if pg_id or g_code:
            cur_res_rows = (
                await db.execute(
                    text(
                        """
                        SELECT cr.id::text AS id, 'CURRICULUM' AS source_kind,
                               cr.resource_type, cr.title_en, cr.title_ar,
                               cr.original_filename, cr.mime_type, cr.size_bytes,
                               cr.page_count, cr.is_downloadable, cr.cover_image_url,
                               cr.external_url,
                               c.title_en AS curriculum_en, c.title_ar AS curriculum_ar,
                               sc.code AS subject_code,
                               sc.name_en AS subject_en, sc.name_ar AS subject_ar,
                               COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex
                        FROM curriculum_resources cr
                        JOIN curricula c ON c.id = cr.curriculum_id
                        LEFT JOIN subjects_courses sc ON sc.id = c.subject_id
                        WHERE cr.visibility IN ('STUDENT_PARENT', 'PUBLIC')
                          AND COALESCE(c.is_active, TRUE) = TRUE
                          AND (
                              (CAST(:pg_id AS uuid) IS NOT NULL AND c.program_grade_id = CAST(:pg_id AS uuid))
                              OR (CAST(:g_code AS text) IS NOT NULL AND UPPER(c.grade_code) = UPPER(CAST(:g_code AS text)))
                          )
                        ORDER BY cr.sort_order ASC, cr.created_at DESC
                        LIMIT 100
                        """
                    ),
                    {"pg_id": pg_id, "g_code": g_code},
                )
            ).mappings().all()
            for r in cur_res_rows:
                study_resources.append(
                    {
                        **dict(r),
                        "stream_url": f"/api/v1/curricula/resources/{r['id']}/stream" if not r.get("external_url") else None,
                    }
                )

            sub_res_rows = (
                await db.execute(
                    text(
                        """
                        SELECT sr.id::text AS id, 'SUBJECT' AS source_kind,
                               sr.resource_type, sr.title_en, sr.title_ar,
                               sr.original_filename, sr.mime_type, sr.size_bytes,
                               sr.page_count, sr.is_downloadable,
                               NULL::text AS cover_image_url, NULL::text AS external_url,
                               NULL::text AS curriculum_en, NULL::text AS curriculum_ar,
                               sc.code AS subject_code,
                               sc.name_en AS subject_en, sc.name_ar AS subject_ar,
                               COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex
                        FROM subject_resources sr
                        JOIN subjects_courses sc ON sc.id = sr.subject_id
                        WHERE sr.visibility = 'STUDENT_PARENT'
                          AND (
                              sc.program_grade_id IS NULL
                              OR (CAST(:pg_id AS uuid) IS NOT NULL AND sc.program_grade_id = CAST(:pg_id AS uuid))
                          )
                        ORDER BY sr.created_at DESC
                        LIMIT 100
                        """
                    ),
                    {"pg_id": pg_id},
                )
            ).mappings().all()
            for r in sub_res_rows:
                study_resources.append(
                    {
                        **dict(r),
                        "stream_url": f"/api/v1/academics/subjects/resources/{r['id']}/stream",
                    }
                )

        nursery_care_logs: list[dict[str, Any]] = []
        has_care_tbl = (
            await db.execute(text("SELECT to_regclass('public.nursery_daily_care_logs') IS NOT NULL"))
        ).scalar_one()
        if has_care_tbl:
            care_rows = (
                await db.execute(
                    text(
                        """
                        SELECT nc.id::text AS id, nc.log_date::text AS log_date,
                               nc.meals_json, nc.nap_start_time::text AS nap_start_time,
                               nc.nap_end_time::text AS nap_end_time, nc.nap_duration_minutes,
                               nc.nap_notes, nc.mood, nc.activities_text,
                               nc.pickup_authorized_person, nc.pickup_verified,
                               nc.pickup_verified_at, nc.caregiver_notes,
                               u.full_name_en AS logged_by_en, u.full_name_ar AS logged_by_ar,
                               nc.created_at
                        FROM nursery_daily_care_logs nc
                        LEFT JOIN users u ON u.id = nc.logged_by
                        WHERE nc.student_id = CAST(:sid AS uuid)
                        ORDER BY nc.log_date DESC, nc.created_at DESC
                        LIMIT 20
                        """
                    ),
                    {"sid": sid},
                )
            ).mappings().all()
            for cr in care_rows:
                item = dict(cr)
                if item.get("pickup_verified_at") is not None and hasattr(item["pickup_verified_at"], "isoformat"):
                    item["pickup_verified_at"] = item["pickup_verified_at"].isoformat()
                if item.get("created_at") is not None and hasattr(item["created_at"], "isoformat"):
                    item["created_at"] = item["created_at"].isoformat()
                nursery_care_logs.append(item)

        lecture_deprivation: list[dict[str, Any]] = []
        has_lec_tbl = (
            await db.execute(text("SELECT to_regclass('public.course_lecture_attendance_records') IS NOT NULL"))
        ).scalar_one()
        if has_lec_tbl:
            dep_rows = (
                await db.execute(
                    text(
                        """
                        SELECT
                            COALESCE(sc.code, lc.code, 'COURSE') AS course_code,
                            COALESCE(sc.name_ar, lc.title_ar, 'مقرر دراسي') AS course_name_ar,
                            COALESCE(sc.name_en, lc.title_en, 'Course') AS course_name_en,
                            COUNT(*)::int AS total_sessions,
                            SUM(CASE WHEN r.status = 'ABSENT' THEN 1 ELSE 0 END)::int AS absent_sessions,
                            SUM(CASE WHEN r.status = 'EXCUSED_MEDICAL' THEN 1 ELSE 0 END)::int AS excused_sessions,
                            MIN(cs.first_warning_pct)::float AS first_warning_pct,
                            MIN(cs.max_absence_deprivation_pct)::float AS max_absence_deprivation_pct
                        FROM course_lecture_attendance_records r
                        JOIN course_lecture_attendance_sessions cs ON cs.id = r.session_id
                        LEFT JOIN subjects_courses sc ON sc.id = cs.subject_course_id
                        LEFT JOIN lms_courses lc ON lc.id = cs.lms_course_id
                        WHERE r.student_id = CAST(:sid AS uuid)
                        GROUP BY cs.subject_course_id, cs.lms_course_id, sc.code, sc.name_ar, sc.name_en, lc.code, lc.title_ar, lc.title_en
                        ORDER BY (SUM(CASE WHEN r.status = 'ABSENT' THEN 1 ELSE 0 END)::float / GREATEST(COUNT(*), 1)) DESC
                        """
                    ),
                    {"sid": sid},
                )
            ).mappings().all()
            for dr in dep_rows:
                tot = int(dr["total_sessions"] or 0)
                ab = int(dr["absent_sessions"] or 0)
                pct = round((ab / tot) * 100.0, 2) if tot > 0 else 0.0
                w1 = float(dr["first_warning_pct"] or 15.0)
                dn_t = float(dr["max_absence_deprivation_pct"] or 25.0)
                dep_st = "DEPRIVED_DN" if pct >= dn_t else ("WARNING_15" if pct >= w1 else "GOOD_STANDING")
                lecture_deprivation.append(
                    {
                        "course_code": dr["course_code"],
                        "course_name_ar": dr["course_name_ar"],
                        "course_name_en": dr["course_name_en"],
                        "total_sessions": tot,
                        "absent_sessions": ab,
                        "excused_sessions": int(dr["excused_sessions"] or 0),
                        "absence_percent": pct,
                        "deprivation_status": dep_st,
                    }
                )

        # Phase P10-P15 Self-Service Student Data (Exam Seating, Campus Passes, Clearances, Library & Custody)
        p10_passes: list[dict[str, Any]] = []
        p11_exam_seating: list[dict[str, Any]] = []
        p12_clearances: list[dict[str, Any]] = []
        p13_library_loans: list[dict[str, Any]] = []
        p15_custody_items: list[dict[str, Any]] = []
        try:
            ss_bundle = await _load_student_p10_p15_bundle(db, sid)
            p10_passes = ss_bundle["campus_passes"]
            p11_exam_seating = ss_bundle["exam_seating"]
            p12_clearances = ss_bundle["clearance_requests"]
            p13_library_loans = ss_bundle["library_loans"]
            p15_custody_items = ss_bundle["lab_custody_items"]
        except Exception:
            pass

        # Phase P18 Official Ministry Record (strictly scoped to authenticated student / linked guardian)
        ministry_record: dict[str, Any] | None = None
        try:
            has_msr_tbl = (
                await db.execute(text("SELECT to_regclass('public.ministry_student_records') IS NOT NULL"))
            ).scalar_one()
            if has_msr_tbl:
                mr = (
                    await db.execute(
                        text(
                            """
                            SELECT oas_coordination_no, admission_channel,
                                   ministry_graduation_attestation_no, ministry_attested_at,
                                   grade9_or_12_candidate_seat_no, ministry_exam_grade_level,
                                   continuous_assessment_score::float AS continuous_assessment_score,
                                   ministry_final_exam_score::float AS ministry_final_exam_score,
                                   secondary_or_basic_seat_no, secondary_stream,
                                   secondary_percentage::float AS secondary_percentage
                            FROM ministry_student_records
                            WHERE student_id = CAST(:sid AS uuid)
                            LIMIT 1
                            """
                        ),
                        {"sid": sid},
                    )
                ).mappings().first()
                if mr:
                    ministry_record = dict(mr)
                    if ministry_record.get("ministry_attested_at") is not None and hasattr(
                        ministry_record["ministry_attested_at"], "isoformat"
                    ):
                        ministry_record["ministry_attested_at"] = ministry_record["ministry_attested_at"].isoformat()
        except Exception:
            pass

        children.append(
            {
                "id": sid,
                "admission_no": st["admission_no"],
                "campus_id": st["campus_id"],
                "section_id": st.get("section_id"),
                "program_grade_id": pg_id,
                "grade_code": g_code,
                "name_en": st["full_name_en"],
                "name_ar": st["full_name_ar"],
                "grade_en": st.get("grade_en") or "",
                "grade_ar": st.get("grade_ar") or "",
                "section_name": st.get("section_name") or "",
                "campus_name_en": st.get("campus_name_en") or "",
                "campus_name_ar": st.get("campus_name_ar") or "",
                "current_term_id": cur_term["id"] if cur_term else None,
                "attendance_rate": att_rate,
                "gpa_pct": gpa_pct,
                "recent_attendance": [dict(a) for a in att_rows],
                "lecture_deprivation": lecture_deprivation,
                "grades": [
                    {
                        "exam_en": g["exam_en"],
                        "exam_ar": g["exam_ar"],
                        "marks_obtained": float(g["marks_obtained"]) if g["marks_obtained"] is not None else None,
                        "max_marks": float(g["max_marks"]) if g["max_marks"] is not None else None,
                        "grade_letter": g["grade_letter"],
                    }
                    for g in grade_rows
                ],
                "invoices": [dict(i) for i in inv_rows],
                "wallet": dict(wallet) if wallet else None,
                "health": dict(health) if health else None,
                "timetable": timetable_rows,
                "study_resources": study_resources,
                "nursery_care_logs": nursery_care_logs,
                "campus_passes": p10_passes,
                "exam_seating": p11_exam_seating,
                "clearance_requests": p12_clearances,
                "library_loans": p13_library_loans,
                "lab_custody_items": p15_custody_items,
                "ministry_record": ministry_record,
            }
        )

    teacher_profile = None
    if is_staff:
        staff = (
            await db.execute(
                text(
                    """
                    SELECT sp.id::text AS id, sp.employee_code AS employee_no,
                           u.full_name_en, u.full_name_ar,
                           sp.designation_en AS job_title_en, sp.designation_ar AS job_title_ar,
                           sp.contract_type AS department_en, sp.contract_type AS department_ar,
                           sp.basic_salary::float AS basic_salary
                    FROM staff_profiles sp
                    JOIN users u ON u.id = sp.user_id
                    WHERE sp.user_id = CAST(:uid AS uuid)
                    LIMIT 1
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().first()
        if staff:
            slips = (
                await db.execute(
                    text(
                        """
                        SELECT pi.id::text AS id, pr.period_month AS month_year, pr.status AS run_status,
                               (pi.basic_salary + pi.allowances_total + pi.overtime_amount)::float AS gross_salary,
                               pi.deductions_total::float AS deductions,
                               pi.net_salary::float AS net_salary
                        FROM payroll_items pi
                        JOIN payroll_runs pr ON pr.id = pi.payroll_run_id
                        WHERE pi.staff_id = CAST(:stid AS uuid)
                        ORDER BY pr.period_month DESC
                        LIMIT 12
                        """
                    ),
                    {"stid": staff["id"]},
                )
            ).mappings().all()
            payout = (
                await db.execute(
                    text(
                        """
                        SELECT payout_method AS payout_type, bank_name, account_holder_name,
                               masked_destination AS iban_or_account, wallet_provider, currency_code
                        FROM staff_payout_methods
                        WHERE staff_id = CAST(:stid AS uuid)
                        ORDER BY updated_at DESC
                        LIMIT 1
                        """
                    ),
                    {"stid": staff["id"]},
                )
            ).mappings().first()
            teacher_tt_rows = (
                await db.execute(
                    text(
                        """
                        SELECT ts.id::text AS id, ts.day_of_week,
                               ts.start_time::text AS start_time,
                               ts.end_time::text AS end_time,
                               ts.room_code,
                               COALESCE(ts.room_name, ts.room_code) AS room_name,
                               COALESCE(ts.slot_type, 'LESSON') AS slot_type,
                               sc.code AS subject_code,
                               sc.name_en AS subject_en, sc.name_ar AS subject_ar,
                               COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex,
                               sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                               (ts.substitute_teacher_id = CAST(:uid AS uuid)) AS is_substitute
                        FROM timetable_slots ts
                        LEFT JOIN subjects_courses sc ON sc.id = ts.subject_id
                        LEFT JOIN sections sec ON sec.id = ts.section_id
                        WHERE ts.teacher_id = CAST(:uid AS uuid)
                           OR ts.substitute_teacher_id = CAST(:uid AS uuid)
                        ORDER BY ts.day_of_week, ts.start_time
                        """
                    ),
                    {"uid": current_user.user_id},
                )
            ).mappings().all()

            teacher_res_rows = (
                await db.execute(
                    text(
                        """
                        SELECT cr.id::text AS id, 'CURRICULUM' AS source_kind,
                               cr.resource_type, cr.title_en, cr.title_ar,
                               cr.original_filename, cr.mime_type, cr.size_bytes,
                               cr.page_count, cr.is_downloadable, cr.cover_image_url,
                               cr.external_url,
                               sc.code AS subject_code,
                               sc.name_en AS subject_en, sc.name_ar AS subject_ar,
                               COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex
                        FROM curriculum_resources cr
                        JOIN curricula c ON c.id = cr.curriculum_id
                        LEFT JOIN subjects_courses sc ON sc.id = c.subject_id
                        WHERE cr.visibility <> 'ADMIN_ONLY'
                          AND COALESCE(c.is_active, TRUE) = TRUE
                        ORDER BY cr.created_at DESC
                        LIMIT 60
                        """
                    )
                )
            ).mappings().all()

            teacher_profile = {
                **dict(staff),
                "currency_code": tenant.currency_code,
                "payslips": [dict(s) for s in slips],
                "payout_method": dict(payout) if payout else None,
                "timetable": [dict(r) for r in teacher_tt_rows],
                "study_resources": [
                    {
                        **dict(r),
                        "stream_url": f"/api/v1/curricula/resources/{r['id']}/stream" if not r.get("external_url") else None,
                    }
                    for r in teacher_res_rows
                ],
            }

    gateways = (
        await db.execute(
            text(
                """
                SELECT provider, adapter_type, display_name_en, display_name_ar,
                       is_sandbox, supported_currencies
                FROM tenant_payment_gateways
                WHERE is_enabled = TRUE
                ORDER BY provider
                """
            )
        )
    ).mappings().all()

    courses = (
        await db.execute(
            text(
                """
                SELECT c.id::text AS id, c.code, c.title_en, c.title_ar,
                       c.description_en, c.description_ar, c.cover_image_url,
                       CASE WHEN c.is_published THEN 'PUBLISHED' ELSE 'DRAFT' END AS status,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       COALESCE(sc.color_hex, '#4F46E5') AS subject_color_hex,
                       u.full_name_en AS teacher_name_en, u.full_name_ar AS teacher_name_ar,
                       (SELECT COUNT(*) FROM lms_lessons l WHERE l.course_id = c.id AND l.is_published = TRUE) AS lesson_count
                FROM lms_courses c
                LEFT JOIN programs_or_grades pg ON pg.id = c.program_grade_id
                LEFT JOIN subjects_courses sc ON sc.id = c.subject_id
                LEFT JOIN users u ON u.id = c.teacher_id
                WHERE c.is_published = TRUE
                ORDER BY c.created_at DESC
                LIMIT 30
                """
            )
        )
    ).mappings().all()
    live_sessions = (
        await db.execute(
            text(
                """
                SELECT ls.id::text AS id, ls.course_id::text AS course_id,
                       ls.title_en, ls.title_ar, ls.provider, ls.room_code,
                       ls.meeting_url, COALESCE(ls.join_url, ls.meeting_url) AS join_url,
                       ls.scheduled_start::text AS scheduled_start,
                       ls.scheduled_end::text AS scheduled_end,
                       ls.started_at::text AS started_at,
                       ls.status, ls.recording_video_id::text AS recording_video_id,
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
                WHERE ls.status IN ('LIVE', 'SCHEDULED', 'ENDED')
                ORDER BY CASE WHEN ls.status = 'LIVE' THEN 0 WHEN ls.status = 'SCHEDULED' THEN 1 ELSE 2 END,
                         ls.scheduled_start DESC
                LIMIT 20
                """
            )
        )
    ).mappings().all()

    return {
        "tenant_slug": tenant.slug,
        "currency_code": tenant.currency_code,
        "user": {
            "user_id": current_user.user_id,
            "email": current_user.email,
            "full_name_en": current_user.full_name_en,
            "full_name_ar": current_user.full_name_ar,
            "roles": current_user.roles,
        },
        "children": children,
        "teacher_profile": teacher_profile,
        "payment_gateways": [dict(g) for g in gateways],
        "courses": [dict(c) for c in courses],
        "live_sessions": [dict(s) for s in live_sessions],
    }


# ------------------------------------------------------------------
# Phase B: Transactional Bulk Student & Admissions Operations
# ------------------------------------------------------------------
class BulkAssignSectionRequest(BaseModel):
    student_ids: list[UUID] = Field(..., min_length=1, max_length=500)
    program_grade_id: UUID
    section_id: UUID
    academic_year_id: UUID | None = None
    auto_assign_roll: bool = True


class BulkPromoteStudentsRequest(BaseModel):
    student_ids: list[UUID] = Field(..., min_length=1, max_length=500)
    target_academic_year_id: UUID
    target_program_grade_id: UUID
    target_section_id: UUID | None = None
    mark_previous_promoted: bool = True


class BulkAdmissionsDecisionRequest(BaseModel):
    application_ids: list[UUID] = Field(..., min_length=1, max_length=200)
    decision: Literal["APPROVE", "APPROVE_ENROLL", "ENROLL", "ACCEPT", "REJECT"]
    section_id: UUID | None = None
    rejection_reason: str | None = Field(default=None, max_length=500)
    auto_advance_to_accepted: bool = True


@sis_router.post("/api/v1/sis/students/bulk-assign-section")
async def bulk_assign_students_section(
    payload: BulkAssignSectionRequest,
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Atomically assigns or transfers selected students into a target Grade & Section."""
    sec_row = (
        await db.execute(
            text(
                """
                SELECT sec.id::text AS id, sec.name_en, sec.name_ar, sec.capacity,
                       COALESCE(sec.gender_scope, 'MIXED') AS gender_scope,
                       sec.program_grade_id::text AS program_grade_id,
                       sec.academic_year_id::text AS academic_year_id,
                       pg.campus_id::text AS campus_id
                FROM sections sec
                JOIN programs_or_grades pg ON pg.id = sec.program_grade_id
                WHERE sec.id = CAST(:sid AS uuid)
                FOR UPDATE OF sec
                """
            ),
            {"sid": str(payload.section_id)},
        )
    ).mappings().first()
    if not sec_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target section not found.")
    if sec_row["program_grade_id"] != str(payload.program_grade_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target section does not belong to the specified program/grade.",
        )
    if payload.academic_year_id and sec_row["academic_year_id"] != str(payload.academic_year_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target section does not belong to the specified academic year.",
        )

    target_campus_id = sec_row["campus_id"]
    target_year_id = sec_row["academic_year_id"]
    assert_campus_access(current_user, target_campus_id)

    unique_ids = list(dict.fromkeys(str(sid) for sid in payload.student_ids))
    stu_rows = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.admission_no, s.full_name_en, s.full_name_ar,
                       s.gender, s.status,
                       se.campus_id::text AS current_campus_id,
                       se.section_id::text AS current_section_id
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT campus_id, section_id
                    FROM student_enrollments
                    WHERE student_id = s.id
                    ORDER BY enrolled_at DESC
                    LIMIT 1
                ) se ON TRUE
                WHERE s.id = ANY(CAST(:sids AS uuid[]))
                FOR UPDATE OF s
                """
            ),
            {"sids": unique_ids},
        )
    ).mappings().all()
    if len(stu_rows) != len(unique_ids):
        found = {r["id"] for r in stu_rows}
        missing = [x for x in unique_ids if x not in found]
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Some students were not found: {', '.join(missing[:5])}",
        )

    for st in stu_rows:
        if st["current_campus_id"]:
            assert_campus_access(current_user, st["current_campus_id"])
        validate_section_gender_compatibility(st["gender"], sec_row["gender_scope"])

    # Count students already in this section for this year vs net additions
    already_in_sec = int(
        (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM student_enrollments
                    WHERE section_id = CAST(:sec_id AS uuid)
                      AND academic_year_id = CAST(:yid AS uuid)
                      AND enrollment_status = 'ENROLLED'
                      AND NOT (student_id = ANY(CAST(:sids AS uuid[])))
                    """
                ),
                {"sec_id": sec_row["id"], "yid": target_year_id, "sids": unique_ids},
            )
        ).scalar_one()
        or 0
    )
    if already_in_sec + len(stu_rows) > int(sec_row["capacity"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Section capacity exceeded: {already_in_sec} existing + {len(stu_rows)} selected "
                f"> capacity {sec_row['capacity']}."
            ),
        )

    next_roll = already_in_sec
    updated_items: list[dict[str, Any]] = []
    for st in stu_rows:
        next_roll += 1
        roll_no = f"{next_roll:02d}" if payload.auto_assign_roll else None
        enr = (
            await db.execute(
                text(
                    """
                    INSERT INTO student_enrollments (
                        student_id, campus_id, academic_year_id, program_grade_id,
                        section_id, roll_number, enrollment_status
                    )
                    VALUES (
                        CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:yid AS uuid),
                        CAST(:pgid AS uuid), CAST(:sec_id AS uuid), :roll, 'ENROLLED'
                    )
                    ON CONFLICT (student_id, academic_year_id)
                    DO UPDATE SET
                        campus_id = EXCLUDED.campus_id,
                        program_grade_id = EXCLUDED.program_grade_id,
                        section_id = EXCLUDED.section_id,
                        roll_number = COALESCE(EXCLUDED.roll_number, student_enrollments.roll_number),
                        enrollment_status = 'ENROLLED'
                    RETURNING id::text AS enrollment_id, roll_number, enrollment_status
                    """
                ),
                {
                    "sid": st["id"],
                    "cid": target_campus_id,
                    "yid": target_year_id,
                    "pgid": str(payload.program_grade_id),
                    "sec_id": sec_row["id"],
                    "roll": roll_no,
                },
            )
        ).mappings().one()
        updated_items.append(
            {
                "student_id": st["id"],
                "admission_no": st["admission_no"],
                "enrollment_id": enr["enrollment_id"],
                "roll_number": enr["roll_number"],
                "enrollment_status": enr["enrollment_status"],
            }
        )

    await db.commit()
    return {
        "updated_count": len(updated_items),
        "target_campus_id": target_campus_id,
        "target_academic_year_id": target_year_id,
        "target_program_grade_id": str(payload.program_grade_id),
        "target_section_id": sec_row["id"],
        "items": updated_items,
    }


@sis_router.post("/api/v1/sis/students/bulk-promote")
async def bulk_promote_students(
    payload: BulkPromoteStudentsRequest,
    current_user: AuthenticatedUser = Depends(require_permission("sis.students.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Atomically promotes selected students to a target Academic Year, Grade, and optional Section."""
    ay_row = (
        await db.execute(
            text("SELECT id::text AS id, code FROM academic_years WHERE id = CAST(:yid AS uuid)"),
            {"yid": str(payload.target_academic_year_id)},
        )
    ).mappings().first()
    if not ay_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target academic year not found.")

    pg_row = (
        await db.execute(
            text("SELECT id::text AS id, campus_id::text AS campus_id, name_en FROM programs_or_grades WHERE id = CAST(:pgid AS uuid)"),
            {"pgid": str(payload.target_program_grade_id)},
        )
    ).mappings().first()
    if not pg_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target program/grade not found.")

    target_campus_id = pg_row["campus_id"]
    assert_campus_access(current_user, target_campus_id)

    sec_row = None
    if payload.target_section_id is not None:
        sec_row = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, capacity, COALESCE(gender_scope, 'MIXED') AS gender_scope,
                           program_grade_id::text AS program_grade_id,
                           academic_year_id::text AS academic_year_id
                    FROM sections
                    WHERE id = CAST(:sid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"sid": str(payload.target_section_id)},
            )
        ).mappings().first()
        if not sec_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target section not found.")
        if (
            sec_row["program_grade_id"] != str(payload.target_program_grade_id)
            or sec_row["academic_year_id"] != str(payload.target_academic_year_id)
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target section does not match the target academic year and grade.",
            )

    unique_ids = list(dict.fromkeys(str(sid) for sid in payload.student_ids))
    stu_rows = (
        await db.execute(
            text(
                """
                SELECT s.id::text AS id, s.admission_no, s.gender, s.status,
                       se.campus_id::text AS current_campus_id
                FROM students s
                LEFT JOIN LATERAL (
                    SELECT campus_id FROM student_enrollments
                    WHERE student_id = s.id ORDER BY enrolled_at DESC LIMIT 1
                ) se ON TRUE
                WHERE s.id = ANY(CAST(:sids AS uuid[]))
                FOR UPDATE OF s
                """
            ),
            {"sids": unique_ids},
        )
    ).mappings().all()
    if len(stu_rows) != len(unique_ids):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more selected students were not found.")

    for st in stu_rows:
        if st["current_campus_id"]:
            assert_campus_access(current_user, st["current_campus_id"])
        if sec_row is not None:
            validate_section_gender_compatibility(st["gender"], sec_row["gender_scope"])

    base_roll = 0
    if sec_row is not None:
        base_roll = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM student_enrollments
                        WHERE section_id = CAST(:sec_id AS uuid)
                          AND academic_year_id = CAST(:yid AS uuid)
                          AND enrollment_status = 'ENROLLED'
                          AND NOT (student_id = ANY(CAST(:sids AS uuid[])))
                        """
                    ),
                    {"sec_id": sec_row["id"], "yid": ay_row["id"], "sids": unique_ids},
                )
            ).scalar_one()
            or 0
        )
        if base_roll + len(stu_rows) > int(sec_row["capacity"]):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Target section capacity exceeded ({base_roll} + {len(stu_rows)} > {sec_row['capacity']}).",
            )

    promoted_items: list[dict[str, Any]] = []
    for idx, st in enumerate(stu_rows, start=1):
        if payload.mark_previous_promoted:
            await db.execute(
                text(
                    """
                    UPDATE student_enrollments
                    SET enrollment_status = 'PROMOTED'
                    WHERE student_id = CAST(:sid AS uuid)
                      AND academic_year_id <> CAST(:yid AS uuid)
                      AND enrollment_status = 'ENROLLED'
                    """
                ),
                {"sid": st["id"], "yid": ay_row["id"]},
            )
        roll_no = f"{base_roll + idx:02d}" if sec_row is not None else None
        enr = (
            await db.execute(
                text(
                    """
                    INSERT INTO student_enrollments (
                        student_id, campus_id, academic_year_id, program_grade_id,
                        section_id, roll_number, enrollment_status
                    )
                    VALUES (
                        CAST(:sid AS uuid), CAST(:cid AS uuid), CAST(:yid AS uuid),
                        CAST(:pgid AS uuid), CAST(:sec_id AS uuid), :roll, 'ENROLLED'
                    )
                    ON CONFLICT (student_id, academic_year_id)
                    DO UPDATE SET
                        campus_id = EXCLUDED.campus_id,
                        program_grade_id = EXCLUDED.program_grade_id,
                        section_id = EXCLUDED.section_id,
                        roll_number = COALESCE(EXCLUDED.roll_number, student_enrollments.roll_number),
                        enrollment_status = 'ENROLLED'
                    RETURNING id::text AS enrollment_id, roll_number, enrollment_status
                    """
                ),
                {
                    "sid": st["id"],
                    "cid": target_campus_id,
                    "yid": ay_row["id"],
                    "pgid": pg_row["id"],
                    "sec_id": sec_row["id"] if sec_row else None,
                    "roll": roll_no,
                },
            )
        ).mappings().one()
        promoted_items.append(
            {
                "student_id": st["id"],
                "admission_no": st["admission_no"],
                "enrollment_id": enr["enrollment_id"],
                "roll_number": enr["roll_number"],
                "enrollment_status": enr["enrollment_status"],
            }
        )

    await db.commit()
    return {
        "promoted_count": len(promoted_items),
        "target_academic_year_id": ay_row["id"],
        "target_academic_year_code": ay_row["code"],
        "target_program_grade_id": pg_row["id"],
        "target_section_id": sec_row["id"] if sec_row else None,
        "items": promoted_items,
    }


@sis_router.post("/api/v1/sis/admissions/bulk-decision")
async def bulk_decide_admissions(
    payload: BulkAdmissionsDecisionRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("sis.admissions.approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Bulk approve/enroll, accept, or reject selected admission applications with campus ABAC & state checks."""
    unique_ids = list(dict.fromkeys(payload.application_ids))

    # First verify campus ABAC across all referenced applications (never silently bypass ABAC)
    app_campuses = (
        await db.execute(
            text(
                "SELECT id::text AS id, campus_id::text AS campus_id FROM admission_applications WHERE id = ANY(CAST(:aids AS uuid[]))"
            ),
            {"aids": [str(a) for a in unique_ids]},
        )
    ).mappings().all()
    for ac in app_campuses:
        assert_campus_access(current_user, ac["campus_id"])

    results: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0

    for app_id in unique_ids:
        try:
            async with db.begin_nested():
                app_row = (
                    await db.execute(
                        text(
                            "SELECT id::text AS id, application_no, campus_id::text AS campus_id, status, public_zoning_code FROM admission_applications WHERE id = CAST(:aid AS uuid) FOR UPDATE"
                        ),
                        {"aid": str(app_id)},
                    )
                ).mappings().first()
                if not app_row:
                    raise HTTPException(status_code=404, detail="Admission application not found.")
                assert_campus_access(current_user, app_row["campus_id"])

                if payload.decision == "REJECT":
                    validate_admission_transition(
                        app_row["status"],
                        "REJECTED",
                        institution_sector=tenant.institution_sector,
                    )
                    await db.execute(
                        text(
                            """
                            UPDATE admission_applications
                            SET status = 'REJECTED',
                                reviewed_by = CAST(:uid AS uuid),
                                updated_at = NOW()
                            WHERE id = CAST(:aid AS uuid)
                            """
                        ),
                        {"uid": current_user.user_id, "aid": app_row["id"]},
                    )
                    results.append(
                        {
                            "application_id": app_row["id"],
                            "application_no": app_row["application_no"],
                            "status": "REJECTED",
                            "ok": True,
                            "error": None,
                        }
                    )
                elif payload.decision == "ACCEPT":
                    if app_row["status"] != "ACCEPTED":
                        if payload.auto_advance_to_accepted and app_row["status"] in {"INQUIRY", "APPLIED", "DOC_REVIEW", "EXAM"}:
                            validate_admission_sector_rules(
                                tenant.institution_sector,
                                public_zoning_code=app_row["public_zoning_code"],
                                require_zoning_now=False,
                            )
                        else:
                            validate_admission_transition(
                                app_row["status"],
                                "ACCEPTED",
                                institution_sector=tenant.institution_sector,
                            )
                        await db.execute(
                            text(
                                """
                                UPDATE admission_applications
                                SET status = 'ACCEPTED',
                                    reviewed_by = CAST(:uid AS uuid),
                                    updated_at = NOW()
                                WHERE id = CAST(:aid AS uuid)
                                """
                            ),
                            {"uid": current_user.user_id, "aid": app_row["id"]},
                        )
                    results.append(
                        {
                            "application_id": app_row["id"],
                            "application_no": app_row["application_no"],
                            "status": "ACCEPTED",
                            "ok": True,
                            "error": None,
                        }
                    )
                else:  # APPROVE | APPROVE_ENROLL | ENROLL
                    if app_row["status"] in {"INQUIRY", "APPLIED", "DOC_REVIEW", "EXAM"} and payload.auto_advance_to_accepted:
                        await db.execute(
                            text(
                                """
                                UPDATE admission_applications
                                SET status = 'ACCEPTED',
                                    reviewed_by = CAST(:uid AS uuid),
                                    updated_at = NOW()
                                WHERE id = CAST(:aid AS uuid)
                                """
                            ),
                            {"uid": current_user.user_id, "aid": app_row["id"]},
                        )
                    enrolled = await approve_and_enroll_application(
                        application_id=app_id,
                        payload=ApplicationApprovePayload(section_id=payload.section_id),
                        tenant=tenant,
                        current_user=current_user,
                        db=db,
                    )
                    results.append(
                        {
                            "application_id": app_row["id"],
                            "application_no": app_row["application_no"],
                            "status": "ENROLLED",
                            "student_id": enrolled["student_id"],
                            "admission_no": enrolled["admission_no"],
                            "ok": True,
                            "error": None,
                        }
                    )
                succeeded += 1
        except HTTPException as exc:
            failed += 1
            results.append(
                {
                    "application_id": str(app_id),
                    "application_no": None,
                    "status": "FAILED",
                    "ok": False,
                    "error": str(exc.detail),
                }
            )
        except Exception as exc:
            failed += 1
            results.append(
                {
                    "application_id": str(app_id),
                    "application_no": None,
                    "status": "FAILED",
                    "ok": False,
                    "error": str(exc),
                }
            )

    await db.commit()
    return {
        "decision": payload.decision,
        "total_requested": len(unique_ids),
        "succeeded_count": succeeded,
        "failed_count": failed,
        "results": results,
    }


# ------------------------------------------------------------------
# P16: Live Tenant KPI Overview & Multi-Role Portal Self-Service RBAC
# ------------------------------------------------------------------
async def _enforce_portal_student_scope(
    db: AsyncSession,
    *,
    student_id: UUID,
    current_user: AuthenticatedUser,
) -> dict[str, Any]:
    """Enforces strict RBAC ownership: students see ONLY themselves, parents ONLY linked children."""
    sid_str = str(student_id)
    stu = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, user_id::text AS user_id, admission_no,
                       full_name_ar, full_name_en, status
                FROM students
                WHERE id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": sid_str},
        )
    ).mappings().first()
    if not stu:
        raise HTTPException(status_code=404, detail="Student not found.")

    roles = set(current_user.roles or [])
    admin_staff_roles = {
        "SUPER_ADMIN",
        "SCHOOL_ADMIN",
        "PRINCIPAL",
        "ADMIN",
        "OWNER",
        "PLATFORM_SUPER_ADMIN",
        "REGISTRAR",
        "ACADEMIC_COORDINATOR",
        "ACCOUNTANT",
        "SECURITY_OFFICER",
    }
    if roles & admin_staff_roles:
        return dict(stu)

    if stu["user_id"] and str(stu["user_id"]) == str(current_user.user_id):
        return dict(stu)

    if "PARENT" in roles:
        linked = (
            await db.execute(
                text(
                    """
                    SELECT 1
                    FROM student_guardians sg
                    JOIN guardians g ON g.id = sg.guardian_id
                    WHERE sg.student_id = CAST(:sid AS uuid)
                      AND g.user_id = CAST(:uid AS uuid)
                    LIMIT 1
                    """
                ),
                {"sid": sid_str, "uid": current_user.user_id},
            )
        ).first()
        if linked:
            return dict(stu)

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "FORBIDDEN_STUDENT_SCOPE",
            "message_ar": "غير مصرح بالوصول إلى سجلات طالب آخر.",
            "message_en": "Forbidden: You may only access your own student records.",
        },
    )


async def _load_student_p10_p15_bundle(db: AsyncSession, student_id: str) -> dict[str, Any]:
    """Loads live P10 passes, P11 master timetable & exam seating, P12 clearances, P13 library, and P15 custody."""
    from app.modules.documents.pdf_engine import format_room_display

    campus_passes: list[dict[str, Any]] = []
    if (await db.execute(text("SELECT to_regclass('public.security_access_passes') IS NOT NULL"))).scalar_one():
        rows = (
            await db.execute(
                text(
                    """
                    SELECT p.id::text AS id, p.pass_code, p.subject_type, p.status,
                           p.seat_number, p.valid_from, p.valid_until,
                           r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en
                    FROM security_access_passes p
                    LEFT JOIN facility_rooms r ON r.id = p.assigned_room_id
                    WHERE p.student_id = CAST(:sid AS uuid)
                    ORDER BY (p.status = 'ACTIVE') DESC, p.created_at DESC
                    LIMIT 10
                    """
                ),
                {"sid": student_id},
            )
        ).mappings().all()
        for r in rows:
            campus_passes.append(
                {
                    "id": r["id"],
                    "pass_code": r["pass_code"],
                    "subject_type": r["subject_type"],
                    "status": r["status"],
                    "seat_number": r["seat_number"],
                    "room_display_ar": format_room_display(r["room_code"], r["room_name_ar"]) if r["room_code"] else None,
                    "room_display_en": format_room_display(r["room_code"], r["room_name_en"]) if r["room_code"] else None,
                    "valid_until": r["valid_until"].isoformat() if r["valid_until"] else None,
                    "badge_pdf_url": f"/api/v1/portal/me/students/{student_id}/pass/{r['id']}.pdf",
                }
            )

    exam_seating: list[dict[str, Any]] = []
    if (await db.execute(text("SELECT to_regclass('public.exam_seat_assignments') IS NOT NULL"))).scalar_one():
        rows = (
            await db.execute(
                text(
                    """
                    SELECT sa.id::text AS seat_id, sa.seat_number, sa.eligibility_flag,
                           e.id::text AS exam_session_id, e.course_code, e.section_code,
                           e.exam_title_ar, e.exam_title_en, e.exam_date::text AS exam_date,
                           e.start_time::text AS start_time, e.end_time::text AS end_time,
                           e.status AS session_status,
                           r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                           b.name_ar AS building_name_ar, b.name_en AS building_name_en
                    FROM exam_seat_assignments sa
                    JOIN exam_timetable_sessions e ON e.id = sa.exam_session_id
                    JOIN facility_rooms r ON r.id = sa.room_id
                    LEFT JOIN facility_buildings b ON b.id = r.building_id
                    WHERE sa.student_id = CAST(:sid AS uuid)
                      AND e.status <> 'CANCELLED'
                    ORDER BY e.exam_date ASC, e.start_time ASC
                    LIMIT 25
                    """
                ),
                {"sid": student_id},
            )
        ).mappings().all()
        for r in rows:
            exam_seating.append(
                {
                    "seat_id": r["seat_id"],
                    "exam_session_id": r["exam_session_id"],
                    "course_code": r["course_code"],
                    "section_code": r["section_code"],
                    "exam_title_ar": r["exam_title_ar"],
                    "exam_title_en": r["exam_title_en"],
                    "exam_date": r["exam_date"],
                    "start_time": (r["start_time"] or "")[:5],
                    "end_time": (r["end_time"] or "")[:5],
                    "seat_number": r["seat_number"],
                    "eligibility_flag": r["eligibility_flag"],
                    "room_display_ar": format_room_display(r["room_code"], r["room_name_ar"], r["building_name_ar"]),
                    "room_display_en": format_room_display(r["room_code"], r["room_name_en"], r["building_name_en"]),
                    "permit_pdf_url": f"/api/v1/portal/me/students/{student_id}/exam-permit/{r['exam_session_id']}.pdf",
                }
            )

    clearance_requests: list[dict[str, Any]] = []
    if (await db.execute(text("SELECT to_regclass('public.student_clearance_requests') IS NOT NULL"))).scalar_one():
        reqs = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, request_number, clearance_type, status,
                           finance_snapshot_due::float AS finance_snapshot_due,
                           created_at, completed_at
                    FROM student_clearance_requests
                    WHERE student_id = CAST(:sid AS uuid)
                    ORDER BY created_at DESC
                    LIMIT 10
                    """
                ),
                {"sid": student_id},
            )
        ).mappings().all()
        for rq in reqs:
            sgs = (
                await db.execute(
                    text(
                        """
                        SELECT sg.station_code, sg.decision, sg.hold_amount::float AS hold_amount,
                               sg.auto_detected_hold_detail,
                               st.name_ar AS station_name_ar, st.name_en AS station_name_en
                        FROM student_clearance_signoffs sg
                        JOIN clearance_workflow_stations st ON st.id = sg.station_id
                        WHERE sg.clearance_request_id = CAST(:rid AS uuid)
                        ORDER BY st.sort_order ASC, sg.station_code ASC
                        """
                    ),
                    {"rid": rq["id"]},
                )
            ).mappings().all()
            clearance_requests.append(
                {
                    "id": rq["id"],
                    "request_number": rq["request_number"],
                    "clearance_type": rq["clearance_type"],
                    "status": rq["status"],
                    "finance_snapshot_due": rq["finance_snapshot_due"],
                    "created_at": rq["created_at"].isoformat() if rq["created_at"] else None,
                    "completed_at": rq["completed_at"].isoformat() if rq["completed_at"] else None,
                    "signoffs": [dict(s) for s in sgs],
                }
            )

    library_loans: list[dict[str, Any]] = []
    if (await db.execute(text("SELECT to_regclass('public.library_circulation_loans') IS NOT NULL"))).scalar_one():
        lrows = (
            await db.execute(
                text(
                    """
                    SELECT l.id::text AS id, b.barcode, b.title_ar, b.title_en,
                           l.status, l.checked_out_at, l.due_at, l.returned_at,
                           l.fine_amount::float AS fine_amount, l.fine_paid
                    FROM library_circulation_loans l
                    JOIN library_barcodes b ON b.id = l.barcode_id
                    WHERE l.student_id = CAST(:sid AS uuid)
                    ORDER BY (l.status IN ('CHECKED_OUT', 'OVERDUE', 'LOST')) DESC, l.checked_out_at DESC
                    LIMIT 20
                    """
                ),
                {"sid": student_id},
            )
        ).mappings().all()
        for lr in lrows:
            library_loans.append(
                {
                    "id": lr["id"],
                    "barcode": lr["barcode"],
                    "title_ar": lr["title_ar"],
                    "title_en": lr["title_en"],
                    "status": lr["status"],
                    "due_at": lr["due_at"].isoformat() if lr["due_at"] else None,
                    "returned_at": lr["returned_at"].isoformat() if lr["returned_at"] else None,
                    "fine_amount": lr["fine_amount"],
                    "fine_paid": bool(lr["fine_paid"]),
                }
            )

    lab_custody_items: list[dict[str, Any]] = []
    if (await db.execute(text("SELECT to_regclass('public.asset_custody_assignments') IS NOT NULL"))).scalar_one():
        crows = (
            await db.execute(
                text(
                    """
                    SELECT ac.id::text AS id, a.asset_tag, a.name_ar, a.name_en, a.category,
                           ac.status, ac.assigned_at, ac.due_back_at::date::text AS expected_return_date,
                           ac.damage_fee_due::float AS damage_fee_due, ac.damage_fee_paid
                    FROM asset_custody_assignments ac
                    JOIN facility_fixed_assets a ON a.id = ac.asset_id
                    WHERE ac.student_id = CAST(:sid AS uuid)
                    ORDER BY (ac.status IN ('ACTIVE', 'DAMAGED_UNSETTLED')) DESC, ac.assigned_at DESC
                    LIMIT 20
                    """
                ),
                {"sid": student_id},
            )
        ).mappings().all()
        for cr in crows:
            lab_custody_items.append(
                {
                    "id": cr["id"],
                    "asset_tag": cr["asset_tag"],
                    "name_ar": cr["name_ar"],
                    "name_en": cr["name_en"],
                    "category": cr["category"],
                    "status": cr["status"],
                    "expected_return_date": cr["expected_return_date"],
                    "damage_fee_due": cr["damage_fee_due"],
                    "damage_fee_paid": bool(cr["damage_fee_paid"]),
                }
            )

    return {
        "campus_passes": campus_passes,
        "exam_seating": exam_seating,
        "clearance_requests": clearance_requests,
        "library_loans": library_loans,
        "lab_custody_items": lab_custody_items,
    }


@sis_router.get("/api/v1/sis/dashboard/kpi-overview")
async def get_tenant_dashboard_kpi_overview(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Live real-DB KPI counters for SchoolAdminDashboard (zero hardcoded placeholder numbers)."""
    async def _has(tbl: str) -> bool:
        import re as _re
        if not _re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tbl):
            return False
        return bool(
            (
                await db.execute(
                    text("SELECT to_regclass(:fq_tbl) IS NOT NULL"),
                    {"fq_tbl": f"public.{tbl}"},
                )
            ).scalar_one()
        )

    active_students = 0
    if await _has("students"):
        active_students = int(
            (await db.execute(text("SELECT COUNT(*)::int FROM students WHERE status = 'ACTIVE'"))).scalar_one() or 0
        )

    pending_admissions = 0
    if await _has("admission_applications"):
        pending_admissions = int(
            (
                await db.execute(
                    text("SELECT COUNT(*)::int FROM admission_applications WHERE status IN ('APPLIED', 'UNDER_REVIEW')")
                )
            ).scalar_one()
            or 0
        )

    active_staff_contracts = 0
    if await _has("hr_staff_contracts"):
        active_staff_contracts = int(
            (await db.execute(text("SELECT COUNT(*)::int FROM hr_staff_contracts WHERE status = 'ACTIVE'"))).scalar_one()
            or 0
        )
    if active_staff_contracts == 0 and await _has("staff_profiles"):
        active_staff_contracts = int(
            (await db.execute(text("SELECT COUNT(*)::int FROM staff_profiles WHERE COALESCE(is_active, TRUE) = TRUE"))).scalar_one()
            or 0
        )

    pending_clearances = 0
    if await _has("student_clearance_requests"):
        pending_clearances = int(
            (
                await db.execute(
                    text(
                        "SELECT COUNT(*)::int FROM student_clearance_requests WHERE status IN ('IN_PROGRESS', 'PENDING_STATIONS', 'ON_HOLD')"
                    )
                )
            ).scalar_one()
            or 0
        )

    open_maintenance_tickets = 0
    if await _has("room_maintenance_tickets"):
        open_maintenance_tickets = int(
            (
                await db.execute(
                    text("SELECT COUNT(*)::int FROM room_maintenance_tickets WHERE status IN ('OPEN', 'IN_PROGRESS')")
                )
            ).scalar_one()
            or 0
        )

    low_stock_store_items = 0
    if await _has("campus_store_items"):
        low_stock_store_items = int(
            (
                await db.execute(
                    text(
                        "SELECT COUNT(*)::int FROM campus_store_items WHERE is_active = TRUE AND stock_on_hand <= reorder_threshold"
                    )
                )
            ).scalar_one()
            or 0
        )

    active_campus_passes = 0
    if await _has("security_access_passes"):
        active_campus_passes = int(
            (
                await db.execute(
                    text("SELECT COUNT(*)::int FROM security_access_passes WHERE status = 'ACTIVE'")
                )
            ).scalar_one()
            or 0
        )

    total_invoiced = 0.0
    total_collected = 0.0
    collection_rate_pct = 0.0
    if await _has("student_invoices"):
        fin_row = (
            await db.execute(
                text(
                    """
                    SELECT
                        COALESCE(SUM(net_amount), 0)::float AS invoiced,
                        COALESCE(SUM(paid_amount), 0)::float AS collected
                    FROM student_invoices
                    WHERE status NOT IN ('VOIDED', 'CANCELLED', 'DRAFT')
                    """
                )
            )
        ).mappings().one()
        total_invoiced = round(float(fin_row["invoiced"] or 0.0), 2)
        total_collected = round(float(fin_row["collected"] or 0.0), 2)
        collection_rate_pct = (
            round((total_collected / total_invoiced) * 100.0, 1) if total_invoiced > 0 else 0.0
        )

    return {
        "tenant_slug": tenant.slug,
        "institution_type": tenant.institution_type,
        "currency_code": tenant.currency_code,
        "active_students": active_students,
        "pending_admissions": pending_admissions,
        "active_staff_contracts": active_staff_contracts,
        "pending_clearances": pending_clearances,
        "open_maintenance_tickets": open_maintenance_tickets,
        "low_stock_store_items": low_stock_store_items,
        "active_campus_passes": active_campus_passes,
        "total_invoiced": total_invoiced,
        "total_collected": total_collected,
        "collection_rate_pct": collection_rate_pct,
    }


@sis_router.get("/api/v1/portal/me/students/{student_id}/self-service")
async def get_student_self_service_summary(
    student_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Student/Parent RBAC-scoped live timetable, exam seating, passes, clearance & custody obligations."""
    stu = await _enforce_portal_student_scope(db, student_id=student_id, current_user=current_user)
    bundle = await _load_student_p10_p15_bundle(db, stu["id"])
    return {
        "student": stu,
        "tenant_slug": tenant.slug,
        **bundle,
    }


@sis_router.get("/api/v1/portal/me/students/{student_id}/exam-permit/{session_id}.pdf")
async def download_self_service_exam_permit_pdf(
    student_id: UUID,
    session_id: UUID,
    locale: str = Query(default="ar", pattern="^(ar|en)$"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Student/Parent RBAC-scoped QR Exam Entry Permit PDF download."""
    await _enforce_portal_student_scope(db, student_id=student_id, current_user=current_user)
    from app.modules.timetabling_exams.timetabling_exams_router import (
        download_student_exam_permit_pdf,
    )
    return await download_student_exam_permit_pdf(
        session_id=session_id,
        student_id=student_id,
        locale=locale,
        tenant=tenant,
        db=db,
        user=current_user,
    )


@sis_router.get("/api/v1/portal/me/students/{student_id}/pass/{pass_id}.pdf")
async def download_self_service_campus_pass_pdf(
    student_id: UUID,
    pass_id: UUID,
    request: Request,
    locale: str = Query(default="ar", pattern="^(ar|en)$"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Student/Parent RBAC-scoped Smart Campus Pass PDF download."""
    await _enforce_portal_student_scope(db, student_id=student_id, current_user=current_user)
    owner = (
        await db.execute(
            text(
                "SELECT student_id::text FROM security_access_passes WHERE id = CAST(:pid AS uuid) LIMIT 1"
            ),
            {"pid": str(pass_id)},
        )
    ).scalar_one_or_none()
    if not owner or str(owner) != str(student_id):
        raise HTTPException(status_code=403, detail="Pass does not belong to this student.")
    from app.modules.facilities_security.facilities_security_router import (
        download_access_pass_badge_pdf,
    )
    return await download_access_pass_badge_pdf(
        pass_id=pass_id,
        request=request,
        locale=locale,
        tenant=tenant,
        db=db,
        user=current_user,
    )


@sis_router.get("/api/v1/portal/me/faculty/self-service")
async def get_faculty_self_service_overview(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Teacher/Lecturer self-service: live P11 schedule, P14 workload/quorum & payslips, P15 rooms & tickets."""
    roles = set(current_user.roles or [])
    if roles <= {"STUDENT", "PARENT"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Faculty/Staff role required for teaching self-service.",
        )

    from app.modules.documents.pdf_engine import format_room_display

    p11_schedule: list[dict[str, Any]] = []
    if (await db.execute(text("SELECT to_regclass('public.timetable_schedule_slots') IS NOT NULL"))).scalar_one():
        srows = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id, s.term_label, s.course_code, s.course_name_ar, s.course_name_en,
                           s.section_code, s.day_of_week, s.start_time::text AS start_time,
                           s.end_time::text AS end_time, s.slot_type AS delivery_mode,
                           r.id::text AS room_id, r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                           b.name_ar AS building_name_ar, b.name_en AS building_name_en
                    FROM timetable_schedule_slots s
                    LEFT JOIN facility_rooms r ON r.id = s.room_id
                    LEFT JOIN facility_buildings b ON b.id = r.building_id
                    WHERE s.instructor_user_id = CAST(:uid AS uuid)
                      AND COALESCE(s.status, 'ACTIVE') <> 'CANCELLED'
                    ORDER BY s.day_of_week ASC, s.start_time ASC
                    LIMIT 60
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().all()
        for r in srows:
            p11_schedule.append(
                {
                    "id": r["id"],
                    "term_label": r["term_label"],
                    "course_code": r["course_code"],
                    "course_name_ar": r["course_name_ar"],
                    "course_name_en": r["course_name_en"],
                    "section_code": r["section_code"],
                    "day_of_week": r["day_of_week"],
                    "start_time": (r["start_time"] or "")[:5],
                    "end_time": (r["end_time"] or "")[:5],
                    "delivery_mode": r["delivery_mode"],
                    "room_id": r["room_id"],
                    "room_display_ar": format_room_display(r["room_code"], r["room_name_ar"], r["building_name_ar"]),
                    "room_display_en": format_room_display(r["room_code"], r["room_name_en"], r["building_name_en"]),
                }
            )

    workload_summary: dict[str, Any] | None = None
    p14_payslips: list[dict[str, Any]] = []
    if (await db.execute(text("SELECT to_regclass('public.hr_staff_contracts') IS NOT NULL"))).scalar_one():
        c = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, contract_number, contract_type, employment_category,
                           academic_rank, weekly_quorum_hours::float AS weekly_quorum_hours,
                           base_monthly_salary::float AS base_monthly_salary,
                           overload_hourly_rate::float AS overload_hourly_rate, status
                    FROM hr_staff_contracts
                    WHERE user_id = CAST(:uid AS uuid) AND status = 'ACTIVE'
                    ORDER BY created_at DESC
                    LIMIT 1
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().first()
        if c:
            scheduled_hrs = 0.0
            for sl in p11_schedule:
                try:
                    sh, sm = map(int, sl["start_time"].split(":"))
                    eh, em = map(int, sl["end_time"].split(":"))
                    scheduled_hrs += max(((eh * 60 + em) - (sh * 60 + sm)) / 60.0, 0.0)
                except Exception:
                    pass
            quorum = float(c["weekly_quorum_hours"] or 0.0)
            overload_hrs = round(max(scheduled_hrs - quorum, 0.0), 2)
            workload_summary = {
                **dict(c),
                "scheduled_weekly_hours": round(scheduled_hrs, 2),
                "overload_weekly_hours": overload_hrs,
            }

    if (await db.execute(text("SELECT to_regclass('public.hr_payslip_items') IS NOT NULL"))).scalar_one():
        ps_rows = (
            await db.execute(
                text(
                    """
                    SELECT pi.id::text AS id, pi.payslip_serial, r.period_month, r.currency_code,
                           r.status AS run_status, pi.gross_pay::float AS gross_pay,
                           pi.total_deductions::float AS total_deductions, pi.net_pay::float AS net_pay,
                           pi.scheduled_weekly_hours::float AS scheduled_weekly_hours,
                           pi.payable_overload_or_hourly_hours::float AS payable_overload_or_hourly_hours
                    FROM hr_payslip_items pi
                    JOIN hr_payroll_runs r ON r.id = pi.payroll_run_id
                    WHERE pi.user_id = CAST(:uid AS uuid)
                    ORDER BY r.period_month DESC, pi.created_at DESC
                    LIMIT 12
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().all()
        for p in ps_rows:
            p14_payslips.append(
                {
                    **dict(p),
                    "pdf_url": f"/api/v1/portal/me/faculty/payslips/{p['id']}.pdf",
                }
            )

    rooms: list[dict[str, Any]] = []
    if (await db.execute(text("SELECT to_regclass('public.facility_rooms') IS NOT NULL"))).scalar_one():
        rrows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, room_code, name_ar, name_en, room_type
                    FROM facility_rooms
                    ORDER BY room_code ASC
                    LIMIT 100
                    """
                )
            )
        ).mappings().all()
        rooms = [dict(r) for r in rrows]

    my_tickets: list[dict[str, Any]] = []
    if (await db.execute(text("SELECT to_regclass('public.room_maintenance_tickets') IS NOT NULL"))).scalar_one():
        trows = (
            await db.execute(
                text(
                    """
                    SELECT t.id::text AS id, t.ticket_number, t.issue_category, t.priority,
                           t.status, t.description, t.created_at,
                           r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en
                    FROM room_maintenance_tickets t
                    LEFT JOIN facility_rooms r ON r.id = t.room_id
                    WHERE t.reported_by_user_id = CAST(:uid AS uuid)
                    ORDER BY t.created_at DESC
                    LIMIT 15
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).mappings().all()
        for t in trows:
            my_tickets.append(
                {
                    "id": t["id"],
                    "ticket_number": t["ticket_number"],
                    "issue_category": t["issue_category"],
                    "priority": t["priority"],
                    "status": t["status"],
                    "description": t["description"],
                    "room_code": t["room_code"],
                    "room_name_ar": t["room_name_ar"],
                    "room_name_en": t["room_name_en"],
                    "created_at": t["created_at"].isoformat() if t["created_at"] else None,
                }
            )

    return {
        "tenant_slug": tenant.slug,
        "currency_code": tenant.currency_code,
        "teaching_schedule": p11_schedule,
        "workload_summary": workload_summary,
        "payslips": p14_payslips,
        "rooms": rooms,
        "reported_tickets": my_tickets,
    }


@sis_router.get("/api/v1/portal/me/faculty/payslips/{payslip_id}.pdf")
async def download_self_service_faculty_payslip_pdf(
    payslip_id: UUID,
    request: Request,
    locale: Literal["ar", "en"] | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Strictly user-scoped P14 payslip PDF download (faculty/staff can only download their own)."""
    owner_uid = (
        await db.execute(
            text("SELECT user_id::text FROM hr_payslip_items WHERE id = CAST(:pid AS uuid) LIMIT 1"),
            {"pid": str(payslip_id)},
        )
    ).scalar_one_or_none()
    if not owner_uid:
        raise HTTPException(status_code=404, detail="Payslip not found.")
    roles = set(current_user.roles or [])
    is_hr_admin = bool(roles & {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL", "ADMIN", "OWNER", "HR_MANAGER", "ACCOUNTANT"})
    if str(owner_uid) != str(current_user.user_id) and not is_hr_admin:
        raise HTTPException(status_code=403, detail="Forbidden: You can only download your own payslip.")
    from app.modules.academic_hr_payroll.academic_hr_payroll_router import (
        download_individual_payslip_pdf,
    )
    return await download_individual_payslip_pdf(
        payslip_id=payslip_id,
        request=request,
        locale=locale,
        tenant=tenant,
        current_user=current_user,
        db=db,
    )


class FacultyMaintenanceTicketPayload(BaseModel):
    room_id: UUID
    issue_category: Literal[
        "PROJECTOR", "AC_HVAC", "LAB_INSTRUMENT", "ELECTRICAL", "FURNITURE", "PLUMBING", "IT_NETWORK"
    ] = "PROJECTOR"
    priority: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL_SAFETY"] = "MEDIUM"
    title: str | None = Field(default=None, max_length=200)
    description: str = Field(min_length=4, max_length=1000)


@sis_router.post("/api/v1/portal/me/faculty/maintenance-tickets", status_code=status.HTTP_201_CREATED)
async def report_faculty_room_maintenance_ticket(
    payload: FacultyMaintenanceTicketPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Allows teachers/lecturers to submit a P15 classroom/lab maintenance ticket directly from the portal."""
    roles = set(current_user.roles or [])
    if roles <= {"STUDENT", "PARENT"}:
        raise HTTPException(status_code=403, detail="Staff or faculty role required.")
    from app.modules.assets_maintenance.assets_maintenance_router import (
        TicketManualCreateIn,
        create_manual_maintenance_ticket,
    )
    eff_title = (payload.title or payload.description[:120]).strip()
    if len(eff_title) < 3:
        eff_title = f"Room Maintenance ({payload.issue_category})"
    return await create_manual_maintenance_ticket(
        payload=TicketManualCreateIn(
            room_id=payload.room_id,
            issue_category=payload.issue_category,
            priority=payload.priority,
            title=eff_title,
            description=payload.description,
        ),
        db=db,
        _tenant=tenant,
        user=current_user,
    )



