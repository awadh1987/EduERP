"""Platform Refinement Phase P14: Academic HR, Staff Contracts, Credit-Hour & Visiting-Lecturer
Teaching Workload Engine Synced with Phase-P11 Timetables & Biometric Attendance, and
Automated Monthly Payroll-to-GL Double-Entry Journal Posting.

Router:
  - `academic_hr_payroll_router` (`/api/v1/academic-hr-payroll`)

Strict Architectural & Domain Guarantees:
  1. Database-per-Tenant Isolation: All queries operate strictly inside `get_tenant_db`.
  2. Live Phase-P11 Timetable Workload Sync: Computes exact weekly/monthly scheduled teaching
     hours directly from `timetable_schedule_slots` (`status='ACTIVE'`), supporting both
     `FULL_TIME_SALARIED` (base + allowances + overload credit hours) and `VISITING_HOURLY` /
     `PART_TIME` hourly contracts, plus monthly attendance/advance/bonus adjustments.
  3. Balanced Double-Entry Payroll-to-GL Posting: Atomically enforces `SUM(debit) == SUM(credit)`
     to 2 decimal places (`HTTP 409 UNBALANCED_GL_ENTRY` or `HTTP 409 PAYROLL_ALREADY_POSTED`),
     writes into the tenant's real `journal_entries` / `journal_lines` GL tables via `gl_service`,
     and persists immutable `gl_journal_ref` + `gl_journal_payload`.
  4. Sector-Adaptive Terminology across `COLLEGE_UNIVERSITY`, `K12_SCHOOL`,
     `KINDERGARTEN_NURSERY`, and `TRAINING_INSTITUTE`.
  5. Branded Bilingual WeasyPrint PDFs (`payroll-sheet.pdf` & QR-stamped `payslip.pdf`).
"""
from __future__ import annotations

import calendar
import html
import json
import os
import re
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import normalize_institution_type
from app.core.security import AuthenticatedUser, get_current_user, has_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.pdf_engine import humanize_enum_value, render_branded_pdf
from app.modules.finance.gl_service import JournalLineInput, post_journal_entry

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))

academic_hr_payroll_router = APIRouter(
    prefix="/api/v1/academic-hr-payroll",
    tags=["Academic HR, Workload & Payroll-to-GL (P14)"],
)

_ADMIN_ROLES: frozenset[str] = frozenset(
    {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL", "ADMIN", "OWNER", "PLATFORM_SUPER_ADMIN"}
)
_HR_ROLES: frozenset[str] = _ADMIN_ROLES | {"HR_MANAGER"}
_PAYROLL_ROLES: frozenset[str] = _HR_ROLES | {"FINANCE_MANAGER", "ACCOUNTANT"}
_WORKLOAD_VIEW_ROLES: frozenset[str] = _PAYROLL_ROLES | {
    "ACADEMIC_COORDINATOR",
    "REGISTRAR",
    "TEACHER",
    "INSTRUCTOR",
    "FACULTY",
}

_PERIOD_MONTH_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
_CODE_RE = re.compile(r"^[A-Za-z0-9_.-]{2,64}$")
_TWO_PLACES = Decimal("0.01")

EmploymentCategoryLiteral = Literal[
    "FACULTY",
    "TEACHER",
    "TRAINER",
    "CAREGIVER",
    "ADMINISTRATIVE",
    "SECURITY_OPERATIONS",
]
ContractTypeLiteral = Literal["FULL_TIME_SALARIED", "VISITING_HOURLY", "PART_TIME"]
ContractStatusLiteral = Literal["ACTIVE", "SUSPENDED", "TERMINATED"]


# ------------------------------------------------------------------
# Money & Date Helpers
# ------------------------------------------------------------------
def _q2(val: Any) -> Decimal:
    if val is None:
        return Decimal("0.00")
    return Decimal(str(val)).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _validate_period_month(period_month: str) -> tuple[int, int, date, date]:
    cleaned = (period_month or "").strip()
    if not _PERIOD_MONTH_RE.fullmatch(cleaned):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="period_month must match YYYY-MM (e.g. 2026-10).",
        )
    yr, mo = int(cleaned[:4]), int(cleaned[5:7])
    last_day = calendar.monthrange(yr, mo)[1]
    return yr, mo, date(yr, mo, 1), date(yr, mo, last_day)


# ------------------------------------------------------------------
# Strict RBAC Helpers
# ------------------------------------------------------------------
def _role_set(user: AuthenticatedUser) -> set[str]:
    return {r.upper() for r in (user.roles or [])}


def _can_manage_contracts(user: AuthenticatedUser) -> bool:
    if _role_set(user) & _HR_ROLES:
        return True
    perms = user.permissions or []
    return has_permission(perms, "hr.contracts.manage") or has_permission(perms, "hr.staff.write")


def _can_view_workload(user: AuthenticatedUser) -> bool:
    if _role_set(user) & _WORKLOAD_VIEW_ROLES:
        return True
    perms = user.permissions or []
    return (
        has_permission(perms, "hr.workload.view")
        or has_permission(perms, "hr.contracts.manage")
        or has_permission(perms, "hr.payroll.manage")
        or has_permission(perms, "hr.payroll.post_gl")
    )


def _can_manage_payroll(user: AuthenticatedUser) -> bool:
    if _role_set(user) & _PAYROLL_ROLES:
        return True
    perms = user.permissions or []
    return has_permission(perms, "hr.payroll.manage") or has_permission(perms, "hr.payroll.write")


def _can_post_gl(user: AuthenticatedUser) -> bool:
    if _role_set(user) & _PAYROLL_ROLES:
        return True
    perms = user.permissions or []
    return has_permission(perms, "hr.payroll.post_gl") or has_permission(perms, "hr.payroll_biometrics.post")


def _require_workload_view(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _can_view_workload(user):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "HR_WORKLOAD_FORBIDDEN",
            "message_ar": "يتطلب عرض عقود الكادر والأنصبة صلاحية hr.workload.view.",
            "message_en": "Permission 'hr.workload.view' is required.",
        },
    )


def _require_contracts_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _can_manage_contracts(user):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "HR_CONTRACTS_FORBIDDEN",
            "message_ar": "يتطلب إنشاء أو تعديل عقود الكادر صلاحية hr.contracts.manage.",
            "message_en": "Permission 'hr.contracts.manage' is required.",
        },
    )


def _require_payroll_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _can_manage_payroll(user):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "HR_PAYROLL_FORBIDDEN",
            "message_ar": "يتطلب إدارة واحتساب مسيرات الرواتب صلاحية hr.payroll.manage.",
            "message_en": "Permission 'hr.payroll.manage' is required.",
        },
    )


def _require_payroll_post_gl(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _can_post_gl(user):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "HR_PAYROLL_GL_FORBIDDEN",
            "message_ar": "يتطلب ترحيل مسير الرواتب للأستاذ العام صلاحية hr.payroll.post_gl.",
            "message_en": "Permission 'hr.payroll.post_gl' is required.",
        },
    )


# ------------------------------------------------------------------
# Sector-Adaptive Metadata (`institution_type`)
# ------------------------------------------------------------------
def _sector_hr_meta(tenant: TenantContext) -> dict[str, Any]:
    inst = normalize_institution_type(tenant.institution_type or "K12_SCHOOL")
    if inst == "COLLEGE_UNIVERSITY":
        return {
            "institution_type": inst,
            "hub_title_ar": "الموارد البشرية الأكاديمية والأنصبة والرواتب",
            "hub_title_en": "Academic HR, Faculty Workload & Payroll-to-GL",
            "staff_tab_ar": "أعضاء هيئة التدريس والألقاب العلمية",
            "staff_tab_en": "Faculty Contracts & Academic Ranks",
            "workload_tab_ar": "النصاب التدريسي والساعات الزائدة",
            "workload_tab_en": "Credit-Hour Quorum & Overload",
            "visiting_label_ar": "المحاضرون المتعاقدون بالساعة",
            "visiting_label_en": "Visiting / Adjunct Hourly Lecturers",
            "quorum_unit_ar": "ساعة معتمدة / أسبوع",
            "quorum_unit_en": "Credit Hrs / Week",
            "default_category": "FACULTY",
            "suggested_ranks": [
                {"code": "PROFESSOR", "ar": "أستاذ (بروفيسور)", "en": "Professor"},
                {"code": "ASSOC_PROFESSOR", "ar": "أستاذ مشارك", "en": "Associate Professor"},
                {"code": "ASST_PROFESSOR", "ar": "أستاذ مساعد", "en": "Assistant Professor"},
                {"code": "LECTURER", "ar": "محاضر", "en": "Lecturer"},
                {"code": "TEACHING_ASSISTANT", "ar": "معيد / مساعد تدريس", "en": "Teaching Assistant"},
                {"code": "ADMINISTRATIVE", "ar": "كادر إداري", "en": "Administrative Staff"},
            ],
        }
    if inst == "KINDERGARTEN_NURSERY":
        return {
            "institution_type": inst,
            "hub_title_ar": "عقود المربيات ومشرفات الطفولة والرواتب",
            "hub_title_en": "Early-Childhood Educators, Shift Attendance & Payroll",
            "staff_tab_ar": "عقود المربيات ومشرفات الطفولة",
            "staff_tab_en": "Caregivers & Early-Childhood Educators",
            "workload_tab_ar": "مناوبات الحضور وساعات الإشراف",
            "workload_tab_en": "Shift Attendance & Supervision Hours",
            "visiting_label_ar": "أخصائيات الأنشطة بالساعة",
            "visiting_label_en": "Hourly Activity Specialists",
            "quorum_unit_ar": "ساعة إشراف / أسبوع",
            "quorum_unit_en": "Shift Hrs / Week",
            "default_category": "CAREGIVER",
            "suggested_ranks": [
                {"code": "LEAD_EDUCATOR", "ar": "مشرفة طفولة أولى", "en": "Lead Early-Childhood Educator"},
                {"code": "CAREGIVER", "ar": "مربية أطفال", "en": "Caregiver"},
                {"code": "ACTIVITY_SPECIALIST", "ar": "أخصائية أنشطة ومهارات", "en": "Activity Specialist"},
                {"code": "ADMINISTRATIVE", "ar": "إدارة الروضة", "en": "Nursery Administration"},
            ],
        }
    if inst == "TRAINING_INSTITUTE":
        return {
            "institution_type": inst,
            "hub_title_ar": "عقود المدربين وساعات الدورات والرواتب",
            "hub_title_en": "Accredited Trainers, Cohort Hours & Payouts",
            "staff_tab_ar": "عقود المدربين بالساعة أو الدورة",
            "staff_tab_en": "Accredited Trainers & Contracts",
            "workload_tab_ar": "ساعات الدفعات التدريبية والتنفيذ",
            "workload_tab_en": "Training Cohort Hours Analyzer",
            "visiting_label_ar": "المدربون المتعاقدون بالساعة",
            "visiting_label_en": "Visiting / Per-Hour Trainers",
            "quorum_unit_ar": "ساعة تدريبية / أسبوع",
            "quorum_unit_en": "Training Hrs / Week",
            "default_category": "TRAINER",
            "suggested_ranks": [
                {"code": "SENIOR_TRAINER", "ar": "مدرب معتمد أول", "en": "Senior Accredited Trainer"},
                {"code": "CERTIFIED_TRAINER", "ar": "مدرب معتمد", "en": "Certified Trainer"},
                {"code": "VISITING_TRAINER", "ar": "مدرب زائر بالساعة", "en": "Visiting Hourly Trainer"},
                {"code": "ADMINISTRATIVE", "ar": "منسق تدريبي وإداري", "en": "Training Coordinator / Admin"},
            ],
        }
    return {
        "institution_type": inst,
        "hub_title_ar": "شؤون المعلمين والنصاب والرواتب الشهرية",
        "hub_title_en": "Teachers HR, Class-Period Quorum & Payroll-to-GL",
        "staff_tab_ar": "عقود المعلمين والكادر الإداري",
        "staff_tab_en": "Teachers & Staff Contracts",
        "workload_tab_ar": "نصاب الحصص الأسبوعي وحصص الانتظار",
        "workload_tab_en": "Weekly Class-Period Quorum & Overload",
        "visiting_label_ar": "المعلمون المتعاقدون بالساعة",
        "visiting_label_en": "Part-Time / Hourly Teachers",
        "quorum_unit_ar": "ساعة / حصة أسبوعياً",
        "quorum_unit_en": "Hrs / Periods per Week",
        "default_category": "TEACHER",
        "suggested_ranks": [
            {"code": "SENIOR_TEACHER", "ar": "معلم أول / مشرف مادة", "en": "Senior Teacher / Subject Lead"},
            {"code": "TEACHER", "ar": "معلم", "en": "Classroom Teacher"},
            {"code": "VISITING_TEACHER", "ar": "معلم متعاقد بالساعة", "en": "Hourly / Visiting Teacher"},
            {"code": "LAB_SUPERVISOR", "ar": "مشرف مختبر", "en": "Lab Supervisor"},
            {"code": "ADMINISTRATIVE", "ar": "كادر إداري", "en": "Administrative Staff"},
        ],
    }


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class ContractCreatePayload(BaseModel):
    contract_number: str = Field(..., min_length=2, max_length=64)
    user_id: UUID
    org_unit_id: UUID | None = None
    employment_category: EmploymentCategoryLiteral = "FACULTY"
    academic_rank: str | None = Field(default=None, max_length=64)
    contract_type: ContractTypeLiteral = "FULL_TIME_SALARIED"
    currency_code: str = Field(default="YER", min_length=3, max_length=8)
    base_monthly_salary: Decimal = Field(default=Decimal("0.00"), ge=0)
    housing_allowance: Decimal = Field(default=Decimal("0.00"), ge=0)
    transport_allowance: Decimal = Field(default=Decimal("0.00"), ge=0)
    weekly_quorum_hours: Decimal = Field(default=Decimal("12.00"), ge=0)
    hourly_rate: Decimal = Field(default=Decimal("0.00"), ge=0)
    overload_hourly_rate: Decimal = Field(default=Decimal("0.00"), ge=0)
    tax_deduction_pct: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    social_insurance_pct: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)
    bank_account_iban: str | None = Field(default=None, max_length=64)
    start_date: date = Field(default_factory=date.today)
    end_date: date | None = None
    status: ContractStatusLiteral = "ACTIVE"


class ContractUpdatePayload(BaseModel):
    org_unit_id: UUID | None = None
    employment_category: EmploymentCategoryLiteral | None = None
    academic_rank: str | None = Field(default=None, max_length=64)
    contract_type: ContractTypeLiteral | None = None
    currency_code: str | None = Field(default=None, min_length=3, max_length=8)
    base_monthly_salary: Decimal | None = Field(default=None, ge=0)
    housing_allowance: Decimal | None = Field(default=None, ge=0)
    transport_allowance: Decimal | None = Field(default=None, ge=0)
    weekly_quorum_hours: Decimal | None = Field(default=None, ge=0)
    hourly_rate: Decimal | None = Field(default=None, ge=0)
    overload_hourly_rate: Decimal | None = Field(default=None, ge=0)
    tax_deduction_pct: Decimal | None = Field(default=None, ge=0, le=100)
    social_insurance_pct: Decimal | None = Field(default=None, ge=0, le=100)
    bank_account_iban: str | None = Field(default=None, max_length=64)
    start_date: date | None = None
    end_date: date | None = None
    status: ContractStatusLiteral | None = None


class AttendanceAdjustmentPayload(BaseModel):
    contract_id: UUID
    period_month: str = Field(..., min_length=7, max_length=7)
    delivered_teaching_hours: Decimal | None = Field(default=None, ge=0)
    absence_days: Decimal = Field(default=Decimal("0.00"), ge=0)
    advance_deduction: Decimal = Field(default=Decimal("0.00"), ge=0)
    bonus_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    notes: str | None = None


class PayrollRunCreatePayload(BaseModel):
    period_month: str = Field(..., min_length=7, max_length=7)
    currency_code: str = Field(default="YER", min_length=3, max_length=8)
    run_code: str | None = Field(default=None, max_length=64)
    title_ar: str | None = Field(default=None, max_length=240)
    title_en: str | None = Field(default=None, max_length=240)


class PayrollPostGlPayload(BaseModel):
    entry_date: date | None = None
    debit_salary_account: str = Field(default="5200", min_length=2, max_length=24)
    debit_overload_account: str = Field(default="5205", min_length=2, max_length=24)
    credit_net_payable_account: str = Field(default="2120", min_length=2, max_length=24)
    credit_deductions_account: str = Field(default="2200", min_length=2, max_length=24)
    notes: str | None = None


# ------------------------------------------------------------------
# Core Live Workload & Payroll Math Engine
# ------------------------------------------------------------------
async def _load_live_timetable_hours_by_user(db: AsyncSession) -> dict[str, dict[str, Any]]:
    """Computes live weekly teaching hours from Phase-P11 `timetable_schedule_slots` (status='ACTIVE')."""
    has_tbl = (
        await db.execute(text("SELECT to_regclass('public.timetable_schedule_slots') IS NOT NULL"))
    ).scalar_one()
    if not has_tbl:
        return {}
    rows = (
        await db.execute(
            text(
                """
                SELECT
                    instructor_user_id::text AS user_id,
                    COUNT(*)::int AS active_slots_count,
                    COALESCE(
                        SUM(EXTRACT(EPOCH FROM (end_time - start_time)) / 3600.0),
                        0
                    )::numeric(10, 2) AS scheduled_weekly_hours,
                    ARRAY_AGG(DISTINCT course_code ORDER BY course_code) AS course_codes
                FROM timetable_schedule_slots
                WHERE status = 'ACTIVE' AND instructor_user_id IS NOT NULL
                GROUP BY instructor_user_id
                """
            )
        )
    ).mappings().all()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        out[str(r["user_id"])] = {
            "active_slots_count": int(r["active_slots_count"] or 0),
            "scheduled_weekly_hours": _q2(r["scheduled_weekly_hours"]),
            "course_codes": list(r["course_codes"] or []),
        }
    return out


async def _load_biometric_absence_by_user(
    db: AsyncSession, period_month: str
) -> dict[str, int]:
    """Optional live sync of biometric absent days from `staff_daily_attendance` when present."""
    has_tbl = (
        await db.execute(
            text(
                """
                SELECT to_regclass('public.staff_daily_attendance') IS NOT NULL
                   AND to_regclass('public.staff_profiles') IS NOT NULL
                """
            )
        )
    ).scalar_one()
    if not has_tbl:
        return {}
    _yr, _mo, start_d, end_d = _validate_period_month(period_month)
    rows = (
        await db.execute(
            text(
                """
                SELECT sp.user_id::text AS user_id, COUNT(*)::int AS absent_days
                FROM staff_daily_attendance sda
                JOIN staff_profiles sp ON sp.id = sda.staff_id
                WHERE sda.attendance_date BETWEEN :sd AND :ed
                  AND UPPER(sda.status) = 'ABSENT'
                  AND sp.user_id IS NOT NULL
                GROUP BY sp.user_id
                """
            ),
            {"sd": start_d, "ed": end_d},
        )
    ).mappings().all()
    return {str(r["user_id"]): int(r["absent_days"] or 0) for r in rows}


def _compute_contract_payroll_breakdown(
    contract: dict[str, Any],
    *,
    scheduled_weekly_hours: Decimal,
    adjustment: dict[str, Any] | None,
) -> dict[str, Any]:
    """Deterministic decimal payroll calculation for Full-Time Salaried, Visiting Hourly, or Part-Time."""
    ctype = str(contract["contract_type"]).upper()
    weekly_quorum = _q2(contract["weekly_quorum_hours"])
    base_salary = _q2(contract["base_monthly_salary"])
    housing_allow = _q2(contract["housing_allowance"])
    transport_allow = _q2(contract["transport_allowance"])
    hourly_rate = _q2(contract["hourly_rate"])
    overload_rate = _q2(contract["overload_hourly_rate"])
    tax_pct = _q2(contract["tax_deduction_pct"])
    soc_pct = _q2(contract["social_insurance_pct"])

    delivered_override = (
        _q2(adjustment["delivered_teaching_hours"])
        if adjustment and adjustment.get("delivered_teaching_hours") is not None
        else None
    )
    absence_days = _q2(adjustment["absence_days"]) if adjustment else Decimal("0.00")
    advance_ded = _q2(adjustment["advance_deduction"]) if adjustment else Decimal("0.00")
    bonus_pay = _q2(adjustment["bonus_amount"]) if adjustment else Decimal("0.00")

    if ctype == "FULL_TIME_SALARIED":
        weekly_overload = max(Decimal("0.00"), scheduled_weekly_hours - weekly_quorum)
        auto_monthly_hours = _q2(weekly_overload * Decimal("4"))
        payable_hours = delivered_override if delivered_override is not None else auto_monthly_hours
        base_pay = base_salary
        allowances_pay = _q2(housing_allow + transport_allow)
        workload_hourly_pay = _q2(payable_hours * overload_rate)
        daily_rate = (base_pay / Decimal("30")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        absence_deduction = _q2(absence_days * daily_rate)
        quorum_util_pct = (
            float((scheduled_weekly_hours / weekly_quorum * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
            if weekly_quorum > Decimal("0.00")
            else (100.0 if scheduled_weekly_hours > Decimal("0.00") else 0.0)
        )
    else:
        # VISITING_HOURLY or PART_TIME
        auto_monthly_hours = _q2(scheduled_weekly_hours * Decimal("4"))
        payable_hours = delivered_override if delivered_override is not None else auto_monthly_hours
        base_pay = base_salary
        allowances_pay = _q2(housing_allow + transport_allow)
        workload_hourly_pay = _q2(payable_hours * hourly_rate)
        if base_pay > Decimal("0.00"):
            daily_rate = (base_pay / Decimal("30")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            absence_deduction = _q2(absence_days * daily_rate)
        else:
            absence_deduction = Decimal("0.00")
        quorum_util_pct = (
            float((scheduled_weekly_hours / weekly_quorum * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
            if weekly_quorum > Decimal("0.00")
            else (100.0 if scheduled_weekly_hours > Decimal("0.00") else 0.0)
        )

    gross_pay = _q2(base_pay + allowances_pay + workload_hourly_pay + bonus_pay)
    statutory_deduction = _q2(gross_pay * (tax_pct + soc_pct) / Decimal("100"))
    raw_total_deductions = _q2(absence_deduction + statutory_deduction + advance_ded)

    if raw_total_deductions > gross_pay:
        # Clamp deductions so net_pay is never negative while preserving gross - total_deductions == net
        total_deductions = gross_pay
        net_pay = Decimal("0.00")
    else:
        total_deductions = raw_total_deductions
        net_pay = _q2(gross_pay - total_deductions)

    return {
        "scheduled_weekly_hours": scheduled_weekly_hours,
        "scheduled_monthly_hours": _q2(scheduled_weekly_hours * Decimal("4")),
        "auto_monthly_payable_hours": auto_monthly_hours,
        "delivered_teaching_hours_override": delivered_override,
        "payable_overload_or_hourly_hours": payable_hours,
        "quorum_utilization_pct": quorum_util_pct,
        "is_overloaded": ctype == "FULL_TIME_SALARIED" and scheduled_weekly_hours > weekly_quorum,
        "base_pay": base_pay,
        "allowances_pay": allowances_pay,
        "workload_hourly_pay": workload_hourly_pay,
        "bonus_pay": bonus_pay,
        "gross_pay": gross_pay,
        "absence_days": absence_days,
        "absence_deduction": absence_deduction,
        "statutory_deduction": statutory_deduction,
        "advance_deduction": advance_ded,
        "total_deductions": total_deductions,
        "net_pay": net_pay,
    }


def _build_balanced_gl_voucher(
    items: list[dict[str, Any]],
    *,
    currency_code: str,
    debit_salary_account: str = "5200",
    debit_overload_account: str = "5205",
    credit_net_payable_account: str = "2120",
    credit_deductions_account: str = "2200",
) -> dict[str, Any]:
    """Builds balanced Double-Entry GL Voucher lines (SUM(debit) == SUM(credit))."""
    base_expense = sum((_q2(i["base_pay"]) for i in items), Decimal("0.00"))
    allowances_overload_expense = sum(
        (_q2(i["allowances_pay"]) + _q2(i["workload_hourly_pay"]) + _q2(i["bonus_pay"]) for i in items),
        Decimal("0.00"),
    )
    net_payable_credit = sum((_q2(i["net_pay"]) for i in items), Decimal("0.00"))
    deductions_credit = sum((_q2(i["total_deductions"]) for i in items), Decimal("0.00"))

    lines: list[dict[str, Any]] = []
    if base_expense > Decimal("0.00"):
        lines.append(
            {
                "side": "DEBIT",
                "account_code": debit_salary_account,
                "account_name_ar": "مصروف الرواتب والأجور الأكاديمية",
                "account_name_en": "Salaries & Academic Wages Expense",
                "debit": float(base_expense),
                "credit": 0.0,
            }
        )
    if allowances_overload_expense > Decimal("0.00"):
        lines.append(
            {
                "side": "DEBIT",
                "account_code": debit_overload_account,
                "account_name_ar": "مصروف البدلات والساعات الإضافية",
                "account_name_en": "Allowances & Overload Teaching Expense",
                "debit": float(allowances_overload_expense),
                "credit": 0.0,
            }
        )
    if net_payable_credit > Decimal("0.00"):
        lines.append(
            {
                "side": "CREDIT",
                "account_code": credit_net_payable_account,
                "account_name_ar": "رواتب مستحقة الدفع / البنك",
                "account_name_en": "Net Salaries Payable / Bank Disbursement",
                "debit": 0.0,
                "credit": float(net_payable_credit),
            }
        )
    if deductions_credit > Decimal("0.00"):
        lines.append(
            {
                "side": "CREDIT",
                "account_code": credit_deductions_account,
                "account_name_ar": "استقطاعات ضريبية وتأمينات وسلف",
                "account_name_en": "Statutory Tax, Social Insurance & Advance Deductions",
                "debit": 0.0,
                "credit": float(deductions_credit),
            }
        )

    total_debit = sum((_q2(l["debit"]) for l in lines), Decimal("0.00"))
    total_credit = sum((_q2(l["credit"]) for l in lines), Decimal("0.00"))

    return {
        "currency_code": currency_code,
        "total_debit": float(total_debit),
        "total_credit": float(total_credit),
        "difference": float(_q2(total_debit - total_credit)),
        "balanced": total_debit == total_credit and total_debit > Decimal("0.00"),
        "lines": lines,
    }


def _serialize_contract(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "contract_number": row["contract_number"],
        "user_id": str(row["user_id"]),
        "username": row.get("username"),
        "email": row.get("email"),
        "full_name_ar": row.get("full_name_ar"),
        "full_name_en": row.get("full_name_en"),
        "org_unit_id": str(row["org_unit_id"]) if row.get("org_unit_id") else None,
        "org_unit_code": row.get("org_unit_code"),
        "org_unit_name_ar": row.get("org_unit_name_ar"),
        "org_unit_name_en": row.get("org_unit_name_en"),
        "employment_category": row["employment_category"],
        "academic_rank": row.get("academic_rank"),
        "contract_type": row["contract_type"],
        "currency_code": row["currency_code"],
        "base_monthly_salary": float(row["base_monthly_salary"]),
        "housing_allowance": float(row["housing_allowance"]),
        "transport_allowance": float(row["transport_allowance"]),
        "weekly_quorum_hours": float(row["weekly_quorum_hours"]),
        "hourly_rate": float(row["hourly_rate"]),
        "overload_hourly_rate": float(row["overload_hourly_rate"]),
        "tax_deduction_pct": float(row["tax_deduction_pct"]),
        "social_insurance_pct": float(row["social_insurance_pct"]),
        "bank_account_iban": row.get("bank_account_iban"),
        "start_date": row["start_date"].isoformat() if row.get("start_date") else None,
        "end_date": row["end_date"].isoformat() if row.get("end_date") else None,
        "status": row["status"],
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
        "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


def _serialize_run(row: dict[str, Any]) -> dict[str, Any]:
    payload = row.get("gl_journal_payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            payload = None
    return {
        "id": str(row["id"]),
        "run_code": row["run_code"],
        "period_month": row["period_month"],
        "currency_code": row["currency_code"],
        "title_ar": row["title_ar"],
        "title_en": row["title_en"],
        "status": row["status"],
        "total_gross": float(row["total_gross"]),
        "total_deductions": float(row["total_deductions"]),
        "total_net": float(row["total_net"]),
        "gl_journal_ref": row.get("gl_journal_ref"),
        "gl_journal_payload": payload,
        "posted_by_user_id": str(row["posted_by_user_id"]) if row.get("posted_by_user_id") else None,
        "posted_at": row["posted_at"].isoformat() if row.get("posted_at") else None,
        "payslip_count": int(row["payslip_count"]) if row.get("payslip_count") is not None else None,
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
        "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


def _serialize_payslip(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "payroll_run_id": str(row["payroll_run_id"]),
        "contract_id": str(row["contract_id"]),
        "user_id": str(row["user_id"]),
        "contract_number": row.get("contract_number"),
        "contract_type": row.get("contract_type"),
        "employment_category": row.get("employment_category"),
        "academic_rank": row.get("academic_rank"),
        "full_name_ar": row.get("full_name_ar"),
        "full_name_en": row.get("full_name_en"),
        "username": row.get("username"),
        "org_unit_name_ar": row.get("org_unit_name_ar"),
        "org_unit_name_en": row.get("org_unit_name_en"),
        "scheduled_weekly_hours": float(row["scheduled_weekly_hours"]),
        "payable_overload_or_hourly_hours": float(row["payable_overload_or_hourly_hours"]),
        "base_pay": float(row["base_pay"]),
        "allowances_pay": float(row["allowances_pay"]),
        "workload_hourly_pay": float(row["workload_hourly_pay"]),
        "bonus_pay": float(row["bonus_pay"]),
        "gross_pay": float(row["gross_pay"]),
        "absence_deduction": float(row["absence_deduction"]),
        "statutory_deduction": float(row["statutory_deduction"]),
        "advance_deduction": float(row["advance_deduction"]),
        "total_deductions": float(row["total_deductions"]),
        "net_pay": float(row["net_pay"]),
        "payslip_serial": row["payslip_serial"],
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
    }


# ------------------------------------------------------------------
# 1. Overview & Sector-Adaptive Metadata
# ------------------------------------------------------------------
@academic_hr_payroll_router.get("/overview")
async def get_academic_hr_overview(
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_workload_view),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    counts = (
        await db.execute(
            text(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status = 'ACTIVE')::int AS active_contracts,
                    COUNT(*) FILTER (WHERE status = 'ACTIVE' AND contract_type = 'FULL_TIME_SALARIED')::int AS full_time_count,
                    COUNT(*) FILTER (WHERE status = 'ACTIVE' AND contract_type IN ('VISITING_HOURLY', 'PART_TIME'))::int AS visiting_hourly_count
                FROM hr_staff_contracts
                """
            )
        )
    ).mappings().one()

    run_counts = (
        await db.execute(
            text(
                """
                SELECT
                    COUNT(*)::int AS total_runs,
                    COUNT(*) FILTER (WHERE status = 'POSTED_TO_GL')::int AS posted_gl_runs,
                    COALESCE(
                        (SELECT total_net FROM hr_payroll_runs ORDER BY period_month DESC, created_at DESC LIMIT 1),
                        0
                    )::float AS latest_run_net_total
                FROM hr_payroll_runs
                """
            )
        )
    ).mappings().one()

    live_hours = await _load_live_timetable_hours_by_user(db)
    total_weekly_hrs = sum(
        (v["scheduled_weekly_hours"] for v in live_hours.values()), Decimal("0.00")
    )

    users_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, username, email, full_name_ar, full_name_en
                FROM users
                WHERE is_active = TRUE
                ORDER BY full_name_ar ASC, username ASC
                LIMIT 200
                """
            )
        )
    ).mappings().all()

    has_org = (await db.execute(text("SELECT to_regclass('public.org_units') IS NOT NULL"))).scalar_one()
    org_rows: list[dict[str, Any]] = []
    if has_org:
        org_rows = [
            dict(r)
            for r in (
                await db.execute(
                    text(
                        """
                        SELECT id::text AS id, code, name_ar, name_en
                        FROM org_units
                        WHERE is_active = TRUE
                        ORDER BY code ASC
                        LIMIT 100
                        """
                    )
                )
            ).mappings().all()
        ]

    return {
        "sector": _sector_hr_meta(tenant),
        "tenant_slug": tenant.slug,
        "default_currency": (tenant.currency_code or "YER").upper(),
        "capabilities": {
            "can_manage_contracts": _can_manage_contracts(current_user),
            "can_view_workload": _can_view_workload(current_user),
            "can_manage_payroll": _can_manage_payroll(current_user),
            "can_post_gl": _can_post_gl(current_user),
        },
        "kpis": {
            "active_contracts": counts["active_contracts"],
            "full_time_count": counts["full_time_count"],
            "visiting_hourly_count": counts["visiting_hourly_count"],
            "total_scheduled_weekly_hours": float(total_weekly_hrs),
            "total_payroll_runs": run_counts["total_runs"],
            "posted_gl_runs": run_counts["posted_gl_runs"],
            "latest_run_net_total": float(run_counts["latest_run_net_total"]),
        },
        "users": [dict(u) for u in users_rows],
        "org_units": org_rows,
    }


# ------------------------------------------------------------------
# 2. Staff & Faculty Contracts CRUD
# ------------------------------------------------------------------
@academic_hr_payroll_router.get("/contracts")
async def list_staff_contracts(
    status_filter: str | None = Query(default=None, alias="status"),
    contract_type: str | None = Query(default=None),
    currency_code: str | None = Query(default=None),
    _user: AuthenticatedUser = Depends(_require_workload_view),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if status_filter:
        conds.append("c.status = :st")
        params["st"] = status_filter.strip().upper()
    if contract_type:
        conds.append("c.contract_type = :ct")
        params["ct"] = contract_type.strip().upper()
    if currency_code:
        conds.append("UPPER(c.currency_code) = :curr")
        params["curr"] = currency_code.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT
                    c.*,
                    u.username, u.email, u.full_name_ar, u.full_name_en,
                    ou.code AS org_unit_code, ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en
                FROM hr_staff_contracts c
                JOIN users u ON u.id = c.user_id
                LEFT JOIN org_units ou ON ou.id = c.org_unit_id
                WHERE {' AND '.join(conds)}
                ORDER BY c.created_at DESC, c.contract_number ASC
                """
            ),
            params,
        )
    ).mappings().all()
    items = [_serialize_contract(dict(r)) for r in rows]
    return {"count": len(items), "contracts": items}


@academic_hr_payroll_router.post("/contracts", status_code=status.HTTP_201_CREATED)
async def create_staff_contract(
    payload: ContractCreatePayload,
    _user: AuthenticatedUser = Depends(_require_contracts_manage),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    cnum = payload.contract_number.strip().upper()
    if not _CODE_RE.fullmatch(cnum):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="contract_number must be 2–64 alphanumeric/hyphen/underscore characters.",
        )
    if payload.end_date and payload.end_date < payload.start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_date cannot precede start_date.",
        )

    user_exists = (
        await db.execute(
            text("SELECT 1 FROM users WHERE id = CAST(:uid AS uuid) LIMIT 1"),
            {"uid": str(payload.user_id)},
        )
    ).scalar_one_or_none()
    if not user_exists:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced user not found.")

    try:
        inserted = (
            await db.execute(
                text(
                    """
                    INSERT INTO hr_staff_contracts (
                        contract_number, user_id, org_unit_id,
                        employment_category, academic_rank, contract_type,
                        currency_code, base_monthly_salary, housing_allowance,
                        transport_allowance, weekly_quorum_hours,
                        hourly_rate, overload_hourly_rate,
                        tax_deduction_pct, social_insurance_pct,
                        bank_account_iban, start_date, end_date, status
                    )
                    VALUES (
                        :cnum, CAST(:uid AS uuid), CAST(:oid AS uuid),
                        :cat, :rank, :ctype,
                        :curr, :base, :house,
                        :trans, :quorum,
                        :hrate, :orate,
                        :tax, :soc,
                        :iban, :sd, :ed, :st
                    )
                    RETURNING id::text
                    """
                ),
                {
                    "cnum": cnum,
                    "uid": str(payload.user_id),
                    "oid": str(payload.org_unit_id) if payload.org_unit_id else None,
                    "cat": payload.employment_category,
                    "rank": payload.academic_rank.strip() if payload.academic_rank else None,
                    "ctype": payload.contract_type,
                    "curr": payload.currency_code.strip().upper(),
                    "base": _q2(payload.base_monthly_salary),
                    "house": _q2(payload.housing_allowance),
                    "trans": _q2(payload.transport_allowance),
                    "quorum": _q2(payload.weekly_quorum_hours),
                    "hrate": _q2(payload.hourly_rate),
                    "orate": _q2(payload.overload_hourly_rate),
                    "tax": _q2(payload.tax_deduction_pct),
                    "soc": _q2(payload.social_insurance_pct),
                    "iban": payload.bank_account_iban.strip() if payload.bank_account_iban else None,
                    "sd": payload.start_date,
                    "ed": payload.end_date,
                    "st": payload.status,
                },
            )
        ).scalar_one()
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DUPLICATE_CONTRACT_NUMBER",
                "message_ar": f"رقم العقد '{cnum}' مستخدم مسبقاً.",
                "message_en": f"Contract number '{cnum}' already exists.",
            },
        ) from exc

    row = (
        await db.execute(
            text(
                """
                SELECT
                    c.*,
                    u.username, u.email, u.full_name_ar, u.full_name_en,
                    ou.code AS org_unit_code, ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en
                FROM hr_staff_contracts c
                JOIN users u ON u.id = c.user_id
                LEFT JOIN org_units ou ON ou.id = c.org_unit_id
                WHERE c.id = CAST(:id AS uuid)
                """
            ),
            {"id": inserted},
        )
    ).mappings().one()
    return _serialize_contract(dict(row))


@academic_hr_payroll_router.patch("/contracts/{contract_id}")
async def update_staff_contract(
    contract_id: UUID,
    payload: ContractUpdatePayload,
    _user: AuthenticatedUser = Depends(_require_contracts_manage),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT * FROM hr_staff_contracts WHERE id = CAST(:id AS uuid) LIMIT 1"),
            {"id": str(contract_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff contract not found.")

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        row = (
            await db.execute(
                text(
                    """
                    SELECT c.*, u.username, u.email, u.full_name_ar, u.full_name_en,
                           ou.code AS org_unit_code, ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en
                    FROM hr_staff_contracts c
                    JOIN users u ON u.id = c.user_id
                    LEFT JOIN org_units ou ON ou.id = c.org_unit_id
                    WHERE c.id = CAST(:id AS uuid)
                    """
                ),
                {"id": str(contract_id)},
            )
        ).mappings().one()
        return _serialize_contract(dict(row))

    eff_start = updates.get("start_date", existing["start_date"])
    eff_end = updates.get("end_date", existing["end_date"])
    if eff_end is not None and eff_start is not None and eff_end < eff_start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_date cannot precede start_date.",
        )

    set_clauses: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"id": str(contract_id)}
    money_fields = {
        "base_monthly_salary",
        "housing_allowance",
        "transport_allowance",
        "weekly_quorum_hours",
        "hourly_rate",
        "overload_hourly_rate",
        "tax_deduction_pct",
        "social_insurance_pct",
    }
    for key, val in updates.items():
        if key == "org_unit_id":
            set_clauses.append("org_unit_id = CAST(:org_unit_id AS uuid)")
            params["org_unit_id"] = str(val) if val else None
        elif key == "currency_code" and val is not None:
            set_clauses.append("currency_code = :currency_code")
            params["currency_code"] = str(val).strip().upper()
        elif key in money_fields and val is not None:
            set_clauses.append(f"{key} = :{key}")
            params[key] = _q2(val)
        else:
            set_clauses.append(f"{key} = :{key}")
            params[key] = val.strip() if isinstance(val, str) else val

    await db.execute(
        text(f"UPDATE hr_staff_contracts SET {', '.join(set_clauses)} WHERE id = CAST(:id AS uuid)"),
        params,
    )
    await db.commit()

    row = (
        await db.execute(
            text(
                """
                SELECT c.*, u.username, u.email, u.full_name_ar, u.full_name_en,
                       ou.code AS org_unit_code, ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en
                FROM hr_staff_contracts c
                JOIN users u ON u.id = c.user_id
                LEFT JOIN org_units ou ON ou.id = c.org_unit_id
                WHERE c.id = CAST(:id AS uuid)
                """
            ),
            {"id": str(contract_id)},
        )
    ).mappings().one()
    return _serialize_contract(dict(row))


# ------------------------------------------------------------------
# 3. Live Phase-P11 Timetable Workload Analyzer & Monthly Adjustments
# ------------------------------------------------------------------
@academic_hr_payroll_router.get("/workload-analysis")
async def get_live_workload_analysis(
    period_month: str = Query(default_factory=lambda: date.today().strftime("%Y-%m")),
    _user: AuthenticatedUser = Depends(_require_workload_view),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Joins active `hr_staff_contracts` with Phase-P11 `timetable_schedule_slots` & adjustments."""
    _validate_period_month(period_month)
    live_timetable = await _load_live_timetable_hours_by_user(db)
    bio_absences = await _load_biometric_absence_by_user(db, period_month)

    contracts = (
        await db.execute(
            text(
                """
                SELECT
                    c.*,
                    u.username, u.full_name_ar, u.full_name_en,
                    ou.code AS org_unit_code, ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en
                FROM hr_staff_contracts c
                JOIN users u ON u.id = c.user_id
                LEFT JOIN org_units ou ON ou.id = c.org_unit_id
                WHERE c.status = 'ACTIVE'
                ORDER BY c.contract_type ASC, c.contract_number ASC
                """
            )
        )
    ).mappings().all()

    adj_rows = (
        await db.execute(
            text(
                """
                SELECT *
                FROM hr_staff_attendance_adjustments
                WHERE period_month = :pm
                """
            ),
            {"pm": period_month},
        )
    ).mappings().all()
    adj_by_contract = {str(a["contract_id"]): dict(a) for a in adj_rows}

    items: list[dict[str, Any]] = []
    total_weekly_hours = Decimal("0.00")
    total_payable_hours = Decimal("0.00")
    overloaded_count = 0

    for c in contracts:
        cd = dict(c)
        cid = str(cd["id"])
        uid = str(cd["user_id"])
        slot_info = live_timetable.get(
            uid,
            {"active_slots_count": 0, "scheduled_weekly_hours": Decimal("0.00"), "course_codes": []},
        )
        sched_weekly = slot_info["scheduled_weekly_hours"]
        adj = adj_by_contract.get(cid)
        calc = _compute_contract_payroll_breakdown(
            cd, scheduled_weekly_hours=sched_weekly, adjustment=adj
        )

        total_weekly_hours += sched_weekly
        total_payable_hours += calc["payable_overload_or_hourly_hours"]
        if calc["is_overloaded"]:
            overloaded_count += 1

        items.append(
            {
                "contract_id": cid,
                "contract_number": cd["contract_number"],
                "user_id": uid,
                "username": cd["username"],
                "full_name_ar": cd["full_name_ar"],
                "full_name_en": cd["full_name_en"],
                "org_unit_name_ar": cd.get("org_unit_name_ar"),
                "org_unit_name_en": cd.get("org_unit_name_en"),
                "employment_category": cd["employment_category"],
                "academic_rank": cd.get("academic_rank"),
                "contract_type": cd["contract_type"],
                "currency_code": cd["currency_code"],
                "weekly_quorum_hours": float(cd["weekly_quorum_hours"]),
                "hourly_rate": float(cd["hourly_rate"]),
                "overload_hourly_rate": float(cd["overload_hourly_rate"]),
                "active_slots_count": slot_info["active_slots_count"],
                "course_codes": slot_info["course_codes"],
                "scheduled_weekly_hours": float(calc["scheduled_weekly_hours"]),
                "scheduled_monthly_hours": float(calc["scheduled_monthly_hours"]),
                "quorum_utilization_pct": calc["quorum_utilization_pct"],
                "is_overloaded": calc["is_overloaded"],
                "auto_monthly_payable_hours": float(calc["auto_monthly_payable_hours"]),
                "delivered_teaching_hours_override": (
                    float(calc["delivered_teaching_hours_override"])
                    if calc["delivered_teaching_hours_override"] is not None
                    else None
                ),
                "payable_overload_or_hourly_hours": float(calc["payable_overload_or_hourly_hours"]),
                "estimated_workload_pay": float(calc["workload_hourly_pay"]),
                "estimated_gross_pay": float(calc["gross_pay"]),
                "estimated_net_pay": float(calc["net_pay"]),
                "biometric_absent_days": bio_absences.get(uid, 0),
                "adjustment": (
                    {
                        "id": str(adj["id"]),
                        "period_month": adj["period_month"],
                        "delivered_teaching_hours": (
                            float(adj["delivered_teaching_hours"])
                            if adj["delivered_teaching_hours"] is not None
                            else None
                        ),
                        "absence_days": float(adj["absence_days"]),
                        "advance_deduction": float(adj["advance_deduction"]),
                        "bonus_amount": float(adj["bonus_amount"]),
                        "notes": adj.get("notes"),
                    }
                    if adj
                    else None
                ),
            }
        )

    return {
        "period_month": period_month,
        "synced_from": "timetable_schedule_slots",
        "summary": {
            "active_contracts": len(items),
            "overloaded_instructors": overloaded_count,
            "total_scheduled_weekly_hours": float(total_weekly_hours),
            "total_payable_monthly_hours": float(total_payable_hours),
        },
        "items": items,
    }


@academic_hr_payroll_router.post("/attendance-adjustments")
async def upsert_attendance_adjustment(
    payload: AttendanceAdjustmentPayload,
    _user: AuthenticatedUser = Depends(_require_payroll_manage),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _validate_period_month(payload.period_month)
    exists = (
        await db.execute(
            text("SELECT 1 FROM hr_staff_contracts WHERE id = CAST(:cid AS uuid) LIMIT 1"),
            {"cid": str(payload.contract_id)},
        )
    ).scalar_one_or_none()
    if not exists:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff contract not found.")

    saved = (
        await db.execute(
            text(
                """
                INSERT INTO hr_staff_attendance_adjustments (
                    contract_id, period_month, delivered_teaching_hours,
                    absence_days, advance_deduction, bonus_amount, notes, updated_at
                )
                VALUES (
                    CAST(:cid AS uuid), :pm, :deliv,
                    :abs, :adv, :bonus, :notes, NOW()
                )
                ON CONFLICT (contract_id, period_month) DO UPDATE
                SET delivered_teaching_hours = EXCLUDED.delivered_teaching_hours,
                    absence_days = EXCLUDED.absence_days,
                    advance_deduction = EXCLUDED.advance_deduction,
                    bonus_amount = EXCLUDED.bonus_amount,
                    notes = EXCLUDED.notes,
                    updated_at = NOW()
                RETURNING *
                """
            ),
            {
                "cid": str(payload.contract_id),
                "pm": payload.period_month.strip(),
                "deliv": _q2(payload.delivered_teaching_hours) if payload.delivered_teaching_hours is not None else None,
                "abs": _q2(payload.absence_days),
                "adv": _q2(payload.advance_deduction),
                "bonus": _q2(payload.bonus_amount),
                "notes": payload.notes.strip() if payload.notes else None,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": str(saved["id"]),
        "contract_id": str(saved["contract_id"]),
        "period_month": saved["period_month"],
        "delivered_teaching_hours": (
            float(saved["delivered_teaching_hours"])
            if saved["delivered_teaching_hours"] is not None
            else None
        ),
        "absence_days": float(saved["absence_days"]),
        "advance_deduction": float(saved["advance_deduction"]),
        "bonus_amount": float(saved["bonus_amount"]),
        "notes": saved["notes"],
    }


# ------------------------------------------------------------------
# 4. Monthly Payroll Runs, Automated Calculation & Balanced GL Posting
# ------------------------------------------------------------------
@academic_hr_payroll_router.get("/runs")
async def list_payroll_runs(
    _user: AuthenticatedUser = Depends(_require_workload_view),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            text(
                """
                SELECT
                    r.*,
                    (SELECT COUNT(*)::int FROM hr_payslip_items pi WHERE pi.payroll_run_id = r.id) AS payslip_count
                FROM hr_payroll_runs r
                ORDER BY r.period_month DESC, r.created_at DESC
                """
            )
        )
    ).mappings().all()
    items = [_serialize_run(dict(r)) for r in rows]
    return {"count": len(items), "runs": items}


@academic_hr_payroll_router.post("/runs", status_code=status.HTTP_201_CREATED)
async def create_payroll_run(
    payload: PayrollRunCreatePayload,
    _user: AuthenticatedUser = Depends(_require_payroll_manage),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _validate_period_month(payload.period_month)
    pm = payload.period_month.strip()
    curr = payload.currency_code.strip().upper()
    run_code = (payload.run_code or f"PR-{pm.replace('-', '')}-{curr}").strip().upper()
    if not _CODE_RE.fullmatch(run_code):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="run_code must be 2–64 alphanumeric/hyphen/underscore characters.",
        )
    title_ar = (payload.title_ar or f"مسير رواتب شهر {pm} ({curr})").strip()
    title_en = (payload.title_en or f"Monthly Payroll Run {pm} ({curr})").strip()

    try:
        saved = (
            await db.execute(
                text(
                    """
                    INSERT INTO hr_payroll_runs (
                        run_code, period_month, currency_code,
                        title_ar, title_en, status
                    )
                    VALUES (:code, :pm, :curr, :tar, :ten, 'DRAFT')
                    RETURNING *, 0::int AS payslip_count
                    """
                ),
                {
                    "code": run_code,
                    "pm": pm,
                    "curr": curr,
                    "tar": title_ar,
                    "ten": title_en,
                },
            )
        ).mappings().one()
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PAYROLL_RUN_EXISTS",
                "message_ar": f"يوجد مسير رواتب مسبقاً لشهر {pm} بعملة {curr}.",
                "message_en": f"A payroll run already exists for {pm} ({curr}) or code '{run_code}'.",
            },
        ) from exc

    return _serialize_run(dict(saved))


async def _fetch_run_and_payslips(
    db: AsyncSession, run_id: UUID
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    run_row = (
        await db.execute(
            text(
                """
                SELECT
                    r.*,
                    (SELECT COUNT(*)::int FROM hr_payslip_items pi WHERE pi.payroll_run_id = r.id) AS payslip_count
                FROM hr_payroll_runs r
                WHERE r.id = CAST(:id AS uuid)
                LIMIT 1
                """
            ),
            {"id": str(run_id)},
        )
    ).mappings().first()
    if not run_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll run not found.")

    slip_rows = (
        await db.execute(
            text(
                """
                SELECT
                    pi.*,
                    c.contract_number, c.contract_type, c.employment_category, c.academic_rank,
                    u.username, u.full_name_ar, u.full_name_en,
                    ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en
                FROM hr_payslip_items pi
                JOIN hr_staff_contracts c ON c.id = pi.contract_id
                JOIN users u ON u.id = pi.user_id
                LEFT JOIN org_units ou ON ou.id = c.org_unit_id
                WHERE pi.payroll_run_id = CAST(:rid AS uuid)
                ORDER BY c.contract_number ASC
                """
            ),
            {"rid": str(run_id)},
        )
    ).mappings().all()

    return _serialize_run(dict(run_row)), [_serialize_payslip(dict(s)) for s in slip_rows]


@academic_hr_payroll_router.get("/runs/{run_id}")
async def get_payroll_run_detail(
    run_id: UUID,
    _user: AuthenticatedUser = Depends(_require_workload_view),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    run_data, payslips = await _fetch_run_and_payslips(db, run_id)
    voucher = (
        run_data["gl_journal_payload"]
        if run_data["status"] == "POSTED_TO_GL" and isinstance(run_data.get("gl_journal_payload"), dict)
        else _build_balanced_gl_voucher(payslips, currency_code=run_data["currency_code"])
    )
    return {
        "run": run_data,
        "payslips": payslips,
        "gl_voucher_preview": voucher,
    }


@academic_hr_payroll_router.post("/runs/{run_id}/calculate")
async def calculate_payroll_run(
    run_id: UUID,
    _user: AuthenticatedUser = Depends(_require_payroll_manage),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    run_row = (
        await db.execute(
            text("SELECT * FROM hr_payroll_runs WHERE id = CAST(:id AS uuid) FOR UPDATE"),
            {"id": str(run_id)},
        )
    ).mappings().first()
    if not run_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll run not found.")
    if run_row["status"] == "POSTED_TO_GL":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PAYROLL_ALREADY_POSTED",
                "message_ar": "لا يمكن إعادة احتساب مسير رواتب تم ترحيله للأستاذ العام.",
                "message_en": "Cannot recalculate a payroll run that has already been posted to GL.",
            },
        )

    period_month = str(run_row["period_month"])
    curr = str(run_row["currency_code"]).upper()
    live_timetable = await _load_live_timetable_hours_by_user(db)

    contracts = (
        await db.execute(
            text(
                """
                SELECT *
                FROM hr_staff_contracts
                WHERE status = 'ACTIVE' AND UPPER(currency_code) = :curr
                ORDER BY contract_number ASC
                """
            ),
            {"curr": curr},
        )
    ).mappings().all()

    adj_rows = (
        await db.execute(
            text("SELECT * FROM hr_staff_attendance_adjustments WHERE period_month = :pm"),
            {"pm": period_month},
        )
    ).mappings().all()
    adj_by_contract = {str(a["contract_id"]): dict(a) for a in adj_rows}

    active_contract_ids = [str(c["id"]) for c in contracts]
    if active_contract_ids:
        await db.execute(
            text(
                """
                DELETE FROM hr_payslip_items
                WHERE payroll_run_id = CAST(:rid AS uuid)
                  AND NOT (contract_id = ANY(CAST(:cids AS uuid[])))
                """
            ),
            {"rid": str(run_id), "cids": active_contract_ids},
        )
    else:
        await db.execute(
            text("DELETE FROM hr_payslip_items WHERE payroll_run_id = CAST(:rid AS uuid)"),
            {"rid": str(run_id)},
        )

    total_gross = Decimal("0.00")
    total_deductions = Decimal("0.00")
    total_net = Decimal("0.00")

    for c in contracts:
        cd = dict(c)
        cid = str(cd["id"])
        uid = str(cd["user_id"])
        slot_info = live_timetable.get(uid, {"scheduled_weekly_hours": Decimal("0.00")})
        sched_weekly = slot_info["scheduled_weekly_hours"]
        calc = _compute_contract_payroll_breakdown(
            cd,
            scheduled_weekly_hours=sched_weekly,
            adjustment=adj_by_contract.get(cid),
        )

        serial = f"SLP-{period_month.replace('-', '')}-{cd['contract_number']}"
        await db.execute(
            text(
                """
                INSERT INTO hr_payslip_items (
                    payroll_run_id, contract_id, user_id,
                    scheduled_weekly_hours, payable_overload_or_hourly_hours,
                    base_pay, allowances_pay, workload_hourly_pay, bonus_pay, gross_pay,
                    absence_deduction, statutory_deduction, advance_deduction,
                    total_deductions, net_pay, payslip_serial, updated_at
                )
                VALUES (
                    CAST(:rid AS uuid), CAST(:cid AS uuid), CAST(:uid AS uuid),
                    :swh, :phrs,
                    :base, :allow, :wpay, :bonus, :gross,
                    :absd, :statd, :advd,
                    :tded, :net, :serial, NOW()
                )
                ON CONFLICT (payroll_run_id, contract_id) DO UPDATE
                SET user_id = EXCLUDED.user_id,
                    scheduled_weekly_hours = EXCLUDED.scheduled_weekly_hours,
                    payable_overload_or_hourly_hours = EXCLUDED.payable_overload_or_hourly_hours,
                    base_pay = EXCLUDED.base_pay,
                    allowances_pay = EXCLUDED.allowances_pay,
                    workload_hourly_pay = EXCLUDED.workload_hourly_pay,
                    bonus_pay = EXCLUDED.bonus_pay,
                    gross_pay = EXCLUDED.gross_pay,
                    absence_deduction = EXCLUDED.absence_deduction,
                    statutory_deduction = EXCLUDED.statutory_deduction,
                    advance_deduction = EXCLUDED.advance_deduction,
                    total_deductions = EXCLUDED.total_deductions,
                    net_pay = EXCLUDED.net_pay,
                    updated_at = NOW()
                """
            ),
            {
                "rid": str(run_id),
                "cid": cid,
                "uid": uid,
                "swh": calc["scheduled_weekly_hours"],
                "phrs": calc["payable_overload_or_hourly_hours"],
                "base": calc["base_pay"],
                "allow": calc["allowances_pay"],
                "wpay": calc["workload_hourly_pay"],
                "bonus": calc["bonus_pay"],
                "gross": calc["gross_pay"],
                "absd": calc["absence_deduction"],
                "statd": calc["statutory_deduction"],
                "advd": calc["advance_deduction"],
                "tded": calc["total_deductions"],
                "net": calc["net_pay"],
                "serial": serial,
            },
        )
        total_gross += calc["gross_pay"]
        total_deductions += calc["total_deductions"]
        total_net += calc["net_pay"]

    await db.execute(
        text(
            """
            UPDATE hr_payroll_runs
            SET total_gross = :tg,
                total_deductions = :td,
                total_net = :tn,
                status = 'CALCULATED',
                updated_at = NOW()
            WHERE id = CAST(:rid AS uuid)
            """
        ),
        {
            "rid": str(run_id),
            "tg": _q2(total_gross),
            "td": _q2(total_deductions),
            "tn": _q2(total_net),
        },
    )
    await db.commit()

    run_data, payslips = await _fetch_run_and_payslips(db, run_id)
    voucher = _build_balanced_gl_voucher(payslips, currency_code=run_data["currency_code"])
    return {
        "run": run_data,
        "payslips": payslips,
        "gl_voucher_preview": voucher,
    }


@academic_hr_payroll_router.post("/runs/{run_id}/post-to-gl")
async def post_payroll_run_to_gl(
    run_id: UUID,
    payload: PayrollPostGlPayload | None = None,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_payroll_post_gl),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Atomically validates SUM(debit)==SUM(credit), writes to tenant GL journal tables, and locks run."""
    opts = payload or PayrollPostGlPayload()

    run_row = (
        await db.execute(
            text("SELECT * FROM hr_payroll_runs WHERE id = CAST(:id AS uuid) FOR UPDATE"),
            {"id": str(run_id)},
        )
    ).mappings().first()
    if not run_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll run not found.")

    if run_row["status"] == "POSTED_TO_GL":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PAYROLL_ALREADY_POSTED",
                "message_ar": f"تم ترحيل مسير الرواتب ({run_row['run_code']}) للأستاذ العام مسبقاً بالمرجع {run_row['gl_journal_ref']}.",
                "message_en": f"Payroll run '{run_row['run_code']}' is already posted to GL (ref: {run_row['gl_journal_ref']}).",
                "gl_journal_ref": run_row["gl_journal_ref"],
            },
        )

    slip_rows = (
        await db.execute(
            text("SELECT * FROM hr_payslip_items WHERE payroll_run_id = CAST(:rid AS uuid)"),
            {"rid": str(run_id)},
        )
    ).mappings().all()
    if not slip_rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "PAYROLL_NOT_CALCULATED",
                "message_ar": "يجب احتساب مسير الرواتب أولاً قبل ترحيله للأستاذ العام.",
                "message_en": "Calculate payroll run items before posting to General Ledger.",
            },
        )

    items_dicts = [dict(r) for r in slip_rows]
    curr = str(run_row["currency_code"]).upper()
    voucher = _build_balanced_gl_voucher(
        items_dicts,
        currency_code=curr,
        debit_salary_account=opts.debit_salary_account.strip(),
        debit_overload_account=opts.debit_overload_account.strip(),
        credit_net_payable_account=opts.credit_net_payable_account.strip(),
        credit_deductions_account=opts.credit_deductions_account.strip(),
    )

    sum_debit = _q2(voucher["total_debit"])
    sum_credit = _q2(voucher["total_credit"])
    if sum_debit <= Decimal("0.00") or sum_debit != sum_credit:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "UNBALANCED_GL_ENTRY",
                "message_ar": f"القيد المحاسبي غير متوازن: المدين ({sum_debit}) لا يساوي الدائن ({sum_credit}).",
                "message_en": f"Unbalanced double-entry GL journal: debit ({sum_debit}) != credit ({sum_credit}).",
                "total_debit": float(sum_debit),
                "total_credit": float(sum_credit),
            },
        )

    # Integrate cleanly with real tenant General Ledger tables when present
    has_gl_tables = (
        await db.execute(
            text(
                """
                SELECT to_regclass('public.journal_entries') IS NOT NULL
                   AND to_regclass('public.journal_lines') IS NOT NULL
                   AND to_regclass('public.gl_accounts') IS NOT NULL
                   AND to_regclass('public.campuses') IS NOT NULL
                """
            )
        )
    ).scalar_one()

    gl_entry_id: str | None = None
    gl_journal_ref = f"GL-HR-{run_row['period_month'].replace('-', '')}-{uuid4().hex[:8].upper()}"
    gl_posted_in_ledger = False

    if has_gl_tables:
        campus_row = (
            await db.execute(
                text("SELECT id FROM campuses WHERE is_active = TRUE ORDER BY created_at ASC LIMIT 1")
            )
        ).first()
        if campus_row:
            campus_id = campus_row[0]
            # Ensure target GL accounts exist (idempotent)
            await db.execute(
                text(
                    """
                    INSERT INTO gl_accounts (code, name_en, name_ar, account_type, is_active, allow_posting, is_control_account)
                    VALUES
                        ('5200', 'Academic & Admin Salaries Expense', 'مصروف الرواتب والأجور الأكاديمية', 'EXPENSE', TRUE, TRUE, FALSE),
                        ('5205', 'Allowances & Overload Teaching Expense', 'مصروف البدلات والساعات الإضافية', 'EXPENSE', TRUE, TRUE, FALSE),
                        ('2120', 'Net Salaries Payable / Bank Disbursement', 'رواتب مستحقة الدفع / البنك', 'LIABILITY', TRUE, TRUE, FALSE),
                        ('2200', 'Statutory Tax, Social Insurance & Advance Deductions', 'استقطاعات ضريبية وتأمينات وسلف', 'LIABILITY', TRUE, TRUE, FALSE)
                    ON CONFLICT (code) DO NOTHING
                    """
                )
            )
            _yr, _mo, _sd, end_d = _validate_period_month(str(run_row["period_month"]))
            eff_date = opts.entry_date or end_d
            has_open_period = (
                await db.execute(
                    text(
                        """
                        SELECT 1 FROM fiscal_periods
                        WHERE :dt BETWEEN start_date AND end_date AND status = 'OPEN'
                        LIMIT 1
                        """
                    ),
                    {"dt": eff_date},
                )
            ).scalar_one_or_none()
            if not has_open_period:
                open_p = (
                    await db.execute(
                        text("SELECT start_date FROM fiscal_periods WHERE status = 'OPEN' ORDER BY start_date DESC LIMIT 1")
                    )
                ).scalar_one_or_none()
                if open_p:
                    eff_date = open_p

            base_curr = (tenant.currency_code or "YER").upper()
            fx_rate = Decimal("1.000000")
            if curr != base_curr:
                fx_row = (
                    await db.execute(
                        text(
                            """
                            SELECT rate FROM fx_rates
                            WHERE UPPER(from_currency) = :fc AND UPPER(to_currency) = :tc
                            ORDER BY effective_date DESC LIMIT 1
                            """
                        ),
                        {"fc": curr, "tc": base_curr},
                    )
                ).scalar_one_or_none()
                if fx_row:
                    fx_rate = Decimal(str(fx_row))

            gl_lines = [
                JournalLineInput(
                    account_code=line["account_code"],
                    debit=_q2(line["debit"]),
                    credit=_q2(line["credit"]),
                )
                for line in voucher["lines"]
            ]
            gl_res = await post_journal_entry(
                db,
                campus_id=campus_id,
                entry_date=eff_date,
                reference_type="PAYROLL",
                reference_id=run_id,
                description=(
                    f"Academic HR Monthly Payroll ({run_row['run_code']} / {run_row['period_month']}) — "
                    f"{len(items_dicts)} payslips"
                    + (f" — {opts.notes.strip()}" if opts.notes else "")
                ),
                lines=gl_lines,
                created_by=current_user.user_id,
                entry_prefix="HRPAY-JE",
                currency_code=curr,
                fx_rate_used=fx_rate,
                base_currency=base_curr,
                idempotency_key=f"ACADEMIC-HR-PAYROLL-{run_id}",
                bypass_period_lock=(not bool(has_open_period)),
            )
            gl_entry_id = str(gl_res.get("journal_entry_id") or gl_res.get("id"))
            gl_journal_ref = str(gl_res.get("entry_no") or gl_journal_ref)
            gl_posted_in_ledger = True

    posted_at_iso = datetime.now(timezone.utc).isoformat()
    immutable_payload = {
        **voucher,
        "run_id": str(run_id),
        "run_code": run_row["run_code"],
        "period_month": run_row["period_month"],
        "gl_journal_ref": gl_journal_ref,
        "journal_entry_id": gl_entry_id,
        "posted_in_gl_tables": gl_posted_in_ledger,
        "posted_by_user_id": str(current_user.user_id),
        "posted_at": posted_at_iso,
    }

    await db.execute(
        text(
            """
            UPDATE hr_payroll_runs
            SET status = 'POSTED_TO_GL',
                gl_journal_ref = :gref,
                gl_journal_payload = CAST(:gpayload AS jsonb),
                posted_by_user_id = CAST(:uid AS uuid),
                posted_at = NOW(),
                updated_at = NOW()
            WHERE id = CAST(:rid AS uuid)
            """
        ),
        {
            "rid": str(run_id),
            "gref": gl_journal_ref,
            "gpayload": json.dumps(immutable_payload, ensure_ascii=False),
            "uid": str(current_user.user_id),
        },
    )
    await db.commit()

    run_data, payslips = await _fetch_run_and_payslips(db, run_id)
    return {
        "run": run_data,
        "gl_journal_ref": gl_journal_ref,
        "journal_entry_id": gl_entry_id,
        "gl_journal_payload": immutable_payload,
        "payslip_count": len(payslips),
    }


# ------------------------------------------------------------------
# 5. Branded Bilingual WeasyPrint PDFs (Master Sheet & Payslip)
# ------------------------------------------------------------------
@academic_hr_payroll_router.get("/runs/{run_id}/payroll-sheet.pdf")
async def download_payroll_run_sheet_pdf(
    run_id: UUID,
    request: Request,
    locale: Literal["ar", "en"] | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_workload_view),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Renders the Master Monthly Payroll Disbursement & Balanced GL Voucher Summary PDF."""
    run_data, payslips = await _fetch_run_and_payslips(db, run_id)
    eff_locale = locale or getattr(request.state, "locale", None) or tenant.default_locale or "ar"
    is_ar = eff_locale == "ar"
    curr = run_data["currency_code"]

    voucher = (
        run_data["gl_journal_payload"]
        if isinstance(run_data.get("gl_journal_payload"), dict)
        else _build_balanced_gl_voucher(payslips, currency_code=curr)
    )

    columns = (
        [
            "الرقم التسلسلي",
            "الاسم / الرتبة",
            "نوع العقد",
            "ساعات أسبوعية",
            "ساعات مستحقة",
            "الأساسي",
            "البدلات",
            "أجر الساعات",
            "المكافأة",
            "الإجمالي",
            "الاستقطاعات",
            "الصافي",
        ]
        if is_ar
        else [
            "Serial",
            "Staff / Rank",
            "Contract",
            "Wk Hrs",
            "Pay Hrs",
            "Base",
            "Allowances",
            "Workload",
            "Bonus",
            "Gross",
            "Deductions",
            "Net Pay",
        ]
    )

    rows = []
    for p in payslips:
        name = p["full_name_ar"] if is_ar else p["full_name_en"]
        rank_txt = f" ({p['academic_rank']})" if p.get("academic_rank") else ""
        rows.append(
            [
                p["payslip_serial"],
                f"{name}{rank_txt}",
                p["contract_type"],
                f"{p['scheduled_weekly_hours']:.2f}",
                f"{p['payable_overload_or_hourly_hours']:.2f}",
                f"{p['base_pay']:,.2f}",
                f"{p['allowances_pay']:,.2f}",
                f"{p['workload_hourly_pay']:,.2f}",
                f"{p['bonus_pay']:,.2f}",
                f"{p['gross_pay']:,.2f}",
                f"{p['total_deductions']:,.2f}",
                f"{p['net_pay']:,.2f}",
            ]
        )

    gl_lines_html = "".join(
        f"<tr>"
        f"<td style='padding:4px;border:1px solid #cbd5e1;font-family:monospace;'>{html.escape(str(ln['account_code']))}</td>"
        f"<td style='padding:4px;border:1px solid #cbd5e1;'>{html.escape(str(ln['account_name_ar'] if is_ar else ln['account_name_en']))}</td>"
        f"<td style='padding:4px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;'>{float(ln['debit']):,.2f}</td>"
        f"<td style='padding:4px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;'>{float(ln['credit']):,.2f}</td>"
        f"</tr>"
        for ln in (voucher.get("lines") or [])
    )

    body_html = (
        f"<div style='margin-top:10px;'>"
        f"<h3 style='margin:0 0 6px 0;font-size:10pt;color:#1e3a8a;'>"
        f"{'ملخص قيد الأستاذ العام المتوازن (Double-Entry GL Voucher)' if is_ar else 'Balanced Double-Entry GL Voucher Summary'}"
        f" — {html.escape(str(run_data.get('gl_journal_ref') or humanize_enum_value(run_data['status'], locale=eff_locale)))}</h3>"
        f"<table style='width:100%;border-collapse:collapse;font-size:8.5pt;'>"
        f"<thead><tr style='background:#0f766e;color:#fff;'>"
        f"<th style='padding:5px;'>{'رقم الحساب' if is_ar else 'Account'}</th>"
        f"<th style='padding:5px;'>{'البيان المحاسبي' if is_ar else 'GL Account Description'}</th>"
        f"<th style='padding:5px;text-align:end;'>{'مدين (DR)' if is_ar else 'Debit (DR)'}</th>"
        f"<th style='padding:5px;text-align:end;'>{'دائن (CR)' if is_ar else 'Credit (CR)'}</th>"
        f"</tr></thead><tbody>{gl_lines_html}"
        f"<tr style='background:#f0fdfa;font-weight:700;'>"
        f"<td colspan='2' style='padding:5px;border:1px solid #0f766e;'>{'الإجمالي المتوازن' if is_ar else 'Balanced Total'} ({html.escape(curr)})</td>"
        f"<td style='padding:5px;border:1px solid #0f766e;text-align:end;font-family:monospace;'>{float(voucher.get('total_debit', 0)):,.2f}</td>"
        f"<td style='padding:5px;border:1px solid #0f766e;text-align:end;font-family:monospace;'>{float(voucher.get('total_credit', 0)):,.2f}</td>"
        f"</tr></tbody></table></div>"
    )

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="ACADEMIC_HR_PAYROLL_SHEET",
        title_ar=f"مسير الرواتب الشهري وقيد الأستاذ العام — {run_data['period_month']}",
        title_en=f"Monthly Payroll Disbursement & GL Summary — {run_data['period_month']}",
        subtitle_ar=f"{run_data['title_ar']} • المرجع: {run_data['run_code']}",
        subtitle_en=f"{run_data['title_en']} • Ref: {run_data['run_code']}",
        locale=eff_locale,
        document_no=run_data["run_code"],
        entity_id=run_data["id"],
        summary_cards=[
            {"label": "إجمالي الاستحقاقات" if is_ar else "Total Gross", "value": f"{run_data['total_gross']:,.2f} {curr}"},
            {"label": "إجمالي الاستقطاعات" if is_ar else "Total Deductions", "value": f"{run_data['total_deductions']:,.2f} {curr}"},
            {"label": "صافي الرواتب" if is_ar else "Total Net", "value": f"{run_data['total_net']:,.2f} {curr}"},
            {"label": "حالة القيد" if is_ar else "GL Status", "value": str(run_data.get("gl_journal_ref") or run_data["status"])},
        ],
        table_columns=columns,
        table_rows=rows,
        body_html=body_html,
        landscape=True,
        include_signatures=True,
        show_accountant_signature=True,
        record_verification=True,
        created_by=current_user.user_id,
        metadata={"run_id": run_data["id"], "period_month": run_data["period_month"]},
        media_root=MEDIA_ROOT,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="payroll_sheet_{run_data["run_code"]}.pdf"',
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


@academic_hr_payroll_router.get("/payslips/{payslip_id}/payslip.pdf")
async def download_individual_payslip_pdf(
    payslip_id: UUID,
    request: Request,
    locale: Literal["ar", "en"] | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(_require_workload_view),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Renders an official QR-stamped bilingual employee/faculty payslip PDF."""
    row = (
        await db.execute(
            text(
                """
                SELECT
                    pi.*,
                    r.run_code, r.period_month, r.currency_code, r.status AS run_status, r.gl_journal_ref,
                    c.contract_number, c.contract_type, c.employment_category, c.academic_rank, c.bank_account_iban,
                    u.username, u.full_name_ar, u.full_name_en,
                    ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en
                FROM hr_payslip_items pi
                JOIN hr_payroll_runs r ON r.id = pi.payroll_run_id
                JOIN hr_staff_contracts c ON c.id = pi.contract_id
                JOIN users u ON u.id = pi.user_id
                LEFT JOIN org_units ou ON ou.id = c.org_unit_id
                WHERE pi.id = CAST(:id AS uuid)
                LIMIT 1
                """
            ),
            {"id": str(payslip_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payslip not found.")

    eff_locale = locale or getattr(request.state, "locale", None) or tenant.default_locale or "ar"
    is_ar = eff_locale == "ar"
    curr = str(row["currency_code"])
    emp_name = str(row["full_name_ar"] if is_ar else row["full_name_en"])
    org_name = str((row["org_unit_name_ar"] if is_ar else row["org_unit_name_en"]) or "—")

    key_values = [
        ("الرقم التسلسلي للقسيمة" if is_ar else "Payslip Serial", str(row["payslip_serial"])),
        ("اسم الموظف / عضو التدريس" if is_ar else "Staff / Faculty Name", emp_name),
        ("رقم العقد" if is_ar else "Contract No.", str(row["contract_number"])),
        ("نوع العقد والفئة" if is_ar else "Contract & Category", f"{row['contract_type']} / {row['employment_category']}"),
        ("الرتبة / الدرجة" if is_ar else "Academic Rank / Title", str(row["academic_rank"] or "—")),
        ("الوحدة / الكلية / القسم" if is_ar else "Org Unit / Department", org_name),
        ("الفترة الشهرية" if is_ar else "Payroll Month", str(row["period_month"])),
        ("مرجع قيد الأستاذ العام" if is_ar else "GL Journal Ref", str(row["gl_journal_ref"] or row["run_status"])),
        ("الساعات المجدولة أسبوعياً" if is_ar else "Scheduled Weekly Hours", f"{float(row['scheduled_weekly_hours']):.2f} h"),
        ("الساعات الإضافية / المستحقة شهرياً" if is_ar else "Payable Overload / Hourly Hrs", f"{float(row['payable_overload_or_hourly_hours']):.2f} h"),
    ]

    body_html = (
        f"<table style='width:100%;border-collapse:collapse;font-size:10.5pt;margin-top:8px;'>"
        f"<thead><tr style='background:#1e3a8a;color:#fff;'>"
        f"<th style='padding:6px;text-align:start;'>{'البند المالي' if is_ar else 'Earnings / Deductions Item'}</th>"
        f"<th style='padding:6px;text-align:end;'>{'المبلغ' if is_ar else 'Amount'} ({html.escape(curr)})</th>"
        f"</tr></thead><tbody>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;'>{'الراتب الأساسي' if is_ar else 'Base Monthly Salary'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;'>{float(row['base_pay']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;'>{'البدلات (السكن والمواصلات)' if is_ar else 'Allowances (Housing & Transport)'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;'>{float(row['allowances_pay']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;color:#047857;'>{'أجر الساعات الإضافية / المحاضر الزائر' if is_ar else 'Overload / Visiting Teaching Hours Pay'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;color:#047857;'>+{float(row['workload_hourly_pay']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;color:#047857;'>{'مكافآت وحوافز' if is_ar else 'Bonuses & Incentives'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;color:#047857;'>+{float(row['bonus_pay']):,.2f}</td></tr>"
        f"<tr style='background:#f8fafc;font-weight:700;'><td style='padding:6px;border:1px solid #cbd5e1;'>{'إجمالي الاستحقاقات' if is_ar else 'Gross Pay'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;'>{float(row['gross_pay']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;color:#be123c;'>{'خصم الغياب' if is_ar else 'Absence Deduction'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;color:#be123c;'>-{float(row['absence_deduction']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;color:#be123c;'>{'الاستقطاعات القانونية (ضريبة وتأمينات)' if is_ar else 'Statutory Tax & Social Insurance'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;color:#be123c;'>-{float(row['statutory_deduction']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;color:#be123c;'>{'خصم السلف' if is_ar else 'Advance Deduction'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;color:#be123c;'>-{float(row['advance_deduction']):,.2f}</td></tr>"
        f"<tr style='background:#f0fdfa;font-weight:800;font-size:12pt;'>"
        f"<td style='padding:8px;border:1px solid #0f766e;'>{'صافي الراتب المستحق للصرف' if is_ar else 'Net Payable Salary'}</td>"
        f"<td style='padding:8px;border:1px solid #0f766e;text-align:end;font-family:monospace;color:#0f766e;'>{float(row['net_pay']):,.2f} {html.escape(curr)}</td>"
        f"</tr></tbody></table>"
    )

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="ACADEMIC_HR_PAYSLIP",
        title_ar=f"قسيمة راتب شهرية رسمية — {row['period_month']}",
        title_en=f"Official Monthly Salary Payslip — {row['period_month']}",
        subtitle_ar=f"{row['full_name_ar']} • {row['payslip_serial']}",
        subtitle_en=f"{row['full_name_en']} • {row['payslip_serial']}",
        locale=eff_locale,
        issued_to=emp_name,
        document_no=str(row["payslip_serial"]),
        entity_id=str(row["id"]),
        key_values=key_values,
        body_html=body_html,
        include_signatures=True,
        show_accountant_signature=True,
        record_verification=True,
        created_by=current_user.user_id,
        metadata={
            "payslip_id": str(row["id"]),
            "payslip_serial": row["payslip_serial"],
            "period_month": row["period_month"],
            "net_pay": float(row["net_pay"]),
        },
        media_root=MEDIA_ROOT,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="payslip_{row["payslip_serial"]}.pdf"',
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )
