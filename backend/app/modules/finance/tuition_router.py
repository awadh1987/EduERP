"""Phase 1 Tuition Pricing, Multi-Part Installments, AR Lifecycle & IFRS 15 Revenue Recognition Router.

Provides complete bilingual (AR/EN), Decimal-exact, double-entry GL-integrated workflows:
  1. Per-Grade Fee Structures CRUD (itemized components, GL revenue mapping, deferral settings)
  2. Multi-Part Installment Plan Templates CRUD (ANNUAL, SEMESTER, TERMLY, QUARTERLY, MONTHLY, CUSTOM)
  3. Per-Student Tuition Assignment (Single & Bulk by Grade/Section) with scholarships/sibling/custom
     discounts (IFRS 15 Contra-Revenue 4190), deferred revenue posting (DR 1200 / CR 2100),
     and penny-exact multi-part installment schedule generation
  4. Installment Amendment (EXTEND_DUE_DATE, SPLIT, MERGE) on unpaid installments with audit trail
  5. Installment-Aware Collection, Partial Payments, FIFO Auto-Allocation & Overpayment Advances (2320)
  6. Credit Notes, Student Refunds & Configurable Late Fee Accrual
  7. IFRS 15 Monthly Tuition Revenue Recognition (Dry-Run Preview + Idempotent Batch Run:
     DR 2100 + DR 4190 / CR 4100) + Celery periodic task helper
  8. Student Account Statement (كشف حساب الطالب) & AR Aging Export (CSV / Printable HTML-PDF)
  9. Parent/Student Portal Schedule & Per-Installment Bank Transfer endpoints
"""
from __future__ import annotations

import calendar
import csv
import io
import json
import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import (
    get_sector_institution_policy,
    resolve_invoice_funding_source,
)
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    has_permission,
    require_permission,
    resolve_campus_scope,
)
from app.core.state_machines import validate_invoice_transition
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.finance.gl_service import (
    ACCOUNT_MAIN_CASH,
    ACCOUNT_ONLINE_CLEARING,
    ACCOUNT_TUITION_RECEIVABLE,
    ACCOUNT_TUITION_REVENUE,
    ACCOUNT_UNALLOCATED_RECEIPTS,
    ACCOUNT_UNEARNED_TUITION,
    JournalLineInput,
    PAYMENT_METHOD_ASSET_ACCOUNT,
    compute_ar_aging,
    compute_base_currency_amount,
    post_credit_note_journal,
    post_invoice_journal,
    post_journal_entry,
    post_late_fee_journal,
    post_receipt_journal,
    post_student_refund_journal,
    post_tuition_revenue_recognition_journal,
    quantize_fx,
    quantize_money,
    resolve_locked_fx_rate,
)
from app.modules.finance.router import _calculate_discount_for_student

logger = logging.getLogger(__name__)

tuition_router = APIRouter(
    prefix="/api/v1/finance/tuition",
    tags=["Finance — Tuition Pricing, Installments & IFRS 15"],
)

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _neutralize_csv_cell(value: Any) -> str:
    s = "" if value is None else str(value)
    if s and s[0] in FORMULA_PREFIXES:
        return "'" + s
    return s


def _month_bounds(period_month: str) -> tuple[date, date]:
    year_s, month_s = period_month.split("-")
    y, m = int(year_s), int(month_s)
    last_day = calendar.monthrange(y, m)[1]
    return date(y, m, 1), date(y, m, last_day)


def _add_months(d: date, months: int) -> date:
    m0 = d.month - 1 + months
    y = d.year + m0 // 12
    m = m0 % 12 + 1
    day = min(d.day, calendar.monthrange(y, m)[1])
    return date(y, m, day)


def build_preset_schedule_spec(
    plan_type: str,
    parts_count: int | None = None,
) -> list[dict[str, Any]]:
    """Generates a deterministic, 100.00%-summing installment template specification."""
    pt = plan_type.upper()
    if pt == "ANNUAL":
        return [{"part_no": 1, "label_en": "Annual Tuition", "label_ar": "الرسوم السنوية الكاملة", "percentage": 100.0, "offset_days": 0}]
    if pt == "SEMESTER":
        return [
            {"part_no": 1, "label_en": "Semester 1", "label_ar": "الفصل الدراسي الأول", "percentage": 50.0, "offset_days": 0},
            {"part_no": 2, "label_en": "Semester 2", "label_ar": "الفصل الدراسي الثاني", "percentage": 50.0, "offset_days": 150},
        ]
    if pt == "TERMLY":
        return [
            {"part_no": 1, "label_en": "Term 1 Installment", "label_ar": "قسط الفصل الأول", "percentage": 40.0, "offset_days": 0},
            {"part_no": 2, "label_en": "Term 2 Installment", "label_ar": "قسط الفصل الثاني", "percentage": 30.0, "offset_days": 90},
            {"part_no": 3, "label_en": "Term 3 Installment", "label_ar": "قسط الفصل الثالث", "percentage": 30.0, "offset_days": 180},
        ]
    if pt == "QUARTERLY":
        return [
            {"part_no": i, "label_en": f"Quarter {i}", "label_ar": f"الربع {i}", "percentage": 25.0, "offset_days": 75 * (i - 1)}
            for i in range(1, 5)
        ]
    count = max(1, min(24, int(parts_count or 10)))
    base_pct = quantize_money(Decimal("100.00") / Decimal(count))
    running = Decimal("0.00")
    out: list[dict[str, Any]] = []
    for i in range(1, count + 1):
        pct = quantize_money(Decimal("100.00") - running) if i == count else base_pct
        running += pct
        out.append(
            {
                "part_no": i,
                "label_en": f"Installment {i} of {count}",
                "label_ar": f"القسط {i} من {count}",
                "percentage": float(pct),
                "offset_days": 30 * (i - 1),
            }
        )
    return out


def allocate_installment_amounts(
    net_amount: Decimal,
    schedule_spec: list[dict[str, Any]],
    first_due_date: date,
) -> list[dict[str, Any]]:
    """Splits ``net_amount`` across installment parts with penny-exact remainder absorption."""
    net = quantize_money(net_amount)
    if net <= Decimal("0.00"):
        return []
    if not schedule_spec:
        schedule_spec = build_preset_schedule_spec("ANNUAL")

    total_allocated = Decimal("0.00")
    parts: list[dict[str, Any]] = []
    n = len(schedule_spec)
    for idx, spec in enumerate(schedule_spec, start=1):
        if idx == n:
            amt = quantize_money(net - total_allocated)
        elif spec.get("fixed_amount") is not None:
            amt = min(quantize_money(spec["fixed_amount"]), quantize_money(net - total_allocated))
        else:
            pct = quantize_money(spec.get("percentage", Decimal("100.00") / Decimal(n)))
            amt = quantize_money(net * pct / Decimal("100.00"))
        if amt <= Decimal("0.00"):
            continue
        total_allocated += amt
        raw_due = spec.get("due_date")
        if raw_due:
            due = date.fromisoformat(str(raw_due)[:10])
        else:
            offset = int(spec.get("offset_days", 30 * (idx - 1)))
            due = first_due_date + timedelta(days=offset)
        parts.append(
            {
                "installment_no": idx,
                "label_en": str(spec.get("label_en") or f"Installment {idx}"),
                "label_ar": str(spec.get("label_ar") or f"القسط {idx}"),
                "due_date": due,
                "amount": amt,
            }
        )
    # Guarantee exact sum even if last part had rounding drift
    diff = quantize_money(net - sum((p["amount"] for p in parts), Decimal("0.00")))
    if parts and diff != Decimal("0.00"):
        parts[-1]["amount"] = quantize_money(parts[-1]["amount"] + diff)
    return parts


def compute_monthly_revrec_slice(
    *,
    gross_total: Decimal,
    discount_total: Decimal,
    net_total: Decimal,
    recognition_months: int,
    already_recognized_gross: Decimal,
    already_recognized_discount: Decimal,
    already_recognized_net: Decimal,
    already_recognized_count: int,
) -> tuple[Decimal, Decimal, Decimal]:
    """Computes penny-exact monthly IFRS 15 recognition slice (gross, discount, net).

    The final period absorbs any rounding remainder so cumulative recognized == invoice exact totals.
    """
    gross = quantize_money(gross_total)
    disc = quantize_money(discount_total)
    net = quantize_money(net_total)
    months = max(1, int(recognition_months))

    rem_gross = max(Decimal("0.00"), quantize_money(gross - already_recognized_gross))
    rem_disc = max(Decimal("0.00"), quantize_money(disc - already_recognized_discount))
    rem_net = max(Decimal("0.00"), quantize_money(net - already_recognized_net))
    if rem_gross <= Decimal("0.00") and rem_net <= Decimal("0.00"):
        return Decimal("0.00"), Decimal("0.00"), Decimal("0.00")

    if already_recognized_count + 1 >= months:
        # Final month catch-up absorbs rounding remainder cleanly
        net_slice = rem_net
        disc_slice = rem_disc
        gross_slice = quantize_money(net_slice + disc_slice)
        return gross_slice, disc_slice, net_slice

    net_slice = min(rem_net, quantize_money(net / Decimal(months)))
    disc_slice = min(rem_disc, quantize_money(disc / Decimal(months)))
    gross_slice = quantize_money(net_slice + disc_slice)
    return gross_slice, disc_slice, net_slice


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class GradeFeeStructureCreate(BaseModel):
    campus_id: UUID
    academic_year_id: UUID
    program_grade_id: UUID | None = None
    fee_category: Literal[
        "TUITION",
        "REGISTRATION",
        "BOOKS",
        "UNIFORM",
        "TRANSPORT",
        "ACTIVITY",
        "MINISTRY_CAPITATION",
    ]
    name_en: str = Field(..., min_length=2, max_length=150)
    name_ar: str = Field(..., min_length=2, max_length=150)
    description_en: str | None = Field(default=None, max_length=400)
    description_ar: str | None = Field(default=None, max_length=400)
    amount: Decimal = Field(..., ge=Decimal("0.00"))
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    revenue_account_code: str | None = Field(default=None, max_length=30)
    is_mandatory: bool = True
    is_deferred_revenue: bool | None = None
    recognition_months: int = Field(default=10, ge=1, le=24)


class GradeFeeStructurePatch(BaseModel):
    program_grade_id: UUID | None = None
    fee_category: Literal[
        "TUITION",
        "REGISTRATION",
        "BOOKS",
        "UNIFORM",
        "TRANSPORT",
        "ACTIVITY",
        "MINISTRY_CAPITATION",
    ] | None = None
    name_en: str | None = Field(default=None, min_length=2, max_length=150)
    name_ar: str | None = Field(default=None, min_length=2, max_length=150)
    description_en: str | None = None
    description_ar: str | None = None
    amount: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    revenue_account_code: str | None = Field(default=None, max_length=30)
    is_mandatory: bool | None = None
    is_deferred_revenue: bool | None = None
    recognition_months: int | None = Field(default=None, ge=1, le=24)
    is_active: bool | None = None


class InstallmentPartSpec(BaseModel):
    part_no: int | None = Field(default=None, ge=1, le=24)
    label_en: str = Field(..., min_length=2, max_length=120)
    label_ar: str = Field(..., min_length=2, max_length=120)
    percentage: Decimal | None = Field(default=None, gt=Decimal("0.00"), le=Decimal("100.00"))
    fixed_amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    offset_days: int = Field(default=0, ge=0, le=730)
    due_date: date | None = None


class InstallmentPlanTemplateCreate(BaseModel):
    campus_id: UUID
    academic_year_id: UUID
    code: str = Field(..., min_length=2, max_length=40)
    name_en: str = Field(..., min_length=2, max_length=160)
    name_ar: str = Field(..., min_length=2, max_length=160)
    plan_type: Literal["ANNUAL", "SEMESTER", "TERMLY", "QUARTERLY", "MONTHLY", "CUSTOM"]
    parts_count: int | None = Field(default=None, ge=1, le=24)
    late_fee_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    late_fee_grace_days: int = Field(default=7, ge=0, le=90)
    schedule_spec: list[InstallmentPartSpec] | None = None
    is_default: bool = False


class InstallmentPlanTemplatePatch(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=160)
    name_ar: str | None = Field(default=None, min_length=2, max_length=160)
    late_fee_amount: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    late_fee_grace_days: int | None = Field(default=None, ge=0, le=90)
    schedule_spec: list[InstallmentPartSpec] | None = None
    is_default: bool | None = None
    is_active: bool | None = None


class CustomLineOverride(BaseModel):
    fee_structure_id: UUID | None = None
    fee_category: str = "TUITION"
    description_en: str = Field(..., min_length=2, max_length=200)
    description_ar: str = Field(..., min_length=2, max_length=200)
    quantity: Decimal = Field(default=Decimal("1.00"), gt=Decimal("0"))
    unit_amount: Decimal = Field(..., ge=Decimal("0.00"))
    revenue_gl_code: str = Field(default=ACCOUNT_TUITION_REVENUE, max_length=30)
    is_deferred_revenue: bool = True


class StudentTuitionAssignRequest(BaseModel):
    student_id: UUID
    campus_id: UUID
    academic_year_id: UUID
    program_grade_id: UUID | None = None
    fee_structure_ids: list[UUID] | None = None
    custom_lines: list[CustomLineOverride] | None = None
    installment_plan_id: UUID | None = None
    custom_schedule: list[InstallmentPartSpec] | None = None
    scholarship_grant_id: UUID | None = None
    auto_apply_sibling_discount: bool = True
    custom_discount_mode: Literal["PERCENT", "FIXED"] | None = None
    custom_discount_value: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    discount_reason: str | None = Field(default=None, max_length=300)
    first_due_date: date | None = None
    service_start_date: date | None = None
    service_end_date: date | None = None
    recognition_months: int = Field(default=10, ge=1, le=24)
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))
    entry_date: date | None = None
    notes: str | None = Field(default=None, max_length=500)
    idempotency_key: str | None = Field(default=None, max_length=64)


class BulkGradeTuitionAssignRequest(BaseModel):
    campus_id: UUID
    academic_year_id: UUID
    program_grade_id: UUID
    section_id: UUID | None = None
    fee_structure_ids: list[UUID] | None = None
    installment_plan_id: UUID | None = None
    auto_apply_sibling_discount: bool = True
    first_due_date: date | None = None
    service_start_date: date | None = None
    service_end_date: date | None = None
    recognition_months: int = Field(default=10, ge=1, le=24)
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    entry_date: date | None = None


class InstallmentAmendRequest(BaseModel):
    action: Literal["EXTEND_DUE_DATE", "SPLIT", "MERGE"]
    new_due_date: date | None = None
    split_parts: list[dict[str, Any]] | None = None
    merge_with_installment_id: UUID | None = None
    reason: str = Field(..., min_length=3, max_length=400)


class InstallmentPaymentCollectRequest(BaseModel):
    student_id: UUID
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    payment_method: Literal["CASH", "BANK_TRANSFER", "CHEQUE", "ONLINE_GATEWAY", "MOBILE_WALLET"] = "CASH"
    invoice_id: UUID | None = None
    installment_id: UUID | None = None
    auto_allocate_fifo: bool = True
    external_reference: str | None = Field(default=None, max_length=150)
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))
    payment_date: date | None = None
    idempotency_key: str | None = Field(default=None, max_length=64)


class CreditNoteCreateRequest(BaseModel):
    invoice_id: UUID
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    issue_date: date | None = None
    reason: str = Field(..., min_length=4, max_length=400)
    idempotency_key: str | None = Field(default=None, max_length=160)


class StudentRefundCreateRequest(BaseModel):
    student_id: UUID
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    invoice_id: UUID | None = None
    credit_note_id: UUID | None = None
    refund_method: Literal["CASH", "BANK_TRANSFER", "CHEQUE", "ONLINE_GATEWAY"] = "BANK_TRANSFER"
    external_reference: str | None = Field(default=None, max_length=150)
    refund_date: date | None = None
    reason: str = Field(..., min_length=4, max_length=400)
    idempotency_key: str | None = Field(default=None, max_length=160)


class LateFeeApplyRequest(BaseModel):
    campus_id: UUID
    as_of_date: date | None = None
    late_fee_amount: Decimal = Field(..., gt=Decimal("0.00"))
    grace_days: int = Field(default=7, ge=0, le=90)


class RevenueRecognitionRunRequest(BaseModel):
    campus_id: UUID
    period_month: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    academic_year_id: UUID | None = None
    run_date: date | None = None
    dry_run: bool = False


class PortalInstallmentBankTransferRequest(BaseModel):
    invoice_id: UUID
    installment_id: UUID | None = None
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    external_reference: str = Field(..., min_length=2, max_length=120)
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    proof_attachment_url: str | None = Field(default=None, max_length=500)


# ------------------------------------------------------------------
# 1. Per-Grade Fee Structures CRUD
# ------------------------------------------------------------------
@tuition_router.get("/fee-structures")
async def list_grade_fee_structures(
    campus_id: UUID | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    program_grade_id: UUID | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("fs.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("fs.campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if academic_year_id is not None:
        conds.append("fs.academic_year_id = :ay_id")
        params["ay_id"] = academic_year_id
    if program_grade_id is not None:
        conds.append("fs.program_grade_id = :pg_id")
        params["pg_id"] = program_grade_id
    if not include_inactive:
        conds.append("COALESCE(fs.is_active, TRUE) = TRUE")

    rows = (
        await db.execute(
            text(
                f"""
                SELECT fs.id::text AS id, fs.campus_id::text AS campus_id,
                       fs.academic_year_id::text AS academic_year_id,
                       fs.program_grade_id::text AS program_grade_id,
                       pg.code AS grade_code, pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       fs.fee_category, fs.name_en, fs.name_ar,
                       fs.description_en, fs.description_ar,
                       fs.amount, COALESCE(fs.currency_code, 'USD') AS currency_code,
                       fs.is_mandatory, COALESCE(fs.is_deferred_revenue, TRUE) AS is_deferred_revenue,
                       COALESCE(fs.recognition_months, 10) AS recognition_months,
                       COALESCE(fs.is_active, TRUE) AS is_active,
                       COALESCE(ga.code, '4100') AS revenue_account_code
                FROM fee_structures fs
                LEFT JOIN programs_or_grades pg ON pg.id = fs.program_grade_id
                LEFT JOIN gl_accounts ga ON ga.id = fs.revenue_account_id
                WHERE {' AND '.join(conds)}
                ORDER BY pg.sequence_order NULLS LAST, fs.fee_category ASC, fs.created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            **dict(r),
            "amount": float(quantize_money(r["amount"])),
        }
        for r in rows
    ]


@tuition_router.post("/fee-structures", status_code=status.HTTP_201_CREATED)
async def create_grade_fee_structure(
    payload: GradeFeeStructureCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    if tenant.institution_sector == "PUBLIC" and payload.fee_category == "TUITION" and payload.amount > Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Public/Government schools enforce zero-tuition defaults; use MINISTRY_CAPITATION or ACTIVITY.",
        )

    default_gl = (
        "4200" if payload.fee_category == "TRANSPORT"
        else "4300" if payload.fee_category in ("BOOKS", "UNIFORM")
        else "4400" if payload.fee_category == "MINISTRY_CAPITATION"
        else "4100"
    )
    rev_code = (payload.revenue_account_code or default_gl).strip()
    rev_id = (
        await db.execute(
            text(
                "SELECT id FROM gl_accounts WHERE code = :code AND account_type = 'REVENUE' AND is_active = TRUE AND COALESCE(allow_posting, TRUE) = TRUE"
            ),
            {"code": rev_code},
        )
    ).scalar_one_or_none()
    if rev_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Postable REVENUE GL account '{rev_code}' not found.",
        )

    is_deferred = (
        payload.is_deferred_revenue
        if payload.is_deferred_revenue is not None
        else (payload.fee_category == "TUITION")
    )
    row = (
        await db.execute(
            text(
                """
                INSERT INTO fee_structures (
                    campus_id, academic_year_id, program_grade_id, fee_category,
                    name_en, name_ar, description_en, description_ar,
                    amount, currency_code, revenue_account_id, is_mandatory,
                    is_deferred_revenue, recognition_months, is_active
                )
                VALUES (
                    :cid, :ay_id, :pg_id, :cat,
                    :en, :ar, :den, :dar,
                    :amt, :cur, :rev_id, :mand,
                    :deferred, :rec_m, TRUE
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          academic_year_id::text AS academic_year_id,
                          program_grade_id::text AS program_grade_id,
                          fee_category, name_en, name_ar, amount, currency_code,
                          is_mandatory, is_deferred_revenue, recognition_months, is_active
                """
            ),
            {
                "cid": payload.campus_id,
                "ay_id": payload.academic_year_id,
                "pg_id": payload.program_grade_id,
                "cat": payload.fee_category,
                "en": payload.name_en.strip(),
                "ar": payload.name_ar.strip(),
                "den": payload.description_en,
                "dar": payload.description_ar,
                "amt": quantize_money(payload.amount),
                "cur": payload.currency_code.upper(),
                "rev_id": rev_id,
                "mand": payload.is_mandatory,
                "deferred": is_deferred,
                "rec_m": payload.recognition_months,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "amount": float(quantize_money(row["amount"])), "revenue_account_code": rev_code}


@tuition_router.patch("/fee-structures/{fee_id}")
async def update_grade_fee_structure(
    fee_id: UUID,
    payload: GradeFeeStructurePatch,
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(text("SELECT campus_id FROM fee_structures WHERE id = :id"), {"id": fee_id})
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Fee structure not found.")
    assert_campus_access(current_user, existing["campus_id"])

    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")

    sets: list[str] = []
    params: dict[str, Any] = {"fid": fee_id}
    if "revenue_account_code" in data:
        rev_code = str(data.pop("revenue_account_code")).strip()
        rev_id = (
            await db.execute(
                text("SELECT id FROM gl_accounts WHERE code = :c AND account_type = 'REVENUE' AND is_active = TRUE AND COALESCE(allow_posting, TRUE) = TRUE"),
                {"c": rev_code},
            )
        ).scalar_one_or_none()
        if rev_id is None:
            raise HTTPException(status_code=400, detail=f"Postable REVENUE GL account '{rev_code}' not found.")
        sets.append("revenue_account_id = :rev_id")
        params["rev_id"] = rev_id
    if "amount" in data:
        data["amount"] = quantize_money(data["amount"])
    if "currency_code" in data:
        data["currency_code"] = str(data["currency_code"]).upper()

    for k, v in data.items():
        sets.append(f"{k} = :{k}")
        params[k] = v
    sets.append("updated_at = NOW()")

    row = (
        await db.execute(
            text(
                f"""
                UPDATE fee_structures SET {', '.join(sets)}
                WHERE id = :fid
                RETURNING id::text AS id, program_grade_id::text AS program_grade_id,
                          fee_category, name_en, name_ar, amount, currency_code,
                          is_mandatory, is_deferred_revenue, recognition_months, is_active
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "amount": float(quantize_money(row["amount"]))}


@tuition_router.delete("/fee-structures/{fee_id}")
async def delete_grade_fee_structure(
    fee_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(text("SELECT campus_id FROM fee_structures WHERE id = :id"), {"id": fee_id})
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Fee structure not found.")
    assert_campus_access(current_user, existing["campus_id"])

    in_use = (
        await db.execute(
            text("SELECT COUNT(*) FROM student_invoice_lines WHERE fee_structure_id = :id"),
            {"id": fee_id},
        )
    ).scalar_one()
    if int(in_use or 0) > 0:
        await db.execute(
            text("UPDATE fee_structures SET is_active = FALSE, updated_at = NOW() WHERE id = :id"),
            {"id": fee_id},
        )
        await db.commit()
        return {"status": "deactivated", "fee_id": str(fee_id)}

    await db.execute(text("DELETE FROM fee_structures WHERE id = :id"), {"id": fee_id})
    await db.commit()
    return {"status": "deleted", "fee_id": str(fee_id)}


# ------------------------------------------------------------------
# 2. Multi-Part Installment Plan Templates CRUD
# ------------------------------------------------------------------
def _validate_and_serialize_spec(
    plan_type: str,
    parts_count: int | None,
    schedule_spec: list[InstallmentPartSpec] | None,
) -> tuple[list[dict[str, Any]], int]:
    if schedule_spec:
        spec_list: list[dict[str, Any]] = []
        pct_items = [p for p in schedule_spec if p.percentage is not None]
        if pct_items and len(pct_items) == len(schedule_spec):
            total_pct = sum((quantize_money(p.percentage) for p in pct_items), Decimal("0.00"))
            if total_pct != Decimal("100.00"):
                raise HTTPException(
                    status_code=422,
                    detail=f"Installment percentages must sum to 100.00% (got {total_pct}%).",
                )
        for idx, p in enumerate(schedule_spec, start=1):
            item: dict[str, Any] = {
                "part_no": p.part_no or idx,
                "label_en": p.label_en.strip(),
                "label_ar": p.label_ar.strip(),
                "offset_days": p.offset_days,
            }
            if p.percentage is not None:
                item["percentage"] = float(quantize_money(p.percentage))
            if p.fixed_amount is not None:
                item["fixed_amount"] = float(quantize_money(p.fixed_amount))
            if p.due_date is not None:
                item["due_date"] = str(p.due_date)
            spec_list.append(item)
        return spec_list, len(spec_list)
    preset = build_preset_schedule_spec(plan_type, parts_count)
    return preset, len(preset)


@tuition_router.get("/installment-plans")
async def list_installment_plan_templates(
    campus_id: UUID | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["is_active = TRUE"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if academic_year_id is not None:
        conds.append("academic_year_id = :ay_id")
        params["ay_id"] = academic_year_id

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, campus_id::text AS campus_id,
                       academic_year_id::text AS academic_year_id,
                       code, name_en, name_ar, plan_type, parts_count,
                       late_fee_amount, late_fee_grace_days, schedule_spec_json,
                       is_default, is_active
                FROM installment_plan_templates
                WHERE {' AND '.join(conds)}
                ORDER BY is_default DESC, parts_count ASC, code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "late_fee_amount": float(quantize_money(r["late_fee_amount"])),
            "schedule_spec": r["schedule_spec_json"],
        }
        for r in rows
    ]


@tuition_router.post("/installment-plans", status_code=status.HTTP_201_CREATED)
async def create_installment_plan_template(
    payload: InstallmentPlanTemplateCreate,
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    spec_list, parts_cnt = _validate_and_serialize_spec(
        payload.plan_type, payload.parts_count, payload.schedule_spec
    )
    row = (
        await db.execute(
            text(
                """
                INSERT INTO installment_plan_templates (
                    campus_id, academic_year_id, code, name_en, name_ar, plan_type,
                    parts_count, late_fee_amount, late_fee_grace_days,
                    schedule_spec_json, is_default, created_by
                )
                VALUES (
                    :cid, :ay_id, :code, :en, :ar, :ptype,
                    :pcnt, :late, :grace,
                    CAST(:spec AS jsonb), :is_def, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          academic_year_id::text AS academic_year_id,
                          code, name_en, name_ar, plan_type, parts_count,
                          late_fee_amount, late_fee_grace_days, schedule_spec_json,
                          is_default, is_active
                """
            ),
            {
                "cid": payload.campus_id,
                "ay_id": payload.academic_year_id,
                "code": payload.code.strip().upper(),
                "en": payload.name_en.strip(),
                "ar": payload.name_ar.strip(),
                "ptype": payload.plan_type,
                "pcnt": parts_cnt,
                "late": quantize_money(payload.late_fee_amount),
                "grace": payload.late_fee_grace_days,
                "spec": json.dumps(spec_list),
                "is_def": payload.is_default,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "late_fee_amount": float(quantize_money(row["late_fee_amount"])),
        "schedule_spec": row["schedule_spec_json"],
    }


@tuition_router.patch("/installment-plans/{plan_id}")
async def update_installment_plan_template(
    plan_id: UUID,
    payload: InstallmentPlanTemplatePatch,
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT campus_id, plan_type, parts_count FROM installment_plan_templates WHERE id = :id"),
            {"id": plan_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Installment plan template not found.")
    assert_campus_access(current_user, existing["campus_id"])

    sets: list[str] = []
    params: dict[str, Any] = {"pid": plan_id}
    if payload.name_en is not None:
        sets.append("name_en = :en")
        params["en"] = payload.name_en.strip()
    if payload.name_ar is not None:
        sets.append("name_ar = :ar")
        params["ar"] = payload.name_ar.strip()
    if payload.late_fee_amount is not None:
        sets.append("late_fee_amount = :late")
        params["late"] = quantize_money(payload.late_fee_amount)
    if payload.late_fee_grace_days is not None:
        sets.append("late_fee_grace_days = :grace")
        params["grace"] = payload.late_fee_grace_days
    if payload.schedule_spec is not None:
        spec_list, parts_cnt = _validate_and_serialize_spec(
            existing["plan_type"], len(payload.schedule_spec), payload.schedule_spec
        )
        sets.append("schedule_spec_json = CAST(:spec AS jsonb)")
        sets.append("parts_count = :pcnt")
        params["spec"] = json.dumps(spec_list)
        params["pcnt"] = parts_cnt
    if payload.is_default is not None:
        sets.append("is_default = :is_def")
        params["is_def"] = payload.is_default
    if payload.is_active is not None:
        sets.append("is_active = :is_act")
        params["is_act"] = payload.is_active
    if not sets:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets.append("updated_at = NOW()")

    row = (
        await db.execute(
            text(
                f"""
                UPDATE installment_plan_templates SET {', '.join(sets)}
                WHERE id = :pid
                RETURNING id::text AS id, code, name_en, name_ar, plan_type, parts_count,
                          late_fee_amount, late_fee_grace_days, schedule_spec_json, is_default, is_active
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "late_fee_amount": float(quantize_money(row["late_fee_amount"])),
        "schedule_spec": row["schedule_spec_json"],
    }


@tuition_router.delete("/installment-plans/{plan_id}")
async def delete_installment_plan_template(
    plan_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT campus_id FROM installment_plan_templates WHERE id = :id"),
            {"id": plan_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Installment plan template not found.")
    assert_campus_access(current_user, existing["campus_id"])
    await db.execute(
        text("UPDATE installment_plan_templates SET is_active = FALSE, updated_at = NOW() WHERE id = :id"),
        {"id": plan_id},
    )
    await db.commit()
    return {"status": "deactivated", "plan_id": str(plan_id)}


# ------------------------------------------------------------------
# 3. Per-Student Tuition Assignment (Single & Bulk) + Multi-Part Schedule
# ------------------------------------------------------------------
async def _assign_tuition_to_student_internal(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    current_user: AuthenticatedUser,
    payload: StudentTuitionAssignRequest,
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    base_currency = (tenant.currency_code or "USD").upper()
    tx_currency = (payload.currency_code or base_currency).upper()
    entry_dt = payload.entry_date or date.today()

    idem_key = (payload.idempotency_key or "").strip() or None
    if idem_key:
        existing_inv = (
            await db.execute(
                text(
                    "SELECT id::text AS id, invoice_no, gross_amount, discount_amount, net_amount, status FROM student_invoices WHERE idempotency_key = :k"
                ),
                {"k": idem_key},
            )
        ).mappings().first()
        if existing_inv:
            return {
                "idempotent_replay": True,
                "invoice_id": existing_inv["id"],
                "invoice_no": existing_inv["invoice_no"],
                "gross_amount": float(quantize_money(existing_inv["gross_amount"])),
                "discount_amount": float(quantize_money(existing_inv["discount_amount"])),
                "net_amount": float(quantize_money(existing_inv["net_amount"])),
                "status": existing_inv["status"],
            }

    # Resolve academic year dates for IFRS 15 service period
    ay = (
        await db.execute(
            text("SELECT start_date, end_date FROM academic_years WHERE id = :ay"),
            {"ay": payload.academic_year_id},
        )
    ).mappings().first()
    svc_start = payload.service_start_date or (ay["start_date"] if ay else date(entry_dt.year, 9, 1))
    svc_end = payload.service_end_date or (ay["end_date"] if ay else _add_months(svc_start, payload.recognition_months) - timedelta(days=1))
    first_due = payload.first_due_date or svc_start

    # Resolve itemized fee lines
    lines_to_insert: list[dict[str, Any]] = []
    if payload.custom_lines:
        for cl in payload.custom_lines:
            lt = quantize_money(cl.quantity * cl.unit_amount)
            lines_to_insert.append(
                {
                    "fee_structure_id": cl.fee_structure_id,
                    "fee_category": cl.fee_category,
                    "description_en": cl.description_en.strip(),
                    "description_ar": cl.description_ar.strip(),
                    "quantity": cl.quantity,
                    "unit_amount": quantize_money(cl.unit_amount),
                    "line_total": lt,
                    "revenue_gl_code": cl.revenue_gl_code.strip(),
                    "is_deferred_revenue": cl.is_deferred_revenue,
                }
            )
    else:
        fs_conds = [
            "fs.campus_id = :cid",
            "fs.academic_year_id = :ay_id",
            "COALESCE(fs.is_active, TRUE) = TRUE",
        ]
        fs_params: dict[str, Any] = {"cid": payload.campus_id, "ay_id": payload.academic_year_id}
        if payload.fee_structure_ids:
            fs_conds.append("fs.id = ANY(:fs_ids)")
            fs_params["fs_ids"] = payload.fee_structure_ids
        elif payload.program_grade_id is not None:
            fs_conds.append("(fs.program_grade_id = :pg_id OR fs.program_grade_id IS NULL)")
            fs_conds.append("fs.is_mandatory = TRUE")
            fs_params["pg_id"] = payload.program_grade_id
        else:
            fs_conds.append("fs.is_mandatory = TRUE")

        fs_rows = (
            await db.execute(
                text(
                    f"""
                    SELECT fs.id, fs.fee_category, fs.name_en, fs.name_ar, fs.amount,
                           COALESCE(fs.is_deferred_revenue, TRUE) AS is_deferred_revenue,
                           COALESCE(ga.code, '4100') AS revenue_gl_code
                    FROM fee_structures fs
                    LEFT JOIN gl_accounts ga ON ga.id = fs.revenue_account_id
                    WHERE {' AND '.join(fs_conds)}
                    """
                ),
                fs_params,
            )
        ).mappings().all()
        if not fs_rows:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No active fee structures matched this student/grade assignment.",
            )
        for fr in fs_rows:
            amt = quantize_money(fr["amount"])
            lines_to_insert.append(
                {
                    "fee_structure_id": fr["id"],
                    "fee_category": fr["fee_category"],
                    "description_en": fr["name_en"],
                    "description_ar": fr["name_ar"],
                    "quantity": Decimal("1.00"),
                    "unit_amount": amt,
                    "line_total": amt,
                    "revenue_gl_code": fr["revenue_gl_code"],
                    "is_deferred_revenue": bool(fr["is_deferred_revenue"]),
                }
            )

    gross_total = sum((ln["line_total"] for ln in lines_to_insert), Decimal("0.00"))
    deferred_gross = sum((ln["line_total"] for ln in lines_to_insert if ln["is_deferred_revenue"]), Decimal("0.00"))
    immediate_gross = quantize_money(gross_total - deferred_gross)

    # Compute scholarship / sibling / custom discount (IFRS 15 Contra-Revenue 4190)
    sch_disc, applied_grant_id = await _calculate_discount_for_student(
        db,
        student_id=payload.student_id,
        gross_amount=gross_total,
        scholarship_grant_id=payload.scholarship_grant_id,
        auto_apply_sibling_discount=payload.auto_apply_sibling_discount,
        institution_sector=tenant.institution_sector,
    )
    custom_disc = Decimal("0.00")
    if payload.custom_discount_mode == "PERCENT" and payload.custom_discount_value > Decimal("0.00"):
        pct = min(Decimal("100.00"), quantize_money(payload.custom_discount_value))
        custom_disc = quantize_money((gross_total - sch_disc) * pct / Decimal("100.00"))
    elif payload.custom_discount_mode == "FIXED" and payload.custom_discount_value > Decimal("0.00"):
        custom_disc = min(quantize_money(gross_total - sch_disc), quantize_money(payload.custom_discount_value))

    discount_total = min(gross_total, quantize_money(sch_disc + custom_disc))
    net_total = max(Decimal("0.00"), quantize_money(gross_total - discount_total))

    fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(
            db, base_currency=base_currency, quote_currency=tx_currency, as_of_date=entry_dt
        )
    )
    base_net = compute_base_currency_amount(
        net_total, currency_code=tx_currency, fx_rate_used=fx_rate, base_currency=base_currency
    )

    # Resolve installment schedule spec
    schedule_spec: list[dict[str, Any]] = []
    plan_id = payload.installment_plan_id
    if payload.custom_schedule:
        schedule_spec, _ = _validate_and_serialize_spec("CUSTOM", len(payload.custom_schedule), payload.custom_schedule)
    elif plan_id is not None:
        plan_row = (
            await db.execute(
                text("SELECT schedule_spec_json FROM installment_plan_templates WHERE id = :id"),
                {"id": plan_id},
            )
        ).mappings().first()
        if not plan_row:
            raise HTTPException(status_code=404, detail="Installment plan template not found.")
        schedule_spec = list(plan_row["schedule_spec_json"] or [])
    else:
        def_plan = (
            await db.execute(
                text(
                    """
                    SELECT id, schedule_spec_json FROM installment_plan_templates
                    WHERE campus_id = :cid AND is_active = TRUE
                    ORDER BY is_default DESC, created_at ASC LIMIT 1
                    """
                ),
                {"cid": payload.campus_id},
            )
        ).mappings().first()
        if def_plan:
            plan_id = def_plan["id"]
            schedule_spec = list(def_plan["schedule_spec_json"] or [])
        else:
            schedule_spec = build_preset_schedule_spec("ANNUAL")

    installments_plan = allocate_installment_amounts(net_total, schedule_spec, first_due)
    final_due_date = installments_plan[-1]["due_date"] if installments_plan else first_due

    effective_funding = resolve_invoice_funding_source(
        tenant.institution_sector,
        None,
        gross_amount=gross_total,
        fee_category="TUITION",
    )
    is_deferred_invoice = deferred_gross > Decimal("0.00")
    inv_no = f"TUI-{entry_dt.strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    inv_status = "PAID" if net_total == Decimal("0.00") else "ISSUED"

    inv_row = (
        await db.execute(
            text(
                """
                INSERT INTO student_invoices (
                    invoice_no, student_id, campus_id, academic_year_id,
                    funding_source, scholarship_grant_id, gross_amount,
                    discount_amount, net_amount, paid_amount, due_date,
                    currency_code, fx_rate_used, base_currency_amount,
                    status, idempotency_key,
                    service_start_date, service_end_date, recognition_months, deferred_revenue
                )
                VALUES (
                    :inv_no, :sid, :cid, :ay_id,
                    :funding, :grant_id, :gross,
                    :disc, :net, 0.00, :due_date,
                    :cur, :fx, :base_amt,
                    :st, :idem,
                    :svc_s, :svc_e, :rec_m, :def_rev
                )
                RETURNING id, invoice_no, status
                """
            ),
            {
                "inv_no": inv_no,
                "sid": payload.student_id,
                "cid": payload.campus_id,
                "ay_id": payload.academic_year_id,
                "funding": effective_funding,
                "grant_id": applied_grant_id,
                "gross": gross_total,
                "disc": discount_total,
                "net": net_total,
                "due_date": final_due_date,
                "cur": tx_currency,
                "fx": fx_rate,
                "base_amt": base_net,
                "st": inv_status,
                "idem": idem_key,
                "svc_s": svc_start,
                "svc_e": svc_end,
                "rec_m": payload.recognition_months,
                "def_rev": is_deferred_invoice,
            },
        )
    ).mappings().one()
    inv_id = inv_row["id"]

    # Insert itemized lines
    for ln in lines_to_insert:
        await db.execute(
            text(
                """
                INSERT INTO student_invoice_lines (
                    invoice_id, fee_structure_id, fee_category, description_en, description_ar,
                    quantity, unit_amount, line_total, revenue_gl_code, is_deferred_revenue
                )
                VALUES (
                    :iid, :fsid, :cat, :den, :dar,
                    :qty, :uamt, :ltot, :glc, :def_rev
                )
                """
            ),
            {
                "iid": inv_id,
                "fsid": ln["fee_structure_id"],
                "cat": ln["fee_category"],
                "den": ln["description_en"],
                "dar": ln["description_ar"],
                "qty": ln["quantity"],
                "uamt": ln["unit_amount"],
                "ltot": ln["line_total"],
                "glc": ln["revenue_gl_code"],
                "def_rev": ln["is_deferred_revenue"],
            },
        )

    # Insert multi-part student installments (sum strictly equals net_total)
    created_installments: list[dict[str, Any]] = []
    for part in installments_plan:
        inst = (
            await db.execute(
                text(
                    """
                    INSERT INTO student_installments (
                        invoice_id, student_id, campus_id, installment_no,
                        label_en, label_ar, due_date, amount, paid_amount, status
                    )
                    VALUES (
                        :iid, :sid, :cid, :no,
                        :len, :lar, :ddate, :amt, 0.00, 'UNPAID'
                    )
                    RETURNING id::text AS id, installment_no, label_en, label_ar, due_date, amount, paid_amount, status
                    """
                ),
                {
                    "iid": inv_id,
                    "sid": payload.student_id,
                    "cid": payload.campus_id,
                    "no": part["installment_no"],
                    "len": part["label_en"],
                    "lar": part["label_ar"],
                    "ddate": part["due_date"],
                    "amt": part["amount"],
                },
            )
        ).mappings().one()
        created_installments.append(
            {
                **dict(inst),
                "due_date": str(inst["due_date"]),
                "amount": float(quantize_money(inst["amount"])),
                "paid_amount": 0.0,
            }
        )

    # Insert assignment record
    assign_row = (
        await db.execute(
            text(
                """
                INSERT INTO student_tuition_assignments (
                    student_id, campus_id, academic_year_id, program_grade_id,
                    installment_plan_id, gross_amount, discount_amount, net_amount,
                    scholarship_grant_id, custom_discount_mode, custom_discount_value,
                    discount_reason, currency_code, fx_rate_used, base_currency_amount,
                    invoice_id, status, notes, created_by
                )
                VALUES (
                    :sid, :cid, :ay_id, :pg_id,
                    :plan_id, :gross, :disc, :net,
                    :grant_id, :cd_mode, :cd_val,
                    :d_reason, :cur, :fx, :base_amt,
                    :iid, 'ACTIVE', :notes, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id
                """
            ),
            {
                "sid": payload.student_id,
                "cid": payload.campus_id,
                "ay_id": payload.academic_year_id,
                "pg_id": payload.program_grade_id,
                "plan_id": plan_id,
                "gross": gross_total,
                "disc": discount_total,
                "net": net_total,
                "grant_id": applied_grant_id,
                "cd_mode": payload.custom_discount_mode,
                "cd_val": quantize_money(payload.custom_discount_value),
                "d_reason": payload.discount_reason,
                "cur": tx_currency,
                "fx": fx_rate,
                "base_amt": base_net,
                "iid": inv_id,
                "notes": payload.notes,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()

    # Post IFRS 15 GL entry:
    # - Deferred tuition lines -> DR 1200 / CR 2100 (net of discount allocated to deferred portion)
    # - Immediate non-deferred lines (books/uniforms) -> DR 1200 + DR 4190 / CR revenue_gl_code
    gl_entry = None
    if net_total > Decimal("0.00") or immediate_gross > Decimal("0.00"):
        if immediate_gross == Decimal("0.00"):
            gl_entry = await post_invoice_journal(
                db,
                campus_id=payload.campus_id,
                invoice_id=inv_id,
                invoice_no=inv_no,
                entry_date=entry_dt,
                funding_source=effective_funding,
                gross_amount=gross_total,
                discount_amount=discount_total,
                net_amount=net_total,
                created_by=current_user.user_id,
                currency_code=tx_currency,
                fx_rate_used=fx_rate,
                base_currency=base_currency,
                idempotency_key=f"tui-inv:{inv_id}",
                defer_revenue=True,
            )
        elif deferred_gross == Decimal("0.00"):
            first_rev = lines_to_insert[0]["revenue_gl_code"]
            gl_entry = await post_invoice_journal(
                db,
                campus_id=payload.campus_id,
                invoice_id=inv_id,
                invoice_no=inv_no,
                entry_date=entry_dt,
                funding_source=effective_funding,
                gross_amount=gross_total,
                discount_amount=discount_total,
                net_amount=net_total,
                revenue_account_code=first_rev,
                created_by=current_user.user_id,
                currency_code=tx_currency,
                fx_rate_used=fx_rate,
                base_currency=base_currency,
                idempotency_key=f"tui-inv:{inv_id}",
                defer_revenue=False,
            )
        else:
            # Mixed invoice (e.g., deferred tuition + immediate books): split cleanly in one balanced JE
            def_disc = quantize_money(discount_total * deferred_gross / gross_total) if gross_total > 0 else Decimal("0.00")
            imm_disc = quantize_money(discount_total - def_disc)
            def_net = max(Decimal("0.00"), quantize_money(deferred_gross - def_disc))
            jl_lines: list[JournalLineInput] = []
            if net_total > Decimal("0.00"):
                jl_lines.append(JournalLineInput(account_code=ACCOUNT_TUITION_RECEIVABLE, debit=net_total))
            if imm_disc > Decimal("0.00"):
                jl_lines.append(JournalLineInput(account_code="4190", debit=imm_disc))
            if def_net > Decimal("0.00"):
                jl_lines.append(JournalLineInput(account_code=ACCOUNT_UNEARNED_TUITION, credit=def_net))
            rev_buckets: dict[str, Decimal] = {}
            for ln in lines_to_insert:
                if not ln["is_deferred_revenue"] and ln["line_total"] > Decimal("0.00"):
                    code = ln["revenue_gl_code"]
                    rev_buckets[code] = rev_buckets.get(code, Decimal("0.00")) + ln["line_total"]
            for code, amt in sorted(rev_buckets.items()):
                jl_lines.append(JournalLineInput(account_code=code, credit=quantize_money(amt)))
            gl_entry = await post_journal_entry(
                db,
                campus_id=payload.campus_id,
                entry_date=entry_dt,
                reference_type="INVOICE",
                reference_id=inv_id,
                description=f"Mixed Tuition & Fees Invoice {inv_no} (IFRS 15 Deferred + Point-in-Time)",
                lines=jl_lines,
                created_by=current_user.user_id,
                entry_prefix="INV-JE",
                currency_code=tx_currency,
                fx_rate_used=fx_rate,
                base_currency=base_currency,
                idempotency_key=f"tui-inv:{inv_id}",
            )

    return {
        "idempotent_replay": False,
        "assignment_id": assign_row["id"],
        "invoice_id": str(inv_id),
        "invoice_no": inv_no,
        "student_id": str(payload.student_id),
        "gross_amount": float(gross_total),
        "discount_amount": float(discount_total),
        "net_amount": float(net_total),
        "currency_code": tx_currency,
        "fx_rate_used": float(fx_rate),
        "deferred_revenue": is_deferred_invoice,
        "service_start_date": str(svc_start),
        "service_end_date": str(svc_end),
        "recognition_months": payload.recognition_months,
        "installments": created_installments,
        "journal_entry": gl_entry,
    }


@tuition_router.post("/assignments", status_code=status.HTTP_201_CREATED)
async def assign_tuition_to_student(
    payload: StudentTuitionAssignRequest,
    idempotency_header: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if idempotency_header and not payload.idempotency_key:
        payload.idempotency_key = idempotency_header.strip()[:64]
    res = await _assign_tuition_to_student_internal(
        db, tenant=tenant, current_user=current_user, payload=payload
    )
    await db.commit()
    return res


@tuition_router.post("/assignments/bulk", status_code=status.HTTP_201_CREATED)
async def bulk_assign_tuition_by_grade(
    payload: BulkGradeTuitionAssignRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    enr_conds = [
        "se.campus_id = :cid",
        "se.academic_year_id = :ay_id",
        "se.program_grade_id = :pg_id",
        "se.enrollment_status IN ('ENROLLED', 'ACTIVE')",
        "s.status = 'ACTIVE'",
    ]
    params: dict[str, Any] = {
        "cid": payload.campus_id,
        "ay_id": payload.academic_year_id,
        "pg_id": payload.program_grade_id,
    }
    if payload.section_id is not None:
        enr_conds.append("se.section_id = :sec_id")
        params["sec_id"] = payload.section_id

    students = (
        await db.execute(
            text(
                f"""
                SELECT DISTINCT se.student_id
                FROM student_enrollments se
                JOIN students s ON s.id = se.student_id
                WHERE {' AND '.join(enr_conds)}
                """
            ),
            params,
        )
    ).scalars().all()

    created = 0
    skipped = 0
    invoice_ids: list[str] = []
    for sid in students:
        idem = f"bulk:{payload.academic_year_id}:{payload.program_grade_id}:{sid}"[:64]
        res = await _assign_tuition_to_student_internal(
            db,
            tenant=tenant,
            current_user=current_user,
            payload=StudentTuitionAssignRequest(
                student_id=sid,
                campus_id=payload.campus_id,
                academic_year_id=payload.academic_year_id,
                program_grade_id=payload.program_grade_id,
                fee_structure_ids=payload.fee_structure_ids,
                installment_plan_id=payload.installment_plan_id,
                auto_apply_sibling_discount=payload.auto_apply_sibling_discount,
                first_due_date=payload.first_due_date,
                service_start_date=payload.service_start_date,
                service_end_date=payload.service_end_date,
                recognition_months=payload.recognition_months,
                currency_code=payload.currency_code,
                entry_date=payload.entry_date,
                idempotency_key=idem,
            ),
        )
        if res.get("idempotent_replay"):
            skipped += 1
        else:
            created += 1
            invoice_ids.append(res["invoice_id"])
    await db.commit()
    return {
        "students_matched": len(students),
        "created_count": created,
        "skipped_existing": skipped,
        "invoice_ids": invoice_ids,
    }


@tuition_router.get("/assignments")
async def list_tuition_assignments(
    campus_id: UUID | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("a.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("a.campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if academic_year_id is not None:
        conds.append("a.academic_year_id = :ay_id")
        params["ay_id"] = academic_year_id
    if student_id is not None:
        conds.append("a.student_id = :sid")
        params["sid"] = student_id

    rows = (
        await db.execute(
            text(
                f"""
                SELECT a.id::text AS id, a.student_id::text AS student_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       a.campus_id::text AS campus_id, a.academic_year_id::text AS academic_year_id,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       a.invoice_id::text AS invoice_id, si.invoice_no, si.status AS invoice_status,
                       a.gross_amount, a.discount_amount, a.net_amount,
                       COALESCE(si.paid_amount, 0.00) AS paid_amount,
                       COALESCE(si.credited_amount, 0.00) AS credited_amount,
                       a.currency_code, a.discount_reason, a.status,
                       (SELECT COUNT(*) FROM student_installments inst WHERE inst.invoice_id = a.invoice_id) AS installments_count
                FROM student_tuition_assignments a
                JOIN students s ON s.id = a.student_id
                LEFT JOIN programs_or_grades pg ON pg.id = a.program_grade_id
                LEFT JOIN student_invoices si ON si.id = a.invoice_id
                WHERE {' AND '.join(conds)}
                ORDER BY a.created_at DESC
                LIMIT 250
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            **dict(r),
            "gross_amount": float(quantize_money(r["gross_amount"])),
            "discount_amount": float(quantize_money(r["discount_amount"])),
            "net_amount": float(quantize_money(r["net_amount"])),
            "paid_amount": float(quantize_money(r["paid_amount"])),
            "credited_amount": float(quantize_money(r["credited_amount"])),
            "remaining_balance": float(
                max(
                    Decimal("0.00"),
                    quantize_money(r["net_amount"]) - quantize_money(r["paid_amount"]) - quantize_money(r["credited_amount"]),
                )
            ),
        }
        for r in rows
    ]


# ------------------------------------------------------------------
# 4. Installment Schedule & Amendment (EXTEND_DUE_DATE, SPLIT, MERGE)
# ------------------------------------------------------------------
async def _fetch_student_installments(
    db: AsyncSession, student_id: UUID, invoice_id: UUID | None = None
) -> list[dict[str, Any]]:
    conds = ["inst.student_id = :sid"]
    params: dict[str, Any] = {"sid": student_id}
    if invoice_id is not None:
        conds.append("inst.invoice_id = :iid")
        params["iid"] = invoice_id
    rows = (
        await db.execute(
            text(
                f"""
                SELECT inst.id::text AS id, inst.invoice_id::text AS invoice_id,
                       si.invoice_no, si.currency_code,
                       inst.installment_no, inst.label_en, inst.label_ar,
                       inst.due_date, inst.amount, inst.paid_amount, inst.late_fee_accrued,
                       inst.status, inst.amendment_notes, inst.amended_at
                FROM student_installments inst
                JOIN student_invoices si ON si.id = inst.invoice_id
                WHERE {' AND '.join(conds)}
                ORDER BY inst.due_date ASC, inst.installment_no ASC
                """
            ),
            params,
        )
    ).mappings().all()
    today = date.today()
    out: list[dict[str, Any]] = []
    for r in rows:
        amt = quantize_money(r["amount"])
        paid = quantize_money(r["paid_amount"])
        rem = max(Decimal("0.00"), amt - paid)
        eff_status = str(r["status"])
        if eff_status in ("UNPAID", "PARTIALLY_PAID") and r["due_date"] < today and rem > Decimal("0.00"):
            eff_status = "OVERDUE"
        out.append(
            {
                "id": r["id"],
                "invoice_id": r["invoice_id"],
                "invoice_no": r["invoice_no"],
                "currency_code": r["currency_code"],
                "installment_no": r["installment_no"],
                "label_en": r["label_en"],
                "label_ar": r["label_ar"],
                "due_date": str(r["due_date"]),
                "amount": float(amt),
                "paid_amount": float(paid),
                "remaining_amount": float(rem),
                "late_fee_accrued": float(quantize_money(r["late_fee_accrued"])),
                "status": eff_status,
                "amendment_notes": r["amendment_notes"],
            }
        )
    return out


@tuition_router.get("/students/{student_id}/installments")
async def get_student_installments(
    student_id: UUID,
    invoice_id: UUID | None = Query(default=None),
    _current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    return await _fetch_student_installments(db, student_id, invoice_id=invoice_id)


@tuition_router.patch("/installments/{installment_id}/amend")
async def amend_student_installment(
    installment_id: UUID,
    payload: InstallmentAmendRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    inst = (
        await db.execute(
            text(
                """
                SELECT id, invoice_id, student_id, campus_id, installment_no,
                       label_en, label_ar, due_date, amount, paid_amount, status
                FROM student_installments
                WHERE id = :id FOR UPDATE
                """
            ),
            {"id": installment_id},
        )
    ).mappings().first()
    if not inst:
        raise HTTPException(status_code=404, detail="Installment not found.")
    assert_campus_access(current_user, inst["campus_id"])
    if inst["status"] in ("PAID", "VOIDED"):
        raise HTTPException(status_code=409, detail=f"Cannot amend a {inst['status']} installment.")

    if payload.action == "EXTEND_DUE_DATE":
        if not payload.new_due_date:
            raise HTTPException(status_code=422, detail="new_due_date is required for EXTEND_DUE_DATE.")
        new_status = "PARTIALLY_PAID" if quantize_money(inst["paid_amount"]) > Decimal("0.00") else "UNPAID"
        await db.execute(
            text(
                """
                UPDATE student_installments
                SET due_date = :dd, status = :st,
                    amended_at = NOW(), amended_by = CAST(:uid AS uuid),
                    amendment_notes = :reason, updated_at = NOW()
                WHERE id = :id
                """
            ),
            {"dd": payload.new_due_date, "st": new_status, "uid": current_user.user_id, "reason": payload.reason.strip(), "id": installment_id},
        )
        await db.commit()
        return {"action": "EXTEND_DUE_DATE", "installment_id": str(installment_id), "new_due_date": str(payload.new_due_date)}

    if payload.action == "SPLIT":
        if quantize_money(inst["paid_amount"]) > Decimal("0.00"):
            raise HTTPException(status_code=409, detail="Only completely unpaid installments can be split.")
        if not payload.split_parts or len(payload.split_parts) < 2:
            raise HTTPException(status_code=422, detail="SPLIT requires at least 2 split_parts.")
        orig_amt = quantize_money(inst["amount"])
        split_sum = sum((quantize_money(p["amount"]) for p in payload.split_parts), Decimal("0.00"))
        if split_sum != orig_amt:
            raise HTTPException(
                status_code=422,
                detail=f"Split amounts ({split_sum}) must strictly equal original installment amount ({orig_amt}).",
            )
        # Update current row to first part and insert remaining parts
        first = payload.split_parts[0]
        await db.execute(
            text(
                """
                UPDATE student_installments
                SET amount = :amt, due_date = :dd,
                    label_en = :len, label_ar = :lar,
                    amended_at = NOW(), amended_by = CAST(:uid AS uuid),
                    amendment_notes = :reason, updated_at = NOW()
                WHERE id = :id
                """
            ),
            {
                "amt": quantize_money(first["amount"]),
                "dd": date.fromisoformat(str(first["due_date"])[:10]),
                "len": str(first.get("label_en") or f"{inst['label_en']} (A)"),
                "lar": str(first.get("label_ar") or f"{inst['label_ar']} (أ)"),
                "uid": current_user.user_id,
                "reason": payload.reason.strip(),
                "id": installment_id,
            },
        )
        max_no = int(
            (
                await db.execute(
                    text("SELECT COALESCE(MAX(installment_no), 0) FROM student_installments WHERE invoice_id = :iid"),
                    {"iid": inst["invoice_id"]},
                )
            ).scalar_one()
        )
        created_ids = [str(installment_id)]
        for offset, part in enumerate(payload.split_parts[1:], start=1):
            new_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO student_installments (
                            invoice_id, student_id, campus_id, installment_no,
                            label_en, label_ar, due_date, amount, paid_amount, status,
                            amended_at, amended_by, amendment_notes
                        )
                        VALUES (
                            :iid, :sid, :cid, :no,
                            :len, :lar, :dd, :amt, 0.00, 'UNPAID',
                            NOW(), CAST(:uid AS uuid), :reason
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "iid": inst["invoice_id"],
                        "sid": inst["student_id"],
                        "cid": inst["campus_id"],
                        "no": max_no + offset,
                        "len": str(part.get("label_en") or f"{inst['label_en']} (Part {offset + 1})"),
                        "lar": str(part.get("label_ar") or f"{inst['label_ar']} (جزء {offset + 1})"),
                        "dd": date.fromisoformat(str(part["due_date"])[:10]),
                        "amt": quantize_money(part["amount"]),
                        "uid": current_user.user_id,
                        "reason": payload.reason.strip(),
                    },
                )
            ).scalar_one()
            created_ids.append(new_id)
        await db.commit()
        return {"action": "SPLIT", "installment_ids": created_ids, "total_amount": float(orig_amt)}

    # MERGE two unpaid installments on the same invoice
    if not payload.merge_with_installment_id:
        raise HTTPException(status_code=422, detail="merge_with_installment_id is required for MERGE.")
    other = (
        await db.execute(
            text(
                "SELECT id, invoice_id, amount, paid_amount, status FROM student_installments WHERE id = :id FOR UPDATE"
            ),
            {"id": payload.merge_with_installment_id},
        )
    ).mappings().first()
    if not other or other["invoice_id"] != inst["invoice_id"]:
        raise HTTPException(status_code=400, detail="Target installment must belong to the same invoice.")
    if quantize_money(inst["paid_amount"]) > 0 or quantize_money(other["paid_amount"]) > 0:
        raise HTTPException(status_code=409, detail="Only completely unpaid installments can be merged.")
    merged_amt = quantize_money(quantize_money(inst["amount"]) + quantize_money(other["amount"]))
    await db.execute(
        text(
            """
            UPDATE student_installments
            SET amount = :amt, due_date = COALESCE(:dd, due_date),
                amended_at = NOW(), amended_by = CAST(:uid AS uuid),
                amendment_notes = :reason, updated_at = NOW()
            WHERE id = :id
            """
        ),
        {
            "amt": merged_amt,
            "dd": payload.new_due_date,
            "uid": current_user.user_id,
            "reason": payload.reason.strip(),
            "id": installment_id,
        },
    )
    await db.execute(text("DELETE FROM student_installments WHERE id = :id"), {"id": other["id"]})
    await db.commit()
    return {"action": "MERGE", "surviving_installment_id": str(installment_id), "merged_amount": float(merged_amt)}


# ------------------------------------------------------------------
# 5. Installment-Aware Collection, Partial Payments, FIFO & Advances
# ------------------------------------------------------------------
@tuition_router.post("/payments/collect", status_code=status.HTTP_201_CREATED)
async def collect_installment_payment(
    payload: InstallmentPaymentCollectRequest,
    idempotency_header: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.receipts.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Collects payment against a specific installment (full/partial) or FIFO across oldest unpaid
    installments; any overpayment excess is cleanly booked to student_advances (DR Asset / CR 2320).
    """
    idem_key = (idempotency_header or payload.idempotency_key or "").strip()[:64] or None
    if idem_key:
        existing = (
            await db.execute(
                text(
                    "SELECT id::text AS id, receipt_no, amount, verification_status FROM payment_receipts WHERE idempotency_key = :k"
                ),
                {"k": idem_key},
            )
        ).mappings().first()
        if existing:
            return {
                "idempotent_replay": True,
                "receipt_id": existing["id"],
                "receipt_no": existing["receipt_no"],
                "amount": float(quantize_money(existing["amount"])),
                "verification_status": existing["verification_status"],
            }

    pay_dt = payload.payment_date or date.today()
    base_currency = (tenant.currency_code or "USD").upper()
    tx_currency = (payload.currency_code or base_currency).upper()
    fx_rate = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(
            db, base_currency=base_currency, quote_currency=tx_currency, as_of_date=pay_dt
        )
    )
    pay_amt = quantize_money(payload.amount)

    # Fetch candidate unpaid installments
    if payload.installment_id is not None:
        inst_rows = (
            await db.execute(
                text(
                    """
                    SELECT inst.id, inst.invoice_id, inst.campus_id, inst.amount, inst.paid_amount,
                           si.funding_source, si.net_amount, si.paid_amount AS inv_paid, si.status AS inv_status,
                           COALESCE(si.currency_code, :base_cur) AS inv_currency,
                           COALESCE(si.fx_rate_used, 1.000000) AS inv_fx_rate
                    FROM student_installments inst
                    JOIN student_invoices si ON si.id = inst.invoice_id
                    WHERE inst.id = :inst_id AND inst.student_id = :sid
                      AND inst.status IN ('UNPAID', 'PARTIALLY_PAID', 'OVERDUE')
                    FOR UPDATE OF inst, si
                    """
                ),
                {"inst_id": payload.installment_id, "sid": payload.student_id, "base_cur": base_currency},
            )
        ).mappings().all()
    else:
        inv_filter = "AND inst.invoice_id = :iid" if payload.invoice_id else ""
        qparams: dict[str, Any] = {"sid": payload.student_id, "base_cur": base_currency}
        if payload.invoice_id:
            qparams["iid"] = payload.invoice_id
        inst_rows = (
            await db.execute(
                text(
                    f"""
                    SELECT inst.id, inst.invoice_id, inst.campus_id, inst.amount, inst.paid_amount,
                           si.funding_source, si.net_amount, si.paid_amount AS inv_paid, si.status AS inv_status,
                           COALESCE(si.currency_code, :base_cur) AS inv_currency,
                           COALESCE(si.fx_rate_used, 1.000000) AS inv_fx_rate
                    FROM student_installments inst
                    JOIN student_invoices si ON si.id = inst.invoice_id
                    WHERE inst.student_id = :sid
                      AND inst.status IN ('UNPAID', 'PARTIALLY_PAID', 'OVERDUE')
                      AND si.status IN ('ISSUED', 'UNPAID', 'PARTIALLY_PAID', 'PARTIAL', 'OVERDUE')
                      {inv_filter}
                    ORDER BY inst.due_date ASC, inst.installment_no ASC
                    FOR UPDATE OF inst, si
                    """
                ),
                qparams,
            )
        ).mappings().all()

    if not inst_rows:
        raise HTTPException(status_code=404, detail="No open unpaid installments found for this student.")

    first_row = inst_rows[0]
    campus_id = first_row["campus_id"]
    assert_campus_access(current_user, campus_id)

    remaining_to_apply = pay_amt
    allocations: list[dict[str, Any]] = []
    invoice_applied: dict[UUID, Decimal] = {}
    invoice_meta: dict[UUID, Any] = {}

    for row in inst_rows:
        if remaining_to_apply <= Decimal("0.00"):
            break
        inst_rem = max(Decimal("0.00"), quantize_money(row["amount"]) - quantize_money(row["paid_amount"]))
        if inst_rem <= Decimal("0.00"):
            continue
        alloc = min(remaining_to_apply, inst_rem)
        new_inst_paid = quantize_money(quantize_money(row["paid_amount"]) + alloc)
        new_inst_status = "PAID" if new_inst_paid >= quantize_money(row["amount"]) else "PARTIALLY_PAID"
        await db.execute(
            text(
                "UPDATE student_installments SET paid_amount = :p, status = :st, updated_at = NOW() WHERE id = :id"
            ),
            {"p": new_inst_paid, "st": new_inst_status, "id": row["id"]},
        )
        allocations.append(
            {
                "installment_id": row["id"],
                "invoice_id": row["invoice_id"],
                "allocated_amount": alloc,
                "new_status": new_inst_status,
            }
        )
        invoice_applied[row["invoice_id"]] = invoice_applied.get(row["invoice_id"], Decimal("0.00")) + alloc
        invoice_meta[row["invoice_id"]] = row
        remaining_to_apply = quantize_money(remaining_to_apply - alloc)
        if payload.installment_id is not None and not payload.auto_allocate_fifo:
            break

    applied_total = quantize_money(pay_amt - remaining_to_apply)
    excess_advance = remaining_to_apply

    # Create receipts per invoice touched + GL posting
    created_receipts: list[dict[str, Any]] = []
    first_receipt_id: UUID | None = None
    for inv_id, inv_amt in invoice_applied.items():
        meta = invoice_meta[inv_id]
        inv_base_amt = compute_base_currency_amount(
            inv_amt, currency_code=tx_currency, fx_rate_used=fx_rate, base_currency=base_currency
        )
        rcp_no = f"TUI-RCP-{pay_dt.strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
        rcp_idem = idem_key if (idem_key and len(invoice_applied) == 1) else (f"{idem_key}:{inv_id}"[:64] if idem_key else None)
        rec_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO payment_receipts (
                        receipt_no, invoice_id, student_id, amount, payment_method,
                        external_reference, verification_status, currency_code, fx_rate_used,
                        base_currency_amount, received_by, verified_by, idempotency_key, origin_node_id
                    )
                    VALUES (
                        :rno, :iid, :sid, :amt, :pm,
                        :eref, 'VERIFIED', :cur, :fx,
                        :base_amt, CAST(:uid AS uuid), CAST(:uid AS uuid), :ikey, 'cloud'
                    )
                    RETURNING id
                    """
                ),
                {
                    "rno": rcp_no,
                    "iid": inv_id,
                    "sid": payload.student_id,
                    "amt": inv_amt,
                    "pm": payload.payment_method,
                    "eref": payload.external_reference,
                    "cur": tx_currency,
                    "fx": fx_rate,
                    "base_amt": inv_base_amt,
                    "uid": current_user.user_id,
                    "ikey": rcp_idem,
                },
            )
        ).scalar_one()
        if first_receipt_id is None:
            first_receipt_id = rec_id

        for al in allocations:
            if al["invoice_id"] == inv_id:
                await db.execute(
                    text(
                        """
                        INSERT INTO payment_allocations (receipt_id, installment_id, invoice_id, allocated_amount)
                        VALUES (:rid, :inst_id, :iid, :amt)
                        """
                    ),
                    {
                        "rid": rec_id,
                        "inst_id": al["installment_id"],
                        "iid": inv_id,
                        "amt": al["allocated_amount"],
                    },
                )

        new_inv_paid = quantize_money(quantize_money(meta["inv_paid"]) + inv_amt)
        net_amt = quantize_money(meta["net_amount"])
        target_st = "PAID" if new_inv_paid >= net_amt else "PARTIALLY_PAID"
        next_inv_status = validate_invoice_transition(meta["inv_status"], target_st)
        await db.execute(
            text("UPDATE student_invoices SET paid_amount = :p, status = :st, updated_at = NOW() WHERE id = :id"),
            {"p": new_inv_paid, "st": next_inv_status, "id": inv_id},
        )

        je = await post_receipt_journal(
            db,
            campus_id=campus_id,
            receipt_id=rec_id,
            receipt_no=rcp_no,
            entry_date=pay_dt,
            amount=inv_amt,
            payment_method=payload.payment_method,
            funding_source=str(meta["funding_source"]),
            created_by=current_user.user_id,
            currency_code=tx_currency,
            fx_rate_used=fx_rate,
            base_currency=base_currency,
            invoice_fx_rate=quantize_fx(meta["inv_fx_rate"]) if tx_currency == str(meta["inv_currency"]).upper() else None,
            idempotency_key=f"tui-rcp:{rec_id}",
        )
        created_receipts.append(
            {
                "receipt_id": str(rec_id),
                "receipt_no": rcp_no,
                "invoice_id": str(inv_id),
                "amount": float(inv_amt),
                "invoice_status": next_inv_status,
                "journal_entry_id": je["journal_entry_id"],
            }
        )

    # Book any overpayment excess into student_advances + GL (DR Cash/Bank / CR 2320)
    advance_info = None
    if excess_advance > Decimal("0.00"):
        asset_acc = PAYMENT_METHOD_ASSET_ACCOUNT.get(payload.payment_method, ACCOUNT_MAIN_CASH)
        adv_je = await post_journal_entry(
            db,
            campus_id=campus_id,
            entry_date=pay_dt,
            reference_type="ADVANCE",
            reference_id=payload.student_id,
            description=f"Student Overpayment Advance Credit ({excess_advance} {tx_currency})",
            lines=[
                JournalLineInput(account_code=asset_acc, debit=excess_advance),
                JournalLineInput(account_code=ACCOUNT_UNALLOCATED_RECEIPTS, credit=excess_advance),
            ],
            created_by=current_user.user_id,
            entry_prefix="ADV-JE",
            currency_code=tx_currency,
            fx_rate_used=fx_rate,
            base_currency=base_currency,
            idempotency_key=f"adv:{idem_key or uuid4()}",
        )
        adv_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO student_advances (
                        student_id, campus_id, receipt_id, currency_code,
                        original_amount, remaining_amount, status, journal_entry_id
                    )
                    VALUES (:sid, :cid, :rid, :cur, :amt, :amt, 'OPEN', CAST(:je AS uuid))
                    RETURNING id::text
                    """
                ),
                {
                    "sid": payload.student_id,
                    "cid": campus_id,
                    "rid": first_receipt_id,
                    "cur": tx_currency,
                    "amt": excess_advance,
                    "je": adv_je["journal_entry_id"],
                },
            )
        ).scalar_one()
        advance_info = {
            "advance_id": adv_id,
            "amount": float(excess_advance),
            "journal_entry_id": adv_je["journal_entry_id"],
        }

    from app.modules.clearance_release.clearance_release_router import (
        sync_open_clearance_holds_for_student,
    )
    await sync_open_clearance_holds_for_student(
        db, payload.student_id, actor_user_id=current_user.user_id
    )
    await db.commit()
    return {
        "idempotent_replay": False,
        "student_id": str(payload.student_id),
        "total_collected": float(pay_amt),
        "applied_to_installments": float(applied_total),
        "overpayment_advance": advance_info,
        "allocations": [
            {
                "installment_id": str(a["installment_id"]),
                "invoice_id": str(a["invoice_id"]),
                "allocated_amount": float(a["allocated_amount"]),
                "new_status": a["new_status"],
            }
            for a in allocations
        ],
        "receipts": created_receipts,
    }


# ------------------------------------------------------------------
# 6. Credit Notes, Student Refunds & Late Fee Accrual
# ------------------------------------------------------------------
@tuition_router.post("/credit-notes", status_code=status.HTTP_201_CREATED)
async def create_student_credit_note(
    payload: CreditNoteCreateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    idem = (payload.idempotency_key or "").strip() or None
    if idem:
        existing = (
            await db.execute(
                text("SELECT id::text AS id, credit_note_no, amount, journal_entry_id::text AS je_id FROM student_credit_notes WHERE idempotency_key = :k"),
                {"k": idem},
            )
        ).mappings().first()
        if existing:
            return {"idempotent_replay": True, **dict(existing), "amount": float(quantize_money(existing["amount"]))}

    inv = (
        await db.execute(
            text(
                """
                SELECT id, invoice_no, student_id, campus_id, net_amount, paid_amount,
                       COALESCE(credited_amount, 0.00) AS credited_amount,
                       COALESCE(deferred_revenue, TRUE) AS deferred_revenue,
                       COALESCE(currency_code, :base_cur) AS currency_code,
                       COALESCE(fx_rate_used, 1.000000) AS fx_rate_used, status
                FROM student_invoices WHERE id = :iid FOR UPDATE
                """
            ),
            {"iid": payload.invoice_id, "base_cur": (tenant.currency_code or "USD").upper()},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=404, detail="Student invoice not found.")
    assert_campus_access(current_user, inv["campus_id"])
    if inv["status"] in ("DRAFT", "VOIDED", "CANCELLED"):
        raise HTTPException(status_code=409, detail=f"Cannot issue credit note for {inv['status']} invoice.")

    cn_amt = quantize_money(payload.amount)
    net_amt = quantize_money(inv["net_amount"])
    paid_amt = quantize_money(inv["paid_amount"])
    prev_credited = quantize_money(inv["credited_amount"])
    if prev_credited + cn_amt > net_amt:
        raise HTTPException(
            status_code=422,
            detail=f"Credit note ({cn_amt}) exceeds remaining creditable invoice amount ({net_amt - prev_credited}).",
        )

    # Split debit between Unearned (2100) and Recognized Revenue (4100)
    already_rec_net = quantize_money(
        (
            await db.execute(
                text("SELECT COALESCE(SUM(net_amount), 0.00) FROM tuition_revenue_recognition_items WHERE invoice_id = :iid"),
                {"iid": inv["id"]},
            )
        ).scalar_one()
    )
    if inv["deferred_revenue"]:
        unearned_remaining = max(Decimal("0.00"), quantize_money(net_amt - prev_credited - already_rec_net))
        unearned_dr = min(cn_amt, unearned_remaining)
        revenue_dr = quantize_money(cn_amt - unearned_dr)
    else:
        unearned_dr = Decimal("0.00")
        revenue_dr = cn_amt

    # Split credit between unpaid AR (1200) and refundable customer advance (2320)
    unpaid_ar = max(Decimal("0.00"), quantize_money(net_amt - paid_amt - prev_credited))
    ar_cr = min(cn_amt, unpaid_ar)
    adv_cr = quantize_money(cn_amt - ar_cr)

    issue_dt = payload.issue_date or date.today()
    base_currency = (tenant.currency_code or "USD").upper()
    tx_cur = str(inv["currency_code"]).upper()
    fx_rate = quantize_fx(inv["fx_rate_used"])
    base_amt = compute_base_currency_amount(cn_amt, currency_code=tx_cur, fx_rate_used=fx_rate, base_currency=base_currency)
    cn_no = f"CN-{issue_dt.strftime('%Y%m')}-{uuid4().hex[:6].upper()}"

    cn_id = (
        await db.execute(
            text(
                """
                INSERT INTO student_credit_notes (
                    credit_note_no, invoice_id, student_id, campus_id, issue_date,
                    amount, currency_code, fx_rate_used, base_currency_amount,
                    reason, status, idempotency_key, created_by
                )
                VALUES (
                    :cn_no, :iid, :sid, :cid, :idate,
                    :amt, :cur, :fx, :base_amt,
                    :reason, 'POSTED', :idem, CAST(:uid AS uuid)
                )
                RETURNING id
                """
            ),
            {
                "cn_no": cn_no,
                "iid": inv["id"],
                "sid": inv["student_id"],
                "cid": inv["campus_id"],
                "idate": issue_dt,
                "amt": cn_amt,
                "cur": tx_cur,
                "fx": fx_rate,
                "base_amt": base_amt,
                "reason": payload.reason.strip(),
                "idem": idem,
                "uid": current_user.user_id,
            },
        )
    ).scalar_one()

    je = await post_credit_note_journal(
        db,
        campus_id=inv["campus_id"],
        credit_note_id=cn_id,
        credit_note_no=cn_no,
        entry_date=issue_dt,
        unearned_debit=unearned_dr,
        revenue_debit=revenue_dr,
        ar_credit=ar_cr,
        advance_credit=adv_cr,
        created_by=current_user.user_id,
        currency_code=tx_cur,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
    )
    await db.execute(
        text("UPDATE student_credit_notes SET journal_entry_id = CAST(:je AS uuid) WHERE id = :id"),
        {"je": je["journal_entry_id"], "id": cn_id},
    )
    new_credited = quantize_money(prev_credited + cn_amt)
    new_inv_st = "PAID" if (paid_amt + new_credited) >= net_amt else inv["status"]
    await db.execute(
        text("UPDATE student_invoices SET credited_amount = :cr, status = :st, updated_at = NOW() WHERE id = :id"),
        {"cr": new_credited, "st": new_inv_st, "id": inv["id"]},
    )

    # Create refundable advance credit if invoice had already been paid
    advance_id = None
    if adv_cr > Decimal("0.00"):
        advance_id = (
            await db.execute(
                text(
                    """
                    INSERT INTO student_advances (
                        student_id, campus_id, currency_code, original_amount,
                        remaining_amount, status, journal_entry_id
                    )
                    VALUES (:sid, :cid, :cur, :amt, :amt, 'OPEN', CAST(:je AS uuid))
                    RETURNING id::text
                    """
                ),
                {
                    "sid": inv["student_id"],
                    "cid": inv["campus_id"],
                    "cur": tx_cur,
                    "amt": adv_cr,
                    "je": je["journal_entry_id"],
                },
            )
        ).scalar_one()

    await db.commit()
    return {
        "idempotent_replay": False,
        "id": str(cn_id),
        "credit_note_no": cn_no,
        "invoice_id": str(inv["id"]),
        "amount": float(cn_amt),
        "ar_reduced": float(ar_cr),
        "refundable_advance_created": float(adv_cr),
        "advance_id": advance_id,
        "journal_entry": je,
    }


@tuition_router.get("/credit-notes")
async def list_student_credit_notes(
    campus_id: UUID | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("cn.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("cn.campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if student_id is not None:
        conds.append("cn.student_id = :sid")
        params["sid"] = student_id
    rows = (
        await db.execute(
            text(
                f"""
                SELECT cn.id::text AS id, cn.credit_note_no, cn.invoice_id::text AS invoice_id,
                       si.invoice_no, cn.student_id::text AS student_id,
                       s.full_name_en, s.full_name_ar, cn.issue_date, cn.amount,
                       cn.currency_code, cn.reason, cn.status, cn.journal_entry_id::text AS journal_entry_id
                FROM student_credit_notes cn
                JOIN student_invoices si ON si.id = cn.invoice_id
                JOIN students s ON s.id = cn.student_id
                WHERE {' AND '.join(conds)}
                ORDER BY cn.issue_date DESC, cn.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {**dict(r), "issue_date": str(r["issue_date"]), "amount": float(quantize_money(r["amount"]))}
        for r in rows
    ]


@tuition_router.post("/refunds", status_code=status.HTTP_201_CREATED)
async def create_student_refund(
    payload: StudentRefundCreateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.receipts.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    idem = (payload.idempotency_key or "").strip() or None
    if idem:
        existing = (
            await db.execute(
                text("SELECT id::text AS id, refund_no, amount, journal_entry_id::text AS je_id FROM student_refunds WHERE idempotency_key = :k"),
                {"k": idem},
            )
        ).mappings().first()
        if existing:
            return {"idempotent_replay": True, **dict(existing), "amount": float(quantize_money(existing["amount"]))}

    adv_rows = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, currency_code, remaining_amount
                FROM student_advances
                WHERE student_id = :sid AND status = 'OPEN' AND remaining_amount > 0
                ORDER BY created_at ASC
                FOR UPDATE
                """
            ),
            {"sid": payload.student_id},
        )
    ).mappings().all()
    total_avail = sum((quantize_money(a["remaining_amount"]) for a in adv_rows), Decimal("0.00"))
    ref_amt = quantize_money(payload.amount)
    if ref_amt > total_avail:
        raise HTTPException(
            status_code=409,
            detail=f"Refund amount ({ref_amt}) exceeds student's available advance/credit balance ({total_avail}). Issue a Credit Note first.",
        )

    campus_id = adv_rows[0]["campus_id"]
    assert_campus_access(current_user, campus_id)
    tx_cur = str(adv_rows[0]["currency_code"]).upper()
    base_currency = (tenant.currency_code or "USD").upper()
    ref_dt = payload.refund_date or date.today()
    fx_rate = await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=tx_cur, as_of_date=ref_dt)
    base_amt = compute_base_currency_amount(ref_amt, currency_code=tx_cur, fx_rate_used=fx_rate, base_currency=base_currency)

    # Deduct from open student advances FIFO
    rem_to_deduct = ref_amt
    for adv in adv_rows:
        if rem_to_deduct <= Decimal("0.00"):
            break
        avail = quantize_money(adv["remaining_amount"])
        take = min(avail, rem_to_deduct)
        new_rem = quantize_money(avail - take)
        await db.execute(
            text("UPDATE student_advances SET remaining_amount = :r, status = :st, updated_at = NOW() WHERE id = :id"),
            {"r": new_rem, "st": "REFUNDED" if new_rem == Decimal("0.00") else "OPEN", "id": adv["id"]},
        )
        rem_to_deduct = quantize_money(rem_to_deduct - take)

    ref_no = f"RFD-{ref_dt.strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    ref_id = (
        await db.execute(
            text(
                """
                INSERT INTO student_refunds (
                    refund_no, student_id, invoice_id, credit_note_id, campus_id,
                    refund_date, amount, currency_code, fx_rate_used, base_currency_amount,
                    refund_method, external_reference, reason, status, idempotency_key, created_by
                )
                VALUES (
                    :rno, :sid, :iid, :cnid, :cid,
                    :rdate, :amt, :cur, :fx, :base_amt,
                    :rmethod, :eref, :reason, 'POSTED', :idem, CAST(:uid AS uuid)
                )
                RETURNING id
                """
            ),
            {
                "rno": ref_no,
                "sid": payload.student_id,
                "iid": payload.invoice_id,
                "cnid": payload.credit_note_id,
                "cid": campus_id,
                "rdate": ref_dt,
                "amt": ref_amt,
                "cur": tx_cur,
                "fx": fx_rate,
                "base_amt": base_amt,
                "rmethod": payload.refund_method,
                "eref": payload.external_reference,
                "reason": payload.reason.strip(),
                "idem": idem,
                "uid": current_user.user_id,
            },
        )
    ).scalar_one()

    je = await post_student_refund_journal(
        db,
        campus_id=campus_id,
        refund_id=ref_id,
        refund_no=ref_no,
        entry_date=ref_dt,
        amount=ref_amt,
        refund_method=payload.refund_method,
        created_by=current_user.user_id,
        currency_code=tx_cur,
        fx_rate_used=fx_rate,
        base_currency=base_currency,
    )
    await db.execute(
        text("UPDATE student_refunds SET journal_entry_id = CAST(:je AS uuid) WHERE id = :id"),
        {"je": je["journal_entry_id"], "id": ref_id},
    )
    await db.commit()
    return {
        "idempotent_replay": False,
        "id": str(ref_id),
        "refund_no": ref_no,
        "student_id": str(payload.student_id),
        "amount": float(ref_amt),
        "refund_method": payload.refund_method,
        "journal_entry": je,
    }


@tuition_router.get("/refunds")
async def list_student_refunds(
    campus_id: UUID | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.receipts.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("rf.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("rf.campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if student_id is not None:
        conds.append("rf.student_id = :sid")
        params["sid"] = student_id
    rows = (
        await db.execute(
            text(
                f"""
                SELECT rf.id::text AS id, rf.refund_no, rf.student_id::text AS student_id,
                       s.full_name_en, s.full_name_ar, rf.refund_date, rf.amount,
                       rf.currency_code, rf.refund_method, rf.reason, rf.status,
                       rf.journal_entry_id::text AS journal_entry_id
                FROM student_refunds rf
                JOIN students s ON s.id = rf.student_id
                WHERE {' AND '.join(conds)}
                ORDER BY rf.refund_date DESC, rf.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {**dict(r), "refund_date": str(r["refund_date"]), "amount": float(quantize_money(r["amount"]))}
        for r in rows
    ]


@tuition_router.post("/late-fees/apply")
async def apply_late_fees_to_overdue_installments(
    payload: LateFeeApplyRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)

    # Respect 2D Sector Policy & institution_workspace_settings.allow_late_fees
    policy = get_sector_institution_policy(tenant.institution_type, tenant.institution_sector)
    allow_late = policy.allow_commercial_late_fees
    has_ws = (
        await db.execute(text("SELECT to_regclass('public.institution_workspace_settings') IS NOT NULL"))
    ).scalar_one()
    if has_ws:
        ws_allow = (
            await db.execute(text("SELECT allow_late_fees FROM institution_workspace_settings LIMIT 1"))
        ).scalar_one_or_none()
        if ws_allow is not None:
            allow_late = bool(ws_allow)
    if not allow_late:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "[LATE_FEES_DISABLED_BY_POLICY] Commercial late-fee accrual is disabled for this "
                "institution/sector policy. Enable 'allow_late_fees' in Institution Workspace Settings to override."
            ),
        )

    as_of = payload.as_of_date or date.today()
    cutoff = as_of - timedelta(days=payload.grace_days)
    base_currency = (tenant.currency_code or "USD").upper()
    fee = quantize_money(payload.late_fee_amount)

    overdue = (
        await db.execute(
            text(
                """
                SELECT inst.id, inst.invoice_id, si.invoice_no, si.currency_code, si.fx_rate_used
                FROM student_installments inst
                JOIN student_invoices si ON si.id = inst.invoice_id
                WHERE inst.campus_id = :cid
                  AND inst.status IN ('UNPAID', 'PARTIALLY_PAID', 'OVERDUE')
                  AND inst.due_date < :cutoff
                  AND inst.late_fee_accrued = 0.00
                FOR UPDATE OF inst, si
                """
            ),
            {"cid": payload.campus_id, "cutoff": cutoff},
        )
    ).mappings().all()

    applied_count = 0
    for row in overdue:
        tx_cur = str(row["currency_code"] or base_currency).upper()
        fx = quantize_fx(row["fx_rate_used"] or Decimal("1.000000"))
        await db.execute(
            text(
                """
                UPDATE student_installments
                SET amount = amount + :fee, late_fee_accrued = :fee, status = 'OVERDUE', updated_at = NOW()
                WHERE id = :id
                """
            ),
            {"fee": fee, "id": row["id"]},
        )
        await db.execute(
            text(
                """
                UPDATE student_invoices
                SET net_amount = net_amount + :fee, late_fee_amount = late_fee_amount + :fee, updated_at = NOW()
                WHERE id = :iid
                """
            ),
            {"fee": fee, "iid": row["invoice_id"]},
        )
        await post_late_fee_journal(
            db,
            campus_id=payload.campus_id,
            installment_id=row["id"],
            invoice_no=row["invoice_no"],
            entry_date=as_of,
            amount=fee,
            created_by=current_user.user_id,
            currency_code=tx_cur,
            fx_rate_used=fx,
            base_currency=base_currency,
        )
        applied_count += 1
    await db.commit()
    return {
        "as_of_date": str(as_of),
        "installments_assessed": applied_count,
        "total_late_fees": float(quantize_money(fee * Decimal(applied_count))),
    }


# ------------------------------------------------------------------
# 7. IFRS 15 Monthly Tuition Revenue Recognition (Preview + Run + Celery Helper)
# ------------------------------------------------------------------
async def execute_tuition_revenue_recognition(
    db: AsyncSession,
    *,
    campus_id: UUID,
    period_month: str,
    base_currency: str,
    academic_year_id: UUID | None = None,
    run_date: date | None = None,
    dry_run: bool = False,
    actor_user_id: UUID | str | None = None,
) -> dict[str, Any]:
    """Core IFRS 15 monthly amortization engine (shared by API & Celery beat task).

    Proportional recognition across ``recognition_months`` for all active deferred tuition invoices
    whose ``[service_start_date, service_end_date]`` overlaps ``period_month`` (YYYY-MM).
    """
    m_start, m_end = _month_bounds(period_month)
    eff_run_date = run_date or m_end

    # Idempotency check (non-dry-run)
    existing_run = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, period_month, invoices_processed,
                       total_gross_recognized, total_discount_recognized, total_net_recognized,
                       journal_entry_id::text AS journal_entry_id
                FROM tuition_revenue_recognition_runs
                WHERE campus_id = :cid AND period_month = :pm
                LIMIT 1
                """
            ),
            {"cid": campus_id, "pm": period_month},
        )
    ).mappings().first()
    if existing_run and not dry_run:
        return {
            "idempotent_replay": True,
            "dry_run": False,
            "run_id": existing_run["id"],
            "period_month": existing_run["period_month"],
            "invoices_processed": existing_run["invoices_processed"],
            "total_gross_recognized": float(quantize_money(existing_run["total_gross_recognized"])),
            "total_discount_recognized": float(quantize_money(existing_run["total_discount_recognized"])),
            "total_net_recognized": float(quantize_money(existing_run["total_net_recognized"])),
            "journal_entry_id": existing_run["journal_entry_id"],
        }

    inv_conds = [
        "si.campus_id = :cid",
        "COALESCE(si.deferred_revenue, TRUE) = TRUE",
        "si.funding_source <> 'MINISTRY_GRANT'",
        "si.status NOT IN ('DRAFT', 'VOIDED', 'CANCELLED')",
        "COALESCE(si.service_start_date, ay.start_date) <= :m_end",
        "COALESCE(si.service_end_date, ay.end_date) >= :m_start",
    ]
    params: dict[str, Any] = {"cid": campus_id, "m_start": m_start, "m_end": m_end}
    if academic_year_id is not None:
        inv_conds.append("si.academic_year_id = :ay_id")
        params["ay_id"] = academic_year_id

    inv_rows = (
        await db.execute(
            text(
                f"""
                SELECT si.id, si.invoice_no, si.student_id,
                       si.gross_amount, si.discount_amount, si.net_amount,
                       COALESCE(si.credited_amount, 0.00) AS credited_amount,
                       COALESCE(si.recognition_months, 10) AS recognition_months,
                       COALESCE(si.currency_code, :base_cur) AS currency_code,
                       COALESCE(si.fx_rate_used, 1.000000) AS fx_rate_used
                FROM student_invoices si
                LEFT JOIN academic_years ay ON ay.id = si.academic_year_id
                WHERE {' AND '.join(inv_conds)}
                  AND NOT EXISTS (
                      SELECT 1 FROM tuition_revenue_recognition_items rri
                      WHERE rri.invoice_id = si.id AND rri.period_month = :pm
                  )
                ORDER BY si.invoice_no ASC
                """
            ),
            {**params, "base_cur": base_currency.upper(), "pm": period_month},
        )
    ).mappings().all()

    items_preview: list[dict[str, Any]] = []
    tot_gross = Decimal("0.00")
    tot_disc = Decimal("0.00")
    tot_net = Decimal("0.00")

    for inv in inv_rows:
        hist = (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*) AS cnt,
                           COALESCE(SUM(gross_amount), 0.00) AS g,
                           COALESCE(SUM(discount_amount), 0.00) AS d,
                           COALESCE(SUM(net_amount), 0.00) AS n
                    FROM tuition_revenue_recognition_items
                    WHERE invoice_id = :iid
                    """
                ),
                {"iid": inv["id"]},
            )
        ).mappings().one()

        cur = str(inv["currency_code"]).upper()
        fx = quantize_fx(inv["fx_rate_used"])
        # Reduce recognizable net/gross by any credit notes issued on this invoice
        eff_net_tx = max(Decimal("0.00"), quantize_money(inv["net_amount"]) - quantize_money(inv["credited_amount"]))
        eff_disc_tx = quantize_money(inv["discount_amount"])
        eff_gross_tx = quantize_money(eff_net_tx + eff_disc_tx)

        eff_net_base = compute_base_currency_amount(eff_net_tx, currency_code=cur, fx_rate_used=fx, base_currency=base_currency)
        eff_disc_base = compute_base_currency_amount(eff_disc_tx, currency_code=cur, fx_rate_used=fx, base_currency=base_currency)
        eff_gross_base = quantize_money(eff_net_base + eff_disc_base)

        g_slice, d_slice, n_slice = compute_monthly_revrec_slice(
            gross_total=eff_gross_base,
            discount_total=eff_disc_base,
            net_total=eff_net_base,
            recognition_months=int(inv["recognition_months"]),
            already_recognized_gross=quantize_money(hist["g"]),
            already_recognized_discount=quantize_money(hist["d"]),
            already_recognized_net=quantize_money(hist["n"]),
            already_recognized_count=int(hist["cnt"]),
        )
        if g_slice <= Decimal("0.00") and n_slice <= Decimal("0.00"):
            continue
        tot_gross += g_slice
        tot_disc += d_slice
        tot_net += n_slice
        items_preview.append(
            {
                "invoice_id": str(inv["id"]),
                "invoice_no": inv["invoice_no"],
                "gross_amount": g_slice,
                "discount_amount": d_slice,
                "net_amount": n_slice,
            }
        )

    if dry_run:
        return {
            "idempotent_replay": False,
            "dry_run": True,
            "period_month": period_month,
            "run_date": str(eff_run_date),
            "already_run": existing_run is not None,
            "invoices_processed": len(items_preview),
            "total_gross_recognized": float(tot_gross),
            "total_discount_recognized": float(tot_disc),
            "total_net_recognized": float(tot_net),
            "items": [
                {
                    "invoice_id": it["invoice_id"],
                    "invoice_no": it["invoice_no"],
                    "gross_amount": float(it["gross_amount"]),
                    "discount_amount": float(it["discount_amount"]),
                    "net_amount": float(it["net_amount"]),
                }
                for it in items_preview
            ],
        }

    if not items_preview or tot_gross <= Decimal("0.00"):
        return {
            "idempotent_replay": False,
            "dry_run": False,
            "period_month": period_month,
            "invoices_processed": 0,
            "total_gross_recognized": 0.0,
            "total_discount_recognized": 0.0,
            "total_net_recognized": 0.0,
            "journal_entry_id": None,
        }

    idem = f"revrec:{campus_id}:{period_month}"
    run_id = (
        await db.execute(
            text(
                """
                INSERT INTO tuition_revenue_recognition_runs (
                    campus_id, academic_year_id, period_month, run_date,
                    invoices_processed, total_gross_recognized,
                    total_discount_recognized, total_net_recognized,
                    idempotency_key, created_by
                )
                VALUES (
                    :cid, :ay_id, :pm, :rdate,
                    :cnt, :gross, :disc, :net,
                    :idem, :uid
                )
                RETURNING id
                """
            ),
            {
                "cid": campus_id,
                "ay_id": academic_year_id,
                "pm": period_month,
                "rdate": eff_run_date,
                "cnt": len(items_preview),
                "gross": tot_gross,
                "disc": tot_disc,
                "net": tot_net,
                "idem": idem,
                "uid": UUID(str(actor_user_id)) if actor_user_id else None,
            },
        )
    ).scalar_one()

    for it in items_preview:
        await db.execute(
            text(
                """
                INSERT INTO tuition_revenue_recognition_items (
                    run_id, invoice_id, period_month, gross_amount, discount_amount, net_amount
                )
                VALUES (:rid, CAST(:iid AS uuid), :pm, :g, :d, :n)
                """
            ),
            {
                "rid": run_id,
                "iid": it["invoice_id"],
                "pm": period_month,
                "g": it["gross_amount"],
                "d": it["discount_amount"],
                "n": it["net_amount"],
            },
        )

    je = await post_tuition_revenue_recognition_journal(
        db,
        campus_id=campus_id,
        run_id=run_id,
        period_month=period_month,
        entry_date=eff_run_date,
        gross_recognized=tot_gross,
        discount_recognized=tot_disc,
        net_recognized=tot_net,
        created_by=actor_user_id,
        base_currency=base_currency,
        idempotency_key=idem,
    )
    await db.execute(
        text("UPDATE tuition_revenue_recognition_runs SET journal_entry_id = CAST(:je AS uuid) WHERE id = :id"),
        {"je": je["journal_entry_id"], "id": run_id},
    )
    return {
        "idempotent_replay": False,
        "dry_run": False,
        "run_id": str(run_id),
        "period_month": period_month,
        "run_date": str(eff_run_date),
        "invoices_processed": len(items_preview),
        "total_gross_recognized": float(tot_gross),
        "total_discount_recognized": float(tot_disc),
        "total_net_recognized": float(tot_net),
        "journal_entry_id": je["journal_entry_id"],
        "journal_entry": je,
    }


@tuition_router.post("/revenue-recognition/run")
async def run_tuition_revenue_recognition(
    payload: RevenueRecognitionRunRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    res = await execute_tuition_revenue_recognition(
        db,
        campus_id=payload.campus_id,
        period_month=payload.period_month,
        base_currency=(tenant.currency_code or "USD").upper(),
        academic_year_id=payload.academic_year_id,
        run_date=payload.run_date,
        dry_run=payload.dry_run,
        actor_user_id=current_user.user_id,
    )
    if not payload.dry_run:
        await db.commit()
    return res


@tuition_router.get("/revenue-recognition/runs")
async def list_tuition_revenue_recognition_runs(
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, campus_id::text AS campus_id, period_month, run_date,
                       invoices_processed, total_gross_recognized, total_discount_recognized,
                       total_net_recognized, journal_entry_id::text AS journal_entry_id, created_at
                FROM tuition_revenue_recognition_runs
                WHERE {' AND '.join(conds)}
                ORDER BY period_month DESC, created_at DESC
                LIMIT 100
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "run_date": str(r["run_date"]),
            "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"]),
            "total_gross_recognized": float(quantize_money(r["total_gross_recognized"])),
            "total_discount_recognized": float(quantize_money(r["total_discount_recognized"])),
            "total_net_recognized": float(quantize_money(r["total_net_recognized"])),
        }
        for r in rows
    ]


# ------------------------------------------------------------------
# 8. Student Account Statement (كشف حساب الطالب) & AR Aging Exports
# ------------------------------------------------------------------
async def _build_student_statement(db: AsyncSession, student_id: UUID, base_currency: str) -> dict[str, Any]:
    student = (
        await db.execute(
            text("SELECT id::text AS id, admission_no, full_name_en, full_name_ar FROM students WHERE id = :sid"),
            {"sid": student_id},
        )
    ).mappings().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")

    invs = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, invoice_no, created_at::date AS tx_date,
                       gross_amount, discount_amount, net_amount, paid_amount,
                       COALESCE(credited_amount, 0.00) AS credited_amount,
                       currency_code, status
                FROM student_invoices
                WHERE student_id = :sid AND status NOT IN ('DRAFT', 'VOIDED', 'CANCELLED')
                ORDER BY created_at ASC
                """
            ),
            {"sid": student_id},
        )
    ).mappings().all()

    rcps = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, receipt_no, paid_at::date AS tx_date,
                       amount, payment_method, currency_code, verification_status
                FROM payment_receipts
                WHERE student_id = :sid AND verification_status = 'VERIFIED'
                ORDER BY paid_at ASC
                """
            ),
            {"sid": student_id},
        )
    ).mappings().all()

    cns = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, credit_note_no, issue_date AS tx_date, amount, currency_code, reason
                FROM student_credit_notes
                WHERE student_id = :sid AND status = 'POSTED'
                ORDER BY issue_date ASC
                """
            ),
            {"sid": student_id},
        )
    ).mappings().all()

    rfds = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, refund_no, refund_date AS tx_date, amount, currency_code, refund_method, reason
                FROM student_refunds
                WHERE student_id = :sid AND status = 'POSTED'
                ORDER BY refund_date ASC
                """
            ),
            {"sid": student_id},
        )
    ).mappings().all()

    adv_bal = quantize_money(
        (
            await db.execute(
                text("SELECT COALESCE(SUM(remaining_amount), 0.00) FROM student_advances WHERE student_id = :sid AND status = 'OPEN'"),
                {"sid": student_id},
            )
        ).scalar_one()
    )

    events: list[dict[str, Any]] = []
    for i in invs:
        events.append(
            {
                "date": str(i["tx_date"]),
                "type": "INVOICE",
                "ref_no": i["invoice_no"],
                "description_en": f"Tuition Invoice {i['invoice_no']}",
                "description_ar": f"فاتورة رسوم دراسية {i['invoice_no']}",
                "debit": quantize_money(i["net_amount"]),
                "credit": Decimal("0.00"),
                "currency_code": i["currency_code"],
            }
        )
    for c in cns:
        events.append(
            {
                "date": str(c["tx_date"]),
                "type": "CREDIT_NOTE",
                "ref_no": c["credit_note_no"],
                "description_en": f"Credit Note {c['credit_note_no']}: {c['reason']}",
                "description_ar": f"إشعار دائن {c['credit_note_no']}: {c['reason']}",
                "debit": Decimal("0.00"),
                "credit": quantize_money(c["amount"]),
                "currency_code": c["currency_code"],
            }
        )
    for r in rcps:
        events.append(
            {
                "date": str(r["tx_date"]),
                "type": "PAYMENT",
                "ref_no": r["receipt_no"],
                "description_en": f"Payment Receipt {r['receipt_no']} ({r['payment_method']})",
                "description_ar": f"سند قبض {r['receipt_no']} ({r['payment_method']})",
                "debit": Decimal("0.00"),
                "credit": quantize_money(r["amount"]),
                "currency_code": r["currency_code"],
            }
        )
    for rf in rfds:
        events.append(
            {
                "date": str(rf["tx_date"]),
                "type": "REFUND",
                "ref_no": rf["refund_no"],
                "description_en": f"Refund {rf['refund_no']} ({rf['refund_method']})",
                "description_ar": f"استرداد {rf['refund_no']} ({rf['refund_method']})",
                "debit": quantize_money(rf["amount"]),
                "credit": Decimal("0.00"),
                "currency_code": rf["currency_code"],
            }
        )

    events.sort(key=lambda e: (e["date"], 0 if e["type"] == "INVOICE" else 1))
    running = Decimal("0.00")
    tot_dr = Decimal("0.00")
    tot_cr = Decimal("0.00")
    ledger_out: list[dict[str, Any]] = []
    for e in events:
        tot_dr += e["debit"]
        tot_cr += e["credit"]
        running = quantize_money(running + e["debit"] - e["credit"])
        ledger_out.append(
            {
                "date": e["date"],
                "type": e["type"],
                "ref_no": e["ref_no"],
                "description_en": e["description_en"],
                "description_ar": e["description_ar"],
                "debit": float(e["debit"]),
                "credit": float(e["credit"]),
                "running_balance": float(running),
                "currency_code": e["currency_code"],
            }
        )

    installments = await _fetch_student_installments(db, student_id)
    return {
        "student": dict(student),
        "currency_code": base_currency,
        "total_invoiced": float(sum((quantize_money(i["net_amount"]) for i in invs), Decimal("0.00"))),
        "total_paid": float(sum((quantize_money(r["amount"]) for r in rcps), Decimal("0.00"))),
        "total_credited": float(sum((quantize_money(c["amount"]) for c in cns), Decimal("0.00"))),
        "total_refunded": float(sum((quantize_money(rf["amount"]) for rf in rfds), Decimal("0.00"))),
        "advance_credit_balance": float(adv_bal),
        "closing_ar_balance": float(max(Decimal("0.00"), running)),
        "net_statement_balance": float(running),
        "entries": ledger_out,
        "installments": installments,
    }


@tuition_router.get("/students/{student_id}/statement")
async def get_student_account_statement(
    student_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    _current_user: AuthenticatedUser = Depends(require_permission("finance.invoices.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    return await _build_student_statement(db, student_id, (tenant.currency_code or "USD").upper())


def _render_html_to_pdf_or_html(html: str, filename: str) -> Response:
    try:
        import weasyprint  # type: ignore[import-untyped]

        def _data_only_fetcher(url: str) -> dict[str, Any]:
            # SCH-HIGH-003: Block all local file:// and outbound http(s):// fetches during PDF rendering.
            if url.startswith("data:"):
                return weasyprint.default_url_fetcher(url)
            raise ValueError(f"Blocked disallowed URL fetch in PDF rendering: {url[:60]!r}")

        pdf_bytes = weasyprint.HTML(string=html, url_fetcher=_data_only_fetcher).write_pdf()
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{filename}.pdf"'},
        )
    except Exception:
        return Response(
            content=html.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": f'inline; filename="{filename}.html"'},
        )


@tuition_router.get("/students/{student_id}/statement/export")
async def export_student_account_statement(
    student_id: UUID,
    format: Literal["csv", "pdf"] = Query(default="csv"),
    lang: Literal["ar", "en"] = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("portal.receipts.upload")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    # Allow finance staff or the student's linked guardian/student
    if not has_permission(current_user.permissions, "finance.invoices.read"):
        linked = (
            await db.execute(
                text(
                    """
                    SELECT 1 FROM students s
                    LEFT JOIN student_guardians sg ON sg.student_id = s.id
                    LEFT JOIN guardians g ON g.id = sg.guardian_id
                    WHERE s.id = :sid AND (s.user_id = CAST(:uid AS uuid) OR g.user_id = CAST(:uid AS uuid))
                    LIMIT 1
                    """
                ),
                {"sid": student_id, "uid": current_user.user_id},
            )
        ).scalar_one_or_none()
        if not linked:
            raise HTTPException(status_code=403, detail="Not authorized to export this student statement.")

    stmt = await _build_student_statement(db, student_id, (tenant.currency_code or "USD").upper())
    adm = stmt["student"]["admission_no"]
    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Date", "Type", "Reference", "Description", "Debit", "Credit", "Running Balance", "Currency"])
        for e in stmt["entries"]:
            writer.writerow(
                [
                    _neutralize_csv_cell(e["date"]),
                    _neutralize_csv_cell(e["type"]),
                    _neutralize_csv_cell(e["ref_no"]),
                    _neutralize_csv_cell(e["description_ar"] if lang == "ar" else e["description_en"]),
                    f"{e['debit']:.2f}",
                    f"{e['credit']:.2f}",
                    f"{e['running_balance']:.2f}",
                    _neutralize_csv_cell(e["currency_code"]),
                ]
            )
        return Response(
            content=buf.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="statement_{adm}.csv"'},
        )

    from app.modules.documents.pdf_engine import render_branded_pdf

    is_ar = lang == "ar"
    student_name = stmt["student"]["full_name_ar"] if is_ar else stmt["student"]["full_name_en"]
    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="STUDENT_ACCOUNT_STATEMENT",
        title_en=f"Student Account Statement — {stmt['student']['full_name_en']}",
        title_ar=f"كشف حساب الطالب — {stmt['student']['full_name_ar']}",
        locale=lang,
        issued_to=student_name,
        document_no=f"STMT-{adm}",
        entity_id=str(student_id),
        key_values=[
            ("الرقم الأكاديمي" if is_ar else "Admission No", str(adm)),
            ("العملة" if is_ar else "Currency", str(stmt["currency_code"])),
            (
                "الرصيد الختامي" if is_ar else "Closing AR Balance",
                f"{stmt['closing_ar_balance']:.2f} {stmt['currency_code']}",
            ),
            (
                "الرصيد الدائن المقدم" if is_ar else "Advance Credit",
                f"{stmt['advance_credit_balance']:.2f} {stmt['currency_code']}",
            ),
        ],
        table_columns=(
            ["التاريخ", "المرجع", "البيان", "مدين", "دائن", "الرصيد"]
            if is_ar
            else ["Date", "Ref", "Description", "Debit", "Credit", "Balance"]
        ),
        table_rows=[
            [
                e["date"],
                e["ref_no"],
                e["description_ar"] if is_ar else e["description_en"],
                f"{e['debit']:.2f}",
                f"{e['credit']:.2f}",
                f"{e['running_balance']:.2f}",
            ]
            for e in stmt["entries"]
        ],
        record_verification=True,
        created_by=current_user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="statement_{adm}_{lang}.pdf"',
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


@tuition_router.get("/reports/ar-aging/export")
async def export_ar_aging_report(
    format: Literal["csv", "pdf"] = Query(default="csv"),
    campus_id: UUID | None = Query(default=None),
    as_of_date: date | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    report = await compute_ar_aging(
        db,
        as_of_date=as_of_date,
        campus_id=eff_campus,
        allowed_campus_ids=allowed,
        base_currency=(tenant.currency_code or "USD").upper(),
    )
    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Invoice No", "Student EN", "Student AR", "Due Date", "Days Overdue", "Bucket", "Open Amount", "Currency"])
        for it in report["items"]:
            writer.writerow(
                [
                    _neutralize_csv_cell(it["invoice_no"]),
                    _neutralize_csv_cell(it["student_name_en"]),
                    _neutralize_csv_cell(it["student_name_ar"]),
                    _neutralize_csv_cell(it["due_date"]),
                    it["days_overdue"],
                    _neutralize_csv_cell(it["bucket"]),
                    f"{it['open_base_amount']:.2f}",
                    report["base_currency"],
                ]
            )
        return Response(
            content=buf.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="ar_aging_{report["as_of_date"]}.csv"'},
        )
    from app.modules.documents.pdf_engine import render_branded_pdf

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="AR_AGING_REPORT",
        title_en=f"AR Aging Report as of {report['as_of_date']}",
        title_ar=f"تقرير أعمار الذمم المدينة حتى {report['as_of_date']}",
        locale="ar",
        campus_id=str(eff_campus) if eff_campus else None,
        document_no=f"AR-AGING-{report['as_of_date']}",
        key_values=[
            ("تاريخ التقرير / As Of", str(report["as_of_date"])),
            ("إجمالي الذمم / Total Receivable", f"{report['total_receivable']:.2f} {report['base_currency']}"),
        ],
        table_columns=["Invoice", "Student", "Due Date", "Days Overdue", "Bucket", "Open Balance"],
        table_rows=[
            [
                it["invoice_no"],
                it["student_name_ar"] or it["student_name_en"],
                it["due_date"],
                str(it["days_overdue"]),
                it["bucket"],
                f"{it['open_base_amount']:.2f} {report['base_currency']}",
            ]
            for it in report["items"]
        ],
        landscape=True,
        record_verification=True,
        created_by=current_user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="ar_aging_{report["as_of_date"]}.pdf"',
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


# ------------------------------------------------------------------
# 9. Parent / Student Portal Schedule & Per-Installment Bank Transfer
# ------------------------------------------------------------------
@tuition_router.get("/portal/students/{student_id}/schedule")
async def get_portal_student_tuition_schedule(
    student_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("portal.receipts.upload")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns a student's itemized tuition, discounts, multi-part installment schedule & statement
    for the Family/Student Portal (enforcing guardian/student ownership).
    """
    if not has_permission(current_user.permissions, "finance.invoices.read"):
        linked = (
            await db.execute(
                text(
                    """
                    SELECT 1 FROM students s
                    LEFT JOIN student_guardians sg ON sg.student_id = s.id
                    LEFT JOIN guardians g ON g.id = sg.guardian_id
                    WHERE s.id = :sid AND (s.user_id = CAST(:uid AS uuid) OR g.user_id = CAST(:uid AS uuid))
                    LIMIT 1
                    """
                ),
                {"sid": student_id, "uid": current_user.user_id},
            )
        ).scalar_one_or_none()
        if not linked:
            raise HTTPException(status_code=403, detail="Not authorized to view this student's tuition schedule.")

    stmt = await _build_student_statement(db, student_id, (tenant.currency_code or "USD").upper())
    line_rows = (
        await db.execute(
            text(
                """
                SELECT l.id::text AS id, l.invoice_id::text AS invoice_id, si.invoice_no,
                       l.fee_category, l.description_en, l.description_ar,
                       l.quantity, l.unit_amount, l.line_total, si.currency_code
                FROM student_invoice_lines l
                JOIN student_invoices si ON si.id = l.invoice_id
                WHERE si.student_id = :sid AND si.status NOT IN ('DRAFT', 'VOIDED', 'CANCELLED')
                ORDER BY si.created_at DESC, l.id ASC
                """
            ),
            {"sid": student_id},
        )
    ).mappings().all()

    return {
        **stmt,
        "itemized_lines": [
            {
                **dict(r),
                "quantity": float(r["quantity"]),
                "unit_amount": float(quantize_money(r["unit_amount"])),
                "line_total": float(quantize_money(r["line_total"])),
            }
            for r in line_rows
        ],
    }


@tuition_router.post("/portal/bank-transfer", status_code=status.HTTP_201_CREATED)
async def submit_portal_installment_bank_transfer(
    payload: PortalInstallmentBankTransferRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("portal.receipts.upload")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Allows a guardian/student to submit a bank-transfer slip targeting a specific installment or custom partial amount."""
    idem_uuid = str(UUID(idempotency_key.strip())) if idempotency_key else str(uuid4())
    existing = (
        await db.execute(
            text("SELECT id::text AS id, receipt_no, verification_status, amount FROM payment_receipts WHERE idempotency_key = :k"),
            {"k": idem_uuid},
        )
    ).mappings().first()
    if existing:
        return {"idempotent_replay": True, **dict(existing), "amount": float(quantize_money(existing["amount"]))}

    inv = (
        await db.execute(
            text(
                """
                SELECT id, student_id, campus_id, net_amount, paid_amount, status,
                       COALESCE(currency_code, :default_cur) AS currency_code
                FROM student_invoices WHERE id = :iid
                """
            ),
            {"iid": payload.invoice_id, "default_cur": (tenant.currency_code or "USD").upper()},
        )
    ).mappings().first()
    if not inv:
        raise HTTPException(status_code=404, detail="Student invoice not found.")
    if inv["status"] in ("DRAFT", "VOIDED", "CANCELLED"):
        raise HTTPException(status_code=400, detail=f"Cannot submit transfer for {inv['status']} invoice.")

    if not has_permission(current_user.permissions, "finance.receipts.write"):
        linked = (
            await db.execute(
                text(
                    """
                    SELECT 1 FROM students s
                    LEFT JOIN student_guardians sg ON sg.student_id = s.id
                    LEFT JOIN guardians g ON g.id = sg.guardian_id
                    WHERE s.id = :sid AND (s.user_id = CAST(:uid AS uuid) OR g.user_id = CAST(:uid AS uuid))
                    LIMIT 1
                    """
                ),
                {"sid": inv["student_id"], "uid": current_user.user_id},
            )
        ).scalar_one_or_none()
        if not linked:
            raise HTTPException(status_code=403, detail="Not authorized to submit transfer for this student.")

    base_currency = (tenant.currency_code or "USD").upper()
    rcp_cur = (payload.currency_code or inv["currency_code"] or base_currency).upper()
    fx = await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=rcp_cur, as_of_date=date.today())
    amt = quantize_money(payload.amount)
    base_amt = compute_base_currency_amount(amt, currency_code=rcp_cur, fx_rate_used=fx, base_currency=base_currency)
    ref_text = payload.external_reference.strip()
    if payload.installment_id:
        ref_text = f"{ref_text} [INST:{str(payload.installment_id)[:8]}]"[:150]

    rcp_no = f"PRT-RCP-{date.today().strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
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
                    :rno, :iid, :sid, :amt, 'BANK_TRANSFER',
                    :eref, :proof, 'PENDING_VERIFICATION',
                    :cur, :fx, :base_amt,
                    CAST(:uid AS uuid), :ikey, 'PORTAL'
                )
                RETURNING id::text AS id, receipt_no, verification_status, amount
                """
            ),
            {
                "rno": rcp_no,
                "iid": inv["id"],
                "sid": inv["student_id"],
                "amt": amt,
                "eref": ref_text,
                "proof": payload.proof_attachment_url,
                "cur": rcp_cur,
                "fx": fx,
                "base_amt": base_amt,
                "uid": current_user.user_id,
                "ikey": idem_uuid,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "idempotent_replay": False,
        "id": rec["id"],
        "receipt_no": rec["receipt_no"],
        "verification_status": rec["verification_status"],
        "amount": float(quantize_money(rec["amount"])),
        "installment_id": str(payload.installment_id) if payload.installment_id else None,
    }
