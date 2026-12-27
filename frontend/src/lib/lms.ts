import { clientApiFetch } from "./api";

export type LmsContentFormat = "VIDEO" | "PDF" | "SLIDES" | "RICH_TEXT" | "OFFLINE_PACKET";
export type LmsLiveProvider = "JITSI_SELF_HOSTED" | "ZOOM" | "GOOGLE_MEET" | "MS_TEAMS" | "CUSTOM_URL";
export type LmsBloomLevel = "REMEMBER" | "UNDERSTAND" | "APPLY" | "ANALYZE" | "EVALUATE" | "CREATE";
export type LmsDifficulty = "EASY" | "MEDIUM" | "HARD";

export interface FrontendLmsLesson {
  id: string;
  titleEn: string;
  titleAr: string;
  contentType: LmsContentFormat;
  durationMinutes: number;
  offlineDownloadable: boolean;
  mediaPath?: string;
  bodyEn: string[];
  bodyAr: string[];
}

export interface FrontendLmsCourse {
  id: string;
  code: string;
  titleEn: string;
  titleAr: string;
  gradeEn: string;
  gradeAr: string;
  teacherEn: string;
  teacherAr: string;
  prerequisiteCourseId: string | null;
  lessons: FrontendLmsLesson[];
}

export interface FrontendLiveSession {
  id: string;
  titleEn: string;
  titleAr: string;
  provider: LmsLiveProvider;
  roomSlug?: string;
  externalUrl?: string;
  scheduledStart: string;
  status: "SCHEDULED" | "LIVE" | "COMPLETED";
  recordingPath?: string | null;
}

export interface FrontendQuestionItem {
  id: string;
  subjectCode: string;
  bloom: LmsBloomLevel;
  difficulty: LmsDifficulty;
  points: number;
  promptEn: string;
  promptAr: string;
  options?: Array<{ id: string; en: string; ar: string }>;
  correctOptionId?: string;
}

export interface FrontendStageMetric {
  stageCode: "PRE_K" | "PRIMARY" | "PREP" | "SECONDARY" | "COLLEGE" | "POSTGRAD";
  stageEn: string;
  stageAr: string;
  sections: number;
  activeCourses: number;
  learners: number;
  liveAttendancePct: number;
  avgAssessmentPct: number;
  completionPct: number;
}

const PROVIDER_ALLOWLIST: Record<Exclude<LmsLiveProvider, "JITSI_SELF_HOSTED" | "CUSTOM_URL">, string[]> = {
  ZOOM: ["zoom.us"],
  GOOGLE_MEET: ["meet.google.com"],
  MS_TEAMS: ["teams.microsoft.com", "teams.live.com"],
};

export function validateMeetingUrl(provider: LmsLiveProvider, rawUrl: string): { valid: boolean; url?: string; error?: string } {
  if (provider === "JITSI_SELF_HOSTED") return { valid: true };
  const trimmed = rawUrl.trim();
  if (!trimmed) return { valid: false, error: "Meeting URL is required." };
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return { valid: false, error: "Invalid URL format. Must start with https://." };
  }
  if (parsed.protocol !== "https:") {
    return { valid: false, error: "Only HTTPS meeting links are permitted." };
  }
  if (parsed.username || parsed.password) {
    return { valid: false, error: "Credentials in URL are not permitted." };
  }
  const host = parsed.hostname.toLowerCase();
  if (!host.includes(".") || host === "localhost" || /^(10\.|127\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host)) {
    return { valid: false, error: "Private or loopback hostnames are blocked." };
  }
  if (provider !== "CUSTOM_URL") {
    const allowed = PROVIDER_ALLOWLIST[provider];
    if (!allowed.some((domain) => host === domain || host.endsWith(`.${domain}`))) {
      return { valid: false, error: `Host must match allowlisted domain (${allowed.join(", ")}).` };
    }
  }
  return { valid: true, url: parsed.toString() };
}

export function buildJitsiEmbedUrl(tenantSlug: string, roomSlug: string): string {
  const configuredJitsi = (process.env.NEXT_PUBLIC_JITSI_BASE_URL || "")
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/\/.*$/, "");
  const jitsiHost = configuredJitsi || "meet.jit.si";
  const safeTenant = tenantSlug.toLowerCase().replace(/[^a-z0-9-]/g, "") || "school";
  const safeRoom = roomSlug.toLowerCase().replace(/[^a-z0-9-]/g, "") || "room";
  return `https://${jitsiHost}/${safeTenant}-${safeRoom}`;
}

const ALLOWED_EXTS = new Set([".pdf", ".png", ".jpg", ".jpeg", ".webp", ".docx", ".xlsx", ".pptx", ".txt", ".zip"]);

export function validateMediaSubmissionFilename(fileName: string, tenantSlug: string): { valid: boolean; safePath?: string; error?: string } {
  const clean = fileName.trim();
  if (!clean || clean.includes("..") || clean.includes("/") || clean.includes("\\")) {
    return { valid: false, error: "Invalid filename or disallowed path traversal." };
  }
  const dot = clean.lastIndexOf(".");
  const ext = dot >= 0 ? clean.slice(dot).toLowerCase() : "";
  if (!ALLOWED_EXTS.has(ext)) {
    return { valid: false, error: `Extension ${ext || "(none)"} is blocked by tenant /media/ policy.` };
  }
  const safeTenant = tenantSlug.toLowerCase().replace(/[^a-z0-9-]/g, "") || "tenant";
  const stem = clean.slice(0, dot).toLowerCase().replace(/[^a-z0-9_-]/g, "-").slice(0, 48) || "submission";
  return { valid: true, safePath: `/media/${safeTenant}/lms/submissions/${stem}${ext}` };
}

export const SEED_FRONTEND_COURSES: FrontendLmsCourse[] = [
  {
    id: "crs-math-g7",
    code: "MATH-701",
    titleEn: "Linear Equations & Proportions",
    titleAr: "المعادلات الخطية والتناسب",
    gradeEn: "Grade 7 · Section A",
    gradeAr: "الصف السابع · شعبة أ",
    teacherEn: "Faculty Instructor",
    teacherAr: "عضو هيئة التدريس",
    prerequisiteCourseId: null,
    lessons: [
      {
        id: "les-1",
        titleEn: "Video: Balancing Linear Equations",
        titleAr: "فيديو: مبدأ التوازن في المعادلات الخطية",
        contentType: "VIDEO",
        durationMinutes: 15,
        offlineDownloadable: true,
        mediaPath: "/media/tenant/lms/math7-linear-intro.mp4",
        bodyEn: ["Apply inverse operations equally to both sides of an equation.", "Verify every solution by direct substitution."],
        bodyAr: ["طبّق العمليات العكسية بالتساوي على طرفي المعادلة.", "تحقق من صحة الحل بالتعويض المباشر."],
      },
      {
        id: "les-2",
        titleEn: "Offline Study Packet: Unit 1 Practice",
        titleAr: "حزمة دون اتصال: تمارين الوحدة الأولى",
        contentType: "OFFLINE_PACKET",
        durationMinutes: 20,
        offlineDownloadable: true,
        mediaPath: "/media/tenant/lms/math7-unit1-pack.zip",
        bodyEn: ["Downloadable bilingual workbook with 12 solved ratio exercises."],
        bodyAr: ["كراسة ثنائية اللغة قابلة للتنزيل تحتوي على 12 تمريناً محلولاً."],
      },
    ],
  },
  {
    id: "crs-robotics-g7",
    code: "STEM-702",
    titleEn: "Robotics & Sensor Logic (Honors)",
    titleAr: "الروبوتيك ومنطق المستشعرات (مسار التميز)",
    gradeEn: "Grade 7 · STEM Track",
    gradeAr: "الصف السابع · مسار STEM",
    teacherEn: "Faculty Instructor",
    teacherAr: "عضو هيئة التدريس",
    prerequisiteCourseId: "crs-math-g7",
    lessons: [
      {
        id: "les-3",
        titleEn: "PDF Guide: Ultrasonic Calibration",
        titleAr: "دليل PDF: معايرة مستشعر المسافة",
        contentType: "PDF",
        durationMinutes: 18,
        offlineDownloadable: true,
        mediaPath: "/media/tenant/lms/stem7-ultrasonic.pdf",
        bodyEn: ["Compute object distance from echo duration using d = (v * t) / 2."],
        bodyAr: ["احسب المسافة من زمن الصدى باستخدام المعادلة d = (v * t) / 2."],
      },
    ],
  },
];

export const SEED_FRONTEND_QUESTIONS: FrontendQuestionItem[] = [
  {
    id: "fq-1",
    subjectCode: "MATH-701",
    bloom: "APPLY",
    difficulty: "EASY",
    points: 5,
    promptEn: "Solve for x: 3x + 6 = 21",
    promptAr: "أوجد قيمة x في المعادلة: 3x + 6 = 21",
    options: [
      { id: "a", en: "x = 4", ar: "x = 4" },
      { id: "b", en: "x = 5", ar: "x = 5" },
      { id: "c", en: "x = 6", ar: "x = 6" },
    ],
    correctOptionId: "b",
  },
  {
    id: "fq-2",
    subjectCode: "MATH-701",
    bloom: "ANALYZE",
    difficulty: "MEDIUM",
    points: 5,
    promptEn: "Which ratio is equivalent to 18 / 24?",
    promptAr: "أي نسبة مما يلي مكافئة للكسر 18 / 24؟",
    options: [
      { id: "a", en: "3 / 4", ar: "3 / 4" },
      { id: "b", en: "2 / 3", ar: "2 / 3" },
      { id: "c", en: "5 / 6", ar: "5 / 6" },
    ],
    correctOptionId: "a",
  },
];

export const SEED_FRONTEND_LIVE_SESSIONS: FrontendLiveSession[] = [
  {
    id: "flive-1",
    titleEn: "Live Algebra Workshop (Jitsi Self-Hosted)",
    titleAr: "ورشة الجبر المباشرة (Jitsi مدمج)",
    provider: "JITSI_SELF_HOSTED",
    roomSlug: "math7-algebra-u1",
    scheduledStart: "2026-12-26 16:00",
    status: "LIVE",
    recordingPath: null,
  },
  {
    id: "flive-2",
    titleEn: "STEM Lab Debrief (Zoom)",
    titleAr: "مناقشة مختبر العلوم (Zoom)",
    provider: "ZOOM",
    externalUrl: "https://us06web.zoom.us/j/89144201933",
    scheduledStart: "2026-12-27 17:30",
    status: "SCHEDULED",
    recordingPath: null,
  },
];

export const SEED_FRONTEND_STAGE_METRICS: FrontendStageMetric[] = [
  { stageCode: "PRE_K", stageEn: "Pre-0 & Kindergarten", stageAr: "التمهيدي ورياض الأطفال", sections: 3, activeCourses: 6, learners: 92, liveAttendancePct: 89.4, avgAssessmentPct: 91.2, completionPct: 86.0 },
  { stageCode: "PRIMARY", stageEn: "Primary (G1–G6)", stageAr: "المرحلة الابتدائية (1–6)", sections: 12, activeCourses: 28, learners: 416, liveAttendancePct: 93.8, avgAssessmentPct: 87.6, completionPct: 82.4 },
  { stageCode: "PREP", stageEn: "Preparatory (G7–G9)", stageAr: "المرحلة الإعدادية (7–9)", sections: 6, activeCourses: 21, learners: 234, liveAttendancePct: 91.5, avgAssessmentPct: 84.3, completionPct: 79.1 },
  { stageCode: "SECONDARY", stageEn: "Secondary (G10–G12)", stageAr: "المرحلة الثانوية (10–12)", sections: 6, activeCourses: 24, learners: 218, liveAttendancePct: 94.2, avgAssessmentPct: 85.9, completionPct: 84.5 },
  { stageCode: "COLLEGE", stageEn: "College (Found–Y4)", stageAr: "البكالوريوس (التأسيسي–س4)", sections: 5, activeCourses: 18, learners: 164, liveAttendancePct: 88.7, avgAssessmentPct: 81.8, completionPct: 76.8 },
  { stageCode: "POSTGRAD", stageEn: "Post-College (Dip–PhD)", stageAr: "الدراسات العليا (دبلوم–دكتوراه)", sections: 3, activeCourses: 9, learners: 58, liveAttendancePct: 95.6, avgAssessmentPct: 89.4, completionPct: 88.2 },
];

export async function fetchLmsCourses(locale: "ar" | "en"): Promise<FrontendLmsCourse[] | null> {
  try {
    const rows = await clientApiFetch<Array<Record<string, unknown>>>("/api/v1/lms/courses", { method: "GET", locale });
    if (!Array.isArray(rows) || rows.length === 0) return null;
    return rows.map((row) => ({
      id: String(row.id ?? ""),
      code: String(row.code ?? "LMS"),
      titleEn: String(row.title_en ?? "Course"),
      titleAr: String(row.title_ar ?? row.title_en ?? "مقرر"),
      gradeEn: String(row.section_name_en ?? "Section"),
      gradeAr: String(row.section_name_ar ?? row.section_name_en ?? "الشعبة"),
      teacherEn: String(row.teacher_name_en ?? "Faculty"),
      teacherAr: String(row.teacher_name_ar ?? row.teacher_name_en ?? "المعلم"),
      prerequisiteCourseId: row.prerequisite_course_id ? String(row.prerequisite_course_id) : null,
      lessons: [],
    }));
  } catch {
    return null;
  }
}

export async function postLessonProgress(lessonId: string, watchedSeconds: number, completed: boolean, locale: "ar" | "en"): Promise<void> {
  try {
    await clientApiFetch(`/api/v1/lms/lessons/${lessonId}/progress`, {
      method: "POST",
      locale,
      body: JSON.stringify({ watched_seconds: watchedSeconds, is_completed: completed }),
    });
  } catch {
    // Offline/preview fallback handled optimistically
  }
}

export async function postGradebookSyncRequest(payload: { submissionId: string; score: number; maxScore: number }, locale: "ar" | "en"): Promise<void> {
  try {
    await clientApiFetch("/api/v1/lms/gradebook-sync", {
      method: "POST",
      locale,
      body: JSON.stringify({
        source_type: "ASSIGNMENT_SUBMISSION",
        source_id: payload.submissionId,
        score: payload.score,
        max_score: payload.maxScore,
      }),
    });
  } catch {
    // Offline/preview fallback handled optimistically
  }
}
