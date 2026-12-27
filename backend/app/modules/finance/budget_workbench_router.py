"""Platform Refinement Phase P2: 6-Sheet Yemeni Annual Budget & Capital-Recovery Workbench.

Provides:
  - Full 12-Month (Jan-Dec) + H1/H2 + YER/USD FX Engine CRUD for `budget_lines`
    (backward-compatible with legacy `BudgetLineCreatePayload`, `compute_budget_vs_actual`,
    `enforce_budget_encumbrance`, and `/api/v1/tenant/setup-readiness`).
  - Live GL Actuals & Variance calculation from posted `journal_lines` + `/gl-drilldown`.
  - Consolidated 6-Sheet Master Budget Summary (`GET /budgets/consolidated-summary`)
    aggregating Outflows (Operating + Payroll + Procurement/CapEx) vs Inflows (Revenue)
    into Monthly, H1, H2, and Annual Net Surplus / Profit (YER & USD).
  - Founding CapEx & Capital Recovery Schedule CRUD (`/capex-recovery`) for PRIVATE
    shareholders / capital projects.
  - 1-Click Idempotent Institution-Aware Starter Generator (`POST /budgets/initialize-from-institution`)
    with strict zero K-12 terminology leakage on Universities, Training Institutes, and Kindergartens.
  - Styled 6-Sheet `.xlsx` Workbook Template & Export (`GET /budgets/template-xlsx`,
    `GET /budgets/export-xlsx`), UTF-8 BOM `.csv` Export (`GET /budgets/export-csv`),
    Multi-Sheet `.xlsx` & Flat `.csv` Import (`POST /budgets/import-xlsx`, dry-run or upsert),
    and Bilingual WeasyPrint Executive PDF Variance Report (`GET /budgets/report-pdf`).
"""
from __future__ import annotations

import csv
import html
import io
import json
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import (
    get_sector_institution_policy,
    normalize_institution_type,
    normalize_sector_type,
)
from app.core.security import AuthenticatedUser, get_current_user, has_permission, resolve_campus_scope
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.pdf_engine import _pdf_institution_labels, render_branded_pdf
from app.modules.finance.gl_service import (
    LEDGER_STATUS_SQL,
    quantize_money,
    resolve_locked_fx_rate,
)

budget_workbench_router = APIRouter(
    prefix="/api/v1/finance",
    tags=["Finance Annual Budget & CapEx Recovery Workbench"],
)

BudgetCategoryLiteral = Literal[
    "REVENUE_TUITION",
    "PROCUREMENT_CAPEX",
    "PAYROLL_WAGES",
    "OPERATING_EXPENSES",
]
RateModeLiteral = Literal["DIRECT_AMOUNT", "PER_STUDENT_MONTHLY"]
GenderSegmentLiteral = Literal["ALL", "MALE", "FEMALE"]

BUDGET_CATEGORIES: tuple[str, ...] = (
    "OPERATING_EXPENSES",
    "PAYROLL_WAGES",
    "PROCUREMENT_CAPEX",
    "REVENUE_TUITION",
)

MONTH_LABELS_AR: tuple[str, ...] = (
    "يناير",
    "فبراير",
    "مارس",
    "أبريل",
    "مايو",
    "يونيو",
    "يوليو",
    "أغسطس",
    "سبتمبر",
    "أكتوبر",
    "نوفمبر",
    "ديسمبر",
)
MONTH_LABELS_EN: tuple[str, ...] = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)

CATEGORY_META: dict[str, dict[str, str]] = {
    "OPERATING_EXPENSES": {
        "ar": "موازنة المصروفات التشغيلية",
        "en": "Operating Expenses Budget",
        "sheet": "موازنة المصروفات",
        "default_gl": "5300",
        "cost_class": "OPEX",
    },
    "PAYROLL_WAGES": {
        "ar": "موازنة المرتبات والأجور",
        "en": "Payroll & Wages Budget",
        "sheet": "موازنة المرتبات والأجور",
        "default_gl": "5100",
        "cost_class": "OPEX",
    },
    "PROCUREMENT_CAPEX": {
        "ar": "موازنة المشتريات والأصول",
        "en": "Procurement & CapEx Budget",
        "sheet": "موازنة المشتريات",
        "default_gl": "1500",
        "cost_class": "CAPEX",
    },
    "REVENUE_TUITION": {
        "ar": "موازنة الإيرادات والرسوم",
        "en": "Revenue & Tuition Forecast",
        "sheet": "موازنة الإيرادات",
        "default_gl": "4100",
        "cost_class": "REVENUE",
    },
}


# ------------------------------------------------------------------
# Permission Helper (Accepts explicit budget perms OR legacy GL perms)
# ------------------------------------------------------------------
def _require_any_permission(*perm_codes: str):
    async def _dep(
        current_user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if any(has_permission(current_user.permissions, p) for p in perm_codes):
            return current_user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing required permission (one of: {', '.join(perm_codes)})",
        )

    return _dep


# ------------------------------------------------------------------
# Deterministic Calculation & Institution Labeling Helpers
# ------------------------------------------------------------------
def _to_decimal(value: Any, default: Decimal = Decimal("0.00")) -> Decimal:
    if value is None or value == "":
        return default
    if isinstance(value, Decimal):
        return value
    try:
        cleaned = str(value).strip().replace(",", "")
        if not cleaned:
            return default
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return default


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _normalize_monthly_dict(raw: Any) -> dict[str, Decimal]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = {}
    if not isinstance(raw, dict):
        raw = {}
    out: dict[str, Decimal] = {}
    for m in range(1, 13):
        key = str(m)
        val = raw.get(key, raw.get(m, raw.get(MONTH_LABELS_AR[m - 1], raw.get(MONTH_LABELS_EN[m - 1], 0))))
        dec = _q2(max(Decimal("0.00"), _to_decimal(val, Decimal("0.00"))))
        out[key] = dec
    return out


def compute_budget_line_math(
    *,
    monthly_raw: Any,
    budget_category: str,
    rate_mode: str,
    planned_headcount: int | None,
    currency_code: str,
    fx_rate_to_usd: Decimal,
) -> dict[str, Any]:
    """Deterministically computes 12-month effective amounts, H1, H2, Annual, and USD totals."""
    input_monthly = _normalize_monthly_dict(monthly_raw)
    hc = max(0, int(planned_headcount or 0))
    use_per_student = (
        budget_category == "REVENUE_TUITION"
        and rate_mode == "PER_STUDENT_MONTHLY"
        and hc > 0
    )

    effective_monthly: dict[str, Decimal] = {}
    for m in range(1, 13):
        k = str(m)
        base_v = input_monthly[k]
        effective_monthly[k] = _q2(base_v * Decimal(hc)) if use_per_student else base_v

    h1_total = _q2(sum((effective_monthly[str(m)] for m in range(1, 7)), Decimal("0.00")))
    h2_total = _q2(sum((effective_monthly[str(m)] for m in range(7, 13)), Decimal("0.00")))
    annual_total = _q2(h1_total + h2_total)

    fx = _q4(fx_rate_to_usd if fx_rate_to_usd > Decimal("0") else Decimal("530.0000"))
    cur = (currency_code or "YER").strip().upper()
    if cur == "USD":
        annual_total_usd = annual_total
    else:
        annual_total_usd = _q2(annual_total / fx)

    return {
        "input_monthly_float": {k: float(v) for k, v in input_monthly.items()},
        "effective_monthly_dec": effective_monthly,
        "effective_monthly_float": {k: float(v) for k, v in effective_monthly.items()},
        "h1_total": h1_total,
        "h2_total": h2_total,
        "annual_total": annual_total,
        "fx_rate_to_usd": fx,
        "annual_total_usd": annual_total_usd,
    }


def _institution_workbook_labels(institution_type: str | None) -> dict[str, str]:
    """Institution-authentic workbook labels — strictly zero K-12 leakage into Universities."""
    try:
        inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    except Exception:
        inst = "K12_SCHOOL"
    if inst == "COLLEGE_UNIVERSITY":
        return {
            "entity_ar": "الجامعة",
            "entity_en": "University",
            "program_col_ar": "التخصص / البرنامج الجامعي",
            "program_col_en": "Specialization / Program",
            "headcount_col_ar": "عدد الطلاب الجامعيين",
            "headcount_col_en": "Planned Students",
            "workbook_title_ar": "الموازنة التقديرية السنوية للجامعة",
            "workbook_title_en": "Annual University Master Budget",
        }
    if inst == "TRAINING_INSTITUTE":
        return {
            "entity_ar": "المعهد التدريبي",
            "entity_en": "Training Institute",
            "program_col_ar": "البرنامج / الدورة التدريبية",
            "program_col_en": "Training Program / Course",
            "headcount_col_ar": "عدد المتدربين",
            "headcount_col_en": "Planned Trainees",
            "workbook_title_ar": "الموازنة التقديرية السنوية للمعهد التدريبي",
            "workbook_title_en": "Annual Training Institute Master Budget",
        }
    if inst == "KINDERGARTEN_NURSERY":
        return {
            "entity_ar": "الروضة / الحضانة",
            "entity_en": "Kindergarten / Nursery",
            "program_col_ar": "الفئة العمرية / القاعة",
            "program_col_en": "Age Group / Care Room",
            "headcount_col_ar": "عدد الأطفال",
            "headcount_col_en": "Planned Children",
            "workbook_title_ar": "الموازنة التقديرية السنوية للروضة",
            "workbook_title_en": "Annual Kindergarten Master Budget",
        }
    if inst == "MULTI_CAMPUS_GROUP":
        return {
            "entity_ar": "المجموعة التعليمية",
            "entity_en": "Educational Group",
            "program_col_ar": "الصف / البرنامج",
            "program_col_en": "Grade / Program",
            "headcount_col_ar": "عدد الطلاب",
            "headcount_col_en": "Planned Students",
            "workbook_title_ar": "الموازنة التقديرية السنوية للمجموعة التعليمية",
            "workbook_title_en": "Annual Educational Group Master Budget",
        }
    return {
        "entity_ar": "المدرسة",
        "entity_en": "School",
        "program_col_ar": "الصف الدراسي",
        "program_col_en": "Grade Level",
        "headcount_col_ar": "عدد الطلاب",
        "headcount_col_en": "Planned Students",
        "workbook_title_ar": "الموازنة التقديرية السنوية للمدرسة",
        "workbook_title_en": "Annual School Master Budget",
    }


async def _resolve_default_context(
    db: AsyncSession,
    *,
    campus_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    fiscal_year_label: str | None = None,
) -> dict[str, Any]:
    ay_row = None
    if academic_year_id is not None:
        ay_row = (
            await db.execute(
                text(
                    "SELECT id::text AS id, code, name_en, name_ar, start_date, end_date "
                    "FROM academic_years WHERE id = CAST(:ay_id AS uuid) LIMIT 1"
                ),
                {"ay_id": str(academic_year_id)},
            )
        ).mappings().first()
    elif fiscal_year_label:
        ay_row = (
            await db.execute(
                text(
                    "SELECT id::text AS id, code, name_en, name_ar, start_date, end_date "
                    "FROM academic_years WHERE code = :code LIMIT 1"
                ),
                {"code": fiscal_year_label.strip()},
            )
        ).mappings().first()
    if ay_row is None:
        ay_row = (
            await db.execute(
                text(
                    "SELECT id::text AS id, code, name_en, name_ar, start_date, end_date "
                    "FROM academic_years ORDER BY is_current DESC, start_date DESC LIMIT 1"
                )
            )
        ).mappings().first()

    cid = str(campus_id) if campus_id else None
    if not cid:
        cid = (
            await db.execute(text("SELECT id::text FROM campuses ORDER BY created_at ASC LIMIT 1"))
        ).scalar_one_or_none()

    fy_label = (fiscal_year_label or (ay_row["code"] if ay_row else None) or "2026-2027").strip()
    start_dt: date = ay_row["start_date"] if ay_row and ay_row["start_date"] else date(2026, 1, 1)
    end_dt: date = ay_row["end_date"] if ay_row and ay_row["end_date"] else date(2027, 12, 31)
    # Widen start/end to cover the full calendar span of fiscal_year_label if it looks like YYYY-YYYY or YYYY
    parts = [p for p in fy_label.replace("/", "-").split("-") if p.isdigit() and len(p) == 4]
    if len(parts) == 2:
        try:
            y1, y2 = int(parts[0]), int(parts[1])
            start_dt = min(start_dt, date(y1, 1, 1))
            end_dt = max(end_dt, date(y2, 12, 31))
        except ValueError:
            pass
    elif len(parts) == 1:
        try:
            y1 = int(parts[0])
            start_dt = date(y1, 1, 1)
            end_dt = date(y1, 12, 31)
        except ValueError:
            pass

    return {
        "academic_year_id": ay_row["id"] if ay_row else None,
        "fiscal_year_label": fy_label,
        "campus_id": cid,
        "start_date": start_dt,
        "end_date": end_dt,
    }


async def _resolve_gl_account(
    db: AsyncSession,
    *,
    gl_account_id: UUID | None = None,
    gl_code: str | None = None,
    budget_category: str = "OPERATING_EXPENSES",
) -> tuple[str | None, str]:
    if gl_account_id is not None:
        row = (
            await db.execute(
                text("SELECT id::text AS id, code FROM gl_accounts WHERE id = CAST(:id AS uuid) LIMIT 1"),
                {"id": str(gl_account_id)},
            )
        ).mappings().first()
        if row:
            return row["id"], row["code"]
    target_code = (gl_code or CATEGORY_META.get(budget_category, {}).get("default_gl") or "5300").strip()
    row = (
        await db.execute(
            text("SELECT id::text AS id, code FROM gl_accounts WHERE code = :c LIMIT 1"),
            {"c": target_code},
        )
    ).mappings().first()
    if row:
        return row["id"], row["code"]
    # Fallback by account_type prefix
    prefix = target_code[0] if target_code else "5"
    row = (
        await db.execute(
            text("SELECT id::text AS id, code FROM gl_accounts WHERE code LIKE :pfx AND allow_posting = TRUE ORDER BY code ASC LIMIT 1"),
            {"pfx": f"{prefix}%"},
        )
    ).mappings().first()
    if row:
        return row["id"], row["code"]
    row = (await db.execute(text("SELECT id::text AS id, code FROM gl_accounts ORDER BY code ASC LIMIT 1"))).mappings().first()
    if row:
        return row["id"], row["code"]
    return None, target_code


async def _fetch_live_gl_monthly_actuals(
    db: AsyncSession,
    *,
    start_date: date,
    end_date: date,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
) -> dict[str, dict[str, Decimal]]:
    """Aggregates posted journal_lines by gl_code and month (1..12) within the fiscal span."""
    conds = [
        f"je.status IN {LEDGER_STATUS_SQL}",
        "COALESCE(je.reference_type, '') <> 'CLOSING'",
        "je.entry_date >= :start_dt",
        "je.entry_date <= :end_dt",
    ]
    params: dict[str, Any] = {"start_dt": start_date, "end_dt": end_date}
    if campus_id is not None:
        conds.append("je.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)
    elif allowed_campus_ids is not None:
        conds.append("je.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = allowed_campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    ga.code AS gl_code,
                    ga.account_type,
                    EXTRACT(MONTH FROM je.entry_date)::int AS month_num,
                    COALESCE(SUM(CASE WHEN jl.debit > 0 THEN COALESCE(NULLIF(jl.base_currency_amount, 0), jl.debit) ELSE 0.00 END), 0.00) AS total_debit,
                    COALESCE(SUM(CASE WHEN jl.credit > 0 THEN COALESCE(NULLIF(jl.base_currency_amount, 0), jl.credit) ELSE 0.00 END), 0.00) AS total_credit
                FROM journal_lines jl
                INNER JOIN journal_entries je ON je.id = jl.journal_entry_id
                INNER JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE {' AND '.join(conds)}
                GROUP BY ga.code, ga.account_type, month_num
                """
            ),
            params,
        )
    ).mappings().all()

    by_gl: dict[str, dict[str, Decimal]] = {}
    for r in rows:
        code = str(r["gl_code"])
        m_key = str(max(1, min(12, int(r["month_num"] or 1))))
        debit = quantize_money(r["total_debit"])
        credit = quantize_money(r["total_credit"])
        is_rev = str(r["account_type"]).upper() == "REVENUE" or code.startswith("4")
        net = _q2((credit - debit) if is_rev else (debit - credit))
        bucket = by_gl.setdefault(code, {str(m): Decimal("0.00") for m in range(1, 13)})
        bucket[m_key] = _q2(bucket[m_key] + net)
    return by_gl


async def _safe_resolve_budget_fx(
    db: AsyncSession,
    *,
    base_currency: str,
    fx_rate_override: Decimal | None = None,
) -> Decimal:
    """Resolves FX rate to USD safely for budgeting (defaults to 530.0000 YER/USD when fx_rates is empty)."""
    if fx_rate_override is not None and fx_rate_override > Decimal("0"):
        return _q4(fx_rate_override)
    if (base_currency or "").upper() == "USD":
        return Decimal("1.0000")
    try:
        resolved = await resolve_locked_fx_rate(db, base_currency=base_currency)
        if resolved and resolved > Decimal("1"):
            return _q4(resolved)
    except Exception:
        pass
    return Decimal("530.0000")


async def _load_enriched_budget_lines(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    fiscal_year_label: str | None = None,
    budget_category: str | None = None,
    campus_id: UUID | None = None,
    allowed_campus_ids: list[UUID] | None = None,
    search: str | None = None,
    fx_rate_override: Decimal | None = None,
) -> dict[str, Any]:
    ctx = await _resolve_default_context(db, campus_id=campus_id, fiscal_year_label=fiscal_year_label)
    base_currency = (tenant.currency_code or "YER").upper()
    eff_fx = await _safe_resolve_budget_fx(db, base_currency=base_currency, fx_rate_override=fx_rate_override)

    conds = ["1 = 1"]
    params: dict[str, Any] = {}
    if fiscal_year_label and fiscal_year_label.strip():
        conds.append("bl.fiscal_year_label = :fy")
        params["fy"] = fiscal_year_label.strip()
    if budget_category and budget_category.strip():
        conds.append("bl.budget_category = :cat")
        params["cat"] = budget_category.strip().upper()
    if campus_id is not None:
        conds.append("bl.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)
    elif allowed_campus_ids is not None:
        conds.append("bl.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = allowed_campus_ids
    if search and search.strip():
        conds.append(
            "(COALESCE(bl.line_name_ar, '') ILIKE :q "
            "OR COALESCE(bl.line_name_en, '') ILIKE :q "
            "OR COALESCE(bl.line_description_ar, '') ILIKE :q "
            "OR COALESCE(bl.line_description_en, '') ILIKE :q "
            "OR bl.gl_code ILIKE :q)"
        )
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    bl.id::text AS id,
                    bl.academic_year_id::text AS academic_year_id,
                    bl.campus_id::text AS campus_id,
                    bl.gl_account_id::text AS gl_account_id,
                    bl.gl_code,
                    bl.category,
                    bl.budget_category,
                    bl.cost_class,
                    bl.period_half,
                    bl.month_num,
                    bl.fiscal_year_label,
                    COALESCE(NULLIF(bl.line_name_ar, ''), bl.line_description_ar, bl.category) AS line_name_ar,
                    COALESCE(NULLIF(bl.line_name_en, ''), bl.line_description_en, bl.category) AS line_name_en,
                    bl.line_description_ar,
                    bl.line_description_en,
                    bl.program_grade_id::text AS program_grade_id,
                    pg.code AS program_grade_code,
                    pg.name_ar AS program_grade_name_ar,
                    pg.name_en AS program_grade_name_en,
                    bl.gender_segment,
                    bl.planned_headcount,
                    bl.monthly_amounts_json,
                    bl.rate_mode,
                    bl.h1_total,
                    bl.h2_total,
                    bl.annual_total,
                    bl.planned_amount,
                    bl.base_currency_amount,
                    bl.encumbered_amount,
                    bl.currency_code,
                    bl.fx_rate_to_usd,
                    bl.annual_total_usd,
                    bl.notes,
                    ga.name_ar AS gl_account_name_ar,
                    ga.name_en AS gl_account_name_en,
                    c.code AS campus_code,
                    c.name_ar AS campus_name_ar,
                    c.name_en AS campus_name_en,
                    bl.created_at,
                    bl.updated_at
                FROM budget_lines bl
                LEFT JOIN gl_accounts ga ON ga.id = bl.gl_account_id OR (bl.gl_account_id IS NULL AND ga.code = bl.gl_code)
                LEFT JOIN programs_or_grades pg ON pg.id = bl.program_grade_id
                LEFT JOIN campuses c ON c.id = bl.campus_id
                WHERE {' AND '.join(conds)}
                ORDER BY
                    CASE bl.budget_category
                        WHEN 'REVENUE_TUITION' THEN 1
                        WHEN 'PAYROLL_WAGES' THEN 2
                        WHEN 'PROCUREMENT_CAPEX' THEN 3
                        ELSE 4
                    END,
                    bl.gl_code ASC,
                    bl.created_at ASC
                """
            ),
            params,
        )
    ).mappings().all()

    gl_actuals = await _fetch_live_gl_monthly_actuals(
        db,
        start_date=ctx["start_date"],
        end_date=ctx["end_date"],
        campus_id=campus_id,
        allowed_campus_ids=allowed_campus_ids,
    )

    # First pass: compute deterministic effective monthly & group siblings by gl_code
    prepared: list[dict[str, Any]] = []
    siblings_by_gl: dict[str, list[int]] = {}
    for idx, r in enumerate(rows):
        row_fx = eff_fx if fx_rate_override is not None else _to_decimal(r["fx_rate_to_usd"], eff_fx)
        calc = compute_budget_line_math(
            monthly_raw=r["monthly_amounts_json"],
            budget_category=str(r["budget_category"]),
            rate_mode=str(r["rate_mode"] or "DIRECT_AMOUNT"),
            planned_headcount=r["planned_headcount"],
            currency_code=str(r["currency_code"] or base_currency),
            fx_rate_to_usd=row_fx,
        )
        # Fallback if legacy row had zero monthly_amounts_json but non-zero planned_amount
        if calc["annual_total"] == Decimal("0.00") and _to_decimal(r["planned_amount"]) > Decimal("0.00"):
            m_idx = str(max(1, min(12, int(r["month_num"] or 1))))
            fallback_m = {str(m): Decimal("0.00") for m in range(1, 13)}
            fallback_m[m_idx] = _q2(_to_decimal(r["planned_amount"]))
            calc = compute_budget_line_math(
                monthly_raw=fallback_m,
                budget_category=str(r["budget_category"]),
                rate_mode="DIRECT_AMOUNT",
                planned_headcount=r["planned_headcount"],
                currency_code=str(r["currency_code"] or base_currency),
                fx_rate_to_usd=row_fx,
            )

        prepared.append({"raw": r, "calc": calc, "row_fx": row_fx})
        siblings_by_gl.setdefault(str(r["gl_code"]), []).append(idx)

    # Second pass: allocate live GL monthly actuals across sibling rows without double-counting
    allocated_actuals: list[dict[str, Decimal]] = [
        {str(m): Decimal("0.00") for m in range(1, 13)} for _ in prepared
    ]
    for gl_code, idxs in siblings_by_gl.items():
        gl_monthly = gl_actuals.get(gl_code)
        if not gl_monthly:
            continue
        total_ann_plan = sum((prepared[i]["calc"]["annual_total"] for i in idxs), Decimal("0.00"))
        for m in range(1, 13):
            mk = str(m)
            m_act = gl_monthly.get(mk, Decimal("0.00"))
            if m_act == Decimal("0.00"):
                continue
            if len(idxs) == 1:
                allocated_actuals[idxs[0]][mk] = m_act
                continue
            total_m_plan = sum((prepared[i]["calc"]["effective_monthly_dec"][mk] for i in idxs), Decimal("0.00"))
            running = Decimal("0.00")
            for pos, i in enumerate(idxs):
                if pos == len(idxs) - 1:
                    share = _q2(m_act - running)
                elif total_m_plan > Decimal("0.00"):
                    share = _q2(m_act * (prepared[i]["calc"]["effective_monthly_dec"][mk] / total_m_plan))
                elif total_ann_plan > Decimal("0.00"):
                    share = _q2(m_act * (prepared[i]["calc"]["annual_total"] / total_ann_plan))
                else:
                    share = _q2(m_act / Decimal(len(idxs)))
                allocated_actuals[i][mk] = share
                running += share

    # Third pass: build enriched JSON items
    items: list[dict[str, Any]] = []
    for idx, entry in enumerate(prepared):
        r = entry["raw"]
        calc = entry["calc"]
        act_m = allocated_actuals[idx]
        act_h1 = _q2(sum((act_m[str(m)] for m in range(1, 7)), Decimal("0.00")))
        act_h2 = _q2(sum((act_m[str(m)] for m in range(7, 13)), Decimal("0.00")))
        act_ann = _q2(act_h1 + act_h2)

        ann_plan = calc["annual_total"]
        variance = _q2(act_ann - ann_plan)
        remaining = _q2(ann_plan - act_ann)
        if ann_plan > Decimal("0.00"):
            util_pct = float(_q2((act_ann / ann_plan) * Decimal("100")))
        else:
            util_pct = 100.0 if act_ann > Decimal("0.00") else 0.0

        if util_pct > 100.0:
            line_status = "OVER_BUDGET"
        elif util_pct >= 85.0:
            line_status = "NEAR_LIMIT_85"
        else:
            line_status = "ON_TRACK"

        row_cur = str(r["currency_code"] or base_currency).upper()
        row_fx = entry["row_fx"]
        act_ann_usd = act_ann if row_cur == "USD" else _q2(act_ann / row_fx)

        gl_raw_total = Decimal("0.00")
        if str(r["gl_code"]) in gl_actuals:
            gl_raw_total = _q2(sum(gl_actuals[str(r["gl_code"])].values(), Decimal("0.00")))

        items.append(
            {
                "id": r["id"],
                "academic_year_id": r["academic_year_id"],
                "campus_id": r["campus_id"],
                "campus_code": r["campus_code"],
                "campus_name_ar": r["campus_name_ar"],
                "campus_name_en": r["campus_name_en"],
                "gl_account_id": r["gl_account_id"],
                "gl_code": r["gl_code"],
                "gl_account_name_ar": r["gl_account_name_ar"] or r["gl_code"],
                "gl_account_name_en": r["gl_account_name_en"] or r["gl_code"],
                "category": r["category"],
                "budget_category": r["budget_category"],
                "cost_class": r["cost_class"],
                "period_half": r["period_half"],
                "fiscal_year_label": r["fiscal_year_label"],
                "line_name_ar": r["line_name_ar"],
                "line_name_en": r["line_name_en"],
                "line_description_ar": r["line_description_ar"] or r["line_name_ar"],
                "line_description_en": r["line_description_en"] or r["line_name_en"],
                "program_grade_id": r["program_grade_id"],
                "program_grade_code": r["program_grade_code"],
                "program_grade_name_ar": r["program_grade_name_ar"],
                "program_grade_name_en": r["program_grade_name_en"],
                "gender_segment": r["gender_segment"] or "ALL",
                "planned_headcount": r["planned_headcount"],
                "rate_mode": r["rate_mode"] or "DIRECT_AMOUNT",
                "monthly_amounts_json": calc["input_monthly_float"],
                "effective_monthly_amounts": calc["effective_monthly_float"],
                "h1_total": float(calc["h1_total"]),
                "h2_total": float(calc["h2_total"]),
                "annual_total": float(calc["annual_total"]),
                "planned_amount": float(calc["annual_total"]),
                "encumbered_amount": float(_q2(_to_decimal(r["encumbered_amount"]))),
                "currency_code": row_cur,
                "fx_rate_to_usd": float(row_fx),
                "annual_total_usd": float(calc["annual_total_usd"]),
                "actual_monthly": {k: float(v) for k, v in act_m.items()},
                "actual_h1": float(act_h1),
                "actual_h2": float(act_h2),
                "actual_annual": float(act_ann),
                "actual_annual_usd": float(act_ann_usd),
                "gl_account_total_actual_annual": float(gl_raw_total),
                "variance_amount": float(variance),
                "remaining_budget": float(remaining),
                "utilization_percent": util_pct,
                "status": line_status,
                "notes": r["notes"],
                "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else None,
                "updated_at": r["updated_at"].isoformat() if hasattr(r["updated_at"], "isoformat") else None,
            }
        )

    return {
        "context": ctx,
        "base_currency": base_currency,
        "fx_rate_to_usd": float(eff_fx),
        "items": items,
        "gl_actuals_raw": gl_actuals,
    }


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class BudgetLineCreateSchema(BaseModel):
    campus_id: UUID | None = None
    academic_year_id: UUID | None = None
    fiscal_year_label: str | None = Field(default=None, max_length=32)
    gl_account_id: UUID | None = None
    gl_code: str | None = Field(default=None, max_length=30)
    budget_category: BudgetCategoryLiteral | None = None
    category: str | None = Field(default=None, max_length=80)
    cost_class: Literal["OPEX", "CAPEX", "REVENUE"] | None = None
    period_half: Literal["H1", "H2", "ANNUAL"] = "ANNUAL"
    month_num: int = Field(default=1, ge=1, le=12)
    line_name_ar: str | None = Field(default=None, max_length=240)
    line_name_en: str | None = Field(default=None, max_length=240)
    line_description_ar: str | None = Field(default=None, max_length=240)
    line_description_en: str | None = Field(default=None, max_length=240)
    program_grade_id: UUID | None = None
    gender_segment: GenderSegmentLiteral = "ALL"
    planned_headcount: int | None = Field(default=None, ge=0)
    rate_mode: RateModeLiteral = "DIRECT_AMOUNT"
    monthly_amounts_json: dict[str, Any] | None = None
    planned_amount: float | None = Field(default=None, ge=0)
    encumbered_amount: float = Field(default=0.0, ge=0)
    currency_code: str = Field(default="YER", min_length=3, max_length=8)
    fx_rate_to_usd: float = Field(default=530.0, gt=0)
    notes: str | None = None


class BudgetLinePatchSchema(BaseModel):
    campus_id: UUID | None = None
    fiscal_year_label: str | None = Field(default=None, max_length=32)
    gl_account_id: UUID | None = None
    gl_code: str | None = Field(default=None, max_length=30)
    budget_category: BudgetCategoryLiteral | None = None
    cost_class: Literal["OPEX", "CAPEX", "REVENUE"] | None = None
    period_half: Literal["H1", "H2", "ANNUAL"] | None = None
    line_name_ar: str | None = Field(default=None, max_length=240)
    line_name_en: str | None = Field(default=None, max_length=240)
    line_description_ar: str | None = Field(default=None, max_length=240)
    line_description_en: str | None = Field(default=None, max_length=240)
    program_grade_id: UUID | None = None
    gender_segment: GenderSegmentLiteral | None = None
    planned_headcount: int | None = Field(default=None, ge=0)
    rate_mode: RateModeLiteral | None = None
    monthly_amounts_json: dict[str, Any] | None = None
    planned_amount: float | None = Field(default=None, ge=0)
    encumbered_amount: float | None = Field(default=None, ge=0)
    currency_code: str | None = Field(default=None, min_length=3, max_length=8)
    fx_rate_to_usd: float | None = Field(default=None, gt=0)
    notes: str | None = None


class BudgetInitRequest(BaseModel):
    fiscal_year_label: str | None = Field(default=None, max_length=32)
    campus_id: UUID | None = None
    currency_code: str | None = Field(default=None, min_length=3, max_length=8)
    fx_rate_to_usd: float = Field(default=530.0, gt=0)


class CapexRecoveryCreateSchema(BaseModel):
    campus_id: UUID | None = None
    fiscal_year_label: str = Field(default="2026-2027", max_length=32)
    item_name_ar: str = Field(..., min_length=2, max_length=240)
    item_name_en: str | None = Field(default=None, max_length=240)
    funded_from_capital: float = Field(default=0.0, ge=0)
    funded_from_revenue: float = Field(default=0.0, ge=0)
    recovery_years: float = Field(default=5.0, gt=0)
    recovered_to_date: float = Field(default=0.0, ge=0)
    asset_id: UUID | None = None
    notes: str | None = None


class CapexRecoveryPatchSchema(BaseModel):
    fiscal_year_label: str | None = Field(default=None, max_length=32)
    item_name_ar: str | None = Field(default=None, min_length=2, max_length=240)
    item_name_en: str | None = Field(default=None, max_length=240)
    funded_from_capital: float | None = Field(default=None, ge=0)
    funded_from_revenue: float | None = Field(default=None, ge=0)
    recovery_years: float | None = Field(default=None, gt=0)
    recovered_to_date: float | None = Field(default=None, ge=0)
    asset_id: UUID | None = None
    notes: str | None = None


def _infer_budget_category(
    budget_category: str | None,
    gl_code: str | None,
    cost_class: str | None,
    category: str | None,
) -> str:
    if budget_category in CATEGORY_META:
        return budget_category
    code = (gl_code or "").strip()
    cat_u = (category or "").strip().upper()
    cc_u = (cost_class or "").strip().upper()
    if code.startswith("4") or "REVENUE" in cat_u or "TUITION" in cat_u or cc_u == "REVENUE":
        return "REVENUE_TUITION"
    if cc_u == "CAPEX" or "CAPEX" in cat_u or "PROCUREMENT" in cat_u or code.startswith("15"):
        return "PROCUREMENT_CAPEX"
    if code.startswith("51") or "PAYROLL" in cat_u or "SALAR" in cat_u or "WAGE" in cat_u:
        return "PAYROLL_WAGES"
    return "OPERATING_EXPENSES"


# ------------------------------------------------------------------
# 1. Consolidated Summary Endpoint (MUST precede /{budget_id})
# ------------------------------------------------------------------
@budget_workbench_router.get("/budgets/consolidated-summary")
async def get_consolidated_budget_summary(
    fiscal_year_label: str | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    fx_rate_override: Decimal | None = Query(default=None, gt=Decimal("0")),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.read", "finance.gl.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Aggregates all 4 budget sheets into 12-Month, H1, H2 & Annual Net Surplus (YER & USD) + Live GL + CapEx Recovery."""
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    loaded = await _load_enriched_budget_lines(
        db,
        tenant=tenant,
        fiscal_year_label=fiscal_year_label,
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        fx_rate_override=fx_rate_override,
    )
    items = loaded["items"]
    fx_dec = _q4(_to_decimal(loaded["fx_rate_to_usd"], Decimal("530.0000")))
    base_currency = loaded["base_currency"]
    fy_label = fiscal_year_label or loaded["context"]["fiscal_year_label"]

    def _zero_bucket() -> dict[str, Any]:
        return {
            "monthly": {str(m): Decimal("0.00") for m in range(1, 13)},
            "actual_monthly": {str(m): Decimal("0.00") for m in range(1, 13)},
            "h1_total": Decimal("0.00"),
            "h2_total": Decimal("0.00"),
            "annual_total": Decimal("0.00"),
            "annual_total_usd": Decimal("0.00"),
            "actual_h1": Decimal("0.00"),
            "actual_h2": Decimal("0.00"),
            "actual_annual": Decimal("0.00"),
            "line_count": 0,
            "over_budget_count": 0,
            "near_limit_count": 0,
        }

    cats: dict[str, dict[str, Any]] = {c: _zero_bucket() for c in BUDGET_CATEGORIES}
    alerts: list[dict[str, Any]] = []

    for it in items:
        cat = str(it["budget_category"])
        b = cats.setdefault(cat, _zero_bucket())
        b["line_count"] += 1
        if it["status"] == "OVER_BUDGET":
            b["over_budget_count"] += 1
            alerts.append(
                {
                    "id": it["id"],
                    "gl_code": it["gl_code"],
                    "budget_category": cat,
                    "line_name_ar": it["line_name_ar"],
                    "line_name_en": it["line_name_en"],
                    "status": "OVER_BUDGET",
                    "utilization_percent": it["utilization_percent"],
                    "annual_total": it["annual_total"],
                    "actual_annual": it["actual_annual"],
                    "variance_amount": it["variance_amount"],
                }
            )
        elif it["status"] == "NEAR_LIMIT_85":
            b["near_limit_count"] += 1
            alerts.append(
                {
                    "id": it["id"],
                    "gl_code": it["gl_code"],
                    "budget_category": cat,
                    "line_name_ar": it["line_name_ar"],
                    "line_name_en": it["line_name_en"],
                    "status": "NEAR_LIMIT_85",
                    "utilization_percent": it["utilization_percent"],
                    "annual_total": it["annual_total"],
                    "actual_annual": it["actual_annual"],
                    "variance_amount": it["variance_amount"],
                }
            )

        for m in range(1, 13):
            mk = str(m)
            b["monthly"][mk] += _to_decimal(it["effective_monthly_amounts"].get(mk, 0))
            b["actual_monthly"][mk] += _to_decimal(it["actual_monthly"].get(mk, 0))
        b["h1_total"] += _to_decimal(it["h1_total"])
        b["h2_total"] += _to_decimal(it["h2_total"])
        b["annual_total"] += _to_decimal(it["annual_total"])
        b["annual_total_usd"] += _to_decimal(it["annual_total_usd"])
        b["actual_h1"] += _to_decimal(it["actual_h1"])
        b["actual_h2"] += _to_decimal(it["actual_h2"])
        b["actual_annual"] += _to_decimal(it["actual_annual"])

    def _to_usd(v: Decimal) -> float:
        return float(_q2(v if base_currency == "USD" else (v / fx_dec)))

    def _serialize_bucket(code: str, b: dict[str, Any]) -> dict[str, Any]:
        ann = _q2(b["annual_total"])
        act = _q2(b["actual_annual"])
        util = float(_q2((act / ann) * Decimal("100"))) if ann > Decimal("0.00") else (100.0 if act > Decimal("0.00") else 0.0)
        return {
            "budget_category": code,
            "label_ar": CATEGORY_META.get(code, {}).get("ar", code),
            "label_en": CATEGORY_META.get(code, {}).get("en", code),
            "monthly": {k: float(_q2(v)) for k, v in b["monthly"].items()},
            "actual_monthly": {k: float(_q2(v)) for k, v in b["actual_monthly"].items()},
            "h1_total": float(_q2(b["h1_total"])),
            "h2_total": float(_q2(b["h2_total"])),
            "annual_total": float(ann),
            "annual_total_usd": float(_q2(b["annual_total_usd"])) if b["annual_total_usd"] else _to_usd(ann),
            "actual_h1": float(_q2(b["actual_h1"])),
            "actual_h2": float(_q2(b["actual_h2"])),
            "actual_annual": float(act),
            "actual_annual_usd": _to_usd(act),
            "variance_amount": float(_q2(act - ann)),
            "utilization_percent": util,
            "line_count": b["line_count"],
            "over_budget_count": b["over_budget_count"],
            "near_limit_count": b["near_limit_count"],
        }

    outflow_cats = ("OPERATING_EXPENSES", "PAYROLL_WAGES", "PROCUREMENT_CAPEX")
    total_outflows = _zero_bucket()
    for oc in outflow_cats:
        cb = cats[oc]
        total_outflows["line_count"] += cb["line_count"]
        total_outflows["over_budget_count"] += cb["over_budget_count"]
        total_outflows["near_limit_count"] += cb["near_limit_count"]
        for m in range(1, 13):
            mk = str(m)
            total_outflows["monthly"][mk] += cb["monthly"][mk]
            total_outflows["actual_monthly"][mk] += cb["actual_monthly"][mk]
        total_outflows["h1_total"] += cb["h1_total"]
        total_outflows["h2_total"] += cb["h2_total"]
        total_outflows["annual_total"] += cb["annual_total"]
        total_outflows["annual_total_usd"] += cb["annual_total_usd"]
        total_outflows["actual_h1"] += cb["actual_h1"]
        total_outflows["actual_h2"] += cb["actual_h2"]
        total_outflows["actual_annual"] += cb["actual_annual"]

    total_inflows = cats["REVENUE_TUITION"]

    surplus_monthly: dict[str, float] = {}
    surplus_monthly_usd: dict[str, float] = {}
    actual_surplus_monthly: dict[str, float] = {}
    for m in range(1, 13):
        mk = str(m)
        s_m = _q2(total_inflows["monthly"][mk] - total_outflows["monthly"][mk])
        a_m = _q2(total_inflows["actual_monthly"][mk] - total_outflows["actual_monthly"][mk])
        surplus_monthly[mk] = float(s_m)
        surplus_monthly_usd[mk] = _to_usd(s_m)
        actual_surplus_monthly[mk] = float(a_m)

    surplus_h1 = _q2(total_inflows["h1_total"] - total_outflows["h1_total"])
    surplus_h2 = _q2(total_inflows["h2_total"] - total_outflows["h2_total"])
    surplus_ann = _q2(total_inflows["annual_total"] - total_outflows["annual_total"])
    actual_surplus_h1 = _q2(total_inflows["actual_h1"] - total_outflows["actual_h1"])
    actual_surplus_h2 = _q2(total_inflows["actual_h2"] - total_outflows["actual_h2"])
    actual_surplus_ann = _q2(total_inflows["actual_annual"] - total_outflows["actual_annual"])

    # Founding CapEx Recovery summary
    capex_conds = ["1 = 1"]
    capex_params: dict[str, Any] = {}
    if fiscal_year_label and fiscal_year_label.strip():
        capex_conds.append("fiscal_year_label = :fy")
        capex_params["fy"] = fiscal_year_label.strip()
    if eff_campus_id is not None:
        capex_conds.append("(campus_id = CAST(:cid AS uuid) OR campus_id IS NULL)")
        capex_params["cid"] = str(eff_campus_id)

    capex_row = (
        await db.execute(
            text(
                f"""
                SELECT
                    COUNT(*)::int AS item_count,
                    COALESCE(SUM(funded_from_capital), 0.00) AS funded_from_capital,
                    COALESCE(SUM(funded_from_revenue), 0.00) AS funded_from_revenue,
                    COALESCE(SUM(total_cost), 0.00) AS total_cost,
                    COALESCE(SUM(annual_recovery_target), 0.00) AS annual_recovery_target,
                    COALESCE(SUM(recovered_to_date), 0.00) AS recovered_to_date
                FROM founding_capex_recovery_items
                WHERE {' AND '.join(capex_conds)}
                """
            ),
            capex_params,
        )
    ).mappings().one()

    cap_total_cost = _q2(_to_decimal(capex_row["total_cost"]))
    cap_recovered = _q2(_to_decimal(capex_row["recovered_to_date"]))
    cap_remaining = _q2(max(Decimal("0.00"), cap_total_cost - cap_recovered))
    cap_ann_target = _q2(_to_decimal(capex_row["annual_recovery_target"]))

    sh_capital = Decimal("0.00")
    try:
        sh_val = (
            await db.execute(text("SELECT COALESCE(SUM(capital_amount), 0.00) FROM shareholders_equity WHERE status = 'ACTIVE'"))
        ).scalar_one_or_none()
        sh_capital = _q2(_to_decimal(sh_val))
    except Exception:
        sh_capital = Decimal("0.00")

    policy = get_sector_institution_policy(tenant.institution_type, tenant.institution_sector)
    inst_labels = _institution_workbook_labels(policy.institution_type)

    return {
        "fiscal_year_label": fy_label,
        "institution_type": policy.institution_type,
        "institution_sector": policy.sector_type,
        "equity_module_mode": policy.equity_module_mode,
        "institution_labels": inst_labels,
        "base_currency": base_currency,
        "fx_rate_to_usd": float(fx_dec),
        "categories": {
            code: _serialize_bucket(code, cats[code]) for code in BUDGET_CATEGORIES
        },
        "total_outflows": _serialize_bucket("TOTAL_OUTFLOWS", total_outflows),
        "total_inflows": _serialize_bucket("TOTAL_INFLOWS", total_inflows),
        "net_surplus": {
            "monthly": surplus_monthly,
            "monthly_usd": surplus_monthly_usd,
            "actual_monthly": actual_surplus_monthly,
            "h1_total": float(surplus_h1),
            "h1_total_usd": _to_usd(surplus_h1),
            "h2_total": float(surplus_h2),
            "h2_total_usd": _to_usd(surplus_h2),
            "annual_total": float(surplus_ann),
            "annual_total_usd": _to_usd(surplus_ann),
            "actual_h1": float(actual_surplus_h1),
            "actual_h2": float(actual_surplus_h2),
            "actual_annual": float(actual_surplus_ann),
            "actual_annual_usd": _to_usd(actual_surplus_ann),
        },
        "capex_recovery_summary": {
            "item_count": int(capex_row["item_count"] or 0),
            "funded_from_capital": float(_q2(_to_decimal(capex_row["funded_from_capital"]))),
            "funded_from_revenue": float(_q2(_to_decimal(capex_row["funded_from_revenue"]))),
            "total_cost": float(cap_total_cost),
            "total_cost_usd": _to_usd(cap_total_cost),
            "annual_recovery_target": float(cap_ann_target),
            "annual_recovery_target_usd": _to_usd(cap_ann_target),
            "recovered_to_date": float(cap_recovered),
            "remaining_to_recover": float(cap_remaining),
            "recovery_pct": float(_q2((cap_recovered / cap_total_cost) * Decimal("100"))) if cap_total_cost > Decimal("0") else 0.0,
            "shareholders_total_capital": float(sh_capital),
            "shareholders_total_capital_usd": _to_usd(sh_capital),
        },
        "alert_counts": {
            "over_budget": sum(1 for a in alerts if a["status"] == "OVER_BUDGET"),
            "near_limit_85": sum(1 for a in alerts if a["status"] == "NEAR_LIMIT_85"),
            "total": len(alerts),
        },
        "alerts": alerts,
        "total_lines": len(items),
    }


# ------------------------------------------------------------------
# 2. 1-Click Idempotent Institution-Matched Starter Generator
# ------------------------------------------------------------------
@budget_workbench_router.post("/budgets/initialize-from-institution")
async def initialize_budget_from_institution(
    payload: BudgetInitRequest | None = None,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.write", "finance.gl.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Idempotently seeds realistic, institution-matched 6-sheet starter budget lines & Founding CapEx items."""
    req = payload or BudgetInitRequest()
    eff_campus_id, _ = resolve_campus_scope(current_user, req.campus_id)
    ctx = await _resolve_default_context(
        db,
        campus_id=eff_campus_id,
        fiscal_year_label=req.fiscal_year_label,
    )
    if not ctx["academic_year_id"] or not ctx["campus_id"]:
        raise HTTPException(
            status_code=400,
            detail="Academic year and campus must exist before initializing the annual budget.",
        )

    policy = get_sector_institution_policy(tenant.institution_type, tenant.institution_sector)
    inst = policy.institution_type
    sec = policy.sector_type
    cur = (req.currency_code or tenant.currency_code or "YER").strip().upper()
    fx = _q4(_to_decimal(req.fx_rate_to_usd, Decimal("530.0000")))
    scale = Decimal("1.00") if cur == "YER" else Decimal("0.002")  # Realistic magnitudes in YER vs USD

    def _s(yer_amt: int) -> float:
        return float(_q2(Decimal(yer_amt) * scale))

    def _even_months(monthly_val: float, active_months: range | tuple[int, ...] = tuple(range(1, 13))) -> dict[str, float]:
        return {str(m): (monthly_val if m in active_months else 0.0) for m in range(1, 13)}

    # Fetch active programs/grades tailored to institution type
    prog_rows: list[Any] = []
    if inst == "COLLEGE_UNIVERSITY":
        prog_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_ar, name_en
                    FROM programs_or_grades
                    WHERE level_type IN ('UNIVERSITY_PROGRAM', 'COLLEGE_PROGRAM')
                    ORDER BY code ASC
                    LIMIT 6
                    """
                )
            )
        ).mappings().all()
    if not prog_rows:
        prog_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, code, name_ar, name_en
                    FROM programs_or_grades
                    ORDER BY code ASC
                    LIMIT 6
                    """
                )
            )
        ).mappings().all()

    starter_lines: list[dict[str, Any]] = []
    starter_capex: list[dict[str, Any]] = []

    if inst == "COLLEGE_UNIVERSITY":
        # Academic semesters: Jan-Jun (months 1-6) and Sep-Dec (months 9-12) -> 10 active study months
        study_months = (1, 2, 3, 4, 5, 9, 10, 11, 12)
        if prog_rows:
            for idx, pg in enumerate(prog_rows[:5]):
                headcount = 65 + (idx * 15)
                monthly_rate = _s(45000 + idx * 5000)
                starter_lines.append(
                    {
                        "budget_category": "REVENUE_TUITION",
                        "gl_code": "4100",
                        "line_name_ar": f"إيرادات الساعات المعتمدة — {pg['name_ar']}",
                        "line_name_en": f"Credit-Hour Tuition — {pg['name_en']}",
                        "program_grade_id": pg["id"],
                        "gender_segment": "ALL",
                        "planned_headcount": headcount,
                        "rate_mode": "PER_STUDENT_MONTHLY",
                        "monthly_amounts_json": _even_months(monthly_rate, study_months),
                    }
                )
        else:
            for ar_name, en_name, hc, rate in (
                ("إيرادات الساعات المعتمدة — بكالوريوس علوم الحاسوب", "Credit-Hour Tuition — B.Sc. Computer Science", 120, _s(50000)),
                ("إيرادات الساعات المعتمدة — بكالوريوس إدارة الأعمال والمحاسبة", "Credit-Hour Tuition — B.Sc. Business & Accounting", 140, _s(40000)),
                ("إيرادات الساعات المعتمدة — بكالوريوس الهندسة المدنية", "Credit-Hour Tuition — B.Sc. Civil Engineering", 95, _s(55000)),
            ):
                starter_lines.append(
                    {
                        "budget_category": "REVENUE_TUITION",
                        "gl_code": "4100",
                        "line_name_ar": ar_name,
                        "line_name_en": en_name,
                        "program_grade_id": None,
                        "gender_segment": "ALL",
                        "planned_headcount": hc,
                        "rate_mode": "PER_STUDENT_MONTHLY",
                        "monthly_amounts_json": _even_months(rate, study_months),
                    }
                )

        # Payroll & Wages
        starter_lines.extend(
            [
                {
                    "budget_category": "PAYROLL_WAGES",
                    "gl_code": "5100",
                    "line_name_ar": "رواتب أعضاء هيئة التدريس (أساتذة ومحاضرون)",
                    "line_name_en": "University Faculty Salaries (Professors & Lecturers)",
                    "monthly_amounts_json": _even_months(_s(6500000)),
                },
                {
                    "budget_category": "PAYROLL_WAGES",
                    "gl_code": "5100",
                    "line_name_ar": "أجور المعيدين والساعات التدريسية الإضافية",
                    "line_name_en": "Teaching Assistants & Adjunct Credit-Hour Stipends",
                    "monthly_amounts_json": _even_months(_s(1800000), study_months),
                },
                {
                    "budget_category": "PAYROLL_WAGES",
                    "gl_code": "5100",
                    "line_name_ar": "رواتب الكادر الإداري والقبول والتسجيل وشؤون الطلاب",
                    "line_name_en": "University Administrative & Registrar Staff Salaries",
                    "monthly_amounts_json": _even_months(_s(2400000)),
                },
                {
                    "budget_category": "PAYROLL_WAGES",
                    "gl_code": "5100",
                    "line_name_ar": "مخصص مكافأة نهاية الخدمة والتأمينات الاجتماعية",
                    "line_name_en": "End-of-Service Indemnity & Social Security Accrual",
                    "monthly_amounts_json": _even_months(_s(750000)),
                },
            ]
        )

        # Procurement & CapEx
        starter_lines.extend(
            [
                {
                    "budget_category": "PROCUREMENT_CAPEX",
                    "gl_code": "1500",
                    "line_name_ar": "تجهيز وتحديث المختبرات العلمية ومعامل الحاسوب الجامعية",
                    "line_name_en": "University Science & Computer Labs Procurement",
                    "monthly_amounts_json": _even_months(_s(4500000), (2, 8)),
                },
                {
                    "budget_category": "PROCUREMENT_CAPEX",
                    "gl_code": "5400",
                    "line_name_ar": "المراجع العلمية والاشتراكات البحثية والمكتبة الجامعية",
                    "line_name_en": "Academic References, Research Databases & University Library",
                    "monthly_amounts_json": _even_months(_s(1600000), (1, 9)),
                },
                {
                    "budget_category": "PROCUREMENT_CAPEX",
                    "gl_code": "1500",
                    "line_name_ar": "السيرفرات والشبكات وأنظمة القاعات الذكية",
                    "line_name_en": "Campus Servers, Networking & Smart Lecture Halls",
                    "monthly_amounts_json": _even_months(_s(2800000), (3, 9)),
                },
            ]
        )

        # Operating Expenses
        starter_lines.extend(
            [
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5200",
                    "line_name_ar": "إيجار مباني الحرم الجامعي والقاعات والمدرجات",
                    "line_name_en": "University Campus Buildings & Lecture Halls Rent",
                    "monthly_amounts_json": _even_months(_s(3200000)),
                },
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5300",
                    "line_name_ar": "الكهرباء والمياه والديزل ومنظومة الطاقة الشمسية",
                    "line_name_en": "Campus Electricity, Water, Diesel & Solar Operations",
                    "monthly_amounts_json": _even_months(_s(1100000)),
                },
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5300",
                    "line_name_ar": "الإنترنت الجامعي واستضافة منصة التعليم الإلكتروني",
                    "line_name_en": "Campus Fiber Internet & LMS Cloud Hosting",
                    "monthly_amounts_json": _even_months(_s(650000)),
                },
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5300",
                    "line_name_ar": "رسوم الاعتماد الأكاديمي وتجديد ترخيص التعليم العالي (MOHE)",
                    "line_name_en": "MOHE Accreditation & Higher-Ed License Renewal Fees",
                    "monthly_amounts_json": _even_months(_s(2500000), (1, 7)),
                },
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5300",
                    "line_name_ar": "الزكاة والضرائب والمراجعة القانونية",
                    "line_name_en": "Zakat, Taxes & Statutory Audit Fees",
                    "monthly_amounts_json": _even_months(_s(1800000), (6, 12)),
                },
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5500",
                    "line_name_ar": "إهلاك الأصول الثابتة وتجهيزات المختبرات",
                    "line_name_en": "Fixed Assets & Laboratories Depreciation Expense",
                    "monthly_amounts_json": _even_months(_s(900000)),
                },
            ]
        )

        if sec == "PRIVATE":
            starter_capex.extend(
                [
                    {
                        "item_name_ar": "تأسيس وتجهيز المختبرات العلمية ومعامل الحاسوب الجامعية",
                        "item_name_en": "Founding University Science & Computer Laboratories",
                        "funded_from_capital": _s(28000000),
                        "funded_from_revenue": _s(4000000),
                        "recovery_years": 5.0,
                    },
                    {
                        "item_name_ar": "تأثيث القاعات والمدرجات والمكتبة الجامعية",
                        "item_name_en": "Lecture Halls, Auditoriums & University Library Furnishing",
                        "funded_from_capital": _s(18000000),
                        "funded_from_revenue": _s(2000000),
                        "recovery_years": 5.0,
                    },
                    {
                        "item_name_ar": "البنية التحتية الرقمية والشبكة ومنظومة الطاقة الشمسية",
                        "item_name_en": "Campus IT Backbone & Solar Power Infrastructure",
                        "funded_from_capital": _s(15000000),
                        "funded_from_revenue": 0.0,
                        "recovery_years": 4.0,
                    },
                ]
            )
    elif inst == "TRAINING_INSTITUTE":
        cohort_months = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)
        if prog_rows:
            for idx, pg in enumerate(prog_rows[:4]):
                starter_lines.append(
                    {
                        "budget_category": "REVENUE_TUITION",
                        "gl_code": "4100",
                        "line_name_ar": f"إيرادات الدورات — {pg['name_ar']}",
                        "line_name_en": f"Training Course Revenue — {pg['name_en']}",
                        "program_grade_id": pg["id"],
                        "gender_segment": "ALL",
                        "planned_headcount": 40 + idx * 10,
                        "rate_mode": "PER_STUDENT_MONTHLY",
                        "monthly_amounts_json": _even_months(_s(30000 + idx * 5000), cohort_months),
                    }
                )
        else:
            starter_lines.append(
                {
                    "budget_category": "REVENUE_TUITION",
                    "gl_code": "4100",
                    "line_name_ar": "إيرادات الدبلومات والدورات المهنية",
                    "line_name_en": "Vocational Diplomas & Cohort Fees",
                    "planned_headcount": 80,
                    "rate_mode": "PER_STUDENT_MONTHLY",
                    "monthly_amounts_json": _even_months(_s(35000), cohort_months),
                }
            )
        starter_lines.extend(
            [
                {
                    "budget_category": "PAYROLL_WAGES",
                    "gl_code": "5100",
                    "line_name_ar": "أجور المدربين ومنسقي البرامج التدريبية",
                    "line_name_en": "Trainers & Program Coordinators Wages",
                    "monthly_amounts_json": _even_months(_s(2600000)),
                },
                {
                    "budget_category": "PROCUREMENT_CAPEX",
                    "gl_code": "1500",
                    "line_name_ar": "حقائب التدريب ومعدات الورش والمعامل المهنية",
                    "line_name_en": "Training Kits & Vocational Lab Equipment",
                    "monthly_amounts_json": _even_months(_s(1500000), (1, 5, 9)),
                },
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5200",
                    "line_name_ar": "إيجار مقر المعهد والكهرباء وترخيص التعليم الفني (TVET)",
                    "line_name_en": "Institute Rent, Utilities & TVET License",
                    "monthly_amounts_json": _even_months(_s(1400000)),
                },
            ]
        )
    elif inst == "KINDERGARTEN_NURSERY":
        care_months = (1, 2, 3, 4, 5, 9, 10, 11, 12)
        if prog_rows:
            for idx, pg in enumerate(prog_rows[:4]):
                starter_lines.append(
                    {
                        "budget_category": "REVENUE_TUITION",
                        "gl_code": "4100",
                        "line_name_ar": f"رسوم الاشتراك الشهري — {pg['name_ar']}",
                        "line_name_en": f"Monthly Care Subscription — {pg['name_en']}",
                        "program_grade_id": pg["id"],
                        "gender_segment": "ALL",
                        "planned_headcount": 25 + idx * 5,
                        "rate_mode": "PER_STUDENT_MONTHLY",
                        "monthly_amounts_json": _even_months(_s(25000 + idx * 3000), care_months),
                    }
                )
        else:
            starter_lines.append(
                {
                    "budget_category": "REVENUE_TUITION",
                    "gl_code": "4100",
                    "line_name_ar": "رسوم الاشتراك الشهري لقاعات الرعاية والتمهيدي",
                    "line_name_en": "Monthly Care & KG Rooms Subscriptions",
                    "planned_headcount": 60,
                    "rate_mode": "PER_STUDENT_MONTHLY",
                    "monthly_amounts_json": _even_months(_s(28000), care_months),
                }
            )
        starter_lines.extend(
            [
                {
                    "budget_category": "PAYROLL_WAGES",
                    "gl_code": "5100",
                    "line_name_ar": "رواتب مربيات الطفولة المبكرة ومشرفات الرعاية",
                    "line_name_en": "Early Childhood Educators & Caregivers Salaries",
                    "monthly_amounts_json": _even_months(_s(1800000)),
                },
                {
                    "budget_category": "PROCUREMENT_CAPEX",
                    "gl_code": "1500",
                    "line_name_ar": "أدوات مونتيسوري وألعاب الأمان وتجهيزات القاعات",
                    "line_name_en": "Montessori Toys & Child Safety Equipment",
                    "monthly_amounts_json": _even_months(_s(900000), (1, 8)),
                },
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5200",
                    "line_name_ar": "إيجار مقر الروضة والمياه والكهرباء ومستلزمات التعقيم",
                    "line_name_en": "Nursery Rent, Utilities & Hygiene Supplies",
                    "monthly_amounts_json": _even_months(_s(950000)),
                },
            ]
        )
    else:
        # K12_SCHOOL / MULTI_CAMPUS_GROUP
        school_months = (1, 2, 3, 4, 5, 9, 10, 11, 12)
        if prog_rows:
            for idx, pg in enumerate(prog_rows[:5]):
                starter_lines.append(
                    {
                        "budget_category": "REVENUE_TUITION",
                        "gl_code": "4100",
                        "line_name_ar": f"الرسوم الدراسية — {pg['name_ar']}",
                        "line_name_en": f"Grade Tuition Forecast — {pg['name_en']}",
                        "program_grade_id": pg["id"],
                        "gender_segment": "ALL",
                        "planned_headcount": 45 + idx * 10,
                        "rate_mode": "PER_STUDENT_MONTHLY",
                        "monthly_amounts_json": _even_months(_s(22000 + idx * 3000), school_months),
                    }
                )
        else:
            for ar_name, en_name, hc, rate in (
                ("الرسوم الدراسية — المرحلة الأساسية", "Tuition Forecast — Primary Grades", 180, _s(22000)),
                ("الرسوم الدراسية — المرحلة الإعدادية", "Tuition Forecast — Preparatory Grades", 120, _s(26000)),
                ("الرسوم الدراسية — المرحلة الثانوية", "Tuition Forecast — Secondary Grades", 90, _s(30000)),
            ):
                starter_lines.append(
                    {
                        "budget_category": "REVENUE_TUITION",
                        "gl_code": "4100",
                        "line_name_ar": ar_name,
                        "line_name_en": en_name,
                        "planned_headcount": hc,
                        "rate_mode": "PER_STUDENT_MONTHLY",
                        "monthly_amounts_json": _even_months(rate, school_months),
                    }
                )

        starter_lines.extend(
            [
                {
                    "budget_category": "PAYROLL_WAGES",
                    "gl_code": "5100",
                    "line_name_ar": "رواتب المعلمين والمعلمات والإدارة المدرسية",
                    "line_name_en": "Teachers & School Administration Salaries",
                    "monthly_amounts_json": _even_months(_s(4200000)),
                },
                {
                    "budget_category": "PAYROLL_WAGES",
                    "gl_code": "5100",
                    "line_name_ar": "أجور سائقي الحافلات المدرسية والحوافز",
                    "line_name_en": "School Bus Drivers Wages & Incentives",
                    "monthly_amounts_json": _even_months(_s(850000), school_months),
                },
                {
                    "budget_category": "PROCUREMENT_CAPEX",
                    "gl_code": "5400",
                    "line_name_ar": "توريد الكتب المدرسية والزي المدرسي والقرطاسية",
                    "line_name_en": "School Textbooks, Uniforms & Stationery Procurement",
                    "monthly_amounts_json": _even_months(_s(2800000), (8, 9)),
                },
                {
                    "budget_category": "PROCUREMENT_CAPEX",
                    "gl_code": "1500",
                    "line_name_ar": "تجهيز معامل الحاسوب والسبورات الذكية",
                    "line_name_en": "IT Lab Computers & Smart Boards CapEx",
                    "monthly_amounts_json": _even_months(_s(2000000), (2, 8)),
                },
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5200",
                    "line_name_ar": "إيجار المبنى المدرسي والملاعب والساحات",
                    "line_name_en": "School Building & Playground Rent",
                    "monthly_amounts_json": _even_months(_s(2200000)),
                },
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5300",
                    "line_name_ar": "الكهرباء والمياه والديزل وصيانة المولدات",
                    "line_name_en": "Electricity, Water, Diesel & Generator Maintenance",
                    "monthly_amounts_json": _even_months(_s(750000)),
                },
                {
                    "budget_category": "OPERATING_EXPENSES",
                    "gl_code": "5300",
                    "line_name_ar": "رسوم تجديد ترخيص وزارة التربية والتعليم (MOE) والزكاة",
                    "line_name_en": "MOE License Renewal & Zakat Fees",
                    "monthly_amounts_json": _even_months(_s(1200000), (1, 7)),
                },
            ]
        )

        if sec == "PRIVATE":
            starter_capex.extend(
                [
                    {
                        "item_name_ar": "تأثيث الفصول الدراسية والمختبرات المدرسية",
                        "item_name_en": "Classrooms & School Labs Furnishing",
                        "funded_from_capital": _s(16000000),
                        "funded_from_revenue": _s(2000000),
                        "recovery_years": 5.0,
                    },
                    {
                        "item_name_ar": "تجهيز الملاعب والساحات والمظلات المدرسية",
                        "item_name_en": "School Playgrounds & Shade Structures",
                        "funded_from_capital": _s(9000000),
                        "funded_from_revenue": 0.0,
                        "recovery_years": 5.0,
                    },
                ]
            )

    created_count = 0
    skipped_count = 0
    for line in starter_lines:
        exists = (
            await db.execute(
                text(
                    """
                    SELECT id::text FROM budget_lines
                    WHERE fiscal_year_label = :fy
                      AND budget_category = :cat
                      AND line_name_ar = :nar
                    LIMIT 1
                    """
                ),
                {
                    "fy": ctx["fiscal_year_label"],
                    "cat": line["budget_category"],
                    "nar": line["line_name_ar"],
                },
            )
        ).scalar_one_or_none()
        if exists:
            skipped_count += 1
            continue

        gl_id, resolved_gl = await _resolve_gl_account(
            db,
            gl_code=line["gl_code"],
            budget_category=line["budget_category"],
        )
        rate_mode = line.get("rate_mode", "DIRECT_AMOUNT")
        headcount = line.get("planned_headcount")
        calc = compute_budget_line_math(
            monthly_raw=line["monthly_amounts_json"],
            budget_category=line["budget_category"],
            rate_mode=rate_mode,
            planned_headcount=headcount,
            currency_code=cur,
            fx_rate_to_usd=fx,
        )
        cost_class = CATEGORY_META[line["budget_category"]]["cost_class"]
        await db.execute(
            text(
                """
                INSERT INTO budget_lines (
                    academic_year_id, campus_id, gl_account_id, gl_code,
                    category, budget_category, cost_class, period_half, month_num,
                    fiscal_year_label, line_name_ar, line_name_en,
                    line_description_ar, line_description_en,
                    program_grade_id, gender_segment, gender_scope,
                    planned_headcount, monthly_amounts_json, rate_mode,
                    h1_total, h2_total, annual_total, planned_amount, base_currency_amount,
                    encumbered_amount, currency_code, fx_rate_used, fx_rate_to_usd, annual_total_usd
                )
                VALUES (
                    CAST(:ay_id AS uuid), CAST(:cid AS uuid), CAST(:gl_id AS uuid), :gl_code,
                    :legacy_cat, :bcat, :cc, 'ANNUAL', 1,
                    :fy, :nar, :nen,
                    :dar, :den,
                    CAST(:pg_id AS uuid), :gseg, :gseg,
                    :hc, CAST(:mjson AS jsonb), :rmode,
                    :h1, :h2, :ann, :ann, :ann,
                    0.00, :cur, :fx, :fx, :ann_usd
                )
                """
            ),
            {
                "ay_id": ctx["academic_year_id"],
                "cid": ctx["campus_id"],
                "gl_id": gl_id,
                "gl_code": resolved_gl,
                "legacy_cat": "TUITION_REVENUE" if line["budget_category"] == "REVENUE_TUITION" else line["budget_category"],
                "bcat": line["budget_category"],
                "cc": cost_class,
                "fy": ctx["fiscal_year_label"],
                "nar": line["line_name_ar"],
                "nen": line["line_name_en"],
                "dar": line["line_name_ar"][:200],
                "den": line["line_name_en"][:200],
                "pg_id": line.get("program_grade_id"),
                "gseg": line.get("gender_segment", "ALL"),
                "hc": headcount,
                "mjson": json.dumps(calc["input_monthly_float"]),
                "rmode": rate_mode,
                "h1": calc["h1_total"],
                "h2": calc["h2_total"],
                "ann": calc["annual_total"],
                "cur": cur,
                "fx": calc["fx_rate_to_usd"],
                "ann_usd": calc["annual_total_usd"],
            },
        )
        created_count += 1

    capex_created = 0
    for citem in starter_capex:
        exists_c = (
            await db.execute(
                text(
                    """
                    SELECT id::text FROM founding_capex_recovery_items
                    WHERE fiscal_year_label = :fy AND item_name_ar = :nar
                    LIMIT 1
                    """
                ),
                {"fy": ctx["fiscal_year_label"], "nar": citem["item_name_ar"]},
            )
        ).scalar_one_or_none()
        if exists_c:
            continue
        f_cap = _q2(_to_decimal(citem["funded_from_capital"]))
        f_rev = _q2(_to_decimal(citem["funded_from_revenue"]))
        t_cost = _q2(f_cap + f_rev)
        r_yrs = _q2(_to_decimal(citem["recovery_years"], Decimal("5.00")))
        ann_rec = _q2(t_cost / r_yrs) if r_yrs > Decimal("0") else Decimal("0.00")
        await db.execute(
            text(
                """
                INSERT INTO founding_capex_recovery_items (
                    campus_id, fiscal_year_label, item_name_ar, item_name_en,
                    funded_from_capital, funded_from_revenue, total_cost,
                    recovery_years, annual_recovery_target, recovered_to_date
                )
                VALUES (
                    CAST(:cid AS uuid), :fy, :nar, :nen,
                    :fcap, :frev, :tcost,
                    :ryrs, :annrec, 0.00
                )
                """
            ),
            {
                "cid": ctx["campus_id"],
                "fy": ctx["fiscal_year_label"],
                "nar": citem["item_name_ar"],
                "nen": citem["item_name_en"],
                "fcap": f_cap,
                "frev": f_rev,
                "tcost": t_cost,
                "ryrs": r_yrs,
                "annrec": ann_rec,
            },
        )
        capex_created += 1

    await db.commit()
    return {
        "status": "initialized",
        "institution_type": inst,
        "institution_sector": sec,
        "fiscal_year_label": ctx["fiscal_year_label"],
        "currency_code": cur,
        "fx_rate_to_usd": float(fx),
        "created_count": created_count,
        "skipped_count": skipped_count,
        "capex_recovery_created": capex_created,
    }


# ------------------------------------------------------------------
# 3. 6-Sheet Styled `.xlsx` Workbook Builder (Template & Export)
# ------------------------------------------------------------------
async def _build_six_sheet_budget_workbook(
    db: AsyncSession,
    *,
    tenant: TenantContext,
    fiscal_year_label: str | None,
    campus_id: UUID | None,
    allowed_campus_ids: list[UUID] | None,
    fx_rate_override: Decimal | None,
    template_only: bool = False,
) -> tuple[bytes, str]:
    policy = get_sector_institution_policy(tenant.institution_type, tenant.institution_sector)
    inst_labels = _institution_workbook_labels(policy.institution_type)
    brand_row = (
        await db.execute(
            text("SELECT brand_name_ar, brand_name_en FROM school_branding_settings LIMIT 1")
        )
    ).mappings().first()
    tenant_name_ar = (brand_row["brand_name_ar"] if brand_row and brand_row["brand_name_ar"] else None) or tenant.name_ar or tenant.name_en or tenant.slug
    tenant_name_en = (brand_row["brand_name_en"] if brand_row and brand_row["brand_name_en"] else None) or tenant.name_en or tenant.slug

    loaded = await _load_enriched_budget_lines(
        db,
        tenant=tenant,
        fiscal_year_label=fiscal_year_label,
        campus_id=campus_id,
        allowed_campus_ids=allowed_campus_ids,
        fx_rate_override=fx_rate_override,
    )
    fy_label = fiscal_year_label or loaded["context"]["fiscal_year_label"]
    fx_rate = _q4(_to_decimal(loaded["fx_rate_to_usd"], Decimal("530.0000")))
    base_currency = loaded["base_currency"]
    items = [] if template_only else loaded["items"]

    # Load CapEx recovery + Shareholders (for PRIVATE) or Appropriations/Grants (for PUBLIC/NON_PROFIT)
    capex_items = []
    shareholders = []
    grants = []
    if not template_only:
        capex_items = (
            await db.execute(
                text(
                    """
                    SELECT item_name_ar, item_name_en, funded_from_capital, funded_from_revenue,
                           total_cost, recovery_years, annual_recovery_target, recovered_to_date, notes
                    FROM founding_capex_recovery_items
                    WHERE fiscal_year_label = :fy
                    ORDER BY created_at ASC
                    """
                ),
                {"fy": fy_label},
            )
        ).mappings().all()
        if policy.equity_module_mode == "SHAREHOLDERS_EQUITY":
            shareholders = (
                await db.execute(
                    text(
                        """
                        SELECT partner_code, partner_name_ar, partner_name_en, role_type,
                               shares_count, capital_amount, currency_code, ownership_pct, status
                        FROM shareholders_equity
                        ORDER BY ownership_pct DESC
                        """
                    )
                )
            ).mappings().all()
        else:
            try:
                grants = (
                    await db.execute(
                        text(
                            """
                            SELECT grant_code, title_ar, title_en, source_entity_ar,
                                   allocated_amount, disbursed_amount, remaining_balance, currency_code, status
                            FROM funding_appropriations_grants
                            ORDER BY created_at DESC
                            """
                        )
                    )
                ).mappings().all()
            except Exception:
                grants = []

    wb = Workbook()
    # Styling tokens
    navy_fill = PatternFill("solid", fgColor="1E3A8A")
    teal_fill = PatternFill("solid", fgColor="0F766E")
    amber_fill = PatternFill("solid", fgColor="B45309")
    slate_fill = PatternFill("solid", fgColor="F1F5F9")
    total_fill = PatternFill("solid", fgColor="E0E7FF")
    surplus_fill = PatternFill("solid", fgColor="DCFCE7")

    title_font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    sub_font = Font(name="Calibri", size=10, bold=True, color="1E293B")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=10, color="0F172A")
    bold_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    thin_side = Side(style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    def _style_banner(ws, sheet_title_ar: str, sheet_title_en: str, col_count: int, fill: PatternFill):
        ws.views.sheetView[0].rightToLeft = True
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=col_count)
        c1 = ws.cell(row=1, column=1, value=f"{tenant_name_ar} ({inst_labels['entity_ar']}) — {sheet_title_ar}")
        c1.font = title_font
        c1.fill = fill
        c1.alignment = Alignment(horizontal="right", vertical="center")
        ws.row_dimensions[1].height = 28

        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=col_count)
        c2 = ws.cell(
            row=2,
            column=1,
            value=f"{tenant_name_en} ({inst_labels['entity_en']}) | {sheet_title_en} | Fiscal Year: {fy_label} | Currency: {base_currency} | FX to USD: {float(fx_rate):,.4f}",
        )
        c2.font = sub_font
        c2.fill = slate_fill
        c2.alignment = Alignment(horizontal="right", vertical="center")
        ws.row_dimensions[2].height = 20

    def _autosize(ws, max_w: int = 34):
        for col in ws.columns:
            col_letter = get_column_letter(col[0].column)
            best = 11
            for cell in col[2:]:
                v = str(cell.value or "")
                best = max(best, min(max_w, len(v) + 4))
            ws.column_dimensions[col_letter].width = best

    # ------------------------------------------------------------------
    # Sheet 1: رأس المال والتأسيس (PRIVATE) OR المخصصات والمنح (PUBLIC / NON_PROFIT)
    # ------------------------------------------------------------------
    ws1 = wb.active
    is_private = policy.equity_module_mode == "SHAREHOLDERS_EQUITY"
    ws1.title = "رأس المال والتأسيس" if is_private else "المخصصات والمنح"
    _style_banner(
        ws1,
        "رأس المال ونفقات التأسيس واستعادة رأس المال" if is_private else "المخصصات والمنح والمشاريع الرأسمالية",
        "Shareholders Equity & Founding CapEx Recovery" if is_private else "Appropriations, Grants & Capital Projects",
        9,
        navy_fill,
    )

    row_ptr = 4
    if is_private:
        ws1.cell(row=row_ptr, column=1, value="أولاً: جدول الشركاء ورأس المال المدفوع (Shareholders Equity)").font = bold_font
        row_ptr += 1
        sh_headers = ["رمز الشريك", "اسم الشريك (عربي)", "Partner Name (EN)", "الصفة", "عدد الأسهم", "المبلغ المدفوع", "العملة", "نسبة الملكية %", "الحالة"]
        for c_idx, h in enumerate(sh_headers, start=1):
            cell = ws1.cell(row=row_ptr, column=c_idx, value=h)
            cell.font = hdr_font
            cell.fill = teal_fill
            cell.border = border
            cell.alignment = Alignment(horizontal="center")
        row_ptr += 1
        for sh in shareholders:
            vals = [
                sh["partner_code"], sh["partner_name_ar"], sh["partner_name_en"], sh["role_type"],
                float(sh["shares_count"] or 0), float(sh["capital_amount"] or 0), sh["currency_code"],
                float(sh["ownership_pct"] or 0), sh["status"],
            ]
            for c_idx, v in enumerate(vals, start=1):
                cell = ws1.cell(row=row_ptr, column=c_idx, value=v)
                cell.font = body_font
                cell.border = border
                if isinstance(v, float):
                    cell.number_format = "#,##0.00"
            row_ptr += 1
        row_ptr += 1
    else:
        ws1.cell(row=row_ptr, column=1, value="أولاً: جدول المخصصات والمنح المعتمدة (Appropriations & Grants)").font = bold_font
        row_ptr += 1
        g_headers = ["الرمز", "عنوان المخصص/المنحة", "Title (EN)", "الجهة الممولة", "المعتمد", "المنصرف", "المتبقي", "العملة", "الحالة"]
        for c_idx, h in enumerate(g_headers, start=1):
            cell = ws1.cell(row=row_ptr, column=c_idx, value=h)
            cell.font = hdr_font
            cell.fill = teal_fill
            cell.border = border
            cell.alignment = Alignment(horizontal="center")
        row_ptr += 1
        for gr in grants:
            vals = [
                gr["grant_code"], gr["title_ar"], gr["title_en"], gr["source_entity_ar"],
                float(gr["allocated_amount"] or 0), float(gr["disbursed_amount"] or 0),
                float(gr["remaining_balance"] or 0), gr["currency_code"], gr["status"],
            ]
            for c_idx, v in enumerate(vals, start=1):
                cell = ws1.cell(row=row_ptr, column=c_idx, value=v)
                cell.font = body_font
                cell.border = border
                if isinstance(v, float):
                    cell.number_format = "#,##0.00"
            row_ptr += 1
        row_ptr += 1

    # Section 2 of Sheet 1: Founding CapEx & Capital Recovery
    ws1.cell(row=row_ptr, column=1, value="ثانياً: نفقات التأسيس واستعادة رأس المال (Founding CapEx Recovery Schedule)").font = bold_font
    row_ptr += 1
    capex_headers = [
        "البند (عربي)",
        "Item Name (EN)",
        "ممول من رأس المال",
        "ممول من الإيرادات",
        "التكلفة الإجمالية",
        "سنوات الاسترداد",
        "الاسترداد السنوي المستهدف",
        "المسترد حتى الآن",
        "ملاحظات",
    ]
    for c_idx, h in enumerate(capex_headers, start=1):
        cell = ws1.cell(row=row_ptr, column=c_idx, value=h)
        cell.font = hdr_font
        cell.fill = amber_fill
        cell.border = border
        cell.alignment = Alignment(horizontal="center")
    row_ptr += 1

    sample_capex = (
        [
            {
                "item_name_ar": "تجهيز المختبرات ومعامل الحاسوب" if policy.institution_type == "COLLEGE_UNIVERSITY" else "تأثيث الفصول والمعامل",
                "item_name_en": "University Labs & IT Setup" if policy.institution_type == "COLLEGE_UNIVERSITY" else "Classrooms & Labs Furnishing",
                "funded_from_capital": 20000000.0,
                "funded_from_revenue": 2500000.0,
                "total_cost": 22500000.0,
                "recovery_years": 5.0,
                "annual_recovery_target": 4500000.0,
                "recovered_to_date": 0.0,
                "notes": "نموذج استرشادي / Sample Row",
            }
        ]
        if template_only
        else capex_items
    )
    for ci in sample_capex:
        vals = [
            ci["item_name_ar"],
            ci["item_name_en"] or "",
            float(ci["funded_from_capital"] or 0),
            float(ci["funded_from_revenue"] or 0),
            float(ci["total_cost"] or 0),
            float(ci["recovery_years"] or 5),
            float(ci["annual_recovery_target"] or 0),
            float(ci["recovered_to_date"] or 0),
            ci["notes"] or "",
        ]
        for c_idx, v in enumerate(vals, start=1):
            cell = ws1.cell(row=row_ptr, column=c_idx, value=v)
            cell.font = body_font
            cell.border = border
            if isinstance(v, float):
                cell.number_format = "#,##0.00"
        row_ptr += 1
    _autosize(ws1)

    # ------------------------------------------------------------------
    # Sheets 2-5: 4 Budget Category Sheets
    # ------------------------------------------------------------------
    sheet_order = (
        ("REVENUE_TUITION", "موازنة الإيرادات", teal_fill),
        ("PROCUREMENT_CAPEX", "موازنة المشتريات", amber_fill),
        ("PAYROLL_WAGES", "موازنة المرتبات والأجور", navy_fill),
        ("OPERATING_EXPENSES", "موازنة المصروفات", navy_fill),
    )

    cat_summary_totals: dict[str, dict[str, Decimal]] = {
        c: {
            "monthly": {str(m): Decimal("0.00") for m in range(1, 13)},
            "actual_monthly": {str(m): Decimal("0.00") for m in range(1, 13)},
            "h1": Decimal("0.00"),
            "h2": Decimal("0.00"),
            "annual": Decimal("0.00"),
            "annual_usd": Decimal("0.00"),
            "actual_annual": Decimal("0.00"),
        }
        for c in BUDGET_CATEGORIES
    }

    for cat_code, sheet_name, hdr_fill in sheet_order:
        ws = wb.create_sheet(title=sheet_name)
        is_rev = cat_code == "REVENUE_TUITION"
        if is_rev:
            headers = [
                "رقم الحساب GL",
                "اسم البند (عربي)",
                "Line Name (EN)",
                inst_labels["program_col_ar"],
                "الفئة/الجنس",
                inst_labels["headcount_col_ar"],
                "نمط الاحتساب",
                *MONTH_LABELS_AR,
                "النصف الأول H1",
                "النصف الثاني H2",
                "الإجمالي السنوي",
                "المعادل بالدولار USD",
            ]
        else:
            headers = [
                "رقم الحساب GL",
                "اسم البند (عربي)",
                "Line Name (EN)",
                *MONTH_LABELS_AR,
                "النصف الأول H1",
                "النصف الثاني H2",
                "الإجمالي السنوي",
                "المعادل بالدولار USD",
            ]

        _style_banner(ws, CATEGORY_META[cat_code]["ar"], CATEGORY_META[cat_code]["en"], len(headers), hdr_fill)
        for c_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=4, column=c_idx, value=h)
            cell.font = hdr_font
            cell.fill = hdr_fill
            cell.border = border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[4].height = 24

        cat_rows = [it for it in items if it["budget_category"] == cat_code]
        if template_only:
            if is_rev:
                cat_rows = [
                    {
                        "gl_code": "4100",
                        "line_name_ar": "إيرادات الساعات المعتمدة — علوم الحاسوب" if policy.institution_type == "COLLEGE_UNIVERSITY" else "الرسوم الدراسية — الصف الأول",
                        "line_name_en": "Credit-Hour Tuition — Computer Science" if policy.institution_type == "COLLEGE_UNIVERSITY" else "Grade 1 Tuition Revenue",
                        "program_grade_code": "CS-BSC" if policy.institution_type == "COLLEGE_UNIVERSITY" else "G1",
                        "gender_segment": "ALL",
                        "planned_headcount": 100,
                        "rate_mode": "PER_STUDENT_MONTHLY",
                        "monthly_amounts_json": {str(m): (40000.0 if m in (1, 2, 3, 4, 5, 9, 10, 11, 12) else 0.0) for m in range(1, 13)},
                        "effective_monthly_amounts": {str(m): (4000000.0 if m in (1, 2, 3, 4, 5, 9, 10, 11, 12) else 0.0) for m in range(1, 13)},
                        "h1_total": 20000000.0,
                        "h2_total": 16000000.0,
                        "annual_total": 36000000.0,
                        "annual_total_usd": float(_q2(Decimal("36000000") / fx_rate)),
                        "actual_monthly": {str(m): 0.0 for m in range(1, 13)},
                        "actual_annual": 0.0,
                    }
                ]
            else:
                sample_ar = {
                    "PROCUREMENT_CAPEX": "تجهيز المختبرات العلمية ومعامل الحاسوب" if policy.institution_type == "COLLEGE_UNIVERSITY" else "توريد الكتب والوسائل التعليمية",
                    "PAYROLL_WAGES": "رواتب أعضاء هيئة التدريس" if policy.institution_type == "COLLEGE_UNIVERSITY" else "رواتب المعلمين والإدارة",
                    "OPERATING_EXPENSES": "إيجار الحرم الجامعي والكهرباء" if policy.institution_type == "COLLEGE_UNIVERSITY" else "إيجار المبنى والكهرباء والمياه",
                }[cat_code]
                sample_en = {
                    "PROCUREMENT_CAPEX": "Labs & IT Equipment Procurement" if policy.institution_type == "COLLEGE_UNIVERSITY" else "Textbooks & Teaching Supplies",
                    "PAYROLL_WAGES": "Faculty & Staff Salaries" if policy.institution_type == "COLLEGE_UNIVERSITY" else "Teachers & Staff Salaries",
                    "OPERATING_EXPENSES": "Campus Rent & Utilities" if policy.institution_type == "COLLEGE_UNIVERSITY" else "Building Rent & Utilities",
                }[cat_code]
                cat_rows = [
                    {
                        "gl_code": CATEGORY_META[cat_code]["default_gl"],
                        "line_name_ar": sample_ar,
                        "line_name_en": sample_en,
                        "monthly_amounts_json": {str(m): 1000000.0 for m in range(1, 13)},
                        "effective_monthly_amounts": {str(m): 1000000.0 for m in range(1, 13)},
                        "h1_total": 6000000.0,
                        "h2_total": 6000000.0,
                        "annual_total": 12000000.0,
                        "annual_total_usd": float(_q2(Decimal("12000000") / fx_rate)),
                        "actual_monthly": {str(m): 0.0 for m in range(1, 13)},
                        "actual_annual": 0.0,
                    }
                ]

        r_idx = 5
        for it in cat_rows:
            # For PER_STUDENT_MONTHLY revenue rows, write the monthly rate in the month cells so re-importing preserves headcount * rate cleanly!
            use_input_rates = is_rev and it.get("rate_mode") == "PER_STUDENT_MONTHLY" and int(it.get("planned_headcount") or 0) > 0
            month_src = it["monthly_amounts_json"] if use_input_rates else it["effective_monthly_amounts"]
            m_vals = [float(month_src.get(str(m), 0.0)) for m in range(1, 13)]

            if is_rev:
                row_vals = [
                    it["gl_code"],
                    it["line_name_ar"],
                    it["line_name_en"],
                    it.get("program_grade_code") or it.get("program_grade_name_ar") or "",
                    it.get("gender_segment") or "ALL",
                    int(it.get("planned_headcount") or 0),
                    it.get("rate_mode") or "DIRECT_AMOUNT",
                    *m_vals,
                    float(it["h1_total"]),
                    float(it["h2_total"]),
                    float(it["annual_total"]),
                    float(it["annual_total_usd"]),
                ]
            else:
                row_vals = [
                    it["gl_code"],
                    it["line_name_ar"],
                    it["line_name_en"],
                    *m_vals,
                    float(it["h1_total"]),
                    float(it["h2_total"]),
                    float(it["annual_total"]),
                    float(it["annual_total_usd"]),
                ]

            for c_idx, v in enumerate(row_vals, start=1):
                cell = ws.cell(row=r_idx, column=c_idx, value=v)
                cell.font = body_font
                cell.border = border
                if isinstance(v, float):
                    cell.number_format = "#,##0.00"
            r_idx += 1

            # Accumulate effective totals for Sheet 6
            csum = cat_summary_totals[cat_code]
            for m in range(1, 13):
                mk = str(m)
                csum["monthly"][mk] += _to_decimal(it["effective_monthly_amounts"].get(mk, 0))
                csum["actual_monthly"][mk] += _to_decimal(it.get("actual_monthly", {}).get(mk, 0))
            csum["h1"] += _to_decimal(it["h1_total"])
            csum["h2"] += _to_decimal(it["h2_total"])
            csum["annual"] += _to_decimal(it["annual_total"])
            csum["annual_usd"] += _to_decimal(it["annual_total_usd"])
            csum["actual_annual"] += _to_decimal(it.get("actual_annual", 0))

        # Totals Footer Row
        prefix_cols = 7 if is_rev else 3
        ws.cell(row=r_idx, column=1, value="الإجمالي / Total").font = bold_font
        for c_idx in range(1, prefix_cols + 1):
            ws.cell(row=r_idx, column=c_idx).fill = total_fill
            ws.cell(row=r_idx, column=c_idx).border = border
        csum = cat_summary_totals[cat_code]
        footer_nums = [
            *[float(_q2(csum["monthly"][str(m)])) for m in range(1, 13)],
            float(_q2(csum["h1"])),
            float(_q2(csum["h2"])),
            float(_q2(csum["annual"])),
            float(_q2(csum["annual_usd"])),
        ]
        for offset, num in enumerate(footer_nums):
            cell = ws.cell(row=r_idx, column=prefix_cols + 1 + offset, value=num)
            cell.font = bold_font
            cell.fill = total_fill
            cell.border = border
            cell.number_format = "#,##0.00"
        _autosize(ws)

    # ------------------------------------------------------------------
    # Sheet 6: ملخص الموازنة التقديرية (Consolidated Summary + Live GL Actuals)
    # ------------------------------------------------------------------
    ws6 = wb.create_sheet(title="ملخص الموازنة التقديرية")
    sum_headers = [
        "بند الموازنة / Budget Section",
        *MONTH_LABELS_AR,
        "النصف الأول H1",
        "النصف الثاني H2",
        "الإجمالي السنوي",
        "المعادل بالدولار USD",
        "الفعلي من الأستاذ العام (Live GL)",
        "الانحراف (Variance)",
    ]
    _style_banner(ws6, "ملخص الموازنة التقديرية مقابل الأداء الفعلي", "Consolidated Master Budget vs. Live GL Actuals", len(sum_headers), navy_fill)
    for c_idx, h in enumerate(sum_headers, start=1):
        cell = ws6.cell(row=4, column=c_idx, value=h)
        cell.font = hdr_font
        cell.fill = navy_fill
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws6.row_dimensions[4].height = 24

    def _write_summary_row(row_num: int, label: str, monthly_d: dict[str, Decimal], h1: Decimal, h2: Decimal, ann: Decimal, ann_usd: Decimal, act: Decimal, fill: PatternFill | None = None, is_bold: bool = False):
        vals = [
            label,
            *[float(_q2(monthly_d[str(m)])) for m in range(1, 13)],
            float(_q2(h1)),
            float(_q2(h2)),
            float(_q2(ann)),
            float(_q2(ann_usd)),
            float(_q2(act)),
            float(_q2(act - ann)),
        ]
        for c_idx, v in enumerate(vals, start=1):
            cell = ws6.cell(row=row_num, column=c_idx, value=v)
            cell.font = bold_font if is_bold else body_font
            if fill is not None:
                cell.fill = fill
            cell.border = border
            if isinstance(v, float):
                cell.number_format = "#,##0.00"

    r6 = 5
    outflow_m = {str(m): Decimal("0.00") for m in range(1, 13)}
    outflow_h1 = Decimal("0.00")
    outflow_h2 = Decimal("0.00")
    outflow_ann = Decimal("0.00")
    outflow_usd = Decimal("0.00")
    outflow_act = Decimal("0.00")

    for idx_num, code in enumerate(("OPERATING_EXPENSES", "PAYROLL_WAGES", "PROCUREMENT_CAPEX"), start=1):
        c = cat_summary_totals[code]
        _write_summary_row(
            r6,
            f"{idx_num}. {CATEGORY_META[code]['ar']}",
            c["monthly"], c["h1"], c["h2"], c["annual"], c["annual_usd"], c["actual_annual"],
        )
        for m in range(1, 13):
            outflow_m[str(m)] += c["monthly"][str(m)]
        outflow_h1 += c["h1"]
        outflow_h2 += c["h2"]
        outflow_ann += c["annual"]
        outflow_usd += c["annual_usd"]
        outflow_act += c["actual_annual"]
        r6 += 1

    _write_summary_row(
        r6,
        "إجمالي النفقات والتدفقات الخارجة (Total Outflows)",
        outflow_m, outflow_h1, outflow_h2, outflow_ann, outflow_usd, outflow_act,
        fill=total_fill, is_bold=True,
    )
    r6 += 1

    rev = cat_summary_totals["REVENUE_TUITION"]
    _write_summary_row(
        r6,
        f"4. {CATEGORY_META['REVENUE_TUITION']['ar']} (Total Inflows)",
        rev["monthly"], rev["h1"], rev["h2"], rev["annual"], rev["annual_usd"], rev["actual_annual"],
        fill=slate_fill, is_bold=True,
    )
    r6 += 1

    surplus_m = {str(m): _q2(rev["monthly"][str(m)] - outflow_m[str(m)]) for m in range(1, 13)}
    surplus_h1 = _q2(rev["h1"] - outflow_h1)
    surplus_h2 = _q2(rev["h2"] - outflow_h2)
    surplus_ann = _q2(rev["annual"] - outflow_ann)
    surplus_usd = _q2(rev["annual_usd"] - outflow_usd)
    surplus_act = _q2(rev["actual_annual"] - outflow_act)

    _write_summary_row(
        r6,
        "صافي الفائض / الأرباح التقديرية (Net Surplus / Profit)",
        surplus_m, surplus_h1, surplus_h2, surplus_ann, surplus_usd, surplus_act,
        fill=surplus_fill, is_bold=True,
    )
    _autosize(ws6)

    buf = io.BytesIO()
    wb.save(buf)
    kind = "template" if template_only else "workbook"
    filename = f"{tenant.slug}_annual_budget_6sheet_{fy_label}_{kind}.xlsx".replace(" ", "_")
    return buf.getvalue(), filename


@budget_workbench_router.get("/budgets/template-xlsx")
async def download_budget_template_xlsx(
    fiscal_year_label: str | None = Query(default=None),
    fx_rate_override: Decimal | None = Query(default=None, gt=Decimal("0")),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.read", "finance.gl.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    raw, filename = await _build_six_sheet_budget_workbook(
        db,
        tenant=tenant,
        fiscal_year_label=fiscal_year_label,
        campus_id=None,
        allowed_campus_ids=None,
        fx_rate_override=fx_rate_override,
        template_only=True,
    )
    return Response(
        content=raw,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@budget_workbench_router.get("/budgets/export-xlsx")
async def export_budget_workbook_xlsx(
    fiscal_year_label: str | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    fx_rate_override: Decimal | None = Query(default=None, gt=Decimal("0")),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.read", "finance.gl.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    raw, filename = await _build_six_sheet_budget_workbook(
        db,
        tenant=tenant,
        fiscal_year_label=fiscal_year_label,
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        fx_rate_override=fx_rate_override,
        template_only=False,
    )
    return Response(
        content=raw,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@budget_workbench_router.get("/budgets/export-csv")
async def export_budget_csv(
    fiscal_year_label: str | None = Query(default=None),
    budget_category: str | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    fx_rate_override: Decimal | None = Query(default=None, gt=Decimal("0")),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.read", "finance.gl.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    loaded = await _load_enriched_budget_lines(
        db,
        tenant=tenant,
        fiscal_year_label=fiscal_year_label,
        budget_category=budget_category,
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        fx_rate_override=fx_rate_override,
    )
    fy_label = fiscal_year_label or loaded["context"]["fiscal_year_label"]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "fiscal_year_label",
            "budget_category",
            "gl_code",
            "line_name_ar",
            "line_name_en",
            "program_grade_code",
            "gender_segment",
            "planned_headcount",
            "rate_mode",
            *[f"m{m}" for m in range(1, 13)],
            "h1_total",
            "h2_total",
            "annual_total",
            "currency_code",
            "fx_rate_to_usd",
            "annual_total_usd",
            "actual_annual",
            "variance_amount",
            "utilization_percent",
            "status",
        ]
    )
    for it in loaded["items"]:
        writer.writerow(
            [
                it["fiscal_year_label"],
                it["budget_category"],
                it["gl_code"],
                it["line_name_ar"],
                it["line_name_en"],
                it["program_grade_code"] or "",
                it["gender_segment"],
                it["planned_headcount"] if it["planned_headcount"] is not None else "",
                it["rate_mode"],
                *[it["monthly_amounts_json"].get(str(m), 0) for m in range(1, 13)],
                it["h1_total"],
                it["h2_total"],
                it["annual_total"],
                it["currency_code"],
                it["fx_rate_to_usd"],
                it["annual_total_usd"],
                it["actual_annual"],
                it["variance_amount"],
                it["utilization_percent"],
                it["status"],
            ]
        )
    csv_bytes = ("\ufeff" + out.getvalue()).encode("utf-8")
    filename = f"{tenant.slug}_annual_budget_{fy_label}.csv".replace(" ", "_")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ------------------------------------------------------------------
# 4. Multi-Sheet `.xlsx` & Flat `.csv` Import (Dry-Run or Upsert)
# ------------------------------------------------------------------
def _detect_sheet_category(sheet_title: str) -> str | None:
    t = (sheet_title or "").strip().lower()
    if "إيراد" in t or "revenue" in t or "tuition" in t:
        return "REVENUE_TUITION"
    if "مشتري" in t or "أصول" in t or "procurement" in t or "capex" in t:
        return "PROCUREMENT_CAPEX"
    if "مرتب" in t or "أجور" in t or "رواتب" in t or "payroll" in t or "wage" in t:
        return "PAYROLL_WAGES"
    if "مصروف" in t or "تشغيل" in t or "operating" in t or "expense" in t:
        return "OPERATING_EXPENSES"
    return None


def _is_capex_recovery_sheet(sheet_title: str) -> bool:
    t = (sheet_title or "").strip().lower()
    return "تأسيس" in t or "رأس المال" in t or "مخصص" in t or "capex" in t or "recovery" in t


def _parse_budget_xlsx(raw_bytes: bytes, *, default_fy: str, default_cur: str, default_fx: Decimal) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    wb = load_workbook(io.BytesIO(raw_bytes), data_only=True)
    parsed_lines: list[dict[str, Any]] = []
    parsed_capex: list[dict[str, Any]] = []
    warnings: list[str] = []

    for ws in wb.worksheets:
        title = ws.title.strip()
        if "ملخص" in title.lower() or "summary" in title.lower():
            continue

        if _is_capex_recovery_sheet(title):
            # Find header row for Founding CapEx Recovery section
            hdr_row_idx = None
            headers: list[str] = []
            for r_i, row in enumerate(ws.iter_rows(values_only=True), start=1):
                cells = [str(c or "").strip() for c in row]
                if any("ممول من رأس المال" in c or "funded_from_capital" in c.lower() for c in cells):
                    hdr_row_idx = r_i
                    headers = cells
                    break
            if hdr_row_idx is not None:
                for row in ws.iter_rows(min_row=hdr_row_idx + 1, values_only=True):
                    if not row or all(c is None or str(c).strip() == "" for c in row):
                        continue
                    name_ar = str(row[0] or "").strip()
                    if not name_ar or name_ar.startswith("الإجمالي") or name_ar.lower().startswith("total"):
                        continue
                    name_en = str(row[1] or "").strip() if len(row) > 1 else ""
                    f_cap = float(_q2(_to_decimal(row[2] if len(row) > 2 else 0)))
                    f_rev = float(_q2(_to_decimal(row[3] if len(row) > 3 else 0)))
                    rec_yrs = float(_q2(_to_decimal(row[5] if len(row) > 5 else 5, Decimal("5.00"))))
                    if rec_yrs <= 0:
                        rec_yrs = 5.0
                    rec_to_date = float(_q2(_to_decimal(row[7] if len(row) > 7 else 0)))
                    notes = str(row[8] or "").strip() if len(row) > 8 else ""
                    parsed_capex.append(
                        {
                            "fiscal_year_label": default_fy,
                            "item_name_ar": name_ar,
                            "item_name_en": name_en or name_ar,
                            "funded_from_capital": f_cap,
                            "funded_from_revenue": f_rev,
                            "recovery_years": rec_yrs,
                            "recovered_to_date": rec_to_date,
                            "notes": notes or None,
                        }
                    )
            continue

        cat = _detect_sheet_category(title)
        if not cat:
            continue

        # Locate header row containing يناير or Jan or m1
        hdr_row_idx = None
        col_map: dict[str, int] = {}
        for r_i, row in enumerate(ws.iter_rows(values_only=True), start=1):
            cells = [str(c or "").strip() for c in row]
            if any(c in ("يناير", "Jan", "m1", "M1") for c in cells):
                hdr_row_idx = r_i
                for c_i, h in enumerate(cells):
                    hl = h.lower()
                    if "gl" in hl or "رقم الحساب" in h:
                        col_map["gl_code"] = c_i
                    elif "اسم البند" in h or "line_name_ar" in hl:
                        col_map["line_name_ar"] = c_i
                    elif "line name" in hl or "line_name_en" in hl:
                        col_map["line_name_en"] = c_i
                    elif "التخصص" in h or "الصف" in h or "البرنامج" in h or "program" in hl or "grade" in hl:
                        col_map["program_grade_code"] = c_i
                    elif "الجنس" in h or "gender" in hl:
                        col_map["gender_segment"] = c_i
                    elif "عدد الطلاب" in h or "عدد المتدربين" in h or "عدد الأطفال" in h or "headcount" in hl:
                        col_map["planned_headcount"] = c_i
                    elif "نمط" in h or "rate_mode" in hl:
                        col_map["rate_mode"] = c_i
                    else:
                        for m_num in range(1, 13):
                            if h == MONTH_LABELS_AR[m_num - 1] or hl in (MONTH_LABELS_EN[m_num - 1].lower(), f"m{m_num}"):
                                col_map[f"m{m_num}"] = c_i
                break

        if hdr_row_idx is None:
            warnings.append(f"Skipped sheet '{title}': no month header row found.")
            continue

        for row in ws.iter_rows(min_row=hdr_row_idx + 1, values_only=True):
            if not row or all(c is None or str(c).strip() == "" for c in row):
                continue
            first_cell = str(row[0] or "").strip()
            if first_cell.startswith("الإجمالي") or first_cell.lower().startswith("total"):
                continue

            gl_code = str(row[col_map["gl_code"]] or "").strip() if "gl_code" in col_map and col_map["gl_code"] < len(row) else ""
            name_ar = str(row[col_map["line_name_ar"]] or "").strip() if "line_name_ar" in col_map and col_map["line_name_ar"] < len(row) else ""
            name_en = str(row[col_map["line_name_en"]] or "").strip() if "line_name_en" in col_map and col_map["line_name_en"] < len(row) else ""
            if not name_ar and not name_en:
                continue
            if not name_ar:
                name_ar = name_en
            if not name_en:
                name_en = name_ar

            pg_code = str(row[col_map["program_grade_code"]] or "").strip() if "program_grade_code" in col_map and col_map["program_grade_code"] < len(row) else ""
            gseg = str(row[col_map["gender_segment"]] or "ALL").strip().upper() if "gender_segment" in col_map and col_map["gender_segment"] < len(row) else "ALL"
            if gseg not in ("ALL", "MALE", "FEMALE"):
                gseg = "ALL"

            hc_val = None
            if "planned_headcount" in col_map and col_map["planned_headcount"] < len(row):
                raw_hc = row[col_map["planned_headcount"]]
                if raw_hc is not None and str(raw_hc).strip() != "":
                    hc_val = max(0, int(_to_decimal(raw_hc)))

            rmode = "DIRECT_AMOUNT"
            if "rate_mode" in col_map and col_map["rate_mode"] < len(row):
                raw_rm = str(row[col_map["rate_mode"]] or "").strip().upper()
                if raw_rm in ("DIRECT_AMOUNT", "PER_STUDENT_MONTHLY"):
                    rmode = raw_rm
            elif cat == "REVENUE_TUITION" and hc_val and hc_val > 0:
                rmode = "PER_STUDENT_MONTHLY"

            monthly: dict[str, float] = {}
            for m_num in range(1, 13):
                c_i = col_map.get(f"m{m_num}")
                v = row[c_i] if (c_i is not None and c_i < len(row)) else 0
                monthly[str(m_num)] = float(_q2(max(Decimal("0.00"), _to_decimal(v))))

            parsed_lines.append(
                {
                    "fiscal_year_label": default_fy,
                    "budget_category": cat,
                    "gl_code": gl_code or CATEGORY_META[cat]["default_gl"],
                    "line_name_ar": name_ar,
                    "line_name_en": name_en,
                    "program_grade_code": pg_code or None,
                    "gender_segment": gseg,
                    "planned_headcount": hc_val,
                    "rate_mode": rmode,
                    "monthly_amounts_json": monthly,
                    "currency_code": default_cur,
                    "fx_rate_to_usd": float(default_fx),
                }
            )

    return parsed_lines, parsed_capex, warnings


def _parse_budget_csv(raw_bytes: bytes, *, default_fy: str, default_cur: str, default_fx: Decimal) -> tuple[list[dict[str, Any]], list[str]]:
    text_data = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text_data))
    parsed_lines: list[dict[str, Any]] = []
    warnings: list[str] = []
    for idx, raw_row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw_row.items()}
        name_ar = row.get("line_name_ar") or row.get("اسم البند (عربي)") or row.get("line_description_ar") or row.get("line_name_en") or ""
        name_en = row.get("line_name_en") or row.get("line name (en)") or row.get("line_description_en") or name_ar
        if not name_ar:
            continue
        gl_code = row.get("gl_code") or row.get("account_code") or ""
        raw_cat = (row.get("budget_category") or row.get("category") or "").upper()
        cat = _infer_budget_category(raw_cat if raw_cat in CATEGORY_META else None, gl_code, None, raw_cat)
        fy = row.get("fiscal_year_label") or default_fy
        cur = (row.get("currency_code") or default_cur).upper()
        fx = _q4(_to_decimal(row.get("fx_rate_to_usd"), default_fx))
        gseg = (row.get("gender_segment") or "ALL").upper()
        if gseg not in ("ALL", "MALE", "FEMALE"):
            gseg = "ALL"
        hc = int(_to_decimal(row.get("planned_headcount"))) if row.get("planned_headcount") else None
        rmode = (row.get("rate_mode") or "DIRECT_AMOUNT").upper()
        if rmode not in ("DIRECT_AMOUNT", "PER_STUDENT_MONTHLY"):
            rmode = "DIRECT_AMOUNT"

        monthly: dict[str, float] = {}
        for m in range(1, 13):
            v = row.get(f"m{m}") or row.get(str(m)) or row.get(MONTH_LABELS_AR[m - 1].lower()) or row.get(MONTH_LABELS_EN[m - 1].lower()) or "0"
            monthly[str(m)] = float(_q2(max(Decimal("0.00"), _to_decimal(v))))

        if sum(monthly.values()) == 0 and row.get("annual_total"):
            monthly["1"] = float(_q2(_to_decimal(row.get("annual_total"))))

        parsed_lines.append(
            {
                "fiscal_year_label": fy,
                "budget_category": cat,
                "gl_code": gl_code or CATEGORY_META[cat]["default_gl"],
                "line_name_ar": name_ar,
                "line_name_en": name_en,
                "program_grade_code": row.get("program_grade_code") or None,
                "gender_segment": gseg,
                "planned_headcount": hc,
                "rate_mode": rmode,
                "monthly_amounts_json": monthly,
                "currency_code": cur,
                "fx_rate_to_usd": float(fx),
            }
        )
    return parsed_lines, warnings


@budget_workbench_router.post("/budgets/import-xlsx")
async def import_budget_workbook_or_csv(
    file: UploadFile = File(...),
    dry_run: bool = Form(default=False),
    fiscal_year_label: str | None = Form(default=None),
    campus_id: UUID | None = Form(default=None),
    fx_rate_to_usd: float = Form(default=530.0),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.write", "finance.gl.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Parses 6-sheet `.xlsx` OR flat `.csv` budget uploads with dry-run preview or idempotent upsert."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    eff_campus_id, _ = resolve_campus_scope(current_user, campus_id)
    ctx = await _resolve_default_context(db, campus_id=eff_campus_id, fiscal_year_label=fiscal_year_label)
    default_fy = ctx["fiscal_year_label"]
    default_cur = (tenant.currency_code or "YER").upper()
    default_fx = _q4(_to_decimal(fx_rate_to_usd, Decimal("530.0000")))

    fname = (file.filename or "").lower()
    is_xlsx = fname.endswith(".xlsx") or raw[:2] == b"PK"

    try:
        if is_xlsx:
            parsed_lines, parsed_capex, warnings = _parse_budget_xlsx(
                raw, default_fy=default_fy, default_cur=default_cur, default_fx=default_fx
            )
        else:
            parsed_lines, warnings = _parse_budget_csv(
                raw, default_fy=default_fy, default_cur=default_cur, default_fx=default_fx
            )
            parsed_capex = []
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Failed to parse budget file: {exc}") from exc

    # Enrich preview calculations
    preview_lines: list[dict[str, Any]] = []
    for pl in parsed_lines:
        calc = compute_budget_line_math(
            monthly_raw=pl["monthly_amounts_json"],
            budget_category=pl["budget_category"],
            rate_mode=pl["rate_mode"],
            planned_headcount=pl["planned_headcount"],
            currency_code=pl["currency_code"],
            fx_rate_to_usd=_to_decimal(pl["fx_rate_to_usd"], default_fx),
        )
        preview_lines.append(
            {
                **pl,
                "h1_total": float(calc["h1_total"]),
                "h2_total": float(calc["h2_total"]),
                "annual_total": float(calc["annual_total"]),
                "annual_total_usd": float(calc["annual_total_usd"]),
            }
        )

    if dry_run:
        return {
            "status": "dry_run_preview",
            "file_name": file.filename,
            "file_format": "XLSX" if is_xlsx else "CSV",
            "fiscal_year_label": default_fy,
            "budget_lines_count": len(preview_lines),
            "capex_items_count": len(parsed_capex),
            "warnings": warnings,
            "budget_lines": preview_lines[:200],
            "capex_items": parsed_capex[:100],
        }

    # Pre-fetch program_grade lookup map (code or name_ar -> id)
    pg_map: dict[str, str] = {}
    pg_rows = (await db.execute(text("SELECT id::text AS id, code, name_ar, name_en FROM programs_or_grades"))).mappings().all()
    for p in pg_rows:
        if p["code"]:
            pg_map[str(p["code"]).strip().upper()] = p["id"]
        if p["name_ar"]:
            pg_map[str(p["name_ar"]).strip()] = p["id"]

    created_lines = 0
    updated_lines = 0
    for pl in parsed_lines:
        gl_id, resolved_gl = await _resolve_gl_account(
            db, gl_code=pl["gl_code"], budget_category=pl["budget_category"]
        )
        pg_key = (pl.get("program_grade_code") or "").strip()
        pg_id = pg_map.get(pg_key.upper()) or pg_map.get(pg_key)
        fx_row = _q4(_to_decimal(pl["fx_rate_to_usd"], default_fx))
        calc = compute_budget_line_math(
            monthly_raw=pl["monthly_amounts_json"],
            budget_category=pl["budget_category"],
            rate_mode=pl["rate_mode"],
            planned_headcount=pl["planned_headcount"],
            currency_code=pl["currency_code"],
            fx_rate_to_usd=fx_row,
        )
        cost_class = CATEGORY_META[pl["budget_category"]]["cost_class"]

        existing_id = (
            await db.execute(
                text(
                    """
                    SELECT id::text FROM budget_lines
                    WHERE fiscal_year_label = :fy
                      AND budget_category = :bcat
                      AND line_name_ar = :nar
                    LIMIT 1
                    """
                ),
                {"fy": pl["fiscal_year_label"], "bcat": pl["budget_category"], "nar": pl["line_name_ar"]},
            )
        ).scalar_one_or_none()

        if existing_id:
            await db.execute(
                text(
                    """
                    UPDATE budget_lines
                    SET gl_account_id = CAST(:gl_id AS uuid),
                        gl_code = :gl_code,
                        line_name_en = :nen,
                        line_description_ar = :dar,
                        line_description_en = :den,
                        program_grade_id = COALESCE(CAST(:pg_id AS uuid), program_grade_id),
                        gender_segment = :gseg,
                        gender_scope = :gseg,
                        planned_headcount = :hc,
                        monthly_amounts_json = CAST(:mjson AS jsonb),
                        rate_mode = :rmode,
                        h1_total = :h1,
                        h2_total = :h2,
                        annual_total = :ann,
                        planned_amount = :ann,
                        base_currency_amount = :ann,
                        currency_code = :cur,
                        fx_rate_used = :fx,
                        fx_rate_to_usd = :fx,
                        annual_total_usd = :ann_usd,
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "id": existing_id,
                    "gl_id": gl_id,
                    "gl_code": resolved_gl,
                    "nen": pl["line_name_en"],
                    "dar": pl["line_name_ar"][:200],
                    "den": pl["line_name_en"][:200],
                    "pg_id": pg_id,
                    "gseg": pl["gender_segment"],
                    "hc": pl["planned_headcount"],
                    "mjson": json.dumps(calc["input_monthly_float"]),
                    "rmode": pl["rate_mode"],
                    "h1": calc["h1_total"],
                    "h2": calc["h2_total"],
                    "ann": calc["annual_total"],
                    "cur": pl["currency_code"],
                    "fx": calc["fx_rate_to_usd"],
                    "ann_usd": calc["annual_total_usd"],
                },
            )
            updated_lines += 1
        else:
            await db.execute(
                text(
                    """
                    INSERT INTO budget_lines (
                        academic_year_id, campus_id, gl_account_id, gl_code,
                        category, budget_category, cost_class, period_half, month_num,
                        fiscal_year_label, line_name_ar, line_name_en,
                        line_description_ar, line_description_en,
                        program_grade_id, gender_segment, gender_scope,
                        planned_headcount, monthly_amounts_json, rate_mode,
                        h1_total, h2_total, annual_total, planned_amount, base_currency_amount,
                        encumbered_amount, currency_code, fx_rate_used, fx_rate_to_usd, annual_total_usd
                    )
                    VALUES (
                        CAST(:ay_id AS uuid), CAST(:cid AS uuid), CAST(:gl_id AS uuid), :gl_code,
                        :legacy_cat, :bcat, :cc, 'ANNUAL', 1,
                        :fy, :nar, :nen,
                        :dar, :den,
                        CAST(:pg_id AS uuid), :gseg, :gseg,
                        :hc, CAST(:mjson AS jsonb), :rmode,
                        :h1, :h2, :ann, :ann, :ann,
                        0.00, :cur, :fx, :fx, :ann_usd
                    )
                    """
                ),
                {
                    "ay_id": ctx["academic_year_id"],
                    "cid": ctx["campus_id"],
                    "gl_id": gl_id,
                    "gl_code": resolved_gl,
                    "legacy_cat": "TUITION_REVENUE" if pl["budget_category"] == "REVENUE_TUITION" else pl["budget_category"],
                    "bcat": pl["budget_category"],
                    "cc": cost_class,
                    "fy": pl["fiscal_year_label"],
                    "nar": pl["line_name_ar"],
                    "nen": pl["line_name_en"],
                    "dar": pl["line_name_ar"][:200],
                    "den": pl["line_name_en"][:200],
                    "pg_id": pg_id,
                    "gseg": pl["gender_segment"],
                    "hc": pl["planned_headcount"],
                    "mjson": json.dumps(calc["input_monthly_float"]),
                    "rmode": pl["rate_mode"],
                    "h1": calc["h1_total"],
                    "h2": calc["h2_total"],
                    "ann": calc["annual_total"],
                    "cur": pl["currency_code"],
                    "fx": calc["fx_rate_to_usd"],
                    "ann_usd": calc["annual_total_usd"],
                },
            )
            created_lines += 1

    created_capex = 0
    updated_capex = 0
    for ci in parsed_capex:
        f_cap = _q2(_to_decimal(ci["funded_from_capital"]))
        f_rev = _q2(_to_decimal(ci["funded_from_revenue"]))
        t_cost = _q2(f_cap + f_rev)
        r_yrs = _q2(_to_decimal(ci["recovery_years"], Decimal("5.00")))
        ann_rec = _q2(t_cost / r_yrs) if r_yrs > Decimal("0") else Decimal("0.00")
        rec_td = _q2(_to_decimal(ci["recovered_to_date"]))

        existing_c = (
            await db.execute(
                text(
                    """
                    SELECT id::text FROM founding_capex_recovery_items
                    WHERE fiscal_year_label = :fy AND item_name_ar = :nar
                    LIMIT 1
                    """
                ),
                {"fy": ci["fiscal_year_label"], "nar": ci["item_name_ar"]},
            )
        ).scalar_one_or_none()
        if existing_c:
            await db.execute(
                text(
                    """
                    UPDATE founding_capex_recovery_items
                    SET item_name_en = :nen,
                        funded_from_capital = :fcap,
                        funded_from_revenue = :frev,
                        total_cost = :tcost,
                        recovery_years = :ryrs,
                        annual_recovery_target = :annrec,
                        recovered_to_date = :rectd,
                        notes = :notes,
                        updated_at = NOW()
                    WHERE id = CAST(:id AS uuid)
                    """
                ),
                {
                    "id": existing_c,
                    "nen": ci["item_name_en"],
                    "fcap": f_cap,
                    "frev": f_rev,
                    "tcost": t_cost,
                    "ryrs": r_yrs,
                    "annrec": ann_rec,
                    "rectd": rec_td,
                    "notes": ci["notes"],
                },
            )
            updated_capex += 1
        else:
            await db.execute(
                text(
                    """
                    INSERT INTO founding_capex_recovery_items (
                        campus_id, fiscal_year_label, item_name_ar, item_name_en,
                        funded_from_capital, funded_from_revenue, total_cost,
                        recovery_years, annual_recovery_target, recovered_to_date, notes
                    )
                    VALUES (
                        CAST(:cid AS uuid), :fy, :nar, :nen,
                        :fcap, :frev, :tcost,
                        :ryrs, :annrec, :rectd, :notes
                    )
                    """
                ),
                {
                    "cid": ctx["campus_id"],
                    "fy": ci["fiscal_year_label"],
                    "nar": ci["item_name_ar"],
                    "nen": ci["item_name_en"],
                    "fcap": f_cap,
                    "frev": f_rev,
                    "tcost": t_cost,
                    "ryrs": r_yrs,
                    "annrec": ann_rec,
                    "rectd": rec_td,
                    "notes": ci["notes"],
                },
            )
            created_capex += 1

    await db.commit()
    return {
        "status": "committed",
        "file_name": file.filename,
        "file_format": "XLSX" if is_xlsx else "CSV",
        "fiscal_year_label": default_fy,
        "created_lines": created_lines,
        "updated_lines": updated_lines,
        "created_capex": created_capex,
        "updated_capex": updated_capex,
        "warnings": warnings,
    }


# ------------------------------------------------------------------
# 5. Executive Bilingual WeasyPrint PDF Variance Report
# ------------------------------------------------------------------
@budget_workbench_router.get("/budgets/report-pdf")
async def export_budget_variance_pdf(
    fiscal_year_label: str | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    locale: str = Query(default="ar"),
    fx_rate_override: Decimal | None = Query(default=None, gt=Decimal("0")),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.read", "finance.gl.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Generates WeasyPrint bilingual executive Budget vs. Actual PDF with QR code & institution-adapted signatories."""
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    summary = await get_consolidated_budget_summary(
        fiscal_year_label=fiscal_year_label,
        campus_id=campus_id,
        fx_rate_override=fx_rate_override,
        tenant=tenant,
        current_user=current_user,
        db=db,
    )
    loaded = await _load_enriched_budget_lines(
        db,
        tenant=tenant,
        fiscal_year_label=summary["fiscal_year_label"],
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        fx_rate_override=fx_rate_override,
    )

    is_ar = not (locale or "ar").lower().startswith("en")
    cur = summary["base_currency"]
    fx = summary["fx_rate_to_usd"]
    inst_lbl = _institution_workbook_labels(tenant.institution_type)
    pdf_lbl = _pdf_institution_labels(tenant.institution_type)

    def _f(v: Any) -> str:
        return f"{float(v or 0):,.2f}"

    summary_cards = [
        {
            "label": "إجمالي موازنة الإيرادات" if is_ar else "Total Budgeted Revenue",
            "value": f"{_f(summary['total_inflows']['annual_total'])} {cur}",
            "sub": f"USD {_f(summary['total_inflows']['annual_total_usd'])}",
        },
        {
            "label": "إجمالي النفقات والمشتريات" if is_ar else "Total Budgeted Outflows",
            "value": f"{_f(summary['total_outflows']['annual_total'])} {cur}",
            "sub": f"USD {_f(summary['total_outflows']['annual_total_usd'])}",
        },
        {
            "label": "صافي الفائض التقديري" if is_ar else "Projected Net Surplus",
            "value": f"{_f(summary['net_surplus']['annual_total'])} {cur}",
            "sub": f"USD {_f(summary['net_surplus']['annual_total_usd'])}",
        },
        {
            "label": "الفعلي (الأستاذ العام)" if is_ar else "Live GL Actual Net",
            "value": f"{_f(summary['net_surplus']['actual_annual'])} {cur}",
            "sub": f"Alerts: {summary['alert_counts']['total']}",
        },
    ]

    # Consolidated matrix table
    table_columns = (
        ["الفئة / البند", "النصف الأول H1", "النصف الثاني H2", "السنوي المقدر", "المعادل USD", "الفعلي GL", "الانحراف", "الإنجاز %"]
        if is_ar
        else ["Budget Category", "H1 Planned", "H2 Planned", "Annual Planned", "USD Equiv.", "Live GL Actual", "Variance", "Util %"]
    )
    table_rows: list[list[str]] = []
    for code in ("REVENUE_TUITION", "PAYROLL_WAGES", "PROCUREMENT_CAPEX", "OPERATING_EXPENSES"):
        c = summary["categories"][code]
        table_rows.append(
            [
                c["label_ar"] if is_ar else c["label_en"],
                _f(c["h1_total"]),
                _f(c["h2_total"]),
                _f(c["annual_total"]),
                _f(c["annual_total_usd"]),
                _f(c["actual_annual"]),
                _f(c["variance_amount"]),
                f"{c['utilization_percent']:.1f}%",
            ]
        )
    table_rows.append(
        [
            "إجمالي النفقات (Outflows)" if is_ar else "Total Outflows",
            _f(summary["total_outflows"]["h1_total"]),
            _f(summary["total_outflows"]["h2_total"]),
            _f(summary["total_outflows"]["annual_total"]),
            _f(summary["total_outflows"]["annual_total_usd"]),
            _f(summary["total_outflows"]["actual_annual"]),
            _f(summary["total_outflows"]["variance_amount"]),
            f"{summary['total_outflows']['utilization_percent']:.1f}%",
        ]
    )
    table_rows.append(
        [
            "صافي الفائض / الأرباح (Net Surplus)" if is_ar else "Projected Net Surplus",
            _f(summary["net_surplus"]["h1_total"]),
            _f(summary["net_surplus"]["h2_total"]),
            _f(summary["net_surplus"]["annual_total"]),
            _f(summary["net_surplus"]["annual_total_usd"]),
            _f(summary["net_surplus"]["actual_annual"]),
            _f(summary["net_surplus"]["actual_annual"] - summary["net_surplus"]["annual_total"]),
            "—",
        ]
    )

    # Detailed line breakdown HTML
    line_rows_html = []
    for it in loaded["items"][:60]:
        badge_cls = (
            "color:#b91c1c;font-weight:700"
            if it["status"] == "OVER_BUDGET"
            else ("color:#b45309;font-weight:700" if it["status"] == "NEAR_LIMIT_85" else "color:#047857;font-weight:700")
        )
        name_txt = html.escape(str(it["line_name_ar"] if is_ar else it["line_name_en"]))
        line_rows_html.append(
            f"<tr>"
            f"<td style='font-family:monospace'>{html.escape(str(it['gl_code']))}</td>"
            f"<td>{name_txt}</td>"
            f"<td>{_f(it['h1_total'])}</td>"
            f"<td>{_f(it['h2_total'])}</td>"
            f"<td><b>{_f(it['annual_total'])}</b></td>"
            f"<td>{_f(it['actual_annual'])}</td>"
            f"<td style='{badge_cls}'>{it['utilization_percent']:.1f}% ({it['status']})</td>"
            f"</tr>"
        )

    capex_html = ""
    if summary["capex_recovery_summary"]["item_count"] > 0:
        cr = summary["capex_recovery_summary"]
        capex_title = (
            "ملخص نفقات التأسيس واستعادة رأس المال"
            if is_ar
            else "Founding CapEx & Capital Recovery Summary"
        )
        capex_html = (
            f"<div style='margin-top:12pt;padding:8pt;border:1px solid #cbd5e1;border-radius:6pt;background:#f8fafc;'>"
            f"<div style='font-weight:700;margin-bottom:4pt;'>{capex_title}</div>"
            f"<div style='font-size:8.5pt;'>"
            f"Total Cost: <b>{_f(cr['total_cost'])} {cur}</b> (USD {_f(cr['total_cost_usd'])}) &nbsp;|&nbsp; "
            f"Annual Recovery Target: <b>{_f(cr['annual_recovery_target'])} {cur}</b> &nbsp;|&nbsp; "
            f"Recovered: <b>{_f(cr['recovered_to_date'])} {cur}</b> ({cr['recovery_pct']:.1f}%)"
            f"</div></div>"
        )

    detail_title = "تفصيل بنود الموازنة مقابل الفعلي من الأستاذ العام" if is_ar else "Detailed Budget Lines vs. Live GL Actuals"
    body_html = f"""
    <h3 style="margin-top:12pt;margin-bottom:6pt;font-size:10.5pt;color:#1e3a8a;">{detail_title}</h3>
    <table style="width:100%;border-collapse:collapse;font-size:8pt;">
      <thead>
        <tr style="background:#f1f5f9;">
          <th style="border:1px solid #cbd5e1;padding:4pt;">GL</th>
          <th style="border:1px solid #cbd5e1;padding:4pt;">{'البند' if is_ar else 'Budget Line'}</th>
          <th style="border:1px solid #cbd5e1;padding:4pt;">H1</th>
          <th style="border:1px solid #cbd5e1;padding:4pt;">H2</th>
          <th style="border:1px solid #cbd5e1;padding:4pt;">{'السنوي' if is_ar else 'Annual'}</th>
          <th style="border:1px solid #cbd5e1;padding:4pt;">{'الفعلي' if is_ar else 'Actual'}</th>
          <th style="border:1px solid #cbd5e1;padding:4pt;">{'الحالة' if is_ar else 'Status'}</th>
        </tr>
      </thead>
      <tbody>
        {''.join(line_rows_html) if line_rows_html else '<tr><td colspan="7" style="text-align:center;padding:8pt;">—</td></tr>'}
      </tbody>
    </table>
    {capex_html}
    """

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="BUDGET_VARIANCE_REPORT",
        title_ar=f"تقرير الموازنة التقديرية الشاملة مقابل الأداء الفعلي — {inst_lbl['entity_ar']}",
        title_en=f"Comprehensive Annual Budget vs. Actual Report — {inst_lbl['entity_en']}",
        subtitle_ar=f"السنة المالية: {summary['fiscal_year_label']} | العملة: {cur} | سعر الصرف (USD): {fx:,.4f} | الاعتماد: {pdf_lbl['principal_title_ar']}",
        subtitle_en=f"Fiscal Year: {summary['fiscal_year_label']} | Currency: {cur} | FX to USD: {fx:,.4f} | Approver: {pdf_lbl['principal_title_en']}",
        document_no=f"BDG-{summary['fiscal_year_label']}",
        locale=locale,
        campus_id=str(eff_campus_id) if eff_campus_id else None,
        summary_cards=summary_cards,
        table_columns=table_columns,
        table_rows=table_rows,
        body_html=body_html,
        landscape=True,
        include_signatures=True,
        show_accountant_signature=True,
        record_verification=True,
        created_by=str(current_user.user_id),
        metadata={
            "fiscal_year_label": summary["fiscal_year_label"],
            "institution_type": summary["institution_type"],
            "fx_rate_to_usd": fx,
        },
    )

    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{rendered.filename}"',
            "X-Document-SHA256": rendered.sha256_hash,
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


# ------------------------------------------------------------------
# 6. Budget Lines CRUD + Live GL Drill-Down
# ------------------------------------------------------------------
@budget_workbench_router.get("/budgets")
async def list_budget_lines(
    fiscal_year_label: str | None = Query(default=None),
    budget_category: str | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None),
    fx_rate_override: Decimal | None = Query(default=None, gt=Decimal("0")),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.read", "finance.gl.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    loaded = await _load_enriched_budget_lines(
        db,
        tenant=tenant,
        fiscal_year_label=fiscal_year_label,
        budget_category=budget_category,
        campus_id=eff_campus_id,
        allowed_campus_ids=allowed_campus_ids,
        search=search,
        fx_rate_override=fx_rate_override,
    )
    return {
        "fiscal_year_label": fiscal_year_label or loaded["context"]["fiscal_year_label"],
        "base_currency": loaded["base_currency"],
        "fx_rate_to_usd": loaded["fx_rate_to_usd"],
        "total_count": len(loaded["items"]),
        "items": loaded["items"],
    }


@budget_workbench_router.post("/budgets", status_code=status.HTTP_201_CREATED)
async def create_budget_line_v2(
    payload: BudgetLineCreateSchema,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.write", "finance.gl.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus_id, _ = resolve_campus_scope(current_user, payload.campus_id)
    ctx = await _resolve_default_context(
        db,
        campus_id=eff_campus_id,
        academic_year_id=payload.academic_year_id,
        fiscal_year_label=payload.fiscal_year_label,
    )
    if not ctx["academic_year_id"] or not ctx["campus_id"]:
        raise HTTPException(status_code=400, detail="Academic year and campus are required.")

    bcat = _infer_budget_category(payload.budget_category, payload.gl_code, payload.cost_class, payload.category)
    gl_id, resolved_gl = await _resolve_gl_account(
        db,
        gl_account_id=payload.gl_account_id,
        gl_code=payload.gl_code,
        budget_category=bcat,
    )

    name_ar = (payload.line_name_ar or payload.line_description_ar or payload.line_name_en or payload.line_description_en or resolved_gl).strip()
    name_en = (payload.line_name_en or payload.line_description_en or name_ar).strip()

    # Build monthly_amounts_json: support both explicit 12-month matrix AND legacy single-month planned_amount
    if payload.monthly_amounts_json is not None:
        raw_monthly = payload.monthly_amounts_json
    elif payload.planned_amount is not None:
        m_key = str(max(1, min(12, payload.month_num)))
        raw_monthly = {str(m): 0.0 for m in range(1, 13)}
        raw_monthly[m_key] = float(payload.planned_amount)
    else:
        raw_monthly = {str(m): 0.0 for m in range(1, 13)}

    cur = (payload.currency_code or (tenant.currency_code if tenant else None) or "YER").strip().upper()
    fx = _q4(_to_decimal(payload.fx_rate_to_usd, Decimal("530.0000")))
    calc = compute_budget_line_math(
        monthly_raw=raw_monthly,
        budget_category=bcat,
        rate_mode=payload.rate_mode,
        planned_headcount=payload.planned_headcount,
        currency_code=cur,
        fx_rate_to_usd=fx,
    )
    cost_class = payload.cost_class or CATEGORY_META[bcat]["cost_class"]
    legacy_cat = payload.category or ("TUITION_REVENUE" if bcat == "REVENUE_TUITION" else bcat)
    period_half = payload.period_half if payload.monthly_amounts_json is None else "ANNUAL"

    row = (
        await db.execute(
            text(
                """
                INSERT INTO budget_lines (
                    academic_year_id, campus_id, gl_account_id, gl_code,
                    category, budget_category, cost_class, period_half, month_num,
                    fiscal_year_label, line_name_ar, line_name_en,
                    line_description_ar, line_description_en,
                    program_grade_id, gender_segment, gender_scope,
                    planned_headcount, monthly_amounts_json, rate_mode,
                    h1_total, h2_total, annual_total, planned_amount, base_currency_amount,
                    encumbered_amount, currency_code, fx_rate_used, fx_rate_to_usd,
                    annual_total_usd, notes
                )
                VALUES (
                    CAST(:ay_id AS uuid), CAST(:cid AS uuid), CAST(:gl_id AS uuid), :gl_code,
                    :legacy_cat, :bcat, :cc, :ph, :mnum,
                    :fy, :nar, :nen,
                    :dar, :den,
                    CAST(:pg_id AS uuid), :gseg, :gseg,
                    :hc, CAST(:mjson AS jsonb), :rmode,
                    :h1, :h2, :ann, :ann, :ann,
                    :enc, :cur, :fx, :fx,
                    :ann_usd, :notes
                )
                RETURNING id::text AS id, gl_code, budget_category, cost_class, period_half, month_num,
                          fiscal_year_label, line_name_ar, line_name_en, line_description_ar, line_description_en,
                          program_grade_id::text AS program_grade_id, gender_segment, planned_headcount,
                          rate_mode, monthly_amounts_json, h1_total::float AS h1_total,
                          h2_total::float AS h2_total, annual_total::float AS annual_total,
                          planned_amount::float AS planned_amount, encumbered_amount::float AS encumbered_amount,
                          currency_code, fx_rate_to_usd::float AS fx_rate_to_usd,
                          annual_total_usd::float AS annual_total_usd, notes
                """
            ),
            {
                "ay_id": ctx["academic_year_id"],
                "cid": ctx["campus_id"],
                "gl_id": gl_id,
                "gl_code": resolved_gl,
                "legacy_cat": legacy_cat,
                "bcat": bcat,
                "cc": cost_class,
                "ph": period_half,
                "mnum": payload.month_num,
                "fy": ctx["fiscal_year_label"],
                "nar": name_ar,
                "nen": name_en,
                "dar": name_ar[:200],
                "den": name_en[:200],
                "pg_id": str(payload.program_grade_id) if payload.program_grade_id else None,
                "gseg": payload.gender_segment,
                "hc": payload.planned_headcount,
                "mjson": json.dumps(calc["input_monthly_float"]),
                "rmode": payload.rate_mode,
                "h1": calc["h1_total"],
                "h2": calc["h2_total"],
                "ann": calc["annual_total"],
                "enc": _q2(_to_decimal(payload.encumbered_amount)),
                "cur": cur,
                "fx": calc["fx_rate_to_usd"],
                "ann_usd": calc["annual_total_usd"],
                "notes": payload.notes,
            },
        )
    ).mappings().one()
    await db.commit()
    res = dict(row)
    res["effective_monthly_amounts"] = calc["effective_monthly_float"]
    return res


@budget_workbench_router.patch("/budgets/{budget_id}")
async def update_budget_line_v2(
    budget_id: UUID,
    payload: BudgetLinePatchSchema,
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.write", "finance.gl.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT * FROM budget_lines WHERE id = CAST(:bid AS uuid)"),
            {"bid": str(budget_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Budget line not found.")

    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")

    bcat = data.get("budget_category") or existing["budget_category"]
    gl_id = existing["gl_account_id"]
    gl_code = existing["gl_code"]
    if "gl_account_id" in data or "gl_code" in data:
        gl_id, gl_code = await _resolve_gl_account(
            db,
            gl_account_id=data.get("gl_account_id"),
            gl_code=data.get("gl_code") or gl_code,
            budget_category=bcat,
        )

    rate_mode = data.get("rate_mode") or existing["rate_mode"] or "DIRECT_AMOUNT"
    headcount = data["planned_headcount"] if "planned_headcount" in data else existing["planned_headcount"]
    cur = (data.get("currency_code") or existing["currency_code"] or "YER").strip().upper()
    fx = _q4(_to_decimal(data.get("fx_rate_to_usd") if "fx_rate_to_usd" in data else existing["fx_rate_to_usd"], Decimal("530.0000")))

    if "monthly_amounts_json" in data and data["monthly_amounts_json"] is not None:
        raw_monthly = data["monthly_amounts_json"]
    elif "planned_amount" in data and data["planned_amount"] is not None:
        m_key = str(max(1, min(12, int(existing["month_num"] or 1))))
        raw_monthly = {str(m): 0.0 for m in range(1, 13)}
        raw_monthly[m_key] = float(data["planned_amount"])
    else:
        raw_monthly = existing["monthly_amounts_json"]

    calc = compute_budget_line_math(
        monthly_raw=raw_monthly,
        budget_category=bcat,
        rate_mode=rate_mode,
        planned_headcount=headcount,
        currency_code=cur,
        fx_rate_to_usd=fx,
    )

    name_ar = (data.get("line_name_ar") or data.get("line_description_ar") or existing["line_name_ar"] or existing["line_description_ar"] or gl_code).strip()
    name_en = (data.get("line_name_en") or data.get("line_description_en") or existing["line_name_en"] or existing["line_description_en"] or name_ar).strip()
    cost_class = data.get("cost_class") or existing["cost_class"] or CATEGORY_META[bcat]["cost_class"]
    period_half = data.get("period_half") or existing["period_half"]
    gseg = data.get("gender_segment") or existing["gender_segment"] or "ALL"
    pg_id = str(data["program_grade_id"]) if ("program_grade_id" in data and data["program_grade_id"] is not None) else (None if "program_grade_id" in data else (str(existing["program_grade_id"]) if existing["program_grade_id"] else None))
    enc = _q2(_to_decimal(data["encumbered_amount"] if "encumbered_amount" in data else existing["encumbered_amount"]))
    fy = data.get("fiscal_year_label") or existing["fiscal_year_label"]
    notes = data["notes"] if "notes" in data else existing["notes"]

    row = (
        await db.execute(
            text(
                """
                UPDATE budget_lines
                SET gl_account_id = CAST(:gl_id AS uuid),
                    gl_code = :gl_code,
                    budget_category = :bcat,
                    cost_class = :cc,
                    period_half = :ph,
                    fiscal_year_label = :fy,
                    line_name_ar = :nar,
                    line_name_en = :nen,
                    line_description_ar = :dar,
                    line_description_en = :den,
                    program_grade_id = CAST(:pg_id AS uuid),
                    gender_segment = :gseg,
                    gender_scope = :gseg,
                    planned_headcount = :hc,
                    monthly_amounts_json = CAST(:mjson AS jsonb),
                    rate_mode = :rmode,
                    h1_total = :h1,
                    h2_total = :h2,
                    annual_total = :ann,
                    planned_amount = :ann,
                    base_currency_amount = :ann,
                    encumbered_amount = :enc,
                    currency_code = :cur,
                    fx_rate_used = :fx,
                    fx_rate_to_usd = :fx,
                    annual_total_usd = :ann_usd,
                    notes = :notes,
                    updated_at = NOW()
                WHERE id = CAST(:bid AS uuid)
                RETURNING id::text AS id, gl_code, budget_category, cost_class, period_half,
                          fiscal_year_label, line_name_ar, line_name_en, line_description_ar, line_description_en,
                          program_grade_id::text AS program_grade_id, gender_segment, planned_headcount,
                          rate_mode, monthly_amounts_json, h1_total::float AS h1_total,
                          h2_total::float AS h2_total, annual_total::float AS annual_total,
                          planned_amount::float AS planned_amount, encumbered_amount::float AS encumbered_amount,
                          currency_code, fx_rate_to_usd::float AS fx_rate_to_usd,
                          annual_total_usd::float AS annual_total_usd, notes
                """
            ),
            {
                "bid": str(budget_id),
                "gl_id": str(gl_id) if gl_id else None,
                "gl_code": gl_code,
                "bcat": bcat,
                "cc": cost_class,
                "ph": period_half,
                "fy": fy,
                "nar": name_ar,
                "nen": name_en,
                "dar": name_ar[:200],
                "den": name_en[:200],
                "pg_id": pg_id,
                "gseg": gseg,
                "hc": headcount,
                "mjson": json.dumps(calc["input_monthly_float"]),
                "rmode": rate_mode,
                "h1": calc["h1_total"],
                "h2": calc["h2_total"],
                "ann": calc["annual_total"],
                "enc": enc,
                "cur": cur,
                "fx": calc["fx_rate_to_usd"],
                "ann_usd": calc["annual_total_usd"],
                "notes": notes,
            },
        )
    ).mappings().one()
    await db.commit()
    res = dict(row)
    res["effective_monthly_amounts"] = calc["effective_monthly_float"]
    return res


@budget_workbench_router.delete("/budgets/{budget_id}")
async def delete_budget_line_v2(
    budget_id: UUID,
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.write", "finance.gl.write")
    ),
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


@budget_workbench_router.get("/budgets/{budget_id}/gl-drilldown")
async def get_budget_line_gl_drilldown(
    budget_id: UUID,
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.budgets.read", "finance.gl.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns exact posted Journal Entries contributing to this budget line's GL actuals."""
    bl = (
        await db.execute(
            text(
                """
                SELECT bl.id::text AS id, bl.gl_account_id::text AS gl_account_id, bl.gl_code,
                       bl.campus_id::text AS campus_id, bl.fiscal_year_label, bl.budget_category,
                       COALESCE(NULLIF(bl.line_name_ar, ''), bl.line_description_ar, bl.gl_code) AS line_name_ar,
                       COALESCE(NULLIF(bl.line_name_en, ''), bl.line_description_en, bl.gl_code) AS line_name_en,
                       bl.annual_total::float AS annual_total, bl.currency_code
                FROM budget_lines bl
                WHERE bl.id = CAST(:bid AS uuid)
                """
            ),
            {"bid": str(budget_id)},
        )
    ).mappings().first()
    if not bl:
        raise HTTPException(status_code=404, detail="Budget line not found.")

    ctx = await _resolve_default_context(db, fiscal_year_label=bl["fiscal_year_label"])
    gl_filter = (
        "(jl.account_id = CAST(:gl_id AS uuid) OR ga.code = :gl_code)"
        if bl["gl_account_id"]
        else "ga.code = :gl_code"
    )
    dd_params: dict[str, Any] = {
        "start_dt": ctx["start_date"],
        "end_dt": ctx["end_date"],
        "gl_code": bl["gl_code"],
    }
    if bl["gl_account_id"]:
        dd_params["gl_id"] = bl["gl_account_id"]
    rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    je.id::text AS journal_entry_id,
                    je.entry_no,
                    je.entry_date::text AS entry_date,
                    EXTRACT(MONTH FROM je.entry_date)::int AS month_num,
                    je.reference_type,
                    je.description,
                    je.status,
                    ga.code AS gl_code,
                    ga.name_ar AS gl_name_ar,
                    ga.name_en AS gl_name_en,
                    ga.account_type,
                    jl.debit::float AS debit,
                    jl.credit::float AS credit,
                    jl.currency_code,
                    COALESCE(NULLIF(jl.base_currency_amount, 0), GREATEST(jl.debit, jl.credit))::float AS base_currency_amount
                FROM journal_lines jl
                INNER JOIN journal_entries je ON je.id = jl.journal_entry_id
                INNER JOIN gl_accounts ga ON ga.id = jl.account_id
                WHERE je.status IN {LEDGER_STATUS_SQL}
                  AND COALESCE(je.reference_type, '') <> 'CLOSING'
                  AND je.entry_date >= :start_dt
                  AND je.entry_date <= :end_dt
                  AND {gl_filter}
                ORDER BY je.entry_date DESC, je.created_at DESC
                LIMIT 250
                """
            ),
            dd_params,
        )
    ).mappings().all()

    entries = []
    total_actual = Decimal("0.00")
    for r in rows:
        is_rev = str(r["account_type"]).upper() == "REVENUE" or str(r["gl_code"]).startswith("4")
        d = _to_decimal(r["base_currency_amount"]) if float(r["debit"] or 0) > 0 else Decimal("0.00")
        c = _to_decimal(r["base_currency_amount"]) if float(r["credit"] or 0) > 0 else Decimal("0.00")
        net = _q2((c - d) if is_rev else (d - c))
        total_actual += net
        item = dict(r)
        item["net_actual"] = float(net)
        entries.append(item)

    return {
        "budget_line_id": bl["id"],
        "gl_code": bl["gl_code"],
        "budget_category": bl["budget_category"],
        "fiscal_year_label": bl["fiscal_year_label"],
        "line_name_ar": bl["line_name_ar"],
        "line_name_en": bl["line_name_en"],
        "annual_total": bl["annual_total"],
        "currency_code": bl["currency_code"],
        "total_gl_actual": float(_q2(total_actual)),
        "entry_count": len(entries),
        "entries": entries,
    }


# ------------------------------------------------------------------
# 7. Founding CapEx & Capital Recovery CRUD (`/capex-recovery`)
# ------------------------------------------------------------------
def _serialize_capex_row(r: Any, fx: Decimal, base_currency: str) -> dict[str, Any]:
    t_cost = _q2(_to_decimal(r["total_cost"]))
    rec_td = _q2(_to_decimal(r["recovered_to_date"]))
    rem = _q2(max(Decimal("0.00"), t_cost - rec_td))
    ann_target = _q2(_to_decimal(r["annual_recovery_target"]))
    pct = float(_q2((rec_td / t_cost) * Decimal("100"))) if t_cost > Decimal("0") else 0.0
    to_usd = lambda v: float(_q2(v if base_currency == "USD" else (v / fx)))
    return {
        "id": r["id"],
        "campus_id": r["campus_id"],
        "fiscal_year_label": r["fiscal_year_label"],
        "item_name_ar": r["item_name_ar"],
        "item_name_en": r["item_name_en"] or r["item_name_ar"],
        "funded_from_capital": float(_q2(_to_decimal(r["funded_from_capital"]))),
        "funded_from_revenue": float(_q2(_to_decimal(r["funded_from_revenue"]))),
        "total_cost": float(t_cost),
        "total_cost_usd": to_usd(t_cost),
        "recovery_years": float(_q2(_to_decimal(r["recovery_years"], Decimal("5.00")))),
        "annual_recovery_target": float(ann_target),
        "annual_recovery_target_usd": to_usd(ann_target),
        "recovered_to_date": float(rec_td),
        "remaining_to_recover": float(rem),
        "recovery_pct": pct,
        "asset_id": r["asset_id"],
        "notes": r["notes"],
        "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else None,
        "updated_at": r["updated_at"].isoformat() if hasattr(r["updated_at"], "isoformat") else None,
    }


@budget_workbench_router.get("/capex-recovery")
async def list_capex_recovery_items(
    fiscal_year_label: str | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    fx_rate_override: Decimal | None = Query(default=None, gt=Decimal("0")),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.capex_recovery.read", "finance.budgets.read", "finance.gl.read")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus_id, allowed_campus_ids = resolve_campus_scope(current_user, campus_id)
    base_currency = (tenant.currency_code or "YER").upper()
    fx = await _safe_resolve_budget_fx(db, base_currency=base_currency, fx_rate_override=fx_rate_override)

    conds = ["1 = 1"]
    params: dict[str, Any] = {}
    if fiscal_year_label and fiscal_year_label.strip():
        conds.append("fiscal_year_label = :fy")
        params["fy"] = fiscal_year_label.strip()
    if eff_campus_id is not None:
        conds.append("(campus_id = CAST(:cid AS uuid) OR campus_id IS NULL)")
        params["cid"] = str(eff_campus_id)
    elif allowed_campus_ids is not None:
        conds.append("(campus_id = ANY(:allowed_campuses) OR campus_id IS NULL)")
        params["allowed_campuses"] = allowed_campus_ids

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, campus_id::text AS campus_id, fiscal_year_label,
                       item_name_ar, item_name_en, funded_from_capital, funded_from_revenue,
                       total_cost, recovery_years, annual_recovery_target, recovered_to_date,
                       asset_id::text AS asset_id, notes, created_at, updated_at
                FROM founding_capex_recovery_items
                WHERE {' AND '.join(conds)}
                ORDER BY created_at ASC
                """
            ),
            params,
        )
    ).mappings().all()

    items = [_serialize_capex_row(r, fx, base_currency) for r in rows]
    total_cost = sum((_to_decimal(it["total_cost"]) for it in items), Decimal("0.00"))
    total_annual = sum((_to_decimal(it["annual_recovery_target"]) for it in items), Decimal("0.00"))
    total_rec = sum((_to_decimal(it["recovered_to_date"]) for it in items), Decimal("0.00"))
    return {
        "fiscal_year_label": fiscal_year_label,
        "base_currency": base_currency,
        "fx_rate_to_usd": float(fx),
        "total_count": len(items),
        "totals": {
            "funded_from_capital": float(_q2(sum((_to_decimal(it["funded_from_capital"]) for it in items), Decimal("0.00")))),
            "funded_from_revenue": float(_q2(sum((_to_decimal(it["funded_from_revenue"]) for it in items), Decimal("0.00")))),
            "total_cost": float(_q2(total_cost)),
            "annual_recovery_target": float(_q2(total_annual)),
            "recovered_to_date": float(_q2(total_rec)),
            "remaining_to_recover": float(_q2(max(Decimal("0.00"), total_cost - total_rec))),
        },
        "items": items,
    }


@budget_workbench_router.post("/capex-recovery", status_code=status.HTTP_201_CREATED)
async def create_capex_recovery_item(
    payload: CapexRecoveryCreateSchema,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.capex_recovery.write", "finance.budgets.write", "finance.gl.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus_id, _ = resolve_campus_scope(current_user, payload.campus_id)
    f_cap = _q2(_to_decimal(payload.funded_from_capital))
    f_rev = _q2(_to_decimal(payload.funded_from_revenue))
    t_cost = _q2(f_cap + f_rev)
    r_yrs = _q2(_to_decimal(payload.recovery_years, Decimal("5.00")))
    ann_target = _q2(t_cost / r_yrs) if r_yrs > Decimal("0") else Decimal("0.00")
    rec_td = _q2(_to_decimal(payload.recovered_to_date))

    row = (
        await db.execute(
            text(
                """
                INSERT INTO founding_capex_recovery_items (
                    campus_id, fiscal_year_label, item_name_ar, item_name_en,
                    funded_from_capital, funded_from_revenue, total_cost,
                    recovery_years, annual_recovery_target, recovered_to_date,
                    asset_id, notes
                )
                VALUES (
                    CAST(:cid AS uuid), :fy, :nar, :nen,
                    :fcap, :frev, :tcost,
                    :ryrs, :annrec, :rectd,
                    CAST(:aid AS uuid), :notes
                )
                RETURNING id::text AS id, campus_id::text AS campus_id, fiscal_year_label,
                          item_name_ar, item_name_en, funded_from_capital, funded_from_revenue,
                          total_cost, recovery_years, annual_recovery_target, recovered_to_date,
                          asset_id::text AS asset_id, notes, created_at, updated_at
                """
            ),
            {
                "cid": str(eff_campus_id) if eff_campus_id else None,
                "fy": payload.fiscal_year_label.strip(),
                "nar": payload.item_name_ar.strip(),
                "nen": (payload.item_name_en or payload.item_name_ar).strip(),
                "fcap": f_cap,
                "frev": f_rev,
                "tcost": t_cost,
                "ryrs": r_yrs,
                "annrec": ann_target,
                "rectd": rec_td,
                "aid": str(payload.asset_id) if payload.asset_id else None,
                "notes": payload.notes,
            },
        )
    ).mappings().one()
    await db.commit()
    base_currency = (tenant.currency_code or "YER").upper()
    fx = await _safe_resolve_budget_fx(db, base_currency=base_currency)
    return _serialize_capex_row(row, fx, base_currency)


@budget_workbench_router.patch("/capex-recovery/{item_id}")
async def update_capex_recovery_item(
    item_id: UUID,
    payload: CapexRecoveryPatchSchema,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.capex_recovery.write", "finance.budgets.write", "finance.gl.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT * FROM founding_capex_recovery_items WHERE id = CAST(:id AS uuid)"),
            {"id": str(item_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="CapEx recovery item not found.")

    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")

    f_cap = _q2(_to_decimal(data["funded_from_capital"] if "funded_from_capital" in data else existing["funded_from_capital"]))
    f_rev = _q2(_to_decimal(data["funded_from_revenue"] if "funded_from_revenue" in data else existing["funded_from_revenue"]))
    t_cost = _q2(f_cap + f_rev)
    r_yrs = _q2(_to_decimal(data["recovery_years"] if "recovery_years" in data else existing["recovery_years"], Decimal("5.00")))
    ann_target = _q2(t_cost / r_yrs) if r_yrs > Decimal("0") else Decimal("0.00")
    rec_td = _q2(_to_decimal(data["recovered_to_date"] if "recovered_to_date" in data else existing["recovered_to_date"]))

    row = (
        await db.execute(
            text(
                """
                UPDATE founding_capex_recovery_items
                SET fiscal_year_label = :fy,
                    item_name_ar = :nar,
                    item_name_en = :nen,
                    funded_from_capital = :fcap,
                    funded_from_revenue = :frev,
                    total_cost = :tcost,
                    recovery_years = :ryrs,
                    annual_recovery_target = :annrec,
                    recovered_to_date = :rectd,
                    asset_id = CAST(:aid AS uuid),
                    notes = :notes,
                    updated_at = NOW()
                WHERE id = CAST(:id AS uuid)
                RETURNING id::text AS id, campus_id::text AS campus_id, fiscal_year_label,
                          item_name_ar, item_name_en, funded_from_capital, funded_from_revenue,
                          total_cost, recovery_years, annual_recovery_target, recovered_to_date,
                          asset_id::text AS asset_id, notes, created_at, updated_at
                """
            ),
            {
                "id": str(item_id),
                "fy": (data.get("fiscal_year_label") or existing["fiscal_year_label"]).strip(),
                "nar": (data.get("item_name_ar") or existing["item_name_ar"]).strip(),
                "nen": (data.get("item_name_en") or existing["item_name_en"] or existing["item_name_ar"]).strip(),
                "fcap": f_cap,
                "frev": f_rev,
                "tcost": t_cost,
                "ryrs": r_yrs,
                "annrec": ann_target,
                "rectd": rec_td,
                "aid": str(data["asset_id"]) if ("asset_id" in data and data["asset_id"] is not None) else (None if "asset_id" in data else (str(existing["asset_id"]) if existing["asset_id"] else None)),
                "notes": data["notes"] if "notes" in data else existing["notes"],
            },
        )
    ).mappings().one()
    await db.commit()
    base_currency = (tenant.currency_code or "YER").upper()
    fx = await _safe_resolve_budget_fx(db, base_currency=base_currency)
    return _serialize_capex_row(row, fx, base_currency)


@budget_workbench_router.delete("/capex-recovery/{item_id}")
async def delete_capex_recovery_item(
    item_id: UUID,
    current_user: AuthenticatedUser = Depends(
        _require_any_permission("finance.capex_recovery.write", "finance.budgets.write", "finance.gl.write")
    ),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM founding_capex_recovery_items WHERE id = CAST(:id AS uuid) RETURNING id::text"),
        {"id": str(item_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="CapEx recovery item not found.")
    await db.commit()
    return {"status": "deleted", "item_id": str(item_id)}
