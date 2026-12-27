# 11 — Phased Remediation Roadmap & Objective Go-Live Gates

**Objective:** Lift `school-erp-saas` from **40.29 / 100 (`HOLD GO-LIVE`)** to **>= 85.00 / 100 (`CLEARED FOR LIVE FINANCIAL PRODUCTION`)** with **zero `CRITICAL` findings** through three structured engineering sprints.

---

## Phase P0 — Pre-Go-Live Financial & Integrity Blockers (Mandatory Before Any Live Tenant Billing)
*Target Score Lift: `40.29 -> ~72.00` | Eliminates ALL 10 runtime SQL/GL/RBAC/Sync crashes & DB integrity holes.*

1. **Migration `0004_accounting_integrity_hardening.py` (PostgreSQL 16):**
   - Split GL liabilities: add `2150` (`Salaries & Wages Payable`), `2010` (`Accounts Payable — Trade`), `1590` (`Accumulated Depreciation`), `5500` (`Depreciation Expense`), `5050` (`COGS`), `4190` (`Scholarships & Discounts — Contra Revenue`), `4400`/`5450` (`FX Gain/Loss`), plus `allow_posting BOOLEAN NOT NULL DEFAULT TRUE` on `gl_accounts` (`FALSE` on header codes `1000–5000`).
   - Add **`CONSTRAINT TRIGGER trg_gl_entry_balanced AFTER INSERT OR UPDATE OR DELETE ON journal_lines DEFERRABLE INITIALLY DEFERRED`** verifying `SUM(debit) = SUM(credit)` AND `SUM(base_debit) = SUM(base_credit)` per `journal_entry_id`.
   - Add **`BEFORE UPDATE OR DELETE` immutability triggers** blocking mutations on `POSTED` `journal_entries` and their `journal_lines`, and change `journal_lines.journal_entry_id` FK from `ON DELETE CASCADE` to `ON DELETE RESTRICT`.
   - Alter `journal_entries.reference_type` CHECK to include `'EQUITY'`, `'CUSTODIAN'`, `'AP_BILL'`, `'AP_PAYMENT'`, `'DEPRECIATION'`, `'CLOSING'`, `'FX_REVAL'`, `'REVERSAL'`, and add `reversed_entry_id UUID REFERENCES journal_entries(id)`.
   - Alter `budget_lines.cost_class` CHECK to `IN ('REVENUE', 'OPEX', 'CAPEX')`.
   - Add `CHECK (reviewed_by IS NULL OR requested_by <> reviewed_by)` on `approval_requests`; add `CHECK (paid_amount >= 0 AND paid_amount <= net_amount)` on `student_invoices`; add `CHECK (settled_amount <= capital_amount)` on `custodian_clearing_entries`.
   - Attach `record_row_audit_event()` triggers to `journal_lines`, `gl_accounts`, `payroll_runs`, `payroll_items`, `staff_profiles`, `fee_structures`, `student_scholarships`, `inventory_transactions`, `fx_rates`, `budget_lines`, `shareholders_equity`, and `custodian_clearing_entries`.
   - Add `fiscal_periods` table (`id`, `academic_year_id`, `period_code`, `start_date`, `end_date`, `status CHECK IN ('OPEN','SOFT_CLOSED','LOCKED')`, `closed_by`, `closed_at`).
   - Archive orphan `0002_cms_comms_and_audit.sql` outside `alembic_tenant/versions/`.

2. **Fix Core Backend Defects (`gl_service.py`, `finance/router.py`, `security.py`, `tenancy.py`, `cloud_sync_router.py`, `edge_agent.py`, `import_budget_xlsx.py`):**
   - `AUD-CRIT-01`: Set `ACCOUNT_SALARIES_PAYABLE = "2150"` in `gl_service.py`.
   - `AUD-CRIT-02` & `AUD-CRIT-03`: Rewrite `compute_trial_balance()`, `compute_income_statement()`, and `compute_budget_vs_actual()` to filter `POSTED` entries via subquery/CASE and aggregate `base_currency_amount` (never raw mixed `jl.debit`/`jl.credit`).
   - `AUD-CRIT-05`: Fix `academic_years.name`/`is_active` -> `name_en`/`is_current` in `gl_service.py` and `import_budget_xlsx.py`.
   - `AUD-CRIT-06`: Fix `guardians.phone` -> `COALESCE(g.phone_whatsapp, g.phone_primary)` in `finance/router.py:386`.
   - `AUD-CRIT-08` & `AUD-HIGH-16`: Fix `_apply_payment_receipt` (`external_reference`, `paid_at`, `student_id`, `'PARTIAL'`, FX snapshot, overpayment guard) and `_apply_inventory_transaction` (`campus_id`, `stock_delta`, `reference_student_id`, `created_by`, `quantity_on_hand`, GL posting); implement local delta application in `edge_agent.py` and Cloud outbox enqueueing.
   - `AUD-CRIT-09`: Normalize `str(campus_id)` inside `assert_campus_access()` in `security.py`.
   - `AUD-CRIT-10`: Pass `connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0}` on all asyncpg engines in `tenancy.py`.
   - `AUD-HIGH-02` & `AUD-HIGH-03`: Pass `currency_code` and `fx_rate_used` in `verify_bank_transfer_receipt()` and `handle_payment_gateway_webhook()`; enforce currency parity/conversion on invoice payment.
   - `AUD-HIGH-04`: Enforce `rec["received_by"] != current_user.user_id` on receipt verification and `run["created_by"] != current_user.user_id` on payroll GL posting; wire `approval_requests` for waivers/adjustments/reversals.
   - `AUD-HIGH-14`: Fix BvA actuals double-counting by mapping `budget_lines` by `gl_code` (or linking `journal_lines` to `cost_class`).
   - `AUD-HIGH-15`: Fix `SchoolAdminDashboard.tsx` (`"APPROVE"`/`"REJECT"` + real `useEffect` calls to `/budget-vs-actual` & `/equity`) and add a parent-safe `POST /api/v1/finance/portal/bank-transfer` endpoint (`portal.receipts.upload`) for `ParentStudentPortal.tsx`.

3. **Real PostgreSQL 16 Integration Test Suite (`AUD-CRIT-13`):**
   - Add `pytest` fixtures running `alembic -c alembic_tenant.ini upgrade head` against a real ephemeral PostgreSQL 16 test database, exercising **actual FastAPI routes** (`TestClient`/`AsyncClient`) for invoices, multi-currency receipts, bank verification SoD, campus ABAC, BvA, Equity/Custodian posting, Edge sync replay, and DB-level balance/immutability triggers.

---

## Phase P1 — Core Accounting Completeness, Statutory Reporting & IFRS Alignment
*Target Score Lift: `~72.00 -> ~88.00` | Delivers statutory audit readiness.*

1. **Manual GL, Reversals & Period Closing (`AUD-HIGH-01`, `AUD-CRIT-12`):**
   - Implement `POST /api/v1/finance/journals` (with Maker-Checker approval for manual JEs), `POST /api/v1/finance/journals/{id}/reverse`, and `GET /api/v1/finance/accounts/{code}/ledger`.
   - Enforce `fiscal_periods` lock check inside `post_journal_entry()` and build `POST /api/v1/finance/periods/{id}/close` + year-end P&L closing entry into `3110 Retained Surplus` + academic year rollover service.
2. **Statutory Financial Statements (`AUD-HIGH-07`):**
   - Implement `GET /api/v1/finance/reports/balance-sheet`, `.../cash-flow`, `.../changes-in-equity`, and `.../ar-aging` with bilingual WeasyPrint PDF + CSV/XLSX exports, and build real Next.js UI screens for them.
3. **Equity & Custodian Clearing Write APIs (`AUD-HIGH-13`):**
   - Implement `POST /api/v1/finance/equity/contributions` (`DR 1101/1102 / CR 3100`) and `POST /api/v1/finance/custodian-clearing/{id}/settle` (`DR 1101/1102 / CR 1150`), and have `import_budget_xlsx.py` post balanced opening journal entries.
4. **HR Payroll Gross-to-Net & Disbursement (`AUD-HIGH-06`):**
   - Post `DR 5200/5110/5120 (Gross) / CR 2200 (Tax/Insurance Withholdings) / CR 2150 (Net Salaries Payable)` on approval, and add `POST /api/v1/hr/payroll/runs/{run_id}/disburse` (`DR 2150 / CR 1102`).
5. **IFRS 15, IAS 2 & IAS 21 Remediation (`AUD-HIGH-08`, `AUD-HIGH-09`, `AUD-HIGH-11`):**
   - Add `2100` deferred tuition revenue amortization schedule (monthly `DR 2100 / CR 4100`), move discounts to contra-revenue `4190`, add `inventory_items.unit_cost` + perpetual COGS (`DR 5050 / CR 1300`) + `STOCK_IN` GL posting, and add IAS 21 realized FX gain/loss on settlement + month-end revaluation.
6. **Credit Notes, Refunds & Exact Decimal Serialization (`AUD-MED-01`, `AUD-MED-03`, `AUD-MED-06`):**
   - Add `POST /api/v1/finance/invoices/{id}/void`, `POST /api/v1/finance/refunds`, fix receipt PDF currency/FX rendering, and standardize monetary JSON fields to exact decimal strings.

---

## Phase P2 — Enterprise Procurement (AP), Fixed Assets (IAS 16) & Tax/Zakat Automation
*Target Score Lift: `~88.00 -> ~96.00` | Achieves full enterprise ERP parity.*

1. **Accounts Payable & 3-Way Match (`AUD-CRIT-11`):**
   - Tables & routers for `vendors`, `purchase_orders`, `goods_received_notes`, `ap_invoices` (3-way qty/price match tolerance + budget encumbrance check), `ap_payments` (Maker-Checker), GL `2010`, and AP Aging report.
2. **Fixed Assets Register & Depreciation Engine (`AUD-HIGH-10`):**
   - `fixed_assets` & `asset_depreciation_schedules` tables, CapEx capitalization from AP/manual JE (`DR 1500`), monthly automated depreciation run (`DR 5500 / CR 1590`), and disposal gain/loss posting.
3. **Tax & Zakat Compliance Engine (`AUD-HIGH-12`):**
   - `tax_rates` table, tax-inclusive/exclusive invoice tagging, automated quarterly/annual Zakat base calculation (`Equity + Adjusted Net Surplus - Fixed Assets`), accrual (`DR 5210 / CR 2200`), and statutory remittance filing (`DR 2200 / CR 1102`).
4. **Cost-Center Granularity & Module Tie-Ins (`AUD-MED-02`, `AUD-MED-04`):**
   - Add optional `program_grade_id`/`department_id` cost centers on `journal_lines`; auto-invoice library fines and transport route fees.

---

## Objective Go-Live Gate Checklist (Sign-Off Required by Audit Committee)

| Gate ID | Mandatory Release Criterion | Verification Method | Current Status |
|---|---|---|---|
| **GL-GATE-01** | Zero `CRITICAL` audit findings remaining (`AUD-CRIT-01` through `AUD-CRIT-13` closed) | Re-audit + Git diff verification | **FAIL (13 open)** |
| **GL-GATE-02** | PostgreSQL `DEFERRABLE` double-entry trigger & GL immutability trigger active on all tenant DBs | Live PG16 negative test (`INSERT` unbalanced / `UPDATE` posted JE must error) | **FAIL** |
| **GL-GATE-03** | Zero SQL schema drift: every route in `finance`, `hr`, `operations`, `sync` passes against real PG16 + PgBouncer `POOL_MODE=transaction` | Live PG16 + PgBouncer pytest suite (`100%` pass) | **FAIL** |
| **GL-GATE-04** | Multi-currency Trial Balance (`YER` + `USD`) balances to `0.00` in base currency and reconciles `100%` to AR (`1200`), Payroll (`2150`), Equity (`3100`), and Custodian (`1150`) sub-ledgers | Automated sub-ledger tie-out test | **FAIL** |
| **GL-GATE-05** | Segregation of Duties (`Maker != Checker`) enforced in DB + API on receipt verification, payroll GL posting, manual JEs, and waivers | Negative auth/SoD integration tests | **FAIL** |
| **GL-GATE-06** | Campus Edge bi-directional sync (offline receipt push + Cloud gateway delta pull applied locally) verified end-to-end against real PG16 | Live 2-DB (Cloud + Edge) replay chaos test | **FAIL** |
| **GL-GATE-07** | Fiscal Period Lock blocks backdated postings into closed periods; Balance Sheet, P&L, Trial Balance & BvA match audited figures | End-to-end financial closing test | **FAIL** |
| **GL-GATE-08** | Weighted Audit Re-Score `>= 85.00 / 100.00` | Audit Committee Sign-Off | **FAIL (`40.29`)** |
