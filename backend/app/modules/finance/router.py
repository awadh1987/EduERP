"""Finance Router: Tuition, Grants, Idempotent Receipts, Bank Proof Queue, WeasyPrint PDF & GL Reports."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import resolve_invoice_funding_source
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    has_permission,
    require_permission,
    resolve_campus_scope,
)
from app.core.state_machines import (
    normalize_invoice_status,
    validate_approval_transition,
    validate_invoice_transition,
    validate_receipt_transition,
    validate_uuidv4_idempotency_key,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.communications.communications_service import (
    enqueue_templated_notification,
)
from app.modules.finance.gl_service import (
    ACCOUNT_BANK_CURRENT,
    ACCOUNT_ENDOWMENT_RESTRICTED_FUNDS,
    ACCOUNT_GOVT_APPROPRIATIONS,
    ACCOUNT_ONLINE_CLEARING,
    ACCOUNT_UNALLOCATED_RECEIPTS,
    JournalLineInput,
    compute_base_currency_amount,
    compute_budget_vs_actual,
    compute_income_statement,
    compute_trial_balance,
    post_invoice_journal,
    post_journal_entry,
    post_receipt_journal,
    quantize_fx,
    quantize_money,
    resolve_locked_fx_rate,
    reverse_journal_entry,
)

finance_router = APIRouter(prefix="/api/v1/finance", tags=["Finance & General Ledger"])

TEMPLATE_DIR = Path(__file__).resolve().parents[2] / "templates" / "pdf"
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media")).resolve()
MAX_PROOF_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_PROOF_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
WEBHOOK_REPLAY_WINDOW_SECONDS = max(
    30, int(os.getenv("PAYMENT_WEBHOOK_REPLAY_WINDOW_SECONDS", "300"))
)


def verify_webhook_hmac_and_timestamp(
    secret: str,
    raw_body: bytes,
    signature_header: str | None,
    timestamp_header: str | None,
    *,
    now_ts: int | None = None,
    max_skew_seconds: int = WEBHOOK_REPLAY_WINDOW_SECONDS,
) -> tuple[bool, str]:
    """Verifies HMAC-SHA256 signature and timestamp replay window for payment gateway webhooks.

    Signed payload format: ``f"{timestamp}.".encode("utf-8") + raw_body``.
    """
    if not secret or not secret.strip():
        return False, "Webhook secret is not configured."
    if not signature_header or not signature_header.strip():
        return False, "Missing X-Webhook-Signature header."
    if not timestamp_header or not timestamp_header.strip():
        return False, "Missing X-Webhook-Timestamp header."

    try:
        req_ts = int(timestamp_header.strip())
    except ValueError:
        return False, "Invalid X-Webhook-Timestamp header (must be Unix epoch seconds)."

    current_ts = int(time.time()) if now_ts is None else int(now_ts)
    if abs(current_ts - req_ts) > max(1, int(max_skew_seconds)):
        return False, "Webhook timestamp outside allowed replay window."

    provided_sig = signature_header.strip()
    if provided_sig.lower().startswith("sha256="):
        provided_sig = provided_sig[7:].strip()

    signed_payload = f"{req_ts}.".encode("utf-8") + raw_body
    expected_sig = hmac.new(
        secret.strip().encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_sig, provided_sig):
        return False, "Invalid webhook signature."

    return True, "OK"

_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


# ------------------------------------------------------------------
# Safe Asset Resolution for WeasyPrint PDF Receipts
# ------------------------------------------------------------------
def _sanitize_hex_color(value: str | None, fallback: str) -> str:
    if value and _HEX_COLOR_RE.match(value.strip()):
        return value.strip()
    return fallback


def _is_safe_public_url(raw_url: str) -> bool:
    parsed = urlparse(raw_url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    except ValueError:
        pass
    return True


def _resolve_branding_asset_for_pdf(raw_url: str | None) -> str | None:
    if not raw_url:
        return None
    cleaned = raw_url.strip()
    if cleaned.startswith("/media/"):
        rel = cleaned[len("/media/"):].lstrip("/")
        candidate = (MEDIA_ROOT / rel).resolve()
        if candidate.is_relative_to(MEDIA_ROOT) and candidate.is_file():
            return candidate.as_uri()
        return None
    if _is_safe_public_url(cleaned):
        return cleaned
    return None


def _safe_weasyprint_url_fetcher(url: str) -> dict[str, Any]:
    """Blocks SSRF & local file reads outside MEDIA_ROOT during PDF rendering."""
    from weasyprint import default_url_fetcher

    parsed = urlparse(url)
    if parsed.scheme == "file":
        candidate = Path(parsed.path).resolve()
        if not candidate.is_relative_to(MEDIA_ROOT):
            raise ValueError("Blocked local file access outside MEDIA_ROOT.")
        return default_url_fetcher(url)
    if _is_safe_public_url(url):
        return default_url_fetcher(url)
    raise ValueError("Blocked disallowed URL scheme or private host in PDF asset.")


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class FeeStructureCreate(BaseModel):
    campus_id: UUID
    academic_year_id: UUID
    program_grade_id: UUID | None = None
    fee_category: Literal[
        "TUITION",
        "REGISTRATION",
        "TRANSPORT",
        "BOOKS",
        "UNIFORM",
        "ACTIVITY",
        "MINISTRY_CAPITATION",
    ]
    name_en: str = Field(..., min_length=2, max_length=150)
    name_ar: str = Field(..., min_length=2, max_length=150)
    amount: Decimal = Field(..., ge=Decimal("0.00"))
    revenue_account_code: str | None = Field(default=None, max_length=30)
    is_mandatory: bool = True


class InstallmentSpec(BaseModel):
    label_en: str = Field(..., min_length=2, max_length=100)
    label_ar: str = Field(..., min_length=2, max_length=100)
    percentage: Decimal = Field(..., gt=Decimal("0.00"), le=Decimal("100.00"))
    due_date: date
    late_fee_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


class InstallmentGenerateRequest(BaseModel):
    plan_type: Literal["ANNUAL", "TERMLY", "MONTHLY", "CUSTOM"] = "TERMLY"
    first_due_date: date
    installment_count: int = Field(default=3, ge=1, le=12)
    late_fee_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    custom_installments: list[InstallmentSpec] | None = None


class ScholarshipGrantCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=40)
    name_en: str = Field(..., min_length=2, max_length=150)
    name_ar: str = Field(..., min_length=2, max_length=150)
    grant_type: Literal[
        "SCHOLARSHIP",
        "SIBLING_DISCOUNT",
        "FINANCIAL_AID",
        "MINISTRY_GRANT",
        "STAFF_CHILD",
    ]
    discount_mode: Literal["PERCENT", "FIXED"]
    discount_value: Decimal = Field(..., ge=Decimal("0.00"))
    funding_gl_account_code: str | None = Field(default=None, max_length=30)


class StudentInvoiceCreate(BaseModel):
    student_id: UUID
    campus_id: UUID
    academic_year_id: UUID
    funding_source: Literal["PARENT", "MINISTRY_GRANT", "SCHOLARSHIP"] | None = None
    fee_structure_id: UUID | None = None
    scholarship_grant_id: UUID | None = None
    auto_apply_sibling_discount: bool = True
    gross_amount: Decimal = Field(..., ge=Decimal("0.00"))
    due_date: date
    initial_status: Literal["DRAFT", "ISSUED"] = "ISSUED"
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))
    idempotency_key: str | None = Field(default=None, max_length=64)


class ApprovalRequestCreate(BaseModel):
    campus_id: UUID
    request_type: Literal["VOID_INVOICE", "REFUND", "FEE_OVERRIDE", "JOURNAL_REVERSAL"]
    target_table: Literal["student_invoices", "payment_receipts", "journal_entries"]
    target_id: UUID
    reason: str = Field(..., min_length=4, max_length=500)
    payload_json: dict[str, Any] = Field(default_factory=dict)


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    review_notes: str | None = Field(default=None, max_length=500)


class InvoiceVoidRequest(BaseModel):
    approval_request_id: UUID | None = None
    reason: str = Field(..., min_length=4, max_length=500)


class BatchInvoiceGenerateRequest(BaseModel):
    campus_id: UUID
    academic_year_id: UUID
    fee_structure_id: UUID
    program_grade_id: UUID | None = None
    funding_source: Literal["PARENT", "MINISTRY_GRANT", "SCHOLARSHIP"] | None = None
    auto_apply_sibling_discount: bool = True
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))


class PaymentReceiptCreate(BaseModel):
    invoice_id: UUID
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    payment_method: Literal[
        "CASH",
        "BANK_TRANSFER",
        "CHEQUE",
        "ONLINE_GATEWAY",
        "MOBILE_WALLET",
    ]
    external_reference: str | None = Field(default=None, max_length=150)
    proof_attachment_url: str | None = Field(default=None, max_length=500)
    origin_node_id: str = Field(default="cloud", max_length=64)
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))
    idempotency_key: str | None = Field(default=None, max_length=64)
    notify_locale: Literal["ar", "en"] = "ar"


class ReceiptVerificationDecision(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    notes: str | None = Field(default=None, max_length=500)
    notify_locale: Literal["ar", "en"] = "ar"


class GatewayWebhookPayload(BaseModel):
    invoice_id: UUID
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    transaction_id: str = Field(..., min_length=4, max_length=150)
    status: Literal["SUCCEEDED", "FAILED"]
    payment_method: Literal["ONLINE_GATEWAY", "MOBILE_WALLET"] = "ONLINE_GATEWAY"
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))


# ------------------------------------------------------------------
# Helpers: Public/Private Discount & Receipt Notification
# ------------------------------------------------------------------
async def _calculate_discount_for_student(
    db: AsyncSession,
    *,
    student_id: UUID,
    gross_amount: Decimal,
    scholarship_grant_id: UUID | None,
    auto_apply_sibling_discount: bool,
    institution_sector: str,
) -> tuple[Decimal, UUID | None]:
    """Computes explicit scholarship or automatic sibling discount for Private schools."""
    gross = quantize_money(gross_amount)
    if gross <= Decimal("0.00"):
        return Decimal("0.00"), scholarship_grant_id

    grant_row = None
    if scholarship_grant_id is not None:
        grant_row = (
            await db.execute(
                text(
                    """
                    SELECT id, discount_mode, discount_value
                    FROM scholarships_and_grants
                    WHERE id = :gid AND is_active = TRUE
                    """
                ),
                {"gid": scholarship_grant_id},
            )
        ).mappings().first()
        if not grant_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Scholarship or grant rule not found or inactive.",
            )
    elif auto_apply_sibling_discount and institution_sector == "PRIVATE":
        # Check if any linked guardian has >= 2 active students enrolled
        sibling_count = (
            await db.execute(
                text(
                    """
                    SELECT COALESCE(MAX(cnt), 0) AS max_siblings
                    FROM (
                        SELECT sg2.guardian_id, COUNT(DISTINCT sg2.student_id) AS cnt
                        FROM student_guardians sg1
                        JOIN student_guardians sg2 ON sg2.guardian_id = sg1.guardian_id
                        JOIN students st ON st.id = sg2.student_id AND st.status = 'ACTIVE'
                        WHERE sg1.student_id = :student_id
                        GROUP BY sg2.guardian_id
                    ) t
                    """
                ),
                {"student_id": student_id},
            )
        ).scalar_one()
        if int(sibling_count or 0) >= 2:
            grant_row = (
                await db.execute(
                    text(
                        """
                        SELECT id, discount_mode, discount_value
                        FROM scholarships_and_grants
                        WHERE grant_type = 'SIBLING_DISCOUNT' AND is_active = TRUE
                        ORDER BY discount_value DESC
                        LIMIT 1
                        """
                    )
                )
            ).mappings().first()

    if not grant_row:
        return Decimal("0.00"), None

    if grant_row["discount_mode"] == "PERCENT":
        pct = min(Decimal("100.00"), quantize_money(grant_row["discount_value"]))
        discount = quantize_money(gross * pct / Decimal("100.00"))
    else:
        discount = min(gross, quantize_money(grant_row["discount_value"]))

    return discount, grant_row["id"]


async def _enqueue_fee_receipt_notification(
    db: AsyncSession,
    *,
    student_id: UUID,
    receipt_no: str,
    amount: Decimal,
    balance: Decimal,
    currency_code: str,
    locale: str = "ar",
) -> None:
    row = (
        await db.execute(
            text(
                """
                SELECT s.full_name_en, s.full_name_ar,
                       COALESCE(g.phone_whatsapp, g.phone_primary) AS phone
                FROM students s
                LEFT JOIN student_guardians sg ON sg.student_id = s.id AND sg.is_financial_sponsor = TRUE
                LEFT JOIN guardians g ON g.id = sg.guardian_id
                WHERE s.id = :student_id
                LIMIT 1
                """
            ),
            {"student_id": student_id},
        )
    ).mappings().first()

    if not row or not row["phone"]:
        return

    student_name = row["full_name_ar"] if locale == "ar" else row["full_name_en"]
    try:
        await enqueue_templated_notification(
            db,
            event_code="FEE_RECEIPT",
            channel="WHATSAPP",
            recipient=str(row["phone"]),
            locale=locale,
            variables={
                "receipt_no": receipt_no,
                "student_name": student_name,
                "amount": f"{quantize_money(amount):.2f}",
                "balance": f"{quantize_money(balance):.2f}",
                "currency": currency_code,
            },
        )
    except HTTPException:
        # Never roll back a verified payment receipt if the optional comms template was removed
        return


# ------------------------------------------------------------------
# 1. Fee Structures & Installment Schedules
# ------------------------------------------------------------------
@finance_router.post("/fee-structures", status_code=status.HTTP_201_CREATED)
async def create_fee_structure(
    payload: FeeStructureCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)

    # Separated Public vs. Private school rules from PRD Section 4
    if tenant.institution_sector == "PUBLIC" and payload.fee_category == "TUITION" and payload.amount > Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Public/Government schools enforce zero-tuition defaults. "
                "Use fee_category='MINISTRY_CAPITATION' for government grants or 'ACTIVITY' for nominal fees."
            ),
        )

    revenue_account_id = None
    if payload.revenue_account_code:
        revenue_account_id = (
            await db.execute(
                text(
                    "SELECT id FROM gl_accounts WHERE code = :code AND account_type = 'REVENUE' AND is_active = TRUE"
                ),
                {"code": payload.revenue_account_code},
            )
        ).scalar_one_or_none()
        if revenue_account_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Revenue GL account '{payload.revenue_account_code}' not found.",
            )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO fee_structures (
                    campus_id, academic_year_id, program_grade_id, fee_category,
                    name_en, name_ar, amount, revenue_account_id, is_mandatory
                )
                VALUES (
                    :campus_id, :academic_year_id, :program_grade_id, :fee_category,
                    :name_en, :name_ar, :amount, :revenue_account_id, :is_mandatory
                )
                RETURNING id, campus_id, academic_year_id, program_grade_id, fee_category,
                          name_en, name_ar, amount, is_mandatory, created_at
                """
            ),
            {
                "campus_id": payload.campus_id,
                "academic_year_id": payload.academic_year_id,
                "program_grade_id": payload.program_grade_id,
                "fee_category": payload.fee_category,
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "amount": quantize_money(payload.amount),
                "revenue_account_id": revenue_account_id,
                "is_mandatory": payload.is_mandatory,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": str(row["id"]),
        "campus_id": str(row["campus_id"]),
        "fee_category": row["fee_category"],
        "name_en": row["name_en"],
        "name_ar": row["name_ar"],
        "amount": float(row["amount"]),
        "institution_sector": tenant.institution_sector,
    }


@finance_router.get("/fee-structures")
async def list_fee_structures(
    campus_id: UUID | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conditions = ["1=1"]
    params: dict[str, Any] = {}
    if campus_id is not None:
        conditions.append("fs.campus_id = :campus_id")
        params["campus_id"] = campus_id
    elif current_user.campus_ids and "*" not in current_user.permissions:
        conditions.append("fs.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]
    if academic_year_id is not None:
        conditions.append("fs.academic_year_id = :academic_year_id")
        params["academic_year_id"] = academic_year_id

    rows = (
        await db.execute(
            text(
                f"""
                SELECT fs.id, fs.campus_id, fs.academic_year_id, fs.program_grade_id,
                       fs.fee_category, fs.name_en, fs.name_ar, fs.amount, fs.is_mandatory,
                       ga.code AS revenue_account_code
                FROM fee_structures fs
                LEFT JOIN gl_accounts ga ON ga.id = fs.revenue_account_id
                WHERE {' AND '.join(conditions)}
                ORDER BY fs.created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            "id": str(r["id"]),
            "campus_id": str(r["campus_id"]),
            "academic_year_id": str(r["academic_year_id"]),
            "program_grade_id": str(r["program_grade_id"]) if r["program_grade_id"] else None,
            "fee_category": r["fee_category"],
            "name_en": r["name_en"],
            "name_ar": r["name_ar"],
            "amount": float(r["amount"]),
            "revenue_account_code": r["revenue_account_code"],
            "is_mandatory": r["is_mandatory"],
        }
        for r in rows
    ]


@finance_router.post(
    "/fee-structures/{fee_structure_id}/installments/generate",
    status_code=status.HTTP_201_CREATED,
)
async def generate_installment_schedule(
    fee_structure_id: UUID,
    payload: InstallmentGenerateRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    fs = (
        await db.execute(
            text("SELECT id, campus_id, amount FROM fee_structures WHERE id = :id"),
            {"id": fee_structure_id},
        )
    ).mappings().first()
    if not fs:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fee structure not found.")
    assert_campus_access(current_user, fs["campus_id"])

    specs: list[InstallmentSpec] = []
    if payload.plan_type == "CUSTOM":
        if not payload.custom_installments:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="custom_installments must be provided when plan_type='CUSTOM'.",
            )
        specs = payload.custom_installments
    else:
        count = 1 if payload.plan_type == "ANNUAL" else payload.installment_count
        step_days = 90 if payload.plan_type == "TERMLY" else 30
        base_pct = quantize_money(Decimal("100.00") / Decimal(count))
        running = Decimal("0.00")
        for idx in range(1, count + 1):
            pct = quantize_money(Decimal("100.00") - running) if idx == count else base_pct
            running += pct
            specs.append(
                InstallmentSpec(
                    label_en=f"Installment {idx} of {count}",
                    label_ar=f"القسط {idx} من {count}",
                    percentage=pct,
                    due_date=payload.first_due_date + timedelta(days=step_days * (idx - 1)),
                    late_fee_amount=payload.late_fee_amount,
                )
            )

    total_pct = sum((quantize_money(s.percentage) for s in specs), Decimal("0.00"))
    if total_pct != Decimal("100.00"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Installment percentages must sum to 100.00% (got {total_pct}%).",
        )

    await db.execute(
        text("DELETE FROM fee_installment_schedules WHERE fee_structure_id = :fs_id"),
        {"fs_id": fee_structure_id},
    )

    created = []
    for idx, item in enumerate(specs, start=1):
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO fee_installment_schedules (
                        fee_structure_id, installment_no, label_en, label_ar,
                        percentage, due_date, late_fee_amount
                    )
                    VALUES (
                        :fs_id, :no, :label_en, :label_ar, :percentage, :due_date, :late_fee
                    )
                    RETURNING id, installment_no, label_en, label_ar, percentage, due_date, late_fee_amount
                    """
                ),
                {
                    "fs_id": fee_structure_id,
                    "no": idx,
                    "label_en": item.label_en.strip(),
                    "label_ar": item.label_ar.strip(),
                    "percentage": quantize_money(item.percentage),
                    "due_date": item.due_date,
                    "late_fee": quantize_money(item.late_fee_amount),
                },
            )
        ).mappings().one()
        created.append(
            {
                "id": str(row["id"]),
                "installment_no": row["installment_no"],
                "label_en": row["label_en"],
                "label_ar": row["label_ar"],
                "percentage": float(row["percentage"]),
                "due_date": str(row["due_date"]),
                "late_fee_amount": float(row["late_fee_amount"]),
            }
        )

    await db.commit()
    return {"fee_structure_id": str(fee_structure_id), "installments": created}


# ------------------------------------------------------------------
# 2. Scholarships, Sibling Discounts & Ministry Grants
# ------------------------------------------------------------------
@finance_router.post("/scholarships", status_code=status.HTTP_201_CREATED)
async def create_scholarship_or_grant(
    payload: ScholarshipGrantCreate,
    _current_user: AuthenticatedUser = Depends(require_permission("finance.scholarships.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.discount_mode == "PERCENT" and payload.discount_value > Decimal("100.00"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Percentage discount cannot exceed 100.00%.",
        )

    gl_id = None
    if payload.funding_gl_account_code:
        gl_id = (
            await db.execute(
                text("SELECT id FROM gl_accounts WHERE code = :code AND is_active = TRUE"),
                {"code": payload.funding_gl_account_code},
            )
        ).scalar_one_or_none()

    row = (
        await db.execute(
            text(
                """
                INSERT INTO scholarships_and_grants (
                    code, name_en, name_ar, grant_type, discount_mode,
                    discount_value, funding_gl_account_id
                )
                VALUES (
                    :code, :name_en, :name_ar, :grant_type, :discount_mode,
                    :discount_value, :gl_id
                )
                RETURNING id, code, name_en, name_ar, grant_type, discount_mode, discount_value, is_active
                """
            ),
            {
                "code": payload.code.strip().upper(),
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "grant_type": payload.grant_type,
                "discount_mode": payload.discount_mode,
                "discount_value": quantize_money(payload.discount_value),
                "gl_id": gl_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": str(row["id"]),
        "code": row["code"],
        "name_en": row["name_en"],
        "name_ar": row["name_ar"],
        "grant_type": row["grant_type"],
        "discount_mode": row["discount_mode"],
        "discount_value": float(row["discount_value"]),
        "is_active": row["is_active"],
    }


@finance_router.get("/scholarships")
async def list_scholarships(
    _current_user: AuthenticatedUser = Depends(require_permission("finance.scholarships.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id, code, name_en, name_ar, grant_type, discount_mode, discount_value, is_active
                FROM scholarships_and_grants
                ORDER BY code ASC
                """
            )
        )
    ).mappings().all()
    return [
        {
            "id": str(r["id"]),
            "code": r["code"],
            "name_en": r["name_en"],
            "name_ar": r["name_ar"],
            "grant_type": r["grant_type"],
            "discount_mode": r["discount_mode"],
            "discount_value": float(r["discount_value"]),
            "is_active": r["is_active"],
        }
        for r in rows
    ]


# ------------------------------------------------------------------
# 3. Student Invoices (PARENT vs. MINISTRY_GRANT) + Batch Generation
# ------------------------------------------------------------------
@finance_router.post("/invoices", status_code=status.HTTP_201_CREATED)
async def create_student_invoice(
    payload: StudentInvoiceCreate,
    idempotency_header: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    validated_header_key = validate_uuidv4_idempotency_key(idempotency_header, required=False)
    idem_key = validated_header_key or ((payload.idempotency_key or "").strip() or None)

    if idem_key:
        existing = (
            await db.execute(
                text(
                    """
                    SELECT id, invoice_no, student_id, funding_source, gross_amount,
                           discount_amount, net_amount, paid_amount, due_date, status
                    FROM student_invoices
                    WHERE idempotency_key = :idem
                    """
                ),
                {"idem": idem_key},
            )
        ).mappings().first()
        if existing:
            return {
                "id": str(existing["id"]),
                "invoice_no": existing["invoice_no"],
                "student_id": str(existing["student_id"]),
                "funding_source": existing["funding_source"],
                "gross_amount": float(existing["gross_amount"]),
                "discount_amount": float(existing["discount_amount"]),
                "net_amount": float(existing["net_amount"]),
                "paid_amount": float(existing["paid_amount"]),
                "due_date": str(existing["due_date"]),
                "status": existing["status"],
                "idempotent_replay": True,
            }

    gross = quantize_money(payload.gross_amount)
    effective_funding = resolve_invoice_funding_source(
        tenant.institution_sector,
        payload.funding_source,
        gross_amount=gross,
        fee_category="TUITION",
    )
    discount, applied_grant_id = await _calculate_discount_for_student(
        db,
        student_id=payload.student_id,
        gross_amount=gross,
        scholarship_grant_id=payload.scholarship_grant_id,
        auto_apply_sibling_discount=payload.auto_apply_sibling_discount,
        institution_sector=tenant.institution_sector,
    )
    net = max(Decimal("0.00"), quantize_money(gross - discount))
    if payload.initial_status == "DRAFT":
        initial_status = "DRAFT"
    else:
        initial_status = "PAID" if net == Decimal("0.00") else "ISSUED"
    invoice_no = f"INV-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    inv_currency = payload.currency_code.upper()
    base_currency = (tenant.currency_code or "YER").upper()
    inv_fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(
            db, base_currency=base_currency, quote_currency=inv_currency
        )
    )
    inv_base_amount = compute_base_currency_amount(
        net,
        currency_code=inv_currency,
        fx_rate_used=inv_fx_rate,
        base_currency=base_currency,
    )

    inv = (
        await db.execute(
            text(
                """
                INSERT INTO student_invoices (
                    invoice_no, student_id, campus_id, academic_year_id,
                    funding_source, scholarship_grant_id, gross_amount,
                    discount_amount, net_amount, paid_amount, due_date,
                    currency_code, fx_rate_used, base_currency_amount,
                    status, idempotency_key
                )
                VALUES (
                    :invoice_no, :student_id, :campus_id, :academic_year_id,
                    :funding_source, :grant_id, :gross,
                    :discount, :net, 0.00, :due_date,
                    :currency_code, :fx_rate_used, :base_currency_amount,
                    :status, :idem_key
                )
                RETURNING id, invoice_no, student_id, funding_source, gross_amount,
                          discount_amount, net_amount, paid_amount, due_date,
                          currency_code, fx_rate_used, base_currency_amount, status
                """
            ),
            {
                "invoice_no": invoice_no,
                "student_id": payload.student_id,
                "campus_id": payload.campus_id,
                "academic_year_id": payload.academic_year_id,
                "funding_source": effective_funding,
                "grant_id": applied_grant_id,
                "gross": gross,
                "discount": discount,
                "net": net,
                "due_date": payload.due_date,
                "currency_code": inv_currency,
                "fx_rate_used": inv_fx_rate,
                "base_currency_amount": inv_base_amount,
                "status": initial_status,
                "idem_key": idem_key,
            },
        )
    ).mappings().one()

    gl_result = None
    if initial_status != "DRAFT":
        gl_result = await post_invoice_journal(
            db,
            campus_id=payload.campus_id,
            invoice_id=inv["id"],
            invoice_no=inv["invoice_no"],
            entry_date=date.today(),
            funding_source=effective_funding,
            gross_amount=gross,
            discount_amount=discount,
            net_amount=net,
            created_by=current_user.user_id,
            currency_code=inv_currency,
            fx_rate_used=inv_fx_rate,
            base_currency=base_currency,
            idempotency_key=f"inv:{inv['id']}",
        )
    await db.commit()
    return {
        "id": str(inv["id"]),
        "invoice_no": inv["invoice_no"],
        "student_id": str(inv["student_id"]),
        "funding_source": inv["funding_source"],
        "gross_amount": float(inv["gross_amount"]),
        "discount_amount": float(inv["discount_amount"]),
        "net_amount": float(inv["net_amount"]),
        "paid_amount": float(inv["paid_amount"]),
        "currency_code": inv["currency_code"],
        "fx_rate_used": float(inv["fx_rate_used"]),
        "base_currency_amount": float(inv["base_currency_amount"]),
        "due_date": str(inv["due_date"]),
        "status": inv["status"],
        "journal_entry": gl_result,
        "idempotent_replay": False,
    }


@finance_router.post("/invoices/generate-batch", status_code=status.HTTP_201_CREATED)
async def generate_batch_installment_invoices(
    payload: BatchInvoiceGenerateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Generates installment invoices for all enrolled students matching the fee structure."""
    assert_campus_access(current_user, payload.campus_id)

    fs = (
        await db.execute(
            text(
                """
                SELECT fs.id, fs.amount, fs.program_grade_id, ga.code AS revenue_account_code
                FROM fee_structures fs
                LEFT JOIN gl_accounts ga ON ga.id = fs.revenue_account_id
                WHERE fs.id = :fs_id AND fs.campus_id = :campus_id
                """
            ),
            {"fs_id": payload.fee_structure_id, "campus_id": payload.campus_id},
        )
    ).mappings().first()
    if not fs:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fee structure not found.")

    installments = (
        await db.execute(
            text(
                """
                SELECT installment_no, percentage, due_date
                FROM fee_installment_schedules
                WHERE fee_structure_id = :fs_id
                ORDER BY installment_no ASC
                """
            ),
            {"fs_id": payload.fee_structure_id},
        )
    ).mappings().all()

    if not installments:
        installments = [{"installment_no": 1, "percentage": Decimal("100.00"), "due_date": date.today() + timedelta(days=30)}]

    target_program = payload.program_grade_id or fs["program_grade_id"]
    student_sql = """
        SELECT DISTINCT se.student_id
        FROM student_enrollments se
        JOIN students s ON s.id = se.student_id
        WHERE se.campus_id = :campus_id
          AND se.academic_year_id = :academic_year_id
          AND se.enrollment_status = 'ENROLLED'
          AND s.status = 'ACTIVE'
    """
    params: dict[str, Any] = {
        "campus_id": payload.campus_id,
        "academic_year_id": payload.academic_year_id,
    }
    if target_program is not None:
        student_sql += " AND se.program_grade_id = :program_grade_id"
        params["program_grade_id"] = target_program

    student_rows = (await db.execute(text(student_sql), params)).mappings().all()
    effective_funding = payload.funding_source or (
        "MINISTRY_GRANT" if tenant.institution_sector == "PUBLIC" else "PARENT"
    )

    created_count = 0
    skipped_count = 0
    batch_currency = payload.currency_code.upper()
    base_currency = (tenant.currency_code or "YER").upper()
    batch_fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(
            db, base_currency=base_currency, quote_currency=batch_currency
        )
    )
    for sr in student_rows:
        sid = sr["student_id"]
        for inst in installments:
            idem_key = f"batch:{payload.fee_structure_id}:{sid}:inst{inst['installment_no']}"[:64]
            exists = (
                await db.execute(
                    text("SELECT id FROM student_invoices WHERE idempotency_key = :k"),
                    {"k": idem_key},
                )
            ).scalar_one_or_none()
            if exists:
                skipped_count += 1
                continue

            gross = quantize_money(Decimal(str(fs["amount"])) * Decimal(str(inst["percentage"])) / Decimal("100.00"))
            discount, grant_id = await _calculate_discount_for_student(
                db,
                student_id=sid,
                gross_amount=gross,
                scholarship_grant_id=None,
                auto_apply_sibling_discount=payload.auto_apply_sibling_discount,
                institution_sector=tenant.institution_sector,
            )
            net = max(Decimal("0.00"), quantize_money(gross - discount))
            base_amt = compute_base_currency_amount(
                net,
                currency_code=batch_currency,
                fx_rate_used=batch_fx_rate,
                base_currency=base_currency,
            )
            inv_no = f"INV-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
            inv_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO student_invoices (
                            invoice_no, student_id, campus_id, academic_year_id,
                            funding_source, scholarship_grant_id, gross_amount,
                            discount_amount, net_amount, paid_amount, due_date,
                            currency_code, fx_rate_used, base_currency_amount,
                            status, idempotency_key
                        )
                        VALUES (
                            :inv_no, :sid, :campus_id, :ay_id,
                            :funding_source, :grant_id, :gross,
                            :discount, :net, 0.00, :due_date,
                            :currency_code, :fx_rate_used, :base_currency_amount,
                            :status, :idem_key
                        )
                        RETURNING id
                        """
                    ),
                    {
                        "inv_no": inv_no,
                        "sid": sid,
                        "campus_id": payload.campus_id,
                        "ay_id": payload.academic_year_id,
                        "funding_source": effective_funding,
                        "grant_id": grant_id,
                        "gross": gross,
                        "discount": discount,
                        "net": net,
                        "due_date": inst["due_date"],
                        "currency_code": batch_currency,
                        "fx_rate_used": batch_fx_rate,
                        "base_currency_amount": base_amt,
                        "status": "PAID" if net == Decimal("0.00") else "ISSUED",
                        "idem_key": idem_key,
                    },
                )
            ).scalar_one()

            await post_invoice_journal(
                db,
                campus_id=payload.campus_id,
                invoice_id=inv_id,
                invoice_no=inv_no,
                entry_date=date.today(),
                funding_source=effective_funding,
                gross_amount=gross,
                discount_amount=discount,
                net_amount=net,
                revenue_account_code=fs["revenue_account_code"],
                created_by=current_user.user_id,
                currency_code=batch_currency,
                fx_rate_used=batch_fx_rate,
                base_currency=base_currency,
                idempotency_key=f"inv:{inv_id}",
            )
            created_count += 1

    await db.commit()
    return {
        "created_invoices": created_count,
        "skipped_existing": skipped_count,
        "funding_source": effective_funding,
        "institution_sector": tenant.institution_sector,
    }


@finance_router.get("/invoices")
async def list_student_invoices(
    campus_id: UUID | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    funding_source: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conditions = ["1=1"]
    params: dict[str, Any] = {}
    if campus_id is not None:
        conditions.append("si.campus_id = :campus_id")
        params["campus_id"] = campus_id
    elif current_user.campus_ids and "*" not in current_user.permissions:
        conditions.append("si.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]
    if student_id is not None:
        conditions.append("si.student_id = :student_id")
        params["student_id"] = student_id
    if status_filter:
        conditions.append("si.status = :status_filter")
        params["status_filter"] = status_filter
    if funding_source:
        conditions.append("si.funding_source = :funding_source")
        params["funding_source"] = funding_source

    rows = (
        await db.execute(
            text(
                f"""
                SELECT si.id, si.invoice_no, si.student_id, s.admission_no,
                       s.full_name_en, s.full_name_ar, si.campus_id, si.funding_source,
                       si.gross_amount, si.discount_amount, si.net_amount, si.paid_amount,
                       si.due_date, si.status
                FROM student_invoices si
                JOIN students s ON s.id = si.student_id
                WHERE {' AND '.join(conditions)}
                ORDER BY si.due_date ASC, si.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            "id": str(r["id"]),
            "invoice_no": r["invoice_no"],
            "student_id": str(r["student_id"]),
            "admission_no": r["admission_no"],
            "student_name_en": r["full_name_en"],
            "student_name_ar": r["full_name_ar"],
            "campus_id": str(r["campus_id"]),
            "funding_source": r["funding_source"],
            "gross_amount": float(r["gross_amount"]),
            "discount_amount": float(r["discount_amount"]),
            "net_amount": float(r["net_amount"]),
            "paid_amount": float(r["paid_amount"]),
            "remaining_balance": float(quantize_money(r["net_amount"]) - quantize_money(r["paid_amount"])),
            "due_date": str(r["due_date"]),
            "status": r["status"],
        }
        for r in rows
    ]


@finance_router.post("/invoices/{invoice_id}/issue")
async def issue_draft_student_invoice(
    invoice_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Transitions a DRAFT student invoice to ISSUED and posts its double-entry GL recognition."""
    inv = (
        await db.execute(
            text(
                """
                SELECT id, invoice_no, campus_id, funding_source, gross_amount,
                       discount_amount, net_amount, status,
                       COALESCE(currency_code, 'YER') AS currency_code,
                       COALESCE(fx_rate_used, 1.000000) AS fx_rate_used
                FROM student_invoices
                WHERE id = :iid
                FOR UPDATE
                """
            ),
            {"iid": invoice_id},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student invoice not found.")
    assert_campus_access(current_user, inv["campus_id"])

    next_status = validate_invoice_transition(inv["status"], "ISSUED")
    await db.execute(
        text("UPDATE student_invoices SET status = :st, updated_at = NOW() WHERE id = :iid"),
        {"st": next_status, "iid": invoice_id},
    )
    gl_result = await post_invoice_journal(
        db,
        campus_id=inv["campus_id"],
        invoice_id=inv["id"],
        invoice_no=inv["invoice_no"],
        entry_date=date.today(),
        funding_source=inv["funding_source"],
        gross_amount=quantize_money(inv["gross_amount"]),
        discount_amount=quantize_money(inv["discount_amount"]),
        net_amount=quantize_money(inv["net_amount"]),
        created_by=current_user.user_id,
        currency_code=str(inv["currency_code"]),
        fx_rate_used=quantize_fx(inv["fx_rate_used"]),
        base_currency=(tenant.currency_code or "YER").upper(),
        idempotency_key=f"inv:{inv['id']}",
    )
    await db.commit()
    return {
        "id": str(inv["id"]),
        "invoice_no": inv["invoice_no"],
        "status": next_status,
        "journal_entry": gl_result,
    }


@finance_router.post("/approvals", status_code=status.HTTP_201_CREATED)
async def create_approval_request(
    payload: ApprovalRequestCreate,
    current_user: AuthenticatedUser = Depends(require_permission("finance.approvals.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Creates a Maker-Checker approval request (PENDING) for sensitive actions such as invoice voiding."""
    assert_campus_access(current_user, payload.campus_id)
    row = (
        await db.execute(
            text(
                """
                INSERT INTO approval_requests (
                    campus_id, request_type, target_table, target_id,
                    payload_json, reason, status, requested_by
                )
                VALUES (
                    :campus_id, :req_type, :target_table, :target_id,
                    CAST(:payload AS jsonb), :reason, 'PENDING', :req_by
                )
                RETURNING id::text AS id, campus_id::text AS campus_id, request_type,
                          target_table, target_id::text AS target_id, status,
                          requested_by::text AS requested_by, created_at
                """
            ),
            {
                "campus_id": payload.campus_id,
                "req_type": payload.request_type,
                "target_table": payload.target_table,
                "target_id": payload.target_id,
                "payload": json.dumps(payload.payload_json),
                "reason": payload.reason.strip(),
                "req_by": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@finance_router.patch("/approvals/{approval_id}/decide")
async def decide_approval_request(
    approval_id: UUID,
    payload: ApprovalDecisionRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.approvals.approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Approves or rejects a Maker-Checker approval request while strictly blocking self-approval."""
    req_row = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, request_type, target_table, target_id, status, requested_by
                FROM approval_requests
                WHERE id = :aid
                FOR UPDATE
                """
            ),
            {"aid": approval_id},
        )
    ).mappings().first()
    if not req_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
    if req_row["campus_id"] is not None:
        assert_campus_access(current_user, req_row["campus_id"])

    next_status = validate_approval_transition(
        req_row["status"],
        payload.decision,
        requested_by=req_row["requested_by"],
        reviewed_by=current_user.user_id,
    )
    updated = (
        await db.execute(
            text(
                """
                UPDATE approval_requests
                SET status = :st,
                    reviewed_by = :reviewer,
                    reviewed_at = NOW(),
                    reason = CASE
                        WHEN :notes IS NOT NULL AND :notes <> '' THEN COALESCE(reason, '') || ' | Review: ' || :notes
                        ELSE reason
                    END
                WHERE id = :aid
                RETURNING id::text AS id, request_type, target_table, target_id::text AS target_id,
                          status, requested_by::text AS requested_by, reviewed_by::text AS reviewed_by, reviewed_at
                """
            ),
            {
                "st": next_status,
                "reviewer": current_user.user_id,
                "notes": (payload.review_notes or "").strip() or None,
                "aid": approval_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(updated)


@finance_router.post("/invoices/{invoice_id}/void")
async def void_student_invoice(
    invoice_id: UUID,
    payload: InvoiceVoidRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Voids a student invoice (requires an APPROVED Maker-Checker approval_requests row unless DRAFT)."""
    inv = (
        await db.execute(
            text(
                """
                SELECT id, invoice_no, campus_id, status, paid_amount
                FROM student_invoices
                WHERE id = :iid
                FOR UPDATE
                """
            ),
            {"iid": invoice_id},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student invoice not found.")
    assert_campus_access(current_user, inv["campus_id"])
    if quantize_money(inv["paid_amount"]) > Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "[INVOICE_HAS_PAYMENTS] Cannot void an invoice that already has verified payments "
                f"(paid_amount={quantize_money(inv['paid_amount'])}). Reverse or refund the receipts first."
            ),
        )

    has_approved = False
    if payload.approval_request_id is not None:
        appr = (
            await db.execute(
                text(
                    """
                    SELECT id, status, target_table, target_id, requested_by, reviewed_by
                    FROM approval_requests
                    WHERE id = :aid
                    LIMIT 1
                    """
                ),
                {"aid": payload.approval_request_id},
            )
        ).mappings().first()
        if (
            appr
            and str(appr["status"]).upper() == "APPROVED"
            and appr["target_table"] == "student_invoices"
            and str(appr["target_id"]) == str(invoice_id)
            and appr["reviewed_by"] is not None
            and str(appr["requested_by"]) != str(appr["reviewed_by"])
        ):
            has_approved = True

        if not has_approved:
            inst_appr = (
                await db.execute(
                    text(
                        """
                        SELECT id, status, entity_type, entity_id, maker_user_id, executed_at
                        FROM approval_instances
                        WHERE id = :aid
                        LIMIT 1
                        """
                    ),
                    {"aid": payload.approval_request_id},
                )
            ).mappings().first()
            if (
                inst_appr
                and str(inst_appr["status"]).upper() == "APPROVED"
                and str(inst_appr["entity_type"]).upper() == "RECEIPT_VOID"
                and str(inst_appr["entity_id"]) == str(invoice_id)
                and inst_appr["executed_at"] is not None
                and str(inst_appr["maker_user_id"]) != str(current_user.user_id)
            ):
                has_approved = True

    next_status = validate_invoice_transition(
        inv["status"],
        "VOIDED",
        has_approved_void_request=has_approved,
    )

    reversal_info = None
    orig_je = (
        await db.execute(
            text(
                """
                SELECT id FROM journal_entries
                WHERE reference_id = :iid
                  AND reference_type IN ('INVOICE', 'GRANT')
                  AND status = 'POSTED'
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"iid": invoice_id},
        )
    ).scalar_one_or_none()
    if orig_je is not None:
        reversal_info = await reverse_journal_entry(
            db,
            journal_entry_id=orig_je,
            reversal_date=date.today(),
            reason=f"Void invoice {inv['invoice_no']}: {payload.reason}",
            reversed_by=current_user.user_id,
            base_currency=(tenant.currency_code or "YER").upper(),
        )

    await db.execute(
        text(
            """
            UPDATE student_invoices
            SET status = :st,
                void_approval_request_id = :aid,
                updated_at = NOW()
            WHERE id = :iid
            """
        ),
        {"st": next_status, "aid": payload.approval_request_id, "iid": invoice_id},
    )
    await db.commit()
    return {
        "id": str(inv["id"]),
        "invoice_no": inv["invoice_no"],
        "status": next_status,
        "approval_request_id": str(payload.approval_request_id) if payload.approval_request_id else None,
        "reversal": reversal_info,
    }


# ------------------------------------------------------------------
# 4. Idempotent Receipt Collection, Bank Proof Upload & Verification Queue
# ------------------------------------------------------------------
@finance_router.post("/receipts", status_code=status.HTTP_201_CREATED)
async def collect_payment_receipt(
    payload: PaymentReceiptCreate,
    idempotency_header: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.receipts.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Idempotently records Cash, Cheque, Online, Mobile Wallet, or Bank Transfer receipt."""
    validated_header_key = validate_uuidv4_idempotency_key(idempotency_header, required=False)
    idem_key = validated_header_key or ((payload.idempotency_key or "").strip() or None)
    if idem_key:
        existing = (
            await db.execute(
                text(
                    """
                    SELECT id, receipt_no, invoice_id, student_id, amount,
                           payment_method, verification_status, paid_at
                    FROM payment_receipts
                    WHERE idempotency_key = :idem
                    """
                ),
                {"idem": idem_key},
            )
        ).mappings().first()
        if existing:
            return {
                "id": str(existing["id"]),
                "receipt_no": existing["receipt_no"],
                "invoice_id": str(existing["invoice_id"]),
                "student_id": str(existing["student_id"]),
                "amount": float(existing["amount"]),
                "payment_method": existing["payment_method"],
                "verification_status": existing["verification_status"],
                "paid_at": existing["paid_at"].isoformat(),
                "idempotent_replay": True,
            }

    inv = (
        await db.execute(
            text(
                """
                SELECT id, student_id, campus_id, funding_source, net_amount, paid_amount, status,
                       COALESCE(currency_code, :default_cur) AS currency_code,
                       COALESCE(fx_rate_used, 1.000000) AS fx_rate_used
                FROM student_invoices
                WHERE id = :invoice_id
                FOR UPDATE
                """
            ),
            {"invoice_id": payload.invoice_id, "default_cur": tenant.currency_code or "YER"},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student invoice not found.")
    assert_campus_access(current_user, inv["campus_id"])
    # Enforce explicit Student Invoice state machine: only ISSUED / PARTIALLY_PAID invoices accept payment
    validate_invoice_transition(inv["status"], "PARTIALLY_PAID")

    rcp_currency = payload.currency_code.upper()
    inv_currency = str(inv["currency_code"]).upper()
    base_currency = (tenant.currency_code or "YER").upper()
    rcp_fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(
            db, base_currency=base_currency, quote_currency=rcp_currency
        )
    )
    pay_amt = quantize_money(payload.amount)
    rcp_base_amount = compute_base_currency_amount(
        pay_amt,
        currency_code=rcp_currency,
        fx_rate_used=rcp_fx_rate,
        base_currency=base_currency,
    )

    if rcp_currency == inv_currency:
        applied_invoice_amt = pay_amt
    elif inv_currency == base_currency:
        applied_invoice_amt = rcp_base_amount
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Receipt currency ({rcp_currency}) does not match invoice currency ({inv_currency}). "
                "Settle in the invoice currency or against a base-currency invoice."
            ),
        )

    net_amt = quantize_money(inv["net_amount"])
    paid_amt = quantize_money(inv["paid_amount"])
    remaining = net_amt - paid_amt
    if applied_invoice_amt > remaining:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Payment amount ({applied_invoice_amt} {inv_currency}) exceeds remaining invoice balance ({remaining} {inv_currency}).",
        )

    # BANK_TRANSFER enters Accountant verification queue until deposit slip is approved
    is_pending = payload.payment_method == "BANK_TRANSFER"
    verification_status = "PENDING_VERIFICATION" if is_pending else "VERIFIED"
    node_prefix = re.sub(r"[^A-Za-z0-9]", "", payload.origin_node_id.upper())[:8] or "CLOUD"
    receipt_no = f"{node_prefix}-RCP-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"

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
                    :receipt_no, :invoice_id, :student_id, :amount, :payment_method,
                    :external_reference, :proof_url, :verification_status,
                    :currency_code, :fx_rate_used, :base_currency_amount,
                    :received_by, :verified_by, :idem_key, :origin_node_id
                )
                RETURNING id, receipt_no, invoice_id, student_id, amount,
                          currency_code, fx_rate_used, base_currency_amount,
                          payment_method, verification_status, paid_at
                """
            ),
            {
                "receipt_no": receipt_no,
                "invoice_id": inv["id"],
                "student_id": inv["student_id"],
                "amount": pay_amt,
                "payment_method": payload.payment_method,
                "external_reference": payload.external_reference,
                "proof_url": payload.proof_attachment_url,
                "verification_status": verification_status,
                "currency_code": rcp_currency,
                "fx_rate_used": rcp_fx_rate,
                "base_currency_amount": rcp_base_amount,
                "received_by": current_user.user_id,
                "verified_by": None if is_pending else current_user.user_id,
                "idem_key": idem_key,
                "origin_node_id": payload.origin_node_id,
            },
        )
    ).mappings().one()

    gl_result = None
    new_balance = remaining
    if not is_pending:
        new_paid = paid_amt + applied_invoice_amt
        target_status = "PAID" if new_paid >= net_amt else "PARTIALLY_PAID"
        new_status = validate_invoice_transition(inv["status"], target_status)
        new_balance = net_amt - new_paid
        await db.execute(
            text(
                """
                UPDATE student_invoices
                SET paid_amount = :new_paid, status = :new_status, updated_at = NOW()
                WHERE id = :invoice_id
                """
            ),
            {"new_paid": new_paid, "new_status": new_status, "invoice_id": inv["id"]},
        )
        gl_result = await post_receipt_journal(
            db,
            campus_id=inv["campus_id"],
            receipt_id=rec["id"],
            receipt_no=rec["receipt_no"],
            entry_date=date.today(),
            amount=pay_amt,
            payment_method=payload.payment_method,
            funding_source=inv["funding_source"],
            created_by=current_user.user_id,
            currency_code=rcp_currency,
            fx_rate_used=rcp_fx_rate,
            base_currency=base_currency,
            invoice_fx_rate=quantize_fx(inv["fx_rate_used"]) if rcp_currency == inv_currency else None,
            idempotency_key=f"rcp:{rec['id']}",
        )
        await _enqueue_fee_receipt_notification(
            db,
            student_id=inv["student_id"],
            receipt_no=rec["receipt_no"],
            amount=pay_amt,
            balance=new_balance,
            currency_code=rcp_currency,
            locale=payload.notify_locale,
        )

    await db.commit()
    return {
        "id": str(rec["id"]),
        "receipt_no": rec["receipt_no"],
        "invoice_id": str(rec["invoice_id"]),
        "student_id": str(rec["student_id"]),
        "amount": float(rec["amount"]),
        "currency_code": rec["currency_code"],
        "fx_rate_used": float(rec["fx_rate_used"]),
        "base_currency_amount": float(rec["base_currency_amount"]),
        "payment_method": rec["payment_method"],
        "verification_status": rec["verification_status"],
        "remaining_balance": float(new_balance),
        "journal_entry": gl_result,
        "idempotent_replay": False,
    }


@finance_router.post("/receipts/{receipt_id}/proof")
async def upload_bank_transfer_proof(
    receipt_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("portal.receipts.upload")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Securely stores bank deposit slip / transfer receipt photo for accountant verification."""
    rec = (
        await db.execute(
            text(
                """
                SELECT pr.id, pr.student_id, pr.verification_status, si.campus_id
                FROM payment_receipts pr
                JOIN student_invoices si ON si.id = pr.invoice_id
                WHERE pr.id = :rid
                """
            ),
            {"rid": receipt_id},
        )
    ).mappings().first()
    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Receipt not found.")

    # Parents may only upload proof for their own linked children
    if not has_permission(current_user.permissions, "finance.receipts.write"):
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
                {"sid": rec["student_id"], "uid": current_user.user_id},
            )
        ).scalar_one_or_none()
        if not linked:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not authorized to upload payment proof for this student.",
            )
    else:
        assert_campus_access(current_user, rec["campus_id"])

    original_name = Path(file.filename or "receipt.png").name
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_PROOF_EXTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported proof file type '{ext}'. Allowed: {sorted(ALLOWED_PROOF_EXTS)}.",
        )

    data = await file.read()
    if not data or len(data) > MAX_PROOF_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Proof attachment must be non-empty and under 10 MB.",
        )

    tenant_slug = re.sub(r"[^a-z0-9_-]", "", tenant.slug.lower()) or "tenant"
    dest_dir = (MEDIA_ROOT / tenant_slug / "receipts").resolve()
    if not dest_dir.is_relative_to(MEDIA_ROOT):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path.")
    dest_dir.mkdir(parents=True, exist_ok=True)

    safe_name = f"{uuid4().hex}{ext}"
    dest_path = (dest_dir / safe_name).resolve()
    if not dest_path.is_relative_to(dest_dir):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid target path.")

    dest_path.write_bytes(data)
    checksum = hashlib.sha256(data).hexdigest()
    public_url = f"/media/{tenant_slug}/receipts/{safe_name}"

    await db.execute(
        text(
            """
            INSERT INTO media_assets (
                folder, original_filename, public_url, mime_type,
                size_bytes, checksum_sha256, uploaded_by
            )
            VALUES (
                'receipts', :orig_name, :public_url, :mime_type,
                :size_bytes, :checksum, :uploaded_by
            )
            """
        ),
        {
            "orig_name": original_name[:255],
            "public_url": public_url,
            "mime_type": (file.content_type or "application/octet-stream")[:100],
            "size_bytes": len(data),
            "checksum": checksum,
            "uploaded_by": current_user.user_id,
        },
    )
    await db.execute(
        text("UPDATE payment_receipts SET proof_attachment_url = :url WHERE id = :rid"),
        {"url": public_url, "rid": receipt_id},
    )
    await db.commit()
    return {
        "receipt_id": str(receipt_id),
        "proof_attachment_url": public_url,
        "checksum_sha256": checksum,
    }


@finance_router.get("/receipts/pending-verification")
async def list_pending_bank_transfer_receipts(
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.receipts.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    """Accountant verification queue for uploaded bank transfer deposit slips."""
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conditions = ["pr.verification_status = 'PENDING_VERIFICATION'"]
    params: dict[str, Any] = {}
    if campus_id is not None:
        conditions.append("si.campus_id = :campus_id")
        params["campus_id"] = campus_id
    elif current_user.campus_ids and "*" not in current_user.permissions:
        conditions.append("si.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]

    rows = (
        await db.execute(
            text(
                f"""
                SELECT pr.id, pr.receipt_no, pr.invoice_id, si.invoice_no, pr.student_id,
                       s.full_name_en, s.full_name_ar, pr.amount, pr.payment_method,
                       pr.external_reference, pr.proof_attachment_url, pr.paid_at
                FROM payment_receipts pr
                JOIN student_invoices si ON si.id = pr.invoice_id
                JOIN students s ON s.id = pr.student_id
                WHERE {' AND '.join(conditions)}
                ORDER BY pr.paid_at ASC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            "id": str(r["id"]),
            "receipt_no": r["receipt_no"],
            "invoice_id": str(r["invoice_id"]),
            "invoice_no": r["invoice_no"],
            "student_id": str(r["student_id"]),
            "student_name_en": r["full_name_en"],
            "student_name_ar": r["full_name_ar"],
            "amount": float(r["amount"]),
            "payment_method": r["payment_method"],
            "external_reference": r["external_reference"],
            "proof_attachment_url": r["proof_attachment_url"],
            "paid_at": r["paid_at"].isoformat(),
        }
        for r in rows
    ]


@finance_router.patch("/receipts/{receipt_id}/verify")
async def verify_bank_transfer_receipt(
    receipt_id: UUID,
    payload: ReceiptVerificationDecision,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.receipts.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Approves or rejects a pending bank transfer receipt and posts to GL upon approval."""
    rec = (
        await db.execute(
            text(
                """
                SELECT pr.id, pr.receipt_no, pr.invoice_id, pr.student_id, pr.amount,
                       pr.payment_method, pr.verification_status, pr.received_by,
                       COALESCE(pr.currency_code, :default_cur) AS currency_code,
                       COALESCE(pr.fx_rate_used, 1.000000) AS fx_rate_used,
                       COALESCE(pr.base_currency_amount, pr.amount) AS base_currency_amount,
                       si.campus_id, si.funding_source, si.net_amount, si.paid_amount,
                       si.status AS invoice_status,
                       COALESCE(si.currency_code, :default_cur) AS invoice_currency,
                       COALESCE(si.fx_rate_used, 1.000000) AS invoice_fx_rate
                FROM payment_receipts pr
                JOIN student_invoices si ON si.id = pr.invoice_id
                WHERE pr.id = :rid
                FOR UPDATE OF pr, si
                """
            ),
            {"rid": receipt_id, "default_cur": tenant.currency_code or "YER"},
        )
    ).mappings().first()
    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Receipt not found.")
    assert_campus_access(current_user, rec["campus_id"])

    if rec["received_by"] is not None and str(rec["received_by"]) == str(current_user.user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Segregation of Duties violation: the user who submitted a bank transfer receipt cannot verify it.",
        )

    target_receipt_status = "REJECTED" if payload.decision == "REJECT" else "VERIFIED"
    validate_receipt_transition(rec["verification_status"], target_receipt_status)

    if payload.decision == "REJECT":
        await db.execute(
            text(
                """
                UPDATE payment_receipts
                SET verification_status = 'REJECTED', verified_by = :uid
                WHERE id = :rid
                """
            ),
            {"uid": current_user.user_id, "rid": receipt_id},
        )
        await db.commit()
        return {
            "id": str(receipt_id),
            "receipt_no": rec["receipt_no"],
            "verification_status": "REJECTED",
            "journal_entry": None,
        }

    net_amt = quantize_money(rec["net_amount"])
    paid_amt = quantize_money(rec["paid_amount"])
    pay_amt = quantize_money(rec["amount"])
    rcp_currency = str(rec["currency_code"]).upper()
    inv_currency = str(rec["invoice_currency"]).upper()
    base_currency = (tenant.currency_code or "YER").upper()
    fx_rate = quantize_fx(rec["fx_rate_used"])
    base_amt = quantize_money(rec["base_currency_amount"])

    applied_invoice_amt = pay_amt if rcp_currency == inv_currency else base_amt
    if paid_amt + applied_invoice_amt > net_amt:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approving this receipt would exceed the invoice net balance.",
        )

    new_paid = paid_amt + applied_invoice_amt
    target_invoice_status = "PAID" if new_paid >= net_amt else "PARTIALLY_PAID"
    new_status = validate_invoice_transition(rec["invoice_status"], target_invoice_status)
    new_balance = net_amt - new_paid

    await db.execute(
        text(
            """
            UPDATE payment_receipts
            SET verification_status = 'VERIFIED', verified_by = :uid
            WHERE id = :rid
            """
        ),
        {"uid": current_user.user_id, "rid": receipt_id},
    )
    await db.execute(
        text(
            """
            UPDATE student_invoices
            SET paid_amount = :new_paid, status = :new_status, updated_at = NOW()
            WHERE id = :invoice_id
            """
        ),
        {"new_paid": new_paid, "new_status": new_status, "invoice_id": rec["invoice_id"]},
    )

    gl_result = await post_receipt_journal(
        db,
        campus_id=rec["campus_id"],
        receipt_id=rec["id"],
        receipt_no=rec["receipt_no"],
        entry_date=date.today(),
        amount=pay_amt,
        payment_method=rec["payment_method"],
        funding_source=rec["funding_source"],
        created_by=current_user.user_id,
        currency_code=rcp_currency,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
        invoice_fx_rate=quantize_fx(rec["invoice_fx_rate"]) if rcp_currency == inv_currency else None,
        idempotency_key=f"rcp:{rec['id']}",
    )
    await _enqueue_fee_receipt_notification(
        db,
        student_id=rec["student_id"],
        receipt_no=rec["receipt_no"],
        amount=pay_amt,
        balance=new_balance,
        currency_code=rcp_currency,
        locale=payload.notify_locale,
    )
    await db.commit()

    return {
        "id": str(receipt_id),
        "receipt_no": rec["receipt_no"],
        "verification_status": "VERIFIED",
        "currency_code": rcp_currency,
        "fx_rate_used": float(fx_rate),
        "base_currency_amount": float(base_amt),
        "invoice_status": new_status,
        "remaining_balance": float(new_balance),
        "journal_entry": gl_result,
    }


@finance_router.post("/webhooks/{gateway}")
async def handle_payment_gateway_webhook(
    gateway: str,
    request: Request,
    payload: GatewayWebhookPayload,
    x_webhook_signature: str | None = Header(default=None, alias="X-Webhook-Signature"),
    x_webhook_timestamp: str | None = Header(default=None, alias="X-Webhook-Timestamp"),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Idempotent payment gateway callback secured with HMAC-SHA256 & timestamp replay protection."""
    secret = os.getenv("PAYMENT_WEBHOOK_SECRET", "").strip()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment gateway webhook secret is not configured on this server.",
        )

    raw_body = await request.body()
    is_valid, reason = verify_webhook_hmac_and_timestamp(
        secret=secret,
        raw_body=raw_body,
        signature_header=x_webhook_signature,
        timestamp_header=x_webhook_timestamp,
    )
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=reason,
        )

    if payload.status != "SUCCEEDED":
        return {"gateway": gateway, "acknowledged": True, "posted": False}

    idem_key = f"gw:{gateway.lower()}:{payload.transaction_id}"[:64]
    existing = (
        await db.execute(
            text("SELECT id, receipt_no FROM payment_receipts WHERE idempotency_key = :k"),
            {"k": idem_key},
        )
    ).mappings().first()
    if existing:
        return {
            "gateway": gateway,
            "receipt_id": str(existing["id"]),
            "receipt_no": existing["receipt_no"],
            "idempotent_replay": True,
        }

    inv = (
        await db.execute(
            text(
                """
                SELECT id, student_id, campus_id, funding_source, net_amount, paid_amount, status,
                       COALESCE(currency_code, :default_cur) AS currency_code,
                       COALESCE(fx_rate_used, 1.000000) AS fx_rate_used
                FROM student_invoices
                WHERE id = :inv_id
                FOR UPDATE
                """
            ),
            {"inv_id": payload.invoice_id, "default_cur": tenant.currency_code},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found.")

    net_amt = quantize_money(inv["net_amount"])
    paid_amt = quantize_money(inv["paid_amount"])
    pay_amt = quantize_money(payload.amount)
    inv_currency = str(inv["currency_code"] or tenant.currency_code).upper()
    tx_currency = (payload.currency_code or inv_currency).upper()
    base_currency = (tenant.currency_code or "YER").upper()
    fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(
            db, base_currency=base_currency, quote_currency=tx_currency, as_of_date=date.today()
        )
    )
    base_amt = compute_base_currency_amount(
        pay_amt,
        currency_code=tx_currency,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
    )

    inv_status = normalize_invoice_status(str(inv["status"]))
    if tx_currency == inv_currency:
        applied_amt = pay_amt
        invoice_fx = quantize_fx(inv["fx_rate_used"])
    elif inv_currency == base_currency:
        applied_amt = base_amt
        invoice_fx = None
    else:
        applied_amt = None
        invoice_fx = None

    suspense_reason: str | None = None
    if inv_status in {"VOIDED", "DRAFT", "PAID"}:
        suspense_reason = f"INVOICE_{inv_status}"
    elif applied_amt is None:
        suspense_reason = "CURRENCY_MISMATCH"
    elif paid_amt + applied_amt > net_amt:
        suspense_reason = "OVERPAYMENT"

    if suspense_reason is not None:
        unalloc_idem = f"unalloc:{idem_key}"
        existing_unalloc = (
            await db.execute(
                text("SELECT id::text AS id, journal_entry_id::text AS je_id FROM unallocated_receipts WHERE idempotency_key = :k"),
                {"k": unalloc_idem},
            )
        ).mappings().first()
        if existing_unalloc:
            return {
                "gateway": gateway,
                "status": "ROUTED_TO_SUSPENSE",
                "reason": suspense_reason,
                "unallocated_receipt_id": existing_unalloc["id"],
                "idempotent_replay": True,
            }
        gl_result = await post_journal_entry(
            db,
            campus_id=inv["campus_id"],
            entry_date=date.today(),
            reference_type="PAYMENT",
            reference_id=inv["id"],
            description=f"Unallocated webhook capture ({suspense_reason}) via {gateway} ({payload.transaction_id})",
            lines=[
                JournalLineInput(account_code=ACCOUNT_ONLINE_CLEARING, debit=pay_amt),
                JournalLineInput(account_code=ACCOUNT_UNALLOCATED_RECEIPTS, credit=pay_amt),
            ],
            created_by=None,
            entry_prefix="SUSP-JE",
            currency_code=tx_currency,
            fx_rate_used=fx_rate,
            base_currency=base_currency,
            idempotency_key=unalloc_idem,
        )
        unalloc_id = (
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
                        :src, :reason, :cid, :iid, :sid,
                        :amt, :cur, :fx, :base_amt,
                        :pmethod, :eref, :ikey,
                        CAST(:jeid AS uuid), 'OPEN'
                    )
                    RETURNING id::text
                    """
                ),
                {
                    "src": f"gateway:{gateway.lower()[:40]}",
                    "reason": suspense_reason,
                    "cid": inv["campus_id"],
                    "iid": inv["id"],
                    "sid": inv["student_id"],
                    "amt": pay_amt,
                    "cur": tx_currency,
                    "fx": fx_rate,
                    "base_amt": base_amt,
                    "pmethod": payload.payment_method,
                    "eref": payload.transaction_id,
                    "ikey": unalloc_idem,
                    "jeid": gl_result["journal_entry_id"],
                },
            )
        ).scalar_one()
        await db.commit()
        return {
            "gateway": gateway,
            "status": "ROUTED_TO_SUSPENSE",
            "reason": suspense_reason,
            "unallocated_receipt_id": unalloc_id,
            "currency_code": tx_currency,
            "fx_rate_used": float(fx_rate),
            "base_currency_amount": float(base_amt),
            "journal_entry": gl_result,
            "idempotent_replay": False,
        }

    receipt_no = f"GW-RCP-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    rec_id = (
        await db.execute(
            text(
                """
                INSERT INTO payment_receipts (
                    receipt_no, invoice_id, student_id, amount, payment_method,
                    external_reference, verification_status, idempotency_key, origin_node_id,
                    currency_code, fx_rate_used, base_currency_amount
                )
                VALUES (
                    :receipt_no, :invoice_id, :student_id, :amount, :payment_method,
                    :ext_ref, 'VERIFIED', :idem_key, :origin,
                    :currency_code, :fx_rate_used, :base_currency_amount
                )
                RETURNING id
                """
            ),
            {
                "receipt_no": receipt_no,
                "invoice_id": inv["id"],
                "student_id": inv["student_id"],
                "amount": pay_amt,
                "payment_method": payload.payment_method,
                "ext_ref": payload.transaction_id,
                "idem_key": idem_key,
                "origin": f"gateway:{gateway.lower()[:24]}",
                "currency_code": tx_currency,
                "fx_rate_used": fx_rate,
                "base_currency_amount": base_amt,
            },
        )
    ).scalar_one()

    new_paid = paid_amt + applied_amt
    target_status = "PAID" if new_paid >= net_amt else "PARTIALLY_PAID"
    new_status = validate_invoice_transition(inv["status"], target_status)
    await db.execute(
        text(
            "UPDATE student_invoices SET paid_amount = :p, status = :s, updated_at = NOW() WHERE id = :id"
        ),
        {"p": new_paid, "s": new_status, "id": inv["id"]},
    )
    gl_result = await post_receipt_journal(
        db,
        campus_id=inv["campus_id"],
        receipt_id=rec_id,
        receipt_no=receipt_no,
        entry_date=date.today(),
        amount=pay_amt,
        payment_method=payload.payment_method,
        funding_source=inv["funding_source"],
        created_by=None,
        currency_code=tx_currency,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
        invoice_fx_rate=invoice_fx,
        idempotency_key=f"gw-je:{idem_key}",
    )
    await db.execute(
        text(
            """
            INSERT INTO outbox_sync_events (
                origin_node_id, entity_table, entity_id, operation, payload
            )
            VALUES (
                'CLOUD', 'payment_receipts', :entity_id, 'INSERT', CAST(:payload AS jsonb)
            )
            """
        ),
        {
            "entity_id": rec_id,
            "payload": json.dumps(
                {
                    "receipt_no": receipt_no,
                    "invoice_id": str(inv["id"]),
                    "student_id": str(inv["student_id"]),
                    "amount": float(pay_amt),
                    "currency_code": tx_currency,
                    "fx_rate_used": float(fx_rate),
                    "base_currency_amount": float(base_amt),
                    "payment_method": payload.payment_method,
                    "external_reference": payload.transaction_id,
                    "idempotency_key": idem_key,
                    "verification_status": "VERIFIED",
                }
            ),
        },
    )
    await _enqueue_fee_receipt_notification(
        db,
        student_id=inv["student_id"],
        receipt_no=receipt_no,
        amount=pay_amt,
        balance=net_amt - new_paid,
        currency_code=tx_currency,
        locale=tenant.default_locale,
    )
    await db.commit()
    return {
        "gateway": gateway,
        "receipt_id": str(rec_id),
        "receipt_no": receipt_no,
        "currency_code": tx_currency,
        "fx_rate_used": float(fx_rate),
        "base_currency_amount": float(base_amt),
        "journal_entry": gl_result,
        "idempotent_replay": False,
    }


# ------------------------------------------------------------------
# 5. Bilingual WeasyPrint PDF Fee Receipt
# ------------------------------------------------------------------
@finance_router.get("/receipts/{receipt_id}/pdf")
async def export_bilingual_fee_receipt_pdf(
    receipt_id: UUID,
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.receipts.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Renders a white-labeled bilingual Arabic RTL / English LTR PDF fee receipt via WeasyPrint."""
    row = (
        await db.execute(
            text(
                """
                SELECT pr.id, pr.receipt_no, pr.amount, pr.payment_method, pr.external_reference,
                       pr.verification_status, pr.paid_at,
                       COALESCE(pr.currency_code, :default_cur) AS currency_code,
                       COALESCE(pr.fx_rate_used, 1.000000) AS fx_rate_used,
                       COALESCE(pr.base_currency_amount, pr.amount) AS base_currency_amount,
                       si.invoice_no, si.funding_source, si.net_amount, si.paid_amount, si.campus_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       c.name_en AS campus_name_en, c.name_ar AS campus_name_ar
                FROM payment_receipts pr
                JOIN student_invoices si ON si.id = pr.invoice_id
                JOIN students s ON s.id = pr.student_id
                JOIN campuses c ON c.id = si.campus_id
                WHERE pr.id = :rid
                """
            ),
            {"rid": receipt_id, "default_cur": tenant.currency_code or "YER"},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Receipt not found.")
    assert_campus_access(current_user, row["campus_id"])

    brand_row = (
        await db.execute(
            text(
                """
                SELECT brand_name_en, brand_name_ar, logo_light_url, primary_color,
                       secondary_color, accent_color, report_header_en, report_header_ar,
                       report_footer_en, report_footer_ar, official_stamp_url, principal_signature_url
                FROM school_branding_settings
                WHERE campus_id = :campus_id OR campus_id IS NULL
                ORDER BY CASE WHEN campus_id IS NOT NULL THEN 0 ELSE 1 END
                LIMIT 1
                """
            ),
            {"campus_id": row["campus_id"]},
        )
    ).mappings().first()

    brand_cfg = tenant.branding_config or {}
    branding = {
        "brand_name": (
            (brand_row["brand_name_ar"] if lang == "ar" else brand_row["brand_name_en"])
            if brand_row
            else tenant.slug
        ),
        "primary_color": _sanitize_hex_color(
            (brand_row["primary_color"] if brand_row else brand_cfg.get("primary_color")),
            "#1E3A8A",
        ),
        "secondary_color": _sanitize_hex_color(
            (brand_row["secondary_color"] if brand_row else brand_cfg.get("secondary_color")),
            "#0D9488",
        ),
        "accent_color": _sanitize_hex_color(
            (brand_row["accent_color"] if brand_row else brand_cfg.get("accent_color")),
            "#F59E0B",
        ),
        "logo_light_url": _resolve_branding_asset_for_pdf(
            brand_row["logo_light_url"] if brand_row else brand_cfg.get("logo_light_url")
        ),
        "official_stamp_url": _resolve_branding_asset_for_pdf(
            brand_row["official_stamp_url"] if brand_row else None
        ),
        "principal_signature_url": _resolve_branding_asset_for_pdf(
            brand_row["principal_signature_url"] if brand_row else None
        ),
        "report_header": (
            (brand_row["report_header_ar"] if lang == "ar" else brand_row["report_header_en"])
            if brand_row
            else None
        ),
        "report_footer": (
            (brand_row["report_footer_ar"] if lang == "ar" else brand_row["report_footer_en"])
            if brand_row
            else None
        ),
        "hide_platform_branding": tenant.hide_platform_branding,
    }

    labels = (
        {
            "document_title": "سند قبض رسوم دراسية",
            "receipt_no": "رقم السند",
            "paid_at": "تاريخ السداد",
            "student_name": "اسم الطالب/ة",
            "admission_no": "الرقم الأكاديمي",
            "invoice_no": "رقم الفاتورة",
            "payment_method": "طريقة الدفع",
            "funding_source": "مصدر التمويل",
            "reference": "المرجع البنكي",
            "amount_received": "المبلغ المستلم",
            "invoice_net": "صافي الفاتورة",
            "paid_this_receipt": "المدفوع بهذا السند",
            "total_paid_to_date": "إجمالي المسدد",
            "remaining_balance": "الرصيد المتبقي",
            "verification_status": "حالة التحقق",
            "cashier_signature": "أمين الصندوق",
            "official_stamp": "الختم الرسمي",
            "accountant_signature": "المدير المالي",
            "generated_electronically": "سند صادر إلكترونياً ومقيد في دفتر الأستاذ العام · مدعوم من سحابة التعليم المدرسي.",
        }
        if lang == "ar"
        else {
            "document_title": "Official Fee Payment Receipt",
            "receipt_no": "Receipt No",
            "paid_at": "Paid Date",
            "student_name": "Student Name",
            "admission_no": "Admission No",
            "invoice_no": "Invoice No",
            "payment_method": "Payment Method",
            "funding_source": "Funding Source",
            "reference": "External Ref",
            "amount_received": "Amount Received",
            "invoice_net": "Invoice Net",
            "paid_this_receipt": "Paid This Receipt",
            "total_paid_to_date": "Total Paid to Date",
            "remaining_balance": "Remaining Balance",
            "verification_status": "Status",
            "cashier_signature": "Cashier / Bursar",
            "official_stamp": "Official Stamp",
            "accountant_signature": "Finance Director",
            "generated_electronically": "Electronically generated receipt posted to General Ledger · Powered by School Education Cloud.",
        }
    )

    net_amt = quantize_money(row["net_amount"])
    paid_amt = quantize_money(row["paid_amount"])
    remaining = max(Decimal("0.00"), net_amt - paid_amt)

    template = _jinja_env.get_template("fee_receipt_template.html")
    html_content = template.render(
        lang=lang,
        currency_code=row["currency_code"] or tenant.currency_code,
        branding=branding,
        labels=labels,
        receipt={
            "receipt_no": row["receipt_no"],
            "paid_at": row["paid_at"].strftime("%Y-%m-%d %H:%M"),
            "student_name": row["full_name_ar"] if lang == "ar" else row["full_name_en"],
            "admission_no": row["admission_no"],
            "campus_name": row["campus_name_ar"] if lang == "ar" else row["campus_name_en"],
            "invoice_no": row["invoice_no"],
            "payment_method": row["payment_method"],
            "funding_source": row["funding_source"],
            "external_reference": row["external_reference"],
            "amount": float(quantize_money(row["amount"])),
            "invoice_net_amount": float(net_amt),
            "invoice_paid_amount": float(paid_amt),
            "remaining_balance": float(remaining),
            "verification_status": row["verification_status"],
        },
    )

    from weasyprint import HTML

    pdf_bytes = HTML(
        string=html_content,
        base_url=str(TEMPLATE_DIR),
        url_fetcher=_safe_weasyprint_url_fetcher,
    ).write_pdf()

    safe_file_id = re.sub(r"[^A-Za-z0-9_-]", "", str(row["receipt_no"])) or "receipt"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="receipt_{safe_file_id}_{lang}.pdf"'},
    )


# ------------------------------------------------------------------
# 6. General Ledger Reports: Trial Balance & Income Statement
# ------------------------------------------------------------------
@finance_router.get("/reports/trial-balance")
async def get_trial_balance_report(
    campus_id: UUID | None = None,
    as_of_date: date | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    include_zero_balances: bool = False,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if start_date and end_date and end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_date must be on or after start_date.",
        )
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    return await compute_trial_balance(
        db,
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        as_of_date=as_of_date,
        start_date=start_date,
        end_date=end_date,
        include_zero_balances=include_zero_balances,
        base_currency=(tenant.currency_code or "YER").upper(),
    )


@finance_router.get("/reports/income-statement")
async def get_income_statement_report(
    start_date: date = Query(...),
    end_date: date = Query(...),
    campus_id: UUID | None = None,
    cost_center_id: UUID | None = None,
    compare_prior_period: bool = False,
    prior_start_date: date | None = None,
    prior_end_date: date | None = None,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_date must be on or after start_date.",
        )
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    return await compute_income_statement(
        db,
        start_date=start_date,
        end_date=end_date,
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        cost_center_id=cost_center_id,
        compare_prior_period=compare_prior_period,
        prior_start_date=prior_start_date,
        prior_end_date=prior_end_date,
        base_currency=(tenant.currency_code or "YER").upper(),
    )


@finance_router.get("/reports/budget-vs-actual")
async def get_budget_vs_actual_report(
    academic_year_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    reporting_currency: str = Query(default="USD", min_length=3, max_length=3),
    fx_rate_override: Decimal | None = Query(default=None, gt=Decimal("0")),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns H1, H2, and annual Budget vs. Actual figures with CapEx vs. OpEx variance warnings."""
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    return await compute_budget_vs_actual(
        db,
        academic_year_id=academic_year_id,
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        base_currency=(tenant.currency_code or "YER").upper(),
        reporting_currency=reporting_currency,
        fx_rate_override=fx_rate_override,
    )


@finance_router.get("/equity")
async def get_shareholders_and_custodian_equity(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns Paid-in Partner Capital (GL 3100), Custodian Clearing balances (GL 1150), and locked FX rates."""
    base_currency = (tenant.currency_code or "YER").upper()
    fx_rate = await resolve_locked_fx_rate(db, base_currency=base_currency)
    shareholders = (
        await db.execute(
            text(
                """
                SELECT id, partner_code, partner_name_en, partner_name_ar, role_type,
                       shares_count, capital_amount, currency_code, fx_rate_used,
                       ownership_pct, direction, status, gl_account_code, effective_date
                FROM shareholders_equity
                ORDER BY ownership_pct DESC, partner_code ASC
                """
            )
        )
    ).mappings().all()

    custodians = (
        await db.execute(
            text(
                """
                SELECT id, entry_code, partner_code, custodian_name_en, custodian_name_ar,
                       role_type, capital_amount, settled_amount, currency_code, fx_rate_used,
                       ownership_pct, direction, status, gl_account_code, recorded_date, notes
                FROM custodian_clearing_entries
                ORDER BY status ASC, recorded_date DESC
                """
            )
        )
    ).mappings().all()

    total_capital = sum((quantize_money(s["capital_amount"]) for s in shareholders), Decimal("0.00"))
    open_custodian = sum(
        (
            quantize_money(c["capital_amount"]) - quantize_money(c["settled_amount"])
            for c in custodians
            if c["status"] in ("OPEN", "PARTIAL")
        ),
        Decimal("0.00"),
    )
    return {
        "base_currency": base_currency,
        "reporting_currency": "USD",
        "locked_fx_rate": float(fx_rate),
        "total_partner_capital_yer": float(total_capital),
        "total_partner_capital_usd": float(quantize_money(total_capital / fx_rate)),
        "open_custodian_clearing_yer": float(open_custodian),
        "open_custodian_clearing_usd": float(quantize_money(open_custodian / fx_rate)),
        "shareholders": [
            {
                "id": str(s["id"]),
                "partner_code": s["partner_code"],
                "partner_name_en": s["partner_name_en"],
                "partner_name_ar": s["partner_name_ar"],
                "role_type": s["role_type"],
                "shares_count": float(s["shares_count"]),
                "capital_amount_yer": float(s["capital_amount"]),
                "capital_amount_usd": float(quantize_money(Decimal(str(s["capital_amount"])) / fx_rate)),
                "ownership_pct": float(s["ownership_pct"]),
                "direction": s["direction"],
                "status": s["status"],
                "gl_account_code": s["gl_account_code"],
            }
            for s in shareholders
        ],
        "custodian_clearing": [
            {
                "id": str(c["id"]),
                "entry_code": c["entry_code"],
                "partner_code": c["partner_code"],
                "custodian_name_en": c["custodian_name_en"],
                "custodian_name_ar": c["custodian_name_ar"],
                "role_type": c["role_type"],
                "holding_amount_yer": float(c["capital_amount"]),
                "settled_amount_yer": float(c["settled_amount"]),
                "open_balance_yer": float(quantize_money(c["capital_amount"]) - quantize_money(c["settled_amount"])),
                "direction": c["direction"],
                "status": c["status"],
                "gl_account_code": c["gl_account_code"],
                "notes": c["notes"],
            }
            for c in custodians
        ],
    }


@finance_router.get("/receipts")
async def list_all_receipts(
    campus_id: UUID | None = Query(default=None),
    verification_status: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    current_user: AuthenticatedUser = Depends(require_permission("finance.receipts.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {"lim": limit}
    if eff_campus_id is not None:
        conds.append("si.campus_id = :campus_id")
        params["campus_id"] = eff_campus_id
    elif allowed_campus_ids is not None:
        conds.append("si.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = allowed_campus_ids
    if verification_status:
        conds.append("r.verification_status = :vs")
        params["vs"] = verification_status.strip().upper()
    rows = (
        await db.execute(
            text(
                f"""
                SELECT r.id::text AS id, r.receipt_no, r.invoice_id::text AS invoice_id,
                       r.student_id::text AS student_id,
                       COALESCE(s.full_name_en, '') AS student_name_en,
                       COALESCE(s.full_name_ar, '') AS student_name_ar,
                       r.amount::float AS amount, r.currency_code, r.payment_method,
                       COALESCE(r.external_reference, '') AS external_reference,
                       r.proof_attachment_url, r.verification_status, r.paid_at
                FROM payment_receipts r
                JOIN student_invoices si ON si.id = r.invoice_id
                LEFT JOIN students s ON s.id = r.student_id
                WHERE {' AND '.join(conds)}
                ORDER BY r.paid_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()
    out = []
    for r in rows:
        item = dict(r)
        if hasattr(item.get("paid_at"), "isoformat"):
            item["paid_at"] = item["paid_at"].isoformat()
        out.append(item)
    return out


@finance_router.get("/journals")
async def list_recent_journals(
    campus_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    entry_type: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {"lim": limit}
    if eff_campus_id is not None:
        conds.append("je.campus_id = :campus_id")
        params["campus_id"] = eff_campus_id
    elif allowed_campus_ids is not None:
        conds.append("je.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = allowed_campus_ids
    if status_filter and status_filter.strip():
        conds.append("je.status = :st")
        params["st"] = status_filter.strip().upper()
    if entry_type and entry_type.strip():
        conds.append("je.reference_type = :etype")
        params["etype"] = entry_type.strip().upper()
    if date_from is not None:
        conds.append("je.entry_date >= :dfrom")
        params["dfrom"] = date_from
    if date_to is not None:
        conds.append("je.entry_date <= :dto")
        params["dto"] = date_to
    if search and search.strip():
        conds.append("(je.entry_no ILIKE :q OR je.description ILIKE :q)")
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT je.id::text AS id,
                       je.entry_no,
                       je.campus_id::text AS campus_id,
                       je.entry_date::text AS entry_date,
                       je.reference_type,
                       je.reference_id::text AS reference_id,
                       je.description,
                       je.status,
                       je.adjustment_type,
                       je.reversed_entry_id::text AS reversed_entry_id,
                       je.created_by::text AS created_by,
                       COALESCE(uc.full_name_en, '') AS created_by_name_en,
                       COALESCE(uc.full_name_ar, '') AS created_by_name_ar,
                       je.approved_by::text AS approved_by,
                       je.rejection_reason,
                       je.created_at,
                       COUNT(jl.id)::int AS line_count,
                       COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00)::float AS total_debit,
                       COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00)::float AS total_credit,
                       COALESCE(MIN(jl.currency_code), 'YER') AS currency_code
                FROM journal_entries je
                LEFT JOIN journal_lines jl ON jl.journal_entry_id = je.id
                LEFT JOIN users uc ON uc.id = je.created_by
                WHERE {' AND '.join(conds)}
                GROUP BY je.id, uc.full_name_en, uc.full_name_ar
                ORDER BY je.entry_date DESC, je.created_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()
    out = []
    for r in rows:
        item = dict(r)
        if hasattr(item.get("created_at"), "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


class BudgetLineCreatePayload(BaseModel):
    campus_id: UUID | None = None
    gl_code: str = Field(..., min_length=2, max_length=20)
    category: str = Field(default="OPERATING", max_length=50)
    cost_class: Literal["OPEX", "CAPEX"] = "OPEX"
    period_half: Literal["H1", "H2", "ANNUAL"] = "H1"
    month_num: int = Field(default=1, ge=1, le=12)
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    planned_amount: float = Field(..., gt=0)
    line_description_en: str = Field(..., min_length=2, max_length=255)
    line_description_ar: str = Field(..., min_length=2, max_length=255)


@finance_router.post("/budgets", status_code=status.HTTP_201_CREATED)
async def create_budget_line(
    payload: BudgetLineCreatePayload,
    _user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    yr = (await db.execute(text("SELECT id::text FROM academic_years WHERE is_current = TRUE LIMIT 1"))).scalar_one_or_none()
    if not yr:
        yr = (await db.execute(text("SELECT id::text FROM academic_years LIMIT 1"))).scalar_one_or_none()
    cid = str(payload.campus_id) if payload.campus_id else (await db.execute(text("SELECT id::text FROM campuses LIMIT 1"))).scalar_one_or_none()
    gl = (await db.execute(text("SELECT id::text FROM gl_accounts WHERE code = :c LIMIT 1"), {"c": payload.gl_code.strip()})).scalar_one_or_none()
    if not gl:
        gl = (await db.execute(text("SELECT id::text FROM gl_accounts LIMIT 1"))).scalar_one_or_none()
    row = (
        await db.execute(
            text(
                """
                INSERT INTO budget_lines (
                    academic_year_id, campus_id, gl_account_id, gl_code, category,
                    cost_class, period_half, month_num, currency_code, fx_rate_used,
                    planned_amount, base_currency_amount, line_description_en, line_description_ar
                )
                VALUES (
                    CAST(:yid AS uuid), CAST(:cid AS uuid), CAST(:glid AS uuid), :gl_code, :cat,
                    :cc, :ph, :mnum, :cur, 1.0, :amt, :amt, :den, :dar
                )
                RETURNING id::text AS id, gl_code, cost_class, period_half, month_num, currency_code,
                          planned_amount::float AS planned_amount, line_description_en, line_description_ar
                """
            ),
            {
                "yid": yr,
                "cid": cid,
                "glid": gl,
                "gl_code": payload.gl_code.strip(),
                "cat": payload.category.strip(),
                "cc": payload.cost_class,
                "ph": payload.period_half,
                "mnum": payload.month_num,
                "cur": payload.currency_code.upper(),
                "amt": payload.planned_amount,
                "den": payload.line_description_en.strip(),
                "dar": payload.line_description_ar.strip(),
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


class BudgetLinePatchPayload(BaseModel):
    gl_code: str | None = Field(default=None, min_length=2, max_length=20)
    cost_class: Literal["OPEX", "CAPEX"] | None = None
    period_half: Literal["H1", "H2", "ANNUAL"] | None = None
    planned_amount: float | None = Field(default=None, gt=0)
    line_description_en: str | None = Field(default=None, min_length=2, max_length=255)
    line_description_ar: str | None = Field(default=None, min_length=2, max_length=255)


@finance_router.patch("/budgets/{budget_id}")
async def update_budget_line(
    budget_id: UUID,
    payload: BudgetLinePatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = []
    params: dict[str, Any] = {"bid": str(budget_id)}
    for k, v in data.items():
        sets.append(f"{k} = :{k}")
        params[k] = v
        if k == "planned_amount":
            sets.append("base_currency_amount = :planned_amount")
    sets.append("updated_at = NOW()")
    row = (
        await db.execute(
            text(
                f"""
                UPDATE budget_lines SET {', '.join(sets)}
                WHERE id = CAST(:bid AS uuid)
                RETURNING id::text AS id, gl_code, cost_class, period_half, planned_amount::float AS planned_amount,
                          line_description_en, line_description_ar
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Budget line not found.")
    await db.commit()
    return dict(row)


@finance_router.delete("/budgets/{budget_id}")
async def delete_budget_line(
    budget_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM budget_lines WHERE id = CAST(:bid AS uuid) RETURNING id::text"),
        {"bid": str(budget_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Budget line not found.")
    await db.commit()
    return {"status": "deleted", "budget_id": str(budget_id)}


class FeeStructurePatchPayload(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    amount: float | None = Field(default=None, ge=0)
    is_mandatory: bool | None = None


@finance_router.patch("/fee-structures/{fee_id}")
async def update_fee_structure(
    fee_id: UUID,
    payload: FeeStructurePatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data]
    row = (
        await db.execute(
            text(f"UPDATE fee_structures SET {', '.join(sets)} WHERE id = CAST(:fid AS uuid) RETURNING id::text AS id, name_en, name_ar, amount::float AS amount, is_mandatory"),
            {**data, "fid": str(fee_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Fee structure not found.")
    await db.commit()
    return dict(row)


@finance_router.delete("/fee-structures/{fee_id}")
async def delete_fee_structure(
    fee_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM fee_structures WHERE id = CAST(:fid AS uuid) RETURNING id::text"),
        {"fid": str(fee_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Fee structure not found.")
    await db.commit()
    return {"status": "deleted", "fee_id": str(fee_id)}


class ShareholderUpsertPayload(BaseModel):
    partner_code: str = Field(..., min_length=2, max_length=30)
    partner_name_en: str = Field(..., min_length=2, max_length=200)
    partner_name_ar: str = Field(..., min_length=2, max_length=200)
    ownership_pct: float = Field(..., ge=0, le=100)
    capital_amount: float = Field(default=0.0, ge=0)
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    notes: str | None = None


@finance_router.post("/equity/shareholders", status_code=status.HTTP_201_CREATED)
async def create_shareholder(
    payload: ShareholderUpsertPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cap_dec = quantize_money(payload.capital_amount)
    tx_cur = payload.currency_code.upper()
    base_cur = (tenant.currency_code or "USD").upper()
    today_dt = date.today()
    fx = await resolve_locked_fx_rate(db, base_currency=base_cur, quote_currency=tx_cur, as_of_date=today_dt)
    row = (
        await db.execute(
            text(
                """
                INSERT INTO shareholders_equity (
                    partner_code, partner_name_en, partner_name_ar, role_type,
                    shares_count, capital_amount, currency_code, fx_rate_used,
                    ownership_pct, direction, status, gl_account_code, notes
                )
                VALUES (:pc, :en, :ar, 'FOUNDER', 100, :cap, :cur, :fx, :pct, 'CONTRIBUTION', 'ACTIVE', '3100', :notes)
                RETURNING id::text AS id, partner_code, partner_name_en, partner_name_ar,
                          ownership_pct::float AS ownership_pct, capital_amount::float AS capital_amount, currency_code, status
                """
            ),
            {
                "pc": payload.partner_code.strip().upper(),
                "en": payload.partner_name_en.strip(),
                "ar": payload.partner_name_ar.strip(),
                "cap": cap_dec,
                "cur": tx_cur,
                "fx": fx,
                "pct": payload.ownership_pct,
                "notes": payload.notes,
            },
        )
    ).mappings().one()

    posted_je = None
    if cap_dec > Decimal("0.00"):
        campus_id = (
            await db.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))
        ).scalar_one()
        posted_je = await post_journal_entry(
            db,
            campus_id=campus_id,
            entry_date=today_dt,
            reference_type="EQUITY",
            reference_id=UUID(row["id"]),
            description=f"Partner Capital Contribution {row['partner_code']} ({row['partner_name_en']})",
            lines=[
                JournalLineInput(account_code="1102", debit=cap_dec),
                JournalLineInput(account_code="3100", credit=cap_dec),
            ],
            created_by=current_user.user_id,
            entry_prefix="EQ-JE",
            currency_code=tx_cur,
            fx_rate_used=fx,
            base_currency=base_cur,
            idempotency_key=f"sh-cap:{row['id']}",
        )
        await db.execute(
            text("UPDATE shareholders_equity SET journal_entry_id = CAST(:je AS uuid) WHERE id = CAST(:id AS uuid)"),
            {"je": posted_je["journal_entry_id"], "id": row["id"]},
        )

    await db.commit()
    return {**dict(row), "journal_entry": posted_je}


class ShareholderPatchPayload(BaseModel):
    partner_name_en: str | None = Field(default=None, min_length=2, max_length=200)
    partner_name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    ownership_pct: float | None = Field(default=None, ge=0, le=100)
    capital_amount: float | None = Field(default=None, ge=0)
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    notes: str | None = None


@finance_router.patch("/equity/shareholders/{entry_id}")
async def update_shareholder(
    entry_id: UUID,
    payload: ShareholderPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    sets: list[str] = []
    params: dict[str, Any] = {"eid": str(entry_id)}
    if payload.partner_name_en is not None:
        sets.append("partner_name_en = :en")
        params["en"] = payload.partner_name_en.strip()
    if payload.partner_name_ar is not None:
        sets.append("partner_name_ar = :ar")
        params["ar"] = payload.partner_name_ar.strip()
    if payload.ownership_pct is not None:
        sets.append("ownership_pct = :pct")
        params["pct"] = payload.ownership_pct
    if payload.capital_amount is not None:
        sets.append("capital_amount = :cap")
        params["cap"] = payload.capital_amount
    if payload.currency_code is not None:
        sets.append("currency_code = :cur")
        params["cur"] = payload.currency_code.upper()
    if payload.notes is not None:
        sets.append("notes = :notes")
        params["notes"] = payload.notes
    if not sets:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets.append("updated_at = NOW()")
    row = (
        await db.execute(
            text(
                f"UPDATE shareholders_equity SET {', '.join(sets)} WHERE id = CAST(:eid AS uuid) "
                "RETURNING id::text AS id, partner_code, partner_name_en, partner_name_ar, "
                "ownership_pct::float AS ownership_pct, capital_amount::float AS capital_amount, currency_code, status"
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Shareholder entry not found.")
    await db.commit()
    return dict(row)


@finance_router.delete("/equity/shareholders/{entry_id}")
async def delete_shareholder(
    entry_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM shareholders_equity WHERE id = CAST(:eid AS uuid) RETURNING id::text"),
        {"eid": str(entry_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Shareholder entry not found.")
    await db.commit()
    return {"status": "deleted", "entry_id": str(entry_id)}


# ------------------------------------------------------------------
# Government Appropriations & Donor Grants Sub-Ledger (Phase S1)
# ------------------------------------------------------------------
class AppropriationGrantCreatePayload(BaseModel):
    campus_id: UUID | None = None
    grant_code: str = Field(..., min_length=2, max_length=60)
    title_en: str = Field(..., min_length=2, max_length=220)
    title_ar: str = Field(..., min_length=2, max_length=220)
    source_entity_en: str = Field(..., min_length=2, max_length=220)
    source_entity_ar: str = Field(..., min_length=2, max_length=220)
    source_type: Literal["MINISTRY", "DONOR", "ENDOWMENT", "NGO", "MUNICIPALITY"] = "MINISTRY"
    fiscal_year: str = Field(default="2026-2027", min_length=4, max_length=20)
    restricted_fund_flag: bool = False
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    allocated_amount: Decimal = Field(..., gt=Decimal("0.00"))
    gl_credit_account_code: str | None = Field(default=None, max_length=30)
    notes: str | None = None


class AppropriationGrantPatchPayload(BaseModel):
    title_en: str | None = Field(default=None, min_length=2, max_length=220)
    title_ar: str | None = Field(default=None, min_length=2, max_length=220)
    source_entity_en: str | None = Field(default=None, min_length=2, max_length=220)
    source_entity_ar: str | None = Field(default=None, min_length=2, max_length=220)
    source_type: Literal["MINISTRY", "DONOR", "ENDOWMENT", "NGO", "MUNICIPALITY"] | None = None
    fiscal_year: str | None = Field(default=None, min_length=4, max_length=20)
    restricted_fund_flag: bool | None = None
    allocated_amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    status: Literal["DRAFT", "APPROVED", "CLOSED", "CANCELLED"] | None = None
    notes: str | None = None


class AppropriationGrantPostGlPayload(BaseModel):
    disbursement_amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    debit_account_code: Literal["1101", "1102"] = "1102"
    credit_account_code: Literal["4115", "3115", "4125"] | None = None
    entry_date: date | None = None
    notes: str | None = None


async def _ensure_grant_gl_accounts(db: AsyncSession) -> None:
    """Ensures 4115 (Government Appropriations), 3115 (Endowment/Restricted Funds), and 4125 exist."""
    needed = (
        (ACCOUNT_GOVT_APPROPRIATIONS, "Government Appropriations / Grants", "المخصصات والمنح الحكومية", "REVENUE", "4000"),
        (ACCOUNT_ENDOWMENT_RESTRICTED_FUNDS, "Endowment & Restricted Fund Balances", "الأوقاف وأرصدة الصناديق المقيدة", "EQUITY", "3000"),
        ("4125", "Donor Sponsored Tuition", "رسوم دراسية ممولة من المانحين", "REVENUE", "4000"),
    )
    for code, name_en, name_ar, acc_type, parent_code in needed:
        parent_id = (
            await db.execute(text("SELECT id FROM gl_accounts WHERE code = :pc LIMIT 1"), {"pc": parent_code})
        ).scalar_one_or_none()
        await db.execute(
            text(
                """
                INSERT INTO gl_accounts (code, name_en, name_ar, account_type, parent_id, allow_posting, is_control_account)
                VALUES (:code, :en, :ar, :atype, :pid, TRUE, FALSE)
                ON CONFLICT (code) DO NOTHING
                """
            ),
            {"code": code, "en": name_en, "ar": name_ar, "atype": acc_type, "pid": parent_id},
        )


def _serialize_grant_row(r: Any) -> dict[str, Any]:
    item = dict(r)
    for k in ("allocated_amount", "disbursed_amount", "remaining_balance", "fx_rate_used"):
        if item.get(k) is not None:
            item[k] = float(item[k])
    for k in ("created_at", "updated_at"):
        if item.get(k) is not None and hasattr(item[k], "isoformat"):
            item[k] = item[k].isoformat()
    return item


@finance_router.get("/appropriations-grants")
async def list_appropriations_and_grants(
    fiscal_year: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    restricted_fund_flag: bool | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    _user: AuthenticatedUser = Depends(require_permission("finance.grants.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if fiscal_year and fiscal_year.strip():
        conds.append("fiscal_year = :fy")
        params["fy"] = fiscal_year.strip()
    if status_filter and status_filter.strip():
        conds.append("status = :st")
        params["st"] = status_filter.strip().upper()
    if restricted_fund_flag is not None:
        conds.append("restricted_fund_flag = :rf")
        params["rf"] = restricted_fund_flag
    if campus_id is not None:
        conds.append("campus_id = :cid")
        params["cid"] = campus_id

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, campus_id::text AS campus_id, grant_code,
                       title_en, title_ar, source_entity_en, source_entity_ar,
                       source_type, fiscal_year, restricted_fund_flag,
                       currency_code, fx_rate_used, allocated_amount,
                       disbursed_amount, remaining_balance, status,
                       gl_credit_account_code, journal_entry_id::text AS journal_entry_id,
                       notes, created_by::text AS created_by, created_at, updated_at
                FROM government_appropriations_and_grants
                WHERE {' AND '.join(conds)}
                ORDER BY created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()
    return [_serialize_grant_row(r) for r in rows]


@finance_router.post("/appropriations-grants", status_code=status.HTTP_201_CREATED)
async def create_appropriation_or_grant(
    payload: AppropriationGrantCreatePayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.grants.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    alloc = quantize_money(payload.allocated_amount)
    tx_cur = payload.currency_code.upper()
    base_cur = (tenant.currency_code or "USD").upper()
    fx = await resolve_locked_fx_rate(db, base_currency=base_cur, quote_currency=tx_cur, as_of_date=date.today())
    campus_id = payload.campus_id or (
        await db.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))
    ).scalar_one_or_none()
    credit_code = (
        payload.gl_credit_account_code.strip()
        if payload.gl_credit_account_code
        else (ACCOUNT_ENDOWMENT_RESTRICTED_FUNDS if payload.restricted_fund_flag else ACCOUNT_GOVT_APPROPRIATIONS)
    )
    row = (
        await db.execute(
            text(
                """
                INSERT INTO government_appropriations_and_grants (
                    campus_id, grant_code, title_en, title_ar,
                    source_entity_en, source_entity_ar, source_type,
                    fiscal_year, restricted_fund_flag, currency_code, fx_rate_used,
                    allocated_amount, disbursed_amount, remaining_balance,
                    status, gl_credit_account_code, notes, created_by
                )
                VALUES (
                    :cid, :code, :ten, :tar,
                    :sen, :sar, :stype,
                    :fy, :rf, :cur, :fx,
                    :alloc, 0.00, :alloc,
                    'APPROVED', :glc, :notes, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, campus_id::text AS campus_id, grant_code,
                          title_en, title_ar, source_entity_en, source_entity_ar,
                          source_type, fiscal_year, restricted_fund_flag,
                          currency_code, fx_rate_used, allocated_amount,
                          disbursed_amount, remaining_balance, status,
                          gl_credit_account_code, journal_entry_id::text AS journal_entry_id,
                          notes, created_by::text AS created_by, created_at, updated_at
                """
            ),
            {
                "cid": campus_id,
                "code": payload.grant_code.strip().upper(),
                "ten": payload.title_en.strip(),
                "tar": payload.title_ar.strip(),
                "sen": payload.source_entity_en.strip(),
                "sar": payload.source_entity_ar.strip(),
                "stype": payload.source_type,
                "fy": payload.fiscal_year.strip(),
                "rf": payload.restricted_fund_flag,
                "cur": tx_cur,
                "fx": fx,
                "alloc": alloc,
                "glc": credit_code,
                "notes": payload.notes,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return _serialize_grant_row(row)


@finance_router.patch("/appropriations-grants/{grant_id}")
async def update_appropriation_or_grant(
    grant_id: UUID,
    payload: AppropriationGrantPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("finance.grants.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                "SELECT id, allocated_amount, disbursed_amount, status FROM government_appropriations_and_grants WHERE id = :id FOR UPDATE"
            ),
            {"id": grant_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Appropriation / grant record not found.")

    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")

    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"id": grant_id}

    if "allocated_amount" in data and data["allocated_amount"] is not None:
        new_alloc = quantize_money(data["allocated_amount"])
        disb = quantize_money(existing["disbursed_amount"])
        if new_alloc < disb:
            raise HTTPException(
                status_code=422,
                detail=f"allocated_amount ({new_alloc}) cannot be less than already disbursed_amount ({disb}).",
            )
        sets.append("allocated_amount = :alloc")
        sets.append("remaining_balance = :rem")
        params["alloc"] = new_alloc
        params["rem"] = quantize_money(new_alloc - disb)
        del data["allocated_amount"]

    for key, val in data.items():
        if isinstance(val, str):
            val = val.strip()
        sets.append(f"{key} = :{key}")
        params[key] = val

    row = (
        await db.execute(
            text(
                f"""
                UPDATE government_appropriations_and_grants
                SET {', '.join(sets)}
                WHERE id = :id
                RETURNING id::text AS id, campus_id::text AS campus_id, grant_code,
                          title_en, title_ar, source_entity_en, source_entity_ar,
                          source_type, fiscal_year, restricted_fund_flag,
                          currency_code, fx_rate_used, allocated_amount,
                          disbursed_amount, remaining_balance, status,
                          gl_credit_account_code, journal_entry_id::text AS journal_entry_id,
                          notes, created_by::text AS created_by, created_at, updated_at
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return _serialize_grant_row(row)


@finance_router.delete("/appropriations-grants/{grant_id}")
async def delete_appropriation_or_grant(
    grant_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("finance.grants.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    row = (
        await db.execute(
            text(
                "SELECT id::text AS id, journal_entry_id::text AS je_id, disbursed_amount "
                "FROM government_appropriations_and_grants WHERE id = :id FOR UPDATE"
            ),
            {"id": grant_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Appropriation / grant record not found.")
    if row["je_id"] or quantize_money(row["disbursed_amount"]) > Decimal("0.00"):
        raise HTTPException(
            status_code=409,
            detail="Cannot delete an appropriation/grant that has already been disbursed/posted to GL.",
        )
    await db.execute(text("DELETE FROM government_appropriations_and_grants WHERE id = :id"), {"id": grant_id})
    await db.commit()
    return {"status": "deleted", "grant_id": str(grant_id)}


@finance_router.post("/appropriations-grants/{grant_id}/post-gl")
async def post_appropriation_grant_to_gl(
    grant_id: UUID,
    payload: AppropriationGrantPostGlPayload = AppropriationGrantPostGlPayload(),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.grants.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Posts an appropriation/grant disbursement to GL: DR Cash/Bank (1102/1101) / CR 4115 or 3115."""
    grant = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, grant_code, title_en, restricted_fund_flag,
                       currency_code, fx_rate_used, allocated_amount, disbursed_amount,
                       remaining_balance, status, gl_credit_account_code, journal_entry_id
                FROM government_appropriations_and_grants
                WHERE id = :id
                FOR UPDATE
                """
            ),
            {"id": grant_id},
        )
    ).mappings().first()
    if not grant:
        raise HTTPException(status_code=404, detail="Appropriation / grant record not found.")
    if grant["status"] in ("CLOSED", "CANCELLED"):
        raise HTTPException(status_code=409, detail=f"Cannot post disbursement for {grant['status']} grant.")

    remaining = quantize_money(grant["remaining_balance"])
    disb_amt = quantize_money(payload.disbursement_amount) if payload.disbursement_amount is not None else remaining
    if disb_amt <= Decimal("0.00"):
        raise HTTPException(status_code=422, detail="No remaining balance left to disburse on this grant.")
    if disb_amt > remaining:
        raise HTTPException(
            status_code=422,
            detail=f"Disbursement amount ({disb_amt}) exceeds remaining grant balance ({remaining}).",
        )

    await _ensure_grant_gl_accounts(db)
    credit_acc = (
        payload.credit_account_code
        or str(grant["gl_credit_account_code"] or "").strip()
        or (ACCOUNT_ENDOWMENT_RESTRICTED_FUNDS if grant["restricted_fund_flag"] else ACCOUNT_GOVT_APPROPRIATIONS)
    )
    debit_acc = payload.debit_account_code or ACCOUNT_BANK_CURRENT
    campus_id = grant["campus_id"] or (
        await db.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))
    ).scalar_one()

    entry_dt = payload.entry_date or date.today()
    tx_cur = str(grant["currency_code"] or tenant.currency_code or "USD").upper()
    base_cur = (tenant.currency_code or "USD").upper()
    fx_used = quantize_fx(grant["fx_rate_used"])

    je = await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_dt,
        reference_type="GRANT",
        reference_id=grant["id"],
        description=f"Grant/Appropriation {grant['grant_code']} ({grant['title_en']})",
        lines=[
            JournalLineInput(account_code=debit_acc, debit=disb_amt),
            JournalLineInput(account_code=credit_acc, credit=disb_amt),
        ],
        created_by=UUID(current_user.user_id),
        entry_prefix="GRT-JE",
        currency_code=tx_cur,
        fx_rate_used=fx_used,
        base_currency=base_cur,
        idempotency_key=f"grant-post:{grant['id']}:{quantize_money(grant['disbursed_amount'])}:{disb_amt}",
    )

    new_disbursed = quantize_money(quantize_money(grant["disbursed_amount"]) + disb_amt)
    new_remaining = quantize_money(quantize_money(grant["allocated_amount"]) - new_disbursed)
    new_status = "DISBURSED" if new_remaining == Decimal("0.00") else "PARTIAL"

    updated = (
        await db.execute(
            text(
                """
                UPDATE government_appropriations_and_grants
                SET disbursed_amount = :disb,
                    remaining_balance = :rem,
                    status = :st,
                    gl_credit_account_code = :glc,
                    journal_entry_id = CAST(:je_id AS uuid),
                    updated_at = NOW()
                WHERE id = :id
                RETURNING id::text AS id, campus_id::text AS campus_id, grant_code,
                          title_en, title_ar, source_entity_en, source_entity_ar,
                          source_type, fiscal_year, restricted_fund_flag,
                          currency_code, fx_rate_used, allocated_amount,
                          disbursed_amount, remaining_balance, status,
                          gl_credit_account_code, journal_entry_id::text AS journal_entry_id,
                          notes, created_by::text AS created_by, created_at, updated_at
                """
            ),
            {
                "disb": new_disbursed,
                "rem": new_remaining,
                "st": new_status,
                "glc": credit_acc,
                "je_id": je["journal_entry_id"],
                "id": grant["id"],
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **_serialize_grant_row(updated),
        "journal_entry": je,
    }
