# 10 — Weighted Scoring Matrix & Master Gap Register

---

## 1. Mandatory Weighted Scoring Matrix (100% Total)

| # | Audit Category | Weight | Raw Score (/100) | Weighted Score | Classification | Primary Drivers of Deductions |
|---|---|---:|---:|---:|---|---|
| 1 | **General Ledger (GL)** | **15%** | **46** | **6.90** | `IMPLEMENTED BUT DEFECTIVE` | `AUD-CRIT-01` (`2200` collision), `AUD-CRIT-02` (TB `LEFT JOIN` bug), `AUD-CRIT-03` (currency mixing), `AUD-CRIT-04` (no PG balance/immutability triggers), `AUD-CRIT-07` (`reference_type` CHECK), `AUD-HIGH-01` (no manual JE/reversal). |
| 2 | **Accounts Receivable (AR) & Accounts Payable (AP)** | **12%** | **38** | **4.56** | `PARTIALLY IMPLEMENTED` | AR structurally strong (`PARENT` vs `MINISTRY_GRANT`, installments, row locks) minus `AUD-CRIT-06` (`guardians.phone`), `AUD-HIGH-03` (cross-currency), `AUD-MED-01` (no refunds/voids). **AP / 3-Way Match 100% `MISSING` (`AUD-CRIT-11`)**. |
| 3 | **Chart of Accounts (CoA)** | **10%** | **64** | **6.40** | `IMPLEMENTED BUT DEFECTIVE` | 27 bilingual rows seeded cleanly; deducted for `2200` collision (`AUD-CRIT-01`), missing AP/COGS/Accum Depr/Depr Exp/FX Gain-Loss accounts, `5100` Expense vs Contra-Revenue, no `allow_posting` flag, no CoA CRUD API. |
| 4 | **Cash, Bank & Campus Edge Sync** | **10%** | **42** | **4.20** | `IMPLEMENTED BUT DEFECTIVE` | Bank verification queue & HMAC webhooks strong; deducted for `AUD-CRIT-08` (broken Edge receipt & inventory SQL columns/status), `AUD-HIGH-16` (`edge_agent.py` drops deltas), `AUD-HIGH-02` (FX dropped), `AUD-HIGH-04` (no SoD), missing bank rec & cheque clearing. |
| 5 | **Internal Controls & Audit Trail** | **10%** | **50** | **5.00** | `PARTIALLY IMPLEMENTED` | DB-per-tenant, wildcard RBAC, JWT JTI revocation, `SET LOCAL` actor & immutable `audit_logs` strong; deducted for `AUD-CRIT-09` (UUID vs str ABAC lockout), `AUD-HIGH-04` (`approval_requests` dead table / no SoD), `AUD-HIGH-05` (`journal_lines` & 10 tables unaudited). |
| 6 | **Multi-Currency & FX** | **8%** | **44** | **3.52** | `IMPLEMENTED BUT DEFECTIVE` | `fx_rates` locked snapshot (`530.00 YER/USD`) & `NUMERIC(18,6)` strong; deducted for `AUD-CRIT-03` (TB/P&L/BvA mix currencies), `AUD-HIGH-02` (verify/webhook drop FX), `AUD-HIGH-03`, `AUD-HIGH-11` (zero IAS 21 FX gain/loss & revaluation). |
| 7 | **Budgeting (BvA)** | **8%** | **45** | **3.60** | `IMPLEMENTED BUT DEFECTIVE` | Canonical 2026–2027 dataset reconciles in dry-run; deducted for `AUD-CRIT-05` (`academic_years.name`/`is_active` crash in BvA & importer), `AUD-HIGH-14` (GL actual double-counting & `cost_class` missing `'REVENUE'`), `AUD-HIGH-15` (hardcoded UI). |
| 8 | **Fixed Assets & CapEx** | **6%** | **18** | **1.08** | `PARTIALLY IMPLEMENTED` | Only GL `1500` & `CAPEX` budget class exist; `AUD-HIGH-10` (zero Fixed Asset Register, capitalization, `1590`/`5500`, IAS 16 depreciation, or disposal). |
| 9 | **Equity & Custodian Clearing** | **6%** | **48** | **2.88** | `PARTIALLY IMPLEMENTED` | Sub-ledger tables & `GET /equity` read API exist; deducted for `AUD-CRIT-07` (CHECK blocks `EQUITY`/`CUSTODIAN`), `AUD-HIGH-13` (zero write/settlement APIs & seeded without GL entries), `AUD-HIGH-15` (fake UI settle button). |
| 10 | **Tax & Zakat** | **5%** | **16** | **0.80** | `PARTIALLY IMPLEMENTED` | Only GL `2200` (corrupted by `AUD-CRIT-01`) & `5210` budget lines exist; `AUD-HIGH-12` (zero tax/VAT/WHT/Zakat rate, calculation, or remittance engine). |
| 11 | **Financial Closing & Rollover** | **5%** | **5** | **0.25** | `MISSING` | `AUD-CRIT-12`: Zero `fiscal_periods`, zero closed-period lock, zero year-end closing entry to `3110 Retained Surplus`, zero academic year rollover. |
| 12 | **Testing & Verification** | **5%** | **22** | **1.10** | `IMPLEMENTED BUT DEFECTIVE` | `AUD-CRIT-13`: Pure helpers tested, but zero real PostgreSQL integration tests; inline mock math & detached chaos simulator masked all 10 runtime SQL/RBAC/sync defects. |
| | **TOTAL WEIGHTED SCORE** | **100%** | — | **40.29** | **HOLD GO-LIVE** | **Minimum Enterprise Go-Live Threshold: `>= 85.00` with ZERO `CRITICAL` findings.** |

**Score Verification Check:**  
`6.90 + 4.56 + 6.40 + 4.20 + 5.00 + 3.52 + 3.60 + 1.08 + 2.88 + 0.80 + 0.25 + 1.10 = 40.29 / 100.00` (Exact).

---

## 2. Master Gap Register (All 42 Audited Findings)

### 2.1 Critical Findings (`13`)

| ID | Domain | Classification | Severity | Evidence Path & Lines | Summary |
|---|---|---|---|---|---|
| `AUD-CRIT-01` | A, B, J, P | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `gl_service.py:51-52, 424-430`; `seed_tenant.py:18-19` | GL `2200` collision: `ACCOUNT_SALARIES_PAYABLE` and `ACCOUNT_TAXES_ZAKAT_PAYABLE` both `"2200"`. |
| `AUD-CRIT-02` | B, M | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `gl_service.py:507-513` | `compute_trial_balance` `LEFT JOIN` filter defect sums `DRAFT`, `REVERSED`, future, and cross-campus lines. |
| `AUD-CRIT-03` | B, F, I, M, O | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `gl_service.py:505-506, 582-583, 740-741` | TB, Income Statement & BvA sum raw transaction-currency `jl.debit`/`jl.credit` instead of `base_currency_amount`. |
| `AUD-CRIT-04` | B, N | `MISSING` | `CRITICAL` | `0001_init_tenant_schema.py:444-467` | No PG `DEFERRABLE` balance trigger (`SUM(debit)==SUM(credit)`), no GL immutability trigger, `ON DELETE CASCADE` on `journal_lines`. |
| `AUD-CRIT-05` | I | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `gl_service.py:654, 664-666`; `import_budget_xlsx.py:421-423` | Queries non-existent `academic_years.name` and `is_active` (schema has `name_en`, `name_ar`, `is_current`). |
| `AUD-CRIT-06` | C, E | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `finance/router.py:386`; `0001:180-191` | `_enqueue_fee_receipt_notification` queries non-existent `guardians.phone` (actual: `phone_primary`/`phone_whatsapp`). |
| `AUD-CRIT-07` | B, L | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `0001:448`; `gl_service.py:30-40`; `0003` | `journal_entries.reference_type` CHECK omits `'EQUITY'` and `'CUSTODIAN'`, blocking postings. |
| `AUD-CRIT-08` | E, P | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `cloud_sync_router.py:220-260, 610-644`; `0001:534-554, 645-687` | Edge sync `_apply_payment_receipt` & `_apply_inventory_transaction` use invalid columns/status (`reference_no`, `received_at`, missing `student_id`, `'PARTIALLY_PAID'`, `stock_qty`, `quantity`). |
| `AUD-CRIT-09` | N | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `security.py:108-112, 289`; `finance/hr/operations routers` | `assert_campus_access` compares `UUID` against `list[str]`, causing `403` for all campus-scoped staff on their own campus. |
| `AUD-CRIT-10` | Arch | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `tenancy.py:72-77, 95-101`; `docker-compose.prod.yml:37` | `asyncpg` omits `statement_cache_size=0` under PgBouncer `POOL_MODE: transaction`. |
| `AUD-CRIT-11` | D | `MISSING` | `CRITICAL` | `0001`, `0003`, `finance/router.py` | Entire Accounts Payable (AP), Vendor Master, PO, GRN, 3-Way Match & AP Payments missing. |
| `AUD-CRIT-12` | K | `MISSING` | `CRITICAL` | `0001`, `0003`, `gl_service.py` | Entire Fiscal Period Closing, Period Lock Guard, Year-End Retained Surplus Close & Academic Rollover missing. |
| `AUD-CRIT-13` | Test | `IMPLEMENTED BUT DEFECTIVE` | `CRITICAL` | `test_release_contracts.py:495-625`; `test_edge_sync_chaos.py:29-257` | Zero real PostgreSQL tests; inline mocked math & detached simulator missed all 10 live SQL/sync/RBAC bugs and asserted broken `stock_qty`. |

### 2.2 High Findings (`16`)

| ID | Domain | Classification | Severity | Evidence Path & Lines | Summary |
|---|---|---|---|---|---|
| `AUD-HIGH-01` | B | `MISSING` | `HIGH` | `gl_service.py`, `finance/router.py` | Missing Manual Journal Entry API, Journal Reversal service/endpoint, and GL Account Ledger detail drill-down. |
| `AUD-HIGH-02` | E, F | `IMPLEMENTED BUT DEFECTIVE` | `HIGH` | `finance/router.py:1593-1603, 1755-1765`; `cloud_sync_router.py:271-281` | `verify_bank_transfer_receipt`, webhook, and Edge sync drop `currency_code`/`fx_rate_used` when calling `post_receipt_journal`. |
| `AUD-HIGH-03` | C, F | `IMPLEMENTED BUT DEFECTIVE` | `HIGH` | `finance/router.py:1208-1237` | Receipt overpayment check compares raw amounts without verifying or converting currency vs. invoice currency. |
| `AUD-HIGH-04` | N | `MISSING` | `HIGH` | `0001:853-866`; `finance/router.py:1506-1581`; `hr/router.py:645-716` | `approval_requests` is a dead table with no DB self-approval CHECK; zero SoD on bank receipt verification or payroll GL posting. |
| `AUD-HIGH-05` | N | `PARTIALLY IMPLEMENTED` | `HIGH` | `0001:886-925` | Zero audit triggers on `journal_lines`, `gl_accounts`, `payroll_runs`, `payroll_items`, `staff_profiles`, `inventory_transactions`, `fx_rates`, `budget_lines`, `shareholders_equity`, `custodian_clearing_entries`, `fee_structures`. |
| `AUD-HIGH-06` | P, O | `IMPLEMENTED BUT DEFECTIVE` | `HIGH` | `hr/router.py:645-716`; `gl_service.py:412-443` | Payroll posts `total_net` only (violating gross-to-net IAS 19 accrual) and lacks a post-approval disbursement/settlement endpoint (`DR 2150 / CR 1102`). |
| `AUD-HIGH-07` | M, O | `MISSING` | `HIGH` | `finance/router.py`, `gl_service.py` | Missing Balance Sheet (IAS 1), Statement of Cash Flows (IAS 7), Statement of Changes in Equity, and AR Aging Report. |
| `AUD-HIGH-08` | C, O | `IMPLEMENTED BUT DEFECTIVE` | `HIGH` | `gl_service.py:348-364`; `seed_tenant.py:29` | IFRS 15 violation: 100% upfront tuition revenue recognition (no `2100` deferral) and scholarships posted to `5100` Expense instead of Contra-Revenue. |
| `AUD-HIGH-09` | P, O | `IMPLEMENTED BUT DEFECTIVE` | `HIGH` | `operations/router.py:606-707`; `gl_service.py:446-476`; `0001:645-658` | IAS 2 violation: `STUDENT_SALE` never posts COGS (`DR 5050 / CR 1300`), `STOCK_IN` posts no GL, `inventory_items` has no `unit_cost`. |
| `AUD-HIGH-10` | G, O | `MISSING` | `HIGH` | `0001`, `0003`, `seed_tenant.py` | IAS 16 Fixed Assets Register, capitalization workflow, `1590`/`5500` accounts, depreciation engine, and disposal missing. |
| `AUD-HIGH-11` | F, O | `MISSING` | `HIGH` | `gl_service.py`, `finance/router.py` | IAS 21 Realized/Unrealized FX Gain/Loss (`4400`/`5450`), period-end monetary revaluation, and FX rate management API missing. |
| `AUD-HIGH-12` | J | `MISSING` | `HIGH` | `0001`, `0003`, `finance/router.py` | Tax/VAT/WHT/Zakat calculation engine, rate table, Zakat base calculator, and remittance workflow missing. |
| `AUD-HIGH-13` | L | `PARTIALLY IMPLEMENTED` | `HIGH` | `import_budget_xlsx.py:521-603`; `finance/router.py:2027-2114` | Equity & Custodian Clearing sub-ledgers seeded without opening GL entries (47.3M YER sub-ledger vs. GL break) and lack write/settlement APIs. |
| `AUD-HIGH-14` | I | `IMPLEMENTED BUT DEFECTIVE` | `HIGH` | `gl_service.py:725, 745, 783-785`; `0003:53` | BvA double-counts GL actuals across categories sharing a `gl_code`; `budget_lines.cost_class` CHECK omits `'REVENUE'`. |
| `AUD-HIGH-15` | P | `IMPLEMENTED BUT DEFECTIVE` | `HIGH` | `SchoolAdminDashboard.tsx:54-73, 213-258`; `ParentStudentPortal.tsx:135-157` | UI-API contract breakages: Parent Portal hits `403`/`422`; Admin Verify sends `"VERIFIED"` instead of `"APPROVE"`; BvA/Equity/Custodian UI uses static mock state. |
| `AUD-HIGH-16` | E | `IMPLEMENTED BUT DEFECTIVE` | `HIGH` | `edge_agent.py:147-160`; `cloud_sync_router.py:596-648` | `edge_agent.py` drops Cloud delta `server_events` without applying them locally; Cloud routers do not enqueue `outbox_sync_events`; synced store sales skip GL. |

### 2.3 Medium (`9`) & Low (`4`) Findings

| ID | Domain | Classification | Severity | Evidence Path & Lines | Summary |
|---|---|---|---|---|---|
| `AUD-MED-01` | C | `MISSING` | `MEDIUM` | `finance/router.py` | No Credit Notes, Refunds, Overpayment credit wallet, or Invoice Voiding with reversing GL entry. |
| `AUD-MED-02` | H, L | `PARTIALLY IMPLEMENTED` | `MEDIUM` | `0001:444-467`; `0003:95-154`; `finance/router.py:2072` | `journal_lines` lacks grade/stage/gender/department cost-center FKs; missing DB `CHECK` on `custodian_clearing_entries` & `student_invoices`; `/equity` hardcodes `"YER"`. |
| `AUD-MED-03` | Arch, B | `IMPLEMENTED BUT DEFECTIVE` | `MEDIUM` | `gl_service.py`, `finance/hr/operations routers` | Financial API responses cast `Decimal` to IEEE-754 `float` instead of exact decimal strings. |
| `AUD-MED-04` | P | `PARTIALLY IMPLEMENTED` | `MEDIUM` | `operations/router.py:204-291, 453-486` | Library overdue fines and bus transport assignments are disconnected from AR invoicing and GL posting. |
| `AUD-MED-05` | P | `IMPLEMENTED BUT DEFECTIVE` | `MEDIUM` | `operations/router.py:637` | Inventory `ADJUSTMENT` always negates quantity (cannot perform positive stock count adjustments). |
| `AUD-MED-06` | E, F, M | `IMPLEMENTED BUT DEFECTIVE` | `MEDIUM` | `finance/router.py:1804, 1934` | WeasyPrint Fee Receipt PDF hardcodes `tenant.currency_code` instead of receipt `currency_code` and omits FX snapshot. |
| `AUD-MED-07` | Arch, N | `PARTIALLY IMPLEMENTED` | `MEDIUM` | `tenancy.py:28-29`; `security.py:29-35` | Hardcoded `CHANGE_ME_...` fallback secrets in `tenancy.py` and ephemeral per-worker JWT fallback in `security.py`. |
| `AUD-MED-08` | C, E | `IMPLEMENTED BUT DEFECTIVE` | `MEDIUM` | `0001:534`; `cloud_sync_router.py:260` | Invoice status enum diverges between DDL (`UNPAID`/`PARTIAL`/`PAID`/`CANCELLED`) and Spec/Sync (`ISSUED`/`PARTIALLY_PAID`/`VOIDED`). |
| `AUD-MED-09` | A, I | `MISSING` | `MEDIUM` | `0001:431-441`; `finance/router.py` | `gl_accounts` lacks `allow_posting` flag; no CoA CRUD API; no budget CRUD or spend encumbrance guard. |
| `AUD-LOW-01` | Arch | `IMPLEMENTED BUT DEFECTIVE` | `LOW` | `alembic_tenant/versions/0002_cms_comms_and_audit.sql` | Orphan raw `.sql` file sitting inside Alembic `versions/` outside `0001 -> 0003` chain. |
| `AUD-LOW-02` | Test, N | `PARTIALLY IMPLEMENTED` | `LOW` | `scripts/post_cutover_audit.py:409-415` | Post-cutover audit checks global raw `SUM(debit)==SUM(credit)` instead of per-entry `POSTED` base-currency parity. |
| `AUD-LOW-03` | P | `PARTIALLY IMPLEMENTED` | `LOW` | `SchoolAdminDashboard.tsx:816-817, 1150` | Next.js dashboard displays raw API endpoint paths in BvA subtitle and renders placeholder cards for HR/Transport/Library. |
| `AUD-LOW-04` | C | `MISSING` | `LOW` | `finance/router.py`, `worker.py` | No automated overdue installment late-fee schedule or dunning notification job. |
