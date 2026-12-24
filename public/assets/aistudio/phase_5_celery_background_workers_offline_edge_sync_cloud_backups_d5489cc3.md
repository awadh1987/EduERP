# Phase 5: Celery Background Workers, Offline Edge Sync & Cloud Backups

## Objective
Implement asynchronous background job processing (Celery + Redis), the bi-directional **Campus Edge-to-Cloud Offline Sync** endpoint with deterministic conflict resolution, and off-site S3/R2 backup mirroring hooks.

## Target Files in Monorepo
- `backend/app/worker.py`
- `backend/app/modules/sync/cloud_sync_router.py`
- `backend/app/modules/sync/edge_agent.py`
- `backend/offsite_s3_r2_sync.py` (note: fix typo from `offisite_s3_r2_sync.py` in placement map)

## 1. Celery Worker Tasks (`backend/app/worker.py`)
- **`worker.process_notification_outbox`**: Reads pending/failed rows from `notification_outbox` using `FOR UPDATE SKIP LOCKED`, dispatches via the tenant's active `communication_channels` provider (WhatsApp, local HTTP SMS, SMTP Email, FCM Push), and tracks `attempts` / `last_error`.
- **`worker.generate_batch_report_cards`**: Queues bulk WeasyPrint PDF report card generation jobs per tenant and term.
- **`worker.mirror_backup_to_s3_r2`**: Mirrors encrypted tenant PostgreSQL backups to S3/Cloudflare R2 via `boto3` / `offsite_s3_r2_sync.py`.

## 2. Cloud Offline Sync Router (`backend/app/modules/sync/cloud_sync_router.py`)
- `POST /api/v1/sync/push`
  - **Idempotency:** Checks `processed_sync_events` by `event_id` (UUIDv7); duplicate replays return `DUPLICATE_IGNORED` (`200 OK`) without duplicating ledger entries.
  - **Deterministic Conflict Resolution:**
    1. *Financial Ledger & Receipts (`payment_receipts`):* **Append-only** (never overwritten; updates invoice balance atomically).
    2. *Attendance (`student_attendance`):* **Latest timestamp wins** (`GREATEST(check_in_time, ...)`).
    3. *Inventory (`inventory_items`):* **Delta-based** (`stock_qty + stock_delta`), clamped at `0`.
    4. *Other Entities:* Audited in `audit_logs` for traceability.
  - **Delta Pull Response:** Returns `server_events` from `outbox_events` where `version_seq > last_pulled_seq` and `origin_node_id <> edge_node_id`, along with `max_server_seq`.

## Verification Checklist
- [ ] Re-sending the same `event_id` to `POST /api/v1/sync/push` returns `DUPLICATE_IGNORED`.
- [ ] Offline receipts use unique edge node prefixes (e.g., `EDGE1-RCP-...`) with zero collisions.
- [ ] Celery worker connects to Redis broker and processes `notification_outbox` retries safely.