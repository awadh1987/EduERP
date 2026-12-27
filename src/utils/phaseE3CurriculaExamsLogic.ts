import {
  PHASE8_SEPARATED_GRADES,
  type EducationStageCode,
  type SeparatedGradeSectionRow,
} from './phase8BudgetEquityLogic';
import {
  buildDocumentVerificationToken,
  type ManagedDocumentRecord,
} from './phaseE2WorkspaceLogic';

// ---------------------------------------------------------------------------
// 1. Scientific Curricula & Role-Scoped Control Panels
// ---------------------------------------------------------------------------
export type CurriculumFrameworkType = 'NATIONAL' | 'IB' | 'BRITISH' | 'AMERICAN' | 'CUSTOM';
export type CurriculumControlRole = 'MINISTRY_AUDITOR' | 'PRINCIPAL_HOD' | 'TEACHER' | 'PARENT_STUDENT';
export type CurriculumUnitStatus = 'DRAFT' | 'PENDING_HOD_APPROVAL' | 'APPROVED' | 'PUBLISHED';

export interface CurriculumFrameworkRecord {
  id: string;
  code: string;
  frameworkType: CurriculumFrameworkType;
  nameAr: string;
  nameEn: string;
  authorityAr: string;
  authorityEn: string;
  sectorScope: 'BOTH' | 'PRIVATE' | 'PUBLIC';
}

export interface LearningOutcomeRecord {
  id: string;
  code: string;
  titleAr: string;
  titleEn: string;
  bloomLevel: 'REMEMBER' | 'UNDERSTAND' | 'APPLY' | 'ANALYZE' | 'EVALUATE' | 'CREATE';
  masteryPct: number;
  linkedLmsLessonId: string;
  linkedQuestionTag: string;
}

export interface CurriculumUnitRecord {
  id: string;
  unitNo: number;
  titleAr: string;
  titleEn: string;
  weekRange: string;
  plannedHours: number;
  deliveredHours: number;
  status: CurriculumUnitStatus;
  makerId: string;
  makerNameEn: string;
  makerNameAr: string;
  checkerId?: string;
  checkerNameEn?: string;
  checkerNameAr?: string;
  approvedAt?: string;
  lmsCourseId: string;
  studyPacketUrl: string;
  outcomes: LearningOutcomeRecord[];
}

export interface CurriculumRecord {
  id: string;
  code: string;
  frameworkId: string;
  frameworkType: CurriculumFrameworkType;
  stageCode: EducationStageCode;
  gradeCode: string;
  gradeLabelEn: string;
  gradeLabelAr: string;
  subjectCode: string;
  subjectEn: string;
  subjectAr: string;
  sector: 'PRIVATE' | 'PUBLIC';
  academicYear: string;
  units: CurriculumUnitRecord[];
}

export interface StageComplianceRow {
  stageCode: EducationStageCode;
  stageLabelEn: string;
  stageLabelAr: string;
  totalCurricula: number;
  totalUnits: number;
  approvedUnits: number;
  pacingCoveragePct: number;
  avgMasteryPct: number;
  complianceStatus: 'COMPLIANT' | 'ON_TRACK' | 'ATTENTION';
}

const STAGE_META: Record<EducationStageCode, { en: string; ar: string }> = {
  PRE_K: { en: 'Pre-0 & Kindergarten', ar: 'التمهيدي ورياض الأطفال' },
  PRIMARY: { en: 'Primary (G1–G6)', ar: 'الابتدائية (1–6)' },
  PREP: { en: 'Preparatory (G7–G9)', ar: 'الإعدادية (7–9)' },
  SECONDARY: { en: 'Secondary (G10–G12)', ar: 'الثانوية (10–12)' },
  COLLEGE: { en: 'College / BSc (Y1–Y4)', ar: 'الكلية والبكالوريوس' },
  POSTGRAD: { en: 'Postgraduate (Dip / MSc / PhD)', ar: 'الدراسات العليا' },
};

export function computeCurriculumComplianceHeatmap(
  curricula: CurriculumRecord[],
  stageFilter: EducationStageCode | 'ALL' = 'ALL',
): StageComplianceRow[] {
  const stages: EducationStageCode[] =
    stageFilter === 'ALL'
      ? ['PRE_K', 'PRIMARY', 'PREP', 'SECONDARY', 'COLLEGE', 'POSTGRAD']
      : [stageFilter];

  return stages.map((stageCode) => {
    const scoped = curricula.filter((c) => c.stageCode === stageCode);
    const units = scoped.flatMap((c) => c.units);
    const approvedUnits = units.filter(
      (u) => u.status === 'APPROVED' || u.status === 'PUBLISHED',
    ).length;
    const totalPlanned = units.reduce((acc, u) => acc + u.plannedHours, 0);
    const totalDelivered = units.reduce((acc, u) => acc + Math.min(u.deliveredHours, u.plannedHours), 0);
    const pacingCoveragePct =
      totalPlanned > 0 ? Math.round((totalDelivered / totalPlanned) * 100) : 0;

    const outcomes = units.flatMap((u) => u.outcomes);
    const avgMasteryPct =
      outcomes.length > 0
        ? Math.round(outcomes.reduce((acc, o) => acc + o.masteryPct, 0) / outcomes.length)
        : 0;

    const complianceScore = Math.round(pacingCoveragePct * 0.55 + avgMasteryPct * 0.45);
    const complianceStatus: StageComplianceRow['complianceStatus'] =
      complianceScore >= 82 ? 'COMPLIANT' : complianceScore >= 65 ? 'ON_TRACK' : 'ATTENTION';

    return {
      stageCode,
      stageLabelEn: STAGE_META[stageCode].en,
      stageLabelAr: STAGE_META[stageCode].ar,
      totalCurricula: scoped.length,
      totalUnits: units.length,
      approvedUnits,
      pacingCoveragePct,
      avgMasteryPct,
      complianceStatus,
    };
  });
}

export function approveCurriculumUnitMakerChecker(
  unit: CurriculumUnitRecord,
  checkerActorId: string,
  checkerNameEn: string,
  checkerNameAr: string,
): { ok: boolean; errorEn?: string; errorAr?: string; updatedUnit?: CurriculumUnitRecord } {
  if (!checkerActorId.trim()) {
    return {
      ok: false,
      errorEn: 'Checker identity is required for Maker-Checker sign-off.',
      errorAr: 'هوية المُعتمد مطلوبة لتوقيع الاعتماد الثنائي.',
    };
  }
  if (checkerActorId.trim() === unit.makerId.trim()) {
    return {
      ok: false,
      errorEn: 'Maker-Checker violation: author cannot approve their own curriculum unit.',
      errorAr: 'مخالفة مبدأ المُعد والمُعتمد: لا يمكن لمُعد الوحدة اعتمادها بنفسه.',
    };
  }
  if (unit.status !== 'PENDING_HOD_APPROVAL' && unit.status !== 'DRAFT') {
    return {
      ok: false,
      errorEn: `Unit is already ${unit.status}.`,
      errorAr: `الوحدة بالفعل في حالة ${unit.status}.`,
    };
  }
  return {
    ok: true,
    updatedUnit: {
      ...unit,
      status: 'APPROVED',
      checkerId: checkerActorId,
      checkerNameEn,
      checkerNameAr,
      approvedAt: '2026-12-26 11:45 UTC',
    },
  };
}

export function recordTeacherPacingProgress(
  unit: CurriculumUnitRecord,
  additionalHours: number,
  outcomeMasteryBumpPct = 4,
): CurriculumUnitRecord {
  const safeAdd = Math.max(0, Math.min(additionalHours, 20));
  const nextDelivered = Math.min(unit.plannedHours, unit.deliveredHours + safeAdd);
  return {
    ...unit,
    deliveredHours: nextDelivered,
    outcomes: unit.outcomes.map((o) => ({
      ...o,
      masteryPct: Math.min(100, o.masteryPct + outcomeMasteryBumpPct),
    })),
  };
}

// ---------------------------------------------------------------------------
// 2. Remote Exams & Proctoring Suite (All 35 Separated Grade Entries)
// ---------------------------------------------------------------------------
export type ProctoringTier =
  | 'LIGHT_GUIDED'
  | 'BROWSER_LOCK_TELEMETRY'
  | 'STRICT_IDENTITY_SEB';

export interface GradeProctoringPolicyRow {
  entryKey: string;
  seq: number;
  stageCode: EducationStageCode;
  gradeCode: string;
  sectionCode: string;
  genderScope: 'MALE' | 'FEMALE' | 'MIXED';
  gradeNameEn: string;
  gradeNameAr: string;
  proctoringTier: ProctoringTier;
  requireFullscreen: boolean;
  requireSafeExamBrowser: boolean;
  requireWebcamIdCheck: boolean;
  maxTabSwitches: number;
  disconnectGraceMinutes: number;
  defaultIepExtraPct: number;
  publicMinistryExemption: boolean;
  requireFeeClearance: boolean;
}

export function resolveDefaultProctoringPolicyForGrade(
  row: SeparatedGradeSectionRow,
  sector: 'PRIVATE' | 'PUBLIC',
): GradeProctoringPolicyRow {
  const isLight = row.stageCode === 'PRE_K' || row.stageCode === 'PRIMARY';
  const isStrict = row.stageCode === 'COLLEGE' || row.stageCode === 'POSTGRAD';
  const proctoringTier: ProctoringTier = isLight
    ? 'LIGHT_GUIDED'
    : isStrict
      ? 'STRICT_IDENTITY_SEB'
      : 'BROWSER_LOCK_TELEMETRY';

  return {
    entryKey: `${row.gradeCode}::${row.sectionCode}`,
    seq: row.seq,
    stageCode: row.stageCode,
    gradeCode: row.gradeCode,
    sectionCode: row.sectionCode,
    genderScope: row.genderScope,
    gradeNameEn: `${row.nameEn} · ${row.sectionCode}`,
    gradeNameAr: `${row.nameAr} · ${row.sectionCode}`,
    proctoringTier,
    requireFullscreen: !isLight,
    requireSafeExamBrowser: isStrict,
    requireWebcamIdCheck: isStrict,
    maxTabSwitches: isLight ? 5 : isStrict ? 1 : 2,
    disconnectGraceMinutes: isLight ? 10 : isStrict ? 5 : 7,
    defaultIepExtraPct: isLight ? 50 : 25,
    publicMinistryExemption: sector === 'PUBLIC',
    requireFeeClearance: sector === 'PRIVATE',
  };
}

export function buildAll35GradeProctoringPolicies(
  sector: 'PRIVATE' | 'PUBLIC' = 'PRIVATE',
): GradeProctoringPolicyRow[] {
  return PHASE8_SEPARATED_GRADES.map((row) =>
    resolveDefaultProctoringPolicyForGrade(row, sector),
  );
}

export function evaluateExamFeeEligibility(params: {
  sector: 'PRIVATE' | 'PUBLIC';
  balanceDueYer: number;
  hasMinistryGrant: boolean;
  requireFeeClearance: boolean;
}): {
  eligible: boolean;
  fundingTag: 'MINISTRY_GRANT' | 'PUBLIC_EXEMPT' | 'FEE_CLEARED' | 'BALANCE_HOLD';
  reasonEn: string;
  reasonAr: string;
} {
  if (params.sector === 'PUBLIC') {
    return {
      eligible: true,
      fundingTag: 'PUBLIC_EXEMPT',
      reasonEn: 'Public school ministry exemption applied — exam permit auto-cleared.',
      reasonAr: 'إعفاء وزاري للمدارس الحكومية — تصريح الاختبار معتمد تلقائياً.',
    };
  }
  if (params.hasMinistryGrant) {
    return {
      eligible: true,
      fundingTag: 'MINISTRY_GRANT',
      reasonEn: 'Covered by Ministry Grant — tuition clearance bypassed.',
      reasonAr: 'مشمول بالمنحة الوزارية — معفى من شرط تسوية الرسوم.',
    };
  }
  if (!params.requireFeeClearance || params.balanceDueYer <= 0) {
    return {
      eligible: true,
      fundingTag: 'FEE_CLEARED',
      reasonEn: 'Tuition & retake fee clearance verified.',
      reasonAr: 'تم التحقق من تسوية الرسوم الدراسية ورسوم الإعادة.',
    };
  }
  return {
    eligible: false,
    fundingTag: 'BALANCE_HOLD',
    reasonEn: `Outstanding balance (${params.balanceDueYer.toLocaleString('en-US')} YER) requires Finance clearance or Ministry Grant.`,
    reasonAr: `يوجد رصيد مستحق (${params.balanceDueYer.toLocaleString('en-US')} ر.ي) يتطلب موافقة المالية أو منحة وزارية.`,
  };
}

// Deterministic FNV-1a + Mulberry32 shuffle per (student + exam session)
export function buildDeterministicShuffledOrder<T>(items: T[], seedKey: string): T[] {
  let h = 2166136261;
  for (let i = 0; i < seedKey.length; i += 1) {
    h ^= seedKey.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  let state = h >>> 0;
  const nextRand = () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const copy = [...items];
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(nextRand() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}

export function evaluateServerExamTimer(params: {
  durationMinutes: number;
  iepExtraMinutes: number;
  graceMinutes: number;
  elapsedSeconds: number;
}): {
  baseAllowedSeconds: number;
  totalWithGraceSeconds: number;
  remainingSeconds: number;
  inGracePeriod: boolean;
  expired: boolean;
  formattedRemaining: string;
} {
  const baseAllowedSeconds = Math.max(60, (params.durationMinutes + params.iepExtraMinutes) * 60);
  const totalWithGraceSeconds = baseAllowedSeconds + Math.max(0, params.graceMinutes) * 60;
  const elapsed = Math.max(0, Math.floor(params.elapsedSeconds));
  const rawRemaining = Math.max(0, baseAllowedSeconds - elapsed);
  const inGracePeriod = elapsed > baseAllowedSeconds && elapsed <= totalWithGraceSeconds;
  const expired = elapsed > totalWithGraceSeconds;

  const displaySeconds = inGracePeriod
    ? Math.max(0, totalWithGraceSeconds - elapsed)
    : rawRemaining;
  const mins = Math.floor(displaySeconds / 60);
  const secs = displaySeconds % 60;
  const formattedRemaining = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;

  return {
    baseAllowedSeconds,
    totalWithGraceSeconds,
    remainingSeconds: rawRemaining,
    inGracePeriod,
    expired,
    formattedRemaining,
  };
}

const UUID_V4_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export function validateUuidV4IdempotencyKey(key: string): boolean {
  return UUID_V4_RE.test((key || '').trim());
}

export function generateUuidV4(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = Math.floor(Math.random() * 16);
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

// ---------------------------------------------------------------------------
// 3. Live Proctor Attempts, Maker-Checker Incident Review & Gradebook Sync
// ---------------------------------------------------------------------------
export type ProctorAttemptStatus =
  | 'IN_PROGRESS'
  | 'DISCONNECT_GRACE'
  | 'SUBMITTED'
  | 'FLAGGED'
  | 'CLEARED'
  | 'INVALIDATED';

export interface ProctorAttemptRecord {
  id: string;
  sessionId: string;
  examCode: string;
  studentNo: string;
  studentNameEn: string;
  studentNameAr: string;
  gradeCode: string;
  proctoringTier: ProctoringTier;
  status: ProctorAttemptStatus;
  iepExtraMinutes: number;
  answeredCount: number;
  totalQuestions: number;
  tabSwitchCount: number;
  disconnectCount: number;
  scorePct: number | null;
  flaggedByActorId?: string;
  flagReasonEn?: string;
  flagReasonAr?: string;
  reviewerActorId?: string;
  reviewRationale?: string;
  lastCheckpointAt: string;
  idempotencyKey?: string;
  syncedToGradebook: boolean;
}

export interface RemoteExamSessionRecord {
  id: string;
  examCode: string;
  titleEn: string;
  titleAr: string;
  gradeCode: string;
  sectionCode: string;
  subjectEn: string;
  subjectAr: string;
  proctoringTier: ProctoringTier;
  durationMinutes: number;
  graceMinutes: number;
  windowLabelEn: string;
  windowLabelAr: string;
  createdByActorId: string;
  status: 'SCHEDULED' | 'LIVE' | 'CLOSED' | 'GRADEBOOK_SYNCED';
  totalQuestions: number;
}

export function reviewFlaggedAttemptMakerChecker(
  attempt: ProctorAttemptRecord,
  checkerActorId: string,
  decision: 'CLEAR_AND_ACCEPT' | 'CONFIRM_INVALIDATION',
  rationale: string,
): { ok: boolean; errorEn?: string; errorAr?: string; updatedAttempt?: ProctorAttemptRecord } {
  if (attempt.status !== 'FLAGGED') {
    return {
      ok: false,
      errorEn: 'Only FLAGGED attempts require Maker-Checker incident review.',
      errorAr: 'فقط المحاولات المُعلّمة تتطلب مراجعة الحوادث الثنائية.',
    };
  }
  if (!checkerActorId.trim() || checkerActorId.trim() === (attempt.flaggedByActorId || '').trim()) {
    return {
      ok: false,
      errorEn: 'Maker-Checker violation: the proctor who raised the flag cannot adjudicate it.',
      errorAr: 'مخالفة مبدأ المُعد والمُعتمد: لا يمكن للمراقب الذي رفع البلاغ البت فيه.',
    };
  }
  if ((rationale || '').trim().length < 8) {
    return {
      ok: false,
      errorEn: 'Provide at least 8 characters of audit rationale.',
      errorAr: 'يرجى إدخال مبرر تدقيقي لا يقل عن 8 أحرف.',
    };
  }

  return {
    ok: true,
    updatedAttempt: {
      ...attempt,
      status: decision === 'CLEAR_AND_ACCEPT' ? 'CLEARED' : 'INVALIDATED',
      reviewerActorId: checkerActorId,
      reviewRationale: rationale.trim(),
    },
  };
}

export function syncSessionToGradebookMakerChecker(
  session: RemoteExamSessionRecord,
  attempts: ProctorAttemptRecord[],
  checkerActorId: string,
): {
  ok: boolean;
  errorEn?: string;
  errorAr?: string;
  syncedCount?: number;
  webhookEvent?: {
    eventType: 'EXAM_RESULT_PUBLISHED';
    examCode: string;
    syncedCount: number;
    hmacAlgorithm: 'HMAC-SHA256';
  };
} {
  if (!checkerActorId.trim() || checkerActorId.trim() === session.createdByActorId.trim()) {
    return {
      ok: false,
      errorEn: 'Maker-Checker violation: exam author cannot approve final gradebook sync.',
      errorAr: 'مخالفة مبدأ المُعد والمُعتمد: لا يمكن لمنشئ الاختبار اعتماد ترحيل الدرجات بنفسه.',
    };
  }
  const sessionAttempts = attempts.filter((a) => a.sessionId === session.id);
  const pendingFlags = sessionAttempts.filter((a) => a.status === 'FLAGGED');
  if (pendingFlags.length > 0) {
    return {
      ok: false,
      errorEn: `Resolve ${pendingFlags.length} flagged attempt(s) before gradebook sync.`,
      errorAr: `يجب البت في ${pendingFlags.length} محاولة مُعلّمة قبل الترحيل إلى سجل الدرجات.`,
    };
  }
  const eligible = sessionAttempts.filter(
    (a) => (a.status === 'SUBMITTED' || a.status === 'CLEARED') && a.scorePct !== null,
  );
  if (eligible.length === 0) {
    return {
      ok: false,
      errorEn: 'No graded attempts ready to sync.',
      errorAr: 'لا توجد محاولات مُصحّحة جاهزة للترحيل.',
    };
  }
  return {
    ok: true,
    syncedCount: eligible.length,
    webhookEvent: {
      eventType: 'EXAM_RESULT_PUBLISHED',
      examCode: session.examCode,
      syncedCount: eligible.length,
      hmacAlgorithm: 'HMAC-SHA256',
    },
  };
}

export function buildExamAdmissionPermitRecord(params: {
  tenantSlug: string;
  schoolNameAr: string;
  schoolNameEn: string;
  examCode: string;
  examTitleAr: string;
  examTitleEn: string;
  studentNo: string;
  studentNameAr: string;
  studentNameEn: string;
  gradeCode: string;
  seatNo: string;
  iepExtraMinutes: number;
}): ManagedDocumentRecord {
  const cleanStu = params.studentNo.replace(/[^A-Za-z0-9]/g, '').slice(-6).toUpperCase();
  const documentNo = `PRM-${params.examCode.slice(-6)}-${cleanStu}`;
  const verificationToken = buildDocumentVerificationToken(params.tenantSlug, documentNo);
  const iepNoteEn = params.iepExtraMinutes > 0 ? ` · IEP +${params.iepExtraMinutes}m` : '';
  const iepNoteAr = params.iepExtraMinutes > 0 ? ` · تسهيلات IEP +${params.iepExtraMinutes}د` : '';

  return {
    id: `permit-${documentNo.toLowerCase()}`,
    documentNo,
    docType: 'EXAM_ADMISSION_PERMIT',
    titleAr: `تصريح دخول اختبار إلكتروني — ${params.examTitleAr} (${params.gradeCode} · مقعد ${params.seatNo}${iepNoteAr})`,
    titleEn: `Official Remote Exam Admission Permit — ${params.examTitleEn} (${params.gradeCode} · Seat ${params.seatNo}${iepNoteEn})`,
    subjectLabelAr: `${params.studentNameAr} (${params.studentNo})`,
    subjectLabelEn: `${params.studentNameEn} (${params.studentNo})`,
    status: 'ISSUED',
    stampOverlayUrl: `/media/${params.tenantSlug}/branding/school-stamp.png`,
    signatureOverlayUrl: `/media/${params.tenantSlug}/branding/principal-sign.png`,
    verificationToken,
    pdfSha256Prefix: verificationToken.slice(-12).toLowerCase().padEnd(16, 'a'),
    issuedAt: '2026-12-26 11:45 UTC',
    schoolNameAr: params.schoolNameAr,
    schoolNameEn: params.schoolNameEn,
  };
}

// ---------------------------------------------------------------------------
// 4. Student Exam Runner Questions & Seeded Curricula / Sessions / Attempts
// ---------------------------------------------------------------------------
export interface RemoteExamQuestion {
  id: string;
  promptAr: string;
  promptEn: string;
  outcomeCode: string;
  points: number;
  options: Array<{ id: string; textAr: string; textEn: string }>;
  correctOptionId: string;
}

export const INITIAL_CURRICULUM_FRAMEWORKS: CurriculumFrameworkRecord[] = [
  {
    id: 'fw-national',
    code: 'NAT-YE-2026',
    frameworkType: 'NATIONAL',
    nameAr: 'الإطار الوطني الموحد للمناهج (وزارة التربية والتعليم)',
    nameEn: 'Unified National Curriculum Framework (Ministry of Education)',
    authorityAr: 'وزارة التربية والتعليم — الإدارة العامة للمناهج',
    authorityEn: 'Ministry of Education — General Directorate of Curricula',
    sectorScope: 'BOTH',
  },
  {
    id: 'fw-ib',
    code: 'IB-MYP-DP',
    frameworkType: 'IB',
    nameAr: 'برنامج البكالوريا الدولية (IB PYP / MYP / DP)',
    nameEn: 'International Baccalaureate (IB PYP / MYP / DP)',
    authorityAr: 'منظمة البكالوريا الدولية',
    authorityEn: 'International Baccalaureate Organization',
    sectorScope: 'PRIVATE',
  },
  {
    id: 'fw-british',
    code: 'CAIE-IGCSE',
    frameworkType: 'BRITISH',
    nameAr: 'منهج كامبريدج البريطاني (IGCSE / A-Level)',
    nameEn: 'Cambridge International (IGCSE / A-Level)',
    authorityAr: 'كامبريدج للتقييم الدولي',
    authorityEn: 'Cambridge Assessment International Education',
    sectorScope: 'PRIVATE',
  },
  {
    id: 'fw-american',
    code: 'US-CCSS-NGSS',
    frameworkType: 'AMERICAN',
    nameAr: 'المعايير الأمريكية المشتركة والعلوم (CCSS / NGSS)',
    nameEn: 'American Common Core & Next Gen Science (CCSS / NGSS)',
    authorityAr: 'مجلس الاعتماد الأمريكي',
    authorityEn: 'US Standards Consortium',
    sectorScope: 'PRIVATE',
  },
];

export const INITIAL_CURRICULA: CurriculumRecord[] = [
  {
    id: 'cur-pre0-lit',
    code: 'CUR-PRE0-EARLY',
    frameworkId: 'fw-national',
    frameworkType: 'NATIONAL',
    stageCode: 'PRE_K',
    gradeCode: 'PRE0',
    gradeLabelEn: 'Pre-0 / Nursery & KG',
    gradeLabelAr: 'التمهيدي المبكر ورياض الأطفال',
    subjectCode: 'EARLY-LIT',
    subjectEn: 'Early Literacy & Numeracy Readiness',
    subjectAr: 'التهيئة اللغوية والعددية المبكرة',
    sector: 'PRIVATE',
    academicYear: '2026-2027',
    units: [
      {
        id: 'u-pre0-1',
        unitNo: 1,
        titleAr: 'الوحدة 1: التمييز الصوتي والأرقام من 1 إلى 20',
        titleEn: 'Unit 1: Phonemic Awareness & Numbers 1–20',
        weekRange: 'W1–W6',
        plannedHours: 18,
        deliveredHours: 16,
        status: 'APPROVED',
        makerId: 'teacher-nora',
        makerNameEn: 'Ms. Nora Al-Ahmadi',
        makerNameAr: 'أ. نورة الأحمدي',
        checkerId: 'hod-academic',
        checkerNameEn: 'Dr. Samira Al-Mansoor',
        checkerNameAr: 'د. سميرة المنصور',
        approvedAt: '2026-11-12 08:30 UTC',
        lmsCourseId: 'course-g6-math',
        studyPacketUrl: '/media/future-academy-ye/curricula/pre0-unit1-packet.pdf',
        outcomes: [
          {
            id: 'lo-pre0-1',
            code: 'NAT.PRE0.LIT.01',
            titleAr: 'يميز الأصوات الأساسية للحروف العربية والإنجليزية',
            titleEn: 'Distinguishes foundational Arabic & English phonetic sounds',
            bloomLevel: 'REMEMBER',
            masteryPct: 91,
            linkedLmsLessonId: 'les-101',
            linkedQuestionTag: 'PRE0-PHONICS',
          },
        ],
      },
    ],
  },
  {
    id: 'cur-g6-math',
    code: 'CUR-G6-MATH',
    frameworkId: 'fw-national',
    frameworkType: 'NATIONAL',
    stageCode: 'PRIMARY',
    gradeCode: 'G6',
    gradeLabelEn: 'Grade 6 Primary (6-A / 6-B)',
    gradeLabelAr: 'الصف السادس ابتدائي (6-أ / 6-ب)',
    subjectCode: 'MATH-G6',
    subjectEn: 'Mathematics — Fractions, Ratios & Geometry',
    subjectAr: 'الرياضيات — الكسور والنسب والهندسة',
    sector: 'PRIVATE',
    academicYear: '2026-2027',
    units: [
      {
        id: 'u-g6-1',
        unitNo: 1,
        titleAr: 'الوحدة 1: العمليات على الكسور العشرية والنسب المئوية',
        titleEn: 'Unit 1: Operations on Decimals & Percentages',
        weekRange: 'W1–W5',
        plannedHours: 20,
        deliveredHours: 18,
        status: 'APPROVED',
        makerId: 'teacher-khaled',
        makerNameEn: 'Mr. Khaled Al-Yamani',
        makerNameAr: 'أ. خالد اليماني',
        checkerId: 'principal-ali',
        checkerNameEn: 'Dr. Ali Al-Haddad',
        checkerNameAr: 'د. علي الحداد',
        approvedAt: '2026-11-20 09:15 UTC',
        lmsCourseId: 'course-g6-math',
        studyPacketUrl: '/media/future-academy-ye/curricula/g6-math-unit1.pdf',
        outcomes: [
          {
            id: 'lo-g6-1',
            code: 'NAT.G6.M.01',
            titleAr: 'يحوّل بين الكسور الاعتيادية والعشرية والنسب المئوية بدقة',
            titleEn: 'Converts fluently between fractions, decimals, and percentages',
            bloomLevel: 'APPLY',
            masteryPct: 89,
            linkedLmsLessonId: 'les-101',
            linkedQuestionTag: 'G6-DECIMALS',
          },
          {
            id: 'lo-g6-2',
            code: 'NAT.G6.M.02',
            titleAr: 'يحل مسائل حياتية متعددة الخطوات حول النسبة والتناسب',
            titleEn: 'Solves multi-step real-world ratio and proportion problems',
            bloomLevel: 'ANALYZE',
            masteryPct: 84,
            linkedLmsLessonId: 'les-102',
            linkedQuestionTag: 'G6-RATIOS',
          },
        ],
      },
      {
        id: 'u-g6-2',
        unitNo: 2,
        titleAr: 'الوحدة 2: مساحة الأشكال المركبة والمجسمات الهندسية',
        titleEn: 'Unit 2: Area of Composite Figures & 3D Solids',
        weekRange: 'W6–W10',
        plannedHours: 16,
        deliveredHours: 10,
        status: 'PENDING_HOD_APPROVAL',
        makerId: 'teacher-khaled',
        makerNameEn: 'Mr. Khaled Al-Yamani',
        makerNameAr: 'أ. خالد اليماني',
        lmsCourseId: 'course-g6-math',
        studyPacketUrl: '/media/future-academy-ye/curricula/g6-math-unit2.pdf',
        outcomes: [
          {
            id: 'lo-g6-3',
            code: 'NAT.G6.M.03',
            titleAr: 'يحسب المساحة السطحية والحجم للمنشور والأسطوانة',
            titleEn: 'Calculates surface area and volume of prisms and cylinders',
            bloomLevel: 'APPLY',
            masteryPct: 78,
            linkedLmsLessonId: 'les-103',
            linkedQuestionTag: 'G6-GEOMETRY',
          },
        ],
      },
    ],
  },
  {
    id: 'cur-g9-sci',
    code: 'CUR-G9-SCI',
    frameworkId: 'fw-british',
    frameworkType: 'BRITISH',
    stageCode: 'PREP',
    gradeCode: 'G9',
    gradeLabelEn: 'Grade 9 Preparatory (9-A / 9-B)',
    gradeLabelAr: 'الصف التاسع إعدادي (9-أ / 9-ب)',
    subjectCode: 'SCI-G9',
    subjectEn: 'Integrated Physics & Chemistry (IGCSE Pre-Track)',
    subjectAr: 'الفيزياء والكيمياء المتكاملة (مسار IGCSE)',
    sector: 'PRIVATE',
    academicYear: '2026-2027',
    units: [
      {
        id: 'u-g9-1',
        unitNo: 1,
        titleAr: 'الوحدة 1: قوانين نيوتن للحركة والدوائر الكهربائية',
        titleEn: "Unit 1: Newton's Laws of Motion & Electric Circuits",
        weekRange: 'W1–W6',
        plannedHours: 24,
        deliveredHours: 21,
        status: 'APPROVED',
        makerId: 'teacher-reem',
        makerNameEn: 'Ms. Reem Al-Saggaf',
        makerNameAr: 'أ. ريم السقاف',
        checkerId: 'hod-stem',
        checkerNameEn: 'Dr. Tariq Al-Qadhi',
        checkerNameAr: 'د. طارق القاضي',
        approvedAt: '2026-12-01 11:00 UTC',
        lmsCourseId: 'course-g10-physics',
        studyPacketUrl: '/media/future-academy-ye/curricula/g9-sci-unit1.pdf',
        outcomes: [
          {
            id: 'lo-g9-1',
            code: 'CAIE.G9.P.04',
            titleAr: 'يطبق قانون أوم في دوائر التوالي والتوازي',
            titleEn: "Applies Ohm's Law across series and parallel circuits",
            bloomLevel: 'APPLY',
            masteryPct: 86,
            linkedLmsLessonId: 'les-201',
            linkedQuestionTag: 'G9-CIRCUITS',
          },
        ],
      },
    ],
  },
  {
    id: 'cur-g10-phys',
    code: 'CUR-G10-PHYS',
    frameworkId: 'fw-ib',
    frameworkType: 'IB',
    stageCode: 'SECONDARY',
    gradeCode: 'G10',
    gradeLabelEn: 'Grade 10 Secondary (10-A / 10-B)',
    gradeLabelAr: 'الصف الأول ثانوي (10-أ / 10-ب)',
    subjectCode: 'PHYS-10',
    subjectEn: 'Physics — Mechanics, Waves & Thermodynamics',
    subjectAr: 'الفيزياء — الميكانيكا والموجات والديناميكا الحرارية',
    sector: 'PRIVATE',
    academicYear: '2026-2027',
    units: [
      {
        id: 'u-g10-1',
        unitNo: 1,
        titleAr: 'الوحدة 1: الكينماتيكا والمقذوفات والتحليل المتجهي',
        titleEn: 'Unit 1: Kinematics, Projectiles & Vector Analysis',
        weekRange: 'W1–W7',
        plannedHours: 28,
        deliveredHours: 24,
        status: 'PENDING_HOD_APPROVAL',
        makerId: 'teacher-reem',
        makerNameEn: 'Ms. Reem Al-Saggaf',
        makerNameAr: 'أ. ريم السقاف',
        lmsCourseId: 'course-g10-physics',
        studyPacketUrl: '/media/future-academy-ye/curricula/g10-phys-unit1.pdf',
        outcomes: [
          {
            id: 'lo-g10-1',
            code: 'IB.MYP.P10.01',
            titleAr: 'يحلل حركة المقذوفات في بُعدين باستخدام مركبات السرعة',
            titleEn: 'Analyzes 2D projectile motion using orthogonal velocity vectors',
            bloomLevel: 'ANALYZE',
            masteryPct: 82,
            linkedLmsLessonId: 'les-202',
            linkedQuestionTag: 'G10-KINEMATICS',
          },
        ],
      },
    ],
  },
  {
    id: 'cur-col-cs',
    code: 'CUR-COL-Y2-ALG',
    frameworkId: 'fw-american',
    frameworkType: 'AMERICAN',
    stageCode: 'COLLEGE',
    gradeCode: 'COL-Y2',
    gradeLabelEn: 'College Year 2 (Sophomore)',
    gradeLabelAr: 'بكالوريوس — سنة ثانية',
    subjectCode: 'CS-204',
    subjectEn: 'Data Structures & Distributed Algorithms',
    subjectAr: 'هياكل البيانات والخوارزميات الموزعة',
    sector: 'PRIVATE',
    academicYear: '2026-2027',
    units: [
      {
        id: 'u-col-1',
        unitNo: 1,
        titleAr: 'الوحدة 1: الأشجار المتوازنة وخوارزميات الرسم البياني',
        titleEn: 'Unit 1: Balanced Trees & Graph Shortest-Path Algorithms',
        weekRange: 'W1–W8',
        plannedHours: 32,
        deliveredHours: 28,
        status: 'APPROVED',
        makerId: 'prof-majed',
        makerNameEn: 'Dr. Majed Al-Baidhani',
        makerNameAr: 'د. ماجد البيضاني',
        checkerId: 'dean-computing',
        checkerNameEn: 'Prof. Faisal Al-Khatib',
        checkerNameAr: 'أ.د. فيصل الخطيب',
        approvedAt: '2026-12-08 14:20 UTC',
        lmsCourseId: 'course-col-cs',
        studyPacketUrl: '/media/future-academy-ye/curricula/col-cs204-unit1.pdf',
        outcomes: [
          {
            id: 'lo-col-1',
            code: 'ACM.CS204.01',
            titleAr: 'يقيم التعقيد الزمني لخوارزميات ديكسترا وبيلمان-فورد',
            titleEn: 'Evaluates asymptotic complexity of Dijkstra and Bellman-Ford',
            bloomLevel: 'EVALUATE',
            masteryPct: 87,
            linkedLmsLessonId: 'les-301',
            linkedQuestionTag: 'COL-GRAPHS',
          },
        ],
      },
    ],
  },
  {
    id: 'cur-pg-msc',
    code: 'CUR-PG-MSC-RES',
    frameworkId: 'fw-national',
    frameworkType: 'NATIONAL',
    stageCode: 'POSTGRAD',
    gradeCode: 'PG-MSC',
    gradeLabelEn: "Master's Program (MSc) & PhD",
    gradeLabelAr: 'برنامج الماجستير والدكتوراه',
    subjectCode: 'RES-701',
    subjectEn: 'Quantitative Research Methodology & Statistical Inference',
    subjectAr: 'مناهج البحث الكمي والاستدلال الإحصائي',
    sector: 'PRIVATE',
    academicYear: '2026-2027',
    units: [
      {
        id: 'u-pg-1',
        unitNo: 1,
        titleAr: 'الوحدة 1: النمذجة البايزية وتصميم التجارب المحكمة',
        titleEn: 'Unit 1: Bayesian Modeling & Controlled Experimental Design',
        weekRange: 'W1–W8',
        plannedHours: 30,
        deliveredHours: 26,
        status: 'APPROVED',
        makerId: 'prof-majed',
        makerNameEn: 'Dr. Majed Al-Baidhani',
        makerNameAr: 'د. ماجد البيضاني',
        checkerId: 'dean-postgrad',
        checkerNameEn: 'Prof. Amal Al-Zubairi',
        checkerNameAr: 'أ.د. أمل الزبيري',
        approvedAt: '2026-12-10 10:05 UTC',
        lmsCourseId: 'course-col-cs',
        studyPacketUrl: '/media/future-academy-ye/curricula/pg-res701-unit1.pdf',
        outcomes: [
          {
            id: 'lo-pg-1',
            code: 'PG.RES701.02',
            titleAr: 'يصمم دراسة تجريبية مضبوطة مع تحليل القوة الإحصائية',
            titleEn: 'Designs a controlled empirical study with statistical power analysis',
            bloomLevel: 'CREATE',
            masteryPct: 90,
            linkedLmsLessonId: 'les-401',
            linkedQuestionTag: 'PG-BAYESIAN',
          },
        ],
      },
    ],
  },
];

export const INITIAL_REMOTE_EXAM_SESSIONS: RemoteExamSessionRecord[] = [
  {
    id: 'sess-g6-math',
    examCode: 'EXM-2026-G6-MATH',
    titleEn: 'Term 1 Mathematics Remote Assessment',
    titleAr: 'اختبار الرياضيات الفصلي عن بُعد',
    gradeCode: 'G6',
    sectionCode: '6-B',
    subjectEn: 'Mathematics',
    subjectAr: 'الرياضيات',
    proctoringTier: 'LIGHT_GUIDED',
    durationMinutes: 45,
    graceMinutes: 10,
    windowLabelEn: 'Live Now · Closes 14:00 UTC',
    windowLabelAr: 'مفتوح الآن · يغلق 14:00 UTC',
    createdByActorId: 'teacher-khaled',
    status: 'LIVE',
    totalQuestions: 6,
  },
  {
    id: 'sess-g10-phys',
    examCode: 'EXM-2026-G10-PHYS',
    titleEn: 'Grade 10 Physics Midterm (Browser Lock)',
    titleAr: 'اختبار منتصف الفصل — فيزياء الصف العاشر (قفل المتصفح)',
    gradeCode: 'G10',
    sectionCode: '10-A',
    subjectEn: 'Physics',
    subjectAr: 'الفيزياء',
    proctoringTier: 'BROWSER_LOCK_TELEMETRY',
    durationMinutes: 60,
    graceMinutes: 7,
    windowLabelEn: 'Live Now · Closes 15:30 UTC',
    windowLabelAr: 'مفتوح الآن · يغلق 15:30 UTC',
    createdByActorId: 'teacher-reem',
    status: 'LIVE',
    totalQuestions: 20,
  },
  {
    id: 'sess-col-cs204',
    examCode: 'EXM-2026-COL-CS204',
    titleEn: 'CS-204 Algorithms Final (Strict Identity + SEB)',
    titleAr: 'نهائي الخوارزميات CS-204 (هوية مشددة + SEB)',
    gradeCode: 'COL-Y2',
    sectionCode: 'Y2-A',
    subjectEn: 'Distributed Algorithms',
    subjectAr: 'الخوارزميات الموزعة',
    proctoringTier: 'STRICT_IDENTITY_SEB',
    durationMinutes: 90,
    graceMinutes: 5,
    windowLabelEn: 'Scheduled · Tomorrow 08:00 UTC',
    windowLabelAr: 'مجدول · غداً 08:00 UTC',
    createdByActorId: 'prof-majed',
    status: 'SCHEDULED',
    totalQuestions: 30,
  },
];

export const INITIAL_PROCTOR_ATTEMPTS: ProctorAttemptRecord[] = [
  {
    id: 'att-101',
    sessionId: 'sess-g10-phys',
    examCode: 'EXM-2026-G10-PHYS',
    studentNo: 'STU-2026-101',
    studentNameEn: 'Ahmed Mansour Al-Qahtani',
    studentNameAr: 'أحمد منصور القحطاني',
    gradeCode: 'G10',
    proctoringTier: 'BROWSER_LOCK_TELEMETRY',
    status: 'FLAGGED',
    iepExtraMinutes: 0,
    answeredCount: 18,
    totalQuestions: 20,
    tabSwitchCount: 3,
    disconnectCount: 1,
    scorePct: 88,
    flaggedByActorId: 'proctor-saeed',
    flagReasonEn: 'Exceeded tab-switch threshold (3/2) during Question 14; brief network drop.',
    flagReasonAr: 'تجاوز حد تبديل التبويبات (3 من 2) عند السؤال 14 مع انقطاع لحظي للشبكة.',
    lastCheckpointAt: '11:39:12 UTC',
    idempotencyKey: '550e8400-e29b-41d4-a716-446655440101',
    syncedToGradebook: false,
  },
  {
    id: 'att-102',
    sessionId: 'sess-g10-phys',
    examCode: 'EXM-2026-G10-PHYS',
    studentNo: 'STU-2026-102',
    studentNameEn: 'Sara Ali Al-Hashimi',
    studentNameAr: 'سارة علي الهاشمي',
    gradeCode: 'G10',
    proctoringTier: 'BROWSER_LOCK_TELEMETRY',
    status: 'SUBMITTED',
    iepExtraMinutes: 15,
    answeredCount: 20,
    totalQuestions: 20,
    tabSwitchCount: 0,
    disconnectCount: 0,
    scorePct: 95,
    lastCheckpointAt: '11:34:05 UTC',
    idempotencyKey: '550e8400-e29b-41d4-a716-446655440102',
    syncedToGradebook: false,
  },
  {
    id: 'att-103',
    sessionId: 'sess-g6-math',
    examCode: 'EXM-2026-G6-MATH',
    studentNo: 'ADM-2026-0041',
    studentNameEn: 'Salma Abdullah Al-Yafei',
    studentNameAr: 'سلمى عبدالله اليافعي',
    gradeCode: 'G6',
    proctoringTier: 'LIGHT_GUIDED',
    status: 'IN_PROGRESS',
    iepExtraMinutes: 15,
    answeredCount: 4,
    totalQuestions: 6,
    tabSwitchCount: 0,
    disconnectCount: 0,
    scorePct: null,
    lastCheckpointAt: '11:42:18 UTC',
    syncedToGradebook: false,
  },
  {
    id: 'att-104',
    sessionId: 'sess-g6-math',
    examCode: 'EXM-2026-G6-MATH',
    studentNo: 'ADM-2026-0052',
    studentNameEn: 'Omar Khalid Al-Saleh',
    studentNameAr: 'عمر خالد الصالح',
    gradeCode: 'G6',
    proctoringTier: 'LIGHT_GUIDED',
    status: 'SUBMITTED',
    iepExtraMinutes: 0,
    answeredCount: 6,
    totalQuestions: 6,
    tabSwitchCount: 0,
    disconnectCount: 0,
    scorePct: 92,
    lastCheckpointAt: '11:28:40 UTC',
    idempotencyKey: '550e8400-e29b-41d4-a716-446655440104',
    syncedToGradebook: false,
  },
];

export const INITIAL_STUDENT_EXAM_QUESTIONS: RemoteExamQuestion[] = [
  {
    id: 'q-1',
    outcomeCode: 'NAT.G6.M.01',
    points: 20,
    promptAr: 'ما النسبة المئوية المكافئة للكسر الاعتيادي 3/4؟',
    promptEn: 'Which percentage is equivalent to the fraction 3/4?',
    options: [
      { id: 'a', textAr: '65%', textEn: '65%' },
      { id: 'b', textAr: '75%', textEn: '75%' },
      { id: 'c', textAr: '80%', textEn: '80%' },
      { id: 'd', textAr: '85%', textEn: '85%' },
    ],
    correctOptionId: 'b',
  },
  {
    id: 'q-2',
    outcomeCode: 'NAT.G6.M.01',
    points: 20,
    promptAr: 'إذا كان سعر كتاب 4,000 ر.ي وعليه خصم 15%، فما السعر بعد الخصم؟',
    promptEn: 'A textbook costs 4,000 YER with a 15% discount. What is the final price?',
    options: [
      { id: 'a', textAr: '3,200 ر.ي', textEn: '3,200 YER' },
      { id: 'b', textAr: '3,400 ر.ي', textEn: '3,400 YER' },
      { id: 'c', textAr: '3,600 ر.ي', textEn: '3,600 YER' },
      { id: 'd', textAr: '3,850 ر.ي', textEn: '3,850 YER' },
    ],
    correctOptionId: 'b',
  },
  {
    id: 'q-3',
    outcomeCode: 'NAT.G6.M.02',
    points: 15,
    promptAr: 'نسبة الطلاب إلى المعلمين في المختبر هي 12 : 1. كم معلماً نحتاج لـ 48 طالباً؟',
    promptEn: 'The student-to-teacher lab ratio is 12:1. How many teachers are needed for 48 students?',
    options: [
      { id: 'a', textAr: '3 معلمين', textEn: '3 teachers' },
      { id: 'b', textAr: '4 معلمين', textEn: '4 teachers' },
      { id: 'c', textAr: '5 معلمين', textEn: '5 teachers' },
      { id: 'd', textAr: '6 معلمين', textEn: '6 teachers' },
    ],
    correctOptionId: 'b',
  },
  {
    id: 'q-4',
    outcomeCode: 'NAT.G6.M.03',
    points: 15,
    promptAr: 'ما مساحة مثلث طول قاعدته 10 سم وارتفاعه 6 سم؟',
    promptEn: 'What is the area of a triangle with base 10 cm and height 6 cm?',
    options: [
      { id: 'a', textAr: '30 سم²', textEn: '30 cm²' },
      { id: 'b', textAr: '60 سم²', textEn: '60 cm²' },
      { id: 'c', textAr: '16 سم²', textEn: '16 cm²' },
      { id: 'd', textAr: '45 سم²', textEn: '45 cm²' },
    ],
    correctOptionId: 'a',
  },
  {
    id: 'q-5',
    outcomeCode: 'NAT.G6.M.01',
    points: 15,
    promptAr: 'ما ناتج ضرب 0.25 × 0.4؟',
    promptEn: 'What is the product of 0.25 × 0.4?',
    options: [
      { id: 'a', textAr: '0.01', textEn: '0.01' },
      { id: 'b', textAr: '0.10', textEn: '0.10' },
      { id: 'c', textAr: '1.00', textEn: '1.00' },
      { id: 'd', textAr: '0.29', textEn: '0.29' },
    ],
    correctOptionId: 'b',
  },
  {
    id: 'q-6',
    outcomeCode: 'NAT.G6.M.03',
    points: 15,
    promptAr: 'ما حجم متوازي مستطيلات أبعاده 5 سم × 4 سم × 3 سم؟',
    promptEn: 'What is the volume of a rectangular prism measuring 5 cm × 4 cm × 3 cm?',
    options: [
      { id: 'a', textAr: '12 سم³', textEn: '12 cm³' },
      { id: 'b', textAr: '47 سم³', textEn: '47 cm³' },
      { id: 'c', textAr: '60 سم³', textEn: '60 cm³' },
      { id: 'd', textAr: '94 سم³', textEn: '94 cm³' },
    ],
    correctOptionId: 'c',
  },
];
