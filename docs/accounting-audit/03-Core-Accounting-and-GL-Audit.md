# 03 — Core Accounting & General Ledger Audit (Domains A & B)

**Domains Audited:**
- **Domain A:** Chart of Accounts (`gl_accounts`, `1000–5400+`) — Weighted Score: **64 / 100 (Weight 10% = 6.40 pts)**
- **Domain B:** General Ledger & Double-Entry Engine (`journal_entries`, `journal_lines`, `gl_service.py`) — Weighted Score: **46 / 100 (Weight 15% = 6.90 pts)**

---

## 1. Domain A — Chart of Accounts (CoA) Audit

### 1.1 Seeded CoA Inventory (`backend/seed_tenant.py:8-34`)
`seed_tenant.py` seeds **20 bilingual accounts** (`name_en`, `name_ar`) into `gl_accounts` with hierarchical `parent_id` references:

| GL Code | Account Name (EN) | Account Name (AR) | Type | Parent | Audit Status |
|---|---|---|---|---|---|
| `1000` | Assets | الأصول | `ASSET` | `NULL` | Header account — **no `allow_posting=FALSE` guard** |
| `1101` | Cash on Hand | الصندوق النقدي | `ASSET` | `1000` | `IMPLEMENTED` |
| `1102` | Bank Current Accounts | الحسابات البنكية الجارية | `ASSET` | `1000` | `IMPLEMENTED` |
| `1103` | Online Payment Gateways Clearing | حساب تسوية بوابات الدفع الإلكتروني | `ASSET` | `1000` | `IMPLEMENTED` |
| `1150` | Custodian / Collector Clearing | حساب تسوية المحصلين وعُهد التحصيل | `ASSET` | `1000` | `IMPLEMENTED` (unwired to write APIs) |
| `1200` | Accounts Receivable - Students | الذمم المدينة — الطلاب وأولياء الأمور | `ASSET` | `1000` | `IMPLEMENTED` |
| `1210` | Ministry / Government Grants Receivable | مستحقات المنح والدعم الحكومي | `ASSET` | `1000` | `IMPLEMENTED` |
| `1300` | Inventory - Books & Uniforms | المخزون — الكتب والزي المدرسي | `ASSET` | `1000` | `PARTIALLY IMPLEMENTED` (never debited on stock-in, never credited on COGS) |
| `1500` | Fixed Assets - IT & Equipment (CapEx) | الأصول الثابتة — أجهزة ومعدات | `ASSET` | `1000` | `PARTIALLY IMPLEMENTED` (no accumulated depreciation pair) |
| `2000` | Liabilities | الالتزامات | `LIABILITY` | `NULL` | Header account — **missing `2010 Accounts Payable`!** |
| `2100` | Unearned Tuition & Payroll Liabilities | الرسوم المقدمة والتزامات الرواتب | `LIABILITY` | `2000` | **Conflates Deferred Revenue (IFRS 15) & Payroll Liabilities; unused by payroll!** |
| `2200` | Taxes & Zakat Payable | الضرائب والزكاة المستحقة | `LIABILITY` | `2000` | **CRITICAL COLLISION (`AUD-CRIT-01`) — overwritten by Payroll!** |
| `3000` | Equity & Net Assets | حقوق الملكية وصافي الأصول | `EQUITY` | `NULL` | Header account |
| `3100` | Capital / Endowment & Partners Equity | رأس المال والوقف وحصص الشركاء | `EQUITY` | `3000` | `PARTIALLY IMPLEMENTED` (no opening GL posting) |
| `3110` | Retained Surplus | الفائض المحتجز | `EQUITY` | `3000` | `MISSING` year-end closing automation |
| `4000` | Revenue | الإيرادات | `REVENUE` | `NULL` | Header account |
| `4100` | Tuition Fee Revenue | إيرادات الرسوم الدراسية | `REVENUE` | `4000` | `IMPLEMENTED` (100% upfront recognition; IFRS 15 gap) |
| `4200` | Government Grants & Subsidies | المنح والدعم الحكومي | `REVENUE` | `4000` | `IMPLEMENTED` |
| `4300` | School Store & Cafeteria Sales | مبيعات المقصف والمخزن المدرسي | `REVENUE` | `4000` | `IMPLEMENTED` |
| `5000` | Expenses | المصروفات | `EXPENSE` | `NULL` | Header account |
| `5100` | Scholarships & Sibling Discounts | المنح الدراسية وخصومات الأخوة | `EXPENSE` | `5000` | **IFRS 15 defect:** should be Contra-Revenue (`4190`), not Expense |
| `5110` | Bus Drivers & Transport Wages | أجور سائقي الحافلات والنقل | `EXPENSE` | `5000` | Budgeted only — HR payroll posts everything to `5200` |
| `5120` | Daily Laborers & Campus Incentives | أجور العمال اليوميين والحوافز | `EXPENSE` | `5000` | Budgeted only — HR payroll posts everything to `5200` |
| `5200` | Staff Salaries & Allowances | رواتب وبدلات الموظفين | `EXPENSE` | `5000` | `IMPLEMENTED` (posts net instead of gross) |
| `5210` | Taxes, Zakat & Government Licensing | الضرائب والزكاة والتراخيص الحكومية | `EXPENSE` | `5000` | Budgeted only — no posting engine |
| `5300` | Stationery, Uniforms & Spare Parts | القرطاسية والزي وقطع الغيار | `EXPENSE` | `5000` | Budgeted only — no AP/procurement posting engine |
| `5400` | Operating & Maintenance Expenses | مصروفات التشغيل والصيانة | `EXPENSE` | `5000` | Budgeted only — no AP/expense posting engine |

*(Note: Total rows in `seed_tenant.py:8-34` is 27 rows: 5 header accounts + 22 leaf accounts.)*

### 1.2 `[AUD-CRIT-01]` Critical GL Account Code Collision (`2200`) (`CRITICAL`)
- **Evidence:**
  - `backend/seed_tenant.py:18-19`:
    ```python
    ("2100", "Unearned Tuition & Payroll Liabilities", "الرسوم المقدمة والتزامات الرواتب", "LIABILITY", "2000"),
    ("2200", "Taxes & Zakat Payable", "الضرائب والزكاة المستحقة", "LIABILITY", "2000"),
    ```
  - `backend/app/modules/finance/gl_service.py:50-52`:
    ```python
    ACCOUNT_UNEARNED_TUITION = "2100"
    ACCOUNT_SALARIES_PAYABLE = "2200"
    ACCOUNT_TAXES_ZAKAT_PAYABLE = "2200"
    ```
  - `backend/app/modules/finance/gl_service.py:424-430` (`post_payroll_journal`):
    ```python
    credit_account = ACCOUNT_BANK if disburse_immediately else ACCOUNT_SALARIES_PAYABLE  # "2200"!
    ```
- **Accounting Impact:** Whenever HR approves a monthly payroll run (`disburse_immediately=False`), `post_payroll_journal()` debits `5200` and **credits `2200` ("Taxes & Zakat Payable")**! This simultaneously:
  1. Overstates **Taxes & Zakat Payable (`2200`)** by the full net payroll of the entire school.
  2. Leaves **Salaries Payable** at zero on the Balance Sheet / Trial Balance.
  3. Mixes two unrelated statutory liabilities in the same GL code, making Zakat/Tax audits impossible.
- **Required Fix:** Split liabilities cleanly into `2100` (Unearned/Deferred Tuition Revenue), `2150` (Salaries & Wages Payable), `2200` (Taxes & Zakat Payable), and `2010` (Accounts Payable — Trade Vendors), and update `ACCOUNT_SALARIES_PAYABLE = "2150"`.

### 1.3 CoA Completeness & Governance Gaps (`AUD-MED-09`)
1. **Missing Essential Enterprise Accounts:**
   - `2010` Accounts Payable — Vendors/Suppliers (Domain D)
   - `2150` Salaries & Wages Payable (separated from `2100` Unearned Tuition & `2200` Taxes/Zakat)
   - `1590` Accumulated Depreciation — Fixed Assets (Domain G / IAS 16)
   - `5500` Depreciation Expense (Domain G / IAS 16)
   - `5050` Cost of Goods Sold (COGS — Store Books & Uniforms) (IAS 2)
   - `4400` / `5450` Foreign Exchange Gain / Loss (Realized & Unrealized) (IAS 21)
   - `4190` Scholarships & Fee Discounts (Contra-Revenue) (IFRS 15)
   - `3120` Partner Drawings / Distributions (Domain L)
2. **No Header-vs-Posting Guard (`is_posting_allowed`):** `gl_accounts` (`0001:431-441`) has no boolean column preventing journal lines from posting directly to summary/header accounts (`1000`, `2000`, `3000`, `4000`, `5000`).
3. **No CoA Management Endpoints:** `finance/router.py` exposes **zero** `GET`/`POST`/`PATCH` endpoints under `/api/v1/finance/accounts` for finance directors to view, create, or deactivate GL accounts.

---

## 2. Domain B — General Ledger & Double-Entry Engine Audit

### 2.1 End-to-End Posting Engine Trace (`gl_service.py:175-476`)
`post_journal_entry()` (`gl_service.py:175-305`) executes:
1. `validate_balanced_lines(lines)` — checks `len(lines) >= 2`, positive amounts, debit/credit XOR, and `SUM(debit) == SUM(credit)`.
2. `resolve_account_ids_by_code()` — verifies all GL codes exist and `is_active = TRUE`.
3. `compute_base_currency_amount()` — converts transaction amounts to base currency using `fx_rate_used`.
4. Inserts `journal_entries` with `status = 'POSTED'` and inserts `journal_lines` with `(debit, credit, currency_code, fx_rate_used, base_currency_amount)`.

### 2.2 `[AUD-CRIT-02]` Trial Balance SQL `LEFT JOIN` Filter Bug (`CRITICAL`)
- **Evidence:** `backend/app/modules/finance/gl_service.py:495-520`:
  ```sql
  SELECT
      ga.code, ga.name_en, ga.name_ar, ga.account_type,
      COALESCE(SUM(jl.debit), 0.00) AS total_debit,
      COALESCE(SUM(jl.credit), 0.00) AS total_credit
  FROM gl_accounts ga
  LEFT JOIN journal_lines jl ON jl.account_id = ga.id
  LEFT JOIN journal_entries je
         ON je.id = jl.journal_entry_id
        AND je.status = 'POSTED' AND je.campus_id = :campus_id AND je.entry_date <= :as_of_date
  WHERE ga.is_active = TRUE
  GROUP BY ga.id, ga.code, ga.name_en, ga.name_ar, ga.account_type
  ```
- **Forensic Proof of Defect:** Because `journal_lines` is joined to `gl_accounts` **before** filtering `journal_entries`, and `journal_entries` is joined via **`LEFT JOIN`** with all predicates inside the `ON` clause:
  - When a `journal_entry` is `DRAFT`, `REVERSED`, belongs to **another campus**, or has `entry_date > :as_of_date`, PostgreSQL returns `je.id = NULL` **while still retaining the `jl` row in the result set**!
  - Consequently, `SUM(jl.debit)` and `SUM(jl.credit)` **include every journal line ever created in the database**, completely ignoring `status = 'POSTED'`, `campus_id`, and `as_of_date`!
- **Required Fix:** Either aggregate inside a `CASE WHEN je.id IS NOT NULL THEN ... ELSE 0 END` expression or `LEFT JOIN (SELECT jl.* FROM journal_lines jl JOIN journal_entries je ON je.id = jl.journal_entry_id WHERE ...) posted_jl ON posted_jl.account_id = ga.id`.

### 2.3 `[AUD-CRIT-03]` Multi-Currency GL Aggregation Mixing Defect (`CRITICAL`)
- **Evidence:**
  - `gl_service.py:505-506` (`compute_trial_balance`): sums raw `jl.debit` and `jl.credit`.
  - `gl_service.py:582-583` (`compute_income_statement`): sums raw `jl.debit` and `jl.credit`.
  - `gl_service.py:740-741` (`compute_budget_vs_actual`): sums raw `jl.debit` and `jl.credit`.
  - `post_cutover_audit.py:411-412`: sums raw `debit` and `credit`.
- **Forensic Proof of Defect:** `post_journal_entry()` (`gl_service.py:278-296`) stores the **transaction currency** amount in `jl.debit` / `jl.credit` (e.g., `100.00` for a USD entry) and stores the **base currency** (`YER`) equivalent (`53,000.00`) in `jl.base_currency_amount`.
  - When a school posts a `53,000 YER` entry alongside a `100 USD` entry, `compute_trial_balance()` reports `53,100.00` instead of `106,000.00 YER`!
  - Even worse, `compute_income_statement()` and `compute_budget_vs_actual()` divide that corrupted mixed number by `530.00` to display USD!
- **Required Fix:** Store `base_debit NUMERIC(14,2)` and `base_credit NUMERIC(14,2)` (or aggregate `CASE WHEN jl.debit > 0 THEN jl.base_currency_amount ELSE 0 END` and `CASE WHEN jl.credit > 0 THEN jl.base_currency_amount ELSE 0 END`) across all GL reports and integrity checks.

### 2.4 `[AUD-HIGH-01]` Missing Manual Journal Entry & Journal Reversal Capabilities (`MISSING` — `HIGH`)
- **Evidence:** `backend/app/modules/finance/router.py` (all 2,115 lines) & `backend/app/modules/finance/gl_service.py` (all 941 lines).
- **Findings:**
  1. **No Manual Journal Entry Endpoint (`POST /api/v1/finance/journals`):** Accountants have no API or UI to post adjusting entries (accruals, prepayments, reclassifications, opening balances, rent/utilities, partner capital injections).
  2. **No Journal Reversal Service (`reverse_journal_entry`):** Although `journal_entries.status` allows `'REVERSED'` (`0001:451`), there is no `reversed_entry_id` FK column, no reversal function creating a mirror-image counter-entry, and no endpoint to reverse an erroneous posted entry cleanly.
  3. **No Journal Inquiry / GL Ledger Detail Endpoint:** There is no `GET /api/v1/finance/journals` or `GET /api/v1/finance/accounts/{code}/ledger` endpoint to inspect transaction-level drill-down supporting Trial Balance lines.
  4. **Sequential Entry Numbering Gap:** `entry_no` (`gl_service.py:242`) uses random hex (`f"{prefix}-{entry_date:%Y%m}-{uuid4().hex[:6].upper()}"`) rather than a gapless, auditable sequential voucher number per fiscal year/campus, complicating statutory audit trail completeness verification.

### 2.5 GL Posting Coverage Matrix Across All Automated Sub-Ledgers

| Business Event | Function & Location | Debits | Credits | Audit Verdict |
|---|---|---|---|---|
| Private Tuition Invoice | `post_invoice_journal` (`gl_service.py:311`) | `1200` AR (net), `5100` Disc | `4100` Tuition Rev (gross) | `IMPLEMENTED BUT DEFECTIVE` (IFRS 15 upfront rev; `5100` should be contra-rev) |
| Public Ministry Grant Invoice | `post_invoice_journal` (`gl_service.py:311`) | `1210` Grants AR (net), `5100` Disc | `4200` Grant Rev (gross) | `IMPLEMENTED` (IAS 20 condition tracking missing) |
| Student Receipt (`CASH`/`BANK`/`GW`) | `post_receipt_journal` (`gl_service.py:368`) | `1101`/`1102`/`1103` | `1200` or `1210` | `IMPLEMENTED BUT DEFECTIVE` (`guardians.phone` crash; FX dropped on verify/webhook) |
| Monthly Payroll Run (`APPROVED`) | `post_payroll_journal` (`gl_service.py:412`) | `5200` Salaries (net only) | **`2200` Taxes/Zakat!** | `IMPLEMENTED BUT DEFECTIVE` (`AUD-CRIT-01` collision + net-only posting) |
| Monthly Payroll Run (`PAID` immediate) | `post_payroll_journal` (`gl_service.py:412`) | `5200` Salaries (net only) | `1102` Bank | `IMPLEMENTED BUT DEFECTIVE` (net-only; ignores gross & deductions) |
| Store POS Sale (`STUDENT_SALE`) | `post_inventory_sale_journal` (`gl_service.py:446`) | `1101` Cash or `1200` AR | `4300` Store Sales | `IMPLEMENTED BUT DEFECTIVE` (missing COGS `DR 5050 / CR 1300`) |
| Store Stock-In / Purchase | *(None)* | — | — | `MISSING` |
| Vendor Bill / AP Payment | *(None)* | — | — | `MISSING` |
| Equity Capital / Custodian Clearing | *(None)* | — | — | `MISSING` (and blocked by `reference_type` CHECK) |
| Depreciation / Tax / Year-End Close | *(None)* | — | — | `MISSING` |
