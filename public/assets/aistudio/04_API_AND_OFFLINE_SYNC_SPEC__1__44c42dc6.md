# API Contract & Offline Sync Specification

## 1. API Design Standards
- **Base URL:** `https://{tenant_slug}.erpdomain.com/api/v1` (or `http://edge.school.local/api/v1` when offline on campus LAN).
- **Authentication:** OAuth2 / JWT Bearer Tokens containing:
  ```json
  {
    "sub": "user-uuid",
    "tid": "tenant-uuid",
    "cid": "campus-uuid",
    "roles": ["ACCOUNTANT"],
    "locale": "ar"
  }
  ```
- **Bilingual Headers:** `Accept-Language: ar` or `en`. Responses return localized fields or dual `*_en` / `*_ar` keys on admin configuration endpoints.
- **Idempotency:** All financial and offline-queued POST endpoints require an `Idempotency-Key` header (UUIDv4) to prevent duplicate invoices, receipts, or sync replays.

---

## 2. Core REST API Endpoints Summary

### Control Plane Endpoints (`/control/v1/...`)
- `POST /control/v1/tenants` — Provision new school + create isolated PostgreSQL DB + run migrations.
- `GET /control/v1/tenants/{slug}/resolve` — Public endpoint for mobile/web apps to discover API base URL, branding, and enabled modules (`public_school_mode`, `lms`, etc.).
- `POST /control/v1/migrations/run-all` — Trigger fleet-wide Alembic schema upgrades across all tenant DBs.

### Tenant Endpoints (`/api/v1/...`)
- **Admissions & SIS:**
  - `POST /admissions/applications` — Public online admission submission (Private & Public zoning modes).
  - `PATCH /admissions/applications/{id}/verify-docs` — Approve/reject uploaded documents.
  - `POST /admissions/applications/{id}/enroll` — Convert applicant to `student` + `student_enrollment` + generate initial fee invoice (or ministry grant allocation).
- **Academics & LMS:**
  - `POST /timetables/generate` — Run clash-free schedule generator for a campus/term.
  - `POST /exams/{exam_id}/marks/bulk` — Batch upload student marks.
  - `GET /students/{id}/report-card?term_id=...&lang=ar` — Render bilingual WeasyPrint PDF report card.
- **Attendance & Behavior:**
  - `POST /attendance/bulk` — Submit daily/period attendance or batch QR scan logs; automatically enqueues SMS/WhatsApp absence alerts.
- **Finance & Accounting:**
  - `POST /finance/invoices/generate-batch` — Generate installment invoices for a grade/campus.
  - `POST /finance/receipts` — Record Cash/Cheque payment or submit Bank Transfer slip; auto-posts balanced double-entry `journal_entries`.
  - `PATCH /finance/receipts/{id}/verify` — Accountant approves bank transfer slip -> updates invoice balance & GL.
  - `POST /finance/webhooks/{gateway}` — Idempotent payment gateway callback.
- **HR, Transport & Inventory:**
  - `POST /hr/payroll/run` — Calculate monthly salaries, allowances, deductions, or export public-school civil-service attendance sheet.
  - `POST /transport/boarding-events` — Log student bus check-in/out via RFID/QR.
  - `POST /inventory/transactions` — Stock-in, student textbook loan (public school), or uniform sale.

---

## 3. Offline-First & Campus Edge Sync Protocol

### 3.1 Edge-to-Cloud Sync Endpoint
`POST /api/v1/sync/push`
```json
{
  "edge_node_id": "campus-01-edge",
  "last_pulled_seq": 10492,
  "events": [
    {
      "event_id": "019405a1-7b2c-7000-8000-000000000001",
      "entity_table": "payment_receipts",
      "entity_id": "88f1c2d0-...",
      "operation": "INSERT",
      "timestamp": "2026-12-24T10:15:00Z",
      "payload": {
        "receipt_no": "EDGE1-RCP-2026-0091",
        "invoice_id": "44a2b1c9-...",
        "amount": "250.00",
        "payment_method": "CASH"
      }
    }
  ]
}
```

### 3.2 Deterministic Offline Guarantees
1. **Sequence Number Prefixes:** Each Edge Node uses a unique prefix (e.g., `EDGE1-INV-...`, `EDGE1-RCP-...`) so offline cashier desks never collide on receipt or invoice numbers.
2. **Idempotent Replay:** `event_id` (UUIDv7) is stored in `processed_sync_events` on the Cloud Tenant DB; re-sending an event due to dropped connection returns `200 OK` without duplicating ledger entries.
3. **Pull Response:** The `/sync/push` response returns `server_events` created in the cloud since `last_pulled_seq` (e.g., online parent portal payments or new online admissions) so the campus edge stays synchronized.
