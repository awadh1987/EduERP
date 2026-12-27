# 03 — Accounting Requirements Matrix / مصفوفة المتطلبات المحاسبية

**Status legend:** `IMPLEMENTED` · `PARTIALLY IMPLEMENTED` · `IMPLEMENTED BUT DEFECTIVE` · `MISSING` · `NOT VERIFIED` · `NOT APPLICABLE`
**Severity** is the business impact of the gap or defect for a live School ERP. It is `—` where the requirement is satisfactorily implemented or not applicable.
**Path abbreviations:** `gl` = `backend/app/modules/finance/gl_service.py`, `fin` = `backend/app/modules/finance/router.py`, `sub` = `backend/app/modules/finance/subledgers_router.py`, `pay` = `backend/app/modules/payments/service.py`, `mig000N` = `backend/alembic_tenant/versions/000N_*.py`, `UI` = `frontend/src/components/dashboard/SchoolAdminDashboard.tsx`.

---

## A. Financial Foundation & Accounting Configuration

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| A-01 | Chart of Accounts master (code, bilingual name, type) | IMPLEMENTED | — | `gl_accounts` mig0001 L431–440; seed `seed_tenant.py` L241–281 (41 accounts) |
| A-02 | CoA maintenance (create/edit/deactivate via API/UI) | MISSING | HIGH | No `INSERT/UPDATE gl_accounts` in any router; CoA is fixed at seed |
| A-03 | Account types with normal balance | PARTIALLY IMPLEMENTED | MEDIUM | 5 types CHECK; normal balance inferred in code `gl` L789; no explicit `normal_balance`, contra flag absent (1590/4190 handled implicitly) |
| A-04 | Account hierarchy (parent/child, roll-up) | IMPLEMENTED BUT DEFECTIVE | LOW | `parent_id` exists; 0004-inserted accounts (1590, 2010, 2150…) get `parent_id NULL` on fresh tenants; no roll-up reporting |
| A-05 | Header / non-posting accounts | IMPLEMENTED BUT DEFECTIVE | HIGH | `allow_posting` mig0004 L23–28 runs before seed; seed L480 inserts 1000–5000 with default TRUE, so headers are postable (ACC-H07) |
| A-06 | Control accounts (AR/AP/Payroll) protected from manual posting | MISSING | HIGH | `sub` L310 manual JE accepts 1200/2010/2150 |
| A-07 | Configurable auto-posting rules / account determination | MISSING | MEDIUM | Account codes hard-coded as constants `gl` L50–80; only fee-structure revenue account & gateway clearing account are configurable |
| A-08 | Default accounts per transaction type | PARTIALLY IMPLEMENTED | MEDIUM | Constants only; `PAYMENT_METHOD_ASSET_ACCOUNT` `gl` L82; duplicate constant 3110 for two purposes `gl` L64–65 |
| A-09 | Currency precision & rounding policy | IMPLEMENTED | — | `NUMERIC(14,2)`, `Decimal` + `ROUND_HALF_UP` `gl` L91–97; FX 6dp |
| A-10 | Base / functional currency per tenant | PARTIALLY IMPLEMENTED | MEDIUM | `tenant.currency_code` used in most routes; hard-coded `YER` in reports (`gl` L806), sync (`cloud_sync_router.py` L258,264), AP aging |
| A-11 | Fiscal years / periods master | PARTIALLY IMPLEMENTED | HIGH | `fiscal_periods` mig0004 L299–317; no fiscal-year entity, no overlap constraint, not campus-scoped, no generator |
| A-12 | Accounting dimensions (campus, grade, department, cost center) | PARTIALLY IMPLEMENTED | MEDIUM | `journal_entries.campus_id` only; `journal_lines.program_grade_id` (mig0004) never populated |
| A-13 | Sequential, gap-controlled document numbering | MISSING | MEDIUM | Random suffix `uuid4().hex` for JE `gl` L308, invoices `fin` L846, receipts, bills, POs |
| A-14 | Multi-entity / legal-entity configuration | NOT APPLICABLE | — | Database-per-tenant = one legal entity per school DB (see Domain M) |

## B. General Ledger

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| B-01 | Balanced double-entry enforcement (DR = CR) | IMPLEMENTED | — | `validate_balanced_lines` `gl` L159; DB deferred trigger mig0004 L120–181 (txn and base currency) |
| B-02 | Manual journal entry | IMPLEMENTED BUT DEFECTIVE | CRITICAL | `POST /finance/journals` `sub` L310 posts directly, with no draft, approval or attachment (ACC-C05) |
| B-03 | Draft / park journal | MISSING | HIGH | Status `DRAFT` allowed in schema but no API creates or edits drafts |
| B-04 | Journal approval workflow (maker-checker) | IMPLEMENTED BUT DEFECTIVE | CRITICAL | Workflow `PRIV_MANUAL_JOURNAL` seeded, but `execute_approved_entity_db` only validates and never posts (`approvals/wiring.py` L431–462); direct endpoint bypasses it |
| B-05 | Recurring journals | MISSING | MEDIUM | No scheduler/template |
| B-06 | Reversing journals (auto-reverse next period) | MISSING | MEDIUM | Only manual reversal |
| B-07 | Journal reversal (mirror entry) | IMPLEMENTED BUT DEFECTIVE | CRITICAL | `reverse_journal_entry` `gl` L393 flags original `REVERSED`; reports use `status='POSTED'`, so reversal is double-counted (ACC-C01) |
| B-08 | Accrual / adjustment journals | MISSING | MEDIUM | No accrual type or auto-reversal |
| B-09 | Opening balances import | IMPLEMENTED BUT DEFECTIVE | MEDIUM | Only `scripts/import_budget_xlsx.py` L650–750: direct INSERTs bypass GL service and period lock; credits AR 1200 without subledger |
| B-10 | General Ledger / account ledger report (running balance) | MISSING | HIGH | No endpoint returns journal lines per account |
| B-11 | Journal listing with lines | PARTIALLY IMPLEMENTED | MEDIUM | `GET /finance/journals` `fin` L2557 returns headers only, capped at 200 |
| B-12 | Trial balance | IMPLEMENTED BUT DEFECTIVE | CRITICAL | `compute_trial_balance` `gl` L739: reversal double-count; excludes inactive accounts (`ga.is_active=TRUE` L770) |
| B-13 | Suspense / clearing accounts | PARTIALLY IMPLEMENTED | LOW | 1103 gateway clearing, 1150 custodian clearing; no suspense account or clearing workflow |
| B-14 | GL reconciliation (subledger vs control) | MISSING | HIGH | No AR/AP/inventory/asset to GL reconciliation report |
| B-15 | Audit trail on journals | IMPLEMENTED | — | `trg_audit_journal_entries`, `trg_audit_journal_lines`; `created_by` on header |
| B-16 | Immutable posted journals | IMPLEMENTED | — | mig0004 L183–245 triggers; FK RESTRICT |
| B-17 | Posting date vs document date separation | MISSING | MEDIUM | Auto postings use `date.today()` (`fin` L912, L1640, L2120) |
| B-18 | Multi-line base-currency rounding difference handling | IMPLEMENTED BUT DEFECTIVE | MEDIUM | Per-line conversion can leave base imbalance; trigger rejects instead of posting a rounding line (ACC-M06) |

## C. Accounts Receivable & School Tuition Billing

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| C-01 | Per-grade fee structures | IMPLEMENTED | — | `fee_structures.program_grade_id` mig0001 L479; `POST /fee-structures` `fin` L455; UI create/edit |
| C-02 | Fee categories (tuition, transport, books, etc.) with revenue mapping | IMPLEMENTED BUT DEFECTIVE | MEDIUM | `revenue_account_id` honored only in batch; UI never sends it; single invoices always 4100 (ACC-M02) |
| C-03 | Public-sector zero-tuition rule | IMPLEMENTED | — | `fin` L466–474 |
| C-04 | Multi-part installment schedules | IMPLEMENTED BUT DEFECTIVE | MEDIUM | `fin` L587; sums to 100%; regeneration deletes prior schedule (L641) with no versioning |
| C-05 | Per-student pricing overrides | PARTIALLY IMPLEMENTED | MEDIUM | Single invoice takes manual `gross_amount`; no stored per-student price list |
| C-06 | Scholarships / grants (percent or fixed) | IMPLEMENTED | — | `scholarships_and_grants`; `_calculate_discount_for_student` `fin` L321 |
| C-07 | Sibling discount automation | IMPLEMENTED | LOW | Auto for PRIVATE when guardian has 2+ active students; applied to every fee category |
| C-08 | Multiple/stacked discounts | MISSING | LOW | One grant per invoice |
| C-09 | Discount accounting as contra-revenue | IMPLEMENTED BUT DEFECTIVE | MEDIUM | Posted DR 5100 expense (`gl` L521); 4190 contra exists but unused (ACC-M01) |
| C-10 | Student invoice creation | IMPLEMENTED | — | `POST /invoices` `fin` L785, idempotent; UI "Issue invoice" |
| C-11 | Batch invoice generation per grade/installment | IMPLEMENTED BUT DEFECTIVE | CRITICAL | `fin` L942: recognizes revenue for **all** installments at generation date (ACC-C04); no UI |
| C-12 | Invoice line items | MISSING | MEDIUM | Single-amount header; `fee_structure_id` not stored |
| C-13 | Draft → Issue workflow | IMPLEMENTED | — | `POST /invoices/{id}/issue` `fin` L1188 + state machine |
| C-14 | Invoice void with approval | IMPLEMENTED BUT DEFECTIVE | HIGH | `fin` L1344; voids PARTIALLY_PAID invoices without handling receipts (ACC-H01); approval cross-check flaws (ACC-M08) |
| C-15 | Credit notes | MISSING | HIGH | — |
| C-16 | Debit notes / supplementary charges | MISSING | MEDIUM | — |
| C-17 | Receipt collection (cash, cheque, transfer, gateway, wallet) | IMPLEMENTED | — | `POST /receipts` `fin` L1474, `FOR UPDATE`, overpayment blocked |
| C-18 | Partial payment allocation | PARTIALLY IMPLEMENTED | MEDIUM | Per single invoice only; no multi-invoice / FIFO allocation |
| C-19 | Bank-transfer proof & verification queue | IMPLEMENTED | — | `fin` L1677, L1789, L1845; SoD submitter is not the verifier |
| C-20 | Online gateway receipts | IMPLEMENTED BUT DEFECTIVE | CRITICAL | `fin` L1986 & `pay` L1609: no invoice-status check, FX defects (ACC-C06) |
| C-21 | Advances / unapplied cash / customer deposits | MISSING | HIGH | Receipts require an invoice; 2300 Security Deposits unused |
| C-22 | Refunds | MISSING | HIGH | `REFUND` reference type exists; no flow |
| C-23 | AR aging | IMPLEMENTED BUT DEFECTIVE | MEDIUM | `compute_ar_aging` `gl` L955 from invoices, not reconciled to GL 1200; historical-rate base |
| C-24 | Customer / guardian statement of account | MISSING | HIGH | — |
| C-25 | Bad-debt provision / write-off (IFRS 9 ECL) | MISSING | HIGH | — |
| C-26 | Late fee assessment | MISSING | MEDIUM | `late_fee_amount` stored, never applied (ACC-M03) |
| C-27 | Revenue recognition over service period | MISSING | CRITICAL | 2100 Unearned Tuition unused (ACC-C04) |
| C-28 | Ministry grant receivable (public sector) | IMPLEMENTED | — | 1210 / 4400 via `funding_source` |
| C-29 | Fee receipt PDF (bilingual) | IMPLEMENTED | — | `GET /receipts/{id}/pdf` `fin` L2184 |
| C-30 | Receipt notifications | IMPLEMENTED | — | WhatsApp template enqueue `fin` L401 |
| C-31 | Dunning / payment reminders | PARTIALLY IMPLEMENTED | LOW | `FEE_REMINDER` template seeded; no scheduler found for student invoices |
| C-32 | Fee clearance holds (exams) | IMPLEMENTED | — | `remote_exams/router.py` L222, L740 |
| C-33 | Admission / registration fee auto-billing | MISSING | MEDIUM | SIS admission approval creates no invoice |
| C-34 | Receipt void / reversal | IMPLEMENTED BUT DEFECTIVE | HIGH | Only via approval engine `RECEIPT_VOID`, which never posts (ACC-C03) |

## D. Accounts Payable

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| D-01 | Vendor master | IMPLEMENTED | — | `POST/GET /ap/vendors` `sub` L723 |
| D-02 | Vendor edit/deactivate, bank details | MISSING | MEDIUM | No update endpoint |
| D-03 | Purchase orders | IMPLEMENTED BUT DEFECTIVE | MEDIUM | `sub` L781: issued immediately, no approval (`approved_by` never set) |
| D-04 | Goods received notes | IMPLEMENTED BUT DEFECTIVE | LOW | `sub` L867: partial receipt sets PO `RECEIVED` |
| D-05 | Vendor bill / purchase invoice | IMPLEMENTED | — | `POST /ap/invoices` `sub` L942 posts DR expense / CR 2010 |
| D-06 | 3-way match | IMPLEMENTED BUT DEFECTIVE | HIGH | `validate_three_way_match` `sub` L59; the same GRN can be billed repeatedly (ACC-H09) |
| D-07 | Duplicate vendor-invoice detection | MISSING | HIGH | No UNIQUE (vendor_id, vendor_invoice_ref) mig0004 L391 |
| D-08 | Debit / credit notes from vendors | MISSING | MEDIUM | — |
| D-09 | Payment vouchers | IMPLEMENTED | — | `POST /ap/invoices/{id}/pay` `sub` L1081, idempotent |
| D-10 | Payment SoD (creator is not payer) | IMPLEMENTED | — | `sub` L1124–1128 |
| D-11 | Payment approval / release workflow | MISSING | HIGH | Payer is the "approver" (`approved_by = current_user`) |
| D-12 | Vendor advances / prepayments | MISSING | MEDIUM | — |
| D-13 | Payment scheduling / runs | MISSING | MEDIUM | — |
| D-14 | AP aging | IMPLEMENTED BUT DEFECTIVE | LOW | `sub` L1222: base-currency default YER, no vendor detail |
| D-15 | Vendor statements | MISSING | MEDIUM | — |
| D-16 | Withholding tax | MISSING | MEDIUM | — |
| D-17 | Input VAT recoverable | MISSING | HIGH | Tax capitalized into expense `sub` L961, L1057 (ACC-H10) |
| D-18 | Bill void / cancellation | MISSING | MEDIUM | `VOID` status in CHECK, no endpoint |
| D-19 | AP UI | MISSING | HIGH | No frontend calls to `/ap/*` |

## E. Cash & Bank Management

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| E-01 | Bank & cash account master | MISSING | CRITICAL | Single GL 1101/1102/1103; no `bank_accounts` table |
| E-02 | Inter-account transfers | MISSING | HIGH | Only via manual JE |
| E-03 | Cheque register / PDC lifecycle | MISSING | HIGH | CHEQUE posts directly to bank 1102 |
| E-04 | Bank reconciliation | MISSING | CRITICAL | — |
| E-05 | Bank statement import & auto-matching | MISSING | HIGH | — |
| E-06 | Petty cash / imprest | MISSING | MEDIUM | — |
| E-07 | Cashier session / till close | MISSING | MEDIUM | — |
| E-08 | Custodian / collector clearing | IMPLEMENTED | — | `sub` L483 settle (DR bank / CR 1150) |
| E-09 | Cash-flow forecasting | MISSING | MEDIUM | — |
| E-10 | Gateway clearing settlement (1103 → bank) | MISSING | HIGH | 1103 accumulates; no settlement/fee posting |

## F. Multi-Currency

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| F-01 | Base/functional currency | PARTIALLY IMPLEMENTED | MEDIUM | Tenant currency; hard-coded YER in places |
| F-02 | Presentation currency translation | PARTIALLY IMPLEMENTED | LOW | BvA/equity divide by USD rate; no IAS 21 translation |
| F-03 | FX rate table (historical, effective-dated, locked) | IMPLEMENTED | — | `fx_rates` mig0003 L23–36 |
| F-04 | FX rate maintenance API/UI | MISSING | HIGH | Only via `scripts/import_budget_xlsx.py` L441 |
| F-05 | Transaction FX snapshot per document/line | IMPLEMENTED | — | `currency_code, fx_rate_used, base_currency_amount` on invoices, receipts, lines |
| F-06 | Missing-rate handling | IMPLEMENTED BUT DEFECTIVE | HIGH | `resolve_locked_fx_rate` returns 530 for **any** pair `gl` L149 (ACC-H11) |
| F-07 | Realized FX gain/loss on settlement | MISSING | HIGH | 4410/5450 never used for FX |
| F-08 | Unrealized revaluation of monetary items | MISSING | HIGH | `FX_REVAL` type allowed, never generated |
| F-09 | FX on gateway webhooks | IMPLEMENTED BUT DEFECTIVE | CRITICAL | `pay` L1906–1917 omits `fx_rate_used` (defaults 1.0) |
| F-10 | Multi-currency rounding | IMPLEMENTED BUT DEFECTIVE | MEDIUM | See B-18 |

## G. Fixed Assets

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| G-01 | Asset register | IMPLEMENTED | — | `fixed_assets` mig0004 L447–476 |
| G-02 | Asset categories with GL/depreciation policy | MISSING | MEDIUM | Free-text `category`; always 1500 IT (`sub` L1351) |
| G-03 | Acquisition & capitalization posting | IMPLEMENTED | — | `POST /fixed-assets` `sub` L1280 |
| G-04 | Capitalization from AP bill / CWIP | MISSING | MEDIUM | Separate, unlinked postings (double-count risk) |
| G-05 | Straight-line depreciation | IMPLEMENTED BUT DEFECTIVE | MEDIUM | `compute_monthly_depreciation` `sub` L101; no pro-rata; any `period_month` accepted (future months) |
| G-06 | Other methods (DDB, units) | MISSING | LOW | — |
| G-07 | Depreciation posting run, idempotent | IMPLEMENTED | — | UNIQUE (asset_id, period_month) |
| G-08 | Transfer between campuses | MISSING | LOW | — |
| G-09 | Disposal with gain/loss | IMPLEMENTED BUT DEFECTIVE | HIGH | Gain/loss to FX accounts 4410/5450 `sub` L1522–1525 (ACC-H13); no catch-up depreciation |
| G-10 | Revaluation (IAS 16 model) | MISSING | LOW | — |
| G-11 | Impairment (IAS 36) | MISSING | LOW | — |
| G-12 | Asset register report / NBV schedule | MISSING | MEDIUM | No GET endpoint |
| G-13 | Fixed-asset UI | MISSING | HIGH | — |

## H. Cost & Management Accounting

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| H-01 | Cost centers / departments | MISSING | MEDIUM | — |
| H-02 | Profit centers / campus P&L | PARTIALLY IMPLEMENTED | LOW | `campus_id` filter on IS/TB |
| H-03 | Grade/program dimension on postings | IMPLEMENTED BUT DEFECTIVE | MEDIUM | Column exists; never populated |
| H-04 | Cost allocation (overheads) | MISSING | MEDIUM | — |
| H-05 | Variance analysis | PARTIALLY IMPLEMENTED | LOW | BvA variance only |
| H-06 | Cost per student / grade profitability | MISSING | MEDIUM | — |

## I. Budgeting & Financial Planning

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| I-01 | Annual budget lines by GL / campus / month | IMPLEMENTED BUT DEFECTIVE | HIGH | `POST /budgets` `fin` L2599: ANNUAL breaks CHECK (mig0003 L54); USD stored as base at 1.0; silent fallback GL/campus (L2608–2611) |
| I-02 | Department / cost-center budgets | MISSING | MEDIUM | — |
| I-03 | Budget approval workflow | MISSING | MEDIUM | — |
| I-04 | Budget versions / revisions | MISSING | MEDIUM | PATCH overwrites; DELETE hard-deletes |
| I-05 | Budget control (block/warn on commitment) | MISSING | MEDIUM | AP bills and POs do not check budget |
| I-06 | Actual vs budget report | IMPLEMENTED | LOW | `compute_budget_vs_actual` `gl` L1050 (affected by C01) |
| I-07 | Overrun / shortfall alerts | PARTIALLY IMPLEMENTED | LOW | Warnings in report payload only; no notification |
| I-08 | Forecasting / reforecast | MISSING | LOW | — |
| I-09 | Budget import (XLSX) | IMPLEMENTED | — | `scripts/import_budget_xlsx.py` |
| I-10 | Budget UI | IMPLEMENTED | — | UI BvA module with CRUD |

## J. Tax Management

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| J-01 | Tax codes / rates master (effective-dated) | MISSING | HIGH | — |
| J-02 | Output VAT on taxable school fees | MISSING | MEDIUM | Applicability depends on jurisdiction; no capability |
| J-03 | Input VAT on purchases | MISSING | HIGH | ACC-H10 |
| J-04 | Withholding tax (vendors/payroll) | MISSING | MEDIUM | Payroll deductions lumped into 2200 (ACC-H12) |
| J-05 | Exemptions | MISSING | LOW | — |
| J-06 | Tax returns & reconciliation | MISSING | MEDIUM | — |
| J-07 | Zakat computation | MISSING | LOW | 2200/5210 accounts only |
| J-08 | Income tax (IAS 12) | NOT APPLICABLE | — | Many schools are non-profit/exempt; becomes required for for-profit operators |
| J-09 | SaaS VAT invoice (platform → school) | IMPLEMENTED | — | `billing/service.py` L346 (control plane, out of school GL) |

## K. Financial Closing & Fiscal Year

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| K-01 | Period open / soft-close / lock | IMPLEMENTED | — | `sub` L1647; posting guard `gl` L248 |
| K-02 | Posting rejected when no period exists | MISSING | HIGH | `if not period: return` `gl` L265 (ACC-H06) |
| K-03 | Period reopen with approval | MISSING | MEDIUM | — |
| K-04 | Month-end checklist (depreciation, accruals, pending receipts, recon) | MISSING | MEDIUM | Close only checks a tenant-wide TB, which is always balanced |
| K-05 | Year-end P&L closing to retained earnings | IMPLEMENTED BUT DEFECTIVE | HIGH | `sub` L1697 (ACC-H05) |
| K-06 | Retained earnings account distinct from contributions | IMPLEMENTED BUT DEFECTIVE | HIGH | 3110 = "Shareholder Contributions & Retained Surplus" `gl` L64–65 |
| K-07 | Opening balance carry-forward | NOT APPLICABLE | — | Cumulative balance-sheet design; no carry-forward entry required |
| K-08 | Post-closing trial balance | MISSING | MEDIUM | IS includes closing JE, so P&L for closed year shows 0 |
| K-09 | Campus-scoped close | IMPLEMENTED BUT DEFECTIVE | HIGH | Close posts for 1 campus but locks all periods of the academic year `sub` L1755–1768 |
| K-10 | Closing-period posting permissions | PARTIALLY IMPLEMENTED | MEDIUM | `finance.periods.write` (given to ACCOUNTANT) |
| K-11 | Prevent changes to locked periods via reversals | IMPLEMENTED BUT DEFECTIVE | CRITICAL | Status flip on original alters locked-period reports (ACC-C01) |

## L. Financial Statements & Reporting

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| L-01 | Trial Balance | IMPLEMENTED BUT DEFECTIVE | CRITICAL | API only; C01, M07 |
| L-02 | Balance Sheet / SoFP | IMPLEMENTED BUT DEFECTIVE | HIGH | `gl` L902; API only; no classification current/non-current; C01 |
| L-03 | Income Statement / P&L | IMPLEMENTED BUT DEFECTIVE | HIGH | `gl` L814; includes CLOSING; C01 |
| L-04 | Cash Flow Statement (IAS 7) | MISSING | HIGH | — |
| L-05 | Statement of Changes in Equity | MISSING | HIGH | — |
| L-06 | Notes / disclosures | MISSING | MEDIUM | — |
| L-07 | AR aging | IMPLEMENTED BUT DEFECTIVE | MEDIUM | C-23 |
| L-08 | AP aging | IMPLEMENTED BUT DEFECTIVE | LOW | D-14 |
| L-09 | Bank reconciliation report | MISSING | CRITICAL | E-04 |
| L-10 | Drill-down to journal and source document | MISSING | HIGH | `reference_type/reference_id` stored but no drill API |
| L-11 | Excel / PDF export of statements | MISSING | MEDIUM | Only fee-receipt PDF |
| L-12 | Comparative periods | MISSING | MEDIUM | — |
| L-13 | Budget vs actual | IMPLEMENTED | LOW | I-06 |
| L-14 | Statements UI | MISSING | HIGH | No UI for TB/BS/IS/aging |
| L-15 | Equity / custodian register view | IMPLEMENTED BUT DEFECTIVE | MEDIUM | `GET /equity` `fin` L2423 from off-ledger tables; not reconciled to 3100/1150 |

## M. Consolidation & Multi-Company / Multi-Campus

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| M-01 | Multi-campus within one entity | PARTIALLY IMPLEMENTED | LOW | `campus_id` on JE; reports filterable |
| M-02 | Multi-company (group of schools) | MISSING | MEDIUM | Each tenant is an isolated DB; no group ledger |
| M-03 | Inter-campus / inter-company transactions & eliminations | MISSING | MEDIUM | — |
| M-04 | Consolidated statements across tenants | MISSING | MEDIUM | — |
| M-05 | Campus-balanced entries (due-to/due-from) | MISSING | LOW | Single `campus_id` per JE |

## N. Internal Control & Financial Governance

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| N-01 | RBAC permissions on finance endpoints | IMPLEMENTED | — | `require_permission` `security.py` L545 on all finance routes |
| N-02 | Campus ABAC | IMPLEMENTED BUT DEFECTIVE | HIGH | Optional `campus_id` lets campus-scoped users see all (ACC-H08) |
| N-03 | Segregation of duties (bank verify, AP pay, payroll post) | IMPLEMENTED | — | `fin` L1879, `sub` L1124, `hr/router.py` L795 |
| N-04 | Maker-checker on approvals | IMPLEMENTED | — | DB CHECK `chk_approval_maker_checker` mig0004 L270 |
| N-05 | Multi-level approvals with amount limits | IMPLEMENTED BUT DEFECTIVE | CRITICAL | Seeded thresholds; not enforced on direct endpoints; execution posts nothing (ACC-C03) |
| N-06 | Manual JE approval | MISSING | CRITICAL | ACC-C05 |
| N-07 | Period-lock permission separation | PARTIALLY IMPLEMENTED | MEDIUM | ACCOUNTANT has `finance.periods.*` |
| N-08 | Immutable posted journals | IMPLEMENTED | — | B-16 |
| N-09 | Audit trail with actor | IMPLEMENTED | LOW | Triggers + `set_config('app.current_user_id')` `security.py` L363 |
| N-10 | Duplicate prevention (idempotency) | IMPLEMENTED | — | UNIQUE idempotency keys |
| N-11 | Duplicate vendor bill prevention | MISSING | HIGH | D-07 |
| N-12 | Approval for fee structure / discount / budget / equity changes | MISSING | MEDIUM | Direct CRUD |
| N-13 | Financial transaction limits per user/role | MISSING | MEDIUM | — |
| N-14 | Webhook authenticity | IMPLEMENTED | — | HMAC + timestamp `fin` L77; per-tenant adapter verification `pay` |
| N-15 | Sensitive data encryption (payout accounts) | IMPLEMENTED | — | Fernet vault `pay` L97 |

## O. Accounting Standards & Compliance (summary; detail in file 09)

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| O-01 | IAS 1 presentation | PARTIALLY IMPLEMENTED | HIGH | No SoCE, notes, current/non-current |
| O-02 | IAS 2 inventories (books/uniforms) | PARTIALLY IMPLEMENTED | MEDIUM | COGS at item `unit_cost`; no costing method, NRV |
| O-03 | IAS 7 cash flows | MISSING | HIGH | — |
| O-04 | IAS 8 policies / errors (prior-period adj.) | MISSING | MEDIUM | — |
| O-05 | IAS 10 events after reporting period | NOT APPLICABLE | — | Disclosure process, not a system feature (soft-close supports adjusting entries) |
| O-06 | IAS 12 income taxes | NOT APPLICABLE | — | Conditional on for-profit status |
| O-07 | IAS 16 PP&E | PARTIALLY IMPLEMENTED | MEDIUM | G-domain gaps |
| O-08 | IAS 19 employee benefits (EOSB, leave accrual) | MISSING | HIGH | No end-of-service or leave accrual |
| O-09 | IAS 21 FX | IMPLEMENTED BUT DEFECTIVE | HIGH | F-domain |
| O-10 | IAS 36 impairment | MISSING | LOW | — |
| O-11 | IAS 37 provisions | MISSING | LOW | — |
| O-12 | IFRS 9 ECL on receivables | MISSING | HIGH | — |
| O-13 | IFRS 15 revenue | IMPLEMENTED BUT DEFECTIVE | CRITICAL | C-27 |
| O-14 | IFRS 16 leases (buses, buildings) | MISSING | MEDIUM | — |

## P. ERP Financial Integration (detail in file 06)

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| P-01 | Admissions → registration fee invoice | MISSING | MEDIUM | — |
| P-02 | Tuition invoices → GL | IMPLEMENTED BUT DEFECTIVE | CRITICAL | C-04 timing |
| P-03 | Receipts → GL | IMPLEMENTED | — | `post_receipt_journal` `gl` L541 |
| P-04 | Payroll accrual → GL (HR) | IMPLEMENTED BUT DEFECTIVE | HIGH | `hr/router.py` L760; deductions to 2200 (ACC-H12) |
| P-05 | Payroll disbursement → GL (HR route) | IMPLEMENTED | — | `hr/router.py` L854 DR 2150 |
| P-06 | Payroll disbursement → GL (payouts route) | IMPLEMENTED BUT DEFECTIVE | CRITICAL | `pay` L2109 DR 2100 (ACC-C02) |
| P-07 | Inventory sale & stock-in → GL | IMPLEMENTED | LOW | `operations/router.py` L607; credit sales hit 1200 |
| P-08 | Canteen wallet top-up / spend → GL | IMPLEMENTED BUT DEFECTIVE | HIGH | Gateway top-up CR 2150; POS spend not posted (ACC-H02) |
| P-09 | Transport fees → billing/GL | MISSING | MEDIUM | No billing from assignments |
| P-10 | Library fines → AR/GL | IMPLEMENTED BUT DEFECTIVE | HIGH | No JE/invoice despite POSTED (ACC-H03) |
| P-11 | Expenses (non-PO) → GL | PARTIALLY IMPLEMENTED | LOW | `DIRECT_EXPENSE` AP bills |
| P-12 | Banking / gateway settlement → GL | PARTIALLY IMPLEMENTED | HIGH | Receipts to 1103; no settlement |
| P-13 | Edge (offline campus) receipts → GL | IMPLEMENTED | MEDIUM | `cloud_sync_router.py` L338; base YER hard-coded |
| P-14 | SaaS billing (platform) → ledger | NOT APPLICABLE | — | Platform-side revenue lives in the control plane, outside the school's books |
| P-15 | Remote exam / registration online fees | IMPLEMENTED BUT DEFECTIVE | LOW | Credited to 4100 Tuition |
| P-16 | Approval-engine financial actions → GL | IMPLEMENTED BUT DEFECTIVE | CRITICAL | ACC-C03 |

## Q. Technical Integrity, UI/UX & Testing

| ID | Requirement | Status | Severity | Evidence / Notes |
|---|---|---|---|---|
| Q-01 | Decimal arithmetic in services | IMPLEMENTED | — | `gl` L91–97 |
| Q-02 | Decimal-safe API contracts | IMPLEMENTED BUT DEFECTIVE | MEDIUM | Responses `float(...)`; budget/shareholder inputs `float` (ACC-M09) |
| Q-03 | Atomic posting (document + JE in one transaction) | IMPLEMENTED | — | Single session + commit; deferred trigger |
| Q-04 | Row-level concurrency on balances | IMPLEMENTED | — | `FOR UPDATE` on invoices, bills, assets, payroll runs |
| Q-05 | Optimistic concurrency / version columns | MISSING | LOW | — |
| Q-06 | Idempotent posting | IMPLEMENTED | — | Idempotency keys; depreciation UNIQUE |
| Q-07 | Transactional outbox for financial events | PARTIALLY IMPLEMENTED | LOW | Only finance webhook writes `outbox_sync_events` |
| Q-08 | Schema ↔ runtime contract consistency | IMPLEMENTED BUT DEFECTIVE | HIGH | Equity endpoint CHECK mismatch (ACC-H04); budget ANNUAL (ACC-H14) |
| Q-09 | DB constraints & indexes on finance tables | IMPLEMENTED | — | CHECKs, FKs, indexes mig0001/0003/0004 |
| Q-10 | Multi-tenant isolation | IMPLEMENTED | — | DB-per-tenant `core/tenancy.py` |
| Q-11 | Finance UI completeness | MISSING | HIGH | About 25% of finance endpoints have UI (ACC-H17) |
| Q-12 | Unit tests for domain logic | IMPLEMENTED | — | 55 tests pass |
| Q-13 | DB-backed integration tests | MISSING | HIGH | ACC-H18 |
| Q-14 | E2E finance UI tests | MISSING | MEDIUM | `frontend/tests/smoke.spec.ts` is route rendering only |
| Q-15 | Audit actor persistence across commits | NOT VERIFIED | LOW | `SET LOCAL` is transaction-scoped; multi-commit flows unverified |
| Q-16 | Production DB trigger presence at runtime | NOT VERIFIED | MEDIUM | Migrations define them; live DB not inspected (read-only rule) |
| Q-17 | PgBouncer / prepared-statement safety | NOT VERIFIED | LOW | Out of audit execution scope |
| Q-18 | Backup / restore of financial data | NOT VERIFIED | LOW | Scripts present (`backend/scripts/verify_restore_drill.py`); not executed |
| Q-19 | Audit actor bound to finance mutations | IMPLEMENTED | — | `get_current_user` binds `app.current_user_id` |
| Q-20 | Error handling for invalid idempotency header | IMPLEMENTED BUT DEFECTIVE | LOW | `sub` L1091 `UUID()` raises 500 (ACC-L01) |
| Q-21 | Payroll monetary rounding | IMPLEMENTED | — | `hr/router.py` L611–618 quantized |
| Q-22 | Late-binding of tenant currency in reports | NOT APPLICABLE | — | Covered under F-01 / A-10 |
| Q-23 | Offline edge financial replay safety | IMPLEMENTED | — | `ON CONFLICT DO NOTHING` + overpayment guard |

---

## Classification Totals

| Status | Count |
|---|---:|
| IMPLEMENTED | 55 |
| PARTIALLY IMPLEMENTED | 24 |
| IMPLEMENTED BUT DEFECTIVE | 51 |
| MISSING | 101 |
| NOT VERIFIED | 4 |
| NOT APPLICABLE | 7 |
| **Total** | **242** |

### Per-domain distribution

| Domain | Impl. | Partial | Defective | Missing | Not Verified | N/A | Total |
|---|---:|---:|---:|---:|---:|---:|---:|
| A | 2 | 5 | 2 | 4 | 0 | 1 | 14 |
| B | 3 | 2 | 6 | 7 | 0 | 0 | 18 |
| C | 12 | 3 | 8 | 11 | 0 | 0 | 34 |
| D | 4 | 0 | 4 | 11 | 0 | 0 | 19 |
| E | 1 | 0 | 0 | 9 | 0 | 0 | 10 |
| F | 2 | 2 | 3 | 3 | 0 | 0 | 10 |
| G | 3 | 0 | 2 | 8 | 0 | 0 | 13 |
| H | 0 | 2 | 1 | 3 | 0 | 0 | 6 |
| I | 3 | 1 | 1 | 5 | 0 | 0 | 10 |
| J | 1 | 0 | 0 | 7 | 0 | 1 | 9 |
| K | 1 | 1 | 4 | 4 | 0 | 1 | 11 |
| L | 1 | 0 | 6 | 8 | 0 | 0 | 15 |
| M | 0 | 1 | 0 | 4 | 0 | 0 | 5 |
| N | 8 | 1 | 2 | 4 | 0 | 0 | 15 |
| O | 0 | 3 | 2 | 7 | 0 | 2 | 14 |
| P | 4 | 2 | 7 | 2 | 0 | 1 | 16 |
| Q | 10 | 1 | 3 | 4 | 4 | 1 | 23 |
| **Total** | **55** | **24** | **51** | **101** | **4** | **7** | **242** |
