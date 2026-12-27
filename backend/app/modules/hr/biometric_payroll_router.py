"""Biometric-Driven Staff Monthly Attendance Matrix, Payroll Salary Calculator, GL Posting & QR Payslip PDF (Phase P3)."""
from __future__ import annotations

import calendar
import csv
import html
import io
import os
import re
from datetime import date, time
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthenticatedUser, has_permission, require_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.pdf_engine import render_branded_pdf
from app.modules.finance.gl_service import JournalLineInput, post_journal_entry, quantize_money

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))

biometric_payroll_router = APIRouter(
    prefix="/api/v1/hr/biometric-payroll",
    tags=["HR Biometric Attendance & Monthly Payroll Sync"],
)

_YM_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def _parse_ym(year_month: str) -> tuple[int, int, date, date, int]:
    m = _YM_RE.match((year_month or "").strip())
    if not m:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="year_month must match YYYY-MM (e.g. 2026-10).",
        )
    yr, mo = int(m.group(1)), int(m.group(2))
    dim = calendar.monthrange(yr, mo)[1]
    return yr, mo, date(yr, mo, 1), date(yr, mo, dim), dim


def _assert_bio_payroll_perm(user: AuthenticatedUser, *candidates: str) -> None:
    if any(has_permission(user.permissions, p) for p in candidates):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Missing required permission (one of: {', '.join(candidates)}).",
    )


def _shift_duration_minutes(start_t: time | None, end_t: time | None) -> int:
    s = start_t or time(8, 0)
    e = end_t or time(14, 0)
    s_min = s.hour * 60 + s.minute
    e_min = e.hour * 60 + e.minute
    diff = e_min - s_min
    return diff if diff >= 60 else 360


def _compute_salary_components(
    *,
    base_salary: Decimal,
    allowances_amount: Decimal,
    working_days_expected: int,
    absent_days: int,
    total_late_minutes: int,
    shift_duration_minutes: int,
    total_overtime_hours: Decimal,
    hourly_overtime_rate: Decimal,
    extra_teaching_credit_hours: Decimal,
    credit_hour_teaching_rate: Decimal,
    other_deductions: Decimal,
    apply_lateness_deduction: bool = True,
) -> dict[str, Decimal]:
    wd = max(1, int(working_days_expected))
    daily_rate = base_salary / Decimal(wd)
    absence_deduction = (daily_rate * Decimal(max(0, absent_days))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if apply_lateness_deduction and total_late_minutes > 0 and shift_duration_minutes > 0:
        lateness_deduction = (
            (Decimal(total_late_minutes) / Decimal(shift_duration_minutes)) * daily_rate
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    else:
        lateness_deduction = Decimal("0.00")

    overtime_and_teaching_bonus = (
        (total_overtime_hours * hourly_overtime_rate)
        + (extra_teaching_credit_hours * credit_hour_teaching_rate)
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    net_raw = (
        base_salary
        + allowances_amount
        + overtime_and_teaching_bonus
        - absence_deduction
        - lateness_deduction
        - other_deductions
    )
    net_payable_salary = max(Decimal("0.00"), net_raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {
        "absence_deduction": absence_deduction,
        "lateness_deduction": lateness_deduction,
        "overtime_and_teaching_bonus": overtime_and_teaching_bonus,
        "net_payable_salary": net_payable_salary,
    }


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class StaffDailyOverridePayload(BaseModel):
    status: Literal["PRESENT", "LATE", "ABSENT", "ON_LEAVE", "HOLIDAY", "WEEKEND"]
    worked_minutes: int | None = Field(default=None, ge=0, le=1440)
    late_minutes: int | None = Field(default=None, ge=0, le=1440)
    early_leave_minutes: int | None = Field(default=None, ge=0, le=1440)
    overtime_minutes: int | None = Field(default=None, ge=0, le=1440)
    notes: str | None = Field(default=None, max_length=500)
    extra_teaching_credit_hours: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("200"))


class CalculateMonthPayrollPayload(BaseModel):
    year_month: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    campus_id: UUID | None = None
    mark_unpunched_weekdays_absent: bool = False
    apply_lateness_deduction: bool = True
    extra_teaching_credit_hours_by_staff: dict[str, Decimal] = Field(default_factory=dict)
    other_deductions_by_staff: dict[str, Decimal] = Field(default_factory=dict)


class PayrollSummaryPatchPayload(BaseModel):
    extra_teaching_credit_hours: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("200"))
    other_deductions: Decimal | None = Field(default=None, ge=Decimal("0"))
    absent_days: int | None = Field(default=None, ge=0, le=31)
    paid_leave_days: int | None = Field(default=None, ge=0, le=31)
    apply_lateness_deduction: bool = True


class ApprovePostGlPayload(BaseModel):
    year_month: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    campus_id: UUID | None = None
    credit_account_code: Literal["2120", "1102", "2150"] = "2120"
    entry_date: date | None = None


# ------------------------------------------------------------------
# 1. Staff 30/31-Day Monthly Biometric Matrix & Manual Daily Override
# ------------------------------------------------------------------
@biometric_payroll_router.get("/staff-monthly-matrix")
async def get_staff_monthly_biometric_matrix(
    year_month: str = Query(default_factory=lambda: date.today().strftime("%Y-%m")),
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    yr, mo, start_d, end_d, days_in_month = _parse_ym(year_month)

    conds = ["sp.is_active = TRUE"]
    params: dict[str, Any] = {}
    if campus_id is not None:
        conds.append("sp.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)

    staff_rows = (
        await db.execute(
            text(
                f"""
                SELECT sp.id::text AS staff_id, sp.campus_id::text AS campus_id,
                       sp.employee_code, u.full_name_ar, u.full_name_en,
                       sp.designation_ar, sp.designation_en, sp.academic_rank,
                       sp.biometric_enroll_id, sp.rfid_card_uid,
                       sp.shift_start_time::text AS shift_start_time,
                       sp.shift_end_time::text AS shift_end_time,
                       sp.grace_minutes, sp.working_days_per_month,
                       sp.hourly_overtime_rate::float AS hourly_overtime_rate,
                       sp.credit_hour_teaching_rate::float AS credit_hour_teaching_rate,
                       sp.basic_salary::float AS basic_salary
                FROM staff_profiles sp
                JOIN users u ON u.id = sp.user_id
                WHERE {' AND '.join(conds)}
                ORDER BY sp.employee_code ASC
                LIMIT 500
                """
            ),
            params,
        )
    ).mappings().all()

    staff_ids = [s["staff_id"] for s in staff_rows]
    daily_map: dict[tuple[str, int], dict[str, Any]] = {}
    if staff_ids:
        d_rows = (
            await db.execute(
                text(
                    """
                    SELECT staff_id::text AS staff_id,
                           EXTRACT(DAY FROM attendance_date)::int AS day_num,
                           first_in_at, last_out_at,
                           worked_minutes, late_minutes, early_leave_minutes, overtime_minutes,
                           status, source, notes
                    FROM staff_daily_attendance
                    WHERE staff_id = ANY(CAST(:sids AS uuid[]))
                      AND attendance_date BETWEEN :start_d AND :end_d
                    """
                ),
                {"sids": staff_ids, "start_d": start_d, "end_d": end_d},
            )
        ).mappings().all()
        for r in d_rows:
            item = dict(r)
            for k in ("first_in_at", "last_out_at"):
                if item.get(k) is not None and hasattr(item[k], "isoformat"):
                    item[k] = item[k].isoformat()
            daily_map[(r["staff_id"], int(r["day_num"]))] = item

    # Also load any saved monthly extra_teaching_credit_hours for convenience
    summary_map: dict[str, dict[str, Any]] = {}
    if staff_ids:
        sum_rows = (
            await db.execute(
                text(
                    """
                    SELECT staff_id::text AS staff_id, extra_teaching_credit_hours::float AS extra_teaching_credit_hours,
                           net_payable_salary::float AS net_payable_salary, status
                    FROM payroll_attendance_summaries
                    WHERE staff_id = ANY(CAST(:sids AS uuid[])) AND year_month = :ym
                    """
                ),
                {"sids": staff_ids, "ym": year_month},
            )
        ).mappings().all()
        summary_map = {r["staff_id"]: dict(r) for r in sum_rows}

    out_rows: list[dict[str, Any]] = []
    for st in staff_rows:
        sid = st["staff_id"]
        days_cells: dict[str, dict[str, Any] | None] = {}
        present_days = 0
        late_days = 0
        absent_days = 0
        leave_days = 0
        total_late_min = 0
        total_ot_min = 0
        for d_num in range(1, days_in_month + 1):
            d_key = f"{d_num:02d}"
            rec = daily_map.get((sid, d_num))
            days_cells[d_key] = rec
            if rec:
                stt = str(rec["status"]).upper()
                if stt == "PRESENT":
                    present_days += 1
                elif stt == "LATE":
                    present_days += 1
                    late_days += 1
                elif stt == "ABSENT":
                    absent_days += 1
                elif stt == "ON_LEAVE":
                    leave_days += 1
                total_late_min += int(rec.get("late_minutes") or 0)
                total_ot_min += int(rec.get("overtime_minutes") or 0)

        sum_info = summary_map.get(sid) or {}
        out_rows.append(
            {
                **dict(st),
                "days": days_cells,
                "present_days": present_days,
                "late_days": late_days,
                "absent_days": absent_days,
                "leave_days": leave_days,
                "total_late_minutes": total_late_min,
                "total_overtime_hours": round(total_ot_min / 60.0, 2),
                "extra_teaching_credit_hours": sum_info.get("extra_teaching_credit_hours", 0.0),
                "payroll_summary_status": sum_info.get("status"),
            }
        )

    return {
        "year_month": year_month,
        "year": yr,
        "month": mo,
        "days_in_month": days_in_month,
        "days": list(range(1, days_in_month + 1)),
        "total_staff": len(out_rows),
        "rows": out_rows,
    }


@biometric_payroll_router.patch("/staff-daily/{staff_id}/{attendance_date}")
async def override_staff_daily_attendance(
    staff_id: UUID,
    attendance_date: date,
    payload: StaffDailyOverridePayload,
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_bio_payroll_perm(current_user, "hr.payroll_biometrics.write", "hr.payroll_biometrics.*", "hr.attendance.write", "hr.staff.write")

    stf = (
        await db.execute(
            text("SELECT id::text AS id, basic_salary, working_days_per_month FROM staff_profiles WHERE id = CAST(:sid AS uuid)"),
            {"sid": str(staff_id)},
        )
    ).mappings().first()
    if not stf:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO staff_daily_attendance (
                    staff_id, attendance_date, status,
                    worked_minutes, late_minutes, early_leave_minutes, overtime_minutes,
                    source, notes, updated_at
                )
                VALUES (
                    CAST(:sid AS uuid), :dt, :st,
                    COALESCE(:wm, 0), COALESCE(:lm, 0), COALESCE(:em, 0), COALESCE(:om, 0),
                    'MANUAL_OVERRIDE', :notes, NOW()
                )
                ON CONFLICT (staff_id, attendance_date) DO UPDATE
                SET status = EXCLUDED.status,
                    worked_minutes = COALESCE(:wm, staff_daily_attendance.worked_minutes),
                    late_minutes = COALESCE(:lm, staff_daily_attendance.late_minutes),
                    early_leave_minutes = COALESCE(:em, staff_daily_attendance.early_leave_minutes),
                    overtime_minutes = COALESCE(:om, staff_daily_attendance.overtime_minutes),
                    source = 'MANUAL_OVERRIDE',
                    notes = COALESCE(:notes, staff_daily_attendance.notes),
                    updated_at = NOW()
                RETURNING id::text AS id, staff_id::text AS staff_id, attendance_date::text AS attendance_date,
                          status, worked_minutes, late_minutes, early_leave_minutes, overtime_minutes, source, notes
                """
            ),
            {
                "sid": str(staff_id),
                "dt": attendance_date,
                "st": payload.status,
                "wm": payload.worked_minutes,
                "lm": payload.late_minutes,
                "em": payload.early_leave_minutes,
                "om": payload.overtime_minutes,
                "notes": payload.notes,
            },
        )
    ).mappings().one()

    # Mirror status into legacy `staff_attendance` when compatible
    if payload.status in ("PRESENT", "LATE", "ABSENT", "ON_LEAVE"):
        await db.execute(
            text(
                """
                INSERT INTO staff_attendance (staff_id, attendance_date, status, source)
                VALUES (CAST(:sid AS uuid), :dt, :st, 'MANUAL')
                ON CONFLICT (staff_id, attendance_date) DO UPDATE
                SET status = EXCLUDED.status, source = 'MANUAL'
                """
            ),
            {"sid": str(staff_id), "dt": attendance_date, "st": payload.status},
        )

    if payload.extra_teaching_credit_hours is not None:
        ym = attendance_date.strftime("%Y-%m")
        await db.execute(
            text(
                """
                INSERT INTO payroll_attendance_summaries (
                    staff_id, year_month, working_days_expected, extra_teaching_credit_hours, base_salary, status
                )
                VALUES (
                    CAST(:sid AS uuid), :ym, :wd, :ech, :bsal, 'DRAFT'
                )
                ON CONFLICT (staff_id, year_month) DO UPDATE
                SET extra_teaching_credit_hours = EXCLUDED.extra_teaching_credit_hours,
                    updated_at = NOW()
                WHERE payroll_attendance_summaries.status = 'DRAFT'
                """
            ),
            {
                "sid": str(staff_id),
                "ym": ym,
                "wd": int(stf["working_days_per_month"] or 26),
                "ech": payload.extra_teaching_credit_hours,
                "bsal": quantize_money(stf["basic_salary"]),
            },
        )

    await db.commit()
    return dict(row)


# ------------------------------------------------------------------
# 2. Calculate Monthly Payroll from Biometric Attendance
# ------------------------------------------------------------------
@biometric_payroll_router.post("/calculate-month")
async def calculate_monthly_biometric_payroll(
    payload: CalculateMonthPayrollPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.payroll.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_bio_payroll_perm(current_user, "hr.payroll_biometrics.write", "hr.payroll_biometrics.*", "hr.payroll.write")
    yr, mo, start_d, end_d, days_in_month = _parse_ym(payload.year_month)

    conds = ["sp.is_active = TRUE"]
    params: dict[str, Any] = {}
    if payload.campus_id:
        conds.append("sp.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(payload.campus_id)

    staff_rows = (
        await db.execute(
            text(
                f"""
                SELECT sp.id::text AS staff_id, sp.campus_id::text AS campus_id,
                       sp.employee_code, u.full_name_ar, u.full_name_en,
                       sp.basic_salary, sp.allowances_json,
                       sp.shift_start_time, sp.shift_end_time,
                       sp.working_days_per_month,
                       sp.hourly_overtime_rate, sp.credit_hour_teaching_rate
                FROM staff_profiles sp
                JOIN users u ON u.id = sp.user_id
                WHERE {' AND '.join(conds)}
                ORDER BY sp.employee_code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    if not staff_rows:
        return {
            "year_month": payload.year_month,
            "calculated_count": 0,
            "total_net_payable": 0.0,
            "summaries": [],
        }

    # Count weekdays (Sun-Thu in Yemen / Fri=4, Sat=5 weekend check: Friday is always weekend in Yemen; Saturday optional)
    # Specifically, Python weekday(): Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6
    non_friday_days = [
        date(yr, mo, d) for d in range(1, days_in_month + 1) if date(yr, mo, d).weekday() != 4
    ]

    summaries_out: list[dict[str, Any]] = []
    total_net = Decimal("0.00")

    for st in staff_rows:
        sid = st["staff_id"]
        existing_sum = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, status, extra_teaching_credit_hours, other_deductions
                    FROM payroll_attendance_summaries
                    WHERE staff_id = CAST(:sid AS uuid) AND year_month = :ym
                    LIMIT 1
                    """
                ),
                {"sid": sid, "ym": payload.year_month},
            )
        ).mappings().first()

        if existing_sum and existing_sum["status"] in ("POSTED_GL", "PAID"):
            # Never mutate an already GL-posted or paid summary
            locked = (
                await db.execute(
                    text("SELECT *, id::text AS id, staff_id::text AS staff_id, journal_entry_id::text AS journal_entry_id FROM payroll_attendance_summaries WHERE id = CAST(:id AS uuid)"),
                    {"id": existing_sum["id"]},
                )
            ).mappings().one()
            d_locked = dict(locked)
            total_net += quantize_money(d_locked["net_payable_salary"])
            summaries_out.append(_serialize_summary(d_locked, st))
            continue

        daily_rows = (
            await db.execute(
                text(
                    """
                    SELECT attendance_date, status, late_minutes, overtime_minutes
                    FROM staff_daily_attendance
                    WHERE staff_id = CAST(:sid AS uuid)
                      AND attendance_date BETWEEN :start_d AND :end_d
                    """
                ),
                {"sid": sid, "start_d": start_d, "end_d": end_d},
            )
        ).mappings().all()

        by_date = {r["attendance_date"]: r for r in daily_rows}
        present_days = 0
        absent_days = 0
        paid_leave_days = 0
        total_late_minutes = 0
        total_overtime_minutes = 0

        for r in daily_rows:
            stt = str(r["status"]).upper()
            if stt in ("PRESENT", "LATE"):
                present_days += 1
            elif stt == "ABSENT":
                absent_days += 1
            elif stt == "ON_LEAVE":
                paid_leave_days += 1
            total_late_minutes += int(r["late_minutes"] or 0)
            total_overtime_minutes += int(r["overtime_minutes"] or 0)

        if payload.mark_unpunched_weekdays_absent:
            for d_obj in non_friday_days:
                if d_obj not in by_date:
                    absent_days += 1

        working_days_expected = max(1, int(st["working_days_per_month"] or 26))
        total_overtime_hours = (Decimal(total_overtime_minutes) / Decimal("60")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        if sid in payload.extra_teaching_credit_hours_by_staff:
            extra_ch = Decimal(str(payload.extra_teaching_credit_hours_by_staff[sid])).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        elif existing_sum:
            extra_ch = Decimal(str(existing_sum["extra_teaching_credit_hours"] or 0)).quantize(Decimal("0.01"))
        else:
            extra_ch = Decimal("0.00")

        if sid in payload.other_deductions_by_staff:
            other_ded = quantize_money(payload.other_deductions_by_staff[sid])
        elif existing_sum:
            other_ded = quantize_money(existing_sum["other_deductions"] or 0)
        else:
            other_ded = Decimal("0.00")

        base_salary = quantize_money(st["basic_salary"] or 0)
        allow_dict = st["allowances_json"] if isinstance(st["allowances_json"], dict) else {}
        allowances_amount = sum((quantize_money(v) for v in allow_dict.values()), Decimal("0.00"))
        hourly_ot_rate = quantize_money(st["hourly_overtime_rate"] or 0)
        credit_hr_rate = quantize_money(st["credit_hour_teaching_rate"] or 0)
        shift_dur_min = _shift_duration_minutes(st["shift_start_time"], st["shift_end_time"])

        calc = _compute_salary_components(
            base_salary=base_salary,
            allowances_amount=allowances_amount,
            working_days_expected=working_days_expected,
            absent_days=absent_days,
            total_late_minutes=total_late_minutes,
            shift_duration_minutes=shift_dur_min,
            total_overtime_hours=total_overtime_hours,
            hourly_overtime_rate=hourly_ot_rate,
            extra_teaching_credit_hours=extra_ch,
            credit_hour_teaching_rate=credit_hr_rate,
            other_deductions=other_ded,
            apply_lateness_deduction=payload.apply_lateness_deduction,
        )

        saved = (
            await db.execute(
                text(
                    """
                    INSERT INTO payroll_attendance_summaries (
                        staff_id, year_month, working_days_expected,
                        present_days, absent_days, paid_leave_days,
                        total_late_minutes, total_overtime_hours, extra_teaching_credit_hours,
                        base_salary, allowances_amount, overtime_and_teaching_bonus,
                        absence_deduction, lateness_deduction, other_deductions,
                        net_payable_salary, currency_code, status, updated_at
                    )
                    VALUES (
                        CAST(:sid AS uuid), :ym, :wd,
                        :pdays, :adays, :ldays,
                        :lmin, :othrs, :ech,
                        :bsal, :allow, :bonus,
                        :abs_ded, :late_ded, :other_ded,
                        :net_sal, :curr, 'DRAFT', NOW()
                    )
                    ON CONFLICT (staff_id, year_month) DO UPDATE
                    SET working_days_expected = EXCLUDED.working_days_expected,
                        present_days = EXCLUDED.present_days,
                        absent_days = EXCLUDED.absent_days,
                        paid_leave_days = EXCLUDED.paid_leave_days,
                        total_late_minutes = EXCLUDED.total_late_minutes,
                        total_overtime_hours = EXCLUDED.total_overtime_hours,
                        extra_teaching_credit_hours = EXCLUDED.extra_teaching_credit_hours,
                        base_salary = EXCLUDED.base_salary,
                        allowances_amount = EXCLUDED.allowances_amount,
                        overtime_and_teaching_bonus = EXCLUDED.overtime_and_teaching_bonus,
                        absence_deduction = EXCLUDED.absence_deduction,
                        lateness_deduction = EXCLUDED.lateness_deduction,
                        other_deductions = EXCLUDED.other_deductions,
                        net_payable_salary = EXCLUDED.net_payable_salary,
                        currency_code = EXCLUDED.currency_code,
                        updated_at = NOW()
                    RETURNING *, id::text AS id, staff_id::text AS staff_id, journal_entry_id::text AS journal_entry_id
                    """
                ),
                {
                    "sid": sid,
                    "ym": payload.year_month,
                    "wd": working_days_expected,
                    "pdays": present_days,
                    "adays": absent_days,
                    "ldays": paid_leave_days,
                    "lmin": total_late_minutes,
                    "othrs": total_overtime_hours,
                    "ech": extra_ch,
                    "bsal": base_salary,
                    "allow": allowances_amount,
                    "bonus": calc["overtime_and_teaching_bonus"],
                    "abs_ded": calc["absence_deduction"],
                    "late_ded": calc["lateness_deduction"],
                    "other_ded": other_ded,
                    "net_sal": calc["net_payable_salary"],
                    "curr": tenant.currency_code or "YER",
                },
            )
        ).mappings().one()

        total_net += calc["net_payable_salary"]
        summaries_out.append(_serialize_summary(dict(saved), st))

    await db.commit()
    return {
        "year_month": payload.year_month,
        "currency_code": tenant.currency_code or "YER",
        "calculated_count": len(summaries_out),
        "total_net_payable": float(total_net),
        "summaries": summaries_out,
    }


def _serialize_summary(row: dict[str, Any], staff_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    out = {
        "id": str(row["id"]),
        "staff_id": str(row["staff_id"]),
        "employee_code": (staff_meta or row).get("employee_code"),
        "full_name_ar": (staff_meta or row).get("full_name_ar"),
        "full_name_en": (staff_meta or row).get("full_name_en"),
        "designation_ar": (staff_meta or row).get("designation_ar"),
        "designation_en": (staff_meta or row).get("designation_en"),
        "academic_rank": (staff_meta or row).get("academic_rank"),
        "year_month": row["year_month"],
        "working_days_expected": int(row["working_days_expected"]),
        "present_days": int(row["present_days"]),
        "absent_days": int(row["absent_days"]),
        "paid_leave_days": int(row["paid_leave_days"]),
        "total_late_minutes": int(row["total_late_minutes"]),
        "total_overtime_hours": float(row["total_overtime_hours"]),
        "extra_teaching_credit_hours": float(row["extra_teaching_credit_hours"]),
        "base_salary": float(row["base_salary"]),
        "allowances_amount": float(row["allowances_amount"]),
        "overtime_and_teaching_bonus": float(row["overtime_and_teaching_bonus"]),
        "absence_deduction": float(row["absence_deduction"]),
        "lateness_deduction": float(row["lateness_deduction"]),
        "other_deductions": float(row["other_deductions"]),
        "net_payable_salary": float(row["net_payable_salary"]),
        "currency_code": row["currency_code"],
        "journal_entry_id": str(row["journal_entry_id"]) if row.get("journal_entry_id") else None,
        "journal_entry_no": row.get("journal_entry_no"),
        "status": row["status"],
    }
    return out


async def _fetch_summaries(
    db: AsyncSession, *, year_month: str, campus_id: UUID | None = None
) -> list[dict[str, Any]]:
    conds = ["ps.year_month = :ym"]
    params: dict[str, Any] = {"ym": year_month}
    if campus_id:
        conds.append("sp.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ps.*, ps.id::text AS id, ps.staff_id::text AS staff_id,
                       ps.journal_entry_id::text AS journal_entry_id,
                       je.entry_no AS journal_entry_no,
                       sp.employee_code, sp.designation_ar, sp.designation_en,
                       sp.academic_rank, u.full_name_ar, u.full_name_en
                FROM payroll_attendance_summaries ps
                JOIN staff_profiles sp ON sp.id = ps.staff_id
                JOIN users u ON u.id = sp.user_id
                LEFT JOIN journal_entries je ON je.id = ps.journal_entry_id
                WHERE {' AND '.join(conds)}
                ORDER BY sp.employee_code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return [_serialize_summary(dict(r)) for r in rows]


@biometric_payroll_router.get("/summaries")
async def list_biometric_payroll_summaries(
    year_month: str = Query(default_factory=lambda: date.today().strftime("%Y-%m")),
    campus_id: UUID | None = Query(default=None),
    _user: AuthenticatedUser = Depends(require_permission("hr.payroll.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _parse_ym(year_month)
    items = await _fetch_summaries(db, year_month=year_month, campus_id=campus_id)
    return {
        "year_month": year_month,
        "count": len(items),
        "total_base_salary": round(sum(i["base_salary"] for i in items), 2),
        "total_bonuses": round(sum(i["overtime_and_teaching_bonus"] for i in items), 2),
        "total_deductions": round(
            sum(i["absence_deduction"] + i["lateness_deduction"] + i["other_deductions"] for i in items), 2
        ),
        "total_net_payable": round(sum(i["net_payable_salary"] for i in items), 2),
        "summaries": items,
    }


@biometric_payroll_router.patch("/summaries/{summary_id}")
async def patch_biometric_payroll_summary(
    summary_id: UUID,
    payload: PayrollSummaryPatchPayload,
    current_user: AuthenticatedUser = Depends(require_permission("hr.payroll.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    _assert_bio_payroll_perm(current_user, "hr.payroll_biometrics.write", "hr.payroll_biometrics.*", "hr.payroll.write")
    row = (
        await db.execute(
            text(
                """
                SELECT ps.*, sp.shift_start_time, sp.shift_end_time,
                       sp.hourly_overtime_rate, sp.credit_hour_teaching_rate,
                       sp.employee_code, sp.designation_ar, sp.designation_en,
                       sp.academic_rank, u.full_name_ar, u.full_name_en
                FROM payroll_attendance_summaries ps
                JOIN staff_profiles sp ON sp.id = ps.staff_id
                JOIN users u ON u.id = sp.user_id
                WHERE ps.id = CAST(:id AS uuid)
                FOR UPDATE OF ps
                """
            ),
            {"id": str(summary_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll summary not found.")
    if row["status"] in ("POSTED_GL", "PAID"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot edit a GL-posted payroll summary.")

    absent_days = payload.absent_days if payload.absent_days is not None else int(row["absent_days"])
    paid_leave_days = payload.paid_leave_days if payload.paid_leave_days is not None else int(row["paid_leave_days"])
    extra_ch = (
        Decimal(str(payload.extra_teaching_credit_hours)).quantize(Decimal("0.01"))
        if payload.extra_teaching_credit_hours is not None
        else Decimal(str(row["extra_teaching_credit_hours"]))
    )
    other_ded = (
        quantize_money(payload.other_deductions)
        if payload.other_deductions is not None
        else quantize_money(row["other_deductions"])
    )

    calc = _compute_salary_components(
        base_salary=quantize_money(row["base_salary"]),
        allowances_amount=quantize_money(row["allowances_amount"]),
        working_days_expected=int(row["working_days_expected"]),
        absent_days=absent_days,
        total_late_minutes=int(row["total_late_minutes"]),
        shift_duration_minutes=_shift_duration_minutes(row["shift_start_time"], row["shift_end_time"]),
        total_overtime_hours=Decimal(str(row["total_overtime_hours"])),
        hourly_overtime_rate=quantize_money(row["hourly_overtime_rate"] or 0),
        extra_teaching_credit_hours=extra_ch,
        credit_hour_teaching_rate=quantize_money(row["credit_hour_teaching_rate"] or 0),
        other_deductions=other_ded,
        apply_lateness_deduction=payload.apply_lateness_deduction,
    )

    updated = (
        await db.execute(
            text(
                """
                UPDATE payroll_attendance_summaries
                SET absent_days = :adays,
                    paid_leave_days = :ldays,
                    extra_teaching_credit_hours = :ech,
                    other_deductions = :other_ded,
                    overtime_and_teaching_bonus = :bonus,
                    absence_deduction = :abs_ded,
                    lateness_deduction = :late_ded,
                    net_payable_salary = :net_sal,
                    updated_at = NOW()
                WHERE id = CAST(:id AS uuid)
                RETURNING *, id::text AS id, staff_id::text AS staff_id, journal_entry_id::text AS journal_entry_id
                """
            ),
            {
                "id": str(summary_id),
                "adays": absent_days,
                "ldays": paid_leave_days,
                "ech": extra_ch,
                "other_ded": other_ded,
                "bonus": calc["overtime_and_teaching_bonus"],
                "abs_ded": calc["absence_deduction"],
                "late_ded": calc["lateness_deduction"],
                "net_sal": calc["net_payable_salary"],
            },
        )
    ).mappings().one()
    await db.commit()
    return _serialize_summary(dict(updated), dict(row))


# ------------------------------------------------------------------
# 3. Approve & Post Balanced Double-Entry GL Journal Entry
# ------------------------------------------------------------------
@biometric_payroll_router.post("/approve-and-post-gl")
async def approve_and_post_biometric_payroll_gl(
    payload: ApprovePostGlPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.payroll.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Posts a balanced double-entry GL Journal Entry (DR 5110 / CR 2120 or 1102) via DRAFT -> lines -> POSTED."""
    _assert_bio_payroll_perm(current_user, "hr.payroll_biometrics.post", "hr.payroll_biometrics.*", "hr.payroll.write")
    yr, mo, _start_d, end_d, _dim = _parse_ym(payload.year_month)

    eff_campus_id = payload.campus_id
    if eff_campus_id is None:
        c_row = (await db.execute(text("SELECT id FROM campuses WHERE is_active = TRUE ORDER BY code LIMIT 1"))).first()
        if not c_row:
            raise HTTPException(status_code=400, detail="No active campus found.")
        eff_campus_id = c_row[0]

    conds = ["ps.year_month = :ym", "ps.status IN ('DRAFT', 'APPROVED')"]
    params: dict[str, Any] = {"ym": payload.year_month}
    if payload.campus_id:
        conds.append("sp.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(payload.campus_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ps.id::text AS id, ps.net_payable_salary, ps.currency_code
                FROM payroll_attendance_summaries ps
                JOIN staff_profiles sp ON sp.id = ps.staff_id
                WHERE {' AND '.join(conds)}
                FOR UPDATE OF ps
                """
            ),
            params,
        )
    ).mappings().all()

    if not rows:
        # Check if already posted
        already = (
            await db.execute(
                text(
                    """
                    SELECT ps.journal_entry_id::text AS je_id, je.entry_no, COUNT(*)::int AS cnt,
                           COALESCE(SUM(ps.net_payable_salary), 0)::float AS total_net
                    FROM payroll_attendance_summaries ps
                    LEFT JOIN journal_entries je ON je.id = ps.journal_entry_id
                    WHERE ps.year_month = :ym AND ps.status IN ('POSTED_GL', 'PAID')
                    GROUP BY ps.journal_entry_id, je.entry_no
                    LIMIT 1
                    """
                ),
                {"ym": payload.year_month},
            )
        ).mappings().first()
        if already:
            return {
                "year_month": payload.year_month,
                "already_posted": True,
                "posted_count": already["cnt"],
                "total_net_payable": already["total_net"],
                "journal_entry_id": already["je_id"],
                "journal_entry_no": already["entry_no"],
                "status": "POSTED_GL",
            }
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No calculated DRAFT payroll summaries found for {payload.year_month}. Run calculate-month first.",
        )

    total_net = sum((quantize_money(r["net_payable_salary"]) for r in rows), Decimal("0.00"))
    if total_net <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot post a zero-total biometric payroll batch to General Ledger.",
        )

    # Ensure GL accounts 5110 and credit account exist
    await db.execute(
        text(
            """
            INSERT INTO gl_accounts (code, name_en, name_ar, account_type, is_active, allow_posting, is_control_account)
            VALUES
                ('5110', 'Salaries & Academic Wages', 'الرواتب والأجور الأكاديمية', 'EXPENSE', TRUE, TRUE, FALSE),
                ('2120', 'Accrued Salaries Payable', 'الرواتب والأجور المستحقة', 'LIABILITY', TRUE, TRUE, FALSE)
            ON CONFLICT (code) DO NOTHING
            """
        )
    )

    eff_entry_date = payload.entry_date or end_d
    # Verify whether an open fiscal period covers eff_entry_date; if not, check today's date
    has_open_period = (
        await db.execute(
            text(
                """
                SELECT 1 FROM fiscal_periods
                WHERE :dt BETWEEN start_date AND end_date AND status = 'OPEN'
                LIMIT 1
                """
            ),
            {"dt": eff_entry_date},
        )
    ).scalar_one_or_none()
    if not has_open_period:
        open_p = (
            await db.execute(
                text("SELECT start_date FROM fiscal_periods WHERE status = 'OPEN' ORDER BY start_date DESC LIMIT 1")
            )
        ).scalar_one_or_none()
        if open_p:
            eff_entry_date = open_p

    base_curr = (tenant.currency_code or "YER").upper()
    gl_entry = await post_journal_entry(
        db,
        campus_id=eff_campus_id,
        entry_date=eff_entry_date,
        reference_type="PAYROLL",
        reference_id=None,
        description=f"Biometric Monthly Payroll Accrual ({payload.year_month}) — {len(rows)} staff",
        lines=[
            JournalLineInput(account_code="5110", debit=total_net),
            JournalLineInput(account_code=payload.credit_account_code, credit=total_net),
        ],
        created_by=current_user.user_id,
        entry_prefix="BIOPAY-JE",
        currency_code=base_curr,
        fx_rate_used=Decimal("1.000000"),
        base_currency=base_curr,
        idempotency_key=f"BIOMETRIC-PAYROLL-{payload.year_month}-{eff_campus_id}",
        bypass_period_lock=(not bool(has_open_period) and eff_entry_date == end_d),
    )

    je_id = str(gl_entry.get("journal_entry_id") or gl_entry.get("id"))
    summary_ids = [r["id"] for r in rows]
    await db.execute(
        text(
            """
            UPDATE payroll_attendance_summaries
            SET status = 'POSTED_GL',
                journal_entry_id = CAST(:je_id AS uuid),
                updated_at = NOW()
            WHERE id = ANY(CAST(:ids AS uuid[]))
            """
        ),
        {"je_id": je_id, "ids": summary_ids},
    )
    await db.commit()

    return {
        "year_month": payload.year_month,
        "already_posted": False,
        "posted_count": len(summary_ids),
        "total_net_payable": float(total_net),
        "debit_account": "5110",
        "credit_account": payload.credit_account_code,
        "journal_entry_id": je_id,
        "journal_entry_no": gl_entry.get("entry_no"),
        "journal_status": gl_entry.get("status", "POSTED"),
        "status": "POSTED_GL",
    }


# ------------------------------------------------------------------
# 4. Monthly Biometric Payroll Exports (XLSX / CSV / PDF) & QR Payslip PDF
# ------------------------------------------------------------------
@biometric_payroll_router.get("/export")
async def export_biometric_payroll_sheet(
    request: Request,
    year_month: str = Query(default_factory=lambda: date.today().strftime("%Y-%m")),
    format: Literal["xlsx", "csv", "pdf"] = Query(default="xlsx"),
    campus_id: UUID | None = Query(default=None),
    locale: Literal["ar", "en"] | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.payroll.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    _parse_ym(year_month)
    items = await _fetch_summaries(db, year_month=year_month, campus_id=campus_id)
    eff_locale = locale or getattr(request.state, "locale", None) or tenant.default_locale or "ar"
    is_ar = eff_locale == "ar"

    headers = [
        "الرقم الوظيفي" if is_ar else "Emp Code",
        "الاسم" if is_ar else "Employee Name",
        "أيام الحضور" if is_ar else "Present Days",
        "أيام الغياب" if is_ar else "Absent Days",
        "دقائق التأخير" if is_ar else "Late Min",
        "ساعات إضافي" if is_ar else "OT Hrs",
        "ساعات تدريس إضافية" if is_ar else "Extra Credit Hrs",
        "الراتب الأساسي" if is_ar else "Base Salary",
        "البدلات" if is_ar else "Allowances",
        "علاوة الإضافي والتدريس" if is_ar else "OT & Teaching Bonus",
        "خصم الغياب" if is_ar else "Absence Ded.",
        "خصم التأخير" if is_ar else "Lateness Ded.",
        "خصومات أخرى" if is_ar else "Other Ded.",
        "صافي الراتب" if is_ar else "Net Payable",
        "الحالة" if is_ar else "Status",
    ]

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        for i in items:
            writer.writerow(
                [
                    i["employee_code"],
                    i["full_name_ar"] if is_ar else i["full_name_en"],
                    i["present_days"],
                    i["absent_days"],
                    i["total_late_minutes"],
                    i["total_overtime_hours"],
                    i["extra_teaching_credit_hours"],
                    i["base_salary"],
                    i["allowances_amount"],
                    i["overtime_and_teaching_bonus"],
                    i["absence_deduction"],
                    i["lateness_deduction"],
                    i["other_deductions"],
                    i["net_payable_salary"],
                    i["status"],
                ]
            )
        return Response(
            content=("\ufeff" + buf.getvalue()).encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="biometric_payroll_{year_month}.csv"'},
        )

    if format == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = f"Payroll {year_month}"
        ws.views.sheetView[0].rightToLeft = is_ar

        hdr_fill = PatternFill("solid", fgColor="0F766E")
        hdr_font = Font(bold=True, color="FFFFFF", size=10)
        ws.append(headers)
        for idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=idx)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center")

        for i in items:
            ws.append(
                [
                    i["employee_code"],
                    i["full_name_ar"] if is_ar else i["full_name_en"],
                    i["present_days"],
                    i["absent_days"],
                    i["total_late_minutes"],
                    i["total_overtime_hours"],
                    i["extra_teaching_credit_hours"],
                    i["base_salary"],
                    i["allowances_amount"],
                    i["overtime_and_teaching_bonus"],
                    i["absence_deduction"],
                    i["lateness_deduction"],
                    i["other_deductions"],
                    i["net_payable_salary"],
                    i["status"],
                ]
            )
        out = io.BytesIO()
        wb.save(out)
        return Response(
            content=out.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="biometric_payroll_{year_month}.xlsx"'},
        )

    # PDF Payroll Sheet
    trs = []
    for i in items:
        trs.append(
            f"<tr>"
            f"<td style='padding:4px;border:1px solid #cbd5e1;font-family:monospace;'>{html.escape(str(i['employee_code']))}</td>"
            f"<td style='padding:4px;border:1px solid #cbd5e1;'>{html.escape(str(i['full_name_ar'] if is_ar else i['full_name_en']))}</td>"
            f"<td style='padding:4px;border:1px solid #cbd5e1;text-align:center;'>{i['present_days']}/{i['absent_days']}</td>"
            f"<td style='padding:4px;border:1px solid #cbd5e1;text-align:center;'>{i['total_late_minutes']}m</td>"
            f"<td style='padding:4px;border:1px solid #cbd5e1;text-align:right;'>{i['base_salary']:,.2f}</td>"
            f"<td style='padding:4px;border:1px solid #cbd5e1;text-align:right;color:#047857;'>+{i['overtime_and_teaching_bonus']:,.2f}</td>"
            f"<td style='padding:4px;border:1px solid #cbd5e1;text-align:right;color:#be123c;'>-{(i['absence_deduction'] + i['lateness_deduction'] + i['other_deductions']):,.2f}</td>"
            f"<td style='padding:4px;border:1px solid #cbd5e1;text-align:right;font-weight:700;'>{i['net_payable_salary']:,.2f}</td>"
            f"</tr>"
        )
    total_net = sum(i["net_payable_salary"] for i in items)
    body_html = (
        f"<table style='width:100%;border-collapse:collapse;font-size:10px;margin-top:8px;'>"
        f"<thead><tr style='background:#0f766e;color:#fff;'>"
        f"<th style='padding:5px;'>{'الرقم' if is_ar else 'Code'}</th>"
        f"<th style='padding:5px;'>{'الموظف / عضو هيئة التدريس' if is_ar else 'Employee'}</th>"
        f"<th style='padding:5px;'>{'حضور/غياب' if is_ar else 'P/A'}</th>"
        f"<th style='padding:5px;'>{'تأخير' if is_ar else 'Late'}</th>"
        f"<th style='padding:5px;'>{'الأساسي' if is_ar else 'Base'}</th>"
        f"<th style='padding:5px;'>{'الإضافي' if is_ar else 'Bonus'}</th>"
        f"<th style='padding:5px;'>{'الخصومات' if is_ar else 'Deductions'}</th>"
        f"<th style='padding:5px;'>{'الصافي' if is_ar else 'Net'}</th>"
        f"</tr></thead><tbody>{''.join(trs)}</tbody></table>"
    )
    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="BIOMETRIC_PAYROLL_SHEET",
        title_en=f"Monthly Biometric Payroll Sheet ({year_month})",
        title_ar=f"مسير الرواتب الشهري المرتبط بالبصمة ({year_month})",
        subtitle_en=f"Employees: {len(items)} • Total Net Payable: {total_net:,.2f} {tenant.currency_code}",
        subtitle_ar=f"عدد الكادر: {len(items)} • إجمالي صافي الرواتب: {total_net:,.2f} {tenant.currency_code}",
        locale=eff_locale,
        issued_to=tenant.branding_config.get("brand_name_ar" if is_ar else "brand_name_en", tenant.slug),
        document_no=f"BIOPAY-{year_month}",
        body_html=body_html,
        include_signatures=True,
        show_accountant_signature=True,
        record_verification=True,
        created_by=current_user.user_id,
        metadata={"year_month": year_month, "total_net": total_net},
        media_root=MEDIA_ROOT,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="biometric_payroll_{year_month}.pdf"'},
    )


@biometric_payroll_router.get("/payslip/{summary_id}/pdf")
async def download_biometric_payslip_pdf(
    summary_id: UUID,
    request: Request,
    locale: Literal["ar", "en"] | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.payroll.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    """Generates a QR-Verified individual Employee Biometric Payslip PDF."""
    row = (
        await db.execute(
            text(
                """
                SELECT ps.*, ps.id::text AS id, ps.staff_id::text AS staff_id,
                       ps.journal_entry_id::text AS journal_entry_id,
                       je.entry_no AS journal_entry_no,
                       sp.campus_id::text AS campus_id,
                       sp.employee_code, sp.designation_ar, sp.designation_en,
                       sp.academic_rank, sp.bank_iban, sp.biometric_enroll_id,
                       u.full_name_ar, u.full_name_en
                FROM payroll_attendance_summaries ps
                JOIN staff_profiles sp ON sp.id = ps.staff_id
                JOIN users u ON u.id = sp.user_id
                LEFT JOIN journal_entries je ON je.id = ps.journal_entry_id
                WHERE ps.id = CAST(:id AS uuid)
                """
            ),
            {"id": str(summary_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll summary not found.")

    eff_locale = locale or getattr(request.state, "locale", None) or tenant.default_locale or "ar"
    is_ar = eff_locale == "ar"
    curr = str(row["currency_code"] or tenant.currency_code or "YER")
    emp_name = str(row["full_name_ar"] if is_ar else row["full_name_en"])
    desig = str(row["designation_ar"] if is_ar else row["designation_en"])

    key_values = [
        ("الرقم الوظيفي" if is_ar else "Employee Code", str(row["employee_code"])),
        ("اسم الموظف" if is_ar else "Employee Name", emp_name),
        ("المسمى / الرتبة" if is_ar else "Designation / Rank", desig),
        ("شهر الراتب" if is_ar else "Payroll Month", str(row["year_month"])),
        ("أيام الحضور / الغياب" if is_ar else "Present / Absent Days", f"{row['present_days']} / {row['absent_days']}"),
        ("إجمالي دقائق التأخير" if is_ar else "Total Late Minutes", f"{row['total_late_minutes']} min"),
        ("ساعات الإضافي / التدريس الإضافي" if is_ar else "Overtime / Extra Credit Hours", f"{float(row['total_overtime_hours']):.2f}h / {float(row['extra_teaching_credit_hours']):.2f}cr"),
        ("قيد دفتر الأستاذ" if is_ar else "GL Journal Entry", str(row["journal_entry_no"] or row["status"])),
    ]

    total_ded = float(row["absence_deduction"]) + float(row["lateness_deduction"]) + float(row["other_deductions"])
    body_html = (
        f"<table style='width:100%;border-collapse:collapse;font-size:11px;margin-top:10px;'>"
        f"<thead><tr style='background:#1e3a8a;color:#fff;'>"
        f"<th style='padding:7px;text-align:start;'>{'البند المالي' if is_ar else 'Payroll Line Item'}</th>"
        f"<th style='padding:7px;text-align:end;'>{'المبلغ' if is_ar else 'Amount'} ({html.escape(curr)})</th>"
        f"</tr></thead><tbody>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;'>{'الراتب الأساسي' if is_ar else 'Base Salary'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;'>{float(row['base_salary']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;'>{'البدلات الثابتة' if is_ar else 'Allowances'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;'>{float(row['allowances_amount']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;color:#047857;'>{'علاوة العمل الإضافي والساعات التدريسية' if is_ar else 'Overtime & Extra Teaching Bonus'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;color:#047857;'>+{float(row['overtime_and_teaching_bonus']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;color:#be123c;'>{'خصم أيام الغياب' if is_ar else 'Absence Deduction'} ({row['absent_days']}d)</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;color:#be123c;'>-{float(row['absence_deduction']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;color:#be123c;'>{'خصم دقائق التأخير' if is_ar else 'Lateness Deduction'} ({row['total_late_minutes']}m)</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;color:#be123c;'>-{float(row['lateness_deduction']):,.2f}</td></tr>"
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;color:#be123c;'>{'خصومات أخرى' if is_ar else 'Other Deductions'}</td><td style='padding:6px;border:1px solid #cbd5e1;text-align:end;font-family:monospace;color:#be123c;'>-{float(row['other_deductions']):,.2f}</td></tr>"
        f"<tr style='background:#f0fdfa;font-weight:800;font-size:13px;'>"
        f"<td style='padding:9px;border:1px solid #0f766e;'>{'صافي الراتب المستحق للصرف' if is_ar else 'Net Payable Salary'}</td>"
        f"<td style='padding:9px;border:1px solid #0f766e;text-align:end;font-family:monospace;color:#0f766e;'>{float(row['net_payable_salary']):,.2f} {html.escape(curr)}</td>"
        f"</tr></tbody></table>"
    )

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="BIOMETRIC_PAYSLIP",
        title_en=f"Verified Biometric Salary Payslip ({row['year_month']})",
        title_ar=f"قسيمة راتب شهرية موثقة بالبصمة ({row['year_month']})",
        subtitle_en=f"Employee: {row['full_name_en']} ({row['employee_code']})",
        subtitle_ar=f"الموظف: {row['full_name_ar']} ({row['employee_code']})",
        locale=eff_locale,
        issued_to=emp_name,
        document_no=f"SLIP-{row['employee_code']}-{row['year_month']}",
        entity_id=row["staff_id"],
        campus_id=row["campus_id"],
        key_values=key_values,
        body_html=body_html,
        include_signatures=True,
        show_accountant_signature=True,
        record_verification=True,
        created_by=current_user.user_id,
        metadata={
            "summary_id": str(summary_id),
            "year_month": row["year_month"],
            "net_payable_salary": float(row["net_payable_salary"]),
            "total_deductions": total_ded,
        },
        media_root=MEDIA_ROOT,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="payslip_{row["employee_code"]}_{row["year_month"]}.pdf"'},
    )
