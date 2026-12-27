"""Corporate & Ministry 'For Teams' Seat Licensing, Pricing Tiers & Double-Entry GL Engine (Phase U4)."""
from __future__ import annotations

import secrets
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.modules.finance.gl_service import (
    ACCOUNT_BANK_CURRENT,
    ACCOUNT_CORPORATE_TEAM_REVENUE,
    ACCOUNT_TAXES_ZAKAT_PAYABLE,
    JournalLineInput,
    post_journal_entry,
    quantize_fx,
    quantize_money,
    resolve_locked_fx_rate,
)

MIN_TEAM_SEATS = 3
MAX_TEAM_SEATS = 5000

VOLUME_PRICING_TIERS: list[dict[str, Any]] = [
    {
        "tier_code": "STARTER_TEAM",
        "min_seats": 3,
        "max_seats": 19,
        "price_per_seat": Decimal("49.00"),
        "discount_pct": 0,
        "label_en": "Starter Team (3–19 seats)",
        "label_ar": "فريق متنامٍ (3–19 مقعداً)",
    },
    {
        "tier_code": "GROWTH_ORG",
        "min_seats": 20,
        "max_seats": 99,
        "price_per_seat": Decimal("39.00"),
        "discount_pct": 20,
        "label_en": "Organization & Department (20–99 seats)",
        "label_ar": "مؤسسات وإدارات (20–99 مقعداً)",
    },
    {
        "tier_code": "ENTERPRISE_MINISTRY",
        "min_seats": 100,
        "max_seats": 5000,
        "price_per_seat": Decimal("29.00"),
        "discount_pct": 41,
        "label_en": "Enterprise & Ministry (100+ seats)",
        "label_ar": "وزارات ومؤسسات كبرى (+100 مقعد)",
    },
]


def calculate_volume_tier_price(seat_count: int) -> dict[str, Any]:
    """Determines volume-tier unit price for a given seat count."""
    seats = max(MIN_TEAM_SEATS, int(seat_count))
    for tier in VOLUME_PRICING_TIERS:
        if tier["min_seats"] <= seats <= tier["max_seats"]:
            return {
                "tier_code": tier["tier_code"],
                "label_en": tier["label_en"],
                "label_ar": tier["label_ar"],
                "price_per_seat": tier["price_per_seat"],
                "discount_pct": tier["discount_pct"],
            }
    last = VOLUME_PRICING_TIERS[-1]
    return {
        "tier_code": last["tier_code"],
        "label_en": last["label_en"],
        "label_ar": last["label_ar"],
        "price_per_seat": last["price_per_seat"],
        "discount_pct": last["discount_pct"],
    }


def generate_team_license_code() -> str:
    year = datetime.now(timezone.utc).year
    token = secrets.token_hex(3).upper()[:5]
    return f"TEAM-{year}-{token}"


async def generate_sequential_team_invoice_number(db: AsyncSession) -> str:
    year = datetime.now(timezone.utc).year
    prefix = f"TEAM-INV-{year}-"
    existing_cnt = int(
        (
            await db.execute(
                text("SELECT COUNT(*) FROM corporate_team_licenses WHERE invoice_number LIKE :p"),
                {"p": f"{prefix}%"},
            )
        ).scalar_one()
        or 0
    )
    seq = existing_cnt + 1
    for _ in range(50):
        candidate = f"{prefix}{seq:04d}"
        clash = (
            await db.execute(
                text("SELECT 1 FROM corporate_team_licenses WHERE invoice_number = :inv LIMIT 1"),
                {"inv": candidate},
            )
        ).scalar_one_or_none()
        if not clash:
            return candidate
        seq += 1
    return f"{prefix}{secrets.token_hex(3).upper()}"


async def ensure_corporate_team_gl_accounts(db: AsyncSession) -> None:
    """Idempotently ensures CoA account 4130 (Corporate Training & Team Seat Revenue) exists in `gl_accounts`."""
    await db.execute(
        text(
            """
            INSERT INTO gl_accounts (
                code, name_en, name_ar, account_type, parent_id,
                allow_posting, is_control_account, is_active
            )
            SELECT
                '4130',
                'Corporate Training & Team Seat Revenue',
                'إيرادات تدريب المؤسسات ومقاعد الفرق',
                'REVENUE',
                (SELECT id FROM gl_accounts WHERE code = '4000' LIMIT 1),
                TRUE,
                FALSE,
                TRUE
            WHERE EXISTS (SELECT 1 FROM gl_accounts WHERE code = '4000')
            ON CONFLICT (code) DO UPDATE
            SET is_active = TRUE, allow_posting = TRUE
            """
        )
    )


async def post_team_license_journal_entry(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    license_id: UUID,
    license_code: str,
    invoice_number: str,
    organization_name: str,
    subtotal_amount: Decimal,
    vat_amount: Decimal,
    total_amount: Decimal,
    currency_code: str,
    created_by: UUID | str | None,
    idempotency_key: str,
    description_suffix: str = "",
) -> dict[str, Any] | None:
    """Posts balanced double-entry GL Journal Entry when `total_amount > 0`:
    DR 1102 (Bank / Payment Clearing) = total_amount
    CR 4130 (Corporate Training & Team Seat Revenue) = subtotal_amount
    CR 2200 (Taxes & Zakat Payable) = vat_amount (when vat_amount > 0)
    """
    tot = quantize_money(total_amount)
    sub = quantize_money(subtotal_amount)
    vat = quantize_money(vat_amount)
    if tot <= Decimal("0.00"):
        return None
    if sub + vat != tot:
        sub = quantize_money(tot - vat)

    await ensure_corporate_team_gl_accounts(db)

    campus_id = (
        await db.execute(text("SELECT id FROM campuses ORDER BY created_at ASC LIMIT 1"))
    ).scalar_one_or_none()
    if campus_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tenant has no campus configured for GL journal posting.",
        )

    entry_dt = date.today()
    tx_cur = (currency_code or tenant.currency_code or "USD").upper()
    base_cur = (tenant.currency_code or "USD").upper()
    if tx_cur == base_cur:
        fx_used = Decimal("1.000000")
    else:
        fx_used = quantize_fx(
            await resolve_locked_fx_rate(db, base_currency=base_cur, quote_currency=tx_cur, as_of_date=entry_dt)
        )

    lines: list[JournalLineInput] = [
        JournalLineInput(account_code=ACCOUNT_BANK_CURRENT, debit=tot),
    ]
    if sub > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_CORPORATE_TEAM_REVENUE, credit=sub))
    if vat > Decimal("0.00"):
        lines.append(JournalLineInput(account_code=ACCOUNT_TAXES_ZAKAT_PAYABLE, credit=vat))

    desc = f"Corporate Team License {license_code} ({invoice_number}) — {organization_name}"
    if description_suffix:
        desc = f"{desc} [{description_suffix}]"

    return await post_journal_entry(
        db,
        campus_id=campus_id,
        entry_date=entry_dt,
        reference_type="INVOICE",
        reference_id=license_id,
        description=desc,
        lines=lines,
        created_by=created_by,
        entry_prefix="TEAM-JE",
        currency_code=tx_cur,
        fx_rate_used=fx_used,
        base_currency=base_cur,
        idempotency_key=idempotency_key,
    )
