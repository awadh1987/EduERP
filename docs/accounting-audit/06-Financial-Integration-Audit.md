# 06 — Financial Integration Audit / تدقيق التكامل المالي

Each source module was traced through: **source document → business event → DR/CR accounts → currency/FX → campus/cost center → posting timing → idempotency → traceability (`reference_type`/`reference_id`, link column) → status**.

## 1. Integration Matrix

| # | Source module | Source document / event | DR | CR | Currency / FX | Campus / dimension | Timing | Idempotency | Traceability | Status | Finding |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Admissions (SIS) | Application approved / enrolled | — | — | — | — | — | — | — | **MISSING** (no registration invoice) | M15 |
| 2 | Tuition billing (single) | `student_invoices` issue (`fin` L785, L1188) | 1200 net, 5100 discount (or 1210) | 4100 gross (or 4400) | Invoice currency + locked rate (fallback 530) | Invoice campus; grade **not** set | Issue date = today; **full amount up front** | `idempotency_key` UNIQUE + `Idempotency-Key` header | `reference_type=INVOICE/GRANT`, `reference_id=invoice.id` | IMPLEMENTED BUT DEFECTIVE | C04, M01, M02 |
| 3 | Tuition billing (batch installments) | `POST /invoices/generate-batch` (`fin` L942) | as above per installment | fee-structure revenue or 4100 | Batch rate | Campus | **All installments recognized at generation date** | `batch:{fs}:{student}:inst{n}` | as above | IMPLEMENTED BUT DEFECTIVE | C04 |
| 4 | Cash desk receipts | `POST /receipts` (`fin` L1474) | 1101 / 1102 / 1103 by method | 1200 / 1210 | Receipt currency; no realized FX vs invoice rate | Invoice campus | Today (cash auto-verified); bank transfer on verification | Idempotency key; `FOR UPDATE` on invoice | `PAYMENT` → receipt.id | IMPLEMENTED (FX gap) | H11 |
| 5 | Bank-transfer proof (portal) | `POST /portal/bank-transfer` → `PATCH /receipts/{id}/verify` | 1102 | 1200 / 1210 | Stored rate | Invoice campus | On verification | UUID key | receipt.id | IMPLEMENTED | — |
| 6 | Legacy gateway webhook | `POST /finance/webhooks/{gateway}` (`fin` L1986) | 1103 | 1200 / 1210 | Payload rate or locked; **currency mixing into invoice paid_amount** | Invoice campus | Today | `gw:{gateway}:{txn}` | receipt.id + outbox event | IMPLEMENTED BUT DEFECTIVE | C06 |
| 7 | Tenant gateway webhook | `POST /public/…/tenant-payments/{slug}/{provider}` (`pay` L1609) | gateway clearing (default 1103) | 1200/1210 (invoice), wallet liability (**2150**), 4100 (exam/registration) | **fx_rate_used omitted → 1.0** | Invoice/student campus or first campus | Today | `tenant_payment_webhook_events` event_id | receipt.id or invoice.id or random UUID | IMPLEMENTED BUT DEFECTIVE | C06, H02, L04 |
| 8 | Invoice void | `POST /invoices/{id}/void` (`fin` L1344) | mirror of invoice JE | mirror | Original | Original | Today | Status machine | `REVERSAL` → original JE | IMPLEMENTED BUT DEFECTIVE | C01, H01 |
| 9 | Payroll accrual (HR) | `POST /hr/payroll/runs/{id}/post-gl` (`hr/router.py` L760) | 5200 gross | 2200 all deductions; 2150 net (or 1102) | Base only | Run campus; no department | 1st day of payroll month | `journal_entry_id` on run (re-post returns existing) | `PAYROLL` → run.id; `payroll_runs.journal_entry_id` | IMPLEMENTED BUT DEFECTIVE | H12 |
| 10 | Payroll disbursement (HR) | `POST /hr/payroll/runs/{id}/disburse` (`hr/router.py` L854) | 2150 | 1102 / 1101 | Base | Run campus | Chosen date / today | Status `PAID` check | `PAYROLL` → run.id (no link column) | IMPLEMENTED | — |
| 11 | Payroll disbursement (payouts) | `POST /hr/payroll/{run_id}/disburse` (`payments/router.py` L635) | **2100 Unearned Tuition** | 1102 / 1103 / 1101 per payout method | Tenant currency, FX 1.0 | Run campus | Chosen / today | `payroll_disbursement_batches.idempotency_key` | batch.journal_entry_id | IMPLEMENTED BUT DEFECTIVE | C02 |
| 12 | School store sale | `POST /operations/inventory/transactions` STUDENT_SALE (`operations/router.py` L607) | 1101 (cash) or **1200** (credit); 5050 COGS | 4300; 1300 | Base | Item campus | Today | None (no idempotency key) | `INVENTORY` → tx.id | IMPLEMENTED | L03 |
| 13 | Inventory stock-in | same, STOCK_IN | 1300 | 2010 (no vendor link) | Base | Item campus | Today | None | `INVENTORY` → tx.id | PARTIALLY IMPLEMENTED (not linked to AP vendor/bill → double-count risk if also billed via AP) | — |
| 14 | Inventory adjustment / textbook loan | ADJUSTMENT / TEXTBOOK_LOAN | — | — | — | — | — | — | — | **MISSING** (no write-off/shrinkage posting) | — |
| 15 | Canteen wallet top-up (UI) | `POST /campus-life/canteen/wallets` (L556) | — | — | — | — | — | — | — | **MISSING** (balance edited, no GL) | H02 |
| 16 | Canteen POS spend | `POST /campus-life/canteen/pos/checkout` (L327) | — | — | — | — | — | idempotency key on tx | — | **MISSING** (unposted dict) | H02 |
| 17 | Library fines | `POST /library/fines/post-to-gl` (L300) | — (1200 intended) | — (4150 intended, absent) | — | — | — | None | `library_fines.journal_entry_id` NULL | IMPLEMENTED BUT DEFECTIVE | H03 |
| 18 | Transport | Route assignment | — | — | — | — | — | — | — | **MISSING** | M15 |
| 19 | AP expenses | `POST /ap/invoices` (`sub` L942) | expense GL incl. tax | 2010 | Bill rate | Bill campus | Bill date | None (no duplicate check) | `AP_BILL` → bill.id; `ap_invoices.journal_entry_id` | IMPLEMENTED BUT DEFECTIVE | H09, H10 |
| 20 | AP payments | `POST /ap/invoices/{id}/pay` (`sub` L1081) | 2010 | 1102 / 1101 | **Bill rate** (no realized FX) | Bill campus | Payment date | UUID key | `AP_PAYMENT` → payment.id | IMPLEMENTED (FX gap) | H11 |
| 21 | Fixed assets | capitalize / depreciate / dispose (`sub` L1280–1570) | 1500; 5500; proceeds + 1590 + **5450** | 2010/1102/1101; 1590; 1500 + **4410** | Base for depreciation | Asset campus | Acquisition / run / disposal date | UNIQUE (asset, month) | `FIXED_ASSET`/`DEPRECIATION` + link columns | IMPLEMENTED BUT DEFECTIVE | H13, M10 |
| 22 | Equity | `POST /equity/contributions` (`sub` L405) | 1102 / 1101 | 3100 | Payload/locked | Campus | Effective date | None | `EQUITY` → shareholder.id | IMPLEMENTED BUT DEFECTIVE (fails CHECK) | H04 |
| 23 | Equity register CRUD (UI) | `POST/PATCH/DELETE /equity/shareholders` | — | — | — | — | — | — | — | **Off-ledger** | H04 |
| 24 | Custodian clearing | `POST /custodian-clearing/{id}/settle` (`sub` L483) | 1102 / 1101 | 1150 | Entry rate | Entry campus or first campus | Settlement date | None (status bound) | `CUSTODIAN` → entry.id | IMPLEMENTED | — |
| 25 | Edge offline receipts | sync push `payment_receipts` (`cloud_sync_router.py` L200–345) | 1101/1102/1103 | 1200/1210 | Base hard-coded **YER** | Invoice campus | Edge event timestamp | `ON CONFLICT DO NOTHING` + `processed_sync_events` | receipt.id | IMPLEMENTED | M13 |
| 26 | Edge offline store sales | sync `inventory_transactions` (L758) | as #12 | as #12 | Base | Item campus | Edge timestamp | processed events | tx.id | IMPLEMENTED | — |
| 27 | Approval-engine finance actions | FEE_DISCOUNT / RECEIPT_VOID / BANK_RECEIPT_VERIFY / MANUAL_JOURNAL / PAYROLL_RUN (`approvals/wiring.py` L431) | (validated only) | (validated only) | — | — | — | Approval instance | `audit_logs` only | IMPLEMENTED BUT DEFECTIVE (no posting) | C03 |
| 28 | Budget import | `scripts/import_budget_xlsx.py` | Opening 1102 / 1150 | 3100 / **1200** | Base 1.0 | First campus | Academic-year start | Fixed `entry_no` | Direct INSERT (bypasses service) | IMPLEMENTED BUT DEFECTIVE | H19 |
| 29 | SaaS billing (platform → school) | `saas_invoices`, `saas_payments` (control plane) | — | — | VAT computed | — | — | Webhook event IDs | Control DB | NOT APPLICABLE to school GL (no platform ledger) | L08 |

## 2. Scorecard

| Outcome | Flows |
|---|---|
| Posts correctly | #4, #5, #10, #12, #24, #25, #26 (7) |
| Posts but wrong account, timing or FX | #2, #3, #6, #7, #8, #9, #11, #19, #20, #21, #28 (11) |
| Broken / never posts | #1, #14, #15, #16, #17, #18, #22, #23, #27 (9) |
| Partial / not applicable | #13, #29 |

For the headline count in file 01 (11 major ERP source domains): Tuition billing, Receipts, Inventory, HR payroll accrual and HR disbursement post (5). Payroll payouts, Gateways and AP/FA post with wrong accounts (3). Canteen, Library and Transport/Admissions do not post (3).

## 3. Cross-Cutting Integration Observations

1. **No posting-rule engine.** Account codes are Python constants (`gl_service.py` L50–80) or ad-hoc defaults in other modules (`campus_life` "2150", "1110", "4160"; `library` "4150"). This is how C02, H02 and H03 arose. Introduce a single account-determination table keyed by `(event, fee_category, payment_method, campus)`.
2. **Two payroll disbursement paths** (HR vs payouts) with different liability accounts. Keep one.
3. **No subledger ↔ GL reconciliation.** `paid_amount` on invoices, `balance_amount` on wallets, `accumulated_depreciation` on assets and `capital_amount` on shareholders can drift from GL with no detection.
4. **Posting timing.** Most auto-postings use `date.today()` rather than document date, which complicates cut-off and period-end accruals.
5. **Idempotency** is generally strong (unique keys, `ON CONFLICT`, processed-event ledger). Inventory transactions are the exception (no idempotency key on the online API).
6. **Dimensions.** Only `campus_id` flows to GL. Grade, department and fee category are lost at posting, which blocks cost-per-student and grade profitability.
7. **Transactional outbox.** Only the legacy webhook writes `outbox_sync_events`. Other financial events are not published for downstream consumers.
