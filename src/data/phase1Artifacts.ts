import alembicControlIni from '../../backend/alembic_control.ini?raw';
import alembicTenantIni from '../../backend/alembic_tenant.ini?raw';
import alembicControlEnv from '../../backend/alembic_control/env.py?raw';
import alembicTenantEnv from '../../backend/alembic_tenant/env.py?raw';
import initControlMigration from '../../backend/alembic_control/versions/0001_init_control_plane.py?raw';
import initTenantMigration from '../../backend/alembic_tenant/versions/0001_init_tenant_schema.py?raw';
import cmsCommsAuditSql from '../../backend/alembic_tenant/versions/0002_cms_comms_and_audit.sql?raw';
import equityBudgetFxMigration from '../../backend/alembic_tenant/versions/0003_equity_budget_fx_and_stages.py?raw';
import seedTenantPy from '../../backend/seed_tenant.py?raw';
import importBudgetXlsxPy from '../../backend/scripts/import_budget_xlsx.py?raw';
import mainPy from '../../backend/app/main.py?raw';
import tenancyPy from '../../backend/app/core/tenancy.py?raw';
import securityPy from '../../backend/app/core/security.py?raw';
import authRouterPy from '../../backend/app/modules/auth/router.py?raw';
import sisRouterPy from '../../backend/app/modules/sis/router.py?raw';
import academicsRouterPy from '../../backend/app/modules/academics/router.py?raw';
import attendanceRouterPy from '../../backend/app/modules/attendance/router.py?raw';
import lmsRouterPy from '../../backend/app/modules/lms/router.py?raw';
import reportCardTemplateHtml from '../../backend/app/templates/pdf/report_card_template.html?raw';
import feeReceiptTemplateHtml from '../../backend/app/templates/pdf/fee_receipt_template.html?raw';
import glServicePy from '../../backend/app/modules/finance/gl_service.py?raw';
import financeRouterPy from '../../backend/app/modules/finance/router.py?raw';
import hrRouterPy from '../../backend/app/modules/hr/router.py?raw';
import operationsRouterPy from '../../backend/app/modules/operations/router.py?raw';
import brandingRouterPy from '../../backend/app/modules/branding/branding_router.py?raw';
import commsServicePy from '../../backend/app/modules/communications/communications_service.py?raw';
import superAdminCmsPy from '../../backend/app/modules/admin_cms/super_admin_and_cms_router.py?raw';
import backupRouterPy from '../../backend/app/modules/backups/backup_router.py?raw';
import workerPy from '../../backend/app/worker.py?raw';
import cloudSyncRouterPy from '../../backend/app/modules/sync/cloud_sync_router.py?raw';
import offsiteSyncPy from '../../backend/offsite_s3_r2_sync.py?raw';
import edgeAgentPy from '../../backend/edge_agent.py?raw';
import feLayoutTsx from '../../frontend/src/app/layout.tsx?raw';
import feI18nTs from '../../frontend/src/lib/i18n.ts?raw';
import feLandingTsx from '../../frontend/src/components/public/SchoolLandingPage.tsx?raw';
import feApplyTsx from '../../frontend/src/components/public/OnlineAdmissionForm.tsx?raw';
import feLoginTsx from '../../frontend/src/components/public/LoginForm.tsx?raw';
import feDashboardTsx from '../../frontend/src/components/dashboard/SchoolAdminDashboard.tsx?raw';
import fePortalTsx from '../../frontend/src/components/portal/ParentStudentPortal.tsx?raw';
import feSuperAdminTsx from '../../frontend/src/components/super-admin/SuperAdminDashboard.tsx?raw';
import backendDockerfile from '../../backend/Dockerfile?raw';
import backendManagePy from '../../backend/manage.py?raw';
import prodComposeYml from '../../deploy/docker-compose.prod.yml?raw';
import edgeComposeYml from '../../deploy/docker-compose.edge.yml?raw';
import nginxDefaultConf from '../../deploy/nginx/default.conf?raw';
import setupBackupCronSh from '../../deploy/setup_backup_cron.sh?raw';
import testReleaseContractsPy from '../../backend/tests/test_release_contracts.py?raw';
import testEdgeSyncChaosPy from '../../backend/tests/test_edge_sync_chaos.py?raw';
import frontendSmokeSpecTs from '../../frontend/tests/smoke.spec.ts?raw';
import verifyReleaseGatesSh from '../../deploy/verify_release_gates.sh?raw';
import liveCutoverRunbookMd from '../../docs/10_LIVE_RELEASE_CUTOVER_RUNBOOK.md?raw';
import postCutoverAuditPy from '../../backend/scripts/post_cutover_audit.py?raw';

import {
  extractRegisteredRouters,
  parseAlembicMigrationSql,
  type TenantRecord,
} from '../utils/schemaParser';
import type {
  AdmissionApplicationRecord,
  CampusOption,
  GuardianRecord,
  ProgramOption,
  StudentRecord,
  TransferRecord,
} from '../utils/authSisLogic';

export interface ArtifactFile {
  id: string;
  path: string;
  group:
    | 'Alembic Config'
    | 'Migrations'
    | 'FastAPI App & Routers'
    | 'Next.js Frontend'
    | 'DevOps & Deploy'
    | 'QA & Contracts';
  language:
    | 'ini'
    | 'python'
    | 'sql'
    | 'html'
    | 'tsx'
    | 'yaml'
    | 'dockerfile'
    | 'nginx'
    | 'bash'
    | 'markdown';
  summary: string;
  content: string;
}

export const PHASE1_FILES: ArtifactFile[] = [
  {
    id: 'alembic-control-ini',
    path: 'backend/alembic_control.ini',
    group: 'Alembic Config',
    language: 'ini',
    summary: 'Control Plane Alembic config targeting erp_control_plane and alembic_version_control.',
    content: alembicControlIni,
  },
  {
    id: 'alembic-tenant-ini',
    path: 'backend/alembic_tenant.ini',
    group: 'Alembic Config',
    language: 'ini',
    summary: 'Per-school Tenant Alembic config supporting dynamic -x tenant_db_url and -x db_ssl_mode.',
    content: alembicTenantIni,
  },
  {
    id: 'alembic-control-env',
    path: 'backend/alembic_control/env.py',
    group: 'Alembic Config',
    language: 'python',
    summary: 'Async SQLAlchemy 2.0 migration runner for the central Control Plane database.',
    content: alembicControlEnv,
  },
  {
    id: 'alembic-tenant-env',
    path: 'backend/alembic_tenant/env.py',
    group: 'Alembic Config',
    language: 'python',
    summary: 'Async tenant migration runner with PgBouncer / External Dedicated PostgreSQL SSL support.',
    content: alembicTenantEnv,
  },
  {
    id: 'mig-control-0001',
    path: 'backend/alembic_control/versions/0001_init_control_plane.py',
    group: 'Migrations',
    language: 'python',
    summary:
      'Control Plane DDL: tenants (custom_domain, db_ssl_mode, branding_config, hide_platform_branding, storage_quota_mb), platform_users, edge_sync_nodes, platform_audit_logs, subscriptions, districts.',
    content: initControlMigration,
  },
  {
    id: 'mig-tenant-0001',
    path: 'backend/alembic_tenant/versions/0001_init_tenant_schema.py',
    group: 'Migrations',
    language: 'python',
    summary:
      'Full isolated tenant schema: Campuses, RBAC, SIS, K-12 & College Academics, Attendance, Double-Entry GL, Tuition/Grants, HR/Payroll, Transport, Library/Inventory, Outbox Sync + 0002 CMS/Comms/Audit.',
    content: initTenantMigration,
  },
  {
    id: 'mig-tenant-0002-sql',
    path: 'backend/alembic_tenant/versions/0002_cms_comms_and_audit.sql',
    group: 'Migrations',
    language: 'sql',
    summary: 'Reference SQL for omnichannel comms, standalone CMS, media assets, Maker-Checker & row-level audit triggers.',
    content: cmsCommsAuditSql,
  },
  {
    id: 'mig-tenant-0003',
    path: 'backend/alembic_tenant/versions/0003_equity_budget_fx_and_stages.py',
    group: 'Migrations',
    language: 'python',
    summary:
      'Phase 8 migration: fx_rates, budget_lines (OPEX/CAPEX H1/H2), shareholders_equity, custodian_clearing_entries, FX snapshots on invoices/receipts/journal_lines, and Pre-0 to Postgrad academic hierarchy.',
    content: equityBudgetFxMigration,
  },
  {
    id: 'seed-tenant-py',
    path: 'backend/seed_tenant.py',
    group: 'Migrations',
    language: 'python',
    summary:
      'Expanded bilingual Chart of Accounts (1150, 1500, 2200, 3100/3110, 5110, 5120, 5210, 5300) and 11-role RBAC permission seeder.',
    content: seedTenantPy,
  },
  {
    id: 'script-import-budget',
    path: 'backend/scripts/import_budget_xlsx.py',
    group: 'Migrations',
    language: 'python',
    summary:
      'Dry-run & async PostgreSQL importer for future-academy-ye (2026-2027 @ 530.00 YER/USD, 39.538M partner capital, 36M tuition, 35 separated grade/section rows).',
    content: importBudgetXlsxPy,
  },
  {
    id: 'app-main',
    path: 'backend/app/main.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'FastAPI entrypoint registering branding, comms, super_admin, cms, school_backup, and super_admin_backup routers.',
    content: mainPy,
  },
  {
    id: 'core-tenancy',
    path: 'backend/app/core/tenancy.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary: 'Tenancy v2 router resolving subdomain, custom_domain, and external PostgreSQL SSL connections.',
    content: tenancyPy,
  },
  {
    id: 'core-security',
    path: 'backend/app/core/security.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'JWT access/refresh issuing (tenant_id, user_id, campus_ids, roles), wildcard require_permission(), and PostgreSQL SET LOCAL app.current_user_id audit actor.',
    content: securityPy,
  },
  {
    id: 'router-auth',
    path: 'backend/app/modules/auth/router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Tenant login, refresh token rotation with Redis JTI revocation, enumeration-safe password reset, and user profile endpoints.',
    content: authRouterPy,
  },
  {
    id: 'router-sis',
    path: 'backend/app/modules/sis/router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Public online admissions, registrar review & atomic approval/enrollment, transfer certificates with clearance checks, and multi-campus student directory.',
    content: sisRouterPy,
  },
  {
    id: 'router-academics',
    path: 'backend/app/modules/academics/router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Academic years/terms/grades/sections/subjects, clash-free timetable builder, exam marks, credit-hour GPA, and SSRF-safe WeasyPrint bilingual PDF export.',
    content: academicsRouterPy,
  },
  {
    id: 'template-report-card',
    path: 'backend/app/templates/pdf/report_card_template.html',
    group: 'FastAPI App & Routers',
    language: 'html',
    summary:
      'Print-ready A4 Arabic RTL / English LTR Jinja2 WeasyPrint report card template embedding per-school logo, palette, official stamp, and principal signature.',
    content: reportCardTemplateHtml,
  },
  {
    id: 'router-attendance',
    path: 'backend/app/modules/attendance/router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Daily & period-wise attendance (manual, QR badge scan, mobile), behavior merit/infraction logs, and automatic ABSENCE_ALERT queueing via communications_service.',
    content: attendanceRouterPy,
  },
  {
    id: 'router-lms',
    path: 'backend/app/modules/lms/router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Lesson plans with approval workflow, homework/quiz/material activities, auto-graded MCQ quizzes, and path-confined student file uploads.',
    content: lmsRouterPy,
  },
  {
    id: 'service-gl',
    path: 'backend/app/modules/finance/gl_service.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Double-entry General Ledger engine enforcing exact Decimal debit/credit balance, Trial Balance, Income Statement, and automated invoice/receipt/payroll/store GL postings.',
    content: glServicePy,
  },
  {
    id: 'router-finance',
    path: 'backend/app/modules/finance/router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Fee structures, installment generator, sibling discounts, Private vs. Public Ministry grant invoicing, idempotent receipts, bank proof queue, HMAC gateway webhook, and WeasyPrint PDF receipts.',
    content: financeRouterPy,
  },
  {
    id: 'template-fee-receipt',
    path: 'backend/app/templates/pdf/fee_receipt_template.html',
    group: 'FastAPI App & Routers',
    language: 'html',
    summary:
      'Print-ready A4 Arabic RTL / English LTR WeasyPrint fee receipt template embedding school logo, brand colors, official stamp, and finance signatures.',
    content: feeReceiptTemplateHtml,
  },
  {
    id: 'router-hr',
    path: 'backend/app/modules/hr/router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Staff profiles (Private & Civil-Service), attendance, leave approvals, monthly payroll run generator, salary slips, automatic GL payroll posting, and Public Ministry export.',
    content: hrRouterPy,
  },
  {
    id: 'router-operations',
    path: 'backend/app/modules/operations/router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Bus routes/stops, seat-capacity assignments, QR/RFID boarding logs, library ISBN circulation & free Public textbook loans, and school store inventory with GL sales posting.',
    content: operationsRouterPy,
  },
  {
    id: 'router-branding',
    path: 'backend/app/modules/branding/branding_router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary: 'White-label branding API, asset uploads, Control Plane mirror, and dynamic PWA manifest.',
    content: brandingRouterPy,
  },
  {
    id: 'router-comms',
    path: 'backend/app/modules/communications/communications_service.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary: 'Client-first WhatsApp/SMS/Email/Push provider config, bilingual templates, and outbox queue.',
    content: commsServicePy,
  },
  {
    id: 'router-admin-cms',
    path: 'backend/app/modules/admin_cms/super_admin_and_cms_router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary: 'Platform Super Admin provisioning, on-demand TLS verification, Landing Page CMS & Media manager.',
    content: superAdminCmsPy,
  },
  {
    id: 'router-backup',
    path: 'backend/app/modules/backups/backup_router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary: 'Per-school encrypted backup/restore router and Platform GFS system backup & cleanup router.',
    content: backupRouterPy,
  },
  {
    id: 'worker-celery',
    path: 'backend/app/worker.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Celery worker & Beat schedule processing notification_outbox (WhatsApp/SMS/SMTP/FCM), batch bilingual WeasyPrint report cards, and S3/R2 backup mirror triggers.',
    content: workerPy,
  },
  {
    id: 'router-sync',
    path: 'backend/app/modules/sync/cloud_sync_router.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Cloud Edge-Sync router (POST /api/v1/sync/push) authenticating Campus Edge nodes, deduplicating outbox events, resolving conflicts deterministically, and returning Cloud deltas.',
    content: cloudSyncRouterPy,
  },
  {
    id: 'script-offsite-sync',
    path: 'backend/offsite_s3_r2_sync.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Off-site AWS S3 / Cloudflare R2 backup mirror uploading encrypted pg_dump bundles and pruning expired remote keys.',
    content: offsiteSyncPy,
  },
  {
    id: 'script-edge-agent',
    path: 'backend/edge_agent.py',
    group: 'FastAPI App & Routers',
    language: 'python',
    summary:
      'Campus Local Edge daemon syncing local outbox_sync_events to Cloud /api/v1/sync/push and persisting delta pull watermarks.',
    content: edgeAgentPy,
  },
  {
    id: 'fe-layout',
    path: 'frontend/src/app/layout.tsx',
    group: 'Next.js Frontend',
    language: 'tsx',
    summary:
      'White-label Next.js root layout fetching tenant branding, injecting --brand-primary/secondary/accent CSS vars, dynamic favicon/PWA manifest, and RTL/LTR direction.',
    content: feLayoutTsx,
  },
  {
    id: 'fe-i18n',
    path: 'frontend/src/lib/i18n.ts',
    group: 'Next.js Frontend',
    language: 'tsx',
    summary:
      'Instant Arabic (dir=rtl) & English (dir=ltr) LocaleProvider with live CSS theme variable updates.',
    content: feI18nTs,
  },
  {
    id: 'fe-landing',
    path: 'frontend/src/components/public/SchoolLandingPage.tsx',
    group: 'Next.js Frontend',
    language: 'tsx',
    summary:
      'Public standalone school landing page rendered at / with CMS sections, instant RTL/LTR switch, and per-school CSS variables.',
    content: feLandingTsx,
  },
  {
    id: 'fe-apply',
    path: 'frontend/src/components/public/OnlineAdmissionForm.tsx',
    group: 'Next.js Frontend',
    language: 'tsx',
    summary:
      'Bilingual online admission application form (/apply) and guardian application status tracker.',
    content: feApplyTsx,
  },
  {
    id: 'fe-login',
    path: 'frontend/src/components/public/LoginForm.tsx',
    group: 'Next.js Frontend',
    language: 'tsx',
    summary:
      'White-labeled bilingual institutional login (/login) with password reset request and role-based routing.',
    content: feLoginTsx,
  },
  {
    id: 'fe-dashboard',
    path: 'frontend/src/components/dashboard/SchoolAdminDashboard.tsx',
    group: 'Next.js Frontend',
    language: 'tsx',
    summary:
      'School Admin & Staff Dashboard (/dashboard) covering all 17 modules including Budget vs. Actual, Shareholders & Equity (GL 1150 Custodian Clearing), and Academic Grades (Pre-0 to Postgrad).',
    content: feDashboardTsx,
  },
  {
    id: 'fe-portal',
    path: 'frontend/src/components/portal/ParentStudentPortal.tsx',
    group: 'Next.js Frontend',
    language: 'tsx',
    summary:
      'Parent & Student Portal (/portal) with child switcher, attendance, homework, WeasyPrint report card PDF download, installments, and bank-transfer receipt upload.',
    content: fePortalTsx,
  },
  {
    id: 'fe-super-admin',
    path: 'frontend/src/components/super-admin/SuperAdminDashboard.tsx',
    group: 'Next.js Frontend',
    language: 'tsx',
    summary:
      'Platform Super Admin Portal (/super-admin) managing isolated PostgreSQL tenants, external DB SSL provisioning, and white-label flags via server-side proxy routes.',
    content: feSuperAdminTsx,
  },
  {
    id: 'devops-dockerfile',
    path: 'backend/Dockerfile',
    group: 'DevOps & Deploy',
    language: 'dockerfile',
    summary:
      'Python 3.12-slim production image with WeasyPrint Cairo/Pango/Arabic fonts, postgresql-client, openssl, boto3 requirements, and non-root runtime user.',
    content: backendDockerfile,
  },
  {
    id: 'devops-manage-py',
    path: 'backend/manage.py',
    group: 'DevOps & Deploy',
    language: 'python',
    summary:
      'Fleet operations CLI supporting batched migrate-all-tenants (logging to control_plane.tenant_migrations), provision-tenant, and verify-isolation.',
    content: backendManagePy,
  },
  {
    id: 'devops-compose-prod',
    path: 'deploy/docker-compose.prod.yml',
    group: 'DevOps & Deploy',
    language: 'yaml',
    summary:
      'Production Cloud SaaS Compose stack: postgres, pgbouncer (transaction mode), redis, api, worker, frontend, and nginx with persistent backup & media volumes.',
    content: prodComposeYml,
  },
  {
    id: 'devops-compose-edge',
    path: 'deploy/docker-compose.edge.yml',
    group: 'DevOps & Deploy',
    language: 'yaml',
    summary:
      'Offline Campus Edge Compose stack (EDGE_MODE=true) with local PostgreSQL, edge FastAPI, sync-agent, local Next.js portal, and LAN Nginx proxy.',
    content: edgeComposeYml,
  },
  {
    id: 'devops-nginx-conf',
    path: 'deploy/nginx/default.conf',
    group: 'DevOps & Deploy',
    language: 'nginx',
    summary:
      'Superseding v2 Nginx config supporting wildcard subdomains (*.erpdomain.com), custom domains, /media/ asset serving, TLS security headers, and API/WebSocket proxying.',
    content: nginxDefaultConf,
  },
  {
    id: 'devops-backup-cron',
    path: 'deploy/setup_backup_cron.sh',
    group: 'DevOps & Deploy',
    language: 'bash',
    summary:
      'Automated daily GFS encrypted backup, weekly disk cleanup, and off-site S3/R2 mirroring cron installer using offsite_s3_r2_sync.py.',
    content: setupBackupCronSh,
  },
  {
    id: 'test-release-contracts',
    path: 'backend/tests/test_release_contracts.py',
    group: 'QA & Contracts',
    language: 'python',
    summary:
      'P0/P1 automated contract & domain invariant test suite: JWT/headers, wildcard RBAC, campus ABAC, balanced GL, positive FX, webhook replay, S3/R2 bundles, outbox DLQ, and async finance/sync scaffolding.',
    content: testReleaseContractsPy,
  },
  {
    id: 'test-edge-sync-chaos',
    path: 'backend/tests/test_edge_sync_chaos.py',
    group: 'QA & Contracts',
    language: 'python',
    summary:
      'Edge-sync chaos & replay harness simulating 3x dropped-connection replay, dual-desk offline billing + cloud delta pull, monotonic out-of-order attendance LWW, and BANK_TRANSFER GL verification gate.',
    content: testEdgeSyncChaosPy,
  },
  {
    id: 'frontend-smoke-spec',
    path: 'frontend/tests/smoke.spec.ts',
    group: 'QA & Contracts',
    language: 'tsx',
    summary:
      'Playwright RTL/LTR smoke test suite verifying /, /apply, /login, /dashboard, /portal, and /super-admin for zero console errors, overflow, and live direction toggling.',
    content: frontendSmokeSpecTs,
  },
  {
    id: 'verify-release-gates-sh',
    path: 'deploy/verify_release_gates.sh',
    group: 'DevOps & Deploy',
    language: 'bash',
    summary:
      'Final pre-release gate runner executing pytest contracts/chaos, Alembic single-head checks, Next.js typegen/tsc/build, Docker Compose prod & edge config validation, and Phase 7-9 security invariants.',
    content: verifyReleaseGatesSh,
  },
  {
    id: 'live-cutover-runbook-md',
    path: 'docs/10_LIVE_RELEASE_CUTOVER_RUNBOOK.md',
    group: 'DevOps & Deploy',
    language: 'markdown',
    summary:
      'Live cutover & restore-drill runbook for future-academy-ye (Private K-12, 530 YER/USD) and sanaa-public-01 (Public/Hybrid Edge), including AES-256 restore parity, DNS switch, 72h standby, and rollback triggers.',
    content: liveCutoverRunbookMd,
  },
  {
    id: 'post-cutover-audit-py',
    path: 'backend/scripts/post_cutover_audit.py',
    group: 'QA & Contracts',
    language: 'python',
    summary:
      'Read-only post-cutover SRE CLI verifying active tenant DB reachability, balanced Trial Balance, edge_sync_nodes heartbeat lag, notification_outbox dead letters, and audit_logs immutability triggers.',
    content: postCutoverAuditPy,
  },
];

export const CONTROL_SCHEMA = parseAlembicMigrationSql(initControlMigration, 'control');
export const TENANT_SCHEMA = parseAlembicMigrationSql(
  `${initTenantMigration}\n${equityBudgetFxMigration}`,
  'tenant',
);
export const REGISTERED_ROUTERS = extractRegisteredRouters(mainPy);

export interface RouterEndpoint {
  routerName: string;
  plane: 'Control Plane' | 'Tenant Plane' | 'System';
  method: 'GET' | 'POST' | 'PUT' | 'PATCH';
  path: string;
  authScope: string;
  summary: string;
}

export const FASTAPI_ENDPOINTS: RouterEndpoint[] = [
  {
    routerName: 'core',
    plane: 'System',
    method: 'GET',
    path: '/health',
    authScope: 'Public',
    summary: 'Liveness probe reporting edge_mode and configured base_domain.',
  },
  {
    routerName: 'core',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/tenant/bootstrap',
    authScope: 'Public (Host / X-Tenant-Slug)',
    summary: 'Pre-login tenant discovery returning white-label theme tokens, locale, and enabled modules.',
  },
  {
    routerName: 'branding_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/branding/public',
    authScope: 'Public (Tenant Resolved)',
    summary: 'Loads school_branding_settings for light/dark logos, favicon, and CSS palette.',
  },
  {
    routerName: 'branding_router',
    plane: 'Tenant Plane',
    method: 'PUT',
    path: '/api/v1/branding',
    authScope: 'Institution Super Admin',
    summary: 'Updates branding tokens in Tenant DB, mirrors snapshot to Control Plane, invalidates Redis.',
  },
  {
    routerName: 'branding_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/branding/assets/{asset_type}',
    authScope: 'Institution Super Admin',
    summary: 'Uploads logo-light, logo-dark, favicon, touch-icon, login-banner, official stamp, or signature.',
  },
  {
    routerName: 'branding_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/branding/manifest.webmanifest',
    authScope: 'Public (Tenant Resolved)',
    summary: 'Generates school-specific RTL/LTR Progressive Web App manifest for iOS/Android install.',
  },
  {
    routerName: 'comms_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/communications/channels',
    authScope: 'Institution Admin',
    summary: 'Lists configured WhatsApp, SMS, SMTP Email, and FCM Push providers without exposing keys.',
  },
  {
    routerName: 'comms_router',
    plane: 'Tenant Plane',
    method: 'PUT',
    path: '/api/v1/communications/channels',
    authScope: 'Institution Admin',
    summary: 'Saves encrypted per-school provider API credentials into communication_channels.',
  },
  {
    routerName: 'comms_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/communications/templates',
    authScope: 'Institution Admin',
    summary: 'Retrieves bilingual Arabic/English notification templates with {{variable}} placeholders.',
  },
  {
    routerName: 'comms_router',
    plane: 'Tenant Plane',
    method: 'PUT',
    path: '/api/v1/communications/templates',
    authScope: 'Institution Admin',
    summary: 'Upserts custom school templates for ABSENCE_ALERT, FEE_RECEIPT, FEE_REMINDER, or EXAM_PUBLISHED.',
  },
  {
    routerName: 'comms_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/communications/outbox/enqueue',
    authScope: 'Staff / Internal Service',
    summary: 'Renders localized template variables and enqueues an offline-safe notification_outbox item.',
  },
  {
    routerName: 'comms_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/communications/outbox',
    authScope: 'Institution Admin',
    summary: 'Inspects queued, sent, delivered, and failed notification dispatch records.',
  },
  {
    routerName: 'super_admin_router',
    plane: 'Control Plane',
    method: 'GET',
    path: '/control/v1/domains/verify',
    authScope: 'Internal TLS Proxy',
    summary: 'Validates active custom_domain CNAME ownership for automatic ACME/Caddy HTTPS.',
  },
  {
    routerName: 'super_admin_router',
    plane: 'Control Plane',
    method: 'GET',
    path: '/control/v1/super-admin/tenants',
    authScope: 'X-Platform-Admin-Key',
    summary: 'Lists all isolated school tenants, DB hosts, SSL modes, quotas, and schema versions.',
  },
  {
    routerName: 'super_admin_router',
    plane: 'Control Plane',
    method: 'POST',
    path: '/control/v1/super-admin/tenants',
    authScope: 'X-Platform-Admin-Key',
    summary: 'Provisions managed or external dedicated PostgreSQL tenant and writes platform_audit_logs.',
  },
  {
    routerName: 'super_admin_router',
    plane: 'Control Plane',
    method: 'PATCH',
    path: '/control/v1/super-admin/tenants/{slug}/status',
    authScope: 'X-Platform-Admin-Key',
    summary: 'Suspends or reactivates a tenant, records immutable audit entry, and evicts Redis cache.',
  },
  {
    routerName: 'cms_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/cms/landing-page',
    authScope: 'Public (Tenant Resolved)',
    summary: 'Serves standalone bilingual school website hero, about, sections_json, and admissions status.',
  },
  {
    routerName: 'cms_router',
    plane: 'Tenant Plane',
    method: 'PUT',
    path: '/api/v1/cms/landing-page',
    authScope: 'Institution Admin',
    summary: 'Publishes updates to the standalone school landing page CMS and SEO metadata.',
  },
  {
    routerName: 'cms_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/cms/media',
    authScope: 'Institution Staff',
    summary: 'Lists per-school media_assets filtered by branding, admissions, lms, receipts, or cms folder.',
  },
  {
    routerName: 'cms_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/cms/media/upload',
    authScope: 'Institution Staff',
    summary: 'Uploads file to tenant-isolated media volume and records SHA-256 checksum & size bytes.',
  },
  {
    routerName: 'school_backup_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/system/backups',
    authScope: 'Institution Super Admin',
    summary: 'Lists encrypted per-school database + media snapshot bundles.',
  },
  {
    routerName: 'school_backup_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/system/backups/trigger',
    authScope: 'Institution Super Admin',
    summary: 'Schedules background AES-256 pg_dump + media tar.gz snapshot for the active tenant.',
  },
  {
    routerName: 'school_backup_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/system/backups/restore',
    authScope: 'Institution Super Admin',
    summary: 'Verifies SHA-256 sidecar, decrypts bundle, and runs clean pg_restore for that school only.',
  },
  {
    routerName: 'super_admin_backup_router',
    plane: 'Control Plane',
    method: 'GET',
    path: '/control/v1/super-admin/backups',
    authScope: 'X-Platform-Admin-Key',
    summary: 'Lists platform-wide GFS daily, weekly, and monthly disaster recovery bundles.',
  },
  {
    routerName: 'super_admin_backup_router',
    plane: 'Control Plane',
    method: 'POST',
    path: '/control/v1/super-admin/backups/trigger-system',
    authScope: 'X-Platform-Admin-Key',
    summary: 'Triggers full Control Plane + all active tenants encrypted backup job.',
  },
  {
    routerName: 'super_admin_backup_router',
    plane: 'Control Plane',
    method: 'POST',
    path: '/control/v1/super-admin/backups/cleanup-now',
    authScope: 'X-Platform-Admin-Key',
    summary: 'Executes weekly GFS retention pruning to reclaim VPS disk space.',
  },
  {
    routerName: 'auth_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/auth/login',
    authScope: 'Public (Tenant Resolved)',
    summary: 'Verifies bcrypt password and issues JWT access & refresh tokens embedding tenant_id, user_id, campus_ids, and roles.',
  },
  {
    routerName: 'auth_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/auth/refresh',
    authScope: 'Refresh JWT',
    summary: 'Rotates refresh token JTI in Redis and re-hydrates live user roles and campus assignments.',
  },
  {
    routerName: 'auth_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/auth/password-reset/request',
    authScope: 'Public (Enumeration-Safe)',
    summary: 'Stores SHA-256 hashed one-time reset token in Redis (15m TTL) and queues bilingual notification_outbox delivery.',
  },
  {
    routerName: 'auth_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/auth/password-reset/confirm',
    authScope: 'One-Time Reset Token',
    summary: 'Consumes one-time reset token, sets app.current_user_id, and updates bcrypt password_hash.',
  },
  {
    routerName: 'auth_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/auth/me',
    authScope: 'Bearer JWT',
    summary: 'Returns authenticated user profile, assigned campuses, roles, and resolved wildcard permissions.',
  },
  {
    routerName: 'auth_router',
    plane: 'Tenant Plane',
    method: 'PATCH',
    path: '/api/v1/auth/me',
    authScope: 'Bearer JWT',
    summary: 'Updates bilingual name, phone, or preferred_locale while binding app.current_user_id on the PG session.',
  },
  {
    routerName: 'sis_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/public/admissions',
    authScope: 'Public (Tenant Resolved)',
    summary: 'Submits online admission application, checks admissions_open, validates campus/grade, and queues guardian confirmation.',
  },
  {
    routerName: 'sis_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/public/admissions/{application_no}/status',
    authScope: 'Public (Ref + Guardian Phone)',
    summary: 'Tracks application review stage using reference number and matching guardian phone.',
  },
  {
    routerName: 'sis_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/sis/admissions',
    authScope: 'sis.admissions.read',
    summary: 'Lists campus-scoped admission applications with status, year, and search filtering.',
  },
  {
    routerName: 'sis_router',
    plane: 'Tenant Plane',
    method: 'PATCH',
    path: '/api/v1/sis/admissions/{application_id}/review',
    authScope: 'sis.admissions.review',
    summary: 'Updates document checklist and moves applicant through DOC_REVIEW, EXAM, ACCEPTED, or REJECTED.',
  },
  {
    routerName: 'sis_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/sis/admissions/{application_id}/approve',
    authScope: 'sis.admissions.approve',
    summary: 'Atomically generates admission_no + QR badge, creates student, deduplicates guardian link, and creates enrollment.',
  },
  {
    routerName: 'sis_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/sis/students/{student_id}/transfers',
    authScope: 'sis.transfers.create',
    summary: 'Issues External TC (verifying invoice & library clearances) or executes Internal Campus transfer.',
  },
  {
    routerName: 'sis_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/sis/transfers',
    authScope: 'sis.transfers.read',
    summary: 'Lists issued Transfer Certificates and internal campus transfers scoped to authorized campuses.',
  },
  {
    routerName: 'sis_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/sis/students',
    authScope: 'sis.students.read',
    summary: 'Multi-campus student directory with campus-scoped RBAC enforcement, grade/section filters, and guardian info.',
  },
  {
    routerName: 'sis_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/sis/students/{student_id}',
    authScope: 'sis.students.read',
    summary: 'Full student profile returning multi-year enrollments, linked guardians, and transfer certificate history.',
  },
  {
    routerName: 'academics_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/academics/years',
    authScope: 'academics.structure.write',
    summary: 'Creates an academic year and optionally toggles active is_current status.',
  },
  {
    routerName: 'academics_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/academics/terms',
    authScope: 'academics.structure.write',
    summary: 'Creates weighted academic terms or college semesters within an academic year.',
  },
  {
    routerName: 'academics_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/academics/programs',
    authScope: 'academics.structure.write',
    summary: 'Creates K-12 grades or College credit-hour programs scoped to a campus.',
  },
  {
    routerName: 'academics_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/academics/sections',
    authScope: 'academics.structure.write',
    summary: 'Creates classroom sections with capacity and homeroom teacher assignment.',
  },
  {
    routerName: 'academics_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/academics/subjects',
    authScope: 'academics.structure.write',
    summary: 'Defines K-12 subjects or credit-hour college courses with optional prerequisites.',
  },
  {
    routerName: 'academics_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/academics/timetable/slots',
    authScope: 'academics.timetable.write',
    summary: 'Schedules a period after verifying zero teacher, room, or section time-overlap clashes.',
  },
  {
    routerName: 'academics_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/academics/exams/{exam_id}/marks/bulk',
    authScope: 'academics.marks.write',
    summary: 'Bulk upserts student exam marks and auto-computes letter grades and 4.0 GPA points.',
  },
  {
    routerName: 'academics_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/academics/students/{student_id}/term-summary',
    authScope: 'academics.reports.read',
    summary: 'Computes term percentage, credit-hour weighted GPA, and overall letter grade.',
  },
  {
    routerName: 'academics_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/academics/students/{student_id}/report-card',
    authScope: 'academics.reports.read',
    summary: 'Renders bilingual Arabic RTL / English LTR WeasyPrint PDF with school logo, stamp, and signature.',
  },
  {
    routerName: 'attendance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/attendance/bulk',
    authScope: 'attendance.mark',
    summary: 'Marks daily or period-wise attendance and auto-enqueues ABSENCE_ALERT via communications_service.',
  },
  {
    routerName: 'attendance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/attendance/qr-checkin',
    authScope: 'attendance.mark',
    summary: 'Resolves student by qr_badge_token for instant QR or mobile gate check-in and late alerts.',
  },
  {
    routerName: 'attendance_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/attendance/section/{section_id}',
    authScope: 'attendance.summary.read',
    summary: 'Returns section daily or period attendance roster with present/absent/late/excused totals.',
  },
  {
    routerName: 'attendance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/behavior/logs',
    authScope: 'behavior.log.create',
    summary: 'Logs student merit or disciplinary infraction and queues parent notice for high-severity events.',
  },
  {
    routerName: 'lms_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/lms/lesson-plans',
    authScope: 'academics.lessons.write',
    summary: 'Submits weekly bilingual teacher lesson plans and learning objectives for review.',
  },
  {
    routerName: 'lms_router',
    plane: 'Tenant Plane',
    method: 'PATCH',
    path: '/api/v1/lms/lesson-plans/{plan_id}/approve',
    authScope: 'academics.lessons.approve',
    summary: 'Approves or requests revisions on submitted teacher lesson plans.',
  },
  {
    routerName: 'lms_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/lms/activities',
    authScope: 'lms.activities.write',
    summary: 'Publishes HOMEWORK assignments, auto-gradable MCQ QUIZZES, or study MATERIALS.',
  },
  {
    routerName: 'lms_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/lms/activities/{activity_id}/submissions',
    authScope: 'lms.assignments.submit',
    summary: 'Submits student homework response or quiz attempt with instant objective MCQ auto-grading.',
  },
  {
    routerName: 'lms_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/lms/activities/{activity_id}/submissions/upload',
    authScope: 'lms.assignments.submit',
    summary: 'Uploads validated homework files into tenant-isolated /media/{slug}/lms with SHA-256 checksum.',
  },
  {
    routerName: 'lms_router',
    plane: 'Tenant Plane',
    method: 'PATCH',
    path: '/api/v1/lms/submissions/{submission_id}/grade',
    authScope: 'lms.submissions.grade',
    summary: 'Records teacher-awarded score and feedback for a student homework or quiz submission.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/finance/fee-structures',
    authScope: 'finance.invoices.write',
    summary: 'Creates tuition, transport, activity, or Public Ministry capitation fee structures.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/finance/fee-structures/{fee_structure_id}/installments/generate',
    authScope: 'finance.invoices.write',
    summary: 'Generates annual, termly, monthly, or custom installment schedules summing to 100%.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/finance/scholarships',
    authScope: 'finance.scholarships.write',
    summary: 'Defines scholarships, sibling discounts, financial aid, and Ministry grant rules.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/finance/invoices',
    authScope: 'finance.invoices.write',
    summary: 'Issues idempotent student invoice (PARENT or MINISTRY_GRANT) and posts balanced GL journal.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/finance/invoices/generate-batch',
    authScope: 'finance.invoices.write',
    summary: 'Batch-generates installment invoices for enrolled students with automatic sibling discounts.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/finance/receipts',
    authScope: 'finance.receipts.write',
    summary: 'Collects idempotent CASH, BANK_TRANSFER (verification queue), CHEQUE, ONLINE_GATEWAY, or MOBILE_WALLET receipt.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/finance/receipts/{receipt_id}/proof',
    authScope: 'portal.receipts.upload',
    summary: 'Uploads validated bank transfer deposit slip photo for accountant verification.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/finance/receipts/pending-verification',
    authScope: 'finance.receipts.read',
    summary: 'Lists uploaded bank transfer receipts awaiting Accountant approval.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'PATCH',
    path: '/api/v1/finance/receipts/{receipt_id}/verify',
    authScope: 'finance.receipts.write',
    summary: 'Approves or rejects pending bank transfer receipt, posting balanced GL entry & FEE_RECEIPT alert.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/finance/webhooks/{gateway}',
    authScope: 'HMAC-SHA256 Signature',
    summary: 'Idempotent online payment gateway webhook posting verified receipts and GL journals.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/finance/receipts/{receipt_id}/pdf',
    authScope: 'finance.receipts.read',
    summary: 'Exports white-labeled Arabic RTL / English LTR WeasyPrint PDF fee receipt.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/finance/reports/trial-balance',
    authScope: 'finance.gl.read',
    summary: 'Computes General Ledger Trial Balance verifying total debits equal total credits.',
  },
  {
    routerName: 'finance_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/finance/reports/income-statement',
    authScope: 'finance.gl.read',
    summary: 'Computes period Income Statement (P&L) aggregating operating revenues and expenses.',
  },
  {
    routerName: 'hr_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/hr/staff',
    authScope: 'hr.staff.write',
    summary: 'Creates Private commercial or Public civil-service staff profiles with JSON allowances.',
  },
  {
    routerName: 'hr_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/hr/attendance/bulk',
    authScope: 'hr.attendance.write',
    summary: 'Records manual, biometric, or geofenced daily staff attendance.',
  },
  {
    routerName: 'hr_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/hr/leaves',
    authScope: 'hr.leaves.write',
    summary: 'Submits staff annual, sick, emergency, maternity, or unpaid leave requests.',
  },
  {
    routerName: 'hr_router',
    plane: 'Tenant Plane',
    method: 'PATCH',
    path: '/api/v1/hr/leaves/{leave_id}/decision',
    authScope: 'hr.leaves.write',
    summary: 'Approves or rejects staff leave requests.',
  },
  {
    routerName: 'hr_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/hr/payroll/runs/generate',
    authScope: 'hr.payroll.write',
    summary: 'Generates monthly payroll run factoring allowances, overtime, and unpaid absence deductions.',
  },
  {
    routerName: 'hr_router',
    plane: 'Tenant Plane',
    method: 'GET',
    path: '/api/v1/hr/payroll/runs/{run_id}/slips',
    authScope: 'hr.payroll.read',
    summary: 'Returns itemized staff salary slips for a monthly payroll run.',
  },
  {
    routerName: 'hr_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/hr/payroll/runs/{run_id}/post-gl',
    authScope: 'hr.payroll.write',
    summary: 'Approves payroll run and automatically posts balanced Dr 5200 / Cr 2200 (or 1102) GL entry.',
  },
  {
    routerName: 'hr_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/hr/payroll/runs/{run_id}/export-ministry',
    authScope: 'hr.payroll.write',
    summary: 'Exports Public school civil-service attendance & payroll sheet to Ministry systems.',
  },
  {
    routerName: 'operations_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/operations/transport/routes',
    authScope: 'operations.transport.write',
    summary: 'Creates campus bus routes, vehicle plates, seat capacities, and bilingual stops.',
  },
  {
    routerName: 'operations_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/operations/transport/assignments',
    authScope: 'operations.transport.write',
    summary: 'Assigns students to bus routes with atomic seat-capacity enforcement.',
  },
  {
    routerName: 'operations_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/operations/transport/boarding',
    authScope: 'attendance.bus_boarding.write',
    summary: 'Logs QR/RFID/manual student pickup and drop-off bus boarding events.',
  },
  {
    routerName: 'operations_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/operations/library/loans',
    authScope: 'operations.library.write',
    summary: 'Issues library ISBN loans or free Public-school academic-year textbook loans.',
  },
  {
    routerName: 'operations_router',
    plane: 'Tenant Plane',
    method: 'PATCH',
    path: '/api/v1/operations/library/loans/{loan_id}/return',
    authScope: 'operations.library.write',
    summary: 'Returns library/textbook loans with return condition check and overdue fine calculation.',
  },
  {
    routerName: 'operations_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/operations/inventory/transactions',
    authScope: 'operations.inventory.write',
    summary: 'Records stock-in/out, Public textbook loans, and Private uniform/book sales with GL posting.',
  },
  {
    routerName: 'cloud_sync_router',
    plane: 'Tenant Plane',
    method: 'POST',
    path: '/api/v1/sync/push',
    authScope: 'X-Edge-Node-Id + Edge Bearer Token',
    summary: 'Ingests Campus Edge outbox batches idempotently, resolves conflicts deterministically, and returns Cloud delta events.',
  },
  {
    routerName: 'cloud_sync_router',
    plane: 'Control Plane',
    method: 'GET',
    path: '/api/v1/sync/nodes',
    authScope: 'admin.edge_sync.read',
    summary: 'Lists registered Campus Edge servers, sequence prefixes, heartbeats, and sync watermarks.',
  },
  {
    routerName: 'cloud_sync_router',
    plane: 'Control Plane',
    method: 'POST',
    path: '/api/v1/sync/nodes',
    authScope: 'admin.edge_sync.write',
    summary: 'Registers a new Campus Edge node with unique sequence_prefix and issues a one-time SHA-256 hashed Bearer sync token.',
  },
  {
    routerName: 'cloud_sync_router',
    plane: 'Control Plane',
    method: 'PATCH',
    path: '/api/v1/sync/nodes/{node_identifier}/status',
    authScope: 'admin.edge_sync.write',
    summary: 'Activates, pauses, or revokes a registered Campus Edge synchronization node.',
  },
];

export const INITIAL_TENANTS: TenantRecord[] = [
  {
    id: '9e40c7a2-3b18-4f10-81c9-4e921b60a001',
    slug: 'alnoor-academy',
    customDomain: 'erp.alnoor.edu.ye',
    nameEn: 'Al-Noor International Academy',
    nameAr: 'أكاديمية النور الدولية',
    institutionType: 'MULTI_CAMPUS',
    institutionSector: 'PRIVATE',
    deploymentMode: 'CLOUD',
    dbProvisioningMode: 'MANAGED_CLUSTER',
    dbHost: 'pgbouncer',
    dbPort: 6432,
    dbName: 'tenant_alnoor_academy',
    dbSslMode: 'prefer',
    status: 'ACTIVE',
    hidePlatformBranding: true,
    storageQuotaMb: 20480,
    defaultLocale: 'ar',
    currencyCode: 'USD',
    schemaVersion: '0001_init_tenant_schema',
  },
  {
    id: '9e40c7a2-3b18-4f10-81c9-4e921b60a002',
    slug: 'sanaa-public-01',
    customDomain: null,
    nameEn: 'Sanaa Public Secondary School 01',
    nameAr: 'مدرسة صنعاء الثانوية الحكومية 01',
    institutionType: 'K12',
    institutionSector: 'PUBLIC',
    deploymentMode: 'HYBRID_EDGE',
    dbProvisioningMode: 'MANAGED_CLUSTER',
    dbHost: 'pgbouncer',
    dbPort: 6432,
    dbName: 'tenant_sanaa_public_01',
    dbSslMode: 'prefer',
    status: 'ACTIVE',
    hidePlatformBranding: false,
    storageQuotaMb: 5120,
    defaultLocale: 'ar',
    currencyCode: 'YER',
    schemaVersion: '0001_init_tenant_schema',
  },
  {
    id: '9e40c7a2-3b18-4f10-81c9-4e921b60a003',
    slug: 'aden-tech-college',
    customDomain: 'portal.adentech.edu.ye',
    nameEn: 'Aden College of Engineering & IT',
    nameAr: 'كلية عدن للهندسة وتقنية المعلومات',
    institutionType: 'COLLEGE',
    institutionSector: 'PRIVATE',
    deploymentMode: 'CLOUD',
    dbProvisioningMode: 'EXTERNAL_DEDICATED',
    dbHost: 'db.adentech.edu.ye',
    dbPort: 5432,
    dbName: 'adentech_erp_prod',
    dbSslMode: 'require',
    status: 'ACTIVE',
    hidePlatformBranding: true,
    storageQuotaMb: 51200,
    defaultLocale: 'en',
    currencyCode: 'USD',
    schemaVersion: '0001_init_tenant_schema',
  },
];

export const INITIAL_CAMPUSES: CampusOption[] = [
  { id: 'cmp-main', code: 'MAIN', nameEn: 'Al-Noor Main Campus', nameAr: 'الفرع الرئيسي' },
  { id: 'cmp-north', code: 'NORTH', nameEn: 'Al-Noor North Girls Campus', nameAr: 'فرع الشمال للبنات' },
  { id: 'cmp-stem', code: 'STEM', nameEn: 'Al-Noor STEM & High School', nameAr: 'فرع العلوم والتقنية' },
];

export const INITIAL_PROGRAMS: ProgramOption[] = [
  { id: 'pg-g4-main', campusId: 'cmp-main', nameEn: 'Grade 4 Primary', nameAr: 'الصف الرابع الابتدائي' },
  { id: 'pg-g7-main', campusId: 'cmp-main', nameEn: 'Grade 7 Preparatory', nameAr: 'الصف السابع الأساسي' },
  { id: 'pg-g5-north', campusId: 'cmp-north', nameEn: 'Grade 5 Primary', nameAr: 'الصف الخامس الابتدائي' },
  { id: 'pg-g9-north', campusId: 'cmp-north', nameEn: 'Grade 9 Preparatory', nameAr: 'الصف التاسع الأساسي' },
  { id: 'pg-g11-stem', campusId: 'cmp-stem', nameEn: 'Grade 11 Science', nameAr: 'الصف الثاني الثانوي علمي' },
];

export const INITIAL_GUARDIANS: GuardianRecord[] = [
  {
    id: 'grd-1',
    fullNameEn: 'Tariq Al-Mansoor',
    fullNameAr: 'طارق المنصور',
    phonePrimary: '+967771234567',
  },
  {
    id: 'grd-2',
    fullNameEn: 'Nadia Al-Haddad',
    fullNameAr: 'نادية الحداد',
    phonePrimary: '+967773344556',
  },
  {
    id: 'grd-3',
    fullNameEn: 'Khalid Al-Sakkaf',
    fullNameAr: 'خالد السقاف',
    phonePrimary: '+967775566778',
  },
];

export const INITIAL_APPLICATIONS: AdmissionApplicationRecord[] = [
  {
    id: 'app-101',
    applicationNo: 'APP-2026-4F9A12',
    campusId: 'cmp-main',
    campusCode: 'MAIN',
    campusNameEn: 'Al-Noor Main Campus',
    academicYearCode: '2026-2027',
    programGradeId: 'pg-g4-main',
    programNameEn: 'Grade 4 Primary',
    studentNameEn: 'Layla Tariq Al-Mansoor',
    studentNameAr: 'ليلى طارق المنصور',
    dateOfBirth: '2017-03-18',
    gender: 'FEMALE',
    guardianNameEn: 'Tariq Al-Mansoor',
    guardianNameAr: 'طارق المنصور',
    guardianPhone: '+967771234567',
    guardianRelationship: 'FATHER',
    publicZoningCode: null,
    status: 'ACCEPTED',
    submittedAt: '2026-12-22',
  },
  {
    id: 'app-102',
    applicationNo: 'APP-2026-8B2C77',
    campusId: 'cmp-stem',
    campusCode: 'STEM',
    campusNameEn: 'Al-Noor STEM & High School',
    academicYearCode: '2026-2027',
    programGradeId: 'pg-g11-stem',
    programNameEn: 'Grade 11 Science',
    studentNameEn: 'Yousef Adel Al-Sharabi',
    studentNameAr: 'يوسف عادل الشرعبي',
    dateOfBirth: '2010-09-04',
    gender: 'MALE',
    guardianNameEn: 'Adel Al-Sharabi',
    guardianNameAr: 'عادل الشرعبي',
    guardianPhone: '+967778901234',
    guardianRelationship: 'FATHER',
    publicZoningCode: 'ZONE-SN-04',
    status: 'APPLIED',
    submittedAt: '2026-12-23',
  },
];

export const INITIAL_STUDENTS: StudentRecord[] = [
  {
    id: 'stu-1',
    admissionNo: 'ADM-2026-MAIN-0001',
    qrBadgeToken: 'STU-ADM2026MAIN0001',
    fullNameEn: 'Omar Tariq Al-Mansoor',
    fullNameAr: 'عمر طارق المنصور',
    dateOfBirth: '2014-05-10',
    gender: 'MALE',
    status: 'ACTIVE',
    campusId: 'cmp-main',
    campusCode: 'MAIN',
    campusNameEn: 'Al-Noor Main Campus',
    academicYearCode: '2026-2027',
    programNameEn: 'Grade 7 Preparatory',
    sectionNameEn: 'Section A',
    rollNumber: '01',
    guardianId: 'grd-1',
    guardianNameEn: 'Tariq Al-Mansoor',
    guardianPhone: '+967771234567',
    guardianRelationship: 'FATHER',
    unpaidBalance: 0,
    unreturnedBooks: 0,
  },
  {
    id: 'stu-2',
    admissionNo: 'ADM-2026-NORTH-0001',
    qrBadgeToken: 'STU-ADM2026NORTH0001',
    fullNameEn: 'Sara Nadia Al-Haddad',
    fullNameAr: 'سارة نادية الحداد',
    dateOfBirth: '2012-11-21',
    gender: 'FEMALE',
    status: 'ACTIVE',
    campusId: 'cmp-north',
    campusCode: 'NORTH',
    campusNameEn: 'Al-Noor North Girls Campus',
    academicYearCode: '2026-2027',
    programNameEn: 'Grade 9 Preparatory',
    sectionNameEn: 'Section B',
    rollNumber: '04',
    guardianId: 'grd-2',
    guardianNameEn: 'Nadia Al-Haddad',
    guardianPhone: '+967773344556',
    guardianRelationship: 'MOTHER',
    unpaidBalance: 320,
    unreturnedBooks: 1,
  },
  {
    id: 'stu-3',
    admissionNo: 'ADM-2026-STEM-0001',
    qrBadgeToken: 'STU-ADM2026STEM0001',
    fullNameEn: 'Hamza Khalid Al-Sakkaf',
    fullNameAr: 'حمزة خالد السقاف',
    dateOfBirth: '2010-01-15',
    gender: 'MALE',
    status: 'ACTIVE',
    campusId: 'cmp-stem',
    campusCode: 'STEM',
    campusNameEn: 'Al-Noor STEM & High School',
    academicYearCode: '2026-2027',
    programNameEn: 'Grade 11 Science',
    sectionNameEn: 'Section A',
    rollNumber: '02',
    guardianId: 'grd-3',
    guardianNameEn: 'Khalid Al-Sakkaf',
    guardianPhone: '+967775566778',
    guardianRelationship: 'FATHER',
    unpaidBalance: 0,
    unreturnedBooks: 0,
  },
];

export const INITIAL_TRANSFERS: TransferRecord[] = [];

