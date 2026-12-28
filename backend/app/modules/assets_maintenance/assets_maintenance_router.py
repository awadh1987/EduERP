"""Phase P15 — Facility Fixed Assets, Lab Equipment Custody (Wired to Phase-P12 Clearance),
Textbook & Uniform Store Inventory, and Scan-to-Report QR Classroom/Hall Maintenance Helpdesk.

Router prefix: `/api/v1/assets-maintenance`

Features:
  1. Fixed Assets & Straight-Line Book Value:
     - `GET /overview`, `GET /assets`, `POST /assets`, `PATCH /assets/{asset_id}`
     - Live straight-line `accumulated_depreciation` and `net_book_value`
     - Branded WeasyPrint bilingual `GET /assets/register.pdf`
  2. Lab & Equipment Custody (Wired live to Phase-P12 `LABS` / `LABS_CUSTODY` Clearance Hold):
     - `GET /custody`
     - `POST /custody/checkout` (`409 ASSET_ALREADY_IN_CUSTODY` / `409 ASSET_NOT_OPERATIONAL`)
     - `POST /custody/{custody_id}/return` (`DAMAGED_UNSETTLED` when `damage_fee_due > 0`)
     - `POST /custody/{custody_id}/settle-damage` (clears damage fee -> `RETURNED`)
  3. Textbook, Uniform & Spare-Parts Store:
     - `GET /store/items`, `POST /store/items`
     - `GET /store/movements`, `POST /store/movements`
       (`409 INSUFFICIENT_STORE_STOCK` + idempotent replay on `client_event_uuid`)
  4. Scan-to-Report QR Room Maintenance Helpdesk Bound to Phase-P10 `facility_rooms`:
     - `GET /rooms/{room_id}/qr-token` (HMAC-SHA256 tenant-bound Room QR token)
     - `GET /rooms/{room_id}/qr-plaque.pdf` (printable WeasyPrint Room QR Plaque)
     - `POST /tickets/scan-report` (verifies HMAC -> `403 INVALID_ROOM_QR_TOKEN` on tamper/cross-tenant)
     - `GET /tickets`, `POST /tickets`, `PATCH /tickets/{ticket_id}/status`
"""
from __future__ import annotations

import hashlib
import hmac
import html
import os
import secrets
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import parse_qs, urlparse
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import normalize_institution_type
from app.core.security import AuthenticatedUser, get_current_user, has_permission
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant, settings
from app.modules.documents.pdf_engine import (
    format_room_display,
    generate_qr_data_uri,
    humanize_enum_value,
    render_branded_pdf,
)

assets_maintenance_router = APIRouter(
    prefix="/api/v1/assets-maintenance",
    tags=["Fixed Assets, Lab Custody, Store & QR Maintenance (P15)"],
)

_ADMIN_ROLES: frozenset[str] = frozenset(
    {"SUPER_ADMIN", "SCHOOL_ADMIN", "PRINCIPAL", "ADMIN", "OWNER", "PLATFORM_SUPER_ADMIN"}
)

AssetCategoryLiteral = Literal[
    "LAB_EQUIPMENT",
    "IT_AUDIOVISUAL",
    "FURNITURE",
    "HVAC_ELECTRICAL",
    "VEHICLE",
    "SAFETY_MEDICAL",
]
AssetConditionLiteral = Literal["OPERATIONAL", "UNDER_MAINTENANCE", "DAMAGED", "RETIRED"]
HolderTypeLiteral = Literal["STUDENT", "STAFF"]
StoreCategoryLiteral = Literal[
    "TEXTBOOK",
    "UNIFORM",
    "LAB_CONSUMABLE",
    "STATIONERY",
    "MAINTENANCE_SPARE",
]
StoreMovementTypeLiteral = Literal["STOCK_IN", "ISSUE_SALE", "MAINTENANCE_CONSUME", "ADJUSTMENT"]
IssueCategoryLiteral = Literal[
    "PROJECTOR",
    "AC_HVAC",
    "LAB_INSTRUMENT",
    "ELECTRICAL",
    "FURNITURE",
    "PLUMBING",
    "IT_NETWORK",
]
TicketPriorityLiteral = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL_SAFETY"]
TicketStatusLiteral = Literal["OPEN", "IN_PROGRESS", "RESOLVED", "VERIFIED_CLOSED"]


# ------------------------------------------------------------------
# RBAC Guards
# ------------------------------------------------------------------
def _has_any_access(user: AuthenticatedUser, perms: tuple[str, ...]) -> bool:
    roles = {r.upper() for r in (user.roles or [])}
    if roles & _ADMIN_ROLES:
        return True
    user_perms = user.permissions or []
    return any(has_permission(user_perms, p) for p in perms)


def _require_assets_read(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(
        user,
        (
            "assets.manage",
            "assets.custody.manage",
            "store.inventory.manage",
            "maintenance.tickets.report",
            "maintenance.tickets.manage",
        ),
    ):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Assets, Custody, Store, or Maintenance permission is required.",
    )


def _require_assets_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("assets.manage",)):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'assets.manage' is required.",
    )


def _require_custody_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("assets.custody.manage", "assets.manage")):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'assets.custody.manage' is required.",
    )


def _require_store_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("store.inventory.manage",)):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'store.inventory.manage' is required.",
    )


def _require_ticket_report(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("maintenance.tickets.report", "maintenance.tickets.manage")):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'maintenance.tickets.report' is required.",
    )


def _require_ticket_manage(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if _has_any_access(user, ("maintenance.tickets.manage",)):
        return user
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Permission 'maintenance.tickets.manage' is required.",
    )


# ------------------------------------------------------------------
# Cryptographic Tenant-Bound Room Maintenance QR Engine (HMAC-SHA256)
# ------------------------------------------------------------------
def _tenant_room_qr_hmac_key(tenant_slug: str) -> bytes:
    base_secret = (
        os.getenv("ROOM_QR_SIGNING_SECRET")
        or os.getenv("CAMPUS_PASS_SIGNING_SECRET")
        or os.getenv("DOCUMENT_QR_SIGNING_SECRET")
        or os.getenv("JWT_SECRET_KEY")
        or "dev-room-qr-hmac-secret-replace-in-prod"
    )
    return hmac.new(
        base_secret.encode("utf-8"),
        f"eduerp-room-mnt-v1:{tenant_slug.strip().lower()}".encode("utf-8"),
        hashlib.sha256,
    ).digest()


def sign_room_qr_token(*, tenant_slug: str, room_id: str) -> tuple[str, str]:
    """Generates a deterministic tenant-bound HMAC-SHA256 Room QR token:
    `eduerp-room-mnt://v1/{tenant_slug}/{room_id}?sig={hmac32}`
    """
    slug = tenant_slug.strip().lower()
    rid = str(UUID(str(room_id)))
    canonical = f"v1|{slug}|{rid}"
    sig = hmac.new(
        _tenant_room_qr_hmac_key(slug),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]
    token = f"eduerp-room-mnt://v1/{slug}/{rid}?sig={sig}"
    return token, sig[:12]


def verify_room_qr_token(qr_token: str, *, expected_tenant_slug: str) -> dict[str, str] | None:
    """Strictly verifies a tenant-bound Room Maintenance QR token.
    Rejects malformed strings, tampered signatures, or tokens minted for another tenant.
    """
    raw = (qr_token or "").strip()
    if not raw.startswith("eduerp-room-mnt://"):
        return None
    try:
        parsed = urlparse(raw)
        if parsed.scheme != "eduerp-room-mnt" or parsed.netloc.lower() != "v1":
            return None
        segments = [seg for seg in parsed.path.split("/") if seg]
        if len(segments) != 2:
            return None
        token_slug, raw_room_id = segments
        qs = parse_qs(parsed.query)
        sig_raw = (qs.get("sig") or [""])[0].strip().lower()
        if len(sig_raw) != 32:
            return None
        canonical_rid = str(UUID(raw_room_id))
    except Exception:
        return None

    expected_slug = expected_tenant_slug.strip().lower()
    if token_slug.strip().lower() != expected_slug:
        return None

    canonical = f"v1|{expected_slug}|{canonical_rid}"
    expected_sig = hmac.new(
        _tenant_room_qr_hmac_key(expected_slug),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]
    if not hmac.compare_digest(expected_sig, sig_raw):
        return None

    return {
        "tenant_slug": expected_slug,
        "room_id": canonical_rid,
        "sig_hint": sig_raw[:12],
    }


# ------------------------------------------------------------------
# Straight-Line Depreciation & Sector-Adaptive Terminology Helpers
# ------------------------------------------------------------------
def compute_straight_line_book_value(
    *,
    purchase_date: date | None,
    purchase_cost: Any,
    salvage_value: Any,
    useful_life_months: int,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    cost = Decimal(str(purchase_cost or "0")).quantize(Decimal("0.01"))
    salvage = Decimal(str(salvage_value or "0")).quantize(Decimal("0.01"))
    life = max(int(useful_life_months or 60), 1)
    depreciable_base = max(cost - salvage, Decimal("0.00"))
    ref_day = as_of_date or date.today()

    if purchase_date is None or purchase_date >= ref_day:
        months_elapsed = 0
    else:
        months_elapsed = (ref_day.year - purchase_date.year) * 12 + (ref_day.month - purchase_date.month)
        if ref_day.day < purchase_date.day:
            months_elapsed -= 1
        months_elapsed = max(0, months_elapsed)

    effective_months = min(months_elapsed, life)
    monthly_dep = (depreciable_base / Decimal(life)).quantize(Decimal("0.01"))
    if effective_months >= life:
        accum_dep = depreciable_base
    else:
        accum_dep = (depreciable_base * Decimal(effective_months) / Decimal(life)).quantize(Decimal("0.01"))
    accum_dep = min(accum_dep, depreciable_base)
    net_book_value = max(cost - accum_dep, Decimal("0.00")).quantize(Decimal("0.01"))

    return {
        "months_elapsed": months_elapsed,
        "effective_depreciation_months": effective_months,
        "monthly_depreciation": float(monthly_dep),
        "accumulated_depreciation": float(accum_dep),
        "net_book_value": float(net_book_value),
    }


def _iso(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def _sector_assets_labels(institution_type: str | None) -> dict[str, Any]:
    inst = normalize_institution_type(institution_type or "K12_SCHOOL")
    if inst == "COLLEGE_UNIVERSITY":
        return {
            "institution_type": inst,
            "hub_title_ar": "الأصول الجامعية وعهد المعامل والأجهزة العلمية ومكتبة الكتب وصيانة القاعات بالـ QR",
            "hub_title_en": "University Fixed Assets, Scientific Lab Custody, Academic Bookstore & Hall/Lab QR Maintenance",
            "assets_tab_ar": "سجل الأصول الثابتة الجامعية والإهلاك",
            "assets_tab_en": "University Fixed Assets & Book Value",
            "custody_tab_ar": "عهد المعامل والأجهزة العلمية (مربوط بإخلاء الطرف)",
            "custody_tab_en": "Scientific Lab & Research Equipment Custody (P12 Clearance)",
            "store_tab_ar": "المكتبة التجارية للكتب الجامعية ومستلزمات المعامل",
            "store_tab_en": "Academic Bookstore & Lab Consumables Store",
            "maintenance_tab_ar": "بلاغات صيانة القاعات والمعامل بالـ QR",
            "maintenance_tab_en": "Hall & Lab Scan-to-Report QR Maintenance",
            "room_term_ar": "القاعة / المعمل",
            "room_term_en": "Hall / Lab",
            "student_term_ar": "الطالب الجامعي",
            "student_term_en": "University Student",
        }
    if inst == "KINDERGARTEN_NURSERY":
        return {
            "institution_type": inst,
            "hub_title_ar": "أصول قاعات اللعب والسلامة وحقائب التعلم المبكر والزي وصيانة الروضة بالـ QR",
            "hub_title_en": "Playroom & Safety Assets, Early-Learning Kits & Uniforms & Facility Safety QR Maintenance",
            "assets_tab_ar": "سجل أصول قاعات اللعب والسلامة والإهلاك",
            "assets_tab_en": "Playroom & Safety Assets Register",
            "custody_tab_ar": "عهد الوسائل التعليمية والأجهزة (مربوط بإخلاء الطرف)",
            "custody_tab_en": "Learning Kits & Equipment Custody (P12 Clearance)",
            "store_tab_ar": "مخزن حقائب التعلم المبكر والزي اليومي",
            "store_tab_en": "Early-Learning Kits & Uniforms Store",
            "maintenance_tab_ar": "بلاغات سلامة وصيانة قاعات الروضة بالـ QR",
            "maintenance_tab_en": "Facility Safety Scan-to-Report QR Maintenance",
            "room_term_ar": "قاعة الروضة",
            "room_term_en": "Playroom / Nursery Room",
            "student_term_ar": "الطفل",
            "student_term_en": "Child",
        }
    if inst == "TRAINING_INSTITUTE":
        return {
            "institution_type": inst,
            "hub_title_ar": "أصول المعهد وعهد الورش والمعامل ومخزن الحقائب التدريبية وصيانة قاعات التدريب بالـ QR",
            "hub_title_en": "Workshop & Lab Equipment Custody, Training Manuals Store & Training Hall QR Maintenance",
            "assets_tab_ar": "سجل أصول وأجهزة المعهد والإهلاك",
            "assets_tab_en": "Institute Equipment & Fixed Assets",
            "custody_tab_ar": "عهد الورش ومعامل التدريب (مربوط بإخلاء الطرف)",
            "custody_tab_en": "Workshop & Lab Equipment Custody (P12 Clearance)",
            "store_tab_ar": "مخزن الحقائب والأدلة التدريبية وقطع الغيار",
            "store_tab_en": "Training Manuals & Spares Store",
            "maintenance_tab_ar": "بلاغات صيانة قاعات التدريب بالـ QR",
            "maintenance_tab_en": "Training Hall Scan-to-Report QR Maintenance",
            "room_term_ar": "قاعة / معمل التدريب",
            "room_term_en": "Training Hall / Workshop",
            "student_term_ar": "المتدرب",
            "student_term_en": "Trainee",
        }
    return {
        "institution_type": inst,
        "hub_title_ar": "الأصول الثابتة المدرسية وعهد معامل العلوم والحاسوب ومخزن الكتب والزي وصيانة الفصول بالـ QR",
        "hub_title_en": "School Fixed Assets, Science/Computer Lab Custody, Textbook & Uniform Store & Classroom QR Maintenance",
        "assets_tab_ar": "سجل الأصول الثابتة المدرسية والإهلاك",
        "assets_tab_en": "School Fixed Assets & Book Value",
        "custody_tab_ar": "عهد معامل العلوم والحاسوب (مربوط بإخلاء الطرف)",
        "custody_tab_en": "Science & Computer Lab Custody (P12 Clearance)",
        "store_tab_ar": "مخزن الكتب والزي المدرسي والمستلزمات",
        "store_tab_en": "Textbook & School Uniform Store",
        "maintenance_tab_ar": "بلاغات صيانة الفصول والمعامل بالـ QR",
        "maintenance_tab_en": "Classroom Scan-to-Report QR Maintenance",
        "room_term_ar": "الفصل / المعمل",
        "room_term_en": "Classroom / Lab",
        "student_term_ar": "الطالب",
        "student_term_en": "Student",
    }


def _serialize_asset(row: dict[str, Any]) -> dict[str, Any]:
    dep = compute_straight_line_book_value(
        purchase_date=row.get("purchase_date"),
        purchase_cost=row.get("purchase_cost"),
        salvage_value=row.get("salvage_value"),
        useful_life_months=row.get("useful_life_months") or 60,
    )
    return {
        "id": str(row["id"]),
        "asset_tag": row["asset_tag"],
        "serial_number": row["serial_number"],
        "name_ar": row["name_ar"],
        "name_en": row["name_en"],
        "category": row["category"],
        "room_id": str(row["room_id"]) if row.get("room_id") else None,
        "room_code": row.get("room_code"),
        "room_name_ar": row.get("room_name_ar"),
        "room_name_en": row.get("room_name_en"),
        "building_name_ar": row.get("building_name_ar"),
        "building_name_en": row.get("building_name_en"),
        "purchase_date": _iso(row.get("purchase_date")),
        "purchase_cost": float(row.get("purchase_cost") or 0),
        "salvage_value": float(row.get("salvage_value") or 0),
        "useful_life_months": int(row.get("useful_life_months") or 60),
        "condition_status": row["condition_status"],
        "custody_eligible": bool(row.get("custody_eligible")),
        "active_custody_id": str(row["active_custody_id"]) if row.get("active_custody_id") else None,
        "active_holder_name_ar": row.get("active_holder_name_ar"),
        "active_holder_name_en": row.get("active_holder_name_en"),
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
        **dep,
    }


def _serialize_custody(row: dict[str, Any]) -> dict[str, Any]:
    dmg_due = Decimal(str(row.get("damage_fee_due") or "0")).quantize(Decimal("0.01"))
    dmg_paid = bool(row.get("damage_fee_paid"))
    st = str(row.get("status") or "ACTIVE")
    blocks_clearance = (
        row.get("holder_type") == "STUDENT"
        and (st in ("ACTIVE", "DAMAGED_UNSETTLED") or (dmg_due > Decimal("0.00") and not dmg_paid))
    )
    return {
        "id": str(row["id"]),
        "asset_id": str(row["asset_id"]),
        "asset_tag": row.get("asset_tag"),
        "asset_name_ar": row.get("asset_name_ar"),
        "asset_name_en": row.get("asset_name_en"),
        "asset_category": row.get("asset_category"),
        "holder_type": row["holder_type"],
        "student_id": str(row["student_id"]) if row.get("student_id") else None,
        "student_admission_no": row.get("student_admission_no"),
        "student_name_ar": row.get("student_name_ar"),
        "student_name_en": row.get("student_name_en"),
        "user_id": str(row["user_id"]) if row.get("user_id") else None,
        "staff_username": row.get("staff_username"),
        "staff_name_ar": row.get("staff_name_ar"),
        "staff_name_en": row.get("staff_name_en"),
        "assigned_at": _iso(row.get("assigned_at")),
        "due_back_at": _iso(row.get("due_back_at")),
        "returned_at": _iso(row.get("returned_at")),
        "return_condition": row.get("return_condition"),
        "damage_fee_due": float(dmg_due),
        "damage_fee_paid": dmg_paid,
        "status": st,
        "blocks_clearance": blocks_clearance,
        "notes": row.get("notes"),
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
    }


def _serialize_ticket(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "ticket_number": row["ticket_number"],
        "room_id": str(row["room_id"]),
        "room_code": row.get("room_code"),
        "room_name_ar": row.get("room_name_ar"),
        "room_name_en": row.get("room_name_en"),
        "building_name_ar": row.get("building_name_ar"),
        "building_name_en": row.get("building_name_en"),
        "asset_id": str(row["asset_id"]) if row.get("asset_id") else None,
        "asset_tag": row.get("asset_tag"),
        "asset_name_ar": row.get("asset_name_ar"),
        "asset_name_en": row.get("asset_name_en"),
        "issue_category": row["issue_category"],
        "priority": row["priority"],
        "title": row["title"],
        "description": row.get("description"),
        "reported_via_qr": bool(row.get("reported_via_qr")),
        "reported_by_user_id": str(row["reported_by_user_id"]) if row.get("reported_by_user_id") else None,
        "reporter_name": row.get("reporter_name"),
        "assigned_to_user_id": str(row["assigned_to_user_id"]) if row.get("assigned_to_user_id") else None,
        "assigned_to_name_ar": row.get("assigned_to_name_ar"),
        "assigned_to_name_en": row.get("assigned_to_name_en"),
        "repair_cost": float(row.get("repair_cost") or 0),
        "status": row["status"],
        "resolved_at": _iso(row.get("resolved_at")),
        "resolution_notes": row.get("resolution_notes"),
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
    }


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class AssetCreateIn(BaseModel):
    asset_tag: str = Field(min_length=2, max_length=64)
    serial_number: str | None = Field(default=None, max_length=128)
    name_ar: str = Field(min_length=2, max_length=200)
    name_en: str = Field(min_length=2, max_length=200)
    category: AssetCategoryLiteral = "LAB_EQUIPMENT"
    room_id: UUID | None = None
    purchase_date: date | None = None
    purchase_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    salvage_value: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    useful_life_months: int = Field(default=60, ge=1, le=600)
    condition_status: AssetConditionLiteral = "OPERATIONAL"
    custody_eligible: bool = True


class AssetPatchIn(BaseModel):
    serial_number: str | None = Field(default=None, max_length=128)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    category: AssetCategoryLiteral | None = None
    room_id: UUID | None = None
    purchase_date: date | None = None
    purchase_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    salvage_value: Decimal | None = Field(default=None, ge=Decimal("0"))
    useful_life_months: int | None = Field(default=None, ge=1, le=600)
    condition_status: AssetConditionLiteral | None = None
    custody_eligible: bool | None = None


class CustodyCheckoutIn(BaseModel):
    asset_id: UUID
    holder_type: HolderTypeLiteral = "STUDENT"
    student_id: UUID | None = None
    user_id: UUID | None = None
    due_back_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=1500)


class CustodyReturnIn(BaseModel):
    return_condition: str = Field(default="GOOD", min_length=2, max_length=32)
    damage_fee_due: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    notes: str | None = Field(default=None, max_length=1500)


class CustodySettleDamageIn(BaseModel):
    payment_reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1500)


class StoreItemCreateIn(BaseModel):
    sku: str = Field(min_length=2, max_length=64)
    name_ar: str = Field(min_length=2, max_length=200)
    name_en: str = Field(min_length=2, max_length=200)
    item_category: StoreCategoryLiteral = "TEXTBOOK"
    unit_price: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    stock_on_hand: int = Field(default=0, ge=0)
    reorder_threshold: int = Field(default=10, ge=0)
    is_active: bool = True


class StoreMovementCreateIn(BaseModel):
    item_id: UUID
    movement_type: StoreMovementTypeLiteral
    quantity: int = Field(ne=0)
    recipient_student_id: UUID | None = None
    recipient_user_id: UUID | None = None
    ticket_id: UUID | None = None
    client_event_uuid: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=1500)


class TicketScanReportIn(BaseModel):
    qr_token: str = Field(min_length=10, max_length=512)
    asset_id: UUID | None = None
    issue_category: IssueCategoryLiteral = "ELECTRICAL"
    priority: TicketPriorityLiteral = "MEDIUM"
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    reporter_name: str | None = Field(default=None, max_length=120)


class TicketManualCreateIn(BaseModel):
    room_id: UUID
    asset_id: UUID | None = None
    issue_category: IssueCategoryLiteral = "ELECTRICAL"
    priority: TicketPriorityLiteral = "MEDIUM"
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    reporter_name: str | None = Field(default=None, max_length=120)


class TicketStatusPatchIn(BaseModel):
    status: TicketStatusLiteral
    assigned_to_user_id: UUID | None = None
    repair_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    resolution_notes: str | None = Field(default=None, max_length=2000)
    spare_item_id: UUID | None = None
    spare_quantity: int | None = Field(default=None, ge=1)


# ------------------------------------------------------------------
# Query Helpers
# ------------------------------------------------------------------
async def _fetch_asset_by_id(db: AsyncSession, asset_id: str) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.asset_tag, a.serial_number,
                       a.name_ar, a.name_en, a.category,
                       a.room_id::text AS room_id,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       a.purchase_date, a.purchase_cost, a.salvage_value,
                       a.useful_life_months, a.condition_status, a.custody_eligible,
                       a.created_at, a.updated_at,
                       ac.id::text AS active_custody_id,
                       COALESCE(st.full_name_ar, u.full_name_ar) AS active_holder_name_ar,
                       COALESCE(st.full_name_en, u.full_name_en) AS active_holder_name_en
                FROM facility_fixed_assets a
                LEFT JOIN facility_rooms r ON r.id = a.room_id
                LEFT JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN asset_custody_assignments ac
                    ON ac.asset_id = a.id AND ac.status = 'ACTIVE'
                LEFT JOIN students st ON st.id = ac.student_id
                LEFT JOIN users u ON u.id = ac.user_id
                WHERE a.id = CAST(:aid AS uuid)
                LIMIT 1
                """
            ),
            {"aid": asset_id},
        )
    ).mappings().first()
    return _serialize_asset(dict(row)) if row else None


async def _fetch_custody_by_id(db: AsyncSession, custody_id: str) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                """
                SELECT c.id::text AS id, c.asset_id::text AS asset_id,
                       a.asset_tag, a.name_ar AS asset_name_ar, a.name_en AS asset_name_en,
                       a.category AS asset_category,
                       c.holder_type,
                       c.student_id::text AS student_id,
                       s.admission_no AS student_admission_no,
                       s.full_name_ar AS student_name_ar,
                       s.full_name_en AS student_name_en,
                       c.user_id::text AS user_id,
                       u.username AS staff_username,
                       u.full_name_ar AS staff_name_ar,
                       u.full_name_en AS staff_name_en,
                       c.assigned_at, c.due_back_at, c.returned_at,
                       c.return_condition, c.damage_fee_due, c.damage_fee_paid,
                       c.status, c.notes, c.created_at, c.updated_at
                FROM asset_custody_assignments c
                JOIN facility_fixed_assets a ON a.id = c.asset_id
                LEFT JOIN students s ON s.id = c.student_id
                LEFT JOIN users u ON u.id = c.user_id
                WHERE c.id = CAST(:cid AS uuid)
                LIMIT 1
                """
            ),
            {"cid": custody_id},
        )
    ).mappings().first()
    return _serialize_custody(dict(row)) if row else None


async def _fetch_ticket_by_id(db: AsyncSession, ticket_id: str) -> dict[str, Any] | None:
    row = (
        await db.execute(
            text(
                """
                SELECT t.id::text AS id, t.ticket_number,
                       t.room_id::text AS room_id,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       t.asset_id::text AS asset_id,
                       a.asset_tag, a.name_ar AS asset_name_ar, a.name_en AS asset_name_en,
                       t.issue_category, t.priority, t.title, t.description,
                       t.reported_via_qr, t.reported_by_user_id::text AS reported_by_user_id,
                       t.reporter_name,
                       t.assigned_to_user_id::text AS assigned_to_user_id,
                       au.full_name_ar AS assigned_to_name_ar,
                       au.full_name_en AS assigned_to_name_en,
                       t.repair_cost, t.status, t.resolved_at, t.resolution_notes,
                       t.created_at, t.updated_at
                FROM room_maintenance_tickets t
                JOIN facility_rooms r ON r.id = t.room_id
                LEFT JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN facility_fixed_assets a ON a.id = t.asset_id
                LEFT JOIN users au ON au.id = t.assigned_to_user_id
                WHERE t.id = CAST(:tid AS uuid)
                LIMIT 1
                """
            ),
            {"tid": ticket_id},
        )
    ).mappings().first()
    return _serialize_ticket(dict(row)) if row else None


# ------------------------------------------------------------------
# 1. Overview, Fixed Assets & Straight-Line Depreciation + Register PDF
# ------------------------------------------------------------------
@assets_maintenance_router.get("/overview")
async def get_assets_maintenance_overview(
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_assets_read),
) -> dict[str, Any]:
    asset_rows = (
        await db.execute(
            text(
                """
                SELECT purchase_date, purchase_cost, salvage_value, useful_life_months, condition_status
                FROM facility_fixed_assets
                """
            )
        )
    ).mappings().all()

    total_purchase_cost = Decimal("0.00")
    total_accum_dep = Decimal("0.00")
    total_net_book_value = Decimal("0.00")
    operational_assets = 0
    under_maintenance_assets = 0

    for ar in asset_rows:
        dep = compute_straight_line_book_value(
            purchase_date=ar["purchase_date"],
            purchase_cost=ar["purchase_cost"],
            salvage_value=ar["salvage_value"],
            useful_life_months=ar["useful_life_months"],
        )
        total_purchase_cost += Decimal(str(ar["purchase_cost"] or "0"))
        total_accum_dep += Decimal(str(dep["accumulated_depreciation"]))
        total_net_book_value += Decimal(str(dep["net_book_value"]))
        if ar["condition_status"] == "OPERATIONAL":
            operational_assets += 1
        elif ar["condition_status"] == "UNDER_MAINTENANCE":
            under_maintenance_assets += 1

    counts = (
        await db.execute(
            text(
                """
                SELECT
                    (SELECT COUNT(*)::int FROM asset_custody_assignments WHERE status = 'ACTIVE') AS active_custody_count,
                    (SELECT COUNT(*)::int FROM asset_custody_assignments
                     WHERE status = 'DAMAGED_UNSETTLED'
                        OR (COALESCE(damage_fee_due, 0) > 0 AND COALESCE(damage_fee_paid, FALSE) = FALSE)) AS unsettled_damage_count,
                    (SELECT COUNT(*)::int FROM asset_custody_assignments
                     WHERE holder_type = 'STUDENT'
                       AND (status IN ('ACTIVE', 'DAMAGED_UNSETTLED')
                            OR (COALESCE(damage_fee_due, 0) > 0 AND COALESCE(damage_fee_paid, FALSE) = FALSE))) AS clearance_blocking_custody_count,
                    (SELECT COUNT(*)::int FROM campus_store_items WHERE is_active = TRUE) AS store_items_count,
                    (SELECT COUNT(*)::int FROM campus_store_items WHERE is_active = TRUE AND stock_on_hand <= reorder_threshold) AS low_stock_items_count,
                    (SELECT COUNT(*)::int FROM room_maintenance_tickets WHERE status IN ('OPEN', 'IN_PROGRESS')) AS open_tickets_count,
                    (SELECT COUNT(*)::int FROM room_maintenance_tickets WHERE status IN ('OPEN', 'IN_PROGRESS') AND priority = 'CRITICAL_SAFETY') AS critical_safety_tickets_count,
                    (SELECT COUNT(*)::int FROM room_maintenance_tickets WHERE reported_via_qr = TRUE) AS qr_reported_tickets_count,
                    (SELECT COALESCE(SUM(repair_cost), 0)::float FROM room_maintenance_tickets) AS total_repair_cost
                """
            )
        )
    ).mappings().one()

    rooms = (
        await db.execute(
            text(
                """
                SELECT r.id::text AS id, r.room_code, r.name_ar, r.name_en, r.room_type,
                       r.seating_capacity, r.maintenance_status,
                       b.code AS building_code, b.name_ar AS building_name_ar, b.name_en AS building_name_en
                FROM facility_rooms r
                LEFT JOIN facility_buildings b ON b.id = r.building_id
                WHERE r.is_active = TRUE
                ORDER BY b.code ASC NULLS LAST, r.room_code ASC
                LIMIT 250
                """
            )
        )
    ).mappings().all()

    students = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, admission_no, full_name_ar, full_name_en, status
                FROM students
                ORDER BY created_at DESC
                LIMIT 250
                """
            )
        )
    ).mappings().all()

    users = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, username, full_name_ar, full_name_en
                FROM users
                WHERE is_active = TRUE
                ORDER BY full_name_ar ASC NULLS LAST, username ASC
                LIMIT 250
                """
            )
        )
    ).mappings().all()

    return {
        "sector": _sector_assets_labels(tenant.institution_type),
        "tenant_slug": tenant.slug,
        "currency_code": tenant.currency_code or "YER",
        "capabilities": {
            "can_manage_assets": _has_any_access(user, ("assets.manage",)),
            "can_manage_custody": _has_any_access(user, ("assets.custody.manage", "assets.manage")),
            "can_manage_store": _has_any_access(user, ("store.inventory.manage",)),
            "can_report_tickets": _has_any_access(user, ("maintenance.tickets.report", "maintenance.tickets.manage")),
            "can_manage_tickets": _has_any_access(user, ("maintenance.tickets.manage", "facilities.manage")),
        },
        "kpis": {
            "total_assets": len(asset_rows),
            "operational_assets": operational_assets,
            "under_maintenance_assets": under_maintenance_assets,
            "total_purchase_cost": float(total_purchase_cost.quantize(Decimal("0.01"))),
            "total_accumulated_depreciation": float(total_accum_dep.quantize(Decimal("0.01"))),
            "total_net_book_value": float(total_net_book_value.quantize(Decimal("0.01"))),
            **dict(counts),
        },
        "rooms": [dict(r) for r in rooms],
        "students": [dict(s) for s in students],
        "users": [dict(u) for u in users],
    }


@assets_maintenance_router.get("/assets")
async def list_fixed_assets(
    category: str | None = Query(default=None),
    condition_status: str | None = Query(default=None),
    room_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_assets_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if category and category.upper() != "ALL":
        conds.append("a.category = :cat")
        params["cat"] = category.upper()
    if condition_status and condition_status.upper() != "ALL":
        conds.append("a.condition_status = :cs")
        params["cs"] = condition_status.upper()
    if room_id:
        conds.append("a.room_id = CAST(:rid AS uuid)")
        params["rid"] = str(room_id)
    if search and search.strip():
        conds.append(
            "(a.asset_tag ILIKE :q OR COALESCE(a.serial_number, '') ILIKE :q OR a.name_ar ILIKE :q OR a.name_en ILIKE :q)"
        )
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT a.id::text AS id, a.asset_tag, a.serial_number,
                       a.name_ar, a.name_en, a.category,
                       a.room_id::text AS room_id,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       a.purchase_date, a.purchase_cost, a.salvage_value,
                       a.useful_life_months, a.condition_status, a.custody_eligible,
                       a.created_at, a.updated_at,
                       ac.id::text AS active_custody_id,
                       COALESCE(st.full_name_ar, u.full_name_ar) AS active_holder_name_ar,
                       COALESCE(st.full_name_en, u.full_name_en) AS active_holder_name_en
                FROM facility_fixed_assets a
                LEFT JOIN facility_rooms r ON r.id = a.room_id
                LEFT JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN asset_custody_assignments ac
                    ON ac.asset_id = a.id AND ac.status = 'ACTIVE'
                LEFT JOIN students st ON st.id = ac.student_id
                LEFT JOIN users u ON u.id = ac.user_id
                WHERE {" AND ".join(conds)}
                ORDER BY a.created_at DESC, a.asset_tag ASC
                LIMIT 300
                """
            ),
            params,
        )
    ).mappings().all()

    items = [_serialize_asset(dict(r)) for r in rows]
    return {"items": items, "total": len(items)}


@assets_maintenance_router.post("/assets", status_code=status.HTTP_201_CREATED)
async def create_fixed_asset(
    payload: AssetCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_assets_manage),
) -> dict[str, Any]:
    if payload.salvage_value > payload.purchase_cost:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_SALVAGE_VALUE",
                "message_ar": "قيمة الخردة لا يمكن أن تتجاوز تكلفة الشراء.",
                "message_en": "salvage_value cannot exceed purchase_cost.",
            },
        )
    tag = payload.asset_tag.strip().upper()
    try:
        aid = (
            await db.execute(
                text(
                    """
                    INSERT INTO facility_fixed_assets (
                        asset_tag, serial_number, name_ar, name_en, category,
                        room_id, purchase_date, purchase_cost, salvage_value,
                        useful_life_months, condition_status, custody_eligible
                    )
                    VALUES (
                        :tag, :serial, :ar, :en, :cat,
                        CAST(:rid AS uuid), :pdate, :cost, :salvage,
                        :life, :cstatus, :elig
                    )
                    RETURNING id::text
                    """
                ),
                {
                    "tag": tag,
                    "serial": payload.serial_number.strip() if payload.serial_number else None,
                    "ar": payload.name_ar.strip(),
                    "en": payload.name_en.strip(),
                    "cat": payload.category,
                    "rid": str(payload.room_id) if payload.room_id else None,
                    "pdate": payload.purchase_date,
                    "cost": payload.purchase_cost,
                    "salvage": payload.salvage_value,
                    "life": payload.useful_life_months,
                    "cstatus": payload.condition_status,
                    "elig": payload.custody_eligible,
                },
            )
        ).scalar_one()
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ASSET_TAG_EXISTS",
                "message_ar": f"رقم الأصل ({tag}) مسجل مسبقاً.",
                "message_en": f"Asset tag '{tag}' already exists.",
            },
        ) from exc

    enriched = await _fetch_asset_by_id(db, aid)
    assert enriched is not None
    return enriched


@assets_maintenance_router.patch("/assets/{asset_id}")
async def patch_fixed_asset(
    asset_id: UUID,
    payload: AssetPatchIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_assets_manage),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                "SELECT id::text, purchase_cost, salvage_value FROM facility_fixed_assets WHERE id = CAST(:aid AS uuid)"
            ),
            {"aid": str(asset_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Fixed asset not found.")

    data = payload.model_dump(exclude_unset=True)
    new_cost = data.get("purchase_cost", Decimal(str(existing["purchase_cost"] or "0")))
    new_salvage = data.get("salvage_value", Decimal(str(existing["salvage_value"] or "0")))
    if new_salvage is not None and new_cost is not None and new_salvage > new_cost:
        raise HTTPException(
            status_code=422,
            detail="salvage_value cannot exceed purchase_cost.",
        )

    sets: list[str] = ["updated_at = NOW()"]
    params: dict[str, Any] = {"aid": str(asset_id)}
    for col in (
        "serial_number",
        "name_ar",
        "name_en",
        "category",
        "purchase_date",
        "purchase_cost",
        "salvage_value",
        "useful_life_months",
        "condition_status",
        "custody_eligible",
    ):
        if col in data:
            val = data[col]
            if isinstance(val, str):
                val = val.strip()
            sets.append(f"{col} = :{col}")
            params[col] = val
    if "room_id" in data:
        sets.append("room_id = CAST(:room_id AS uuid)")
        params["room_id"] = str(data["room_id"]) if data["room_id"] else None

    await db.execute(
        text(f"UPDATE facility_fixed_assets SET {', '.join(sets)} WHERE id = CAST(:aid AS uuid)"),
        params,
    )
    await db.commit()
    enriched = await _fetch_asset_by_id(db, str(asset_id))
    assert enriched is not None
    return enriched


@assets_maintenance_router.get("/assets/register.pdf")
async def download_fixed_assets_register_pdf(
    request: Request,
    locale: str = Query(default="ar"),
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_assets_read),
) -> Response:
    is_ar = (locale or getattr(request.state, "locale", "ar") or "ar").lower().startswith("ar")
    rows = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.asset_tag, a.serial_number,
                       a.name_ar, a.name_en, a.category,
                       a.room_id::text AS room_id,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       a.purchase_date, a.purchase_cost, a.salvage_value,
                       a.useful_life_months, a.condition_status, a.custody_eligible,
                       a.created_at, a.updated_at,
                       ac.id::text AS active_custody_id,
                       COALESCE(st.full_name_ar, u.full_name_ar) AS active_holder_name_ar,
                       COALESCE(st.full_name_en, u.full_name_en) AS active_holder_name_en
                FROM facility_fixed_assets a
                LEFT JOIN facility_rooms r ON r.id = a.room_id
                LEFT JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN asset_custody_assignments ac
                    ON ac.asset_id = a.id AND ac.status = 'ACTIVE'
                LEFT JOIN students st ON st.id = ac.student_id
                LEFT JOIN users u ON u.id = ac.user_id
                ORDER BY a.asset_tag ASC
                """
            )
        )
    ).mappings().all()

    assets = [_serialize_asset(dict(r)) for r in rows]
    total_cost = sum(a["purchase_cost"] for a in assets)
    total_dep = sum(a["accumulated_depreciation"] for a in assets)
    total_nbv = sum(a["net_book_value"] for a in assets)
    curr = tenant.currency_code or "YER"
    sector = _sector_assets_labels(tenant.institution_type)

    if is_ar:
        cols = ["الرمز", "الأصل", "التصنيف", "القاعة / الموقع", "تكلفة الشراء", "مجمع الإهلاك", "القيمة الدفترية", "الحالة"]
        trows = [
            [
                a["asset_tag"],
                a["name_ar"],
                a["category"],
                format_room_display(a.get("room_code"), a.get("room_name_ar")) if a.get("room_code") else "—",
                f"{a['purchase_cost']:,.2f} {curr}",
                f"{a['accumulated_depreciation']:,.2f} {curr}",
                f"{a['net_book_value']:,.2f} {curr}",
                a["condition_status"],
            ]
            for a in assets
        ]
        summary_cards = [
            {"label": "إجمالي الأصول", "value": str(len(assets))},
            {"label": "إجمالي التكلفة التاريخية", "value": f"{total_cost:,.2f} {curr}"},
            {"label": "مجمع الإهلاك (القسط الثابت)", "value": f"{total_dep:,.2f} {curr}"},
            {"label": "صافي القيمة الدفترية", "value": f"{total_nbv:,.2f} {curr}"},
        ]
    else:
        cols = ["Tag", "Asset", "Category", "Room / Location", "Purchase Cost", "Accum. Depr.", "Net Book Value", "Condition"]
        trows = [
            [
                a["asset_tag"],
                a["name_en"],
                a["category"],
                format_room_display(a.get("room_code"), a.get("room_name_en")) if a.get("room_code") else "—",
                f"{a['purchase_cost']:,.2f} {curr}",
                f"{a['accumulated_depreciation']:,.2f} {curr}",
                f"{a['net_book_value']:,.2f} {curr}",
                a["condition_status"],
            ]
            for a in assets
        ]
        summary_cards = [
            {"label": "Total Fixed Assets", "value": str(len(assets))},
            {"label": "Historical Purchase Cost", "value": f"{total_cost:,.2f} {curr}"},
            {"label": "Straight-Line Depr.", "value": f"{total_dep:,.2f} {curr}"},
            {"label": "Net Book Value", "value": f"{total_nbv:,.2f} {curr}"},
        ]

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="FIXED_ASSETS_REGISTER",
        title_ar=sector["assets_tab_ar"],
        title_en=sector["assets_tab_en"],
        subtitle_ar="سجل جرد الأصول الثابتة وصافي القيمة الدفترية بطريقة القسط الثابت",
        subtitle_en="Official Fixed Assets Register & Straight-Line Net Book Value Valuation",
        locale="ar" if is_ar else "en",
        document_no=f"FAR-{datetime.now(timezone.utc).strftime('%Y%m%d')}",
        summary_cards=summary_cards,
        table_columns=cols,
        table_rows=trows,
        landscape=True,
        include_signatures=True,
        show_accountant_signature=True,
        record_verification=True,
        created_by=user.user_id,
        metadata={"assets_count": len(assets), "total_net_book_value": total_nbv},
    )

    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="fixed-assets-register-{tenant.slug}.pdf"',
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )


# ------------------------------------------------------------------
# 2. Lab & Equipment Custody (Wired to Phase-P12 Clearance)
# ------------------------------------------------------------------
@assets_maintenance_router.get("/custody")
async def list_custody_assignments(
    status_filter: str | None = Query(default=None, alias="status"),
    holder_type: str | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_assets_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if status_filter and status_filter.upper() != "ALL":
        conds.append("c.status = :st")
        params["st"] = status_filter.upper()
    if holder_type and holder_type.upper() != "ALL":
        conds.append("c.holder_type = :ht")
        params["ht"] = holder_type.upper()
    if student_id:
        conds.append("c.student_id = CAST(:sid AS uuid)")
        params["sid"] = str(student_id)

    rows = (
        await db.execute(
            text(
                f"""
                SELECT c.id::text AS id, c.asset_id::text AS asset_id,
                       a.asset_tag, a.name_ar AS asset_name_ar, a.name_en AS asset_name_en,
                       a.category AS asset_category,
                       c.holder_type,
                       c.student_id::text AS student_id,
                       s.admission_no AS student_admission_no,
                       s.full_name_ar AS student_name_ar,
                       s.full_name_en AS student_name_en,
                       c.user_id::text AS user_id,
                       u.username AS staff_username,
                       u.full_name_ar AS staff_name_ar,
                       u.full_name_en AS staff_name_en,
                       c.assigned_at, c.due_back_at, c.returned_at,
                       c.return_condition, c.damage_fee_due, c.damage_fee_paid,
                       c.status, c.notes, c.created_at, c.updated_at
                FROM asset_custody_assignments c
                JOIN facility_fixed_assets a ON a.id = c.asset_id
                LEFT JOIN students s ON s.id = c.student_id
                LEFT JOIN users u ON u.id = c.user_id
                WHERE {" AND ".join(conds)}
                ORDER BY
                    CASE c.status
                        WHEN 'DAMAGED_UNSETTLED' THEN 1
                        WHEN 'ACTIVE' THEN 2
                        ELSE 3
                    END ASC,
                    c.assigned_at DESC
                LIMIT 300
                """
            ),
            params,
        )
    ).mappings().all()

    items = [_serialize_custody(dict(r)) for r in rows]
    return {"items": items, "total": len(items)}


@assets_maintenance_router.post("/custody/checkout", status_code=status.HTTP_201_CREATED)
async def checkout_asset_custody(
    payload: CustodyCheckoutIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_custody_manage),
) -> dict[str, Any]:
    if payload.holder_type == "STUDENT" and not payload.student_id:
        raise HTTPException(status_code=422, detail="student_id is required when holder_type is STUDENT.")
    if payload.holder_type == "STAFF" and not payload.user_id:
        raise HTTPException(status_code=422, detail="user_id is required when holder_type is STAFF.")

    asset = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, asset_tag, condition_status, custody_eligible
                FROM facility_fixed_assets
                WHERE id = CAST(:aid AS uuid)
                FOR UPDATE
                """
            ),
            {"aid": str(payload.asset_id)},
        )
    ).mappings().first()
    if not asset:
        raise HTTPException(status_code=404, detail="Fixed asset not found.")

    active_existing = (
        await db.execute(
            text(
                """
                SELECT id::text FROM asset_custody_assignments
                WHERE asset_id = CAST(:aid AS uuid) AND status = 'ACTIVE'
                LIMIT 1
                """
            ),
            {"aid": asset["id"]},
        )
    ).scalar_one_or_none()
    if active_existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ASSET_ALREADY_IN_CUSTODY",
                "asset_tag": asset["asset_tag"],
                "active_custody_id": active_existing,
                "message_ar": f"الجهاز ({asset['asset_tag']}) مسلّم حالياً كعهدة نشطة ولا يمكن صرفه لمستفيد آخر قبل إرجاعه.",
                "message_en": f"Asset '{asset['asset_tag']}' is already checked out in active custody.",
            },
        )

    if asset["condition_status"] != "OPERATIONAL":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ASSET_NOT_OPERATIONAL",
                "asset_tag": asset["asset_tag"],
                "condition_status": asset["condition_status"],
                "message_ar": f"الجهاز ({asset['asset_tag']}) غير جاهز للتشغيل (الحالة الحالية: {asset['condition_status']}).",
                "message_en": f"Asset '{asset['asset_tag']}' is not OPERATIONAL (current status: {asset['condition_status']}).",
            },
        )

    if not asset["custody_eligible"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ASSET_NOT_CUSTODY_ELIGIBLE",
                "message_ar": "هذا الأصل غير مخصص لصرف العهد الشخصية.",
                "message_en": "This fixed asset is not marked custody_eligible.",
            },
        )

    if payload.holder_type == "STUDENT":
        stu_exists = (
            await db.execute(
                text("SELECT id::text FROM students WHERE id = CAST(:sid AS uuid)"),
                {"sid": str(payload.student_id)},
            )
        ).scalar_one_or_none()
        if not stu_exists:
            raise HTTPException(status_code=404, detail="Student not found.")
    else:
        usr_exists = (
            await db.execute(
                text("SELECT id::text FROM users WHERE id = CAST(:uid AS uuid)"),
                {"uid": str(payload.user_id)},
            )
        ).scalar_one_or_none()
        if not usr_exists:
            raise HTTPException(status_code=404, detail="Staff user not found.")

    cid = (
        await db.execute(
            text(
                """
                INSERT INTO asset_custody_assignments (
                    asset_id, holder_type, student_id, user_id,
                    due_back_at, status, notes
                )
                VALUES (
                    CAST(:aid AS uuid), :ht, CAST(:sid AS uuid), CAST(:uid AS uuid),
                    :due, 'ACTIVE', :notes
                )
                RETURNING id::text
                """
            ),
            {
                "aid": asset["id"],
                "ht": payload.holder_type,
                "sid": str(payload.student_id) if payload.holder_type == "STUDENT" else None,
                "uid": str(payload.user_id) if payload.holder_type == "STAFF" else None,
                "due": payload.due_back_at,
                "notes": payload.notes.strip() if payload.notes else None,
            },
        )
    ).scalar_one()
    await db.commit()

    enriched = await _fetch_custody_by_id(db, cid)
    assert enriched is not None
    return enriched


@assets_maintenance_router.post("/custody/{custody_id}/return")
async def return_asset_custody(
    custody_id: UUID,
    payload: CustodyReturnIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_custody_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, asset_id::text AS asset_id, student_id::text AS student_id, status, notes
                FROM asset_custody_assignments
                WHERE id = CAST(:cid AS uuid)
                FOR UPDATE
                """
            ),
            {"cid": str(custody_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Custody assignment not found.")
    if row["status"] != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CUSTODY_NOT_ACTIVE",
                "message_ar": "هذه العهدة تم استلامها مسبقاً.",
                "message_en": f"Custody assignment is not ACTIVE (current status: {row['status']}).",
            },
        )

    dmg_due = payload.damage_fee_due.quantize(Decimal("0.01"))
    new_status = "DAMAGED_UNSETTLED" if dmg_due > Decimal("0.00") else "RETURNED"
    dmg_paid = False
    clean_cond = payload.return_condition.strip().upper()

    combined_notes = row["notes"] or ""
    if payload.notes and payload.notes.strip():
        combined_notes = (
            f"{combined_notes} | Return: {payload.notes.strip()}"
            if combined_notes
            else f"Return: {payload.notes.strip()}"
        )

    await db.execute(
        text(
            """
            UPDATE asset_custody_assignments
            SET returned_at = NOW(),
                return_condition = :rcond,
                damage_fee_due = :dmg,
                damage_fee_paid = :paid,
                status = :st,
                notes = :notes,
                updated_at = NOW()
            WHERE id = CAST(:cid AS uuid)
            """
        ),
        {
            "rcond": clean_cond,
            "dmg": dmg_due,
            "paid": dmg_paid,
            "st": new_status,
            "notes": combined_notes or None,
            "cid": row["id"],
        },
    )

    if clean_cond == "DAMAGED":
        await db.execute(
            text(
                """
                UPDATE facility_fixed_assets
                SET condition_status = 'DAMAGED', updated_at = NOW()
                WHERE id = CAST(:aid AS uuid)
                """
            ),
            {"aid": row["asset_id"]},
        )

    if row.get("student_id"):
        from app.modules.clearance_release.clearance_release_router import (
            sync_open_clearance_holds_for_student,
        )
        await sync_open_clearance_holds_for_student(
            db, row["student_id"], actor_user_id=_user.user_id
        )
    await db.commit()
    enriched = await _fetch_custody_by_id(db, row["id"])
    assert enriched is not None
    return enriched


@assets_maintenance_router.post("/custody/{custody_id}/settle-damage")
async def settle_custody_damage(
    custody_id: UUID,
    payload: CustodySettleDamageIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_custody_manage),
) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, student_id::text AS student_id, status, damage_fee_due, damage_fee_paid, notes
                FROM asset_custody_assignments
                WHERE id = CAST(:cid AS uuid)
                FOR UPDATE
                """
            ),
            {"cid": str(custody_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Custody assignment not found.")
    if row["status"] == "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Asset must be returned before settling a damage fee.",
        )

    settle_bits: list[str] = ["Damage fee settled"]
    if payload.payment_reference and payload.payment_reference.strip():
        settle_bits.append(f"Ref: {payload.payment_reference.strip()}")
    if payload.notes and payload.notes.strip():
        settle_bits.append(payload.notes.strip())
    settle_note = " — ".join(settle_bits)
    combined_notes = f"{row['notes']} | {settle_note}" if row.get("notes") else settle_note

    await db.execute(
        text(
            """
            UPDATE asset_custody_assignments
            SET damage_fee_paid = TRUE,
                status = 'RETURNED',
                notes = :notes,
                updated_at = NOW()
            WHERE id = CAST(:cid AS uuid)
            """
        ),
        {"notes": combined_notes, "cid": row["id"]},
    )
    if row.get("student_id"):
        from app.modules.clearance_release.clearance_release_router import (
            sync_open_clearance_holds_for_student,
        )
        await sync_open_clearance_holds_for_student(
            db, row["student_id"], actor_user_id=_user.user_id
        )
    await db.commit()

    enriched = await _fetch_custody_by_id(db, row["id"])
    assert enriched is not None
    return enriched


# ------------------------------------------------------------------
# 3. Textbook, Uniform & Spare-Parts Store Inventory
# ------------------------------------------------------------------
@assets_maintenance_router.get("/store/items")
async def list_store_items(
    item_category: str | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    search: str | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_assets_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if item_category and item_category.upper() != "ALL":
        conds.append("item_category = :cat")
        params["cat"] = item_category.upper()
    if low_stock_only:
        conds.append("stock_on_hand <= reorder_threshold")
    if search and search.strip():
        conds.append("(sku ILIKE :q OR name_ar ILIKE :q OR name_en ILIKE :q)")
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id::text AS id, sku, name_ar, name_en, item_category,
                       unit_price::float AS unit_price, stock_on_hand, reorder_threshold,
                       is_active, created_at, updated_at
                FROM campus_store_items
                WHERE {" AND ".join(conds)}
                ORDER BY (stock_on_hand <= reorder_threshold) DESC, item_category ASC, sku ASC
                LIMIT 300
                """
            ),
            params,
        )
    ).mappings().all()

    items = [
        {
            **dict(r),
            "is_low_stock": int(r["stock_on_hand"]) <= int(r["reorder_threshold"]),
            "created_at": _iso(r["created_at"]),
            "updated_at": _iso(r["updated_at"]),
        }
        for r in rows
    ]
    return {"items": items, "total": len(items)}


@assets_maintenance_router.post("/store/items", status_code=status.HTTP_201_CREATED)
async def create_store_item(
    payload: StoreItemCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_store_manage),
) -> dict[str, Any]:
    sku = payload.sku.strip().upper()
    try:
        row = (
            await db.execute(
                text(
                    """
                    INSERT INTO campus_store_items (
                        sku, name_ar, name_en, item_category,
                        unit_price, stock_on_hand, reorder_threshold, is_active
                    )
                    VALUES (
                        :sku, :ar, :en, :cat,
                        :price, :qty, :reorder, :active
                    )
                    RETURNING id::text AS id, sku, name_ar, name_en, item_category,
                              unit_price::float AS unit_price, stock_on_hand, reorder_threshold,
                              is_active, created_at, updated_at
                    """
                ),
                {
                    "sku": sku,
                    "ar": payload.name_ar.strip(),
                    "en": payload.name_en.strip(),
                    "cat": payload.item_category,
                    "price": payload.unit_price,
                    "qty": payload.stock_on_hand,
                    "reorder": payload.reorder_threshold,
                    "active": payload.is_active,
                },
            )
        ).mappings().one()
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "STORE_SKU_EXISTS",
                "message_ar": f"رمز الصنف ({sku}) مسجل مسبقاً.",
                "message_en": f"Store SKU '{sku}' already exists.",
            },
        ) from exc

    return {
        **dict(row),
        "is_low_stock": int(row["stock_on_hand"]) <= int(row["reorder_threshold"]),
        "created_at": _iso(row["created_at"]),
        "updated_at": _iso(row["updated_at"]),
    }


@assets_maintenance_router.get("/store/movements")
async def list_store_movements(
    item_id: UUID | None = Query(default=None),
    movement_type: str | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_assets_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if item_id:
        conds.append("m.item_id = CAST(:iid AS uuid)")
        params["iid"] = str(item_id)
    if movement_type and movement_type.upper() != "ALL":
        conds.append("m.movement_type = :mt")
        params["mt"] = movement_type.upper()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT m.id::text AS id, m.item_id::text AS item_id,
                       i.sku, i.name_ar AS item_name_ar, i.name_en AS item_name_en,
                       i.stock_on_hand AS current_stock_on_hand,
                       m.movement_type, m.quantity,
                       m.recipient_student_id::text AS recipient_student_id,
                       s.full_name_ar AS recipient_student_name_ar,
                       s.full_name_en AS recipient_student_name_en,
                       m.recipient_user_id::text AS recipient_user_id,
                       ru.full_name_ar AS recipient_user_name_ar,
                       ru.full_name_en AS recipient_user_name_en,
                       m.ticket_id::text AS ticket_id,
                       t.ticket_number,
                       m.client_event_uuid, m.notes,
                       m.created_by_user_id::text AS created_by_user_id,
                       m.created_at
                FROM campus_store_movements m
                JOIN campus_store_items i ON i.id = m.item_id
                LEFT JOIN students s ON s.id = m.recipient_student_id
                LEFT JOIN users ru ON ru.id = m.recipient_user_id
                LEFT JOIN room_maintenance_tickets t ON t.id = m.ticket_id
                WHERE {" AND ".join(conds)}
                ORDER BY m.created_at DESC
                LIMIT 200
                """
            ),
            params,
        )
    ).mappings().all()

    return {
        "items": [{**dict(r), "created_at": _iso(r["created_at"])} for r in rows],
        "total": len(rows),
    }


@assets_maintenance_router.post("/store/movements", status_code=status.HTTP_201_CREATED)
async def create_store_movement(
    payload: StoreMovementCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_store_manage),
) -> dict[str, Any]:
    ev_uuid = payload.client_event_uuid.strip() if payload.client_event_uuid else None
    if ev_uuid:
        existing_mv = (
            await db.execute(
                text(
                    """
                    SELECT m.id::text AS id, m.item_id::text AS item_id,
                           i.sku, i.name_ar AS item_name_ar, i.name_en AS item_name_en,
                           i.stock_on_hand AS stock_on_hand,
                           m.movement_type, m.quantity,
                           m.recipient_student_id::text AS recipient_student_id,
                           m.recipient_user_id::text AS recipient_user_id,
                           m.ticket_id::text AS ticket_id,
                           m.client_event_uuid, m.notes, m.created_at
                    FROM campus_store_movements m
                    JOIN campus_store_items i ON i.id = m.item_id
                    WHERE m.client_event_uuid = :eu
                    LIMIT 1
                    """
                ),
                {"eu": ev_uuid},
            )
        ).mappings().first()
        if existing_mv:
            return {
                **dict(existing_mv),
                "created_at": _iso(existing_mv["created_at"]),
                "idempotent_replay": True,
            }

    if payload.movement_type in ("STOCK_IN", "ISSUE_SALE", "MAINTENANCE_CONSUME") and payload.quantity <= 0:
        raise HTTPException(
            status_code=422,
            detail=f"quantity must be positive for {payload.movement_type}.",
        )

    item = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, sku, name_ar, name_en, stock_on_hand, reorder_threshold
                FROM campus_store_items
                WHERE id = CAST(:iid AS uuid)
                FOR UPDATE
                """
            ),
            {"iid": str(payload.item_id)},
        )
    ).mappings().first()
    if not item:
        raise HTTPException(status_code=404, detail="Store item not found.")

    if payload.movement_type == "STOCK_IN":
        delta = payload.quantity
    elif payload.movement_type in ("ISSUE_SALE", "MAINTENANCE_CONSUME"):
        delta = -payload.quantity
    else:
        delta = payload.quantity

    new_stock = int(item["stock_on_hand"]) + delta
    if new_stock < 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "INSUFFICIENT_STORE_STOCK",
                "sku": item["sku"],
                "stock_on_hand": int(item["stock_on_hand"]),
                "requested_quantity": abs(delta),
                "message_ar": f"الرصيد غير كافٍ للصنف ({item['sku']}): المتاح {item['stock_on_hand']} والمطلوب {abs(delta)}.",
                "message_en": f"Insufficient store stock for SKU '{item['sku']}': available {item['stock_on_hand']}, requested {abs(delta)}.",
            },
        )

    await db.execute(
        text(
            """
            UPDATE campus_store_items
            SET stock_on_hand = :new_stock, updated_at = NOW()
            WHERE id = CAST(:iid AS uuid)
            """
        ),
        {"new_stock": new_stock, "iid": item["id"]},
    )

    mv = (
        await db.execute(
            text(
                """
                INSERT INTO campus_store_movements (
                    item_id, movement_type, quantity,
                    recipient_student_id, recipient_user_id, ticket_id,
                    client_event_uuid, notes, created_by_user_id
                )
                VALUES (
                    CAST(:iid AS uuid), :mtype, :qty,
                    CAST(:rsid AS uuid), CAST(:ruid AS uuid), CAST(:tid AS uuid),
                    :eu, :notes, CAST(:cby AS uuid)
                )
                RETURNING id::text AS id, item_id::text AS item_id, movement_type, quantity,
                          recipient_student_id::text AS recipient_student_id,
                          recipient_user_id::text AS recipient_user_id,
                          ticket_id::text AS ticket_id,
                          client_event_uuid, notes, created_at
                """
            ),
            {
                "iid": item["id"],
                "mtype": payload.movement_type,
                "qty": payload.quantity,
                "rsid": str(payload.recipient_student_id) if payload.recipient_student_id else None,
                "ruid": str(payload.recipient_user_id) if payload.recipient_user_id else None,
                "tid": str(payload.ticket_id) if payload.ticket_id else None,
                "eu": ev_uuid,
                "notes": payload.notes.strip() if payload.notes else None,
                "cby": user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()

    return {
        **dict(mv),
        "sku": item["sku"],
        "item_name_ar": item["name_ar"],
        "item_name_en": item["name_en"],
        "stock_on_hand": new_stock,
        "is_low_stock": new_stock <= int(item["reorder_threshold"]),
        "created_at": _iso(mv["created_at"]),
        "idempotent_replay": False,
    }


# ------------------------------------------------------------------
# 4. Scan-to-Report QR Room Maintenance Helpdesk
# ------------------------------------------------------------------
@assets_maintenance_router.get("/rooms/{room_id}/qr-token")
async def get_room_qr_token(
    room_id: UUID,
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_assets_read),
) -> dict[str, Any]:
    room = (
        await db.execute(
            text(
                """
                SELECT r.id::text AS id, r.room_code, r.name_ar, r.name_en,
                       r.room_type, r.floor_number, r.seating_capacity,
                       b.code AS building_code, b.name_ar AS building_name_ar, b.name_en AS building_name_en
                FROM facility_rooms r
                LEFT JOIN facility_buildings b ON b.id = r.building_id
                WHERE r.id = CAST(:rid AS uuid)
                LIMIT 1
                """
            ),
            {"rid": str(room_id)},
        )
    ).mappings().first()
    if not room:
        raise HTTPException(status_code=404, detail="Facility room not found.")

    qr_token, sig_hint = sign_room_qr_token(tenant_slug=tenant.slug, room_id=room["id"])
    qr_data_uri = generate_qr_data_uri(qr_token, box_size=6, border=2)
    base_domain = (settings.BASE_DOMAIN or "edu-ye.online").strip().lower()
    host = tenant.custom_domain if (tenant.custom_domain and "." in tenant.custom_domain) else f"{tenant.slug}.{base_domain}"

    return {
        "room_id": room["id"],
        "room_code": room["room_code"],
        "room_name_ar": room["name_ar"],
        "room_name_en": room["name_en"],
        "room_type": room["room_type"],
        "floor_number": room["floor_number"],
        "seating_capacity": room["seating_capacity"],
        "building_code": room["building_code"],
        "building_name_ar": room["building_name_ar"],
        "building_name_en": room["building_name_en"],
        "tenant_slug": tenant.slug,
        "qr_token": qr_token,
        "sig_hint": sig_hint,
        "qr_data_uri": qr_data_uri,
        "portal_hint_url": f"https://{host}/dashboard?module=assets_maintenance&room_qr={sig_hint}",
    }


@assets_maintenance_router.get("/rooms/{room_id}/qr-plaque.pdf")
async def download_room_qr_plaque_pdf(
    room_id: UUID,
    request: Request,
    locale: str = Query(default="ar"),
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_assets_read),
) -> Response:
    is_ar = (locale or getattr(request.state, "locale", "ar") or "ar").lower().startswith("ar")
    room = (
        await db.execute(
            text(
                """
                SELECT r.id::text AS id, r.room_code, r.name_ar, r.name_en,
                       r.room_type, r.floor_number, r.seating_capacity,
                       b.code AS building_code, b.name_ar AS building_name_ar, b.name_en AS building_name_en
                FROM facility_rooms r
                LEFT JOIN facility_buildings b ON b.id = r.building_id
                WHERE r.id = CAST(:rid AS uuid)
                LIMIT 1
                """
            ),
            {"rid": str(room_id)},
        )
    ).mappings().first()
    if not room:
        raise HTTPException(status_code=404, detail="Facility room not found.")

    qr_token, sig_hint = sign_room_qr_token(tenant_slug=tenant.slug, room_id=room["id"])
    qr_uri = generate_qr_data_uri(qr_token, box_size=8, border=2)
    esc = html.escape
    bldg_label = (
        f"{room['building_name_ar'] or ''}" if is_ar else f"{room['building_name_en'] or ''}"
    )

    room_display = format_room_display(
        room["room_code"], room["name_ar"] if is_ar else room["name_en"]
    )
    room_type_human = humanize_enum_value(room["room_type"], locale="ar" if is_ar else "en")

    body_html = f"""
    <div style="border:1.8pt solid #1E3A8A; border-radius:10pt; padding:12pt 14pt; text-align:center; background:#F8FAFC; margin:6pt 0; page-break-inside:avoid;">
      <div style="font-size:10pt; font-weight:700; color:#0D9488; margin-bottom:5pt;">
        {'امسح الرمز للإبلاغ الفوري عن أي عطل أو صيانة في هذه القاعة' if is_ar else 'SCAN TO REPORT ANY ROOM OR EQUIPMENT MAINTENANCE ISSUE'}
      </div>
      <div style="font-size:17pt; font-weight:800; color:#0F172A; margin-bottom:4pt;">
        {esc(room_display)}
      </div>
      <div style="font-size:9pt; color:#475569; margin-bottom:10pt;">
        {esc(bldg_label)} · {esc(room_type_human)} · {'السعة' if is_ar else 'Capacity'}: <bdi dir="ltr">{int(room['seating_capacity'] or 0)}</bdi>
      </div>
      <div style="display:inline-block; background:#FFFFFF; padding:8pt; border:1pt solid #CBD5E1; border-radius:8pt;">
        <img src="{qr_uri}" style="width:142pt; height:142pt; display:block;" alt="Room Maintenance QR" />
      </div>
      <div style="margin-top:8pt; font-family:'DejaVu Sans Mono', monospace; font-size:7.6pt; color:#334155;">
        <bdi dir="ltr" style="unicode-bidi:isolate;">HMAC-SHA256 Tenant-Bound Token · Sig: {esc(sig_hint)} · Tenant: {esc(tenant.slug)}</bdi>
      </div>
      <div style="margin-top:4pt; font-size:8pt; color:#64748B;">
        {'البروجكتر · التكييف · الأجهزة المعملية · الكهرباء · الأثاث · الشبكة' if is_ar else 'Projector · AC/HVAC · Lab Instruments · Electrical · Furniture · IT Network'}
      </div>
    </div>
    """

    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="ROOM_QR_MAINTENANCE_PLAQUE",
        title_ar=f"لوحة QR للصيانة الذكية — {room['room_code']}",
        title_en=f"Scan-to-Report Room Maintenance Plaque — {room['room_code']}",
        subtitle_ar=room["name_ar"],
        subtitle_en=room["name_en"],
        locale="ar" if is_ar else "en",
        document_no=f"QRP-{room['room_code']}",
        entity_id=room["id"],
        key_values=[
            ("رمز القاعة" if is_ar else "Room Code", room["room_code"]),
            ("المبنى" if is_ar else "Building", bldg_label or "—"),
            ("النوع" if is_ar else "Room Type", room["room_type"]),
            ("السعة" if is_ar else "Seating Capacity", str(room["seating_capacity"] or 0)),
        ],
        body_html=body_html,
        include_signatures=False,
        record_verification=True,
        created_by=user.user_id,
        metadata={"room_id": room["id"], "room_code": room["room_code"], "sig_hint": sig_hint},
    )

    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="room-qr-plaque-{room["room_code"]}.pdf"',
            "X-Document-SHA256": rendered.sha256_hash,
        },
    )


@assets_maintenance_router.post("/tickets/scan-report", status_code=status.HTTP_201_CREATED)
async def scan_report_maintenance_ticket(
    payload: TicketScanReportIn,
    db: AsyncSession = Depends(get_tenant_db),
    tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_ticket_report),
) -> dict[str, Any]:
    verified = verify_room_qr_token(payload.qr_token, expected_tenant_slug=tenant.slug)
    if not verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "INVALID_ROOM_QR_TOKEN",
                "message_ar": "رمز QR الخاص بالقاعة غير صالح أو مزوّر أو ينتمي لمنشأة أخرى.",
                "message_en": "Invalid, tampered, or cross-tenant room maintenance QR token.",
            },
        )

    room_id = verified["room_id"]
    room_exists = (
        await db.execute(
            text("SELECT id::text FROM facility_rooms WHERE id = CAST(:rid AS uuid)"),
            {"rid": room_id},
        )
    ).scalar_one_or_none()
    if not room_exists:
        raise HTTPException(status_code=404, detail="Room referenced by QR token does not exist in this tenant.")

    if payload.asset_id:
        asset_exists = (
            await db.execute(
                text("SELECT id::text FROM facility_fixed_assets WHERE id = CAST(:aid AS uuid)"),
                {"aid": str(payload.asset_id)},
            )
        ).scalar_one_or_none()
        if not asset_exists:
            raise HTTPException(status_code=404, detail="Linked fixed asset not found.")
        await db.execute(
            text(
                """
                UPDATE facility_fixed_assets
                SET condition_status = 'UNDER_MAINTENANCE', updated_at = NOW()
                WHERE id = CAST(:aid AS uuid) AND condition_status <> 'RETIRED'
                """
            ),
            {"aid": str(payload.asset_id)},
        )

    tno = f"MNT-{datetime.now(timezone.utc).year}-{secrets.token_hex(3).upper()}"
    reporter_name = (
        payload.reporter_name.strip()
        if payload.reporter_name and payload.reporter_name.strip()
        else (user.full_name_ar or user.full_name_en or user.username)
    )
    tid = (
        await db.execute(
            text(
                """
                INSERT INTO room_maintenance_tickets (
                    ticket_number, room_id, asset_id, issue_category, priority,
                    title, description, reported_via_qr, reported_by_user_id,
                    reporter_name, status
                )
                VALUES (
                    :tno, CAST(:rid AS uuid), CAST(:aid AS uuid), :icat, :prio,
                    :title, :desc, TRUE, CAST(:rby AS uuid),
                    :rname, 'OPEN'
                )
                RETURNING id::text
                """
            ),
            {
                "tno": tno,
                "rid": room_id,
                "aid": str(payload.asset_id) if payload.asset_id else None,
                "icat": payload.issue_category,
                "prio": payload.priority,
                "title": payload.title.strip(),
                "desc": payload.description.strip() if payload.description else None,
                "rby": user.user_id,
                "rname": reporter_name[:120] if reporter_name else None,
            },
        )
    ).scalar_one()
    await db.commit()

    enriched = await _fetch_ticket_by_id(db, tid)
    assert enriched is not None
    return enriched


@assets_maintenance_router.get("/tickets")
async def list_maintenance_tickets(
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    issue_category: str | None = Query(default=None),
    room_id: UUID | None = Query(default=None),
    reported_via_qr: bool | None = Query(default=None),
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(_require_assets_read),
) -> dict[str, Any]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if status_filter and status_filter.upper() != "ALL":
        conds.append("t.status = :st")
        params["st"] = status_filter.upper()
    if priority and priority.upper() != "ALL":
        conds.append("t.priority = :prio")
        params["prio"] = priority.upper()
    if issue_category and issue_category.upper() != "ALL":
        conds.append("t.issue_category = :icat")
        params["icat"] = issue_category.upper()
    if room_id:
        conds.append("t.room_id = CAST(:rid AS uuid)")
        params["rid"] = str(room_id)
    if reported_via_qr is not None:
        conds.append("t.reported_via_qr = :via_qr")
        params["via_qr"] = reported_via_qr

    rows = (
        await db.execute(
            text(
                f"""
                SELECT t.id::text AS id, t.ticket_number,
                       t.room_id::text AS room_id,
                       r.room_code, r.name_ar AS room_name_ar, r.name_en AS room_name_en,
                       b.name_ar AS building_name_ar, b.name_en AS building_name_en,
                       t.asset_id::text AS asset_id,
                       a.asset_tag, a.name_ar AS asset_name_ar, a.name_en AS asset_name_en,
                       t.issue_category, t.priority, t.title, t.description,
                       t.reported_via_qr, t.reported_by_user_id::text AS reported_by_user_id,
                       t.reporter_name,
                       t.assigned_to_user_id::text AS assigned_to_user_id,
                       au.full_name_ar AS assigned_to_name_ar,
                       au.full_name_en AS assigned_to_name_en,
                       t.repair_cost, t.status, t.resolved_at, t.resolution_notes,
                       t.created_at, t.updated_at
                FROM room_maintenance_tickets t
                JOIN facility_rooms r ON r.id = t.room_id
                LEFT JOIN facility_buildings b ON b.id = r.building_id
                LEFT JOIN facility_fixed_assets a ON a.id = t.asset_id
                LEFT JOIN users au ON au.id = t.assigned_to_user_id
                WHERE {" AND ".join(conds)}
                ORDER BY
                    CASE t.status
                        WHEN 'OPEN' THEN 1
                        WHEN 'IN_PROGRESS' THEN 2
                        WHEN 'RESOLVED' THEN 3
                        ELSE 4
                    END ASC,
                    CASE t.priority
                        WHEN 'CRITICAL_SAFETY' THEN 1
                        WHEN 'HIGH' THEN 2
                        WHEN 'MEDIUM' THEN 3
                        ELSE 4
                    END ASC,
                    t.created_at DESC
                LIMIT 300
                """
            ),
            params,
        )
    ).mappings().all()

    items = [_serialize_ticket(dict(r)) for r in rows]
    return {"items": items, "total": len(items)}


@assets_maintenance_router.post("/tickets", status_code=status.HTTP_201_CREATED)
async def create_manual_maintenance_ticket(
    payload: TicketManualCreateIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_ticket_report),
) -> dict[str, Any]:
    room_exists = (
        await db.execute(
            text("SELECT id::text FROM facility_rooms WHERE id = CAST(:rid AS uuid)"),
            {"rid": str(payload.room_id)},
        )
    ).scalar_one_or_none()
    if not room_exists:
        raise HTTPException(status_code=404, detail="Facility room not found.")

    if payload.asset_id:
        asset_exists = (
            await db.execute(
                text("SELECT id::text FROM facility_fixed_assets WHERE id = CAST(:aid AS uuid)"),
                {"aid": str(payload.asset_id)},
            )
        ).scalar_one_or_none()
        if not asset_exists:
            raise HTTPException(status_code=404, detail="Linked fixed asset not found.")
        await db.execute(
            text(
                """
                UPDATE facility_fixed_assets
                SET condition_status = 'UNDER_MAINTENANCE', updated_at = NOW()
                WHERE id = CAST(:aid AS uuid) AND condition_status <> 'RETIRED'
                """
            ),
            {"aid": str(payload.asset_id)},
        )

    tno = f"MNT-{datetime.now(timezone.utc).year}-{secrets.token_hex(3).upper()}"
    reporter_name = (
        payload.reporter_name.strip()
        if payload.reporter_name and payload.reporter_name.strip()
        else (user.full_name_ar or user.full_name_en or user.username)
    )
    tid = (
        await db.execute(
            text(
                """
                INSERT INTO room_maintenance_tickets (
                    ticket_number, room_id, asset_id, issue_category, priority,
                    title, description, reported_via_qr, reported_by_user_id,
                    reporter_name, status
                )
                VALUES (
                    :tno, CAST(:rid AS uuid), CAST(:aid AS uuid), :icat, :prio,
                    :title, :desc, FALSE, CAST(:rby AS uuid),
                    :rname, 'OPEN'
                )
                RETURNING id::text
                """
            ),
            {
                "tno": tno,
                "rid": str(payload.room_id),
                "aid": str(payload.asset_id) if payload.asset_id else None,
                "icat": payload.issue_category,
                "prio": payload.priority,
                "title": payload.title.strip(),
                "desc": payload.description.strip() if payload.description else None,
                "rby": user.user_id,
                "rname": reporter_name[:120] if reporter_name else None,
            },
        )
    ).scalar_one()
    await db.commit()

    enriched = await _fetch_ticket_by_id(db, tid)
    assert enriched is not None
    return enriched


@assets_maintenance_router.patch("/tickets/{ticket_id}/status")
async def update_maintenance_ticket_status(
    ticket_id: UUID,
    payload: TicketStatusPatchIn,
    db: AsyncSession = Depends(get_tenant_db),
    _tenant: TenantContext = Depends(resolve_tenant),
    user: AuthenticatedUser = Depends(_require_ticket_manage),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, ticket_number, asset_id::text AS asset_id,
                       repair_cost, status
                FROM room_maintenance_tickets
                WHERE id = CAST(:tid AS uuid)
                FOR UPDATE
                """
            ),
            {"tid": str(ticket_id)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Maintenance ticket not found.")

    effective_cost = (
        payload.repair_cost
        if payload.repair_cost is not None
        else Decimal(str(existing["repair_cost"] or "0"))
    )

    # Optional spare-part consumption from campus_store_items
    if payload.spare_item_id and payload.spare_quantity:
        spare = (
            await db.execute(
                text(
                    """
                    SELECT id::text AS id, sku, unit_price, stock_on_hand
                    FROM campus_store_items
                    WHERE id = CAST(:iid AS uuid)
                    FOR UPDATE
                    """
                ),
                {"iid": str(payload.spare_item_id)},
            )
        ).mappings().first()
        if not spare:
            raise HTTPException(status_code=404, detail="Spare-part store item not found.")
        if int(spare["stock_on_hand"]) < payload.spare_quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "INSUFFICIENT_STORE_STOCK",
                    "sku": spare["sku"],
                    "stock_on_hand": int(spare["stock_on_hand"]),
                    "requested_quantity": payload.spare_quantity,
                    "message_ar": f"الرصيد غير كافٍ لقطعة الغيار ({spare['sku']}).",
                    "message_en": f"Insufficient spare-part stock for SKU '{spare['sku']}'.",
                },
            )
        await db.execute(
            text(
                """
                UPDATE campus_store_items
                SET stock_on_hand = stock_on_hand - :qty, updated_at = NOW()
                WHERE id = CAST(:iid AS uuid)
                """
            ),
            {"qty": payload.spare_quantity, "iid": spare["id"]},
        )
        await db.execute(
            text(
                """
                INSERT INTO campus_store_movements (
                    item_id, movement_type, quantity, ticket_id, notes, created_by_user_id
                )
                VALUES (
                    CAST(:iid AS uuid), 'MAINTENANCE_CONSUME', :qty, CAST(:tid AS uuid),
                    :notes, CAST(:uid AS uuid)
                )
                """
            ),
            {
                "iid": spare["id"],
                "qty": payload.spare_quantity,
                "tid": existing["id"],
                "notes": f"Consumed for maintenance ticket {existing['ticket_number']}",
                "uid": user.user_id,
            },
        )
        if payload.repair_cost is None:
            spare_val = Decimal(str(spare["unit_price"] or "0")) * Decimal(payload.spare_quantity)
            effective_cost = (effective_cost + spare_val).quantize(Decimal("0.01"))

    sets = [
        "status = :st",
        "repair_cost = :cost",
        "updated_at = NOW()",
    ]
    params: dict[str, Any] = {
        "st": payload.status,
        "cost": effective_cost,
        "tid": existing["id"],
    }
    if payload.assigned_to_user_id is not None:
        sets.append("assigned_to_user_id = CAST(:assignee AS uuid)")
        params["assignee"] = str(payload.assigned_to_user_id)
    if payload.resolution_notes is not None:
        sets.append("resolution_notes = :rnotes")
        params["rnotes"] = payload.resolution_notes.strip() or None
    if payload.status in ("RESOLVED", "VERIFIED_CLOSED"):
        sets.append("resolved_at = COALESCE(resolved_at, NOW())")

    await db.execute(
        text(f"UPDATE room_maintenance_tickets SET {', '.join(sets)} WHERE id = CAST(:tid AS uuid)"),
        params,
    )

    if payload.status in ("RESOLVED", "VERIFIED_CLOSED") and existing["asset_id"]:
        other_open = (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*)::int
                    FROM room_maintenance_tickets
                    WHERE asset_id = CAST(:aid AS uuid)
                      AND id <> CAST(:tid AS uuid)
                      AND status IN ('OPEN', 'IN_PROGRESS')
                    """
                ),
                {"aid": existing["asset_id"], "tid": existing["id"]},
            )
        ).scalar_one()
        if int(other_open or 0) == 0:
            await db.execute(
                text(
                    """
                    UPDATE facility_fixed_assets
                    SET condition_status = 'OPERATIONAL', updated_at = NOW()
                    WHERE id = CAST(:aid AS uuid) AND condition_status = 'UNDER_MAINTENANCE'
                    """
                ),
                {"aid": existing["asset_id"]},
            )

    await db.commit()
    enriched = await _fetch_ticket_by_id(db, existing["id"])
    assert enriched is not None
    return enriched
