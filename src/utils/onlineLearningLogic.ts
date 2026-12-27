export type LmsLocale = 'ar' | 'en';

export type LmsContentType =
  | 'VIDEO'
  | 'PDF'
  | 'SLIDES'
  | 'RICH_TEXT'
  | 'OFFLINE_PACKET';

export type BloomLevel =
  | 'REMEMBER'
  | 'UNDERSTAND'
  | 'APPLY'
  | 'ANALYZE'
  | 'EVALUATE'
  | 'CREATE';

export type DifficultyLevel = 'EASY' | 'MEDIUM' | 'HARD';

export type QuestionType =
  | 'MCQ_SINGLE'
  | 'MCQ_MULTI'
  | 'TRUE_FALSE'
  | 'SHORT_ANSWER'
  | 'MATCHING'
  | 'ESSAY';

export type LiveProviderType =
  | 'JITSI_SELF_HOSTED'
  | 'ZOOM'
  | 'GOOGLE_MEET'
  | 'MS_TEAMS'
  | 'CUSTOM_URL';

export type GradebookSyncStatus =
  | 'NOT_SYNCED'
  | 'PENDING_APPROVAL'
  | 'APPROVED'
  | 'REJECTED';

export interface LmsLesson {
  id: string;
  moduleId: string;
  orderIndex: number;
  titleAr: string;
  titleEn: string;
  contentType: LmsContentType;
  durationMinutes: number;
  isMandatory: boolean;
  offlineDownloadable: boolean;
  offlinePacketSizeMb?: number;
  mediaPath?: string;
  summaryAr: string;
  summaryEn: string;
  bodyBlocksAr: string[];
  bodyBlocksEn: string[];
}

export interface LmsModule {
  id: string;
  courseId: string;
  orderIndex: number;
  titleAr: string;
  titleEn: string;
  descriptionAr: string;
  descriptionEn: string;
  lessons: LmsLesson[];
}

export interface LmsCourse {
  id: string;
  code: string;
  titleAr: string;
  titleEn: string;
  descriptionAr: string;
  descriptionEn: string;
  gradeStageCode: 'PRE_K' | 'PRIMARY' | 'PREP' | 'SECONDARY' | 'COLLEGE' | 'POSTGRAD';
  gradeLabelAr: string;
  gradeLabelEn: string;
  sectionCode: string;
  subjectAr: string;
  subjectEn: string;
  teacherNameAr: string;
  teacherNameEn: string;
  isPublished: boolean;
  completionRule: 'ALL_MANDATORY' | 'MIN_PERCENT_80';
  prerequisiteCourseId: string | null;
  enrolledCount: number;
  modules: LmsModule[];
}

export interface QuestionOption {
  id: string;
  labelAr: string;
  labelEn: string;
}

export interface QuestionBankItem {
  id: string;
  subjectCode: string;
  questionType: QuestionType;
  bloomLevel: BloomLevel;
  difficulty: DifficultyLevel;
  points: number;
  promptAr: string;
  promptEn: string;
  options?: QuestionOption[];
  correctOptionId?: string;
  correctOptionIds?: string[];
  correctBoolean?: boolean;
  acceptedShortAnswers?: string[];
  matchingPairs?: Array<{ leftEn: string; leftAr: string; rightEn: string; rightAr: string }>;
  rubricHintAr?: string;
  rubricHintEn?: string;
}

export interface LmsAssessment {
  id: string;
  courseId: string;
  titleAr: string;
  titleEn: string;
  durationMinutes: number;
  maxAttempts: number;
  shuffleQuestions: boolean;
  shuffleOptions: boolean;
  passingPercentage: number;
  questionIds: string[];
}

export interface RubricCriterion {
  id: string;
  labelAr: string;
  labelEn: string;
  maxPoints: number;
  awardedPoints: number;
}

export interface GradingQueueItem {
  id: string;
  studentId: string;
  studentNameAr: string;
  studentNameEn: string;
  admissionNo: string;
  courseId: string;
  courseTitleAr: string;
  courseTitleEn: string;
  activityType: 'ASSIGNMENT' | 'ESSAY_QUIZ';
  titleAr: string;
  titleEn: string;
  submittedAt: string;
  attachmentPath: string | null;
  submissionExcerptAr: string;
  submissionExcerptEn: string;
  rubric: RubricCriterion[];
  feedbackAr: string;
  feedbackEn: string;
  status: 'SUBMITTED' | 'GRADED';
  gradebookSyncStatus: GradebookSyncStatus;
  approvalRequestCode?: string;
  examResultId?: string;
}

export interface LiveAttendanceParticipant {
  studentId: string;
  studentNameAr: string;
  studentNameEn: string;
  status: 'PRESENT' | 'LATE' | 'ABSENT';
  joinedAt?: string;
  durationMinutes: number;
}

export interface LiveClassroomSession {
  id: string;
  courseId: string;
  courseTitleAr: string;
  courseTitleEn: string;
  titleAr: string;
  titleEn: string;
  teacherNameAr: string;
  teacherNameEn: string;
  provider: LiveProviderType;
  roomSlug?: string;
  externalUrl?: string;
  scheduledStart: string;
  durationMinutes: number;
  status: 'SCHEDULED' | 'LIVE' | 'COMPLETED';
  recordingMediaPath?: string | null;
  attendance: LiveAttendanceParticipant[];
}

export interface DiscussionReply {
  id: string;
  authorNameAr: string;
  authorNameEn: string;
  authorRole: 'TEACHER' | 'STUDENT';
  bodyAr: string;
  bodyEn: string;
  createdAt: string;
}

export interface DiscussionThread {
  id: string;
  courseId: string;
  lessonId: string;
  authorNameAr: string;
  authorNameEn: string;
  questionAr: string;
  questionEn: string;
  createdAt: string;
  isPinned: boolean;
  replies: DiscussionReply[];
}

export interface CourseCertificate {
  certificateNo: string;
  verificationToken: string;
  studentNameAr: string;
  studentNameEn: string;
  admissionNo: string;
  courseTitleAr: string;
  courseTitleEn: string;
  issuedDate: string;
  finalScorePct: number;
  signedByAr: string;
  signedByEn: string;
}

export interface ParentChildLmsSummary {
  childId: string;
  admissionNo: string;
  nameAr: string;
  nameEn: string;
  gradeAr: string;
  gradeEn: string;
  overallCompletionPct: number;
  courses: Array<{
    courseId: string;
    titleAr: string;
    titleEn: string;
    completionPct: number;
    lastActiveAr: string;
    lastActiveEn: string;
  }>;
  upcomingLiveClasses: Array<{
    sessionId: string;
    titleAr: string;
    titleEn: string;
    provider: LiveProviderType;
    scheduledStart: string;
    roomSlug?: string;
    externalUrl?: string;
  }>;
  overdueAssignments: Array<{
    id: string;
    courseAr: string;
    courseEn: string;
    titleAr: string;
    titleEn: string;
    dueDate: string;
  }>;
  recentScores: Array<{
    id: string;
    titleAr: string;
    titleEn: string;
    score: number;
    maxScore: number;
    gradedAt: string;
    teacherFeedbackAr: string;
    teacherFeedbackEn: string;
  }>;
}

export interface GradeStageLmsMetric {
  stageCode: 'PRE_K' | 'PRIMARY' | 'PREP' | 'SECONDARY' | 'COLLEGE' | 'POSTGRAD';
  stageAr: string;
  stageEn: string;
  gradeRangeAr: string;
  gradeRangeEn: string;
  sectionCount: number;
  activeCourses: number;
  activeLearners: number;
  liveAttendancePct: number;
  avgAssessmentPct: number;
  courseCompletionPct: number;
  offlinePacketDownloads: number;
}

// -----------------------------------------------------------------------------
// Pure Domain Logic Functions (Unit-Tested)
// -----------------------------------------------------------------------------

export interface CourseProgressSummary {
  completedMandatory: number;
  totalMandatory: number;
  completedTotal: number;
  totalLessons: number;
  percentage: number;
  isCompleted: boolean;
  resumeLessonId: string | null;
}

export function flattenCourseLessons(course: LmsCourse): LmsLesson[] {
  return [...course.modules]
    .sort((a, b) => a.orderIndex - b.orderIndex)
    .flatMap((mod) => [...mod.lessons].sort((a, b) => a.orderIndex - b.orderIndex));
}

export function calculateCourseProgress(
  course: LmsCourse,
  completedLessonIds: ReadonlySet<string> | readonly string[],
): CourseProgressSummary {
  const completedSet =
    completedLessonIds instanceof Set ? completedLessonIds : new Set(completedLessonIds);
  const allLessons = flattenCourseLessons(course);
  const mandatoryLessons = allLessons.filter((l) => l.isMandatory);

  const completedTotal = allLessons.filter((l) => completedSet.has(l.id)).length;
  const completedMandatory = mandatoryLessons.filter((l) => completedSet.has(l.id)).length;
  const denominator = mandatoryLessons.length > 0 ? mandatoryLessons.length : allLessons.length;
  const numerator = mandatoryLessons.length > 0 ? completedMandatory : completedTotal;

  const percentage =
    denominator === 0 ? 0 : Math.min(100, Math.round((numerator / denominator) * 100));

  const isCompleted =
    denominator > 0 &&
    (course.completionRule === 'MIN_PERCENT_80' ? percentage >= 80 : numerator === denominator);

  const nextIncomplete = allLessons.find((l) => !completedSet.has(l.id));
  const resumeLessonId = nextIncomplete?.id ?? allLessons[allLessons.length - 1]?.id ?? null;

  return {
    completedMandatory,
    totalMandatory: mandatoryLessons.length,
    completedTotal,
    totalLessons: allLessons.length,
    percentage,
    isCompleted,
    resumeLessonId,
  };
}

export interface PrerequisiteCheckResult {
  unlocked: boolean;
  prerequisiteCourseId: string | null;
  prerequisiteTitleAr: string | null;
  prerequisiteTitleEn: string | null;
}

export function isCourseUnlocked(
  course: LmsCourse,
  allCourses: readonly LmsCourse[],
  completedCourseIds: ReadonlySet<string> | readonly string[],
): PrerequisiteCheckResult {
  if (!course.prerequisiteCourseId) {
    return {
      unlocked: true,
      prerequisiteCourseId: null,
      prerequisiteTitleAr: null,
      prerequisiteTitleEn: null,
    };
  }
  const completedSet =
    completedCourseIds instanceof Set ? completedCourseIds : new Set(completedCourseIds);
  const prereq = allCourses.find((c) => c.id === course.prerequisiteCourseId);
  const unlocked = completedSet.has(course.prerequisiteCourseId);
  return {
    unlocked,
    prerequisiteCourseId: course.prerequisiteCourseId,
    prerequisiteTitleAr: prereq?.titleAr ?? course.prerequisiteCourseId,
    prerequisiteTitleEn: prereq?.titleEn ?? course.prerequisiteCourseId,
  };
}

export type QuizAnswerValue = string | string[] | boolean | Record<string, string>;

export interface QuizQuestionScore {
  questionId: string;
  questionType: QuestionType;
  earnedPoints: number;
  maxPoints: number;
  isCorrect: boolean | null;
  requiresManualReview: boolean;
}

export interface QuizScoringResult {
  status: 'AUTO_GRADED' | 'MANUAL_REVIEW_REQUIRED';
  earnedPoints: number;
  maxPoints: number;
  autoGradedMaxPoints: number;
  percentage: number;
  passed: boolean;
  manualReviewQuestionIds: string[];
  perQuestion: QuizQuestionScore[];
}

export function scoreQuizAttempt(
  questions: readonly QuestionBankItem[],
  answers: Record<string, QuizAnswerValue | undefined>,
  passingPercentage = 60,
): QuizScoringResult {
  let earnedPoints = 0;
  let maxPoints = 0;
  let autoGradedMaxPoints = 0;
  const manualReviewQuestionIds: string[] = [];
  const perQuestion: QuizQuestionScore[] = [];

  for (const q of questions) {
    maxPoints += q.points;
    const rawAnswer = answers[q.id];

    if (q.questionType === 'ESSAY') {
      manualReviewQuestionIds.push(q.id);
      perQuestion.push({
        questionId: q.id,
        questionType: q.questionType,
        earnedPoints: 0,
        maxPoints: q.points,
        isCorrect: null,
        requiresManualReview: true,
      });
      continue;
    }

    autoGradedMaxPoints += q.points;
    let isCorrect = false;

    if (q.questionType === 'MCQ_SINGLE') {
      isCorrect = typeof rawAnswer === 'string' && rawAnswer === q.correctOptionId;
    } else if (q.questionType === 'MCQ_MULTI') {
      const expected = new Set(q.correctOptionIds ?? []);
      const given = Array.isArray(rawAnswer) ? new Set(rawAnswer) : new Set<string>();
      isCorrect =
        expected.size > 0 &&
        expected.size === given.size &&
        [...expected].every((item) => given.has(item));
    } else if (q.questionType === 'TRUE_FALSE') {
      isCorrect = typeof rawAnswer === 'boolean' && rawAnswer === q.correctBoolean;
    } else if (q.questionType === 'SHORT_ANSWER') {
      const normalized = typeof rawAnswer === 'string' ? rawAnswer.trim().toLowerCase() : '';
      const accepted = (q.acceptedShortAnswers ?? []).map((a) => a.trim().toLowerCase());
      isCorrect = normalized.length > 0 && accepted.includes(normalized);
    } else if (q.questionType === 'MATCHING') {
      const pairs = q.matchingPairs ?? [];
      if (rawAnswer && typeof rawAnswer === 'object' && !Array.isArray(rawAnswer) && pairs.length > 0) {
        const map = rawAnswer as Record<string, string>;
        isCorrect = pairs.every((p) => map[p.leftEn] === p.rightEn);
      }
    }

    const awarded = isCorrect ? q.points : 0;
    earnedPoints += awarded;
    perQuestion.push({
      questionId: q.id,
      questionType: q.questionType,
      earnedPoints: awarded,
      maxPoints: q.points,
      isCorrect,
      requiresManualReview: false,
    });
  }

  const denominator = autoGradedMaxPoints > 0 ? autoGradedMaxPoints : maxPoints;
  const percentage =
    denominator > 0 ? Number(((earnedPoints / denominator) * 100).toFixed(1)) : 0;

  return {
    status: manualReviewQuestionIds.length > 0 ? 'MANUAL_REVIEW_REQUIRED' : 'AUTO_GRADED',
    earnedPoints,
    maxPoints,
    autoGradedMaxPoints,
    percentage,
    passed: manualReviewQuestionIds.length === 0 && percentage >= passingPercentage,
    manualReviewQuestionIds,
    perQuestion,
  };
}

// -----------------------------------------------------------------------------
// Live Video Provider Validation (Dual-Mode Jitsi + Allowlisted External HTTPS)
// -----------------------------------------------------------------------------

const PROVIDER_HOST_ALLOWLIST: Record<Exclude<LiveProviderType, 'JITSI_SELF_HOSTED' | 'CUSTOM_URL'>, string[]> = {
  ZOOM: ['zoom.us'],
  GOOGLE_MEET: ['meet.google.com'],
  MS_TEAMS: ['teams.microsoft.com', 'teams.live.com'],
};

function isPrivateOrLoopbackHost(hostname: string): boolean {
  const lower = hostname.toLowerCase().replace(/^\[|\]$/g, '');
  if (
    lower === 'localhost' ||
    lower.endsWith('.local') ||
    lower.endsWith('.internal') ||
    lower === '::1' ||
    lower === '0.0.0.0'
  ) {
    return true;
  }
  const ipv4Match = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(lower);
  if (ipv4Match) {
    const [a, b] = [Number(ipv4Match[1]), Number(ipv4Match[2])];
    if (a === 10 || a === 127 || a === 0) return true;
    if (a === 169 && b === 254) return true;
    if (a === 172 && b >= 16 && b <= 31) return true;
    if (a === 192 && b === 168) return true;
    return true; // Reject raw IPv4 literals for meeting URLs
  }
  return false;
}

function hostMatchesAllowlist(hostname: string, allowlist: readonly string[]): boolean {
  const lower = hostname.toLowerCase();
  return allowlist.some((allowed) => lower === allowed || lower.endsWith(`.${allowed}`));
}

export interface MeetingUrlValidationResult {
  valid: boolean;
  normalizedUrl?: string;
  errorAr?: string;
  errorEn?: string;
}

export function validateExternalMeetingUrl(
  provider: LiveProviderType,
  rawUrl: string,
): MeetingUrlValidationResult {
  if (provider === 'JITSI_SELF_HOSTED') {
    return { valid: true };
  }

  const trimmed = rawUrl.trim();
  if (!trimmed) {
    return {
      valid: false,
      errorAr: 'يرجى إدخال رابط جلسة HTTPS صالح لهذا المزوّد.',
      errorEn: 'Please provide a valid HTTPS meeting link for this provider.',
    };
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return {
      valid: false,
      errorAr: 'صيغة الرابط غير صحيحة. يجب أن يبدأ الرابط بـ https://',
      errorEn: 'Malformed URL. External meeting links must start with https://',
    };
  }

  if (parsed.protocol !== 'https:') {
    return {
      valid: false,
      errorAr: 'يُسمح فقط بروابط HTTPS الآمنة (تم رفض البروتوكول غير الآمن).',
      errorEn: 'Only HTTPS meeting links are permitted (insecure protocol rejected).',
    };
  }

  if (parsed.username || parsed.password) {
    return {
      valid: false,
      errorAr: 'لا يُسمح ببيانات دخول مضمنة داخل رابط الاجتماع.',
      errorEn: 'Embedded credentials in meeting URLs are not allowed.',
    };
  }

  if (!parsed.hostname || !parsed.hostname.includes('.') || isPrivateOrLoopbackHost(parsed.hostname)) {
    return {
      valid: false,
      errorAr: 'تم رفض المضيف المحلي أو عنوان الشبكة الداخلية لأسباب أمنية.',
      errorEn: 'Private, loopback, or raw IP hostnames are blocked for security.',
    };
  }

  if (provider !== 'CUSTOM_URL') {
    const allowed = PROVIDER_HOST_ALLOWLIST[provider];
    if (!hostMatchesAllowlist(parsed.hostname, allowed)) {
      return {
        valid: false,
        errorAr: `الرابط لا يطابق النطاق المعتمد لمزوّد ${provider} (${allowed.join(', ')}).`,
        errorEn: `URL host must match the allowlisted domain for ${provider} (${allowed.join(', ')}).`,
      };
    }
  }

  return {
    valid: true,
    normalizedUrl: parsed.toString(),
  };
}

export interface LiveJoinConfig {
  mode: 'EMBED' | 'EXTERNAL_LINK';
  provider: LiveProviderType;
  displayHost: string;
  embedUrl?: string;
  externalUrl?: string;
  roomName?: string;
}

export function resolveConfiguredBaseDomain(override?: string): string {
  const metaEnv = (import.meta as unknown as { env?: Record<string, string | undefined> })?.env;
  const candidate =
    override ??
    metaEnv?.VITE_BASE_DOMAIN ??
    (typeof process !== 'undefined' ? process.env?.NEXT_PUBLIC_BASE_DOMAIN : undefined) ??
    'schoolerp.local';
  const cleaned = candidate.trim().replace(/^https?:\/\//i, '').replace(/\/.*$/, '');
  return cleaned || 'schoolerp.local';
}

export function buildLiveJoinConfig(
  session: Pick<LiveClassroomSession, 'id' | 'provider' | 'roomSlug' | 'externalUrl'>,
  tenantSlug: string,
  baseDomainOverride?: string,
): LiveJoinConfig {
  if (session.provider === 'JITSI_SELF_HOSTED') {
    const baseDomain = resolveConfiguredBaseDomain(baseDomainOverride);
    const safeTenant = tenantSlug.toLowerCase().replace(/[^a-z0-9-]/g, '') || 'school';
    const safeSlug = (session.roomSlug ?? session.id).toLowerCase().replace(/[^a-z0-9-]/g, '');
    const roomName = `${safeTenant}-${safeSlug}`;
    const displayHost = `meet.${baseDomain}`;
    return {
      mode: 'EMBED',
      provider: 'JITSI_SELF_HOSTED',
      displayHost,
      roomName,
      embedUrl: `https://${displayHost}/${roomName}`,
    };
  }

  const check = validateExternalMeetingUrl(session.provider, session.externalUrl ?? '');
  const safeUrl = check.valid ? check.normalizedUrl : undefined;
  let host: string = session.provider;
  if (safeUrl) {
    try {
      host = new URL(safeUrl).hostname;
    } catch {
      host = session.provider;
    }
  }
  return {
    mode: 'EXTERNAL_LINK',
    provider: session.provider,
    displayHost: host,
    externalUrl: safeUrl,
  };
}

// -----------------------------------------------------------------------------
// Tenant /media/ Assignment Upload Validation & Rubric / Gradebook Sync
// -----------------------------------------------------------------------------

export const ALLOWED_LMS_UPLOAD_EXTENSIONS = [
  '.pdf',
  '.png',
  '.jpg',
  '.jpeg',
  '.webp',
  '.docx',
  '.xlsx',
  '.pptx',
  '.txt',
  '.zip',
] as const;

export const MAX_LMS_UPLOAD_BYTES = 15 * 1024 * 1024; // 15 MB

export interface MediaUploadValidationResult {
  valid: boolean;
  safePath?: string;
  errorAr?: string;
  errorEn?: string;
}

export function validateStudentMediaUpload(
  fileName: string,
  sizeBytes: number,
  tenantSlug: string,
): MediaUploadValidationResult {
  const trimmed = fileName.trim();
  if (!trimmed || trimmed.includes('..') || trimmed.includes('/') || trimmed.includes('\\')) {
    return {
      valid: false,
      errorAr: 'اسم الملف غير صالح أو يحتوي على مسار محظور.',
      errorEn: 'Invalid file name or disallowed path traversal characters.',
    };
  }
  if (!Number.isFinite(sizeBytes) || sizeBytes <= 0) {
    return {
      valid: false,
      errorAr: 'الملف فارغ ولا يمكن رفعه.',
      errorEn: 'File is empty and cannot be uploaded.',
    };
  }
  if (sizeBytes > MAX_LMS_UPLOAD_BYTES) {
    return {
      valid: false,
      errorAr: 'حجم الملف يتجاوز الحد الأقصى المسموح به (15 ميجابايت).',
      errorEn: 'File size exceeds the 15 MB tenant upload limit.',
    };
  }
  const dotIdx = trimmed.lastIndexOf('.');
  const ext = dotIdx >= 0 ? trimmed.slice(dotIdx).toLowerCase() : '';
  if (!(ALLOWED_LMS_UPLOAD_EXTENSIONS as readonly string[]).includes(ext)) {
    return {
      valid: false,
      errorAr: `الامتداد (${ext || 'غير معروف'}) غير مسموح به لأسباب أمنية. يُسمح فقط بـ PDF وOffice والصور وZIP.`,
      errorEn: `Extension (${ext || 'none'}) is blocked by /media/ policy. Only PDF, Office, images, TXT, and ZIP are allowed.`,
    };
  }
  const safeTenant = tenantSlug.toLowerCase().replace(/[^a-z0-9-]/g, '') || 'tenant';
  const safeBase = trimmed
    .slice(0, dotIdx)
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, '-')
    .replace(/-+/g, '-')
    .slice(0, 48) || 'submission';
  return {
    valid: true,
    safePath: `/media/${safeTenant}/lms/submissions/${safeBase}${ext}`,
  };
}

export function evaluateRubricScore(criteria: readonly RubricCriterion[]): {
  totalAwarded: number;
  maxPoints: number;
  percentage: number;
  letterGrade: string;
} {
  const maxPoints = criteria.reduce((sum, c) => sum + Math.max(0, c.maxPoints), 0);
  const totalAwarded = criteria.reduce(
    (sum, c) => sum + Math.max(0, Math.min(c.maxPoints, c.awardedPoints)),
    0,
  );
  const percentage = maxPoints > 0 ? Number(((totalAwarded / maxPoints) * 100).toFixed(1)) : 0;
  const letterGrade =
    percentage >= 95
      ? 'A+'
      : percentage >= 90
        ? 'A'
        : percentage >= 85
          ? 'B+'
          : percentage >= 80
            ? 'B'
            : percentage >= 70
              ? 'C'
              : percentage >= 60
                ? 'D'
                : 'F';
  return { totalAwarded, maxPoints, percentage, letterGrade };
}

export function filterQuestionBank(
  items: readonly QuestionBankItem[],
  filters: {
    bloom?: BloomLevel | 'ALL';
    difficulty?: DifficultyLevel | 'ALL';
    query?: string;
  },
): QuestionBankItem[] {
  const q = (filters.query ?? '').trim().toLowerCase();
  return items.filter((item) => {
    if (filters.bloom && filters.bloom !== 'ALL' && item.bloomLevel !== filters.bloom) {
      return false;
    }
    if (
      filters.difficulty &&
      filters.difficulty !== 'ALL' &&
      item.difficulty !== filters.difficulty
    ) {
      return false;
    }
    if (q) {
      const hay = `${item.promptEn} ${item.promptAr} ${item.subjectCode} ${item.questionType}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

export interface LmsAnalyticsSummary {
  activeCourses: number;
  totalCourses: number;
  activeLearners: number;
  avgLiveAttendancePct: number;
  avgAssessmentPct: number;
  avgCompletionPct: number;
  totalOfflineDownloads: number;
}

export function computeLmsAnalytics(
  courses: readonly LmsCourse[],
  liveSessions: readonly LiveClassroomSession[],
  stageMetrics: readonly GradeStageLmsMetric[],
): LmsAnalyticsSummary {
  const published = courses.filter((c) => c.isPublished).length;
  const stageCourseTotal = stageMetrics.reduce((s, m) => s + m.activeCourses, 0);
  const activeLearners = stageMetrics.reduce((s, m) => s + m.activeLearners, 0);
  const totalOfflineDownloads = stageMetrics.reduce((s, m) => s + m.offlinePacketDownloads, 0);

  const sessionAttendanceRates = liveSessions
    .filter((s) => s.attendance.length > 0)
    .map((s) => {
      const attended = s.attendance.filter((a) => a.status !== 'ABSENT').length;
      return (attended / s.attendance.length) * 100;
    });

  const stageAttendanceAvg =
    stageMetrics.length > 0
      ? stageMetrics.reduce((s, m) => s + m.liveAttendancePct, 0) / stageMetrics.length
      : 0;
  const avgLiveAttendancePct =
    sessionAttendanceRates.length > 0
      ? Number(
          (
            (stageAttendanceAvg * 0.7) +
            (sessionAttendanceRates.reduce((a, b) => a + b, 0) / sessionAttendanceRates.length) * 0.3
          ).toFixed(1),
        )
      : Number(stageAttendanceAvg.toFixed(1));

  const avgAssessmentPct =
    stageMetrics.length > 0
      ? Number(
          (
            stageMetrics.reduce((s, m) => s + m.avgAssessmentPct, 0) / stageMetrics.length
          ).toFixed(1),
        )
      : 0;

  const avgCompletionPct =
    stageMetrics.length > 0
      ? Number(
          (
            stageMetrics.reduce((s, m) => s + m.courseCompletionPct, 0) / stageMetrics.length
          ).toFixed(1),
        )
      : 0;

  return {
    activeCourses: Math.max(published, stageCourseTotal),
    totalCourses: Math.max(courses.length, stageCourseTotal),
    activeLearners,
    avgLiveAttendancePct,
    avgAssessmentPct,
    avgCompletionPct,
    totalOfflineDownloads,
  };
}

// -----------------------------------------------------------------------------
// Initial Bilingual Fixtures (Aligned with Phase L1–L2 Seed Data)
// -----------------------------------------------------------------------------

export const INITIAL_LMS_COURSES: LmsCourse[] = [
  {
    id: 'crs-math-g6',
    code: 'MATH-601',
    titleAr: 'الرياضيات المتقدمة — النسب والمعادلات',
    titleEn: 'Advanced Mathematics — Ratios & Equations',
    descriptionAr:
      'مسار تفاعلي ثنائي اللغة يغطي الكسور العشرية والنسب المئوية والمعادلات الخطية مع حزم دراسية قابلة للتنزيل دون إنترنت.',
    descriptionEn:
      'Bilingual mastery track covering decimals, percentages, and linear equations with offline study packets for low-bandwidth campuses.',
    gradeStageCode: 'PRIMARY',
    gradeLabelAr: 'الصف السادس · شعبة ب (بنات)',
    gradeLabelEn: 'Grade 6 · Section B (Girls)',
    sectionCode: '6-B',
    subjectAr: 'الرياضيات',
    subjectEn: 'Mathematics',
    teacherNameAr: 'أ. عمر باوزير',
    teacherNameEn: 'Omar Bawazir',
    isPublished: true,
    completionRule: 'ALL_MANDATORY',
    prerequisiteCourseId: null,
    enrolledCount: 34,
    modules: [
      {
        id: 'mod-math-1',
        courseId: 'crs-math-g6',
        orderIndex: 1,
        titleAr: 'الوحدة 1: النسب المئوية وتطبيقاتها اليومية',
        titleEn: 'Unit 1: Percentages & Real-World Ratios',
        descriptionAr: 'فهم العلاقة بين الكسور والنسب وحساب الخصومات والزكاة.',
        descriptionEn: 'Connect fractions, decimals, and percentages to everyday budgeting and ratios.',
        lessons: [
          {
            id: 'les-math-1',
            moduleId: 'mod-math-1',
            orderIndex: 1,
            titleAr: 'مدخل مرئي: تحويل الكسور إلى نسب مئوية',
            titleEn: 'Video Lesson: Converting Fractions to Percentages',
            contentType: 'VIDEO',
            durationMinutes: 14,
            isMandatory: true,
            offlineDownloadable: true,
            offlinePacketSizeMb: 4.2,
            mediaPath: '/media/future-academy-ye/lms/math6-unit1-fractions.mp4',
            summaryAr: 'شرح مبسط بالرسوم البيانية لتحويل الكسور الشائعة إلى نسب مئوية بدقة.',
            summaryEn: 'Visual walkthrough of converting benchmark fractions into exact percentages.',
            bodyBlocksAr: [
              'لتحويل أي كسر إلى نسبة مئوية، نقسم البسط على المقام ثم نضرب الناتج في 100.',
              'مثال تطبيقي: إذا حصلت الطالبة على 18 من 20 في الاختبار القصير، فالنسبة هي (18 ÷ 20) × 100 = 90%.',
              'يمكن تنزيل ملخص الدرس للعمل دون اتصال عبر خادم الفرع المحلي.',
            ],
            bodyBlocksEn: [
              'To convert a fraction into a percentage, divide the numerator by the denominator and multiply by 100.',
              'Worked example: Scoring 18 out of 20 on a quiz yields (18 / 20) × 100 = 90%.',
              'Download the offline campus packet to review worked exercises without internet connectivity.',
            ],
          },
          {
            id: 'les-math-2',
            moduleId: 'mod-math-1',
            orderIndex: 2,
            titleAr: 'دليل PDF: تمارين النسب والتناسب المحلولة',
            titleEn: 'PDF Guide: Worked Ratio & Proportion Drills',
            contentType: 'PDF',
            durationMinutes: 18,
            isMandatory: true,
            offlineDownloadable: true,
            offlinePacketSizeMb: 1.8,
            mediaPath: '/media/future-academy-ye/lms/math6-ratio-drills.pdf',
            summaryAr: 'ملف PDF منسق للطباعة يحتوي على 12 مسألة متدرجة الصعوبة مع خطوات الحل.',
            summaryEn: 'Printable PDF workbook containing 12 tiered ratio problems with step-by-step keys.',
            bodyBlocksAr: [
              'القسم الأول: 6 مسائل تأسيسية حول النسب المتكافئة (تطبيق مباشر).',
              'القسم الثاني: 6 مسائل كلامية من بيئة المدرسة وحساب أسعار الصرف المقفلة.',
            ],
            bodyBlocksEn: [
              'Part A: 6 foundational drills on equivalent ratios and unit rates.',
              'Part B: 6 contextual word problems including locked-rate currency conversion.',
            ],
          },
        ],
      },
      {
        id: 'mod-math-2',
        courseId: 'crs-math-g6',
        orderIndex: 2,
        titleAr: 'الوحدة 2: المعادلات الخطية ذات المتغير الواحد',
        titleEn: 'Unit 2: Single-Variable Linear Equations',
        descriptionAr: 'توازن طرفي المعادلة وحل المسائل الهندسية البسيطة.',
        descriptionEn: 'Balancing equations and solving applied geometry unknowns.',
        lessons: [
          {
            id: 'les-math-3',
            moduleId: 'mod-math-2',
            orderIndex: 1,
            titleAr: 'شرائح تفاعلية: مبدأ الميزان في المعادلات',
            titleEn: 'Interactive Slides: The Balance Model for Equations',
            contentType: 'SLIDES',
            durationMinutes: 15,
            isMandatory: true,
            offlineDownloadable: false,
            mediaPath: '/media/future-academy-ye/lms/math6-balance-slides.pptx',
            summaryAr: '14 شريحة توضح كيف نحافظ على توازن المعادلة عند الجمع أو القسمة.',
            summaryEn: '14 visual slides demonstrating inverse operations while preserving equation equality.',
            bodyBlocksAr: [
              'الشريحة 1–5: خاصية الجمع والطرح المتكافئ للطرفين (x + 7 = 19 → x = 12).',
              'الشريحة 6–14: حل معادلات من خطوتين والتحقق بالتعويض المباشر.',
            ],
            bodyBlocksEn: [
              'Slides 1–5: Addition and subtraction properties of equality (x + 7 = 19 → x = 12).',
              'Slides 6–14: Two-step equations and verification by substitution.',
            ],
          },
          {
            id: 'les-math-4',
            moduleId: 'mod-math-2',
            orderIndex: 2,
            titleAr: 'حزمة العمل دون اتصال: مراجعة الوحدة والاختبار التجريبي',
            titleEn: 'Offline Study Packet: Unit Review & Practice Sheet',
            contentType: 'OFFLINE_PACKET',
            durationMinutes: 20,
            isMandatory: true,
            offlineDownloadable: true,
            offlinePacketSizeMb: 3.1,
            mediaPath: '/media/future-academy-ye/lms/math6-offline-unit2-pack.zip',
            summaryAr: 'حزمة مضغوطة تشمل أوراق العمل الصوتية والنصية للعمل في المنزل دون اتصال.',
            summaryEn: 'Compressed study bundle with worksheets and key notes for offline home study.',
            bodyBlocksAr: [
              'تتضمن الحزمة ملخص القوانين + 10 أسئلة مراجعة ذاتية + مفتاح الإجابات.',
            ],
            bodyBlocksEn: [
              'Bundle includes formula summary sheet + 10 self-check exercises + answer rationale.',
            ],
          },
        ],
      },
    ],
  },
  {
    id: 'crs-sci-g6',
    code: 'SCI-602',
    titleAr: 'العلوم التطبيقية — الدوائر الكهربائية والطاقة',
    titleEn: 'Integrated Science — Electric Circuits & Energy',
    descriptionAr:
      'استكشاف التيار الكهربائي والموصلات والعوازل ومختبر الدوائر المتسلسلة والمتوازية.',
    descriptionEn:
      'Explore electrical current, conductors, insulators, and series vs. parallel circuit labs.',
    gradeStageCode: 'PRIMARY',
    gradeLabelAr: 'الصف السادس · شعبة ب (بنات)',
    gradeLabelEn: 'Grade 6 · Section B (Girls)',
    sectionCode: '6-B',
    subjectAr: 'العلوم والمختبر',
    subjectEn: 'Integrated Science',
    teacherNameAr: 'أ. هدى الشريف',
    teacherNameEn: 'Huda Al-Sharif',
    isPublished: true,
    completionRule: 'ALL_MANDATORY',
    prerequisiteCourseId: null,
    enrolledCount: 34,
    modules: [
      {
        id: 'mod-sci-1',
        courseId: 'crs-sci-g6',
        orderIndex: 1,
        titleAr: 'الوحدة 1: مكونات الدائرة الكهربائية البسيطة',
        titleEn: 'Unit 1: Components of a Simple Electric Circuit',
        descriptionAr: 'البطارية، المفتاح، المصباح، ومسار الإلكترونات.',
        descriptionEn: 'Power source, switch, load, and closed-loop current path.',
        lessons: [
          {
            id: 'les-sci-1',
            moduleId: 'mod-sci-1',
            orderIndex: 1,
            titleAr: 'نص تفاعلي: الفرق بين التوصيل على التوالي والتوازي',
            titleEn: 'Rich Text Lesson: Series vs. Parallel Circuits',
            contentType: 'RICH_TEXT',
            durationMinutes: 12,
            isMandatory: true,
            offlineDownloadable: true,
            offlinePacketSizeMb: 0.9,
            summaryAr: 'مقارنة عملية لسطوع المصابيح وسلامة الدائرة في حالتي التوالي والتوازي.',
            summaryEn: 'Practical comparison of bulb brightness and fault isolation in series vs. parallel loops.',
            bodyBlocksAr: [
              'في التوصيل على التوالي يمر التيار في مسار واحد فقط؛ إذا انقطع أحد المصابيح تنطفئ البقية.',
              'في التوصيل على التوازي يمتلك كل مصباح مساراً مستقلاً؛ لذا تستمر الدائرة بالعمل بكفاءة.',
            ],
            bodyBlocksEn: [
              'In a series circuit, current follows a single path; removing one bulb opens the entire loop.',
              'In a parallel circuit, each branch connects independently across the source voltage.',
            ],
          },
          {
            id: 'les-sci-2',
            moduleId: 'mod-sci-1',
            orderIndex: 2,
            titleAr: 'تسجيل مختبر STEM: قياس الجهد والتيار',
            titleEn: 'STEM Lab Video: Measuring Voltage & Current',
            contentType: 'VIDEO',
            durationMinutes: 16,
            isMandatory: true,
            offlineDownloadable: true,
            offlinePacketSizeMb: 5.4,
            mediaPath: '/media/future-academy-ye/lms/sci6-circuits-lab.mp4',
            summaryAr: 'عرض عملي من مختبر المدرسة باستخدام جهاز القياس الرقمي.',
            summaryEn: 'Campus STEM lab demonstration using a digital multimeter.',
            bodyBlocksAr: [
              'تعرّف على توصيل الأميتر على التوالي والفولتميتر على التوازي بأمان.',
            ],
            bodyBlocksEn: [
              'Learn safe placement of an ammeter in series and a voltmeter in parallel.',
            ],
          },
        ],
      },
    ],
  },
  {
    id: 'crs-robotics-honors',
    code: 'STEM-701',
    titleAr: 'مسار التميز: برمجة الروبوتيك والمستشعرات',
    titleEn: 'Honors Track: Robotics & Sensor Programming',
    descriptionAr:
      'مساق متقدم يتطلب إتمام مقرر الرياضيات المتقدمة أولاً لضمان إتقان النسب والمعادلات.',
    descriptionEn:
      'Advanced STEM elective requiring completion of Advanced Mathematics to unlock sensor calibration labs.',
    gradeStageCode: 'PREP',
    gradeLabelAr: 'الصف السادس / السابع · مسار التميز',
    gradeLabelEn: 'Grades 6–7 · STEM Honors',
    sectionCode: 'STEM-H',
    subjectAr: 'الروبوتيك والحاسوب',
    subjectEn: 'Robotics & Computing',
    teacherNameAr: 'أ. عمر باوزير',
    teacherNameEn: 'Omar Bawazir',
    isPublished: true,
    completionRule: 'ALL_MANDATORY',
    prerequisiteCourseId: 'crs-math-g6',
    enrolledCount: 22,
    modules: [
      {
        id: 'mod-rob-1',
        courseId: 'crs-robotics-honors',
        orderIndex: 1,
        titleAr: 'الوحدة 1: معايرة مستشعر المسافة بالموجات فوق الصوتية',
        titleEn: 'Unit 1: Calibrating Ultrasonic Distance Sensors',
        descriptionAr: 'تحويل زمن الصدى إلى مسافة بالسنتيمتر باستخدام المعادلات الخطية.',
        descriptionEn: 'Translate echo travel time into centimeter telemetry using linear formulas.',
        lessons: [
          {
            id: 'les-rob-1',
            moduleId: 'mod-rob-1',
            orderIndex: 1,
            titleAr: 'دليل برمجة المستشعرات والمنطق الشرطي',
            titleEn: 'Sensor Calibration & Conditional Logic Guide',
            contentType: 'PDF',
            durationMinutes: 22,
            isMandatory: true,
            offlineDownloadable: true,
            offlinePacketSizeMb: 2.4,
            mediaPath: '/media/future-academy-ye/lms/robotics-ultrasonic-guide.pdf',
            summaryAr: 'بناء خوارزمية تفادي العوائق للروبوت التعليمي.',
            summaryEn: 'Build an obstacle-avoidance loop for the campus robotics kit.',
            bodyBlocksAr: ['تطبيق المعادلة d = (v × t) / 2 لقياس المسافة بدقة.'],
            bodyBlocksEn: ['Apply d = (v × t) / 2 to compute accurate object distance.'],
          },
        ],
      },
    ],
  },
];

export const INITIAL_QUESTION_BANK: QuestionBankItem[] = [
  {
    id: 'qb-1',
    subjectCode: 'MATH-601',
    questionType: 'MCQ_SINGLE',
    bloomLevel: 'APPLY',
    difficulty: 'EASY',
    points: 5,
    promptAr: 'إذا حصل طالب على 18 درجة من أصل 20 في الاختبار، فما نسبته المئوية؟',
    promptEn: 'A student scores 18 out of 20 on a quiz. What is the exact percentage?',
    options: [
      { id: 'a', labelAr: '85%', labelEn: '85%' },
      { id: 'b', labelAr: '90%', labelEn: '90%' },
      { id: 'c', labelAr: '92%', labelEn: '92%' },
      { id: 'd', labelAr: '95%', labelEn: '95%' },
    ],
    correctOptionId: 'b',
  },
  {
    id: 'qb-2',
    subjectCode: 'MATH-601',
    questionType: 'TRUE_FALSE',
    bloomLevel: 'UNDERSTAND',
    difficulty: 'EASY',
    points: 4,
    promptAr: 'صواب أم خطأ: في المعادلة 3x + 6 = 21، قيمة المتغير x تساوي 5.',
    promptEn: 'True or False: In the equation 3x + 6 = 21, the value of x is 5.',
    correctBoolean: true,
  },
  {
    id: 'qb-3',
    subjectCode: 'MATH-601',
    questionType: 'MCQ_MULTI',
    bloomLevel: 'ANALYZE',
    difficulty: 'MEDIUM',
    points: 6,
    promptAr: 'اختر جميع الكسور المكافئة للنسبة 25%:',
    promptEn: 'Select ALL fractions that are equivalent to 25%:',
    options: [
      { id: 'a', labelAr: '1 / 4', labelEn: '1 / 4' },
      { id: 'b', labelAr: '2 / 5', labelEn: '2 / 5' },
      { id: 'c', labelAr: '5 / 20', labelEn: '5 / 20' },
      { id: 'd', labelAr: '3 / 10', labelEn: '3 / 10' },
    ],
    correctOptionIds: ['a', 'c'],
  },
  {
    id: 'qb-4',
    subjectCode: 'MATH-601',
    questionType: 'SHORT_ANSWER',
    bloomLevel: 'APPLY',
    difficulty: 'MEDIUM',
    points: 5,
    promptAr: 'حل المعادلة التالية وأدخل القيمة العددية فقط: 4x - 8 = 20',
    promptEn: 'Solve for x and enter the numeric value only: 4x - 8 = 20',
    acceptedShortAnswers: ['7', 'x=7', 'x = 7'],
  },
  {
    id: 'qb-5',
    subjectCode: 'SCI-602',
    questionType: 'MCQ_SINGLE',
    bloomLevel: 'REMEMBER',
    difficulty: 'EASY',
    points: 5,
    promptAr: 'أي من المواد التالية يُعد موصلاً جيداً للتيار الكهربائي؟',
    promptEn: 'Which of the following materials is an effective electrical conductor?',
    options: [
      { id: 'a', labelAr: 'النحاس', labelEn: 'Copper' },
      { id: 'b', labelAr: 'المطاط الجاف', labelEn: 'Dry Rubber' },
      { id: 'c', labelAr: 'الخشب الجاف', labelEn: 'Dry Wood' },
      { id: 'd', labelAr: 'الزجاج', labelEn: 'Glass' },
    ],
    correctOptionId: 'a',
  },
  {
    id: 'qb-6',
    subjectCode: 'SCI-602',
    questionType: 'ESSAY',
    bloomLevel: 'EVALUATE',
    difficulty: 'HARD',
    points: 10,
    promptAr: 'اشرح لماذا تفضّل المنازل والمدارس توصيل الإضاءة على التوازي بدلاً من التوالي.',
    promptEn: 'Explain why school classrooms wire lighting circuits in parallel rather than in series.',
    rubricHintAr: 'تُمنح الدرجة الكاملة لذكر استقلالية المسار وثبات الجهد.',
    rubricHintEn: 'Award full marks for explaining independent branches and constant branch voltage.',
  },
];

export const INITIAL_ASSESSMENTS: LmsAssessment[] = [
  {
    id: 'asm-math-u1',
    courseId: 'crs-math-g6',
    titleAr: 'اختبار الوحدة الأولى: النسب والمعادلات الخطية',
    titleEn: 'Unit 1 Timed Assessment: Ratios & Linear Equations',
    durationMinutes: 15,
    maxAttempts: 2,
    shuffleQuestions: true,
    shuffleOptions: true,
    passingPercentage: 70,
    questionIds: ['qb-1', 'qb-2', 'qb-3', 'qb-4'],
  },
  {
    id: 'asm-sci-u1',
    courseId: 'crs-sci-g6',
    titleAr: 'تقييم الدوائر الكهربائية (يشمل سؤالاً مقالياً)',
    titleEn: 'Electric Circuits Evaluation (Includes Essay)',
    durationMinutes: 20,
    maxAttempts: 1,
    shuffleQuestions: false,
    shuffleOptions: true,
    passingPercentage: 65,
    questionIds: ['qb-5', 'qb-6'],
  },
];

export const INITIAL_GRADING_QUEUE: GradingQueueItem[] = [
  {
    id: 'sub-101',
    studentId: 'child-salma',
    studentNameAr: 'سلمى عبدالله اليافعي',
    studentNameEn: 'Salma Abdullah Al-Yafei',
    admissionNo: 'ADM-2026-0041',
    courseId: 'crs-sci-g6',
    courseTitleAr: 'العلوم التطبيقية — الدوائر الكهربائية',
    courseTitleEn: 'Integrated Science — Electric Circuits',
    activityType: 'ASSIGNMENT',
    titleAr: 'تقرير تجربة الدوائر الكهربائية المتوازية',
    titleEn: 'Parallel Electric Circuits Lab Report',
    submittedAt: '2026-09-09 14:20',
    attachmentPath: '/media/future-academy-ye/lms/submissions/salma-circuits-lab.pdf',
    submissionExcerptAr:
      'تم قياس شدة التيار في فرعين متوازيين (0.4A لكل فرع) وبقي المصباح الثاني مضيئاً عند فصل المصباح الأول.',
    submissionExcerptEn:
      'Measured 0.4A across each parallel branch; removing Bulb 1 left Bulb 2 illuminated at full brightness.',
    rubric: [
      { id: 'r1', labelAr: 'دقة القياسات والجدول', labelEn: 'Measurement Accuracy & Data Table', maxPoints: 10, awardedPoints: 9 },
      { id: 'r2', labelAr: 'تفسير التوصيل على التوازي', labelEn: 'Parallel Circuit Reasoning', maxPoints: 10, awardedPoints: 10 },
      { id: 'r3', labelAr: 'تنظيم التقرير والرسوم', labelEn: 'Diagram & Report Clarity', maxPoints: 5, awardedPoints: 5 },
    ],
    feedbackAr: 'تحليل ممتاز وقياسات دقيقة جداً في جدول التجربة.',
    feedbackEn: 'Excellent lab analysis and clean multimeter readings.',
    status: 'SUBMITTED',
    gradebookSyncStatus: 'NOT_SYNCED',
  },
  {
    id: 'sub-102',
    studentId: 'st-3',
    studentNameAr: 'عمر فيصل السقاف',
    studentNameEn: 'Omar Faisal Al-Saqqaf',
    admissionNo: 'ADM-2026-0112',
    courseId: 'crs-math-g6',
    courseTitleAr: 'الرياضيات المتقدمة — النسب والمعادلات',
    courseTitleEn: 'Advanced Mathematics — Ratios & Equations',
    activityType: 'ESSAY_QUIZ',
    titleAr: 'تبرير خطوات حل المعادلة الخطية ذات الخطوتين',
    titleEn: 'Two-Step Linear Equation Proof Response',
    submittedAt: '2026-09-09 11:05',
    attachmentPath: null,
    submissionExcerptAr:
      'طرحت 6 من الطرفين أولاً للحفاظ على التوازن (3x = 15) ثم قسمت على 3 لإيجاد x = 5.',
    submissionExcerptEn:
      'Subtracted 6 from both sides first to preserve equality (3x = 15), then divided by 3 to obtain x = 5.',
    rubric: [
      { id: 'r1', labelAr: 'صحة خطوات العزل', labelEn: 'Inverse Operations Correctness', maxPoints: 10, awardedPoints: 9 },
      { id: 'r2', labelAr: 'التحقق بالتعويض', labelEn: 'Substitution Verification', maxPoints: 10, awardedPoints: 8 },
    ],
    feedbackAr: 'خطوات سليمة؛ احرص على كتابة خطوة التحقق النهائية.',
    feedbackEn: 'Sound steps; remember to show the final substitution check.',
    status: 'GRADED',
    gradebookSyncStatus: 'PENDING_APPROVAL',
    approvalRequestCode: 'APR-LMS-2026-019',
  },
];

export const INITIAL_LIVE_SESSIONS: LiveClassroomSession[] = [
  {
    id: 'live-1',
    courseId: 'crs-math-g6',
    courseTitleAr: 'الرياضيات المتقدمة — الصف السادس ب',
    courseTitleEn: 'Advanced Mathematics — Grade 6-B',
    titleAr: 'حصة مباشرة: تطبيقات النسب المئوية والمراجعة',
    titleEn: 'Live Workshop: Percentage Applications & Q&A',
    teacherNameAr: 'أ. عمر باوزير',
    teacherNameEn: 'Omar Bawazir',
    provider: 'JITSI_SELF_HOSTED',
    roomSlug: 'math-g6b-unit1',
    scheduledStart: '2026-09-10 16:00',
    durationMinutes: 45,
    status: 'LIVE',
    recordingMediaPath: null,
    attendance: [
      { studentId: 'child-salma', studentNameAr: 'سلمى عبدالله اليافعي', studentNameEn: 'Salma Abdullah Al-Yafei', status: 'PRESENT', joinedAt: '16:01', durationMinutes: 42 },
      { studentId: 'st-4', studentNameAr: 'مريم خالد الزبيدي', studentNameEn: 'Maryam Khaled Al-Zubaidi', status: 'PRESENT', joinedAt: '16:00', durationMinutes: 45 },
      { studentId: 'st-5', studentNameAr: 'نور محمد الأغبري', studentNameEn: 'Noor Mohammed Al-Aghbari', status: 'LATE', joinedAt: '16:11', durationMinutes: 31 },
    ],
  },
  {
    id: 'live-2',
    courseId: 'crs-sci-g6',
    courseTitleAr: 'العلوم التطبيقية — الصف السادس ب',
    courseTitleEn: 'Integrated Science — Grade 6-B',
    titleAr: 'مناقشة مختبر الدوائر الكهربائية (Zoom)',
    titleEn: 'Electric Circuits Lab Debrief (Zoom)',
    teacherNameAr: 'أ. هدى الشريف',
    teacherNameEn: 'Huda Al-Sharif',
    provider: 'ZOOM',
    externalUrl: 'https://us06web.zoom.us/j/89144201933',
    scheduledStart: '2026-09-11 17:30',
    durationMinutes: 40,
    status: 'SCHEDULED',
    recordingMediaPath: null,
    attendance: [
      { studentId: 'child-salma', studentNameAr: 'سلمى عبدالله اليافعي', studentNameEn: 'Salma Abdullah Al-Yafei', status: 'PRESENT', joinedAt: '17:30', durationMinutes: 40 },
    ],
  },
  {
    id: 'live-3',
    courseId: 'crs-math-g6',
    courseTitleAr: 'الرياضيات المتقدمة — الصف السادس ب',
    courseTitleEn: 'Advanced Mathematics — Grade 6-B',
    titleAr: 'حصة إثرائية: حل مسائل التناسب (Google Meet)',
    titleEn: 'Enrichment Clinic: Ratio Problem Solving (Google Meet)',
    teacherNameAr: 'أ. عمر باوزير',
    teacherNameEn: 'Omar Bawazir',
    provider: 'GOOGLE_MEET',
    externalUrl: 'https://meet.google.com/abc-defg-hij',
    scheduledStart: '2026-09-07 15:00',
    durationMinutes: 45,
    status: 'COMPLETED',
    recordingMediaPath: '/media/future-academy-ye/lms/recordings/math6-enrichment-20260907.mp4',
    attendance: [
      { studentId: 'child-salma', studentNameAr: 'سلمى عبدالله اليافعي', studentNameEn: 'Salma Abdullah Al-Yafei', status: 'PRESENT', joinedAt: '15:00', durationMinutes: 45 },
      { studentId: 'st-4', studentNameAr: 'مريم خالد الزبيدي', studentNameEn: 'Maryam Khaled Al-Zubaidi', status: 'PRESENT', joinedAt: '15:02', durationMinutes: 43 },
      { studentId: 'st-5', studentNameAr: 'نور محمد الأغبري', studentNameEn: 'Noor Mohammed Al-Aghbari', status: 'ABSENT', durationMinutes: 0 },
    ],
  },
];

export const INITIAL_DISCUSSIONS: DiscussionThread[] = [
  {
    id: 'disc-1',
    courseId: 'crs-math-g6',
    lessonId: 'les-math-1',
    authorNameAr: 'سلمى عبدالله اليافعي',
    authorNameEn: 'Salma Abdullah Al-Yafei',
    questionAr: 'هل يمكن تقريب النسبة المئوية لأقرب منزلة عشرية عند قسمة 2 على 3؟',
    questionEn: 'Should we round repeating percentages like 2/3 to one decimal place (66.7%)?',
    createdAt: '2026-09-08 18:15',
    isPinned: true,
    replies: [
      {
        id: 'rep-1',
        authorNameAr: 'أ. عمر باوزير',
        authorNameEn: 'Omar Bawazir',
        authorRole: 'TEACHER',
        bodyAr: 'نعم أحسنتِ يا سلمى! نستخدم منزلة عشرية واحدة (66.7%) ما لم يطلب السؤال منزلتين.',
        bodyEn: 'Great question, Salma! Round to one decimal place (66.7%) unless a problem specifies two.',
        createdAt: '2026-09-08 18:40',
      },
    ],
  },
];

export const INITIAL_PARENT_LMS_SUMMARIES: Record<string, ParentChildLmsSummary> = {
  'child-salma': {
    childId: 'child-salma',
    admissionNo: 'ADM-2026-0041',
    nameAr: 'سلمى عبدالله اليافعي',
    nameEn: 'Salma Abdullah Al-Yafei',
    gradeAr: 'الصف السادس - ب (بنات)',
    gradeEn: 'Grade 6 - B (Girls)',
    overallCompletionPct: 78,
    courses: [
      {
        courseId: 'crs-math-g6',
        titleAr: 'الرياضيات المتقدمة — النسب والمعادلات',
        titleEn: 'Advanced Mathematics — Ratios & Equations',
        completionPct: 75,
        lastActiveAr: 'اليوم · 16:40',
        lastActiveEn: 'Today · 16:40',
      },
      {
        courseId: 'crs-sci-g6',
        titleAr: 'العلوم التطبيقية — الدوائر الكهربائية',
        titleEn: 'Integrated Science — Electric Circuits',
        completionPct: 100,
        lastActiveAr: 'أمس · 19:15',
        lastActiveEn: 'Yesterday · 19:15',
      },
      {
        courseId: 'crs-robotics-honors',
        titleAr: 'مسار التميز: برمجة الروبوتيك (مقفول بالمتطلب)',
        titleEn: 'Honors Track: Robotics (Prerequisite Locked)',
        completionPct: 0,
        lastActiveAr: 'يفتح بعد إتمام الرياضيات',
        lastActiveEn: 'Unlocks after Mathematics',
      },
    ],
    upcomingLiveClasses: [
      {
        sessionId: 'live-1',
        titleAr: 'حصة مباشرة: تطبيقات النسب المئوية (Jitsi مدمج)',
        titleEn: 'Live Workshop: Percentage Applications (Jitsi Embed)',
        provider: 'JITSI_SELF_HOSTED',
        scheduledStart: '2026-09-10 16:00',
        roomSlug: 'math-g6b-unit1',
      },
      {
        sessionId: 'live-2',
        titleAr: 'مناقشة مختبر الدوائر الكهربائية (Zoom)',
        titleEn: 'Electric Circuits Lab Debrief (Zoom)',
        provider: 'ZOOM',
        scheduledStart: '2026-09-11 17:30',
        externalUrl: 'https://us06web.zoom.us/j/89144201933',
      },
    ],
    overdueAssignments: [
      {
        id: 'ov-1',
        courseAr: 'الرياضيات المتقدمة',
        courseEn: 'Advanced Mathematics',
        titleAr: 'ورقة عمل المعادلات ذات الخطوتين (الوحدة 2)',
        titleEn: 'Two-Step Equations Practice Sheet (Unit 2)',
        dueDate: '2026-09-09',
      },
    ],
    recentScores: [
      {
        id: 'sc-1',
        titleAr: 'اختبار الكسور والنسب القصير',
        titleEn: 'Fractions & Ratios Quiz',
        score: 19,
        maxScore: 20,
        gradedAt: '2026-09-08',
        teacherFeedbackAr: 'أداء متفوق وسرعة عالية في التحقق من النواتج.',
        teacherFeedbackEn: 'Outstanding mastery and thorough verification steps.',
      },
      {
        id: 'sc-2',
        titleAr: 'تقرير مختبر الدوائر المتوازية',
        titleEn: 'Parallel Circuits Lab Report',
        score: 24,
        maxScore: 25,
        gradedAt: '2026-09-07',
        teacherFeedbackAr: 'رسم تخطيطي واضح ونتائج قياس دقيقة.',
        teacherFeedbackEn: 'Clear circuit diagram and accurate multimeter readings.',
      },
    ],
  },
  'child-yousef': {
    childId: 'child-yousef',
    admissionNo: 'ADM-2026-0089',
    nameAr: 'يوسف عبدالله اليافعي',
    nameEn: 'Yousef Abdullah Al-Yafei',
    gradeAr: 'الصف الرابع - أ (بنين)',
    gradeEn: 'Grade 4 - A (Boys)',
    overallCompletionPct: 84,
    courses: [
      {
        courseId: 'crs-math-g4',
        titleAr: 'أساسيات الضرب والقسمة — الصف الرابع',
        titleEn: 'Multiplication & Division Foundations — Grade 4',
        completionPct: 88,
        lastActiveAr: 'اليوم · 15:10',
        lastActiveEn: 'Today · 15:10',
      },
      {
        courseId: 'crs-arb-g4',
        titleAr: 'القراءة والفهم اللغوي — الصف الرابع',
        titleEn: 'Arabic Reading & Comprehension — Grade 4',
        completionPct: 80,
        lastActiveAr: 'أمس · 17:20',
        lastActiveEn: 'Yesterday · 17:20',
      },
    ],
    upcomingLiveClasses: [
      {
        sessionId: 'live-g4-1',
        titleAr: 'حصة تفاعلية: حل المسائل اللفظية (Google Meet)',
        titleEn: 'Interactive Clinic: Word Problems (Google Meet)',
        provider: 'GOOGLE_MEET',
        scheduledStart: '2026-09-12 16:30',
        externalUrl: 'https://meet.google.com/xyz-uvwx-rst',
      },
    ],
    overdueAssignments: [],
    recentScores: [
      {
        id: 'sc-y1',
        titleAr: 'اختبار القراءة القصير — الوحدة 1',
        titleEn: 'Unit 1 Reading Comprehension Quiz',
        score: 18,
        maxScore: 20,
        gradedAt: '2026-09-08',
        teacherFeedbackAr: 'تحسن ملحوظ في الإملاء واستخلاص الفكرة الرئيسة.',
        teacherFeedbackEn: 'Strong improvement in spelling and identifying main ideas.',
      },
    ],
  },
};

export const INITIAL_GRADE_STAGE_METRICS: GradeStageLmsMetric[] = [
  {
    stageCode: 'PRE_K',
    stageAr: 'التمهيدي ورياض الأطفال',
    stageEn: 'Pre-0 & Kindergarten',
    gradeRangeAr: 'PRE0 – KG2',
    gradeRangeEn: 'PRE0 – KG2',
    sectionCount: 3,
    activeCourses: 6,
    activeLearners: 92,
    liveAttendancePct: 89.4,
    avgAssessmentPct: 91.2,
    courseCompletionPct: 86.0,
    offlinePacketDownloads: 148,
  },
  {
    stageCode: 'PRIMARY',
    stageAr: 'المرحلة الابتدائية',
    stageEn: 'Primary Stage',
    gradeRangeAr: 'الصفوف 1 – 6 (بنين / بنات)',
    gradeRangeEn: 'Grades 1 – 6 (Boys / Girls)',
    sectionCount: 12,
    activeCourses: 28,
    activeLearners: 416,
    liveAttendancePct: 93.8,
    avgAssessmentPct: 87.6,
    courseCompletionPct: 82.4,
    offlinePacketDownloads: 612,
  },
  {
    stageCode: 'PREP',
    stageAr: 'المرحلة الإعدادية',
    stageEn: 'Preparatory Stage',
    gradeRangeAr: 'الصفوف 7 – 9 (بنين / بنات)',
    gradeRangeEn: 'Grades 7 – 9 (Boys / Girls)',
    sectionCount: 6,
    activeCourses: 21,
    activeLearners: 234,
    liveAttendancePct: 91.5,
    avgAssessmentPct: 84.3,
    courseCompletionPct: 79.1,
    offlinePacketDownloads: 389,
  },
  {
    stageCode: 'SECONDARY',
    stageAr: 'المرحلة الثانوية',
    stageEn: 'Secondary Stage',
    gradeRangeAr: 'الصفوف 10 – 12 (بنين / بنات)',
    gradeRangeEn: 'Grades 10 – 12 (Boys / Girls)',
    sectionCount: 6,
    activeCourses: 24,
    activeLearners: 218,
    liveAttendancePct: 94.2,
    avgAssessmentPct: 85.9,
    courseCompletionPct: 84.5,
    offlinePacketDownloads: 475,
  },
  {
    stageCode: 'COLLEGE',
    stageAr: 'البكالوريوس والدبلوم',
    stageEn: 'College / Undergraduate',
    gradeRangeAr: 'التأسيسي – السنة 4',
    gradeRangeEn: 'Foundation – Year 4',
    sectionCount: 5,
    activeCourses: 18,
    activeLearners: 164,
    liveAttendancePct: 88.7,
    avgAssessmentPct: 81.8,
    courseCompletionPct: 76.8,
    offlinePacketDownloads: 294,
  },
  {
    stageCode: 'POSTGRAD',
    stageAr: 'الدراسات العليا',
    stageEn: 'Post-College / Postgraduate',
    gradeRangeAr: 'دبلوم عالٍ · ماجستير · دكتوراه',
    gradeRangeEn: 'Higher Dip · MSc · PhD',
    sectionCount: 3,
    activeCourses: 9,
    activeLearners: 58,
    liveAttendancePct: 95.6,
    avgAssessmentPct: 89.4,
    courseCompletionPct: 88.2,
    offlinePacketDownloads: 112,
  },
];
