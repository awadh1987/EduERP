import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  autoGradeQuiz,
  buildAbsenceAlertsForRegister,
  computeTermTranscript,
  detectTimetableClashes,
  type AttendanceRecord,
  type QuizQuestion,
  type TimetableSlotRecord,
} from './academicsOpsLogic';

const ROOT = process.cwd();

test('timetable clash detection catches teacher, room, and section overlaps while allowing adjacent slots', () => {
  const existing: TimetableSlotRecord[] = [
    {
      id: 'slot-1',
      dayOfWeek: 0,
      startTime: '08:00',
      endTime: '08:45',
      sectionName: 'Grade 7 - A',
      subjectCode: 'MATH-701',
      subjectNameEn: 'Mathematics',
      teacherName: 'Dr. Nadia Al-Harbi',
      roomCode: 'R-101',
    },
  ];

  // Teacher & room overlap
  const clashes = detectTimetableClashes(
    {
      dayOfWeek: 0,
      startTime: '08:30',
      endTime: '09:15',
      sectionName: 'Grade 8 - B',
      subjectCode: 'PHYS-801',
      subjectNameEn: 'Physics',
      teacherName: 'Dr. Nadia Al-Harbi',
      roomCode: 'R-101',
    },
    existing,
  );
  assert.equal(clashes.length, 2);
  assert.ok(clashes.some((c) => c.type === 'TEACHER_CLASH'));
  assert.ok(clashes.some((c) => c.type === 'ROOM_CLASH'));

  // Adjacent non-overlapping slot (08:45 - 09:30) is allowed
  const ok = detectTimetableClashes(
    {
      dayOfWeek: 0,
      startTime: '08:45',
      endTime: '09:30',
      sectionName: 'Grade 7 - A',
      subjectCode: 'SCI-702',
      subjectNameEn: 'Science',
      teacherName: 'Dr. Nadia Al-Harbi',
      roomCode: 'R-101',
    },
    existing,
  );
  assert.equal(ok.length, 0);
});

test('term transcript calculates weighted credit-hour GPA and overall percentage accurately', () => {
  const result = computeTermTranscript([
    {
      subjectCode: 'CS-101',
      subjectNameEn: 'Computer Science',
      subjectNameAr: 'علوم الحاسوب',
      creditHours: 3,
      marksObtained: 96,
      maxMarks: 100,
    },
    {
      subjectCode: 'MATH-102',
      subjectNameEn: 'Calculus I',
      subjectNameAr: 'تفاضل وتكامل 1',
      creditHours: 3,
      marksObtained: 82,
      maxMarks: 100,
    },
  ]);

  assert.equal(result.subjects[0].gradeLetter, 'A+');
  assert.equal(result.subjects[0].gpaPoints, 4.0);
  assert.equal(result.subjects[1].gradeLetter, 'B');
  assert.equal(result.subjects[1].gpaPoints, 3.0);
  assert.equal(result.overallPercentage, 89);
  assert.equal(result.termGpa, 3.5);
  assert.equal(result.totalCredits, 6);
  assert.equal(result.overallGradeLetter, 'B+');
});

test('attendance register automatically queues ABSENCE_ALERT once per absent/late student', () => {
  const register: AttendanceRecord[] = [
    {
      studentId: 'stu-1',
      admissionNo: 'ADM-2026-MAIN-0001',
      studentNameEn: 'Omar Tariq',
      studentNameAr: 'عمر طارق',
      guardianPhone: '+967771234567',
      status: 'ABSENT',
      checkInMethod: 'QR_SCAN',
      alertSent: false,
    },
    {
      studentId: 'stu-2',
      admissionNo: 'ADM-2026-MAIN-0002',
      studentNameEn: 'Sara Nadia',
      studentNameAr: 'سارة نادية',
      guardianPhone: '+967773344556',
      status: 'PRESENT',
      checkInMethod: 'QR_SCAN',
      alertSent: false,
    },
  ];

  const firstPass = buildAbsenceAlertsForRegister(register, '2026-12-24', 'ar');
  assert.equal(firstPass.newAlerts.length, 1);
  assert.equal(firstPass.newAlerts[0].eventCode, 'ABSENCE_ALERT');
  assert.equal(firstPass.updatedRecords[0].alertSent, true);

  // Second pass must not duplicate alert
  const secondPass = buildAbsenceAlertsForRegister(firstPass.updatedRecords, '2026-12-24', 'ar');
  assert.equal(secondPass.newAlerts.length, 0);
});

test('LMS MCQ quiz auto-grader scales earned points to activity max_score', () => {
  const questions: QuizQuestion[] = [
    { id: 'q1', prompt: '2 + 2 = ?', options: ['3', '4', '5'], correctOption: '4', points: 2 },
    { id: 'q2', prompt: 'Capital of Yemen?', options: ['Sanaa', 'Cairo'], correctOption: 'Sanaa', points: 2 },
  ];
  const score = autoGradeQuiz(questions, { q1: '4', q2: 'Cairo' }, 20);
  assert.equal(score.earnedPoints, 2);
  assert.equal(score.totalPoints, 4);
  assert.equal(score.scaledScore, 10);
});

test('Phase 3 backend routers and WeasyPrint report card template contain required endpoints and symbols', () => {
  const acadSrc = fs.readFileSync(path.join(ROOT, 'backend/app/modules/academics/router.py'), 'utf8');
  const attSrc = fs.readFileSync(path.join(ROOT, 'backend/app/modules/attendance/router.py'), 'utf8');
  const lmsSrc = fs.readFileSync(path.join(ROOT, 'backend/app/modules/lms/router.py'), 'utf8');
  const tplSrc = fs.readFileSync(
    path.join(ROOT, 'backend/app/templates/pdf/report_card_template.html'),
    'utf8',
  );

  assert.ok(acadSrc.includes('/timetable/slots'));
  assert.ok(acadSrc.includes('/students/{student_id}/report-card'));
  assert.ok(acadSrc.includes('report_card_template.html'));
  assert.ok(acadSrc.includes('_safe_weasyprint_url_fetcher'));
  assert.ok(attSrc.includes('enqueue_templated_notification'));
  assert.ok(attSrc.includes('ABSENCE_ALERT'));
  assert.ok(attSrc.includes('/api/v1/behavior/logs'));
  assert.ok(lmsSrc.includes('/lesson-plans'));
  assert.ok(lmsSrc.includes('/activities/{activity_id}/submissions/upload'));
  assert.ok(tplSrc.includes('official_stamp_url'));
  assert.ok(tplSrc.includes('principal_signature_url'));
  assert.ok(tplSrc.includes("dir=\"{{ 'rtl' if lang == 'ar' else 'ltr' }}\""));
});
