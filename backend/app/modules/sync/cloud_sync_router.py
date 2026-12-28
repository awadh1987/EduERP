"""Cloud Edge-Sync Router (`POST /api/v1/sync/push` & Edge Node Governance).

Ingests batched outbox events from local Campus Edge servers (`edge_agent.py`):
- Authenticates edge nodes via `X-Edge-Node-Id` + `Authorization: Bearer <edge_sync_token>`
  verified with constant-time SHA-256 comparison against `erp_control_plane.edge_sync_nodes`.
- Enforces strict idempotency using `processed_sync_events(event_id)`.
- Applies deterministic conflict resolution strictly via allowlisted per-table SQL handlers
  (zero dynamic table/column interpolation):
  * `payment_receipts`: append-only (`ON CONFLICT DO NOTHING`) + balanced GL receipt posting
  * `student_attendance`: last-write-wins (LWW) by event timestamp
  * `exam_results`: timestamp-guarded server-authoritative upsert
  * `transport_boarding_logs` & `behavior_logs`: append-only idempotent insert
  * `library_loans`: monotonic status progression (`ISSUED -> RETURNED/LOST`)
  * `inventory_transactions`: append-only insert + atomic stock adjustment
- Updates `edge_sync_nodes` heartbeat/watermarks and returns Cloud delta `server_events`
  excluding events originated by the calling `edge_node_id`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.edge_license import (
    enforce_campus_edge_entitlement,
    enforce_sync_push_active_subscription,
    mint_edge_license_lease_jwt,
    record_edge_kit_issuance,
    verify_edge_license_lease_jwt,
)
from app.core.security import AuthenticatedUser, require_permission, set_pg_audit_actor
from app.core.state_machines import validate_invoice_transition
from app.core.tenancy import (
    ControlSessionLocal,
    TenantContext,
    get_tenant_db,
    resolve_tenant,
)
from app.modules.finance.gl_service import (
    compute_base_currency_amount,
    post_inventory_sale_journal,
    post_receipt_journal,
    quantize_fx,
    quantize_money,
    resolve_locked_fx_rate,
)

cloud_sync_router = APIRouter(prefix="/api/v1/sync", tags=["Offline Edge Sync"])
edge_node_lease_router = APIRouter(prefix="/api/v1/edge-node", tags=["Campus Edge License Lease"])

ALLOWED_SYNC_TABLES = frozenset(
    {
        "payment_receipts",
        "student_attendance",
        "exam_results",
        "remote_exam_submissions",
        "transport_boarding_logs",
        "behavior_logs",
        "library_loans",
        "inventory_transactions",
    }
)

MAX_ABS_STOCK_DELTA = 10000


def validate_edge_receipt_prefix(receipt_no: str, expected_prefix: str | None = None) -> bool:
    """Validates collision-free Edge cashier receipt prefix (EDGE*-RCP-...)."""
    normalized = receipt_no.strip().upper()
    if not normalized.startswith("EDGE") or "-RCP-" not in normalized:
        return False
    if expected_prefix:
        prefix_clean = expected_prefix.strip().upper().rstrip("-")
        return normalized.startswith(f"{prefix_clean}-RCP-") or normalized.startswith(f"{prefix_clean}-")
    return True


def clamp_stock_delta(raw_delta: int, max_abs: int = MAX_ABS_STOCK_DELTA) -> int:
    """Clamps inventory stock_delta within safe operational bounds before atomic GREATEST(0, ...) apply."""
    if raw_delta > max_abs:
        return max_abs
    if raw_delta < -max_abs:
        return -max_abs
    return raw_delta


# ------------------------------------------------------------------
# Schemas
# ------------------------------------------------------------------
class EdgeOutboxEvent(BaseModel):
    event_id: UUID
    seq_no: int | None = Field(default=None, ge=0)
    entity_table: str = Field(..., min_length=2, max_length=100)
    entity_id: UUID
    operation: Literal["INSERT", "UPDATE", "DELETE"]
    timestamp: datetime
    payload: dict[str, Any]


class SyncPushRequest(BaseModel):
    edge_node_id: str = Field(..., min_length=2, max_length=64)
    last_pulled_seq: int = Field(default=0, ge=0)
    software_version: str | None = Field(default=None, max_length=30)
    events: list[EdgeOutboxEvent] = Field(default_factory=list, max_length=500)


class EdgeNodeRegisterRequest(BaseModel):
    node_identifier: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    campus_code: str = Field(..., min_length=1, max_length=32)
    sequence_prefix: str = Field(..., min_length=2, max_length=16, pattern=r"^[A-Z0-9_-]+$")
    software_version: str | None = Field(default="1.0.0", max_length=30)


class EdgeNodeStatusUpdate(BaseModel):
    status: Literal["ACTIVE", "PAUSED", "REVOKED"]


class EdgeLeaseRenewRequest(BaseModel):
    lease_token: str | None = None
    edge_node_id: str | None = Field(default=None, max_length=64)
    software_version: str | None = Field(default=None, max_length=32)


# ------------------------------------------------------------------
# Edge Node Authentication against Control Plane
# ------------------------------------------------------------------
def _hash_sync_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


async def _authenticate_edge_node(
    request: Request,
    tenant: TenantContext = Depends(resolve_tenant),
    authorization: str | None = Header(default=None),
    x_edge_node_id: str | None = Header(default=None, alias="X-Edge-Node-Id"),
) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Edge Node Bearer sync token.",
        )
    raw_token = authorization.split(" ", 1)[1].strip()
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Empty Edge Node sync token.",
        )
    if not x_edge_node_id or not x_edge_node_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing X-Edge-Node-Id header.",
        )

    node_id = x_edge_node_id.strip()
    async with ControlSessionLocal() as control_db:
        row = (
            await control_db.execute(
                text(
                    """
                    SELECT id::text AS id, tenant_id::text AS tenant_id,
                           node_identifier, campus_code, sequence_prefix,
                           sync_token_hash, last_pulled_seq, last_pushed_seq, status
                    FROM edge_sync_nodes
                    WHERE tenant_id = CAST(:tid AS uuid)
                      AND node_identifier = :nid
                    LIMIT 1
                    """
                ),
                {"tid": tenant.tenant_id, "nid": node_id},
            )
        ).mappings().first()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unregistered Campus Edge node for this tenant.",
        )
    if row["status"] != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Edge node '{node_id}' is {row['status']}.",
        )

    expected_hash = str(row["sync_token_hash"] or "")
    candidate_hash = _hash_sync_token(raw_token)
    if not expected_hash or not hmac.compare_digest(candidate_hash, expected_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Edge Node sync token.",
        )

    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
    node_dict = dict(row)
    node_dict["client_ip"] = client_ip
    return node_dict


# ------------------------------------------------------------------
# Deterministic Allowlisted Entity Handlers
# ------------------------------------------------------------------
def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_date(val: Any) -> date:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    return date.fromisoformat(str(val)[:10])


async def _apply_payment_receipt(
    db: AsyncSession,
    event: EdgeOutboxEvent,
    *,
    base_currency: str = "YER",
) -> dict[str, Any] | None:
    """Append-only receipt ingestion with idempotency_key deduplication, FX snapshot & GL auto-posting."""
    p = event.payload
    receipt_id = event.entity_id
    invoice_id = UUID(str(p["invoice_id"]))
    receipt_no = str(p["receipt_no"]).strip()
    idempotency_key = str(p.get("idempotency_key") or event.event_id).strip()
    amount = quantize_money(Decimal(str(p["amount"])))
    payment_method = str(p.get("payment_method") or "CASH").upper()
    verification_status = str(p.get("verification_status") or "VERIFIED").upper()
    external_reference = p.get("external_reference") or p.get("reference_no")
    origin_node_id = str(p.get("origin_node_id") or "EDGE")[:64]
    received_by = UUID(str(p["received_by"])) if p.get("received_by") else None

    if amount <= Decimal("0.00"):
        raise ValueError("Payment receipt amount must be positive.")

    if received_by is not None:
        await set_pg_audit_actor(db, str(received_by))

    inv = (
        await db.execute(
            text(
                """
                SELECT id, student_id, campus_id, status, net_amount, paid_amount, funding_source,
                       COALESCE(currency_code, 'YER') AS currency_code
                FROM student_invoices
                WHERE id = :iid
                FOR UPDATE
                """
            ),
            {"iid": invoice_id},
        )
    ).mappings().first()
    if not inv:
        raise ValueError(f"Referenced student_invoice {invoice_id} does not exist on Cloud.")

    student_id = UUID(str(p["student_id"])) if p.get("student_id") else inv["student_id"]
    norm_base = (base_currency or "YER").strip().upper()
    inv_currency = str(inv["currency_code"]).upper()
    tx_currency = str(p.get("currency_code") or inv_currency).upper()
    fx_rate = (
        quantize_fx(Decimal(str(p["fx_rate_used"])))
        if p.get("fx_rate_used") is not None
        else await resolve_locked_fx_rate(
            db, base_currency=norm_base, quote_currency=tx_currency, as_of_date=_as_utc(event.timestamp).date()
        )
    )
    base_amount = (
        quantize_money(Decimal(str(p["base_currency_amount"])))
        if p.get("base_currency_amount") is not None
        else compute_base_currency_amount(
            amount, currency_code=tx_currency, fx_rate_used=fx_rate, base_currency=norm_base
        )
    )

    applied_amount = amount if tx_currency == inv_currency else base_amount
    net_amt = quantize_money(Decimal(str(inv["net_amount"])))
    current_paid = quantize_money(Decimal(str(inv["paid_amount"])))
    if verification_status == "VERIFIED" and current_paid + applied_amount > net_amt:
        raise ValueError(
            f"Overpayment rejected for invoice {invoice_id}: paid ({current_paid}) + applied ({applied_amount}) > net ({net_amt})."
        )

    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO payment_receipts (
                    id, receipt_no, invoice_id, student_id, amount, payment_method,
                    external_reference, verification_status,
                    currency_code, fx_rate_used, base_currency_amount,
                    idempotency_key, origin_node_id, received_by, paid_at
                )
                VALUES (
                    :id, :receipt_no, :invoice_id, :student_id, :amount, :payment_method,
                    :external_reference, :verification_status,
                    :currency_code, :fx_rate_used, :base_currency_amount,
                    :idempotency_key, :origin_node_id, :received_by, :paid_at
                )
                ON CONFLICT DO NOTHING
                RETURNING id, receipt_no
                """
            ),
            {
                "id": receipt_id,
                "receipt_no": receipt_no,
                "invoice_id": invoice_id,
                "student_id": student_id,
                "amount": amount,
                "payment_method": payment_method,
                "external_reference": external_reference,
                "verification_status": verification_status,
                "currency_code": tx_currency,
                "fx_rate_used": fx_rate,
                "base_currency_amount": base_amount,
                "idempotency_key": idempotency_key,
                "origin_node_id": origin_node_id,
                "received_by": received_by,
                "paid_at": _as_utc(event.timestamp),
            },
        )
    ).mappings().first()

    if not inserted:
        return {
            "event_id": str(event.event_id),
            "entity_table": "payment_receipts",
            "strategy": "APPEND_ONLY_KEEP_EXISTING",
            "detail": f"Receipt '{receipt_no}' / idempotency_key already recorded; preserved existing ledger row.",
        }

    if verification_status == "VERIFIED":
        new_paid = quantize_money(current_paid + applied_amount)
        target_status = "PAID" if new_paid >= net_amt else "PARTIALLY_PAID"
        new_status = validate_invoice_transition(str(inv.get("status") or "ISSUED"), target_status)
        await db.execute(
            text(
                """
                UPDATE student_invoices
                SET paid_amount = :paid, status = :st, updated_at = NOW()
                WHERE id = :iid
                """
            ),
            {"paid": new_paid, "st": new_status, "iid": invoice_id},
        )
        await post_receipt_journal(
            db,
            campus_id=inv["campus_id"],
            receipt_id=receipt_id,
            receipt_no=receipt_no,
            entry_date=_as_utc(event.timestamp).date(),
            amount=amount,
            payment_method=payment_method,
            funding_source=str(inv["funding_source"]),
            created_by=received_by,
            currency_code=tx_currency,
            fx_rate_used=fx_rate,
            base_currency=norm_base,
            idempotency_key=f"edge-rcp:{idempotency_key}",
        )
    return None


async def _apply_student_attendance(
    db: AsyncSession,
    event: EdgeOutboxEvent,
) -> dict[str, Any] | None:
    """Last-Write-Wins (LWW) deterministic upsert for daily or period-wise attendance."""
    p = event.payload
    campus_id = UUID(str(p["campus_id"]))
    student_id = UUID(str(p["student_id"]))
    section_id = UUID(str(p["section_id"]))
    attendance_date = _parse_date(p["attendance_date"])
    timetable_slot_id = UUID(str(p["timetable_slot_id"])) if p.get("timetable_slot_id") else None
    att_status = str(p["status"]).upper()
    capture_method = str(p.get("capture_method") or "MANUAL").upper()
    marked_by = UUID(str(p["marked_by"])) if p.get("marked_by") else None
    notes = p.get("notes")
    incoming_ts = _as_utc(event.timestamp)

    if timetable_slot_id is None:
        existing = (
            await db.execute(
                text(
                    """
                    SELECT id, status, marked_at
                    FROM student_attendance
                    WHERE student_id = :sid
                      AND attendance_date = :adate
                      AND timetable_slot_id IS NULL
                    LIMIT 1
                    """
                ),
                {"sid": student_id, "adate": attendance_date},
            )
        ).mappings().first()
    else:
        existing = (
            await db.execute(
                text(
                    """
                    SELECT id, status, marked_at
                    FROM student_attendance
                    WHERE student_id = :sid
                      AND attendance_date = :adate
                      AND timetable_slot_id = :slot_id
                    LIMIT 1
                    """
                ),
                {"sid": student_id, "adate": attendance_date, "slot_id": timetable_slot_id},
            )
        ).mappings().first()

    if existing:
        existing_ts = _as_utc(existing["marked_at"])
        if existing_ts > incoming_ts:
            return {
                "event_id": str(event.event_id),
                "entity_table": "student_attendance",
                "strategy": "LWW_CLOUD_NEWER",
                "detail": (
                    f"Cloud attendance ({existing['status']} @ {existing_ts.isoformat()}) is newer "
                    f"than Edge event ({att_status} @ {incoming_ts.isoformat()})."
                ),
            }
        await db.execute(
            text(
                """
                UPDATE student_attendance
                SET status = :st,
                    capture_method = :cm,
                    marked_by = COALESCE(:mb, marked_by),
                    marked_at = GREATEST(marked_at, :ts),
                    notes = COALESCE(:notes, notes)
                WHERE id = :id
                """
            ),
            {
                "id": existing["id"],
                "st": att_status,
                "cm": capture_method,
                "mb": marked_by,
                "ts": incoming_ts,
                "notes": notes,
            },
        )
        return {
            "event_id": str(event.event_id),
            "entity_table": "student_attendance",
            "strategy": "LWW_EDGE_APPLIED",
            "detail": f"Updated existing attendance row to {att_status} (newer Edge timestamp).",
        }

    await db.execute(
        text(
            """
            INSERT INTO student_attendance (
                id, campus_id, student_id, section_id, attendance_date,
                timetable_slot_id, status, capture_method, marked_by, marked_at, notes
            )
            VALUES (
                :id, :campus_id, :student_id, :section_id, :attendance_date,
                :slot_id, :st, :cm, :mb, :ts, :notes
            )
            ON CONFLICT (id) DO NOTHING
            """
        ),
        {
            "id": event.entity_id,
            "campus_id": campus_id,
            "student_id": student_id,
            "section_id": section_id,
            "attendance_date": attendance_date,
            "slot_id": timetable_slot_id,
            "st": att_status,
            "cm": capture_method,
            "mb": marked_by,
            "ts": incoming_ts,
            "notes": notes,
        },
    )
    return None


async def _apply_exam_result(
    db: AsyncSession,
    event: EdgeOutboxEvent,
) -> dict[str, Any] | None:
    """Server-authoritative timestamp-guarded exam mark synchronization."""
    p = event.payload
    exam_id = UUID(str(p["exam_id"]))
    student_id = UUID(str(p["student_id"]))
    marks = Decimal(str(p["marks_obtained"]))
    grade_letter = p.get("grade_letter")
    gpa_points = Decimal(str(p["gpa_points"])) if p.get("gpa_points") is not None else None
    remarks = p.get("remarks")
    graded_by = UUID(str(p["graded_by"])) if p.get("graded_by") else None
    incoming_ts = _as_utc(event.timestamp)

    existing = (
        await db.execute(
            text(
                """
                SELECT id, marks_obtained, updated_at
                FROM exam_results
                WHERE exam_id = :eid AND student_id = :sid
                LIMIT 1
                """
            ),
            {"eid": exam_id, "sid": student_id},
        )
    ).mappings().first()

    if existing and existing["updated_at"] and _as_utc(existing["updated_at"]) > incoming_ts:
        return {
            "event_id": str(event.event_id),
            "entity_table": "exam_results",
            "strategy": "SERVER_AUTHORITATIVE_CLOUD_NEWER",
            "detail": "Preserved newer Cloud grade entry over older offline Edge mark.",
        }

    await db.execute(
        text(
            """
            INSERT INTO exam_results (
                id, exam_id, student_id, marks_obtained, grade_letter,
                gpa_points, remarks, graded_by, updated_at
            )
            VALUES (
                :id, :exam_id, :student_id, :marks, :grade_letter,
                :gpa_points, :remarks, :graded_by, :ts
            )
            ON CONFLICT (exam_id, student_id)
            DO UPDATE SET
                marks_obtained = EXCLUDED.marks_obtained,
                grade_letter = EXCLUDED.grade_letter,
                gpa_points = EXCLUDED.gpa_points,
                remarks = EXCLUDED.remarks,
                graded_by = COALESCE(EXCLUDED.graded_by, exam_results.graded_by),
                updated_at = EXCLUDED.updated_at
            """
        ),
        {
            "id": event.entity_id,
            "exam_id": exam_id,
            "student_id": student_id,
            "marks": marks,
            "grade_letter": grade_letter,
            "gpa_points": gpa_points,
            "remarks": remarks,
            "graded_by": graded_by,
            "ts": incoming_ts,
        },
    )
    return None


async def _apply_transport_boarding(
    db: AsyncSession,
    event: EdgeOutboxEvent,
) -> dict[str, Any] | None:
    p = event.payload
    await db.execute(
        text(
            """
            INSERT INTO transport_boarding_logs (
                id, route_id, student_id, direction, scan_method,
                recorded_by, boarded_at
            )
            VALUES (
                :id, :route_id, :student_id, :direction, :scan_method,
                :recorded_by, :boarded_at
            )
            ON CONFLICT (id) DO NOTHING
            """
        ),
        {
            "id": event.entity_id,
            "route_id": UUID(str(p["route_id"])),
            "student_id": UUID(str(p["student_id"])),
            "direction": str(p.get("direction") or "PICKUP").upper(),
            "scan_method": str(p.get("scan_method") or "QR").upper(),
            "recorded_by": UUID(str(p["recorded_by"])) if p.get("recorded_by") else None,
            "boarded_at": _as_utc(event.timestamp),
        },
    )
    return None


async def _apply_behavior_log(
    db: AsyncSession,
    event: EdgeOutboxEvent,
) -> dict[str, Any] | None:
    p = event.payload
    await db.execute(
        text(
            """
            INSERT INTO behavior_logs (
                id, campus_id, student_id, category, severity, points,
                description, recorded_by, incident_date
            )
            VALUES (
                :id, :campus_id, :student_id, :category, :severity, :points,
                :description, :recorded_by, :incident_date
            )
            ON CONFLICT (id) DO NOTHING
            """
        ),
        {
            "id": event.entity_id,
            "campus_id": UUID(str(p["campus_id"])),
            "student_id": UUID(str(p["student_id"])),
            "category": str(p.get("category") or "MERIT").upper(),
            "severity": str(p.get("severity") or "LOW").upper(),
            "points": int(p.get("points", 0)),
            "description": str(p.get("description") or "").strip(),
            "recorded_by": UUID(str(p["recorded_by"])) if p.get("recorded_by") else None,
            "incident_date": _parse_date(p.get("incident_date") or event.timestamp.date()),
        },
    )
    return None


async def _apply_library_loan(
    db: AsyncSession,
    event: EdgeOutboxEvent,
) -> dict[str, Any] | None:
    p = event.payload
    loan_status = str(p.get("status") or "ISSUED").upper()
    returned_at = (
        _as_utc(datetime.fromisoformat(str(p["returned_at"])))
        if p.get("returned_at")
        else None
    )
    await db.execute(
        text(
            """
            INSERT INTO library_loans (
                id, item_id, borrower_user_id, borrower_student_id,
                loan_type, issued_at, due_date, returned_at,
                return_condition, fine_amount, status
            )
            VALUES (
                :id, :item_id, :borrower_user_id, :borrower_student_id,
                :loan_type, :issued_at, :due_date, :returned_at,
                :return_condition, :fine_amount, :status
            )
            ON CONFLICT (id) DO UPDATE SET
                returned_at = COALESCE(EXCLUDED.returned_at, library_loans.returned_at),
                return_condition = COALESCE(EXCLUDED.return_condition, library_loans.return_condition),
                fine_amount = GREATEST(library_loans.fine_amount, EXCLUDED.fine_amount),
                status = CASE
                    WHEN library_loans.status = 'ISSUED' THEN EXCLUDED.status
                    ELSE library_loans.status
                END
            """
        ),
        {
            "id": event.entity_id,
            "item_id": UUID(str(p["item_id"])),
            "borrower_user_id": UUID(str(p["borrower_user_id"])) if p.get("borrower_user_id") else None,
            "borrower_student_id": UUID(str(p["borrower_student_id"])) if p.get("borrower_student_id") else None,
            "loan_type": str(p.get("loan_type") or "LIBRARY_LOAN").upper(),
            "issued_at": _as_utc(event.timestamp),
            "due_date": _parse_date(p["due_date"]),
            "returned_at": returned_at,
            "return_condition": p.get("return_condition"),
            "fine_amount": quantize_money(Decimal(str(p.get("fine_amount", "0.00")))),
            "status": loan_status,
        },
    )
    return None


async def _apply_inventory_transaction(
    db: AsyncSession,
    event: EdgeOutboxEvent,
) -> dict[str, Any] | None:
    p = event.payload
    item_id = UUID(str(p["item_id"]))
    tx_type = str(p["tx_type"]).upper()
    raw_qty = int(p.get("stock_delta", p.get("quantity", 0)))
    unit_price = quantize_money(Decimal(str(p.get("unit_price", "0.00"))))
    actor_id = (
        UUID(str(p["created_by"]))
        if p.get("created_by")
        else (UUID(str(p["performed_by"])) if p.get("performed_by") else None)
    )
    ref_student_id = (
        UUID(str(p["reference_student_id"]))
        if p.get("reference_student_id")
        else (UUID(str(p["student_id"])) if p.get("student_id") else None)
    )

    if actor_id is not None:
        await set_pg_audit_actor(db, str(actor_id))

    item = (
        await db.execute(
            text(
                """
                SELECT id, campus_id, sku, COALESCE(unit_cost, 0.00) AS unit_cost
                FROM inventory_items
                WHERE id = :iid
                FOR UPDATE
                """
            ),
            {"iid": item_id},
        )
    ).mappings().first()
    if not item:
        raise ValueError(f"Referenced inventory_item {item_id} does not exist on Cloud.")

    if "stock_delta" in p:
        delta = clamp_stock_delta(raw_qty)
    else:
        signed_qty = abs(raw_qty) if tx_type in {"STOCK_IN", "TEXTBOOK_RETURN"} else -abs(raw_qty)
        delta = clamp_stock_delta(signed_qty)

    campus_id = UUID(str(p["campus_id"])) if p.get("campus_id") else item["campus_id"]

    inserted = (
        await db.execute(
            text(
                """
                INSERT INTO inventory_transactions (
                    id, item_id, campus_id, tx_type, stock_delta, unit_price,
                    reference_student_id, notes, created_by, created_at
                )
                VALUES (
                    :id, :item_id, :campus_id, :tx_type, :stock_delta, :unit_price,
                    :reference_student_id, :notes, :created_by, :created_at
                )
                ON CONFLICT (id) DO NOTHING
                RETURNING id
                """
            ),
            {
                "id": event.entity_id,
                "item_id": item_id,
                "campus_id": campus_id,
                "tx_type": tx_type,
                "stock_delta": delta,
                "unit_price": unit_price,
                "reference_student_id": ref_student_id,
                "notes": p.get("notes"),
                "created_by": actor_id,
                "created_at": _as_utc(event.timestamp),
            },
        )
    ).mappings().first()

    if inserted:
        await db.execute(
            text(
                """
                UPDATE inventory_items
                SET quantity_on_hand = GREATEST(0, quantity_on_hand + :delta)
                WHERE id = :iid
                """
            ),
            {"delta": delta, "iid": item_id},
        )
        if tx_type == "STUDENT_SALE" and unit_price > Decimal("0.00"):
            qty_sold = abs(delta)
            sale_total = quantize_money(unit_price * Decimal(qty_sold))
            cogs_total = quantize_money(Decimal(str(item["unit_cost"])) * Decimal(qty_sold))
            await post_inventory_sale_journal(
                db,
                campus_id=campus_id,
                transaction_id=event.entity_id,
                item_sku=str(item["sku"]),
                sale_amount=sale_total,
                cost_of_goods_sold=cogs_total,
                entry_date=_as_utc(event.timestamp).date(),
                paid_in_cash=bool(p.get("paid_in_cash", True)),
                created_by=actor_id,
            )
    return None


async def _apply_remote_exam_submission(
    db: AsyncSession,
    event: EdgeOutboxEvent,
) -> dict[str, Any] | None:
    """Reconciles a pre-authorized offline/LAN Remote Exam submission upon reconnect."""
    p = event.payload
    session_id = UUID(str(p["session_id"]))
    student_id = UUID(str(p["student_id"]))
    window_token = str(p.get("offline_window_token") or "").strip()
    if len(window_token) < 12:
        raise ValueError("Offline remote exam submission requires a pre-authorized window token.")

    answers_json = json.dumps(p.get("answers") or {}, default=str)
    submitted_at = _as_utc(event.timestamp)
    await db.execute(
        text(
            """
            INSERT INTO remote_exam_attempts (
                id, session_id, student_id, status, answers_json,
                offline_window_token, submitted_at, updated_at
            )
            VALUES (
                :id, :session_id, :student_id, 'SUBMITTED', CAST(:answers AS jsonb),
                :window_token, :submitted_at, :submitted_at
            )
            ON CONFLICT (id) DO NOTHING
            """
        ),
        {
            "id": event.entity_id,
            "session_id": session_id,
            "student_id": student_id,
            "answers": answers_json,
            "window_token": window_token,
            "submitted_at": submitted_at,
        },
    )
    return None


_TABLE_HANDLERS = {
    "payment_receipts": _apply_payment_receipt,
    "student_attendance": _apply_student_attendance,
    "exam_results": _apply_exam_result,
    "remote_exam_submissions": _apply_remote_exam_submission,
    "transport_boarding_logs": _apply_transport_boarding,
    "behavior_logs": _apply_behavior_log,
    "library_loans": _apply_library_loan,
    "inventory_transactions": _apply_inventory_transaction,
}


# ------------------------------------------------------------------
# Cloud Sync Ingestion & Delta Pull Endpoint
# ------------------------------------------------------------------
@cloud_sync_router.post("/push")
async def push_edge_sync_batch(
    payload: SyncPushRequest,
    edge_node: dict[str, Any] = Depends(_authenticate_edge_node),
    tenant: TenantContext = Depends(resolve_tenant),
    db: AsyncSession = Depends(get_tenant_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    x_edge_license_lease: str | None = Header(default=None, alias="X-Edge-License-Lease"),
) -> dict[str, Any]:
    """Ingests Campus Edge outbox events deterministically and returns Cloud delta events."""
    if payload.edge_node_id != edge_node["node_identifier"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Body edge_node_id does not match authenticated X-Edge-Node-Id header.",
        )

    # Strictly enforce live active subscription status on every Cloud sync push (HTTP 402 when expired/suspended)
    await enforce_sync_push_active_subscription(tenant.tenant_id)

    if x_edge_license_lease and x_edge_license_lease.strip():
        lease_claims = verify_edge_license_lease_jwt(x_edge_license_lease.strip(), allow_expired=False)
        if str(lease_claims.get("tenant_id")) != str(tenant.tenant_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Campus Edge license lease does not match target tenant.",
            )

    accepted_event_ids: list[str] = []
    duplicate_event_ids: list[str] = []
    rejected_events: list[dict[str, str]] = []
    conflicts_resolved: list[dict[str, Any]] = []
    event_statuses: list[dict[str, str]] = []
    highest_pushed_seq = int(edge_node.get("last_pushed_seq") or 0)

    for ev in payload.events:
        if ev.seq_no is not None and ev.seq_no > highest_pushed_seq:
            highest_pushed_seq = ev.seq_no

        already = (
            await db.execute(
                text(
                    "SELECT 1 FROM processed_sync_events WHERE event_id = :eid LIMIT 1"
                ),
                {"eid": ev.event_id},
            )
        ).scalar_one_or_none()
        if already is not None:
            duplicate_event_ids.append(str(ev.event_id))
            event_statuses.append({"event_id": str(ev.event_id), "status": "DUPLICATE_IGNORED"})
            continue

        handler = _TABLE_HANDLERS.get(ev.entity_table)
        if handler is None:
            rejected_events.append(
                {
                    "event_id": str(ev.event_id),
                    "entity_table": ev.entity_table,
                    "reason": f"Table '{ev.entity_table}' is not in the allowlisted Edge sync schema.",
                }
            )
            event_statuses.append({"event_id": str(ev.event_id), "status": "REJECTED"})
            continue

        try:
            async with db.begin_nested():
                if ev.entity_table == "payment_receipts":
                    conflict_note = await _apply_payment_receipt(
                        db, ev, base_currency=(tenant.currency_code or "YER").upper()
                    )
                else:
                    conflict_note = await handler(db, ev)
                await db.execute(
                    text(
                        """
                        INSERT INTO processed_sync_events (event_id, edge_node_id, entity_table)
                        VALUES (:eid, :nid, :tbl)
                        ON CONFLICT (event_id) DO NOTHING
                        """
                    ),
                    {
                        "eid": ev.event_id,
                        "nid": edge_node["node_identifier"],
                        "tbl": ev.entity_table,
                    },
                )
                # Fan-out accepted event to peer edge nodes (excluding this origin node)
                await db.execute(
                    text(
                        """
                        INSERT INTO outbox_sync_events (
                            origin_node_id, entity_table, entity_id,
                            operation, payload, synced_at
                        )
                        VALUES (
                            :origin, :tbl, :entity_id,
                            :op, CAST(:payload AS jsonb), NOW()
                        )
                        """
                    ),
                    {
                        "origin": edge_node["node_identifier"],
                        "tbl": ev.entity_table,
                        "entity_id": ev.entity_id,
                        "op": ev.operation,
                        "payload": json.dumps(ev.payload, default=str),
                    },
                )
            accepted_event_ids.append(str(ev.event_id))
            event_statuses.append({"event_id": str(ev.event_id), "status": "APPLIED"})
            if conflict_note:
                conflicts_resolved.append(conflict_note)
        except Exception as exc:
            rejected_events.append(
                {
                    "event_id": str(ev.event_id),
                    "entity_table": ev.entity_table,
                    "reason": str(exc)[:300],
                }
            )
            event_statuses.append({"event_id": str(ev.event_id), "status": "REJECTED"})

    # Pull Cloud delta events originated by Cloud or peer Campus Edge nodes
    delta_rows = (
        await db.execute(
            text(
                """
                SELECT
                    id::text AS event_id,
                    seq_no,
                    COALESCE(origin_node_id, 'CLOUD') AS origin_node_id,
                    entity_table,
                    entity_id::text AS entity_id,
                    operation,
                    payload,
                    created_at
                FROM outbox_sync_events
                WHERE seq_no > :last_seq
                  AND COALESCE(origin_node_id, 'CLOUD') <> :edge_node_id
                ORDER BY seq_no ASC
                LIMIT 500
                """
            ),
            {
                "last_seq": payload.last_pulled_seq,
                "edge_node_id": edge_node["node_identifier"],
            },
        )
    ).mappings().all()

    server_events = [
        {
            "event_id": r["event_id"],
            "seq_no": int(r["seq_no"]),
            "origin_node_id": r["origin_node_id"],
            "entity_table": r["entity_table"],
            "entity_id": r["entity_id"],
            "operation": r["operation"],
            "payload": r["payload"],
            "created_at": (
                r["created_at"].isoformat()
                if hasattr(r["created_at"], "isoformat")
                else str(r["created_at"])
            ),
        }
        for r in delta_rows
    ]
    new_last_pulled_seq = (
        max(payload.last_pulled_seq, max(ev["seq_no"] for ev in server_events))
        if server_events
        else payload.last_pulled_seq
    )

    # Update Control Plane node heartbeat & watermarks
    async with ControlSessionLocal() as control_db:
        await control_db.execute(
            text(
                """
                UPDATE edge_sync_nodes
                SET last_pulled_seq = GREATEST(last_pulled_seq, :pulled_seq),
                    last_pushed_seq = GREATEST(last_pushed_seq, :pushed_seq),
                    last_heartbeat_at = NOW(),
                    software_version = COALESCE(:sw_ver, software_version),
                    last_ip = COALESCE(:ip, last_ip),
                    updated_at = NOW()
                WHERE id = CAST(:node_pk AS uuid)
                """
            ),
            {
                "node_pk": edge_node["id"],
                "pulled_seq": new_last_pulled_seq,
                "pushed_seq": highest_pushed_seq,
                "sw_ver": payload.software_version,
                "ip": edge_node.get("client_ip"),
            },
        )
        await control_db.commit()

    return {
        "tenant_slug": tenant.slug,
        "edge_node_id": edge_node["node_identifier"],
        "sequence_prefix": edge_node["sequence_prefix"],
        "batch_idempotency_key": idempotency_key,
        "accepted_event_ids": accepted_event_ids,
        "duplicate_event_ids": duplicate_event_ids,
        "event_statuses": event_statuses,
        "rejected_events": rejected_events,
        "conflicts_resolved": conflicts_resolved,
        "new_last_pulled_seq": new_last_pulled_seq,
        "server_events": server_events,
        "server_time": datetime.now(timezone.utc).isoformat(),
    }


# ------------------------------------------------------------------
# Campus Edge Node Registry Endpoints (Admin Governance)
# ------------------------------------------------------------------
@cloud_sync_router.get("/nodes")
async def list_edge_sync_nodes(
    _user: AuthenticatedUser = Depends(require_permission("admin.edge_sync.read")),
    tenant: TenantContext = Depends(resolve_tenant),
) -> list[dict[str, Any]]:
    async with ControlSessionLocal() as control_db:
        rows = (
            await control_db.execute(
                text(
                    """
                    SELECT id::text AS id, node_identifier, campus_code, sequence_prefix,
                           software_version, last_pulled_seq, last_pushed_seq,
                           last_heartbeat_at, last_ip, status, created_at
                    FROM edge_sync_nodes
                    WHERE tenant_id = CAST(:tid AS uuid)
                    ORDER BY created_at DESC
                    """
                ),
                {"tid": tenant.tenant_id},
            )
        ).mappings().all()
    return [dict(r) for r in rows]


@cloud_sync_router.post("/nodes", status_code=status.HTTP_201_CREATED)
async def register_edge_sync_node(
    payload: EdgeNodeRegisterRequest,
    _user: AuthenticatedUser = Depends(require_permission("admin.edge_sync.write")),
    tenant: TenantContext = Depends(resolve_tenant),
) -> dict[str, Any]:
    """Registers a new local Campus Edge server and returns its one-time Bearer sync token."""
    raw_token = f"edge_{secrets.token_urlsafe(32)}"
    token_hash = _hash_sync_token(raw_token)

    async with ControlSessionLocal() as control_db:
        existing = (
            await control_db.execute(
                text(
                    """
                    SELECT 1 FROM edge_sync_nodes
                    WHERE tenant_id = CAST(:tid AS uuid)
                      AND (node_identifier = :nid OR sequence_prefix = :prefix)
                    LIMIT 1
                    """
                ),
                {
                    "tid": tenant.tenant_id,
                    "nid": payload.node_identifier,
                    "prefix": payload.sequence_prefix,
                },
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An edge node with this node_identifier or sequence_prefix already exists.",
            )

        row = (
            await control_db.execute(
                text(
                    """
                    INSERT INTO edge_sync_nodes (
                        tenant_id, node_identifier, campus_code, sequence_prefix,
                        sync_token_hash, software_version, status
                    )
                    VALUES (
                        CAST(:tid AS uuid), :nid, :campus_code, :prefix,
                        :token_hash, :sw_ver, 'ACTIVE'
                    )
                    RETURNING id::text AS id, node_identifier, campus_code,
                              sequence_prefix, software_version, status, created_at
                    """
                ),
                {
                    "tid": tenant.tenant_id,
                    "nid": payload.node_identifier,
                    "campus_code": payload.campus_code.strip().upper(),
                    "prefix": payload.sequence_prefix,
                    "token_hash": token_hash,
                    "sw_ver": payload.software_version,
                },
            )
        ).mappings().one()
        await control_db.commit()

    return {
        **dict(row),
        "sync_token_once": raw_token,
        "notice": "Store sync_token_once securely in EDGE_SYNC_TOKEN; it will not be shown again.",
    }


@cloud_sync_router.patch("/nodes/{node_identifier}/status")
async def update_edge_node_status(
    node_identifier: str,
    payload: EdgeNodeStatusUpdate,
    _user: AuthenticatedUser = Depends(require_permission("admin.edge_sync.write")),
    tenant: TenantContext = Depends(resolve_tenant),
) -> dict[str, Any]:
    async with ControlSessionLocal() as control_db:
        row = (
            await control_db.execute(
                text(
                    """
                    UPDATE edge_sync_nodes
                    SET status = :st, updated_at = NOW()
                    WHERE tenant_id = CAST(:tid AS uuid)
                      AND node_identifier = :nid
                    RETURNING id::text AS id, node_identifier, campus_code,
                              sequence_prefix, status, updated_at
                    """
                ),
                {
                    "tid": tenant.tenant_id,
                    "nid": node_identifier.strip(),
                    "st": payload.status,
                },
            )
        ).mappings().first()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Edge sync node not found.",
            )
        await control_db.commit()
    return dict(row)


# ------------------------------------------------------------------
# Campus Edge 14-Day Offline License Lease Renewal (`POST /api/v1/edge-node/renew-lease`)
# ------------------------------------------------------------------
@edge_node_lease_router.post("/renew-lease")
async def renew_campus_edge_license_lease(
    payload: EdgeLeaseRenewRequest | None = None,
    authorization: str | None = Header(default=None),
    x_edge_license_lease: str | None = Header(default=None, alias="X-Edge-License-Lease"),
    x_tenant_slug: str | None = Header(default=None, alias="X-Tenant-Slug"),
) -> dict[str, Any]:
    """Renews a signed 14-day Campus Edge Offline License Lease against live cloud billing state.

    - Cryptographically verifies the submitted `EDGE_LICENSE_LEASE_TOKEN` (`401` on invalid signature).
    - Queries live `erp_control_plane` tenant & subscription status:
        * Returns `HTTP 402 Payment Required` immediately if tenant is `SUSPENDED` or subscription
          is `EXPIRED` / `SUSPENDED` / `PAST_DUE` / `UNPAID` / `CANCELLED` / `READ_ONLY_GRACE`.
        * Returns `HTTP 403 Forbidden` if tenant plan is no longer entitled to Campus Edge.
    - When `ACTIVE` and entitled, mints and logs a fresh 14-day signed lease JWT.
    """
    raw_token = (
        (payload.lease_token if payload and payload.lease_token else None)
        or x_edge_license_lease
        or (
            authorization.split(" ", 1)[1].strip()
            if authorization and authorization.lower().startswith("bearer ")
            else None
        )
    )
    if not raw_token or not raw_token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing EDGE_LICENSE_LEASE_TOKEN for lease renewal.",
        )

    # Verify cryptographic signature first (forged/tampered tokens -> 401)
    claims = verify_edge_license_lease_jwt(raw_token.strip(), allow_expired=True)
    claim_tenant_id = str(claims["tenant_id"])
    claim_slug = str(claims["tenant_slug"]).strip().lower()

    if x_tenant_slug and x_tenant_slug.strip().lower() != claim_slug:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="X-Tenant-Slug does not match the signed Campus Edge license lease.",
        )

    # Enforce live control-plane subscription & entitlement state (returns 402 when suspended/expired/past_due)
    ent = await enforce_campus_edge_entitlement(claim_tenant_id)

    renewed = mint_edge_license_lease_jwt(
        tenant_id=claim_tenant_id,
        tenant_slug=claim_slug,
        plan_code=str(ent.get("plan_code") or claims.get("plan_code") or "ENTERPRISE"),
        subscription_status="ACTIVE",
        issued_by_email=claims.get("issued_by_email"),
        lease_days=14,
    )

    await record_edge_kit_issuance(
        tenant_id=claim_tenant_id,
        tenant_slug=claim_slug,
        kit_jti=renewed["kit_jti"],
        action="RENEW",
        plan_code=renewed["plan_code"],
        subscription_status=renewed["subscription_status"],
        issued_by_user_id=None,
        issued_by_email=claims.get("issued_by_email") or (payload.edge_node_id if payload else None),
        kit_sha256=None,
        issued_at=renewed["issued_at"],
        expires_at=renewed["expires_at"],
    )

    return {
        "status": "renewed",
        "previous_kit_jti": claims.get("kit_jti"),
        **renewed,
    }
