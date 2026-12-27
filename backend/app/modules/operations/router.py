"""Operations Router: Bus Routes/Boarding, Library ISBN Catalog & Loans, and School Store Inventory."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import validate_textbook_inventory_sector_rule
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    get_current_user,
    require_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.documents.pdf_engine import (
    MEDIA_ROOT,
    render_batch_branded_pdfs,
    render_branded_pdf,
)
from app.modules.finance.gl_service import (
    post_inventory_sale_journal,
    post_inventory_stock_in_journal,
    quantize_money,
)
from app.modules.library.router import (
    ALLOWED_COVER_EXTENSIONS,
    MAX_COVER_IMAGE_BYTES,
    _assert_portal_student_access,
    validate_library_upload_bytes,
)

operations_router = APIRouter(prefix="/api/v1/operations", tags=["Transport, Library & Inventory"])

_INVENTORY_SPEC_EXTENSIONS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

_ITEM_TYPE_TO_CATEGORY: dict[str, str] = {
    "TEXTBOOK": "TEXTBOOK",
    "UNIFORM": "UNIFORM",
    "LAB_SUPPLY": "LAB_SUPPLY",
    "IT_EQUIPMENT": "IT_EQUIPMENT",
    "STATIONERY": "STATIONERY",
    "GENERAL": "GENERAL",
}

_CATEGORY_TO_ITEM_TYPE: dict[str, str] = {
    "TEXTBOOK": "TEXTBOOK",
    "UNIFORM": "UNIFORM",
    "LAB_ASSET": "LAB_SUPPLY",
    "LAB_SUPPLY": "LAB_SUPPLY",
    "IT_EQUIPMENT": "IT_EQUIPMENT",
    "STATIONERY": "STATIONERY",
    "LIBRARY_BOOK": "GENERAL",
    "GENERAL": "GENERAL",
}


def _resolve_inventory_media_dir(tenant_slug: str, subdir: str) -> tuple[Path, str]:
    slug = tenant_slug.strip().lower()
    if not slug or "/" in slug or "\\" in slug or ".." in slug:
        raise HTTPException(status_code=400, detail="Invalid tenant slug.")
    root = Path(os.getenv("MEDIA_ROOT", str(MEDIA_ROOT))).resolve()
    inv_root = (root / slug / "inventory").resolve()
    target = (inv_root / subdir).resolve()
    if not target.is_relative_to(inv_root):
        raise HTTPException(status_code=400, detail="Invalid inventory media subdirectory.")
    target.mkdir(parents=True, exist_ok=True)
    return target, f"/media/{slug}/inventory/{subdir}"


def _resolve_confined_inventory_file(url_path: str, tenant_slug: str) -> Path:
    slug = tenant_slug.strip().lower()
    prefix = f"/media/{slug}/inventory/"
    cleaned = (url_path or "").strip()
    if not cleaned.startswith(prefix) or ".." in cleaned or "\\" in cleaned:
        raise HTTPException(status_code=403, detail="Inventory file outside tenant confinement.")
    rel = cleaned[len(prefix):]
    root = Path(os.getenv("MEDIA_ROOT", str(MEDIA_ROOT))).resolve()
    inv_root = (root / slug / "inventory").resolve()
    candidate = (inv_root / rel).resolve()
    if not candidate.is_relative_to(inv_root) or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Inventory file not found.")
    return candidate


# ------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------
class BusStopSpec(BaseModel):
    name_en: str = Field(..., min_length=1, max_length=120)
    name_ar: str = Field(..., min_length=1, max_length=120)
    pickup_time: str = Field(..., min_length=4, max_length=10)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)


class TransportRouteCreate(BaseModel):
    campus_id: UUID
    route_code: str = Field(..., min_length=2, max_length=30)
    name_en: str = Field(..., min_length=2, max_length=150)
    name_ar: str = Field(..., min_length=2, max_length=150)
    vehicle_plate: str | None = Field(default=None, max_length=30)
    seat_capacity: int = Field(default=30, ge=1, le=120)
    driver_user_id: UUID | None = None
    stops: list[BusStopSpec] = Field(default_factory=list)


class StudentTransportAssignRequest(BaseModel):
    student_id: UUID
    route_id: UUID
    academic_year_id: UUID
    pickup_stop: str | None = Field(default=None, max_length=150)
    dropoff_stop: str | None = Field(default=None, max_length=150)


class TransportBoardingLogRequest(BaseModel):
    student_id: UUID
    route_id: UUID
    direction: Literal["PICKUP", "DROPOFF"]
    scan_method: Literal["QR_SCAN", "RFID", "MANUAL"] = "QR_SCAN"
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)


class InventoryItemCreate(BaseModel):
    campus_id: UUID
    sku: str = Field(..., min_length=2, max_length=50)
    item_category: Literal[
        "UNIFORM", "TEXTBOOK", "LIBRARY_BOOK", "LAB_ASSET",
        "LAB_SUPPLY", "IT_EQUIPMENT", "STATIONERY", "GENERAL",
    ] | None = None
    item_type: Literal[
        "TEXTBOOK", "UNIFORM", "LAB_SUPPLY", "IT_EQUIPMENT", "STATIONERY", "GENERAL"
    ] | None = None
    grade_id: UUID | None = None
    subject_id: UUID | None = None
    isbn: str | None = Field(default=None, max_length=32)
    isbn_or_sku: str | None = Field(default=None, max_length=64)
    name_en: str = Field(..., min_length=2, max_length=255)
    name_ar: str = Field(..., min_length=2, max_length=255)
    warehouse_location: str | None = Field(default=None, max_length=120)
    unit_of_measure: str = Field(default="PCS", max_length=32)
    quantity_on_hand: int = Field(default=0, ge=0)
    reorder_level: int = Field(default=5, ge=0)
    unit_price: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    sale_price: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    unit_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    supplier_vendor_id: UUID | None = None
    cover_or_photo_url: str | None = Field(default=None, max_length=500)
    description_en: str | None = None
    description_ar: str | None = None


class LibraryLoanCreate(BaseModel):
    item_id: UUID
    borrower_user_id: UUID
    due_date: date
    loan_type: Literal["LIBRARY", "PUBLIC_TEXTBOOK_LOAN"] | None = None


class LibraryLoanReturnRequest(BaseModel):
    return_condition: Literal["GOOD", "WORN", "DAMAGED", "LOST"] = "GOOD"
    daily_overdue_fine: Decimal = Field(default=Decimal("1.00"), ge=Decimal("0.00"))


class InventoryTransactionCreate(BaseModel):
    item_id: UUID
    tx_type: Literal["STOCK_IN", "STOCK_OUT", "STUDENT_SALE", "TEXTBOOK_LOAN", "ADJUSTMENT"]
    quantity: int = Field(..., gt=0)
    adjustment_direction: Literal["INCREASE", "DECREASE"] = "DECREASE"
    unit_price: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    unit_cost: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    reference_student_id: UUID | None = None
    paid_in_cash: bool = True
    notes: str | None = Field(default=None, max_length=500)


# ------------------------------------------------------------------
# 1. Transport Routes, Student Assignments & Boarding Logs
# ------------------------------------------------------------------
@operations_router.post("/transport/routes", status_code=status.HTTP_201_CREATED)
async def create_transport_route(
    payload: TransportRouteCreate,
    current_user: AuthenticatedUser = Depends(require_permission("operations.transport.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO transport_routes (
                    campus_id, route_code, name_en, name_ar, vehicle_plate,
                    seat_capacity, driver_user_id, stops_json
                )
                VALUES (
                    :campus_id, :route_code, :name_en, :name_ar, :vehicle_plate,
                    :seat_capacity, :driver_user_id, CAST(:stops_json AS jsonb)
                )
                RETURNING id, campus_id, route_code, name_en, name_ar, vehicle_plate,
                          seat_capacity, stops_json, is_active
                """
            ),
            {
                "campus_id": payload.campus_id,
                "route_code": payload.route_code.strip().upper(),
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "vehicle_plate": payload.vehicle_plate,
                "seat_capacity": payload.seat_capacity,
                "driver_user_id": payload.driver_user_id,
                "stops_json": json.dumps([s.model_dump() for s in payload.stops]),
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": str(row["id"]),
        "campus_id": str(row["campus_id"]),
        "route_code": row["route_code"],
        "name_en": row["name_en"],
        "name_ar": row["name_ar"],
        "vehicle_plate": row["vehicle_plate"],
        "seat_capacity": row["seat_capacity"],
        "stops": row["stops_json"],
    }


@operations_router.get("/transport/routes")
async def list_transport_routes(
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("operations.transport.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conditions = ["tr.is_active = TRUE"]
    params: dict[str, Any] = {}
    if campus_id is not None:
        conditions.append("tr.campus_id = :campus_id")
        params["campus_id"] = campus_id
    elif current_user.campus_ids and "*" not in current_user.permissions:
        conditions.append("tr.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]

    rows = (
        await db.execute(
            text(
                f"""
                SELECT tr.id, tr.campus_id, tr.route_code, tr.name_en, tr.name_ar,
                       tr.vehicle_plate, tr.seat_capacity, tr.stops_json,
                       COUNT(sta.id) FILTER (WHERE sta.is_active = TRUE) AS assigned_students
                FROM transport_routes tr
                LEFT JOIN student_transport_assignments sta ON sta.route_id = tr.id
                WHERE {' AND '.join(conditions)}
                GROUP BY tr.id
                ORDER BY tr.route_code ASC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            "id": str(r["id"]),
            "campus_id": str(r["campus_id"]),
            "route_code": r["route_code"],
            "name_en": r["name_en"],
            "name_ar": r["name_ar"],
            "vehicle_plate": r["vehicle_plate"],
            "seat_capacity": r["seat_capacity"],
            "assigned_students": int(r["assigned_students"] or 0),
            "seats_available": max(0, int(r["seat_capacity"]) - int(r["assigned_students"] or 0)),
            "stops": r["stops_json"],
        }
        for r in rows
    ]


@operations_router.post("/transport/assignments", status_code=status.HTTP_201_CREATED)
async def assign_student_to_bus_route(
    payload: StudentTransportAssignRequest,
    current_user: AuthenticatedUser = Depends(require_permission("operations.transport.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    route = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, seat_capacity, route_code
                FROM transport_routes
                WHERE id = :rid AND is_active = TRUE
                FOR UPDATE
                """
            ),
            {"rid": payload.route_id},
        )
    ).mappings().first()
    if not route:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transport route not found.")
    assert_campus_access(current_user, route["campus_id"])

    occupied = int(
        (
            await db.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM student_transport_assignments
                    WHERE route_id = :rid
                      AND academic_year_id = :ay_id
                      AND is_active = TRUE
                      AND student_id != :sid
                    """
                ),
                {
                    "rid": payload.route_id,
                    "ay_id": payload.academic_year_id,
                    "sid": payload.student_id,
                },
            )
        ).scalar_one()
        or 0
    )
    if occupied >= int(route["seat_capacity"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Bus route {route['route_code']} has reached full seat capacity ({route['seat_capacity']}).",
        )

    row = (
        await db.execute(
            text(
                """
                INSERT INTO student_transport_assignments (
                    student_id, route_id, academic_year_id, pickup_stop, dropoff_stop, is_active
                )
                VALUES (
                    :student_id, :route_id, :ay_id, :pickup_stop, :dropoff_stop, TRUE
                )
                ON CONFLICT (student_id, academic_year_id)
                DO UPDATE SET
                    route_id = EXCLUDED.route_id,
                    pickup_stop = EXCLUDED.pickup_stop,
                    dropoff_stop = EXCLUDED.dropoff_stop,
                    is_active = TRUE
                RETURNING id, student_id, route_id, academic_year_id, pickup_stop, dropoff_stop
                """
            ),
            {
                "student_id": payload.student_id,
                "route_id": payload.route_id,
                "ay_id": payload.academic_year_id,
                "pickup_stop": payload.pickup_stop,
                "dropoff_stop": payload.dropoff_stop,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": str(row["id"]),
        "student_id": str(row["student_id"]),
        "route_id": str(row["route_id"]),
        "academic_year_id": str(row["academic_year_id"]),
        "pickup_stop": row["pickup_stop"],
        "dropoff_stop": row["dropoff_stop"],
    }


@operations_router.post("/transport/boarding", status_code=status.HTTP_201_CREATED)
async def log_transport_boarding(
    payload: TransportBoardingLogRequest,
    current_user: AuthenticatedUser = Depends(require_permission("attendance.bus_boarding.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    route = (
        await db.execute(
            text("SELECT id, campus_id FROM transport_routes WHERE id = :rid"),
            {"rid": payload.route_id},
        )
    ).mappings().first()
    if not route:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transport route not found.")
    assert_campus_access(current_user, route["campus_id"])

    row = (
        await db.execute(
            text(
                """
                INSERT INTO transport_boarding_logs (
                    student_id, route_id, direction, scan_method,
                    latitude, longitude, recorded_by
                )
                VALUES (
                    :student_id, :route_id, :direction, :scan_method,
                    :lat, :lng, :recorded_by
                )
                RETURNING id, student_id, route_id, direction, scan_method, boarded_at
                """
            ),
            {
                "student_id": payload.student_id,
                "route_id": payload.route_id,
                "direction": payload.direction,
                "scan_method": payload.scan_method,
                "lat": payload.latitude,
                "lng": payload.longitude,
                "recorded_by": current_user.user_id,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": str(row["id"]),
        "student_id": str(row["student_id"]),
        "route_id": str(row["route_id"]),
        "direction": row["direction"],
        "scan_method": row["scan_method"],
        "boarded_at": row["boarded_at"].isoformat(),
    }


# ------------------------------------------------------------------
# 2. Library ISBN Catalog & Circulation Loans
# ------------------------------------------------------------------
@operations_router.post("/library/loans", status_code=status.HTTP_201_CREATED)
async def issue_library_or_textbook_loan(
    payload: LibraryLoanCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Issues a library book or Public-school free academic-year textbook loan."""
    item = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, item_category, quantity_on_hand, name_en
                FROM inventory_items
                WHERE id = :item_id
                FOR UPDATE
                """
            ),
            {"item_id": payload.item_id},
        )
    ).mappings().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Catalog item not found.")
    assert_campus_access(current_user, item["campus_id"])

    if item["item_category"] not in ("LIBRARY_BOOK", "TEXTBOOK"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only LIBRARY_BOOK and TEXTBOOK items can be issued via library loans.",
        )
    if int(item["quantity_on_hand"]) < 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No copies currently available for '{item['name_en']}'.",
        )

    effective_loan_type = payload.loan_type or (
        "PUBLIC_TEXTBOOK_LOAN"
        if tenant.institution_sector == "PUBLIC" and item["item_category"] == "TEXTBOOK"
        else "LIBRARY"
    )

    await db.execute(
        text("UPDATE inventory_items SET quantity_on_hand = quantity_on_hand - 1 WHERE id = :id"),
        {"id": item["id"]},
    )
    loan = (
        await db.execute(
            text(
                """
                INSERT INTO library_loans (item_id, borrower_user_id, loan_type, due_date)
                VALUES (:item_id, :borrower_user_id, :loan_type, :due_date)
                RETURNING id, item_id, borrower_user_id, loan_type, issued_at, due_date
                """
            ),
            {
                "item_id": item["id"],
                "borrower_user_id": payload.borrower_user_id,
                "loan_type": effective_loan_type,
                "due_date": payload.due_date,
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": str(loan["id"]),
        "item_id": str(loan["item_id"]),
        "borrower_user_id": str(loan["borrower_user_id"]),
        "loan_type": loan["loan_type"],
        "issued_at": loan["issued_at"].isoformat(),
        "due_date": str(loan["due_date"]),
    }


@operations_router.patch("/library/loans/{loan_id}/return")
async def return_library_loan(
    loan_id: UUID,
    payload: LibraryLoanReturnRequest,
    current_user: AuthenticatedUser = Depends(require_permission("operations.library.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    loan = (
        await db.execute(
            text(
                """
                SELECT ll.id, ll.item_id, ll.due_date, ll.returned_at, ll.loan_type, ii.campus_id
                FROM library_loans ll
                JOIN inventory_items ii ON ii.id = ll.item_id
                WHERE ll.id = :lid
                FOR UPDATE OF ll, ii
                """
            ),
            {"lid": loan_id},
        )
    ).mappings().first()
    if not loan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan record not found.")
    assert_campus_access(current_user, loan["campus_id"])
    if loan["returned_at"] is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Loan has already been returned.")

    today = date.today()
    overdue_days = max(0, (today - loan["due_date"]).days)
    fine = (
        Decimal("0.00")
        if loan["loan_type"] == "PUBLIC_TEXTBOOK_LOAN" and payload.return_condition in ("GOOD", "WORN")
        else quantize_money(Decimal(overdue_days) * quantize_money(payload.daily_overdue_fine))
    )

    if payload.return_condition != "LOST":
        await db.execute(
            text("UPDATE inventory_items SET quantity_on_hand = quantity_on_hand + 1 WHERE id = :id"),
            {"id": loan["item_id"]},
        )

    await db.execute(
        text(
            """
            UPDATE library_loans
            SET returned_at = :now_ts, return_condition = :cond, fine_amount = :fine
            WHERE id = :lid
            """
        ),
        {
            "now_ts": datetime.now(timezone.utc),
            "cond": payload.return_condition,
            "fine": fine,
            "lid": loan_id,
        },
    )
    await db.commit()
    return {
        "id": str(loan_id),
        "return_condition": payload.return_condition,
        "overdue_days": overdue_days,
        "fine_amount": float(fine),
    }


# ------------------------------------------------------------------
# 3. School Store Inventory (Books, Uniforms, Lab Assets & POS Sales)
# ------------------------------------------------------------------
@operations_router.post("/inventory/items", status_code=status.HTTP_201_CREATED)
async def create_inventory_item(
    payload: InventoryItemCreate,
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    assert_campus_access(current_user, payload.campus_id)

    resolved_type = payload.item_type or _CATEGORY_TO_ITEM_TYPE.get(payload.item_category or "", "GENERAL")
    resolved_category = payload.item_category or _ITEM_TYPE_TO_CATEGORY.get(resolved_type, "GENERAL")
    eff_sale_price = quantize_money(payload.sale_price if payload.sale_price is not None else payload.unit_price)
    eff_cost = quantize_money(payload.unit_cost)
    sku_clean = payload.sku.strip().upper()
    isbn_clean = payload.isbn.strip() if payload.isbn else None
    isbn_or_sku_clean = (payload.isbn_or_sku or isbn_clean or sku_clean).strip()

    row = (
        await db.execute(
            text(
                """
                INSERT INTO inventory_items (
                    campus_id, sku, item_category, item_type, grade_id, subject_id,
                    isbn, isbn_or_sku, name_en, name_ar,
                    warehouse_location, unit_of_measure,
                    quantity_on_hand, reorder_level, unit_price, sale_price, unit_cost,
                    supplier_vendor_id, cover_or_photo_url, description_en, description_ar
                )
                VALUES (
                    :campus_id, :sku, :item_category, :item_type, CAST(:grade_id AS uuid), CAST(:subject_id AS uuid),
                    :isbn, :isbn_or_sku, :name_en, :name_ar,
                    :warehouse_location, :uom,
                    :qty, :reorder, :price, :price, :cost,
                    CAST(:vendor_id AS uuid), :photo_url, :desc_en, :desc_ar
                )
                RETURNING id, campus_id, sku, item_category, item_type,
                          grade_id, subject_id, isbn, isbn_or_sku, name_en, name_ar,
                          warehouse_location, unit_of_measure,
                          quantity_on_hand, reorder_level, unit_price, sale_price, unit_cost,
                          supplier_vendor_id, cover_or_photo_url, spec_sheet_url,
                          description_en, description_ar, is_active
                """
            ),
            {
                "campus_id": payload.campus_id,
                "sku": sku_clean,
                "item_category": resolved_category,
                "item_type": resolved_type,
                "grade_id": str(payload.grade_id) if payload.grade_id else None,
                "subject_id": str(payload.subject_id) if payload.subject_id else None,
                "isbn": isbn_clean,
                "isbn_or_sku": isbn_or_sku_clean,
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "warehouse_location": payload.warehouse_location.strip() if payload.warehouse_location else None,
                "uom": (payload.unit_of_measure or "PCS").strip().upper()[:32],
                "qty": payload.quantity_on_hand,
                "reorder": payload.reorder_level,
                "price": eff_sale_price,
                "cost": eff_cost,
                "vendor_id": str(payload.supplier_vendor_id) if payload.supplier_vendor_id else None,
                "photo_url": payload.cover_or_photo_url,
                "desc_en": payload.description_en,
                "desc_ar": payload.description_ar,
            },
        )
    ).mappings().one()

    # Record opening balance in immutable stock ledger if initial stock > 0
    if payload.quantity_on_hand > 0:
        await db.execute(
            text(
                """
                INSERT INTO inventory_stock_movements (
                    item_id, campus_id, movement_type, quantity_delta, balance_after,
                    unit_cost, unit_price, reference_doc, notes, actor_user_id
                ) VALUES (
                    :item_id, :campus_id, 'STOCK_IN', :qty, :qty,
                    :cost, :price, 'OPENING-STOCK', 'Opening stock balance on item creation',
                    CAST(:actor AS uuid)
                )
                """
            ),
            {
                "item_id": row["id"],
                "campus_id": row["campus_id"],
                "qty": payload.quantity_on_hand,
                "cost": eff_cost,
                "price": eff_sale_price,
                "actor": current_user.user_id,
            },
        )

    await db.commit()
    return {
        "id": str(row["id"]),
        "campus_id": str(row["campus_id"]),
        "sku": row["sku"],
        "item_category": row["item_category"],
        "item_type": row["item_type"],
        "grade_id": str(row["grade_id"]) if row["grade_id"] else None,
        "subject_id": str(row["subject_id"]) if row["subject_id"] else None,
        "isbn": row["isbn"],
        "isbn_or_sku": row["isbn_or_sku"],
        "name_en": row["name_en"],
        "name_ar": row["name_ar"],
        "warehouse_location": row["warehouse_location"],
        "unit_of_measure": row["unit_of_measure"],
        "quantity_on_hand": row["quantity_on_hand"],
        "reorder_level": row["reorder_level"],
        "is_low_stock": row["quantity_on_hand"] <= row["reorder_level"],
        "unit_price": float(row["unit_price"]),
        "sale_price": float(row["sale_price"]),
        "unit_cost": float(row["unit_cost"]),
        "supplier_vendor_id": str(row["supplier_vendor_id"]) if row["supplier_vendor_id"] else None,
        "cover_or_photo_url": row["cover_or_photo_url"],
        "spec_sheet_url": row["spec_sheet_url"],
        "description_en": row["description_en"],
        "description_ar": row["description_ar"],
        "is_active": row["is_active"],
    }


@operations_router.get("/inventory/items")
async def list_inventory_items(
    campus_id: UUID | None = Query(default=None),
    item_category: str | None = Query(default=None),
    item_type: str | None = Query(default=None),
    grade_id: UUID | None = Query(default=None),
    subject_id: UUID | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    isbn: str | None = Query(default=None),
    search: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conditions = ["1=1"]
    params: dict[str, Any] = {}
    if not include_inactive:
        conditions.append("ii.is_active = TRUE")
    if campus_id is not None:
        conditions.append("ii.campus_id = :campus_id")
        params["campus_id"] = campus_id
    elif not current_user.has_all_campus_access and current_user.campus_ids and "*" not in current_user.permissions:
        conditions.append("ii.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]
    if item_category:
        conditions.append("ii.item_category = :item_category")
        params["item_category"] = item_category
    if item_type:
        conditions.append("ii.item_type = :item_type")
        params["item_type"] = item_type.strip().upper()
    if grade_id:
        conditions.append("ii.grade_id = :grade_id")
        params["grade_id"] = grade_id
    if subject_id:
        conditions.append("ii.subject_id = :subject_id")
        params["subject_id"] = subject_id
    if low_stock_only:
        conditions.append("ii.quantity_on_hand <= ii.reorder_level")
    if isbn:
        conditions.append("(ii.isbn = :isbn OR ii.isbn_or_sku = :isbn)")
        params["isbn"] = isbn.strip()
    if search and search.strip():
        conditions.append(
            """(
                ii.sku ILIKE :q OR COALESCE(ii.isbn_or_sku, '') ILIKE :q
                OR ii.name_en ILIKE :q OR ii.name_ar ILIKE :q
                OR COALESCE(ii.warehouse_location, '') ILIKE :q
            )"""
        )
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT ii.id, ii.campus_id, c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       ii.sku, ii.item_category, ii.item_type,
                       ii.grade_id, pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       ii.subject_id, sc.code AS subject_code, sc.name_en AS subject_name_en, sc.name_ar AS subject_name_ar,
                       ii.isbn, COALESCE(ii.isbn_or_sku, ii.isbn, ii.sku) AS isbn_or_sku,
                       ii.name_en, ii.name_ar, ii.warehouse_location, ii.unit_of_measure,
                       ii.quantity_on_hand, ii.reorder_level,
                       ii.unit_price, COALESCE(ii.sale_price, ii.unit_price, 0.00) AS sale_price,
                       COALESCE(ii.unit_cost, 0.00) AS unit_cost,
                       ii.supplier_vendor_id, v.name_en AS vendor_name_en, v.name_ar AS vendor_name_ar,
                       ii.cover_or_photo_url, ii.spec_sheet_url,
                       ii.description_en, ii.description_ar, ii.is_active,
                       (SELECT COUNT(*) FROM inventory_stock_movements m WHERE m.item_id = ii.id)::int AS movement_count,
                       (SELECT COALESCE(SUM(m.quantity_delta), 0) FROM inventory_stock_movements m WHERE m.item_id = ii.id)::int AS ledger_delta_sum
                FROM inventory_items ii
                LEFT JOIN campuses c ON c.id = ii.campus_id
                LEFT JOIN programs_or_grades pg ON pg.id = ii.grade_id
                LEFT JOIN subjects_courses sc ON sc.id = ii.subject_id
                LEFT JOIN vendors v ON v.id = ii.supplier_vendor_id
                WHERE {' AND '.join(conditions)}
                ORDER BY ii.sku ASC
                LIMIT 500
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            "id": str(r["id"]),
            "campus_id": str(r["campus_id"]),
            "campus_name_en": r["campus_name_en"],
            "campus_name_ar": r["campus_name_ar"],
            "sku": r["sku"],
            "item_category": r["item_category"],
            "item_type": r["item_type"],
            "grade_id": str(r["grade_id"]) if r["grade_id"] else None,
            "grade_name_en": r["grade_name_en"],
            "grade_name_ar": r["grade_name_ar"],
            "subject_id": str(r["subject_id"]) if r["subject_id"] else None,
            "subject_code": r["subject_code"],
            "subject_name_en": r["subject_name_en"],
            "subject_name_ar": r["subject_name_ar"],
            "isbn": r["isbn"],
            "isbn_or_sku": r["isbn_or_sku"],
            "name_en": r["name_en"],
            "name_ar": r["name_ar"],
            "warehouse_location": r["warehouse_location"],
            "unit_of_measure": r["unit_of_measure"],
            "quantity_on_hand": r["quantity_on_hand"],
            "ledger_balance": r["ledger_delta_sum"] if r["movement_count"] > 0 else r["quantity_on_hand"],
            "movement_count": r["movement_count"],
            "reorder_level": r["reorder_level"],
            "is_low_stock": r["quantity_on_hand"] <= r["reorder_level"],
            "unit_price": float(r["unit_price"]),
            "sale_price": float(r["sale_price"]),
            "unit_cost": float(r["unit_cost"]),
            "supplier_vendor_id": str(r["supplier_vendor_id"]) if r["supplier_vendor_id"] else None,
            "vendor_name_en": r["vendor_name_en"],
            "vendor_name_ar": r["vendor_name_ar"],
            "cover_or_photo_url": r["cover_or_photo_url"],
            "spec_sheet_url": r["spec_sheet_url"],
            "spec_sheet_stream_url": f"/api/v1/operations/inventory/items/{r['id']}/spec-sheet" if r["spec_sheet_url"] else None,
            "description_en": r["description_en"],
            "description_ar": r["description_ar"],
            "is_active": r["is_active"],
        }
        for r in rows
    ]


@operations_router.post("/inventory/transactions", status_code=status.HTTP_201_CREATED)
async def record_inventory_transaction(
    payload: InventoryTransactionCreate,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Handles Stock-In, Stock-Out, Public Textbook Loan, Adjustments, and POS Sales (with IAS 2 COGS GL posting)."""
    item = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, sku, item_category, quantity_on_hand, unit_price,
                       COALESCE(unit_cost, 0.00) AS unit_cost
                FROM inventory_items
                WHERE id = :id
                FOR UPDATE
                """
            ),
            {"id": payload.item_id},
        )
    ).mappings().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inventory item not found.")
    assert_campus_access(current_user, item["campus_id"])

    validate_textbook_inventory_sector_rule(
        tenant.institution_sector,
        item_category=str(item["item_category"]),
        tx_type=payload.tx_type,
    )

    if payload.tx_type == "STOCK_IN":
        delta = payload.quantity
    elif payload.tx_type == "ADJUSTMENT":
        delta = payload.quantity if payload.adjustment_direction == "INCREASE" else -payload.quantity
    else:
        delta = -payload.quantity

    next_qty = int(item["quantity_on_hand"]) + delta
    if next_qty < 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Insufficient stock for SKU {item['sku']} (on_hand={item['quantity_on_hand']}, requested={payload.quantity}).",
        )

    effective_price = (
        Decimal("0.00")
        if payload.tx_type == "TEXTBOOK_LOAN"
        else quantize_money(payload.unit_price if payload.unit_price is not None else item["unit_price"])
    )
    effective_cost = quantize_money(
        payload.unit_cost if payload.unit_cost is not None else item["unit_cost"]
    )

    await db.execute(
        text("UPDATE inventory_items SET quantity_on_hand = :next_qty WHERE id = :id"),
        {"next_qty": next_qty, "id": item["id"]},
    )

    tx_id = (
        await db.execute(
            text(
                """
                INSERT INTO inventory_transactions (
                    item_id, campus_id, tx_type, stock_delta, unit_price,
                    reference_student_id, notes, created_by
                )
                VALUES (
                    :item_id, :campus_id, :tx_type, :delta, :price,
                    :student_id, :notes, :created_by
                )
                RETURNING id
                """
            ),
            {
                "item_id": item["id"],
                "campus_id": item["campus_id"],
                "tx_type": payload.tx_type,
                "delta": delta,
                "price": effective_price,
                "student_id": payload.reference_student_id,
                "notes": payload.notes,
                "created_by": current_user.user_id,
            },
        )
    ).scalar_one()

    gl_entry = None
    if payload.tx_type == "STUDENT_SALE" and effective_price > Decimal("0.00"):
        gl_entry = await post_inventory_sale_journal(
            db,
            campus_id=item["campus_id"],
            transaction_id=tx_id,
            item_sku=item["sku"],
            sale_amount=quantize_money(effective_price * Decimal(payload.quantity)),
            cost_of_goods_sold=quantize_money(effective_cost * Decimal(payload.quantity)),
            entry_date=date.today(),
            paid_in_cash=payload.paid_in_cash,
            created_by=current_user.user_id,
        )
    elif payload.tx_type == "STOCK_IN" and effective_cost > Decimal("0.00"):
        gl_entry = await post_inventory_stock_in_journal(
            db,
            campus_id=item["campus_id"],
            transaction_id=tx_id,
            item_sku=item["sku"],
            total_cost=quantize_money(effective_cost * Decimal(payload.quantity)),
            entry_date=date.today(),
            created_by=current_user.user_id,
        )

    await db.commit()
    return {
        "transaction_id": str(tx_id),
        "item_id": str(item["id"]),
        "sku": item["sku"],
        "tx_type": payload.tx_type,
        "stock_delta": delta,
        "quantity_on_hand": next_qty,
        "total_amount": float(quantize_money(effective_price * Decimal(payload.quantity))),
        "cost_of_goods_sold": float(quantize_money(effective_cost * Decimal(payload.quantity)))
        if payload.tx_type == "STUDENT_SALE"
        else 0.0,
        "journal_entry": gl_entry,
    }


@operations_router.get("/transport/assignments")
async def list_transport_assignments(
    _user: AuthenticatedUser = Depends(require_permission("operations.transport.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT a.id::text AS id, a.student_id::text AS student_id,
                       s.admission_no, s.full_name_en, s.full_name_ar,
                       a.route_id::text AS route_id, r.route_code, r.name_en AS route_name_en, r.name_ar AS route_name_ar,
                       a.pickup_stop, a.dropoff_stop, a.is_active
                FROM student_transport_assignments a
                JOIN students s ON s.id = a.student_id
                JOIN transport_routes r ON r.id = a.route_id
                ORDER BY r.route_code, s.admission_no
                LIMIT 200
                """
            )
        )
    ).mappings().all()
    return [dict(r) for r in rows]


@operations_router.delete("/transport/routes/{route_id}")
async def deactivate_transport_route(
    route_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("operations.transport.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("UPDATE transport_routes SET is_active = FALSE WHERE id = CAST(:rid AS uuid) RETURNING id::text"),
        {"rid": str(route_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Route not found.")
    await db.commit()
    return {"status": "deactivated", "route_id": str(route_id)}


@operations_router.get("/library/loans")
async def list_library_loans(
    _user: AuthenticatedUser = Depends(require_permission("operations.library.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT l.id::text AS id, l.item_id::text AS item_id,
                       l.borrower_user_id::text AS borrower_user_id,
                       COALESCE(u.full_name_en, '') AS borrower_name_en,
                       COALESCE(u.full_name_ar, '') AS borrower_name_ar,
                       l.loan_type, l.issued_at::text AS issued_at,
                       l.due_date::text AS due_date, l.returned_at::text AS returned_at,
                       l.fine_amount::float AS fine_amount
                FROM library_loans l
                LEFT JOIN users u ON u.id = l.borrower_user_id
                ORDER BY l.issued_at DESC
                LIMIT 100
                """
            )
        )
    ).mappings().all()
    return [dict(r) for r in rows]


class RoutePatchPayload(BaseModel):
    route_code: str | None = Field(default=None, min_length=2, max_length=40)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    vehicle_plate: str | None = None
    seat_capacity: int | None = Field(default=None, ge=1, le=200)
    is_active: bool | None = None


@operations_router.patch("/transport/routes/{route_id}")
async def update_transport_route(
    route_id: UUID,
    payload: RoutePatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("operations.transport.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data]
    row = (
        await db.execute(
            text(f"UPDATE transport_routes SET {', '.join(sets)} WHERE id = CAST(:rid AS uuid) RETURNING id::text AS id, route_code, name_en, name_ar, vehicle_plate, seat_capacity, is_active"),
            {**data, "rid": str(route_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Route not found.")
    await db.commit()
    return dict(row)


class InventoryItemPatchPayload(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    item_type: Literal["TEXTBOOK", "UNIFORM", "LAB_SUPPLY", "IT_EQUIPMENT", "STATIONERY", "GENERAL"] | None = None
    grade_id: UUID | None = None
    subject_id: UUID | None = None
    isbn_or_sku: str | None = Field(default=None, max_length=64)
    warehouse_location: str | None = Field(default=None, max_length=120)
    unit_of_measure: str | None = Field(default=None, max_length=32)
    reorder_level: int | None = Field(default=None, ge=0)
    quantity_on_hand: int | None = Field(default=None, ge=0)
    unit_cost: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    unit_price: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    sale_price: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    supplier_vendor_id: UUID | None = None
    description_en: str | None = None
    description_ar: str | None = None
    is_active: bool | None = None


@operations_router.patch("/inventory/items/{item_id}")
async def update_inventory_item(
    item_id: UUID,
    payload: InventoryItemPatchPayload,
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    existing = (
        await db.execute(
            text("SELECT id, campus_id, quantity_on_hand, unit_cost, unit_price FROM inventory_items WHERE id = :iid FOR UPDATE"),
            {"iid": item_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Inventory item not found.")
    assert_campus_access(current_user, existing["campus_id"])

    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")

    if "sale_price" in data and "unit_price" not in data:
        data["unit_price"] = data["sale_price"]
    elif "unit_price" in data and "sale_price" not in data:
        data["sale_price"] = data["unit_price"]
    if "item_type" in data:
        data["item_category"] = _ITEM_TYPE_TO_CATEGORY.get(data["item_type"], "GENERAL")

    sets = ["updated_at = NOW()"]
    params: dict[str, Any] = {"iid": str(item_id)}
    for k, v in data.items():
        if k in {"grade_id", "subject_id", "supplier_vendor_id"}:
            sets.append(f"{k} = CAST(:{k} AS uuid)")
            params[k] = str(v)
        elif k in {"unit_cost", "unit_price", "sale_price"}:
            sets.append(f"{k} = :{k}")
            params[k] = quantize_money(v)
        else:
            sets.append(f"{k} = :{k}")
            params[k] = v

    row = (
        await db.execute(
            text(
                f"""
                UPDATE inventory_items
                SET {', '.join(sets)}
                WHERE id = CAST(:iid AS uuid)
                RETURNING id::text AS id, sku, item_type, name_en, name_ar,
                          warehouse_location, unit_of_measure,
                          quantity_on_hand, reorder_level,
                          unit_cost::float AS unit_cost,
                          unit_price::float AS unit_price,
                          sale_price::float AS sale_price,
                          is_active
                """
            ),
            params,
        )
    ).mappings().one()

    # Keep immutable movement ledger consistent when direct quantity override occurs
    if "quantity_on_hand" in data and int(data["quantity_on_hand"]) != int(existing["quantity_on_hand"]):
        delta = int(data["quantity_on_hand"]) - int(existing["quantity_on_hand"])
        await db.execute(
            text(
                """
                INSERT INTO inventory_stock_movements (
                    item_id, campus_id, movement_type, quantity_delta, balance_after,
                    unit_cost, unit_price, reference_doc, notes, actor_user_id
                ) VALUES (
                    :item_id, :campus_id, 'ADJUSTMENT', :delta, :bal,
                    :cost, :price, 'DIRECT-EDIT', 'Direct stock edit adjustment',
                    CAST(:actor AS uuid)
                )
                """
            ),
            {
                "item_id": existing["id"],
                "campus_id": existing["campus_id"],
                "delta": delta,
                "bal": int(data["quantity_on_hand"]),
                "cost": quantize_money(existing["unit_cost"] or Decimal("0.00")),
                "price": quantize_money(existing["unit_price"] or Decimal("0.00")),
                "actor": current_user.user_id,
            },
        )

    await db.commit()
    return dict(row)


@operations_router.delete("/inventory/items/{item_id}")
async def delete_inventory_item(
    item_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    existing = (
        await db.execute(
            text("SELECT id, campus_id FROM inventory_items WHERE id = :iid"),
            {"iid": item_id},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Inventory item not found.")
    assert_campus_access(current_user, existing["campus_id"])

    has_ledger = (
        await db.execute(
            text(
                """
                SELECT (
                    EXISTS (SELECT 1 FROM inventory_stock_movements WHERE item_id = :iid)
                    OR EXISTS (SELECT 1 FROM textbook_kit_items WHERE inventory_item_id = :iid)
                )
                """
            ),
            {"iid": item_id},
        )
    ).scalar_one()
    if has_ledger:
        await db.execute(
            text("UPDATE inventory_items SET is_active = FALSE, updated_at = NOW() WHERE id = :iid"),
            {"iid": item_id},
        )
        await db.commit()
        return {"status": "deactivated", "item_id": str(item_id)}

    await db.execute(text("DELETE FROM inventory_items WHERE id = :iid"), {"iid": item_id})
    await db.commit()
    return {"status": "deleted", "item_id": str(item_id)}


@operations_router.post("/inventory/items/{item_id}/upload-media")
async def upload_inventory_item_media(
    item_id: UUID,
    kind: Literal["photo", "spec_sheet"] = Query(default="photo"),
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    item = (
        await db.execute(text("SELECT id, campus_id FROM inventory_items WHERE id = :iid"), {"iid": item_id})
    ).mappings().first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found.")
    assert_campus_access(current_user, item["campus_id"])

    raw = await file.read()
    exts = ALLOWED_COVER_EXTENSIONS if kind == "photo" else _INVENTORY_SPEC_EXTENSIONS
    try:
        display_name, disk_name, mime, _ = validate_library_upload_bytes(
            file.filename or ("item.png" if kind == "photo" else "spec.pdf"),
            raw,
            allowed_extensions=exts,
            max_bytes=MAX_COVER_IMAGE_BYTES if kind == "photo" else 25 * 1024 * 1024,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    subdir = "photos" if kind == "photo" else "specs"
    target_dir, url_prefix = _resolve_inventory_media_dir(tenant.slug, subdir)
    dest = (target_dir / disk_name).resolve()
    if not dest.is_relative_to(target_dir):
        raise HTTPException(status_code=400, detail="Path confinement violation.")
    dest.write_bytes(raw)
    media_url = f"{url_prefix}/{disk_name}"

    col = "cover_or_photo_url" if kind == "photo" else "spec_sheet_url"
    await db.execute(
        text(f"UPDATE inventory_items SET {col} = :url, updated_at = NOW() WHERE id = :iid"),
        {"url": media_url, "iid": item_id},
    )
    await db.commit()
    return {
        "item_id": str(item_id),
        "kind": kind,
        "url": media_url,
        "original_filename": display_name,
        "mime_type": mime,
        "size_bytes": len(raw),
    }


@operations_router.get("/inventory/items/{item_id}/spec-sheet")
async def stream_inventory_spec_sheet(
    item_id: UUID,
    tenant: TenantContext = Depends(resolve_tenant),
    _user: AuthenticatedUser = Depends(require_permission("operations.inventory.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> FileResponse:
    url = (
        await db.execute(text("SELECT spec_sheet_url FROM inventory_items WHERE id = :iid"), {"iid": item_id})
    ).scalar_one_or_none()
    if not url:
        raise HTTPException(status_code=404, detail="No spec sheet attached to this inventory item.")
    disk_path = _resolve_confined_inventory_file(str(url), tenant.slug)
    mime = "application/pdf" if disk_path.suffix.lower() == ".pdf" else "image/png"
    return FileResponse(
        path=str(disk_path),
        media_type=mime,
        headers={
            "Content-Disposition": f'inline; filename="{disk_path.name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


# ------------------------------------------------------------------
# 4. Atomic Immutable Stock Movements Ledger (Phase 4)
# ------------------------------------------------------------------
class InventoryStockMovementCreate(BaseModel):
    item_id: UUID
    movement_type: Literal[
        "STOCK_IN", "STOCK_OUT", "TRANSFER", "ADJUSTMENT", "STUDENT_ISSUE", "STUDENT_RETURN"
    ]
    quantity: int = Field(..., gt=0, le=100000)
    adjustment_direction: Literal["INCREASE", "DECREASE"] = "DECREASE"
    target_campus_id: UUID | None = None
    target_item_id: UUID | None = None
    unit_cost: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    unit_price: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    reference_doc: str | None = Field(default=None, max_length=120)
    reference_student_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=500)
    allow_negative_stock: bool = False
    post_to_gl: bool = False


@operations_router.get("/inventory/movements")
async def list_inventory_stock_movements(
    item_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    movement_type: str | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=250, ge=1, le=1000),
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conds = ["1=1"]
    params: dict[str, Any] = {"lim": limit}
    if item_id:
        conds.append("m.item_id = :iid")
        params["iid"] = item_id
    if campus_id:
        conds.append("m.campus_id = :cid")
        params["cid"] = campus_id
    elif not current_user.has_all_campus_access and current_user.campus_ids and "*" not in current_user.permissions:
        conds.append("m.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]
    if movement_type and movement_type.upper() != "ALL":
        conds.append("m.movement_type = :mt")
        params["mt"] = movement_type.strip().upper()
    if student_id:
        conds.append("m.reference_student_id = :sid")
        params["sid"] = student_id
    if search and search.strip():
        conds.append(
            """(
                ii.sku ILIKE :q OR ii.name_en ILIKE :q OR ii.name_ar ILIKE :q
                OR COALESCE(m.reference_doc, '') ILIKE :q OR COALESCE(m.notes, '') ILIKE :q
                OR COALESCE(s.full_name_en, '') ILIKE :q OR COALESCE(s.full_name_ar, '') ILIKE :q
            )"""
        )
        params["q"] = f"%{search.strip()}%"

    rows = (
        await db.execute(
            text(
                f"""
                SELECT m.id::text AS id, m.item_id::text AS item_id,
                       ii.sku, ii.item_type, ii.name_en AS item_name_en, ii.name_ar AS item_name_ar,
                       m.campus_id::text AS campus_id, c.name_en AS campus_name_en, c.name_ar AS campus_name_ar,
                       m.target_campus_id::text AS target_campus_id,
                       tc.name_en AS target_campus_name_en, tc.name_ar AS target_campus_name_ar,
                       m.movement_type, m.quantity_delta, m.balance_after,
                       m.unit_cost::float AS unit_cost, m.unit_price::float AS unit_price,
                       m.reference_doc, m.reference_student_id::text AS reference_student_id,
                       s.admission_no AS student_code, s.full_name_en AS student_name_en, s.full_name_ar AS student_name_ar,
                       m.distribution_id::text AS distribution_id,
                       m.notes, m.actor_user_id::text AS actor_user_id,
                       COALESCE(u.full_name_en, u.username) AS actor_name_en,
                       COALESCE(u.full_name_ar, u.username) AS actor_name_ar,
                       m.created_at
                FROM inventory_stock_movements m
                JOIN inventory_items ii ON ii.id = m.item_id
                LEFT JOIN campuses c ON c.id = m.campus_id
                LEFT JOIN campuses tc ON tc.id = m.target_campus_id
                LEFT JOIN students s ON s.id = m.reference_student_id
                LEFT JOIN users u ON u.id = m.actor_user_id
                WHERE {' AND '.join(conds)}
                ORDER BY m.created_at DESC
                LIMIT :lim
                """
            ),
            params,
        )
    ).mappings().all()

    out = []
    for r in rows:
        d = dict(r)
        if hasattr(d.get("created_at"), "isoformat"):
            d["created_at"] = d["created_at"].isoformat()
        out.append(d)
    return out


@operations_router.post("/inventory/movements", status_code=status.HTTP_201_CREATED)
async def create_inventory_stock_movement(
    body: InventoryStockMovementCreate,
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Atomic immutable stock ledger transaction (Stock In / Out / Campus Transfer / Audit Adjustment)."""
    item = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, sku, item_category, item_type, grade_id, subject_id,
                       isbn, isbn_or_sku, name_en, name_ar, unit_of_measure,
                       quantity_on_hand, reorder_level, unit_price, sale_price,
                       COALESCE(unit_cost, 0.00) AS unit_cost
                FROM inventory_items
                WHERE id = :iid
                FOR UPDATE
                """
            ),
            {"iid": body.item_id},
        )
    ).mappings().first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found.")
    assert_campus_access(current_user, item["campus_id"])

    if body.movement_type in ("STOCK_IN", "STUDENT_RETURN"):
        delta = body.quantity
    elif body.movement_type == "ADJUSTMENT":
        delta = body.quantity if body.adjustment_direction == "INCREASE" else -body.quantity
    else:
        delta = -body.quantity

    next_qty = int(item["quantity_on_hand"]) + delta
    if next_qty < 0 and not body.allow_negative_stock:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Insufficient stock for SKU {item['sku']} "
                f"(on_hand={item['quantity_on_hand']}, requested={body.quantity})."
            ),
        )

    eff_cost = quantize_money(body.unit_cost if body.unit_cost is not None else item["unit_cost"])
    eff_price = quantize_money(body.unit_price if body.unit_price is not None else item["sale_price"])

    await db.execute(
        text("UPDATE inventory_items SET quantity_on_hand = :nq, updated_at = NOW() WHERE id = :iid"),
        {"nq": next_qty, "iid": item["id"]},
    )

    mov = (
        await db.execute(
            text(
                """
                INSERT INTO inventory_stock_movements (
                    item_id, campus_id, target_campus_id, movement_type,
                    quantity_delta, balance_after, unit_cost, unit_price,
                    reference_doc, reference_student_id, notes, actor_user_id
                ) VALUES (
                    :iid, :cid, CAST(:tcid AS uuid), :mtype,
                    :delta, :bal, :cost, :price,
                    :ref_doc, CAST(:sid AS uuid), :notes, CAST(:actor AS uuid)
                )
                RETURNING id::text AS id, item_id::text AS item_id, campus_id::text AS campus_id,
                          movement_type, quantity_delta, balance_after,
                          unit_cost::float AS unit_cost, reference_doc, created_at
                """
            ),
            {
                "iid": item["id"],
                "cid": item["campus_id"],
                "tcid": str(body.target_campus_id) if body.target_campus_id else None,
                "mtype": body.movement_type,
                "delta": delta,
                "bal": next_qty,
                "cost": eff_cost,
                "price": eff_price,
                "ref_doc": body.reference_doc,
                "sid": str(body.reference_student_id) if body.reference_student_id else None,
                "notes": body.notes,
                "actor": current_user.user_id,
            },
        )
    ).mappings().one()

    target_movement: dict[str, Any] | None = None
    if body.movement_type == "TRANSFER":
        if not body.target_campus_id:
            raise HTTPException(status_code=422, detail="target_campus_id is required for TRANSFER movement.")
        assert_campus_access(current_user, body.target_campus_id)
        if str(body.target_campus_id) == str(item["campus_id"]):
            raise HTTPException(status_code=422, detail="Source and target campus must differ for TRANSFER.")

        target_item = None
        if body.target_item_id:
            target_item = (
                await db.execute(
                    text("SELECT id, campus_id, quantity_on_hand, sku FROM inventory_items WHERE id = :tid FOR UPDATE"),
                    {"tid": body.target_item_id},
                )
            ).mappings().first()
        if not target_item:
            target_item = (
                await db.execute(
                    text(
                        """
                        SELECT id, campus_id, quantity_on_hand, sku
                        FROM inventory_items
                        WHERE campus_id = :tcid AND isbn_or_sku = :isk
                        LIMIT 1
                        FOR UPDATE
                        """
                    ),
                    {"tcid": body.target_campus_id, "isk": item["isbn_or_sku"] or item["sku"]},
                )
            ).mappings().first()

        if not target_item:
            t_campus_code = (
                await db.execute(text("SELECT code FROM campuses WHERE id = :tcid"), {"tcid": body.target_campus_id})
            ).scalar_one_or_none() or str(body.target_campus_id)[:6].upper()
            new_sku = f"{item['sku']}-{t_campus_code}"[:50]
            target_item = (
                await db.execute(
                    text(
                        """
                        INSERT INTO inventory_items (
                            campus_id, sku, item_category, item_type, grade_id, subject_id,
                            isbn, isbn_or_sku, name_en, name_ar, unit_of_measure,
                            quantity_on_hand, reorder_level, unit_price, sale_price, unit_cost
                        ) VALUES (
                            :tcid, :sku, :icat, :itype, :gid, :subid,
                            :isbn, :isk, :nen, :nar, :uom,
                            0, :reord, :up, :sp, :uc
                        )
                        RETURNING id, campus_id, quantity_on_hand, sku
                        """
                    ),
                    {
                        "tcid": body.target_campus_id,
                        "sku": new_sku,
                        "icat": item["item_category"],
                        "itype": item["item_type"],
                        "gid": item["grade_id"],
                        "subid": item["subject_id"],
                        "isbn": item["isbn"],
                        "isk": item["isbn_or_sku"] or item["sku"],
                        "nen": item["name_en"],
                        "nar": item["name_ar"],
                        "uom": item["unit_of_measure"],
                        "reord": item["reorder_level"],
                        "up": item["unit_price"],
                        "sp": item["sale_price"],
                        "uc": eff_cost,
                    },
                )
            ).mappings().one()

        t_next = int(target_item["quantity_on_hand"]) + body.quantity
        await db.execute(
            text("UPDATE inventory_items SET quantity_on_hand = :nq, updated_at = NOW() WHERE id = :tid"),
            {"nq": t_next, "tid": target_item["id"]},
        )
        t_mov = (
            await db.execute(
                text(
                    """
                    INSERT INTO inventory_stock_movements (
                        item_id, campus_id, target_campus_id, movement_type,
                        quantity_delta, balance_after, unit_cost, unit_price,
                        reference_doc, notes, actor_user_id
                    ) VALUES (
                        :tid, :tcid, :scid, 'TRANSFER',
                        :qty, :bal, :cost, :price,
                        :ref_doc, :notes, CAST(:actor AS uuid)
                    )
                    RETURNING id::text AS id, item_id::text AS item_id, balance_after
                    """
                ),
                {
                    "tid": target_item["id"],
                    "tcid": body.target_campus_id,
                    "scid": item["campus_id"],
                    "qty": body.quantity,
                    "bal": t_next,
                    "cost": eff_cost,
                    "price": eff_price,
                    "ref_doc": body.reference_doc or f"XFER-{str(mov['id'])[:8]}",
                    "notes": f"Incoming campus transfer from SKU {item['sku']}",
                    "actor": current_user.user_id,
                },
            )
        ).mappings().one()
        target_movement = dict(t_mov)

    gl_entry = None
    if body.post_to_gl and body.movement_type == "STOCK_IN" and eff_cost > Decimal("0.00"):
        gl_entry = await post_inventory_stock_in_journal(
            db,
            campus_id=item["campus_id"],
            transaction_id=UUID(mov["id"]),
            item_sku=item["sku"],
            total_cost=quantize_money(eff_cost * Decimal(body.quantity)),
            entry_date=date.today(),
            created_by=current_user.user_id,
        )

    await db.commit()
    res = dict(mov)
    if hasattr(res.get("created_at"), "isoformat"):
        res["created_at"] = res["created_at"].isoformat()
    res["sku"] = item["sku"]
    res["quantity_on_hand"] = next_qty
    res["target_movement"] = target_movement
    res["journal_entry"] = gl_entry
    return res


@operations_router.get("/inventory/movements/export")
async def export_inventory_movements(
    fmt: Literal["csv", "pdf"] = Query(default="csv"),
    item_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    movement_type: str | None = Query(default=None),
    locale: str = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    rows = await list_inventory_stock_movements(
        item_id=item_id,
        campus_id=campus_id,
        movement_type=movement_type,
        student_id=None,
        search=None,
        limit=500,
        current_user=current_user,
        db=db,
    )
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "Timestamp", "SKU", "Item (EN)", "Item (AR)", "Type", "Delta",
                "Balance After", "Unit Cost", "Reference Doc", "Student", "Actor", "Notes",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    r.get("created_at") or "",
                    r.get("sku") or "",
                    r.get("item_name_en") or "",
                    r.get("item_name_ar") or "",
                    r.get("movement_type") or "",
                    r.get("quantity_delta") or 0,
                    r.get("balance_after") or 0,
                    r.get("unit_cost") or 0,
                    r.get("reference_doc") or "",
                    r.get("student_name_en") or "",
                    r.get("actor_name_en") or "",
                    r.get("notes") or "",
                ]
            )
        return Response(
            content=buf.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{tenant.slug}_stock_movements.csv"',
                "X-Export-Row-Count": str(len(rows)),
            },
        )

    is_ar = locale.lower().startswith("ar")
    cols = (
        ["التاريخ", "الرمز", "الصنف", "الحركة", "التغير", "الرصيد", "المرجع", "المسؤول"]
        if is_ar
        else ["Date", "SKU", "Item", "Type", "Delta", "Balance", "Ref Doc", "Actor"]
    )
    table_rows = [
        [
            str(r.get("created_at") or "")[:16].replace("T", " "),
            r.get("sku") or "",
            (r.get("item_name_ar") if is_ar else r.get("item_name_en")) or "",
            r.get("movement_type") or "",
            f"+{r['quantity_delta']}" if int(r.get("quantity_delta") or 0) > 0 else str(r.get("quantity_delta") or 0),
            str(r.get("balance_after") or 0),
            r.get("reference_doc") or "—",
            (r.get("actor_name_ar") if is_ar else r.get("actor_name_en")) or "—",
        ]
        for r in rows
    ]
    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        doc_type="INVENTORY_LEDGER",
        title_en="Inventory Stock Movement Ledger",
        title_ar="سجل حركة المخزون والكتب المدرسية",
        locale=locale,
        table_columns=cols,
        table_rows=table_rows,
        landscape=True,
        include_signatures=True,
        created_by=current_user.user_id,
    )
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{rendered.filename}"',
            "X-Document-Count": str(len(rows)),
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


# ------------------------------------------------------------------
# 5. Grade Textbook Kits & Bulk Student Distribution + Handover Receipt PDF
# ------------------------------------------------------------------
class TextbookKitItemSpec(BaseModel):
    inventory_item_id: UUID
    quantity_per_student: int = Field(default=1, ge=1, le=50)
    is_mandatory: bool = True
    notes: str | None = None


class TextbookKitCreate(BaseModel):
    campus_id: UUID | None = None
    code: str = Field(..., min_length=2, max_length=50)
    name_en: str = Field(..., min_length=2, max_length=200)
    name_ar: str = Field(..., min_length=2, max_length=200)
    grade_id: UUID
    academic_year_id: UUID
    description_en: str | None = None
    description_ar: str | None = None
    is_returnable: bool = True
    items: list[TextbookKitItemSpec] = Field(default_factory=list)


class TextbookKitPatch(BaseModel):
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    description_en: str | None = None
    description_ar: str | None = None
    is_returnable: bool | None = None
    is_active: bool | None = None
    items: list[TextbookKitItemSpec] | None = None


class BulkIssueTextbookKitRequest(BaseModel):
    section_id: UUID | None = None
    student_ids: list[UUID] = Field(default_factory=list)
    issue_condition: Literal["NEW", "GOOD", "WORN"] = "NEW"
    notes: str | None = Field(default=None, max_length=500)
    skip_already_issued: bool = True
    allow_negative_stock: bool = False


class ReturnItemSpec(BaseModel):
    inventory_item_id: UUID
    returned_qty: int = Field(..., ge=0, le=50)
    condition: Literal["NEW", "GOOD", "WORN", "DAMAGED", "LOST"] = "GOOD"


class ReturnTextbookDistributionRequest(BaseModel):
    return_condition: Literal["NEW", "GOOD", "WORN", "DAMAGED", "LOST"] = "GOOD"
    returned_items: list[ReturnItemSpec] = Field(default_factory=list)
    notes: str | None = Field(default=None, max_length=500)


class BatchDistributionReceiptsRequest(BaseModel):
    distribution_ids: list[UUID] = Field(..., min_length=1, max_length=200)
    locale: str = "ar"


@operations_router.get("/textbook-kits")
async def list_textbook_kits(
    grade_id: UUID | None = Query(default=None),
    academic_year_id: UUID | None = Query(default=None),
    campus_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conds = ["k.is_active = TRUE"]
    params: dict[str, Any] = {}
    if grade_id:
        conds.append("k.grade_id = :gid")
        params["gid"] = grade_id
    if academic_year_id:
        conds.append("k.academic_year_id = :ayid")
        params["ayid"] = academic_year_id
    if campus_id:
        conds.append("(k.campus_id = :cid OR k.campus_id IS NULL)")
        params["cid"] = campus_id

    kits = (
        await db.execute(
            text(
                f"""
                SELECT k.id::text AS id, k.campus_id::text AS campus_id,
                       k.code, k.name_en, k.name_ar,
                       k.grade_id::text AS grade_id, pg.code AS grade_code,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       k.academic_year_id::text AS academic_year_id,
                       ay.code AS academic_year_code, ay.name_en AS academic_year_en, ay.name_ar AS academic_year_ar,
                       k.description_en, k.description_ar, k.is_returnable, k.is_active, k.created_at,
                       (SELECT COUNT(*) FROM student_kit_distributions d WHERE d.kit_id = k.id AND d.status = 'ISSUED')::int AS issued_count,
                       (SELECT COUNT(*) FROM student_kit_distributions d WHERE d.kit_id = k.id AND d.status = 'RETURNED')::int AS returned_count
                FROM textbook_kits k
                JOIN programs_or_grades pg ON pg.id = k.grade_id
                JOIN academic_years ay ON ay.id = k.academic_year_id
                WHERE {' AND '.join(conds)}
                ORDER BY k.created_at DESC
                """
            ),
            params,
        )
    ).mappings().all()

    if not kits:
        return []

    kit_ids = [UUID(k["id"]) for k in kits]
    item_rows = (
        await db.execute(
            text(
                """
                SELECT ki.id::text AS id, ki.kit_id::text AS kit_id,
                       ki.inventory_item_id::text AS inventory_item_id,
                       ki.quantity_per_student, ki.is_mandatory, ki.notes,
                       ii.sku, ii.item_type, ii.isbn_or_sku, ii.name_en, ii.name_ar,
                       ii.quantity_on_hand, ii.unit_of_measure, ii.sale_price::float AS sale_price
                FROM textbook_kit_items ki
                JOIN inventory_items ii ON ii.id = ki.inventory_item_id
                WHERE ki.kit_id = ANY(:kids)
                ORDER BY ii.sku ASC
                """
            ),
            {"kids": kit_ids},
        )
    ).mappings().all()

    by_kit: dict[str, list[dict[str, Any]]] = {}
    for ir in item_rows:
        by_kit.setdefault(ir["kit_id"], []).append(dict(ir))

    out: list[dict[str, Any]] = []
    for k in kits:
        d = dict(k)
        if hasattr(d.get("created_at"), "isoformat"):
            d["created_at"] = d["created_at"].isoformat()
        d["items"] = by_kit.get(d["id"], [])
        out.append(d)
    return out


@operations_router.post("/textbook-kits", status_code=status.HTTP_201_CREATED)
async def create_textbook_kit(
    body: TextbookKitCreate,
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    if body.campus_id is not None:
        assert_campus_access(current_user, body.campus_id)

    row = (
        await db.execute(
            text(
                """
                INSERT INTO textbook_kits (
                    campus_id, code, name_en, name_ar, grade_id, academic_year_id,
                    description_en, description_ar, is_returnable, created_by
                ) VALUES (
                    CAST(:cid AS uuid), :code, :nen, :nar, :gid, :ayid,
                    :den, :dar, :ret, CAST(:actor AS uuid)
                )
                RETURNING id::text AS id, code, name_en, name_ar, grade_id::text AS grade_id,
                          academic_year_id::text AS academic_year_id, is_returnable
                """
            ),
            {
                "cid": str(body.campus_id) if body.campus_id else None,
                "code": body.code.strip().upper(),
                "nen": body.name_en.strip(),
                "nar": body.name_ar.strip(),
                "gid": body.grade_id,
                "ayid": body.academic_year_id,
                "den": body.description_en,
                "dar": body.description_ar,
                "ret": body.is_returnable,
                "actor": current_user.user_id,
            },
        )
    ).mappings().one()

    for it in body.items:
        await db.execute(
            text(
                """
                INSERT INTO textbook_kit_items (kit_id, inventory_item_id, quantity_per_student, is_mandatory, notes)
                VALUES (CAST(:kid AS uuid), :iid, :qty, :mand, :notes)
                ON CONFLICT (kit_id, inventory_item_id)
                DO UPDATE SET quantity_per_student = EXCLUDED.quantity_per_student,
                              is_mandatory = EXCLUDED.is_mandatory,
                              notes = EXCLUDED.notes
                """
            ),
            {
                "kid": row["id"],
                "iid": it.inventory_item_id,
                "qty": it.quantity_per_student,
                "mand": it.is_mandatory,
                "notes": it.notes,
            },
        )

    await db.commit()
    return {**dict(row), "items_count": len(body.items)}


@operations_router.patch("/textbook-kits/{kit_id}")
async def update_textbook_kit(
    kit_id: UUID,
    body: TextbookKitPatch,
    _user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    exists = (
        await db.execute(text("SELECT id::text FROM textbook_kits WHERE id = :kid"), {"kid": kit_id})
    ).scalar_one_or_none()
    if not exists:
        raise HTTPException(status_code=404, detail="Textbook kit not found.")

    data = body.model_dump(exclude_none=True, exclude={"items"})
    if data:
        sets = ["updated_at = NOW()"] + [f"{k} = :{k}" for k in data]
        await db.execute(
            text(f"UPDATE textbook_kits SET {', '.join(sets)} WHERE id = :kid"),
            {**data, "kid": kit_id},
        )

    if body.items is not None:
        await db.execute(text("DELETE FROM textbook_kit_items WHERE kit_id = :kid"), {"kid": kit_id})
        for it in body.items:
            await db.execute(
                text(
                    """
                    INSERT INTO textbook_kit_items (kit_id, inventory_item_id, quantity_per_student, is_mandatory, notes)
                    VALUES (:kid, :iid, :qty, :mand, :notes)
                    """
                ),
                {
                    "kid": kit_id,
                    "iid": it.inventory_item_id,
                    "qty": it.quantity_per_student,
                    "mand": it.is_mandatory,
                    "notes": it.notes,
                },
            )

    await db.commit()
    return {"id": str(kit_id), "status": "updated"}


@operations_router.delete("/textbook-kits/{kit_id}")
async def delete_textbook_kit(
    kit_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    has_dist = (
        await db.execute(
            text("SELECT 1 FROM student_kit_distributions WHERE kit_id = :kid LIMIT 1"),
            {"kid": kit_id},
        )
    ).scalar_one_or_none()
    if has_dist:
        await db.execute(
            text("UPDATE textbook_kits SET is_active = FALSE, updated_at = NOW() WHERE id = :kid"),
            {"kid": kit_id},
        )
        await db.commit()
        return {"status": "deactivated", "kit_id": str(kit_id)}
    res = await db.execute(text("DELETE FROM textbook_kits WHERE id = :kid RETURNING id::text"), {"kid": kit_id})
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Textbook kit not found.")
    await db.commit()
    return {"status": "deleted", "kit_id": str(kit_id)}


@operations_router.get("/textbook-kits/distributions")
async def list_student_kit_distributions(
    kit_id: UUID | None = Query(default=None),
    section_id: UUID | None = Query(default=None),
    student_id: UUID | None = Query(default=None),
    dist_status: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    conds = ["1=1"]
    params: dict[str, Any] = {}
    if kit_id:
        conds.append("d.kit_id = :kid")
        params["kid"] = kit_id
    if section_id:
        conds.append("d.section_id = :secid")
        params["secid"] = section_id
    if student_id:
        conds.append("d.student_id = :sid")
        params["sid"] = student_id
    if dist_status and dist_status.upper() != "ALL":
        conds.append("d.status = :st")
        params["st"] = dist_status.strip().upper()
    if not current_user.has_all_campus_access and current_user.campus_ids and "*" not in current_user.permissions:
        conds.append("d.campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]

    rows = (
        await db.execute(
            text(
                f"""
                SELECT d.id::text AS id, d.distribution_no, d.campus_id::text AS campus_id,
                       d.kit_id::text AS kit_id, k.code AS kit_code,
                       k.name_en AS kit_name_en, k.name_ar AS kit_name_ar, k.is_returnable,
                       d.academic_year_id::text AS academic_year_id,
                       ay.code AS academic_year_code,
                       d.student_id::text AS student_id,
                       s.admission_no, s.full_name_en AS student_name_en, s.full_name_ar AS student_name_ar,
                       d.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       d.status, d.issue_condition, d.return_condition,
                       d.items_json, d.issued_at, d.returned_at,
                       d.receipt_verification_token, d.notes
                FROM student_kit_distributions d
                JOIN textbook_kits k ON k.id = d.kit_id
                JOIN programs_or_grades pg ON pg.id = k.grade_id
                JOIN academic_years ay ON ay.id = d.academic_year_id
                JOIN students s ON s.id = d.student_id
                LEFT JOIN sections sec ON sec.id = d.section_id
                WHERE {' AND '.join(conds)}
                ORDER BY d.issued_at DESC
                LIMIT 300
                """
            ),
            params,
        )
    ).mappings().all()

    out = []
    for r in rows:
        d = dict(r)
        for k in ("issued_at", "returned_at"):
            if hasattr(d.get(k), "isoformat"):
                d[k] = d[k].isoformat()
        d["receipt_pdf_url"] = f"/api/v1/operations/textbook-kits/distributions/{d['id']}/receipt-pdf"
        out.append(d)
    return out


@operations_router.post("/textbook-kits/{kit_id}/bulk-issue", status_code=status.HTTP_201_CREATED)
async def bulk_issue_textbook_kit(
    kit_id: UUID,
    body: BulkIssueTextbookKitRequest,
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Atomically bulk-issues a Grade Textbook Kit to a Section or selected students."""
    kit = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, code, name_en, name_ar, grade_id, academic_year_id, is_returnable
                FROM textbook_kits
                WHERE id = :kid AND is_active = TRUE
                """
            ),
            {"kid": kit_id},
        )
    ).mappings().first()
    if not kit:
        raise HTTPException(status_code=404, detail="Textbook kit not found or inactive.")

    kit_items = (
        await db.execute(
            text(
                """
                SELECT ki.inventory_item_id, ki.quantity_per_student, ki.is_mandatory,
                       ii.campus_id, ii.sku, ii.isbn_or_sku, ii.name_en, ii.name_ar,
                       ii.quantity_on_hand, COALESCE(ii.unit_cost, 0.00) AS unit_cost,
                       COALESCE(ii.sale_price, ii.unit_price, 0.00) AS sale_price
                FROM textbook_kit_items ki
                JOIN inventory_items ii ON ii.id = ki.inventory_item_id
                WHERE ki.kit_id = :kid
                ORDER BY ii.id ASC
                FOR UPDATE OF ii
                """
            ),
            {"kid": kit_id},
        )
    ).mappings().all()
    if not kit_items:
        raise HTTPException(status_code=422, detail="Textbook kit has no items configured.")

    effective_campus_id = kit["campus_id"] or kit_items[0]["campus_id"]
    assert_campus_access(current_user, effective_campus_id)

    # Resolve target students (from explicit list or active enrollments in section_id)
    target_students: list[dict[str, Any]] = []
    if body.student_ids:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS student_id, s.admission_no, s.full_name_en, s.full_name_ar,
                           COALESCE(
                               :sec_id,
                               (SELECT se.section_id FROM student_enrollments se
                                WHERE se.student_id = s.id AND se.academic_year_id = :ayid
                                ORDER BY se.enrolled_at DESC LIMIT 1)
                           )::text AS section_id
                    FROM students s
                    WHERE s.id = ANY(:sids)
                    ORDER BY s.admission_no ASC
                    """
                ),
                {"sids": list(body.student_ids), "sec_id": body.section_id, "ayid": kit["academic_year_id"]},
            )
        ).mappings().all()
        target_students = [dict(r) for r in rows]
    elif body.section_id:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT s.id::text AS student_id, s.admission_no, s.full_name_en, s.full_name_ar,
                           se.section_id::text AS section_id
                    FROM student_enrollments se
                    JOIN students s ON s.id = se.student_id
                    WHERE se.section_id = :sec_id
                      AND se.academic_year_id = :ayid
                      AND se.enrollment_status = 'ENROLLED'
                    ORDER BY s.admission_no ASC
                    """
                ),
                {"sec_id": body.section_id, "ayid": kit["academic_year_id"]},
            )
        ).mappings().all()
        target_students = [dict(r) for r in rows]
    else:
        raise HTTPException(status_code=422, detail="Provide either section_id or student_ids to bulk-issue kit.")

    if not target_students:
        raise HTTPException(status_code=404, detail="No matching students found for kit distribution.")

    # Filter out students who already received this kit if skip_already_issued
    skipped_student_ids: list[str] = []
    if body.skip_already_issued:
        existing_sids = set(
            (
                await db.execute(
                    text(
                        """
                        SELECT student_id::text
                        FROM student_kit_distributions
                        WHERE kit_id = :kid AND academic_year_id = :ayid AND status IN ('ISSUED', 'PARTIALLY_RETURNED')
                          AND student_id = ANY(:sids)
                        """
                    ),
                    {
                        "kid": kit_id,
                        "ayid": kit["academic_year_id"],
                        "sids": [UUID(s["student_id"]) for s in target_students],
                    },
                )
            ).scalars().all()
        )
        filtered = []
        for s in target_students:
            if s["student_id"] in existing_sids:
                skipped_student_ids.append(s["student_id"])
            else:
                filtered.append(s)
        target_students = filtered

    if not target_students:
        return {
            "kit_id": str(kit_id),
            "issued_count": 0,
            "skipped_count": len(skipped_student_ids),
            "distributions": [],
            "updated_stock": [],
        }

    # Check total stock requirement across all locked kit items before mutating anything
    student_count = len(target_students)
    running_balances: dict[str, int] = {}
    for ki in kit_items:
        iid = str(ki["inventory_item_id"])
        on_hand = int(ki["quantity_on_hand"])
        required = int(ki["quantity_per_student"]) * student_count
        if on_hand < required and not body.allow_negative_stock:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Insufficient stock for kit item '{ki['name_en']}' (SKU {ki['sku']}): "
                    f"available={on_hand}, required={required} for {student_count} students."
                ),
            )
        running_balances[iid] = on_hand

    # Atomic distribution per student
    yr = date.today().year
    created_distributions: list[dict[str, Any]] = []
    for st in target_students:
        dist_no = f"KIT-{yr}-{uuid.uuid4().hex[:8].upper()}"
        dist_row = (
            await db.execute(
                text(
                    """
                    INSERT INTO student_kit_distributions (
                        distribution_no, campus_id, kit_id, academic_year_id,
                        student_id, section_id, status, issue_condition,
                        items_json, issued_by, notes
                    ) VALUES (
                        :dno, :cid, :kid, :ayid,
                        CAST(:sid AS uuid), CAST(:sec_id AS uuid), 'ISSUED', :cond,
                        '[]'::jsonb, CAST(:actor AS uuid), :notes
                    )
                    RETURNING id::text AS id, distribution_no, issued_at
                    """
                ),
                {
                    "dno": dist_no,
                    "cid": effective_campus_id,
                    "kid": kit_id,
                    "ayid": kit["academic_year_id"],
                    "sid": st["student_id"],
                    "sec_id": st["section_id"],
                    "cond": body.issue_condition,
                    "actor": current_user.user_id,
                    "notes": body.notes,
                },
            )
        ).mappings().one()

        dist_items_snapshot: list[dict[str, Any]] = []
        for ki in kit_items:
            iid = str(ki["inventory_item_id"])
            qty = int(ki["quantity_per_student"])
            running_balances[iid] -= qty
            mov_id = (
                await db.execute(
                    text(
                        """
                        INSERT INTO inventory_stock_movements (
                            item_id, campus_id, movement_type, quantity_delta, balance_after,
                            unit_cost, unit_price, reference_doc, reference_student_id,
                            distribution_id, notes, actor_user_id
                        ) VALUES (
                            :iid, :cid, 'STUDENT_ISSUE', :delta, :bal,
                            :cost, :price, :ref_doc, CAST(:sid AS uuid),
                            CAST(:did AS uuid), :notes, CAST(:actor AS uuid)
                        )
                        RETURNING id::text
                        """
                    ),
                    {
                        "iid": ki["inventory_item_id"],
                        "cid": ki["campus_id"],
                        "delta": -qty,
                        "bal": running_balances[iid],
                        "cost": quantize_money(ki["unit_cost"]),
                        "price": quantize_money(ki["sale_price"]),
                        "ref_doc": dist_no,
                        "sid": st["student_id"],
                        "did": dist_row["id"],
                        "notes": f"Kit {kit['code']} issued to {st['admission_no']}",
                        "actor": current_user.user_id,
                    },
                )
            ).scalar_one()
            dist_items_snapshot.append(
                {
                    "inventory_item_id": iid,
                    "sku": ki["sku"],
                    "isbn_or_sku": ki["isbn_or_sku"],
                    "name_en": ki["name_en"],
                    "name_ar": ki["name_ar"],
                    "issued_qty": qty,
                    "returned_qty": 0,
                    "issue_condition": body.issue_condition,
                    "return_condition": None,
                    "issue_movement_id": str(mov_id),
                }
            )

        await db.execute(
            text("UPDATE student_kit_distributions SET items_json = CAST(:ij AS jsonb) WHERE id = CAST(:did AS uuid)"),
            {"ij": json.dumps(dist_items_snapshot, ensure_ascii=False), "did": dist_row["id"]},
        )
        created_distributions.append(
            {
                "id": dist_row["id"],
                "distribution_no": dist_no,
                "student_id": st["student_id"],
                "admission_no": st["admission_no"],
                "student_name_en": st["full_name_en"],
                "student_name_ar": st["full_name_ar"],
                "status": "ISSUED",
                "items": dist_items_snapshot,
                "receipt_pdf_url": f"/api/v1/operations/textbook-kits/distributions/{dist_row['id']}/receipt-pdf",
            }
        )

    # Persist final stock quantities on inventory_items
    updated_stock: list[dict[str, Any]] = []
    for ki in kit_items:
        iid = str(ki["inventory_item_id"])
        final_qty = running_balances[iid]
        await db.execute(
            text("UPDATE inventory_items SET quantity_on_hand = :nq, updated_at = NOW() WHERE id = :iid"),
            {"nq": final_qty, "iid": ki["inventory_item_id"]},
        )
        updated_stock.append({"inventory_item_id": iid, "sku": ki["sku"], "quantity_on_hand": final_qty})

    await db.commit()
    return {
        "kit_id": str(kit_id),
        "kit_code": kit["code"],
        "issued_count": len(created_distributions),
        "skipped_count": len(skipped_student_ids),
        "distributions": created_distributions,
        "updated_stock": updated_stock,
    }


@operations_router.post("/textbook-kits/distributions/{distribution_id}/return")
async def return_student_textbook_kit(
    distribution_id: UUID,
    body: ReturnTextbookDistributionRequest,
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Year-end textbook return workflow: increments stock for returned items & logs immutable STUDENT_RETURN ledger rows."""
    dist = (
        await db.execute(
            text(
                """
                SELECT id, distribution_no, campus_id, kit_id, student_id, status, items_json
                FROM student_kit_distributions
                WHERE id = :did
                FOR UPDATE
                """
            ),
            {"did": distribution_id},
        )
    ).mappings().first()
    if not dist:
        raise HTTPException(status_code=404, detail="Textbook distribution record not found.")
    assert_campus_access(current_user, dist["campus_id"])
    if dist["status"] == "RETURNED":
        raise HTTPException(status_code=409, detail="This textbook distribution has already been fully returned.")

    items_list: list[dict[str, Any]] = list(dist["items_json"] or [])
    if not items_list:
        raise HTTPException(status_code=400, detail="Distribution contains no itemized records.")

    override_map = {str(x.inventory_item_id): x for x in body.returned_items}

    # Lock inventory items in deterministic order
    item_uuids = sorted({UUID(str(x["inventory_item_id"])) for x in items_list})
    inv_rows = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, sku, quantity_on_hand,
                       COALESCE(unit_cost, 0.00) AS unit_cost,
                       COALESCE(sale_price, unit_price, 0.00) AS sale_price
                FROM inventory_items
                WHERE id = ANY(:iids)
                ORDER BY id ASC
                FOR UPDATE
                """
            ),
            {"iids": item_uuids},
        )
    ).mappings().all()
    inv_map = {str(r["id"]): dict(r) for r in inv_rows}

    total_issued = 0
    total_returned = 0
    updated_items: list[dict[str, Any]] = []
    stock_restored: list[dict[str, Any]] = []

    for entry in items_list:
        iid = str(entry["inventory_item_id"])
        issued_qty = int(entry.get("issued_qty") or 0)
        already_ret = int(entry.get("returned_qty") or 0)
        remaining = max(0, issued_qty - already_ret)
        total_issued += issued_qty

        spec = override_map.get(iid)
        if body.returned_items:
            ret_now = min(remaining, int(spec.returned_qty)) if spec else 0
            cond = spec.condition if spec else body.return_condition
        else:
            ret_now = remaining
            cond = body.return_condition

        new_ret_total = already_ret + ret_now
        total_returned += new_ret_total

        if ret_now > 0 and cond != "LOST" and iid in inv_map:
            inv = inv_map[iid]
            next_qty = int(inv["quantity_on_hand"]) + ret_now
            inv["quantity_on_hand"] = next_qty
            await db.execute(
                text("UPDATE inventory_items SET quantity_on_hand = :nq, updated_at = NOW() WHERE id = CAST(:iid AS uuid)"),
                {"nq": next_qty, "iid": iid},
            )
            await db.execute(
                text(
                    """
                    INSERT INTO inventory_stock_movements (
                        item_id, campus_id, movement_type, quantity_delta, balance_after,
                        unit_cost, unit_price, reference_doc, reference_student_id,
                        distribution_id, notes, actor_user_id
                    ) VALUES (
                        CAST(:iid AS uuid), :cid, 'STUDENT_RETURN', :qty, :bal,
                        :cost, :price, :ref_doc, :sid,
                        :did, :notes, CAST(:actor AS uuid)
                    )
                    """
                ),
                {
                    "iid": iid,
                    "cid": inv["campus_id"],
                    "qty": ret_now,
                    "bal": next_qty,
                    "cost": quantize_money(inv["unit_cost"]),
                    "price": quantize_money(inv["sale_price"]),
                    "ref_doc": f"RET-{dist['distribution_no']}",
                    "sid": dist["student_id"],
                    "did": dist["id"],
                    "notes": f"Year-end return ({cond})" + (f": {body.notes}" if body.notes else ""),
                    "actor": current_user.user_id,
                },
            )
            stock_restored.append({"inventory_item_id": iid, "sku": inv["sku"], "restored_qty": ret_now, "quantity_on_hand": next_qty})

        updated_items.append(
            {
                **entry,
                "returned_qty": new_ret_total,
                "return_condition": cond if ret_now > 0 else entry.get("return_condition"),
            }
        )

    next_status = "RETURNED" if total_returned >= total_issued else ("PARTIALLY_RETURNED" if total_returned > 0 else dist["status"])
    await db.execute(
        text(
            """
            UPDATE student_kit_distributions
            SET status = :st,
                return_condition = :cond,
                items_json = CAST(:ij AS jsonb),
                returned_by = CAST(:actor AS uuid),
                returned_at = CASE WHEN :mark_returned THEN NOW() ELSE returned_at END,
                notes = COALESCE(:notes, notes),
                updated_at = NOW()
            WHERE id = :did
            """
        ),
        {
            "st": next_status,
            "mark_returned": next_status == "RETURNED",
            "cond": body.return_condition,
            "ij": json.dumps(updated_items, ensure_ascii=False),
            "actor": current_user.user_id,
            "notes": body.notes,
            "did": dist["id"],
        },
    )
    await db.commit()
    return {
        "distribution_id": str(dist["id"]),
        "distribution_no": dist["distribution_no"],
        "status": next_status,
        "return_condition": body.return_condition,
        "items": updated_items,
        "stock_restored": stock_restored,
    }


def _build_handover_receipt_spec(row: dict[str, Any], locale: str) -> dict[str, Any]:
    is_ar = locale.lower().startswith("ar")
    items = list(row.get("items_json") or [])
    cols = (
        ["#", "رمز الصنف / ISBN", "الكتاب / الصنف", "الكمية المستلمة", "الكمية المرجعة", "الحالة"]
        if is_ar
        else ["#", "SKU / ISBN", "Textbook / Item", "Issued Qty", "Returned Qty", "Condition"]
    )
    t_rows = [
        [
            str(idx),
            str(it.get("isbn_or_sku") or it.get("sku") or "—"),
            str((it.get("name_ar") if is_ar else it.get("name_en")) or it.get("name_en") or ""),
            str(it.get("issued_qty") or 0),
            str(it.get("returned_qty") or 0),
            str(it.get("return_condition") or it.get("issue_condition") or row.get("issue_condition") or "NEW"),
        ]
        for idx, it in enumerate(items, start=1)
    ]
    student_name = str(row["student_name_ar"] if is_ar else row["student_name_en"])
    kit_name = str(row["kit_name_ar"] if is_ar else row["kit_name_en"])
    grade_name = str(row["grade_name_ar"] if is_ar else row["grade_name_en"])
    sec_name = str((row["section_name_ar"] if is_ar else row["section_name_en"]) or "—")

    kvs = (
        [
            ("رقم السند", str(row["distribution_no"])),
            ("اسم الطالب", student_name),
            ("الرقم الأكاديمي", str(row["admission_no"])),
            ("الصف / الشعبة", f"{grade_name} — {sec_name}"),
            ("الحزمة المدرسية", f"{kit_name} ({row['kit_code']})"),
            ("العام الدراسي", str(row["academic_year_code"])),
            ("الحالة", str(row["status"])),
            ("تاريخ التسليم", str(row["issued_at"])[:10]),
        ]
        if is_ar
        else [
            ("Handover No", str(row["distribution_no"])),
            ("Student Name", student_name),
            ("Admission No", str(row["admission_no"])),
            ("Grade / Section", f"{grade_name} — {sec_name}"),
            ("Textbook Kit", f"{kit_name} ({row['kit_code']})"),
            ("Academic Year", str(row["academic_year_code"])),
            ("Status", str(row["status"])),
            ("Issued Date", str(row["issued_at"])[:10]),
        ]
    )
    pledge_html = (
        '<div style="border:0.75pt solid #cbd5e1;border-radius:5pt;padding:7pt 9pt;background:#f8fafc;font-size:8.2pt;">'
        + (
            "<strong>إقرار استلام العهدة المدرسية:</strong> أقرّ باستلام الكتب والأصناف المذكورة أعلاه كاملةً وبحالة سليمة، "
            "وأتعهد بالمحافظة عليها وإعادتها في نهاية العام الدراسي وفق سياسة المدرسة."
            if is_ar
            else "<strong>Textbook Custody Handover Acknowledgement:</strong> I confirm receipt of all textbooks and items listed above in good condition, "
            "and agree to maintain and return returnable items at the end of the academic year per school policy."
        )
        + '<div style="display:flex;justify-content:space-between;margin-top:16pt;font-weight:700;">'
        + (
            "<span>توقيع الطالب / ولي الأمر: _______________________</span><span>توقيع أمين المخزن: _______________________</span>"
            if is_ar
            else "<span>Student / Guardian Signature: _______________________</span><span>Storekeeper Signature: _______________________</span>"
        )
        + "</div></div>"
    )
    return {
        "doc_type": "TEXTBOOK_HANDOVER_RECEIPT",
        "title_en": "Official Textbook & Kit Handover Receipt",
        "title_ar": "سند تسليم الكتب والزي المدرسي للطالب",
        "subtitle_en": f"{kit_name} · {row['distribution_no']}",
        "subtitle_ar": f"{kit_name} · {row['distribution_no']}",
        "issued_to": student_name,
        "document_no": str(row["distribution_no"]),
        "entity_id": str(row["id"]),
        "campus_id": str(row["campus_id"]),
        "academic_year_id": str(row["academic_year_id"]),
        "section_id": str(row["section_id"]) if row.get("section_id") else None,
        "key_values": kvs,
        "table_columns": cols,
        "table_rows": t_rows,
        "body_html": pledge_html,
        "include_signatures": True,
        "show_accountant_signature": False,
    }


@operations_router.get("/textbook-kits/distributions/{distribution_id}/receipt-pdf")
async def download_textbook_handover_receipt_pdf(
    distribution_id: UUID,
    locale: str = Query(default="ar"),
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    row = (
        await db.execute(
            text(
                """
                SELECT d.id::text AS id, d.distribution_no, d.campus_id::text AS campus_id,
                       d.kit_id::text AS kit_id, k.code AS kit_code,
                       k.name_en AS kit_name_en, k.name_ar AS kit_name_ar,
                       d.academic_year_id::text AS academic_year_id, ay.code AS academic_year_code,
                       d.student_id::text AS student_id,
                       s.admission_no, s.full_name_en AS student_name_en, s.full_name_ar AS student_name_ar,
                       d.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       d.status, d.issue_condition, d.return_condition, d.items_json, d.issued_at
                FROM student_kit_distributions d
                JOIN textbook_kits k ON k.id = d.kit_id
                JOIN programs_or_grades pg ON pg.id = k.grade_id
                JOIN academic_years ay ON ay.id = d.academic_year_id
                JOIN students s ON s.id = d.student_id
                LEFT JOIN sections sec ON sec.id = d.section_id
                WHERE d.id = :did
                """
            ),
            {"did": distribution_id},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Distribution record not found.")

    # Enforce either staff inventory permission OR portal student/parent ownership
    roles = {r.strip().upper() for r in (current_user.roles or [])}
    is_portal_only = roles <= {"STUDENT", "PARENT"} and "*" not in (current_user.permissions or [])
    if is_portal_only:
        await _assert_portal_student_access(db, current_user, UUID(row["student_id"]))
    else:
        assert_campus_access(current_user, UUID(row["campus_id"]))

    spec = _build_handover_receipt_spec(dict(row), locale)
    rendered = await render_branded_pdf(
        db=db,
        tenant=tenant,
        locale=locale,
        created_by=current_user.user_id,
        **spec,
    )
    await db.execute(
        text(
            """
            UPDATE student_kit_distributions
            SET receipt_verification_token = :tok, receipt_pdf_sha256 = :sha, updated_at = NOW()
            WHERE id = :did
            """
        ),
        {"tok": rendered.verification_token, "sha": rendered.sha256_hash, "did": distribution_id},
    )
    await db.commit()
    return Response(
        content=rendered.pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{rendered.filename}"',
            "X-Document-Verification-Token": rendered.verification_token or "",
        },
    )


@operations_router.post("/textbook-kits/distributions/batch-receipts-pdf")
async def download_batch_textbook_handover_receipts_pdf(
    body: BatchDistributionReceiptsRequest,
    tenant: TenantContext = Depends(resolve_tenant),
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> Response:
    rows = (
        await db.execute(
            text(
                """
                SELECT d.id::text AS id, d.distribution_no, d.campus_id::text AS campus_id,
                       d.kit_id::text AS kit_id, k.code AS kit_code,
                       k.name_en AS kit_name_en, k.name_ar AS kit_name_ar,
                       d.academic_year_id::text AS academic_year_id, ay.code AS academic_year_code,
                       d.student_id::text AS student_id,
                       s.admission_no, s.full_name_en AS student_name_en, s.full_name_ar AS student_name_ar,
                       d.section_id::text AS section_id,
                       sec.name_en AS section_name_en, sec.name_ar AS section_name_ar,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       d.status, d.issue_condition, d.return_condition, d.items_json, d.issued_at
                FROM student_kit_distributions d
                JOIN textbook_kits k ON k.id = d.kit_id
                JOIN programs_or_grades pg ON pg.id = k.grade_id
                JOIN academic_years ay ON ay.id = d.academic_year_id
                JOIN students s ON s.id = d.student_id
                LEFT JOIN sections sec ON sec.id = d.section_id
                WHERE d.id = ANY(:dids)
                ORDER BY s.admission_no ASC
                """
            ),
            {"dids": list(body.distribution_ids)},
        )
    ).mappings().all()
    if not rows:
        raise HTTPException(status_code=404, detail="No distribution records found.")

    specs = [_build_handover_receipt_spec(dict(r), body.locale) for r in rows]
    batch = await render_batch_branded_pdfs(
        db=db,
        tenant=tenant,
        items=specs,
        output_format="PDF",
        locale=body.locale,
        batch_name="textbook_handover_receipts",
        created_by=current_user.user_id,
    )
    return Response(
        content=batch.content_bytes,
        media_type=batch.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{batch.filename}"',
            "X-Document-Count": str(batch.document_count),
        },
    )


# ------------------------------------------------------------------
# 6. Portal: Student / Parent Issued Textbooks List
# ------------------------------------------------------------------
@operations_router.get("/portal/my-textbooks")
async def portal_get_my_issued_textbooks(
    student_id: UUID | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    """Returns physical textbooks & kits issued to the authenticated student (or parent's linked child)."""
    resolved_student_id, _ = await _assert_portal_student_access(db, current_user, student_id)
    if not resolved_student_id:
        return {"student_id": None, "distributions": []}

    rows = (
        await db.execute(
            text(
                """
                SELECT d.id::text AS id, d.distribution_no,
                       k.code AS kit_code, k.name_en AS kit_name_en, k.name_ar AS kit_name_ar,
                       k.is_returnable, ay.code AS academic_year_code,
                       pg.name_en AS grade_name_en, pg.name_ar AS grade_name_ar,
                       d.status, d.issue_condition, d.return_condition,
                       d.items_json, d.issued_at, d.returned_at, d.notes
                FROM student_kit_distributions d
                JOIN textbook_kits k ON k.id = d.kit_id
                JOIN programs_or_grades pg ON pg.id = k.grade_id
                JOIN academic_years ay ON ay.id = d.academic_year_id
                WHERE d.student_id = CAST(:sid AS uuid)
                ORDER BY d.issued_at DESC
                LIMIT 50
                """
            ),
            {"sid": resolved_student_id},
        )
    ).mappings().all()

    out = []
    for r in rows:
        d = dict(r)
        for k in ("issued_at", "returned_at"):
            if hasattr(d.get(k), "isoformat"):
                d[k] = d[k].isoformat()
        d["receipt_pdf_url"] = f"/api/v1/operations/textbook-kits/distributions/{d['id']}/receipt-pdf"
        out.append(d)

    return {"student_id": resolved_student_id, "distributions": out}
