"use client";

import React, { useState } from "react";
import { useLocale } from "@/lib/i18n";
import {
  SEED_FRONTEND_COURSES,
  SEED_FRONTEND_LIVE_SESSIONS,
  SEED_FRONTEND_QUESTIONS,
  buildJitsiEmbedUrl,
  postLessonProgress,
  validateMediaSubmissionFilename,
} from "@/lib/lms";

interface PortalOnlineLearningPanelProps {
  mode: "student" | "parent";
  studentNameEn: string;
  studentNameAr: string;
  admissionNo: string;
}

export default function PortalOnlineLearningPanel({
  mode,
  studentNameEn,
  studentNameAr,
  admissionNo,
}: PortalOnlineLearningPanelProps) {
  const { locale, isAr, brand } = useLocale();
  const [completedLessons, setCompletedLessons] = useState<string[]>(["les-1"]);
  const [activeLessonId, setActiveLessonId] = useState<string | null>(null);
  const [quizAnswers, setQuizAnswers] = useState<Record<string, string>>({});
  const [quizScore, setQuizScore] = useState<number | null>(null);
  const [uploadName, setUploadName] = useState("");
  const [uploadNotice, setUploadNotice] = useState<{ ok: boolean; msg: string } | null>(null);
  const [showCert, setShowCert] = useState(false);

  const mathCourse = SEED_FRONTEND_COURSES[0];
  const roboticsCourse = SEED_FRONTEND_COURSES[1];
  const mathDone = mathCourse.lessons.every((l) => completedLessons.includes(l.id));
  const mathPct = Math.round(
    (mathCourse.lessons.filter((l) => completedLessons.includes(l.id)).length /
      mathCourse.lessons.length) *
      100,
  );

  async function toggleLesson(lessonId: string) {
    const nextDone = !completedLessons.includes(lessonId);
    setCompletedLessons((prev) =>
      nextDone ? [...prev, lessonId] : prev.filter((id) => id !== lessonId),
    );
    await postLessonProgress(lessonId, nextDone ? 900 : 120, nextDone, locale);
  }

  function handleGradeQuiz() {
    let earned = 0;
    for (const q of SEED_FRONTEND_QUESTIONS) {
      if (quizAnswers[q.id] === q.correctOptionId) earned += q.points;
    }
    setQuizScore(earned);
  }

  function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    const res = validateMediaSubmissionFilename(uploadName, brand.slug);
    if (!res.valid) {
      setUploadNotice({ ok: false, msg: res.error ?? "Upload rejected." });
      return;
    }
    setUploadNotice({
      ok: true,
      msg: isAr ? `تم الرفع بنجاح إلى ${res.safePath}` : `Uploaded safely to ${res.safePath}`,
    });
    setUploadName("");
  }

  if (mode === "parent") {
    return (
      <section className="grid gap-6 lg:grid-cols-2 text-xs">
        <div className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
          <h2 className="text-sm font-bold text-slate-900">
            {isAr ? "ملخص إنجاز المقررات الإلكترونية" : "Per-Child Course Completion"}
          </h2>
          <div className="space-y-3">
            <div>
              <div className="flex justify-between font-semibold text-slate-800">
                <span>{isAr ? mathCourse.titleAr : mathCourse.titleEn}</span>
                <span className="tabular-nums">{mathPct}%</span>
              </div>
              <div className="mt-1 h-2 w-full rounded-full bg-slate-100 overflow-hidden">
                <div style={{ width: `${mathPct}%`, backgroundColor: "var(--brand-primary)" }} className="h-full" />
              </div>
            </div>
            <div>
              <div className="flex justify-between font-semibold text-slate-800">
                <span>{isAr ? roboticsCourse.titleAr : roboticsCourse.titleEn}</span>
                <span className="tabular-nums">{mathDone ? "0%" : isAr ? "مقفول" : "Locked"}</span>
              </div>
            </div>
          </div>

          <div className="border-t border-slate-100 pt-3">
            <h3 className="font-bold text-slate-900">{isAr ? "ملاحظات المعلمين الأخيرة" : "Recent Teacher Feedback"}</h3>
            <p className="mt-1 text-slate-600">
              {isAr
                ? "أداء ممتاز في اختبار المعادلات الخطية (19/20) — يرجى تسليم ورقة العمل قبل الخميس."
                : "Excellent Linear Equations quiz score (19/20) — please submit worksheet #4 by Thursday."}
            </p>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
          <h2 className="text-sm font-bold text-slate-900">
            {isAr ? "الفصول الافتراضية القادمة" : "Upcoming Live Classes"}
          </h2>
          <div className="divide-y divide-slate-100">
            {SEED_FRONTEND_LIVE_SESSIONS.map((s) => (
              <div key={s.id} className="flex items-center justify-between gap-2 py-2.5">
                <div>
                  <div className="font-semibold text-slate-900">{isAr ? s.titleAr : s.titleEn}</div>
                  <div className="font-mono text-[11px] text-slate-500">
                    {s.provider} · {s.scheduledStart}
                  </div>
                </div>
                <a
                  href={s.provider === "JITSI_SELF_HOSTED" ? buildJitsiEmbedUrl(brand.slug, s.roomSlug ?? s.id) : s.externalUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{ color: "var(--brand-primary)" }}
                  className="font-semibold hover:underline whitespace-nowrap"
                >
                  {isAr ? "انضمام آمن" : "Safe Join"}
                </a>
              </div>
            ))}
          </div>
        </div>
      </section>
    );
  }

  const currentLesson = mathCourse.lessons.find((l) => l.id === activeLessonId) ?? mathCourse.lessons[0];

  return (
    <section className="space-y-5 text-xs">
      <div className="grid gap-4 md:grid-cols-2">
        {SEED_FRONTEND_COURSES.map((course) => {
          const locked = Boolean(course.prerequisiteCourseId) && !mathDone;
          const pct = course.id === mathCourse.id ? mathPct : 0;
          return (
            <div key={course.id} className="rounded-lg border border-slate-200 bg-white p-5 space-y-3">
              <div className="flex justify-between font-mono text-[11px] text-slate-500">
                <span>{course.code}</span>
                <span>{isAr ? course.teacherAr : course.teacherEn}</span>
              </div>
              <div className="text-sm font-bold text-slate-900">
                {isAr ? course.titleAr : course.titleEn}
              </div>
              {locked ? (
                <div className="rounded-md border border-amber-200 bg-amber-50 p-2.5 text-amber-900 font-medium">
                  {isAr
                    ? "مقفول بالمتطلب السابق: أكمل مقرر المعادلات الخطية أولاً."
                    : "Prerequisite Locked: Complete Linear Equations first."}
                </div>
              ) : (
                <>
                  <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
                    <div style={{ width: `${pct}%`, backgroundColor: "var(--brand-primary)" }} className="h-full" />
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => setActiveLessonId(course.lessons[0]?.id ?? null)}
                      style={{ backgroundColor: "var(--brand-primary)" }}
                      className="rounded-lg px-3.5 py-1.5 font-semibold text-white"
                    >
                      {isAr ? "استئناف الدرس" : "Resume Lesson"}
                    </button>
                    {mathDone && course.id === mathCourse.id && (
                      <button
                        type="button"
                        onClick={() => setShowCert((v) => !v)}
                        className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 font-semibold text-emerald-800"
                      >
                        {isAr ? "شهادة الإتمام (QR)" : "Completion Certificate (QR)"}
                      </button>
                    )}
                  </div>
                </>
              )}
            </div>
          );
        })}
      </div>

      {/* Lesson Player + Timed Quiz + /media/ Assignment Upload */}
      <div className="grid gap-5 lg:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-slate-900">
              {isAr ? currentLesson.titleAr : currentLesson.titleEn}
            </h3>
            <button
              type="button"
              onClick={() => toggleLesson(currentLesson.id)}
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="rounded-lg px-3 py-1.5 font-semibold text-white"
            >
              {completedLessons.includes(currentLesson.id)
                ? isAr
                  ? "مكتمل"
                  : "Completed"
                : isAr
                  ? "تحديد كمكتمل"
                  : "Mark Complete"}
            </button>
          </div>
          <div className="space-y-2 text-slate-700">
            {(isAr ? currentLesson.bodyAr : currentLesson.bodyEn).map((line, i) => (
              <p key={i}>{line}</p>
            ))}
          </div>
          <form onSubmit={handleUpload} className="space-y-2 border-t border-slate-100 pt-3">
            <div className="font-semibold text-slate-800">
              {isAr ? "تسليم الواجب (/media/)" : "Upload Assignment (/media/)"}
            </div>
            <div className="flex gap-2">
              <input
                type="text"
                value={uploadName}
                onChange={(e) => setUploadName(e.target.value)}
                placeholder="assignment-unit1.pdf"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 font-mono"
              />
              <button type="submit" className="rounded-lg border border-slate-300 px-3 py-1.5 font-semibold text-slate-800">
                {isAr ? "رفع" : "Upload"}
              </button>
            </div>
            {uploadNotice && (
              <div className={uploadNotice.ok ? "text-emerald-700 font-medium" : "text-rose-700 font-medium"}>
                {uploadNotice.msg}
              </div>
            )}
          </form>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-slate-900">
              {isAr ? "اختبار قصير موقوت" : "Timed Quick Quiz"}
            </h3>
            {quizScore !== null && (
              <span className="font-bold text-emerald-700 tabular-nums">
                {quizScore} / 10
              </span>
            )}
          </div>
          {SEED_FRONTEND_QUESTIONS.map((q) => (
            <div key={q.id} className="space-y-1.5">
              <div className="font-semibold text-slate-800">{isAr ? q.promptAr : q.promptEn}</div>
              <div className="flex flex-wrap gap-2">
                {q.options?.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setQuizAnswers((p) => ({ ...p, [q.id]: opt.id }))}
                    className={`rounded-md border px-3 py-1 ${
                      quizAnswers[q.id] === opt.id
                        ? "border-slate-900 bg-slate-900 text-white"
                        : "border-slate-200 bg-white text-slate-700"
                    }`}
                  >
                    {isAr ? opt.ar : opt.en}
                  </button>
                ))}
              </div>
            </div>
          ))}
          <button
            type="button"
            onClick={handleGradeQuiz}
            style={{ backgroundColor: "var(--brand-primary)" }}
            className="rounded-lg px-4 py-1.5 font-semibold text-white"
          >
            {isAr ? "تصحيح الاختبار فوراً" : "Submit & Auto-Grade"}
          </button>
        </div>
      </div>

      {showCert && (
        <div className="rounded-lg border-2 border-slate-300 bg-white p-5 text-center space-y-2">
          <div className="font-bold text-slate-900 text-base">
            {isAr ? "شهادة إتمام مقرر معتمدة" : "Verified Course Completion Certificate"}
          </div>
          <div className="text-sm font-semibold" style={{ color: "var(--brand-primary)" }}>
            {isAr ? studentNameAr : studentNameEn} ({admissionNo})
          </div>
          <div className="font-mono text-[11px] text-slate-500">
            QR Token: VER-{brand.slug.slice(0, 6).toUpperCase()}-2026-001
          </div>
        </div>
      )}
    </section>
  );
}
