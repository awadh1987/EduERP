"""Tenant Authentication, Token Refresh, Password Reset & User Profile Router."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import AliasChoices, BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    ACCESS_COOKIE_NAME,
    ACCESS_TOKEN_EXPIRE_MINUTES,
    PASSWORD_RESET_EXPIRE_MINUTES,
    REFRESH_COOKIE_NAME,
    AuthenticatedUser,
    create_access_token,
    create_refresh_token,
    decode_jwt_token,
    get_current_user,
    hash_password,
    is_token_revoked,
    is_user_token_invalidated_by_password_change,
    load_user_rbac_context,
    revoke_all_user_refresh_tokens,
    revoke_token_jti,
    set_pg_audit_actor,
    should_use_secure_cookies,
    verify_cookie_csrf,
    verify_password,
)
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    build_tenant_db_uri,
    decrypt_secret,
    get_tenant_db,
    get_tenant_sessionmaker,
    redis_client,
    resolve_tenant,
    settings,
)
from app.modules.auth.password_policy import (
    DEFAULT_THEME_PREFERENCE,
    DISCOVER_LOGIN_RATE_LIMIT_MAX,
    DISCOVER_LOGIN_RATE_WINDOW_SECONDS,
    FORGOT_PASSWORD_RATE_LIMIT_MAX,
    FORGOT_PASSWORD_RATE_WINDOW_SECONDS,
    LOGIN_RATE_LIMIT_MAX,
    LOGIN_RATE_WINDOW_SECONDS,
    PASSWORD_RESET_TTL_MINUTES,
    RESET_OTP_RATE_LIMIT_MAX,
    RESET_OTP_RATE_WINDOW_SECONDS,
    SlidingWindowRateLimiter,
    build_bilingual_reset_notification,
    build_generic_forgot_password_response,
    check_redis_rate_limit,
    generate_reset_token_and_otp,
    hash_reset_secret,
    validate_strong_password,
    validate_theme_preference,
)
from app.modules.branding.asset_security import (
    MAX_AVATAR_BYTES,
    store_confined_media_asset,
)
from app.modules.users.service import (
    build_whatsapp_share_url,
    generate_personal_recovery_key,
    get_effective_smtp_config,
    send_smtp_email_best_effort,
    verify_personal_recovery_key,
)

auth_router = APIRouter(prefix="/api/v1/auth", tags=["Authentication & Profile"])

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")
_forgot_password_limiter = SlidingWindowRateLimiter(
    max_requests=FORGOT_PASSWORD_RATE_LIMIT_MAX,
    window_seconds=FORGOT_PASSWORD_RATE_WINDOW_SECONDS,
)
_login_limiter = SlidingWindowRateLimiter(
    max_requests=LOGIN_RATE_LIMIT_MAX,
    window_seconds=LOGIN_RATE_WINDOW_SECONDS,
)
_discover_login_limiter = SlidingWindowRateLimiter(
    max_requests=DISCOVER_LOGIN_RATE_LIMIT_MAX,
    window_seconds=DISCOVER_LOGIN_RATE_WINDOW_SECONDS,
)
_reset_otp_limiter = SlidingWindowRateLimiter(
    max_requests=RESET_OTP_RATE_LIMIT_MAX,
    window_seconds=RESET_OTP_RATE_WINDOW_SECONDS,
)


def _extract_client_ip(request: Request) -> str:
    """Returns trusted client IP preferring Nginx X-Real-IP over spoofable X-Forwarded-For[0]."""
    real_ip = (request.headers.get("X-Real-IP") or "").strip()
    if real_ip:
        return real_ip
    if request.client and request.client.host:
        return request.client.host
    xff = (request.headers.get("X-Forwarded-For") or "").strip()
    if xff:
        return xff.split(",")[-1].strip()
    return "unknown"


# ------------------------------------------------------------------
# Request / Response Schemas
# ------------------------------------------------------------------
class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=2, max_length=255, description="Username, email, phone, or University Academic ID")
    password: str = Field(..., min_length=1, max_length=256)
    role: str | None = Field(
        default=None,
        max_length=40,
        description="Optional portal role assertion (STUDENT, TEACHER/INSTRUCTOR, ADMIN/SUPERVISOR)",
    )


class CompleteFirstLoginPasswordPayload(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


class RefreshTokenRequest(BaseModel):
    refresh_token: str | None = Field(default=None, min_length=20)


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


class PasswordResetRequestPayload(BaseModel):
    identifier: str = Field(
        ...,
        min_length=3,
        max_length=255,
        validation_alias=AliasChoices("identifier", "email"),
        description="Email, phone, or username",
    )
    preferred_channel: Literal["EMAIL", "WHATSAPP", "SMS"] = "EMAIL"


class PasswordResetConfirmPayload(BaseModel):
    reset_token: str = Field(..., min_length=16, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=128)


class ProfileUpdatePayload(BaseModel):
    full_name_en: str | None = Field(
        default=None,
        min_length=2,
        max_length=255,
        validation_alias=AliasChoices("full_name_en", "display_name"),
    )
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    preferred_locale: Literal["ar", "en"] | None = Field(
        default=None,
        validation_alias=AliasChoices("preferred_locale", "locale"),
    )
    theme_preference: str | None = Field(default=None, min_length=3, max_length=40)


class ChangePasswordPayload(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=128)


class ResetPasswordPayload(BaseModel):
    reset_token: str | None = Field(
        default=None,
        min_length=6,
        max_length=256,
        validation_alias=AliasChoices("reset_token", "token"),
    )
    otp_code: str | None = Field(default=None, min_length=6, max_length=12)
    recovery_code: str | None = Field(default=None, min_length=8, max_length=64)
    identifier: str | None = Field(default=None, min_length=3, max_length=255)
    new_password: str = Field(..., min_length=8, max_length=128)


class RecoveryCodeResetPayload(BaseModel):
    identifier: str = Field(
        ...,
        min_length=3,
        max_length=255,
        validation_alias=AliasChoices("identifier", "email"),
    )
    recovery_code: str = Field(..., min_length=8, max_length=64)
    new_password: str = Field(..., min_length=8, max_length=128)


class HandoffExchangeRequest(BaseModel):
    handoff_token: str = Field(..., min_length=20, max_length=256)


def _tenant_public_base_url(slug: str, custom_domain: str | None = None) -> str:
    if custom_domain and custom_domain.strip():
        return f"https://{custom_domain.strip().lower()}"
    base = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower().lstrip(".")
    if base == "erpdomain.com":
        base = "edu-ye.online"
    return f"https://{slug.strip().lower()}.{base}"


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _serialize_user_summary(user: AuthenticatedUser) -> dict[str, Any]:
    return {
        "user_id": user.user_id,
        "tenant_id": user.tenant_id,
        "username": user.username,
        "email": user.email,
        "phone": user.phone,
        "full_name_en": user.full_name_en,
        "full_name_ar": user.full_name_ar,
        "preferred_locale": user.preferred_locale,
        "avatar_url": user.avatar_url,
        "theme_preference": user.theme_preference or DEFAULT_THEME_PREFERENCE,
        "password_changed_at": user.password_changed_at,
        "must_change_password": bool(user.must_change_password),
        "roles": user.roles,
        "campus_ids": user.campus_ids,
        "has_all_campus_access": user.has_all_campus_access,
        "permissions": user.permissions,
    }


def _set_auth_cookies(
    response: Response,
    request: Request,
    *,
    access_token: str,
    access_ttl: int,
    refresh_token: str,
    refresh_ttl: int,
) -> None:
    secure_flag = should_use_secure_cookies(request)
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        max_age=access_ttl,
        httponly=True,
        secure=secure_flag,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=refresh_ttl,
        httponly=True,
        secure=secure_flag,
        samesite="lax",
        path="/api/v1/auth",
    )


def _clear_auth_cookies(response: Response, request: Request) -> None:
    secure_flag = should_use_secure_cookies(request)
    response.delete_cookie(
        key=ACCESS_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=secure_flag,
        samesite="lax",
    )
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path="/api/v1/auth",
        httponly=True,
        secure=secure_flag,
        samesite="lax",
    )


# ------------------------------------------------------------------
# Authentication Endpoints
# ------------------------------------------------------------------
@auth_router.post("/login")
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Authenticates a tenant user (email, username, phone, or University Academic ID) and issues JWT tokens."""
    identifier = payload.identifier.strip()
    client_ip = _extract_client_ip(request)
    allowed_login, _ = await check_redis_rate_limit(
        redis_client,
        f"login:{tenant.tenant_id}:{client_ip}:{identifier.lower()}",
        LOGIN_RATE_LIMIT_MAX,
        LOGIN_RATE_WINDOW_SECONDS,
        fallback_limiter=_login_limiter,
    )
    if not allowed_login:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please wait a few minutes before trying again.",
        )
    row = (
        await db.execute(
            text(
                """
                SELECT u.id::text AS id, u.password_hash, u.is_active
                FROM users u
                WHERE LOWER(u.username) = LOWER(:ident)
                   OR LOWER(u.email) = LOWER(:ident)
                   OR u.phone = :ident
                   OR EXISTS (
                       SELECT 1 FROM students s
                       WHERE s.user_id = u.id
                         AND LOWER(s.admission_no) = LOWER(:ident)
                   )
                LIMIT 1
                """
            ),
            {"ident": identifier},
        )
    ).mappings().first()

    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not row["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled. Contact institution administration.",
        )

    user = await load_user_rbac_context(db, user_id=row["id"], tenant_id=tenant.tenant_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User context unavailable.")

    if payload.role and payload.role.strip():
        requested_role = payload.role.strip().upper()
        user_roles_set = {r.upper() for r in user.roles}
        admin_roles_set = {
            "SUPER_ADMIN",
            "PRINCIPAL",
            "REGISTRAR",
            "FINANCE_MANAGER",
            "ACCOUNTANT",
            "HR_MANAGER",
            "MINISTRY_AUDITOR",
        }
        role_ok = False
        if requested_role == "STUDENT":
            role_ok = "STUDENT" in user_roles_set
        elif requested_role in {"TEACHER", "INSTRUCTOR", "FACULTY"}:
            role_ok = "TEACHER" in user_roles_set
        elif requested_role in {"ADMIN", "SUPERVISOR"}:
            role_ok = bool(user_roles_set & admin_roles_set)
        else:
            role_ok = requested_role in user_roles_set

        if not role_ok:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "ROLE_MISMATCH",
                    "message_ar": "نوع الحساب المختار لا يتطابق مع صلاحيات هذا الحساب.",
                    "message_en": "Selected account role does not match this user's assigned role.",
                },
            )

    client_ip = _extract_client_ip(request)
    await set_pg_audit_actor(db, user.user_id, client_ip=client_ip)

    await db.execute(
        text("UPDATE users SET last_login_at = NOW(), updated_at = NOW() WHERE id = CAST(:uid AS uuid)"),
        {"uid": user.user_id},
    )

    access_token, _access_jti, access_ttl = create_access_token(
        tenant_id=tenant.tenant_id,
        user_id=user.user_id,
        campus_ids=user.campus_ids,
        roles=user.roles,
        locale=user.preferred_locale,
        extra_claims={"tenant_slug": tenant.slug, "must_change_password": bool(user.must_change_password)},
    )
    refresh_token, _refresh_jti, refresh_ttl = create_refresh_token(
        tenant_id=tenant.tenant_id,
        user_id=user.user_id,
        campus_ids=user.campus_ids,
        roles=user.roles,
        locale=user.preferred_locale,
        extra_claims={"tenant_slug": tenant.slug},
    )

    _set_auth_cookies(
        response,
        request,
        access_token=access_token,
        access_ttl=access_ttl,
        refresh_token=refresh_token,
        refresh_ttl=refresh_ttl,
    )

    tenant_base = _tenant_public_base_url(tenant.slug, tenant.custom_domain)
    return {
        "token_type": "bearer",
        "access_token": access_token,
        "expires_in": access_ttl,
        "refresh_token": refresh_token,
        "refresh_expires_in": refresh_ttl,
        "tenant_slug": tenant.slug,
        "tenant_url": tenant_base,
        "dashboard_url": f"{tenant_base}/dashboard",
        "portal_url": f"{tenant_base}/portal",
        "must_change_password": bool(user.must_change_password),
        "user": _serialize_user_summary(user),
    }


@auth_router.post("/complete-first-login-password")
async def complete_first_login_password(
    payload: CompleteFirstLoginPasswordPayload,
    request: Request,
    response: Response,
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Completes forced first-login password setup for newly provisioned Academic-ID accounts."""
    row = (
        await db.execute(
            text(
                """
                SELECT password_hash, COALESCE(must_change_password, FALSE) AS must_change_password
                FROM users
                WHERE id = CAST(:uid AS uuid) AND is_active = TRUE
                """
            ),
            {"uid": current_user.user_id},
        )
    ).mappings().first()

    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active user not found.")

    if verify_password(payload.new_password, row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New personal password must differ from your initial activation credential.",
        )

    try:
        validate_strong_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    client_ip = _extract_client_ip(request)
    await set_pg_audit_actor(db, current_user.user_id, client_ip=client_ip)

    await db.execute(
        text(
            """
            UPDATE users
            SET password_hash = :pwd_hash,
                must_change_password = FALSE,
                password_changed_at = NOW(),
                updated_at = NOW()
            WHERE id = CAST(:uid AS uuid)
            """
        ),
        {
            "pwd_hash": hash_password(payload.new_password),
            "uid": current_user.user_id,
        },
    )

    await db.execute(
        text(
            """
            INSERT INTO audit_logs (
                actor_user_id, action, entity_table, entity_id, new_values
            )
            VALUES (
                CAST(:uid AS uuid), 'PASSWORD_ACTIVATED', 'users', CAST(:uid AS uuid),
                CAST(:meta AS jsonb)
            )
            """
        ),
        {
            "uid": current_user.user_id,
            "meta": json.dumps({"must_change_password": False, "ip": client_ip}),
        },
    )

    updated_user = await load_user_rbac_context(db, user_id=current_user.user_id, tenant_id=tenant.tenant_id)
    assert updated_user is not None

    if updated_user is not None:
        # SCH-HIGH-006: Revoke prior access JTI and pre-activation refresh tokens.
        if current_user.token_jti:
            await revoke_token_jti(tenant.tenant_id, current_user.token_jti, max(ACCESS_TOKEN_EXPIRE_MINUTES * 60, 60))
        await revoke_all_user_refresh_tokens(tenant.tenant_id, current_user.user_id)

    access_token, _ajti, access_ttl = create_access_token(
        tenant_id=tenant.tenant_id,
        user_id=updated_user.user_id,
        campus_ids=updated_user.campus_ids,
        roles=updated_user.roles,
        locale=updated_user.preferred_locale,
        extra_claims={"tenant_slug": tenant.slug, "must_change_password": False},
    )
    refresh_token, _rjti, refresh_ttl = create_refresh_token(
        tenant_id=tenant.tenant_id,
        user_id=updated_user.user_id,
        campus_ids=updated_user.campus_ids,
        roles=updated_user.roles,
        locale=updated_user.preferred_locale,
        extra_claims={"tenant_slug": tenant.slug},
    )
    _set_auth_cookies(
        response,
        request,
        access_token=access_token,
        access_ttl=access_ttl,
        refresh_token=refresh_token,
        refresh_ttl=refresh_ttl,
    )

    return {
        "status": "password_activated",
        "must_change_password": False,
        "token_type": "bearer",
        "access_token": access_token,
        "expires_in": access_ttl,
        "refresh_token": refresh_token,
        "refresh_expires_in": refresh_ttl,
        "user": _serialize_user_summary(updated_user),
    }


@auth_router.post("/discover-login")
async def discover_and_login_from_root(
    payload: LoginRequest,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    """Root-domain tenant discovery login via global_user_directory with cross-subdomain handoff."""
    identifier = payload.identifier.strip()
    ident_lower = identifier.lower()
    client_ip = _extract_client_ip(request)
    allowed_disc, _ = await check_redis_rate_limit(
        redis_client,
        f"discover_login:{client_ip}",
        DISCOVER_LOGIN_RATE_LIMIT_MAX,
        DISCOVER_LOGIN_RATE_WINDOW_SECONDS,
        fallback_limiter=_discover_login_limiter,
    )
    if not allowed_disc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many sign-in discovery attempts. Please wait a few minutes.",
        )
    base_domain = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower().lstrip(".")
    if base_domain == "erpdomain.com":
        base_domain = "edu-ye.online"

    async with ControlSessionLocal() as ctrl_db:
        # 1. Check Control Plane Platform Super Admins first
        plat_user = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, email, password_hash, full_name_en, full_name_ar, is_active
                    FROM platform_users
                    WHERE LOWER(email) = :ident
                    LIMIT 1
                    """
                ),
                {"ident": ident_lower},
            )
        ).mappings().first()

        if plat_user and plat_user["is_active"] and verify_password(payload.password, plat_user["password_hash"]):
            access_token, _jti, access_ttl = create_access_token(
                tenant_id="platform",
                user_id=plat_user["id"],
                campus_ids=[],
                roles=["PLATFORM_SUPER_ADMIN"],
                locale="ar",
                extra_claims={"scope": "platform", "is_platform_admin": True},
            )
            refresh_token, _rjti, refresh_ttl = create_refresh_token(
                tenant_id="platform",
                user_id=plat_user["id"],
                campus_ids=[],
                roles=["PLATFORM_SUPER_ADMIN"],
                locale="ar",
                extra_claims={"scope": "platform", "is_platform_admin": True},
            )
            _set_auth_cookies(
                response,
                request,
                access_token=access_token,
                access_ttl=access_ttl,
                refresh_token=refresh_token,
                refresh_ttl=refresh_ttl,
            )
            return {
                "scope": "platform",
                "redirect_url": f"https://{base_domain}/super-admin",
                "user": {
                    "user_id": plat_user["id"],
                    "email": plat_user["email"],
                    "full_name_en": plat_user["full_name_en"],
                    "full_name_ar": plat_user["full_name_ar"],
                    "roles": ["PLATFORM_SUPER_ADMIN"],
                },
            }

        # 2. Lookup tenant via global_user_directory
        candidate_tenants = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT t.id::text AS id, t.slug, t.custom_domain, t.institution_type,
                           t.institution_sector, t.status, t.db_host, t.db_port, t.db_name,
                           t.db_user, t.db_password_encrypted,
                           COALESCE(t.db_ssl_mode, 'prefer') AS db_ssl_mode,
                           t.default_locale, t.currency_code, t.enabled_modules,
                           COALESCE(t.branding_config, '{}'::jsonb) AS branding_config,
                           COALESCE(t.hide_platform_branding, FALSE) AS hide_platform_branding
                    FROM global_user_directory g
                    JOIN tenants t ON t.id = g.tenant_id
                    WHERE LOWER(g.identifier) = :ident
                      AND t.status = 'ACTIVE'
                    LIMIT 5
                    """
                ),
                {"ident": ident_lower},
            )
        ).mappings().all()

        # 3. Fallback: extract candidate slug from email domain (e.g. user@alwaha.edu-ye.online)
        if not candidate_tenants and "@" in ident_lower:
            email_domain = ident_lower.rsplit("@", 1)[-1].strip()
            inferred_slug: str | None = None
            if email_domain.endswith(f".{base_domain}"):
                sub = email_domain[: -(len(base_domain) + 1)]
                if sub and "." not in sub:
                    inferred_slug = sub
            if inferred_slug:
                row = (
                    await ctrl_db.execute(
                        text(
                            """
                            SELECT id::text AS id, slug, custom_domain, institution_type,
                                   institution_sector, status, db_host, db_port, db_name,
                                   db_user, db_password_encrypted,
                                   COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                                   default_locale, currency_code, enabled_modules,
                                   COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                                   COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                            FROM tenants
                            WHERE LOWER(slug) = :slug AND status = 'ACTIVE'
                            LIMIT 1
                            """
                        ),
                        {"slug": inferred_slug},
                    )
                ).mappings().first()
                if row:
                    candidate_tenants = [row]

    if not candidate_tenants:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials or school workspace not found.",
        )

    matched_tenant: TenantContext | None = None
    matched_user: AuthenticatedUser | None = None

    for row in candidate_tenants:
        plain_pwd = decrypt_secret(row["db_password_encrypted"])
        db_uri = build_tenant_db_uri(row["db_user"], plain_pwd, row["db_host"], row["db_port"], row["db_name"])
        t_ctx = TenantContext(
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
        )
        maker = get_tenant_sessionmaker(t_ctx)
        async with maker() as t_db:
            u_row = (
                await t_db.execute(
                    text(
                        """
                        SELECT id::text AS id, password_hash, is_active
                        FROM users
                        WHERE LOWER(username) = LOWER(:ident)
                           OR LOWER(email) = LOWER(:ident)
                           OR phone = :ident
                        LIMIT 1
                        """
                    ),
                    {"ident": identifier},
                )
            ).mappings().first()
            if not u_row or not verify_password(payload.password, u_row["password_hash"]):
                continue
            if not u_row["is_active"]:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User account is disabled. Contact school administration.",
                )
            user_ctx = await load_user_rbac_context(t_db, user_id=u_row["id"], tenant_id=t_ctx.tenant_id)
            if user_ctx:
                matched_tenant = t_ctx
                matched_user = user_ctx
                break

    if not matched_tenant or not matched_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
        )

    is_family = bool(matched_user.roles) and all(
        r in {"PARENT", "STUDENT"} for r in matched_user.roles
    )
    target_path = "/portal" if is_family else "/dashboard"
    tenant_base = _tenant_public_base_url(matched_tenant.slug)
    handoff_token = secrets.token_urlsafe(32)

    await redis_client.setex(
        f"auth:handoff:{handoff_token}",
        60,
        json.dumps(
            {
                "tenant_id": matched_tenant.tenant_id,
                "tenant_slug": matched_tenant.slug,
                "user_id": matched_user.user_id,
                "redirect_path": target_path,
            }
        ),
    )

    return {
        "scope": "tenant",
        "tenant_slug": matched_tenant.slug,
        "tenant_url": tenant_base,
        "dashboard_url": f"{tenant_base}/dashboard",
        "portal_url": f"{tenant_base}/portal",
        "handoff_token": handoff_token,
        "handoff_url": f"{tenant_base}/login?handoff={handoff_token}&next={target_path}",
        "user": _serialize_user_summary(matched_user),
    }


@auth_router.post("/handoff/exchange")
async def exchange_subdomain_handoff(
    payload: HandoffExchangeRequest,
    request: Request,
    response: Response,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Exchanges a single-use 60s handoff token on the target tenant subdomain for HttpOnly cookies."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    redis_key = f"auth:handoff:{payload.handoff_token.strip()}"
    if hasattr(redis_client, "getdel"):
        raw = await redis_client.getdel(redis_key)
    else:
        raw = await redis_client.get(redis_key)
        if raw:
            await redis_client.delete(redis_key)
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session handoff token is invalid or expired. Please sign in again.",
        )

    try:
        record = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid handoff payload.") from exc

    if record.get("tenant_id") != tenant.tenant_id or record.get("tenant_slug") != tenant.slug:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Handoff token does not match this school subdomain.",
        )

    user = await load_user_rbac_context(db, user_id=str(record["user_id"]), tenant_id=tenant.tenant_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account unavailable.")

    await db.execute(
        text("UPDATE users SET last_login_at = NOW(), updated_at = NOW() WHERE id = CAST(:uid AS uuid)"),
        {"uid": user.user_id},
    )

    access_token, _access_jti, access_ttl = create_access_token(
        tenant_id=tenant.tenant_id,
        user_id=user.user_id,
        campus_ids=user.campus_ids,
        roles=user.roles,
        locale=user.preferred_locale,
        extra_claims={"tenant_slug": tenant.slug},
    )
    refresh_token, _refresh_jti, refresh_ttl = create_refresh_token(
        tenant_id=tenant.tenant_id,
        user_id=user.user_id,
        campus_ids=user.campus_ids,
        roles=user.roles,
        locale=user.preferred_locale,
        extra_claims={"tenant_slug": tenant.slug},
    )
    _set_auth_cookies(
        response,
        request,
        access_token=access_token,
        access_ttl=access_ttl,
        refresh_token=refresh_token,
        refresh_ttl=refresh_ttl,
    )

    redirect_path = str(record.get("redirect_path") or "/dashboard")
    if not redirect_path.startswith("/") or redirect_path.startswith("//"):
        redirect_path = "/dashboard"

    return {
        "token_type": "bearer",
        "access_token": access_token,
        "expires_in": access_ttl,
        "refresh_token": refresh_token,
        "refresh_expires_in": refresh_ttl,
        "tenant_slug": tenant.slug,
        "redirect_path": redirect_path,
        "user": _serialize_user_summary(user),
    }


@auth_router.post("/refresh")
async def refresh_access_token(
    request: Request,
    response: Response,
    payload: RefreshTokenRequest | None = None,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Rotates a valid refresh token (body or HttpOnly cookie) and re-hydrates latest RBAC roles/campuses."""
    raw_refresh = payload.refresh_token if payload and payload.refresh_token else None
    if not raw_refresh:
        cookie_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
        if cookie_refresh:
            verify_cookie_csrf(request)
            raw_refresh = cookie_refresh
    if not raw_refresh:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token.",
        )

    claims = decode_jwt_token(raw_refresh, expected_type="refresh")
    if claims["tenant_id"] != tenant.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token tenant mismatch.",
        )

    old_jti = str(claims["jti"])
    if await is_token_revoked(tenant.tenant_id, old_jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has already been used or revoked.",
        )

    if await is_user_token_invalidated_by_password_change(
        tenant.tenant_id, str(claims["sub"]), int(claims.get("iat", 0))
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token was invalidated after a password change. Please sign in again.",
        )

    user = await load_user_rbac_context(db, user_id=str(claims["sub"]), tenant_id=tenant.tenant_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or no longer exists.",
        )

    remaining_ttl = max(int(claims.get("exp", 0)) - int(time.time()), 60)
    await revoke_token_jti(tenant.tenant_id, old_jti, remaining_ttl)

    access_token, _new_access_jti, access_ttl = create_access_token(
        tenant_id=tenant.tenant_id,
        user_id=user.user_id,
        campus_ids=user.campus_ids,
        roles=user.roles,
        locale=user.preferred_locale,
        extra_claims={"tenant_slug": tenant.slug},
    )
    new_refresh_token, _new_refresh_jti, refresh_ttl = create_refresh_token(
        tenant_id=tenant.tenant_id,
        user_id=user.user_id,
        campus_ids=user.campus_ids,
        roles=user.roles,
        locale=user.preferred_locale,
        extra_claims={"tenant_slug": tenant.slug},
    )

    _set_auth_cookies(
        response,
        request,
        access_token=access_token,
        access_ttl=access_ttl,
        refresh_token=new_refresh_token,
        refresh_ttl=refresh_ttl,
    )

    return {
        "token_type": "bearer",
        "access_token": access_token,
        "expires_in": access_ttl,
        "refresh_token": new_refresh_token,
        "refresh_expires_in": refresh_ttl,
        "user": _serialize_user_summary(user),
    }


async def _extract_platform_admin_claims(request: Request) -> dict[str, Any] | None:
    """Returns decoded JWT claims if the request carries a valid PLATFORM_SUPER_ADMIN token."""
    raw_token: str | None = None
    auth_hdr = (request.headers.get("Authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        raw_token = auth_hdr[7:].strip()
    else:
        raw_token = request.cookies.get(ACCESS_COOKIE_NAME)
    if not raw_token:
        return None
    try:
        claims = decode_jwt_token(raw_token, expected_type="access")
    except HTTPException:
        return None
    roles = claims.get("roles") or []
    is_plat = (
        claims.get("scope") == "platform"
        or claims.get("is_platform_admin") is True
        or claims.get("tenant_id") == "platform"
    )
    if is_plat and "PLATFORM_SUPER_ADMIN" in roles:
        jti = str(claims.get("jti") or "")
        if jti and await is_token_revoked("platform", jti):
            return None
        return claims
    return None


async def _try_resolve_tenant(request: Request) -> TenantContext | None:
    try:
        return await resolve_tenant(request)
    except HTTPException:
        return None


@auth_router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    payload: LogoutRequest | None = None,
) -> dict[str, Any]:
    """Revokes active access/refresh tokens (tenant or platform) in Redis and clears HttpOnly cookies."""
    raw_access: str | None = None
    auth_hdr = (request.headers.get("Authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        raw_access = auth_hdr[7:].strip()
    else:
        raw_access = request.cookies.get(ACCESS_COOKIE_NAME)
        if raw_access or request.cookies.get(REFRESH_COOKIE_NAME):
            # SCH-HIGH-006: Enforce CSRF validation on cookie-authenticated logout.
            verify_cookie_csrf(request)

    if raw_access:
        try:
            claims = decode_jwt_token(raw_access, expected_type="access")
            tid = str(claims.get("tenant_id") or "platform")
            jti = str(claims.get("jti") or "")
            if jti:
                rem = max(int(claims.get("exp", 0)) - int(time.time()), 60)
                await revoke_token_jti(tid, jti, rem)
        except HTTPException:
            pass

    refresh_to_revoke = (
        (payload.refresh_token if payload and payload.refresh_token else None)
        or request.cookies.get(REFRESH_COOKIE_NAME)
    )
    if refresh_to_revoke:
        try:
            refresh_claims = decode_jwt_token(refresh_to_revoke, expected_type="refresh")
            tid = str(refresh_claims.get("tenant_id") or "platform")
            rem = max(int(refresh_claims.get("exp", 0)) - int(time.time()), 60)
            await revoke_token_jti(tid, str(refresh_claims["jti"]), rem)
        except HTTPException:
            pass
    _clear_auth_cookies(response, request)
    return {"status": "logged_out"}


# ------------------------------------------------------------------
# Password Reset Workflow (Enumeration-Safe + Outbox Dispatch)
# ------------------------------------------------------------------
@auth_router.post("/password-reset/request", status_code=status.HTTP_202_ACCEPTED)
async def request_password_reset(
    payload: PasswordResetRequestPayload,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Issues a short-lived one-time password reset token and queues bilingual delivery."""
    ident = payload.identifier.strip()
    client_ip = _extract_client_ip(request)
    allowed_req, _ = await check_redis_rate_limit(
        redis_client,
        f"pwdreset_req:{tenant.tenant_id}:{client_ip}:{ident.lower()}",
        FORGOT_PASSWORD_RATE_LIMIT_MAX,
        FORGOT_PASSWORD_RATE_WINDOW_SECONDS,
        fallback_limiter=_forgot_password_limiter,
    )
    if not allowed_req:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password reset requests. Please wait 15 minutes before trying again.",
        )
    user_row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, email, phone, full_name_en, full_name_ar, preferred_locale
                FROM users
                WHERE is_active = TRUE
                  AND (LOWER(username) = LOWER(:ident)
                       OR LOWER(email) = LOWER(:ident)
                       OR phone = :ident)
                LIMIT 1
                """
            ),
            {"ident": ident},
        )
    ).mappings().first()

    if user_row:
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_reset_token(raw_token)
        ttl_seconds = PASSWORD_RESET_EXPIRE_MINUTES * 60
        redis_key = f"pwdreset:{tenant.tenant_id}:{token_hash}"

        await redis_client.setex(
            redis_key,
            ttl_seconds,
            json.dumps({"user_id": user_row["id"], "tenant_id": tenant.tenant_id}),
        )

        locale = user_row["preferred_locale"] or tenant.default_locale or "ar"
        channel = payload.preferred_channel
        recipient = user_row["email"] if channel == "EMAIL" else user_row["phone"]
        if not recipient:
            if user_row["email"]:
                channel = "EMAIL"
                recipient = user_row["email"]
            elif user_row["phone"]:
                channel = "SMS"
                recipient = user_row["phone"]

        if recipient:
            if locale == "ar":
                subject = "إعادة تعيين كلمة المرور"
                body = (
                    f"مرحباً {user_row['full_name_ar']}، استخدم رمز التحقق التالي لإعادة تعيين "
                    f"كلمة المرور خلال {PASSWORD_RESET_EXPIRE_MINUTES} دقيقة: {raw_token}"
                )
            else:
                subject = "Password Reset Request"
                body = (
                    f"Hello {user_row['full_name_en']}, use this one-time token within "
                    f"{PASSWORD_RESET_EXPIRE_MINUTES} minutes to reset your password: {raw_token}"
                )

            await db.execute(
                text(
                    """
                    INSERT INTO notification_outbox (channel, recipient, subject, body, status)
                    VALUES (:channel, :recipient, :subject, :body, 'QUEUED')
                    """
                ),
                {
                    "channel": channel,
                    "recipient": recipient,
                    "subject": subject if channel == "EMAIL" else None,
                    "body": body,
                },
            )

    return {
        "status": "accepted",
        "message": "If an active account matches that identifier, password reset instructions have been queued.",
    }


@auth_router.post("/password-reset/confirm")
async def confirm_password_reset(
    payload: PasswordResetConfirmPayload,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Consumes one-time reset token and updates user's bcrypt password hash."""
    client_ip = _extract_client_ip(request)
    allowed_confirm, _ = await check_redis_rate_limit(
        redis_client,
        f"pwdreset_confirm:{tenant.tenant_id}:{client_ip}",
        RESET_OTP_RATE_LIMIT_MAX,
        RESET_OTP_RATE_WINDOW_SECONDS,
        fallback_limiter=_reset_otp_limiter,
    )
    if not allowed_confirm:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password reset verification attempts. Please wait 15 minutes.",
        )
    try:
        validate_strong_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    token_hash = _hash_reset_token(payload.reset_token.strip())
    redis_key = f"pwdreset:{tenant.tenant_id}:{token_hash}"

    if hasattr(redis_client, "getdel"):
        raw_state = await redis_client.getdel(redis_key)
    else:
        raw_state = await redis_client.get(redis_key)
        if raw_state:
            deleted = await redis_client.delete(redis_key)
            if not deleted:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Password reset token was already used.",
                )
    if not raw_state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    state = json.loads(raw_state)
    user_id = str(state["user_id"])
    await set_pg_audit_actor(db, user_id, client_ip=client_ip)

    new_hash = hash_password(payload.new_password)
    result = await db.execute(
        text(
            """
            UPDATE users
            SET password_hash = :password_hash,
                password_changed_at = NOW(),
                must_change_password = FALSE,
                updated_at = NOW()
            WHERE id = CAST(:uid AS uuid) AND is_active = TRUE
            RETURNING id::text
            """
        ),
        {"password_hash": new_hash, "uid": user_id},
    )
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active user not found.")

    await revoke_all_user_refresh_tokens(tenant.tenant_id, user_id)
    try:
        await db.execute(
            text(
                """
                INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, ip_address)
                VALUES (CAST(:uid AS uuid), 'PASSWORD_RESET_COMPLETED', 'users', :uid, :ip)
                """
            ),
            {"uid": user_id, "ip": client_ip},
        )
    except Exception:
        pass
    return {"status": "password_updated", "refresh_tokens_invalidated": True}


# ------------------------------------------------------------------
# Authenticated User Profile Endpoints
# ------------------------------------------------------------------
@auth_router.get("/me")
@auth_router.get("/me/profile")
async def get_my_profile(
    request: Request,
) -> dict[str, Any]:
    """Returns authenticated user profile (tenant user OR Platform Super Admin)."""
    plat_claims = await _extract_platform_admin_claims(request)
    if plat_claims:
        async with ControlSessionLocal() as ctrl_db:
            row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS user_id, email, full_name_en, full_name_ar,
                               COALESCE(preferred_locale, 'ar') AS preferred_locale,
                               avatar_url,
                               COALESCE(theme_preference, 'obsidian-midnight') AS theme_preference,
                               phone
                        FROM platform_users
                        WHERE id = CAST(:uid AS uuid) AND is_active = TRUE
                        LIMIT 1
                        """
                    ),
                    {"uid": str(plat_claims["sub"])},
                )
            ).mappings().first()
        if not row:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Platform user inactive.")
        return {
            **dict(row),
            "tenant_id": "platform",
            "username": row["email"],
            "roles": ["PLATFORM_SUPER_ADMIN"],
            "campus_ids": [],
            "has_all_campus_access": True,
            "permissions": ["*"],
            "campuses": [],
        }

    tenant = await resolve_tenant(request)
    auth_hdr = (request.headers.get("Authorization") or "").strip()
    creds = (
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=auth_hdr[7:].strip())
        if auth_hdr.lower().startswith("bearer ")
        else None
    )
    maker = get_tenant_sessionmaker(tenant)
    async with maker() as db:
        current_user = await get_current_user(request=request, credentials=creds, tenant=tenant, db=db)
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
                        WHERE id = ANY(CAST(:campus_ids AS uuid[])) AND is_active = TRUE
                        ORDER BY code
                        """
                    ),
                    {"campus_ids": current_user.campus_ids},
                )
            ).mappings().all()
        else:
            campuses = []

        profile = _serialize_user_summary(current_user)
        profile["campuses"] = [dict(row) for row in campuses]
        return profile


@auth_router.patch("/me")
@auth_router.patch("/me/profile")
async def update_my_profile(
    payload: ProfileUpdatePayload,
    request: Request,
) -> dict[str, Any]:
    """Updates bilingual display info, phone, preferred locale, or theme_preference (tenant or platform)."""
    plat_claims = await _extract_platform_admin_claims(request)
    if plat_claims:
        if not (request.headers.get("Authorization") or "").lower().startswith("bearer "):
            verify_cookie_csrf(request)
        updates: list[str] = []
        params: dict[str, Any] = {"uid": str(plat_claims["sub"])}
        if payload.full_name_en is not None:
            updates.append("full_name_en = :full_name_en")
            params["full_name_en"] = payload.full_name_en.strip()
        if payload.full_name_ar is not None:
            updates.append("full_name_ar = :full_name_ar")
            params["full_name_ar"] = payload.full_name_ar.strip()
        if payload.phone is not None:
            updates.append("phone = :phone")
            params["phone"] = payload.phone.strip() or None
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

        async with ControlSessionLocal() as ctrl_db:
            if updates:
                updates.append("updated_at = NOW()")
                row = (
                    await ctrl_db.execute(
                        text(
                            f"""
                            UPDATE platform_users
                            SET {", ".join(updates)}
                            WHERE id = CAST(:uid AS uuid)
                            RETURNING id::text AS user_id, email, phone, full_name_en, full_name_ar,
                                      preferred_locale, avatar_url, theme_preference
                            """
                        ),
                        params,
                    )
                ).mappings().first()
                await ctrl_db.commit()
            else:
                row = (
                    await ctrl_db.execute(
                        text(
                            """
                            SELECT id::text AS user_id, email, phone, full_name_en, full_name_ar,
                                   preferred_locale, avatar_url, theme_preference
                            FROM platform_users WHERE id = CAST(:uid AS uuid)
                            """
                        ),
                        {"uid": str(plat_claims["sub"])},
                    )
                ).mappings().first()
        return {
            **(dict(row) if row else {}),
            "tenant_id": "platform",
            "roles": ["PLATFORM_SUPER_ADMIN"],
            "permissions": ["*"],
        }

    tenant = await resolve_tenant(request)
    auth_hdr = (request.headers.get("Authorization") or "").strip()
    creds = (
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=auth_hdr[7:].strip())
        if auth_hdr.lower().startswith("bearer ")
        else None
    )
    maker = get_tenant_sessionmaker(tenant)
    async with maker() as db:
        current_user = await get_current_user(request=request, credentials=creds, tenant=tenant, db=db)
        updates = []
        params = {"uid": current_user.user_id}

        if payload.full_name_en is not None:
            updates.append("full_name_en = :full_name_en")
            params["full_name_en"] = payload.full_name_en.strip()
        if payload.full_name_ar is not None:
            updates.append("full_name_ar = :full_name_ar")
            params["full_name_ar"] = payload.full_name_ar.strip()
        if payload.phone is not None:
            updates.append("phone = :phone")
            params["phone"] = payload.phone.strip() or None
        if payload.preferred_locale is not None:
            updates.append("preferred_locale = :preferred_locale")
            params["preferred_locale"] = payload.preferred_locale
        if payload.theme_preference is not None:
            try:
                validated_theme = validate_theme_preference(payload.theme_preference)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc
            updates.append("theme_preference = :theme_preference")
            params["theme_preference"] = validated_theme

        if not updates:
            return _serialize_user_summary(current_user)

        updates.append("updated_at = NOW()")
        updated = (
            await db.execute(
                text(
                    f"""
                    UPDATE users
                    SET {", ".join(updates)}
                    WHERE id = CAST(:uid AS uuid)
                    RETURNING id::text AS user_id, username, email, phone,
                              full_name_en, full_name_ar, preferred_locale,
                              avatar_url, theme_preference, password_changed_at
                    """
                ),
                params,
            )
        ).mappings().first()
        await db.commit()

        row_dict = dict(updated) if updated else {}
        if row_dict.get("password_changed_at") is not None and hasattr(
            row_dict["password_changed_at"], "isoformat"
        ):
            row_dict["password_changed_at"] = row_dict["password_changed_at"].isoformat()

        return {
            **row_dict,
            "tenant_id": current_user.tenant_id,
            "roles": current_user.roles,
            "campus_ids": current_user.campus_ids,
            "has_all_campus_access": current_user.has_all_campus_access,
            "permissions": current_user.permissions,
        }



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

@auth_router.post("/me/avatar")
async def upload_my_avatar(
    request: Request,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Uploads user avatar (PNG/JPG/WebP max 2 MB) confined to `/media/{scope}/avatars/`."""
    raw_bytes = await file.read()
    plat_claims = await _extract_platform_admin_claims(request)
    if plat_claims:
        if not (request.headers.get("Authorization") or "").strip().lower().startswith("bearer "):
            verify_cookie_csrf(request)
        uid = str(plat_claims["sub"])
        async with ControlSessionLocal() as ctrl_db:
            old_avatar = (
                await ctrl_db.execute(
                    text("SELECT avatar_url FROM platform_users WHERE id = CAST(:uid AS uuid) AND is_active = TRUE LIMIT 1"),
                    {"uid": uid},
                )
            ).scalar_one_or_none()
        try:
            public_url, path_obj, cleaned_old = store_confined_media_asset(
                media_root=MEDIA_ROOT,
                scope_prefix="platform",
                category="avatars",
                asset_prefix=f"avatar-{uid[:8]}",
                raw_bytes=raw_bytes,
                content_type=file.content_type or "",
                old_url=old_avatar,
                allow_svg=False,
                allow_ico=False,
                max_bytes=MAX_AVATAR_BYTES,
                media_base_url=MEDIA_BASE_URL,
            )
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
                {"url": public_url, "uid": uid},
            )
            await ctrl_db.commit()
        return {
            "status": "avatar_updated",
            "avatar_url": public_url,
            "filename": path_obj.name if hasattr(path_obj, "name") else str(path_obj),
            "previous_avatar_cleaned": cleaned_old,
        }

    tenant, current_user = await _resolve_tenant_avatar_auth(request)
    try:
        public_url, path_obj, cleaned_old = store_confined_media_asset(
            media_root=MEDIA_ROOT,
            scope_prefix=tenant.slug,
            category="avatars",
            asset_prefix=f"avatar-{current_user.user_id[:8]}",
            raw_bytes=raw_bytes,
            content_type=file.content_type or "",
            old_url=current_user.avatar_url,
            allow_svg=False,
            allow_ico=False,
            max_bytes=MAX_AVATAR_BYTES,
            media_base_url=MEDIA_BASE_URL,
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
        "filename": path_obj.name if hasattr(path_obj, "name") else str(path_obj),
        "previous_avatar_cleaned": cleaned_old,
    }

@auth_router.post("/change-password")
@auth_router.post("/me/change-password")
async def change_password(
    payload: ChangePasswordPayload,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Rotates password after verifying current password, enforces strong policy, revokes refresh tokens, and audits."""
    row = (
        await db.execute(
            text("SELECT password_hash FROM users WHERE id = CAST(:uid AS uuid)"),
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
            detail="New password must be different from your current password.",
        )

    try:
        validate_strong_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    client_ip = _extract_client_ip(request)
    await set_pg_audit_actor(db, current_user.user_id, client_ip=client_ip)

    await db.execute(
        text(
            """
            UPDATE users
            SET password_hash = :password_hash,
                must_change_password = FALSE,
                password_changed_at = NOW(),
                updated_at = NOW()
            WHERE id = CAST(:uid AS uuid)
            """
        ),
        {
            "password_hash": hash_password(payload.new_password),
            "uid": current_user.user_id,
        },
    )

    # Invalidate all active refresh tokens issued before this password change
    await revoke_all_user_refresh_tokens(tenant.tenant_id, current_user.user_id)
    refresh_cookie = request.cookies.get(REFRESH_COOKIE_NAME)
    if refresh_cookie:
        try:
            refresh_claims = decode_jwt_token(refresh_cookie, expected_type="refresh")
            if refresh_claims.get("tenant_id") == tenant.tenant_id:
                rem = max(int(refresh_claims.get("exp", 0)) - int(time.time()), 60)
                await revoke_token_jti(tenant.tenant_id, str(refresh_claims["jti"]), rem)
        except HTTPException:
            pass

    await db.execute(
        text(
            """
            INSERT INTO audit_logs (
                actor_user_id, action, entity_table, entity_id, new_values
            )
            VALUES (
                CAST(:uid AS uuid), 'PASSWORD_CHANGED', 'users', CAST(:uid AS uuid),
                CAST(:meta AS jsonb)
            )
            """
        ),
        {
            "uid": current_user.user_id,
            "meta": json.dumps({"refresh_tokens_invalidated": True, "ip": client_ip}),
        },
    )
    return {"status": "password_changed", "must_change_password": False, "refresh_tokens_invalidated": True}


# ------------------------------------------------------------------
# Phase E7.1 Self-Service Password Reset (Generic 200 Anti-Enumeration)
# ------------------------------------------------------------------
@auth_router.post("/forgot-password", status_code=status.HTTP_200_OK)
async def forgot_password(
    payload: PasswordResetRequestPayload,
    request: Request,
) -> dict[str, Any]:
    """Rate-limited, anti-enumeration password reset trigger (supports both tenant & root platform hosts)."""
    client_ip = _extract_client_ip(request)
    ident = payload.identifier.strip()
    tenant = await _try_resolve_tenant(request)
    scope_id = tenant.tenant_id if tenant else "platform"
    rate_key = f"forgot:{scope_id}:{client_ip}:{ident.lower()}"
    allowed, _remaining = await check_redis_rate_limit(
        redis_client,
        rate_key,
        FORGOT_PASSWORD_RATE_LIMIT_MAX,
        FORGOT_PASSWORD_RATE_WINDOW_SECONDS,
        fallback_limiter=_forgot_password_limiter,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password reset requests. Please wait 15 minutes before trying again.",
        )

    req_locale = getattr(request.state, "locale", (tenant.default_locale if tenant else "ar") or "ar")
    scheme = (request.headers.get("X-Forwarded-Proto") or "https").split(",")[0].strip()
    base_domain = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower().lstrip(".")
    if base_domain == "erpdomain.com":
        base_domain = "edu-ye.online"

    if tenant is None:
        # Root platform: check platform_users first, then global_user_directory
        async with ControlSessionLocal() as ctrl_db:
            plat_user = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, email, phone, full_name_en, full_name_ar,
                               COALESCE(preferred_locale, 'ar') AS preferred_locale
                        FROM platform_users
                        WHERE is_active = TRUE AND LOWER(email) = LOWER(:ident)
                        LIMIT 1
                        """
                    ),
                    {"ident": ident},
                )
            ).mappings().first()
            if plat_user:
                raw_token, token_hash, raw_otp, otp_hash = generate_reset_token_and_otp()
                expires_at = datetime.now(timezone.utc) + timedelta(minutes=PASSWORD_RESET_TTL_MINUTES)
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO platform_password_reset_tokens (
                            platform_user_id, token_hash, otp_hash, channel, requested_ip, expires_at
                        )
                        VALUES (CAST(:uid AS uuid), :th, :oh, :ch, :ip, :exp)
                        """
                    ),
                    {
                        "uid": plat_user["id"],
                        "th": token_hash,
                        "oh": otp_hash,
                        "ch": payload.preferred_channel,
                        "ip": client_ip[:64],
                        "exp": expires_at,
                    },
                )
                subject, body = build_bilingual_reset_notification(
                    locale=plat_user["preferred_locale"] or req_locale,
                    full_name_en=plat_user["full_name_en"] or "Platform Admin",
                    full_name_ar=plat_user["full_name_ar"] or "مدير المنصة",
                    raw_token=raw_token,
                    raw_otp=raw_otp,
                    host_base_url=f"{scheme}://{base_domain}",
                    expires_minutes=PASSWORD_RESET_TTL_MINUTES,
                )
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO notification_outbox (channel, recipient, subject, body, status)
                        VALUES ('EMAIL', :recipient, :subject, :body, 'QUEUED')
                        """
                    ),
                    {"recipient": plat_user["email"], "subject": subject, "body": body},
                )
                await ctrl_db.commit()
                return build_generic_forgot_password_response(locale=req_locale)

            # Lookup tenant via global_user_directory
            t_row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT t.id::text AS id, t.slug, t.custom_domain, t.institution_type,
                               t.institution_sector, t.status, t.db_host, t.db_port, t.db_name,
                               t.db_user, t.db_password_encrypted,
                               COALESCE(t.db_ssl_mode, 'prefer') AS db_ssl_mode,
                               t.default_locale, t.currency_code, t.enabled_modules,
                               COALESCE(t.branding_config, '{}'::jsonb) AS branding_config,
                               COALESCE(t.hide_platform_branding, FALSE) AS hide_platform_branding
                        FROM global_user_directory g
                        JOIN tenants t ON t.id = g.tenant_id
                        WHERE LOWER(g.identifier) = LOWER(:ident) AND t.status = 'ACTIVE'
                        LIMIT 1
                        """
                    ),
                    {"ident": ident},
                )
            ).mappings().first()
            if t_row:
                plain_pwd = decrypt_secret(t_row["db_password_encrypted"])
                db_uri = build_tenant_db_uri(
                    t_row["db_user"], plain_pwd, t_row["db_host"], t_row["db_port"], t_row["db_name"]
                )
                tenant = TenantContext(
                    tenant_id=t_row["id"],
                    slug=t_row["slug"],
                    custom_domain=t_row["custom_domain"],
                    institution_type=t_row["institution_type"],
                    institution_sector=t_row["institution_sector"],
                    status=t_row["status"],
                    db_uri=db_uri,
                    db_ssl_mode=t_row["db_ssl_mode"],
                    default_locale=t_row["default_locale"],
                    currency_code=t_row["currency_code"],
                    enabled_modules=t_row["enabled_modules"] or {},
                    branding_config=t_row["branding_config"] or {},
                    hide_platform_branding=bool(t_row["hide_platform_branding"]),
                )

    if tenant is not None:
        maker = get_tenant_sessionmaker(tenant)
        async with maker() as db:
            user_row = (
                await db.execute(
                    text(
                        """
                        SELECT id::text AS id, email, phone, full_name_en, full_name_ar, preferred_locale
                        FROM users
                        WHERE is_active = TRUE
                          AND (LOWER(username) = LOWER(:ident)
                               OR LOWER(email) = LOWER(:ident)
                               OR phone = :ident)
                        LIMIT 1
                        """
                    ),
                    {"ident": ident},
                )
            ).mappings().first()

            if user_row:
                raw_token, token_hash, raw_otp, otp_hash = generate_reset_token_and_otp()
                expires_at = datetime.now(timezone.utc) + timedelta(minutes=PASSWORD_RESET_TTL_MINUTES)

                await db.execute(
                    text(
                        """
                        INSERT INTO user_password_reset_tokens (
                            user_id, token_hash, otp_hash, purpose, channel, requested_ip, expires_at
                        )
                        VALUES (
                            CAST(:uid AS uuid), :token_hash, :otp_hash, 'SELF_RESET', :channel, :ip, :expires_at
                        )
                        """
                    ),
                    {
                        "uid": user_row["id"],
                        "token_hash": token_hash,
                        "otp_hash": otp_hash,
                        "channel": payload.preferred_channel,
                        "ip": client_ip[:64],
                        "expires_at": expires_at,
                    },
                )

                locale = user_row["preferred_locale"] or tenant.default_locale or "ar"
                channel = payload.preferred_channel
                recipient = user_row["email"] if channel == "EMAIL" else user_row["phone"]
                if not recipient:
                    if user_row["email"]:
                        channel = "EMAIL"
                        recipient = user_row["email"]
                    elif user_row["phone"]:
                        channel = "SMS"
                        recipient = user_row["phone"]

                if recipient:
                    host_base = _tenant_public_base_url(tenant.slug, tenant.custom_domain)
                    reset_link = f"{host_base.rstrip('/')}/reset-password?token={raw_token}"
                    if (locale or "ar").lower().startswith("en"):
                        subject = "Password Reset Instructions"
                        body = (
                            f"Hello {user_row['full_name_en']}, use the one-time verification code {raw_otp} "
                            f"or open {reset_link} within {PASSWORD_RESET_TTL_MINUTES} minutes to reset your password."
                        )
                    else:
                        subject = "تعليمات إعادة تعيين كلمة المرور"
                        body = (
                            f"مرحباً {user_row['full_name_ar']}، استخدم رمز التحقق لمرة واحدة {raw_otp} "
                            f"أو افتح الرابط {reset_link} خلال {PASSWORD_RESET_TTL_MINUTES} دقيقة لإعادة تعيين كلمة المرور."
                        )
                    dispatched = False
                    if channel == "EMAIL":
                        _smtp_cfg, dispatched, _err = await send_smtp_email_best_effort(
                            db,
                            recipient=recipient,
                            subject=subject,
                            body=body,
                        )
                    await db.execute(
                        text(
                            """
                            INSERT INTO notification_outbox (channel, recipient, subject, body, status)
                            VALUES (:channel, :recipient, :subject, :body, :st)
                            """
                        ),
                        {
                            "channel": channel,
                            "recipient": recipient,
                            "subject": subject if channel == "EMAIL" else None,
                            "body": body,
                            "st": "SENT" if dispatched else "QUEUED",
                        },
                    )
                await db.commit()

    return build_generic_forgot_password_response(locale=req_locale)


@auth_router.get("/recovery-options")
async def get_password_recovery_options(
    request: Request,
) -> dict[str, Any]:
    """Returns tenant-safe recovery channel availability (Email SMTP vs Personal Recovery Key vs WhatsApp Admin)."""
    tenant = await _try_resolve_tenant(request)
    if tenant is None:
        return {
            "scope": "platform",
            "smtp_configured": bool((os.getenv("SMTP_HOST") or settings.SMTP_HOST or "").strip()),
            "supports_recovery_code": False,
            "support_phone": None,
            "support_email": None,
            "support_whatsapp_url": None,
        }

    brand_cfg = tenant.branding_config if isinstance(tenant.branding_config, dict) else {}
    brand_ar = str(brand_cfg.get("brand_name_ar") or tenant.slug)
    brand_en = str(brand_cfg.get("brand_name_en") or tenant.slug)
    support_phone: str | None = None
    support_email: str | None = None

    maker = get_tenant_sessionmaker(tenant)
    async with maker() as db:
        smtp_cfg = await get_effective_smtp_config(db)
        landing_row = (
            await db.execute(
                text("SELECT contact_json FROM school_landing_pages LIMIT 1")
            )
        ).mappings().first()
        if landing_row and isinstance(landing_row.get("contact_json"), dict):
            support_phone = landing_row["contact_json"].get("phone") or None
            support_email = landing_row["contact_json"].get("email") or None
        if not support_phone:
            c_row = (
                await db.execute(
                    text("SELECT phone FROM campuses WHERE is_active = TRUE AND phone IS NOT NULL ORDER BY code LIMIT 1")
                )
            ).first()
            if c_row and c_row[0]:
                support_phone = str(c_row[0])

    wa_msg = (
        f"مرحباً إدارة {brand_ar}، أرجو إرسال رابط إعادة تعيين كلمة المرور لحسابي على المنصة."
    )
    return {
        "scope": "tenant",
        "tenant_slug": tenant.slug,
        "brand_name_ar": brand_ar,
        "brand_name_en": brand_en,
        "smtp_configured": smtp_cfg is not None,
        "supports_recovery_code": True,
        "support_phone": support_phone,
        "support_email": support_email,
        "support_whatsapp_url": build_whatsapp_share_url(phone=support_phone, message=wa_msg),
    }


async def _execute_recovery_code_reset(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    identifier: str,
    recovery_code: str,
    new_password: str,
    client_ip: str,
) -> dict[str, Any]:
    rate_key = f"recovery:{tenant.tenant_id}:{client_ip}:{identifier.lower()}"
    allowed, _remaining = _forgot_password_limiter.check_and_record(rate_key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many recovery attempts. Please wait 15 minutes before trying again.",
        )

    try:
        validate_strong_password(new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    user_row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, recovery_code_hash
                FROM users
                WHERE is_active = TRUE
                  AND (LOWER(username) = LOWER(:ident)
                       OR LOWER(email) = LOWER(:ident)
                       OR phone = :ident)
                LIMIT 1
                """
            ),
            {"ident": identifier.strip()},
        )
    ).mappings().first()

    if not user_row or not verify_personal_recovery_key(recovery_code, user_row["recovery_code_hash"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid account identifier or personal recovery key.",
        )

    user_id = str(user_row["id"])
    await set_pg_audit_actor(db, user_id, client_ip=client_ip)

    # Rotate recovery key immediately so the used key can NEVER be replayed
    fresh_recovery_key, fresh_recovery_hash = generate_personal_recovery_key(tenant.slug)

    await db.execute(
        text(
            """
            UPDATE users
            SET password_hash = :ph,
                must_change_password = FALSE,
                password_changed_at = NOW(),
                recovery_code_hash = :new_rc_hash,
                recovery_code_updated_at = NOW(),
                updated_at = NOW()
            WHERE id = CAST(:uid AS uuid) AND is_active = TRUE
            """
        ),
        {
            "ph": hash_password(new_password),
            "new_rc_hash": fresh_recovery_hash,
            "uid": user_id,
        },
    )
    await db.execute(
        text(
            """
            INSERT INTO audit_logs (actor_user_id, action, entity_table, entity_id, new_values)
            VALUES (
                CAST(:uid AS uuid), 'PASSWORD_RESET_RECOVERY', 'users', CAST(:uid AS uuid),
                CAST(:meta AS jsonb)
            )
            """
        ),
        {
            "uid": user_id,
            "meta": json.dumps({"method": "PERSONAL_RECOVERY_KEY", "recovery_key_rotated": True, "ip": client_ip}),
        },
    )
    await db.commit()
    await revoke_all_user_refresh_tokens(tenant.tenant_id, user_id)

    return {
        "status": "password_reset_completed",
        "method": "PERSONAL_RECOVERY_KEY",
        "refresh_tokens_invalidated": True,
        "new_recovery_code": fresh_recovery_key,
    }


@auth_router.post("/reset-password-with-recovery-code")
async def reset_password_with_recovery_code(
    payload: RecoveryCodeResetPayload,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Zero-SMTP instant password reset using Email/Phone/Username + Personal Recovery Key."""
    client_ip = _extract_client_ip(request)
    return await _execute_recovery_code_reset(
        db=db,
        tenant=tenant,
        identifier=payload.identifier,
        recovery_code=payload.recovery_code,
        new_password=payload.new_password,
        client_ip=client_ip,
    )


@auth_router.post("/reset-password")
async def reset_password(
    payload: ResetPasswordPayload,
    request: Request,
) -> dict[str, Any]:
    """Consumes a hashed single-use reset/invite token, OTP, or Personal Recovery Key and rotates password."""
    try:
        validate_strong_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    client_ip = _extract_client_ip(request)
    tenant = await _try_resolve_tenant(request)
    otp_scope = tenant.tenant_id if tenant else "platform"
    otp_key_subject = (payload.identifier or payload.reset_token or client_ip).strip().lower()[:80]
    allowed_otp, _ = await check_redis_rate_limit(
        redis_client,
        f"reset_otp:{otp_scope}:{client_ip}:{otp_key_subject}",
        RESET_OTP_RATE_LIMIT_MAX,
        RESET_OTP_RATE_WINDOW_SECONDS,
        fallback_limiter=_reset_otp_limiter,
    )
    if not allowed_otp:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password reset verification attempts. Please wait 15 minutes.",
        )
    if tenant is None:
        # Root platform password reset via platform_password_reset_tokens
        async with ControlSessionLocal() as ctrl_db:
            token_row = None
            if payload.reset_token:
                th = hash_reset_secret(payload.reset_token)
                token_row = (
                    await ctrl_db.execute(
                        text(
                            """
                            UPDATE platform_password_reset_tokens
                            SET used_at = NOW()
                            WHERE token_hash = :th AND used_at IS NULL AND expires_at > NOW()
                            RETURNING id::text AS id, platform_user_id::text AS user_id
                            """
                        ),
                        {"th": th},
                    )
                ).mappings().first()
            elif payload.otp_code and payload.identifier:
                oh = hash_reset_secret(payload.otp_code)
                token_row = (
                    await ctrl_db.execute(
                        text(
                            """
                            UPDATE platform_password_reset_tokens prt
                            SET used_at = NOW()
                            FROM platform_users u
                            WHERE prt.platform_user_id = u.id
                              AND prt.otp_hash = :oh
                              AND prt.used_at IS NULL
                              AND prt.expires_at > NOW()
                              AND LOWER(u.email) = LOWER(:ident)
                            RETURNING prt.id::text AS id, prt.platform_user_id::text AS user_id
                            """
                        ),
                        {"oh": oh, "ident": payload.identifier.strip()},
                    )
                ).mappings().first()
            if not token_row:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid, already used, or expired password reset token.",
                )
            await ctrl_db.execute(
                text(
                    """
                    UPDATE platform_users
                    SET password_hash = :ph, password_changed_at = NOW(), updated_at = NOW()
                    WHERE id = CAST(:uid AS uuid) AND is_active = TRUE
                    """
                ),
                {"ph": hash_password(payload.new_password), "uid": token_row["user_id"]},
            )
            await ctrl_db.commit()
            await revoke_all_user_refresh_tokens("platform", str(token_row["user_id"]))
            return {"status": "password_reset_completed", "refresh_tokens_invalidated": True}

    maker = get_tenant_sessionmaker(tenant)
    async with maker() as db:
        if payload.recovery_code and payload.identifier:
            return await _execute_recovery_code_reset(
                db=db,
                tenant=tenant,
                identifier=payload.identifier,
                recovery_code=payload.recovery_code,
                new_password=payload.new_password,
                client_ip=client_ip,
            )

        token_row = None
        if payload.reset_token:
            token_hash = hash_reset_secret(payload.reset_token)
            # Check audited P4 table first, then fallback to legacy table
            token_row = (
                await db.execute(
                    text(
                        """
                        UPDATE user_password_reset_tokens
                        SET used_at = NOW()
                        WHERE token_hash = :th
                          AND used_at IS NULL
                          AND expires_at > NOW()
                        RETURNING id::text AS id, user_id::text AS user_id, purpose
                        """
                    ),
                    {"th": token_hash},
                )
            ).mappings().first()
            if not token_row:
                token_row = (
                    await db.execute(
                        text(
                            """
                            UPDATE password_reset_tokens
                            SET used_at = NOW()
                            WHERE token_hash = :th
                              AND used_at IS NULL
                              AND expires_at > NOW()
                            RETURNING id::text AS id, user_id::text AS user_id
                            """
                        ),
                        {"th": token_hash},
                    )
                ).mappings().first()
        elif payload.otp_code and payload.identifier:
            otp_hash = hash_reset_secret(payload.otp_code)
            token_row = (
                await db.execute(
                    text(
                        """
                        UPDATE user_password_reset_tokens prt
                        SET used_at = NOW()
                        FROM users u
                        WHERE prt.user_id = u.id
                          AND prt.otp_hash = :oh
                          AND prt.used_at IS NULL
                          AND prt.expires_at > NOW()
                          AND (LOWER(u.username) = LOWER(:ident)
                               OR LOWER(u.email) = LOWER(:ident)
                               OR u.phone = :ident)
                        RETURNING prt.id::text AS id, prt.user_id::text AS user_id, prt.purpose
                        """
                    ),
                    {"oh": otp_hash, "ident": payload.identifier.strip()},
                )
            ).mappings().first()
            if not token_row:
                token_row = (
                    await db.execute(
                        text(
                            """
                            UPDATE password_reset_tokens prt
                            SET used_at = NOW()
                            FROM users u
                            WHERE prt.user_id = u.id
                              AND prt.otp_hash = :oh
                              AND prt.used_at IS NULL
                              AND prt.expires_at > NOW()
                              AND (LOWER(u.username) = LOWER(:ident)
                                   OR LOWER(u.email) = LOWER(:ident)
                                   OR u.phone = :ident)
                            RETURNING prt.id::text AS id, prt.user_id::text AS user_id
                            """
                        ),
                        {"oh": otp_hash, "ident": payload.identifier.strip()},
                    )
                ).mappings().first()

        if not token_row:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid, already used, or expired password reset token.",
            )

        user_id = str(token_row["user_id"])
        await set_pg_audit_actor(db, user_id, client_ip=client_ip)

        await db.execute(
            text(
                """
                UPDATE users
                SET password_hash = :password_hash,
                    must_change_password = FALSE,
                    password_changed_at = NOW(),
                    updated_at = NOW()
                WHERE id = CAST(:uid AS uuid) AND is_active = TRUE
                """
            ),
            {"password_hash": hash_password(payload.new_password), "uid": user_id},
        )
        await revoke_all_user_refresh_tokens(tenant.tenant_id, user_id)

        await db.execute(
            text(
                """
                INSERT INTO audit_logs (
                    actor_user_id, action, entity_table, entity_id, new_values
                )
                VALUES (
                    CAST(:uid AS uuid), 'PASSWORD_RESET_COMPLETED', 'users', CAST(:uid AS uuid),
                    CAST(:meta AS jsonb)
                )
                """
            ),
            {
                "uid": user_id,
                "meta": json.dumps(
                    {
                        "token_id": token_row["id"],
                        "purpose": token_row.get("purpose", "SELF_RESET"),
                        "refresh_tokens_invalidated": True,
                    }
                ),
            },
        )
        await db.commit()
    return {"status": "password_reset_completed", "refresh_tokens_invalidated": True}
