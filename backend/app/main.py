"""School ERP Multi-Tenant FastAPI Application Entrypoint."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.tenancy import (
    TenantContext,
    dispose_all_engines,
    resolve_tenant,
    settings,
)
from app.modules.academics.router import academics_router
from app.modules.admin_cms.super_admin_and_cms_router import (
    cms_router,
    super_admin_router,
)
from app.modules.attendance.router import attendance_router
from app.modules.auth.router import auth_router
from app.modules.backups.backup_router import (
    school_backup_router,
    super_admin_backup_router,
)
from app.modules.branding.branding_router import branding_router
from app.modules.communications.communications_service import comms_router
from app.modules.finance.router import finance_router
from app.modules.hr.router import hr_router
from app.modules.lms.router import lms_router
from app.modules.operations.router import operations_router
from app.modules.sis.router import sis_router
from app.modules.sync.cloud_sync_router import cloud_sync_router

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ALLOWED_ORIGINS", "http://localhost:3000,https://erpdomain.com"
    ).split(",")
    if origin.strip()
]
ALLOW_CREDENTIALS = "*" not in ALLOWED_ORIGINS


@asynccontextmanager
async def lifespan(_app: FastAPI):
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    yield
    await dispose_all_engines()


app = FastAPI(
    title="EduERP Multi-Tenant School & University Platform",
    version="1.0.0",
    description=(
        "Database-per-tenant Education ERP API serving Control Plane governance "
        "and isolated school/university data planes with Arabic RTL & English LTR support."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=ALLOW_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def negotiate_locale_middleware(request: Request, call_next):
    accept_lang = (request.headers.get("Accept-Language") or "ar").lower()
    request.state.locale = "en" if accept_lang.startswith("en") else "ar"
    response = await call_next(request)
    response.headers["X-Content-Language"] = request.state.locale
    return response


# Serve local media directory when running in dev or Campus Edge mode
if MEDIA_ROOT.exists() or os.getenv("MOUNT_LOCAL_MEDIA", "true").lower() == "true":
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    app.mount("/media", StaticFiles(directory=str(MEDIA_ROOT)), name="media")


# ------------------------------------------------------------------
# Core Platform Health & Pre-Login Tenant Bootstrap
# ------------------------------------------------------------------
@app.get("/health", tags=["System"])
@app.get("/healthz", tags=["System"])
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
    """Unauthenticated pre-login bootstrap returning branding, locale, and enabled modules."""
    return JSONResponse(
        content={
            "tenant_id": tenant.tenant_id,
            "slug": tenant.slug,
            "custom_domain": tenant.custom_domain,
            "institution_type": tenant.institution_type,
            "institution_sector": tenant.institution_sector,
            "default_locale": tenant.default_locale,
            "currency_code": tenant.currency_code,
            "enabled_modules": tenant.enabled_modules,
            "branding_config": tenant.branding_config,
            "hide_platform_branding": tenant.hide_platform_branding,
        }
    )


# ------------------------------------------------------------------
# Registered Routers (Phases 1–5: Control, Auth/SIS, Academics, Finance/HR/Ops, Sync)
# ------------------------------------------------------------------
app.include_router(branding_router)
app.include_router(comms_router)
app.include_router(super_admin_router)
app.include_router(cms_router)
app.include_router(school_backup_router)
app.include_router(super_admin_backup_router)
app.include_router(auth_router)
app.include_router(sis_router)
app.include_router(academics_router)
app.include_router(attendance_router)
app.include_router(lms_router)
app.include_router(finance_router)
app.include_router(hr_router)
app.include_router(operations_router)
app.include_router(cloud_sync_router)
