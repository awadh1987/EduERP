"""Three-Tier Pluggable Payment Gateways, Checkout, Idempotent Webhooks & Staff Payouts Router (Phase E10.3).

Exposes:
  1. ERP SaaS Billing (Control Plane):
     - GET  /api/v1/super-admin/payment-gateways
     - PUT  /api/v1/super-admin/payment-gateways
     - PUT  /api/v1/super-admin/payment-gateways/{provider}
     - POST /api/v1/super-admin/payment-gateways/bank-slips/{payment_id}/verify
     - POST /api/v1/billing/checkout
     - POST /api/v1/webhooks/saas-payments/{provider}   (Public, HMAC-SHA256 verified, billing-gate exempt)

  2. Per-Tenant / Per-Student Checkout (Tenant Plane):
     - GET  /api/v1/finance/payment-gateways
     - PUT  /api/v1/finance/payment-gateways
     - PUT  /api/v1/finance/payment-gateways/{provider}
     - POST /api/v1/finance/online-checkout
     - POST /api/v1/webhooks/tenant-payments/{tenant_slug}/{provider}  (Public, HMAC-SHA256 verified, billing-gate exempt)

  3. Per-Teacher / Staff Disbursement (Tenant Plane):
     - GET  /api/v1/hr/staff/{staff_id}/payout-method
     - PUT  /api/v1/hr/staff/{staff_id}/payout-method
     - POST /api/v1/hr/payroll/{run_id}/disburse
"""
from __future__ import annotations

import base64
import os
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.payment_providers import (
    list_provider_catalog_dicts,
    resolve_confined_proof_file,
)
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
    require_permission,
)
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    extract_host_lookup,
    get_tenant_db,
    get_tenant_sessionmaker,
    resolve_tenant,
)
from app.modules.admin_cms.super_admin_and_cms_router import require_platform_super_admin
from app.modules.payments.service import (
    PAYROLL_LIABILITY_GL_ACCOUNT,
    disburse_payroll_run_with_payouts,
    get_staff_payout_method,
    initiate_saas_invoice_checkout,
    initiate_student_online_checkout,
    list_active_platform_payment_methods_for_tenants,
    list_platform_payment_gateways,
    list_tenant_payment_gateways,
    process_saas_payment_webhook,
    process_tenant_payment_webhook,
    resolve_tenant_by_slug,
    submit_tenant_subscription_payment_request,
    test_platform_payment_gateway_config,
    upsert_platform_payment_gateway,
    upsert_staff_payout_method,
    upsert_tenant_payment_gateway,
    verify_saas_bank_transfer_slip,
)

super_admin_payment_gateways_router = APIRouter(
    prefix="/api/v1/super-admin/payment-gateways",
    tags=["Super Admin SaaS Payment Gateways"],
)

saas_billing_checkout_router = APIRouter(
    prefix="/api/v1/billing",
    tags=["Tenant SaaS Billing Checkout"],
)

finance_payment_gateways_router = APIRouter(
    prefix="/api/v1/finance",
    tags=["School Payment Gateways & Student Checkout"],
)

hr_payouts_router = APIRouter(
    prefix="/api/v1/hr",
    tags=["HR Staff Payout Methods & Payroll Disbursement"],
)

public_payment_webhooks_router = APIRouter(
    prefix="/api/v1/webhooks",
    tags=["Payment Gateway Webhooks"],
)


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class PlatformPaymentGatewayUpsertRequest(BaseModel):
    provider: str = Field(..., min_length=2, max_length=50)
    adapter_type: Literal[
        "STRIPE", "REGIONAL_CARD", "MOBILE_WALLET", "BANK_TRANSFER", "CASH", "CHEQUE"
    ] | None = None
    display_name_en: str = Field(..., min_length=2, max_length=150)
    display_name_ar: str = Field(..., min_length=2, max_length=150)
    is_enabled: bool = True
    is_sandbox: bool = True
    supported_currencies: list[str] = Field(default_factory=lambda: ["USD", "SAR", "YER"])
    public_config_json: dict[str, Any] = Field(default_factory=dict)
    credentials: dict[str, Any] | None = None


class SaasBankSlipVerifyRequest(BaseModel):
    decision: Literal["VERIFIED", "REJECTED"]
    notes: str | None = Field(default=None, max_length=500)


class PlatformGatewayTestRequest(BaseModel):
    provider: str = Field(..., min_length=2, max_length=50)
    is_sandbox: bool | None = None
    supported_currencies: list[str] | None = None
    public_config_json: dict[str, Any] | None = None
    credentials: dict[str, Any] | None = None


class SaasBillingCheckoutRequest(BaseModel):
    invoice_id: UUID
    provider: str = Field(..., min_length=2, max_length=50)
    amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    return_url: str | None = Field(default=None, max_length=500)
    customer_email: str | None = Field(default=None, max_length=255)
    customer_phone: str | None = Field(default=None, max_length=50)
    proof_attachment_url: str | None = Field(default=None, max_length=500)
    slip_filename: str | None = Field(default=None, max_length=200)
    slip_content_base64: str | None = None
    bank_reference: str | None = Field(default=None, max_length=120)


class TenantPaymentGatewayUpsertRequest(BaseModel):
    provider: str = Field(..., min_length=2, max_length=50)
    adapter_type: Literal[
        "STRIPE", "REGIONAL_CARD", "MOBILE_WALLET", "BANK_TRANSFER", "CASH", "CHEQUE"
    ] | None = None
    display_name_en: str = Field(..., min_length=2, max_length=150)
    display_name_ar: str = Field(..., min_length=2, max_length=150)
    is_enabled: bool = True
    is_sandbox: bool = True
    supported_purposes: list[
        Literal["STUDENT_INVOICE", "INSTALLMENT", "CANTEEN_WALLET", "REMOTE_EXAM", "REGISTRATION_FEE"]
    ] = Field(
        default_factory=lambda: [
            "STUDENT_INVOICE",
            "INSTALLMENT",
            "CANTEEN_WALLET",
            "REMOTE_EXAM",
            "REGISTRATION_FEE",
        ]
    )
    supported_currencies: list[str] = Field(default_factory=lambda: ["YER", "SAR", "USD"])
    public_config_json: dict[str, Any] = Field(default_factory=dict)
    credentials: dict[str, Any] | None = None
    gl_clearing_account_code: str = Field(default="1103", min_length=3, max_length=20)


class StudentOnlineCheckoutRequest(BaseModel):
    provider: str = Field(..., min_length=2, max_length=50)
    payment_purpose: Literal[
        "STUDENT_INVOICE", "INSTALLMENT", "CANTEEN_WALLET", "REMOTE_EXAM", "REGISTRATION_FEE"
    ] = "STUDENT_INVOICE"
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    currency_code: str | None = Field(default=None, min_length=3, max_length=8)
    student_id: UUID | None = None
    invoice_id: UUID | None = None
    campus_id: UUID | None = None
    return_url: str | None = Field(default=None, max_length=500)
    customer_email: str | None = Field(default=None, max_length=255)
    customer_phone: str | None = Field(default=None, max_length=50)
    proof_attachment_url: str | None = Field(default=None, max_length=500)
    slip_filename: str | None = Field(default=None, max_length=200)
    slip_content_base64: str | None = None
    bank_reference: str | None = Field(default=None, max_length=120)
    cheque_number: str | None = Field(default=None, max_length=80)
    drawer_bank: str | None = Field(default=None, max_length=120)
    maturity_date: str | None = Field(default=None, max_length=32)


class StaffPayoutMethodUpsertRequest(BaseModel):
    payout_method: Literal["BANK_WPS", "MOBILE_WALLET", "CASH_VOUCHER", "CHEQUE"]
    account_holder_name: str = Field(..., min_length=2, max_length=200)
    currency_code: str = Field(default="YER", min_length=3, max_length=8)
    bank_code: str | None = Field(default=None, max_length=32)
    bank_name: str | None = Field(default=None, max_length=150)
    iban: str | None = Field(default=None, max_length=64)
    account_number: str | None = Field(default=None, max_length=64)
    wallet_provider: str | None = Field(default=None, max_length=50)
    wallet_number: str | None = Field(default=None, max_length=50)
    national_id: str | None = Field(default=None, max_length=50)
    is_verified: bool = False


class PayrollChannelDisburseRequest(BaseModel):
    disbursement_date: date | None = None
    liability_account_code: str = Field(default=PAYROLL_LIABILITY_GL_ACCOUNT, min_length=3, max_length=20)


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
def _decode_optional_base64_slip(raw_b64: str | None) -> bytes | None:
    if not raw_b64 or not raw_b64.strip():
        return None
    try:
        return base64.b64decode(raw_b64.strip(), validate=True)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid base64 encoding for slip_content_base64.",
        ) from exc


async def _resolve_billing_tenant(request: Request) -> dict[str, Any]:
    """Resolves tenant from Control Plane even during PAST_DUE / READ_ONLY_GRACE / SUSPENDED."""
    slug, custom_domain = extract_host_lookup(request)
    async with ControlSessionLocal() as ctrl_db:
        if slug:
            row = (
                await ctrl_db.execute(
                    text(
                        "SELECT id::text AS id, slug, custom_domain, currency_code FROM tenants WHERE slug = :slug LIMIT 1"
                    ),
                    {"slug": slug},
                )
            ).mappings().first()
        else:
            row = (
                await ctrl_db.execute(
                    text(
                        "SELECT id::text AS id, slug, custom_domain, currency_code FROM tenants WHERE LOWER(custom_domain) = :dom LIMIT 1"
                    ),
                    {"dom": (custom_domain or "").lower()},
                )
            ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="School tenant not found.")
    return dict(row)


# ------------------------------------------------------------------
# 1. Super Admin Platform Payment Gateways & SaaS Checkout
# ------------------------------------------------------------------
@super_admin_payment_gateways_router.get("")
async def get_platform_payment_gateways(
    _admin: str = Depends(require_platform_super_admin),
) -> list[dict[str, Any]]:
    async with ControlSessionLocal() as ctrl_db:
        return await list_platform_payment_gateways(ctrl_db)


@super_admin_payment_gateways_router.get("/catalog")
async def get_platform_payment_gateway_catalog(
    _admin: str = Depends(require_platform_super_admin),
) -> list[dict[str, Any]]:
    return list_provider_catalog_dicts()


@super_admin_payment_gateways_router.post("/test-config")
async def test_platform_payment_gateway_draft(
    payload: PlatformGatewayTestRequest,
    _admin: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        return await test_platform_payment_gateway_config(
            ctrl_db,
            provider=payload.provider,
            public_config_json=payload.public_config_json,
            credentials=payload.credentials,
            supported_currencies=payload.supported_currencies,
            is_sandbox=payload.is_sandbox,
        )


@super_admin_payment_gateways_router.post("/{provider}/test")
async def test_platform_payment_gateway_by_provider(
    provider: str,
    payload: PlatformGatewayTestRequest | None = None,
    _admin: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        return await test_platform_payment_gateway_config(
            ctrl_db,
            provider=provider,
            public_config_json=payload.public_config_json if payload else None,
            credentials=payload.credentials if payload else None,
            supported_currencies=payload.supported_currencies if payload else None,
            is_sandbox=payload.is_sandbox if payload else None,
        )


@super_admin_payment_gateways_router.get("/proofs/{filename}")
async def get_platform_subscription_proof_file(
    filename: str,
    _admin: str = Depends(require_platform_super_admin),
) -> FileResponse:
    try:
        path, mime = resolve_confined_proof_file(
            scope_slug="platform",
            subfolder="subscription_proofs",
            filename=filename,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proof file not found.") from exc
    return FileResponse(path, media_type=mime)


@super_admin_payment_gateways_router.put("")
async def put_platform_payment_gateway(
    payload: PlatformPaymentGatewayUpsertRequest,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        try:
            return await upsert_platform_payment_gateway(
                ctrl_db,
                provider=payload.provider,
                adapter_type=payload.adapter_type,
                display_name_en=payload.display_name_en,
                display_name_ar=payload.display_name_ar,
                is_enabled=payload.is_enabled,
                is_sandbox=payload.is_sandbox,
                supported_currencies=payload.supported_currencies,
                public_config_json=payload.public_config_json,
                credentials=payload.credentials,
                updated_by=admin_label,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@super_admin_payment_gateways_router.put("/{provider}")
async def put_platform_payment_gateway_by_provider(
    provider: str,
    payload: PlatformPaymentGatewayUpsertRequest,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        try:
            return await upsert_platform_payment_gateway(
                ctrl_db,
                provider=provider,
                adapter_type=payload.adapter_type,
                display_name_en=payload.display_name_en,
                display_name_ar=payload.display_name_ar,
                is_enabled=payload.is_enabled,
                is_sandbox=payload.is_sandbox,
                supported_currencies=payload.supported_currencies,
                public_config_json=payload.public_config_json,
                credentials=payload.credentials,
                updated_by=admin_label,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@super_admin_payment_gateways_router.delete("/{provider}")
async def delete_platform_payment_gateway(
    provider: str,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text("DELETE FROM platform_payment_gateways WHERE UPPER(provider) = UPPER(:p) RETURNING provider"),
                {"p": provider.strip()},
            )
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Platform payment gateway not found.")
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_audit_logs (actor_label, action, resource_type, resource_id, new_values)
                VALUES (:actor, 'PLATFORM_GATEWAY_DELETED', 'platform_payment_gateways', :p, CAST(:vals AS jsonb))
                """
            ),
            {"actor": admin_label, "p": row["provider"], "vals": '{"deleted": true}'},
        )
        await ctrl_db.commit()
    return {"status": "deleted", "provider": row["provider"]}


@super_admin_payment_gateways_router.get("/bank-slips")
@super_admin_payment_gateways_router.get("/subscription-payments")
async def list_platform_bank_slips(
    slip_status: str | None = Query(default=None, alias="status"),
    _admin: str = Depends(require_platform_super_admin),
) -> list[dict[str, Any]]:
    conds = [
        "(p.payment_method IN ('BANK_TRANSFER', 'LOCAL_WALLET', 'CASH', 'CHEQUE') "
        "OR p.proof_attachment_url IS NOT NULL "
        "OR p.verification_status = 'PENDING_VERIFICATION')"
    ]
    params: dict[str, Any] = {}
    if slip_status:
        st_norm = slip_status.strip().upper()
        conds.append("(p.verification_status = :st OR p.status = :st)")
        params["st"] = st_norm
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    f"""
                    SELECT p.id::text AS payment_id,
                           p.tenant_id::text AS tenant_id,
                           t.slug AS tenant_slug,
                           t.name_en AS tenant_name_en,
                           t.name_ar AS tenant_name_ar,
                           p.invoice_id::text AS invoice_id,
                           i.invoice_number,
                           p.amount,
                           p.currency_code,
                           p.payment_method,
                           COALESCE(p.gateway_provider, p.payment_method) AS gateway_provider,
                           COALESCE(p.provider_reference, '') AS bank_reference,
                           COALESCE(p.proof_attachment_url, '') AS proof_attachment_url,
                           p.status AS payment_status,
                           p.verification_status,
                           p.verified_by,
                           p.verified_at,
                           COALESCE(p.metadata_json, '{{}}'::jsonb) AS metadata_json,
                           p.created_at
                    FROM saas_payments p
                    JOIN tenants t ON t.id = p.tenant_id
                    LEFT JOIN saas_invoices i ON i.id = p.invoice_id
                    WHERE {' AND '.join(conds)}
                    ORDER BY
                        CASE WHEN p.verification_status = 'PENDING_VERIFICATION' THEN 0 ELSE 1 END,
                        p.created_at DESC
                    LIMIT 150
                    """
                ),
                params,
            )
        ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        meta = item.pop("metadata_json", None) or {}
        if isinstance(meta, str):
            try:
                import json as _json
                meta = _json.loads(meta)
            except ValueError:
                meta = {}
        if item.get("amount") is not None:
            item["amount"] = float(item["amount"])
        if item.get("created_at") is not None and hasattr(item["created_at"], "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        if item.get("verified_at") is not None and hasattr(item["verified_at"], "isoformat"):
            item["verified_at"] = item["verified_at"].isoformat()
        item["status"] = item.get("verification_status") or item.get("payment_status") or "PENDING_VERIFICATION"
        item["payer_phone_or_account"] = meta.get("payer_phone_or_account")
        item["notes"] = meta.get("verification_notes") or meta.get("rejection_notes") or meta.get("notes")
        item["provider_name_ar"] = meta.get("provider_name_ar")
        item["provider_name_en"] = meta.get("provider_name_en")
        item["slip_filename"] = os.path.basename(str(item.get("proof_attachment_url") or "")) or ""
        out.append(item)
    return out


@super_admin_payment_gateways_router.post("/bank-slips/{payment_id}/verify")
@super_admin_payment_gateways_router.post("/subscription-payments/{payment_id}/verify")
async def verify_platform_bank_slip_endpoint(
    payment_id: UUID,
    payload: SaasBankSlipVerifyRequest,
    admin_label: str = Depends(require_platform_super_admin),
) -> dict[str, Any]:
    async with ControlSessionLocal() as ctrl_db:
        return await verify_saas_bank_transfer_slip(
            ctrl_db,
            payment_id=str(payment_id),
            decision=payload.decision,
            actor_label=admin_label,
            notes=payload.notes,
        )


@saas_billing_checkout_router.get("/payment-methods")
async def list_tenant_visible_platform_payment_methods(
    request: Request,
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
) -> list[dict[str, Any]]:
    """Returns enabled platform payment methods (ZERO secrets) so authenticated tenant admins can settle SaaS subscriptions."""
    tenant_rec = await _resolve_billing_tenant(request)
    if tenant_rec["id"] != current_user.tenant_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-tenant billing access forbidden.")
    async with ControlSessionLocal() as ctrl_db:
        return await list_active_platform_payment_methods_for_tenants(ctrl_db)


@saas_billing_checkout_router.get("/subscription-payments")
async def list_tenant_subscription_payments(
    request: Request,
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
) -> list[dict[str, Any]]:
    """Lists this tenant's submitted SaaS subscription payments and verification statuses."""
    tenant_rec = await _resolve_billing_tenant(request)
    if tenant_rec["id"] != current_user.tenant_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-tenant billing access forbidden.")
    async with ControlSessionLocal() as ctrl_db:
        rows = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT p.id::text AS payment_id,
                           p.invoice_id::text AS invoice_id,
                           i.invoice_number,
                           COALESCE(p.gateway_provider, p.payment_method) AS provider,
                           p.payment_method,
                           p.amount,
                           p.currency_code,
                           COALESCE(p.provider_reference, '') AS reference_no,
                           p.proof_attachment_url,
                           p.status,
                           p.verification_status,
                           COALESCE(p.metadata_json, '{}'::jsonb) AS metadata_json,
                           p.created_at,
                           p.verified_at
                    FROM saas_payments p
                    LEFT JOIN saas_invoices i ON i.id = p.invoice_id
                    WHERE p.tenant_id = CAST(:tid AS uuid)
                    ORDER BY p.created_at DESC
                    LIMIT 50
                    """
                ),
                {"tid": tenant_rec["id"]},
            )
        ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        meta = item.pop("metadata_json", None) or {}
        if item.get("amount") is not None:
            item["amount"] = float(item["amount"])
        if item.get("created_at") is not None and hasattr(item["created_at"], "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        if item.get("verified_at") is not None and hasattr(item["verified_at"], "isoformat"):
            item["verified_at"] = item["verified_at"].isoformat()
        item["payer_phone_or_account"] = meta.get("payer_phone_or_account")
        item["notes"] = meta.get("rejection_notes") or meta.get("verification_notes") or meta.get("notes")
        out.append(item)
    return out


@saas_billing_checkout_router.post("/subscription-payments", status_code=status.HTTP_201_CREATED)
async def submit_tenant_subscription_payment_endpoint(
    request: Request,
    provider: str = Form(...),
    amount: Decimal = Form(...),
    currency_code: str = Form("USD"),
    reference_no: str = Form(...),
    payer_phone_or_account: str | None = Form(default=None),
    invoice_id: UUID | None = Form(default=None),
    notes: str | None = Form(default=None),
    proof_file: UploadFile | None = File(default=None),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(require_permission("finance.payments.write")),
) -> dict[str, Any]:
    """Submits a SaaS subscription wallet/bank remittance with optional magic-byte-validated receipt upload."""
    tenant_rec = await _resolve_billing_tenant(request)
    if tenant_rec["id"] != current_user.tenant_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-tenant billing access forbidden.")
    proof_bytes: bytes | None = None
    proof_filename: str | None = None
    if proof_file is not None and proof_file.filename:
        proof_bytes = await proof_file.read()
        proof_filename = proof_file.filename

    async with ControlSessionLocal() as ctrl_db:
        return await submit_tenant_subscription_payment_request(
            ctrl_db,
            tenant_id=tenant_rec["id"],
            tenant_slug=tenant_rec["slug"],
            provider=provider,
            amount=amount,
            currency_code=currency_code,
            reference_no=reference_no,
            payer_phone_or_account=payer_phone_or_account,
            invoice_id=str(invoice_id) if invoice_id else None,
            notes=notes,
            proof_bytes=proof_bytes,
            proof_filename=proof_filename,
            idempotency_key=idempotency_key,
            recorded_by=f"tenant_user:{current_user.user_id}",
        )


@saas_billing_checkout_router.post("/checkout", status_code=status.HTTP_201_CREATED)
async def create_saas_billing_checkout(
    request: Request,
    payload: SaasBillingCheckoutRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    current_user: AuthenticatedUser = Depends(require_permission("finance.payments.write")),
) -> dict[str, Any]:
    """Initiates SaaS invoice online payment or confined bank-transfer slip submission (never blocked by billing gate)."""
    tenant_rec = await _resolve_billing_tenant(request)
    if tenant_rec["id"] != current_user.tenant_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cross-tenant billing access forbidden.")
    slip_bytes = _decode_optional_base64_slip(payload.slip_content_base64)
    async with ControlSessionLocal() as ctrl_db:
        return await initiate_saas_invoice_checkout(
            ctrl_db,
            tenant_id=tenant_rec["id"],
            tenant_slug=tenant_rec["slug"],
            invoice_id=str(payload.invoice_id),
            provider=payload.provider,
            idempotency_key=idempotency_key,
            amount=payload.amount,
            return_url=payload.return_url,
            customer_email=payload.customer_email,
            customer_phone=payload.customer_phone,
            proof_attachment_url=payload.proof_attachment_url,
            slip_bytes=slip_bytes,
            slip_filename=payload.slip_filename,
            bank_reference=payload.bank_reference,
            recorded_by=f"tenant_user:{current_user.user_id}",
        )


# ------------------------------------------------------------------
# 2. Per-Tenant / Per-Student Payment Gateways & Checkout
# ------------------------------------------------------------------
@finance_payment_gateways_router.get("/payment-gateways")
async def get_tenant_payment_gateways(
    _current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    return await list_tenant_payment_gateways(db)


@finance_payment_gateways_router.put("/payment-gateways")
async def put_tenant_payment_gateway(
    payload: TenantPaymentGatewayUpsertRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    try:
        return await upsert_tenant_payment_gateway(
            db,
            provider=payload.provider,
            adapter_type=payload.adapter_type,
            display_name_en=payload.display_name_en,
            display_name_ar=payload.display_name_ar,
            is_enabled=payload.is_enabled,
            is_sandbox=payload.is_sandbox,
            supported_purposes=list(payload.supported_purposes),
            supported_currencies=payload.supported_currencies,
            public_config_json=payload.public_config_json,
            credentials=payload.credentials,
            gl_clearing_account_code=payload.gl_clearing_account_code,
            updated_by_user_id=current_user.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@finance_payment_gateways_router.put("/payment-gateways/{provider}")
async def put_tenant_payment_gateway_by_provider(
    provider: str,
    payload: TenantPaymentGatewayUpsertRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    try:
        return await upsert_tenant_payment_gateway(
            db,
            provider=provider,
            adapter_type=payload.adapter_type,
            display_name_en=payload.display_name_en,
            display_name_ar=payload.display_name_ar,
            is_enabled=payload.is_enabled,
            is_sandbox=payload.is_sandbox,
            supported_purposes=list(payload.supported_purposes),
            supported_currencies=payload.supported_currencies,
            public_config_json=payload.public_config_json,
            credentials=payload.credentials,
            gl_clearing_account_code=payload.gl_clearing_account_code,
            updated_by_user_id=current_user.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@finance_payment_gateways_router.delete("/payment-gateways/{provider}")
async def delete_tenant_payment_gateway(
    provider: str,
    _current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM tenant_payment_gateways WHERE LOWER(provider) = LOWER(:prov) RETURNING provider"),
        {"prov": provider.strip()},
    )
    deleted = res.scalar_one_or_none()
    if not deleted:
        raise HTTPException(status_code=404, detail="Tenant payment gateway not found.")
    await db.commit()
    return {"status": "deleted", "provider": deleted}


@finance_payment_gateways_router.post("/online-checkout", status_code=status.HTTP_201_CREATED)
async def create_student_online_checkout_endpoint(
    payload: StudentOnlineCheckoutRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Initiates student online payment (invoices, installments, canteen wallet, remote exam, or registration fee)."""
    is_finance_staff = has_permission(current_user.permissions, "finance.receipts.write")
    is_parent_portal = has_permission(current_user.permissions, "portal.receipts.upload")
    if not is_finance_staff and not is_parent_portal:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing required permission: finance.receipts.write or portal.receipts.upload",
        )

    if not is_finance_staff and payload.student_id is not None:
        linked = (
            await db.execute(
                text(
                    """
                    SELECT 1
                    FROM student_guardians sg
                    JOIN guardians g ON g.id = sg.guardian_id
                    WHERE sg.student_id = :sid AND g.user_id = :uid
                    """
                ),
                {"sid": payload.student_id, "uid": current_user.user_id},
            )
        ).scalar_one_or_none()
        if not linked:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Parents may only initiate payments for their linked children.",
            )
    elif is_finance_staff and payload.campus_id is not None:
        assert_campus_access(current_user, payload.campus_id)

    slip_bytes = _decode_optional_base64_slip(payload.slip_content_base64)
    return await initiate_student_online_checkout(
        db,
        tenant=tenant,
        provider=payload.provider,
        payment_purpose=payload.payment_purpose,
        amount=payload.amount,
        currency_code=payload.currency_code,
        idempotency_key=idempotency_key,
        student_id=str(payload.student_id) if payload.student_id else None,
        invoice_id=str(payload.invoice_id) if payload.invoice_id else None,
        campus_id=str(payload.campus_id) if payload.campus_id else None,
        return_url=payload.return_url,
        customer_email=payload.customer_email,
        customer_phone=payload.customer_phone,
        proof_attachment_url=payload.proof_attachment_url,
        slip_bytes=slip_bytes,
        slip_filename=payload.slip_filename,
        bank_reference=payload.bank_reference,
        cheque_number=payload.cheque_number,
        drawer_bank=payload.drawer_bank,
        maturity_date=payload.maturity_date,
        actor_user_id=current_user.user_id,
    )


# ------------------------------------------------------------------
# 3. Per-Teacher / Staff Payout Methods & Payroll Disbursement
# ------------------------------------------------------------------
async def _assert_staff_campus_access(
    db: AsyncSession,
    *,
    staff_id: UUID,
    current_user: AuthenticatedUser,
    allow_self: bool = False,
) -> bool:
    row = (
        await db.execute(
            text("SELECT campus_id, user_id::text AS user_id FROM staff_profiles WHERE id = :sid LIMIT 1"),
            {"sid": staff_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found.")
    is_self = bool(row["user_id"] and row["user_id"] == current_user.user_id)
    if allow_self and is_self:
        return True
    assert_campus_access(current_user, row["campus_id"])
    return is_self


@hr_payouts_router.get("/staff/{staff_id}/payout-method")
async def get_staff_payout_method_endpoint(
    staff_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    is_self = await _assert_staff_campus_access(db, staff_id=staff_id, current_user=current_user, allow_self=True)
    if not is_self and not has_permission(current_user.permissions, "hr.payroll.read"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing hr.payroll.read permission.")
    return await get_staff_payout_method(db, staff_id=str(staff_id))


@hr_payouts_router.put("/staff/{staff_id}/payout-method")
async def put_staff_payout_method_endpoint(
    staff_id: UUID,
    payload: StaffPayoutMethodUpsertRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    is_self = await _assert_staff_campus_access(db, staff_id=staff_id, current_user=current_user, allow_self=True)
    if not is_self and not has_permission(current_user.permissions, "hr.payroll.write"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing hr.payroll.write permission.")
    return await upsert_staff_payout_method(
        db,
        staff_id=str(staff_id),
        payout_method=payload.payout_method,
        account_holder_name=payload.account_holder_name,
        currency_code=payload.currency_code,
        bank_code=payload.bank_code,
        bank_name=payload.bank_name,
        iban=payload.iban,
        account_number=payload.account_number,
        wallet_provider=payload.wallet_provider,
        wallet_number=payload.wallet_number,
        national_id=payload.national_id,
        is_verified=payload.is_verified if not is_self else False,
        updated_by_user_id=current_user.user_id,
    )


@hr_payouts_router.post("/payroll/{run_id}/disburse")
async def disburse_payroll_run_endpoint(
    run_id: UUID,
    payload: PayrollChannelDisburseRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Disburses an approved payroll run generating WPS CSV, wallet batch payloads & balanced Payroll GL."""
    run = (
        await db.execute(
            text("SELECT campus_id FROM payroll_runs WHERE id = :rid LIMIT 1"),
            {"rid": run_id},
        )
    ).mappings().first()
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll run not found.")
    assert_campus_access(current_user, run["campus_id"])

    return await disburse_payroll_run_with_payouts(
        db,
        tenant=tenant,
        run_id=str(run_id),
        idempotency_key=idempotency_key,
        disbursement_date=payload.disbursement_date,
        actor_user_id=current_user.user_id,
        liability_account_code=payload.liability_account_code,
    )


# ------------------------------------------------------------------
# 4. Public Idempotent Payment Webhooks (Billing-Gate Exempt, HMAC-SHA256 Verified)
# ------------------------------------------------------------------
@public_payment_webhooks_router.post("/saas-payments/{provider}")
async def saas_payment_webhook_endpoint(
    provider: str,
    request: Request,
) -> dict[str, Any]:
    raw_body = await request.body()
    headers = dict(request.headers.items())
    async with ControlSessionLocal() as ctrl_db:
        return await process_saas_payment_webhook(
            ctrl_db,
            provider=provider,
            raw_body=raw_body,
            headers=headers,
        )


@public_payment_webhooks_router.post("/tenant-payments/{tenant_slug}/{provider}")
async def tenant_payment_webhook_endpoint(
    tenant_slug: str,
    provider: str,
    request: Request,
) -> dict[str, Any]:
    raw_body = await request.body()
    headers = dict(request.headers.items())
    tenant = await resolve_tenant_by_slug(tenant_slug)
    session_maker = get_tenant_sessionmaker(tenant)
    async with session_maker() as db:
        try:
            return await process_tenant_payment_webhook(
                db,
                tenant=tenant,
                provider=provider,
                raw_body=raw_body,
                headers=headers,
            )
        except Exception:
            await db.rollback()
            raise
