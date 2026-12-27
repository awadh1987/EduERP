"""Operations Router: Bus Routes/Boarding, Library ISBN Catalog & Loans, and School Store Inventory."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sector_rules import validate_textbook_inventory_sector_rule
from app.core.security import (
    AuthenticatedUser,
    assert_campus_access,
    require_permission,
)
from app.core.tenancy import TenantContext, get_tenant_db, resolve_tenant
from app.modules.finance.gl_service import (
    post_inventory_sale_journal,
    post_inventory_stock_in_journal,
    quantize_money,
)

operations_router = APIRouter(prefix="/api/v1/operations", tags=["Transport, Library & Inventory"])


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
    item_category: Literal["UNIFORM", "TEXTBOOK", "LIBRARY_BOOK", "LAB_ASSET", "STATIONERY"]
    isbn: str | None = Field(default=None, max_length=20)
    name_en: str = Field(..., min_length=2, max_length=255)
    name_ar: str = Field(..., min_length=2, max_length=255)
    quantity_on_hand: int = Field(default=0, ge=0)
    reorder_level: int = Field(default=5, ge=0)
    unit_price: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    unit_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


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

    row = (
        await db.execute(
            text(
                """
                INSERT INTO inventory_items (
                    campus_id, sku, item_category, isbn, name_en, name_ar,
                    quantity_on_hand, reorder_level, unit_price, unit_cost
                )
                VALUES (
                    :campus_id, :sku, :item_category, :isbn, :name_en, :name_ar,
                    :qty, :reorder, :price, :cost
                )
                RETURNING id, campus_id, sku, item_category, isbn, name_en, name_ar,
                          quantity_on_hand, reorder_level, unit_price, unit_cost
                """
            ),
            {
                "campus_id": payload.campus_id,
                "sku": payload.sku.strip().upper(),
                "item_category": payload.item_category,
                "isbn": payload.isbn.strip() if payload.isbn else None,
                "name_en": payload.name_en.strip(),
                "name_ar": payload.name_ar.strip(),
                "qty": payload.quantity_on_hand,
                "reorder": payload.reorder_level,
                "price": quantize_money(payload.unit_price),
                "cost": quantize_money(payload.unit_cost),
            },
        )
    ).mappings().one()
    await db.commit()
    return {
        "id": str(row["id"]),
        "campus_id": str(row["campus_id"]),
        "sku": row["sku"],
        "item_category": row["item_category"],
        "isbn": row["isbn"],
        "name_en": row["name_en"],
        "name_ar": row["name_ar"],
        "quantity_on_hand": row["quantity_on_hand"],
        "reorder_level": row["reorder_level"],
        "unit_price": float(row["unit_price"]),
        "unit_cost": float(row["unit_cost"]),
    }


@operations_router.get("/inventory/items")
async def list_inventory_items(
    campus_id: UUID | None = Query(default=None),
    item_category: str | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    isbn: str | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(require_permission("operations.inventory.read")),
    db: AsyncSession = Depends(get_tenant_db),
) -> list[dict[str, Any]]:
    if campus_id is not None:
        assert_campus_access(current_user, campus_id)

    conditions = ["1=1"]
    params: dict[str, Any] = {}
    if campus_id is not None:
        conditions.append("campus_id = :campus_id")
        params["campus_id"] = campus_id
    elif current_user.campus_ids and "*" not in current_user.permissions:
        conditions.append("campus_id = ANY(:allowed_campuses)")
        params["allowed_campuses"] = [UUID(c) for c in current_user.campus_ids]
    if item_category:
        conditions.append("item_category = :item_category")
        params["item_category"] = item_category
    if low_stock_only:
        conditions.append("quantity_on_hand <= reorder_level")
    if isbn:
        conditions.append("isbn = :isbn")
        params["isbn"] = isbn.strip()

    rows = (
        await db.execute(
            text(
                f"""
                SELECT id, campus_id, sku, item_category, isbn, name_en, name_ar,
                       quantity_on_hand, reorder_level, unit_price, COALESCE(unit_cost, 0.00) AS unit_cost
                FROM inventory_items
                WHERE {' AND '.join(conditions)}
                ORDER BY sku ASC
                """
            ),
            params,
        )
    ).mappings().all()

    return [
        {
            "id": str(r["id"]),
            "campus_id": str(r["campus_id"]),
            "sku": r["sku"],
            "item_category": r["item_category"],
            "isbn": r["isbn"],
            "name_en": r["name_en"],
            "name_ar": r["name_ar"],
            "quantity_on_hand": r["quantity_on_hand"],
            "reorder_level": r["reorder_level"],
            "is_low_stock": r["quantity_on_hand"] <= r["reorder_level"],
            "unit_price": float(r["unit_price"]),
            "unit_cost": float(r["unit_cost"]),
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
    quantity_on_hand: int | None = Field(default=None, ge=0)
    unit_price: float | None = Field(default=None, ge=0)


@operations_router.patch("/inventory/items/{item_id}")
async def update_inventory_item(
    item_id: UUID,
    payload: InventoryItemPatchPayload,
    _user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields supplied.")
    sets = [f"{k} = :{k}" for k in data]
    row = (
        await db.execute(
            text(f"UPDATE inventory_items SET {', '.join(sets)} WHERE id = CAST(:iid AS uuid) RETURNING id::text AS id, sku, name_en, name_ar, quantity_on_hand, unit_price::float AS unit_price"),
            {**data, "iid": str(item_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Inventory item not found.")
    await db.commit()
    return dict(row)


@operations_router.delete("/inventory/items/{item_id}")
async def delete_inventory_item(
    item_id: UUID,
    _user: AuthenticatedUser = Depends(require_permission("operations.inventory.write")),
    db: AsyncSession = Depends(get_tenant_db),
) -> dict[str, str]:
    res = await db.execute(
        text("DELETE FROM inventory_items WHERE id = CAST(:iid AS uuid) RETURNING id::text"),
        {"iid": str(item_id)},
    )
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Inventory item not found.")
    await db.commit()
    return {"status": "deleted", "item_id": str(item_id)}
