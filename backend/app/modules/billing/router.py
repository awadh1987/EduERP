"""Commercial SaaS Billing, Subscriptions, Usage Metering & Idempotent Payments Router (Phase E10.1).

Exposes:
  - Super Admin Control-Plane Billing APIs (`/api/v1/super-admin/billing/...`):
      * GET   /api/v1/super-admin/billing/plans
      * POST  /api/v1/super-admin/billing/plans
      * PATCH /api/v1/super-admin/billing/plans/{plan_id}
      * GET   /api/v1/super-admin/billing/coupons
      * POST  /api/v1/super-admin/billing/coupons
      * PATCH /api/v1/super-admin/billing/coupons/{coupon_id}
      * GET   /api/v1/super-admin/billing/tenants/{tenant_id}/subscription
      * POST  /api/v1/super-admin/billing/tenants/{tenant_id}/subscription
      * GET   /api/v1/super-admin/billing/invoices
      * POST  /api/v1/super-admin/billing/invoices/{invoice_id}/payments
  - Tenant Self-Service Billing & Payment APIs (`/api/v1/billing/...`, NEVER blocked by billing gates):
      * GET   /api/v1/billing/plans
      * GET   /api/v1/billing/subscription
      * GET   /api/v1/billing/usage
      * POST  /api/v1/billing/subscription/change-plan
      * GET   /api/v1/billing/invoices
      * POST  /api/v1/billing/invoices/{invoice_id}/pay
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing_gate import (
    invalidate_billing_entitlements_cache,
    load_tenant_entitlements,
)
from app.core.security import AuthenticatedUser, require_permission
from app.core.state_machines import validate_uuidv4_idempotency_key
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    extract_host_lookup,
    get_tenant_db,
    invalidate_tenant_cache,
    resolve_tenant,
)
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin
from app.modules.billing.service import (
    DEFAULT_PLATFORM_SELLER_EN,
    DEFAULT_PLATFORM_VAT_NO,
    DEFAULT_VAT_RATE_PERCENT,
    calculate_proration,
    calculate_vat_invoice_totals,
    compute_billing_period_end,
    generate_invoice_qr_verification_digest,
    generate_saas_invoice_number,
    quantize_saas_money,
    quantize_unit_rate,
    validate_subscription_transition,
)

super_admin_billing_router = APIRouter(
    prefix="/api/v1/super-admin/billing",
    tags=["Super Admin SaaS Billing & Plans"],
)

tenant_billing_router = APIRouter(
    prefix="/api/v1/billing",
    tags=["Tenant SaaS Subscription & Billing"],
)


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class SaasPlanCreateRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=50)
    name_en: str = Field(..., min_length=2, max_length=255)
    name_ar: str = Field(..., min_length=2, max_length=255)
    description_en: str | None = None
    description_ar: str | None = None
    billing_cycle: Literal["MONTHLY", "ANNUAL", "TERM"] = "MONTHLY"
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    base_price: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    price_per_student: Decimal = Field(default=Decimal("0.0000"), ge=Decimal("0.0000"))
    price_per_teacher: Decimal = Field(default=Decimal("0.0000"), ge=Decimal("0.0000"))
    included_students: int = Field(default=250, ge=0)
    included_teachers: int = Field(default=25, ge=0)
    allow_overage_billing: bool = False
    storage_quota_mb: int = Field(default=5120, ge=256)
    ai_token_quota: int = Field(default=0, ge=0)
    trial_days: int = Field(default=14, ge=0, le=365)
    included_modules_json: dict[str, bool] = Field(default_factory=dict)
    allow_external_db: bool = False
    allow_custom_domain: bool = False
    hide_platform_branding: bool = False
    sector_scope: Literal["PRIVATE", "PUBLIC", "NON_PROFIT", "BOTH", "ALL"] = "BOTH"
    sort_order: int = 0


class SaasPlanPatchRequest(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=255)
    name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    description_en: str | None = None
    description_ar: str | None = None
    base_price: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    price_per_student: Decimal | None = Field(default=None, ge=Decimal("0.0000"))
    price_per_teacher: Decimal | None = Field(default=None, ge=Decimal("0.0000"))
    included_students: int | None = Field(default=None, ge=0)
    included_teachers: int | None = Field(default=None, ge=0)
    allow_overage_billing: bool | None = None
    storage_quota_mb: int | None = Field(default=None, ge=256)
    ai_token_quota: int | None = Field(default=None, ge=0)
    trial_days: int | None = Field(default=None, ge=0, le=365)
    included_modules_json: dict[str, bool] | None = None
    allow_external_db: bool | None = None
    allow_custom_domain: bool | None = None
    hide_platform_branding: bool | None = None
    sector_scope: Literal["PRIVATE", "PUBLIC", "NON_PROFIT", "BOTH", "ALL"] | None = None
    is_active: bool | None = None


class SaasCouponCreateRequest(BaseModel):
    code: str = Field(..., min_length=3, max_length=64)
    name_en: str | None = Field(default=None, max_length=255)
    name_ar: str | None = Field(default=None, max_length=255)
    discount_type: Literal["PERCENT", "FIXED"]
    discount_value: Decimal = Field(..., gt=Decimal("0.00"))
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    max_redemptions: int | None = Field(default=None, ge=1)
    valid_until: datetime | None = None
    is_active: bool = True


class SaasCouponPatchRequest(BaseModel):
    max_redemptions: int | None = Field(default=None, ge=1)
    valid_until: datetime | None = None
    is_active: bool | None = None


class TenantSubscriptionAssignRequest(BaseModel):
    plan_code: str = Field(..., min_length=2, max_length=50)
    status: Literal[
        "TRIALING", "ACTIVE", "PAST_DUE", "READ_ONLY_GRACE", "SUSPENDED", "CANCELLED"
    ] | None = None
    auto_renew: bool = True
    coupon_code: str | None = None
    custom_overrides_json: dict[str, Any] = Field(default_factory=dict)
    issue_invoice: bool = True
    vat_rate_percent: Decimal = Field(default=DEFAULT_VAT_RATE_PERCENT, ge=Decimal("0"), le=Decimal("100"))


class TenantPlanChangeRequest(BaseModel):
    target_plan_code: str = Field(..., min_length=2, max_length=50)
    coupon_code: str | None = None
    auto_renew: bool = True


class SaasPaymentCreateRequest(BaseModel):
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    payment_method: Literal[
        "CARD", "BANK_TRANSFER", "LOCAL_WALLET", "CASH", "CHEQUE", "GATEWAY_WEBHOOK", "CREDIT_NOTE"
    ] = "BANK_TRANSFER"
    provider_reference: str | None = Field(default=None, max_length=150)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


# ------------------------------------------------------------------
# Shared Helpers
# ------------------------------------------------------------------
def _serialize_row(row: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in dict(row).items():
        if isinstance(v, Decimal):
            out[k] = float(v)
        elif hasattr(v, "isoformat"):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out


async def _resolve_billing_tenant_record(request: Request) -> dict[str, Any]:
    """Resolves tenant row from Control Plane even when tenant is SUSPENDED so invoices can be paid."""
    slug, custom_domain = extract_host_lookup(request)
    async with ControlSessionLocal() as ctrl_db:
        if slug:
            row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, slug, custom_domain, name_en, name_ar,
                               institution_sector, status, currency_code, default_locale
                        FROM tenants
                        WHERE slug = :slug
                        LIMIT 1
                        """
                    ),
                    {"slug": slug},
                )
            ).mappings().first()
        else:
            row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, slug, custom_domain, name_en, name_ar,
                               institution_sector, status, currency_code, default_locale
                        FROM tenants
                        WHERE LOWER(custom_domain) = :domain
                        LIMIT 1
                        """
                    ),
                    {"domain": (custom_domain or "").lower()},
                )
            ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="School tenant not found.")
    return dict(row)


async def _record_idempotent_invoice_payment(
    ctrl_db: AsyncSession,
    *,
    invoice_id: str,
    tenant_id: str | None,
    idempotency_key: str,
    payload: SaasPaymentCreateRequest,
    recorded_by: str,
) -> dict[str, Any]:
    """Records an idempotent payment, settles `saas_invoices`, and reactivates overdue subscriptions."""
    # 1. Check existing idempotency key first
    existing = (
        await ctrl_db.execute(
            text(
                """
                SELECT id::text AS id, invoice_id::text AS invoice_id, tenant_id::text AS tenant_id,
                       idempotency_key, payment_method, provider_reference, currency_code,
                       amount, status, paid_at, recorded_by
                FROM saas_payments
                WHERE idempotency_key = :ikey
                LIMIT 1
                """
            ),
            {"ikey": idempotency_key},
        )
    ).mappings().first()
    if existing:
        return {"idempotent_replay": True, "payment": _serialize_row(existing)}

    # 2. Lock invoice row
    inv_query = """
        SELECT i.id::text AS id, i.invoice_number, i.tenant_id::text AS tenant_id,
               i.subscription_id::text AS subscription_id, i.status, i.currency_code,
               i.total_amount, i.amount_paid,
               t.slug AS tenant_slug, t.custom_domain AS tenant_custom_domain
        FROM saas_invoices i
        JOIN tenants t ON t.id = i.tenant_id
        WHERE i.id = CAST(:iid AS uuid)
    """
    params: dict[str, Any] = {"iid": invoice_id}
    if tenant_id is not None:
        inv_query += " AND i.tenant_id = CAST(:tid AS uuid)"
        params["tid"] = tenant_id
    inv_query += " FOR UPDATE OF i"

    inv = (await ctrl_db.execute(text(inv_query), params)).mappings().first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SaaS invoice not found.")
    if inv["status"] in {"PAID", "VOIDED"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invoice {inv['invoice_number']} is already {inv['status']}.",
        )

    pay_amount = quantize_saas_money(payload.amount)
    new_amount_paid = quantize_saas_money(Decimal(str(inv["amount_paid"])) + pay_amount)
    total_due = quantize_saas_money(Decimal(str(inv["total_amount"])))
    fully_paid = new_amount_paid >= total_due
    new_inv_status = "PAID" if fully_paid else "PARTIALLY_PAID"

    payment_row = (
        await ctrl_db.execute(
            text(
                """
                INSERT INTO saas_payments (
                    invoice_id, tenant_id, idempotency_key, payment_method,
                    provider_reference, currency_code, amount, status,
                    recorded_by, metadata_json
                )
                VALUES (
                    CAST(:iid AS uuid), CAST(:tid AS uuid), :ikey, :method,
                    :ref, :cur, :amt, 'COMPLETED',
                    :actor, CAST(:meta AS jsonb)
                )
                RETURNING id::text AS id, invoice_id::text AS invoice_id, tenant_id::text AS tenant_id,
                          idempotency_key, payment_method, provider_reference, currency_code,
                          amount, status, paid_at, recorded_by
                """
            ),
            {
                "iid": inv["id"],
                "tid": inv["tenant_id"],
                "ikey": idempotency_key,
                "method": payload.payment_method,
                "ref": payload.provider_reference,
                "cur": inv["currency_code"],
                "amt": pay_amount,
                "actor": recorded_by,
                "meta": json.dumps(payload.metadata_json),
            },
        )
    ).mappings().one()

    await ctrl_db.execute(
        text(
            """
            UPDATE saas_invoices
            SET amount_paid = :paid,
                status = :st,
                paid_at = CASE WHEN :fully_paid THEN NOW() ELSE paid_at END,
                updated_at = NOW()
            WHERE id = CAST(:iid AS uuid)
            """
        ),
        {
            "paid": new_amount_paid,
            "st": new_inv_status,
            "fully_paid": fully_paid,
            "iid": inv["id"],
        },
    )

    reactivated = False
    if fully_paid and inv["subscription_id"]:
        sub = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT ts.id::text AS id, ts.status, p.billing_cycle
                    FROM tenant_subscriptions ts
                    LEFT JOIN saas_plans p ON p.id = ts.plan_id
                    WHERE ts.id = CAST(:sid AS uuid)
                    FOR UPDATE OF ts
                    """
                ),
                {"sid": inv["subscription_id"]},
            )
        ).mappings().first()
        if sub and sub["status"] in {"TRIALING", "PAST_DUE", "READ_ONLY_GRACE", "SUSPENDED"}:
            now_utc = datetime.now(timezone.utc)
            next_end = compute_billing_period_end(now_utc, sub["billing_cycle"] or "MONTHLY")
            await ctrl_db.execute(
                text(
                    """
                    UPDATE tenant_subscriptions
                    SET status = 'ACTIVE',
                        billing_status = 'ACTIVE',
                        current_period_start = :p_start,
                        current_period_end = :p_end,
                        valid_until = :valid_until,
                        grace_ends_at = NULL,
                        updated_at = NOW()
                    WHERE id = CAST(:sid AS uuid)
                    """
                ),
                {
                    "p_start": now_utc,
                    "p_end": next_end,
                    "valid_until": next_end.date(),
                    "sid": sub["id"],
                },
            )
            reactivated = True

    await ctrl_db.execute(
        text(
            """
            INSERT INTO platform_audit_logs (
                actor_label, tenant_id, action, resource_type, resource_id, new_values
            )
            VALUES (
                :actor, CAST(:tid AS uuid), 'SAAS_PAYMENT_RECORDED', 'saas_payments', :pid,
                CAST(:vals AS jsonb)
            )
            """
        ),
        {
            "actor": recorded_by,
            "tid": inv["tenant_id"],
            "pid": payment_row["id"],
            "vals": json.dumps(
                {
                    "invoice_id": inv["id"],
                    "invoice_number": inv["invoice_number"],
                    "amount": float(pay_amount),
                    "invoice_status": new_inv_status,
                    "subscription_reactivated": reactivated,
                }
            ),
        },
    )
    await ctrl_db.commit()

    await invalidate_billing_entitlements_cache(
        inv["tenant_id"],
        slug=inv["tenant_slug"],
        custom_domain=inv["tenant_custom_domain"],
    )
    await invalidate_tenant_cache(inv["tenant_slug"], inv["tenant_custom_domain"])

    return {
        "idempotent_replay": False,
        "invoice_status": new_inv_status,
        "subscription_reactivated": reactivated,
        "payment": _serialize_row(payment_row),
    }


# ------------------------------------------------------------------
# 1. Super Admin SaaS Plans & Coupons CRUD
# ------------------------------------------------------------------
@super_admin_billing_router.get(
    "/plans",
    dependencies=[Depends(require_platform_super_admin)],
)
async def list_saas_plans(include_inactive: bool = Query(default=True)) -> list[dict[str, Any]]:
    async with ControlSessionLocal() as ctrl_db:
        where_sql = "" if include_inactive else "WHERE is_active = TRUE"
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT id::text AS id, code, name_en, name_ar, description_en, description_ar,
                           billing_cycle, currency_code, base_price, price_per_student, price_per_teacher,
                           included_students, included_teachers, allow_overage_billing,
                           storage_quota_mb, ai_token_quota, trial_days, included_modules_json,
                           allow_external_db, allow_custom_domain, hide_platform_branding,
                           sector_scope, is_active, sort_order, created_at, updated_at
                    FROM saas_plans
                    {where_sql}
                    ORDER BY sort_order ASC, created_at ASC
                    """
                )
            )
        ).mappings().all()
    return [_serialize_row(r) for r in rows]


@super_admin_billing_router.post(
    "/plans",
    status_code=status.HTTP_201_CREATED,
)
async def create_saas_plan(
    payload: SaasPlanCreateRequest,
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    code = payload.code.strip().upper()
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO saas_plans (
                        code, name_en, name_ar, description_en, description_ar,
                        billing_cycle, currency_code, base_price, price_per_student, price_per_teacher,
                        included_students, included_teachers, allow_overage_billing,
                        storage_quota_mb, ai_token_quota, trial_days, included_modules_json,
                        allow_external_db, allow_custom_domain, hide_platform_branding,
                        sector_scope, sort_order
                    )
                    VALUES (
                        :code, :name_en, :name_ar, :description_en, :description_ar,
                        :billing_cycle, :currency_code, :base_price, :pps, :ppt,
                        :inc_stu, :inc_tch, :allow_overage,
                        :storage_mb, :ai_quota, :trial_days, CAST(:mods AS jsonb),
                        :ext_db, :custom_dom, :hide_brand,
                        :sector_scope, :sort_order
                    )
                    RETURNING id::text AS id, code, name_en, name_ar, billing_cycle, currency_code,
                              base_price, price_per_student, price_per_teacher,
                              included_students, included_teachers, allow_overage_billing,
                              storage_quota_mb, ai_token_quota, trial_days, included_modules_json,
                              allow_external_db, allow_custom_domain, hide_platform_branding,
                              sector_scope, is_active
                    """
                ),
                {
                    "code": code,
                    "name_en": payload.name_en.strip(),
                    "name_ar": payload.name_ar.strip(),
                    "description_en": payload.description_en,
                    "description_ar": payload.description_ar,
                    "billing_cycle": payload.billing_cycle,
                    "currency_code": payload.currency_code.upper(),
                    "base_price": quantize_saas_money(payload.base_price),
                    "pps": quantize_unit_rate(payload.price_per_student),
                    "ppt": quantize_unit_rate(payload.price_per_teacher),
                    "inc_stu": payload.included_students,
                    "inc_tch": payload.included_teachers,
                    "allow_overage": payload.allow_overage_billing,
                    "storage_mb": payload.storage_quota_mb,
                    "ai_quota": payload.ai_token_quota,
                    "trial_days": payload.trial_days,
                    "mods": json.dumps(payload.included_modules_json),
                    "ext_db": payload.allow_external_db,
                    "custom_dom": payload.allow_custom_domain,
                    "hide_brand": payload.hide_platform_branding,
                    "sector_scope": payload.sector_scope,
                    "sort_order": payload.sort_order,
                },
            )
        ).mappings().one()

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, action, resource_type, resource_id, new_values
                )
                VALUES (:actor, 'SAAS_PLAN_CREATED', 'saas_plans', :pid, CAST(:vals AS jsonb))
                """
            ),
            {"actor": actor, "pid": row["id"], "vals": json.dumps({"code": code})},
        )
        await ctrl_db.commit()
    return _serialize_row(row)


@super_admin_billing_router.patch("/plans/{plan_id}")
async def update_saas_plan(
    plan_id: UUID,
    payload: SaasPlanPatchRequest,
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No plan fields provided for update.")

    sets: list[str] = []
    params: dict[str, Any] = {"pid": str(plan_id)}
    for key, val in data.items():
        if key == "included_modules_json":
            sets.append("included_modules_json = CAST(:included_modules_json AS jsonb)")
            params[key] = json.dumps(val)
        elif key == "base_price":
            sets.append("base_price = :base_price")
            params[key] = quantize_saas_money(val)
        elif key in {"price_per_student", "price_per_teacher"}:
            sets.append(f"{key} = :{key}")
            params[key] = quantize_unit_rate(val)
        else:
            sets.append(f"{key} = :{key}")
            params[key] = val
    sets.append("updated_at = NOW()")

    async with ControlSessionLocal() as ctrl_db:
        updated = (
            await ctrl_db.execute(
                text(
                    f"""
                    UPDATE saas_plans
                    SET {', '.join(sets)}
                    WHERE id = CAST(:pid AS uuid)
                    RETURNING id::text AS id, code, name_en, name_ar, billing_cycle, currency_code,
                              base_price, price_per_student, price_per_teacher,
                              included_students, included_teachers, allow_overage_billing,
                              storage_quota_mb, ai_token_quota, trial_days, included_modules_json,
                              allow_external_db, allow_custom_domain, hide_platform_branding,
                              sector_scope, is_active, updated_at
                    """
                ),
                params,
            )
        ).mappings().first()
        if not updated:
            raise HTTPException(status_code=404, detail="SaaS plan not found.")

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, action, resource_type, resource_id, new_values
                )
                VALUES (:actor, 'SAAS_PLAN_UPDATED', 'saas_plans', :pid, CAST(:vals AS jsonb))
                """
            ),
            {"actor": actor, "pid": str(plan_id), "vals": json.dumps(data, default=str)},
        )
        await ctrl_db.commit()
    return _serialize_row(updated)


@super_admin_billing_router.delete("/plans/{plan_id}")
async def deactivate_saas_plan(
    plan_id: UUID,
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    UPDATE saas_plans
                    SET is_active = FALSE, updated_at = NOW()
                    WHERE id = CAST(:pid AS uuid)
                    RETURNING id::text AS id, code, is_active
                    """
                ),
                {"pid": str(plan_id)},
            )
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="SaaS plan not found.")
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (actor_label, action, resource_type, resource_id, new_values)
                VALUES (:actor, 'SAAS_PLAN_DEACTIVATED', 'saas_plans', :pid, CAST(:vals AS jsonb))
                """
            ),
            {"actor": actor, "pid": str(plan_id), "vals": '{"is_active": false}'},
        )
        await ctrl_db.commit()
    return dict(row)


@super_admin_billing_router.delete("/coupons/{coupon_id}")
async def deactivate_saas_coupon(
    coupon_id: UUID,
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    UPDATE saas_coupons
                    SET is_active = FALSE
                    WHERE id = CAST(:cid AS uuid)
                    RETURNING id::text AS id, code, is_active
                    """
                ),
                {"cid": str(coupon_id)},
            )
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Coupon not found.")
        await ctrl_db.commit()
    return dict(row)


@super_admin_billing_router.get(
    "/coupons",
    dependencies=[Depends(require_platform_super_admin)],
)
async def list_saas_coupons() -> list[dict[str, Any]]:
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_en, name_ar, discount_type, discount_value,
                           currency_code, max_redemptions, redemptions_count, valid_until,
                           is_active, created_at
                    FROM saas_coupons
                    ORDER BY created_at DESC
                    """
                )
            )
        ).mappings().all()
    return [_serialize_row(r) for r in rows]


@super_admin_billing_router.post(
    "/coupons",
    status_code=status.HTTP_201_CREATED,
)
async def create_saas_coupon(
    payload: SaasCouponCreateRequest,
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    if payload.discount_type == "PERCENT" and payload.discount_value > Decimal("100.00"):
        raise HTTPException(
            status_code=400,
            detail="Percentage coupon discount_value cannot exceed 100.",
        )
    code = payload.code.strip().upper()
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO saas_coupons (
                        code, name_en, name_ar, discount_type, discount_value,
                        currency_code, max_redemptions, valid_until, is_active
                    )
                    VALUES (
                        :code, :name_en, :name_ar, :dtype, :dval,
                        :cur, :max_red, :valid_until, :is_active
                    )
                    RETURNING id::text AS id, code, name_en, name_ar, discount_type, discount_value,
                              currency_code, max_redemptions, redemptions_count, valid_until, is_active
                    """
                ),
                {
                    "code": code,
                    "name_en": payload.name_en,
                    "name_ar": payload.name_ar,
                    "dtype": payload.discount_type,
                    "dval": quantize_saas_money(payload.discount_value),
                    "cur": payload.currency_code.upper(),
                    "max_red": payload.max_redemptions,
                    "valid_until": payload.valid_until,
                    "is_active": payload.is_active,
                },
            )
        ).mappings().one()

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, action, resource_type, resource_id, new_values
                )
                VALUES (:actor, 'SAAS_COUPON_CREATED', 'saas_coupons', :cid, CAST(:vals AS jsonb))
                """
            ),
            {"actor": actor, "cid": row["id"], "vals": json.dumps({"code": code})},
        )
        await ctrl_db.commit()
    return _serialize_row(row)


@super_admin_billing_router.patch("/coupons/{coupon_id}")
async def update_saas_coupon(
    coupon_id: UUID,
    payload: SaasCouponPatchRequest,
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No coupon fields provided.")

    sets = [f"{k} = :{k}" for k in data]
    sets.append("updated_at = NOW()")
    params = {**data, "cid": str(coupon_id)}

    async with ControlSessionLocal() as ctrl_db:
        updated = (
            await ctrl_db.execute(
                text(
                    f"""
                    UPDATE saas_coupons
                    SET {', '.join(sets)}
                    WHERE id = CAST(:cid AS uuid)
                    RETURNING id::text AS id, code, discount_type, discount_value,
                              max_redemptions, redemptions_count, valid_until, is_active
                    """
                ),
                params,
            )
        ).mappings().first()
        if not updated:
            raise HTTPException(status_code=404, detail="Coupon not found.")
        await ctrl_db.commit()
    return _serialize_row(updated)


# ------------------------------------------------------------------
# 2. Super Admin Tenant Subscription Assignment & Invoice Management
# ------------------------------------------------------------------
@super_admin_billing_router.get(
    "/tenants/{tenant_id}/subscription",
    dependencies=[Depends(require_platform_super_admin)],
)
async def get_tenant_subscription_admin(tenant_id: UUID) -> dict[str, Any]:
    ent = await load_tenant_entitlements(tenant_id=str(tenant_id))
    async with ControlSessionLocal() as ctrl_db:
        latest_usage = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT snapshot_date, active_students_count, active_teachers_count,
                           storage_used_mb, ai_tokens_used, calculated_overage_amount, currency_code
                    FROM saas_usage_snapshots
                    WHERE tenant_id = CAST(:tid AS uuid)
                    ORDER BY snapshot_date DESC
                    LIMIT 1
                    """
                ),
                {"tid": str(tenant_id)},
            )
        ).mappings().first()
    return {
        "tenant_id": str(tenant_id),
        "entitlements": ent.to_dict() if ent else None,
        "latest_usage": _serialize_row(latest_usage) if latest_usage else None,
    }


@super_admin_billing_router.post("/tenants/{tenant_id}/subscription")
async def assign_or_update_tenant_subscription(
    tenant_id: UUID,
    payload: TenantSubscriptionAssignRequest,
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    now_utc = datetime.now(timezone.utc)
    plan_code = payload.plan_code.strip().upper()

    async with ControlSessionLocal() as ctrl_db:
        tenant = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, slug, custom_domain, name_en, name_ar, institution_sector
                    FROM tenants
                    WHERE id = CAST(:tid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"tid": str(tenant_id)},
            )
        ).mappings().first()
        if not tenant:
            raise HTTPException(status_code=404, detail="Tenant not found.")

        plan = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_en, name_ar, billing_cycle, currency_code,
                           base_price, price_per_student, price_per_teacher,
                           included_students, included_teachers, allow_overage_billing,
                           storage_quota_mb, ai_token_quota, trial_days, included_modules_json,
                           allow_external_db, allow_custom_domain, hide_platform_branding,
                           sector_scope
                    FROM saas_plans
                    WHERE UPPER(code) = :code AND is_active = TRUE
                    LIMIT 1
                    """
                ),
                {"code": plan_code},
            )
        ).mappings().first()
        if not plan:
            raise HTTPException(status_code=404, detail=f"Active SaaS plan '{plan_code}' not found.")

        if plan["sector_scope"] not in ("BOTH", "ALL") and plan["sector_scope"] != tenant["institution_sector"]:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Plan '{plan_code}' is scoped to sector '{plan['sector_scope']}', "
                    f"which is incompatible with tenant sector '{tenant['institution_sector']}'."
                ),
            )

        coupon_row: dict[str, Any] | None = None
        if payload.coupon_code:
            c_row = (
                await ctrl_db.execute(
                    text(
                        """
                        SELECT id::text AS id, code, discount_type, discount_value,
                               max_redemptions, redemptions_count, valid_until, is_active
                        FROM saas_coupons
                        WHERE UPPER(code) = :ccode
                        FOR UPDATE
                        """
                    ),
                    {"ccode": payload.coupon_code.strip().upper()},
                )
            ).mappings().first()
            if not c_row:
                raise HTTPException(status_code=404, detail=f"Coupon '{payload.coupon_code}' not found.")
            coupon_row = dict(c_row)

        existing = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT ts.id::text AS id, ts.status, ts.plan_id::text AS plan_id,
                           ts.current_period_start, ts.current_period_end,
                           p.code AS old_plan_code, p.base_price AS old_base_price
                    FROM tenant_subscriptions ts
                    LEFT JOIN saas_plans p ON p.id = ts.plan_id
                    WHERE ts.tenant_id = CAST(:tid AS uuid)
                    ORDER BY ts.updated_at DESC
                    LIMIT 1
                    FOR UPDATE OF ts
                    """
                ),
                {"tid": str(tenant_id)},
            )
        ).mappings().first()

        target_status = payload.status
        if existing:
            if target_status is None:
                target_status = "ACTIVE"
            else:
                validate_subscription_transition(existing["status"], target_status)
            p_start = existing["current_period_start"] or now_utc
            p_end = existing["current_period_end"] or compute_billing_period_end(
                now_utc, plan["billing_cycle"]
            )
            sub_row = (
                await ctrl_db.execute(
                    text(
                        """
                        UPDATE tenant_subscriptions
                        SET plan_id = CAST(:pid AS uuid),
                            plan_code = :pcode,
                            status = :st,
                            billing_status = CASE
                                WHEN :st = 'TRIALING' THEN 'TRIAL'
                                WHEN :st IN ('READ_ONLY_GRACE', 'PAST_DUE') THEN 'PAST_DUE'
                                WHEN :st = 'SUSPENDED' THEN 'EXPIRED'
                                ELSE :st
                            END,
                            auto_renew = :auto_renew,
                            coupon_id = CAST(:cid AS uuid),
                            custom_overrides_json = CAST(:overrides AS jsonb),
                            max_students = :max_stu,
                            custom_domain_allowed = :custom_dom,
                            external_db_allowed = :ext_db,
                            white_label_allowed = :white_lbl,
                            valid_until = :valid_until,
                            updated_at = NOW()
                        WHERE id = CAST(:sid AS uuid)
                        RETURNING id::text AS id, status, current_period_start, current_period_end
                        """
                    ),
                    {
                        "pid": plan["id"],
                        "pcode": plan["code"],
                        "st": target_status,
                        "auto_renew": payload.auto_renew,
                        "cid": coupon_row["id"] if coupon_row else None,
                        "overrides": json.dumps(payload.custom_overrides_json),
                        "max_stu": max(1, int(plan["included_students"])),
                        "custom_dom": bool(plan["allow_custom_domain"]),
                        "ext_db": bool(plan["allow_external_db"]),
                        "white_lbl": bool(plan["hide_platform_branding"]),
                        "valid_until": p_end.date(),
                        "sid": existing["id"],
                    },
                )
            ).mappings().one()
        else:
            if target_status is None:
                target_status = "TRIALING" if int(plan["trial_days"] or 0) > 0 else "ACTIVE"
            p_start = now_utc
            p_end = (
                now_utc + timedelta(days=int(plan["trial_days"]))
                if target_status == "TRIALING"
                else compute_billing_period_end(now_utc, plan["billing_cycle"])
            )
            sub_row = (
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO tenant_subscriptions (
                            tenant_id, plan_id, plan_code, status, billing_status,
                            current_period_start, current_period_end, valid_until,
                            auto_renew, coupon_id, custom_overrides_json,
                            max_students, custom_domain_allowed, external_db_allowed, white_label_allowed
                        )
                        VALUES (
                            CAST(:tid AS uuid), CAST(:pid AS uuid), :pcode, :st,
                            CASE WHEN :st = 'TRIALING' THEN 'TRIAL' ELSE 'ACTIVE' END,
                            :p_start, :p_end, :valid_until,
                            :auto_renew, CAST(:cid AS uuid), CAST(:overrides AS jsonb),
                            :max_stu, :custom_dom, :ext_db, :white_lbl
                        )
                        RETURNING id::text AS id, status, current_period_start, current_period_end
                        """
                    ),
                    {
                        "tid": str(tenant_id),
                        "pid": plan["id"],
                        "pcode": plan["code"],
                        "st": target_status,
                        "p_start": p_start,
                        "p_end": p_end,
                        "valid_until": p_end.date(),
                        "auto_renew": payload.auto_renew,
                        "cid": coupon_row["id"] if coupon_row else None,
                        "overrides": json.dumps(payload.custom_overrides_json),
                        "max_stu": max(1, int(plan["included_students"])),
                        "custom_dom": bool(plan["allow_custom_domain"]),
                        "ext_db": bool(plan["allow_external_db"]),
                        "white_lbl": bool(plan["hide_platform_branding"]),
                    },
                )
            ).mappings().one()

        invoice_out: dict[str, Any] | None = None
        if payload.issue_invoice and target_status != "TRIALING":
            if existing and existing["plan_id"] and existing["plan_id"] != plan["id"] and p_end > now_utc:
                prorated = calculate_proration(
                    old_plan_code=str(existing["old_plan_code"] or "LEGACY"),
                    old_plan_price=existing["old_base_price"] or Decimal("0.00"),
                    new_plan_code=plan["code"],
                    new_plan_price=plan["base_price"],
                    period_start=p_start,
                    period_end=p_end,
                    change_at=now_utc,
                    currency_code=plan["currency_code"],
                )
                line_items = prorated["line_items"]
                invoice_type = "PRORATION_UPGRADE"
            else:
                line_items = [
                    {
                        "item_type": "PLAN_BASE",
                        "description_en": f"{plan['name_en']} ({plan['billing_cycle']})",
                        "description_ar": f"{plan['name_ar']} ({plan['billing_cycle']})",
                        "quantity": 1,
                        "unit_price": float(plan["base_price"]),
                        "amount": float(plan["base_price"]),
                        "currency_code": plan["currency_code"],
                    }
                ]
                invoice_type = "NEW_SUBSCRIPTION"

            try:
                totals = calculate_vat_invoice_totals(
                    line_items,
                    coupon=coupon_row,
                    vat_rate_percent=payload.vat_rate_percent,
                    now=now_utc,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            inv_no = generate_saas_invoice_number(now_utc)
            qr = generate_invoice_qr_verification_digest(
                invoice_number=inv_no,
                seller_name=DEFAULT_PLATFORM_SELLER_EN,
                seller_vat_number=DEFAULT_PLATFORM_VAT_NO,
                issued_at=now_utc,
                total_amount=totals["total_amount"],
                vat_amount=totals["vat_amount"],
                currency_code=plan["currency_code"],
            )
            inv_row = (
                await ctrl_db.execute(
                    text(
                        """
                        INSERT INTO saas_invoices (
                            invoice_number, tenant_id, subscription_id, plan_id, coupon_id,
                            invoice_type, status, currency_code,
                            billing_period_start, billing_period_end, due_date,
                            subtotal_amount, discount_amount, tax_rate_percent, vat_amount, total_amount,
                            line_items_json, seller_vat_number, qr_verification_digest, qr_payload_base64
                        )
                        VALUES (
                            :inv_no, CAST(:tid AS uuid), CAST(:sid AS uuid), CAST(:pid AS uuid), CAST(:cid AS uuid),
                            :itype, 'ISSUED', :cur,
                            :p_start, :p_end, :due_date,
                            :sub, :disc, :tax_rate, :vat, :tot,
                            CAST(:items AS jsonb), :seller_vat, :qr_digest, :qr_b64
                        )
                        RETURNING id::text AS id, invoice_number, invoice_type, status,
                                  currency_code, subtotal_amount, discount_amount, vat_amount,
                                  total_amount, qr_verification_digest, due_date
                        """
                    ),
                    {
                        "inv_no": inv_no,
                        "tid": str(tenant_id),
                        "sid": sub_row["id"],
                        "pid": plan["id"],
                        "cid": coupon_row["id"] if coupon_row else None,
                        "itype": invoice_type,
                        "cur": plan["currency_code"],
                        "p_start": p_start,
                        "p_end": p_end,
                        "due_date": (now_utc + timedelta(days=7)).date(),
                        "sub": totals["subtotal_amount"],
                        "disc": totals["discount_amount"],
                        "tax_rate": totals["tax_rate_percent"],
                        "vat": totals["vat_amount"],
                        "tot": totals["total_amount"],
                        "items": json.dumps(line_items),
                        "seller_vat": DEFAULT_PLATFORM_VAT_NO,
                        "qr_digest": qr["qr_verification_digest"],
                        "qr_b64": qr["qr_payload_base64"],
                    },
                )
            ).mappings().one()
            invoice_out = _serialize_row(inv_row)

            if coupon_row and totals["coupon_applied"]:
                await ctrl_db.execute(
                    text(
                        """
                        UPDATE saas_coupons
                        SET redemptions_count = redemptions_count + 1, updated_at = NOW()
                        WHERE id = CAST(:cid AS uuid)
                        """
                    ),
                    {"cid": coupon_row["id"]},
                )

        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (
                    actor_label, tenant_id, action, resource_type, resource_id, new_values
                )
                VALUES (
                    :actor, CAST(:tid AS uuid), 'TENANT_SUBSCRIPTION_UPDATED',
                    'tenant_subscriptions', :sid, CAST(:vals AS jsonb)
                )
                """
            ),
            {
                "actor": actor,
                "tid": str(tenant_id),
                "sid": sub_row["id"],
                "vals": json.dumps({"plan_code": plan["code"], "status": target_status}),
            },
        )
        await ctrl_db.commit()

    await invalidate_billing_entitlements_cache(
        str(tenant_id),
        slug=tenant["slug"],
        custom_domain=tenant["custom_domain"],
    )
    ent = await load_tenant_entitlements(tenant_id=str(tenant_id))
    return {
        "tenant_id": str(tenant_id),
        "subscription": _serialize_row(sub_row),
        "entitlements": ent.to_dict() if ent else None,
        "invoice": invoice_out,
    }


@super_admin_billing_router.get(
    "/subscriptions",
    dependencies=[Depends(require_platform_super_admin)],
)
async def list_all_tenant_subscriptions() -> list[dict[str, Any]]:
    """Lists all tenants with their active subscription, SaaS plan, and latest usage snapshot."""
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT t.id::text AS tenant_id, t.slug AS tenant_slug,
                           t.name_en AS tenant_name_en, t.name_ar AS tenant_name_ar,
                           t.institution_sector, t.status AS tenant_status,
                           COALESCE(ts.plan_code, p.code, 'STARTER') AS plan_code,
                           COALESCE(ts.status, 'TRIALING') AS status,
                           COALESCE(p.base_price, 0) AS base_price,
                           COALESCE(p.billing_cycle, 'MONTHLY') AS billing_cycle,
                           COALESCE(p.currency_code, 'USD') AS currency_code,
                           COALESCE(ts.auto_renew, TRUE) AS auto_renew,
                           ts.current_period_end,
                           ts.grace_ends_at,
                           COALESCE(u.active_students_count, 0) AS active_students,
                           COALESCE(u.active_teachers_count, 0) AS active_teachers,
                           COALESCE(u.storage_used_mb, 0) AS storage_used_mb,
                           COALESCE(u.ai_tokens_used, 0) AS ai_tokens_used
                    FROM tenants t
                    LEFT JOIN tenant_subscriptions ts ON ts.tenant_id = t.id
                    LEFT JOIN saas_plans p ON p.id = ts.plan_id OR (ts.plan_id IS NULL AND p.code = ts.plan_code)
                    LEFT JOIN LATERAL (
                        SELECT active_students_count, active_teachers_count, storage_used_mb, ai_tokens_used
                        FROM saas_usage_snapshots s
                        WHERE s.tenant_id = t.id
                        ORDER BY s.snapshot_date DESC
                        LIMIT 1
                    ) u ON TRUE
                    ORDER BY t.created_at DESC
                    """
                )
            )
        ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = _serialize_row(r)
        base_price = float(item.get("base_price") or 0)
        cycle = str(item.get("billing_cycle") or "MONTHLY").upper()
        mrr = round(base_price / 12.0, 2) if cycle == "ANNUAL" else (round(base_price / 4.0, 2) if cycle == "TERM" else base_price)
        item["mrr_usd"] = mrr
        out.append(item)
    return out


@super_admin_billing_router.get(
    "/analytics",
    dependencies=[Depends(require_platform_super_admin)],
)
async def get_saas_billing_analytics() -> dict[str, Any]:
    """Computes live platform MRR, ARR, active seats, and billing health from Control Plane tables."""
    subs = await list_all_tenant_subscriptions()
    mrr_usd = sum(
        float(s.get("mrr_usd") or 0)
        for s in subs
        if s.get("status") in {"ACTIVE", "TRIALING", "PAST_DUE"}
    )
    return {
        "mrr_usd": round(mrr_usd, 2),
        "arr_usd": round(mrr_usd * 12.0, 2),
        "total_tenants": len(subs),
        "active_count": sum(1 for s in subs if s.get("status") == "ACTIVE"),
        "trialing_count": sum(1 for s in subs if s.get("status") == "TRIALING"),
        "past_due_count": sum(1 for s in subs if s.get("status") in {"PAST_DUE", "READ_ONLY_GRACE"}),
        "total_students": sum(int(s.get("active_students") or 0) for s in subs),
        "total_teachers": sum(int(s.get("active_teachers") or 0) for s in subs),
        "total_storage_mb": round(sum(float(s.get("storage_used_mb") or 0) for s in subs), 2),
    }


@super_admin_billing_router.get(
    "/invoices",
    dependencies=[Depends(require_platform_super_admin)],
)
async def list_platform_saas_invoices(
    tenant_id: UUID | None = Query(default=None),
    invoice_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[dict[str, Any]]:
    conds: list[str] = ["1=1"]
    params: dict[str, Any] = {"lim": limit}
    if tenant_id is not None:
        conds.append("i.tenant_id = CAST(:tid AS uuid)")
        params["tid"] = str(tenant_id)
    if invoice_status:
        conds.append("i.status = :st")
        params["st"] = invoice_status.strip().upper()

    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT i.id::text AS id, i.invoice_number, i.tenant_id::text AS tenant_id,
                           t.slug AS tenant_slug, t.name_en AS tenant_name_en, t.name_ar AS tenant_name_ar,
                           i.invoice_type, i.status, i.currency_code,
                           i.subtotal_amount, i.discount_amount, i.tax_rate_percent,
                           i.vat_amount, i.total_amount, i.amount_paid,
                           i.due_date, i.issued_at, i.paid_at,
                           i.line_items_json, i.qr_verification_digest, i.qr_payload_base64
                    FROM saas_invoices i
                    JOIN tenants t ON t.id = i.tenant_id
                    WHERE {' AND '.join(conds)}
                    ORDER BY i.issued_at DESC
                    LIMIT :lim
                    """
                ),
                params,
            )
        ).mappings().all()
    return [_serialize_row(r) for r in rows]


@super_admin_billing_router.post("/invoices/{invoice_id}/payments")
async def record_saas_payment_admin(
    invoice_id: UUID,
    payload: SaasPaymentCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    validated_key = validate_uuidv4_idempotency_key(idempotency_key, required=True)
    assert validated_key is not None
    async with ControlSessionLocal() as ctrl_db:
        return await _record_idempotent_invoice_payment(
            ctrl_db,
            invoice_id=str(invoice_id),
            tenant_id=None,
            idempotency_key=validated_key,
            payload=payload,
            recorded_by=actor,
        )


# ------------------------------------------------------------------
# 3. Tenant Self-Service Billing & Payment Endpoints (NEVER LOCKED OUT)
# ------------------------------------------------------------------
@tenant_billing_router.get("/plans")
async def list_available_plans_for_tenant(request: Request) -> list[dict[str, Any]]:
    tenant_rec = await _resolve_billing_tenant_record(request)
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_en, name_ar, description_en, description_ar,
                           billing_cycle, currency_code, base_price, price_per_student, price_per_teacher,
                           included_students, included_teachers, allow_overage_billing,
                           storage_quota_mb, ai_token_quota, trial_days, included_modules_json,
                           allow_external_db, allow_custom_domain, hide_platform_branding, sector_scope
                    FROM saas_plans
                    WHERE is_active = TRUE
                      AND sector_scope IN (:sector, 'BOTH', 'ALL')
                    ORDER BY sort_order ASC, base_price ASC
                    """
                ),
                {"sector": tenant_rec["institution_sector"]},
            )
        ).mappings().all()
    return [_serialize_row(r) for r in rows]


@tenant_billing_router.get("/subscription")
async def get_current_tenant_subscription(
    request: Request,
    current_user: AuthenticatedUser = Depends(require_permission("admin.settings.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    tenant_rec = await _resolve_billing_tenant_record(request)
    ent = await load_tenant_entitlements(tenant_id=tenant_rec["id"])

    active_students = int(
        (await db.execute(text("SELECT COUNT(*) FROM students WHERE status = 'ACTIVE'"))).scalar_one() or 0
    )
    active_teachers = int(
        (await db.execute(text("SELECT COUNT(*) FROM staff_profiles WHERE is_active = TRUE"))).scalar_one() or 0
    )
    storage_mb = float(
        (
            await db.execute(
                text("SELECT COALESCE(SUM(size_bytes), 0) / (1024.0 * 1024.0) FROM media_assets")
            )
        ).scalar_one()
        or 0.0
    )

    return {
        "tenant_id": tenant_rec["id"],
        "slug": tenant_rec["slug"],
        "actor_id": current_user.user_id,
        "entitlements": ent.to_dict() if ent else None,
        "live_usage": {
            "active_students_count": active_students,
            "active_teachers_count": active_teachers,
            "storage_used_mb": round(storage_mb, 2),
        },
    }


@tenant_billing_router.get("/usage")
async def get_tenant_usage_history(
    request: Request,
    days: int = Query(default=30, ge=1, le=365),
    _user: AuthenticatedUser = Depends(require_permission("admin.settings.read")),
) -> list[dict[str, Any]]:
    tenant_rec = await _resolve_billing_tenant_record(request)
    since_date = date.today() - timedelta(days=days)
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT snapshot_date, active_students_count, active_teachers_count,
                           storage_used_mb, ai_tokens_used,
                           billable_overage_students, billable_overage_teachers,
                           calculated_overage_amount, currency_code
                    FROM saas_usage_snapshots
                    WHERE tenant_id = CAST(:tid AS uuid)
                      AND snapshot_date >= :since_date
                    ORDER BY snapshot_date DESC
                    """
                ),
                {"tid": tenant_rec["id"], "since_date": since_date},
            )
        ).mappings().all()
    return [_serialize_row(r) for r in rows]


@tenant_billing_router.get("/invoices")
async def list_tenant_saas_invoices(
    request: Request,
    _user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
) -> list[dict[str, Any]]:
    tenant_rec = await _resolve_billing_tenant_record(request)
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, invoice_number, invoice_type, status,
                           currency_code, billing_period_start, billing_period_end,
                           issued_at, due_date, paid_at,
                           subtotal_amount, discount_amount, tax_rate_percent,
                           vat_amount, total_amount, amount_paid,
                           title_en, title_ar, line_items_json,
                           qr_verification_digest, qr_payload_base64
                    FROM saas_invoices
                    WHERE tenant_id = CAST(:tid AS uuid)
                    ORDER BY issued_at DESC
                    LIMIT 100
                    """
                ),
                {"tid": tenant_rec["id"]},
            )
        ).mappings().all()
    return [_serialize_row(r) for r in rows]


@tenant_billing_router.post("/subscription/change-plan")
async def change_tenant_plan(
    payload: TenantPlanChangeRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("admin.settings.write")),
) -> dict[str, Any]:
    assign_req = TenantSubscriptionAssignRequest(
        plan_code=payload.target_plan_code,
        auto_renew=payload.auto_renew,
        coupon_code=payload.coupon_code,
        issue_invoice=True,
    )
    return await assign_or_update_tenant_subscription(
        tenant_id=UUID(tenant.tenant_id),
        payload=assign_req,
        actor=f"tenant_admin:{current_user.user_id}",
    )


@tenant_billing_router.post("/invoices/{invoice_id}/pay")
async def pay_tenant_saas_invoice(
    invoice_id: UUID,
    payload: SaasPaymentCreateRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(require_permission("finance.payments.write")),
) -> dict[str, Any]:
    """Disabled direct self-settlement endpoint (SCH-CRIT-002).

    Tenants may NOT self-mark SaaS invoices as PAID without verified payment-gateway
    webhook settlement or Platform Super Admin approval.
    """
    _ = (invoice_id, payload, request, idempotency_key, current_user)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=(
            "Direct tenant invoice self-settlement is disabled. "
            "Submit payment via POST /api/v1/billing/checkout or "
            "POST /api/v1/billing/subscription-payments for verified gateway "
            "or platform admin approval."
        ),
    )
