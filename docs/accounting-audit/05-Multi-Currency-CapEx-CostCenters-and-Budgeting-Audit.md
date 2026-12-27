# 05 — Multi-Currency FX, CapEx/Fixed Assets, Cost Centers & Budgeting Audit (Domains F, G, H & I)

**Domains Audited:**
- **Domain F (Multi-Currency & FX):** Weighted Score: **44 / 100 (Weight 8% = 3.52 pts)**
- **Domain G (Fixed Assets & CapEx):** Weighted Score: **18 / 100 (Weight 6% = 1.08 pts)**
- **Domain H (Cost Centers — Campus & 35 Grades):** Evaluated across GL/Budgeting/Operations
- **Domain I (Budgeting — BvA H1/H2/Annual):** Weighted Score: **45 / 100 (Weight 8% = 3.60 pts)**

---

## 1. Domain F — Multi-Currency & FX Accounting Audit

### 1.1 Implemented Foundations (`0003_equity_budget_fx_and_stages.py:19-40`, `gl_service.py:72-128`)
- `fx_rates` table enforces `NUMERIC(18,6) NOT NULL CHECK (rate > 0)`, `effective_date`, `locked_at`, and `UNIQUE (base_currency, quote_currency, effective_date)`.
- `0003` adds `currency_code`, `fx_rate_used`, and `base_currency_amount` snapshot columns to `journal_lines`, `student_invoices`, and `payment_receipts`.
- `resolve_locked_fx_rate()` queries the most recent locked rate for `(base_currency, quote_currency)` and defaults to `530.000000 YER/USD` when unseeded (`gl_service.py:88-115`).
- `compute_base_currency_amount()` validates `fx_rate_used > 0` and multiplies foreign-currency amounts into base currency (`gl_service.py:118-128`).

### 1.2 Critical & High FX Defects
1. **`[AUD-CRIT-03]` GL Reports Mix Transaction Currencies (`gl_service.py:505-506, 582-583, 740-741`):**
   - `post_journal_entry()` writes raw transaction-currency values into `jl.debit`/`jl.credit` and base-currency equivalents into `jl.base_currency_amount`.
   - Yet `compute_trial_balance()`, `compute_income_statement()`, and `compute_budget_vs_actual()` all aggregate raw `SUM(jl.debit)` and `SUM(jl.credit)` instead of `base_currency_amount`. Any mixed-currency ledger (`YER` + `USD`) produces mathematically meaningless financial statements.
2. **`[AUD-HIGH-02]` FX Snapshot Dropped During Bank Verification & Gateway Webhook (`finance/router.py:1593-1603, 1755-1765`):**
   - `verify_bank_transfer_receipt()` never selects `pr.currency_code` or `pr.fx_rate_used` and invokes `post_receipt_journal()` with default `YER @ 1.000000`.
   - `handle_payment_gateway_webhook()` resolves `tx_currency` and `fx_rate` for `payment_receipts`, then omits them when calling `post_receipt_journal()`.
   - `cloud_sync_router.py:271-281` similarly omits FX parameters when posting synced receipts.
3. **`[AUD-HIGH-03]` Unconverted Cross-Currency Invoice Settlement (`finance/router.py:1208-1237`):**
   - Comparing `pay_amt > net_amt - paid_amt` assumes receipt currency equals invoice currency without enforcing equality or converting to base currency.
4. **`[AUD-HIGH-11]` Zero IAS 21 FX Gain/Loss & Period-End Revaluation Engine (`MISSING` — `HIGH`):**
   - When an invoice is booked in USD at `530 YER/USD` and settled later at `540 YER/USD`, `post_receipt_journal()` credits AR at the settlement rate rather than the invoice historical rate and **posts zero Realized FX Gain/Loss (`4400`/`5450`)**.
   - No month-end monetary asset/liability revaluation (IAS 21.23) for foreign-currency cash, bank, or AR balances.
5. **No FX Rate Management API:** `finance/router.py` exposes no `GET`/`POST` endpoints to view or lock new `fx_rates` snapshots (rates can only be populated via SQL or `import_budget_xlsx.py`).

---

## 2. Domain G — Fixed Assets & CapEx Accounting Audit

### 2.1 Current State (`PARTIALLY IMPLEMENTED` — `18 / 100`)
- **What Exists:**
  - GL Account `1500 Fixed Assets - IT & Equipment (CapEx)` (`seed_tenant.py:16`).
  - `budget_lines.cost_class = 'CAPEX'` (`0003:53`) with `2,200,000 YER` budgeted across months 1, 5, and 9 (`import_budget_xlsx.py:297-303`).
  - BvA CapEx variance warning logic (`gl_service.py:854-866`) flagging when `GL 1500` actual exceeds CapEx budget.
- **`[AUD-HIGH-10]` Missing IAS 16 Fixed Asset Lifecycle (`MISSING` — `HIGH`):**
  1. **No `fixed_assets` Register Table:** Cannot track asset tag/serial number, category (IT, Furniture, Solar, Vehicles, Buildings), acquisition date, useful life, residual value, custodian, campus/room location, or status (`ACTIVE`/`DISPOSED`/`IMPAIRED`).
  2. **No CapEx Capitalization Workflow:** No way to capitalize an approved CapEx purchase (`DR 1500 / CR 2010 AP or 1102 Bank`) versus expensing low-value items under capitalization threshold to `5300`/`5400`.
  3. **No Depreciation Engine or CoA Accounts:** Missing `1590 Accumulated Depreciation` and `5500 Depreciation Expense`, and missing monthly scheduled straight-line/declining-balance depreciation posting (`DR 5500 / CR 1590`).
  4. **No Asset Disposal / Gain-Loss Posting:** Cannot derecognize sold/scrapped assets or record gain/loss on disposal per IAS 16.67–72.

---

## 3. Domain H — Cost Centers (Multi-Campus & 35-Grade Hierarchy) Audit

### 3.1 Implemented Hierarchy (`0003_equity_budget_fx_and_stages.py:157-177`, `import_budget_xlsx.py:103-156`)
- **Campuses (`campuses`):** Multi-campus structure supported cleanly on `journal_entries.campus_id`, `student_invoices.campus_id`, `payroll_runs.campus_id`, `budget_lines.campus_id`, and `inventory_items.campus_id`.
- **35 Separated Grades & Sections (`Pre-0` to `Post-College PhD`):** `0003` adds `stage_code` (`PRE_K`, `PRIMARY`, `PREP`, `SECONDARY`, `COLLEGE`, `POSTGRAD`), `stage_name_en/ar`, `sequence_order` to `programs_or_grades`, and `section_code` + `gender_scope` (`MALE`, `FEMALE`, `MIXED`) to `sections`. `import_budget_xlsx.py` validates all 35 rows (3 Pre-K + 24 gender-separated K-12 Boys/Girls sections + 5 College + 3 Postgrad).

### 3.2 `[AUD-MED-02]` Cost-Center Dimension Gap in General Ledger (`PARTIALLY IMPLEMENTED` — `MEDIUM`)
- **Evidence:** `0001_init_tenant_schema.py:444-467` (`journal_entries`, `journal_lines`).
- **Defect:** `journal_entries` carries only `campus_id`, and `journal_lines` carries **no** `program_grade_id`, `stage_code`, `gender_scope`, or `department_id` cost-center dimensions.
- **Impact:** Management cannot produce P&L / margin reports by academic stage (e.g., Primary vs. Secondary vs. College), by Boys vs. Girls wing (`gender_scope`), or by department (Transport vs. Academic vs. Administration), even though `budget_lines` explicitly budgets Boys vs. Girls tuition revenue (`import_budget_xlsx.py:269-270`) and separates Bus Drivers (`5110`) from Academic Salaries (`5200`).

---

## 4. Domain I — Budgeting & Budget vs. Actual (BvA) Audit

### 4.1 Canonical 2026–2027 Budget Dataset Verification (`import_budget_xlsx.py:219-385`)
Dry-run reconciliation arithmetic in `import_budget_xlsx.py` is internally exact at `530.00 YER/USD`:
- **Tuition Revenue (`GL 4100`):** `36,000,000.00 YER` (`$67,924.53 USD`) — H1 `20,400,000` (6 months × `3,400,000`), H2 `15,600,000` (Months 7–8 vacation = `0`, Months 9–12 × `3,900,000`).
- **Operating Expenses (`GL 5400` + `GL 5210`, OPEX):** `7,795,000.00 YER` (`5,760,000` Rent/Utilities + `2,035,000` Taxes/Zakat).
- **Payroll & Wages (`GL 5200` + `5110` + `5120`, OPEX):** `7,210,000.00 YER` (`5,400,000` Staff + `1,200,000` Bus Drivers + `610,000` Daily Laborers).
- **Purchases & Equipment (`GL 5300` OPEX + `GL 1500` CAPEX):** `4,090,000.00 YER` (`1,890,000` OPEX + `2,200,000` CAPEX).
- **Total Budgeted Outflows:** `19,095,000.00 YER` (`$36,028.30 USD`) | **Projected Net Surplus:** `16,905,000.00 YER` (`$31,896.23 USD`).

### 4.2 Critical & High Budgeting Engine Defects

| Finding ID | Severity | Defect | Source Evidence |
|---|---|---|---|
| **AUD-CRIT-05** | `CRITICAL` | **Live SQL Crash in `compute_budget_vs_actual()` & `import_budget_xlsx.py`:** Both query non-existent columns `academic_years.name` and `academic_years.is_active` (actual columns: `name_en`, `name_ar`, `is_current`). | `gl_service.py:654, 664-666`, `import_budget_xlsx.py:421-423` |
| **AUD-HIGH-14** | `HIGH` | **GL Actuals Double-Counting Bug:** `compute_budget_vs_actual()` groups budget lines by `(gl_code, category, cost_class)` (`gl_service.py:725`) but groups GL actuals by `gl_code` only (`gl_service.py:745`). Lines `783-785` then assign the **full GL actual** for `gl_code` to **every** `(gl_code, category, cost_class)` bucket sharing that code—double-counting actuals in both line items and summary totals! | `gl_service.py:725, 745, 783-785` |
| **AUD-HIGH-14** | `HIGH` | **`budget_lines.cost_class` CHECK Omits `'REVENUE'`:** `0003:53` enforces `CHECK (cost_class IN ('OPEX', 'CAPEX'))`, forcing `import_budget_xlsx.py:269-270` to store `4100 TUITION_REVENUE` with `cost_class = 'OPEX'`, which is then overridden via a fragile Python workaround (`is_revenue = category == 'TUITION_REVENUE' or gl_code.startswith('4')`, `gl_service.py:814`). | `0003:53`, `import_budget_xlsx.py:269-270`, `gl_service.py:814` |
| **AUD-CRIT-03** | `CRITICAL` | **Mixed-Currency Actuals in BvA:** `compute_budget_vs_actual()` sums raw `jl.debit`/`jl.credit` instead of `jl.base_currency_amount` before dividing by `fx_rate`. | `gl_service.py:740-741` |
| **AUD-HIGH-15** | `HIGH` | **Disconnected UI:** `SchoolAdminDashboard.tsx:54-63, 782-923` renders hardcoded `BUDGET_VS_ACTUAL_LINES` static mock data and never fetches `GET /api/v1/finance/reports/budget-vs-actual`. | `SchoolAdminDashboard.tsx:54-63, 816-817` |
| **AUD-MED-09** | `MEDIUM` | **No Budget CRUD API or Spend Encumbrance Control:** No API exists to create/revise/approve budgets or block/warn when an expense or PO exceeds remaining budget. | `finance/router.py` (absent) |
