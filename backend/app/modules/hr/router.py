"""HR & Payroll Router: Staff Profiles, Attendance, Leaves, Monthly Payroll Runs, Salary Slips & GL Posting."""
from __future__ import annotations

import calendar
import json
import os
import secrets
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing_gate import enforce_teacher_seat_limit
from app.core.sector_rules import (
    get_sector_policy,
    validate_civil_service_export_allowed,
)
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    hash_password,
    require_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.auth.password_policy import validate_strong_password
from app.modules.users.service import (
    issue_user_password_token,
    register_global_user_directory_best_effort,
    validate_avatar_url_for_tenant,
)
from app.modules.finance.gl_service import (
    post_payroll_disbursement_journal,
    post_payroll_journal,
    quantize_money,
)
from app.modules.sis.dossier_service import (
    calculate_dossier_completeness,
    compute_expiry_flag,
    render_staff_id_badge_and_dossier_html,
    store_entity_dossier_file,
    store_entity_photo,
    validate_document_verification_transition,
)

MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", "/app/media"))
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media")

hr_router = APIRouter(prefix="/api/v1/hr", tags=["HR & Payroll"])


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class StaffProfileCreate(BaseModel):
    user_id: UUID | None = None
    campus_id: UUID | None = None
    employee_code: str | None = Field(default=None, min_length=2, max_length=40)
    full_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    email: str | None = Field(default=None, min_length=4, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    designation_en: str = Field(..., min_length=2, max_length=100)
    designation_ar: str = Field(..., min_length=2, max_length=100)
    contract_type: Literal["FULL_TIME", "PART_TIME", "ADJUNCT", "CIVIL_SERVICE"] = "FULL_TIME"
    civil_service_grade: str | None = Field(default=None, max_length=30)
    max_weekly_periods: int = Field(default=24, ge=1, le=60)
    qualifications_json: list[dict[str, Any]] = Field(default_factory=list)
    specializations_json: list[str] = Field(default_factory=list)
    emergency_contact_json: dict[str, Any] = Field(default_factory=dict)
    basic_salary: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    allowances_json: dict[str, Decimal] = Field(default_factory=dict)
    bank_iban: str | None = Field(default=None, max_length=64)
    hire_date: date | None = None
    biometric_enroll_id: str | None = Field(default=None, max_length=64)
    rfid_card_uid: str | None = Field(default=None, max_length=64)
    shift_start_time: time | None = None
    shift_end_time: time | None = None
    grace_minutes: int | None = Field(default=None, ge=0, le=180)
    working_days_per_month: int | None = Field(default=None, ge=1, le=31)
    hourly_overtime_rate: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    credit_hour_teaching_rate: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    academic_rank: Literal[
        "PROFESSOR",
        "ASSOC_PROFESSOR",
        "ASST_PROFESSOR",
        "LECTURER",
        "TEACHING_ASSISTANT",
        "TEACHER",
        "ADMIN_STAFF",
    ] | None = None
    # Phase P4: Integrated User Account Provisioning (Roles, Avatar, Password / 1-Click Invite)
    role_codes: list[str] | None = None
    avatar_url: str | None = Field(default=None, max_length=512)
    initial_password: str | None = Field(default=None, min_length=8, max_length=128)
    must_change_password: bool = True
    generate_invite_link: bool = False


class StaffAttendanceEntry(BaseModel):
    staff_id: UUID
    status: Literal["PRESENT", "ABSENT", "LATE", "ON_LEAVE"]
    source: Literal["MANUAL", "BIOMETRIC", "MOBILE_GEOFENCE"] = "MANUAL"
    check_in_at: datetime | None = None
    check_out_at: datetime | None = None


class StaffAttendanceBulkRequest(BaseModel):
    campus_id: UUID
    attendance_date: date
    entries: list[StaffAttendanceEntry] = Field(..., min_length=1, max_length=500)


class StaffLeaveCreate(BaseModel):
    staff_id: UUID
    leave_type: Literal["ANNUAL", "SICK", "EMERGENCY", "MATERNITY", "UNPAID"]
    start_date: date
    end_date: date
    reason: str | None = Field(default=None, max_length=500)


class LeaveDecisionRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]


class PayrollGenerateRequest(BaseModel):
    campus_id: UUID | None = None
    period_month: date  # Normalized to first day of month (YYYY-MM-01)
    overtime_by_staff: dict[str, Decimal] = Field(default_factory=dict)
    extra_deductions_by_staff: dict[str, Decimal] = Field(default_factory=dict)


class PayrollPostGLRequest(BaseModel):
    disburse_immediately: bool = False


class PayrollDisburseRequest(BaseModel):
    payment_method: Literal["BANK_TRANSFER", "CASH", "CHEQUE"] = "BANK_TRANSFER"
    disbursement_date: date | None = None


# ------------------------------------------------------------------
# 1. Staff Profiles
# ------------------------------------------------------------------
@hr_router.post("/staff", status_code=status.HTTP_201_CREATED)
async def create_staff_profile(
    payload: StaffProfileCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    eff_campus_id = payload.campus_id
    if eff_campus_id is None:
        c_row = (await db.execute(text("SELECT id FROM campuses WHERE is_active = TRUE ORDER BY code LIMIT 1"))).first()
        if not c_row:
            raise HTTPException(status_code=400, detail="No active campus found.")
        eff_campus_id = c_row[0]
    assert_campus_access(current_user, eff_campus_id)
    await enforce_teacher_seat_limit(tenant.tenant_id, db, adding=1)

    if payload.contract_type == "CIVIL_SERVICE" and not payload.civil_service_grade:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="civil_service_grade is required for CIVIL_SERVICE staff contracts.",
        )

    safe_avatar_url: str | None = None
    if payload.avatar_url is not None and payload.avatar_url.strip():
        try:
            safe_avatar_url = validate_avatar_url_for_tenant(payload.avatar_url, tenant.slug)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if payload.initial_password:
        try:
            validate_strong_password(payload.initial_password)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    eff_role_codes = [
        c.strip().upper()
        for c in (payload.role_codes or ["TEACHER"])
        if c and c.strip()
    ] or ["TEACHER"]

    role_rows = (
        await db.execute(
            text("SELECT id, code FROM roles WHERE code = ANY(:codes)"),
            {"codes": eff_role_codes},
        )
    ).mappings().all()
    code_to_role_id = {r["code"]: r["id"] for r in role_rows}
    missing_roles = [c for c in eff_role_codes if c not in code_to_role_id]
    if missing_roles:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown role code(s): {', '.join(missing_roles)}",
        )

    eff_user_id = payload.user_id
    eff_must_change = bool(payload.must_change_password) if (payload.initial_password or payload.generate_invite_link) else False
    if eff_user_id is None:
        if not payload.email or not payload.full_name_en:
            raise HTTPException(
                status_code=422,
                detail="Provide either user_id or (email + full_name_en) to create an employee.",
            )
        email_clean = payload.email.strip().lower()
        existing_u = (
            await db.execute(text("SELECT id FROM users WHERE LOWER(email) = :em LIMIT 1"), {"em": email_clean})
        ).scalar_one_or_none()
        if existing_u:
            eff_user_id = existing_u
            if safe_avatar_url:
                await db.execute(
                    text("UPDATE users SET avatar_url = :av, updated_at = NOW() WHERE id = :uid"),
                    {"av": safe_avatar_url, "uid": eff_user_id},
                )
            if payload.initial_password:
                await db.execute(
                    text("UPDATE users SET password_hash = :pw, must_change_password = :mcp, updated_at = NOW() WHERE id = :uid"),
                    {"pw": hash_password(payload.initial_password), "mcp": eff_must_change, "uid": eff_user_id},
                )
        else:
            uname = f"{email_clean.split('@')[0][:24]}_{secrets.token_hex(2)}"
            raw_pwd = payload.initial_password or f"Staff#{secrets.token_hex(6)}1A!"
            new_u = (
                await db.execute(
                    text(
                        """
                        INSERT INTO users (
                            username, email, phone, password_hash,
                            full_name_en, full_name_ar, avatar_url,
                            job_title_en, job_title_ar,
                            must_change_password, is_active
                        )
                        VALUES (
                            :un, :em, :ph, :pw,
                            :fen, :far, :av,
                            :jten, :jtar,
                            :mcp, TRUE
                        )
                        RETURNING id
                        """
                    ),
                    {
                        "un": uname,
                        "em": email_clean,
                        "ph": payload.phone.strip() if payload.phone else None,
                        "pw": hash_password(raw_pwd),
                        "fen": payload.full_name_en.strip(),
                        "far": (payload.full_name_ar or payload.full_name_en).strip(),
                        "av": safe_avatar_url,
                        "jten": payload.designation_en.strip(),
                        "jtar": payload.designation_ar.strip(),
                        "mcp": eff_must_change,
                    },
                )
            ).scalar_one()
            eff_user_id = new_u
            for rc in eff_role_codes:
                await db.execute(
                    text(
                        """
                        INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                        VALUES (:uid, :rid, :cid)
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {"uid": eff_user_id, "rid": code_to_role_id[rc], "cid": eff_campus_id},
                )
    elif payload.role_codes is not None:
        await db.execute(text("DELETE FROM user_role_assignments WHERE user_id = :uid"), {"uid": eff_user_id})
        for rc in eff_role_codes:
            await db.execute(
                text(
                    """
                    INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                    VALUES (:uid, :rid, :cid)
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"uid": eff_user_id, "rid": code_to_role_id[rc], "cid": eff_campus_id},
            )

    eff_code = (
        payload.employee_code.strip().upper()
        if payload.employee_code
        else f"EMP-{date.today().year}-{secrets.token_hex(3).upper()}"
    )
    eff_hire_date = payload.hire_date or date.today()

    normalized_allowances = {
        k: float(quantize_money(v)) for k, v in payload.allowances_json.items() if quantize_money(v) >= Decimal("0.00")
    }

    row = (
        await db.execute(
            text(
                """
                INSERT INTO staff_profiles (
                    user_id, campus_id, employee_code, designation_en, designation_ar,
                    contract_type, civil_service_grade, basic_salary, allowances_json,
                    bank_iban, hire_date, max_weekly_periods,
                    biometric_enroll_id, rfid_card_uid, shift_start_time, shift_end_time,
                    grace_minutes, working_days_per_month, hourly_overtime_rate,
                    credit_hour_teaching_rate, academic_rank
                )
                VALUES (
                    :user_id, :campus_id, :employee_code, :designation_en, :designation_ar,
                    :contract_type, :civil_service_grade, :basic_salary, CAST(:allowances AS jsonb),
                    :bank_iban, :hire_date, :mwp,
                    :bio_id, :rfid_uid, COALESCE(:s_start, TIME '08:00'), COALESCE(:s_end, TIME '14:00'),
                    COALESCE(:grace_m, 15), COALESCE(:wd_pm, 26), COALESCE(:ot_rate, 0.00),
                    COALESCE(:ch_rate, 0.00), :ac_rank
                )
                RETURNING id, user_id, campus_id, employee_code, designation_en, designation_ar,
                          contract_type, civil_service_grade, basic_salary, allowances_json,
                          hire_date, is_active, biometric_enroll_id, rfid_card_uid,
                          shift_start_time, shift_end_time, grace_minutes, working_days_per_month,
                          hourly_overtime_rate, credit_hour_teaching_rate, academic_rank
                """
            ),
            {
                "user_id": eff_user_id,
                "campus_id": eff_campus_id,
                "employee_code": eff_code,
                "designation_en": payload.designation_en.strip(),
                "designation_ar": payload.designation_ar.strip(),
                "contract_type": payload.contract_type,
                "civil_service_grade": payload.civil_service_grade,
                "basic_salary": quantize_money(payload.basic_salary),
                "allowances": json.dumps(normalized_allowances),
                "bank_iban": payload.bank_iban,
                "hire_date": eff_hire_date,
                "mwp": payload.max_weekly_periods,
                "bio_id": payload.biometric_enroll_id.strip() if payload.biometric_enroll_id and payload.biometric_enroll_id.strip() else None,
                "rfid_uid": payload.rfid_card_uid.strip() if payload.rfid_card_uid and payload.rfid_card_uid.strip() else None,
                "s_start": payload.shift_start_time,
                "s_end": payload.shift_end_time,
                "grace_m": payload.grace_minutes,
                "wd_pm": payload.working_days_per_month,
                "ot_rate": quantize_money(payload.hourly_overtime_rate) if payload.hourly_overtime_rate is not None else None,
                "ch_rate": quantize_money(payload.credit_hour_teaching_rate) if payload.credit_hour_teaching_rate is not None else None,
                "ac_rank": payload.academic_rank,
            },
        )
    ).mappings().one()
    invite_info: dict[str, Any] | None = None
    if payload.generate_invite_link and not payload.initial_password:
        u_meta = (
            await db.execute(
                text("SELECT full_name_ar, full_name_en, email, phone, preferred_locale FROM users WHERE id = :uid"),
                {"uid": eff_user_id},
            )
        ).mappings().first()
        if u_meta:
            invite_info = await issue_user_password_token(
                db,
                tenant,
                user_id=str(eff_user_id),
                full_name_ar=u_meta["full_name_ar"],
                full_name_en=u_meta["full_name_en"],
                email=u_meta["email"],
                phone=u_meta["phone"],
                preferred_locale=u_meta["preferred_locale"],
                purpose="ADMIN_INVITE",
                ttl_minutes=72 * 60,
                created_by_user_id=current_user.user_id,
                channel="LINK",
                dispatch_email=True,
            )

    await db.commit()
    if payload.email or payload.phone:
        await register_global_user_directory_best_effort(
            tenant_id=tenant.tenant_id,
            identifiers=[payload.email, payload.phone],
        )

    result_payload: dict[str, Any] = {
        "id": str(row["id"]),
        "user_id": str(row["user_id"]),
        "campus_id": str(row["campus_id"]),
        "employee_code": row["employee_code"],
        "designation_en": row["designation_en"],
        "designation_ar": row["designation_ar"],
        "contract_type": row["contract_type"],
        "civil_service_grade": row["civil_service_grade"],
        "basic_salary": float(row["basic_salary"]),
        "allowances_json": row["allowances_json"],
        "biometric_enroll_id": row["biometric_enroll_id"],
        "rfid_card_uid": row["rfid_card_uid"],
        "shift_start_time": str(row["shift_start_time"])[:5] if row["shift_start_time"] else "08:00",
        "shift_end_time": str(row["shift_end_time"])[:5] if row["shift_end_time"] else "14:00",
        "grace_minutes": int(row["grace_minutes"] if row["grace_minutes"] is not None else 15),
        "working_days_per_month": int(row["working_days_per_month"] or 26),
        "hourly_overtime_rate": float(row["hourly_overtime_rate"] or 0),
        "credit_hour_teaching_rate": float(row["credit_hour_teaching_rate"] or 0),
        "academic_rank": row["academic_rank"],
        "role_codes": eff_role_codes,
        "avatar_url": safe_avatar_url,
        "must_change_password": eff_must_change,
        "institution_sector": tenant.institution_sector,
    }
    if invite_info:
        result_payload["invite"] = {
            "reset_url": invite_info["reset_url"],
            "whatsapp_url": invite_info["whatsapp_url"],
            "expires_at": invite_info["expires_at"],
            "expires_in_minutes": invite_info["expires_in_minutes"],
            "smtp_configured": invite_info["smtp_configured"],
            "email_dispatched": invite_info["email_dispatched"],
        }
        result_payload["invite_url"] = invite_info["reset_url"]
        result_payload["whatsapp_url"] = invite_info["whatsapp_url"]
    return result_payload


@hr_router.get("/staff")
async def list_staff_profiles(
    campus_id: UUID | None = Query(default=None),
    contract_type: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conditions = ["1 = 1"] if include_inactive else ["sp.is_active = TRUE"]
    params: dict[str, Any] = {}
    if campus_id is not None:
        conditions.append("sp.campus_id = :campus_id")
        params["campus_id"] = campus_id
    elif current_user.campus_ids and "*" not in current_user.permissions:
        conditions.append("sp.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]
    if contract_type:
        conditions.append("sp.contract_type = :contract_type")
        params["contract_type"] = contract_type

    rows = (
        await db.execute(
            text(
                f"""
                SELECT sp.id, sp.user_id, sp.campus_id, sp.employee_code,
                       u.full_name_en, u.full_name_ar, u.email, u.phone,
                       u.avatar_url, COALESCE(u.must_change_password, FALSE) AS must_change_password,
                       COALESCE(
                           (
                               SELECT ARRAY_REMOVE(ARRAY_AGG(DISTINCT r.code), NULL)
                               FROM user_role_assignments ura
                               JOIN roles r ON r.id = ura.role_id
                               WHERE ura.user_id = u.id
                           ),
                           ARRAY[]::varchar[]
                       ) AS role_codes,
                       sp.designation_en, sp.designation_ar, sp.contract_type,
                       sp.civil_service_grade, sp.basic_salary, sp.allowances_json,
                       sp.bank_iban, sp.max_weekly_periods, sp.hire_date, sp.is_active,
                       sp.biometric_enroll_id, sp.rfid_card_uid,
                       sp.shift_start_time, sp.shift_end_time, sp.grace_minutes,
                       sp.working_days_per_month, sp.hourly_overtime_rate,
                       sp.credit_hour_teaching_rate, sp.academic_rank
                FROM staff_profiles sp
                JOIN users u ON u.id = sp.user_id
                WHERE {' AND '.join(conditions)}
                ORDER BY sp.is_active DESC, sp.employee_code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            "id": str(r["id"]),
            "user_id": str(r["user_id"]),
            "campus_id": str(r["campus_id"]),
            "employee_code": r["employee_code"],
            "full_name_en": r["full_name_en"],
            "full_name_ar": r["full_name_ar"],
            "email": r["email"],
            "phone": r["phone"],
            "avatar_url": r["avatar_url"],
            "must_change_password": bool(r["must_change_password"]),
            "role_codes": sorted(list(r["role_codes"] or [])),
            "designation_en": r["designation_en"],
            "designation_ar": r["designation_ar"],
            "contract_type": r["contract_type"],
            "civil_service_grade": r["civil_service_grade"],
            "basic_salary": float(r["basic_salary"]),
            "allowances_json": r["allowances_json"],
            "bank_iban": r["bank_iban"],
            "max_weekly_periods": int(r["max_weekly_periods"] or 24),
            "hire_date": str(r["hire_date"]),
            "is_active": bool(r["is_active"]),
            "biometric_enroll_id": r["biometric_enroll_id"],
            "rfid_card_uid": r["rfid_card_uid"],
            "shift_start_time": str(r["shift_start_time"])[:5] if r["shift_start_time"] else "08:00",
            "shift_end_time": str(r["shift_end_time"])[:5] if r["shift_end_time"] else "14:00",
            "grace_minutes": int(r["grace_minutes"] if r["grace_minutes"] is not None else 15),
            "working_days_per_month": int(r["working_days_per_month"] or 26),
            "hourly_overtime_rate": float(r["hourly_overtime_rate"] or 0),
            "credit_hour_teaching_rate": float(r["credit_hour_teaching_rate"] or 0),
            "academic_rank": r["academic_rank"],
        }
        for r in rows
    ]


# ------------------------------------------------------------------
# 2. Staff Attendance & Leave Requests
# ------------------------------------------------------------------
@hr_router.post("/attendance/bulk")
async def record_staff_attendance_bulk(
    payload: StaffAttendanceBulkRequest,
    current_user: AuthenticatedUser = Depends(require_permission("hr.attendance.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)

    staff_ids = [e.staff_id for e in payload.entries]
    valid_ids = set(
        (
            await db.execute(
                text(
                    "SELECT id FROM staff_profiles WHERE id = ANY(:ids) AND campus_id = :campus_id"
                ),
                {"ids": staff_ids, "campus_id": payload.campus_id},
            )
        ).scalars().all()
    )
    if len(valid_ids) != len(set(staff_ids)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="One or more staff_id values do not belong to the specified campus.",
        )

    upserted = 0
    for entry in payload.entries:
        await db.execute(
            text(
                """
                INSERT INTO staff_attendance (
                    staff_id, attendance_date, check_in_at, check_out_at, status, source
                )
                VALUES (
                    :staff_id, :attendance_date, :check_in_at, :check_out_at, :status, :source
                )
                ON CONFLICT (staff_id, attendance_date)
                DO UPDATE SET
                    check_in_at = COALESCE(EXCLUDED.check_in_at, staff_attendance.check_in_at),
                    check_out_at = COALESCE(EXCLUDED.check_out_at, staff_attendance.check_out_at),
                    status = EXCLUDED.status,
                    source = EXCLUDED.source
                """
            ),
            {
                "staff_id": entry.staff_id,
                "attendance_date": payload.attendance_date,
                "check_in_at": entry.check_in_at,
                "check_out_at": entry.check_out_at,
                "status": entry.status,
                "source": entry.source,
            },
        )
        upserted += 1

    await db.commit()
    return {
        "campus_id": str(payload.campus_id),
        "attendance_date": str(payload.attendance_date),
        "records_saved": upserted,
    }


@hr_router.post("/leaves", status_code=status.HTTP_201_CREATED)
async def create_staff_leave(
    payload: StaffLeaveCreate,
    current_user: AuthenticatedUser = Depends(require_permission("hr.leaves.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if payload.end_date < payload.start_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_date cannot be earlier than start_date.",
        )

    staff = (
        await db.execute(
            text("SELECT id, campus_id FROM staff_profiles WHERE id = :id AND is_active = TRUE"),
            {"id": payload.staff_id},
        )
    ).mappings().first()
    if not staff:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found.")
    assert_campus_access(current_user, staff["campus_id"])

    row = (
        await db.execute(
            text(
                """
                INSERT INTO staff_leaves (staff_id, leave_type, start_date, end_date, reason, status)
                VALUES (:staff_id, :leave_type, :start_date, :end_date, :reason, 'PENDING')
                RETURNING id, staff_id, leave_type, start_date, end_date, status, created_at
                """
            ),
            {
                "staff_id": payload.staff_id,
                "leave_type": payload.leave_type,
                "start_date": payload.start_date,
                "end_date": payload.end_date,
                "reason": payload.reason,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": str(row["id"]),
        "staff_id": str(row["staff_id"]),
        "leave_type": row["leave_type"],
        "start_date": str(row["start_date"]),
        "end_date": str(row["end_date"]),
        "status": row["status"],
    }


class BulkLeaveDecisionRequest(BaseModel):
    leave_ids: list[UUID] = Field(..., min_length=1, max_length=200)
    decision: Literal["APPROVED", "REJECTED"]


@hr_router.post("/leaves/bulk-decision")
async def bulk_decide_staff_leaves(
    payload: BulkLeaveDecisionRequest,
    current_user: AuthenticatedUser = Depends(require_permission("hr.leaves.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Atomically approves or rejects selected staff leave requests with strict campus ABAC."""
    unique_ids = list(dict.fromkeys(payload.leave_ids))
    rows = (
        await db.execute(
            text(
                """
                SELECT sl.id::text AS id, sl.status, sp.campus_id::text AS campus_id,
                       sp.employee_code
                FROM staff_leaves sl
                JOIN staff_profiles sp ON sp.id = sl.staff_id
                WHERE sl.id = ANY(CAST(:lids AS uuid[]))
                FOR UPDATE OF sl
                """
            ),
            {"lids": [str(x) for x in unique_ids]},
        )
    ).mappings().all()

    by_id = {r["id"]: r for r in rows}
    for r in rows:
        assert_campus_access(current_user, r["campus_id"])

    updated_count = 0
    failed_count = 0
    results: list[dict[str, Any]] = []

    for lid in unique_ids:
        lid_str = str(lid)
        row = by_id.get(lid_str)
        if not row:
            failed_count += 1
            results.append({"leave_id": lid_str, "status": "NOT_FOUND", "ok": False, "error": "Leave request not found."})
            continue
        await db.execute(
            text(
                """
                UPDATE staff_leaves
                SET status = :status, approved_by = CAST(:uid AS uuid)
                WHERE id = CAST(:lid AS uuid)
                """
            ),
            {"status": payload.decision, "uid": current_user.user_id, "lid": lid_str},
        )
        updated_count += 1
        results.append(
            {
                "leave_id": lid_str,
                "employee_code": row["employee_code"],
                "status": payload.decision,
                "ok": True,
                "error": None,
            }
        )

    await db.commit()
    return {
        "decision": payload.decision,
        "total_requested": len(unique_ids),
        "updated_count": updated_count,
        "failed_count": failed_count,
        "approved_by": str(current_user.user_id),
        "results": results,
    }


@hr_router.patch("/leaves/{leave_id}/decision")
async def decide_staff_leave(
    leave_id: UUID,
    payload: LeaveDecisionRequest,
    current_user: AuthenticatedUser = Depends(require_permission("hr.leaves.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT sl.id, sl.status, sp.campus_id
                FROM staff_leaves sl
                JOIN staff_profiles sp ON sp.id = sl.staff_id
                WHERE sl.id = :lid
                """
            ),
            {"lid": leave_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Leave request not found.")
    assert_campus_access(current_user, row["campus_id"])

    await db.execute(
        text(
            """
            UPDATE staff_leaves
            SET status = :status, approved_by = :uid
            WHERE id = :lid
            """
        ),
        {"status": payload.decision, "uid": current_user.user_id, "lid": leave_id},
    )
    await db.commit()
    return {"id": str(leave_id), "status": payload.decision, "approved_by": str(current_user.user_id)}


# ------------------------------------------------------------------
# 3. Monthly Payroll Run Generator, Salary Slips & Automatic GL Posting
# ------------------------------------------------------------------
@hr_router.post("/payroll/runs/generate", status_code=status.HTTP_201_CREATED)
async def generate_monthly_payroll_run(
    payload: PayrollGenerateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.payroll.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Generates a monthly DRAFT payroll run factoring allowances, overtime, and unpaid leave/absences."""
    eff_campus_id = payload.campus_id
    if eff_campus_id is None:
        c_row = (await db.execute(text("SELECT id FROM campuses WHERE is_active = TRUE ORDER BY code LIMIT 1"))).first()
        if not c_row:
            raise HTTPException(status_code=400, detail="No active campus found.")
        eff_campus_id = c_row[0]
    assert_campus_access(current_user, eff_campus_id)

    period_start = payload.period_month.replace(day=1)
    days_in_month = calendar.monthrange(period_start.year, period_start.month)[1]
    period_end = period_start.replace(day=days_in_month)

    existing = (
        await db.execute(
            text(
                """
                SELECT id, status FROM payroll_runs
                WHERE campus_id = :campus_id AND period_month = :period_month
                """
            ),
            {"campus_id": eff_campus_id, "period_month": period_start},
        )
    ).mappings().first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Payroll run for {period_start.strftime('%Y-%m')} already exists (status={existing['status']}).",
        )

    staff_rows = (
        await db.execute(
            text(
                """
                SELECT id, employee_code, contract_type, civil_service_grade,
                       basic_salary, allowances_json
                FROM staff_profiles
                WHERE campus_id = :campus_id AND is_active = TRUE
                ORDER BY employee_code ASC
                """
            ),
            {"campus_id": eff_campus_id},
        )
    ).mappings().all()
    if not staff_rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active staff profiles found for this campus.",
        )

    run_id = (
        await db.execute(
            text(
                """
                INSERT INTO payroll_runs (campus_id, period_month, status, created_by)
                VALUES (:campus_id, :period_month, 'DRAFT', :created_by)
                RETURNING id
                """
            ),
            {
                "campus_id": eff_campus_id,
                "period_month": period_start,
                "created_by": current_user.user_id,
            },
        )
    ).scalar_one()

    total_gross = Decimal("0.00")
    total_deductions = Decimal("0.00")
    total_net = Decimal("0.00")
    items_created = 0

    for st in staff_rows:
        sid = st["id"]
        basic = quantize_money(st["basic_salary"])
        allowances_dict = st["allowances_json"] if isinstance(st["allowances_json"], dict) else {}
        allowances_total = sum(
            (quantize_money(v) for v in allowances_dict.values()),
            Decimal("0.00"),
        )
        overtime = quantize_money(payload.overtime_by_staff.get(str(sid), Decimal("0.00")))

        # Count unexcused absences and approved UNPAID leave days within period
        absent_days = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COUNT(*)
                        FROM staff_attendance
                        WHERE staff_id = :sid
                          AND attendance_date BETWEEN :start_d AND :end_d
                          AND status = 'ABSENT'
                        """
                    ),
                    {"sid": sid, "start_d": period_start, "end_d": period_end},
                )
            ).scalar_one()
            or 0
        )

        unpaid_leave_days = int(
            (
                await db.execute(
                    text(
                        """
                        SELECT COALESCE(SUM(
                            LEAST(end_date, :end_d) - GREATEST(start_date, :start_d) + 1
                        ), 0)
                        FROM staff_leaves
                        WHERE staff_id = :sid
                          AND leave_type = 'UNPAID'
                          AND status = 'APPROVED'
                          AND start_date <= :end_d
                          AND end_date >= :start_d
                        """
                    ),
                    {"sid": sid, "start_d": period_start, "end_d": period_end},
                )
            ).scalar_one()
            or 0
        )

        unpaid_days = min(days_in_month, absent_days + unpaid_leave_days)
        daily_rate = basic / Decimal(days_in_month) if days_in_month > 0 else Decimal("0.00")
        attendance_deduction = quantize_money(daily_rate * Decimal(unpaid_days))
        extra_deduction = quantize_money(payload.extra_deductions_by_staff.get(str(sid), Decimal("0.00")))
        gross = quantize_money(basic + allowances_total + overtime)
        deductions = min(gross, quantize_money(attendance_deduction + extra_deduction))
        net = max(Decimal("0.00"), quantize_money(gross - deductions))

        breakdown = {
            "contract_type": st["contract_type"],
            "civil_service_grade": st["civil_service_grade"],
            "allowances": allowances_dict,
            "absent_days": absent_days,
            "unpaid_leave_days": unpaid_leave_days,
            "attendance_deduction": float(attendance_deduction),
            "extra_deduction": float(extra_deduction),
        }

        await db.execute(
            text(
                """
                INSERT INTO payroll_items (
                    payroll_run_id, staff_id, basic_salary, allowances_total,
                    overtime_amount, deductions_total, net_salary, breakdown_json
                )
                VALUES (
                    :run_id, :sid, :basic, :allowances, :overtime,
                    :deductions, :net, CAST(:breakdown AS jsonb)
                )
                """
            ),
            {
                "run_id": run_id,
                "sid": sid,
                "basic": basic,
                "allowances": allowances_total,
                "overtime": overtime,
                "deductions": deductions,
                "net": net,
                "breakdown": json.dumps(breakdown),
            },
        )
        total_gross += gross
        total_deductions += deductions
        total_net += net
        items_created += 1

    await db.execute(
        text(
            """
            UPDATE payroll_runs
            SET total_gross = :gross, total_deductions = :deductions, total_net = :net
            WHERE id = :run_id
            """
        ),
        {
            "gross": total_gross,
            "deductions": total_deductions,
            "net": total_net,
            "run_id": run_id,
        },
    )
    await db.commit()
    return {
        "payroll_run_id": str(run_id),
        "campus_id": str(payload.campus_id),
        "period_month": str(period_start),
        "status": "DRAFT",
        "staff_count": items_created,
        "total_gross": float(total_gross),
        "total_deductions": float(total_deductions),
        "total_net": float(total_net),
        "institution_sector": tenant.institution_sector,
    }


@hr_router.get("/payroll/runs/{run_id}/slips")
async def list_payroll_salary_slips(
    run_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("hr.payroll.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    run = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, period_month, status, total_gross,
                       total_deductions, total_net, journal_entry_id
                FROM payroll_runs
                WHERE id = :run_id
                """
            ),
            {"run_id": run_id},
        )
    ).mappings().first()
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll run not found.")
    assert_campus_access(current_user, run["campus_id"])

    slips = (
        await db.execute(
            text(
                """
                SELECT pi.id, pi.staff_id, sp.employee_code, u.full_name_en, u.full_name_ar,
                       sp.designation_en, sp.designation_ar, sp.contract_type, sp.bank_iban,
                       pi.basic_salary, pi.allowances_total, pi.overtime_amount,
                       pi.deductions_total, pi.net_salary, pi.breakdown_json
                FROM payroll_items pi
                JOIN staff_profiles sp ON sp.id = pi.staff_id
                JOIN users u ON u.id = sp.user_id
                WHERE pi.payroll_run_id = :run_id
                ORDER BY sp.employee_code ASC
                """
            ),
            {"run_id": run_id},
        )
    ).mappings().all()

    return {
        "payroll_run_id": str(run["id"]),
        "period_month": str(run["period_month"]),
        "status": run["status"],
        "journal_entry_id": str(run["journal_entry_id"]) if run["journal_entry_id"] else None,
        "total_gross": float(run["total_gross"]),
        "total_deductions": float(run["total_deductions"]),
        "total_net": float(run["total_net"]),
        "slips": [
            {
                "item_id": str(s["id"]),
                "staff_id": str(s["staff_id"]),
                "employee_code": s["employee_code"],
                "full_name_en": s["full_name_en"],
                "full_name_ar": s["full_name_ar"],
                "designation_en": s["designation_en"],
                "designation_ar": s["designation_ar"],
                "contract_type": s["contract_type"],
                "bank_iban": s["bank_iban"],
                "basic_salary": float(s["basic_salary"]),
                "allowances_total": float(s["allowances_total"]),
                "overtime_amount": float(s["overtime_amount"]),
                "deductions_total": float(s["deductions_total"]),
                "net_salary": float(s["net_salary"]),
                "breakdown": s["breakdown_json"],
            }
            for s in slips
        ],
    }


@hr_router.post("/payroll/runs/{run_id}/post-gl")
async def post_payroll_run_to_gl(
    run_id: UUID,
    payload: PayrollPostGLRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.payroll.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Approves a payroll run (Maker != Checker) and posts gross-to-net GL entry (DR 5200 / CR 2200 / CR 2150 or 1102)."""
    if not get_sector_policy(tenant.institution_sector).allow_private_payroll_gl_posting:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "[SECTOR_PAYROLL_GL_DISABLED] PUBLIC sector schools are funded via civil-service "
                "ministry payroll; use export_civil_service_sheet instead of posting private payroll to GL."
            ),
        )
    run = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, period_month, status, total_gross,
                       total_deductions, total_net, journal_entry_id, created_by
                FROM payroll_runs
                WHERE id = :run_id
                FOR UPDATE
                """
            ),
            {"run_id": run_id},
        )
    ).mappings().first()
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll run not found.")
    assert_campus_access(current_user, run["campus_id"])

    if run["created_by"] is not None and str(run["created_by"]) == str(current_user.user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Segregation of Duties violation: the user who generated a payroll run cannot approve/post it to GL.",
        )

    if run["journal_entry_id"] is not None:
        return {
            "payroll_run_id": str(run["id"]),
            "status": run["status"],
            "journal_entry_id": str(run["journal_entry_id"]),
            "already_posted": True,
        }

    net_total = quantize_money(run["total_net"])
    gross_total = quantize_money(run["total_gross"])
    deductions_total = quantize_money(run["total_deductions"])
    if net_total <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot post a zero-net payroll run to the General Ledger.",
        )

    gl_entry = await post_payroll_journal(
        db,
        campus_id=run["campus_id"],
        payroll_run_id=run["id"],
        period_month=run["period_month"],
        total_net=net_total,
        total_gross=gross_total,
        total_deductions=deductions_total,
        disburse_immediately=payload.disburse_immediately,
        created_by=current_user.user_id,
    )

    next_status = "PAID" if payload.disburse_immediately else "APPROVED"
    await db.execute(
        text(
            """
            UPDATE payroll_runs
            SET status = :status, journal_entry_id = :je_id
            WHERE id = :run_id
            """
        ),
        {
            "status": next_status,
            "je_id": UUID(gl_entry["journal_entry_id"]),
            "run_id": run["id"],
        },
    )
    await db.commit()
    return {
        "payroll_run_id": str(run["id"]),
        "status": next_status,
        "journal_entry": gl_entry,
        "already_posted": False,
    }


@hr_router.post("/payroll/runs/{run_id}/disburse")
async def disburse_approved_payroll_run(
    run_id: UUID,
    payload: PayrollDisburseRequest,
    current_user: AuthenticatedUser = Depends(require_permission("finance.gl.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Settles an APPROVED payroll run by posting DR 2150 Salaries Payable / CR 1102 Bank (or 1101 Cash)."""
    run = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, period_month, status, total_net, journal_entry_id
                FROM payroll_runs
                WHERE id = :run_id
                FOR UPDATE
                """
            ),
            {"run_id": run_id},
        )
    ).mappings().first()
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll run not found.")
    assert_campus_access(current_user, run["campus_id"])

    if run["status"] == "PAID":
        return {"payroll_run_id": str(run["id"]), "status": "PAID", "already_disbursed": True}
    if run["status"] != "APPROVED" or run["journal_entry_id"] is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Payroll run must be APPROVED and posted to GL before disbursement.",
        )

    gl_entry = await post_payroll_disbursement_journal(
        db,
        campus_id=run["campus_id"],
        payroll_run_id=run["id"],
        disbursement_date=payload.disbursement_date or date.today(),
        total_net=quantize_money(run["total_net"]),
        payment_method=payload.payment_method,
        created_by=current_user.user_id,
    )
    await db.execute(
        text("UPDATE payroll_runs SET status = 'PAID' WHERE id = :run_id"),
        {"run_id": run["id"]},
    )
    await db.commit()
    return {
        "payroll_run_id": str(run["id"]),
        "status": "PAID",
        "disbursement_journal_entry": gl_entry,
        "already_disbursed": False,
    }


@hr_router.post("/payroll/runs/{run_id}/export-ministry")
@hr_router.post("/payroll/runs/{run_id}/export-civil-service-sheet")
async def export_public_school_ministry_payroll(
    run_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.payroll.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Exports civil-service attendance & payroll sheet for Public/Government schools."""
    validate_civil_service_export_allowed(tenant.institution_sector)

    run = (
        await db.execute(
            text(
                "SELECT id, campus_id, period_month, status FROM payroll_runs WHERE id = :run_id FOR UPDATE"
            ),
            {"run_id": run_id},
        )
    ).mappings().first()
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payroll run not found.")
    assert_campus_access(current_user, run["campus_id"])

    rows = (
        await db.execute(
            text(
                """
                SELECT sp.employee_code, u.full_name_ar, u.full_name_en,
                       sp.civil_service_grade, pi.breakdown_json, pi.net_salary
                FROM payroll_items pi
                JOIN staff_profiles sp ON sp.id = pi.staff_id
                JOIN users u ON u.id = sp.user_id
                WHERE pi.payroll_run_id = :run_id
                ORDER BY sp.employee_code ASC
                """
            ),
            {"run_id": run_id},
        )
    ).mappings().all()

    await db.execute(
        text("UPDATE payroll_runs SET status = 'EXPORTED_MINISTRY' WHERE id = :run_id"),
        {"run_id": run_id},
    )
    await db.commit()
    return {
        "payroll_run_id": str(run_id),
        "period_month": str(run["period_month"]),
        "status": "EXPORTED_MINISTRY",
        "ministry_records": [
            {
                "employee_code": r["employee_code"],
                "full_name_ar": r["full_name_ar"],
                "full_name_en": r["full_name_en"],
                "civil_service_grade": r["civil_service_grade"],
                "absent_days": (r["breakdown_json"] or {}).get("absent_days", 0),
                "unpaid_leave_days": (r["breakdown_json"] or {}).get("unpaid_leave_days", 0),
                "reference_net_salary": float(r["net_salary"]),
            }
            for r in rows
        ],
    }


export_civil_service_sheet = export_public_school_ministry_payroll


# ------------------------------------------------------------------
# 4. Phase E7.2: Teacher / Staff 360° Profile, Personal Photo & Personnel Dossier
# ------------------------------------------------------------------
class StaffProfileUpdateRequest(BaseModel):
    qualifications_json: list[dict[str, Any]] | None = None
    specializations_json: list[str] | None = None
    max_weekly_periods: int | None = Field(default=None, ge=1, le=60)
    contract_type: Literal["FULL_TIME", "PART_TIME", "ADJUNCT", "CIVIL_SERVICE"] | None = None
    civil_service_grade: str | None = Field(default=None, max_length=30)
    emergency_contact_json: dict[str, Any] | None = None


class StaffDocumentVerifyRequest(BaseModel):
    verification_status: Literal["PENDING", "VERIFIED", "REJECTED"]
    rejection_reason: str | None = Field(default=None, max_length=500)


async def _load_staff_and_enforce_access(
    db: AsyncSession,
    *,
    staff_id: UUID,
    current_user: AuthenticatedUser,
    allow_self: bool = False,
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT sp.id::text AS id, sp.user_id::text AS user_id, sp.campus_id::text AS campus_id,
                       sp.employee_code, sp.photo_url, sp.designation_en, sp.designation_ar,
                       sp.qualifications_json, sp.specializations_json, sp.max_weekly_periods,
                       sp.contract_type, sp.civil_service_grade, sp.basic_salary,
                       sp.allowances_json, sp.hire_date, sp.emergency_contact_json,
                       u.full_name_en, u.full_name_ar, u.email, u.phone
                FROM staff_profiles sp
                JOIN users u ON u.id = sp.user_id
                WHERE sp.id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(staff_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found.")
    if allow_self and str(row["user_id"]) == str(current_user.user_id):
        return dict(row)
    assert_campus_access(current_user, row["campus_id"])
    return dict(row)


@hr_router.get("/staff/{staff_id}")
async def get_staff_360_profile(
    staff_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns full Teacher/Staff 360° profile, leaves, personnel documents, and dossier completeness."""
    staff = await _load_staff_and_enforce_access(
        db, staff_id=staff_id, current_user=current_user, allow_self=True
    )
    leaves = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, leave_type, start_date, end_date, status, reason, created_at
                FROM staff_leaves
                WHERE staff_id = CAST(:sid AS uuid)
                ORDER BY start_date DESC
                LIMIT 20
                """
            ),
            {"sid": str(staff_id)},
        )
    ).mappings().all()

    doc_rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, staff_id::text AS staff_id, campus_id::text AS campus_id,
                       document_type, title_en, title_ar, file_url, file_mime_type,
                       file_size_bytes, sha256_hash, verification_status, rejection_reason,
                       issued_at, expires_at, verified_by::text AS verified_by,
                       verified_at, created_at
                FROM staff_documents
                WHERE staff_id = CAST(:sid AS uuid)
                ORDER BY created_at DESC
                """
            ),
            {"sid": str(staff_id)},
        )
    ).mappings().all()
    documents = [{**dict(d), "expiry_flag": compute_expiry_flag(d["expires_at"])} for d in doc_rows]
    completeness = calculate_dossier_completeness(
        "staff", documents, has_photo=bool(staff.get("photo_url"))
    )

    return {
        **staff,
        "basic_salary": float(staff["basic_salary"]) if staff.get("basic_salary") is not None else 0.0,
        "leaves": [dict(lv) for lv in leaves],
        "documents": documents,
        "dossier_completeness": completeness,
    }


@hr_router.patch("/staff/{staff_id}/profile")
async def update_staff_360_profile(
    staff_id: UUID,
    payload: StaffProfileUpdateRequest,
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Updates Teacher/Staff 360° qualifications, specializations, load cap, and emergency contacts."""
    await _load_staff_and_enforce_access(db, staff_id=staff_id, current_user=current_user)
    updates: list[str] = []
    params: dict[str, Any] = {"sid": str(staff_id)}

    if payload.qualifications_json is not None:
        updates.append("qualifications_json = CAST(:qual AS jsonb)")
        params["qual"] = json.dumps(payload.qualifications_json, ensure_ascii=False)
    if payload.specializations_json is not None:
        updates.append("specializations_json = CAST(:spec AS jsonb)")
        params["spec"] = json.dumps(payload.specializations_json, ensure_ascii=False)
    if payload.max_weekly_periods is not None:
        updates.append("max_weekly_periods = :max_periods")
        params["max_periods"] = payload.max_weekly_periods
    if payload.contract_type is not None:
        updates.append("contract_type = :contract_type")
        params["contract_type"] = payload.contract_type
    if payload.civil_service_grade is not None:
        updates.append("civil_service_grade = :cs_grade")
        params["cs_grade"] = payload.civil_service_grade
    if payload.emergency_contact_json is not None:
        updates.append("emergency_contact_json = CAST(:ec AS jsonb)")
        params["ec"] = json.dumps(payload.emergency_contact_json, ensure_ascii=False)

    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No profile fields supplied.")

    updated = (
        await db.execute(
            text(
                f"""
                UPDATE staff_profiles
                SET {', '.join(updates)}
                WHERE id = CAST(:sid AS uuid)
                RETURNING id::text AS id, employee_code, photo_url, qualifications_json,
                          specializations_json, max_weekly_periods, contract_type,
                          civil_service_grade, emergency_contact_json
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return dict(updated)


@hr_router.post("/staff/{staff_id}/photo")
async def upload_staff_personal_photo(
    staff_id: UUID,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Uploads staff personal photo (PNG/JPG/WebP <= 2 MB) confined to `/media/{slug}/staff/{id}/photo.*`."""
    staff = await _load_staff_and_enforce_access(db, staff_id=staff_id, current_user=current_user)
    raw_bytes = await file.read()
    try:
        photo_url, saved_path, cleaned_old = store_entity_photo(
            media_root=MEDIA_ROOT,
            tenant_slug=tenant.slug,
            entity_kind="staff",
            entity_id=str(staff_id),
            raw_bytes=raw_bytes,
            content_type=file.content_type or "",
            old_photo_url=staff.get("photo_url"),
            media_base_url=MEDIA_BASE_URL,
        )
        if not saved_path.resolve().is_relative_to(MEDIA_ROOT.resolve()):
            raise ValueError("Staff photo escaped MEDIA_ROOT boundary.")
    except ValueError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "exceeds maximum" in str(exc).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    await db.execute(
        text("UPDATE staff_profiles SET photo_url = :url WHERE id = CAST(:sid AS uuid)"),
        {"url": photo_url, "sid": str(staff_id)},
    )
    await db.commit()
    return {
        "staff_id": str(staff_id),
        "photo_url": photo_url,
        "previous_photo_cleaned": cleaned_old,
    }


@hr_router.get("/staff/{staff_id}/documents")
async def list_staff_official_documents(
    staff_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Lists official HR personnel dossier files with expiry alert flags and completeness score."""
    staff = await _load_staff_and_enforce_access(
        db, staff_id=staff_id, current_user=current_user, allow_self=True
    )
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, staff_id::text AS staff_id, campus_id::text AS campus_id,
                       document_type, title_en, title_ar, file_url, file_mime_type,
                       file_size_bytes, sha256_hash, verification_status, rejection_reason,
                       issued_at, expires_at, verified_by::text AS verified_by,
                       verified_at, created_at
                FROM staff_documents
                WHERE staff_id = CAST(:sid AS uuid)
                ORDER BY created_at DESC
                """
            ),
            {"sid": str(staff_id)},
        )
    ).mappings().all()
    items = [{**dict(r), "expiry_flag": compute_expiry_flag(r["expires_at"])} for r in rows]
    return {
        "staff_id": str(staff_id),
        "items": items,
        "dossier_completeness": calculate_dossier_completeness(
            "staff", items, has_photo=bool(staff.get("photo_url"))
        ),
    }


@hr_router.post("/staff/{staff_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_staff_official_document(
    staff_id: UUID,
    document_type: str = Form(...),
    title_en: str = Form(...),
    title_ar: str = Form(...),
    issued_at: date | None = Form(default=None),
    expires_at: date | None = Form(default=None),
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Uploads an official staff personnel file strictly under `/media/{slug}/staff/{id}/files/`."""
    staff = await _load_staff_and_enforce_access(db, staff_id=staff_id, current_user=current_user)
    raw_bytes = await file.read()
    try:
        file_url, saved_path, sha256_hex, size_bytes, mime = store_entity_dossier_file(
            media_root=MEDIA_ROOT,
            tenant_slug=tenant.slug,
            entity_kind="staff",
            entity_id=str(staff_id),
            document_type=document_type,
            raw_bytes=raw_bytes,
            content_type=file.content_type or "",
            media_base_url=MEDIA_BASE_URL,
        )
        if not saved_path.resolve().is_relative_to(MEDIA_ROOT.resolve()):
            raise ValueError("Staff dossier file escaped MEDIA_ROOT boundary.")
    except ValueError as exc:
        code = (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if "exceeds maximum" in str(exc).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc

    row = (
        await db.execute(
            text(
                """
                INSERT INTO staff_documents (
                    staff_id, campus_id, document_type, title_en, title_ar,
                    file_url, file_mime_type, file_size_bytes, sha256_hash,
                    verification_status, issued_at, expires_at, uploaded_by
                )
                VALUES (
                    CAST(:sid AS uuid), CAST(:cid AS uuid), :doc_type, :title_en, :title_ar,
                    :file_url, :mime, :size_bytes, :sha256,
                    'PENDING', :issued_at, :expires_at, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, staff_id::text AS staff_id, document_type,
                          title_en, title_ar, file_url, file_mime_type, file_size_bytes,
                          sha256_hash, verification_status, issued_at, expires_at, created_at
                """
            ),
            {
                "sid": str(staff_id),
                "cid": staff.get("campus_id"),
                "doc_type": document_type.strip().upper(),
                "title_en": title_en.strip(),
                "title_ar": title_ar.strip(),
                "file_url": file_url,
                "mime": mime,
                "size_bytes": size_bytes,
                "sha256": sha256_hex,
                "issued_at": issued_at,
                "expires_at": expires_at,
                "uid": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "expiry_flag": compute_expiry_flag(row["expires_at"])}


@hr_router.patch("/staff/{staff_id}/documents/{document_id}/verify")
async def verify_staff_official_document(
    staff_id: UUID,
    document_id: UUID,
    payload: StaffDocumentVerifyRequest,
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Transitions a staff personnel document (`PENDING` -> `VERIFIED` / `REJECTED`) with audit trail."""
    await _load_staff_and_enforce_access(db, staff_id=staff_id, current_user=current_user)
    doc = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, verification_status
                FROM staff_documents
                WHERE id = CAST(:did AS uuid) AND staff_id = CAST(:sid AS uuid)
                FOR UPDATE
                """
            ),
            {"did": str(document_id), "sid": str(staff_id)},
        )
    ).mappings().first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff document not found.")

    try:
        next_status = validate_document_verification_transition(
            doc["verification_status"],
            payload.verification_status,
            rejection_reason=payload.rejection_reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    updated = (
        await db.execute(
            text(
                """
                UPDATE staff_documents
                SET verification_status = :next_status,
                    rejection_reason = :reason,
                    verified_by = CAST(:uid AS uuid),
                    verified_at = NOW(),
                    updated_at = NOW()
                WHERE id = CAST(:did AS uuid)
                RETURNING id::text AS id, staff_id::text AS staff_id, document_type,
                          verification_status, rejection_reason,
                          verified_by::text AS verified_by, verified_at, expires_at
                """
            ),
            {
                "next_status": next_status,
                "reason": payload.rejection_reason.strip() if payload.rejection_reason else None,
                "uid": current_user.user_id,
                "did": str(document_id),
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(updated), "expiry_flag": compute_expiry_flag(updated["expires_at"])}


@hr_router.get("/staff/{staff_id}/id-badge-pdf", response_class=HTMLResponse)
async def render_staff_id_badge_pdf(
    staff_id: UUID,
    locale: str = Query(default="ar", pattern="^(ar|en)$"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> HTMLResponse:
    """Returns a printable bilingual RTL/LTR Staff ID Badge & Personnel Dossier ready for WeasyPrint."""
    staff = await _load_staff_and_enforce_access(
        db, staff_id=staff_id, current_user=current_user, allow_self=True
    )
    docs = (
        await db.execute(
            text(
                """
                SELECT title_en, title_ar, verification_status, expires_at
                FROM staff_documents
                WHERE staff_id = CAST(:sid AS uuid)
                ORDER BY created_at DESC
                """
            ),
            {"sid": str(staff_id)},
        )
    ).mappings().all()

    rendered = render_staff_id_badge_and_dossier_html(
        {**staff, "documents": [dict(d) for d in docs]},
        tenant_slug=tenant.slug,
        school_name_ar=tenant.branding_config.get("brand_name_ar", tenant.slug),
        school_name_en=tenant.branding_config.get("brand_name_en", tenant.slug),
        locale=locale,
    )
    return HTMLResponse(content=rendered)


@hr_router.get("/leaves")
async def list_staff_leaves(
    _user: AuthenticatedUser = Depends(require_permission("hr.staff.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT l.id::text AS id, l.staff_id::text AS staff_id,
                       sp.employee_code, u.full_name_en, u.full_name_ar,
                       l.leave_type, l.start_date::text AS start_date,
                       l.end_date::text AS end_date, l.reason, l.status, l.created_at
                FROM staff_leaves l
                JOIN staff_profiles sp ON sp.id = l.staff_id
                LEFT JOIN users u ON u.id = sp.user_id
                ORDER BY l.created_at DESC
                LIMIT 100
                """
            )
        )
    ).mappings().all()
    out = []
    for r in rows:
        item = dict(r)
        if hasattr(item.get("created_at"), "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


@hr_router.get("/payroll/runs")
async def list_payroll_runs(
    _user: AuthenticatedUser = Depends(require_permission("hr.payroll.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, campus_id::text AS campus_id, period_month, status,
                       total_gross::float AS total_gross,
                       total_deductions::float AS total_deductions,
                       total_net::float AS total_net, created_at
                FROM payroll_runs
                ORDER BY period_month DESC, created_at DESC
                LIMIT 50
                """
            )
        )
    ).mappings().all()
    out = []
    for r in rows:
        item = dict(r)
        if hasattr(item.get("created_at"), "isoformat"):
            item["created_at"] = item["created_at"].isoformat()
        out.append(item)
    return out


class StaffAmendPayload(BaseModel):
    full_name_en: str | None = Field(default=None, min_length=2, max_length=255)
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    designation_en: str | None = Field(default=None, min_length=2, max_length=100)
    designation_ar: str | None = Field(default=None, min_length=2, max_length=100)
    contract_type: Literal["FULL_TIME", "PART_TIME", "ADJUNCT", "CIVIL_SERVICE"] | None = None
    civil_service_grade: str | None = Field(default=None, max_length=30)
    basic_salary: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    bank_iban: str | None = Field(default=None, max_length=64)
    max_weekly_periods: int | None = Field(default=None, ge=1, le=60)
    is_active: bool | None = None
    biometric_enroll_id: str | None = Field(default=None, max_length=64)
    rfid_card_uid: str | None = Field(default=None, max_length=64)
    shift_start_time: time | None = None
    shift_end_time: time | None = None
    grace_minutes: int | None = Field(default=None, ge=0, le=180)
    working_days_per_month: int | None = Field(default=None, ge=1, le=31)
    hourly_overtime_rate: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    credit_hour_teaching_rate: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    academic_rank: Literal[
        "PROFESSOR",
        "ASSOC_PROFESSOR",
        "ASST_PROFESSOR",
        "LECTURER",
        "TEACHING_ASSISTANT",
        "TEACHER",
        "ADMIN_STAFF",
    ] | None = None
    role_codes: list[str] | None = None
    avatar_url: str | None = Field(default=None, max_length=512)
    initial_password: str | None = Field(default=None, min_length=8, max_length=128)
    must_change_password: bool | None = None
    generate_invite_link: bool = False


@hr_router.patch("/staff/{staff_id}")
async def amend_staff_contract_and_profile(
    staff_id: UUID,
    payload: StaffAmendPayload,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id::text AS id, user_id::text AS user_id, campus_id FROM staff_profiles WHERE id = CAST(:sid AS uuid)"),
            {"sid": str(staff_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Staff profile not found.")
    assert_campus_access(current_user, existing["campus_id"])

    sp_sets: list[str] = []
    sp_params: dict[str, Any] = {"sid": str(staff_id)}
    for col in (
        "designation_en",
        "designation_ar",
        "contract_type",
        "civil_service_grade",
        "bank_iban",
        "max_weekly_periods",
        "is_active",
        "shift_start_time",
        "shift_end_time",
        "grace_minutes",
        "working_days_per_month",
        "academic_rank",
    ):
        val = getattr(payload, col)
        if val is not None:
            sp_sets.append(f"{col} = :{col}")
            sp_params[col] = val.strip() if isinstance(val, str) else val
    for opt_str_col in ("biometric_enroll_id", "rfid_card_uid"):
        val = getattr(payload, opt_str_col)
        if val is not None:
            sp_sets.append(f"{opt_str_col} = :{opt_str_col}")
            sp_params[opt_str_col] = val.strip() or None
    for money_col in ("basic_salary", "hourly_overtime_rate", "credit_hour_teaching_rate"):
        val = getattr(payload, money_col)
        if val is not None:
            sp_sets.append(f"{money_col} = :{money_col}")
            sp_params[money_col] = quantize_money(val)

    if sp_sets:
        await db.execute(text(f"UPDATE staff_profiles SET {', '.join(sp_sets)} WHERE id = CAST(:sid AS uuid)"), sp_params)

    u_sets: list[str] = []
    u_params: dict[str, Any] = {"uid": existing["user_id"]}
    if payload.full_name_en is not None:
        u_sets.append("full_name_en = :fen")
        u_params["fen"] = payload.full_name_en.strip()
    if payload.full_name_ar is not None:
        u_sets.append("full_name_ar = :far")
        u_params["far"] = payload.full_name_ar.strip()
    if payload.phone is not None:
        u_sets.append("phone = :ph")
        u_params["ph"] = payload.phone.strip() or None
    if payload.avatar_url is not None:
        try:
            safe_av = validate_avatar_url_for_tenant(payload.avatar_url, tenant.slug)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        u_sets.append("avatar_url = :av")
        u_params["av"] = safe_av
    if payload.initial_password is not None:
        try:
            validate_strong_password(payload.initial_password)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        u_sets.append("password_hash = :pw")
        u_params["pw"] = hash_password(payload.initial_password)
        u_sets.append("must_change_password = :mcp")
        u_params["mcp"] = True if payload.must_change_password is None else bool(payload.must_change_password)
    elif payload.must_change_password is not None:
        u_sets.append("must_change_password = :mcp")
        u_params["mcp"] = bool(payload.must_change_password)
    if u_sets and existing["user_id"]:
        u_sets.append("updated_at = NOW()")
        await db.execute(text(f"UPDATE users SET {', '.join(u_sets)} WHERE id = CAST(:uid AS uuid)"), u_params)

    if payload.role_codes is not None and existing["user_id"]:
        clean_codes = [c.strip().upper() for c in payload.role_codes if c and c.strip()]
        if not clean_codes:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="At least one role is required.")
        r_rows = (
            await db.execute(text("SELECT id, code FROM roles WHERE code = ANY(:codes)"), {"codes": clean_codes})
        ).mappings().all()
        cmap = {r["code"]: r["id"] for r in r_rows}
        miss = [c for c in clean_codes if c not in cmap]
        if miss:
            raise HTTPException(status_code=422, detail=f"Unknown role code(s): {', '.join(miss)}")
        await db.execute(text("DELETE FROM user_role_assignments WHERE user_id = CAST(:uid AS uuid)"), {"uid": existing["user_id"]})
        for c in clean_codes:
            await db.execute(
                text(
                    """
                    INSERT INTO user_role_assignments (user_id, role_id, campus_id)
                    VALUES (CAST(:uid AS uuid), :rid, :cid)
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"uid": existing["user_id"], "rid": cmap[c], "cid": existing["campus_id"]},
            )

    invite_info: dict[str, Any] | None = None
    if payload.generate_invite_link and existing["user_id"] and not payload.initial_password:
        u_meta = (
            await db.execute(
                text("SELECT full_name_ar, full_name_en, email, phone, preferred_locale FROM users WHERE id = CAST(:uid AS uuid)"),
                {"uid": existing["user_id"]},
            )
        ).mappings().first()
        if u_meta:
            invite_info = await issue_user_password_token(
                db,
                tenant,
                user_id=existing["user_id"],
                full_name_ar=u_meta["full_name_ar"],
                full_name_en=u_meta["full_name_en"],
                email=u_meta["email"],
                phone=u_meta["phone"],
                preferred_locale=u_meta["preferred_locale"],
                purpose="ADMIN_RESET",
                ttl_minutes=60,
                created_by_user_id=current_user.user_id,
                channel="LINK",
                dispatch_email=True,
            )

    row = (
        await db.execute(
            text(
                """
                SELECT sp.id::text AS id, sp.user_id::text AS user_id, sp.employee_code, sp.designation_en, sp.designation_ar,
                       sp.contract_type, sp.civil_service_grade, sp.basic_salary::float AS basic_salary,
                       sp.bank_iban, sp.max_weekly_periods, sp.is_active,
                       sp.biometric_enroll_id, sp.rfid_card_uid,
                       sp.shift_start_time::text AS shift_start_time,
                       sp.shift_end_time::text AS shift_end_time,
                       sp.grace_minutes, sp.working_days_per_month,
                       sp.hourly_overtime_rate::float AS hourly_overtime_rate,
                       sp.credit_hour_teaching_rate::float AS credit_hour_teaching_rate,
                       sp.academic_rank,
                       u.full_name_en, u.full_name_ar, u.email, u.phone, u.avatar_url,
                       COALESCE(u.must_change_password, FALSE) AS must_change_password,
                       COALESCE(
                           (
                               SELECT ARRAY_REMOVE(ARRAY_AGG(DISTINCT r.code), NULL)
                               FROM user_role_assignments ura
                               JOIN roles r ON r.id = ura.role_id
                               WHERE ura.user_id = u.id
                           ),
                           ARRAY[]::varchar[]
                       ) AS role_codes
                FROM staff_profiles sp
                LEFT JOIN users u ON u.id = sp.user_id
                WHERE sp.id = CAST(:sid AS uuid)
                """
            ),
            {"sid": str(staff_id)},
        )
    ).mappings().one()
    await db.commit()
    out = dict(row)
    out["role_codes"] = sorted(list(out.get("role_codes") or []))
    if invite_info:
        out["invite"] = {
            "reset_url": invite_info["reset_url"],
            "whatsapp_url": invite_info["whatsapp_url"],
            "expires_at": invite_info["expires_at"],
            "expires_in_minutes": invite_info["expires_in_minutes"],
            "smtp_configured": invite_info["smtp_configured"],
            "email_dispatched": invite_info["email_dispatched"],
        }
        out["invite_url"] = invite_info["reset_url"]
        out["whatsapp_url"] = invite_info["whatsapp_url"]
    return out


@hr_router.delete("/staff/{staff_id}")
async def deactivate_staff_profile(
    staff_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("hr.staff.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT campus_id, user_id::text AS user_id FROM staff_profiles WHERE id = CAST(:sid AS uuid)"),
            {"sid": str(staff_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Staff profile not found.")
    assert_campus_access(current_user, existing["campus_id"])
    await db.execute(
        text("UPDATE staff_profiles SET is_active = FALSE WHERE id = CAST(:sid AS uuid)"),
        {"sid": str(staff_id)},
    )
    if existing.get("user_id"):
        from app.modules.facilities_security.facilities_security_router import (
            revoke_active_passes_for_subject,
        )
        await revoke_active_passes_for_subject(
            db, user_id=existing["user_id"], reason="STAFF_DEACTIVATED"
        )
    await db.commit()
    return {"status": "deactivated", "staff_id": str(staff_id)}


@hr_router.delete("/staff/{staff_id}/documents/{document_id}")
async def delete_staff_document(
    staff_id: UUID,
    document_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("hr.staff.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM staff_documents WHERE id = CAST(:did AS uuid) AND staff_id = CAST(:sid AS uuid) RETURNING id::text"),
        {"did": str(document_id), "sid": str(staff_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Staff document not found.")
    await db.commit()
    return {"status": "deleted", "document_id": str(document_id)}


@hr_router.delete("/leaves/{leave_id}")
async def delete_staff_leave(
    leave_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("hr.staff.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM staff_leaves WHERE id = CAST(:lid AS uuid) RETURNING id::text"),
        {"lid": str(leave_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Leave request not found.")
    await db.commit()
    return {"status": "deleted", "leave_id": str(leave_id)}


@hr_router.delete("/payroll/runs/{run_id}")
async def delete_draft_payroll_run(
    run_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("hr.payroll.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    row = (
        await db.execute(
            text("SELECT status FROM payroll_runs WHERE id = CAST(:rid AS uuid)"),
            {"rid": str(run_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Payroll run not found.")
    if row["status"] != "DRAFT":
        raise HTTPException(status_code=409, detail="Only DRAFT payroll runs may be deleted.")
    await db.execute(text("DELETE FROM payroll_items WHERE payroll_run_id = CAST(:rid AS uuid)"), {"rid": str(run_id)})
    await db.execute(text("DELETE FROM payroll_runs WHERE id = CAST(:rid AS uuid)"), {"rid": str(run_id)})
    await db.commit()
    return {"status": "deleted", "run_id": str(run_id)}

