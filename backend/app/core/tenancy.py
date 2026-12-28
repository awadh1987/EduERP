from __future__ import annotations

import base64
import hashlib
import json
import os
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

import asyncpg
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request, status
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, settings

_PLACEHOLDER_PREFIXES = ("CHANGE_ME", "REPLACE_ME", "EXAMPLE_", "DEV_ONLY", "DUMMY_")


def _is_weak_or_placeholder_secret(value: str, min_length: int) -> bool:
    cleaned = (value or "").strip()
    if len(cleaned) < min_length:
        return True
    upper = cleaned.upper()
    if any(upper.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES):
        return True
    if cleaned.lower() in {"secret", "password", "admin", "default", "test", "demo"}:
        return True
    return False


def validate_production_secrets(env_map: dict[str, str] | None = None) -> list[str]:
    """Fail-fast startup validator enforcing strong secrets and disabled demo shortcuts in production.

    Returns an empty list when valid (or non-production). Raises RuntimeError in production
    when any required secret is missing, placeholder-prefixed, too short, or unsafe flags are set.
    """
    import os

    source = env_map if env_map is not None else os.environ
    app_env = (source.get("APP_ENV") or settings.APP_ENV or "development").strip().lower()
    if app_env not in {"production", "prod"}:
        return []

    errors: list[str] = []

    jwt_secret = source.get("JWT_SECRET_KEY", "")
    if _is_weak_or_placeholder_secret(jwt_secret, min_length=32):
        errors.append("JWT_SECRET_KEY must be set to a strong non-placeholder secret (>= 32 chars) in production.")

    enc_key = source.get("TENANT_DB_ENCRYPTION_KEY", settings.TENANT_DB_ENCRYPTION_KEY)
    if _is_weak_or_placeholder_secret(enc_key, min_length=32):
        errors.append("TENANT_DB_ENCRYPTION_KEY must be set to a strong non-placeholder secret (>= 32 chars) in production.")

    platform_key = source.get("PLATFORM_ADMIN_API_KEY", settings.PLATFORM_ADMIN_API_KEY)
    if _is_weak_or_placeholder_secret(platform_key, min_length=24):
        errors.append("PLATFORM_ADMIN_API_KEY must be set to a strong non-placeholder secret (>= 24 chars) in production.")

    webhook_secret = source.get("PAYMENT_WEBHOOK_SECRET", "")
    if _is_weak_or_placeholder_secret(webhook_secret, min_length=24):
        errors.append("PAYMENT_WEBHOOK_SECRET must be set to a strong non-placeholder secret (>= 24 chars) in production.")

    allow_demo_raw = str(source.get("ALLOW_DEMO_LOGIN", settings.ALLOW_DEMO_LOGIN)).strip().lower()
    if allow_demo_raw in {"1", "true", "yes", "on"}:
        errors.append("ALLOW_DEMO_LOGIN must be false in production.")

    cors_raw = source.get("CORS_ALLOWED_ORIGINS", "")
    cors_origins = [o.strip() for o in cors_raw.split(",") if o.strip()]
    if "*" in cors_origins:
        errors.append("CORS_ALLOWED_ORIGINS cannot contain wildcard '*' in production.")

    if errors:
        raise RuntimeError("Production startup security validation failed: " + " | ".join(errors))
    return []


def _get_fernet() -> Fernet:
    raw_key = (
        settings.TENANT_DB_ENCRYPTION_KEY
        or os.getenv("TENANT_DB_ENCRYPTION_KEY", "")
        or settings.DB_ENCRYPTION_KEY
        or os.getenv("DB_ENCRYPTION_KEY", "")
    ).strip()
    if not raw_key or raw_key.startswith("CHANGE_ME"):
        raise RuntimeError(
            "TENANT_DB_ENCRYPTION_KEY / DB_ENCRYPTION_KEY must be configured via environment variable before encrypting or decrypting tenant credentials."
        )
    digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(raw: str) -> str:
    return _get_fernet().encrypt(raw.encode("utf-8")).decode("utf-8")


def decrypt_secret(token: str) -> str:
    return _get_fernet().decrypt(token.encode("utf-8")).decode("utf-8")


@dataclass(slots=True)
class TenantContext:
    tenant_id: str
    slug: str
    custom_domain: str | None
    institution_type: str
    institution_sector: str
    status: str
    db_uri: str
    db_ssl_mode: str
    default_locale: str
    currency_code: str
    enabled_modules: dict[str, Any]
    branding_config: dict[str, Any]
    hide_platform_branding: bool
    workspace_policy_json: dict[str, Any] = field(default_factory=dict)
    name_en: str | None = None
    name_ar: str | None = None


PUBLIC_DIRECTORY_CACHE_KEY = "platform:public:institutions:directory"


# PgBouncer transaction pooling requires disabling asyncpg server-side prepared statements.
PGBOUNCER_ASYNC_CONNECT_ARGS: dict[str, Any] = {
    "statement_cache_size": 0,
    "prepared_statement_cache_size": 0,
}

control_engine: AsyncEngine = create_async_engine(
    settings.CONTROL_DATABASE_URL,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
    connect_args=dict(PGBOUNCER_ASYNC_CONNECT_ARGS),
)
ControlSessionLocal = async_sessionmaker(control_engine, expire_on_commit=False)

redis_client: Redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)

_tenant_engines: dict[str, AsyncEngine] = {}
_tenant_sessionmakers: dict[str, async_sessionmaker[AsyncSession]] = {}


def get_tenant_sessionmaker(tenant: TenantContext) -> async_sessionmaker[AsyncSession]:
    maker = _tenant_sessionmakers.get(tenant.tenant_id)
    if maker is not None:
        return maker

    connect_args: dict[str, Any] = dict(PGBOUNCER_ASYNC_CONNECT_ARGS)
    if tenant.db_ssl_mode in {"require", "verify-ca", "verify-full"}:
        connect_args["ssl"] = "require"

    pool_size = max(1, int(os.getenv("TENANT_DB_POOL_SIZE", "5")))
    max_overflow = max(0, int(os.getenv("TENANT_DB_MAX_OVERFLOW", "10")))
    engine = create_async_engine(
        tenant.db_uri,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        connect_args=connect_args,
    )
    maker = async_sessionmaker(engine, expire_on_commit=False)
    _tenant_engines[tenant.tenant_id] = engine
    _tenant_sessionmakers[tenant.tenant_id] = maker
    return maker


def extract_host_lookup(request: Request) -> tuple[str | None, str | None]:
    """Returns (slug, custom_domain) resolved from headers or Host."""
    header_slug = request.headers.get("X-Tenant-Slug")
    if header_slug:
        return header_slug.strip().lower(), None

    raw_host = request.headers.get("X-Forwarded-Host") or request.headers.get("host", "")
    host = raw_host.split(":")[0].strip().lower()
    if not host:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing Host or X-Tenant-Slug header.",
        )

    base = settings.BASE_DOMAIN.lower()
    suffix = f".{base}"
    if host == base or host in {f"www.{base}", f"admin.{base}", f"api.{base}"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Root platform host accessed without tenant context.",
        )

    if host.endswith(suffix):
        subdomain = host[: -len(suffix)]
        return subdomain, None

    return None, host


async def resolve_tenant(request: Request) -> TenantContext:
    if settings.EDGE_MODE and settings.EDGE_TENANT_DB_URL:
        return TenantContext(
            tenant_id="edge-local-tenant",
            slug="edge-local",
            custom_domain=None,
            institution_type="K12",
            institution_sector="PRIVATE",
            status="ACTIVE",
            db_uri=settings.EDGE_TENANT_DB_URL,
            db_ssl_mode="disable",
            default_locale="ar",
            currency_code="YER",
            enabled_modules={"lms": True, "transport": True, "library": True, "inventory": True, "hr": True},
            branding_config={},
            hide_platform_branding=False,
        )

    slug, custom_domain = extract_host_lookup(request)
    cache_key = f"tenant:meta:slug:{slug}" if slug else f"tenant:meta:domain:{custom_domain}"
    legacy_cache_key = f"tenant:slug:{slug}" if slug else f"tenant:domain:{custom_domain}"
    cached = await redis_client.get(cache_key) or await redis_client.get(legacy_cache_key)

    if cached:
        data = json.loads(cached)
    else:
        async with ControlSessionLocal() as session:
            if slug:
                stmt = text(
                    """
                    SELECT id::text, slug, custom_domain, name_en, name_ar,
                           institution_type, institution_sector,
                           status, db_host, db_port, db_name, db_user, db_password_encrypted,
                           COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                           default_locale, currency_code, enabled_modules,
                           COALESCE(workspace_policy_json, '{}'::jsonb) AS workspace_policy_json,
                           COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                           COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                    FROM tenants
                    WHERE slug = :slug
                    LIMIT 1
                    """
                )
                row = (await session.execute(stmt, {"slug": slug})).mappings().first()
            else:
                stmt = text(
                    """
                    SELECT t.id::text, t.slug,
                           COALESCE(d.domain, t.custom_domain) AS custom_domain,
                           t.name_en, t.name_ar,
                           t.institution_type, t.institution_sector,
                           t.status, t.db_host, t.db_port, t.db_name, t.db_user, t.db_password_encrypted,
                           COALESCE(t.db_ssl_mode, 'prefer') AS db_ssl_mode,
                           t.default_locale, t.currency_code, t.enabled_modules,
                           COALESCE(t.workspace_policy_json, '{}'::jsonb) AS workspace_policy_json,
                           COALESCE(t.branding_config, '{}'::jsonb) AS branding_config,
                           COALESCE(t.hide_platform_branding, FALSE) AS hide_platform_branding
                    FROM tenants t
                    LEFT JOIN tenant_custom_domains d
                      ON d.tenant_id = t.id
                     AND LOWER(d.domain) = :custom_domain
                     AND d.dns_status = 'VERIFIED'
                    WHERE d.id IS NOT NULL
                       OR (
                           LOWER(t.custom_domain) = :custom_domain
                           AND COALESCE(t.custom_domain_status, 'TLS_ACTIVE') IN ('DNS_VERIFIED', 'TLS_ACTIVE')
                       )
                    LIMIT 1
                    """
                )
                row = (
                    await session.execute(stmt, {"custom_domain": custom_domain})
                ).mappings().first()

        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="School tenant not found.")

        plain_pwd = decrypt_secret(row["db_password_encrypted"])
        db_uri = (
            f"postgresql+asyncpg://{row['db_user']}:{plain_pwd}"
            f"@{row['db_host']}:{row['db_port']}/{row['db_name']}"
        )
        branding_cfg = dict(row["branding_config"] or {})
        if row["name_ar"] and not branding_cfg.get("brand_name_ar"):
            branding_cfg["brand_name_ar"] = row["name_ar"]
        if row["name_en"] and not branding_cfg.get("brand_name_en"):
            branding_cfg["brand_name_en"] = row["name_en"]
        data = {
            "tenant_id": row["id"],
            "slug": row["slug"],
            "custom_domain": row["custom_domain"],
            "name_en": row["name_en"],
            "name_ar": row["name_ar"],
            "institution_type": row["institution_type"],
            "institution_sector": row["institution_sector"],
            "status": row["status"],
            "db_uri": db_uri,
            "db_ssl_mode": row["db_ssl_mode"],
            "default_locale": row["default_locale"],
            "currency_code": row["currency_code"],
            "enabled_modules": row["enabled_modules"],
            "branding_config": branding_cfg,
            "hide_platform_branding": row["hide_platform_branding"],
            "workspace_policy_json": row["workspace_policy_json"] or {},
        }
        serialized = json.dumps(data)
        await redis_client.setex(f"tenant:meta:slug:{row['slug']}", 300, serialized)
        await redis_client.setex(f"tenant:slug:{row['slug']}", 300, serialized)
        if row["custom_domain"]:
            dom = row["custom_domain"].lower()
            await redis_client.setex(f"tenant:meta:domain:{dom}", 300, serialized)
            await redis_client.setex(f"tenant:domain:{dom}", 300, serialized)

    if data["status"] != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Tenant account is {data['status']}.",
        )

    data.setdefault("workspace_policy_json", {})
    data.setdefault("name_en", None)
    data.setdefault("name_ar", None)
    tenant = TenantContext(**data)
    request.state.tenant = tenant
    return tenant


async def get_tenant_db(
    tenant: TenantContext = Depends(resolve_tenant),
) -> AsyncGenerator[AsyncSession, None]:
    session_maker = get_tenant_sessionmaker(tenant)
    async with session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def verify_external_db_connection(
    *,
    db_host: str,
    db_port: int,
    db_name: str,
    db_user: str,
    db_password: str,
    ssl_mode: str = "require",
) -> dict[str, Any]:
    """Tests external PostgreSQL server connectivity and version before onboarding."""
    ssl_arg = "require" if ssl_mode in {"require", "verify-ca", "verify-full"} else None
    conn = await asyncpg.connect(
        host=db_host,
        port=db_port,
        database=db_name,
        user=db_user,
        password=db_password,
        ssl=ssl_arg,
        timeout=10.0,
    )
    try:
        pg_version = await conn.fetchval("SELECT version()")
        can_create = await conn.fetchval(
            "SELECT has_database_privilege(current_user, current_database(), 'CREATE')"
        )
        if not can_create:
            raise ValueError("Provided DB user lacks CREATE privilege on the target database.")
        return {"ok": True, "postgres_version": pg_version}
    finally:
        await conn.close()


async def invalidate_tenant_cache(
    slug: str | None = None,
    custom_domain: str | None = None,
    *,
    tenant_id: str | None = None,
    extra_domains: list[str] | None = None,
) -> None:
    """Evicts TenantContext metadata & public root directory cache entries immediately."""
    resolved_slug = slug.strip().lower() if slug else None
    domains: set[str] = set()
    if custom_domain and custom_domain.strip():
        domains.add(custom_domain.strip().lower())
    for dom in extra_domains or []:
        if dom and dom.strip():
            domains.add(dom.strip().lower())

    if tenant_id:
        try:
            async with ControlSessionLocal() as ctrl_db:
                row = (
                    await ctrl_db.execute(
                        text(
                            "SELECT slug, custom_domain FROM tenants WHERE id = CAST(:tid AS uuid) LIMIT 1"
                        ),
                        {"tid": str(tenant_id)},
                    )
                ).mappings().first()
                if row:
                    if not resolved_slug and row.get("slug"):
                        resolved_slug = str(row["slug"]).strip().lower()
                    if row.get("custom_domain"):
                        domains.add(str(row["custom_domain"]).strip().lower())
                dom_rows = (
                    await ctrl_db.execute(
                        text(
                            "SELECT domain FROM tenant_custom_domains WHERE tenant_id = CAST(:tid AS uuid)"
                        ),
                        {"tid": str(tenant_id)},
                    )
                ).scalars().all()
                for d in dom_rows:
                    if d and str(d).strip():
                        domains.add(str(d).strip().lower())
        except Exception:
            pass

    keys: list[str] = [PUBLIC_DIRECTORY_CACHE_KEY]
    if resolved_slug:
        keys.extend(
            [
                f"tenant:meta:slug:{resolved_slug}",
                f"tenant:meta:{resolved_slug}",
                f"tenant:slug:{resolved_slug}",
            ]
        )
    if tenant_id:
        clean_tid = str(tenant_id).strip()
        keys.extend(
            [
                f"tenant:meta:id:{clean_tid}",
                f"tenant:id:{clean_tid}",
            ]
        )
    for clean_domain in domains:
        keys.extend(
            [
                f"tenant:meta:domain:{clean_domain}",
                f"tenant:meta:{clean_domain}",
                f"tenant:domain:{clean_domain}",
            ]
        )
    for key in dict.fromkeys(keys):
        await redis_client.delete(key)


async def evict_tenant_engine(tenant_id: str) -> None:
    """Disposes and evicts a cached per-tenant async SQLAlchemy engine (e.g., on DB host/cred rotation)."""
    _tenant_sessionmakers.pop(tenant_id, None)
    engine = _tenant_engines.pop(tenant_id, None)
    if engine is not None:
        await engine.dispose()


async def dispose_all_engines() -> None:
    for engine in _tenant_engines.values():
        await engine.dispose()
    _tenant_engines.clear()
    _tenant_sessionmakers.clear()
    await control_engine.dispose()
    await redis_client.aclose()
