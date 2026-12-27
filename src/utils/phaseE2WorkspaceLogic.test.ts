import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildDocumentVerificationToken,
  canTransitionDocument,
  evaluateCustomDomainStatus,
  filterCommandPaletteItems,
  INITIAL_MANAGED_DOCUMENTS,
  parseImportTextToRows,
  resolvePublicVerificationToken,
  sanitizeSpreadsheetFormulaCell,
  serializeExportContent,
  validateBulkImportRows,
  validateExternalDbForm,
  validateOverlayUrlForTenant,
} from './phaseE2WorkspaceLogic.ts';

const SAMPLE_PEM = [
  '-----BEGIN CERTIFICATE-----',
  'MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA7p0exampleCAcert123456',
  '-----END CERTIFICATE-----',
].join('\n');

test('External DB Wizard validation enforces TLS require/verify-full, statement_cache_size=0, and blocks loopback/metadata', () => {
  const ok = validateExternalDbForm({
    dbHost: 'pg-prod.futureacademy.ye',
    dbPort: 6432,
    dbName: 'tenant_future_academy',
    dbUser: 'erp_future_user',
    dbPassword: 'StrongPassword#2026',
    dbSslMode: 'verify-full',
    caCertPem: SAMPLE_PEM,
    poolSize: 12,
    maxOverflow: 8,
    statementCacheSize: 0,
  });
  assert.equal(ok.valid, true);
  assert.equal(ok.pgbouncerCompatible, true);
  assert.equal(ok.hasCustomCaCert, true);

  const bad = validateExternalDbForm({
    dbHost: '169.254.169.254',
    dbPort: 5432,
    dbName: 'tenant_future',
    dbUser: 'erp_user',
    dbPassword: 'StrongPassword#2026',
    dbSslMode: 'disable',
    caCertPem: '-----BEGIN PRIVATE KEY-----abc-----END PRIVATE KEY-----',
    poolSize: 10,
    maxOverflow: 5,
    statementCacheSize: 100,
  });
  assert.equal(bad.valid, false);
  assert.equal(bad.pgbouncerCompatible, false);
  assert.ok(bad.errors.some((e) => e.includes('Blocked internal')));
  assert.ok(bad.errors.some((e) => e.includes("require' or 'verify-full")));
  assert.ok(bad.errors.some((e) => e.includes('private key')));
  assert.ok(bad.errors.some((e) => e.includes('statement_cache_size=0')));
});

test('Custom Domain CNAME and TLS verification evaluates valid, pending, and blocked hostnames', () => {
  const verified = evaluateCustomDomainStatus(
    'portal.futureacademy.ye',
    'cname.erpdomain.com',
    'cname.erpdomain.com.',
    true,
  );
  assert.equal(verified.validHostname, true);
  assert.equal(verified.cnameVerified, true);
  assert.equal(verified.tlsStatus, 'ISSUED');
  assert.equal(verified.readyForTraffic, true);

  const pending = evaluateCustomDomainStatus(
    'portal.futureacademy.ye',
    'cname.erpdomain.com',
    'cname.erpdomain.com',
    false,
  );
  assert.equal(pending.cnameVerified, true);
  assert.equal(pending.tlsStatus, 'PENDING');
  assert.equal(pending.readyForTraffic, false);

  const invalid = evaluateCustomDomainStatus(
    'https://localhost/admin',
    'cname.erpdomain.com',
    null,
    false,
  );
  assert.equal(invalid.validHostname, false);
  assert.equal(invalid.tlsStatus, 'FAILED');
});

test('Document lifecycle enforces DRAFT->REVIEW->APPROVED->SIGNED->ISSUED->ARCHIVED and tenant-confined overlays', () => {
  assert.equal(canTransitionDocument('DRAFT', 'REVIEW'), true);
  assert.equal(canTransitionDocument('REVIEW', 'APPROVED'), true);
  assert.equal(canTransitionDocument('APPROVED', 'SIGNED'), true);
  assert.equal(canTransitionDocument('SIGNED', 'ISSUED'), true);
  assert.equal(canTransitionDocument('ISSUED', 'ARCHIVED'), true);

  // Illegal skips & terminal state
  assert.equal(canTransitionDocument('DRAFT', 'ISSUED'), false);
  assert.equal(canTransitionDocument('ARCHIVED', 'DRAFT'), false);

  assert.equal(
    validateOverlayUrlForTenant('/media/future-academy-ye/branding/stamp.png', 'future-academy-ye'),
    true,
  );
  assert.equal(
    validateOverlayUrlForTenant('/media/other-school/branding/stamp.png', 'future-academy-ye'),
    false,
  );
  assert.equal(
    validateOverlayUrlForTenant('/media/future-academy-ye/branding/shell.php', 'future-academy-ye'),
    false,
  );

  const token = buildDocumentVerificationToken('future-academy-ye', 'DOC-202612-RC101');
  assert.ok(token.startsWith('VRF-DOC-202612-RC101-'));

  const resolvedValid = resolvePublicVerificationToken(INITIAL_MANAGED_DOCUMENTS[0].verificationToken);
  assert.equal(resolvedValid.valid, true);
  const resolvedDraft = resolvePublicVerificationToken(INITIAL_MANAGED_DOCUMENTS[3].verificationToken);
  assert.equal(resolvedDraft.valid, false);
  assert.equal(resolvedDraft.reason, 'NOT_ISSUED_YET');
  const resolvedUnknown = resolvePublicVerificationToken('VRF-FAKE-0000');
  assert.equal(resolvedUnknown.valid, false);
  assert.equal(resolvedUnknown.reason, 'NOT_FOUND');
});

test('Bulk Import/Export validates rows, flags atomic rollback on errors, and neutralizes spreadsheet formulas', () => {
  const csvWithErrors = [
    'student_no,subject_code,term_code,score',
    'STU-101,MATH-10,2026-T1,95',
    'STU-102,MATH-10,2026-T1,150',
    ',PHYS-10,2026-T1,-5',
  ].join('\n');

  const rows = parseImportTextToRows('CSV', csvWithErrors);
  assert.equal(rows.length, 3);

  const report = validateBulkImportRows('GRADES', rows);
  assert.equal(report.totalRows, 3);
  assert.equal(report.validRows, 1);
  assert.equal(report.errorRows, 2);
  assert.equal(report.canCommit, false);
  assert.equal(report.atomicRollbackTriggered, true);
  assert.deepEqual(report.invalidRowIndices, [2, 3]);

  assert.equal(sanitizeSpreadsheetFormulaCell('=CMD|"/C calc"!A0'), '\'=CMD|"/C calc"!A0');
  assert.equal(sanitizeSpreadsheetFormulaCell('+1+1'), '\'+1+1');
  assert.equal(sanitizeSpreadsheetFormulaCell('Ahmed'), 'Ahmed');

  const exported = serializeExportContent(
    'STUDENTS',
    [{ student_no: 'STU-1', full_name_ar: '=HYPERLINK("bad")', full_name_en: 'Test', grade_code: 'G10' }],
    'CSV',
  );
  assert.ok(exported.content.includes("'=HYPERLINK"));
});

test('Command Palette filter matches English and Arabic queries', () => {
  const items = [
    { id: 'docs', labelEn: 'Official Documents & QR', labelAr: 'الوثائق الرسمية ورمز QR', categoryEn: 'Academics', categoryAr: 'الشؤون الأكاديمية' },
    { id: 'chat', labelEn: 'In-App Chat Drawer', labelAr: 'المحادثة الفورية', categoryEn: 'Comms', categoryAr: 'التواصل' },
  ];
  assert.equal(filterCommandPaletteItems(items, 'qr').length, 1);
  assert.equal(filterCommandPaletteItems(items, 'المحادثة').length, 1);
  assert.equal(filterCommandPaletteItems(items, '').length, 2);
});
