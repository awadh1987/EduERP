"""Three-Tier Payment Gateway Services, Encrypted Credential Vaults, Idempotent Webhooks & Payroll Disbursements (Phase E10.3).

Covers:
  1. Scoped Fernet Credential Vaults (`DB_ENCRYPTION_KEY`) for Platform & Per-Tenant Gateways + Staff Payouts.
  2. ERP SaaS Billing Checkout, Bank-Slip Confinement & Idempotent Webhook Settling + Gate Lifting.
  3. Per-Tenant Student Checkout & Idempotent Webhooks wired to Balanced Double-Entry GL (`SUM(debit) == SUM(credit)`).
  4. Per-Teacher/Staff Payout Methods (`BANK_WPS`, `MOBILE_WALLET`, `CASH_VOUCHER`, `CHEQUE`),
     Formula-Neutralized WPS Bank CSV Exports, Wallet Batch Payloads & Balanced Payroll GL Disbursement (`DR 2150 / CR Cash/Bank/Wallet`).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Final
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing_gate import invalidate_billing_entitlements_cache
from app.core.state_machines import (
    normalize_invoice_status,
    validate_invoice_transition,
    validate_uuidv4_idempotency_key,
)
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    build_tenant_db_uri,
    decrypt_secret,
    encrypt_secret,
    get_tenant_sessionmaker,
    invalidate_tenant_cache,
)
from app.modules.billing.service import compute_billing_period_end, quantize_saas_money
from app.modules.finance.gl_service import (
    ACCOUNT_BANK_CURRENT,
    ACCOUNT_MAIN_CASH,
    ACCOUNT_MINISTRY_GRANT_RECEIVABLE,
    ACCOUNT_ONLINE_CLEARING,
    ACCOUNT_SALARIES_PAYABLE,
    ACCOUNT_TUITION_RECEIVABLE,
    ACCOUNT_TUITION_REVENUE,
    ACCOUNT_UNALLOCATED_RECEIPTS,
    ACCOUNT_UNEARNED_TUITION,
    ACCOUNT_WALLET_DEPOSITS,
    JournalLineInput,
    build_receipt_journal_lines,
    compute_base_currency_amount,
    post_journal_entry,
    quantize_fx,
    quantize_money,
    resolve_locked_fx_rate,
    validate_balanced_lines,
)
from app.core.payment_providers import (
    build_masked_secrets_summary,
    get_provider_definition,
    validate_and_store_payment_proof,
    validate_provider_configuration,
)
from app.modules.payments.adapters import (
    CheckoutRequest,
    get_payment_adapter,
    resolve_adapter_type,
)

PAYROLL_LIABILITY_GL_ACCOUNT: Final[str] = ACCOUNT_SALARIES_PAYABLE  # "2150"
FORMULA_PREFIXES: Final[tuple[str, ...]] = ("=", "+", "-", "@", "\t", "\r")

PAYOUT_METHOD_CREDIT_GL: Final[dict[str, str]] = {
    "BANK_WPS": ACCOUNT_BANK_CURRENT,       # 1102 Bank Current Accounts
    "CHEQUE": ACCOUNT_BANK_CURRENT,         # 1102 Bank Current Accounts
    "MOBILE_WALLET": ACCOUNT_ONLINE_CLEARING,  # 1103 Online / Wallet Clearing
    "CASH_VOUCHER": ACCOUNT_MAIN_CASH,      # 1101 Main Cash Box
}

ADAPTER_TO_RECEIPT_METHOD: Final[dict[str, str]] = {
    "STRIPE": "ONLINE_GATEWAY",
    "REGIONAL_CARD": "ONLINE_GATEWAY",
    "MOBILE_WALLET": "MOBILE_WALLET",
    "BANK_TRANSFER": "BANK_TRANSFER",
    "CASH": "CASH",
    "CHEQUE": "CHEQUE",
}

ADAPTER_TO_SAAS_PAYMENT_METHOD: Final[dict[str, str]] = {
    "STRIPE": "CARD",
    "REGIONAL_CARD": "CARD",
    "MOBILE_WALLET": "LOCAL_WALLET",
    "BANK_TRANSFER": "BANK_TRANSFER",
    "CASH": "CASH",
    "CHEQUE": "CHEQUE",
}

SUPPORTED_PAYMENT_PURPOSES: Final[frozenset[str]] = frozenset(
    {"STUDENT_INVOICE", "INSTALLMENT", "CANTEEN_WALLET", "REMOTE_EXAM", "REGISTRATION_FEE"}
)

SUPPORTED_PAYOUT_METHODS: Final[frozenset[str]] = frozenset(
    {"BANK_WPS", "MOBILE_WALLET", "CASH_VOUCHER", "CHEQUE"}
)


# ------------------------------------------------------------------
# 1. Scoped Encrypted Credential Vault Helpers (`DB_ENCRYPTION_KEY`)
# ------------------------------------------------------------------
def encrypt_vault_payload(data: dict[str, Any]) -> str:
    """Serializes and Fernet-encrypts a secret dictionary using `DB_ENCRYPTION_KEY`."""
    serialized = json.dumps(data or {}, sort_keys=True, separators=(",", ":"))
    return encrypt_secret(serialized)


def decrypt_vault_payload(ciphertext: str | None) -> dict[str, Any]:
    """Decrypts a Fernet-encrypted JSON vault blob; returns `{}` if empty."""
    if not ciphertext or not str(ciphertext).strip():
        return {}
    raw = decrypt_secret(str(ciphertext).strip())
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, dict) else {}


def mask_destination_account(value: str | None) -> str:
    """Masks sensitive IBAN, bank account, or mobile wallet numbers keeping only last 4 chars."""
    cleaned = (value or "").strip()
    if not cleaned:
        return "****"
    if len(cleaned) <= 4:
        return "*" * len(cleaned)
    prefix = cleaned[:2] if len(cleaned) >= 12 and cleaned[:2].isalpha() else ""
    visible_tail = cleaned[-4:]
    masked_len = max(4, len(cleaned) - len(prefix) - 4)
    return f"{prefix}{'*' * masked_len}{visible_tail}"


def summarize_configured_secret_keys(encrypted_credentials: str | None) -> list[str]:
    """Returns non-sensitive key names present in an encrypted credential blob without revealing values."""
    if not encrypted_credentials:
        return []
    try:
        creds = decrypt_vault_payload(encrypted_credentials)
        return sorted(str(k) for k, v in creds.items() if v is not None and str(v).strip())
    except Exception:
        return []


def serialize_gateway_row(row: Any) -> dict[str, Any]:
    """Serializes a platform or tenant gateway row without ever leaking plaintext secrets."""
    r = dict(row)
    pub_cfg = r.get("public_config_json")
    if isinstance(pub_cfg, str):
        try:
            pub_cfg = json.loads(pub_cfg)
        except ValueError:
            pub_cfg = {}
    currencies = r.get("supported_currencies")
    if isinstance(currencies, str):
        try:
            currencies = json.loads(currencies)
        except ValueError:
            currencies = []
    purposes = r.get("supported_purposes")
    if isinstance(purposes, str):
        try:
            purposes = json.loads(purposes)
        except ValueError:
            purposes = []

    enc = r.get("encrypted_credentials")
    decrypted_creds = decrypt_vault_payload(enc) if enc else {}
    secret_summary = build_masked_secrets_summary(decrypted_creds)
    prov_code = str(r["provider"]).upper()
    defn = get_provider_definition(prov_code)
    out: dict[str, Any] = {
        "id": str(r["id"]) if r.get("id") else None,
        "provider": prov_code,
        "adapter_type": str(r["adapter_type"]).upper(),
        "category": defn.category if defn else str(r["adapter_type"]).upper(),
        "settlement_flow": defn.settlement_flow if defn else "HYBRID",
        "accent_color": defn.accent_color if defn else "#4F46E5",
        "display_name_en": r.get("display_name_en"),
        "display_name_ar": r.get("display_name_ar"),
        "is_enabled": bool(r.get("is_enabled", False)),
        "is_sandbox": bool(r.get("is_sandbox", True)),
        "supported_currencies": currencies if isinstance(currencies, list) else [],
        "public_config_json": pub_cfg if isinstance(pub_cfg, dict) else {},
        "has_credentials": bool(enc),
        "has_secret": secret_summary["has_secret"],
        "secret_masked": secret_summary["secret_masked"],
        "masked_secrets": secret_summary["masked_secrets"],
        "configured_secret_keys": secret_summary["configured_secret_keys"],
        "updated_at": r["updated_at"].isoformat() if hasattr(r.get("updated_at"), "isoformat") else r.get("updated_at"),
    }
    if "supported_purposes" in r:
        out["supported_purposes"] = purposes if isinstance(purposes, list) else []
    if "gl_clearing_account_code" in r:
        out["gl_clearing_account_code"] = r.get("gl_clearing_account_code") or ACCOUNT_ONLINE_CLEARING
    if "webhook_url_path" in r:
        out["webhook_url_path"] = r.get("webhook_url_path")
    return out


# ------------------------------------------------------------------
# 2. CSV Formula Neutralization, WPS Bank CSV & Wallet Batch Builders
# ------------------------------------------------------------------
def neutralize_csv_cell(value: Any) -> str:
    """Neutralizes spreadsheet formula injection (=, +, -, @, tab, CR), including after leading spaces."""
    raw = "" if value is None else str(value)
    stripped_leading = raw.lstrip(" ")
    if raw and (raw[0] in FORMULA_PREFIXES or (stripped_leading and stripped_leading[0] in FORMULA_PREFIXES)):
        return "'" + raw
    return raw


def generate_wps_bank_csv(
    bank_items: list[dict[str, Any]],
    *,
    pay_period: str,
    batch_reference: str,
    currency_code: str = "YER",
) -> dict[str, Any]:
    """Generates a formula-neutralized WPS / bank salary transfer CSV export with SHA-256 digest."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    headers = [
        "RecordType",
        "EmployeeCode",
        "EmployeeName",
        "BankCode",
        "IBAN",
        "Currency",
        "NetSalary",
        "Allowances",
        "Deductions",
        "PayPeriod",
        "Reference",
    ]
    writer.writerow(headers)

    total_amount = Decimal("0.00")
    for item in bank_items:
        net = quantize_money(item["net_salary"])
        allowances = quantize_money(item.get("allowances_total", Decimal("0.00")))
        deductions = quantize_money(item.get("deductions_total", Decimal("0.00")))
        total_amount += net
        row_values = [
            "EDR",
            item.get("employee_code", ""),
            item.get("account_holder_name") or item.get("full_name_en") or "",
            item.get("bank_code") or "BANK",
            item.get("iban") or item.get("account_number") or "",
            (item.get("currency_code") or currency_code).upper(),
            f"{net:.2f}",
            f"{allowances:.2f}",
            f"{deductions:.2f}",
            pay_period,
            f"{batch_reference}-{item.get('employee_code', '')}",
        ]
        writer.writerow([neutralize_csv_cell(v) for v in row_values])

    # WPS Salary Control Record (SCR) footer
    writer.writerow(
        [
            neutralize_csv_cell(v)
            for v in [
                "SCR",
                batch_reference,
                str(len(bank_items)),
                "",
                "",
                currency_code.upper(),
                f"{total_amount:.2f}",
                "",
                "",
                pay_period,
                "School Education Cloud WPS",
            ]
        ]
    )

    csv_content = buf.getvalue()
    checksum = hashlib.sha256(csv_content.encode("utf-8")).hexdigest()
    return {
        "format": "WPS_CSV",
        "filename": f"wps_payroll_{pay_period}_{batch_reference}.csv",
        "record_count": len(bank_items),
        "total_amount": float(total_amount),
        "currency_code": currency_code.upper(),
        "checksum_sha256": checksum,
        "csv_content": csv_content,
    }


def generate_wallet_batch_payload(
    wallet_items: list[dict[str, Any]],
    *,
    pay_period: str,
    batch_reference: str,
    currency_code: str = "YER",
) -> dict[str, Any]:
    """Generates per-provider mobile wallet batch payout payloads (Jawali, Floosak, OneCash, etc.)."""
    providers: dict[str, dict[str, Any]] = {}
    grand_total = Decimal("0.00")

    for item in wallet_items:
        provider = str(item.get("wallet_provider") or "MOBILE_WALLET").strip().upper()
        net = quantize_money(item["net_salary"])
        grand_total += net
        bucket = providers.setdefault(
            provider,
            {
                "wallet_provider": provider,
                "batch_id": f"{batch_reference}-{provider}",
                "pay_period": pay_period,
                "currency_code": currency_code.upper(),
                "recipient_count": 0,
                "total_amount": Decimal("0.00"),
                "transfers": [],
            },
        )
        bucket["recipient_count"] += 1
        bucket["total_amount"] += net
        bucket["transfers"].append(
            {
                "staff_id": str(item["staff_id"]),
                "employee_code": item.get("employee_code", ""),
                "recipient_name": item.get("account_holder_name") or item.get("full_name_en") or "",
                "wallet_number": item.get("wallet_number") or "",
                "masked_wallet": mask_destination_account(item.get("wallet_number")),
                "amount": float(net),
                "currency_code": (item.get("currency_code") or currency_code).upper(),
                "reference": f"{batch_reference}-{item.get('employee_code', '')}",
            }
        )

    provider_batches = []
    for prov_data in providers.values():
        prov_data["total_amount"] = float(quantize_money(prov_data["total_amount"]))
        provider_batches.append(prov_data)

    return {
        "batch_reference": batch_reference,
        "pay_period": pay_period,
        "currency_code": currency_code.upper(),
        "total_recipients": len(wallet_items),
        "total_amount": float(quantize_money(grand_total)),
        "provider_batches": provider_batches,
    }


def build_payroll_disbursement_gl_lines(
    payout_items: list[dict[str, Any]],
    *,
    liability_account_code: str = PAYROLL_LIABILITY_GL_ACCOUNT,
) -> dict[str, Any]:
    """Builds strictly balanced Double-Entry Payroll GL disbursement lines (DR 2150 / CR Cash/Bank/Wallet)."""
    if not payout_items:
        raise ValueError("Cannot build payroll disbursement GL entry for an empty payroll run.")

    credit_by_account: dict[str, Decimal] = {}
    channel_totals: dict[str, Decimal] = {}
    total_net = Decimal("0.00")

    for item in payout_items:
        method = str(item.get("payout_method") or "BANK_WPS").strip().upper()
        if method not in PAYOUT_METHOD_CREDIT_GL:
            raise ValueError(f"Unsupported staff payout_method '{method}'.")
        amt = quantize_money(item["net_salary"])
        if amt <= Decimal("0.00"):
            continue
        total_net += amt
        channel_totals[method] = channel_totals.get(method, Decimal("0.00")) + amt
        gl_code = PAYOUT_METHOD_CREDIT_GL[method]
        credit_by_account[gl_code] = credit_by_account.get(gl_code, Decimal("0.00")) + amt

    if total_net <= Decimal("0.00"):
        raise ValueError("Total net payroll disbursement amount must be strictly positive.")

    lines: list[JournalLineInput] = [
        JournalLineInput(account_code=liability_account_code, debit=quantize_money(total_net))
    ]
    for gl_code in sorted(credit_by_account.keys()):
        lines.append(
            JournalLineInput(account_code=gl_code, credit=quantize_money(credit_by_account[gl_code]))
        )

    total_debit, total_credit = validate_balanced_lines(lines)
    return {
        "liability_account_code": liability_account_code,
        "lines": lines,
        "total_debit": total_debit,
        "total_credit": total_credit,
        "balanced": total_debit == total_credit,
        "channel_totals": {k: float(quantize_money(v)) for k, v in channel_totals.items()},
    }


def build_student_payment_gl_lines(
    *,
    payment_purpose: str,
    amount: Decimal | float | int | str,
    asset_account_code: str = ACCOUNT_ONLINE_CLEARING,
    funding_source: str = "PARENT",
    wallet_liability_account: str = ACCOUNT_WALLET_DEPOSITS,
    settle_receivable: bool = False,
) -> dict[str, Any]:
    """Builds balanced Double-Entry GL lines for student invoices, installments, wallet top-ups, and exam/reg fees."""
    purpose = (payment_purpose or "STUDENT_INVOICE").strip().upper()
    if purpose not in SUPPORTED_PAYMENT_PURPOSES:
        raise ValueError(f"Unsupported payment_purpose '{payment_purpose}'.")

    amt = quantize_money(amount)
    if amt <= Decimal("0.00"):
        raise ValueError("Payment amount must be strictly positive.")

    if purpose in {"STUDENT_INVOICE", "INSTALLMENT"} or settle_receivable:
        credit_code = (
            ACCOUNT_MINISTRY_GRANT_RECEIVABLE
            if (funding_source or "PARENT").strip().upper() == "MINISTRY_GRANT"
            else ACCOUNT_TUITION_RECEIVABLE
        )
    elif purpose == "CANTEEN_WALLET":
        credit_code = wallet_liability_account or ACCOUNT_WALLET_DEPOSITS
    else:
        # REMOTE_EXAM / REGISTRATION_FEE direct collection
        credit_code = ACCOUNT_TUITION_REVENUE

    lines = [
        JournalLineInput(account_code=asset_account_code, debit=amt),
        JournalLineInput(account_code=credit_code, credit=amt),
    ]
    total_debit, total_credit = validate_balanced_lines(lines)
    return {
        "payment_purpose": purpose,
        "lines": lines,
        "debit_account": asset_account_code,
        "credit_account": credit_code,
        "total_debit": total_debit,
        "total_credit": total_credit,
        "balanced": total_debit == total_credit,
    }


# ------------------------------------------------------------------
# 3. Control Plane Services: Platform Gateways, SaaS Checkout & Webhooks
# ------------------------------------------------------------------
async def list_platform_payment_gateways(ctrl_db: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await ctrl_db.execute(
            text(
                """
                SELECT id, provider, adapter_type, display_name_en, display_name_ar,
                       is_enabled, is_sandbox, supported_currencies, public_config_json,
                       encrypted_credentials, webhook_url_path, updated_at
                FROM platform_payment_gateways
                ORDER BY provider ASC
                """
            )
        )
    ).mappings().all()
    return [serialize_gateway_row(r) for r in rows]


async def upsert_platform_payment_gateway(
    ctrl_db: AsyncSession,
    *,
    provider: str,
    adapter_type: str | None,
    display_name_en: str,
    display_name_ar: str,
    is_enabled: bool,
    is_sandbox: bool,
    supported_currencies: list[str],
    public_config_json: dict[str, Any],
    credentials: dict[str, Any] | None,
    updated_by: str,
) -> dict[str, Any]:
    norm_provider = provider.strip().upper()
    norm_adapter = resolve_adapter_type(norm_provider, adapter_type)
    webhook_path = f"/api/v1/webhooks/saas-payments/{norm_provider.lower()}"

    existing = (
        await ctrl_db.execute(
            text(
                "SELECT id, encrypted_credentials FROM platform_payment_gateways WHERE provider = :prov LIMIT 1"
            ),
            {"prov": norm_provider},
        )
    ).mappings().first()

    merged_creds = decrypt_vault_payload(existing["encrypted_credentials"]) if existing else {}
    if credentials:
        for k, v in credentials.items():
            if v is not None and str(v).strip():
                merged_creds[str(k)] = v
    encrypted_blob = encrypt_vault_payload(merged_creds) if merged_creds else None

    row = (
        await ctrl_db.execute(
            text(
                """
                INSERT INTO platform_payment_gateways (
                    provider, adapter_type, display_name_en, display_name_ar,
                    is_enabled, is_sandbox, supported_currencies, public_config_json,
                    encrypted_credentials, webhook_url_path, updated_by
                )
                VALUES (
                    :prov, :atype, :name_en, :name_ar,
                    :enabled, :sandbox, CAST(:currencies AS jsonb), CAST(:pub_cfg AS jsonb),
                    :enc_creds, :wh_path, :actor
                )
                ON CONFLICT (provider) DO UPDATE SET
                    adapter_type = EXCLUDED.adapter_type,
                    display_name_en = EXCLUDED.display_name_en,
                    display_name_ar = EXCLUDED.display_name_ar,
                    is_enabled = EXCLUDED.is_enabled,
                    is_sandbox = EXCLUDED.is_sandbox,
                    supported_currencies = EXCLUDED.supported_currencies,
                    public_config_json = EXCLUDED.public_config_json,
                    encrypted_credentials = COALESCE(EXCLUDED.encrypted_credentials, platform_payment_gateways.encrypted_credentials),
                    webhook_url_path = EXCLUDED.webhook_url_path,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                RETURNING id, provider, adapter_type, display_name_en, display_name_ar,
                          is_enabled, is_sandbox, supported_currencies, public_config_json,
                          encrypted_credentials, webhook_url_path, updated_at
                """
            ),
            {
                "prov": norm_provider,
                "atype": norm_adapter,
                "name_en": display_name_en.strip(),
                "name_ar": display_name_ar.strip(),
                "enabled": is_enabled,
                "sandbox": is_sandbox,
                "currencies": json.dumps([c.strip().upper() for c in supported_currencies]),
                "pub_cfg": json.dumps(public_config_json or {}),
                "enc_creds": encrypted_blob,
                "wh_path": webhook_path,
                "actor": updated_by,
            },
        )
    ).mappings().one()

    await ctrl_db.execute(
        text(
            """
            INSERT INTO platform_audit_logs (
                actor_label, action, resource_type, resource_id, new_values
            )
            VALUES (
                :actor, 'PLATFORM_PAYMENT_GATEWAY_UPSERTED', 'platform_payment_gateways',
                CAST(:rid AS text), CAST(:vals AS jsonb)
            )
            """
        ),
        {
            "actor": updated_by,
            "rid": str(row["id"]),
            "vals": json.dumps(
                {
                    "provider": norm_provider,
                    "adapter_type": norm_adapter,
                    "is_enabled": is_enabled,
                    "is_sandbox": is_sandbox,
                    "secret_keys_configured": sorted(merged_creds.keys()),
                }
            ),
        },
    )
    await ctrl_db.commit()
    return serialize_gateway_row(row)


async def initiate_saas_invoice_checkout(
    ctrl_db: AsyncSession,
    *,
    tenant_id: str,
    tenant_slug: str,
    invoice_id: str,
    provider: str,
    idempotency_key: str,
    amount: Decimal | None = None,
    return_url: str | None = None,
    customer_email: str | None = None,
    customer_phone: str | None = None,
    proof_attachment_url: str | None = None,
    slip_bytes: bytes | None = None,
    slip_filename: str | None = None,
    media_root: Path | str | None = None,
    bank_reference: str | None = None,
    recorded_by: str = "tenant_billing_admin",
) -> dict[str, Any]:
    """Initiates online checkout or bank-transfer slip submission for a `saas_invoices` bill."""
    validate_uuidv4_idempotency_key(idempotency_key)
    norm_provider = provider.strip().upper()

    # Check idempotency replay first
    existing = (
        await ctrl_db.execute(
            text(
                """
                SELECT id::text AS id, invoice_id::text AS invoice_id, gateway_provider,
                       checkout_session_id, provider_reference, amount, currency_code,
                       status, verification_status, proof_attachment_url, metadata_json
                FROM saas_payments
                WHERE idempotency_key = :ikey
                LIMIT 1
                """
            ),
            {"ikey": idempotency_key},
        )
    ).mappings().first()
    if existing:
        return {
            "idempotent_replay": True,
            "payment_id": existing["id"],
            "invoice_id": existing["invoice_id"],
            "provider": existing["gateway_provider"] or norm_provider,
            "checkout_session_id": existing["checkout_session_id"],
            "provider_reference": existing["provider_reference"],
            "amount": float(existing["amount"]),
            "currency_code": existing["currency_code"],
            "status": existing["status"],
            "verification_status": existing["verification_status"],
            "proof_attachment_url": existing["proof_attachment_url"],
        }

    # Load SaaS invoice
    inv = (
        await ctrl_db.execute(
            text(
                """
                SELECT id::text AS id, invoice_number, tenant_id::text AS tenant_id,
                       status, currency_code, total_amount, amount_paid
                FROM saas_invoices
                WHERE id = CAST(:iid AS uuid) AND tenant_id = CAST(:tid AS uuid)
                LIMIT 1
                """
            ),
            {"iid": invoice_id, "tid": tenant_id},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SaaS invoice not found.")
    if inv["status"] in {"PAID", "VOIDED"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"SaaS invoice {inv['invoice_number']} is already {inv['status']}.",
        )

    balance_due = quantize_saas_money(Decimal(str(inv["total_amount"])) - Decimal(str(inv["amount_paid"])))
    charge_amount = quantize_saas_money(amount) if amount is not None else balance_due
    if charge_amount <= Decimal("0.00") or charge_amount > balance_due:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Checkout amount ({charge_amount}) must be > 0 and <= invoice balance ({balance_due}).",
        )

    # Load platform gateway configuration
    gw = (
        await ctrl_db.execute(
            text(
                """
                SELECT provider, adapter_type, is_enabled, is_sandbox,
                       public_config_json, encrypted_credentials
                FROM platform_payment_gateways
                WHERE provider = :prov
                LIMIT 1
                """
            ),
            {"prov": norm_provider},
        )
    ).mappings().first()
    if not gw or not gw["is_enabled"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Platform payment gateway '{norm_provider}' is not configured or enabled.",
        )

    creds = decrypt_vault_payload(gw["encrypted_credentials"])
    pub_cfg = gw["public_config_json"] if isinstance(gw["public_config_json"], dict) else json.loads(gw["public_config_json"] or "{}")
    adapter = get_payment_adapter(
        provider=gw["provider"],
        adapter_type=gw["adapter_type"],
        is_sandbox=bool(gw["is_sandbox"]),
        public_config=pub_cfg,
        secret_credentials=creds,
    )

    try:
        checkout = adapter.create_checkout(
            CheckoutRequest(
                amount=charge_amount,
                currency_code=inv["currency_code"],
                reference_id=inv["id"],
                idempotency_key=idempotency_key,
                description_en=f"School Education Cloud Invoice {inv['invoice_number']}",
                description_ar=f"فاتورة سحابة التعليم المدرسي {inv['invoice_number']}",
                customer_email=customer_email,
                customer_phone=customer_phone,
                return_url=return_url,
                callback_url=f"/api/v1/webhooks/saas-payments/{norm_provider.lower()}",
                tenant_slug=tenant_slug,
                payment_purpose="SAAS_INVOICE",
                metadata={
                    "invoice_number": inv["invoice_number"],
                    "tenant_id": tenant_id,
                    "tenant_slug": tenant_slug,
                    "proof_attachment_url": proof_attachment_url,
                    "slip_bytes": slip_bytes,
                    "slip_filename": slip_filename,
                    "media_root": media_root,
                    "bank_reference": bank_reference,
                },
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    saas_method = ADAPTER_TO_SAAS_PAYMENT_METHOD.get(gw["adapter_type"], "CARD")
    verification_status = "PENDING_VERIFICATION" if checkout.requires_maker_checker else "VERIFIED"

    payment_row = (
        await ctrl_db.execute(
            text(
                """
                INSERT INTO saas_payments (
                    invoice_id, tenant_id, idempotency_key, payment_method,
                    provider_reference, currency_code, amount, status,
                    recorded_by, gateway_provider, checkout_session_id,
                    proof_attachment_url, verification_status, metadata_json
                )
                VALUES (
                    CAST(:iid AS uuid), CAST(:tid AS uuid), :ikey, :method,
                    :pref, :cur, :amt, 'PENDING',
                    :actor, :gprov, :csid,
                    :proof_url, :vstatus, CAST(:meta AS jsonb)
                )
                RETURNING id::text AS id
                """
            ),
            {
                "iid": inv["id"],
                "tid": tenant_id,
                "ikey": idempotency_key,
                "method": saas_method,
                "pref": checkout.provider_reference,
                "cur": inv["currency_code"],
                "amt": charge_amount,
                "actor": recorded_by,
                "gprov": norm_provider,
                "csid": checkout.checkout_session_id,
                "proof_url": checkout.proof_attachment_url,
                "vstatus": verification_status,
                "meta": json.dumps(
                    {
                        "invoice_number": inv["invoice_number"],
                        "adapter_type": gw["adapter_type"],
                        "checkout_url": checkout.checkout_url,
                        "requires_maker_checker": checkout.requires_maker_checker,
                    }
                ),
            },
        )
    ).mappings().one()

    await ctrl_db.execute(
        text(
            """
            INSERT INTO platform_audit_logs (
                actor_label, tenant_id, action, resource_type, resource_id, new_values
            )
            VALUES (
                :actor, CAST(:tid AS uuid), 'SAAS_CHECKOUT_INITIATED', 'saas_payments',
                :pid, CAST(:vals AS jsonb)
            )
            """
        ),
        {
            "actor": recorded_by,
            "tid": tenant_id,
            "pid": payment_row["id"],
            "vals": json.dumps(
                {
                    "invoice_id": inv["id"],
                    "provider": norm_provider,
                    "amount": float(charge_amount),
                    "checkout_session_id": checkout.checkout_session_id,
                    "requires_maker_checker": checkout.requires_maker_checker,
                    "proof_attachment_url": checkout.proof_attachment_url,
                }
            ),
        },
    )
    await ctrl_db.commit()

    return {
        "idempotent_replay": False,
        "payment_id": payment_row["id"],
        "invoice_id": inv["id"],
        "invoice_number": inv["invoice_number"],
        **checkout.to_dict(),
    }


async def _settle_saas_invoice_and_unlock_tenant(
    ctrl_db: AsyncSession,
    *,
    inv: dict[str, Any],
    paid_delta: Decimal,
    actor_label: str,
    payment_id: str,
    audit_action: str,
) -> dict[str, Any]:
    """Marks `saas_invoices` paid/partially paid, immediately lifts billing gates, and invalidates Redis caches."""
    new_amount_paid = quantize_saas_money(Decimal(str(inv["amount_paid"])) + paid_delta)
    total_due = quantize_saas_money(Decimal(str(inv["total_amount"])))
    fully_paid = new_amount_paid >= total_due
    new_inv_status = "PAID" if fully_paid else "PARTIALLY_PAID"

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

    gate_lifted = False
    previous_sub_status = None
    if fully_paid and inv.get("subscription_id"):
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
        if sub:
            previous_sub_status = sub["status"]
            if sub["status"] in {"TRIALING", "PAST_DUE", "READ_ONLY_GRACE", "SUSPENDED"}:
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
                gate_lifted = True

    await ctrl_db.execute(
        text(
            """
            INSERT INTO platform_audit_logs (
                actor_label, tenant_id, action, resource_type, resource_id, new_values
            )
            VALUES (
                :actor, CAST(:tid AS uuid), :action, 'saas_payments',
                :pid, CAST(:vals AS jsonb)
            )
            """
        ),
        {
            "actor": actor_label,
            "tid": inv["tenant_id"],
            "action": audit_action,
            "pid": payment_id,
            "vals": json.dumps(
                {
                    "invoice_id": inv["id"],
                    "invoice_number": inv["invoice_number"],
                    "paid_delta": float(paid_delta),
                    "invoice_status": new_inv_status,
                    "previous_subscription_status": previous_sub_status,
                    "billing_gate_lifted": gate_lifted,
                }
            ),
        },
    )
    await ctrl_db.commit()

    await invalidate_billing_entitlements_cache(
        inv["tenant_id"],
        slug=inv.get("tenant_slug"),
        custom_domain=inv.get("tenant_custom_domain"),
    )
    if inv.get("tenant_slug"):
        await invalidate_tenant_cache(inv["tenant_slug"], inv.get("tenant_custom_domain"))

    return {
        "invoice_status": new_inv_status,
        "amount_paid": float(new_amount_paid),
        "billing_gate_lifted": gate_lifted,
        "previous_subscription_status": previous_sub_status,
        "new_subscription_status": "ACTIVE" if gate_lifted else previous_sub_status,
    }


async def process_saas_payment_webhook(
    ctrl_db: AsyncSession,
    *,
    provider: str,
    raw_body: bytes,
    headers: dict[str, str],
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Processes an inbound SaaS payment webhook with HMAC-SHA256 verification, replay dedup & gate lifting."""
    norm_provider = provider.strip().upper()
    gw = (
        await ctrl_db.execute(
            text(
                """
                SELECT provider, adapter_type, is_enabled, is_sandbox,
                       public_config_json, encrypted_credentials
                FROM platform_payment_gateways
                WHERE provider = :prov
                LIMIT 1
                """
            ),
            {"prov": norm_provider},
        )
    ).mappings().first()
    if not gw or not gw["is_enabled"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Platform payment gateway '{norm_provider}' is not enabled.",
        )

    creds = decrypt_vault_payload(gw["encrypted_credentials"])
    pub_cfg = gw["public_config_json"] if isinstance(gw["public_config_json"], dict) else json.loads(gw["public_config_json"] or "{}")
    adapter = get_payment_adapter(
        provider=gw["provider"],
        adapter_type=gw["adapter_type"],
        is_sandbox=bool(gw["is_sandbox"]),
        public_config=pub_cfg,
        secret_credentials=creds,
    )

    verified = adapter.verify_webhook(raw_body, headers, now_ts=now_ts)
    if not verified.valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=verified.reason,
        )

    if not verified.event_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload is missing required event_id for replay protection.",
        )

    # Deduplication check on (provider, event_id)
    dup = (
        await ctrl_db.execute(
            text(
                """
                SELECT id::text AS id, payment_id::text AS payment_id, processing_status
                FROM saas_webhook_events
                WHERE provider = :prov AND event_id = :eid
                LIMIT 1
                """
            ),
            {"prov": norm_provider, "eid": verified.event_id},
        )
    ).mappings().first()
    if dup:
        return {
            "status": "DUPLICATE_IGNORED",
            "idempotent_replay": True,
            "provider": norm_provider,
            "event_id": verified.event_id,
            "payment_id": dup["payment_id"],
        }

    payload_sha = hashlib.sha256(raw_body).hexdigest()
    if verified.status != "SUCCEEDED":
        inserted_evt = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO saas_webhook_events (
                        provider, event_id, event_type, signature_verified,
                        processing_status, payload_sha256, payload_json
                    )
                    VALUES (
                        :prov, :eid, :etype, TRUE,
                        'PROCESSED', :sha, CAST(:payload AS jsonb)
                    )
                    ON CONFLICT (provider, event_id) DO NOTHING
                    RETURNING id::text
                    """
                ),
                {
                    "prov": norm_provider,
                    "eid": verified.event_id,
                    "etype": verified.event_type or "webhook.ignored",
                    "sha": payload_sha,
                    "payload": json.dumps(verified.raw_payload),
                },
            )
        ).scalar_one_or_none()
        if not inserted_evt:
            return {
                "status": "DUPLICATE_IGNORED",
                "idempotent_replay": True,
                "provider": norm_provider,
                "event_id": verified.event_id,
                "payment_id": None,
            }
        await ctrl_db.commit()
        return {
            "status": "ACKNOWLEDGED_NON_FINAL",
            "idempotent_replay": False,
            "provider": norm_provider,
            "event_id": verified.event_id,
            "gateway_status": verified.status,
        }

    if not verified.reference_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload is missing invoice_id / reference_id.",
        )

    inv = (
        await ctrl_db.execute(
            text(
                """
                SELECT i.id::text AS id, i.invoice_number, i.tenant_id::text AS tenant_id,
                       i.subscription_id::text AS subscription_id, i.status, i.currency_code,
                       i.total_amount, i.amount_paid,
                       t.slug AS tenant_slug, t.custom_domain AS tenant_custom_domain
                FROM saas_invoices i
                JOIN tenants t ON t.id = i.tenant_id
                WHERE i.id = CAST(:iid AS uuid)
                FOR UPDATE OF i
                """
            ),
            {"iid": verified.reference_id},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced SaaS invoice not found.")

    pay_amt = (
        quantize_saas_money(verified.amount)
        if verified.amount is not None
        else quantize_saas_money(Decimal(str(inv["total_amount"])) - Decimal(str(inv["amount_paid"])))
    )
    payment_idem = f"saas-wh:{norm_provider.lower()}:{verified.event_id}"[:128]

    payment_row = (
        await ctrl_db.execute(
            text(
                """
                INSERT INTO saas_payments (
                    invoice_id, tenant_id, idempotency_key, payment_method,
                    provider_reference, currency_code, amount, status,
                    recorded_by, gateway_provider, verification_status, metadata_json
                )
                VALUES (
                    CAST(:iid AS uuid), CAST(:tid AS uuid), :ikey, 'GATEWAY_WEBHOOK',
                    :pref, :cur, :amt, 'COMPLETED',
                    :actor, :gprov, 'VERIFIED', CAST(:meta AS jsonb)
                )
                RETURNING id::text AS id
                """
            ),
            {
                "iid": inv["id"],
                "tid": inv["tenant_id"],
                "ikey": payment_idem,
                "pref": verified.provider_reference or verified.event_id,
                "cur": verified.currency_code or inv["currency_code"],
                "amt": pay_amt,
                "actor": f"webhook:{norm_provider.lower()}",
                "gprov": norm_provider,
                "meta": json.dumps({"event_id": verified.event_id, "event_type": verified.event_type}),
            },
        )
    ).mappings().one()

    inserted_saas_evt = (
        await ctrl_db.execute(
            text(
                """
                INSERT INTO saas_webhook_events (
                    provider, event_id, event_type, invoice_id, tenant_id, payment_id,
                    signature_verified, processing_status, payload_sha256, payload_json
                )
                VALUES (
                    :prov, :eid, :etype, CAST(:iid AS uuid), CAST(:tid AS uuid), CAST(:pid AS uuid),
                    TRUE, 'PROCESSED', :sha, CAST(:payload AS jsonb)
                )
                ON CONFLICT (provider, event_id) DO NOTHING
                RETURNING id::text
                """
            ),
            {
                "prov": norm_provider,
                "eid": verified.event_id,
                "etype": verified.event_type or "payment.succeeded",
                "iid": inv["id"],
                "tid": inv["tenant_id"],
                "pid": payment_row["id"],
                "sha": payload_sha,
                "payload": json.dumps(verified.raw_payload),
            },
        )
    ).scalar_one_or_none()
    if not inserted_saas_evt:
        await ctrl_db.rollback()
        return {
            "status": "DUPLICATE_IGNORED",
            "idempotent_replay": True,
            "provider": norm_provider,
            "event_id": verified.event_id,
        }

    settlement = await _settle_saas_invoice_and_unlock_tenant(
        ctrl_db,
        inv=dict(inv),
        paid_delta=pay_amt,
        actor_label=f"webhook:{norm_provider.lower()}",
        payment_id=payment_row["id"],
        audit_action="SAAS_WEBHOOK_PAYMENT_SETTLED",
    )

    return {
        "status": "PROCESSED",
        "idempotent_replay": False,
        "provider": norm_provider,
        "event_id": verified.event_id,
        "payment_id": payment_row["id"],
        "invoice_id": inv["id"],
        "tenant_id": inv["tenant_id"],
        **settlement,
    }


async def verify_saas_bank_transfer_slip(
    ctrl_db: AsyncSession,
    *,
    payment_id: str,
    decision: str,
    actor_label: str,
    notes: str | None = None,
) -> dict[str, Any]:
    """Super Admin Maker-Checker verification of a submitted SaaS bank-transfer slip."""
    norm_dec = decision.strip().upper()
    if norm_dec not in {"VERIFIED", "REJECTED"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Decision must be VERIFIED or REJECTED.",
        )

    pay = (
        await ctrl_db.execute(
            text(
                """
                SELECT p.id::text AS id, p.invoice_id::text AS invoice_id, p.tenant_id::text AS tenant_id,
                       p.amount, p.status, p.verification_status, p.recorded_by,
                       i.invoice_number, i.subscription_id::text AS subscription_id,
                       i.currency_code, i.total_amount, i.amount_paid,
                       t.slug AS tenant_slug, t.custom_domain AS tenant_custom_domain
                FROM saas_payments p
                JOIN saas_invoices i ON i.id = p.invoice_id
                JOIN tenants t ON t.id = p.tenant_id
                WHERE p.id = CAST(:pid AS uuid)
                FOR UPDATE OF p, i
                """
            ),
            {"pid": payment_id},
        )
    ).mappings().first()
    if not pay:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SaaS payment record not found.")
    if pay["verification_status"] != "PENDING_VERIFICATION":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Payment {payment_id} is already {pay['verification_status']}.",
        )
    if pay["recorded_by"] and pay["recorded_by"] == actor_label:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Maker-Checker violation: submitter cannot self-verify a bank transfer slip.",
        )

    if norm_dec == "REJECTED":
        await ctrl_db.execute(
            text(
                """
                UPDATE saas_payments
                SET status = 'FAILED',
                    verification_status = 'REJECTED',
                    verified_by = :actor,
                    verified_at = NOW(),
                    metadata_json = metadata_json || CAST(:meta AS jsonb)
                WHERE id = CAST(:pid AS uuid)
                """
            ),
            {
                "actor": actor_label,
                "meta": json.dumps({"rejection_notes": notes}),
                "pid": payment_id,
            },
        )
        await ctrl_db.commit()
        return {
            "payment_id": payment_id,
            "verification_status": "REJECTED",
            "billing_gate_lifted": False,
        }

    await ctrl_db.execute(
        text(
            """
            UPDATE saas_payments
            SET status = 'COMPLETED',
                verification_status = 'VERIFIED',
                verified_by = :actor,
                verified_at = NOW(),
                paid_at = NOW(),
                metadata_json = metadata_json || CAST(:meta AS jsonb)
            WHERE id = CAST(:pid AS uuid)
            """
        ),
        {
            "actor": actor_label,
            "meta": json.dumps({"verification_notes": notes}),
            "pid": payment_id,
        },
    )

    settlement = await _settle_saas_invoice_and_unlock_tenant(
        ctrl_db,
        inv={
            "id": pay["invoice_id"],
            "invoice_number": pay["invoice_number"],
            "tenant_id": pay["tenant_id"],
            "subscription_id": pay["subscription_id"],
            "currency_code": pay["currency_code"],
            "total_amount": pay["total_amount"],
            "amount_paid": pay["amount_paid"],
            "tenant_slug": pay["tenant_slug"],
            "tenant_custom_domain": pay["tenant_custom_domain"],
        },
        paid_delta=quantize_saas_money(pay["amount"]),
        actor_label=actor_label,
        payment_id=payment_id,
        audit_action="SAAS_BANK_SLIP_VERIFIED",
    )

    # Enqueue SaaS subscription payment approval notification to control-plane notification_outbox
    try:
        from app.modules.communications.notification_engine import (
            OMNICHANNEL_DEFAULT_TEMPLATES,
            render_notification_template,
        )

        contact_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT t.name_ar, t.name_en,
                           (SELECT tr.admin_email FROM tenant_registrations tr WHERE tr.slug = t.slug ORDER BY tr.created_at DESC LIMIT 1) AS admin_email
                    FROM tenants t
                    WHERE t.id = CAST(:tid AS uuid)
                    LIMIT 1
                    """
                ),
                {"tid": pay["tenant_id"]},
            )
        ).mappings().first()
        recipient_email = (contact_row["admin_email"] if contact_row else None) or f"admin@{pay['tenant_slug']}.edu-ye.online"
        tpl = OMNICHANNEL_DEFAULT_TEMPLATES["SAAS_SUBSCRIPTION_APPROVED"]
        vars_map = {
            "institution_name": (contact_row["name_ar"] if contact_row else pay["tenant_slug"]),
            "receipt_no": pay["invoice_number"],
            "amount": f"{quantize_saas_money(pay['amount'])} {pay['currency_code']}",
        }
        await ctrl_db.execute(
            text(
                """
                INSERT INTO notification_outbox (channel, recipient, subject, body, status)
                VALUES ('EMAIL', :rcpt, :sub, :body, 'QUEUED')
                """
            ),
            {
                "rcpt": recipient_email,
                "sub": render_notification_template(tpl["subject_ar"], vars_map),
                "body": render_notification_template(tpl["body_ar"], vars_map),
            },
        )
        await ctrl_db.commit()
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Failed to enqueue SaaS payment receipt notification for payment_id=%s: %s",
            payment_id,
            exc,
        )

    return {
        "payment_id": payment_id,
        "verification_status": "VERIFIED",
        **settlement,
    }


async def list_active_platform_payment_methods_for_tenants(
    ctrl_db: AsyncSession,
) -> list[dict[str, Any]]:
    """Returns enabled platform payment gateways with public details ONLY (ZERO secrets) for tenant billing."""
    rows = (
        await ctrl_db.execute(
            text(
                """
                SELECT id, provider, adapter_type, display_name_en, display_name_ar,
                       is_enabled, is_sandbox, supported_currencies, public_config_json,
                       updated_at
                FROM platform_payment_gateways
                WHERE is_enabled = TRUE
                ORDER BY provider ASC
                """
            )
        )
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        prov_code = str(r["provider"]).upper()
        defn = get_provider_definition(prov_code)
        pub_cfg = r["public_config_json"]
        if isinstance(pub_cfg, str):
            try:
                pub_cfg = json.loads(pub_cfg)
            except ValueError:
                pub_cfg = {}
        currencies = r["supported_currencies"]
        if isinstance(currencies, str):
            try:
                currencies = json.loads(currencies)
            except ValueError:
                currencies = []
        out.append(
            {
                "id": str(r["id"]),
                "provider": prov_code,
                "adapter_type": str(r["adapter_type"]).upper(),
                "category": defn.category if defn else str(r["adapter_type"]).upper(),
                "settlement_flow": defn.settlement_flow if defn else "HYBRID",
                "accent_color": defn.accent_color if defn else "#4F46E5",
                "display_name_en": r["display_name_en"],
                "display_name_ar": r["display_name_ar"],
                "is_sandbox": bool(r["is_sandbox"]),
                "supported_currencies": currencies if isinstance(currencies, list) else [],
                "public_config_json": pub_cfg if isinstance(pub_cfg, dict) else {},
            }
        )
    return out


async def test_platform_payment_gateway_config(
    ctrl_db: AsyncSession,
    *,
    provider: str,
    public_config_json: dict[str, Any] | None = None,
    credentials: dict[str, Any] | None = None,
    supported_currencies: list[str] | None = None,
    is_sandbox: bool | None = None,
) -> dict[str, Any]:
    """Validates saved or draft platform payment gateway configuration without returning plaintext secrets."""
    norm_provider = provider.strip().upper()
    existing = (
        await ctrl_db.execute(
            text(
                """
                SELECT provider, adapter_type, is_sandbox, supported_currencies,
                       public_config_json, encrypted_credentials
                FROM platform_payment_gateways
                WHERE UPPER(provider) = UPPER(:prov)
                LIMIT 1
                """
            ),
            {"prov": norm_provider},
        )
    ).mappings().first()

    merged_pub: dict[str, Any] = {}
    merged_creds: dict[str, Any] = {}
    effective_currencies = list(supported_currencies or [])
    effective_sandbox = True if is_sandbox is None else bool(is_sandbox)

    if existing:
        ex_pub = existing["public_config_json"]
        if isinstance(ex_pub, str):
            try:
                ex_pub = json.loads(ex_pub)
            except ValueError:
                ex_pub = {}
        if isinstance(ex_pub, dict):
            merged_pub.update(ex_pub)
        merged_creds.update(decrypt_vault_payload(existing["encrypted_credentials"]))
        if not effective_currencies:
            ex_cur = existing["supported_currencies"]
            if isinstance(ex_cur, str):
                try:
                    ex_cur = json.loads(ex_cur)
                except ValueError:
                    ex_cur = []
            if isinstance(ex_cur, list):
                effective_currencies = [str(c) for c in ex_cur]
        if is_sandbox is None:
            effective_sandbox = bool(existing["is_sandbox"])

    if public_config_json:
        merged_pub.update({k: v for k, v in public_config_json.items() if v is not None})
    if credentials:
        for k, v in credentials.items():
            if v is not None and str(v).strip():
                merged_creds[str(k)] = v

    return validate_provider_configuration(
        provider_code=norm_provider,
        public_config=merged_pub,
        secrets_dict=merged_creds,
        supported_currencies=effective_currencies or ["YER", "SAR", "USD"],
        is_sandbox=effective_sandbox,
    )


async def submit_tenant_subscription_payment_request(
    ctrl_db: AsyncSession,
    *,
    tenant_id: str,
    tenant_slug: str,
    provider: str,
    amount: Decimal,
    currency_code: str,
    reference_no: str,
    payer_phone_or_account: str | None = None,
    invoice_id: str | None = None,
    notes: str | None = None,
    proof_bytes: bytes | None = None,
    proof_filename: str | None = None,
    media_root: Path | str | None = None,
    idempotency_key: str | None = None,
    recorded_by: str = "tenant_billing_admin",
) -> dict[str, Any]:
    """Submits a tenant SaaS subscription remittance / wallet / bank transfer proof for Super-Admin verification."""
    norm_provider = provider.strip().upper()
    norm_cur = (currency_code or "USD").strip().upper()[:3]
    clean_ref = (reference_no or "").strip()
    if not clean_ref:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Payment reference number is required.",
        )

    pay_amt = quantize_saas_money(amount)
    if pay_amt <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Payment amount must be strictly positive.",
        )

    gw = (
        await ctrl_db.execute(
            text(
                """
                SELECT provider, adapter_type, is_enabled, is_sandbox,
                       display_name_en, display_name_ar
                FROM platform_payment_gateways
                WHERE UPPER(provider) = UPPER(:prov)
                LIMIT 1
                """
            ),
            {"prov": norm_provider},
        )
    ).mappings().first()
    if not gw or not gw["is_enabled"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Platform payment gateway '{norm_provider}' is not enabled.",
        )

    proof_url: str | None = None
    proof_meta: dict[str, Any] = {}
    if proof_bytes is not None:
        try:
            stored = validate_and_store_payment_proof(
                scope_slug="platform",
                subfolder="subscription_proofs",
                raw_bytes=proof_bytes,
                original_filename=proof_filename,
                media_root=media_root,
                url_prefix="/api/v1/super-admin/payment-gateways/proofs",
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        proof_url = stored["public_url"]
        proof_meta = {
            "proof_filename": stored["filename"],
            "proof_original_filename": stored["original_filename"],
            "proof_mime_type": stored["mime_type"],
            "proof_size_bytes": stored["size_bytes"],
            "proof_sha256": stored["checksum_sha256"],
        }

    # Resolve target SaaS invoice (explicit, latest unpaid, or auto-issued subscription invoice)
    inv_row: Any = None
    if invoice_id:
        inv_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, invoice_number, status, currency_code,
                           total_amount, amount_paid
                    FROM saas_invoices
                    WHERE id = CAST(:iid AS uuid) AND tenant_id = CAST(:tid AS uuid)
                    LIMIT 1
                    """
                ),
                {"iid": invoice_id, "tid": tenant_id},
            )
        ).mappings().first()
        if not inv_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SaaS invoice not found.")
        if inv_row["status"] in {"PAID", "VOIDED"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"SaaS invoice {inv_row['invoice_number']} is already {inv_row['status']}.",
            )
    else:
        inv_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id, invoice_number, status, currency_code,
                           total_amount, amount_paid
                    FROM saas_invoices
                    WHERE tenant_id = CAST(:tid AS uuid)
                      AND status NOT IN ('PAID', 'VOIDED')
                    ORDER BY created_at DESC
                    LIMIT 1
                    """
                ),
                {"tid": tenant_id},
            )
        ).mappings().first()

    if not inv_row:
        sub_row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text AS id
                    FROM tenant_subscriptions
                    WHERE tenant_id = CAST(:tid AS uuid)
                    ORDER BY created_at DESC
                    LIMIT 1
                    """
                ),
                {"tid": tenant_id},
            )
        ).mappings().first()
        auto_inv_no = f"INV-SUB-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
        qr_digest = hashlib.sha256(f"{tenant_id}|{auto_inv_no}|{pay_amt}|{norm_cur}".encode("utf-8")).hexdigest()
        inv_row = (
            await ctrl_db.execute(
                text(
                    """
                    INSERT INTO saas_invoices (
                        tenant_id, subscription_id, invoice_number, status,
                        currency_code, subtotal_amount, discount_amount, vat_amount,
                        total_amount, amount_paid, due_date, qr_verification_digest, line_items_json
                    )
                    VALUES (
                        CAST(:tid AS uuid), CAST(:sid AS uuid), :inv_no, 'ISSUED',
                        :cur, :amt, 0.00, 0.00,
                        :amt, 0.00, CURRENT_DATE + INTERVAL '7 days', :qrd, CAST(:items AS jsonb)
                    )
                    RETURNING id::text AS id, invoice_number, status, currency_code,
                              total_amount, amount_paid
                    """
                ),
                {
                    "tid": tenant_id,
                    "sid": sub_row["id"] if sub_row else None,
                    "inv_no": auto_inv_no,
                    "cur": norm_cur,
                    "amt": pay_amt,
                    "qrd": qr_digest,
                    "items": json.dumps(
                        [
                            {
                                "description_en": f"Subscription Remittance ({norm_provider})",
                                "description_ar": f"سداد اشتراك عبر {gw['display_name_ar']}",
                                "amount": float(pay_amt),
                                "currency_code": norm_cur,
                            }
                        ]
                    ),
                },
            )
        ).mappings().one()

    ikey = (idempotency_key or str(uuid4())).strip()[:128]
    saas_method = ADAPTER_TO_SAAS_PAYMENT_METHOD.get(str(gw["adapter_type"]).upper(), "BANK_TRANSFER")
    meta_payload = {
        "invoice_number": inv_row["invoice_number"],
        "provider_name_en": gw["display_name_en"],
        "provider_name_ar": gw["display_name_ar"],
        "payer_phone_or_account": (payer_phone_or_account or "").strip() or None,
        "notes": (notes or "").strip() or None,
        "submitted_via": "tenant_billing_remittance",
        **proof_meta,
    }

    payment_row = (
        await ctrl_db.execute(
            text(
                """
                INSERT INTO saas_payments (
                    invoice_id, tenant_id, idempotency_key, payment_method,
                    provider_reference, currency_code, amount, status,
                    recorded_by, gateway_provider, proof_attachment_url,
                    verification_status, metadata_json
                )
                VALUES (
                    CAST(:iid AS uuid), CAST(:tid AS uuid), :ikey, :method,
                    :pref, :cur, :amt, 'PENDING',
                    :actor, :gprov, :proof_url,
                    'PENDING_VERIFICATION', CAST(:meta AS jsonb)
                )
                RETURNING id::text AS id, created_at
                """
            ),
            {
                "iid": inv_row["id"],
                "tid": tenant_id,
                "ikey": ikey,
                "method": saas_method,
                "pref": clean_ref[:150],
                "cur": norm_cur,
                "amt": pay_amt,
                "actor": recorded_by,
                "gprov": norm_provider,
                "proof_url": proof_url,
                "meta": json.dumps(meta_payload),
            },
        )
    ).mappings().one()

    await ctrl_db.execute(
        text(
            """
            INSERT INTO platform_audit_logs (
                actor_label, tenant_id, action, resource_type, resource_id, new_values
            )
            VALUES (
                :actor, CAST(:tid AS uuid), 'SAAS_SUBSCRIPTION_PAYMENT_SUBMITTED', 'saas_payments',
                :pid, CAST(:vals AS jsonb)
            )
            """
        ),
        {
            "actor": recorded_by,
            "tid": tenant_id,
            "pid": payment_row["id"],
            "vals": json.dumps(
                {
                    "invoice_id": inv_row["id"],
                    "provider": norm_provider,
                    "amount": float(pay_amt),
                    "currency_code": norm_cur,
                    "reference_no": clean_ref,
                    "proof_attachment_url": proof_url,
                }
            ),
        },
    )
    await ctrl_db.commit()

    return {
        "payment_id": payment_row["id"],
        "invoice_id": inv_row["id"],
        "invoice_number": inv_row["invoice_number"],
        "provider": norm_provider,
        "payment_method": saas_method,
        "amount": float(pay_amt),
        "currency_code": norm_cur,
        "reference_no": clean_ref,
        "payer_phone_or_account": meta_payload["payer_phone_or_account"],
        "proof_attachment_url": proof_url,
        "status": "PENDING",
        "verification_status": "PENDING_VERIFICATION",
        "created_at": (
            payment_row["created_at"].isoformat()
            if hasattr(payment_row["created_at"], "isoformat")
            else str(payment_row["created_at"])
        ),
    }


# ------------------------------------------------------------------
# 4. Tenant Plane Services: Per-School Gateways, Student Checkout & Webhooks
# ------------------------------------------------------------------
async def list_tenant_payment_gateways(db: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id, provider, adapter_type, display_name_en, display_name_ar,
                       is_enabled, is_sandbox, supported_purposes, supported_currencies,
                       public_config_json, encrypted_credentials, gl_clearing_account_code,
                       updated_at
                FROM tenant_payment_gateways
                ORDER BY provider ASC
                """
            )
        )
    ).mappings().all()
    return [serialize_gateway_row(r) for r in rows]


async def upsert_tenant_payment_gateway(
    db: AsyncSession,
    *,
    provider: str,
    adapter_type: str | None,
    display_name_en: str,
    display_name_ar: str,
    is_enabled: bool,
    is_sandbox: bool,
    supported_purposes: list[str],
    supported_currencies: list[str],
    public_config_json: dict[str, Any],
    credentials: dict[str, Any] | None,
    gl_clearing_account_code: str,
    updated_by_user_id: str | None,
) -> dict[str, Any]:
    norm_provider = provider.strip().upper()
    norm_adapter = resolve_adapter_type(norm_provider, adapter_type)
    clean_purposes = [p.strip().upper() for p in supported_purposes if p.strip().upper() in SUPPORTED_PAYMENT_PURPOSES]
    if not clean_purposes:
        clean_purposes = sorted(SUPPORTED_PAYMENT_PURPOSES)

    existing = (
        await db.execute(
            text(
                "SELECT id, encrypted_credentials FROM tenant_payment_gateways WHERE provider = :prov LIMIT 1"
            ),
            {"prov": norm_provider},
        )
    ).mappings().first()

    merged_creds = decrypt_vault_payload(existing["encrypted_credentials"]) if existing else {}
    if credentials:
        for k, v in credentials.items():
            if v is not None and str(v).strip():
                merged_creds[str(k)] = v
    encrypted_blob = encrypt_vault_payload(merged_creds) if merged_creds else None

    row = (
        await db.execute(
            text(
                """
                INSERT INTO tenant_payment_gateways (
                    provider, adapter_type, display_name_en, display_name_ar,
                    is_enabled, is_sandbox, supported_purposes, supported_currencies,
                    public_config_json, encrypted_credentials, gl_clearing_account_code,
                    updated_by
                )
                VALUES (
                    :prov, :atype, :name_en, :name_ar,
                    :enabled, :sandbox, CAST(:purposes AS jsonb), CAST(:currencies AS jsonb),
                    CAST(:pub_cfg AS jsonb), :enc_creds, :gl_code,
                    CAST(:actor AS uuid)
                )
                ON CONFLICT (provider) DO UPDATE SET
                    adapter_type = EXCLUDED.adapter_type,
                    display_name_en = EXCLUDED.display_name_en,
                    display_name_ar = EXCLUDED.display_name_ar,
                    is_enabled = EXCLUDED.is_enabled,
                    is_sandbox = EXCLUDED.is_sandbox,
                    supported_purposes = EXCLUDED.supported_purposes,
                    supported_currencies = EXCLUDED.supported_currencies,
                    public_config_json = EXCLUDED.public_config_json,
                    encrypted_credentials = COALESCE(EXCLUDED.encrypted_credentials, tenant_payment_gateways.encrypted_credentials),
                    gl_clearing_account_code = EXCLUDED.gl_clearing_account_code,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                RETURNING id, provider, adapter_type, display_name_en, display_name_ar,
                          is_enabled, is_sandbox, supported_purposes, supported_currencies,
                          public_config_json, encrypted_credentials, gl_clearing_account_code,
                          updated_at
                """
            ),
            {
                "prov": norm_provider,
                "atype": norm_adapter,
                "name_en": display_name_en.strip(),
                "name_ar": display_name_ar.strip(),
                "enabled": is_enabled,
                "sandbox": is_sandbox,
                "purposes": json.dumps(clean_purposes),
                "currencies": json.dumps([c.strip().upper() for c in supported_currencies]),
                "pub_cfg": json.dumps(public_config_json or {}),
                "enc_creds": encrypted_blob,
                "gl_code": (gl_clearing_account_code or ACCOUNT_ONLINE_CLEARING).strip(),
                "actor": updated_by_user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return serialize_gateway_row(row)


async def initiate_student_online_checkout(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    provider: str,
    payment_purpose: str,
    amount: Decimal,
    currency_code: str | None,
    idempotency_key: str,
    student_id: str | None = None,
    invoice_id: str | None = None,
    campus_id: str | None = None,
    return_url: str | None = None,
    customer_email: str | None = None,
    customer_phone: str | None = None,
    proof_attachment_url: str | None = None,
    slip_bytes: bytes | None = None,
    slip_filename: str | None = None,
    media_root: Path | str | None = None,
    bank_reference: str | None = None,
    cheque_number: str | None = None,
    drawer_bank: str | None = None,
    maturity_date: str | None = None,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Initiates a per-school student checkout for invoices, installments, canteen wallet, or exam/reg fees."""
    validate_uuidv4_idempotency_key(idempotency_key)
    norm_provider = provider.strip().upper()
    norm_purpose = payment_purpose.strip().upper()
    if norm_purpose not in SUPPORTED_PAYMENT_PURPOSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported payment_purpose '{payment_purpose}'.",
        )

    gw = (
        await db.execute(
            text(
                """
                SELECT provider, adapter_type, is_enabled, is_sandbox,
                       supported_purposes, public_config_json, encrypted_credentials,
                       gl_clearing_account_code
                FROM tenant_payment_gateways
                WHERE provider = :prov
                LIMIT 1
                """
            ),
            {"prov": norm_provider},
        )
    ).mappings().first()
    if not gw or not gw["is_enabled"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"School payment gateway '{norm_provider}' is not configured or enabled.",
        )

    purposes = gw["supported_purposes"] if isinstance(gw["supported_purposes"], list) else json.loads(gw["supported_purposes"] or "[]")
    if purposes and norm_purpose not in [str(p).upper() for p in purposes]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Gateway '{norm_provider}' is not enabled for payment purpose '{norm_purpose}'.",
        )

    resolved_student_id = student_id
    resolved_campus_id = campus_id
    charge_currency = (currency_code or tenant.currency_code or "YER").strip().upper()
    charge_amount = quantize_money(amount)

    if invoice_id:
        inv = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, student_id::text AS student_id, campus_id::text AS campus_id,
                           net_amount, paid_amount, status,
                           COALESCE(currency_code, :default_cur) AS currency_code
                    FROM student_invoices
                    WHERE id = CAST(:iid AS uuid)
                    LIMIT 1
                    """
                ),
                {"iid": invoice_id, "default_cur": charge_currency},
            )
        ).mappings().first()
        if not inv:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student invoice not found.")
        if inv["status"] in {"PAID", "CANCELLED", "VOIDED"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Student invoice is already {inv['status']}.",
            )
        balance = quantize_money(Decimal(str(inv["net_amount"])) - Decimal(str(inv["paid_amount"])))
        if charge_amount > balance:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Amount ({charge_amount}) exceeds remaining invoice balance ({balance}).",
            )
        resolved_student_id = resolved_student_id or inv["student_id"]
        resolved_campus_id = resolved_campus_id or inv["campus_id"]
        charge_currency = str(inv["currency_code"] or charge_currency).upper()

    creds = decrypt_vault_payload(gw["encrypted_credentials"])
    pub_cfg = gw["public_config_json"] if isinstance(gw["public_config_json"], dict) else json.loads(gw["public_config_json"] or "{}")
    adapter = get_payment_adapter(
        provider=gw["provider"],
        adapter_type=gw["adapter_type"],
        is_sandbox=bool(gw["is_sandbox"]),
        public_config=pub_cfg,
        secret_credentials=creds,
    )

    ref_id = invoice_id or resolved_student_id or str(uuid4())
    try:
        checkout = adapter.create_checkout(
            CheckoutRequest(
                amount=charge_amount,
                currency_code=charge_currency,
                reference_id=ref_id,
                idempotency_key=idempotency_key,
                description_en=f"{tenant.slug} — {norm_purpose}",
                description_ar=f"دفعة {norm_purpose} — {tenant.slug}",
                customer_email=customer_email,
                customer_phone=customer_phone,
                return_url=return_url,
                callback_url=f"/api/v1/webhooks/tenant-payments/{tenant.slug}/{norm_provider.lower()}",
                tenant_slug=tenant.slug,
                payment_purpose=norm_purpose,
                metadata={
                    "student_id": resolved_student_id,
                    "invoice_id": invoice_id,
                    "campus_id": resolved_campus_id,
                    "payment_purpose": norm_purpose,
                    "tenant_slug": tenant.slug,
                    "proof_attachment_url": proof_attachment_url,
                    "slip_bytes": slip_bytes,
                    "slip_filename": slip_filename,
                    "media_root": media_root,
                    "bank_reference": bank_reference,
                    "cheque_number": cheque_number,
                    "drawer_bank": drawer_bank,
                    "maturity_date": maturity_date,
                },
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    pending_receipt_id: str | None = None
    # Offline bank-transfer / cheque for an invoice logs a PENDING_VERIFICATION receipt for Maker-Checker
    if checkout.requires_maker_checker and invoice_id and resolved_student_id:
        receipt_method = ADAPTER_TO_RECEIPT_METHOD.get(gw["adapter_type"], "BANK_TRANSFER")
        receipt_no = f"MC-RCP-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
        rec_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO payment_receipts (
                        receipt_no, invoice_id, student_id, amount, payment_method,
                        external_reference, proof_attachment_url, verification_status,
                        received_by, idempotency_key, origin_node_id
                    )
                    VALUES (
                        :rno, CAST(:iid AS uuid), CAST(:sid AS uuid), :amt, :pmethod,
                        :eref, :proof_url, 'PENDING_VERIFICATION',
                        CAST(:actor AS uuid), :ikey, :origin
                    )
                    ON CONFLICT (idempotency_key) DO UPDATE SET
                        proof_attachment_url = COALESCE(EXCLUDED.proof_attachment_url, payment_receipts.proof_attachment_url)
                    RETURNING id::text AS id
                    """
                ),
                {
                    "rno": receipt_no,
                    "iid": invoice_id,
                    "sid": resolved_student_id,
                    "amt": charge_amount,
                    "pmethod": receipt_method,
                    "eref": checkout.provider_reference,
                    "proof_url": checkout.proof_attachment_url,
                    "actor": actor_user_id,
                    "ikey": idempotency_key[:64],
                    "origin": f"checkout:{norm_provider.lower()[:24]}",
                },
            )
        ).mappings().one()
        pending_receipt_id = rec_row["id"]
        await db.commit()

    return {
        "tenant_slug": tenant.slug,
        "payment_purpose": norm_purpose,
        "student_id": resolved_student_id,
        "invoice_id": invoice_id,
        "pending_receipt_id": pending_receipt_id,
        **checkout.to_dict(),
    }


async def resolve_tenant_by_slug(tenant_slug: str) -> TenantContext:
    """Loads a TenantContext directly from Control Plane by slug (for public tenant payment webhooks)."""
    clean_slug = tenant_slug.strip().lower()
    async with ControlSessionLocal() as ctrl_db:
        row = (
            await ctrl_db.execute(
                text(
                    """
                    SELECT id::text, slug, custom_domain, institution_type, institution_sector,
                           status, db_host, db_port, db_name, db_user, db_password_encrypted,
                           COALESCE(db_ssl_mode, 'prefer') AS db_ssl_mode,
                           default_locale, currency_code, enabled_modules,
                           COALESCE(branding_config, '{}'::jsonb) AS branding_config,
                           COALESCE(hide_platform_branding, FALSE) AS hide_platform_branding
                    FROM tenants
                    WHERE slug = :slug
                    LIMIT 1
                    """
                ),
                {"slug": clean_slug},
            )
        ).mappings().first()

    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="School tenant not found.")
    plain_pwd = decrypt_secret(row["db_password_encrypted"])
    db_uri = build_tenant_db_uri(row["db_user"], plain_pwd, row["db_host"], row["db_port"], row["db_name"])
    return TenantContext(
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


async def process_tenant_payment_webhook(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    provider: str,
    raw_body: bytes,
    headers: dict[str, str],
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Processes per-school payment webhooks: HMAC-SHA256 validation, event_id dedup & balanced Double-Entry GL."""
    norm_provider = provider.strip().upper()
    gw = (
        await db.execute(
            text(
                """
                SELECT provider, adapter_type, is_enabled, is_sandbox,
                       public_config_json, encrypted_credentials, gl_clearing_account_code
                FROM tenant_payment_gateways
                WHERE provider = :prov
                LIMIT 1
                """
            ),
            {"prov": norm_provider},
        )
    ).mappings().first()
    if not gw or not gw["is_enabled"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tenant payment gateway '{norm_provider}' is not enabled for '{tenant.slug}'.",
        )

    creds = decrypt_vault_payload(gw["encrypted_credentials"])
    pub_cfg = gw["public_config_json"] if isinstance(gw["public_config_json"], dict) else json.loads(gw["public_config_json"] or "{}")
    adapter = get_payment_adapter(
        provider=gw["provider"],
        adapter_type=gw["adapter_type"],
        is_sandbox=bool(gw["is_sandbox"]),
        public_config=pub_cfg,
        secret_credentials=creds,
    )

    verified = adapter.verify_webhook(raw_body, headers, now_ts=now_ts)
    if not verified.valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=verified.reason,
        )

    if not verified.event_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload is missing required event_id.",
        )

    # Deduplication on (provider, event_id)
    dup = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, receipt_id::text AS receipt_id,
                       journal_entry_id::text AS journal_entry_id, processing_status
                FROM tenant_payment_webhook_events
                WHERE provider = :prov AND event_id = :eid
                LIMIT 1
                """
            ),
            {"prov": norm_provider, "eid": verified.event_id},
        )
    ).mappings().first()
    if dup:
        return {
            "status": "DUPLICATE_IGNORED",
            "idempotent_replay": True,
            "tenant_slug": tenant.slug,
            "provider": norm_provider,
            "event_id": verified.event_id,
            "receipt_id": dup["receipt_id"],
            "journal_entry_id": dup["journal_entry_id"],
        }

    purpose = (verified.payment_purpose or "STUDENT_INVOICE").strip().upper()
    if purpose not in SUPPORTED_PAYMENT_PURPOSES:
        purpose = "STUDENT_INVOICE"
    payload_sha = hashlib.sha256(raw_body).hexdigest()

    if verified.status != "SUCCEEDED":
        inserted_tevt = (
            await db.execute(
                text(
                    """
                    INSERT INTO tenant_payment_webhook_events (
                        provider, event_id, event_type, payment_purpose,
                        signature_verified, processing_status, payload_sha256, payload_json
                    )
                    VALUES (
                        :prov, :eid, :etype, :purpose,
                        TRUE, 'PROCESSED', :sha, CAST(:payload AS jsonb)
                    )
                    ON CONFLICT (provider, event_id) DO NOTHING
                    RETURNING id::text
                    """
                ),
                {
                    "prov": norm_provider,
                    "eid": verified.event_id,
                    "etype": verified.event_type or "payment.non_final",
                    "purpose": purpose,
                    "sha": payload_sha,
                    "payload": json.dumps(verified.raw_payload),
                },
            )
        ).scalar_one_or_none()
        if not inserted_tevt:
            return {
                "status": "DUPLICATE_IGNORED",
                "idempotent_replay": True,
                "tenant_slug": tenant.slug,
                "provider": norm_provider,
                "event_id": verified.event_id,
            }
        await db.commit()
        return {
            "status": "ACKNOWLEDGED_NON_FINAL",
            "idempotent_replay": False,
            "tenant_slug": tenant.slug,
            "provider": norm_provider,
            "event_id": verified.event_id,
        }

    clearing_account = (gw.get("gl_clearing_account_code") or ACCOUNT_ONLINE_CLEARING).strip()
    receipt_method = ADAPTER_TO_RECEIPT_METHOD.get(gw["adapter_type"], "ONLINE_GATEWAY")
    meta = verified.metadata or {}
    raw_payload = verified.raw_payload or {}
    pay_amt = quantize_money(verified.amount) if verified.amount is not None else Decimal("0.00")
    base_currency = (tenant.currency_code or "YER").strip().upper()
    tx_currency = (verified.currency_code or base_currency).strip().upper()

    student_id: str | None = str(raw_payload.get("student_id") or meta.get("student_id") or "").strip() or None
    invoice_id: str | None = (
        str(raw_payload.get("invoice_id") or meta.get("invoice_id") or "").strip()
        or (verified.reference_id if purpose in {"STUDENT_INVOICE", "INSTALLMENT"} else None)
    )
    campus_id: str | None = str(raw_payload.get("campus_id") or meta.get("campus_id") or "").strip() or None
    receipt_id: str | None = None
    receipt_no: str | None = None
    funding_source = "PARENT"
    wallet_liability = ACCOUNT_WALLET_DEPOSITS
    invoice_fx_rate: Decimal | None = None
    tx_fx_rate: Decimal | None = None

    if purpose in {"STUDENT_INVOICE", "INSTALLMENT"} and invoice_id:
        inv = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, student_id::text AS student_id, campus_id::text AS campus_id,
                           funding_source, net_amount, paid_amount, status,
                           COALESCE(currency_code, :default_cur) AS currency_code,
                           COALESCE(fx_rate_used, 1.000000) AS fx_rate_used
                    FROM student_invoices
                    WHERE id = CAST(:iid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"iid": invoice_id, "default_cur": base_currency},
            )
        ).mappings().first()
        if not inv:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student invoice not found.")

        net_amt = quantize_money(inv["net_amount"])
        paid_amt = quantize_money(inv["paid_amount"])
        inv_currency = str(inv["currency_code"] or base_currency).upper()
        inv_fx = quantize_fx(inv.get("fx_rate_used") or Decimal("1.000000"))
        if pay_amt <= Decimal("0.00"):
            pay_amt = quantize_money(net_amt - paid_amt)
        if not verified.currency_code:
            tx_currency = inv_currency

        tx_fx_rate = await resolve_locked_fx_rate(
            db, base_currency=base_currency, quote_currency=tx_currency, as_of_date=date.today()
        )
        rcp_base_amount = compute_base_currency_amount(
            pay_amt,
            currency_code=tx_currency,
            fx_rate_used=tx_fx_rate,
            base_currency=base_currency,
        )

        student_id = inv["student_id"]
        campus_id = inv["campus_id"]
        funding_source = str(inv["funding_source"] or "PARENT")

        inv_status = normalize_invoice_status(str(inv["status"]))
        if tx_currency == inv_currency:
            applied_amt = pay_amt
            invoice_fx_rate = inv_fx
        elif inv_currency == base_currency:
            applied_amt = rcp_base_amount
            invoice_fx_rate = None
        else:
            applied_amt = None

        suspense_reason: str | None = None
        if inv_status in {"VOIDED", "DRAFT", "PAID"}:
            suspense_reason = f"INVOICE_{inv_status}"
        elif applied_amt is None:
            suspense_reason = "CURRENCY_MISMATCH"
        elif paid_amt + applied_amt > net_amt:
            suspense_reason = "OVERPAYMENT"

        if suspense_reason is not None:
            if pay_amt <= Decimal("0.00"):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot capture webhook payment for invoice in state {inv_status}.",
                )
            unalloc_idem = f"unalloc:{norm_provider.lower()}:{verified.event_id}"[:160]
            gl_entry = await post_journal_entry(
                db,
                campus_id=UUID(campus_id),
                entry_date=date.today(),
                reference_type="PAYMENT",
                reference_id=UUID(inv["id"]),
                description=(
                    f"Unallocated webhook capture ({suspense_reason}) via {norm_provider} ({verified.event_id})"
                ),
                lines=[
                    JournalLineInput(account_code=clearing_account, debit=pay_amt),
                    JournalLineInput(account_code=ACCOUNT_UNALLOCATED_RECEIPTS, credit=pay_amt),
                ],
                created_by=None,
                entry_prefix="SUSP-JE",
                currency_code=tx_currency,
                fx_rate_used=tx_fx_rate,
                base_currency=base_currency,
                idempotency_key=unalloc_idem,
            )
            je_id = gl_entry["journal_entry_id"]
            unalloc_row = (
                await db.execute(
                    text(
                        """
                        INSERT INTO unallocated_receipts (
                            source, reason, campus_id, invoice_id, student_id,
                            amount, currency_code, fx_rate_used, base_currency_amount,
                            payment_method, external_reference, idempotency_key,
                            journal_entry_id, status
                        )
                        VALUES (
                            :src, :reason, CAST(:cid AS uuid), CAST(:iid AS uuid), CAST(:sid AS uuid),
                            :amt, :cur, :fx, :base_amt,
                            :pmethod, :eref, :ikey,
                            CAST(:jeid AS uuid), 'OPEN'
                        )
                        RETURNING id::text AS id
                        """
                    ),
                    {
                        "src": f"gateway:{norm_provider.lower()}",
                        "reason": suspense_reason,
                        "cid": campus_id,
                        "iid": inv["id"],
                        "sid": student_id,
                        "amt": pay_amt,
                        "cur": tx_currency,
                        "fx": tx_fx_rate,
                        "base_amt": rcp_base_amount,
                        "pmethod": receipt_method,
                        "eref": verified.provider_reference or verified.event_id,
                        "ikey": unalloc_idem,
                        "jeid": je_id,
                    },
                )
            ).mappings().one()
            inserted_susp_evt = (
                await db.execute(
                    text(
                        """
                        INSERT INTO tenant_payment_webhook_events (
                            provider, event_id, event_type, payment_purpose,
                            student_id, invoice_id, receipt_id, journal_entry_id,
                            signature_verified, processing_status, payload_sha256, payload_json
                        )
                        VALUES (
                            :prov, :eid, :etype, :purpose,
                            CAST(:sid AS uuid), CAST(:iid AS uuid), NULL, CAST(:jeid AS uuid),
                            TRUE, 'SUSPENSE', :sha, CAST(:payload AS jsonb)
                        )
                        ON CONFLICT (provider, event_id) DO NOTHING
                        RETURNING id::text
                        """
                    ),
                    {
                        "prov": norm_provider,
                        "eid": verified.event_id,
                        "etype": verified.event_type or "payment.succeeded",
                        "purpose": purpose,
                        "sid": student_id,
                        "iid": invoice_id,
                        "jeid": je_id,
                        "sha": payload_sha,
                        "payload": json.dumps(verified.raw_payload),
                    },
                )
            ).scalar_one_or_none()
            if not inserted_susp_evt:
                await db.rollback()
                return {
                    "status": "DUPLICATE_IGNORED",
                    "idempotent_replay": True,
                    "tenant_slug": tenant.slug,
                    "provider": norm_provider,
                    "event_id": verified.event_id,
                }
            await db.commit()
            return {
                "status": "ROUTED_TO_SUSPENSE",
                "reason": suspense_reason,
                "idempotent_replay": False,
                "tenant_slug": tenant.slug,
                "provider": norm_provider,
                "event_id": verified.event_id,
                "payment_purpose": purpose,
                "student_id": student_id,
                "invoice_id": invoice_id,
                "unallocated_receipt_id": unalloc_row["id"],
                "amount": float(pay_amt),
                "currency_code": tx_currency,
                "fx_rate_used": float(tx_fx_rate),
                "journal_entry": gl_entry,
                "gl_balanced": True,
            }

        receipt_no = f"PG-RCP-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
        idem_key = f"twh:{norm_provider.lower()}:{verified.event_id}"[:64]
        rec_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO payment_receipts (
                        receipt_no, invoice_id, student_id, amount, payment_method,
                        external_reference, verification_status, idempotency_key,
                        origin_node_id, currency_code, fx_rate_used, base_currency_amount
                    )
                    VALUES (
                        :rno, CAST(:iid AS uuid), CAST(:sid AS uuid), :amt, :pmethod,
                        :eref, 'VERIFIED', :ikey, :origin, :cur, :fx, :base_amt
                    )
                    RETURNING id::text AS id
                    """
                ),
                {
                    "rno": receipt_no,
                    "iid": inv["id"],
                    "sid": student_id,
                    "amt": pay_amt,
                    "pmethod": receipt_method,
                    "eref": verified.provider_reference or verified.event_id,
                    "ikey": idem_key,
                    "origin": f"gateway:{norm_provider.lower()[:24]}",
                    "cur": tx_currency,
                    "fx": tx_fx_rate,
                    "base_amt": rcp_base_amount,
                },
            )
        ).mappings().one()
        receipt_id = rec_row["id"]

        new_paid = paid_amt + applied_amt
        target_status = "PAID" if new_paid >= net_amt else "PARTIALLY_PAID"
        new_inv_status = validate_invoice_transition(inv["status"], target_status)
        await db.execute(
            text(
                "UPDATE student_invoices SET paid_amount = :p, status = :s, updated_at = NOW() WHERE id = CAST(:iid AS uuid)"
            ),
            {"p": new_paid, "s": new_inv_status, "iid": inv["id"]},
        )
    elif purpose == "CANTEEN_WALLET":
        if not student_id:
            student_id = verified.reference_id
        if not student_id or pay_amt <= Decimal("0.00"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="CANTEEN_WALLET webhook requires student_id and positive amount.",
            )
        tx_fx_rate = await resolve_locked_fx_rate(
            db, base_currency=base_currency, quote_currency=tx_currency, as_of_date=date.today()
        )
        wallet = (
            await db.execute(
                text(
                    """
                    SELECT w.id::text AS id, w.liability_gl_code, s.campus_id::text AS campus_id
                    FROM student_wallets w
                    JOIN students s ON s.id = w.student_id
                    WHERE w.student_id = CAST(:sid AS uuid)
                    FOR UPDATE OF w
                    """
                ),
                {"sid": student_id},
            )
        ).mappings().first()
        if not wallet:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student canteen wallet not found.")
        wallet_liability = str(wallet["liability_gl_code"] or ACCOUNT_WALLET_DEPOSITS)
        campus_id = campus_id or wallet["campus_id"]
        await db.execute(
            text(
                """
                UPDATE student_wallets
                SET balance_amount = balance_amount + :amt, updated_at = NOW()
                WHERE id = CAST(:wid AS uuid)
                """
            ),
            {"amt": pay_amt, "wid": wallet["id"]},
        )
        await db.execute(
            text(
                """
                INSERT INTO canteen_pos_transactions (
                    wallet_id, student_id, tx_type, amount, items_json,
                    allergen_check_passed, idempotency_key
                )
                VALUES (
                    CAST(:wid AS uuid), CAST(:sid AS uuid), 'TOPUP', :amt, '[]'::jsonb,
                    TRUE, :ikey
                )
                """
            ),
            {
                "wid": wallet["id"],
                "sid": student_id,
                "amt": pay_amt,
                "ikey": f"wt:{norm_provider.lower()}:{verified.event_id}"[:64],
            },
        )
    else:
        # REMOTE_EXAM / REGISTRATION_FEE
        if pay_amt <= Decimal("0.00"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{purpose} webhook requires a positive payment amount.",
            )
        tx_fx_rate = await resolve_locked_fx_rate(
            db, base_currency=base_currency, quote_currency=tx_currency, as_of_date=date.today()
        )
        if not campus_id and student_id:
            campus_id = (
                await db.execute(
                    text("SELECT campus_id::text FROM students WHERE id = CAST(:sid AS uuid) LIMIT 1"),
                    {"sid": student_id},
                )
            ).scalar_one_or_none()
        if not campus_id:
            campus_id = (
                await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
            ).scalar_one_or_none()

    if not campus_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to resolve campus_id for double-entry GL journal posting.",
        )

    if tx_fx_rate is None:
        tx_fx_rate = await resolve_locked_fx_rate(
            db, base_currency=base_currency, quote_currency=tx_currency, as_of_date=date.today()
        )

    je_idem = f"twh-je:{norm_provider.lower()}:{verified.event_id}"[:160]
    if purpose in {"STUDENT_INVOICE", "INSTALLMENT"} and receipt_id and receipt_no:
        receipt_lines, has_fx = build_receipt_journal_lines(
            amount=pay_amt,
            payment_method=receipt_method,
            funding_source=funding_source,
            currency_code=tx_currency,
            fx_rate_used=tx_fx_rate,
            base_currency=base_currency,
            invoice_fx_rate=invoice_fx_rate,
            asset_account_override=clearing_account,
        )
        suffix = " (with Realized FX)" if has_fx else ""
        gl_entry = await post_journal_entry(
            db,
            campus_id=UUID(campus_id),
            entry_date=date.today(),
            reference_type="PAYMENT",
            reference_id=UUID(receipt_id),
            description=f"Online {purpose} payment via {norm_provider} ({verified.event_id}){suffix}",
            lines=receipt_lines,
            created_by=None,
            entry_prefix="PG-JE",
            currency_code=tx_currency,
            fx_rate_used=tx_fx_rate,
            base_currency=base_currency,
            idempotency_key=je_idem,
        )
        gl_balanced = True
    else:
        gl_spec = build_student_payment_gl_lines(
            payment_purpose=purpose,
            amount=pay_amt,
            asset_account_code=clearing_account,
            funding_source=funding_source,
            wallet_liability_account=wallet_liability,
            settle_receivable=bool(invoice_id),
        )
        ref_uuid = UUID(receipt_id) if receipt_id else (UUID(invoice_id) if invoice_id else uuid4())
        gl_entry = await post_journal_entry(
            db,
            campus_id=UUID(campus_id),
            entry_date=date.today(),
            reference_type="PAYMENT",
            reference_id=ref_uuid,
            description=f"Online {purpose} payment via {norm_provider} ({verified.event_id})",
            lines=gl_spec["lines"],
            created_by=None,
            entry_prefix="PG-JE",
            currency_code=tx_currency,
            fx_rate_used=tx_fx_rate,
            base_currency=base_currency,
            idempotency_key=je_idem,
        )
        gl_balanced = gl_spec["balanced"]
    je_id = gl_entry["journal_entry_id"]

    inserted_proc_evt = (
        await db.execute(
            text(
                """
                INSERT INTO tenant_payment_webhook_events (
                    provider, event_id, event_type, payment_purpose,
                    student_id, invoice_id, receipt_id, journal_entry_id,
                    signature_verified, processing_status, payload_sha256, payload_json
                )
                VALUES (
                    :prov, :eid, :etype, :purpose,
                    CAST(:sid AS uuid), CAST(:iid AS uuid), CAST(:rid AS uuid), CAST(:jeid AS uuid),
                    TRUE, 'PROCESSED', :sha, CAST(:payload AS jsonb)
                )
                ON CONFLICT (provider, event_id) DO NOTHING
                RETURNING id::text
                """
            ),
            {
                "prov": norm_provider,
                "eid": verified.event_id,
                "etype": verified.event_type or "payment.succeeded",
                "purpose": purpose,
                "sid": student_id,
                "iid": invoice_id,
                "rid": receipt_id,
                "jeid": je_id,
                "sha": payload_sha,
                "payload": json.dumps(verified.raw_payload),
            },
        )
    ).scalar_one_or_none()
    if not inserted_proc_evt:
        await db.rollback()
        return {
            "status": "DUPLICATE_IGNORED",
            "idempotent_replay": True,
            "tenant_slug": tenant.slug,
            "provider": norm_provider,
            "event_id": verified.event_id,
        }
    await db.commit()

    return {
        "status": "PROCESSED",
        "idempotent_replay": False,
        "tenant_slug": tenant.slug,
        "provider": norm_provider,
        "event_id": verified.event_id,
        "payment_purpose": purpose,
        "student_id": student_id,
        "invoice_id": invoice_id,
        "receipt_id": receipt_id,
        "amount": float(pay_amt),
        "currency_code": tx_currency,
        "fx_rate_used": float(tx_fx_rate),
        "journal_entry": gl_entry,
        "gl_balanced": gl_balanced,
    }


# ------------------------------------------------------------------
# 5. Tenant Plane Services: Staff Payout Methods & Payroll Disbursement
# ------------------------------------------------------------------
def _serialize_staff_payout_row(row: Any) -> dict[str, Any]:
    r = dict(row)
    return {
        "id": str(r["id"]),
        "staff_id": str(r["staff_id"]),
        "payout_method": r["payout_method"],
        "bank_code": r.get("bank_code"),
        "bank_name": r.get("bank_name"),
        "wallet_provider": r.get("wallet_provider"),
        "account_holder_name": r["account_holder_name"],
        "masked_destination": r["masked_destination"],
        "currency_code": r["currency_code"],
        "is_verified": bool(r.get("is_verified", False)),
        "updated_at": r["updated_at"].isoformat() if hasattr(r.get("updated_at"), "isoformat") else r.get("updated_at"),
    }


async def get_staff_payout_method(db: AsyncSession, *, staff_id: str) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id, staff_id, payout_method, bank_code, bank_name, wallet_provider,
                       account_holder_name, masked_destination, currency_code, is_verified, updated_at
                FROM staff_payout_methods
                WHERE staff_id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": staff_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Staff payout method has not been configured yet.",
        )
    return _serialize_staff_payout_row(row)


async def upsert_staff_payout_method(
    db: AsyncSession,
    *,
    staff_id: str,
    payout_method: str,
    account_holder_name: str,
    currency_code: str = "YER",
    bank_code: str | None = None,
    bank_name: str | None = None,
    iban: str | None = None,
    account_number: str | None = None,
    wallet_provider: str | None = None,
    wallet_number: str | None = None,
    national_id: str | None = None,
    is_verified: bool = False,
    updated_by_user_id: str | None = None,
) -> dict[str, Any]:
    norm_method = payout_method.strip().upper()
    if norm_method not in SUPPORTED_PAYOUT_METHODS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported payout_method '{payout_method}'. Allowed: {sorted(SUPPORTED_PAYOUT_METHODS)}.",
        )

    if norm_method == "BANK_WPS":
        dest = (iban or account_number or "").strip()
        if not dest:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="iban or account_number is required for BANK_WPS payout method.",
            )
    elif norm_method == "MOBILE_WALLET":
        dest = (wallet_number or "").strip()
        if not dest or not (wallet_provider or "").strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="wallet_provider and wallet_number are required for MOBILE_WALLET payout method.",
            )
    else:
        dest = (national_id or account_number or norm_method).strip()

    secret_details = {
        "iban": (iban or "").strip() or None,
        "account_number": (account_number or "").strip() or None,
        "wallet_number": (wallet_number or "").strip() or None,
        "national_id": (national_id or "").strip() or None,
    }
    encrypted_details = encrypt_vault_payload(secret_details)
    masked = mask_destination_account(dest)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO staff_payout_methods (
                    staff_id, payout_method, bank_code, bank_name, wallet_provider,
                    account_holder_name, masked_destination, encrypted_account_details,
                    currency_code, is_verified, updated_by
                )
                VALUES (
                    CAST(:sid AS uuid), :pmethod, :bcode, :bname, :wprov,
                    :holder, :masked, :enc_details,
                    :cur, :verified, CAST(:actor AS uuid)
                )
                ON CONFLICT (staff_id) DO UPDATE SET
                    payout_method = EXCLUDED.payout_method,
                    bank_code = EXCLUDED.bank_code,
                    bank_name = EXCLUDED.bank_name,
                    wallet_provider = EXCLUDED.wallet_provider,
                    account_holder_name = EXCLUDED.account_holder_name,
                    masked_destination = EXCLUDED.masked_destination,
                    encrypted_account_details = EXCLUDED.encrypted_account_details,
                    currency_code = EXCLUDED.currency_code,
                    is_verified = EXCLUDED.is_verified,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                RETURNING id, staff_id, payout_method, bank_code, bank_name, wallet_provider,
                          account_holder_name, masked_destination, currency_code, is_verified, updated_at
                """
            ),
            {
                "sid": staff_id,
                "pmethod": norm_method,
                "bcode": (bank_code or "").strip().upper() or None,
                "bname": (bank_name or "").strip() or None,
                "wprov": (wallet_provider or "").strip().upper() or None,
                "holder": account_holder_name.strip(),
                "masked": masked,
                "enc_details": encrypted_details,
                "cur": currency_code.strip().upper(),
                "verified": is_verified,
                "actor": updated_by_user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return _serialize_staff_payout_row(row)


async def disburse_payroll_run_with_payouts(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    run_id: str,
    idempotency_key: str,
    disbursement_date: date | None = None,
    actor_user_id: str | None = None,
    liability_account_code: str = PAYROLL_LIABILITY_GL_ACCOUNT,
) -> dict[str, Any]:
    """Disburses an approved payroll run per staff payout method, generating WPS CSV, wallet batch & balanced GL."""
    validate_uuidv4_idempotency_key(idempotency_key)

    existing_batch = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, payroll_run_id::text AS payroll_run_id,
                       total_amount, staff_count, channel_breakdown_json,
                       wps_csv_checksum_sha256, wallet_batch_payload_json,
                       journal_entry_id::text AS journal_entry_id
                FROM payroll_disbursement_batches
                WHERE idempotency_key = :ikey
                LIMIT 1
                """
            ),
            {"ikey": idempotency_key},
        )
    ).mappings().first()
    if existing_batch:
        return {
            "idempotent_replay": True,
            "batch_id": existing_batch["id"],
            "payroll_run_id": existing_batch["payroll_run_id"],
            "status": "PAID",
            "total_amount": float(existing_batch["total_amount"]),
            "staff_count": existing_batch["staff_count"],
            "channel_breakdown": existing_batch["channel_breakdown_json"],
            "wps_csv_checksum_sha256": existing_batch["wps_csv_checksum_sha256"],
            "wallet_batch_payload": existing_batch["wallet_batch_payload_json"],
            "journal_entry_id": existing_batch["journal_entry_id"],
        }

    run = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, period_month,
                       status, total_net, journal_entry_id::text AS journal_entry_id
                FROM payroll_runs
                WHERE id = CAST(:rid AS uuid)
                FOR UPDATE
                """
            ),
            {"rid": run_id},
        )
    ).mappings().first()
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll run not found.")
    if run["status"] == "PAID":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Payroll run has already been disbursed.",
        )
    if run["status"] != "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Payroll run must be APPROVED before disbursement (current status: {run['status']}).",
        )

    item_rows = (
        await db.execute(
            text(
                """
                SELECT pi.staff_id::text AS staff_id,
                       pi.basic_salary, pi.allowances_total, pi.overtime_amount,
                       pi.deductions_total, pi.net_salary,
                       sp.employee_code, sp.bank_iban AS legacy_bank_iban,
                       u.full_name_en, u.full_name_ar,
                       spm.payout_method, spm.bank_code, spm.bank_name,
                       spm.wallet_provider, spm.account_holder_name,
                       spm.encrypted_account_details, spm.currency_code
                FROM payroll_items pi
                JOIN staff_profiles sp ON sp.id = pi.staff_id
                JOIN users u ON u.id = sp.user_id
                LEFT JOIN staff_payout_methods spm ON spm.staff_id = pi.staff_id
                WHERE pi.payroll_run_id = CAST(:rid AS uuid)
                ORDER BY sp.employee_code ASC
                """
            ),
            {"rid": run_id},
        )
    ).mappings().all()
    if not item_rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payroll run contains no staff payroll items to disburse.",
        )

    period_val = run["period_month"]
    pay_period = period_val.strftime("%Y-%m") if hasattr(period_val, "strftime") else str(period_val)[:7]
    batch_ref = f"PAY-{pay_period.replace('-', '')}-{uuid4().hex[:6].upper()}"
    disb_date = disbursement_date or date.today()
    run_currency = (tenant.currency_code or "YER").strip().upper()

    resolved_items: list[dict[str, Any]] = []
    bank_wps_items: list[dict[str, Any]] = []
    wallet_items: list[dict[str, Any]] = []
    cash_vouchers: list[dict[str, Any]] = []
    cheque_register: list[dict[str, Any]] = []

    for row in item_rows:
        method = str(row.get("payout_method") or ("BANK_WPS" if row.get("legacy_bank_iban") else "CASH_VOUCHER")).upper()
        decrypted = decrypt_vault_payload(row.get("encrypted_account_details"))
        net_amt = quantize_money(row["net_salary"])
        holder = row.get("account_holder_name") or row["full_name_en"]
        cur = (row.get("currency_code") or run_currency).upper()

        entry = {
            "staff_id": row["staff_id"],
            "employee_code": row["employee_code"],
            "full_name_en": row["full_name_en"],
            "full_name_ar": row["full_name_ar"],
            "account_holder_name": holder,
            "payout_method": method,
            "bank_code": row.get("bank_code"),
            "bank_name": row.get("bank_name"),
            "iban": decrypted.get("iban") or row.get("legacy_bank_iban"),
            "account_number": decrypted.get("account_number"),
            "wallet_provider": row.get("wallet_provider"),
            "wallet_number": decrypted.get("wallet_number"),
            "currency_code": cur,
            "allowances_total": quantize_money(row.get("allowances_total") or 0),
            "deductions_total": quantize_money(row.get("deductions_total") or 0),
            "net_salary": net_amt,
        }
        resolved_items.append(entry)

        if method == "BANK_WPS":
            bank_wps_items.append(entry)
        elif method == "MOBILE_WALLET":
            wallet_items.append(entry)
        elif method == "CASH_VOUCHER":
            cash_vouchers.append(
                {
                    "voucher_no": f"CV-{batch_ref}-{row['employee_code']}",
                    "staff_id": row["staff_id"],
                    "employee_code": row["employee_code"],
                    "recipient_name": holder,
                    "amount": float(net_amt),
                    "currency_code": cur,
                }
            )
        elif method == "CHEQUE":
            cheque_register.append(
                {
                    "cheque_ref": f"CHQ-{batch_ref}-{row['employee_code']}",
                    "staff_id": row["staff_id"],
                    "employee_code": row["employee_code"],
                    "payee_name": holder,
                    "amount": float(net_amt),
                    "currency_code": cur,
                }
            )

    wps_export = (
        generate_wps_bank_csv(
            bank_wps_items,
            pay_period=pay_period,
            batch_reference=batch_ref,
            currency_code=run_currency,
        )
        if bank_wps_items
        else None
    )
    wallet_batch = (
        generate_wallet_batch_payload(
            wallet_items,
            pay_period=pay_period,
            batch_reference=batch_ref,
            currency_code=run_currency,
        )
        if wallet_items
        else None
    )

    gl_spec = build_payroll_disbursement_gl_lines(
        resolved_items,
        liability_account_code=liability_account_code,
    )
    gl_entry = await post_journal_entry(
        db,
        campus_id=UUID(run["campus_id"]),
        entry_date=disb_date,
        reference_type="PAYROLL",
        reference_id=UUID(run["id"]),
        description=f"Payroll Disbursement Batch {batch_ref} ({pay_period})",
        lines=gl_spec["lines"],
        created_by=UUID(actor_user_id) if actor_user_id else None,
        entry_prefix="PAYD-JE",
        currency_code=run_currency,
        fx_rate_used=Decimal("1.000000"),
        base_currency=run_currency,
        idempotency_key=f"payroll-disb:{idempotency_key}",
    )

    batch_row = (
        await db.execute(
            text(
                """
                INSERT INTO payroll_disbursement_batches (
                    payroll_run_id, idempotency_key, disbursement_date, currency_code,
                    total_amount, staff_count, channel_breakdown_json,
                    wps_csv_checksum_sha256, wallet_batch_payload_json,
                    journal_entry_id, created_by
                )
                VALUES (
                    CAST(:rid AS uuid), :ikey, :ddate, :cur,
                    :total, :scount, CAST(:breakdown AS jsonb),
                    :wps_sha, CAST(:wallet_json AS jsonb),
                    CAST(:jeid AS uuid), CAST(:actor AS uuid)
                )
                RETURNING id::text AS id
                """
            ),
            {
                "rid": run["id"],
                "ikey": idempotency_key,
                "ddate": disb_date,
                "cur": run_currency,
                "total": gl_spec["total_debit"],
                "scount": len(resolved_items),
                "breakdown": json.dumps(gl_spec["channel_totals"]),
                "wps_sha": wps_export["checksum_sha256"] if wps_export else None,
                "wallet_json": json.dumps(wallet_batch or {}),
                "jeid": gl_entry["journal_entry_id"],
                "actor": actor_user_id,
            },
        )
    ).mappings().one()

    await db.execute(
        text("UPDATE payroll_runs SET status = 'PAID' WHERE id = CAST(:rid AS uuid)"),
        {"rid": run["id"]},
    )
    await db.commit()

    return {
        "idempotent_replay": False,
        "batch_id": batch_row["id"],
        "batch_reference": batch_ref,
        "payroll_run_id": run["id"],
        "status": "PAID",
        "pay_period": pay_period,
        "disbursement_date": disb_date.isoformat(),
        "currency_code": run_currency,
        "staff_count": len(resolved_items),
        "total_amount": float(gl_spec["total_debit"]),
        "channel_breakdown": gl_spec["channel_totals"],
        "wps_csv_export": wps_export,
        "wallet_batch_payload": wallet_batch,
        "cash_vouchers": cash_vouchers,
        "cheque_register": cheque_register,
        "disbursement_journal_entry": gl_entry,
        "gl_balanced": gl_spec["balanced"],
    }
