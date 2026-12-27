# 12 — Evidence Index & Source References

**Audit Mode Verification:** Strict Read-Only Audit. Zero application files (`.py`, `.ts`, `.tsx`, `.sql`, `.yml`, `.json`, `.sh`) were modified, no migrations were executed, and no files were deleted. Only the 12 reports in `docs/accounting-audit/` were authored.

---

## 1. Primary Files Inspected (Direct Line-Level Forensic Evidence)

| File Path | Lines Inspected | Key Accounting / Technical Evidence Extracted |
|---|---|---|
| `backend/alembic_tenant/versions/0001_init_tenant_schema.py` | 1–961 | Core DDL for `academic_years` (`name_en`, `name_ar`, `is_current`), `guardians` (`phone_primary`, `phone_whatsapp`), `gl_accounts`, `journal_entries` (`reference_type` CHECK, `status`), `journal_lines` (`ON DELETE CASCADE`, XOR check only), `fee_structures`, `installment_schedules`, `student_scholarships`, `student_invoices` (`status` CHECK), `payment_receipts` (`student_id NOT NULL`, `external_reference`, `paid_at`, `idempotency_key UNIQUE`), `payroll_runs`, `payroll_items`, `inventory_items` (`quantity_on_hand`, no `unit_cost`), `inventory_transactions` (`campus_id`, `stock_delta`, `reference_student_id`, `created_by`), `approval_requests` (no self-approval CHECK), `audit_logs` + `trg_audit_logs_immutable` + 4 row-audit triggers. |
| `backend/alembic_tenant/versions/0002_cms_comms_and_audit.sql` | 1–243 | Confirmed orphan raw SQL file outside Alembic revision graph (contents duplicated in `0001`). |
| `backend/alembic_tenant/versions/0003_equity_budget_fx_and_stages.py` | 1–306 | DDL for `fx_rates` (`NUMERIC(18,6)`, `CHECK (rate > 0)`), `budget_lines` (`cost_class IN ('OPEX','CAPEX')` missing `'REVENUE'`), `shareholders_equity`, `custodian_clearing_entries`, `programs_or_grades`/`sections` stage columns, and FX snapshot columns on `journal_lines`, `student_invoices`, `payment_receipts`. Confirmed `journal_entries.reference_type` CHECK was NOT updated. |
| `backend/seed_tenant.py` | 1–205 | Verified 27 CoA rows (`1000–5400`), `2100` vs. `2200 Taxes & Zakat Payable`, and default RBAC permission matrix (including `PARENT` missing `finance.receipts.write`). |
| `backend/app/modules/finance/gl_service.py` | 1–941 | Verified `ACCOUNT_SALARIES_PAYABLE == ACCOUNT_TAXES_ZAKAT_PAYABLE == "2200"` (`lines 51-52`), `ReferenceType` adding `EQUITY`/`CUSTODIAN` (`lines 30-40`), `validate_balanced_lines`, `post_journal_entry`, `post_invoice_journal` (upfront rev & `5100` expense), `post_receipt_journal`, `post_payroll_journal`, `post_inventory_sale_journal` (no COGS), `compute_trial_balance` (`LEFT JOIN` bug `lines 507-513` + raw currency sum `lines 505-506`), `compute_income_statement` (raw currency sum `lines 582-583`), `compute_budget_vs_actual` (`academic_years.name`/`is_active` crash `lines 654, 664-666`, raw currency sum `lines 740-741`, GL actual double-counting `lines 783-785`). |
| `backend/app/modules/finance/router.py` | 1–2115 | Audited all 16 finance endpoints: `_enqueue_fee_receipt_notification` (`guardians.phone` crash `line 386`), fee structures, installments, scholarships, single/batch invoicing, `collect_payment_receipt` (`FOR UPDATE`, cross-currency balance check gap `lines 1208-1237`), proof upload (`lines 1337-1446`), pending verification queue, `verify_bank_transfer_receipt` (no SoD, drops FX `lines 1506-1622`), HMAC webhook (drops FX `lines 1625-1785`), WeasyPrint receipt PDF (hardcodes `tenant.currency_code` `lines 1804, 1934`), Trial Balance, Income Statement, BvA, and read-only `GET /equity` (`lines 2027-2114`). |
| `backend/app/modules/hr/router.py` | 1–784 | Audited staff profiles, bulk attendance, leaves, payroll run generator, salary slips, `post_payroll_run_to_gl` (net-only posting, no SoD, no disbursement step `lines 645-716`), and Public ministry payroll export. |
| `backend/app/modules/operations/router.py` | 1–708 | Audited transport routes/assignments/boarding (no billing link), library loans/returns (fines unposted `lines 453-486`), inventory items & transactions (`ADJUSTMENT` always negative `line 637`; `STOCK_IN` & COGS unposted `lines 684-696`). |
| `backend/app/modules/sync/cloud_sync_router.py` | 1–983 | Audited SHA-256 Edge auth, `ALLOWED_SYNC_TABLES`, `processed_sync_events`, `_apply_payment_receipt` (`reference_no`/`received_at`/missing `student_id`/`'PARTIALLY_PAID'` `lines 216-282`), `_apply_inventory_transaction` (`quantity`/`stock_qty`/`student_id`/`performed_by` `lines 596-648`), and Edge node governance endpoints. |
| `backend/edge_agent.py` | 1–183 | Verified `sync_once()` pushes local outbox rows, marks accepted/duplicate IDs, updates `last_pulled_seq`, and drops `server_events` without applying them locally (`lines 147-160`). |
| `backend/app/core/security.py` | 1–413 | Verified JWT decode/revocation, wildcard RBAC, `set_pg_audit_actor`, and `assert_campus_access` `UUID` vs `list[str]` bug (`lines 108-116, 289`). |
| `backend/app/core/tenancy.py` | 1–295 | Verified DB-per-tenant resolution, Fernet credential encryption, `get_tenant_db` auto-commit, hardcoded `CHANGE_ME_...` defaults (`lines 28-29`), and missing `statement_cache_size=0` for PgBouncer (`lines 72-77, 95-101`). |
| `backend/app/main.py` | 1–144 | Verified router registrations (14 routers), locale middleware, CORS, and `/media` mount. |
| `backend/scripts/import_budget_xlsx.py` | 1–744 | Verified 2026–2027 dry-run dataset (`36M` rev / `19.095M` outflows / `16.905M` surplus, 35 grades, 7 partners / 40 shares / `39.538M` YER, `7.8M` YER open custodian), live import crash on `academic_years.name`/`is_active` (`lines 421-423`), and sub-ledger seeding without GL opening entries (`lines 521-603`). |
| `backend/scripts/post_cutover_audit.py` | 1–563 | Verified read-only session enforcement, 5 checked triggers, and global raw `SUM(debit)==SUM(credit)` query (`lines 409-415`). |
| `backend/tests/test_release_contracts.py` | 1–693 | Verified AST extraction loader (`lines 61-165`), inline mocked arithmetic (`lines 495-615`), and assertion locking in broken `stock_qty` (`line 622`). |
| `backend/tests/test_edge_sync_chaos.py` | 1–454 | Verified detached `InMemoryTenantLedger` simulator (`lines 29-257`) with zero imports from `cloud_sync_router.py`. |
| `deploy/docker-compose.prod.yml` | 1–177 | Verified PgBouncer `POOL_MODE: transaction` (`line 37`) and PostgreSQL 16 Alpine topology. |
| `frontend/src/components/dashboard/SchoolAdminDashboard.tsx` | 1–1160 | Verified hardcoded `BUDGET_VS_ACTUAL_LINES`, `SHAREHOLDERS_SEED`, local-state custodian settle (`lines 213-222`), wrong verify decision enum `"VERIFIED"`/`"REJECTED"` (`lines 236-245`), raw API strings (`lines 816-817, 1150`), and placeholder cards (`lines 1119-1154`). |
| `frontend/src/components/portal/ParentStudentPortal.tsx` | 1–411 | Verified 4 contract errors on parent transfer upload (`lines 135-157`: `finance.receipts.write` 403, `reference_no`, body `idempotency_key`, swallowed error). |
| `src/components/erp/SchoolAdminWorkspace.tsx` | 1–350 | Verified preview workspace interactive local-state ERP shell separated from live API backend. |

---

## 2. Repository-Wide `grep` Verification Evidence
Executed read-only search across `backend/`, `frontend/`, and `src/` for `approval_requests`, `post_journal_entry`, `gl_accounts`, `/api/v1/finance`, `/api/v1/hr`, `/api/v1/operations`:
- Confirmed **zero** runtime SQL references to `approval_requests` in `backend/app/`.
- Confirmed **zero** CoA CRUD, Manual Journal Entry, AP/Vendor, Fixed Assets, Tax/Zakat, or Fiscal Period Close endpoints anywhere in `backend/app/modules/`.
- Confirmed **zero** frontend `fetch` calls to `/api/v1/finance/reports/trial-balance`, `/income-statement`, `/budget-vs-actual`, `/equity`, `/api/v1/hr/*`, or `/api/v1/operations/*` in `frontend/src/`.

---

## 3. Deliverable Index (`docs/accounting-audit/`)

1. `01-Executive-Summary.md` — Audit verdict (`40.29 / 100`, HOLD GO-LIVE), top 10 blockers, Domain A–P executive scorecard.
2. `02-Architecture-and-Data-Integrity-Review.md` — DB-per-tenant, PgBouncer transaction mode, PG16 constraints/triggers, SQL schema drift matrix, Alembic chain.
3. `03-Core-Accounting-and-GL-Audit.md` — Domains A & B: 27-row CoA audit, `2200` collision, TB `LEFT JOIN` & currency-mixing defects, GL posting matrix.
4. `04-AR-AP-Cash-Bank-and-Edge-Sync-Audit.md` — Domains C, D & E: AR, missing AP 3-way match, bank verification/webhooks, Edge sync SQL bugs & dropped deltas.
5. `05-Multi-Currency-CapEx-CostCenters-and-Budgeting-Audit.md` — Domains F, G, H & I: FX snapshots & IAS 21, missing Fixed Assets, 35-grade cost centers, BvA crashes & double-counting.
6. `06-Tax-Zakat-Closing-Equity-and-Custodian-Audit.md` — Domains J, K & L: Tax/Zakat, missing period lock & rollover, Equity (`3100`) & Custodian (`1150`) gaps.
7. `07-Financial-Reporting-and-IFRS-IAS-Compliance.md` — Domains M & O: Statutory financial statements & IAS 1/2/7/16/19/20/21 + IFRS 15 assessment.
8. `08-Internal-Controls-RBAC-and-Audit-Trail.md` — Domain N: Campus ABAC UUID bug, dead `approval_requests`, missing SoD, 11 unaudited financial tables.
9. `09-ERP-Module-Integration-and-UI-Traceability.md` — Domain P: HR/Operations GL gaps, UI-to-API traceability breakages, and test-suite blind spot analysis.
10. `10-Weighted-Scoring-Matrix-and-Gap-Register.md` — Verified 100% weighted scoring table (`40.29 / 100`) & 42-item Master Gap Register.
11. `11-Remediation-Roadmap-and-GoLive-Gates.md` — Phased P0/P1/P2 remediation plan and 8 objective Go-Live gates.
12. `12-Evidence-and-Source-References.md` — Complete file/line inspection log and verification proof.
