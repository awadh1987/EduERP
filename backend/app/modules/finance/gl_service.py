"""Double-Entry General Ledger (GL) Service for Multi-Tenant School ERP.

Guarantees exact Decimal arithmetic, balanced journal entries (SUM(debit) == SUM(credit)),
cost-center tagging per campus, and automated accounting entries for:
- Student tuition invoices (Private PARENT vs. Public MINISTRY_GRANT)
- Scholarship & sibling discount contra-expense recognition
- Verified payment receipts (Cash, Bank Transfer, Cheque, Online Gateway, Mobile Wallet)
- Monthly payroll runs (Private local payroll accrual & disbursement)
- School store sales (Books & Uniforms)
- Trial Balance & Income Statement financial reports
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

TWO_PLACES = Decimal("0.01")
SIX_PLACES = Decimal("0.000001")
DEFAULT_BASE_CURRENCY = "YER"
DEFAULT_REPORTING_CURRENCY = "USD"
DEFAULT_FX_RATE = Decimal("530.000000")

ReferenceType = Literal[
    "INVOICE",
    "PAYMENT",
    "REFUND",
    "PAYROLL",
    "INVENTORY",
    "GRANT",
    "EQUITY",
    "CUSTODIAN",
    "AP_BILL",
    "AP_PAYMENT",
    "FIXED_ASSET",
    "DEPRECIATION",
    "CLOSING",
    "REVERSAL",
    "FX_REVAL",
    "MANUAL",
]

# Standard Chart of Accounts codes seeded by backend/seed_tenant.py & migration 0004
ACCOUNT_MAIN_CASH = "1101"
ACCOUNT_BANK_CURRENT = "1102"
ACCOUNT_ONLINE_CLEARING = "1103"
ACCOUNT_CUSTODIAN_CLEARING = "1150"
ACCOUNT_TUITION_RECEIVABLE = "1200"
ACCOUNT_MINISTRY_GRANT_RECEIVABLE = "1210"
ACCOUNT_INVENTORY_ASSET = "1300"
ACCOUNT_FIXED_ASSETS_IT = "1500"
ACCOUNT_ACCUMULATED_DEPRECIATION = "1590"
ACCOUNT_ACCOUNTS_PAYABLE = "2010"
ACCOUNT_UNEARNED_TUITION = "2100"
ACCOUNT_SALARIES_PAYABLE = "2150"
ACCOUNT_TAXES_ZAKAT_PAYABLE = "2200"
ACCOUNT_PARTNER_CAPITAL = "3100"
ACCOUNT_SHAREHOLDER_CONTRIBUTIONS = "3110"
ACCOUNT_RETAINED_SURPLUS = "3110"
ACCOUNT_TUITION_REVENUE = "4100"
ACCOUNT_SCHOLARSHIP_CONTRA_REVENUE = "4190"
ACCOUNT_TRANSPORT_REVENUE = "4200"
ACCOUNT_STORE_SALES_REVENUE = "4300"
ACCOUNT_GOVT_GRANTS_REVENUE = "4400"
ACCOUNT_FX_GAIN = "4410"
ACCOUNT_COGS = "5050"
ACCOUNT_SCHOLARSHIP_DISCOUNT_EXPENSE = "5100"
ACCOUNT_BUS_DRIVERS_WAGES = "5110"
ACCOUNT_DAILY_LABORERS_INCENTIVES = "5120"
ACCOUNT_SALARIES_EXPENSE = "5200"
ACCOUNT_TAXES_ZAKAT_EXPENSE = "5210"
ACCOUNT_CONSUMABLES_STATIONERY = "5300"
ACCOUNT_FX_LOSS = "5450"
ACCOUNT_DEPRECIATION_EXPENSE = "5500"

PAYMENT_METHOD_ASSET_ACCOUNT: dict[str, str] = {
    "CASH": ACCOUNT_MAIN_CASH,
    "BANK_TRANSFER": ACCOUNT_BANK_CURRENT,
    "CHEQUE": ACCOUNT_BANK_CURRENT,
    "ONLINE_GATEWAY": ACCOUNT_ONLINE_CLEARING,
    "MOBILE_WALLET": ACCOUNT_ONLINE_CLEARING,
}


def quantize_money(value: Decimal | float | int | str) -> Decimal:
    return Decimal(str(value)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def quantize_fx(value: Decimal | float | int | str) -> Decimal:
    return Decimal(str(value)).quantize(SIX_PLACES, rounding=ROUND_HALF_UP)


def compute_base_currency_amount(
    amount: Decimal | float | int | str,
    *,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal | float | int | str = Decimal("1.000000"),
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> Decimal:
    """Converts a transaction amount into base currency using the locked FX snapshot."""
    amt = quantize_money(amount)
    rate = quantize_fx(fx_rate_used)
    if rate <= Decimal("0"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="fx_rate_used must be strictly positive.",
        )
    if currency_code.upper() == base_currency.upper():
        return amt
    return quantize_money(amt * rate)


async def resolve_locked_fx_rate(
    db: AsyncSession,
    *,
    base_currency: str = DEFAULT_BASE_CURRENCY,
    quote_currency: str = DEFAULT_REPORTING_CURRENCY,
    as_of_date: date | None = None,
) -> Decimal:
    """Looks up the latest locked (or effective) FX rate from fx_rates, defaulting to 530.000000."""
    base = base_currency.upper()
    quote = quote_currency.upper()
    if base == quote:
        return Decimal("1.000000")
    effective = as_of_date or date.today()
    row = (
        await db.execute(
            text(
                """
                SELECT rate
                FROM fx_rates
                WHERE base_currency = :base
                  AND quote_currency = :quote
                  AND effective_date <= :effective_date
                ORDER BY (locked_at IS NOT NULL) DESC, effective_date DESC
                LIMIT 1
                """
            ),
            {"base": base, "quote": quote, "effective_date": effective},
        )
    ).scalar_one_or_none()
    if row is None:
        return DEFAULT_FX_RATE
    return quantize_fx(row)


@dataclass(frozen=True)
class JournalLineInput:
    account_code: str
    debit: Decimal = Decimal("0.00")
    credit: Decimal = Decimal("0.00")


def validate_balanced_lines(lines: list[JournalLineInput]) -> tuple[Decimal, Decimal]:
    """Validates double-entry accounting invariants before touching PostgreSQL."""
    if len(lines) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Double-entry journal requires at least two lines.",
        )

    total_debit = Decimal("0.00")
    total_credit = Decimal("0.00")

    for line in lines:
        d = quantize_money(line.debit)
        c = quantize_money(line.credit)
        if d < Decimal("0.00") or c < Decimal("0.00"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Journal line amounts cannot be negative.",
            )
        if (d > Decimal("0.00") and c > Decimal("0.00")) or (
            d == Decimal("0.00") and c == Decimal("0.00")
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Account {line.account_code}: each journal line must have either "
                    "a positive debit or a positive credit, never both or neither."
                ),
            )
        total_debit += d
        total_credit += c

    if total_debit != total_credit:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Unbalanced journal entry rejected: total_debit={total_debit} "
                f"!= total_credit={total_credit}."
            ),
        )

    return total_debit, total_credit


async def _resolve_account_ids(
    db: AsyncSession, account_codes: set[str]
) -> dict[str, UUID]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id, code, COALESCE(allow_posting, TRUE) AS allow_posting
                FROM gl_accounts
                WHERE code = ANY(:codes) AND is_active = TRUE
                """
            ),
            {"codes": list(account_codes)},
        )
    ).mappings().all()

    code_map: dict[str, UUID] = {}
    disallowed: list[str] = []
    for r in rows:
        code = str(r["code"])
        if r.get("allow_posting") is False:
            disallowed.append(code)
        else:
            code_map[code] = r["id"]

    if disallowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Cannot post directly to summary/header GL accounts: {', '.join(sorted(disallowed))}",
        )

    missing = sorted(account_codes - set(code_map.keys()))
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Missing or inactive GL accounts in Chart of Accounts: {', '.join(missing)}",
        )
    return code_map


async def _assert_open_fiscal_period(
    db: AsyncSession,
    entry_date: date,
    *,
    allow_soft_closed: bool = False,
) -> None:
    """Rejects journal postings targeting a LOCKED (or SOFT_CLOSED) fiscal period."""
    period = (
        await db.execute(
            text(
                """
                SELECT period_code, status
                FROM fiscal_periods
                WHERE :entry_date BETWEEN start_date AND end_date
                ORDER BY start_date DESC
                LIMIT 1
                """
            ),
            {"entry_date": entry_date},
        )
    ).mappings().first()
    if not period:
        return
    p_status = str(period["status"]).upper()
    if p_status == "LOCKED" or (p_status == "SOFT_CLOSED" and not allow_soft_closed):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Fiscal period '{period['period_code']}' is {p_status}; "
                f"cannot post journal entry dated {entry_date}."
            ),
        )


async def post_journal_entry(
    db: AsyncSession,
    *,
    campus_id: UUID,
    entry_date: date,
    reference_type: ReferenceType,
    reference_id: UUID | None,
    description: str,
    lines: list[JournalLineInput],
    created_by: UUID | None = None,
    entry_prefix: str = "JE",
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
    base_currency: str = DEFAULT_BASE_CURRENCY,
    reversed_entry_id: UUID | None = None,
    bypass_period_lock: bool = False,
) -> dict[str, Any]:
    """Posts an immutable, balanced double-entry journal entry with FX snapshot & fiscal-period controls."""
    total_debit, total_credit = validate_balanced_lines(lines)
    if not bypass_period_lock:
        await _assert_open_fiscal_period(
            db,
            entry_date,
            allow_soft_closed=(reference_type == "CLOSING"),
        )
    account_codes = {line.account_code for line in lines}
    account_map = await _resolve_account_ids(db, account_codes)
    norm_currency = currency_code.upper()
    norm_fx = quantize_fx(fx_rate_used)

    entry_no = f"{entry_prefix}-{entry_date.strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}"

    header = (
        await db.execute(
            text(
                """
                INSERT INTO journal_entries (
                    entry_no, campus_id, entry_date, reference_type,
                    reference_id, description, status, created_by, reversed_entry_id
                )
                VALUES (
                    :entry_no, :campus_id, :entry_date, :reference_type,
                    :reference_id, :description, 'POSTED', :created_by, :reversed_entry_id
                )
                RETURNING id, entry_no, campus_id, entry_date, reference_type, reference_id, status
                """
            ),
            {
                "entry_no": entry_no,
                "campus_id": campus_id,
                "entry_date": entry_date,
                "reference_type": reference_type,
                "reference_id": reference_id,
                "description": description.strip(),
                "created_by": created_by,
                "reversed_entry_id": reversed_entry_id,
            },
        )
    ).mappings().one()

    total_base_debit = Decimal("0.00")
    total_base_credit = Decimal("0.00")
    for line in lines:
        debit_val = quantize_money(line.debit)
        credit_val = quantize_money(line.credit)
        line_amt = debit_val if debit_val > Decimal("0.00") else credit_val
        base_amt = compute_base_currency_amount(
            line_amt,
            currency_code=norm_currency,
            fx_rate_used=norm_fx,
            base_currency=base_currency,
        )
        if debit_val > Decimal("0.00"):
            total_base_debit += base_amt
        else:
            total_base_credit += base_amt
        await db.execute(
            text(
                """
                INSERT INTO journal_lines (
                    journal_entry_id, account_id, debit, credit,
                    currency_code, fx_rate_used, base_currency_amount
                )
                VALUES (
                    :journal_entry_id, :account_id, :debit, :credit,
                    :currency_code, :fx_rate_used, :base_currency_amount
                )
                """
            ),
            {
                "journal_entry_id": header["id"],
                "account_id": account_map[line.account_code],
                "debit": debit_val,
                "credit": credit_val,
                "currency_code": norm_currency,
                "fx_rate_used": norm_fx,
                "base_currency_amount": base_amt,
            },
        )

    return {
        "journal_entry_id": str(header["id"]),
        "entry_no": header["entry_no"],
        "entry_date": str(header["entry_date"]),
        "reference_type": header["reference_type"],
        "currency_code": norm_currency,
        "fx_rate_used": float(norm_fx),
        "total_debit": float(total_debit),
        "total_credit": float(total_credit),
        "total_base_debit": float(total_base_debit),
        "total_base_credit": float(total_base_credit),
        "status": header["status"],
    }


async def reverse_journal_entry(
    db: AsyncSession,
    *,
    journal_entry_id: UUID,
    reversal_date: date,
    reason: str,
    reversed_by: UUID | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Creates an immutable mirror-image reversal entry and marks the original entry REVERSED."""
    orig = (
        await db.execute(
            text(
                """
                SELECT id, entry_no, campus_id, entry_date, reference_type, status
                FROM journal_entries
                WHERE id = :je_id
                FOR UPDATE
                """
            ),
            {"je_id": journal_entry_id},
        )
    ).mappings().first()
    if not orig:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Journal entry not found.")
    if orig["status"] != "POSTED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only POSTED journal entries can be reversed (current status: {orig['status']}).",
        )

    orig_lines = (
        await db.execute(
            text(
                """
                SELECT ga.code AS account_code, jl.debit, jl.credit,
                       COALESCE(jl.currency_code, :base_cur) AS currency_code,
                       COALESCE(jl.fx_rate_used, 1.000000) AS fx_rate_used
                FROM journal_lines jl
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE jl.journal_entry_id = :je_id
                """
            ),
            {"je_id": journal_entry_id, "base_cur": base_currency},
        )
    ).mappings().all()
    if len(orig_lines) < 2:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Original journal entry has fewer than two lines and cannot be reversed.",
        )

    mirror_lines = [
        JournalLineInput(
            account_code=str(line["account_code"]),
            debit=quantize_money(line["credit"]),
            credit=quantize_money(line["debit"]),
        )
        for line in orig_lines
    ]
    tx_currency = str(orig_lines[0]["currency_code"])
    tx_fx = quantize_fx(orig_lines[0]["fx_rate_used"])

    rev_entry = await post_journal_entry(
        db,
        campus_id=orig["campus_id"],
        entry_date=reversal_date,
        reference_type="REVERSAL",
        reference_id=orig["id"],
        description=f"Reversal of {orig['entry_no']}: {reason.strip()}",
        lines=mirror_lines,
        created_by=reversed_by,
        entry_prefix="REV-JE",
        currency_code=tx_currency,
        fx_rate_used=tx_fx,
        base_currency=base_currency,
        reversed_entry_id=orig["id"],
    )

    await db.execute(
        text("UPDATE journal_entries SET status = 'REVERSED' WHERE id = :je_id"),
        {"je_id": journal_entry_id},
    )
    return {
        "reversed_journal_entry_id": str(orig["id"]),
        "reversed_entry_no": orig["entry_no"],
        "reversal_journal_entry": rev_entry,
    }


async def post_invoice_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    invoice_id: UUID,
    invoice_no: str,
    entry_date: date,
    funding_source: str,
    gross_amount: Decimal,
    discount_amount: Decimal,
    net_amount: Decimal,
    revenue_account_code: str | None = None,
    created_by: UUID | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
) -> dict[str, Any] | None:
    """Posts invoice recognition to GL, differentiating Private tuition vs. Public Ministry grants."""
    gross = quantize_money(gross_amount)
    discount = quantize_money(discount_amount)
    net = quantize_money(net_amount)

    if gross <= Decimal("0.00"):
        return None

    is_grant = funding_source == "MINISTRY_GRANT"
    receivable_account = (
        ACCOUNT_MINISTRY_GRANT_RECEIVABLE if is_grant else ACCOUNT_TUITION_RECEIVABLE
    )
    revenue_account = revenue_account_code or (
        ACCOUNT_GOVT_GRANTS_REVENUE if is_grant else ACCOUNT_TUITION_REVENUE
    )

    lines: list[JournalLineInput] = []
    if net > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=receivable_account, debit=net))
    if discount > Decimal("0.00"):
        lines.append(
            JournalLineInput(
                account_code=ACCOUNT_SCHOLARSHIP_DISCOUNT_EXPENSE, debit=discount
            )
        )
    lines.append(JournalLineInput(account_code=revenue_account, credit=gross))

    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_date,
        reference_type="GRANT" if is_grant else "INVOICE",
        reference_id=invoice_id,
        description=f"Recognize {'Ministry Grant' if is_grant else 'Student Invoice'} {invoice_no}",
        lines=lines,
        created_by=created_by,
        entry_prefix="INV-JE",
        currency_code=currency_code,
        fx_rate_used=fx_rate_used,
    )


async def post_receipt_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    receipt_id: UUID,
    receipt_no: str,
    entry_date: date,
    amount: Decimal,
    payment_method: str,
    funding_source: str,
    created_by: UUID | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
) -> dict[str, Any]:
    """Posts verified cash/bank/gateway receipt clearing student or ministry receivable."""
    amt = quantize_money(amount)
    asset_account = PAYMENT_METHOD_ASSET_ACCOUNT.get(payment_method, ACCOUNT_MAIN_CASH)
    receivable_account = (
        ACCOUNT_MINISTRY_GRANT_RECEIVABLE
        if funding_source == "MINISTRY_GRANT"
        else ACCOUNT_TUITION_RECEIVABLE
    )

    lines = [
        JournalLineInput(account_code=asset_account, debit=amt),
        JournalLineInput(account_code=receivable_account, credit=amt),
    ]
    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_date,
        reference_type="PAYMENT",
        reference_id=receipt_id,
        description=f"Payment Receipt {receipt_no} via {payment_method}",
        lines=lines,
        created_by=created_by,
        entry_prefix="RCP-JE",
        currency_code=currency_code,
        fx_rate_used=fx_rate_used,
    )


async def post_payroll_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    payroll_run_id: UUID,
    period_month: date,
    total_net: Decimal,
    total_gross: Decimal | None = None,
    total_deductions: Decimal | None = None,
    disburse_immediately: bool = False,
    created_by: UUID | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
) -> dict[str, Any]:
    """Posts gross-to-net monthly payroll accrual (DR 5200 Gross / CR 2200 Deductions / CR 2150 Payable or 1102 Bank)."""
    net = quantize_money(total_net)
    deductions = quantize_money(total_deductions) if total_deductions is not None else Decimal("0.00")
    gross = quantize_money(total_gross) if total_gross is not None else (net + deductions)
    if gross != net + deductions:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Payroll gross ({gross}) must equal net ({net}) + deductions ({deductions}).",
        )

    credit_account = ACCOUNT_BANK_CURRENT if disburse_immediately else ACCOUNT_SALARIES_PAYABLE
    lines: list[JournalLineInput] = [
        JournalLineInput(account_code=ACCOUNT_SALARIES_EXPENSE, debit=gross),
    ]
    if deductions > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_TAXES_ZAKAT_PAYABLE, credit=deductions))
    if net > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=credit_account, credit=net))

    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=period_month,
        reference_type="PAYROLL",
        reference_id=payroll_run_id,
        description=f"Monthly Payroll Posting for {period_month.strftime('%Y-%m')}",
        lines=lines,
        created_by=created_by,
        entry_prefix="PAY-JE",
        currency_code=currency_code,
        fx_rate_used=fx_rate_used,
    )


async def post_payroll_disbursement_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    payroll_run_id: UUID,
    disbursement_date: date,
    total_net: Decimal,
    payment_method: str = "BANK_TRANSFER",
    created_by: UUID | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
) -> dict[str, Any]:
    """Clears GL 2150 Salaries Payable upon bank/cash disbursement (DR 2150 / CR 1102 or 1101)."""
    net = quantize_money(total_net)
    asset_account = PAYMENT_METHOD_ASSET_ACCOUNT.get(payment_method, ACCOUNT_BANK_CURRENT)
    lines = [
        JournalLineInput(account_code=ACCOUNT_SALARIES_PAYABLE, debit=net),
        JournalLineInput(account_code=asset_account, credit=net),
    ]
    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=disbursement_date,
        reference_type="PAYROLL",
        reference_id=payroll_run_id,
        description=f"Payroll Disbursement Settlement ({payment_method})",
        lines=lines,
        created_by=created_by,
        entry_prefix="PAYD-JE",
        currency_code=currency_code,
        fx_rate_used=fx_rate_used,
    )


async def post_inventory_sale_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    transaction_id: UUID,
    item_sku: str,
    sale_amount: Decimal,
    entry_date: date,
    cost_of_goods_sold: Decimal = Decimal("0.00"),
    paid_in_cash: bool = True,
    created_by: UUID | None = None,
) -> dict[str, Any] | None:
    """Posts commercial school store uniform/book sale and IAS 2 COGS/Inventory relief to GL."""
    amt = quantize_money(sale_amount)
    cogs = quantize_money(cost_of_goods_sold)
    if amt <= Decimal("0.00"):
        return None
    debit_account = ACCOUNT_MAIN_CASH if paid_in_cash else ACCOUNT_TUITION_RECEIVABLE
    lines = [
        JournalLineInput(account_code=debit_account, debit=amt),
        JournalLineInput(account_code=ACCOUNT_STORE_SALES_REVENUE, credit=amt),
    ]
    if cogs > Decimal("0.00"):
        lines.extend(
            [
                JournalLineInput(account_code=ACCOUNT_COGS, debit=cogs),
                JournalLineInput(account_code=ACCOUNT_INVENTORY_ASSET, credit=cogs),
            ]
        )
    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_date,
        reference_type="INVENTORY",
        reference_id=transaction_id,
        description=f"School Store Sale ({item_sku})",
        lines=lines,
        created_by=created_by,
        entry_prefix="POS-JE",
    )


async def post_inventory_stock_in_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    transaction_id: UUID,
    item_sku: str,
    total_cost: Decimal,
    entry_date: date,
    credit_account_code: str = ACCOUNT_ACCOUNTS_PAYABLE,
    created_by: UUID | None = None,
) -> dict[str, Any] | None:
    """Posts inventory receipt into GL 1300 Books & Uniforms Inventory (DR 1300 / CR 2010 AP or 1102 Bank)."""
    cost = quantize_money(total_cost)
    if cost <= Decimal("0.00"):
        return None
    lines = [
        JournalLineInput(account_code=ACCOUNT_INVENTORY_ASSET, debit=cost),
        JournalLineInput(account_code=credit_account_code, credit=cost),
    ]
    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_date,
        reference_type="INVENTORY",
        reference_id=transaction_id,
        description=f"Inventory Stock-In ({item_sku})",
        lines=lines,
        created_by=created_by,
        entry_prefix="INVN-JE",
    )


async def compute_trial_balance(
    db: AsyncSession,
    *,
    campus_id: UUID | None = None,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """Computes Base-Currency General Ledger Trial Balance across POSTED journal lines only."""
    conditions = ["je.status = 'POSTED'"]
    params: dict[str, Any] = {}
    if campus_id is not None:
        conditions.append("je.campus_id = :campus_id")
        params["campus_id"] = campus_id
    if as_of_date is not None:
        conditions.append("je.entry_date <= :as_of_date")
        params["as_of_date"] = as_of_date

    where_sql = " AND ".join(conditions)
    rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    ga.code,
                    ga.name_en,
                    ga.name_ar,
                    ga.account_type,
                    COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_debit,
                    COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_credit
                FROM journal_lines jl
                INNER JOIN journal_entries je ON je.id = jl.journal_entry_id
                INNER JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE ga.is_active = TRUE AND {where_sql}
                GROUP BY ga.id, ga.code, ga.name_en, ga.name_ar, ga.account_type
                HAVING COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) > 0
                    OR COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) > 0
                ORDER BY ga.code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    accounts: list[dict[str, Any]] = []
    grand_debit = Decimal("0.00")
    grand_credit = Decimal("0.00")

    for r in rows:
        d = quantize_money(r["total_debit"])
        c = quantize_money(r["total_credit"])
        grand_debit += d
        grand_credit += c
        net_balance = d - c if r["account_type"] in ("ASSET", "EXPENSE") else c - d
        accounts.append(
            {
                "code": r["code"],
                "name_en": r["name_en"],
                "name_ar": r["name_ar"],
                "account_type": r["account_type"],
                "total_debit": float(d),
                "total_credit": float(c),
                "net_balance": float(net_balance),
            }
        )

    return {
        "as_of_date": str(as_of_date or date.today()),
        "campus_id": str(campus_id) if campus_id else None,
        "base_currency": DEFAULT_BASE_CURRENCY,
        "accounts": accounts,
        "total_debit": float(grand_debit),
        "total_credit": float(grand_credit),
        "is_balanced": grand_debit == grand_credit,
    }


async def compute_income_statement(
    db: AsyncSession,
    *,
    start_date: date,
    end_date: date,
    campus_id: UUID | None = None,
) -> dict[str, Any]:
    """Computes Base-Currency P&L / Income Statement (REVENUE vs EXPENSE) for the selected period."""
    conditions = [
        "je.status = 'POSTED'",
        "je.entry_date >= :start_date",
        "je.entry_date <= :end_date",
        "ga.account_type IN ('REVENUE', 'EXPENSE')",
    ]
    params: dict[str, Any] = {"start_date": start_date, "end_date": end_date}
    if campus_id is not None:
        conditions.append("je.campus_id = :campus_id")
        params["campus_id"] = campus_id

    where_sql = " AND ".join(conditions)
    rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    ga.code,
                    ga.name_en,
                    ga.name_ar,
                    ga.account_type,
                    COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_debit,
                    COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_credit
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.journal_entry_id
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE {where_sql}
                GROUP BY ga.id, ga.code, ga.name_en, ga.name_ar, ga.account_type
                ORDER BY ga.code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    revenues: list[dict[str, Any]] = []
    expenses: list[dict[str, Any]] = []
    total_revenue = Decimal("0.00")
    total_expense = Decimal("0.00")

    for r in rows:
        d = quantize_money(r["total_debit"])
        c = quantize_money(r["total_credit"])
        if r["account_type"] == "REVENUE":
            amt = c - d
            total_revenue += amt
            revenues.append(
                {
                    "code": r["code"],
                    "name_en": r["name_en"],
                    "name_ar": r["name_ar"],
                    "amount": float(amt),
                }
            )
        else:
            amt = d - c
            total_expense += amt
            expenses.append(
                {
                    "code": r["code"],
                    "name_en": r["name_en"],
                    "name_ar": r["name_ar"],
                    "amount": float(amt),
                }
            )

    net_surplus = total_revenue - total_expense
    return {
        "start_date": str(start_date),
        "end_date": str(end_date),
        "campus_id": str(campus_id) if campus_id else None,
        "base_currency": DEFAULT_BASE_CURRENCY,
        "revenues": revenues,
        "expenses": expenses,
        "total_revenue": float(total_revenue),
        "total_expense": float(total_expense),
        "net_surplus": float(net_surplus),
    }


async def compute_balance_sheet(
    db: AsyncSession,
    *,
    as_of_date: date | None = None,
    campus_id: UUID | None = None,
) -> dict[str, Any]:
    """Computes Base-Currency Balance Sheet verifying Assets == Liabilities + Equity + Unclosed Net Surplus."""
    tb = await compute_trial_balance(db, campus_id=campus_id, as_of_date=as_of_date)
    assets: list[dict[str, Any]] = []
    liabilities: list[dict[str, Any]] = []
    equity: list[dict[str, Any]] = []
    total_assets = Decimal("0.00")
    total_liabilities = Decimal("0.00")
    total_equity = Decimal("0.00")
    unclosed_revenue = Decimal("0.00")
    unclosed_expense = Decimal("0.00")

    for acc in tb["accounts"]:
        bal = quantize_money(acc["net_balance"])
        acc_type = acc["account_type"]
        if acc_type == "ASSET":
            total_assets += bal
            assets.append(acc)
        elif acc_type == "LIABILITY":
            total_liabilities += bal
            liabilities.append(acc)
        elif acc_type == "EQUITY":
            total_equity += bal
            equity.append(acc)
        elif acc_type == "REVENUE":
            unclosed_revenue += bal
        elif acc_type == "EXPENSE":
            unclosed_expense += bal

    current_period_surplus = unclosed_revenue - unclosed_expense
    total_liabilities_and_equity = total_liabilities + total_equity + current_period_surplus

    return {
        "as_of_date": tb["as_of_date"],
        "campus_id": tb["campus_id"],
        "base_currency": DEFAULT_BASE_CURRENCY,
        "assets": assets,
        "liabilities": liabilities,
        "equity": equity,
        "total_assets": float(total_assets),
        "total_liabilities": float(total_liabilities),
        "total_equity": float(total_equity),
        "current_period_net_surplus": float(current_period_surplus),
        "total_liabilities_and_equity": float(total_liabilities_and_equity),
        "is_balanced": total_assets == total_liabilities_and_equity,
    }


async def compute_ar_aging(
    db: AsyncSession,
    *,
    as_of_date: date | None = None,
    campus_id: UUID | None = None,
) -> dict[str, Any]:
    """Computes Accounts Receivable Aging buckets (CURRENT, 1-30, 31-60, 61-90, 90+ days overdue)."""
    effective_date = as_of_date or date.today()
    conditions = [
        "si.status IN ('ISSUED', 'UNPAID', 'PARTIALLY_PAID', 'PARTIAL', 'OVERDUE')",
        "(si.net_amount - si.paid_amount) > 0",
    ]
    params: dict[str, Any] = {"as_of_date": effective_date}
    if campus_id is not None:
        conditions.append("si.campus_id = :campus_id")
        params["campus_id"] = campus_id

    rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    si.id,
                    si.invoice_no,
                    si.student_id,
                    s.full_name_en,
                    s.full_name_ar,
                    si.funding_source,
                    si.due_date,
                    (si.net_amount - si.paid_amount) AS open_amount,
                    COALESCE(si.currency_code, 'YER') AS currency_code,
                    COALESCE(si.fx_rate_used, 1.000000) AS fx_rate_used
                FROM student_invoices si
                JOIN students s ON s.id = si.student_id
                WHERE {' AND '.join(conditions)}
                ORDER BY si.due_date ASC
                """
            ),
            params,
        )
    ).mappings().all()

    buckets = {
        "current": Decimal("0.00"),
        "days_1_30": Decimal("0.00"),
        "days_31_60": Decimal("0.00"),
        "days_61_90": Decimal("0.00"),
        "days_90_plus": Decimal("0.00"),
    }
    items: list[dict[str, Any]] = []
    for r in rows:
        open_base = compute_base_currency_amount(
            r["open_amount"],
            currency_code=str(r["currency_code"]),
            fx_rate_used=r["fx_rate_used"],
            base_currency=DEFAULT_BASE_CURRENCY,
        )
        days_overdue = (effective_date - r["due_date"]).days
        if days_overdue <= 0:
            bucket_key = "current"
        elif days_overdue <= 30:
            bucket_key = "days_1_30"
        elif days_overdue <= 60:
            bucket_key = "days_31_60"
        elif days_overdue <= 90:
            bucket_key = "days_61_90"
        else:
            bucket_key = "days_90_plus"
        buckets[bucket_key] += open_base
        items.append(
            {
                "invoice_id": str(r["id"]),
                "invoice_no": r["invoice_no"],
                "student_id": str(r["student_id"]),
                "student_name_en": r["full_name_en"],
                "student_name_ar": r["full_name_ar"],
                "funding_source": r["funding_source"],
                "due_date": str(r["due_date"]),
                "days_overdue": max(0, days_overdue),
                "bucket": bucket_key,
                "open_base_amount": float(open_base),
            }
        )

    total_open = sum(buckets.values(), Decimal("0.00"))
    return {
        "as_of_date": str(effective_date),
        "campus_id": str(campus_id) if campus_id else None,
        "base_currency": DEFAULT_BASE_CURRENCY,
        "total_receivable": float(total_open),
        "buckets": {k: float(v) for k, v in buckets.items()},
        "items": items,
    }


async def compute_budget_vs_actual(
    db: AsyncSession,
    *,
    academic_year_id: UUID | None = None,
    campus_id: UUID | None = None,
    reporting_currency: str = DEFAULT_REPORTING_CURRENCY,
    fx_rate_override: Decimal | None = None,
) -> dict[str, Any]:
    """Computes H1, H2, and Annual Budget vs. Actual in YER & USD with CapEx vs. OpEx variance warnings."""
    ay_row = None
    if academic_year_id is not None:
        ay_row = (
            await db.execute(
                text(
                    "SELECT id, code, name_en AS name, start_date, end_date FROM academic_years WHERE id = :ay_id"
                ),
                {"ay_id": academic_year_id},
            )
        ).mappings().first()
    else:
        ay_row = (
            await db.execute(
                text(
                    """
                    SELECT id, code, name_en AS name, start_date, end_date
                    FROM academic_years
                    ORDER BY is_current DESC, start_date DESC
                    LIMIT 1
                    """
                )
            )
        ).mappings().first()

    start_dt: date = ay_row["start_date"] if ay_row else date(2026, 9, 1)
    end_dt: date = ay_row["end_date"] if ay_row else date(2027, 8, 31)
    h1_cutoff = start_dt + (end_dt - start_dt) // 2
    effective_ay_id = ay_row["id"] if ay_row else academic_year_id

    fx_rate = (
        quantize_fx(fx_rate_override)
        if fx_rate_override is not None
        else await resolve_locked_fx_rate(
            db,
            base_currency=DEFAULT_BASE_CURRENCY,
            quote_currency=reporting_currency,
            as_of_date=end_dt,
        )
    )

    budget_where = ["1 = 1"]
    budget_params: dict[str, Any] = {}
    if effective_ay_id is not None:
        budget_where.append("bl.academic_year_id = :ay_id")
        budget_params["ay_id"] = effective_ay_id
    if campus_id is not None:
        budget_where.append("bl.campus_id = :campus_id")
        budget_params["campus_id"] = campus_id

    budget_rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    bl.gl_code,
                    bl.category,
                    bl.cost_class,
                    bl.period_half,
                    COALESCE(SUM(bl.base_currency_amount), 0.00) AS planned_yer
                FROM budget_lines bl
                WHERE {' AND '.join(budget_where)}
                GROUP BY bl.gl_code, bl.category, bl.cost_class, bl.period_half
                ORDER BY bl.gl_code ASC, bl.period_half ASC
                """
            ),
            budget_params,
        )
    ).mappings().all()

    actual_where = [
        "je.status = 'POSTED'",
        "je.entry_date >= :start_dt",
        "je.entry_date <= :end_dt",
    ]
    actual_params: dict[str, Any] = {
        "start_dt": start_dt,
        "end_dt": end_dt,
        "h1_cutoff": h1_cutoff,
    }
    if campus_id is not None:
        actual_where.append("je.campus_id = :campus_id")
        actual_params["campus_id"] = campus_id

    actual_rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    ga.code AS gl_code,
                    ga.account_type,
                    CASE WHEN je.entry_date <= :h1_cutoff THEN 'H1' ELSE 'H2' END AS period_half,
                    COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_debit,
                    COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_credit
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.journal_entry_id
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE {' AND '.join(actual_where)}
                GROUP BY ga.code, ga.account_type, period_half
                """
            ),
            actual_params,
        )
    ).mappings().all()

    actual_by_gl_half: dict[tuple[str, str], Decimal] = {}
    for ar in actual_rows:
        code = str(ar["gl_code"])
        half = str(ar["period_half"])
        d = quantize_money(ar["total_debit"])
        c = quantize_money(ar["total_credit"])
        val = (c - d) if ar["account_type"] == "REVENUE" else (d - c)
        actual_by_gl_half[(code, half)] = quantize_money(val)

    def to_reporting(yer_val: Decimal) -> float:
        return float(quantize_money(yer_val / fx_rate))

    # Aggregate into per-line (gl_code + category + cost_class) H1 / H2 / Annual buckets
    grouped: dict[tuple[str, str, str], dict[str, Decimal]] = {}
    for br in budget_rows:
        key = (str(br["gl_code"]), str(br["category"]), str(br["cost_class"]))
        bucket = grouped.setdefault(
            key,
            {
                "h1_planned": Decimal("0.00"),
                "h2_planned": Decimal("0.00"),
                "h1_actual": Decimal("0.00"),
                "h2_actual": Decimal("0.00"),
            },
        )
        if br["period_half"] == "H1":
            bucket["h1_planned"] += quantize_money(br["planned_yer"])
        else:
            bucket["h2_planned"] += quantize_money(br["planned_yer"])

    # Assign each (gl_code, period_half) GL actual exactly once (pro-rata across sibling rows sharing a GL code)
    # so aggregate period totals can never double-count GL actuals (AUD-HIGH-14).
    keys_by_gl: dict[str, list[tuple[str, str, str]]] = {}
    for key in sorted(grouped.keys()):
        keys_by_gl.setdefault(key[0], []).append(key)

    for gl_code, sibling_keys in keys_by_gl.items():
        for half, p_field, a_field in (
            ("H1", "h1_planned", "h1_actual"),
            ("H2", "h2_planned", "h2_actual"),
        ):
            total_actual = actual_by_gl_half.get((gl_code, half), Decimal("0.00"))
            if total_actual == Decimal("0.00"):
                continue
            if len(sibling_keys) == 1:
                grouped[sibling_keys[0]][a_field] = total_actual
                continue
            total_planned = sum((grouped[k][p_field] for k in sibling_keys), Decimal("0.00"))
            allocated = Decimal("0.00")
            for idx, k in enumerate(sibling_keys):
                if idx == len(sibling_keys) - 1:
                    share = quantize_money(total_actual - allocated)
                elif total_planned > Decimal("0.00"):
                    share = quantize_money(total_actual * (grouped[k][p_field] / total_planned))
                else:
                    share = total_actual if idx == 0 else Decimal("0.00")
                grouped[k][a_field] = share
                allocated += share

    lines_out: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    period_totals: dict[str, dict[str, Decimal]] = {
        half: {
            "revenue_planned": Decimal("0.00"),
            "revenue_actual": Decimal("0.00"),
            "opex_planned": Decimal("0.00"),
            "opex_actual": Decimal("0.00"),
            "capex_planned": Decimal("0.00"),
            "capex_actual": Decimal("0.00"),
        }
        for half in ("H1", "H2", "ANNUAL")
    }

    for (gl_code, category, cost_class), b in sorted(grouped.items()):
        h1_p, h2_p = b["h1_planned"], b["h2_planned"]
        h1_a, h2_a = b["h1_actual"], b["h2_actual"]
        ann_p = h1_p + h2_p
        ann_a = h1_a + h2_a
        variance = ann_a - ann_p
        variance_pct = (
            float(quantize_money((variance / ann_p) * Decimal("100")))
            if ann_p > Decimal("0.00")
            else 0.0
        )

        is_revenue = category == "TUITION_REVENUE" or gl_code.startswith("4")
        if is_revenue:
            period_totals["H1"]["revenue_planned"] += h1_p
            period_totals["H1"]["revenue_actual"] += h1_a
            period_totals["H2"]["revenue_planned"] += h2_p
            period_totals["H2"]["revenue_actual"] += h2_a
            period_totals["ANNUAL"]["revenue_planned"] += ann_p
            period_totals["ANNUAL"]["revenue_actual"] += ann_a
        elif cost_class == "CAPEX":
            period_totals["H1"]["capex_planned"] += h1_p
            period_totals["H1"]["capex_actual"] += h1_a
            period_totals["H2"]["capex_planned"] += h2_p
            period_totals["H2"]["capex_actual"] += h2_a
            period_totals["ANNUAL"]["capex_planned"] += ann_p
            period_totals["ANNUAL"]["capex_actual"] += ann_a
        else:
            period_totals["H1"]["opex_planned"] += h1_p
            period_totals["H1"]["opex_actual"] += h1_a
            period_totals["H2"]["opex_planned"] += h2_p
            period_totals["H2"]["opex_actual"] += h2_a
            period_totals["ANNUAL"]["opex_planned"] += ann_p
            period_totals["ANNUAL"]["opex_actual"] += ann_a

        if not is_revenue and ann_a > ann_p and ann_p > Decimal("0.00"):
            overrun_pct = float(quantize_money(((ann_a - ann_p) / ann_p) * Decimal("100")))
            code_tag = "CAPEX_OVERRUN" if cost_class == "CAPEX" else "OPEX_OVERRUN"
            warnings.append(
                {
                    "code": code_tag,
                    "severity": "CRITICAL" if overrun_pct >= 10.0 else "WARNING",
                    "gl_code": gl_code,
                    "cost_class": cost_class,
                    "variance_yer": float(variance),
                    "variance_usd": to_reporting(variance),
                    "variance_pct": overrun_pct,
                    "message_en": f"{cost_class} overrun on GL {gl_code} ({category}): +{overrun_pct:.1f}% above annual budget.",
                    "message_ar": f"تجاوز في ميزانية {cost_class} للحساب {gl_code} ({category}) بنسبة +{overrun_pct:.1f}%.",
                }
            )
        elif is_revenue and ann_p > Decimal("0.00") and ann_a < ann_p * Decimal("0.85") and ann_a > Decimal("0.00"):
            shortfall_pct = float(quantize_money(((ann_p - ann_a) / ann_p) * Decimal("100")))
            warnings.append(
                {
                    "code": "REVENUE_SHORTFALL",
                    "severity": "WARNING",
                    "gl_code": gl_code,
                    "cost_class": "REVENUE",
                    "variance_yer": float(variance),
                    "variance_usd": to_reporting(variance),
                    "variance_pct": -shortfall_pct,
                    "message_en": f"Revenue on GL {gl_code} trails annual target by {shortfall_pct:.1f}%.",
                    "message_ar": f"إيرادات الحساب {gl_code} أقل من المستهدف السنوي بنسبة {shortfall_pct:.1f}%.",
                }
            )

        lines_out.append(
            {
                "gl_code": gl_code,
                "category": category,
                "cost_class": "REVENUE" if is_revenue else cost_class,
                "h1": {
                    "planned_yer": float(h1_p),
                    "actual_yer": float(h1_a),
                    "planned_usd": to_reporting(h1_p),
                    "actual_usd": to_reporting(h1_a),
                },
                "h2": {
                    "planned_yer": float(h2_p),
                    "actual_yer": float(h2_a),
                    "planned_usd": to_reporting(h2_p),
                    "actual_usd": to_reporting(h2_a),
                },
                "annual": {
                    "planned_yer": float(ann_p),
                    "actual_yer": float(ann_a),
                    "planned_usd": to_reporting(ann_p),
                    "actual_usd": to_reporting(ann_a),
                    "variance_yer": float(variance),
                    "variance_usd": to_reporting(variance),
                    "variance_pct": variance_pct,
                },
            }
        )

    def summarize_period(bucket: dict[str, Decimal]) -> dict[str, Any]:
        outflows_p = bucket["opex_planned"] + bucket["capex_planned"]
        outflows_a = bucket["opex_actual"] + bucket["capex_actual"]
        surplus_p = bucket["revenue_planned"] - outflows_p
        surplus_a = bucket["revenue_actual"] - outflows_a
        return {
            "revenue_planned_yer": float(bucket["revenue_planned"]),
            "revenue_actual_yer": float(bucket["revenue_actual"]),
            "revenue_planned_usd": to_reporting(bucket["revenue_planned"]),
            "revenue_actual_usd": to_reporting(bucket["revenue_actual"]),
            "opex_planned_yer": float(bucket["opex_planned"]),
            "opex_actual_yer": float(bucket["opex_actual"]),
            "opex_planned_usd": to_reporting(bucket["opex_planned"]),
            "opex_actual_usd": to_reporting(bucket["opex_actual"]),
            "capex_planned_yer": float(bucket["capex_planned"]),
            "capex_actual_yer": float(bucket["capex_actual"]),
            "capex_planned_usd": to_reporting(bucket["capex_planned"]),
            "capex_actual_usd": to_reporting(bucket["capex_actual"]),
            "total_outflows_planned_yer": float(outflows_p),
            "total_outflows_actual_yer": float(outflows_a),
            "total_outflows_planned_usd": to_reporting(outflows_p),
            "total_outflows_actual_usd": to_reporting(outflows_a),
            "net_surplus_planned_yer": float(surplus_p),
            "net_surplus_actual_yer": float(surplus_a),
            "net_surplus_planned_usd": to_reporting(surplus_p),
            "net_surplus_actual_usd": to_reporting(surplus_a),
        }

    return {
        "academic_year": ay_row["name"] if ay_row else "2026-2027",
        "academic_year_id": str(effective_ay_id) if effective_ay_id else None,
        "campus_id": str(campus_id) if campus_id else None,
        "base_currency": DEFAULT_BASE_CURRENCY,
        "reporting_currency": reporting_currency.upper(),
        "locked_fx_rate": float(fx_rate),
        "periods": {
            "H1": summarize_period(period_totals["H1"]),
            "H2": summarize_period(period_totals["H2"]),
            "annual": summarize_period(period_totals["ANNUAL"]),
        },
        "lines": lines_out,
        "variance_warnings": warnings,
    }
