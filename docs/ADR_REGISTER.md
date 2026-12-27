# Architecture Decision Records (ADR Register) — `school-erp-saas`

* **Baseline Reference:** `school_erp_master_enterprise_specification.md` (Master Baseline v2.0)
* **Governance Rule:** Per Section 0 of the Master Enterprise Specification, foundational architectural, persistence, financial, security, and offline-sync decisions are formally recorded here and traced directly to verified implementation artifacts and automated contract tests.
* **Status:** Active & Verified (Phase A2/B1 Baseline — 51 backend tests & 50 frontend TypeScript unit tests passing)

---

## Index

| ADR ID | Decision Title | Status | Master Spec Alignment |
| :--- | :--- | :---: | :--- |
| **ADR-001** | Database-per-Tenant Isolation via PgBouncer (Transaction Mode) | Accepted & Verified | `PRD-002`, `PLT`, Section 8 |
| **ADR-002** | FastAPI + SQLAlchemy 2.0 Async Modular Monolith API | Accepted & Verified | `PRD-001`, `IDN`, Section 1 (Out of Scope v1) |
| **ADR-003** | WeasyPrint Bilingual RTL/LTR PDF Rendering with Arabic Shaping & Safe URL Fetcher | Accepted & Verified | `PRD-003`, `ACD`, `FIN` |
| **ADR-004** | Hybrid Campus Edge Offline-First Outbox Sync with `processed_sync_events` | Accepted & Verified | `SYN`, `BR-007`, Section 11 |
| **ADR-005** | Hierarchical GFS AES-256 Encrypted Backups with SHA-256 & Off-Site S3/R2 Mirroring | Accepted & Verified | `BKP`, Section 12 |
| **ADR-006** | Non-Root Containerization (`appuser`) & Nginx `/media/` Security Hardening | Accepted & Verified | Section 12, Section 15 |
| **ADR-007** | Dual-Currency FX Snapshot Locking (`YER`/`USD`) & `NUMERIC`/`Decimal` Precision | Accepted & Verified | `PRD-004`, `BR-002`, `BR-004`, `FIN` |
| **ADR-008** | Deferred PostgreSQL-Level Double-Entry GL Balance & Immutability Triggers | Accepted & Verified | `PRD-004`, `BR-003`, `BR-008`, `GOV` |

---

## ADR-001: Database-per-Tenant Isolation via PgBouncer (Transaction Mode)

* **Status:** Accepted & Verified
* **Date:** 2026-12-26
* **Context:** Schools, universities, and government education districts require strict data residency, zero risk of cross-tenant SQL query leakage, independent per-school encrypted backup/restore, and optional external dedicated PostgreSQL hosting—while keeping memory overhead manageable across dozens or hundreds of tenants on a single VPS/cluster.
* **Decision:**
  1. Maintain a lightweight central Control Plane database (`erp_control_plane`) storing `tenants`, encrypted tenant credentials (`db_password_encrypted` via Fernet), `custom_domain`, `branding_config`, `edge_sync_nodes`, `tenant_migrations`, and `platform_audit_logs`.
  2. Provision an isolated PostgreSQL 16 database (`tenant_{slug}`) per school—either on the managed cluster or an external dedicated server (`EXTERNAL_DEDICATED`).
  3. Route managed tenant connections through **PgBouncer in `transaction` pool mode** (`POOL_MODE=transaction`, `MAX_CLIENT_CONN=500`, `DEFAULT_POOL_SIZE=40`, `AUTH_TYPE=scram-sha-256`), and explicitly configure `asyncpg` with `connect_args={"statement_cache_size": 0}` and `prepared_statement_cache_size=0` so prepared statements never collide across pooled connections.
  4. Resolve tenants by `custom_domain` or `slug` from `Host` / `X-Tenant-ID` / JWT `tid` with Redis metadata caching (`tenant:meta:{slug}`), invalidated immediately on status/domain updates.
* **Implementation Artifacts:**
  * `backend/app/core/tenancy.py`
  * `backend/alembic_control/versions/0001_init_control_plane.py`
  * `backend/manage.py` (`provision-tenant`, `migrate-all-tenants`, `verify-isolation`)
  * `deploy/docker-compose.prod.yml` (`postgres`, `pgbouncer`)
* **Consequences & Trade-offs:**
  * *Pros:* Strongest logical/physical tenant boundary; per-school `pg_dump`/`pg_restore` takes seconds without filtering shared tables; supports Bring-Your-Own-Database enterprise institutions.
  * *Cons:* Schema upgrades require orchestrated fleet migrations (`backend/manage.py migrate-all-tenants`), mitigated by tracking per-tenant migration outcomes in `control_plane.tenant_migrations`.
* **Verification:** `backend/tests/test_accounting_remediation.py`, `backend/tests/test_v2_baseline_state_machines_and_sectors.py`, `src/utils/schemaParser.test.ts`, `src/utils/devopsInfraLogic.test.ts`.

---

## ADR-002: FastAPI + SQLAlchemy 2.0 Async Modular Monolith API

* **Status:** Accepted & Verified
* **Date:** 2026-12-26
* **Context:** The platform spans 16 tightly coupled ERP domains (SIS, Academics, Attendance, LMS, Double-Entry Finance, AP/Fixed Assets, HR/Payroll, Transport, Library/Inventory, CMS, Communications, Backups, Edge Sync) that require single-transaction atomicity (`BR-001`) across modules (e.g., enrollment + invoice + GL posting, receipt + invoice + GL posting). Master Baseline v2.0 explicitly puts premature microservice decomposition out of scope for v1.
* **Decision:**
  1. Standardize the backend on **Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2.0 Async (`asyncpg`)**, organized as a domain-segmented modular monolith under `backend/app/modules/*` with shared core policies in `backend/app/core/` (`tenancy.py`, `security.py`, `state_machines.py`, `sector_rules.py`, `grade_matrix.py`).
  2. Enforce explicit parameterized SQL (`sqlalchemy.text()` with bound parameters) for all tenant-plane and control-plane queries, avoiding ORM lazy-loading pitfalls in async transaction-pooled sessions.
  3. Offload asynchronous, retryable, and CPU-bound tasks (omnichannel outbox dispatch, batch WeasyPrint PDF report cards, nightly off-site S3/R2 mirroring) to **Celery + Redis** (`backend/app/worker.py`).
* **Implementation Artifacts:**
  * `backend/app/main.py` (16 registered routers)
  * `backend/app/core/{tenancy,security,state_machines,sector_rules,grade_matrix}.py`
  * `backend/app/worker.py`
* **Consequences & Trade-offs:**
  * *Pros:* Guarantees strict ACID transactions across ERP modules without distributed sagas; fast async I/O; clean OpenAPI schema generation; easy deployment to both Cloud VPS and Campus Edge hardware.
  * *Cons:* Requires disciplined module boundaries and centralized state-machine/sector validators so business rules do not drift across routers—addressed in Phase B1 via `app/core/state_machines.py`, `app/core/sector_rules.py`, and `app/core/grade_matrix.py`.
* **Verification:** All 51 backend tests in `backend/tests/` and `py_compile` verification across all backend modules.

---

## ADR-003: WeasyPrint Bilingual RTL/LTR PDF Rendering with Arabic Font Shaping & SSRF Guard

* **Status:** Accepted & Verified
* **Date:** 2026-12-26
* **Context:** Schools and universities issue official Arabic RTL and English LTR academic report cards, transcripts, and fee payment receipts bearing school logos, official stamps, principal signatures, and QR verification metadata. Legacy PDF generators fail on Arabic contextual glyph shaping, bidi text ordering, or CSS Flexbox/Grid layouts.
* **Decision:**
  1. Use **WeasyPrint** with Jinja2 autoescaped HTML/CSS templates (`report_card_template.html`, `fee_receipt_template.html`) backed by system **Cairo, Pango, HarfBuzz, `fonts-noto-core`, and `fonts-dejavu-core`** installed in `backend/Dockerfile`.
  2. Support instant `dir="rtl"` (`lang="ar"`) and `dir="ltr"` (`lang="en"`) layout rendering plus per-school sanitized hex brand colors (`--brand-primary`, `--brand-secondary`, `--brand-accent`).
  3. Confine PDF external resource loading via `_safe_weasyprint_url_fetcher` and `_resolve_branding_asset_for_pdf` so WeasyPrint can only read local files inside `MEDIA_ROOT` (blocking SSRF, cloud metadata IPs, and directory traversal).
  4. Provide synchronous single-student PDF download endpoints and asynchronous section-wide batch generation via Celery (`generate_batch_report_cards`) storing SHA-256 verified files under `MEDIA_ROOT/{slug}/report_cards/`.
* **Implementation Artifacts:**
  * `backend/Dockerfile`
  * `backend/app/templates/pdf/report_card_template.html`, `backend/app/templates/pdf/fee_receipt_template.html`
  * `backend/app/modules/academics/router.py`, `backend/app/modules/finance/router.py`, `backend/app/worker.py`
* **Consequences & Trade-offs:**
  * *Pros:* Print-grade Arabic RTL typography and deterministic layout parity with web portals; zero headless Chromium memory footprint.
  * *Cons:* Requires native C libraries (`libcairo2`, `libpango-1.0-0`, `libpangocairo-1.0-0`) in the backend container image.
* **Verification:** `src/utils/academicsOpsLogic.test.ts`, `src/utils/workerSyncLogic.test.ts`, `src/utils/devopsInfraLogic.test.ts`.

---

## ADR-004: Hybrid Campus Edge Offline-First Outbox Sync with `processed_sync_events`

* **Status:** Accepted & Verified
* **Date:** 2026-12-26
* **Context:** Public and private campuses in regions with intermittent internet connectivity must continue recording daily attendance, collecting cash receipts, issuing library loans, and logging bus boardings for up to 14 days offline, then reconcile cleanly with the Cloud SaaS database without duplicate ledger postings or lost updates.
* **Decision:**
  1. Run a local Campus Edge stack (`deploy/docker-compose.edge.yml`) with a local PostgreSQL DB and background sync daemon (`backend/edge_agent.py`) pushing batched outbox events to `POST /api/v1/sync/push`.
  2. Authenticate every edge node via `X-Edge-Node-Id` + Bearer sync token verified with constant-time SHA-256 comparison (`hmac.compare_digest`) against `erp_control_plane.edge_sync_nodes`.
  3. Assign collision-free document sequence prefixes per edge node (e.g., `EDGE1-RCP-...`) and enforce strict idempotency via `processed_sync_events(event_id)` plus `payment_receipts(idempotency_key)`.
  4. Restrict sync ingestion to an explicit allowlist of 7 entity handlers with deterministic conflict rules:
     * `payment_receipts`: append-only (`ON CONFLICT DO NOTHING`) + balanced GL posting + invoice state validation (`PARTIALLY_PAID`/`PAID`).
     * `student_attendance` & `exam_results`: monotonic timestamp-guarded Last-Write-Wins (`GREATEST` / server-newer preservation).
     * `inventory_transactions`: relative `stock_delta` with atomic floor clamp (`GREATEST(0, quantity_on_hand + :delta)`).
     * `library_loans`: monotonic progression (`ISSUED -> RETURNED/LOST`).
     * `transport_boarding_logs` & `behavior_logs`: append-only idempotent insert.
  5. Return Cloud `server_events` where `seq_no > last_pulled_seq` and `origin_node_id <> calling_edge_node` (preventing echo loops).
* **Implementation Artifacts:**
  * `backend/app/modules/sync/cloud_sync_router.py`
  * `backend/edge_agent.py`
  * `deploy/docker-compose.edge.yml`
* **Consequences & Trade-offs:**
  * *Pros:* Zero duplicate financial receipts under network drops or batch replays; deterministic conflict resolution; no dynamic SQL table interpolation.
  * *Cons:* Bank-transfer verification (`PENDING_VERIFICATION -> VERIFIED`) remains server-authoritative to prevent unverified funds from prematurely posting to GL.
* **Verification:** `backend/tests/test_edge_sync_chaos.py`, `backend/tests/test_release_contracts.py`, `src/utils/workerSyncLogic.test.ts`, `src/utils/phase9QaReleaseLogic.test.ts`.

---

## ADR-005: Hierarchical GFS AES-256 Encrypted Backups with SHA-256 & Off-Site S3/R2 Mirroring

* **Status:** Accepted & Verified
* **Date:** 2026-12-26
* **Context:** Multi-tenant ERP systems must survive hardware loss, operator error, and ransomware without exposing sensitive student or financial records in plaintext backup files or exhausting VPS disk capacity.
* **Decision:**
  1. Implement `backend/backup_and_recovery_manager.py` using native PostgreSQL `pg_dump` piped into OpenSSL **AES-256-CBC (PBKDF2)** encryption (`*.dump.enc`) paired with an integrity manifest (`*.sha256`), without ever passing DB passwords on CLI flags (environment-based `PGPASSWORD` / `BACKUP_ENCRYPTION_KEY`).
  2. Enforce a **Grandfather-Father-Son (GFS)** retention hierarchy under `/var/backups/school-erp/`:
     * `daily/`: 7 days (automated daily at 02:00 AM via `deploy/setup_backup_cron.sh`)
     * `weekly/`: 4 weeks (Sundays)
     * `monthly/`: 12 months (1st of month)
     * Automated weekly disk cleanup every Sunday at 04:00 AM.
  3. Mirror encrypted `.dump.enc` + `.sha256` bundles off-site to AWS S3, Cloudflare R2, or MinIO via `backend/offsite_s3_r2_sync.py` (with HTTPS/anti-SSRF endpoint validation, bucket name validation, and Celery Beat nightly schedule `03:30 UTC`).
  4. Verify recoverability via staging restore drills (`restore-tenant` / `restore-system`) validating SHA-256 checksums, row-count parity, and balanced Trial Balance (`docs/10_LIVE_RELEASE_CUTOVER_RUNBOOK.md`).
* **Implementation Artifacts:**
  * `backend/backup_and_recovery_manager.py`, `backend/offsite_s3_r2_sync.py`
  * `backend/app/modules/backups/backup_router.py`, `backend/app/worker.py`
  * `deploy/setup_backup_cron.sh`, `docs/10_LIVE_RELEASE_CUTOVER_RUNBOOK.md`
* **Consequences & Trade-offs:**
  * *Pros:* Strong confidentiality at rest even on untrusted object storage; predictable disk ceiling; independent per-school restore capability.
  * *Cons:* Loss of `BACKUP_ENCRYPTION_KEY` renders backups unrecoverable; key escrow in an offline secrets vault is mandatory per the cutover runbook.
* **Verification:** `backend/tests/test_release_contracts.py`, `src/utils/workerSyncLogic.test.ts`, `src/utils/phase9QaReleaseLogic.test.ts`, `src/utils/phase10CutoverLogic.test.ts`.

---

## ADR-006: Non-Root Containerization (`appuser`) & Nginx `/media/` Security Hardening

* **Status:** Accepted & Verified
* **Date:** 2026-12-26
* **Context:** A multi-tenant school platform accepts user-uploaded media (logos, stamps, bank-transfer slips, homework attachments) and runs PDF/DB utilities inside Docker containers. Running containers as `root` or serving `/media/` permissively risks container breakout, stored XSS via uploaded SVG/HTML, or directory enumeration.
* **Decision:**
  1. Run both the FastAPI `api` and Celery `worker` images as a dedicated unprivileged system user (`appuser`, `/usr/sbin/nologin`) in `backend/Dockerfile`, with least-privilege directory ownership (`chmod 750 /var/backups/school-erp`).
  2. Serve `/media/` through `deploy/nginx/default.conf` mounted read-only (`:ro`) with:
     * `autoindex off;` and `try_files $uri =404;`
     * `X-Content-Type-Options "nosniff" always;`
     * `Content-Security-Policy "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox;" always;`
     * Baseline security headers (`Strict-Transport-Security`, `Referrer-Policy`, `Permissions-Policy`, `server_tokens off`).
  3. Keep `PLATFORM_ADMIN_API_KEY` strictly server-side by proxying `/super-admin` mutations through Next.js App Router API routes (`/api/super-admin/*`), never exposing admin keys in browser bundles.
  4. Enforce SSRF/loopback/metadata IP blocking on all outbound communication provider URLs (`WHATSAPP`, `SMS`, `EMAIL`, `PUSH`) and S3/R2 endpoints.
* **Implementation Artifacts:**
  * `backend/Dockerfile`
  * `deploy/nginx/default.conf`, `deploy/docker-compose.prod.yml`
  * `frontend/src/app/api/super-admin/*`
  * `backend/app/modules/communications/communications_service.py`, `backend/app/worker.py`
* **Consequences & Trade-offs:**
  * *Pros:* Significantly narrows blast radius from application or upload vulnerabilities; satisfies enterprise penetration-testing baselines out of the box.
  * *Cons:* Host bind-mounts for `/app/media` and `/var/backups/school-erp` must match `appuser` permissions during VPS provisioning.
* **Verification:** `backend/tests/test_release_contracts.py`, `src/utils/devopsInfraLogic.test.ts`, `src/utils/frontendPortalsLogic.test.ts`, `src/utils/phase9QaReleaseLogic.test.ts`.

---

## ADR-007: Dual-Currency FX Snapshot Locking (`YER`/`USD`) & `NUMERIC`/`Decimal` Precision

* **Status:** Accepted & Verified
* **Date:** 2026-12-26
* **Context:** Institutions operating in multi-currency environments (e.g., Yemeni Rial `YER` functional/base currency alongside `USD` tuition, capitation, or IT vendor quotes) experience currency volatility. Recomputing historical transactions using today's exchange rate corrupts prior Trial Balances, Budget vs. Actual reports, and audited financial statements.
* **Decision:**
  1. Maintain an explicit `fx_rates` table (`base_currency`, `quote_currency`, `rate > 0`, `effective_date`, `locked_at`) seeded with the 2026–2027 locked baseline rate (`530.00 YER/USD`).
  2. Snapshot `currency_code`, `fx_rate_used`, and `base_currency_amount` directly on every financial row (`student_invoices`, `payment_receipts`, `journal_lines`, `budget_lines`) at posting time (`BR-004`).
  3. Perform all currency conversions, Trial Balance aggregations, AR aging buckets, and BvA variance calculations exclusively using Python `Decimal` / PostgreSQL `NUMERIC` (`BR-002`) aggregated on `base_currency_amount` so multi-currency postings never mix raw currency units.
* **Implementation Artifacts:**
  * `backend/alembic_tenant/versions/0003_equity_budget_fx_and_stages.py`
  * `backend/app/modules/finance/gl_service.py` (`resolve_locked_fx_rate`, `compute_base_currency_amount`, `compute_trial_balance`)
  * `backend/app/modules/finance/router.py`, `backend/scripts/import_budget_xlsx.py`
  * `frontend/src/components/dashboard/SchoolAdminDashboard.tsx`, `src/utils/phase8BudgetEquityLogic.ts`
* **Consequences & Trade-offs:**
  * *Pros:* Historical financial statements remain 100% reproducible regardless of future FX movements; eliminates mixed-currency Trial Balance distortion.
  * *Cons:* Realized FX gain/loss adjustments upon cross-currency settlement require explicit settlement posting rather than retroactive rate edits.
* **Verification:** `backend/tests/test_accounting_remediation.py`, `backend/tests/test_release_contracts.py`, `src/utils/phase8BudgetEquityLogic.test.ts`.

---

## ADR-008: Deferred PostgreSQL-Level Double-Entry GL Balance & Immutability Triggers

* **Status:** Accepted & Verified
* **Date:** 2026-12-26
* **Context:** Relying solely on application-layer validation for double-entry accounting (`SUM(debit) == SUM(credit)`), posted journal immutability, Maker-Checker segregation, and audit-log tamper resistance leaves the ledger vulnerable to direct SQL scripts, partial transactions, or future router regressions.
* **Decision:**
  1. Enforce double-entry balance directly in PostgreSQL using a **deferred constraint trigger** (`trg_gl_entry_balanced` — `AFTER INSERT OR UPDATE OR DELETE ON journal_lines DEFERRABLE INITIALLY DEFERRED`) that checks `SUM(debit) = SUM(credit)` and `SUM(base_debit) = SUM(base_credit)` at transaction commit for every `POSTED` journal entry.
  2. Enforce posted ledger immutability via `trg_prevent_posted_je_mutation` (on `journal_entries`) and `trg_prevent_posted_jl_mutation` (on `journal_lines`), permitting corrections solely through explicit reversing journal entries (`reverse_journal_entry`).
  3. Enforce `allow_posting` on `gl_accounts` (preventing direct postings to summary header accounts) and `fiscal_periods` lock checks inside `post_journal_entry`.
  4. Enforce Maker-Checker Segregation of Duties at the DB level (`chk_approval_maker_checker`: `reviewed_by IS NULL OR reviewed_by <> requested_by`) alongside `validate_approval_transition` in Python.
  5. Protect `audit_logs` via `trg_audit_logs_immutable` (blocking `UPDATE`/`DELETE`) and attach automatic row-level audit triggers across `student_invoices`, `payment_receipts`, `journal_entries`, `journal_lines`, `exam_results`, and `approval_requests`, verified continuously by the read-only SRE audit CLI (`backend/scripts/post_cutover_audit.py`).
* **Implementation Artifacts:**
  * `backend/alembic_tenant/versions/0002_cms_comms_and_audit.sql`
  * `backend/alembic_tenant/versions/0004_accounting_remediation_and_subledgers.py`
  * `backend/alembic_tenant/versions/0005_state_machines_and_35_grades.py`
  * `backend/app/modules/finance/gl_service.py`
  * `backend/scripts/post_cutover_audit.py`
* **Consequences & Trade-offs:**
  * *Pros:* Defense-in-depth financial integrity guaranteed at the storage engine boundary regardless of entry path (API, Edge Sync, Celery worker, or administrative SQL).
  * *Cons:* Multi-line journal inserts must execute within a single transaction block (satisfied by `BR-001` and `DEFERRABLE INITIALLY DEFERRED`).
* **Verification:** `backend/tests/test_accounting_remediation.py`, `backend/tests/test_release_contracts.py`, `backend/tests/test_v2_baseline_state_machines_and_sectors.py`, `src/utils/phase10CutoverLogic.test.ts`.
