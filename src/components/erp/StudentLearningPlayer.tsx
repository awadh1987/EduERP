import { useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Award,
  BookOpen,
  CheckCircle2,
  Clock,
  Download,
  FileText,
  Film,
  Lock,
  MessageSquare,
  Play,
  QrCode,
  Send,
  Upload,
} from 'lucide-react';
import type { PortalLocale, SchoolBrandPreset } from '../../utils/frontendPortalsLogic';
import {
  calculateCourseProgress,
  flattenCourseLessons,
  isCourseUnlocked,
  scoreQuizAttempt,
  validateStudentMediaUpload,
  type CourseCertificate,
  type DiscussionThread,
  type LmsAssessment,
  type LmsCourse,
  type QuestionBankItem,
  type QuizAnswerValue,
  type QuizScoringResult,
} from '../../utils/onlineLearningLogic';

interface StudentLearningPlayerProps {
  locale: PortalLocale;
  brand: SchoolBrandPreset;
  studentNameAr: string;
  studentNameEn: string;
  admissionNo: string;
  courses: LmsCourse[];
  questionBank: QuestionBankItem[];
  assessments: LmsAssessment[];
  discussions: DiscussionThread[];
  onDiscussionsChange: (next: DiscussionThread[]) => void;
}

type PlayerSubMode = 'catalog' | 'lesson' | 'quiz' | 'certificate';

export function StudentLearningPlayer({
  locale,
  brand,
  studentNameAr,
  studentNameEn,
  admissionNo,
  courses,
  questionBank,
  assessments,
  discussions,
  onDiscussionsChange,
}: StudentLearningPlayerProps) {
  const isAr = locale === 'ar';
  const [subMode, setSubMode] = useState<PlayerSubMode>('catalog');

  // Pre-seed realistic progress: 2/4 lessons done in Math (50%), 2/2 done in Science (100% -> Certificate ready!)
  const [completedLessonIds, setCompletedLessonIds] = useState<string[]>([
    'les-math-1',
    'les-math-2',
    'les-sci-1',
    'les-sci-2',
  ]);
  const [activeCourseId, setActiveCourseId] = useState<string>(courses[0]?.id ?? '');
  const [activeLessonId, setActiveLessonId] = useState<string>('les-math-3');
  const [downloadedLessonIds, setDownloadedLessonIds] = useState<string[]>(['les-math-1']);
  const [slideIndex, setSlideIndex] = useState(0);

  // Q&A discussion reply state
  const [replyText, setReplyText] = useState('');

  // Assignment upload state (strict /media/ validation)
  const [uploadFileName, setUploadFileName] = useState('');
  const [uploadResult, setUploadResult] = useState<{ ok: boolean; message: string } | null>(null);

  // Timed Quiz Runner state
  const [activeAssessmentId, setActiveAssessmentId] = useState<string>(assessments[0]?.id ?? '');
  const [quizQuestionIdx, setQuizQuestionIdx] = useState(0);
  const [quizAnswers, setQuizAnswers] = useState<Record<string, QuizAnswerValue>>({});
  const [secondsLeft, setSecondsLeft] = useState(15 * 60);
  const [autoSaveStamp, setAutoSaveStamp] = useState<string | null>(null);
  const [quizSubmittedKey, setQuizSubmittedKey] = useState<string | null>(null);
  const [quizResult, setQuizResult] = useState<QuizScoringResult | null>(null);

  // Certificate modal/view state
  const [activeCertificate, setActiveCertificate] = useState<CourseCertificate | null>(null);

  const completedCourseIds = useMemo(() => {
    const done = new Set<string>();
    for (const c of courses) {
      if (calculateCourseProgress(c, completedLessonIds).isCompleted) {
        done.add(c.id);
      }
    }
    return done;
  }, [courses, completedLessonIds]);

  const activeCourse = courses.find((c) => c.id === activeCourseId) ?? courses[0];
  const activeLessons = useMemo(
    () => (activeCourse ? flattenCourseLessons(activeCourse) : []),
    [activeCourse],
  );
  const activeLesson =
    activeLessons.find((l) => l.id === activeLessonId) ?? activeLessons[0] ?? null;

  const activeAssessment =
    assessments.find((a) => a.id === activeAssessmentId) ?? assessments[0] ?? null;
  const activeQuizQuestions = useMemo(() => {
    if (!activeAssessment) return [];
    return activeAssessment.questionIds
      .map((id) => questionBank.find((q) => q.id === id))
      .filter((q): q is QuestionBankItem => Boolean(q));
  }, [activeAssessment, questionBank]);

  useEffect(() => {
    if (subMode !== 'quiz' || quizResult) return;
    const timer = window.setInterval(() => {
      setSecondsLeft((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [subMode, quizResult]);

  function openCourseLesson(course: LmsCourse, lessonId?: string | null) {
    const progress = calculateCourseProgress(course, completedLessonIds);
    setActiveCourseId(course.id);
    setActiveLessonId(lessonId ?? progress.resumeLessonId ?? flattenCourseLessons(course)[0]?.id ?? '');
    setSlideIndex(0);
    setUploadResult(null);
    setSubMode('lesson');
  }

  function toggleLessonCompletion(lessonId: string) {
    setCompletedLessonIds((prev) =>
      prev.includes(lessonId) ? prev.filter((id) => id !== lessonId) : [...prev, lessonId],
    );
  }

  function handleLaunchQuiz(courseId: string) {
    const match = assessments.find((a) => a.courseId === courseId) ?? assessments[0];
    if (!match) return;
    setActiveAssessmentId(match.id);
    setQuizQuestionIdx(0);
    setQuizAnswers({});
    setSecondsLeft(match.durationMinutes * 60);
    setAutoSaveStamp(null);
    setQuizSubmittedKey(null);
    setQuizResult(null);
    setSubMode('quiz');
  }

  function handleSelectQuizAnswer(questionId: string, value: QuizAnswerValue) {
    if (quizResult) return;
    setQuizAnswers((prev) => ({ ...prev, [questionId]: value }));
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, '0');
    const mm = String(now.getMinutes()).padStart(2, '0');
    const ss = String(now.getSeconds()).padStart(2, '0');
    setAutoSaveStamp(`${hh}:${mm}:${ss}`);
  }

  function handleSubmitQuiz() {
    if (quizSubmittedKey || !activeAssessment) return;
    const idemKey = `ATT-${activeAssessment.id}-${admissionNo}`;
    setQuizSubmittedKey(idemKey);
    const scored = scoreQuizAttempt(
      activeQuizQuestions,
      quizAnswers,
      activeAssessment.passingPercentage,
    );
    setQuizResult(scored);
  }

  function handleOpenCertificate(course: LmsCourse) {
    setActiveCertificate({
      certificateNo: `CERT-2026-${course.code.replace(/[^A-Z0-9]/g, '')}-041`,
      verificationToken: `VER-${brand.slug.slice(0, 6).toUpperCase()}-9F2A-81C4`,
      studentNameAr,
      studentNameEn,
      admissionNo,
      courseTitleAr: course.titleAr,
      courseTitleEn: course.titleEn,
      issuedDate: '2026-09-10',
      finalScorePct: 95,
      signedByAr: 'د. نادية الشامي — مديرة المدرسة',
      signedByEn: 'Dr. Nadia Al-Shami — School Principal',
    });
    setSubMode('certificate');
  }

  function handlePostReply(e: FormEvent, threadId: string) {
    e.preventDefault();
    if (!replyText.trim()) return;
    onDiscussionsChange(
      discussions.map((t) =>
        t.id === threadId
          ? {
              ...t,
              replies: [
                ...t.replies,
                {
                  id: `rep-${Date.now()}`,
                  authorNameAr: studentNameAr,
                  authorNameEn: studentNameEn,
                  authorRole: 'STUDENT',
                  bodyAr: replyText.trim(),
                  bodyEn: replyText.trim(),
                  createdAt: '2026-09-10 16:45',
                },
              ],
            }
          : t,
      ),
    );
    setReplyText('');
  }

  function handleUploadAssignment(e: FormEvent) {
    e.preventDefault();
    const check = validateStudentMediaUpload(uploadFileName, 420_000, brand.slug);
    if (!check.valid) {
      setUploadResult({
        ok: false,
        message: isAr ? check.errorAr ?? '' : check.errorEn ?? '',
      });
      return;
    }
    setUploadResult({
      ok: true,
      message: isAr
        ? `تم رفع الواجب بأمان إلى ${check.safePath} وإرساله لطابور تصحيح المعلم.`
        : `Assignment uploaded safely to ${check.safePath} and queued for teacher rubric grading.`,
    });
    setUploadFileName('');
  }

  const formatTimer = (secs: number) => {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  };

  // ---------------------------------------------------------------------------
  // VIEW 1: COURSE CATALOG WITH PROGRESS BARS, RESUME CTA & PREREQUISITE LOCKS
  // ---------------------------------------------------------------------------
  if (subMode === 'catalog') {
    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-display text-lg font-bold text-slate-900">
              {isAr ? 'مقرراتي الدراسية الإلكترونية' : 'My Online Courses'}
            </h2>
            <p className="text-xs text-slate-500">
              {isAr
                ? 'استكمل الدروس، نزّل حزم العمل دون اتصال، وأكمل الاختبارات للحصول على شهادة الإتمام.'
                : 'Resume lessons, download offline study packets, take timed quizzes, and earn verified completion certificates.'}
            </p>
          </div>
          <div className="text-xs font-medium text-slate-600 tabular-nums">
            {isAr
              ? `المقررات المكتملة: ${completedCourseIds.size} من ${courses.length}`
              : `Completed courses: ${completedCourseIds.size} of ${courses.length}`}
          </div>
        </div>

        <div className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {courses.map((course) => {
            const progress = calculateCourseProgress(course, completedLessonIds);
            const lockState = isCourseUnlocked(course, courses, completedCourseIds);
            const courseAssessment = assessments.find((a) => a.courseId === course.id);

            return (
              <article
                key={course.id}
                className={`flex flex-col justify-between rounded-xl border bg-white p-5 space-y-4 ${
                  lockState.unlocked ? 'border-slate-200' : 'border-slate-200/80 bg-slate-50/60'
                }`}
              >
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
                    <span className="font-mono font-semibold text-slate-700">{course.code}</span>
                    <span>{isAr ? course.teacherNameAr : course.teacherNameEn}</span>
                  </div>

                  <h3 className="font-display text-base font-bold text-slate-900">
                    {isAr ? course.titleAr : course.titleEn}
                  </h3>

                  <p className="text-xs text-slate-600 leading-relaxed">
                    {isAr ? course.descriptionAr : course.descriptionEn}
                  </p>
                </div>

                <div className="space-y-3 pt-2 border-t border-slate-100">
                  {lockState.unlocked ? (
                    <>
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between text-xs">
                          <span className="text-slate-600">
                            {isAr ? 'نسبة الإنجاز' : 'Course Progress'}
                          </span>
                          <span className="font-bold text-slate-900 tabular-nums">
                            {progress.percentage}% ({progress.completedMandatory}/
                            {progress.totalMandatory})
                          </span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                          <div
                            className="h-full transition-all duration-300"
                            style={{
                              width: `${progress.percentage}%`,
                              backgroundColor: progress.isCompleted
                                ? '#059669'
                                : 'var(--brand-primary)',
                            }}
                          />
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => openCourseLesson(course, progress.resumeLessonId)}
                          className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold text-white whitespace-nowrap"
                          style={{ backgroundColor: 'var(--brand-primary)' }}
                        >
                          <Play className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>
                            {progress.isCompleted
                              ? isAr
                                ? 'مراجعة الدروس'
                                : 'Review Lessons'
                              : isAr
                                ? 'استئناف آخر درس'
                                : 'Resume Last Lesson'}
                          </span>
                        </button>

                        {courseAssessment && (
                          <button
                            type="button"
                            onClick={() => handleLaunchQuiz(course.id)}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap"
                          >
                            <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>{isAr ? 'اختبار موقوت' : 'Timed Quiz'}</span>
                          </button>
                        )}
                      </div>

                      {progress.isCompleted && (
                        <button
                          type="button"
                          onClick={() => handleOpenCertificate(course)}
                          className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800 hover:bg-emerald-100"
                        >
                          <Award className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>
                            {isAr ? 'عرض شهادة الإتمام (QR)' : 'View Completion Certificate (QR)'}
                          </span>
                        </button>
                      )}
                    </>
                  ) : (
                    <div className="space-y-2 rounded-lg border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-900">
                      <div className="flex items-center gap-1.5 font-bold">
                        <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        <span>{isAr ? 'مقرر مقفول بالمتطلب السابق' : 'Prerequisite Locked'}</span>
                      </div>
                      <p className="text-[11px] leading-relaxed">
                        {isAr
                          ? `أكمل مقرر "${lockState.prerequisiteTitleAr}" بنسبة 100% لفتح هذا المسار تلقائياً.`
                          : `Complete "${lockState.prerequisiteTitleEn}" to automatically unlock this honors course.`}
                      </p>
                    </div>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      </div>
    );
  }

  // ---------------------------------------------------------------------------
  // VIEW 2: DISTRACTION-FREE LESSON PLAYER + Q&A + /media/ ASSIGNMENT UPLOADER
  // ---------------------------------------------------------------------------
  if (subMode === 'lesson' && activeCourse && activeLesson) {
    const courseProgress = calculateCourseProgress(activeCourse, completedLessonIds);
    const isLessonDone = completedLessonIds.includes(activeLesson.id);
    const isDownloaded = downloadedLessonIds.includes(activeLesson.id);
    const lessonThreads = discussions.filter(
      (d) => d.courseId === activeCourse.id && d.lessonId === activeLesson.id,
    );
    const courseThreads =
      lessonThreads.length > 0
        ? lessonThreads
        : discussions.filter((d) => d.courseId === activeCourse.id);

    return (
      <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-5 py-3.5">
          <button
            type="button"
            onClick={() => setSubMode('catalog')}
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 hover:text-slate-900"
          >
            {isAr ? (
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>{isAr ? 'العودة إلى مقرراتي' : 'Back to My Courses'}</span>
          </button>

          <div className="text-xs font-semibold text-slate-900">
            {isAr ? activeCourse.titleAr : activeCourse.titleEn} ·{' '}
            <span className="tabular-nums text-emerald-700">{courseProgress.percentage}%</span>
          </div>

          <button
            type="button"
            onClick={() => handleLaunchQuiz(activeCourse.id)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
          >
            <Clock className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'بدء الاختبار الموقوت' : 'Launch Timed Quiz'}</span>
          </button>
        </div>

        <div className="grid items-start gap-6 lg:grid-cols-12">
          {/* Course Outline Sidebar */}
          <aside className="rounded-xl border border-slate-200 bg-white p-4 lg:col-span-4 space-y-4">
            <div className="text-xs font-bold text-slate-900">
              {isAr ? 'محتويات المقرر' : 'Course Outline'}
            </div>
            {activeCourse.modules.map((mod) => (
              <div key={mod.id} className="space-y-1.5">
                <div className="text-[11px] font-bold text-slate-500">
                  {isAr ? mod.titleAr : mod.titleEn}
                </div>
                <div className="space-y-1">
                  {mod.lessons.map((les) => {
                    const done = completedLessonIds.includes(les.id);
                    const active = les.id === activeLesson.id;
                    return (
                      <button
                        key={les.id}
                        type="button"
                        onClick={() => {
                          setActiveLessonId(les.id);
                          setSlideIndex(0);
                        }}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-start text-xs transition-colors ${
                          active
                            ? 'bg-slate-900 text-white font-semibold'
                            : 'text-slate-700 hover:bg-slate-100'
                        }`}
                      >
                        <span className="truncate">{isAr ? les.titleAr : les.titleEn}</span>
                        {done && (
                          <CheckCircle2
                            className={`h-3.5 w-3.5 shrink-0 ${
                              active ? 'text-emerald-300' : 'text-emerald-600'
                            }`}
                            aria-hidden="true"
                          />
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </aside>

          {/* Main Distraction-Free Stage */}
          <div className="space-y-5 lg:col-span-8">
            <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
                <div>
                  <div className="text-xs font-medium text-slate-500">
                    {activeLesson.contentType} · {activeLesson.durationMinutes}{' '}
                    {isAr ? 'دقيقة' : 'min'}
                    {activeLesson.offlineDownloadable && (
                      <>
                        {' · '}
                        <span className="text-emerald-700 font-semibold">
                          {isDownloaded
                            ? isAr
                              ? 'محفوظ محلياً للعمل دون اتصال'
                              : 'Offline Packet Cached'
                            : isAr
                              ? `حزمة دون اتصال (${activeLesson.offlinePacketSizeMb ?? 2.0} MB)`
                              : `Offline Packet (${activeLesson.offlinePacketSizeMb ?? 2.0} MB)`}
                        </span>
                      </>
                    )}
                  </div>
                  <h3 className="mt-1 font-display text-lg font-bold text-slate-900">
                    {isAr ? activeLesson.titleAr : activeLesson.titleEn}
                  </h3>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {activeLesson.offlineDownloadable && (
                    <button
                      type="button"
                      onClick={() =>
                        setDownloadedLessonIds((prev) =>
                          prev.includes(activeLesson.id) ? prev : [...prev, activeLesson.id],
                        )
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <Download className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>
                        {isDownloaded
                          ? isAr
                            ? 'تم التنزيل'
                            : 'Saved Offline'
                          : isAr
                            ? 'تنزيل الحزمة'
                            : 'Download Packet'}
                      </span>
                    </button>
                  )}

                  <button
                    type="button"
                    onClick={() => toggleLessonCompletion(activeLesson.id)}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold text-white`}
                    style={{
                      backgroundColor: isLessonDone ? '#059669' : 'var(--brand-primary)',
                    }}
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>
                      {isLessonDone
                        ? isAr
                          ? 'مكتمل (إلغاء)'
                          : 'Completed (Undo)'
                        : isAr
                          ? 'تحديد الدرس كمكتمل'
                          : 'Mark Lesson Complete'}
                    </span>
                  </button>
                </div>
              </div>

              {/* Media / Interactive Viewer Stage */}
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-5 space-y-3">
                <div className="flex items-center gap-2 text-xs font-bold text-slate-800">
                  {activeLesson.contentType === 'VIDEO' ? (
                    <Film className="h-4 w-4 text-slate-600" aria-hidden="true" />
                  ) : activeLesson.contentType === 'OFFLINE_PACKET' ? (
                    <Download className="h-4 w-4 text-emerald-700" aria-hidden="true" />
                  ) : (
                    <FileText className="h-4 w-4 text-slate-600" aria-hidden="true" />
                  )}
                  <span>
                    {activeLesson.contentType === 'VIDEO'
                      ? isAr
                        ? 'مشغّل الفيديو التعليمي (تتبع المشاهدة التلقائي)'
                        : 'Lesson Video Player (Idempotent Watch-Time Tracking)'
                      : activeLesson.contentType === 'SLIDES'
                        ? isAr
                          ? `عارض الشرائح التفاعلي (الشريحة ${slideIndex + 1} من ${(isAr ? activeLesson.bodyBlocksAr : activeLesson.bodyBlocksEn).length})`
                          : `Interactive Slide Deck (Slide ${slideIndex + 1} of ${(isAr ? activeLesson.bodyBlocksAr : activeLesson.bodyBlocksEn).length})`
                        : isAr
                          ? 'محتوى الدرس المنهجي'
                          : 'Structured Lesson Content'}
                  </span>
                </div>

                <p className="text-xs text-slate-600">
                  {isAr ? activeLesson.summaryAr : activeLesson.summaryEn}
                </p>

                {activeLesson.contentType === 'SLIDES' ? (
                  <div className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
                    <p className="text-sm font-medium text-slate-900 leading-relaxed">
                      {(isAr ? activeLesson.bodyBlocksAr : activeLesson.bodyBlocksEn)[slideIndex]}
                    </p>
                    <div className="flex items-center justify-between">
                      <button
                        type="button"
                        disabled={slideIndex === 0}
                        onClick={() => setSlideIndex((i) => Math.max(0, i - 1))}
                        className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700 disabled:opacity-40"
                      >
                        {isAr ? 'الشريحة السابقة' : 'Previous Slide'}
                      </button>
                      <button
                        type="button"
                        disabled={
                          slideIndex >=
                          (isAr ? activeLesson.bodyBlocksAr : activeLesson.bodyBlocksEn).length - 1
                        }
                        onClick={() => setSlideIndex((i) => i + 1)}
                        className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700 disabled:opacity-40"
                      >
                        {isAr ? 'الشريحة التالية' : 'Next Slide'}
                      </button>
                    </div>
                  </div>
                ) : (
                  <ul className="space-y-2 text-sm text-slate-800 leading-relaxed">
                    {(isAr ? activeLesson.bodyBlocksAr : activeLesson.bodyBlocksEn).map(
                      (block, idx) => (
                        <li key={idx} className="rounded-lg bg-white border border-slate-200/80 p-3.5 text-xs">
                          {block}
                        </li>
                      ),
                    )}
                  </ul>
                )}

                {activeLesson.mediaPath && (
                  <div className="font-mono text-[11px] text-slate-500">
                    {isAr ? 'مسار الوسائط الآمن:' : 'Tenant /media/ source:'} {activeLesson.mediaPath}
                  </div>
                )}
              </div>

              {/* Assignment Uploader (/media/ confined) */}
              <form
                onSubmit={handleUploadAssignment}
                className="rounded-lg border border-slate-200 p-4 space-y-3"
              >
                <div className="flex items-center justify-between">
                  <div className="text-xs font-bold text-slate-900">
                    {isAr ? 'تسليم واجب الدرس (ملف مرفق ضمن /media/)' : 'Submit Lesson Assignment (/media/ Policy)'}
                  </div>
                  <span className="text-[11px] text-slate-500">PDF · DOCX · PNG · ZIP (≤ 15 MB)</span>
                </div>
                <div className="flex flex-wrap gap-2">
                  <input
                    type="text"
                    value={uploadFileName}
                    onChange={(e) => setUploadFileName(e.target.value)}
                    placeholder="homework-unit2-salma.pdf"
                    aria-label={isAr ? 'اسم ملف الواجب' : 'Assignment filename'}
                    className="flex-1 min-w-[200px] rounded-lg border border-slate-300 px-3 py-1.5 font-mono text-xs"
                  />
                  <button
                    type="submit"
                    className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold text-white"
                    style={{ backgroundColor: 'var(--brand-primary)' }}
                  >
                    <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{isAr ? 'رفع الواجب' : 'Upload Submission'}</span>
                  </button>
                </div>
                {uploadResult && (
                  <div
                    role="status"
                    className={`flex items-start gap-2 text-xs font-medium ${
                      uploadResult.ok ? 'text-emerald-800' : 'text-rose-700'
                    }`}
                  >
                    {uploadResult.ok ? (
                      <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                    ) : (
                      <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                    )}
                    <span>{uploadResult.message}</span>
                  </div>
                )}
              </form>
            </div>

            {/* Q&A Discussion Threads */}
            <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <MessageSquare className="h-4 w-4 text-slate-500" aria-hidden="true" />
                <span>{isAr ? 'نقاش الدرس والأسئلة والأجوبة' : 'Lesson Q&A Discussion Thread'}</span>
              </div>

              {courseThreads.map((thread) => (
                <div key={thread.id} className="space-y-3 rounded-lg border border-slate-200 p-4">
                  <div className="text-[11px] font-medium text-slate-500">
                    {isAr ? thread.authorNameAr : thread.authorNameEn} · {thread.createdAt}
                  </div>
                  <div className="text-xs font-bold text-slate-900">
                    {isAr ? thread.questionAr : thread.questionEn}
                  </div>
                  <div className="space-y-2 border-t border-slate-100 pt-3">
                    {thread.replies.map((rep) => (
                      <div key={rep.id} className="rounded-md bg-slate-50 p-3 text-xs space-y-1">
                        <div className="font-semibold text-slate-800">
                          {isAr ? rep.authorNameAr : rep.authorNameEn} ·{' '}
                          <span className="text-slate-500 font-normal">
                            {rep.authorRole === 'TEACHER'
                              ? isAr
                                ? 'المعلم'
                                : 'Teacher'
                              : isAr
                                ? 'طالب'
                                : 'Student'}
                          </span>
                        </div>
                        <p className="text-slate-700">{isAr ? rep.bodyAr : rep.bodyEn}</p>
                      </div>
                    ))}
                  </div>
                  <form onSubmit={(e) => handlePostReply(e, thread.id)} className="flex gap-2">
                    <input
                      type="text"
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      placeholder={isAr ? 'أضف سؤالاً أو رداً...' : 'Add a follow-up question or reply...'}
                      aria-label={isAr ? 'إضافة رد في النقاش' : 'Add discussion reply'}
                      className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                    />
                    <button
                      type="submit"
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50"
                    >
                      <Send className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{isAr ? 'إرسال' : 'Post'}</span>
                    </button>
                  </form>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    );
  }

  // ---------------------------------------------------------------------------
  // VIEW 3: TIMED EXAM / QUIZ RUNNER WITH NAVIGATOR, TIMER & AUTO-GRADING
  // ---------------------------------------------------------------------------
  if (subMode === 'quiz' && activeAssessment) {
    const currentQuestion = activeQuizQuestions[quizQuestionIdx];

    return (
      <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white px-5 py-4">
          <div className="space-y-0.5">
            <button
              type="button"
              onClick={() => setSubMode('catalog')}
              className="inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-slate-900"
            >
              {isAr ? 'العودة للمقررات' : 'Exit to Courses'}
            </button>
            <h2 className="font-display text-base font-bold text-slate-900">
              {isAr ? activeAssessment.titleAr : activeAssessment.titleEn}
            </h2>
          </div>

          <div className="flex items-center gap-4 text-xs">
            {autoSaveStamp && (
              <span className="text-emerald-700 font-medium tabular-nums">
                {isAr ? `حفظ تلقائي ${autoSaveStamp}` : `Auto-saved ${autoSaveStamp}`}
              </span>
            )}
            <div className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm font-bold text-slate-900 tabular-nums">
              <Clock className="h-4 w-4 text-amber-700" aria-hidden="true" />
              <span>{formatTimer(secondsLeft)}</span>
            </div>
          </div>
        </div>

        {/* Question Navigator */}
        <div className="flex flex-wrap items-center gap-2">
          {activeQuizQuestions.map((q, idx) => {
            const answered = quizAnswers[q.id] !== undefined && quizAnswers[q.id] !== '';
            const current = idx === quizQuestionIdx;
            return (
              <button
                key={q.id}
                type="button"
                onClick={() => setQuizQuestionIdx(idx)}
                className={`h-9 w-9 rounded-lg border text-xs font-bold tabular-nums transition-colors ${
                  current
                    ? 'border-slate-900 bg-slate-900 text-white'
                    : answered
                      ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
                      : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                {idx + 1}
              </button>
            );
          })}
        </div>

        {quizResult ? (
          <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-100 pb-4">
              <div>
                <div className="text-xs font-semibold text-emerald-700">
                  {quizResult.status === 'AUTO_GRADED'
                    ? isAr
                      ? 'تم التصحيح الفوري التلقائي'
                      : 'Instant Auto-Graded Result'
                    : isAr
                      ? 'تم الحفظ · بانتظار تصحيح السؤال المقالي'
                      : 'Submitted · Essay Requires Manual Review'}
                </div>
                <h3 className="mt-1 font-display text-2xl font-bold text-slate-900 tabular-nums">
                  {quizResult.earnedPoints} / {quizResult.maxPoints} ({quizResult.percentage}%)
                </h3>
                <div className="mt-1 font-mono text-[11px] text-slate-500">
                  Idempotency Key: {quizSubmittedKey}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSubMode('catalog')}
                className="rounded-lg px-4 py-2 text-xs font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                {isAr ? 'العودة للمقررات' : 'Return to My Courses'}
              </button>
            </div>

            <div className="divide-y divide-slate-100 text-xs">
              {quizResult.perQuestion.map((pq, idx) => (
                <div key={pq.questionId} className="flex items-center justify-between py-2.5">
                  <span className="font-medium text-slate-800">
                    {isAr ? `السؤال ${idx + 1}` : `Question ${idx + 1}`} ({pq.questionType})
                  </span>
                  <span
                    className={`font-bold tabular-nums ${
                      pq.requiresManualReview
                        ? 'text-amber-700'
                        : pq.isCorrect
                          ? 'text-emerald-700'
                          : 'text-rose-700'
                    }`}
                  >
                    {pq.requiresManualReview
                      ? isAr
                        ? 'مراجعة المعلم'
                        : 'Pending Teacher Review'
                      : `${pq.earnedPoints} / ${pq.maxPoints}`}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ) : currentQuestion ? (
          <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
            <div className="flex items-center justify-between text-xs text-slate-500">
              <span>
                {isAr
                  ? `السؤال ${quizQuestionIdx + 1} من ${activeQuizQuestions.length}`
                  : `Question ${quizQuestionIdx + 1} of ${activeQuizQuestions.length}`}{' '}
                · {currentQuestion.questionType} · {currentQuestion.bloomLevel}
              </span>
              <span className="font-bold text-slate-800 tabular-nums">
                {currentQuestion.points} {isAr ? 'درجات' : 'pts'}
              </span>
            </div>

            <h3 className="font-display text-base font-bold text-slate-900">
              {isAr ? currentQuestion.promptAr : currentQuestion.promptEn}
            </h3>

            {/* Answer Inputs by Question Type */}
            {currentQuestion.questionType === 'MCQ_SINGLE' && currentQuestion.options && (
              <div className="space-y-2">
                {currentQuestion.options.map((opt) => {
                  const chosen = quizAnswers[currentQuestion.id] === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => handleSelectQuizAnswer(currentQuestion.id, opt.id)}
                      className={`flex w-full items-center gap-3 rounded-lg border px-4 py-3 text-start text-sm transition-colors ${
                        chosen
                          ? 'border-slate-900 bg-slate-900 text-white font-semibold'
                          : 'border-slate-200 bg-white text-slate-800 hover:bg-slate-50'
                      }`}
                    >
                      <span className="font-mono uppercase">{opt.id}.</span>
                      <span>{isAr ? opt.labelAr : opt.labelEn}</span>
                    </button>
                  );
                })}
              </div>
            )}

            {currentQuestion.questionType === 'MCQ_MULTI' && currentQuestion.options && (
              <div className="space-y-2">
                {currentQuestion.options.map((opt) => {
                  const currentArr = Array.isArray(quizAnswers[currentQuestion.id])
                    ? (quizAnswers[currentQuestion.id] as string[])
                    : [];
                  const checked = currentArr.includes(opt.id);
                  return (
                    <label
                      key={opt.id}
                      className={`flex items-center gap-3 rounded-lg border px-4 py-3 text-sm cursor-pointer ${
                        checked
                          ? 'border-slate-900 bg-slate-50 font-semibold text-slate-900'
                          : 'border-slate-200 bg-white text-slate-800'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => {
                          const next = checked
                            ? currentArr.filter((x) => x !== opt.id)
                            : [...currentArr, opt.id];
                          handleSelectQuizAnswer(currentQuestion.id, next);
                        }}
                      />
                      <span>{isAr ? opt.labelAr : opt.labelEn}</span>
                    </label>
                  );
                })}
              </div>
            )}

            {currentQuestion.questionType === 'TRUE_FALSE' && (
              <div className="grid grid-cols-2 gap-3">
                {[
                  { val: true, ar: 'صواب (True)', en: 'True' },
                  { val: false, ar: 'خطأ (False)', en: 'False' },
                ].map((choice) => {
                  const chosen = quizAnswers[currentQuestion.id] === choice.val;
                  return (
                    <button
                      key={String(choice.val)}
                      type="button"
                      onClick={() => handleSelectQuizAnswer(currentQuestion.id, choice.val)}
                      className={`rounded-lg border px-4 py-3 text-sm font-semibold ${
                        chosen
                          ? 'border-slate-900 bg-slate-900 text-white'
                          : 'border-slate-200 bg-white text-slate-800 hover:bg-slate-50'
                      }`}
                    >
                      {isAr ? choice.ar : choice.en}
                    </button>
                  );
                })}
              </div>
            )}

            {currentQuestion.questionType === 'SHORT_ANSWER' && (
              <input
                type="text"
                value={typeof quizAnswers[currentQuestion.id] === 'string' ? (quizAnswers[currentQuestion.id] as string) : ''}
                onChange={(e) => handleSelectQuizAnswer(currentQuestion.id, e.target.value)}
                placeholder={isAr ? 'أدخل الإجابة هنا...' : 'Type your answer here...'}
                className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm"
              />
            )}

            {currentQuestion.questionType === 'ESSAY' && (
              <textarea
                rows={4}
                value={typeof quizAnswers[currentQuestion.id] === 'string' ? (quizAnswers[currentQuestion.id] as string) : ''}
                onChange={(e) => handleSelectQuizAnswer(currentQuestion.id, e.target.value)}
                placeholder={isAr ? 'اكتب إجابتك التفسيرية هنا...' : 'Write your explanation here...'}
                className="w-full rounded-lg border border-slate-300 p-3.5 text-sm"
              />
            )}

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={quizQuestionIdx === 0}
                  onClick={() => setQuizQuestionIdx((i) => Math.max(0, i - 1))}
                  className="rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 disabled:opacity-40"
                >
                  {isAr ? 'السابق' : 'Previous'}
                </button>
                <button
                  type="button"
                  disabled={quizQuestionIdx >= activeQuizQuestions.length - 1}
                  onClick={() =>
                    setQuizQuestionIdx((i) => Math.min(activeQuizQuestions.length - 1, i + 1))
                  }
                  className="rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 disabled:opacity-40"
                >
                  {isAr ? 'التالي' : 'Next'}
                </button>
              </div>

              <button
                type="button"
                onClick={handleSubmitQuiz}
                className="inline-flex items-center gap-1.5 rounded-lg px-5 py-2 text-xs font-semibold text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'تسليم الاختبار والتصحيح الفوري' : 'Submit & Grade Quiz'}</span>
              </button>
            </div>
          </div>
        ) : null}
      </div>
    );
  }

  // ---------------------------------------------------------------------------
  // VIEW 4: BILINGUAL COMPLETION CERTIFICATE WITH QR VERIFICATION METADATA
  // ---------------------------------------------------------------------------
  if (subMode === 'certificate' && activeCertificate) {
    return (
      <div className="space-y-4">
        <button
          type="button"
          onClick={() => setSubMode('catalog')}
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 hover:text-slate-900"
        >
          {isAr ? (
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          )}
          <span>{isAr ? 'العودة إلى مقرراتي' : 'Back to My Courses'}</span>
        </button>

        <div className="mx-auto max-w-3xl rounded-xl border-2 border-slate-300 bg-white p-8 space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-5">
            <div className="flex items-center gap-3">
              <span
                className="flex h-10 w-10 items-center justify-center rounded-lg text-white"
                style={{ backgroundColor: 'var(--brand-primary)' }}
              >
                <Award className="h-5 w-5" aria-hidden="true" />
              </span>
              <div>
                <div className="font-display text-base font-bold text-slate-900">
                  {brand.nameEn}
                </div>
                <div className="text-xs font-semibold text-slate-600">{brand.nameAr}</div>
              </div>
            </div>
            <div className="text-end font-mono text-xs text-slate-500">
              <div>{activeCertificate.certificateNo}</div>
              <div>{activeCertificate.issuedDate}</div>
            </div>
          </div>

          <div className="py-4 text-center space-y-3">
            <div className="text-xs font-semibold uppercase tracking-widest text-slate-500">
              {isAr
                ? 'شهادة إتمام مقرر إلكتروني معتمدة'
                : 'Verified Course Completion Certificate'}
            </div>
            <h3 className="font-display text-2xl font-bold text-slate-900">
              {isAr ? activeCertificate.studentNameAr : activeCertificate.studentNameEn}
            </h3>
            <p className="text-sm text-slate-600">
              {isAr
                ? 'تشهد المدرسة بإتمام جميع الدروس والتقييمات المطلوبة للمقرر الدراسي:'
                : 'Has successfully satisfied all mandatory lessons and assessments for:'}
            </p>
            <div
              className="font-display text-xl font-bold"
              style={{ color: 'var(--brand-primary)' }}
            >
              {isAr ? activeCertificate.courseTitleAr : activeCertificate.courseTitleEn}
            </div>
            <div className="text-xs font-semibold text-emerald-700 tabular-nums">
              {isAr
                ? `الدرجة النهائية: ${activeCertificate.finalScorePct}% · الرقم الأكاديمي: ${activeCertificate.admissionNo}`
                : `Final Score: ${activeCertificate.finalScorePct}% · Admission No: ${activeCertificate.admissionNo}`}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-4 border-t border-slate-200 pt-5">
            <div className="text-xs text-slate-700 space-y-1">
              <div className="font-bold">
                {isAr ? activeCertificate.signedByAr : activeCertificate.signedByEn}
              </div>
              <div className="text-slate-500">
                {isAr ? 'موقّعة رقمياً وموثّقة في سجل المؤسسة' : 'Digitally signed in tenant academic registry'}
              </div>
            </div>

            <div className="flex items-center gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
              <QrCode className="h-12 w-12 text-slate-900" aria-hidden="true" />
              <div className="text-[11px] font-mono text-slate-700 space-y-0.5">
                <div className="font-bold text-slate-900">
                  {isAr ? 'رمز التحقق QR' : 'QR Verification Token'}
                </div>
                <div>{activeCertificate.verificationToken}</div>
                <div className="text-slate-500">/verify/{activeCertificate.certificateNo}</div>
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-6 text-center text-sm text-slate-500">
      <BookOpen className="mx-auto h-6 w-6 text-slate-400 mb-2" aria-hidden="true" />
      {isAr ? 'لا توجد مقررات متاحة حالياً.' : 'No courses available.'}
    </div>
  );
}
