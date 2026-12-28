"""Platform Super Admin Control Plane Router & Standalone Per-School CMS / Media Router."""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, Response, UploadFile, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing_gate import invalidate_billing_entitlements_cache
from app.core.security import (
    ACCESS_COOKIE_NAME,
    AuthenticatedUser,
    decode_jwt_token,
    hash_password,
    is_token_revoked,
    require_permission,
    verify_cookie_csrf,
)
from app.modules.auth.password_policy import (
    PLATFORM_ADMIN_PASSWORD_MIN_LENGTH,
    resolve_password_locale,
    validate_strong_password,
)
from app.core.sector_rules import (
    LEGACY_INSTITUTION_TYPE_ALIASES,
    get_sector_institution_policy,
    merge_effective_enabled_modules,
    normalize_institution_type,
    normalize_sector_type,
)
from app.core.state_machines import validate_tenant_transition
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    decrypt_secret,
    encrypt_secret,
    get_tenant_db,
    get_tenant_sessionmaker,
    invalidate_tenant_cache,
    redis_client,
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
    request: Request,
    x_platform_admin_key: str | None = Header(default=None, alias="X-Platform-Admin-Key"),
) -> str:
    """Validates Platform Super Admin via X-Platform-Admin-Key OR PLATFORM_SUPER_ADMIN JWT (Bearer/cookie)."""
    expected = (settings.PLATFORM_ADMIN_API_KEY or "").strip()
    if x_platform_admin_key and expected and not expected.upper().startswith("CHANGE_ME"):
        if hmac.compare_digest(x_platform_admin_key, expected):
            return "platform_super_admin"

    # Accept authenticated PLATFORM_SUPER_ADMIN JWT (Authorization Bearer or HttpOnly cookie)
    raw_token: str | None = None
    used_cookie = False
    auth_hdr = (request.headers.get("Authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        raw_token = auth_hdr[7:].strip()
    else:
        cookie_tok = request.cookies.get(ACCESS_COOKIE_NAME)
        if cookie_tok:
            raw_token = cookie_tok
            used_cookie = True

    if raw_token:
        claims = decode_jwt_token(raw_token, expected_type="access")
        roles = claims.get("roles") or []
        is_plat = (
            claims.get("scope") == "platform"
            or claims.get("is_platform_admin") is True
            or claims.get("tenant_id") == "platform"
        )
        if is_plat and "PLATFORM_SUPER_ADMIN" in roles:
            if used_cookie and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
                verify_cookie_csrf(request)
            jti = str(claims.get("jti") or "")
            if jti and await is_token_revoked("platform", jti):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Platform admin session has been revoked.",
                )
            user_id = str(claims.get("sub") or "")
            async with ControlSessionLocal() as ctrl_db:
                row = (
                    await ctrl_db.execute(
                        text(
                            "SELECT id::text AS id, email, is_active FROM platform_users WHERE id = CAST(:uid AS uuid) LIMIT 1"
                        ),
                        {"uid": user_id},
                    )
                ).mappings().first()
            if row and row["is_active"]:
                return f"platform_admin:{row['email']}"

    if not expected or expected.upper().startswith("CHANGE_ME"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Platform Super Admin API key is not configured.",
        )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Platform Super Admin authentication required.",
    )


super_admin_router = APIRouter(
    prefix="/control/v1",
    tags=["Platform Super Admin Control Plane"],
)

super_admin_ops_router = APIRouter(
    prefix="/api/v1/super-admin",
    tags=["Platform Super Admin Operations"],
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
    institution_type: str = Field(
        default="K12_SCHOOL",
        pattern="^(K12|COLLEGE|MULTI_CAMPUS|K12_SCHOOL|COLLEGE_UNIVERSITY|MULTI_CAMPUS_GROUP|TRAINING_INSTITUTE|KINDERGARTEN_NURSERY)$",
    )
    institution_sector: str = Field(default="PRIVATE", pattern="^(PRIVATE|PUBLIC|NON_PROFIT)$")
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


def _expand_institution_type_filter(raw_type: str) -> list[str]:
    norm = normalize_institution_type(raw_type)
    variants = [norm]
    for legacy, canon in LEGACY_INSTITUTION_TYPE_ALIASES.items():
        if canon == norm:
            variants.append(legacy)
    return variants


@super_admin_router.get(
    "/super-admin/tenants",
    dependencies=[Depends(require_platform_super_admin)],
)
async def list_tenants(
    institution_type: str | None = Query(default=None),
    sector_type: str | None = Query(default=None),
    institution_sector: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if institution_type and institution_type.strip():
        conds.append("institution_type = ANY(:inst_types)")
        params["inst_types"] = _expand_institution_type_filter(institution_type)
    eff_sector = (sector_type or institution_sector or "").strip()
    if eff_sector:
        conds.append("institution_sector = :sector")
        params["sector"] = normalize_sector_type(eff_sector)
    if status_filter and status_filter.strip():
        conds.append("status = :st")
        params["st"] = status_filter.strip().upper()

    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT id::text, slug, custom_domain, name_en, name_ar,
                           institution_type, institution_sector, deployment_mode,
                           db_provisioning_mode, db_host, db_port, db_name, db_ssl_mode,
                           status, enabled_modules,
                           COALESCE(workspace_policy_json, '{{}}'::jsonb) AS workspace_policy_json,
                           hide_platform_branding, storage_quota_mb, currency_code,
                           COALESCE(edge_kit_entitled, FALSE) AS edge_kit_entitled,
                           schema_version, created_at
                    FROM tenants
                    WHERE {' AND '.join(conds)}
                    ORDER BY created_at DESC
                    """
                ),
                params,
            )
        ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        policy = get_sector_institution_policy(item["institution_type"], item["institution_sector"])
        item["sector_type"] = policy.sector_type
        item["policy"] = policy.to_dict()
        item["effective_enabled_modules"] = merge_effective_enabled_modules(
            item["institution_type"],
            item["institution_sector"],
            workspace_modules=item.get("enabled_modules") if isinstance(item.get("enabled_modules"), dict) else None,
            super_admin_overrides=item.get("workspace_policy_json")
            if isinstance(item.get("workspace_policy_json"), dict)
            else None,
        )
        out.append(item)
    return out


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

    policy = get_sector_institution_policy(payload.institution_type, payload.institution_sector)
    enabled_modules = merge_effective_enabled_modules(
        payload.institution_type,
        payload.institution_sector,
    )
    workspace_policy_json = {
        **policy.to_dict(),
        "enabled_modules": enabled_modules,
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
                        workspace_policy_json, default_locale, currency_code,
                        hide_platform_branding, storage_quota_mb, schema_version
                    )
                    VALUES (
                        :slug, :custom_domain, :name_en, :name_ar,
                        :institution_type, :institution_sector, :deployment_mode,
                        :db_provisioning_mode, :db_host, :db_port, :db_name, :db_user,
                        :db_password_encrypted, :db_ssl_mode, 'ACTIVE', CAST(:enabled_modules AS jsonb),
                        CAST(:workspace_policy_json AS jsonb), :default_locale, :currency_code,
                        :hide_platform_branding, :storage_quota_mb, '0044_fixed_assets_custody_store_and_qr_maintenance'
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
                    "workspace_policy_json": json.dumps(workspace_policy_json),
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


@cms_router.delete("/media/{asset_id}")
async def delete_media_asset(
    asset_id: uuid.UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(require_permission("admin.cms.write")),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                DELETE FROM media_assets
                WHERE id = CAST(:aid AS uuid)
                RETURNING id::text AS id, public_url
                """
            ),
            {"aid": str(asset_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Media asset not found.")

    # Safely unlink confined file within tenant media root
    pub_url = str(row["public_url"] or "")
    prefix = f"{MEDIA_BASE_URL}/{tenant.slug}/"
    if pub_url.startswith(prefix):
        rel = pub_url[len(f"{MEDIA_BASE_URL}/"):]
        media_root_resolved = MEDIA_ROOT.resolve()
        candidate = (media_root_resolved / rel).resolve()
        if candidate.is_relative_to(media_root_resolved / tenant.slug) and candidate.is_file():
            try:
                candidate.unlink()
            except OSError:
                pass
    return {"status": "deleted", "id": row["id"]}


# ------------------------------------------------------------------
# Super Admin Operations API (/api/v1/super-admin/*)
# ------------------------------------------------------------------
class BulkTenantStatusRequest(BaseModel):
    tenant_ids: list[str] | None = Field(default=None, max_length=200)
    slugs: list[str] | None = Field(default=None, max_length=200)
    new_status: Literal["ACTIVE", "SUSPENDED"]


class BulkTenantExportRequest(BaseModel):
    tenant_ids: list[str] | None = Field(default=None, max_length=500)
    slugs: list[str] | None = Field(default=None, max_length=500)
    status: str | None = None
    format: Literal["XLSX", "CSV", "xlsx", "csv"] = "XLSX"


def _sa_sanitize_cell(val: Any) -> str:
    raw = "" if val is None else str(val)
    if raw and raw[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + raw
    return raw


@super_admin_ops_router.post("/tenants/bulk-status")
async def bulk_toggle_tenant_status(
    payload: BulkTenantStatusRequest,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    """Bulk toggles selected tenants between ACTIVE and SUSPENDED with audit logs & cache invalidation."""
    if not payload.tenant_ids and not payload.slugs:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide tenant_ids or slugs for bulk status update.",
        )

    conds: list[str] = []
    params: dict[str, Any] = {}
    if payload.tenant_ids:
        conds.append("id = ANY(CAST(:tids AS uuid[]))")
        params["tids"] = payload.tenant_ids
    if payload.slugs:
        conds.append("LOWER(slug) = ANY(:slugs)")
        params["slugs"] = [s.strip().lower() for s in payload.slugs]

    results: list[dict[str, Any]] = []
    updated_count = 0
    failed_count = 0
    to_invalidate: list[tuple[str, str | None]] = []

    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT id::text AS id, slug, custom_domain, status
                    FROM tenants
                    WHERE {' OR '.join(conds)}
                    FOR UPDATE
                    """
                ),
                params,
            )
        ).mappings().all()

        if not rows:
            raise HTTPException(status_code=404, detail="No matching tenants found.")

        for row in rows:
            if row["status"] == payload.new_status:
                updated_count += 1
                results.append(
                    {"tenant_id": row["id"], "slug": row["slug"], "status": row["status"], "ok": True, "error": None}
                )
                continue
            try:
                validate_tenant_transition(row["status"], payload.new_status)
                await ctrl_db.execute(
                    text("UPDATE tenants SET status = :st, updated_at = NOW() WHERE id = CAST(:tid AS uuid)"),
                    {"st": payload.new_status, "tid": row["id"]},
                )
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO platform_audit_logs (actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values)
                        VALUES (:actor, CAST(:tid AS uuid), 'TENANT_BULK_STATUS', 'tenants', :tid, CAST(:oldv AS jsonb), CAST(:newv AS jsonb))
                        """
                    ),
                    {
                        "actor": admin_label,
                        "tid": row["id"],
                        "oldv": json.dumps({"status": row["status"]}),
                        "newv": json.dumps({"status": payload.new_status}),
                    },
                )
                to_invalidate.append((row["slug"], row["custom_domain"]))
                updated_count += 1
                results.append(
                    {"tenant_id": row["id"], "slug": row["slug"], "status": payload.new_status, "ok": True, "error": None}
                )
            except HTTPException as exc:
                failed_count += 1
                results.append(
                    {"tenant_id": row["id"], "slug": row["slug"], "status": row["status"], "ok": False, "error": str(exc.detail)}
                )
        await ctrl_db.commit()

    for slug_val, cdom in to_invalidate:
        await invalidate_tenant_cache(slug_val, cdom)

    return {
        "new_status": payload.new_status,
        "updated_count": updated_count,
        "failed_count": failed_count,
        "results": results,
    }


@super_admin_ops_router.post(
    "/tenants/bulk-export",
    dependencies=[Depends(require_platform_super_admin)],
)
async def bulk_export_tenants(payload: BulkTenantExportRequest) -> Response:
    """Exports selected or all tenants as styled Platform-Branded XLSX or UTF-8 BOM CSV."""
    where = ["1=1"]
    params: dict[str, Any] = {}
    if payload.tenant_ids:
        where.append("id = ANY(CAST(:tids AS uuid[]))")
        params["tids"] = payload.tenant_ids
    if payload.slugs:
        where.append("LOWER(slug) = ANY(:slugs)")
        params["slugs"] = [s.strip().lower() for s in payload.slugs]
    if payload.status:
        where.append("status = :st")
        params["st"] = payload.status.strip().upper()

    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT id::text AS id, slug, custom_domain, name_en, name_ar,
                           institution_type, institution_sector, deployment_mode,
                           db_provisioning_mode, db_name, status, currency_code,
                           storage_quota_mb, schema_version, created_at
                    FROM tenants
                    WHERE {' AND '.join(where)}
                    ORDER BY created_at DESC
                    """
                ),
                params,
            )
        ).mappings().all()

    headers = [
        "Slug",
        "Name (EN)",
        "Name (AR)",
        "Custom Domain",
        "Type",
        "Sector",
        "Status",
        "Currency",
        "DB Mode",
        "DB Name",
        "Quota (MB)",
        "Schema Version",
        "Created At",
    ]
    data_rows = [
        [
            _sa_sanitize_cell(r["slug"]),
            _sa_sanitize_cell(r["name_en"]),
            _sa_sanitize_cell(r["name_ar"]),
            _sa_sanitize_cell(r["custom_domain"] or ""),
            _sa_sanitize_cell(r["institution_type"]),
            _sa_sanitize_cell(r["institution_sector"]),
            _sa_sanitize_cell(r["status"]),
            _sa_sanitize_cell(r["currency_code"]),
            _sa_sanitize_cell(r["db_provisioning_mode"]),
            _sa_sanitize_cell(r["db_name"]),
            str(r["storage_quota_mb"] or 0),
            _sa_sanitize_cell(r["schema_version"] or ""),
            r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"] or ""),
        ]
        for r in rows
    ]

    fmt = payload.format.strip().upper()
    if fmt == "CSV":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        writer.writerows(data_rows)
        return Response(
            content=buf.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="platform_tenants_export.csv"',
                "X-Export-Row-Count": str(len(data_rows)),
                "X-Branding-Scope": "platform",
            },
        )

    wb = Workbook()
    ws = wb.active
    ws.title = "Tenants"
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    ws.cell(
        row=1,
        column=1,
        value="School Education Cloud | سحابة التعليم المدرسي — Platform Tenants Export",
    ).font = Font(bold=True, size=12, color="1E3A8A")
    hdr_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF", size=10)
    thin = Side(border_style="thin", color="CBD5E1")
    bdr = Border(left=thin, right=thin, top=thin, bottom=thin)
    for c_idx, h in enumerate(headers, start=1):
        c = ws.cell(row=3, column=c_idx, value=h)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = bdr
        ws.column_dimensions[get_column_letter(c_idx)].width = 20
    for r_idx, row_vals in enumerate(data_rows, start=4):
        for c_idx, val in enumerate(row_vals, start=1):
            c = ws.cell(row=r_idx, column=c_idx, value=val)
            c.border = bdr
    ws.freeze_panes = "A4"
    out_buf = io.BytesIO()
    wb.save(out_buf)
    return Response(
        content=out_buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="platform_tenants_export.xlsx"',
            "X-Export-Row-Count": str(len(data_rows)),
            "X-Branding-Scope": "platform",
        },
    )


@super_admin_ops_router.get(
    "/tenants",
    dependencies=[Depends(require_platform_super_admin)],
)
async def list_tenants_v1(
    institution_type: str | None = Query(default=None),
    sector_type: str | None = Query(default=None),
    institution_sector: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    return await list_tenants(
        institution_type=institution_type,
        sector_type=sector_type,
        institution_sector=institution_sector,
        status_filter=status_filter,
    )


@super_admin_ops_router.post(
    "/tenants",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_platform_super_admin)],
)
async def provision_tenant_v1(payload: TenantProvisionRequest) -> dict[str, Any]:
    return await provision_tenant(payload)


@super_admin_ops_router.patch(
    "/tenants/{slug}/status",
    dependencies=[Depends(require_platform_super_admin)],
)
async def update_tenant_status_v1(
    slug: str,
    new_status: str = Query(..., pattern="^(ACTIVE|SUSPENDED|PROVISIONING|ARCHIVED)$"),
) -> dict[str, Any]:
    return await update_tenant_status(slug=slug, new_status=new_status)


class TenantPatchRequest(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=255)
    name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    custom_domain: str | None = None
    institution_type: str | None = Field(
        default=None,
        pattern="^(K12|COLLEGE|MULTI_CAMPUS|K12_SCHOOL|COLLEGE_UNIVERSITY|MULTI_CAMPUS_GROUP|TRAINING_INSTITUTE|KINDERGARTEN_NURSERY)$",
    )
    institution_sector: str | None = Field(default=None, pattern="^(PRIVATE|PUBLIC|NON_PROFIT)$")
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    hide_platform_branding: bool | None = None
    edge_kit_entitled: bool | None = None
    storage_quota_mb: int | None = Field(default=None, ge=256, le=1048576)
    workspace_policy_json: dict[str, Any] | None = None
    enabled_modules: dict[str, bool] | None = None


class SuperAdminTenantPolicyPatchRequest(BaseModel):
    institution_type: str | None = Field(
        default=None,
        pattern="^(K12|COLLEGE|MULTI_CAMPUS|K12_SCHOOL|COLLEGE_UNIVERSITY|MULTI_CAMPUS_GROUP|TRAINING_INSTITUTE|KINDERGARTEN_NURSERY)$",
    )
    institution_sector: str | None = Field(default=None, pattern="^(PRIVATE|PUBLIC|NON_PROFIT)$")
    accounting_mode: Literal[
        "IFRS_COMMERCIAL", "IPSAS_PUBLIC_BUDGET", "NON_PROFIT_FUND"
    ] | None = None
    equity_module_mode: Literal[
        "SHAREHOLDERS_EQUITY", "GOVERNMENT_APPROPRIATIONS", "ENDOWMENTS_AND_DONORS"
    ] | None = None
    budget_enforcement: Literal[
        "ADVISORY", "STRICT_ENCUMBRANCE_BLOCK", "FUND_RESTRICTED"
    ] | None = None
    tuition_billing_mode: Literal[
        "COMMERCIAL_INSTALLMENTS",
        "STATUTORY_AND_SUBSIDY",
        "CREDIT_HOUR_AND_PROGRAM",
        "COHORT_PER_COURSE",
        "MONTHLY_SUBSCRIPTION",
    ] | None = None
    portal_mode: Literal[
        "PARENT_AND_STUDENT",
        "STUDENT_SELF_SERVICE",
        "TRAINEE_PORTAL",
        "PARENT_CARE_LOG",
    ] | None = None
    allow_late_fees: bool | None = None
    enabled_modules: dict[str, bool] | None = None
    workspace_policy_json: dict[str, Any] | None = None
    reset_to_canonical: bool = False


@super_admin_ops_router.get("/tenants/{slug}/policy")
@super_admin_router.get("/super-admin/tenants/{slug}/policy")
async def get_super_admin_tenant_policy(
    slug: str,
    _admin: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, slug, custom_domain, name_en, name_ar,
                           institution_type, institution_sector, status,
                           enabled_modules,
                           COALESCE(workspace_policy_json, '{}'::jsonb) AS workspace_policy_json
                    FROM tenants
                    WHERE LOWER(slug) = :slug
                    LIMIT 1
                    """
                ),
                {"slug": slug.strip().lower()},
            )
        ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    policy = get_sector_institution_policy(row["institution_type"], row["institution_sector"])
    effective_modules = merge_effective_enabled_modules(
        row["institution_type"],
        row["institution_sector"],
        workspace_modules=row["enabled_modules"] if isinstance(row["enabled_modules"], dict) else None,
        super_admin_overrides=row["workspace_policy_json"]
        if isinstance(row["workspace_policy_json"], dict)
        else None,
    )
    return {
        "tenant_id": row["id"],
        "slug": row["slug"],
        "name_en": row["name_en"],
        "name_ar": row["name_ar"],
        "institution_type": policy.institution_type,
        "institution_sector": policy.sector_type,
        "sector_type": policy.sector_type,
        "canonical_policy": policy.to_dict(),
        "workspace_policy_json": row["workspace_policy_json"] or {},
        "enabled_modules": effective_modules,
    }


@super_admin_ops_router.patch("/tenants/{slug}/policy")
@super_admin_router.patch("/super-admin/tenants/{slug}/policy")
async def patch_super_admin_tenant_policy(
    slug: str,
    payload: SuperAdminTenantPolicyPatchRequest,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        current = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, slug, custom_domain, institution_type, institution_sector,
                           status, db_host, db_port, db_name, db_user, db_password_encrypted,
                           COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                           default_locale, currency_code, enabled_modules,
                           COALESCE(workspace_policy_json, '{}'::jsonb) AS workspace_policy_json,
                           COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                           COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                    FROM tenants
                    WHERE LOWER(slug) = :slug
                    FOR UPDATE
                    """
                ),
                {"slug": slug.strip().lower()},
            )
        ).mappings().first()
        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        next_inst = payload.institution_type or current["institution_type"]
        next_sector = payload.institution_sector or current["institution_sector"]
        canonical = get_sector_institution_policy(next_inst, next_sector)

        if payload.reset_to_canonical:
            new_policy_json: dict[str, Any] = {
                **canonical.to_dict(),
                "enabled_modules": merge_effective_enabled_modules(next_inst, next_sector),
            }
            new_enabled_modules = dict(new_policy_json["enabled_modules"])
        else:
            new_policy_json = dict(current["workspace_policy_json"] or {})
            if payload.workspace_policy_json:
                new_policy_json.update(payload.workspace_policy_json)
            for k in (
                "accounting_mode",
                "equity_module_mode",
                "budget_enforcement",
                "tuition_billing_mode",
                "portal_mode",
            ):
                val = getattr(payload, k)
                if val is not None:
                    new_policy_json[k] = val
            if payload.allow_late_fees is not None:
                new_policy_json["allow_commercial_late_fees"] = payload.allow_late_fees
                new_policy_json["allow_late_fees"] = payload.allow_late_fees

            existing_mods = merge_effective_enabled_modules(
                next_inst,
                next_sector,
                workspace_modules=current["enabled_modules"] if isinstance(current["enabled_modules"], dict) else None,
                super_admin_overrides=new_policy_json,
            )
            if payload.enabled_modules is not None:
                for mk, mv in payload.enabled_modules.items():
                    existing_mods[str(mk)] = bool(mv)
            new_enabled_modules = existing_mods
            new_policy_json["enabled_modules"] = new_enabled_modules

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET institution_type = :inst,
                    institution_sector = :sec,
                    enabled_modules = CAST(:mods AS jsonb),
                    workspace_policy_json = CAST(:pol AS jsonb),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "tid": current["id"],
                "inst": canonical.institution_type,
                "sec": canonical.sector_type,
                "mods": json.dumps(new_enabled_modules),
                "pol": json.dumps(new_policy_json),
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), 'TENANT_POLICY_OVERRIDE', 'tenants', :tid,
                    CAST(:oldv AS jsonb), CAST(:newv AS jsonb)
                )
                """
            ),
            {
                "actor": admin_label,
                "tid": current["id"],
                "oldv": json.dumps(
                    {
                        "institution_type": current["institution_type"],
                        "institution_sector": current["institution_sector"],
                        "workspace_policy_json": current["workspace_policy_json"],
                    }
                ),
                "newv": json.dumps(
                    {
                        "institution_type": canonical.institution_type,
                        "institution_sector": canonical.sector_type,
                        "workspace_policy_json": new_policy_json,
                    }
                ),
            },
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(current["slug"], current["custom_domain"])

    # Best-effort sync to isolated tenant DB `institution_workspace_settings`
    try:
        plain_pwd = decrypt_secret(current["db_password_encrypted"])
        tenant_db_uri = (
            f"postgresql+asyncpg://{current['db_user']}:{plain_pwd}"
            f"@{current['db_host']}:{current['db_port']}/{current['db_name']}"
        )
        tctx = TenantContext(
            tenant_id=current["id"],
            slug=current["slug"],
            custom_domain=current["custom_domain"],
            institution_type=canonical.institution_type,
            institution_sector=canonical.sector_type,
            status=current["status"],
            db_uri=tenant_db_uri,
            db_ssl_mode=current["db_ssl_mode"],
            default_locale=current["default_locale"],
            currency_code=current["currency_code"],
            enabled_modules=new_enabled_modules,
            branding_config=current["branding_config"] or {},
            hide_platform_branding=bool(current["hide_platform_branding"]),
            workspace_policy_json=new_policy_json,
        )
        maker = get_tenant_sessionmaker(tctx)
        async with maker() as tdb:
            has_tbl = (
                await tdb.execute(
                    text("SELECT to_regclass('public.institution_workspace_settings') IS NOT NULL")
                )
            ).scalar_one()
            if has_tbl:
                existing_id = (
                    await tdb.execute(text("SELECT id::text FROM institution_workspace_settings LIMIT 1"))
                ).scalar_one_or_none()
                acc_mode = new_policy_json.get("accounting_mode") or canonical.accounting_mode
                eq_mode = new_policy_json.get("equity_module_mode") or canonical.equity_module_mode
                bud_mode = new_policy_json.get("budget_enforcement") or canonical.budget_enforcement
                tui_mode = new_policy_json.get("tuition_billing_mode") or canonical.tuition_billing_mode
                por_mode = new_policy_json.get("portal_mode") or canonical.portal_mode
                allow_late = bool(
                    new_policy_json.get(
                        "allow_late_fees",
                        new_policy_json.get("allow_commercial_late_fees", canonical.allow_commercial_late_fees),
                    )
                )
                if existing_id:
                    await tdb.execute(
                        text(
                            """
                            UPDATE institution_workspace_settings
                            SET institution_type = :inst,
                                sector_type = :sec,
                                accounting_mode = :acc,
                                equity_module_mode = :eq,
                                budget_enforcement = :bud,
                                tuition_billing_mode = :tui,
                                portal_mode = :por,
                                enabled_modules_json = CAST(:mods AS jsonb),
                                allow_late_fees = :late,
                                updated_at = NOW()
                            WHERE id = CAST(:id AS uuid)
                            """
                        ),
                        {
                            "id": existing_id,
                            "inst": canonical.institution_type,
                            "sec": canonical.sector_type,
                            "acc": acc_mode,
                            "eq": eq_mode,
                            "bud": bud_mode,
                            "tui": tui_mode,
                            "por": por_mode,
                            "mods": json.dumps(new_enabled_modules),
                            "late": allow_late,
                        },
                    )
                else:
                    await tdb.execute(
                        text(
                            """
                            INSERT INTO institution_workspace_settings (
                                institution_type, sector_type, accounting_mode,
                                equity_module_mode, budget_enforcement, tuition_billing_mode,
                                portal_mode, enabled_modules_json, allow_late_fees
                            )
                            VALUES (
                                :inst, :sec, :acc, :eq, :bud, :tui, :por,
                                CAST(:mods AS jsonb), :late
                            )
                            """
                        ),
                        {
                            "inst": canonical.institution_type,
                            "sec": canonical.sector_type,
                            "acc": acc_mode,
                            "eq": eq_mode,
                            "bud": bud_mode,
                            "tui": tui_mode,
                            "por": por_mode,
                            "mods": json.dumps(new_enabled_modules),
                            "late": allow_late,
                        },
                    )
                await tdb.commit()
    except Exception:
        pass

    return {
        "tenant_id": current["id"],
        "slug": current["slug"],
        "institution_type": canonical.institution_type,
        "institution_sector": canonical.sector_type,
        "sector_type": canonical.sector_type,
        "canonical_policy": canonical.to_dict(),
        "workspace_policy_json": new_policy_json,
        "enabled_modules": new_enabled_modules,
    }


@super_admin_ops_router.patch("/tenants/{slug}")
async def update_tenant_metadata_v1(
    slug: str,
    payload: TenantPatchRequest,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No tenant fields supplied.")
    sets = []
    params: dict[str, Any] = {"slug": slug.strip().lower()}
    for k, v in data.items():
        if k == "currency_code":
            v = str(v).upper()
        elif k == "custom_domain":
            v = str(v).strip().lower() or None
        if k in ("workspace_policy_json", "enabled_modules"):
            sets.append(f"{k} = CAST(:{k} AS jsonb)")
            params[k] = json.dumps(v)
        else:
            sets.append(f"{k} = :{k}")
            params[k] = v
    sets.append("updated_at = NOW()")
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    f"""
                    UPDATE tenants
                    SET {', '.join(sets)}
                    WHERE LOWER(slug) = :slug
                    RETURNING id::text AS id, slug, custom_domain, name_en, name_ar,
                              institution_type, institution_sector, currency_code,
                              hide_platform_branding,
                              COALESCE(edge_kit_entitled, FALSE) AS edge_kit_entitled,
                              storage_quota_mb, status
                    """
                ),
                params,
            )
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Tenant not found.")
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (actor_label, tenant_id, action, resource_type, resource_id, new_values)
                VALUES (:actor, CAST(:tid AS uuid), 'TENANT_UPDATED', 'tenants', :tid, CAST(:vals AS jsonb))
                """
            ),
            {"actor": admin_label, "tid": row["id"], "vals": json.dumps(data)},
        )
        await ctrl_db.commit()
    await invalidate_tenant_cache(row["slug"], row["custom_domain"])
    await invalidate_billing_entitlements_cache(
        row["id"], slug=row["slug"], custom_domain=row["custom_domain"]
    )
    return dict(row)


@super_admin_ops_router.delete("/tenants/{slug}")
async def archive_tenant_v1(
    slug: str,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenants
                    SET status = 'ARCHIVED', updated_at = NOW()
                    WHERE LOWER(slug) = :slug
                    RETURNING id::text AS id, slug, custom_domain, status
                    """
                ),
                {"slug": slug.strip().lower()},
            )
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Tenant not found.")
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (actor_label, tenant_id, action, resource_type, resource_id, new_values)
                VALUES (:actor, CAST(:tid AS uuid), 'TENANT_ARCHIVED', 'tenants', :tid, '{"status":"ARCHIVED"}'::jsonb)
                """
            ),
            {"actor": admin_label, "tid": row["id"]},
        )
        await ctrl_db.commit()
    await invalidate_tenant_cache(row["slug"], row["custom_domain"])
    return dict(row)


class PlatformUserCreateRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    full_name_en: str = Field(..., min_length=2, max_length=255)
    full_name_ar: str = Field(..., min_length=2, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    platform_role: str = Field(default="PLATFORM_SUPER_ADMIN", max_length=50)
    password: str = Field(..., min_length=1, max_length=128)
    locale: str | None = Field(default=None, max_length=16)


class PlatformUserPatchRequest(BaseModel):
    full_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    platform_role: str | None = Field(default=None, max_length=50)
    is_active: bool | None = None
    new_password: str | None = Field(default=None, min_length=1, max_length=128)
    locale: str | None = Field(default=None, max_length=16)


@super_admin_ops_router.get("/users")
async def list_platform_users(
    _admin: str = Depends(require_platform_super_admin),
) -> list[dict[str, Any]]:
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, email, phone, full_name_en, full_name_ar,
                           platform_role, is_active, last_login_at, created_at
                    FROM platform_users
                    ORDER BY created_at DESC
                    """
                )
            )
        ).mappings().all()
    out = []
    for r in rows:
        item = dict(r)
        for k in ("last_login_at", "created_at"):
            if item.get(k) is not None and hasattr(item[k], "isoformat"):
                item[k] = item[k].isoformat()
        out.append(item)
    return out


@super_admin_ops_router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_platform_user(
    payload: PlatformUserCreateRequest,
    request: Request,
    locale: str | None = Query(default=None),
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    req_locale = resolve_password_locale(
        request.headers.get("Accept-Language"),
        locale or payload.locale,
    )
    is_ar = req_locale == "ar"
    try:
        validate_strong_password(
            payload.password,
            locale=req_locale,
            min_length=PLATFORM_ADMIN_PASSWORD_MIN_LENGTH,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    email_clean = payload.email.strip().lower()
    async with ControlSessionLocal() as ctrl_db:
        exists = (
            await ctrl_db.execute(
                text("SELECT 1 FROM platform_users WHERE LOWER(email) = :em LIMIT 1"),
                {"em": email_clean},
            )
        ).first()
        if exists:
            raise HTTPException(
                status_code=409,
                detail=(
                    "يوجد مشرف منصة مسجل بهذا البريد الإلكتروني مسبقاً."
                    if is_ar
                    else "Platform user with this email already exists."
                ),
            )
        row = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO platform_users (
                        email, phone, password_hash, full_name_en, full_name_ar, platform_role, is_active
                    )
                    VALUES (:em, :ph, :pwd, :fen, :far, :role, TRUE)
                    RETURNING id::text AS id, email, phone, full_name_en, full_name_ar, platform_role, is_active, created_at
                    """
                ),
                {
                    "em": email_clean,
                    "ph": payload.phone.strip() if payload.phone else None,
                    "pwd": hash_password(payload.password),
                    "fen": payload.full_name_en.strip(),
                    "far": payload.full_name_ar.strip(),
                    "role": payload.platform_role.strip().upper(),
                },
            )
        ).mappings().one()
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (actor_label, action, resource_type, resource_id, new_values)
                VALUES (:actor, 'PLATFORM_USER_CREATED', 'platform_users', :uid, CAST(:vals AS jsonb))
                """
            ),
            {"actor": admin_label, "uid": row["id"], "vals": json.dumps({"email": email_clean})},
        )
        await ctrl_db.commit()
    res = dict(row)
    if hasattr(res.get("created_at"), "isoformat"):
        res["created_at"] = res["created_at"].isoformat()
    return res


@super_admin_ops_router.patch("/users/{user_id}")
async def update_platform_user(
    user_id: uuid.UUID,
    payload: PlatformUserPatchRequest,
    request: Request,
    locale: str | None = Query(default=None),
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    req_locale = resolve_password_locale(
        request.headers.get("Accept-Language"),
        locale or payload.locale,
    )
    is_ar = req_locale == "ar"
    sets: list[str] = []
    params: dict[str, Any] = {"uid": str(user_id)}
    if payload.full_name_en is not None:
        sets.append("full_name_en = :fen")
        params["fen"] = payload.full_name_en.strip()
    if payload.full_name_ar is not None:
        sets.append("full_name_ar = :far")
        params["far"] = payload.full_name_ar.strip()
    if payload.phone is not None:
        sets.append("phone = :ph")
        params["ph"] = payload.phone.strip() or None
    if payload.platform_role is not None:
        sets.append("platform_role = :role")
        params["role"] = payload.platform_role.strip().upper()
    if payload.is_active is not None:
        sets.append("is_active = :act")
        params["act"] = payload.is_active
    if payload.new_password is not None:
        try:
            validate_strong_password(
                payload.new_password,
                locale=req_locale,
                min_length=PLATFORM_ADMIN_PASSWORD_MIN_LENGTH,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sets.append("password_hash = :pwd")
        sets.append("password_changed_at = NOW()")
        params["pwd"] = hash_password(payload.new_password)
    if not sets:
        raise HTTPException(
            status_code=400,
            detail="لم يتم إرسال أي حقول للتحديث." if is_ar else "No fields supplied.",
        )
    sets.append("updated_at = NOW()")
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    f"""
                    UPDATE platform_users
                    SET {', '.join(sets)}
                    WHERE id = CAST(:uid AS uuid)
                    RETURNING id::text AS id, email, phone, full_name_en, full_name_ar, platform_role, is_active
                    """
                ),
                params,
            )
        ).mappings().first()
        if not row:
            raise HTTPException(
                status_code=404,
                detail="لم يتم العثور على مشرف المنصة." if is_ar else "Platform user not found.",
            )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (actor_label, action, resource_type, resource_id, new_values)
                VALUES (:actor, 'PLATFORM_USER_UPDATED', 'platform_users', :uid, CAST(:vals AS jsonb))
                """
            ),
            {"actor": admin_label, "uid": str(user_id), "vals": json.dumps({"email": row["email"]})},
        )
        await ctrl_db.commit()
    return dict(row)


@super_admin_ops_router.delete("/users/{user_id}")
async def deactivate_platform_user(
    user_id: uuid.UUID,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        active_cnt = int(
            (await ctrl_db.execute(text("SELECT COUNT(*)::int FROM platform_users WHERE is_active = TRUE"))).scalar_one()
            or 0
        )
        if active_cnt <= 1:
            raise HTTPException(status_code=409, detail="Cannot deactivate the last active Platform Super Admin.")
        row = (
            await ctrl_db.execute(
                text(
                    """
                    UPDATE platform_users
                    SET is_active = FALSE, updated_at = NOW()
                    WHERE id = CAST(:uid AS uuid)
                    RETURNING id::text AS id, email, is_active
                    """
                ),
                {"uid": str(user_id)},
            )
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Platform user not found.")
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (actor_label, action, resource_type, resource_id, new_values)
                VALUES (:actor, 'PLATFORM_USER_DEACTIVATED', 'platform_users', :uid, CAST(:vals AS jsonb))
                """
            ),
            {"actor": admin_label, "uid": str(user_id), "vals": '{"is_active": false}'},
        )
        await ctrl_db.commit()
    return dict(row)


@super_admin_ops_router.get("/system-health")
async def get_platform_system_health(
    _admin: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    import shutil
    import time as _time

    t0 = _time.perf_counter()
    db_ok = False
    tenant_counts: dict[str, int] = {}
    active_subs = 0
    try:
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(text("SELECT 1"))
            db_ok = True
            t_rows = (
                await ctrl_db.execute(
                    text("SELECT status, COUNT(*)::int AS cnt FROM tenants GROUP BY status")
                )
            ).mappings().all()
            tenant_counts = {str(r["status"]): int(r["cnt"]) for r in t_rows}
            active_subs = int(
                (
                    await ctrl_db.execute(
                        text("SELECT COUNT(*)::int FROM tenant_subscriptions WHERE status IN ('ACTIVE','TRIALING')")
                    )
                ).scalar_one()
                or 0
            )
    except Exception:
        db_ok = False
    db_latency_ms = round((_time.perf_counter() - t0) * 1000, 1)

    t1 = _time.perf_counter()
    redis_ok = False
    try:
        redis_ok = bool(await redis_client.ping())
    except Exception:
        redis_ok = False
    redis_latency_ms = round((_time.perf_counter() - t1) * 1000, 1)

    media_usage = shutil.disk_usage(MEDIA_ROOT if MEDIA_ROOT.exists() else Path("/"))
    return {
        "status": "healthy" if (db_ok and redis_ok) else "degraded",
        "control_db": {"ok": db_ok, "latency_ms": db_latency_ms},
        "redis": {"ok": redis_ok, "latency_ms": redis_latency_ms},
        "tenants": {
            "total": sum(tenant_counts.values()),
            "by_status": tenant_counts,
            "active_subscriptions": active_subs,
        },
        "storage": {
            "total_gb": round(media_usage.total / (1024**3), 2),
            "used_gb": round(media_usage.used / (1024**3), 2),
            "free_gb": round(media_usage.free / (1024**3), 2),
        },
        "base_domain": settings.BASE_DOMAIN,
        "edge_mode": settings.EDGE_MODE,
    }


@super_admin_ops_router.get("/audit-logs")
async def list_platform_audit_logs(
    action: str | None = Query(default=None),
    tenant_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _admin: str = Depends(require_platform_super_admin),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {"lim": limit, "off": offset}
    if action:
        conds.append("l.action = :action")
        params["action"] = action.strip()
    if tenant_id:
        conds.append("l.tenant_id = CAST(:tid AS uuid)")
        params["tid"] = str(tenant_id)

    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT l.id::text AS id, l.actor_label, l.tenant_id::text AS tenant_id,
                           t.slug AS tenant_slug, l.action, l.resource_type, l.resource_id,
                           l.old_values, l.new_values, l.created_at
                    FROM platform_audit_logs l
                    LEFT JOIN tenants t ON t.id = l.tenant_id
                    WHERE {' AND '.join(conds)}
                    ORDER BY l.created_at DESC
                    LIMIT :lim OFFSET :off
                    """
                ),
                params,
            )
        ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        if item.get("created_at") is not None and hasattr(item["created_at"], "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


@super_admin_ops_router.post("/tenants/{slug}/impersonate")
async def impersonate_tenant_admin(
    slug: str,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    """Generates a single-use 60s cross-subdomain handoff URL for the target tenant's primary admin."""
    clean_slug = slug.strip().lower()
    async with ControlSessionLocal() as ctrl_db:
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
                    WHERE LOWER(slug) = :slug
                    LIMIT 1
                    """
                ),
                {"slug": clean_slug},
            )
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Tenant not found.")
        if row["status"] != "ACTIVE":
            raise HTTPException(status_code=409, detail=f"Tenant is {row['status']}, must be ACTIVE to open.")

        plain_pwd = decrypt_secret(row["db_password_encrypted"])
        db_uri = (
            f"postgresql+asyncpg://{row['db_user']}:{plain_pwd}"
            f"@{row['db_host']}:{row['db_port']}/{row['db_name']}"
        )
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
            target_user = (
                await t_db.execute(
                    text(
                        """
                        SELECT u.id::text AS id, u.email, u.full_name_en
                        FROM users u
                        LEFT JOIN user_role_assignments ura ON ura.user_id = u.id
                        LEFT JOIN roles r ON r.id = ura.role_id
                        WHERE u.is_active = TRUE
                        ORDER BY
                            CASE WHEN r.code IN ('SCHOOL_SUPER_ADMIN', 'SCHOOL_ADMIN', 'PRINCIPAL') THEN 0 ELSE 1 END,
                            u.created_at ASC
                        LIMIT 1
                        """
                    )
                )
            ).mappings().first()
        if not target_user:
            raise HTTPException(status_code=404, detail="No active admin user found in tenant database.")

        handoff_token = secrets.token_urlsafe(32)
        await redis_client.setex(
            f"auth:handoff:{handoff_token}",
            60,
            json.dumps(
                {
                    "tenant_id": row["id"],
                    "tenant_slug": row["slug"],
                    "user_id": target_user["id"],
                    "redirect_path": "/dashboard",
                }
            ),
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs
                    (actor_label, tenant_id, action, resource_type, resource_id, new_values)
                VALUES
                    (:actor, CAST(:tid AS uuid), 'TENANT_IMPERSONATE', 'tenants', :tid, CAST(:vals AS jsonb))
                """
            ),
            {
                "actor": admin_label,
                "tid": row["id"],
                "vals": json.dumps({"target_email": target_user["email"]}),
            },
        )
        await ctrl_db.commit()

    base = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower().lstrip(".")
    if base == "erpdomain.com":
        base = "edu-ye.online"
    tenant_base = f"https://{row['slug']}.{base}"
    return {
        "tenant_slug": row["slug"],
        "target_email": target_user["email"],
        "handoff_url": f"{tenant_base}/login?handoff={handoff_token}&next=/dashboard",
    }


@super_admin_ops_router.get("/tenants/{slug}/isolation-check")
async def verify_tenant_isolation(
    slug: str,
    _admin: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    """Verifies dedicated database connectivity, Alembic version, and user/student counts."""
    clean_slug = slug.strip().lower()
    async with ControlSessionLocal() as ctrl_db:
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
                    WHERE LOWER(slug) = :slug
                    LIMIT 1
                    """
                ),
                {"slug": clean_slug},
            )
        ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Tenant not found.")

    plain_pwd = decrypt_secret(row["db_password_encrypted"])
    db_uri = (
        f"postgresql+asyncpg://{row['db_user']}:{plain_pwd}"
        f"@{row['db_host']}:{row['db_port']}/{row['db_name']}"
    )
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
        current_db = str((await t_db.execute(text("SELECT current_database()"))).scalar_one())
        users_cnt = int((await t_db.execute(text("SELECT COUNT(*)::int FROM users"))).scalar_one() or 0)
        students_cnt = int((await t_db.execute(text("SELECT COUNT(*)::int FROM students"))).scalar_one() or 0)
        alembic_ver = (
            await t_db.execute(text("SELECT version_num FROM alembic_version_tenant LIMIT 1"))
        ).scalar_one_or_none()
    return {
        "isolated": current_db == row["db_name"] and current_db != "control_plane",
        "tenant_slug": row["slug"],
        "expected_db": row["db_name"],
        "connected_db": current_db,
        "schema_version": alembic_ver,
        "users_count": users_cnt,
        "students_count": students_cnt,
    }
