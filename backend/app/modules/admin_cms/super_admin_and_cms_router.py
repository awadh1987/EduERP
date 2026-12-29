"""Platform Super Admin Control Plane Router & Standalone Per-School CMS / Media Router."""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import logging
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
    is_user_token_invalidated_by_password_change,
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
    PUBLIC_DIRECTORY_CACHE_KEY,
    ControlSessionLocal,
    TenantContext,
    build_tenant_db_uri,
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

logger = logging.getLogger("eduerp.super_admin")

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
            if user_id and await is_user_token_invalidated_by_password_change(
                "platform", user_id, int(claims.get("iat") or 0)
            ):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Platform admin session was invalidated by a password change.",
                )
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

public_directory_router = APIRouter(
    tags=["Platform Public Institutions Directory"],
)


def _try_parse_uuid(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return str(uuid.UUID(str(raw).strip()))
    except (ValueError, TypeError, AttributeError):
        return None


def _sync_branding_config_names(
    branding_cfg: dict[str, Any] | None,
    *,
    name_ar: str | None = None,
    name_en: str | None = None,
) -> dict[str, Any]:
    cfg = dict(branding_cfg or {})
    if name_ar is not None:
        clean_ar = name_ar.strip()
        cfg["brand_name_ar"] = clean_ar
        if "school_name_ar" in cfg:
            cfg["school_name_ar"] = clean_ar
        if "institution_name_ar" in cfg:
            cfg["institution_name_ar"] = clean_ar
    if name_en is not None:
        clean_en = name_en.strip()
        cfg["brand_name_en"] = clean_en
        if "school_name_en" in cfg:
            cfg["school_name_en"] = clean_en
        if "institution_name_en" in cfg:
            cfg["institution_name_en"] = clean_en
    return cfg


def _compute_next_main_campus_name(
    current_value: str | None,
    prev_tenant_name: str | None,
    new_tenant_name: str | None,
    *,
    default_suffix: str,
    generic_defaults: tuple[str, ...],
) -> str | None:
    if not new_tenant_name or not new_tenant_name.strip():
        return current_value
    clean_new = new_tenant_name.strip()
    cur = (current_value or "").strip()
    prev = (prev_tenant_name or "").strip()
    cur_lower = cur.lower()
    suffix_lower = default_suffix.lower()

    if not cur:
        return f"{clean_new} - {default_suffix}"
    if cur_lower in {g.lower() for g in generic_defaults}:
        return f"{clean_new} - {default_suffix}"
    if cur_lower.endswith(f"- {suffix_lower}") or cur_lower.endswith(f"– {suffix_lower}"):
        return f"{clean_new} - {default_suffix}"
    if prev and cur == prev:
        return f"{clean_new} - {default_suffix}"
    if prev and cur.startswith(prev):
        tail = cur[len(prev):]
        return f"{clean_new}{tail}"
    return current_value


def _compute_next_hero_title(
    current_title: str | None,
    prev_names: list[str],
    new_name: str | None,
    welcome_prefix: str,
) -> str | None:
    if not new_name or not new_name.strip() or not current_title:
        return current_title
    cur = current_title.strip()
    clean_new = new_name.strip()
    candidates = [p.strip() for p in prev_names if p and p.strip()]
    for prev in candidates:
        if cur == prev:
            return clean_new
        if cur == f"{welcome_prefix}{prev}":
            return f"{welcome_prefix}{clean_new}"
    return current_title


async def _propagate_tenant_identity_to_isolated_db(
    *,
    tenant_row: dict[str, Any],
    prev_name_ar: str | None,
    prev_name_en: str | None,
    prev_brand_ar: str | None,
    prev_brand_en: str | None,
    new_name_ar: str | None,
    new_name_en: str | None,
    new_institution_type: str | None,
    new_institution_sector: str | None,
    branding_config: dict[str, Any],
    workspace_policy_json: dict[str, Any] | None = None,
    enabled_modules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Propagates Control-Plane tenant name & sector changes into the tenant's isolated PostgreSQL DB.

    Never touches append-only `audit_logs`.
    """
    updated_tables: list[str] = []
    try:
        plain_pwd = decrypt_secret(tenant_row["db_password_encrypted"])
        tenant_db_uri = build_tenant_db_uri(
            tenant_row["db_user"], plain_pwd, tenant_row["db_host"], tenant_row["db_port"], tenant_row["db_name"]
        )
        tctx = TenantContext(
            tenant_id=tenant_row["id"],
            slug=tenant_row["slug"],
            custom_domain=tenant_row["custom_domain"],
            name_en=new_name_en or tenant_row.get("name_en"),
            name_ar=new_name_ar or tenant_row.get("name_ar"),
            institution_type=new_institution_type or tenant_row["institution_type"],
            institution_sector=new_institution_sector or tenant_row["institution_sector"],
            status=tenant_row["status"],
            db_uri=tenant_db_uri,
            db_ssl_mode=tenant_row.get("db_ssl_mode") or "prefer",
            default_locale=tenant_row.get("default_locale") or "ar",
            currency_code=tenant_row.get("currency_code") or "USD",
            enabled_modules=enabled_modules if enabled_modules is not None else (tenant_row.get("enabled_modules") or {}),
            branding_config=branding_config or {},
            hide_platform_branding=bool(tenant_row.get("hide_platform_branding")),
            workspace_policy_json=workspace_policy_json
            if workspace_policy_json is not None
            else (tenant_row.get("workspace_policy_json") or {}),
        )
        maker = get_tenant_sessionmaker(tctx)
        async with maker() as tdb:
            # 1. school_branding_settings (campus_id IS NULL)
            if new_name_ar is not None or new_name_en is not None:
                has_brand = (
                    await tdb.execute(
                        text("SELECT to_regclass('public.school_branding_settings') IS NOT NULL")
                    )
                ).scalar_one()
                if has_brand:
                    res = await tdb.execute(
                        text(
                            """
                            UPDATE school_branding_settings
                            SET brand_name_ar = COALESCE(:name_ar, brand_name_ar),
                                brand_name_en = COALESCE(:name_en, brand_name_en),
                                updated_at = NOW()
                            WHERE campus_id IS NULL
                            """
                        ),
                        {"name_ar": new_name_ar, "name_en": new_name_en},
                    )
                    if (res.rowcount or 0) > 0:
                        updated_tables.append("school_branding_settings")

            # 2. Primary MAIN campus row in campuses
            old_main_campus_id: str | None = None
            old_main_campus_ar: str | None = None
            old_main_campus_en: str | None = None
            new_main_campus_ar: str | None = None
            new_main_campus_en: str | None = None
            if new_name_ar is not None or new_name_en is not None:
                has_campuses = (
                    await tdb.execute(text("SELECT to_regclass('public.campuses') IS NOT NULL"))
                ).scalar_one()
                if has_campuses:
                    main_row = (
                        await tdb.execute(
                            text(
                                """
                                SELECT id::text AS id, name_ar, name_en
                                FROM campuses
                                WHERE UPPER(code) = 'MAIN'
                                LIMIT 1
                                """
                            )
                        )
                    ).mappings().first()
                    if main_row:
                        old_main_campus_id = main_row["id"]
                        old_main_campus_ar = main_row["name_ar"]
                        old_main_campus_en = main_row["name_en"]
                        next_ar = _compute_next_main_campus_name(
                            old_main_campus_ar,
                            prev_name_ar or prev_brand_ar,
                            new_name_ar,
                            default_suffix="الفرع الرئيسي",
                            generic_defaults=("الفرع الرئيسي", "المقر الرئيسي", tenant_row["slug"]),
                        )
                        next_en = _compute_next_main_campus_name(
                            old_main_campus_en,
                            prev_name_en or prev_brand_en,
                            new_name_en,
                            default_suffix="Main Campus",
                            generic_defaults=("Main Campus", "Main Branch", tenant_row["slug"]),
                        )
                        if next_ar != old_main_campus_ar or next_en != old_main_campus_en:
                            await tdb.execute(
                                text(
                                    """
                                    UPDATE campuses
                                    SET name_ar = :nar,
                                        name_en = :nen,
                                        updated_at = NOW()
                                    WHERE id = CAST(:cid AS uuid)
                                    """
                                ),
                                {"nar": next_ar, "nen": next_en, "cid": old_main_campus_id},
                            )
                            new_main_campus_ar = next_ar
                            new_main_campus_en = next_en
                            updated_tables.append("campuses")

            # 3. Root org_units top-level institution node (+ linked MAIN campus org_unit if matching)
            if new_name_ar is not None or new_name_en is not None:
                has_org_units = (
                    await tdb.execute(text("SELECT to_regclass('public.org_units') IS NOT NULL"))
                ).scalar_one()
                if has_org_units:
                    prev_ar_set = {
                        v.strip()
                        for v in (prev_name_ar, prev_brand_ar)
                        if v and v.strip()
                    }
                    prev_en_set = {
                        v.strip()
                        for v in (prev_name_en, prev_brand_en)
                        if v and v.strip()
                    }
                    root_rows = (
                        await tdb.execute(
                            text(
                                """
                                SELECT id::text AS id, name_ar, name_en
                                FROM org_units
                                WHERE parent_id IS NULL
                                """
                            )
                        )
                    ).mappings().all()
                    org_updated = False
                    for r in root_rows:
                        cur_ar = (r["name_ar"] or "").strip()
                        cur_en = (r["name_en"] or "").strip()
                        upd_ar = new_name_ar if (new_name_ar and cur_ar in prev_ar_set) else r["name_ar"]
                        upd_en = new_name_en if (new_name_en and cur_en in prev_en_set) else r["name_en"]
                        if upd_ar != r["name_ar"] or upd_en != r["name_en"]:
                            await tdb.execute(
                                text(
                                    """
                                    UPDATE org_units
                                    SET name_ar = :nar, name_en = :nen, updated_at = NOW()
                                    WHERE id = CAST(:oid AS uuid)
                                    """
                                ),
                                {"nar": upd_ar, "nen": upd_en, "oid": r["id"]},
                            )
                            org_updated = True
                    if old_main_campus_id and (new_main_campus_ar or new_main_campus_en):
                        cmp_rows = (
                            await tdb.execute(
                                text(
                                    """
                                    SELECT id::text AS id, name_ar, name_en
                                    FROM org_units
                                    WHERE unit_type = 'CAMPUS_BRANCH'
                                      AND (campus_id = CAST(:cid AS uuid) OR UPPER(code) = 'CMP-MAIN')
                                    """
                                ),
                                {"cid": old_main_campus_id},
                            )
                        ).mappings().all()
                        for r in cmp_rows:
                            upd_ar = (
                                new_main_campus_ar
                                if (new_main_campus_ar and (r["name_ar"] or "").strip() == (old_main_campus_ar or "").strip())
                                else r["name_ar"]
                            )
                            upd_en = (
                                new_main_campus_en
                                if (new_main_campus_en and (r["name_en"] or "").strip() == (old_main_campus_en or "").strip())
                                else r["name_en"]
                            )
                            if upd_ar != r["name_ar"] or upd_en != r["name_en"]:
                                await tdb.execute(
                                    text(
                                        """
                                        UPDATE org_units
                                        SET name_ar = :nar, name_en = :nen, updated_at = NOW()
                                        WHERE id = CAST(:oid AS uuid)
                                        """
                                    ),
                                    {"nar": upd_ar, "nen": upd_en, "oid": r["id"]},
                                )
                                org_updated = True
                    if org_updated:
                        updated_tables.append("org_units")

            # 4. school_landing_pages hero_title if still carrying previous default institution name
            if new_name_ar is not None or new_name_en is not None:
                has_landing = (
                    await tdb.execute(
                        text("SELECT to_regclass('public.school_landing_pages') IS NOT NULL")
                    )
                ).scalar_one()
                if has_landing:
                    lp = (
                        await tdb.execute(
                            text(
                                """
                                SELECT id::text AS id, hero_title_ar, hero_title_en
                                FROM school_landing_pages
                                WHERE campus_id IS NULL
                                LIMIT 1
                                """
                            )
                        )
                    ).mappings().first()
                    if lp:
                        slug_val = str(tenant_row["slug"])
                        next_hero_ar = _compute_next_hero_title(
                            lp["hero_title_ar"],
                            [p for p in (prev_name_ar, prev_brand_ar, slug_val) if p],
                            new_name_ar,
                            "مرحباً بكم في ",
                        )
                        next_hero_en = _compute_next_hero_title(
                            lp["hero_title_en"],
                            [p for p in (prev_name_en, prev_brand_en, slug_val.replace("-", " ").title()) if p],
                            new_name_en,
                            "Welcome to ",
                        )
                        if next_hero_ar != lp["hero_title_ar"] or next_hero_en != lp["hero_title_en"]:
                            await tdb.execute(
                                text(
                                    """
                                    UPDATE school_landing_pages
                                    SET hero_title_ar = :har,
                                        hero_title_en = :hen,
                                        updated_at = NOW()
                                    WHERE id = CAST(:lid AS uuid)
                                    """
                                ),
                                {"har": next_hero_ar, "hen": next_hero_en, "lid": lp["id"]},
                            )
                            updated_tables.append("school_landing_pages")

            # 5. institution_workspace_settings if institution_type or institution_sector changed
            if new_institution_type is not None or new_institution_sector is not None:
                has_ws = (
                    await tdb.execute(
                        text("SELECT to_regclass('public.institution_workspace_settings') IS NOT NULL")
                    )
                ).scalar_one()
                if has_ws:
                    res = await tdb.execute(
                        text(
                            """
                            UPDATE institution_workspace_settings
                            SET institution_type = COALESCE(:inst, institution_type),
                                sector_type = COALESCE(:sec, sector_type),
                                updated_at = NOW()
                            """
                        ),
                        {"inst": new_institution_type, "sec": new_institution_sector},
                    )
                    if (res.rowcount or 0) > 0:
                        updated_tables.append("institution_workspace_settings")

            await tdb.commit()
        return {"synced": True, "updated_tables": updated_tables}
    except Exception as exc:
        logger.warning(
            "Tenant DB identity sync skipped/failed for slug=%s: %s",
            tenant_row.get("slug"),
            exc,
        )
        return {"synced": False, "updated_tables": updated_tables, "reason": str(exc)}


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
    institution_sector: str = Field(
        default="PRIVATE",
        pattern="^(PRIVATE|PUBLIC|NON_PROFIT|PUBLIC_GOVERNMENT|CHARITY_WAQF|INTERNATIONAL)$",
    )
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
                           COALESCE(branding_config, '{{}}'::jsonb) AS branding_config,
                           favicon_url, stamp_image_url,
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
        bcfg = dict(item.get("branding_config") or {})
        raw_logo = bcfg.get("logo_light_url") or bcfg.get("logo_url")
        has_custom_logo = bool(
            raw_logo
            and not str(raw_logo).endswith(("/default-school-logo.svg", "/logo-light.svg"))
            and str(raw_logo) != "/brand/eduerp-logo.png"
        )
        eff_logo = str(raw_logo) if has_custom_logo else "/brand/eduerp-logo.png"
        item["logo_light_url"] = eff_logo
        item["effective_logo_url"] = eff_logo
        item["has_custom_logo"] = has_custom_logo
        item["primary_color"] = bcfg.get("primary_color") or "#1E3A8A"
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

    canonical_inst_type = normalize_institution_type(payload.institution_type)
    canonical_sector = normalize_sector_type(payload.institution_sector)
    policy = get_sector_institution_policy(canonical_inst_type, canonical_sector)
    enabled_modules = merge_effective_enabled_modules(
        canonical_inst_type,
        canonical_sector,
    )
    workspace_policy_json = {
        **policy.to_dict(),
        "enabled_modules": enabled_modules,
    }
    initial_branding_config = {
        "brand_name_en": payload.name_en.strip(),
        "brand_name_ar": payload.name_ar.strip(),
        "hide_platform_branding": payload.hide_platform_branding,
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
                        workspace_policy_json, branding_config, default_locale, currency_code,
                        hide_platform_branding, storage_quota_mb, schema_version
                    )
                    VALUES (
                        :slug, :custom_domain, :name_en, :name_ar,
                        :institution_type, :institution_sector, :deployment_mode,
                        :db_provisioning_mode, :db_host, :db_port, :db_name, :db_user,
                        :db_password_encrypted, :db_ssl_mode, 'ACTIVE', CAST(:enabled_modules AS jsonb),
                        CAST(:workspace_policy_json AS jsonb), CAST(:branding_config AS jsonb),
                        :default_locale, :currency_code,
                        :hide_platform_branding, :storage_quota_mb, '0045_yemen_ministry_integration_and_accreditation'
                    )
                    RETURNING id::text AS tenant_id, slug, custom_domain, db_host, db_name, status
                    """
                ),
                {
                    "slug": slug,
                    "custom_domain": custom_domain,
                    "name_en": payload.name_en.strip(),
                    "name_ar": payload.name_ar.strip(),
                    "institution_type": canonical_inst_type,
                    "institution_sector": canonical_sector,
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
                    "branding_config": json.dumps(initial_branding_config),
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

    await invalidate_tenant_cache(slug=slug, custom_domain=custom_domain, tenant_id=row["tenant_id"])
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
    # SCH-HIGH-002: Enforce magic-byte validation & strict SVG XSS sanitization before writing to disk.
    try:
        from app.modules.branding.asset_security import _verify_binary_magic_bytes, sanitize_svg_bytes

        if ext == ".svg":
            raw_bytes = sanitize_svg_bytes(raw_bytes)
        elif ext in {".png", ".jpg", ".jpeg", ".webp", ".ico"}:
            _verify_binary_magic_bytes(raw_bytes, ".jpg" if ext == ".jpeg" else ext)
        elif ext == ".pdf" and not raw_bytes.startswith(b"%PDF-"):
            raise ValueError("File bytes do not match PDF signature.")
        elif ext in {".docx", ".xlsx"} and not raw_bytes.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            raise ValueError("File bytes do not match OOXML ZIP signature.")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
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
    institution_sector: str | None = Field(
        default=None,
        pattern="^(PRIVATE|PUBLIC|NON_PROFIT|PUBLIC_GOVERNMENT|CHARITY_WAQF|INTERNATIONAL)$",
    )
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
    institution_sector: str | None = Field(
        default=None,
        pattern="^(PRIVATE|PUBLIC|NON_PROFIT|PUBLIC_GOVERNMENT|CHARITY_WAQF|INTERNATIONAL)$",
    )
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
        tenant_db_uri = build_tenant_db_uri(
            current["db_user"], plain_pwd, current["db_host"], current["db_port"], current["db_name"]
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
@super_admin_router.patch("/super-admin/tenants/{slug}")
async def update_tenant_metadata_v1(
    slug: str,
    payload: TenantPatchRequest,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No tenant fields supplied.")

    parsed_uuid = _try_parse_uuid(slug)
    slug_clean = slug.strip().lower()

    async with ControlSessionLocal() as ctrl_db:
        if parsed_uuid:
            current = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, slug, custom_domain, name_en, name_ar,
                               institution_type, institution_sector, status,
                               db_host, db_port, db_name, db_user, db_password_encrypted,
                               COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                               default_locale, currency_code, enabled_modules,
                               COALESCE(workspace_policy_json, '{}'::jsonb) AS workspace_policy_json,
                               COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                               COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                        FROM tenants
                        WHERE id = CAST(:ref_id AS uuid) OR LOWER(slug) = :slug
                        FOR UPDATE
                        """
                    ),
                    {"ref_id": parsed_uuid, "slug": slug_clean},
                )
            ).mappings().first()
        else:
            current = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, slug, custom_domain, name_en, name_ar,
                               institution_type, institution_sector, status,
                               db_host, db_port, db_name, db_user, db_password_encrypted,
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
                    {"slug": slug_clean},
                )
            ).mappings().first()

        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        current_dict = dict(current)
        prev_name_ar = current_dict.get("name_ar")
        prev_name_en = current_dict.get("name_en")
        prev_branding_cfg = dict(current_dict.get("branding_config") or {})
        prev_brand_ar = prev_branding_cfg.get("brand_name_ar")
        prev_brand_en = prev_branding_cfg.get("brand_name_en")
        prev_custom_domain = current_dict.get("custom_domain")

        sets: list[str] = []
        params: dict[str, Any] = {"tid": current_dict["id"]}
        normalized_name_ar: str | None = None
        normalized_name_en: str | None = None
        normalized_inst_type: str | None = None
        normalized_sector: str | None = None

        for k, v in data.items():
            if k == "currency_code":
                v = str(v).upper()
            elif k == "custom_domain":
                v = str(v).strip().lower() or None
            elif k == "name_ar":
                v = str(v).strip()
                normalized_name_ar = v
            elif k == "name_en":
                v = str(v).strip()
                normalized_name_en = v
            elif k == "institution_type":
                v = normalize_institution_type(str(v))
                normalized_inst_type = v
            elif k == "institution_sector":
                v = normalize_sector_type(str(v))
                normalized_sector = v

            if k in ("workspace_policy_json", "enabled_modules"):
                sets.append(f"{k} = CAST(:{k} AS jsonb)")
                params[k] = json.dumps(v)
            else:
                sets.append(f"{k} = :{k}")
                params[k] = v

        # Keep branding_config JSONB synchronized whenever name_ar / name_en / hide_platform_branding change
        updated_branding_cfg = _sync_branding_config_names(
            prev_branding_cfg,
            name_ar=normalized_name_ar,
            name_en=normalized_name_en,
        )
        if "hide_platform_branding" in data:
            updated_branding_cfg["hide_platform_branding"] = bool(data["hide_platform_branding"])
        if updated_branding_cfg != prev_branding_cfg:
            sets.append("branding_config = CAST(:branding_config AS jsonb)")
            params["branding_config"] = json.dumps(updated_branding_cfg, ensure_ascii=False)

        # Keep workspace_policy_json institution_type / sector_type aligned when updated directly
        updated_workspace_policy = dict(current_dict.get("workspace_policy_json") or {})
        if (normalized_inst_type or normalized_sector) and "workspace_policy_json" not in data:
            eff_inst = normalized_inst_type or current_dict["institution_type"]
            eff_sec = normalized_sector or current_dict["institution_sector"]
            canonical_pol = get_sector_institution_policy(eff_inst, eff_sec)
            updated_workspace_policy["institution_type"] = canonical_pol.institution_type
            updated_workspace_policy["sector_type"] = canonical_pol.sector_type
            sets.append("workspace_policy_json = CAST(:synced_workspace_policy AS jsonb)")
            params["synced_workspace_policy"] = json.dumps(updated_workspace_policy)

        sets.append("updated_at = NOW()")
        row = (
            await ctrl_db.execute(
                text(
                    f"""
                    UPDATE tenants
                    SET {', '.join(sets)}
                    WHERE id = CAST(:tid AS uuid)
                    RETURNING id::text AS id, slug, custom_domain, name_en, name_ar,
                              institution_type, institution_sector, currency_code,
                              hide_platform_branding,
                              COALESCE(edge_kit_entitled, FALSE) AS edge_kit_entitled,
                              storage_quota_mb, status,
                              COALESCE(branding_config, '{{}}'::jsonb) AS branding_config
                    """
                ),
                params,
            )
        ).mappings().one()

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), 'TENANT_UPDATED', 'tenants', :tid,
                    CAST(:old_vals AS jsonb), CAST(:vals AS jsonb)
                )
                """
            ),
            {
                "actor": admin_label,
                "tid": row["id"],
                "old_vals": json.dumps(
                    {
                        "name_ar": prev_name_ar,
                        "name_en": prev_name_en,
                        "institution_type": current_dict.get("institution_type"),
                        "institution_sector": current_dict.get("institution_sector"),
                    }
                ),
                "vals": json.dumps(data),
            },
        )
        await ctrl_db.commit()

    tenant_sync: dict[str, Any] = {"synced": False, "updated_tables": []}
    if any(
        val is not None
        for val in (normalized_name_ar, normalized_name_en, normalized_inst_type, normalized_sector)
    ):
        tenant_sync = await _propagate_tenant_identity_to_isolated_db(
            tenant_row=current_dict,
            prev_name_ar=prev_name_ar,
            prev_name_en=prev_name_en,
            prev_brand_ar=prev_brand_ar,
            prev_brand_en=prev_brand_en,
            new_name_ar=normalized_name_ar,
            new_name_en=normalized_name_en,
            new_institution_type=normalized_inst_type,
            new_institution_sector=normalized_sector,
            branding_config=dict(row["branding_config"] or {}),
            workspace_policy_json=updated_workspace_policy,
        )

    await invalidate_tenant_cache(
        slug=row["slug"],
        custom_domain=row["custom_domain"],
        tenant_id=row["id"],
        extra_domains=[prev_custom_domain] if prev_custom_domain else None,
    )
    await invalidate_billing_entitlements_cache(
        row["id"], slug=row["slug"], custom_domain=row["custom_domain"]
    )
    result = dict(row)
    result["tenant_sync"] = tenant_sync
    return result


@super_admin_ops_router.post("/tenants/{slug}/branding/assets/{asset_type}")
@super_admin_router.post("/super-admin/tenants/{slug}/branding/assets/{asset_type}")
async def super_admin_upload_tenant_brand_asset(
    slug: str,
    asset_type: str,
    file: UploadFile = File(...),
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    """Super-Admin direct logo/favicon/stamp upload with two-way sync to control plane & tenant DB."""
    from app.modules.branding.asset_security import (
        MAX_BRANDING_ASSET_BYTES,
        TENANT_BRANDING_ASSET_COLUMNS,
        store_confined_media_asset,
    )

    norm_type = asset_type.strip().lower()
    column_name = TENANT_BRANDING_ASSET_COLUMNS.get(norm_type)
    if not column_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid asset_type. Allowed: {sorted(TENANT_BRANDING_ASSET_COLUMNS.keys())}",
        )

    parsed_uuid = _try_parse_uuid(slug)
    slug_clean = slug.strip().lower()
    async with ControlSessionLocal() as ctrl_db:
        if parsed_uuid:
            current = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, slug, custom_domain, name_en, name_ar,
                               institution_type, institution_sector, status,
                               db_host, db_port, db_name, db_user, db_password_encrypted,
                               COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                               default_locale, currency_code, enabled_modules,
                               COALESCE(workspace_policy_json, '{}'::jsonb) AS workspace_policy_json,
                               COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                               COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                        FROM tenants
                        WHERE id = CAST(:ref_id AS uuid) OR LOWER(slug) = :slug
                        LIMIT 1
                        """
                    ),
                    {"ref_id": parsed_uuid, "slug": slug_clean},
                )
            ).mappings().first()
        else:
            current = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, slug, custom_domain, name_en, name_ar,
                               institution_type, institution_sector, status,
                               db_host, db_port, db_name, db_user, db_password_encrypted,
                               COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                               default_locale, currency_code, enabled_modules,
                               COALESCE(workspace_policy_json, '{}'::jsonb) AS workspace_policy_json,
                               COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                               COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                        FROM tenants
                        WHERE LOWER(slug) = :slug
                        LIMIT 1
                        """
                    ),
                    {"slug": slug_clean},
                )
            ).mappings().first()

        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")
        tenant_row = dict(current)

    raw_bytes = await file.read()
    content_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if not content_type or content_type == "application/octet-stream":
        fname = (file.filename or "").lower()
        if fname.endswith(".png"):
            content_type = "image/png"
        elif fname.endswith((".jpg", ".jpeg")):
            content_type = "image/jpeg"
        elif fname.endswith(".webp"):
            content_type = "image/webp"
        elif fname.endswith(".svg"):
            content_type = "image/svg+xml"
        elif fname.endswith(".ico"):
            content_type = "image/x-icon"

    bcfg = dict(tenant_row.get("branding_config") or {})
    old_url = bcfg.get(column_name)
    active_media_root = Path(os.getenv("MEDIA_ROOT") or MEDIA_ROOT)
    asset_prefix = "logo-light" if norm_type == "logo" else norm_type

    try:
        public_url, saved_path, cleaned_old = store_confined_media_asset(
            media_root=active_media_root,
            scope_prefix=tenant_row["slug"],
            category="branding",
            asset_prefix=asset_prefix,
            raw_bytes=raw_bytes,
            content_type=content_type,
            old_url=old_url,
            allow_svg=True,
            allow_ico=True,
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

    # 1. Update Control Plane tenants.branding_config + top-level favicon/stamp columns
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
            {"key": column_name, "url": public_url, "tid": tenant_row["id"]},
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), 'TENANT_BRANDING_ASSET_UPLOADED', 'tenants', :tid,
                    CAST(:vals AS jsonb)
                )
                """
            ),
            {
                "actor": admin_label,
                "tid": tenant_row["id"],
                "vals": json.dumps({"asset_type": norm_type, "column": column_name, "url": public_url}),
            },
        )
        await ctrl_db.commit()

    # 2. Propagate immediately to isolated tenant DB (school_branding_settings + tenant_document_branding)
    tenant_db_synced = False
    doc_branding_only_cols = {"accountant_signature_url"}
    doc_branding_synced_cols = {"official_stamp_url", "principal_signature_url", "accountant_signature_url"}
    try:
        plain_pwd = decrypt_secret(tenant_row["db_password_encrypted"])
        tenant_db_uri = build_tenant_db_uri(
            tenant_row["db_user"], plain_pwd, tenant_row["db_host"], tenant_row["db_port"], tenant_row["db_name"]
        )
        tctx = TenantContext(
            tenant_id=tenant_row["id"],
            slug=tenant_row["slug"],
            custom_domain=tenant_row["custom_domain"],
            name_en=tenant_row.get("name_en"),
            name_ar=tenant_row.get("name_ar"),
            institution_type=tenant_row["institution_type"],
            institution_sector=tenant_row["institution_sector"],
            status=tenant_row["status"],
            db_uri=tenant_db_uri,
            db_ssl_mode=tenant_row.get("db_ssl_mode") or "prefer",
            default_locale=tenant_row.get("default_locale") or "ar",
            currency_code=tenant_row.get("currency_code") or "USD",
            enabled_modules=tenant_row.get("enabled_modules") or {},
            branding_config={**bcfg, column_name: public_url},
            hide_platform_branding=bool(tenant_row.get("hide_platform_branding")),
            workspace_policy_json=tenant_row.get("workspace_policy_json") or {},
        )
        maker = get_tenant_sessionmaker(tctx)
        async with maker() as tdb:
            if column_name not in doc_branding_only_cols:
                has_brand = (
                    await tdb.execute(text("SELECT to_regclass('public.school_branding_settings') IS NOT NULL"))
                ).scalar_one()
                if has_brand:
                    res = await tdb.execute(
                        text(
                            f"""
                            UPDATE school_branding_settings
                            SET {column_name} = :url, updated_at = NOW()
                            WHERE campus_id IS NULL
                            """
                        ),
                        {"url": public_url},
                    )
                    if (res.rowcount or 0) == 0:
                        await tdb.execute(
                            text(
                                f"""
                                INSERT INTO school_branding_settings (
                                    campus_id, brand_name_en, brand_name_ar, {column_name}
                                )
                                VALUES (NULL, :name_en, :name_ar, :url)
                                """
                            ),
                            {
                                "name_en": tenant_row.get("name_en") or tenant_row["slug"].title(),
                                "name_ar": tenant_row.get("name_ar") or tenant_row["slug"],
                                "url": public_url,
                            },
                        )
            if column_name in doc_branding_synced_cols:
                has_doc = (
                    await tdb.execute(text("SELECT to_regclass('public.tenant_document_branding') IS NOT NULL"))
                ).scalar_one()
                if has_doc:
                    doc_id = (
                        await tdb.execute(
                            text("SELECT id::text FROM tenant_document_branding WHERE campus_id IS NULL LIMIT 1")
                        )
                    ).scalar_one_or_none()
                    if doc_id:
                        await tdb.execute(
                            text(
                                f"UPDATE tenant_document_branding SET {column_name} = :url, updated_at = NOW() WHERE id = CAST(:id AS uuid)"
                            ),
                            {"url": public_url, "id": doc_id},
                        )
                    else:
                        await tdb.execute(
                            text(
                                f"INSERT INTO tenant_document_branding (campus_id, {column_name}) VALUES (NULL, :url)"
                            ),
                            {"url": public_url},
                        )
            await tdb.commit()
            tenant_db_synced = True
    except Exception:
        tenant_db_synced = False

    await invalidate_tenant_cache(
        slug=tenant_row["slug"],
        custom_domain=tenant_row["custom_domain"],
        tenant_id=tenant_row["id"],
    )
    return {
        "status": "uploaded",
        "tenant_slug": tenant_row["slug"],
        "asset_type": norm_type,
        "url": public_url,
        "public_url": public_url,
        "previous_file_cleaned": cleaned_old,
        "tenant_db_synced": tenant_db_synced,
    }


async def _load_public_institutions_directory(
    *,
    institution_type: str | None = None,
    institution_sector: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    is_unfiltered = not (institution_type or institution_sector or (q and q.strip()))
    if is_unfiltered:
        cached = await redis_client.get(PUBLIC_DIRECTORY_CACHE_KEY)
        if cached:
            try:
                return json.loads(cached)
            except Exception:
                pass

    base = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower().lstrip(".")
    if base == "erpdomain.com":
        base = "edu-ye.online"

    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, slug, custom_domain, name_en, name_ar,
                           institution_type, institution_sector, default_locale,
                           COALESCE(branding_config, '{}'::jsonb) AS branding_config
                    FROM tenants
                    WHERE status = 'ACTIVE'
                    ORDER BY created_at ASC
                    """
                )
            )
        ).mappings().all()

    all_items: list[dict[str, Any]] = []
    counts_by_type: dict[str, int] = {
        "COLLEGE_UNIVERSITY": 0,
        "K12_SCHOOL": 0,
        "TRAINING_INSTITUTE": 0,
        "KINDERGARTEN_NURSERY": 0,
        "MULTI_CAMPUS_GROUP": 0,
    }
    for r in rows:
        bcfg = dict(r["branding_config"] or {})
        canon_type = normalize_institution_type(r["institution_type"])
        canon_sector = normalize_sector_type(r["institution_sector"])
        counts_by_type[canon_type] = counts_by_type.get(canon_type, 0) + 1
        brand_ar = bcfg.get("brand_name_ar") or r["name_ar"] or r["slug"]
        brand_en = bcfg.get("brand_name_en") or r["name_en"] or r["slug"].replace("-", " ").title()
        host = r["custom_domain"] or f"{r['slug']}.{base}"
        logo = bcfg.get("logo_light_url")
        if logo and str(logo).endswith("/default-school-logo.svg"):
            logo = "/brand/eduerp-logo.png"
        all_items.append(
            {
                "id": r["id"],
                "slug": r["slug"],
                "custom_domain": r["custom_domain"],
                "portal_url": f"https://{host}",
                "name_ar": r["name_ar"] or brand_ar,
                "name_en": r["name_en"] or brand_en,
                "brand_name_ar": brand_ar,
                "brand_name_en": brand_en,
                "institution_type": canon_type,
                "institution_sector": canon_sector,
                "default_locale": r["default_locale"] or "ar",
                "logo_light_url": logo or "/brand/eduerp-logo.png",
                "primary_color": bcfg.get("primary_color") or "#1E3A8A",
                "secondary_color": bcfg.get("secondary_color") or "#0D9488",
                "accent_color": bcfg.get("accent_color") or "#6366F1",
            }
        )

    unfiltered_payload = {
        "base_domain": base,
        "total": len(all_items),
        "counts_by_type": counts_by_type,
        "institutions": all_items,
    }
    await redis_client.setex(
        PUBLIC_DIRECTORY_CACHE_KEY,
        120,
        json.dumps(unfiltered_payload, ensure_ascii=False),
    )

    if is_unfiltered:
        return unfiltered_payload

    filtered = all_items
    if institution_type and institution_type.strip():
        want_type = normalize_institution_type(institution_type)
        filtered = [i for i in filtered if i["institution_type"] == want_type]
    if institution_sector and institution_sector.strip():
        want_sec = normalize_sector_type(institution_sector)
        filtered = [i for i in filtered if i["institution_sector"] == want_sec]
    if q and q.strip():
        needle = q.strip().lower()
        filtered = [
            i
            for i in filtered
            if needle in i["slug"].lower()
            or needle in i["name_ar"].lower()
            or needle in i["name_en"].lower()
            or needle in i["brand_name_ar"].lower()
            or needle in i["brand_name_en"].lower()
            or needle in (i["custom_domain"] or "").lower()
        ]
    return {
        "base_domain": base,
        "total": len(filtered),
        "counts_by_type": counts_by_type,
        "institutions": filtered,
    }


@public_directory_router.get("/api/v1/platform/directory")
@public_directory_router.get("/api/v1/public/institutions")
async def get_public_institutions_directory(
    institution_type: str | None = Query(default=None),
    institution_sector: str | None = Query(default=None),
    q: str | None = Query(default=None),
) -> dict[str, Any]:
    """Public root showcase directory of ACTIVE educational institutions on the platform."""
    return await _load_public_institutions_directory(
        institution_type=institution_type,
        institution_sector=institution_sector,
        q=q,
    )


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
        db_uri = build_tenant_db_uri(row["db_user"], plain_pwd, row["db_host"], row["db_port"], row["db_name"])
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
    db_uri = build_tenant_db_uri(row["db_user"], plain_pwd, row["db_host"], row["db_port"], row["db_name"])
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
