import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildApplicationTrackingToken,
  buildLibraryFineGlJournal,
  buildPtcJitsiUrl,
  buildWalletTopupGlJournal,
  buildZeroPiiApplicationStatusView,
  canRoleAccessCounselingCase,
  CANTEEN_MENU_ITEMS,
  DEFAULT_ENABLED_MODULES,
  detectMatchingSiblings,
  evaluateCanteenPosCheckout,
  findClashFreeSubstitutes,
  INITIAL_STUDENT_WALLETS,
  INITIAL_TEACHER_CANDIDATES,
  isAdminModuleEnabled,
  isTenantMediaPathValid,
  validateDigitalLibraryAssetUrl,
  validateDynamicRegistrationStep,
  type DynamicAdmissionDraft,
} from './phaseE4CampusLifeLogic';
import { validateBulkImportRows, parseImportTextToRows, BULK_ENTITY_SAMPLE_CSV } from './phaseE2WorkspaceLogic';

const BASE_DRAFT: DynamicAdmissionDraft = {
  studentNameAr: 'طارق عبدالله اليافعي',
  studentNameEn: 'Tariq Abdullah Al-Yafei',
  dateOfBirth: '2016-05-12',
  gender: 'MALE',
  campusCode: 'MAIN-BOYS',
  applyingGradeCode: 'G4',
  guardianName: 'عبدالله اليافعي',
  guardianRelation: 'Father',
  guardianPhone: '+967 773 891 210',
  guardianEmail: 'parent.yafei@example.com',
  linkedSiblingStudentId: 'child-salma',
  allergies: ['PEANUTS'],
  chronicConditions: '',
  immunizationComplete: true,
  transportStopCode: 'STOP-HADDA-01',
  uploadedDocs: [
    {
      docKey: 'birth_cert',
      labelEn: 'Birth Certificate',
      labelAr: 'شهادة الميلاد',
      mediaUrl: '/media/future-academy-ye/admissions/birth-cert.pdf',
    },
  ],
  seatDepositAmountYer: 25000,
  seatDepositMethod: 'BANK_TRANSFER',
  publicZoningCode: '',
  previousSchool: 'Al-Amal Primary',
};

test('detectMatchingSiblings automatically matches enrolled siblings by guardian phone', () => {
  const matches = detectMatchingSiblings('+967 773 891 210');
  assert.equal(matches.length, 2);
  assert.ok(matches.some((m) => m.studentId === 'child-salma'));
  assert.ok(matches.some((m) => m.studentId === 'child-yousef'));
  assert.equal(detectMatchingSiblings('+967 700 000 000').length, 0);
});

test('validateDynamicRegistrationStep enforces tenant /media/ confinement and PUBLIC catchment zoning code', () => {
  const okPrivate = validateDynamicRegistrationStep(3, BASE_DRAFT, 'PRIVATE', 'future-academy-ye');
  assert.equal(okPrivate.valid, true);

  const crossTenantDoc = {
    ...BASE_DRAFT,
    uploadedDocs: [
      {
        docKey: 'id',
        labelEn: 'ID',
        labelAr: 'الهوية',
        mediaUrl: '/media/other-school/admissions/id.pdf',
      },
    ],
  };
  const badDoc = validateDynamicRegistrationStep(3, crossTenantDoc, 'PRIVATE', 'future-academy-ye');
  assert.equal(badDoc.valid, false);
  assert.equal(isTenantMediaPathValid('/media/future-academy-ye/admissions/doc.pdf', 'future-academy-ye'), true);
  assert.equal(isTenantMediaPathValid('/media/future-academy-ye/admissions/../evil.js', 'future-academy-ye'), false);

  const missingZoningPublic = validateDynamicRegistrationStep(3, BASE_DRAFT, 'PUBLIC', 'future-academy-ye');
  assert.equal(missingZoningPublic.valid, false);

  const okPublic = validateDynamicRegistrationStep(
    3,
    { ...BASE_DRAFT, publicZoningCode: 'SANAA-TAHRIR-01', seatDepositMethod: 'WAIVED_PUBLIC' },
    'PUBLIC',
    'future-academy-ye',
  );
  assert.equal(okPublic.valid, true);
});

test('buildZeroPiiApplicationStatusView produces deterministic QR token with zero PII fields', () => {
  const view = buildZeroPiiApplicationStatusView({
    referenceNo: 'APP-2026-0199',
    tenantSlug: 'future-academy-ye',
    status: 'WAITLISTED',
    campusCode: 'MAIN-BOYS',
    gradeCode: 'G4',
    sector: 'PRIVATE',
    waitlistPosition: 2,
    schoolNameAr: 'أكاديمية المستقبل النموذجية',
    schoolNameEn: 'Future Model Academy',
  });
  assert.equal(view.trackingToken, buildApplicationTrackingToken('future-academy-ye', 'APP-2026-0199'));
  const serialized = JSON.stringify(view);
  assert.doesNotMatch(serialized, /guardianPhone|studentName|allergies|773891210/i);
  assert.equal(view.waitlistPosition, 2);
});

test('MINISTRY_INTAKE bulk validation accepts valid batch and rolls back duplicate/missing zoning rows', () => {
  const validRows = parseImportTextToRows('CSV', BULK_ENTITY_SAMPLE_CSV.MINISTRY_INTAKE);
  const ok = validateBulkImportRows('MINISTRY_INTAKE', validRows);
  assert.equal(ok.canCommit, true);
  assert.equal(ok.errorRows, 0);

  const invalidRows = parseImportTextToRows(
    'CSV',
    BULK_ENTITY_SAMPLE_CSV.MINISTRY_INTAKE + '\nMOE-2026-9001,مكرر,Dup,G10,Z1,123',
  );
  const bad = validateBulkImportRows('MINISTRY_INTAKE', invalidRows);
  assert.equal(bad.canCommit, false);
  assert.equal(bad.atomicRollbackTriggered, true);
  assert.ok(bad.errors.length >= 2);
});

test('multi-scope library digital asset guard and balanced GL fine posting (DR 1200 / CR 4150)', () => {
  assert.equal(
    validateDigitalLibraryAssetUrl('/media/future-academy-ye/library/physics.pdf', 'future-academy-ye'),
    true,
  );
  assert.equal(
    validateDigitalLibraryAssetUrl('/media/future-academy-ye/library/script.html', 'future-academy-ye'),
    false,
  );
  assert.equal(
    validateDigitalLibraryAssetUrl('/media/other-tenant/library/physics.pdf', 'future-academy-ye'),
    false,
  );

  const fineGl = buildLibraryFineGlJournal({
    loanRef: 'LN-2026-0881',
    studentNo: 'STU-2026-0412',
    amountYer: 3000,
  });
  assert.equal(fineGl.ok, true);
  if (fineGl.ok) {
    assert.equal(fineGl.journal.balanced, true);
    assert.equal(fineGl.journal.totalDebit, 3000);
    assert.equal(fineGl.journal.totalCredit, 3000);
    assert.equal(fineGl.journal.lines[0].accountCode, '1200');
    assert.equal(fineGl.journal.lines[1].accountCode, '4150');
    assert.equal(fineGl.studentInvoiceRef, 'INV-LIB-LN-2026-0881');
  }
});

test('canteen POS enforces automatic Health allergy block, daily cap, and balanced GL 2150 journals', () => {
  const salmaWallet = INITIAL_STUDENT_WALLETS[0]; // allergies: PEANUTS, SESAME; cap 2500; spent 700
  const peanutBar = CANTEEN_MENU_ITEMS.find((i) => i.sku === 'CNT-02')!;
  const safeWrap = CANTEEN_MENU_ITEMS.find((i) => i.sku === 'CNT-01')!;
  const hotLunch = CANTEEN_MENU_ITEMS.find((i) => i.sku === 'CNT-05')!; // 2100 + 700 > 2500

  const blockedAllergy = evaluateCanteenPosCheckout(salmaWallet, peanutBar);
  assert.equal(blockedAllergy.allowed, false);
  assert.equal(blockedAllergy.blockReason, 'ALLERGY_BLOCK');
  assert.deepEqual(blockedAllergy.matchedAllergens, ['PEANUTS', 'SESAME']);

  const blockedCap = evaluateCanteenPosCheckout(salmaWallet, hotLunch);
  assert.equal(blockedCap.allowed, false);
  assert.equal(blockedCap.blockReason, 'DAILY_CAP_EXCEEDED');

  const okCheckout = evaluateCanteenPosCheckout(salmaWallet, safeWrap);
  assert.equal(okCheckout.allowed, true);
  assert.equal(okCheckout.updatedWallet?.balanceYer, salmaWallet.balanceYer - safeWrap.priceYer);
  assert.equal(okCheckout.glJournal?.balanced, true);
  assert.equal(okCheckout.glJournal?.lines[0].accountCode, '2150');
  assert.equal(okCheckout.glJournal?.lines[1].accountCode, '4160');

  const topupGl = buildWalletTopupGlJournal('STU-2026-0412', 10000);
  assert.equal(topupGl.balanced, true);
  assert.equal(topupGl.lines[0].accountCode, '1110');
  assert.equal(topupGl.lines[1].accountCode, '2150');
});

test('strict ABAC counseling isolation, clash-free substitutions, enabled_modules gating, and Jitsi PTC link', () => {
  assert.equal(
    canRoleAccessCounselingCase({ role: 'teacher', userCampusCode: 'MAIN-GIRLS', caseCampusCode: 'MAIN-GIRLS' }).allowed,
    false,
  );
  assert.equal(
    canRoleAccessCounselingCase({ role: 'accountant', userCampusCode: 'MAIN-GIRLS', caseCampusCode: 'MAIN-GIRLS' }).allowed,
    false,
  );
  assert.equal(
    canRoleAccessCounselingCase({ role: 'principal', userCampusCode: 'MAIN-BOYS', caseCampusCode: 'MAIN-GIRLS' }).allowed,
    false,
  );
  assert.equal(
    canRoleAccessCounselingCase({ role: 'counselor', userCampusCode: 'MAIN-GIRLS', caseCampusCode: 'MAIN-GIRLS' }).allowed,
    true,
  );

  // Clash-free substitutes for SUN period 1 MATH-10: excludes tch-omar (on leave) and tch-huda (busy SUN-P1)
  const subs = findClashFreeSubstitutes(INITIAL_TEACHER_CANDIDATES, 'SUN', 1, 'MATH-10');
  assert.ok(subs.length >= 2);
  assert.equal(subs.some((t) => t.teacherId === 'tch-omar'), false);
  assert.equal(subs.some((t) => t.teacherId === 'tch-huda'), false);
  assert.ok(subs[0].subjectCodes.includes('MATH-10'));

  // enabled_modules gating
  assert.equal(isAdminModuleEnabled('canteen_wallet', { ...DEFAULT_ENABLED_MODULES, canteen_wallet: false }), false);
  assert.equal(isAdminModuleEnabled('admissions', { ...DEFAULT_ENABLED_MODULES, canteen_wallet: false }), true);

  // Jitsi PTC link uses meet.<BASE_DOMAIN>
  assert.equal(
    buildPtcJitsiUrl('eduerp.cloud', 'future-academy-ye', 'PTC-2026-T1-G9'),
    'https://meet.eduerp.cloud/ptc-future-academy-ye-ptc-2026-t1-g9',
  );
});
