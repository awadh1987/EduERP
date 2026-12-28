"""Phase P11 — Master Academic Timetabling, 4-Way Conflict Engine, Automated Spaced Exam-Hall Seating & P10 Gatekeeper Sync.

Router prefix: `/api/v1/timetabling-exams`

Provides:
  1. Overview KPIs, sector-adaptive labels (`institution_type`) & form lookups.
  2. Saturday–Thursday Bell Periods CRUD (`timetable_bell_periods`).
  3. Master Academic Timetable CRUD + Hard 4-Way Conflict Engine (`timetable_schedule_slots`):
       - Room operational status, `seating_capacity`, and room time overlap (`ROOM_UNAVAILABLE`, `CAPACITY_EXCEEDED`, `ROOM_CONFLICT`)
       - Educator / lecturer double-booking across all rooms (`INSTRUCTOR_CONFLICT`)
       - Student cohort / section overlap (`SECTION_CONFLICT`)
       - Building gender / restricted access policy guard (`GENDER_POLICY_CONFLICT`)
  4. Smart Free-Room Finder (`GET /free-rooms`) checking both lecture slots and exam allocations.
  5. Exam Timetable Sessions, Automated Spaced Seating Engine (`POST /exam-sessions/{id}/auto-seat`),
     Proctor Roster Anti-Overlap Engine, and automatic Phase-P10 `security_access_passes` sync
     (`assigned_room_id`, `seat_number`, valid exam window).
  6. Branded WeasyPrint RTL/LTR PDFs (`schedule.pdf`, `door-roster.pdf`, `exam-permit.pdf`).
"""
from __future__ import annotations

import html
import os
import secrets
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import normalize_institution_type
from app.core.security import AuthenticatedUser, get_current_user, has_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.academics.attendance_matrix_router import build_deprivation_report
from app.modules.documents.pdf_engine import (
    format_room_display,
    generate_qr_data_uri,
    humanize_enum_value,
    render_branded_pdf,
)
from app.modules.facilities_security.facilities_security_router import sign_campus_qr_token

timetabling_exams_router = APIRouter(
    prefix="/api/v1/timetabling-exams",
    tags=["Master Timetabling & Exam Hall Seating (P11)"],
)

_ADMIN_ROLES: frozenset[str] = frozenset(
    {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL", "ADMIN", "OWNER", "PLATFORM_SUPER_ADMIN"}
)

_TENANT_LOCAL_TZ = timezone(timedelta(hours=int(os.getenv("TENANT_LOCAL_UTC_OFFSET_HOURS", "3"))))

DAY_LABELS: dict[int, tuple[str, str]] = {
    0: ("السبت", "Saturday"),
    1: ("الأحد", "Sunday"),
    2: ("الاثنين", "Monday"),
    3: ("الثلاثاء", "Tuesday"),
    4: ("الأربعاء", "Wednesday"),
    5: ("الخميس", "Thursday"),
    6: ("الجمعة", "Friday"),
}


# ------------------------------------------------------------------
# RBAC Guards
# ------------------------------------------------------------------
def _has_any_access(user: AuthenticatedUser, required_perms: tuple[str, ...]) -> bool:
    roles = {r.upper() for r in (user.roles or [])}
    if roles & _ADMIN_ROLES:
        return True
    perms = user.permissions or []
    return any(has_permission(perms, p) for p in required_perms)


def _require_timetable_view(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(
        user,
        (
            "timetable.view",
            "timetable.manage",
            "exams.seating.manage",
            "academics.timetable.read",
            "facilities.manage",
        ),
    ):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'timetable.view' is required.",
    )


def _require_timetable_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("timetable.manage", "facilities.manage")):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'timetable.manage' is required.",
    )


def _require_exam_seating_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("exams.seating.manage", "timetable.manage", "facilities.manage")):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'exams.seating.manage' is required.",
    )


# ------------------------------------------------------------------
# Helpers: Time, Day-of-Week & Sector Terminology
# ------------------------------------------------------------------
def _parse_hhmm(raw: str) -> time:
    s = (raw or "").strip()
    parts = s.split(":")
    if len(parts) not in (2, 3):
        raise ValueError(f"Invalid time format '{raw}'. Expected HH:MM or HH:MM:SS.")
    hh = int(parts[0])
    mm = int(parts[1])
    ss = int(parts[2]) if len(parts) == 3 else 0
    return time(hour=hh, minute=mm, second=ss)


def _fmt_time(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, time):
        return val.strftime("%H:%M")
    s = str(val)
    return s[:5] if len(s) >= 5 else s


def _iso(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def _date_to_yemen_dow(d: date) -> int:
    """Maps Python date.weekday() (Mon=0..Sun=6) to Yemen academic week (Sat=0, Sun=1..Fri=6)."""
    return (d.weekday() + 2) % 7


def _sector_timetable_labels(institution_type: str | None) -> dict[str, Any]:
    inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    if inst == "COLLEGE_UNIVERSITY":
        return {
            "institution_type": inst,
            "hub_title_ar": "الجدول الدراسي للمحاضرات والمعامل ولجان الاختبارات",
            "hub_title_en": "Lecture & Lab Master Schedule, Exam Halls & Proctors",
            "schedule_tab_ar": "الجدول الدراسي للمحاضرات والمعامل",
            "schedule_tab_en": "Lecture & Lab Master Grid",
            "section_label_ar": "الشعبة الدراسية",
            "section_label_en": "Course Section",
            "instructor_label_ar": "عضو هيئة التدريس / المحاضر",
            "instructor_label_en": "Lecturer / Professor",
            "exam_tab_ar": "توزيع لجان وقاعات الاختبارات وأرقام الجلوس وكشوف المراقبين",
            "exam_tab_en": "Final/Midterm Exam Hall Seating & Invigilator Rosters",
            "default_slot_type": "LECTURE",
            "show_exam_seating": True,
        }
    if inst == "KINDERGARTEN_NURSERY":
        return {
            "institution_type": inst,
            "hub_title_ar": "جدول الأنشطة اليومية وتناوب القاعات وتوزيع المربيات",
            "hub_title_en": "Daily Activity & Room Rotation Schedule & Caregiver Roster",
            "schedule_tab_ar": "جدول الأنشطة اليومية وتناوب القاعات",
            "schedule_tab_en": "Daily Activity & Room Rotation",
            "section_label_ar": "مجموعة الأطفال",
            "section_label_en": "Age Group",
            "instructor_label_ar": "المربية / المعلمة المشرفة",
            "instructor_label_en": "Caregiver / Educator",
            "exam_tab_ar": "توزيع القاعات",
            "exam_tab_en": "Room Allocation",
            "default_slot_type": "ACTIVITY",
            "show_exam_seating": False,
        }
    if inst == "TRAINING_INSTITUTE":
        return {
            "institution_type": inst,
            "hub_title_ar": "جدول الدورات وحجز المعامل التدريبية واختبارات الشهادات",
            "hub_title_en": "Cohort & Lab Session Schedule & Certification Seating",
            "schedule_tab_ar": "جدول الدورات وحجز المعامل التدريبية",
            "schedule_tab_en": "Cohort & Lab Schedule",
            "section_label_ar": "الدفعة / المجموعة التدريبية",
            "section_label_en": "Training Cohort",
            "instructor_label_ar": "المدرب",
            "instructor_label_en": "Trainer",
            "exam_tab_ar": "تسكين قاعات اختبارات الشهادات والمراقبين",
            "exam_tab_en": "Certification Assessment Seating & Proctors",
            "default_slot_type": "TRAINING_COHORT",
            "show_exam_seating": True,
        }
    return {
        "institution_type": inst,
        "hub_title_ar": "الحصص الأسبوعية وجرس المدرسة ولجان الاختبارات وأرقام الجلوس",
        "hub_title_en": "Weekly Class Periods, Bell Schedule & Exam Committees",
        "schedule_tab_ar": "الحصص الأسبوعية وجدول الصفوف والشعب",
        "schedule_tab_en": "Grade & Section Timetables",
        "section_label_ar": "الصف / الشعبة",
        "section_label_en": "Grade / Section",
        "instructor_label_ar": "المعلم",
        "instructor_label_en": "Teacher",
        "exam_tab_ar": "لجان الاختبارات وأرقام الجلوس وكشوف الملاحظين",
        "exam_tab_en": "Exam Committees, Seat Numbers & Proctors",
        "default_slot_type": "CLASS_PERIOD",
        "show_exam_seating": True,
    }


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class BellPeriodCreateRequest(BaseModel):
    org_unit_id: UUID | None = None
    period_code: str = Field(min_length=1, max_length=32)
    name_ar: str = Field(min_length=1, max_length=160)
    name_en: str = Field(min_length=1, max_length=160)
    day_of_week: int = Field(default=0, ge=0, le=6)
    apply_days: list[int] | None = None
    start_time: str = Field(pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    is_break: bool = False
    sort_order: int = Field(default=10, ge=0, le=1000)
    is_active: bool = True

    @field_validator("apply_days")
    @classmethod
    def _validate_days(cls, v: list[int] | None) -> list[int] | None:
        if v is None:
            return None
        for d in v:
            if d < 0 or d > 6:
                raise ValueError("Each day_of_week must be between 0 (Sat) and 6 (Fri).")
        return sorted(set(v))


class BellPeriodPatchRequest(BaseModel):
    org_unit_id: UUID | None = None
    period_code: str | None = Field(default=None, min_length=1, max_length=32)
    name_ar: str | None = Field(default=None, min_length=1, max_length=160)
    name_en: str | None = Field(default=None, min_length=1, max_length=160)
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    end_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    is_break: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=1000)
    is_active: bool | None = None


class ScheduleSlotCheckRequest(BaseModel):
    term_label: str = Field(default="2026-2027-T1", min_length=1, max_length=64)
    room_id: UUID
    instructor_user_id: UUID | None = None
    section_code: str = Field(min_length=1, max_length=48)
    section_gender_policy: Literal["COED", "MALE_ONLY", "FEMALE_ONLY"] | None = None
    day_of_week: int = Field(ge=0, le=6)
    start_time: str = Field(pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    enrolled_count: int = Field(default=0, ge=0, le=10000)
    exclude_slot_id: UUID | None = None


class ScheduleSlotCreateRequest(BaseModel):
    term_label: str = Field(default="2026-2027-T1", min_length=1, max_length=64)
    org_unit_id: UUID | None = None
    room_id: UUID
    instructor_user_id: UUID | None = None
    course_code: str = Field(min_length=1, max_length=48)
    course_name_ar: str = Field(min_length=1, max_length=200)
    course_name_en: str = Field(min_length=1, max_length=200)
    section_code: str = Field(min_length=1, max_length=48)
    section_gender_policy: Literal["COED", "MALE_ONLY", "FEMALE_ONLY"] | None = None
    slot_type: Literal[
        "LECTURE", "CLASS_PERIOD", "LAB_SESSION", "ACTIVITY", "TRAINING_COHORT"
    ] = "LECTURE"
    day_of_week: int = Field(ge=0, le=6)
    start_time: str = Field(pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    enrolled_count: int = Field(default=0, ge=0, le=10000)
    status: Literal["ACTIVE", "CANCELLED"] = "ACTIVE"
    notes: str | None = Field(default=None, max_length=1000)


class ScheduleSlotPatchRequest(BaseModel):
    term_label: str | None = Field(default=None, min_length=1, max_length=64)
    org_unit_id: UUID | None = None
    room_id: UUID | None = None
    instructor_user_id: UUID | None = None
    course_code: str | None = Field(default=None, min_length=1, max_length=48)
    course_name_ar: str | None = Field(default=None, min_length=1, max_length=200)
    course_name_en: str | None = Field(default=None, min_length=1, max_length=200)
    section_code: str | None = Field(default=None, min_length=1, max_length=48)
    section_gender_policy: Literal["COED", "MALE_ONLY", "FEMALE_ONLY"] | None = None
    slot_type: Literal[
        "LECTURE", "CLASS_PERIOD", "LAB_SESSION", "ACTIVITY", "TRAINING_COHORT"
    ] | None = None
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    end_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    enrolled_count: int | None = Field(default=None, ge=0, le=10000)
    status: Literal["ACTIVE", "CANCELLED"] | None = None
    notes: str | None = Field(default=None, max_length=1000)


class ExamSessionCreateRequest(BaseModel):
    term_label: str = Field(default="2026-2027-T1", min_length=1, max_length=64)
    org_unit_id: UUID | None = None
    exam_title_ar: str = Field(min_length=2, max_length=240)
    exam_title_en: str = Field(min_length=2, max_length=240)
    course_code: str = Field(min_length=1, max_length=48)
    section_code: str | None = Field(default=None, max_length=48)
    exam_date: date
    start_time: str = Field(pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    exclude_financially_held: bool = False
    exclude_deprived_dn: bool = True


class ExamSessionPatchRequest(BaseModel):
    term_label: str | None = Field(default=None, min_length=1, max_length=64)
    org_unit_id: UUID | None = None
    exam_title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    exam_title_en: str | None = Field(default=None, min_length=2, max_length=240)
    course_code: str | None = Field(default=None, min_length=1, max_length=48)
    section_code: str | None = Field(default=None, max_length=48)
    exam_date: date | None = None
    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    end_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}(:\d{2})?$")
    status: Literal["DRAFT", "SEATED", "PUBLISHED", "COMPLETED"] | None = None
    exclude_financially_held: bool | None = None
    exclude_deprived_dn: bool | None = None


class ExamAutoSeatRequest(BaseModel):
    room_ids: list[UUID] | None = None
    student_ids: list[UUID] | None = None
    seat_prefix_mode: Literal["ROOM_CODE", "ALPHA"] = "ROOM_CODE"
    publish_and_sync_passes: bool = True


class ExamProctorCreateRequest(BaseModel):
    room_id: UUID
    proctor_user_id: UUID
    role: Literal["CHIEF_INVIGILATOR", "INVIGILATOR"] = "INVIGILATOR"


# ------------------------------------------------------------------
# Core 4-Way Conflict Prevention Engine
# ------------------------------------------------------------------
async def _detect_slot_conflicts(
    db: AsyncSession,
    *,
    term_label: str,
    room_id: UUID,
    instructor_user_id: UUID | None,
    section_code: str,
    section_gender_policy: str | None,
    day_of_week: int,
    start_t: time,
    end_t: time,
    enrolled_count: int,
    exclude_slot_id: UUID | None = None,
) -> list[dict[str, Any]]:
    if end_t <= start_t:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_time must be strictly greater than start_time.",
        )

    conflicts: list[dict[str, Any]] = []

    # 1. Room existence, operational status, access level, gender policy & capacity
    room = (
        await db.execute(
            text(
                """
                SELECT r.id::text, r.room_code, r.name_ar, r.name_en, r.room_type,
                       r.seating_capacity, r.exam_capacity, r.access_level,
                       r.maintenance_status, r.is_active,
                       b.id::text AS building_id, b.code AS building_code,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       b.gender_policy AS building_gender_policy,
                       b.is_active AS building_is_active
                FROM facility_rooms r
                JOIN facility_buildings b ON b.id = r.building_id
                WHERE r.id = CAST(:rid AS uuid)
                LIMIT 1
                """
            ),
            {"rid": str(room_id)},
        )
    ).mappings().first()

    if not room:
        conflicts.append(
            {
                "conflict_type": "ROOM_UNAVAILABLE",
                "message_ar": "القاعة المحددة غير موجودة في سجل المرافق.",
                "message_en": "Selected room does not exist in facilities registry.",
                "room_id": str(room_id),
            }
        )
        return conflicts

    if not room["is_active"] or not room["building_is_active"] or room["maintenance_status"] != "OPERATIONAL":
        conflicts.append(
            {
                "conflict_type": "ROOM_UNAVAILABLE",
                "message_ar": (
                    f"القاعة {room['room_code']} ({room['name_ar']}) غير متاحة حالياً "
                    f"(الحالة: {room['maintenance_status']})."
                ),
                "message_en": (
                    f"Room {room['room_code']} ({room['name_en']}) is not operational "
                    f"(status: {room['maintenance_status']})."
                ),
                "room_code": room["room_code"],
                "maintenance_status": room["maintenance_status"],
            }
        )
    elif room["access_level"] == "STAFF_RESTRICTED" or room["room_type"] in ("CONTROL_ROOM", "ADMIN_OFFICE"):
        conflicts.append(
            {
                "conflict_type": "ROOM_UNAVAILABLE",
                "message_ar": f"القاعة {room['room_code']} محجوزة للإدارة/الكنترول ولا يمكن جدولة حصص فيها.",
                "message_en": f"Room {room['room_code']} is staff-restricted and cannot be booked for classes.",
                "room_code": room["room_code"],
                "access_level": room["access_level"],
            }
        )

    # 1b. Capacity guard
    seating_cap = int(room["seating_capacity"] or 0)
    if enrolled_count > seating_cap:
        conflicts.append(
            {
                "conflict_type": "CAPACITY_EXCEEDED",
                "message_ar": (
                    f"عدد الطلاب المسجلين ({enrolled_count}) يتجاوز السعة الاستيعابية للقاعة "
                    f"{room['room_code']} ({seating_cap} مقعد)."
                ),
                "message_en": (
                    f"Enrolled count ({enrolled_count}) exceeds seating capacity of room "
                    f"{room['room_code']} ({seating_cap} seats)."
                ),
                "enrolled_count": enrolled_count,
                "seating_capacity": seating_cap,
                "room_code": room["room_code"],
            }
        )

    # 4. Gender / Access Policy Guard
    bld_gp = (room["building_gender_policy"] or "COED").upper()
    if section_gender_policy is not None:
        sec_gp = section_gender_policy.upper()
        if bld_gp != "COED" and sec_gp != bld_gp:
            conflicts.append(
                {
                    "conflict_type": "GENDER_POLICY_CONFLICT",
                    "message_ar": (
                        f"تعارض سياسة المبنى: المبنى {room['building_name_ar']} مخصص لـ ({bld_gp}) "
                        f"بينما الشعبة محددة كـ ({sec_gp})."
                    ),
                    "message_en": (
                        f"Building gender policy conflict: {room['building_name_en']} is {bld_gp}, "
                        f"incompatible with section policy {sec_gp}."
                    ),
                    "building_gender_policy": bld_gp,
                    "section_gender_policy": sec_gp,
                }
            )

    excl_sql = "AND s.id <> CAST(:excl_id AS uuid)" if exclude_slot_id else ""
    base_params: dict[str, Any] = {
        "term": term_label.strip(),
        "dow": day_of_week,
        "st": start_t,
        "et": end_t,
    }
    if exclude_slot_id:
        base_params["excl_id"] = str(exclude_slot_id)

    # 1c. Room Double-Booking
    room_hits = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text, s.course_code, s.course_name_ar, s.course_name_en,
                       s.section_code, s.start_time, s.end_time
                FROM timetable_schedule_slots s
                WHERE s.status = 'ACTIVE'
                  AND s.term_label = :term
                  AND s.room_id = CAST(:rid AS uuid)
                  AND s.day_of_week = :dow
                  AND s.start_time < :et
                  AND s.end_time > :st
                  {excl_sql}
                ORDER BY s.start_time ASC
                LIMIT 5
                """
            ),
            {**base_params, "rid": str(room_id)},
        )
    ).mappings().all()
    for hit in room_hits:
        conflicts.append(
            {
                "conflict_type": "ROOM_CONFLICT",
                "message_ar": (
                    f"تعارض حجز القاعة {room['room_code']}: مشغولة بمقرر {hit['course_code']} "
                    f"({hit['course_name_ar']}) للشعبة {hit['section_code']} "
                    f"من {_fmt_time(hit['start_time'])} إلى {_fmt_time(hit['end_time'])}."
                ),
                "message_en": (
                    f"Room {room['room_code']} double-booked: occupied by {hit['course_code']} "
                    f"({hit['course_name_en']}) section {hit['section_code']} "
                    f"from {_fmt_time(hit['start_time'])} to {_fmt_time(hit['end_time'])}."
                ),
                "conflicting_slot_id": hit["id"],
                "conflicting_course_code": hit["course_code"],
                "conflicting_section_code": hit["section_code"],
                "conflicting_window": f"{_fmt_time(hit['start_time'])}-{_fmt_time(hit['end_time'])}",
            }
        )

    # 2. Instructor / Educator Double-Booking (across ANY room/campus)
    if instructor_user_id is not None:
        inst_hits = (
            await db.execute(
                text(
                    f"""
                    SELECT s.id::text, s.course_code, s.course_name_ar, s.course_name_en,
                           s.section_code, s.start_time, s.end_time,
                           r.room_code, u.full_name_ar AS inst_ar, u.full_name_en AS inst_en
                    FROM timetable_schedule_slots s
                    JOIN facility_rooms r ON r.id = s.room_id
                    LEFT JOIN users u ON u.id = s.instructor_user_id
                    WHERE s.status = 'ACTIVE'
                      AND s.term_label = :term
                      AND s.instructor_user_id = CAST(:uid AS uuid)
                      AND s.day_of_week = :dow
                      AND s.start_time < :et
                      AND s.end_time > :st
                      {excl_sql}
                    ORDER BY s.start_time ASC
                    LIMIT 5
                    """
                ),
                {**base_params, "uid": str(instructor_user_id)},
            )
        ).mappings().all()
        for hit in inst_hits:
            conflicts.append(
                {
                    "conflict_type": "INSTRUCTOR_CONFLICT",
                    "message_ar": (
                        f"تعارض جدول المحاضر/المعلم ({hit['inst_ar'] or ''}): لديه حصة متداخلة "
                        f"في {hit['course_code']} بالقاعة {hit['room_code']} "
                        f"من {_fmt_time(hit['start_time'])} إلى {_fmt_time(hit['end_time'])}."
                    ),
                    "message_en": (
                        f"Instructor double-booking ({hit['inst_en'] or ''}): already teaching "
                        f"{hit['course_code']} in room {hit['room_code']} "
                        f"from {_fmt_time(hit['start_time'])} to {_fmt_time(hit['end_time'])}."
                    ),
                    "conflicting_slot_id": hit["id"],
                    "conflicting_room_code": hit["room_code"],
                    "conflicting_course_code": hit["course_code"],
                    "conflicting_window": f"{_fmt_time(hit['start_time'])}-{_fmt_time(hit['end_time'])}",
                }
            )

    # 3. Student Cohort / Section Overlap
    clean_sec = (section_code or "").strip().upper()
    if clean_sec:
        sec_hits = (
            await db.execute(
                text(
                    f"""
                    SELECT s.id::text, s.course_code, s.course_name_ar, s.course_name_en,
                           s.section_code, s.start_time, s.end_time, r.room_code
                    FROM timetable_schedule_slots s
                    JOIN facility_rooms r ON r.id = s.room_id
                    WHERE s.status = 'ACTIVE'
                      AND s.term_label = :term
                      AND UPPER(s.section_code) = :sec
                      AND s.day_of_week = :dow
                      AND s.start_time < :et
                      AND s.end_time > :st
                      {excl_sql}
                    ORDER BY s.start_time ASC
                    LIMIT 5
                    """
                ),
                {**base_params, "sec": clean_sec},
            )
        ).mappings().all()
        for hit in sec_hits:
            conflicts.append(
                {
                    "conflict_type": "SECTION_CONFLICT",
                    "message_ar": (
                        f"تعارض جدول الشعبة/الصف ({hit['section_code']}): لدى الطلاب حصة متداخلة "
                        f"({hit['course_code']} — {hit['course_name_ar']}) بالقاعة {hit['room_code']} "
                        f"من {_fmt_time(hit['start_time'])} إلى {_fmt_time(hit['end_time'])}."
                    ),
                    "message_en": (
                        f"Section/Cohort overlap ({hit['section_code']}): students already scheduled for "
                        f"{hit['course_code']} ({hit['course_name_en']}) in room {hit['room_code']} "
                        f"from {_fmt_time(hit['start_time'])} to {_fmt_time(hit['end_time'])}."
                    ),
                    "conflicting_slot_id": hit["id"],
                    "conflicting_room_code": hit["room_code"],
                    "conflicting_course_code": hit["course_code"],
                    "conflicting_window": f"{_fmt_time(hit['start_time'])}-{_fmt_time(hit['end_time'])}",
                }
            )

    return conflicts


def _raise_conflict_409(conflicts: list[dict[str, Any]]) -> None:
    primary = conflicts[0]
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "conflict_type": primary["conflict_type"],
            "message_ar": primary["message_ar"],
            "message_en": primary["message_en"],
            "conflicts": conflicts,
        },
    )


# ------------------------------------------------------------------
# 1. Overview & Lookups
# ------------------------------------------------------------------
@timetabling_exams_router.get("/overview")
async def get_timetabling_overview(
    term_label: str | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_view),
) -> dict[str, Any]:
    term_cond = "AND term_label = :term" if term_label else ""
    params: dict[str, Any] = {"term": term_label.strip()} if term_label else {}

    bell_count = int(
        (await db.execute(text("SELECT COUNT(*) FROM timetable_bell_periods WHERE is_active = TRUE"))).scalar_one()
    )
    slots_stats = (
        await db.execute(
            text(
                f"""
                SELECT COUNT(*) FILTER (WHERE status = 'ACTIVE')::int AS active_slots,
                       COUNT(DISTINCT room_id) FILTER (WHERE status = 'ACTIVE')::int AS used_rooms,
                       COUNT(DISTINCT section_code) FILTER (WHERE status = 'ACTIVE')::int AS active_sections
                FROM timetable_schedule_slots
                WHERE 1=1 {term_cond}
                """
            ),
            params,
        )
    ).mappings().one()

    room_stats = (
        await db.execute(
            text(
                """
                SELECT COUNT(*) FILTER (WHERE is_active = TRUE AND maintenance_status = 'OPERATIONAL')::int AS operational_rooms,
                       COALESCE(SUM(seating_capacity) FILTER (WHERE is_active = TRUE AND maintenance_status = 'OPERATIONAL'), 0)::int AS total_seating_capacity,
                       COALESCE(SUM(exam_capacity) FILTER (WHERE is_active = TRUE AND maintenance_status = 'OPERATIONAL'), 0)::int AS total_exam_capacity
                FROM facility_rooms
                """
            )
        )
    ).mappings().one()

    exam_stats = (
        await db.execute(
            text(
                f"""
                SELECT COUNT(*)::int AS total_sessions,
                       COUNT(*) FILTER (WHERE status = 'PUBLISHED')::int AS published_sessions
                FROM exam_timetable_sessions
                WHERE 1=1 {term_cond}
                """
            ),
            params,
        )
    ).mappings().one()

    seated_total = int((await db.execute(text("SELECT COUNT(*) FROM exam_seat_assignments"))).scalar_one())
    proctors_total = int((await db.execute(text("SELECT COUNT(*) FROM exam_proctor_assignments"))).scalar_one())

    return {
        "tenant_slug": tenant.slug,
        "sector": _sector_timetable_labels(tenant.institution_type),
        "kpis": {
            "bell_periods_count": bell_count,
            "active_slots_count": int(slots_stats["active_slots"] or 0),
            "used_rooms_count": int(slots_stats["used_rooms"] or 0),
            "active_sections_count": int(slots_stats["active_sections"] or 0),
            "operational_rooms_count": int(room_stats["operational_rooms"] or 0),
            "total_seating_capacity": int(room_stats["total_seating_capacity"] or 0),
            "total_exam_capacity": int(room_stats["total_exam_capacity"] or 0),
            "exam_sessions_count": int(exam_stats["total_sessions"] or 0),
            "published_exam_sessions_count": int(exam_stats["published_sessions"] or 0),
            "seated_students_count": seated_total,
            "proctor_assignments_count": proctors_total,
        },
    }


@timetabling_exams_router.get("/lookups")
async def get_timetabling_lookups(
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_view),
) -> dict[str, Any]:
    buildings = (
        await db.execute(
            text(
                """
                SELECT id::text, code, name_ar, name_en, gender_policy, is_active
                FROM facility_buildings
                WHERE is_active = TRUE
                ORDER BY code ASC
                """
            )
        )
    ).mappings().all()

    rooms = (
        await db.execute(
            text(
                """
                SELECT r.id::text, r.building_id::text, r.org_unit_id::text,
                       r.room_code, r.name_ar, r.name_en, r.room_type,
                       r.floor_number, r.seating_capacity, r.exam_capacity,
                       r.access_level, r.maintenance_status, r.is_active,
                       b.code AS building_code, b.name_ar AS building_name_ar,
                       b.name_en AS building_name_en, b.gender_policy
                FROM facility_rooms r
                JOIN facility_buildings b ON b.id = r.building_id
                WHERE r.is_active = TRUE
                ORDER BY b.code ASC, r.room_code ASC
                """
            )
        )
    ).mappings().all()

    instructors = (
        await db.execute(
            text(
                """
                SELECT id::text, username, full_name_ar, full_name_en, email
                FROM users
                WHERE is_active = TRUE
                ORDER BY full_name_ar ASC
                LIMIT 300
                """
            )
        )
    ).mappings().all()

    org_units = (
        await db.execute(
            text(
                """
                SELECT id::text, code, name_ar, name_en, unit_type
                FROM org_units
                WHERE is_active = TRUE
                ORDER BY sort_order ASC, code ASC
                """
            )
        )
    ).mappings().all()

    students = (
        await db.execute(
            text(
                """
                SELECT id::text, admission_no, full_name_ar, full_name_en, gender, status
                FROM students
                WHERE status = 'ACTIVE'
                ORDER BY admission_no ASC, full_name_ar ASC
                LIMIT 500
                """
            )
        )
    ).mappings().all()

    terms = (
        await db.execute(
            text(
                """
                SELECT DISTINCT term_label FROM (
                    SELECT term_label FROM timetable_schedule_slots
                    UNION
                    SELECT term_label FROM exam_timetable_sessions
                ) t
                ORDER BY term_label DESC
                """
            )
        )
    ).scalars().all()

    sections = (
        await db.execute(
            text(
                """
                SELECT DISTINCT section_code FROM (
                    SELECT section_code FROM timetable_schedule_slots WHERE status = 'ACTIVE'
                    UNION
                    SELECT section_code FROM sections WHERE section_code IS NOT NULL
                ) s
                ORDER BY section_code ASC
                LIMIT 200
                """
            )
        )
    ).scalars().all()

    return {
        "buildings": [dict(r) for r in buildings],
        "rooms": [dict(r) for r in rooms],
        "instructors": [dict(r) for r in instructors],
        "org_units": [dict(r) for r in org_units],
        "students": [dict(r) for r in students],
        "terms": list(terms) or ["2026-2027-T1"],
        "sections": list(sections),
    }


# ------------------------------------------------------------------
# 2. Bell Periods CRUD (`timetable_bell_periods`)
# ------------------------------------------------------------------
@timetabling_exams_router.get("/bell-periods")
async def list_bell_periods(
    day_of_week: int | None = Query(default=None, ge=0, le=6),
    org_unit_id: UUID | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_view),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if not include_inactive:
        conds.append("bp.is_active = TRUE")
    if day_of_week is not None:
        conds.append("bp.day_of_week = :dow")
        params["dow"] = day_of_week
    if org_unit_id is not None:
        conds.append("bp.org_unit_id = CAST(:oid AS uuid)")
        params["oid"] = str(org_unit_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT bp.id::text, bp.org_unit_id::text, bp.period_code,
                       bp.name_ar, bp.name_en, bp.day_of_week,
                       bp.start_time, bp.end_time, bp.is_break,
                       bp.sort_order, bp.is_active, bp.created_at, bp.updated_at
                FROM timetable_bell_periods bp
                WHERE {' AND '.join(conds)}
                ORDER BY bp.day_of_week ASC, bp.sort_order ASC, bp.start_time ASC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            **dict(r),
            "start_time": _fmt_time(r["start_time"]),
            "end_time": _fmt_time(r["end_time"]),
            "day_name_ar": DAY_LABELS.get(int(r["day_of_week"]), ("", ""))[0],
            "day_name_en": DAY_LABELS.get(int(r["day_of_week"]), ("", ""))[1],
            "created_at": _iso(r["created_at"]),
            "updated_at": _iso(r["updated_at"]),
        }
        for r in rows
    ]


@timetabling_exams_router.post("/bell-periods", status_code=status.HTTP_201_CREATED)
async def create_bell_period(
    payload: BellPeriodCreateRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_manage),
) -> dict[str, Any]:
    st = _parse_hhmm(payload.start_time)
    et = _parse_hhmm(payload.end_time)
    if et <= st:
        raise HTTPException(status_code=422, detail="end_time must be after start_time.")

    days = payload.apply_days if payload.apply_days else [payload.day_of_week]
    created: list[dict[str, Any]] = []
    for dow in days:
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO timetable_bell_periods (
                        org_unit_id, period_code, name_ar, name_en,
                        day_of_week, start_time, end_time, is_break, sort_order, is_active
                    )
                    VALUES (
                        CAST(:oid AS uuid), :code, :ar, :en,
                        :dow, :st, :et, :brk, :ord, :active
                    )
                    RETURNING id::text, org_unit_id::text, period_code, name_ar, name_en,
                              day_of_week, start_time, end_time, is_break, sort_order,
                              is_active, created_at, updated_at
                    """
                ),
                {
                    "oid": str(payload.org_unit_id) if payload.org_unit_id else None,
                    "code": payload.period_code.strip().upper(),
                    "ar": payload.name_ar.strip(),
                    "en": payload.name_en.strip(),
                    "dow": dow,
                    "st": st,
                    "et": et,
                    "brk": payload.is_break,
                    "ord": payload.sort_order,
                    "active": payload.is_active,
                },
            )
        ).mappings().one()
        created.append(
            {
                **dict(row),
                "start_time": _fmt_time(row["start_time"]),
                "end_time": _fmt_time(row["end_time"]),
                "day_name_ar": DAY_LABELS.get(int(row["day_of_week"]), ("", ""))[0],
                "day_name_en": DAY_LABELS.get(int(row["day_of_week"]), ("", ""))[1],
                "created_at": _iso(row["created_at"]),
                "updated_at": _iso(row["updated_at"]),
            }
        )
    await db.commit()
    return {**created[0], "created_count": len(created), "items": created}


@timetabling_exams_router.patch("/bell-periods/{period_id}")
async def patch_bell_period(
    period_id: UUID,
    payload: BellPeriodPatchRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_manage),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT * FROM timetable_bell_periods WHERE id = CAST(:pid AS uuid) LIMIT 1"),
            {"pid": str(period_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Bell period not found.")

    data = payload.model_dump(exclude_unset=True)
    new_st = _parse_hhmm(data["start_time"]) if "start_time" in data and data["start_time"] else existing["start_time"]
    new_et = _parse_hhmm(data["end_time"]) if "end_time" in data and data["end_time"] else existing["end_time"]
    if new_et <= new_st:
        raise HTTPException(status_code=422, detail="end_time must be after start_time.")

    updates = ["updated_at = NOW()"]
    params: dict[str, Any] = {"pid": str(period_id)}
    for col in ("period_code", "name_ar", "name_en", "day_of_week", "is_break", "sort_order", "is_active"):
        if col in data:
            val = data[col]
            if col == "period_code" and isinstance(val, str):
                val = val.strip().upper()
            elif isinstance(val, str):
                val = val.strip()
            updates.append(f"{col} = :{col}")
            params[col] = val
    if "org_unit_id" in data:
        updates.append("org_unit_id = CAST(:org_unit_id AS uuid)")
        params["org_unit_id"] = str(data["org_unit_id"]) if data["org_unit_id"] else None
    if "start_time" in data:
        updates.append("start_time = :start_time")
        params["start_time"] = new_st
    if "end_time" in data:
        updates.append("end_time = :end_time")
        params["end_time"] = new_et

    row = (
        await db.execute(
            text(
                f"""
                UPDATE timetable_bell_periods
                SET {', '.join(updates)}
                WHERE id = CAST(:pid AS uuid)
                RETURNING id::text, org_unit_id::text, period_code, name_ar, name_en,
                          day_of_week, start_time, end_time, is_break, sort_order,
                          is_active, created_at, updated_at
                """
            ),
            params,
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "start_time": _fmt_time(row["start_time"]),
        "end_time": _fmt_time(row["end_time"]),
        "day_name_ar": DAY_LABELS.get(int(row["day_of_week"]), ("", ""))[0],
        "day_name_en": DAY_LABELS.get(int(row["day_of_week"]), ("", ""))[1],
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
    }


@timetabling_exams_router.delete("/bell-periods/{period_id}")
async def delete_bell_period(
    period_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("DELETE FROM timetable_bell_periods WHERE id = CAST(:pid AS uuid) RETURNING id::text"),
            {"pid": str(period_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Bell period not found.")
    await db.commit()
    return {"deleted": True, "id": row["id"]}


# ------------------------------------------------------------------
# 3. Master Timetable Slots & Hard 4-Way Conflict Check
# ------------------------------------------------------------------
def _serialize_slot(r: dict[str, Any]) -> dict[str, Any]:
    dow = int(r["day_of_week"])
    return {
        **r,
        "start_time": _fmt_time(r["start_time"]),
        "end_time": _fmt_time(r["end_time"]),
        "day_name_ar": DAY_LABELS.get(dow, ("", ""))[0],
        "day_name_en": DAY_LABELS.get(dow, ("", ""))[1],
        "created_at": _iso(r.get("created_at")),
        "updated_at": _iso(r.get("updated_at")),
    }


@timetabling_exams_router.get("/slots")
async def list_schedule_slots(
    term_label: str | None = Query(default=None),
    building_id: UUID | None = Query(default=None),
    room_id: UUID | None = Query(default=None),
    instructor_user_id: UUID | None = Query(default=None),
    section_code: str | None = Query(default=None),
    day_of_week: int | None = Query(default=None, ge=0, le=6),
    org_unit_id: UUID | None = Query(default=None),
    include_cancelled: bool = Query(default=False),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_view),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if not include_cancelled:
        conds.append("s.status = 'ACTIVE'")
    if term_label:
        conds.append("s.term_label = :term")
        params["term"] = term_label.strip()
    if building_id:
        conds.append("r.building_id = CAST(:bid AS uuid)")
        params["bid"] = str(building_id)
    if room_id:
        conds.append("s.room_id = CAST(:rid AS uuid)")
        params["rid"] = str(room_id)
    if instructor_user_id:
        conds.append("s.instructor_user_id = CAST(:uid AS uuid)")
        params["uid"] = str(instructor_user_id)
    if section_code:
        conds.append("UPPER(s.section_code) = :sec")
        params["sec"] = section_code.strip().upper()
    if day_of_week is not None:
        conds.append("s.day_of_week = :dow")
        params["dow"] = day_of_week
    if org_unit_id:
        conds.append("s.org_unit_id = CAST(:oid AS uuid)")
        params["oid"] = str(org_unit_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT s.id::text, s.term_label, s.org_unit_id::text, s.room_id::text,
                       s.instructor_user_id::text, s.course_code, s.course_name_ar, s.course_name_en,
                       s.section_code, s.section_gender_policy, s.slot_type, s.day_of_week,
                       s.start_time, s.end_time, s.enrolled_count, s.status, s.notes,
                       s.created_at, s.updated_at,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       r.room_type, r.seating_capacity, r.maintenance_status,
                       b.id::text AS building_id, b.code AS building_code,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       b.gender_policy AS building_gender_policy,
                       u.full_name_ar AS instructor_name_ar, u.full_name_en AS instructor_name_en,
                       u.username AS instructor_username
                FROM timetable_schedule_slots s
                JOIN facility_rooms r ON r.id = s.room_id
                JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN users u ON u.id = s.instructor_user_id
                WHERE {' AND '.join(conds)}
                ORDER BY s.day_of_week ASC, s.start_time ASC, r.room_code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    return [_serialize_slot(dict(r)) for r in rows]


@timetabling_exams_router.post("/slots/check-conflicts")
async def check_schedule_slot_conflicts(
    payload: ScheduleSlotCheckRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_view),
) -> dict[str, Any]:
    st = _parse_hhmm(payload.start_time)
    et = _parse_hhmm(payload.end_time)
    conflicts = await _detect_slot_conflicts(
        db,
        term_label=payload.term_label,
        room_id=payload.room_id,
        instructor_user_id=payload.instructor_user_id,
        section_code=payload.section_code,
        section_gender_policy=payload.section_gender_policy,
        day_of_week=payload.day_of_week,
        start_t=st,
        end_t=et,
        enrolled_count=payload.enrolled_count,
        exclude_slot_id=payload.exclude_slot_id,
    )
    return {
        "has_conflicts": len(conflicts) > 0,
        "conflict_type": conflicts[0]["conflict_type"] if conflicts else None,
        "conflicts": conflicts,
    }


@timetabling_exams_router.post("/slots", status_code=status.HTTP_201_CREATED)
async def create_schedule_slot(
    payload: ScheduleSlotCreateRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_manage),
) -> dict[str, Any]:
    st = _parse_hhmm(payload.start_time)
    et = _parse_hhmm(payload.end_time)

    # Transaction-scoped advisory lock on (term_label, day_of_week) for atomic conflict checks
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lk))"),
        {"lk": f"slot:{payload.term_label.strip()}:{payload.day_of_week}"},
    )

    if payload.status == "ACTIVE":
        conflicts = await _detect_slot_conflicts(
            db,
            term_label=payload.term_label,
            room_id=payload.room_id,
            instructor_user_id=payload.instructor_user_id,
            section_code=payload.section_code,
            section_gender_policy=payload.section_gender_policy,
            day_of_week=payload.day_of_week,
            start_t=st,
            end_t=et,
            enrolled_count=payload.enrolled_count,
        )
        if conflicts:
            _raise_conflict_409(conflicts)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO timetable_schedule_slots (
                    term_label, org_unit_id, room_id, instructor_user_id,
                    course_code, course_name_ar, course_name_en, section_code,
                    section_gender_policy, slot_type, day_of_week, start_time, end_time,
                    enrolled_count, status, notes
                )
                VALUES (
                    :term, CAST(:oid AS uuid), CAST(:rid AS uuid), CAST(:uid AS uuid),
                    :ccode, :car, :cen, :sec,
                    :sgp, :stype, :dow, :st, :et,
                    :enr, :status, :notes
                )
                RETURNING id::text
                """
            ),
            {
                "term": payload.term_label.strip(),
                "oid": str(payload.org_unit_id) if payload.org_unit_id else None,
                "rid": str(payload.room_id),
                "uid": str(payload.instructor_user_id) if payload.instructor_user_id else None,
                "ccode": payload.course_code.strip().upper(),
                "car": payload.course_name_ar.strip(),
                "cen": payload.course_name_en.strip(),
                "sec": payload.section_code.strip().upper(),
                "sgp": (payload.section_gender_policy or "COED").upper(),
                "stype": payload.slot_type,
                "dow": payload.day_of_week,
                "st": st,
                "et": et,
                "enr": payload.enrolled_count,
                "status": payload.status,
                "notes": payload.notes.strip() if payload.notes else None,
            },
        )
    ).mappings().one()
    await db.commit()

    full_row = (
        await db.execute(
            text(
                """
                SELECT s.id::text, s.term_label, s.org_unit_id::text, s.room_id::text,
                       s.instructor_user_id::text, s.course_code, s.course_name_ar, s.course_name_en,
                       s.section_code, s.section_gender_policy, s.slot_type, s.day_of_week,
                       s.start_time, s.end_time, s.enrolled_count, s.status, s.notes,
                       s.created_at, s.updated_at,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       r.room_type, r.seating_capacity,
                       b.id::text AS building_id, b.code AS building_code,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       u.full_name_ar AS instructor_name_ar, u.full_name_en AS instructor_name_en
                FROM timetable_schedule_slots s
                JOIN facility_rooms r ON r.id = s.room_id
                JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN users u ON u.id = s.instructor_user_id
                WHERE s.id = CAST(:sid AS uuid)
                """
            ),
            {"sid": row["id"]},
        )
    ).mappings().one()
    return _serialize_slot(dict(full_row))


@timetabling_exams_router.patch("/slots/{slot_id}")
async def patch_schedule_slot(
    slot_id: UUID,
    payload: ScheduleSlotPatchRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_manage),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT * FROM timetable_schedule_slots WHERE id = CAST(:sid AS uuid) LIMIT 1"),
            {"sid": str(slot_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Schedule slot not found.")

    data = payload.model_dump(exclude_unset=True)
    term_label = (data.get("term_label") or existing["term_label"]).strip()
    room_id = data["room_id"] if "room_id" in data and data["room_id"] else existing["room_id"]
    instructor_user_id = (
        data["instructor_user_id"] if "instructor_user_id" in data else existing["instructor_user_id"]
    )
    section_code = (data.get("section_code") or existing["section_code"]).strip().upper()
    section_gender_policy = (
        data["section_gender_policy"]
        if "section_gender_policy" in data
        else (existing["section_gender_policy"] if existing["section_gender_policy"] != "COED" else None)
    )
    day_of_week = int(data["day_of_week"]) if "day_of_week" in data and data["day_of_week"] is not None else int(existing["day_of_week"])
    st = _parse_hhmm(data["start_time"]) if "start_time" in data and data["start_time"] else existing["start_time"]
    et = _parse_hhmm(data["end_time"]) if "end_time" in data and data["end_time"] else existing["end_time"]
    enrolled_count = int(data["enrolled_count"]) if "enrolled_count" in data and data["enrolled_count"] is not None else int(existing["enrolled_count"])
    new_status = data.get("status") or existing["status"]

    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lk))"),
        {"lk": f"slot:{term_label}:{day_of_week}"},
    )

    if new_status == "ACTIVE":
        conflicts = await _detect_slot_conflicts(
            db,
            term_label=term_label,
            room_id=UUID(str(room_id)),
            instructor_user_id=UUID(str(instructor_user_id)) if instructor_user_id else None,
            section_code=section_code,
            section_gender_policy=section_gender_policy,
            day_of_week=day_of_week,
            start_t=st,
            end_t=et,
            enrolled_count=enrolled_count,
            exclude_slot_id=slot_id,
        )
        if conflicts:
            _raise_conflict_409(conflicts)

    updates = ["updated_at = NOW()"]
    params: dict[str, Any] = {"sid": str(slot_id)}
    for col in (
        "term_label",
        "course_code",
        "course_name_ar",
        "course_name_en",
        "section_code",
        "section_gender_policy",
        "slot_type",
        "day_of_week",
        "enrolled_count",
        "status",
        "notes",
    ):
        if col in data:
            val = data[col]
            if col in ("course_code", "section_code", "section_gender_policy") and isinstance(val, str):
                val = val.strip().upper()
            elif isinstance(val, str):
                val = val.strip()
            updates.append(f"{col} = :{col}")
            params[col] = val

    for uuid_col in ("org_unit_id", "room_id", "instructor_user_id"):
        if uuid_col in data:
            updates.append(f"{uuid_col} = CAST(:{uuid_col} AS uuid)")
            params[uuid_col] = str(data[uuid_col]) if data[uuid_col] else None

    if "start_time" in data:
        updates.append("start_time = :start_time")
        params["start_time"] = st
    if "end_time" in data:
        updates.append("end_time = :end_time")
        params["end_time"] = et

    await db.execute(
        text(f"UPDATE timetable_schedule_slots SET {', '.join(updates)} WHERE id = CAST(:sid AS uuid)"),
        params,
    )
    await db.commit()

    full_row = (
        await db.execute(
            text(
                """
                SELECT s.id::text, s.term_label, s.org_unit_id::text, s.room_id::text,
                       s.instructor_user_id::text, s.course_code, s.course_name_ar, s.course_name_en,
                       s.section_code, s.section_gender_policy, s.slot_type, s.day_of_week,
                       s.start_time, s.end_time, s.enrolled_count, s.status, s.notes,
                       s.created_at, s.updated_at,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       r.room_type, r.seating_capacity,
                       b.id::text AS building_id, b.code AS building_code,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       u.full_name_ar AS instructor_name_ar, u.full_name_en AS instructor_name_en
                FROM timetable_schedule_slots s
                JOIN facility_rooms r ON r.id = s.room_id
                JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN users u ON u.id = s.instructor_user_id
                WHERE s.id = CAST(:sid AS uuid)
                """
            ),
            {"sid": str(slot_id)},
        )
    ).mappings().one()
    return _serialize_slot(dict(full_row))


@timetabling_exams_router.delete("/slots/{slot_id}")
async def delete_schedule_slot(
    slot_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("DELETE FROM timetable_schedule_slots WHERE id = CAST(:sid AS uuid) RETURNING id::text"),
            {"sid": str(slot_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Schedule slot not found.")
    await db.commit()
    return {"deleted": True, "id": row["id"]}


# ------------------------------------------------------------------
# 4. Smart Free-Room Finder (`GET /free-rooms`)
# ------------------------------------------------------------------
@timetabling_exams_router.get("/free-rooms")
async def find_free_rooms(
    day_of_week: int | None = Query(default=None, ge=0, le=6),
    exam_date: date | None = Query(default=None),
    start_time: str = Query(..., pattern=r"^\d{2}:\d{2}(:\d{2})?$"),
    end_time: str = Query(..., pattern=r"^\d{2}:\d{2}(:\d{2})?$"),
    min_capacity: int = Query(default=0, ge=0),
    capacity_mode: Literal["SEATING", "EXAM"] = Query(default="SEATING"),
    room_type: str | None = Query(default=None),
    building_id: UUID | None = Query(default=None),
    term_label: str | None = Query(default=None),
    gender_policy: Literal["COED", "MALE_ONLY", "FEMALE_ONLY"] | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_view),
) -> dict[str, Any]:
    st = _parse_hhmm(start_time)
    et = _parse_hhmm(end_time)
    if et <= st:
        raise HTTPException(status_code=422, detail="end_time must be after start_time.")

    effective_dow = day_of_week if day_of_week is not None else (_date_to_yemen_dow(exam_date) if exam_date else 0)
    cap_col = "r.exam_capacity" if capacity_mode == "EXAM" else "r.seating_capacity"

    conds = [
        "r.is_active = TRUE",
        "b.is_active = TRUE",
        "r.maintenance_status = 'OPERATIONAL'",
        f"{cap_col} >= :min_cap",
    ]
    params: dict[str, Any] = {
        "min_cap": min_capacity,
        "dow": effective_dow,
        "st": st,
        "et": et,
    }
    if room_type:
        conds.append("r.room_type = :rtype")
        params["rtype"] = room_type.strip().upper()
    else:
        conds.append("r.room_type NOT IN ('CONTROL_ROOM', 'ADMIN_OFFICE')")
        conds.append("r.access_level <> 'STAFF_RESTRICTED'")

    if building_id:
        conds.append("r.building_id = CAST(:bid AS uuid)")
        params["bid"] = str(building_id)
    if gender_policy:
        conds.append("(b.gender_policy = 'COED' OR b.gender_policy = :gp)")
        params["gp"] = gender_policy.upper()

    term_slot_sql = ""
    if term_label:
        term_slot_sql = "AND ts.term_label = :term"
        params["term"] = term_label.strip()

    if exam_date is not None:
        exam_conflict_sql = """
            AND NOT EXISTS (
                SELECT 1
                FROM exam_hall_allocations eha
                JOIN exam_timetable_sessions ets ON ets.id = eha.exam_session_id
                WHERE eha.room_id = r.id
                  AND ets.exam_date = :edate
                  AND ets.start_time < :et
                  AND ets.end_time > :st
            )
        """
        params["edate"] = exam_date
    else:
        exam_conflict_sql = """
            AND NOT EXISTS (
                SELECT 1
                FROM exam_hall_allocations eha
                JOIN exam_timetable_sessions ets ON ets.id = eha.exam_session_id
                WHERE eha.room_id = r.id
                  AND ets.status <> 'COMPLETED'
                  AND ets.exam_date >= CURRENT_DATE
                  AND ((EXTRACT(DOW FROM ets.exam_date)::int + 1) % 7) = :dow
                  AND ets.start_time < :et
                  AND ets.end_time > :st
            )
        """

    rows = (
        await db.execute(
            text(
                f"""
                SELECT r.id::text, r.building_id::text, r.org_unit_id::text,
                       r.room_code, r.name_ar, r.name_en, r.room_type,
                       r.floor_number, r.seating_capacity, r.exam_capacity,
                       r.equipment_tags, r.access_level, r.maintenance_status,
                       b.code AS building_code, b.name_ar AS building_name_ar,
                       b.name_en AS building_name_en, b.gender_policy
                FROM facility_rooms r
                JOIN facility_buildings b ON b.id = r.building_id
                WHERE {' AND '.join(conds)}
                  AND NOT EXISTS (
                      SELECT 1
                      FROM timetable_schedule_slots ts
                      WHERE ts.room_id = r.id
                        AND ts.status = 'ACTIVE'
                        AND ts.day_of_week = :dow
                        AND ts.start_time < :et
                        AND ts.end_time > :st
                        {term_slot_sql}
                  )
                  {exam_conflict_sql}
                ORDER BY {cap_col} ASC, b.code ASC, r.room_code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    return {
        "day_of_week": effective_dow,
        "day_name_ar": DAY_LABELS.get(effective_dow, ("", ""))[0],
        "day_name_en": DAY_LABELS.get(effective_dow, ("", ""))[1],
        "exam_date": _iso(exam_date),
        "start_time": _fmt_time(st),
        "end_time": _fmt_time(et),
        "min_capacity": min_capacity,
        "capacity_mode": capacity_mode,
        "count": len(rows),
        "rooms": [dict(r) for r in rows],
    }


# ------------------------------------------------------------------
# 5. Exam Sessions, Automated Spaced Seating Engine & P10 Gate Sync
# ------------------------------------------------------------------
def _exam_window_utc(exam_date: date, start_t: time, end_t: time) -> tuple[datetime, datetime]:
    start_local = datetime.combine(exam_date, start_t, tzinfo=_TENANT_LOCAL_TZ)
    end_local = datetime.combine(exam_date, end_t, tzinfo=_TENANT_LOCAL_TZ)
    now_utc = datetime.now(timezone.utc)
    valid_from = min(now_utc - timedelta(minutes=5), start_local.astimezone(timezone.utc) - timedelta(hours=2))
    valid_until = max(now_utc + timedelta(hours=4), end_local.astimezone(timezone.utc) + timedelta(hours=2))
    return valid_from, valid_until


async def _sync_session_exam_passes(
    db: AsyncSession,
    *,
    tenant_slug: str,
    session_row: dict[str, Any],
    approved_by_user_id: str | None,
) -> int:
    """Upserts/syncs Phase-P10 `security_access_passes` (`assigned_room_id`, `seat_number`, valid window)
    for every seated student in this exam session so `EXAM_HALL_CHECKPOINT` verifies exact hall + seat.
    """
    seats = (
        await db.execute(
            text(
                """
                SELECT esa.id::text AS seat_id, esa.student_id::text, esa.room_id::text,
                       esa.seat_number, esa.access_pass_id::text,
                       r.room_code
                FROM exam_seat_assignments esa
                JOIN facility_rooms r ON r.id = esa.room_id
                WHERE esa.exam_session_id = CAST(:esid AS uuid)
                ORDER BY esa.seat_index ASC
                """
            ),
            {"esid": str(session_row["id"])},
        )
    ).mappings().all()

    if not seats:
        return 0

    valid_from, valid_until = _exam_window_utc(
        session_row["exam_date"],
        session_row["start_time"],
        session_row["end_time"],
    )
    notes = (
        f"Exam {session_row['course_code']} ({session_row['exam_date']}) — "
        f"{session_row['exam_title_en']}"
    )[:900]

    synced = 0
    for s in seats:
        # Look up existing ACTIVE STUDENT pass for this student
        existing_pass = (
            await db.execute(
                text(
                    """
                    SELECT id::text, pass_code, valid_until
                    FROM security_access_passes
                    WHERE student_id = CAST(:sid AS uuid)
                      AND subject_type = 'STUDENT'
                      AND status = 'ACTIVE'
                    ORDER BY created_at DESC
                    LIMIT 1
                    """
                ),
                {"sid": s["student_id"]},
            )
        ).mappings().first()

        if existing_pass:
            pass_id = existing_pass["id"]
            eff_until = valid_until
            if existing_pass["valid_until"] is not None:
                ex_u = existing_pass["valid_until"]
                if ex_u.tzinfo is None:
                    ex_u = ex_u.replace(tzinfo=timezone.utc)
                if ex_u > eff_until:
                    eff_until = ex_u
            _, sig_hint, _ = sign_campus_qr_token(
                tenant_slug=tenant_slug,
                subject_type="STUDENT",
                entity_id=pass_id,
                valid_until=eff_until,
            )
            await db.execute(
                text(
                    """
                    UPDATE security_access_passes
                    SET assigned_room_id = CAST(:rid AS uuid),
                        seat_number = :seat,
                        hmac_token_hint = :hint,
                        valid_from = LEAST(valid_from, :vf),
                        valid_until = :vu,
                        reason_notes = :notes,
                        updated_at = NOW()
                    WHERE id = CAST(:pid AS uuid)
                    """
                ),
                {
                    "rid": s["room_id"],
                    "seat": s["seat_number"],
                    "hint": sig_hint,
                    "vf": valid_from,
                    "vu": eff_until,
                    "notes": notes,
                    "pid": pass_id,
                },
            )
        else:
            pass_id = str(uuid4())
            pass_code = f"EXM-{secrets.token_hex(4).upper()}"
            _, sig_hint, _ = sign_campus_qr_token(
                tenant_slug=tenant_slug,
                subject_type="STUDENT",
                entity_id=pass_id,
                valid_until=valid_until,
            )
            await db.execute(
                text(
                    """
                    INSERT INTO security_access_passes (
                        id, subject_type, student_id, assigned_room_id, seat_number,
                        pass_code, hmac_token_hint, valid_from, valid_until,
                        status, approved_by_user_id, reason_notes
                    )
                    VALUES (
                        CAST(:pid AS uuid), 'STUDENT', CAST(:sid AS uuid), CAST(:rid AS uuid), :seat,
                        :pcode, :hint, :vf, :vu,
                        'ACTIVE', CAST(:appr AS uuid), :notes
                    )
                    """
                ),
                {
                    "pid": pass_id,
                    "sid": s["student_id"],
                    "rid": s["room_id"],
                    "seat": s["seat_number"],
                    "pcode": pass_code,
                    "hint": sig_hint,
                    "vf": valid_from,
                    "vu": valid_until,
                    "appr": approved_by_user_id,
                    "notes": notes,
                },
            )

        await db.execute(
            text(
                """
                UPDATE exam_seat_assignments
                SET access_pass_id = CAST(:pid AS uuid), updated_at = NOW()
                WHERE id = CAST(:seat_id AS uuid)
                """
            ),
            {"pid": pass_id, "seat_id": s["seat_id"]},
        )
        synced += 1

    return synced


@timetabling_exams_router.get("/exam-sessions")
async def list_exam_sessions(
    term_label: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_view),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if term_label:
        conds.append("e.term_label = :term")
        params["term"] = term_label.strip()
    if status_filter:
        conds.append("e.status = :st")
        params["st"] = status_filter.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT e.id::text, e.term_label, e.org_unit_id::text,
                       e.exam_title_ar, e.exam_title_en, e.course_code, e.section_code,
                       e.exam_date, e.start_time, e.end_time, e.status,
                       e.exclude_financially_held, e.exclude_deprived_dn,
                       e.created_by_user_id::text, e.created_at, e.updated_at,
                       (SELECT COUNT(*)::int FROM exam_hall_allocations h WHERE h.exam_session_id = e.id) AS halls_count,
                       (SELECT COALESCE(SUM(h.allocated_capacity), 0)::int FROM exam_hall_allocations h WHERE h.exam_session_id = e.id) AS allocated_capacity,
                       (SELECT COUNT(*)::int FROM exam_seat_assignments sa WHERE sa.exam_session_id = e.id) AS seated_count,
                       (SELECT COUNT(*)::int FROM exam_proctor_assignments pa WHERE pa.exam_session_id = e.id) AS proctors_count
                FROM exam_timetable_sessions e
                WHERE {' AND '.join(conds)}
                ORDER BY e.exam_date ASC, e.start_time ASC, e.created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            **dict(r),
            "exam_date": _iso(r["exam_date"]),
            "start_time": _fmt_time(r["start_time"]),
            "end_time": _fmt_time(r["end_time"]),
            "created_at": _iso(r["created_at"]),
            "updated_at": _iso(r["updated_at"]),
        }
        for r in rows
    ]


@timetabling_exams_router.post("/exam-sessions", status_code=status.HTTP_201_CREATED)
async def create_exam_session(
    payload: ExamSessionCreateRequest,
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_exam_seating_manage),
) -> dict[str, Any]:
    st = _parse_hhmm(payload.start_time)
    et = _parse_hhmm(payload.end_time)
    if et <= st:
        raise HTTPException(status_code=422, detail="end_time must be after start_time.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO exam_timetable_sessions (
                    term_label, org_unit_id, exam_title_ar, exam_title_en,
                    course_code, section_code, exam_date, start_time, end_time,
                    status, exclude_financially_held, exclude_deprived_dn, created_by_user_id
                )
                VALUES (
                    :term, CAST(:oid AS uuid), :tar, :ten,
                    :ccode, :sec, :edate, :st, :et,
                    'DRAFT', :ex_fin, :ex_dn, CAST(:uid AS uuid)
                )
                RETURNING id::text, term_label, org_unit_id::text, exam_title_ar, exam_title_en,
                          course_code, section_code, exam_date, start_time, end_time,
                          status, exclude_financially_held, exclude_deprived_dn,
                          created_by_user_id::text, created_at, updated_at
                """
            ),
            {
                "term": payload.term_label.strip(),
                "oid": str(payload.org_unit_id) if payload.org_unit_id else None,
                "tar": payload.exam_title_ar.strip(),
                "ten": payload.exam_title_en.strip(),
                "ccode": payload.course_code.strip().upper(),
                "sec": payload.section_code.strip().upper() if payload.section_code else None,
                "edate": payload.exam_date,
                "st": st,
                "et": et,
                "ex_fin": payload.exclude_financially_held,
                "ex_dn": payload.exclude_deprived_dn,
                "uid": user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "exam_date": _iso(row["exam_date"]),
        "start_time": _fmt_time(row["start_time"]),
        "end_time": _fmt_time(row["end_time"]),
        "halls_count": 0,
        "allocated_capacity": 0,
        "seated_count": 0,
        "proctors_count": 0,
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
    }


@timetabling_exams_router.get("/exam-sessions/{session_id}")
async def get_exam_session_detail(
    session_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_timetable_view),
) -> dict[str, Any]:
    sess = (
        await db.execute(
            text(
                """
                SELECT id::text, term_label, org_unit_id::text, exam_title_ar, exam_title_en,
                       course_code, section_code, exam_date, start_time, end_time,
                       status, exclude_financially_held, exclude_deprived_dn,
                       created_by_user_id::text, created_at, updated_at
                FROM exam_timetable_sessions
                WHERE id = CAST(:esid AS uuid)
                LIMIT 1
                """
            ),
            {"esid": str(session_id)},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=404, detail="Exam session not found.")

    halls = (
        await db.execute(
            text(
                """
                SELECT h.id::text, h.room_id::text, h.allocated_capacity, h.seated_count,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       r.room_type, r.seating_capacity, r.exam_capacity,
                       b.code AS building_code, b.name_ar AS building_name_ar, b.name_en AS building_name_en
                FROM exam_hall_allocations h
                JOIN facility_rooms r ON r.id = h.room_id
                JOIN facility_buildings b ON b.id = r.building_id
                WHERE h.exam_session_id = CAST(:esid AS uuid)
                ORDER BY b.code ASC, r.room_code ASC
                """
            ),
            {"esid": str(session_id)},
        )
    ).mappings().all()

    seats_raw = (
        await db.execute(
            text(
                """
                SELECT sa.id::text, sa.room_id::text, sa.student_id::text,
                       sa.seat_number, sa.seat_index, sa.eligibility_flag,
                       sa.access_pass_id::text,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       p.pass_code, p.valid_until AS pass_valid_until
                FROM exam_seat_assignments sa
                JOIN students s ON s.id = sa.student_id
                JOIN facility_rooms r ON r.id = sa.room_id
                JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN security_access_passes p ON p.id = sa.access_pass_id
                WHERE sa.exam_session_id = CAST(:esid AS uuid)
                ORDER BY r.room_code ASC, sa.seat_index ASC
                """
            ),
            {"esid": str(session_id)},
        )
    ).mappings().all()

    seats: list[dict[str, Any]] = []
    for s in seats_raw:
        signed_qr = None
        if s["access_pass_id"]:
            signed_qr, _, _ = sign_campus_qr_token(
                tenant_slug=tenant.slug,
                subject_type="STUDENT",
                entity_id=s["access_pass_id"],
                valid_until=s["pass_valid_until"],
            )
        seats.append(
            {
                **dict(s),
                "pass_valid_until": _iso(s["pass_valid_until"]),
                "signed_qr_token": signed_qr,
            }
        )

    proctors = (
        await db.execute(
            text(
                """
                SELECT pa.id::text, pa.room_id::text, pa.proctor_user_id::text, pa.role,
                       pa.created_at,
                       u.username, u.full_name_ar AS proctor_name_ar, u.full_name_en AS proctor_name_en,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en
                FROM exam_proctor_assignments pa
                JOIN users u ON u.id = pa.proctor_user_id
                JOIN facility_rooms r ON r.id = pa.room_id
                WHERE pa.exam_session_id = CAST(:esid AS uuid)
                ORDER BY r.room_code ASC, (pa.role = 'CHIEF_INVIGILATOR') DESC, u.full_name_ar ASC
                """
            ),
            {"esid": str(session_id)},
        )
    ).mappings().all()

    return {
        "session": {
            **dict(sess),
            "exam_date": _iso(sess["exam_date"]),
            "start_time": _fmt_time(sess["start_time"]),
            "end_time": _fmt_time(sess["end_time"]),
            "created_at": _iso(sess["created_at"]),
            "updated_at": _iso(sess["updated_at"]),
        },
        "hall_allocations": [dict(h) for h in halls],
        "seat_assignments": seats,
        "proctors": [{**dict(p), "created_at": _iso(p["created_at"])} for p in proctors],
    }


@timetabling_exams_router.patch("/exam-sessions/{session_id}")
async def patch_exam_session(
    session_id: UUID,
    payload: ExamSessionPatchRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_exam_seating_manage),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT * FROM exam_timetable_sessions WHERE id = CAST(:esid AS uuid) LIMIT 1"),
            {"esid": str(session_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Exam session not found.")

    data = payload.model_dump(exclude_unset=True)
    new_st = _parse_hhmm(data["start_time"]) if "start_time" in data and data["start_time"] else existing["start_time"]
    new_et = _parse_hhmm(data["end_time"]) if "end_time" in data and data["end_time"] else existing["end_time"]
    if new_et <= new_st:
        raise HTTPException(status_code=422, detail="end_time must be after start_time.")

    updates = ["updated_at = NOW()"]
    params: dict[str, Any] = {"esid": str(session_id)}
    for col in (
        "term_label",
        "exam_title_ar",
        "exam_title_en",
        "course_code",
        "section_code",
        "exam_date",
        "status",
        "exclude_financially_held",
        "exclude_deprived_dn",
    ):
        if col in data:
            val = data[col]
            if col in ("course_code", "section_code") and isinstance(val, str):
                val = val.strip().upper()
            elif isinstance(val, str):
                val = val.strip()
            updates.append(f"{col} = :{col}")
            params[col] = val
    if "org_unit_id" in data:
        updates.append("org_unit_id = CAST(:org_unit_id AS uuid)")
        params["org_unit_id"] = str(data["org_unit_id"]) if data["org_unit_id"] else None
    if "start_time" in data:
        updates.append("start_time = :start_time")
        params["start_time"] = new_st
    if "end_time" in data:
        updates.append("end_time = :end_time")
        params["end_time"] = new_et

    updated = (
        await db.execute(
            text(
                f"""
                UPDATE exam_timetable_sessions
                SET {', '.join(updates)}
                WHERE id = CAST(:esid AS uuid)
                RETURNING *
                """
            ),
            params,
        )
    ).mappings().one()

    synced_passes = 0
    if updated["status"] == "PUBLISHED":
        synced_passes = await _sync_session_exam_passes(
            db,
            tenant_slug=tenant.slug,
            session_row=dict(updated),
            approved_by_user_id=user.user_id,
        )
    await db.commit()

    return {
        **{k: (str(v) if isinstance(v, UUID) else v) for k, v in dict(updated).items()},
        "exam_date": _iso(updated["exam_date"]),
        "start_time": _fmt_time(updated["start_time"]),
        "end_time": _fmt_time(updated["end_time"]),
        "created_at": _iso(updated["created_at"]),
        "updated_at": _iso(updated["updated_at"]),
        "synced_passes_count": synced_passes,
    }


@timetabling_exams_router.delete("/exam-sessions/{session_id}")
async def delete_exam_session(
    session_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_exam_seating_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("DELETE FROM exam_timetable_sessions WHERE id = CAST(:esid AS uuid) RETURNING id::text"),
            {"esid": str(session_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Exam session not found.")
    await db.commit()
    return {"deleted": True, "id": row["id"]}


@timetabling_exams_router.post("/exam-sessions/{session_id}/auto-seat")
async def auto_seat_exam_session(
    session_id: UUID,
    payload: ExamAutoSeatRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_exam_seating_manage),
) -> dict[str, Any]:
    """Automated Spaced Exam-Hall Seating Engine:
      - Strictly uses `facility_rooms.exam_capacity` (never `seating_capacity`).
      - Checks room availability on `exam_date` + `(start_time, end_time)`.
      - Evaluates overdue financial holds & `DN` deprivation per session policy.
      - Overflows cleanly across multiple halls with deterministic seat numbers.
      - Syncs Phase-P10 `security_access_passes` (`assigned_room_id`, `seat_number`, valid window).
    """
    sess = (
        await db.execute(
            text("SELECT * FROM exam_timetable_sessions WHERE id = CAST(:esid AS uuid) LIMIT 1"),
            {"esid": str(session_id)},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=404, detail="Exam session not found.")

    exam_date_val: date = sess["exam_date"]
    st: time = sess["start_time"]
    et: time = sess["end_time"]

    # 1. Select & validate candidate rooms
    if payload.room_ids:
        requested_ids = [str(rid) for rid in payload.room_ids]
        rooms_raw = (
            await db.execute(
                text(
                    """
                    SELECT r.id::text, r.room_code, r.name_ar, r.name_en, r.room_type,
                           r.seating_capacity, r.exam_capacity, r.maintenance_status, r.is_active,
                           b.code AS building_code, b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                           b.is_active AS building_is_active
                    FROM facility_rooms r
                    JOIN facility_buildings b ON b.id = r.building_id
                    WHERE r.id = ANY(CAST(:rids AS uuid[]))
                    """
                ),
                {"rids": requested_ids},
            )
        ).mappings().all()
        room_by_id = {r["id"]: dict(r) for r in rooms_raw}
        selected_rooms: list[dict[str, Any]] = []
        for rid in requested_ids:
            rm = room_by_id.get(rid)
            if not rm or not rm["is_active"] or not rm["building_is_active"] or rm["maintenance_status"] != "OPERATIONAL":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "conflict_type": "ROOM_UNAVAILABLE",
                        "message_ar": f"القاعة المختارة غير متاحة للاختبار ({rm['room_code'] if rm else rid}).",
                        "message_en": f"Selected exam room is not operational ({rm['room_code'] if rm else rid}).",
                    },
                )
            if int(rm["exam_capacity"] or 0) <= 0:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "conflict_type": "ZERO_EXAM_CAPACITY",
                        "message_ar": f"القاعة {rm['room_code']} ليس لها سعة اختبارية متباعدة (exam_capacity = 0).",
                        "message_en": f"Room {rm['room_code']} has zero spaced exam_capacity.",
                    },
                )
            # Check room conflict with OTHER exam sessions at same exam_date & overlapping window
            overlap_exam = (
                await db.execute(
                    text(
                        """
                        SELECT ets.id::text, ets.course_code, ets.exam_title_ar, ets.exam_title_en,
                               ets.start_time, ets.end_time
                        FROM exam_hall_allocations eha
                        JOIN exam_timetable_sessions ets ON ets.id = eha.exam_session_id
                        WHERE eha.room_id = CAST(:rid AS uuid)
                          AND ets.id <> CAST(:esid AS uuid)
                          AND ets.exam_date = :edate
                          AND ets.start_time < :et
                          AND ets.end_time > :st
                        LIMIT 1
                        """
                    ),
                    {"rid": rid, "esid": str(session_id), "edate": exam_date_val, "st": st, "et": et},
                )
            ).mappings().first()
            if overlap_exam:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "conflict_type": "EXAM_ROOM_CONFLICT",
                        "message_ar": f"القاعة {rm['room_code']} محجوزة لاختبار آخر ({overlap_exam['course_code']}) في نفس الوقت.",
                        "message_en": f"Room {rm['room_code']} is already booked for another exam ({overlap_exam['course_code']}) in this time window.",
                    },
                )
            selected_rooms.append(rm)
    else:
        # Auto-pick operational EXAM_HALL / LECTURE_HALL / CLASSROOM rooms with zero overlapping exam
        selected_rooms = [
            dict(r)
            for r in (
                await db.execute(
                    text(
                        """
                        SELECT r.id::text, r.room_code, r.name_ar, r.name_en, r.room_type,
                               r.seating_capacity, r.exam_capacity, r.maintenance_status, r.is_active,
                               b.code AS building_code, b.name_ar AS building_name_ar, b.name_en AS building_name_en
                        FROM facility_rooms r
                        JOIN facility_buildings b ON b.id = r.building_id
                        WHERE r.is_active = TRUE
                          AND b.is_active = TRUE
                          AND r.maintenance_status = 'OPERATIONAL'
                          AND r.exam_capacity > 0
                          AND r.room_type IN ('EXAM_HALL', 'LECTURE_HALL', 'CLASSROOM')
                          AND NOT EXISTS (
                              SELECT 1
                              FROM exam_hall_allocations eha
                              JOIN exam_timetable_sessions ets ON ets.id = eha.exam_session_id
                              WHERE eha.room_id = r.id
                                AND ets.id <> CAST(:esid AS uuid)
                                AND ets.exam_date = :edate
                                AND ets.start_time < :et
                                AND ets.end_time > :st
                          )
                        ORDER BY
                            CASE r.room_type
                                WHEN 'EXAM_HALL' THEN 1
                                WHEN 'LECTURE_HALL' THEN 2
                                ELSE 3
                            END ASC,
                            r.exam_capacity DESC,
                            r.room_code ASC
                        """
                    ),
                    {"esid": str(session_id), "edate": exam_date_val, "st": st, "et": et},
                )
            ).mappings().all()
        ]

    if not selected_rooms:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "conflict_type": "NO_AVAILABLE_EXAM_HALLS",
                "message_ar": "لا توجد قاعات اختبار متاحة بسعة متباعدة لهذا الموعد.",
                "message_en": "No operational exam halls with spaced exam_capacity are available for this window.",
            },
        )

    # 2. Fetch candidate students
    if payload.student_ids:
        students_rows = (
            await db.execute(
                text(
                    """
                    SELECT id::text, admission_no, full_name_ar, full_name_en
                    FROM students
                    WHERE id = ANY(CAST(:sids AS uuid[]))
                      AND status = 'ACTIVE'
                    ORDER BY admission_no ASC, full_name_en ASC, id ASC
                    """
                ),
                {"sids": [str(sid) for sid in payload.student_ids]},
            )
        ).mappings().all()
    else:
        students_rows = []
        if sess["section_code"]:
            students_rows = (
                await db.execute(
                    text(
                        """
                        SELECT DISTINCT s.id::text, s.admission_no, s.full_name_ar, s.full_name_en
                        FROM students s
                        JOIN student_enrollments se ON se.student_id = s.id
                        JOIN sections sec ON sec.id = se.section_id
                        WHERE s.status = 'ACTIVE'
                          AND UPPER(sec.section_code) = :sec
                        ORDER BY s.admission_no ASC, s.full_name_en ASC, s.id ASC
                        """
                    ),
                    {"sec": sess["section_code"].strip().upper()},
                )
            ).mappings().all()
        if not students_rows:
            students_rows = (
                await db.execute(
                    text(
                        """
                        SELECT id::text, admission_no, full_name_ar, full_name_en
                        FROM students
                        WHERE status = 'ACTIVE'
                        ORDER BY admission_no ASC, full_name_en ASC, id ASC
                        """
                    )
                )
            ).mappings().all()

    if not students_rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active students found to seat for this exam session.",
        )

    # 3. Evaluate overdue financial holds & DN deprivation
    candidate_ids = [r["id"] for r in students_rows]
    overdue_students = {
        str(r["student_id"])
        for r in (
            await db.execute(
                text(
                    """
                    SELECT DISTINCT student_id::text AS student_id
                    FROM student_invoices
                    WHERE student_id = ANY(CAST(:sids AS uuid[]))
                      AND status NOT IN ('PAID', 'VOIDED', 'CANCELLED', 'DRAFT')
                      AND (net_amount - paid_amount - credited_amount) > 0
                      AND (status = 'OVERDUE' OR due_date < CURRENT_DATE)
                    """
                ),
                {"sids": candidate_ids},
            )
        ).mappings().all()
    }

    dn_report = await build_deprivation_report(
        db,
        allowed_student_ids=candidate_ids,
        status_filter="DEPRIVED_DN",
    )
    dn_students = {str(r["student_id"]) for r in (dn_report.get("rows") or [])}

    eligible_to_seat: list[tuple[dict[str, Any], str]] = []
    skipped_students: list[dict[str, Any]] = []
    for stu in students_rows:
        sid = stu["id"]
        is_dn = sid in dn_students
        is_fin = sid in overdue_students
        if is_dn and sess["exclude_deprived_dn"]:
            skipped_students.append(
                {
                    "student_id": sid,
                    "admission_no": stu["admission_no"],
                    "full_name_ar": stu["full_name_ar"],
                    "full_name_en": stu["full_name_en"],
                    "reason": "DEPRIVED_DN_BLOCKED",
                }
            )
            continue
        if is_fin and sess["exclude_financially_held"]:
            skipped_students.append(
                {
                    "student_id": sid,
                    "admission_no": stu["admission_no"],
                    "full_name_ar": stu["full_name_ar"],
                    "full_name_en": stu["full_name_en"],
                    "reason": "FINANCIAL_HOLD_BLOCKED",
                }
            )
            continue

        if is_dn:
            flag = "DEPRIVED_DN_BLOCKED"
        elif is_fin:
            flag = "FINANCIAL_HOLD_WARNING"
        else:
            flag = "CLEAR"
        eligible_to_seat.append((dict(stu), flag))

    total_exam_capacity = sum(int(r["exam_capacity"] or 0) for r in selected_rooms)
    if len(eligible_to_seat) > total_exam_capacity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "conflict_type": "INSUFFICIENT_EXAM_CAPACITY",
                "message_ar": (
                    f"السعة الاختبارية المتباعدة للقاعات المختارة ({total_exam_capacity}) "
                    f"لا تكفي لعدد الطلاب المؤهلين ({len(eligible_to_seat)})."
                ),
                "message_en": (
                    f"Selected halls spaced exam_capacity ({total_exam_capacity}) is insufficient "
                    f"for {len(eligible_to_seat)} eligible students."
                ),
                "required_seats": len(eligible_to_seat),
                "available_exam_capacity": total_exam_capacity,
            },
        )

    # 4. Replace previous hall allocations & seat assignments atomically
    await db.execute(
        text("DELETE FROM exam_seat_assignments WHERE exam_session_id = CAST(:esid AS uuid)"),
        {"esid": str(session_id)},
    )
    await db.execute(
        text("DELETE FROM exam_hall_allocations WHERE exam_session_id = CAST(:esid AS uuid)"),
        {"esid": str(session_id)},
    )

    cursor = 0
    allocated_halls_summary: list[dict[str, Any]] = []
    for hall_idx, rm in enumerate(selected_rooms):
        if cursor >= len(eligible_to_seat):
            break
        cap = int(rm["exam_capacity"])
        batch = eligible_to_seat[cursor : cursor + cap]
        cursor += len(batch)

        await db.execute(
            text(
                """
                INSERT INTO exam_hall_allocations (
                    exam_session_id, room_id, allocated_capacity, seated_count
                )
                VALUES (CAST(:esid AS uuid), CAST(:rid AS uuid), :cap, :cnt)
                """
            ),
            {"esid": str(session_id), "rid": rm["id"], "cap": cap, "cnt": len(batch)},
        )

        alpha_prefix = chr(65 + (hall_idx % 26))
        clean_rcode = rm["room_code"].replace(" ", "")[:18]
        for idx, (stu, flag) in enumerate(batch, start=1):
            if payload.seat_prefix_mode == "ALPHA":
                seat_no = f"{alpha_prefix}-{idx:02d}"
            else:
                seat_no = f"{clean_rcode}-{idx:03d}"[:24]
            await db.execute(
                text(
                    """
                    INSERT INTO exam_seat_assignments (
                        exam_session_id, room_id, student_id,
                        seat_number, seat_index, eligibility_flag
                    )
                    VALUES (
                        CAST(:esid AS uuid), CAST(:rid AS uuid), CAST(:sid AS uuid),
                        :seat_no, :sidx, :flag
                    )
                    """
                ),
                {
                    "esid": str(session_id),
                    "rid": rm["id"],
                    "sid": stu["id"],
                    "seat_no": seat_no,
                    "sidx": idx,
                    "flag": flag,
                },
            )

        allocated_halls_summary.append(
            {
                "room_id": rm["id"],
                "room_code": rm["room_code"],
                "name_ar": rm["name_ar"],
                "name_en": rm["name_en"],
                "exam_capacity": cap,
                "seating_capacity": int(rm["seating_capacity"] or 0),
                "seated_count": len(batch),
            }
        )

    new_status = "PUBLISHED" if payload.publish_and_sync_passes else "SEATED"
    await db.execute(
        text(
            """
            UPDATE exam_timetable_sessions
            SET status = :st, updated_at = NOW()
            WHERE id = CAST(:esid AS uuid)
            """
        ),
        {"st": new_status, "esid": str(session_id)},
    )

    synced_passes_count = 0
    if payload.publish_and_sync_passes:
        synced_passes_count = await _sync_session_exam_passes(
            db,
            tenant_slug=tenant.slug,
            session_row=dict(sess),
            approved_by_user_id=user.user_id,
        )

    await db.commit()

    detail = await get_exam_session_detail(session_id=session_id, tenant=tenant, db=db, _user=user)
    return {
        **detail,
        "halls_allocated": allocated_halls_summary,
        "seated_count": len(eligible_to_seat),
        "skipped_count": len(skipped_students),
        "skipped_students": skipped_students,
        "synced_passes_count": synced_passes_count,
    }


@timetabling_exams_router.post("/exam-sessions/{session_id}/publish")
async def publish_exam_session(
    session_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_exam_seating_manage),
) -> dict[str, Any]:
    sess = (
        await db.execute(
            text("SELECT * FROM exam_timetable_sessions WHERE id = CAST(:esid AS uuid) LIMIT 1"),
            {"esid": str(session_id)},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=404, detail="Exam session not found.")

    synced = await _sync_session_exam_passes(
        db,
        tenant_slug=tenant.slug,
        session_row=dict(sess),
        approved_by_user_id=user.user_id,
    )
    await db.execute(
        text("UPDATE exam_timetable_sessions SET status = 'PUBLISHED', updated_at = NOW() WHERE id = CAST(:esid AS uuid)"),
        {"esid": str(session_id)},
    )
    await db.commit()
    return {"session_id": str(session_id), "status": "PUBLISHED", "synced_passes_count": synced}


# ------------------------------------------------------------------
# 6. Exam Proctors / Invigilators Assignment + Anti-Overlap Guard
# ------------------------------------------------------------------
@timetabling_exams_router.post("/exam-sessions/{session_id}/proctors", status_code=status.HTTP_201_CREATED)
async def assign_exam_proctor(
    session_id: UUID,
    payload: ExamProctorCreateRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_exam_seating_manage),
) -> dict[str, Any]:
    sess = (
        await db.execute(
            text("SELECT * FROM exam_timetable_sessions WHERE id = CAST(:esid AS uuid) LIMIT 1"),
            {"esid": str(session_id)},
        )
    ).mappings().first()
    if not sess:
        raise HTTPException(status_code=404, detail="Exam session not found.")

    # 1. Check duplicate inside same exam session
    same_sess = (
        await db.execute(
            text(
                """
                SELECT pa.id::text, r.room_code
                FROM exam_proctor_assignments pa
                JOIN facility_rooms r ON r.id = pa.room_id
                WHERE pa.exam_session_id = CAST(:esid AS uuid)
                  AND pa.proctor_user_id = CAST(:uid AS uuid)
                LIMIT 1
                """
            ),
            {"esid": str(session_id), "uid": str(payload.proctor_user_id)},
        )
    ).mappings().first()
    if same_sess:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "conflict_type": "PROCTOR_CONFLICT",
                "message_ar": f"المراقب معيّن بالفعل في نفس جلسة الاختبار بالقاعة {same_sess['room_code']}.",
                "message_en": f"Proctor is already assigned in this exam session (room {same_sess['room_code']}).",
            },
        )

    # 2. Check overlapping exam session on same exam_date
    other_exam = (
        await db.execute(
            text(
                """
                SELECT ets.id::text, ets.course_code, ets.exam_title_ar, ets.exam_title_en,
                       ets.start_time, ets.end_time, r.room_code
                FROM exam_proctor_assignments pa
                JOIN exam_timetable_sessions ets ON ets.id = pa.exam_session_id
                JOIN facility_rooms r ON r.id = pa.room_id
                WHERE pa.proctor_user_id = CAST(:uid AS uuid)
                  AND ets.id <> CAST(:esid AS uuid)
                  AND ets.exam_date = :edate
                  AND ets.start_time < :et
                  AND ets.end_time > :st
                LIMIT 1
                """
            ),
            {
                "uid": str(payload.proctor_user_id),
                "esid": str(session_id),
                "edate": sess["exam_date"],
                "st": sess["start_time"],
                "et": sess["end_time"],
            },
        )
    ).mappings().first()
    if other_exam:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "conflict_type": "PROCTOR_CONFLICT",
                "message_ar": (
                    f"تعارض تكليف مراقب: المراقب مكلّف باختبار آخر ({other_exam['course_code']}) "
                    f"في القاعة {other_exam['room_code']} من {_fmt_time(other_exam['start_time'])} "
                    f"إلى {_fmt_time(other_exam['end_time'])}."
                ),
                "message_en": (
                    f"Proctor double-booking: already invigilating {other_exam['course_code']} "
                    f"in room {other_exam['room_code']} from {_fmt_time(other_exam['start_time'])} "
                    f"to {_fmt_time(other_exam['end_time'])}."
                ),
            },
        )

    # 3. Check overlapping active teaching slot on that weekday
    exam_dow = _date_to_yemen_dow(sess["exam_date"])
    teaching_overlap = (
        await db.execute(
            text(
                """
                SELECT ts.id::text, ts.course_code, ts.start_time, ts.end_time, r.room_code
                FROM timetable_schedule_slots ts
                JOIN facility_rooms r ON r.id = ts.room_id
                WHERE ts.instructor_user_id = CAST(:uid AS uuid)
                  AND ts.status = 'ACTIVE'
                  AND ts.term_label = :term
                  AND ts.day_of_week = :dow
                  AND ts.start_time < :et
                  AND ts.end_time > :st
                LIMIT 1
                """
            ),
            {
                "uid": str(payload.proctor_user_id),
                "term": sess["term_label"],
                "dow": exam_dow,
                "st": sess["start_time"],
                "et": sess["end_time"],
            },
        )
    ).mappings().first()
    if teaching_overlap:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "conflict_type": "PROCTOR_TEACHING_CONFLICT",
                "message_ar": (
                    f"تعارض مع جدول التدريس: للمراقب محاضرة/حصة مجدولة ({teaching_overlap['course_code']}) "
                    f"بالقاعة {teaching_overlap['room_code']} في نفس التوقيت."
                ),
                "message_en": (
                    f"Proctor teaching conflict: scheduled to teach {teaching_overlap['course_code']} "
                    f"in room {teaching_overlap['room_code']} during this exam window."
                ),
            },
        )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO exam_proctor_assignments (
                    exam_session_id, room_id, proctor_user_id, role
                )
                VALUES (CAST(:esid AS uuid), CAST(:rid AS uuid), CAST(:uid AS uuid), :role)
                RETURNING id::text, exam_session_id::text, room_id::text, proctor_user_id::text, role, created_at
                """
            ),
            {
                "esid": str(session_id),
                "rid": str(payload.room_id),
                "uid": str(payload.proctor_user_id),
                "role": payload.role,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "created_at": _iso(row["created_at"])}


@timetabling_exams_router.delete("/exam-sessions/{session_id}/proctors/{proctor_id}")
async def remove_exam_proctor(
    session_id: UUID,
    proctor_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_exam_seating_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                DELETE FROM exam_proctor_assignments
                WHERE id = CAST(:pid AS uuid) AND exam_session_id = CAST(:esid AS uuid)
                RETURNING id::text
                """
            ),
            {"pid": str(proctor_id), "esid": str(session_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Proctor assignment not found.")
    await db.commit()
    return {"deleted": True, "id": row["id"]}


# ------------------------------------------------------------------
# 7. WeasyPrint Branded Bilingual PDFs
# ------------------------------------------------------------------
@timetabling_exams_router.get("/schedule.pdf")
async def download_master_schedule_pdf(
    term_label: str | None = Query(default=None),
    building_id: UUID | None = Query(default=None),
    room_id: UUID | None = Query(default=None),
    instructor_user_id: UUID | None = Query(default=None),
    section_code: str | None = Query(default=None),
    locale: str = Query(default="ar", pattern="^(ar|en)$"),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_timetable_view),
) -> Response:
    slots = await list_schedule_slots(
        term_label=term_label,
        building_id=building_id,
        room_id=room_id,
        instructor_user_id=instructor_user_id,
        section_code=section_code,
        day_of_week=None,
        org_unit_id=None,
        include_cancelled=False,
        db=db,
        _user=user,
    )
    is_ar = locale == "ar"
    sector = _sector_timetable_labels(tenant.institution_type)
    title_ar = sector["schedule_tab_ar"]
    title_en = sector["schedule_tab_en"]

    cols = (
        ["اليوم", "الوقت", "المقرر / المادة", "الشعبة", "القاعة / المبنى", "المحاضر / المعلم", "المسجلون"]
        if is_ar
        else ["Day", "Time", "Course / Subject", "Section", "Room / Building", "Instructor", "Enrolled"]
    )
    rows_tbl: list[list[Any]] = []
    for s in slots:
        day_lbl = s["day_name_ar"] if is_ar else s["day_name_en"]
        course_lbl = f"{s['course_code']} — {s['course_name_ar'] if is_ar else s['course_name_en']}"
        room_lbl = f"{s['room_code']} ({s['building_name_ar'] if is_ar else s['building_name_en']})"
        inst_lbl = (s.get("instructor_name_ar") if is_ar else s.get("instructor_name_en")) or "—"
        rows_tbl.append(
            [
                day_lbl,
                f"{s['start_time']} – {s['end_time']}",
                course_lbl,
                s["section_code"],
                room_lbl,
                inst_lbl,
                f"{s['enrolled_count']}/{s['seating_capacity']}",
            ]
        )

    kv: list[tuple[str, str]] = [
        ("الفصل الدراسي / Term", term_label or "All Active Terms"),
        ("عدد الحصص / Total Slots", str(len(slots))),
    ]
    if section_code:
        kv.append(("الشعبة / Section", section_code.upper()))

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="MASTER_TIMETABLE",
        title_en=title_en,
        title_ar=title_ar,
        locale=locale,
        document_no=f"TT-{(term_label or 'ACTIVE').upper()}",
        key_values=kv,
        table_columns=cols,
        table_rows=rows_tbl,
        include_signatures=True,
        show_accountant_signature=False,
        record_verification=True,
        created_by=user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'inline; filename="master-timetable.pdf"',
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )


@timetabling_exams_router.get("/exam-sessions/{session_id}/door-roster.pdf")
async def download_exam_door_roster_pdf(
    session_id: UUID,
    room_id: UUID | None = Query(default=None),
    locale: str = Query(default="ar", pattern="^(ar|en)$"),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_timetable_view),
) -> Response:
    detail = await get_exam_session_detail(session_id=session_id, tenant=tenant, db=db, _user=user)
    sess = detail["session"]
    halls = detail["hall_allocations"]
    seats = detail["seat_assignments"]
    proctors = detail["proctors"]

    if room_id:
        halls = [h for h in halls if h["room_id"] == str(room_id)]
        seats = [s for s in seats if s["room_id"] == str(room_id)]
        proctors = [p for p in proctors if p["room_id"] == str(room_id)]

    is_ar = locale == "ar"
    esc = html.escape

    sections_html: list[str] = []
    for idx, h in enumerate(halls):
        h_seats = [s for s in seats if s["room_id"] == h["room_id"]]
        h_proctors = [p for p in proctors if p["room_id"] == h["room_id"]]
        page_break = ' style="page-break-before: always;"' if idx > 0 else ""

        seat_trs = "".join(
            f"<tr>"
            f"<td style='font-weight:700;font-family:monospace;'><bdi dir='ltr'>{esc(str(s['seat_number']))}</bdi></td>"
            f"<td style='font-family:monospace;'><bdi dir='ltr'>{esc(str(s['admission_no']))}</bdi></td>"
            f"<td>{esc(str(s['student_name_ar'] if is_ar else s['student_name_en']))}</td>"
            f"<td>{esc(humanize_enum_value(s['eligibility_flag'], locale=locale))}</td>"
            f"<td style='width:120px;'></td>"
            f"</tr>"
            for s in h_seats
        )
        if not seat_trs:
            seat_trs = f"<tr><td colspan='5' style='text-align:center;color:#64748b;'>{'لا يوجد طلاب مسكنون' if is_ar else 'No seated students'}</td></tr>"

        proctor_trs = "".join(
            f"<tr>"
            f"<td>{esc(str(p['proctor_name_ar'] if is_ar else p['proctor_name_en']))}</td>"
            f"<td>{esc(humanize_enum_value(p['role'], locale=locale))}</td>"
            f"<td style='width:150px;'></td>"
            f"</tr>"
            for p in h_proctors
        )
        if not proctor_trs:
            proctor_trs = f"<tr><td colspan='3' style='text-align:center;color:#64748b;'>{'لم يتم تعيين مراقبين بعد' if is_ar else 'No proctors assigned yet'}</td></tr>"

        hall_title = format_room_display(
            h["room_code"], h["room_name_ar"] if is_ar else h["room_name_en"]
        )
        bld_title = h["building_name_ar"] if is_ar else h["building_name_en"]
        sections_html.append(
            f"""
            <div{page_break}>
              <div style="margin:12px 0 8px 0;padding:10px 14px;background:#eef2ff;border:1px solid #c7d2fe;border-radius:10px;">
                <div style="font-size:14px;font-weight:700;color:#1e1b4b;">
                  {esc("كشف باب القاعة: " if is_ar else "Exam Hall Door Sheet: ")}{esc(hall_title)}
                </div>
                <div style="font-size:11px;color:#334155;margin-top:4px;">
                  {esc("المبنى: " if is_ar else "Building: ")}{esc(str(bld_title))} &nbsp;|&nbsp;
                  {esc("السعة المتباعدة: " if is_ar else "Spaced Capacity: ")}{h['allocated_capacity']} &nbsp;|&nbsp;
                  {esc("المسكنون: " if is_ar else "Seated: ")}{h['seated_count']}
                </div>
              </div>
              <table class="data-table">
                <thead>
                  <tr>
                    <th>{esc("رقم الجلوس" if is_ar else "Seat No.")}</th>
                    <th>{esc("الرقم الأكاديمي" if is_ar else "Admission No.")}</th>
                    <th>{esc("اسم الطالب" if is_ar else "Student Name")}</th>
                    <th>{esc("الأهلية" if is_ar else "Eligibility")}</th>
                    <th>{esc("التوقيع" if is_ar else "Signature")}</th>
                  </tr>
                </thead>
                <tbody>{seat_trs}</tbody>
              </table>
              <div style="margin-top:14px;font-size:12px;font-weight:700;color:#0f172a;">
                {esc("كشف حضور المراقبين والملاحظين" if is_ar else "Invigilators / Proctors Sign-In Sheet")}
              </div>
              <table class="data-table" style="margin-top:6px;">
                <thead>
                  <tr>
                    <th>{esc("اسم المراقب" if is_ar else "Proctor Name")}</th>
                    <th>{esc("الصفة" if is_ar else "Role")}</th>
                    <th>{esc("توقيع الاستلام والحضور" if is_ar else "Sign-In Signature")}</th>
                  </tr>
                </thead>
                <tbody>{proctor_trs}</tbody>
              </table>
            </div>
            """
        )

    kv: list[tuple[str, str]] = [
        ("الاختبار / Exam", f"{sess['exam_title_ar'] if is_ar else sess['exam_title_en']}"),
        ("المقرر / Course", str(sess["course_code"])),
        ("التاريخ / Date", str(sess["exam_date"])),
        ("الوقت / Window", f"{sess['start_time']} – {sess['end_time']}"),
        ("إجمالي المسكنين / Seated", str(len(seats))),
        ("الحالة / Status", str(sess["status"])),
    ]

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="EXAM_DOOR_ROSTER",
        title_en=f"Exam Hall Door Roster & Proctor Sign-In — {sess['course_code']}",
        title_ar=f"كشف باب قاعة الاختبار وتوقيع المراقبين — {sess['course_code']}",
        locale=locale,
        document_no=f"ROSTER-{sess['course_code']}-{sess['exam_date']}",
        entity_id=str(session_id),
        key_values=kv,
        body_html="".join(sections_html) or "<p>No halls allocated yet.</p>",
        include_signatures=True,
        show_accountant_signature=False,
        record_verification=True,
        created_by=user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="exam-door-roster-{sess["course_code"]}.pdf"',
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )


@timetabling_exams_router.get("/exam-sessions/{session_id}/students/{student_id}/exam-permit.pdf")
async def download_student_exam_permit_pdf(
    session_id: UUID,
    student_id: UUID,
    locale: str = Query(default="ar", pattern="^(ar|en)$"),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_timetable_view),
) -> Response:
    row = (
        await db.execute(
            text(
                """
                SELECT sa.id::text AS seat_id, sa.seat_number, sa.seat_index, sa.eligibility_flag,
                       sa.access_pass_id::text,
                       e.id::text AS session_id, e.term_label, e.exam_title_ar, e.exam_title_en,
                       e.course_code, e.section_code, e.exam_date, e.start_time, e.end_time,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       b.code AS building_code, b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       p.pass_code, p.valid_until AS pass_valid_until
                FROM exam_seat_assignments sa
                JOIN exam_timetable_sessions e ON e.id = sa.exam_session_id
                JOIN students s ON s.id = sa.student_id
                JOIN facility_rooms r ON r.id = sa.room_id
                JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN security_access_passes p ON p.id = sa.access_pass_id
                WHERE sa.exam_session_id = CAST(:esid AS uuid)
                  AND sa.student_id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"esid": str(session_id), "sid": str(student_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Student seat assignment not found for this exam session.")

    # Ensure Phase-P10 pass exists if permit is printed directly
    pass_id = row["access_pass_id"]
    pass_code = row["pass_code"]
    pass_valid_until = row["pass_valid_until"]
    if not pass_id:
        sess_full = (
            await db.execute(
                text("SELECT * FROM exam_timetable_sessions WHERE id = CAST(:esid AS uuid)"),
                {"esid": str(session_id)},
            )
        ).mappings().one()
        await _sync_session_exam_passes(
            db,
            tenant_slug=tenant.slug,
            session_row=dict(sess_full),
            approved_by_user_id=user.user_id,
        )
        await db.commit()
        refreshed = (
            await db.execute(
                text(
                    """
                    SELECT sa.access_pass_id::text, p.pass_code, p.valid_until
                    FROM exam_seat_assignments sa
                    LEFT JOIN security_access_passes p ON p.id = sa.access_pass_id
                    WHERE sa.id = CAST(:seat_id AS uuid)
                    """
                ),
                {"seat_id": row["seat_id"]},
            )
        ).mappings().one()
        pass_id = refreshed["access_pass_id"]
        pass_code = refreshed["pass_code"]
        pass_valid_until = refreshed["valid_until"]

    signed_qr, sig_hint, _ = sign_campus_qr_token(
        tenant_slug=tenant.slug,
        subject_type="STUDENT",
        entity_id=str(pass_id),
        valid_until=pass_valid_until,
    )
    qr_uri = generate_qr_data_uri(signed_qr, box_size=6, border=2)

    is_ar = locale == "ar"
    esc = html.escape
    stu_name = row["student_name_ar"] if is_ar else row["student_name_en"]
    bld_name = row["building_name_ar"] if is_ar else row["building_name_en"]
    hall_name = format_room_display(
        row["room_code"], row["room_name_ar"] if is_ar else row["room_name_en"]
    )
    exam_name = row["exam_title_ar"] if is_ar else row["exam_title_en"]

    kv: list[tuple[str, str]] = [
        ("اسم الطالب / Student", str(stu_name)),
        ("الرقم الأكاديمي / Admission No.", str(row["admission_no"])),
        ("الاختبار / Exam", f"{row['course_code']} — {exam_name}"),
        ("التاريخ والوقت / Date & Time", f"{row['exam_date']} ({_fmt_time(row['start_time'])} – {_fmt_time(row['end_time'])})"),
        ("المبنى / Building", str(bld_name)),
        ("قاعة الاختبار / Exam Hall", hall_name),
        ("رقم الجلوس / Seat Number", str(row["seat_number"])),
        ("حالة الأهلية / Eligibility", humanize_enum_value(row["eligibility_flag"], locale=locale)),
    ]

    qr_pad_side = "padding-left" if is_ar else "padding-right"
    body_html = f"""
    <table role="presentation" style="width:100%;border-collapse:collapse;margin-top:8pt;border:1.5pt solid #3730A3;border-radius:10pt;background:#f8fafc;page-break-inside:avoid;">
      <tr>
        <td style="padding:12pt 14pt;vertical-align:middle;{qr_pad_side}:12pt;">
          <div style="font-size:10.5pt;font-weight:800;color:#3730A3;margin-bottom:5pt;">
            {esc("تصريح دخول قاعة الاختبار الذكي (مرتبط ببوابة التحقق P10)" if is_ar else "Smart Exam Hall Entry Permit (Phase-P10 Gatekeeper Linked)")}
          </div>
          <div style="font-size:9.2pt;color:#1e293b;margin-bottom:6pt;line-height:1.5;">
            <strong>{esc("القاعة المخصصة:" if is_ar else "Assigned Hall:")}</strong> {esc(hall_name)}
            &nbsp;|&nbsp;
            <strong>{esc("رقم الجلوس:" if is_ar else "Seat:")}</strong>
            <bdi dir="ltr" style="font-family:monospace;font-size:10.5pt;color:#3730A3;font-weight:800;unicode-bidi:isolate;">{esc(str(row['seat_number']))}</bdi>
          </div>
          <div style="font-size:8.2pt;color:#475569;line-height:1.55;">
            {esc("يُبرز هذا التصريح عند بوابة قاعة الاختبار لمسح رمز QR والتحقق الآلي من القاعة المخصصة، رقم الجلوس، الإبراء المالي، وعدم الحرمان الأكاديمي (DN)." if is_ar else "Present this permit at the Exam Hall Checkpoint for instant HMAC QR verification of your assigned hall, seat number, financial clearance, and academic standing.")}
          </div>
          <div style="margin-top:8pt;font-family:'DejaVu Sans Mono',monospace;font-size:7.6pt;color:#334155;background:#e2e8f0;padding:4pt 8pt;border-radius:5pt;">
            <bdi dir="ltr" style="unicode-bidi:isolate;">PASS: {esc(str(pass_code or ''))} | SIG: {esc(sig_hint.upper())} | TENANT: {esc(tenant.slug.upper())}</bdi>
          </div>
        </td>
        <td style="width:128pt;padding:10pt;text-align:center;vertical-align:middle;">
          <div style="display:inline-block;background:#ffffff;padding:6pt;border:1pt solid #cbd5e1;border-radius:8pt;">
            <img src="{qr_uri}" alt="Exam Gatekeeper QR" style="width:104pt;height:104pt;display:block;" />
            <div style="font-size:8pt;font-family:'DejaVu Sans Mono',monospace;color:#0f172a;margin-top:3pt;font-weight:700;"><bdi dir="ltr">{esc(str(row['seat_number']))}</bdi></div>
          </div>
        </td>
      </tr>
    </table>
    """

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="EXAM_ENTRY_PERMIT",
        title_en=f"Official Exam Entry Permit — {row['course_code']}",
        title_ar=f"بطاقة دخول قاعة الاختبار ورقم الجلوس — {row['course_code']}",
        locale=locale,
        issued_to=str(stu_name),
        document_no=f"PERMIT-{row['course_code']}-{row['seat_number']}",
        entity_id=str(row["seat_id"]),
        key_values=kv,
        body_html=body_html,
        include_signatures=True,
        show_accountant_signature=False,
        record_verification=True,
        created_by=user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="exam-permit-{row["admission_no"]}-{row["seat_number"]}.pdf"',
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )
