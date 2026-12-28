"""Phase P10 — Unified Physical Facilities Registry & Campus Security Router (`/api/v1/facilities-security/...`).

Provides:
  1. Facilities & Gates Registry:
       - Overview KPIs & live campus occupancy muster
       - Buildings (`facility_buildings`) linked to `campuses` & `org_units`
       - Halls / Classrooms / Labs / Exam Halls / Control Rooms (`facility_rooms`)
       - Security Gates & Checkpoints (`security_gates`) with sector-adaptive rule switches
  2. Cryptographic Anti-Forgery Smart Passes (`eduerp-pass://v1/{slug}/{subject_type}/{id}?exp=...&sig=...`):
       - HMAC-SHA256 signed per tenant (rejects forged, expired, or cross-tenant QR tokens)
       - Student ID, Staff ID, Exam Hall Permit, Vehicle Pass, Early-Exit Pass
       - Authorized Guardian Pickup Escorts (`authorized_pickup_escorts`) with bcrypt-hashed PINs
       - Printable bilingual RTL/LTR WeasyPrint QR ID & Visitor Badge PDFs
  3. Real-Time & Offline-Idempotent Gatekeeper Verification:
       - `POST /api/v1/facilities-security/gates/{gate_id}/verify-scan`
       - Checks HMAC signature, pass/student status, `STAFF_RESTRICTED` doors, overdue financial hold,
         university `DN` deprivation, exam hall assignment, K-12 early-exit pass before dismissal,
         and Kindergarten/Nursery whitelisted guardian pickup QR/PIN
       - Immutable `security_gate_logs` idempotent by `client_event_uuid`
       - `GET /api/v1/facilities-security/offline-clearance-manifest` for IndexedDB gate caching
  4. Visitors & Security Incidents:
       - Visitor check-in / check-out + temporary signed QR PDF pass
       - Security incident reporting & resolution lifecycle
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import normalize_institution_type
from app.core.security import (
    AuthenticatedUser,
    get_current_user,
    hash_password,
    has_permission,
    verify_password,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.academics.attendance_matrix_router import build_deprivation_report
from app.modules.documents.pdf_engine import (
    format_room_display,
    generate_qr_data_uri,
    humanize_enum_value,
    render_branded_pdf,
)

facilities_security_router = APIRouter(
    prefix="/api/v1/facilities-security",
    tags=["Facilities Registry & Campus Security (P10)"],
)

_ADMIN_ROLES: frozenset[str] = frozenset(
    {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL", "ADMIN", "OWNER", "PLATFORM_SUPER_ADMIN"}
)

_TENANT_LOCAL_TZ = timezone(timedelta(hours=int(os.getenv("TENANT_LOCAL_UTC_OFFSET_HOURS", "3"))))


# ------------------------------------------------------------------
# RBAC Guards
# ------------------------------------------------------------------
def _has_any_access(user: AuthenticatedUser, required_perms: tuple[str, ...]) -> bool:
    roles = {r.upper() for r in (user.roles or [])}
    if roles & _ADMIN_ROLES:
        return True
    perms = user.permissions or []
    return any(has_permission(perms, p) for p in required_perms)


def _require_any_security_read(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(
        user,
        (
            "facilities.manage",
            "security.gates.scan",
            "security.passes.manage",
            "security.incidents.manage",
        ),
    ):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Facilities or Campus Security permission required.",
    )


def _require_facilities_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("facilities.manage",)):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'facilities.manage' is required.",
    )


def _require_gate_scan(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("security.gates.scan", "facilities.manage")):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'security.gates.scan' is required.",
    )


def _require_passes_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("security.passes.manage", "facilities.manage")):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'security.passes.manage' is required.",
    )


def _require_incidents_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("security.incidents.manage", "security.gates.scan", "facilities.manage")):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'security.incidents.manage' is required.",
    )


# ------------------------------------------------------------------
# Cryptographic Per-Tenant Anti-Forgery QR Token Engine (HMAC-SHA256)
# ------------------------------------------------------------------
def _tenant_pass_hmac_key(tenant_slug: str) -> bytes:
    base_secret = (
        os.getenv("CAMPUS_PASS_SIGNING_SECRET")
        or os.getenv("DOCUMENT_QR_SIGNING_SECRET")
        or os.getenv("JWT_SECRET_KEY")
        or "dev-campus-pass-hmac-secret-replace-in-prod"
    )
    return hmac.new(
        base_secret.encode("utf-8"),
        f"eduerp-campus-pass-v1:{tenant_slug.strip().lower()}".encode("utf-8"),
        hashlib.sha256,
    ).digest()


def sign_campus_qr_token(
    *,
    tenant_slug: str,
    subject_type: str,
    entity_id: str,
    valid_until: datetime | None = None,
) -> tuple[str, str, int]:
    """Signs a per-tenant anti-forgery QR payload:
    `eduerp-pass://v1/{tenant_slug}/{subject_type}/{id}?exp=...&sig=...`
    """
    slug = tenant_slug.strip().lower()
    stype = subject_type.strip().upper()
    eid = str(entity_id).strip()
    if valid_until is not None:
        if valid_until.tzinfo is None:
            valid_until = valid_until.replace(tzinfo=timezone.utc)
        exp_ts = int(valid_until.timestamp())
    else:
        exp_ts = int((datetime.now(timezone.utc) + timedelta(days=365)).timestamp())

    canonical = f"v1|{slug}|{stype}|{eid}|{exp_ts}"
    sig = hmac.new(
        _tenant_pass_hmac_key(slug),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]
    token = f"eduerp-pass://v1/{slug}/{stype}/{eid}?exp={exp_ts}&sig={sig}"
    return token, sig[:12], exp_ts


def verify_campus_qr_token(
    qr_payload: str,
    *,
    expected_tenant_slug: str,
    now_ts: int | None = None,
) -> dict[str, Any] | None:
    """Strictly verifies `eduerp-pass://v1/{tenant_slug}/{subject_type}/{id}?exp=...&sig=...`.

    Rejects tampered payloads, wrong tenant slugs, missing parameters, and expired tokens.
    """
    raw = (qr_payload or "").strip()
    if not raw.startswith("eduerp-pass://"):
        return None
    try:
        parsed = urlparse(raw)
        if parsed.scheme != "eduerp-pass" or parsed.netloc.lower() != "v1":
            return None
        segments = [seg for seg in parsed.path.split("/") if seg]
        if len(segments) != 3:
            return None
        token_slug, token_subject_type, entity_id = segments
        qs = parse_qs(parsed.query)
        exp_raw = (qs.get("exp") or [""])[0].strip()
        sig_raw = (qs.get("sig") or [""])[0].strip().lower()
        if not exp_raw or not sig_raw or len(sig_raw) < 16:
            return None
        exp_ts = int(exp_raw)
    except Exception:
        return None

    expected_slug = expected_tenant_slug.strip().lower()
    if token_slug.strip().lower() != expected_slug:
        return None

    check_now = int(now_ts if now_ts is not None else datetime.now(timezone.utc).timestamp())
    if exp_ts < check_now:
        return None

    canonical = f"v1|{expected_slug}|{token_subject_type.strip().upper()}|{entity_id.strip()}|{exp_ts}"
    expected_sig = hmac.new(
        _tenant_pass_hmac_key(expected_slug),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]
    if not hmac.compare_digest(expected_sig, sig_raw):
        return None

    try:
        UUID(entity_id)
    except Exception:
        return None

    return {
        "tenant_slug": expected_slug,
        "subject_type": token_subject_type.strip().upper(),
        "entity_id": entity_id.strip(),
        "exp": exp_ts,
        "sig_hint": sig_raw[:12],
    }


def _iso(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def _sector_facility_labels(institution_type: str | None) -> dict[str, Any]:
    inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    if inst == "COLLEGE_UNIVERSITY":
        return {
            "institution_type": inst,
            "hub_title_ar": "القاعات والأمن الجامعي والبوابات",
            "hub_title_en": "Lecture Halls, Exam Security & Campus Gates",
            "buildings_ar": "مباني الكليات والحرم الجامعي",
            "buildings_en": "College & Campus Buildings",
            "rooms_ar": "المدرجات والمعامل وقاعات الاختبار والكنترول",
            "rooms_en": "Amphitheaters, Labs, Exam Halls & Control Rooms",
            "primary_workflow": "EXAM_HALL_CLEARANCE",
            "show_exam_clearance": True,
            "show_early_exit": False,
            "show_guardian_pickup": False,
        }
    if inst == "KINDERGARTEN_NURSERY":
        return {
            "institution_type": inst,
            "hub_title_ar": "قاعات الروضة وأمن استلام الأطفال",
            "hub_title_en": "Nursery Rooms & Safe Child Pickup Security",
            "buildings_ar": "أجنحة ومباني الروضة",
            "buildings_en": "Nursery Wings & Buildings",
            "rooms_ar": "قاعات الأطفال والأنشطة",
            "rooms_en": "Nursery & Activity Rooms",
            "primary_workflow": "GUARDIAN_PICKUP",
            "show_exam_clearance": False,
            "show_early_exit": True,
            "show_guardian_pickup": True,
        }
    if inst == "TRAINING_INSTITUTE":
        return {
            "institution_type": inst,
            "hub_title_ar": "قاعات التدريب والمعامل وأمن البوابات",
            "hub_title_en": "Training Rooms, Labs & Gate Access Control",
            "buildings_ar": "مباني وأجنحة التدريب",
            "buildings_en": "Training Wings & Buildings",
            "rooms_ar": "قاعات التدريب ومعامل الحاسوب والتقنية",
            "rooms_en": "Training Rooms & Technical Labs",
            "primary_workflow": "COHORT_FEE_ACCESS",
            "show_exam_clearance": True,
            "show_early_exit": False,
            "show_guardian_pickup": False,
        }
    return {
        "institution_type": inst,
        "hub_title_ar": "الفصول والمعامل وأمن البوابات المدرسية",
        "hub_title_en": "Classrooms, Labs & School Gate Security",
        "buildings_ar": "المباني والمجمعات المدرسية",
        "buildings_en": "School Blocks & Buildings",
        "rooms_ar": "الفصول الدراسية والمعامل والمختبرات",
        "rooms_en": "Classrooms & Science/Computer Labs",
        "primary_workflow": "EARLY_EXIT_AND_PICKUP",
        "show_exam_clearance": False,
        "show_early_exit": True,
        "show_guardian_pickup": True,
    }


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class BuildingCreateRequest(BaseModel):
    campus_id: UUID | None = None
    org_unit_id: UUID | None = None
    code: str = Field(min_length=2, max_length=64)
    name_ar: str = Field(min_length=2, max_length=200)
    name_en: str = Field(min_length=2, max_length=200)
    floors_count: int = Field(default=1, ge=1, le=200)
    gender_policy: Literal["COED", "MALE_ONLY", "FEMALE_ONLY"] = "COED"
    is_active: bool = True


class BuildingPatchRequest(BaseModel):
    campus_id: UUID | None = None
    org_unit_id: UUID | None = None
    code: str | None = Field(default=None, min_length=2, max_length=64)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    floors_count: int | None = Field(default=None, ge=1, le=200)
    gender_policy: Literal["COED", "MALE_ONLY", "FEMALE_ONLY"] | None = None
    is_active: bool | None = None


class RoomCreateRequest(BaseModel):
    building_id: UUID
    org_unit_id: UUID | None = None
    room_code: str = Field(min_length=1, max_length=64)
    name_ar: str = Field(min_length=2, max_length=200)
    name_en: str = Field(min_length=2, max_length=200)
    room_type: Literal[
        "LECTURE_HALL",
        "CLASSROOM",
        "SCIENCE_LAB",
        "COMPUTER_LAB",
        "EXAM_HALL",
        "LIBRARY",
        "CONTROL_ROOM",
        "NURSERY_ROOM",
        "ADMIN_OFFICE",
    ] = "CLASSROOM"
    floor_number: int = Field(default=0, ge=-5, le=200)
    seating_capacity: int = Field(default=30, ge=0, le=5000)
    exam_capacity: int = Field(default=15, ge=0, le=5000)
    equipment_tags: list[str] = Field(default_factory=list)
    access_level: Literal[
        "OPEN_CAMPUS", "ENROLLED_ONLY", "EXAM_PERMIT_ONLY", "STAFF_RESTRICTED"
    ] = "OPEN_CAMPUS"
    maintenance_status: Literal["OPERATIONAL", "MAINTENANCE", "CLOSED"] = "OPERATIONAL"
    is_active: bool = True


class RoomPatchRequest(BaseModel):
    building_id: UUID | None = None
    org_unit_id: UUID | None = None
    room_code: str | None = Field(default=None, min_length=1, max_length=64)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    room_type: Literal[
        "LECTURE_HALL",
        "CLASSROOM",
        "SCIENCE_LAB",
        "COMPUTER_LAB",
        "EXAM_HALL",
        "LIBRARY",
        "CONTROL_ROOM",
        "NURSERY_ROOM",
        "ADMIN_OFFICE",
    ] | None = None
    floor_number: int | None = Field(default=None, ge=-5, le=200)
    seating_capacity: int | None = Field(default=None, ge=0, le=5000)
    exam_capacity: int | None = Field(default=None, ge=0, le=5000)
    equipment_tags: list[str] | None = None
    access_level: Literal[
        "OPEN_CAMPUS", "ENROLLED_ONLY", "EXAM_PERMIT_ONLY", "STAFF_RESTRICTED"
    ] | None = None
    maintenance_status: Literal["OPERATIONAL", "MAINTENANCE", "CLOSED"] | None = None
    is_active: bool | None = None


class GateCreateRequest(BaseModel):
    campus_id: UUID | None = None
    building_id: UUID | None = None
    room_id: UUID | None = None
    gate_code: str = Field(min_length=2, max_length=64)
    name_ar: str = Field(min_length=2, max_length=200)
    name_en: str = Field(min_length=2, max_length=200)
    gate_type: Literal[
        "MAIN_PEDESTRIAN",
        "VEHICLE_PARKING",
        "COLLEGE_ENTRANCE",
        "EXAM_HALL_CHECKPOINT",
        "DISMISSAL_PICKUP",
        "RESTRICTED_DOOR",
    ] = "MAIN_PEDESTRIAN"
    direction_mode: Literal["BIDIRECTIONAL", "ENTRY_ONLY", "EXIT_ONLY"] = "BIDIRECTIONAL"
    enforce_financial_clearance: bool = False
    enforce_deprivation_check: bool = False
    enforce_guardian_pickup: bool = False
    enforce_early_exit_pass: bool = False
    school_day_end_local_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    device_serial: str | None = Field(default=None, max_length=64)
    is_active: bool = True


class GatePatchRequest(BaseModel):
    campus_id: UUID | None = None
    building_id: UUID | None = None
    room_id: UUID | None = None
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    gate_type: Literal[
        "MAIN_PEDESTRIAN",
        "VEHICLE_PARKING",
        "COLLEGE_ENTRANCE",
        "EXAM_HALL_CHECKPOINT",
        "DISMISSAL_PICKUP",
        "RESTRICTED_DOOR",
    ] | None = None
    direction_mode: Literal["BIDIRECTIONAL", "ENTRY_ONLY", "EXIT_ONLY"] | None = None
    enforce_financial_clearance: bool | None = None
    enforce_deprivation_check: bool | None = None
    enforce_guardian_pickup: bool | None = None
    enforce_early_exit_pass: bool | None = None
    school_day_end_local_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    device_serial: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None


class AccessPassCreateRequest(BaseModel):
    subject_type: Literal["STUDENT", "STAFF", "VISITOR", "VEHICLE", "EARLY_EXIT"]
    student_id: UUID | None = None
    user_id: UUID | None = None
    assigned_room_id: UUID | None = None
    seat_number: str | None = Field(default=None, max_length=24)
    vehicle_plate: str | None = Field(default=None, max_length=40)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    valid_hours: int | None = Field(default=None, ge=1, le=8760)
    reason_notes: str | None = Field(default=None, max_length=1000)


class AccessPassPatchRequest(BaseModel):
    assigned_room_id: UUID | None = None
    seat_number: str | None = Field(default=None, max_length=24)
    vehicle_plate: str | None = Field(default=None, max_length=40)
    valid_until: datetime | None = None
    status: Literal["ACTIVE", "SUSPENDED", "EXPIRED", "USED"] | None = None
    reason_notes: str | None = Field(default=None, max_length=1000)


class PickupEscortCreateRequest(BaseModel):
    student_id: UUID
    full_name: str = Field(min_length=2, max_length=200)
    relation_ar: str = Field(min_length=2, max_length=80)
    phone: str = Field(min_length=5, max_length=48)
    national_id_masked: str | None = Field(default=None, max_length=48)
    photo_url: str | None = Field(default=None, max_length=500)
    pickup_pin: str = Field(min_length=4, max_length=6, pattern=r"^\d{4,6}$")


class PickupEscortPatchRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    relation_ar: str | None = Field(default=None, min_length=2, max_length=80)
    phone: str | None = Field(default=None, min_length=5, max_length=48)
    national_id_masked: str | None = Field(default=None, max_length=48)
    pickup_pin: str | None = Field(default=None, min_length=4, max_length=6, pattern=r"^\d{4,6}$")
    is_active: bool | None = None


class GateVerifyScanRequest(BaseModel):
    qr_token: str = Field(min_length=2, max_length=512)
    direction: Literal["ENTRY", "EXIT"] = "ENTRY"
    scan_method: Literal["QR_BADGE", "BIOMETRIC", "PIN_OTP", "MANUAL_GUARD"] = "QR_BADGE"
    escort_qr_token: str | None = Field(default=None, max_length=512)
    escort_pin: str | None = Field(default=None, max_length=16)
    client_event_uuid: str | None = Field(default=None, max_length=96)
    local_time_hhmm: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")


class VisitorCheckInRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    phone: str = Field(min_length=5, max_length=48)
    national_id: str | None = Field(default=None, max_length=64)
    visitor_type: Literal["PARENT", "GUEST", "CONTRACTOR", "OFFICIAL"] = "GUEST"
    host_org_unit_id: UUID | None = None
    purpose: str = Field(min_length=2, max_length=500)
    vehicle_plate: str | None = Field(default=None, max_length=40)
    entry_gate_id: UUID | None = None


class SecurityIncidentCreateRequest(BaseModel):
    gate_id: UUID | None = None
    room_id: UUID | None = None
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] = "MEDIUM"
    category: str = Field(default="UNAUTHORIZED_ACCESS", min_length=2, max_length=64)
    title: str = Field(min_length=3, max_length=240)
    description: str | None = Field(default=None, max_length=2000)


class SecurityIncidentPatchRequest(BaseModel):
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] | None = None
    status: Literal["OPEN", "INVESTIGATING", "RESOLVED"] | None = None
    description: str | None = Field(default=None, max_length=2000)


# ------------------------------------------------------------------
# 1. Overview & Compact Lookups
# ------------------------------------------------------------------
@facilities_security_router.get("/overview")
async def get_facilities_security_overview(
    campus_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_any_security_read),
) -> dict[str, Any]:
    campus_filter_bld = "AND campus_id = CAST(:cid AS uuid)" if campus_id else ""
    campus_filter_gate = "AND g.campus_id = CAST(:cid AS uuid)" if campus_id else ""
    params: dict[str, Any] = {"cid": str(campus_id)} if campus_id else {}

    bld_count = int(
        (
            await db.execute(
                text(f"SELECT COUNT(*) FROM facility_buildings WHERE is_active = TRUE {campus_filter_bld}"),
                params,
            )
        ).scalar_one()
    )

    room_stats = (
        await db.execute(
            text(
                f"""
                SELECT COUNT(*)::int AS rooms_count,
                       COALESCE(SUM(r.seating_capacity), 0)::int AS total_seating_capacity,
                       COALESCE(SUM(r.exam_capacity), 0)::int AS total_exam_capacity,
                       COUNT(*) FILTER (WHERE r.room_type = 'EXAM_HALL')::int AS exam_halls_count,
                       COUNT(*) FILTER (WHERE r.room_type IN ('SCIENCE_LAB', 'COMPUTER_LAB'))::int AS labs_count
                FROM facility_rooms r
                JOIN facility_buildings b ON b.id = r.building_id
                WHERE r.is_active = TRUE
                  {"AND b.campus_id = CAST(:cid AS uuid)" if campus_id else ""}
                """
            ),
            params,
        )
    ).mappings().one()

    gates_count = int(
        (
            await db.execute(
                text(f"SELECT COUNT(*) FROM security_gates g WHERE g.is_active = TRUE {campus_filter_gate}"),
                params,
            )
        ).scalar_one()
    )

    active_passes_count = int(
        (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM security_access_passes
                    WHERE status = 'ACTIVE'
                      AND (valid_until IS NULL OR valid_until >= NOW())
                    """
                )
            )
        ).scalar_one()
    )

    active_visitors_count = int(
        (
            await db.execute(
                text("SELECT COUNT(*) FROM security_visitors WHERE status IN ('INSIDE', 'OVERSTAYED')")
            )
        ).scalar_one()
    )

    open_incidents_count = int(
        (
            await db.execute(
                text("SELECT COUNT(*) FROM security_incidents WHERE status IN ('OPEN', 'INVESTIGATING')")
            )
        ).scalar_one()
    )

    # Live campus muster: today's GRANTED ENTRY minus EXIT across students & staff
    muster = (
        await db.execute(
            text(
                """
                WITH today_logs AS (
                    SELECT
                        COALESCE(student_id::text, user_id::text) AS person_key,
                        direction,
                        scanned_at,
                        ROW_NUMBER() OVER (
                            PARTITION BY COALESCE(student_id::text, user_id::text)
                            ORDER BY scanned_at DESC
                        ) AS rn
                    FROM security_gate_logs
                    WHERE decision = 'GRANTED'
                      AND scanned_at >= DATE_TRUNC('day', NOW())
                      AND COALESCE(student_id::text, user_id::text) IS NOT NULL
                )
                SELECT COUNT(*) FILTER (WHERE rn = 1 AND direction = 'ENTRY')::int AS inside_persons
                FROM today_logs
                """
            )
        )
    ).mappings().one()
    inside_persons = int(muster["inside_persons"] or 0)

    today_scans = (
        await db.execute(
            text(
                """
                SELECT
                    COUNT(*) FILTER (WHERE decision = 'GRANTED')::int AS granted_today,
                    COUNT(*) FILTER (WHERE decision <> 'GRANTED')::int AS denied_today
                FROM security_gate_logs
                WHERE scanned_at >= DATE_TRUNC('day', NOW())
                """
            )
        )
    ).mappings().one()

    return {
        "tenant_slug": tenant.slug,
        "sector": _sector_facility_labels(tenant.institution_type),
        "kpis": {
            "buildings_count": bld_count,
            "rooms_count": int(room_stats["rooms_count"] or 0),
            "total_seating_capacity": int(room_stats["total_seating_capacity"] or 0),
            "total_exam_capacity": int(room_stats["total_exam_capacity"] or 0),
            "exam_halls_count": int(room_stats["exam_halls_count"] or 0),
            "labs_count": int(room_stats["labs_count"] or 0),
            "gates_count": gates_count,
            "active_passes_count": active_passes_count,
            "active_visitors_count": active_visitors_count,
            "currently_inside_students_staff": inside_persons,
            "currently_inside_total": inside_persons + active_visitors_count,
            "open_incidents_count": open_incidents_count,
            "today_granted_scans": int(today_scans["granted_today"] or 0),
            "today_denied_scans": int(today_scans["denied_today"] or 0),
        },
    }


@facilities_security_router.get("/lookups")
async def get_facilities_lookups(
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_any_security_read),
) -> dict[str, Any]:
    campuses = (
        await db.execute(
            text("SELECT id::text, code, name_ar, name_en FROM campuses ORDER BY created_at ASC")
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
                SELECT id::text, admission_no, full_name_ar, full_name_en, status
                FROM students
                WHERE status = 'ACTIVE'
                ORDER BY full_name_ar ASC
                LIMIT 500
                """
            )
        )
    ).mappings().all()
    staff_users = (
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
    return {
        "campuses": [dict(r) for r in campuses],
        "org_units": [dict(r) for r in org_units],
        "students": [dict(r) for r in students],
        "staff_users": [dict(r) for r in staff_users],
    }


# ------------------------------------------------------------------
# 2. Buildings CRUD
# ------------------------------------------------------------------
@facilities_security_router.get("/buildings")
async def list_buildings(
    campus_id: UUID | None = Query(default=None),
    org_unit_id: UUID | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_any_security_read),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if not include_inactive:
        conds.append("b.is_active = TRUE")
    if campus_id:
        conds.append("b.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)
    if org_unit_id:
        conds.append("b.org_unit_id = CAST(:oid AS uuid)")
        params["oid"] = str(org_unit_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT b.id::text, b.campus_id::text, b.org_unit_id::text,
                       b.code, b.name_ar, b.name_en, b.floors_count,
                       b.gender_policy, b.is_active, b.created_at, b.updated_at,
                       ou.code AS org_unit_code, ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en,
                       c.name_ar AS campus_name_ar, c.name_en AS campus_name_en,
                       COUNT(r.id)::int AS rooms_count,
                       COALESCE(SUM(r.seating_capacity), 0)::int AS total_seating_capacity,
                       COALESCE(SUM(r.exam_capacity), 0)::int AS total_exam_capacity
                FROM facility_buildings b
                LEFT JOIN org_units ou ON ou.id = b.org_unit_id
                LEFT JOIN campuses c ON c.id = b.campus_id
                LEFT JOIN facility_rooms r ON r.building_id = b.id AND r.is_active = TRUE
                WHERE {' AND '.join(conds)}
                GROUP BY b.id, ou.code, ou.name_ar, ou.name_en, c.name_ar, c.name_en
                ORDER BY b.code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            **dict(r),
            "created_at": _iso(r["created_at"]),
            "updated_at": _iso(r["updated_at"]),
        }
        for r in rows
    ]


@facilities_security_router.post("/buildings", status_code=status.HTTP_201_CREATED)
async def create_building(
    payload: BuildingCreateRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_facilities_manage),
) -> dict[str, Any]:
    code = payload.code.strip().upper()
    dup = (
        await db.execute(text("SELECT id FROM facility_buildings WHERE UPPER(code) = :c"), {"c": code})
    ).first()
    if dup:
        raise HTTPException(status_code=409, detail=f"Building code '{code}' already exists.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO facility_buildings (
                    campus_id, org_unit_id, code, name_ar, name_en,
                    floors_count, gender_policy, is_active
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:oid AS uuid), :code, :name_ar, :name_en,
                    :floors, :gp, :active
                )
                RETURNING id::text, campus_id::text, org_unit_id::text, code,
                          name_ar, name_en, floors_count, gender_policy,
                          is_active, created_at, updated_at
                """
            ),
            {
                "cid": str(payload.campus_id) if payload.campus_id else None,
                "oid": str(payload.org_unit_id) if payload.org_unit_id else None,
                "code": code,
                "name_ar": payload.name_ar.strip(),
                "name_en": payload.name_en.strip(),
                "floors": payload.floors_count,
                "gp": payload.gender_policy,
                "active": payload.is_active,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "created_at": _iso(row["created_at"]), "updated_at": _iso(row["updated_at"])}


@facilities_security_router.patch("/buildings/{building_id}")
async def patch_building(
    building_id: UUID,
    payload: BuildingPatchRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_facilities_manage),
) -> dict[str, Any]:
    updates = ["updated_at = NOW()"]
    params: dict[str, Any] = {"bid": str(building_id)}
    data = payload.model_dump(exclude_unset=True)
    for col in ("name_ar", "name_en", "floors_count", "gender_policy", "is_active"):
        if col in data:
            updates.append(f"{col} = :{col}")
            params[col] = data[col].strip() if isinstance(data[col], str) else data[col]
    if "code" in data and data["code"]:
        updates.append("code = :code")
        params["code"] = data["code"].strip().upper()
    if "campus_id" in data:
        updates.append("campus_id = CAST(:campus_id AS uuid)")
        params["campus_id"] = str(data["campus_id"]) if data["campus_id"] else None
    if "org_unit_id" in data:
        updates.append("org_unit_id = CAST(:org_unit_id AS uuid)")
        params["org_unit_id"] = str(data["org_unit_id"]) if data["org_unit_id"] else None

    row = (
        await db.execute(
            text(
                f"""
                UPDATE facility_buildings
                SET {', '.join(updates)}
                WHERE id = CAST(:bid AS uuid)
                RETURNING id::text, campus_id::text, org_unit_id::text, code,
                          name_ar, name_en, floors_count, gender_policy,
                          is_active, created_at, updated_at
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Building not found.")
    await db.commit()
    return {**dict(row), "created_at": _iso(row["created_at"]), "updated_at": _iso(row["updated_at"])}


@facilities_security_router.delete("/buildings/{building_id}")
async def delete_building(
    building_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_facilities_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("DELETE FROM facility_buildings WHERE id = CAST(:bid AS uuid) RETURNING id::text, code"),
            {"bid": str(building_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Building not found.")
    await db.commit()
    return {"deleted": True, "id": row["id"], "code": row["code"]}


# ------------------------------------------------------------------
# 3. Rooms / Halls / Labs / Control Rooms CRUD
# ------------------------------------------------------------------
@facilities_security_router.get("/rooms")
async def list_rooms(
    building_id: UUID | None = Query(default=None),
    org_unit_id: UUID | None = Query(default=None),
    room_type: str | None = Query(default=None),
    access_level: str | None = Query(default=None),
    maintenance_status: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_any_security_read),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if not include_inactive:
        conds.append("r.is_active = TRUE")
    if building_id:
        conds.append("r.building_id = CAST(:bid AS uuid)")
        params["bid"] = str(building_id)
    if org_unit_id:
        conds.append("r.org_unit_id = CAST(:oid AS uuid)")
        params["oid"] = str(org_unit_id)
    if room_type:
        conds.append("r.room_type = :rt")
        params["rt"] = room_type.strip().upper()
    if access_level:
        conds.append("r.access_level = :al")
        params["al"] = access_level.strip().upper()
    if maintenance_status:
        conds.append("r.maintenance_status = :ms")
        params["ms"] = maintenance_status.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT r.id::text, r.building_id::text, r.org_unit_id::text,
                       r.room_code, r.name_ar, r.name_en, r.room_type,
                       r.floor_number, r.seating_capacity, r.exam_capacity,
                       r.equipment_tags, r.access_level, r.maintenance_status,
                       r.is_active, r.created_at, r.updated_at,
                       b.code AS building_code, b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       ou.code AS org_unit_code, ou.name_ar AS org_unit_name_ar, ou.name_en AS org_unit_name_en
                FROM facility_rooms r
                JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN org_units ou ON ou.id = r.org_unit_id
                WHERE {' AND '.join(conds)}
                ORDER BY b.code ASC, r.floor_number ASC, r.room_code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            **dict(r),
            "equipment_tags": list(r["equipment_tags"] or []),
            "created_at": _iso(r["created_at"]),
            "updated_at": _iso(r["updated_at"]),
        }
        for r in rows
    ]


@facilities_security_router.post("/rooms", status_code=status.HTTP_201_CREATED)
async def create_room(
    payload: RoomCreateRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_facilities_manage),
) -> dict[str, Any]:
    room_code = payload.room_code.strip().upper()
    dup = (
        await db.execute(
            text(
                """
                SELECT id FROM facility_rooms
                WHERE building_id = CAST(:bid AS uuid) AND UPPER(room_code) = :rc
                """
            ),
            {"bid": str(payload.building_id), "rc": room_code},
        )
    ).first()
    if dup:
        raise HTTPException(status_code=409, detail=f"Room '{room_code}' already exists in this building.")

    tags = [str(t).strip() for t in payload.equipment_tags if str(t).strip()]
    row = (
        await db.execute(
            text(
                """
                INSERT INTO facility_rooms (
                    building_id, org_unit_id, room_code, name_ar, name_en,
                    room_type, floor_number, seating_capacity, exam_capacity,
                    equipment_tags, access_level, maintenance_status, is_active
                )
                VALUES (
                    CAST(:bid AS uuid), CAST(:oid AS uuid), :rc, :name_ar, :name_en,
                    :rt, :fl, :seat, :exam, CAST(:tags AS jsonb), :al, :ms, :active
                )
                RETURNING id::text, building_id::text, org_unit_id::text, room_code,
                          name_ar, name_en, room_type, floor_number, seating_capacity,
                          exam_capacity, equipment_tags, access_level, maintenance_status,
                          is_active, created_at, updated_at
                """
            ),
            {
                "bid": str(payload.building_id),
                "oid": str(payload.org_unit_id) if payload.org_unit_id else None,
                "rc": room_code,
                "name_ar": payload.name_ar.strip(),
                "name_en": payload.name_en.strip(),
                "rt": payload.room_type,
                "fl": payload.floor_number,
                "seat": payload.seating_capacity,
                "exam": payload.exam_capacity,
                "tags": json.dumps(tags),
                "al": payload.access_level,
                "ms": payload.maintenance_status,
                "active": payload.is_active,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "equipment_tags": list(row["equipment_tags"] or []),
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
    }


@facilities_security_router.patch("/rooms/{room_id}")
async def patch_room(
    room_id: UUID,
    payload: RoomPatchRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_facilities_manage),
) -> dict[str, Any]:
    updates = ["updated_at = NOW()"]
    params: dict[str, Any] = {"rid": str(room_id)}
    data = payload.model_dump(exclude_unset=True)
    for col in (
        "name_ar",
        "name_en",
        "room_type",
        "floor_number",
        "seating_capacity",
        "exam_capacity",
        "access_level",
        "maintenance_status",
        "is_active",
    ):
        if col in data:
            updates.append(f"{col} = :{col}")
            params[col] = data[col].strip() if isinstance(data[col], str) else data[col]
    if "room_code" in data and data["room_code"]:
        updates.append("room_code = :room_code")
        params["room_code"] = data["room_code"].strip().upper()
    if "building_id" in data and data["building_id"]:
        updates.append("building_id = CAST(:building_id AS uuid)")
        params["building_id"] = str(data["building_id"])
    if "org_unit_id" in data:
        updates.append("org_unit_id = CAST(:org_unit_id AS uuid)")
        params["org_unit_id"] = str(data["org_unit_id"]) if data["org_unit_id"] else None
    if "equipment_tags" in data and data["equipment_tags"] is not None:
        updates.append("equipment_tags = CAST(:equipment_tags AS jsonb)")
        params["equipment_tags"] = json.dumps(
            [str(t).strip() for t in data["equipment_tags"] if str(t).strip()]
        )

    row = (
        await db.execute(
            text(
                f"""
                UPDATE facility_rooms
                SET {', '.join(updates)}
                WHERE id = CAST(:rid AS uuid)
                RETURNING id::text, building_id::text, org_unit_id::text, room_code,
                          name_ar, name_en, room_type, floor_number, seating_capacity,
                          exam_capacity, equipment_tags, access_level, maintenance_status,
                          is_active, created_at, updated_at
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Room not found.")
    await db.commit()
    return {
        **dict(row),
        "equipment_tags": list(row["equipment_tags"] or []),
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
    }


@facilities_security_router.delete("/rooms/{room_id}")
async def delete_room(
    room_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_facilities_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("DELETE FROM facility_rooms WHERE id = CAST(:rid AS uuid) RETURNING id::text, room_code"),
            {"rid": str(room_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Room not found.")
    await db.commit()
    return {"deleted": True, "id": row["id"], "room_code": row["room_code"]}


# ------------------------------------------------------------------
# 4. Security Gates CRUD
# ------------------------------------------------------------------
@facilities_security_router.get("/gates")
async def list_gates(
    campus_id: UUID | None = Query(default=None),
    building_id: UUID | None = Query(default=None),
    gate_type: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_any_security_read),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if not include_inactive:
        conds.append("g.is_active = TRUE")
    if campus_id:
        conds.append("g.campus_id = CAST(:cid AS uuid)")
        params["cid"] = str(campus_id)
    if building_id:
        conds.append("g.building_id = CAST(:bid AS uuid)")
        params["bid"] = str(building_id)
    if gate_type:
        conds.append("g.gate_type = :gt")
        params["gt"] = gate_type.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT g.id::text, g.campus_id::text, g.building_id::text, g.room_id::text,
                       g.gate_code, g.name_ar, g.name_en, g.gate_type, g.direction_mode,
                       g.enforce_financial_clearance, g.enforce_deprivation_check,
                       g.enforce_guardian_pickup, g.enforce_early_exit_pass,
                       g.school_day_end_local_time, g.device_serial, g.is_active,
                       g.created_at, g.updated_at,
                       b.code AS building_code, b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en, r.access_level AS room_access_level
                FROM security_gates g
                LEFT JOIN facility_buildings b ON b.id = g.building_id
                LEFT JOIN facility_rooms r ON r.id = g.room_id
                WHERE {' AND '.join(conds)}
                ORDER BY g.gate_code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            **dict(r),
            "created_at": _iso(r["created_at"]),
            "updated_at": _iso(r["updated_at"]),
        }
        for r in rows
    ]


@facilities_security_router.post("/gates", status_code=status.HTTP_201_CREATED)
async def create_gate(
    payload: GateCreateRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_facilities_manage),
) -> dict[str, Any]:
    gate_code = payload.gate_code.strip().upper()
    dup = (
        await db.execute(text("SELECT id FROM security_gates WHERE UPPER(gate_code) = :gc"), {"gc": gate_code})
    ).first()
    if dup:
        raise HTTPException(status_code=409, detail=f"Gate code '{gate_code}' already exists.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO security_gates (
                    campus_id, building_id, room_id, gate_code, name_ar, name_en,
                    gate_type, direction_mode, enforce_financial_clearance,
                    enforce_deprivation_check, enforce_guardian_pickup,
                    enforce_early_exit_pass, school_day_end_local_time,
                    device_serial, is_active
                )
                VALUES (
                    CAST(:cid AS uuid), CAST(:bid AS uuid), CAST(:rid AS uuid),
                    :gc, :name_ar, :name_en, :gt, :dm, :efc, :edc, :egp, :eeep,
                    :end_t, :serial, :active
                )
                RETURNING id::text, campus_id::text, building_id::text, room_id::text,
                          gate_code, name_ar, name_en, gate_type, direction_mode,
                          enforce_financial_clearance, enforce_deprivation_check,
                          enforce_guardian_pickup, enforce_early_exit_pass,
                          school_day_end_local_time, device_serial, is_active,
                          created_at, updated_at
                """
            ),
            {
                "cid": str(payload.campus_id) if payload.campus_id else None,
                "bid": str(payload.building_id) if payload.building_id else None,
                "rid": str(payload.room_id) if payload.room_id else None,
                "gc": gate_code,
                "name_ar": payload.name_ar.strip(),
                "name_en": payload.name_en.strip(),
                "gt": payload.gate_type,
                "dm": payload.direction_mode,
                "efc": payload.enforce_financial_clearance,
                "edc": payload.enforce_deprivation_check,
                "egp": payload.enforce_guardian_pickup,
                "eeep": payload.enforce_early_exit_pass,
                "end_t": payload.school_day_end_local_time,
                "serial": payload.device_serial.strip() if payload.device_serial else None,
                "active": payload.is_active,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "created_at": _iso(row["created_at"]), "updated_at": _iso(row["updated_at"])}


@facilities_security_router.patch("/gates/{gate_id}")
async def patch_gate(
    gate_id: UUID,
    payload: GatePatchRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_facilities_manage),
) -> dict[str, Any]:
    updates = ["updated_at = NOW()"]
    params: dict[str, Any] = {"gid": str(gate_id)}
    data = payload.model_dump(exclude_unset=True)
    for col in (
        "name_ar",
        "name_en",
        "gate_type",
        "direction_mode",
        "enforce_financial_clearance",
        "enforce_deprivation_check",
        "enforce_guardian_pickup",
        "enforce_early_exit_pass",
        "school_day_end_local_time",
        "device_serial",
        "is_active",
    ):
        if col in data:
            updates.append(f"{col} = :{col}")
            params[col] = data[col].strip() if isinstance(data[col], str) else data[col]
    for fk_col in ("campus_id", "building_id", "room_id"):
        if fk_col in data:
            updates.append(f"{fk_col} = CAST(:{fk_col} AS uuid)")
            params[fk_col] = str(data[fk_col]) if data[fk_col] else None

    row = (
        await db.execute(
            text(
                f"""
                UPDATE security_gates
                SET {', '.join(updates)}
                WHERE id = CAST(:gid AS uuid)
                RETURNING id::text, campus_id::text, building_id::text, room_id::text,
                          gate_code, name_ar, name_en, gate_type, direction_mode,
                          enforce_financial_clearance, enforce_deprivation_check,
                          enforce_guardian_pickup, enforce_early_exit_pass,
                          school_day_end_local_time, device_serial, is_active,
                          created_at, updated_at
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Security gate not found.")
    await db.commit()
    return {**dict(row), "created_at": _iso(row["created_at"]), "updated_at": _iso(row["updated_at"])}


@facilities_security_router.delete("/gates/{gate_id}")
async def delete_gate(
    gate_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_facilities_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("DELETE FROM security_gates WHERE id = CAST(:gid AS uuid) RETURNING id::text, gate_code"),
            {"gid": str(gate_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Security gate not found.")
    await db.commit()
    return {"deleted": True, "id": row["id"], "gate_code": row["gate_code"]}


# ------------------------------------------------------------------
# 5. Smart Access Passes & Printable QR PDF Badges
# ------------------------------------------------------------------
def _format_pass_row(row: dict[str, Any], tenant_slug: str) -> dict[str, Any]:
    signed_qr, _, exp_ts = sign_campus_qr_token(
        tenant_slug=tenant_slug,
        subject_type=row["subject_type"],
        entity_id=row["id"],
        valid_until=row.get("valid_until"),
    )
    return {
        **row,
        "valid_from": _iso(row.get("valid_from")),
        "valid_until": _iso(row.get("valid_until")),
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
        "signed_qr_token": signed_qr,
        "qr_exp_unix": exp_ts,
    }


@facilities_security_router.get("/passes")
async def list_access_passes(
    subject_type: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    student_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_any_security_read),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if subject_type:
        conds.append("p.subject_type = :st")
        params["st"] = subject_type.strip().upper()
    if status_filter:
        conds.append("p.status = :sf")
        params["sf"] = status_filter.strip().upper()
    if student_id:
        conds.append("p.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT p.id::text, p.subject_type, p.student_id::text, p.user_id::text,
                       p.assigned_room_id::text, p.seat_number, p.pass_code,
                       p.hmac_token_hint, p.vehicle_plate, p.valid_from, p.valid_until,
                       p.status, p.approved_by_user_id::text, p.reason_notes,
                       p.created_at, p.updated_at,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       u.full_name_ar AS staff_name_ar, u.full_name_en AS staff_name_en, u.username AS staff_username,
                       r.room_code AS assigned_room_code, r.name_ar AS assigned_room_name_ar, r.name_en AS assigned_room_name_en
                FROM security_access_passes p
                LEFT JOIN students s ON s.id = p.student_id
                LEFT JOIN users u ON u.id = p.user_id
                LEFT JOIN facility_rooms r ON r.id = p.assigned_room_id
                WHERE {' AND '.join(conds)}
                ORDER BY p.created_at DESC
                LIMIT 300
                """
            ),
            params,
        )
    ).mappings().all()

    return [_format_pass_row(dict(r), tenant.slug) for r in rows]


async def _resolve_latest_student_exam_seat(
    db: AsyncSession,
    student_id: str | None,
) -> dict[str, Any] | None:
    """Dynamically resolves a student's latest active P11 exam seat & room assignment."""
    if not student_id:
        return None
    has_tbl = (
        await db.execute(text("SELECT to_regclass('public.exam_seat_assignments') IS NOT NULL"))
    ).scalar_one()
    if not has_tbl:
        return None
    row = (
        await db.execute(
            text(
                """
                SELECT sa.room_id::text AS room_id, sa.seat_number, sa.eligibility_flag,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       e.id::text AS exam_session_id, e.course_code, e.exam_title_ar,
                       e.exam_title_en, e.exam_date::text AS exam_date
                FROM exam_seat_assignments sa
                JOIN exam_timetable_sessions e ON e.id = sa.exam_session_id
                JOIN facility_rooms r ON r.id = sa.room_id
                LEFT JOIN facility_buildings b ON b.id = r.building_id
                WHERE sa.student_id = CAST(:sid AS uuid)
                  AND e.status NOT IN ('CANCELLED', 'ARCHIVED')
                ORDER BY (e.exam_date >= CURRENT_DATE) DESC, e.exam_date ASC, sa.created_at DESC
                LIMIT 1
                """
            ),
            {"sid": str(student_id)},
        )
    ).mappings().first()
    return dict(row) if row else None


async def _evaluate_student_eligibility_flags(
    db: AsyncSession,
    student_id: str | None,
) -> dict[str, Any]:
    """Computes live financial hold & attendance deprivation (DN) flags for gate/proctor verification."""
    if not student_id:
        return {
            "financial_hold": False,
            "overdue_balance": 0.0,
            "overdue_count": 0,
            "attendance_deprivation_dn": False,
            "deprived_courses": [],
            "overall_status": "ELIGIBLE",
        }
    overdue_bal = 0.0
    overdue_cnt = 0
    has_inv = (
        await db.execute(text("SELECT to_regclass('public.student_invoices') IS NOT NULL"))
    ).scalar_one()
    if has_inv:
        fin = (
            await db.execute(
                text(
                    """
                    SELECT
                        COALESCE(SUM(GREATEST(net_amount - paid_amount - credited_amount, 0)), 0) AS overdue_balance,
                        COUNT(*)::int AS overdue_count
                    FROM student_invoices
                    WHERE student_id = CAST(:sid AS uuid)
                      AND status NOT IN ('PAID', 'VOIDED', 'CANCELLED', 'DRAFT')
                      AND (net_amount - paid_amount - credited_amount) > 0
                      AND (status = 'OVERDUE' OR due_date < CURRENT_DATE)
                    """
                ),
                {"sid": str(student_id)},
            )
        ).mappings().one()
        overdue_bal = float(fin["overdue_balance"] or 0)
        overdue_cnt = int(fin["overdue_count"] or 0)

    deprived_courses: list[str] = []
    try:
        dn_report = await build_deprivation_report(
            db,
            student_id=UUID(str(student_id)),
            status_filter="DEPRIVED_DN",
        )
        dn_rows = dn_report.get("rows") or []
        deprived_courses = [f"{r['course_code']} ({r['absence_percent']}%)" for r in dn_rows[:5]]
    except Exception:
        deprived_courses = []

    fin_hold = overdue_bal > 0
    dn_flag = len(deprived_courses) > 0
    overall = "FINANCIAL_HOLD" if fin_hold else ("ATTENDANCE_DN" if dn_flag else "ELIGIBLE")
    return {
        "financial_hold": fin_hold,
        "overdue_balance": round(overdue_bal, 2),
        "overdue_count": overdue_cnt,
        "attendance_deprivation_dn": dn_flag,
        "deprived_courses": deprived_courses,
        "overall_status": overall,
    }


async def revoke_active_passes_for_subject(
    db: AsyncSession,
    *,
    student_id: str | UUID | None = None,
    user_id: str | UUID | None = None,
    reason: str | None = None,
) -> int:
    """Automatically invalidates active campus passes when a student/staff record is withdrawn, graduated, or deactivated."""
    if not student_id and not user_id:
        return 0
    has_tbl = (
        await db.execute(text("SELECT to_regclass('public.security_access_passes') IS NOT NULL"))
    ).scalar_one()
    if not has_tbl:
        return 0
    note_suffix = f" [Auto-revoked: {reason}]" if reason else " [Auto-revoked]"
    if student_id:
        res = await db.execute(
            text(
                """
                UPDATE security_access_passes
                SET status = 'SUSPENDED',
                    reason_notes = COALESCE(reason_notes, '') || :note,
                    updated_at = NOW()
                WHERE student_id = CAST(:sid AS uuid)
                  AND status = 'ACTIVE'
                """
            ),
            {"sid": str(student_id), "note": note_suffix},
        )
        return int(res.rowcount or 0)
    res = await db.execute(
        text(
            """
            UPDATE security_access_passes
            SET status = 'SUSPENDED',
                reason_notes = COALESCE(reason_notes, '') || :note,
                updated_at = NOW()
            WHERE user_id = CAST(:uid AS uuid)
              AND status = 'ACTIVE'
            """
        ),
        {"uid": str(user_id), "note": note_suffix},
    )
    return int(res.rowcount or 0)


@facilities_security_router.post("/passes", status_code=status.HTTP_201_CREATED)
async def create_access_pass(
    payload: AccessPassCreateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_passes_manage),
) -> dict[str, Any]:
    if payload.subject_type in {"STUDENT", "EARLY_EXIT"} and not payload.student_id:
        raise HTTPException(
            status_code=400,
            detail=f"student_id is required for subject_type '{payload.subject_type}'.",
        )
    if payload.subject_type == "STAFF" and not payload.user_id:
        raise HTTPException(status_code=400, detail="user_id is required for STAFF passes.")

    # Dynamically resolve P11 exam seat & hall when creating a Student pass without explicit override
    eff_room_id = str(payload.assigned_room_id) if payload.assigned_room_id else None
    eff_seat_no = payload.seat_number.strip() if payload.seat_number else None
    if payload.subject_type == "STUDENT" and payload.student_id and not eff_room_id:
        latest_seat = await _resolve_latest_student_exam_seat(db, str(payload.student_id))
        if latest_seat:
            eff_room_id = latest_seat["room_id"]
            if not eff_seat_no:
                eff_seat_no = latest_seat["seat_number"]

    valid_from = payload.valid_from or datetime.now(timezone.utc)
    if payload.valid_until is not None:
        valid_until = payload.valid_until
    elif payload.valid_hours is not None:
        valid_until = valid_from + timedelta(hours=payload.valid_hours)
    elif payload.subject_type == "EARLY_EXIT":
        valid_until = valid_from + timedelta(hours=8)
    else:
        valid_until = valid_from + timedelta(days=365)

    pass_id = str(uuid4())
    prefix_map = {
        "STUDENT": "STD",
        "STAFF": "STF",
        "VISITOR": "VIS",
        "VEHICLE": "VEH",
        "EARLY_EXIT": "EEX",
    }
    pass_code = f"PASS-{prefix_map[payload.subject_type]}-{secrets.token_hex(4).upper()}"
    signed_qr, sig_hint, exp_ts = sign_campus_qr_token(
        tenant_slug=tenant.slug,
        subject_type=payload.subject_type,
        entity_id=pass_id,
        valid_until=valid_until,
    )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO security_access_passes (
                    id, subject_type, student_id, user_id, assigned_room_id,
                    seat_number, pass_code, hmac_token_hint, vehicle_plate,
                    valid_from, valid_until, status, approved_by_user_id, reason_notes
                )
                VALUES (
                    CAST(:id AS uuid), :stype, CAST(:sid AS uuid), CAST(:uid AS uuid),
                    CAST(:rid AS uuid), :seat, :code, :hint, :plate,
                    :vfrom, :vuntil, 'ACTIVE', CAST(:approver AS uuid), :notes
                )
                RETURNING id::text, subject_type, student_id::text, user_id::text,
                          assigned_room_id::text, seat_number, pass_code, hmac_token_hint,
                          vehicle_plate, valid_from, valid_until, status,
                          approved_by_user_id::text, reason_notes, created_at, updated_at
                """
            ),
            {
                "id": pass_id,
                "stype": payload.subject_type,
                "sid": str(payload.student_id) if payload.student_id else None,
                "uid": str(payload.user_id) if payload.user_id else None,
                "rid": eff_room_id,
                "seat": eff_seat_no,
                "code": pass_code,
                "hint": sig_hint,
                "plate": payload.vehicle_plate.strip().upper() if payload.vehicle_plate else None,
                "vfrom": valid_from,
                "vuntil": valid_until,
                "approver": user.user_id,
                "notes": payload.reason_notes.strip() if payload.reason_notes else None,
            },
        )
    ).mappings().one()
    await db.commit()

    return {
        **dict(row),
        "valid_from": _iso(row["valid_from"]),
        "valid_until": _iso(row["valid_until"]),
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
        "signed_qr_token": signed_qr,
        "qr_exp_unix": exp_ts,
        "qr_data_uri": generate_qr_data_uri(signed_qr, box_size=5, border=2),
    }


@facilities_security_router.patch("/passes/{pass_id}")
async def patch_access_pass(
    pass_id: UUID,
    payload: AccessPassPatchRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_passes_manage),
) -> dict[str, Any]:
    updates = ["updated_at = NOW()"]
    params: dict[str, Any] = {"pid": str(pass_id)}
    data = payload.model_dump(exclude_unset=True)
    if "assigned_room_id" in data:
        updates.append("assigned_room_id = CAST(:assigned_room_id AS uuid)")
        params["assigned_room_id"] = str(data["assigned_room_id"]) if data["assigned_room_id"] else None
    for col in ("seat_number", "vehicle_plate", "valid_until", "status", "reason_notes"):
        if col in data:
            updates.append(f"{col} = :{col}")
            params[col] = data[col].strip() if isinstance(data[col], str) else data[col]

    row = (
        await db.execute(
            text(
                f"""
                UPDATE security_access_passes
                SET {', '.join(updates)}
                WHERE id = CAST(:pid AS uuid)
                RETURNING id::text, subject_type, student_id::text, user_id::text,
                          assigned_room_id::text, seat_number, pass_code, hmac_token_hint,
                          vehicle_plate, valid_from, valid_until, status,
                          approved_by_user_id::text, reason_notes, created_at, updated_at
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Access pass not found.")
    await db.commit()
    return _format_pass_row(dict(row), tenant.slug)


@facilities_security_router.post("/passes/{pass_id}/revoke")
async def revoke_access_pass(
    pass_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_passes_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                UPDATE security_access_passes
                SET status = 'SUSPENDED', updated_at = NOW()
                WHERE id = CAST(:pid AS uuid)
                RETURNING id::text, pass_code, status
                """
            ),
            {"pid": str(pass_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Access pass not found.")
    await db.commit()
    return dict(row)


@facilities_security_router.get("/passes/{pass_id}/badge.pdf")
async def download_access_pass_badge_pdf(
    pass_id: UUID,
    request: Request,
    locale: str = Query(default="ar", pattern="^(ar|en)$"),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_any_security_read),
) -> Response:
    row = (
        await db.execute(
            text(
                """
                SELECT p.id::text, p.subject_type, p.student_id::text, p.user_id::text,
                       p.assigned_room_id::text, p.seat_number, p.pass_code,
                       p.vehicle_plate, p.valid_from, p.valid_until, p.status, p.reason_notes,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       u.full_name_ar AS staff_name_ar, u.full_name_en AS staff_name_en, u.username AS staff_username,
                       r.room_code AS assigned_room_code, r.name_ar AS assigned_room_name_ar, r.name_en AS assigned_room_name_en,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en
                FROM security_access_passes p
                LEFT JOIN students s ON s.id = p.student_id
                LEFT JOIN users u ON u.id = p.user_id
                LEFT JOIN facility_rooms r ON r.id = p.assigned_room_id
                LEFT JOIN facility_buildings b ON b.id = r.building_id
                WHERE p.id = CAST(:pid AS uuid)
                LIMIT 1
                """
            ),
            {"pid": str(pass_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Access pass not found.")

    signed_qr, sig_hint, _ = sign_campus_qr_token(
        tenant_slug=tenant.slug,
        subject_type=row["subject_type"],
        entity_id=row["id"],
        valid_until=row["valid_until"],
    )
    qr_uri = generate_qr_data_uri(signed_qr, box_size=6, border=2)

    is_ar = locale == "ar"
    # Dynamically resolve P11 exam seat/hall if not explicitly set on the pass
    eff_room_code = row["assigned_room_code"]
    eff_room_name = row["assigned_room_name_ar"] if is_ar else row["assigned_room_name_en"]
    eff_seat_no = row["seat_number"]
    eff_room_id = row["assigned_room_id"]
    if row["subject_type"] == "STUDENT" and row["student_id"] and not eff_room_id:
        live_seat = await _resolve_latest_student_exam_seat(db, row["student_id"])
        if live_seat:
            eff_room_id = live_seat["room_id"]
            eff_room_code = live_seat["room_code"]
            eff_room_name = live_seat["room_name_ar"] if is_ar else live_seat["room_name_en"]
            if not eff_seat_no:
                eff_seat_no = live_seat["seat_number"]

    elig_flags = (
        await _evaluate_student_eligibility_flags(db, row["student_id"])
        if row["student_id"]
        else None
    )

    holder_name = (
        (row["student_name_ar"] if is_ar else row["student_name_en"])
        or (row["staff_name_ar"] if is_ar else row["staff_name_en"])
        or row["vehicle_plate"]
        or row["pass_code"]
    )
    is_exam_permit = bool(eff_room_id and row["subject_type"] == "STUDENT")
    is_early_exit = row["subject_type"] == "EARLY_EXIT"

    if is_early_exit:
        title_ar = "تصريح خروج مبكر إلكتروني"
        title_en = "Approved Digital Early-Exit Pass"
    elif is_exam_permit:
        title_ar = "بطاقة دخول قاعة الاختبار والهوية الذكية"
        title_en = "Exam Hall Clearance & Smart Campus ID"
    elif row["subject_type"] == "STAFF":
        title_ar = "بطاقة دخول الكادر الأكاديمي والإداري"
        title_en = "Faculty & Staff Smart Access Badge"
    elif row["subject_type"] == "VEHICLE":
        title_ar = "تصريح دخول مركبة للحرم"
        title_en = "Campus Vehicle Access Permit"
    else:
        title_ar = "البطاقة الجامعية / المدرسية الذكية (QR)"
        title_en = "Cryptographic Smart Campus ID Badge"

    kv: list[tuple[str, str]] = [
        ("رقم التصريح / Pass Code", str(row["pass_code"])),
        ("النوع / Category", humanize_enum_value(row["subject_type"], locale=locale)),
        ("الحالة / Status", humanize_enum_value(row["status"], locale=locale)),
        ("الاسم / Holder", str(holder_name)),
    ]
    if row["admission_no"]:
        kv.append(("الرقم الأكاديمي / ID No.", str(row["admission_no"])))
    if eff_room_code or eff_room_name:
        room_lbl = format_room_display(eff_room_code, eff_room_name)
        kv.append(("القاعة المخصصة / Assigned Hall", room_lbl))
    if eff_seat_no:
        kv.append(("رقم المقعد / Seat No.", str(eff_seat_no)))
    if elig_flags is not None:
        kv.append(
            (
                "حالة الأهلية / Eligibility",
                humanize_enum_value(elig_flags["overall_status"], locale=locale),
            )
        )
    if row["vehicle_plate"]:
        kv.append(("لوحة المركبة / Vehicle Plate", str(row["vehicle_plate"])))
    if row["valid_until"]:
        kv.append(("صالح حتى / Valid Until", _iso(row["valid_until"])[:16].replace("T", " ") + " UTC"))
    if row["reason_notes"]:
        kv.append(("ملاحظات / Notes", str(row["reason_notes"])))

    qr_pad_side = "padding-left" if is_ar else "padding-right"
    body_html = f"""
    <table role="presentation" style="width:100%;border-collapse:collapse;margin-top:8pt;border:1.5pt solid #3730A3;border-radius:10pt;background:#f8fafc;page-break-inside:avoid;">
      <tr>
        <td style="padding:11pt 13pt;vertical-align:middle;{qr_pad_side}:12pt;">
          <div style="font-size:10.5pt;font-weight:700;color:#3730A3;margin-bottom:4pt;">
            {html.escape("التحقق التشفيري للبوابات (HMAC-SHA256 Anti-Forgery Gate QR)" if is_ar else "Cryptographic Gatekeeper QR (HMAC-SHA256 Signed)")}
          </div>
          <div style="font-size:8.6pt;color:#334155;line-height:1.55;">
            {html.escape("امسح الرمز عبر جهاز حارس البوابة أو نقطة قاعة الاختبار للتحقق الفوري من الصلاحية والذمة المالية والأهلية الأكاديمية." if is_ar else "Scan at any campus gate or exam-hall checkpoint for instant cryptographic, financial, and academic clearance verification.")}
          </div>
          <div style="margin-top:8pt;font-family:'DejaVu Sans Mono',monospace;font-size:7.6pt;color:#475569;background:#e2e8f0;padding:4pt 8pt;border-radius:5pt;">
            <bdi dir="ltr" style="unicode-bidi:isolate;">SIG-HINT: {html.escape(sig_hint.upper())} | TENANT: {html.escape(tenant.slug.upper())}</bdi>
          </div>
        </td>
        <td style="width:120pt;padding:9pt;text-align:center;vertical-align:middle;">
          <div style="display:inline-block;background:#ffffff;padding:6pt;border:1pt solid #cbd5e1;border-radius:8pt;">
            <img src="{qr_uri}" alt="Gate QR" style="width:98pt;height:98pt;display:block;" />
            <div style="font-size:7.6pt;font-family:'DejaVu Sans Mono',monospace;color:#0f172a;margin-top:3pt;"><bdi dir="ltr">{html.escape(row['pass_code'])}</bdi></div>
          </div>
        </td>
      </tr>
    </table>
    """

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="CAMPUS_PASS_BADGE",
        title_en=title_en,
        title_ar=title_ar,
        locale=locale,
        issued_to=str(holder_name),
        document_no=str(row["pass_code"]),
        entity_id=str(row["id"]),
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
            "Content-Disposition": f'inline; filename="{row["pass_code"]}.pdf"',
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )


# ------------------------------------------------------------------
# 6. Authorized Guardian Pickup Escorts
# ------------------------------------------------------------------
@facilities_security_router.get("/pickup-escorts")
async def list_pickup_escorts(
    student_id: UUID | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_any_security_read),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if not include_inactive:
        conds.append("e.is_active = TRUE")
    if student_id:
        conds.append("e.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT e.id::text, e.student_id::text, e.full_name, e.relation_ar,
                       e.phone, e.national_id_masked, e.photo_url, e.qr_pass_code,
                       e.is_active, e.created_at, e.updated_at,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en
                FROM authorized_pickup_escorts e
                JOIN students s ON s.id = e.student_id
                WHERE {' AND '.join(conds)}
                ORDER BY e.created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        signed_qr, _, _ = sign_campus_qr_token(
            tenant_slug=tenant.slug,
            subject_type="ESCORT",
            entity_id=r["id"],
        )
        out.append(
            {
                **dict(r),
                "created_at": _iso(r["created_at"]),
                "updated_at": _iso(r["updated_at"]),
                "signed_qr_token": signed_qr,
            }
        )
    return out


@facilities_security_router.post("/pickup-escorts", status_code=status.HTTP_201_CREATED)
async def create_pickup_escort(
    payload: PickupEscortCreateRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_passes_manage),
) -> dict[str, Any]:
    escort_id = str(uuid4())
    qr_code = f"ESC-{secrets.token_hex(4).upper()}"
    pin_hash = hash_password(payload.pickup_pin.strip())

    row = (
        await db.execute(
            text(
                """
                INSERT INTO authorized_pickup_escorts (
                    id, student_id, full_name, relation_ar, phone,
                    national_id_masked, photo_url, pickup_pin_hash, qr_pass_code, is_active
                )
                VALUES (
                    CAST(:id AS uuid), CAST(:sid AS uuid), :fname, :rel, :phone,
                    :nid, :photo, :pin_hash, :qcode, TRUE
                )
                RETURNING id::text, student_id::text, full_name, relation_ar,
                          phone, national_id_masked, photo_url, qr_pass_code,
                          is_active, created_at, updated_at
                """
            ),
            {
                "id": escort_id,
                "sid": str(payload.student_id),
                "fname": payload.full_name.strip(),
                "rel": payload.relation_ar.strip(),
                "phone": payload.phone.strip(),
                "nid": payload.national_id_masked.strip() if payload.national_id_masked else None,
                "photo": payload.photo_url.strip() if payload.photo_url else None,
                "pin_hash": pin_hash,
                "qcode": qr_code,
            },
        )
    ).mappings().one()
    await db.commit()

    signed_qr, _, _ = sign_campus_qr_token(
        tenant_slug=tenant.slug,
        subject_type="ESCORT",
        entity_id=escort_id,
    )
    return {
        **dict(row),
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
        "signed_qr_token": signed_qr,
    }


@facilities_security_router.patch("/pickup-escorts/{escort_id}")
async def patch_pickup_escort(
    escort_id: UUID,
    payload: PickupEscortPatchRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_passes_manage),
) -> dict[str, Any]:
    updates = ["updated_at = NOW()"]
    params: dict[str, Any] = {"eid": str(escort_id)}
    data = payload.model_dump(exclude_unset=True)
    for col in ("full_name", "relation_ar", "phone", "national_id_masked", "is_active"):
        if col in data:
            updates.append(f"{col} = :{col}")
            params[col] = data[col].strip() if isinstance(data[col], str) else data[col]
    if "pickup_pin" in data and data["pickup_pin"]:
        updates.append("pickup_pin_hash = :pin_hash")
        params["pin_hash"] = hash_password(data["pickup_pin"].strip())

    row = (
        await db.execute(
            text(
                f"""
                UPDATE authorized_pickup_escorts
                SET {', '.join(updates)}
                WHERE id = CAST(:eid AS uuid)
                RETURNING id::text, student_id::text, full_name, relation_ar,
                          phone, national_id_masked, photo_url, qr_pass_code,
                          is_active, created_at, updated_at
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Authorized pickup escort not found.")
    await db.commit()
    signed_qr, _, _ = sign_campus_qr_token(
        tenant_slug=tenant.slug,
        subject_type="ESCORT",
        entity_id=row["id"],
    )
    return {
        **dict(row),
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
        "signed_qr_token": signed_qr,
    }


@facilities_security_router.delete("/pickup-escorts/{escort_id}")
async def delete_pickup_escort(
    escort_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_passes_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text("DELETE FROM authorized_pickup_escorts WHERE id = CAST(:eid AS uuid) RETURNING id::text"),
            {"eid": str(escort_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Authorized pickup escort not found.")
    await db.commit()
    return {"deleted": True, "id": row["id"]}


# ------------------------------------------------------------------
# 7. Real-Time & Offline-Idempotent Gatekeeper Verification
# ------------------------------------------------------------------
async def _log_gate_event(
    db: AsyncSession,
    *,
    gate_id: str,
    direction: str,
    subject_type: str,
    student_id: str | None,
    user_id: str | None,
    visitor_id: str | None,
    escort_id: str | None,
    scan_method: str,
    decision: str,
    denial_reason: str | None,
    client_event_uuid: str,
    scanned_by_user_id: str | None,
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                INSERT INTO security_gate_logs (
                    gate_id, direction, subject_type, student_id, user_id,
                    visitor_id, escort_id, scan_method, decision, denial_reason,
                    client_event_uuid, scanned_by_user_id
                )
                VALUES (
                    CAST(:gid AS uuid), :dir, :stype, CAST(:sid AS uuid), CAST(:uid AS uuid),
                    CAST(:vid AS uuid), CAST(:eid AS uuid), :method, :dec, :reason,
                    :ev_uuid, CAST(:scanner AS uuid)
                )
                RETURNING id::text, gate_id::text, direction, subject_type,
                          student_id::text, user_id::text, visitor_id::text,
                          escort_id::text, scan_method, decision, denial_reason,
                          client_event_uuid, scanned_by_user_id::text, scanned_at
                """
            ),
            {
                "gid": gate_id,
                "dir": direction,
                "stype": subject_type,
                "sid": student_id,
                "uid": user_id,
                "vid": visitor_id,
                "eid": escort_id,
                "method": scan_method,
                "dec": decision,
                "reason": denial_reason,
                "ev_uuid": client_event_uuid,
                "scanner": scanned_by_user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {**dict(row), "scanned_at": _iso(row["scanned_at"])}


@facilities_security_router.post("/gates/{gate_id}/verify-scan")
async def verify_gate_scan(
    gate_id: UUID,
    payload: GateVerifyScanRequest,
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_gate_scan),
) -> dict[str, Any]:
    ev_uuid = (
        (payload.client_event_uuid or "").strip()
        or (request.headers.get("X-Idempotency-Key") or "").strip()
        or (request.headers.get("Idempotency-Key") or "").strip()
        or str(uuid4())
    )[:96]

    # 1. Strict Idempotency Check (`client_event_uuid`)
    existing_log = (
        await db.execute(
            text(
                """
                SELECT id::text, gate_id::text, direction, subject_type,
                       student_id::text, user_id::text, visitor_id::text,
                       escort_id::text, scan_method, decision, denial_reason,
                       client_event_uuid, scanned_by_user_id::text, scanned_at
                FROM security_gate_logs
                WHERE client_event_uuid = :ev
                LIMIT 1
                """
            ),
            {"ev": ev_uuid},
        )
    ).mappings().first()
    if existing_log:
        dec = existing_log["decision"]
        return {
            "allowed": dec == "GRANTED",
            "decision": dec,
            "reason_ar": existing_log["denial_reason"] or ("تم السماح بالعبور" if dec == "GRANTED" else dec),
            "reason_en": existing_log["denial_reason"] or ("Access granted" if dec == "GRANTED" else dec),
            "idempotent_replay": True,
            "log": {**dict(existing_log), "scanned_at": _iso(existing_log["scanned_at"])},
        }

    # 2. Fetch Gate & Linked Room Metadata
    gate = (
        await db.execute(
            text(
                """
                SELECT g.id::text, g.gate_code, g.name_ar, g.name_en, g.gate_type,
                       g.direction_mode, g.room_id::text, g.building_id::text,
                       g.enforce_financial_clearance, g.enforce_deprivation_check,
                       g.enforce_guardian_pickup, g.enforce_early_exit_pass,
                       g.school_day_end_local_time, g.is_active,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       r.room_type, r.access_level AS room_access_level
                FROM security_gates g
                LEFT JOIN facility_rooms r ON r.id = g.room_id
                WHERE g.id = CAST(:gid AS uuid)
                LIMIT 1
                """
            ),
            {"gid": str(gate_id)},
        )
    ).mappings().first()
    if not gate:
        raise HTTPException(status_code=404, detail="Security gate not found.")
    if not gate["is_active"]:
        raise HTTPException(status_code=400, detail="Security gate is inactive.")

    raw_token = payload.qr_token.strip()
    decision = "GRANTED"
    reason_ar = "تم التحقق والموافقة على العبور بنجاح."
    reason_en = "Clearance verified. Access granted."

    subject_type = "UNKNOWN"
    student_id: str | None = None
    staff_user_id: str | None = None
    visitor_id: str | None = None
    escort_id: str | None = None
    subject_info: dict[str, Any] = {}
    escort_info: dict[str, Any] | None = None
    pass_row: dict[str, Any] | None = None
    visitor_row: dict[str, Any] | None = None

    # 3. Cryptographic Anti-Forgery QR Verification or Pass Code Resolution
    if raw_token.startswith("eduerp-pass://"):
        verified = verify_campus_qr_token(raw_token, expected_tenant_slug=tenant.slug)
        if verified is None:
            decision = "DENIED_INVALID_SIGNATURE"
            reason_ar = "توقيع البطاقة غير صالح أو منتهي الصلاحية أو تابع لمنشأة أخرى (تم رفض الرمز المزوّر)."
            reason_en = "Invalid, expired, or cross-tenant HMAC QR signature. Forged pass rejected."
        else:
            v_stype = verified["subject_type"]
            v_eid = verified["entity_id"]
            if v_stype == "VISITOR":
                vr = (
                    await db.execute(
                        text(
                            """
                            SELECT id::text, full_name, phone, visitor_type, purpose,
                                   vehicle_plate, qr_badge_code, status
                            FROM security_visitors
                            WHERE id = CAST(:vid AS uuid)
                            LIMIT 1
                            """
                        ),
                        {"vid": v_eid},
                    )
                ).mappings().first()
                if not vr:
                    decision = "DENIED_INVALID_SIGNATURE"
                    reason_ar = "بطاقة الزائر غير موجودة في سجلات المنشأة."
                    reason_en = "Visitor pass record not found in tenant registry."
                else:
                    visitor_row = dict(vr)
                    subject_type = "VISITOR"
                    visitor_id = visitor_row["id"]
                    subject_info = {
                        "type": "VISITOR",
                        "name_ar": visitor_row["full_name"],
                        "name_en": visitor_row["full_name"],
                        "code": visitor_row["qr_badge_code"],
                        "visitor_type": visitor_row["visitor_type"],
                    }
            else:
                pr = (
                    await db.execute(
                        text(
                            """
                            SELECT p.id::text, p.subject_type, p.student_id::text, p.user_id::text,
                                   p.assigned_room_id::text, p.seat_number, p.pass_code,
                                   p.vehicle_plate, p.valid_from, p.valid_until, p.status,
                                   s.admission_no, s.full_name_ar AS student_name_ar,
                                   s.full_name_en AS student_name_en, s.status AS student_status,
                                   u.full_name_ar AS staff_name_ar, u.full_name_en AS staff_name_en,
                                   u.is_active AS staff_active,
                                   r.room_code AS assigned_room_code, r.name_ar AS assigned_room_name_ar,
                                   r.name_en AS assigned_room_name_en
                            FROM security_access_passes p
                            LEFT JOIN students s ON s.id = p.student_id
                            LEFT JOIN users u ON u.id = p.user_id
                            LEFT JOIN facility_rooms r ON r.id = p.assigned_room_id
                            WHERE p.id = CAST(:pid AS uuid)
                            LIMIT 1
                            """
                        ),
                        {"pid": v_eid},
                    )
                ).mappings().first()
                if not pr or pr["subject_type"] != v_stype:
                    decision = "DENIED_INVALID_SIGNATURE"
                    reason_ar = "البطاقة غير مسجلة أو تم التلاعب بنوعها."
                    reason_en = "Access pass record mismatch or not found."
                else:
                    pass_row = dict(pr)
    else:
        # Lookup by plain pass_code / visitor qr_badge_code (for barcode wedge or manual guard)
        pr = (
            await db.execute(
                text(
                    """
                    SELECT p.id::text, p.subject_type, p.student_id::text, p.user_id::text,
                           p.assigned_room_id::text, p.seat_number, p.pass_code,
                           p.vehicle_plate, p.valid_from, p.valid_until, p.status,
                           s.admission_no, s.full_name_ar AS student_name_ar,
                           s.full_name_en AS student_name_en, s.status AS student_status,
                           u.full_name_ar AS staff_name_ar, u.full_name_en AS staff_name_en,
                           u.is_active AS staff_active,
                           r.room_code AS assigned_room_code, r.name_ar AS assigned_room_name_ar,
                           r.name_en AS assigned_room_name_en
                    FROM security_access_passes p
                    LEFT JOIN students s ON s.id = p.student_id
                    LEFT JOIN users u ON u.id = p.user_id
                    LEFT JOIN facility_rooms r ON r.id = p.assigned_room_id
                    WHERE p.pass_code = :code
                    LIMIT 1
                    """
                ),
                {"code": raw_token},
            )
        ).mappings().first()
        if pr:
            pass_row = dict(pr)
        else:
            vr = (
                await db.execute(
                    text(
                        """
                        SELECT id::text, full_name, phone, visitor_type, purpose,
                               vehicle_plate, qr_badge_code, status
                        FROM security_visitors
                        WHERE qr_badge_code = :code
                        LIMIT 1
                        """
                    ),
                    {"code": raw_token},
                )
            ).mappings().first()
            if vr:
                visitor_row = dict(vr)
                subject_type = "VISITOR"
                visitor_id = visitor_row["id"]
                subject_info = {
                    "type": "VISITOR",
                    "name_ar": visitor_row["full_name"],
                    "name_en": visitor_row["full_name"],
                    "code": visitor_row["qr_badge_code"],
                    "visitor_type": visitor_row["visitor_type"],
                }
            else:
                decision = "DENIED_INVALID_SIGNATURE"
                reason_ar = "رمز البطاقة غير معروف أو غير موقّع رقمياً."
                reason_en = "Unrecognized or unsigned QR/pass token."

    live_exam_seat: dict[str, Any] | None = None
    eligibility_flags: dict[str, Any] | None = None
    if pass_row:
        subject_type = pass_row["subject_type"]
        student_id = pass_row["student_id"]
        staff_user_id = pass_row["user_id"]
        if subject_type == "STUDENT" and student_id:
            if not pass_row.get("assigned_room_id"):
                live_exam_seat = await _resolve_latest_student_exam_seat(db, student_id)
                if live_exam_seat:
                    pass_row["assigned_room_id"] = live_exam_seat["room_id"]
                    pass_row["assigned_room_code"] = live_exam_seat["room_code"]
                    pass_row["assigned_room_name_ar"] = live_exam_seat["room_name_ar"]
                    pass_row["assigned_room_name_en"] = live_exam_seat["room_name_en"]
                    if not pass_row.get("seat_number"):
                        pass_row["seat_number"] = live_exam_seat["seat_number"]
            eligibility_flags = await _evaluate_student_eligibility_flags(db, student_id)
        subject_info = {
            "type": subject_type,
            "pass_code": pass_row["pass_code"],
            "admission_no": pass_row["admission_no"],
            "name_ar": pass_row["student_name_ar"] or pass_row["staff_name_ar"] or pass_row["vehicle_plate"] or pass_row["pass_code"],
            "name_en": pass_row["student_name_en"] or pass_row["staff_name_en"] or pass_row["vehicle_plate"] or pass_row["pass_code"],
            "assigned_room_code": pass_row["assigned_room_code"],
            "assigned_room_display": format_room_display(
                pass_row.get("assigned_room_code"), pass_row.get("assigned_room_name_ar")
            )
            if pass_row.get("assigned_room_code")
            else None,
            "seat_number": pass_row["seat_number"],
            "vehicle_plate": pass_row["vehicle_plate"],
            "eligibility_flags": eligibility_flags,
        }

    # 4. Pass & Subject Active Status Verification
    now_utc = datetime.now(timezone.utc)
    if decision == "GRANTED":
        if pass_row:
            v_until = pass_row.get("valid_until")
            if v_until and v_until.tzinfo is None:
                v_until = v_until.replace(tzinfo=timezone.utc)
            if pass_row["status"] != "ACTIVE" or (v_until is not None and v_until < now_utc):
                decision = "DENIED_SUSPENDED"
                reason_ar = f"البطاقة موقوفة أو منتهية الصلاحية ({pass_row['status']})."
                reason_en = f"Access pass is {pass_row['status']} or expired."
            elif student_id and pass_row.get("student_status") != "ACTIVE":
                decision = "DENIED_SUSPENDED"
                reason_ar = f"حالة الطالب غير نشطة ({pass_row.get('student_status')})."
                reason_en = f"Student account is not active ({pass_row.get('student_status')})."
            elif staff_user_id and pass_row.get("staff_active") is False:
                decision = "DENIED_SUSPENDED"
                reason_ar = "حساب الموظف غير مفعّل حالياً."
                reason_en = "Staff account is inactive."
        elif visitor_row:
            if visitor_row["status"] == "CHECKED_OUT" and payload.direction == "ENTRY":
                decision = "DENIED_SUSPENDED"
                reason_ar = "تصريح الزائر تم تسجيل خروجه مسبقاً."
                reason_en = "Visitor badge has already checked out."

    # 5. Restricted Door / Control Room Staff-Only Rule
    if decision == "GRANTED":
        is_restricted = (
            gate["gate_type"] == "RESTRICTED_DOOR"
            or gate["room_access_level"] == "STAFF_RESTRICTED"
            or gate["room_type"] == "CONTROL_ROOM"
        )
        if is_restricted and subject_type != "STAFF":
            decision = "DENIED_STAFF_ONLY"
            reason_ar = "منطقة محظورة مخصصة للهيئة الإدارية والكنترول فقط."
            reason_en = "Restricted area: Authorized staff access only."

    # 6. Financial Clearance Check (Overdue Unpaid Tuition Invoices)
    if decision == "GRANTED" and gate["enforce_financial_clearance"] and student_id:
        fin = (
            await db.execute(
                text(
                    """
                    SELECT
                        COALESCE(SUM(GREATEST(net_amount - paid_amount - credited_amount, 0)), 0) AS overdue_balance,
                        COUNT(*)::int AS overdue_count
                    FROM student_invoices
                    WHERE student_id = CAST(:sid AS uuid)
                      AND status NOT IN ('PAID', 'VOIDED', 'CANCELLED', 'DRAFT')
                      AND (net_amount - paid_amount - credited_amount) > 0
                      AND (status = 'OVERDUE' OR due_date < CURRENT_DATE)
                    """
                ),
                {"sid": student_id},
            )
        ).mappings().one()
        overdue_bal = float(fin["overdue_balance"] or 0)
        if overdue_bal > 0:
            decision = "DENIED_FINANCIAL_HOLD"
            reason_ar = f"موقوف مالياً: توجد رسوم متأخرة غير مسددة بمبلغ {overdue_bal:,.2f} ({fin['overdue_count']} فاتورة)."
            reason_en = f"Financial hold: Overdue unpaid balance of {overdue_bal:,.2f} ({fin['overdue_count']} invoice(s))."

    # 7. Academic Deprivation (DN) Check
    if decision == "GRANTED" and gate["enforce_deprivation_check"] and student_id:
        dn_report = await build_deprivation_report(
            db,
            student_id=UUID(student_id),
            status_filter="DEPRIVED_DN",
        )
        dn_rows = dn_report.get("rows") or []
        if dn_rows:
            courses_str = ", ".join(f"{r['course_code']} ({r['absence_percent']}%)" for r in dn_rows[:3])
            decision = "DENIED_DEPRIVED_DN"
            reason_ar = f"محروم من دخول الاختبار (DN) لتجاوز نسبة الغياب المسموحة في: {courses_str}."
            reason_en = f"Academically deprived (DN) due to excessive absence in: {courses_str}."

    # 8. Exam Hall Assignment Check
    if (
        decision == "GRANTED"
        and gate["gate_type"] == "EXAM_HALL_CHECKPOINT"
        and gate["room_id"]
        and subject_type == "STUDENT"
    ):
        assigned_room_id = pass_row.get("assigned_room_id") if pass_row else None
        if not assigned_room_id or str(assigned_room_id) != str(gate["room_id"]):
            decision = "DENIED_WRONG_EXAM_HALL"
            if pass_row and pass_row.get("assigned_room_code"):
                reason_ar = (
                    f"قاعة اختبار خاطئة: القاعة المخصصة للطالب هي {pass_row['assigned_room_code']} "
                    f"(مقعد {pass_row.get('seat_number') or '-'})."
                )
                reason_en = (
                    f"Wrong exam hall: Student is assigned to {pass_row['assigned_room_code']} "
                    f"(seat {pass_row.get('seat_number') or '-'})."
                )
            else:
                reason_ar = "لا يوجد تخصيص لقاعة الاختبار على بطاقة الطالب."
                reason_en = "No exam hall assignment found on student's pass."

    # 9. K-12 Early-Exit Pass Enforcement (during school hours on EXIT)
    used_early_exit_pass_id: str | None = None
    if (
        decision == "GRANTED"
        and gate["enforce_early_exit_pass"]
        and payload.direction == "EXIT"
        and student_id
    ):
        cutoff_hhmm = (gate["school_day_end_local_time"] or "13:30").strip()
        current_hhmm = (
            payload.local_time_hhmm.strip()
            if payload.local_time_hhmm
            else datetime.now(_TENANT_LOCAL_TZ).strftime("%H:%M")
        )
        if current_hhmm < cutoff_hhmm:
            if subject_type == "EARLY_EXIT" and pass_row:
                used_early_exit_pass_id = pass_row["id"]
            else:
                ee_row = (
                    await db.execute(
                        text(
                            """
                            SELECT id::text, pass_code
                            FROM security_access_passes
                            WHERE student_id = CAST(:sid AS uuid)
                              AND subject_type = 'EARLY_EXIT'
                              AND status = 'ACTIVE'
                              AND valid_from <= NOW()
                              AND (valid_until IS NULL OR valid_until >= NOW())
                            ORDER BY created_at DESC
                            LIMIT 1
                            """
                        ),
                        {"sid": student_id},
                    )
                ).mappings().first()
                if not ee_row:
                    decision = "DENIED_NO_EARLY_EXIT_PASS"
                    reason_ar = (
                        f"يُمنع خروج الطالب قبل انتهاء الدوام ({cutoff_hhmm}) "
                        f"بدون تصريح خروج مبكر إلكتروني معتمد (الوقت الحالي {current_hhmm})."
                    )
                    reason_en = (
                        f"Early exit before dismissal ({cutoff_hhmm}) blocked: "
                        f"No approved digital EARLY_EXIT pass (current time {current_hhmm})."
                    )
                else:
                    used_early_exit_pass_id = ee_row["id"]

    # 10. Kindergarten / Nursery Authorized Guardian Pickup Verification
    if (
        decision == "GRANTED"
        and gate["enforce_guardian_pickup"]
        and payload.direction == "EXIT"
        and student_id
    ):
        matched_escort: dict[str, Any] | None = None
        esc_qr = (payload.escort_qr_token or "").strip()
        esc_pin = (payload.escort_pin or "").strip()

        if esc_qr:
            if esc_qr.startswith("eduerp-pass://"):
                v_esc = verify_campus_qr_token(esc_qr, expected_tenant_slug=tenant.slug)
                if v_esc and v_esc["subject_type"] == "ESCORT":
                    er = (
                        await db.execute(
                            text(
                                """
                                SELECT id::text, student_id::text, full_name, relation_ar, phone
                                FROM authorized_pickup_escorts
                                WHERE id = CAST(:eid AS uuid)
                                  AND student_id = CAST(:sid AS uuid)
                                  AND is_active = TRUE
                                LIMIT 1
                                """
                            ),
                            {"eid": v_esc["entity_id"], "sid": student_id},
                        )
                    ).mappings().first()
                    if er:
                        matched_escort = dict(er)
            else:
                er = (
                    await db.execute(
                        text(
                            """
                            SELECT id::text, student_id::text, full_name, relation_ar, phone
                            FROM authorized_pickup_escorts
                            WHERE qr_pass_code = :qcode
                              AND student_id = CAST(:sid AS uuid)
                              AND is_active = TRUE
                            LIMIT 1
                            """
                        ),
                        {"qcode": esc_qr, "sid": student_id},
                    )
                ).mappings().first()
                if er:
                    matched_escort = dict(er)

        if matched_escort is None and esc_pin:
            candidates = (
                await db.execute(
                    text(
                        """
                        SELECT id::text, student_id::text, full_name, relation_ar, phone, pickup_pin_hash
                        FROM authorized_pickup_escorts
                        WHERE student_id = CAST(:sid AS uuid) AND is_active = TRUE
                        """
                    ),
                    {"sid": student_id},
                )
            ).mappings().all()
            for cand in candidates:
                if verify_password(esc_pin, cand["pickup_pin_hash"]):
                    matched_escort = {
                        "id": cand["id"],
                        "student_id": cand["student_id"],
                        "full_name": cand["full_name"],
                        "relation_ar": cand["relation_ar"],
                        "phone": cand["phone"],
                    }
                    break

        if matched_escort is None:
            decision = "DENIED_UNAUTHORIZED_ESCORT"
            reason_ar = "ممنوع تسليم الطفل: المستلم غير مدرج في قائمة المفوضين المعتمدين أو رمز الاستلام/PIN غير صحيح."
            reason_en = "Child release blocked: Escort QR/PIN does not match any active authorized guardian on student's whitelist."
        else:
            escort_id = matched_escort["id"]
            escort_info = matched_escort
            reason_ar = f"تم التحقق من هوية المفوض ({matched_escort['full_name']} - {matched_escort['relation_ar']}). يُسمح بالتسليم."
            reason_en = f"Authorized escort verified ({matched_escort['full_name']}). Safe child release granted."

    # Mark single-use early-exit pass as USED when granted
    if decision == "GRANTED" and used_early_exit_pass_id:
        await db.execute(
            text(
                "UPDATE security_access_passes SET status = 'USED', updated_at = NOW() WHERE id = CAST(:pid AS uuid)"
            ),
            {"pid": used_early_exit_pass_id},
        )

    # 11. Record Immutable Audit Log
    denial_text = None if decision == "GRANTED" else f"{reason_ar} | {reason_en}"
    log_row = await _log_gate_event(
        db,
        gate_id=str(gate_id),
        direction=payload.direction,
        subject_type=subject_type,
        student_id=student_id,
        user_id=staff_user_id,
        visitor_id=visitor_id,
        escort_id=escort_id,
        scan_method=payload.scan_method,
        decision=decision,
        denial_reason=denial_text,
        client_event_uuid=ev_uuid,
        scanned_by_user_id=user.user_id,
    )

    return {
        "allowed": decision == "GRANTED",
        "decision": decision,
        "reason_ar": reason_ar,
        "reason_en": reason_en,
        "idempotent_replay": False,
        "eligibility_flags": eligibility_flags,
        "resolved_exam_seat": live_exam_seat,
        "gate": {
            "id": gate["id"],
            "gate_code": gate["gate_code"],
            "name_ar": gate["name_ar"],
            "name_en": gate["name_en"],
            "gate_type": gate["gate_type"],
            "room_code": gate["room_code"],
        },
        "subject": subject_info,
        "escort": escort_info,
        "log": log_row,
    }


@facilities_security_router.get("/logs")
async def list_gate_logs(
    gate_id: UUID | None = Query(default=None),
    decision: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    limit: int = Query(default=60, ge=1, le=500),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_any_security_read),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {"lim": limit}
    if gate_id:
        conds.append("l.gate_id = CAST(:gid AS uuid)")
        params["gid"] = str(gate_id)
    if decision:
        conds.append("l.decision = :dec")
        params["dec"] = decision.strip().upper()
    if direction:
        conds.append("l.direction = :dir")
        params["dir"] = direction.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT l.id::text, l.gate_id::text, l.direction, l.subject_type,
                       l.student_id::text, l.user_id::text, l.visitor_id::text,
                       l.escort_id::text, l.scan_method, l.decision, l.denial_reason,
                       l.client_event_uuid, l.scanned_by_user_id::text, l.scanned_at,
                       g.gate_code, g.name_ar AS gate_name_ar, g.name_en AS gate_name_en,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       u.full_name_ar AS staff_name_ar, u.full_name_en AS staff_name_en,
                       v.full_name AS visitor_name,
                       e.full_name AS escort_name, e.relation_ar AS escort_relation_ar
                FROM security_gate_logs l
                JOIN security_gates g ON g.id = l.gate_id
                LEFT JOIN students s ON s.id = l.student_id
                LEFT JOIN users u ON u.id = l.user_id
                LEFT JOIN security_visitors v ON v.id = l.visitor_id
                LEFT JOIN authorized_pickup_escorts e ON e.id = l.escort_id
                WHERE {' AND '.join(conds)}
                ORDER BY l.scanned_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()

    return [{**dict(r), "scanned_at": _iso(r["scanned_at"])} for r in rows]


@facilities_security_router.get("/offline-clearance-manifest")
async def get_offline_clearance_manifest(
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_gate_scan),
) -> dict[str, Any]:
    """Compact offline gatekeeper cache manifest compliant with Phase P9.1 14-day offline lease."""
    gates = (
        await db.execute(
            text(
                """
                SELECT id::text, gate_code, name_ar, name_en, gate_type, direction_mode,
                       room_id::text, enforce_financial_clearance, enforce_deprivation_check,
                       enforce_guardian_pickup, enforce_early_exit_pass, school_day_end_local_time
                FROM security_gates
                WHERE is_active = TRUE
                ORDER BY gate_code ASC
                """
            )
        )
    ).mappings().all()

    # Pre-compute students with overdue unpaid balances
    overdue_students = {
        str(r["student_id"])
        for r in (
            await db.execute(
                text(
                    """
                    SELECT DISTINCT student_id::text AS student_id
                    FROM student_invoices
                    WHERE status NOT IN ('PAID', 'VOIDED', 'CANCELLED', 'DRAFT')
                      AND (net_amount - paid_amount - credited_amount) > 0
                      AND (status = 'OVERDUE' OR due_date < CURRENT_DATE)
                    """
                )
            )
        ).mappings().all()
    }

    dn_rep = await build_deprivation_report(db, status_filter="DEPRIVED_DN")
    dn_students = {str(r["student_id"]) for r in (dn_rep.get("rows") or [])}

    passes = (
        await db.execute(
            text(
                """
                SELECT p.id::text, p.subject_type, p.student_id::text, p.user_id::text,
                       p.assigned_room_id::text, p.seat_number, p.pass_code,
                       p.hmac_token_hint, p.valid_until, p.status,
                       s.admission_no, s.full_name_ar AS student_name_ar, s.full_name_en AS student_name_en,
                       u.full_name_ar AS staff_name_ar, u.full_name_en AS staff_name_en
                FROM security_access_passes p
                LEFT JOIN students s ON s.id = p.student_id
                LEFT JOIN users u ON u.id = p.user_id
                WHERE p.status = 'ACTIVE'
                  AND (p.valid_until IS NULL OR p.valid_until >= NOW())
                ORDER BY p.created_at DESC
                LIMIT 2000
                """
            )
        )
    ).mappings().all()

    escorts = (
        await db.execute(
            text(
                """
                SELECT id::text, student_id::text, full_name, relation_ar, qr_pass_code
                FROM authorized_pickup_escorts
                WHERE is_active = TRUE
                """
            )
        )
    ).mappings().all()

    return {
        "tenant_slug": tenant.slug,
        "institution_type": normalize_institution_type(tenant.institution_type),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "offline_lease_max_days": 14,
        "gates": [dict(g) for g in gates],
        "passes": [
            {
                **dict(p),
                "valid_until": _iso(p["valid_until"]),
                "has_financial_hold": bool(p["student_id"] and p["student_id"] in overdue_students),
                "has_dn_deprivation": bool(p["student_id"] and p["student_id"] in dn_students),
            }
            for p in passes
        ],
        "authorized_escorts": [dict(e) for e in escorts],
    }


# ------------------------------------------------------------------
# 8. Visitors Check-In / Check-Out & Printable Visitor Badge PDF
# ------------------------------------------------------------------
@facilities_security_router.get("/visitors")
async def list_visitors(
    status_filter: str | None = Query(default=None, alias="status"),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_any_security_read),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if status_filter:
        conds.append("v.status = :sf")
        params["sf"] = status_filter.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT v.id::text, v.full_name, v.phone, v.national_id, v.visitor_type,
                       v.host_org_unit_id::text, v.purpose, v.vehicle_plate,
                       v.qr_badge_code, v.entry_gate_id::text,
                       v.checked_in_at, v.checked_out_at, v.status,
                       ou.name_ar AS host_unit_name_ar, ou.name_en AS host_unit_name_en,
                       g.name_ar AS entry_gate_name_ar, g.name_en AS entry_gate_name_en
                FROM security_visitors v
                LEFT JOIN org_units ou ON ou.id = v.host_org_unit_id
                LEFT JOIN security_gates g ON g.id = v.entry_gate_id
                WHERE {' AND '.join(conds)}
                ORDER BY v.checked_in_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        exp = (r["checked_in_at"] or datetime.now(timezone.utc)) + timedelta(hours=16)
        signed_qr, _, _ = sign_campus_qr_token(
            tenant_slug=tenant.slug,
            subject_type="VISITOR",
            entity_id=r["id"],
            valid_until=exp,
        )
        out.append(
            {
                **dict(r),
                "checked_in_at": _iso(r["checked_in_at"]),
                "checked_out_at": _iso(r["checked_out_at"]),
                "signed_qr_token": signed_qr,
            }
        )
    return out


@facilities_security_router.post("/visitors/check-in", status_code=status.HTTP_201_CREATED)
async def check_in_visitor(
    payload: VisitorCheckInRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_gate_scan),
) -> dict[str, Any]:
    visitor_id = str(uuid4())
    badge_code = f"VIS-{secrets.token_hex(4).upper()}"
    now_utc = datetime.now(timezone.utc)
    signed_qr, _, _ = sign_campus_qr_token(
        tenant_slug=tenant.slug,
        subject_type="VISITOR",
        entity_id=visitor_id,
        valid_until=now_utc + timedelta(hours=16),
    )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO security_visitors (
                    id, full_name, phone, national_id, visitor_type,
                    host_org_unit_id, purpose, vehicle_plate,
                    qr_badge_code, entry_gate_id, status
                )
                VALUES (
                    CAST(:id AS uuid), :fname, :phone, :nid, :vtype,
                    CAST(:host AS uuid), :purpose, :plate,
                    :bcode, CAST(:egid AS uuid), 'INSIDE'
                )
                RETURNING id::text, full_name, phone, national_id, visitor_type,
                          host_org_unit_id::text, purpose, vehicle_plate,
                          qr_badge_code, entry_gate_id::text,
                          checked_in_at, checked_out_at, status
                """
            ),
            {
                "id": visitor_id,
                "fname": payload.full_name.strip(),
                "phone": payload.phone.strip(),
                "nid": payload.national_id.strip() if payload.national_id else None,
                "vtype": payload.visitor_type,
                "host": str(payload.host_org_unit_id) if payload.host_org_unit_id else None,
                "purpose": payload.purpose.strip(),
                "plate": payload.vehicle_plate.strip().upper() if payload.vehicle_plate else None,
                "bcode": badge_code,
                "egid": str(payload.entry_gate_id) if payload.entry_gate_id else None,
            },
        )
    ).mappings().one()

    if payload.entry_gate_id:
        await db.execute(
            text(
                """
                INSERT INTO security_gate_logs (
                    gate_id, direction, subject_type, visitor_id,
                    scan_method, decision, client_event_uuid, scanned_by_user_id
                )
                VALUES (
                    CAST(:gid AS uuid), 'ENTRY', 'VISITOR', CAST(:vid AS uuid),
                    'MANUAL_GUARD', 'GRANTED', :ev, CAST(:scanner AS uuid)
                )
                """
            ),
            {
                "gid": str(payload.entry_gate_id),
                "vid": visitor_id,
                "ev": f"vis-in-{visitor_id}",
                "scanner": user.user_id,
            },
        )
    await db.commit()

    return {
        **dict(row),
        "checked_in_at": _iso(row["checked_in_at"]),
        "checked_out_at": _iso(row["checked_out_at"]),
        "signed_qr_token": signed_qr,
    }


@facilities_security_router.post("/visitors/{visitor_id}/check-out")
async def check_out_visitor(
    visitor_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_gate_scan),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                UPDATE security_visitors
                SET status = 'CHECKED_OUT', checked_out_at = NOW()
                WHERE id = CAST(:vid AS uuid)
                RETURNING id::text, full_name, qr_badge_code, entry_gate_id::text,
                          checked_in_at, checked_out_at, status
                """
            ),
            {"vid": str(visitor_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Visitor record not found.")

    if row["entry_gate_id"]:
        await db.execute(
            text(
                """
                INSERT INTO security_gate_logs (
                    gate_id, direction, subject_type, visitor_id,
                    scan_method, decision, client_event_uuid, scanned_by_user_id
                )
                VALUES (
                    CAST(:gid AS uuid), 'EXIT', 'VISITOR', CAST(:vid AS uuid),
                    'MANUAL_GUARD', 'GRANTED', :ev, CAST(:scanner AS uuid)
                )
                ON CONFLICT (client_event_uuid) DO NOTHING
                """
            ),
            {
                "gid": row["entry_gate_id"],
                "vid": row["id"],
                "ev": f"vis-out-{row['id']}",
                "scanner": user.user_id,
            },
        )
    await db.commit()
    return {
        **dict(row),
        "checked_in_at": _iso(row["checked_in_at"]),
        "checked_out_at": _iso(row["checked_out_at"]),
    }


@facilities_security_router.get("/visitors/{visitor_id}/badge.pdf")
async def download_visitor_badge_pdf(
    visitor_id: UUID,
    locale: str = Query(default="ar", pattern="^(ar|en)$"),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_any_security_read),
) -> Response:
    row = (
        await db.execute(
            text(
                """
                SELECT v.id::text, v.full_name, v.phone, v.national_id, v.visitor_type,
                       v.purpose, v.vehicle_plate, v.qr_badge_code,
                       v.checked_in_at, v.status,
                       ou.name_ar AS host_unit_name_ar, ou.name_en AS host_unit_name_en
                FROM security_visitors v
                LEFT JOIN org_units ou ON ou.id = v.host_org_unit_id
                WHERE v.id = CAST(:vid AS uuid)
                LIMIT 1
                """
            ),
            {"vid": str(visitor_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Visitor not found.")

    exp = (row["checked_in_at"] or datetime.now(timezone.utc)) + timedelta(hours=16)
    signed_qr, sig_hint, _ = sign_campus_qr_token(
        tenant_slug=tenant.slug,
        subject_type="VISITOR",
        entity_id=row["id"],
        valid_until=exp,
    )
    qr_uri = generate_qr_data_uri(signed_qr, box_size=6, border=2)
    is_ar = locale == "ar"

    kv: list[tuple[str, str]] = [
        ("رقم تصريح الزائر / Visitor Badge", str(row["qr_badge_code"])),
        ("اسم الزائر / Visitor Name", str(row["full_name"])),
        ("الفئة / Visitor Type", str(row["visitor_type"])),
        ("الهاتف / Phone", str(row["phone"])),
        ("الغرض من الزيارة / Purpose", str(row["purpose"])),
    ]
    if row["host_unit_name_ar"] or row["host_unit_name_en"]:
        kv.append(
            (
                "الجهة المستضيفة / Host Unit",
                str(row["host_unit_name_ar"] if is_ar else row["host_unit_name_en"]),
            )
        )
    if row["vehicle_plate"]:
        kv.append(("لوحة المركبة / Vehicle Plate", str(row["vehicle_plate"])))
    kv.append(("وقت الدخول / Checked In", (_iso(row["checked_in_at"]) or "")[:16].replace("T", " ")))

    qr_pad_side = "padding-left" if is_ar else "padding-right"
    body_html = f"""
    <table role="presentation" style="width:100%;border-collapse:collapse;margin-top:8pt;border:1.5pt solid #0D9488;border-radius:10pt;background:#f0fdfa;page-break-inside:avoid;">
      <tr>
        <td style="padding:11pt 13pt;vertical-align:middle;{qr_pad_side}:12pt;">
          <div style="font-size:10.5pt;font-weight:700;color:#0f766e;margin-bottom:4pt;">
            {html.escape("تصريح زيارة مؤقت — موقّع رقمياً" if is_ar else "Temporary Visitor Pass — Cryptographically Signed")}
          </div>
          <div style="font-size:8.6pt;color:#334155;line-height:1.55;">
            {html.escape("يرجى إبراز هذا التصريح طوال فترة التواجد داخل الحرم وتسجيل الخروج عند البوابة قبل المغادرة." if is_ar else "Display this pass visibly while on campus and scan out at the security gate upon departure.")}
          </div>
          <div style="margin-top:8pt;font-family:'DejaVu Sans Mono',monospace;font-size:7.6pt;color:#475569;">
            <bdi dir="ltr" style="unicode-bidi:isolate;">SIG: {html.escape(sig_hint.upper())} | BADGE: {html.escape(row['qr_badge_code'])}</bdi>
          </div>
        </td>
        <td style="width:118pt;padding:9pt;text-align:center;vertical-align:middle;">
          <div style="display:inline-block;background:#ffffff;padding:6pt;border:1pt solid #99f6e4;border-radius:8pt;">
            <img src="{qr_uri}" alt="Visitor QR" style="width:96pt;height:96pt;display:block;" />
          </div>
        </td>
      </tr>
    </table>
    """

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="VISITOR_GATE_PASS",
        title_en="Campus Visitor Gate Pass",
        title_ar="تصريح دخول زائر للحرم",
        locale=locale,
        issued_to=str(row["full_name"]),
        document_no=str(row["qr_badge_code"]),
        entity_id=str(row["id"]),
        key_values=kv,
        body_html=body_html,
        include_signatures=False,
        show_accountant_signature=False,
        record_verification=True,
        created_by=user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{row["qr_badge_code"]}.pdf"',
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )


# ------------------------------------------------------------------
# 9. Security Incidents CRUD
# ------------------------------------------------------------------
@facilities_security_router.get("/incidents")
async def list_security_incidents(
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_any_security_read),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if status_filter:
        conds.append("i.status = :sf")
        params["sf"] = status_filter.strip().upper()
    if severity:
        conds.append("i.severity = :sev")
        params["sev"] = severity.strip().upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT i.id::text, i.gate_id::text, i.room_id::text, i.severity,
                       i.category, i.title, i.description, i.status,
                       i.reported_by_user_id::text, i.resolved_at, i.created_at, i.updated_at,
                       g.name_ar AS gate_name_ar, g.name_en AS gate_name_en,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       u.full_name_ar AS reporter_name_ar, u.full_name_en AS reporter_name_en
                FROM security_incidents i
                LEFT JOIN security_gates g ON g.id = i.gate_id
                LEFT JOIN facility_rooms r ON r.id = i.room_id
                LEFT JOIN users u ON u.id = i.reported_by_user_id
                WHERE {' AND '.join(conds)}
                ORDER BY i.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            **dict(r),
            "resolved_at": _iso(r["resolved_at"]),
            "created_at": _iso(r["created_at"]),
            "updated_at": _iso(r["updated_at"]),
        }
        for r in rows
    ]


@facilities_security_router.post("/incidents", status_code=status.HTTP_201_CREATED)
async def create_security_incident(
    payload: SecurityIncidentCreateRequest,
    db: AsyncSession = Depends(get_tenant_db),
    user: AuthenticatedUser = Depends(_require_incidents_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                INSERT INTO security_incidents (
                    gate_id, room_id, severity, category, title, description,
                    status, reported_by_user_id
                )
                VALUES (
                    CAST(:gid AS uuid), CAST(:rid AS uuid), :sev, :cat, :title, :desc,
                    'OPEN', CAST(:rep AS uuid)
                )
                RETURNING id::text, gate_id::text, room_id::text, severity,
                          category, title, description, status,
                          reported_by_user_id::text, resolved_at, created_at, updated_at
                """
            ),
            {
                "gid": str(payload.gate_id) if payload.gate_id else None,
                "rid": str(payload.room_id) if payload.room_id else None,
                "sev": payload.severity,
                "cat": payload.category.strip().upper(),
                "title": payload.title.strip(),
                "desc": payload.description.strip() if payload.description else None,
                "rep": user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        **dict(row),
        "resolved_at": _iso(row["resolved_at"]),
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
    }


@facilities_security_router.patch("/incidents/{incident_id}")
async def patch_security_incident(
    incident_id: UUID,
    payload: SecurityIncidentPatchRequest,
    db: AsyncSession = Depends(get_tenant_db),
    _user: AuthenticatedUser = Depends(_require_incidents_manage),
) -> dict[str, Any]:
    updates = ["updated_at = NOW()"]
    params: dict[str, Any] = {"iid": str(incident_id)}
    data = payload.model_dump(exclude_unset=True)
    if "severity" in data:
        updates.append("severity = :severity")
        params["severity"] = data["severity"]
    if "description" in data:
        updates.append("description = :description")
        params["description"] = data["description"].strip() if data["description"] else None
    if "status" in data:
        updates.append("status = :status")
        params["status"] = data["status"]
        if data["status"] == "RESOLVED":
            updates.append("resolved_at = COALESCE(resolved_at, NOW())")
        else:
            updates.append("resolved_at = NULL")

    row = (
        await db.execute(
            text(
                f"""
                UPDATE security_incidents
                SET {', '.join(updates)}
                WHERE id = CAST(:iid AS uuid)
                RETURNING id::text, gate_id::text, room_id::text, severity,
                          category, title, description, status,
                          reported_by_user_id::text, resolved_at, created_at, updated_at
                """
            ),
            params,
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Security incident not found.")
    await db.commit()
    return {
        **dict(row),
        "resolved_at": _iso(row["resolved_at"]),
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
    }
