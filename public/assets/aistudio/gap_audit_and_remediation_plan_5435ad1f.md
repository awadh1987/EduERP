# Gap Audit & Remediation Plan (`school-erp-saas`)

**Target Archive Reviewed:** `eduerp-phase-1-—-database-foundations-&-control-plane.zip` (251 entries)  
**Benchmark Specs:** Master Monorepo File-Placement Guide (`08_MONOREPO_PLACEMENT_AND_AI_STUDIO_PROMPTS.md`), Architecture Blueprint, PRD, PostgreSQL Schema, API & Offline Sync Spec, White-Label Branding Spec, and `school_erp_ready_data_2026_2027-v2.xlsx`.

---

## 1. Executive Summary

Although the zip archive is named `eduerp-phase-1`, its contents span **Phases 1 through 6** for both the FastAPI backend and the Next.js App Router frontend. Core business routers, Alembic migrations, PDF templates, offline edge sync, and bilingual portals are already scaffolded.

The remaining gaps are concentrated in **four areas**:
1. **Deployment & Fleet Tooling (`deploy/`, `Dockerfile`, `manage.py`, `boto3`).**
2. **Release Testing (`backend/tests/test_release_contracts.py` & sync replay drills).**
3. **Repository Hygiene (removing duplicated hash-suffixed docs in `public/assets/aistudio/` and separating Vite preview files in `src/` from `frontend/`).**
4. **Domain Upgrades from `school_erp_ready_data_2026_2027-v2.xlsx` (Equity/Shareholders, Custodian Clearing `1150`, Dual-Currency `YER`/`USD` FX snapshots, Budget vs. Actual, and Pre-0 to Post-College separated grades).**

---

## 2. Side-by-Side Audit: `.zip` Archive vs. Notebook Specifications

| Area | Present in `.zip` Archive | Missing / Gap vs. Notebook Specs | Priority |
| :--- | :--- | :--- | :--- |
| **Control Plane & Migrations** | `backend/alembic_control.ini`, `backend/alembic_tenant.ini`, `0001_init_control_plane.py`, `0001_init_tenant_schema.py`, `0002_cms_comms_and_audit.sql`, `tenancy.py`, `seed_tenant.py` | Missing `backend/manage.py` (CLI fleet migration runner: `python manage.py migrate-all-tenants`). | **P0** |
| **Backend Core & Routers** | `main.py`, `security.py`, `auth/router.py`, `sis/router.py`, `academics/router.py`, `attendance/router.py`, `lms/router.py`, `finance/gl_service.py`, `finance/router.py`, `hr/router.py`, `operations/router.py`, `branding_router.py`, `communications_service.py`, `super_admin_and_cms_router.py`, `backup_router.py`, `cloud_sync_router.py` | Confirm `backend/requirements.txt` includes `boto3` for S3/R2 mirroring. Verify `main.py` registers **all** routers (including `auth`, `sis`, `academics`, `attendance`, `lms`, `finance`, `hr`, `operations`, `sync`). | **P0** |
| **Workers, Sync & Backups** | `backend/app/worker.py`, `backend/edge_agent.py`, `backend/offsite_s3_r2_sync.py`, `backend/backup_and_recovery_manager.py` | Missing `backend/tests/test_release_contracts.py` (GL balance, idempotency header, sync replay, inventory delta tests). | **P0** |
| **PDF Templates** | `backend/app/templates/pdf/report_card_template.html`, `backend/app/templates/pdf/fee_receipt_template.html` | Verify Arabic RTL shaping fonts and QR verification placeholders work under WeasyPrint. | **P1** |
| **Frontend (Next.js App Router)** | `frontend/src/app/layout.tsx`, `page.tsx`, `/apply`, `/login`, `/dashboard`, `/portal`, `/super-admin`, `i18n.ts`, `api.ts`, and `/api/super-admin/tenants/*` | Add dedicated views/tabs for **Budget vs. Actual**, **Shareholders & Equity**, **Custodian Clearing (`GL 1150`)**, and **Pre-0 to Post-College** grade filters. | **P1** |
| **Deployment & DevOps** | `backend/.env.example`, `backend/requirements.txt` | Entire `deploy/` directory missing: `deploy/docker-compose.prod.yml`, `deploy/docker-compose.edge.yml`, `deploy/setup_backup_cron.sh`, `deploy/nginx/default.conf`, plus `backend/Dockerfile`. | **P0** |
| **Docs & Placement (`docs/`)** | Specs exist inside `public/assets/aistudio/` with hash suffixes (e.g., `01_PRODUCT_REQUIREMENTS_PRD_62a2ef01.md`) | Clean `docs/01`–`08` directory is missing. | **P1** |
| **Google AI Studio Shell** | Root `src/`, `vite.config.ts`, `index.html`, and `.aistudio/artifacts/` screenshots | Keep the Vite preview shell separated from the production `frontend/` Next.js app during Git/Docker export. | **P2** |

---

## 3. Exact Missing Files to Add

Create and populate the following files to reach 100% alignment with the Master Monorepo Placement Guide:

1. **`backend/manage.py`** — Async CLI runner for `migrate-all-tenants`, `seed-tenant`, and `verify-tenant-schema`.
2. **`backend/Dockerfile`** — Python 3.12-slim image with system packages for WeasyPrint (`libpango-1.0-0`, `libpangocairo-1.0-0`, `libcairo2`, `libgdk-pixbuf-2.0-0`, `libffi-dev`, `shared-mime-info`), Arabic fonts (`fonts-noto-core`), and `uvicorn` entrypoint.
3. **`backend/requirements.txt` (update)** — Append `boto3>=1.35.0` if absent.
4. **`deploy/docker-compose.prod.yml`** — Full cloud stack (`nginx`, `frontend`, `api`, `worker`, `postgres`, `pgbouncer`, `redis`).
5. **`deploy/docker-compose.edge.yml`** — Local campus offline node (`api-edge`, `postgres-edge`, `redis-edge`, `sync-agent`).
6. **`deploy/nginx/default.conf`** — Based on `nginx_custom_domains.conf` (v2) with custom domain routing (`erp.schoolname.edu.ye`), wildcard subdomains, WebSocket headers, and `/media/` asset serving.
7. **`deploy/setup_backup_cron.sh`** — Automated encrypted per-tenant backup & S3/R2 sync cron installer.
8. **`backend/tests/test_release_contracts.py`** — Automated pytest suite covering GL balance, JWT/Idempotency headers, sync replay deduplication, and inventory delta clamping.
9. **`docs/01_*.md` through `docs/08_*.md`** — Cleanly named canonical docs copied out of `public/assets/aistudio/`.

---

## 4. Cleanup Steps for Duplicate `public/assets/aistudio/` Files

The archive contains duplicated copies of specs and starter scripts inside `public/assets/aistudio/` with `_1_` and hash suffixes (plus mirrored `.system_generated/logs/media/` copies). Perform this cleanup before pushing to production Git:

```bash
# 1. Create canonical docs/ directory
mkdir -p docs

# 2. Move one canonical copy of each spec into docs/
cp public/assets/aistudio/01_PRODUCT_REQUIREMENTS_PRD_62a2ef01.md docs/01_PRODUCT_REQUIREMENTS_PRD.md
cp public/assets/aistudio/02_SYSTEM_ARCHITECTURE_193f8aa2.md docs/02_SYSTEM_ARCHITECTURE.md
cp public/assets/aistudio/03_POSTGRESQL_DATABASE_SCHEMA_7c384f48.md docs/03_POSTGRESQL_DATABASE_SCHEMA.md
cp public/assets/aistudio/04_API_AND_OFFLINE_SYNC_SPEC_44c42dc6.md docs/04_API_AND_OFFLINE_SYNC_SPEC.md
cp public/assets/aistudio/05_BUILD_AND_DEPLOYMENT_WORKFLOW_58ea482b.md docs/05_BUILD_AND_DEPLOYMENT_WORKFLOW.md
cp public/assets/aistudio/06_WHITE_LABEL_BRANDING_SPEC_7c5eb7bb.md docs/06_WHITE_LABEL_BRANDING_SPEC.md
cp public/assets/aistudio/07_ADVANCED_PLATFORM_FEATURES_SPEC_c09169d4.md docs/07_ADVANCED_PLATFORM_FEATURES_SPEC.md
cp public/assets/aistudio/08_MONOREPO_PLACEMENT_AND_AI_STUDIO_PROMPTS_30b2b0a9.md docs/08_MONOREPO_PLACEMENT_AND_AI_STUDIO_PROMPTS.md

# 3. Ensure .gitignore excludes AI Studio temp media & preview caches
cat << 'EOF' >> .gitignore
.aistudio/
public/assets/aistudio/
EOF
```

> **Note:** Do **not** delete `backend/app/modules/sync/cloud_sync_router.py` or `backend/app/core/tenancy.py`—verify you keep the active files inside `backend/` and `frontend/`, and only exclude the duplicate hash-named staging copies in `public/assets/aistudio/`.

---

## 5. Domain Upgrades from `school_erp_ready_data_2026_2027-v2.xlsx`

### 5.1 Chart of Accounts & Equity / Custody Accounting (`01_Tenant_GL_Accounts`, `03_Shareholders_Equity`)
- Add **Custodian / Collector Clearing (`1150`)** to reconcile off-desk cash held by collectors/partners (e.g., open clearing balances of `4,500,000` YER and `3,300,000` YER).
- Add **Fixed Assets – IT & Equipment (`1500`)** so capital purchases (`CAPEX`) do not distort operating expense (`OPEX`) ratios.
- Add **Taxes & Zakat Payable (`2200`)** for statutory/religious accruals.
- Add **Paid-in Partner Capital (`3100`)** and shareholder sub-ledgers (`shareholders`, `shareholder_transactions`) tracking partner capital (`39,538,000` YER across 40-share valuations and ownership percentages).
- Add **Bus Drivers Wages (`5110`)** and daily-laborer earning codes in HR/Payroll.

### 5.2 Dual-Currency & FX-Snapshot Columns
- Persist `currency_code` (e.g., `YER`, `USD`), `fx_rate_used` (e.g., `530.00`), and `base_currency_amount` on `student_invoices`, `payment_receipts`, `journal_lines`, and `budget_lines`.
- Lock `fx_rate_used` at posting time so subsequent rate updates never mutate historical ledgers.

### 5.3 Budget vs. Actual (`04_Budget_Revenue`, `05_Budget_OpEx_Payroll_CapEx`)
- Introduce a `budget_lines` table keyed by `(academic_year_id, campus_id, gl_account_id, cost_class, period_half, month_no, currency_code, budgeted_amount)`.
- Support **gender-segmented** and **seasonal/monthly** tuition schedules (including zero-revenue vacation months and stepped H1/H2 rates).
- Surface pre-posting variance warnings when POs, payroll runs, or expenses exceed `budget_lines` thresholds.

### 5.4 Separated Academic Hierarchy: Pre-0 to Post-College (`02_Academic_Programs_Grades`)
Upgrade `programs_or_grades` and `sections` to store:
- `stage_code` (`PRE_K`, `PRIMARY`, `PREP`, `SECONDARY`, `COLLEGE`, `POSTGRAD`), `stage_name_en`, `stage_name_ar`.
- `sequence_order` spanning **1–23** across **35 separated grade/section entries**:
  - **Pre-School (`K12_GRADE`):** `PRE0` (Nursery), `KG1`, `KG2`.
  - **Primary (`K12_GRADE`):** `G1`–`G6` (separated Boys `MALE` & Girls `FEMALE` sections).
  - **Preparatory (`K12_GRADE`):** `G7`–`G9` (separated Boys & Girls sections).
  - **Secondary (`K12_GRADE`):** `G10`–`G12` (separated Boys & Girls sections).
  - **College (`COLLEGE_PROGRAM`):** `COL-FOUND`, `COL-Y1`–`COL-Y4`.
  - **Post-College (`COLLEGE_PROGRAM`):** `PG-DIP` (Higher Diploma), `PG-MSC` (Master's), `PG-PHD` (Doctoral).

---

## 6. Recommended Remediation Order
1. **Step 1:** Run the `docs/` & `.gitignore` cleanup above and add `boto3` to `backend/requirements.txt`.
2. **Step 2:** Add `backend/manage.py`, `backend/Dockerfile`, and `deploy/*` using `DEPLOY_INFRA_AND_DEVOPS_SPEC.md`.
3. **Step 3:** Execute **Phases 7–10** from `AI_STUDIO_PHASES_7_TO_10_PROMPTS.md` inside Google AI Studio.
4. **Step 4:** Run `pytest backend/tests/test_release_contracts.py -v` and verify `frontend` builds cleanly (`npx next typegen && npx tsc --noEmit && npm run build`).