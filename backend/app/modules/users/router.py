"""Tenant Users & Roles Provisioning Hub, Profile/Avatar Pipeline, Recovery Keys & SMTP Router (Phase P4)."""
from __future__ import annotations

import json
import secrets
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    has_permission,
    hash_password,
    get_current_user,
    require_permission,
    revoke_all_user_refresh_tokens,
    set_pg_audit_actor,
    verify_password,
)
from app.core.sector_rules import merge_effective_enabled_modules
from app.core.tenancy import (
    TenantContext,
    encrypt_secret,
    get_tenant_db,
    resolve_tenant,
)
from app.modules.auth.password_policy import (
    DEFAULT_THEME_PREFERENCE,
    validate_strong_password,
    validate_theme_preference,
)
from app.modules.users.service import (
    ADMIN_FINANCE_REGISTRAR_ROLES,
    FACULTY_TEACHER_ROLES,
    adapt_role_metadata,
    delete_stored_avatar_file,
    generate_personal_recovery_key,
    get_effective_smtp_config,
    issue_user_password_token,
    register_global_user_directory_best_effort,
    resolve_user_avatar_file,
    send_smtp_email_best_effort,
    store_user_avatar_bytes,
    validate_smtp_host,
)

users_router = APIRouter(prefix="/api/v1/users", tags=["Users, Roles & Profile"])


# ------------------------------------------------------------------
# Schemas
# ------------------------------------------------------------------
class SelfProfilePatchPayload(BaseModel):
    full_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    email: str | None = Field(default=None, min_length=4, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    job_title_ar: str | None = Field(default=None, max_length=160)
    job_title_en: str | None = Field(default=None, max_length=160)
    bio_ar: str | None = Field(default=None, max_length=2000)
    bio_en: str | None = Field(default=None, max_length=2000)
    preferred_locale: Literal["ar", "en"] | None = None
    theme_preference: str | None = Field(default=None, min_length=3, max_length=40)


class SelfChangePasswordPayload(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=128)


class AdminCreateUserPayload(BaseModel):
    full_name_en: str = Field(..., min_length=2, max_length=255)
    full_name_ar: str = Field(..., min_length=2, max_length=255)
    email: str | None = Field(default=None, min_length=4, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    username: str | None = Field(default=None, min_length=3, max_length=100)
    job_title_ar: str | None = Field(default=None, max_length=160)
    job_title_en: str | None = Field(default=None, max_length=160)
    bio_ar: str | None = Field(default=None, max_length=2000)
    bio_en: str | None = Field(default=None, max_length=2000)
    preferred_locale: Literal["ar", "en"] = "ar"
    is_active: bool = True
    role_codes: list[str] = Field(default_factory=lambda: ["TEACHER"], min_length=1)
    campus_ids: list[UUID] | None = None
    initial_password: str | None = Field(default=None, min_length=8, max_length=128)
    must_change_password: bool = True
    generate_invite_link: bool = True


class AdminUpdateUserPayload(BaseModel):
    full_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    email: str | None = Field(default=None, min_length=4, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    job_title_ar: str | None = Field(default=None, max_length=160)
    job_title_en: str | None = Field(default=None, max_length=160)
    bio_ar: str | None = Field(default=None, max_length=2000)
    bio_en: str | None = Field(default=None, max_length=2000)
    preferred_locale: Literal["ar", "en"] | None = None
    is_active: bool | None = None
    must_change_password: bool | None = None
    role_codes: list[str] | None = None
    campus_ids: list[UUID] | None = None


class SmtpSettingsUpdatePayload(BaseModel):
    host: str = Field(default="", max_length=255)
    port: int = Field(default=587, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, max_length=255)
    from_email: str | None = Field(default=None, max_length=255)
    from_name: str | None = Field(default=None, max_length=160)
    use_tls: bool = True
    use_ssl: bool = False
    is_enabled: bool = True


class SmtpTestPayload(BaseModel):
    recipient_email: str | None = Field(default=None, min_length=4, max_length=255)


def _iso(val: Any) -> str | None:
    if val is None:
        return None
    return val.isoformat() if hasattr(val, "isoformat") else str(val)


async def _load_full_self_profile(
    db: AsyncSession,
    *,
    current_user: AuthenticatedUser,
    tenant: TenantContext,
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS user_id, username, email, phone,
                       full_name_en, full_name_ar,
                       job_title_ar, job_title_en, bio_ar, bio_en,
                       COALESCE(preferred_locale, 'ar') AS preferred_locale,
                       avatar_url,
                       COALESCE(theme_preference, 'obsidian-midnight') AS theme_preference,
                       is_active,
                       COALESCE(must_change_password, FALSE) AS must_change_password,
                       (recovery_code_hash IS NOT NULL AND recovery_code_hash <> '') AS has_recovery_code,
                       recovery_code_updated_at,
                       last_login_at,
                       password_changed_at,
                       created_at
                FROM users
                WHERE id = CAST(:uid AS uuid)
                LIMIT 1
                """
            ),
            {"uid": current_user.user_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    role_rows = (
        await db.execute(
            text(
                """
                SELECT DISTINCT r.code, r.name_en, r.name_ar
                FROM user_role_assignments ura
                JOIN roles r ON r.id = ura.role_id
                WHERE ura.user_id = CAST(:uid AS uuid)
                ORDER BY r.code
                """
            ),
            {"uid": current_user.user_id},
        )
    ).mappings().all()

    role_details = [
        {
            "code": r["code"],
            **adapt_role_metadata(r["code"], r["name_en"], r["name_ar"], tenant.institution_type),
        }
        for r in role_rows
    ]

    staff_row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, employee_code, designation_en, designation_ar,
                       contract_type, academic_rank, hire_date, is_active
                FROM staff_profiles
                WHERE user_id = CAST(:uid AS uuid)
                ORDER BY is_active DESC, hire_date DESC
                LIMIT 1
                """
            ),
            {"uid": current_user.user_id},
        )
    ).mappings().first()

    student_row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, admission_no, status, gender
                FROM students
                WHERE user_id = CAST(:uid AS uuid)
                LIMIT 1
                """
            ),
            {"uid": current_user.user_id},
        )
    ).mappings().first()

    if current_user.has_all_campus_access:
        campuses = (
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
    elif current_user.campus_ids:
        campuses = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_en, name_ar, is_active
                    FROM campuses
                    WHERE id = ANY(CAST(:cids AS uuid[])) AND is_active = TRUE
                    ORDER BY code
                    """
                ),
                {"cids": current_user.campus_ids},
            )
        ).mappings().all()
    else:
        campuses = []

    return {
        "user_id": row["user_id"],
        "tenant_id": tenant.tenant_id,
        "tenant_slug": tenant.slug,
        "username": row["username"],
        "email": row["email"],
        "phone": row["phone"],
        "full_name_en": row["full_name_en"],
        "full_name_ar": row["full_name_ar"],
        "job_title_ar": row["job_title_ar"],
        "job_title_en": row["job_title_en"],
        "bio_ar": row["bio_ar"],
        "bio_en": row["bio_en"],
        "preferred_locale": row["preferred_locale"] or "ar",
        "avatar_url": row["avatar_url"],
        "theme_preference": row["theme_preference"] or DEFAULT_THEME_PREFERENCE,
        "is_active": bool(row["is_active"]),
        "must_change_password": bool(row["must_change_password"]),
        "has_recovery_code": bool(row["has_recovery_code"]),
        "recovery_code_updated_at": _iso(row["recovery_code_updated_at"]),
        "last_login_at": _iso(row["last_login_at"]),
        "password_changed_at": _iso(row["password_changed_at"]),
        "created_at": _iso(row["created_at"]),
        "roles": current_user.roles,
        "role_details": role_details,
        "permissions": current_user.permissions,
        "campus_ids": current_user.campus_ids,
        "has_all_campus_access": current_user.has_all_campus_access,
        "campuses": [dict(c) for c in campuses],
        "staff_profile": (
            {
                "id": staff_row["id"],
                "employee_code": staff_row["employee_code"],
                "designation_en": staff_row["designation_en"],
                "designation_ar": staff_row["designation_ar"],
                "contract_type": staff_row["contract_type"],
                "academic_rank": staff_row["academic_rank"],
                "hire_date": str(staff_row["hire_date"]) if staff_row["hire_date"] else None,
                "is_active": bool(staff_row["is_active"]),
            }
            if staff_row
            else None
        ),
        "student_profile": (
            {
                "id": student_row["id"],
                "admission_no": student_row["admission_no"],
                "status": student_row["status"],
                "gender": student_row["gender"],
            }
            if student_row
            else None
        ),
    }


async def _assign_user_roles(
    db: AsyncSession,
    *,
    user_id: str,
    role_codes: list[str],
    campus_ids: list[UUID] | None,
) -> list[str]:
    clean_codes = []
    for raw in role_codes:
        c = (raw or "").strip().upper()
        if c and c not in clean_codes:
            clean_codes.append(c)
    if not clean_codes:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="At least one role is required.")

    role_rows = (
        await db.execute(
            text("SELECT id, code FROM roles WHERE code = ANY(:codes)"),
            {"codes": clean_codes},
        )
    ).mappings().all()
    code_to_id = {r["code"]: r["id"] for r in role_rows}
    missing = [c for c in clean_codes if c not in code_to_id]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown role code(s): {', '.join(missing)}",
        )

    await db.execute(
        text("DELETE FROM user_role_assignments WHERE user_id = CAST(:uid AS uuid)"),
        {"uid": user_id},
    )

    target_campuses: list[UUID | None] = list(campus_ids) if campus_ids else [None]
    for code in clean_codes:
        rid = code_to_id[code]
        for cid in target_campuses:
            await db.execute(
                text(
                    """
                    INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                    VALUES (CAST(:uid AS uuid), :rid, :cid)
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"uid": user_id, "rid": rid, "cid": cid},
            )
    return clean_codes


# ------------------------------------------------------------------
# 1. Safe Avatar Serving Endpoint (Tenant-Isolated, Zero Traversal)
# ------------------------------------------------------------------
@users_router.get("/avatars/{tenant_slug}/{filename}")
async def serve_tenant_user_avatar(
    tenant_slug: str,
    filename: str,
    tenant: TenantContext = Depends(resolve_tenant),
) -> FileResponse:
    """Serves a tenant-confined user avatar with strict tenant isolation & 24h caching."""
    if tenant.slug.strip().lower() != tenant_slug.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-tenant avatar access is forbidden.",
        )
    try:
        file_path, media_type = resolve_user_avatar_file(
            tenant_slug=tenant.slug,
            filename=filename,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not file_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar not found.")

    return FileResponse(
        path=str(file_path),
        media_type=media_type,
        headers={
            "Cache-Control": "public, max-age=86400",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ------------------------------------------------------------------
# 2. Self-Service Profile, Avatar, Password & Personal Recovery Key
# ------------------------------------------------------------------

async def _resolve_platform_admin_row(request: Request) -> tuple[dict, Any] | None:
    from app.core.tenancy import ControlSessionLocal
    from app.modules.auth.router import _extract_platform_admin_claims

    claims = await _extract_platform_admin_claims(request)
    if not claims:
        return None
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS user_id, email, phone,
                           full_name_en, full_name_ar,
                           COALESCE(preferred_locale, 'ar') AS preferred_locale,
                           avatar_url,
                           COALESCE(theme_preference, 'obsidian-midnight') AS theme_preference
                    FROM platform_users
                    WHERE id = CAST(:uid AS uuid) AND is_active = TRUE
                    LIMIT 1
                    """
                ),
                {"uid": str(claims["sub"])},
            )
        ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Platform user inactive.")
    return dict(row), ControlSessionLocal


def _format_platform_profile(row: dict) -> dict[str, Any]:
    return {
        **row,
        "tenant_id": "platform",
        "username": row["email"],
        "job_title_ar": row.get("job_title_ar"),
        "job_title_en": row.get("job_title_en"),
        "bio_ar": row.get("bio_ar"),
        "bio_en": row.get("bio_en"),
        "roles": ["PLATFORM_SUPER_ADMIN"],
        "campus_ids": [],
        "has_all_campus_access": True,
        "permissions": ["*"],
        "campuses": [],
    }

@users_router.get("/me/profile")
async def get_self_profile(request: Request) -> dict[str, Any]:
    plat = await _resolve_platform_admin_row(request)
    if plat:
        row, _ = plat
        return _format_platform_profile(row)
    from app.core.security import bearer_scheme

    tenant = await resolve_tenant(request)
    credentials = await bearer_scheme(request)
    async for db in get_tenant_db(tenant):
        current_user = await get_current_user(request, credentials=credentials, tenant=tenant, db=db)
        return await _load_full_self_profile(db, current_user=current_user, tenant=tenant)

@users_router.patch("/me/profile")
async def update_self_profile(
    payload: SelfProfilePatchPayload,
    request: Request,
) -> dict[str, Any]:
    plat = await _resolve_platform_admin_row(request)
    if plat:
        row, ControlSessionLocal = plat
        sets: list[str] = []
        params: dict[str, Any] = {"uid": row["user_id"]}
        if payload.full_name_en is not None:
            sets.append("full_name_en = :full_name_en")
            params["full_name_en"] = payload.full_name_en.strip()
        if payload.full_name_ar is not None:
            sets.append("full_name_ar = :full_name_ar")
            params["full_name_ar"] = payload.full_name_ar.strip()
        if payload.phone is not None:
            sets.append("phone = :phone")
            params["phone"] = payload.phone.strip() or None
        if payload.preferred_locale is not None:
            sets.append("preferred_locale = :preferred_locale")
            params["preferred_locale"] = payload.preferred_locale
        if payload.theme_preference is not None:
            try:
                validated_theme = validate_theme_preference(payload.theme_preference)
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
            sets.append("theme_preference = :theme_preference")
            params["theme_preference"] = validated_theme
        if sets:
            sets.append("updated_at = NOW()")
            async with ControlSessionLocal() as ctrl_db:
                await ctrl_db.execute(
                    text(f"UPDATE platform_users SET {', '.join(sets)} WHERE id = CAST(:uid AS uuid)"),
                    params,
                )
                await ctrl_db.commit()
        refreshed = await _resolve_platform_admin_row(request)
        return _format_platform_profile(refreshed[0])

    from app.core.security import bearer_scheme

    tenant = await resolve_tenant(request)
    credentials = await bearer_scheme(request)
    async for db in get_tenant_db(tenant):
        current_user = await get_current_user(request, credentials=credentials, tenant=tenant, db=db)
        return await _patch_tenant_self_profile(db, payload=payload, current_user=current_user, tenant=tenant)


async def _patch_tenant_self_profile(
    db: AsyncSession,
    *,
    payload: SelfProfilePatchPayload,
    current_user: AuthenticatedUser,
    tenant: TenantContext,
) -> dict[str, Any]:
    updates: list[str] = []
    params: dict[str, Any] = {"uid": current_user.user_id}

    if payload.full_name_en is not None:
        updates.append("full_name_en = :full_name_en")
        params["full_name_en"] = payload.full_name_en.strip()
    if payload.full_name_ar is not None:
        updates.append("full_name_ar = :full_name_ar")
        params["full_name_ar"] = payload.full_name_ar.strip()
    if payload.email is not None:
        clean_email = payload.email.strip().lower()
        conflict = (
            await db.execute(
                text("SELECT id FROM users WHERE LOWER(email) = :em AND id <> CAST(:uid AS uuid) LIMIT 1"),
                {"em": clean_email, "uid": current_user.user_id},
            )
        ).scalar_one_or_none()
        if conflict:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already used by another account.")
        updates.append("email = :email")
        params["email"] = clean_email
    if payload.phone is not None:
        clean_phone = payload.phone.strip() or None
        if clean_phone:
            conflict = (
                await db.execute(
                    text("SELECT id FROM users WHERE phone = :ph AND id <> CAST(:uid AS uuid) LIMIT 1"),
                    {"ph": clean_phone, "uid": current_user.user_id},
                )
            ).scalar_one_or_none()
            if conflict:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Phone number is already used by another account.")
        updates.append("phone = :phone")
        params["phone"] = clean_phone
    if payload.job_title_ar is not None:
        updates.append("job_title_ar = :job_title_ar")
        params["job_title_ar"] = payload.job_title_ar.strip() or None
    if payload.job_title_en is not None:
        updates.append("job_title_en = :job_title_en")
        params["job_title_en"] = payload.job_title_en.strip() or None
    if payload.bio_ar is not None:
        updates.append("bio_ar = :bio_ar")
        params["bio_ar"] = payload.bio_ar.strip() or None
    if payload.bio_en is not None:
        updates.append("bio_en = :bio_en")
        params["bio_en"] = payload.bio_en.strip() or None
    if payload.preferred_locale is not None:
        updates.append("preferred_locale = :preferred_locale")
        params["preferred_locale"] = payload.preferred_locale
    if payload.theme_preference is not None:
        try:
            validated_theme = validate_theme_preference(payload.theme_preference)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        updates.append("theme_preference = :theme_preference")
        params["theme_preference"] = validated_theme

    if updates:
        updates.append("updated_at = NOW()")
        await db.execute(
            text(f"UPDATE users SET {', '.join(updates)} WHERE id = CAST(:uid AS uuid)"),
            params,
        )
        await db.commit()
        if payload.email:
            await register_global_user_directory_best_effort(
                tenant_id=tenant.tenant_id,
                identifiers=[payload.email],
            )

    return await _load_full_self_profile(db, current_user=current_user, tenant=tenant)



async def _resolve_tenant_avatar_auth(request: Request) -> tuple[TenantContext, AuthenticatedUser]:
    import inspect
    from fastapi.security import HTTPBearer
    from app.core.tenancy import get_tenant_sessionmaker

    tenant = await resolve_tenant(request)
    creds = await HTTPBearer(auto_error=False)(request)
    async with get_tenant_sessionmaker(tenant)() as db:
        sig = inspect.signature(get_current_user)
        available = {
            "request": request,
            "credentials": creds,
            "creds": creds,
            "tenant": tenant,
            "db": db,
            "session": db,
        }
        kwargs: dict[str, Any] = {}
        for name, param in sig.parameters.items():
            if name in available:
                kwargs[name] = available[name]
            elif param.default is not inspect.Parameter.empty and param.default.__class__.__name__ == "Depends":
                kwargs[name] = None
        current_user = await get_current_user(**kwargs)
    return tenant, current_user

@users_router.post("/me/avatar")
async def upload_self_avatar(
    request: Request,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    plat = await _resolve_platform_admin_row(request)
    if plat:
        row, ControlSessionLocal = plat
        from app.modules.auth.router import (
            MAX_AVATAR_BYTES,
            MEDIA_BASE_URL,
            MEDIA_ROOT,
            store_confined_media_asset,
        )
        try:
            public_url, path_obj, cleaned_old = store_confined_media_asset(
                media_root=MEDIA_ROOT,
                scope_prefix="platform",
                category="avatars",
                asset_prefix=f"avatar-{row['user_id'][:8]}",
                raw_bytes=raw_bytes,
                content_type=file.content_type or "",
                old_url=row.get("avatar_url"),
                allow_svg=False,
                allow_ico=False,
                max_bytes=MAX_AVATAR_BYTES,
                media_base_url=MEDIA_BASE_URL,
            )
            filename = path_obj.name if hasattr(path_obj, "name") else str(path_obj)
        except ValueError as exc:
            code = (
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
                if "exceeds maximum" in str(exc).lower()
                else status.HTTP_400_BAD_REQUEST
            )
            raise HTTPException(status_code=code, detail=str(exc)) from exc
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text("UPDATE platform_users SET avatar_url = :url, updated_at = NOW() WHERE id = CAST(:uid AS uuid)"),
                {"url": public_url, "uid": row["user_id"]},
            )
            await ctrl_db.commit()
        return {
            "status": "avatar_updated",
            "avatar_url": public_url,
            "filename": filename,
            "previous_avatar_cleaned": cleaned_old,
        }

    tenant, current_user = await _resolve_tenant_avatar_auth(request)
    try:
        public_url, filename, _path, cleaned_old = store_user_avatar_bytes(
            tenant_slug=tenant.slug,
            raw_bytes=raw_bytes,
            content_type=file.content_type,
            old_avatar_url=current_user.avatar_url,
        )
    except ValueError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "exceeds maximum" in str(exc).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    from app.core.tenancy import get_tenant_sessionmaker
    async with get_tenant_sessionmaker(tenant)() as db:
        await db.execute(
            text("UPDATE users SET avatar_url = :url, updated_at = NOW() WHERE id = CAST(:uid AS uuid)"),
            {"url": public_url, "uid": current_user.user_id},
        )
        await db.commit()
    return {
        "status": "avatar_updated",
        "avatar_url": public_url,
        "filename": filename,
        "previous_avatar_cleaned": cleaned_old,
    }


@users_router.delete("/me/avatar")
async def delete_self_avatar(request: Request) -> dict[str, Any]:
    plat = await _resolve_platform_admin_row(request)
    if plat:
        row, ControlSessionLocal = plat
        from app.modules.auth.router import MEDIA_BASE_URL, MEDIA_ROOT
        old_url = (row.get("avatar_url") or "").strip()
        deleted_file = False
        prefix = f"{MEDIA_BASE_URL.rstrip('/')}/platform/avatars/"
        if old_url.startswith(prefix):
            fname = Path(old_url[len(prefix):]).name
            target = (Path(MEDIA_ROOT) / "platform" / "avatars" / fname).resolve()
            avatars_dir = (Path(MEDIA_ROOT) / "platform" / "avatars").resolve()
            if target.parent == avatars_dir and target.is_file():
                target.unlink(missing_ok=True)
                deleted_file = True
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text("UPDATE platform_users SET avatar_url = NULL, updated_at = NOW() WHERE id = CAST(:uid AS uuid)"),
                {"uid": row["user_id"]},
            )
            await ctrl_db.commit()
        return {"status": "avatar_deleted", "avatar_url": None, "file_removed": deleted_file}

    tenant, current_user = await _resolve_tenant_avatar_auth(request)
    deleted_file = delete_stored_avatar_file(
        tenant_slug=tenant.slug,
        avatar_url=current_user.avatar_url,
    )
    from app.core.tenancy import get_tenant_sessionmaker
    async with get_tenant_sessionmaker(tenant)() as db:
        await db.execute(
            text("UPDATE users SET avatar_url = NULL, updated_at = NOW() WHERE id = CAST(:uid AS uuid)"),
            {"uid": current_user.user_id},
        )
        await db.commit()
    return {"status": "avatar_deleted", "avatar_url": None, "file_removed": deleted_file}


@users_router.delete("/me/avatar")
async def delete_self_avatar(
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    deleted_file = delete_stored_avatar_file(
        tenant_slug=tenant.slug,
        avatar_url=current_user.avatar_url,
    )
    await db.execute(
        text("UPDATE users SET avatar_url = NULL, updated_at = NOW() WHERE id = CAST(:uid AS uuid)"),
        {"uid": current_user.user_id},
    )
    await db.commit()
    return {
        "status": "avatar_deleted",
        "avatar_url": None,
        "file_removed": deleted_file,
    }


@users_router.post("/me/change-password")
async def self_change_password(
    payload: SelfChangePasswordPayload,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("SELECT password_hash FROM users WHERE id = CAST(:uid AS uuid) AND is_active = TRUE"),
            {"uid": current_user.user_id},
        )
    ).mappings().first()
    if not row or not verify_password(payload.current_password, row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )
    if payload.new_password == payload.current_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must differ from current password.",
        )
    try:
        validate_strong_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
    await set_pg_audit_actor(db, current_user.user_id, client_ip=client_ip)

    await db.execute(
        text(
            """
            UPDATE users
            SET password_hash = :ph,
                must_change_password = FALSE,
                password_changed_at = NOW(),
                updated_at = NOW()
            WHERE id = CAST(:uid AS uuid)
            """
        ),
        {"ph": hash_password(payload.new_password), "uid": current_user.user_id},
    )
    await db.execute(
        text(
            """
            INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, new_values)
            VALUES (CAST(:uid AS uuid), 'PASSWORD_CHANGED', 'users', CAST(:uid AS uuid), CAST(:meta AS jsonb))
            """
        ),
        {"uid": current_user.user_id, "meta": json.dumps({"must_change_password": False, "ip": client_ip})},
    )
    await db.commit()
    await revoke_all_user_refresh_tokens(tenant.tenant_id, current_user.user_id)
    return {
        "status": "password_changed",
        "must_change_password": False,
        "refresh_tokens_invalidated": True,
    }


@users_router.post("/me/recovery-code")
async def generate_self_recovery_code(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Generates a one-time printable Personal Recovery Key, storing ONLY its secure hash."""
    plaintext_key, key_hash = generate_personal_recovery_key(tenant.slug)
    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
    await set_pg_audit_actor(db, current_user.user_id, client_ip=client_ip)

    updated = (
        await db.execute(
            text(
                """
                UPDATE users
                SET recovery_code_hash = :rc_hash,
                    recovery_code_updated_at = NOW(),
                    updated_at = NOW()
                WHERE id = CAST(:uid AS uuid)
                RETURNING recovery_code_updated_at
                """
            ),
            {"rc_hash": key_hash, "uid": current_user.user_id},
        )
    ).mappings().one()

    await db.execute(
        text(
            """
            INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, new_values)
            VALUES (CAST(:uid AS uuid), 'RECOVERY_KEY_ROTATED', 'users', CAST(:uid AS uuid), CAST(:meta AS jsonb))
            """
        ),
        {"uid": current_user.user_id, "meta": json.dumps({"rotated": True, "ip": client_ip})},
    )
    await db.commit()
    return {
        "status": "recovery_code_generated",
        "recovery_code": plaintext_key,
        "has_recovery_code": True,
        "recovery_code_updated_at": _iso(updated["recovery_code_updated_at"]),
        "warning_en": "Save this recovery key now. It is shown only once and allows instant password reset without email.",
        "warning_ar": "احفظ مفتاح الاستعادة الآن في مكان آمن. يظهر مرة واحدة فقط ويمكّنك من استعادة كلمة المرور فوراً بدون الحاجة للبريد الإلكتروني.",
    }


# ------------------------------------------------------------------
# 3. Tenant Roles Catalog & Optional Tenant SMTP Settings
# ------------------------------------------------------------------
@users_router.get("/roles")
async def list_tenant_roles(
    include_disabled: bool = Query(default=False),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if not (
        has_permission(current_user.permissions, "users.read")
        or has_permission(current_user.permissions, "hr.staff.read")
        or has_permission(current_user.permissions, "roles.assign")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing permission to view roles.")

    overrides = tenant.workspace_policy_json if isinstance(tenant.workspace_policy_json, dict) else {}
    effective_modules = merge_effective_enabled_modules(
        tenant.institution_type,
        tenant.institution_sector,
        workspace_modules=tenant.enabled_modules if isinstance(tenant.enabled_modules, dict) else None,
        super_admin_overrides=overrides,
    )
    transport_enabled = bool(effective_modules.get("transport", True))

    rows = (
        await db.execute(
            text(
                """
                SELECT r.id::text AS id, r.code, r.name_en, r.name_ar, r.is_system,
                       COUNT(DISTINCT ura.user_id)::int AS user_count,
                       ARRAY_REMOVE(ARRAY_AGG(DISTINCT rp.permission_code), NULL) AS permissions
                FROM roles r
                LEFT JOIN user_role_assignments ura ON ura.role_id = r.id
                LEFT JOIN role_permissions rp ON rp.role_id = r.id
                GROUP BY r.id, r.code, r.name_en, r.name_ar, r.is_system
                ORDER BY
                    CASE r.code
                        WHEN 'SUPER_ADMIN' THEN 1
                        WHEN 'PRINCIPAL' THEN 2
                        WHEN 'REGISTRAR' THEN 3
                        WHEN 'FINANCE_MANAGER' THEN 4
                        WHEN 'ACCOUNTANT' THEN 5
                        WHEN 'HR_MANAGER' THEN 6
                        WHEN 'ACADEMIC_COORDINATOR' THEN 7
                        WHEN 'TEACHER' THEN 8
                        WHEN 'LIBRARIAN_STORE' THEN 9
                        WHEN 'LIBRARIAN' THEN 9
                        WHEN 'TRANSPORT_MANAGER' THEN 10
                        WHEN 'TRANSPORT_SUPERVISOR' THEN 10
                        WHEN 'MINISTRY_AUDITOR' THEN 11
                        WHEN 'PARENT' THEN 12
                        WHEN 'STUDENT' THEN 13
                        ELSE 99
                    END,
                    r.code
                """
            )
        )
    ).mappings().all()

    result = []
    for r in rows:
        code = str(r["code"] or "").upper()
        user_count = int(r["user_count"] or 0)
        is_transport_role = code in {"TRANSPORT_MANAGER", "TRANSPORT_SUPERVISOR"}
        module_enabled = transport_enabled if is_transport_role else True
        if is_transport_role and not transport_enabled and user_count == 0 and not include_disabled:
            continue
        adapted = adapt_role_metadata(code, r["name_en"], r["name_ar"], tenant.institution_type)
        result.append(
            {
                "id": r["id"],
                "code": code,
                "name_en": adapted["name_en"],
                "name_ar": adapted["name_ar"],
                "description_en": adapted["description_en"],
                "description_ar": adapted["description_ar"],
                "is_system": bool(r["is_system"]),
                "user_count": user_count,
                "module_enabled": module_enabled,
                "permissions": sorted(list(r["permissions"] or [])),
            }
        )
    return result


@users_router.get("/smtp-settings")
async def get_tenant_smtp_settings(
    _user: AuthenticatedUser = Depends(require_permission("users.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    from app.modules.communications.notification_engine import mask_secret

    row = (
        await db.execute(
            text(
                """
                SELECT host, port, username, password_encrypted,
                       from_email, from_name, use_tls, use_ssl, is_enabled,
                       last_tested_at, last_test_status, updated_at
                FROM tenant_smtp_settings
                WHERE singleton_key = 'default'
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    effective = await get_effective_smtp_config(db)
    platform_available = effective is not None and effective.get("source") == "platform"

    if not row:
        return {
            "host": "",
            "port": 587,
            "username": "",
            "has_password": False,
            "password_masked": None,
            "from_email": "",
            "from_name": "",
            "use_tls": True,
            "use_ssl": False,
            "is_enabled": False,
            "last_tested_at": None,
            "last_test_status": None,
            "effective_source": effective["source"] if effective else "none",
            "smtp_configured": effective is not None,
            "platform_smtp_fallback_available": platform_available,
        }

    has_pwd, pwd_masked = mask_secret(row["password_encrypted"])
    return {
        "host": row["host"] or "",
        "port": int(row["port"] or 587),
        "username": row["username"] or "",
        "has_password": has_pwd,
        "password_masked": pwd_masked,
        "from_email": row["from_email"] or "",
        "from_name": row["from_name"] or "",
        "use_tls": bool(row["use_tls"]),
        "use_ssl": bool(row["use_ssl"]),
        "is_enabled": bool(row["is_enabled"]),
        "last_tested_at": _iso(row["last_tested_at"]),
        "last_test_status": row["last_test_status"],
        "updated_at": _iso(row["updated_at"]),
        "effective_source": effective["source"] if effective else "none",
        "smtp_configured": effective is not None,
        "platform_smtp_fallback_available": platform_available,
    }


@users_router.put("/smtp-settings")
async def update_tenant_smtp_settings(
    payload: SmtpSettingsUpdatePayload,
    current_user: AuthenticatedUser = Depends(require_permission("users.update")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    clean_host = payload.host.strip()
    if payload.is_enabled or clean_host:
        try:
            clean_host = validate_smtp_host(clean_host)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    existing = (
        await db.execute(
            text("SELECT password_encrypted FROM tenant_smtp_settings WHERE singleton_key = 'default' LIMIT 1")
        )
    ).mappings().first()

    if payload.password is not None and payload.password.strip():
        encrypted_pwd = encrypt_secret(payload.password.strip())
    else:
        encrypted_pwd = existing["password_encrypted"] if existing else None

    await db.execute(
        text(
            """
            INSERT INTO tenant_smtp_settings (
                singleton_key, host, port, username, password_encrypted,
                from_email, from_name, use_tls, use_ssl, is_enabled,
                updated_by_user_id, updated_at
            )
            VALUES (
                'default', :host, :port, :username, :pwd_enc,
                :from_email, :from_name, :use_tls, :use_ssl, :is_enabled,
                CAST(:uid AS uuid), NOW()
            )
            ON CONFLICT (singleton_key)
            DO UPDATE SET
                host = EXCLUDED.host,
                port = EXCLUDED.port,
                username = EXCLUDED.username,
                password_encrypted = EXCLUDED.password_encrypted,
                from_email = EXCLUDED.from_email,
                from_name = EXCLUDED.from_name,
                use_tls = EXCLUDED.use_tls,
                use_ssl = EXCLUDED.use_ssl,
                is_enabled = EXCLUDED.is_enabled,
                updated_by_user_id = EXCLUDED.updated_by_user_id,
                updated_at = NOW()
            """
        ),
        {
            "host": clean_host,
            "port": payload.port,
            "username": (payload.username or "").strip() or None,
            "pwd_enc": encrypted_pwd,
            "from_email": (payload.from_email or "").strip() or None,
            "from_name": (payload.from_name or "").strip() or None,
            "use_tls": payload.use_tls,
            "use_ssl": payload.use_ssl,
            "is_enabled": payload.is_enabled and bool(clean_host),
            "uid": current_user.user_id,
        },
    )
    await db.commit()
    return await get_tenant_smtp_settings(_user=current_user, db=db)


@users_router.post("/smtp-settings/test")
async def test_tenant_smtp_settings(
    payload: SmtpTestPayload,
    current_user: AuthenticatedUser = Depends(require_permission("users.update")),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    recipient = (payload.recipient_email or current_user.email or "").strip()
    if not recipient or "@" not in recipient:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide a valid recipient_email to test SMTP delivery.",
        )

    brand_cfg = tenant.branding_config if isinstance(tenant.branding_config, dict) else {}
    inst_name = str(brand_cfg.get("brand_name_ar") or brand_cfg.get("brand_name_en") or tenant.slug)
    smtp_configured, sent, err = await send_smtp_email_best_effort(
        db,
        recipient=recipient,
        subject=f"SMTP Test — {inst_name}",
        body=(
            f"هذه رسالة اختبار ناجحة من إعدادات البريد الإلكتروني لمنشأة {inst_name}.\n"
            f"This is a successful SMTP test message from {inst_name}."
        ),
    )

    test_status = "OK" if sent else ("NOT_CONFIGURED" if not smtp_configured else "FAILED")
    await db.execute(
        text(
            """
            UPDATE tenant_smtp_settings
            SET last_tested_at = NOW(), last_test_status = :st, updated_at = NOW()
            WHERE singleton_key = 'default'
            """
        ),
        {"st": test_status},
    )
    await db.commit()

    if not smtp_configured:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="SMTP is not configured. Save host/credentials or use WhatsApp invite links & Personal Recovery Keys.",
        )
    if not sent:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"SMTP test failed: {err or 'Unable to reach SMTP server.'}",
        )
    return {
        "status": "sent",
        "recipient": recipient,
        "last_test_status": "OK",
    }


# ------------------------------------------------------------------
# 4. Tenant Admin User & Role Directory / Provisioning
# ------------------------------------------------------------------
@users_router.get("")
async def list_tenant_users(
    search: str | None = Query(default=None, max_length=120),
    role: str | None = Query(default=None, max_length=50),
    is_active: bool | None = Query(default=None),
    pending_setup: bool | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    _current_user: AuthenticatedUser = Depends(require_permission("users.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            text(
                """
                SELECT u.id::text AS id, u.username, u.email, u.phone,
                       u.full_name_en, u.full_name_ar,
                       u.job_title_ar, u.job_title_en, u.bio_ar, u.bio_en,
                       COALESCE(u.preferred_locale, 'ar') AS preferred_locale,
                       u.avatar_url, u.is_active,
                       COALESCE(u.must_change_password, FALSE) AS must_change_password,
                       (u.recovery_code_hash IS NOT NULL AND u.recovery_code_hash <> '') AS has_recovery_code,
                       u.last_login_at, u.password_changed_at, u.created_at,
                       ARRAY_REMOVE(ARRAY_AGG(DISTINCT r.code), NULL) AS role_codes,
                       ARRAY_REMOVE(ARRAY_AGG(DISTINCT ura.campus_id::text), NULL) AS campus_ids,
                       (SELECT sp.employee_code FROM staff_profiles sp WHERE sp.user_id = u.id LIMIT 1) AS employee_code,
                       (SELECT s.admission_no FROM students s WHERE s.user_id = u.id LIMIT 1) AS admission_no
                FROM users u
                LEFT JOIN user_role_assignments ura ON ura.user_id = u.id
                LEFT JOIN roles r ON r.id = ura.role_id
                GROUP BY u.id
                ORDER BY u.is_active DESC, u.created_at DESC
                """
            )
        )
    ).mappings().all()

    all_items: list[dict[str, Any]] = []
    for r in rows:
        role_codes = sorted(list(r["role_codes"] or []))
        pending = bool(r["must_change_password"]) or r["last_login_at"] is None
        all_items.append(
            {
                "id": r["id"],
                "username": r["username"],
                "email": r["email"],
                "phone": r["phone"],
                "full_name_en": r["full_name_en"],
                "full_name_ar": r["full_name_ar"],
                "job_title_ar": r["job_title_ar"],
                "job_title_en": r["job_title_en"],
                "bio_ar": r["bio_ar"],
                "bio_en": r["bio_en"],
                "preferred_locale": r["preferred_locale"],
                "avatar_url": r["avatar_url"],
                "is_active": bool(r["is_active"]),
                "must_change_password": bool(r["must_change_password"]),
                "pending_password_setup": pending,
                "has_recovery_code": bool(r["has_recovery_code"]),
                "last_login_at": _iso(r["last_login_at"]),
                "password_changed_at": _iso(r["password_changed_at"]),
                "created_at": _iso(r["created_at"]),
                "role_codes": role_codes,
                "campus_ids": list(r["campus_ids"] or []),
                "employee_code": r["employee_code"],
                "admission_no": r["admission_no"],
            }
        )

    # Summary KPIs across full directory
    summary = {
        "total_users": len(all_items),
        "active_users": sum(1 for u in all_items if u["is_active"]),
        "inactive_users": sum(1 for u in all_items if not u["is_active"]),
        "admins_finance_registrars": sum(
            1 for u in all_items if bool(set(u["role_codes"]) & ADMIN_FINANCE_REGISTRAR_ROLES)
        ),
        "faculty_teachers": sum(
            1 for u in all_items if bool(set(u["role_codes"]) & FACULTY_TEACHER_ROLES)
        ),
        "pending_password_setup": sum(
            1 for u in all_items if u["is_active"] and u["pending_password_setup"]
        ),
    }

    # Apply query filters
    filtered = all_items
    if search and search.strip():
        q = search.strip().lower()
        filtered = [
            u
            for u in filtered
            if q in (u["full_name_ar"] or "").lower()
            or q in (u["full_name_en"] or "").lower()
            or q in (u["email"] or "").lower()
            or q in (u["phone"] or "").lower()
            or q in (u["username"] or "").lower()
            or q in (u["job_title_ar"] or "").lower()
            or q in (u["job_title_en"] or "").lower()
        ]
    if role and role.strip():
        rc = role.strip().upper()
        filtered = [u for u in filtered if rc in u["role_codes"]]
    if is_active is not None:
        filtered = [u for u in filtered if u["is_active"] is is_active]
    if pending_setup is not None:
        filtered = [u for u in filtered if u["pending_password_setup"] is pending_setup]

    smtp_cfg = await get_effective_smtp_config(db)
    return {
        "items": filtered,
        "total": len(filtered),
        "summary": summary,
        "smtp_configured": smtp_cfg is not None,
        "institution_type": tenant.institution_type,
    }


@users_router.post("", status_code=status.HTTP_201_CREATED)
async def admin_create_user(
    payload: AdminCreateUserPayload,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("users.create")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    clean_email = payload.email.strip().lower() if payload.email else None
    clean_phone = payload.phone.strip() if payload.phone and payload.phone.strip() else None
    if not clean_email and not clean_phone and not payload.username:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide at least an email, phone, or username.",
        )

    if clean_email:
        dup = (
            await db.execute(text("SELECT id FROM users WHERE LOWER(email) = :em LIMIT 1"), {"em": clean_email})
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A user with this email already exists.")
    if clean_phone:
        dup = (
            await db.execute(text("SELECT id FROM users WHERE phone = :ph LIMIT 1"), {"ph": clean_phone})
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A user with this phone already exists.")

    if payload.username and payload.username.strip():
        clean_username = payload.username.strip().lower()
        dup = (
            await db.execute(text("SELECT id FROM users WHERE LOWER(username) = :un LIMIT 1"), {"un": clean_username})
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username is already taken.")
    else:
        base_part = (clean_email.split("@")[0] if clean_email else (clean_phone or "user"))[:24]
        base_part = "".join(ch for ch in base_part.lower() if ch.isalnum() or ch in "._-") or "user"
        clean_username = f"{base_part}_{secrets.token_hex(3)}"

    if payload.initial_password:
        try:
            validate_strong_password(payload.initial_password)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        raw_pwd = payload.initial_password
        must_change = bool(payload.must_change_password)
    else:
        raw_pwd = f"Tmp#{secrets.token_urlsafe(12)}9A!"
        must_change = True

    row = (
        await db.execute(
            text(
                """
                INSERT INTO users (
                    username, email, phone, password_hash,
                    full_name_en, full_name_ar,
                    job_title_ar, job_title_en, bio_ar, bio_en,
                    preferred_locale, is_active, must_change_password
                )
                VALUES (
                    :un, :em, :ph, :pw,
                    :fen, :far,
                    :jtar, :jten, :bar, :ben,
                    :loc, :active, :must_chg
                )
                RETURNING id::text AS id, username, email, phone,
                          full_name_en, full_name_ar, job_title_ar, job_title_en,
                          bio_ar, bio_en, preferred_locale, avatar_url,
                          is_active, must_change_password, created_at
                """
            ),
            {
                "un": clean_username,
                "em": clean_email,
                "ph": clean_phone,
                "pw": hash_password(raw_pwd),
                "fen": payload.full_name_en.strip(),
                "far": payload.full_name_ar.strip(),
                "jtar": (payload.job_title_ar or "").strip() or None,
                "jten": (payload.job_title_en or "").strip() or None,
                "bar": (payload.bio_ar or "").strip() or None,
                "ben": (payload.bio_en or "").strip() or None,
                "loc": payload.preferred_locale,
                "active": payload.is_active,
                "must_chg": must_change,
            },
        )
    ).mappings().one()

    assigned_roles = await _assign_user_roles(
        db,
        user_id=row["id"],
        role_codes=payload.role_codes,
        campus_ids=payload.campus_ids,
    )

    invite_info: dict[str, Any] | None = None
    if payload.generate_invite_link and not payload.initial_password:
        client_ip = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or (request.client.host if request.client else None)
        )
        invite_info = await issue_user_password_token(
            db,
            tenant,
            user_id=row["id"],
            full_name_ar=row["full_name_ar"],
            full_name_en=row["full_name_en"],
            email=row["email"],
            phone=row["phone"],
            preferred_locale=row["preferred_locale"],
            purpose="ADMIN_INVITE",
            ttl_minutes=72 * 60,  # 72 hours
            created_by_user_id=current_user.user_id,
            channel="LINK",
            requested_ip=client_ip,
            dispatch_email=True,
        )

    await db.commit()
    await register_global_user_directory_best_effort(
        tenant_id=tenant.tenant_id,
        identifiers=[clean_email, clean_phone],
    )

    resp: dict[str, Any] = {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"],
        "phone": row["phone"],
        "full_name_en": row["full_name_en"],
        "full_name_ar": row["full_name_ar"],
        "job_title_ar": row["job_title_ar"],
        "job_title_en": row["job_title_en"],
        "bio_ar": row["bio_ar"],
        "bio_en": row["bio_en"],
        "preferred_locale": row["preferred_locale"],
        "avatar_url": row["avatar_url"],
        "is_active": bool(row["is_active"]),
        "must_change_password": bool(row["must_change_password"]),
        "role_codes": assigned_roles,
        "created_at": _iso(row["created_at"]),
    }
    if invite_info:
        resp["invite"] = {
            "reset_url": invite_info["reset_url"],
            "whatsapp_url": invite_info["whatsapp_url"],
            "expires_at": invite_info["expires_at"],
            "expires_in_minutes": invite_info["expires_in_minutes"],
            "purpose": invite_info["purpose"],
            "smtp_configured": invite_info["smtp_configured"],
            "email_dispatched": invite_info["email_dispatched"],
        }
        resp["invite_url"] = invite_info["reset_url"]
        resp["whatsapp_url"] = invite_info["whatsapp_url"]
    return resp


@users_router.patch("/{user_id}")
async def admin_update_user(
    user_id: UUID,
    payload: AdminUpdateUserPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("users.update")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    uid_str = str(user_id)
    existing = (
        await db.execute(
            text("SELECT id::text AS id, email, phone, is_active FROM users WHERE id = CAST(:uid AS uuid) LIMIT 1"),
            {"uid": uid_str},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    if payload.is_active is False and uid_str == current_user.user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot deactivate your own active administrator account.",
        )

    updates: list[str] = []
    params: dict[str, Any] = {"uid": uid_str}

    if payload.full_name_en is not None:
        updates.append("full_name_en = :fen")
        params["fen"] = payload.full_name_en.strip()
    if payload.full_name_ar is not None:
        updates.append("full_name_ar = :far")
        params["far"] = payload.full_name_ar.strip()
    if payload.email is not None:
        clean_em = payload.email.strip().lower()
        dup = (
            await db.execute(
                text("SELECT id FROM users WHERE LOWER(email) = :em AND id <> CAST(:uid AS uuid) LIMIT 1"),
                {"em": clean_em, "uid": uid_str},
            )
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already belongs to another user.")
        updates.append("email = :em")
        params["em"] = clean_em
    if payload.phone is not None:
        clean_ph = payload.phone.strip() or None
        if clean_ph:
            dup = (
                await db.execute(
                    text("SELECT id FROM users WHERE phone = :ph AND id <> CAST(:uid AS uuid) LIMIT 1"),
                    {"ph": clean_ph, "uid": uid_str},
                )
            ).scalar_one_or_none()
            if dup:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Phone already belongs to another user.")
        updates.append("phone = :ph")
        params["ph"] = clean_ph
    if payload.job_title_ar is not None:
        updates.append("job_title_ar = :jtar")
        params["jtar"] = payload.job_title_ar.strip() or None
    if payload.job_title_en is not None:
        updates.append("job_title_en = :jten")
        params["jten"] = payload.job_title_en.strip() or None
    if payload.bio_ar is not None:
        updates.append("bio_ar = :bar")
        params["bar"] = payload.bio_ar.strip() or None
    if payload.bio_en is not None:
        updates.append("bio_en = :ben")
        params["ben"] = payload.bio_en.strip() or None
    if payload.preferred_locale is not None:
        updates.append("preferred_locale = :loc")
        params["loc"] = payload.preferred_locale
    if payload.is_active is not None:
        updates.append("is_active = :active")
        params["active"] = payload.is_active
    if payload.must_change_password is not None:
        updates.append("must_change_password = :mcp")
        params["mcp"] = payload.must_change_password

    if updates:
        updates.append("updated_at = NOW()")
        await db.execute(
            text(f"UPDATE users SET {', '.join(updates)} WHERE id = CAST(:uid AS uuid)"),
            params,
        )

    if payload.role_codes is not None:
        if not has_permission(current_user.permissions, "roles.assign"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing required permission: roles.assign")
        if uid_str == current_user.user_id and "SUPER_ADMIN" in current_user.roles:
            normalized = {c.strip().upper() for c in payload.role_codes}
            if "SUPER_ADMIN" not in normalized:
                other_sa = int(
                    (
                        await db.execute(
                            text(
                                """
                                SELECT COUNT(DISTINCT ura.user_id)
                                FROM user_role_assignments ura
                                JOIN roles r ON r.id = ura.role_id
                                JOIN users u ON u.id = ura.user_id
                                WHERE r.code = 'SUPER_ADMIN' AND u.is_active = TRUE AND u.id <> CAST(:uid AS uuid)
                                """
                            ),
                            {"uid": uid_str},
                        )
                    ).scalar_one()
                    or 0
                )
                if other_sa == 0:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Cannot remove SUPER_ADMIN from the only active Super Admin.",
                    )
        await _assign_user_roles(
            db,
            user_id=uid_str,
            role_codes=payload.role_codes,
            campus_ids=payload.campus_ids,
        )

    updated = (
        await db.execute(
            text(
                """
                SELECT u.id::text AS id, u.username, u.email, u.phone,
                       u.full_name_en, u.full_name_ar, u.job_title_ar, u.job_title_en,
                       u.bio_ar, u.bio_en, u.preferred_locale, u.avatar_url,
                       u.is_active, COALESCE(u.must_change_password, FALSE) AS must_change_password,
                       u.last_login_at, u.password_changed_at,
                       ARRAY_REMOVE(ARRAY_AGG(DISTINCT r.code), NULL) AS role_codes
                FROM users u
                LEFT JOIN user_role_assignments ura ON ura.user_id = u.id
                LEFT JOIN roles r ON r.id = ura.role_id
                WHERE u.id = CAST(:uid AS uuid)
                GROUP BY u.id
                """
            ),
            {"uid": uid_str},
        )
    ).mappings().one()
    if payload.is_active is False:
        from app.modules.facilities_security.facilities_security_router import (
            revoke_active_passes_for_subject,
        )
        await revoke_active_passes_for_subject(db, user_id=uid_str, reason="USER_DEACTIVATED")
    await db.commit()

    if payload.is_active is False:
        await revoke_all_user_refresh_tokens(tenant.tenant_id, uid_str)
    if payload.email or payload.phone:
        await register_global_user_directory_best_effort(
            tenant_id=tenant.tenant_id,
            identifiers=[updated["email"], updated["phone"]],
        )

    return {
        "id": updated["id"],
        "username": updated["username"],
        "email": updated["email"],
        "phone": updated["phone"],
        "full_name_en": updated["full_name_en"],
        "full_name_ar": updated["full_name_ar"],
        "job_title_ar": updated["job_title_ar"],
        "job_title_en": updated["job_title_en"],
        "bio_ar": updated["bio_ar"],
        "bio_en": updated["bio_en"],
        "preferred_locale": updated["preferred_locale"],
        "avatar_url": updated["avatar_url"],
        "is_active": bool(updated["is_active"]),
        "must_change_password": bool(updated["must_change_password"]),
        "last_login_at": _iso(updated["last_login_at"]),
        "password_changed_at": _iso(updated["password_changed_at"]),
        "role_codes": sorted(list(updated["role_codes"] or [])),
    }


@users_router.post("/{user_id}/avatar")
async def admin_upload_user_avatar(
    user_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    _current_user: AuthenticatedUser = Depends(require_permission("users.update")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    uid_str = str(user_id)
    row = (
        await db.execute(
            text("SELECT id::text AS id, avatar_url FROM users WHERE id = CAST(:uid AS uuid) LIMIT 1"),
            {"uid": uid_str},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    raw_bytes = await file.read()
    try:
        public_url, filename, _path, cleaned_old = store_user_avatar_bytes(
            tenant_slug=tenant.slug,
            raw_bytes=raw_bytes,
            content_type=file.content_type,
            old_avatar_url=row["avatar_url"],
        )
    except ValueError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "exceeds maximum" in str(exc).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    await db.execute(
        text("UPDATE users SET avatar_url = :url, updated_at = NOW() WHERE id = CAST(:uid AS uuid)"),
        {"url": public_url, "uid": uid_str},
    )
    await db.commit()
    return {
        "status": "avatar_updated",
        "user_id": uid_str,
        "avatar_url": public_url,
        "filename": filename,
        "previous_avatar_cleaned": cleaned_old,
    }


@users_router.delete("/{user_id}/avatar")
async def admin_delete_user_avatar(
    user_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    _current_user: AuthenticatedUser = Depends(require_permission("users.update")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    uid_str = str(user_id)
    row = (
        await db.execute(
            text("SELECT id::text AS id, avatar_url FROM users WHERE id = CAST(:uid AS uuid) LIMIT 1"),
            {"uid": uid_str},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    removed = delete_stored_avatar_file(tenant_slug=tenant.slug, avatar_url=row["avatar_url"])
    await db.execute(
        text("UPDATE users SET avatar_url = NULL, updated_at = NOW() WHERE id = CAST(:uid AS uuid)"),
        {"uid": uid_str},
    )
    await db.commit()
    return {"status": "avatar_deleted", "user_id": uid_str, "avatar_url": None, "file_removed": removed}


@users_router.post("/{user_id}/issue-password-reset")
async def admin_issue_password_reset_link(
    user_id: UUID,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("users.reset_password")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Generates a fresh 60-minute one-time reset link for instant Copy/WhatsApp + optional SMTP email."""
    uid_str = str(user_id)
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, email, phone, full_name_en, full_name_ar,
                       preferred_locale, is_active
                FROM users
                WHERE id = CAST(:uid AS uuid)
                LIMIT 1
                """
            ),
            {"uid": uid_str},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if not row["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot issue password reset link for an inactive user.",
        )

    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
    info = await issue_user_password_token(
        db,
        tenant,
        user_id=row["id"],
        full_name_ar=row["full_name_ar"],
        full_name_en=row["full_name_en"],
        email=row["email"],
        phone=row["phone"],
        preferred_locale=row["preferred_locale"],
        purpose="ADMIN_RESET",
        ttl_minutes=60,
        created_by_user_id=current_user.user_id,
        channel="LINK",
        requested_ip=client_ip,
        dispatch_email=True,
    )
    await db.commit()
    return {
        "user_id": row["id"],
        "purpose": info["purpose"],
        "reset_url": info["reset_url"],
        "whatsapp_url": info["whatsapp_url"],
        "expires_at": info["expires_at"],
        "expires_in_minutes": info["expires_in_minutes"],
        "smtp_configured": info["smtp_configured"],
        "email_dispatched": info["email_dispatched"],
        "email_error": info["email_error"],
    }
