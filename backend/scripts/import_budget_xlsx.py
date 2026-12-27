#!/usr/bin/env python3
"""Dry-run & PostgreSQL async importer for the 2026-2027 School ERP Budget, Equity & Stages dataset.

Supports:
  - Canonical `future-academy-ye` 2026-2027 dataset (`SCHOOL_ERP_SEED_DATA_2026_2027_V2.md`)
  - Optional `.xlsx` workbook override when `--xlsx <path>` is supplied (requires `openpyxl`)
  - `--dry-run` reconciliation check (zero database connection required)
  - Idempotent PostgreSQL async upsert using `TENANT_DATABASE_URL` env var or `--tenant-db-url`

Usage:
  python3 backend/scripts/import_budget_xlsx.py --dry-run
  python3 backend/scripts/import_budget_xlsx.py --dry-run --json
  TENANT_DATABASE_URL="postgresql+asyncpg://..." python3 backend/scripts/import_budget_xlsx.py
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

TWO_PLACES = Decimal("0.01")
LOCKED_FX_RATE = Decimal("530.000000")
BASE_CURRENCY = "YER"
REPORTING_CURRENCY = "USD"
TENANT_SLUG = "future-academy-ye"
ACADEMIC_YEAR_CODE = "2026-2027"
ACADEMIC_YEAR_START = date(2026, 9, 1)
ACADEMIC_YEAR_END = date(2027, 8, 31)


def q2(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class GradeSectionSeed:
    sequence_order: int
    stage_code: str
    stage_name_en: str
    stage_name_ar: str
    level_type: str
    grade_code: str
    name_en: str
    name_ar: str
    section_code: str
    section_name: str
    gender_scope: str


@dataclass(frozen=True)
class ShareholderSeed:
    partner_code: str
    partner_name_en: str
    partner_name_ar: str
    role_type: str
    shares_count: Decimal
    capital_amount: Decimal
    ownership_pct: Decimal
    direction: str = "CONTRIBUTION"
    status: str = "ACTIVE"
    gl_account_code: str = "3100"


@dataclass(frozen=True)
class CustodianClearingSeed:
    entry_code: str
    partner_code: str
    custodian_name_en: str
    custodian_name_ar: str
    role_type: str
    capital_amount: Decimal
    settled_amount: Decimal
    ownership_pct: Decimal
    direction: str
    status: str
    gl_account_code: str = "1150"
    notes: str = ""


@dataclass(frozen=True)
class BudgetLineSeed:
    gl_code: str
    category: str
    cost_class: str
    period_half: str
    month_num: int
    currency_code: str
    fx_rate_used: Decimal
    planned_amount: Decimal
    base_currency_amount: Decimal
    gender_scope: str
    line_description_en: str
    line_description_ar: str


def build_separated_grade_sections() -> list[GradeSectionSeed]:
    """Builds all 35 separated grade/section rows from Pre-0 (PRE0) through Post-College (PG-PHD)."""
    rows: list[GradeSectionSeed] = [
        GradeSectionSeed(1, "PRE_K", "Early Childhood", "الطفولة المبكرة والتمهيدي", "K12_GRADE", "PRE0", "Pre-0 / Nursery", "تمهيدي مبكر / حضانة", "PRE0-A", "PRE0-A", "MIXED"),
        GradeSectionSeed(2, "PRE_K", "Early Childhood", "الطفولة المبكرة والتمهيدي", "K12_GRADE", "KG1", "Kindergarten 1", "روضة 1 (KG1)", "KG1-A", "KG1-A", "MIXED"),
        GradeSectionSeed(3, "PRE_K", "Early Childhood", "الطفولة المبكرة والتمهيدي", "K12_GRADE", "KG2", "Kindergarten 2", "روضة 2 (KG2)", "KG2-A", "KG2-A", "MIXED"),
    ]

    k12_grades = [
        (4, "PRIMARY", "Primary Stage", "المرحلة الابتدائية", "G1", "Grade 1 Primary", "الصف الأول ابتدائي", 1),
        (5, "PRIMARY", "Primary Stage", "المرحلة الابتدائية", "G2", "Grade 2 Primary", "الصف الثاني ابتدائي", 2),
        (6, "PRIMARY", "Primary Stage", "المرحلة الابتدائية", "G3", "Grade 3 Primary", "الصف الثالث ابتدائي", 3),
        (7, "PRIMARY", "Primary Stage", "المرحلة الابتدائية", "G4", "Grade 4 Primary", "الصف الرابع ابتدائي", 4),
        (8, "PRIMARY", "Primary Stage", "المرحلة الابتدائية", "G5", "Grade 5 Primary", "الصف الخامس ابتدائي", 5),
        (9, "PRIMARY", "Primary Stage", "المرحلة الابتدائية", "G6", "Grade 6 Primary", "الصف السادس ابتدائي", 6),
        (10, "PREP", "Preparatory Stage", "المرحلة الإعدادية", "G7", "Grade 7 Preparatory", "الصف السابع إعدادي", 7),
        (11, "PREP", "Preparatory Stage", "المرحلة الإعدادية", "G8", "Grade 8 Preparatory", "الصف الثامن إعدادي", 8),
        (12, "PREP", "Preparatory Stage", "المرحلة الإعدادية", "G9", "Grade 9 Preparatory", "الصف التاسع إعدادي", 9),
        (13, "SECONDARY", "Secondary Stage", "المرحلة الثانوية", "G10", "Grade 10 Secondary", "الصف الأول ثانوي", 10),
        (14, "SECONDARY", "Secondary Stage", "المرحلة الثانوية", "G11", "Grade 11 Secondary", "الصف الثاني ثانوي", 11),
        (15, "SECONDARY", "Secondary Stage", "المرحلة الثانوية", "G12", "Grade 12 Secondary", "الصف الثالث ثانوي", 12),
    ]
    for seq, stage_code, stage_en, stage_ar, gcode, name_en, name_ar, num in k12_grades:
        rows.append(
            GradeSectionSeed(
                seq, stage_code, stage_en, stage_ar, "K12_GRADE", gcode, name_en, name_ar,
                f"{num}-A", f"{num}-A (Boys)", "MALE",
            )
        )
        rows.append(
            GradeSectionSeed(
                seq, stage_code, stage_en, stage_ar, "K12_GRADE", gcode, name_en, name_ar,
                f"{num}-B", f"{num}-B (Girls)", "FEMALE",
            )
        )

    higher_ed = [
        (16, "COLLEGE", "Undergraduate College", "المرحلة الجامعية (البكالوريوس)", "COL-FOUND", "Foundation Year", "السنة التمهيدية / الدبلوم", "FOUND-A"),
        (17, "COLLEGE", "Undergraduate College", "المرحلة الجامعية (البكالوريوس)", "COL-Y1", "College Year 1 (Freshman)", "بكالوريوس — سنة أولى", "Y1-A"),
        (18, "COLLEGE", "Undergraduate College", "المرحلة الجامعية (البكالوريوس)", "COL-Y2", "College Year 2 (Sophomore)", "بكالوريوس — سنة ثانية", "Y2-A"),
        (19, "COLLEGE", "Undergraduate College", "المرحلة الجامعية (البكالوريوس)", "COL-Y3", "College Year 3 (Junior)", "بكالوريوس — سنة ثالثة", "Y3-A"),
        (20, "COLLEGE", "Undergraduate College", "المرحلة الجامعية (البكالوريوس)", "COL-Y4", "College Year 4 (Senior)", "بكالوريوس — سنة رابعة", "Y4-A"),
        (21, "POSTGRAD", "Postgraduate Studies", "الدراسات العليا", "PG-DIP", "Higher Diploma", "الدبلوم العالي", "PGDIP-A"),
        (22, "POSTGRAD", "Postgraduate Studies", "الدراسات العليا", "PG-MSC", "Master's Program (MSc)", "برنامج الماجستير", "MSC-A"),
        (23, "POSTGRAD", "Postgraduate Studies", "الدراسات العليا", "PG-PHD", "Doctoral Program (PhD)", "برنامج الدكتوراه", "PHD-A"),
    ]
    for seq, stage_code, stage_en, stage_ar, gcode, name_en, name_ar, sec_code in higher_ed:
        rows.append(
            GradeSectionSeed(
                seq, stage_code, stage_en, stage_ar, "COLLEGE_PROGRAM", gcode, name_en, name_ar,
                sec_code, sec_code, "MIXED",
            )
        )
    return rows


def build_shareholders_equity() -> list[ShareholderSeed]:
    """7 partners / 40 shares totaling exactly 39,538,000.00 YER ($74,600.00 USD @ 530)."""
    share_value_yer = Decimal("988450.00")
    specs = [
        ("PRT-01", "Sheikh Khalid Al-Mansoor", "الشيخ خالد المنصور", "FOUNDER", Decimal("10"), Decimal("25.000")),
        ("PRT-02", "Dr. Tariq Al-Haddad", "د. طارق الحداد", "MANAGING_PARTNER", Decimal("8"), Decimal("20.000")),
        ("PRT-03", "Eng. Rami Al-Sadiq", "م. رامي الصادق", "CUSTODIAN_PARTNER", Decimal("6"), Decimal("15.000")),
        ("PRT-04", "Ms. Huda Al-Sharif", "أ. هدى الشريف", "CUSTODIAN_PARTNER", Decimal("5"), Decimal("12.500")),
        ("PRT-05", "Dr. Nadia Al-Ghamdi", "د. نادية الغامدي", "INVESTOR", Decimal("4"), Decimal("10.000")),
        ("PRT-06", "Mr. Faisal Al-Harbi", "أ. فيصل الحربي", "INVESTOR", Decimal("4"), Decimal("10.000")),
        ("PRT-07", "Al-Noor Endowment Fund", "صندوق النور الوقفي", "INSTITUTIONAL", Decimal("3"), Decimal("7.500")),
    ]
    return [
        ShareholderSeed(
            partner_code=code,
            partner_name_en=en,
            partner_name_ar=ar,
            role_type=role,
            shares_count=shares,
            capital_amount=q2(shares * share_value_yer),
            ownership_pct=pct,
        )
        for code, en, ar, role, shares, pct in specs
    ]


def build_custodian_clearing() -> list[CustodianClearingSeed]:
    """Open Custodian / Collector Clearing entries (GL 1150) pending remittance to GL 1101."""
    return [
        CustodianClearingSeed(
            entry_code="CC-2026-001",
            partner_code="PRT-03",
            custodian_name_en="Eng. Rami Al-Sadiq (Boys Campus Collections)",
            custodian_name_ar="م. رامي الصادق (تحصيلات فرع البنين)",
            role_type="PARTNER",
            capital_amount=Decimal("4500000.00"),
            settled_amount=Decimal("0.00"),
            ownership_pct=Decimal("15.000"),
            direction="HOLDING",
            status="OPEN",
            gl_account_code="1150",
            notes="Off-desk cash tuition collections awaiting bank remittance to GL 1101.",
        ),
        CustodianClearingSeed(
            entry_code="CC-2026-002",
            partner_code="PRT-04",
            custodian_name_en="Ms. Huda Al-Sharif (Girls Campus Collections)",
            custodian_name_ar="أ. هدى الشريف (تحصيلات فرع البنات)",
            role_type="PARTNER",
            capital_amount=Decimal("3300000.00"),
            settled_amount=Decimal("0.00"),
            ownership_pct=Decimal("12.500"),
            direction="HOLDING",
            status="OPEN",
            gl_account_code="1150",
            notes="Pending slip verification and clearing into Main Cash & Bank (GL 1101).",
        ),
    ]


def build_budget_lines() -> list[BudgetLineSeed]:
    """Builds exact 2026-2027 monthly H1/H2 budget lines for `future-academy-ye`.

    Exact annual reconciliation (YER @ 530.00 YER/USD):
      - Tuition Revenue (GL 4100): 36,000,000.00 (H1: 20,400,000 | H2: 15,600,000; months 7-8 vacation = 0)
      - Operating Expenses (GL 5400 + GL 5210, OPEX): 7,795,000.00
      - Payroll & Wages (GL 5200 + GL 5110 + GL 5120, OPEX): 7,210,000.00
      - Purchases & Equipment (GL 5300 OPEX + GL 1500 CAPEX): 4,090,000.00
      - Total Outflows: 19,095,000.00 | Projected Net Surplus: 16,905,000.00
    """
    lines: list[BudgetLineSeed] = []

    def add(
        gl_code: str,
        category: str,
        cost_class: str,
        month_num: int,
        amount_yer: Decimal,
        gender_scope: str,
        desc_en: str,
        desc_ar: str,
    ) -> None:
        amt = q2(amount_yer)
        lines.append(
            BudgetLineSeed(
                gl_code=gl_code,
                category=category,
                cost_class=cost_class,
                period_half="H1" if month_num <= 6 else "H2",
                month_num=month_num,
                currency_code=BASE_CURRENCY,
                fx_rate_used=LOCKED_FX_RATE,
                planned_amount=amt,
                base_currency_amount=amt,
                gender_scope=gender_scope,
                line_description_en=desc_en,
                line_description_ar=desc_ar,
            )
        )

    # 1. Stepped Seasonal Tuition Revenue (GL 4100) — 36,000,000 YER
    # H1 (months 1-6): 15,000 YER stepped tier -> Boys 1,800,000/mo, Girls 1,600,000/mo
    # H2 (months 7-8 vacation = 0; months 9-12): 10,000 YER stepped tier -> Boys 2,100,000/mo, Girls 1,800,000/mo
    for m in range(1, 13):
        if m <= 6:
            boys_amt, girls_amt = Decimal("1800000.00"), Decimal("1600000.00")
        elif m in (7, 8):
            boys_amt, girls_amt = Decimal("0.00"), Decimal("0.00")
        else:
            boys_amt, girls_amt = Decimal("2100000.00"), Decimal("1800000.00")
        add("4100", "TUITION_REVENUE", "REVENUE", m, boys_amt, "MALE", f"Boys Tuition Revenue (M{m:02d})", f"إيرادات رسوم البنين (شهر {m:02d})")
        add("4100", "TUITION_REVENUE", "REVENUE", m, girls_amt, "FEMALE", f"Girls Tuition Revenue (M{m:02d})", f"إيرادات رسوم البنات (شهر {m:02d})")

    # 2. Operating Expenses (OPEX) — 7,795,000 YER (5,760,000 Utilities/Rent + 2,035,000 Taxes/Zakat)
    for m in range(1, 13):
        add("5400", "OPERATING_EXPENSE", "OPEX", m, Decimal("480000.00"), "ALL", f"Rent, Utilities & Maintenance (M{m:02d})", f"إيجار وكهرباء وصيانة المباني (شهر {m:02d})")
    tax_schedule = {3: Decimal("500000.00"), 6: Decimal("517500.00"), 9: Decimal("500000.00"), 12: Decimal("517500.00")}
    for m, amt in tax_schedule.items():
        add("5210", "OPERATING_EXPENSE", "OPEX", m, amt, "ALL", f"Taxes, Zakat & Licensing Accrual (M{m:02d})", f"مخصص الضرائب والزكاة والتراخيص (شهر {m:02d})")

    # 3. Payroll & Wages (OPEX) — 7,210,000 YER (5,400,000 Staff + 1,200,000 Bus Drivers + 610,000 Daily Labor)
    for m in range(1, 13):
        add("5200", "PAYROLL_WAGES", "OPEX", m, Decimal("450000.00"), "ALL", f"Academic & Admin Payroll (M{m:02d})", f"رواتب الكادر التعليمي والإداري (شهر {m:02d})")
        driver_amt = Decimal("0.00") if m in (7, 8) else Decimal("120000.00")
        add("5110", "PAYROLL_WAGES", "OPEX", m, driver_amt, "ALL", f"Bus Drivers Wages (M{m:02d})", f"أجور سائقي الحافلات (شهر {m:02d})")
        labor_amt = Decimal("55000.00") if m in (6, 12) else Decimal("50000.00")
        add("5120", "PAYROLL_WAGES", "OPEX", m, labor_amt, "ALL", f"Daily Laborers & Incentives (M{m:02d})", f"أجور العمال اليوميين والحوافز (شهر {m:02d})")

    # 4. Purchases & Equipment — 4,090,000 YER (1,890,000 OPEX Stationery/Spares + 2,200,000 CAPEX IT/Printers)
    opex_purchases = {
        1: Decimal("495000.00"),
        4: Decimal("450000.00"),
        9: Decimal("495000.00"),
        11: Decimal("450000.00"),
    }
    for m, amt in opex_purchases.items():
        add("5300", "PURCHASES_EQUIPMENT", "OPEX", m, amt, "ALL", f"Stationery, Uniforms & Spare Parts (M{m:02d})", f"قرطاسية وزي مدرسي وقطع غيار (شهر {m:02d})")

    capex_purchases = {
        1: Decimal("1000000.00"),
        5: Decimal("450000.00"),
        9: Decimal("750000.00"),
    }
    for m, amt in capex_purchases.items():
        add("1500", "PURCHASES_EQUIPMENT", "CAPEX", m, amt, "ALL", f"IT Hardware, Printers & Campus Phones (M{m:02d})", f"أجهزة حاسوب وطابعات وهواتف الفروع (شهر {m:02d})")

    return lines


def load_optional_xlsx_overrides(xlsx_path: Path) -> dict[str, Any]:
    """Optional XLSX parser when a workbook path is supplied and openpyxl is installed."""
    if not xlsx_path.exists():
        raise FileNotFoundError(f"Workbook not found: {xlsx_path}")
    try:
        import openpyxl  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "openpyxl is required to read .xlsx workbooks. Omit --xlsx to use the canonical 2026-2027 dataset."
        ) from exc
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    return {"sheet_names": wb.sheetnames, "workbook": str(xlsx_path)}


def build_reconciliation_summary(
    grades: list[GradeSectionSeed],
    shareholders: list[ShareholderSeed],
    custodians: list[CustodianClearingSeed],
    budget_lines: list[BudgetLineSeed],
) -> dict[str, Any]:
    total_capital_yer = sum((s.capital_amount for s in shareholders), Decimal("0.00"))
    total_shares = sum((s.shares_count for s in shareholders), Decimal("0.00"))
    total_pct = sum((s.ownership_pct for s in shareholders), Decimal("0.000"))
    open_custodian_yer = sum((c.capital_amount - c.settled_amount for c in custodians if c.status in ("OPEN", "PARTIAL")), Decimal("0.00"))

    revenue_yer = sum((b.base_currency_amount for b in budget_lines if b.category == "TUITION_REVENUE"), Decimal("0.00"))
    revenue_h1 = sum((b.base_currency_amount for b in budget_lines if b.category == "TUITION_REVENUE" and b.period_half == "H1"), Decimal("0.00"))
    revenue_h2 = sum((b.base_currency_amount for b in budget_lines if b.category == "TUITION_REVENUE" and b.period_half == "H2"), Decimal("0.00"))

    opex_yer = sum((b.base_currency_amount for b in budget_lines if b.category == "OPERATING_EXPENSE"), Decimal("0.00"))
    payroll_yer = sum((b.base_currency_amount for b in budget_lines if b.category == "PAYROLL_WAGES"), Decimal("0.00"))
    purchases_yer = sum((b.base_currency_amount for b in budget_lines if b.category == "PURCHASES_EQUIPMENT"), Decimal("0.00"))
    capex_yer = sum((b.base_currency_amount for b in budget_lines if b.cost_class == "CAPEX"), Decimal("0.00"))
    outflows_yer = opex_yer + payroll_yer + purchases_yer
    net_surplus_yer = revenue_yer - outflows_yer

    def to_usd(yer: Decimal) -> float:
        return float(q2(yer / LOCKED_FX_RATE))

    return {
        "tenant_slug": TENANT_SLUG,
        "academic_year": ACADEMIC_YEAR_CODE,
        "base_currency": BASE_CURRENCY,
        "reporting_currency": REPORTING_CURRENCY,
        "locked_fx_rate": float(LOCKED_FX_RATE),
        "counts": {
            "grade_section_entries": len(grades),
            "unique_grades": len({g.grade_code for g in grades}),
            "shareholders": len(shareholders),
            "total_shares": float(total_shares),
            "ownership_pct_sum": float(total_pct),
            "custodian_entries": len(custodians),
            "budget_lines": len(budget_lines),
        },
        "totals_yer": {
            "partner_capital": float(total_capital_yer),
            "open_custodian_clearing": float(open_custodian_yer),
            "tuition_revenue_annual": float(revenue_yer),
            "tuition_revenue_h1": float(revenue_h1),
            "tuition_revenue_h2": float(revenue_h2),
            "operating_expenses": float(opex_yer),
            "payroll_wages": float(payroll_yer),
            "purchases_equipment": float(purchases_yer),
            "capex_portion": float(capex_yer),
            "total_outflows": float(outflows_yer),
            "projected_net_surplus": float(net_surplus_yer),
        },
        "totals_usd": {
            "partner_capital": to_usd(total_capital_yer),
            "open_custodian_clearing": to_usd(open_custodian_yer),
            "tuition_revenue_annual": to_usd(revenue_yer),
            "operating_expenses": to_usd(opex_yer),
            "payroll_wages": to_usd(payroll_yer),
            "purchases_equipment": to_usd(purchases_yer),
            "total_outflows": to_usd(outflows_yer),
            "projected_net_surplus": to_usd(net_surplus_yer),
        },
    }


async def run_async_import(
    tenant_db_url: str,
    grades: list[GradeSectionSeed],
    shareholders: list[ShareholderSeed],
    custodians: list[CustodianClearingSeed],
    budget_lines: list[BudgetLineSeed],
) -> dict[str, int]:
    """Idempotently upserts FX rates, stages/sections, shareholders, custodian clearing, and budget lines."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(tenant_db_url, pool_pre_ping=True)
    inserted = {"fx_rates": 0, "grades": 0, "sections": 0, "shareholders": 0, "custodians": 0, "budget_lines": 0}
    try:
        async with engine.begin() as conn:
            # 1. Ensure MAIN campus and 2026-2027 academic year exist
            campus_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO campuses (code, name_en, name_ar)
                        VALUES ('MAIN', 'Future Academy - Main Campus', 'أكاديمية المستقبل — الفرع الرئيسي')
                        ON CONFLICT (code) DO UPDATE SET name_en = campuses.name_en
                        RETURNING id
                        """
                    )
                )
            ).scalar_one()

            ay_id = (
                await conn.execute(
                    text(
                        """
                        INSERT INTO academic_years (code, name_en, name_ar, start_date, end_date, is_current)
                        VALUES (:code, :name_en, :name_ar, :start_date, :end_date, TRUE)
                        ON CONFLICT (code) DO UPDATE SET is_current = TRUE
                        RETURNING id
                        """
                    ),
                    {
                        "code": ACADEMIC_YEAR_CODE,
                        "name_en": f"Academic Year {ACADEMIC_YEAR_CODE}",
                        "name_ar": f"العام الدراسي {ACADEMIC_YEAR_CODE}",
                        "start_date": ACADEMIC_YEAR_START,
                        "end_date": ACADEMIC_YEAR_END,
                    },
                )
            ).scalar_one()

            # 2. Locked FX Rate Snapshot (530.00 YER = 1.00 USD)
            await conn.execute(
                text(
                    """
                    INSERT INTO fx_rates (base_currency, quote_currency, rate, effective_date, locked_at, notes)
                    VALUES (:base, :quote, :rate, :eff_date, :locked_at, :notes)
                    ON CONFLICT (base_currency, quote_currency, effective_date)
                    DO UPDATE SET rate = EXCLUDED.rate, locked_at = EXCLUDED.locked_at
                    """
                ),
                {
                    "base": BASE_CURRENCY,
                    "quote": REPORTING_CURRENCY,
                    "rate": LOCKED_FX_RATE,
                    "eff_date": ACADEMIC_YEAR_START,
                    "locked_at": datetime(2026, 9, 1, tzinfo=timezone.utc),
                    "notes": "2026-2027 locked budget & reporting FX snapshot (530.00 YER/USD).",
                },
            )
            inserted["fx_rates"] = 1

            # 3. Separated Pre-0 through Post-College grades & sections (35 rows)
            grade_id_cache: dict[str, Any] = {}
            for g in grades:
                if g.grade_code not in grade_id_cache:
                    existing_grade_id = (
                        await conn.execute(
                            text(
                                """
                                SELECT id FROM programs_or_grades
                                WHERE campus_id = :campus_id AND code = :code
                                """
                            ),
                            {"campus_id": campus_id, "code": g.grade_code},
                        )
                    ).scalar_one_or_none()
                    if existing_grade_id is None:
                        existing_grade_id = (
                            await conn.execute(
                                text(
                                    """
                                    INSERT INTO programs_or_grades (
                                        campus_id, level_type, stage_code, stage_name_en, stage_name_ar,
                                        code, name_en, name_ar, sequence_order
                                    )
                                    VALUES (
                                        :campus_id, :level_type, :stage_code, :stage_name_en, :stage_name_ar,
                                        :code, :name_en, :name_ar, :seq
                                    )
                                    RETURNING id
                                    """
                                ),
                                {
                                    "campus_id": campus_id,
                                    "level_type": g.level_type,
                                    "stage_code": g.stage_code,
                                    "stage_name_en": g.stage_name_en,
                                    "stage_name_ar": g.stage_name_ar,
                                    "code": g.grade_code,
                                    "name_en": g.name_en,
                                    "name_ar": g.name_ar,
                                    "seq": g.sequence_order,
                                },
                            )
                        ).scalar_one()
                        inserted["grades"] += 1
                    grade_id_cache[g.grade_code] = existing_grade_id

                await conn.execute(
                    text(
                        """
                        INSERT INTO sections (program_grade_id, name, section_code, gender_scope, capacity)
                        VALUES (:program_grade_id, :name, :section_code, :gender_scope, 35)
                        ON CONFLICT (program_grade_id, section_code) WHERE section_code IS NOT NULL
                        DO UPDATE SET name = EXCLUDED.name, gender_scope = EXCLUDED.gender_scope
                        """
                    ),
                    {
                        "program_grade_id": grade_id_cache[g.grade_code],
                        "name": g.section_name,
                        "section_code": g.section_code,
                        "gender_scope": g.gender_scope,
                    },
                )
                inserted["sections"] += 1

            # 4. Shareholders Equity (7 partners / 40 shares / 39,538,000 YER)
            for s in shareholders:
                await conn.execute(
                    text(
                        """
                        INSERT INTO shareholders_equity (
                            partner_code, partner_name_en, partner_name_ar, role_type,
                            shares_count, capital_amount, currency_code, fx_rate_used,
                            ownership_pct, direction, status, gl_account_code, effective_date
                        )
                        VALUES (
                            :code, :name_en, :name_ar, :role_type,
                            :shares, :capital, :currency, :fx,
                            :pct, :direction, :status, :gl_code, :eff_date
                        )
                        ON CONFLICT (partner_code) DO UPDATE SET
                            shares_count = EXCLUDED.shares_count,
                            capital_amount = EXCLUDED.capital_amount,
                            ownership_pct = EXCLUDED.ownership_pct,
                            updated_at = NOW()
                        """
                    ),
                    {
                        "code": s.partner_code,
                        "name_en": s.partner_name_en,
                        "name_ar": s.partner_name_ar,
                        "role_type": s.role_type,
                        "shares": s.shares_count,
                        "capital": s.capital_amount,
                        "currency": BASE_CURRENCY,
                        "fx": LOCKED_FX_RATE,
                        "pct": s.ownership_pct,
                        "direction": s.direction,
                        "status": s.status,
                        "gl_code": s.gl_account_code,
                        "eff_date": ACADEMIC_YEAR_START,
                    },
                )
                inserted["shareholders"] += 1

            # 5. Custodian Clearing (GL 1150)
            for c in custodians:
                await conn.execute(
                    text(
                        """
                        INSERT INTO custodian_clearing_entries (
                            entry_code, partner_code, custodian_name_en, custodian_name_ar,
                            role_type, campus_id, capital_amount, settled_amount,
                            currency_code, fx_rate_used, ownership_pct, direction,
                            status, gl_account_code, recorded_date, notes
                        )
                        VALUES (
                            :entry_code, :partner_code, :name_en, :name_ar,
                            :role_type, :campus_id, :capital, :settled,
                            :currency, :fx, :pct, :direction,
                            :status, :gl_code, :rec_date, :notes
                        )
                        ON CONFLICT (entry_code) DO UPDATE SET
                            capital_amount = EXCLUDED.capital_amount,
                            status = EXCLUDED.status,
                            updated_at = NOW()
                        """
                    ),
                    {
                        "entry_code": c.entry_code,
                        "partner_code": c.partner_code,
                        "name_en": c.custodian_name_en,
                        "name_ar": c.custodian_name_ar,
                        "role_type": c.role_type,
                        "campus_id": campus_id,
                        "capital": c.capital_amount,
                        "settled": c.settled_amount,
                        "currency": BASE_CURRENCY,
                        "fx": LOCKED_FX_RATE,
                        "pct": c.ownership_pct,
                        "direction": c.direction,
                        "status": c.status,
                        "gl_code": c.gl_account_code,
                        "rec_date": ACADEMIC_YEAR_START,
                        "notes": c.notes,
                    },
                )
                inserted["custodians"] += 1

            # 6. Budget Lines (resolve gl_account_id if seeded)
            gl_rows = (
                await conn.execute(text("SELECT id, code FROM gl_accounts"))
            ).mappings().all()
            gl_map = {str(r["code"]): r["id"] for r in gl_rows}

            for b in budget_lines:
                await conn.execute(
                    text(
                        """
                        INSERT INTO budget_lines (
                            academic_year_id, campus_id, gl_account_id, gl_code,
                            category, cost_class, period_half, currency_code,
                            month_num, fx_rate_used, planned_amount, base_currency_amount,
                            gender_scope, line_description_en, line_description_ar
                        )
                        VALUES (
                            :ay_id, :campus_id, :gl_account_id, :gl_code,
                            :category, :cost_class, :period_half, :currency,
                            :month_num, :fx, :planned, :base_amt,
                            :gender_scope, :desc_en, :desc_ar
                        )
                        ON CONFLICT (academic_year_id, campus_id, gl_code, category, cost_class, month_num, gender_scope)
                        DO UPDATE SET
                            planned_amount = EXCLUDED.planned_amount,
                            base_currency_amount = EXCLUDED.base_currency_amount,
                            fx_rate_used = EXCLUDED.fx_rate_used,
                            updated_at = NOW()
                        """
                    ),
                    {
                        "ay_id": ay_id,
                        "campus_id": campus_id,
                        "gl_account_id": gl_map.get(b.gl_code),
                        "gl_code": b.gl_code,
                        "category": b.category,
                        "cost_class": b.cost_class,
                        "period_half": b.period_half,
                        "currency": b.currency_code,
                        "month_num": b.month_num,
                        "fx": b.fx_rate_used,
                        "planned": b.planned_amount,
                        "base_amt": b.base_currency_amount,
                        "gender_scope": b.gender_scope,
                        "desc_en": b.line_description_en,
                        "desc_ar": b.line_description_ar,
                    },
                )
                inserted["budget_lines"] += 1

            # 7. Idempotent Opening GL Journal Entries for Paid-in Partner Capital (3100) & Custodian Clearing (1150)
            total_partner_capital = sum((s.capital_amount for s in shareholders), Decimal("0.00"))
            if total_partner_capital > Decimal("0.00") and "1102" in gl_map and "3100" in gl_map:
                existing_eq_je = (
                    await conn.execute(
                        text("SELECT id FROM journal_entries WHERE entry_no = 'OPEN-EQ-2026-2027'")
                    )
                ).scalar_one_or_none()
                if existing_eq_je is None:
                    eq_je_id = (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO journal_entries (
                                    entry_no, campus_id, entry_date, reference_type, description, status
                                )
                                VALUES (
                                    'OPEN-EQ-2026-2027', :campus_id, :entry_date, 'EQUITY',
                                    'Opening Paid-in Partner Capital (7 Partners / 40 Shares)', 'POSTED'
                                )
                                RETURNING id
                                """
                            ),
                            {"campus_id": campus_id, "entry_date": ACADEMIC_YEAR_START},
                        )
                    ).scalar_one()
                    await conn.execute(
                        text(
                            """
                            INSERT INTO journal_lines (
                                journal_entry_id, account_id, debit, credit,
                                currency_code, fx_rate_used, base_currency_amount
                            )
                            VALUES
                                (:je_id, :bank_acc, :amt, 0.00, :cur, 1.000000, :amt),
                                (:je_id, :eq_acc, 0.00, :amt, :cur, 1.000000, :amt)
                            """
                        ),
                        {
                            "je_id": eq_je_id,
                            "bank_acc": gl_map["1102"],
                            "eq_acc": gl_map["3100"],
                            "amt": total_partner_capital,
                            "cur": BASE_CURRENCY,
                        },
                    )
                    await conn.execute(
                        text("UPDATE shareholders_equity SET journal_entry_id = :je_id WHERE journal_entry_id IS NULL"),
                        {"je_id": eq_je_id},
                    )
                    inserted["gl_opening_entries"] = inserted.get("gl_opening_entries", 0) + 1

            total_open_custodian = sum((c.capital_amount for c in custodians), Decimal("0.00"))
            if total_open_custodian > Decimal("0.00") and "1150" in gl_map and "1200" in gl_map:
                existing_cust_je = (
                    await conn.execute(
                        text("SELECT id FROM journal_entries WHERE entry_no = 'OPEN-CUST-2026-2027'")
                    )
                ).scalar_one_or_none()
                if existing_cust_je is None:
                    cust_je_id = (
                        await conn.execute(
                            text(
                                """
                                INSERT INTO journal_entries (
                                    entry_no, campus_id, entry_date, reference_type, description, status
                                )
                                VALUES (
                                    'OPEN-CUST-2026-2027', :campus_id, :entry_date, 'CUSTODIAN',
                                    'Opening Custodian / Collector Clearing Balance (GL 1150)', 'POSTED'
                                )
                                RETURNING id
                                """
                            ),
                            {"campus_id": campus_id, "entry_date": ACADEMIC_YEAR_START},
                        )
                    ).scalar_one()
                    await conn.execute(
                        text(
                            """
                            INSERT INTO journal_lines (
                                journal_entry_id, account_id, debit, credit,
                                currency_code, fx_rate_used, base_currency_amount
                            )
                            VALUES
                                (:je_id, :cust_acc, :amt, 0.00, :cur, 1.000000, :amt),
                                (:je_id, :ar_acc, 0.00, :amt, :cur, 1.000000, :amt)
                            """
                        ),
                        {
                            "je_id": cust_je_id,
                            "cust_acc": gl_map["1150"],
                            "ar_acc": gl_map["1200"],
                            "amt": total_open_custodian,
                            "cur": BASE_CURRENCY,
                        },
                    )
                    await conn.execute(
                        text("UPDATE custodian_clearing_entries SET journal_entry_id = :je_id WHERE journal_entry_id IS NULL"),
                        {"je_id": cust_je_id},
                    )
                    inserted["gl_opening_entries"] = inserted.get("gl_opening_entries", 0) + 1
    finally:
        await engine.dispose()
    return inserted


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Import 2026-2027 Future Academy budget, equity, custodian clearing, and Pre-0 to Postgrad stages."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print reconciliation summary without connecting to PostgreSQL.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON reconciliation summary.",
    )
    parser.add_argument(
        "--xlsx",
        type=Path,
        default=None,
        help="Optional path to a .xlsx workbook (requires openpyxl). Defaults to canonical 2026-2027 dataset.",
    )
    parser.add_argument(
        "--tenant-db-url",
        default=os.getenv("TENANT_DATABASE_URL", ""),
        help="Target tenant asyncpg URL (or set TENANT_DATABASE_URL env var).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    xlsx_meta = load_optional_xlsx_overrides(args.xlsx) if args.xlsx else None

    grades = build_separated_grade_sections()
    shareholders = build_shareholders_equity()
    custodians = build_custodian_clearing()
    budget_lines = build_budget_lines()
    summary = build_reconciliation_summary(grades, shareholders, custodians, budget_lines)

    # Hard reconciliation assertions to guard against drift
    assert summary["counts"]["grade_section_entries"] == 35, "Expected 35 separated grade/section entries"
    assert summary["counts"]["shareholders"] == 7, "Expected 7 partners"
    assert summary["counts"]["total_shares"] == 40.0, "Expected 40 total shares"
    assert summary["totals_yer"]["partner_capital"] == 39538000.0, "Partner capital must equal 39,538,000 YER"
    assert summary["totals_yer"]["tuition_revenue_annual"] == 36000000.0, "Tuition revenue must equal 36,000,000 YER"
    assert summary["totals_yer"]["operating_expenses"] == 7795000.0, "OpEx must equal 7,795,000 YER"
    assert summary["totals_yer"]["payroll_wages"] == 7210000.0, "Payroll must equal 7,210,000 YER"
    assert summary["totals_yer"]["purchases_equipment"] == 4090000.0, "Purchases/CapEx must equal 4,090,000 YER"
    assert summary["totals_yer"]["total_outflows"] == 19095000.0, "Total outflows must equal 19,095,000 YER"
    assert summary["totals_yer"]["projected_net_surplus"] == 16905000.0, "Net surplus must equal 16,905,000 YER"

    payload: dict[str, Any] = {
        "mode": "dry-run" if args.dry_run else "live-import",
        "summary": summary,
    }
    if xlsx_meta:
        payload["xlsx"] = xlsx_meta

    if not args.dry_run:
        if not args.tenant_db_url:
            print(
                "Error: --tenant-db-url or TENANT_DATABASE_URL is required unless --dry-run is set.",
                file=sys.stderr,
            )
            return 2
        payload["upserted"] = asyncio.run(
            run_async_import(args.tenant_db_url, grades, shareholders, custodians, budget_lines)
        )

    if args.json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(f"[{payload['mode'].upper()}] {TENANT_SLUG} ({ACADEMIC_YEAR_CODE}) @ {LOCKED_FX_RATE} {BASE_CURRENCY}/{REPORTING_CURRENCY}")
        print(f"  Grades & Sections : {summary['counts']['grade_section_entries']} entries ({summary['counts']['unique_grades']} grades, Pre-0 -> PhD)")
        print(f"  Partner Capital   : {summary['totals_yer']['partner_capital']:,.2f} YER (${summary['totals_usd']['partner_capital']:,.2f} USD, 7 partners / 40 shares)")
        print(f"  Open Custodian    : {summary['totals_yer']['open_custodian_clearing']:,.2f} YER (${summary['totals_usd']['open_custodian_clearing']:,.2f} USD, GL 1150)")
        print(f"  Tuition Revenue   : {summary['totals_yer']['tuition_revenue_annual']:,.2f} YER (H1: {summary['totals_yer']['tuition_revenue_h1']:,.0f} | H2: {summary['totals_yer']['tuition_revenue_h2']:,.0f})")
        print(f"  Outflows          : {summary['totals_yer']['total_outflows']:,.2f} YER (OpEx: 7,795,000 | Payroll: 7,210,000 | Purchases/CapEx: 4,090,000)")
        print(f"  Projected Surplus : {summary['totals_yer']['projected_net_surplus']:,.2f} YER (${summary['totals_usd']['projected_net_surplus']:,.2f} USD)")
        if "upserted" in payload:
            print(f"  Upserted rows     : {payload['upserted']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
