# Master Monorepo File-Placement Guide & Google AI Studio Multi-Phase Build Prompts

## 1. Master Monorepo Directory & File-Placement Map
Create a repository named `school-erp-saas` and place every generated file into its exact target path below before importing into **Google AI Studio** or **Antigravity IDE**:

```text
school-erp-saas/
├── docs/                                              # Architecture & Product Specs
│   ├── 01_PRODUCT_REQUIREMENTS_PRD.md                 <- Generated earlier
│   ├── 02_SYSTEM_ARCHITECTURE.md                      <- Generated earlier
│   ├── 03_POSTGRESQL_DATABASE_SCHEMA.md               <- Generated earlier
│   ├── 04_API_AND_OFFLINE_SYNC_SPEC.md                <- Generated earlier
│   ├── 05_BUILD_AND_DEPLOYMENT_WORKFLOW.md            <- Generated earlier
│   ├── 06_WHITE_LABEL_BRANDING_SPEC.md                <- Generated earlier
│   ├── 07_ADVANCED_PLATFORM_FEATURES_SPEC.md          <- Generated earlier
│   └── 08_MONOREPO_PLACEMENT_AND_AI_STUDIO_PROMPTS.md <- This file
│
├── backend/                                           # Python 3.12 + FastAPI + SQLAlchemy 2.0
│   ├── Dockerfile                                     <- From generated Dockerfile
│   ├── requirements.txt                               <- From generated requirements.txt (+ boto3)
│   ├── .env.example                                   <- From generated env.example
│   ├── manage.py                                      <- From generated manage.py
│   ├── seed_tenant.py                                 <- From generated seed_tenant.py
│   ├── backup_and_recovery_manager.py                 <- From generated backup_and_recovery_manager.py
│   ├── offisite_s3_r2_sync.py                         <- From generated offsite_s3_r2_sync.py
│   ├── alembic_control/
│   │   └── env.py                                     <- From generated alembic_control_env.py
│   ├── alembic_tenant/
│   │   ├── env.py                                     <- From generated alembic_tenant_env.py
│   │   └── versions/
│   │       └── 0002_cms_comms_and_audit.sql           <- From generated 0002_cms_comms_and_audit.sql
│   └── app/
│       ├── __init__.py
│       ├── main.py                                    <- From generated main.py
│       ├── core/
│       │   ├── __init__.py
│       │   └── tenancy.py                             <- From generated tenancy_v2.py (use v2!)
│       ├── templates/
│       │   └── pdf/
│       │       └── report_card_template.html          <- From generated report_card_template.html
│       └── modules/
│           ├── finance/
│           │   └── gl_service.py                      <- From generated gl_service.py
│           ├── branding/
│           │   └── branding_router.py                 <- From generated branding_router.py
│           ├── communications/
│           │   └── communications_service.py          <- From generated communications_service.py
│           ├── admin_cms/
│           │   └── super_admin_and_cms_router.py      <- From generated super_admin_and_cms_router.py
│           ├── backups/
│           │   └── backup_router.py                   <- From generated backup_router.py
│           └── sync/
│               └── edge_agent.py                      <- From generated edge_agent.py
│
├── frontend/                                          # Next.js App Router (RTL Arabic / LTR English)
│   └── src/
│       ├── app/
│       │   └── layout.tsx                             <- From generated nextjs_white_label_layout.tsx
│       └── components/
│           ├── public/
│           │   └── SchoolLandingPage.tsx              <- From generated SchoolLandingPage.tsx
│           └── super-admin/
│               └── SuperAdminDashboard.tsx            <- From generated SuperAdminDashboard.tsx
│
└── deploy/                                            # Docker Compose, Nginx & Server Cron
    ├── docker-compose.prod.yml                        <- From generated docker-compose.prod.yml
    ├── docker-compose.edge.yml                        <- From generated docker-compose.edge.yml
    ├── setup_backup_cron.sh                           <- From generated setup_backup_cron.sh
    └── nginx/
        └── default.conf                               <- From generated nginx_custom_domains.conf (use v2!)
```

> **Note:** Always use `tenancy_v2.py` (renamed to `backend/app/core/tenancy.py`) and `nginx_custom_domains.conf` (renamed to `deploy/nginx/default.conf`) as they supersede the initial V1 files by adding custom domain routing (`erp.schoolname.edu.ye`), external PostgreSQL host verification, and `/media/` asset serving.

---

## 2. Multi-Phase Execution Prompts for Google AI Studio
Feed these prompts **one phase at a time** into Google AI Studio after uploading the `docs/` folder and starter files. Verify each phase compiles before moving to the next.

### Phase 1: Database Foundations, Migrations & Control Plane
> **Copy & Paste into Google AI Studio:**
> "Read `docs/02_SYSTEM_ARCHITECTURE.md`, `docs/03_POSTGRESQL_DATABASE_SCHEMA.md`, `docs/06_WHITE_LABEL_BRANDING_SPEC.md`, `docs/07_ADVANCED_PLATFORM_FEATURES_SPEC.md`, and `backend/alembic_tenant/versions/0002_cms_comms_and_audit.sql`.
> Generate:
> 1. `backend/alembic_control.ini` and `backend/alembic_tenant.ini`.
> 2. `backend/alembic_control/versions/0001_init_control_plane.py` with full DDL for `tenants` (including `custom_domain`, `db_ssl_mode`, `branding_config`, `hide_platform_branding`, `storage_quota_mb`), `platform_users`, `edge_sync_nodes`, and `platform_audit_logs`.
> 3. `backend/alembic_tenant/versions/0001_init_tenant_schema.py` containing all core tables for Campuses, RBAC, Admissions/SIS, K-12 & College Academics, Attendance, Double-Entry General Ledger, Tuition/Installments/Grants, HR & Payroll, Transport, Library/Inventory, Outbox Sync, plus the tables from `0002_cms_comms_and_audit.sql`.
> 4. Update `backend/app/main.py` to register `branding_router`, `comms_router`, `super_admin_router`, `cms_router`, `school_backup_router`, and `super_admin_backup_router`."

### Phase 2: Authentication, RBAC Guard & SIS / Admissions APIs
> **Copy & Paste into Google AI Studio:**
> "Using `backend/app/core/tenancy.py` and `backend/seed_tenant.py`, build the complete authentication and Student Information System (SIS) backend modules:
> 1. `backend/app/core/security.py`: JWT access/refresh token issuing embedding `tenant_id`, `user_id`, `campus_ids`, and `roles`, plus a FastAPI dependency `require_permission(perm_code)` supporting wildcard permissions (`sis.*`, `*`) and setting `SET LOCAL app.current_user_id` on the PostgreSQL session so `audit_logs` triggers capture the actor automatically.
> 2. `backend/app/modules/auth/router.py`: Login, refresh token, password reset, and user profile endpoints.
> 3. `backend/app/modules/sis/router.py`: Public online admission application (`POST /api/v1/public/admissions`), registrar application review & approval (auto-generating admission number, student record, guardian link, and enrollment), student transfer certificates, and multi-campus student directory."

### Phase 3: Academics, Attendance, Behavior, LMS & Bilingual WeasyPrint PDFs
> **Copy & Paste into Google AI Studio:**
> "Build the academic and operations routers under `backend/app/modules/`:
> 1. `academics/router.py`: Academic years, terms/semesters, grades/programs, sections, subjects/credit-hour courses, timetable builder with teacher/room clash detection, exam mark entry, GPA/percentage calculation, and WeasyPrint PDF report card export using `backend/app/templates/pdf/report_card_template.html` with each school's logo, stamp, and signature.
> 2. `attendance/router.py`: Daily and period-wise attendance marking (manual, QR code scan, mobile check-in), behavior incident logging, and automatic enqueueing of `ABSENCE_ALERT` messages into `notification_outbox` via `communications_service.py`.
> 3. `lms/router.py`: Homework assignments, file submissions, online quizzes, and lesson plans."

### Phase 4: Double-Entry Finance, Local/Online Payments, HR/Payroll, Transport & Inventory
> **Copy & Paste into Google AI Studio:**
> "Using `backend/app/modules/finance/gl_service.py` and `docs/01_PRODUCT_REQUIREMENTS_PRD.md` (including separated Public vs. Private school rules), implement:
> 1. `finance/router.py`: Fee structures, installment schedule generator, scholarship/sibling discounts, student invoices (supporting both `PARENT` and `MINISTRY_GRANT` funding sources), idempotent receipt collection (`CASH`, `BANK_TRANSFER` with receipt photo verification queue, `CHEQUE`, `ONLINE_GATEWAY`, `MOBILE_WALLET`), WeasyPrint bilingual PDF fee receipts, and General Ledger Trial Balance & Income Statement reports.
> 2. `hr/router.py`: Staff profiles, staff attendance/leaves, monthly payroll run generator, salary slips, and automatic GL payroll posting.
> 3. `operations/router.py`: Bus routes/stops & student transport assignment, library ISBN catalog & loans, and school store inventory (books/uniforms)."

### Phase 5: Celery Background Workers, Offline Edge Sync & Cloud S3/R2 Backup Mirror
> **Copy & Paste into Google AI Studio:**
> "Implement background workers and sync endpoints:
> 1. `backend/app/worker.py`: Celery worker tasks to process `notification_outbox` (sending WhatsApp, local HTTP SMS, SMTP Email, and FCM Push using each school's configured provider in `communication_channels`), generate batch report cards, and trigger off-site S3/R2 backup mirroring via `offsite_s3_r2_sync.py`.
> 2. `backend/app/modules/sync/cloud_sync_router.py`: Cloud endpoint `POST /api/v1/sync/push` that ingests outbox events from local Campus Edge servers (`edge_agent.py`), resolves conflicts deterministically, and returns delta updates."

### Phase 6: Bilingual Next.js Frontend (RTL/LTR) & Role Portals
> **Copy & Paste into Google AI Studio:**
> "Using `frontend/src/app/layout.tsx`, `frontend/src/components/public/SchoolLandingPage.tsx`, and `frontend/src/components/super-admin/SuperAdminDashboard.tsx`, build the complete Next.js App Router frontend with Tailwind CSS supporting instant Arabic (`dir='rtl'`) and English (`dir='ltr'`) switching and per-school CSS theme variables (`--brand-primary`, `--brand-secondary`, `--brand-accent`):
> 1. Public routes: `/` (renders `SchoolLandingPage`), `/apply` (bilingual online admission form), and `/login`.
> 2. School Admin & Staff dashboard (`/dashboard`): Admissions, Students, Attendance, Timetable, Gradebook, Finance & Cash/Bank Receipt Verification, HR/Payroll, Transport, Library/Inventory, White-Label Branding & Logo/Favicon Uploader, Landing Page CMS Editor, Media Manager, Omnichannel Template Editor, and Per-School Backup/Restore UI.
> 3. Parent & Student Portal (`/portal`): Children's attendance, homework, report card PDF download, fee installments, and bank-transfer receipt upload.
> 4. Platform Super Admin Portal (`/super-admin`): Powered by `SuperAdminDashboard.tsx`."
