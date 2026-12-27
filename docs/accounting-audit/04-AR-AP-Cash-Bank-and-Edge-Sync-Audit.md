# 04 — AR, AP, Cash/Bank & Campus Edge Sync Audit (Domains C, D & E)

**Domains Audited:**
- **Domain C (AR) & Domain D (AP):** Combined Weighted Score: **38 / 100 (Weight 12% = 4.56 pts)**
- **Domain E (Cash, Bank & Campus Edge Sync):** Weighted Score: **42 / 100 (Weight 10% = 4.20 pts)**

---

## 1. Domain C — Accounts Receivable (AR) Audit

### 1.1 Verified AR Strengths (`backend/app/modules/finance/router.py:410-1135`)
1. **Separated Public vs. Private Rules:** `fee_structures` and `student_invoices` support both `PARENT` (credits `4100`, debits `1200`) and `MINISTRY_GRANT` (credits `4200`, debits `1210`) funding sources (`0001:480-535`). Public-sector schools restrict commercial tuition invoicing cleanly while allowing ministry grant billing.
2. **Fee Structures & Installment Generator (`finance/router.py:410-630`):** Supports grade/program-scoped fee structures, term/monthly/custom installment generation summing exactly to `total_amount`, and explicit `revenue_account_id` mapping.
3. **Scholarships & Sibling Discounts (`finance/router.py:635-770`):** Supports percentage and fixed-amount scholarships/sibling waivers applied during invoice creation and batch generation (`POST /api/v1/finance/invoices/generate-batch`).
4. **Concurrency & Overpayment Guard:** Receipt recording (`finance/router.py:1187-1216`) locks the target `student_invoices` row with `SELECT ... FOR UPDATE` and rejects payments where `pay_amt > net_amt - paid_amt`.

### 1.2 Verified AR Defects & Missing Controls

| Finding ID | Severity | Defect / Gap | Evidence |
|---|---|---|---|
| **AUD-CRIT-06** | `CRITICAL` | **`guardians.phone` Crash on Every Verified Receipt:** `_enqueue_fee_receipt_notification()` executes `SELECT g.phone ... FROM guardians g`, crashing with `UndefinedColumnError` (`0001:185-186` defines `phone_primary`, `phone_whatsapp`). | `finance/router.py:386` |
| **AUD-HIGH-03** | `HIGH` | **Cross-Currency Balance Check Bypass:** `collect_payment_receipt()` compares `pay_amt > remaining` directly without verifying `payload.currency_code == inv["currency_code"]` or converting via FX rate. A `$100 USD` payment (`53,000 YER`) against a `53,000 YER` invoice only credits `100.00` to `paid_amount`! | `finance/router.py:1208-1237` |
| **AUD-MED-01** | `MEDIUM` | **Missing Credit Notes, Refunds & Invoice Voiding:** No `POST /api/v1/finance/invoices/{id}/void` or `POST /api/v1/finance/refunds` endpoint exists. Although `journal_entries.reference_type` lists `'REFUND'` and `student_invoices.status` lists `'CANCELLED'`, zero logic posts reversing GL entries (`DR 4100 / CR 1200` or `DR 1200 / CR 1101`) when a student withdraws or an invoice is cancelled. | `finance/router.py` (absent) |
| **AUD-MED-08** | `MEDIUM` | **Invoice Status Enum Divergence:** DDL (`0001:534`) enforces `('UNPAID', 'PARTIAL', 'PAID', 'CANCELLED')`, whereas Master Spec Section 6 & `cloud_sync_router.py:260` use `('DRAFT', 'ISSUED', 'PARTIALLY_PAID', 'PAID', 'VOIDED')`. | `0001:534`, `cloud_sync_router.py:260` |
| **AUD-HIGH-07** | `HIGH` | **Missing AR Aging & Parent Statement of Account:** No AR Aging report (`0-30`, `31-60`, `61-90`, `90+` days overdue) and no automated installment-level settlement tracking (`installment_schedules` rows are never linked to `student_invoices` or marked paid). | `0001:496-507`, `finance/router.py` |
| **AUD-LOW-04** | `LOW` | **No Overdue Late-Fee / Dunning Engine:** No scheduled late-fee accrual or automated `FEE_REMINDER` outbox trigger based on `due_date`. | `worker.py`, `finance/router.py` |

---

## 2. Domain D — Accounts Payable (AP) & Procurement Audit (`MISSING` — `CRITICAL`)

### 2.1 `[AUD-CRIT-11]` Complete Absence of AP, Vendor Sub-Ledger & 3-Way Match (`MISSING` — `CRITICAL`)
Audited against Master Specification Section 7 & Audit Charter Domain D:

| Required AP / Procurement Component | Schema (`0001`/`0003`) | API / Router | GL Posting | Classification |
|---|---|---|---|---|
| Vendor / Supplier Master (`vendors`) | Absent | Absent | N/A | `MISSING` |
| Purchase Requisition & Purchase Order (`purchase_orders`, `po_lines`) | Absent | Absent | Encumbrance absent | `MISSING` |
| Goods Received Note (`goods_received_notes`, `grn_lines`) | Absent | Absent | `DR 1300 / CR GRN Clearing` absent | `MISSING` |
| Vendor Invoice / AP Bill (`ap_invoices`) & 3-Way Match (`PO == GRN == Invoice`) | Absent | Absent | `DR Expense/1500/1300 / CR 2010 AP` absent | `MISSING` |
| AP Payment Run / Disbursement (`ap_payments`) & Maker-Checker | Absent | Absent | `DR 2010 AP / CR 1102 Bank` absent | `MISSING` |
| AP Aging Report & Vendor Statement | Absent | Absent | N/A | `MISSING` |
| Chart of Accounts `2010 Accounts Payable` | Absent (`seed_tenant.py:8-34`) | Absent | N/A | `MISSING` |

**Impact:** Every non-payroll school outflow budgeted in `future-academy-ye` (`5,760,000 YER` Rent/Utilities/Maintenance on `5400`, `1,890,000 YER` Stationery/Uniforms/Spares on `5300`, and `2,200,000 YER` CapEx IT/Equipment on `1500` — totaling **`9,850,000 YER`** or **51.6% of budgeted annual outflows**) currently has **zero operational accounting path** into the General Ledger!

---

## 3. Domain E — Cash, Bank, Payment Gateways & Campus Edge Sync Audit

### 3.1 Cash, Bank Transfer Verification & Payment Gateway Webhooks (`finance/router.py:1138-1968`)
- **What Works Well:**
  - `POST /api/v1/finance/receipts` requires an `Idempotency-Key` header and replays the existing receipt cleanly on duplicate submission (`finance/router.py:1147-1185`).
  - `BANK_TRANSFER` sets `verification_status = 'PENDING_VERIFICATION'` and withholds GL posting & invoice balance reduction until `PATCH /api/v1/finance/receipts/{id}/verify` approves it (`finance/router.py:1219-1220, 1505-1622`).
  - `POST /api/v1/finance/receipts/{id}/proof` validates parent-child ownership via `student_guardians`, enforces allowlisted extensions, enforces 10 MB size cap, prevents path traversal via `.resolve().is_relative_to()`, and stores SHA-256 checksums (`finance/router.py:1337-1446`).
  - `POST /api/v1/finance/webhooks/{gateway}` verifies HMAC-SHA256 signature and 300-second replay window (`finance/router.py:1625-1655`).
  - `GET /api/v1/finance/receipts/{id}/pdf` renders a white-labeled bilingual Arabic RTL / English LTR WeasyPrint PDF receipt with SSRF-protected URL fetcher (`finance/router.py:1791-1968`).
- **Critical & High Defects Found:**
  1. **`[AUD-HIGH-04]` No Segregation of Duties on Bank Transfer Verification:** `verify_bank_transfer_receipt()` (`finance/router.py:1506-1581`) never checks `rec["received_by"] != current_user.user_id`. A cashier who enters a fraudulent `BANK_TRANSFER` receipt can verify and post it to GL themselves.
  2. **`[AUD-HIGH-02]` FX Rate Dropped on Verification & Webhook GL Posting:**
     - `verify_bank_transfer_receipt()` (`finance/router.py:1593-1603`) calls `post_receipt_journal(...)` **without** `currency_code` or `fx_rate_used`, defaulting every verified USD bank transfer to `YER` at `fx_rate=1.000000`!
     - `handle_payment_gateway_webhook()` (`finance/router.py:1755-1765`) computes `tx_currency` and `fx_rate` for `payment_receipts`, then calls `post_receipt_journal(...)` **without** passing `currency_code=tx_currency, fx_rate_used=fx_rate`!
  3. **`[AUD-MED-06]` PDF Receipt Currency Hardcoding:** `export_bilingual_fee_receipt_pdf()` (`finance/router.py:1804, 1934`) ignores `payment_receipts.currency_code` and `fx_rate_used`, always printing `tenant.currency_code` (e.g., printing `YER` on a `USD` receipt).
  4. **Missing Bank Reconciliation & Cash Register Shift Close:** No bank statement import/reconciliation (`1102` GL vs. bank statement) and no daily cashier cash-box handover / Z-report reconciling `1101 Cash on Hand` physical cash counts to issued receipts.
  5. **Missing `CHEQUE` Lifecycle:** `CHEQUE` is accepted in `payment_receipts` (`0001:545`) and immediately marked `VERIFIED` and posted to `1102 Bank` (`finance/router.py:1219-1220`, `gl_service.py:390-396`) with no post-dated cheque clearing (`Cheques in Clearing`) or bounced/dishonored cheque reversal workflow.

### 3.2 Campus Edge Offline Sync Audit (`cloud_sync_router.py` & `edge_agent.py`)
- **What Works Well:**
  - Constant-time SHA-256 Edge node token authentication (`cloud_sync_router.py:92-163`), `X-Edge-Node-Id` body-vs-header matching (`line 673`), strict table allowlist (`ALLOWED_SYNC_TABLES`, `lines 45-55`), per-event `SAVEPOINT` isolation (`begin_nested()`, `line 713`), and `processed_sync_events` deduplication (`lines 689-699, 718-728`).
- **Critical Defects Found (`AUD-CRIT-08`, `AUD-HIGH-16`):**
  1. **`[AUD-CRIT-08]` `_apply_payment_receipt()` Crashes on 100% of Offline Receipts (`cloud_sync_router.py:216-282`):**
     - Line `220-224`: `INSERT INTO payment_receipts (id, receipt_no, invoice_id, amount, payment_method, reference_no, verification_status, idempotency_key, received_by, received_at)`
     - **Four simultaneous DDL mismatches against `0001:539-554`:** (i) `reference_no` does not exist (actual: `external_reference`), (ii) `received_at` does not exist (actual: `paid_at`), (iii) `student_id UUID NOT NULL` is omitted completely, (iv) `currency_code`/`fx_rate_used`/`base_currency_amount` are omitted (defaulting all offline receipts to `YER` at `1.0`).
     - Line `260`: `new_status = "PAID" if new_paid >= net_amt else "PARTIALLY_PAID"` — **`'PARTIALLY_PAID'` violates `student_invoices` CHECK constraint** (`'UNPAID'`, `'PARTIAL'`, `'PAID'`, `'CANCELLED'`).
     - Line `258`: No overpayment check (`new_paid > net_amt`) when dual-desk offline + online payments arrive concurrently!
     - Line `271-281`: Never passes `currency_code`/`fx_rate_used` to `post_receipt_journal()`, never binds `set_pg_audit_actor()`, and never verifies `edge_node["campus_code"]` matches `inv["campus_id"]`.
  2. **`[AUD-CRIT-08]` `_apply_inventory_transaction()` Crashes on 100% of Offline Store Events (`cloud_sync_router.py:606-648`):**
     - Inserts `quantity`, `student_id`, `performed_by` (actual columns in `0001:675-687`: `campus_id NOT NULL`, `stock_delta NOT NULL`, `reference_student_id`, `created_by`).
     - Updates `inventory_items SET stock_qty = GREATEST(0, stock_qty + :delta), updated_at = NOW()` (actual column in `0001:652`: `quantity_on_hand`, and **no `updated_at` column**).
     - Never posts GL (`post_inventory_sale_journal`) when an offline `STUDENT_SALE` syncs!
  3. **`[AUD-HIGH-16]` `edge_agent.py` Drops Cloud Delta Events (`edge_agent.py:147-160`):**
     - `edge_agent.py` receives `result["server_events"]` from Cloud, advances `STATE_FILE` watermark `last_pulled_seq`, logs `pulled_delta=%d`, and **never applies a single `server_event` to the local Edge PostgreSQL database**! Therefore, online payments (`GW-RCP-...`) made on the Cloud Parent Portal never appear on the local Campus Edge cashier screen, virtually guaranteeing duplicate offline cash collections!
  4. **Missing Outbox Trigger on Cloud Writes:** Cloud routers (`finance/router.py`, `operations/router.py`, `attendance/router.py`) do **not** insert rows into `outbox_sync_events` when Cloud records receipts or invoices, meaning Cloud-originated financial updates are never even queued for Edge delta pull!
