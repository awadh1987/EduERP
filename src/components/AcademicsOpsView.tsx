import { useMemo, useState } from 'react';
import {
  DAY_LABELS,
  autoGradeQuiz,
  buildAbsenceAlertsForRegister,
  computeTermTranscript,
  detectTimetableClashes,
  type AttendanceRecord,
  type BehaviorLogRecord,
  type LessonPlanRecord,
  type OutboxMessageRecord,
  type QuizQuestion,
  type SubjectMarkItem,
  type TimetableClash,
  type TimetableSlotRecord,
} from '../utils/academicsOpsLogic';

interface AcademicsOpsViewProps {
  onOpenFile: (fileId: string) => void;
}

type OpsTab = 'timetable' | 'report-card' | 'attendance' | 'lms';

const INITIAL_SLOTS: TimetableSlotRecord[] = [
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
  {
    id: 'slot-2',
    dayOfWeek: 0,
    startTime: '08:50',
    endTime: '09:35',
    sectionName: 'Grade 7 - A',
    subjectCode: 'CS-702',
    subjectNameEn: 'Computer Science',
    teacherName: 'Eng. Tariq Saleh',
    roomCode: 'LAB-02',
  },
  {
    id: 'slot-3',
    dayOfWeek: 1,
    startTime: '08:00',
    endTime: '08:45',
    sectionName: 'Grade 11 - Science',
    subjectCode: 'PHYS-111',
    subjectNameEn: 'Physics',
    teacherName: 'Dr. Nadia Al-Harbi',
    roomCode: 'LAB-01',
  },
];

const INITIAL_MARKS: SubjectMarkItem[] = [
  {
    subjectCode: 'ARAB-701',
    subjectNameEn: 'Arabic Language & Literature',
    subjectNameAr: 'اللغة العربية والأدب',
    creditHours: 3,
    marksObtained: 94,
    maxMarks: 100,
  },
  {
    subjectCode: 'MATH-701',
    subjectNameEn: 'Mathematics',
    subjectNameAr: 'الرياضيات',
    creditHours: 4,
    marksObtained: 96,
    maxMarks: 100,
  },
  {
    subjectCode: 'CS-702',
    subjectNameEn: 'Computer Science',
    subjectNameAr: 'علوم الحاسوب',
    creditHours: 3,
    marksObtained: 91,
    maxMarks: 100,
  },
  {
    subjectCode: 'SCI-703',
    subjectNameEn: 'Integrated Science',
    subjectNameAr: 'العلوم المتكاملة',
    creditHours: 3,
    marksObtained: 84,
    maxMarks: 100,
  },
];

const INITIAL_ATTENDANCE: AttendanceRecord[] = [
  {
    studentId: 'stu-1',
    admissionNo: 'ADM-2026-MAIN-0001',
    studentNameEn: 'Omar Tariq Al-Mansoor',
    studentNameAr: 'عمر طارق المنصور',
    guardianPhone: '+967771234567',
    status: 'PRESENT',
    checkInMethod: 'QR_SCAN',
    alertSent: false,
  },
  {
    studentId: 'stu-2',
    admissionNo: 'ADM-2026-MAIN-0002',
    studentNameEn: 'Layla Tariq Al-Mansoor',
    studentNameAr: 'ليلى طارق المنصور',
    guardianPhone: '+967771234567',
    status: 'PRESENT',
    checkInMethod: 'QR_SCAN',
    alertSent: false,
  },
  {
    studentId: 'stu-3',
    admissionNo: 'ADM-2026-STEM-0001',
    studentNameEn: 'Hamza Khalid Al-Sakkaf',
    studentNameAr: 'حمزة خالد السقاف',
    guardianPhone: '+967775566778',
    status: 'LATE',
    checkInMethod: 'MOBILE',
    alertSent: false,
  },
];

const INITIAL_LESSON_PLANS: LessonPlanRecord[] = [
  {
    id: 'lp-1',
    weekNumber: 6,
    sectionName: 'Grade 7 - A',
    subjectNameEn: 'Mathematics',
    teacherName: 'Dr. Nadia Al-Harbi',
    topicEn: 'Linear Equations & Coordinate Graphs',
    topicAr: 'المعادلات الخطية والتمثيل البياني',
    approvalStatus: 'SUBMITTED',
  },
  {
    id: 'lp-2',
    weekNumber: 6,
    sectionName: 'Grade 7 - A',
    subjectNameEn: 'Computer Science',
    teacherName: 'Eng. Tariq Saleh',
    topicEn: 'Introduction to Algorithms & Flowcharts',
    topicAr: 'مقدمة في الخوارزميات ومخططات التدفق',
    approvalStatus: 'APPROVED',
  },
];

const SAMPLE_QUIZ: QuizQuestion[] = [
  {
    id: 'q1',
    prompt: 'What is the solution to 3x + 6 = 21?',
    options: ['x = 3', 'x = 5', 'x = 7'],
    correctOption: 'x = 5',
    points: 5,
  },
  {
    id: 'q2',
    prompt: 'Which PostgreSQL setting binds the actor UUID inside audit triggers?',
    options: ['app.current_user_id', 'app.tenant_slug', 'pg.actor_name'],
    correctOption: 'app.current_user_id',
    points: 5,
  },
];

export function AcademicsOpsView({ onOpenFile }: AcademicsOpsViewProps) {
  const [activeTab, setActiveTab] = useState<OpsTab>('timetable');

  // Timetable state
  const [slots, setSlots] = useState<TimetableSlotRecord[]>(INITIAL_SLOTS);
  const [dayOfWeek, setDayOfWeek] = useState<number>(0);
  const [startTime, setStartTime] = useState<string>('08:30');
  const [endTime, setEndTime] = useState<string>('09:15');
  const [sectionName, setSectionName] = useState<string>('Grade 8 - B');
  const [subjectCode, setSubjectCode] = useState<string>('MATH-801');
  const [teacherName, setTeacherName] = useState<string>('Dr. Nadia Al-Harbi');
  const [roomCode, setRoomCode] = useState<string>('R-101');
  const [slotClashes, setSlotClashes] = useState<TimetableClash[]>([]);
  const [slotSuccess, setSlotSuccess] = useState<string | null>(null);

  // Report card state
  const [marks, setMarks] = useState<SubjectMarkItem[]>(INITIAL_MARKS);
  const [pdfLang, setPdfLang] = useState<'ar' | 'en'>('ar');

  // Attendance & Behavior state
  const [attendanceRows, setAttendanceRows] = useState<AttendanceRecord[]>(INITIAL_ATTENDANCE);
  const [outbox, setOutbox] = useState<OutboxMessageRecord[]>([]);
  const [alertLocale, setAlertLocale] = useState<'ar' | 'en'>('ar');
  const [behaviorLogs, setBehaviorLogs] = useState<BehaviorLogRecord[]>([
    {
      id: 'beh-1',
      studentNameEn: 'Omar Tariq Al-Mansoor',
      logType: 'MERIT',
      severity: 'LOW',
      points: 10,
      descriptionEn: 'First place in regional mathematics competition.',
      parentNotified: true,
      createdAt: '2026-12-23',
    },
  ]);
  const [behStudent, setBehStudent] = useState<string>('Omar Tariq Al-Mansoor');
  const [behType, setBehType] = useState<'MERIT' | 'INFRACTION'>('MERIT');
  const [behSeverity, setBehSeverity] = useState<'LOW' | 'MEDIUM' | 'HIGH'>('LOW');
  const [behDesc, setBehDesc] = useState<string>('');

  // LMS & Lesson Plans state
  const [lessonPlans, setLessonPlans] = useState<LessonPlanRecord[]>(INITIAL_LESSON_PLANS);
  const [quizAnswers, setQuizAnswers] = useState<Record<string, string>>({});
  const [quizResult, setQuizResult] = useState<{
    earnedPoints: number;
    totalPoints: number;
    scaledScore: number;
  } | null>(null);

  const transcript = useMemo(() => computeTermTranscript(marks), [marks]);

  function handleAddSlot(e: React.FormEvent) {
    e.preventDefault();
    setSlotSuccess(null);
    const candidate: Omit<TimetableSlotRecord, 'id'> = {
      dayOfWeek,
      startTime,
      endTime,
      sectionName,
      subjectCode: subjectCode.trim().toUpperCase() || 'SUB-100',
      subjectNameEn: subjectCode.trim().toUpperCase() || 'General Subject',
      teacherName,
      roomCode: roomCode.trim().toUpperCase(),
    };
    const clashes = detectTimetableClashes(candidate, slots);
    setSlotClashes(clashes);
    if (clashes.length > 0) return;

    const nextSlot: TimetableSlotRecord = {
      ...candidate,
      id: `slot-${slots.length + 1}`,
    };
    setSlots((prev) => [...prev, nextSlot]);
    setSlotSuccess(
      `Scheduled ${nextSlot.subjectCode} for ${nextSlot.sectionName} (${DAY_LABELS[nextSlot.dayOfWeek]} ${nextSlot.startTime}–${nextSlot.endTime}).`,
    );
  }

  function handleMarkChange(subjectCodeKey: string, value: number) {
    setMarks((prev) =>
      prev.map((m) =>
        m.subjectCode === subjectCodeKey
          ? { ...m, marksObtained: Number.isFinite(value) ? Math.max(0, Math.min(m.maxMarks, value)) : 0 }
          : m,
      ),
    );
  }

  function handleAttendanceStatusChange(
    studentId: string,
    status: AttendanceRecord['status'],
  ) {
    setAttendanceRows((prev) =>
      prev.map((r) => (r.studentId === studentId ? { ...r, status } : r)),
    );
  }

  function handleAttendanceMethodChange(
    studentId: string,
    checkInMethod: AttendanceRecord['checkInMethod'],
  ) {
    setAttendanceRows((prev) =>
      prev.map((r) => (r.studentId === studentId ? { ...r, checkInMethod } : r)),
    );
  }

  function handleSaveAttendance() {
    const { updatedRecords, newAlerts } = buildAbsenceAlertsForRegister(
      attendanceRows,
      '2026-12-24',
      alertLocale,
    );
    setAttendanceRows(updatedRecords);
    if (newAlerts.length > 0) {
      setOutbox((prev) => [...newAlerts, ...prev]);
    }
  }

  function handleLogBehavior(e: React.FormEvent) {
    e.preventDefault();
    if (behDesc.trim().length < 3) return;
    const notify = behType === 'INFRACTION' && behSeverity === 'HIGH';
    const nextLog: BehaviorLogRecord = {
      id: `beh-${behaviorLogs.length + 1}`,
      studentNameEn: behStudent,
      logType: behType,
      severity: behSeverity,
      points: behType === 'MERIT' ? 5 : -5,
      descriptionEn: behDesc.trim(),
      parentNotified: notify,
      createdAt: '2026-12-24',
    };
    setBehaviorLogs((prev) => [nextLog, ...prev]);
    if (notify) {
      setOutbox((prev) => [
        {
          id: `out-beh-${Date.now()}`,
          eventCode: 'BEHAVIOR_NOTICE',
          channel: 'WHATSAPP',
          recipient: '+967771234567',
          body: `Behavior Notice (HIGH INFRACTION) for ${behStudent}: ${behDesc.trim()}`,
          status: 'QUEUED',
          createdAt: '2026-12-24 09:05',
        },
        ...prev,
      ]);
    }
    setBehDesc('');
  }

  function handleApproveLessonPlan(planId: string) {
    setLessonPlans((prev) =>
      prev.map((lp) => (lp.id === planId ? { ...lp, approvalStatus: 'APPROVED' } : lp)),
    );
  }

  function handleSubmitQuiz(e: React.FormEvent) {
    e.preventDefault();
    setQuizResult(autoGradeQuiz(SAMPLE_QUIZ, quizAnswers, 20));
  }

  return (
    <div className="space-y-6">
      {/* Sub-tabs + Source file shortcuts */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Academics and operations tabs"
          className="inline-flex flex-wrap items-center gap-1 rounded-lg bg-slate-200/70 p-1"
        >
          {(
            [
              { key: 'timetable', label: 'Timetable Builder' },
              { key: 'report-card', label: 'Exams & Bilingual PDF' },
              { key: 'attendance', label: `Attendance & Alerts (${outbox.length})` },
              { key: 'lms', label: 'LMS & Lesson Plans' },
            ] as const
          ).map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={activeTab === t.key}
              onClick={() => setActiveTab(t.key)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap transition-colors ${
                activeTab === t.key
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => onOpenFile('router-academics')}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            academics/router.py
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('template-report-card')}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            report_card_template.html
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('router-attendance')}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            attendance/router.py
          </button>
          <button
            type="button"
            onClick={() => onOpenFile('router-lms')}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            lms/router.py
          </button>
        </div>
      </div>

      {/* Tab 1: Clash-Free Timetable Builder */}
      {activeTab === 'timetable' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <form
            onSubmit={handleAddSlot}
            className="rounded-lg border border-slate-200 bg-white p-6 space-y-4 lg:col-span-5"
          >
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Schedule Period (Clash Detection)
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Mirrors <code className="font-mono">POST /api/v1/academics/timetable/slots</code>{' '}
                checking teacher, room, and section overlaps.
              </p>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="tt-day" className="block text-xs font-medium text-slate-700">
                  Day
                </label>
                <select
                  id="tt-day"
                  value={dayOfWeek}
                  onChange={(e) => setDayOfWeek(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                >
                  {DAY_LABELS.map((d, idx) => (
                    <option key={d} value={idx}>
                      {d}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="tt-room" className="block text-xs font-medium text-slate-700">
                  Room Code
                </label>
                <input
                  id="tt-room"
                  type="text"
                  value={roomCode}
                  onChange={(e) => setRoomCode(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 font-mono text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                />
              </div>
              <div>
                <label htmlFor="tt-start" className="block text-xs font-medium text-slate-700">
                  Start Time
                </label>
                <input
                  id="tt-start"
                  type="time"
                  value={startTime}
                  onChange={(e) => setStartTime(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 font-mono text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                />
              </div>
              <div>
                <label htmlFor="tt-end" className="block text-xs font-medium text-slate-700">
                  End Time
                </label>
                <input
                  id="tt-end"
                  type="time"
                  value={endTime}
                  onChange={(e) => setEndTime(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 font-mono text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label htmlFor="tt-teacher" className="block text-xs font-medium text-slate-700">
                Teacher
              </label>
              <select
                id="tt-teacher"
                value={teacherName}
                onChange={(e) => setTeacherName(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
              >
                <option value="Dr. Nadia Al-Harbi">Dr. Nadia Al-Harbi</option>
                <option value="Eng. Tariq Saleh">Eng. Tariq Saleh</option>
                <option value="Ms. Fatima Al-Amri">Ms. Fatima Al-Amri</option>
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="tt-section" className="block text-xs font-medium text-slate-700">
                  Section
                </label>
                <input
                  id="tt-section"
                  type="text"
                  value={sectionName}
                  onChange={(e) => setSectionName(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                />
              </div>
              <div>
                <label htmlFor="tt-subject" className="block text-xs font-medium text-slate-700">
                  Subject Code
                </label>
                <input
                  id="tt-subject"
                  type="text"
                  value={subjectCode}
                  onChange={(e) => setSubjectCode(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-1.5 font-mono text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                />
              </div>
            </div>

            {slotClashes.length > 0 && (
              <div
                role="alert"
                className="space-y-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-3 text-xs text-rose-800"
              >
                <div className="font-semibold">409 Conflict — Timetable Clash Detected</div>
                {slotClashes.map((c, idx) => (
                  <div key={`${c.type}-${idx}`}>
                    <span className="font-mono font-semibold">{c.type}:</span> {c.message}
                  </div>
                ))}
              </div>
            )}

            {slotSuccess && (
              <div
                role="status"
                className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-800"
              >
                {slotSuccess}
              </div>
            )}

            <button
              type="submit"
              className="w-full rounded-lg bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
            >
              Add Timetable Slot
            </button>
          </form>

          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-7">
            <div className="border-b border-slate-200 px-5 py-4">
              <h3 className="text-sm font-semibold text-slate-900">
                Active Campus Schedule ({slots.length} slots)
              </h3>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 bg-slate-50/70 font-medium text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Day &amp; Time</th>
                    <th className="px-4 py-3">Section</th>
                    <th className="px-4 py-3">Subject</th>
                    <th className="px-4 py-3">Teacher</th>
                    <th className="px-4 py-3">Room</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {slots.map((slot) => (
                    <tr key={slot.id} className="hover:bg-slate-50/80">
                      <td className="px-4 py-3 font-mono text-slate-900">
                        <div className="font-semibold">{DAY_LABELS[slot.dayOfWeek]}</div>
                        <div className="text-slate-500">
                          {slot.startTime} – {slot.endTime}
                        </div>
                      </td>
                      <td className="px-4 py-3 font-medium text-slate-800">{slot.sectionName}</td>
                      <td className="px-4 py-3 font-mono text-slate-700">{slot.subjectCode}</td>
                      <td className="px-4 py-3 text-slate-700">{slot.teacherName}</td>
                      <td className="px-4 py-3 font-mono font-medium text-[#1E3A8A]">
                        {slot.roomCode}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Tab 2: Exam Marks, GPA & Bilingual WeasyPrint PDF Report Card Preview */}
      {activeTab === 'report-card' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="rounded-lg border border-slate-200 bg-white p-6 space-y-4 lg:col-span-5">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-slate-900">Bulk Exam Mark Entry</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Adjust marks to verify real-time letter grade &amp; 4.0 GPA recalculation.
                </p>
              </div>
              <div
                role="tablist"
                aria-label="Report card language"
                className="inline-flex shrink-0 rounded-lg bg-slate-200/70 p-0.5"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={pdfLang === 'ar'}
                  onClick={() => setPdfLang('ar')}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium whitespace-nowrap ${
                    pdfLang === 'ar' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'
                  }`}
                >
                  Arabic RTL
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={pdfLang === 'en'}
                  onClick={() => setPdfLang('en')}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium whitespace-nowrap ${
                    pdfLang === 'en' ? 'bg-white text-slate-900 shadow-xs' : 'text-slate-600'
                  }`}
                >
                  English LTR
                </button>
              </div>
            </div>

            <div className="divide-y divide-slate-100">
              {marks.map((item) => {
                const comp = transcript.subjects.find((s) => s.subjectCode === item.subjectCode)!;
                return (
                  <div
                    key={item.subjectCode}
                    className="flex items-center justify-between gap-3 py-3"
                  >
                    <div className="min-w-0">
                      <div className="font-mono text-xs font-semibold text-slate-900">
                        {item.subjectCode} · {item.creditHours} cr
                      </div>
                      <div className="truncate text-xs text-slate-500">{item.subjectNameEn}</div>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <label htmlFor={`mark-${item.subjectCode}`} className="sr-only">
                        Marks for {item.subjectNameEn}
                      </label>
                      <input
                        id={`mark-${item.subjectCode}`}
                        type="number"
                        min={0}
                        max={item.maxMarks}
                        value={item.marksObtained}
                        onChange={(e) => handleMarkChange(item.subjectCode, Number(e.target.value))}
                        className="w-16 rounded-md border border-slate-200 px-2 py-1 text-right font-mono text-xs text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                      />
                      <span className="w-10 text-center font-mono text-xs font-semibold text-[#1E3A8A]">
                        {comp.gradeLetter}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="grid grid-cols-3 gap-3 border-t border-slate-100 pt-4 text-center">
              <div className="rounded-md bg-slate-50 p-2.5">
                <div className="text-[11px] text-slate-500">Overall %</div>
                <div className="font-mono text-base font-bold text-slate-900 tabular-nums">
                  {transcript.overallPercentage.toFixed(1)}%
                </div>
              </div>
              <div className="rounded-md bg-slate-50 p-2.5">
                <div className="text-[11px] text-slate-500">Term GPA</div>
                <div className="font-mono text-base font-bold text-[#1E3A8A] tabular-nums">
                  {transcript.termGpa.toFixed(2)}
                </div>
              </div>
              <div className="rounded-md bg-slate-50 p-2.5">
                <div className="text-[11px] text-slate-500">Grade</div>
                <div className="font-mono text-base font-bold text-emerald-700">
                  {transcript.overallGradeLetter}
                </div>
              </div>
            </div>
          </div>

          {/* Live Branded Report Card Preview */}
          <div
            dir={pdfLang === 'ar' ? 'rtl' : 'ltr'}
            className="rounded-lg border border-slate-200 bg-white p-6 shadow-xs lg:col-span-7"
          >
            <div className="flex items-center justify-between border-b-2 border-[#1E3A8A] pb-4">
              <div className="flex items-center gap-3">
                <div className="flex h-11 w-11 items-center justify-center rounded-lg bg-[#1E3A8A] font-display text-sm font-bold text-white">
                  AN
                </div>
                <div>
                  <div className="text-sm font-bold text-[#1E3A8A]">
                    {pdfLang === 'ar'
                      ? 'أكاديمية النور الدولية'
                      : 'Al-Noor International Academy'}
                  </div>
                  <div className="text-xs text-slate-500">
                    {pdfLang === 'ar' ? 'الفرع الرئيسي — صنعاء' : 'Main Campus — Academic Registry'}
                  </div>
                </div>
              </div>
              <div className={pdfLang === 'ar' ? 'text-left' : 'text-right'}>
                <div className="text-xs font-bold uppercase tracking-wide text-teal-700">
                  {pdfLang === 'ar' ? 'كشف الدرجات الفصلي' : 'Academic Report Card'}
                </div>
                <div className="text-[11px] text-slate-500">
                  {pdfLang === 'ar' ? 'الفصل الأول 2026–2027' : 'Term 1 · 2026–2027'}
                </div>
              </div>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-2 rounded-md border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs">
              <div>
                <span className="text-slate-500">
                  {pdfLang === 'ar' ? 'الطالب/ة: ' : 'Student: '}
                </span>
                <span className="font-semibold text-slate-900">
                  {pdfLang === 'ar' ? 'عمر طارق المنصور' : 'Omar Tariq Al-Mansoor'}
                </span>
              </div>
              <div>
                <span className="text-slate-500">
                  {pdfLang === 'ar' ? 'الرقم الأكاديمي: ' : 'Admission No: '}
                </span>
                <span className="font-mono font-semibold text-slate-900">ADM-2026-MAIN-0001</span>
              </div>
            </div>

            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="bg-[#1E3A8A] text-white">
                    <th className="px-3 py-2 text-start">
                      {pdfLang === 'ar' ? 'المادة الدراسية' : 'Subject'}
                    </th>
                    <th className="px-2 py-2 text-center">
                      {pdfLang === 'ar' ? 'الساعات' : 'Cr'}
                    </th>
                    <th className="px-2 py-2 text-center">
                      {pdfLang === 'ar' ? 'الدرجة' : 'Score'}
                    </th>
                    <th className="px-2 py-2 text-center">
                      {pdfLang === 'ar' ? 'التقدير' : 'Grade'}
                    </th>
                    <th className="px-2 py-2 text-center">GPA</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 border border-slate-200">
                  {transcript.subjects.map((sub) => (
                    <tr key={sub.subjectCode}>
                      <td className="px-3 py-2 font-medium text-slate-900">
                        {pdfLang === 'ar' ? sub.subjectNameAr : sub.subjectNameEn}
                      </td>
                      <td className="px-2 py-2 text-center font-mono tabular-nums">
                        {sub.creditHours.toFixed(1)}
                      </td>
                      <td className="px-2 py-2 text-center font-mono tabular-nums">
                        {sub.marksObtained}/{sub.maxMarks}
                      </td>
                      <td className="px-2 py-2 text-center font-mono font-semibold text-[#1E3A8A]">
                        <span dir="ltr" className="inline-block">
                          {sub.gradeLetter}
                        </span>
                      </td>
                      <td className="px-2 py-2 text-center font-mono tabular-nums">
                        {sub.gpaPoints.toFixed(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Official Stamp & Principal Signature Preview */}
            <div className="mt-6 grid grid-cols-3 gap-4 pt-4 text-center text-[11px] text-slate-600">
              <div className="flex flex-col justify-end">
                <div className="h-10" />
                <div className="border-t border-slate-300 pt-1.5 font-medium">
                  {pdfLang === 'ar' ? 'شؤون الطلاب' : 'Registrar'}
                </div>
              </div>
              <div className="flex flex-col items-center justify-end">
                <div className="mb-1.5 flex h-12 w-12 items-center justify-center rounded-full border-2 border-dashed border-[#1E3A8A]/50 font-mono text-[9px] font-bold text-[#1E3A8A]">
                  STAMP
                </div>
                <div className="w-full border-t border-slate-300 pt-1.5 font-medium">
                  {pdfLang === 'ar' ? 'الختم الرسمي' : 'Official Stamp'}
                </div>
              </div>
              <div className="flex flex-col items-center justify-end">
                <div className="mb-1.5 font-serif text-sm italic text-slate-700">
                  Dr. A. Al-Mansoor
                </div>
                <div className="w-full border-t border-slate-300 pt-1.5 font-medium">
                  {pdfLang === 'ar' ? 'توقيع المدير' : 'Principal Signature'}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Tab 3: Attendance, Behavior & Auto ABSENCE_ALERT Outbox */}
      {activeTab === 'attendance' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="space-y-6 lg:col-span-7">
            <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4">
                <div>
                  <h2 className="text-base font-semibold text-slate-900">
                    Daily / Period Attendance Register
                  </h2>
                  <p className="mt-0.5 text-xs text-slate-500">
                    Marking <code className="font-mono">ABSENT</code> or{' '}
                    <code className="font-mono">LATE</code> triggers{' '}
                    <code className="font-mono">ABSENCE_ALERT</code> via{' '}
                    <code className="font-mono">communications_service.py</code>.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <select
                    aria-label="Alert language"
                    value={alertLocale}
                    onChange={(e) => setAlertLocale(e.target.value as 'ar' | 'en')}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800"
                  >
                    <option value="ar">Alert: Arabic</option>
                    <option value="en">Alert: English</option>
                  </select>
                  <button
                    type="button"
                    onClick={handleSaveAttendance}
                    className="rounded-lg bg-[#1E3A8A] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
                  >
                    Save Attendance
                  </button>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 bg-slate-50/70 font-medium text-slate-500">
                    <tr>
                      <th className="px-4 py-3">Student</th>
                      <th className="px-4 py-3">Method</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">Alert</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {attendanceRows.map((row) => (
                      <tr key={row.studentId}>
                        <td className="px-4 py-3">
                          <div className="font-medium text-slate-900">{row.studentNameEn}</div>
                          <div className="font-mono text-[11px] text-slate-500">
                            {row.admissionNo}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <select
                            aria-label={`Check-in method for ${row.studentNameEn}`}
                            value={row.checkInMethod}
                            onChange={(e) =>
                              handleAttendanceMethodChange(
                                row.studentId,
                                e.target.value as AttendanceRecord['checkInMethod'],
                              )
                            }
                            className="rounded-md border border-slate-200 bg-white px-2 py-1 font-mono text-[11px]"
                          >
                            <option value="MANUAL">MANUAL</option>
                            <option value="QR_SCAN">QR_SCAN</option>
                            <option value="MOBILE">MOBILE</option>
                          </select>
                        </td>
                        <td className="px-4 py-3">
                          <select
                            aria-label={`Attendance status for ${row.studentNameEn}`}
                            value={row.status}
                            onChange={(e) =>
                              handleAttendanceStatusChange(
                                row.studentId,
                                e.target.value as AttendanceRecord['status'],
                              )
                            }
                            className="rounded-md border border-slate-200 bg-white px-2 py-1 font-mono text-[11px] font-semibold"
                          >
                            <option value="PRESENT">PRESENT</option>
                            <option value="ABSENT">ABSENT</option>
                            <option value="LATE">LATE</option>
                            <option value="EXCUSED">EXCUSED</option>
                          </select>
                        </td>
                        <td className="px-4 py-3 font-mono text-[11px]">
                          {row.alertSent ? (
                            <span className="text-emerald-700 font-semibold">Queued</span>
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Behavior Incident Form */}
            <form
              onSubmit={handleLogBehavior}
              className="rounded-lg border border-slate-200 bg-white p-5 space-y-3"
            >
              <h3 className="text-sm font-semibold text-slate-900">Log Behavior Merit / Infraction</h3>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <select
                  aria-label="Behavior student"
                  value={behStudent}
                  onChange={(e) => setBehStudent(e.target.value)}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                >
                  {attendanceRows.map((r) => (
                    <option key={r.studentId} value={r.studentNameEn}>
                      {r.studentNameEn}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Behavior log type"
                  value={behType}
                  onChange={(e) => setBehType(e.target.value as 'MERIT' | 'INFRACTION')}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                >
                  <option value="MERIT">MERIT (+5 pts)</option>
                  <option value="INFRACTION">INFRACTION (-5 pts)</option>
                </select>
                <select
                  aria-label="Behavior severity"
                  value={behSeverity}
                  onChange={(e) => setBehSeverity(e.target.value as 'LOW' | 'MEDIUM' | 'HIGH')}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
                >
                  <option value="LOW">LOW</option>
                  <option value="MEDIUM">MEDIUM</option>
                  <option value="HIGH">HIGH (Auto-Notify Parent)</option>
                </select>
              </div>
              <div className="flex gap-2">
                <input
                  type="text"
                  aria-label="Behavior description"
                  value={behDesc}
                  onChange={(e) => setBehDesc(e.target.value)}
                  placeholder="Describe merit achievement or disciplinary incident..."
                  className="flex-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs focus:border-[#1E3A8A] focus:outline-none"
                />
                <button
                  type="submit"
                  className="rounded-lg border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50"
                >
                  Record Log
                </button>
              </div>
              <div className="space-y-1.5 pt-2">
                {behaviorLogs.map((log) => (
                  <div
                    key={log.id}
                    className="flex items-center justify-between rounded-md bg-slate-50 px-3 py-2 text-xs"
                  >
                    <div>
                      <span
                        className={`font-mono font-semibold ${
                          log.logType === 'MERIT' ? 'text-emerald-700' : 'text-rose-700'
                        }`}
                      >
                        {log.logType}
                      </span>{' '}
                      <span className="font-medium text-slate-900">{log.studentNameEn}:</span>{' '}
                      <span className="text-slate-600">{log.descriptionEn}</span>
                    </div>
                    <span className="font-mono text-[11px] text-slate-500">
                      {log.points > 0 ? `+${log.points}` : log.points} pts
                    </span>
                  </div>
                ))}
              </div>
            </form>
          </div>

          {/* Right: Live Notification Outbox */}
          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-5">
            <div className="border-b border-slate-200 px-5 py-4">
              <h3 className="text-sm font-semibold text-slate-900">
                notification_outbox Queue ({outbox.length})
              </h3>
              <p className="mt-0.5 text-xs text-slate-500">
                Offline-safe bilingual WhatsApp/SMS notifications awaiting Celery dispatch.
              </p>
            </div>
            <div className="divide-y divide-slate-100">
              {outbox.map((msg) => (
                <div key={msg.id} className="space-y-1.5 px-5 py-3.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold text-[#1E3A8A]">
                      {msg.eventCode} · {msg.channel}
                    </span>
                    <span className="font-mono text-[11px] font-semibold text-emerald-700">
                      {msg.status}
                    </span>
                  </div>
                  <div className="font-mono text-[11px] text-slate-500">To: {msg.recipient}</div>
                  <p dir="auto" className="rounded-md bg-slate-50 p-2.5 text-slate-700">
                    {msg.body}
                  </p>
                </div>
              ))}
              {outbox.length === 0 && (
                <div className="px-5 py-10 text-center text-xs text-slate-500">
                  Mark a student ABSENT or LATE and click Save Attendance to enqueue an ABSENCE_ALERT.
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Tab 4: LMS Auto-Graded Quiz & Lesson Plans */}
      {activeTab === 'lms' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-7">
            <div className="border-b border-slate-200 px-5 py-4">
              <h2 className="text-base font-semibold text-slate-900">
                Weekly Lesson Plans &amp; Approval Workflow
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Mirrors <code className="font-mono">PATCH /api/v1/lms/lesson-plans/{'{id}'}/approve</code>.
              </p>
            </div>
            <div className="divide-y divide-slate-100">
              {lessonPlans.map((lp) => (
                <div
                  key={lp.id}
                  className="flex flex-wrap items-center justify-between gap-3 px-5 py-4"
                >
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-slate-900">
                      Week {lp.weekNumber} · {lp.topicEn}
                    </div>
                    <div className="mt-0.5 text-xs text-slate-500">
                      {lp.topicAr} · {lp.sectionName} · {lp.teacherName}
                    </div>
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    <span
                      className={`font-mono text-xs font-semibold ${
                        lp.approvalStatus === 'APPROVED' ? 'text-emerald-700' : 'text-amber-700'
                      }`}
                    >
                      {lp.approvalStatus}
                    </span>
                    {lp.approvalStatus !== 'APPROVED' && (
                      <button
                        type="button"
                        aria-label={`Approve lesson plan ${lp.topicEn}`}
                        onClick={() => handleApproveLessonPlan(lp.id)}
                        className="rounded-md bg-[#1E3A8A] px-2.5 py-1 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
                      >
                        Approve Plan
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <form
            onSubmit={handleSubmitQuiz}
            className="rounded-lg border border-slate-200 bg-white p-6 space-y-4 lg:col-span-5"
          >
            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                Online Quiz Auto-Grader (Max 20 pts)
              </h3>
              <p className="mt-0.5 text-xs text-slate-500">
                Mirrors <code className="font-mono">POST /api/v1/lms/activities/{'{id}'}/submissions</code>.
              </p>
            </div>

            {SAMPLE_QUIZ.map((q) => (
              <fieldset key={q.id} className="space-y-1.5">
                <legend className="text-xs font-medium text-slate-900">{q.prompt}</legend>
                <div className="space-y-1">
                  {q.options.map((opt) => (
                    <label
                      key={opt}
                      className="flex items-center gap-2 rounded-md border border-slate-200 px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
                    >
                      <input
                        type="radio"
                        name={q.id}
                        value={opt}
                        checked={quizAnswers[q.id] === opt}
                        onChange={() => setQuizAnswers((prev) => ({ ...prev, [q.id]: opt }))}
                      />
                      <span className="font-mono">{opt}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
            ))}

            {quizResult && (
              <div
                role="status"
                className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-900"
              >
                Auto-graded score: <strong>{quizResult.scaledScore} / 20</strong> (
                {quizResult.earnedPoints}/{quizResult.totalPoints} raw points)
              </div>
            )}

            <button
              type="submit"
              className="w-full rounded-lg bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
            >
              Submit &amp; Auto-Grade Quiz
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
