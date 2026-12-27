"""Phase 2 Cash & Bank Management Router (ACC-C07):
- Bank & Cash Accounts Master (1-to-1 with dedicated GL ASSET sub-accounts)
- Inter-Account Bank/Cash Transfers (with balanced GL & cross-currency FX handling)
- Cheques & Post-Dated Cheques (RECEIVED / ISSUED -> DEPOSITED -> CLEARED / BOUNCED / CANCELLED)
- Petty Cash Imprest Funds & Expense / Replenishment Vouchers
- Bank Statement CSV Import, Auto-Matching vs GL Bank Lines, Manual Match & Reconciliation Sign-off
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    require_permission,
    resolve_campus_scope,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.finance.gl_service import (
    ACCOUNT_ACCOUNTS_PAYABLE,
    ACCOUNT_FX_GAIN,
    ACCOUNT_FX_LOSS,
    ACCOUNT_MAIN_CASH,
    ACCOUNT_PDC_PAYABLE,
    ACCOUNT_PDC_RECEIVABLE,
    ACCOUNT_PETTY_CASH,
    ACCOUNT_TUITION_RECEIVABLE,
    JournalLineInput,
    LEDGER_STATUS_SQL,
    compute_base_currency_amount,
    enforce_budget_encumbrance,
    post_journal_entry,
    quantize_fx,
    quantize_money,
    resolve_locked_fx_rate,
)

cash_bank_router = APIRouter(
    prefix="/api/v1/finance/cash-bank",
    tags=["Finance — Cash, Bank, Cheques, Petty Cash & Reconciliation"],
)


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class BankAccountCreate(BaseModel):
    campus_id: UUID
    account_code: str = Field(..., min_length=2, max_length=40)
    name_en: str = Field(..., min_length=2, max_length=160)
    name_ar: str = Field(..., min_length=2, max_length=160)
    account_kind: Literal["BANK", "CASH", "PETTY_CASH", "MOBILE_WALLET"] = "BANK"
    gl_account_code: str | None = Field(default=None, max_length=30)
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    bank_name: str | None = Field(default=None, max_length=160)
    iban_or_account_no: str | None = Field(default=None, max_length=80)
    opening_balance: Decimal = Field(default=Decimal("0.00"))


class BankAccountPatch(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=160)
    name_ar: str | None = Field(default=None, min_length=2, max_length=160)
    bank_name: str | None = None
    iban_or_account_no: str | None = None
    is_active: bool | None = None


class BankTransferCreate(BaseModel):
    campus_id: UUID
    from_bank_account_id: UUID
    to_bank_account_id: UUID
    transfer_date: date | None = None
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    target_amount: Decimal | None = Field(default=None, gt=Decimal("0.00"))
    fx_rate_used: Decimal | None = Field(default=None, gt=Decimal("0"))
    reference_no: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=500)
    idempotency_key: str | None = Field(default=None, max_length=120)


class ChequeCreate(BaseModel):
    campus_id: UUID
    bank_account_id: UUID
    cheque_no: str = Field(..., min_length=2, max_length=60)
    direction: Literal["RECEIVED", "ISSUED"]
    counterparty_name: str = Field(..., min_length=2, max_length=200)
    student_id: UUID | None = None
    vendor_id: UUID | None = None
    issue_date: date | None = None
    maturity_date: date
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    notes: str | None = Field(default=None, max_length=500)


class ChequeActionRequest(BaseModel):
    action_date: date | None = None
    notes: str | None = Field(default=None, max_length=400)


class PettyCashFundCreate(BaseModel):
    campus_id: UUID
    code: str = Field(..., min_length=2, max_length=40)
    name_en: str = Field(..., min_length=2, max_length=160)
    name_ar: str = Field(..., min_length=2, max_length=160)
    custodian_name: str = Field(..., min_length=2, max_length=160)
    custodian_user_id: UUID | None = None
    imprest_limit: Decimal = Field(..., gt=Decimal("0.00"))
    initial_funding_bank_account_id: UUID | None = None
    initial_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    currency_code: str = Field(default="USD", min_length=3, max_length=3)
    entry_date: date | None = None


class PettyCashVoucherCreate(BaseModel):
    fund_id: UUID
    voucher_type: Literal["EXPENSE", "REPLENISHMENT"]
    voucher_date: date | None = None
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    expense_gl_code: str | None = Field(default=None, max_length=30)
    source_bank_account_id: UUID | None = None
    description: str = Field(..., min_length=3, max_length=400)
    receipt_ref: str | None = Field(default=None, max_length=120)
    idempotency_key: str | None = Field(default=None, max_length=120)


class BankStatementCsvImportRequest(BaseModel):
    bank_account_id: UUID
    statement_ref: str = Field(..., min_length=2, max_length=80)
    period_start: date
    period_end: date
    opening_balance: Decimal = Field(default=Decimal("0.00"))
    closing_balance: Decimal
    csv_content: str = Field(..., min_length=5)


class BankLineMatchRequest(BaseModel):
    journal_line_id: UUID | None = None


class BankReconciliationSignOffRequest(BaseModel):
    bank_account_id: UUID
    statement_id: UUID
    as_of_date: date | None = None
    outstanding_deposits: Decimal = Field(default=Decimal("0.00"))
    outstanding_cheques: Decimal = Field(default=Decimal("0.00"))
    notes: str | None = Field(default=None, max_length=500)


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
async def _get_or_create_dedicated_asset_gl(
    db: AsyncSession,
    *,
    requested_code: str | None,
    account_code: str,
    name_en: str,
    name_ar: str,
    account_kind: str,
) -> tuple[UUID, str]:
    """Resolves or creates a dedicated postable ASSET GL sub-account for a Bank/Cash/Petty Cash account."""
    if requested_code:
        code = requested_code.strip().upper()
        existing = (
            await db.execute(
                text("SELECT id, code, account_type, allow_posting FROM gl_accounts WHERE code = :c"),
                {"c": code},
            )
        ).mappings().first()
        if existing:
            if existing["account_type"] != "ASSET" or not existing["allow_posting"]:
                raise HTTPException(status_code=400, detail=f"GL account '{code}' must be a postable ASSET account.")
            return existing["id"], existing["code"]
    else:
        prefix = "1104" if account_kind == "PETTY_CASH" else ("1101" if account_kind == "CASH" else "1102")
        suffix = "".join(ch for ch in account_code.upper() if ch.isalnum())[:10]
        code = f"{prefix}-{suffix}"

    parent_id = (
        await db.execute(text("SELECT id FROM gl_accounts WHERE code = '1000' LIMIT 1"))
    ).scalar_one_or_none()
    gl_id = (
        await db.execute(
            text(
                """
                INSERT INTO gl_accounts (code, name_en, name_ar, account_type, parent_id, allow_posting, is_control_account)
                VALUES (:c, :en, :ar, 'ASSET', :pid, TRUE, FALSE)
                ON CONFLICT (code) DO UPDATE SET name_en = EXCLUDED.name_en
                RETURNING id
                """
            ),
            {"c": code, "en": name_en, "ar": name_ar, "pid": parent_id},
        )
    ).scalar_one()
    return gl_id, code


async def _compute_gl_account_book_balance(
    db: AsyncSession, gl_account_id: UUID, *, as_of_date: date | None = None
) -> Decimal:
    conds = [f"je.status IN {LEDGER_STATUS_SQL}", "jl.account_id = :aid"]
    params: dict[str, Any] = {"aid": gl_account_id}
    if as_of_date is not None:
        conds.append("je.entry_date <= :as_of")
        params["as_of"] = as_of_date
    row = (
        await db.execute(
            text(
                f"""
                SELECT COALESCE(SUM(jl.debit - jl.credit), 0.00) AS bal
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.journal_entry_id
                WHERE {' AND '.join(conds)}
                """
            ),
            params,
        )
    ).mappings().one()
    return quantize_money(row["bal"])


# ------------------------------------------------------------------
# 1. Bank & Cash Accounts CRUD
# ------------------------------------------------------------------
@cash_bank_router.get("/accounts")
async def list_bank_accounts(
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("ba.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("ba.campus_id = ANY(:allowed)")
        params["allowed"] = allowed

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ba.id::text AS id, ba.campus_id::text AS campus_id,
                       ba.account_code, ba.name_en, ba.name_ar, ba.account_kind,
                       ba.gl_account_id, ga.code AS gl_account_code,
                       ba.currency_code, ba.bank_name, ba.iban_or_account_no,
                       ba.opening_balance, ba.is_active
                FROM bank_accounts ba
                JOIN gl_accounts ga ON ga.id = ba.gl_account_id
                WHERE {' AND '.join(conds)}
                ORDER BY ba.is_active DESC, ba.account_code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        gl_bal = await _compute_gl_account_book_balance(db, r["gl_account_id"])
        out.append(
            {
                "id": r["id"],
                "campus_id": r["campus_id"],
                "account_code": r["account_code"],
                "name_en": r["name_en"],
                "name_ar": r["name_ar"],
                "account_kind": r["account_kind"],
                "gl_account_id": str(r["gl_account_id"]),
                "gl_account_code": r["gl_account_code"],
                "currency_code": r["currency_code"],
                "bank_name": r["bank_name"],
                "iban_or_account_no": r["iban_or_account_no"],
                "opening_balance": float(quantize_money(r["opening_balance"])),
                "book_balance": float(gl_bal),
                "is_active": bool(r["is_active"]),
            }
        )
    return out


@cash_bank_router.post("/accounts", status_code=status.HTTP_201_CREATED)
async def create_bank_account(
    payload: BankAccountCreate,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    gl_id, gl_code = await _get_or_create_dedicated_asset_gl(
        db,
        requested_code=payload.gl_account_code,
        account_code=payload.account_code,
        name_en=payload.name_en.strip(),
        name_ar=payload.name_ar.strip(),
        account_kind=payload.account_kind,
    )
    existing_link = (
        await db.execute(text("SELECT 1 FROM bank_accounts WHERE gl_account_id = :gid"), {"gid": gl_id})
    ).scalar_one_or_none()
    if existing_link:
        raise HTTPException(
            status_code=409,
            detail=f"GL account '{gl_code}' is already linked to another bank/cash account (1-to-1 required).",
        )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO bank_accounts (
                    campus_id, account_code, name_en, name_ar, account_kind,
                    gl_account_id, currency_code, bank_name, iban_or_account_no,
                    opening_balance, is_active, created_by
                )
                VALUES (
                    :cid, :acode, :en, :ar, :kind,
                    :gl_id, :cur, :bname, :iban,
                    :obal, TRUE, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, campus_id::text AS campus_id,
                          account_code, name_en, name_ar, account_kind,
                          currency_code, bank_name, iban_or_account_no, opening_balance, is_active
                """
            ),
            {
                "cid": payload.campus_id,
                "acode": payload.account_code.strip().upper(),
                "en": payload.name_en.strip(),
                "ar": payload.name_ar.strip(),
                "kind": payload.account_kind,
                "gl_id": gl_id,
                "cur": payload.currency_code.upper(),
                "bname": payload.bank_name,
                "iban": payload.iban_or_account_no,
                "obal": quantize_money(payload.opening_balance),
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "gl_account_id": str(gl_id),
        "gl_account_code": gl_code,
        "opening_balance": float(quantize_money(row["opening_balance"])),
        "book_balance": 0.0,
    }


@cash_bank_router.patch("/accounts/{account_id}")
async def update_bank_account(
    account_id: UUID,
    payload: BankAccountPatch,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(text("SELECT campus_id FROM bank_accounts WHERE id = :id"), {"id": account_id})
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Bank account not found.")
    assert_campus_access(current_user, existing["campus_id"])

    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data]
    sets.append("updated_at = NOW()")
    row = (
        await db.execute(
            text(
                f"UPDATE bank_accounts SET {', '.join(sets)} WHERE id = :id "
                "RETURNING id::text AS id, account_code, name_en, name_ar, bank_name, iban_or_account_no, is_active"
            ),
            {**data, "id": account_id},
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@cash_bank_router.delete("/accounts/{account_id}")
async def deactivate_bank_account(
    account_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    existing = (
        await db.execute(text("SELECT campus_id FROM bank_accounts WHERE id = :id"), {"id": account_id})
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Bank account not found.")
    assert_campus_access(current_user, existing["campus_id"])
    await db.execute(
        text("UPDATE bank_accounts SET is_active = FALSE, updated_at = NOW() WHERE id = :id"),
        {"id": account_id},
    )
    await db.commit()
    return {"status": "deactivated", "account_id": str(account_id)}


# ------------------------------------------------------------------
# 2. Inter-Account Bank & Cash Transfers
# ------------------------------------------------------------------
@cash_bank_router.get("/transfers")
async def list_bank_transfers(
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("t.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("t.campus_id = ANY(:allowed)")
        params["allowed"] = allowed

    rows = (
        await db.execute(
            text(
                f"""
                SELECT t.id::text AS id, t.transfer_no, t.transfer_date,
                       fa.account_code AS from_code, fa.name_en AS from_name_en, fa.name_ar AS from_name_ar,
                       ta.account_code AS to_code, ta.name_en AS to_name_en, ta.name_ar AS to_name_ar,
                       t.amount, t.currency_code, t.target_amount, t.target_currency_code,
                       t.reference_no, t.status, t.journal_entry_id::text AS journal_entry_id
                FROM bank_transfers t
                JOIN bank_accounts fa ON fa.id = t.from_bank_account_id
                JOIN bank_accounts ta ON ta.id = t.to_bank_account_id
                WHERE {' AND '.join(conds)}
                ORDER BY t.transfer_date DESC, t.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "transfer_date": str(r["transfer_date"]),
            "amount": float(quantize_money(r["amount"])),
            "target_amount": float(quantize_money(r["target_amount"])),
        }
        for r in rows
    ]


@cash_bank_router.post("/transfers", status_code=status.HTTP_201_CREATED)
async def create_bank_transfer(
    payload: BankTransferCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    if payload.from_bank_account_id == payload.to_bank_account_id:
        raise HTTPException(status_code=422, detail="Source and destination bank accounts must differ.")

    idem = (payload.idempotency_key or "").strip() or None
    if idem:
        existing = (
            await db.execute(
                text("SELECT id::text AS id, transfer_no, amount, journal_entry_id::text AS je_id FROM bank_transfers WHERE idempotency_key = :k"),
                {"k": idem},
            )
        ).mappings().first()
        if existing:
            return {"idempotent_replay": True, **dict(existing), "amount": float(quantize_money(existing["amount"]))}

    accts = (
        await db.execute(
            text(
                """
                SELECT ba.id, ba.account_code, ba.currency_code, ga.code AS gl_code
                FROM bank_accounts ba
                JOIN gl_accounts ga ON ga.id = ba.gl_account_id
                WHERE ba.id IN (:fid, :tid) AND ba.is_active = TRUE
                """
            ),
            {"fid": payload.from_bank_account_id, "tid": payload.to_bank_account_id},
        )
    ).mappings().all()
    by_id = {a["id"]: a for a in accts}
    if payload.from_bank_account_id not in by_id or payload.to_bank_account_id not in by_id:
        raise HTTPException(status_code=404, detail="Active source or destination bank account not found.")

    src = by_id[payload.from_bank_account_id]
    dst = by_id[payload.to_bank_account_id]
    tx_dt = payload.transfer_date or date.today()
    base_currency = (tenant.currency_code or "USD").upper()
    src_cur = str(src["currency_code"]).upper()
    dst_cur = str(dst["currency_code"]).upper()

    src_amt = quantize_money(payload.amount)
    src_fx = (
        quantize_fx(payload.fx_rate_used)
        if payload.fx_rate_used is not None
        else await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=src_cur, as_of_date=tx_dt)
    )
    src_base = compute_base_currency_amount(src_amt, currency_code=src_cur, fx_rate_used=src_fx, base_currency=base_currency)

    if dst_cur == src_cur:
        dst_amt = src_amt
        dst_fx = src_fx
        dst_base = src_base
    else:
        dst_fx = await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=dst_cur, as_of_date=tx_dt)
        if payload.target_amount is not None:
            dst_amt = quantize_money(payload.target_amount)
        else:
            dst_amt = quantize_money(src_base / dst_fx) if dst_cur != base_currency else src_base
        dst_base = compute_base_currency_amount(dst_amt, currency_code=dst_cur, fx_rate_used=dst_fx, base_currency=base_currency)

    lines: list[JournalLineInput] = [
        JournalLineInput(account_code=dst["gl_code"], debit=dst_base, currency_code=base_currency, fx_rate_used=Decimal("1.000000")),
        JournalLineInput(account_code=src["gl_code"], credit=src_base, currency_code=base_currency, fx_rate_used=Decimal("1.000000")),
    ]
    fx_diff = quantize_money(dst_base - src_base)
    if fx_diff > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_FX_GAIN, credit=fx_diff, currency_code=base_currency, fx_rate_used=Decimal("1.000000")))
    elif fx_diff < Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_FX_LOSS, debit=-fx_diff, currency_code=base_currency, fx_rate_used=Decimal("1.000000")))

    t_no = f"TRF-{tx_dt.strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    t_id = (
        await db.execute(
            text(
                """
                INSERT INTO bank_transfers (
                    transfer_no, campus_id, from_bank_account_id, to_bank_account_id,
                    transfer_date, amount, currency_code, fx_rate_used,
                    target_amount, target_currency_code, reference_no, notes,
                    status, idempotency_key, created_by
                )
                VALUES (
                    :tno, :cid, :fid, :tid,
                    :tdt, :amt, :scur, :fx,
                    :tamt, :tcur, :ref, :notes,
                    'POSTED', :idem, CAST(:uid AS uuid)
                )
                RETURNING id
                """
            ),
            {
                "tno": t_no,
                "cid": payload.campus_id,
                "fid": payload.from_bank_account_id,
                "tid": payload.to_bank_account_id,
                "tdt": tx_dt,
                "amt": src_amt,
                "scur": src_cur,
                "fx": src_fx,
                "tamt": dst_amt,
                "tcur": dst_cur,
                "ref": payload.reference_no,
                "notes": payload.notes,
                "idem": idem,
                "uid": current_user.user_id,
            },
        )
    ).scalar_one()

    je = await post_journal_entry(
        db,
        campus_id=payload.campus_id,
        entry_date=tx_dt,
        reference_type="BANK_TRANSFER",
        reference_id=t_id,
        description=f"Bank Transfer {t_no}: {src['account_code']} -> {dst['account_code']}",
        lines=lines,
        created_by=current_user.user_id,
        entry_prefix="TRF-JE",
        currency_code=base_currency,
        fx_rate_used=Decimal("1.000000"),
        base_currency=base_currency,
        idempotency_key=f"trf:{t_id}",
    )
    await db.execute(
        text("UPDATE bank_transfers SET journal_entry_id = CAST(:je AS uuid) WHERE id = :id"),
        {"je": je["journal_entry_id"], "id": t_id},
    )
    await db.commit()
    return {
        "idempotent_replay": False,
        "id": str(t_id),
        "transfer_no": t_no,
        "amount": float(src_amt),
        "target_amount": float(dst_amt),
        "journal_entry": je,
    }


# ------------------------------------------------------------------
# 3. Cheques & Post-Dated Cheques (PDCs)
# ------------------------------------------------------------------
@cash_bank_router.get("/cheques")
async def list_cheques(
    campus_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("c.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("c.campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if status_filter:
        conds.append("c.status = :st")
        params["st"] = status_filter.upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT c.id::text AS id, c.cheque_no, c.direction, c.campus_id::text AS campus_id,
                       c.bank_account_id::text AS bank_account_id, ba.account_code AS bank_code,
                       c.counterparty_name, c.issue_date, c.maturity_date, c.amount,
                       c.currency_code, c.status, c.notes
                FROM cheques c
                JOIN bank_accounts ba ON ba.id = c.bank_account_id
                WHERE {' AND '.join(conds)}
                ORDER BY c.maturity_date ASC, c.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "issue_date": str(r["issue_date"]),
            "maturity_date": str(r["maturity_date"]),
            "amount": float(quantize_money(r["amount"])),
        }
        for r in rows
    ]


@cash_bank_router.post("/cheques", status_code=status.HTTP_201_CREATED)
async def create_cheque(
    payload: ChequeCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    issue_dt = payload.issue_date or date.today()
    base_currency = (tenant.currency_code or "USD").upper()
    tx_cur = payload.currency_code.upper()
    fx = await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=tx_cur, as_of_date=issue_dt)
    amt = quantize_money(payload.amount)
    init_status = "RECEIVED" if payload.direction == "RECEIVED" else "ISSUED"

    chq_id = (
        await db.execute(
            text(
                """
                INSERT INTO cheques (
                    cheque_no, direction, campus_id, bank_account_id, counterparty_name,
                    student_id, vendor_id, issue_date, maturity_date, amount,
                    currency_code, fx_rate_used, status, notes, created_by
                )
                VALUES (
                    :cno, :dir, :cid, :bid, :cp,
                    :sid, :vid, :idt, :mdt, :amt,
                    :cur, :fx, :st, :notes, CAST(:uid AS uuid)
                )
                RETURNING id
                """
            ),
            {
                "cno": payload.cheque_no.strip(),
                "dir": payload.direction,
                "cid": payload.campus_id,
                "bid": payload.bank_account_id,
                "cp": payload.counterparty_name.strip(),
                "sid": payload.student_id,
                "vid": payload.vendor_id,
                "idt": issue_dt,
                "mdt": payload.maturity_date,
                "amt": amt,
                "cur": tx_cur,
                "fx": fx,
                "st": init_status,
                "notes": payload.notes,
                "uid": current_user.user_id,
            },
        )
    ).scalar_one()

    je = None
    if payload.direction == "ISSUED":
        # Issuing a PDC to a vendor: DR 2010 AP / CR 2020 PDC Payable
        je = await post_journal_entry(
            db,
            campus_id=payload.campus_id,
            entry_date=issue_dt,
            reference_type="CHEQUE",
            reference_id=chq_id,
            description=f"Issued PDC Cheque #{payload.cheque_no} to {payload.counterparty_name}",
            lines=[
                JournalLineInput(account_code=ACCOUNT_ACCOUNTS_PAYABLE, debit=amt),
                JournalLineInput(account_code=ACCOUNT_PDC_PAYABLE, credit=amt),
            ],
            created_by=current_user.user_id,
            entry_prefix="CHQ-JE",
            currency_code=tx_cur,
            fx_rate_used=fx,
            base_currency=base_currency,
            idempotency_key=f"chq-iss:{chq_id}",
        )
        await db.execute(
            text("UPDATE cheques SET deposit_journal_entry_id = CAST(:je AS uuid) WHERE id = :id"),
            {"je": je["journal_entry_id"], "id": chq_id},
        )

    await db.commit()
    return {
        "id": str(chq_id),
        "cheque_no": payload.cheque_no.strip(),
        "direction": payload.direction,
        "status": init_status,
        "amount": float(amt),
        "journal_entry": je,
    }


@cash_bank_router.post("/cheques/{cheque_id}/deposit")
async def deposit_received_cheque(
    cheque_id: UUID,
    payload: ChequeActionRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    chq = (
        await db.execute(text("SELECT * FROM cheques WHERE id = :id FOR UPDATE"), {"id": cheque_id})
    ).mappings().first()
    if not chq:
        raise HTTPException(status_code=404, detail="Cheque not found.")
    assert_campus_access(current_user, chq["campus_id"])
    if chq["direction"] != "RECEIVED" or chq["status"] != "RECEIVED":
        raise HTTPException(status_code=409, detail="Only RECEIVED cheques in RECEIVED status can be deposited.")

    act_dt = payload.action_date or date.today()
    amt = quantize_money(chq["amount"])
    cr_acc = ACCOUNT_TUITION_RECEIVABLE if chq["student_id"] else ACCOUNT_MAIN_CASH
    je = await post_journal_entry(
        db,
        campus_id=chq["campus_id"],
        entry_date=act_dt,
        reference_type="CHEQUE",
        reference_id=chq["id"],
        description=f"Deposit Cheque #{chq['cheque_no']} under collection",
        lines=[
            JournalLineInput(account_code=ACCOUNT_PDC_RECEIVABLE, debit=amt),
            JournalLineInput(account_code=cr_acc, credit=amt),
        ],
        created_by=current_user.user_id,
        entry_prefix="CHQ-DEP",
        currency_code=chq["currency_code"],
        fx_rate_used=quantize_fx(chq["fx_rate_used"]),
        base_currency=(tenant.currency_code or "USD").upper(),
        idempotency_key=f"chq-dep:{chq['id']}",
    )
    await db.execute(
        text(
            "UPDATE cheques SET status = 'DEPOSITED', deposit_journal_entry_id = CAST(:je AS uuid), updated_at = NOW() WHERE id = :id"
        ),
        {"je": je["journal_entry_id"], "id": chq["id"]},
    )
    await db.commit()
    return {"id": str(chq["id"]), "status": "DEPOSITED", "journal_entry": je}


@cash_bank_router.post("/cheques/{cheque_id}/clear")
async def clear_cheque(
    cheque_id: UUID,
    payload: ChequeActionRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    chq = (
        await db.execute(
            text(
                """
                SELECT c.*, ga.code AS bank_gl_code
                FROM cheques c
                JOIN bank_accounts ba ON ba.id = c.bank_account_id
                JOIN gl_accounts ga ON ga.id = ba.gl_account_id
                WHERE c.id = :id
                FOR UPDATE OF c
                """
            ),
            {"id": cheque_id},
        )
    ).mappings().first()
    if not chq:
        raise HTTPException(status_code=404, detail="Cheque not found.")
    assert_campus_access(current_user, chq["campus_id"])
    if chq["direction"] == "RECEIVED" and chq["status"] != "DEPOSITED":
        raise HTTPException(status_code=409, detail="Received cheque must be DEPOSITED before clearing.")
    if chq["direction"] == "ISSUED" and chq["status"] != "ISSUED":
        raise HTTPException(status_code=409, detail="Issued cheque must be in ISSUED status to clear.")

    act_dt = payload.action_date or date.today()
    amt = quantize_money(chq["amount"])
    if chq["direction"] == "RECEIVED":
        lines = [
            JournalLineInput(account_code=chq["bank_gl_code"], debit=amt),
            JournalLineInput(account_code=ACCOUNT_PDC_RECEIVABLE, credit=amt),
        ]
    else:
        lines = [
            JournalLineInput(account_code=ACCOUNT_PDC_PAYABLE, debit=amt),
            JournalLineInput(account_code=chq["bank_gl_code"], credit=amt),
        ]

    je = await post_journal_entry(
        db,
        campus_id=chq["campus_id"],
        entry_date=act_dt,
        reference_type="CHEQUE",
        reference_id=chq["id"],
        description=f"Clear {chq['direction']} Cheque #{chq['cheque_no']}",
        lines=lines,
        created_by=current_user.user_id,
        entry_prefix="CHQ-CLR",
        currency_code=chq["currency_code"],
        fx_rate_used=quantize_fx(chq["fx_rate_used"]),
        base_currency=(tenant.currency_code or "USD").upper(),
        idempotency_key=f"chq-clr:{chq['id']}",
    )
    await db.execute(
        text(
            "UPDATE cheques SET status = 'CLEARED', clear_journal_entry_id = CAST(:je AS uuid), updated_at = NOW() WHERE id = :id"
        ),
        {"je": je["journal_entry_id"], "id": chq["id"]},
    )
    await db.commit()
    return {"id": str(chq["id"]), "status": "CLEARED", "journal_entry": je}


@cash_bank_router.post("/cheques/{cheque_id}/bounce")
async def bounce_cheque(
    cheque_id: UUID,
    payload: ChequeActionRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    chq = (
        await db.execute(text("SELECT * FROM cheques WHERE id = :id FOR UPDATE"), {"id": cheque_id})
    ).mappings().first()
    if not chq:
        raise HTTPException(status_code=404, detail="Cheque not found.")
    assert_campus_access(current_user, chq["campus_id"])
    if chq["status"] not in ("DEPOSITED", "ISSUED"):
        raise HTTPException(status_code=409, detail=f"Cannot bounce cheque in {chq['status']} status.")

    act_dt = payload.action_date or date.today()
    amt = quantize_money(chq["amount"])
    if chq["direction"] == "RECEIVED":
        dr_acc = ACCOUNT_TUITION_RECEIVABLE if chq["student_id"] else ACCOUNT_MAIN_CASH
        lines = [
            JournalLineInput(account_code=dr_acc, debit=amt),
            JournalLineInput(account_code=ACCOUNT_PDC_RECEIVABLE, credit=amt),
        ]
    else:
        lines = [
            JournalLineInput(account_code=ACCOUNT_PDC_PAYABLE, debit=amt),
            JournalLineInput(account_code=ACCOUNT_ACCOUNTS_PAYABLE, credit=amt),
        ]
    je = await post_journal_entry(
        db,
        campus_id=chq["campus_id"],
        entry_date=act_dt,
        reference_type="CHEQUE",
        reference_id=chq["id"],
        description=f"Bounced {chq['direction']} Cheque #{chq['cheque_no']}",
        lines=lines,
        created_by=current_user.user_id,
        entry_prefix="CHQ-BNC",
        currency_code=chq["currency_code"],
        fx_rate_used=quantize_fx(chq["fx_rate_used"]),
        base_currency=(tenant.currency_code or "USD").upper(),
        idempotency_key=f"chq-bnc:{chq['id']}",
    )
    await db.execute(
        text(
            "UPDATE cheques SET status = 'BOUNCED', bounce_journal_entry_id = CAST(:je AS uuid), updated_at = NOW() WHERE id = :id"
        ),
        {"je": je["journal_entry_id"], "id": chq["id"]},
    )
    await db.commit()
    return {"id": str(chq["id"]), "status": "BOUNCED", "journal_entry": je}


# ------------------------------------------------------------------
# 4. Petty Cash Imprest Funds & Vouchers
# ------------------------------------------------------------------
@cash_bank_router.get("/petty-cash/funds")
async def list_petty_cash_funds(
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["f.is_active = TRUE"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("f.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("f.campus_id = ANY(:allowed)")
        params["allowed"] = allowed

    rows = (
        await db.execute(
            text(
                f"""
                SELECT f.id::text AS id, f.campus_id::text AS campus_id, f.code,
                       f.name_en, f.name_ar, f.custodian_name, ga.code AS gl_account_code,
                       f.imprest_limit, f.current_balance, f.currency_code
                FROM petty_cash_funds f
                JOIN gl_accounts ga ON ga.id = f.gl_account_id
                WHERE {' AND '.join(conds)}
                ORDER BY f.code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "imprest_limit": float(quantize_money(r["imprest_limit"])),
            "current_balance": float(quantize_money(r["current_balance"])),
        }
        for r in rows
    ]


@cash_bank_router.post("/petty-cash/funds", status_code=status.HTTP_201_CREATED)
async def create_petty_cash_fund(
    payload: PettyCashFundCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)
    init_amt = quantize_money(payload.initial_amount)
    limit = quantize_money(payload.imprest_limit)
    if init_amt > limit:
        raise HTTPException(status_code=422, detail="initial_amount cannot exceed imprest_limit.")

    gl_id, gl_code = await _get_or_create_dedicated_asset_gl(
        db,
        requested_code=None,
        account_code=payload.code,
        name_en=payload.name_en.strip(),
        name_ar=payload.name_ar.strip(),
        account_kind="PETTY_CASH",
    )
    fund_id = (
        await db.execute(
            text(
                """
                INSERT INTO petty_cash_funds (
                    campus_id, code, name_en, name_ar, custodian_name,
                    custodian_user_id, gl_account_id, imprest_limit,
                    current_balance, currency_code
                )
                VALUES (
                    :cid, :code, :en, :ar, :cname,
                    :cuid, :gl_id, :lim, :bal, :cur
                )
                RETURNING id
                """
            ),
            {
                "cid": payload.campus_id,
                "code": payload.code.strip().upper(),
                "en": payload.name_en.strip(),
                "ar": payload.name_ar.strip(),
                "cname": payload.custodian_name.strip(),
                "cuid": payload.custodian_user_id,
                "gl_id": gl_id,
                "lim": limit,
                "bal": init_amt,
                "cur": payload.currency_code.upper(),
            },
        )
    ).scalar_one()

    je = None
    if init_amt > Decimal("0.00"):
        src_gl = ACCOUNT_MAIN_CASH
        if payload.initial_funding_bank_account_id is not None:
            row = (
                await db.execute(
                    text(
                        "SELECT ga.code FROM bank_accounts ba JOIN gl_accounts ga ON ga.id = ba.gl_account_id WHERE ba.id = :id"
                    ),
                    {"id": payload.initial_funding_bank_account_id},
                )
            ).mappings().first()
            if not row:
                raise HTTPException(status_code=404, detail="Initial funding bank account not found.")
            src_gl = row["code"]
        tx_dt = payload.entry_date or date.today()
        base_currency = (tenant.currency_code or "USD").upper()
        tx_cur = payload.currency_code.upper()
        fx = await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=tx_cur, as_of_date=tx_dt)
        je = await post_journal_entry(
            db,
            campus_id=payload.campus_id,
            entry_date=tx_dt,
            reference_type="PETTY_CASH",
            reference_id=fund_id,
            description=f"Initial Imprest Funding for Petty Cash {payload.code}",
            lines=[
                JournalLineInput(account_code=gl_code, debit=init_amt),
                JournalLineInput(account_code=src_gl, credit=init_amt),
            ],
            created_by=current_user.user_id,
            entry_prefix="PC-INIT",
            currency_code=tx_cur,
            fx_rate_used=fx,
            base_currency=base_currency,
            idempotency_key=f"pc-init:{fund_id}",
        )

    await db.commit()
    return {
        "id": str(fund_id),
        "code": payload.code.strip().upper(),
        "gl_account_code": gl_code,
        "imprest_limit": float(limit),
        "current_balance": float(init_amt),
        "journal_entry": je,
    }


@cash_bank_router.get("/petty-cash/vouchers")
async def list_petty_cash_vouchers(
    fund_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("v.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("v.campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if fund_id is not None:
        conds.append("v.fund_id = :fid")
        params["fid"] = fund_id

    rows = (
        await db.execute(
            text(
                f"""
                SELECT v.id::text AS id, v.voucher_no, v.fund_id::text AS fund_id, f.code AS fund_code,
                       v.voucher_type, v.voucher_date, v.amount, v.expense_gl_code,
                       v.description, v.receipt_ref, v.status, v.journal_entry_id::text AS journal_entry_id
                FROM petty_cash_vouchers v
                JOIN petty_cash_funds f ON f.id = v.fund_id
                WHERE {' AND '.join(conds)}
                ORDER BY v.voucher_date DESC, v.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {**dict(r), "voucher_date": str(r["voucher_date"]), "amount": float(quantize_money(r["amount"]))}
        for r in rows
    ]


@cash_bank_router.post("/petty-cash/vouchers", status_code=status.HTTP_201_CREATED)
async def create_petty_cash_voucher(
    payload: PettyCashVoucherCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    idem = (payload.idempotency_key or "").strip() or None
    if idem:
        existing = (
            await db.execute(
                text("SELECT id::text AS id, voucher_no, amount, journal_entry_id::text AS je_id FROM petty_cash_vouchers WHERE idempotency_key = :k"),
                {"k": idem},
            )
        ).mappings().first()
        if existing:
            return {"idempotent_replay": True, **dict(existing), "amount": float(quantize_money(existing["amount"]))}

    fund = (
        await db.execute(
            text(
                """
                SELECT f.*, ga.code AS gl_code
                FROM petty_cash_funds f
                JOIN gl_accounts ga ON ga.id = f.gl_account_id
                WHERE f.id = :fid
                FOR UPDATE OF f
                """
            ),
            {"fid": payload.fund_id},
        )
    ).mappings().first()
    if not fund:
        raise HTTPException(status_code=404, detail="Petty cash fund not found.")
    assert_campus_access(current_user, fund["campus_id"])

    amt = quantize_money(payload.amount)
    bal = quantize_money(fund["current_balance"])
    lim = quantize_money(fund["imprest_limit"])
    v_dt = payload.voucher_date or date.today()
    base_currency = (tenant.currency_code or "USD").upper()
    tx_cur = str(fund["currency_code"]).upper()
    fx = await resolve_locked_fx_rate(db, base_currency=base_currency, quote_currency=tx_cur, as_of_date=v_dt)

    if payload.voucher_type == "EXPENSE":
        if not payload.expense_gl_code:
            raise HTTPException(status_code=422, detail="expense_gl_code is required for EXPENSE voucher.")
        if amt > bal:
            raise HTTPException(
                status_code=409,
                detail=f"Insufficient petty cash balance ({bal}) for expense voucher ({amt}).",
            )
        new_bal = quantize_money(bal - amt)
        lines = [
            JournalLineInput(account_code=payload.expense_gl_code.strip(), debit=amt),
            JournalLineInput(account_code=fund["gl_code"], credit=amt),
        ]
    else:
        if bal + amt > lim:
            raise HTTPException(
                status_code=409,
                detail=f"Replenishment ({amt}) + current balance ({bal}) exceeds imprest limit ({lim}).",
            )
        src_gl = ACCOUNT_MAIN_CASH
        if payload.source_bank_account_id is not None:
            brow = (
                await db.execute(
                    text("SELECT ga.code FROM bank_accounts ba JOIN gl_accounts ga ON ga.id = ba.gl_account_id WHERE ba.id = :id"),
                    {"id": payload.source_bank_account_id},
                )
            ).mappings().first()
            if not brow:
                raise HTTPException(status_code=404, detail="Source bank account not found.")
            src_gl = brow["code"]
        new_bal = quantize_money(bal + amt)
        lines = [
            JournalLineInput(account_code=fund["gl_code"], debit=amt),
            JournalLineInput(account_code=src_gl, credit=amt),
        ]

    budget_warning = None
    if payload.voucher_type == "EXPENSE" and payload.expense_gl_code:
        base_amt = compute_base_currency_amount(
            amt, currency_code=tx_cur, fx_rate_used=fx, base_currency=base_currency
        )
        budget_warning = await enforce_budget_encumbrance(
            db,
            institution_type=tenant.institution_type,
            institution_sector=tenant.institution_sector,
            campus_id=fund["campus_id"],
            gl_code=payload.expense_gl_code.strip(),
            amount_base=base_amt,
            entry_date=v_dt,
            reference_label=f"Petty Cash Voucher {payload.description.strip()[:40]}",
        )

    v_no = f"PCV-{v_dt.strftime('%Y%m')}-{uuid4().hex[:6].upper()}"
    v_id = (
        await db.execute(
            text(
                """
                INSERT INTO petty_cash_vouchers (
                    voucher_no, fund_id, campus_id, voucher_type, voucher_date,
                    amount, expense_gl_code, source_bank_account_id, description,
                    receipt_ref, status, idempotency_key, created_by
                )
                VALUES (
                    :vno, :fid, :cid, :vtype, :vdt,
                    :amt, :egl, :sbid, :desc,
                    :rref, 'POSTED', :idem, CAST(:uid AS uuid)
                )
                RETURNING id
                """
            ),
            {
                "vno": v_no,
                "fid": fund["id"],
                "cid": fund["campus_id"],
                "vtype": payload.voucher_type,
                "vdt": v_dt,
                "amt": amt,
                "egl": payload.expense_gl_code.strip() if payload.expense_gl_code else None,
                "sbid": payload.source_bank_account_id,
                "desc": payload.description.strip(),
                "rref": payload.receipt_ref,
                "idem": idem,
                "uid": current_user.user_id,
            },
        )
    ).scalar_one()

    je = await post_journal_entry(
        db,
        campus_id=fund["campus_id"],
        entry_date=v_dt,
        reference_type="PETTY_CASH",
        reference_id=v_id,
        description=f"Petty Cash {payload.voucher_type} {v_no}: {payload.description.strip()}",
        lines=lines,
        created_by=current_user.user_id,
        entry_prefix="PCV-JE",
        currency_code=tx_cur,
        fx_rate_used=fx,
        base_currency=base_currency,
        idempotency_key=f"pcv:{v_id}",
    )
    await db.execute(
        text("UPDATE petty_cash_vouchers SET journal_entry_id = CAST(:je AS uuid) WHERE id = :id"),
        {"je": je["journal_entry_id"], "id": v_id},
    )
    await db.execute(
        text("UPDATE petty_cash_funds SET current_balance = :bal, updated_at = NOW() WHERE id = :id"),
        {"bal": new_bal, "id": fund["id"]},
    )
    await db.commit()
    return {
        "idempotent_replay": False,
        "id": str(v_id),
        "voucher_no": v_no,
        "voucher_type": payload.voucher_type,
        "amount": float(amt),
        "new_fund_balance": float(new_bal),
        "journal_entry": je,
        "budget_warning": budget_warning,
    }


# ------------------------------------------------------------------
# 5. Bank Statement CSV Import, Auto-Matching & Reconciliation Sign-Off
# ------------------------------------------------------------------
@cash_bank_router.post("/statements/import-csv", status_code=status.HTTP_201_CREATED)
async def import_bank_statement_csv(
    payload: BankStatementCsvImportRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    bank = (
        await db.execute(
            text("SELECT id, campus_id, gl_account_id, currency_code FROM bank_accounts WHERE id = :id"),
            {"id": payload.bank_account_id},
        )
    ).mappings().first()
    if not bank:
        raise HTTPException(status_code=404, detail="Bank account not found.")
    assert_campus_access(current_user, bank["campus_id"])

    stmt_id = (
        await db.execute(
            text(
                """
                INSERT INTO bank_statements (
                    bank_account_id, campus_id, statement_ref, period_start, period_end,
                    opening_balance, closing_balance, currency_code, imported_by
                )
                VALUES (:bid, :cid, :ref, :ps, :pe, :ob, :cb, :cur, CAST(:uid AS uuid))
                RETURNING id
                """
            ),
            {
                "bid": bank["id"],
                "cid": bank["campus_id"],
                "ref": payload.statement_ref.strip(),
                "ps": payload.period_start,
                "pe": payload.period_end,
                "ob": quantize_money(payload.opening_balance),
                "cb": quantize_money(payload.closing_balance),
                "cur": bank["currency_code"],
                "uid": current_user.user_id,
            },
        )
    ).scalar_one()

    # Load candidate unmatched GL journal lines on this bank's dedicated GL account
    gl_lines = (
        await db.execute(
            text(
                f"""
                SELECT jl.id, je.entry_date, je.entry_no, je.description, jl.debit, jl.credit
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.journal_entry_id
                WHERE jl.account_id = :gl_id
                  AND je.status IN {LEDGER_STATUS_SQL}
                  AND je.entry_date BETWEEN :start_win AND :end_win
                  AND NOT EXISTS (
                      SELECT 1 FROM bank_statement_lines bsl WHERE bsl.matched_journal_line_id = jl.id
                  )
                ORDER BY je.entry_date ASC
                """
            ),
            {
                "gl_id": bank["gl_account_id"],
                "start_win": payload.period_start - timedelta(days=7),
                "end_win": payload.period_end + timedelta(days=7),
            },
        )
    ).mappings().all()
    available_gl = list(gl_lines)
    used_gl_ids: set[UUID] = set()

    reader = csv.DictReader(io.StringIO(payload.csv_content.strip()))
    total_lines = 0
    auto_matched = 0
    for row in reader:
        norm = {str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k}
        raw_dt = norm.get("date") or norm.get("tx_date")
        if not raw_dt:
            continue
        tx_dt = date.fromisoformat(raw_dt[:10])
        desc = norm.get("description") or "Bank transaction"
        ref = norm.get("reference") or norm.get("reference_no") or None
        # Bank statement perspective: credit = deposit (+book debit), debit = withdrawal (+book credit)
        stmt_debit = quantize_money(norm.get("debit") or "0.00")
        stmt_credit = quantize_money(norm.get("credit") or "0.00")
        run_bal = quantize_money(norm["balance"]) if norm.get("balance") else None

        matched_jl_id: UUID | None = None
        for gl_ln in available_gl:
            if gl_ln["id"] in used_gl_ids:
                continue
            gl_dr = quantize_money(gl_ln["debit"])
            gl_cr = quantize_money(gl_ln["credit"])
            # Match either bank-convention (stmt_credit == gl_dr / stmt_debit == gl_cr) or book-convention
            amt_match = (
                (stmt_credit > 0 and gl_dr == stmt_credit)
                or (stmt_debit > 0 and gl_cr == stmt_debit)
                or (stmt_debit > 0 and gl_dr == stmt_debit and stmt_credit == 0)
                or (stmt_credit > 0 and gl_cr == stmt_credit and stmt_debit == 0)
            )
            date_close = abs((gl_ln["entry_date"] - tx_dt).days) <= 5
            ref_match = bool(ref and (ref in str(gl_ln["entry_no"]) or ref in str(gl_ln["description"])))
            if amt_match and (date_close or ref_match):
                matched_jl_id = gl_ln["id"]
                used_gl_ids.add(matched_jl_id)
                auto_matched += 1
                break

        await db.execute(
            text(
                """
                INSERT INTO bank_statement_lines (
                    statement_id, tx_date, description, reference_no,
                    debit_amount, credit_amount, running_balance,
                    match_status, matched_journal_line_id, matched_at
                )
                VALUES (
                    :sid, :tdt, :desc, :ref,
                    :dr, :cr, :rbal,
                    :mst, :mjl, :mat
                )
                """
            ),
            {
                "sid": stmt_id,
                "tdt": tx_dt,
                "desc": desc,
                "ref": ref,
                "dr": stmt_debit,
                "cr": stmt_credit,
                "rbal": run_bal,
                "mst": "AUTO_MATCHED" if matched_jl_id else "UNMATCHED",
                "mjl": matched_jl_id,
                "mat": datetime.now(timezone.utc) if matched_jl_id else None,
            },
        )
        total_lines += 1

    await db.commit()
    return {
        "statement_id": str(stmt_id),
        "statement_ref": payload.statement_ref.strip(),
        "lines_imported": total_lines,
        "auto_matched": auto_matched,
        "unmatched": total_lines - auto_matched,
    }


@cash_bank_router.get("/statements")
async def list_bank_statements(
    bank_account_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("s.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("s.campus_id = ANY(:allowed)")
        params["allowed"] = allowed
    if bank_account_id is not None:
        conds.append("s.bank_account_id = :bid")
        params["bid"] = bank_account_id

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text AS id, s.bank_account_id::text AS bank_account_id,
                       ba.account_code AS bank_code, s.statement_ref,
                       s.period_start, s.period_end, s.opening_balance, s.closing_balance, s.currency_code,
                       (SELECT COUNT(*) FROM bank_statement_lines l WHERE l.statement_id = s.id) AS total_lines,
                       (SELECT COUNT(*) FROM bank_statement_lines l WHERE l.statement_id = s.id AND l.match_status <> 'UNMATCHED') AS matched_lines
                FROM bank_statements s
                JOIN bank_accounts ba ON ba.id = s.bank_account_id
                WHERE {' AND '.join(conds)}
                ORDER BY s.period_end DESC, s.imported_at DESC
                LIMIT 100
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "period_start": str(r["period_start"]),
            "period_end": str(r["period_end"]),
            "opening_balance": float(quantize_money(r["opening_balance"])),
            "closing_balance": float(quantize_money(r["closing_balance"])),
        }
        for r in rows
    ]


@cash_bank_router.get("/statements/{statement_id}/lines")
async def list_statement_lines(
    statement_id: UUID,
    _current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, tx_date, description, reference_no,
                       debit_amount, credit_amount, running_balance,
                       match_status, matched_journal_line_id::text AS matched_journal_line_id
                FROM bank_statement_lines
                WHERE statement_id = :sid
                ORDER BY tx_date ASC, id ASC
                """
            ),
            {"sid": statement_id},
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "tx_date": str(r["tx_date"]),
            "debit_amount": float(quantize_money(r["debit_amount"])),
            "credit_amount": float(quantize_money(r["credit_amount"])),
            "running_balance": float(quantize_money(r["running_balance"])) if r["running_balance"] is not None else None,
        }
        for r in rows
    ]


@cash_bank_router.post("/statements/lines/{line_id}/match")
async def manual_match_statement_line(
    line_id: UUID,
    payload: BankLineMatchRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    ln = (
        await db.execute(
            text(
                """
                SELECT l.id, s.campus_id
                FROM bank_statement_lines l
                JOIN bank_statements s ON s.id = l.statement_id
                WHERE l.id = :lid
                """
            ),
            {"lid": line_id},
        )
    ).mappings().first()
    if not ln:
        raise HTTPException(status_code=404, detail="Statement line not found.")
    assert_campus_access(current_user, ln["campus_id"])

    if payload.journal_line_id is None:
        await db.execute(
            text(
                "UPDATE bank_statement_lines SET match_status = 'UNMATCHED', matched_journal_line_id = NULL, matched_at = NULL WHERE id = :id"
            ),
            {"id": line_id},
        )
        await db.commit()
        return {"line_id": str(line_id), "match_status": "UNMATCHED"}

    await db.execute(
        text(
            "UPDATE bank_statement_lines SET match_status = 'MANUAL_MATCHED', matched_journal_line_id = :jl, matched_at = NOW() WHERE id = :id"
        ),
        {"jl": payload.journal_line_id, "id": line_id},
    )
    await db.commit()
    return {
        "line_id": str(line_id),
        "match_status": "MANUAL_MATCHED",
        "matched_journal_line_id": str(payload.journal_line_id),
    }


@cash_bank_router.post("/reconciliations/sign-off", status_code=status.HTTP_201_CREATED)
async def sign_off_bank_reconciliation(
    payload: BankReconciliationSignOffRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    stmt = (
        await db.execute(
            text(
                """
                SELECT s.id, s.bank_account_id, s.campus_id, s.period_end, s.closing_balance,
                       ba.gl_account_id
                FROM bank_statements s
                JOIN bank_accounts ba ON ba.id = s.bank_account_id
                WHERE s.id = :sid AND s.bank_account_id = :bid
                """
            ),
            {"sid": payload.statement_id, "bid": payload.bank_account_id},
        )
    ).mappings().first()
    if not stmt:
        raise HTTPException(status_code=404, detail="Bank statement not found for the specified account.")
    assert_campus_access(current_user, stmt["campus_id"])

    as_of = payload.as_of_date or stmt["period_end"]
    book_bal = await _compute_gl_account_book_balance(db, stmt["gl_account_id"], as_of_date=as_of)
    stmt_bal = quantize_money(stmt["closing_balance"])
    out_dep = quantize_money(payload.outstanding_deposits)
    out_chq = quantize_money(payload.outstanding_cheques)
    adj_bank = quantize_money(stmt_bal + out_dep - out_chq)
    diff = quantize_money(adj_bank - book_bal)
    rec_status = "RECONCILED" if diff == Decimal("0.00") else "DRAFT"

    signed_by = UUID(current_user.user_id) if rec_status == "RECONCILED" else None
    signed_at = datetime.now(timezone.utc) if rec_status == "RECONCILED" else None
    rec_id = (
        await db.execute(
            text(
                """
                INSERT INTO bank_reconciliations (
                    bank_account_id, statement_id, campus_id, as_of_date,
                    book_balance, statement_balance, outstanding_deposits, outstanding_cheques,
                    adjusted_bank_balance, difference, status,
                    signed_off_by, signed_off_at, notes
                )
                VALUES (
                    :bid, :sid, :cid, :as_of,
                    :book, :stmt, :odep, :ochq,
                    :adj, :diff, :st,
                    :sby, :sat,
                    :notes
                )
                RETURNING id::text
                """
            ),
            {
                "bid": stmt["bank_account_id"],
                "sid": stmt["id"],
                "cid": stmt["campus_id"],
                "as_of": as_of,
                "book": book_bal,
                "stmt": stmt_bal,
                "odep": out_dep,
                "ochq": out_chq,
                "adj": adj_bank,
                "diff": diff,
                "st": rec_status,
                "sby": signed_by,
                "sat": signed_at,
                "notes": payload.notes,
            },
        )
    ).scalar_one()
    await db.commit()
    return {
        "id": rec_id,
        "as_of_date": str(as_of),
        "book_balance": float(book_bal),
        "statement_balance": float(stmt_bal),
        "outstanding_deposits": float(out_dep),
        "outstanding_cheques": float(out_chq),
        "adjusted_bank_balance": float(adj_bank),
        "difference": float(diff),
        "status": rec_status,
    }


@cash_bank_router.get("/reconciliations")
async def list_bank_reconciliations(
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    eff_campus, allowed = resolve_campus_scope(current_user, campus_id)
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if eff_campus is not None:
        conds.append("r.campus_id = :cid")
        params["cid"] = eff_campus
    elif allowed is not None:
        conds.append("r.campus_id = ANY(:allowed)")
        params["allowed"] = allowed

    rows = (
        await db.execute(
            text(
                f"""
                SELECT r.id::text AS id, ba.account_code AS bank_code, s.statement_ref,
                       r.as_of_date, r.book_balance, r.statement_balance,
                       r.outstanding_deposits, r.outstanding_cheques,
                       r.adjusted_bank_balance, r.difference, r.status, r.signed_off_at
                FROM bank_reconciliations r
                JOIN bank_accounts ba ON ba.id = r.bank_account_id
                JOIN bank_statements s ON s.id = r.statement_id
                WHERE {' AND '.join(conds)}
                ORDER BY r.as_of_date DESC, r.created_at DESC
                LIMIT 100
                """
            ),
            params,
        )
    ).mappings().all()
    return [
        {
            **dict(r),
            "as_of_date": str(r["as_of_date"]),
            "book_balance": float(quantize_money(r["book_balance"])),
            "statement_balance": float(quantize_money(r["statement_balance"])),
            "outstanding_deposits": float(quantize_money(r["outstanding_deposits"])),
            "outstanding_cheques": float(quantize_money(r["outstanding_cheques"])),
            "adjusted_bank_balance": float(quantize_money(r["adjusted_bank_balance"])),
            "difference": float(quantize_money(r["difference"])),
            "signed_off_at": r["signed_off_at"].isoformat() if r["signed_off_at"] else None,
        }
        for r in rows
    ]
