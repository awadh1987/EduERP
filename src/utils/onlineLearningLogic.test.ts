import test from 'node:test';
import assert from 'node:assert/strict';
import {
  INITIAL_GRADE_STAGE_METRICS,
  INITIAL_LIVE_SESSIONS,
  INITIAL_LMS_COURSES,
  INITIAL_QUESTION_BANK,
  buildLiveJoinConfig,
  calculateCourseProgress,
  computeLmsAnalytics,
  evaluateRubricScore,
  filterQuestionBank,
  isCourseUnlocked,
  scoreQuizAttempt,
  validateExternalMeetingUrl,
  validateStudentMediaUpload,
} from './onlineLearningLogic';

test('calculateCourseProgress tracks mandatory lessons, percentage, and resume lesson CTA', () => {
  const mathCourse = INITIAL_LMS_COURSES[0]; // 4 mandatory lessons

  const zero = calculateCourseProgress(mathCourse, []);
  assert.equal(zero.percentage, 0);
  assert.equal(zero.isCompleted, false);
  assert.equal(zero.resumeLessonId, 'les-math-1');

  const partial = calculateCourseProgress(mathCourse, ['les-math-1', 'les-math-2']);
  assert.equal(partial.completedMandatory, 2);
  assert.equal(partial.totalMandatory, 4);
  assert.equal(partial.percentage, 50);
  assert.equal(partial.isCompleted, false);
  assert.equal(partial.resumeLessonId, 'les-math-3');

  const done = calculateCourseProgress(mathCourse, [
    'les-math-1',
    'les-math-2',
    'les-math-3',
    'les-math-4',
  ]);
  assert.equal(done.percentage, 100);
  assert.equal(done.isCompleted, true);
  assert.equal(done.resumeLessonId, 'les-math-4');
});

test('isCourseUnlocked enforces prerequisite course locking until prerequisite is completed', () => {
  const mathCourse = INITIAL_LMS_COURSES[0];
  const roboticsHonors = INITIAL_LMS_COURSES[2];

  assert.equal(isCourseUnlocked(mathCourse, INITIAL_LMS_COURSES, []).unlocked, true);

  const locked = isCourseUnlocked(roboticsHonors, INITIAL_LMS_COURSES, ['crs-sci-g6']);
  assert.equal(locked.unlocked, false);
  assert.equal(locked.prerequisiteCourseId, 'crs-math-g6');
  assert.match(locked.prerequisiteTitleEn ?? '', /Advanced Mathematics/);

  const unlocked = isCourseUnlocked(roboticsHonors, INITIAL_LMS_COURSES, ['crs-math-g6']);
  assert.equal(unlocked.unlocked, true);
});

test('scoreQuizAttempt auto-grades MCQ_SINGLE, TRUE_FALSE, MCQ_MULTI, SHORT_ANSWER and flags ESSAY for manual review', () => {
  const objectiveQuestions = INITIAL_QUESTION_BANK.slice(0, 4); // total 20 pts
  const fullScore = scoreQuizAttempt(objectiveQuestions, {
    'qb-1': 'b',
    'qb-2': true,
    'qb-3': ['a', 'c'],
    'qb-4': ' 7 ',
  });
  assert.equal(fullScore.status, 'AUTO_GRADED');
  assert.equal(fullScore.earnedPoints, 20);
  assert.equal(fullScore.maxPoints, 20);
  assert.equal(fullScore.percentage, 100);
  assert.equal(fullScore.passed, true);

  const partialScore = scoreQuizAttempt(objectiveQuestions, {
    'qb-1': 'b', // 5
    'qb-2': false, // 0
    'qb-3': ['a'], // incomplete multi -> 0
    'qb-4': '7', // 5
  });
  assert.equal(partialScore.status, 'AUTO_GRADED');
  assert.equal(partialScore.earnedPoints, 10);
  assert.equal(partialScore.percentage, 50);
  assert.equal(partialScore.passed, false);

  const mixedWithEssay = scoreQuizAttempt(INITIAL_QUESTION_BANK.slice(4, 6), {
    'qb-5': 'a',
    'qb-6': 'Parallel circuits give every light an independent path.',
  });
  assert.equal(mixedWithEssay.status, 'MANUAL_REVIEW_REQUIRED');
  assert.deepEqual(mixedWithEssay.manualReviewQuestionIds, ['qb-6']);
  assert.equal(mixedWithEssay.earnedPoints, 5);
  assert.equal(mixedWithEssay.passed, false);
});

test('validateExternalMeetingUrl enforces HTTPS allowlists and blocks unsafe schemes or spoofed hosts', () => {
  // Valid providers
  assert.equal(validateExternalMeetingUrl('JITSI_SELF_HOSTED', '').valid, true);
  assert.equal(
    validateExternalMeetingUrl('ZOOM', 'https://us06web.zoom.us/j/89144201933').valid,
    true,
  );
  assert.equal(
    validateExternalMeetingUrl('GOOGLE_MEET', 'https://meet.google.com/abc-defg-hij').valid,
    true,
  );
  assert.equal(
    validateExternalMeetingUrl('MS_TEAMS', 'https://teams.microsoft.com/l/meetup-join/19').valid,
    true,
  );
  assert.equal(
    validateExternalMeetingUrl('CUSTOM_URL', 'https://classroom.futureacademy.edu.ye/room-4').valid,
    true,
  );

  // Reject unsafe schemes, spoofed domains, private IPs, embedded credentials
  assert.equal(validateExternalMeetingUrl('ZOOM', 'javascript:alert(1)').valid, false);
  assert.equal(validateExternalMeetingUrl('ZOOM', 'http://zoom.us/j/123').valid, false);
  assert.equal(validateExternalMeetingUrl('ZOOM', 'https://evil-zoom.us/j/123').valid, false);
  assert.equal(validateExternalMeetingUrl('GOOGLE_MEET', 'https://zoom.us/j/123').valid, false);
  assert.equal(validateExternalMeetingUrl('CUSTOM_URL', 'https://127.0.0.1/meet').valid, false);
  assert.equal(validateExternalMeetingUrl('CUSTOM_URL', 'https://192.168.1.10/meet').valid, false);
  assert.equal(
    validateExternalMeetingUrl('CUSTOM_URL', 'https://user:pass@meet.example.com/room').valid,
    false,
  );
});

test('buildLiveJoinConfig generates tenant-scoped Jitsi EMBED URL via meet.<BASE_DOMAIN> and EXTERNAL_LINK for Zoom', () => {
  const jitsi = buildLiveJoinConfig(INITIAL_LIVE_SESSIONS[0], 'future-academy-ye', 'campus.edu.ye');
  assert.equal(jitsi.mode, 'EMBED');
  assert.equal(jitsi.displayHost, 'meet.campus.edu.ye');
  assert.equal(jitsi.embedUrl, 'https://meet.campus.edu.ye/future-academy-ye-math-g6b-unit1');

  const zoom = buildLiveJoinConfig(INITIAL_LIVE_SESSIONS[1], 'future-academy-ye', 'campus.edu.ye');
  assert.equal(zoom.mode, 'EXTERNAL_LINK');
  assert.equal(zoom.displayHost, 'us06web.zoom.us');
  assert.match(zoom.externalUrl ?? '', /^https:\/\/us06web\.zoom\.us\/j\//);
});

test('validateStudentMediaUpload confines uploads to tenant /media/ and blocks active script extensions', () => {
  const ok = validateStudentMediaUpload('Lab Report #1.PDF', 240_000, 'future-academy-ye');
  assert.equal(ok.valid, true);
  assert.equal(ok.safePath, '/media/future-academy-ye/lms/submissions/lab-report-1.pdf');

  assert.equal(validateStudentMediaUpload('shell.php', 1024, 'future-academy-ye').valid, false);
  assert.equal(validateStudentMediaUpload('xss.svg', 1024, 'future-academy-ye').valid, false);
  assert.equal(validateStudentMediaUpload('../etc/passwd.pdf', 1024, 'future-academy-ye').valid, false);
  assert.equal(
    validateStudentMediaUpload('huge.pdf', 20 * 1024 * 1024, 'future-academy-ye').valid,
    false,
  );
});

test('evaluateRubricScore, filterQuestionBank, and computeLmsAnalytics compute accurate metrics across Pre-0..Post-College', () => {
  const rubric = evaluateRubricScore([
    { id: '1', labelAr: 'أ', labelEn: 'A', maxPoints: 10, awardedPoints: 9 },
    { id: '2', labelAr: 'ب', labelEn: 'B', maxPoints: 10, awardedPoints: 10 },
  ]);
  assert.equal(rubric.totalAwarded, 19);
  assert.equal(rubric.maxPoints, 20);
  assert.equal(rubric.percentage, 95);
  assert.equal(rubric.letterGrade, 'A+');

  const applyHard = filterQuestionBank(INITIAL_QUESTION_BANK, {
    bloom: 'EVALUATE',
    difficulty: 'HARD',
  });
  assert.equal(applyHard.length, 1);
  assert.equal(applyHard[0].id, 'qb-6');

  const analytics = computeLmsAnalytics(
    INITIAL_LMS_COURSES,
    INITIAL_LIVE_SESSIONS,
    INITIAL_GRADE_STAGE_METRICS,
  );
  assert.equal(INITIAL_GRADE_STAGE_METRICS.reduce((s, r) => s + r.sectionCount, 0), 35);
  assert.ok(analytics.activeCourses >= 100);
  assert.ok(analytics.avgLiveAttendancePct > 80 && analytics.avgLiveAttendancePct <= 100);
  assert.ok(analytics.avgAssessmentPct > 80 && analytics.avgAssessmentPct <= 100);
});
