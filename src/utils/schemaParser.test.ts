import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  buildTenantProvisionCommands,
  extractRegisteredRouters,
  parseAlembicMigrationSql,
  validateTenantForm,
} from './schemaParser';

const ROOT = path.resolve(process.cwd());

function readBackendFile(relPath: string): string {
  return fs.readFileSync(path.join(ROOT, 'backend', relPath), 'utf-8');
}

test('alembic_control.ini and alembic_tenant.ini define distinct script locations and version tables', () => {
  const controlIni = readBackendFile('alembic_control.ini');
  const tenantIni = readBackendFile('alembic_tenant.ini');

  assert.match(controlIni, /script_location\s*=\s*alembic_control/);
  assert.match(controlIni, /version_table\s*=\s*alembic_version_control/);
  assert.match(tenantIni, /script_location\s*=\s*alembic_tenant/);
  assert.match(tenantIni, /version_table\s*=\s*alembic_version_tenant/);
});

test('0001_init_control_plane.py defines all required tables and tenant columns', () => {
  const src = readBackendFile('alembic_control/versions/0001_init_control_plane.py');
  const parsed = parseAlembicMigrationSql(src, 'control');
  const tableNames = new Set(parsed.tables.map((t) => t.name));

  for (const required of [
    'tenants',
    'tenant_subscriptions',
    'global_user_directory',
    'platform_users',
    'edge_sync_nodes',
    'platform_audit_logs',
  ]) {
    assert.ok(tableNames.has(required), `Missing Control Plane table: ${required}`);
  }

  const tenantsTable = parsed.tables.find((t) => t.name === 'tenants');
  assert.ok(tenantsTable);
  const colNames = new Set(tenantsTable.columns.map((c) => c.name));
  for (const col of [
    'custom_domain',
    'db_ssl_mode',
    'branding_config',
    'hide_platform_branding',
    'storage_quota_mb',
    'db_password_encrypted',
  ]) {
    assert.ok(colNames.has(col), `Missing tenants column: ${col}`);
  }

  assert.ok(
    parsed.triggers.some((t) => t.name === 'trg_platform_audit_logs_immutable'),
    'Missing immutability trigger on platform_audit_logs',
  );
});

test('0001_init_tenant_schema.py defines all core ERP domains plus 0002 CMS/comms/audit tables and triggers', () => {
  const src = readBackendFile('alembic_tenant/versions/0001_init_tenant_schema.py');
  const parsed = parseAlembicMigrationSql(src, 'tenant');
  const tableNames = new Set(parsed.tables.map((t) => t.name));

  const requiredTables = [
    // Campuses & Branding
    'campuses',
    'school_branding_settings',
    // RBAC
    'users',
    'roles',
    'role_permissions',
    'user_role_assignments',
    // Admissions & SIS
    'academic_years',
    'academic_terms',
    'programs_or_grades',
    'sections',
    'guardians',
    'admission_applications',
    'students',
    'student_guardians',
    'student_enrollments',
    // Academics & LMS
    'subjects_courses',
    'timetable_slots',
    'exams',
    'exam_results',
    'lms_activities',
    // Attendance & Behavior
    'student_attendance',
    'behavior_logs',
    // Double-Entry GL
    'gl_accounts',
    'journal_entries',
    'journal_lines',
    // Tuition / Installments / Grants
    'fee_structures',
    'fee_installment_schedules',
    'scholarships_and_grants',
    'student_invoices',
    'payment_receipts',
    // HR & Payroll
    'staff_profiles',
    'payroll_runs',
    'payroll_items',
    // Transport
    'transport_routes',
    'transport_boarding_logs',
    // Library & Inventory
    'inventory_items',
    'library_loans',
    'inventory_transactions',
    // Outbox Sync
    'outbox_sync_events',
    'processed_sync_events',
    // 0002 CMS, Comms & Audit
    'communication_channels',
    'communication_templates',
    'notification_outbox',
    'school_landing_pages',
    'media_assets',
    'approval_requests',
    'audit_logs',
  ];

  for (const tbl of requiredTables) {
    assert.ok(tableNames.has(tbl), `Missing Tenant Schema table: ${tbl}`);
  }

  const triggerNames = new Set(parsed.triggers.map((t) => t.name));
  for (const trg of [
    'trg_audit_logs_immutable',
    'trg_audit_student_invoices',
    'trg_audit_payment_receipts',
    'trg_audit_journal_entries',
    'trg_audit_exam_results',
  ]) {
    assert.ok(triggerNames.has(trg), `Missing audit trigger: ${trg}`);
  }
});

test('backend/app/main.py registers all 15 required Phase 1–5 routers', () => {
  const mainSrc = readBackendFile('app/main.py');
  const registered = extractRegisteredRouters(mainSrc);

  for (const router of [
    'branding_router',
    'comms_router',
    'super_admin_router',
    'cms_router',
    'school_backup_router',
    'super_admin_backup_router',
    'auth_router',
    'sis_router',
    'academics_router',
    'attendance_router',
    'lms_router',
    'finance_router',
    'hr_router',
    'operations_router',
    'cloud_sync_router',
  ]) {
    assert.ok(registered.includes(router), `Router not registered in main.py: ${router}`);
  }
});

test('validateTenantForm catches missing fields, duplicate slugs, and invalid external DB config', () => {
  const emptyErrors = validateTenantForm(
    {
      slug: '',
      customDomain: 'bad domain',
      nameEn: '',
      nameAr: '',
      institutionType: 'K12',
      institutionSector: 'PRIVATE',
      deploymentMode: 'CLOUD',
      useExternalDb: true,
      extDbHost: '',
      extDbPort: 0,
      extDbName: '',
      extDbUser: '',
      extDbSslMode: 'require',
      hidePlatformBranding: false,
      storageQuotaMb: 100,
      defaultLocale: 'ar',
      currencyCode: 'US',
    },
    ['alnoor-academy'],
  );

  assert.ok(emptyErrors.slug);
  assert.ok(emptyErrors.nameEn);
  assert.ok(emptyErrors.nameAr);
  assert.ok(emptyErrors.customDomain);
  assert.ok(emptyErrors.storageQuotaMb);
  assert.ok(emptyErrors.currencyCode);
  assert.ok(emptyErrors.extDbHost);
  assert.ok(emptyErrors.extDbPort);

  const dupErrors = validateTenantForm(
    {
      slug: 'alnoor-academy',
      customDomain: 'erp.alnoor.edu.ye',
      nameEn: 'Al Noor',
      nameAr: 'النور',
      institutionType: 'K12',
      institutionSector: 'PRIVATE',
      deploymentMode: 'CLOUD',
      useExternalDb: false,
      extDbHost: '',
      extDbPort: 5432,
      extDbName: '',
      extDbUser: '',
      extDbSslMode: 'prefer',
      hidePlatformBranding: true,
      storageQuotaMb: 5120,
      defaultLocale: 'ar',
      currencyCode: 'USD',
    },
    ['alnoor-academy'],
  );
  assert.match(dupErrors.slug, /already registered/);
});

test('buildTenantProvisionCommands generates valid Alembic and SQL commands with SSL flag when needed', () => {
  const cmds = buildTenantProvisionCommands({
    id: 't-1',
    slug: 'aden-college',
    customDomain: 'portal.adencollege.edu.ye',
    nameEn: 'Aden Technical College',
    nameAr: 'كلية عدن التقنية',
    institutionType: 'COLLEGE',
    institutionSector: 'PRIVATE',
    deploymentMode: 'CLOUD',
    dbProvisioningMode: 'EXTERNAL_DEDICATED',
    dbHost: 'pg.adencollege.edu.ye',
    dbPort: 5432,
    dbName: 'tenant_aden_college',
    dbSslMode: 'require',
    status: 'ACTIVE',
    hidePlatformBranding: true,
    storageQuotaMb: 20480,
    defaultLocale: 'ar',
    currencyCode: 'USD',
    schemaVersion: '0001_init_tenant_schema',
  });

  assert.match(cmds.alembicUpgradeCmd, /-x db_ssl_mode=require/);
  assert.match(cmds.alembicUpgradeCmd, /alembic -c alembic_tenant\.ini/);
  assert.match(cmds.controlInsertSql, /'portal\.adencollege\.edu\.ye'/);
  assert.match(cmds.controlInsertSql, /20480/);
});
