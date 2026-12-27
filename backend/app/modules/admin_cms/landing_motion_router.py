"""Phase E9.1 — Platform & Tenant Landing Panoramic Motion & Slide Deck APIs.

Endpoints:
  Control Plane (School Education Cloud Platform):
    - GET   /api/v1/platform/landing-motion               (public, Cache-Control)
    - PATCH /api/v1/super-admin/platform-landing-motion   (Super Admin only, platform_audit_logs)
    - POST  /api/v1/super-admin/platform-landing-motion/media (Super Admin only, /media/platform/landing/)

  Tenant Plane (Per-School Isolated DB):
    - GET   /api/v1/public/cms/landing-motion             (public per Host/X-Tenant-Slug, Cache-Control)
    - PATCH /api/v1/cms/landing-motion                    (RBAC admin.cms.write, tenant audit_logs)
    - POST  /api/v1/cms/landing-motion/media              (RBAC admin.cms.write, /media/{tenant_slug}/landing/)
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, require_permission
from app.core.tenancy import ControlSessionLocal, TenantContext, get_tenant_db, resolve_tenant
from app.modules.admin_cms.landing_motion_schema import (
    LandingMotionConfigModel,
    build_default_platform_landing_motion_config,
    build_default_tenant_landing_motion_config,
    store_confined_landing_media_asset,
    validate_landing_motion_config,
)
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))

landing_motion_router = APIRouter(tags=["Landing Panoramic Motion & Slide Decks"])


# ------------------------------------------------------------------
# Control Plane: School Education Cloud Platform Landing Motion
# ------------------------------------------------------------------
@landing_motion_router.get("/api/v1/platform/landing-motion")
async def get_platform_landing_motion(response: Response) -> dict[str, Any]:
    """Public, cached endpoint returning School Education Cloud root platform panoramic slide deck config."""
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    default_cfg = build_default_platform_landing_motion_config()

    try:
        async with ControlSessionLocal() as ctrl_db:
            row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT platform_name_en, platform_name_ar,
                               logo_light_url, logo_dark_url, favicon_url,
                               landing_motion_config, updated_at
                        FROM platform_branding
                        WHERE id = 1
                        LIMIT 1
                        """
                    )
                )
            ).mappings().first()

            if row:
                raw_cfg = row.get("landing_motion_config")
                if isinstance(raw_cfg, dict) and raw_cfg.get("slides"):
                    validated = validate_landing_motion_config(raw_cfg, scope="platform")
                else:
                    validated = default_cfg
                return {
                    "scope": "platform",
                    "platform_name_en": row["platform_name_en"],
                    "platform_name_ar": row["platform_name_ar"],
                    "logo_light_url": row["logo_light_url"],
                    "logo_dark_url": row["logo_dark_url"],
                    "favicon_url": row["favicon_url"],
                    "landing_motion_config": validated,
                    "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
                }
    except Exception:
        # Safe fallback if control-plane DB is not yet migrated during bootstrap
        pass

    return {
        "scope": "platform",
        "platform_name_en": "School Education Cloud",
        "platform_name_ar": "سحابة التعليم المدرسي",
        "logo_light_url": "/media/platform/branding/logo-light.svg",
        "logo_dark_url": "/media/platform/branding/logo-dark.svg",
        "favicon_url": "/media/platform/branding/favicon.svg",
        "landing_motion_config": default_cfg,
        "updated_at": None,
    }


@landing_motion_router.patch(
    "/api/v1/super-admin/platform-landing-motion",
    dependencies=[Depends(require_platform_super_admin)],
)
async def patch_platform_landing_motion(
    payload: LandingMotionConfigModel,
) -> dict[str, Any]:
    """Super Admin only: validate & persist School Education Cloud platform panoramic slide deck config."""
    try:
        validated = validate_landing_motion_config(
            payload.model_dump(),
            scope="platform",
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    async with ControlSessionLocal() as ctrl_db:
        prev_row = (
            await ctrl_db.execute(
                text("SELECT landing_motion_config FROM platform_branding WHERE id = 1 LIMIT 1")
            )
        ).mappings().first()
        old_cfg = dict(prev_row["landing_motion_config"]) if prev_row and prev_row["landing_motion_config"] else {}

        row = (
            await ctrl_db.execute(
                text(
                    """
                    UPDATE platform_branding
                    SET landing_motion_config = CAST(:cfg AS jsonb),
                        updated_at = NOW()
                    WHERE id = 1
                    RETURNING platform_name_en, platform_name_ar, landing_motion_config, updated_at
                    """
                ),
                {"cfg": json.dumps(validated, ensure_ascii=False)},
            )
        ).mappings().one()

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs
                    (actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values)
                VALUES
                    ('platform_super_admin', NULL, 'PLATFORM_LANDING_MOTION_UPDATE', 'platform_branding', '1',
                     CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb))
                """
            ),
            {
                "old_vals": json.dumps(old_cfg, ensure_ascii=False),
                "new_vals": json.dumps(validated, ensure_ascii=False),
            },
        )
        await ctrl_db.commit()

    return {
        "scope": "platform",
        "platform_name_en": row["platform_name_en"],
        "platform_name_ar": row["platform_name_ar"],
        "landing_motion_config": validated,
        "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


@landing_motion_router.post(
    "/api/v1/super-admin/platform-landing-motion/media",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_platform_super_admin)],
)
async def upload_platform_landing_media(
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Super Admin only: upload panoramic banner or short MP4/WebM loop confined to /media/platform/landing/."""
    raw_bytes = await file.read()
    try:
        stored = store_confined_landing_media_asset(
            raw_bytes=raw_bytes,
            original_filename=file.filename or "platform-slide.jpg",
            scope="platform",
            media_root=MEDIA_ROOT,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs
                    (actor_label, tenant_id, action, resource_type, resource_id, new_values)
                VALUES
                    ('platform_super_admin', NULL, 'PLATFORM_LANDING_MEDIA_UPLOAD', 'platform_branding', '1',
                     CAST(:new_vals AS jsonb))
                """
            ),
            {"new_vals": json.dumps(stored, ensure_ascii=False)},
        )
        await ctrl_db.commit()

    return {"scope": "platform", **stored}


# ------------------------------------------------------------------
# Tenant Plane: Isolated Per-School CMS Landing Motion
# ------------------------------------------------------------------
@landing_motion_router.get("/api/v1/public/cms/landing-motion")
async def get_tenant_public_landing_motion(
    response: Response,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Public, host/slug-isolated endpoint returning a school's panoramic slide deck config."""
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"

    default_cfg = build_default_tenant_landing_motion_config(
        tenant.slug,
        institution_sector=tenant.institution_sector,
        school_name_en=tenant.branding_config.get("brand_name_en"),
        school_name_ar=tenant.branding_config.get("brand_name_ar"),
    )

    row = (
        await db.execute(
            text(
                """
                SELECT id::text, landing_motion_config, is_published, updated_at
                FROM school_landing_pages
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    if row and isinstance(row.get("landing_motion_config"), dict) and row["landing_motion_config"].get("slides"):
        try:
            validated = validate_landing_motion_config(
                row["landing_motion_config"],
                scope="tenant",
                tenant_slug=tenant.slug,
            )
        except ValueError:
            validated = default_cfg
        return {
            "scope": "tenant",
            "tenant_slug": tenant.slug,
            "institution_sector": tenant.institution_sector,
            "hide_platform_branding": tenant.hide_platform_branding,
            "landing_motion_config": validated,
            "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
        }

    return {
        "scope": "tenant",
        "tenant_slug": tenant.slug,
        "institution_sector": tenant.institution_sector,
        "hide_platform_branding": tenant.hide_platform_branding,
        "landing_motion_config": default_cfg,
        "updated_at": None,
    }


@landing_motion_router.patch("/api/v1/cms/landing-motion")
async def patch_tenant_landing_motion(
    payload: LandingMotionConfigModel,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.cms.write")),
) -> dict[str, Any]:
    """Institution Super Admin / CMS role: validate & persist tenant panoramic slide deck config."""
    try:
        validated = validate_landing_motion_config(
            payload.model_dump(),
            scope="tenant",
            tenant_slug=tenant.slug,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    existing = (
        await db.execute(
            text(
                """
                SELECT id::text, landing_motion_config
                FROM school_landing_pages
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    old_cfg = dict(existing["landing_motion_config"]) if existing and existing["landing_motion_config"] else {}
    cfg_json = json.dumps(validated, ensure_ascii=False)

    if existing:
        row = (
            await db.execute(
                text(
                    """
                    UPDATE school_landing_pages
                    SET landing_motion_config = CAST(:cfg AS jsonb),
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    RETURNING id::text, updated_at
                    """
                ),
                {"cfg": cfg_json, "id": existing["id"]},
            )
        ).mappings().one()
    else:
        school_en = tenant.branding_config.get("brand_name_en") or tenant.slug.replace("-", " ").title()
        school_ar = tenant.branding_config.get("brand_name_ar") or tenant.slug
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO school_landing_pages (
                        campus_id, hero_title_en, hero_title_ar,
                        landing_motion_config, is_published
                    )
                    VALUES (
                        NULL, :hero_en, :hero_ar,
                        CAST(:cfg AS jsonb), TRUE
                    )
                    RETURNING id::text, updated_at
                    """
                ),
                {"hero_en": school_en, "hero_ar": school_ar, "cfg": cfg_json},
            )
        ).mappings().one()

    await db.execute(
        text(
            """
            INSERT INTO audit_logs
                (actor_user_id, action, entity_table, entity_id, old_values, new_values)
            VALUES
                (CAST(:actor_id AS uuid), 'UPDATE', 'school_landing_pages', CAST(:entity_id AS uuid),
                 CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb))
            """
        ),
        {
            "actor_id": user.user_id,
            "entity_id": row["id"],
            "old_vals": json.dumps({"landing_motion_config": old_cfg}, ensure_ascii=False),
            "new_vals": json.dumps({"landing_motion_config": validated}, ensure_ascii=False),
        },
    )

    return {
        "scope": "tenant",
        "tenant_slug": tenant.slug,
        "landing_motion_config": validated,
        "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


@landing_motion_router.post(
    "/api/v1/cms/landing-motion/media",
    status_code=status.HTTP_201_CREATED,
)
async def upload_tenant_landing_media(
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(require_permission("admin.cms.write")),
) -> dict[str, Any]:
    """CMS role: upload panoramic image or MP4/WebM loop confined strictly to /media/{tenant_slug}/landing/."""
    raw_bytes = await file.read()
    try:
        stored = store_confined_landing_media_asset(
            raw_bytes=raw_bytes,
            original_filename=file.filename or "school-slide.jpg",
            scope="tenant",
            tenant_slug=tenant.slug,
            media_root=MEDIA_ROOT,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO media_assets
                    (folder, original_filename, public_url, mime_type, size_bytes, checksum_sha256, uploaded_by)
                VALUES
                    ('landing', :original_filename, :public_url, :mime_type, :size_bytes, :checksum_sha256, CAST(:actor_id AS uuid))
                RETURNING id::text, created_at
                """
            ),
            {
                "original_filename": stored["original_filename"],
                "public_url": stored["public_url"],
                "mime_type": stored["mime_type"],
                "size_bytes": stored["size_bytes"],
                "checksum_sha256": stored["checksum_sha256"],
                "actor_id": user.user_id,
            },
        )
    ).mappings().one()

    await db.execute(
        text(
            """
            INSERT INTO audit_logs
                (actor_user_id, action, entity_table, entity_id, new_values)
            VALUES
                (CAST(:actor_id AS uuid), 'INSERT', 'media_assets', CAST(:entity_id AS uuid), CAST(:new_vals AS jsonb))
            """
        ),
        {
            "actor_id": user.user_id,
            "entity_id": row["id"],
            "new_vals": json.dumps({"folder": "landing", **stored}, ensure_ascii=False),
        },
    )

    return {
        "scope": "tenant",
        "tenant_slug": tenant.slug,
        "id": row["id"],
        **stored,
    }
