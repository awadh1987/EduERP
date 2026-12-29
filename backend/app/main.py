"""School ERP Multi-Tenant FastAPI Application Entrypoint."""
from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.billing_gate import billing_gate_http_middleware
from app.core.sector_rules import (
    get_sector_institution_policy,
    merge_effective_enabled_modules,
)
from app.core.tenancy import (
    TenantContext,
    dispose_all_engines,
    resolve_tenant,
    settings,
    validate_production_secrets,
)
from app.modules.academic_hr_payroll.academic_hr_payroll_router import (
    academic_hr_payroll_router,
)
from app.modules.academics.attendance_matrix_router import attendance_matrix_router
from app.modules.academics.router import academics_router
from app.modules.admin_cms.external_db_and_domains_router import external_db_router
from app.modules.admin_cms.landing_motion_router import landing_motion_router
from app.modules.admin_cms.super_admin_and_cms_router import (
    cms_router,
    public_directory_router,
    super_admin_ops_router,
    super_admin_router,
)
from app.modules.ai.router import ai_router, super_admin_ai_router
from app.modules.approvals.router import approvals_router
from app.modules.assets_maintenance.assets_maintenance_router import (
    assets_maintenance_router,
)
from app.modules.attendance.router import attendance_router
from app.modules.auth.router import auth_router
from app.modules.backups.backup_router import (
    school_backup_router,
    super_admin_backup_router,
    super_admin_backup_v1_router,
)
from app.modules.billing.router import (
    super_admin_billing_router,
    tenant_billing_router,
)
from app.modules.biometrics.router import biometrics_router
from app.modules.branding.branding_router import branding_router, platform_branding_router
from app.modules.campus_life.router import campus_life_router
from app.modules.campus_services.campus_services_router import campus_services_router
from app.modules.cefr.router import cefr_router
from app.modules.clearance_release.clearance_release_router import (
    clearance_release_router,
    public_verify_document_router,
)
from app.modules.communications.communications_service import (
    comms_router,
    super_admin_notifications_router,
    super_admin_notifications_v1_router,
)
from app.modules.credentials.router import credentials_router, public_credentials_router
from app.modules.curricula.router import curricula_router
from app.modules.documents.batch_router import batch_documents_router
from app.modules.documents.bulk_router import bulk_documents_router
from app.modules.documents.router import documents_router
from app.modules.documents.vault_router import (
    portal_documents_router,
    super_admin_template_packs_router,
    vault_router,
)
from app.modules.facilities_security.facilities_security_router import (
    facilities_security_router,
)
from app.modules.finance.cash_bank_router import cash_bank_router
from app.modules.finance.core_accounting_router import core_accounting_router
from app.modules.finance.budget_workbench_router import budget_workbench_router
from app.modules.finance.router import finance_router
from app.modules.finance.subledgers_router import subledgers_router
from app.modules.finance.tuition_router import tuition_router
from app.modules.governance.tenant_settings_router import tenant_settings_router
from app.modules.higher_ed.router import higher_ed_router
from app.modules.hr.biometric_payroll_router import biometric_payroll_router
from app.modules.hr.router import hr_router
from app.modules.library.router import library_router
from app.modules.lms.router import lms_router
from app.modules.media.media_pipeline_router import media_pipeline_router
from app.modules.ministry_integration.router import (
    ministry_gateway_router,
    ministry_integration_router,
    super_admin_ministry_router,
)
from app.modules.onboarding.router import (
    get_tenant_setup_readiness,
    get_tenant_workspace_settings,
    patch_tenant_workspace_settings,
    public_onboarding_router,
    tenant_infrastructure_router,
)
from app.modules.operations.analytics_router import analytics_router
from app.modules.operations.router import operations_router
from app.modules.payments.router import (
    finance_payment_gateways_router,
    hr_payouts_router,
    public_payment_webhooks_router,
    saas_billing_checkout_router,
    super_admin_payment_gateways_router,
)
from app.modules.payments.payment_methods_router import (
    portal_payments_router,
    tenant_payment_methods_router,
)
from app.modules.releases.client_releases_router import (
    public_client_releases_router,
    super_admin_client_releases_router,
)
from app.modules.remote_exams.router import remote_exams_router
from app.modules.sis.router import sis_router
from app.modules.sync.cloud_sync_router import cloud_sync_router, edge_node_lease_router
from app.modules.teams.router import teams_router
from app.modules.timetabling_exams.timetabling_exams_router import (
    timetabling_exams_router,
)
from app.modules.users.router import users_router

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ALLOWED_ORIGINS", "http://localhost:3000,https://erpdomain.com"
    ).split(",")
    if origin.strip()
]
ALLOW_CREDENTIALS = "*" not in ALLOWED_ORIGINS
ALLOW_ORIGIN_REGEX = (
    rf"^https://([a-z0-9-]+\.)?{re.escape(settings.BASE_DOMAIN)}$"
    if settings.BASE_DOMAIN
    else None
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_production_secrets()
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    yield
    await dispose_all_engines()


_EXPOSE_DOCS = (
    os.getenv("APP_ENV", settings.APP_ENV).strip().lower() not in {"production", "prod"}
    or os.getenv("ENABLE_OPENAPI_DOCS", "false").strip().lower() in {"1", "true", "yes"}
)

app = FastAPI(
    title="EduERP Multi-Tenant School & University Platform",
    version="1.0.0",
    description=(
        "Database-per-tenant Education ERP API serving Control Plane governance "
        "and isolated school/university data planes with Arabic RTL & English LTR support."
    ),
    docs_url="/docs" if _EXPOSE_DOCS else None,
    redoc_url="/redoc" if _EXPOSE_DOCS else None,
    openapi_url="/openapi.json" if _EXPOSE_DOCS else None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=ALLOW_ORIGIN_REGEX,
    allow_credentials=ALLOW_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "X-TTS-Provider",
        "X-TTS-Voice",
        "X-TTS-Cache",
        "X-TTS-Dialect",
        "X-TTS-PII-Redacted",
        "X-Content-Language",
    ],
)


@app.middleware("http")
async def negotiate_locale_middleware(request: Request, call_next):
    accept_lang = (request.headers.get("Accept-Language") or "ar").lower()
    request.state.locale = "en" if accept_lang.startswith("en") else "ar"
    response = await call_next(request)
    response.headers["X-Content-Language"] = request.state.locale
    return response


@app.middleware("http")
async def enforce_saas_billing_gates_middleware(request: Request, call_next):
    return await billing_gate_http_middleware(request, call_next)


from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

PUBLIC_MEDIA_CATEGORIES: frozenset[str] = frozenset(
    {
        "branding",
        "landing",
        "avatars",
        "releases",
        "cms",
        "curricula",
        "cefr_audio",
        "lms_audio",
    }
)
PRIVATE_MEDIA_CATEGORIES: frozenset[str] = frozenset(
    {
        "dossiers",
        "receipts",
        "slips",
        "payment_proofs",
        "payment-proofs",
        "vault",
        "exam_answers",
        "exams",
        "submissions",
        "report_cards",
        "transcripts",
        "documents",
        "admissions",
        "private",
        "backups",
        "exports",
    }
)


class ConfinedPublicMediaStaticFiles(StaticFiles):
    """Serves strictly allowlisted public media categories with sandbox CSP headers (SCH-CRIT-005)."""

    async def get_response(self, path: str, scope) -> Response:
        normalized = (path or "").replace("\\", "/").lstrip("/")
        if "\x00" in normalized:
            raise StarletteHTTPException(status_code=403, detail="Forbidden media path.")
        parts = [p for p in normalized.split("/") if p]
        if any(p == ".." or p.startswith(".") for p in parts):
            raise StarletteHTTPException(status_code=403, detail="Forbidden media path.")

        # Expect /{scope}/{category}/... (e.g. alwaha/branding/logo.png or platform/releases/app.exe)
        if len(parts) < 2:
            raise StarletteHTTPException(status_code=403, detail="Forbidden media path.")
        category = parts[1].lower()
        if category in PRIVATE_MEDIA_CATEGORIES or category not in PUBLIC_MEDIA_CATEGORIES:
            raise StarletteHTTPException(
                status_code=403,
                detail="Access to private media requires authenticated download.",
            )

        resp = await super().get_response(path, scope)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none';"
        return resp


# Serve strictly public media categories when running in dev or Campus Edge mode
if MEDIA_ROOT.exists() or os.getenv("MOUNT_LOCAL_MEDIA", "true").lower() == "true":
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    app.mount("/media", ConfinedPublicMediaStaticFiles(directory=str(MEDIA_ROOT)), name="media")


# ------------------------------------------------------------------
# Core Platform Health & Pre-Login Tenant Bootstrap
# ------------------------------------------------------------------
@app.api_route("/health", methods=["GET", "HEAD"], tags=["System"])
@app.api_route("/healthz", methods=["GET", "HEAD"], tags=["System"])
async def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "edge_mode": settings.EDGE_MODE,
        "base_domain": settings.BASE_DOMAIN,
    }


@app.get("/api/v1/tenant/bootstrap", tags=["Tenant Discovery"])
async def tenant_bootstrap(
    tenant: TenantContext = Depends(resolve_tenant),
) -> JSONResponse:
    """Unauthenticated pre-login bootstrap returning branding, locale, full 2D policy, and enabled modules."""
    canonical_policy = get_sector_institution_policy(
        tenant.institution_type, tenant.institution_sector
    )
    overrides = tenant.workspace_policy_json if isinstance(tenant.workspace_policy_json, dict) else {}
    effective_modules = merge_effective_enabled_modules(
        tenant.institution_type,
        tenant.institution_sector,
        workspace_modules=tenant.enabled_modules if isinstance(tenant.enabled_modules, dict) else None,
        super_admin_overrides=overrides,
    )
    effective_policy = canonical_policy.to_dict()
    for field_key in (
        "accounting_mode",
        "equity_module_mode",
        "budget_enforcement",
        "tuition_billing_mode",
        "portal_mode",
        "allow_commercial_late_fees",
        "default_grading_scale_code",
    ):
        if field_key in overrides and overrides[field_key] is not None:
            effective_policy[field_key] = overrides[field_key]
    if "allow_late_fees" in overrides and overrides["allow_late_fees"] is not None:
        effective_policy["allow_commercial_late_fees"] = bool(overrides["allow_late_fees"])
    effective_policy["enabled_modules"] = effective_modules

    branding_cfg = dict(tenant.branding_config or {})
    brand_name_ar = branding_cfg.get("brand_name_ar") or tenant.name_ar or tenant.slug
    brand_name_en = (
        branding_cfg.get("brand_name_en")
        or tenant.name_en
        or tenant.slug.replace("-", " ").title()
    )
    branding_cfg.setdefault("brand_name_ar", brand_name_ar)
    branding_cfg.setdefault("brand_name_en", brand_name_en)

    return JSONResponse(
        content={
            "tenant_id": tenant.tenant_id,
            "slug": tenant.slug,
            "custom_domain": tenant.custom_domain,
            "name_ar": tenant.name_ar or brand_name_ar,
            "name_en": tenant.name_en or brand_name_en,
            "brand_name_ar": brand_name_ar,
            "brand_name_en": brand_name_en,
            "institution_type": canonical_policy.institution_type,
            "institution_sector": canonical_policy.sector_type,
            "sector_type": canonical_policy.sector_type,
            "default_locale": tenant.default_locale,
            "currency_code": tenant.currency_code,
            "enabled_modules": effective_modules,
            "policy": effective_policy,
            "branding_config": branding_cfg,
            "hide_platform_branding": tenant.hide_platform_branding,
        }
    )


app.add_api_route(
    "/api/v1/tenant/workspace-settings",
    get_tenant_workspace_settings,
    methods=["GET"],
    tags=["Tenant Workspace Policy"],
)
app.add_api_route(
    "/api/v1/tenant/workspace-settings",
    patch_tenant_workspace_settings,
    methods=["PATCH"],
    tags=["Tenant Workspace Policy"],
)
app.add_api_route(
    "/api/v1/tenant/setup-readiness",
    get_tenant_setup_readiness,
    methods=["GET"],
    tags=["Tenant Workspace Policy"],
)


# ------------------------------------------------------------------
# Registered Routers (Phases 1–5 + E1–E5: Control, Auth/SIS, Academics, AI, Finance/HR/Ops, Sync)
# ------------------------------------------------------------------
app.include_router(platform_branding_router)
app.include_router(branding_router)
app.include_router(comms_router)
app.include_router(super_admin_notifications_router)
app.include_router(super_admin_notifications_v1_router)
app.include_router(super_admin_router)
app.include_router(super_admin_ops_router)
app.include_router(public_directory_router)
app.include_router(super_admin_billing_router)
app.include_router(super_admin_payment_gateways_router)
app.include_router(tenant_billing_router)
app.include_router(saas_billing_checkout_router)
app.include_router(public_payment_webhooks_router)
app.include_router(tenant_payment_methods_router)
app.include_router(portal_payments_router)
app.include_router(public_onboarding_router)
app.include_router(tenant_infrastructure_router)
app.include_router(external_db_router)
app.include_router(cms_router)
app.include_router(landing_motion_router)
app.include_router(school_backup_router)
app.include_router(super_admin_backup_router)
app.include_router(super_admin_backup_v1_router)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(sis_router)
app.include_router(academics_router)
app.include_router(attendance_matrix_router)
app.include_router(higher_ed_router)
app.include_router(credentials_router)
app.include_router(public_credentials_router)
app.include_router(cefr_router)
app.include_router(teams_router)
app.include_router(curricula_router)
app.include_router(remote_exams_router)
app.include_router(attendance_router)
app.include_router(biometrics_router)
app.include_router(lms_router)
app.include_router(documents_router)
app.include_router(bulk_documents_router)
app.include_router(batch_documents_router)
app.include_router(vault_router)
app.include_router(portal_documents_router)
app.include_router(super_admin_template_packs_router)
app.include_router(media_pipeline_router)
app.include_router(budget_workbench_router)
app.include_router(finance_router)
app.include_router(finance_payment_gateways_router)
app.include_router(subledgers_router)
app.include_router(tuition_router)
app.include_router(cash_bank_router)
app.include_router(core_accounting_router)
app.include_router(hr_router)
app.include_router(biometric_payroll_router)
app.include_router(hr_payouts_router)
app.include_router(library_router)
app.include_router(campus_life_router)
app.include_router(operations_router)
app.include_router(analytics_router)
app.include_router(ai_router)
app.include_router(super_admin_ai_router)
app.include_router(approvals_router)
app.include_router(cloud_sync_router)
app.include_router(edge_node_lease_router)
app.include_router(super_admin_client_releases_router)
app.include_router(public_client_releases_router)
app.include_router(tenant_settings_router)
app.include_router(facilities_security_router)
app.include_router(timetabling_exams_router)
app.include_router(clearance_release_router)
app.include_router(public_verify_document_router)
app.include_router(campus_services_router)
app.include_router(academic_hr_payroll_router)
app.include_router(assets_maintenance_router)
app.include_router(ministry_integration_router)
app.include_router(ministry_gateway_router)
app.include_router(super_admin_ministry_router)
