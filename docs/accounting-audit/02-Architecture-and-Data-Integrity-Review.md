# 02 — Architecture & Database Integrity Review

**Scope:** Multi-tenant PostgreSQL 16 architecture, PgBouncer transaction pooling, Alembic migration chain, SQL DDL constraints, triggers, numeric precision, and runtime query fidelity.

---

## 1. Multi-Tenant & Infrastructure Architecture Assessment

### 1.1 Physical Database-per-Tenant Isolation (`IMPLEMENTED`)
- **Evidence:** `backend/app/core/tenancy.py:55-248`
- **Design:** A dedicated `erp_control_plane` PostgreSQL database stores tenant metadata (`tenants`), encrypted per-tenant credentials (`db_password_encrypted` via Fernet SHA-256 key derivation), and Campus Edge node registrations (`edge_sync_nodes`). Each tenant resolves dynamically via `X-Tenant-Slug`, subdomain, or custom domain (cached 300s in Redis) to its own isolated `AsyncEngine` (`_tenant_engines[tenant.tenant_id]`).
- **Audit Assessment:** Architecturally sound for financial data sovereignty, per-school backup/restore, and regulatory isolation.

### 1.2 `[AUD-CRIT-10]` PgBouncer Transaction Mode Incompatibility (`IMPLEMENTED BUT DEFECTIVE` — `CRITICAL`)
- **Evidence:**
  - `deploy/docker-compose.prod.yml:37`: `POOL_MODE: transaction`
  - `backend/app/core/tenancy.py:25, 72-77, 95-101`:
    ```python
    control_engine: AsyncEngine = create_async_engine(
        settings.CONTROL_DATABASE_URL,  # pgbouncer:6432
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
    )
    ```
    And tenant engine creation (`tenancy.py:95-101`) only sets `connect_args["ssl"] = "require"` when SSL is required.
- **Defect:** `asyncpg` caches server-side prepared statements per physical connection by default (`statement_cache_size=100`). Under PgBouncer `POOL_MODE: transaction`, consecutive transactions on the same client session are routed to different PostgreSQL backend connections, causing intermittent production crashes (`InvalidSQLStatementNameError: prepared statement "__asyncpg_stmt_..." does not exist`) during financial postings.
- **Required Fix:** Pass `connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0}` on both `control_engine` and all tenant engines (or disable asyncpg statement caching explicitly when routing through PgBouncer).

### 1.3 `[AUD-MED-07]` Insecure Default Secrets & Multi-Worker JWT Divergence (`PARTIALLY IMPLEMENTED` — `MEDIUM`)
- **Evidence:**
  - `backend/app/core/tenancy.py:28-29`: Hardcoded defaults `TENANT_DB_ENCRYPTION_KEY = "CHANGE_ME_32_BYTE_SECRET_KEY_HERE!!"` and `PLATFORM_ADMIN_API_KEY = "CHANGE_ME_PLATFORM_SUPER_ADMIN_KEY"`.
  - `backend/app/core/security.py:29-35`: If `JWT_SECRET_KEY` is unset or starts with `CHANGE_ME`, `_RUNTIME_JWT_SECRET` generates a per-process random secret (`secrets.token_urlsafe(48)`). Under multi-worker Uvicorn/Gunicorn, each worker generates a different signing key, causing random `401 Unauthorized` failures instead of failing fast at startup.

---

## 2. PostgreSQL 16 Financial Schema Integrity & Constraints Audit

### 2.1 Monetary Precision (`IMPLEMENTED` in DDL; `IMPLEMENTED BUT DEFECTIVE` in API Serialization — `AUD-MED-03`)
- **Database Layer (Strong):**
  - `journal_lines.debit`, `journal_lines.credit`, `journal_lines.base_currency_amount`: `NUMERIC(14,2) NOT NULL` (`0001:464-465`, `0003:188`)
  - `student_invoices.gross_amount`, `discount_amount`, `net_amount`, `paid_amount`: `NUMERIC(14,2) NOT NULL` (`0001:529-532`)
  - `payment_receipts.amount`, `base_currency_amount`: `NUMERIC(14,2)` (`0001:544`, `0003:208`)
  - `fx_rates.rate`, `fx_rate_used`: `NUMERIC(18,6) NOT NULL CHECK (rate > 0)` (`0003:27, 187, 197, 207`)
- **API Serialization Layer (`AUD-MED-03` — `MEDIUM`):**
  - Every financial response in `gl_service.py` (lines `538-555`, `608-627`, `844-897`), `finance/router.py` (lines `876-884`, `1325-1331`, `2074-2106`), `hr/router.py` (lines `565-567`, `619-637`), and `operations/router.py` (lines `540`, `705`) casts `Decimal` values to IEEE-754 `float(...)` before JSON serialization. For enterprise accounting ledgers exceeding tens of millions of YER (e.g., `39,538,000.00 YER`), exact decimal string serialization (e.g., `"39538000.00"`) is best practice to prevent binary floating-point rounding drift in downstream reconciliations and frontend totals.

### 2.2 `[AUD-CRIT-04]` Missing PostgreSQL Double-Entry Balance & GL Immutability Constraints (`MISSING` — `CRITICAL`)
- **Evidence:** `backend/alembic_tenant/versions/0001_init_tenant_schema.py:444-468, 876-925`
- **What Exists:**
  - Line-level `CHECK (debit >= 0 AND credit >= 0 AND ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)))` on `journal_lines` (`0001:466`).
  - `trg_audit_journal_entries` records changes to `journal_entries` in `audit_logs` (`0001:911-914`).
- **Critical Missing DB-Level Controls:**
  1. **No `CONSTRAINT TRIGGER ... DEFERRABLE INITIALLY DEFERRED` verifying `SUM(debit) = SUM(credit)` per `journal_entry_id` at transaction commit** (plus verifying `SUM(CASE WHEN debit > 0 THEN base_currency_amount ELSE 0 END) = SUM(CASE WHEN credit > 0 THEN base_currency_amount ELSE 0 END)`). Balance enforcement lives purely in Python (`gl_service.py:130-169`).
  2. **No immutability trigger preventing `UPDATE` or `DELETE` on `POSTED` `journal_entries` or their `journal_lines`.** Any DB session or application bug can alter historical amounts, dates, or accounts of a posted journal entry.
  3. **No `ON DELETE RESTRICT` explicitly guarding `journal_lines.journal_entry_id`:** `0001:462` defines `journal_entry_id UUID NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE`! Deleting a `journal_entries` row silently cascades and wipes all `journal_lines`!
  4. **No audit trigger on `journal_lines` at all (`0001:886-925`)**: A malicious or buggy `UPDATE journal_lines SET debit = ...` leaves **zero trace** in `audit_logs`!

### 2.3 `[AUD-CRIT-07]` `journal_entries.reference_type` CHECK Constraint Violation (`IMPLEMENTED BUT DEFECTIVE` — `CRITICAL`)
- **Evidence:**
  - `0001_init_tenant_schema.py:448`:
    ```sql
    reference_type VARCHAR(30) NOT NULL CHECK (reference_type IN ('INVOICE', 'PAYMENT', 'REFUND', 'PAYROLL', 'INVENTORY', 'GRANT', 'MANUAL')),
    ```
  - `backend/app/modules/finance/gl_service.py:30-40`:
    ```python
    ReferenceType = Literal["INVOICE", "PAYMENT", "REFUND", "PAYROLL", "INVENTORY", "GRANT", "MANUAL", "EQUITY", "CUSTODIAN"]
    ```
  - `0003_equity_budget_fx_and_stages.py:1-306`: **Never alters `journal_entries` CHECK constraint.**
- **Impact:** Calling `post_journal_entry(..., reference_type="EQUITY")` or `"CUSTODIAN"` raises PostgreSQL `CheckViolationError`.

---

## 3. Production SQL Schema Drift Matrix (Verified Live Crashes)

Cross-referencing every SQL statement in `backend/app/` and `backend/scripts/` against the actual DDL in `0001_init_tenant_schema.py` and `0003_equity_budget_fx_and_stages.py` revealed **four distinct sets of broken production SQL queries**:

| Finding ID | Source File & Line | Queried Column / Value | Actual PostgreSQL Schema (`0001` / `0003`) | Runtime PostgreSQL Error |
|---|---|---|---|---|
| **AUD-CRIT-05** | `gl_service.py:654, 664-666` (`compute_budget_vs_actual`) | `academic_years.name`, `academic_years.is_active` | `name_en`, `name_ar`, `is_current` (`0001:137-141`) | `UndefinedColumnError` — crashes `GET /api/v1/finance/reports/budget-vs-actual` |
| **AUD-CRIT-05** | `scripts/import_budget_xlsx.py:421-423` | `INSERT INTO academic_years (name, ..., is_active) ON CONFLICT (name)` | `name_en`, `name_ar`, `is_current`, NO unique index on `name` (`0001:135-143`) | `UndefinedColumnError` — crashes live budget/equity/grade import |
| **AUD-CRIT-06** | `finance/router.py:386` (`_enqueue_fee_receipt_notification`) | `g.phone FROM guardians g` | `phone_primary`, `phone_whatsapp` (`0001:185-186`) | `UndefinedColumnError` — crashes every verified receipt & webhook transaction |
| **AUD-CRIT-08** | `sync/cloud_sync_router.py:220-231` (`_apply_payment_receipt`) | `reference_no`, `received_at`; omits `student_id` | `external_reference`, `paid_at`, `student_id UUID NOT NULL` (`0001:543-552`) | `UndefinedColumnError` / `NotNullViolation` — rejects 100% of offline Edge receipts |
| **AUD-CRIT-08** | `sync/cloud_sync_router.py:260` (`_apply_payment_receipt`) | `student_invoices.status = 'PARTIALLY_PAID'` | `CHECK (status IN ('UNPAID', 'PARTIAL', 'PAID', 'CANCELLED'))` (`0001:534`) | `CheckViolationError` — rejects partial Edge payments |
| **AUD-CRIT-08** | `sync/cloud_sync_router.py:610-644` (`_apply_inventory_transaction`) | `inventory_transactions(quantity, student_id, performed_by)`; `inventory_items.stock_qty`, `updated_at` | `inventory_transactions(campus_id NOT NULL, stock_delta NOT NULL, reference_student_id, created_by)`; `inventory_items.quantity_on_hand` (no `updated_at`) (`0001:645-687`) | `UndefinedColumnError` — rejects 100% of offline Edge store/inventory sync events |

---

## 4. Alembic Migration Chain & Hygiene Audit

| File under `backend/alembic_tenant/versions/` | Revision ID | Down Revision | Audit Finding |
|---|---|---|---|
| `0001_init_tenant_schema.py` | `0001_init_tenant_schema` | `None` | Creates 43+ core tables, indexes, triggers, and notification templates. Contains consolidated CMS/Comms/Audit DDL. |
| `0002_cms_comms_and_audit.sql` | *(None — raw `.sql` file)* | *(Not in Alembic graph)* | **`[AUD-LOW-01]`** Orphan raw SQL script left in `versions/`. Not executed by Alembic; its tables duplicate `0001`. Should be archived outside `versions/` to avoid operator confusion. |
| `0003_equity_budget_fx_and_stages.py` | `0003_equity_budget_fx_and_stages` | `0001_init_tenant_schema` | Adds `fx_rates`, `budget_lines`, `shareholders_equity`, `custodian_clearing_entries`, stage columns on `programs_or_grades`/`sections`, and FX snapshot columns on `journal_lines`, `student_invoices`, `payment_receipts`. **Omitted** updating `journal_entries.reference_type` CHECK and **omitted** `'REVENUE'` in `budget_lines.cost_class` CHECK (`0003:53`). |

---

## 5. Additional Database Integrity Observations

1. **Foreign Key & Uniqueness Strengths:**
   - `payment_receipts.idempotency_key` (`UNIQUE`, `0001:550`) and `payment_receipts.receipt_no` (`UNIQUE`, `0001:541`) prevent duplicate receipts at the DB level.
   - `processed_sync_events.event_id` (`PRIMARY KEY`, `0001:724`) enforces sync idempotency.
   - `gl_accounts.code` (`UNIQUE`, `0001:433`) and `journal_lines.account_id REFERENCES gl_accounts(id)` (`0001:463`) protect CoA referential integrity.
   - `payroll_runs UNIQUE (campus_id, period_month)` (`0001:594`) prevents duplicate monthly payroll runs per campus.
2. **Missing Database Constraints:**
   - `student_invoices`: No `CHECK (paid_amount >= 0 AND paid_amount <= net_amount)` constraint (`0001:529-534`).
   - `student_invoices`: No `CHECK (net_amount = gross_amount - discount_amount)` constraint.
   - `approval_requests`: No `CHECK (requested_by <> reviewed_by)` Maker-Checker constraint (`0001:853-866`).
   - `shareholders_equity`: No trigger or constraint asserting `SUM(ownership_pct) <= 100.000` for active partners (`0003:95-118`).
   - `custodian_clearing_entries`: No `CHECK (settled_amount <= capital_amount)` constraint (`0003:127-153`).
   - `inventory_items`: Missing `unit_cost NUMERIC(14,2)` column for IAS 2 inventory valuation (`0001:645-658`).
