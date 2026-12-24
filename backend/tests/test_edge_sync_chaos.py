"""Edge-Sync Chaos & Replay Verification Harness.

Simulates real-world intermittent campus connectivity and financial verification gates:
1. Dropped-connection batch replay (same `event_id` submitted 3x -> `DUPLICATE_IGNORED`,
   zero duplicate `payment_receipts` and zero duplicate `journal_entries`).
2. Dual-desk offline billing (`EDGE1-RCP-...` on campus edge + `GW-RCP-...` online portal
   payment in cloud -> zero ID collision, both applied, delta pull via `last_pulled_seq`
   returns cloud updates without echoing back the edge's own event).
3. Out-of-order attendance timestamps (`GREATEST(marked_at, ...)` / LWW keeping newer
   cloud `PRESENT` over stale edge `ABSENT`, then advancing on a newer `LATE` correction).
4. `BANK_TRANSFER` `PENDING_VERIFICATION` -> `VERIFIED` GL posting gate (zero premature
   invoice credit or GL entry before bursar approval; balanced Dr 1102 / Cr 1200 on approval).

Run via:
  pytest -v backend/tests/test_edge_sync_chaos.py
  # or stdlib runner without external deps:
  python3 -m unittest discover -s backend/tests -v
"""
from __future__ import annotations

import unittest
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4


@dataclass
class InMemoryTenantLedger:
    """Deterministic in-memory model of the tenant PostgreSQL sync & finance tables."""

    invoices: dict[str, dict[str, Any]] = field(default_factory=dict)
    payment_receipts: dict[str, dict[str, Any]] = field(default_factory=dict)
    journal_entries: list[dict[str, Any]] = field(default_factory=list)
    attendance: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    processed_sync_events: dict[str, dict[str, Any]] = field(default_factory=dict)
    sync_outbox_events: list[dict[str, Any]] = field(default_factory=list)
    _seq: int = 0

    def _append_server_event(self, origin_node_id: str, entity_table: str, payload: dict[str, Any]) -> int:
        self._seq += 1
        self.sync_outbox_events.append(
            {
                "server_seq": self._seq,
                "origin_node_id": origin_node_id,
                "entity_table": entity_table,
                "payload": payload,
            }
        )
        return self._seq

    def _post_balanced_receipt_gl(
        self,
        *,
        receipt_no: str,
        amount: Decimal,
        payment_method: str,
    ) -> dict[str, Any]:
        asset_gl = {
            "CASH": "1101",
            "BANK_TRANSFER": "1102",
            "ONLINE_GATEWAY": "1103",
        }.get(payment_method, "1101")
        lines = [
            {"account_code": asset_gl, "debit": amount, "credit": Decimal("0.00")},
            {"account_code": "1200", "debit": Decimal("0.00"), "credit": amount},
        ]
        total_dr = sum((l["debit"] for l in lines), Decimal("0.00"))
        total_cr = sum((l["credit"] for l in lines), Decimal("0.00"))
        assert total_dr == total_cr, "Double-entry invariant violated"
        entry = {
            "entry_no": f"RCP-JE-{len(self.journal_entries) + 1:04d}",
            "receipt_no": receipt_no,
            "total_debit": total_dr,
            "total_credit": total_cr,
            "lines": lines,
        }
        self.journal_entries.append(entry)
        return entry

    def push_edge_batch(
        self,
        *,
        edge_node_id: str,
        last_pulled_seq: int,
        events: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Simulates POST /api/v1/sync/push with deterministic idempotency & conflict resolution."""
        results: list[dict[str, Any]] = []
        applied = 0
        duplicates = 0

        for evt in events:
            event_id = evt["event_id"]
            if event_id in self.processed_sync_events:
                duplicates += 1
                results.append(
                    {
                        "event_id": event_id,
                        "entity_table": evt["entity_table"],
                        "strategy": "DUPLICATE_IGNORED",
                    }
                )
                continue

            table = evt["entity_table"]
            payload = evt["payload"]

            if table == "payment_receipts":
                res = self._apply_payment_receipt(edge_node_id, event_id, payload)
            elif table == "student_attendance":
                res = self._apply_student_attendance(edge_node_id, event_id, payload)
            else:
                raise ValueError(f"Unsupported sync table: {table}")

            self.processed_sync_events[event_id] = {
                "edge_node_id": edge_node_id,
                "entity_table": table,
                "strategy": res["strategy"],
            }
            applied += 1
            results.append(res)

        server_events = [
            e
            for e in self.sync_outbox_events
            if e["server_seq"] > last_pulled_seq and e["origin_node_id"] != edge_node_id
        ]
        new_server_seq = self._seq
        return {
            "edge_node_id": edge_node_id,
            "applied": applied,
            "duplicates": duplicates,
            "results": results,
            "server_events": server_events,
            "new_server_seq": new_server_seq,
        }

    def _apply_payment_receipt(
        self, origin_node_id: str, event_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        receipt_no = payload["receipt_no"]
        idem_key = payload["idempotency_key"]

        # Append-only secondary deduplication by receipt_no or idempotency_key
        for existing in self.payment_receipts.values():
            if existing["receipt_no"] == receipt_no or existing["idempotency_key"] == idem_key:
                return {
                    "event_id": event_id,
                    "entity_table": "payment_receipts",
                    "strategy": "DUPLICATE_IGNORED",
                }

        inv = self.invoices[payload["invoice_id"]]
        amt = Decimal(str(payload["amount"]))
        method = payload["payment_method"]
        verification_status = (
            "PENDING_VERIFICATION" if method == "BANK_TRANSFER" else "VERIFIED"
        )

        rec_id = str(uuid4())
        self.payment_receipts[rec_id] = {
            "id": rec_id,
            "receipt_no": receipt_no,
            "invoice_id": inv["id"],
            "amount": amt,
            "payment_method": method,
            "verification_status": verification_status,
            "idempotency_key": idem_key,
            "origin_node_id": origin_node_id,
        }

        if verification_status == "VERIFIED":
            inv["paid_amount"] += amt
            inv["status"] = "PAID" if inv["paid_amount"] >= inv["net_amount"] else "PARTIAL"
            self._post_balanced_receipt_gl(
                receipt_no=receipt_no,
                amount=amt,
                payment_method=method,
            )

        self._append_server_event(
            origin_node_id,
            "payment_receipts",
            {"receipt_id": rec_id, "receipt_no": receipt_no, "verification_status": verification_status},
        )
        return {
            "event_id": event_id,
            "entity_table": "payment_receipts",
            "strategy": "APPLIED_APPEND_ONLY",
            "receipt_id": rec_id,
            "verification_status": verification_status,
        }

    def verify_bank_transfer_receipt(self, receipt_id: str, decision: str) -> dict[str, Any]:
        """Simulates POST /api/v1/finance/receipts/{id}/verify."""
        rec = self.payment_receipts[receipt_id]
        if rec["verification_status"] != "PENDING_VERIFICATION":
            raise ValueError("Receipt already processed.")

        if decision == "REJECT":
            rec["verification_status"] = "REJECTED"
            return {"receipt_id": receipt_id, "verification_status": "REJECTED", "gl_posted": False}

        rec["verification_status"] = "VERIFIED"
        inv = self.invoices[rec["invoice_id"]]
        inv["paid_amount"] += rec["amount"]
        inv["status"] = "PAID" if inv["paid_amount"] >= inv["net_amount"] else "PARTIAL"
        gl = self._post_balanced_receipt_gl(
            receipt_no=rec["receipt_no"],
            amount=rec["amount"],
            payment_method="BANK_TRANSFER",
        )
        return {
            "receipt_id": receipt_id,
            "verification_status": "VERIFIED",
            "invoice_status": inv["status"],
            "gl_posted": True,
            "journal_entry": gl,
        }

    def _apply_student_attendance(
        self, origin_node_id: str, event_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        key = (payload["student_id"], payload["attendance_date"])
        incoming_ts: datetime = payload["marked_at"]
        existing = self.attendance.get(key)

        if existing is not None:
            if existing["marked_at"] > incoming_ts:
                return {
                    "event_id": event_id,
                    "entity_table": "student_attendance",
                    "strategy": "LWW_CLOUD_NEWER",
                }
            existing["status"] = payload["status"]
            existing["marked_at"] = max(existing["marked_at"], incoming_ts)
            return {
                "event_id": event_id,
                "entity_table": "student_attendance",
                "strategy": "LWW_EDGE_APPLIED",
            }

        self.attendance[key] = {
            "student_id": payload["student_id"],
            "attendance_date": payload["attendance_date"],
            "status": payload["status"],
            "marked_at": incoming_ts,
            "origin_node_id": origin_node_id,
        }
        return {
            "event_id": event_id,
            "entity_table": "student_attendance",
            "strategy": "LWW_EDGE_INSERTED",
        }


class TestEdgeSyncChaosAndReplay(unittest.TestCase):
    def setUp(self) -> None:
        self.ledger = InMemoryTenantLedger()
        self.invoice_id = str(uuid4())
        self.ledger.invoices[self.invoice_id] = {
            "id": self.invoice_id,
            "net_amount": Decimal("250000.00"),
            "paid_amount": Decimal("0.00"),
            "status": "ISSUED",
        }

    def test_dropped_connection_batch_replay_creates_zero_duplicates(self) -> None:
        event_id = str(uuid4())
        idem_key = str(uuid4())
        batch = [
            {
                "event_id": event_id,
                "entity_table": "payment_receipts",
                "payload": {
                    "receipt_no": "EDGE1-RCP-2026-0091",
                    "invoice_id": self.invoice_id,
                    "amount": "100000.00",
                    "payment_method": "CASH",
                    "idempotency_key": idem_key,
                },
            }
        ]

        # Attempt 1: succeeds on server, response lost due to dropped campus link
        r1 = self.ledger.push_edge_batch(edge_node_id="EDGE-CAMPUS-1", last_pulled_seq=0, events=batch)
        # Attempts 2 & 3: edge replays identical batch
        r2 = self.ledger.push_edge_batch(edge_node_id="EDGE-CAMPUS-1", last_pulled_seq=0, events=batch)
        r3 = self.ledger.push_edge_batch(edge_node_id="EDGE-CAMPUS-1", last_pulled_seq=0, events=batch)

        self.assertEqual(r1["results"][0]["strategy"], "APPLIED_APPEND_ONLY")
        self.assertEqual(r2["results"][0]["strategy"], "DUPLICATE_IGNORED")
        self.assertEqual(r3["results"][0]["strategy"], "DUPLICATE_IGNORED")

        # Strict financial invariants: 1 receipt, 1 balanced GL entry, invoice paid once
        self.assertEqual(len(self.ledger.payment_receipts), 1)
        self.assertEqual(len(self.ledger.journal_entries), 1)
        self.assertEqual(len(self.ledger.processed_sync_events), 1)
        self.assertEqual(self.ledger.invoices[self.invoice_id]["paid_amount"], Decimal("100000.00"))
        self.assertEqual(self.ledger.invoices[self.invoice_id]["status"], "PARTIAL")

    def test_dual_desk_offline_billing_and_cloud_portal_delta_pull(self) -> None:
        # 1. Parent pays 150,000 YER via Cloud Online Gateway while campus internet is down
        cloud_evt = {
            "event_id": str(uuid4()),
            "entity_table": "payment_receipts",
            "payload": {
                "receipt_no": "GW-RCP-2026-0412",
                "invoice_id": self.invoice_id,
                "amount": "150000.00",
                "payment_method": "ONLINE_GATEWAY",
                "idempotency_key": str(uuid4()),
            },
        }
        cloud_res = self.ledger.push_edge_batch(
            edge_node_id="gateway:kuraimi",
            last_pulled_seq=0,
            events=[cloud_evt],
        )
        self.assertEqual(cloud_res["applied"], 1)

        # 2. Campus Edge desk collects remaining 100,000 YER cash offline and pushes on reconnect
        edge_evt = {
            "event_id": str(uuid4()),
            "entity_table": "payment_receipts",
            "payload": {
                "receipt_no": "EDGE1-RCP-2026-0092",
                "invoice_id": self.invoice_id,
                "amount": "100000.00",
                "payment_method": "CASH",
                "idempotency_key": str(uuid4()),
            },
        }
        edge_res = self.ledger.push_edge_batch(
            edge_node_id="EDGE-CAMPUS-1",
            last_pulled_seq=0,
            events=[edge_evt],
        )

        # Zero ID collision, full settlement, balanced GL entries for both
        self.assertEqual(len(self.ledger.payment_receipts), 2)
        self.assertEqual(len(self.ledger.journal_entries), 2)
        self.assertEqual(self.ledger.invoices[self.invoice_id]["paid_amount"], Decimal("250000.00"))
        self.assertEqual(self.ledger.invoices[self.invoice_id]["status"], "PAID")

        # Delta pull returns ONLY the Cloud gateway receipt (never echoes EDGE-CAMPUS-1's own event)
        self.assertEqual(len(edge_res["server_events"]), 1)
        self.assertEqual(edge_res["server_events"][0]["payload"]["receipt_no"], "GW-RCP-2026-0412")
        self.assertEqual(edge_res["server_events"][0]["origin_node_id"], "gateway:kuraimi")

    def test_out_of_order_attendance_timestamps_monotonic_lww(self) -> None:
        student_id = str(uuid4())
        att_date = "2026-09-14"

        # Cloud records PRESENT at 08:05 UTC
        self.ledger.attendance[(student_id, att_date)] = {
            "student_id": student_id,
            "attendance_date": att_date,
            "status": "PRESENT",
            "marked_at": datetime(2026, 9, 14, 8, 5, 0, tzinfo=timezone.utc),
            "origin_node_id": "cloud-mobile",
        }

        # Stale Edge event from 07:55 UTC arrives late -> MUST NOT overwrite PRESENT
        stale_res = self.ledger.push_edge_batch(
            edge_node_id="EDGE-CAMPUS-1",
            last_pulled_seq=0,
            events=[
                {
                    "event_id": str(uuid4()),
                    "entity_table": "student_attendance",
                    "payload": {
                        "student_id": student_id,
                        "attendance_date": att_date,
                        "status": "ABSENT",
                        "marked_at": datetime(2026, 9, 14, 7, 55, 0, tzinfo=timezone.utc),
                    },
                }
            ],
        )
        self.assertEqual(stale_res["results"][0]["strategy"], "LWW_CLOUD_NEWER")
        self.assertEqual(self.ledger.attendance[(student_id, att_date)]["status"], "PRESENT")
        self.assertEqual(
            self.ledger.attendance[(student_id, att_date)]["marked_at"],
            datetime(2026, 9, 14, 8, 5, 0, tzinfo=timezone.utc),
        )

        # Newer Edge correction at 08:15 UTC arrives -> MUST apply & advance timestamp
        newer_res = self.ledger.push_edge_batch(
            edge_node_id="EDGE-CAMPUS-1",
            last_pulled_seq=0,
            events=[
                {
                    "event_id": str(uuid4()),
                    "entity_table": "student_attendance",
                    "payload": {
                        "student_id": student_id,
                        "attendance_date": att_date,
                        "status": "LATE",
                        "marked_at": datetime(2026, 9, 14, 8, 15, 0, tzinfo=timezone.utc),
                    },
                }
            ],
        )
        self.assertEqual(newer_res["results"][0]["strategy"], "LWW_EDGE_APPLIED")
        self.assertEqual(self.ledger.attendance[(student_id, att_date)]["status"], "LATE")
        self.assertEqual(
            self.ledger.attendance[(student_id, att_date)]["marked_at"],
            datetime(2026, 9, 14, 8, 15, 0, tzinfo=timezone.utc),
        )

    def test_bank_transfer_pending_verification_to_verified_gl_gate(self) -> None:
        # Step 1: Parent uploads BANK_TRANSFER proof -> stays PENDING_VERIFICATION
        push_res = self.ledger.push_edge_batch(
            edge_node_id="parent-portal",
            last_pulled_seq=0,
            events=[
                {
                    "event_id": str(uuid4()),
                    "entity_table": "payment_receipts",
                    "payload": {
                        "receipt_no": "BNK-RCP-2026-0044",
                        "invoice_id": self.invoice_id,
                        "amount": "250000.00",
                        "payment_method": "BANK_TRANSFER",
                        "idempotency_key": str(uuid4()),
                    },
                }
            ],
        )
        rec_id = push_res["results"][0]["receipt_id"]
        self.assertEqual(push_res["results"][0]["verification_status"], "PENDING_VERIFICATION")
        # Gate check: ZERO invoice payment and ZERO GL entries before Bursar verifies
        self.assertEqual(self.ledger.invoices[self.invoice_id]["paid_amount"], Decimal("0.00"))
        self.assertEqual(len(self.ledger.journal_entries), 0)

        # Step 2: Bursar approves BANK_TRANSFER -> settles invoice & posts Dr 1102 / Cr 1200
        verify_res = self.ledger.verify_bank_transfer_receipt(rec_id, "APPROVE")
        self.assertEqual(verify_res["verification_status"], "VERIFIED")
        self.assertTrue(verify_res["gl_posted"])
        self.assertEqual(self.ledger.invoices[self.invoice_id]["status"], "PAID")
        self.assertEqual(len(self.ledger.journal_entries), 1)
        je = self.ledger.journal_entries[0]
        self.assertEqual(je["lines"][0]["account_code"], "1102")
        self.assertEqual(je["lines"][0]["debit"], Decimal("250000.00"))
        self.assertEqual(je["lines"][1]["account_code"], "1200")
        self.assertEqual(je["lines"][1]["credit"], Decimal("250000.00"))


if __name__ == "__main__":
    unittest.main()
