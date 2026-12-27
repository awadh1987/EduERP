"""Stackable Credentials, Dynamic PDF & Zero-Auth Public Verification Router (Phase U3)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, get_current_user, has_permission
import app.core.tenancy as tenancy_mod
from app.core.tenancy import (
    TenantContext,
    decrypt_secret,
    get_tenant_db,
    get_tenant_sessionmaker,
    resolve_tenant,
)
from app.modules.credentials.service import (
    build_openbadge_v3_assertion,
    build_public_verify_base_url,
    enrich_credential_payload,
    hash_holder_email,
    issue_course_and_evaluate_stackable_programs,
    load_institution_identity,
    resolve_canonical_holder_info,
    sync_credential_to_control_registry,
)
from app.modules.documents.pdf_engine import render_verifiable_credential_pdf

credentials_router = APIRouter(prefix="/api/v1/credentials", tags=["Stackable Credentials"])
public_credentials_router = APIRouter(
    prefix="/api/v1/public/credentials", tags=["Public Credential Verification"]
)

ProgramTypeLiteral = Literal[
    "PROGRAM_CERTIFICATE", "MINI_MBA", "EXECUTIVE_MASTER", "PROFESSIONAL_DIPLOMA"
]


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class ProgramCourseLinkIn(BaseModel):
    lms_course_id: UUID
    sort_order: int = Field(default=1, ge=1, le=500)
    is_required: bool = True


class StackableProgramCreateIn(BaseModel):
    code: str = Field(..., min_length=2, max_length=40)
    program_type: ProgramTypeLiteral = "PROGRAM_CERTIFICATE"
    title_ar: str = Field(..., min_length=2, max_length=240)
    title_en: str = Field(..., min_length=2, max_length=240)
    description_ar: str | None = None
    description_en: str | None = None
    badge_color: str = Field(default="amber", min_length=2, max_length=24)
    estimated_total_hours: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    auto_issue_on_completion: bool = True
    include_confirmation_letter: bool = True
    is_active: bool = True
    courses: list[ProgramCourseLinkIn] = Field(default_factory=list)


class StackableProgramUpdateIn(BaseModel):
    program_type: ProgramTypeLiteral | None = None
    title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    title_en: str | None = Field(default=None, min_length=2, max_length=240)
    description_ar: str | None = None
    description_en: str | None = None
    badge_color: str | None = Field(default=None, min_length=2, max_length=24)
    estimated_total_hours: Decimal | None = Field(default=None, ge=Decimal("0"))
    auto_issue_on_completion: bool | None = None
    include_confirmation_letter: bool | None = None
    is_active: bool | None = None


class ProgramCoursesReplaceIn(BaseModel):
    courses: list[ProgramCourseLinkIn] = Field(default_factory=list)


class RevokeCredentialIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


# ------------------------------------------------------------------
# RBAC & Cross-Tenant Control Lookup Helpers
# ------------------------------------------------------------------
def _require_any_perm(*permission_codes: str):
    async def _guard(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        for perm in permission_codes:
            if has_permission(user.permissions, perm):
                return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required permission ({' or '.join(permission_codes)}).",
        )

    return _guard


async def _try_resolve_tenant_from_request(request: Request) -> TenantContext | None:
    """Resolves TenantContext if request targets a tenant subdomain/custom-domain, or None on root host."""
    try:
        return await resolve_tenant(request)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_400_BAD_REQUEST:
            return None
        raise


async def _load_tenant_context_by_slug(slug: str) -> TenantContext | None:
    async with tenancy_mod.ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, institution_type, institution_sector,
                           status, db_host, db_port, db_name, db_user, db_password_encrypted,
                           COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                           default_locale, currency_code, enabled_modules,
                           COALESCE(workspace_policy_json, '{}'::jsonb) AS workspace_policy_json,
                           COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                           COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                    FROM tenants
                    WHERE slug = :slug AND status = 'ACTIVE'
                    LIMIT 1
                    """
                ),
                {"slug": slug.strip().lower()},
            )
        ).mappings().first()
    if not row:
        return None
    plain_pwd = decrypt_secret(row["db_password_encrypted"])
    db_uri = (
        f"postgresql+asyncpg://{row['db_user']}:{plain_pwd}"
        f"@{row['db_host']}:{row['db_port']}/{row['db_name']}"
    )
    return TenantContext(
        tenant_id=row["id"],
        slug=row["slug"],
        custom_domain=row["custom_domain"],
        institution_type=row["institution_type"],
        institution_sector=row["institution_sector"],
        status=row["status"],
        db_uri=db_uri,
        db_ssl_mode=row["db_ssl_mode"],
        default_locale=row["default_locale"],
        currency_code=row["currency_code"],
        enabled_modules=row["enabled_modules"] or {},
        branding_config=row["branding_config"] or {},
        hide_platform_branding=bool(row["hide_platform_branding"]),
        workspace_policy_json=row["workspace_policy_json"] or {},
    )


async def _fetch_programs_with_courses(
    db: AsyncSession,
    *,
    include_inactive: bool = False,
) -> list[dict[str, Any]]:
    where_clause = "" if include_inactive else "WHERE p.is_active = TRUE"
    prog_rows = (
        await db.execute(
            text(
                f"""
                SELECT p.id::text AS id, p.code, p.program_type,
                       p.title_ar, p.title_en, p.description_ar, p.description_en,
                       p.badge_color,
                       p.estimated_total_hours::float AS estimated_total_hours,
                       p.auto_issue_on_completion, p.include_confirmation_letter,
                       p.is_active, p.created_at, p.updated_at,
                       (
                           SELECT COUNT(*)
                           FROM issued_verifiable_credentials ivc
                           WHERE ivc.program_id = p.id
                             AND ivc.credential_kind IN ('PROGRAM_CERT', 'MASTER_TRACK_CERT')
                             AND ivc.revoked_at IS NULL
                       ) AS issued_count
                FROM stackable_credential_programs p
                {where_clause}
                ORDER BY p.is_active DESC, p.created_at DESC
                """
            )
        )
    ).mappings().all()

    if not prog_rows:
        return []

    prog_ids = [r["id"] for r in prog_rows]
    c_rows = (
        await db.execute(
            text(
                """
                SELECT spc.id::text AS link_id,
                       spc.program_id::text AS program_id,
                       spc.lms_course_id::text AS lms_course_id,
                       spc.sort_order,
                       spc.is_required,
                       c.code AS course_code,
                       c.title_ar AS course_title_ar,
                       c.title_en AS course_title_en,
                       c.estimated_hours::float AS estimated_hours,
                       c.delivery_mode,
                       c.is_published
                FROM stackable_program_courses spc
                JOIN lms_courses c ON c.id = spc.lms_course_id
                WHERE spc.program_id = ANY(CAST(:pids AS uuid[]))
                ORDER BY spc.sort_order ASC, spc.created_at ASC
                """
            ),
            {"pids": prog_ids},
        )
    ).mappings().all()

    courses_by_prog: dict[str, list[dict[str, Any]]] = {}
    for cr in c_rows:
        courses_by_prog.setdefault(cr["program_id"], []).append(dict(cr))

    out: list[dict[str, Any]] = []
    for pr in prog_rows:
        item = dict(pr)
        attached = courses_by_prog.get(pr["id"], [])
        item["courses"] = attached
        item["required_course_count"] = sum(1 for c in attached if c["is_required"])
        out.append(item)
    return out


# ------------------------------------------------------------------
# 1. Learner Wallet, Progress & Retroactive Stack Reconciliation
# ------------------------------------------------------------------
@credentials_router.get("/my")
async def get_my_credentials_and_programs(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("credentials.my.read", "credentials.programs.read", "portal.self.read", "lms.courses.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns learner's earned verifiable credentials wallet + live progress across all active stackable programs."""
    holder = await resolve_canonical_holder_info(db, current_user.user_id)
    institution = await load_institution_identity(db, tenant)

    cred_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, verification_code, credential_kind,
                       user_id::text AS user_id, holder_full_name, holder_email,
                       title_ar, title_en,
                       lms_course_id::text AS lms_course_id,
                       program_id::text AS program_id,
                       paired_credential_id::text AS paired_credential_id,
                       score_percent::float AS score_percent,
                       total_hours::float AS total_hours,
                       cefr_level, course_breakdown_json,
                       signature_sha256, issued_at, revoked_at, revoke_reason
                FROM issued_verifiable_credentials
                WHERE user_id = CAST(:uid AS uuid)
                ORDER BY issued_at DESC
                """
            ),
            {"uid": current_user.user_id},
        )
    ).mappings().all()

    enriched_creds = [
        enrich_credential_payload(dict(r), tenant=tenant, institution=institution) for r in cred_rows
    ]

    passed_rows = (
        await db.execute(
            text(
                """
                SELECT lms_course_id::text AS lms_course_id,
                       progress_percent::float AS progress_percent,
                       quiz_passed,
                       best_quiz_score::float AS best_quiz_score,
                       completed_at
                FROM learner_chapter_progress
                WHERE user_id = CAST(:uid AS uuid)
                """
            ),
            {"uid": current_user.user_id},
        )
    ).mappings().all()
    prog_by_course = {r["lms_course_id"]: dict(r) for r in passed_rows}

    course_cert_by_cid: dict[str, dict[str, Any]] = {}
    prog_cert_by_pid: dict[str, dict[str, Any]] = {}
    letter_by_pid: dict[str, dict[str, Any]] = {}
    for c in enriched_creds:
        if c["revoked_at"] is not None:
            continue
        if c["credential_kind"] == "COURSE_CERT" and c.get("lms_course_id"):
            course_cert_by_cid.setdefault(c["lms_course_id"], c)
        elif c["credential_kind"] in {"PROGRAM_CERT", "MASTER_TRACK_CERT"} and c.get("program_id"):
            prog_cert_by_pid.setdefault(c["program_id"], c)
        elif c["credential_kind"] == "CONFIRMATION_LETTER" and c.get("program_id"):
            letter_by_pid.setdefault(c["program_id"], c)

    programs = await _fetch_programs_with_courses(db, include_inactive=False)
    programs_view: list[dict[str, Any]] = []
    for p in programs:
        required_courses = [c for c in p["courses"] if c["is_required"]]
        course_items: list[dict[str, Any]] = []
        completed_req = 0
        for c in p["courses"]:
            cid = c["lms_course_id"]
            st = prog_by_course.get(cid)
            passed = bool(st and st["quiz_passed"])
            if passed and c["is_required"]:
                completed_req += 1
            cc = course_cert_by_cid.get(cid)
            course_items.append(
                {
                    "lms_course_id": cid,
                    "code": c["course_code"],
                    "title_ar": c["course_title_ar"],
                    "title_en": c["course_title_en"],
                    "estimated_hours": c["estimated_hours"],
                    "sort_order": c["sort_order"],
                    "is_required": c["is_required"],
                    "progress_percent": st["progress_percent"] if st else 0.0,
                    "completed": passed,
                    "score_percent": st["best_quiz_score"] if st else None,
                    "course_credential": cc,
                }
            )
        total_req = len(required_courses)
        pct = round((completed_req / total_req) * 100.0, 1) if total_req > 0 else 0.0
        programs_view.append(
            {
                "id": p["id"],
                "code": p["code"],
                "program_type": p["program_type"],
                "title_ar": p["title_ar"],
                "title_en": p["title_en"],
                "description_ar": p["description_ar"],
                "description_en": p["description_en"],
                "badge_color": p["badge_color"],
                "estimated_total_hours": p["estimated_total_hours"],
                "include_confirmation_letter": p["include_confirmation_letter"],
                "completed_required_count": completed_req,
                "total_required_count": total_req,
                "progress_percent": pct,
                "unlocked": total_req > 0 and completed_req == total_req,
                "courses": course_items,
                "program_credential": prog_cert_by_pid.get(p["id"]),
                "confirmation_letter": letter_by_pid.get(p["id"]),
            }
        )

    return {
        "holder": holder,
        "institution": institution,
        "credentials": enriched_creds,
        "programs": programs_view,
    }


@credentials_router.post("/reconcile-my-stack")
async def reconcile_my_stackable_credentials(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("credentials.my.read", "credentials.programs.read", "portal.self.read", "lms.courses.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Retroactively evaluates all completed courses against all active stackable programs for the current user."""
    async with tenancy_mod.ControlSessionLocal() as ctrl_db:
        result = await issue_course_and_evaluate_stackable_programs(
            db, ctrl_db, tenant, current_user.user_id, lms_course_id=None
        )
        await db.commit()
        await ctrl_db.commit()
    return result


# ------------------------------------------------------------------
# 2. Dynamic Name-Correction PDF Re-Download (Preserves Verification ID)
# ------------------------------------------------------------------
@credentials_router.get("/{credential_id}/pdf")
async def download_credential_pdf(
    credential_id: UUID,
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """
    Renders museum-grade WeasyPrint PDF for Course Cert, Program/Master Cert, or Signed Confirmation Letter.
    Dynamically syncs holder_full_name from the learner's latest canonical profile name so spelling
    corrections immediately appear on re-downloaded PDFs while preserving the exact Verification ID,
    issued_at timestamp, HMAC-SHA256 signature, and QR URL.
    """
    row = (
        await db.execute(
            text(
                """
                SELECT ivc.id::text AS id,
                       ivc.verification_code,
                       ivc.credential_kind,
                       ivc.user_id::text AS user_id,
                       ivc.holder_full_name,
                       ivc.holder_email,
                       ivc.title_ar,
                       ivc.title_en,
                       ivc.lms_course_id::text AS lms_course_id,
                       ivc.program_id::text AS program_id,
                       ivc.paired_credential_id::text AS paired_credential_id,
                       ivc.score_percent::float AS score_percent,
                       ivc.total_hours::float AS total_hours,
                       ivc.cefr_level,
                       ivc.course_breakdown_json,
                       ivc.signature_sha256,
                       ivc.issued_at,
                       ivc.revoked_at,
                       ivc.revoke_reason,
                       p.program_type,
                       paired.verification_code AS paired_verification_code
                FROM issued_verifiable_credentials ivc
                LEFT JOIN stackable_credential_programs p ON p.id = ivc.program_id
                LEFT JOIN issued_verifiable_credentials paired ON paired.id = ivc.paired_credential_id
                WHERE ivc.id = CAST(:cid AS uuid)
                LIMIT 1
                """
            ),
            {"cid": str(credential_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found.")

    cred = dict(row)
    is_owner = cred["user_id"] == current_user.user_id
    is_staff = (
        has_permission(current_user.permissions, "credentials.issue.read")
        or has_permission(current_user.permissions, "credentials.programs.read")
        or has_permission(current_user.permissions, "credentials.programs.write")
        or has_permission(current_user.permissions, "documents.read")
    )
    if not (is_owner or is_staff):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to download this credential PDF.",
        )

    # Dynamic Name-Correction Sync (preserves verification_code, issued_at, signature_sha256, QR URL)
    holder = await resolve_canonical_holder_info(db, cred["user_id"])
    primary_name = holder["full_name_ar"] if lang == "ar" else holder["full_name_en"]
    secondary_name = holder["full_name_en"] if lang == "ar" else holder["full_name_ar"]
    synced_canonical_name = primary_name or holder["canonical_full_name"]
    latest_email = holder.get("email") or cred.get("holder_email")

    if synced_canonical_name and (
        synced_canonical_name != cred["holder_full_name"] or latest_email != cred.get("holder_email")
    ):
        await db.execute(
            text(
                """
                UPDATE issued_verifiable_credentials
                SET holder_full_name = :hname,
                    holder_email = :hemail,
                    updated_at = NOW()
                WHERE id = CAST(:cid AS uuid)
                """
            ),
            {
                "hname": synced_canonical_name[:220],
                "hemail": latest_email[:180] if latest_email else None,
                "cid": cred["id"],
            },
        )
        cred["holder_full_name"] = synced_canonical_name
        cred["holder_email"] = latest_email
        await db.commit()
        if latest_email:
            await sync_credential_to_control_registry(
                None,
                tenant_id=tenant.tenant_id,
                tenant_slug=tenant.slug,
                verification_code=cred["verification_code"],
                credential_kind=cred["credential_kind"],
                holder_email=latest_email,
                issued_at=cred["issued_at"],
                revoked_at=cred["revoked_at"],
            )

    base_url = build_public_verify_base_url(
        tenant_slug=tenant.slug,
        custom_domain=tenant.custom_domain,
    )
    verify_url = f"{base_url}/verify?code={cred['verification_code']}"
    media_root = Path(os.getenv("MEDIA_ROOT", "/app/media")).resolve()

    rendered = await render_verifiable_credential_pdf(
        db=db,
        tenant=tenant,
        credential=cred,
        holder_name_primary=primary_name,
        holder_name_secondary=secondary_name,
        locale=lang,
        verify_url=verify_url,
        program_type=str(cred.get("program_type") or "PROGRAM_CERTIFICATE"),
        paired_verification_code=cred.get("paired_verification_code"),
        media_root=media_root,
    )

    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{rendered.filename}"',
            "X-Credential-Verification-Code": cred["verification_code"],
            "X-Credential-Holder-Name": primary_name.encode("ascii", "ignore").decode("ascii") or cred["verification_code"],
            "X-Document-SHA256": rendered.sha256_hash,
            "Cache-Control": "no-store",
        },
    )


# ------------------------------------------------------------------
# 3. Admin Stackable Program CRUD, Course Mapping & Revocation
# ------------------------------------------------------------------
@credentials_router.get("/programs")
async def list_stackable_programs(
    include_inactive: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("credentials.programs.read", "credentials.my.read", "lms.courses.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    can_see_inactive = include_inactive and has_permission(
        current_user.permissions, "credentials.programs.write"
    )
    return await _fetch_programs_with_courses(db, include_inactive=can_see_inactive)


@credentials_router.post("/programs", status_code=status.HTTP_201_CREATED)
async def create_stackable_program(
    payload: StackableProgramCreateIn,
    current_user: AuthenticatedUser = Depends(_require_any_perm("credentials.programs.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    clean_code = payload.code.strip().upper()
    dup = (
        await db.execute(
            text("SELECT 1 FROM stackable_credential_programs WHERE UPPER(code) = :code LIMIT 1"),
            {"code": clean_code},
        )
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Stackable program code '{clean_code}' already exists.",
        )

    est_hours = float(payload.estimated_total_hours)
    if est_hours == 0 and payload.courses:
        cids = [str(c.lms_course_id) for c in payload.courses]
        sum_h = (
            await db.execute(
                text("SELECT COALESCE(SUM(estimated_hours), 0)::float FROM lms_courses WHERE id = ANY(CAST(:cids AS uuid[]))"),
                {"cids": cids},
            )
        ).scalar_one()
        est_hours = float(sum_h or 0.0)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO stackable_credential_programs (
                    code, program_type, title_ar, title_en,
                    description_ar, description_en, badge_color,
                    estimated_total_hours, auto_issue_on_completion,
                    include_confirmation_letter, is_active
                )
                VALUES (
                    :code, :ptype, :tar, :ten,
                    :dar, :den, :bcolor,
                    CAST(:hours AS numeric), :auto_issue,
                    :inc_letter, :is_active
                )
                RETURNING id::text AS id
                """
            ),
            {
                "code": clean_code,
                "ptype": payload.program_type,
                "tar": payload.title_ar.strip(),
                "ten": payload.title_en.strip(),
                "dar": payload.description_ar,
                "den": payload.description_en,
                "bcolor": payload.badge_color.strip(),
                "hours": est_hours,
                "auto_issue": payload.auto_issue_on_completion,
                "inc_letter": payload.include_confirmation_letter,
                "is_active": payload.is_active,
            },
        )
    ).mappings().one()
    pid = row["id"]

    for idx, c in enumerate(payload.courses, start=1):
        exists = (
            await db.execute(
                text("SELECT 1 FROM lms_courses WHERE id = CAST(:cid AS uuid)"),
                {"cid": str(c.lms_course_id)},
            )
        ).scalar_one_or_none()
        if not exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"LMS course {c.lms_course_id} not found.",
            )
        await db.execute(
            text(
                """
                INSERT INTO stackable_program_courses (program_id, lms_course_id, sort_order, is_required)
                VALUES (CAST(:pid AS uuid), CAST(:cid AS uuid), :ord, :req)
                ON CONFLICT (program_id, lms_course_id) DO UPDATE
                SET sort_order = EXCLUDED.sort_order, is_required = EXCLUDED.is_required
                """
            ),
            {"pid": pid, "cid": str(c.lms_course_id), "ord": c.sort_order or idx, "req": c.is_required},
        )

    await db.commit()
    all_progs = await _fetch_programs_with_courses(db, include_inactive=True)
    return next(p for p in all_progs if p["id"] == pid)


@credentials_router.patch("/programs/{program_id}")
async def update_stackable_program(
    program_id: UUID,
    payload: StackableProgramUpdateIn,
    current_user: AuthenticatedUser = Depends(_require_any_perm("credentials.programs.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    exists = (
        await db.execute(
            text("SELECT id::text FROM stackable_credential_programs WHERE id = CAST(:pid AS uuid)"),
            {"pid": str(program_id)},
        )
    ).scalar_one_or_none()
    if not exists:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stackable program not found.")

    updates = payload.model_dump(exclude_unset=True)
    await db.execute(
        text(
            """
            UPDATE stackable_credential_programs
            SET program_type = COALESCE(:ptype, program_type),
                title_ar = COALESCE(:tar, title_ar),
                title_en = COALESCE(:ten, title_en),
                description_ar = CASE WHEN :dar_set THEN :dar ELSE description_ar END,
                description_en = CASE WHEN :den_set THEN :den ELSE description_en END,
                badge_color = COALESCE(:bcolor, badge_color),
                estimated_total_hours = COALESCE(CAST(:hours AS numeric), estimated_total_hours),
                auto_issue_on_completion = COALESCE(:auto_issue, auto_issue_on_completion),
                include_confirmation_letter = COALESCE(:inc_letter, include_confirmation_letter),
                is_active = COALESCE(:is_active, is_active),
                updated_at = NOW()
            WHERE id = CAST(:pid AS uuid)
            """
        ),
        {
            "pid": str(program_id),
            "ptype": updates.get("program_type"),
            "tar": updates["title_ar"].strip() if updates.get("title_ar") else None,
            "ten": updates["title_en"].strip() if updates.get("title_en") else None,
            "dar_set": "description_ar" in updates,
            "dar": updates.get("description_ar"),
            "den_set": "description_en" in updates,
            "den": updates.get("description_en"),
            "bcolor": updates["badge_color"].strip() if updates.get("badge_color") else None,
            "hours": float(updates["estimated_total_hours"]) if updates.get("estimated_total_hours") is not None else None,
            "auto_issue": updates.get("auto_issue_on_completion"),
            "inc_letter": updates.get("include_confirmation_letter"),
            "is_active": updates.get("is_active"),
        },
    )
    await db.commit()
    all_progs = await _fetch_programs_with_courses(db, include_inactive=True)
    return next(p for p in all_progs if p["id"] == str(program_id))


@credentials_router.delete(
    "/programs/{program_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response
)
async def delete_stackable_program(
    program_id: UUID,
    current_user: AuthenticatedUser = Depends(_require_any_perm("credentials.programs.write")),
    db: AsyncSession = Depends(get_tenant_db),
):
    res = await db.execute(
        text("DELETE FROM stackable_credential_programs WHERE id = CAST(:pid AS uuid) RETURNING id::text"),
        {"pid": str(program_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stackable program not found.")
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@credentials_router.put("/programs/{program_id}/courses")
async def replace_program_courses(
    program_id: UUID,
    payload: ProgramCoursesReplaceIn,
    current_user: AuthenticatedUser = Depends(_require_any_perm("credentials.programs.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    exists = (
        await db.execute(
            text("SELECT id::text FROM stackable_credential_programs WHERE id = CAST(:pid AS uuid)"),
            {"pid": str(program_id)},
        )
    ).scalar_one_or_none()
    if not exists:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stackable program not found.")

    await db.execute(
        text("DELETE FROM stackable_program_courses WHERE program_id = CAST(:pid AS uuid)"),
        {"pid": str(program_id)},
    )
    seen: set[str] = set()
    total_hrs = 0.0
    for idx, c in enumerate(payload.courses, start=1):
        cid = str(c.lms_course_id)
        if cid in seen:
            continue
        seen.add(cid)
        crow = (
            await db.execute(
                text("SELECT id::text, estimated_hours::float AS estimated_hours FROM lms_courses WHERE id = CAST(:cid AS uuid)"),
                {"cid": cid},
            )
        ).mappings().first()
        if not crow:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"LMS course {cid} not found.",
            )
        total_hrs += float(crow["estimated_hours"] or 0.0)
        await db.execute(
            text(
                """
                INSERT INTO stackable_program_courses (program_id, lms_course_id, sort_order, is_required)
                VALUES (CAST(:pid AS uuid), CAST(:cid AS uuid), :ord, :req)
                """
            ),
            {"pid": str(program_id), "cid": cid, "ord": c.sort_order or idx, "req": c.is_required},
        )

    await db.execute(
        text(
            """
            UPDATE stackable_credential_programs
            SET estimated_total_hours = CASE WHEN :hrs > 0 THEN CAST(:hrs AS numeric) ELSE estimated_total_hours END,
                updated_at = NOW()
            WHERE id = CAST(:pid AS uuid)
            """
        ),
        {"hrs": total_hrs, "pid": str(program_id)},
    )
    await db.commit()
    all_progs = await _fetch_programs_with_courses(db, include_inactive=True)
    return next(p for p in all_progs if p["id"] == str(program_id))


@credentials_router.get("/issued")
async def list_issued_credentials(
    search: str | None = Query(default=None),
    credential_kind: str | None = Query(default=None),
    status_filter: Literal["ALL", "VALID", "REVOKED"] = Query(default="ALL"),
    program_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("credentials.issue.read", "credentials.programs.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    institution = await load_institution_identity(db, tenant)
    clauses = ["1=1"]
    params: dict[str, Any] = {"lim": limit}
    if search and search.strip():
        clauses.append(
            "(UPPER(verification_code) LIKE :q OR LOWER(holder_full_name) LIKE :ql OR LOWER(COALESCE(holder_email, '')) LIKE :ql OR LOWER(title_en) LIKE :ql OR LOWER(title_ar) LIKE :ql)"
        )
        params["q"] = f"%{search.strip().upper()}%"
        params["ql"] = f"%{search.strip().lower()}%"
    if credential_kind and credential_kind.strip():
        clauses.append("credential_kind = :kind")
        params["kind"] = credential_kind.strip().upper()
    if status_filter == "VALID":
        clauses.append("revoked_at IS NULL")
    elif status_filter == "REVOKED":
        clauses.append("revoked_at IS NOT NULL")
    if program_id:
        clauses.append("program_id = CAST(:pid AS uuid)")
        params["pid"] = str(program_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, verification_code, credential_kind,
                       user_id::text AS user_id, holder_full_name, holder_email,
                       title_ar, title_en,
                       lms_course_id::text AS lms_course_id,
                       program_id::text AS program_id,
                       paired_credential_id::text AS paired_credential_id,
                       score_percent::float AS score_percent,
                       total_hours::float AS total_hours,
                       cefr_level, course_breakdown_json,
                       signature_sha256, issued_at, revoked_at, revoke_reason
                FROM issued_verifiable_credentials
                WHERE {' AND '.join(clauses)}
                ORDER BY issued_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        enrich_credential_payload(dict(r), tenant=tenant, institution=institution) for r in rows
    ]


@credentials_router.post("/issued/{credential_id}/revoke")
async def revoke_issued_credential(
    credential_id: UUID,
    payload: RevokeCredentialIn,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_perm("credentials.issue.revoke", "credentials.programs.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    institution = await load_institution_identity(db, tenant)
    now_utc = datetime.now(timezone.utc).replace(microsecond=0)
    row = (
        await db.execute(
            text(
                """
                UPDATE issued_verifiable_credentials
                SET revoked_at = COALESCE(revoked_at, :rev_at),
                    revoke_reason = :reason,
                    updated_at = NOW()
                WHERE id = CAST(:cid AS uuid)
                RETURNING id::text AS id, verification_code, credential_kind,
                          user_id::text AS user_id, holder_full_name, holder_email,
                          title_ar, title_en,
                          lms_course_id::text AS lms_course_id,
                          program_id::text AS program_id,
                          paired_credential_id::text AS paired_credential_id,
                          score_percent::float AS score_percent,
                          total_hours::float AS total_hours,
                          cefr_level, course_breakdown_json,
                          signature_sha256, issued_at, revoked_at, revoke_reason
                """
            ),
            {
                "cid": str(credential_id),
                "rev_at": now_utc,
                "reason": payload.reason.strip(),
            },
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found.")

    await db.commit()
    await sync_credential_to_control_registry(
        None,
        tenant_id=tenant.tenant_id,
        tenant_slug=tenant.slug,
        verification_code=row["verification_code"],
        credential_kind=row["credential_kind"],
        holder_email=row["holder_email"],
        issued_at=row["issued_at"],
        revoked_at=row["revoked_at"],
    )
    return enrich_credential_payload(dict(row), tenant=tenant, institution=institution)


# ------------------------------------------------------------------
# 4. Public Zero-Auth Instant Verification & Open Badges 3.0 API
#    Works seamlessly on BOTH Tenant Subdomain AND Root Platform Domain!
# ------------------------------------------------------------------
async def _query_tenant_credentials_by_code(
    tenant: TenantContext,
    code: str,
) -> list[dict[str, Any]]:
    sm = get_tenant_sessionmaker(tenant)
    async with sm() as tdb:
        institution = await load_institution_identity(tdb, tenant)
        rows = (
            await tdb.execute(
                text(
                    """
                    SELECT id::text AS id, verification_code, credential_kind,
                           user_id::text AS user_id, holder_full_name, holder_email,
                           title_ar, title_en,
                           lms_course_id::text AS lms_course_id,
                           program_id::text AS program_id,
                           paired_credential_id::text AS paired_credential_id,
                           score_percent::float AS score_percent,
                           total_hours::float AS total_hours,
                           cefr_level, course_breakdown_json,
                           signature_sha256, issued_at, revoked_at, revoke_reason
                    FROM issued_verifiable_credentials
                    WHERE UPPER(verification_code) = :code
                    LIMIT 1
                    """
                ),
                {"code": code.strip().upper()},
            )
        ).mappings().all()
        return [
            enrich_credential_payload(dict(r), tenant=tenant, institution=institution, mask_pii=True)
            for r in rows
        ]


async def _query_tenant_credentials_by_email(
    tenant: TenantContext,
    email: str,
) -> list[dict[str, Any]]:
    sm = get_tenant_sessionmaker(tenant)
    async with sm() as tdb:
        institution = await load_institution_identity(tdb, tenant)
        rows = (
            await tdb.execute(
                text(
                    """
                    SELECT id::text AS id, verification_code, credential_kind,
                           user_id::text AS user_id, holder_full_name, holder_email,
                           title_ar, title_en,
                           lms_course_id::text AS lms_course_id,
                           program_id::text AS program_id,
                           paired_credential_id::text AS paired_credential_id,
                           score_percent::float AS score_percent,
                           total_hours::float AS total_hours,
                           cefr_level, course_breakdown_json,
                           signature_sha256, issued_at, revoked_at, revoke_reason
                    FROM issued_verifiable_credentials
                    WHERE LOWER(holder_email) = :email
                    ORDER BY issued_at DESC
                    LIMIT 50
                    """
                ),
                {"email": email.strip().lower()},
            )
        ).mappings().all()
        return [
            enrich_credential_payload(dict(r), tenant=tenant, institution=institution, mask_pii=True)
            for r in rows
        ]


@public_credentials_router.get("/verify")
async def public_verify_credential(
    request: Request,
    query: str | None = Query(default=None, description="Dashed Certificate ID or holder email"),
    code: str | None = Query(default=None, description="Dashed Certificate ID e.g. MSU-482-910-375"),
    email: str | None = Query(default=None, description="Holder email address"),
) -> dict[str, Any]:
    """
    Zero-login instant credential verification endpoint.
    Works on both tenant subdomains (`msu.edu-ye.online`) and root platform domain (`edu-ye.online`)
    by resolving `tenant_slug` through `global_credential_registry` on root-host requests.
    """
    raw_code = (code or "").strip()
    raw_email = (email or "").strip()
    raw_query = (query or "").strip()

    if not raw_code and not raw_email and raw_query:
        if "@" in raw_query:
            raw_email = raw_query
        else:
            raw_code = raw_query

    if not raw_code and not raw_email:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide `query`, `code` (e.g. MSU-482-910-375), or `email`.",
        )

    lookup_mode = "CODE" if raw_code else "EMAIL"
    lookup_value = raw_code.upper() if raw_code else raw_email.lower()

    tenant = await _try_resolve_tenant_from_request(request)
    matches: list[dict[str, Any]] = []

    if tenant is not None:
        # Strict tenant-scoped lookup when accessed via tenant subdomain/custom domain
        if lookup_mode == "CODE":
            matches = await _query_tenant_credentials_by_code(tenant, lookup_value)
        else:
            matches = await _query_tenant_credentials_by_email(tenant, lookup_value)
    else:
        # Root platform domain cross-tenant lookup via privacy-preserving `global_credential_registry`
        async with tenancy_mod.ControlSessionLocal() as ctrl_db:
            if lookup_mode == "CODE":
                reg_rows = (
                    await ctrl_db.execute(
                        text(
                            """
                            SELECT DISTINCT tenant_slug
                            FROM global_credential_registry
                            WHERE UPPER(verification_code) = :code
                            LIMIT 5
                            """
                        ),
                        {"code": lookup_value},
                    )
                ).mappings().all()
            else:
                e_hash = hash_holder_email(lookup_value)
                reg_rows = (
                    await ctrl_db.execute(
                        text(
                            """
                            SELECT DISTINCT tenant_slug
                            FROM global_credential_registry
                            WHERE holder_email_hash = :ehash
                            LIMIT 10
                            """
                        ),
                        {"ehash": e_hash},
                    )
                ).mappings().all()

        for reg in reg_rows:
            t_ctx = await _load_tenant_context_by_slug(reg["tenant_slug"])
            if not t_ctx:
                continue
            if lookup_mode == "CODE":
                matches.extend(await _query_tenant_credentials_by_code(t_ctx, lookup_value))
            else:
                matches.extend(await _query_tenant_credentials_by_email(t_ctx, lookup_value))

    if not matches:
        return {
            "lookup_mode": lookup_mode,
            "query": lookup_value,
            "status": "NOT_FOUND",
            "verified": False,
            "signature_valid": False,
            "total_matches": 0,
            "credential": None,
            "matches": [],
        }

    primary = matches[0]
    any_valid = any(m["status"] == "VALID" and m["signature_valid"] for m in matches)
    any_revoked = any(m["status"] == "REVOKED" for m in matches)
    overall_status = "VALID" if any_valid else ("REVOKED" if any_revoked else "NOT_FOUND")

    return {
        "lookup_mode": lookup_mode,
        "query": lookup_value,
        "status": overall_status,
        "verified": overall_status == "VALID",
        "signature_valid": bool(primary["signature_valid"]) if lookup_mode == "CODE" else any(m["signature_valid"] for m in matches),
        "total_matches": len(matches),
        "credential": primary,
        "matches": matches,
    }


@public_credentials_router.get("/openbadge/{verification_code}")
async def public_openbadge_v3_assertion(
    verification_code: str,
    request: Request,
) -> dict[str, Any]:
    """Returns W3C Open Badges 3.0 / Verifiable Credential JSON-LD assertion for any issued credential."""
    clean_code = verification_code.strip().upper()
    tenant = await _try_resolve_tenant_from_request(request)
    if tenant is None:
        async with tenancy_mod.ControlSessionLocal() as ctrl_db:
            slug = (
                await ctrl_db.execute(
                    text(
                        "SELECT tenant_slug FROM global_credential_registry WHERE UPPER(verification_code) = :code LIMIT 1"
                    ),
                    {"code": clean_code},
                )
            ).scalar_one_or_none()
        if not slug:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found.")
        tenant = await _load_tenant_context_by_slug(slug)
        if not tenant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issuing institution not found.")

    sm = get_tenant_sessionmaker(tenant)
    async with sm() as tdb:
        institution = await load_institution_identity(tdb, tenant)
        row = (
            await tdb.execute(
                text(
                    """
                    SELECT id::text AS id, verification_code, credential_kind,
                           user_id::text AS user_id, holder_full_name, holder_email,
                           title_ar, title_en,
                           lms_course_id::text AS lms_course_id,
                           program_id::text AS program_id,
                           score_percent::float AS score_percent,
                           total_hours::float AS total_hours,
                           cefr_level, course_breakdown_json,
                           signature_sha256, issued_at, revoked_at, revoke_reason
                    FROM issued_verifiable_credentials
                    WHERE UPPER(verification_code) = :code
                    LIMIT 1
                    """
                ),
                {"code": clean_code},
            )
        ).mappings().first()

    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found.")

    base_url = build_public_verify_base_url(
        tenant_slug=tenant.slug,
        custom_domain=tenant.custom_domain,
    )
    return build_openbadge_v3_assertion(
        credential=dict(row),
        institution_name_en=institution["institution_name_en"],
        institution_name_ar=institution["institution_name_ar"],
        institution_logo_url=institution["institution_logo_url"],
        public_verify_base_url=base_url,
    )
