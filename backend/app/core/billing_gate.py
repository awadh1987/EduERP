"""Automated SaaS Billing Gate Middleware, Seat Quotas & Infrastructure Feature Gates (Phase E10.1).

Enforces per-tenant commercial entitlements across School Education Cloud (سحابة التعليم المدرسي):
  1. Seat Gates: blocks adding active students or teachers when `active_count >= plan_limit`
     (unless `allow_overage_billing` is enabled on the plan), returning HTTP 402 Payment Required
     with structured bilingual (Arabic/English) upgrade guidance.
  2. Module & Infrastructure Feature Gates: gates `enabled_modules`, `allow_external_db`,
     `allow_custom_domain`, `hide_platform_branding`, `storage_quota_mb`, and `ai_token_quota`.
  3. Grace-Period Read-Only Mode (`READ_ONLY_GRACE`): allows GET/HEAD/OPTIONS, data exports,
     and billing/payment endpoints while blocking mutating ERP writes (POST/PUT/PATCH/DELETE)
     with HTTP 402 Payment Required.
  4. Non-Lockout Guarantee: NEVER blocks `/super-admin`, `/control/v1`, `/api/v1/super-admin`,
     or tenant billing/payment endpoints (`/api/v1/billing/*`, `/billing/*`) so schools can
     always settle overdue invoices and restore service.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Final

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import (
    ControlSessionLocal,
    extract_host_lookup,
    redis_client,
    settings,
)

logger = logging.getLogger("eduerp.billing_gate")

BILLING_CACHE_TTL_SECONDS: Final[int] = 60
MUTATING_HTTP_METHODS: Final[frozenset[str]] = frozenset({"POST", "PUT", "PATCH", "DELETE"})
READ_HTTP_METHODS: Final[frozenset[str]] = frozenset({"GET", "HEAD", "OPTIONS"})

# Routes that MUST NEVER be blocked by tenant subscription billing gates
EXEMPT_PATH_PREFIXES: Final[tuple[str, ...]] = (
    "/super-admin",
    "/control/v1",
    "/api/v1/super-admin",
    "/api/v1/billing",
    "/billing",
    "/api/v1/platform",
    "/api/v1/tenant/bootstrap",
    "/api/v1/branding/public",
    "/api/v1/branding/manifest.webmanifest",
    "/api/v1/public/cms",
    "/api/v1/public/institutions",
    "/api/v1/public/onboarding",
    "/api/v1/public/client-releases",
    "/api/v1/edge-node/renew-lease",
    "/api/v1/higher-ed/public",
    "/api/v1/public/credentials",
    "/api/v1/public/verify-document",
    "/api/v1/ministry-gateway",
    "/api/v1/teams/public",
    "/api/v1/webhooks/saas-payments",
    "/api/v1/webhooks/tenant-payments",
    "/api/v1/biometrics/webhook/punches",
    "/api/v1/biometrics/iclock/cdata",
    "/api/v1/auth/login",
    "/api/v1/auth/complete-first-login-password",
    "/api/v1/auth/discover-login",
    "/api/v1/auth/handoff/exchange",
    "/api/v1/auth/refresh",
    "/api/v1/auth/logout",
    "/api/v1/auth/me",
    "/api/v1/auth/password",
    "/health",
    "/healthz",
    "/manifest.webmanifest",
    "/media",
    "/docs",
    "/openapi.json",
    "/redoc",
)

# Substrings identifying data-export endpoints permitted even during READ_ONLY_GRACE
EXPORT_PATH_MARKERS: Final[tuple[str, ...]] = (
    "/export",
    "/exports",
    "/download",
    "/backups",
    "-pdf",
    "/pdf",
    "/transcript",
    "/report-card",
    "/receipt",
)

# Maps tenant API path prefixes to `saas_plans.included_modules_json` keys
PATH_MODULE_MAP: Final[tuple[tuple[str, str], ...]] = (
    ("/api/v1/lms", "lms"),
    ("/api/v1/remote-exams", "remote_exams"),
    ("/api/v1/ai", "ai"),
    ("/api/v1/library", "library"),
    ("/api/v1/campus-life", "campus_life"),
    ("/api/v1/operations/transport", "transport"),
    ("/api/v1/operations/inventory", "inventory"),
    ("/api/v1/sync", "edge_sync"),
)

INFRA_FEATURE_LABELS: Final[dict[str, tuple[str, str]]] = {
    "allow_external_db": (
        "Dedicated External PostgreSQL Database",
        "ربط قاعدة بيانات PostgreSQL خارجية مستقلة",
    ),
    "allow_custom_domain": (
        "Custom School Domain & On-Demand TLS",
        "النطاق المخصص للمدرسة وشهادة TLS التلقائية",
    ),
    "hide_platform_branding": (
        "White-Label Platform Branding Removal",
        "إخفاء العلامة التجارية للمنصة (العلامة البيضاء)",
    ),
}


@dataclass(slots=True)
class SubscriptionEntitlements:
    tenant_id: str
    subscription_id: str | None
    plan_id: str | None
    plan_code: str
    plan_name_en: str
    plan_name_ar: str
    status: str  # TRIALING | ACTIVE | PAST_DUE | READ_ONLY_GRACE | SUSPENDED | CANCELLED
    billing_cycle: str = "MONTHLY"
    currency_code: str = "USD"
    included_students: int = 250
    included_teachers: int = 25
    allow_overage_billing: bool = False
    price_per_student: float = 0.0
    price_per_teacher: float = 0.0
    storage_quota_mb: int = 5120
    ai_token_quota: int = 0
    included_modules: dict[str, bool] = field(default_factory=dict)
    allow_external_db: bool = False
    allow_custom_domain: bool = False
    hide_platform_branding: bool = False
    sector_scope: str = "BOTH"
    current_period_start: str | None = None
    current_period_end: str | None = None
    grace_ends_at: str | None = None
    auto_renew: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _as_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def _iso_or_none(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def resolve_effective_entitlements(
    *,
    tenant_id: str,
    plan: dict[str, Any],
    subscription: dict[str, Any],
) -> SubscriptionEntitlements:
    """Merges `saas_plans` baseline entitlements with `tenant_subscriptions.custom_overrides_json`."""
    overrides = _as_dict(subscription.get("custom_overrides_json"))
    base_modules = {
        str(k): bool(v) for k, v in _as_dict(plan.get("included_modules_json")).items()
    }
    override_modules = _as_dict(overrides.get("included_modules") or overrides.get("included_modules_json"))
    for k, v in override_modules.items():
        base_modules[str(k)] = bool(v)

    def _pick(key: str, default: Any) -> Any:
        if key in overrides and overrides[key] is not None:
            return overrides[key]
        if key in plan and plan[key] is not None:
            return plan[key]
        return default

    price_per_student = float(Decimal(str(_pick("price_per_student", 0))))
    price_per_teacher = float(Decimal(str(_pick("price_per_teacher", 0))))
    allow_overage_raw = overrides.get("allow_overage_billing", plan.get("allow_overage_billing"))
    if allow_overage_raw is None:
        allow_overage = price_per_student > 0 or price_per_teacher > 0
    else:
        allow_overage = bool(allow_overage_raw)

    return SubscriptionEntitlements(
        tenant_id=str(tenant_id),
        subscription_id=str(subscription["id"]) if subscription.get("id") else None,
        plan_id=str(plan["id"]) if plan.get("id") else None,
        plan_code=str(plan.get("code") or subscription.get("plan_code") or "STARTER").upper(),
        plan_name_en=str(plan.get("name_en") or "Standard Plan"),
        plan_name_ar=str(plan.get("name_ar") or "الباقة القياسية"),
        status=str(subscription.get("status") or "ACTIVE").upper(),
        billing_cycle=str(plan.get("billing_cycle") or "MONTHLY").upper(),
        currency_code=str(plan.get("currency_code") or "USD").upper(),
        included_students=max(0, int(_pick("included_students", 250))),
        included_teachers=max(0, int(_pick("included_teachers", 25))),
        allow_overage_billing=allow_overage,
        price_per_student=price_per_student,
        price_per_teacher=price_per_teacher,
        storage_quota_mb=max(256, int(_pick("storage_quota_mb", 5120))),
        ai_token_quota=max(0, int(_pick("ai_token_quota", 0))),
        included_modules=base_modules,
        allow_external_db=bool(_pick("allow_external_db", False)),
        allow_custom_domain=bool(_pick("allow_custom_domain", False)),
        hide_platform_branding=bool(_pick("hide_platform_branding", False)),
        sector_scope=str(_pick("sector_scope", "BOTH")).upper(),
        current_period_start=_iso_or_none(subscription.get("current_period_start")),
        current_period_end=_iso_or_none(subscription.get("current_period_end")),
        grace_ends_at=_iso_or_none(subscription.get("grace_ends_at")),
        auto_renew=bool(subscription.get("auto_renew", True)),
    )


# ------------------------------------------------------------------
# Structured Bilingual 402 Payment Required Payload
# ------------------------------------------------------------------
def build_billing_gate_402_payload(
    *,
    error_code: str,
    message_en: str,
    message_ar: str,
    upgrade_guidance_en: str,
    upgrade_guidance_ar: str,
    entitlements: SubscriptionEntitlements | None = None,
    metric: str | None = None,
    current_usage: int | float | None = None,
    limit: int | float | None = None,
    feature: str | None = None,
) -> dict[str, Any]:
    return {
        "error_code": error_code,
        "status_code": status.HTTP_402_PAYMENT_REQUIRED,
        "message_en": message_en,
        "message_ar": message_ar,
        "upgrade_guidance_en": upgrade_guidance_en,
        "upgrade_guidance_ar": upgrade_guidance_ar,
        "upgrade_url": "/billing",
        "plan_code": entitlements.plan_code if entitlements else None,
        "subscription_status": entitlements.status if entitlements else None,
        "grace_ends_at": entitlements.grace_ends_at if entitlements else None,
        "metric": metric,
        "current_usage": current_usage,
        "limit": limit,
        "feature": feature,
    }


def raise_billing_gate_402(**kwargs: Any) -> None:
    payload = build_billing_gate_402_payload(**kwargs)
    raise HTTPException(
        status_code=status.HTTP_402_PAYMENT_REQUIRED,
        detail=payload,
    )


# ------------------------------------------------------------------
# Route Classification Helpers
# ------------------------------------------------------------------
def is_billing_gate_exempt_path(path: str, method: str = "GET") -> bool:
    """Returns True for platform super-admin, tenant billing, auth, health, and public bootstrap paths."""
    norm_path = (path or "/").strip().lower()
    if method.strip().upper() == "OPTIONS":
        return True
    for prefix in EXEMPT_PATH_PREFIXES:
        if norm_path == prefix or norm_path.startswith(f"{prefix}/"):
            return True
    return False


def is_data_export_request(path: str, method: str = "GET") -> bool:
    """Returns True when a request targets a read or explicit data-export / backup / PDF download."""
    norm_method = (method or "GET").strip().upper()
    norm_path = (path or "/").strip().lower()
    if norm_method in READ_HTTP_METHODS:
        return True
    return any(marker in norm_path for marker in EXPORT_PATH_MARKERS)


def resolve_module_for_path(path: str) -> str | None:
    """Maps a tenant API path to its SaaS plan module key, or None if core/unmapped."""
    norm_path = (path or "/").strip().lower()
    for prefix, module_key in PATH_MODULE_MAP:
        if norm_path == prefix or norm_path.startswith(f"{prefix}/"):
            return module_key
    return None


# ------------------------------------------------------------------
# Pure Gate Evaluators (Unit-Testable Without Live DB)
# ------------------------------------------------------------------
def check_student_seat_gate(
    entitlements: SubscriptionEntitlements,
    active_students_count: int,
    *,
    adding: int = 1,
) -> dict[str, Any]:
    """Blocks creating new active students at or above plan seat limit unless overage billing is enabled."""
    current = max(0, int(active_students_count))
    delta = max(1, int(adding))
    projected = current + delta
    limit = entitlements.included_students

    if projected > limit and not entitlements.allow_overage_billing:
        raise_billing_gate_402(
            error_code="STUDENT_SEAT_LIMIT_EXCEEDED",
            message_en=(
                f"Active student seat limit reached ({current}/{limit}) on plan {entitlements.plan_code}."
            ),
            message_ar=(
                f"تم الوصول إلى الحد الأقصى لمقاعد الطلاب النشطين ({current}/{limit}) في الباقة {entitlements.plan_code}."
            ),
            upgrade_guidance_en=(
                "Upgrade your School Education Cloud plan or enable metered student overage billing in /billing."
            ),
            upgrade_guidance_ar=(
                "يرجى ترقية باقة سحابة التعليم المدرسي أو تفعيل فوترة المقاعد الإضافية من صفحة الفوترة /billing."
            ),
            entitlements=entitlements,
            metric="active_students",
            current_usage=current,
            limit=limit,
        )

    overage_seats = max(0, projected - limit)
    return {
        "allowed": True,
        "metric": "active_students",
        "current_usage": current,
        "projected_usage": projected,
        "limit": limit,
        "overage_billable": overage_seats > 0 and entitlements.allow_overage_billing,
        "overage_seats": overage_seats,
    }


def check_teacher_seat_gate(
    entitlements: SubscriptionEntitlements,
    active_teachers_count: int,
    *,
    adding: int = 1,
) -> dict[str, Any]:
    """Blocks creating new active teachers/staff at or above plan limit unless overage billing is enabled."""
    current = max(0, int(active_teachers_count))
    delta = max(1, int(adding))
    projected = current + delta
    limit = entitlements.included_teachers

    if projected > limit and not entitlements.allow_overage_billing:
        raise_billing_gate_402(
            error_code="TEACHER_SEAT_LIMIT_EXCEEDED",
            message_en=(
                f"Active teacher seat limit reached ({current}/{limit}) on plan {entitlements.plan_code}."
            ),
            message_ar=(
                f"تم الوصول إلى الحد الأقصى لمقاعد المعلمين النشطين ({current}/{limit}) في الباقة {entitlements.plan_code}."
            ),
            upgrade_guidance_en=(
                "Upgrade your subscription plan or enable metered teacher overage billing in /billing."
            ),
            upgrade_guidance_ar=(
                "يرجى ترقية اشتراك المدرسة أو تفعيل فوترة مقاعد المعلمين الإضافية من صفحة الفوترة /billing."
            ),
            entitlements=entitlements,
            metric="active_teachers",
            current_usage=current,
            limit=limit,
        )

    overage_seats = max(0, projected - limit)
    return {
        "allowed": True,
        "metric": "active_teachers",
        "current_usage": current,
        "projected_usage": projected,
        "limit": limit,
        "overage_billable": overage_seats > 0 and entitlements.allow_overage_billing,
        "overage_seats": overage_seats,
    }


def check_module_entitlement(
    entitlements: SubscriptionEntitlements,
    module_key: str,
    *,
    tenant_enabled_modules: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Enforces that a module is included in the tenant's active SaaS plan."""
    key = (module_key or "").strip().lower()
    if not key:
        return {"allowed": True, "module": key}

    plan_mods = entitlements.included_modules
    if plan_mods:
        if key == "ai":
            allowed_in_plan = bool(plan_mods.get("ai", plan_mods.get("ai_copilot", True)))
        else:
            # If the plan explicitly configures the module key as False, gate it with 402
            allowed_in_plan = bool(plan_mods.get(key, True))
        if not allowed_in_plan:
            raise_billing_gate_402(
                error_code="MODULE_NOT_IN_PLAN",
                message_en=(
                    f"Module '{key}' is not included in your current plan ({entitlements.plan_code})."
                ),
                message_ar=(
                    f"الوحدة '{key}' غير مشمولة ضمن باقتكم الحالية ({entitlements.plan_code})."
                ),
                upgrade_guidance_en=(
                    f"Upgrade your subscription in /billing to unlock the '{key}' module."
                ),
                upgrade_guidance_ar=(
                    f"قم بترقية اشتراكك عبر صفحة الفوترة /billing لتفعيل وحدة '{key}'."
                ),
                entitlements=entitlements,
                feature=key,
            )

    if tenant_enabled_modules is not None:
        if key == "ai":
            tenant_flag = bool(tenant_enabled_modules.get("ai", tenant_enabled_modules.get("ai_copilot", True)))
        else:
            tenant_flag = bool(tenant_enabled_modules.get(key, True))
        if not tenant_flag:
            raise_billing_gate_402(
                error_code="MODULE_DISABLED_FOR_TENANT",
                message_en=f"Module '{key}' is disabled for this tenant workspace.",
                message_ar=f"الوحدة '{key}' غير مفعّلة في مساحة عمل هذه المدرسة.",
                upgrade_guidance_en="Enable this module via your plan settings in /billing or contact support.",
                upgrade_guidance_ar="يرجى تفعيل هذه الوحدة من إعدادات الباقة في /billing أو التواصل مع الدعم.",
                entitlements=entitlements,
                feature=key,
            )

    return {"allowed": True, "module": key}


def check_infrastructure_feature_gate(
    entitlements: SubscriptionEntitlements,
    feature_name: str,
) -> dict[str, Any]:
    """Gates `allow_external_db`, `allow_custom_domain`, and `hide_platform_branding`."""
    feat = (feature_name or "").strip().lower()
    if feat not in INFRA_FEATURE_LABELS:
        raise ValueError(
            f"Unsupported infrastructure feature '{feature_name}'. Expected one of {sorted(INFRA_FEATURE_LABELS)}."
        )

    enabled = bool(getattr(entitlements, feat, False))
    if not enabled:
        label_en, label_ar = INFRA_FEATURE_LABELS[feat]
        raise_billing_gate_402(
            error_code="FEATURE_NOT_IN_PLAN",
            message_en=(
                f"Feature '{label_en}' ({feat}) is not included in plan {entitlements.plan_code}."
            ),
            message_ar=(
                f"ميزة '{label_ar}' ({feat}) غير متاحة في الباقة الحالية {entitlements.plan_code}."
            ),
            upgrade_guidance_en=(
                f"Upgrade to an eligible tier (e.g., Growth or Enterprise) in /billing to enable {label_en}."
            ),
            upgrade_guidance_ar=(
                f"يرجى الترقية إلى باقة أعلى (مثل باقة النمو أو المؤسسات) عبر /billing لتفعيل {label_ar}."
            ),
            entitlements=entitlements,
            feature=feat,
        )
    return {"allowed": True, "feature": feat}


def check_ai_token_quota_gate(
    entitlements: SubscriptionEntitlements,
    tokens_used: int,
    *,
    requested_tokens: int = 0,
) -> dict[str, Any]:
    """Gates AI Copilot token consumption against `saas_plans.ai_token_quota`."""
    check_module_entitlement(entitlements, "ai")
    used = max(0, int(tokens_used))
    req = max(0, int(requested_tokens))
    quota = max(0, int(entitlements.ai_token_quota))

    if quota == 0 or (used + req) > quota:
        raise_billing_gate_402(
            error_code="AI_TOKEN_QUOTA_EXCEEDED",
            message_en=(
                f"AI token quota exceeded ({used + req}/{quota}) for plan {entitlements.plan_code}."
            ),
            message_ar=(
                f"تم استنفاد حصة رموز الذكاء الاصطناعي ({used + req}/{quota}) في الباقة {entitlements.plan_code}."
            ),
            upgrade_guidance_en=(
                "Upgrade your plan or add an AI token top-up in /billing to continue using AI Copilot."
            ),
            upgrade_guidance_ar=(
                "يرجى ترقية الباقة أو إضافة رصيد رموز ذكاء اصطناعي عبر /billing لمواصلة استخدام المساعد الذكي."
            ),
            entitlements=entitlements,
            metric="ai_tokens",
            current_usage=used,
            limit=quota,
        )
    return {
        "allowed": True,
        "metric": "ai_tokens",
        "current_usage": used,
        "remaining": max(0, quota - (used + req)),
        "limit": quota,
    }


def check_storage_quota_gate(
    entitlements: SubscriptionEntitlements,
    storage_used_mb: float,
    *,
    adding_mb: float = 0.0,
) -> dict[str, Any]:
    """Gates media & document uploads against `saas_plans.storage_quota_mb`."""
    used = max(0.0, float(storage_used_mb))
    adding = max(0.0, float(adding_mb))
    limit = float(entitlements.storage_quota_mb)
    if (used + adding) > limit:
        raise_billing_gate_402(
            error_code="STORAGE_QUOTA_EXCEEDED",
            message_en=(
                f"Storage quota exceeded ({used + adding:.1f} MB / {limit:.0f} MB) on plan {entitlements.plan_code}."
            ),
            message_ar=(
                f"تم تجاوز المساحة التخزينية المسموحة ({used + adding:.1f} ميجابايت / {limit:.0f} ميجابايت) في الباقة {entitlements.plan_code}."
            ),
            upgrade_guidance_en="Upgrade your storage tier in /billing or archive unused media files.",
            upgrade_guidance_ar="يرجى ترقية سعة التخزين من صفحة /billing أو أرشفة الملفات غير المستخدمة.",
            entitlements=entitlements,
            metric="storage_mb",
            current_usage=round(used, 2),
            limit=limit,
        )
    return {"allowed": True, "metric": "storage_mb", "current_usage": used, "limit": limit}


def evaluate_subscription_access(
    entitlements: SubscriptionEntitlements,
    *,
    method: str,
    path: str,
) -> dict[str, Any]:
    """Evaluates HTTP request eligibility against subscription status & module entitlements.

    - Exempt paths (`/super-admin`, `/api/v1/billing/*`, `/billing/*`, auth, health) ALWAYS pass.
    - `READ_ONLY_GRACE`: allows GET/HEAD/OPTIONS and data exports; blocks mutating ERP writes with 402.
    - `SUSPENDED` / `CANCELLED`: blocks non-exempt ERP requests with 402 while keeping `/billing` open.
    - `ACTIVE` / `TRIALING` / `PAST_DUE`: allowed, subject to plan module entitlements.
    """
    norm_method = (method or "GET").strip().upper()
    norm_path = (path or "/").strip()

    if is_billing_gate_exempt_path(norm_path, norm_method):
        return {"allowed": True, "exempt": True}

    sub_status = entitlements.status.upper()

    if sub_status == "READ_ONLY_GRACE":
        if norm_method in READ_HTTP_METHODS or is_data_export_request(norm_path, norm_method):
            return {
                "allowed": True,
                "read_only_grace": True,
                "warning_header": "READ_ONLY_GRACE",
            }
        raise_billing_gate_402(
            error_code="READ_ONLY_GRACE_ACTIVE",
            message_en=(
                "Your school subscription is in READ_ONLY_GRACE mode. Viewing records, exporting data, "
                "and settling invoices remain enabled, but write operations are temporarily blocked."
            ),
            message_ar=(
                "اشتراك المدرسة حالياً في وضع القراءة فقط (READ_ONLY_GRACE). يمكنك استعراض السجلات "
                "وتصدير البيانات وسداد الفواتير، ولكن عمليات الإضافة والتعديل متوقفة مؤقتاً."
            ),
            upgrade_guidance_en=(
                "Pay your overdue invoice in /billing to immediately restore full write access."
            ),
            upgrade_guidance_ar=(
                "يرجى سداد الفاتورة المستحقة عبر صفحة الفوترة /billing لاستعادة صلاحية الكتابة والتعديل فوراً."
            ),
            entitlements=entitlements,
        )

    if sub_status in {"SUSPENDED", "CANCELLED"}:
        raise_billing_gate_402(
            error_code=f"SUBSCRIPTION_{sub_status}",
            message_en=(
                f"Workspace access is blocked because the subscription status is {sub_status}."
            ),
            message_ar=(
                f"تم إيقاف الوصول إلى مساحة العمل لأن حالة الاشتراك هي {sub_status}."
            ),
            upgrade_guidance_en=(
                "Visit /billing to settle overdue invoices or reactivate your School Education Cloud plan."
            ),
            upgrade_guidance_ar=(
                "يرجى زيارة صفحة الفوترة /billing لسداد الفواتير المستحقة أو إعادة تفعيل اشتراك سحابة التعليم المدرسي."
            ),
            entitlements=entitlements,
        )

    # Check module gate for mapped module prefixes
    mapped_module = resolve_module_for_path(norm_path)
    if mapped_module:
        check_module_entitlement(entitlements, mapped_module)

    return {
        "allowed": True,
        "read_only_grace": False,
        "warning_header": "PAST_DUE" if sub_status == "PAST_DUE" else None,
    }


# ------------------------------------------------------------------
# Control-Plane Async Entitlement Loader & Cache Helpers
# ------------------------------------------------------------------
async def invalidate_billing_entitlements_cache(
    tenant_id: str | None = None,
    *,
    slug: str | None = None,
    custom_domain: str | None = None,
) -> None:
    keys: list[str] = []
    if tenant_id:
        keys.append(f"billing:entitlements:tid:{tenant_id}")
    if slug:
        keys.append(f"billing:entitlements:slug:{slug.strip().lower()}")
    if custom_domain:
        keys.append(f"billing:entitlements:domain:{custom_domain.strip().lower()}")
    for key in keys:
        try:
            await redis_client.delete(key)
        except Exception:
            logger.debug("Redis cache invalidation skipped for key=%s", key)


async def load_tenant_entitlements(
    *,
    tenant_id: str | None = None,
    slug: str | None = None,
    custom_domain: str | None = None,
) -> SubscriptionEntitlements | None:
    """Loads active/latest `tenant_subscriptions` + `saas_plans` from Control Plane (with Redis cache)."""
    if not tenant_id and not slug and not custom_domain:
        return None

    cache_key = (
        f"billing:entitlements:tid:{tenant_id}"
        if tenant_id
        else (
            f"billing:entitlements:slug:{slug.strip().lower()}"
            if slug
            else f"billing:entitlements:domain:{custom_domain.strip().lower()}"
        )
    )

    try:
        cached = await redis_client.get(cache_key)
        if cached:
            parsed = json.loads(cached)
            if parsed == "__NONE__":
                return None
            return SubscriptionEntitlements(**parsed)
    except Exception as exc:
        logger.debug("Billing entitlements Redis read failed for key=%s: %s", cache_key, exc)

    async with ControlSessionLocal() as ctrl_db:
        if tenant_id:
            where_clause = "t.id = CAST(:lookup AS uuid)"
            lookup_val = str(tenant_id)
        elif slug:
            where_clause = "t.slug = :lookup"
            lookup_val = slug.strip().lower()
        else:
            where_clause = (
                "(LOWER(t.custom_domain) = :lookup OR EXISTS ("
                "SELECT 1 FROM tenant_custom_domains tcd "
                "WHERE tcd.tenant_id = t.id AND LOWER(tcd.domain) = :lookup AND tcd.dns_status = 'VERIFIED'))"
            )
            lookup_val = (custom_domain or "").strip().lower()

        row = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT t.id::text AS tenant_id,
                           t.slug AS tenant_slug,
                           t.custom_domain AS tenant_custom_domain,
                           ts.id::text AS sub_id,
                           ts.plan_code AS sub_plan_code,
                           ts.status AS sub_status,
                           ts.current_period_start,
                           ts.current_period_end,
                           ts.grace_ends_at,
                           ts.auto_renew,
                           COALESCE(ts.custom_overrides_json, '{{}}'::jsonb) AS custom_overrides_json,
                           p.id::text AS plan_id,
                           p.code AS plan_code,
                           p.name_en AS plan_name_en,
                           p.name_ar AS plan_name_ar,
                           p.billing_cycle,
                           p.currency_code,
                           p.price_per_student,
                           p.price_per_teacher,
                           p.included_students,
                           p.included_teachers,
                           p.allow_overage_billing,
                           p.storage_quota_mb,
                           p.ai_token_quota,
                           COALESCE(p.included_modules_json, '{{}}'::jsonb) AS included_modules_json,
                           p.allow_external_db,
                           p.allow_custom_domain,
                           p.hide_platform_branding,
                           p.sector_scope
                    FROM tenants t
                    JOIN tenant_subscriptions ts ON ts.tenant_id = t.id
                    LEFT JOIN saas_plans p ON p.id = ts.plan_id
                    WHERE {where_clause}
                    ORDER BY
                        CASE WHEN ts.status = 'CANCELLED' THEN 1 ELSE 0 END ASC,
                        ts.updated_at DESC
                    LIMIT 1
                    """
                ),
                {"lookup": lookup_val},
            )
        ).mappings().first()

    if not row:
        try:
            await redis_client.setex(cache_key, BILLING_CACHE_TTL_SECONDS, json.dumps("__NONE__"))
        except Exception as exc:
            logger.debug("Billing entitlements negative-cache write failed for key=%s: %s", cache_key, exc)
        return None

    ent = resolve_effective_entitlements(
        tenant_id=row["tenant_id"],
        plan={
            "id": row["plan_id"],
            "code": row["plan_code"] or row["sub_plan_code"],
            "name_en": row["plan_name_en"] or "Standard Plan",
            "name_ar": row["plan_name_ar"] or "الباقة القياسية",
            "billing_cycle": row["billing_cycle"] or "MONTHLY",
            "currency_code": row["currency_code"] or "USD",
            "price_per_student": row["price_per_student"] or 0,
            "price_per_teacher": row["price_per_teacher"] or 0,
            "included_students": row["included_students"] if row["included_students"] is not None else 500,
            "included_teachers": row["included_teachers"] if row["included_teachers"] is not None else 50,
            "allow_overage_billing": row["allow_overage_billing"],
            "storage_quota_mb": row["storage_quota_mb"] or 5120,
            "ai_token_quota": row["ai_token_quota"] or 0,
            "included_modules_json": row["included_modules_json"] or {},
            "allow_external_db": bool(row["allow_external_db"]),
            "allow_custom_domain": bool(row["allow_custom_domain"]),
            "hide_platform_branding": bool(row["hide_platform_branding"]),
            "sector_scope": row["sector_scope"] or "BOTH",
        },
        subscription={
            "id": row["sub_id"],
            "plan_code": row["sub_plan_code"],
            "status": row["sub_status"],
            "current_period_start": row["current_period_start"],
            "current_period_end": row["current_period_end"],
            "grace_ends_at": row["grace_ends_at"],
            "auto_renew": row["auto_renew"],
            "custom_overrides_json": row["custom_overrides_json"],
        },
    )

    try:
        serialized = json.dumps(ent.to_dict())
        await redis_client.setex(f"billing:entitlements:tid:{row['tenant_id']}", BILLING_CACHE_TTL_SECONDS, serialized)
        if row.get("tenant_slug"):
            await redis_client.setex(
                f"billing:entitlements:slug:{row['tenant_slug'].lower()}",
                BILLING_CACHE_TTL_SECONDS,
                serialized,
            )
        if row.get("tenant_custom_domain"):
            await redis_client.setex(
                f"billing:entitlements:domain:{row['tenant_custom_domain'].lower()}",
                BILLING_CACHE_TTL_SECONDS,
                serialized,
            )
    except Exception as exc:
        logger.debug("Billing entitlements Redis cache write failed for tenant=%s: %s", row["tenant_id"], exc)

    return ent


# ------------------------------------------------------------------
# Live DB Enforcement Helpers for Domain Routers
# ------------------------------------------------------------------
async def enforce_student_seat_limit(
    tenant_id: str,
    tenant_db: AsyncSession,
    *,
    adding: int = 1,
) -> dict[str, Any]:
    """Checks active student count in the isolated tenant DB against Control-Plane subscription quota."""
    if settings.EDGE_MODE:
        return {"allowed": True, "edge_mode": True}
    entitlements = await load_tenant_entitlements(tenant_id=tenant_id)
    if entitlements is None:
        return {"allowed": True, "subscription_unassigned": True}

    active_students = int(
        (
            await tenant_db.execute(
                text("SELECT COUNT(*) FROM students WHERE status = 'ACTIVE'")
            )
        ).scalar_one()
        or 0
    )
    return check_student_seat_gate(entitlements, active_students, adding=adding)


async def enforce_teacher_seat_limit(
    tenant_id: str,
    tenant_db: AsyncSession,
    *,
    adding: int = 1,
) -> dict[str, Any]:
    """Checks active teacher/staff count in the isolated tenant DB against Control-Plane quota."""
    if settings.EDGE_MODE:
        return {"allowed": True, "edge_mode": True}
    entitlements = await load_tenant_entitlements(tenant_id=tenant_id)
    if entitlements is None:
        return {"allowed": True, "subscription_unassigned": True}

    active_teachers = int(
        (
            await tenant_db.execute(
                text("SELECT COUNT(*) FROM staff_profiles WHERE is_active = TRUE")
            )
        ).scalar_one()
        or 0
    )
    return check_teacher_seat_gate(entitlements, active_teachers, adding=adding)


async def enforce_infrastructure_feature_for_tenant(
    tenant_id: str,
    feature_name: str,
) -> dict[str, Any]:
    """Enforces `allow_external_db`, `allow_custom_domain`, or `hide_platform_branding`."""
    if settings.EDGE_MODE:
        return {"allowed": True, "edge_mode": True}
    entitlements = await load_tenant_entitlements(tenant_id=tenant_id)
    if entitlements is None:
        return {"allowed": True, "subscription_unassigned": True}
    return check_infrastructure_feature_gate(entitlements, feature_name)


async def enforce_ai_token_quota_for_tenant(
    tenant_id: str,
    tenant_db: AsyncSession,
    *,
    requested_tokens: int = 1,
) -> dict[str, Any]:
    """Enforces monthly/period AI token quota from `ai_audit_events` against `saas_plans.ai_token_quota`."""
    if settings.EDGE_MODE:
        return {"allowed": True, "edge_mode": True}
    entitlements = await load_tenant_entitlements(tenant_id=tenant_id)
    if entitlements is None:
        return {"allowed": True, "subscription_unassigned": True}

    period_start = None
    if entitlements.current_period_start:
        try:
            period_start = datetime.fromisoformat(entitlements.current_period_start)
        except ValueError:
            period_start = None
    if period_start is None:
        period_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    tokens_used = int(
        (
            await tenant_db.execute(
                text(
                    """
                    SELECT COALESCE(SUM(tokens_in + tokens_out), 0)
                    FROM ai_audit_events
                    WHERE created_at >= :period_start
                    """
                ),
                {"period_start": period_start},
            )
        ).scalar_one()
        or 0
    )
    return check_ai_token_quota_gate(entitlements, tokens_used, requested_tokens=requested_tokens)


# ------------------------------------------------------------------
# FastAPI HTTP Middleware
# ------------------------------------------------------------------
async def billing_gate_http_middleware(request: Request, call_next):
    """Enforces READ_ONLY_GRACE, SUSPENDED, and module plan gates at the HTTP boundary."""
    path = request.url.path
    method = request.method.upper()

    if settings.EDGE_MODE or is_billing_gate_exempt_path(path, method):
        return await call_next(request)

    try:
        slug, custom_domain = extract_host_lookup(request)
    except HTTPException:
        # Let normal routing/dependencies handle root-host or missing-host errors
        return await call_next(request)

    try:
        entitlements = await load_tenant_entitlements(slug=slug, custom_domain=custom_domain)
    except Exception as exc:
        logger.warning("Billing gate entitlement lookup failed: %s", exc)
        is_prod = getattr(settings, "APP_ENV", "production").strip().lower() in {"production", "staging"}
        if is_prod and method in {"POST", "PUT", "PATCH", "DELETE"}:
            return JSONResponse(
                status_code=503,
                content={
                    "detail": "Billing entitlement verification is temporarily unavailable. Write operation blocked.",
                },
            )
        return await call_next(request)

    if entitlements is None:
        return await call_next(request)

    request.state.billing_entitlements = entitlements
    try:
        decision = evaluate_subscription_access(entitlements, method=method, path=path)
    except HTTPException as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
        )

    response = await call_next(request)
    warning = decision.get("warning_header")
    if warning:
        response.headers["X-Billing-Status"] = str(warning)
        if entitlements.grace_ends_at:
            response.headers["X-Billing-Grace-Ends-At"] = entitlements.grace_ends_at
    return response
