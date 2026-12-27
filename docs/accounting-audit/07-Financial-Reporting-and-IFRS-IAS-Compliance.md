# 07 — Financial Reporting & IFRS / IAS Compliance Audit (Domains M & O)

**Domains Audited:**
- **Domain M:** Statutory & Management Financial Reporting
- **Domain O:** IFRS / IAS Accounting Standards Compliance (IAS 1, IAS 2, IAS 7, IAS 16, IAS 19, IAS 20, IAS 21, IFRS 15)

---

## 1. Domain M — Financial Statement Coverage & Accuracy Audit

| Financial Report / Statement | API Endpoint | Classification | Severity | Audit Finding & Evidence |
|---|---|---|---|---|
| **Trial Balance** | `GET /api/v1/finance/reports/trial-balance` | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | **`AUD-CRIT-02` & `AUD-CRIT-03`:** `gl_service.py:505-513` has `LEFT JOIN` filter defect (includes `DRAFT`/`REVERSED`/other-campus/future lines) and sums raw `jl.debit`/`jl.credit` instead of `base_currency_amount`. |
| **Income Statement (P&L)** | `GET /api/v1/finance/reports/income-statement` | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | **`AUD-CRIT-03`:** `gl_service.py:582-583` uses `INNER JOIN` (correct filtering) but sums raw transaction-currency `jl.debit`/`jl.credit` instead of `base_currency_amount`. No comparative prior-period column or PDF/Excel export. |
| **Budget vs. Actual (BvA)** | `GET /api/v1/finance/reports/budget-vs-actual` | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | **`AUD-CRIT-05`, `AUD-CRIT-03`, `AUD-HIGH-14`:** Crashes on `academic_years.name`/`is_active`; sums raw currency; double-counts GL actuals when multiple categories share a `gl_code`. |
| **Balance Sheet (Statement of Financial Position)** | *(None)* | `MISSING` | `HIGH` | **`AUD-HIGH-07`:** Zero endpoint, service, or UI rendering `Assets = Liabilities + Equity + Current-Period Net Surplus` (IAS 1.54). |
| **Statement of Cash Flows** | *(None)* | `MISSING` | `HIGH` | **`AUD-HIGH-07`:** Zero Operating / Investing (CapEx `1500`) / Financing (Equity `3100`) cash flow statement (IAS 7). |
| **Statement of Changes in Equity** | *(Partial read only: `GET /api/v1/finance/equity`)* | `PARTIALLY IMPLEMENTED` | `HIGH` | Shows static partner table (`shareholders_equity`) without roll-forward of Opening Equity + Capital Injections + Net Surplus - Drawings = Closing Equity (IAS 1.106). |
| **AR Aging Report (0–30 / 31–60 / 61–90 / 90+)** | *(None)* | `MISSING` | `HIGH` | **`AUD-HIGH-07`:** No overdue tuition receivable aging bucket report or Bad Debt Provision (`Expected Credit Loss`, IFRS 9). |
| **AP Aging & Vendor Balances** | *(None)* | `MISSING` | `CRITICAL` | **`AUD-CRIT-11`:** Entire AP sub-ledger absent. |
| **General Ledger Account Detail / Sub-Ledger Tie-Out** | *(None)* | `MISSING` | `HIGH` | No drill-down endpoint returning chronological posted journal lines with running balance for a given GL account or reconciling `SUM(student_invoices.net - paid) == GL 1200`. |
| **Bilingual WeasyPrint Financial Statement PDFs** | *(Fee Receipt PDF only)* | `PARTIALLY IMPLEMENTED` | `MEDIUM` | Only `GET /api/v1/finance/receipts/{id}/pdf` exists (and hardcodes `tenant.currency_code`, `AUD-MED-06`); no PDF/Excel exports for Trial Balance, Income Statement, Balance Sheet, or BvA. |

---

## 2. Domain O — IFRS / IAS Compliance Matrix

| Standard | Core Accounting Requirement for Schools | Current Codebase Behavior | Classification | Severity | Findings |
|---|---|---|---|---|---|
| **IAS 1** (*Presentation of Financial Statements*) | Complete set of statements (Balance Sheet, P&L, Changes in Equity, Cash Flows, Notes), comparative periods, accurate Trial Balance, proper current vs. non-current classification. | Only Trial Balance & P&L exist (both materially defective via `LEFT JOIN` & currency-mixing bugs). Balance Sheet, Cash Flow, and Changes in Equity are absent. | `PARTIALLY IMPLEMENTED` | `HIGH` | `AUD-CRIT-02`, `AUD-CRIT-03`, `AUD-HIGH-07` |
| **IAS 2** (*Inventories*) | Inventories valued at lower of cost and NRV; perpetual inventory must recognize **COGS** (`DR 5050 / CR 1300`) upon sale and capitalize purchases (`DR 1300 / CR Cash or AP`). | `inventory_items` lacks `unit_cost` (`0001:645-658`). `record_inventory_transaction` (`operations/router.py:685-695`) posts `DR Cash/AR / CR 4300` ONLY—never credits `1300` or debits COGS; `STOCK_IN` posts zero GL entries. | `IMPLEMENTED BUT DEFECTIVE` | `HIGH` | `AUD-HIGH-09` |
| **IAS 7** (*Statement of Cash Flows*) | Direct or indirect classification of Operating, Investing (CapEx), and Financing (Equity/Loans) cash flows reconciling to `1101 + 1102 + 1103`. | Completely absent. | `MISSING` | `HIGH` | `AUD-HIGH-07` |
| **IAS 16** (*Property, Plant & Equipment*) | Capitalize qualifying CapEx to `1500`, track useful life/residual value in Fixed Asset Register, post systematic depreciation (`DR 5500 / CR 1590`), and derecognize on disposal. | Only GL `1500` account & CapEx budget class exist; zero Fixed Asset Register, capitalization workflow, accumulated depreciation, or depreciation engine. | `MISSING` | `HIGH` | `AUD-HIGH-10` |
| **IAS 19** (*Employee Benefits / Payroll*) | Recognize **gross** salary expense (`5200`), separate statutory tax/insurance withholdings (`2200`) from net salaries payable (`2150`), and clear payable on bank disbursement. | `post_payroll_journal` (`gl_service.py:412-443`) posts **net** salary only, credits **`2200 Taxes & Zakat Payable`** (`AUD-CRIT-01`), and has no settlement endpoint after accrual. | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `AUD-CRIT-01`, `AUD-HIGH-06` |
| **IAS 20** (*Government Grants*) | Distinguish `MINISTRY_GRANT` receivables (`1210`) & grant income (`4200`); defer conditional grants until conditions are met. | Clean separation of `1210` & `4200` on `MINISTRY_GRANT` invoices (`gl_service.py:348-358`), but zero conditional-grant deferral/amortization tracking. | `PARTIALLY IMPLEMENTED` | `MEDIUM` | `AUD-HIGH-08` |
| **IAS 21** (*Effects of Changes in Foreign Exchange Rates*) | Translate foreign transactions at transaction-date spot rate, aggregate GL in functional/base currency (`YER`), recognize realized FX gain/loss on settlement, and revalue period-end monetary balances. | `fx_rates` locked snapshot exists (`0003:19-40`), but GL reports sum raw mixed currencies (`AUD-CRIT-03`), verify & webhook drop FX rate (`AUD-HIGH-02`), and realized/unrealized FX gain/loss engine is completely absent (`AUD-HIGH-11`). | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `AUD-CRIT-03`, `AUD-HIGH-02`, `AUD-HIGH-11` |
| **IFRS 15** (*Revenue from Contracts with Customers*) | Recognize tuition revenue **over time** as educational services are delivered (defer upfront billing in `2100 Unearned Tuition` and amortize monthly to `4100`), and present scholarships/sibling discounts as **contra-revenue** (reduction of transaction price), not operating expense. | `post_invoice_journal` (`gl_service.py:348-364`) recognizes **100% of annual/term tuition upfront** into `4100` immediately on invoice creation (`2100` is unused), and debits discounts to `5100` (`EXPENSE`) rather than contra-revenue (`4190`), inflating both Revenue and Expenses. | `IMPLEMENTED BUT DEFECTIVE` | `HIGH` | `AUD-HIGH-08` |

---

## 3. Audit Committee Opinion on Financial Statement Reliability

Under current code, **none of the three implemented financial reports** (`Trial Balance`, `Income Statement`, `Budget vs. Actual`) can be relied upon by external auditors, school boards, ministry regulators, or shareholders:
1. `GET /api/v1/finance/reports/trial-balance` fails mathematical integrity when any `DRAFT`, `REVERSED`, multi-campus, future-dated, or foreign-currency entry exists (`AUD-CRIT-02`, `AUD-CRIT-03`).
2. `GET /api/v1/finance/reports/income-statement` overstates revenue upfront (IFRS 15), misclassifies scholarships as expenses, omits COGS (IAS 2) and depreciation (IAS 16), understates payroll to net (IAS 19), and mixes currencies (`AUD-CRIT-03`).
3. `GET /api/v1/finance/reports/budget-vs-actual` throws an unhandled PostgreSQL `UndefinedColumnError` on every call (`AUD-CRIT-05`).
