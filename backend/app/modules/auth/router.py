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
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    ACCESS_COOKIE_NAME,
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
    TenantContext,
    get_tenant_db,
    redis_client,
    resolve_tenant,
)
from app.modules.auth.password_policy import (
    DEFAULT_THEME_PREFERENCE,
    FORGOT_PASSWORD_RATE_LIMIT_MAX,
    FORGOT_PASSWORD_RATE_WINDOW_SECONDS,
    PASSWORD_RESET_TTL_MINUTES,
    SlidingWindowRateLimiter,
    build_bilingual_reset_notification,
    build_generic_forgot_password_response,
    generate_reset_token_and_otp,
    hash_reset_secret,
    validate_strong_password,
    validate_theme_preference,
)
from app.modules.branding.asset_security import (
    MAX_AVATAR_BYTES,
    store_confined_media_asset,
)

auth_router = APIRouter(prefix="/api/v1/auth", tags=["Authentication & Profile"])

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")
_forgot_password_limiter = SlidingWindowRateLimiter(
    max_requests=FORGOT_PASSWORD_RATE_LIMIT_MAX,
    window_seconds=FORGOT_PASSWORD_RATE_WINDOW_SECONDS,
)


# ------------------------------------------------------------------
# Request / Response Schemas
# ------------------------------------------------------------------
class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=2, max_length=255, description="Username, email, or phone")
    password: str = Field(..., min_length=1, max_length=256)


class RefreshTokenRequest(BaseModel):
    refresh_token: str | None = Field(default=None, min_length=20)


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


class PasswordResetRequestPayload(BaseModel):
    identifier: str = Field(..., min_length=3, max_length=255, description="Email, phone, or username")
    preferred_channel: Literal["EMAIL", "WHATSAPP", "SMS"] = "EMAIL"


class PasswordResetConfirmPayload(BaseModel):
    reset_token: str = Field(..., min_length=16, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=128)


class ProfileUpdatePayload(BaseModel):
    full_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    preferred_locale: Literal["ar", "en"] | None = None
    theme_preference: str | None = Field(default=None, min_length=3, max_length=40)


class ChangePasswordPayload(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=128)


class ResetPasswordPayload(BaseModel):
    reset_token: str | None = Field(default=None, min_length=6, max_length=256)
    otp_code: str | None = Field(default=None, min_length=6, max_length=12)
    identifier: str | None = Field(default=None, min_length=3, max_length=255)
    new_password: str = Field(..., min_length=8, max_length=128)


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
    """Authenticates a tenant user and issues JWT access & refresh tokens (JSON + HttpOnly cookies)."""
    identifier = payload.identifier.strip()
    row = (
        await db.execute(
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

    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not row["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled. Contact school administration.",
        )

    user = await load_user_rbac_context(db, user_id=row["id"], tenant_id=tenant.tenant_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User context unavailable.")

    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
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
    )
    refresh_token, _refresh_jti, refresh_ttl = create_refresh_token(
        tenant_id=tenant.tenant_id,
        user_id=user.user_id,
        campus_ids=user.campus_ids,
        roles=user.roles,
        locale=user.preferred_locale,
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
        "token_type": "bearer",
        "access_token": access_token,
        "expires_in": access_ttl,
        "refresh_token": refresh_token,
        "refresh_expires_in": refresh_ttl,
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
    )
    new_refresh_token, _new_refresh_jti, refresh_ttl = create_refresh_token(
        tenant_id=tenant.tenant_id,
        user_id=user.user_id,
        campus_ids=user.campus_ids,
        roles=user.roles,
        locale=user.preferred_locale,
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


@auth_router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    payload: LogoutRequest | None = None,
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
) -> dict[str, Any]:
    """Revokes active access token (and optional refresh token) in Redis and clears HttpOnly cookies."""
    await revoke_token_jti(tenant.tenant_id, current_user.token_jti, 3600)
    refresh_to_revoke = (
        (payload.refresh_token if payload and payload.refresh_token else None)
        or request.cookies.get(REFRESH_COOKIE_NAME)
    )
    if refresh_to_revoke:
        try:
            refresh_claims = decode_jwt_token(refresh_to_revoke, expected_type="refresh")
            if refresh_claims.get("tenant_id") == tenant.tenant_id:
                rem = max(int(refresh_claims.get("exp", 0)) - int(time.time()), 60)
                await revoke_token_jti(tenant.tenant_id, str(refresh_claims["jti"]), rem)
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
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Issues a short-lived one-time password reset token and queues bilingual delivery."""
    ident = payload.identifier.strip()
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
    token_hash = _hash_reset_token(payload.reset_token.strip())
    redis_key = f"pwdreset:{tenant.tenant_id}:{token_hash}"

    raw_state = await redis_client.get(redis_key)
    if not raw_state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    # Atomic single-use consumption
    deleted = await redis_client.delete(redis_key)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset token was already used.",
        )

    state = json.loads(raw_state)
    user_id = str(state["user_id"])
    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
    await set_pg_audit_actor(db, user_id, client_ip=client_ip)

    new_hash = hash_password(payload.new_password)
    result = await db.execute(
        text(
            """
            UPDATE users
            SET password_hash = :password_hash, updated_at = NOW()
            WHERE id = CAST(:uid AS uuid) AND is_active = TRUE
            RETURNING id::text
            """
        ),
        {"password_hash": new_hash, "uid": user_id},
    )
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active user not found.")

    return {"status": "password_updated"}


# ------------------------------------------------------------------
# Authenticated User Profile Endpoints
# ------------------------------------------------------------------
@auth_router.get("/me")
async def get_my_profile(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns authenticated user profile, assigned campuses, roles, and effective permissions."""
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
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Updates bilingual display info, phone, preferred locale, or theme_preference."""
    updates: list[str] = []
    params: dict[str, Any] = {"uid": current_user.user_id}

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


@auth_router.get("/me/profile")
async def get_my_profile_v2(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Alias for GET /api/v1/auth/me returning user profile, theme_preference, avatar_url, and scopes."""
    return await get_my_profile(current_user=current_user, db=db)


@auth_router.post("/me/avatar")
async def upload_my_avatar(
    file: UploadFile = File(...),
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Uploads user avatar (PNG/JPG/WebP max 2 MB) confined to `/media/{tenant_slug}/avatars/`."""
    raw_bytes = await file.read()
    scope_prefix = "platform" if tenant.slug == "platform" else tenant.slug

    try:
        public_url, _path, cleaned_old = store_confined_media_asset(
            media_root=MEDIA_ROOT,
            scope_prefix=scope_prefix,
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

    await db.execute(
        text(
            """
            UPDATE users
            SET avatar_url = :avatar_url, updated_at = NOW()
            WHERE id = CAST(:uid AS uuid)
            """
        ),
        {"avatar_url": public_url, "uid": current_user.user_id},
    )
    return {
        "status": "avatar_updated",
        "avatar_url": public_url,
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

    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
    await set_pg_audit_actor(db, current_user.user_id, client_ip=client_ip)

    await db.execute(
        text(
            """
            UPDATE users
            SET password_hash = :password_hash,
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
                actor_user_id, action, table_name, record_id, new_values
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
    return {"status": "password_changed", "refresh_tokens_invalidated": True}


# ------------------------------------------------------------------
# Phase E7.1 Self-Service Password Reset (Generic 200 Anti-Enumeration)
# ------------------------------------------------------------------
@auth_router.post("/forgot-password", status_code=status.HTTP_200_OK)
async def forgot_password(
    payload: PasswordResetRequestPayload,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Rate-limited, anti-enumeration password reset trigger storing hashed single-use tokens (15m TTL)."""
    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )
    ident = payload.identifier.strip()
    rate_key = f"{tenant.tenant_id}:{client_ip}:{ident.lower()}"
    allowed, _remaining = _forgot_password_limiter.check_and_record(rate_key)
    if not allowed:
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
        raw_token, token_hash, raw_otp, otp_hash = generate_reset_token_and_otp()
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=PASSWORD_RESET_TTL_MINUTES)

        await db.execute(
            text(
                """
                INSERT INTO password_reset_tokens (
                    user_id, token_hash, otp_hash, channel, requested_ip, expires_at
                )
                VALUES (
                    CAST(:uid AS uuid), :token_hash, :otp_hash, :channel, :ip, :expires_at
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
            host_hdr = request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or f"{tenant.slug}.edu-ye.online"
            scheme = (request.headers.get("X-Forwarded-Proto") or "https").split(",")[0].strip()
            subject, body = build_bilingual_reset_notification(
                locale=locale,
                full_name_en=user_row["full_name_en"],
                full_name_ar=user_row["full_name_ar"],
                raw_token=raw_token,
                raw_otp=raw_otp,
                host_base_url=f"{scheme}://{host_hdr}",
                expires_minutes=PASSWORD_RESET_TTL_MINUTES,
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

    req_locale = getattr(request.state, "locale", tenant.default_locale or "ar")
    return build_generic_forgot_password_response(locale=req_locale)


@auth_router.post("/reset-password")
async def reset_password(
    payload: ResetPasswordPayload,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Consumes a hashed single-use reset token or OTP from `password_reset_tokens` and rotates password."""
    try:
        validate_strong_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    token_row = None
    if payload.reset_token:
        token_hash = hash_reset_secret(payload.reset_token)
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
    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
    await set_pg_audit_actor(db, user_id, client_ip=client_ip)

    await db.execute(
        text(
            """
            UPDATE users
            SET password_hash = :password_hash,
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
                actor_user_id, action, table_name, record_id, new_values
            )
            VALUES (
                CAST(:uid AS uuid), 'PASSWORD_RESET_COMPLETED', 'users', CAST(:uid AS uuid),
                CAST(:meta AS jsonb)
            )
            """
        ),
        {
            "uid": user_id,
            "meta": json.dumps({"token_id": token_row["id"], "refresh_tokens_invalidated": True}),
        },
    )
    return {"status": "password_reset_completed", "refresh_tokens_invalidated": True}
