"""Phase P9 — OxenGL Enterprise Governance Suite Router (`/api/v1/tenant-settings/...`).

Exposes:
  1. Tenant Branding Studio & Asset Management:
       - GET    /api/v1/tenant-settings/branding
       - PUT    /api/v1/tenant-settings/branding
       - POST   /api/v1/tenant-settings/branding/assets/{asset_type}
       - DELETE /api/v1/tenant-settings/branding/assets/{asset_type}
  2. Multi-Domain Registry & DNS/SSL Verification (Control Plane `tenant_custom_domains`):
       - GET    /api/v1/tenant-settings/domains
       - POST   /api/v1/tenant-settings/domains
       - POST   /api/v1/tenant-settings/domains/{domain_id}/verify-dns
       - PATCH  /api/v1/tenant-settings/domains/{domain_id}
       - DELETE /api/v1/tenant-settings/domains/{domain_id}
  3. Enterprise Organizational Management & Hierarchy Tree (Isolated Tenant `org_units`):
       - GET    /api/v1/tenant-settings/org-profile
       - PUT    /api/v1/tenant-settings/org-profile
       - GET    /api/v1/tenant-settings/org-tree
       - POST   /api/v1/tenant-settings/org-tree/sync-defaults
       - POST   /api/v1/tenant-settings/org-units
       - PATCH  /api/v1/tenant-settings/org-units/{unit_id}
       - DELETE /api/v1/tenant-settings/org-units/{unit_id}
  4. Database & Migration Telemetry:
       - GET    /api/v1/tenant-settings/database-status
  5. Scoped Tenant API Keys (Isolated Tenant `tenant_api_keys`, SHA-256 hashed):
       - GET    /api/v1/tenant-settings/api-keys
       - POST   /api/v1/tenant-settings/api-keys
       - POST   /api/v1/tenant-settings/api-keys/{key_id}/revoke
       - DELETE /api/v1/tenant-settings/api-keys/{key_id}
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing_gate import enforce_infrastructure_feature_for_tenant
from app.core.edge_license import (
    enforce_campus_edge_entitlement,
    evaluate_campus_edge_entitlement,
    mint_edge_license_lease_jwt,
    record_edge_kit_issuance,
)
from app.core.sector_rules import normalize_institution_type
from app.modules.releases.client_releases_router import build_campus_edge_kit_zip
from app.core.security import AuthenticatedUser, get_current_user
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    get_tenant_db,
    invalidate_tenant_cache,
    resolve_tenant,
    settings,
)
from app.modules.admin_cms.external_db_and_domains_router import (
    LATEST_TENANT_SCHEMA_VERSION,
    _live_resolve_cname_and_tls,
    evaluate_domain_cname_and_tls,
    validate_custom_domain_hostname,
)
from app.modules.branding.asset_security import (
    MAX_BRANDING_ASSET_BYTES,
    cleanup_replaced_media_file,
    store_confined_media_asset,
)

tenant_settings_router = APIRouter(
    prefix="/api/v1/tenant-settings",
    tags=["Enterprise Tenant Settings & Governance (P9)"],
)

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")
BACKUP_DIR = Path(os.getenv("BACKUP_DIR", "/opt/school-erp/backups"))

PLATFORM_FALLBACK_LOGO = "/brand/eduerp-logo.png"
PLATFORM_FALLBACK_FAVICON = "/favicon.ico"
PLATFORM_FALLBACK_TOUCH_ICON = "/brand/apple-touch-icon.png"

ACCENT_COLOR_PRESETS: list[dict[str, str]] = [
    {"id": "royal_indigo", "name_ar": "نيلي ملكي (الافتراضي)", "name_en": "Royal Indigo (Default)", "hex": "#3730A3"},
    {"id": "oxen_flame", "name_ar": "برتقالي أوكسن", "name_en": "Flame Orange", "hex": "#F05627"},
    {"id": "sapphire_blue", "name_ar": "أزرق ياقوتي", "name_en": "Sapphire Blue", "hex": "#2563EB"},
    {"id": "emerald_green", "name_ar": "أخضر زمردي", "name_en": "Emerald Green", "hex": "#10B981"},
    {"id": "indigo_violet", "name_ar": "بنفسجي عصري", "name_en": "Indigo Violet", "hex": "#6366F1"},
    {"id": "crimson_red", "name_ar": "أحمر قرمزي", "name_en": "Crimson Red", "hex": "#DC2626"},
    {"id": "amber_gold", "name_ar": "ذهبي عنبري", "name_en": "Amber Gold", "hex": "#D97706"},
    {"id": "teal_ocean", "name_ar": "تركوازي مؤسسي", "name_en": "Institutional Teal", "hex": "#0D9488"},
]

SIDEBAR_TONE_PRESETS: list[dict[str, str]] = [
    {"id": "edu_midnight", "name_ar": "ليلي تعليمي عميق", "name_en": "Edu Midnight", "hex": "#090f1c"},
    {"id": "obsidian_night", "name_ar": "أوبسيديان داكن", "name_en": "Obsidian Night", "hex": "#0b0d19"},
    {"id": "deep_slate", "name_ar": "سليت رمادي عميق", "name_en": "Deep Slate", "hex": "#0f172a"},
    {"id": "carbon_coal", "name_ar": "فحم كربوني نقي", "name_en": "Carbon Coal", "hex": "#18181b"},
    {"id": "dark_petrol", "name_ar": "بترولي داكن", "name_en": "Dark Petrol", "hex": "#04171d"},
]
SIDEBAR_TONE_HEX_BY_ID: dict[str, str] = {p["id"]: p["hex"] for p in SIDEBAR_TONE_PRESETS}

_ADMIN_ROLES: frozenset[str] = frozenset(
    {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL", "ADMIN", "OWNER", "PLATFORM_SUPER_ADMIN"}
)
_EDGE_KIT_ADMIN_ROLES: frozenset[str] = frozenset(
    {"SCHOOL_ADMIN", "SUPER_ADMIN", "PLATFORM_SUPER_ADMIN"}
)
_UNIT_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,63}$")
_ALLOWED_ASSET_MAP: dict[str, tuple[str, str | None]] = {
    "logo": ("logo_light_url", None),
    "logo-light": ("logo_light_url", None),
    "logo-dark": ("logo_dark_url", None),
    "favicon": ("favicon_url", "favicon_url"),
    "stamp": ("official_stamp_url", "stamp_image_url"),
    "touch-icon": ("apple_touch_icon_url", None),
}
_VALID_UNIT_TYPES: frozenset[str] = frozenset(
    {"HEADQUARTERS", "CAMPUS_BRANCH", "FACULTY_STAGE", "ACADEMIC_DEPT", "ADMIN_DEPT", "COST_CENTER"}
)
_VALID_API_SCOPES: list[dict[str, str]] = [
    {"code": "sis:read", "label_ar": "قراءة سجلات الطلاب", "label_en": "Read Student / SIS Records"},
    {"code": "sis:write", "label_ar": "تحديث سجلات الطلاب", "label_en": "Write Student / SIS Records"},
    {"code": "academics:read", "label_ar": "قراءة الأكاديمية والدرجات", "label_en": "Read Academics & Grades"},
    {"code": "attendance:write", "label_ar": "إدخال الحضور والبصمة", "label_en": "Ingest Attendance & Biometrics"},
    {"code": "finance:read", "label_ar": "قراءة الفواتير والقيود", "label_en": "Read Invoices & Finance"},
    {"code": "finance:write", "label_ar": "تسجيل الدفعات والسندات", "label_en": "Post Receipts & Payments"},
    {"code": "webhooks:manage", "label_ar": "إدارة الويب هوك والإشعارات", "label_en": "Manage Webhooks & Notifications"},
    {"code": "org:read", "label_ar": "قراءة الهيكل المؤسسي", "label_en": "Read Enterprise Org Tree"},
]


def _require_settings_read(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    roles = {r.upper() for r in (user.roles or [])}
    perms = set(user.permissions or [])
    if roles & _ADMIN_ROLES or perms & {"admin.settings.read", "admin.settings.write", "admin.branding.read", "admin.branding.write", "*"}:
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Administrative permissions required to view tenant governance settings.",
    )


def _require_settings_write(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    roles = {r.upper() for r in (user.roles or [])}
    perms = set(user.permissions or [])
    if roles & _ADMIN_ROLES or perms & {"admin.settings.write", "admin.branding.write", "admin.org.manage", "admin.api_keys.manage", "*"}:
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Administrative permissions required to modify tenant governance settings.",
    )


def _require_edge_kit_admin(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    roles = {r.upper() for r in (user.roles or [])}
    if roles & _EDGE_KIT_ADMIN_ROLES:
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only SCHOOL_ADMIN or SUPER_ADMIN can provision the licensed Campus Edge Server Kit.",
    )


def get_sector_org_labels(institution_type: str | None) -> dict[str, dict[str, str]]:
    """Returns sector-authentic Org Tree node labels with zero K-12 text leakage on universities."""
    inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    if inst == "COLLEGE_UNIVERSITY":
        return {
            "HEADQUARTERS": {"ar": "رئاسة الجامعة", "en": "University Presidency"},
            "CAMPUS_BRANCH": {"ar": "الحرم الجامعي", "en": "University Campus"},
            "FACULTY_STAGE": {"ar": "الكليات", "en": "Faculties & Colleges"},
            "ACADEMIC_DEPT": {"ar": "الأقسام العلمية", "en": "Academic Departments"},
            "ADMIN_DEPT": {"ar": "الأقسام الإدارية والعمادات", "en": "Deanships & Admin Units"},
            "COST_CENTER": {"ar": "مراكز التكلفة", "en": "Cost Centers"},
        }
    if inst == "TRAINING_INSTITUTE":
        return {
            "HEADQUARTERS": {"ar": "إدارة المعهد", "en": "Institute Directorate"},
            "CAMPUS_BRANCH": {"ar": "فروع التدريب", "en": "Training Branches"},
            "FACULTY_STAGE": {"ar": "مسارات التدريب", "en": "Training Tracks"},
            "ACADEMIC_DEPT": {"ar": "أقسام التدريب", "en": "Training Departments"},
            "ADMIN_DEPT": {"ar": "الأقسام الإدارية", "en": "Admin Units"},
            "COST_CENTER": {"ar": "مراكز التكلفة", "en": "Cost Centers"},
        }
    # K12_SCHOOL, MULTI_CAMPUS_GROUP, KINDERGARTEN_NURSERY
    return {
        "HEADQUARTERS": {"ar": "الإدارة العامة", "en": "General Administration"},
        "CAMPUS_BRANCH": {"ar": "الفروع والمجمعات", "en": "Branches & Campuses"},
        "FACULTY_STAGE": {"ar": "المراحل الدراسية", "en": "Academic Stages"},
        "ACADEMIC_DEPT": {"ar": "الأقسام التعليمية", "en": "Instructional Departments"},
        "ADMIN_DEPT": {"ar": "الأقسام الإدارية", "en": "Administrative Units"},
        "COST_CENTER": {"ar": "مراكز التكلفة", "en": "Cost Centers"},
    }


def _effective_asset_url(raw_url: str | None, fallback: str, default_suffixes: tuple[str, ...]) -> str:
    if not raw_url:
        return fallback
    cleaned = str(raw_url).strip()
    if not cleaned or any(cleaned.endswith(suf) for suf in default_suffixes):
        return fallback
    return cleaned


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class TenantBrandingStudioUpdate(BaseModel):
    brand_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    brand_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    primary_color: str | None = Field(default=None, pattern="^#[0-9A-Fa-f]{6}$")
    secondary_color: str | None = Field(default=None, pattern="^#[0-9A-Fa-f]{6}$")
    accent_color: str | None = Field(default=None, pattern="^#[0-9A-Fa-f]{6}$")
    logo_scale_pct: int | None = Field(default=None, ge=50, le=150)
    sidebar_tone_preset: str | None = Field(default=None, max_length=32)
    sidebar_bg_hex: str | None = Field(default=None, pattern="^#[0-9A-Fa-f]{6}$")
    report_header_en: str | None = None
    report_header_ar: str | None = None
    report_footer_en: str | None = None
    report_footer_ar: str | None = None
    hide_platform_branding: bool | None = None


class CustomDomainCreateRequest(BaseModel):
    domain: str = Field(min_length=3, max_length=255)
    is_primary: bool = False


class CustomDomainPatchRequest(BaseModel):
    is_primary: bool = True


class OrgProfileUpdateRequest(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=255)
    name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    currency_code: str | None = Field(default=None, min_length=3, max_length=8)
    default_locale: str | None = Field(default=None, pattern="^(ar|en)$")
    license_ministry_no: str | None = Field(default=None, max_length=120)
    commercial_registration: str | None = Field(default=None, max_length=120)
    tax_id: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=160)
    website: str | None = Field(default=None, max_length=255)
    address_ar: str | None = Field(default=None, max_length=400)
    address_en: str | None = Field(default=None, max_length=400)
    executive_head_ar: str | None = Field(default=None, max_length=160)
    executive_head_en: str | None = Field(default=None, max_length=160)


class OrgUnitCreateRequest(BaseModel):
    parent_id: str | None = None
    unit_type: str = Field(
        pattern="^(HEADQUARTERS|CAMPUS_BRANCH|FACULTY_STAGE|ACADEMIC_DEPT|ADMIN_DEPT|COST_CENTER)$"
    )
    code: str = Field(min_length=2, max_length=64)
    name_ar: str = Field(min_length=2, max_length=200)
    name_en: str = Field(min_length=2, max_length=200)
    campus_id: str | None = None
    faculty_id: str | None = None
    manager_user_id: str | None = None
    cost_center_code: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=160)
    location_text: str | None = Field(default=None, max_length=400)
    is_active: bool = True
    sort_order: int = Field(default=100, ge=0, le=9999)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class OrgUnitPatchRequest(BaseModel):
    parent_id: str | None = None
    clear_parent: bool = False
    unit_type: str | None = Field(
        default=None,
        pattern="^(HEADQUARTERS|CAMPUS_BRANCH|FACULTY_STAGE|ACADEMIC_DEPT|ADMIN_DEPT|COST_CENTER)$",
    )
    code: str | None = Field(default=None, min_length=2, max_length=64)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    campus_id: str | None = None
    faculty_id: str | None = None
    manager_user_id: str | None = None
    cost_center_code: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=160)
    location_text: str | None = Field(default=None, max_length=400)
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=9999)
    metadata_json: dict[str, Any] | None = None


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    scopes: list[str] = Field(default_factory=lambda: ["sis:read", "academics:read"])
    expires_in_days: int | None = Field(default=365, ge=1, le=3650)


# ------------------------------------------------------------------
# 1. Tenant Branding Studio & Asset Endpoints
# ------------------------------------------------------------------
async def _ensure_branding_row(db: AsyncSession, tenant: TenantContext) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text, brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                       favicon_url, apple_touch_icon_url, login_banner_url,
                       official_stamp_url, principal_signature_url,
                       primary_color, secondary_color, accent_color,
                       COALESCE(logo_scale_pct, 100) AS logo_scale_pct,
                       COALESCE(sidebar_tone_preset, 'edu_midnight') AS sidebar_tone_preset,
                       sidebar_bg_hex,
                       COALESCE(org_legal_metadata, '{}'::jsonb) AS org_legal_metadata,
                       report_header_en, report_header_ar, report_footer_en, report_footer_ar,
                       hide_platform_branding, updated_at
                FROM school_branding_settings
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()
    if row:
        return dict(row)

    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO school_branding_settings (
                    campus_id, brand_name_en, brand_name_ar,
                    primary_color, secondary_color, accent_color,
                    logo_scale_pct, sidebar_tone_preset, sidebar_bg_hex,
                    hide_platform_branding
                )
                VALUES (
                    NULL, :name_en, :name_ar, '#3730A3', '#0D9488', '#6366F1',
                    100, 'edu_midnight', '#090f1c', :hide_plat
                )
                RETURNING id::text, brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                          favicon_url, apple_touch_icon_url, login_banner_url,
                          official_stamp_url, principal_signature_url,
                          primary_color, secondary_color, accent_color,
                          logo_scale_pct, sidebar_tone_preset, sidebar_bg_hex,
                          org_legal_metadata, report_header_en, report_header_ar,
                          report_footer_en, report_footer_ar, hide_platform_branding, updated_at
                """
            ),
            {
                "name_en": tenant.branding_config.get("brand_name_en") or tenant.slug.title(),
                "name_ar": tenant.branding_config.get("brand_name_ar") or tenant.slug,
                "hide_plat": bool(tenant.hide_platform_branding),
            },
        )
    ).mappings().one()
    return dict(inserted)


def _format_branding_payload(row: dict[str, Any], tenant: TenantContext) -> dict[str, Any]:
    tone_id = row.get("sidebar_tone_preset") or "edu_midnight"
    tone_hex = row.get("sidebar_bg_hex") or SIDEBAR_TONE_HEX_BY_ID.get(tone_id, "#090f1c")
    effective_logo = _effective_asset_url(
        row.get("logo_light_url"),
        PLATFORM_FALLBACK_LOGO,
        ("/default-school-logo.svg", "/logo-light.svg"),
    )
    effective_favicon = _effective_asset_url(
        row.get("favicon_url"),
        PLATFORM_FALLBACK_FAVICON,
        ("/default-favicon.svg", "/favicon.svg"),
    )
    updated_at = row.get("updated_at")
    return {
        "slug": tenant.slug,
        "institution_type": normalize_institution_type(tenant.institution_type),
        "brand_name_en": row.get("brand_name_en") or tenant.slug.title(),
        "brand_name_ar": row.get("brand_name_ar") or tenant.slug,
        "logo_light_url": row.get("logo_light_url"),
        "logo_dark_url": row.get("logo_dark_url"),
        "effective_logo_url": effective_logo,
        "has_custom_logo": effective_logo != PLATFORM_FALLBACK_LOGO,
        "logo_scale_pct": int(row.get("logo_scale_pct") or 100),
        "favicon_url": row.get("favicon_url"),
        "effective_favicon_url": effective_favicon,
        "has_custom_favicon": effective_favicon != PLATFORM_FALLBACK_FAVICON,
        "apple_touch_icon_url": row.get("apple_touch_icon_url") or PLATFORM_FALLBACK_TOUCH_ICON,
        "official_stamp_url": row.get("official_stamp_url"),
        "primary_color": row.get("primary_color") or "#3730A3",
        "secondary_color": row.get("secondary_color") or "#0D9488",
        "accent_color": row.get("accent_color") or "#6366F1",
        "sidebar_tone_preset": tone_id,
        "sidebar_bg_hex": tone_hex,
        "report_header_en": row.get("report_header_en"),
        "report_header_ar": row.get("report_header_ar"),
        "report_footer_en": row.get("report_footer_en"),
        "report_footer_ar": row.get("report_footer_ar"),
        "hide_platform_branding": bool(row.get("hide_platform_branding")),
        "platform_fallback_logo": PLATFORM_FALLBACK_LOGO,
        "platform_fallback_favicon": PLATFORM_FALLBACK_FAVICON,
        "accent_color_presets": ACCENT_COLOR_PRESETS,
        "sidebar_tone_presets": SIDEBAR_TONE_PRESETS,
        "updated_at": updated_at.isoformat() if hasattr(updated_at, "isoformat") else updated_at,
    }


async def _sync_branding_to_control_plane(tenant: TenantContext, row: dict[str, Any]) -> None:
    tone_id = row.get("sidebar_tone_preset") or "edu_midnight"
    tone_hex = row.get("sidebar_bg_hex") or SIDEBAR_TONE_HEX_BY_ID.get(tone_id, "#090f1c")
    merged_cfg = {
        **(tenant.branding_config or {}),
        "brand_name_en": row.get("brand_name_en"),
        "brand_name_ar": row.get("brand_name_ar"),
        "logo_light_url": row.get("logo_light_url"),
        "logo_dark_url": row.get("logo_dark_url"),
        "favicon_url": row.get("favicon_url"),
        "apple_touch_icon_url": row.get("apple_touch_icon_url"),
        "official_stamp_url": row.get("official_stamp_url"),
        "primary_color": row.get("primary_color") or "#3730A3",
        "secondary_color": row.get("secondary_color") or "#0D9488",
        "accent_color": row.get("accent_color") or "#6366F1",
        "logo_scale_pct": int(row.get("logo_scale_pct") or 100),
        "sidebar_tone_preset": tone_id,
        "sidebar_bg_hex": tone_hex,
        "hide_platform_branding": bool(row.get("hide_platform_branding")),
    }
    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET name_en = COALESCE(:brand_name_en, name_en),
                    name_ar = COALESCE(:brand_name_ar, name_ar),
                    branding_config = CAST(:cfg AS jsonb),
                    logo_scale_pct = :scale_pct,
                    favicon_url = :favicon_url,
                    sidebar_tone_preset = :tone_preset,
                    sidebar_bg_hex = :tone_hex,
                    stamp_image_url = :stamp_url,
                    hide_platform_branding = :hide_plat,
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "brand_name_en": row.get("brand_name_en"),
                "brand_name_ar": row.get("brand_name_ar"),
                "cfg": json.dumps(merged_cfg, default=str),
                "scale_pct": int(row.get("logo_scale_pct") or 100),
                "favicon_url": row.get("favicon_url"),
                "tone_preset": tone_id,
                "tone_hex": tone_hex,
                "stamp_url": row.get("official_stamp_url"),
                "hide_plat": bool(row.get("hide_platform_branding")),
                "tid": tenant.tenant_id,
            },
        )
        await ctrl_db.commit()
    await invalidate_tenant_cache(
        slug=tenant.slug,
        custom_domain=tenant.custom_domain,
        tenant_id=tenant.tenant_id,
    )


@tenant_settings_router.get("/branding")
async def get_tenant_branding_studio(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_read),
) -> dict[str, Any]:
    row = await _ensure_branding_row(db, tenant)
    return _format_branding_payload(row, tenant)


@tenant_settings_router.put("/branding")
async def update_tenant_branding_studio(
    payload: TenantBrandingStudioUpdate,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    if payload.hide_platform_branding is True:
        await enforce_infrastructure_feature_for_tenant(tenant.tenant_id, "hide_platform_branding")

    current = await _ensure_branding_row(db, tenant)

    tone_preset = payload.sidebar_tone_preset or current.get("sidebar_tone_preset") or "edu_midnight"
    if tone_preset not in SIDEBAR_TONE_HEX_BY_ID:
        tone_preset = "edu_midnight"
    tone_hex = payload.sidebar_bg_hex or SIDEBAR_TONE_HEX_BY_ID.get(tone_preset, "#090f1c")

    updated = (
        await db.execute(
            text(
                """
                UPDATE school_branding_settings
                SET brand_name_en = COALESCE(:brand_name_en, brand_name_en),
                    brand_name_ar = COALESCE(:brand_name_ar, brand_name_ar),
                    primary_color = COALESCE(:primary_color, primary_color),
                    secondary_color = COALESCE(:secondary_color, secondary_color),
                    accent_color = COALESCE(:accent_color, accent_color),
                    logo_scale_pct = COALESCE(:logo_scale_pct, logo_scale_pct),
                    sidebar_tone_preset = :sidebar_tone_preset,
                    sidebar_bg_hex = :sidebar_bg_hex,
                    report_header_en = COALESCE(:report_header_en, report_header_en),
                    report_header_ar = COALESCE(:report_header_ar, report_header_ar),
                    report_footer_en = COALESCE(:report_footer_en, report_footer_en),
                    report_footer_ar = COALESCE(:report_footer_ar, report_footer_ar),
                    hide_platform_branding = COALESCE(:hide_platform_branding, hide_platform_branding),
                    updated_at = NOW()
                WHERE campus_id IS NULL
                RETURNING id::text, brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                          favicon_url, apple_touch_icon_url, login_banner_url,
                          official_stamp_url, principal_signature_url,
                          primary_color, secondary_color, accent_color,
                          logo_scale_pct, sidebar_tone_preset, sidebar_bg_hex,
                          org_legal_metadata, report_header_en, report_header_ar,
                          report_footer_en, report_footer_ar, hide_platform_branding, updated_at
                """
            ),
            {
                "brand_name_en": payload.brand_name_en.strip() if payload.brand_name_en else None,
                "brand_name_ar": payload.brand_name_ar.strip() if payload.brand_name_ar else None,
                "primary_color": payload.primary_color,
                "secondary_color": payload.secondary_color,
                "accent_color": payload.accent_color,
                "logo_scale_pct": payload.logo_scale_pct,
                "sidebar_tone_preset": tone_preset,
                "sidebar_bg_hex": tone_hex,
                "report_header_en": payload.report_header_en,
                "report_header_ar": payload.report_header_ar,
                "report_footer_en": payload.report_footer_en,
                "report_footer_ar": payload.report_footer_ar,
                "hide_platform_branding": payload.hide_platform_branding,
            },
        )
    ).mappings().one()
    row_dict = dict(updated)
    await db.commit()
    await _sync_branding_to_control_plane(tenant, row_dict)
    return {"status": "updated", "branding": _format_branding_payload(row_dict, tenant)}


@tenant_settings_router.post("/branding/assets/{asset_type}")
async def upload_tenant_branding_studio_asset(
    asset_type: str,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    norm = asset_type.strip().lower()
    mapping = _ALLOWED_ASSET_MAP.get(norm)
    if not mapping:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported asset_type '{asset_type}'. Allowed: {sorted(_ALLOWED_ASSET_MAP.keys())}",
        )
    tenant_col, _ctrl_col = mapping
    raw_bytes = await file.read()

    # Favicon strict format check (.ico, .svg, .png <= 2MB)
    content_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if norm == "favicon":
        filename_lower = (file.filename or "").lower()
        if not content_type or content_type == "application/octet-stream":
            if filename_lower.endswith(".ico"):
                content_type = "image/x-icon"
            elif filename_lower.endswith(".svg"):
                content_type = "image/svg+xml"
            elif filename_lower.endswith(".png"):
                content_type = "image/png"
        if content_type not in {"image/x-icon", "image/vnd.microsoft.icon", "image/svg+xml", "image/png"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Favicon must be .ico, .svg, or .png (max 2MB).",
            )

    current = await _ensure_branding_row(db, tenant)
    old_url = current.get(tenant_col)
    asset_prefix = "logo-light" if norm == "logo" else norm

    active_media_root = Path(os.getenv("MEDIA_ROOT") or MEDIA_ROOT)
    try:
        public_url, saved_path, cleaned_old = store_confined_media_asset(
            media_root=active_media_root,
            scope_prefix=tenant.slug,
            category="branding",
            asset_prefix=asset_prefix,
            raw_bytes=raw_bytes,
            content_type=content_type,
            old_url=old_url,
            allow_svg=True,
            allow_ico=(norm == "favicon"),
            max_bytes=MAX_BRANDING_ASSET_BYTES,
            media_base_url=MEDIA_BASE_URL,
        )
        if not saved_path.resolve().is_relative_to(active_media_root.resolve()):
            raise ValueError("Uploaded asset path escaped MEDIA_ROOT.")
    except ValueError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "exceeds maximum" in str(exc).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    updated = (
        await db.execute(
            text(
                f"""
                UPDATE school_branding_settings
                SET {tenant_col} = :url, updated_at = NOW()
                WHERE campus_id IS NULL
                RETURNING id::text, brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                          favicon_url, apple_touch_icon_url, login_banner_url,
                          official_stamp_url, principal_signature_url,
                          primary_color, secondary_color, accent_color,
                          logo_scale_pct, sidebar_tone_preset, sidebar_bg_hex,
                          org_legal_metadata, report_header_en, report_header_ar,
                          report_footer_en, report_footer_ar, hide_platform_branding, updated_at
                """
            ),
            {"url": public_url},
        )
    ).mappings().one()

    if tenant_col == "official_stamp_url":
        has_doc_tbl = (
            await db.execute(text("SELECT to_regclass('public.tenant_document_branding') IS NOT NULL"))
        ).scalar_one()
        if has_doc_tbl:
            doc_id = (
                await db.execute(
                    text("SELECT id::text FROM tenant_document_branding WHERE campus_id IS NULL LIMIT 1")
                )
            ).scalar_one_or_none()
            if doc_id:
                await db.execute(
                    text(
                        "UPDATE tenant_document_branding SET official_stamp_url = :url, updated_at = NOW() WHERE id = CAST(:id AS uuid)"
                    ),
                    {"url": public_url, "id": doc_id},
                )
            else:
                await db.execute(
                    text(
                        "INSERT INTO tenant_document_branding (campus_id, official_stamp_url) VALUES (NULL, :url)"
                    ),
                    {"url": public_url},
                )

    row_dict = dict(updated)
    await db.commit()
    await _sync_branding_to_control_plane(tenant, row_dict)
    return {
        "status": "uploaded",
        "asset_type": norm,
        "url": public_url,
        "previous_file_cleaned": cleaned_old,
        "branding": _format_branding_payload(row_dict, tenant),
    }


@tenant_settings_router.delete("/branding/assets/{asset_type}")
async def delete_tenant_branding_studio_asset(
    asset_type: str,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    norm = asset_type.strip().lower()
    mapping = _ALLOWED_ASSET_MAP.get(norm)
    if not mapping:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported asset_type '{asset_type}'.",
        )
    tenant_col, _ctrl_col = mapping
    current = await _ensure_branding_row(db, tenant)
    old_url = current.get(tenant_col)

    active_media_root = Path(os.getenv("MEDIA_ROOT") or MEDIA_ROOT)
    cleaned = False
    if old_url:
        cleaned = cleanup_replaced_media_file(
            media_root=active_media_root,
            scope_prefix=tenant.slug,
            category="branding",
            old_url=old_url,
            new_url="",
            media_base_url=MEDIA_BASE_URL,
        )

    fallback_values: dict[str, str | None] = {
        "logo_light_url": PLATFORM_FALLBACK_LOGO,
        "favicon_url": PLATFORM_FALLBACK_FAVICON,
        "logo_dark_url": None,
        "official_stamp_url": None,
        "apple_touch_icon_url": None,
    }
    reset_val = fallback_values.get(tenant_col)

    updated = (
        await db.execute(
            text(
                f"""
                UPDATE school_branding_settings
                SET {tenant_col} = :reset_val, updated_at = NOW()
                WHERE campus_id IS NULL
                RETURNING id::text, brand_name_en, brand_name_ar, logo_light_url, logo_dark_url,
                          favicon_url, apple_touch_icon_url, login_banner_url,
                          official_stamp_url, principal_signature_url,
                          primary_color, secondary_color, accent_color,
                          logo_scale_pct, sidebar_tone_preset, sidebar_bg_hex,
                          org_legal_metadata, report_header_en, report_header_ar,
                          report_footer_en, report_footer_ar, hide_platform_branding, updated_at
                """
            ),
            {"reset_val": reset_val},
        )
    ).mappings().one()

    if tenant_col == "official_stamp_url":
        has_doc_tbl = (
            await db.execute(text("SELECT to_regclass('public.tenant_document_branding') IS NOT NULL"))
        ).scalar_one()
        if has_doc_tbl:
            await db.execute(
                text(
                    "UPDATE tenant_document_branding SET official_stamp_url = NULL, updated_at = NOW() WHERE campus_id IS NULL"
                )
            )

    row_dict = dict(updated)
    await db.commit()
    await _sync_branding_to_control_plane(tenant, row_dict)
    return {
        "status": "deleted",
        "asset_type": norm,
        "file_removed": cleaned,
        "branding": _format_branding_payload(row_dict, tenant),
    }


# ------------------------------------------------------------------
# 2. Custom Domains Registry & DNS/SSL Verification (Control Plane)
# ------------------------------------------------------------------
def _serialize_domain_row(row: dict[str, Any], cname_target: str) -> dict[str, Any]:
    out = dict(row)
    for ts_key in ("verified_at", "last_checked_at", "created_at", "updated_at"):
        if out.get(ts_key) is not None and hasattr(out[ts_key], "isoformat"):
            out[ts_key] = out[ts_key].isoformat()
    out["cname_target"] = cname_target
    out["txt_host"] = f"_eduerp-verify.{out['domain']}"
    return out


@tenant_settings_router.get("/domains")
async def list_tenant_custom_domains(
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_settings_read),
) -> dict[str, Any]:
    base_domain = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower()
    cname_target = f"cname.{base_domain}"
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, tenant_id::text, domain, is_primary, verification_token,
                           dns_status, ssl_status, verified_at, last_checked_at, last_error,
                           created_at, updated_at
                    FROM tenant_custom_domains
                    WHERE tenant_id = CAST(:tid AS uuid)
                    ORDER BY is_primary DESC, created_at DESC
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().all()
    return {
        "tenant_slug": tenant.slug,
        "primary_subdomain": f"{tenant.slug}.{base_domain}",
        "cname_target": cname_target,
        "domains": [_serialize_domain_row(dict(r), cname_target) for r in rows],
    }


@tenant_settings_router.post("/domains", status_code=status.HTTP_201_CREATED)
async def register_tenant_custom_domain(
    payload: CustomDomainCreateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    base_domain = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower()
    cname_target = f"cname.{base_domain}"
    try:
        clean_domain = validate_custom_domain_hostname(payload.domain)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if clean_domain == base_domain or clean_domain.endswith(f".{base_domain}"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot register a platform-managed '{base_domain}' subdomain as a custom domain.",
        )

    token = f"eduerp-verify-{secrets.token_hex(16)}"

    async with ControlSessionLocal() as ctrl_db:
        existing = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, tenant_id::text
                    FROM tenant_custom_domains
                    WHERE LOWER(domain) = :dom
                    LIMIT 1
                    """
                ),
                {"dom": clean_domain},
            )
        ).mappings().first()
        if existing:
            if existing["tenant_id"] != tenant.tenant_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This custom domain is already registered to another institution.",
                )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This custom domain is already registered on your institution.",
            )

        if payload.is_primary:
            await ctrl_db.execute(
                text(
                    "UPDATE tenant_custom_domains SET is_primary = FALSE WHERE tenant_id = CAST(:tid AS uuid)"
                ),
                {"tid": tenant.tenant_id},
            )

        inserted = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO tenant_custom_domains (
                        tenant_id, domain, is_primary, verification_token, dns_status, ssl_status
                    )
                    VALUES (
                        CAST(:tid AS uuid), :dom, :is_primary, :tok, 'PENDING', 'PENDING'
                    )
                    RETURNING id::text, tenant_id::text, domain, is_primary, verification_token,
                              dns_status, ssl_status, verified_at, last_checked_at, last_error,
                              created_at, updated_at
                    """
                ),
                {
                    "tid": tenant.tenant_id,
                    "dom": clean_domain,
                    "is_primary": bool(payload.is_primary),
                    "tok": token,
                },
            )
        ).mappings().one()
        await ctrl_db.commit()

    await invalidate_tenant_cache(tenant.slug, clean_domain)
    return {
        "status": "registered",
        "domain": _serialize_domain_row(dict(inserted), cname_target),
    }


@tenant_settings_router.post("/domains/{domain_id}/verify-dns")
async def verify_tenant_custom_domain_dns(
    domain_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    base_domain = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower()
    cname_target = f"cname.{base_domain}"

    async with ControlSessionLocal() as ctrl_db:
        dom_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, tenant_id::text, domain, is_primary, verification_token,
                           dns_status, ssl_status, verified_at
                    FROM tenant_custom_domains
                    WHERE id = CAST(:did AS uuid) AND tenant_id = CAST(:tid AS uuid)
                    LIMIT 1
                    """
                ),
                {"did": domain_id, "tid": tenant.tenant_id},
            )
        ).mappings().first()
        if not dom_row:
            raise HTTPException(status_code=404, detail="Custom domain record not found.")

        domain = dom_row["domain"]
        observed_cname, tls_valid, tls_days = _live_resolve_cname_and_tls(domain)
        eval_res = evaluate_domain_cname_and_tls(
            domain=domain,
            expected_cname_target=cname_target,
            observed_cname=observed_cname,
            tls_valid=tls_valid,
            tls_expires_days=tls_days,
        )

        # Preserve already-VERIFIED state if manually/previously verified and probe is offline
        cname_ok = bool(eval_res["cname_verified"])
        dns_status = "VERIFIED" if cname_ok else ("FAILED" if observed_cname else "PENDING")
        ssl_status = "ACTIVE" if (cname_ok and tls_valid) else ("ERROR" if (observed_cname and not cname_ok) else "PENDING")
        last_error = None
        if not cname_ok:
            last_error = (
                f"Expected CNAME '{cname_target}' (observed: '{observed_cname or 'none'}') or TXT token '{dom_row['verification_token']}'."
            )

        updated = (
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenant_custom_domains
                    SET dns_status = :dns_status,
                        ssl_status = :ssl_status,
                        verified_at = CASE WHEN :is_verified THEN COALESCE(verified_at, NOW()) ELSE verified_at END,
                        last_checked_at = NOW(),
                        last_error = :last_error,
                        updated_at = NOW()
                    WHERE id = CAST(:did AS uuid)
                    RETURNING id::text, tenant_id::text, domain, is_primary, verification_token,
                              dns_status, ssl_status, verified_at, last_checked_at, last_error,
                              created_at, updated_at
                    """
                ),
                {
                    "did": domain_id,
                    "dns_status": dns_status,
                    "ssl_status": ssl_status,
                    "is_verified": (dns_status == "VERIFIED"),
                    "last_error": last_error,
                },
            )
        ).mappings().one()

        if dns_status == "VERIFIED" and (dom_row["is_primary"] or not tenant.custom_domain):
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenants
                    SET custom_domain = :dom,
                        custom_domain_verified = TRUE,
                        custom_domain_status = :cd_status,
                        custom_domain_tls_status = :tls_status,
                        custom_domain_verified_at = COALESCE(custom_domain_verified_at, NOW()),
                        custom_domain_checked_at = NOW(),
                        updated_at = NOW()
                    WHERE id = CAST(:tid AS uuid)
                    """
                ),
                {
                    "dom": domain,
                    "cd_status": "TLS_ACTIVE" if ssl_status == "ACTIVE" else "DNS_VERIFIED",
                    "tls_status": "ISSUED" if ssl_status == "ACTIVE" else "PENDING",
                    "tid": tenant.tenant_id,
                },
            )
        await ctrl_db.commit()

    await invalidate_tenant_cache(tenant.slug, domain)
    return {
        "status": "checked",
        "domain": _serialize_domain_row(dict(updated), cname_target),
        "probe": eval_res,
    }


@tenant_settings_router.patch("/domains/{domain_id}")
async def set_primary_tenant_custom_domain(
    domain_id: str,
    payload: CustomDomainPatchRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    base_domain = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower()
    cname_target = f"cname.{base_domain}"
    async with ControlSessionLocal() as ctrl_db:
        existing = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, domain, dns_status, ssl_status
                    FROM tenant_custom_domains
                    WHERE id = CAST(:did AS uuid) AND tenant_id = CAST(:tid AS uuid)
                    LIMIT 1
                    """
                ),
                {"did": domain_id, "tid": tenant.tenant_id},
            )
        ).mappings().first()
        if not existing:
            raise HTTPException(status_code=404, detail="Custom domain record not found.")

        if payload.is_primary:
            await ctrl_db.execute(
                text("UPDATE tenant_custom_domains SET is_primary = FALSE WHERE tenant_id = CAST(:tid AS uuid)"),
                {"tid": tenant.tenant_id},
            )

        updated = (
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenant_custom_domains
                    SET is_primary = :is_primary, updated_at = NOW()
                    WHERE id = CAST(:did AS uuid)
                    RETURNING id::text, tenant_id::text, domain, is_primary, verification_token,
                              dns_status, ssl_status, verified_at, last_checked_at, last_error,
                              created_at, updated_at
                    """
                ),
                {"did": domain_id, "is_primary": bool(payload.is_primary)},
            )
        ).mappings().one()

        if payload.is_primary and existing["dns_status"] == "VERIFIED":
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenants
                    SET custom_domain = :dom,
                        custom_domain_verified = TRUE,
                        custom_domain_status = :cd_status,
                        updated_at = NOW()
                    WHERE id = CAST(:tid AS uuid)
                    """
                ),
                {
                    "dom": existing["domain"],
                    "cd_status": "TLS_ACTIVE" if existing["ssl_status"] == "ACTIVE" else "DNS_VERIFIED",
                    "tid": tenant.tenant_id,
                },
            )
        await ctrl_db.commit()

    await invalidate_tenant_cache(tenant.slug, existing["domain"])
    return {"status": "updated", "domain": _serialize_domain_row(dict(updated), cname_target)}


@tenant_settings_router.delete("/domains/{domain_id}")
async def delete_tenant_custom_domain(
    domain_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        deleted = (
            await ctrl_db.execute(
                text(
                    """
                    DELETE FROM tenant_custom_domains
                    WHERE id = CAST(:did AS uuid) AND tenant_id = CAST(:tid AS uuid)
                    RETURNING id::text, domain
                    """
                ),
                {"did": domain_id, "tid": tenant.tenant_id},
            )
        ).mappings().first()
        if not deleted:
            raise HTTPException(status_code=404, detail="Custom domain record not found.")

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET custom_domain = NULL,
                    custom_domain_verified = FALSE,
                    custom_domain_status = 'UNCONFIGURED',
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid) AND LOWER(custom_domain) = LOWER(:dom)
                """
            ),
            {"tid": tenant.tenant_id, "dom": deleted["domain"]},
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(tenant.slug, deleted["domain"])
    return {"status": "deleted", "id": deleted["id"], "domain": deleted["domain"]}


# ------------------------------------------------------------------
# 3. Enterprise Org Profile & Hierarchy Tree (Isolated Tenant DB)
# ------------------------------------------------------------------
@tenant_settings_router.get("/org-profile")
async def get_enterprise_org_profile(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_read),
) -> dict[str, Any]:
    branding = await _ensure_branding_row(db, tenant)
    doc_row = (
        await db.execute(
            text(
                """
                SELECT license_ministry_no, official_stamp_url,
                       principal_title_ar, principal_title_en
                FROM tenant_document_branding
                WHERE campus_id IS NULL
                LIMIT 1
                """
            )
        )
    ).mappings().first()

    async with ControlSessionLocal() as ctrl_db:
        t_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT name_en, name_ar, institution_type, institution_sector,
                           default_locale, currency_code, timezone,
                           COALESCE(org_legal_metadata, '{}'::jsonb) AS org_legal_metadata,
                           stamp_image_url
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    LIMIT 1
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()

    legal_meta = dict((t_row["org_legal_metadata"] if t_row else None) or {})
    local_meta = dict(branding.get("org_legal_metadata") or {})
    merged_legal = {**legal_meta, **local_meta}
    if doc_row and doc_row.get("license_ministry_no") and not merged_legal.get("license_ministry_no"):
        merged_legal["license_ministry_no"] = doc_row["license_ministry_no"]

    return {
        "tenant_id": tenant.tenant_id,
        "slug": tenant.slug,
        "name_en": (t_row["name_en"] if t_row else None) or branding.get("brand_name_en") or tenant.slug.title(),
        "name_ar": (t_row["name_ar"] if t_row else None) or branding.get("brand_name_ar") or tenant.slug,
        "institution_type": normalize_institution_type(tenant.institution_type),
        "institution_sector": tenant.institution_sector,
        "default_locale": (t_row["default_locale"] if t_row else None) or tenant.default_locale,
        "currency_code": (t_row["currency_code"] if t_row else None) or tenant.currency_code,
        "timezone": (t_row["timezone"] if t_row else None) or "Asia/Aden",
        "official_stamp_url": branding.get("official_stamp_url") or (doc_row["official_stamp_url"] if doc_row else None),
        "org_legal_metadata": merged_legal,
        "sector_labels": get_sector_org_labels(tenant.institution_type),
    }


@tenant_settings_router.put("/org-profile")
async def update_enterprise_org_profile(
    payload: OrgProfileUpdateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    branding = await _ensure_branding_row(db, tenant)
    current_meta = dict(branding.get("org_legal_metadata") or {})
    for k in (
        "license_ministry_no",
        "commercial_registration",
        "tax_id",
        "phone",
        "email",
        "website",
        "address_ar",
        "address_en",
        "executive_head_ar",
        "executive_head_en",
    ):
        val = getattr(payload, k)
        if val is not None:
            current_meta[k] = val.strip()

    await db.execute(
        text(
            """
            UPDATE school_branding_settings
            SET brand_name_en = COALESCE(:name_en, brand_name_en),
                brand_name_ar = COALESCE(:name_ar, brand_name_ar),
                org_legal_metadata = CAST(:meta AS jsonb),
                updated_at = NOW()
            WHERE campus_id IS NULL
            """
        ),
        {
            "name_en": payload.name_en.strip() if payload.name_en else None,
            "name_ar": payload.name_ar.strip() if payload.name_ar else None,
            "meta": json.dumps(current_meta),
        },
    )

    if payload.license_ministry_no is not None:
        doc_id = (
            await db.execute(
                text("SELECT id::text FROM tenant_document_branding WHERE campus_id IS NULL LIMIT 1")
            )
        ).scalar_one_or_none()
        if doc_id:
            await db.execute(
                text(
                    "UPDATE tenant_document_branding SET license_ministry_no = :lic, updated_at = NOW() WHERE id = CAST(:id AS uuid)"
                ),
                {"lic": payload.license_ministry_no.strip() or None, "id": doc_id},
            )
        else:
            await db.execute(
                text(
                    "INSERT INTO tenant_document_branding (campus_id, license_ministry_no) VALUES (NULL, :lic)"
                ),
                {"lic": payload.license_ministry_no.strip() or None},
            )

    await db.commit()

    next_brand_cfg = dict(tenant.branding_config or {})
    if payload.name_en:
        clean_en = payload.name_en.strip()
        next_brand_cfg["brand_name_en"] = clean_en
        if "school_name_en" in next_brand_cfg:
            next_brand_cfg["school_name_en"] = clean_en
        if "institution_name_en" in next_brand_cfg:
            next_brand_cfg["institution_name_en"] = clean_en
    if payload.name_ar:
        clean_ar = payload.name_ar.strip()
        next_brand_cfg["brand_name_ar"] = clean_ar
        if "school_name_ar" in next_brand_cfg:
            next_brand_cfg["school_name_ar"] = clean_ar
        if "institution_name_ar" in next_brand_cfg:
            next_brand_cfg["institution_name_ar"] = clean_ar

    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET name_en = COALESCE(:name_en, name_en),
                    name_ar = COALESCE(:name_ar, name_ar),
                    branding_config = CAST(:bcfg AS jsonb),
                    currency_code = COALESCE(:currency_code, currency_code),
                    default_locale = COALESCE(:default_locale, default_locale),
                    org_legal_metadata = CAST(:meta AS jsonb),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "name_en": payload.name_en.strip() if payload.name_en else None,
                "name_ar": payload.name_ar.strip() if payload.name_ar else None,
                "bcfg": json.dumps(next_brand_cfg, default=str),
                "currency_code": payload.currency_code.strip().upper() if payload.currency_code else None,
                "default_locale": payload.default_locale,
                "meta": json.dumps(current_meta),
                "tid": tenant.tenant_id,
            },
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(
        slug=tenant.slug,
        custom_domain=tenant.custom_domain,
        tenant_id=tenant.tenant_id,
    )
    return {
        "status": "updated",
        "profile": await get_enterprise_org_profile(tenant=tenant, db=db, _user=_user),
    }


def _build_org_tree(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for r in rows:
        item = dict(r)
        for ts_key in ("created_at", "updated_at"):
            if item.get(ts_key) is not None and hasattr(item[ts_key], "isoformat"):
                item[ts_key] = item[ts_key].isoformat()
        item["children"] = []
        by_id[item["id"]] = item

    roots: list[dict[str, Any]] = []
    for item in by_id.values():
        pid = item.get("parent_id")
        if pid and pid in by_id:
            by_id[pid]["children"].append(item)
        else:
            roots.append(item)

    def _sort_children(nodes: list[dict[str, Any]]) -> None:
        nodes.sort(key=lambda n: (int(n.get("sort_order") or 100), str(n.get("code") or "")))
        for n in nodes:
            _sort_children(n["children"])

    _sort_children(roots)
    return roots


async def _fetch_org_tree_payload(db: AsyncSession, tenant: TenantContext) -> dict[str, Any]:
    rows = (
        await db.execute(
            text(
                """
                SELECT u.id::text, u.parent_id::text, u.unit_type, u.code, u.name_ar, u.name_en,
                       u.campus_id::text, u.faculty_id::text, u.manager_user_id::text,
                       usr.full_name_ar AS manager_name_ar, usr.full_name_en AS manager_name_en,
                       u.cost_center_code, u.phone, u.email, u.location_text,
                       u.is_active, u.sort_order, u.metadata_json, u.created_at, u.updated_at
                FROM org_units u
                LEFT JOIN users usr ON usr.id = u.manager_user_id
                ORDER BY u.sort_order ASC, u.code ASC
                """
            )
        )
    ).mappings().all()
    flat = []
    for r in rows:
        d = dict(r)
        for ts_key in ("created_at", "updated_at"):
            if d.get(ts_key) is not None and hasattr(d[ts_key], "isoformat"):
                d[ts_key] = d[ts_key].isoformat()
        flat.append(d)

    tree = _build_org_tree(flat)
    counts_by_type: dict[str, int] = {k: 0 for k in _VALID_UNIT_TYPES}
    for u in flat:
        ut = u["unit_type"]
        counts_by_type[ut] = counts_by_type.get(ut, 0) + 1

    return {
        "tenant_slug": tenant.slug,
        "institution_type": normalize_institution_type(tenant.institution_type),
        "sector_labels": get_sector_org_labels(tenant.institution_type),
        "total_units": len(flat),
        "counts_by_type": counts_by_type,
        "flat_units": flat,
        "tree": tree,
    }


async def _would_create_cycle(db: AsyncSession, unit_id: str, new_parent_id: str | None) -> bool:
    if not new_parent_id:
        return False
    if unit_id == new_parent_id:
        return True
    res = (
        await db.execute(
            text(
                """
                WITH RECURSIVE ancestors AS (
                    SELECT id::text AS id, parent_id::text AS parent_id
                    FROM org_units
                    WHERE id = CAST(:pid AS uuid)
                    UNION ALL
                    SELECT ou.id::text, ou.parent_id::text
                    FROM org_units ou
                    JOIN ancestors a ON ou.id = CAST(a.parent_id AS uuid)
                    WHERE a.parent_id IS NOT NULL
                )
                SELECT EXISTS(SELECT 1 FROM ancestors WHERE id = :uid)
                """
            ),
            {"pid": new_parent_id, "uid": unit_id},
        )
    ).scalar_one()
    return bool(res)


@tenant_settings_router.get("/org-tree")
async def get_enterprise_org_tree(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_read),
) -> dict[str, Any]:
    return await _fetch_org_tree_payload(db, tenant)


@tenant_settings_router.post("/org-tree/sync-defaults")
async def sync_enterprise_org_tree_defaults(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    """Idempotently builds/syncs sector-authentic Org Tree from Campuses, Faculties/Stages, and Cost Centers."""
    inst_type = normalize_institution_type(tenant.institution_type)
    branding = await _ensure_branding_row(db, tenant)
    created_count = 0

    hq_code = f"HQ-{tenant.slug.upper()[:16]}"
    hq_name_ar = branding.get("brand_name_ar") or (
        "رئاسة الجامعة" if inst_type == "COLLEGE_UNIVERSITY" else "الإدارة العامة"
    )
    hq_name_en = branding.get("brand_name_en") or (
        "University Presidency" if inst_type == "COLLEGE_UNIVERSITY" else "General Administration"
    )

    hq_id = (
        await db.execute(
            text("SELECT id::text FROM org_units WHERE unit_type = 'HEADQUARTERS' ORDER BY sort_order ASC LIMIT 1")
        )
    ).scalar_one_or_none()
    if not hq_id:
        hq_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO org_units (parent_id, unit_type, code, name_ar, name_en, sort_order)
                    VALUES (NULL, 'HEADQUARTERS', :code, :name_ar, :name_en, 10)
                    ON CONFLICT (code) DO UPDATE SET name_ar = EXCLUDED.name_ar, name_en = EXCLUDED.name_en
                    RETURNING id::text
                    """
                ),
                {"code": hq_code, "name_ar": hq_name_ar, "name_en": hq_name_en},
            )
        ).scalar_one()
        created_count += 1

    # 1. Campuses -> CAMPUS_BRANCH
    campuses = (
        await db.execute(
            text("SELECT id::text, code, name_ar, name_en, phone, address_ar FROM campuses ORDER BY created_at ASC")
        )
    ).mappings().all()
    campus_unit_by_cid: dict[str, str] = {}
    first_campus_unit_id: str | None = None
    for idx, c in enumerate(campuses):
        c_code = f"CMP-{re.sub(r'[^A-Za-z0-9_-]', '', (c['code'] or str(idx + 1)).upper())[:48]}"
        existing_c = (
            await db.execute(
                text(
                    "SELECT id::text FROM org_units WHERE campus_id = CAST(:cid AS uuid) AND unit_type = 'CAMPUS_BRANCH' LIMIT 1"
                ),
                {"cid": c["id"]},
            )
        ).scalar_one_or_none()
        if existing_c:
            cid_unit = existing_c
        else:
            cid_unit = (
                await db.execute(
                    text(
                        """
                        INSERT INTO org_units (
                            parent_id, unit_type, code, name_ar, name_en,
                            campus_id, phone, location_text, sort_order
                        )
                        VALUES (
                            CAST(:pid AS uuid), 'CAMPUS_BRANCH', :code, :name_ar, :name_en,
                            CAST(:cid AS uuid), :phone, :loc, :sort_order
                        )
                        ON CONFLICT (code) DO UPDATE SET name_ar = EXCLUDED.name_ar, name_en = EXCLUDED.name_en
                        RETURNING id::text
                        """
                    ),
                    {
                        "pid": hq_id,
                        "code": c_code,
                        "name_ar": c["name_ar"] or c["name_en"] or c_code,
                        "name_en": c["name_en"] or c["name_ar"] or c_code,
                        "cid": c["id"],
                        "phone": c["phone"],
                        "loc": c["address_ar"],
                        "sort_order": 20 + idx,
                    },
                )
            ).scalar_one()
            created_count += 1
        campus_unit_by_cid[c["id"]] = cid_unit
        if not first_campus_unit_id:
            first_campus_unit_id = cid_unit

    default_parent_for_academic = first_campus_unit_id or hq_id

    # 2. Sector-aware Academic Layer (Faculties for Universities vs Stages for Schools/KG/Institutes)
    if inst_type == "COLLEGE_UNIVERSITY":
        faculties = (
            await db.execute(
                text(
                    """
                    SELECT id::text, campus_id::text, code, name_ar, name_en
                    FROM university_faculties
                    WHERE is_active = TRUE
                    ORDER BY created_at ASC
                    """
                )
            )
        ).mappings().all()
        for idx, f in enumerate(faculties):
            f_code = f"FAC-{re.sub(r'[^A-Za-z0-9_-]', '', (f['code'] or str(idx + 1)).upper())[:48]}"
            parent_uid = campus_unit_by_cid.get(f["campus_id"] or "") or default_parent_for_academic
            exists = (
                await db.execute(
                    text("SELECT id::text FROM org_units WHERE faculty_id = CAST(:fid AS uuid) OR code = :code LIMIT 1"),
                    {"fid": f["id"], "code": f_code},
                )
            ).scalar_one_or_none()
            if not exists:
                await db.execute(
                    text(
                        """
                        INSERT INTO org_units (
                            parent_id, unit_type, code, name_ar, name_en,
                            campus_id, faculty_id, sort_order
                        )
                        VALUES (
                            CAST(:pid AS uuid), 'FACULTY_STAGE', :code, :name_ar, :name_en,
                            CAST(:cid AS uuid), CAST(:fid AS uuid), :sort_order
                        )
                        ON CONFLICT (code) DO NOTHING
                        """
                    ),
                    {
                        "pid": parent_uid,
                        "code": f_code,
                        "name_ar": f["name_ar"] or f["name_en"],
                        "name_en": f["name_en"] or f["name_ar"],
                        "cid": f["campus_id"],
                        "fid": f["id"],
                        "sort_order": 30 + idx,
                    },
                )
                created_count += 1
    else:
        stages = (
            await db.execute(
                text(
                    """
                    SELECT DISTINCT stage_code,
                           COALESCE(stage_name_ar, stage_code) AS stage_name_ar,
                           COALESCE(stage_name_en, stage_code) AS stage_name_en,
                           MIN(sequence_order) AS min_seq
                    FROM programs_or_grades
                    WHERE stage_code IS NOT NULL AND TRIM(stage_code) <> ''
                    GROUP BY stage_code, stage_name_ar, stage_name_en
                    ORDER BY min_seq ASC
                    """
                )
            )
        ).mappings().all()
        for idx, st in enumerate(stages):
            s_code = f"STG-{re.sub(r'[^A-Za-z0-9_-]', '', st['stage_code'].upper())[:48]}"
            exists = (
                await db.execute(text("SELECT 1 FROM org_units WHERE code = :code LIMIT 1"), {"code": s_code})
            ).scalar_one_or_none()
            if not exists:
                await db.execute(
                    text(
                        """
                        INSERT INTO org_units (
                            parent_id, unit_type, code, name_ar, name_en, sort_order
                        )
                        VALUES (
                            CAST(:pid AS uuid), 'FACULTY_STAGE', :code, :name_ar, :name_en, :sort_order
                        )
                        ON CONFLICT (code) DO NOTHING
                        """
                    ),
                    {
                        "pid": default_parent_for_academic,
                        "code": s_code,
                        "name_ar": st["stage_name_ar"],
                        "name_en": st["stage_name_en"],
                        "sort_order": 30 + idx,
                    },
                )
                created_count += 1

    # 3. Cost Centers -> COST_CENTER
    cost_centers = (
        await db.execute(
            text(
                """
                SELECT id::text, code, name_ar, name_en, campus_id::text
                FROM cost_centers
                WHERE is_active = TRUE
                ORDER BY code ASC
                """
            )
        )
    ).mappings().all()
    for idx, cc in enumerate(cost_centers):
        cc_code = f"CC-{re.sub(r'[^A-Za-z0-9_-]', '', (cc['code'] or str(idx + 1)).upper())[:48]}"
        parent_uid = campus_unit_by_cid.get(cc["campus_id"] or "") or hq_id
        exists = (
            await db.execute(text("SELECT 1 FROM org_units WHERE code = :code LIMIT 1"), {"code": cc_code})
        ).scalar_one_or_none()
        if not exists:
            await db.execute(
                text(
                    """
                    INSERT INTO org_units (
                        parent_id, unit_type, code, name_ar, name_en,
                        campus_id, cost_center_code, sort_order
                    )
                    VALUES (
                        CAST(:pid AS uuid), 'COST_CENTER', :code, :name_ar, :name_en,
                        CAST(:cid AS uuid), :cc_raw, :sort_order
                    )
                    ON CONFLICT (code) DO NOTHING
                    """
                ),
                {
                    "pid": parent_uid,
                    "code": cc_code,
                    "name_ar": cc["name_ar"] or cc["name_en"],
                    "name_en": cc["name_en"] or cc["name_ar"],
                    "cid": cc["campus_id"],
                    "cc_raw": cc["code"],
                    "sort_order": 80 + idx,
                },
            )
            created_count += 1

    await db.commit()
    payload = await _fetch_org_tree_payload(db, tenant)
    return {"status": "synced", "created_count": created_count, **payload}


@tenant_settings_router.post("/org-units", status_code=status.HTTP_201_CREATED)
async def create_org_unit(
    payload: OrgUnitCreateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    clean_code = payload.code.strip().upper()
    if not _UNIT_CODE_RE.match(clean_code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Org unit code must be 2–64 alphanumeric, dash, or underscore characters.",
        )

    if payload.parent_id:
        parent_exists = (
            await db.execute(
                text("SELECT 1 FROM org_units WHERE id = CAST(:pid AS uuid)"),
                {"pid": payload.parent_id},
            )
        ).scalar_one_or_none()
        if not parent_exists:
            raise HTTPException(status_code=404, detail="Parent org unit not found.")

    dup = (
        await db.execute(text("SELECT 1 FROM org_units WHERE code = :code"), {"code": clean_code})
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=409, detail=f"Org unit code '{clean_code}' already exists.")

    created = (
        await db.execute(
            text(
                """
                INSERT INTO org_units (
                    parent_id, unit_type, code, name_ar, name_en,
                    campus_id, faculty_id, manager_user_id,
                    cost_center_code, phone, email, location_text,
                    is_active, sort_order, metadata_json
                )
                VALUES (
                    CAST(:parent_id AS uuid), :unit_type, :code, :name_ar, :name_en,
                    CAST(:campus_id AS uuid), CAST(:faculty_id AS uuid), CAST(:manager_user_id AS uuid),
                    :cost_center_code, :phone, :email, :location_text,
                    :is_active, :sort_order, CAST(:metadata_json AS jsonb)
                )
                RETURNING id::text, parent_id::text, unit_type, code, name_ar, name_en,
                          campus_id::text, faculty_id::text, manager_user_id::text,
                          cost_center_code, phone, email, location_text,
                          is_active, sort_order, metadata_json, created_at, updated_at
                """
            ),
            {
                "parent_id": payload.parent_id,
                "unit_type": payload.unit_type,
                "code": clean_code,
                "name_ar": payload.name_ar.strip(),
                "name_en": payload.name_en.strip(),
                "campus_id": payload.campus_id,
                "faculty_id": payload.faculty_id,
                "manager_user_id": payload.manager_user_id,
                "cost_center_code": (payload.cost_center_code or "").strip() or None,
                "phone": (payload.phone or "").strip() or None,
                "email": (payload.email or "").strip() or None,
                "location_text": (payload.location_text or "").strip() or None,
                "is_active": bool(payload.is_active),
                "sort_order": int(payload.sort_order),
                "metadata_json": json.dumps(payload.metadata_json or {}),
            },
        )
    ).mappings().one()
    await db.commit()
    out = dict(created)
    for k in ("created_at", "updated_at"):
        if hasattr(out.get(k), "isoformat"):
            out[k] = out[k].isoformat()
    return {"status": "created", "unit": out}


@tenant_settings_router.patch("/org-units/{unit_id}")
async def update_org_unit(
    unit_id: str,
    payload: OrgUnitPatchRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text, parent_id::text FROM org_units WHERE id = CAST(:uid AS uuid)"),
            {"uid": unit_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Org unit not found.")

    if payload.parent_id is not None:
        parent_exists = (
            await db.execute(
                text("SELECT 1 FROM org_units WHERE id = CAST(:pid AS uuid)"),
                {"pid": payload.parent_id},
            )
        ).scalar_one_or_none()
        if not parent_exists:
            raise HTTPException(status_code=404, detail="Target parent org unit not found.")
        if await _would_create_cycle(db, unit_id, payload.parent_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Circular hierarchy detected: an org unit cannot be placed under itself or its descendant.",
            )

    updates: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"uid": unit_id}

    if payload.clear_parent:
        updates.append("parent_id = NULL")
    elif payload.parent_id is not None:
        updates.append("parent_id = CAST(:parent_id AS uuid)")
        params["parent_id"] = payload.parent_id

    if payload.code is not None:
        clean_code = payload.code.strip().upper()
        if not _UNIT_CODE_RE.match(clean_code):
            raise HTTPException(status_code=400, detail="Invalid org unit code format.")
        updates.append("code = :code")
        params["code"] = clean_code

    for field_name in (
        "unit_type",
        "name_ar",
        "name_en",
        "cost_center_code",
        "phone",
        "email",
        "location_text",
        "is_active",
        "sort_order",
    ):
        val = getattr(payload, field_name)
        if val is not None:
            updates.append(f"{field_name} = :{field_name}")
            params[field_name] = val.strip() if isinstance(val, str) else val

    for uuid_field in ("campus_id", "faculty_id", "manager_user_id"):
        val = getattr(payload, uuid_field)
        if val is not None:
            updates.append(f"{uuid_field} = CAST(:{uuid_field} AS uuid)")
            params[uuid_field] = val or None

    if payload.metadata_json is not None:
        updates.append("metadata_json = CAST(:metadata_json AS jsonb)")
        params["metadata_json"] = json.dumps(payload.metadata_json)

    updated = (
        await db.execute(
            text(
                f"""
                UPDATE org_units
                SET {", ".join(updates)}
                WHERE id = CAST(:uid AS uuid)
                RETURNING id::text, parent_id::text, unit_type, code, name_ar, name_en,
                          campus_id::text, faculty_id::text, manager_user_id::text,
                          cost_center_code, phone, email, location_text,
                          is_active, sort_order, metadata_json, created_at, updated_at
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    out = dict(updated)
    for k in ("created_at", "updated_at"):
        if hasattr(out.get(k), "isoformat"):
            out[k] = out[k].isoformat()
    return {"status": "updated", "unit": out}


@tenant_settings_router.delete("/org-units/{unit_id}")
async def delete_org_unit(
    unit_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    child_count = int(
        (
            await db.execute(
                text("SELECT COUNT(*) FROM org_units WHERE parent_id = CAST(:uid AS uuid)"),
                {"uid": unit_id},
            )
        ).scalar_one()
    )
    if child_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete an organizational unit that still has child units. Reassign or remove child units first.",
        )

    deleted = (
        await db.execute(
            text("DELETE FROM org_units WHERE id = CAST(:uid AS uuid) RETURNING id::text, code"),
            {"uid": unit_id},
        )
    ).mappings().first()
    if not deleted:
        raise HTTPException(status_code=404, detail="Org unit not found.")
    await db.commit()
    return {"status": "deleted", "id": deleted["id"], "code": deleted["code"]}


# ------------------------------------------------------------------
# 4. Database & Migration Telemetry
# ------------------------------------------------------------------
@tenant_settings_router.get("/database-status")
async def get_tenant_database_status(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_settings_read),
) -> dict[str, Any]:
    started = time.perf_counter()
    db_name = (await db.execute(text("SELECT current_database()"))).scalar_one()
    latency_ms = max(1, int(round((time.perf_counter() - started) * 1000)))

    schema_rev = (
        await db.execute(text("SELECT version_num FROM alembic_version_tenant LIMIT 1"))
    ).scalar_one_or_none()
    table_count = int(
        (
            await db.execute(
                text(
                    "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
                )
            )
        ).scalar_one()
    )
    db_size_bytes = int(
        (await db.execute(text("SELECT pg_database_size(current_database())"))).scalar_one()
    )

    async with ControlSessionLocal() as ctrl_db:
        t_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT db_provisioning_mode, db_host, db_port, db_name, db_ssl_mode,
                           db_pool_size, db_max_overflow, db_statement_cache_size,
                           db_last_probe_latency_ms, db_last_probe_at, schema_version
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    LIMIT 1
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()
        backup_cfg = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT s3_enabled, sse_algorithm, retention_days,
                           last_sync_at, last_sync_status, last_verify_at, last_verify_status
                    FROM platform_backup_settings
                    WHERE singleton_key = 'default'
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()

    # Check latest encrypted backup file on disk for this tenant if any
    latest_backup_file: dict[str, Any] | None = None
    tenant_backup_dir = BACKUP_DIR / tenant.slug
    if tenant_backup_dir.is_dir():
        candidates = sorted(
            [p for p in tenant_backup_dir.iterdir() if p.is_file()],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            st = candidates[0].stat()
            latest_backup_file = {
                "file_name": candidates[0].name,
                "size_bytes": st.st_size,
                "created_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                "encrypted": True,
            }

    edge_entitlement = await evaluate_campus_edge_entitlement(tenant.tenant_id)
    user_roles = {r.upper() for r in (user.roles or [])}
    latest_issuance: dict[str, Any] | None = None
    try:
        async with ControlSessionLocal() as ctrl_db:
            iss_row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT kit_jti, action, plan_code, issued_by_email,
                               issued_at, expires_at
                        FROM edge_kit_issuance_logs
                        WHERE tenant_id = CAST(:tid AS uuid)
                        ORDER BY created_at DESC
                        LIMIT 1
                        """
                    ),
                    {"tid": tenant.tenant_id},
                )
            ).mappings().first()
            if iss_row:
                latest_issuance = {
                    "kit_jti": iss_row["kit_jti"],
                    "action": iss_row["action"],
                    "plan_code": iss_row["plan_code"],
                    "issued_by_email": iss_row["issued_by_email"],
                    "issued_at": iss_row["issued_at"].isoformat() if hasattr(iss_row["issued_at"], "isoformat") else str(iss_row["issued_at"]),
                    "expires_at": iss_row["expires_at"].isoformat() if hasattr(iss_row["expires_at"], "isoformat") else str(iss_row["expires_at"]),
                }
    except Exception:
        latest_issuance = None

    return {
        "tenant_slug": tenant.slug,
        "isolated_database_name": db_name,
        "db_provisioning_mode": (t_row["db_provisioning_mode"] if t_row else "MANAGED_CLUSTER"),
        "db_ssl_mode": (t_row["db_ssl_mode"] if t_row else tenant.db_ssl_mode),
        "db_host_masked": (t_row["db_host"] if t_row and t_row["db_provisioning_mode"] == "EXTERNAL_DEDICATED" else "managed-pgbouncer-cluster"),
        "pgbouncer_statement_cache_size": 0,
        "schema_revision": schema_rev or (t_row["schema_version"] if t_row else LATEST_TENANT_SCHEMA_VERSION),
        "latest_schema_head": LATEST_TENANT_SCHEMA_VERSION,
        "is_up_to_date": (schema_rev == LATEST_TENANT_SCHEMA_VERSION),
        "table_count": table_count,
        "db_size_mb": round(db_size_bytes / (1024 * 1024), 2),
        "latency_ms": latency_ms,
        "external_db_active": bool(t_row and t_row["db_provisioning_mode"] == "EXTERNAL_DEDICATED"),
        "edge_kit_entitlement": {
            **edge_entitlement,
            "can_provision_role": bool(user_roles & _EDGE_KIT_ADMIN_ROLES),
            "lease_duration_days": 14,
            "latest_issuance": latest_issuance,
        },
        "backup_badge": {
            "enabled": True,
            "encryption": (f"{backup_cfg['sse_algorithm']} / Fernet" if backup_cfg and backup_cfg.get("sse_algorithm") else "AES-256-GCM / Fernet"),
            "storage_provider": ("S3_R2_OFFSITE" if backup_cfg and backup_cfg.get("s3_enabled") else "LOCAL_ENCRYPTED"),
            "retention_days": int(backup_cfg["retention_days"]) if backup_cfg and backup_cfg["retention_days"] else 30,
            "last_run_status": (
                (backup_cfg.get("last_verify_status") or backup_cfg.get("last_sync_status") or "READY")
                if backup_cfg
                else "READY"
            ),
            "last_run_at": (
                (backup_cfg.get("last_verify_at") or backup_cfg.get("last_sync_at")).isoformat()
                if backup_cfg and (backup_cfg.get("last_verify_at") or backup_cfg.get("last_sync_at"))
                else None
            ),
            "latest_snapshot": latest_backup_file,
        },
    }


# ------------------------------------------------------------------
# 5. Scoped Tenant API Keys (Isolated Tenant DB, SHA-256 Hashed)
# ------------------------------------------------------------------
@tenant_settings_router.get("/api-keys")
async def list_tenant_api_keys(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_read),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            text(
                """
                SELECT k.id::text, k.name, k.key_prefix, k.scopes,
                       k.expires_at, k.last_used_at, k.last_used_ip,
                       k.is_active, k.created_at, k.revoked_at,
                       u.full_name_ar AS created_by_ar, u.full_name_en AS created_by_en
                FROM tenant_api_keys k
                LEFT JOIN users u ON u.id = k.created_by_user_id
                ORDER BY k.is_active DESC, k.created_at DESC
                """
            )
        )
    ).mappings().all()

    items = []
    for r in rows:
        d = dict(r)
        for ts_key in ("expires_at", "last_used_at", "created_at", "revoked_at"):
            if d.get(ts_key) is not None and hasattr(d[ts_key], "isoformat"):
                d[ts_key] = d[ts_key].isoformat()
        items.append(d)

    return {
        "tenant_slug": tenant.slug,
        "available_scopes": _VALID_API_SCOPES,
        "items": items,
    }


@tenant_settings_router.post("/api-keys", status_code=status.HTTP_201_CREATED)
async def create_tenant_api_key(
    payload: ApiKeyCreateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    allowed_codes = {s["code"] for s in _VALID_API_SCOPES}
    cleaned_scopes = [s.strip() for s in payload.scopes if s.strip() in allowed_codes]
    if not cleaned_scopes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"At least one valid scope is required. Allowed: {sorted(allowed_codes)}",
        )

    plaintext_key = f"eduerp_live_{secrets.token_urlsafe(32)}"
    key_prefix = plaintext_key[:18]
    key_hash = hashlib.sha256(plaintext_key.encode("utf-8")).hexdigest()
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=int(payload.expires_in_days))
        if payload.expires_in_days
        else None
    )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO tenant_api_keys (
                    name, key_prefix, key_hash, scopes, expires_at, created_by_user_id
                )
                VALUES (
                    :name, :key_prefix, :key_hash, CAST(:scopes AS jsonb),
                    :expires_at, CAST(:uid AS uuid)
                )
                RETURNING id::text, name, key_prefix, scopes, expires_at,
                          last_used_at, last_used_ip, is_active, created_at, revoked_at
                """
            ),
            {
                "name": payload.name.strip(),
                "key_prefix": key_prefix,
                "key_hash": key_hash,
                "scopes": json.dumps(cleaned_scopes),
                "expires_at": expires_at,
                "uid": user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()

    item = dict(row)
    for ts_key in ("expires_at", "last_used_at", "created_at", "revoked_at"):
        if item.get(ts_key) is not None and hasattr(item[ts_key], "isoformat"):
            item[ts_key] = item[ts_key].isoformat()

    return {
        "status": "created",
        "plaintext_key": plaintext_key,
        "warning": "Store this secret securely now. It will never be displayed again.",
        "api_key": item,
    }


@tenant_settings_router.post("/api-keys/{key_id}/revoke")
@tenant_settings_router.delete("/api-keys/{key_id}")
async def revoke_tenant_api_key(
    key_id: str,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_settings_write),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                UPDATE tenant_api_keys
                SET is_active = FALSE, revoked_at = COALESCE(revoked_at, NOW())
                WHERE id = CAST(:kid AS uuid)
                RETURNING id::text, name, key_prefix, is_active, revoked_at
                """
            ),
            {"kid": key_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Tenant API key not found.")
    await db.commit()
    out = dict(row)
    if out.get("revoked_at") is not None and hasattr(out["revoked_at"], "isoformat"):
        out["revoked_at"] = out["revoked_at"].isoformat()
    return {"status": "revoked", "api_key": out}


# ------------------------------------------------------------------
# 6. Paid-Subscription Gated Campus Edge Kit Provisioning (Phase P9.1)
# ------------------------------------------------------------------
@tenant_settings_router.get("/edge-node/entitlement")
async def get_campus_edge_entitlement(
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_edge_kit_admin),
) -> dict[str, Any]:
    """Returns live Campus Edge entitlement status for SCHOOL_ADMIN / SUPER_ADMIN."""
    ent = await evaluate_campus_edge_entitlement(tenant.tenant_id)
    return {
        **ent,
        "lease_duration_days": 14,
        "actor_email": user.email or user.username,
    }


@tenant_settings_router.post("/edge-node/provision-kit")
async def provision_licensed_campus_edge_kit(
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_edge_kit_admin),
) -> Response:
    """Provisions a watermarked Campus Edge Server Kit (.zip) with a signed 14-day Offline License Lease.

    Strictly gated to `SCHOOL_ADMIN` / `SUPER_ADMIN` of an ACTIVE paid Enterprise tenant
    (or a tenant explicitly granted `edge_kit_entitled = TRUE` by Platform Super-Admin).
    """
    ent = await enforce_campus_edge_entitlement(tenant.tenant_id)
    issuer_email = (user.email or user.username or "admin@institution").strip()

    lease = mint_edge_license_lease_jwt(
        tenant_id=tenant.tenant_id,
        tenant_slug=tenant.slug,
        plan_code=str(ent.get("plan_code") or "ENTERPRISE"),
        subscription_status="ACTIVE",
        issued_by_email=issuer_email,
        lease_days=14,
    )

    zip_bytes, sha256_hex, _files = build_campus_edge_kit_zip(license_watermark=lease)

    await record_edge_kit_issuance(
        tenant_id=tenant.tenant_id,
        tenant_slug=tenant.slug,
        kit_jti=lease["kit_jti"],
        action="PROVISION",
        plan_code=lease["plan_code"],
        subscription_status=lease["subscription_status"],
        issued_by_user_id=user.user_id,
        issued_by_email=issuer_email,
        kit_sha256=sha256_hex,
        issued_at=lease["issued_at"],
        expires_at=lease["expires_at"],
    )

    safe_slug = re.sub(r"[^a-z0-9-]+", "-", tenant.slug.lower()).strip("-") or "campus"
    download_filename = f"campus-edge-kit-{safe_slug}.zip"

    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{download_filename}"',
            "Content-Length": str(len(zip_bytes)),
            "X-Checksum-SHA256": sha256_hex,
            "X-Edge-Kit-JTI": lease["kit_jti"],
            "X-Edge-Lease-Expires-At": lease["expires_at"],
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store, private",
        },
    )
