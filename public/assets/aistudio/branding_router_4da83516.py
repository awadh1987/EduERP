from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    get_tenant_db,
    redis_client,
    resolve_tenant,
)

branding_router = APIRouter(prefix="/api/v1/branding", tags=["White-Label Branding"])

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")
ALLOWED_IMAGE_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "image/x-icon": ".ico",
    "image/vnd.microsoft.icon": ".ico",
}
MAX_ASSET_BYTES = 2 * 1024 * 1024  # 2 MB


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
                       primary_color, secondary_color, accent_color,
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
            "brand_name_en": tenant.slug.replace("-", " ").title(),
            "brand_name_ar": tenant.slug,
            "logo_light_url": "/assets/default-school-logo.svg",
            "favicon_url": "/assets/default-favicon.ico",
            "primary_color": "#1E3A8A",
            "secondary_color": "#0D9488",
            "accent_color": "#D97706",
            "hide_platform_branding": False,
        }

    return {"slug": tenant.slug, **dict(row)}


@branding_router.put("")
async def update_school_branding(
    payload: BrandingUpdateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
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
                    updated_at = NOW()
                WHERE campus_id IS NULL
                RETURNING brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                          favicon_url, apple_touch_icon_url, primary_color,
                          secondary_color, accent_color, hide_platform_branding
                """
            ),
            payload.model_dump(),
        )
    ).mappings().first()

    if not updated:
        raise HTTPException(status_code=404, detail="Branding settings row not initialized.")

    # Mirror public branding snapshot to Control Plane for fast pre-login rendering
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
                SET branding_config = CAST(:cfg AS jsonb),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {"cfg": json.dumps(control_payload), "tid": tenant.tenant_id},
        )
        await ctrl_db.commit()

    await redis_client.delete(f"tenant:meta:{tenant.slug}")
    return {"status": "updated", "branding": control_payload}


@branding_router.post("/assets/{asset_type}")
async def upload_brand_asset(
    asset_type: str,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    column_map = {
        "logo-light": "logo_light_url",
        "logo-dark": "logo_dark_url",
        "favicon": "favicon_url",
        "touch-icon": "apple_touch_icon_url",
        "login-banner": "login_banner_url",
        "stamp": "official_stamp_url",
        "signature": "principal_signature_url",
    }
    if asset_type not in column_map:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid asset_type. Allowed: {sorted(column_map.keys())}",
        )

    ext = ALLOWED_IMAGE_TYPES.get(file.content_type or "")
    if not ext:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported image format. Use PNG, SVG, WEBP, JPG, or ICO.",
        )

    raw_bytes = await file.read()
    if len(raw_bytes) > MAX_ASSET_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File exceeds 2 MB limit.",
        )

    tenant_dir = MEDIA_ROOT / tenant.slug / "branding"
    tenant_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{asset_type}-{uuid.uuid4().hex[:10]}{ext}"
    (tenant_dir / filename).write_bytes(raw_bytes)

    public_url = f"{MEDIA_BASE_URL}/{tenant.slug}/branding/{filename}"
    column_name = column_map[asset_type]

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

    if column_name in {
        "logo_light_url",
        "logo_dark_url",
        "favicon_url",
        "apple_touch_icon_url",
        "login_banner_url",
    }:
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenants
                    SET branding_config = jsonb_set(
                        branding_config,
                        ARRAY[:key],
                        to_jsonb(CAST(:url AS text)),
                        true
                    )
                    WHERE id = CAST(:tid AS uuid)
                    """
                ),
                {"key": column_name, "url": public_url, "tid": tenant.tenant_id},
            )
            await ctrl_db.commit()

    await redis_client.delete(f"tenant:meta:{tenant.slug}")
    return {"asset_type": asset_type, "url": public_url}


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
                       favicon_url, primary_color
                FROM school_branding_settings
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    name = (
        (row["brand_name_ar"] if tenant.default_locale == "ar" else row["brand_name_en"])
        if row
        else tenant.slug
    )
    icon_192 = (row["apple_touch_icon_url"] or row["favicon_url"]) if row else "/assets/default-touch-icon.png"
    theme_color = row["primary_color"] if row else "#1E3A8A"

    manifest = {
        "name": name,
        "short_name": name[:20],
        "start_url": "/",
        "display": "standalone",
        "background_color": "#FFFFFF",
        "theme_color": theme_color,
        "dir": "rtl" if tenant.default_locale == "ar" else "ltr",
        "lang": tenant.default_locale,
        "icons": [
            {"src": icon_192, "sizes": "192x192", "type": "image/png"},
            {"src": icon_192, "sizes": "512x512", "type": "image/png"},
        ],
    }
    return JSONResponse(content=manifest, media_type="application/manifest+json")
