# 05 — Accounting Defects & Risks Register / سجل العيوب والمخاطر المحاسبية

Each finding was verified by reading the actual source, SQL and migrations. No finding relies on a screen or a passing test. Severity reflects the potential to misstate the books, lose money, or defeat a control.

**Totals:** CRITICAL 7 · HIGH 19 · MEDIUM 17 · LOW 9 = **52**

---

## CRITICAL

### ACC-C01 — Reversals double-count in all GL reports and rewrite locked-period history
- **Classification:** IMPLEMENTED BUT DEFECTIVE · **Domain:** B, K, L
- **Evidence:** `reverse_journal_entry()` posts a mirror entry with `status='POSTED'` and then runs `UPDATE journal_entries SET status='REVERSED'` on the original (`backend/app/modules/finance/gl_service.py` L393–481, L473). `compute_trial_balance` (L746), `compute_income_statement` (L823) and `compute_budget_vs_actual` (L1129) all filter `je.status = 'POSTED'`, and `compute_balance_sheet` inherits this through the TB.
- **Effect:** The original is dropped while its mirror is kept, so each reversal shows the **negative** of the original instead of zero. Example: void invoice INV-1 (DR 1200 1,000 / CR 4100 1,000). After the void, the TB shows CR 1200 1,000 and DR 4100 1,000. Because the original's status flips, reversing an entry dated in a LOCKED period silently changes that locked period's TB, P&L and BvA.
- **Triggers in production:** every invoice void (`fin` L1344), every manual reversal (`sub` L347).
- **Fix:** Include `status IN ('POSTED','REVERSED')` in all report queries. A cleaner alternative is to never change the original's status and instead link it via `reversed_entry_id`, and forbid reversal dates inside locked periods. Add a DB integration test that posts, reverses, and asserts net zero.

### ACC-C02 — Payroll payout disbursement debits Unearned Tuition (2100)
- **Classification:** IMPLEMENTED BUT DEFECTIVE · **Domain:** P, B
- **Evidence:** `PAYROLL_LIABILITY_GL_ACCOUNT = ACCOUNT_UNEARNED_TUITION  # "2100"` (`backend/app/modules/payments/service.py` L57). It is used by `build_payroll_disbursement_gl_lines` (L330) and `disburse_payroll_run_with_payouts` (L2109–2310), which is exposed at `POST /api/v1/hr/payroll/{run_id}/disburse` (`payments/router.py` L635). The accrual in `post_payroll_journal` credits **2150** (`gl` L583–626).
- **Effect:** Salaries Payable 2150 is never cleared, and Unearned Tuition 2100 (a liability) goes into debit by the full net payroll every month. This misstates both liabilities, the IFRS 15 contract-liability disclosure, and the BS.
- **Note:** A second, correct disbursement route exists (`hr/router.py` L854, DR 2150). Two routes for the same business event is itself a control weakness.
- **Fix:** Set the liability to `ACCOUNT_SALARIES_PAYABLE`, keep a single disbursement route, and reclassify historical postings.

### ACC-C03 — Approval engine "executes" financial approvals without posting anything
- **Classification:** IMPLEMENTED BUT DEFECTIVE · **Domain:** N, B, P
- **Evidence:** `execute_approved_entity_db()` (`backend/app/modules/approvals/wiring.py` L431–462) handles `FINANCE_ENTITY_TYPES` (FEE_DISCOUNT, RECEIPT_VOID, BANK_RECEIPT_VERIFY, MANUAL_JOURNAL, PAYROLL_RUN). It only builds and validates GL lines, returns `status: EXECUTED`, and writes an `audit_logs` row. No `post_journal_entry` call exists, and no domain table is updated.
- **Effect:** Users see an "approved and executed" status while the GL and subledgers are unchanged. A fee discount approved this way never reduces AR, an approved receipt void never reverses cash, and an approved manual journal never posts. The audit trail misleadingly records execution.
- **Fix:** Call `post_journal_entry` within the same transaction, update the target documents, and store the `journal_entry_id` on the approval instance.

### ACC-C04 — Tuition revenue recognized in full at invoice issue (IFRS 15 violation)
- **Classification:** IMPLEMENTED BUT DEFECTIVE / MISSING (deferral) · **Domain:** C, O
- **Evidence:** `post_invoice_journal` posts DR 1200 / CR 4100 for the gross amount, dated `date.today()` (`gl` L483–538; `fin` L908, L1091, L1220). Batch generation (`fin` L942–1115) creates and recognizes revenue for **every installment of the year at generation date**. Account 2100 "Unearned Tuition Revenue" is never used by billing.
- **Effect:** Revenue is front-loaded into the first period. Monthly and term P&L, BvA H1/H2 and campus profitability are materially misstated. Tuition is a service satisfied over time (IFRS 15.35), so revenue must follow the academic calendar.
- **Fix:** On issue, post DR AR / CR 2100 (contract liability). Add a monthly or term recognition run DR 2100 / CR 4100 per academic-term schedule. Store the service period on invoices.

### ACC-C05 — Manual journals post instantly with no approval and can hit control accounts
- **Classification:** IMPLEMENTED BUT DEFECTIVE · **Domain:** B, N
- **Evidence:** `POST /api/v1/finance/journals` (`sub` L310–345) calls `post_journal_entry` immediately. There is no draft state, attachment, approver or amount limit. `_resolve_account_ids` blocks only non-posting accounts (`gl` L205–243). Any account, including 1200 AR, 2010 AP, 2150 Salaries Payable and 1101/1102 cash and bank, is accepted. The same permission (`finance.gl.write`) allows reversal (`sub` L347).
- **Effect:** One user can manipulate cash, AR or AP balances, breaking subledger-to-control reconciliation, without any second pair of eyes. The seeded approval workflow `PRIV_MANUAL_JOURNAL` is bypassed and also non-functional (C03).
- **Fix:** Use a DRAFT → SUBMITTED → APPROVED → POSTED lifecycle with maker ≠ checker, add an `is_control_account` flag that blocks manual posting, and enforce amount thresholds.

### ACC-C06 — Payment webhooks accept payments for VOIDED/DRAFT invoices and mis-post FX
- **Classification:** IMPLEMENTED BUT DEFECTIVE · **Domain:** C, F, P
- **Evidence:**
  - `handle_payment_gateway_webhook` (`fin` L1986–2178) has no invoice-status validation. It sets the legacy status `PARTIAL` directly (L2109), bypassing the state machine, and adds `pay_amt` in the webhook currency to `paid_amount` even when the invoice currency differs.
  - `process_tenant_payment_webhook` (`pay` L1609–1965) also has no status check (L1743–1790). Its receipt insert omits `fx_rate_used/base_currency_amount`, and `post_journal_entry(... currency_code=tx_currency)` omits `fx_rate_used` (L1906–1917), so it defaults to **1.000000**: a USD 100 payment is booked as 100 YER base.
- **Effect:** Cash collected against voided invoices is booked to AR, creating credit balances with no refund path. Foreign-currency online payments are understated in the base ledger by the FX factor (about ×530 for USD/YER). The DB base-balance trigger cannot detect this because both sides are equally wrong.
- **Fix:** Run `validate_invoice_transition` before accepting payment, route payments for VOIDED invoices to an unapplied-cash liability, and always resolve and pass the FX rate.

### ACC-C07 — No bank and cash management or bank reconciliation
- **Classification:** MISSING · **Domain:** E, L, N
- **Evidence:** No bank-account master, statements, reconciliation, cheque/PDC or petty-cash tables or endpoints exist (keyword scan in `backend/app` and `alembic_tenant`). Cash and bank are single GL accounts chosen by payment method (`gl` L82–88). Gateway clearing 1103 is never settled to bank.
- **Effect:** The cash balance cannot be proven against the bank, which removes the primary detective control over receipts and disbursements, especially with cashier-collected cash (receipts auto-VERIFIED by the collector, `fin` L1573).
- **Fix:** Build a bank-account master linked to GL sub-accounts, statement import, matching and reconciliation, PDC register, petty-cash imprest, and 1103 settlement with fee posting.

---

## HIGH

| ID | Title | Domain | Evidence | Impact | Recommended fix |
|---|---|---|---|---|---|
| ACC-H01 | Voiding a PARTIALLY_PAID invoice orphans receipts | C | `INVOICE_TRANSITIONS` allows PARTIALLY_PAID→VOIDED (`core/state_machines.py` L56–62); `void_student_invoice` reverses the full invoice JE and leaves receipts VERIFIED (`fin` L1344–1470) | AR shows a credit; customer money is untracked; no refund path | Block void when `paid_amount > 0`, or require a credit note plus refund/unapplied-cash handling |
| ACC-H02 | Canteen wallet liability booked to Salaries Payable; POS spend not posted | P | `student_wallets.liability_gl_code DEFAULT '2150'` (mig0010 L245); gateway top-up CR wallet liability (`pay` L1839, L1901); `canteen_pos_wallet_checkout` only returns an unposted `gl_journal` dict using non-existent accounts 1110/4160 (`campus_life/router.py` L160–190, L327–418); wallet upsert edits balance with no GL (L556–580) | Payroll liability overstated; canteen revenue never recognized; wallet balance unreconciled to GL | Add 2310 "Student Wallet Deposits", post top-ups and spend, and reconcile wallets to GL |
| ACC-H03 | Library fines "POSTED" with no journal and no invoice | P | `post_overdue_fine_to_ar_and_gl` inserts `library_fines` with status `POSTED` only (`library/router.py` L300–341); `journal_entry_id`/`invoice_id` columns stay NULL; default credit GL `4150` absent from CoA | Fines receivable and revenue missing from the books; misleading status | Create a student invoice plus `post_invoice_journal`; add a fines revenue account |
| ACC-H04 | Equity contribution endpoint always fails; shareholder CRUD is off-ledger | B, N | `record_partner_equity_contribution` uses `role_type` values `FOUNDER_PARTNER…` and `direction='CREDIT'` (`sub` L169, L437), which violate CHECKs in mig0003 L85–93. The UI uses `POST/PATCH/DELETE /equity/shareholders` (`fin` L2767–2870), which changes capital with no GL entry | Capital contributions cannot be posted; equity register diverges from GL 3100; hard delete of capital records | Align enums; route all capital changes through posted journals; forbid deletes |
| ACC-H05 | Year-end close defects | K | `execute_year_end_closing` (`sub` L1697–1775): closing JE included in later IS (no `reference_type<>'CLOSING'` filter `gl` L823); closes one campus but locks **all** periods of the academic year (L1755–1768); posts to 3110, which is also the "shareholder contributions" constant (`gl` L64–65); `bypass_period_lock=True`; no pre-close checks | Closed-year P&L reads zero; other campuses locked before closing; retained earnings mixed with capital | Exclude CLOSING from IS, use a separate 3200 Retained Earnings, close all campuses atomically, add a checklist |
| ACC-H06 | Posting allowed when no fiscal period covers the date; overlaps allowed | K | `_assert_open_fiscal_period`: `if not period: return` (`gl` L265); no exclusion constraint on `fiscal_periods` (mig0004 L299–317) | Back-dated or future-dated postings into undefined years; ambiguous period status | Reject when no OPEN period; add `EXCLUDE USING gist (daterange…)` |
| ACC-H07 | Header accounts postable on new tenants | A | mig0004 L23–28 sets `allow_posting=FALSE` before the seed runs; `seed_tenant.py` L480 inserts 1000–5000 without `allow_posting` (default TRUE). Provisioning order: migrate then seed (`onboarding/service.py` L1653–1730) | Postings to summary accounts are possible; DB trigger cannot catch it | Seed `allow_posting=FALSE` for headers; add a data migration |
| ACC-H08 | Campus ABAC bypass on reports and lists | N | `get_trial_balance_report`, income statement, BS, AR aging, BvA call `assert_campus_access` only when `campus_id` is provided (`fin` L2370–2420, `sub` L378–402); `GET /receipts`, `GET /journals`, `/ap/aging`, `/periods`, `/ap/vendors` apply no campus filter | Campus-restricted accountants see all-campus financials | Default to the user's campus set; require all-campus permission for consolidated views |
| ACC-H09 | AP duplicate-bill and GRN re-billing exposure | D | `ap_invoices` has no UNIQUE (vendor_id, vendor_invoice_ref) (mig0004 L391–418); 3-way match compares one bill to GRN value without subtracting prior bills on the same GRN/PO (`sub` L979–1003) | The same vendor invoice or delivery can be billed and paid more than once | Add a unique constraint; track billed quantity per PO line |
| ACC-H10 | AP tax capitalized into expense; no input VAT or withholding | D, J | `create_ap_vendor_bill` debits `expense_gl_code` with `total = subtotal + tax` (`sub` L961, L1057) | Recoverable VAT lost or expense overstated; no tax return data | Add tax codes, input VAT account, WHT liability |
| ACC-H11 | FX: silent fallback, no maintenance, no realized/unrealized FX | F | `resolve_locked_fx_rate` returns `DEFAULT_FX_RATE=530` for any missing pair (`gl` L28, L149); no fx_rates API; receipts and AP payments settle at their own or the bill's rate with no gain/loss line (`gl` L541; `sub` L1141); `FX_REVAL` never generated | EUR/SAR documents converted at the YER/USD rate; AR/AP base balances drift; IAS 21 non-compliance | Fail hard on a missing rate; add an FX rate API; post realized FX at settlement; month-end revaluation |
| ACC-H12 | Payroll absence deductions credited to Taxes & Zakat Payable | P, J | `generate_monthly_payroll_run` adds attendance and unpaid-leave deductions to `deductions_total` (`hr/router.py` L611–618); `post_payroll_journal` credits all deductions to 2200 (`gl` L612) | Liability to the tax authority overstated; salary expense overstated by unearned pay | Reduce gross for unpaid days; post only statutory deductions to specific liabilities |
| ACC-H13 | Asset disposal gain/loss booked to FX accounts | G | `dispose_fixed_asset` uses `ACCOUNT_FX_LOSS`/`ACCOUNT_FX_GAIN` (`sub` L1522–1525); no catch-up depreciation to disposal date | FX gain/loss misstated; IAS 16.68 classification wrong | Add 4420/5460 disposal gain/loss; depreciate to disposal date |
| ACC-H14 | Budget module data defects | I | `create_budget_line` (`fin` L2599–2656): `period_half='ANNUAL'` allowed by API but rejected by CHECK `('H1','H2')` (mig0003 L54); `fx_rate_used=1.0`, `base_currency_amount=planned_amount` for USD default; unknown GL code falls back to `SELECT id FROM gl_accounts LIMIT 1`, campus to `LIMIT 1` (L2608–2611); planned amount is `float` | Budget lines land on the wrong account or campus; USD budgets compared to YER actuals; 500 errors | Validate GL and campus strictly; convert currency; align the CHECK; use Decimal |
| ACC-H15 | AR lacks credit notes, debit notes, refunds, advances, write-off, statements | C | No endpoints or tables; `REFUND` reference type unused; 2300 Security Deposits unused | Cannot correct invoices, return money, hold deposits or provide for bad debts | Build an AR document set (see file 04) |
| ACC-H16 | Statements incomplete; no ledger or drill-down; no export | L | Only TB/IS/BS/AR/AP aging/BvA endpoints exist; no Cash Flow, SoCE, Notes, account ledger, journal-line view or XLSX/PDF export | Statutory financial statements cannot be produced from the system | See file 07 |
| ACC-H17 | Finance UI covers about 25% of the backend | Q | Frontend calls only fee-structures, invoices (create), receipts (list/verify), journals (list), budgets, equity/shareholders, payment gateways, portal transfer, payroll (`SchoolAdminDashboard.tsx` L293–660, `LiveModulePanels.tsx` L1899–2090) | AP, FA, periods, year-end, manual JE, reversal, void/issue, scholarships, installments, batch billing, cash-desk receipts and all statements are API-only | Build finance workspaces |
| ACC-H18 | No DB-backed financial tests | Q | All 55 finance tests use `AsyncMock`/static source assertions (`tests/test_accounting_remediation.py` L27, L264–372) | C01, C02, C03, H04, H14 all pass CI | See file 10 |
| ACC-H19 | No subledger-to-GL reconciliation; opening balances bypass the GL service | B, C | No reconciliation endpoint; `scripts/import_budget_xlsx.py` L650–750 inserts journal entries directly (bypassing period lock and service validation) and credits **AR 1200** for custodian holdings with no subledger documents | AR control vs invoices cannot reconcile; opening balances unauditable | Opening-balance wizard via `post_journal_entry`; reconciliation reports |

---

## MEDIUM

| ID | Title | Evidence | Impact / Fix |
|---|---|---|---|
| ACC-M01 | Discounts and scholarships booked as expense (5100) instead of contra-revenue | `gl` L519–523; 4190 unused except approval engine | Revenue grossed up; IFRS 15 transaction price. Fix: DR 4190 |
| ACC-M02 | Single invoice ignores `fee_structure_id`, revenue account and category; no invoice lines | `create_student_invoice` `fin` L785–938 never reads fee structure; UI never sends `revenue_account_code` | Transport, books and uniform fees land in 4100 Tuition. Fix: invoice lines with fee category → revenue account |
| ACC-M03 | Late fees configured but never assessed | `late_fee_amount` saved `fin` L629–668; no job or endpoint applies it | Lost revenue; policy not enforced |
| ACC-M04 | Installment regeneration deletes the schedule; no versioning | `DELETE FROM fee_installment_schedules` `fin` L641; batch idempotency keyed on installment_no | Changed plans silently diverge from already-generated invoices |
| ACC-M05 | Non-sequential document numbers | `uuid4().hex` suffixes (`gl` L308; `fin` L846, L1049, L1576; `sub` L800, L1006) | Gap detection and statutory numbering impossible |
| ACC-M06 | Base-currency rounding imbalance blocks valid FX entries | Per-line `quantize_money(amt*rate)` (`gl` L338–352) plus trigger base check (mig0004 L176–178) | Multi-line FX journals can fail at commit. Fix: rounding-difference line |
| ACC-M07 | TB drops inactive accounts that carry balances | `WHERE ga.is_active = TRUE` (`gl` L770) | TB out of balance after deactivation |
| ACC-M08 | Void-approval verification flaws | `fin` L1369–1420: accepts `approval_instances` with `entity_type='RECEIPT_VOID'` for an invoice; compares maker with **current user**, not the approver; approval never marked consumed | Weak linkage between approval and action |
| ACC-M09 | Float leakage in API contracts | All responses `float(...)`; `BudgetLineCreatePayload.planned_amount: float`, `ShareholderUpsertPayload.capital_amount: float` (`fin` L2594, L2653, L2762) | Precision loss on large YER amounts (> 2^53 not an issue, but binary rounding on cents) |
| ACC-M10 | Depreciation run accepts any month; no pro-rata; single asset GL | `run_monthly_depreciation` `sub` L1375–1478 (no check `period_month` ≤ current or ≥ acquisition; `run_date` independent); capitalization always 1500 (`sub` L1351) | A year of depreciation can be posted in advance; asset classes indistinguishable |
| ACC-M11 | Cost-center and grade dimensions absent or unused | `journal_lines.program_grade_id` never written | No grade or department profitability |
| ACC-M12 | ACCOUNTANT role over-privileged | `seed_tenant.py` roles: ACCOUNTANT has `finance.gl.*`, `finance.periods.*`, `finance.approvals.*` | Same role can post, reverse, lock periods, close the year and approve |
| ACC-M13 | Hard-coded base currency YER | `gl` L806, L893, L942, L1043; `cloud_sync_router.py` L258–264; AP aging `sub` L1258 | Wrong conversions for non-YER tenants |
| ACC-M14 | Fee structures editable or deletable after invoicing | `PATCH/DELETE /fee-structures/{id}` `fin` L2718–2765 with no usage check | Pricing history lost; audit trail only in `audit_logs` |
| ACC-M15 | Transport and admission fees not auto-billed | No billing from `student_transport_assignments` or admission approval | Revenue leakage |
| ACC-M16 | No CoA maintenance API; hierarchy gaps | Only seeds insert `gl_accounts`; 0004 accounts parent NULL on fresh DB | Schools cannot adapt CoA; roll-ups broken |
| ACC-M17 | No consolidation or multi-entity | DB-per-tenant only | Groups of schools cannot consolidate |

## LOW

| ID | Title | Evidence |
|---|---|---|
| ACC-L01 | AP pay: non-UUID `Idempotency-Key` raises unhandled `ValueError` (500) | `sub` L1091 |
| ACC-L02 | Portal transfer checks `CANCELLED` instead of `VOIDED`/`DRAFT` | `sub` L635 (verification step later blocks) |
| ACC-L03 | Store credit sales debit Tuition Receivable 1200 | `gl` L682 |
| ACC-L04 | Online exam and registration fees credited to 4100 Tuition | `pay` L403–405 |
| ACC-L05 | Audit actor (`SET LOCAL`) may be lost after mid-request commits (NOT VERIFIED) | `security.py` L363–377 |
| ACC-L06 | Webhook writes legacy `PARTIAL` status directly | `fin` L2109; `pay` L1808 |
| ACC-L07 | Provisioning docs reference head `0015` while `0016` exists | `onboarding/service.py` L1362, L1653 |
| ACC-L08 | SaaS billing (control plane) has VAT invoices but no ledger | `billing/service.py`; platform scope |
| ACC-L09 | A journal header with zero lines is not caught (trigger fires on lines only) | mig0004 L120–181 |

---

## Risk Heat Map

| Likelihood ↓ / Impact → | Low | Medium | High | Critical |
|---|---|---|---|---|
| Certain (every occurrence) | L03, L04 | M01, M02, M05, M13 | H02, H03, H07, H12, H13 | C01, C02, C03, C04 |
| Likely | L06 | M03, M10, M14 | H01, H05, H06, H08, H11, H14 | C05, C06, C07 |
| Possible | L01, L02 | M06, M07, M08 | H09, H10, H19 | — |
| Rare | L05, L09 | M09 | — | — |
