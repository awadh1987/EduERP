"""Platform Super Admin Control Plane Router & Standalone Per-School CMS / Media Router."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, require_permission
from app.core.state_machines import validate_tenant_transition
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    encrypt_secret,
    get_tenant_db,
    invalidate_tenant_cache,
    resolve_tenant,
    settings,
    verify_external_db_connection,
)

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
ALLOWED_MEDIA_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".svg", ".ico", ".pdf", ".docx", ".xlsx"}
)


async def require_platform_super_admin(
    x_platform_admin_key: str | None = Header(default=None, alias="X-Platform-Admin-Key"),
) -> str:
    """Validates Platform Super Admin API Key using constant-time comparison."""
    expected = (settings.PLATFORM_ADMIN_API_KEY or "").strip()
    if not expected or expected.upper().startswith("CHANGE_ME"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Platform Super Admin API key is not configured.",
        )
    if not x_platform_admin_key or not hmac.compare_digest(x_platform_admin_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Platform-Admin-Key header.",
        )
    return "platform_super_admin"


super_admin_router = APIRouter(
    prefix="/control/v1",
    tags=["Platform Super Admin Control Plane"],
)

cms_router = APIRouter(
    prefix="/api/v1/cms",
    tags=["School Public CMS & Media"],
)


class ExternalDbConfig(BaseModel):
    db_host: str = Field(min_length=2, max_length=255)
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = Field(min_length=2, max_length=100)
    db_user: str = Field(min_length=2, max_length=100)
    db_password: str = Field(min_length=4)
    db_ssl_mode: str = Field(
        default="require",
        pattern="^(disable|allow|prefer|require|verify-ca|verify-full)$",
    )


class TenantProvisionRequest(BaseModel):
    slug: str = Field(min_length=3, max_length=63)
    custom_domain: str | None = None
    name_en: str = Field(min_length=2, max_length=255)
    name_ar: str = Field(min_length=2, max_length=255)
    institution_type: str = Field(default="K12", pattern="^(K12|COLLEGE|MULTI_CAMPUS)$")
    institution_sector: str = Field(default="PRIVATE", pattern="^(PRIVATE|PUBLIC)$")
    deployment_mode: str = Field(default="CLOUD", pattern="^(CLOUD|SELF_HOSTED|HYBRID_EDGE)$")
    default_locale: str = Field(default="ar", pattern="^(ar|en)$")
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    hide_platform_branding: bool = False
    storage_quota_mb: int = Field(default=5120, ge=256, le=1048576)
    external_db: ExternalDbConfig | None = None


class LandingPageUpsertRequest(BaseModel):
    hero_title_en: str = Field(min_length=2, max_length=255)
    hero_title_ar: str = Field(min_length=2, max_length=255)
    hero_subtitle_en: str | None = None
    hero_subtitle_ar: str | None = None
    about_en: str | None = None
    about_ar: str | None = None
    admissions_open: bool = True
    sections_json: list[dict[str, Any]] = Field(default_factory=list)
    contact_json: dict[str, Any] = Field(default_factory=dict)
    seo_meta_json: dict[str, Any] = Field(default_factory=dict)
    is_published: bool = True


# ------------------------------------------------------------------
# Control Plane Endpoints (Super Admin & On-Demand SSL Verification)
# ------------------------------------------------------------------
@super_admin_router.get("/domains/verify")
async def verify_custom_domain_for_tls(
    domain: str = Query(..., min_length=3, max_length=255),
) -> dict[str, Any]:
    """Internal webhook for Caddy/Nginx on-demand TLS certificate issuance."""
    normalized = domain.strip().lower()
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT slug, status
                    FROM tenants
                    WHERE LOWER(custom_domain) = :domain
                      AND status = 'ACTIVE'
                    LIMIT 1
                    """
                ),
                {"domain": normalized},
            )
        ).mappings().first()

    if not row:
        raise HTTPException(status_code=404, detail="Domain not registered to an active tenant.")
    return {"allowed": True, "slug": row["slug"]}


@super_admin_router.get(
    "/super-admin/tenants",
    dependencies=[Depends(require_platform_super_admin)],
)
async def list_tenants() -> list[dict[str, Any]]:
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, name_en, name_ar,
                           institution_type, institution_sector, deployment_mode,
                           db_provisioning_mode, db_host, db_port, db_name, db_ssl_mode,
                           status, hide_platform_branding, storage_quota_mb,
                           schema_version, created_at
                    FROM tenants
                    ORDER BY created_at DESC
                    """
                )
            )
        ).mappings().all()
    return [dict(r) for r in rows]


@super_admin_router.post(
    "/super-admin/tenants",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_platform_super_admin)],
)
async def provision_tenant(payload: TenantProvisionRequest) -> dict[str, Any]:
    slug = payload.slug.strip().lower()
    if not _SLUG_RE.match(slug):
        raise HTTPException(
            status_code=400,
            detail="Slug must be 3-63 lowercase alphanumeric characters or hyphens.",
        )

    custom_domain = payload.custom_domain.strip().lower() if payload.custom_domain else None

    if payload.external_db:
        await verify_external_db_connection(
            db_host=payload.external_db.db_host,
            db_port=payload.external_db.db_port,
            db_name=payload.external_db.db_name,
            db_user=payload.external_db.db_user,
            db_password=payload.external_db.db_password,
            ssl_mode=payload.external_db.db_ssl_mode,
        )
        provisioning_mode = "EXTERNAL_DEDICATED"
        db_host = payload.external_db.db_host
        db_port = payload.external_db.db_port
        db_name = payload.external_db.db_name
        db_user = payload.external_db.db_user
        db_password_encrypted = encrypt_secret(payload.external_db.db_password)
        db_ssl_mode = payload.external_db.db_ssl_mode
    else:
        provisioning_mode = "MANAGED_CLUSTER"
        safe_db_suffix = slug.replace("-", "_")
        db_host = "pgbouncer"
        db_port = 6432
        db_name = f"tenant_{safe_db_suffix}"
        db_user = f"usr_{safe_db_suffix[:40]}"
        db_password_encrypted = encrypt_secret(secrets.token_urlsafe(24))
        db_ssl_mode = "prefer"

    enabled_modules = {
        "lms": True,
        "transport": True,
        "library": True,
        "inventory": True,
        "hr": True,
        "public_school_mode": payload.institution_sector == "PUBLIC",
    }

    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO tenants (
                        slug, custom_domain, name_en, name_ar,
                        institution_type, institution_sector, deployment_mode,
                        db_provisioning_mode, db_host, db_port, db_name, db_user,
                        db_password_encrypted, db_ssl_mode, status, enabled_modules,
                        default_locale, currency_code, hide_platform_branding,
                        storage_quota_mb, schema_version
                    )
                    VALUES (
                        :slug, :custom_domain, :name_en, :name_ar,
                        :institution_type, :institution_sector, :deployment_mode,
                        :db_provisioning_mode, :db_host, :db_port, :db_name, :db_user,
                        :db_password_encrypted, :db_ssl_mode, 'ACTIVE', CAST(:enabled_modules AS jsonb),
                        :default_locale, :currency_code, :hide_platform_branding,
                        :storage_quota_mb, '0013_student_teacher_dossiers'
                    )
                    RETURNING id::text AS tenant_id, slug, custom_domain, db_host, db_name, status
                    """
                ),
                {
                    "slug": slug,
                    "custom_domain": custom_domain,
                    "name_en": payload.name_en,
                    "name_ar": payload.name_ar,
                    "institution_type": payload.institution_type,
                    "institution_sector": payload.institution_sector,
                    "deployment_mode": payload.deployment_mode,
                    "db_provisioning_mode": provisioning_mode,
                    "db_host": db_host,
                    "db_port": db_port,
                    "db_name": db_name,
                    "db_user": db_user,
                    "db_password_encrypted": db_password_encrypted,
                    "db_ssl_mode": db_ssl_mode,
                    "enabled_modules": json.dumps(enabled_modules),
                    "default_locale": payload.default_locale,
                    "currency_code": payload.currency_code.upper(),
                    "hide_platform_branding": payload.hide_platform_branding,
                    "storage_quota_mb": payload.storage_quota_mb,
                },
            )
        ).mappings().one()

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs
                    (actor_label, tenant_id, action, resource_type, resource_id, new_values)
                VALUES
                    ('platform_super_admin', CAST(:tid AS uuid), 'TENANT_PROVISION', 'tenants', :tid, CAST(:vals AS jsonb))
                """
            ),
            {
                "tid": row["tenant_id"],
                "vals": json.dumps({"slug": slug, "db_provisioning_mode": provisioning_mode}),
            },
        )
        await ctrl_db.commit()

    return dict(row)


@super_admin_router.patch(
    "/super-admin/tenants/{slug}/status",
    dependencies=[Depends(require_platform_super_admin)],
)
async def update_tenant_status(
    slug: str,
    new_status: str = Query(..., pattern="^(ACTIVE|SUSPENDED|PROVISIONING|ARCHIVED)$"),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        current = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, slug, custom_domain, status
                    FROM tenants
                    WHERE slug = :slug
                    FOR UPDATE
                    """
                ),
                {"slug": slug.lower()},
            )
        ).mappings().first()

        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        validated_status = validate_tenant_transition(current["status"], new_status)

        row = (
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenants
                    SET status = :new_status, updated_at = NOW()
                    WHERE id = CAST(:tid AS uuid)
                    RETURNING id::text, slug, custom_domain, status
                    """
                ),
                {"new_status": validated_status, "tid": current["id"]},
            )
        ).mappings().one()

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs
                    (actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values)
                VALUES
                    ('platform_super_admin', CAST(:tid AS uuid), 'TENANT_STATUS_UPDATE', 'tenants', :tid, CAST(:old_vals AS jsonb), CAST(:vals AS jsonb))
                """
            ),
            {
                "tid": row["id"],
                "old_vals": json.dumps({"status": current["status"]}),
                "vals": json.dumps({"status": validated_status}),
            },
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(row["slug"], row["custom_domain"])
    return dict(row)


# ------------------------------------------------------------------
# Per-School Standalone Landing Page CMS & Media Control Plane
# ------------------------------------------------------------------
@cms_router.get("/landing-page")
async def get_school_landing_page(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text, hero_title_en, hero_title_ar,
                       hero_subtitle_en, hero_subtitle_ar,
                       about_en, about_ar, admissions_open,
                       sections_json, contact_json, seo_meta_json,
                       is_published, updated_at
                FROM school_landing_pages
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    if not row:
        return {
            "slug": tenant.slug,
            "hero_title_en": f"Welcome to {tenant.slug.replace('-', ' ').title()}",
            "hero_title_ar": f"مرحباً بكم في {tenant.slug}",
            "admissions_open": True,
            "sections_json": [],
            "contact_json": {},
            "seo_meta_json": {},
            "is_published": True,
        }
    return {"slug": tenant.slug, **dict(row)}


@cms_router.put("/landing-page")
async def upsert_school_landing_page(
    payload: LandingPageUpsertRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(require_permission("admin.cms.write")),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text FROM school_landing_pages WHERE campus_id IS NULL LIMIT 1")
        )
    ).scalar_one_or_none()

    params = {
        "hero_title_en": payload.hero_title_en,
        "hero_title_ar": payload.hero_title_ar,
        "hero_subtitle_en": payload.hero_subtitle_en,
        "hero_subtitle_ar": payload.hero_subtitle_ar,
        "about_en": payload.about_en,
        "about_ar": payload.about_ar,
        "admissions_open": payload.admissions_open,
        "sections_json": json.dumps(payload.sections_json),
        "contact_json": json.dumps(payload.contact_json),
        "seo_meta_json": json.dumps(payload.seo_meta_json),
        "is_published": payload.is_published,
    }

    if existing:
        row = (
            await db.execute(
                text(
                    """
                    UPDATE school_landing_pages
                    SET hero_title_en = :hero_title_en,
                        hero_title_ar = :hero_title_ar,
                        hero_subtitle_en = :hero_subtitle_en,
                        hero_subtitle_ar = :hero_subtitle_ar,
                        about_en = :about_en,
                        about_ar = :about_ar,
                        admissions_open = :admissions_open,
                        sections_json = CAST(:sections_json AS jsonb),
                        contact_json = CAST(:contact_json AS jsonb),
                        seo_meta_json = CAST(:seo_meta_json AS jsonb),
                        is_published = :is_published,
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    RETURNING id::text, is_published, updated_at
                    """
                ),
                {**params, "id": existing},
            )
        ).mappings().one()
    else:
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO school_landing_pages (
                        campus_id, hero_title_en, hero_title_ar,
                        hero_subtitle_en, hero_subtitle_ar, about_en, about_ar,
                        admissions_open, sections_json, contact_json, seo_meta_json, is_published
                    )
                    VALUES (
                        NULL, :hero_title_en, :hero_title_ar,
                        :hero_subtitle_en, :hero_subtitle_ar, :about_en, :about_ar,
                        :admissions_open, CAST(:sections_json AS jsonb),
                        CAST(:contact_json AS jsonb), CAST(:seo_meta_json AS jsonb), :is_published
                    )
                    RETURNING id::text, is_published, updated_at
                    """
                ),
                params,
            )
        ).mappings().one()
    return dict(row)


@cms_router.get("/media")
async def list_media_assets(
    folder: str | None = None,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(require_permission("admin.cms.read")),
) -> list[dict[str, Any]]:
    if folder:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text, folder, original_filename, public_url,
                           mime_type, size_bytes, checksum_sha256, created_at
                    FROM media_assets
                    WHERE folder = :folder
                    ORDER BY created_at DESC
                    """
                ),
                {"folder": folder},
            )
        ).mappings().all()
    else:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text, folder, original_filename, public_url,
                           mime_type, size_bytes, checksum_sha256, created_at
                    FROM media_assets
                    ORDER BY created_at DESC
                    LIMIT 100
                    """
                )
            )
        ).mappings().all()
    return [dict(r) for r in rows]


@cms_router.post("/media/upload", status_code=status.HTTP_201_CREATED)
async def upload_media_asset(
    folder: str = Query(default="cms", pattern="^(branding|admissions|lms|receipts|cms|general)$"),
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(require_permission("admin.cms.write")),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    max_bytes = 10 * 1024 * 1024  # 10 MB per upload
    if len(raw_bytes) > max_bytes:
        raise HTTPException(status_code=413, detail="File exceeds 10 MB limit.")

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    safe_original = os.path.basename(file.filename or "upload.bin")
    ext = Path(safe_original).suffix.lower()[:10]
    if ext not in ALLOWED_MEDIA_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext}'. Allowed: {sorted(ALLOWED_MEDIA_EXTENSIONS)}",
        )
    stored_name = f"{uuid.uuid4().hex[:12]}{ext}"

    media_root_resolved = MEDIA_ROOT.resolve()
    target_dir = (media_root_resolved / tenant.slug / folder).resolve()
    if not target_dir.is_relative_to(media_root_resolved):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid media target path.")
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = (target_dir / stored_name).resolve()
    if not target_file.is_relative_to(target_dir):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid media file path.")
    target_file.write_bytes(raw_bytes)
    public_url = f"{MEDIA_BASE_URL}/{tenant.slug}/{folder}/{stored_name}"

    row = (
        await db.execute(
            text(
                """
                INSERT INTO media_assets
                    (folder, original_filename, public_url, mime_type, size_bytes, checksum_sha256)
                VALUES
                    (:folder, :original_filename, :public_url, :mime_type, :size_bytes, :checksum_sha256)
                RETURNING id::text, folder, original_filename, public_url, size_bytes, created_at
                """
            ),
            {
                "folder": folder,
                "original_filename": safe_original,
                "public_url": public_url,
                "mime_type": file.content_type or "application/octet-stream",
                "size_bytes": len(raw_bytes),
                "checksum_sha256": sha256,
            },
        )
    ).mappings().one()
    return dict(row)
