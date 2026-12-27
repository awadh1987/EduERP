# 02 — Accounting Modules Inventory / جرد الوحدات المحاسبية

Inventory of every finance-relevant component found in the repository, traced across the layers. "UI" means a frontend call site that invokes the endpoint. Test coverage is described as **Mock** (unit test with mocked DB or static source assertions), **DB** (real PostgreSQL), or **None**.

## 1. Platform Architecture (finance-relevant)

| Layer | Technology | Location |
|---|---|---|
| Backend API | FastAPI, async SQLAlchemy 2 (raw SQL via `text()`) | `backend/app/main.py` (routers mounted L172–209) |
| Finance domain | Python services, `Decimal` arithmetic | `backend/app/modules/finance/` |
| Tenant DB | PostgreSQL, **one database per school** | `backend/app/core/tenancy.py` |
| Control plane DB | SaaS plans, invoices, payments | `backend/alembic_control/versions/0005_saas_billing_and_gates.py` |
| Migrations | Alembic tenant chain 0001 → 0003 → 0004 → … → 0016 (0002 is a legacy `.sql` file consolidated into 0001) | `backend/alembic_tenant/versions/` |
| Frontend | Next.js App Router, bilingual AR/EN | `frontend/src/components/dashboard/SchoolAdminDashboard.tsx`, `LiveModulePanels.tsx`, `LiveOperationsPanels.tsx`, `portal/ParentStudentPortal.tsx` |
| Edge sync | Offline campus nodes push/pull receipts | `backend/edge_agent.py`, `backend/app/modules/sync/cloud_sync_router.py` |
| Tests | `unittest` / pytest-compatible, mock-based | `backend/tests/` |

## 2. Module Inventory

| # | Module | Backend files | Key endpoints | DB tables (migration) | UI | Tests | Overall status |
|---|---|---|---|---|---|---|---|
| 1 | GL engine | `finance/gl_service.py` (1,375 lines) | — (library) | `gl_accounts`, `journal_entries`, `journal_lines` (0001; 0003 FX cols; 0004 triggers, `allow_posting`, `reversed_entry_id`, `program_grade_id`) | — | Mock | IMPLEMENTED BUT DEFECTIVE |
| 2 | Chart of Accounts | `seed_tenant.py` L241–281 | none (read-only via joins) | `gl_accounts` | None | Mock (static) | PARTIALLY IMPLEMENTED |
| 3 | Manual journals & reversal | `finance/subledgers_router.py` L310–375 | `POST /api/v1/finance/journals`, `POST /journals/{id}/reverse`, `GET /journals` (`finance/router.py` L2557) | same | List only | Mock | IMPLEMENTED BUT DEFECTIVE |
| 4 | Fee structures & installments | `finance/router.py` L455–688, L2718–2765 | `POST/GET/PATCH/DELETE /fee-structures`, `POST /fee-structures/{id}/installments/generate` | `fee_structures`, `fee_installment_schedules` (0001) | Create/edit/delete; no installments UI | Mock (contract) | IMPLEMENTED BUT DEFECTIVE |
| 5 | Scholarships & discounts | `finance/router.py` L321–398, L691–782 | `POST/GET /scholarships` | `scholarships_and_grants` (0001) | None | None | IMPLEMENTED |
| 6 | Student invoicing | `finance/router.py` L785–1240, L1344–1470 | `POST /invoices`, `POST /invoices/generate-batch`, `GET /invoices`, `POST /invoices/{id}/issue`, `POST /invoices/{id}/void` | `student_invoices` (0001; 0003 FX; 0004 paid bounds; 0005 v2 statuses + `void_approval_request_id`) | Create + list | Mock | IMPLEMENTED BUT DEFECTIVE |
| 7 | Receipts & bank-proof queue | `finance/router.py` L1474–1985, L2184–2365, L2515–2555 | `POST /receipts`, `POST /receipts/{id}/proof`, `GET /receipts/pending-verification`, `PATCH /receipts/{id}/verify`, `GET /receipts`, `GET /receipts/{id}/pdf` | `payment_receipts` (0001; 0003 FX) | List + verify; portal transfer + proof | Mock | IMPLEMENTED |
| 8 | Gateway webhooks (legacy) | `finance/router.py` L77–128, L1986–2178 | `POST /finance/webhooks/{gateway}` | `payment_receipts`, `outbox_sync_events` | — | Mock (HMAC) | IMPLEMENTED BUT DEFECTIVE |
| 9 | Tenant payment gateways & online checkout | `payments/service.py` L1253–1965, `payments/router.py` L427–600, L685 | `GET/PUT/DELETE /finance/payment-gateways`, `POST /finance/online-checkout`, `POST /public/…/tenant-payments/{slug}/{provider}` | `tenant_payment_gateways`, `tenant_payment_webhook_events` (0016) | Gateway config | Mock | IMPLEMENTED BUT DEFECTIVE |
| 10 | Maker-checker (legacy finance) | `finance/router.py` L1243–1342 | `POST /finance/approvals`, `PATCH /finance/approvals/{id}/decide` | `approval_requests` (0001; 0004 CHECK) | None | Mock | IMPLEMENTED |
| 11 | Enterprise approval engine | `approvals/service.py`, `approvals/wiring.py`, `approvals/router.py`, `approvals/seed_workflows.py` | `/api/v1/approvals/*` | `approval_*` (0014) | Approvals workspace | Mock | IMPLEMENTED BUT DEFECTIVE (finance execution) |
| 12 | Accounts Payable | `finance/subledgers_router.py` L59–98, L720–1277 | `POST/GET /ap/vendors`, `POST /ap/purchase-orders`, `POST /ap/grns`, `POST /ap/invoices`, `POST /ap/invoices/{id}/pay`, `GET /ap/aging` | `vendors`, `purchase_orders`, `po_lines`, `goods_received_notes`, `grn_lines`, `ap_invoices`, `ap_payments` (0004) | None | Mock (3-way match pure fn) | PARTIALLY IMPLEMENTED |
| 13 | Fixed assets | `finance/subledgers_router.py` L101–140, L1280–1570 | `POST /fixed-assets`, `POST /fixed-assets/depreciation/run`, `POST /fixed-assets/{id}/dispose` | `fixed_assets`, `asset_depreciation_entries` (0004) | None | Mock (pure fns) | PARTIALLY IMPLEMENTED |
| 14 | Fiscal periods & year-end | `finance/subledgers_router.py` L1573–1775; guard `gl_service.py` L248–275 | `POST/GET /periods`, `POST /periods/{id}/close`, `POST /periods/year-end-close` | `fiscal_periods` (0004) | None | Mock | IMPLEMENTED BUT DEFECTIVE |
| 15 | Financial reports | `gl_service.py` L739–1375; routes `finance/router.py` L2370–2420, `subledgers_router.py` L378–402, L1222 | `GET /reports/trial-balance`, `/reports/income-statement`, `/reports/balance-sheet`, `/reports/ar-aging`, `/reports/budget-vs-actual`, `/ap/aging` | — | BvA only | Mock | IMPLEMENTED BUT DEFECTIVE |
| 16 | Budgeting | `finance/router.py` L2586–2716; `gl_service.py` L1050; `scripts/import_budget_xlsx.py` | `POST/PATCH/DELETE /budgets`, `GET /reports/budget-vs-actual` | `budget_lines` (0003; 0004 cost_class) | CRUD + report | Mock | IMPLEMENTED BUT DEFECTIVE |
| 17 | Equity & custodian clearing | `finance/router.py` L2423–2512, L2752–2870; `subledgers_router.py` L405–577 | `GET /equity`, `POST/PATCH/DELETE /equity/shareholders`, `POST /equity/contributions`, `POST /custodian-clearing/{id}/settle` | `shareholders_equity`, `custodian_clearing_entries` (0003; 0004 JE links) | CRUD + settle | Mock (query contract) | IMPLEMENTED BUT DEFECTIVE |
| 18 | Multi-currency | `gl_service.py` L91–150 | — | `fx_rates` (0003) | None | Mock | IMPLEMENTED BUT DEFECTIVE |
| 19 | Payroll (HR) | `hr/router.py` L481–910, L1588 | `POST /hr/payroll/runs/generate`, `GET /…/slips`, `POST /…/post-gl`, `POST /…/disburse`, `DELETE /…/{id}` | `payroll_runs`, `payroll_items` (0001) | Generate, post, delete | Mock | IMPLEMENTED BUT DEFECTIVE |
| 20 | Payroll payouts (WPS/wallet) | `payments/service.py` L185–375, L1970–2371; `payments/router.py` L595–668 | `GET/PUT /hr/staff/{id}/payout-method`, `POST /hr/payroll/{run_id}/disburse` | `staff_payout_methods`, `payroll_disbursement_batches` (0016) | None | Mock | IMPLEMENTED BUT DEFECTIVE (C02) |
| 21 | Inventory / school store | `operations/router.py` L607–740 | `POST /operations/inventory/transactions` | `inventory_items`, `inventory_transactions` (0001; 0004 `unit_cost`) | Ops panels | Mock | IMPLEMENTED |
| 22 | Canteen wallet / POS | `campus_life/router.py` L99–190, L326–600 | `POST /campus-life/canteen/pos/checkout`, `GET/POST /canteen/wallets`, `GET /canteen/transactions` | `student_wallets`, `canteen_pos_transactions` (0010) | Wallet CRUD | Mock | IMPLEMENTED BUT DEFECTIVE (no GL) |
| 23 | Library fines | `library/router.py` L67–110, L300–400 | `POST /library/fines/post-to-gl`, `GET /library/fines` | `library_fines` (0010) | API helper `phaseE4Api.ts` L33 | Mock | IMPLEMENTED BUT DEFECTIVE (no GL) |
| 24 | Transport | `operations/router.py` (assignments) | `/operations/transport/*` | `transport_routes`, `student_transport_assignments` (0001) | Yes | — | MISSING (billing) |
| 25 | Edge offline receipts | `sync/cloud_sync_router.py` L200–345, L740–770 | `/api/v1/sync/*` | `outbox_sync_events`, `processed_sync_events` (0001) | — | Mock (chaos sim) | IMPLEMENTED |
| 26 | SaaS billing (platform) | `billing/service.py`, `billing/router.py`, `payments/service.py` L426–1250 | `/super-admin/billing/*`, `/tenant-billing/*` | `saas_*` (control 0005, 0007) | Super-admin console | Mock | NOT APPLICABLE to school GL |
| 27 | Audit trail | mig0001 L871–1010; mig0003 L247–270; mig0004 L500–540 | — | `audit_logs` (append-only triggers) | — | Mock (static) | IMPLEMENTED |
| 28 | Bank / cash management | — | — | — | — | — | MISSING |
| 29 | Tax engine | — | — | — | — | — | MISSING |
| 30 | Cost centers | — | — | `journal_lines.program_grade_id` (unused) | — | — | MISSING |

## 3. Chart of Accounts as Seeded (`seed_tenant.py` L241–281)

| Code | Name (EN) | Type | Parent | Used by code? |
|---|---|---|---|---|
| 1000 | Assets (header) | ASSET | — | Header (postable on new tenants: H07) |
| 1101 | Main Cash Box | ASSET | 1000 | Receipts CASH, payroll cash |
| 1102 | Bank Current Accounts | ASSET | 1000 | Transfers, cheques, AP pay, payroll |
| 1103 | Online Payment Gateway Clearing | ASSET | 1000 | Gateway/wallet receipts (never settled) |
| 1150 | Custodian / Collector Clearing | ASSET | 1000 | Custodian settle |
| 1200 | Student Tuition Receivable | ASSET | 1000 | Invoices, receipts, store credit sales |
| 1210 | Ministry Grants Receivable | ASSET | 1000 | Public-sector invoices |
| 1300 | Books & Uniforms Inventory | ASSET | 1000 | Stock-in, COGS |
| 1500 | Fixed Assets – IT & Equipment | ASSET | 1000 | **All** assets |
| 1590 | Accumulated Depreciation | ASSET (contra, implicit) | 1000 | Depreciation |
| 2000 | Liabilities (header) | LIABILITY | — | — |
| 2010 | Accounts Payable – Vendors | LIABILITY | 2000 | AP, stock-in |
| 2100 | Unearned Tuition Revenue | LIABILITY | 2000 | **Wrongly** debited by payouts (C02); unused by billing (C04) |
| 2150 | Salaries & Wages Payable | LIABILITY | 2000 | Payroll accrual; **wrongly** credited by wallet top-ups (H02) |
| 2200 | Taxes & Zakat Payable | LIABILITY | 2000 | All payroll deductions (H12) |
| 2300 | Student Security Deposits | LIABILITY | 2000 | Unused |
| 3000 | Equity & Capital (header) | EQUITY | — | — |
| 3100 | Paid-in Partner Capital | EQUITY | 3000 | Equity contribution (broken endpoint H04) |
| 3110 | Shareholder Contributions & Retained Surplus | EQUITY | 3000 | Year-end close (mixed purpose, H05) |
| 4000 | Operating Revenue (header) | REVENUE | — | — |
| 4100 | Tuition Fee Revenue | REVENUE | 4000 | All single invoices, exam/registration fees |
| 4190 | Scholarships & Discounts Contra-Revenue | REVENUE | 4000 | Approval engine only (never posted) |
| 4200 | Transport & Bus Fee Revenue | REVENUE | 4000 | Only if fee structure maps it (UI cannot) |
| 4300 | Books & Uniform Sales | REVENUE | 4000 | Store sales |
| 4400 | Government Capitation Grants | REVENUE | 4000 | Ministry invoices |
| 4410 | Foreign Exchange Gain | REVENUE | 4000 | **Asset disposal gains** (H13) |
| 5000 | Operating Expenses (header) | EXPENSE | — | — |
| 5050 | COGS (Books & Uniforms) | EXPENSE | 5000 | Store sales |
| 5100 | Scholarships & Sibling Discounts | EXPENSE | 5000 | Invoice discounts (M01) |
| 5110 / 5120 | Bus drivers / daily laborers | EXPENSE | 5000 | Unused |
| 5200 | Academic & Admin Salaries | EXPENSE | 5000 | Payroll gross |
| 5210 | Taxes, Zakat & Licensing | EXPENSE | 5000 | Unused |
| 5300 / 5310 / 5400 | Consumables / Fleet / Utilities | EXPENSE | 5000 | Via AP bills only |
| 5450 | Foreign Exchange Loss | EXPENSE | 5000 | **Asset disposal losses** (H13) |
| 5500 | Depreciation Expense | EXPENSE | 5000 | Depreciation |

Accounts referenced by code but **absent** from the CoA: `1110` and `4160` (canteen, `campus_life/router.py` L174–178), `4150` (library fines default, mig0010 L167).

## 4. Automated Posting Map (as implemented)

| Event | Function | DR | CR | Entry date |
|---|---|---|---|---|
| Invoice issue (parent) | `post_invoice_journal` | 1200 net + 5100 discount | 4100 / fee-structure revenue (gross) | today |
| Invoice issue (ministry) | same | 1210 | 4400 | today |
| Receipt (verified) | `post_receipt_journal` | 1101 / 1102 / 1103 | 1200 or 1210 | today / edge timestamp |
| Invoice void | `reverse_journal_entry` | mirror | mirror | today |
| Payroll accrual | `post_payroll_journal` | 5200 gross | 2200 deductions, 2150 net (or 1102) | 1st of month |
| Payroll disbursement (HR) | `post_payroll_disbursement_journal` | 2150 | 1102 / 1101 | chosen / today |
| Payroll disbursement (payouts) | `disburse_payroll_run_with_payouts` | **2100** | 1102 / 1103 / 1101 | chosen / today |
| Store sale | `post_inventory_sale_journal` | 1101 or 1200; 5050 | 4300; 1300 | today |
| Stock-in | `post_inventory_stock_in_journal` | 1300 | 2010 | today |
| AP bill | `create_ap_vendor_bill` | expense GL (incl. tax) | 2010 | bill date |
| AP payment | `pay_ap_vendor_bill` | 2010 | 1102 / 1101 | payment date |
| Asset capitalization | `capitalize_fixed_asset` | 1500 | 2010 / 1102 / 1101 | acquisition date |
| Depreciation | `run_monthly_depreciation` | 5500 | 1590 | run date |
| Asset disposal | `dispose_fixed_asset` | proceeds, 1590, **5450 loss** | 1500, **4410 gain** | disposal date |
| Equity contribution | `record_partner_equity_contribution` | 1102 / 1101 | 3100 | effective date (**fails CHECK**) |
| Custodian settle | `settle_custodian_clearing_entry` | 1102 / 1101 | 1150 | settlement date |
| Year-end close | `execute_year_end_closing` | revenues | expenses, 3110 net | end date (bypasses lock) |
| Online gateway (tenant) | `process_tenant_payment_webhook` | 1103 / configured | 1200 / wallet liability (2150) / 4100 | today, **FX 1.0** |
| Canteen spend, wallet upsert, library fine, approval-engine finance | — | **not posted** | — | — |
