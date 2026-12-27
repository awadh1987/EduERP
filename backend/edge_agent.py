#!/usr/bin/env python3
"""
Campus Local Edge Sync Agent (`edge_agent.py`).

Runs on a campus LAN server (`EDGE_MODE=true`) when internet connectivity is intermittent:
1. Reads unsynced rows from local `outbox_sync_events` (`synced_at IS NULL`) in seq_no order.
2. Pushes batches to Cloud `POST /api/v1/sync/push` authenticated via `X-Edge-Node-Id`,
   `X-Tenant-Slug`, and `Authorization: Bearer $EDGE_SYNC_TOKEN`.
3. Marks accepted / deduplicated local outbox rows as `synced_at = NOW()`.
4. Persists the updated `last_pulled_seq` watermark after receiving Cloud delta `server_events`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

logger = logging.getLogger("eduerp.edge_agent")

EDGE_TENANT_DB_URL = os.getenv(
    "EDGE_TENANT_DB_URL",
    "postgresql+asyncpg://erp_admin@localhost:5432/tenant_local_edge",
)
CLOUD_SYNC_URL = os.getenv("CLOUD_SYNC_URL", "https://erpdomain.com/api/v1/sync/push")
EDGE_TENANT_SLUG = os.getenv("EDGE_TENANT_SLUG", "sanaa-public-01")
EDGE_NODE_ID = os.getenv("EDGE_NODE_ID", "campus-01-edge")
EDGE_SYNC_TOKEN = os.getenv("EDGE_SYNC_TOKEN", "")
SYNC_BATCH_SIZE = max(1, min(500, int(os.getenv("EDGE_SYNC_BATCH_SIZE", "100"))))
SYNC_INTERVAL_SECONDS = max(5, int(os.getenv("EDGE_SYNC_INTERVAL_SECONDS", "30")))
STATE_FILE = Path(os.getenv("EDGE_SYNC_STATE_FILE", "/var/lib/eduerp/edge_sync_state.json"))


def _read_last_pulled_seq() -> int:
    if not STATE_FILE.is_file():
        return 0
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return max(0, int(data.get("last_pulled_seq", 0)))
    except (OSError, ValueError, TypeError):
        return 0


def _write_last_pulled_seq(seq_no: int) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(
        json.dumps(
            {
                "edge_node_id": EDGE_NODE_ID,
                "last_pulled_seq": int(seq_no),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


async def _apply_cloud_delta_events(
    session: AsyncSession,
    server_events: list[dict[str, Any]],
) -> int:
    """Applies pulled Cloud/peer delta events idempotently to the local Edge PostgreSQL database."""
    applied_count = 0
    for ev in server_events:
        event_id = str(ev.get("event_id") or "")
        entity_table = str(ev.get("entity_table") or "")
        entity_id = str(ev.get("entity_id") or "")
        origin = str(ev.get("origin_node_id") or "CLOUD")
        payload = ev.get("payload")
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not event_id or not entity_table or not isinstance(payload, dict):
            continue

        already = (
            await session.execute(
                text("SELECT 1 FROM processed_sync_events WHERE event_id = :eid LIMIT 1"),
                {"eid": event_id},
            )
        ).scalar_one_or_none()
        if already is not None:
            continue

        if entity_table == "payment_receipts":
            inserted = (
                await session.execute(
                    text(
                        """
                        INSERT INTO payment_receipts (
                            id, receipt_no, invoice_id, student_id, amount, payment_method,
                            external_reference, verification_status,
                            currency_code, fx_rate_used, base_currency_amount,
                            idempotency_key, origin_node_id
                        )
                        VALUES (
                            :id, :receipt_no, :invoice_id, :student_id, :amount, :payment_method,
                            :external_reference, :verification_status,
                            :currency_code, :fx_rate_used, :base_currency_amount,
                            :idempotency_key, :origin_node_id
                        )
                        ON CONFLICT DO NOTHING
                        RETURNING id
                        """
                    ),
                    {
                        "id": entity_id,
                        "receipt_no": str(payload.get("receipt_no") or f"CLD-{entity_id[:8]}"),
                        "invoice_id": str(payload["invoice_id"]),
                        "student_id": str(payload["student_id"]),
                        "amount": payload["amount"],
                        "payment_method": str(payload.get("payment_method") or "ONLINE_GATEWAY"),
                        "external_reference": payload.get("external_reference"),
                        "verification_status": str(payload.get("verification_status") or "VERIFIED"),
                        "currency_code": str(payload.get("currency_code") or "YER").upper(),
                        "fx_rate_used": payload.get("fx_rate_used", 1.0),
                        "base_currency_amount": payload.get("base_currency_amount", payload["amount"]),
                        "idempotency_key": str(payload.get("idempotency_key") or event_id),
                        "origin_node_id": origin,
                    },
                )
            ).scalar_one_or_none()
            if inserted is not None and str(payload.get("verification_status") or "VERIFIED") == "VERIFIED":
                await session.execute(
                    text(
                        """
                        UPDATE student_invoices
                        SET paid_amount = LEAST(net_amount, paid_amount + :amt),
                            status = CASE
                                WHEN paid_amount + :amt >= net_amount THEN 'PAID'
                                ELSE 'PARTIALLY_PAID'
                            END,
                            updated_at = NOW()
                        WHERE id = :iid
                        """
                    ),
                    {"amt": payload["amount"], "iid": str(payload["invoice_id"])},
                )
        elif entity_table == "inventory_transactions":
            delta = int(payload.get("stock_delta", 0))
            inserted = (
                await session.execute(
                    text(
                        """
                        INSERT INTO inventory_transactions (
                            id, item_id, campus_id, tx_type, stock_delta, unit_price, notes
                        )
                        VALUES (:id, :item_id, :campus_id, :tx_type, :delta, :unit_price, :notes)
                        ON CONFLICT (id) DO NOTHING
                        RETURNING id
                        """
                    ),
                    {
                        "id": entity_id,
                        "item_id": str(payload["item_id"]),
                        "campus_id": str(payload["campus_id"]),
                        "tx_type": str(payload["tx_type"]),
                        "delta": delta,
                        "unit_price": payload.get("unit_price", 0),
                        "notes": payload.get("notes"),
                    },
                )
            ).scalar_one_or_none()
            if inserted is not None:
                await session.execute(
                    text(
                        """
                        UPDATE inventory_items
                        SET quantity_on_hand = GREATEST(0, quantity_on_hand + :delta)
                        WHERE id = :iid
                        """
                    ),
                    {"delta": delta, "iid": str(payload["item_id"])},
                )
        elif entity_table == "student_attendance":
            await session.execute(
                text(
                    """
                    INSERT INTO student_attendance (
                        id, campus_id, student_id, section_id, attendance_date,
                        status, capture_method, notes
                    )
                    VALUES (
                        :id, :campus_id, :student_id, :section_id, :attendance_date,
                        :status, :capture_method, :notes
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        notes = COALESCE(EXCLUDED.notes, student_attendance.notes)
                    """
                ),
                {
                    "id": entity_id,
                    "campus_id": str(payload["campus_id"]),
                    "student_id": str(payload["student_id"]),
                    "section_id": str(payload["section_id"]),
                    "attendance_date": str(payload["attendance_date"])[:10],
                    "status": str(payload["status"]).upper(),
                    "capture_method": str(payload.get("capture_method") or "MANUAL").upper(),
                    "notes": payload.get("notes"),
                },
            )

        await session.execute(
            text(
                """
                INSERT INTO processed_sync_events (event_id, edge_node_id, entity_table)
                VALUES (:eid, :origin, :tbl)
                ON CONFLICT (event_id) DO NOTHING
                """
            ),
            {"eid": event_id, "origin": origin, "tbl": entity_table},
        )
        applied_count += 1
    return applied_count


async def sync_once(session: AsyncSession, client: httpx.AsyncClient) -> dict[str, Any]:
    """Executes one deterministic push/pull sync cycle with the Cloud Control/Tenant API."""
    if not EDGE_SYNC_TOKEN:
        raise RuntimeError("EDGE_SYNC_TOKEN is required to authenticate with Cloud sync.")

    rows = (
        await session.execute(
            text(
                """
                SELECT
                    id::text AS event_id,
                    seq_no,
                    entity_table,
                    entity_id::text AS entity_id,
                    operation,
                    payload,
                    created_at
                FROM outbox_sync_events
                WHERE synced_at IS NULL
                ORDER BY seq_no ASC
                LIMIT :batch_size
                """
            ),
            {"batch_size": SYNC_BATCH_SIZE},
        )
    ).mappings().all()

    last_pulled_seq = _read_last_pulled_seq()
    events_payload = [
        {
            "event_id": r["event_id"],
            "seq_no": int(r["seq_no"]),
            "entity_table": r["entity_table"],
            "entity_id": r["entity_id"],
            "operation": r["operation"],
            "timestamp": (
                r["created_at"].isoformat()
                if hasattr(r["created_at"], "isoformat")
                else str(r["created_at"])
            ),
            "payload": r["payload"] if isinstance(r["payload"], dict) else json.loads(r["payload"]),
        }
        for r in rows
    ]

    request_body = {
        "edge_node_id": EDGE_NODE_ID,
        "last_pulled_seq": last_pulled_seq,
        "software_version": os.getenv("EDGE_SOFTWARE_VERSION", "1.0.0"),
        "events": events_payload,
    }

    response = await client.post(
        CLOUD_SYNC_URL,
        json=request_body,
        headers={
            "Authorization": f"Bearer {EDGE_SYNC_TOKEN}",
            "X-Edge-Node-Id": EDGE_NODE_ID,
            "X-Tenant-Slug": EDGE_TENANT_SLUG,
        },
        timeout=30.0,
    )
    response.raise_for_status()
    result: dict[str, Any] = response.json()

    acknowledged_ids = list(
        set(result.get("accepted_event_ids", [])) | set(result.get("duplicate_event_ids", []))
    )
    if acknowledged_ids:
        await session.execute(
            text(
                """
                UPDATE outbox_sync_events
                SET synced_at = NOW()
                WHERE id = ANY(CAST(:event_ids AS uuid[]))
                """
            ),
            {"event_ids": acknowledged_ids},
        )

    server_events = result.get("server_events", [])
    applied_delta = await _apply_cloud_delta_events(session, server_events)

    if acknowledged_ids or applied_delta > 0:
        await session.commit()

    new_pulled_seq = int(result.get("new_last_pulled_seq", last_pulled_seq))
    if new_pulled_seq > last_pulled_seq:
        _write_last_pulled_seq(new_pulled_seq)

    logger.info(
        "[EDGE SYNC] pushed=%d accepted=%d duplicates=%d conflicts=%d pulled_delta=%d applied_delta=%d watermark=%d",
        len(events_payload),
        len(result.get("accepted_event_ids", [])),
        len(result.get("duplicate_event_ids", [])),
        len(result.get("conflicts_resolved", [])),
        len(server_events),
        applied_delta,
        new_pulled_seq,
    )
    return result


async def run_forever() -> None:
    engine = create_async_engine(
        EDGE_TENANT_DB_URL,
        pool_pre_ping=True,
        pool_size=3,
        connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0},
    )
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    async with httpx.AsyncClient(follow_redirects=False) as client:
        try:
            while True:
                try:
                    async with session_maker() as session:
                        await sync_once(session, client)
                except Exception as exc:
                    logger.warning("[EDGE SYNC] Cycle deferred (offline or error): %s", exc)
                await asyncio.sleep(SYNC_INTERVAL_SECONDS)
        finally:
            await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run_forever())
