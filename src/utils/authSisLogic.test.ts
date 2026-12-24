import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  SEEDED_ROLES,
  approveApplicationWorkflow,
  buildJwtPayloadPreview,
  canAccessCampus,
  evaluatePermission,
  evaluateTransferRequest,
  validatePublicAdmissionForm,
  type AdmissionApplicationRecord,
  type GuardianRecord,
  type StudentRecord,
} from './authSisLogic';

const ROOT = process.cwd();

test('wildcard RBAC permission evaluator matches *, prefix.*, and exact codes', () => {
  const registrar = SEEDED_ROLES.find((r) => r.code === 'REGISTRAR')!;
  const principal = SEEDED_ROLES.find((r) => r.code === 'PRINCIPAL')!;
  const superAdmin = SEEDED_ROLES.find((r) => r.code === 'SUPER_ADMIN')!;

  assert.deepEqual(evaluatePermission(registrar.permissions, 'sis.admissions.approve'), {
    allowed: true,
    matchedRule: 'sis.admissions.*',
  });
  assert.deepEqual(evaluatePermission(registrar.permissions, 'finance.gl.post'), {
    allowed: false,
    matchedRule: null,
  });
  assert.deepEqual(evaluatePermission(principal.permissions, 'sis.transfers.create'), {
    allowed: true,
    matchedRule: 'sis.*',
  });
  assert.deepEqual(evaluatePermission(superAdmin.permissions, 'finance.gl.post'), {
    allowed: true,
    matchedRule: '*',
  });
});

test('campus scope guard blocks cross-campus access for campus-restricted staff', () => {
  assert.equal(canAccessCampus(['campus-main'], false, 'campus-main'), true);
  assert.equal(canAccessCampus(['campus-main'], false, 'campus-north'), false);
  assert.equal(canAccessCampus([], true, 'campus-north'), true);
});

test('JWT preview embeds tenant_id, user_id, campus_ids, roles and PG set_config SQL', () => {
  const result = buildJwtPayloadPreview({
    tenantId: 'tenant-001',
    userId: '11111111-2222-4333-8444-555555555555',
    campusIds: ['campus-main'],
    roles: ['REGISTRAR'],
    locale: 'ar',
    tokenType: 'access',
    nowEpochSec: 1700000000,
  });

  assert.equal(result.claims.tenant_id, 'tenant-001');
  assert.equal(result.claims.user_id, '11111111-2222-4333-8444-555555555555');
  assert.deepEqual(result.claims.campus_ids, ['campus-main']);
  assert.deepEqual(result.claims.roles, ['REGISTRAR']);
  assert.equal(result.claims.exp - result.claims.iat, 1800);
  assert.equal(
    result.pgAuditSql,
    "SELECT set_config('app.current_user_id', '11111111-2222-4333-8444-555555555555', true);",
  );
});

test('public admission validator rejects missing required fields', () => {
  const errors = validatePublicAdmissionForm({
    campusId: '',
    programGradeId: '',
    studentNameEn: '',
    studentNameAr: '',
    dateOfBirth: 'invalid',
    gender: 'MALE',
    guardianNameEn: '',
    guardianNameAr: '',
    guardianPhone: '123',
    guardianRelationship: 'FATHER',
    publicZoningCode: '',
  });
  assert.ok(errors.campusId);
  assert.ok(errors.studentNameEn);
  assert.ok(errors.dateOfBirth);
  assert.ok(errors.guardianPhone);
});

test('application approval auto-generates admission_no and deduplicates sibling guardian', () => {
  const existingGuardians: GuardianRecord[] = [
    { id: 'grd-1', fullNameEn: 'Tariq Al-Mansoor', fullNameAr: 'طارق المنصور', phonePrimary: '+967771234567' },
  ];
  const existingStudents: StudentRecord[] = [
    {
      id: 'stu-1',
      admissionNo: 'ADM-2026-MAIN-0001',
      qrBadgeToken: 'STU-1',
      fullNameEn: 'Omar Tariq',
      fullNameAr: 'عمر طارق',
      dateOfBirth: '2014-05-10',
      gender: 'MALE',
      status: 'ACTIVE',
      campusId: 'c-main',
      campusCode: 'MAIN',
      campusNameEn: 'Main Campus',
      academicYearCode: '2026-2027',
      programNameEn: 'Grade 6',
      sectionNameEn: 'Section A',
      rollNumber: '01',
      guardianId: 'grd-1',
      guardianNameEn: 'Tariq Al-Mansoor',
      guardianPhone: '+967771234567',
      guardianRelationship: 'FATHER',
      unpaidBalance: 0,
      unreturnedBooks: 0,
    },
  ];
  const app: AdmissionApplicationRecord = {
    id: 'app-2',
    applicationNo: 'APP-2026-A1B2C3',
    campusId: 'c-main',
    campusCode: 'MAIN',
    campusNameEn: 'Main Campus',
    academicYearCode: '2026-2027',
    programGradeId: 'pg-6',
    programNameEn: 'Grade 6',
    studentNameEn: 'Layla Tariq',
    studentNameAr: 'ليلى طارق',
    dateOfBirth: '2016-02-14',
    gender: 'FEMALE',
    guardianNameEn: 'Tariq Al-Mansoor',
    guardianNameAr: 'طارق المنصور',
    guardianPhone: '+967771234567',
    guardianRelationship: 'FATHER',
    publicZoningCode: null,
    status: 'ACCEPTED',
    submittedAt: '2026-12-20',
  };

  const result = approveApplicationWorkflow({
    application: app,
    existingStudents,
    existingGuardians,
  });

  assert.equal(result.updatedApplication.status, 'ENROLLED');
  assert.equal(result.newStudent.admissionNo, 'ADM-2026-MAIN-0002');
  assert.equal(result.guardianReused, true);
  assert.equal(result.guardian.id, 'grd-1');
  assert.equal(result.newStudent.rollNumber, '02');
});

test('external transfer certificate blocks unpaid balances unless overridden', () => {
  const studentWithBalance: StudentRecord = {
    id: 'stu-2',
    admissionNo: 'ADM-2026-MAIN-0002',
    qrBadgeToken: 'STU-2',
    fullNameEn: 'Sami Ahmed',
    fullNameAr: 'سامي أحمد',
    dateOfBirth: '2013-08-01',
    gender: 'MALE',
    status: 'ACTIVE',
    campusId: 'c-main',
    campusCode: 'MAIN',
    campusNameEn: 'Main Campus',
    academicYearCode: '2026-2027',
    programNameEn: 'Grade 7',
    sectionNameEn: 'Section A',
    rollNumber: '01',
    guardianId: 'grd-2',
    guardianNameEn: 'Ahmed Saleh',
    guardianPhone: '+967770001122',
    guardianRelationship: 'FATHER',
    unpaidBalance: 450,
    unreturnedBooks: 0,
  };

  const blocked = evaluateTransferRequest({
    student: studentWithBalance,
    transferType: 'EXTERNAL_TC',
    destinationSchoolName: 'Future Academy',
    existingTransfersCount: 0,
  });
  assert.equal(blocked.ok, false);

  const overridden = evaluateTransferRequest({
    student: studentWithBalance,
    transferType: 'EXTERNAL_TC',
    destinationSchoolName: 'Future Academy',
    overrideClearances: true,
    existingTransfersCount: 0,
  });
  assert.equal(overridden.ok, true);
  if (overridden.ok) {
    assert.equal(overridden.transfer.certificateNo, 'TC-2026-0001');
    assert.equal(overridden.updatedStudent.status, 'TRANSFERRED');
  }
});

test('Phase 2 backend Python files contain required security, auth, and SIS symbols', () => {
  const secSrc = fs.readFileSync(path.join(ROOT, 'backend/app/core/security.py'), 'utf8');
  const authSrc = fs.readFileSync(path.join(ROOT, 'backend/app/modules/auth/router.py'), 'utf8');
  const sisSrc = fs.readFileSync(path.join(ROOT, 'backend/app/modules/sis/router.py'), 'utf8');

  assert.ok(secSrc.includes('def require_permission('));
  assert.ok(secSrc.includes("set_config('app.current_user_id'"));
  assert.ok(secSrc.includes('"campus_ids"'));
  assert.ok(authSrc.includes('/login'));
  assert.ok(authSrc.includes('/refresh'));
  assert.ok(authSrc.includes('/password-reset/request'));
  assert.ok(authSrc.includes('/me'));
  assert.ok(sisSrc.includes('/api/v1/public/admissions'));
  assert.ok(sisSrc.includes('/api/v1/sis/admissions/{application_id}/approve'));
  assert.ok(sisSrc.includes('/api/v1/sis/students/{student_id}/transfers'));
  assert.ok(sisSrc.includes('/api/v1/sis/students'));
});
