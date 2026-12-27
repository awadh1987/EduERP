# 06 — Tax/Zakat, Financial Closing, Equity & Custodian Clearing Audit (Domains J, K & L)

**Domains Audited:**
- **Domain J (Tax & Zakat):** Weighted Score: **16 / 100 (Weight 5% = 0.80 pts)**
- **Domain K (Financial Closing & Academic Rollover):** Weighted Score: **5 / 100 (Weight 5% = 0.25 pts)**
- **Domain L (Shareholders' Equity & Custodian Clearing):** Weighted Score: **48 / 100 (Weight 6% = 2.88 pts)**

---

## 1. Domain J — Tax & Zakat Accounting Audit

### 1.1 Current State (`PARTIALLY IMPLEMENTED` — `16 / 100`)
- **What Exists:**
  - CoA accounts `2200 Taxes & Zakat Payable` (`LIABILITY`) and `5210 Taxes, Zakat & Government Licensing` (`EXPENSE`) (`seed_tenant.py:19, 31`).
  - Quarterly budget accrual rows on `GL 5210` totaling `2,035,000.00 YER` in `import_budget_xlsx.py:275-277` (Months 3, 6, 9, 12).
- **Critical & High Findings:**
  1. **`[AUD-CRIT-01]` GL `2200` Corruption:** As documented in Report 03, `gl_service.py:51-52` assigns `ACCOUNT_SALARIES_PAYABLE = "2200"` identical to `ACCOUNT_TAXES_ZAKAT_PAYABLE = "2200"`. Every non-disbursed payroll run contaminates `2200 Taxes & Zakat Payable` with net staff salaries.
  2. **`[AUD-HIGH-12]` Zero Tax / VAT / Withholding / Zakat Engine (`MISSING` — `HIGH`):**
     - No `tax_rates` / `tax_rules` configuration table (e.g., VAT exemptions for K-12 tuition vs. taxable school store uniforms/supplies, payroll income tax / social insurance withholdings, vendor withholding tax).
     - No automated Zakat base calculator (standard Islamic accounting / AAOIFI net current assets or equity + adjusted net income minus non-current fixed assets × `2.5%`).
     - No tax/zakat accrual journal posting (`DR 5210 / CR 2200`) or statutory remittance payment posting (`DR 2200 / CR 1102`) with tax authority receipt reference.
     - No tax/zakat filing summary or audit export report.

---

## 2. Domain K — Financial Closing & Academic Year Rollover Audit (`MISSING` — `CRITICAL`)

### 2.1 `[AUD-CRIT-12]` Complete Absence of Period Locks, Year-End Close & Rollover (`5 / 100`)
- **What Exists (Minimal Prerequisite Only):** `academic_years` (`start_date`, `end_date`, `is_current`) and `academic_terms` tables in `0001:135-153`.
- **Every Required Financial Closing Control Is `MISSING`:**

| Financial Closing Requirement | Audit Finding | Classification |
|---|---|---|
| `fiscal_periods` table (`OPEN`, `SOFT_CLOSED`, `LOCKED`, `closed_by`, `closed_at`) | Absent from `0001` and `0003` | `MISSING` |
| Backdated / Closed-Period Posting Guard in `post_journal_entry()` | Absent (`gl_service.py:175-305` accepts **any** `entry_date`, past or future!) | `MISSING` |
| Month-End Close Checklist (unverified bank slips, open custodian clearing, unposted payroll, trial balance check) | Absent | `MISSING` |
| Year-End Income & Expense Closing Entry (`DR 4xxx / CR 5xxx / CR or DR 3110 Retained Surplus`) | Absent (`3110 Retained Surplus` is seeded but never posted to anywhere in the codebase) | `MISSING` |
| Balance Sheet Opening Balance Carry-Forward to New Fiscal Year | Absent | `MISSING` |
| Academic Year Rollover (student grade promotion + unpaid AR balance carry-forward + new-year fee schedules) | Absent | `MISSING` |

**Impact:** Without fiscal period locking, an accountant or syncing Edge node can post or backdate transactions into an already audited and reported financial year, silently changing prior-year financial statements—a severe violation of statutory audit integrity.

---

## 3. Domain L — Shareholders' Equity (`3100`) & Custodian Clearing (`1150`) Audit

### 3.1 Implemented Schema & Read Endpoint (`0003:95-154`, `finance/router.py:2027-2114`)
- **`shareholders_equity` Table (`0003:95-118`):** Tracks `partner_code`, `partner_name_en/ar`, `role_type` (`FOUNDER`, `MANAGING_PARTNER`, `CUSTODIAN_PARTNER`, `INVESTOR`, `INSTITUTIONAL`), `shares_count`, `capital_amount`, `currency_code`, `fx_rate_used`, `ownership_pct`, `direction` (`CONTRIBUTION`, `WITHDRAWAL`, `DIVIDEND`), `status`, `gl_account_code` (`3100`), and `effective_date`.
- **`custodian_clearing_entries` Table (`0003:127-154`):** Tracks `entry_code`, `partner_code`, `custodian_name_en/ar`, `role_type` (`PARTNER`, `EMPLOYEE`, `COLLECTOR`), `campus_id`, `capital_amount`, `settled_amount`, `direction` (`HOLDING`, `REMITTANCE`, `OFFSET`), `status` (`OPEN`, `PARTIAL`, `SETTLED`), and `gl_account_code` (`1150`).
- **Canonical Seed Reconciliation (`import_budget_xlsx.py:159-216`):**
  - 7 partners × 40 total shares × `988,450.00 YER/share` = **`39,538,000.00 YER`** (`$74,600.00 USD @ 530`), `SUM(ownership_pct) = 100.000%`.
  - 2 open custodian holdings (`CC-2026-001` `4,500,000 YER`, `CC-2026-002` `3,300,000 YER`) = **`7,800,000.00 YER`** (`$14,716.98 USD`).
- **Read Endpoint:** `GET /api/v1/finance/equity` (`finance/router.py:2027-2114`) returns shareholders, custodian clearing rows, and USD equivalents using `resolve_locked_fx_rate(db)`.

### 3.2 Critical & High Equity / Custodian Clearing Defects

| Finding ID | Severity | Defect | Source Evidence |
|---|---|---|---|
| **AUD-CRIT-07** | `CRITICAL` | **GL `reference_type` CHECK Blocks `'EQUITY'` & `'CUSTODIAN'`:** `0001:448` only allows `('INVOICE','PAYMENT','REFUND','PAYROLL','INVENTORY','GRANT','MANUAL')`, blocking all GL postings for `EQUITY` and `CUSTODIAN` events. | `0001:448`, `gl_service.py:30-40`, `0003` |
| **AUD-HIGH-13** | `HIGH` | **Sub-Ledger vs. GL Out-of-Balance on Seed:** `import_budget_xlsx.py:521-603` inserts `39,538,000 YER` into `shareholders_equity` and `7,800,000 YER` into `custodian_clearing_entries` **without creating opening balanced `journal_entries`** (`DR 1101/1102 / CR 3100` and `DR 1150 / CR 1200`). Immediately after seeding, the sub-ledger and Trial Balance disagree by `47,338,000 YER`! | `import_budget_xlsx.py:521-603` |
| **AUD-HIGH-13** | `HIGH` | **Zero Write / Settlement API Endpoints:** `finance/router.py` provides **only** `GET /api/v1/finance/equity`. There is **no** `POST /api/v1/finance/equity/contributions`, **no** partner withdrawal/dividend endpoint, and **no** `POST /api/v1/finance/custodian-clearing/{id}/settle` endpoint to post `DR 1101/1102 Cash/Bank / CR 1150 Custodian Clearing`! | `finance/router.py:2027-2114` |
| **AUD-HIGH-15** | `HIGH` | **Fake Client-Side Settlement in UI:** Clicking "Remit to GL 1101" in `SchoolAdminDashboard.tsx:213-222, 1020-1027` only mutates React `useState` and shows a green success banner without calling any backend API! | `SchoolAdminDashboard.tsx:213-222` |
| **AUD-MED-02** | `MEDIUM` | **Missing DB Safeguards on Sub-Ledgers:** `custodian_clearing_entries` lacks `CHECK (settled_amount <= capital_amount)` and `journal_entry_id` FK; `shareholders_equity` lacks `journal_entry_id` FK and active `SUM(ownership_pct) <= 100` validation; `GET /api/v1/finance/equity` hardcodes `"base_currency": "YER"` instead of reading `tenant.currency_code` (`finance/router.py:2072`). | `0003:95-154`, `finance/router.py:2072` |
