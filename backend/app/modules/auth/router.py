"""Tenant Authentication, Token Refresh, Password Reset & User Profile Router."""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    PASSWORD_RESET_EXPIRE_MINUTES,
    AuthenticatedUser,
    create_access_token,
    create_refresh_token,
    decode_jwt_token,
    get_current_user,
    hash_password,
    is_token_revoked,
    load_user_rbac_context,
    revoke_token_jti,
    set_pg_audit_actor,
    verify_password,
)
from app.core.tenancy import (
    TenantContext,
    get_tenant_db,
    redis_client,
    resolve_tenant,
)

auth_router = APIRouter(prefix="/api/v1/auth", tags=["Authentication & Profile"])


# ------------------------------------------------------------------
# Request / Response Schemas
# ------------------------------------------------------------------
class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=2, max_length=255, description="Username, email, or phone")
    password: str = Field(..., min_length=1, max_length=256)


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(..., min_length=20)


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


class ChangePasswordPayload(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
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
        "roles": user.roles,
        "campus_ids": user.campus_ids,
        "has_all_campus_access": user.has_all_campus_access,
        "permissions": user.permissions,
    }


# ------------------------------------------------------------------
# Authentication Endpoints
# ------------------------------------------------------------------
@auth_router.post("/login")
async def login(
    payload: LoginRequest,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Authenticates a tenant user and issues JWT access & refresh tokens."""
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
    payload: RefreshTokenRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Rotates a valid refresh token and re-hydrates latest RBAC roles/campuses."""
    claims = decode_jwt_token(payload.refresh_token, expected_type="refresh")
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
    payload: LogoutRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    tenant: TenantContext = Depends(resolve_tenant),
) -> dict[str, Any]:
    """Revokes active access token (and optional refresh token) in Redis."""
    await revoke_token_jti(tenant.tenant_id, current_user.token_jti, 3600)
    if payload.refresh_token:
        try:
            refresh_claims = decode_jwt_token(payload.refresh_token, expected_type="refresh")
            if refresh_claims.get("tenant_id") == tenant.tenant_id:
                rem = max(int(refresh_claims.get("exp", 0)) - int(time.time()), 60)
                await revoke_token_jti(tenant.tenant_id, str(refresh_claims["jti"]), rem)
        except HTTPException:
            pass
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
async def update_my_profile(
    payload: ProfileUpdatePayload,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Updates bilingual display name, phone, or preferred locale for the authenticated user."""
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
                          full_name_en, full_name_ar, preferred_locale
                """
            ),
            params,
        )
    ).mappings().first()

    return {
        **dict(updated),
        "tenant_id": current_user.tenant_id,
        "roles": current_user.roles,
        "campus_ids": current_user.campus_ids,
        "has_all_campus_access": current_user.has_all_campus_access,
        "permissions": current_user.permissions,
    }


@auth_router.post("/change-password")
async def change_password(
    payload: ChangePasswordPayload,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Allows an authenticated user to rotate their password after verifying the current one."""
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

    await db.execute(
        text(
            """
            UPDATE users
            SET password_hash = :password_hash, updated_at = NOW()
            WHERE id = CAST(:uid AS uuid)
            """
        ),
        {
            "password_hash": hash_password(payload.new_password),
            "uid": current_user.user_id,
        },
    )
    return {"status": "password_changed"}
