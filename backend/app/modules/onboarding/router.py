"""Public Tenant Self-Registration & Tenant Infrastructure Settings Routers (Phase E10.2).

Exposes:
  A. Public Tenant Self-Registration Pipeline (`/api/v1/public/onboarding`):
      - GET  /api/v1/public/onboarding/check-slug?slug=...
      - POST /api/v1/public/onboarding/register
      - POST /api/v1/public/onboarding/verify
      - GET  /api/v1/public/onboarding/status/{registration_token}

  B. Post-Signup Tenant Infrastructure Settings (`/api/v1/tenant/infrastructure`):
      - GET    /api/v1/tenant/infrastructure/external-db
      - POST   /api/v1/tenant/infrastructure/external-db/probe
      - PUT    /api/v1/tenant/infrastructure/external-db
      - POST   /api/v1/tenant/infrastructure/external-db/rotate-credentials
      - POST   /api/v1/tenant/infrastructure/external-db/rollback
      - DELETE /api/v1/tenant/infrastructure/external-db
      - GET    /api/v1/tenant/infrastructure/custom-domain
      - PUT    /api/v1/tenant/infrastructure/custom-domain
      - POST   /api/v1/tenant/infrastructure/custom-domain/verify
      - DELETE /api/v1/tenant/infrastructure/custom-domain
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from pydantic import AliasChoices, BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing_gate import (
    check_module_entitlement,
    enforce_infrastructure_feature_for_tenant,
    invalidate_billing_entitlements_cache,
    load_tenant_entitlements,
)
from app.core.config import settings
from app.core.security import AuthenticatedUser, get_current_user, hash_password, require_permission
from app.core.state_machines import validate_uuidv4_idempotency_key
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    encrypt_secret,
    evict_tenant_engine,
    get_tenant_db,
    invalidate_tenant_cache,
    resolve_tenant,
)
from app.modules.auth.password_policy import validate_strong_password
from app.modules.billing.service import apply_coupon_discount
from app.core.sector_rules import (
    get_sector_catalog,
    get_sector_institution_policy,
    get_sector_institution_policy_matrix,
    merge_effective_enabled_modules,
)
from app.modules.onboarding.service import (
    REGISTRATION_OTP_MAX_ATTEMPTS,
    REGISTRATION_OTP_TTL_MINUTES,
    REGISTRATION_RATE_LIMIT_MAX,
    REGISTRATION_RATE_WINDOW_SECONDS,
    VERIFY_RATE_LIMIT_MAX,
    VERIFY_RATE_WINDOW_SECONDS,
    OnboardingRateLimiter,
    build_bilingual_onboarding_otp_notification,
    build_custom_domain_dns_instructions,
    build_tenant_live_url,
    encrypt_external_db_config_bundle,
    evaluate_custom_domain_verification,
    evaluate_slug_availability,
    generate_domain_verification_token,
    generate_registration_secrets,
    generate_registration_token,
    get_institution_types_catalog,
    get_platform_base_domain,
    live_lookup_domain_dns_and_tls,
    probe_external_postgres_readiness,
    validate_and_normalize_slug,
    validate_custom_domain_strict,
    validate_external_postgres_config,
    validate_onboarding_plan_gates,
    verify_otp_submission,
)

logger = logging.getLogger("eduerp.onboarding")

public_onboarding_router = APIRouter(
    prefix="/api/v1/public/onboarding",
    tags=["Public Tenant Self-Registration"],
)

tenant_infrastructure_router = APIRouter(
    prefix="/api/v1/tenant/infrastructure",
    tags=["Tenant Infrastructure (External PostgreSQL & Custom Domains)"],
)

register_rate_limiter = OnboardingRateLimiter(
    max_requests=REGISTRATION_RATE_LIMIT_MAX,
    window_seconds=REGISTRATION_RATE_WINDOW_SECONDS,
)
verify_rate_limiter = OnboardingRateLimiter(
    max_requests=VERIFY_RATE_LIMIT_MAX,
    window_seconds=VERIFY_RATE_WINDOW_SECONDS,
)


def _client_ip(request: Request) -> str:
    forwarded = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    if forwarded:
        return forwarded[:64]
    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return "unknown"


def _enqueue_self_registration_provisioning_task(registration_token: str) -> str:
    """Dispatches async Celery provisioning job (`provision_self_registered_tenant`)."""
    from app.worker import provision_self_registered_tenant

    async_res = provision_self_registered_tenant.delay(registration_token)
    return str(getattr(async_res, "id", "") or f"celery-{registration_token[:16]}")


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class ExternalPostgresConfigRequest(BaseModel):
    db_host: str = Field(..., min_length=2, max_length=255)
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = Field(..., min_length=2, max_length=100)
    db_user: str = Field(..., min_length=2, max_length=100)
    db_password: str = Field(..., min_length=6, max_length=256)
    db_ssl_mode: Literal["require", "verify-full"] = "require"
    ca_cert_pem: str | None = None
    pool_size: int = Field(default=10, ge=2, le=50)
    max_overflow: int = Field(default=10, ge=0, le=50)
    statement_cache_size: int = Field(default=0, ge=0, le=0)


class RotateTenantExternalDbCredentialsRequest(BaseModel):
    db_user: str = Field(..., min_length=2, max_length=100)
    db_password: str = Field(..., min_length=8, max_length=256)
    ca_cert_pem: str | None = None


_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}$")


class PublicOnboardingRegisterRequest(BaseModel):
    school_name_en: str = Field(..., min_length=2, max_length=255)
    school_name_ar: str = Field(..., min_length=2, max_length=255)
    slug: str = Field(..., min_length=3, max_length=63)
    sector: Literal["PRIVATE", "PUBLIC", "NON_PROFIT"] = Field(
        default="PRIVATE",
        validation_alias=AliasChoices("sector", "institution_sector", "sector_type"),
    )
    institution_type: Literal[
        "K12_SCHOOL",
        "COLLEGE_UNIVERSITY",
        "MULTI_CAMPUS_GROUP",
        "TRAINING_INSTITUTE",
        "KINDERGARTEN_NURSERY",
        "K12",
        "COLLEGE",
        "MULTI_CAMPUS",
    ] = "K12_SCHOOL"
    default_locale: Literal["ar", "en"] = "ar"
    currency_code: str = Field(default="USD", min_length=3, max_length=3)

    admin_full_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    admin_full_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    admin_email: str = Field(..., min_length=5, max_length=255)
    admin_phone: str | None = Field(default=None, min_length=6, max_length=50)
    admin_password: str = Field(..., min_length=8, max_length=128)

    saas_plan_code: str = Field(..., min_length=2, max_length=50)
    coupon_code: str | None = Field(default=None, min_length=3, max_length=64)
    db_hosting_mode: Literal["MANAGED_CLUSTER", "EXTERNAL_POSTGRES"] = "MANAGED_CLUSTER"
    external_db_config: ExternalPostgresConfigRequest | None = None
    custom_domain: str | None = Field(default=None, min_length=4, max_length=255)

    @field_validator("admin_email")
    @classmethod
    def _validate_admin_email(cls, value: str) -> str:
        cleaned = (value or "").strip().lower()
        if not _EMAIL_RE.match(cleaned):
            raise ValueError("admin_email must be a valid email address.")
        return cleaned


class PublicOnboardingVerifyRequest(BaseModel):
    registration_token: str = Field(..., min_length=10, max_length=128)
    otp_code: str = Field(
        ...,
        min_length=6,
        max_length=12,
        validation_alias=AliasChoices("otp_code", "otp", "code"),
    )


class TenantCustomDomainUpsertRequest(BaseModel):
    custom_domain: str = Field(..., min_length=4, max_length=255)


# ------------------------------------------------------------------
# A. Public Tenant Self-Registration Endpoints
# ------------------------------------------------------------------
@public_onboarding_router.get("/plans")
async def list_public_saas_plans(
    sector: str | None = Query(default=None, pattern="^(PRIVATE|PUBLIC|NON_PROFIT)$"),
) -> dict[str, Any]:
    """Public unauthenticated active SaaS plans catalog, OTP flag, institution types, and 2D sector policy matrix."""
    conds = ["is_active = TRUE"]
    params: dict[str, Any] = {}
    if sector:
        conds.append("sector_scope IN (:sector, 'BOTH', 'ALL')")
        params["sector"] = sector
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT id::text AS id, code, name_en, name_ar, description_en, description_ar,
                           billing_cycle, currency_code, base_price, price_per_student, price_per_teacher,
                           included_students, included_teachers, allow_overage_billing,
                           storage_quota_mb, ai_token_quota, trial_days, included_modules_json,
                           allow_external_db, allow_custom_domain, hide_platform_branding,
                           sector_scope, is_active, sort_order
                    FROM saas_plans
                    WHERE {' AND '.join(conds)}
                    ORDER BY sort_order ASC, base_price ASC
                    """
                ),
                params,
            )
        ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        for dec_key in ("base_price", "price_per_student", "price_per_teacher"):
            if item.get(dec_key) is not None:
                item[dec_key] = float(item[dec_key])
        out.append(item)
    return {
        "plans": out,
        "require_otp": bool(settings.ONBOARDING_REQUIRE_OTP),
        "institution_types": get_institution_types_catalog(),
        "sectors": get_sector_catalog(),
        "policy_matrix": get_sector_institution_policy_matrix(),
    }


@public_onboarding_router.post("/probe-external-db")
async def probe_public_external_db(
    payload: ExternalPostgresConfigRequest,
    request: Request,
) -> dict[str, Any]:
    """Rate-limited pre-registration TLS + PostgreSQL readiness probe for external DB onboarding."""
    client_ip = _client_ip(request)
    ip_ok, _, retry_after = register_rate_limiter.check_and_record(f"probe:{client_ip}")
    if not ip_ok:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many database probe requests. Please try again later.",
            headers={"Retry-After": str(max(retry_after, 60))},
        )
    try:
        validated = validate_external_postgres_config(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    probe_result = await probe_external_postgres_readiness(validated)
    if not probe_result.get("ok"):
        raise HTTPException(
            status_code=400,
            detail=probe_result.get("error") or "External PostgreSQL TLS probe failed.",
        )
    return probe_result


@public_onboarding_router.get("/check-slug")
async def check_slug_availability(
    slug: str = Query(..., min_length=1, max_length=80),
) -> dict[str, Any]:
    """Validates URL-safe slug format, blocks reserved subdomains, and checks uniqueness."""
    preliminary = evaluate_slug_availability(slug)
    if not preliminary["available"]:
        return preliminary

    normalized = preliminary["slug"]
    async with ControlSessionLocal() as ctrl_db:
        in_tenants = (
            await ctrl_db.execute(
                text("SELECT 1 FROM tenants WHERE LOWER(slug) = :slug LIMIT 1"),
                {"slug": normalized},
            )
        ).first()
        in_registrations = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT 1 FROM tenant_registrations
                    WHERE LOWER(slug) = :slug
                      AND status NOT IN ('FAILED', 'EXPIRED')
                    LIMIT 1
                    """
                ),
                {"slug": normalized},
            )
        ).first()

    existing = {normalized} if (in_tenants or in_registrations) else set()
    return evaluate_slug_availability(normalized, existing_slugs=existing)


@public_onboarding_router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
)
async def register_public_school_tenant(
    payload: PublicOnboardingRegisterRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    """Rate-limited, idempotent public school self-registration with OTP outbox enqueueing."""
    validated_ikey = validate_uuidv4_idempotency_key(idempotency_key)

    # 1. Idempotency check FIRST so safe retries do not re-trigger rate limiting or duplicate rows
    async with ControlSessionLocal() as ctrl_db:
        existing_reg = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, registration_token, slug, status, progress_percent, current_step,
                           custom_domain, dns_instructions_json, live_url, otp_expires_at, celery_task_id
                    FROM tenant_registrations
                    WHERE idempotency_key = :ikey
                    LIMIT 1
                    """
                ),
                {"ikey": validated_ikey},
            )
        ).mappings().first()

    if existing_reg:
        response.status_code = status.HTTP_200_OK
        replay_otp_required = existing_reg["status"] == "PENDING_VERIFICATION"
        replay_live_url = existing_reg["live_url"] or build_tenant_live_url(existing_reg["slug"])
        return {
            "request_id": existing_reg.get("id") or existing_reg["registration_token"],
            "registration_token": existing_reg["registration_token"],
            "slug": existing_reg["slug"],
            "status": existing_reg["status"],
            "progress_percent": existing_reg["progress_percent"],
            "current_step": existing_reg["current_step"],
            "otp_required": replay_otp_required,
            "celery_task_id": existing_reg.get("celery_task_id"),
            "live_url": replay_live_url,
            "live_url_preview": replay_live_url,
            "custom_domain": existing_reg["custom_domain"],
            "dns_instructions": existing_reg["dns_instructions_json"],
            "verification_channel": "EMAIL" if replay_otp_required else None,
            "poll_url": f"/api/v1/public/onboarding/status/{existing_reg['registration_token']}",
            "idempotent_replay": True,
        }

    # 2. Anti-abuse rate limiting by client IP and normalized admin email
    client_ip = _client_ip(request)
    email_norm = str(payload.admin_email).strip().lower()
    ip_ok, _, ip_retry = register_rate_limiter.check_and_record(f"ip:{client_ip}")
    email_ok, _, email_retry = register_rate_limiter.check_and_record(f"email:{email_norm}")
    if not ip_ok or not email_ok:
        retry_after = max(ip_retry, email_retry, 60)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error_code": "ONBOARDING_RATE_LIMITED",
                "message_en": "Too many school registration attempts. Please try again later.",
                "message_ar": "تم تجاوز الحد المسموح لطلبات التسجيل. يرجى المحاولة لاحقاً.",
                "retry_after_seconds": retry_after,
            },
            headers={"Retry-After": str(retry_after)},
        )

    # 3. Validate slug format & reserved subdomains
    try:
        slug = validate_and_normalize_slug(payload.slug)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # 4. Validate admin password strength
    try:
        validate_strong_password(payload.admin_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # 5. Validate custom domain format if provided
    normalized_custom_domain: str | None = None
    domain_verify_token: str | None = None
    dns_instructions: dict[str, Any] | None = None
    if payload.custom_domain:
        try:
            normalized_custom_domain = validate_custom_domain_strict(payload.custom_domain)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # 6. Validate external DB presence consistency
    if payload.db_hosting_mode == "EXTERNAL_POSTGRES" and payload.external_db_config is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="external_db_config is required when db_hosting_mode is EXTERNAL_POSTGRES.",
        )

    plan_code = payload.saas_plan_code.strip().upper()
    coupon_code = payload.coupon_code.strip().upper() if payload.coupon_code else None

    # 7. Load plan, check E10.1 plan gates, coupon validity, and slug/domain uniqueness
    async with ControlSessionLocal() as ctrl_db:
        plan_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_en, name_ar, billing_cycle, currency_code,
                           base_price, price_per_student, price_per_teacher,
                           included_students, included_teachers, allow_overage_billing,
                           storage_quota_mb, ai_token_quota, trial_days,
                           COALESCE(included_modules_json, '{}'::jsonb) AS included_modules_json,
                           allow_external_db, allow_custom_domain, hide_platform_branding,
                           sector_scope, is_active
                    FROM saas_plans
                    WHERE UPPER(code) = :code AND is_active = TRUE
                    LIMIT 1
                    """
                ),
                {"code": plan_code},
            )
        ).mappings().first()

        if not plan_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Active SaaS plan '{plan_code}' not found.",
            )

        # Enforce E10.1 plan gates (`allow_external_db`, `allow_custom_domain`, `sector_scope`)
        validate_onboarding_plan_gates(
            plan=dict(plan_row),
            institution_sector=payload.sector,
            db_hosting_mode=payload.db_hosting_mode,
            custom_domain=normalized_custom_domain,
        )

        # Optional coupon validation
        if coupon_code:
            coupon_row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT code, discount_type, discount_value, max_redemptions,
                               redemptions_count, valid_until, is_active
                        FROM saas_coupons
                        WHERE UPPER(code) = :code
                        LIMIT 1
                        """
                    ),
                    {"code": coupon_code},
                )
            ).mappings().first()
            if not coupon_row:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Coupon '{coupon_code}' does not exist.",
                )
            try:
                apply_coupon_discount(plan_row["base_price"], dict(coupon_row))
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        # Slug uniqueness across tenants and active registrations
        slug_taken = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT 1 FROM tenants WHERE LOWER(slug) = :slug
                    UNION ALL
                    SELECT 1 FROM tenant_registrations
                    WHERE LOWER(slug) = :slug AND status NOT IN ('FAILED', 'EXPIRED')
                    LIMIT 1
                    """
                ),
                {"slug": slug},
            )
        ).first()
        if slug_taken:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Slug '{slug}' is already reserved or registered.",
            )

        # Custom domain uniqueness across tenants and active registrations
        if normalized_custom_domain:
            domain_taken = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT 1 FROM tenants WHERE LOWER(custom_domain) = :dom
                        UNION ALL
                        SELECT 1 FROM tenant_registrations
                        WHERE LOWER(custom_domain) = :dom AND status NOT IN ('FAILED', 'EXPIRED')
                        LIMIT 1
                        """
                    ),
                    {"dom": normalized_custom_domain},
                )
            ).first()
            if domain_taken:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Custom domain '{normalized_custom_domain}' is already registered by another school.",
                )

    # 8. Mandatory External PostgreSQL Security & Readiness Probe + Fernet Encryption
    external_db_encrypted: str | None = None
    external_probe_summary: dict[str, Any] | None = None
    if payload.db_hosting_mode == "EXTERNAL_POSTGRES" and payload.external_db_config is not None:
        ext = payload.external_db_config
        try:
            probe_res = await probe_external_postgres_readiness(
                db_host=ext.db_host,
                db_port=ext.db_port,
                db_name=ext.db_name,
                db_user=ext.db_user,
                db_password=ext.db_password,
                db_ssl_mode=ext.db_ssl_mode,
                ca_cert_pem=ext.ca_cert_pem,
                pool_size=ext.pool_size,
                max_overflow=ext.max_overflow,
                statement_cache_size=ext.statement_cache_size,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"External PostgreSQL readiness probe failed: {str(exc)[:240]}",
            ) from exc

        external_db_encrypted = encrypt_external_db_config_bundle(
            db_host=probe_res["db_host"],
            db_port=probe_res["db_port"],
            db_name=probe_res["db_name"],
            db_user=probe_res["db_user"],
            db_password=ext.db_password,
            db_ssl_mode=probe_res["db_ssl_mode"],
            ca_cert_pem=probe_res.get("ca_cert_pem"),
            pool_size=probe_res["pool_size"],
            max_overflow=probe_res["max_overflow"],
        )
        external_probe_summary = {
            "postgres_major_version": probe_res["postgres_major_version"],
            "tls_enforced": probe_res["tls_enforced"],
            "pgbouncer_compatible": probe_res["pgbouncer_compatible"],
            "latency_ms": probe_res["latency_ms"],
        }

    # 9. Generate DNS instructions if custom domain supplied
    if normalized_custom_domain:
        domain_verify_token = generate_domain_verification_token()
        dns_instructions = build_custom_domain_dns_instructions(
            custom_domain=normalized_custom_domain,
            slug=slug,
            verification_token=domain_verify_token,
        )

    # 10. Persist registration: either 6-digit OTP flow OR immediate verified provisioning when OTP is suspended
    require_otp = bool(settings.ONBOARDING_REQUIRE_OTP)
    admin_pwd_hash = hash_password(payload.admin_password)
    admin_name_en = (payload.admin_full_name_en or f"{payload.school_name_en.strip()} Administrator")[:255]
    admin_name_ar = (payload.admin_full_name_ar or f"مدير {payload.school_name_ar.strip()}")[:255]
    live_url_preview = build_tenant_live_url(slug)

    if require_otp:
        reg_token, raw_otp, otp_hash = generate_registration_secrets()
        otp_expires_at: datetime | None = datetime.now(timezone.utc) + timedelta(
            minutes=REGISTRATION_OTP_TTL_MINUTES
        )
        initial_status = "PENDING_VERIFICATION"
        initial_progress = 15
        initial_step = "AWAITING_OTP_VERIFICATION"
        otp_msg = build_bilingual_onboarding_otp_notification(
            school_name_en=payload.school_name_en.strip(),
            school_name_ar=payload.school_name_ar.strip(),
            slug=slug,
            raw_otp=raw_otp,
            expires_minutes=REGISTRATION_OTP_TTL_MINUTES,
        )
    else:
        reg_token = generate_registration_token()
        otp_hash = None
        otp_expires_at = None
        initial_status = "QUEUED"
        initial_progress = 25
        initial_step = "QUEUED_FOR_PROVISIONING"
        otp_msg = None

    async with ControlSessionLocal() as ctrl_db:
        reg_row = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO tenant_registrations (
                        registration_token, idempotency_key,
                        school_name_en, school_name_ar, slug,
                        institution_sector, institution_type, default_locale, currency_code,
                        admin_full_name_en, admin_full_name_ar, admin_email, admin_phone, admin_password_hash,
                        saas_plan_code, coupon_code, db_hosting_mode, external_db_config_encrypted,
                        custom_domain, custom_domain_verification_token,
                        otp_code_hash, otp_expires_at, verified_at,
                        status, progress_percent, current_step,
                        live_url, dns_instructions_json, client_ip
                    )
                    VALUES (
                        :reg_token, :ikey,
                        :name_en, :name_ar, :slug,
                        :sector, :inst_type, :locale, :currency,
                        :admin_en, :admin_ar, :admin_email, :admin_phone, :pwd_hash,
                        :plan_code, :coupon_code, :db_mode, :ext_db_enc,
                        :custom_domain, :dom_token,
                        :otp_hash, :otp_exp, :verified_at,
                        :init_status, :init_progress, :init_step,
                        :live_url, CAST(:dns_json AS jsonb), :client_ip
                    )
                    RETURNING id::text AS id, registration_token, slug, status, progress_percent, current_step
                    """
                ),
                {
                    "reg_token": reg_token,
                    "ikey": validated_ikey,
                    "name_en": payload.school_name_en.strip(),
                    "name_ar": payload.school_name_ar.strip(),
                    "slug": slug,
                    "sector": payload.sector,
                    "inst_type": payload.institution_type,
                    "locale": payload.default_locale,
                    "currency": payload.currency_code.strip().upper(),
                    "admin_en": admin_name_en,
                    "admin_ar": admin_name_ar,
                    "admin_email": email_norm,
                    "admin_phone": payload.admin_phone.strip() if payload.admin_phone else None,
                    "pwd_hash": admin_pwd_hash,
                    "plan_code": plan_code,
                    "coupon_code": coupon_code,
                    "db_mode": payload.db_hosting_mode,
                    "ext_db_enc": external_db_encrypted,
                    "custom_domain": normalized_custom_domain,
                    "dom_token": domain_verify_token,
                    "otp_hash": otp_hash,
                    "otp_exp": otp_expires_at,
                    "verified_at": None if require_otp else datetime.now(timezone.utc),
                    "init_status": initial_status,
                    "init_progress": initial_progress,
                    "init_step": initial_step,
                    "live_url": live_url_preview,
                    "dns_json": json.dumps(dns_instructions) if dns_instructions else None,
                    "client_ip": client_ip,
                },
            )
        ).mappings().one()

        if require_otp and otp_msg is not None:
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO notification_outbox (
                        registration_id, channel, recipient, subject, body, status, metadata_json, scheduled_at
                    )
                    VALUES (
                        CAST(:reg_id AS uuid), 'EMAIL', :recipient, :subject, :body,
                        'QUEUED', CAST(:meta AS jsonb), NOW()
                    )
                    """
                ),
                {
                    "reg_id": reg_row["id"],
                    "recipient": email_norm,
                    "subject": otp_msg["subject"],
                    "body": otp_msg["body"],
                    "meta": json.dumps(
                        {
                            "purpose": "TENANT_SELF_REGISTRATION_OTP",
                            "slug": slug,
                            "registration_token": reg_token,
                        }
                    ),
                },
            )

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, action, resource_type, resource_id, new_values
                )
                VALUES (
                    'public_self_registration', 'TENANT_SELF_REGISTRATION_CREATED',
                    'tenant_registrations', :reg_id, CAST(:vals AS jsonb)
                )
                """
            ),
            {
                "reg_id": reg_row["id"],
                "vals": json.dumps(
                    {
                        "slug": slug,
                        "sector": payload.sector,
                        "institution_type": payload.institution_type,
                        "saas_plan_code": plan_code,
                        "db_hosting_mode": payload.db_hosting_mode,
                        "custom_domain": normalized_custom_domain,
                        "otp_required": require_otp,
                        "client_ip": client_ip,
                    }
                ),
            },
        )
        await ctrl_db.commit()

    celery_task_id: str | None = None
    if not require_otp:
        celery_task_id = _enqueue_self_registration_provisioning_task(reg_row["registration_token"])
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenant_registrations
                    SET celery_task_id = :task_id,
                        updated_at = NOW()
                    WHERE id = CAST(:rid AS uuid)
                    """
                ),
                {"task_id": celery_task_id, "rid": reg_row["id"]},
            )
            await ctrl_db.commit()

    result_payload: dict[str, Any] = {
        "request_id": reg_row["id"],
        "registration_token": reg_row["registration_token"],
        "slug": reg_row["slug"],
        "institution_type": payload.institution_type,
        "status": reg_row["status"],
        "progress_percent": reg_row["progress_percent"],
        "current_step": reg_row["current_step"],
        "otp_required": require_otp,
        "live_url": live_url_preview,
        "live_url_preview": live_url_preview,
        "db_hosting_mode": payload.db_hosting_mode,
        "external_db_probe": external_probe_summary,
        "custom_domain": normalized_custom_domain,
        "dns_instructions": dns_instructions,
        "verification_channel": "EMAIL" if require_otp else None,
        "poll_url": f"/api/v1/public/onboarding/status/{reg_row['registration_token']}",
        "idempotent_replay": False,
    }
    if require_otp:
        result_payload["otp_expires_in_minutes"] = REGISTRATION_OTP_TTL_MINUTES
    else:
        result_payload["celery_task_id"] = celery_task_id
    return result_payload


@public_onboarding_router.post("/verify")
async def verify_public_school_registration(
    payload: PublicOnboardingVerifyRequest,
    request: Request,
) -> dict[str, Any]:
    """Verifies email OTP and dispatches async Celery provisioning job."""
    client_ip = _client_ip(request)
    rate_key = f"verify:{client_ip}:{payload.registration_token[:24]}"
    allowed, _, retry_after = verify_rate_limiter.check_and_record(rate_key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many OTP verification attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    async with ControlSessionLocal() as ctrl_db:
        reg = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, registration_token, slug, status,
                           otp_code_hash, otp_expires_at, otp_attempts,
                           celery_task_id, live_url
                    FROM tenant_registrations
                    WHERE registration_token = :token
                    FOR UPDATE
                    """
                ),
                {"token": payload.registration_token.strip()},
            )
        ).mappings().first()

        if not reg:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Registration session not found.",
            )

        # Idempotent reply if already verified / queued / provisioning / completed
        if reg["status"] in {
            "VERIFIED",
            "QUEUED",
            "PROVISIONING_DB",
            "MIGRATING_SCHEMA",
            "SEEDING_TENANT",
            "INITIALIZING_BILLING",
            "COMPLETED",
        }:
            return {
                "registration_token": reg["registration_token"],
                "slug": reg["slug"],
                "status": reg["status"],
                "celery_task_id": reg["celery_task_id"],
                "live_url": reg["live_url"] or build_tenant_live_url(reg["slug"]),
                "poll_url": f"/api/v1/public/onboarding/status/{reg['registration_token']}",
                "already_verified": True,
            }

        if reg["status"] in {"FAILED", "EXPIRED"}:
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail=f"Registration is in terminal state '{reg['status']}'. Please register again.",
            )

        check = verify_otp_submission(
            submitted_otp=payload.otp_code,
            expected_otp_hash=reg["otp_code_hash"],
            expires_at=reg["otp_expires_at"],
            attempts=int(reg["otp_attempts"] or 0),
            max_attempts=REGISTRATION_OTP_MAX_ATTEMPTS,
        )

        if not check["valid"]:
            new_attempts = int(reg["otp_attempts"] or 0) + 1
            new_status = (
                "EXPIRED"
                if check["reason"] in {"OTP_EXPIRED", "MAX_ATTEMPTS_EXCEEDED"}
                else "PENDING_VERIFICATION"
            )
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenant_registrations
                    SET otp_attempts = :att,
                        status = :st,
                        updated_at = NOW()
                    WHERE id = CAST(:rid AS uuid)
                    """
                ),
                {"att": new_attempts, "st": new_status, "rid": reg["id"]},
            )
            await ctrl_db.commit()
            raise HTTPException(status_code=check["status_code"], detail=check)

        # OTP verified -> transition to QUEUED and dispatch Celery job
        task_id = _enqueue_self_registration_provisioning_task(reg["registration_token"])
        await ctrl_db.execute(
            text(
                """
                UPDATE tenant_registrations
                SET status = 'QUEUED',
                    verified_at = NOW(),
                    progress_percent = 25,
                    current_step = 'QUEUED_FOR_PROVISIONING',
                    celery_task_id = :task_id,
                    updated_at = NOW()
                WHERE id = CAST(:rid AS uuid)
                """
            ),
            {"task_id": task_id, "rid": reg["id"]},
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, action, resource_type, resource_id, new_values
                )
                VALUES (
                    'public_self_registration', 'TENANT_SELF_REGISTRATION_VERIFIED',
                    'tenant_registrations', :rid, CAST(:vals AS jsonb)
                )
                """
            ),
            {
                "rid": reg["id"],
                "vals": json.dumps(
                    {"slug": reg["slug"], "celery_task_id": task_id, "client_ip": client_ip}
                ),
            },
        )
        await ctrl_db.commit()

    return {
        "registration_token": reg["registration_token"],
        "slug": reg["slug"],
        "status": "QUEUED",
        "progress_percent": 25,
        "current_step": "QUEUED_FOR_PROVISIONING",
        "celery_task_id": task_id,
        "live_url": reg["live_url"] or build_tenant_live_url(reg["slug"]),
        "poll_url": f"/api/v1/public/onboarding/status/{reg['registration_token']}",
        "already_verified": False,
    }


@public_onboarding_router.get("/status/{registration_token}")
async def poll_public_registration_status(
    registration_token: str,
) -> dict[str, Any]:
    """Real-time provisioning status polling endpoint for self-registered schools."""
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT r.registration_token, r.slug, r.school_name_en, r.school_name_ar,
                           r.institution_sector, r.institution_type, r.saas_plan_code,
                           r.db_hosting_mode, r.custom_domain, r.status, r.progress_percent,
                           r.current_step, r.verified_at, r.tenant_id::text AS tenant_id,
                           r.subscription_status, r.live_url, r.dns_instructions_json,
                           r.error_message, r.celery_task_id, r.created_at, r.updated_at,
                           t.custom_domain_status, t.status AS tenant_status, t.schema_version
                    FROM tenant_registrations r
                    LEFT JOIN tenants t ON t.id = r.tenant_id
                    WHERE r.registration_token = :token
                    LIMIT 1
                    """
                ),
                {"token": registration_token.strip()},
            )
        ).mappings().first()

    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registration not found.")

    live_url = row["live_url"] or build_tenant_live_url(row["slug"])
    return {
        "registration_token": row["registration_token"],
        "slug": row["slug"],
        "school_name_en": row["school_name_en"],
        "school_name_ar": row["school_name_ar"],
        "sector": row["institution_sector"],
        "institution_type": row["institution_type"],
        "saas_plan_code": row["saas_plan_code"],
        "db_hosting_mode": row["db_hosting_mode"],
        "status": row["status"],
        "progress_percent": int(row["progress_percent"] or 0),
        "current_step": row["current_step"],
        "ready": row["status"] == "COMPLETED",
        "tenant_id": row["tenant_id"],
        "tenant_status": row["tenant_status"],
        "schema_version": row["schema_version"],
        "subscription_status": row["subscription_status"],
        "live_url": live_url,
        "custom_domain": row["custom_domain"],
        "custom_domain_status": row["custom_domain_status"]
        or ("PENDING_DNS" if row["custom_domain"] else "NOT_CONFIGURED"),
        "dns_instructions": row["dns_instructions_json"],
        "error_message": row["error_message"],
        "celery_task_id": row["celery_task_id"],
        "verified_at": row["verified_at"].isoformat() if row["verified_at"] else None,
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


# ------------------------------------------------------------------
# B1. Post-Signup External PostgreSQL Server Host Settings
# ------------------------------------------------------------------
@tenant_infrastructure_router.get("/external-db")
async def get_tenant_external_db_settings(
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.read")),
) -> dict[str, Any]:
    """Returns safe (non-secret) external PostgreSQL configuration and plan eligibility."""
    entitlements = await load_tenant_entitlements(tenant_id=tenant.tenant_id)
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT db_provisioning_mode, db_host, db_port, db_name, db_user,
                           db_ssl_mode, (db_ca_cert_encrypted IS NOT NULL) AS has_custom_ca_cert,
                           db_pool_size, db_max_overflow, db_statement_cache_size,
                           db_last_probe_latency_ms, db_last_probe_at,
                           db_credentials_rotated_at,
                           (db_managed_backup_config IS NOT NULL) AS rollback_available
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    LIMIT 1
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()

    if not row:
        raise HTTPException(status_code=404, detail="Tenant record not found.")

    is_external = row["db_provisioning_mode"] == "EXTERNAL_DEDICATED"
    return {
        "tenant_id": tenant.tenant_id,
        "slug": tenant.slug,
        "allow_external_db": bool(entitlements.allow_external_db) if entitlements else False,
        "db_hosting_mode": "EXTERNAL_POSTGRES" if is_external else "MANAGED_CLUSTER",
        "db_provisioning_mode": row["db_provisioning_mode"],
        "db_host": row["db_host"] if is_external else "managed-cluster",
        "db_port": int(row["db_port"]),
        "db_name": row["db_name"],
        "db_user": row["db_user"],
        "db_ssl_mode": row["db_ssl_mode"],
        "has_custom_ca_cert": bool(row["has_custom_ca_cert"]),
        "pool_size": int(row["db_pool_size"]),
        "max_overflow": int(row["db_max_overflow"]),
        "statement_cache_size": int(row["db_statement_cache_size"]),
        "pgbouncer_compatible": int(row["db_statement_cache_size"]) == 0,
        "last_probe_latency_ms": row["db_last_probe_latency_ms"],
        "last_probe_at": row["db_last_probe_at"].isoformat() if row["db_last_probe_at"] else None,
        "credentials_rotated_at": (
            row["db_credentials_rotated_at"].isoformat() if row["db_credentials_rotated_at"] else None
        ),
        "rollback_available": bool(row["rollback_available"]),
    }


@tenant_infrastructure_router.post("/external-db/probe")
async def probe_tenant_external_db(
    payload: ExternalPostgresConfigRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
) -> dict[str, Any]:
    """Runs mandatory SSRF, TLS, PG16+, CREATE TABLE/TRIGGER & PgBouncer readiness probe."""
    await enforce_infrastructure_feature_for_tenant(tenant.tenant_id, "allow_external_db")

    probe_error: str | None = None
    probe_result: dict[str, Any] | None = None
    try:
        probe_result = await probe_external_postgres_readiness(
            db_host=payload.db_host,
            db_port=payload.db_port,
            db_name=payload.db_name,
            db_user=payload.db_user,
            db_password=payload.db_password,
            db_ssl_mode=payload.db_ssl_mode,
            ca_cert_pem=payload.ca_cert_pem,
            pool_size=payload.pool_size,
            max_overflow=payload.max_overflow,
            statement_cache_size=payload.statement_cache_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        probe_error = str(exc)[:400]

    async with ControlSessionLocal() as ctrl_db:
        await ctrl_db.execute(
            text(
                """
                INSERT INTO tenant_db_connection_probes (
                    tenant_id, probed_host, probed_port, probed_db_name,
                    ssl_mode, has_custom_ca_cert, pool_size, max_overflow,
                    statement_cache_size, reachable, latency_ms, pg_version,
                    error_message, actor_label
                )
                VALUES (
                    CAST(:tid AS uuid), :host, :port, :db_name,
                    :ssl_mode, :has_ca, :pool_size, :max_overflow,
                    0, :reachable, :latency_ms, :pg_version,
                    :err, :actor
                )
                """
            ),
            {
                "tid": tenant.tenant_id,
                "host": payload.db_host.strip().lower(),
                "port": payload.db_port,
                "db_name": payload.db_name.strip(),
                "ssl_mode": payload.db_ssl_mode,
                "has_ca": bool(payload.ca_cert_pem and payload.ca_cert_pem.strip()),
                "pool_size": payload.pool_size,
                "max_overflow": payload.max_overflow,
                "reachable": probe_result is not None,
                "latency_ms": probe_result["latency_ms"] if probe_result else None,
                "pg_version": (probe_result["postgres_version"][:120] if probe_result else None),
                "err": probe_error,
                "actor": f"tenant_admin:{current_user.user_id}",
            },
        )
        if probe_result is not None:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenants
                    SET db_last_probe_latency_ms = :lat, db_last_probe_at = NOW()
                    WHERE id = CAST(:tid AS uuid)
                    """
                ),
                {"lat": probe_result["latency_ms"], "tid": tenant.tenant_id},
            )
        await ctrl_db.commit()

    if probe_result is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"External PostgreSQL readiness probe failed: {probe_error}",
        )

    return {
        "tenant_id": tenant.tenant_id,
        "slug": tenant.slug,
        "ok": True,
        "reachable": True,
        "db_host": probe_result["db_host"],
        "db_port": probe_result["db_port"],
        "db_name": probe_result["db_name"],
        "db_ssl_mode": probe_result["db_ssl_mode"],
        "has_custom_ca_cert": probe_result["has_custom_ca_cert"],
        "postgres_version": probe_result["postgres_version"],
        "postgres_major_version": probe_result["postgres_major_version"],
        "tls_enforced": probe_result["tls_enforced"],
        "can_create_table": probe_result["can_create_table"],
        "can_create_trigger": probe_result["can_create_trigger"],
        "pgbouncer_compatible": probe_result["pgbouncer_compatible"],
        "statement_cache_size": 0,
        "latency_ms": probe_result["latency_ms"],
    }


@tenant_infrastructure_router.put("/external-db")
async def configure_tenant_external_db(
    payload: ExternalPostgresConfigRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
) -> dict[str, Any]:
    """Probes, encrypts, and activates an External PostgreSQL host with managed rollback snapshot."""
    await enforce_infrastructure_feature_for_tenant(tenant.tenant_id, "allow_external_db")

    try:
        probe_res = await probe_external_postgres_readiness(
            db_host=payload.db_host,
            db_port=payload.db_port,
            db_name=payload.db_name,
            db_user=payload.db_user,
            db_password=payload.db_password,
            db_ssl_mode=payload.db_ssl_mode,
            ca_cert_pem=payload.ca_cert_pem,
            pool_size=payload.pool_size,
            max_overflow=payload.max_overflow,
            statement_cache_size=payload.statement_cache_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"External PostgreSQL readiness probe failed: {str(exc)[:240]}",
        ) from exc

    encrypted_pwd = encrypt_secret(payload.db_password)
    encrypted_ca = encrypt_secret(probe_res["ca_cert_pem"]) if probe_res.get("ca_cert_pem") else None

    async with ControlSessionLocal() as ctrl_db:
        current = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, db_provisioning_mode,
                           db_host, db_port, db_name, db_user, db_password_encrypted,
                           db_ssl_mode, db_managed_backup_config
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()
        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        managed_backup = current["db_managed_backup_config"]
        if not managed_backup and current["db_provisioning_mode"] == "MANAGED_CLUSTER":
            managed_backup = {
                "db_host": current["db_host"],
                "db_port": int(current["db_port"]),
                "db_name": current["db_name"],
                "db_user": current["db_user"],
                "db_password_encrypted": current["db_password_encrypted"],
                "db_ssl_mode": current["db_ssl_mode"],
            }

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET db_provisioning_mode = 'EXTERNAL_DEDICATED',
                    db_host = :db_host,
                    db_port = :db_port,
                    db_name = :db_name,
                    db_user = :db_user,
                    db_password_encrypted = :db_pwd_enc,
                    db_ssl_mode = :db_ssl_mode,
                    db_ca_cert_encrypted = :db_ca_enc,
                    db_pool_size = :pool_size,
                    db_max_overflow = :max_overflow,
                    db_statement_cache_size = 0,
                    db_last_probe_latency_ms = :latency_ms,
                    db_last_probe_at = NOW(),
                    db_managed_backup_config = CAST(:managed_backup AS jsonb),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "tid": tenant.tenant_id,
                "db_host": probe_res["db_host"],
                "db_port": probe_res["db_port"],
                "db_name": probe_res["db_name"],
                "db_user": probe_res["db_user"],
                "db_pwd_enc": encrypted_pwd,
                "db_ssl_mode": probe_res["db_ssl_mode"],
                "db_ca_enc": encrypted_ca,
                "pool_size": probe_res["pool_size"],
                "max_overflow": probe_res["max_overflow"],
                "latency_ms": probe_res["latency_ms"],
                "managed_backup": json.dumps(managed_backup) if managed_backup else None,
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), 'TENANT_EXTERNAL_DB_CONFIGURED',
                    'tenants', :tid, CAST(:vals AS jsonb)
                )
                """
            ),
            {
                "actor": f"tenant_admin:{current_user.user_id}",
                "tid": tenant.tenant_id,
                "vals": json.dumps(
                    {
                        "db_hosting_mode": "EXTERNAL_POSTGRES",
                        "db_host": probe_res["db_host"],
                        "db_port": probe_res["db_port"],
                        "db_ssl_mode": probe_res["db_ssl_mode"],
                        "postgres_major_version": probe_res["postgres_major_version"],
                        "statement_cache_size": 0,
                    }
                ),
            },
        )
        await ctrl_db.commit()

    await evict_tenant_engine(tenant.tenant_id)
    await invalidate_tenant_cache(current["slug"], current["custom_domain"])

    return {
        "tenant_id": tenant.tenant_id,
        "slug": current["slug"],
        "db_hosting_mode": "EXTERNAL_POSTGRES",
        "db_provisioning_mode": "EXTERNAL_DEDICATED",
        "db_host": probe_res["db_host"],
        "db_port": probe_res["db_port"],
        "db_name": probe_res["db_name"],
        "db_ssl_mode": probe_res["db_ssl_mode"],
        "has_custom_ca_cert": probe_res["has_custom_ca_cert"],
        "postgres_major_version": probe_res["postgres_major_version"],
        "pgbouncer_compatible": True,
        "statement_cache_size": 0,
        "rollback_snapshot_saved": bool(managed_backup),
    }


@tenant_infrastructure_router.post("/external-db/rotate-credentials")
async def rotate_tenant_external_db_credentials(
    payload: RotateTenantExternalDbCredentialsRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
) -> dict[str, Any]:
    """Safely probes and rotates encrypted credentials for an External PostgreSQL tenant."""
    await enforce_infrastructure_feature_for_tenant(tenant.tenant_id, "allow_external_db")

    async with ControlSessionLocal() as ctrl_db:
        current = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, db_provisioning_mode,
                           db_host, db_port, db_name, db_user, db_ssl_mode,
                           db_pool_size, db_max_overflow
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()
        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")
        if current["db_provisioning_mode"] != "EXTERNAL_DEDICATED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Credential rotation is only available for EXTERNAL_POSTGRES tenants.",
            )

        try:
            probe_res = await probe_external_postgres_readiness(
                db_host=current["db_host"],
                db_port=int(current["db_port"]),
                db_name=current["db_name"],
                db_user=payload.db_user,
                db_password=payload.db_password,
                db_ssl_mode=current["db_ssl_mode"],
                ca_cert_pem=payload.ca_cert_pem,
                pool_size=int(current["db_pool_size"]),
                max_overflow=int(current["db_max_overflow"]),
                statement_cache_size=0,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"New credentials failed readiness probe: {str(exc)[:240]}",
            ) from exc

        encrypted_pwd = encrypt_secret(payload.db_password)
        encrypted_ca = encrypt_secret(probe_res["ca_cert_pem"]) if probe_res.get("ca_cert_pem") else None

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET db_user = :db_user,
                    db_password_encrypted = :db_pwd_enc,
                    db_ca_cert_encrypted = COALESCE(:db_ca_enc, db_ca_cert_encrypted),
                    db_credentials_rotated_at = NOW(),
                    db_last_probe_latency_ms = :lat,
                    db_last_probe_at = NOW(),
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "tid": tenant.tenant_id,
                "db_user": probe_res["db_user"],
                "db_pwd_enc": encrypted_pwd,
                "db_ca_enc": encrypted_ca,
                "lat": probe_res["latency_ms"],
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), 'TENANT_EXTERNAL_DB_CREDENTIALS_ROTATED',
                    'tenants', :tid, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb)
                )
                """
            ),
            {
                "actor": f"tenant_admin:{current_user.user_id}",
                "tid": tenant.tenant_id,
                "old_vals": json.dumps({"db_user": current["db_user"]}),
                "new_vals": json.dumps(
                    {
                        "db_user": probe_res["db_user"],
                        "ca_cert_rotated": bool(probe_res.get("ca_cert_pem")),
                    }
                ),
            },
        )
        await ctrl_db.commit()

    await evict_tenant_engine(tenant.tenant_id)
    await invalidate_tenant_cache(current["slug"], current["custom_domain"])

    return {
        "tenant_id": tenant.tenant_id,
        "slug": current["slug"],
        "db_user": probe_res["db_user"],
        "ca_cert_rotated": bool(probe_res.get("ca_cert_pem")),
        "rotated_at": datetime.now(timezone.utc).isoformat(),
    }


@tenant_infrastructure_router.post("/external-db/rollback")
@tenant_infrastructure_router.delete("/external-db")
async def rollback_tenant_external_db_to_managed(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
) -> dict[str, Any]:
    """Safely rolls a tenant back from EXTERNAL_POSTGRES to MANAGED_CLUSTER."""
    async with ControlSessionLocal() as ctrl_db:
        current = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, db_provisioning_mode,
                           db_host, db_managed_backup_config
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()
        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        safe_suffix = current["slug"].replace("-", "_")
        backup = current["db_managed_backup_config"] or {}
        if isinstance(backup, str):
            try:
                backup = json.loads(backup)
            except ValueError:
                backup = {}

        restored_host = backup.get("db_host") or "pgbouncer"
        restored_port = int(backup.get("db_port") or 6432)
        restored_db = backup.get("db_name") or f"tenant_{safe_suffix}"
        restored_user = backup.get("db_user") or f"usr_{safe_suffix[:40]}"
        restored_ssl = backup.get("db_ssl_mode") or "prefer"

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET db_provisioning_mode = 'MANAGED_CLUSTER',
                    db_host = :db_host,
                    db_port = :db_port,
                    db_name = :db_name,
                    db_user = :db_user,
                    db_password_encrypted = COALESCE(:db_pwd_enc, db_password_encrypted),
                    db_ssl_mode = :db_ssl_mode,
                    db_ca_cert_encrypted = NULL,
                    db_statement_cache_size = 0,
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "tid": tenant.tenant_id,
                "db_host": restored_host,
                "db_port": restored_port,
                "db_name": restored_db,
                "db_user": restored_user,
                "db_pwd_enc": backup.get("db_password_encrypted"),
                "db_ssl_mode": restored_ssl,
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), 'TENANT_EXTERNAL_DB_ROLLBACK_MANAGED',
                    'tenants', :tid, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb)
                )
                """
            ),
            {
                "actor": f"tenant_admin:{current_user.user_id}",
                "tid": tenant.tenant_id,
                "old_vals": json.dumps(
                    {
                        "db_provisioning_mode": current["db_provisioning_mode"],
                        "db_host": current["db_host"],
                    }
                ),
                "new_vals": json.dumps(
                    {
                        "db_provisioning_mode": "MANAGED_CLUSTER",
                        "db_host": restored_host,
                        "db_port": restored_port,
                    }
                ),
            },
        )
        await ctrl_db.commit()

    await evict_tenant_engine(tenant.tenant_id)
    await invalidate_tenant_cache(current["slug"], current["custom_domain"])

    return {
        "tenant_id": tenant.tenant_id,
        "slug": current["slug"],
        "db_hosting_mode": "MANAGED_CLUSTER",
        "db_provisioning_mode": "MANAGED_CLUSTER",
        "db_host": restored_host,
        "db_port": restored_port,
        "db_name": restored_db,
        "restored_from_snapshot": bool(current["db_managed_backup_config"]),
    }


# ------------------------------------------------------------------
# B2. Post-Signup Custom Domain Management & DNS/TLS Verification
# ------------------------------------------------------------------
@tenant_infrastructure_router.get("/custom-domain")
async def get_tenant_custom_domain(
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.read")),
) -> dict[str, Any]:
    """Returns tenant's custom domain configuration, verification status, and DNS instructions."""
    entitlements = await load_tenant_entitlements(tenant_id=tenant.tenant_id)
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT slug, custom_domain, custom_domain_verification_token,
                           custom_domain_cname_target, custom_domain_verified,
                           custom_domain_tls_status, custom_domain_status,
                           custom_domain_checked_at, custom_domain_verified_at,
                           custom_domain_last_error
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    LIMIT 1
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()

    if not row:
        raise HTTPException(status_code=404, detail="Tenant not found.")

    dns_instructions = None
    if row["custom_domain"] and row["custom_domain_verification_token"]:
        dns_instructions = build_custom_domain_dns_instructions(
            custom_domain=row["custom_domain"],
            slug=row["slug"],
            verification_token=row["custom_domain_verification_token"],
        )

    return {
        "tenant_id": tenant.tenant_id,
        "slug": row["slug"],
        "default_url": build_tenant_live_url(row["slug"]),
        "allow_custom_domain": bool(entitlements.allow_custom_domain) if entitlements else False,
        "custom_domain": row["custom_domain"],
        "custom_domain_status": row["custom_domain_status"] or "NOT_CONFIGURED",
        "custom_domain_verified": bool(row["custom_domain_verified"]),
        "custom_domain_tls_status": row["custom_domain_tls_status"],
        "dns_instructions": dns_instructions,
        "last_checked_at": (
            row["custom_domain_checked_at"].isoformat() if row["custom_domain_checked_at"] else None
        ),
        "verified_at": (
            row["custom_domain_verified_at"].isoformat() if row["custom_domain_verified_at"] else None
        ),
        "last_error": row["custom_domain_last_error"],
    }


@tenant_infrastructure_router.put("/custom-domain")
async def set_tenant_custom_domain(
    payload: TenantCustomDomainUpsertRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
) -> dict[str, Any]:
    """Sets or updates a tenant's custom domain, generating `_sec-verify` TXT & CNAME instructions."""
    await enforce_infrastructure_feature_for_tenant(tenant.tenant_id, "allow_custom_domain")

    try:
        normalized_domain = validate_custom_domain_strict(payload.custom_domain)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    verification_token = generate_domain_verification_token()
    base_domain = get_platform_base_domain()
    expected_cname = f"{tenant.slug}.{base_domain}"
    dns_instructions = build_custom_domain_dns_instructions(
        custom_domain=normalized_domain,
        slug=tenant.slug,
        verification_token=verification_token,
        base_domain=base_domain,
    )

    old_domain: str | None = None
    async with ControlSessionLocal() as ctrl_db:
        current = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()
        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")
        old_domain = current["custom_domain"]

        # Reject duplicate custom domain across other tenants and active registrations
        dup = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT 1 FROM tenants
                    WHERE LOWER(custom_domain) = :dom
                      AND id <> CAST(:tid AS uuid)
                    UNION ALL
                    SELECT 1 FROM tenant_registrations
                    WHERE LOWER(custom_domain) = :dom
                      AND status NOT IN ('FAILED', 'EXPIRED', 'COMPLETED')
                    LIMIT 1
                    """
                ),
                {"dom": normalized_domain, "tid": tenant.tenant_id},
            )
        ).first()
        if dup:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Custom domain '{normalized_domain}' is already registered by another school.",
            )

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET custom_domain = :dom,
                    custom_domain_verification_token = :token,
                    custom_domain_cname_target = :cname,
                    custom_domain_status = 'PENDING_DNS',
                    custom_domain_verified = FALSE,
                    custom_domain_tls_status = 'PENDING',
                    custom_domain_verified_at = NULL,
                    custom_domain_last_error = NULL,
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "dom": normalized_domain,
                "token": verification_token,
                "cname": expected_cname,
                "tid": tenant.tenant_id,
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), 'TENANT_CUSTOM_DOMAIN_CONFIGURED',
                    'tenants', :tid, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb)
                )
                """
            ),
            {
                "actor": f"tenant_admin:{current_user.user_id}",
                "tid": tenant.tenant_id,
                "old_vals": json.dumps({"custom_domain": old_domain}),
                "new_vals": json.dumps(
                    {
                        "custom_domain": normalized_domain,
                        "custom_domain_status": "PENDING_DNS",
                    }
                ),
            },
        )
        await ctrl_db.commit()

    # Invalidate Redis tenant:meta:* caches for old and new domain
    await invalidate_tenant_cache(tenant.slug, old_domain)
    await invalidate_tenant_cache(tenant.slug, normalized_domain)
    await invalidate_billing_entitlements_cache(
        tenant.tenant_id, slug=tenant.slug, custom_domain=old_domain
    )

    return {
        "tenant_id": tenant.tenant_id,
        "slug": tenant.slug,
        "custom_domain": normalized_domain,
        "custom_domain_status": "PENDING_DNS",
        "custom_domain_verified": False,
        "dns_instructions": dns_instructions,
    }


@tenant_infrastructure_router.post("/custom-domain/verify")
async def verify_tenant_custom_domain(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
) -> dict[str, Any]:
    """Verifies `_sec-verify` TXT ownership, CNAME target, and TLS on demand, invalidating cache."""
    await enforce_infrastructure_feature_for_tenant(tenant.tenant_id, "allow_custom_domain")

    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, custom_domain_verification_token
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Tenant not found.")
        if not row["custom_domain"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No custom domain is currently configured for this tenant.",
            )

        token = row["custom_domain_verification_token"] or generate_domain_verification_token()
        txt_records, observed_cname, tls_valid, tls_expires_days = live_lookup_domain_dns_and_tls(
            row["custom_domain"]
        )
        result = evaluate_custom_domain_verification(
            custom_domain=row["custom_domain"],
            slug=row["slug"],
            expected_txt_token=token,
            observed_txt_records=txt_records,
            observed_cname=observed_cname,
            tls_valid=tls_valid,
            tls_expires_days=tls_expires_days,
        )

        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET custom_domain_verification_token = :token,
                    custom_domain_status = :dom_status,
                    custom_domain_verified = :dns_verified,
                    custom_domain_tls_status = :tls_status,
                    custom_domain_checked_at = NOW(),
                    custom_domain_verified_at = CASE
                        WHEN :dns_verified THEN COALESCE(custom_domain_verified_at, NOW())
                        ELSE NULL
                    END,
                    custom_domain_last_error = :last_err,
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {
                "token": token,
                "dom_status": result["custom_domain_status"],
                "dns_verified": result["dns_verified"],
                "tls_status": result["custom_domain_tls_status"],
                "last_err": result["error"],
                "tid": tenant.tenant_id,
            },
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), 'TENANT_CUSTOM_DOMAIN_VERIFIED',
                    'tenants', :tid, CAST(:vals AS jsonb)
                )
                """
            ),
            {
                "actor": f"tenant_admin:{current_user.user_id}",
                "tid": tenant.tenant_id,
                "vals": json.dumps(result),
            },
        )
        await ctrl_db.commit()

    # Immediately invalidate Redis tenant:meta:* & billing caches so Host routing activates cleanly
    await invalidate_tenant_cache(row["slug"], row["custom_domain"])
    await invalidate_billing_entitlements_cache(
        tenant.tenant_id, slug=row["slug"], custom_domain=row["custom_domain"]
    )

    dns_instructions = build_custom_domain_dns_instructions(
        custom_domain=row["custom_domain"],
        slug=row["slug"],
        verification_token=token,
    )
    return {
        "tenant_id": tenant.tenant_id,
        "slug": row["slug"],
        **result,
        "dns_instructions": dns_instructions,
    }


@tenant_infrastructure_router.delete("/custom-domain")
async def delete_tenant_custom_domain(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
) -> dict[str, Any]:
    """Removes a tenant's custom domain and immediately invalidates Redis routing caches."""
    async with ControlSessionLocal() as ctrl_db:
        current = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().first()
        if not current:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        removed_domain = current["custom_domain"]
        await ctrl_db.execute(
            text(
                """
                UPDATE tenants
                SET custom_domain = NULL,
                    custom_domain_verification_token = NULL,
                    custom_domain_cname_target = NULL,
                    custom_domain_status = 'NOT_CONFIGURED',
                    custom_domain_verified = FALSE,
                    custom_domain_tls_status = 'NOT_CONFIGURED',
                    custom_domain_verified_at = NULL,
                    custom_domain_last_error = NULL,
                    updated_at = NOW()
                WHERE id = CAST(:tid AS uuid)
                """
            ),
            {"tid": tenant.tenant_id},
        )
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, old_values, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), 'TENANT_CUSTOM_DOMAIN_REMOVED',
                    'tenants', :tid, CAST(:old_vals AS jsonb), CAST(:new_vals AS jsonb)
                )
                """
            ),
            {
                "actor": f"tenant_admin:{current_user.user_id}",
                "tid": tenant.tenant_id,
                "old_vals": json.dumps({"custom_domain": removed_domain}),
                "new_vals": json.dumps({"custom_domain": None, "custom_domain_status": "NOT_CONFIGURED"}),
            },
        )
        await ctrl_db.commit()

    await invalidate_tenant_cache(current["slug"], removed_domain)
    await invalidate_billing_entitlements_cache(
        tenant.tenant_id, slug=current["slug"], custom_domain=removed_domain
    )

    return {
        "tenant_id": tenant.tenant_id,
        "slug": current["slug"],
        "removed_custom_domain": removed_domain,
        "custom_domain_status": "NOT_CONFIGURED",
        "cache_invalidated": True,
    }


# ------------------------------------------------------------------
# C. Tenant Workspace Policy & Module Settings (/api/v1/tenant/workspace-settings)
# ------------------------------------------------------------------
class TenantWorkspaceSettingsPatchRequest(BaseModel):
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
    enabled_modules_json: dict[str, bool] | None = Field(
        default=None,
        validation_alias=AliasChoices("enabled_modules_json", "enabled_modules"),
    )
    ministry_license_no: str | None = Field(default=None, max_length=120)
    tax_or_treasury_id: str | None = Field(default=None, max_length=120)
    accreditation_body: str | None = Field(default=None, max_length=200)
    allow_late_fees: bool | None = None
    default_grading_scale_code: str | None = Field(default=None, max_length=60)


async def _ensure_workspace_settings_row(
    db: AsyncSession,
    tenant: TenantContext,
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, institution_type, sector_type, accounting_mode,
                       equity_module_mode, budget_enforcement, tuition_billing_mode,
                       portal_mode, enabled_modules_json, ministry_license_no,
                       tax_or_treasury_id, accreditation_body, allow_late_fees,
                       default_grading_scale_code, updated_by::text AS updated_by,
                       updated_at
                FROM institution_workspace_settings
                ORDER BY created_at ASC
                LIMIT 1
                """
            )
        )
    ).mappings().first()
    if row:
        return dict(row)

    policy = get_sector_institution_policy(tenant.institution_type, tenant.institution_sector)
    initial_modules = merge_effective_enabled_modules(
        tenant.institution_type,
        tenant.institution_sector,
        workspace_modules=tenant.enabled_modules if isinstance(tenant.enabled_modules, dict) else None,
        super_admin_overrides=tenant.workspace_policy_json
        if isinstance(tenant.workspace_policy_json, dict)
        else None,
    )
    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO institution_workspace_settings (
                    institution_type, sector_type, accounting_mode,
                    equity_module_mode, budget_enforcement, tuition_billing_mode,
                    portal_mode, enabled_modules_json, allow_late_fees,
                    default_grading_scale_code
                )
                VALUES (
                    :inst_type, :sector_type, :acc_mode,
                    :eq_mode, :budget_enf, :tuition_mode,
                    :portal_mode, CAST(:mods AS jsonb), :allow_late,
                    :grading_code
                )
                RETURNING id::text AS id, institution_type, sector_type, accounting_mode,
                          equity_module_mode, budget_enforcement, tuition_billing_mode,
                          portal_mode, enabled_modules_json, ministry_license_no,
                          tax_or_treasury_id, accreditation_body, allow_late_fees,
                          default_grading_scale_code, updated_by::text AS updated_by,
                          updated_at
                """
            ),
            {
                "inst_type": policy.institution_type,
                "sector_type": policy.sector_type,
                "acc_mode": policy.accounting_mode,
                "eq_mode": policy.equity_module_mode,
                "budget_enf": policy.budget_enforcement,
                "tuition_mode": policy.tuition_billing_mode,
                "portal_mode": policy.portal_mode,
                "mods": json.dumps(initial_modules),
                "allow_late": policy.allow_commercial_late_fees,
                "grading_code": policy.default_grading_scale_code,
            },
        )
    ).mappings().one()
    return dict(inserted)


async def _load_plan_module_boundaries(tenant: TenantContext) -> tuple[Any | None, dict[str, bool], list[str]]:
    entitlements = None
    try:
        entitlements = await load_tenant_entitlements(
            tenant_id=tenant.tenant_id,
            slug=tenant.slug,
        )
    except Exception:
        entitlements = None

    plan_included: dict[str, bool] = {}
    locked_disabled: list[str] = []
    sa_overrides = (
        tenant.workspace_policy_json.get("enabled_modules")
        if isinstance(tenant.workspace_policy_json, dict)
        else None
    )
    sa_overrides = sa_overrides if isinstance(sa_overrides, dict) else {}

    if entitlements is not None and entitlements.included_modules:
        for k, v in entitlements.included_modules.items():
            plan_included[str(k)] = bool(v)
            if not bool(v) and not bool(sa_overrides.get(str(k), False)):
                locked_disabled.append(str(k))
    return entitlements, plan_included, sorted(locked_disabled)


def _format_workspace_settings_response(
    row: dict[str, Any],
    tenant: TenantContext,
    *,
    entitlements: Any | None,
    plan_included: dict[str, bool],
    locked_disabled: list[str],
    campus_count: int = 1,
) -> dict[str, Any]:
    policy = get_sector_institution_policy(row["institution_type"], row["sector_type"])
    raw_mods = row.get("enabled_modules_json") or {}
    if isinstance(raw_mods, str):
        raw_mods = json.loads(raw_mods)
    effective_modules = merge_effective_enabled_modules(
        row["institution_type"],
        row["sector_type"],
        plan_modules=plan_included or None,
        workspace_modules=raw_mods,
        super_admin_overrides=tenant.workspace_policy_json
        if isinstance(tenant.workspace_policy_json, dict)
        else None,
    )
    updated_at = row.get("updated_at")
    if hasattr(updated_at, "isoformat"):
        updated_at = updated_at.isoformat()

    return {
        "id": row["id"],
        "tenant_id": tenant.tenant_id,
        "slug": tenant.slug,
        "institution_type": policy.institution_type,
        "sector_type": policy.sector_type,
        "campus_count": max(1, int(campus_count or 1)),
        "accounting_mode": row["accounting_mode"],
        "equity_module_mode": row["equity_module_mode"],
        "budget_enforcement": row["budget_enforcement"],
        "tuition_billing_mode": row["tuition_billing_mode"],
        "portal_mode": row["portal_mode"],
        "enabled_modules_json": effective_modules,
        "enabled_modules": effective_modules,
        "ministry_license_no": row.get("ministry_license_no"),
        "tax_or_treasury_id": row.get("tax_or_treasury_id"),
        "accreditation_body": row.get("accreditation_body"),
        "allow_late_fees": bool(row.get("allow_late_fees", policy.allow_commercial_late_fees)),
        "default_grading_scale_code": row.get("default_grading_scale_code") or "STANDARD_4_0",
        "updated_by": row.get("updated_by"),
        "updated_at": updated_at,
        "canonical_policy": policy.to_dict(),
        "plan_entitlements": {
            "plan_code": entitlements.plan_code if entitlements else None,
            "included_modules": plan_included,
            "locked_disabled_modules": locked_disabled,
        },
    }


async def get_tenant_workspace_settings(
    tenant: TenantContext = Depends(resolve_tenant),
    _current_user: AuthenticatedUser = Depends(require_permission("tenant.settings.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns active institution & sector workspace settings, module switches, and SaaS plan boundaries."""
    row = await _ensure_workspace_settings_row(db, tenant)
    campus_count = int((await db.execute(text("SELECT COUNT(*) FROM campuses"))).scalar_one() or 1)
    entitlements, plan_included, locked_disabled = await _load_plan_module_boundaries(tenant)
    return _format_workspace_settings_response(
        row,
        tenant,
        entitlements=entitlements,
        plan_included=plan_included,
        locked_disabled=locked_disabled,
        campus_count=campus_count,
    )


async def patch_tenant_workspace_settings(
    payload: TenantWorkspaceSettingsPatchRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("tenant.settings.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Updates institution workspace settings & module toggles while enforcing SaaS plan boundaries."""
    row = await _ensure_workspace_settings_row(db, tenant)
    entitlements, plan_included, locked_disabled = await _load_plan_module_boundaries(tenant)

    sa_overrides = (
        tenant.workspace_policy_json.get("enabled_modules")
        if isinstance(tenant.workspace_policy_json, dict)
        else None
    )
    sa_overrides = sa_overrides if isinstance(sa_overrides, dict) else {}

    existing_mods = dict(row.get("enabled_modules_json") or {})
    if payload.enabled_modules_json is not None:
        for mod_key, desired_val in payload.enabled_modules_json.items():
            key = str(mod_key).strip()
            if not key:
                continue
            if bool(desired_val) and entitlements is not None:
                if not bool(sa_overrides.get(key, False)):
                    check_module_entitlement(entitlements, key)
            existing_mods[key] = bool(desired_val)

    sets: list[str] = ["updated_by = CAST(:uid AS uuid)", "updated_at = NOW()"]
    params: dict[str, Any] = {"id": row["id"], "uid": current_user.user_id}

    scalar_fields = (
        "accounting_mode",
        "equity_module_mode",
        "budget_enforcement",
        "tuition_billing_mode",
        "portal_mode",
        "ministry_license_no",
        "tax_or_treasury_id",
        "accreditation_body",
        "allow_late_fees",
        "default_grading_scale_code",
    )
    data = payload.model_dump(exclude_unset=True)
    for field_name in scalar_fields:
        if field_name in data:
            val = data[field_name]
            if isinstance(val, str):
                val = val.strip() or None
            sets.append(f"{field_name} = :{field_name}")
            params[field_name] = val

    if payload.enabled_modules_json is not None:
        sets.append("enabled_modules_json = CAST(:mods AS jsonb)")
        params["mods"] = json.dumps(existing_mods)

    updated = (
        await db.execute(
            text(
                f"""
                UPDATE institution_workspace_settings
                SET {', '.join(sets)}
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, institution_type, sector_type, accounting_mode,
                          equity_module_mode, budget_enforcement, tuition_billing_mode,
                          portal_mode, enabled_modules_json, ministry_license_no,
                          tax_or_treasury_id, accreditation_body, allow_late_fees,
                          default_grading_scale_code, updated_by::text AS updated_by,
                          updated_at
                """
            ),
            params,
        )
    ).mappings().one()
    updated_dict = dict(updated)
    await db.commit()

    # Best-effort sync back to Control Plane `tenants` + Redis cache invalidation
    try:
        effective_modules = merge_effective_enabled_modules(
            updated_dict["institution_type"],
            updated_dict["sector_type"],
            plan_modules=plan_included or None,
            workspace_modules=updated_dict.get("enabled_modules_json") or {},
            super_admin_overrides=tenant.workspace_policy_json
            if isinstance(tenant.workspace_policy_json, dict)
            else None,
        )
        policy_sync = {
            **(tenant.workspace_policy_json if isinstance(tenant.workspace_policy_json, dict) else {}),
            "accounting_mode": updated_dict["accounting_mode"],
            "equity_module_mode": updated_dict["equity_module_mode"],
            "budget_enforcement": updated_dict["budget_enforcement"],
            "tuition_billing_mode": updated_dict["tuition_billing_mode"],
            "portal_mode": updated_dict["portal_mode"],
            "allow_commercial_late_fees": bool(updated_dict["allow_late_fees"]),
            "default_grading_scale_code": updated_dict["default_grading_scale_code"],
            "enabled_modules": effective_modules,
        }
        async with ControlSessionLocal() as ctrl_db:
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenants
                    SET enabled_modules = CAST(:mods AS jsonb),
                        workspace_policy_json = CAST(:pol AS jsonb),
                        updated_at = NOW()
                    WHERE id = CAST(:tid AS uuid)
                    """
                ),
                {
                    "tid": tenant.tenant_id,
                    "mods": json.dumps(effective_modules),
                    "pol": json.dumps(policy_sync),
                },
            )
            await ctrl_db.commit()
        await invalidate_tenant_cache(tenant.slug, tenant.custom_domain)
    except Exception:
        pass

    campus_count = int((await db.execute(text("SELECT COUNT(*) FROM campuses"))).scalar_one() or 1)
    return _format_workspace_settings_response(
        updated_dict,
        tenant,
        entitlements=entitlements,
        plan_included=plan_included,
        locked_disabled=locked_disabled,
        campus_count=campus_count,
    )


# ------------------------------------------------------------------
# D. Self-Guiding Setup Readiness Endpoint (`GET /api/v1/tenant/setup-readiness`)
# ------------------------------------------------------------------
async def _safe_scalar_count(db: AsyncSession, sql: str) -> int:
    try:
        async with db.begin_nested():
            val = (await db.execute(text(sql))).scalar_one_or_none()
            return int(val or 0)
    except Exception:
        return 0


async def get_tenant_setup_readiness(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Computes live PostgreSQL setup-readiness steps strictly tailored to `institution_type`."""
    policy = get_sector_institution_policy(tenant.institution_type, tenant.institution_sector)
    inst = policy.institution_type
    sec = policy.sector_type
    is_uni = inst == "COLLEGE_UNIVERSITY"
    is_inst = inst == "TRAINING_INSTITUTE"
    is_kg = inst == "KINDERGARTEN_NURSERY"

    # 1. Branding & Official Seal
    doc_brand_ready = await _safe_scalar_count(
        db,
        """
        SELECT COUNT(*) FROM tenant_document_branding
        WHERE COALESCE(NULLIF(official_stamp_url, ''), NULLIF(principal_signature_url, ''), NULLIF(license_ministry_no, '')) IS NOT NULL
        """,
    )
    brand_logo_ready = await _safe_scalar_count(
        db,
        """
        SELECT COUNT(*) FROM school_branding_settings
        WHERE COALESCE(NULLIF(logo_light_url, ''), NULLIF(official_stamp_url, ''), NULLIF(brand_name_ar, '')) IS NOT NULL
          AND (NULLIF(logo_light_url, '') IS NOT NULL OR NULLIF(official_stamp_url, '') IS NOT NULL)
        """,
    )
    branding_count = doc_brand_ready + brand_logo_ready

    # 2. Academic Year & Semesters / Terms
    years_count = await _safe_scalar_count(db, "SELECT COUNT(*) FROM academic_years")
    terms_count = await _safe_scalar_count(db, "SELECT COUNT(*) FROM academic_terms")
    calendar_ready = years_count > 0 and terms_count > 0

    # 3. Faculties / Specializations or Grades / Programs
    if is_uni:
        faculties_count = await _safe_scalar_count(db, "SELECT COUNT(*) FROM university_faculties")
        specs_count = await _safe_scalar_count(db, "SELECT COUNT(*) FROM university_specializations")
        uni_prog_count = await _safe_scalar_count(
            db,
            "SELECT COUNT(*) FROM programs_or_grades WHERE level_type IN ('UNIVERSITY_PROGRAM', 'COLLEGE_PROGRAM')",
        )
        structure_count = faculties_count + specs_count + uni_prog_count
    else:
        structure_count = await _safe_scalar_count(db, "SELECT COUNT(*) FROM programs_or_grades")

    # 4. Tuition / Credit-Hour Fee Structures
    fee_count = await _safe_scalar_count(
        db, "SELECT COUNT(*) FROM fee_structures WHERE COALESCE(is_active, TRUE) = TRUE"
    )

    # 5. Annual Multi-Sheet Budget
    budget_count = await _safe_scalar_count(db, "SELECT COUNT(*) FROM budget_lines")

    # 6. Biometrics & Staff / HR Roster
    staff_count = await _safe_scalar_count(
        db, "SELECT COUNT(*) FROM staff_profiles WHERE COALESCE(is_active, TRUE) = TRUE"
    )
    staff_att_count = await _safe_scalar_count(db, "SELECT COUNT(*) FROM staff_attendance")

    # 7. LMS / Live & Self-Paced Courses (or Early Learning Activities for KG)
    if is_kg:
        courses_count = await _safe_scalar_count(db, "SELECT COUNT(*) FROM subjects_courses")
    else:
        lms_courses_count = await _safe_scalar_count(db, "SELECT COUNT(*) FROM lms_courses")
        live_sessions_count = await _safe_scalar_count(db, "SELECT COUNT(*) FROM lms_live_sessions")
        courses_count = lms_courses_count + live_sessions_count

    if is_uni:
        steps = [
            {
                "key": "branding_and_seal",
                "order": 1,
                "completed": branding_count > 0,
                "count": branding_count,
                "title_ar": "الهوية الجامعية والختم الرسمي وترخيص MOHE",
                "title_en": "University Branding, Official Seal & MOHE License",
                "description_ar": "ارفع شعار الجامعة والختم الرسمي وتوقيع رئيس الجامعة ورقم ترخيص التعليم العالي للشهادات الموثقة بـ QR.",
                "description_en": "Upload university logo, official seal, president/registrar signature, and MOHE license for QR transcripts.",
                "target_module": "branding",
                "recommended_pack_type": "CERT_LAYOUTS",
            },
            {
                "key": "academic_calendar",
                "order": 2,
                "completed": calendar_ready,
                "count": years_count + terms_count,
                "title_ar": "العام الجامعي والفصول الدراسية",
                "title_en": "Academic Year & Semesters",
                "description_ar": "تهيئة العام الجامعي والفصول الدراسية (الأول، الثاني، الصيفي) وتواريخها المعتمدة.",
                "description_en": "Configure active university academic year and semester periods.",
                "target_module": "academic_grades",
                "recommended_pack_type": None,
            },
            {
                "key": "academic_structure",
                "order": 3,
                "completed": structure_count > 0,
                "count": structure_count,
                "title_ar": "الكليات والتخصصات والبرامج الجامعية",
                "title_en": "Faculties, Specializations & Degree Programs",
                "description_ar": "أنشئ الكليات والتخصصات المعتمدة والساعات المطلوبة للتخرج لربط القبول والرسوم.",
                "description_en": "Define university faculties, accredited majors, and required credit hours.",
                "target_module": "university_admissions",
                "recommended_pack_type": None,
            },
            {
                "key": "fee_structures",
                "order": 4,
                "completed": fee_count > 0,
                "count": fee_count,
                "title_ar": "هياكل الرسوم الجامعية والساعات المعتمدة",
                "title_en": "Credit-Hour & Program Fee Structures",
                "description_ar": "حدد سعر الساعة المعتمدة ورسوم المختبرات والتسجيل الفصلي أو طبّق حزمة الرسوم الجامعية بنقرة واحدة.",
                "description_en": "Configure per-credit-hour tuition, labs, and semester fees or apply the University starter pack.",
                "target_module": "finance",
                "recommended_pack_type": "FEE_STRUCTURES",
            },
            {
                "key": "annual_budget",
                "order": 5,
                "completed": budget_count > 0,
                "count": budget_count,
                "title_ar": "الميزانية السنوية متعددة الصفحات والدليل المحاسبي",
                "title_en": "Annual Multi-Sheet Budget & University CoA",
                "description_ar": "أدخل بنود الميزانية التقديرية (OPEX/CAPEX) والدليل المحاسبي الجامعي (4130، المختبرات، البحث العلمي).",
                "description_en": "Set up annual OPEX/CAPEX budget lines and unified university Chart of Accounts.",
                "target_module": "budget_vs_actual",
                "recommended_pack_type": "COA",
            },
            {
                "key": "hr_and_biometrics",
                "order": 6,
                "completed": staff_count > 0,
                "count": staff_count,
                "meta_count": staff_att_count,
                "title_ar": "أعضاء هيئة التدريس والبصمة ومسير الرواتب",
                "title_en": "Faculty Roster, Biometrics & HR Payroll",
                "description_ar": "أضف أعضاء هيئة التدريس والدرجات الأكاديمية والكادر الإداري وفعّل ربط الحضور والرواتب.",
                "description_en": "Onboard faculty members with academic ranks, staff roster, and biometric attendance sync.",
                "target_module": "hr_payroll",
                "recommended_pack_type": None,
            },
            {
                "key": "lms_and_courses",
                "order": 7,
                "completed": courses_count > 0,
                "count": courses_count,
                "title_ar": "المقررات الرقمية والمحاضرات المباشرة والتعلم الذاتي",
                "title_en": "LMS, Live Lectures & Self-Paced Courses",
                "description_ar": "أنشئ أول مقرر جامعي مع فصول التعلم الذاتي أو جدول محاضرة مباشرة عبر استوديو LMS.",
                "description_en": "Publish your first university course with self-paced chapters or live lecture rooms.",
                "target_module": "online_learning",
                "recommended_pack_type": None,
            },
        ]
    elif is_inst:
        steps = [
            {
                "key": "branding_and_seal",
                "order": 1,
                "completed": branding_count > 0,
                "count": branding_count,
                "title_ar": "هوية المعهد والختم الرسمي وترخيص TVET",
                "title_en": "Institute Branding, Seal & TVET License",
                "description_ar": "ارفع شعار المعهد وختمه الرسمي وتوقيع مدير المعهد للشهادات المهنية الموثقة بـ QR.",
                "description_en": "Upload institute logo, official stamp, director signature, and TVET license.",
                "target_module": "branding",
                "recommended_pack_type": "CERT_LAYOUTS",
            },
            {
                "key": "academic_calendar",
                "order": 2,
                "completed": calendar_ready,
                "count": years_count + terms_count,
                "title_ar": "السنة التدريبية والدورات والدفعات",
                "title_en": "Training Year & Cycle Calendar",
                "description_ar": "حدّد السنة التدريبية والفترات والدفعات المفتوحة للتسجيل.",
                "description_en": "Configure active training cycles and cohort periods.",
                "target_module": "academic_grades",
                "recommended_pack_type": None,
            },
            {
                "key": "academic_structure",
                "order": 3,
                "completed": structure_count > 0,
                "count": structure_count,
                "title_ar": "البرامج والدبلومات التدريبية",
                "title_en": "Training Programs & Cohorts",
                "description_ar": "أنشئ البرامج والدورات التدريبية وقاعات التدريب.",
                "description_en": "Create training programs, tracks, and cohort rooms.",
                "target_module": "academic_grades",
                "recommended_pack_type": None,
            },
            {
                "key": "fee_structures",
                "order": 4,
                "completed": fee_count > 0,
                "count": fee_count,
                "title_ar": "تسعير الدورات التدريبية والاختبارات",
                "title_en": "Course, Cohort & Certification Fees",
                "description_ar": "اضبط رسوم الدورات واختبارات تحديد المستوى أو طبّق حزمة المعهد بنقرة واحدة.",
                "description_en": "Configure course fees and placement test pricing or apply the Institute starter pack.",
                "target_module": "finance",
                "recommended_pack_type": "FEE_STRUCTURES",
            },
            {
                "key": "annual_budget",
                "order": 5,
                "completed": budget_count > 0,
                "count": budget_count,
                "title_ar": "الميزانية السنوية والدليل المحاسبي للمعهد",
                "title_en": "Annual Budget & Institute CoA",
                "description_ar": "أدخل بنود الميزانية السنوية وإيرادات التدريب والمؤسسات (4130).",
                "description_en": "Configure annual OPEX/CAPEX budget lines and institute CoA.",
                "target_module": "budget_vs_actual",
                "recommended_pack_type": "COA",
            },
            {
                "key": "hr_and_biometrics",
                "order": 6,
                "completed": staff_count > 0,
                "count": staff_count,
                "meta_count": staff_att_count,
                "title_ar": "المدربون وكادر المعهد والبصمة والرواتب",
                "title_en": "Trainers, Staff Roster & Biometrics",
                "description_ar": "أضف المدربين المعتمدين والموظفين الإداريين لإدارة الجلسات والرواتب.",
                "description_en": "Add certified trainers and administrative staff for payroll & biometric tracking.",
                "target_module": "hr_payroll",
                "recommended_pack_type": None,
            },
            {
                "key": "lms_and_courses",
                "order": 7,
                "completed": courses_count > 0,
                "count": courses_count,
                "title_ar": "المحتوى التدريبي والجلسات المباشرة والتعلم الذاتي",
                "title_en": "Training LMS, Live & Self-Paced Courses",
                "description_ar": "أنشئ أول حقيبة تدريبية رقمية أو جلسة تدريب مباشرة للمتدربين.",
                "description_en": "Publish your first online training course or live workshop room.",
                "target_module": "online_learning",
                "recommended_pack_type": None,
            },
        ]
    elif is_kg:
        steps = [
            {
                "key": "branding_and_seal",
                "order": 1,
                "completed": branding_count > 0,
                "count": branding_count,
                "title_ar": "هوية الروضة والختم الرسمي والترخيص",
                "title_en": "Kindergarten Branding, Official Seal & License",
                "description_ar": "ارفع شعار الروضة والختم الرسمي وتوقيع مديرة الروضة لتقارير الرعاية والشهادات.",
                "description_en": "Upload kindergarten logo, stamp, and principal signature for care reports.",
                "target_module": "branding",
                "recommended_pack_type": "CERT_LAYOUTS",
            },
            {
                "key": "academic_calendar",
                "order": 2,
                "completed": calendar_ready,
                "count": years_count + terms_count,
                "title_ar": "العام الدراسي وفترات الرعاية",
                "title_en": "Academic Year & Care Terms",
                "description_ar": "تهيئة العام الدراسي وفترات الروضة والتمهيدي.",
                "description_en": "Configure active early-childhood year and terms.",
                "target_module": "academic_grades",
                "recommended_pack_type": None,
            },
            {
                "key": "academic_structure",
                "order": 3,
                "completed": structure_count > 0,
                "count": structure_count,
                "title_ar": "الفئات العمرية وقاعات الروضة",
                "title_en": "Age Groups & Kindergarten Classrooms",
                "description_ar": "أنشئ فئات الحضانة والروضة والتمهيدي وقاعاتها.",
                "description_en": "Define nursery, KG1, KG2 age groups and classrooms.",
                "target_module": "academic_grades",
                "recommended_pack_type": None,
            },
            {
                "key": "fee_structures",
                "order": 4,
                "completed": fee_count > 0,
                "count": fee_count,
                "title_ar": "باقات الاشتراكات الشهرية والرعاية",
                "title_en": "Monthly Care & Nutrition Fee Packages",
                "description_ar": "حدد باقات الاشتراك الشهري والوجبات الصحية أو طبّق حزمة الروضة بنقرة واحدة.",
                "description_en": "Configure monthly care subscriptions and meal plans or apply the KG starter pack.",
                "target_module": "finance",
                "recommended_pack_type": "FEE_STRUCTURES",
            },
            {
                "key": "annual_budget",
                "order": 5,
                "completed": budget_count > 0,
                "count": budget_count,
                "title_ar": "الميزانية السنوية والدليل المحاسبي للروضة",
                "title_en": "Annual Budget & Kindergarten CoA",
                "description_ar": "أدخل بنود الميزانية السنوية لمصروفات الرعاية والأنشطة.",
                "description_en": "Configure annual OPEX/CAPEX budget lines for nursery operations.",
                "target_module": "budget_vs_actual",
                "recommended_pack_type": "COA",
            },
            {
                "key": "hr_and_biometrics",
                "order": 6,
                "completed": staff_count > 0,
                "count": staff_count,
                "meta_count": staff_att_count,
                "title_ar": "المربيات وكادر الرعاية والبصمة والرواتب",
                "title_en": "Educators, Care Staff & Biometrics",
                "description_ar": "أضف المعلمات والمربيات وكادر الروضة لإدارة الحضور والرواتب.",
                "description_en": "Onboard educators and care supervisors with attendance and payroll tracking.",
                "target_module": "hr_payroll",
                "recommended_pack_type": None,
            },
            {
                "key": "lms_and_courses",
                "order": 7,
                "completed": courses_count > 0,
                "count": courses_count,
                "title_ar": "الأنشطة التعليمية وبرامج الطفولة المبكرة",
                "title_en": "Early Childhood Activities & Programs",
                "description_ar": "أضف الأنشطة التعليمية وبرامج الطفولة المبكرة اليومية.",
                "description_en": "Configure early-learning activities and daily developmental programs.",
                "target_module": "curricula",
                "recommended_pack_type": None,
            },
        ]
    else:
        # K12_SCHOOL & MULTI_CAMPUS_GROUP
        steps = [
            {
                "key": "branding_and_seal",
                "order": 1,
                "completed": branding_count > 0,
                "count": branding_count,
                "title_ar": "الهوية المدرسية والختم الرسمي وترخيص MOE",
                "title_en": "School Branding, Official Seal & MOE License",
                "description_ar": "ارفع الشعار والختم الرسمي وتوقيع المدير ورقم الترخيص الوزاري للشهادات والفواتير.",
                "description_en": "Upload logo, official stamp, principal signature, and MOE license for QR documents.",
                "target_module": "branding",
                "recommended_pack_type": "CERT_LAYOUTS",
            },
            {
                "key": "academic_calendar",
                "order": 2,
                "completed": calendar_ready,
                "count": years_count + terms_count,
                "title_ar": "العام الدراسي والفصول الدراسية",
                "title_en": "Academic Year & Terms",
                "description_ar": "تهيئة العام الدراسي والفصول الدراسية النشطة وتواريخها.",
                "description_en": "Configure active academic year and school terms.",
                "target_module": "academic_grades",
                "recommended_pack_type": None,
            },
            {
                "key": "academic_structure",
                "order": 3,
                "completed": structure_count > 0,
                "count": structure_count,
                "title_ar": "المراحل والصفوف والشعب الدراسية",
                "title_en": "Stages, Grades & Sections",
                "description_ar": "أنشئ المراحل التعليمية والصفوف الدراسية والشعب لبدء التسجيل.",
                "description_en": "Define stages, K-12 grades, and classroom sections.",
                "target_module": "academic_grades",
                "recommended_pack_type": None,
            },
            {
                "key": "fee_structures",
                "order": 4,
                "completed": fee_count > 0,
                "count": fee_count,
                "title_ar": "هياكل الرسوم الدراسية والأقساط",
                "title_en": "Grade Tuition & Fee Structures",
                "description_ar": "حدّد مكونات الرسوم لكل صف أو طبّق حزمة الرسوم القياسية بنقرة واحدة.",
                "description_en": "Configure per-grade tuition fees or apply the K-12 starter fee pack.",
                "target_module": "finance",
                "recommended_pack_type": "FEE_STRUCTURES",
            },
            {
                "key": "annual_budget",
                "order": 5,
                "completed": budget_count > 0,
                "count": budget_count,
                "title_ar": "الميزانية السنوية متعددة الصفحات والدليل المحاسبي",
                "title_en": "Annual Multi-Sheet Budget & Chart of Accounts",
                "description_ar": "أدخل بنود الميزانية السنوية (OPEX/CAPEX) لمتابعة الانحرافات والمصروفات.",
                "description_en": "Configure annual OPEX/CAPEX budget lines and standardized Chart of Accounts.",
                "target_module": "budget_vs_actual",
                "recommended_pack_type": "COA",
            },
            {
                "key": "hr_and_biometrics",
                "order": 6,
                "completed": staff_count > 0,
                "count": staff_count,
                "meta_count": staff_att_count,
                "title_ar": "كادر المعلمين والموظفين والبصمة والرواتب",
                "title_en": "Teachers, Staff Roster & Biometrics",
                "description_ar": "أضف المعلمين والموظفين وفعّل حضور البصمة ومسير الرواتب الشهري.",
                "description_en": "Onboard teachers and staff with biometric attendance and payroll runs.",
                "target_module": "hr_payroll",
                "recommended_pack_type": None,
            },
            {
                "key": "lms_and_courses",
                "order": 7,
                "completed": courses_count > 0,
                "count": courses_count,
                "title_ar": "التعليم الإلكتروني والفصول المباشرة والتعلم الذاتي",
                "title_en": "LMS, Live Classrooms & Self-Paced Courses",
                "description_ar": "أنشئ أول مقرر إلكتروني أو فصل افتراضي مباشر عبر استوديو LMS.",
                "description_en": "Publish your first digital course or live classroom via LMS Studio.",
                "target_module": "online_learning",
                "recommended_pack_type": None,
            },
        ]

    completed_steps = sum(1 for s in steps if s["completed"])
    total_steps = len(steps)
    overall_readiness_pct = int(round((completed_steps / total_steps) * 100)) if total_steps else 100

    return {
        "tenant_id": tenant.tenant_id,
        "slug": tenant.slug,
        "institution_type": inst,
        "sector_type": sec,
        "overall_readiness_pct": overall_readiness_pct,
        "completed_steps": completed_steps,
        "total_steps": total_steps,
        "steps": steps,
    }
