export interface TimetableSlotRecord {
  id: string;
  dayOfWeek: number; // 0 = Sun ... 6 = Sat
  startTime: string; // HH:MM
  endTime: string; // HH:MM
  sectionName: string;
  subjectCode: string;
  subjectNameEn: string;
  teacherName: string;
  roomCode: string;
}

export interface TimetableClash {
  type: 'TEACHER_CLASH' | 'ROOM_CLASH' | 'SECTION_CLASH';
  message: string;
  conflictingSlotId: string;
}

export interface SubjectMarkItem {
  subjectCode: string;
  subjectNameEn: string;
  subjectNameAr: string;
  creditHours: number;
  marksObtained: number;
  maxMarks: number;
}

export interface ComputedSubjectMark extends SubjectMarkItem {
  percentage: number;
  gradeLetter: string;
  gpaPoints: number;
}

export interface AttendanceRecord {
  studentId: string;
  admissionNo: string;
  studentNameEn: string;
  studentNameAr: string;
  guardianPhone: string;
  status: 'PRESENT' | 'ABSENT' | 'LATE' | 'EXCUSED';
  checkInMethod: 'MANUAL' | 'QR_SCAN' | 'MOBILE';
  alertSent: boolean;
}

export interface OutboxMessageRecord {
  id: string;
  eventCode: string;
  channel: 'WHATSAPP' | 'SMS';
  recipient: string;
  body: string;
  status: 'QUEUED' | 'SENT';
  createdAt: string;
}

export interface BehaviorLogRecord {
  id: string;
  studentNameEn: string;
  logType: 'MERIT' | 'INFRACTION';
  severity: 'LOW' | 'MEDIUM' | 'HIGH';
  points: number;
  descriptionEn: string;
  parentNotified: boolean;
  createdAt: string;
}

export interface LessonPlanRecord {
  id: string;
  weekNumber: number;
  sectionName: string;
  subjectNameEn: string;
  teacherName: string;
  topicEn: string;
  topicAr: string;
  approvalStatus: 'DRAFT' | 'SUBMITTED' | 'APPROVED' | 'REVISION_REQUESTED';
}

export interface QuizQuestion {
  id: string;
  prompt: string;
  options: string[];
  correctOption: string;
  points: number;
}

export const DAY_LABELS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday'] as const;

function toMinutes(hhmm: string): number {
  const [h, m] = hhmm.split(':').map(Number);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return -1;
  return h * 60 + m;
}

export function detectTimetableClashes(
  candidate: Omit<TimetableSlotRecord, 'id'>,
  existingSlots: TimetableSlotRecord[],
): TimetableClash[] {
  const startMin = toMinutes(candidate.startTime);
  const endMin = toMinutes(candidate.endTime);
  if (startMin < 0 || endMin < 0 || endMin <= startMin) {
    return [
      {
        type: 'SECTION_CLASH',
        message: 'End time must be strictly after start time.',
        conflictingSlotId: 'invalid-time',
      },
    ];
  }

  const clashes: TimetableClash[] = [];
  const normRoom = candidate.roomCode.trim().toUpperCase();
  const normTeacher = candidate.teacherName.trim().toLowerCase();
  const normSection = candidate.sectionName.trim().toLowerCase();

  for (const slot of existingSlots) {
    if (slot.dayOfWeek !== candidate.dayOfWeek) continue;
    const slotStart = toMinutes(slot.startTime);
    const slotEnd = toMinutes(slot.endTime);
    const overlaps = startMin < slotEnd && endMin > slotStart;
    if (!overlaps) continue;

    if (slot.teacherName.trim().toLowerCase() === normTeacher) {
      clashes.push({
        type: 'TEACHER_CLASH',
        message: `Teacher ${slot.teacherName} is already booked (${slot.startTime}–${slot.endTime}, ${slot.sectionName}).`,
        conflictingSlotId: slot.id,
      });
    }
    if (slot.sectionName.trim().toLowerCase() === normSection) {
      clashes.push({
        type: 'SECTION_CLASH',
        message: `Section ${slot.sectionName} already has ${slot.subjectCode} (${slot.startTime}–${slot.endTime}).`,
        conflictingSlotId: slot.id,
      });
    }
    if (normRoom && slot.roomCode.trim().toUpperCase() === normRoom) {
      clashes.push({
        type: 'ROOM_CLASH',
        message: `Room ${normRoom} is already occupied (${slot.startTime}–${slot.endTime}, ${slot.sectionName}).`,
        conflictingSlotId: slot.id,
      });
    }
  }

  return clashes;
}

export function computeGradeAndGpa(percentage: number): {
  gradeLetter: string;
  gpaPoints: number;
} {
  const pct = Math.max(0, Math.min(100, percentage));
  if (pct >= 95) return { gradeLetter: 'A+', gpaPoints: 4.0 };
  if (pct >= 90) return { gradeLetter: 'A', gpaPoints: 3.75 };
  if (pct >= 85) return { gradeLetter: 'B+', gpaPoints: 3.5 };
  if (pct >= 80) return { gradeLetter: 'B', gpaPoints: 3.0 };
  if (pct >= 75) return { gradeLetter: 'C+', gpaPoints: 2.5 };
  if (pct >= 70) return { gradeLetter: 'C', gpaPoints: 2.0 };
  if (pct >= 60) return { gradeLetter: 'D', gpaPoints: 1.0 };
  return { gradeLetter: 'F', gpaPoints: 0.0 };
}

export function computeTermTranscript(items: SubjectMarkItem[]): {
  subjects: ComputedSubjectMark[];
  overallPercentage: number;
  termGpa: number;
  totalCredits: number;
  overallGradeLetter: string;
} {
  let sumObtained = 0;
  let sumMax = 0;
  let weightedGpa = 0;
  let totalCredits = 0;

  const subjects: ComputedSubjectMark[] = items.map((item) => {
    const safeMax = item.maxMarks > 0 ? item.maxMarks : 100;
    const safeObtained = Math.max(0, Math.min(safeMax, item.marksObtained));
    const percentage = Number(((safeObtained / safeMax) * 100).toFixed(2));
    const { gradeLetter, gpaPoints } = computeGradeAndGpa(percentage);

    sumObtained += safeObtained;
    sumMax += safeMax;
    weightedGpa += gpaPoints * item.creditHours;
    totalCredits += item.creditHours;

    return {
      ...item,
      marksObtained: safeObtained,
      percentage,
      gradeLetter,
      gpaPoints,
    };
  });

  const overallPercentage = sumMax > 0 ? Number(((sumObtained / sumMax) * 100).toFixed(2)) : 0;
  const termGpa = totalCredits > 0 ? Number((weightedGpa / totalCredits).toFixed(2)) : 0;
  const { gradeLetter: overallGradeLetter } = computeGradeAndGpa(overallPercentage);

  return {
    subjects,
    overallPercentage,
    termGpa,
    totalCredits: Number(totalCredits.toFixed(2)),
    overallGradeLetter,
  };
}

export function buildAbsenceAlertsForRegister(
  records: AttendanceRecord[],
  attendanceDate: string,
  locale: 'ar' | 'en',
): { updatedRecords: AttendanceRecord[]; newAlerts: OutboxMessageRecord[] } {
  const newAlerts: OutboxMessageRecord[] = [];
  const updatedRecords = records.map((rec) => {
    if ((rec.status === 'ABSENT' || rec.status === 'LATE') && !rec.alertSent) {
      const name = locale === 'ar' ? rec.studentNameAr : rec.studentNameEn;
      const statusText =
        locale === 'ar'
          ? rec.status === 'ABSENT'
            ? 'غائب'
            : 'متأخر'
          : rec.status === 'ABSENT'
            ? 'Absent'
            : 'Late';
      const body =
        locale === 'ar'
          ? `ولي الأمر الفاضل، نود إشعاركم بأن الطالب/ة ${name} تم تسجيله ${statusText} اليوم (${attendanceDate}).`
          : `Dear Parent, ${name} was marked ${statusText} today (${attendanceDate}). Please contact the school administration if excused.`;

      newAlerts.push({
        id: `out-${rec.studentId}-${attendanceDate}`,
        eventCode: 'ABSENCE_ALERT',
        channel: 'WHATSAPP',
        recipient: rec.guardianPhone,
        body,
        status: 'QUEUED',
        createdAt: `${attendanceDate} 08:15`,
      });
      return { ...rec, alertSent: true };
    }
    return rec;
  });

  return { updatedRecords, newAlerts };
}

export function autoGradeQuiz(
  questions: QuizQuestion[],
  answers: Record<string, string>,
  maxScore: number,
): { earnedPoints: number; totalPoints: number; scaledScore: number } {
  let totalPoints = 0;
  let earnedPoints = 0;
  for (const q of questions) {
    totalPoints += q.points;
    if (answers[q.id] === q.correctOption) {
      earnedPoints += q.points;
    }
  }
  const scaledScore =
    totalPoints > 0 ? Number(((earnedPoints / totalPoints) * maxScore).toFixed(2)) : 0;
  return { earnedPoints, totalPoints, scaledScore };
}
