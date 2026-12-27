# 04 — Missing Features Report / تقرير الميزات المفقودة

Features that do not exist anywhere in the code path (no table, no endpoint, no UI). They are classified `MISSING` in file 03. Priority: **P0** = go-live blocker, **P1** = required in the first operating term, **P2** = required for enterprise maturity, **P3** = enhancement.

## 1. Summary

| Domain | Missing items | P0 | P1 | P2 | P3 |
|---|---:|---:|---:|---:|---:|
| A Foundation | 4 | 0 | 3 | 1 | 0 |
| B General Ledger | 7 | 2 | 3 | 2 | 0 |
| C AR / Tuition | 11 | 4 | 5 | 2 | 0 |
| D AP | 11 | 2 | 5 | 4 | 0 |
| E Cash & Bank | 9 | 3 | 4 | 2 | 0 |
| F Multi-currency | 3 | 1 | 2 | 0 | 0 |
| G Fixed Assets | 8 | 0 | 3 | 3 | 2 |
| H Cost Accounting | 3 | 0 | 0 | 3 | 0 |
| I Budgeting | 5 | 0 | 2 | 2 | 1 |
| J Tax | 7 | 0 | 3 | 3 | 1 |
| K Closing | 4 | 1 | 2 | 1 | 0 |
| L Reporting | 8 | 2 | 4 | 2 | 0 |
| M Consolidation | 4 | 0 | 0 | 3 | 1 |
| N Controls | 4 | 1 | 2 | 1 | 0 |
| O Standards | 7 | 1 | 3 | 2 | 1 |
| P Integration | 2 | 0 | 2 | 0 | 0 |
| Q Technical/UI/Test | 4 | 1 | 2 | 1 | 0 |
| **Total** | **101** | **18** | **45** | **32** | **6** |

## 2. P0 Missing Features (Go-Live Blockers)

| # | Feature | Domain | Why it blocks go-live | Dependencies |
|---|---|---|---|---|
| 1 | Bank & cash account master (multi-bank, multi-currency) | E | Cash cannot be segregated by bank or campus till | CoA API |
| 2 | Bank reconciliation (statement lines ↔ GL, outstanding items) | E | No detective control over cash | Bank master |
| 3 | Gateway clearing settlement (1103 → bank, fees) | E | 1103 grows indefinitely; gateway fees unrecorded | Bank master |
| 4 | Draft/approval lifecycle for manual journals | B, N | Prevents unilateral GL manipulation (C05) | Approval engine fix (C03) |
| 5 | GL account ledger (opening, movements, closing, running balance) | B, L | Accountants cannot inspect an account | — |
| 6 | Credit notes (full and partial) | C | Only void exists, which mishandles paid invoices (H01) | Invoice lines |
| 7 | Refunds and unapplied cash / advances | C | Overpayments, withdrawals and payments on void invoices cannot be processed | Bank master |
| 8 | Deferred revenue recognition schedule (2100 → 4100 per term) | C, O | IFRS 15 (C04) | Academic term calendar |
| 9 | Guardian statement of account | C | Basic parent-facing AR artifact | Ledger per student |
| 10 | Duplicate vendor-invoice detection | D | Double payments (H09) | — |
| 11 | AP payment approval / release | D | Payer currently self-approves | Approval engine |
| 12 | FX realized gain/loss at settlement | F | AR/AP base balances drift (H11) | FX rate API |
| 13 | Reject posting outside defined OPEN periods | K | Uncontrolled back-dating (H06) | Period generator |
| 14 | Cash Flow Statement (indirect method) | L, O | IAS 7 statutory statement | Account cash-flow classification |
| 15 | Drill-down TB → ledger → journal → source document | L | Auditability | Ledger |
| 16 | Control-account posting protection | N | Subledger integrity (C05) | CoA flag |
| 17 | IFRS 9 expected-credit-loss provisioning / write-off | O, C | Receivables overstated | AR aging fix |
| 18 | DB-backed financial integration test suite | Q | Defects currently pass CI (H18) | Test DB fixture |

## 3. P1 Missing Features (First Operating Term)

| Domain | Feature |
|---|---|
| A | CoA maintenance API/UI (create, rename, deactivate with balance check, parent re-mapping); configurable account-determination rules (fee category, payment method, campus); sequential gapless numbering per document type and fiscal year |
| B | Recurring journals; auto-reversing accrual journals; subledger-to-GL reconciliation reports (AR 1200/1210, AP 2010, inventory 1300, assets 1500/1590, wallet liability) |
| C | Debit notes / supplementary charges; late-fee assessment job; multi-invoice payment allocation (FIFO/oldest-due); admission/registration fee auto-invoice; bad-debt write-off with approval |
| D | Vendor update/deactivate and bank details; vendor debit/credit notes; vendor advances; payment runs/scheduling; bill void/cancel |
| E | Inter-account transfers; PDC/cheque register (received and issued, bounce handling); petty-cash imprest; cashier sessions/till close |
| F | FX rate maintenance API/UI with locking; month-end unrealized revaluation (`FX_REVAL`) with auto-reversal |
| G | Asset categories with GL mapping and default useful life; asset register/NBV report; capitalization from AP bill (CWIP) |
| I | Budget approval workflow; budget versions/revisions |
| J | Tax code master (effective-dated rates); input VAT; withholding tax on vendors and payroll |
| K | Period reopen with approval and audit; month-end close checklist (depreciation run, accruals, pending bank-transfer queue, reconciliations) |
| L | Statement of Changes in Equity; XLSX/PDF export of all statements; comparative periods; statements UI |
| N | Approval for fee-structure, discount, budget and equity changes; per-role financial limits |
| O | IAS 19 end-of-service and leave accrual; IAS 1 current/non-current classification; IAS 8 prior-period adjustment journal type |
| P | Transport fee billing from route assignments; canteen POS spend → GL |
| Q | Finance UI workspaces (AP, FA, periods, journals, statements, cash desk); E2E finance tests |

## 4. P2 / P3 Missing Features

| Domain | Feature | Priority |
|---|---|---|
| A | Explicit `normal_balance` and `is_contra` attributes | P2 |
| B | Suspense account auto-clearing workflow; journal attachments | P2 |
| C | Stacked discounts/discount rules engine; dunning scheduler for student invoices | P2 |
| D | Vendor statements; 3-way match variance-hold workflow (`VARIANCE_HOLD` status unused) | P2 |
| E | Bank statement import (CSV/MT940) with auto-match rules; cash-flow forecasting | P2 |
| G | Inter-campus transfer; revaluation model; IAS 36 impairment | P2 |
| G | Declining-balance and units-of-production depreciation | P3 |
| H | Cost centers/departments; overhead allocation; cost per student/grade profitability | P2 |
| I | Budget control on PO/AP (block/warn) | P2 |
| I | Rolling forecasts | P3 |
| J | Exemptions; tax returns and reconciliation; Zakat base computation | P2 / P3 |
| K | Post-closing trial balance view | P2 |
| L | Notes to financial statements generator | P2 |
| M | Group/multi-entity ledger; inter-company and eliminations; consolidated statements across tenants | P2 |
| M | Campus due-to/due-from balancing | P3 |
| O | IFRS 16 leases (school buses, rented buildings); IAS 37 provisions register | P2 |
| O | IAS 36 impairment testing | P3 |
| Q | Optimistic concurrency/version columns on master data | P2 |

## 5. Features That Look Present But Are Not Functional

Each of these has a screen, table or status that suggests completeness, but tracing proves otherwise:

| Apparent feature | Reality | Finding |
|---|---|---|
| "Approve & execute" finance workflows (approval engine) | Validates GL lines then posts nothing | ACC-C03 |
| Library fine "post-to-gl" endpoint, status `POSTED` | No journal, no invoice | ACC-H03 |
| Canteen POS returns a `gl_journal` | Dictionary only, never persisted; accounts 1110/4160 don't exist | ACC-H02 |
| "Partners & Equity" UI (create/edit/delete) | Off-ledger register; GL 3100 unchanged | ACC-H04 |
| `POST /equity/contributions` | Always fails CHECK constraints | ACC-H04 |
| `late_fee_amount` on installments | Never assessed | ACC-M03 |
| `journal_lines.program_grade_id` dimension | Never populated | ACC-M11 |
| `FX_REVAL` reference type, 4410/5450 FX accounts | No revaluation; FX accounts used for asset disposals | ACC-H11, H13 |
| `VARIANCE_HOLD`, `VOID`, `DRAFT` AP statuses | No code path sets them | D-domain |
| `2100 Unearned Tuition` | Never credited by billing; debited by payroll payouts | ACC-C02, C04 |
