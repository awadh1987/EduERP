"""Finance Subledgers & Period Controls Router:
- Accounts Payable (AP) & 3-Way Match (Vendors, POs, GRNs, Bills, Maker-Checker Payments, Aging)
- Fixed Assets & IAS 16 Straight-Line Depreciation & Disposal
- Fiscal Period Closing & Year-End Retained Surplus Rollover
- Manual Balanced GL Journals, Reversals, Balance Sheet, AR Aging
- Equity Contributions, Custodian Clearing Settlement & Parent Portal Bank Transfer
"""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    has_permission,
    require_permission,
    resolve_campus_scope,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.finance.gl_service import (
    ACCOUNT_ACCOUNTS_PAYABLE,
    ACCOUNT_ACCUMULATED_DEPRECIATION,
    ACCOUNT_ASSET_DISPOSAL_GAIN,
    ACCOUNT_ASSET_DISPOSAL_LOSS,
    ACCOUNT_BANK_CURRENT,
    ACCOUNT_CUSTODIAN_CLEARING,
    ACCOUNT_DEPRECIATION_EXPENSE,
    ACCOUNT_FIXED_ASSETS_IT,
    ACCOUNT_FX_GAIN,
    ACCOUNT_FX_LOSS,
    ACCOUNT_MAIN_CASH,
    ACCOUNT_PARTNER_CAPITAL,
    ACCOUNT_RETAINED_EARNINGS,
    ACCOUNT_RETAINED_SURPLUS,
    JournalLineInput,
    PAYMENT_METHOD_ASSET_ACCOUNT,
    approve_and_post_journal_entry,
    compute_account_ledger,
    compute_ar_aging,
    compute_balance_sheet,
    compute_base_currency_amount,
    compute_income_statement,
    compute_post_closing_trial_balance,
    compute_subledger_gl_reconciliation,
    compute_trial_balance,
    enforce_budget_encumbrance,
    post_journal_entry,
    quantize_fx,
    quantize_money,
    reject_journal_entry,
    resolve_locked_fx_rate,
    reverse_journal_entry,
    submit_journal_entry,
)

subledgers_router = APIRouter(prefix="/api/v1/finance", tags=["Finance Subledgers & Period Controls"])


# ------------------------------------------------------------------
# Pure Domain Helpers (Decoupled for Unit & Contract Testing)
# ------------------------------------------------------------------
def validate_three_way_match(
    *,
    po_total: Decimal,
    grn_received_value: Decimal,
    invoice_subtotal: Decimal,
    tolerance_pct: Decimal = Decimal("0.01"),
) -> dict[str, Any]:
    """Deterministically validates PO vs. GRN vs. Vendor Invoice within tolerance."""
    po_val = quantize_money(po_total)
    grn_val = quantize_money(grn_received_value)
    inv_val = quantize_money(invoice_subtotal)
    if grn_val <= Decimal("0.00"):
        return {
            "matched": False,
            "reason": "Goods Received Note (GRN) has zero received value; cannot approve 3-way match.",
            "po_variance": float(inv_val - po_val),
            "grn_variance": float(inv_val - grn_val),
        }
    max_grn_allowed = quantize_money(grn_val * (Decimal("1.00") + tolerance_pct))
    max_po_allowed = quantize_money(po_val * (Decimal("1.00") + tolerance_pct))
    if inv_val > max_grn_allowed:
        return {
            "matched": False,
            "reason": f"Invoice subtotal ({inv_val}) exceeds GRN received value ({grn_val}) beyond tolerance.",
            "po_variance": float(inv_val - po_val),
            "grn_variance": float(inv_val - grn_val),
        }
    if inv_val > max_po_allowed:
        return {
            "matched": False,
            "reason": f"Invoice subtotal ({inv_val}) exceeds Purchase Order value ({po_val}) beyond tolerance.",
            "po_variance": float(inv_val - po_val),
            "grn_variance": float(inv_val - grn_val),
        }
    return {
        "matched": True,
        "reason": "3-way match satisfied (PO >= GRN >= Invoice within tolerance).",
        "po_variance": float(inv_val - po_val),
        "grn_variance": float(inv_val - grn_val),
    }


def compute_monthly_depreciation(
    *,
    acquisition_cost: Decimal,
    residual_value: Decimal,
    useful_life_months: int,
    accumulated_depreciation: Decimal,
) -> Decimal:
    """Computes IAS 16 straight-line monthly depreciation capped at remaining depreciable base."""
    cost = quantize_money(acquisition_cost)
    residual = quantize_money(residual_value)
    accum = quantize_money(accumulated_depreciation)
    if useful_life_months <= 0:
        raise ValueError("useful_life_months must be positive.")
    depreciable_base = max(Decimal("0.00"), cost - residual)
    remaining = max(Decimal("0.00"), depreciable_base - accum)
    if remaining <= Decimal("0.00"):
        return Decimal("0.00")
    monthly = quantize_money(depreciable_base / Decimal(useful_life_months))
    return min(monthly, remaining)


def compute_asset_disposal_gain_loss(
    *,
    acquisition_cost: Decimal,
    accumulated_depreciation: Decimal,
    disposal_proceeds: Decimal,
) -> dict[str, Decimal]:
    """Computes net book value and disposal gain/loss for IAS 16 derecognition."""
    cost = quantize_money(acquisition_cost)
    accum = quantize_money(accumulated_depreciation)
    proceeds = quantize_money(disposal_proceeds)
    nbv = max(Decimal("0.00"), cost - accum)
    diff = proceeds - nbv
    return {
        "net_book_value": nbv,
        "gain": diff if diff > Decimal("0.00") else Decimal("0.00"),
        "loss": -diff if diff < Decimal("0.00") else Decimal("0.00"),
    }


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class ManualJournalLineSpec(BaseModel):
    account_code: str = Field(..., min_length=3, max_length=30)
    debit: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    credit: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    cost_center_id: UUID | None = None


class ManualJournalCreate(BaseModel):
    campus_id: UUID
    entry_date: date
    description: str = Field(..., min_length=4, max_length=500)
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))
    adjustment_type: Literal["STANDARD", "OPENING_BALANCE", "SYSTEM_ADJUSTMENT"] = "STANDARD"
    submit_for_approval: bool = True
    idempotency_key: str | None = Field(default=None, max_length=160)
    lines: list[ManualJournalLineSpec] = Field(..., min_length=2)


class JournalRejectRequest(BaseModel):
    reason: str = Field(..., min_length=4, max_length=400)


class FxRateUpsertRequest(BaseModel):
    base_currency: str = Field(..., min_length=3, max_length=3)
    quote_currency: str = Field(..., min_length=3, max_length=3)
    rate: Decimal = Field(..., gt=Decimal("0"))
    effective_date: date
    lock_immediately: bool = True
    notes: str | None = Field(default=None, max_length=400)


class JournalReversalRequest(BaseModel):
    reversal_date: date | None = None
    reason: str = Field(..., min_length=4, max_length=400)


class EquityContributionCreate(BaseModel):
    campus_id: UUID
    partner_code: str = Field(..., min_length=2, max_length=40)
    partner_name_en: str = Field(..., min_length=2, max_length=160)
    partner_name_ar: str = Field(..., min_length=2, max_length=160)
    role_type: Literal[
        "FOUNDER", "MANAGING_PARTNER", "INVESTOR", "CUSTODIAN_PARTNER", "INSTITUTIONAL"
    ] = "FOUNDER"
    shares_count: Decimal = Field(..., gt=Decimal("0"))
    capital_amount: Decimal = Field(..., gt=Decimal("0"))
    ownership_pct: Decimal = Field(..., gt=Decimal("0"), le=Decimal("100"))
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))
    effective_date: date | None = None
    payment_method: Literal["BANK_TRANSFER", "CASH"] = "BANK_TRANSFER"


class CustodianSettleRequest(BaseModel):
    amount: Decimal = Field(..., gt=Decimal("0"))
    payment_method: Literal["CASH", "BANK_TRANSFER"] = "BANK_TRANSFER"
    settlement_date: date | None = None
    notes: str | None = Field(default=None, max_length=400)


class PortalBankTransferCreate(BaseModel):
    invoice_id: UUID
    amount: Decimal = Field(..., gt=Decimal("0"))
    external_reference: str = Field(..., min_length=2, max_length=120)
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    proof_attachment_url: str | None = Field(default=None, max_length=500)


class VendorCreate(BaseModel):
    vendor_code: str = Field(..., min_length=2, max_length=40)
    name_en: str = Field(..., min_length=2, max_length=180)
    name_ar: str = Field(..., min_length=2, max_length=180)
    tax_id: str | None = Field(default=None, max_length=60)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=160)
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    payment_terms_days: int = Field(default=30, ge=0, le=365)


class POLineCreate(BaseModel):
    description: str = Field(..., min_length=2, max_length=255)
    expense_gl_code: str = Field(..., min_length=3, max_length=30)
    inventory_item_id: UUID | None = None
    quantity_ordered: Decimal = Field(..., gt=Decimal("0"))
    unit_price: Decimal = Field(..., ge=Decimal("0"))


class PurchaseOrderCreate(BaseModel):
    vendor_id: UUID
    campus_id: UUID
    order_date: date | None = None
    expected_date: date | None = None
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))
    notes: str | None = Field(default=None, max_length=500)
    lines: list[POLineCreate] = Field(..., min_length=1)


class GRNLineCreate(BaseModel):
    po_line_id: UUID
    quantity_received: Decimal = Field(..., gt=Decimal("0"))


class GRNCreate(BaseModel):
    po_id: UUID
    received_date: date | None = None
    notes: str | None = Field(default=None, max_length=500)
    lines: list[GRNLineCreate] = Field(..., min_length=1)


class APInvoiceCreate(BaseModel):
    vendor_id: UUID
    campus_id: UUID
    po_id: UUID | None = None
    grn_id: UUID | None = None
    vendor_invoice_ref: str = Field(..., min_length=2, max_length=100)
    bill_date: date | None = None
    due_date: date
    expense_gl_code: str = Field(..., min_length=3, max_length=30)
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))
    subtotal_amount: Decimal = Field(..., gt=Decimal("0"))
    tax_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    cost_center_id: UUID | None = None
    initial_status: Literal["DRAFT", "POSTED"] = "POSTED"


class APPaymentCreate(BaseModel):
    amount: Decimal = Field(..., gt=Decimal("0"))
    payment_method: Literal["BANK_TRANSFER", "CASH", "CHEQUE"] = "BANK_TRANSFER"
    external_reference: str | None = Field(default=None, max_length=120)
    payment_date: date | None = None


class FixedAssetCreate(BaseModel):
    asset_tag: str = Field(..., min_length=2, max_length=60)
    campus_id: UUID
    name_en: str = Field(..., min_length=2, max_length=180)
    name_ar: str = Field(..., min_length=2, max_length=180)
    category: str = Field(..., min_length=2, max_length=60)
    acquisition_date: date
    currency_code: str = Field(default="YER", min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))
    acquisition_cost: Decimal = Field(..., gt=Decimal("0"))
    residual_value: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    salvage_value: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    useful_life_months: int = Field(..., gt=0, le=600)
    asset_gl_code: str = Field(default="1500", min_length=3, max_length=30)
    accum_depr_gl_code: str = Field(default="1590", min_length=3, max_length=30)
    depr_expense_gl_code: str = Field(default="5500", min_length=3, max_length=30)
    cost_center_id: UUID | None = None
    funding_account_code: Literal["2010", "1102", "1101"] = "2010"


class DepreciationRunRequest(BaseModel):
    campus_id: UUID
    period_month: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    run_date: date | None = None


class AssetDisposalRequest(BaseModel):
    disposal_date: date
    disposal_proceeds: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    proceeds_account_code: Literal["1102", "1101"] = "1102"


class FiscalPeriodCreate(BaseModel):
    academic_year_id: UUID | None = None
    campus_id: UUID | None = None
    period_code: str = Field(..., min_length=4, max_length=60)
    name_en: str = Field(..., min_length=2, max_length=120)
    name_ar: str = Field(..., min_length=2, max_length=120)
    start_date: date
    end_date: date


class FiscalPeriodCloseRequest(BaseModel):
    campus_id: UUID | None = None
    target_status: Literal["SOFT_CLOSED", "LOCKED"] = "LOCKED"
    notes: str | None = Field(default=None, max_length=400)


class YearEndCloseRequest(BaseModel):
    campus_id: UUID
    academic_year_id: UUID | None = None
    start_date: date
    end_date: date
    closing_date: date | None = None
    lock_all_campuses: bool = False
    carry_forward_opening: bool = False


# ------------------------------------------------------------------
# 1. Manual GL Journals, Reversals, Balance Sheet & AR Aging
# ------------------------------------------------------------------
@subledgers_router.post("/journals", status_code=status.HTTP_201_CREATED)
async def create_manual_journal_entry(
    payload: ManualJournalCreate,
    idempotency_header: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Creates a balanced manual GL journal in DRAFT or PENDING_APPROVAL status (ACC-C05).

    Manual journals NEVER post directly to the ledger; a different authorized approver must call
    ``POST /api/v1/finance/journals/{entry_id}/approve`` (Segregation of Duties). Direct postings
    to control accounts (AR/AP/Cash/Bank/Salaries/Wallets) are blocked unless explicitly marked
    as an authorized ``OPENING_BALANCE`` or ``SYSTEM_ADJUSTMENT``.
    """
    assert_campus_access(current_user, payload.campus_id)
    if payload.adjustment_type != "STANDARD":
        if not (
            has_permission(current_user.permissions, "finance.gl.adjust")
            or has_permission(current_user.permissions, "finance.approvals.approve")
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Creating a {payload.adjustment_type} journal overriding control accounts "
                    "requires 'finance.gl.adjust' or 'finance.approvals.approve' permission."
                ),
            )
    base_currency = (tenant.currency_code or "YER").upper()
    tx_currency = payload.currency_code.upper()
    fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(
            db,
            base_currency=base_currency,
            quote_currency=tx_currency,
            as_of_date=payload.entry_date,
        )
    )
    idem_key = (idempotency_header or payload.idempotency_key or "").strip() or None
    target_state: Literal["DRAFT", "PENDING_APPROVAL"] = (
        "PENDING_APPROVAL" if payload.submit_for_approval else "DRAFT"
    )
    je = await post_journal_entry(
        db,
        campus_id=payload.campus_id,
        entry_date=payload.entry_date,
        reference_type="MANUAL",
        reference_id=None,
        description=payload.description,
        lines=[
            JournalLineInput(
                account_code=ln.account_code,
                debit=ln.debit,
                credit=ln.credit,
                cost_center_id=ln.cost_center_id,
            )
            for ln in payload.lines
        ],
        created_by=UUID(current_user.user_id),
        entry_prefix="MAN-JE",
        currency_code=tx_currency,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
        idempotency_key=idem_key,
        adjustment_type=payload.adjustment_type,
        target_status=target_state,
        block_control_accounts=(payload.adjustment_type == "STANDARD"),
    )
    await db.commit()
    return je


class JournalBulkActionRequest(BaseModel):
    entry_ids: list[UUID] = Field(..., min_length=1, max_length=200)
    action: Literal["SUBMIT", "APPROVE", "REJECT"]
    reason: str | None = Field(default=None, max_length=500)


@subledgers_router.post("/journals/bulk-action")
async def bulk_action_manual_journals(
    payload: JournalBulkActionRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Bulk SUBMIT / APPROVE / REJECT manual journals enforcing RBAC, campus ABAC & creator != approver SoD per entry."""
    required_perm = "finance.gl.write" if payload.action == "SUBMIT" else "finance.approvals.approve"
    if not has_permission(current_user.permissions, required_perm):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required permission: {required_perm}",
        )
    if payload.action == "REJECT" and (not payload.reason or len(payload.reason.strip()) < 4):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A rejection reason of at least 4 characters is required for bulk REJECT.",
        )

    unique_ids = list(dict.fromkeys(payload.entry_ids))

    # Strict campus ABAC check upfront across all referenced entries
    meta_rows = (
        await db.execute(
            text(
                "SELECT id::text AS id, entry_no, campus_id::text AS campus_id FROM journal_entries WHERE id = ANY(CAST(:eids AS uuid[]))"
            ),
            {"eids": [str(x) for x in unique_ids]},
        )
    ).mappings().all()
    meta_by_id = {r["id"]: r for r in meta_rows}
    for mr in meta_rows:
        assert_campus_access(current_user, UUID(mr["campus_id"]))

    results: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0

    for eid in unique_ids:
        eid_str = str(eid)
        entry_no = meta_by_id.get(eid_str, {}).get("entry_no")
        if eid_str not in meta_by_id:
            failed += 1
            results.append(
                {"entry_id": eid_str, "entry_no": None, "status": "NOT_FOUND", "ok": False, "error": "Journal entry not found."}
            )
            continue

        try:
            async with db.begin_nested():
                if payload.action == "SUBMIT":
                    res = await submit_journal_entry(
                        db, journal_entry_id=eid, submitted_by=UUID(current_user.user_id)
                    )
                elif payload.action == "APPROVE":
                    res = await approve_and_post_journal_entry(
                        db, journal_entry_id=eid, approver_id=UUID(current_user.user_id)
                    )
                else:
                    res = await reject_journal_entry(
                        db,
                        journal_entry_id=eid,
                        rejected_by=UUID(current_user.user_id),
                        reason=payload.reason.strip() if payload.reason else "Bulk rejected",
                    )
            succeeded += 1
            results.append(
                {
                    "entry_id": eid_str,
                    "entry_no": res.get("entry_no") or entry_no,
                    "status": res.get("status"),
                    "ok": True,
                    "error": None,
                }
            )
        except HTTPException as exc:
            failed += 1
            results.append(
                {
                    "entry_id": eid_str,
                    "entry_no": entry_no,
                    "status": "FAILED",
                    "ok": False,
                    "error": str(exc.detail),
                }
            )
        except Exception as exc:
            failed += 1
            results.append(
                {
                    "entry_id": eid_str,
                    "entry_no": entry_no,
                    "status": "FAILED",
                    "ok": False,
                    "error": str(exc),
                }
            )

    await db.commit()
    return {
        "action": payload.action,
        "total_requested": len(unique_ids),
        "succeeded_count": succeeded,
        "failed_count": failed,
        "results": results,
    }


@subledgers_router.post("/journals/{entry_id}/submit")
async def submit_manual_journal(
    entry_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Transitions a DRAFT manual journal to PENDING_APPROVAL."""
    orig_campus = (
        await db.execute(text("SELECT campus_id FROM journal_entries WHERE id = :id"), {"id": entry_id})
    ).scalar_one_or_none()
    if orig_campus is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Journal entry not found.")
    assert_campus_access(current_user, orig_campus)
    result = await submit_journal_entry(
        db, journal_entry_id=entry_id, submitted_by=UUID(current_user.user_id)
    )
    await db.commit()
    return result


@subledgers_router.post("/journals/{entry_id}/approve")
async def approve_manual_journal(
    entry_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("finance.approvals.approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Approves and posts a PENDING_APPROVAL manual journal (enforcing creator != approver SoD)."""
    orig_campus = (
        await db.execute(text("SELECT campus_id FROM journal_entries WHERE id = :id"), {"id": entry_id})
    ).scalar_one_or_none()
    if orig_campus is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Journal entry not found.")
    assert_campus_access(current_user, orig_campus)
    result = await approve_and_post_journal_entry(
        db, journal_entry_id=entry_id, approver_id=UUID(current_user.user_id)
    )
    await db.commit()
    return result


@subledgers_router.post("/journals/{entry_id}/reject")
async def reject_manual_journal(
    entry_id: UUID,
    payload: JournalRejectRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.approvals.approve")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Rejects a PENDING_APPROVAL manual journal (creator != reviewer)."""
    orig_campus = (
        await db.execute(text("SELECT campus_id FROM journal_entries WHERE id = :id"), {"id": entry_id})
    ).scalar_one_or_none()
    if orig_campus is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Journal entry not found.")
    assert_campus_access(current_user, orig_campus)
    result = await reject_journal_entry(
        db,
        journal_entry_id=entry_id,
        rejected_by=UUID(current_user.user_id),
        reason=payload.reason,
    )
    await db.commit()
    return result


@subledgers_router.post("/journals/{entry_id}/reverse")
async def reverse_posted_journal(
    entry_id: UUID,
    payload: JournalReversalRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Creates an immutable counter-entry reversing a POSTED journal entry."""
    orig_campus = (
        await db.execute(
            text("SELECT campus_id FROM journal_entries WHERE id = :id"),
            {"id": entry_id},
        )
    ).scalar_one_or_none()
    if orig_campus is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Journal entry not found.")
    assert_campus_access(current_user, orig_campus)

    result = await reverse_journal_entry(
        db,
        journal_entry_id=entry_id,
        reversal_date=payload.reversal_date or date.today(),
        reason=payload.reason,
        reversed_by=UUID(current_user.user_id),
        base_currency=(tenant.currency_code or "YER").upper(),
    )
    await db.commit()
    return result


@subledgers_router.get("/reports/balance-sheet")
async def get_balance_sheet_report(
    campus_id: UUID | None = Query(default=None),
    as_of_date: date | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    return await compute_balance_sheet(
        db,
        as_of_date=as_of_date,
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        base_currency=(tenant.currency_code or "YER").upper(),
    )


@subledgers_router.get("/reports/account-ledger")
async def get_account_ledger_report(
    account_code: str = Query(..., min_length=3, max_length=30),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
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
    return await compute_account_ledger(
        db,
        account_code=account_code,
        start_date=start_date,
        end_date=end_date,
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        base_currency=(tenant.currency_code or "YER").upper(),
    )


@subledgers_router.get("/reports/ar-aging")
async def get_ar_aging_report(
    campus_id: UUID | None = Query(default=None),
    as_of_date: date | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    return await compute_ar_aging(
        db,
        as_of_date=as_of_date,
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        base_currency=(tenant.currency_code or "YER").upper(),
    )


@subledgers_router.post("/fx-rates", status_code=status.HTTP_201_CREATED)
async def upsert_fx_rate(
    payload: FxRateUpsertRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Records or updates an effective-dated FX rate (base_currency units per 1 quote_currency unit)."""
    base = payload.base_currency.strip().upper()
    quote = payload.quote_currency.strip().upper()
    if base == quote:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="base_currency and quote_currency must be distinct.",
        )
    rate = quantize_fx(payload.rate)
    row = (
        await db.execute(
            text(
                """
                INSERT INTO fx_rates (
                    base_currency, quote_currency, rate, effective_date,
                    locked_at, notes, created_by
                )
                VALUES (
                    :base, :quote, :rate, :eff_date,
                    CASE WHEN :lock_now THEN NOW() ELSE NULL END,
                    :notes, CAST(:uid AS uuid)
                )
                ON CONFLICT (base_currency, quote_currency, effective_date)
                DO UPDATE SET
                    rate = EXCLUDED.rate,
                    locked_at = COALESCE(EXCLUDED.locked_at, fx_rates.locked_at),
                    notes = COALESCE(EXCLUDED.notes, fx_rates.notes)
                RETURNING id::text AS id, base_currency, quote_currency, rate, effective_date, locked_at
                """
            ),
            {
                "base": base,
                "quote": quote,
                "rate": rate,
                "eff_date": payload.effective_date,
                "lock_now": payload.lock_immediately,
                "notes": payload.notes,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": row["id"],
        "base_currency": row["base_currency"],
        "quote_currency": row["quote_currency"],
        "rate": float(row["rate"]),
        "effective_date": str(row["effective_date"]),
        "locked_at": row["locked_at"].isoformat() if row["locked_at"] else None,
    }


@subledgers_router.get("/fx-rates")
async def list_fx_rates(
    base_currency: str | None = Query(default=None, min_length=3, max_length=3),
    quote_currency: str | None = Query(default=None, min_length=3, max_length=3),
    _current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if base_currency:
        conds.append("base_currency = :base")
        params["base"] = base_currency.strip().upper()
    if quote_currency:
        conds.append("quote_currency = :quote")
        params["quote"] = quote_currency.strip().upper()
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, base_currency, quote_currency, rate,
                       effective_date, locked_at, notes
                FROM fx_rates
                WHERE {' AND '.join(conds)}
                ORDER BY effective_date DESC, base_currency ASC, quote_currency ASC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            "id": r["id"],
            "base_currency": r["base_currency"],
            "quote_currency": r["quote_currency"],
            "rate": float(r["rate"]),
            "effective_date": str(r["effective_date"]),
            "locked_at": r["locked_at"].isoformat() if r["locked_at"] else None,
            "notes": r["notes"],
        }
        for r in rows
    ]


# ------------------------------------------------------------------
# 2. Equity Contributions, Custodian Settlement & Parent Portal Transfer
# ------------------------------------------------------------------
@subledgers_router.post("/equity/contributions", status_code=status.HTTP_201_CREATED)
async def record_partner_equity_contribution(
    payload: EquityContributionCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Records paid-in partner capital and posts DR 1102/1101 / CR 3100 to GL."""
    assert_campus_access(current_user, payload.campus_id)
    base_currency = (tenant.currency_code or "YER").upper()
    tx_currency = payload.currency_code.upper()
    fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=tx_currency)
    )
    cap_amt = quantize_money(payload.capital_amount)
    eff_date = payload.effective_date or date.today()
    asset_acc = PAYMENT_METHOD_ASSET_ACCOUNT.get(payload.payment_method, ACCOUNT_BANK_CURRENT)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO shareholders_equity (
                    partner_code, partner_name_en, partner_name_ar, role_type,
                    shares_count, capital_amount, currency_code, fx_rate_used,
                    ownership_pct, direction, status, gl_account_code, effective_date
                )
                VALUES (
                    :code, :name_en, :name_ar, :role_type,
                    :shares, :capital, :cur, :fx,
                    :pct, 'CONTRIBUTION', 'ACTIVE', :gl_code, :eff_date
                )
                RETURNING id, partner_code, capital_amount
                """
            ),
            {
                "code": payload.partner_code.strip().upper(),
                "name_en": payload.partner_name_en.strip(),
                "name_ar": payload.partner_name_ar.strip(),
                "role_type": payload.role_type,
                "shares": payload.shares_count,
                "capital": cap_amt,
                "cur": tx_currency,
                "fx": fx_rate,
                "pct": payload.ownership_pct,
                "gl_code": ACCOUNT_PARTNER_CAPITAL,
                "eff_date": eff_date,
            },
        )
    ).mappings().one()

    je = await post_journal_entry(
        db,
        campus_id=payload.campus_id,
        entry_date=eff_date,
        reference_type="EQUITY",
        reference_id=row["id"],
        description=f"Partner Capital Contribution ({row['partner_code']})",
        lines=[
            JournalLineInput(account_code=asset_acc, debit=cap_amt),
            JournalLineInput(account_code=ACCOUNT_PARTNER_CAPITAL, credit=cap_amt),
        ],
        created_by=UUID(current_user.user_id),
        entry_prefix="EQ-JE",
        currency_code=tx_currency,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
        idempotency_key=f"equity-contrib:{row['id']}",
    )
    await db.execute(
        text("UPDATE shareholders_equity SET journal_entry_id = :je_id WHERE id = :id"),
        {"je_id": UUID(je["journal_entry_id"]), "id": row["id"]},
    )
    await db.commit()
    return {"id": str(row["id"]), "partner_code": row["partner_code"], "journal_entry": je}


@subledgers_router.post("/custodian-clearing/{entry_id}/settle")
async def settle_custodian_clearing_entry(
    entry_id: UUID,
    payload: CustodianSettleRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Settles an open GL 1150 custodian/collector clearing balance and posts DR 1102/1101 / CR 1150."""
    entry = (
        await db.execute(
            text(
                """
                SELECT id, entry_code, campus_id, capital_amount, settled_amount,
                       currency_code, fx_rate_used, status
                FROM custodian_clearing_entries
                WHERE id = :id
                FOR UPDATE
                """
            ),
            {"id": entry_id},
        )
    ).mappings().first()
    if not entry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Custodian clearing entry not found.")
    if entry["campus_id"] is not None:
        assert_campus_access(current_user, entry["campus_id"])
    if entry["status"] == "SETTLED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Custodian entry is already SETTLED.")

    holding = quantize_money(entry["capital_amount"])
    settled_so_far = quantize_money(entry["settled_amount"])
    settle_amt = quantize_money(payload.amount)
    if settled_so_far + settle_amt > holding:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Settlement amount ({settle_amt}) exceeds remaining custodian balance ({holding - settled_so_far}).",
        )

    new_settled = settled_so_far + settle_amt
    new_status = "SETTLED" if new_settled >= holding else "PARTIAL"
    asset_acc = PAYMENT_METHOD_ASSET_ACCOUNT.get(payload.payment_method, ACCOUNT_BANK_CURRENT)
    campus_id = entry["campus_id"]
    if campus_id is None:
        campus_id = (
            await db.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))
        ).scalar_one()

    je = await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=payload.settlement_date or date.today(),
        reference_type="CUSTODIAN",
        reference_id=entry["id"],
        description=f"Custodian Clearing Settlement ({entry['entry_code']})",
        lines=[
            JournalLineInput(account_code=asset_acc, debit=settle_amt),
            JournalLineInput(account_code=ACCOUNT_CUSTODIAN_CLEARING, credit=settle_amt),
        ],
        created_by=UUID(current_user.user_id),
        entry_prefix="CUST-JE",
        currency_code=str(entry["currency_code"] or tenant.currency_code or "YER"),
        fx_rate_used=quantize_fx(entry["fx_rate_used"] or Decimal("1.000000")),
        base_currency=(tenant.currency_code or "YER").upper(),
    )
    await db.execute(
        text(
            """
            UPDATE custodian_clearing_entries
            SET settled_amount = :settled,
                status = :status,
                journal_entry_id = :je_id,
                notes = COALESCE(:notes, notes),
                updated_at = NOW()
            WHERE id = :id
            """
        ),
        {
            "settled": new_settled,
            "status": new_status,
            "je_id": UUID(je["journal_entry_id"]),
            "notes": payload.notes,
            "id": entry["id"],
        },
    )
    await db.commit()
    return {
        "id": str(entry["id"]),
        "entry_code": entry["entry_code"],
        "settled_amount": float(new_settled),
        "remaining_balance": float(holding - new_settled),
        "status": new_status,
        "journal_entry": je,
    }


@subledgers_router.post("/portal/bank-transfer", status_code=status.HTTP_201_CREATED)
async def submit_portal_bank_transfer_receipt(
    payload: PortalBankTransferCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("portal.receipts.upload")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Allows a parent/guardian to submit a PENDING_VERIFICATION bank transfer receipt for their child's invoice."""
    if idempotency_key:
        try:
            idem_uuid = str(UUID(idempotency_key.strip()))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Idempotency-Key header must be a valid UUID.",
            ) from exc
    else:
        idem_uuid = str(uuid4())

    existing = (
        await db.execute(
            text(
                """
                SELECT id, receipt_no, verification_status, amount
                FROM payment_receipts
                WHERE idempotency_key = :k
                """
            ),
            {"k": idem_uuid},
        )
    ).mappings().first()
    if existing:
        return {
            "id": str(existing["id"]),
            "receipt_no": existing["receipt_no"],
            "verification_status": existing["verification_status"],
            "amount": float(existing["amount"]),
            "idempotent_replay": True,
        }

    inv = (
        await db.execute(
            text(
                """
                SELECT id, student_id, campus_id, net_amount, paid_amount, status,
                       COALESCE(currency_code, :default_cur) AS currency_code
                FROM student_invoices
                WHERE id = :iid
                """
            ),
            {"iid": payload.invoice_id, "default_cur": tenant.currency_code or "YER"},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student invoice not found.")
    if inv["status"] == "CANCELLED":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot pay a cancelled invoice.")

    # Verify parent owns this student unless caller is finance staff
    if not has_permission(current_user.permissions, "finance.receipts.write"):
        linked = (
            await db.execute(
                text(
                    """
                    SELECT 1
                    FROM student_guardians sg
                    JOIN guardians g ON g.id = sg.guardian_id
                    WHERE sg.student_id = :sid AND g.user_id = :uid
                    LIMIT 1
                    """
                ),
                {"sid": inv["student_id"], "uid": current_user.user_id},
            )
        ).scalar_one_or_none()
        if not linked:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not authorized to submit bank transfers for this student.",
            )

    base_currency = (tenant.currency_code or "YER").upper()
    rcp_currency = payload.currency_code.upper()
    fx_rate = await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=rcp_currency)
    pay_amt = quantize_money(payload.amount)
    base_amt = compute_base_currency_amount(
        pay_amt, currency_code=rcp_currency, fx_rate_used=fx_rate, base_currency=base_currency
    )
    remaining = quantize_money(inv["net_amount"]) - quantize_money(inv["paid_amount"])
    applied = pay_amt if rcp_currency == str(inv["currency_code"]).upper() else base_amt
    if applied > remaining:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Submitted transfer ({applied}) exceeds remaining invoice balance ({remaining}).",
        )

    receipt_no = f"PRT-RCP-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    rec = (
        await db.execute(
            text(
                """
                INSERT INTO payment_receipts (
                    receipt_no, invoice_id, student_id, amount, payment_method,
                    external_reference, proof_attachment_url, verification_status,
                    currency_code, fx_rate_used, base_currency_amount,
                    received_by, idempotency_key, origin_node_id
                )
                VALUES (
                    :receipt_no, :invoice_id, :student_id, :amount, 'BANK_TRANSFER',
                    :ext_ref, :proof_url, 'PENDING_VERIFICATION',
                    :currency_code, :fx_rate_used, :base_currency_amount,
                    :received_by, :idem_key, 'PORTAL'
                )
                RETURNING id, receipt_no, verification_status, amount
                """
            ),
            {
                "receipt_no": receipt_no,
                "invoice_id": inv["id"],
                "student_id": inv["student_id"],
                "amount": pay_amt,
                "ext_ref": payload.external_reference.strip(),
                "proof_url": payload.proof_attachment_url,
                "currency_code": rcp_currency,
                "fx_rate_used": fx_rate,
                "base_currency_amount": base_amt,
                "received_by": current_user.user_id,
                "idem_key": idem_uuid,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": str(rec["id"]),
        "receipt_no": rec["receipt_no"],
        "verification_status": rec["verification_status"],
        "amount": float(rec["amount"]),
        "idempotent_replay": False,
    }


# ------------------------------------------------------------------
# 3. Accounts Payable & 3-Way Match (/api/v1/finance/ap/...)
# ------------------------------------------------------------------
@subledgers_router.post("/ap/vendors", status_code=status.HTTP_201_CREATED)
async def create_vendor(
    payload: VendorCreate,
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                INSERT INTO vendors (
                    vendor_code, name_en, name_ar, tax_id, phone, email,
                    currency_code, payment_terms_days, created_by
                )
                VALUES (
                    :code, :name_en, :name_ar, :tax_id, :phone, :email,
                    :currency, :terms, :created_by
                )
                RETURNING id, vendor_code, name_en, name_ar, currency_code, payment_terms_days
                """
            ),
            {
                "code": payload.vendor_code.strip().upper(),
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "tax_id": payload.tax_id,
                "phone": payload.phone,
                "email": payload.email,
                "currency": payload.currency_code.upper(),
                "terms": payload.payment_terms_days,
                "created_by": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "id": str(row["id"])}


@subledgers_router.get("/ap/vendors")
async def list_vendors(
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    bill_conds = ["ai.status IN ('POSTED', 'PARTIAL', 'PAID')"]
    params: dict[str, Any] = {}
    if eff_campus_id is not None:
        bill_conds.append("ai.campus_id = :campus_id")
        params["campus_id"] = eff_campus_id
    elif allowed_campus_ids is not None:
        bill_conds.append("ai.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = allowed_campus_ids
    bill_filter = " AND ".join(bill_conds)
    rows = (
        await db.execute(
            text(
                f"""
                SELECT v.id, v.vendor_code, v.name_en, v.name_ar, v.tax_id, v.phone, v.email,
                       v.currency_code, v.payment_terms_days, v.is_active,
                       COUNT(ai.id)::int AS bill_count,
                       COALESCE(SUM(ai.base_currency_amount), 0.00)::float AS total_billed,
                       COALESCE(SUM(ai.paid_amount * ai.fx_rate_used), 0.00)::float AS total_paid,
                       COALESCE(SUM(GREATEST(0.00, ai.total_amount - ai.paid_amount) * ai.fx_rate_used), 0.00)::float AS open_balance
                FROM vendors v
                LEFT JOIN ap_invoices ai ON ai.vendor_id = v.id AND {bill_filter}
                GROUP BY v.id
                ORDER BY v.vendor_code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [{**dict(r), "id": str(r["id"])} for r in rows]


@subledgers_router.post("/ap/purchase-orders", status_code=status.HTTP_201_CREATED)
async def create_purchase_order(
    payload: PurchaseOrderCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    base_currency = (tenant.currency_code or "YER").upper()
    tx_currency = payload.currency_code.upper()
    fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=tx_currency)
    )
    total_amount = sum(
        (quantize_money(ln.quantity_ordered * ln.unit_price) for ln in payload.lines),
        Decimal("0.00"),
    )
    po_no = f"PO-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    po = (
        await db.execute(
            text(
                """
                INSERT INTO purchase_orders (
                    po_no, vendor_id, campus_id, order_date, expected_date,
                    currency_code, fx_rate_used, total_amount, status, notes, created_by
                )
                VALUES (
                    :po_no, :vendor_id, :campus_id, :order_date, :expected_date,
                    :cur, :fx, :total, 'ISSUED', :notes, :created_by
                )
                RETURNING id, po_no, total_amount, status
                """
            ),
            {
                "po_no": po_no,
                "vendor_id": payload.vendor_id,
                "campus_id": payload.campus_id,
                "order_date": payload.order_date or date.today(),
                "expected_date": payload.expected_date,
                "cur": tx_currency,
                "fx": fx_rate,
                "total": total_amount,
                "notes": payload.notes,
                "created_by": current_user.user_id,
            },
        )
    ).mappings().one()

    for idx, ln in enumerate(payload.lines, start=1):
        line_total = quantize_money(ln.quantity_ordered * ln.unit_price)
        await db.execute(
            text(
                """
                INSERT INTO po_lines (
                    po_id, line_no, description, expense_gl_code,
                    inventory_item_id, quantity_ordered, unit_price, line_total
                )
                VALUES (
                    :po_id, :line_no, :desc, :gl_code,
                    :inv_id, :qty, :price, :total
                )
                """
            ),
            {
                "po_id": po["id"],
                "line_no": idx,
                "desc": ln.description.strip(),
                "gl_code": ln.expense_gl_code.strip(),
                "inv_id": ln.inventory_item_id,
                "qty": ln.quantity_ordered,
                "price": quantize_money(ln.unit_price),
                "total": line_total,
            },
        )
    await db.commit()
    return {
        "id": str(po["id"]),
        "po_no": po["po_no"],
        "total_amount": float(po["total_amount"]),
        "status": po["status"],
        "line_count": len(payload.lines),
    }


@subledgers_router.post("/ap/grns", status_code=status.HTTP_201_CREATED)
async def create_goods_received_note(
    payload: GRNCreate,
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    po = (
        await db.execute(
            text("SELECT id, campus_id, status FROM purchase_orders WHERE id = :id FOR UPDATE"),
            {"id": payload.po_id},
        )
    ).mappings().first()
    if not po:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Purchase order not found.")
    assert_campus_access(current_user, po["campus_id"])
    if po["status"] == "CANCELLED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot receive against a cancelled PO.")

    grn_no = f"GRN-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    grn = (
        await db.execute(
            text(
                """
                INSERT INTO goods_received_notes (grn_no, po_id, campus_id, received_date, received_by, notes)
                VALUES (:grn_no, :po_id, :campus_id, :rdate, :rby, :notes)
                RETURNING id, grn_no
                """
            ),
            {
                "grn_no": grn_no,
                "po_id": po["id"],
                "campus_id": po["campus_id"],
                "rdate": payload.received_date or date.today(),
                "rby": current_user.user_id,
                "notes": payload.notes,
            },
        )
    ).mappings().one()

    for ln in payload.lines:
        po_line = (
            await db.execute(
                text(
                    """
                    SELECT pl.id, pl.quantity_ordered,
                           COALESCE(SUM(gl.quantity_received), 0) AS already_received
                    FROM po_lines pl
                    LEFT JOIN grn_lines gl ON gl.po_line_id = pl.id
                    WHERE pl.id = :plid AND pl.po_id = :po_id
                    GROUP BY pl.id, pl.quantity_ordered
                    """
                ),
                {"plid": ln.po_line_id, "po_id": po["id"]},
            )
        ).mappings().first()
        if not po_line:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"PO line {ln.po_line_id} not found.")
        if Decimal(str(po_line["already_received"])) + ln.quantity_received > Decimal(str(po_line["quantity_ordered"])):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Received quantity exceeds ordered quantity on PO line.",
            )
        await db.execute(
            text("INSERT INTO grn_lines (grn_id, po_line_id, quantity_received) VALUES (:gid, :plid, :qty)"),
            {"gid": grn["id"], "plid": ln.po_line_id, "qty": ln.quantity_received},
        )

    await db.execute(
        text("UPDATE purchase_orders SET status = 'RECEIVED' WHERE id = :id"),
        {"id": po["id"]},
    )
    await db.commit()
    return {"id": str(grn["id"]), "grn_no": grn["grn_no"], "po_id": str(po["id"])}


@subledgers_router.post("/ap/invoices", status_code=status.HTTP_201_CREATED)
async def create_ap_vendor_bill(
    payload: APInvoiceCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Creates an AP vendor bill with deterministic 3-Way Match (PO + GRN + Bill) and posts DR Expense/Asset / CR 2010 AP."""
    assert_campus_access(current_user, payload.campus_id)
    base_currency = (tenant.currency_code or "YER").upper()
    tx_currency = payload.currency_code.upper()
    fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=tx_currency)
    )

    subtotal = quantize_money(payload.subtotal_amount)
    tax = quantize_money(payload.tax_amount)
    total = subtotal + tax
    base_total = compute_base_currency_amount(
        total, currency_code=tx_currency, fx_rate_used=fx_rate, base_currency=base_currency
    )

    match_status = "DIRECT_EXPENSE"
    if payload.po_id is not None:
        if payload.grn_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="3-Way Match requires a Goods Received Note (grn_id) when billing against a Purchase Order.",
            )
        po_row = (
            await db.execute(
                text("SELECT total_amount FROM purchase_orders WHERE id = :id"),
                {"id": payload.po_id},
            )
        ).mappings().first()
        grn_val = (
            await db.execute(
                text(
                    """
                    SELECT COALESCE(SUM(gl.quantity_received * pl.unit_price), 0.00) AS grn_value
                    FROM grn_lines gl
                    JOIN po_lines pl ON pl.id = gl.po_line_id
                    WHERE gl.grn_id = :gid AND pl.po_id = :pid
                    """
                ),
                {"gid": payload.grn_id, "pid": payload.po_id},
            )
        ).scalar_one()
        if not po_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced PO not found.")
        match_check = validate_three_way_match(
            po_total=Decimal(str(po_row["total_amount"])),
            grn_received_value=Decimal(str(grn_val)),
            invoice_subtotal=subtotal,
        )
        if not match_check["matched"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"3-Way Match Failed: {match_check['reason']}",
            )
        match_status = "MATCHED"

    bill_no = f"AP-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    bill_date = payload.bill_date or date.today()
    bill_status = payload.initial_status

    budget_warning = None
    if bill_status == "POSTED":
        budget_warning = await enforce_budget_encumbrance(
            db,
            institution_type=tenant.institution_type,
            institution_sector=tenant.institution_sector,
            campus_id=payload.campus_id,
            gl_code=payload.expense_gl_code.strip(),
            amount_base=base_total,
            entry_date=bill_date,
            reference_label=f"AP Bill {bill_no}",
        )
    bill = (
        await db.execute(
            text(
                """
                INSERT INTO ap_invoices (
                    bill_no, vendor_id, campus_id, po_id, grn_id, vendor_invoice_ref,
                    bill_date, due_date, expense_gl_code, currency_code, fx_rate_used,
                    subtotal_amount, tax_amount, total_amount, base_currency_amount,
                    match_status, status, cost_center_id, created_by
                )
                VALUES (
                    :bill_no, :vendor_id, :campus_id, :po_id, :grn_id, :vref,
                    :bdate, :ddate, :gl_code, :cur, :fx,
                    :subtotal, :tax, :total, :base_total,
                    :mstatus, :st, :cc_id, :created_by
                )
                RETURNING id, bill_no, total_amount, match_status, status
                """
            ),
            {
                "bill_no": bill_no,
                "vendor_id": payload.vendor_id,
                "campus_id": payload.campus_id,
                "po_id": payload.po_id,
                "grn_id": payload.grn_id,
                "vref": payload.vendor_invoice_ref.strip(),
                "bdate": bill_date,
                "ddate": payload.due_date,
                "gl_code": payload.expense_gl_code.strip(),
                "cur": tx_currency,
                "fx": fx_rate,
                "subtotal": subtotal,
                "tax": tax,
                "total": total,
                "base_total": base_total,
                "mstatus": match_status,
                "st": bill_status,
                "cc_id": payload.cost_center_id,
                "created_by": current_user.user_id,
            },
        )
    ).mappings().one()

    je = None
    if bill_status == "POSTED":
        je = await post_journal_entry(
            db,
            campus_id=payload.campus_id,
            entry_date=bill_date,
            reference_type="AP_BILL",
            reference_id=bill["id"],
            description=f"Vendor Bill {bill['bill_no']} (Ref: {payload.vendor_invoice_ref})",
            lines=[
                JournalLineInput(
                    account_code=payload.expense_gl_code.strip(),
                    debit=total,
                    cost_center_id=payload.cost_center_id,
                ),
                JournalLineInput(account_code=ACCOUNT_ACCOUNTS_PAYABLE, credit=total),
            ],
            created_by=UUID(current_user.user_id),
            entry_prefix="AP-JE",
            currency_code=tx_currency,
            fx_rate_used=fx_rate,
            base_currency=base_currency,
        )
        await db.execute(
            text("UPDATE ap_invoices SET journal_entry_id = :je_id WHERE id = :id"),
            {"je_id": UUID(je["journal_entry_id"]), "id": bill["id"]},
        )
    await db.commit()
    return {
        "id": str(bill["id"]),
        "bill_no": bill["bill_no"],
        "total_amount": float(bill["total_amount"]),
        "match_status": bill["match_status"],
        "status": bill["status"],
        "journal_entry": je,
        "budget_warning": budget_warning,
    }


@subledgers_router.post("/ap/invoices/{bill_id}/pay")
async def pay_ap_vendor_bill(
    bill_id: UUID,
    payload: APPaymentCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Pays a vendor bill with Maker-Checker SoD (bill creator cannot authorize payment) and posts DR 2010 AP / CR Bank/Cash."""
    idem_uuid = UUID(idempotency_key.strip()) if idempotency_key else uuid4()
    existing = (
        await db.execute(
            text("SELECT id, payment_no, amount FROM ap_payments WHERE idempotency_key = :k"),
            {"k": idem_uuid},
        )
    ).mappings().first()
    if existing:
        return {
            "id": str(existing["id"]),
            "payment_no": existing["payment_no"],
            "amount": float(existing["amount"]),
            "idempotent_replay": True,
        }

    bill = (
        await db.execute(
            text(
                """
                SELECT id, bill_no, campus_id, currency_code, fx_rate_used,
                       total_amount, paid_amount, status, created_by
                FROM ap_invoices
                WHERE id = :id
                FOR UPDATE
                """
            ),
            {"id": bill_id},
        )
    ).mappings().first()
    if not bill:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vendor bill not found.")
    assert_campus_access(current_user, bill["campus_id"])
    if bill["created_by"] is not None and str(bill["created_by"]) == str(current_user.user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Segregation of Duties violation: the user who entered an AP vendor bill cannot authorize its disbursement.",
        )
    if bill["status"] in ("PAID", "VOID"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Bill is already {bill['status']}.")

    pay_amt = quantize_money(payload.amount)
    remaining = quantize_money(bill["total_amount"]) - quantize_money(bill["paid_amount"])
    if pay_amt > remaining:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Payment ({pay_amt}) exceeds remaining bill balance ({remaining}).",
        )

    base_currency = (tenant.currency_code or "YER").upper()
    tx_currency = str(bill["currency_code"]).upper()
    fx_rate = quantize_fx(bill["fx_rate_used"])
    base_amt = compute_base_currency_amount(
        pay_amt, currency_code=tx_currency, fx_rate_used=fx_rate, base_currency=base_currency
    )
    pay_date = payload.payment_date or date.today()
    pay_no = f"APPAY-{pay_date.strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    credit_acc = PAYMENT_METHOD_ASSET_ACCOUNT.get(payload.payment_method, ACCOUNT_BANK_CURRENT)

    pay_row = (
        await db.execute(
            text(
                """
                INSERT INTO ap_payments (
                    payment_no, ap_invoice_id, campus_id, payment_date, payment_method,
                    external_reference, currency_code, fx_rate_used, amount,
                    base_currency_amount, idempotency_key, approved_by
                )
                VALUES (
                    :pno, :bill_id, :cid, :pdate, :pmethod,
                    :ext_ref, :cur, :fx, :amt,
                    :base_amt, :idem, :uid
                )
                RETURNING id, payment_no
                """
            ),
            {
                "pno": pay_no,
                "bill_id": bill["id"],
                "cid": bill["campus_id"],
                "pdate": pay_date,
                "pmethod": payload.payment_method,
                "ext_ref": payload.external_reference,
                "cur": tx_currency,
                "fx": fx_rate,
                "amt": pay_amt,
                "base_amt": base_amt,
                "idem": idem_uuid,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()

    je = await post_journal_entry(
        db,
        campus_id=bill["campus_id"],
        entry_date=pay_date,
        reference_type="AP_PAYMENT",
        reference_id=pay_row["id"],
        description=f"AP Payment {pay_no} for Bill {bill['bill_no']}",
        lines=[
            JournalLineInput(account_code=ACCOUNT_ACCOUNTS_PAYABLE, debit=pay_amt),
            JournalLineInput(account_code=credit_acc, credit=pay_amt),
        ],
        created_by=UUID(current_user.user_id),
        entry_prefix="APP-JE",
        currency_code=tx_currency,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
    )

    new_paid = quantize_money(bill["paid_amount"]) + pay_amt
    new_status = "PAID" if new_paid >= quantize_money(bill["total_amount"]) else "PARTIAL"
    await db.execute(
        text("UPDATE ap_payments SET journal_entry_id = :je_id WHERE id = :id"),
        {"je_id": UUID(je["journal_entry_id"]), "id": pay_row["id"]},
    )
    await db.execute(
        text("UPDATE ap_invoices SET paid_amount = :paid, status = :st WHERE id = :id"),
        {"paid": new_paid, "st": new_status, "id": bill["id"]},
    )
    await db.commit()
    return {
        "id": str(pay_row["id"]),
        "payment_no": pay_row["payment_no"],
        "bill_status": new_status,
        "remaining_balance": float(quantize_money(bill["total_amount"]) - new_paid),
        "journal_entry": je,
        "idempotent_replay": False,
    }


@subledgers_router.get("/ap/aging")
async def get_ap_aging_report(
    campus_id: UUID | None = Query(default=None),
    as_of_date: date | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.ap.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    effective = as_of_date or date.today()
    base_currency = (tenant.currency_code or "YER").upper()
    conditions = ["ai.status IN ('POSTED', 'PARTIAL')", "(ai.total_amount - ai.paid_amount) > 0"]
    params: dict[str, Any] = {}
    if eff_campus_id is not None:
        conditions.append("ai.campus_id = :campus_id")
        params["campus_id"] = eff_campus_id
    elif allowed_campus_ids is not None:
        conditions.append("ai.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = allowed_campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ai.id, ai.bill_no, ai.vendor_id, v.vendor_code, v.name_en, v.name_ar,
                       ai.bill_date, ai.due_date, (ai.total_amount - ai.paid_amount) AS open_amount,
                       ai.currency_code, ai.fx_rate_used
                FROM ap_invoices ai
                JOIN vendors v ON v.id = ai.vendor_id
                WHERE {' AND '.join(conditions)}
                ORDER BY ai.due_date ASC
                """
            ),
            params,
        )
    ).mappings().all()

    buckets = {k: Decimal("0.00") for k in ("current", "days_1_30", "days_31_60", "days_61_90", "days_90_plus")}
    items: list[dict[str, Any]] = []
    by_vendor: dict[str, dict[str, Any]] = {}
    for r in rows:
        amt = compute_base_currency_amount(
            r["open_amount"],
            currency_code=str(r["currency_code"]),
            fx_rate_used=r["fx_rate_used"],
            base_currency=base_currency,
        )
        days = (effective - r["due_date"]).days
        key = (
            "current" if days <= 0 else
            "days_1_30" if days <= 30 else
            "days_31_60" if days <= 60 else
            "days_61_90" if days <= 90 else
            "days_90_plus"
        )
        buckets[key] += amt
        vid = str(r["vendor_id"])
        items.append(
            {
                "bill_id": str(r["id"]),
                "bill_no": r["bill_no"],
                "vendor_id": vid,
                "vendor_code": r["vendor_code"],
                "vendor_name_en": r["name_en"],
                "vendor_name_ar": r["name_ar"],
                "bill_date": str(r["bill_date"]),
                "due_date": str(r["due_date"]),
                "days_overdue": max(0, days),
                "bucket": key,
                "open_base_amount": float(amt),
            }
        )
        vb = by_vendor.setdefault(
            vid,
            {
                "vendor_id": vid,
                "vendor_code": r["vendor_code"],
                "vendor_name_en": r["name_en"],
                "vendor_name_ar": r["name_ar"],
                "current": Decimal("0.00"),
                "days_1_30": Decimal("0.00"),
                "days_31_60": Decimal("0.00"),
                "days_61_90": Decimal("0.00"),
                "days_90_plus": Decimal("0.00"),
                "total": Decimal("0.00"),
            },
        )
        vb[key] += amt
        vb["total"] += amt

    return {
        "as_of_date": str(effective),
        "base_currency": base_currency,
        "total_payable": float(sum(buckets.values(), Decimal("0.00"))),
        "buckets": {
            **{k: float(v) for k, v in buckets.items()},
            "days_0_30": float(buckets["current"] + buckets["days_1_30"]),
        },
        "bill_count": len(rows),
        "items": items,
        "by_vendor": [
            {
                **{k: v for k, v in vb.items() if not isinstance(v, Decimal)},
                "current": float(vb["current"]),
                "days_1_30": float(vb["days_1_30"]),
                "days_0_30": float(vb["current"] + vb["days_1_30"]),
                "days_31_60": float(vb["days_31_60"]),
                "days_61_90": float(vb["days_61_90"]),
                "days_90_plus": float(vb["days_90_plus"]),
                "total": float(vb["total"]),
            }
            for vb in sorted(by_vendor.values(), key=lambda x: x["vendor_code"])
        ],
    }


# ------------------------------------------------------------------
# 4. Fixed Assets & IAS 16 Straight-Line Depreciation (/api/v1/finance/fixed-assets/...)
# ------------------------------------------------------------------
@subledgers_router.post("/fixed-assets", status_code=status.HTTP_201_CREATED)
async def capitalize_fixed_asset(
    payload: FixedAssetCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Capitalizes a CAPEX asset on the register and posts DR 1500 Fixed Assets / CR 2010 AP or 1102 Bank."""
    assert_campus_access(current_user, payload.campus_id)
    cost = quantize_money(payload.acquisition_cost)
    residual = quantize_money(
        payload.salvage_value if payload.salvage_value is not None else payload.residual_value
    )
    if residual > cost:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="residual_value cannot exceed acquisition_cost.",
        )

    base_currency = (tenant.currency_code or "YER").upper()
    tx_currency = payload.currency_code.upper()
    fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=tx_currency)
    )
    base_cost = compute_base_currency_amount(
        cost, currency_code=tx_currency, fx_rate_used=fx_rate, base_currency=base_currency
    )
    asset_gl = (payload.asset_gl_code or ACCOUNT_FIXED_ASSETS_IT).strip()
    accum_gl = (payload.accum_depr_gl_code or ACCOUNT_ACCUMULATED_DEPRECIATION).strip()
    depr_gl = (payload.depr_expense_gl_code or ACCOUNT_DEPRECIATION_EXPENSE).strip()

    asset = (
        await db.execute(
            text(
                """
                INSERT INTO fixed_assets (
                    asset_tag, campus_id, name_en, name_ar, category, acquisition_date,
                    currency_code, fx_rate_used, acquisition_cost, base_acquisition_cost,
                    residual_value, useful_life_months,
                    asset_gl_code, accum_depr_gl_code, depr_expense_gl_code, cost_center_id, created_by
                )
                VALUES (
                    :tag, :cid, :name_en, :name_ar, :cat, :adate,
                    :cur, :fx, :cost, :base_cost,
                    :residual, :life,
                    :asset_gl, :accum_gl, :depr_gl, :cc_id, :uid
                )
                RETURNING id, asset_tag, acquisition_cost, useful_life_months, status
                """
            ),
            {
                "tag": payload.asset_tag.strip().upper(),
                "cid": payload.campus_id,
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "cat": payload.category.strip(),
                "adate": payload.acquisition_date,
                "cur": tx_currency,
                "fx": fx_rate,
                "cost": cost,
                "base_cost": base_cost,
                "residual": residual,
                "life": payload.useful_life_months,
                "asset_gl": asset_gl,
                "accum_gl": accum_gl,
                "depr_gl": depr_gl,
                "cc_id": payload.cost_center_id,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()

    je = await post_journal_entry(
        db,
        campus_id=payload.campus_id,
        entry_date=payload.acquisition_date,
        reference_type="FIXED_ASSET",
        reference_id=asset["id"],
        description=f"Capitalize Fixed Asset {asset['asset_tag']} ({payload.name_en})",
        lines=[
            JournalLineInput(account_code=asset_gl, debit=cost, cost_center_id=payload.cost_center_id),
            JournalLineInput(account_code=payload.funding_account_code, credit=cost),
        ],
        created_by=UUID(current_user.user_id),
        entry_prefix="FA-JE",
        currency_code=tx_currency,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
    )
    await db.execute(
        text("UPDATE fixed_assets SET acquisition_je_id = :je_id WHERE id = :id"),
        {"je_id": UUID(je["journal_entry_id"]), "id": asset["id"]},
    )
    await db.commit()
    return {
        "id": str(asset["id"]),
        "asset_tag": asset["asset_tag"],
        "acquisition_cost": float(asset["acquisition_cost"]),
        "useful_life_months": asset["useful_life_months"],
        "status": asset["status"],
        "journal_entry": je,
    }


@subledgers_router.post("/fixed-assets/depreciation/run")
async def run_monthly_depreciation(
    payload: DepreciationRunRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Runs idempotent monthly IAS 16 straight-line depreciation (DR 5500 / CR 1590) for active assets."""
    assert_campus_access(current_user, payload.campus_id)
    assets = (
        await db.execute(
            text(
                """
                SELECT id, asset_tag, base_acquisition_cost, residual_value, useful_life_months,
                       accumulated_depreciation, accum_depr_gl_code, depr_expense_gl_code, cost_center_id
                FROM fixed_assets
                WHERE campus_id = :cid AND status = 'ACTIVE'
                FOR UPDATE
                """
            ),
            {"cid": payload.campus_id},
        )
    ).mappings().all()

    run_dt = payload.run_date or date.today()
    base_currency = (tenant.currency_code or "YER").upper()
    posted_count = 0
    total_depreciation = Decimal("0.00")

    for a in assets:
        already = (
            await db.execute(
                text(
                    "SELECT 1 FROM asset_depreciation_entries WHERE asset_id = :aid AND period_month = :pm LIMIT 1"
                ),
                {"aid": a["id"], "pm": payload.period_month},
            )
        ).scalar_one_or_none()
        if already is not None:
            continue

        dep_amt = compute_monthly_depreciation(
            acquisition_cost=Decimal(str(a["base_acquisition_cost"])),
            residual_value=Decimal(str(a["residual_value"])),
            useful_life_months=int(a["useful_life_months"]),
            accumulated_depreciation=Decimal(str(a["accumulated_depreciation"])),
        )
        if dep_amt <= Decimal("0.00"):
            continue

        je = await post_journal_entry(
            db,
            campus_id=payload.campus_id,
            entry_date=run_dt,
            reference_type="DEPRECIATION",
            reference_id=a["id"],
            description=f"Monthly Depreciation {payload.period_month} ({a['asset_tag']})",
            lines=[
                JournalLineInput(
                    account_code=str(a["depr_expense_gl_code"] or ACCOUNT_DEPRECIATION_EXPENSE),
                    debit=dep_amt,
                    cost_center_id=a["cost_center_id"],
                ),
                JournalLineInput(
                    account_code=str(a["accum_depr_gl_code"] or ACCOUNT_ACCUMULATED_DEPRECIATION),
                    credit=dep_amt,
                ),
            ],
            created_by=UUID(current_user.user_id),
            entry_prefix="DEP-JE",
            currency_code=base_currency,
            fx_rate_used=Decimal("1.000000"),
            base_currency=base_currency,
        )
        new_accum = quantize_money(a["accumulated_depreciation"]) + dep_amt
        depreciable_base = quantize_money(a["base_acquisition_cost"]) - quantize_money(a["residual_value"])
        new_status = "FULLY_DEPRECIATED" if new_accum >= depreciable_base else "ACTIVE"

        await db.execute(
            text(
                """
                INSERT INTO asset_depreciation_entries (
                    asset_id, period_month, depreciation_amount, base_currency_amount,
                    journal_entry_id, created_by
                )
                VALUES (:aid, :pm, :amt, :amt, :je_id, :uid)
                """
            ),
            {
                "aid": a["id"],
                "pm": payload.period_month,
                "amt": dep_amt,
                "je_id": UUID(je["journal_entry_id"]),
                "uid": current_user.user_id,
            },
        )
        await db.execute(
            text("UPDATE fixed_assets SET accumulated_depreciation = :acc, status = :st WHERE id = :id"),
            {"acc": new_accum, "st": new_status, "id": a["id"]},
        )
        posted_count += 1
        total_depreciation += dep_amt

    await db.commit()
    return {
        "campus_id": str(payload.campus_id),
        "period_month": payload.period_month,
        "assets_depreciated": posted_count,
        "total_depreciation": float(total_depreciation),
    }


@subledgers_router.post("/fixed-assets/{asset_id}/dispose")
async def dispose_fixed_asset(
    asset_id: UUID,
    payload: AssetDisposalRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.assets.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Derecognizes a fixed asset & accumulated depreciation and posts disposal gain/loss to GL."""
    asset = (
        await db.execute(
            text(
                """
                SELECT id, asset_tag, campus_id, base_acquisition_cost, accumulated_depreciation,
                       asset_gl_code, accum_depr_gl_code, cost_center_id, status
                FROM fixed_assets
                WHERE id = :id
                FOR UPDATE
                """
            ),
            {"id": asset_id},
        )
    ).mappings().first()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fixed asset not found.")
    assert_campus_access(current_user, asset["campus_id"])
    if asset["status"] == "DISPOSED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Asset is already DISPOSED.")

    cost = quantize_money(asset["base_acquisition_cost"])
    accum = quantize_money(asset["accumulated_depreciation"])
    proceeds = quantize_money(payload.disposal_proceeds)
    calc = compute_asset_disposal_gain_loss(
        acquisition_cost=cost, accumulated_depreciation=accum, disposal_proceeds=proceeds
    )

    has_disp_gain = (
        await db.execute(
            text("SELECT 1 FROM gl_accounts WHERE code = :c AND is_active = TRUE LIMIT 1"),
            {"c": ACCOUNT_ASSET_DISPOSAL_GAIN},
        )
    ).scalar_one_or_none() is not None
    has_disp_loss = (
        await db.execute(
            text("SELECT 1 FROM gl_accounts WHERE code = :c AND is_active = TRUE LIMIT 1"),
            {"c": ACCOUNT_ASSET_DISPOSAL_LOSS},
        )
    ).scalar_one_or_none() is not None
    gain_gl = ACCOUNT_ASSET_DISPOSAL_GAIN if has_disp_gain else ACCOUNT_FX_GAIN
    loss_gl = ACCOUNT_ASSET_DISPOSAL_LOSS if has_disp_loss else ACCOUNT_FX_LOSS

    lines: list[JournalLineInput] = []
    if proceeds > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=payload.proceeds_account_code, debit=proceeds))
    if accum > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=str(asset["accum_depr_gl_code"] or ACCOUNT_ACCUMULATED_DEPRECIATION), debit=accum))
    if calc["loss"] > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=loss_gl, debit=calc["loss"], cost_center_id=asset["cost_center_id"]))
    lines.append(JournalLineInput(account_code=str(asset["asset_gl_code"] or ACCOUNT_FIXED_ASSETS_IT), credit=cost))
    if calc["gain"] > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=gain_gl, credit=calc["gain"], cost_center_id=asset["cost_center_id"]))

    base_currency = (tenant.currency_code or "YER").upper()
    je = await post_journal_entry(
        db,
        campus_id=asset["campus_id"],
        entry_date=payload.disposal_date,
        reference_type="FIXED_ASSET",
        reference_id=asset["id"],
        description=f"Asset Disposal {asset['asset_tag']} (NBV={calc['net_book_value']})",
        lines=lines,
        created_by=UUID(current_user.user_id),
        entry_prefix="FAD-JE",
        currency_code=base_currency,
        fx_rate_used=Decimal("1.000000"),
        base_currency=base_currency,
    )
    await db.execute(
        text(
            """
            UPDATE fixed_assets
            SET status = 'DISPOSED', disposal_date = :ddate,
                disposal_proceeds = :proc, disposal_je_id = :je_id
            WHERE id = :id
            """
        ),
        {
            "ddate": payload.disposal_date,
            "proc": proceeds,
            "je_id": UUID(je["journal_entry_id"]),
            "id": asset["id"],
        },
    )
    await db.commit()
    return {
        "id": str(asset["id"]),
        "asset_tag": asset["asset_tag"],
        "status": "DISPOSED",
        "net_book_value": float(calc["net_book_value"]),
        "gain": float(calc["gain"]),
        "loss": float(calc["loss"]),
        "journal_entry": je,
    }


# ------------------------------------------------------------------
# 5. Fiscal Period Closing & Year-End Retained Surplus Rollover
# ------------------------------------------------------------------
@subledgers_router.post("/periods", status_code=status.HTTP_201_CREATED)
async def create_fiscal_period(
    payload: FiscalPeriodCreate,
    current_user: AuthenticatedUser = Depends(require_permission("finance.periods.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.campus_id is not None:
        assert_campus_access(current_user, payload.campus_id)
    if payload.end_date < payload.start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_date must be on or after start_date.",
        )
    row = (
        await db.execute(
            text(
                """
                INSERT INTO fiscal_periods (
                    academic_year_id, campus_id, period_code, name_en, name_ar, start_date, end_date, status
                )
                VALUES (:ay_id, :cid, :code, :name_en, :name_ar, :sdate, :edate, 'OPEN')
                RETURNING id, campus_id, period_code, name_en, name_ar, start_date, end_date, status
                """
            ),
            {
                "ay_id": payload.academic_year_id,
                "cid": payload.campus_id,
                "code": payload.period_code.strip().upper(),
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "sdate": payload.start_date,
                "edate": payload.end_date,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "id": str(row["id"]),
        "campus_id": str(row["campus_id"]) if row["campus_id"] else None,
        "start_date": str(row["start_date"]),
        "end_date": str(row["end_date"]),
    }


@subledgers_router.get("/periods")
async def list_fiscal_periods(
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.periods.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("(campus_id = :cid OR campus_id IS NULL)")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("(campus_id = ANY(:allowed) OR campus_id IS NULL)")
        params["allowed"] = allowed
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id, academic_year_id, campus_id, period_code, name_en, name_ar,
                       start_date, end_date, status, closed_at
                FROM fiscal_periods
                WHERE {' AND '.join(conds)}
                ORDER BY start_date DESC, campus_id NULLS FIRST
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            "id": str(r["id"]),
            "academic_year_id": str(r["academic_year_id"]) if r["academic_year_id"] else None,
            "campus_id": str(r["campus_id"]) if r["campus_id"] else None,
            "period_code": r["period_code"],
            "name_en": r["name_en"],
            "name_ar": r["name_ar"],
            "start_date": str(r["start_date"]),
            "end_date": str(r["end_date"]),
            "status": r["status"],
            "closed_at": r["closed_at"].isoformat() if r["closed_at"] else None,
        }
        for r in rows
    ]


@subledgers_router.post("/periods/{period_id}/close")
async def close_fiscal_period(
    period_id: UUID,
    payload: FiscalPeriodCloseRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.periods.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Transitions a fiscal period to SOFT_CLOSED or LOCKED after verifying balanced Trial Balance.

    When ``campus_id`` is supplied against a shared tenant-wide period, creates a campus-scoped
    override row so unrelated campuses remain OPEN.
    """
    period = (
        await db.execute(
            text(
                """
                SELECT id, academic_year_id, campus_id, period_code, name_en, name_ar,
                       start_date, end_date, status
                FROM fiscal_periods
                WHERE id = :id
                FOR UPDATE
                """
            ),
            {"id": period_id},
        )
    ).mappings().first()
    if not period:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fiscal period not found.")

    target_campus = payload.campus_id or period["campus_id"]
    if target_campus is not None:
        assert_campus_access(current_user, target_campus)

    tb = await compute_trial_balance(db, as_of_date=period["end_date"], campus_id=target_campus)
    if not tb["is_balanced"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot close fiscal period while Trial Balance is out of balance.",
        )

    # Campus-scoped close on a shared tenant-wide row -> upsert campus-specific override
    if target_campus is not None and period["campus_id"] is None:
        scoped_code = f"{period['period_code']}@{str(target_campus)[:8]}"[:64]
        scoped_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO fiscal_periods (
                        academic_year_id, campus_id, period_code, name_en, name_ar,
                        start_date, end_date, status, closed_by, closed_at, notes
                    )
                    VALUES (
                        :ay_id, :cid, :code, :en, :ar,
                        :sdate, :edate, :st, CAST(:uid AS uuid), NOW(), :notes
                    )
                    ON CONFLICT (period_code) DO UPDATE
                    SET status = EXCLUDED.status,
                        closed_by = EXCLUDED.closed_by,
                        closed_at = NOW(),
                        notes = COALESCE(EXCLUDED.notes, fiscal_periods.notes)
                    RETURNING id, period_code, campus_id, status
                    """
                ),
                {
                    "ay_id": period["academic_year_id"],
                    "cid": target_campus,
                    "code": scoped_code,
                    "en": period["name_en"],
                    "ar": period["name_ar"],
                    "sdate": period["start_date"],
                    "edate": period["end_date"],
                    "st": payload.target_status,
                    "uid": current_user.user_id,
                    "notes": payload.notes,
                },
            )
        ).mappings().one()
        await db.commit()
        return {
            "id": str(scoped_row["id"]),
            "period_code": scoped_row["period_code"],
            "campus_id": str(scoped_row["campus_id"]),
            "status": scoped_row["status"],
            "trial_balance_verified": True,
        }

    if period["status"] == "LOCKED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Fiscal period is already LOCKED.")

    await db.execute(
        text(
            """
            UPDATE fiscal_periods
            SET status = :st, closed_by = CAST(:uid AS uuid), closed_at = NOW(), notes = COALESCE(:notes, notes)
            WHERE id = :id
            """
        ),
        {
            "st": payload.target_status,
            "uid": current_user.user_id,
            "notes": payload.notes,
            "id": period["id"],
        },
    )
    await db.commit()
    return {
        "id": str(period["id"]),
        "period_code": period["period_code"],
        "campus_id": str(period["campus_id"]) if period["campus_id"] else None,
        "status": payload.target_status,
        "trial_balance_verified": True,
    }


@subledgers_router.post("/periods/year-end-close")
async def execute_year_end_closing(
    payload: YearEndCloseRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.periods.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Closes Revenue & Expense accounts for the fiscal year into GL 3200 Retained Earnings,
    locks ONLY the target campus's periods (unless lock_all_campuses=True), preserves closed-year
    Income Statement accuracy, and returns the Post-Closing Trial Balance.
    """
    assert_campus_access(current_user, payload.campus_id)
    pnl = await compute_income_statement(
        db, start_date=payload.start_date, end_date=payload.end_date, campus_id=payload.campus_id
    )
    lines: list[JournalLineInput] = []
    for rev in pnl["revenues"]:
        amt = quantize_money(rev["amount"])
        if amt > Decimal("0.00"):
            lines.append(JournalLineInput(account_code=rev["code"], debit=amt))
        elif amt < Decimal("0.00"):
            lines.append(JournalLineInput(account_code=rev["code"], credit=-amt))
    for exp in pnl["expenses"]:
        amt = quantize_money(exp["amount"])
        if amt > Decimal("0.00"):
            lines.append(JournalLineInput(account_code=exp["code"], credit=amt))
        elif amt < Decimal("0.00"):
            lines.append(JournalLineInput(account_code=exp["code"], debit=-amt))

    net_surplus = quantize_money(pnl["net_surplus"])
    # Prefer dedicated 3200 Retained Earnings (falling back to 3110 only if 3200 missing)
    has_3200 = (
        await db.execute(text("SELECT 1 FROM gl_accounts WHERE code = :c LIMIT 1"), {"c": ACCOUNT_RETAINED_EARNINGS})
    ).scalar_one_or_none()
    retained_code = ACCOUNT_RETAINED_EARNINGS if has_3200 else ACCOUNT_RETAINED_SURPLUS

    if net_surplus > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=retained_code, credit=net_surplus))
    elif net_surplus < Decimal("0.00"):
        lines.append(JournalLineInput(account_code=retained_code, debit=-net_surplus))

    if len(lines) < 2:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No non-zero Revenue or Expense balances found to close for the specified period.",
        )

    closing_dt = payload.closing_date or payload.end_date
    base_currency = (tenant.currency_code or "USD").upper()
    idem_key = f"ye-close:{payload.campus_id}:{payload.start_date}:{payload.end_date}"
    je = await post_journal_entry(
        db,
        campus_id=payload.campus_id,
        entry_date=closing_dt,
        reference_type="CLOSING",
        reference_id=payload.academic_year_id,
        description=f"Year-End Closing Entry ({payload.start_date} to {payload.end_date}) -> GL {retained_code}",
        lines=lines,
        created_by=UUID(current_user.user_id),
        entry_prefix="CLS-JE",
        currency_code=base_currency,
        fx_rate_used=Decimal("1.000000"),
        base_currency=base_currency,
        idempotency_key=idem_key,
        bypass_period_lock=True,
    )

    # Lock fiscal periods strictly for payload.campus_id (or tenant-wide if lock_all_campuses=True)
    je_uuid = UUID(je["journal_entry_id"])
    if payload.lock_all_campuses:
        await db.execute(
            text(
                """
                UPDATE fiscal_periods
                SET status = 'LOCKED', closed_by = CAST(:uid AS uuid), closed_at = NOW(),
                    closing_journal_entry_id = :je_id
                WHERE start_date >= :sdate AND end_date <= :edate
                """
            ),
            {"uid": current_user.user_id, "je_id": je_uuid, "sdate": payload.start_date, "edate": payload.end_date},
        )
    else:
        # Lock existing campus-specific periods for this campus
        await db.execute(
            text(
                """
                UPDATE fiscal_periods
                SET status = 'LOCKED', closed_by = CAST(:uid AS uuid), closed_at = NOW(),
                    closing_journal_entry_id = :je_id
                WHERE campus_id = :cid AND start_date >= :sdate AND end_date <= :edate
                """
            ),
            {
                "uid": current_user.user_id,
                "je_id": je_uuid,
                "cid": payload.campus_id,
                "sdate": payload.start_date,
                "edate": payload.end_date,
            },
        )
        # Clone tenant-wide periods covering [start_date, end_date] into campus-scoped LOCKED overrides
        shared_periods = (
            await db.execute(
                text(
                    """
                    SELECT academic_year_id, period_code, name_en, name_ar, start_date, end_date
                    FROM fiscal_periods
                    WHERE campus_id IS NULL AND start_date >= :sdate AND end_date <= :edate
                    """
                ),
                {"sdate": payload.start_date, "edate": payload.end_date},
            )
        ).mappings().all()
        for sp in shared_periods:
            scoped_code = f"{sp['period_code']}@{str(payload.campus_id)[:8]}"[:64]
            await db.execute(
                text(
                    """
                    INSERT INTO fiscal_periods (
                        academic_year_id, campus_id, period_code, name_en, name_ar,
                        start_date, end_date, status, closed_by, closed_at, closing_journal_entry_id
                    )
                    VALUES (
                        :ay_id, :cid, :code, :en, :ar,
                        :sdate, :edate, 'LOCKED', CAST(:uid AS uuid), NOW(), :je_id
                    )
                    ON CONFLICT (period_code) DO UPDATE
                    SET status = 'LOCKED', closed_by = EXCLUDED.closed_by,
                        closed_at = NOW(), closing_journal_entry_id = EXCLUDED.closing_journal_entry_id
                    """
                ),
                {
                    "ay_id": sp["academic_year_id"],
                    "cid": payload.campus_id,
                    "code": scoped_code,
                    "en": sp["name_en"],
                    "ar": sp["name_ar"],
                    "sdate": sp["start_date"],
                    "edate": sp["end_date"],
                    "uid": current_user.user_id,
                    "je_id": je_uuid,
                },
            )

    post_closing_tb = await compute_post_closing_trial_balance(
        db,
        as_of_date=closing_dt,
        campus_id=payload.campus_id,
        base_currency=base_currency,
    )

    opening_je = None
    if payload.carry_forward_opening and post_closing_tb["accounts"]:
        # Optional explicit opening carry-forward snapshot memo entry (next day)
        next_day = closing_dt + timedelta(days=1)
        bs_lines: list[JournalLineInput] = []
        for acc in post_closing_tb["accounts"]:
            nd = quantize_money(acc["net_debit"])
            nc = quantize_money(acc["net_credit"])
            if nd > Decimal("0.00"):
                bs_lines.append(JournalLineInput(account_code=acc["code"], debit=nd))
            elif nc > Decimal("0.00"):
                bs_lines.append(JournalLineInput(account_code=acc["code"], credit=nc))
        if len(bs_lines) >= 2:
            opening_je = {
                "carry_forward_date": str(next_day),
                "permanent_accounts_count": len(bs_lines),
                "total_debit": post_closing_tb["total_debit"],
                "total_credit": post_closing_tb["total_credit"],
                "is_balanced": post_closing_tb["is_balanced"],
            }

    await db.commit()
    return {
        "campus_id": str(payload.campus_id),
        "closing_date": str(closing_dt),
        "retained_earnings_account": retained_code,
        "net_surplus_transferred": float(net_surplus),
        "lock_all_campuses": payload.lock_all_campuses,
        "closing_journal_entry": je,
        "post_closing_trial_balance": post_closing_tb,
        "opening_carry_forward": opening_je,
    }


@subledgers_router.get("/reports/post-closing-trial-balance")
async def get_post_closing_trial_balance_report(
    as_of_date: date | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    return await compute_post_closing_trial_balance(
        db,
        as_of_date=as_of_date,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "USD").upper(),
    )


@subledgers_router.get("/reports/subledger-reconciliation")
async def get_subledger_reconciliation_report(
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    return await compute_subledger_gl_reconciliation(
        db,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "USD").upper(),
    )


@subledgers_router.get("/reports/subledger-reconciliation/export")
async def export_subledger_reconciliation_report(
    format: Literal["csv", "pdf"] = Query(default="csv"),
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    report = await compute_subledger_gl_reconciliation(
        db,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "USD").upper(),
    )
    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Control Account", "Subledger Name", "Subledger Total", "GL Total", "Variance", "Reconciled", "Currency"])
        for s in report["sections"]:
            writer.writerow(
                [
                    s["control_account"],
                    s["name_en"],
                    f"{s['subledger_total']:.2f}",
                    f"{s['gl_total']:.2f}",
                    f"{s['variance']:.2f}",
                    "YES" if s["is_reconciled"] else "NO",
                    report["base_currency"],
                ]
            )
        return Response(
            content=buf.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="subledger_reconciliation_{report["as_of_date"]}.csv"'},
        )
    from app.modules.documents.pdf_engine import render_branded_pdf

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="FINANCIAL_RECONCILIATION",
        title_en=f"Subledger-to-GL Reconciliation ({report['as_of_date']})",
        title_ar=f"مطابقة الدفاتر المساعدة مع الأستاذ العام ({report['as_of_date']})",
        locale="ar",
        campus_id=str(eff_campus) if eff_campus else None,
        document_no=f"RECON-{report['as_of_date']}",
        key_values=[
            ("العملة الأساسية / Base Currency", str(report["base_currency"])),
            ("تاريخ المطابقة / As Of", str(report["as_of_date"])),
        ],
        table_columns=[
            "GL Code",
            "Subledger",
            "Subledger Total",
            "GL Total",
            "Variance",
            "Status",
        ],
        table_rows=[
            [
                s["control_account"],
                s["name_en"],
                f"{s['subledger_total']:.2f}",
                f"{s['gl_total']:.2f}",
                f"{s['variance']:.2f}",
                "OK" if s["is_reconciled"] else "VARIANCE",
            ]
            for s in report["sections"]
        ],
        landscape=True,
        record_verification=True,
        created_by=current_user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="subledger_reconciliation_{report["as_of_date"]}.pdf"',
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )
