"use client";

import React, { useMemo, useRef, useState } from "react";

export interface MicroTopic {
  id: string;
  title_ar: string;
  title_en: string;
  body_ar: string;
  body_en: string;
  audio_url?: string;
}

export interface MicroChapter {
  id: string;
  order: number;
  title_ar: string;
  title_en: string;
  estimated_minutes: number;
  process_loop?: string[];
  topics: MicroTopic[];
}

export interface StackableProgramView {
  id: string;
  code: string;
  program_type: "MINI_MBA" | "EXECUTIVE_MASTER" | "PROGRAM_CERTIFICATE";
  title_ar: string;
  title_en: string;
  courses: {
    id: string;
    title_ar: string;
    title_en: string;
    hours: number;
    completed: boolean;
    score_percent?: number;
    certificate_code?: string;
  }[];
  program_certificate_code?: string;
}

export function SelfPacedChapterAudioAndCredentialsHub({
  locale = "ar",
  courseTitleAr = "الإدارة الاستراتيجية والقيادة التنفيذية",
  courseTitleEn = "Strategic Management & Executive Leadership",
  liveLectureJoinUrl,
  chapters = [],
  programs = [],
  publicVerifyBaseUrl = "https://edu-ye.online",
  institutionName = "EduCloud Academic Institute",
  onAutoSaveProgress,
}: {
  locale?: "ar" | "en";
  courseTitleAr?: string;
  courseTitleEn?: string;
  liveLectureJoinUrl?: string;
  chapters?: MicroChapter[];
  programs?: StackableProgramView[];
  publicVerifyBaseUrl?: string;
  institutionName?: string;
  onAutoSaveProgress?: (state: { chapterId: string; topicId: string; completedTopicIds: string[]; audioSeconds: number }) => void;
}) {
  const isAr = locale === "ar";
  const [view, setView] = useState<"PLAYER" | "STACKABLE_PROGRAMS" | "VERIFY">("PLAYER");
  const [activeChapterIdx, setActiveChapterIdx] = useState(0);
  const [activeTopicIdx, setActiveTopicIdx] = useState(0);
  const [completedTopics, setCompletedTopics] = useState<string[]>([]);
  const [verifyQuery, setVerifyQuery] = useState("");
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const currentChapter = chapters[activeChapterIdx] || null;
  const currentTopic = currentChapter?.topics[activeTopicIdx] || null;

  const totalTopics = useMemo(
    () => chapters.reduce((acc, ch) => acc + ch.topics.length, 0),
    [chapters]
  );

  const completionPct = totalTopics > 0 ? Math.round((completedTopics.length / totalTopics) * 100) : 0;

  function markTopicCompleteAndAdvance() {
    if (!currentChapter || !currentTopic) return;
    const nextCompleted = completedTopics.includes(currentTopic.id)
      ? completedTopics
      : [...completedTopics, currentTopic.id];
    setCompletedTopics(nextCompleted);

    onAutoSaveProgress?.({
      chapterId: currentChapter.id,
      topicId: currentTopic.id,
      completedTopicIds: nextCompleted,
      audioSeconds: Math.floor(audioRef.current?.currentTime || 0),
    });

    if (activeTopicIdx + 1 < currentChapter.topics.length) {
      setActiveTopicIdx(activeTopicIdx + 1);
    } else if (activeChapterIdx + 1 < chapters.length) {
      setActiveChapterIdx(activeChapterIdx + 1);
      setActiveTopicIdx(0);
    }
  }

  function buildLinkedInUrl(certName: string, certCode: string) {
    const now = new Date();
    const params = new URLSearchParams({
      startTask: "CERTIFICATION_NAME",
      name: certName,
      organizationName: institutionName,
      issueYear: String(now.getFullYear()),
      issueMonth: String(now.getMonth() + 1),
      certId: certCode,
      certUrl: `${publicVerifyBaseUrl.replace(/\/$/, "")}/verify?code=${certCode}`,
    });
    return `https://www.linkedin.com/profile/add?${params.toString()}`;
  }

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="rounded-2xl border border-slate-800 bg-slate-950 text-slate-100 overflow-hidden">
      {/* Top Mode Switcher combining Self-Paced Chapters + Live Stream Classroom + Stackable Degrees */}
      <div className="border-b border-slate-800 bg-slate-900/80 px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold">{isAr ? courseTitleAr : courseTitleEn}</h2>
          <p className="text-xs text-slate-400">
            {isAr
              ? `تعلم ذاتي مركز (نص + استماع صوتي) • حفظ تلقائي للتقدم (${completionPct}%)`
              : `Distraction-free Text & Audio Chapters • Auto-saved progress (${completionPct}%)`}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {liveLectureJoinUrl && (
            <a
              href={liveLectureJoinUrl}
              className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold flex items-center gap-1.5"
            >
              <span>●</span>
              <span>{isAr ? "انضمام للمحاضرة المباشرة الآن" : "Join Live Stream Classroom"}</span>
            </a>
          )}
          <button
            type="button"
            onClick={() => setView("PLAYER")}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${view === "PLAYER" ? "bg-indigo-500 text-white" : "bg-slate-800 text-slate-300"}`}
          >
            {isAr ? "الفصول والاستماع الصوتي" : "Chapters & Audio"}
          </button>
          <button
            type="button"
            onClick={() => setView("STACKABLE_PROGRAMS")}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${view === "STACKABLE_PROGRAMS" ? "bg-indigo-500 text-white" : "bg-slate-800 text-slate-300"}`}
          >
            {isAr ? "الشهادات التراكمية والماجستير المهني" : "Stackable Programs & Degrees"}
          </button>
          <button
            type="button"
            onClick={() => setView("VERIFY")}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${view === "VERIFY" ? "bg-indigo-500 text-white" : "bg-slate-800 text-slate-300"}`}
          >
            {isAr ? "التحقق الفوري من الشهادات" : "Verify Certificate"}
          </button>
        </div>
      </div>

      {view === "PLAYER" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 min-h-[480px]">
          {/* Chapter & Topic Outline Sidebar */}
          <aside className="lg:col-span-4 border-b lg:border-b-0 lg:border-e border-slate-800 bg-slate-900/40 p-4 space-y-3">
            <div className="w-full bg-slate-800 h-2 rounded-full overflow-hidden">
              <div className="bg-emerald-500 h-full transition-all" style={{ width: `${completionPct}%` }} />
            </div>
            {chapters.map((ch, cIdx) => (
              <div key={ch.id} className="rounded-xl border border-slate-800/80 bg-slate-900/60 p-3">
                <button
                  type="button"
                  onClick={() => {
                    setActiveChapterIdx(cIdx);
                    setActiveTopicIdx(0);
                  }}
                  className="w-full text-start flex items-center justify-between gap-2"
                >
                  <span className="text-xs font-bold text-slate-200">
                    {isAr ? `الفصل ${ch.order}: ${ch.title_ar}` : `Chapter ${ch.order}: ${ch.title_en}`}
                  </span>
                  <span className="text-[11px] text-slate-400">{ch.estimated_minutes}m</span>
                </button>
                {cIdx === activeChapterIdx && (
                  <ul className="mt-2 space-y-1 border-t border-slate-800 pt-2">
                    {ch.topics.map((tp, tIdx) => {
                      const done = completedTopics.includes(tp.id);
                      return (
                        <li key={tp.id}>
                          <button
                            type="button"
                            onClick={() => setActiveTopicIdx(tIdx)}
                            className={`w-full text-start text-xs px-2.5 py-1.5 rounded-lg flex items-center justify-between ${
                              tIdx === activeTopicIdx ? "bg-indigo-500/20 text-indigo-300 font-semibold" : "text-slate-400 hover:bg-slate-800/60"
                            }`}
                          >
                            <span>{isAr ? tp.title_ar : tp.title_en}</span>
                            {done && <span className="text-emerald-400">✓</span>}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            ))}
          </aside>

          {/* Distraction-Free Reader + Synchronized Audio Bar */}
          <section className="lg:col-span-8 p-6 flex flex-col justify-between">
            {currentChapter && currentTopic ? (
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
                  <span className="text-xs uppercase tracking-wider text-indigo-400 font-semibold">
                    {isAr
                      ? `الفصل ${currentChapter.order} من ${chapters.length} • ${currentTopic.title_ar}`
                      : `Chapter ${currentChapter.order} of ${chapters.length} • ${currentTopic.title_en}`}
                  </span>
                </div>

                {/* Audio Narration Player (Read or Listen in Your Language) */}
                {currentTopic.audio_url && (
                  <div className="mb-5 rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-3 flex items-center gap-3">
                    <span className="text-xs font-semibold text-indigo-300 shrink-0">
                      {isAr ? "🎧 استمع للفصل صوتياً:" : "🎧 Listen to Chapter Audio:"}
                    </span>
                    <audio ref={audioRef} controls src={currentTopic.audio_url} className="w-full h-8" />
                  </div>
                )}

                {/* Visual Process Loop Pills (Clean-room Mental Model Diagram) */}
                {currentChapter.process_loop && currentChapter.process_loop.length > 0 && (
                  <div className="mb-5 flex flex-wrap items-center gap-2 rounded-xl bg-slate-900 border border-slate-800 p-3">
                    {currentChapter.process_loop.map((step, idx) => (
                      <React.Fragment key={step}>
                        <span className="px-3 py-1 rounded-lg bg-slate-800 text-amber-300 text-xs font-bold">{step}</span>
                        {idx + 1 < (currentChapter.process_loop?.length || 0) && (
                          <span className="text-slate-500 text-xs">{isAr ? "←" : "→"}</span>
                        )}
                      </React.Fragment>
                    ))}
                  </div>
                )}

                <article className="prose prose-invert max-w-none text-sm leading-7 text-slate-200 whitespace-pre-line">
                  {isAr ? currentTopic.body_ar : currentTopic.body_en}
                </article>
              </div>
            ) : (
              <p className="text-sm text-slate-400">
                {isAr ? "لا توجد فصول مضافة بعد لهذا المقرر." : "No self-paced chapters configured yet."}
              </p>
            )}

            {currentTopic && (
              <div className="mt-8 pt-4 border-t border-slate-800 flex items-center justify-between">
                <span className="text-xs text-slate-400">
                  {isAr ? "يتم حفظ موضع القراءة والصوت تلقائياً على السحابة" : "Reading & audio position auto-saved"}
                </span>
                <button
                  type="button"
                  onClick={markTopicCompleteAndAdvance}
                  className="px-5 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs transition"
                >
                  {isAr ? "إكمال المحور والانتقال للتالي ←" : "Complete & Continue →"}
                </button>
              </div>
            )}
          </section>
        </div>
      )}

      {view === "STACKABLE_PROGRAMS" && (
        <div className="p-6 space-y-5">
          <div className="rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-4">
            <h3 className="text-sm font-bold text-indigo-300">
              {isAr
                ? "نظام الشهادات التراكمية والدرجات المهنية (Stackable Credentials)"
                : "Automatic Stackable Program & Executive Degree Pathways"}
            </h3>
            <p className="text-xs text-slate-300 mt-1">
              {isAr
                ? "كل مقرر تنجزه يُحتسب تلقائياً في جميع البرامج والدرجات المهنية المرتبطة به — وعند إتمام المقررات المطلوبة تصدر شهادة البرنامج وخطاب التأكيد الموقّع بالدرجات تلقائياً ومجاناً."
                : "Every completed course automatically counts toward all overlapping programs. Completing all required courses instantly unlocks your Program/Degree Certificate + Signed Score Confirmation Letter."}
            </p>
          </div>

          {programs.map((prog) => {
            const doneCount = prog.courses.filter((c) => c.completed).length;
            const totalCount = prog.courses.length;
            const unlocked = totalCount > 0 && doneCount === totalCount;
            return (
              <div key={prog.id} className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-amber-500/20 text-amber-300 font-semibold">
                      {prog.program_type}
                    </span>
                    <h4 className="text-base font-bold mt-1">{isAr ? prog.title_ar : prog.title_en}</h4>
                  </div>
                  <span className="text-xs font-bold text-emerald-400">
                    {doneCount} / {totalCount} {isAr ? "مقررات مكتملة" : "Courses Completed"}
                  </span>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                  {prog.courses.map((c, idx) => (
                    <div
                      key={c.id}
                      className={`rounded-xl border p-3 flex items-center justify-between text-xs ${
                        c.completed ? "border-emerald-500/30 bg-emerald-950/20" : "border-slate-800 bg-slate-950/50"
                      }`}
                    >
                      <div>
                        <p className="font-semibold">
                          {idx + 1}. {isAr ? c.title_ar : c.title_en}
                        </p>
                        <p className="text-slate-400 mt-0.5">
                          {c.hours}h • {c.completed ? `${c.score_percent ?? 100}%` : isAr ? "قيد الدراسة" : "Pending"}
                        </p>
                      </div>
                      {c.completed && c.certificate_code && (
                        <a
                          href={buildLinkedInUrl(isAr ? c.title_ar : c.title_en, c.certificate_code)}
                          target="_blank"
                          rel="noreferrer"
                          className="px-2.5 py-1 rounded-lg bg-sky-500/20 text-sky-300 hover:bg-sky-500/30 font-semibold"
                        >
                          LinkedIn +
                        </a>
                      )}
                    </div>
                  ))}
                </div>

                {unlocked && prog.program_certificate_code && (
                  <div className="rounded-xl border border-amber-500/40 bg-amber-950/20 p-4 flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="text-xs font-bold text-amber-300">
                        {isAr
                          ? `🎉 الشهادة التراكمية جاهزة! رمز التحقق: ${prog.program_certificate_code}`
                          : `🎉 Stackable Credential Unlocked! Verification ID: ${prog.program_certificate_code}`}
                      </p>
                      <p className="text-[11px] text-slate-300 mt-0.5">
                        {isAr
                          ? "تشمل: شهادة البرنامج بصيغة PDF + خطاب تأكيد رسمي موقّع بكشف الدرجات."
                          : "Includes: Official Program Certificate PDF + Signed Letter of Confirmation with course scores."}
                      </p>
                    </div>
                    <a
                      href={buildLinkedInUrl(isAr ? prog.title_ar : prog.title_en, prog.program_certificate_code)}
                      target="_blank"
                      rel="noreferrer"
                      className="px-3.5 py-2 rounded-xl bg-amber-500 text-slate-950 font-bold text-xs"
                    >
                      {isAr ? "مشاركة على LinkedIn" : "Add to LinkedIn"}
                    </a>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {view === "VERIFY" && (
        <div className="p-6 max-w-xl mx-auto space-y-4">
          <h3 className="text-lg font-bold text-center">
            {isAr ? "تحقّق من صحة الشهادة في ثوانٍ" : "Verify a Certificate in Seconds"}
          </h3>
          <p className="text-xs text-slate-400 text-center">
            {isAr
              ? "أدخل رقم التحقق المطبوع أسفل يمين الشهادة (مثال: MSU-482-910-375) أو البريد الإلكتروني لحامل الشهادة للتأكد الفوري من صحتها."
              : "Enter the dashed Verification ID printed in the bottom-right corner (e.g., MSU-482-910-375) or the holder's email."}
          </p>
          <div className="flex gap-2">
            <input
              dir="ltr"
              value={verifyQuery}
              onChange={(e) => setVerifyQuery(e.target.value)}
              placeholder="MSU-482-910-375 / student@domain.com"
              className="flex-1 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2.5 text-sm"
            />
            <a
              href={`/api/v1/higher-ed/public/verify?code=${encodeURIComponent(verifyQuery)}`}
              target="_blank"
              rel="noreferrer"
              className="px-5 py-2.5 rounded-xl bg-indigo-500 hover:bg-indigo-400 text-white font-bold text-xs flex items-center"
            >
              {isAr ? "تحقق الآن" : "Verify"}
            </a>
          </div>
        </div>
      )}
    </div>
  );
}
