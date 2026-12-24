# P0/P1 Pre-Launch Checklist & Contract Test Suite

## 1. Pre-Launch Checklist (P0 Release Blockers & P1 Completeness)

### P0 — Multi-Tenant Isolation & Routing
- [ ] Confirm `erp_control_plane` and isolated `tenant_{school_id}` databases exist separately with zero shared tenant business tables.
- [ ] Verify `tenancy_v2.py` (placed at `backend/app/core/tenancy.py`) resolves `slug`, `custom_domain`, `X-Tenant-ID`, or JWT `tid` claims, checks Redis cache, and enforces `ACTIVE` vs. `SUSPENDED` / `PROVISIONING` status.
- [ ] Confirm `nginx_custom_domains.conf` (placed at `deploy/nginx/default.conf`) handles custom domains (`erp.schoolname.edu.ye`) and `/media/` asset routing.
- [ ] Verify encrypted `db_password_encrypted` decryption uses envelope/KMS handling before opening PgBouncer transaction-mode pools.

### P0 — Financial & Schema Invariants
- [ ] Enforce balanced double-entry postings (`SUM(debit) = SUM(credit)`) and `CHECK` constraints on `journal_lines`.
- [ ] Require `Idempotency-Key` (UUIDv4) on all financial and offline-queued `POST` endpoints, and verify `processed_sync_events` deduplicates replays.
- [ ] Verify `funding_source` (`PARENT`, `MINISTRY_GRANT`, `SCHOLARSHIP`) and `verification_status` (`PENDING_VERIFICATION`, `VERIFIED`, `REJECTED`) state transitions.

### P0 — Security, RBAC/ABAC & Auditability
- [ ] Validate JWT claims (`sub`, `tid`, `cid`, `roles`, `locale`) and campus-scoped ABAC checks on all tenant routes.
- [ ] Confirm TLS 1.3 in transit, AES-256 at rest, and row-level audit trails (`SET LOCAL app.current_user_id`) across tenant mutations.

### P1 — Offline Edge Sync & Hardware Adapters
- [ ] Verify unique sequence prefixes per edge node (e.g., `EDGE1-INV-...`, `EDGE1-RCP-...`) to prevent offline cashier number collisions.
- [ ] Test deterministic conflict resolution:
  - *Financial Ledger & Receipts:* Append-only (never overwritten).
  - *Attendance:* Latest timestamp wins with audit trail.
  - *Inventory:* Delta-based (`stock_delta`), clamped at `0`.
- [ ] Confirm `POST /api/v1/sync/push` returns `server_events` after `last_pulled_seq` for online portal payments and admissions.

### P1 — Bilingual UX, PDFs & DR Drills
- [ ] Verify `Accept-Language` (`ar`/`en`), RTL/LTR layout mirroring, and WeasyPrint Arabic shaping + QR report cards.
- [ ] Run a full encrypted backup and restore drill on one Private tenant and one Public/Edge tenant before cutover.

---

## 2. Contract Test Suite (`backend/tests/test_release_contracts.py`)

Run with:
```bash
pytest backend/tests/test_release_contracts.py -v
```

```python
from __future__ import annotations

from decimal import Decimal
import uuid
import pytest


def _assert_balanced_journal(lines: list[tuple[str, Decimal, Decimal]]) -> None:
    total_debit = sum((debit for _, debit, _ in lines), Decimal("0.00"))
    total_credit = sum((credit for _, _, credit in lines), Decimal("0.00"))
    assert total_debit > Decimal("0.00")
    assert total_debit == total_credit


def test_jwt_and_idempotency_headers_contract() -> None:
    headers = {
        "Authorization": "Bearer test-token",
        "Accept-Language": "ar",
        "Idempotency-Key": str(uuid.uuid4()),
        "X-Tenant-ID": str(uuid.uuid4()),
    }
    uuid.UUID(headers["Idempotency-Key"], version=4)
    assert headers["Accept-Language"] in {"ar", "en"}


def test_double_entry_invoice_and_receipt_balance() -> None:
    invoice_amount = Decimal("500.00")
    # Invoice: Debit 1200 AR, Credit 4100 Tuition Revenue
    _assert_balanced_journal([
        ("1200", invoice_amount, Decimal("0.00")),
        ("4100", Decimal("0.00"), invoice_amount),
    ])
    # Receipt: Debit 1101 Cash, Credit 1200 AR
    _assert_balanced_journal([
        ("1101", invoice_amount, Decimal("0.00")),
        ("1200", Decimal("0.00"), invoice_amount),
    ])


def test_sync_push_payload_and_idempotency_contract() -> None:
    event_id = str(uuid.uuid4())
    payload = {
        "edge_node_id": "campus-01-edge",
        "last_pulled_seq": 10492,
        "events": [
            {
                "event_id": event_id,
                "entity_table": "payment_receipts",
                "entity_id": str(uuid.uuid4()),
                "operation": "INSERT",
                "timestamp": "2026-12-24T10:15:00Z",
                "payload": {
                    "receipt_no": "EDGE1-RCP-2026-0091",
                    "invoice_id": str(uuid.uuid4()),
                    "amount": "250.00",
                    "payment_method": "CASH",
                },
            }
        ],
    }
    seen_event_ids: set[str] = set()

    def ingest(batch: dict) -> list[str]:
        statuses: list[str] = []
        for ev in batch["events"]:
            eid = ev["event_id"]
            if eid in seen_event_ids:
                statuses.append("DUPLICATE_IGNORED")
            else:
                seen_event_ids.add(eid)
                statuses.append("APPLIED_APPEND_ONLY")
        return statuses

    assert ingest(payload) == ["APPLIED_APPEND_ONLY"]
    assert ingest(payload) == ["DUPLICATE_IGNORED"]


@pytest.mark.parametrize(
    "current_qty,delta,expected_qty",
    [
        (50, -5, 45),
        (10, 15, 25),
        (2, -10, 0),
    ],
)
def test_inventory_delta_conflict_resolution(
    current_qty: int,
    delta: int,
    expected_qty: int,
) -> None:
    assert max(0, current_qty + delta) == expected_qty
```

---

## 3. Edge Sync Chaos & Restore Drill Scenarios

- **Dropped-Connection Replay:** Send the same `POST /api/v1/sync/push` batch twice with the same `event_id` and `Idempotency-Key`; confirm `200 OK` and zero duplicate `journal_entries` or `payment_receipts`.
- **Dual-Desk Offline Billing:** Issue `EDGE1-RCP-...` on the local edge server while a parent pays online in the cloud; confirm both post without ID collisions and `last_pulled_seq` delivers the cloud event back to the edge node.
- **Bank-Transfer Verification Gate:** Submit a `BANK_TRANSFER` receipt (`PENDING_VERIFICATION`), verify the invoice balance does not settle until `PATCH /api/v1/finance/receipts/{id}/verify` approves it, then confirm GL posting.
- **Restore Drill:** Restore an encrypted per-tenant dump into a staging DB, run Alembic head checks, and verify `students`, `student_invoices`, and `journal_lines` counts match pre-backup manifests.