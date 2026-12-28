"""Tenant Payment Methods, Student Portal Checkout, Transfer-Proof Upload & Accountant Verification Queue (Phase P6).

Exposes:
  1. Tenant Finance Admin (`/api/v1/finance/...`):
     - GET    /api/v1/finance/payment-methods/catalog
     - GET    /api/v1/finance/payment-methods/gl-accounts
     - GET    /api/v1/finance/payment-methods
     - POST   /api/v1/finance/payment-methods
     - PUT    /api/v1/finance/payment-methods/{method_id}
     - PATCH  /api/v1/finance/payment-methods/{method_id}/toggle
     - DELETE /api/v1/finance/payment-methods/{method_id}
     - POST   /api/v1/finance/payment-methods/{method_id}/test
     - GET    /api/v1/finance/payment-submissions
     - POST   /api/v1/finance/payment-submissions/{submission_id}/approve
     - POST   /api/v1/finance/payment-submissions/{submission_id}/reject
     - GET    /api/v1/finance/payment-proofs/{tenant_slug}/{filename}

  2. Student / Guardian Portal (`/api/v1/portal/...`):
     - GET    /api/v1/portal/payment-methods
     - GET    /api/v1/portal/payments/submissions
     - POST   /api/v1/portal/payments/submit
     - GET    /api/v1/portal/payments/receipts/{receipt_id}/pdf
"""
from __future__ import annotations

import json
import os
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.payment_providers import (
    build_masked_secrets_summary,
    get_provider_definition,
    list_provider_catalog_dicts,
    resolve_confined_proof_file,
    validate_and_store_payment_proof,
    validate_provider_configuration,
)
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
)
from app.core.state_machines import validate_invoice_transition
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.finance.gl_service import (
    ACCOUNT_BANK_CURRENT,
    ACCOUNT_MAIN_CASH,
    ACCOUNT_ONLINE_CLEARING,
    compute_base_currency_amount,
    post_receipt_journal,
    quantize_fx,
    quantize_money,
    resolve_locked_fx_rate,
)
from app.modules.payments.service import decrypt_vault_payload, encrypt_vault_payload

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media")).resolve()

tenant_payment_methods_router = APIRouter(
    prefix="/api/v1/finance",
    tags=["Tenant Payment Methods & Verification Queue"],
)

portal_payments_router = APIRouter(
    prefix="/api/v1/portal",
    tags=["Student & Guardian Portal Payments"],
)

CATEGORY_TO_RECEIPT_METHOD: dict[str, str] = {
    "MOBILE_WALLET": "MOBILE_WALLET",
    "BANK_TRANSFER": "BANK_TRANSFER",
    "CARD_GATEWAY": "ONLINE_GATEWAY",
    "CASHIER_POS": "CASH",
}


# ------------------------------------------------------------------
# Schemas
# ------------------------------------------------------------------
class TenantPaymentMethodUpsertRequest(BaseModel):
    provider_code: str = Field(..., min_length=2, max_length=64)
    category: Literal["MOBILE_WALLET", "BANK_TRANSFER", "CARD_GATEWAY", "CASHIER_POS"] | None = None
    name_ar: str = Field(..., min_length=2, max_length=160)
    name_en: str = Field(..., min_length=2, max_length=160)
    supported_currencies: list[str] = Field(default_factory=lambda: ["YER", "SAR", "USD"])
    public_config: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, Any] | None = None
    gl_account_id: UUID | None = None
    gl_account_code: str | None = Field(default=None, max_length=20)
    is_enabled: bool = True
    is_sandbox: bool = True
    allow_portal_checkout: bool = True
    require_transfer_proof: bool = True
    sort_order: int = 100


class TenantPaymentMethodToggleRequest(BaseModel):
    is_enabled: bool | None = None
    is_sandbox: bool | None = None
    allow_portal_checkout: bool | None = None
    require_transfer_proof: bool | None = None


class TenantPaymentMethodTestRequest(BaseModel):
    public_config: dict[str, Any] | None = None
    secrets: dict[str, Any] | None = None
    supported_currencies: list[str] | None = None
    is_sandbox: bool | None = None


class PaymentSubmissionReviewRequest(BaseModel):
    review_note: str | None = Field(default=None, max_length=600)


# ------------------------------------------------------------------
# Permission & Serialization Helpers
# ------------------------------------------------------------------
def _require_any_permission(user: AuthenticatedUser, perms: tuple[str, ...]) -> None:
    if any(has_permission(user.permissions, p) for p in perms):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Missing required permission (one of: {', '.join(perms)}).",
    )


def _parse_json_obj(val: Any) -> dict[str, Any]:
    if isinstance(val, dict):
        return val
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def _parse_json_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).upper() for x in val]
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            return [str(x).upper() for x in parsed] if isinstance(parsed, list) else []
        except ValueError:
            return []
    return []


def _serialize_tenant_payment_method(
    row: Any,
    *,
    include_secret_meta: bool = True,
) -> dict[str, Any]:
    r = dict(row)
    prov_code = str(r["provider_code"]).upper()
    defn = get_provider_definition(prov_code)
    pub_cfg = _parse_json_obj(r.get("public_config"))
    currencies = _parse_json_list(r.get("supported_currencies"))

    out: dict[str, Any] = {
        "id": str(r["id"]),
        "provider_code": prov_code,
        "category": str(r["category"]).upper(),
        "settlement_flow": defn.settlement_flow if defn else "HYBRID",
        "accent_color": defn.accent_color if defn else "#4F46E5",
        "name_ar": r["name_ar"],
        "name_en": r["name_en"],
        "supported_currencies": currencies,
        "public_config": pub_cfg,
        "is_enabled": bool(r.get("is_enabled", False)),
        "is_sandbox": bool(r.get("is_sandbox", True)),
        "allow_portal_checkout": bool(r.get("allow_portal_checkout", True)),
        "require_transfer_proof": bool(r.get("require_transfer_proof", True)),
        "sort_order": int(r.get("sort_order", 100)),
    }

    if include_secret_meta:
        enc = r.get("encrypted_secrets")
        decrypted = decrypt_vault_payload(enc) if enc else {}
        sec_summary = build_masked_secrets_summary(decrypted)
        out.update(
            {
                "gl_account_id": str(r["gl_account_id"]) if r.get("gl_account_id") else None,
                "gl_account_code": r.get("gl_account_code"),
                "gl_account_name_ar": r.get("gl_account_name_ar"),
                "gl_account_name_en": r.get("gl_account_name_en"),
                "has_secret": sec_summary["has_secret"],
                "secret_masked": sec_summary["secret_masked"],
                "masked_secrets": sec_summary["masked_secrets"],
                "configured_secret_keys": sec_summary["configured_secret_keys"],
                "created_at": (
                    r["created_at"].isoformat() if hasattr(r.get("created_at"), "isoformat") else r.get("created_at")
                ),
                "updated_at": (
                    r["updated_at"].isoformat() if hasattr(r.get("updated_at"), "isoformat") else r.get("updated_at")
                ),
            }
        )
    return out


async def _resolve_gl_account_id(
    db: AsyncSession,
    *,
    gl_account_id: UUID | None,
    gl_account_code: str | None,
    category: str,
) -> UUID | None:
    if gl_account_id is not None:
        exists = (
            await db.execute(
                text("SELECT id FROM gl_accounts WHERE id = :id AND is_active = TRUE LIMIT 1"),
                {"id": gl_account_id},
            )
        ).scalar_one_or_none()
        if not exists:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Selected GL account does not exist or is inactive.",
            )
        return exists

    target_code = (gl_account_code or "").strip()
    if not target_code:
        if category == "CASHIER_POS":
            target_code = ACCOUNT_MAIN_CASH
        elif category == "BANK_TRANSFER":
            target_code = ACCOUNT_BANK_CURRENT
        else:
            target_code = ACCOUNT_ONLINE_CLEARING

    found = (
        await db.execute(
            text("SELECT id FROM gl_accounts WHERE code = :code AND is_active = TRUE LIMIT 1"),
            {"code": target_code},
        )
    ).scalar_one_or_none()
    if found:
        return found

    # Graceful fallback to 1102 Bank or 1101 Main Cash
    fallback = (
        await db.execute(
            text(
                """
                SELECT id FROM gl_accounts
                WHERE code IN ('1102', '1101', '1103') AND is_active = TRUE
                ORDER BY CASE code WHEN '1102' THEN 0 WHEN '1101' THEN 1 ELSE 2 END
                LIMIT 1
                """
            )
        )
    ).scalar_one_or_none()
    return fallback


async def _authorize_student_access(
    db: AsyncSession,
    *,
    current_user: AuthenticatedUser,
    student_id: UUID | str,
    allow_finance_staff: bool = True,
) -> bool:
    """Returns True if user is finance staff, the student themselves, or a linked guardian."""
    if allow_finance_staff and any(
        has_permission(current_user.permissions, p)
        for p in (
            "finance.payment_submissions.review",
            "finance.receipts.write",
            "finance.receipts.read",
            "finance.gl.write",
        )
    ):
        return True

    own_student = (
        await db.execute(
            text("SELECT 1 FROM students WHERE id = CAST(:sid AS uuid) AND user_id = CAST(:uid AS uuid) LIMIT 1"),
            {"sid": str(student_id), "uid": current_user.user_id},
        )
    ).scalar_one_or_none()
    if own_student:
        return True

    guardian_link = (
        await db.execute(
            text(
                """
                SELECT 1
                FROM student_guardians sg
                JOIN guardians g ON g.id = sg.guardian_id
                WHERE sg.student_id = CAST(:sid AS uuid)
                  AND g.user_id = CAST(:uid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(student_id), "uid": current_user.user_id},
        )
    ).scalar_one_or_none()
    return bool(guardian_link)


async def _settle_student_payment_submission(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    sub: dict[str, Any],
    reviewer_user_id: str | None,
    review_note: str | None,
) -> dict[str, Any]:
    """Atomically settles a locked `student_payment_submissions` row into `payment_receipts`,
    `student_invoices`, and balanced Double-Entry GL (`DR Method GL Account` / `CR Student Receivables`).
    Caller MUST hold `FOR UPDATE` lock on `student_payment_submissions` and commit after.
    """
    inv = (
        await db.execute(
            text(
                """
                SELECT id, invoice_no, student_id, campus_id, funding_source,
                       net_amount, paid_amount, status,
                       COALESCE(currency_code, :default_cur) AS currency_code,
                       COALESCE(fx_rate_used, 1.000000) AS fx_rate_used
                FROM student_invoices
                WHERE id = CAST(:iid AS uuid)
                FOR UPDATE
                """
            ),
            {"iid": str(sub["invoice_id"]), "default_cur": tenant.currency_code or "YER"},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked student invoice not found.")

    validate_invoice_transition(inv["status"], "PARTIALLY_PAID")

    method_row = (
        await db.execute(
            text(
                """
                SELECT m.id, m.provider_code, m.category, m.gl_account_id,
                       ga.code AS gl_account_code
                FROM tenant_payment_methods m
                LEFT JOIN gl_accounts ga ON ga.id = m.gl_account_id AND ga.is_active = TRUE
                WHERE m.id = CAST(:mid AS uuid)
                LIMIT 1
                """
            ),
            {"mid": str(sub["payment_method_id"])},
        )
    ).mappings().first()
    if not method_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment method not found.")

    category = str(method_row["category"]).upper()
    receipt_payment_method = CATEGORY_TO_RECEIPT_METHOD.get(category, "BANK_TRANSFER")
    resolved_gl_code = (
        str(method_row["gl_account_code"]).strip()
        if method_row.get("gl_account_code")
        else (ACCOUNT_MAIN_CASH if category == "CASHIER_POS" else ACCOUNT_BANK_CURRENT)
    )

    # Verify GL account exists and is active; fallback to 1102/1101 cleanly
    gl_ok = (
        await db.execute(
            text("SELECT code FROM gl_accounts WHERE code = :c AND is_active = TRUE LIMIT 1"),
            {"c": resolved_gl_code},
        )
    ).scalar_one_or_none()
    if not gl_ok:
        resolved_gl_code = (
            await db.execute(
                text(
                    """
                    SELECT code FROM gl_accounts
                    WHERE code IN ('1102', '1101', '1103') AND is_active = TRUE
                    ORDER BY CASE code WHEN '1102' THEN 0 WHEN '1101' THEN 1 ELSE 2 END
                    LIMIT 1
                    """
                )
            )
        ).scalar_one_or_none() or ACCOUNT_BANK_CURRENT

    base_currency = (tenant.currency_code or "YER").upper()
    sub_currency = str(sub["currency_code"] or inv["currency_code"] or base_currency).upper()
    inv_currency = str(inv["currency_code"] or base_currency).upper()
    pay_amt = quantize_money(sub["amount"])

    if sub_currency == base_currency:
        fx_rate = Decimal("1.000000")
    else:
        sub_fx = quantize_fx(sub.get("exchange_rate") or Decimal("1.000000"))
        if sub_fx != Decimal("1.000000"):
            fx_rate = sub_fx
        else:
            try:
                fx_rate = await resolve_locked_fx_rate(
                    db, base_currency=base_currency, quote_currency=sub_currency
                )
            except HTTPException:
                fx_rate = quantize_fx(inv["fx_rate_used"] or Decimal("1.000000"))

    base_amt = compute_base_currency_amount(
        pay_amt,
        currency_code=sub_currency,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
    )

    if sub_currency == inv_currency:
        applied_invoice_amt = pay_amt
    elif inv_currency == base_currency:
        applied_invoice_amt = base_amt
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Submission currency ({sub_currency}) does not match invoice currency ({inv_currency}).",
        )

    net_amt = quantize_money(inv["net_amount"])
    paid_amt = quantize_money(inv["paid_amount"])
    remaining = net_amt - paid_amt
    if applied_invoice_amt > remaining:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Payment amount ({applied_invoice_amt} {inv_currency}) exceeds remaining invoice balance ({remaining} {inv_currency}).",
        )

    receipt_no = f"RCP-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    receipt_idem = f"p6sub:{str(sub['id'])}"[:64]

    rec = (
        await db.execute(
            text(
                """
                INSERT INTO payment_receipts (
                    receipt_no, invoice_id, student_id, amount, payment_method,
                    external_reference, proof_attachment_url, verification_status,
                    currency_code, fx_rate_used, base_currency_amount,
                    received_by, verified_by, idempotency_key, origin_node_id
                )
                VALUES (
                    :rno, :iid, :sid, :amt, :pmethod,
                    :eref, :proof_url, 'VERIFIED',
                    :cur, :fx, :base_amt,
                    CAST(:received_by AS uuid), CAST(:verified_by AS uuid), :idem, :origin
                )
                RETURNING id, receipt_no
                """
            ),
            {
                "rno": receipt_no,
                "iid": inv["id"],
                "sid": inv["student_id"],
                "amt": pay_amt,
                "pmethod": receipt_payment_method,
                "eref": str(sub["reference_number"])[:120],
                "proof_url": sub.get("proof_file_url"),
                "cur": sub_currency,
                "fx": fx_rate,
                "base_amt": base_amt,
                "received_by": reviewer_user_id or sub.get("created_by_user_id"),
                "verified_by": reviewer_user_id,
                "idem": receipt_idem,
                "origin": f"p6:{str(method_row['provider_code']).lower()[:26]}",
            },
        )
    ).mappings().one()

    new_paid = paid_amt + applied_invoice_amt
    target_status = "PAID" if new_paid >= net_amt else "PARTIALLY_PAID"
    new_status = validate_invoice_transition(inv["status"], target_status)
    new_balance = max(Decimal("0.00"), net_amt - new_paid)

    await db.execute(
        text(
            """
            UPDATE student_invoices
            SET paid_amount = :new_paid, status = :new_status, updated_at = NOW()
            WHERE id = :iid
            """
        ),
        {"new_paid": new_paid, "new_status": new_status, "iid": inv["id"]},
    )

    gl_result = await post_receipt_journal(
        db,
        campus_id=inv["campus_id"],
        receipt_id=rec["id"],
        receipt_no=rec["receipt_no"],
        entry_date=date.today(),
        amount=pay_amt,
        payment_method=receipt_payment_method,
        funding_source=inv["funding_source"],
        created_by=reviewer_user_id or sub.get("created_by_user_id"),
        currency_code=sub_currency,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
        invoice_fx_rate=quantize_fx(inv["fx_rate_used"]) if sub_currency == inv_currency else None,
        asset_account_override=resolved_gl_code,
        idempotency_key=f"sub:{sub['id']}",
    )
    je_id = gl_result.get("journal_entry_id") if isinstance(gl_result, dict) else None

    await db.execute(
        text(
            """
            UPDATE student_payment_submissions
            SET status = 'APPROVED_POSTED',
                reviewer_user_id = CAST(:rev AS uuid),
                review_note = :note,
                reviewed_at = NOW(),
                receipt_id = :rid,
                receipt_number = :rno,
                journal_entry_id = CAST(:jeid AS uuid),
                updated_at = NOW()
            WHERE id = CAST(:sub_id AS uuid)
            """
        ),
        {
            "rev": reviewer_user_id,
            "note": (review_note or "").strip() or None,
            "rid": rec["id"],
            "rno": rec["receipt_no"],
            "jeid": str(je_id) if je_id else None,
            "sub_id": str(sub["id"]),
        },
    )

    return {
        "submission_id": str(sub["id"]),
        "status": "APPROVED_POSTED",
        "receipt_id": str(rec["id"]),
        "receipt_number": rec["receipt_no"],
        "receipt_pdf_url": f"/api/v1/finance/receipts/{rec['id']}/pdf",
        "portal_receipt_pdf_url": f"/api/v1/portal/payments/receipts/{rec['id']}/pdf",
        "journal_entry_id": str(je_id) if je_id else None,
        "journal_entry": gl_result,
        "debit_account_code": resolved_gl_code,
        "invoice_id": str(inv["id"]),
        "invoice_no": inv["invoice_no"],
        "invoice_status": new_status,
        "invoice_paid_amount": float(new_paid),
        "invoice_remaining_balance": float(new_balance),
    }


# ------------------------------------------------------------------
# 1. Tenant Admin Payment Methods CRUD
# ------------------------------------------------------------------
@tenant_payment_methods_router.get("/payment-methods/catalog")
async def get_tenant_payment_method_catalog(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    _require_any_permission(
        current_user,
        ("finance.payment_methods.manage", "finance.gl.read", "finance.gl.write", "finance.receipts.read"),
    )
    return list_provider_catalog_dicts()


@tenant_payment_methods_router.get("/payment-methods/gl-accounts")
async def list_payment_method_gl_accounts(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """Lists active posting Cash/Bank/Wallet GL accounts (`11xx`) for payment method mapping."""
    _require_any_permission(
        current_user,
        ("finance.payment_methods.manage", "finance.gl.read", "finance.gl.write", "finance.receipts.read"),
    )
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, name_en, name_ar, account_type
                FROM gl_accounts
                WHERE is_active = TRUE
                  AND COALESCE(allow_posting, TRUE) = TRUE
                  AND (code LIKE '11%' OR code LIKE '10%')
                ORDER BY code ASC
                """
            )
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@tenant_payment_methods_router.get("/payment-methods")
async def list_tenant_payment_methods(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    _require_any_permission(
        current_user,
        ("finance.payment_methods.manage", "finance.gl.read", "finance.gl.write", "finance.receipts.read"),
    )
    rows = (
        await db.execute(
            text(
                """
                SELECT m.id, m.provider_code, m.category, m.name_ar, m.name_en,
                       m.supported_currencies, m.public_config, m.encrypted_secrets,
                       m.gl_account_id, ga.code AS gl_account_code,
                       ga.name_ar AS gl_account_name_ar, ga.name_en AS gl_account_name_en,
                       m.is_enabled, m.is_sandbox, m.allow_portal_checkout,
                       m.require_transfer_proof, m.sort_order, m.created_at, m.updated_at
                FROM tenant_payment_methods m
                LEFT JOIN gl_accounts ga ON ga.id = m.gl_account_id
                ORDER BY m.sort_order ASC, m.provider_code ASC
                """
            )
        )
    ).mappings().all()
    return [_serialize_tenant_payment_method(r, include_secret_meta=True) for r in rows]


@tenant_payment_methods_router.post("/payment-methods", status_code=status.HTTP_201_CREATED)
async def create_or_upsert_tenant_payment_method(
    payload: TenantPaymentMethodUpsertRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _require_any_permission(current_user, ("finance.payment_methods.manage", "finance.gl.write"))
    norm_code = payload.provider_code.strip().upper()
    defn = get_provider_definition(norm_code)
    resolved_cat = payload.category or (defn.category if defn else "MOBILE_WALLET")

    existing = (
        await db.execute(
            text("SELECT id, encrypted_secrets FROM tenant_payment_methods WHERE provider_code = :c LIMIT 1"),
            {"c": norm_code},
        )
    ).mappings().first()

    merged_secrets = decrypt_vault_payload(existing["encrypted_secrets"]) if existing else {}
    if payload.secrets:
        for k, v in payload.secrets.items():
            if v is not None and str(v).strip():
                merged_secrets[str(k)] = v
    encrypted_blob = encrypt_vault_payload(merged_secrets) if merged_secrets else None

    resolved_gl_id = await _resolve_gl_account_id(
        db,
        gl_account_id=payload.gl_account_id,
        gl_account_code=payload.gl_account_code,
        category=resolved_cat,
    )
    currencies = [c.strip().upper() for c in payload.supported_currencies if c.strip()] or ["YER", "SAR", "USD"]

    row = (
        await db.execute(
            text(
                """
                INSERT INTO tenant_payment_methods (
                    provider_code, category, name_ar, name_en, supported_currencies,
                    public_config, encrypted_secrets, gl_account_id,
                    is_enabled, is_sandbox, allow_portal_checkout,
                    require_transfer_proof, sort_order, updated_by_user_id
                )
                VALUES (
                    :code, :cat, :name_ar, :name_en, CAST(:currencies AS jsonb),
                    CAST(:pub_cfg AS jsonb), :enc_sec, :gl_id,
                    :enabled, :sandbox, :portal_ok,
                    :req_proof, :sort_ord, CAST(:actor AS uuid)
                )
                ON CONFLICT (provider_code) DO UPDATE SET
                    category = EXCLUDED.category,
                    name_ar = EXCLUDED.name_ar,
                    name_en = EXCLUDED.name_en,
                    supported_currencies = EXCLUDED.supported_currencies,
                    public_config = EXCLUDED.public_config,
                    encrypted_secrets = COALESCE(EXCLUDED.encrypted_secrets, tenant_payment_methods.encrypted_secrets),
                    gl_account_id = EXCLUDED.gl_account_id,
                    is_enabled = EXCLUDED.is_enabled,
                    is_sandbox = EXCLUDED.is_sandbox,
                    allow_portal_checkout = EXCLUDED.allow_portal_checkout,
                    require_transfer_proof = EXCLUDED.require_transfer_proof,
                    sort_order = EXCLUDED.sort_order,
                    updated_by_user_id = EXCLUDED.updated_by_user_id,
                    updated_at = NOW()
                RETURNING id
                """
            ),
            {
                "code": norm_code,
                "cat": resolved_cat,
                "name_ar": payload.name_ar.strip(),
                "name_en": payload.name_en.strip(),
                "currencies": json.dumps(currencies),
                "pub_cfg": json.dumps(payload.public_config or {}),
                "enc_sec": encrypted_blob,
                "gl_id": resolved_gl_id,
                "enabled": payload.is_enabled,
                "sandbox": payload.is_sandbox,
                "portal_ok": payload.allow_portal_checkout,
                "req_proof": payload.require_transfer_proof,
                "sort_ord": payload.sort_order,
                "actor": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()

    full = (
        await db.execute(
            text(
                """
                SELECT m.id, m.provider_code, m.category, m.name_ar, m.name_en,
                       m.supported_currencies, m.public_config, m.encrypted_secrets,
                       m.gl_account_id, ga.code AS gl_account_code,
                       ga.name_ar AS gl_account_name_ar, ga.name_en AS gl_account_name_en,
                       m.is_enabled, m.is_sandbox, m.allow_portal_checkout,
                       m.require_transfer_proof, m.sort_order, m.created_at, m.updated_at
                FROM tenant_payment_methods m
                LEFT JOIN gl_accounts ga ON ga.id = m.gl_account_id
                WHERE m.id = :mid
                """
            ),
            {"mid": row["id"]},
        )
    ).mappings().one()
    return _serialize_tenant_payment_method(full, include_secret_meta=True)


@tenant_payment_methods_router.put("/payment-methods/{method_id}")
async def update_tenant_payment_method(
    method_id: UUID,
    payload: TenantPaymentMethodUpsertRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _require_any_permission(current_user, ("finance.payment_methods.manage", "finance.gl.write"))
    existing = (
        await db.execute(
            text("SELECT id, provider_code, encrypted_secrets FROM tenant_payment_methods WHERE id = :mid LIMIT 1"),
            {"mid": method_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment method not found.")

    norm_code = payload.provider_code.strip().upper()
    defn = get_provider_definition(norm_code)
    resolved_cat = payload.category or (defn.category if defn else "MOBILE_WALLET")

    merged_secrets = decrypt_vault_payload(existing["encrypted_secrets"])
    if payload.secrets:
        for k, v in payload.secrets.items():
            if v is not None and str(v).strip():
                merged_secrets[str(k)] = v
    encrypted_blob = encrypt_vault_payload(merged_secrets) if merged_secrets else existing["encrypted_secrets"]

    resolved_gl_id = await _resolve_gl_account_id(
        db,
        gl_account_id=payload.gl_account_id,
        gl_account_code=payload.gl_account_code,
        category=resolved_cat,
    )
    currencies = [c.strip().upper() for c in payload.supported_currencies if c.strip()] or ["YER", "SAR", "USD"]

    await db.execute(
        text(
            """
            UPDATE tenant_payment_methods
            SET category = :cat,
                name_ar = :name_ar,
                name_en = :name_en,
                supported_currencies = CAST(:currencies AS jsonb),
                public_config = CAST(:pub_cfg AS jsonb),
                encrypted_secrets = :enc_sec,
                gl_account_id = :gl_id,
                is_enabled = :enabled,
                is_sandbox = :sandbox,
                allow_portal_checkout = :portal_ok,
                require_transfer_proof = :req_proof,
                sort_order = :sort_ord,
                updated_by_user_id = CAST(:actor AS uuid),
                updated_at = NOW()
            WHERE id = :mid
            """
        ),
        {
            "mid": method_id,
            "cat": resolved_cat,
            "name_ar": payload.name_ar.strip(),
            "name_en": payload.name_en.strip(),
            "currencies": json.dumps(currencies),
            "pub_cfg": json.dumps(payload.public_config or {}),
            "enc_sec": encrypted_blob,
            "gl_id": resolved_gl_id,
            "enabled": payload.is_enabled,
            "sandbox": payload.is_sandbox,
            "portal_ok": payload.allow_portal_checkout,
            "req_proof": payload.require_transfer_proof,
            "sort_ord": payload.sort_order,
            "actor": current_user.user_id,
        },
    )
    await db.commit()

    full = (
        await db.execute(
            text(
                """
                SELECT m.id, m.provider_code, m.category, m.name_ar, m.name_en,
                       m.supported_currencies, m.public_config, m.encrypted_secrets,
                       m.gl_account_id, ga.code AS gl_account_code,
                       ga.name_ar AS gl_account_name_ar, ga.name_en AS gl_account_name_en,
                       m.is_enabled, m.is_sandbox, m.allow_portal_checkout,
                       m.require_transfer_proof, m.sort_order, m.created_at, m.updated_at
                FROM tenant_payment_methods m
                LEFT JOIN gl_accounts ga ON ga.id = m.gl_account_id
                WHERE m.id = :mid
                """
            ),
            {"mid": method_id},
        )
    ).mappings().one()
    return _serialize_tenant_payment_method(full, include_secret_meta=True)


@tenant_payment_methods_router.patch("/payment-methods/{method_id}/toggle")
async def toggle_tenant_payment_method(
    method_id: UUID,
    payload: TenantPaymentMethodToggleRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _require_any_permission(current_user, ("finance.payment_methods.manage", "finance.gl.write"))
    existing = (
        await db.execute(
            text(
                "SELECT id, is_enabled, is_sandbox, allow_portal_checkout, require_transfer_proof "
                "FROM tenant_payment_methods WHERE id = :mid LIMIT 1"
            ),
            {"mid": method_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment method not found.")

    await db.execute(
        text(
            """
            UPDATE tenant_payment_methods
            SET is_enabled = :enabled,
                is_sandbox = :sandbox,
                allow_portal_checkout = :portal_ok,
                require_transfer_proof = :req_proof,
                updated_by_user_id = CAST(:actor AS uuid),
                updated_at = NOW()
            WHERE id = :mid
            """
        ),
        {
            "mid": method_id,
            "enabled": existing["is_enabled"] if payload.is_enabled is None else payload.is_enabled,
            "sandbox": existing["is_sandbox"] if payload.is_sandbox is None else payload.is_sandbox,
            "portal_ok": (
                existing["allow_portal_checkout"]
                if payload.allow_portal_checkout is None
                else payload.allow_portal_checkout
            ),
            "req_proof": (
                existing["require_transfer_proof"]
                if payload.require_transfer_proof is None
                else payload.require_transfer_proof
            ),
            "actor": current_user.user_id,
        },
    )
    await db.commit()

    full = (
        await db.execute(
            text(
                """
                SELECT m.id, m.provider_code, m.category, m.name_ar, m.name_en,
                       m.supported_currencies, m.public_config, m.encrypted_secrets,
                       m.gl_account_id, ga.code AS gl_account_code,
                       ga.name_ar AS gl_account_name_ar, ga.name_en AS gl_account_name_en,
                       m.is_enabled, m.is_sandbox, m.allow_portal_checkout,
                       m.require_transfer_proof, m.sort_order, m.created_at, m.updated_at
                FROM tenant_payment_methods m
                LEFT JOIN gl_accounts ga ON ga.id = m.gl_account_id
                WHERE m.id = :mid
                """
            ),
            {"mid": method_id},
        )
    ).mappings().one()
    return _serialize_tenant_payment_method(full, include_secret_meta=True)


@tenant_payment_methods_router.delete("/payment-methods/{method_id}")
async def delete_tenant_payment_method(
    method_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    _require_any_permission(current_user, ("finance.payment_methods.manage", "finance.gl.write"))
    used_count = (
        await db.execute(
            text("SELECT COUNT(*) FROM student_payment_submissions WHERE payment_method_id = :mid"),
            {"mid": method_id},
        )
    ).scalar_one()
    if used_count and int(used_count) > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete a payment method with linked payment submissions. Disable it instead.",
        )
    deleted = (
        await db.execute(
            text("DELETE FROM tenant_payment_methods WHERE id = :mid RETURNING provider_code"),
            {"mid": method_id},
        )
    ).scalar_one_or_none()
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment method not found.")
    await db.commit()
    return {"status": "deleted", "provider_code": deleted}


@tenant_payment_methods_router.post("/payment-methods/{method_id}/test")
async def test_tenant_payment_method(
    method_id: UUID,
    payload: TenantPaymentMethodTestRequest | None = None,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _require_any_permission(current_user, ("finance.payment_methods.manage", "finance.gl.write"))
    row = (
        await db.execute(
            text(
                """
                SELECT provider_code, supported_currencies, public_config,
                       encrypted_secrets, is_sandbox
                FROM tenant_payment_methods
                WHERE id = :mid
                LIMIT 1
                """
            ),
            {"mid": method_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment method not found.")

    pub_cfg = _parse_json_obj(row["public_config"])
    if payload and payload.public_config:
        pub_cfg.update(payload.public_config)
    sec_cfg = decrypt_vault_payload(row["encrypted_secrets"])
    if payload and payload.secrets:
        for k, v in payload.secrets.items():
            if v is not None and str(v).strip():
                sec_cfg[str(k)] = v
    currencies = (
        payload.supported_currencies
        if payload and payload.supported_currencies
        else _parse_json_list(row["supported_currencies"])
    )
    sandbox = row["is_sandbox"] if (payload is None or payload.is_sandbox is None) else payload.is_sandbox
    return validate_provider_configuration(
        provider_code=row["provider_code"],
        public_config=pub_cfg,
        secrets_dict=sec_cfg,
        supported_currencies=currencies,
        is_sandbox=bool(sandbox),
    )


# ------------------------------------------------------------------
# 2. Accountant Verification Queue (`/api/v1/finance/payment-submissions`)
# ------------------------------------------------------------------
@tenant_payment_methods_router.get("/payment-submissions")
async def list_student_payment_submissions(
    submission_status: str | None = Query(default=None, alias="status"),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _require_any_permission(
        current_user,
        ("finance.payment_submissions.review", "finance.receipts.read", "finance.receipts.write", "finance.gl.read"),
    )
    conds: list[str] = []
    params: dict[str, Any] = {}
    if submission_status and submission_status.strip().upper() != "ALL":
        conds.append("s.status = :st")
        params["st"] = submission_status.strip().upper()
    where_sql = f"WHERE {' AND '.join(conds)}" if conds else ""

    pending_count = (
        await db.execute(
            text("SELECT COUNT(*) FROM student_payment_submissions WHERE status = 'PENDING_REVIEW'")
        )
    ).scalar_one()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS id,
                       s.invoice_id::text AS invoice_id,
                       si.invoice_no,
                       si.net_amount AS invoice_net_amount,
                       si.paid_amount AS invoice_paid_amount,
                       si.status AS invoice_status,
                       s.student_id::text AS student_id,
                       st.admission_no,
                       st.full_name_ar AS student_name_ar,
                       st.full_name_en AS student_name_en,
                       s.payment_method_id::text AS payment_method_id,
                       m.provider_code,
                       m.category AS method_category,
                       m.name_ar AS method_name_ar,
                       m.name_en AS method_name_en,
                       ga.code AS gl_account_code,
                       s.amount,
                       s.currency_code,
                       s.exchange_rate,
                       s.reference_number,
                       s.payer_phone_or_account,
                       s.proof_file_url,
                       s.flow_type,
                       s.status,
                       s.reviewer_user_id::text AS reviewer_user_id,
                       s.review_note,
                       s.reviewed_at,
                       s.receipt_id::text AS receipt_id,
                       s.receipt_number,
                       s.journal_entry_id::text AS journal_entry_id,
                       s.created_at
                FROM student_payment_submissions s
                JOIN student_invoices si ON si.id = s.invoice_id
                JOIN students st ON st.id = s.student_id
                JOIN tenant_payment_methods m ON m.id = s.payment_method_id
                LEFT JOIN gl_accounts ga ON ga.id = m.gl_account_id
                {where_sql}
                ORDER BY
                    CASE WHEN s.status = 'PENDING_REVIEW' THEN 0 ELSE 1 END,
                    s.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()

    items: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        for num_k in ("amount", "exchange_rate", "invoice_net_amount", "invoice_paid_amount"):
            if item.get(num_k) is not None:
                item[num_k] = float(item[num_k])
        item["invoice_remaining_balance"] = max(
            0.0,
            round((item.get("invoice_net_amount") or 0.0) - (item.get("invoice_paid_amount") or 0.0), 2),
        )
        for dt_k in ("created_at", "reviewed_at"):
            if item.get(dt_k) is not None and hasattr(item[dt_k], "isoformat"):
                item[dt_k] = item[dt_k].isoformat()
        item["receipt_pdf_url"] = (
            f"/api/v1/finance/receipts/{item['receipt_id']}/pdf" if item.get("receipt_id") else None
        )
        items.append(item)

    return {
        "pending_count": int(pending_count or 0),
        "total": len(items),
        "items": items,
    }


@tenant_payment_methods_router.post("/payment-submissions/{submission_id}/approve")
async def approve_student_payment_submission(
    submission_id: UUID,
    background_tasks: BackgroundTasks,
    payload: PaymentSubmissionReviewRequest | None = None,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Atomically approves a pending student payment submission, decrements invoice balance,
    posts balanced Double-Entry GL (`DR Method GL Account` / `CR Student Receivables`),
    issues a QR-verified Official Receipt, and blocks duplicate approval with HTTP 409.
    """
    _require_any_permission(
        current_user,
        ("finance.payment_submissions.review", "finance.receipts.write", "finance.gl.write"),
    )
    sub = (
        await db.execute(
            text(
                """
                SELECT s.*, si.campus_id
                FROM student_payment_submissions s
                JOIN student_invoices si ON si.id = s.invoice_id
                WHERE s.id = :sid
                FOR UPDATE OF s
                """
            ),
            {"sid": submission_id},
        )
    ).mappings().first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment submission not found.")

    assert_campus_access(current_user, sub["campus_id"])

    if str(sub["status"]).upper() != "PENDING_REVIEW":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Submission is already {sub['status']}; duplicate settlement is blocked.",
        )

    result = await _settle_student_payment_submission(
        db,
        tenant=tenant,
        sub=dict(sub),
        reviewer_user_id=current_user.user_id,
        review_note=payload.review_note if payload else None,
    )

    # Enqueue tuition receipt approved notification (Email + WhatsApp) + non-blocking dispatch
    try:
        async with db.begin_nested():
            from app.modules.communications.notification_engine import enqueue_domain_event_notifications
            from app.modules.users.service import tenant_public_base_url

            stu_contact = (
                await db.execute(
                    text(
                        """
                        SELECT s.full_name_ar, s.full_name_en, u.email, u.phone,
                               s.emergency_contact_json->>'phone_whatsapp' AS wa_phone
                        FROM students s
                        LEFT JOIN users u ON u.id = s.user_id
                        WHERE s.id = :sid
                        LIMIT 1
                        """
                    ),
                    {"sid": sub["student_id"]},
                )
            ).mappings().first()
            if stu_contact:
                base_url = tenant_public_base_url(tenant.slug, tenant.custom_domain)
                receipt_url = f"{base_url}{result.get('portal_receipt_pdf_url') or ''}"
                amt_str = f"{sub['amount']} {sub.get('currency_code') or tenant.currency_code}"
                await enqueue_domain_event_notifications(
                    db,
                    tenant,
                    event_code="TUITION_PAYMENT_APPROVED",
                    email=stu_contact.get("email"),
                    phone=stu_contact.get("wa_phone") or stu_contact.get("phone"),
                    locale=tenant.default_locale or "ar",
                    variables={
                        "student_name": stu_contact.get("full_name_ar") or stu_contact.get("full_name_en") or "",
                        "receipt_no": result.get("receipt_number") or "",
                        "amount": amt_str,
                        "tracking_url": receipt_url,
                    },
                    metadata={
                        "submission_id": str(submission_id),
                        "receipt_id": result.get("receipt_id"),
                        "receipt_number": result.get("receipt_number"),
                    },
                    background_tasks=background_tasks,
                )
    except Exception:
        pass

    await db.commit()
    return result


@tenant_payment_methods_router.post("/payment-submissions/{submission_id}/reject")
async def reject_student_payment_submission(
    submission_id: UUID,
    payload: PaymentSubmissionReviewRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _require_any_permission(
        current_user,
        ("finance.payment_submissions.review", "finance.receipts.write", "finance.gl.write"),
    )
    sub = (
        await db.execute(
            text(
                """
                SELECT s.id, s.status, si.campus_id
                FROM student_payment_submissions s
                JOIN student_invoices si ON si.id = s.invoice_id
                WHERE s.id = :sid
                FOR UPDATE OF s
                """
            ),
            {"sid": submission_id},
        )
    ).mappings().first()
    if not sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment submission not found.")
    assert_campus_access(current_user, sub["campus_id"])
    if str(sub["status"]).upper() != "PENDING_REVIEW":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Submission is already {sub['status']}.",
        )

    note = (payload.review_note or "").strip() or "Transfer details could not be verified."
    await db.execute(
        text(
            """
            UPDATE student_payment_submissions
            SET status = 'REJECTED',
                reviewer_user_id = CAST(:rev AS uuid),
                review_note = :note,
                reviewed_at = NOW(),
                updated_at = NOW()
            WHERE id = :sid
            """
        ),
        {"rev": current_user.user_id, "note": note, "sid": submission_id},
    )
    await db.commit()
    return {
        "submission_id": str(submission_id),
        "status": "REJECTED",
        "review_note": note,
    }


@tenant_payment_methods_router.get("/payment-proofs/{tenant_slug}/{filename}")
async def serve_tenant_payment_proof_file(
    tenant_slug: str,
    filename: str,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> FileResponse:
    """Serves a tenant's confined transfer proof file with strict cross-tenant isolation."""
    if tenant_slug.strip().lower() != tenant.slug.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-tenant payment proof access is strictly forbidden.",
        )

    is_finance = any(
        has_permission(current_user.permissions, p)
        for p in (
            "finance.payment_submissions.review",
            "finance.receipts.read",
            "finance.receipts.write",
            "finance.gl.read",
        )
    )
    if not is_finance:
        expected_url = f"/api/v1/finance/payment-proofs/{tenant.slug.lower()}/{filename}"
        sub = (
            await db.execute(
                text(
                    "SELECT student_id FROM student_payment_submissions WHERE proof_file_url = :u LIMIT 1"
                ),
                {"u": expected_url},
            )
        ).mappings().first()
        if not sub or not await _authorize_student_access(
            db, current_user=current_user, student_id=sub["student_id"], allow_finance_staff=False
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to view this proof.")

    try:
        file_path, mime = resolve_confined_proof_file(
            scope_slug=tenant.slug.lower(),
            subfolder="payment_proofs",
            filename=filename,
            media_root=MEDIA_ROOT,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proof file not found.") from exc

    return FileResponse(
        file_path,
        media_type=mime,
        headers={"Cache-Control": "private, max-age=3600"},
    )


# ------------------------------------------------------------------
# 3. Student / Guardian Portal Self-Service Checkout
# ------------------------------------------------------------------
@portal_payments_router.get("/payment-methods")
async def list_portal_payment_methods(
    _current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """Returns enabled portal-checkout payment methods with public collection details ONLY (ZERO secrets!)."""
    rows = (
        await db.execute(
            text(
                """
                SELECT id, provider_code, category, name_ar, name_en,
                       supported_currencies, public_config,
                       is_enabled, is_sandbox, allow_portal_checkout,
                       require_transfer_proof, sort_order
                FROM tenant_payment_methods
                WHERE is_enabled = TRUE
                  AND allow_portal_checkout = TRUE
                ORDER BY sort_order ASC, provider_code ASC
                """
            )
        )
    ).mappings().all()
    return [_serialize_tenant_payment_method(r, include_secret_meta=False) for r in rows]


@portal_payments_router.get("/payments/submissions")
async def list_portal_student_payment_submissions(
    student_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """Lists payment submissions for the authenticated student or guardian's linked children."""
    is_finance = any(
        has_permission(current_user.permissions, p)
        for p in ("finance.payment_submissions.review", "finance.receipts.read")
    )

    if student_id is not None:
        if not await _authorize_student_access(db, current_user=current_user, student_id=student_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized for this student.")
        student_ids = [str(student_id)]
    elif is_finance:
        student_ids = []
    else:
        own_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS sid FROM students WHERE user_id = CAST(:uid AS uuid)
                    UNION
                    SELECT sg.student_id::text AS sid
                    FROM student_guardians sg
                    JOIN guardians g ON g.id = sg.guardian_id
                    WHERE g.user_id = CAST(:uid AS uuid)
                    """
                ),
                {"uid": current_user.user_id},
            )
        ).scalars().all()
        student_ids = list(own_rows)
        if not student_ids:
            return []

    where_sql = "WHERE s.student_id = ANY(CAST(:sids AS uuid[]))" if student_ids else ""
    params: dict[str, Any] = {"sids": student_ids} if student_ids else {}

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS id,
                       s.invoice_id::text AS invoice_id,
                       si.invoice_no,
                       s.student_id::text AS student_id,
                       s.payment_method_id::text AS payment_method_id,
                       m.provider_code,
                       m.category AS method_category,
                       m.name_ar AS method_name_ar,
                       m.name_en AS method_name_en,
                       s.amount,
                       s.currency_code,
                       s.reference_number,
                       s.payer_phone_or_account,
                       s.proof_file_url,
                       s.flow_type,
                       s.status,
                       s.review_note,
                       s.reviewed_at,
                       s.receipt_id::text AS receipt_id,
                       s.receipt_number,
                       s.journal_entry_id::text AS journal_entry_id,
                       s.created_at
                FROM student_payment_submissions s
                JOIN student_invoices si ON si.id = s.invoice_id
                JOIN tenant_payment_methods m ON m.id = s.payment_method_id
                {where_sql}
                ORDER BY s.created_at DESC
                LIMIT 100
                """
            ),
            params,
        )
    ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        if item.get("amount") is not None:
            item["amount"] = float(item["amount"])
        for dt_k in ("created_at", "reviewed_at"):
            if item.get(dt_k) is not None and hasattr(item[dt_k], "isoformat"):
                item[dt_k] = item[dt_k].isoformat()
        item["receipt_pdf_url"] = (
            f"/api/v1/portal/payments/receipts/{item['receipt_id']}/pdf" if item.get("receipt_id") else None
        )
        out.append(item)
    return out


@portal_payments_router.post("/payments/submit", status_code=status.HTTP_201_CREATED)
async def submit_portal_student_payment(
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Submits a student/guardian fee payment via multipart form-data (with proof upload) or JSON."""
    content_type = (request.headers.get("content-type") or "").lower()
    proof_bytes: bytes | None = None
    proof_filename: str | None = None

    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        raw_invoice_id = str(form.get("invoice_id") or "").strip()
        raw_method_id = str(form.get("payment_method_id") or "").strip()
        raw_amount = str(form.get("amount") or "").strip()
        raw_currency = str(form.get("currency_code") or "").strip() or None
        raw_ref = str(form.get("reference_number") or "").strip()
        raw_payer = str(form.get("payer_phone_or_account") or "").strip() or None
        raw_flow = str(form.get("flow_type") or "").strip().upper() or None
        uploaded = form.get("proof_file")
        if uploaded is not None and hasattr(uploaded, "read"):
            upload_obj: UploadFile = uploaded  # type: ignore[assignment]
            data = await upload_obj.read()
            if data or (upload_obj.filename or "").strip():
                proof_bytes = data
                proof_filename = upload_obj.filename
    else:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload."
            ) from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Expected JSON object.")
        raw_invoice_id = str(body.get("invoice_id") or "").strip()
        raw_method_id = str(body.get("payment_method_id") or "").strip()
        raw_amount = str(body.get("amount") or "").strip()
        raw_currency = str(body.get("currency_code") or "").strip() or None
        raw_ref = str(body.get("reference_number") or "").strip()
        raw_payer = str(body.get("payer_phone_or_account") or "").strip() or None
        raw_flow = str(body.get("flow_type") or "").strip().upper() or None

    try:
        invoice_uuid = UUID(raw_invoice_id)
        method_uuid = UUID(raw_method_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Valid UUIDs for invoice_id and payment_method_id are required.",
        ) from exc

    try:
        pay_amount = quantize_money(raw_amount)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid payment amount."
        ) from exc
    if pay_amount <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Payment amount must be strictly positive.",
        )

    # Load invoice and verify ownership
    inv = (
        await db.execute(
            text(
                """
                SELECT id, invoice_no, student_id, campus_id, net_amount, paid_amount, status,
                       COALESCE(currency_code, :default_cur) AS currency_code
                FROM student_invoices
                WHERE id = :iid
                LIMIT 1
                """
            ),
            {"iid": invoice_uuid, "default_cur": tenant.currency_code or "YER"},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student invoice not found.")

    if not await _authorize_student_access(db, current_user=current_user, student_id=inv["student_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are only authorized to pay invoices for yourself or your linked children.",
        )

    if inv["status"] in {"PAID", "CANCELLED", "VOIDED"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invoice {inv['invoice_no']} is already {inv['status']}.",
        )

    remaining = quantize_money(Decimal(str(inv["net_amount"])) - Decimal(str(inv["paid_amount"])))
    if pay_amount > remaining:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Amount ({pay_amount}) exceeds remaining invoice balance ({remaining}).",
        )

    # Load payment method
    method = (
        await db.execute(
            text(
                """
                SELECT id, provider_code, category, name_ar, name_en,
                       is_enabled, is_sandbox, allow_portal_checkout, require_transfer_proof
                FROM tenant_payment_methods
                WHERE id = :mid
                LIMIT 1
                """
            ),
            {"mid": method_uuid},
        )
    ).mappings().first()
    if not method or not method["is_enabled"] or not method["allow_portal_checkout"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected payment method is not available for portal checkout.",
        )

    defn = get_provider_definition(method["provider_code"])
    inferred_flow = (
        raw_flow
        if raw_flow in {"ONLINE_API", "TRANSFER_PROOF"}
        else ("ONLINE_API" if method["category"] == "CARD_GATEWAY" else "TRANSFER_PROOF")
    )

    if inferred_flow == "TRANSFER_PROOF" and not raw_ref:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Transfer reference number (رقم العملية / السند) is required.",
        )
    final_ref = raw_ref or f"SBX-{method['provider_code'][:6]}-{uuid4().hex[:8].upper()}"

    # Validate proof upload via strict magic bytes (PNG/JPEG/WEBP/PDF <= 4MB)
    proof_url: str | None = None
    if proof_bytes is not None:
        try:
            stored = validate_and_store_payment_proof(
                scope_slug=tenant.slug.lower(),
                subfolder="payment_proofs",
                raw_bytes=proof_bytes,
                original_filename=proof_filename,
                media_root=MEDIA_ROOT,
                url_prefix=f"/api/v1/finance/payment-proofs/{tenant.slug.lower()}",
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        proof_url = stored["public_url"]
    elif inferred_flow == "TRANSFER_PROOF" and bool(method["require_transfer_proof"]):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Receipt photo or PDF proof upload is required for this payment method.",
        )

    cur_code = (raw_currency or inv["currency_code"] or tenant.currency_code or "YER").strip().upper()[:8]

    sub_row = (
        await db.execute(
            text(
                """
                INSERT INTO student_payment_submissions (
                    invoice_id, student_id, payment_method_id,
                    amount, currency_code, exchange_rate,
                    reference_number, payer_phone_or_account, proof_file_url,
                    flow_type, status, created_by_user_id
                )
                VALUES (
                    :iid, :sid, :mid,
                    :amt, :cur, 1.000000,
                    :ref, :payer, :proof_url,
                    :flow, 'PENDING_REVIEW', CAST(:actor AS uuid)
                )
                RETURNING *
                """
            ),
            {
                "iid": inv["id"],
                "sid": inv["student_id"],
                "mid": method["id"],
                "amt": pay_amount,
                "cur": cur_code,
                "ref": final_ref[:120],
                "payer": raw_payer[:120] if raw_payer else None,
                "proof_url": proof_url,
                "flow": inferred_flow,
                "actor": current_user.user_id,
            },
        )
    ).mappings().one()

    # Instant settlement for ONLINE_API sandbox/card gateway flow
    if inferred_flow == "ONLINE_API" and (
        bool(method["is_sandbox"]) or (defn and defn.settlement_flow == "INSTANT_API")
    ):
        settlement = await _settle_student_payment_submission(
            db,
            tenant=tenant,
            sub=dict(sub_row),
            reviewer_user_id=current_user.user_id,
            review_note="Auto-settled via Portal Online Checkout",
        )
        await db.commit()
        return {
            "id": str(sub_row["id"]),
            "invoice_id": str(inv["id"]),
            "invoice_no": inv["invoice_no"],
            "student_id": str(inv["student_id"]),
            "payment_method_id": str(method["id"]),
            "provider_code": method["provider_code"],
            "amount": float(pay_amount),
            "currency_code": cur_code,
            "reference_number": final_ref,
            "payer_phone_or_account": raw_payer,
            "proof_file_url": proof_url,
            "flow_type": inferred_flow,
            **settlement,
        }

    await db.commit()
    return {
        "id": str(sub_row["id"]),
        "submission_id": str(sub_row["id"]),
        "invoice_id": str(inv["id"]),
        "invoice_no": inv["invoice_no"],
        "student_id": str(inv["student_id"]),
        "payment_method_id": str(method["id"]),
        "provider_code": method["provider_code"],
        "amount": float(pay_amount),
        "currency_code": cur_code,
        "reference_number": final_ref,
        "payer_phone_or_account": raw_payer,
        "proof_file_url": proof_url,
        "flow_type": inferred_flow,
        "status": "PENDING_REVIEW",
        "receipt_id": None,
        "receipt_number": None,
        "receipt_pdf_url": None,
        "journal_entry_id": None,
    }


@portal_payments_router.get("/payments/receipts/{receipt_id}/pdf")
async def download_portal_official_qr_receipt_pdf(
    receipt_id: UUID,
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Allows a student or linked guardian (or finance staff) to download their Official QR-Verified Receipt PDF."""
    rec = (
        await db.execute(
            text("SELECT id, student_id FROM payment_receipts WHERE id = :rid LIMIT 1"),
            {"rid": receipt_id},
        )
    ).mappings().first()
    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Receipt not found.")

    if not await _authorize_student_access(db, current_user=current_user, student_id=rec["student_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to download this fee receipt.",
        )

    from app.modules.finance.router import render_bilingual_fee_receipt_pdf_response

    return await render_bilingual_fee_receipt_pdf_response(
        db=db,
        tenant=tenant,
        receipt_id=receipt_id,
        lang=lang,
    )
