"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

type CefrSkill = "LISTENING" | "READING" | "GRAMMAR" | "VOCABULARY";

interface CefrCredentialSummary {
  id: string;
  verification_code: string;
  cefr_level?: string | null;
  score_percent?: number | null;
  verify_url: string;
  linkedin_add_url: string;
  pdf_url_ar: string;
  pdf_url_en: string;
}

interface LearnerCefrTest {
  id: string;
  code: string;
  language_code: string;
  title_ar: string;
  title_en: string;
  description_ar?: string | null;
  description_en?: string | null;
  duration_minutes: number;
  free_retakes: boolean;
  is_placement_exam: boolean;
  question_count: number;
  skill_counts: Record<CefrSkill, number>;
  active_attempt?: {
    id: string;
    status: string;
    elapsed_seconds: number;
    answered_count: number;
  } | null;
  best_cefr_level?: string | null;
  best_score_100?: number | null;
  best_credential?: CefrCredentialSummary | null;
  completed_count: number;
  can_start_new: boolean;
}

interface StrippedCefrQuestion {
  id: string;
  skill: CefrSkill;
  prompt_en: string;
  prompt_ar: string;
  passage_en?: string | null;
  passage_ar?: string | null;
  audio_stream_url?: string | null;
  options: Array<{ id: string; text_en: string; text_ar: string }>;
  points: number;
}

interface ActiveSession {
  attemptId: string;
  testId: string;
  titleAr: string;
  titleEn: string;
  durationMinutes: number;
  questions: StrippedCefrQuestion[];
  answers: Record<string, string>;
  elapsedSeconds: number;
}

interface SubmitResult {
  attempt: {
    id: string;
    listening_score?: number | null;
    reading_score?: number | null;
    grammar_score?: number | null;
    vocabulary_score?: number | null;
    total_score_100: number;
    cefr_level: string;
  };
  cefr_band: {
    level: string;
    label_en: string;
    label_ar: string;
    desc_en: string;
    desc_ar: string;
  };
  credential?: CefrCredentialSummary | null;
}

const SKILL_META: Record<CefrSkill, { ar: string; en: string; icon: string }> = {
  LISTENING: { ar: "الاستماع", en: "Listening", icon: "🎧" },
  READING: { ar: "القراءة", en: "Reading", icon: "📖" },
  GRAMMAR: { ar: "القواعد", en: "Grammar", icon: "✍️" },
  VOCABULARY: { ar: "المفردات", en: "Vocabulary", icon: "🔤" },
};

const CEFR_ORDER = ["A1", "A2", "B1", "B2", "C1", "C2"];

function formatTimer(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

export default function PortalCefrPlacementTab() {
  const { locale, isAr } = useLocale();
  const [tests, setTests] = useState<LearnerCefrTest[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [session, setSession] = useState<ActiveSession | null>(null);
  const [activeSkill, setActiveSkill] = useState<CefrSkill>("LISTENING");
  const [busyAction, setBusyAction] = useState(false);
  const [result, setResult] = useState<SubmitResult | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const loadTests = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{ tests: LearnerCefrTest[] }>("/api/v1/cefr/tests", { locale });
      setTests(res.tests || []);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load CEFR tests.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    loadTests();
  }, [loadTests]);

  // Countdown tick while inside active assessment
  useEffect(() => {
    if (!session) {
      if (timerRef.current) clearInterval(timerRef.current);
      return;
    }
    timerRef.current = setInterval(() => {
      setSession((prev) => (prev ? { ...prev, elapsedSeconds: prev.elapsedSeconds + 1 } : null));
    }, 1000);
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [session?.attemptId]);

  async function handleStartOrResume(testId: string) {
    setBusyAction(true);
    setErrorMsg(null);
    setNotice(null);
    setResult(null);
    try {
      const res = await clientApiFetch<{
        resumed: boolean;
        attempt: { id: string; answers_state_json: Record<string, string>; elapsed_seconds: number };
        test: {
          id: string;
          title_ar: string;
          title_en: string;
          duration_minutes: number;
          questions: StrippedCefrQuestion[];
        };
      }>(`/api/v1/cefr/tests/${testId}/start-or-resume`, { method: "POST", locale });

      const firstSkill = res.test.questions[0]?.skill || "LISTENING";
      setActiveSkill(firstSkill);
      setSession({
        attemptId: res.attempt.id,
        testId: res.test.id,
        titleAr: res.test.title_ar,
        titleEn: res.test.title_en,
        durationMinutes: res.test.duration_minutes,
        questions: res.test.questions,
        answers: res.attempt.answers_state_json || {},
        elapsedSeconds: res.attempt.elapsed_seconds || 0,
      });
      if (res.resumed) {
        setNotice(isAr ? "تم استئناف محاولتك السابقة من حيث توقفت." : "Resumed your saved attempt.");
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Unable to start assessment.");
    } finally {
      setBusyAction(false);
    }
  }

  function handleSelectAnswer(questionId: string, optionId: string) {
    setSession((prev) => {
      if (!prev) return null;
      const nextAnswers = { ...prev.answers, [questionId]: optionId };
      // Fire-and-forget cloud progress save
      clientApiFetch(`/api/v1/cefr/attempts/${prev.attemptId}/save-progress`, {
        method: "PUT",
        locale,
        body: JSON.stringify({
          answers_state_json: nextAnswers,
          elapsed_seconds: prev.elapsedSeconds,
          status: "IN_PROGRESS",
        }),
      }).catch(() => {});
      return { ...prev, answers: nextAnswers };
    });
  }

  async function handlePauseAndExit() {
    if (!session) return;
    setBusyAction(true);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/cefr/attempts/${session.attemptId}/save-progress`, {
        method: "PUT",
        locale,
        body: JSON.stringify({
          answers_state_json: session.answers,
          elapsed_seconds: session.elapsedSeconds,
          status: "PAUSED",
        }),
      });
      setSession(null);
      setNotice(
        isAr
          ? "تم حفظ إجاباتك وإيقاف الاختبار مؤقتاً. يمكنك المتابعة لاحقاً من أي جهاز."
          : "Progress saved & paused. You can resume anytime from any device.",
      );
      await loadTests();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to pause attempt.");
    } finally {
      setBusyAction(false);
    }
  }

  async function handleSubmit() {
    if (!session) return;
    setBusyAction(true);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<SubmitResult>(`/api/v1/cefr/attempts/${session.attemptId}/submit`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          answers_state_json: session.answers,
          elapsed_seconds: session.elapsedSeconds,
        }),
      });
      setResult(res);
      setSession(null);
      await loadTests();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit CEFR test.");
    } finally {
      setBusyAction(false);
    }
  }

  const availableSkills = useMemo(() => {
    if (!session) return [] as CefrSkill[];
    const present = new Set(session.questions.map((q) => q.skill));
    return (["LISTENING", "READING", "GRAMMAR", "VOCABULARY"] as CefrSkill[]).filter((s) => present.has(s));
  }, [session]);

  const visibleQuestions = useMemo(
    () => (session ? session.questions.filter((q) => q.skill === activeSkill) : []),
    [session, activeSkill],
  );

  // Result Celebration View
  if (result) {
    const skillRows = [
      { key: "LISTENING" as CefrSkill, score: result.attempt.listening_score },
      { key: "READING" as CefrSkill, score: result.attempt.reading_score },
      { key: "GRAMMAR" as CefrSkill, score: result.attempt.grammar_score },
      { key: "VOCABULARY" as CefrSkill, score: result.attempt.vocabulary_score },
    ].filter((r) => r.score !== null && r.score !== undefined);

    return (
      <div className="space-y-5">
        <div className="rounded-3xl border border-indigo-200 bg-gradient-to-br from-indigo-950 via-slate-900 to-teal-950 p-6 text-white shadow-lg">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <div className="inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1 text-xs font-bold text-teal-200">
                ✓ {isAr ? "تم تقييم المهارات الأربع وإصدار شهادة CEFR الموثّقة" : "4-Skill CEFR Assessment Graded & Certified"}
              </div>
              <h2 className="mt-3 text-2xl font-black">
                {isAr ? result.cefr_band.label_ar : result.cefr_band.label_en}
              </h2>
              <p className="mt-1 max-w-xl text-xs text-slate-200">
                {isAr ? result.cefr_band.desc_ar : result.cefr_band.desc_en}
              </p>
            </div>
            <div className="flex flex-col items-center rounded-2xl border border-white/20 bg-white/10 px-7 py-4">
              <span className="text-[11px] font-bold uppercase tracking-wider text-teal-200">CEFR LEVEL</span>
              <span className="text-5xl font-black text-white">{result.attempt.cefr_level}</span>
              <span className="mt-1 font-mono text-xs font-bold text-amber-300">
                {result.attempt.total_score_100.toFixed(1)} / 100
              </span>
            </div>
          </div>

          {/* A1-C2 Scale Strip */}
          <div dir="ltr" className="mt-6 grid grid-cols-6 gap-2">
            {CEFR_ORDER.map((lvl) => {
              const active = lvl === result.attempt.cefr_level;
              return (
                <div
                  key={lvl}
                  className={`rounded-xl border px-2 py-2 text-center font-black transition ${
                    active
                      ? "border-amber-300 bg-amber-400 text-slate-950 shadow-md"
                      : "border-white/15 bg-white/5 text-white/60"
                  }`}
                >
                  {lvl}
                </div>
              );
            })}
          </div>
        </div>

        {/* 4-Skill Visual Breakdown */}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {skillRows.map((sr) => {
            const pct = Number(sr.score ?? 0);
            const meta = SKILL_META[sr.key];
            return (
              <div
                key={sr.key}
                className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-extrabold text-slate-800 dark:text-slate-200">
                    {meta.icon} {isAr ? meta.ar : meta.en}
                  </span>
                  <span className="font-mono text-sm font-black text-indigo-700 dark:text-indigo-300">
                    {pct.toFixed(1)}%
                  </span>
                </div>
                <div className="mt-3 h-2.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-indigo-600 to-teal-500"
                    style={{ width: `${Math.min(100, Math.max(0, pct))}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>

        {/* Instant Certificate Actions */}
        {result.credential && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 p-5 dark:border-emerald-800 dark:bg-emerald-950/30">
            <div>
              <div className="text-xs font-extrabold text-emerald-900 dark:text-emerald-200">
                {isAr ? "شهادة CEFR الرقمية جاهزة للتحميل والمشاركة" : "Your Verifiable CEFR Certificate is Ready"}
              </div>
              <div className="mt-1 font-mono text-xs font-bold text-emerald-700 dark:text-emerald-300">
                ID: {result.credential.verification_code}
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <a
                href={isAr ? result.credential.pdf_url_ar : result.credential.pdf_url_en}
                target="_blank"
                rel="noopener noreferrer"
                className="rounded-xl bg-indigo-700 px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-indigo-800"
              >
                📄 {isAr ? "تحميل شهادة CEFR (PDF)" : "Download CEFR Certificate PDF"}
              </a>
              <a
                href={result.credential.linkedin_add_url}
                target="_blank"
                rel="noopener noreferrer"
                className="rounded-xl bg-[#0A66C2] px-4 py-2 text-xs font-bold text-white shadow-xs hover:opacity-90"
              >
                in {isAr ? "إضافة إلى LinkedIn" : "Add to LinkedIn"}
              </a>
              <Link
                href={`/verify?code=${encodeURIComponent(result.credential.verification_code)}`}
                className="rounded-xl border border-emerald-300 bg-white px-4 py-2 text-xs font-bold text-emerald-800 hover:bg-emerald-100 dark:border-emerald-700 dark:bg-slate-900 dark:text-emerald-300"
              >
                ✓ {isAr ? "صفحة التحقق" : "Verify Online"}
              </Link>
              <button
                type="button"
                onClick={() => setResult(null)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-bold text-slate-700 dark:border-slate-700 dark:text-slate-200"
              >
                {isAr ? "العودة للاختبارات" : "Back to Tests"}
              </button>
            </div>
          </div>
        )}
      </div>
    );
  }

  // Active 4-Skill Assessment Player
  if (session) {
    const remaining = Math.max(0, session.durationMinutes * 60 - session.elapsedSeconds);
    const answeredCount = Object.keys(session.answers).length;
    const totalCount = session.questions.length;

    return (
      <div className="space-y-4">
        {/* Sticky Player Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-indigo-200 bg-white p-4 shadow-xs dark:border-indigo-900 dark:bg-slate-900">
          <div>
            <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
              {isAr ? session.titleAr : session.titleEn}
            </h3>
            <div className="mt-0.5 text-[11px] font-semibold text-slate-500">
              {isAr
                ? `تمت الإجابة على ${answeredCount} من ${totalCount} سؤالاً`
                : `Answered ${answeredCount} of ${totalCount} items`}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-1.5 font-mono text-xs font-black text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
              ⏱ {formatTimer(remaining)}
            </div>
            <button
              type="button"
              disabled={busyAction}
              onClick={handlePauseAndExit}
              className="rounded-xl border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
            >
              ⏸ {isAr ? "إيقاف مؤقت والمتابعة لاحقاً" : "Pause & Resume Later"}
            </button>
            <button
              type="button"
              disabled={busyAction}
              onClick={handleSubmit}
              className="rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-emerald-700 disabled:opacity-60"
            >
              {busyAction ? (isAr ? "جاري التصحيح..." : "Grading...") : isAr ? "إنهاء وتصحيح الاختبار" : "Submit & Get CEFR Level"}
            </button>
          </div>
        </div>

        {/* 4-Skill Section Switcher */}
        <div className="flex flex-wrap gap-2">
          {availableSkills.map((sk) => {
            const meta = SKILL_META[sk];
            const qs = session.questions.filter((q) => q.skill === sk);
            const done = qs.filter((q) => Boolean(session.answers[q.id])).length;
            const active = activeSkill === sk;
            return (
              <button
                key={sk}
                type="button"
                onClick={() => setActiveSkill(sk)}
                className={`rounded-xl border px-3.5 py-2 text-xs font-bold transition ${
                  active
                    ? "border-indigo-600 bg-indigo-600 text-white shadow-xs"
                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200"
                }`}
              >
                {meta.icon} {isAr ? meta.ar : meta.en} ({done}/{qs.length})
              </button>
            );
          })}
        </div>

        {/* Questions List */}
        <div className="space-y-4">
          {visibleQuestions.map((q, idx) => {
            const hasPassage = Boolean(q.passage_en || q.passage_ar);
            const selected = session.answers[q.id] || "";
            return (
              <div
                key={q.id}
                className={`rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900 ${
                  hasPassage ? "grid gap-5 lg:grid-cols-2" : ""
                }`}
              >
                {hasPassage && (
                  <div className="rounded-xl border border-teal-200 bg-teal-50/50 p-4 dark:border-teal-900 dark:bg-teal-950/30">
                    <div className="mb-2 text-[11px] font-extrabold uppercase tracking-wide text-teal-800 dark:text-teal-300">
                      📖 {isAr ? "نص القراءة (Reading Passage)" : "Reading Passage"}
                    </div>
                    <p className="whitespace-pre-line text-xs leading-relaxed text-slate-800 dark:text-slate-200">
                      {q.passage_en}
                    </p>
                    {isAr && q.passage_ar && (
                      <p className="mt-3 border-t border-teal-200/70 pt-2 text-xs leading-relaxed text-slate-600 dark:border-teal-900 dark:text-slate-400">
                        {q.passage_ar}
                      </p>
                    )}
                  </div>
                )}

                <div className="space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-[11px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                      #{idx + 1} • {q.id}
                    </span>
                    <span className="text-[11px] font-semibold text-indigo-600 dark:text-indigo-400">
                      {SKILL_META[q.skill].icon} {isAr ? SKILL_META[q.skill].ar : SKILL_META[q.skill].en}
                    </span>
                  </div>

                  {q.audio_stream_url && (
                    <div className="rounded-xl border border-indigo-200 bg-indigo-50/50 p-3 dark:border-indigo-900 dark:bg-indigo-950/30">
                      <div className="mb-1.5 text-[11px] font-bold text-indigo-800 dark:text-indigo-300">
                        🎧 {isAr ? "استمع إلى المقطع الصوتي قبل الإجابة" : "Listen to the audio prompt before answering"}
                      </div>
                      <audio controls preload="metadata" src={q.audio_stream_url} className="w-full" />
                    </div>
                  )}

                  <div className="text-sm font-bold text-slate-900 dark:text-white">
                    {isAr ? q.prompt_ar || q.prompt_en : q.prompt_en}
                  </div>
                  {isAr && q.prompt_en && q.prompt_ar && q.prompt_en !== q.prompt_ar && (
                    <div dir="ltr" className="text-xs text-slate-500 dark:text-slate-400">
                      {q.prompt_en}
                    </div>
                  )}

                  <div className="grid gap-2 pt-1">
                    {q.options.map((opt) => {
                      const isSel = selected === opt.id;
                      return (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => handleSelectAnswer(q.id, opt.id)}
                          className={`flex items-center gap-3 rounded-xl border px-3.5 py-2.5 text-start text-xs font-semibold transition ${
                            isSel
                              ? "border-indigo-600 bg-indigo-50 text-indigo-900 dark:border-indigo-500 dark:bg-indigo-950/60 dark:text-indigo-100"
                              : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800/50 dark:text-slate-200"
                          }`}
                        >
                          <span
                            className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full font-mono text-[11px] font-black ${
                              isSel ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300"
                            }`}
                          >
                            {opt.id}
                          </span>
                          <span>{isAr ? opt.text_ar || opt.text_en : opt.text_en}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  // Default Hub View: Published Tests + Best CEFR Badges
  return (
    <div className="space-y-5">
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">
          {isAr ? "اختبارات تحديد المستوى واللغات (CEFR A1–C2)" : "CEFR Language & Placement Assessments (A1–C2)"}
        </h2>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          {isAr
            ? "اختبر مهاراتك الأربع (الاستماع، القراءة، القواعد، والمفردات)، أوقف الاختبار وتابعه في أي وقت، واحصل فوراً على شهادة CEFR رقمية موثّقة."
            : "Assess Listening, Reading, Grammar, and Vocabulary with pause-and-resume anytime, and unlock an instant verifiable CEFR Certificate."}
        </p>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-bold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-bold text-rose-800 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
          {errorMsg}
        </div>
      )}

      {loading ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-xs font-semibold text-slate-500 dark:border-slate-800 dark:bg-slate-900">
          {isAr ? "جاري تحميل اختبارات تحديد المستوى..." : "Loading CEFR language tests..."}
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {tests.map((t) => (
            <div
              key={t.id}
              className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
            >
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="rounded-md bg-indigo-50 px-2.5 py-1 font-mono text-[11px] font-extrabold text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">
                    {t.code} • {t.language_code.toUpperCase()}
                  </span>
                  {t.best_cefr_level && (
                    <span className="rounded-full bg-emerald-600 px-3 py-0.5 text-xs font-black text-white">
                      CEFR {t.best_cefr_level} ({t.best_score_100?.toFixed(0)}%)
                    </span>
                  )}
                </div>

                <h3 className="mt-3 text-base font-extrabold text-slate-900 dark:text-white">
                  {isAr ? t.title_ar : t.title_en}
                </h3>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr ? t.description_ar || t.title_en : t.description_en || t.title_ar}
                </p>

                <div className="mt-3 flex flex-wrap gap-2 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                  <span className="rounded-lg bg-slate-100 px-2 py-1 dark:bg-slate-800">
                    ⏱ {t.duration_minutes} {isAr ? "دقيقة" : "min"}
                  </span>
                  <span className="rounded-lg bg-slate-100 px-2 py-1 dark:bg-slate-800">
                    📝 {t.question_count} {isAr ? "سؤالاً" : "items"}
                  </span>
                  {t.free_retakes && (
                    <span className="rounded-lg bg-teal-50 px-2 py-1 text-teal-700 dark:bg-teal-950/50 dark:text-teal-300">
                      ↻ {isAr ? "إعادة مجانية" : "Free Retakes"}
                    </span>
                  )}
                </div>

                {t.active_attempt && (
                  <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] font-bold text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
                    ⏸{" "}
                    {isAr
                      ? `لديك محاولة محفوظة (${t.active_attempt.answered_count} إجابات — ${formatTimer(t.active_attempt.elapsed_seconds)})`
                      : `Paused/Active attempt saved (${t.active_attempt.answered_count} answered — ${formatTimer(t.active_attempt.elapsed_seconds)})`}
                  </div>
                )}
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
                <button
                  type="button"
                  disabled={busyAction || !t.can_start_new}
                  onClick={() => handleStartOrResume(t.id)}
                  className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-indigo-700 disabled:opacity-50"
                >
                  {t.active_attempt
                    ? isAr
                      ? "متابعة الاختبار المحفوظ"
                      : "Resume Saved Attempt"
                    : t.completed_count > 0
                      ? isAr
                        ? "إعادة الاختبار لتحسين المستوى"
                        : "Retake to Improve Level"
                      : isAr
                        ? "بدء اختبار تحديد المستوى"
                        : "Start Placement Test"}
                </button>

                {t.best_credential && (
                  <>
                    <a
                      href={isAr ? t.best_credential.pdf_url_ar : t.best_credential.pdf_url_en}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-300"
                    >
                      📄 PDF
                    </a>
                    <a
                      href={t.best_credential.linkedin_add_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="rounded-xl bg-[#0A66C2] px-3 py-2 text-xs font-bold text-white hover:opacity-90"
                    >
                      in LinkedIn
                    </a>
                  </>
                )}
              </div>
            </div>
          ))}
          {tests.length === 0 && (
            <div className="col-span-full rounded-2xl border border-dashed border-slate-300 p-10 text-center text-xs text-slate-500 dark:border-slate-700">
              {isAr ? "لا توجد اختبارات CEFR منشورة حالياً." : "No published CEFR tests available right now."}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
