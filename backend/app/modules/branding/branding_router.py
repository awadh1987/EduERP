"""Isolated Platform Branding, Per-Tenant White-Label Branding & Host-Aware Manifest Router (Phase E7.1).

Exposes:
  - Platform Branding (Control Plane):
      * GET   /api/v1/platform/bootstrap
      * PATCH /api/v1/super-admin/platform-branding
      * POST  /api/v1/super-admin/platform-branding/assets
  - Per-Tenant Branding (Isolated School DB + tenants.branding_config):
      * GET   /api/v1/branding/public
      * PUT   /api/v1/branding
      * POST  /api/v1/branding/assets/{asset_type}
      * GET   /api/v1/branding/manifest.webmanifest
  - Root Host-Aware PWA Manifest:
      * GET   /manifest.webmanifest
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing_gate import enforce_infrastructure_feature_for_tenant
from app.core.security import AuthenticatedUser, require_permission
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    get_tenant_db,
    invalidate_tenant_cache,
    resolve_tenant,
    settings,
)
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin
from app.modules.branding.asset_security import (
    MAX_BRANDING_ASSET_BYTES,
    PLATFORM_BRANDING_ASSET_COLUMNS,
    TENANT_BRANDING_ASSET_COLUMNS,
    assert_confined_media_url,
    build_dynamic_manifest,
    resolve_manifest_scope_for_host,
    store_confined_media_asset,
)

branding_router = APIRouter(prefix="/api/v1/branding", tags=["White-Label Branding"])
platform_branding_router = APIRouter(tags=["Platform Branding & Manifest"])

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")

DEFAULT_PLATFORM_BRANDING: dict[str, Any] = {
    "platform_name_en": "EduCloud ERP",
    "platform_name_ar": "سحابة التعليم المؤسسي",
    "logo_light_url": "/brand/eduerp-logo.png",
    "logo_dark_url": "/brand/eduerp-logo.png",
    "favicon_url": "/favicon.ico",
    "apple_touch_icon_url": "/brand/apple-touch-icon.png",
    "primary_color": "#3730A3",
    "secondary_color": "#1E1B4B",
    "accent_color": "#6366F1",
    "support_email": None,
    "support_phone": None,
}


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class PlatformBrandingPatchRequest(BaseModel):
    platform_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    platform_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    logo_light_url: str | None = None
    logo_dark_url: str | None = None
    favicon_url: str | None = None
    apple_touch_icon_url: str | None = None
    primary_color: str | None = Field(default=None, pattern="^#[0-9A-Fa-f]{6}$")
    secondary_color: str | None = Field(default=None, pattern="^#[0-9A-Fa-f]{6}$")
    accent_color: str | None = Field(default=None, pattern="^#[0-9A-Fa-f]{6}$")
    support_email: str | None = Field(default=None, max_length=255)
    support_phone: str | None = Field(default=None, max_length=50)


class BrandingUpdateRequest(BaseModel):
    brand_name_en: str = Field(min_length=2, max_length=255)
    brand_name_ar: str = Field(min_length=2, max_length=255)
    primary_color: str = Field(pattern="^#[0-9A-Fa-f]{6}$", default="#1E3A8A")
    secondary_color: str = Field(pattern="^#[0-9A-Fa-f]{6}$", default="#0D9488")
    accent_color: str = Field(pattern="^#[0-9A-Fa-f]{6}$", default="#D97706")
    report_header_en: str | None = None
    report_header_ar: str | None = None
    report_footer_en: str | None = None
    report_footer_ar: str | None = None
    support_email: str | None = None
    support_phone: str | None = None
    hide_platform_branding: bool | None = None


class DocumentBrandingUpdateRequest(BaseModel):
    campus_id: str | None = None
    principal_title_en: str = Field(default="School Principal", min_length=2, max_length=160)
    principal_title_ar: str = Field(default="مدير المدرسة", min_length=2, max_length=160)
    accountant_title_en: str = Field(default="Chief Accountant", min_length=2, max_length=160)
    accountant_title_ar: str = Field(default="المحاسب المالي", min_length=2, max_length=160)
    footer_note_en: str | None = Field(default=None, max_length=1000)
    footer_note_ar: str | None = Field(default=None, max_length=1000)
    license_ministry_no: str | None = Field(default=None, max_length=120)
    watermark_enabled: bool = False
    watermark_text_en: str | None = Field(default=None, max_length=120)
    watermark_text_ar: str | None = Field(default=None, max_length=120)
    paper_size: str = Field(default="A4", pattern="^(A4|LETTER)$")


async def _load_platform_branding() -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT platform_name_en, platform_name_ar,
                           logo_light_url, logo_dark_url, favicon_url, apple_touch_icon_url,
                           primary_color, secondary_color, accent_color,
                           support_email, support_phone, updated_at
                    FROM platform_branding
                    WHERE id = 1
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()
    if not row:
        return dict(DEFAULT_PLATFORM_BRANDING)
    data = dict(row)
    if data.get("updated_at") is not None:
        data["updated_at"] = data["updated_at"].isoformat()
    return data


# ------------------------------------------------------------------
# 1. Control-Plane Platform Branding Endpoints
# ------------------------------------------------------------------
@platform_branding_router.get("/api/v1/platform/bootstrap")
async def get_platform_bootstrap() -> dict[str, Any]:
    """Public bootstrap returning isolated ERP Platform branding (`edu-ye.online` / `/super-admin`)."""
    branding = await _load_platform_branding()
    return {
        "branding_scope": "platform",
        "base_domain": settings.BASE_DOMAIN,
        "media_namespace": f"{MEDIA_BASE_URL}/platform/branding/",
        "branding": branding,
    }


@platform_branding_router.patch("/api/v1/super-admin/platform-branding")
async def update_platform_branding(
    payload: PlatformBrandingPatchRequest,
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    """Updates singleton `platform_branding` while enforcing `/media/platform/branding/` URL confinement."""
    updates: list[str] = []
    params: dict[str, Any] = {}

    for url_field in ("logo_light_url", "logo_dark_url", "favicon_url", "apple_touch_icon_url"):
        val = getattr(payload, url_field)
        if val is not None:
            try:
                safe_url = assert_confined_media_url(
                    val,
                    scope_prefix="platform",
                    category="branding",
                    media_base_url=MEDIA_BASE_URL,
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=str(exc),
                ) from exc
            updates.append(f"{url_field} = :{url_field}")
            params[url_field] = safe_url

    for field_name in (
        "platform_name_en",
        "platform_name_ar",
        "primary_color",
        "secondary_color",
        "accent_color",
        "support_email",
        "support_phone",
    ):
        val = getattr(payload, field_name)
        if val is not None:
            updates.append(f"{field_name} = :{field_name}")
            params[field_name] = val.strip() if isinstance(val, str) else val

    if not updates:
        return {"status": "unchanged", "branding": await _load_platform_branding()}

    updates.append("updated_at = NOW()")
    async with ControlSessionLocal() as ctrl_db:
        updated = (
            await ctrl_db.execute(
                text(
                    f"""
                    UPDATE platform_branding
                    SET {", ".join(updates)}
                    WHERE id = 1
                    RETURNING platform_name_en, platform_name_ar,
                              logo_light_url, logo_dark_url, favicon_url, apple_touch_icon_url,
                              primary_color, secondary_color, accent_color,
                              support_email, support_phone, updated_at
                    """
                ),
                params,
            )
        ).mappings().first()

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, action, resource_type, resource_id, new_values
                )
                VALUES (:actor, 'PLATFORM_BRANDING_UPDATED', 'platform_branding', '1', CAST(:vals AS jsonb))
                """
            ),
            {"actor": actor, "vals": json.dumps(params, default=str)},
        )
        await ctrl_db.commit()

    result = dict(updated) if updated else await _load_platform_branding()
    if result.get("updated_at") is not None and hasattr(result["updated_at"], "isoformat"):
        result["updated_at"] = result["updated_at"].isoformat()
    return {"status": "updated", "branding": result}


@platform_branding_router.post("/api/v1/super-admin/platform-branding/assets")
async def upload_platform_branding_asset(
    asset_type: str = Form(..., description="logo-light | logo-dark | favicon | touch-icon"),
    file: UploadFile = File(...),
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    """Uploads & sanitizes an ERP Platform branding asset strictly under `/media/platform/branding/`."""
    normalized_type = asset_type.strip().lower()
    column_name = PLATFORM_BRANDING_ASSET_COLUMNS.get(normalized_type)
    if not column_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid asset_type. Allowed: {sorted(PLATFORM_BRANDING_ASSET_COLUMNS.keys())}",
        )

    raw_bytes = await file.read()
    current = await _load_platform_branding()
    old_url = current.get(column_name)

    try:
        public_url, _path, cleaned_old = store_confined_media_asset(
            media_root=MEDIA_ROOT,
            scope_prefix="platform",
            category="branding",
            asset_prefix=normalized_type,
            raw_bytes=raw_bytes,
            content_type=file.content_type or "",
            old_url=old_url,
            allow_svg=True,
            allow_ico=True,
            max_bytes=MAX_BRANDING_ASSET_BYTES,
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
            text(
                f"""
                UPDATE platform_branding
                SET {column_name} = :url, updated_at = NOW()
                WHERE id = 1
                """
            ),
            {"url": public_url},
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, action, resource_type, resource_id, new_values
                )
                VALUES (
                    :actor, 'PLATFORM_BRANDING_ASSET_UPLOADED', 'platform_branding', '1',
                    CAST(:vals AS jsonb)
                )
                """
            ),
            {
                "actor": actor,
                "vals": json.dumps({"asset_type": normalized_type, "url": public_url}),
            },
        )
        await ctrl_db.commit()

    return {
        "branding_scope": "platform",
        "asset_type": normalized_type,
        "url": public_url,
        "previous_file_cleaned": cleaned_old,
    }


# ------------------------------------------------------------------
# 2. Per-Tenant White-Label Branding Endpoints
# ------------------------------------------------------------------
@branding_router.get("/public")
async def get_public_branding(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                       favicon_url, apple_touch_icon_url, login_banner_url,
                       official_stamp_url, principal_signature_url,
                       primary_color, secondary_color, accent_color,
                       COALESCE(logo_scale_pct, 100) AS logo_scale_pct,
                       COALESCE(sidebar_tone_preset, 'edu_midnight') AS sidebar_tone_preset,
                       sidebar_bg_hex,
                       hide_platform_branding
                FROM school_branding_settings
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    if not row:
        return {
            "slug": tenant.slug,
            "institution_type": tenant.institution_type,
            "brand_name_en": tenant.branding_config.get("brand_name_en")
            or tenant.slug.replace("-", " ").title(),
            "brand_name_ar": tenant.branding_config.get("brand_name_ar") or tenant.slug,
            "logo_light_url": tenant.branding_config.get("logo_light_url")
            or "/brand/eduerp-logo.png",
            "favicon_url": tenant.branding_config.get("favicon_url")
            or "/favicon.ico",
            "primary_color": tenant.branding_config.get("primary_color") or "#3730A3",
            "secondary_color": tenant.branding_config.get("secondary_color") or "#0D9488",
            "accent_color": tenant.branding_config.get("accent_color") or "#6366F1",
            "logo_scale_pct": int(tenant.branding_config.get("logo_scale_pct") or 100),
            "sidebar_tone_preset": tenant.branding_config.get("sidebar_tone_preset") or "edu_midnight",
            "sidebar_bg_hex": tenant.branding_config.get("sidebar_bg_hex"),
            "hide_platform_branding": tenant.hide_platform_branding,
        }

    out = {"slug": tenant.slug, "institution_type": tenant.institution_type, **dict(row)}
    raw_logo = out.get("logo_light_url")
    has_custom_logo = bool(
        raw_logo
        and not str(raw_logo).endswith(("/default-school-logo.svg", "/logo-light.svg"))
        and str(raw_logo) != "/brand/eduerp-logo.png"
    )
    if not has_custom_logo:
        out["logo_light_url"] = "/brand/eduerp-logo.png"
    out["effective_logo_url"] = out["logo_light_url"]
    out["has_custom_logo"] = has_custom_logo

    raw_fav = out.get("favicon_url")
    has_custom_favicon = bool(
        raw_fav
        and not str(raw_fav).endswith(("/default-favicon.svg", "/default-school-logo.svg", "/favicon.svg"))
        and str(raw_fav) != "/favicon.ico"
    )
    if not has_custom_favicon:
        out["favicon_url"] = out["logo_light_url"] if has_custom_logo else "/favicon.ico"
    out["effective_favicon_url"] = out["favicon_url"]
    out["has_custom_favicon"] = has_custom_favicon or has_custom_logo
    return out


@branding_router.put("")
async def update_school_branding(
    payload: BrandingUpdateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(require_permission("admin.branding.write")),
) -> dict[str, Any]:
    if payload.hide_platform_branding is True:
        await enforce_infrastructure_feature_for_tenant(tenant.tenant_id, "hide_platform_branding")

    updated = (
        await db.execute(
            text(
                """
                UPDATE school_branding_settings
                SET brand_name_en = :brand_name_en,
                    brand_name_ar = :brand_name_ar,
                    primary_color = :primary_color,
                    secondary_color = :secondary_color,
                    accent_color = :accent_color,
                    report_header_en = :report_header_en,
                    report_header_ar = :report_header_ar,
                    report_footer_en = :report_footer_en,
                    report_footer_ar = :report_footer_ar,
                    hide_platform_branding = COALESCE(:hide_platform_branding, hide_platform_branding),
                    updated_at = NOW()
                WHERE campus_id IS NULL
                RETURNING brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                          favicon_url, apple_touch_icon_url, login_banner_url,
                          official_stamp_url, principal_signature_url,
                          primary_color, secondary_color, accent_color, hide_platform_branding
                """
            ),
            payload.model_dump(),
        )
    ).mappings().first()

    if not updated:
        raise HTTPException(status_code=404, detail="Branding settings row not initialized.")

    control_payload = {
        **dict(updated),
        "support_email": payload.support_email,
        "support_phone": payload.support_phone,
    }
    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET name_en = COALESCE(:brand_name_en, name_en),
                    name_ar = COALESCE(:brand_name_ar, name_ar),
                    branding_config = CAST(:cfg AS jsonb),
                    hide_platform_branding = COALESCE(:hide_platform_branding, hide_platform_branding),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "brand_name_en": updated.get("brand_name_en"),
                "brand_name_ar": updated.get("brand_name_ar"),
                "cfg": json.dumps(control_payload),
                "hide_platform_branding": payload.hide_platform_branding,
                "tid": tenant.tenant_id,
            },
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(
        slug=tenant.slug,
        custom_domain=tenant.custom_domain,
        tenant_id=tenant.tenant_id,
    )
    return {"status": "updated", "branding": control_payload}


@branding_router.post("/assets/{asset_type}")
async def upload_brand_asset(
    asset_type: str,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(require_permission("admin.branding.write")),
) -> dict[str, Any]:
    """Uploads, sanitizes & cache-busts a tenant asset strictly under `/media/{tenant_slug}/branding/`."""
    normalized_type = asset_type.strip().lower()
    column_name = TENANT_BRANDING_ASSET_COLUMNS.get(normalized_type)
    if not column_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid asset_type. Allowed: {sorted(TENANT_BRANDING_ASSET_COLUMNS.keys())}",
        )

    raw_bytes = await file.read()

    doc_branding_only_cols = {"accountant_signature_url"}
    doc_branding_synced_cols = {
        "official_stamp_url",
        "principal_signature_url",
        "accountant_signature_url",
    }

    old_url = None
    if column_name in doc_branding_only_cols:
        existing_row = (
            await db.execute(
                text(
                    f"""
                    SELECT {column_name} AS old_url
                    FROM tenant_document_branding
                    WHERE campus_id IS NULL
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()
        old_url = existing_row["old_url"] if existing_row else None
    else:
        existing_row = (
            await db.execute(
                text(
                    f"""
                    SELECT {column_name} AS old_url
                    FROM school_branding_settings
                    WHERE campus_id IS NULL
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()
        old_url = existing_row["old_url"] if existing_row else None

    active_media_root = Path(os.getenv("MEDIA_ROOT") or MEDIA_ROOT)
    asset_prefix = "logo-light" if normalized_type == "logo" else normalized_type
    try:
        public_url, saved_path, cleaned_old = store_confined_media_asset(
            media_root=active_media_root,
            scope_prefix=tenant.slug,
            category="branding",
            asset_prefix=asset_prefix,
            raw_bytes=raw_bytes,
            content_type=file.content_type or "",
            old_url=old_url,
            allow_svg=True,
            allow_ico=True,
            max_bytes=MAX_BRANDING_ASSET_BYTES,
            media_base_url=MEDIA_BASE_URL,
        )
        if not saved_path.resolve().is_relative_to(active_media_root.resolve()):
            raise ValueError("Uploaded asset path escaped MEDIA_ROOT boundary.")
    except ValueError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "exceeds maximum" in str(exc).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    if column_name not in doc_branding_only_cols:
        await db.execute(
            text(
                f"""
                UPDATE school_branding_settings
                SET {column_name} = :url, updated_at = NOW()
                WHERE campus_id IS NULL
                """
            ),
            {"url": public_url},
        )

    if column_name in doc_branding_synced_cols:
        has_doc_tbl = (
            await db.execute(text("SELECT to_regclass('public.tenant_document_branding') IS NOT NULL"))
        ).scalar_one()
        if has_doc_tbl:
            existing_doc_id = (
                await db.execute(
                    text("SELECT id::text FROM tenant_document_branding WHERE campus_id IS NULL LIMIT 1")
                )
            ).scalar_one_or_none()
            if existing_doc_id:
                await db.execute(
                    text(
                        f"""
                        UPDATE tenant_document_branding
                        SET {column_name} = :url, updated_at = NOW()
                        WHERE id = CAST(:id AS uuid)
                        """
                    ),
                    {"url": public_url, "id": existing_doc_id},
                )
            else:
                await db.execute(
                    text(
                        f"""
                        INSERT INTO tenant_document_branding (campus_id, {column_name})
                        VALUES (NULL, :url)
                        """
                    ),
                    {"url": public_url},
                )

    await db.commit()

    # Sync tenant branding asset URL two-way to control plane tenants.branding_config + top-level columns
    extra_col_sql = ""
    if column_name == "favicon_url":
        extra_col_sql = ", favicon_url = :url"
    elif column_name == "official_stamp_url":
        extra_col_sql = ", stamp_image_url = :url"

    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                f"""
                UPDATE tenants
                SET branding_config = jsonb_set(
                    COALESCE(branding_config, '{{}}'::jsonb),
                    ARRAY[:key],
                    to_jsonb(CAST(:url AS text)),
                    true
                ){extra_col_sql},
                updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {"key": column_name, "url": public_url, "tid": tenant.tenant_id},
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(
        slug=tenant.slug,
        custom_domain=tenant.custom_domain,
        tenant_id=tenant.tenant_id,
    )
    return {
        "branding_scope": "tenant",
        "tenant_slug": tenant.slug,
        "asset_type": normalized_type,
        "url": public_url,
        "public_url": public_url,
        "previous_file_cleaned": cleaned_old,
    }


@branding_router.get("/document-settings")
async def get_document_branding_settings(
    campus_id: str | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(require_permission("admin.branding.read")),
) -> dict[str, Any]:
    """Returns Document & Print Branding settings (stamp, signatures, titles, footer, license, watermark, paper size)."""
    row = None
    if campus_id:
        row = (
            await db.execute(
                text(
                    """
                    SELECT id::text, campus_id::text, official_stamp_url,
                           principal_signature_url, principal_title_en, principal_title_ar,
                           accountant_signature_url, accountant_title_en, accountant_title_ar,
                           footer_note_en, footer_note_ar, license_ministry_no,
                           watermark_enabled, watermark_text_en, watermark_text_ar,
                           paper_size, updated_at
                    FROM tenant_document_branding
                    WHERE campus_id = CAST(:cid AS uuid) OR campus_id IS NULL
                    ORDER BY (campus_id IS NOT NULL) DESC
                    LIMIT 1
                    """
                ),
                {"cid": campus_id},
            )
        ).mappings().first()
    else:
        row = (
            await db.execute(
                text(
                    """
                    SELECT id::text, campus_id::text, official_stamp_url,
                           principal_signature_url, principal_title_en, principal_title_ar,
                           accountant_signature_url, accountant_title_en, accountant_title_ar,
                           footer_note_en, footer_note_ar, license_ministry_no,
                           watermark_enabled, watermark_text_en, watermark_text_ar,
                           paper_size, updated_at
                    FROM tenant_document_branding
                    WHERE campus_id IS NULL
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()

    if not row:
        return {
            "slug": tenant.slug,
            "campus_id": campus_id,
            "official_stamp_url": None,
            "principal_signature_url": None,
            "principal_title_en": "School Principal",
            "principal_title_ar": "مدير المدرسة",
            "accountant_signature_url": None,
            "accountant_title_en": "Chief Accountant",
            "accountant_title_ar": "المحاسب المالي",
            "footer_note_en": "",
            "footer_note_ar": "",
            "license_ministry_no": "",
            "watermark_enabled": False,
            "watermark_text_en": "",
            "watermark_text_ar": "",
            "paper_size": "A4",
        }
    out = dict(row)
    if out.get("updated_at") is not None and hasattr(out["updated_at"], "isoformat"):
        out["updated_at"] = out["updated_at"].isoformat()
    return {"slug": tenant.slug, **out}


@branding_router.put("/document-settings")
async def update_document_branding_settings(
    payload: DocumentBrandingUpdateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.branding.write")),
) -> dict[str, Any]:
    """Creates or updates Document & Print Branding settings in `tenant_document_branding`."""
    if payload.campus_id:
        existing_id = (
            await db.execute(
                text(
                    "SELECT id::text FROM tenant_document_branding WHERE campus_id = CAST(:cid AS uuid) LIMIT 1"
                ),
                {"cid": payload.campus_id},
            )
        ).scalar_one_or_none()
    else:
        existing_id = (
            await db.execute(
                text("SELECT id::text FROM tenant_document_branding WHERE campus_id IS NULL LIMIT 1")
            )
        ).scalar_one_or_none()

    params = {
        "cid": payload.campus_id,
        "principal_title_en": payload.principal_title_en.strip(),
        "principal_title_ar": payload.principal_title_ar.strip(),
        "accountant_title_en": payload.accountant_title_en.strip(),
        "accountant_title_ar": payload.accountant_title_ar.strip(),
        "footer_note_en": (payload.footer_note_en or "").strip() or None,
        "footer_note_ar": (payload.footer_note_ar or "").strip() or None,
        "license_ministry_no": (payload.license_ministry_no or "").strip() or None,
        "watermark_enabled": bool(payload.watermark_enabled),
        "watermark_text_en": (payload.watermark_text_en or "").strip() or None,
        "watermark_text_ar": (payload.watermark_text_ar or "").strip() or None,
        "paper_size": payload.paper_size,
        "uid": user.user_id,
    }

    if existing_id:
        params["id"] = existing_id
        updated = (
            await db.execute(
                text(
                    """
                    UPDATE tenant_document_branding
                    SET principal_title_en = :principal_title_en,
                        principal_title_ar = :principal_title_ar,
                        accountant_title_en = :accountant_title_en,
                        accountant_title_ar = :accountant_title_ar,
                        footer_note_en = :footer_note_en,
                        footer_note_ar = :footer_note_ar,
                        license_ministry_no = :license_ministry_no,
                        watermark_enabled = :watermark_enabled,
                        watermark_text_en = :watermark_text_en,
                        watermark_text_ar = :watermark_text_ar,
                        paper_size = :paper_size,
                        updated_by = CAST(:uid AS uuid),
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    RETURNING id::text, campus_id::text, official_stamp_url,
                              principal_signature_url, principal_title_en, principal_title_ar,
                              accountant_signature_url, accountant_title_en, accountant_title_ar,
                              footer_note_en, footer_note_ar, license_ministry_no,
                              watermark_enabled, watermark_text_en, watermark_text_ar,
                              paper_size, updated_at
                    """
                ),
                params,
            )
        ).mappings().one()
    else:
        updated = (
            await db.execute(
                text(
                    """
                    INSERT INTO tenant_document_branding (
                        campus_id, principal_title_en, principal_title_ar,
                        accountant_title_en, accountant_title_ar,
                        footer_note_en, footer_note_ar, license_ministry_no,
                        watermark_enabled, watermark_text_en, watermark_text_ar,
                        paper_size, updated_by
                    )
                    VALUES (
                        CAST(:cid AS uuid), :principal_title_en, :principal_title_ar,
                        :accountant_title_en, :accountant_title_ar,
                        :footer_note_en, :footer_note_ar, :license_ministry_no,
                        :watermark_enabled, :watermark_text_en, :watermark_text_ar,
                        :paper_size, CAST(:uid AS uuid)
                    )
                    RETURNING id::text, campus_id::text, official_stamp_url,
                              principal_signature_url, principal_title_en, principal_title_ar,
                              accountant_signature_url, accountant_title_en, accountant_title_ar,
                              footer_note_en, footer_note_ar, license_ministry_no,
                              watermark_enabled, watermark_text_en, watermark_text_ar,
                              paper_size, updated_at
                    """
                ),
                params,
            )
        ).mappings().one()

    # Keep global report_footer_* on school_branding_settings synchronized when campus_id is NULL
    if not payload.campus_id:
        await db.execute(
            text(
                """
                UPDATE school_branding_settings
                SET report_footer_en = :footer_note_en,
                    report_footer_ar = :footer_note_ar,
                    updated_at = NOW()
                WHERE campus_id IS NULL
                """
            ),
            {
                "footer_note_en": params["footer_note_en"],
                "footer_note_ar": params["footer_note_ar"],
            },
        )

    await db.commit()
    res = dict(updated)
    if res.get("updated_at") is not None and hasattr(res["updated_at"], "isoformat"):
        res["updated_at"] = res["updated_at"].isoformat()
    return {"status": "updated", "document_branding": res}


@branding_router.get("/document-settings/sample-pdf")
async def preview_sample_branded_pdf(
    request: Request,
    locale: str | None = Query(default=None, pattern="^(ar|en)$"),
    campus_id: str | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.branding.read")),
) -> Response:
    """Renders a live Tenant-Branded Sample Official PDF with active stamp, signatures & QR token."""
    from app.modules.documents.pdf_engine import render_branded_pdf

    eff_locale = locale or getattr(request.state, "locale", "ar")
    is_ar = eff_locale == "ar"
    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="BRANDING_SAMPLE",
        title_en="Official Institutional Document Preview",
        title_ar="معاينة الوثيقة الرسمية المعتمدة",
        subtitle_en="Print Branding, Official Stamp, Signatures & QR Verification Sample",
        subtitle_ar="نموذج معاينة الهوية الطباعية والختم والتوقيعات والتحقق الرقمي QR",
        locale=eff_locale,
        branding_scope="tenant",
        issued_to=user.full_name_ar if is_ar else user.full_name_en,
        document_no="SAMPLE-PDF-001",
        campus_id=campus_id or (user.campus_ids[0] if user.campus_ids else None),
        key_values=[
            ("المُصدر" if is_ar else "Prepared By", user.full_name_ar if is_ar else user.full_name_en),
            ("رمز المدرسة" if is_ar else "Tenant Code", tenant.slug),
            ("العملة الافتراضية" if is_ar else "Currency", tenant.currency_code),
            ("القطاع" if is_ar else "Institution Sector", tenant.institution_sector),
        ],
        summary_cards=[
            {"label": "نوع الوثيقة" if is_ar else "Document Type", "value": "OFFICIAL"},
            {"label": "التحقق الرقمي" if is_ar else "QR Verification", "value": "SHA-256"},
            {"label": "الختم والتوقيع" if is_ar else "Stamp & Sign", "value": "ACTIVE"},
        ],
        table_columns=(
            ["البند", "الوصف", "الحالة"] if is_ar else ["Item", "Description", "Status"]
        ),
        table_rows=(
            [
                ["الهوية البصرية", "الشعار والألوان الرسمية للمؤسسة", "مفعّل"],
                ["الختم والتوقيعات", "ختم المدرسة وتوقيع المدير والمحاسب", "مفعّل"],
                ["رمز التحقق QR", "ربط مباشر بسجل التحقق المشفر", "مفعّل"],
            ]
            if is_ar
            else [
                ["Institutional Identity", "Active school logo, bilingual title & brand palette", "Active"],
                ["Stamp & Signatures", "Official stamp, Principal & Accountant signature blocks", "Active"],
                ["QR Verification", "Cryptographic SHA-256 record linked to /verify/{token}", "Active"],
            ]
        ),
        include_signatures=True,
        show_accountant_signature=True,
        record_verification=True,
        created_by=user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{rendered.filename}"',
            "X-Document-Verification-Token": rendered.verification_token or "",
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )


@platform_branding_router.get("/api/v1/super-admin/platform-branding/sample-pdf")
async def preview_platform_sample_pdf(
    request: Request,
    locale: str | None = Query(default=None, pattern="^(ar|en)$"),
    actor: str = Depends(require_platform_super_admin),
) -> Response:
    """Renders a Platform-Branded PDF strictly using Control Plane branding (zero tenant bleed)."""
    from app.modules.documents.pdf_engine import render_branded_pdf

    eff_locale = locale or getattr(request.state, "locale", "ar")
    is_ar = eff_locale == "ar"
    rendered = await render_branded_pdf(
        db=None,
        tenant=None,
        doc_type="PLATFORM_NOTICE",
        title_en="Platform Official Statement Preview",
        title_ar="معاينة الوثيقة الرسمية لمنصة سحابة التعليم المدرسي",
        locale=eff_locale,
        branding_scope="platform",
        issued_to=actor,
        document_no="PLATFORM-SAMPLE-001",
        key_values=[
            ("النطاق" if is_ar else "Scope", "Platform Control Plane"),
            ("المشرف" if is_ar else "Operator", actor),
        ],
        include_signatures=True,
        show_accountant_signature=True,
        record_verification=True,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{rendered.filename}"',
            "X-Branding-Scope": "platform",
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )


# ------------------------------------------------------------------
# 3. Host-Aware `/manifest.webmanifest` (Root & `/api/v1/branding/`)
# ------------------------------------------------------------------
@platform_branding_router.get("/api/v1/platform/manifest.webmanifest")
async def platform_pwa_manifest(request: Request) -> JSONResponse:
    """Serves isolated School Education Cloud platform PWA manifest."""
    locale = getattr(request.state, "locale", "ar")
    platform_branding = await _load_platform_branding()
    manifest = build_dynamic_manifest(
        scope="platform",
        platform_branding=platform_branding,
        tenant_branding=None,
        locale=locale,
    )
    return JSONResponse(content=manifest, media_type="application/manifest+json")


@platform_branding_router.get("/manifest.webmanifest")
async def root_host_aware_manifest(
    request: Request,
    scope: str | None = Query(default=None, description="Optional explicit 'platform' or 'super-admin' scope"),
) -> JSONResponse:
    """Serves Platform branding on `edu-ye.online` / `/super-admin`, and Tenant branding on school hosts."""
    host = request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or ""
    referer = request.headers.get("Referer") or ""
    locale = getattr(request.state, "locale", "ar")

    resolved_scope, tenant_key = resolve_manifest_scope_for_host(
        host=host,
        base_domain=settings.BASE_DOMAIN,
        referer=referer,
        explicit_scope=scope,
    )
    platform_branding = await _load_platform_branding()

    if resolved_scope == "platform" or not tenant_key:
        manifest = build_dynamic_manifest(
            scope="platform",
            platform_branding=platform_branding,
            tenant_branding=None,
            locale=locale,
        )
        return JSONResponse(content=manifest, media_type="application/manifest+json")

    async with ControlSessionLocal() as ctrl_db:
        t_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT t.slug, t.default_locale, t.hide_platform_branding, t.branding_config,
                           t.favicon_url
                    FROM tenants t
                    LEFT JOIN tenant_custom_domains d
                      ON d.tenant_id = t.id
                     AND LOWER(d.domain) = LOWER(:key)
                     AND d.dns_status = 'VERIFIED'
                    WHERE LOWER(t.slug) = LOWER(:key)
                       OR LOWER(t.custom_domain) = LOWER(:key)
                       OR d.id IS NOT NULL
                    LIMIT 1
                    """
                ),
                {"key": tenant_key},
            )
        ).mappings().first()

    if not t_row:
        manifest = build_dynamic_manifest(
            scope="platform",
            platform_branding=platform_branding,
            tenant_branding=None,
            locale=locale,
        )
        return JSONResponse(content=manifest, media_type="application/manifest+json")

    cfg = dict(t_row["branding_config"] or {})
    cfg.setdefault("slug", t_row["slug"])
    manifest = build_dynamic_manifest(
        scope="tenant",
        platform_branding=platform_branding,
        tenant_branding=cfg,
        locale=t_row["default_locale"] or locale,
        hide_platform_branding=bool(t_row["hide_platform_branding"]),
    )
    return JSONResponse(content=manifest, media_type="application/manifest+json")


@branding_router.get("/manifest.webmanifest")
async def dynamic_pwa_manifest(
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> JSONResponse:
    row = (
        await db.execute(
            text(
                """
                SELECT brand_name_en, brand_name_ar, apple_touch_icon_url,
                       favicon_url, logo_light_url, primary_color, hide_platform_branding
                FROM school_branding_settings
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    platform_branding = await _load_platform_branding()
    tenant_cfg = dict(row) if row else {"slug": tenant.slug}
    tenant_cfg["slug"] = tenant.slug
    hide_platform = (
        bool(row["hide_platform_branding"])
        if row and row["hide_platform_branding"] is not None
        else bool(tenant.hide_platform_branding)
    )
    manifest = build_dynamic_manifest(
        scope="tenant",
        platform_branding=platform_branding,
        tenant_branding=tenant_cfg,
        locale=tenant.default_locale or getattr(request.state, "locale", "ar"),
        hide_platform_branding=hide_platform,
    )
    return JSONResponse(content=manifest, media_type="application/manifest+json")
