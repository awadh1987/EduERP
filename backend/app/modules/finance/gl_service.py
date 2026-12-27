"""Double-Entry General Ledger (GL) Service for Multi-Tenant School ERP.

Guarantees exact Decimal arithmetic, balanced journal entries (SUM(debit) == SUM(credit) in base
currency, and in transaction currency for single-currency entries), campus tagging, and automated
accounting entries for tuition invoices, receipts (with realized FX), payroll, store sales,
fixed assets, approvals and manual journals.

Accounting Phase 0 controls (docs/accounting-audit/11-Recommended-Implementation-Roadmap.md):
  * Ledger = journal entries in status POSTED **or** REVERSED. A reversed original is never dropped
    from reports; its mirror reversal (dated in the reversal period) nets it to zero (ACC-C01).
  * Posting requires an OPEN fiscal period covering the entry date (ACC-H06).
  * FX rates must exist in ``fx_rates``; there is no silent fallback rate (ACC-H11 / ACC-C06).
  * Manual journals follow DRAFT -> PENDING_APPROVAL -> POSTED with creator != approver (ACC-C05).
  * Every posting can carry an idempotency key (unique in DB) so it can never double-post.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

TWO_PLACES = Decimal("0.01")
SIX_PLACES = Decimal("0.000001")
DEFAULT_BASE_CURRENCY = "YER"
DEFAULT_REPORTING_CURRENCY = "USD"

# Journal statuses that make up the General Ledger. REVERSED originals stay in the ledger; their
# REVERSAL mirror entries offset them in the reversal period.
LEDGER_STATUSES: tuple[str, ...] = ("POSTED", "REVERSED")
LEDGER_STATUS_SQL = "('POSTED', 'REVERSED')"

ADJUSTMENT_TYPES: tuple[str, ...] = ("STANDARD", "OPENING_BALANCE", "SYSTEM_ADJUSTMENT")
CONTROL_OVERRIDE_ADJUSTMENT_TYPES: frozenset[str] = frozenset({"OPENING_BALANCE", "SYSTEM_ADJUSTMENT"})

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
    "CREDIT_NOTE",
    "REVENUE_RECOGNITION",
    "LATE_FEE",
    "ADVANCE",
    "BANK_TRANSFER",
    "CHEQUE",
    "PETTY_CASH",
    "CANTEEN",
    "LIBRARY_FINE",
    "OPENING",
]

# Standard Chart of Accounts codes seeded by backend/seed_tenant.py & migrations 0004 / 0017 / 0019
ACCOUNT_MAIN_CASH = "1101"
ACCOUNT_BANK_CURRENT = "1102"
ACCOUNT_ONLINE_CLEARING = "1103"
ACCOUNT_PETTY_CASH = "1104"
ACCOUNT_PDC_RECEIVABLE = "1105"
ACCOUNT_CUSTODIAN_CLEARING = "1150"
ACCOUNT_TUITION_RECEIVABLE = "1200"
ACCOUNT_MINISTRY_GRANT_RECEIVABLE = "1210"
ACCOUNT_INVENTORY_ASSET = "1300"
ACCOUNT_FIXED_ASSETS_IT = "1500"
ACCOUNT_ACCUMULATED_DEPRECIATION = "1590"
ACCOUNT_ACCOUNTS_PAYABLE = "2010"
ACCOUNT_PDC_PAYABLE = "2020"
ACCOUNT_UNEARNED_TUITION = "2100"
ACCOUNT_SALARIES_PAYABLE = "2150"
ACCOUNT_TAXES_ZAKAT_PAYABLE = "2200"
ACCOUNT_WALLET_DEPOSITS = "2310"
ACCOUNT_UNALLOCATED_RECEIPTS = "2320"
ACCOUNT_PARTNER_CAPITAL = "3100"
ACCOUNT_SHAREHOLDER_CONTRIBUTIONS = "3110"
ACCOUNT_ENDOWMENT_RESTRICTED_FUNDS = "3115"
ACCOUNT_RETAINED_SURPLUS = "3110"
ACCOUNT_RETAINED_EARNINGS = "3200"
ACCOUNT_TUITION_REVENUE = "4100"
ACCOUNT_GOVT_APPROPRIATIONS = "4115"
ACCOUNT_DONOR_SPONSORED_TUITION = "4125"
ACCOUNT_CORPORATE_TEAM_REVENUE = "4130"
ACCOUNT_LIBRARY_FINES_REVENUE = "4150"
ACCOUNT_CANTEEN_SALES_REVENUE = "4160"
ACCOUNT_SCHOLARSHIP_CONTRA_REVENUE = "4190"
ACCOUNT_TRANSPORT_REVENUE = "4200"
ACCOUNT_STORE_SALES_REVENUE = "4300"
ACCOUNT_GOVT_GRANTS_REVENUE = "4400"
ACCOUNT_FX_GAIN = "4410"
ACCOUNT_ASSET_DISPOSAL_GAIN = "4420"
ACCOUNT_COGS = "5050"
ACCOUNT_SCHOLARSHIP_DISCOUNT_EXPENSE = "5100"
ACCOUNT_BUS_DRIVERS_WAGES = "5110"
ACCOUNT_DAILY_LABORERS_INCENTIVES = "5120"
ACCOUNT_SALARIES_EXPENSE = "5200"
ACCOUNT_TAXES_ZAKAT_EXPENSE = "5210"
ACCOUNT_CONSUMABLES_STATIONERY = "5300"
ACCOUNT_FX_LOSS = "5450"
ACCOUNT_ASSET_DISPOSAL_LOSS = "5460"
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


def fx_rate_missing_error(base: str, quote: str, effective: date) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=(
            f"[FX_RATE_MISSING] No effective exchange rate {quote}->{base} on or before {effective}. "
            "Record the rate in fx_rates (POST /api/v1/finance/fx-rates) before posting; "
            "no fallback rate is applied."
        ),
    )


async def resolve_locked_fx_rate(
    db: AsyncSession,
    *,
    base_currency: str = DEFAULT_BASE_CURRENCY,
    quote_currency: str = DEFAULT_REPORTING_CURRENCY,
    as_of_date: date | None = None,
) -> Decimal:
    """Returns base-currency units per 1 quote-currency unit from fx_rates (effective-dated).

    Raises HTTP 422 ``FX_RATE_MISSING`` when no rate exists. There is deliberately no silent
    fallback rate (docs/accounting-audit ACC-H11).
    """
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
                ORDER BY effective_date DESC, (locked_at IS NOT NULL) DESC
                LIMIT 1
                """
            ),
            {"base": base, "quote": quote, "effective_date": effective},
        )
    ).scalar_one_or_none()
    if row is None:
        raise fx_rate_missing_error(base, quote, effective)
    rate = quantize_fx(row)
    if rate <= Decimal("0"):
        raise fx_rate_missing_error(base, quote, effective)
    return rate


@dataclass(frozen=True)
class JournalLineInput:
    account_code: str
    debit: Decimal = Decimal("0.00")
    credit: Decimal = Decimal("0.00")
    currency_code: str | None = None
    fx_rate_used: Decimal | None = None
    base_amount: Decimal | None = None
    cost_center_id: UUID | None = None


def validate_balanced_lines(
    lines: list[JournalLineInput],
    require_transaction_balance: bool = True,
) -> tuple[Decimal, Decimal]:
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

    if require_transaction_balance and total_debit != total_credit:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Unbalanced journal entry rejected: total_debit={total_debit} "
                f"!= total_credit={total_credit}."
            ),
        )

    return total_debit, total_credit


async def _resolve_account_ids(
    db: AsyncSession,
    account_codes: set[str],
    *,
    block_control_accounts: bool = False,
) -> dict[str, UUID]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id, code,
                       COALESCE(allow_posting, TRUE) AS allow_posting,
                       COALESCE(is_control_account, FALSE) AS is_control_account
                FROM gl_accounts
                WHERE code = ANY(:codes) AND is_active = TRUE
                """
            ),
            {"codes": list(account_codes)},
        )
    ).mappings().all()

    code_map: dict[str, UUID] = {}
    disallowed: list[str] = []
    control: list[str] = []
    for r in rows:
        code = str(r["code"])
        if r.get("allow_posting") is False:
            disallowed.append(code)
        elif block_control_accounts and r.get("is_control_account") is True:
            control.append(code)
        else:
            code_map[code] = r["id"]

    if disallowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Cannot post directly to summary/header GL accounts: {', '.join(sorted(disallowed))}",
        )
    if control:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "[CONTROL_ACCOUNT_BLOCKED] Manual journals cannot post to control accounts "
                f"({', '.join(sorted(control))}). Use the owning sub-ledger, or mark the journal as an "
                "authorized OPENING_BALANCE / SYSTEM_ADJUSTMENT."
            ),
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
    campus_id: UUID | str | None = None,
    allow_soft_closed: bool = False,
) -> None:
    """Requires an OPEN fiscal period covering ``entry_date`` for ``campus_id`` (campus override takes precedence over tenant-wide)."""
    if campus_id is not None:
        period = (
            await db.execute(
                text(
                    """
                    SELECT period_code, status, campus_id
                    FROM fiscal_periods
                    WHERE :entry_date BETWEEN start_date AND end_date
                      AND (campus_id = CAST(:cid AS uuid) OR campus_id IS NULL)
                    ORDER BY (campus_id IS NULL) ASC, start_date DESC
                    LIMIT 1
                    """
                ),
                {"entry_date": entry_date, "cid": str(campus_id)},
            )
        ).mappings().first()
    else:
        period = (
            await db.execute(
                text(
                    """
                    SELECT period_code, status, campus_id
                    FROM fiscal_periods
                    WHERE :entry_date BETWEEN start_date AND end_date
                      AND campus_id IS NULL
                    ORDER BY start_date DESC
                    LIMIT 1
                    """
                ),
                {"entry_date": entry_date},
            )
        ).mappings().first()
    if not period:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"[FISCAL_PERIOD_UNDEFINED] No fiscal period is defined for {entry_date}; "
                "create and open the period before posting."
            ),
        )
    p_status = str(period["status"]).upper()
    if p_status == "OPEN" or (p_status == "SOFT_CLOSED" and allow_soft_closed):
        return
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            f"[FISCAL_PERIOD_CLOSED] Fiscal period '{period['period_code']}' is {p_status}; "
            f"cannot post journal entry dated {entry_date}."
        ),
    )


@dataclass(frozen=True)
class _ResolvedLine:
    account_code: str
    debit: Decimal
    credit: Decimal
    currency_code: str
    fx_rate_used: Decimal
    base_amount: Decimal
    cost_center_id: UUID | None = None


async def _resolve_lines(
    db: AsyncSession,
    lines: list[JournalLineInput],
    *,
    header_currency: str,
    header_fx_rate: Decimal | None,
    base_currency: str,
    entry_date: date,
) -> list[_ResolvedLine]:
    """Resolves per-line currency/FX/base amounts and enforces base-currency balance."""
    base = base_currency.upper()
    header_cur = header_currency.upper()
    rate_cache: dict[str, Decimal] = {base: Decimal("1.000000")}
    if header_fx_rate is not None:
        rate_cache[header_cur] = quantize_fx(header_fx_rate) if header_cur != base else Decimal("1.000000")

    currencies = {(ln.currency_code or header_cur).upper() for ln in lines}
    single_currency = len(currencies) == 1
    validate_balanced_lines(lines, require_transaction_balance=single_currency)

    resolved: list[_ResolvedLine] = []
    for ln in lines:
        cur = (ln.currency_code or header_cur).upper()
        if ln.fx_rate_used is not None:
            rate = Decimal("1.000000") if cur == base else quantize_fx(ln.fx_rate_used)
        else:
            if cur not in rate_cache:
                rate_cache[cur] = await resolve_locked_fx_rate(
                    db, base_currency=base, quote_currency=cur, as_of_date=entry_date
                )
            rate = rate_cache[cur]
        d = quantize_money(ln.debit)
        c = quantize_money(ln.credit)
        amt = d if d > Decimal("0.00") else c
        base_amt = (
            quantize_money(ln.base_amount)
            if ln.base_amount is not None
            else compute_base_currency_amount(amt, currency_code=cur, fx_rate_used=rate, base_currency=base)
        )
        if base_amt <= Decimal("0.00"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Account {ln.account_code}: base-currency amount rounds to zero.",
            )
        resolved.append(_ResolvedLine(ln.account_code, d, c, cur, rate, base_amt, ln.cost_center_id))

    base_debit = sum((r.base_amount for r in resolved if r.debit > 0), Decimal("0.00"))
    base_credit = sum((r.base_amount for r in resolved if r.credit > 0), Decimal("0.00"))
    diff = base_debit - base_credit
    if diff != Decimal("0.00"):
        tolerance = TWO_PLACES * len(resolved)
        if single_currency and abs(diff) <= tolerance:
            # Allocate per-line FX rounding difference to the largest line on the short side.
            side_is_debit = diff < 0
            idx = max(
                (i for i, r in enumerate(resolved) if (r.debit > 0) == side_is_debit),
                key=lambda i: resolved[i].base_amount,
            )
            r = resolved[idx]
            resolved[idx] = _ResolvedLine(
                r.account_code, r.debit, r.credit, r.currency_code, r.fx_rate_used, r.base_amount + abs(diff), r.cost_center_id
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Unbalanced journal entry rejected in base currency {base}: "
                    f"base_debit={base_debit} != base_credit={base_credit}."
                ),
            )
    return resolved


async def _journal_entry_summary(db: AsyncSession, journal_entry_id: UUID | str) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT je.id, je.entry_no, je.entry_date, je.reference_type, je.reference_id, je.status,
                       je.idempotency_key, je.adjustment_type,
                       COALESCE(SUM(jl.debit), 0) AS total_debit,
                       COALESCE(SUM(jl.credit), 0) AS total_credit,
                       COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0 END), 0) AS base_debit,
                       COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0 END), 0) AS base_credit,
                       MIN(jl.currency_code) AS currency_code,
                       MIN(jl.fx_rate_used) AS fx_rate_used
                FROM journal_entries je
                LEFT JOIN journal_lines jl ON jl.journal_entry_id = je.id
                WHERE je.id = CAST(:id AS uuid)
                GROUP BY je.id
                """
            ),
            {"id": str(journal_entry_id)},
        )
    ).mappings().one()
    return {
        "journal_entry_id": str(row["id"]),
        "entry_no": row["entry_no"],
        "entry_date": str(row["entry_date"]),
        "reference_type": row["reference_type"],
        "reference_id": str(row["reference_id"]) if row["reference_id"] else None,
        "currency_code": row["currency_code"],
        "fx_rate_used": float(row["fx_rate_used"] or 1),
        "total_debit": float(row["total_debit"]),
        "total_credit": float(row["total_credit"]),
        "total_base_debit": float(row["base_debit"]),
        "total_base_credit": float(row["base_credit"]),
        "status": row["status"],
        "idempotency_key": row["idempotency_key"],
        "adjustment_type": row["adjustment_type"],
    }


async def find_journal_by_idempotency_key(db: AsyncSession, idempotency_key: str) -> dict[str, Any] | None:
    je_id = (
        await db.execute(
            text("SELECT id FROM journal_entries WHERE idempotency_key = :k"),
            {"k": idempotency_key},
        )
    ).scalar_one_or_none()
    if je_id is None:
        return None
    summary = await _journal_entry_summary(db, je_id)
    summary["idempotent_replay"] = True
    return summary


async def post_journal_entry(
    db: AsyncSession,
    *,
    campus_id: UUID,
    entry_date: date,
    reference_type: ReferenceType,
    reference_id: UUID | None,
    description: str,
    lines: list[JournalLineInput],
    created_by: UUID | str | None = None,
    entry_prefix: str = "JE",
    currency_code: str | None = None,
    fx_rate_used: Decimal | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
    reversed_entry_id: UUID | None = None,
    bypass_period_lock: bool = False,
    idempotency_key: str | None = None,
    approved_by: UUID | str | None = None,
    adjustment_type: str = "STANDARD",
    target_status: Literal["POSTED", "DRAFT", "PENDING_APPROVAL"] = "POSTED",
    block_control_accounts: bool = False,
) -> dict[str, Any]:
    """Creates a balanced journal entry (POSTED by default) with FX snapshot, period and idempotency controls.

    Lines are inserted while the header is DRAFT, then the header is transitioned to ``target_status``;
    the deferred DB constraint triggers re-verify balance at COMMIT.
    """
    if idempotency_key:
        existing = await find_journal_by_idempotency_key(db, idempotency_key)
        if existing is not None:
            return existing

    if adjustment_type not in ADJUSTMENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid adjustment_type '{adjustment_type}'.",
        )
    base = base_currency.upper()
    header_cur = (currency_code or base).upper()
    resolved = await _resolve_lines(
        db,
        lines,
        header_currency=header_cur,
        header_fx_rate=fx_rate_used,
        base_currency=base,
        entry_date=entry_date,
    )
    if target_status == "POSTED" and not bypass_period_lock:
        await _assert_open_fiscal_period(
            db,
            entry_date,
            campus_id=campus_id,
            allow_soft_closed=(reference_type == "CLOSING"),
        )
    account_map = await _resolve_account_ids(
        db, {r.account_code for r in resolved}, block_control_accounts=block_control_accounts
    )

    entry_no = f"{entry_prefix}-{entry_date.strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}"
    header = (
        await db.execute(
            text(
                """
                INSERT INTO journal_entries (
                    entry_no, campus_id, entry_date, reference_type,
                    reference_id, description, status, created_by, reversed_entry_id,
                    idempotency_key, adjustment_type
                )
                VALUES (
                    :entry_no, :campus_id, :entry_date, :reference_type,
                    :reference_id, :description, 'DRAFT', :created_by, :reversed_entry_id,
                    :idempotency_key, :adjustment_type
                )
                RETURNING id
                """
            ),
            {
                "entry_no": entry_no,
                "campus_id": campus_id,
                "entry_date": entry_date,
                "reference_type": reference_type,
                "reference_id": reference_id,
                "description": description.strip(),
                "created_by": UUID(str(created_by)) if created_by else None,
                "reversed_entry_id": reversed_entry_id,
                "idempotency_key": idempotency_key,
                "adjustment_type": adjustment_type,
            },
        )
    ).mappings().one()
    je_id = header["id"]

    for r in resolved:
        await db.execute(
            text(
                """
                INSERT INTO journal_lines (
                    journal_entry_id, account_id, debit, credit,
                    currency_code, fx_rate_used, base_currency_amount, cost_center_id
                )
                VALUES (
                    :journal_entry_id, :account_id, :debit, :credit,
                    :currency_code, :fx_rate_used, :base_currency_amount, :cost_center_id
                )
                """
            ),
            {
                "journal_entry_id": je_id,
                "account_id": account_map[r.account_code],
                "debit": r.debit,
                "credit": r.credit,
                "currency_code": r.currency_code,
                "fx_rate_used": r.fx_rate_used,
                "base_currency_amount": r.base_amount,
                "cost_center_id": r.cost_center_id,
            },
        )

    if target_status == "POSTED":
        await db.execute(
            text(
                """
                UPDATE journal_entries
                SET status = 'POSTED', posted_at = NOW(),
                    approved_by = :approved_by,
                    approved_at = CASE WHEN :has_approver THEN NOW() ELSE NULL END
                WHERE id = :id
                """
            ),
            {
                "id": je_id,
                "approved_by": UUID(str(approved_by)) if approved_by else None,
                "has_approver": approved_by is not None,
            },
        )
    elif target_status == "PENDING_APPROVAL":
        await db.execute(
            text("UPDATE journal_entries SET status = 'PENDING_APPROVAL', submitted_at = NOW() WHERE id = :id"),
            {"id": je_id},
        )

    summary = await _journal_entry_summary(db, je_id)
    summary["currency_code"] = header_cur
    summary["idempotent_replay"] = False
    return summary


async def _lock_journal_entry(db: AsyncSession, journal_entry_id: UUID | str) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id, entry_no, campus_id, entry_date, reference_type, status, created_by,
                       adjustment_type
                FROM journal_entries
                WHERE id = CAST(:id AS uuid)
                FOR UPDATE
                """
            ),
            {"id": str(journal_entry_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Journal entry not found.")
    return dict(row)


async def submit_journal_entry(
    db: AsyncSession, *, journal_entry_id: UUID | str, submitted_by: UUID | str
) -> dict[str, Any]:
    """DRAFT -> PENDING_APPROVAL (by its creator)."""
    je = await _lock_journal_entry(db, journal_entry_id)
    if je["status"] != "DRAFT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only DRAFT journals can be submitted (current status: {je['status']}).",
        )
    if je["created_by"] is not None and str(je["created_by"]) != str(submitted_by):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the preparer can submit a draft journal for approval.",
        )
    await db.execute(
        text("UPDATE journal_entries SET status = 'PENDING_APPROVAL', submitted_at = NOW() WHERE id = CAST(:id AS uuid)"),
        {"id": str(journal_entry_id)},
    )
    return await _journal_entry_summary(db, journal_entry_id)


async def approve_and_post_journal_entry(
    db: AsyncSession, *, journal_entry_id: UUID | str, approver_id: UUID | str
) -> dict[str, Any]:
    """PENDING_APPROVAL -> POSTED with Segregation of Duties (preparer != approver) and period check."""
    je = await _lock_journal_entry(db, journal_entry_id)
    if je["status"] == "POSTED":
        summary = await _journal_entry_summary(db, journal_entry_id)
        summary["idempotent_replay"] = True
        return summary
    if je["status"] != "PENDING_APPROVAL":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only PENDING_APPROVAL journals can be approved (current status: {je['status']}).",
        )
    if je["created_by"] is not None and str(je["created_by"]) == str(approver_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="[SOD_VIOLATION] Segregation of Duties: the preparer of a journal cannot approve or post it.",
        )
    await _assert_open_fiscal_period(db, je["entry_date"], campus_id=je.get("campus_id"))
    codes = (
        await db.execute(
            text(
                """
                SELECT DISTINCT ga.code
                FROM journal_lines jl JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE jl.journal_entry_id = CAST(:id AS uuid)
                """
            ),
            {"id": str(journal_entry_id)},
        )
    ).scalars().all()
    await _resolve_account_ids(
        db,
        {str(c) for c in codes},
        block_control_accounts=(je["reference_type"] == "MANUAL" and je["adjustment_type"] == "STANDARD"),
    )
    await db.execute(
        text(
            """
            UPDATE journal_entries
            SET status = 'POSTED', approved_by = CAST(:uid AS uuid), approved_at = NOW(), posted_at = NOW()
            WHERE id = CAST(:id AS uuid)
            """
        ),
        {"id": str(journal_entry_id), "uid": str(approver_id)},
    )
    summary = await _journal_entry_summary(db, journal_entry_id)
    summary["idempotent_replay"] = False
    return summary


async def reject_journal_entry(
    db: AsyncSession, *, journal_entry_id: UUID | str, rejected_by: UUID | str, reason: str
) -> dict[str, Any]:
    je = await _lock_journal_entry(db, journal_entry_id)
    if je["status"] not in ("PENDING_APPROVAL", "DRAFT"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only DRAFT or PENDING_APPROVAL journals can be rejected (current status: {je['status']}).",
        )
    if je["status"] == "PENDING_APPROVAL" and je["created_by"] is not None and str(je["created_by"]) == str(rejected_by):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="[SOD_VIOLATION] The preparer cannot review their own journal.",
        )
    await db.execute(
        text(
            """
            UPDATE journal_entries
            SET status = 'REJECTED', rejected_by = CAST(:uid AS uuid), rejected_at = NOW(),
                rejection_reason = :reason
            WHERE id = CAST(:id AS uuid)
            """
        ),
        {"id": str(journal_entry_id), "uid": str(rejected_by), "reason": reason.strip()},
    )
    return await _journal_entry_summary(db, journal_entry_id)


async def reverse_journal_entry(
    db: AsyncSession,
    *,
    journal_entry_id: UUID,
    reversal_date: date,
    reason: str,
    reversed_by: UUID | str | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Posts an exact mirror reversal (same currencies, rates and base amounts) dated ``reversal_date``.

    The original stays in the ledger (status REVERSED is a flag only), so a same-period reversal nets
    to zero and a cross-period reversal never changes the original (possibly locked) period.
    """
    orig = await _lock_journal_entry(db, journal_entry_id)
    if orig["status"] != "POSTED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only POSTED journal entries can be reversed (current status: {orig['status']}).",
        )
    if reversal_date < orig["entry_date"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Reversal date {reversal_date} cannot precede the original entry date {orig['entry_date']}.",
        )

    orig_lines = (
        await db.execute(
            text(
                """
                SELECT ga.code AS account_code, jl.debit, jl.credit,
                       COALESCE(jl.currency_code, :base_cur) AS currency_code,
                       COALESCE(jl.fx_rate_used, 1.000000) AS fx_rate_used,
                       COALESCE(jl.base_currency_amount, GREATEST(jl.debit, jl.credit)) AS base_amount,
                       jl.cost_center_id
                FROM journal_lines jl
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE jl.journal_entry_id = :je_id
                """
            ),
            {"je_id": journal_entry_id, "base_cur": base_currency.upper()},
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
            currency_code=str(line["currency_code"]),
            fx_rate_used=quantize_fx(line["fx_rate_used"]),
            base_amount=quantize_money(line["base_amount"]),
            cost_center_id=line["cost_center_id"],
        )
        for line in orig_lines
    ]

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
        currency_code=str(orig_lines[0]["currency_code"]),
        base_currency=base_currency,
        reversed_entry_id=orig["id"],
        idempotency_key=f"reversal:{orig['id']}",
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
    created_by: UUID | str | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal | None = Decimal("1.000000"),
    base_currency: str = DEFAULT_BASE_CURRENCY,
    idempotency_key: str | None = None,
    defer_revenue: bool = True,
) -> dict[str, Any] | None:
    """Posts student invoice recognition to GL under IFRS 15 (ACC-C04).

    - Private deferred tuition (``defer_revenue=True``): posts DR 1200 Student Tuition Receivable (net)
      / CR 2100 Unearned Tuition Revenue (net). Zero premature P&L revenue on invoice issue date;
      gross tuition (4100) and contra-revenue discounts (4190) are recognized proportionally during
      monthly IFRS 15 Revenue Recognition Runs.
    - Non-deferred point-in-time fees (books/uniforms/registration) or Ministry Grants:
      DR 1200/1210 (net) + DR 4190 Tuition Discounts Contra-Revenue (discount) / CR revenue (gross).
      Discounts NEVER hit 5100 operating expense.
    """
    gross = quantize_money(gross_amount)
    discount = quantize_money(discount_amount)
    net = quantize_money(net_amount)

    if gross <= Decimal("0.00"):
        return None

    is_grant = funding_source == "MINISTRY_GRANT"
    receivable_account = (
        ACCOUNT_MINISTRY_GRANT_RECEIVABLE if is_grant else ACCOUNT_TUITION_RECEIVABLE
    )

    lines: list[JournalLineInput] = []
    if defer_revenue and not is_grant:
        if net <= Decimal("0.00"):
            return None
        lines.append(JournalLineInput(account_code=receivable_account, debit=net))
        lines.append(JournalLineInput(account_code=ACCOUNT_UNEARNED_TUITION, credit=net))
        desc = f"Defer Student Tuition Invoice {invoice_no} (IFRS 15 Contract Liability)"
    else:
        revenue_account = revenue_account_code or (
            ACCOUNT_GOVT_GRANTS_REVENUE if is_grant else ACCOUNT_TUITION_REVENUE
        )
        if net > Decimal("0.00"):
            lines.append(JournalLineInput(account_code=receivable_account, debit=net))
        if discount > Decimal("0.00"):
            lines.append(
                JournalLineInput(
                    account_code=ACCOUNT_SCHOLARSHIP_CONTRA_REVENUE, debit=discount
                )
            )
        lines.append(JournalLineInput(account_code=revenue_account, credit=gross))
        desc = f"Recognize {'Ministry Grant' if is_grant else 'Student Invoice'} {invoice_no}"

    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_date,
        reference_type="GRANT" if is_grant else "INVOICE",
        reference_id=invoice_id,
        description=desc,
        lines=lines,
        created_by=created_by,
        entry_prefix="INV-JE",
        currency_code=currency_code,
        fx_rate_used=fx_rate_used,
        base_currency=base_currency,
        idempotency_key=idempotency_key,
    )


async def post_tuition_revenue_recognition_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    run_id: UUID,
    period_month: str,
    entry_date: date,
    gross_recognized: Decimal,
    discount_recognized: Decimal,
    net_recognized: Decimal,
    created_by: UUID | str | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Posts IFRS 15 monthly amortization of Unearned Tuition (2100) into Tuition Revenue (4100)
    with Discounts recognized as Contra-Revenue (4190):
      DR 2100 Unearned Tuition Revenue (net_recognized)
      DR 4190 Scholarships & Discounts Contra-Revenue (discount_recognized, if > 0)
      CR 4100 Tuition Fee Revenue (gross_recognized)
    """
    gross = quantize_money(gross_recognized)
    disc = quantize_money(discount_recognized)
    net = quantize_money(net_recognized)
    if net + disc != gross:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Revenue recognition imbalance: net ({net}) + discount ({disc}) != gross ({gross}).",
        )
    if gross <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Revenue recognition gross amount must be positive.",
        )

    lines: list[JournalLineInput] = []
    if net > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_UNEARNED_TUITION, debit=net))
    if disc > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_SCHOLARSHIP_CONTRA_REVENUE, debit=disc))
    lines.append(JournalLineInput(account_code=ACCOUNT_TUITION_REVENUE, credit=gross))

    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_date,
        reference_type="REVENUE_RECOGNITION",
        reference_id=run_id,
        description=f"IFRS 15 Tuition Revenue Recognition for {period_month}",
        lines=lines,
        created_by=created_by,
        entry_prefix="REVREC-JE",
        currency_code=base_currency,
        fx_rate_used=Decimal("1.000000"),
        base_currency=base_currency,
        idempotency_key=idempotency_key or f"revrec:{campus_id}:{period_month}",
    )


async def post_credit_note_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    credit_note_id: UUID,
    credit_note_no: str,
    entry_date: date,
    unearned_debit: Decimal,
    revenue_debit: Decimal,
    ar_credit: Decimal,
    advance_credit: Decimal,
    created_by: UUID | str | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
    base_currency: str = DEFAULT_BASE_CURRENCY,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Posts a student Credit Note reversing Unearned (2100) / Revenue (4100) against AR (1200)
    and/or creating a refundable credit balance in 2320 when the invoice was already paid.
    """
    u_dr = quantize_money(unearned_debit)
    r_dr = quantize_money(revenue_debit)
    ar_cr = quantize_money(ar_credit)
    adv_cr = quantize_money(advance_credit)
    lines: list[JournalLineInput] = []
    if u_dr > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_UNEARNED_TUITION, debit=u_dr))
    if r_dr > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_TUITION_REVENUE, debit=r_dr))
    if ar_cr > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_TUITION_RECEIVABLE, credit=ar_cr))
    if adv_cr > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_UNALLOCATED_RECEIPTS, credit=adv_cr))

    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_date,
        reference_type="CREDIT_NOTE",
        reference_id=credit_note_id,
        description=f"Student Credit Note {credit_note_no}",
        lines=lines,
        created_by=created_by,
        entry_prefix="CN-JE",
        currency_code=currency_code,
        fx_rate_used=fx_rate_used,
        base_currency=base_currency,
        idempotency_key=idempotency_key or f"cn:{credit_note_id}",
    )


async def post_student_refund_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    refund_id: UUID,
    refund_no: str,
    entry_date: date,
    amount: Decimal,
    refund_method: str,
    created_by: UUID | str | None = None,
    approved_by: UUID | str | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
    base_currency: str = DEFAULT_BASE_CURRENCY,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Posts Student Refund disbursement clearing refundable credit (DR 2320 / CR Cash or Bank)."""
    amt = quantize_money(amount)
    asset_acc = PAYMENT_METHOD_ASSET_ACCOUNT.get(refund_method, ACCOUNT_BANK_CURRENT)
    lines = [
        JournalLineInput(account_code=ACCOUNT_UNALLOCATED_RECEIPTS, debit=amt),
        JournalLineInput(account_code=asset_acc, credit=amt),
    ]
    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_date,
        reference_type="REFUND",
        reference_id=refund_id,
        description=f"Student Refund {refund_no} via {refund_method}",
        lines=lines,
        created_by=created_by,
        approved_by=approved_by,
        entry_prefix="RFD-JE",
        currency_code=currency_code,
        fx_rate_used=fx_rate_used,
        base_currency=base_currency,
        idempotency_key=idempotency_key or f"refund:{refund_id}",
    )


async def post_late_fee_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    installment_id: UUID,
    invoice_no: str,
    entry_date: date,
    amount: Decimal,
    created_by: UUID | str | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
    base_currency: str = DEFAULT_BASE_CURRENCY,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Posts late fee accrual on an overdue installment (DR 1200 AR / CR 4100 Tuition Revenue)."""
    amt = quantize_money(amount)
    lines = [
        JournalLineInput(account_code=ACCOUNT_TUITION_RECEIVABLE, debit=amt),
        JournalLineInput(account_code=ACCOUNT_TUITION_REVENUE, credit=amt),
    ]
    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_date,
        reference_type="LATE_FEE",
        reference_id=installment_id,
        description=f"Late Fee Accrual on Invoice {invoice_no}",
        lines=lines,
        created_by=created_by,
        entry_prefix="LATE-JE",
        currency_code=currency_code,
        fx_rate_used=fx_rate_used,
        base_currency=base_currency,
        idempotency_key=idempotency_key or f"latefee:{installment_id}",
    )


def build_receipt_journal_lines(
    *,
    amount: Decimal,
    payment_method: str,
    funding_source: str,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
    base_currency: str = DEFAULT_BASE_CURRENCY,
    invoice_fx_rate: Decimal | None = None,
    asset_account_override: str | None = None,
) -> tuple[list[JournalLineInput], bool]:
    """Builds balanced receipt GL lines, booking IAS 21 Realized FX Gain (4410) or Loss (5450)
    when settlement FX rate differs from the invoice's original FX rate.
    """
    amt = quantize_money(amount)
    asset_account = asset_account_override or PAYMENT_METHOD_ASSET_ACCOUNT.get(
        payment_method, ACCOUNT_MAIN_CASH
    )
    receivable_account = (
        ACCOUNT_MINISTRY_GRANT_RECEIVABLE
        if funding_source == "MINISTRY_GRANT"
        else ACCOUNT_TUITION_RECEIVABLE
    )

    norm_cur = currency_code.upper()
    norm_base = base_currency.upper()
    norm_fx = quantize_fx(fx_rate_used)
    receipt_base = compute_base_currency_amount(
        amt, currency_code=norm_cur, fx_rate_used=norm_fx, base_currency=norm_base
    )

    if (
        norm_cur != norm_base
        and invoice_fx_rate is not None
        and quantize_fx(invoice_fx_rate) != norm_fx
    ):
        inv_fx = quantize_fx(invoice_fx_rate)
        ar_base = compute_base_currency_amount(
            amt, currency_code=norm_cur, fx_rate_used=inv_fx, base_currency=norm_base
        )
        fx_diff = receipt_base - ar_base
        lines: list[JournalLineInput] = [
            JournalLineInput(
                account_code=asset_account,
                debit=amt,
                currency_code=norm_cur,
                fx_rate_used=norm_fx,
                base_amount=receipt_base,
            ),
            JournalLineInput(
                account_code=receivable_account,
                credit=amt,
                currency_code=norm_cur,
                fx_rate_used=inv_fx,
                base_amount=ar_base,
            ),
        ]
        if fx_diff > Decimal("0.00"):
            lines.append(
                JournalLineInput(
                    account_code=ACCOUNT_FX_GAIN,
                    credit=fx_diff,
                    currency_code=norm_base,
                    fx_rate_used=Decimal("1.000000"),
                    base_amount=fx_diff,
                )
            )
        elif fx_diff < Decimal("0.00"):
            loss_amt = -fx_diff
            lines.append(
                JournalLineInput(
                    account_code=ACCOUNT_FX_LOSS,
                    debit=loss_amt,
                    currency_code=norm_base,
                    fx_rate_used=Decimal("1.000000"),
                    base_amount=loss_amt,
                )
            )
        return lines, True

    return [
        JournalLineInput(account_code=asset_account, debit=amt),
        JournalLineInput(account_code=receivable_account, credit=amt),
    ], False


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
    created_by: UUID | str | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
    base_currency: str = DEFAULT_BASE_CURRENCY,
    invoice_fx_rate: Decimal | None = None,
    asset_account_override: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Posts verified cash/bank/gateway receipt clearing student or ministry receivable.

    When settling a foreign-currency receivable at an FX rate that differs from the invoice's
    original booked rate, calculates and books IAS 21 Realized FX Gain (4410) or Loss (5450).
    """
    norm_cur = currency_code.upper()
    norm_base = base_currency.upper()
    norm_fx = quantize_fx(fx_rate_used)
    lines, has_fx = build_receipt_journal_lines(
        amount=amount,
        payment_method=payment_method,
        funding_source=funding_source,
        currency_code=norm_cur,
        fx_rate_used=norm_fx,
        base_currency=norm_base,
        invoice_fx_rate=invoice_fx_rate,
        asset_account_override=asset_account_override,
    )
    suffix = " (with Realized FX)" if has_fx else ""
    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_date,
        reference_type="PAYMENT",
        reference_id=receipt_id,
        description=f"Payment Receipt {receipt_no} via {payment_method}{suffix}",
        lines=lines,
        created_by=created_by,
        entry_prefix="RCP-JE",
        currency_code=norm_cur,
        fx_rate_used=norm_fx,
        base_currency=norm_base,
        idempotency_key=idempotency_key,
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
    created_by: UUID | str | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
    base_currency: str = DEFAULT_BASE_CURRENCY,
    idempotency_key: str | None = None,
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
        base_currency=base_currency,
        idempotency_key=idempotency_key,
    )


async def post_payroll_disbursement_journal(
    db: AsyncSession,
    *,
    campus_id: UUID,
    payroll_run_id: UUID,
    disbursement_date: date,
    total_net: Decimal,
    payment_method: str = "BANK_TRANSFER",
    created_by: UUID | str | None = None,
    currency_code: str = DEFAULT_BASE_CURRENCY,
    fx_rate_used: Decimal = Decimal("1.000000"),
    base_currency: str = DEFAULT_BASE_CURRENCY,
    idempotency_key: str | None = None,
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
        base_currency=base_currency,
        idempotency_key=idempotency_key,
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
    created_by: UUID | str | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
    idempotency_key: str | None = None,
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
        currency_code=base_currency,
        fx_rate_used=Decimal("1.000000"),
        base_currency=base_currency,
        idempotency_key=idempotency_key,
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
    created_by: UUID | str | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
    idempotency_key: str | None = None,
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
        currency_code=base_currency,
        fx_rate_used=Decimal("1.000000"),
        base_currency=base_currency,
        idempotency_key=idempotency_key,
    )


def _apply_campus_filter(
    conditions: list[str],
    params: dict[str, Any],
    *,
    alias: str,
    campus_id: UUID | None,
    allowed_campus_ids: list[UUID] | None,
) -> None:
    if campus_id is not None:
        conditions.append(f"{alias}.campus_id = :campus_id")
        params["campus_id"] = campus_id
    elif allowed_campus_ids is not None:
        conditions.append(f"{alias}.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = allowed_campus_ids


async def compute_trial_balance(
    db: AsyncSession,
    *,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    as_of_date: date | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    include_zero_balances: bool = False,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Computes Base-Currency General Ledger Trial Balance across POSTED & REVERSED ledger entries.

    Supports either cumulative ``as_of_date`` or explicit ``start_date``..``end_date`` period range,
    plus ``include_zero_balances`` to list all active posting GL accounts.
    """
    effective_end = end_date or as_of_date
    je_conds = [f"je.status IN {LEDGER_STATUS_SQL}"]
    params: dict[str, Any] = {}
    _apply_campus_filter(
        je_conds, params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
    )
    if start_date is not None:
        je_conds.append("je.entry_date >= :start_date")
        params["start_date"] = start_date
    if effective_end is not None:
        je_conds.append("je.entry_date <= :effective_end")
        params["effective_end"] = effective_end

    je_where_sql = " AND ".join(je_conds)
    if include_zero_balances:
        sql = f"""
            WITH agg AS (
                SELECT
                    jl.account_id,
                    COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_debit,
                    COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS total_credit
                FROM journal_lines jl
                INNER JOIN journal_entries je ON je.id = jl.journal_entry_id
                WHERE {je_where_sql}
                GROUP BY jl.account_id
            )
            SELECT
                ga.code,
                ga.name_en,
                ga.name_ar,
                ga.account_type,
                COALESCE(agg.total_debit, 0.00) AS total_debit,
                COALESCE(agg.total_credit, 0.00) AS total_credit
            FROM gl_accounts ga
            LEFT JOIN agg ON agg.account_id = ga.id
            WHERE COALESCE(ga.allow_posting, TRUE) = TRUE
              AND (ga.is_active = TRUE OR COALESCE(agg.total_debit, 0.00) > 0 OR COALESCE(agg.total_credit, 0.00) > 0)
            ORDER BY ga.code ASC
        """
    else:
        sql = f"""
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
            WHERE {je_where_sql}
            GROUP BY ga.id, ga.code, ga.name_en, ga.name_ar, ga.account_type
            HAVING COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) > 0
                OR COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) > 0
            ORDER BY ga.code ASC
        """

    rows = (await db.execute(text(sql), params)).mappings().all()

    accounts: list[dict[str, Any]] = []
    grand_debit = Decimal("0.00")
    grand_credit = Decimal("0.00")
    grand_net_debit = Decimal("0.00")
    grand_net_credit = Decimal("0.00")

    for r in rows:
        d = quantize_money(r["total_debit"])
        c = quantize_money(r["total_credit"])
        grand_debit += d
        grand_credit += c
        net_d = max(Decimal("0.00"), d - c)
        net_c = max(Decimal("0.00"), c - d)
        grand_net_debit += net_d
        grand_net_credit += net_c
        is_dr = r["account_type"] in ("ASSET", "EXPENSE")
        net_balance = d - c if is_dr else c - d
        accounts.append(
            {
                "code": r["code"],
                "name_en": r["name_en"],
                "name_ar": r["name_ar"],
                "account_type": r["account_type"],
                "normal_balance": "DEBIT" if is_dr else "CREDIT",
                "total_debit": float(d),
                "total_credit": float(c),
                "net_debit": float(net_d),
                "net_credit": float(net_c),
                "net_balance": float(net_balance),
            }
        )

    return {
        "start_date": str(start_date) if start_date else None,
        "end_date": str(effective_end) if effective_end else None,
        "as_of_date": str(effective_end or date.today()),
        "campus_id": str(campus_id) if campus_id else None,
        "base_currency": base_currency.upper(),
        "include_zero_balances": include_zero_balances,
        "accounts": accounts,
        "total_debit": float(grand_debit),
        "total_credit": float(grand_credit),
        "total_net_debit": float(grand_net_debit),
        "total_net_credit": float(grand_net_credit),
        "is_balanced": grand_debit == grand_credit and grand_net_debit == grand_net_credit,
    }


async def compute_income_statement(
    db: AsyncSession,
    *,
    start_date: date,
    end_date: date,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    cost_center_id: UUID | None = None,
    compare_prior_period: bool = False,
    prior_start_date: date | None = None,
    prior_end_date: date | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Computes Base-Currency P&L / Income Statement (REVENUE vs EXPENSE) with optional comparative prior period.

    Includes both POSTED and REVERSED originals (so reversals net properly) and excludes year-end
    CLOSING entries so closed years still report actual revenue and expense.
    """
    async def _run_single(p_start: date, p_end: date) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], Decimal, Decimal]:
        conditions = [
            f"je.status IN {LEDGER_STATUS_SQL}",
            "COALESCE(je.reference_type, '') <> 'CLOSING'",
            "je.entry_date >= :start_date",
            "je.entry_date <= :end_date",
            "ga.account_type IN ('REVENUE', 'EXPENSE')",
        ]
        params: dict[str, Any] = {"start_date": p_start, "end_date": p_end}
        _apply_campus_filter(
            conditions, params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
        )
        if cost_center_id is not None:
            conditions.append("jl.cost_center_id = :cc_id")
            params["cc_id"] = cost_center_id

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
                    WHERE {where_sql}
                    GROUP BY ga.id, ga.code, ga.name_en, ga.name_ar, ga.account_type
                    ORDER BY ga.code ASC
                    """
                ),
                params,
            )
        ).mappings().all()

        rev_map: dict[str, dict[str, Any]] = {}
        exp_map: dict[str, dict[str, Any]] = {}
        tot_rev = Decimal("0.00")
        tot_exp = Decimal("0.00")
        for r in rows:
            d = quantize_money(r["total_debit"])
            c = quantize_money(r["total_credit"])
            if r["account_type"] == "REVENUE":
                amt = c - d
                tot_rev += amt
                rev_map[str(r["code"])] = {
                    "code": str(r["code"]),
                    "name_en": r["name_en"],
                    "name_ar": r["name_ar"],
                    "amount": amt,
                }
            else:
                amt = d - c
                tot_exp += amt
                exp_map[str(r["code"])] = {
                    "code": str(r["code"]),
                    "name_en": r["name_en"],
                    "name_ar": r["name_ar"],
                    "amount": amt,
                }
        return rev_map, exp_map, tot_rev, tot_exp

    cur_rev_map, cur_exp_map, total_revenue, total_expense = await _run_single(start_date, end_date)
    net_surplus = total_revenue - total_expense
    margin_pct = (
        float(quantize_money((net_surplus / total_revenue) * Decimal("100")))
        if total_revenue > Decimal("0.00")
        else 0.0
    )

    prior_summary: dict[str, Any] | None = None
    prior_rev_map: dict[str, dict[str, Any]] = {}
    prior_exp_map: dict[str, dict[str, Any]] = {}
    if compare_prior_period or (prior_start_date is not None and prior_end_date is not None):
        span_days = (end_date - start_date).days + 1
        p_end = prior_end_date or (start_date - timedelta(days=1))
        p_start = prior_start_date or (p_end - timedelta(days=span_days - 1))
        prior_rev_map, prior_exp_map, prior_tot_rev, prior_tot_exp = await _run_single(p_start, p_end)
        prior_net = prior_tot_rev - prior_tot_exp
        prior_summary = {
            "start_date": str(p_start),
            "end_date": str(p_end),
            "total_revenue": float(prior_tot_rev),
            "total_expense": float(prior_tot_exp),
            "net_surplus": float(prior_net),
            "net_profit_loss": float(prior_net),
            "revenue_variance": float(total_revenue - prior_tot_rev),
            "expense_variance": float(total_expense - prior_tot_exp),
            "net_surplus_variance": float(net_surplus - prior_net),
        }

    def _merge_section(
        cur_map: dict[str, dict[str, Any]], pri_map: dict[str, dict[str, Any]]
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for code in sorted(set(cur_map.keys()) | set(pri_map.keys())):
            meta = cur_map.get(code) or pri_map[code]
            cur_amt = cur_map[code]["amount"] if code in cur_map else Decimal("0.00")
            entry: dict[str, Any] = {
                "code": code,
                "name_en": meta["name_en"],
                "name_ar": meta["name_ar"],
                "amount": float(cur_amt),
            }
            if prior_summary is not None:
                pri_amt = pri_map[code]["amount"] if code in pri_map else Decimal("0.00")
                var = cur_amt - pri_amt
                var_pct = (
                    float(quantize_money((var / abs(pri_amt)) * Decimal("100")))
                    if pri_amt != Decimal("0.00")
                    else (100.0 if cur_amt > Decimal("0.00") else 0.0)
                )
                entry["prior_amount"] = float(pri_amt)
                entry["variance"] = float(var)
                entry["variance_pct"] = var_pct
            out.append(entry)
        return out

    return {
        "start_date": str(start_date),
        "end_date": str(end_date),
        "campus_id": str(campus_id) if campus_id else None,
        "cost_center_id": str(cost_center_id) if cost_center_id else None,
        "base_currency": base_currency.upper(),
        "revenues": _merge_section(cur_rev_map, prior_rev_map),
        "expenses": _merge_section(cur_exp_map, prior_exp_map),
        "total_revenue": float(total_revenue),
        "total_expense": float(total_expense),
        "net_surplus": float(net_surplus),
        "net_profit_loss": float(net_surplus),
        "profit_margin_pct": margin_pct,
        "prior_period": prior_summary,
    }


async def compute_balance_sheet(
    db: AsyncSession,
    *,
    as_of_date: date | None = None,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Computes Base-Currency Balance Sheet verifying Assets == Liabilities + Equity + Unclosed Net Surplus."""
    tb = await compute_trial_balance(
        db,
        campus_id=campus_id,
        allowed_campus_ids=allowed_campus_ids,
        as_of_date=as_of_date,
        base_currency=base_currency,
    )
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
        "base_currency": tb["base_currency"],
        "assets": assets,
        "liabilities": liabilities,
        "equity": equity,
        "total_assets": float(total_assets),
        "total_liabilities": float(total_liabilities),
        "total_equity": float(total_equity),
        "current_period_net_surplus": float(current_period_surplus),
        "total_liabilities_and_equity": float(total_liabilities_and_equity),
        "balance_difference": float(total_assets - total_liabilities_and_equity),
        "accounting_equation_ok": total_assets == total_liabilities_and_equity,
        "is_balanced": total_assets == total_liabilities_and_equity,
    }


async def compute_account_ledger(
    db: AsyncSession,
    *,
    account_code: str,
    start_date: date | None = None,
    end_date: date | None = None,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Computes GL Account Ledger with opening balance, movements (POSTED & REVERSED) and running balance."""
    acc = (
        await db.execute(
            text(
                "SELECT id, code, name_en, name_ar, account_type FROM gl_accounts WHERE code = :code LIMIT 1"
            ),
            {"code": account_code.strip()},
        )
    ).mappings().first()
    if not acc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"GL account '{account_code}' not found.",
        )

    is_debit_normal = acc["account_type"] in ("ASSET", "EXPENSE")

    opening_balance = Decimal("0.00")
    if start_date is not None:
        open_conds = [
            "jl.account_id = :acc_id",
            f"je.status IN {LEDGER_STATUS_SQL}",
            "je.entry_date < :start_date",
        ]
        open_params: dict[str, Any] = {"acc_id": acc["id"], "start_date": start_date}
        _apply_campus_filter(
            open_conds, open_params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
        )
        open_row = (
            await db.execute(
                text(
                    f"""
                    SELECT
                        COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS dr,
                        COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS cr
                    FROM journal_lines jl
                    INNER JOIN journal_entries je ON je.id = jl.journal_entry_id
                    WHERE {' AND '.join(open_conds)}
                    """
                ),
                open_params,
            )
        ).mappings().one()
        open_dr = quantize_money(open_row["dr"])
        open_cr = quantize_money(open_row["cr"])
        opening_balance = (open_dr - open_cr) if is_debit_normal else (open_cr - open_dr)

    mov_conds = [
        "jl.account_id = :acc_id",
        f"je.status IN {LEDGER_STATUS_SQL}",
    ]
    mov_params: dict[str, Any] = {"acc_id": acc["id"]}
    _apply_campus_filter(
        mov_conds, mov_params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
    )
    if start_date is not None:
        mov_conds.append("je.entry_date >= :start_date")
        mov_params["start_date"] = start_date
    if end_date is not None:
        mov_conds.append("je.entry_date <= :end_date")
        mov_params["end_date"] = end_date

    rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    je.id AS journal_entry_id,
                    je.entry_no,
                    je.entry_date,
                    je.campus_id,
                    je.reference_type,
                    je.reference_id,
                    je.description,
                    je.status,
                    je.reversed_entry_id,
                    jl.debit,
                    jl.credit,
                    jl.currency_code,
                    jl.fx_rate_used,
                    jl.base_currency_amount
                FROM journal_lines jl
                INNER JOIN journal_entries je ON je.id = jl.journal_entry_id
                WHERE {' AND '.join(mov_conds)}
                ORDER BY je.entry_date ASC, je.created_at ASC, jl.id ASC
                """
            ),
            mov_params,
        )
    ).mappings().all()

    running = opening_balance
    period_debit = Decimal("0.00")
    period_credit = Decimal("0.00")
    entries: list[dict[str, Any]] = []
    for r in rows:
        base_amt = quantize_money(r["base_currency_amount"])
        dr_base = base_amt if quantize_money(r["debit"]) > Decimal("0.00") else Decimal("0.00")
        cr_base = base_amt if quantize_money(r["credit"]) > Decimal("0.00") else Decimal("0.00")
        period_debit += dr_base
        period_credit += cr_base
        running += (dr_base - cr_base) if is_debit_normal else (cr_base - dr_base)
        entries.append(
            {
                "journal_entry_id": str(r["journal_entry_id"]),
                "entry_no": r["entry_no"],
                "entry_date": str(r["entry_date"]),
                "campus_id": str(r["campus_id"]),
                "reference_type": r["reference_type"],
                "reference_id": str(r["reference_id"]) if r["reference_id"] else None,
                "description": r["description"],
                "status": r["status"],
                "reversed_entry_id": str(r["reversed_entry_id"]) if r["reversed_entry_id"] else None,
                "currency_code": r["currency_code"],
                "fx_rate_used": float(r["fx_rate_used"]),
                "debit": float(quantize_money(r["debit"])),
                "credit": float(quantize_money(r["credit"])),
                "base_debit": float(dr_base),
                "base_credit": float(cr_base),
                "running_balance": float(running),
            }
        )

    return {
        "account_code": acc["code"],
        "name_en": acc["name_en"],
        "name_ar": acc["name_ar"],
        "account_type": acc["account_type"],
        "start_date": str(start_date) if start_date else None,
        "end_date": str(end_date) if end_date else None,
        "campus_id": str(campus_id) if campus_id else None,
        "base_currency": base_currency.upper(),
        "opening_balance": float(opening_balance),
        "period_debit": float(period_debit),
        "period_credit": float(period_credit),
        "closing_balance": float(running),
        "entries": entries,
    }


async def compute_ar_aging(
    db: AsyncSession,
    *,
    as_of_date: date | None = None,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Computes Accounts Receivable Aging buckets (CURRENT, 1-30, 31-60, 61-90, 90+ days overdue)."""
    effective_date = as_of_date or date.today()
    norm_base = base_currency.upper()
    conditions = [
        "si.status IN ('ISSUED', 'UNPAID', 'PARTIALLY_PAID', 'PARTIAL', 'OVERDUE')",
        "(si.net_amount - si.paid_amount - COALESCE(si.credited_amount, 0.00)) > 0",
    ]
    params: dict[str, Any] = {"as_of_date": effective_date}
    _apply_campus_filter(
        conditions, params, alias="si", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
    )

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
                    (si.net_amount - si.paid_amount - COALESCE(si.credited_amount, 0.00)) AS open_amount,
                    COALESCE(si.currency_code, :default_base) AS currency_code,
                    COALESCE(si.fx_rate_used, 1.000000) AS fx_rate_used
                FROM student_invoices si
                JOIN students s ON s.id = si.student_id
                WHERE {' AND '.join(conditions)}
                ORDER BY si.due_date ASC
                """
            ),
            {**params, "default_base": norm_base},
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
            base_currency=norm_base,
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
        "base_currency": norm_base,
        "total_receivable": float(total_open),
        "buckets": {k: float(v) for k, v in buckets.items()},
        "items": items,
    }


async def compute_budget_vs_actual(
    db: AsyncSession,
    *,
    academic_year_id: UUID | None = None,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
    reporting_currency: str = DEFAULT_REPORTING_CURRENCY,
    fx_rate_override: Decimal | None = None,
) -> dict[str, Any]:
    """Computes H1, H2, and Annual Budget vs. Actual with CapEx vs. OpEx variance warnings."""
    norm_base = base_currency.upper()
    norm_rep = reporting_currency.upper()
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

    if fx_rate_override is not None:
        fx_rate = quantize_fx(fx_rate_override)
    elif norm_rep == norm_base:
        fx_rate = Decimal("1.000000")
    else:
        fx_rate = await resolve_locked_fx_rate(
            db,
            base_currency=norm_base,
            quote_currency=norm_rep,
            as_of_date=end_dt,
        )

    budget_where = ["1 = 1"]
    budget_params: dict[str, Any] = {}
    if effective_ay_id is not None:
        budget_where.append("bl.academic_year_id = :ay_id")
        budget_params["ay_id"] = effective_ay_id
    _apply_campus_filter(
        budget_where, budget_params, alias="bl", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
    )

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
        f"je.status IN {LEDGER_STATUS_SQL}",
        "COALESCE(je.reference_type, '') <> 'CLOSING'",
        "je.entry_date >= :start_dt",
        "je.entry_date <= :end_dt",
    ]
    actual_params: dict[str, Any] = {
        "start_dt": start_dt,
        "end_dt": end_dt,
        "h1_cutoff": h1_cutoff,
    }
    _apply_campus_filter(
        actual_where, actual_params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
    )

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
                INNER JOIN journal_entries je ON je.id = jl.journal_entry_id
                INNER JOIN gl_accounts ga ON ga.id = jl.account_id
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
        "base_currency": norm_base,
        "reporting_currency": norm_rep,
        "locked_fx_rate": float(fx_rate),
        "periods": {
            "H1": summarize_period(period_totals["H1"]),
            "H2": summarize_period(period_totals["H2"]),
            "annual": summarize_period(period_totals["ANNUAL"]),
        },
        "lines": lines_out,
        "variance_warnings": warnings,
    }


async def compute_post_closing_trial_balance(
    db: AsyncSession,
    *,
    as_of_date: date | None = None,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Computes Post-Closing Trial Balance including year-end CLOSING entries.

    Verifies that all temporary P&L accounts (REVENUE / EXPENSE) have closed to 0.00 and
    permanent Balance Sheet accounts (ASSET / LIABILITY / EQUITY) remain strictly balanced.
    """
    tb = await compute_trial_balance(
        db,
        as_of_date=as_of_date,
        campus_id=campus_id,
        allowed_campus_ids=allowed_campus_ids,
        base_currency=base_currency,
    )
    temp_accounts: list[dict[str, Any]] = []
    permanent_accounts: list[dict[str, Any]] = []
    for acc in tb["accounts"]:
        d = quantize_money(acc["total_debit"])
        c = quantize_money(acc["total_credit"])
        nd = max(Decimal("0.00"), d - c)
        nc = max(Decimal("0.00"), c - d)
        enriched = {**acc, "net_debit": float(nd), "net_credit": float(nc)}
        if nd == Decimal("0.00") and nc == Decimal("0.00"):
            continue
        if acc["account_type"] in ("REVENUE", "EXPENSE"):
            temp_accounts.append(enriched)
        elif acc["account_type"] in ("ASSET", "LIABILITY", "EQUITY"):
            permanent_accounts.append(enriched)
    return {
        "report": "POST_CLOSING_TRIAL_BALANCE",
        "as_of_date": tb["as_of_date"],
        "campus_id": tb["campus_id"],
        "base_currency": tb["base_currency"],
        "is_balanced": tb["is_balanced"],
        "all_temporary_accounts_closed": len(temp_accounts) == 0,
        "unclosed_temporary_accounts": temp_accounts,
        "accounts": permanent_accounts,
        "total_debit": tb["total_debit"],
        "total_credit": tb["total_credit"],
    }


async def compute_subledger_gl_reconciliation(
    db: AsyncSession,
    *,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Reconciles AR (1200), AP (2010), and Unearned Tuition (2100) subledgers against GL control balances."""
    norm_base = base_currency.upper()

    async def _gl_balance(code: str, normal: Literal["DEBIT", "CREDIT"]) -> Decimal:
        conds = [f"je.status IN {LEDGER_STATUS_SQL}", "ga.code = :code"]
        params: dict[str, Any] = {"code": code}
        _apply_campus_filter(conds, params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids)
        row = (
            await db.execute(
                text(
                    f"""
                    SELECT
                        COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS dr,
                        COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS cr
                    FROM journal_lines jl
                    JOIN journal_entries je ON je.id = jl.journal_entry_id
                    JOIN gl_accounts ga ON ga.id = jl.account_id
                    WHERE {' AND '.join(conds)}
                    """
                ),
                params,
            )
        ).mappings().one()
        dr = quantize_money(row["dr"])
        cr = quantize_money(row["cr"])
        return quantize_money(dr - cr) if normal == "DEBIT" else quantize_money(cr - dr)

    # 1. AR Subledger vs GL 1200
    ar_conds = [
        "si.status NOT IN ('DRAFT', 'VOIDED', 'CANCELLED')",
        "si.funding_source <> 'MINISTRY_GRANT'",
    ]
    ar_params: dict[str, Any] = {"def_base": norm_base}
    _apply_campus_filter(ar_conds, ar_params, alias="si", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids)
    ar_rows = (
        await db.execute(
            text(
                f"""
                SELECT si.id::text AS id, si.invoice_no,
                       GREATEST(0.00, si.net_amount - si.paid_amount - COALESCE(si.credited_amount, 0.00)) AS open_amt,
                       COALESCE(si.currency_code, :def_base) AS currency_code,
                       COALESCE(si.fx_rate_used, 1.000000) AS fx_rate_used
                FROM student_invoices si
                WHERE {' AND '.join(ar_conds)}
                """
            ),
            ar_params,
        )
    ).mappings().all()

    ar_sub = Decimal("0.00")
    for r in ar_rows:
        ar_sub += compute_base_currency_amount(
            r["open_amt"],
            currency_code=str(r["currency_code"]),
            fx_rate_used=r["fx_rate_used"],
            base_currency=norm_base,
        )

    # Include posted & uncollected Library Fines booked to GL 1200
    lf_conds = ["lf.status = 'POSTED'", "lf.debit_gl_code = '1200'", "lf.journal_entry_id IS NOT NULL"]
    lf_params: dict[str, Any] = {}
    if campus_id is not None:
        lf_conds.append("je.campus_id = :cid")
        lf_params["cid"] = campus_id
    elif allowed_campus_ids is not None:
        lf_conds.append("je.campus_id = ANY(:allowed)")
        lf_params["allowed"] = allowed_campus_ids
    lf_total = quantize_money(
        (
            await db.execute(
                text(
                    f"""
                    SELECT COALESCE(SUM(lf.amount), 0.00)
                    FROM library_fines lf
                    JOIN journal_entries je ON je.id = lf.journal_entry_id
                    WHERE {' AND '.join(lf_conds)}
                    """
                ),
                lf_params,
            )
        ).scalar_one()
    )
    ar_sub = quantize_money(ar_sub + lf_total)
    ar_gl = await _gl_balance(ACCOUNT_TUITION_RECEIVABLE, "DEBIT")
    ar_var = quantize_money(ar_sub - ar_gl)

    # 2. AP Subledger vs GL 2010
    ap_conds = ["ai.status NOT IN ('DRAFT', 'VOIDED', 'CANCELLED')"]
    ap_params: dict[str, Any] = {"def_base": norm_base}
    _apply_campus_filter(ap_conds, ap_params, alias="ai", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids)
    ap_rows = (
        await db.execute(
            text(
                f"""
                SELECT ai.id::text AS id, ai.bill_no,
                       GREATEST(0.00, ai.total_amount - ai.paid_amount) AS open_amt,
                       COALESCE(ai.currency_code, :def_base) AS currency_code,
                       COALESCE(ai.fx_rate_used, 1.000000) AS fx_rate_used
                FROM ap_invoices ai
                WHERE {' AND '.join(ap_conds)}
                """
            ),
            ap_params,
        )
    ).mappings().all()
    ap_sub = Decimal("0.00")
    for r in ap_rows:
        ap_sub += compute_base_currency_amount(
            r["open_amt"],
            currency_code=str(r["currency_code"]),
            fx_rate_used=r["fx_rate_used"],
            base_currency=norm_base,
        )
    ap_sub = quantize_money(ap_sub)
    ap_gl = await _gl_balance(ACCOUNT_ACCOUNTS_PAYABLE, "CREDIT")
    ap_var = quantize_money(ap_sub - ap_gl)

    # 3. Unearned Tuition Subledger vs GL 2100
    un_conds = [
        "si.status NOT IN ('DRAFT', 'VOIDED', 'CANCELLED')",
        "si.funding_source <> 'MINISTRY_GRANT'",
        "COALESCE(si.deferred_revenue, TRUE) = TRUE",
    ]
    un_params: dict[str, Any] = {"def_base": norm_base}
    _apply_campus_filter(un_conds, un_params, alias="si", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids)
    un_rows = (
        await db.execute(
            text(
                f"""
                SELECT si.id::text AS id, si.invoice_no,
                       si.net_amount, COALESCE(si.credited_amount, 0.00) AS credited_amount,
                       COALESCE(si.currency_code, :def_base) AS currency_code,
                       COALESCE(si.fx_rate_used, 1.000000) AS fx_rate_used,
                       COALESCE((
                           SELECT SUM(rri.net_amount)
                           FROM tuition_revenue_recognition_items rri
                           WHERE rri.invoice_id = si.id
                       ), 0.00) AS recognized_net
                FROM student_invoices si
                WHERE {' AND '.join(un_conds)}
                """
            ),
            un_params,
        )
    ).mappings().all()
    un_sub = Decimal("0.00")
    for r in un_rows:
        eff_net_tx = max(Decimal("0.00"), quantize_money(r["net_amount"]) - quantize_money(r["credited_amount"]))
        eff_net_base = compute_base_currency_amount(
            eff_net_tx,
            currency_code=str(r["currency_code"]),
            fx_rate_used=r["fx_rate_used"],
            base_currency=norm_base,
        )
        un_sub += max(Decimal("0.00"), quantize_money(eff_net_base - quantize_money(r["recognized_net"])))
    un_sub = quantize_money(un_sub)
    un_gl = await _gl_balance(ACCOUNT_UNEARNED_TUITION, "CREDIT")
    un_var = quantize_money(un_sub - un_gl)

    # Drill-down for any direct/manual or unlinked GL entries on control accounts when variance != 0
    async def _find_mismatches(control_code: str, variance: Decimal) -> list[dict[str, Any]]:
        if variance == Decimal("0.00"):
            return []
        m_conds = [
            f"je.status IN {LEDGER_STATUS_SQL}",
            "ga.code = :code",
            "je.reference_type IN ('MANUAL', 'OPENING', 'CHEQUE')",
        ]
        m_params: dict[str, Any] = {"code": control_code}
        _apply_campus_filter(m_conds, m_params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids)
        mrows = (
            await db.execute(
                text(
                    f"""
                    SELECT je.id::text AS journal_entry_id, je.entry_no, je.entry_date,
                           je.reference_type, je.description,
                           jl.debit, jl.credit, jl.base_currency_amount
                    FROM journal_lines jl
                    JOIN journal_entries je ON je.id = jl.journal_entry_id
                    JOIN gl_accounts ga ON ga.id = jl.account_id
                    WHERE {' AND '.join(m_conds)}
                    ORDER BY je.entry_date DESC
                    LIMIT 50
                    """
                ),
                m_params,
            )
        ).mappings().all()
        return [
            {
                "journal_entry_id": m["journal_entry_id"],
                "entry_no": m["entry_no"],
                "entry_date": str(m["entry_date"]),
                "reference_type": m["reference_type"],
                "description": m["description"],
                "debit": float(quantize_money(m["debit"])),
                "credit": float(quantize_money(m["credit"])),
                "base_amount": float(quantize_money(m["base_currency_amount"])),
            }
            for m in mrows
        ]

    sections = [
        {
            "control_account": ACCOUNT_TUITION_RECEIVABLE,
            "name_en": "Accounts Receivable (Students)",
            "name_ar": "الذمم المدينة للطلاب",
            "subledger_total": float(ar_sub),
            "gl_total": float(ar_gl),
            "variance": float(ar_var),
            "is_reconciled": ar_var == Decimal("0.00"),
            "mismatches": await _find_mismatches(ACCOUNT_TUITION_RECEIVABLE, ar_var),
        },
        {
            "control_account": ACCOUNT_ACCOUNTS_PAYABLE,
            "name_en": "Accounts Payable (Vendors)",
            "name_ar": "الذمم الدائنة للموردين",
            "subledger_total": float(ap_sub),
            "gl_total": float(ap_gl),
            "variance": float(ap_var),
            "is_reconciled": ap_var == Decimal("0.00"),
            "mismatches": await _find_mismatches(ACCOUNT_ACCOUNTS_PAYABLE, ap_var),
        },
        {
            "control_account": ACCOUNT_UNEARNED_TUITION,
            "name_en": "Unearned Tuition Revenue (IFRS 15)",
            "name_ar": "إيرادات الرسوم الدراسية المؤجلة",
            "subledger_total": float(un_sub),
            "gl_total": float(un_gl),
            "variance": float(un_var),
            "is_reconciled": un_var == Decimal("0.00"),
            "mismatches": await _find_mismatches(ACCOUNT_UNEARNED_TUITION, un_var),
        },
    ]

    return {
        "as_of_date": str(date.today()),
        "campus_id": str(campus_id) if campus_id else None,
        "base_currency": norm_base,
        "all_reconciled": all(s["is_reconciled"] for s in sections),
        "sections": sections,
    }


async def compute_cash_flow_statement(
    db: AsyncSession,
    *,
    start_date: date,
    end_date: date,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Computes Direct Cash Flow Statement (IAS 7) grouped into Operating, Investing, and Financing.

    Derived directly from posted/reversed GL movements on Cash & Cash Equivalent accounts
    (1101, 1102, 1103, 1104 + all GL accounts linked to bank_accounts or petty_cash_funds).
    Guarantees exact tie-out: ``opening_cash + operating_net + investing_net + financing_net == closing_cash``.
    """
    norm_base = base_currency.upper()
    cash_rows = (
        await db.execute(
            text(
                """
                SELECT DISTINCT ga.id, ga.code, ga.name_en, ga.name_ar
                FROM gl_accounts ga
                WHERE ga.code IN ('1101', '1102', '1103', '1104')
                   OR ga.id IN (SELECT gl_account_id FROM bank_accounts WHERE gl_account_id IS NOT NULL)
                   OR ga.id IN (SELECT gl_account_id FROM petty_cash_funds WHERE gl_account_id IS NOT NULL)
                ORDER BY ga.code ASC
                """
            )
        )
    ).mappings().all()
    cash_ids = {r["id"] for r in cash_rows}
    cash_id_list = list(cash_ids)

    async def _cash_balance_before(cutoff: date, inclusive: bool) -> Decimal:
        if not cash_id_list:
            return Decimal("0.00")
        op_sql = "<=" if inclusive else "<"
        conds = [
            f"je.status IN {LEDGER_STATUS_SQL}",
            "jl.account_id = ANY(:cash_ids)",
            f"je.entry_date {op_sql} :cutoff",
        ]
        params: dict[str, Any] = {"cash_ids": cash_id_list, "cutoff": cutoff}
        _apply_campus_filter(
            conds, params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
        )
        row = (
            await db.execute(
                text(
                    f"""
                    SELECT
                        COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS dr,
                        COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS cr
                    FROM journal_lines jl
                    JOIN journal_entries je ON je.id = jl.journal_entry_id
                    WHERE {' AND '.join(conds)}
                    """
                ),
                params,
            )
        ).mappings().one()
        return quantize_money(Decimal(str(row["dr"])) - Decimal(str(row["cr"])))

    opening_cash = await _cash_balance_before(start_date, inclusive=False)
    closing_cash = await _cash_balance_before(end_date, inclusive=True)

    sections_acc: dict[str, dict[tuple[str, str], dict[str, Any]]] = {
        "operating": {},
        "investing": {},
        "financing": {},
    }
    internal_transfers_count = 0

    if cash_id_list:
        je_conds = [
            f"je.status IN {LEDGER_STATUS_SQL}",
            "je.entry_date >= :start_date",
            "je.entry_date <= :end_date",
            """EXISTS (
                SELECT 1 FROM journal_lines jl_c
                WHERE jl_c.journal_entry_id = je.id
                  AND jl_c.account_id = ANY(:cash_ids)
            )""",
        ]
        je_params: dict[str, Any] = {
            "start_date": start_date,
            "end_date": end_date,
            "cash_ids": cash_id_list,
        }
        _apply_campus_filter(
            je_conds, je_params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
        )
        line_rows = (
            await db.execute(
                text(
                    f"""
                    SELECT
                        je.id AS je_id,
                        je.reference_type,
                        jl.account_id,
                        ga.code AS account_code,
                        ga.name_en,
                        ga.name_ar,
                        ga.account_type,
                        jl.debit,
                        jl.credit,
                        jl.base_currency_amount
                    FROM journal_entries je
                    JOIN journal_lines jl ON jl.journal_entry_id = je.id
                    JOIN gl_accounts ga ON ga.id = jl.account_id
                    WHERE {' AND '.join(je_conds)}
                    ORDER BY je.entry_date ASC, je.id ASC
                    """
                ),
                je_params,
            )
        ).mappings().all()

        by_je: dict[UUID, list[dict[str, Any]]] = {}
        for r in line_rows:
            by_je.setdefault(r["je_id"], []).append(dict(r))

        ref_labels: dict[str, tuple[str, str]] = {
            "PAYMENT": ("Tuition & Fee Collections", "تحصيلات الرسوم الدراسية"),
            "REFUND": ("Student Tuition Refunds", "استردادات رسوم الطلاب"),
            "AP_PAYMENT": ("Payments to Vendors & Suppliers", "مدفوعات الموردين والذمم الدائنة"),
            "PAYROLL": ("Salaries & Staff Payroll Payouts", "صرف الرواتب والأجور"),
            "FIXED_ASSET": ("Fixed Asset Acquisitions & Disposals", "شراء واستبعاد الأصول الثابتة"),
            "EQUITY": ("Partner Capital Contributions & Equity", "مساهمات الشركاء ورأس المال"),
            "GRANT": ("Government & Institutional Grants", "المنح والدعم الحكومي"),
            "PETTY_CASH": ("Petty Cash Expenses & Disbursements", "مصروفات الصندوق النثري"),
            "CANTEEN": ("Canteen & Wallet Cash Receipts", "مقبوضات المقصف ومحافظ الطلاب"),
            "LIBRARY_FINE": ("Library Fines Collections", "تحصيل غرامات المكتبة"),
            "INVENTORY": ("Store & Inventory Cash Movements", "حركات النقد للمخزون والمتجر"),
            "CUSTODIAN": ("Custodian Clearing Settlements", "تسويات عُهد المحصلين"),
            "CHEQUE": ("Cheque Clearings & Settlements", "تحصيل وصرف الشيكات"),
            "MANUAL": ("Other Operating Cash Entries", "قيود نقدية تشغيلية أخرى"),
            "REVERSAL": ("Reversals of Cash Entries", "قيود عكسية لحركات نقدية"),
            "OPENING": ("Opening Balance Cash Adjustments", "أرصدة افتتاحية نقدية"),
        }

        for je_id, jlines in by_je.items():
            ref_type = str(jlines[0]["reference_type"] or "MANUAL").upper()
            cash_delta = Decimal("0.00")
            counterparts: list[dict[str, Any]] = []
            for ln in jlines:
                bamt = quantize_money(ln["base_currency_amount"])
                is_dr = quantize_money(ln["debit"]) > Decimal("0.00")
                if ln["account_id"] in cash_ids:
                    cash_delta += bamt if is_dr else -bamt
                else:
                    counterparts.append(ln)

            if cash_delta == Decimal("0.00"):
                internal_transfers_count += 1
                continue

            cp_codes = [str(c["account_code"]) for c in counterparts]
            cp_types = {str(c["account_type"]) for c in counterparts}
            if ref_type == "FIXED_ASSET" or any(code.startswith("15") for code in cp_codes):
                activity = "investing"
            elif ref_type == "EQUITY" or "EQUITY" in cp_types:
                activity = "financing"
            else:
                activity = "operating"

            primary_cp = counterparts[0] if counterparts else None
            if ref_type in ref_labels:
                label_en, label_ar = ref_labels[ref_type]
                group_key = (ref_type, label_en)
            elif primary_cp is not None:
                label_en = f"{primary_cp['account_code']} — {primary_cp['name_en']}"
                label_ar = f"{primary_cp['account_code']} — {primary_cp['name_ar']}"
                group_key = (str(primary_cp["account_code"]), label_en)
            else:
                label_en = "Cash Movement"
                label_ar = "حركة نقدية"
                group_key = ("OTHER", label_en)

            bucket = sections_acc[activity].setdefault(
                group_key,
                {
                    "category": group_key[0],
                    "label_en": label_en,
                    "label_ar": label_ar,
                    "inflows": Decimal("0.00"),
                    "outflows": Decimal("0.00"),
                    "net": Decimal("0.00"),
                    "tx_count": 0,
                },
            )
            if cash_delta > Decimal("0.00"):
                bucket["inflows"] += cash_delta
            else:
                bucket["outflows"] += -cash_delta
            bucket["net"] += cash_delta
            bucket["tx_count"] += 1

    def _finalize_section(raw: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
        items = []
        tot_in = Decimal("0.00")
        tot_out = Decimal("0.00")
        tot_net = Decimal("0.00")
        for _, v in sorted(raw.items(), key=lambda kv: kv[0][0]):
            tot_in += v["inflows"]
            tot_out += v["outflows"]
            tot_net += v["net"]
            items.append(
                {
                    "category": v["category"],
                    "label_en": v["label_en"],
                    "label_ar": v["label_ar"],
                    "inflows": float(v["inflows"]),
                    "outflows": float(v["outflows"]),
                    "net": float(v["net"]),
                    "tx_count": v["tx_count"],
                }
            )
        return {
            "items": items,
            "total_inflows": float(tot_in),
            "total_outflows": float(tot_out),
            "net": float(tot_net),
            "_net_dec": tot_net,
        }

    op_sec = _finalize_section(sections_acc["operating"])
    inv_sec = _finalize_section(sections_acc["investing"])
    fin_sec = _finalize_section(sections_acc["financing"])

    computed_net_change = op_sec.pop("_net_dec") + inv_sec.pop("_net_dec") + fin_sec.pop("_net_dec")
    actual_net_change = quantize_money(closing_cash - opening_cash)
    computed_closing = quantize_money(opening_cash + computed_net_change)

    return {
        "start_date": str(start_date),
        "end_date": str(end_date),
        "campus_id": str(campus_id) if campus_id else None,
        "base_currency": norm_base,
        "cash_accounts": [
            {"code": r["code"], "name_en": r["name_en"], "name_ar": r["name_ar"]}
            for r in cash_rows
        ],
        "opening_cash": float(opening_cash),
        "operating": op_sec,
        "investing": inv_sec,
        "financing": fin_sec,
        "net_change_in_cash": float(computed_net_change),
        "closing_cash": float(closing_cash),
        "internal_transfers_excluded": internal_transfers_count,
        "is_reconciled": computed_closing == closing_cash and computed_net_change == actual_net_change,
    }


async def compute_equity_changes_statement(
    db: AsyncSession,
    *,
    start_date: date,
    end_date: date,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    base_currency: str = DEFAULT_BASE_CURRENCY,
) -> dict[str, Any]:
    """Computes Statement of Changes in Equity derived from 3xxx Equity accounts + Net Income.

    Reconciles Opening Equity + Capital Contributions - Dividends/Withdrawals + Net Income
    + Other Equity Adjustments == Closing Equity (matching Balance Sheet Equity as of ``end_date``).
    """
    norm_base = base_currency.upper()
    eq_accounts = (
        await db.execute(
            text(
                """
                SELECT id, code, name_en, name_ar
                FROM gl_accounts
                WHERE account_type = 'EQUITY'
                  AND COALESCE(allow_posting, TRUE) = TRUE
                ORDER BY code ASC
                """
            )
        )
    ).mappings().all()

    open_conds = [
        f"je.status IN {LEDGER_STATUS_SQL}",
        "je.entry_date < :start_date",
        "ga.account_type = 'EQUITY'",
    ]
    open_params: dict[str, Any] = {"start_date": start_date}
    _apply_campus_filter(
        open_conds, open_params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
    )
    open_rows = (
        await db.execute(
            text(
                f"""
                SELECT ga.code,
                       COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00)
                       - COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS bal
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.journal_entry_id
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE {' AND '.join(open_conds)}
                GROUP BY ga.code
                """
            ),
            open_params,
        )
    ).mappings().all()
    open_by_code = {str(r["code"]): quantize_money(r["bal"]) for r in open_rows}

    mov_conds = [
        f"je.status IN {LEDGER_STATUS_SQL}",
        "je.entry_date >= :start_date",
        "je.entry_date <= :end_date",
        "ga.account_type = 'EQUITY'",
    ]
    mov_params: dict[str, Any] = {"start_date": start_date, "end_date": end_date}
    _apply_campus_filter(
        mov_conds, mov_params, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
    )
    mov_rows = (
        await db.execute(
            text(
                f"""
                SELECT ga.code, je.reference_type,
                       COALESCE(SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS dr,
                       COALESCE(SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END), 0.00) AS cr
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.journal_entry_id
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE {' AND '.join(mov_conds)}
                GROUP BY ga.code, je.reference_type
                """
            ),
            mov_params,
        )
    ).mappings().all()

    mov_by_code: dict[str, dict[str, Decimal]] = {}
    for r in mov_rows:
        code = str(r["code"])
        ref = str(r["reference_type"] or "MANUAL").upper()
        dr = quantize_money(r["dr"])
        cr = quantize_money(r["cr"])
        b = mov_by_code.setdefault(
            code,
            {
                "contributions": Decimal("0.00"),
                "dividends_withdrawals": Decimal("0.00"),
                "closing_transfers": Decimal("0.00"),
                "other_adjustments": Decimal("0.00"),
            },
        )
        if ref == "CLOSING":
            b["closing_transfers"] += cr - dr
        elif ref == "EQUITY" or code in (ACCOUNT_PARTNER_CAPITAL, ACCOUNT_SHAREHOLDER_CONTRIBUTIONS):
            b["contributions"] += cr
            b["dividends_withdrawals"] += dr
        else:
            b["other_adjustments"] += cr - dr

    # Unclosed retained earnings (P&L not yet transferred by CLOSING entries)
    async def _unclosed_pnl_before(cutoff: date, inclusive: bool) -> Decimal:
        op_sql = "<=" if inclusive else "<"
        c_list = [
            f"je.status IN {LEDGER_STATUS_SQL}",
            f"je.entry_date {op_sql} :cutoff",
            "ga.account_type IN ('REVENUE', 'EXPENSE')",
        ]
        p_map: dict[str, Any] = {"cutoff": cutoff}
        _apply_campus_filter(
            c_list, p_map, alias="je", campus_id=campus_id, allowed_campus_ids=allowed_campus_ids
        )
        row = (
            await db.execute(
                text(
                    f"""
                    SELECT
                        COALESCE(SUM(CASE WHEN ga.account_type = 'REVENUE' AND jl.credit > 0 THEN jl.base_currency_amount
                                          WHEN ga.account_type = 'REVENUE' AND jl.debit > 0 THEN -jl.base_currency_amount
                                          ELSE 0.00 END), 0.00) AS net_rev,
                        COALESCE(SUM(CASE WHEN ga.account_type = 'EXPENSE' AND jl.debit > 0 THEN jl.base_currency_amount
                                          WHEN ga.account_type = 'EXPENSE' AND jl.credit > 0 THEN -jl.base_currency_amount
                                          ELSE 0.00 END), 0.00) AS net_exp
                    FROM journal_lines jl
                    JOIN journal_entries je ON je.id = jl.journal_entry_id
                    JOIN gl_accounts ga ON ga.id = jl.account_id
                    WHERE {' AND '.join(c_list)}
                    """
                ),
                p_map,
            )
        ).mappings().one()
        return quantize_money(Decimal(str(row["net_rev"])) - Decimal(str(row["net_exp"])))

    opening_unclosed = await _unclosed_pnl_before(start_date, inclusive=False)
    closing_unclosed = await _unclosed_pnl_before(end_date, inclusive=True)

    pnl = await compute_income_statement(
        db,
        start_date=start_date,
        end_date=end_date,
        campus_id=campus_id,
        allowed_campus_ids=allowed_campus_ids,
        base_currency=norm_base,
    )
    period_net_income = quantize_money(pnl["net_surplus"])

    account_rows: list[dict[str, Any]] = []
    tot_open_3xxx = Decimal("0.00")
    tot_contrib = Decimal("0.00")
    tot_dividends = Decimal("0.00")
    tot_closing_trf = Decimal("0.00")
    tot_other = Decimal("0.00")
    tot_close_3xxx = Decimal("0.00")

    for acc in eq_accounts:
        code = str(acc["code"])
        op_bal = open_by_code.get(code, Decimal("0.00"))
        mv = mov_by_code.get(
            code,
            {
                "contributions": Decimal("0.00"),
                "dividends_withdrawals": Decimal("0.00"),
                "closing_transfers": Decimal("0.00"),
                "other_adjustments": Decimal("0.00"),
            },
        )
        cl_bal = quantize_money(
            op_bal
            + mv["contributions"]
            - mv["dividends_withdrawals"]
            + mv["closing_transfers"]
            + mv["other_adjustments"]
        )
        tot_open_3xxx += op_bal
        tot_contrib += mv["contributions"]
        tot_dividends += mv["dividends_withdrawals"]
        tot_closing_trf += mv["closing_transfers"]
        tot_other += mv["other_adjustments"]
        tot_close_3xxx += cl_bal
        account_rows.append(
            {
                "code": code,
                "name_en": acc["name_en"],
                "name_ar": acc["name_ar"],
                "opening_balance": float(op_bal),
                "contributions": float(mv["contributions"]),
                "dividends_withdrawals": float(mv["dividends_withdrawals"]),
                "closing_transfers": float(mv["closing_transfers"]),
                "other_adjustments": float(mv["other_adjustments"]),
                "closing_balance": float(cl_bal),
            }
        )

    total_opening_equity = quantize_money(tot_open_3xxx + opening_unclosed)
    total_closing_equity = quantize_money(tot_close_3xxx + closing_unclosed)
    expected_closing = quantize_money(
        total_opening_equity + tot_contrib - tot_dividends + period_net_income + tot_other
    )

    return {
        "start_date": str(start_date),
        "end_date": str(end_date),
        "campus_id": str(campus_id) if campus_id else None,
        "base_currency": norm_base,
        "accounts": account_rows,
        "opening_unclosed_earnings": float(opening_unclosed),
        "period_net_income": float(period_net_income),
        "closing_transfers_to_retained_earnings": float(tot_closing_trf),
        "closing_unclosed_earnings": float(closing_unclosed),
        "total_opening_equity": float(total_opening_equity),
        "total_contributions": float(tot_contrib),
        "total_dividends_withdrawals": float(tot_dividends),
        "total_other_adjustments": float(tot_other),
        "total_closing_equity": float(total_closing_equity),
        "is_reconciled": expected_closing == total_closing_equity,
    }


async def enforce_budget_encumbrance(
    db: AsyncSession,
    *,
    institution_type: str | None,
    institution_sector: str | None,
    campus_id: UUID | None,
    gl_code: str,
    amount_base: Decimal,
    entry_date: date | None = None,
    reference_label: str = "EXPENSE",
) -> dict[str, Any] | None:
    """Enforces sector budget policy (`STRICT_ENCUMBRANCE_BLOCK` vs `ADVISORY` vs `FUND_RESTRICTED`).

    - For `PUBLIC` tenants (or any tenant whose `institution_workspace_settings.budget_enforcement` is
      `STRICT_ENCUMBRANCE_BLOCK`), raises HTTP 422 `BUDGET_EXCEEDED` whenever posting `amount_base`
      to `gl_code` causes YTD posted spend to exceed the approved `budget_lines` total.
    - For `PRIVATE` / `ADVISORY` tenants, logs an advisory warning and returns a non-blocking
      warning dict that callers can attach to the response.
    """
    from app.core.sector_rules import get_sector_institution_policy

    norm_gl = (gl_code or "").strip()
    req_amt = quantize_money(amount_base)
    if not norm_gl or req_amt <= Decimal("0.00"):
        return None

    # Resolve active budget_enforcement from institution_workspace_settings (fallback to canonical 2D policy)
    enforcement_mode: str | None = None
    try:
        has_ws = (
            await db.execute(
                text("SELECT to_regclass('public.institution_workspace_settings') IS NOT NULL")
            )
        ).scalar_one()
        if has_ws:
            enforcement_mode = (
                await db.execute(
                    text(
                        "SELECT budget_enforcement FROM institution_workspace_settings ORDER BY created_at ASC LIMIT 1"
                    )
                )
            ).scalar_one_or_none()
    except Exception:
        enforcement_mode = None

    if not enforcement_mode:
        policy = get_sector_institution_policy(institution_type or "K12_SCHOOL", institution_sector or "PRIVATE")
        enforcement_mode = policy.budget_enforcement

    # Resolve academic year covering entry_date (or current academic year)
    eff_date = entry_date or date.today()
    ay_row = (
        await db.execute(
            text(
                """
                SELECT id, start_date, end_date
                FROM academic_years
                WHERE (:dt BETWEEN start_date AND end_date) OR is_current = TRUE
                ORDER BY (CASE WHEN :dt BETWEEN start_date AND end_date THEN 0 ELSE 1 END) ASC,
                         is_current DESC, start_date DESC
                LIMIT 1
                """
            ),
            {"dt": eff_date},
        )
    ).mappings().first()

    budget_conds = ["gl_code = :gl"]
    budget_params: dict[str, Any] = {"gl": norm_gl}
    if ay_row:
        budget_conds.append("academic_year_id = :ay_id")
        budget_params["ay_id"] = ay_row["id"]
    if campus_id is not None:
        budget_conds.append("campus_id = :cid")
        budget_params["cid"] = campus_id

    budget_agg = (
        await db.execute(
            text(
                f"""
                SELECT COUNT(*)::int AS line_cnt,
                       COALESCE(SUM(base_currency_amount), 0.00) AS total_budget
                FROM budget_lines
                WHERE {' AND '.join(budget_conds)}
                """
            ),
            budget_params,
        )
    ).mappings().one()

    # Fallback: if no campus-specific budget line, check tenant-wide budget line for that GL code
    scoped_campus_id = campus_id
    if int(budget_agg["line_cnt"]) == 0 and campus_id is not None:
        fallback_conds = ["gl_code = :gl"]
        fallback_params: dict[str, Any] = {"gl": norm_gl}
        if ay_row:
            fallback_conds.append("academic_year_id = :ay_id")
            fallback_params["ay_id"] = ay_row["id"]
        budget_agg = (
            await db.execute(
                text(
                    f"""
                    SELECT COUNT(*)::int AS line_cnt,
                           COALESCE(SUM(base_currency_amount), 0.00) AS total_budget
                    FROM budget_lines
                    WHERE {' AND '.join(fallback_conds)}
                    """
                ),
                fallback_params,
            )
        ).mappings().one()
        scoped_campus_id = None

    if int(budget_agg["line_cnt"]) == 0:
        return None

    approved_budget = quantize_money(budget_agg["total_budget"])

    actual_conds = [
        "ga.code = :gl",
        f"je.status IN {LEDGER_STATUS_SQL}",
    ]
    actual_params: dict[str, Any] = {"gl": norm_gl}
    if ay_row:
        actual_conds.append("je.entry_date BETWEEN :start_dt AND :end_dt")
        actual_params["start_dt"] = ay_row["start_date"]
        actual_params["end_dt"] = ay_row["end_date"]
    if scoped_campus_id is not None:
        actual_conds.append("je.campus_id = :cid")
        actual_params["cid"] = scoped_campus_id

    actual_spent_raw = (
        await db.execute(
            text(
                f"""
                SELECT COALESCE(
                    SUM(CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0.00 END)
                    - SUM(CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0.00 END),
                    0.00
                ) AS net_spent
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.journal_entry_id
                JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE {' AND '.join(actual_conds)}
                """
            ),
            actual_params,
        )
    ).scalar_one()
    already_spent = quantize_money(actual_spent_raw)
    projected_total = quantize_money(already_spent + req_amt)

    if projected_total <= approved_budget:
        return None

    overrun = quantize_money(projected_total - approved_budget)
    payload = {
        "error_code": "BUDGET_EXCEEDED",
        "enforcement_mode": enforcement_mode,
        "reference": reference_label,
        "gl_code": norm_gl,
        "approved_budget": float(approved_budget),
        "already_spent": float(already_spent),
        "requested_amount": float(req_amt),
        "projected_total": float(projected_total),
        "overrun_amount": float(overrun),
        "message_en": (
            f"[BUDGET_EXCEEDED] Posting {req_amt} to GL {norm_gl} ({reference_label}) exceeds approved "
            f"budget {approved_budget} (already spent: {already_spent}, projected: {projected_total})."
        ),
        "message_ar": (
            f"[BUDGET_EXCEEDED] ترحيل مبلغ {req_amt} على الحساب {norm_gl} يتجاوز الميزانية المعتمدة "
            f"{approved_budget} (المنصرف: {already_spent}، المتوقع: {projected_total})."
        ),
    }

    if enforcement_mode == "STRICT_ENCUMBRANCE_BLOCK":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=payload,
        )

    logger.warning(
        "BUDGET_ADVISORY_WARNING mode=%s gl=%s ref=%s approved=%s spent=%s req=%s projected=%s",
        enforcement_mode,
        norm_gl,
        reference_label,
        approved_budget,
        already_spent,
        req_amt,
        projected_total,
    )
    return payload
