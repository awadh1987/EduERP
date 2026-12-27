# 07 — Financial Reports Audit / تدقيق التقارير المالية

## 1. Report Availability Matrix

| Report | Endpoint | Function | UI | Export | Drill-down | Status | Severity |
|---|---|---|---|---|---|---|---|
| Trial Balance | `GET /api/v1/finance/reports/trial-balance` (`finance/router.py` L2370) | `compute_trial_balance` (`gl_service.py` L739) | None | None | None | IMPLEMENTED BUT DEFECTIVE | CRITICAL |
| Income Statement | `GET /reports/income-statement` (L2382) | `compute_income_statement` (L814) | None | None | None | IMPLEMENTED BUT DEFECTIVE | HIGH |
| Balance Sheet | `GET /reports/balance-sheet` (`subledgers_router.py` L378) | `compute_balance_sheet` (L902) | None | None | None | IMPLEMENTED BUT DEFECTIVE | HIGH |
| Cash Flow Statement | — | — | — | — | — | MISSING | HIGH |
| Statement of Changes in Equity | — | — | — | — | — | MISSING | HIGH |
| Notes to FS | — | — | — | — | — | MISSING | MEDIUM |
| General Ledger / account ledger | — | — | — | — | — | MISSING | HIGH |
| Journal register with lines | `GET /finance/journals` (headers only, limit 200) | inline SQL (L2557) | List | None | None | PARTIALLY IMPLEMENTED | MEDIUM |
| AR Aging | `GET /reports/ar-aging` (`subledgers_router.py` L390) | `compute_ar_aging` (L955) | None | None | Invoice list in payload | IMPLEMENTED BUT DEFECTIVE | MEDIUM |
| AP Aging | `GET /ap/aging` (L1222) | inline | None | None | Totals only | IMPLEMENTED BUT DEFECTIVE | LOW |
| Guardian statement | — | — | — | — | — | MISSING | HIGH |
| Vendor statement | — | — | — | — | — | MISSING | MEDIUM |
| Bank reconciliation | — | — | — | — | — | MISSING | CRITICAL |
| Budget vs Actual (H1/H2/Annual, YER/USD) | `GET /reports/budget-vs-actual` (L2402) | `compute_budget_vs_actual` (L1050) | Yes | None | None | IMPLEMENTED (inherits C01) | LOW |
| Equity & custodian register | `GET /finance/equity` (L2423) | inline | Yes | None | None | IMPLEMENTED BUT DEFECTIVE (off-ledger) | MEDIUM |
| Fixed-asset register / NBV | — | — | — | — | — | MISSING | MEDIUM |
| Payroll register / slips | `GET /hr/payroll/runs/{id}/slips` | inline | Yes | WPS CSV | — | IMPLEMENTED | — |
| Fee receipt (bilingual PDF) | `GET /receipts/{id}/pdf` (L2184) | WeasyPrint | Yes | PDF | — | IMPLEMENTED | — |
| Tax returns | — | — | — | — | — | MISSING | MEDIUM |
| Post-closing trial balance | — | — | — | — | — | MISSING | MEDIUM |

## 2. Report Accuracy Defects

### 2.1 Trial Balance (`gl_service.py` L739–811)
| Check | Result |
|---|---|
| Uses base-currency amounts | Yes (`base_currency_amount`) |
| Only posted entries | `status='POSTED'` excludes originals marked `REVERSED` but **includes their reversals**, so every reversal is double-counted (**ACC-C01**) |
| Includes all accounts with balances | No. `ga.is_active = TRUE` drops deactivated accounts with balances (**ACC-M07**) |
| Opening / period movement / closing columns | No. Only cumulative totals to `as_of_date`; no period-movement view |
| `is_balanced` check meaningful | It is always true while C01 holds, because the mirror entries are themselves balanced. It therefore cannot detect C01 |
| Base currency label | Hard-coded `DEFAULT_BASE_CURRENCY='YER'` (L806) |
| Amount type in response | `float` |

### 2.2 Income Statement (L814–899)
- Includes `CLOSING` entries, so any period that contains the year-end closing date shows zero revenue and expense (**ACC-H05**).
- Includes reversals but not reversed originals (**ACC-C01**).
- No classification (tuition, grants, other income, staff costs, operating costs, depreciation, finance costs). It is a flat list by account.
- Discounts appear as expense 5100 instead of netting revenue (**ACC-M01**).
- Revenue front-loaded because of up-front invoice recognition (**ACC-C04**).

### 2.3 Balance Sheet (L902–952)
- Derived from TB, so it inherits C01 and M07.
- Assets equal Liabilities + Equity + unclosed surplus. The arithmetic is correct, but there is no current/non-current split (IAS 1.60), no contra presentation of 1590 (shown as a negative asset line), and no comparative column.
- Equity shows 3110 mixing contributions with retained surplus (H05).

### 2.4 AR Aging (L955–1047)
- Source is `student_invoices` (subledger), not GL 1200. There is no reconciliation to control.
- Converts at the **historical invoice rate**, so there is no unrealized FX.
- Status list includes `'ISSUED','UNPAID','PARTIALLY_PAID','PARTIAL','OVERDUE'`. VOIDED is correctly excluded, but payments received against VOIDED invoices through webhooks (C06) are invisible.
- No guardian grouping (a family with several students) and no unapplied credits.

### 2.5 AP Aging (`subledgers_router.py` L1222–1277)
- Totals only, no vendor detail. The `compute_base_currency_amount` default base is `YER` irrespective of tenant.

### 2.6 Budget vs Actual (L1050–1375)
- Pro-rata allocation of actuals across sibling budget rows prevents double-counting (good).
- H1/H2 split by midpoint of the academic year rather than by fiscal periods.
- Actuals inherit C01. Budgets entered in USD through the API are stored at rate 1.0 (H14).

## 3. Drill-Down & Traceability

| Path | Available? |
|---|---|
| TB line → account ledger | No |
| Ledger line → journal entry (header + lines) | No (no endpoint returns `journal_lines`) |
| Journal → source document | Data exists (`reference_type`, `reference_id`) but no API |
| Source document → journal | Partial: `ap_invoices.journal_entry_id`, `ap_payments.journal_entry_id`, `fixed_assets.acquisition_je_id/disposal_je_id`, `payroll_runs.journal_entry_id`, `shareholders_equity.journal_entry_id`; **missing** on `student_invoices` and `payment_receipts` |

## 4. Presentation, Export & UX

- No financial statements screen exists in the dashboard (`SchoolAdminDashboard.tsx` modules list L84–94 has "Finance & Receipts", "Budget vs Actual", "Partners & Equity" only).
- No XLSX or PDF export of TB, IS, BS or aging. Only the fee receipt PDF exists.
- No period selector, comparative columns, campus consolidation toggle, or Arabic/English statement templates.

## 5. Required Report Fixes (ordered)

1. Fix C01 (include REVERSED originals or stop flipping status) and add a regression DB test.
2. Exclude `CLOSING` from IS; add a post-closing TB.
3. Add a GL account ledger with opening, movements and running balance, and a journal-detail endpoint including lines.
4. Add drill-down API and UI: TB → ledger → JE → source document.
5. Add Cash Flow (indirect) using an account-level cash-flow classification attribute, plus SoCE from equity accounts.
6. Add AR/AP control reconciliation reports.
7. Add IAS 1 classification (current/non-current), comparative periods, and XLSX/PDF bilingual export.
8. Build the statements UI with campus filter and consolidated view gated by permission.
