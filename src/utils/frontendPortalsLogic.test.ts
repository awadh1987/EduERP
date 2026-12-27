import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  ADMIN_DASHBOARD_MODULES,
  buildThemeCssVars,
  getLocaleDirection,
  sanitizeBrandHex,
  submitBankTransferSlip,
  submitPortalAdmission,
  verifyBankTransferReceipt,
  type PortalBankReceipt,
} from './frontendPortalsLogic';

const ROOT = path.resolve(process.cwd());

function readFrontendFile(relPath: string): string {
  return fs.readFileSync(path.join(ROOT, 'frontend', relPath), 'utf-8');
}

test('getLocaleDirection maps ar -> rtl and en -> ltr and buildThemeCssVars sanitizes hex colors', () => {
  assert.equal(getLocaleDirection('ar'), 'rtl');
  assert.equal(getLocaleDirection('en'), 'ltr');
  assert.equal(sanitizeBrandHex('#0D9488', '#1E3A8A'), '#0D9488');
  assert.equal(sanitizeBrandHex('javascript:alert(1)', '#1E3A8A'), '#1E3A8A');

  const vars = buildThemeCssVars({
    primaryColor: '#1E3A8A',
    secondaryColor: 'invalid',
    accentColor: '#D97706',
  });
  assert.equal(vars['--brand-primary'], '#1E3A8A');
  assert.equal(vars['--brand-secondary'], '#0D9488');
  assert.equal(vars['--brand-accent'], '#D97706');
});

test('ADMIN_DASHBOARD_MODULES exposes all 28 required School Admin & Staff modules including Phase E8.3 Approvals & Phase E10.4 Billing/Infra', () => {
  assert.equal(ADMIN_DASHBOARD_MODULES.length, 28);
  const keys = new Set(ADMIN_DASHBOARD_MODULES.map((m) => m.key));
  for (const required of [
    'admissions',
    'students',
    'academic_grades',
    'attendance',
    'timetable',
    'gradebook',
    'curricula',
    'remote_exams',
    'online_learning',
    'lms_insights',
    'finance',
    'approvals',
    'approval_workflows',
    'budget_vs_actual',
    'shareholders_equity',
    'hr_payroll',
    'transport',
    'library_inventory',
    'health_counseling',
    'canteen_wallet',
    'campus_life_hub',
    'ai_copilot',
    'billing_infra',
    'branding',
    'cms',
    'media',
    'templates',
    'backups',
  ]) {
    assert.ok(keys.has(required as never), `Missing Admin module: ${required}`);
  }
});

test('submitPortalAdmission validates required bilingual fields and issues tracking reference', () => {
  const invalid = submitPortalAdmission([], {
    studentNameAr: '',
    studentNameEn: 'Hana',
    guardianPhone: '123',
    campusCode: 'MAIN',
    gradeLabel: 'Grade 4',
  });
  assert.equal(invalid.ok, false);

  const valid = submitPortalAdmission([], {
    studentNameAr: 'هناء علي',
    studentNameEn: 'Hana Ali',
    guardianPhone: '+967771122334',
    campusCode: 'MAIN',
    gradeLabel: 'Grade 4',
  });
  assert.equal(valid.ok, true);
  if (valid.ok) {
    assert.match(valid.item.referenceNo, /^APP-2026-/);
    assert.equal(valid.item.status, 'APPLIED');
  }
});

test('bank-transfer receipt submission enters PENDING_VERIFICATION and transitions cleanly on verification', () => {
  const initial: PortalBankReceipt[] = [];
  const submitted = submitBankTransferSlip(initial, {
    studentId: 'stu-1',
    studentNameEn: 'Omar Tariq',
    studentNameAr: 'عمر طارق',
    installmentLabelEn: 'Term 2 Tuition',
    installmentLabelAr: 'قسط الفصل الثاني',
    referenceNo: 'KUR-774100',
    amount: 450,
    proofFileName: 'slip.jpg',
  });
  assert.equal(submitted.ok, true);
  if (!submitted.ok) return;

  assert.equal(submitted.receipt.status, 'PENDING_VERIFICATION');

  // Duplicate reference rejected
  const dup = submitBankTransferSlip(submitted.nextList, {
    studentId: 'stu-1',
    studentNameEn: 'Omar Tariq',
    studentNameAr: 'عمر طارق',
    installmentLabelEn: 'Term 2 Tuition',
    installmentLabelAr: 'قسط الفصل الثاني',
    referenceNo: 'KUR-774100',
    amount: 450,
    proofFileName: 'slip.jpg',
  });
  assert.equal(dup.ok, false);

  const verified = verifyBankTransferReceipt(submitted.nextList, submitted.receipt.id, 'VERIFIED');
  assert.equal(verified[0].status, 'VERIFIED');
});

test('Next.js App Router frontend files implement RTL/LTR, CSS vars, public routes, dashboard, portal, and server-proxied super-admin', () => {
  const layoutTsx = readFrontendFile('src/app/layout.tsx');
  assert.match(layoutTsx, /--brand-primary/);
  assert.match(layoutTsx, /--brand-secondary/);
  assert.match(layoutTsx, /--brand-accent/);
  assert.match(layoutTsx, /dir=\{dir\}/);
  assert.match(layoutTsx, /generateMetadata/);

  const homePage = readFrontendFile('src/app/page.tsx');
  assert.match(homePage, /SchoolLandingPage/);

  const applyPage = readFrontendFile('src/app/apply/page.tsx');
  assert.match(applyPage, /OnlineAdmissionForm/);

  const loginPage = readFrontendFile('src/app/login/page.tsx');
  assert.match(loginPage, /LoginForm/);

  const dashboardTsx = readFrontendFile('src/components/dashboard/SchoolAdminDashboard.tsx');
  for (const mod of ['branding', 'cms', 'media', 'templates', 'backups', 'finance', 'hr_payroll', 'transport', 'library_inventory']) {
    assert.match(dashboardTsx, new RegExp(`"${mod}"`));
  }

  const portalTsx = readFrontendFile('src/components/portal/ParentStudentPortal.tsx');
  assert.match(portalTsx, /report-card/);
  assert.match(portalTsx, /\/api\/v1\/finance\/portal\/bank-transfer/);
  assert.match(portalTsx, /Idempotency-Key/);
  assert.match(portalTsx, /\/proof/);

  const superAdminPage = readFrontendFile('src/app/super-admin/page.tsx');
  assert.match(superAdminPage, /SuperAdminDashboard/);
  // Ensure PLATFORM_ADMIN_API_KEY is NOT passed into client props
  assert.doesNotMatch(superAdminPage, /adminApiKey=/);

  const proxyRoute = readFrontendFile('src/app/api/super-admin/tenants/route.ts');
  assert.match(proxyRoute, /PLATFORM_ADMIN_API_KEY/);
});
