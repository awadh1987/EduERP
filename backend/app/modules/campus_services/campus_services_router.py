"""Phase P13 — Student Transport & Bus Boarding, Barcode Library Lending (Wired to P12 Clearance),
University Dormitory & Room Allocation, and Campus Clinic / Allergy & Incident Alerts.

Router:
  - `campus_services_router` (`/api/v1/campus-services`)

Strict Architectural & Domain Guarantees:
  1. Database-per-Tenant Isolation: All queries operate strictly inside `get_tenant_db`.
  2. Direct Phase-P12 Clearance Integration: Active/lost `library_circulation_loans`,
     unpaid library fines, unreturned dorm keys, and unpaid transport/dorm dues feed
     directly into Phase-P12 clearance probes.
  3. Idempotent Boarding & Barcode Scans: `POST /transport/boarding-scans`,
     `POST /library/loans/checkout`, and `POST /library/loans/return` honor
     `client_event_uuid` / `return_event_uuid` idempotency and reject duplicates/invalid barcodes.
  4. Clinic Privacy & Safety Guardrails: Health profiles (`blood_type`, `allergies_summary`,
     `chronic_conditions`, `emergency_notes`) and `clinic_encounters` are strictly gated
     by `clinic.view` / `clinic.manage` / `SCHOOL_ADMIN` / `NURSE_DOCTOR` and never leak
     into public or non-clinical endpoints.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import normalize_institution_type
from app.core.security import AuthenticatedUser, get_current_user, has_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.pdf_engine import render_branded_pdf

campus_services_router = APIRouter(
    prefix="/api/v1/campus-services",
    tags=["Campus Services: Transport, Library, Dorms & Clinic (P13)"],
)

_ADMIN_ROLES: frozenset[str] = frozenset(
    {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL", "ADMIN", "OWNER", "PLATFORM_SUPER_ADMIN"}
)
_CLINIC_ROLES: frozenset[str] = _ADMIN_ROLES | {"NURSE_DOCTOR"}
_TRANSPORT_ROLES: frozenset[str] = _ADMIN_ROLES | {"TRANSPORT_MANAGER", "TRANSPORT_SUPERVISOR"}
_LIBRARY_ROLES: frozenset[str] = _ADMIN_ROLES | {"LIBRARIAN_STORE", "LIBRARIAN"}
_DORM_ROLES: frozenset[str] = _ADMIN_ROLES | {"TRANSPORT_MANAGER", "REGISTRAR"}

_CODE_RE = re.compile(r"^[A-Za-z0-9_.-]{2,64}$")

DirectionScopeLiteral = Literal["BOTH", "MORNING_ONLY", "AFTERNOON_ONLY", "PICKUP_ONLY", "DROPOFF_ONLY"]
AssignmentStatusLiteral = Literal["ACTIVE", "PAUSED", "ENDED"]
BoardingDirectionLiteral = Literal["BOARD", "ALIGHT", "PICKUP", "DROPOFF"]
BarcodeStatusLiteral = Literal["AVAILABLE", "CHECKED_OUT", "LOST", "DAMAGED"]
GenderPolicyLiteral = Literal["MALE_ONLY", "FEMALE_ONLY", "COED"]
DormRoomStatusLiteral = Literal["OPEN", "FULL", "MAINTENANCE"]
EncounterTypeLiteral = Literal["VISIT", "ALLERGY_ALERT", "FIRST_AID", "MEDICATION_ADMIN"]


# ------------------------------------------------------------------
# Strict RBAC Helpers
# ------------------------------------------------------------------
def _role_set(user: AuthenticatedUser) -> set[str]:
    return {r.upper() for r in (user.roles or [])}


def _can_transport(user: AuthenticatedUser) -> bool:
    if _role_set(user) & _TRANSPORT_ROLES:
        return True
    perms = user.permissions or []
    return has_permission(perms, "transport.manage") or has_permission(perms, "operations.transport")


def _can_library(user: AuthenticatedUser) -> bool:
    if _role_set(user) & _LIBRARY_ROLES:
        return True
    perms = user.permissions or []
    return has_permission(perms, "library.circulation.manage") or has_permission(perms, "library.manage")


def _can_dorms(user: AuthenticatedUser) -> bool:
    if _role_set(user) & _DORM_ROLES:
        return True
    perms = user.permissions or []
    return has_permission(perms, "dorms.manage")


def _can_clinic_view(user: AuthenticatedUser) -> bool:
    if _role_set(user) & _CLINIC_ROLES:
        return True
    perms = user.permissions or []
    return has_permission(perms, "clinic.view") or has_permission(perms, "clinic.manage")


def _can_clinic_manage(user: AuthenticatedUser) -> bool:
    if _role_set(user) & _CLINIC_ROLES:
        return True
    perms = user.permissions or []
    return has_permission(perms, "clinic.manage")


def _require_any_campus_read(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if (
        _can_transport(user)
        or _can_library(user)
        or _can_dorms(user)
        or _can_clinic_view(user)
        or (_role_set(user) & {"REGISTRAR", "ACADEMIC_COORDINATOR", "FINANCE_MANAGER", "ACCOUNTANT"})
    ):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Campus services access permission is required.",
    )


def _require_transport_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _can_transport(user):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'transport.manage' is required.",
    )


def _require_library_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _can_library(user):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'library.circulation.manage' is required.",
    )


def _require_dorms_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _can_dorms(user):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'dorms.manage' is required.",
    )


def _require_clinic_view(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _can_clinic_view(user):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "CLINIC_PHI_FORBIDDEN",
            "message_ar": "السجلات الصحية والحساسية محمية بصلاحية العيادة (clinic.view / clinic.manage / NURSE_DOCTOR).",
            "message_en": "Clinical health profiles and encounters require 'clinic.view', 'clinic.manage', SCHOOL_ADMIN, or NURSE_DOCTOR.",
        },
    )


def _require_clinic_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _can_clinic_manage(user):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "CLINIC_PHI_MANAGE_FORBIDDEN",
            "message_ar": "يتطلب تعديل الملف الصحي وتسجيل الزيارات صلاحية clinic.manage أو NURSE_DOCTOR.",
            "message_en": "Modifying health profiles and recording clinic encounters requires 'clinic.manage', SCHOOL_ADMIN, or NURSE_DOCTOR.",
        },
    )


# ------------------------------------------------------------------
# Sector-Adaptive Metadata
# ------------------------------------------------------------------
def _sector_campus_services_meta(tenant: TenantContext) -> dict[str, Any]:
    inst = normalize_institution_type(tenant.institution_type or "K12_SCHOOL")
    mods = tenant.enabled_modules if isinstance(tenant.enabled_modules, dict) else {}
    explicit_dorms = mods.get("dorms") if "dorms" in mods else mods.get("hostel")

    if inst == "COLLEGE_UNIVERSITY":
        show_dorms = True if explicit_dorms is None else bool(explicit_dorms)
        return {
            "institution_type": inst,
            "show_dorms": show_dorms,
            "hub_title_ar": "الخدمات الجامعية: النقل والمكتبة والسكن والعيادة",
            "hub_title_en": "University Campus Services: Shuttle, Library, Dorms & Clinic",
            "transport_label_ar": "النقل والحافلات الجامعية",
            "transport_label_en": "University Bus & Shuttle Boarding",
            "library_label_ar": "المكتبة الجامعية والباركود",
            "library_label_en": "University Barcode Library",
            "dorms_label_ar": "السكن الجامعي وتسكين الغرف",
            "dorms_label_en": "University Dorms & Room Allocation",
            "clinic_label_ar": "العيادة الجامعية والحساسية",
            "clinic_label_en": "Campus Clinic & Allergy Alerts",
        }
    if inst == "KINDERGARTEN_NURSERY":
        show_dorms = bool(explicit_dorms) if explicit_dorms is not None else False
        return {
            "institution_type": inst,
            "show_dorms": show_dorms,
            "hub_title_ar": "خدمات الروضة: النقل الآمن ومكتبة القصص والعيادة",
            "hub_title_en": "Nursery Services: Safe Escort Bus, Storybooks & Clinic",
            "transport_label_ar": "النقل الآمن ومرافقة الحافلة",
            "transport_label_en": "Safe Bus Escort & Boarding",
            "library_label_ar": "مكتبة القصص والكتب المصورة",
            "library_label_en": "Story & Picture Book Library",
            "dorms_label_ar": "السكن الطلابي",
            "dorms_label_en": "Dormitories",
            "clinic_label_ar": "عيادة الروضة وتنبيهات الحساسية",
            "clinic_label_en": "Nursery Clinic & Allergy Alerts",
        }
    if inst == "TRAINING_INSTITUTE":
        show_dorms = bool(explicit_dorms) if explicit_dorms is not None else False
        return {
            "institution_type": inst,
            "show_dorms": show_dorms,
            "hub_title_ar": "خدمات المعهد: النقل والمراجع والإسعافات الأولية",
            "hub_title_en": "Institute Services: Shuttle Passes, Reference Library & First-Aid",
            "transport_label_ar": "خطوط النقل وتصاريح المتدربين",
            "transport_label_en": "Shuttle & Route Passes",
            "library_label_ar": "مكتبة المراجع والباركود",
            "library_label_en": "Reference Barcode Library",
            "dorms_label_ar": "السكن الطلابي",
            "dorms_label_en": "Dormitories",
            "clinic_label_ar": "سجل الإسعافات الأولية والعيادة",
            "clinic_label_en": "First-Aid & Clinic Log",
        }
    show_dorms = bool(explicit_dorms) if explicit_dorms is not None else False
    return {
        "institution_type": inst,
        "show_dorms": show_dorms,
        "hub_title_ar": "الخدمات المدرسية: النقل والمكتبة والعيادة",
        "hub_title_en": "School Services: Bus Boarding, Barcode Library & Clinic",
        "transport_label_ar": "النقل المدرسي وصعود الحافلات",
        "transport_label_en": "School Bus & Boarding Scans",
        "library_label_ar": "المكتبة المدرسية والباركود",
        "library_label_en": "School Barcode Library",
        "dorms_label_ar": "السكن الطلابي",
        "dorms_label_en": "Dormitories",
        "clinic_label_ar": "العيادة المدرسية وتنبيهات الحساسية",
        "clinic_label_en": "School Clinic & Allergy Alerts",
    }


async def _default_campus_id(db: AsyncSession) -> str | None:
    return (
        await db.execute(
            text("SELECT id::text FROM campuses ORDER BY is_active DESC, created_at ASC LIMIT 1")
        )
    ).scalar_one_or_none()


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class TransportRouteCreateIn(BaseModel):
    route_code: str = Field(min_length=2, max_length=48)
    name_ar: str = Field(min_length=2, max_length=150)
    name_en: str = Field(min_length=2, max_length=150)
    vehicle_plate: str | None = Field(default=None, max_length=48)
    driver_name: str | None = Field(default=None, max_length=150)
    driver_phone: str | None = Field(default=None, max_length=50)
    capacity: int = Field(default=30, ge=1, le=200)
    monthly_fee: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    stops: list[str] = Field(default_factory=list)
    is_active: bool = True


class TransportRoutePatchIn(BaseModel):
    name_ar: str | None = Field(default=None, min_length=2, max_length=150)
    name_en: str | None = Field(default=None, min_length=2, max_length=150)
    vehicle_plate: str | None = Field(default=None, max_length=48)
    driver_name: str | None = Field(default=None, max_length=150)
    driver_phone: str | None = Field(default=None, max_length=50)
    capacity: int | None = Field(default=None, ge=1, le=200)
    monthly_fee: Decimal | None = Field(default=None, ge=Decimal("0"))
    stops: list[str] | None = None
    is_active: bool | None = None


class TransportAssignmentCreateIn(BaseModel):
    route_id: UUID
    student_id: UUID
    pickup_stop: str | None = Field(default=None, max_length=160)
    dropoff_stop: str | None = Field(default=None, max_length=160)
    direction_scope: DirectionScopeLiteral = "BOTH"
    balance_due: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    status: AssignmentStatusLiteral = "ACTIVE"


class TransportAssignmentPatchIn(BaseModel):
    pickup_stop: str | None = Field(default=None, max_length=160)
    dropoff_stop: str | None = Field(default=None, max_length=160)
    direction_scope: DirectionScopeLiteral | None = None
    balance_due: Decimal | None = Field(default=None, ge=Decimal("0"))
    status: AssignmentStatusLiteral | None = None


class BoardingScanCreateIn(BaseModel):
    route_id: UUID
    student_id: UUID
    direction: BoardingDirectionLiteral = "BOARD"
    stop_name: str | None = Field(default=None, max_length=160)
    scan_method: Literal["QR_SCAN", "RFID", "MANUAL"] = "QR_SCAN"
    client_event_uuid: str | None = Field(default=None, min_length=4, max_length=128)


class LibraryBarcodeCreateIn(BaseModel):
    item_id: UUID | None = None
    barcode: str = Field(min_length=2, max_length=96)
    title_ar: str = Field(min_length=2, max_length=240)
    title_en: str = Field(min_length=2, max_length=240)
    call_number: str | None = Field(default=None, max_length=80)
    status: BarcodeStatusLiteral = "AVAILABLE"


class LibraryBarcodePatchIn(BaseModel):
    title_ar: str | None = Field(default=None, min_length=2, max_length=240)
    title_en: str | None = Field(default=None, min_length=2, max_length=240)
    call_number: str | None = Field(default=None, max_length=80)
    status: BarcodeStatusLiteral | None = None


class LibraryCheckoutIn(BaseModel):
    barcode: str | None = Field(default=None, max_length=96)
    barcode_id: UUID | None = None
    student_id: UUID
    due_days: int = Field(default=14, ge=1, le=365)
    due_at: datetime | None = None
    client_event_uuid: str | None = Field(default=None, min_length=4, max_length=128)
    notes: str | None = Field(default=None, max_length=1000)


class LibraryReturnIn(BaseModel):
    loan_id: UUID | None = None
    barcode: str | None = Field(default=None, max_length=96)
    fine_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    settle_fine: bool = False
    mark_lost: bool = False
    client_event_uuid: str | None = Field(default=None, min_length=4, max_length=128)
    notes: str | None = Field(default=None, max_length=1000)


class DormRoomCreateIn(BaseModel):
    building_id: UUID | None = None
    room_code: str = Field(min_length=2, max_length=64)
    name_ar: str | None = Field(default=None, max_length=160)
    name_en: str | None = Field(default=None, max_length=160)
    gender_policy: GenderPolicyLiteral = "MALE_ONLY"
    bed_capacity: int = Field(default=2, ge=1, le=20)
    term_fee: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    status: DormRoomStatusLiteral = "OPEN"


class DormRoomPatchIn(BaseModel):
    building_id: UUID | None = None
    name_ar: str | None = Field(default=None, max_length=160)
    name_en: str | None = Field(default=None, max_length=160)
    gender_policy: GenderPolicyLiteral | None = None
    bed_capacity: int | None = Field(default=None, ge=1, le=20)
    term_fee: Decimal | None = Field(default=None, ge=Decimal("0"))
    status: DormRoomStatusLiteral | None = None


class DormAllocationCreateIn(BaseModel):
    dorm_room_id: UUID
    student_id: UUID
    bed_label: str = Field(min_length=1, max_length=48)
    key_issued: bool = True
    fee_due: Decimal | None = Field(default=None, ge=Decimal("0"))
    fee_paid: bool = False
    notes: str | None = Field(default=None, max_length=1000)


class DormCheckoutIn(BaseModel):
    key_returned: bool = True
    fee_paid: bool | None = None
    notes: str | None = Field(default=None, max_length=1000)


class HealthProfileUpsertIn(BaseModel):
    blood_type: str | None = Field(default=None, max_length=16)
    allergies_summary: str | None = Field(default=None, max_length=2000)
    severe_allergy_flag: bool = False
    chronic_conditions: str | None = Field(default=None, max_length=2000)
    emergency_notes: str | None = Field(default=None, max_length=2000)
    emergency_contact_phone: str | None = Field(default=None, max_length=50)


class ClinicEncounterCreateIn(BaseModel):
    student_id: UUID
    encounter_type: EncounterTypeLiteral = "VISIT"
    chief_complaint: str = Field(min_length=2, max_length=2000)
    treatment_notes: str | None = Field(default=None, max_length=2000)
    referral_required: bool = False
    parent_notified: bool = False


# ------------------------------------------------------------------
# 1. Overview & Sector-Adaptive Capabilities
# ------------------------------------------------------------------
@campus_services_router.get("/overview")
async def get_campus_services_overview(
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_any_campus_read),
) -> dict[str, Any]:
    can_clinic = _can_clinic_view(user)
    sector = _sector_campus_services_meta(tenant)

    kpis_row = (
        await db.execute(
            text(
                """
                SELECT
                    (SELECT COUNT(*)::int FROM transport_routes WHERE is_active = TRUE) AS active_routes,
                    (SELECT COUNT(*)::int FROM transport_assignments WHERE status = 'ACTIVE') AS active_transport_riders,
                    (SELECT COUNT(*)::int FROM transport_boarding_logs WHERE scanned_at >= NOW() - INTERVAL '24 hours') AS boarding_scans_24h,
                    (SELECT COUNT(*)::int FROM library_barcodes) AS total_barcodes,
                    (SELECT COUNT(*)::int FROM library_barcodes WHERE status = 'CHECKED_OUT') AS checked_out_barcodes,
                    (SELECT COUNT(*)::int FROM library_circulation_loans WHERE status IN ('ACTIVE', 'OVERDUE', 'LOST')) AS open_circulation_loans,
                    (SELECT COUNT(*)::int FROM dorm_rooms WHERE status <> 'MAINTENANCE') AS open_dorm_rooms,
                    (SELECT COALESCE(SUM(occupied_beds), 0)::int FROM dorm_rooms) AS occupied_dorm_beds,
                    (SELECT COALESCE(SUM(bed_capacity), 0)::int FROM dorm_rooms WHERE status <> 'MAINTENANCE') AS total_dorm_beds
                """
            )
        )
    ).mappings().one()

    kpis = dict(kpis_row)
    if can_clinic:
        clinic_kpis = (
            await db.execute(
                text(
                    """
                    SELECT
                        (SELECT COUNT(*)::int FROM student_health_profiles) AS health_profiles_count,
                        (SELECT COUNT(*)::int FROM student_health_profiles WHERE severe_allergy_flag = TRUE) AS severe_allergy_alerts_count,
                        (SELECT COUNT(*)::int FROM clinic_encounters WHERE recorded_at >= NOW() - INTERVAL '30 days') AS clinic_encounters_30d
                    """
                )
            )
        ).mappings().one()
        kpis.update(dict(clinic_kpis))
    else:
        # Strict clinic privacy guardrail: never expose clinical counts to non-clinical users
        kpis.update(
            {
                "health_profiles_count": None,
                "severe_allergy_alerts_count": None,
                "clinic_encounters_30d": None,
            }
        )

    if can_clinic:
        students = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS id, s.admission_no, s.full_name_ar, s.full_name_en,
                           s.gender, s.status,
                           COALESCE(hp.severe_allergy_flag, FALSE) AS has_severe_allergy_badge
                    FROM students s
                    LEFT JOIN student_health_profiles hp ON hp.student_id = s.id
                    ORDER BY s.created_at DESC
                    LIMIT 250
                    """
                )
            )
        ).mappings().all()
    else:
        students = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, admission_no, full_name_ar, full_name_en, gender, status
                    FROM students
                    ORDER BY created_at DESC
                    LIMIT 250
                    """
                )
            )
        ).mappings().all()

    buildings = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, code, name_ar, name_en
                FROM facility_buildings
                ORDER BY code ASC
                LIMIT 100
                """
            )
        )
    ).mappings().all()

    return {
        "sector": sector,
        "tenant_slug": tenant.slug,
        "capabilities": {
            "can_manage_transport": _can_transport(user),
            "can_manage_library": _can_library(user),
            "can_manage_dorms": _can_dorms(user),
            "can_view_clinic": can_clinic,
            "can_manage_clinic": _can_clinic_manage(user),
        },
        "kpis": kpis,
        "students": [dict(s) for s in students],
        "buildings": [dict(b) for b in buildings],
    }


# ------------------------------------------------------------------
# 2. Transport Routes, Student Assignments, Idempotent Boarding & PDF
# ------------------------------------------------------------------
@campus_services_router.get("/transport/routes")
async def list_transport_routes(
    include_inactive: bool = Query(default=True),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_any_campus_read),
) -> dict[str, Any]:
    where_sql = "" if include_inactive else "WHERE r.is_active = TRUE"
    rows = (
        await db.execute(
            text(
                f"""
                SELECT r.id::text AS id, r.route_code, r.name_ar, r.name_en,
                       r.vehicle_plate, r.driver_name, r.driver_phone,
                       COALESCE(r.capacity, r.seat_capacity) AS capacity,
                       r.monthly_fee::float AS monthly_fee,
                       r.stops_json, r.is_active,
                       (SELECT COUNT(*)::int FROM transport_assignments a
                        WHERE a.route_id = r.id AND a.status = 'ACTIVE') AS active_riders_count,
                       (SELECT COUNT(*)::int FROM transport_boarding_logs bl
                        WHERE bl.route_id = r.id AND bl.scanned_at >= NOW() - INTERVAL '24 hours') AS scans_24h
                FROM transport_routes r
                {where_sql}
                ORDER BY r.is_active DESC, r.route_code ASC
                """
            )
        )
    ).mappings().all()
    return {"items": [dict(r) for r in rows]}


@campus_services_router.post("/transport/routes", status_code=status.HTTP_201_CREATED)
async def create_transport_route(
    payload: TransportRouteCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_transport_manage),
) -> dict[str, Any]:
    code = payload.route_code.strip().upper()
    if not _CODE_RE.match(code):
        raise HTTPException(status_code=422, detail="Invalid route_code format.")
    cid = await _default_campus_id(db)
    stops_clean = [s.strip() for s in payload.stops if s and s.strip()]
    try:
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO transport_routes (
                        campus_id, route_code, name_ar, name_en, vehicle_plate,
                        driver_name, driver_phone, seat_capacity, capacity,
                        monthly_fee, stops_json, is_active
                    )
                    VALUES (
                        CAST(:cid AS uuid), :code, :ar, :en, :plate,
                        :dname, :dphone, :cap, :cap,
                        :fee, CAST(:stops AS jsonb), :active
                    )
                    RETURNING id::text AS id, route_code, name_ar, name_en,
                              vehicle_plate, driver_name, driver_phone,
                              capacity, monthly_fee::float AS monthly_fee,
                              stops_json, is_active
                    """
                ),
                {
                    "cid": cid,
                    "code": code,
                    "ar": payload.name_ar.strip(),
                    "en": payload.name_en.strip(),
                    "plate": payload.vehicle_plate.strip() if payload.vehicle_plate else None,
                    "dname": payload.driver_name.strip() if payload.driver_name else None,
                    "dphone": payload.driver_phone.strip() if payload.driver_phone else None,
                    "cap": payload.capacity,
                    "fee": payload.monthly_fee,
                    "stops": json.dumps(stops_clean, ensure_ascii=False),
                    "active": payload.is_active,
                },
            )
        ).mappings().one()
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "DUPLICATE_ROUTE_CODE", "message_en": f"Route '{code}' already exists."},
        ) from exc
    return dict(row)


@campus_services_router.patch("/transport/routes/{route_id}")
async def patch_transport_route(
    route_id: UUID,
    payload: TransportRoutePatchIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_transport_manage),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"rid": str(route_id)}
    for k in ("name_ar", "name_en", "vehicle_plate", "driver_name", "driver_phone"):
        if k in data:
            sets.append(f"{k} = :{k}")
            params[k] = data[k].strip() if isinstance(data[k], str) and data[k].strip() else None
    if "capacity" in data and data["capacity"] is not None:
        sets.append("capacity = :cap")
        sets.append("seat_capacity = :cap")
        params["cap"] = data["capacity"]
    if "monthly_fee" in data and data["monthly_fee"] is not None:
        sets.append("monthly_fee = :fee")
        params["fee"] = data["monthly_fee"]
    if "stops" in data and data["stops"] is not None:
        sets.append("stops_json = CAST(:stops AS jsonb)")
        params["stops"] = json.dumps([s.strip() for s in data["stops"] if s.strip()], ensure_ascii=False)
    if "is_active" in data and data["is_active"] is not None:
        sets.append("is_active = :active")
        params["active"] = data["is_active"]

    row = (
        await db.execute(
            text(
                f"""
                UPDATE transport_routes
                SET {", ".join(sets)}
                WHERE id = CAST(:rid AS uuid)
                RETURNING id::text AS id, route_code, name_ar, name_en,
                          vehicle_plate, driver_name, driver_phone,
                          capacity, monthly_fee::float AS monthly_fee,
                          stops_json, is_active
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Transport route not found.")
    await db.commit()
    return dict(row)


@campus_services_router.get("/transport/assignments")
async def list_transport_assignments(
    route_id: UUID | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_any_campus_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if route_id:
        conds.append("a.route_id = CAST(:rid AS uuid)")
        params["rid"] = str(route_id)
    if student_id:
        conds.append("a.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)
    if status_filter and status_filter.upper() != "ALL":
        conds.append("a.status = :st")
        params["st"] = status_filter.upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT a.id::text AS id, a.route_id::text AS route_id, a.student_id::text AS student_id,
                       a.pickup_stop, a.dropoff_stop, a.direction_scope,
                       a.balance_due::float AS balance_due, a.status, a.created_at,
                       r.route_code, r.name_ar AS route_name_ar, r.name_en AS route_name_en,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en
                FROM transport_assignments a
                JOIN transport_routes r ON r.id = a.route_id
                JOIN students s ON s.id = a.student_id
                WHERE {" AND ".join(conds)}
                ORDER BY a.created_at DESC
                LIMIT 250
                """
            ),
            params,
        )
    ).mappings().all()
    return {
        "items": [
            {**dict(r), "created_at": r["created_at"].isoformat() if r["created_at"] else None}
            for r in rows
        ]
    }


@campus_services_router.post("/transport/assignments", status_code=status.HTTP_201_CREATED)
async def create_transport_assignment(
    payload: TransportAssignmentCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_transport_manage),
) -> dict[str, Any]:
    route = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, route_code, COALESCE(capacity, seat_capacity) AS capacity, is_active
                FROM transport_routes
                WHERE id = CAST(:rid AS uuid)
                FOR UPDATE
                """
            ),
            {"rid": str(payload.route_id)},
        )
    ).mappings().first()
    if not route:
        raise HTTPException(status_code=404, detail="Transport route not found.")
    if not route["is_active"]:
        raise HTTPException(status_code=409, detail={"code": "ROUTE_INACTIVE", "message_en": "Transport route is inactive."})

    student_exists = (
        await db.execute(text("SELECT 1 FROM students WHERE id = CAST(:sid AS uuid)"), {"sid": str(payload.student_id)})
    ).scalar_one_or_none()
    if not student_exists:
        raise HTTPException(status_code=404, detail="Student not found.")

    if payload.status == "ACTIVE":
        active_cnt = (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*)::int FROM transport_assignments
                    WHERE route_id = CAST(:rid AS uuid)
                      AND status = 'ACTIVE'
                      AND student_id <> CAST(:sid AS uuid)
                    """
                ),
                {"rid": str(payload.route_id), "sid": str(payload.student_id)},
            )
        ).scalar_one()
        if int(active_cnt or 0) >= int(route["capacity"]):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "TRANSPORT_ROUTE_FULL",
                    "capacity": int(route["capacity"]),
                    "message_ar": f"الحافلة '{route['route_code']}' ممتلئة بالكامل ({route['capacity']} مقعداً).",
                    "message_en": f"Transport route '{route['route_code']}' is at full capacity ({route['capacity']}).",
                },
            )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO transport_assignments (
                    route_id, student_id, pickup_stop, dropoff_stop,
                    direction_scope, balance_due, status
                )
                VALUES (
                    CAST(:rid AS uuid), CAST(:sid AS uuid), :pstop, :dstop,
                    :dscope, :bal, :st
                )
                ON CONFLICT (route_id, student_id) DO UPDATE
                SET pickup_stop = EXCLUDED.pickup_stop,
                    dropoff_stop = EXCLUDED.dropoff_stop,
                    direction_scope = EXCLUDED.direction_scope,
                    balance_due = EXCLUDED.balance_due,
                    status = EXCLUDED.status,
                    updated_at = NOW()
                RETURNING id::text AS id, route_id::text AS route_id, student_id::text AS student_id,
                          pickup_stop, dropoff_stop, direction_scope,
                          balance_due::float AS balance_due, status
                """
            ),
            {
                "rid": str(payload.route_id),
                "sid": str(payload.student_id),
                "pstop": payload.pickup_stop.strip() if payload.pickup_stop else None,
                "dstop": payload.dropoff_stop.strip() if payload.dropoff_stop else None,
                "dscope": payload.direction_scope,
                "bal": payload.balance_due,
                "st": payload.status,
            },
        )
    ).mappings().one()
    await db.commit()
    return dict(row)


@campus_services_router.patch("/transport/assignments/{assignment_id}")
async def patch_transport_assignment(
    assignment_id: UUID,
    payload: TransportAssignmentPatchIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_transport_manage),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"aid": str(assignment_id)}
    for k in ("pickup_stop", "dropoff_stop", "direction_scope", "status"):
        if k in data and data[k] is not None:
            sets.append(f"{k} = :{k}")
            params[k] = data[k].strip() if isinstance(data[k], str) else data[k]
    if "balance_due" in data and data["balance_due"] is not None:
        sets.append("balance_due = :bal")
        params["bal"] = data["balance_due"]

    row = (
        await db.execute(
            text(
                f"""
                UPDATE transport_assignments
                SET {", ".join(sets)}
                WHERE id = CAST(:aid AS uuid)
                RETURNING id::text AS id, route_id::text AS route_id, student_id::text AS student_id,
                          pickup_stop, dropoff_stop, direction_scope,
                          balance_due::float AS balance_due, status
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Transport assignment not found.")
    from app.modules.clearance_release.clearance_release_router import (
        sync_open_clearance_holds_for_student,
    )
    await sync_open_clearance_holds_for_student(db, row["student_id"], actor_user_id=_user.user_id)
    await db.commit()
    return dict(row)


@campus_services_router.get("/transport/boarding-logs")
async def list_transport_boarding_logs(
    route_id: UUID | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_any_campus_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {"lim": limit}
    if route_id:
        conds.append("bl.route_id = CAST(:rid AS uuid)")
        params["rid"] = str(route_id)
    if student_id:
        conds.append("bl.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT bl.id::text AS id, bl.route_id::text AS route_id, bl.student_id::text AS student_id,
                       bl.direction, bl.stop_name, bl.scan_method, bl.client_event_uuid,
                       COALESCE(bl.scanned_at, bl.boarded_at) AS scanned_at,
                       r.route_code, r.name_ar AS route_name_ar, r.name_en AS route_name_en,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en
                FROM transport_boarding_logs bl
                JOIN transport_routes r ON r.id = bl.route_id
                JOIN students s ON s.id = bl.student_id
                WHERE {" AND ".join(conds)}
                ORDER BY COALESCE(bl.scanned_at, bl.boarded_at) DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()
    return {
        "items": [
            {**dict(r), "scanned_at": r["scanned_at"].isoformat() if r["scanned_at"] else None}
            for r in rows
        ]
    }


@campus_services_router.post("/transport/boarding-scans", status_code=status.HTTP_201_CREATED)
async def record_transport_boarding_scan(
    payload: BoardingScanCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_transport_manage),
):
    event_uuid = (payload.client_event_uuid or "").strip() or f"bus-{uuid4().hex}"

    # Idempotent replay check on client_event_uuid
    existing = (
        await db.execute(
            text(
                """
                SELECT bl.id::text AS id, bl.route_id::text AS route_id, bl.student_id::text AS student_id,
                       bl.direction, bl.stop_name, bl.scan_method, bl.client_event_uuid,
                       COALESCE(bl.scanned_at, bl.boarded_at) AS scanned_at,
                       r.route_code, s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en
                FROM transport_boarding_logs bl
                JOIN transport_routes r ON r.id = bl.route_id
                JOIN students s ON s.id = bl.student_id
                WHERE bl.client_event_uuid = :euuid
                LIMIT 1
                """
            ),
            {"euuid": event_uuid},
        )
    ).mappings().first()
    if existing:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                **dict(existing),
                "scanned_at": existing["scanned_at"].isoformat() if existing["scanned_at"] else None,
                "idempotent_replay": True,
            },
        )

    route = (
        await db.execute(
            text("SELECT id::text AS id, route_code FROM transport_routes WHERE id = CAST(:rid AS uuid)"),
            {"rid": str(payload.route_id)},
        )
    ).mappings().first()
    if not route:
        raise HTTPException(status_code=404, detail="Transport route not found.")

    student = (
        await db.execute(
            text("SELECT id::text AS id, admission_no, full_name_ar, full_name_en FROM students WHERE id = CAST(:sid AS uuid)"),
            {"sid": str(payload.student_id)},
        )
    ).mappings().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO transport_boarding_logs (
                    route_id, student_id, direction, stop_name, scan_method,
                    client_event_uuid, scanned_by_user_id, recorded_by, scanned_at, boarded_at
                )
                VALUES (
                    CAST(:rid AS uuid), CAST(:sid AS uuid), :dir, :stop, :method,
                    :euuid, CAST(:uid AS uuid), CAST(:uid AS uuid), NOW(), NOW()
                )
                RETURNING id::text AS id, route_id::text AS route_id, student_id::text AS student_id,
                          direction, stop_name, scan_method, client_event_uuid, scanned_at
                """
            ),
            {
                "rid": str(payload.route_id),
                "sid": str(payload.student_id),
                "dir": payload.direction,
                "stop": payload.stop_name.strip() if payload.stop_name else None,
                "method": payload.scan_method,
                "euuid": event_uuid,
                "uid": user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "scanned_at": row["scanned_at"].isoformat() if row["scanned_at"] else None,
        "route_code": route["route_code"],
        "admission_no": student["admission_no"],
        "student_name_ar": student["full_name_ar"],
        "student_name_en": student["full_name_en"],
        "idempotent_replay": False,
    }


@campus_services_router.get("/transport/routes/{route_id}/manifest.pdf")
async def download_transport_route_manifest_pdf(
    route_id: UUID,
    request: Request,
    locale: str | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_any_campus_read),
) -> Response:
    route = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, route_code, name_ar, name_en,
                       vehicle_plate, driver_name, driver_phone,
                       COALESCE(capacity, seat_capacity) AS capacity,
                       monthly_fee::float AS monthly_fee, stops_json, is_active
                FROM transport_routes
                WHERE id = CAST(:rid AS uuid)
                LIMIT 1
                """
            ),
            {"rid": str(route_id)},
        )
    ).mappings().first()
    if not route:
        raise HTTPException(status_code=404, detail="Transport route not found.")

    riders = (
        await db.execute(
            text(
                """
                SELECT s.admission_no, s.full_name_ar, s.full_name_en,
                       a.pickup_stop, a.dropoff_stop, a.direction_scope, a.status
                FROM transport_assignments a
                JOIN students s ON s.id = a.student_id
                WHERE a.route_id = CAST(:rid AS uuid)
                  AND a.status = 'ACTIVE'
                ORDER BY s.full_name_ar ASC
                """
            ),
            {"rid": str(route_id)},
        )
    ).mappings().all()

    eff_locale = (locale or getattr(request.state, "locale", None) or tenant.default_locale or "ar").lower()
    is_ar = eff_locale.startswith("ar")
    stops = route["stops_json"] if isinstance(route["stops_json"], list) else []
    stops_str = " ← ".join(str(x) for x in stops) if stops else ("—" if is_ar else "N/A")

    key_values = [
        ("رمز الخط / Route Code", str(route["route_code"])),
        ("اسم الخط / Route Name", str(route["name_ar"] if is_ar else route["name_en"])),
        ("لوحة المركبة / Vehicle Plate", str(route["vehicle_plate"] or "—")),
        ("السائق / Driver", f"{route['driver_name'] or '—'} ({route['driver_phone'] or '—'})"),
        ("السعة / Capacity", f"{len(riders)} / {route['capacity']}"),
        ("المحطات / Stops", stops_str),
    ]
    cols = (
        ["#", "رقم القيد", "اسم الطالب", "محطة الصعود", "محطة النزول", "النطاق"]
        if is_ar
        else ["#", "Admission No", "Student Name", "Pickup Stop", "Dropoff Stop", "Scope"]
    )
    rows_data = [
        [
            idx + 1,
            r["admission_no"],
            r["full_name_ar"] if is_ar else r["full_name_en"],
            r["pickup_stop"] or "—",
            r["dropoff_stop"] or "—",
            r["direction_scope"],
        ]
        for idx, r in enumerate(riders)
    ]

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="TRANSPORT_MANIFEST",
        title_ar=f"كشف ركاب الحافلة — {route['name_ar']} ({route['route_code']})",
        title_en=f"Bus Route Passenger Manifest — {route['name_en']} ({route['route_code']})",
        subtitle_ar="كشف الصعود والنزول المعتمد لمشرفي النقل المدرسي والجامعي",
        subtitle_en="Official Boarding & Alighting Roster for Transport Supervisors",
        document_no=f"BUS-{route['route_code']}",
        key_values=key_values,
        summary_cards=[
            {"label": "الركاب النشطون" if is_ar else "Active Riders", "value": str(len(riders))},
            {"label": "السعة القصوى" if is_ar else "Seat Capacity", "value": str(route["capacity"])},
            {"label": "الاشتراك الشهري" if is_ar else "Monthly Fee", "value": f"{route['monthly_fee']:,.2f}"},
        ],
        table_columns=cols,
        table_rows=rows_data,
        locale="ar" if is_ar else "en",
        entity_id=route["id"],
        created_by=user.user_id,
        show_accountant_signature=False,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="transport_manifest_{route["route_code"]}.pdf"',
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )


# ------------------------------------------------------------------
# 3. Barcode Library Registry & Idempotent Circulation (Wired to P12)
# ------------------------------------------------------------------
@campus_services_router.get("/library/barcodes")
async def list_library_barcodes(
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_any_campus_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if status_filter and status_filter.upper() != "ALL":
        conds.append("b.status = :st")
        params["st"] = status_filter.upper()
    if search and search.strip():
        conds.append("(b.barcode ILIKE :q OR b.title_ar ILIKE :q OR b.title_en ILIKE :q OR COALESCE(b.call_number, '') ILIKE :q)")
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT b.id::text AS id, b.item_id::text AS item_id, b.barcode,
                       b.title_ar, b.title_en, b.call_number, b.status,
                       active_loan.id::text AS active_loan_id,
                       active_loan.student_id::text AS active_student_id,
                       active_loan.due_at AS active_due_at,
                       st.full_name_ar AS borrower_name_ar,
                       st.full_name_en AS borrower_name_en,
                       st.admission_no AS borrower_admission_no
                FROM library_barcodes b
                LEFT JOIN LATERAL (
                    SELECT id, student_id, due_at
                    FROM library_circulation_loans
                    WHERE barcode_id = b.id AND status IN ('ACTIVE', 'OVERDUE')
                    ORDER BY checked_out_at DESC
                    LIMIT 1
                ) active_loan ON TRUE
                LEFT JOIN students st ON st.id = active_loan.student_id
                WHERE {" AND ".join(conds)}
                ORDER BY b.created_at DESC
                LIMIT 250
                """
            ),
            params,
        )
    ).mappings().all()
    return {
        "items": [
            {
                **dict(r),
                "active_due_at": r["active_due_at"].isoformat() if r["active_due_at"] else None,
            }
            for r in rows
        ]
    }


@campus_services_router.post("/library/barcodes", status_code=status.HTTP_201_CREATED)
async def create_library_barcode(
    payload: LibraryBarcodeCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_library_manage),
) -> dict[str, Any]:
    bc = payload.barcode.strip().upper()
    try:
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO library_barcodes (item_id, barcode, title_ar, title_en, call_number, status)
                    VALUES (CAST(:iid AS uuid), :bc, :ar, :en, :cno, :st)
                    RETURNING id::text AS id, item_id::text AS item_id, barcode,
                              title_ar, title_en, call_number, status
                    """
                ),
                {
                    "iid": str(payload.item_id) if payload.item_id else None,
                    "bc": bc,
                    "ar": payload.title_ar.strip(),
                    "en": payload.title_en.strip(),
                    "cno": payload.call_number.strip() if payload.call_number else None,
                    "st": payload.status,
                },
            )
        ).mappings().one()
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DUPLICATE_BARCODE",
                "message_ar": f"الباركود '{bc}' مسجل مسبقاً في المكتبة.",
                "message_en": f"Barcode '{bc}' is already registered.",
            },
        ) from exc
    return dict(row)


@campus_services_router.patch("/library/barcodes/{barcode_id}")
async def patch_library_barcode(
    barcode_id: UUID,
    payload: LibraryBarcodePatchIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_library_manage),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"bid": str(barcode_id)}
    for k in ("title_ar", "title_en", "call_number", "status"):
        if k in data and data[k] is not None:
            sets.append(f"{k} = :{k}")
            params[k] = data[k].strip() if isinstance(data[k], str) else data[k]
    row = (
        await db.execute(
            text(
                f"""
                UPDATE library_barcodes
                SET {", ".join(sets)}
                WHERE id = CAST(:bid AS uuid)
                RETURNING id::text AS id, item_id::text AS item_id, barcode,
                          title_ar, title_en, call_number, status
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Library barcode not found.")
    await db.commit()
    return dict(row)


@campus_services_router.get("/library/loans")
async def list_library_circulation_loans(
    student_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_any_campus_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if student_id:
        conds.append("l.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)
    if status_filter and status_filter.upper() != "ALL":
        conds.append("l.status = :st")
        params["st"] = status_filter.upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT l.id::text AS id, l.barcode_id::text AS barcode_id, l.student_id::text AS student_id,
                       l.client_event_uuid, l.return_event_uuid,
                       l.checked_out_at, l.due_at, l.returned_at,
                       l.fine_amount::float AS fine_amount, l.fine_paid, l.status, l.notes,
                       b.barcode, b.title_ar, b.title_en, b.call_number,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en
                FROM library_circulation_loans l
                JOIN library_barcodes b ON b.id = l.barcode_id
                JOIN students s ON s.id = l.student_id
                WHERE {" AND ".join(conds)}
                ORDER BY l.checked_out_at DESC
                LIMIT 250
                """
            ),
            params,
        )
    ).mappings().all()
    return {
        "items": [
            {
                **dict(r),
                "checked_out_at": r["checked_out_at"].isoformat() if r["checked_out_at"] else None,
                "due_at": r["due_at"].isoformat() if r["due_at"] else None,
                "returned_at": r["returned_at"].isoformat() if r["returned_at"] else None,
            }
            for r in rows
        ]
    }


@campus_services_router.post("/library/loans/checkout", status_code=status.HTTP_201_CREATED)
async def checkout_library_barcode(
    payload: LibraryCheckoutIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_library_manage),
):
    event_uuid = (payload.client_event_uuid or "").strip() or None
    if event_uuid:
        existing = (
            await db.execute(
                text(
                    """
                    SELECT l.id::text AS id, l.barcode_id::text AS barcode_id, l.student_id::text AS student_id,
                           l.client_event_uuid, l.checked_out_at, l.due_at, l.returned_at,
                           l.fine_amount::float AS fine_amount, l.fine_paid, l.status,
                           b.barcode, b.title_ar, b.title_en
                    FROM library_circulation_loans l
                    JOIN library_barcodes b ON b.id = l.barcode_id
                    WHERE l.client_event_uuid = :euuid
                    LIMIT 1
                    """
                ),
                {"euuid": event_uuid},
            )
        ).mappings().first()
        if existing:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={
                    **dict(existing),
                    "checked_out_at": existing["checked_out_at"].isoformat() if existing["checked_out_at"] else None,
                    "due_at": existing["due_at"].isoformat() if existing["due_at"] else None,
                    "returned_at": existing["returned_at"].isoformat() if existing["returned_at"] else None,
                    "idempotent_replay": True,
                },
            )

    if not payload.barcode_id and not (payload.barcode and payload.barcode.strip()):
        raise HTTPException(status_code=422, detail="Either 'barcode' or 'barcode_id' is required.")

    if payload.barcode_id:
        bc_row = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, barcode, title_ar, title_en, status
                    FROM library_barcodes
                    WHERE id = CAST(:bid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"bid": str(payload.barcode_id)},
            )
        ).mappings().first()
    else:
        bc_row = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, barcode, title_ar, title_en, status
                    FROM library_barcodes
                    WHERE UPPER(barcode) = UPPER(:bc)
                    FOR UPDATE
                    """
                ),
                {"bc": payload.barcode.strip()},  # type: ignore[union-attr]
            )
        ).mappings().first()

    if not bc_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "BARCODE_NOT_FOUND",
                "message_ar": "لم يتم العثور على الباركود المطلوب في فهرس المكتبة.",
                "message_en": "Library barcode not found.",
            },
        )
    if bc_row["status"] != "AVAILABLE":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "BARCODE_UNAVAILABLE",
                "barcode": bc_row["barcode"],
                "barcode_status": bc_row["status"],
                "message_ar": f"لا يمكن إعارة النسخة '{bc_row['barcode']}' لأن حالتها الحالية ({bc_row['status']}).",
                "message_en": f"Cannot check out barcode '{bc_row['barcode']}': current status is {bc_row['status']}.",
            },
        )

    student = (
        await db.execute(
            text("SELECT id::text AS id, admission_no, full_name_ar, full_name_en FROM students WHERE id = CAST(:sid AS uuid)"),
            {"sid": str(payload.student_id)},
        )
    ).mappings().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")

    due_at = payload.due_at or (datetime.now(timezone.utc) + timedelta(days=payload.due_days))
    loan = (
        await db.execute(
            text(
                """
                INSERT INTO library_circulation_loans (
                    barcode_id, student_id, client_event_uuid, due_at,
                    fine_amount, fine_paid, status, notes, checked_out_by_user_id
                )
                VALUES (
                    CAST(:bid AS uuid), CAST(:sid AS uuid), :euuid, :due_at,
                    0, FALSE, 'ACTIVE', :notes, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, barcode_id::text AS barcode_id, student_id::text AS student_id,
                          client_event_uuid, checked_out_at, due_at, returned_at,
                          fine_amount::float AS fine_amount, fine_paid, status
                """
            ),
            {
                "bid": bc_row["id"],
                "sid": student["id"],
                "euuid": event_uuid,
                "due_at": due_at,
                "notes": payload.notes.strip() if payload.notes else None,
                "uid": user.user_id,
            },
        )
    ).mappings().one()

    await db.execute(
        text("UPDATE library_barcodes SET status = 'CHECKED_OUT', updated_at = NOW() WHERE id = CAST(:bid AS uuid)"),
        {"bid": bc_row["id"]},
    )
    await db.commit()
    return {
        **dict(loan),
        "checked_out_at": loan["checked_out_at"].isoformat() if loan["checked_out_at"] else None,
        "due_at": loan["due_at"].isoformat() if loan["due_at"] else None,
        "returned_at": None,
        "barcode": bc_row["barcode"],
        "title_ar": bc_row["title_ar"],
        "title_en": bc_row["title_en"],
        "student_name_ar": student["full_name_ar"],
        "student_name_en": student["full_name_en"],
        "idempotent_replay": False,
    }


@campus_services_router.post("/library/loans/return")
async def return_library_barcode(
    payload: LibraryReturnIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_library_manage),
) -> dict[str, Any]:
    ret_uuid = (payload.client_event_uuid or "").strip() or None
    if ret_uuid:
        existing = (
            await db.execute(
                text(
                    """
                    SELECT l.id::text AS id, l.barcode_id::text AS barcode_id, l.student_id::text AS student_id,
                           l.return_event_uuid, l.checked_out_at, l.due_at, l.returned_at,
                           l.fine_amount::float AS fine_amount, l.fine_paid, l.status,
                           b.barcode, b.status AS barcode_status
                    FROM library_circulation_loans l
                    JOIN library_barcodes b ON b.id = l.barcode_id
                    WHERE l.return_event_uuid = :ruuid
                    LIMIT 1
                    """
                ),
                {"ruuid": ret_uuid},
            )
        ).mappings().first()
        if existing:
            return {
                **dict(existing),
                "checked_out_at": existing["checked_out_at"].isoformat() if existing["checked_out_at"] else None,
                "due_at": existing["due_at"].isoformat() if existing["due_at"] else None,
                "returned_at": existing["returned_at"].isoformat() if existing["returned_at"] else None,
                "idempotent_replay": True,
            }

    if not payload.loan_id and not (payload.barcode and payload.barcode.strip()):
        raise HTTPException(status_code=422, detail="Either 'loan_id' or 'barcode' is required.")

    if payload.loan_id:
        loan = (
            await db.execute(
                text(
                    """
                    SELECT l.id::text AS id, l.barcode_id::text AS barcode_id, l.student_id::text AS student_id,
                           l.status, l.fine_amount, l.fine_paid, b.barcode
                    FROM library_circulation_loans l
                    JOIN library_barcodes b ON b.id = l.barcode_id
                    WHERE l.id = CAST(:lid AS uuid)
                    FOR UPDATE OF l
                    """
                ),
                {"lid": str(payload.loan_id)},
            )
        ).mappings().first()
    else:
        loan = (
            await db.execute(
                text(
                    """
                    SELECT l.id::text AS id, l.barcode_id::text AS barcode_id, l.student_id::text AS student_id,
                           l.status, l.fine_amount, l.fine_paid, b.barcode
                    FROM library_circulation_loans l
                    JOIN library_barcodes b ON b.id = l.barcode_id
                    WHERE UPPER(b.barcode) = UPPER(:bc)
                      AND l.status IN ('ACTIVE', 'OVERDUE', 'LOST')
                    ORDER BY l.checked_out_at DESC
                    LIMIT 1
                    FOR UPDATE OF l
                    """
                ),
                {"bc": payload.barcode.strip()},  # type: ignore[union-attr]
            )
        ).mappings().first()

    if not loan:
        raise HTTPException(status_code=404, detail="Active library circulation loan not found.")
    if loan["status"] == "RETURNED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "LOAN_ALREADY_RETURNED", "message_en": "Library loan has already been returned."},
        )

    fine_amt = payload.fine_amount.quantize(Decimal("0.01"))
    fine_paid = True if (fine_amt == Decimal("0.00") or payload.settle_fine) else False
    new_loan_status = "LOST" if payload.mark_lost else "RETURNED"
    new_barcode_status = "LOST" if payload.mark_lost else "AVAILABLE"

    updated = (
        await db.execute(
            text(
                """
                UPDATE library_circulation_loans
                SET status = :st,
                    returned_at = CASE WHEN :mark_lost THEN NULL ELSE NOW() END,
                    fine_amount = :famt,
                    fine_paid = :fpaid,
                    return_event_uuid = COALESCE(:ruuid, return_event_uuid),
                    returned_by_user_id = CAST(:uid AS uuid),
                    notes = COALESCE(:notes, notes),
                    updated_at = NOW()
                WHERE id = CAST(:lid AS uuid)
                RETURNING id::text AS id, barcode_id::text AS barcode_id, student_id::text AS student_id,
                          return_event_uuid, checked_out_at, due_at, returned_at,
                          fine_amount::float AS fine_amount, fine_paid, status
                """
            ),
            {
                "st": new_loan_status,
                "mark_lost": payload.mark_lost,
                "famt": fine_amt,
                "fpaid": fine_paid,
                "ruuid": ret_uuid,
                "uid": user.user_id,
                "notes": payload.notes.strip() if payload.notes else None,
                "lid": loan["id"],
            },
        )
    ).mappings().one()

    await db.execute(
        text("UPDATE library_barcodes SET status = :bst, updated_at = NOW() WHERE id = CAST(:bid AS uuid)"),
        {"bst": new_barcode_status, "bid": loan["barcode_id"]},
    )
    from app.modules.clearance_release.clearance_release_router import (
        sync_open_clearance_holds_for_student,
    )
    await sync_open_clearance_holds_for_student(db, updated["student_id"], actor_user_id=user.user_id)
    await db.commit()
    return {
        **dict(updated),
        "checked_out_at": updated["checked_out_at"].isoformat() if updated["checked_out_at"] else None,
        "due_at": updated["due_at"].isoformat() if updated["due_at"] else None,
        "returned_at": updated["returned_at"].isoformat() if updated["returned_at"] else None,
        "barcode": loan["barcode"],
        "barcode_status": new_barcode_status,
        "idempotent_replay": False,
    }


@campus_services_router.post("/library/loans/{loan_id}/settle-fine")
async def settle_library_loan_fine(
    loan_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_library_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                UPDATE library_circulation_loans
                SET fine_paid = TRUE, updated_at = NOW()
                WHERE id = CAST(:lid AS uuid)
                RETURNING id::text AS id, barcode_id::text AS barcode_id, student_id::text AS student_id,
                          fine_amount::float AS fine_amount, fine_paid, status
                """
            ),
            {"lid": str(loan_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Library circulation loan not found.")
    from app.modules.clearance_release.clearance_release_router import (
        sync_open_clearance_holds_for_student,
    )
    await sync_open_clearance_holds_for_student(db, row["student_id"], actor_user_id=_user.user_id)
    await db.commit()
    return dict(row)


# ------------------------------------------------------------------
# 4. University Dormitories & Room Allocation (Capacity & Gender Policy)
# ------------------------------------------------------------------
@campus_services_router.get("/dorms/rooms")
async def list_dorm_rooms(
    gender_policy: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_any_campus_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if gender_policy and gender_policy.upper() != "ALL":
        conds.append("dr.gender_policy = :gp")
        params["gp"] = gender_policy.upper()
    if status_filter and status_filter.upper() != "ALL":
        conds.append("dr.status = :st")
        params["st"] = status_filter.upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT dr.id::text AS id, dr.building_id::text AS building_id,
                       dr.room_code, dr.name_ar, dr.name_en, dr.gender_policy,
                       dr.bed_capacity, dr.occupied_beds, dr.term_fee::float AS term_fee,
                       dr.status, fb.code AS building_code,
                       fb.name_ar AS building_name_ar, fb.name_en AS building_name_en
                FROM dorm_rooms dr
                LEFT JOIN facility_buildings fb ON fb.id = dr.building_id
                WHERE {" AND ".join(conds)}
                ORDER BY dr.room_code ASC
                """
            ),
            params,
        )
    ).mappings().all()
    return {"items": [dict(r) for r in rows]}


@campus_services_router.post("/dorms/rooms", status_code=status.HTTP_201_CREATED)
async def create_dorm_room(
    payload: DormRoomCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_dorms_manage),
) -> dict[str, Any]:
    code = payload.room_code.strip().upper()
    try:
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO dorm_rooms (
                        building_id, room_code, name_ar, name_en,
                        gender_policy, bed_capacity, occupied_beds, term_fee, status
                    )
                    VALUES (
                        CAST(:bid AS uuid), :code, :ar, :en,
                        :gp, :bcap, 0, :tfee, :st
                    )
                    RETURNING id::text AS id, building_id::text AS building_id,
                              room_code, name_ar, name_en, gender_policy,
                              bed_capacity, occupied_beds, term_fee::float AS term_fee, status
                    """
                ),
                {
                    "bid": str(payload.building_id) if payload.building_id else None,
                    "code": code,
                    "ar": (payload.name_ar or code).strip(),
                    "en": (payload.name_en or code).strip(),
                    "gp": payload.gender_policy,
                    "bcap": payload.bed_capacity,
                    "tfee": payload.term_fee,
                    "st": payload.status,
                },
            )
        ).mappings().one()
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "DUPLICATE_DORM_ROOM", "message_en": f"Dorm room '{code}' already exists."},
        ) from exc
    return dict(row)


@campus_services_router.patch("/dorms/rooms/{room_id}")
async def patch_dorm_room(
    room_id: UUID,
    payload: DormRoomPatchIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_dorms_manage),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"rid": str(room_id)}
    if "building_id" in data:
        sets.append("building_id = CAST(:bid AS uuid)")
        params["bid"] = str(data["building_id"]) if data["building_id"] else None
    for k in ("name_ar", "name_en", "gender_policy", "bed_capacity", "term_fee", "status"):
        if k in data and data[k] is not None:
            sets.append(f"{k} = :{k}")
            params[k] = data[k].strip() if isinstance(data[k], str) else data[k]

    row = (
        await db.execute(
            text(
                f"""
                UPDATE dorm_rooms
                SET {", ".join(sets)}
                WHERE id = CAST(:rid AS uuid)
                RETURNING id::text AS id, building_id::text AS building_id,
                          room_code, name_ar, name_en, gender_policy,
                          bed_capacity, occupied_beds, term_fee::float AS term_fee, status
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Dorm room not found.")
    await db.commit()
    return dict(row)


@campus_services_router.get("/dorms/allocations")
async def list_dorm_allocations(
    dorm_room_id: UUID | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_any_campus_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if dorm_room_id:
        conds.append("da.dorm_room_id = CAST(:drid AS uuid)")
        params["drid"] = str(dorm_room_id)
    if student_id:
        conds.append("da.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)
    if status_filter and status_filter.upper() != "ALL":
        conds.append("da.status = :st")
        params["st"] = status_filter.upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT da.id::text AS id, da.dorm_room_id::text AS dorm_room_id,
                       da.student_id::text AS student_id, da.bed_label,
                       da.key_issued, da.key_returned, da.fee_due::float AS fee_due,
                       da.fee_paid, da.status, da.allocated_at, da.checked_out_at, da.notes,
                       dr.room_code, dr.gender_policy, dr.name_ar AS room_name_ar, dr.name_en AS room_name_en,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       s.gender AS student_gender
                FROM dorm_allocations da
                JOIN dorm_rooms dr ON dr.id = da.dorm_room_id
                JOIN students s ON s.id = da.student_id
                WHERE {" AND ".join(conds)}
                ORDER BY da.allocated_at DESC
                LIMIT 250
                """
            ),
            params,
        )
    ).mappings().all()
    return {
        "items": [
            {
                **dict(r),
                "allocated_at": r["allocated_at"].isoformat() if r["allocated_at"] else None,
                "checked_out_at": r["checked_out_at"].isoformat() if r["checked_out_at"] else None,
            }
            for r in rows
        ]
    }


@campus_services_router.post("/dorms/allocations", status_code=status.HTTP_201_CREATED)
async def allocate_dorm_bed(
    payload: DormAllocationCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_dorms_manage),
) -> dict[str, Any]:
    room = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, room_code, gender_policy, bed_capacity, occupied_beds, term_fee, status
                FROM dorm_rooms
                WHERE id = CAST(:rid AS uuid)
                FOR UPDATE
                """
            ),
            {"rid": str(payload.dorm_room_id)},
        )
    ).mappings().first()
    if not room:
        raise HTTPException(status_code=404, detail="Dorm room not found.")

    if room["status"] == "MAINTENANCE":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DORM_ROOM_MAINTENANCE",
                "message_ar": f"الغرفة '{room['room_code']}' تحت الصيانة حالياً.",
                "message_en": f"Dorm room '{room['room_code']}' is under maintenance.",
            },
        )
    if room["status"] == "FULL" or int(room["occupied_beds"]) >= int(room["bed_capacity"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DORM_ROOM_FULL",
                "room_code": room["room_code"],
                "bed_capacity": int(room["bed_capacity"]),
                "occupied_beds": int(room["occupied_beds"]),
                "message_ar": f"الغرفة '{room['room_code']}' ممتلئة بالكامل ({room['occupied_beds']}/{room['bed_capacity']} أسرّة).",
                "message_en": f"Dorm room '{room['room_code']}' is full ({room['occupied_beds']}/{room['bed_capacity']} beds).",
            },
        )

    student = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, admission_no, full_name_ar, full_name_en, UPPER(COALESCE(gender, '')) AS gender
                FROM students
                WHERE id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(payload.student_id)},
        )
    ).mappings().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")

    gpol = room["gender_policy"]
    sgender = student["gender"]
    if (gpol == "MALE_ONLY" and sgender == "FEMALE") or (gpol == "FEMALE_ONLY" and sgender == "MALE"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DORM_GENDER_POLICY_VIOLATION",
                "room_code": room["room_code"],
                "gender_policy": gpol,
                "student_gender": sgender,
                "message_ar": f"سياسة السكن للغرفة '{room['room_code']}' ({gpol}) لا تتوافق مع جنس الطالب ({sgender}).",
                "message_en": f"Dorm room '{room['room_code']}' policy ({gpol}) does not match student gender ({sgender}).",
            },
        )

    fee_due = payload.fee_due if payload.fee_due is not None else Decimal(str(room["term_fee"] or "0"))
    try:
        alloc = (
            await db.execute(
                text(
                    """
                    INSERT INTO dorm_allocations (
                        dorm_room_id, student_id, bed_label,
                        key_issued, key_returned, fee_due, fee_paid, status, notes
                    )
                    VALUES (
                        CAST(:drid AS uuid), CAST(:sid AS uuid), :bed,
                        :kissued, FALSE, :fdue, :fpaid, 'ACTIVE', :notes
                    )
                    RETURNING id::text AS id, dorm_room_id::text AS dorm_room_id,
                              student_id::text AS student_id, bed_label,
                              key_issued, key_returned, fee_due::float AS fee_due,
                              fee_paid, status, allocated_at
                    """
                ),
                {
                    "drid": room["id"],
                    "sid": student["id"],
                    "bed": payload.bed_label.strip(),
                    "kissued": payload.key_issued,
                    "fdue": fee_due,
                    "fpaid": payload.fee_paid,
                    "notes": payload.notes.strip() if payload.notes else None,
                },
            )
        ).mappings().one()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DORM_ALLOCATION_CONFLICT",
                "message_ar": "الطالب مُسكّن بالفعل في سكن نشط أو السرير محجوز حالياً.",
                "message_en": "Student already has an active dorm allocation or bed label is already occupied.",
            },
        ) from exc

    new_occ = int(room["occupied_beds"]) + 1
    new_room_status = "FULL" if new_occ >= int(room["bed_capacity"]) else "OPEN"
    await db.execute(
        text(
            """
            UPDATE dorm_rooms
            SET occupied_beds = :occ, status = :st, updated_at = NOW()
            WHERE id = CAST(:rid AS uuid)
            """
        ),
        {"occ": new_occ, "st": new_room_status, "rid": room["id"]},
    )
    await db.commit()
    return {
        **dict(alloc),
        "allocated_at": alloc["allocated_at"].isoformat() if alloc["allocated_at"] else None,
        "room_code": room["room_code"],
        "room_occupied_beds": new_occ,
        "room_status": new_room_status,
        "student_name_ar": student["full_name_ar"],
        "student_name_en": student["full_name_en"],
    }


@campus_services_router.post("/dorms/allocations/{allocation_id}/checkout")
async def checkout_dorm_allocation(
    allocation_id: UUID,
    payload: DormCheckoutIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_dorms_manage),
) -> dict[str, Any]:
    alloc = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, dorm_room_id::text AS dorm_room_id,
                       student_id::text AS student_id, status, fee_paid
                FROM dorm_allocations
                WHERE id = CAST(:aid AS uuid)
                FOR UPDATE
                """
            ),
            {"aid": str(allocation_id)},
        )
    ).mappings().first()
    if not alloc:
        raise HTTPException(status_code=404, detail="Dorm allocation not found.")
    if alloc["status"] == "CHECKED_OUT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "ALREADY_CHECKED_OUT", "message_en": "Dorm allocation is already checked out."},
        )

    eff_fee_paid = alloc["fee_paid"] if payload.fee_paid is None else payload.fee_paid
    updated = (
        await db.execute(
            text(
                """
                UPDATE dorm_allocations
                SET status = 'CHECKED_OUT',
                    key_returned = :kret,
                    fee_paid = :fpaid,
                    checked_out_at = NOW(),
                    notes = COALESCE(:notes, notes),
                    updated_at = NOW()
                WHERE id = CAST(:aid AS uuid)
                RETURNING id::text AS id, dorm_room_id::text AS dorm_room_id,
                          student_id::text AS student_id, bed_label,
                          key_issued, key_returned, fee_due::float AS fee_due,
                          fee_paid, status, allocated_at, checked_out_at
                """
            ),
            {
                "kret": payload.key_returned,
                "fpaid": eff_fee_paid,
                "notes": payload.notes.strip() if payload.notes else None,
                "aid": alloc["id"],
            },
        )
    ).mappings().one()

    room_upd = (
        await db.execute(
            text(
                """
                UPDATE dorm_rooms
                SET occupied_beds = GREATEST(occupied_beds - 1, 0),
                    status = CASE
                        WHEN status = 'FULL' AND GREATEST(occupied_beds - 1, 0) < bed_capacity THEN 'OPEN'
                        ELSE status
                    END,
                    updated_at = NOW()
                WHERE id = CAST(:rid AS uuid)
                RETURNING room_code, occupied_beds, bed_capacity, status
                """
            ),
            {"rid": alloc["dorm_room_id"]},
        )
    ).mappings().one()
    from app.modules.clearance_release.clearance_release_router import (
        sync_open_clearance_holds_for_student,
    )
    await sync_open_clearance_holds_for_student(db, updated["student_id"])
    await db.commit()
    return {
        **dict(updated),
        "allocated_at": updated["allocated_at"].isoformat() if updated["allocated_at"] else None,
        "checked_out_at": updated["checked_out_at"].isoformat() if updated["checked_out_at"] else None,
        "room_code": room_upd["room_code"],
        "room_occupied_beds": room_upd["occupied_beds"],
        "room_status": room_upd["status"],
    }


# ------------------------------------------------------------------
# 5. Campus Clinic Health Profiles & Encounters (Strict RBAC PHI Gate)
# ------------------------------------------------------------------
@campus_services_router.get("/clinic/profiles")
async def list_clinic_health_profiles(
    severe_only: bool = Query(default=False),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clinic_view),
) -> dict[str, Any]:
    where_sql = "WHERE hp.severe_allergy_flag = TRUE" if severe_only else ""
    rows = (
        await db.execute(
            text(
                f"""
                SELECT hp.id::text AS id, hp.student_id::text AS student_id,
                       COALESCE(hp.blood_type, hp.blood_group) AS blood_type,
                       hp.allergies_summary, hp.severe_allergy_flag,
                       COALESCE(hp.chronic_conditions, hp.chronic_conditions_en, hp.chronic_conditions_ar) AS chronic_conditions,
                       hp.emergency_notes, hp.emergency_contact_phone, hp.updated_at,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en
                FROM student_health_profiles hp
                JOIN students s ON s.id = hp.student_id
                {where_sql}
                ORDER BY hp.severe_allergy_flag DESC, hp.updated_at DESC
                LIMIT 250
                """
            )
        )
    ).mappings().all()
    return {
        "items": [
            {**dict(r), "updated_at": r["updated_at"].isoformat() if r["updated_at"] else None}
            for r in rows
        ]
    }


@campus_services_router.put("/clinic/students/{student_id}/profile")
async def upsert_student_health_profile(
    student_id: UUID,
    payload: HealthProfileUpsertIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clinic_manage),
) -> dict[str, Any]:
    student = (
        await db.execute(
            text("SELECT id::text AS id, admission_no, full_name_ar, full_name_en FROM students WHERE id = CAST(:sid AS uuid)"),
            {"sid": str(student_id)},
        )
    ).mappings().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")

    bt = payload.blood_type.strip().upper()[:8] if payload.blood_type and payload.blood_type.strip() else None
    allergies_clean = payload.allergies_summary.strip() if payload.allergies_summary else None
    chronic_clean = payload.chronic_conditions.strip() if payload.chronic_conditions else None
    notes_clean = payload.emergency_notes.strip() if payload.emergency_notes else None
    phone_clean = payload.emergency_contact_phone.strip() if payload.emergency_contact_phone else None
    allergies_list = [a.strip() for a in (allergies_clean or "").split(",") if a.strip()]

    row = (
        await db.execute(
            text(
                """
                INSERT INTO student_health_profiles (
                    student_id, blood_group, blood_type,
                    allergies_json, allergies_summary, severe_allergy_flag,
                    chronic_conditions_en, chronic_conditions,
                    emergency_notes, emergency_contact_phone, updated_at
                )
                VALUES (
                    CAST(:sid AS uuid), :bt, :bt,
                    CAST(:ajson AS jsonb), :asum, :sflag,
                    :ccond, :ccond,
                    :enotes, :ephone, NOW()
                )
                ON CONFLICT (student_id) DO UPDATE
                SET blood_group = EXCLUDED.blood_group,
                    blood_type = EXCLUDED.blood_type,
                    allergies_json = EXCLUDED.allergies_json,
                    allergies_summary = EXCLUDED.allergies_summary,
                    severe_allergy_flag = EXCLUDED.severe_allergy_flag,
                    chronic_conditions_en = EXCLUDED.chronic_conditions_en,
                    chronic_conditions = EXCLUDED.chronic_conditions,
                    emergency_notes = EXCLUDED.emergency_notes,
                    emergency_contact_phone = COALESCE(EXCLUDED.emergency_contact_phone, student_health_profiles.emergency_contact_phone),
                    updated_at = NOW()
                RETURNING id::text AS id, student_id::text AS student_id,
                          blood_type, allergies_summary, severe_allergy_flag,
                          chronic_conditions, emergency_notes, emergency_contact_phone, updated_at
                """
            ),
            {
                "sid": str(student_id),
                "bt": bt,
                "ajson": json.dumps(allergies_list, ensure_ascii=False),
                "asum": allergies_clean,
                "sflag": payload.severe_allergy_flag,
                "ccond": chronic_clean,
                "enotes": notes_clean,
                "ephone": phone_clean,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
        "admission_no": student["admission_no"],
        "student_name_ar": student["full_name_ar"],
        "student_name_en": student["full_name_en"],
    }


@campus_services_router.get("/clinic/encounters")
async def list_clinic_encounters(
    student_id: UUID | None = Query(default=None),
    encounter_type: str | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clinic_view),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if student_id:
        conds.append("e.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)
    if encounter_type and encounter_type.upper() != "ALL":
        conds.append("e.encounter_type = :et")
        params["et"] = encounter_type.upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT e.id::text AS id, e.student_id::text AS student_id,
                       e.encounter_type, e.chief_complaint, e.treatment_notes,
                       e.referral_required, e.parent_notified,
                       e.recorded_by_user_id::text AS recorded_by_user_id, e.recorded_at,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       u.full_name_ar AS recorded_by_name_ar, u.full_name_en AS recorded_by_name_en
                FROM clinic_encounters e
                JOIN students s ON s.id = e.student_id
                LEFT JOIN users u ON u.id = e.recorded_by_user_id
                WHERE {" AND ".join(conds)}
                ORDER BY e.recorded_at DESC
                LIMIT 250
                """
            ),
            params,
        )
    ).mappings().all()
    return {
        "items": [
            {**dict(r), "recorded_at": r["recorded_at"].isoformat() if r["recorded_at"] else None}
            for r in rows
        ]
    }


@campus_services_router.post("/clinic/encounters", status_code=status.HTTP_201_CREATED)
async def create_clinic_encounter(
    payload: ClinicEncounterCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_clinic_manage),
) -> dict[str, Any]:
    student = (
        await db.execute(
            text("SELECT id::text AS id, admission_no, full_name_ar, full_name_en FROM students WHERE id = CAST(:sid AS uuid)"),
            {"sid": str(payload.student_id)},
        )
    ).mappings().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO clinic_encounters (
                    student_id, encounter_type, chief_complaint, treatment_notes,
                    referral_required, parent_notified, recorded_by_user_id
                )
                VALUES (
                    CAST(:sid AS uuid), :etype, :complaint, :treatment,
                    :ref, :pnotified, CAST(:uid AS uuid)
                )
                RETURNING id::text AS id, student_id::text AS student_id,
                          encounter_type, chief_complaint, treatment_notes,
                          referral_required, parent_notified,
                          recorded_by_user_id::text AS recorded_by_user_id, recorded_at
                """
            ),
            {
                "sid": str(payload.student_id),
                "etype": payload.encounter_type,
                "complaint": payload.chief_complaint.strip(),
                "treatment": payload.treatment_notes.strip() if payload.treatment_notes else None,
                "ref": payload.referral_required,
                "pnotified": payload.parent_notified,
                "uid": user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "recorded_at": row["recorded_at"].isoformat() if row["recorded_at"] else None,
        "admission_no": student["admission_no"],
        "student_name_ar": student["full_name_ar"],
        "student_name_en": student["full_name_en"],
    }


@campus_services_router.get("/clinic/students/{student_id}/summary")
async def get_student_clinic_summary(
    student_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_clinic_view),
) -> dict[str, Any]:
    student = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, admission_no, full_name_ar, full_name_en, gender, status
                FROM students
                WHERE id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(student_id)},
        )
    ).mappings().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found.")

    profile = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, student_id::text AS student_id,
                       COALESCE(blood_type, blood_group) AS blood_type,
                       allergies_summary, severe_allergy_flag,
                       COALESCE(chronic_conditions, chronic_conditions_en, chronic_conditions_ar) AS chronic_conditions,
                       emergency_notes, emergency_contact_phone, updated_at
                FROM student_health_profiles
                WHERE student_id = CAST(:sid AS uuid)
                LIMIT 1
                """
            ),
            {"sid": str(student_id)},
        )
    ).mappings().first()

    encounters = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, encounter_type, chief_complaint, treatment_notes,
                       referral_required, parent_notified, recorded_at
                FROM clinic_encounters
                WHERE student_id = CAST(:sid AS uuid)
                ORDER BY recorded_at DESC
                LIMIT 50
                """
            ),
            {"sid": str(student_id)},
        )
    ).mappings().all()

    return {
        "student": dict(student),
        "severe_allergy_alert": bool(profile["severe_allergy_flag"]) if profile else False,
        "health_profile": (
            {**dict(profile), "updated_at": profile["updated_at"].isoformat() if profile["updated_at"] else None}
            if profile
            else None
        ),
        "encounters": [
            {**dict(e), "recorded_at": e["recorded_at"].isoformat() if e["recorded_at"] else None}
            for e in encounters
        ],
    }
