# System Architecture & Deployment Blueprint

## 1. High-Level Architecture: Control Plane + Isolated Tenant Data Planes

To satisfy commercial multi-school SaaS requirements alongside strict **Database-per-School isolation** and **Self-Hosted / Offline-Sync** flexibility, the platform is split into two distinct architectural planes:

```
+-----------------------------------------------------------------------------------+
|                              CLIENT APPLICATIONS                                  |
|  [Admin/Teacher Web SPA (RTL/LTR)]   [Parent/Student Mobile App]   [Edge Kiosk]   |
+-----------------------------------------+-----------------------------------------+
                                          | HTTPS / WSS (Tenant Subdomain / Header)
                                          v
+-----------------------------------------------------------------------------------+
|                         API GATEWAY & TENANT ROUTER (FastAPI)                     |
|  - Resolves Tenant (Host header / JWT claim) -> Fetches Encrypted DB DSN          |
|  - Rate Limiting, JWT Auth, Locale Negotiation (ar/en), Request Tracing           |
+--------------------+--------------------------------------------+-----------------+
                     |                                            |
                     v                                            v
+-----------------------------------------+    +------------------------------------+
|        CONTROL PLANE (Central DB)       |    |    TENANT CONNECTION POOL MANAGER   |
|  - PostgreSQL: `erp_control_plane`      |    |  - Dynamic SQLAlchemy Async Engines |
|  - Tenants Registry & Encrypted DSNs    |    |  - LRU Cache + PgBouncer Pooling    |
|  - SaaS Subscriptions & Feature Flags   |    +--------+-----------------+---------+
|  - Global User Directory (SSO/Lookup)   |             |                 |
|  - Public School District Rollup Config |             v                 v
+-----------------------------------------+    +----------------+  +----------------+
                                               | School A DB    |  | School B DB    |
                                               | (PostgreSQL)   |  | (PostgreSQL)   |
                                               | - SIS, LMS     |  | - SIS, LMS     |
                                               | - GL, HR, Inv  |  | - GL, HR, Inv  |
                                               +----------------+  +----------------+
                                                        ^
                                                        | Bi-Directional Sync Engine
                                                        | (Event Log / Outbox)
                                               +--------+---------------------------+
                                               | LOCAL CAMPUS EDGE NODE (Offline)   |
                                               | - Dockerized FastAPI + Local PG    |
                                               | - Runs on Campus Server / Mini-PC  |
                                               +------------------------------------+
```

---

## 2. Recommended Python Technology Stack

| Layer | Technology Choice | Justification |
| :--- | :--- | :--- |
| **Backend Framework** | **Python 3.12+ & FastAPI** | High-performance async I/O, native OpenAPI schema generation (ideal for AI-assisted frontend/mobile codegen), strict Pydantic v2 validation. |
| **ORM & Migrations** | **SQLAlchemy 2.0 (Async) + Alembic** | Full support for dynamic engine routing per request and programmatic multi-DB Alembic migration runners. |
| **Primary Database** | **PostgreSQL 16+** | ACID compliance for double-entry accounting, JSONB for dynamic forms/grading rubrics, partitioning for attendance/audit logs. |
| **Connection Pooling** | **PgBouncer** (Transaction Mode) | Essential when managing hundreds of isolated PostgreSQL databases so memory usage stays bounded. |
| **Background Workers** | **Celery + Redis** (or **Taskiq**) | Bulk invoice generation, PDF report cards, SMS/WhatsApp dispatch, payroll runs, and offline sync workers. |
| **PDF & Report Engine** | **WeasyPrint** (HTML/CSS -> PDF) | Native CSS support for Arabic RTL shaping (`direction: rtl`), custom fonts, tables, and QR barcodes. |
| **Frontend Web App** | **Next.js (React) + TypeScript + Tailwind CSS** | Logical CSS properties (`ms-*`, `me-*`, `ps-*`, `pe-*`) for effortless Arabic RTL / English LTR mirroring. |
| **Mobile Apps** | **Flutter** (iOS, Android, PWA) | Single codebase, strong offline SQLite (`Drift`) support, native RTL layout engine, QR/barcode scanner plugins. |

---

## 3. Database-per-Tenant Routing & Lifecycle

### 3.1 Request Resolution Flow
1. User logs in via `https://{school_slug}.erpdomain.com` or mobile app (selecting school code).
2. **Tenant Middleware** extracts `{school_slug}` (or `X-Tenant-ID` / JWT `tid` claim).
3. Middleware checks **Redis Cache** (`tenant:meta:{slug}`) -> falls back to `erp_control_plane` DB.
4. Retrieves tenant status (`ACTIVE`, `SUSPENDED`, `PROVISIONING`), enabled modules (`lms`, `transport`, `public_school_mode`), and encrypted PostgreSQL connection string (`db_uri_encrypted`).
5. **Dynamic Session Factory** binds an `AsyncSession` to that specific school's PostgreSQL engine via PgBouncer for the duration of the HTTP request.

### 3.2 Automated Tenant Provisioning Pipeline
When a new school signs up (or is onboarded):
1. Control plane inserts a record into `tenants` with status `PROVISIONING`.
2. Background worker executes `CREATE DATABASE tenant_school_{uuid};` on the target PostgreSQL cluster (supports sharding across multiple DB servers as customer count grows).
3. Worker runs `alembic -x tenant_db_url=... upgrade head` to build all schema tables.
4. Seeds default lookup data: Chart of Accounts (Arabic/English), default RBAC roles, grading scales, and initial Admin user.
5. Updates tenant status to `ACTIVE` and sends onboarding credentials.

### 3.3 Fleet Schema Migrations
- A dedicated CLI script (`python manage.py migrate-all-tenants`) iterates through all `ACTIVE` tenants in batches (e.g., 10 concurrent workers), applies `alembic upgrade head`, logs version hashes in `control_plane.tenant_migrations`, and alerts on failure without blocking other schools.

---

## 4. Deployment Topologies (Cloud, Self-Hosted & Hybrid Offline)

### Mode A: Multi-Tenant Cloud SaaS
- Hosted on Linux VPS / Kubernetes / Docker Swarm.
- Single application cluster serves all schools; PgBouncer routes connections to isolated PostgreSQL databases.

### Mode B: Fully Self-Hosted (On-Premises)
- Designed for universities, large private groups, or government ministries requiring air-gapped hosting.
- Packaged as a single **Docker Compose** bundle (`api`, `worker`, `redis`, `postgres`, `pgbouncer`, `nginx`, `frontend`) with an offline license key signed by the Control Plane's public key.

### Mode C: Hybrid Cloud + Local Campus Edge (Offline Sync)
For schools with unreliable internet:
1. A lightweight **Campus Edge Server** (Ubuntu Mini-PC/Server) runs a local instance of the FastAPI app + local PostgreSQL database.
2. **Client PWA / Mobile Apps** on campus LAN auto-switch to `http://edge.school.local` when WAN internet drops.
3. **Sync Architecture (Transactional Outbox + Vector Clocks/Timestamps):**
   - Every mutable table includes `sync_id (UUIDv7)`, `origin_node_id`, `updated_at`, and `version_seq`.
   - Local changes write to an `outbox_events` table.
   - When internet is available, the **Edge Sync Agent** pushes batched encrypted events to the Cloud Tenant DB and pulls cloud-originated events (e.g., online parent portal payments).
   - **Conflict Resolution Rules:**
     - *Financial Ledger & Receipts:* Append-only (never overwritten; conflicting edits create reversing journal entries).
     - *Attendance:* Union/Latest timestamp wins with audit trail.
     - *Inventory Stock:* Delta-based adjustments (`stock_delta`) rather than absolute overwrites.

---

## 5. Integrations & External Adapters
- **Messaging Gateway:** Unified `NotificationProvider` interface supporting WhatsApp Business API, Twilio/local SMS aggregators, SMTP Email, and Firebase Cloud Messaging (FCM).
- **Payment Gateways:** Pluggable `PaymentAdapter` interface (`create_checkout`, `verify_webhook`, `refund`) + manual `BankTransferSlip` verification workflow for cash-heavy markets.
- **Hardware Hooks:** REST/MQTT ingestion endpoints for biometric fingerprint/face terminals and RFID bus/gate readers.
