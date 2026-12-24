"""JWT authentication, wildcard RBAC permission guard, and PostgreSQL audit actor binding."""
from __future__ import annotations

import os
import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import (
    TenantContext,
    get_tenant_db,
    redis_client,
    resolve_tenant,
)

# ------------------------------------------------------------------
# Cryptographic & JWT Configuration
# ------------------------------------------------------------------
_ENV_JWT_SECRET = os.getenv("JWT_SECRET_KEY", "").strip()
# Avoid shipping a static predictable signing key if env var is omitted or left as placeholder.
_RUNTIME_JWT_SECRET = (
    _ENV_JWT_SECRET
    if _ENV_JWT_SECRET and not _ENV_JWT_SECRET.startswith("CHANGE_ME")
    else secrets.token_urlsafe(48)
)

JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
REFRESH_TOKEN_EXPIRE_DAYS: int = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "14"))
PASSWORD_RESET_EXPIRE_MINUTES: int = int(os.getenv("PASSWORD_RESET_EXPIRE_MINUTES", "15"))

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer_scheme = HTTPBearer(auto_error=False)


# ------------------------------------------------------------------
# Authenticated Principal Model
# ------------------------------------------------------------------
@dataclass(slots=True)
class AuthenticatedUser:
    user_id: str
    tenant_id: str
    username: str
    email: str | None
    phone: str | None
    full_name_en: str
    full_name_ar: str
    preferred_locale: str
    roles: list[str]
    campus_ids: list[str]
    has_all_campus_access: bool
    permissions: list[str]
    token_jti: str


# ------------------------------------------------------------------
# Password Hashing & Verification
# ------------------------------------------------------------------
def hash_password(plain_password: str) -> str:
    return pwd_context.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    if not plain_password or not password_hash:
        return False
    return pwd_context.verify(plain_password, password_hash)


# ------------------------------------------------------------------
# Wildcard RBAC Permission Evaluator
# ------------------------------------------------------------------
def has_permission(granted_permissions: Iterable[str], required_permission: str) -> bool:
    """Checks if any granted permission satisfies `required_permission`.

    Supported patterns (aligned with `seed_tenant.DEFAULT_ROLES_AND_PERMISSIONS`):
      - `*` matches every permission.
      - `<prefix>.*` (e.g. `sis.*`, `sis.admissions.*`) matches any permission
        starting with `<prefix>.` as well as `<prefix>` itself.
      - Exact string match (e.g. `sis.students.read`).
    """
    required = required_permission.strip()
    if not required:
        return False

    for raw_grant in granted_permissions:
        grant = raw_grant.strip()
        if not grant:
            continue
        if grant == "*" or grant == required:
            return True
        if grant.endswith(".*"):
            prefix = grant[:-2]
            if required == prefix or required.startswith(f"{prefix}."):
                return True
    return False


def assert_campus_access(user: AuthenticatedUser, campus_id: str) -> None:
    """Enforces multi-campus scope for campus-restricted staff roles."""
    if user.has_all_campus_access:
        return
    if campus_id not in user.campus_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied for the requested campus.",
        )


# ------------------------------------------------------------------
# JWT Token Issuing, Decoding & Revocation
# ------------------------------------------------------------------
def create_access_token(
    *,
    tenant_id: str,
    user_id: str,
    campus_ids: list[str],
    roles: list[str],
    locale: str = "ar",
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, str, int]:
    """Issues a short-lived JWT access token embedding tenant, user, campuses, and roles."""
    now = datetime.now(timezone.utc)
    expires_delta = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    jti = str(uuid4())

    payload: dict[str, Any] = {
        "sub": user_id,
        "user_id": user_id,
        "tenant_id": tenant_id,
        "tid": tenant_id,
        "campus_ids": campus_ids,
        "cid": campus_ids[0] if len(campus_ids) == 1 else None,
        "roles": roles,
        "locale": locale,
        "token_type": "access",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)

    encoded = jwt.encode(payload, _RUNTIME_JWT_SECRET, algorithm=JWT_ALGORITHM)
    return encoded, jti, int(expires_delta.total_seconds())


def create_refresh_token(
    *,
    tenant_id: str,
    user_id: str,
    campus_ids: list[str],
    roles: list[str],
    locale: str = "ar",
) -> tuple[str, str, int]:
    """Issues a long-lived JWT refresh token bound to tenant_id and user_id."""
    now = datetime.now(timezone.utc)
    expires_delta = timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    jti = str(uuid4())

    payload: dict[str, Any] = {
        "sub": user_id,
        "user_id": user_id,
        "tenant_id": tenant_id,
        "tid": tenant_id,
        "campus_ids": campus_ids,
        "roles": roles,
        "locale": locale,
        "token_type": "refresh",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    encoded = jwt.encode(payload, _RUNTIME_JWT_SECRET, algorithm=JWT_ALGORITHM)
    return encoded, jti, int(expires_delta.total_seconds())


def decode_jwt_token(
    token: str,
    *,
    expected_type: Literal["access", "refresh"],
) -> dict[str, Any]:
    """Decodes and validates signature, expiry, token_type, and required identity claims."""
    try:
        payload = jwt.decode(token, _RUNTIME_JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if payload.get("token_type") != expected_type:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Expected a {expected_type} token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not payload.get("sub") or not payload.get("tenant_id") or not payload.get("jti"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token is missing required claims.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload


async def revoke_token_jti(tenant_id: str, jti: str, ttl_seconds: int) -> None:
    """Stores a revoked token JTI in Redis until its natural expiry."""
    if ttl_seconds <= 0:
        return
    await redis_client.setex(f"jwt:revoked:{tenant_id}:{jti}", ttl_seconds, "1")


async def is_token_revoked(tenant_id: str, jti: str) -> bool:
    return bool(await redis_client.exists(f"jwt:revoked:{tenant_id}:{jti}"))


# ------------------------------------------------------------------
# PostgreSQL Transaction-Local Audit Actor Binding
# ------------------------------------------------------------------
async def set_pg_audit_actor(
    db: AsyncSession,
    user_id: str,
    client_ip: str | None = None,
) -> None:
    """Sets `SET LOCAL app.current_user_id` safely via parameterized `set_config`.

    PostgreSQL `set_config(name, value, is_local := true)` is the parameterized
    equivalent of `SET LOCAL app.current_user_id = '<uuid>'`, ensuring that
    `record_row_audit_event()` triggers automatically populate `audit_logs.actor_user_id`
    without risking SQL injection or leaking session variables across pooled connections.
    """
    normalized_uid = str(UUID(user_id))
    await db.execute(
        text("SELECT set_config('app.current_user_id', :uid, true)"),
        {"uid": normalized_uid},
    )
    if client_ip:
        await db.execute(
            text("SELECT set_config('app.client_ip', :ip, true)"),
            {"ip": client_ip[:64]},
        )


# ------------------------------------------------------------------
# Live RBAC Loader & FastAPI Dependencies
# ------------------------------------------------------------------
async def load_user_rbac_context(
    db: AsyncSession,
    *,
    user_id: str,
    tenant_id: str,
    token_jti: str = "",
) -> AuthenticatedUser | None:
    """Loads active user profile, assigned roles, campus scopes, and wildcard permissions."""
    user_row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, username, email, phone, full_name_en, full_name_ar,
                       preferred_locale, is_active
                FROM users
                WHERE id = CAST(:user_id AS uuid)
                LIMIT 1
                """
            ),
            {"user_id": user_id},
        )
    ).mappings().first()

    if not user_row or not user_row["is_active"]:
        return None

    role_rows = (
        await db.execute(
            text(
                """
                SELECT r.code AS role_code, ura.campus_id::text AS campus_id
                FROM user_role_assignments ura
                JOIN roles r ON r.id = ura.role_id
                WHERE ura.user_id = CAST(:user_id AS uuid)
                ORDER BY r.code
                """
            ),
            {"user_id": user_id},
        )
    ).mappings().all()

    roles: list[str] = []
    campus_ids: list[str] = []
    has_all_campus_access = False

    for row in role_rows:
        role_code = row["role_code"]
        if role_code not in roles:
            roles.append(role_code)
        if row["campus_id"] is None:
            has_all_campus_access = True
        elif row["campus_id"] not in campus_ids:
            campus_ids.append(row["campus_id"])

    if "SUPER_ADMIN" in roles:
        has_all_campus_access = True

    perm_rows = (
        await db.execute(
            text(
                """
                SELECT DISTINCT rp.permission_code
                FROM user_role_assignments ura
                JOIN role_permissions rp ON rp.role_id = ura.role_id
                WHERE ura.user_id = CAST(:user_id AS uuid)
                ORDER BY rp.permission_code
                """
            ),
            {"user_id": user_id},
        )
    ).scalars().all()

    return AuthenticatedUser(
        user_id=user_row["id"],
        tenant_id=tenant_id,
        username=user_row["username"],
        email=user_row["email"],
        phone=user_row["phone"],
        full_name_en=user_row["full_name_en"],
        full_name_ar=user_row["full_name_ar"],
        preferred_locale=user_row["preferred_locale"],
        roles=roles,
        campus_ids=campus_ids,
        has_all_campus_access=has_all_campus_access,
        permissions=list(perm_rows),
        token_jti=token_jti,
    )


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> AuthenticatedUser:
    """Validates Bearer JWT, enforces tenant isolation, and binds `app.current_user_id`."""
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_jwt_token(credentials.credentials, expected_type="access")
    if payload["tenant_id"] != tenant.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token tenant mismatch. Cross-tenant access is forbidden.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if await is_token_revoked(tenant.tenant_id, payload["jti"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has been revoked.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await load_user_rbac_context(
        db,
        user_id=str(payload["sub"]),
        tenant_id=tenant.tenant_id,
        token_jti=str(payload["jti"]),
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
    await set_pg_audit_actor(db, user.user_id, client_ip=client_ip)
    request.state.user = user
    return user


def require_permission(perm_code: str) -> Callable[..., Any]:
    """FastAPI dependency enforcing wildcard RBAC permission + PG audit actor session context."""

    async def _permission_dependency(
        current_user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if not has_permission(current_user.permissions, perm_code):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required permission: {perm_code}",
            )
        return current_user

    return _permission_dependency
