"use client";

import React, { useEffect, useState } from "react";
import { useLocale } from "@/lib/i18n";
import {
  SEED_FRONTEND_COURSES,
  SEED_FRONTEND_LIVE_SESSIONS,
  SEED_FRONTEND_QUESTIONS,
  SEED_FRONTEND_STAGE_METRICS,
  buildJitsiEmbedUrl,
  fetchLmsCourses,
  postGradebookSyncRequest,
  validateMeetingUrl,
  type FrontendLiveSession,
  type FrontendLmsCourse,
  type LmsBloomLevel,
  type LmsContentFormat,
  type LmsDifficulty,
  type LmsLiveProvider,
} from "@/lib/lms";

interface OnlineLearningDashboardPanelProps {
  mode: "studio" | "insights";
}

export default function OnlineLearningDashboardPanel({ mode }: OnlineLearningDashboardPanelProps) {
  const { locale, isAr, brand } = useLocale();
  const [studioTab, setStudioTab] = useState<"courses" | "questions" | "grading" | "live">("courses");
  const [courses, setCourses] = useState<FrontendLmsCourse[]>(SEED_FRONTEND_COURSES);
  const [liveSessions, setLiveSessions] = useState<FrontendLiveSession[]>(SEED_FRONTEND_LIVE_SESSIONS);
  const [notice, setNotice] = useState<string | null>(null);

  // Add lesson state
  const [lessonTitleEn, setLessonTitleEn] = useState("");
  const [lessonFormat, setLessonFormat] = useState<LmsContentFormat>("VIDEO");

  // Question filter state
  const [bloomFilter, setBloomFilter] = useState<LmsBloomLevel | "ALL">("ALL");
  const [difficultyFilter, setDifficultyFilter] = useState<LmsDifficulty | "ALL">("ALL");

  // Grading + Maker-Checker state
  const [rubricScore, setRubricScore] = useState(23);
  const [feedbackEn, setFeedbackEn] = useState("Clear equation steps and verification.");
  const [syncStatus, setSyncStatus] = useState<"NOT_SYNCED" | "PENDING_APPROVAL">("NOT_SYNCED");

  // Live Classroom Scheduler state
  const [liveTitleEn, setLiveTitleEn] = useState("");
  const [liveProvider, setLiveProvider] = useState<LmsLiveProvider>("JITSI_SELF_HOSTED");
  const [liveUrl, setLiveUrl] = useState("");
  const [liveError, setLiveError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchLmsCourses(locale).then((remote) => {
      if (active && remote && remote.length > 0) {
        setCourses(remote);
      }
    });
    return () => {
      active = false;
    };
  }, [locale]);

  if (mode === "insights") {
    const totalSections = SEED_FRONTEND_STAGE_METRICS.reduce((s, m) => s + m.sections, 0);
    const totalCourses = SEED_FRONTEND_STAGE_METRICS.reduce((s, m) => s + m.activeCourses, 0);
    const avgAttendance = (
      SEED_FRONTEND_STAGE_METRICS.reduce((s, m) => s + m.liveAttendancePct, 0) /
      SEED_FRONTEND_STAGE_METRICS.length
    ).toFixed(1);
    const avgScore = (
      SEED_FRONTEND_STAGE_METRICS.reduce((s, m) => s + m.avgAssessmentPct, 0) /
      SEED_FRONTEND_STAGE_METRICS.length
    ).toFixed(1);

    return (
      <section className="space-y-5">
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <div className="text-xs text-slate-500">{isAr ? "المقررات النشطة" : "Active Courses"}</div>
            <div className="mt-1 text-2xl font-bold text-slate-900 tabular-nums">{totalCourses}</div>
            <div className="mt-0.5 text-[11px] text-slate-500 tabular-nums">
              {isAr ? `عبر ${totalSections} شعبة (تمهيدي–دكتوراه)` : `Across ${totalSections} sections (Pre-0–Postgrad)`}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <div className="text-xs text-slate-500">{isAr ? "حضور الفصول المباشرة" : "Live Session Attendance"}</div>
            <div className="mt-1 text-2xl font-bold text-emerald-700 tabular-nums">{avgAttendance}%</div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <div className="text-xs text-slate-500">{isAr ? "متوسط درجات التقييم" : "Avg Assessment Score"}</div>
            <div style={{ color: "var(--brand-primary)" }} className="mt-1 text-2xl font-bold tabular-nums">
              {avgScore}%
            </div>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <h2 className="text-base font-semibold text-slate-900">
            {isAr ? "تحليلات التعلم الإلكتروني (تمهيدي PRE0 حتى الدكتوراه)" : "LMS Insights by Stage (Pre-0 through Post-College)"}
          </h2>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-start text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 pe-3 font-medium">{isAr ? "المرحلة" : "Stage"}</th>
                  <th className="py-2 px-3 text-end font-medium">{isAr ? "الشعب" : "Sections"}</th>
                  <th className="py-2 px-3 text-end font-medium">{isAr ? "المقررات" : "Courses"}</th>
                  <th className="py-2 px-3 text-end font-medium">{isAr ? "الحضور المباشر" : "Live Attendance"}</th>
                  <th className="py-2 px-3 text-end font-medium">{isAr ? "متوسط التقييم" : "Avg Score"}</th>
                  <th className="py-2 ps-3 text-end font-medium">{isAr ? "الإتمام" : "Completion"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {SEED_FRONTEND_STAGE_METRICS.map((row) => (
                  <tr key={row.stageCode}>
                    <td className="py-2.5 pe-3 font-semibold text-slate-900">
                      {isAr ? row.stageAr : row.stageEn}
                    </td>
                    <td className="py-2.5 px-3 text-end tabular-nums text-slate-600">{row.sections}</td>
                    <td className="py-2.5 px-3 text-end tabular-nums text-slate-800">{row.activeCourses}</td>
                    <td className="py-2.5 px-3 text-end tabular-nums font-semibold text-emerald-700">{row.liveAttendancePct}%</td>
                    <td className="py-2.5 px-3 text-end tabular-nums font-semibold text-slate-900">{row.avgAssessmentPct}%</td>
                    <td className="py-2.5 ps-3 text-end tabular-nums text-slate-700">{row.completionPct}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    );
  }

  function handleAddLesson(e: React.FormEvent) {
    e.preventDefault();
    if (!lessonTitleEn.trim()) return;
    setCourses((prev) =>
      prev.map((c, idx) =>
        idx !== 0
          ? c
          : {
              ...c,
              lessons: [
                ...c.lessons,
                {
                  id: `les-${Date.now()}`,
                  titleEn: lessonTitleEn.trim(),
                  titleAr: lessonTitleEn.trim(),
                  contentType: lessonFormat,
                  durationMinutes: 15,
                  offlineDownloadable: lessonFormat === "OFFLINE_PACKET",
                  bodyEn: ["Lesson saved in tenant /media/ catalog."],
                  bodyAr: ["تم حفظ الدرس في مسار /media/ المعزول."],
                },
              ],
            },
      ),
    );
    setLessonTitleEn("");
    setNotice(isAr ? "تمت إضافة الدرس للمقرر." : "Lesson added to course module.");
  }

  async function handleRequestSync() {
    setSyncStatus("PENDING_APPROVAL");
    await postGradebookSyncRequest({ submissionId: "sub-101", score: rubricScore, maxScore: 25 }, locale);
    setNotice(
      isAr
        ? "تم إرسال طلب ترحيل الدرجة عبر التدقيق المزدوج إلى exam_results."
        : "Maker-Checker gradebook sync request queued for exam_results.",
    );
  }

  function handleScheduleLive(e: React.FormEvent) {
    e.preventDefault();
    setLiveError(null);
    if (!liveTitleEn.trim()) return;
    const check = validateMeetingUrl(liveProvider, liveUrl);
    if (!check.valid) {
      setLiveError(check.error ?? "Invalid meeting link.");
      return;
    }
    setLiveSessions((prev) => [
      {
        id: `flive-${Date.now()}`,
        titleEn: liveTitleEn.trim(),
        titleAr: liveTitleEn.trim(),
        provider: liveProvider,
        roomSlug: liveProvider === "JITSI_SELF_HOSTED" ? `room-${Date.now().toString(36).slice(-4)}` : undefined,
        externalUrl: check.url,
        scheduledStart: "2026-12-28 16:00",
        status: "SCHEDULED",
      },
      ...prev,
    ]);
    setLiveTitleEn("");
    setLiveUrl("");
    setNotice(isAr ? "تمت جدولة الجلسة المباشرة." : "Live classroom session scheduled.");
  }

  const filteredQuestions = SEED_FRONTEND_QUESTIONS.filter((q) => {
    if (bloomFilter !== "ALL" && q.bloom !== bloomFilter) return false;
    if (difficultyFilter !== "ALL" && q.difficulty !== difficultyFilter) return false;
    return true;
  });

  return (
    <section className="space-y-5">
      <div className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              {isAr ? "استوديو المعلم للتعليم الإلكتروني" : "Teacher Course Studio"}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              {isAr
                ? "إدارة المقررات، بنك الأسئلة، التصحيح بسلم التقييم، والفصول المباشرة (Jitsi + HTTPS)."
                : "Course builder, Bloom question bank, rubric grading with Maker-Checker sync, and dual-mode live classrooms."}
            </p>
          </div>
          <div className="flex flex-wrap gap-1 rounded-lg border border-slate-200 bg-slate-50 p-1 text-xs">
            {(
              [
                { id: "courses", ar: "المقررات", en: "Courses" },
                { id: "questions", ar: "بنك الأسئلة", en: "Question Bank" },
                { id: "grading", ar: "طابور التصحيح", en: "Grading Queue" },
                { id: "live", ar: "الفصول المباشرة", en: "Live Classrooms" },
              ] as const
            ).map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setStudioTab(t.id)}
                className={`rounded-md px-3 py-1.5 font-medium ${
                  studioTab === t.id ? "bg-white text-slate-900 shadow-xs" : "text-slate-600"
                }`}
              >
                {isAr ? t.ar : t.en}
              </button>
            ))}
          </div>
        </div>

        {notice && (
          <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
            {notice}
          </div>
        )}

        {studioTab === "courses" && (
          <div className="space-y-4">
            <div className="divide-y divide-slate-100 text-xs">
              {courses.map((c) => (
                <div key={c.id} className="py-3">
                  <div className="font-mono text-[11px] text-slate-500">
                    {c.code} · {isAr ? c.gradeAr : c.gradeEn}
                    {c.prerequisiteCourseId ? (isAr ? " · له متطلب سابق" : " · Prerequisite locked") : ""}
                  </div>
                  <div className="mt-0.5 text-sm font-semibold text-slate-900">
                    {isAr ? c.titleAr : c.titleEn}
                  </div>
                  <div className="mt-1 text-slate-600">
                    {c.lessons.map((l) => (isAr ? l.titleAr : l.titleEn)).join(" · ")}
                  </div>
                </div>
              ))}
            </div>
            <form onSubmit={handleAddLesson} className="flex flex-wrap gap-2 border-t border-slate-100 pt-4 text-xs">
              <input
                type="text"
                required
                value={lessonTitleEn}
                onChange={(e) => setLessonTitleEn(e.target.value)}
                placeholder={isAr ? "عنوان درس جديد..." : "New lesson title..."}
                className="flex-1 min-w-[200px] rounded-lg border border-slate-300 px-3 py-2"
              />
              <select
                value={lessonFormat}
                onChange={(e) => setLessonFormat(e.target.value as LmsContentFormat)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-2"
              >
                <option value="VIDEO">VIDEO</option>
                <option value="PDF">PDF</option>
                <option value="SLIDES">SLIDES</option>
                <option value="RICH_TEXT">RICH_TEXT</option>
                <option value="OFFLINE_PACKET">OFFLINE_PACKET</option>
              </select>
              <button
                type="submit"
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="rounded-lg px-4 py-2 font-semibold text-white"
              >
                {isAr ? "إضافة درس" : "Add Lesson"}
              </button>
            </form>
          </div>
        )}

        {studioTab === "questions" && (
          <div className="space-y-3 text-xs">
            <div className="flex flex-wrap gap-2">
              <select
                value={bloomFilter}
                onChange={(e) => setBloomFilter(e.target.value as LmsBloomLevel | "ALL")}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
              >
                <option value="ALL">{isAr ? "كل مستويات بلوم" : "All Bloom Levels"}</option>
                <option value="REMEMBER">REMEMBER</option>
                <option value="UNDERSTAND">UNDERSTAND</option>
                <option value="APPLY">APPLY</option>
                <option value="ANALYZE">ANALYZE</option>
                <option value="EVALUATE">EVALUATE</option>
                <option value="CREATE">CREATE</option>
              </select>
              <select
                value={difficultyFilter}
                onChange={(e) => setDifficultyFilter(e.target.value as LmsDifficulty | "ALL")}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
              >
                <option value="ALL">{isAr ? "كل مستويات الصعوبة" : "All Difficulties"}</option>
                <option value="EASY">EASY</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="HARD">HARD</option>
              </select>
            </div>
            <div className="divide-y divide-slate-100">
              {filteredQuestions.map((q) => (
                <div key={q.id} className="py-2.5">
                  <div className="text-[11px] text-slate-500">
                    {q.subjectCode} · {q.bloom} · {q.difficulty} · {q.points} pts
                  </div>
                  <div className="font-semibold text-slate-900">{isAr ? q.promptAr : q.promptEn}</div>
                </div>
              ))}
            </div>
          </div>
        )}

        {studioTab === "grading" && (
          <div className="space-y-3 text-xs">
            <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
              <div className="font-semibold text-slate-900">
                {isAr ? "عمر طارق المنصور — ورقة عمل المعادلات الخطية" : "Omar Tariq Al-Mansoor — Linear Equations Worksheet"}
              </div>
              <div className="mt-1 text-slate-600">
                /media/{brand.slug}/lms/submissions/omar-linear-eq.pdf
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <label className="font-semibold text-slate-700">
                {isAr ? "درجة سلم التقييم (/25):" : "Rubric Score (/25):"}
              </label>
              <input
                type="number"
                min={0}
                max={25}
                value={rubricScore}
                onChange={(e) => setRubricScore(Number(e.target.value) || 0)}
                className="w-20 rounded-md border border-slate-300 px-2.5 py-1 font-mono"
              />
              <input
                type="text"
                value={feedbackEn}
                onChange={(e) => setFeedbackEn(e.target.value)}
                className="flex-1 min-w-[200px] rounded-md border border-slate-300 px-3 py-1"
              />
              <button
                type="button"
                disabled={syncStatus === "PENDING_APPROVAL"}
                onClick={handleRequestSync}
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="rounded-lg px-4 py-1.5 font-semibold text-white disabled:opacity-50"
              >
                {syncStatus === "PENDING_APPROVAL"
                  ? isAr
                    ? "بانتظار اعتماد التدقيق المزدوج"
                    : "Pending Maker-Checker Approval"
                  : isAr
                    ? "ترحيل لسجل الدرجات (exam_results)"
                    : "Sync to Gradebook (Maker-Checker)"}
              </button>
            </div>
          </div>
        )}

        {studioTab === "live" && (
          <div className="space-y-4 text-xs">
            <form onSubmit={handleScheduleLive} className="grid gap-2 sm:grid-cols-4">
              <input
                type="text"
                required
                value={liveTitleEn}
                onChange={(e) => setLiveTitleEn(e.target.value)}
                placeholder={isAr ? "عنوان الحصة المباشرة" : "Live session title"}
                className="rounded-lg border border-slate-300 px-3 py-2 sm:col-span-2"
              />
              <select
                value={liveProvider}
                onChange={(e) => {
                  setLiveProvider(e.target.value as LmsLiveProvider);
                  setLiveError(null);
                }}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-2"
              >
                <option value="JITSI_SELF_HOSTED">JITSI_SELF_HOSTED</option>
                <option value="ZOOM">ZOOM</option>
                <option value="GOOGLE_MEET">GOOGLE_MEET</option>
                <option value="MS_TEAMS">MS_TEAMS</option>
                <option value="CUSTOM_URL">CUSTOM_URL</option>
              </select>
              <button
                type="submit"
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="rounded-lg px-3 py-2 font-semibold text-white"
              >
                {isAr ? "جدولة الحصة" : "Schedule"}
              </button>
              {liveProvider !== "JITSI_SELF_HOSTED" && (
                <div className="sm:col-span-4 space-y-1">
                  <input
                    type="url"
                    dir="ltr"
                    value={liveUrl}
                    onChange={(e) => setLiveUrl(e.target.value)}
                    placeholder="https://us06web.zoom.us/j/..."
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                  {liveError && <div className="text-rose-700 font-medium">{liveError}</div>}
                </div>
              )}
            </form>

            <div className="divide-y divide-slate-100">
              {liveSessions.map((sess) => {
                const embedUrl =
                  sess.provider === "JITSI_SELF_HOSTED"
                    ? buildJitsiEmbedUrl(brand.slug, sess.roomSlug ?? sess.id)
                    : null;
                return (
                  <div key={sess.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                    <div>
                      <div className="font-semibold text-slate-900">{isAr ? sess.titleAr : sess.titleEn}</div>
                      <div className="font-mono text-[11px] text-slate-500">
                        {sess.provider} · {sess.scheduledStart} · {embedUrl ?? sess.externalUrl}
                      </div>
                    </div>
                    <span className="font-semibold text-emerald-700">{sess.status}</span>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
