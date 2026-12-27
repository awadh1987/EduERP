import { useMemo, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Download,
  ExternalLink,
  FileText,
  Film,
  Layers,
  Lock,
  Plus,
  Search,
  Send,
  ShieldCheck,
  Sliders,
  Video,
} from 'lucide-react';
import type { PortalLocale, SchoolBrandPreset } from '../../utils/frontendPortalsLogic';
import {
  buildLiveJoinConfig,
  evaluateRubricScore,
  filterQuestionBank,
  validateExternalMeetingUrl,
  validateStudentMediaUpload,
  type BloomLevel,
  type DifficultyLevel,
  type GradingQueueItem,
  type LiveClassroomSession,
  type LiveProviderType,
  type LmsAssessment,
  type LmsContentType,
  type LmsCourse,
  type QuestionBankItem,
} from '../../utils/onlineLearningLogic';

interface TeacherCourseStudioProps {
  locale: PortalLocale;
  brand: SchoolBrandPreset;
  actorRole: string;
  courses: LmsCourse[];
  onCoursesChange: (next: LmsCourse[]) => void;
  questionBank: QuestionBankItem[];
  onQuestionBankChange: (next: QuestionBankItem[]) => void;
  assessments: LmsAssessment[];
  onAssessmentsChange: (next: LmsAssessment[]) => void;
  gradingQueue: GradingQueueItem[];
  onGradingQueueChange: (next: GradingQueueItem[]) => void;
  liveSessions: LiveClassroomSession[];
  onLiveSessionsChange: (next: LiveClassroomSession[]) => void;
}

type StudioTab = 'courses' | 'assessments' | 'grading' | 'live';

const BLOOM_LEVELS: BloomLevel[] = [
  'REMEMBER',
  'UNDERSTAND',
  'APPLY',
  'ANALYZE',
  'EVALUATE',
  'CREATE',
];

const DIFFICULTIES: DifficultyLevel[] = ['EASY', 'MEDIUM', 'HARD'];

const CONTENT_TYPES: Array<{ value: LmsContentType; labelAr: string; labelEn: string }> = [
  { value: 'VIDEO', labelAr: 'فيديو تعليمي', labelEn: 'Video Lesson' },
  { value: 'PDF', labelAr: 'ملف PDF', labelEn: 'PDF Document' },
  { value: 'SLIDES', labelAr: 'شرائح عرض', labelEn: 'Presentation Slides' },
  { value: 'RICH_TEXT', labelAr: 'نص تفاعلي', labelEn: 'Rich Text' },
  { value: 'OFFLINE_PACKET', labelAr: 'حزمة للعمل دون اتصال', labelEn: 'Offline Packet' },
];

export function TeacherCourseStudio({
  locale,
  brand,
  actorRole,
  courses,
  onCoursesChange,
  questionBank,
  onQuestionBankChange,
  assessments,
  onAssessmentsChange,
  gradingQueue,
  onGradingQueueChange,
  liveSessions,
  onLiveSessionsChange,
}: TeacherCourseStudioProps) {
  const isAr = locale === 'ar';
  const [activeTab, setActiveTab] = useState<StudioTab>('courses');
  const [selectedCourseId, setSelectedCourseId] = useState<string>(courses[0]?.id ?? '');
  const [studioNotice, setStudioNotice] = useState<string | null>(null);

  // Add Lesson Form state
  const [lessonTitleEn, setLessonTitleEn] = useState('');
  const [lessonTitleAr, setLessonTitleAr] = useState('');
  const [lessonType, setLessonType] = useState<LmsContentType>('VIDEO');
  const [lessonDuration, setLessonDuration] = useState('15');
  const [lessonOffline, setLessonOffline] = useState(true);

  // Question Bank & Assessment state
  const [bloomFilter, setBloomFilter] = useState<BloomLevel | 'ALL'>('ALL');
  const [difficultyFilter, setDifficultyFilter] = useState<DifficultyLevel | 'ALL'>('ALL');
  const [qbSearch, setQbSearch] = useState('');
  const [newQPromptEn, setNewQPromptEn] = useState('');
  const [newQPromptAr, setNewQPromptAr] = useState('');
  const [newQBloom, setNewQBloom] = useState<BloomLevel>('APPLY');
  const [newQDifficulty, setNewQDifficulty] = useState<DifficultyLevel>('MEDIUM');
  const [assessmentTitleEn, setAssessmentTitleEn] = useState('');
  const [assessmentDuration, setAssessmentDuration] = useState('20');
  const [shuffleQuestions, setShuffleQuestions] = useState(true);
  const [shuffleOptions, setShuffleOptions] = useState(true);

  // Grading Queue state
  const [selectedSubmissionId, setSelectedSubmissionId] = useState<string>(
    gradingQueue[0]?.id ?? '',
  );

  // Live Classroom Scheduler state
  const [liveTitleEn, setLiveTitleEn] = useState('');
  const [liveTitleAr, setLiveTitleAr] = useState('');
  const [liveProvider, setLiveProvider] = useState<LiveProviderType>('JITSI_SELF_HOSTED');
  const [liveExternalUrl, setLiveExternalUrl] = useState('');
  const [liveScheduledAt, setLiveScheduledAt] = useState('2026-09-14 16:00');
  const [liveUrlError, setLiveUrlError] = useState<string | null>(null);
  const [embeddedSessionId, setEmbeddedSessionId] = useState<string | null>(null);
  const [recordingInput, setRecordingInput] = useState<Record<string, string>>({});

  const selectedCourse = courses.find((c) => c.id === selectedCourseId) ?? courses[0];
  const selectedSubmission =
    gradingQueue.find((g) => g.id === selectedSubmissionId) ?? gradingQueue[0];

  const filteredQuestions = useMemo(
    () =>
      filterQuestionBank(questionBank, {
        bloom: bloomFilter,
        difficulty: difficultyFilter,
        query: qbSearch,
      }),
    [questionBank, bloomFilter, difficultyFilter, qbSearch],
  );

  function handleAddLesson(e: FormEvent) {
    e.preventDefault();
    if (!selectedCourse || !lessonTitleEn.trim()) return;
    const targetModule = selectedCourse.modules[0];
    if (!targetModule) return;

    const newLessonId = `les-${Date.now()}`;
    const ext =
      lessonType === 'VIDEO'
        ? '.mp4'
        : lessonType === 'PDF'
          ? '.pdf'
          : lessonType === 'SLIDES'
            ? '.pptx'
            : lessonType === 'OFFLINE_PACKET'
              ? '.zip'
              : undefined;

    const updatedCourses = courses.map((c) => {
      if (c.id !== selectedCourse.id) return c;
      return {
        ...c,
        modules: c.modules.map((m, idx) =>
          idx === 0
            ? {
                ...m,
                lessons: [
                  ...m.lessons,
                  {
                    id: newLessonId,
                    moduleId: m.id,
                    orderIndex: m.lessons.length + 1,
                    titleEn: lessonTitleEn.trim(),
                    titleAr: lessonTitleAr.trim() || lessonTitleEn.trim(),
                    contentType: lessonType,
                    durationMinutes: Math.max(5, Number(lessonDuration) || 15),
                    isMandatory: true,
                    offlineDownloadable: lessonOffline || lessonType === 'OFFLINE_PACKET',
                    offlinePacketSizeMb: lessonOffline ? 2.1 : undefined,
                    mediaPath: ext
                      ? `/media/${brand.slug}/lms/${newLessonId}${ext}`
                      : undefined,
                    summaryAr: 'درس مضاف حديثاً من استوديو المعلم.',
                    summaryEn: 'Newly authored lesson from Teacher Course Studio.',
                    bodyBlocksAr: ['تم حفظ محتوى الدرس وربطه بمسار المقرر بنجاح.'],
                    bodyBlocksEn: ['Lesson content saved and linked to the active course module.'],
                  },
                ],
              }
            : m,
        ),
      };
    });

    onCoursesChange(updatedCourses);
    setLessonTitleEn('');
    setLessonTitleAr('');
    setStudioNotice(
      isAr
        ? 'تمت إضافة الدرس إلى الوحدة الدراسية وحفظه في مسار /media/ المعزول.'
        : 'Lesson added to module and linked to tenant-isolated /media/ storage.',
    );
  }

  function handleUpdatePrerequisite(prereqId: string) {
    if (!selectedCourse) return;
    const normalized = prereqId === 'NONE' ? null : prereqId;
    onCoursesChange(
      courses.map((c) =>
        c.id === selectedCourse.id ? { ...c, prerequisiteCourseId: normalized } : c,
      ),
    );
    setStudioNotice(
      isAr
        ? 'تم تحديث متطلب فتح المقرر بنجاح.'
        : 'Course prerequisite lock updated.',
    );
  }

  function handleAddQuestion(e: FormEvent) {
    e.preventDefault();
    if (!newQPromptEn.trim()) return;
    const item: QuestionBankItem = {
      id: `qb-${Date.now()}`,
      subjectCode: selectedCourse?.code ?? 'MATH-601',
      questionType: 'MCQ_SINGLE',
      bloomLevel: newQBloom,
      difficulty: newQDifficulty,
      points: 5,
      promptEn: newQPromptEn.trim(),
      promptAr: newQPromptAr.trim() || newQPromptEn.trim(),
      options: [
        { id: 'a', labelAr: 'الخيار أ', labelEn: 'Option A' },
        { id: 'b', labelAr: 'الخيار ب', labelEn: 'Option B' },
      ],
      correctOptionId: 'a',
    };
    onQuestionBankChange([item, ...questionBank]);
    setNewQPromptEn('');
    setNewQPromptAr('');
    setStudioNotice(
      isAr ? 'تمت إضافة السؤال إلى بنك الأسئلة.' : 'Question added to the Question Bank.',
    );
  }

  function handleCreateAssessment(e: FormEvent) {
    e.preventDefault();
    if (!assessmentTitleEn.trim() || !selectedCourse) return;
    const nextAsm: LmsAssessment = {
      id: `asm-${Date.now()}`,
      courseId: selectedCourse.id,
      titleEn: assessmentTitleEn.trim(),
      titleAr: assessmentTitleEn.trim(),
      durationMinutes: Math.max(5, Number(assessmentDuration) || 20),
      maxAttempts: 2,
      shuffleQuestions,
      shuffleOptions,
      passingPercentage: 65,
      questionIds: filteredQuestions.slice(0, 4).map((q) => q.id),
    };
    onAssessmentsChange([nextAsm, ...assessments]);
    setAssessmentTitleEn('');
    setStudioNotice(
      isAr
        ? 'تم إنشاء الاختبار الموقوت مع إعدادات خلط الأسئلة.'
        : 'Timed assessment created with shuffle configuration.',
    );
  }

  function handleRubricScoreChange(submissionId: string, criterionId: string, value: number) {
    onGradingQueueChange(
      gradingQueue.map((item) =>
        item.id !== submissionId
          ? item
          : {
              ...item,
              status: 'GRADED',
              rubric: item.rubric.map((r) =>
                r.id === criterionId
                  ? { ...r, awardedPoints: Math.max(0, Math.min(r.maxPoints, value)) }
                  : r,
              ),
            },
      ),
    );
  }

  function handleFeedbackChange(submissionId: string, lang: 'ar' | 'en', value: string) {
    onGradingQueueChange(
      gradingQueue.map((item) =>
        item.id !== submissionId
          ? item
          : lang === 'ar'
            ? { ...item, feedbackAr: value }
            : { ...item, feedbackEn: value },
      ),
    );
  }

  function handleRequestGradebookSync(submission: GradingQueueItem) {
    const code = `APR-LMS-2026-${String(Math.floor(100 + Math.random() * 899))}`;
    onGradingQueueChange(
      gradingQueue.map((item) =>
        item.id === submission.id
          ? {
              ...item,
              status: 'GRADED',
              gradebookSyncStatus: 'PENDING_APPROVAL',
              approvalRequestCode: code,
            }
          : item,
      ),
    );
    setStudioNotice(
      isAr
        ? `تم إرسال طلب ترحيل الدرجة إلى سجل الاختبارات (exam_results) وفق ضابط التدقيق المزدوج (${code}).`
        : `Maker-Checker sync request (${code}) queued for Principal approval before posting into exam_results.`,
    );
  }

  function handleApproveGradebookSync(submission: GradingQueueItem) {
    if (actorRole === 'teacher') {
      setStudioNotice(
        isAr
          ? 'ضابط التدقيق المزدوج: لا يجوز للمعلم اعتماد ترحيل درجاته ذاتياً — يتطلب اعتماد مدير المدرسة.'
          : 'Maker-Checker control: Teachers cannot self-approve gradebook sync requests. Principal/Admin sign-off required.',
      );
      return;
    }
    onGradingQueueChange(
      gradingQueue.map((item) =>
        item.id === submission.id
          ? {
              ...item,
              gradebookSyncStatus: 'APPROVED',
              examResultId: `EXR-2026-${submission.id.slice(-3)}`,
            }
          : item,
      ),
    );
    setStudioNotice(
      isAr
        ? `تم اعتماد الترحيل وتحديث سجل الدرجات الرسمي للطالب (${submission.studentNameAr}).`
        : `Approved and synced final grade into exam_results for ${submission.studentNameEn}.`,
    );
  }

  function handleScheduleLiveSession(e: FormEvent) {
    e.preventDefault();
    setLiveUrlError(null);
    if (!liveTitleEn.trim() || !selectedCourse) return;

    const validation = validateExternalMeetingUrl(liveProvider, liveExternalUrl);
    if (!validation.valid) {
      setLiveUrlError(isAr ? validation.errorAr ?? '' : validation.errorEn ?? '');
      return;
    }

    const slug = `${selectedCourse.code.toLowerCase()}-${Date.now().toString(36).slice(-4)}`;
    const nextSession: LiveClassroomSession = {
      id: `live-${Date.now()}`,
      courseId: selectedCourse.id,
      courseTitleAr: selectedCourse.titleAr,
      courseTitleEn: selectedCourse.titleEn,
      titleEn: liveTitleEn.trim(),
      titleAr: liveTitleAr.trim() || liveTitleEn.trim(),
      teacherNameAr: selectedCourse.teacherNameAr,
      teacherNameEn: selectedCourse.teacherNameEn,
      provider: liveProvider,
      roomSlug: liveProvider === 'JITSI_SELF_HOSTED' ? slug : undefined,
      externalUrl: liveProvider === 'JITSI_SELF_HOSTED' ? undefined : validation.normalizedUrl,
      scheduledStart: liveScheduledAt,
      durationMinutes: 45,
      status: 'SCHEDULED',
      recordingMediaPath: null,
      attendance: [
        {
          studentId: 'child-salma',
          studentNameAr: 'سلمى عبدالله اليافعي',
          studentNameEn: 'Salma Abdullah Al-Yafei',
          status: 'PRESENT',
          joinedAt: liveScheduledAt.slice(-5),
          durationMinutes: 45,
        },
      ],
    };

    onLiveSessionsChange([nextSession, ...liveSessions]);
    setLiveTitleEn('');
    setLiveTitleAr('');
    setLiveExternalUrl('');
    setStudioNotice(
      isAr
        ? 'تمت جدولة الحصة الافتراضية المباشرة وإرسال التذكير في قائمة الإشعارات.'
        : 'Live classroom session scheduled and queued for parent/student reminders.',
    );
  }

  function handleCycleAttendance(sessionId: string, studentId: string) {
    const order: Array<'PRESENT' | 'LATE' | 'ABSENT'> = ['PRESENT', 'LATE', 'ABSENT'];
    onLiveSessionsChange(
      liveSessions.map((sess) => {
        if (sess.id !== sessionId) return sess;
        return {
          ...sess,
          attendance: sess.attendance.map((row) => {
            if (row.studentId !== studentId) return row;
            const nextStatus = order[(order.indexOf(row.status) + 1) % order.length];
            return {
              ...row,
              status: nextStatus,
              durationMinutes: nextStatus === 'ABSENT' ? 0 : nextStatus === 'LATE' ? 25 : 45,
            };
          }),
        };
      }),
    );
  }

  function handleAttachRecording(sessionId: string) {
    const rawFile = (recordingInput[sessionId] ?? '').trim();
    if (!rawFile) return;
    // Allow .mp4 / .pdf / .zip recordings confined to /media/
    const isMp4 = rawFile.toLowerCase().endsWith('.mp4') && !rawFile.includes('..') && !rawFile.includes('/');
    if (!isMp4) {
      const mediaCheck = validateStudentMediaUpload(rawFile, 1024 * 1024, brand.slug);
      if (!mediaCheck.valid) {
        setStudioNotice(
          isAr
            ? 'يرجى إدخال اسم ملف تسجيل آمن (.mp4 أو .pdf) بدون مسارات خارجية.'
            : 'Please provide a safe recording filename (.mp4 or .pdf) without path traversal.',
        );
        return;
      }
    }
    const safePath = `/media/${brand.slug}/lms/recordings/${rawFile.toLowerCase().replace(/[^a-z0-9._-]/g, '-')}`;
    onLiveSessionsChange(
      liveSessions.map((s) => (s.id === sessionId ? { ...s, recordingMediaPath: safePath } : s)),
    );
    setRecordingInput((prev) => ({ ...prev, [sessionId]: '' }));
    setStudioNotice(
      isAr
        ? `تم إرفاق تسجيل الحصة في المسار المعزول (${safePath}).`
        : `Session recording attached at tenant path (${safePath}).`,
    );
  }

  return (
    <div className="space-y-6">
      {/* Studio Header & Segmented Sub-Navigation */}
      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="font-display text-lg font-bold text-slate-900">
              {isAr ? 'استوديو المعلم للتعليم الإلكتروني' : 'Teacher Online Learning Studio'}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              {isAr
                ? 'بناء المقررات والوحدات، بنك الأسئلة، طابور التصحيح، والفصول الافتراضية المباشرة.'
                : 'Author bilingual courses, Bloom-tagged question banks, rubric grading queues, and dual-mode live classrooms.'}
            </p>
          </div>

          <div
            role="tablist"
            aria-label={isAr ? 'أقسام استوديو التعليم الإلكتروني' : 'Online Learning Studio sections'}
            className="flex flex-wrap items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 p-1"
          >
            {(
              [
                { key: 'courses', icon: BookOpen, ar: 'المقررات والدروس', en: 'Course Builder' },
                { key: 'assessments', icon: Sliders, ar: 'بنك الأسئلة والاختبارات', en: 'Question Bank & Quizzes' },
                { key: 'grading', icon: ClipboardCheck, ar: 'التصحيح وسجل الدرجات', en: 'Grading Queue' },
                { key: 'live', icon: Video, ar: 'الفصول المباشرة', en: 'Live Classrooms' },
              ] as const
            ).map((tab) => {
              const Icon = tab.icon;
              const active = activeTab === tab.key;
              return (
                <button
                  key={tab.key}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => {
                    setActiveTab(tab.key);
                    setStudioNotice(null);
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap ${
                    active
                      ? 'bg-white text-slate-900 shadow-xs'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isAr ? tab.ar : tab.en}</span>
                </button>
              );
            })}
          </div>
        </div>

        {studioNotice && (
          <div className="mt-4 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-medium text-emerald-900">
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{studioNotice}</span>
          </div>
        )}
      </div>

      {/* TAB 1: COURSE / MODULE / LESSON BUILDER */}
      {activeTab === 'courses' && selectedCourse && (
        <div className="grid items-start gap-6 lg:grid-cols-12">
          {/* Course List Column */}
          <div className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-4 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="font-display text-sm font-bold text-slate-900">
                {isAr ? 'المقررات النشطة' : 'Active Courses'}
              </h3>
              <span className="text-xs font-semibold text-slate-500 tabular-nums">
                {courses.length} {isAr ? 'مقررات' : 'courses'}
              </span>
            </div>

            <div className="divide-y divide-slate-100">
              {courses.map((course) => {
                const selected = course.id === selectedCourse.id;
                const totalLessons = course.modules.reduce((s, m) => s + m.lessons.length, 0);
                return (
                  <button
                    key={course.id}
                    type="button"
                    onClick={() => setSelectedCourseId(course.id)}
                    className={`w-full py-3 px-2.5 text-start transition-colors rounded-lg ${
                      selected ? 'bg-slate-100/90' : 'hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 text-[11px] font-medium text-slate-500">
                      <span className="font-mono font-semibold text-slate-700">{course.code}</span>
                      <span className="tabular-nums">
                        {totalLessons} {isAr ? 'دروس' : 'lessons'} · {course.enrolledCount}{' '}
                        {isAr ? 'طالب' : 'students'}
                      </span>
                    </div>
                    <div className="mt-1 text-sm font-bold text-slate-900">
                      {isAr ? course.titleAr : course.titleEn}
                    </div>
                    <div className="mt-1 flex items-center gap-2 text-xs text-slate-500">
                      <span>{isAr ? course.gradeLabelAr : course.gradeLabelEn}</span>
                      {course.prerequisiteCourseId && (
                        <>
                          <span>·</span>
                          <span className="inline-flex items-center gap-1 text-amber-700 font-medium">
                            <Lock className="h-3 w-3" aria-hidden="true" />
                            {isAr ? 'له متطلب سابق' : 'Prerequisite'}
                          </span>
                        </>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Course Structure + Add Lesson Column */}
          <div className="space-y-6 lg:col-span-8">
            <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
                <div>
                  <div className="text-xs font-mono font-semibold text-slate-500">
                    {selectedCourse.code} · {isAr ? selectedCourse.gradeLabelAr : selectedCourse.gradeLabelEn}
                  </div>
                  <h3 className="mt-1 font-display text-base font-bold text-slate-900">
                    {isAr ? selectedCourse.titleAr : selectedCourse.titleEn}
                  </h3>
                </div>

                <div className="min-w-[220px]">
                  <label
                    htmlFor="course-prereq-select"
                    className="block text-[11px] font-semibold text-slate-600 mb-1"
                  >
                    {isAr ? 'المتطلب السابق للمقرر' : 'Prerequisite Course Lock'}
                  </label>
                  <select
                    id="course-prereq-select"
                    value={selectedCourse.prerequisiteCourseId ?? 'NONE'}
                    onChange={(e) => handleUpdatePrerequisite(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-800"
                  >
                    <option value="NONE">{isAr ? 'بدون متطلب سابق (مفتوح)' : 'No prerequisite (Open)'}</option>
                    {courses
                      .filter((c) => c.id !== selectedCourse.id)
                      .map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.code} — {isAr ? c.titleAr : c.titleEn}
                        </option>
                      ))}
                  </select>
                </div>
              </div>

              {/* Modules & Lessons List */}
              <div className="space-y-4">
                {selectedCourse.modules.map((mod) => (
                  <div key={mod.id} className="space-y-2">
                    <div className="flex items-center justify-between text-xs font-bold text-slate-800">
                      <span className="inline-flex items-center gap-1.5">
                        <Layers className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
                        {isAr ? mod.titleAr : mod.titleEn}
                      </span>
                      <span className="text-slate-500 tabular-nums">
                        {mod.lessons.length} {isAr ? 'دروس' : 'lessons'}
                      </span>
                    </div>
                    <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                      {mod.lessons.map((les) => (
                        <div
                          key={les.id}
                          className="flex items-start justify-between gap-3 px-3.5 py-2.5 text-xs"
                        >
                          <div className="flex items-start gap-2.5 min-w-0 flex-1">
                            {les.contentType === 'VIDEO' ? (
                              <Film className="h-4 w-4 shrink-0 mt-0.5 text-slate-500" aria-hidden="true" />
                            ) : les.contentType === 'OFFLINE_PACKET' ? (
                              <Download className="h-4 w-4 shrink-0 mt-0.5 text-emerald-700" aria-hidden="true" />
                            ) : (
                              <FileText className="h-4 w-4 shrink-0 mt-0.5 text-slate-500" aria-hidden="true" />
                            )}
                            <div className="min-w-0 flex-1">
                              <div className="font-semibold text-slate-900 truncate">
                                {isAr ? les.titleAr : les.titleEn}
                              </div>
                              <div className="text-[11px] text-slate-500 truncate">
                                {les.contentType} · {les.durationMinutes}{' '}
                                {isAr ? 'دقيقة' : 'min'}
                                {les.offlineDownloadable
                                  ? isAr
                                    ? ' · متاح دون اتصال'
                                    : ' · Offline Packet Ready'
                                  : ''}
                                {les.mediaPath ? ` · ${les.mediaPath}` : ''}
                              </div>
                            </div>
                          </div>
                          <span className="text-[11px] font-semibold text-slate-600 shrink-0 whitespace-nowrap pt-0.5">
                            {les.isMandatory
                              ? isAr
                                ? 'إلزامي'
                                : 'Mandatory'
                              : isAr
                                ? 'اختياري'
                                : 'Optional'}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Add Lesson Form */}
            <form
              onSubmit={handleAddLesson}
              className="rounded-xl border border-slate-200 bg-white p-5 space-y-4"
            >
              <h3 className="font-display text-sm font-bold text-slate-900">
                {isAr ? 'إضافة درس جديد إلى الوحدة الأولى' : 'Add Lesson to Unit 1'}
              </h3>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="new-lesson-en" className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'عنوان الدرس (إنجليزي) *' : 'Lesson Title (English) *'}
                  </label>
                  <input
                    id="new-lesson-en"
                    type="text"
                    required
                    value={lessonTitleEn}
                    onChange={(e) => setLessonTitleEn(e.target.value)}
                    placeholder="Worked Examples: Discount Percentages"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
                  />
                </div>
                <div>
                  <label htmlFor="new-lesson-ar" className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'عنوان الدرس (عربي)' : 'Lesson Title (Arabic)'}
                  </label>
                  <input
                    id="new-lesson-ar"
                    type="text"
                    dir="rtl"
                    value={lessonTitleAr}
                    onChange={(e) => setLessonTitleAr(e.target.value)}
                    placeholder="أمثلة محلولة: حساب نسب الخصم"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
                  />
                </div>
                <div>
                  <label htmlFor="new-lesson-type" className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'نوع المحتوى' : 'Content Format'}
                  </label>
                  <select
                    id="new-lesson-type"
                    value={lessonType}
                    onChange={(e) => setLessonType(e.target.value as LmsContentType)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800"
                  >
                    {CONTENT_TYPES.map((ct) => (
                      <option key={ct.value} value={ct.value}>
                        {isAr ? ct.labelAr : ct.labelEn}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex items-end gap-4">
                  <div className="flex-1">
                    <label htmlFor="new-lesson-min" className="block text-xs font-semibold text-slate-700 mb-1">
                      {isAr ? 'المدة (دقائق)' : 'Duration (min)'}
                    </label>
                    <input
                      id="new-lesson-min"
                      type="number"
                      min={5}
                      max={120}
                      value={lessonDuration}
                      onChange={(e) => setLessonDuration(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 tabular-nums"
                    />
                  </div>
                  <label className="inline-flex items-center gap-2 pb-2 text-xs font-medium text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={lessonOffline}
                      onChange={(e) => setLessonOffline(e.target.checked)}
                      className="rounded border-slate-300"
                    />
                    <span>{isAr ? 'حزمة دون اتصال' : 'Offline packet'}</span>
                  </label>
                </div>
              </div>
              <button
                type="submit"
                className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'إضافة الدرس للمقرر' : 'Add Lesson to Course'}</span>
              </button>
            </form>
          </div>
        </div>
      )}

      {/* TAB 2: QUESTION BANK & TIMED ASSESSMENT BUILDER */}
      {activeTab === 'assessments' && (
        <div className="grid items-start gap-6 lg:grid-cols-12">
          <div className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-7 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="font-display text-sm font-bold text-slate-900">
                {isAr ? 'بنك الأسئلة المصنّف حسب بلوم' : "Bloom's Taxonomy Question Bank"}
              </h3>
              <span className="text-xs font-semibold text-slate-500 tabular-nums">
                {filteredQuestions.length} / {questionBank.length}{' '}
                {isAr ? 'سؤال' : 'questions'}
              </span>
            </div>

            <div className="grid gap-2.5 sm:grid-cols-3">
              <div className="relative">
                <Search className="pointer-events-none absolute top-2.5 start-2.5 h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                <input
                  type="text"
                  value={qbSearch}
                  onChange={(e) => setQbSearch(e.target.value)}
                  placeholder={isAr ? 'بحث في الأسئلة...' : 'Search questions...'}
                  aria-label={isAr ? 'بحث في بنك الأسئلة' : 'Search question bank'}
                  className="w-full rounded-lg border border-slate-300 ps-8 pe-3 py-1.5 text-xs text-slate-900"
                />
              </div>
              <select
                aria-label={isAr ? 'تصفية حسب مستوى بلوم' : 'Filter by Bloom level'}
                value={bloomFilter}
                onChange={(e) => setBloomFilter(e.target.value as BloomLevel | 'ALL')}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800"
              >
                <option value="ALL">{isAr ? 'كل مستويات بلوم' : 'All Bloom Levels'}</option>
                {BLOOM_LEVELS.map((lvl) => (
                  <option key={lvl} value={lvl}>
                    {lvl}
                  </option>
                ))}
              </select>
              <select
                aria-label={isAr ? 'تصفية حسب الصعوبة' : 'Filter by difficulty'}
                value={difficultyFilter}
                onChange={(e) => setDifficultyFilter(e.target.value as DifficultyLevel | 'ALL')}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800"
              >
                <option value="ALL">{isAr ? 'كل مستويات الصعوبة' : 'All Difficulties'}</option>
                {DIFFICULTIES.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </div>

            <div className="divide-y divide-slate-100">
              {filteredQuestions.map((q) => (
                <div key={q.id} className="py-3 space-y-1">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-medium text-slate-500">
                    <span>
                      <span className="font-mono font-semibold text-slate-700">{q.subjectCode}</span>
                      {' · '}
                      {q.questionType}
                      {' · '}
                      {q.bloomLevel}
                      {' · '}
                      <span
                        className={
                          q.difficulty === 'HARD'
                            ? 'text-rose-700 font-semibold'
                            : q.difficulty === 'MEDIUM'
                              ? 'text-amber-700 font-semibold'
                              : 'text-emerald-700 font-semibold'
                        }
                      >
                        {q.difficulty}
                      </span>
                    </span>
                    <span className="font-semibold text-slate-700 tabular-nums">
                      {q.points} {isAr ? 'درجات' : 'pts'}
                    </span>
                  </div>
                  <div className="text-xs font-semibold text-slate-900">
                    {isAr ? q.promptAr : q.promptEn}
                  </div>
                </div>
              ))}
              {filteredQuestions.length === 0 && (
                <div className="py-6 text-center text-xs text-slate-500">
                  {isAr
                    ? 'لا توجد أسئلة مطابقة لمعايير التصفية الحالية.'
                    : 'No questions match the selected Bloom or difficulty filters.'}
                </div>
              )}
            </div>
          </div>

          <div className="space-y-6 lg:col-span-5">
            {/* Add Question Form */}
            <form
              onSubmit={handleAddQuestion}
              className="rounded-xl border border-slate-200 bg-white p-5 space-y-3"
            >
              <h3 className="font-display text-sm font-bold text-slate-900">
                {isAr ? 'إضافة سؤال جديد للبنك' : 'Author New Question'}
              </h3>
              <div>
                <label htmlFor="qb-prompt-en" className="block text-xs font-semibold text-slate-700 mb-1">
                  {isAr ? 'نص السؤال (إنجليزي) *' : 'Question Prompt (English) *'}
                </label>
                <input
                  id="qb-prompt-en"
                  type="text"
                  required
                  value={newQPromptEn}
                  onChange={(e) => setNewQPromptEn(e.target.value)}
                  placeholder="Calculate 15% of 240 YER."
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              </div>
              <div>
                <label htmlFor="qb-prompt-ar" className="block text-xs font-semibold text-slate-700 mb-1">
                  {isAr ? 'نص السؤال (عربي)' : 'Question Prompt (Arabic)'}
                </label>
                <input
                  id="qb-prompt-ar"
                  type="text"
                  dir="rtl"
                  value={newQPromptAr}
                  onChange={(e) => setNewQPromptAr(e.target.value)}
                  placeholder="احسب 15% من مبلغ 240 ريال."
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              </div>
              <div className="grid grid-cols-2 gap-2.5">
                <select
                  aria-label="New question Bloom level"
                  value={newQBloom}
                  onChange={(e) => setNewQBloom(e.target.value as BloomLevel)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  {BLOOM_LEVELS.map((lvl) => (
                    <option key={lvl} value={lvl}>
                      {lvl}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="New question difficulty"
                  value={newQDifficulty}
                  onChange={(e) => setNewQDifficulty(e.target.value as DifficultyLevel)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  {DIFFICULTIES.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
              </div>
              <button
                type="submit"
                className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'حفظ في بنك الأسئلة' : 'Save to Question Bank'}</span>
              </button>
            </form>

            {/* Timed Assessment Builder */}
            <form
              onSubmit={handleCreateAssessment}
              className="rounded-xl border border-slate-200 bg-white p-5 space-y-3"
            >
              <h3 className="font-display text-sm font-bold text-slate-900">
                {isAr ? 'منشئ الاختبار الموقوت' : 'Timed Assessment Builder'}
              </h3>
              <div>
                <label htmlFor="asm-title" className="block text-xs font-semibold text-slate-700 mb-1">
                  {isAr ? 'عنوان الاختبار *' : 'Assessment Title *'}
                </label>
                <input
                  id="asm-title"
                  type="text"
                  required
                  value={assessmentTitleEn}
                  onChange={(e) => setAssessmentTitleEn(e.target.value)}
                  placeholder="Mid-Unit Quick Check"
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              </div>
              <div className="flex flex-wrap items-center gap-4 text-xs">
                <div className="w-28">
                  <label htmlFor="asm-duration" className="block font-semibold text-slate-700 mb-1">
                    {isAr ? 'الوقت (دقيقة)' : 'Timer (min)'}
                  </label>
                  <input
                    id="asm-duration"
                    type="number"
                    min={5}
                    max={180}
                    value={assessmentDuration}
                    onChange={(e) => setAssessmentDuration(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs tabular-nums"
                  />
                </div>
                <label className="inline-flex items-center gap-1.5 pt-4 text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={shuffleQuestions}
                    onChange={(e) => setShuffleQuestions(e.target.checked)}
                  />
                  <span>{isAr ? 'خلط الأسئلة' : 'Shuffle Questions'}</span>
                </label>
                <label className="inline-flex items-center gap-1.5 pt-4 text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={shuffleOptions}
                    onChange={(e) => setShuffleOptions(e.target.checked)}
                  />
                  <span>{isAr ? 'خلط الخيارات' : 'Shuffle Options'}</span>
                </label>
              </div>
              <button
                type="submit"
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
              >
                <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'نشر الاختبار الموقوت' : 'Publish Timed Assessment'}</span>
              </button>

              <div className="border-t border-slate-100 pt-3 space-y-2">
                <div className="text-[11px] font-semibold text-slate-500">
                  {isAr ? 'الاختبارات المنشورة' : 'Published Assessments'} ({assessments.length})
                </div>
                {assessments.map((asm) => (
                  <div key={asm.id} className="text-xs text-slate-700 flex items-center justify-between gap-2">
                    <span className="font-semibold truncate">{isAr ? asm.titleAr : asm.titleEn}</span>
                    <span className="shrink-0 text-[11px] text-slate-500 tabular-nums">
                      {asm.durationMinutes}m · {asm.shuffleQuestions ? (isAr ? 'مخلوط' : 'Shuffled') : (isAr ? 'مرتب' : 'Ordered')}
                    </span>
                  </div>
                ))}
              </div>
            </form>
          </div>
        </div>
      )}

      {/* TAB 3: ASSIGNMENT & ESSAY GRADING QUEUE + MAKER-CHECKER GRADEBOOK SYNC */}
      {activeTab === 'grading' && selectedSubmission && (
        <div className="grid items-start gap-6 lg:grid-cols-12">
          <div className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-4 space-y-3">
            <h3 className="font-display text-sm font-bold text-slate-900">
              {isAr ? 'طابور التصحيح والمراجعة' : 'Assignment & Essay Queue'}
            </h3>
            <div className="divide-y divide-slate-100">
              {gradingQueue.map((item) => {
                const rubricTotals = evaluateRubricScore(item.rubric);
                const selected = item.id === selectedSubmission.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setSelectedSubmissionId(item.id)}
                    className={`w-full rounded-lg p-3 text-start transition-colors ${
                      selected ? 'bg-slate-100' : 'hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center justify-between text-[11px] text-slate-500">
                      <span className="font-mono">{item.admissionNo}</span>
                      <span className="font-semibold tabular-nums text-slate-800">
                        {rubricTotals.totalAwarded}/{rubricTotals.maxPoints} ({rubricTotals.letterGrade})
                      </span>
                    </div>
                    <div className="mt-1 text-xs font-bold text-slate-900">
                      {isAr ? item.studentNameAr : item.studentNameEn}
                    </div>
                    <div className="mt-0.5 text-xs text-slate-600 truncate">
                      {isAr ? item.titleAr : item.titleEn}
                    </div>
                    <div className="mt-1 text-[11px] font-semibold">
                      {item.gradebookSyncStatus === 'APPROVED' ? (
                        <span className="text-emerald-700">
                          {isAr ? 'مرحّل لسجل الدرجات (معتمد)' : 'Synced to exam_results'}
                        </span>
                      ) : item.gradebookSyncStatus === 'PENDING_APPROVAL' ? (
                        <span className="text-amber-700">
                          {isAr ? 'بانتظار اعتماد التدقيق المزدوج' : 'Pending Maker-Checker Approval'}
                        </span>
                      ) : (
                        <span className="text-slate-500">
                          {isAr ? 'لم يُرحّل بعد' : 'Not synced to Gradebook'}
                        </span>
                      )}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-8 space-y-5">
            {(() => {
              const totals = evaluateRubricScore(selectedSubmission.rubric);
              return (
                <>
                  <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
                    <div>
                      <div className="text-xs text-slate-500">
                        {isAr ? selectedSubmission.courseTitleAr : selectedSubmission.courseTitleEn} ·{' '}
                        {selectedSubmission.submittedAt}
                      </div>
                      <h3 className="mt-1 font-display text-base font-bold text-slate-900">
                        {isAr ? selectedSubmission.titleAr : selectedSubmission.titleEn}
                      </h3>
                      <div className="mt-0.5 text-xs font-medium text-slate-700">
                        {isAr ? selectedSubmission.studentNameAr : selectedSubmission.studentNameEn} (
                        <span className="font-mono">{selectedSubmission.admissionNo}</span>)
                      </div>
                    </div>
                    <div className="text-end">
                      <div className="text-xs text-slate-500">
                        {isAr ? 'النتيجة وفق سلم التقييم' : 'Rubric Score'}
                      </div>
                      <div className="font-display text-2xl font-bold text-slate-900 tabular-nums">
                        {totals.totalAwarded} / {totals.maxPoints}{' '}
                        <span className="text-sm text-emerald-700">({totals.letterGrade})</span>
                      </div>
                    </div>
                  </div>

                  {/* Submission Preview */}
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-4 space-y-2 text-xs">
                    <div className="font-semibold text-slate-700">
                      {isAr ? 'معاينة إجابة الطالب' : 'Student Submission Preview'}
                    </div>
                    <p className="text-slate-800 leading-relaxed">
                      {isAr
                        ? selectedSubmission.submissionExcerptAr
                        : selectedSubmission.submissionExcerptEn}
                    </p>
                    {selectedSubmission.attachmentPath && (
                      <div className="font-mono text-[11px] text-slate-600">
                        {isAr ? 'المرفق الآمن:' : 'Tenant /media/ attachment:'}{' '}
                        {selectedSubmission.attachmentPath}
                      </div>
                    )}
                  </div>

                  {/* Interactive Rubric Scoring */}
                  <div className="space-y-3">
                    <h4 className="text-xs font-bold text-slate-900">
                      {isAr ? 'معايير سلم التقييم (Rubric)' : 'Rubric Criteria Scoring'}
                    </h4>
                    <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                      {selectedSubmission.rubric.map((crit) => (
                        <div
                          key={crit.id}
                          className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
                        >
                          <label
                            htmlFor={`rubric-${crit.id}`}
                            className="font-medium text-slate-800"
                          >
                            {isAr ? crit.labelAr : crit.labelEn}
                          </label>
                          <div className="flex items-center gap-2">
                            <input
                              id={`rubric-${crit.id}`}
                              type="number"
                              min={0}
                              max={crit.maxPoints}
                              value={crit.awardedPoints}
                              onChange={(e) =>
                                handleRubricScoreChange(
                                  selectedSubmission.id,
                                  crit.id,
                                  Number(e.target.value) || 0,
                                )
                              }
                              className="w-16 rounded-md border border-slate-300 px-2 py-1 text-end font-semibold tabular-nums"
                            />
                            <span className="text-slate-500 tabular-nums">/ {crit.maxPoints}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Bilingual Feedback */}
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div>
                      <label htmlFor="fb-en" className="block text-xs font-semibold text-slate-700 mb-1">
                        {isAr ? 'ملاحظات المعلم (إنجليزي)' : 'Teacher Feedback (English)'}
                      </label>
                      <textarea
                        id="fb-en"
                        rows={2}
                        value={selectedSubmission.feedbackEn}
                        onChange={(e) =>
                          handleFeedbackChange(selectedSubmission.id, 'en', e.target.value)
                        }
                        className="w-full rounded-lg border border-slate-300 p-2.5 text-xs"
                      />
                    </div>
                    <div>
                      <label htmlFor="fb-ar" className="block text-xs font-semibold text-slate-700 mb-1">
                        {isAr ? 'ملاحظات المعلم (عربي)' : 'Teacher Feedback (Arabic)'}
                      </label>
                      <textarea
                        id="fb-ar"
                        dir="rtl"
                        rows={2}
                        value={selectedSubmission.feedbackAr}
                        onChange={(e) =>
                          handleFeedbackChange(selectedSubmission.id, 'ar', e.target.value)
                        }
                        className="w-full rounded-lg border border-slate-300 p-2.5 text-xs"
                      />
                    </div>
                  </div>

                  {/* Maker-Checker Gradebook Sync */}
                  <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
                    <div className="text-xs text-slate-600">
                      <span className="font-semibold text-slate-900">
                        {isAr ? 'حالة الترحيل إلى exam_results:' : 'Gradebook Sync (exam_results):'}
                      </span>{' '}
                      {selectedSubmission.gradebookSyncStatus === 'APPROVED'
                        ? isAr
                          ? `معتمد ومرحّل (${selectedSubmission.examResultId})`
                          : `Approved & Posted (${selectedSubmission.examResultId})`
                        : selectedSubmission.gradebookSyncStatus === 'PENDING_APPROVAL'
                          ? isAr
                            ? `بانتظار اعتماد مدير المدرسة (${selectedSubmission.approvalRequestCode})`
                            : `Awaiting Maker-Checker Approval (${selectedSubmission.approvalRequestCode})`
                          : isAr
                            ? 'جاهز لإرسال طلب الترحيل'
                            : 'Ready to submit Maker-Checker sync request'}
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {selectedSubmission.gradebookSyncStatus === 'NOT_SYNCED' && (
                        <button
                          type="button"
                          onClick={() => handleRequestGradebookSync(selectedSubmission)}
                          className="inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white"
                          style={{ backgroundColor: 'var(--brand-primary)' }}
                        >
                          <Send className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>
                            {isAr
                              ? 'إرسال لترحيل سجل الدرجات (Maker-Checker)'
                              : 'Request Gradebook Sync (Maker-Checker)'}
                          </span>
                        </button>
                      )}
                      {selectedSubmission.gradebookSyncStatus === 'PENDING_APPROVAL' && (
                        <button
                          type="button"
                          onClick={() => handleApproveGradebookSync(selectedSubmission)}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-800"
                        >
                          <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>
                            {isAr
                              ? 'اعتماد وترحيل الدرجة (Checker)'
                              : 'Approve & Post to Gradebook (Checker)'}
                          </span>
                        </button>
                      )}
                    </div>
                  </div>
                </>
              );
            })()}
          </div>
        </div>
      )}

      {/* TAB 4: LIVE CLASSROOM SCHEDULER (JITSI SELF-HOSTED + EXTERNAL HTTPS ALLOWLIST) */}
      {activeTab === 'live' && (
        <div className="grid items-start gap-6 lg:grid-cols-12">
          {/* Scheduler Form */}
          <form
            onSubmit={handleScheduleLiveSession}
            className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-5 space-y-4"
          >
            <div>
              <h3 className="font-display text-sm font-bold text-slate-900">
                {isAr ? 'جدولة فصل افتراضي مباشر' : 'Schedule Live Classroom Session'}
              </h3>
              <p className="mt-0.5 text-xs text-slate-500">
                {isAr
                  ? 'يدعم Jitsi المستضاف ذاتياً (مدمج) أو روابط HTTPS المعتمدة (Zoom / Google Meet / Teams).'
                  : 'Supports self-hosted embedded Jitsi (meet.<BASE_DOMAIN>) and allowlisted HTTPS external links.'}
              </p>
            </div>

            <div>
              <label htmlFor="live-title-en" className="block text-xs font-semibold text-slate-700 mb-1">
                {isAr ? 'عنوان الحصة (إنجليزي) *' : 'Session Title (English) *'}
              </label>
              <input
                id="live-title-en"
                type="text"
                required
                value={liveTitleEn}
                onChange={(e) => setLiveTitleEn(e.target.value)}
                placeholder="Live Revision: Linear Equations"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>

            <div>
              <label htmlFor="live-title-ar" className="block text-xs font-semibold text-slate-700 mb-1">
                {isAr ? 'عنوان الحصة (عربي)' : 'Session Title (Arabic)'}
              </label>
              <input
                id="live-title-ar"
                type="text"
                dir="rtl"
                value={liveTitleAr}
                onChange={(e) => setLiveTitleAr(e.target.value)}
                placeholder="مراجعة مباشرة: المعادلات الخطية"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="live-provider" className="block text-xs font-semibold text-slate-700 mb-1">
                  {isAr ? 'مزوّد البث المباشر' : 'Video Provider'}
                </label>
                <select
                  id="live-provider"
                  value={liveProvider}
                  onChange={(e) => {
                    setLiveProvider(e.target.value as LiveProviderType);
                    setLiveUrlError(null);
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs"
                >
                  <option value="JITSI_SELF_HOSTED">
                    {isAr ? 'Jitsi مستضاف ذاتياً (مدمج)' : 'Jitsi Self-Hosted (Embed)'}
                  </option>
                  <option value="ZOOM">Zoom (zoom.us)</option>
                  <option value="GOOGLE_MEET">Google Meet (meet.google.com)</option>
                  <option value="MS_TEAMS">Microsoft Teams</option>
                  <option value="CUSTOM_URL">
                    {isAr ? 'رابط HTTPS مخصص' : 'Custom HTTPS URL'}
                  </option>
                </select>
              </div>
              <div>
                <label htmlFor="live-start" className="block text-xs font-semibold text-slate-700 mb-1">
                  {isAr ? 'موعد البدء' : 'Scheduled Start'}
                </label>
                <input
                  id="live-start"
                  type="text"
                  value={liveScheduledAt}
                  onChange={(e) => setLiveScheduledAt(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs"
                />
              </div>
            </div>

            {liveProvider === 'JITSI_SELF_HOSTED' ? (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
                <div className="font-semibold text-slate-900">
                  {isAr ? 'غرفة Jitsi مدمجة تلقائياً' : 'Auto-Provisioned Embedded Jitsi Room'}
                </div>
                <div className="mt-1 font-mono text-[11px] text-slate-600">
                  {
                    buildLiveJoinConfig(
                      { id: 'new', provider: 'JITSI_SELF_HOSTED', roomSlug: selectedCourse?.code ?? 'class' },
                      brand.slug,
                    ).embedUrl
                  }
                </div>
              </div>
            ) : (
              <div>
                <label htmlFor="live-ext-url" className="block text-xs font-semibold text-slate-700 mb-1">
                  {isAr ? 'رابط الاجتماع (HTTPS معتمد) *' : 'Allowlisted HTTPS Meeting Link *'}
                </label>
                <input
                  id="live-ext-url"
                  type="url"
                  dir="ltr"
                  value={liveExternalUrl}
                  onChange={(e) => {
                    setLiveExternalUrl(e.target.value);
                    setLiveUrlError(null);
                  }}
                  placeholder={
                    liveProvider === 'ZOOM'
                      ? 'https://us06web.zoom.us/j/89144201933'
                      : liveProvider === 'GOOGLE_MEET'
                        ? 'https://meet.google.com/abc-defg-hij'
                        : 'https://teams.microsoft.com/l/meetup-join/...'
                  }
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
                />
                {liveUrlError && (
                  <div
                    role="alert"
                    className="mt-2 flex items-start gap-1.5 text-xs font-medium text-rose-700"
                  >
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" aria-hidden="true" />
                    <span>{liveUrlError}</span>
                  </div>
                )}
              </div>
            )}

            <button
              type="submit"
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold text-white"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              <Video className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'جدولة الحصة المباشرة' : 'Schedule Live Session'}</span>
            </button>
          </form>

          {/* Scheduled Sessions, Embedded Jitsi Preview, Attendance Roster & Recordings */}
          <div className="space-y-4 lg:col-span-7">
            {liveSessions.map((session) => {
              const join = buildLiveJoinConfig(session, brand.slug);
              const isEmbedOpen = embeddedSessionId === session.id;
              return (
                <div
                  key={session.id}
                  className="rounded-xl border border-slate-200 bg-white p-5 space-y-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="text-[11px] font-medium text-slate-500">
                        <span className="font-mono font-semibold text-slate-700">
                          {session.provider}
                        </span>
                        {' · '}
                        {session.scheduledStart}
                        {' · '}
                        {session.durationMinutes} {isAr ? 'دقيقة' : 'min'}
                        {' · '}
                        <span
                          className={
                            session.status === 'LIVE'
                              ? 'text-emerald-700 font-bold'
                              : 'text-slate-600 font-semibold'
                          }
                        >
                          {session.status}
                        </span>
                      </div>
                      <h4 className="mt-1 font-display text-sm font-bold text-slate-900">
                        {isAr ? session.titleAr : session.titleEn}
                      </h4>
                      <div className="text-xs text-slate-500">
                        {isAr ? session.courseTitleAr : session.courseTitleEn} · {join.displayHost}
                      </div>
                    </div>

                    {join.mode === 'EMBED' ? (
                      <button
                        type="button"
                        onClick={() => setEmbeddedSessionId(isEmbedOpen ? null : session.id)}
                        className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold text-white whitespace-nowrap"
                        style={{ backgroundColor: 'var(--brand-primary)' }}
                      >
                        <Video className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          {isEmbedOpen
                            ? isAr
                              ? 'إغلاق الغرفة المدمجة'
                              : 'Close Embedded Room'
                            : isAr
                              ? 'فتح غرفة Jitsi المدمجة'
                              : 'Launch Embedded Jitsi'}
                        </span>
                      </button>
                    ) : join.externalUrl ? (
                      <a
                        href={join.externalUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
                      >
                        <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{isAr ? 'فتح الرابط الآمن' : 'Open Allowlisted Link'}</span>
                      </a>
                    ) : null}
                  </div>

                  {isEmbedOpen && join.embedUrl && (
                    <div className="rounded-lg border border-slate-200 bg-slate-900 p-4 text-slate-100 space-y-2">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-semibold">
                          {isAr ? 'معاينة غرفة Jitsi المستضافة ذاتياً' : 'Self-Hosted Jitsi Classroom Container'}
                        </span>
                        <span className="font-mono text-[11px] text-slate-300">
                          {join.embedUrl}
                        </span>
                      </div>
                      <p className="text-xs text-slate-300">
                        {isAr
                          ? 'في بيئة التشغيل الفعلي يُحمَّل إطار Jitsi Meet هنا برمز JWT قصير العمر ومقيّد بهوية المدرسة والطالب.'
                          : 'In live deployment, the sandboxed Jitsi Meet iframe mounts here with a short-lived tenant-scoped JWT.'}
                      </p>
                    </div>
                  )}

                  {/* Attendance Roster */}
                  <div className="border-t border-slate-100 pt-3 space-y-2">
                    <div className="text-xs font-semibold text-slate-700">
                      {isAr ? 'كشف حضور الجلسة المباشرة (انقر لتحديث الحالة)' : 'Live Attendance Roster (Click to cycle status)'}
                    </div>
                    <div className="divide-y divide-slate-100 text-xs">
                      {session.attendance.map((att) => (
                        <div key={att.studentId} className="flex items-center justify-between py-1.5">
                          <span className="text-slate-800">
                            {isAr ? att.studentNameAr : att.studentNameEn}
                          </span>
                          <div className="flex items-center gap-3">
                            <span className="text-slate-500 tabular-nums">
                              {att.durationMinutes} {isAr ? 'د' : 'min'}
                            </span>
                            <button
                              type="button"
                              onClick={() => handleCycleAttendance(session.id, att.studentId)}
                              className={`font-semibold hover:underline ${
                                att.status === 'PRESENT'
                                  ? 'text-emerald-700'
                                  : att.status === 'LATE'
                                    ? 'text-amber-700'
                                    : 'text-rose-700'
                              }`}
                            >
                              {att.status}
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Recording Attachment */}
                  <div className="border-t border-slate-100 pt-3 flex flex-wrap items-center justify-between gap-2 text-xs">
                    {session.recordingMediaPath ? (
                      <div className="font-mono text-[11px] text-emerald-800">
                        {isAr ? 'التسجيل المرفق:' : 'Attached Recording:'}{' '}
                        {session.recordingMediaPath}
                      </div>
                    ) : (
                      <div className="flex flex-1 items-center gap-2">
                        <input
                          type="text"
                          value={recordingInput[session.id] ?? ''}
                          onChange={(e) =>
                            setRecordingInput((prev) => ({
                              ...prev,
                              [session.id]: e.target.value,
                            }))
                          }
                          placeholder="session-recording.mp4"
                          aria-label={isAr ? 'اسم ملف التسجيل' : 'Recording filename'}
                          className="flex-1 rounded-lg border border-slate-300 px-2.5 py-1 font-mono text-xs"
                        />
                        <button
                          type="button"
                          onClick={() => handleAttachRecording(session.id)}
                          className="rounded-lg border border-slate-300 bg-white px-3 py-1 font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
                        >
                          {isAr ? 'إرفاق تسجيل' : 'Attach Recording'}
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
