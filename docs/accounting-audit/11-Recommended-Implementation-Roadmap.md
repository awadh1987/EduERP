# 11 — Recommended Implementation Roadmap / خارطة طريق التنفيذ الموصى بها

Phased by **severity → dependency → business priority**. Effort is in engineer-weeks (EW), assuming a team of 2–3 backend/frontend engineers plus 1 accountant/BA for specifications and UAT. Every phase ends with an exit gate that must be met before the next phase starts.

```mermaid
flowchart LR
  P0["Phase 0: Stop the bleeding (2 wks)"] --> P1["Phase 1: Core controls & AR/Cash (4 wks)"]
  P1 --> P2["Phase 2: Reporting, tests & UI (4-6 wks)"]
  P2 --> G{"Re-audit & go-live gate"}
  G --> P3["Phase 3: Compliance depth (6-8 wks)"]
  P3 --> P4["Phase 4: Enterprise maturity (8+ wks)"]
```

---

## Phase 0: Stop Data Corruption (Weeks 1–2, about 5 EW) · CRITICAL

| # | Work item | Fixes | Dependencies | Effort |
|---|---|---|---|---|
| 0.1 | Report queries include `REVERSED` originals (or stop flipping status; use `reversed_entry_id` link). Forbid reversal dated in LOCKED period | C01 | — | 0.5 EW |
| 0.2 | Payroll payouts liability → 2150; retire duplicate disbursement path; reclassification script (reviewed by accountant) for historical 2100 debits | C02 | — | 0.5 EW |
| 0.3 | Approval engine finance execution calls `post_journal_entry` and updates target docs in the same transaction; persist `journal_entry_id` | C03 | — | 1 EW |
| 0.4 | Webhooks: validate invoice state via `validate_invoice_transition`; resolve and pass FX; populate `fx_rate_used`/`base_currency_amount`; reject currency mixing | C06, L06 | — | 1 EW |
| 0.5 | Missing FX rate raises 422 (remove 530 fallback); tenant base currency everywhere (remove hard-coded YER) | H11 (part), M13 | — | 0.5 EW |
| 0.6 | Data migration: `allow_posting=FALSE` for header accounts; seed fix | H07 | — | 0.25 EW |
| 0.7 | Block void when `paid_amount > 0` (temporary until credit notes exist) | H01 | — | 0.25 EW |
| 0.8 | Wallet liability account 2310; canteen top-up/spend posting; library fine → invoice + JE; add missing accounts | H02, H03 | CoA additions | 1 EW |
| 0.9 | Equity contribution enum alignment; shareholder CRUD routed through GL or made read-only | H04 | — | 0.5 EW |

**Exit gate:** golden scenarios 1, 2, 3, 4, 6, 7, 8, 9 (file 10) pass on a real PostgreSQL database.

---

## Phase 1: Core Controls, AR Completeness, Cash & Periods (Weeks 3–6, about 12 EW) · CRITICAL/HIGH

| # | Work item | Fixes | Dependencies | Effort |
|---|---|---|---|---|
| 1.1 | Journal lifecycle DRAFT → SUBMITTED → APPROVED → POSTED; threshold routing via approval engine; reversal approval | C05 | 0.3 | 1.5 EW |
| 1.2 | `is_control_account` flag; block manual posting to 1200/1210/2010/2150/2310 | C05, A-06 | — | 0.5 EW |
| 1.3 | IFRS 15: invoice → 2100 contract liability; monthly/term recognition job; service period on invoices; discounts → 4190 | C04, M01 | Academic terms | 2 EW |
| 1.4 | Invoice lines with fee category → revenue account; single invoice honors fee structure | M02 | — | 1 EW |
| 1.5 | AR documents: credit note, debit note, refund (with approval), unapplied cash/advances, FIFO allocation, guardian statement | H15, H01 | 1.4 | 2.5 EW |
| 1.6 | Bank & cash: bank-account master, transfers, cheque/PDC register, 1103 settlement with fees, petty cash, cashier session | C07 | CoA API (1.9) | 2 EW |
| 1.7 | Bank reconciliation (manual matching first; import later) | C07 | 1.6 | 1 EW |
| 1.8 | Periods: reject when no OPEN period; overlap exclusion constraint; period generator per fiscal year; reopen with approval; close checklist | H06, K-03/04 | — | 1 EW |
| 1.9 | CoA maintenance API (create/rename/deactivate with balance guard) | A-02, M16 | — | 0.5 EW |
| 1.10 | Campus ABAC default scoping on all lists/reports; consolidated permission | H08 | — | 0.5 EW |
| 1.11 | AP: UNIQUE (vendor, vendor_invoice_ref); billed-qty tracking per PO line; payment approval/release step | H09, D-11 | — | 1 EW |
| 1.12 | Payroll: unpaid days reduce gross; statutory deductions to specific liabilities | H12 | — | 0.5 EW |

**Exit gate:** all CRITICAL closed; golden scenarios 1–15 pass; accountant UAT sign-off on AR, cash and period close.

---

## Phase 2: Reporting, Testing & UI (Weeks 7–12, about 14 EW) · HIGH

| # | Work item | Fixes | Dependencies | Effort |
|---|---|---|---|---|
| 2.1 | GL account ledger + journal detail (with lines) endpoints | B-10, H16 | — | 1 EW |
| 2.2 | Drill-down TB → ledger → JE → source document | L-10 | 2.1 | 1 EW |
| 2.3 | IS excludes CLOSING; separate 3200 Retained Earnings; atomic all-campus year-end; post-closing TB | H05 | 1.8 | 1 EW |
| 2.4 | Cash Flow Statement (indirect) via account cash-flow classification; SoCE | H16 | 1.6 | 2 EW |
| 2.5 | IAS 1 presentation (current/non-current), comparatives, XLSX/PDF bilingual export | L-11/12 | 2.4 | 1.5 EW |
| 2.6 | AR/AP/wallet/asset subledger-to-GL reconciliation reports | H19, B-14 | 1.5 | 1 EW |
| 2.7 | Realized FX on settlement; month-end unrealized revaluation with auto-reversal; FX rate API/UI | H11 | 0.5 | 1.5 EW |
| 2.8 | PostgreSQL integration harness + golden scenarios + enum/CHECK drift scanner in CI | H18 | — | 2 EW |
| 2.9 | Finance UI workspaces: Cash Desk, AR (invoices/notes/refunds/statements), AP, Fixed Assets, Journals, Periods & Close, Statements | H17 | Backend items | 3 EW |

**Exit gate (go-live):** Re-audit score ≥ 70/100 (Defined band), zero CRITICAL, zero go-live-blocker HIGH, DB-backed coverage ≥ 85% on GL paths, 1 full parallel-run month reconciled to bank and legacy books.

---

## Phase 3: Compliance Depth (Post go-live, Weeks 13–20, about 12 EW) · HIGH/MEDIUM

| # | Work item | Fixes |
|---|---|---|
| 3.1 | Tax engine: tax codes, effective-dated rates, input/output VAT, withholding, tax reports | H10, J-domain |
| 3.2 | IFRS 9 ECL provisioning matrix from AR aging; write-off with approval | O-12, C-25 |
| 3.3 | IAS 19: leave accrual, end-of-service benefit provisioning, employer contributions | O-08 |
| 3.4 | Fixed assets: categories with GL mapping, pro-rata depreciation, run guards, disposal gain/loss accounts, catch-up depreciation, register report, AP → asset capitalization | H13, M10, G-domain |
| 3.5 | Budgeting: strict GL/campus validation, currency conversion, ANNUAL fix, versions, approval, budget control on PO/AP | H14, I-domain |
| 3.6 | Late-fee assessment job; transport and admission auto-billing | M03, M15 |
| 3.7 | Sequential gapless document numbering per type/fiscal year | M05 |
| 3.8 | Role redesign (CASHIER, AR/AP/GL accountant, FINANCE_MANAGER, AUDITOR); per-role financial limits | M12, N-13 |
| 3.9 | Row-audit triggers on remaining monetary tables; replace hard deletes with versioning | 08 §5 |

## Phase 4: Enterprise Maturity (Weeks 21+) · MEDIUM/LOW

| # | Work item |
|---|---|
| 4.1 | Cost centers / departments; grade dimension populated on postings; overhead allocation; cost-per-student and grade profitability |
| 4.2 | Bank statement import (CSV/MT940) with rule-based auto-matching; cash-flow forecasting |
| 4.3 | Multi-entity group ledger, inter-company, eliminations, consolidated statements across tenants |
| 4.4 | IFRS 16 lease module; IAS 36 impairment; IAS 37 provisions register |
| 4.5 | Recurring/auto-reversing journals; notes-to-FS generator |
| 4.6 | Transactional outbox for all financial events; optimistic concurrency on master data |

## Dependency Map

```mermaid
flowchart TD
  C03fix["0.3 Approval engine posts"] --> JElife["1.1 JE lifecycle"]
  CoA["1.9 CoA API"] --> Bank["1.6 Bank & Cash"]
  Bank --> Recon["1.7 Bank reconciliation"]
  Bank --> CF["2.4 Cash Flow"]
  Lines["1.4 Invoice lines"] --> ARdocs["1.5 AR notes/refunds"]
  ARdocs --> SubRecon["2.6 Subledger recon"]
  Periods["1.8 Period controls"] --> YE["2.3 Year-end fix"]
  FXapi["0.5 FX strict"] --> FXreval["2.7 Realized/unrealized FX"]
  Ledger["2.1 Ledger"] --> Drill["2.2 Drill-down"]
  Harness["2.8 DB test harness"] --> Gate{"Go-live gate"}
  Drill --> Gate
  Recon --> Gate
  YE --> Gate
```

## Effort Summary

| Phase | Duration | Effort | Closes |
|---|---|---|---|
| 0 | 2 weeks | ~5 EW | C01, C02, C03, C06; H01 (temp), H02, H03, H04, H07; part H11 |
| 1 | 4 weeks | ~12 EW | C04, C05, C07; H06, H08, H09, H12, H15; M01, M02 |
| 2 | 4–6 weeks | ~14 EW | H05, H11, H16, H17, H18, H19 |
| **Go-live gate** | **~10–12 weeks** | **~31 EW** | All CRITICAL + blocker HIGH |
| 3 | 6–8 weeks | ~12 EW | H10, H13, H14; most MEDIUM |
| 4 | 8+ weeks | ~15 EW | Remaining MEDIUM/LOW, maturity |
