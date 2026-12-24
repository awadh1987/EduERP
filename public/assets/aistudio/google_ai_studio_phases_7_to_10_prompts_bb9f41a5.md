# Google AI Studio Multi-Phase Continuation Prompts (Phases 7–10)

Feed these prompts **one phase at a time** into Google AI Studio after uploading:
- `GAP_AUDIT_AND_REMEDIATION_PLAN.md`
- `DEPLOY_INFRA_AND_DEVOPS_SPEC.md`
- `school_erp_ready_data_2026_2027-v2.xlsx`

Verify each phase compiles cleanly before moving to the next.

---

## Phase 7: Infrastructure, Fleet CLI (`manage.py`) & Repository Hygiene
> **Copy & Paste into Google AI Studio:**
> "Read `GAP_AUDIT_AND_REMEDIATION_PLAN.md` and `DEPLOY_INFRA_AND_DEVOPS_SPEC.md`. Complete the missing deployment and fleet tooling:
> 1. Add `boto3>=1.35.0` to `backend/requirements.txt` if missing.
> 2. Create `backend/Dockerfile` with WeasyPrint system dependencies and `fonts-noto-core` for Arabic RTL PDF shaping.
> 3. Create `backend/manage.py` implementing `migrate-all-tenants`.
> 4. Create `deploy/docker-compose.prod.yml`, `deploy/docker-compose.edge.yml`, `deploy/nginx/default.conf` (custom domain + `/media/` routing), and `deploy/setup_backup_cron.sh`.
> 5. Verify `backend/app/main.py` registers all routers (`auth`, `sis`, `academics`, `attendance`, `lms`, `finance`, `hr`, `operations`, `branding`, `communications`, `admin_cms`, `backups`, and `sync`)."

---

## Phase 8: Domain Upgrades from `school_erp_ready_data_2026_2027-v2.xlsx`
> **Copy & Paste into Google AI Studio:**
> "Read `GAP_AUDIT_AND_REMEDIATION_PLAN.md` (Section 5) and `school_erp_ready_data_2026_2027-v2.xlsx`. Generate Alembic migration `backend/alembic_tenant/versions/0003_equity_budget_fx_and_stages.py` and matching API/UI updates:
> 1. Add `shareholders` and `shareholder_transactions` tables linked to GL `3100` (Paid-in Partner Capital) and Custodian Clearing `1150`.
> 2. Add `currency_code`, `fx_rate_used`, and `base_currency_amount` snapshot columns to `student_invoices`, `payment_receipts`, and `journal_lines` (defaulting to `YER` with locked FX rates at posting time, e.g., `530.00`).
> 3. Add `budget_lines` supporting `cost_class` (`OPEX`/`CAPEX`), `period_half` (`H1`/`H2`), `month_no`, and seasonal/gender-segmented tuition budgets, plus a Budget-vs-Actual report endpoint.
> 4. Upgrade `programs_or_grades` and `sections` to include `stage_code`, `stage_name_en`, `stage_name_ar`, supporting the full separated hierarchy from **Pre-0 (`PRE0`)** through **Post-College (`PG-PHD`)** (`sequence_order` 1–23).
> 5. Update `frontend/src/components/dashboard/SchoolAdminDashboard.tsx` with tabs for **Shareholders & Equity**, **Custodian Clearing (GL 1150)**, and **Budget vs. Actual (YER/USD)**."

---

## Phase 9: Release Contract Tests & Live Adapter Hardening
> **Copy & Paste into Google AI Studio:**
> "Using `P0_P1_PRELAUNCH_CHECKLIST_AND_TESTS.md`, create `backend/tests/test_release_contracts.py` verifying:
> 1. JWT and `Idempotency-Key` (UUIDv4) header contracts.
> 2. Balanced double-entry postings (`SUM(debit) == SUM(credit)`) for invoices, verified receipts, payroll runs, and equity transactions.
> 3. Idempotent `POST /api/v1/sync/push` replay deduplication via `processed_sync_events`.
> 4. Deterministic conflict resolution for offline receipts (append-only), attendance (latest timestamp wins), and inventory (`stock_delta` clamped at 0).
> 5. Add structured logging with `tenant_id` and `request_id` correlation across FastAPI middleware and Celery tasks."

---

## Phase 10: Production Build, Restore Drill & Cutover Verification
> **Copy & Paste into Google AI Studio:**
> "Prepare the final live-release verification runbook and scripts:
> 1. Ensure `frontend` builds cleanly with zero TypeScript errors (`npx next typegen && npx tsc --noEmit && npm run build`).
> 2. Ensure `pytest backend/tests/test_release_contracts.py -v` passes 100%.
> 3. Provide a single `scripts/verify_cutover.sh` script that checks Control Plane migrations, tenant DB migrations, `/healthz`, Trial Balance equilibrium, and an RTL/LTR smoke test across `/`, `/apply`, `/login`, `/dashboard`, `/portal`, and `/super-admin`."