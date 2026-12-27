import assert from 'node:assert/strict';
import test from 'node:test';
import {
  INITIAL_CURRICULA,
  INITIAL_PROCTOR_ATTEMPTS,
  INITIAL_REMOTE_EXAM_SESSIONS,
  INITIAL_STUDENT_EXAM_QUESTIONS,
  approveCurriculumUnitMakerChecker,
  buildAll35GradeProctoringPolicies,
  buildDeterministicShuffledOrder,
  buildExamAdmissionPermitRecord,
  computeCurriculumComplianceHeatmap,
  evaluateExamFeeEligibility,
  evaluateServerExamTimer,
  generateUuidV4,
  recordTeacherPacingProgress,
  reviewFlaggedAttemptMakerChecker,
  syncSessionToGradebookMakerChecker,
  validateUuidV4IdempotencyKey,
} from './phaseE3CurriculaExamsLogic';
import {
  BULK_ENTITY_SAMPLE_CSV,
  parseImportTextToRows,
  resolvePublicVerificationToken,
  validateBulkImportRows,
} from './phaseE2WorkspaceLogic';

test('35 separated grade/program entries map cleanly to grade-tiered proctoring profiles', () => {
  const privatePolicies = buildAll35GradeProctoringPolicies('PRIVATE');
  assert.equal(privatePolicies.length, 35);

  const pre0 = privatePolicies.find((p) => p.gradeCode === 'PRE0');
  const g6Girls = privatePolicies.find((p) => p.gradeCode === 'G6' && p.genderScope === 'FEMALE');
  const g10Boys = privatePolicies.find((p) => p.gradeCode === 'G10' && p.genderScope === 'MALE');
  const colY2 = privatePolicies.find((p) => p.gradeCode === 'COL-Y2');
  const pgPhd = privatePolicies.find((p) => p.gradeCode === 'PG-PHD');

  assert.equal(pre0?.proctoringTier, 'LIGHT_GUIDED');
  assert.equal(g6Girls?.proctoringTier, 'LIGHT_GUIDED');
  assert.equal(g10Boys?.proctoringTier, 'BROWSER_LOCK_TELEMETRY');
  assert.equal(g10Boys?.requireFullscreen, true);
  assert.equal(colY2?.proctoringTier, 'STRICT_IDENTITY_SEB');
  assert.equal(pgPhd?.requireSafeExamBrowser, true);
  assert.equal(pgPhd?.requireFeeClearance, true);

  const publicPolicies = buildAll35GradeProctoringPolicies('PUBLIC');
  assert.equal(publicPolicies.every((p) => p.publicMinistryExemption && !p.requireFeeClearance), true);
});

test('curriculum compliance heatmap covers all 6 stages and Maker-Checker blocks self-approval', () => {
  const heatmap = computeCurriculumComplianceHeatmap(INITIAL_CURRICULA);
  assert.equal(heatmap.length, 6);
  assert.equal(heatmap.every((row) => row.totalCurricula >= 1 && row.pacingCoveragePct > 0), true);

  const pendingUnit = INITIAL_CURRICULA[1].units[1];
  assert.equal(pendingUnit.status, 'PENDING_HOD_APPROVAL');

  const selfAttempt = approveCurriculumUnitMakerChecker(
    pendingUnit,
    pendingUnit.makerId,
    'Same Teacher',
    'نفس المعلم',
  );
  assert.equal(selfAttempt.ok, false);

  const validApproval = approveCurriculumUnitMakerChecker(
    pendingUnit,
    'principal-ali',
    'Dr. Ali Al-Haddad',
    'د. علي الحداد',
  );
  assert.equal(validApproval.ok, true);
  assert.equal(validApproval.updatedUnit?.status, 'APPROVED');

  const paced = recordTeacherPacingProgress(pendingUnit, 4, 5);
  assert.equal(paced.deliveredHours, 14);
});

test('deterministic shuffling preserves order per student/session and varies across students', () => {
  const orderA1 = buildDeterministicShuffledOrder(INITIAL_STUDENT_EXAM_QUESTIONS, 'STU-101::EXM-G6').map(
    (q) => q.id,
  );
  const orderA2 = buildDeterministicShuffledOrder(INITIAL_STUDENT_EXAM_QUESTIONS, 'STU-101::EXM-G6').map(
    (q) => q.id,
  );
  const orderB = buildDeterministicShuffledOrder(INITIAL_STUDENT_EXAM_QUESTIONS, 'STU-102::EXM-G6').map(
    (q) => q.id,
  );

  assert.deepEqual(orderA1, orderA2);
  assert.equal(orderA1.length, INITIAL_STUDENT_EXAM_QUESTIONS.length);
  assert.notDeepEqual(orderA1, orderB);
});

test('server exam timer accounts for IEP extended time and disconnect grace period', () => {
  const active = evaluateServerExamTimer({
    durationMinutes: 45,
    iepExtraMinutes: 15,
    graceMinutes: 10,
    elapsedSeconds: 3000,
  });
  assert.equal(active.baseAllowedSeconds, 3600);
  assert.equal(active.inGracePeriod, false);
  assert.equal(active.expired, false);
  assert.equal(active.formattedRemaining, '10:00');

  const grace = evaluateServerExamTimer({
    durationMinutes: 45,
    iepExtraMinutes: 15,
    graceMinutes: 10,
    elapsedSeconds: 3900,
  });
  assert.equal(grace.inGracePeriod, true);
  assert.equal(grace.expired, false);
  assert.equal(grace.formattedRemaining, '05:00');

  const expired = evaluateServerExamTimer({
    durationMinutes: 45,
    iepExtraMinutes: 15,
    graceMinutes: 10,
    elapsedSeconds: 4500,
  });
  assert.equal(expired.expired, true);
});

test('fee eligibility respects PUBLIC exemption, MINISTRY_GRANT, and PRIVATE balance hold', () => {
  const pub = evaluateExamFeeEligibility({
    sector: 'PUBLIC',
    balanceDueYer: 50000,
    hasMinistryGrant: false,
    requireFeeClearance: true,
  });
  assert.equal(pub.eligible, true);
  assert.equal(pub.fundingTag, 'PUBLIC_EXEMPT');

  const grant = evaluateExamFeeEligibility({
    sector: 'PRIVATE',
    balanceDueYer: 145000,
    hasMinistryGrant: true,
    requireFeeClearance: true,
  });
  assert.equal(grant.eligible, true);
  assert.equal(grant.fundingTag, 'MINISTRY_GRANT');

  const blocked = evaluateExamFeeEligibility({
    sector: 'PRIVATE',
    balanceDueYer: 145000,
    hasMinistryGrant: false,
    requireFeeClearance: true,
  });
  assert.equal(blocked.eligible, false);
  assert.equal(blocked.fundingTag, 'BALANCE_HOLD');
});

test('Maker-Checker incident review, gradebook sync gate, UUIDv4 idempotency, QR permit, and EXAM_ROSTER bulk import', () => {
  const key = generateUuidV4();
  assert.equal(validateUuidV4IdempotencyKey(key), true);
  assert.equal(validateUuidV4IdempotencyKey('not-a-uuid'), false);

  const flagged = INITIAL_PROCTOR_ATTEMPTS[0];
  const selfReview = reviewFlaggedAttemptMakerChecker(
    flagged,
    flagged.flaggedByActorId || '',
    'CLEAR_AND_ACCEPT',
    'Attempted self adjudication',
  );
  assert.equal(selfReview.ok, false);

  const validReview = reviewFlaggedAttemptMakerChecker(
    flagged,
    'principal-ali',
    'CLEAR_AND_ACCEPT',
    'Verified brief ISP outage from school gateway log; cleared.',
  );
  assert.equal(validReview.ok, true);
  assert.equal(validReview.updatedAttempt?.status, 'CLEARED');

  const g10Session = INITIAL_REMOTE_EXAM_SESSIONS[1];
  const blockedSync = syncSessionToGradebookMakerChecker(
    g10Session,
    INITIAL_PROCTOR_ATTEMPTS,
    'principal-ali',
  );
  assert.equal(blockedSync.ok, false);

  const updatedAttempts = INITIAL_PROCTOR_ATTEMPTS.map((a) =>
    a.id === flagged.id && validReview.updatedAttempt ? validReview.updatedAttempt : a,
  );
  const okSync = syncSessionToGradebookMakerChecker(g10Session, updatedAttempts, 'principal-ali');
  assert.equal(okSync.ok, true);
  assert.equal(okSync.syncedCount, 2);
  assert.equal(okSync.webhookEvent?.eventType, 'EXAM_RESULT_PUBLISHED');

  const permit = buildExamAdmissionPermitRecord({
    tenantSlug: 'future-academy-ye',
    schoolNameAr: 'أكاديمية المستقبل الدولية',
    schoolNameEn: 'Future Academy International',
    examCode: 'EXM-2026-G10-PHYS',
    examTitleAr: 'فيزياء الصف العاشر',
    examTitleEn: 'Grade 10 Physics',
    studentNo: 'STU-2026-101',
    studentNameAr: 'أحمد منصور القحطاني',
    studentNameEn: 'Ahmed Mansour Al-Qahtani',
    gradeCode: 'G10',
    seatNo: 'A-01',
    iepExtraMinutes: 15,
  });
  assert.equal(permit.docType, 'EXAM_ADMISSION_PERMIT');
  const verified = resolvePublicVerificationToken(permit.verificationToken, [permit]);
  assert.equal(verified.valid, true);

  const rosterRows = parseImportTextToRows('CSV', BULK_ENTITY_SAMPLE_CSV.EXAM_ROSTER);
  const dryRun = validateBulkImportRows('EXAM_ROSTER', rosterRows);
  assert.equal(dryRun.canCommit, true);
  assert.equal(dryRun.validRows, 2);

  const badDryRun = validateBulkImportRows('EXAM_ROSTER', [
    ...rosterRows,
    { exam_code: 'EXM-2026-G10-MATH', student_no: 'STU-2026-101', grade_code: 'G10', iep_extra_minutes: '300', seat_no: 'A-99' },
  ]);
  assert.equal(badDryRun.canCommit, false);
  assert.equal(badDryRun.atomicRollbackTriggered, true);
});
