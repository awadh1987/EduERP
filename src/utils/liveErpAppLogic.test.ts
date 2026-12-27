import assert from 'node:assert/strict';
import test from 'node:test';
import {
  ALL_SCHOOL_PRESETS,
  buildReportCardPayload,
  DEMO_ROLE_LIST,
  gradeLetterFromPct,
  isDemoLoginEnabled,
  resolveRoleDestination,
  validateAdmissionStep,
} from './liveErpAppLogic';

test('resolveRoleDestination routes every demo role to the right portal and workspace module', () => {
  const superAdmin = resolveRoleDestination('super_admin');
  assert.equal(superAdmin.route, '/super-admin');

  const accountant = resolveRoleDestination('accountant');
  assert.equal(accountant.route, '/dashboard');
  assert.equal(accountant.defaultModule, 'finance');
  assert.ok(accountant.allowedModules.includes('budget_vs_actual'));
  assert.ok(accountant.allowedModules.includes('shareholders_equity'));

  const teacher = resolveRoleDestination('teacher');
  assert.equal(teacher.route, '/dashboard');
  assert.equal(teacher.defaultModule, 'attendance');
  assert.ok(teacher.allowedModules.includes('gradebook'));

  const parent = resolveRoleDestination('parent_student');
  assert.equal(parent.route, '/portal');
  assert.equal(DEMO_ROLE_LIST.length, 6);
});

test('validateAdmissionStep validates bilingual student and guardian wizard fields cleanly', () => {
  const emptyStep1 = validateAdmissionStep(1, {
    studentNameAr: '',
    studentNameEn: '',
    dateOfBirth: '',
    gender: 'FEMALE',
    campusName: 'Main Campus',
    applyingGrade: 'Grade 4',
    guardianName: '',
    guardianRelation: 'Father',
    guardianPhone: '',
    guardianEmail: '',
    previousSchool: '',
    notes: '',
  });
  assert.equal(emptyStep1.valid, false);
  assert.ok(emptyStep1.errorAr);

  const validStep1 = validateAdmissionStep(1, {
    studentNameAr: 'ليان الحربي',
    studentNameEn: 'Layan Al-Harbi',
    dateOfBirth: '2016-05-14',
    gender: 'FEMALE',
    campusName: 'Main Campus',
    applyingGrade: 'Grade 4',
    guardianName: '',
    guardianRelation: 'Mother',
    guardianPhone: '',
    guardianEmail: '',
    previousSchool: '',
    notes: '',
  });
  assert.equal(validStep1.valid, true);

  const badPhoneStep2 = validateAdmissionStep(2, {
    studentNameAr: 'ليان الحربي',
    studentNameEn: 'Layan Al-Harbi',
    dateOfBirth: '2016-05-14',
    gender: 'FEMALE',
    campusName: 'Main Campus',
    applyingGrade: 'Grade 4',
    guardianName: 'هند الحربي',
    guardianRelation: 'Mother',
    guardianPhone: '1234',
    guardianEmail: 'hind@example.com',
    previousSchool: '',
    notes: '',
  });
  assert.equal(badPhoneStep2.valid, false);

  const validAll = validateAdmissionStep(3, {
    studentNameAr: 'ليان الحربي',
    studentNameEn: 'Layan Al-Harbi',
    dateOfBirth: '2016-05-14',
    gender: 'FEMALE',
    campusName: 'Main Campus',
    applyingGrade: 'Grade 4',
    guardianName: 'هند الحربي',
    guardianRelation: 'Mother',
    guardianPhone: '+967 777 441 900',
    guardianEmail: 'hind@example.com',
    previousSchool: 'Al-Amal Primary',
    notes: '',
  });
  assert.equal(validAll.valid, true);
});

test('buildReportCardPayload calculates totals, GPA, honors standing, and letter grades', () => {
  assert.equal(gradeLetterFromPct(96), 'A+');
  assert.equal(gradeLetterFromPct(87), 'B+');
  assert.equal(gradeLetterFromPct(55), 'F');

  const card = buildReportCardPayload({
    studentNameAr: 'سلمى اليافعي',
    studentNameEn: 'Salma Al-Yafei',
    admissionNo: 'ADM-2026-0041',
    gradeAr: 'الصف السادس - أ',
    gradeEn: 'Grade 6 - A',
    attendancePct: 98,
    scores: [
      { code: 'MATH', subjectAr: 'الرياضيات', subjectEn: 'Mathematics', score: 96 },
      { code: 'SCI', subjectAr: 'العلوم', subjectEn: 'Science', score: 94 },
      { code: 'ARB', subjectAr: 'اللغة العربية', subjectEn: 'Arabic', score: 98 },
      { code: 'ENG', subjectAr: 'اللغة الإنجليزية', subjectEn: 'English', score: 92 },
    ],
  });

  assert.equal(card.totalScore, 380);
  assert.equal(card.maxTotal, 400);
  assert.equal(card.percentage, 95);
  assert.equal(card.gpa, 3.8);
  assert.equal(card.standingEn, 'First Honors List');
  assert.ok(ALL_SCHOOL_PRESETS.some((p) => p.slug === 'future-academy-ye'));
});

test('isDemoLoginEnabled disables role switchers in production or when ALLOW_DEMO_LOGIN=false', () => {
  assert.equal(isDemoLoginEnabled({ nodeEnv: 'production', allowDemoLogin: 'true' }), false);
  assert.equal(isDemoLoginEnabled({ mode: 'production', allowDemoLogin: true }), false);
  assert.equal(isDemoLoginEnabled({ nodeEnv: 'development', allowDemoLogin: 'false' }), false);
  assert.equal(isDemoLoginEnabled({ nodeEnv: 'development', allowDemoLogin: false }), false);
  assert.equal(isDemoLoginEnabled({ nodeEnv: 'development', allowDemoLogin: 'true' }), true);
  assert.equal(isDemoLoginEnabled({ mode: 'development' }), true);
});
