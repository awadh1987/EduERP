# 09 — ERP Module Integration & End-to-End UI Traceability Audit (Domain P)

**Domain Audited:** Domain P — End-to-End Accounting Trace (`Frontend UI -> FastAPI Routers -> Domain Services -> PostgreSQL 16`) across HR/Payroll, Operations (Transport, Library, Inventory), SIS/Admissions, and Bilingual Portals (`frontend/` & `src/`).

---

## 1. Cross-Module ERP Accounting Integration Audit

### 1.1 HR & Payroll Integration (`backend/app/modules/hr/router.py`)
- **Implemented Flow:** Staff profiles (`POST/GET /api/v1/hr/staff`) -> Bulk attendance (`POST /api/v1/hr/attendance/bulk`) -> Leaves (`POST /api/v1/hr/leaves`, `PATCH .../decision`) -> Monthly payroll generator (`POST /api/v1/hr/payroll/runs/generate`) -> Salary slips (`GET .../slips`) -> GL posting (`POST .../post-gl`) -> Public ministry export (`POST .../export-ministry`).
- **Verified Accounting & Control Defects:**
  1. **`[AUD-CRIT-01]` GL `2200` Misposting:** `post_payroll_run_to_gl()` (`hr/router.py:685-693`) posts `DR 5200 / CR 2200` (Taxes & Zakat Payable) instead of `2150 Salaries Payable`.
  2. **`[AUD-HIGH-06]` Net-Only Posting Violates Gross-to-Net Accrual Accounting:** `hr/router.py:678-693` passes only `run["total_net"]` to `post_payroll_journal()`. `total_gross` and `total_deductions` are ignored in the GL! If an employee has gross `500,000 YER`, tax/social-security deductions `50,000 YER`, and net `450,000 YER`, the GL understates salary expense by `50,000 YER` and records `0` statutory withholding liability.
  3. **`[AUD-HIGH-06]` Missing Payroll Disbursement / Settlement Endpoint:** When `post_payroll_run_to_gl` runs with `disburse_immediately=False`, `payroll_runs.status` becomes `'APPROVED'` and `journal_entry_id` is set (`hr/router.py:695-709`). There is **no** `POST /api/v1/hr/payroll/runs/{run_id}/disburse` endpoint to record bank payment (`DR 2150 Salaries Payable / CR 1102 Bank`) and transition status to `'PAID'`.
  4. **Wage Account Segmentation Gap:** `import_budget_xlsx.py:279-285` budgets payroll across three separate GL accounts (`5200` Academic/Admin, `5110` Bus Drivers, `5120` Daily Laborers), yet `post_payroll_journal()` posts 100% of all staff salaries to `5200` regardless of designation or cost center.
  5. **No Multi-Currency Payroll Support:** `staff_profiles` and `payroll_runs` have no `currency_code` / `fx_rate_used` columns (international teachers paid in USD cannot be cleanly accounted for).

### 1.2 Operations Integration — Transport, Library & Store Inventory (`backend/app/modules/operations/router.py`)
- **Inventory & School Store (`operations/router.py:492-707`):**
  1. **`[AUD-HIGH-09]` Missing COGS & Stock-In GL Postings (IAS 2):** `record_inventory_transaction()` posts `DR Cash/AR / CR 4300` on `STUDENT_SALE` (`lines 685-695`), but **never** posts COGS (`DR 5050 / CR 1300`), **never** posts `STOCK_IN` (`DR 1300 / CR 2010 AP or 1102 Bank`), and **never** posts shrinkage/damage write-offs (`DR Expense / CR 1300`). Furthermore, `inventory_items` has only `unit_price` (retail selling price) and **no `unit_cost`** column.
  2. **`[AUD-MED-05]` Inventory `ADJUSTMENT` One-Way Bug:** Line `637` computes `delta = payload.quantity if payload.tx_type == "STOCK_IN" else -payload.quantity`, making positive cycle-count adjustments impossible!
- **Library Circulation & Fines (`operations/router.py:350-486`):**
  - **`[AUD-MED-04]` Disconnected Fines:** `return_library_loan()` (`lines 451-486`) calculates `fine_amount` and saves it to `library_loans`, but **never generates a student invoice, AR charge, or GL entry**—leaving fines uncollectible in the accounting system.
- **Student Transport (`operations/router.py:102-345`):**
  - **`[AUD-MED-04]` Disconnected Transport Billing:** `assign_student_to_bus_route()` (`lines 204-291`) enforces bus seat capacity (`FOR UPDATE`), but **never links to transport fee schedules or generates transport fee invoices**.

### 1.3 SIS & Admissions Integration (`backend/app/modules/sis/router.py`)
- Admissions approval enrolls students into `students` and `enrollments`, creating the master records consumed by `POST /api/v1/finance/invoices/generate-batch`. However, there is no automatic admission/registration fee invoice trigger on enrollment or withdrawal refund calculation on transfer/exit.

---

## 2. End-to-End UI -> API -> Service -> DB Traceability Matrix

| User Workflow | Frontend Component & Line | Backend Endpoint Called | Service & DB Target | End-to-End Verdict |
|---|---|---|---|---|
| **Parent Submits Bank Transfer + Slip** | `frontend/src/components/portal/ParentStudentPortal.tsx:128-180` | `POST /api/v1/finance/receipts` then `POST .../proof` | `finance/router.py:1138`, `1337` -> `payment_receipts` | **BROKEN (`AUD-HIGH-15`):** 4 simultaneous failures — (1) `PARENT` lacks `finance.receipts.write` (`403`), (2) sends `reference_no` instead of `external_reference`, (3) puts `idempotency_key` in JSON body instead of `Idempotency-Key` UUIDv4 header, (4) `catch {}` swallows failure and shows fake green success! |
| **Accountant Verifies Bank Receipt** | `frontend/src/components/dashboard/SchoolAdminDashboard.tsx:236-258` | `PATCH /api/v1/finance/receipts/{id}/verify` | `finance/router.py:1505` -> `payment_receipts`, `student_invoices`, `journal_entries` | **BROKEN (`AUD-HIGH-15`, `AUD-CRIT-06`, `AUD-CRIT-09`, `AUD-HIGH-02`):** UI sends `{ decision: "VERIFIED" \| "REJECTED" }`, backend expects `"APPROVE" \| "REJECT"` (`422` swallowed by `catch {}`); on backend, campus-scoped accountant gets `403` (`AUD-CRIT-09`), verified receipt drops FX (`AUD-HIGH-02`), and crashes on `guardians.phone` (`AUD-CRIT-06`). |
| **Budget vs. Actual Dashboard** | `SchoolAdminDashboard.tsx:54-63, 782-923` | **NONE** (hardcoded `BUDGET_VS_ACTUAL_LINES` array) | `GET /api/v1/finance/reports/budget-vs-actual` -> `gl_service.py:640` | **DISCONNECTED & BROKEN (`AUD-HIGH-15`, `AUD-CRIT-05`):** UI never calls the API (and displays raw endpoint text at lines `816-817`, `AUD-LOW-03`); backend endpoint crashes on `academic_years.name`. |
| **Shareholders Equity & Custodian Clearing** | `SchoolAdminDashboard.tsx:65-73, 177-222, 925-1040` | **NONE** (hardcoded `SHAREHOLDERS_SEED` & local `useState`) | `GET /api/v1/finance/equity` (read-only); **no settle endpoint** | **DISCONNECTED & INCOMPLETE (`AUD-HIGH-13`, `AUD-HIGH-15`):** "Remit to GL 1101" button mutates local React state only; zero backend settlement endpoint exists; `reference_type='CUSTODIAN'` blocked by DB CHECK (`AUD-CRIT-07`). |
| **Trial Balance & Income Statement** | **NO UI SCREEN** in `SchoolAdminDashboard.tsx` | `GET /api/v1/finance/reports/trial-balance`, `.../income-statement` | `gl_service.py:482, 563` | **NO UI + BROKEN BACKEND (`AUD-CRIT-02`, `AUD-CRIT-03`):** Finance directors have no UI to view Trial Balance or P&L, and backend queries have `LEFT JOIN` & currency-mixing defects. |
| **HR Payroll, Transport, Library/Store** | `SchoolAdminDashboard.tsx:1119-1154` | **Placeholder summary cards only** (zero interactive forms/tables in Next.js app) | `hr/router.py`, `operations/router.py` | **STUB UI (`AUD-LOW-03`):** Next.js `SchoolAdminDashboard.tsx` renders static placeholder cards displaying `/api/v1/{activeModule}` (`line 1150`) instead of real HR/Payroll/Operations UI. *(Note: the AI Studio preview shell under `src/components/erp/SchoolAdminWorkspace.tsx` provides interactive mock-state views for demo purposes, also disconnected from live backend APIs.)* |
| **Bilingual Fee Receipt PDF Download** | `finance/router.py:1791-1968` (no direct button wired in `ParentStudentPortal` or `SchoolAdminDashboard`) | `GET /api/v1/finance/receipts/{id}/pdf?lang=ar\|en` | WeasyPrint `fee_receipt_template.html` | **PARTIALLY WIRED (`AUD-MED-06`):** Backend renders PDF cleanly with school branding/stamp, but hardcodes `tenant.currency_code` and lacks download link in UI portals. |

---

## 3. Automated Testing & Verification Audit (Category 12 — Weighted Score: `22 / 100`, Weight `5% = 1.10 pts`)

### `[AUD-CRIT-13]` Systemic Test Suite Blind Spot (`CRITICAL`)
Forensic inspection of `backend/tests/test_release_contracts.py` (693 lines) and `backend/tests/test_edge_sync_chaos.py` (454 lines) proves why **all 10 live SQL, RBAC, and sync bugs escaped CI**:

1. **Zero Real PostgreSQL 16 Execution:** Neither test file connects to PostgreSQL, executes Alembic migrations, or runs any SQL query against real tenant tables.
2. **AST Extraction Instead of App Imports (`test_release_contracts.py:61-165`):** Uses `ast.parse` + `exec()` to isolate helper functions (`validate_balanced_lines`, `compute_base_currency_amount`, `verify_webhook_hmac_and_timestamp`, `assert_campus_access`), bypassing FastAPI dependency injection, Pydantic validation, and SQLAlchemy sessions.
3. **Mock Tests Re-Implement Math Inline (`test_release_contracts.py:495-615`):** `test_budget_vs_actual_opex_capex_and_fx_report_contract` and `test_equity_and_custodian_clearing_query_contract` **never import or call `compute_budget_vs_actual()` or `get_shareholders_and_custodian_equity()`**—they execute hardcoded `mock_db.execute("SELECT ...")` strings and test 20 lines of inline Python loops written inside the test itself!
4. **Source-String Assertion Locks In a Broken Column Name (`test_release_contracts.py:622`):** Asserts `self.assertIn("GREATEST(0, stock_qty + :delta)", sync_src)`—actively enforcing the **wrong** column name (`stock_qty` instead of `quantity_on_hand`)!
5. **Detached Edge-Sync Simulator (`test_edge_sync_chaos.py:29-257`):** Never imports `cloud_sync_router.py` or `edge_agent.py`; tests a standalone 228-line Python `InMemoryTenantLedger` class that uses `'PARTIAL'` (hiding the real `'PARTIALLY_PAID'` bug in `cloud_sync_router.py:260`!).
6. **`[AUD-LOW-02]` Global-Only GL Parity Check in `post_cutover_audit.py:409-415`:** Checks global `SUM(debit) == SUM(credit)` across all `journal_lines` (including `DRAFT`/`REVERSED` and mixed currencies) rather than per-entry `POSTED` base-currency balance parity.
