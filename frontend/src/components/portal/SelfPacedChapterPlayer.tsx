"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface RealWorldCase {
  title_ar?: string;
  title_en?: string;
  scenario_ar?: string;
  scenario_en?: string;
  takeaway_ar?: string;
  takeaway_en?: string;
}

interface PlayerTopic {
  id: string;
  chapter_id: string;
  topic_order: number;
  title_ar: string;
  title_en: string;
  body_markdown_ar: string;
  body_markdown_en: string;
  real_world_case_json?: RealWorldCase;
  has_audio_ar: boolean;
  has_audio_en: boolean;
  audio_stream_url_ar: string | null;
  audio_stream_url_en: string | null;
}

interface PlayerChapter {
  id: string;
  lms_course_id: string;
  chapter_order: number;
  title_ar: string;
  title_en: string;
  estimated_minutes: number;
  summary_ar?: string | null;
  summary_en?: string | null;
  process_steps_json?: string[];
  has_audio_ar: boolean;
  has_audio_en: boolean;
  audio_stream_url_ar: string | null;
  audio_stream_url_en: string | null;
  topics: PlayerTopic[];
}

interface PlayerLiveSession {
  id: string;
  title_ar: string;
  title_en: string;
  provider: string;
  status: string;
  join_url?: string | null;
  scheduled_start: string;
  is_live_now: boolean;
}

interface PlayerProgress {
  last_chapter_id: string | null;
  last_topic_id: string | null;
  completed_topic_ids: string[];
  audio_position_seconds: number;
  scroll_percent: number;
  progress_percent: number;
  quiz_attempts_count: number;
  quiz_passed: boolean;
  best_quiz_score: number | null;
  completed_at: string | null;
  updated_at: string | null;
}

interface PlayerStateResponse {
  course: {
    id: string;
    code: string;
    title_ar: string;
    title_en: string;
    delivery_mode: string;
    estimated_hours: number;
    mastery_pass_percent: number;
    self_paced_retakes_unlimited: boolean;
  };
  total_chapters: number;
  total_topics: number;
  chapters: PlayerChapter[];
  live_session: PlayerLiveSession | null;
  mastery_quiz: {
    configured: boolean;
    template_id: string | null;
    title_ar: string | null;
    title_en: string | null;
    question_count: number;
    pass_percent: number;
    retakes_unlimited: boolean;
    max_attempts: number | null;
    duration_minutes: number;
  };
  progress: PlayerProgress;
}

interface MasteryQuizDetail {
  configured: boolean;
  title_ar: string | null;
  title_en: string | null;
  instructions_ar?: string | null;
  instructions_en?: string | null;
  pass_percent: number;
  retakes_unlimited: boolean;
  max_attempts: number | null;
  attempts_used: number;
  can_attempt: boolean;
  quiz_passed: boolean;
  best_quiz_score: number | null;
  questions: Array<{
    id: string;
    sequence_order: number;
    marks: number;
    prompt_ar: string;
    prompt_en: string;
    options: Array<{ key: string; label_ar: string; label_en: string }>;
  }>;
}

interface IssuedCredentialBadge {
  id: string;
  verification_code: string;
  credential_kind: string;
  title_ar: string;
  title_en: string;
  pdf_url_ar: string;
  pdf_url_en: string;
  verify_url: string;
  linkedin_add_url: string;
}

interface UnlockedProgramBadge {
  program_id: string;
  program_code: string;
  program_type: string;
  title_ar: string;
  title_en: string;
  newly_unlocked: boolean;
  program_credential?: IssuedCredentialBadge | null;
  confirmation_letter?: IssuedCredentialBadge | null;
}

interface MasteryQuizResult {
  attempt_number: number;
  score_percent: number;
  pass_percent: number;
  passed: boolean;
  correct_count: number;
  total_questions: number;
  best_quiz_score: number | null;
  quiz_passed: boolean;
  retakes_unlimited: boolean;
  can_retake: boolean;
  completed_at: string | null;
  course_credential?: IssuedCredentialBadge | null;
  newly_issued_credentials?: IssuedCredentialBadge[];
  unlocked_programs?: UnlockedProgramBadge[];
  question_feedback: Array<{
    question_id: string;
    chosen_key: string | null;
    correct_key: string;
    is_correct: boolean;
    explanation_ar: string;
    explanation_en: string;
  }>;
}

const PLAYBACK_SPEEDS = [0.75, 1, 1.25, 1.5, 2] as const;

/** Safe, clean-room Markdown-to-JSX renderer (zero dangerouslySetInnerHTML). */
function renderSafeMarkdown(text: string): React.ReactNode {
  const lines = (text || "").replace(/\r\n/g, "\n").split("\n");
  const blocks: React.ReactNode[] = [];
  let listItems: string[] = [];

  const renderInlineBold = (line: string, keyPrefix: string) => {
    const parts = line.split(/(\*\*[^*]+\*\*)/g);
    return parts.map((part, idx) =>
      part.startsWith("**") && part.endsWith("**") ? (
        <strong key={`${keyPrefix}-b-${idx}`} className="font-extrabold">
          {part.slice(2, -2)}
        </strong>
      ) : (
        <React.Fragment key={`${keyPrefix}-t-${idx}`}>{part}</React.Fragment>
      ),
    );
  };

  const flushList = (key: number) => {
    if (listItems.length === 0) return;
    blocks.push(
      <ul key={`ul-${key}`} className="my-3 list-disc space-y-1.5 ps-5">
        {listItems.map((item, i) => (
          <li key={`li-${key}-${i}`}>{renderInlineBold(item, `li-${key}-${i}`)}</li>
        ))}
      </ul>,
    );
    listItems = [];
  };

  lines.forEach((rawLine, idx) => {
    const line = rawLine.trim();
    if (!line) {
      flushList(idx);
      return;
    }
    if (line.startsWith("### ")) {
      flushList(idx);
      blocks.push(
        <h4 key={`h4-${idx}`} className="mt-5 mb-2 text-base font-extrabold">
          {renderInlineBold(line.slice(4), `h4-${idx}`)}
        </h4>,
      );
      return;
    }
    if (line.startsWith("## ")) {
      flushList(idx);
      blocks.push(
        <h3 key={`h3-${idx}`} className="mt-6 mb-2 text-lg font-extrabold">
          {renderInlineBold(line.slice(3), `h3-${idx}`)}
        </h3>,
      );
      return;
    }
    if (line.startsWith("- ") || line.startsWith("* ") || /^\d+\.\s+/.test(line)) {
      listItems.push(line.replace(/^([-*]|\d+\.)\s+/, ""));
      return;
    }
    flushList(idx);
    blocks.push(
      <p key={`p-${idx}`} className="my-2.5 leading-relaxed">
        {renderInlineBold(line, `p-${idx}`)}
      </p>,
    );
  });
  flushList(lines.length);
  return blocks;
}

export default function SelfPacedChapterPlayer({
  courseId,
  onJoinLiveSession,
  onProgressUpdated,
}: {
  courseId: string;
  onJoinLiveSession?: (session: {
    id: string;
    title_en: string;
    title_ar: string;
    provider: string;
    join_url?: string | null;
    scheduled_start: string;
    status: string;
  }) => void;
  onProgressUpdated?: (progressPercent: number) => void;
}) {
  const { locale, isAr } = useLocale();
  const [state, setState] = useState<PlayerStateResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [activeChapterId, setActiveChapterId] = useState<string | null>(null);
  const [activeTopicId, setActiveTopicId] = useState<string | null>(null);
  const [completedTopicIds, setCompletedTopicIds] = useState<string[]>([]);
  const [progressPercent, setProgressPercent] = useState<number>(0);
  const [savedAudioSeconds, setSavedAudioSeconds] = useState<number>(0);
  const [savedTopicIdForAudio, setSavedTopicIdForAudio] = useState<string | null>(null);
  const [saveBadge, setSaveBadge] = useState<"idle" | "saving" | "saved">("idle");

  // Reading comfort & audio controls
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [fontSize, setFontSize] = useState<"sm" | "base" | "lg">("base");
  const [comfortTheme, setComfortTheme] = useState<"default" | "warm" | "dark">("default");
  const [audioLang, setAudioLang] = useState<"ar" | "en">(isAr ? "ar" : "en");
  const [playbackSpeed, setPlaybackSpeed] = useState<(typeof PLAYBACK_SPEEDS)[number]>(1);

  // Mastery Final Quiz view
  const [quizOpen, setQuizOpen] = useState(false);
  const [quizData, setQuizData] = useState<MasteryQuizDetail | null>(null);
  const [quizAnswers, setQuizAnswers] = useState<Record<string, string>>({});
  const [quizResult, setQuizResult] = useState<MasteryQuizResult | null>(null);
  const [quizBusy, setQuizBusy] = useState(false);

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const readerRef = useRef<HTMLDivElement | null>(null);
  const lastAudioSaveRef = useRef<number>(0);
  const scrollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const scrollPctRef = useRef<number>(0);

  const loadPlayerState = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await clientApiFetch<PlayerStateResponse>(
        `/api/v1/lms/courses/${courseId}/player-state`,
        { locale },
      );
      setState(res);
      const comp = Array.isArray(res.progress?.completed_topic_ids)
        ? res.progress.completed_topic_ids
        : [];
      setCompletedTopicIds(comp);
      setProgressPercent(res.progress?.progress_percent || 0);
      setSavedAudioSeconds(res.progress?.audio_position_seconds || 0);
      setSavedTopicIdForAudio(res.progress?.last_topic_id || null);

      // Resume exact saved chapter & topic, falling back to first available
      const allChapters = res.chapters || [];
      let chosenCh = allChapters.find((c) => c.id === res.progress?.last_chapter_id) || allChapters[0] || null;
      let chosenTp =
        chosenCh?.topics.find((t) => t.id === res.progress?.last_topic_id) ||
        chosenCh?.topics[0] ||
        null;
      if (!chosenTp && res.progress?.last_topic_id) {
        for (const ch of allChapters) {
          const hit = ch.topics.find((t) => t.id === res.progress.last_topic_id);
          if (hit) {
            chosenCh = ch;
            chosenTp = hit;
            break;
          }
        }
      }
      setActiveChapterId(chosenCh?.id || null);
      setActiveTopicId(chosenTp?.id || null);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load self-paced chapter player.");
    } finally {
      setLoading(false);
    }
  }, [courseId, locale]);

  useEffect(() => {
    loadPlayerState();
  }, [loadPlayerState]);

  const chapters = useMemo(() => state?.chapters || [], [state]);
  const currentChapter = useMemo(
    () => chapters.find((c) => c.id === activeChapterId) || chapters[0] || null,
    [chapters, activeChapterId],
  );
  const currentTopic = useMemo(
    () => currentChapter?.topics.find((t) => t.id === activeTopicId) || currentChapter?.topics[0] || null,
    [currentChapter, activeTopicId],
  );

  // Resolve active audio source (topic audio preferred, chapter audio fallback)
  const audioSources = useMemo(() => {
    const arUrl = currentTopic?.audio_stream_url_ar || currentChapter?.audio_stream_url_ar || null;
    const enUrl = currentTopic?.audio_stream_url_en || currentChapter?.audio_stream_url_en || null;
    return { arUrl, enUrl };
  }, [currentTopic, currentChapter]);

  const effectiveAudioLang: "ar" | "en" =
    audioLang === "ar"
      ? audioSources.arUrl
        ? "ar"
        : "en"
      : audioSources.enUrl
        ? "en"
        : "ar";
  const activeAudioUrl = effectiveAudioLang === "ar" ? audioSources.arUrl : audioSources.enUrl;

  useEffect(() => {
    if (audioRef.current) {
      audioRef.current.playbackRate = playbackSpeed;
    }
  }, [playbackSpeed, activeAudioUrl]);

  const persistPlayerState = useCallback(
    async (opts: {
      chapterId?: string | null;
      topicId?: string | null;
      completedIds?: string[];
      audioSeconds?: number;
      scrollPct?: number;
    }) => {
      if (!courseId) return;
      setSaveBadge("saving");
      try {
        const res = await clientApiFetch<PlayerProgress>(
          `/api/v1/lms/courses/${courseId}/player-state`,
          {
            method: "PUT",
            locale,
            body: JSON.stringify({
              last_chapter_id: opts.chapterId ?? currentChapter?.id ?? null,
              last_topic_id: opts.topicId ?? currentTopic?.id ?? null,
              completed_topic_ids: opts.completedIds ?? completedTopicIds,
              audio_position_seconds: Math.max(
                0,
                Math.floor(opts.audioSeconds ?? audioRef.current?.currentTime ?? 0),
              ),
              scroll_percent: Math.min(100, Math.max(0, Number(opts.scrollPct ?? scrollPctRef.current ?? 0))),
            }),
          },
        );
        setProgressPercent(res.progress_percent || 0);
        setSaveBadge("saved");
        onProgressUpdated?.(res.progress_percent || 0);
      } catch {
        setSaveBadge("idle");
      }
    },
    [courseId, locale, currentChapter, currentTopic, completedTopicIds, onProgressUpdated],
  );

  function handleSelectTopic(chId: string, tpId: string) {
    setQuizOpen(false);
    setActiveChapterId(chId);
    setActiveTopicId(tpId);
    scrollPctRef.current = 0;
    persistPlayerState({ chapterId: chId, topicId: tpId, audioSeconds: 0, scrollPct: 0 });
  }

  function handleAudioLoadedMetadata() {
    if (!audioRef.current) return;
    audioRef.current.playbackRate = playbackSpeed;
    if (
      currentTopic &&
      savedTopicIdForAudio === currentTopic.id &&
      savedAudioSeconds > 0 &&
      (!audioRef.current.duration || savedAudioSeconds < audioRef.current.duration - 1)
    ) {
      audioRef.current.currentTime = savedAudioSeconds;
      setSavedTopicIdForAudio(null);
    }
  }

  function handleAudioTimeUpdate() {
    if (!audioRef.current) return;
    const now = Date.now();
    if (now - lastAudioSaveRef.current >= 5000) {
      lastAudioSaveRef.current = now;
      persistPlayerState({ audioSeconds: Math.floor(audioRef.current.currentTime) });
    }
  }

  function handleAudioPause() {
    if (!audioRef.current) return;
    persistPlayerState({ audioSeconds: Math.floor(audioRef.current.currentTime) });
  }

  function handleReaderScroll() {
    const el = readerRef.current;
    if (!el) return;
    const maxScroll = el.scrollHeight - el.clientHeight;
    const pct = maxScroll > 0 ? Math.round((el.scrollTop / maxScroll) * 100) : 100;
    scrollPctRef.current = pct;
    if (scrollTimerRef.current) clearTimeout(scrollTimerRef.current);
    scrollTimerRef.current = setTimeout(() => {
      persistPlayerState({ scrollPct: pct });
    }, 1500);
  }

  async function markCompleteAndContinue() {
    if (!currentChapter || !currentTopic) return;
    const nextCompleted = completedTopicIds.includes(currentTopic.id)
      ? completedTopicIds
      : [...completedTopicIds, currentTopic.id];
    setCompletedTopicIds(nextCompleted);

    // Find next topic or chapter
    const chIdx = chapters.findIndex((c) => c.id === currentChapter.id);
    const tpIdx = currentChapter.topics.findIndex((t) => t.id === currentTopic.id);
    let nextChId = currentChapter.id;
    let nextTpId = currentTopic.id;
    let reachedEnd = false;

    if (tpIdx + 1 < currentChapter.topics.length) {
      nextTpId = currentChapter.topics[tpIdx + 1].id;
    } else if (chIdx + 1 < chapters.length && chapters[chIdx + 1].topics.length > 0) {
      nextChId = chapters[chIdx + 1].id;
      nextTpId = chapters[chIdx + 1].topics[0].id;
    } else {
      reachedEnd = true;
    }

    await persistPlayerState({
      chapterId: nextChId,
      topicId: nextTpId,
      completedIds: nextCompleted,
      audioSeconds: Math.floor(audioRef.current?.currentTime || 0),
      scrollPct: 100,
    });

    if (!reachedEnd) {
      setActiveChapterId(nextChId);
      setActiveTopicId(nextTpId);
    } else if (state?.mastery_quiz?.configured) {
      await openMasteryQuiz();
    }
  }

  async function openMasteryQuiz() {
    setQuizOpen(true);
    setQuizResult(null);
    setQuizBusy(true);
    setError(null);
    try {
      const q = await clientApiFetch<MasteryQuizDetail>(
        `/api/v1/lms/courses/${courseId}/mastery-quiz`,
        { locale },
      );
      setQuizData(q);
      setQuizAnswers({});
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load Mastery Final Quiz.");
    } finally {
      setQuizBusy(false);
    }
  }

  async function handleSubmitMasteryQuiz(e: React.FormEvent) {
    e.preventDefault();
    if (!quizData) return;
    setQuizBusy(true);
    setError(null);
    try {
      const res = await clientApiFetch<MasteryQuizResult>(
        `/api/v1/lms/courses/${courseId}/mastery-quiz/submit`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({ answers: quizAnswers }),
        },
      );
      setQuizResult(res);
      setState((prev) =>
        prev
          ? {
              ...prev,
              progress: {
                ...prev.progress,
                quiz_attempts_count: res.attempt_number,
                quiz_passed: res.quiz_passed,
                best_quiz_score: res.best_quiz_score,
                completed_at: res.completed_at,
              },
            }
          : prev,
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to submit Mastery Final Quiz.");
    } finally {
      setQuizBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
        {isAr ? "جاري استعادة آخر موضع للقراءة والاستماع..." : "Restoring your exact reading & audio position..."}
      </div>
    );
  }

  if (!state || chapters.length === 0) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
        {isAr
          ? "لم تُضف فصول تعلم ذاتي لهذا المقرر بعد."
          : "No self-paced chapters have been published for this course yet."}
      </div>
    );
  }

  const surfaceClass =
    comfortTheme === "dark"
      ? "bg-slate-950 text-slate-100 border-slate-800"
      : comfortTheme === "warm"
        ? "bg-amber-50/70 text-slate-900 border-amber-200"
        : "bg-white text-slate-900 border-slate-200 dark:bg-slate-900 dark:text-slate-100 dark:border-white/10";

  const textSizeClass = fontSize === "lg" ? "text-base" : fontSize === "sm" ? "text-xs" : "text-sm";
  const rwCase = currentTopic?.real_world_case_json;
  const hasRealWorldCase = Boolean(
    rwCase && (rwCase.title_ar || rwCase.title_en || rwCase.scenario_ar || rwCase.scenario_en),
  );

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="space-y-4">
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
          {error}
        </div>
      )}

      {/* Hybrid Live Virtual Classroom Banner alongside Self-Paced Chapters */}
      {state.live_session && (
        <div
          className={`flex flex-wrap items-center justify-between gap-3 rounded-2xl border px-4 py-3 text-xs ${
            state.live_session.is_live_now
              ? "border-rose-400 bg-rose-50 dark:border-rose-500/50 dark:bg-rose-950/40"
              : "border-indigo-200 bg-indigo-50/70 dark:border-indigo-500/30 dark:bg-indigo-950/30"
          }`}
        >
          <div>
            <div className="flex items-center gap-2 font-extrabold">
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] text-white ${
                  state.live_session.is_live_now ? "bg-rose-600" : "bg-indigo-600"
                }`}
              >
                {state.live_session.is_live_now
                  ? isAr
                    ? "● بث مباشر الآن"
                    : "● LIVE NOW"
                  : isAr
                    ? "محاضرة مباشرة مجدولة"
                    : "UPCOMING LIVE CLASS"}
              </span>
              <span className="text-slate-900 dark:text-white">
                {isAr ? state.live_session.title_ar : state.live_session.title_en}
              </span>
            </div>
            <div className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-300">
              {new Date(state.live_session.scheduled_start).toLocaleString()} · {state.live_session.provider}
            </div>
          </div>
          {onJoinLiveSession ? (
            <button
              type="button"
              onClick={() => onJoinLiveSession(state.live_session!)}
              className="rounded-xl bg-rose-600 px-4 py-2 font-bold text-white shadow-xs hover:bg-rose-500"
            >
              {isAr ? "● انضمام للمحاضرة المباشرة الآن" : "● Join Live Stream Classroom"}
            </button>
          ) : (
            state.live_session.join_url && (
              <a
                href={state.live_session.join_url}
                target="_blank"
                rel="noreferrer"
                className="rounded-xl bg-rose-600 px-4 py-2 font-bold text-white hover:bg-rose-500"
              >
                {isAr ? "● انضمام للمحاضرة المباشرة الآن" : "● Join Live Stream Classroom"}
              </a>
            )
          )}
        </div>
      )}

      {/* Top Reading Comfort & Progress Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 text-xs dark:border-white/10 dark:bg-slate-900">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => setSidebarOpen((v) => !v)}
            className="rounded-lg border border-slate-200 px-2.5 py-1.5 font-bold hover:bg-slate-50 dark:border-white/10 dark:hover:bg-slate-800"
          >
            {sidebarOpen ? (isAr ? "إخفاء الفهرس" : "Hide Outline") : isAr ? "إظهار الفهرس" : "Show Outline"}
          </button>
          <div>
            <div className="font-extrabold text-slate-900 dark:text-white">
              {isAr ? state.course.title_ar : state.course.title_en}
            </div>
            <div className="text-[11px] text-slate-500">
              {completedTopicIds.length} / {state.total_topics}{" "}
              {isAr ? "محاور مكتملة" : "topics completed"} ({Math.round(progressPercent)}%)
              {saveBadge === "saving" && (
                <span className="ms-2 text-indigo-600">
                  {isAr ? "⏳ جاري الحفظ..." : "⏳ Saving..."}
                </span>
              )}
              {saveBadge === "saved" && (
                <span className="ms-2 text-emerald-600">
                  {isAr ? "☁ تم الحفظ السحابي" : "☁ Cloud auto-saved"}
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Reading Comfort Controls */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg border border-slate-200 p-0.5 dark:border-white/10">
            {(["sm", "base", "lg"] as const).map((sz, i) => (
              <button
                key={sz}
                type="button"
                onClick={() => setFontSize(sz)}
                className={`rounded px-2 py-1 font-bold ${
                  fontSize === sz ? "bg-indigo-600 text-white" : "text-slate-600 dark:text-slate-300"
                }`}
              >
                {i === 0 ? "A-" : i === 1 ? "A" : "A+"}
              </button>
            ))}
          </div>
          <div className="flex rounded-lg border border-slate-200 p-0.5 dark:border-white/10">
            {(
              [
                { id: "default", label: isAr ? "قياسي" : "Light" },
                { id: "warm", label: isAr ? "دافئ" : "Sepia" },
                { id: "dark", label: isAr ? "ليلي" : "Focus Dark" },
              ] as const
            ).map((th) => (
              <button
                key={th.id}
                type="button"
                onClick={() => setComfortTheme(th.id)}
                className={`rounded px-2 py-1 font-bold ${
                  comfortTheme === th.id ? "bg-indigo-600 text-white" : "text-slate-600 dark:text-slate-300"
                }`}
              >
                {th.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Main Split Reader Layout */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Collapsible Chapter & Topic Sidebar */}
        {sidebarOpen && (
          <aside className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900 lg:col-span-4">
            <div>
              <div className="flex items-center justify-between text-[11px] font-bold">
                <span>{isAr ? "تقدمك في المقرر" : "Course Mastery Progress"}</span>
                <span className="font-mono text-emerald-600">{Math.round(progressPercent)}%</span>
              </div>
              <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                <div
                  className="h-full bg-emerald-500 transition-all"
                  style={{ width: `${Math.min(100, Math.round(progressPercent))}%` }}
                />
              </div>
            </div>

            <div className="space-y-2.5">
              {chapters.map((ch) => {
                const isChActive = !quizOpen && currentChapter?.id === ch.id;
                const doneInCh = ch.topics.filter((t) => completedTopicIds.includes(t.id)).length;
                return (
                  <div
                    key={ch.id}
                    className={`rounded-xl border p-3 transition ${
                      isChActive
                        ? "border-indigo-400 bg-indigo-50/40 dark:border-indigo-500/50 dark:bg-indigo-950/20"
                        : "border-slate-200 dark:border-white/10"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        if (ch.topics[0]) handleSelectTopic(ch.id, ch.topics[0].id);
                      }}
                      className="flex w-full items-start justify-between gap-2 text-start"
                    >
                      <span className="font-extrabold text-slate-900 dark:text-white">
                        {isAr ? `الفصل ${ch.chapter_order}: ${ch.title_ar}` : `Ch ${ch.chapter_order}: ${ch.title_en}`}
                      </span>
                      <span className="shrink-0 font-mono text-[10px] text-slate-500">
                        {doneInCh}/{ch.topics.length} · {ch.estimated_minutes}m
                      </span>
                    </button>
                    <ul className="mt-2 space-y-1 border-t border-slate-100 pt-2 dark:border-white/10">
                      {ch.topics.map((tp) => {
                        const done = completedTopicIds.includes(tp.id);
                        const active = !quizOpen && currentTopic?.id === tp.id;
                        return (
                          <li key={tp.id}>
                            <button
                              type="button"
                              onClick={() => handleSelectTopic(ch.id, tp.id)}
                              className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-start transition ${
                                active
                                  ? "bg-indigo-600 font-bold text-white"
                                  : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                              }`}
                            >
                              <span className="truncate">
                                {(tp.has_audio_ar || tp.has_audio_en) ? "🎧 " : ""}
                                {isAr ? tp.title_ar : tp.title_en}
                              </span>
                              {done && (
                                <span className={active ? "text-emerald-200 font-bold" : "text-emerald-600 font-bold"}>
                                  ✓
                                </span>
                              )}
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                );
              })}
            </div>

            {/* Mastery Final Quiz CTA Card */}
            {state.mastery_quiz.configured && (
              <button
                type="button"
                onClick={openMasteryQuiz}
                className={`w-full rounded-xl border p-3.5 text-start transition ${
                  quizOpen
                    ? "border-emerald-500 bg-emerald-600 text-white"
                    : state.progress.quiz_passed
                      ? "border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-500/40 dark:bg-emerald-950/30 dark:text-emerald-200"
                      : "border-indigo-300 bg-indigo-50 text-indigo-900 hover:bg-indigo-100 dark:border-indigo-500/40 dark:bg-indigo-950/30 dark:text-indigo-200"
                }`}
              >
                <div className="flex items-center justify-between font-extrabold">
                  <span>{isAr ? "🎓 اختبار الإتقان النهائي" : "🎓 Mastery Final Quiz"}</span>
                  {state.progress.quiz_passed && (
                    <span className="rounded-full bg-emerald-600 px-2 py-0.5 text-[10px] text-white">
                      ✓ {state.progress.best_quiz_score ?? 100}%
                    </span>
                  )}
                </div>
                <div className="mt-1 text-[11px] opacity-85">
                  {state.mastery_quiz.question_count} {isAr ? "أسئلة" : "questions"} ·{" "}
                  {isAr ? `النجاح ${state.mastery_quiz.pass_percent}%` : `Pass ${state.mastery_quiz.pass_percent}%`} ·{" "}
                  {state.mastery_quiz.retakes_unlimited
                    ? isAr
                      ? "إعادة مجانية بلا حدود"
                      : "Unlimited free retakes"
                    : `${state.progress.quiz_attempts_count}/${state.mastery_quiz.max_attempts ?? 3}`}
                </div>
              </button>
            )}
          </aside>
        )}

        {/* Distraction-Free Reading & Audio Stage OR Mastery Quiz */}
        <section
          ref={readerRef}
          onScroll={handleReaderScroll}
          className={`flex flex-col justify-between rounded-2xl border p-6 ${surfaceClass} ${
            sidebarOpen ? "lg:col-span-8" : "lg:col-span-12"
          }`}
        >
          {quizOpen ? (
            /* MASTERY FINAL QUIZ INLINE VIEW */
            <div className="space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/70 pb-3 dark:border-white/10">
                <div>
                  <h3 className="text-base font-extrabold">
                    {isAr
                      ? quizData?.title_ar || "اختبار الإتقان النهائي"
                      : quizData?.title_en || "Mastery Final Quiz"}
                  </h3>
                  <p className="text-xs opacity-75">
                    {isAr
                      ? `درجة الاجتياز المطلوبة: ${quizData?.pass_percent ?? 70}% • ${
                          quizData?.retakes_unlimited
                            ? "إعادة مجانية غير محدودة"
                            : `المحاولات المستخدمة: ${quizData?.attempts_used ?? 0} / ${quizData?.max_attempts ?? 3}`
                        }`
                      : `Pass threshold: ${quizData?.pass_percent ?? 70}% • ${
                          quizData?.retakes_unlimited
                            ? "Unlimited free retakes"
                            : `Attempts: ${quizData?.attempts_used ?? 0} / ${quizData?.max_attempts ?? 3}`
                        }`}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setQuizOpen(false)}
                  className="rounded-xl border px-3 py-1.5 text-xs font-bold dark:border-white/15"
                >
                  {isAr ? "العودة للقراءة" : "Back to Reading"}
                </button>
              </div>

              {quizBusy && !quizData ? (
                <div className="py-10 text-center text-xs opacity-70">
                  {isAr ? "جاري تحميل أسئلة الاختبار..." : "Loading quiz questions..."}
                </div>
              ) : quizResult ? (
                /* Instant Score & Feedback Banner */
                <div className="space-y-4">
                  <div
                    className={`rounded-2xl border p-5 ${
                      quizResult.passed
                        ? "border-emerald-400 bg-emerald-50 text-emerald-950 dark:border-emerald-500/50 dark:bg-emerald-950/40 dark:text-emerald-100"
                        : "border-amber-400 bg-amber-50 text-amber-950 dark:border-amber-500/50 dark:bg-amber-950/30 dark:text-amber-100"
                    }`}
                  >
                    <div className="text-lg font-extrabold">
                      {quizResult.passed
                        ? isAr
                          ? `🎉 تهانينا! اجتزت اختبار الإتقان بنسبة ${quizResult.score_percent}%`
                          : `🎉 Mastery Achieved! You scored ${quizResult.score_percent}%`
                        : isAr
                          ? `حصلت على ${quizResult.score_percent}% — المطلوب ${quizResult.pass_percent}% للاجتياز`
                          : `You scored ${quizResult.score_percent}% — ${quizResult.pass_percent}% needed to pass`}
                    </div>
                    <p className="mt-1 text-xs opacity-85">
                      {isAr
                        ? `أجبت إجابة صحيحة على ${quizResult.correct_count} من أصل ${quizResult.total_questions} أسئلة • أعلى نتيجة محفوظة: ${quizResult.best_quiz_score ?? quizResult.score_percent}%`
                        : `${quizResult.correct_count} of ${quizResult.total_questions} correct • Best recorded score: ${quizResult.best_quiz_score ?? quizResult.score_percent}%`}
                    </p>
                    <div className="mt-4 flex flex-wrap gap-2">
                      {quizResult.can_retake && (
                        <button
                          type="button"
                          onClick={() => {
                            setQuizResult(null);
                            setQuizAnswers({});
                          }}
                          className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:bg-indigo-500"
                        >
                          {isAr ? "↻ إعادة المحاولة مجاناً الآن" : "↻ Free Retake Now"}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => setQuizOpen(false)}
                        className="rounded-xl border bg-white/80 px-4 py-2 text-xs font-bold text-slate-900"
                      >
                        {isAr ? "العودة للفصول" : "Return to Chapters"}
                      </button>
                    </div>

                    {/* Phase U3: Newly Issued Course Certificate Banner */}
                    {quizResult.passed && quizResult.course_credential && (
                      <div className="mt-4 rounded-xl border border-emerald-300 bg-white/90 p-3.5 text-slate-900 space-y-2 dark:border-emerald-500/40 dark:bg-slate-900/80 dark:text-white">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="text-xs font-extrabold text-emerald-800 dark:text-emerald-300">
                            🏅 {isAr ? "تم إصدار شهادة المقرر الموثّقة فوراً!" : "Verifiable Course Certificate Issued!"}
                          </div>
                          <span dir="ltr" className="rounded-md bg-emerald-100 px-2 py-0.5 font-mono text-[11px] font-extrabold text-emerald-900 dark:bg-emerald-950 dark:text-emerald-300">
                            {quizResult.course_credential.verification_code}
                          </span>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <a
                            href={isAr ? quizResult.course_credential.pdf_url_ar : quizResult.course_credential.pdf_url_en}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded-lg bg-emerald-600 px-3 py-1.5 text-[11px] font-extrabold text-white hover:bg-emerald-500"
                          >
                            📄 {isAr ? "تحميل الشهادة PDF" : "Download PDF"}
                          </a>
                          <a
                            href={quizResult.course_credential.linkedin_add_url}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded-lg bg-[#0A66C2] px-3 py-1.5 text-[11px] font-extrabold text-white hover:opacity-90"
                          >
                            in · {isAr ? "إضافة إلى LinkedIn" : "Add to LinkedIn"}
                          </a>
                          <a
                            href={`/verify?code=${encodeURIComponent(quizResult.course_credential.verification_code)}`}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[11px] font-bold text-slate-800 dark:border-white/20 dark:bg-slate-800 dark:text-slate-200"
                          >
                            🔍 {isAr ? "رابط التحقق العام" : "Public Verify"}
                          </a>
                        </div>
                      </div>
                    )}

                    {/* Phase U3: Instant Stackable Program / Mini-MBA + Confirmation Letter Unlock Celebration */}
                    {quizResult.passed &&
                      Array.isArray(quizResult.unlocked_programs) &&
                      quizResult.unlocked_programs.length > 0 && (
                        <div className="mt-3 space-y-2.5">
                          {quizResult.unlocked_programs.map((prog) => (
                            <div
                              key={prog.program_id}
                              className="rounded-xl border-2 border-amber-400 bg-gradient-to-r from-amber-50 via-yellow-50 to-amber-100 p-4 text-amber-950 space-y-2 dark:border-amber-500 dark:from-amber-950/60 dark:via-slate-900 dark:to-amber-950/40 dark:text-amber-100"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="text-sm font-extrabold">
                                  🏆{" "}
                                  {isAr
                                    ? `مبروك! أتممت البرنامج التراكمي: ${prog.title_ar}`
                                    : `Unlocked Stackable Program: ${prog.title_en}`}
                                </div>
                                {prog.program_credential && (
                                  <span dir="ltr" className="rounded-md bg-amber-200/90 px-2 py-0.5 font-mono text-[11px] font-extrabold text-amber-950 dark:bg-amber-900 dark:text-amber-100">
                                    {prog.program_credential.verification_code}
                                  </span>
                                )}
                              </div>
                              <p className="text-[11px] opacity-85">
                                {isAr
                                  ? "تم إصدار شهادة البرنامج التراكمي وخطاب التأكيد الرسمي الموقّع بكشف درجاتك تلقائياً!"
                                  : "Your Program/Master Certificate and Signed Letter of Confirmation with full course score breakdown are now issued!"}
                              </p>
                              <div className="flex flex-wrap gap-2">
                                {prog.program_credential && (
                                  <>
                                    <a
                                      href={isAr ? prog.program_credential.pdf_url_ar : prog.program_credential.pdf_url_en}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="rounded-lg bg-amber-600 px-3 py-1.5 text-[11px] font-extrabold text-white hover:bg-amber-500"
                                    >
                                      🏆 {isAr ? "تحميل شهادة البرنامج PDF" : "Download Program Cert PDF"}
                                    </a>
                                    <a
                                      href={prog.program_credential.linkedin_add_url}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="rounded-lg bg-[#0A66C2] px-3 py-1.5 text-[11px] font-extrabold text-white hover:opacity-90"
                                    >
                                      in · LinkedIn
                                    </a>
                                  </>
                                )}
                                {prog.confirmation_letter && (
                                  <a
                                    href={isAr ? prog.confirmation_letter.pdf_url_ar : prog.confirmation_letter.pdf_url_en}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="rounded-lg bg-emerald-700 px-3 py-1.5 text-[11px] font-extrabold text-white hover:bg-emerald-600"
                                  >
                                    📜 {isAr ? "تحميل خطاب التأكيد الموقّع PDF" : "Signed Confirmation Letter PDF"}
                                  </a>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                  </div>

                  {/* Per-question review */}
                  <div className="space-y-2.5 text-xs">
                    {quizData?.questions.map((q, idx) => {
                      const fb = quizResult.question_feedback.find((f) => f.question_id === q.id);
                      return (
                        <div
                          key={q.id}
                          className={`rounded-xl border p-3.5 ${
                            fb?.is_correct
                              ? "border-emerald-300 bg-emerald-50/50 dark:border-emerald-500/30 dark:bg-emerald-950/20"
                              : "border-rose-300 bg-rose-50/50 dark:border-rose-500/30 dark:bg-rose-950/20"
                          }`}
                        >
                          <div className="font-bold">
                            {idx + 1}. {isAr ? q.prompt_ar : q.prompt_en}
                          </div>
                          <div className="mt-1 text-[11px]">
                            {fb?.is_correct
                              ? isAr
                                ? "✓ إجابة صحيحة"
                                : "✓ Correct"
                              : isAr
                                ? `✗ اختيارك: ${fb?.chosen_key || "—"} | الإجابة الصحيحة: ${fb?.correct_key}`
                                : `✗ Your answer: ${fb?.chosen_key || "—"} | Correct: ${fb?.correct_key}`}
                          </div>
                          {(fb?.explanation_ar || fb?.explanation_en) && (
                            <p className="mt-1 text-[11px] opacity-80">
                              {isAr ? fb.explanation_ar || fb.explanation_en : fb.explanation_en || fb.explanation_ar}
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              ) : quizData && quizData.can_attempt ? (
                /* Active Quiz Form */
                <form onSubmit={handleSubmitMasteryQuiz} className="space-y-4 text-xs">
                  {quizData.questions.map((q, idx) => (
                    <div
                      key={q.id}
                      className="rounded-xl border border-slate-200/80 p-4 space-y-2.5 dark:border-white/10"
                    >
                      <div className="text-sm font-extrabold">
                        {idx + 1}. {isAr ? q.prompt_ar : q.prompt_en}
                      </div>
                      <div className="grid gap-2">
                        {q.options.map((opt) => {
                          const selected = quizAnswers[q.id] === opt.key;
                          return (
                            <label
                              key={opt.key}
                              className={`flex cursor-pointer items-center gap-2.5 rounded-xl border px-3 py-2.5 transition ${
                                selected
                                  ? "border-indigo-500 bg-indigo-50 font-bold text-indigo-950 dark:bg-indigo-500/20 dark:text-white"
                                  : "border-slate-200 hover:bg-slate-50 dark:border-white/10 dark:hover:bg-slate-800/60"
                              }`}
                            >
                              <input
                                type="radio"
                                name={`q-${q.id}`}
                                value={opt.key}
                                checked={selected}
                                onChange={() => setQuizAnswers((p) => ({ ...p, [q.id]: opt.key }))}
                              />
                              <span className="font-mono font-bold text-indigo-600 dark:text-indigo-300">
                                {opt.key}.
                              </span>
                              <span>{isAr ? opt.label_ar : opt.label_en}</span>
                            </label>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                  <button
                    type="submit"
                    disabled={quizBusy}
                    className="rounded-xl bg-emerald-600 px-6 py-2.5 text-sm font-extrabold text-white hover:bg-emerald-500 disabled:opacity-60"
                  >
                    {quizBusy
                      ? isAr
                        ? "جاري التصحيح..."
                        : "Grading..."
                      : isAr
                        ? "تسليم الإجابات وعرض النتيجة فوراً"
                        : "Submit Quiz & View Instant Score"}
                  </button>
                </form>
              ) : (
                <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-xs text-amber-900">
                  {isAr
                    ? "تم استنفاد جميع المحاولات المسموحة لهذا الاختبار."
                    : "Maximum allowed attempts for this mastery quiz have been reached."}
                </div>
              )}
            </div>
          ) : currentChapter && currentTopic ? (
            /* DISTRACTION-FREE CHAPTER & TOPIC READING + AUDIO VIEW */
            <>
              <div>
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-extrabold uppercase tracking-wide text-indigo-600 dark:text-indigo-400">
                    {isAr
                      ? `الفصل ${currentChapter.chapter_order} من ${chapters.length} • المحور ${currentTopic.topic_order}`
                      : `Chapter ${currentChapter.chapter_order} of ${chapters.length} • Topic ${currentTopic.topic_order}`}
                  </span>
                  <span className="font-mono text-[11px] opacity-65">
                    ⏱ {currentChapter.estimated_minutes} {isAr ? "دقيقة" : "min"}
                  </span>
                </div>

                <h2 className="text-xl font-extrabold leading-snug">
                  {isAr ? currentTopic.title_ar : currentTopic.title_en}
                </h2>

                {/* Top Read-or-Listen Synchronized Audio Bar */}
                {activeAudioUrl && (
                  <div className="mt-4 rounded-2xl border border-indigo-400/40 bg-indigo-50/70 p-3.5 space-y-2.5 dark:bg-indigo-950/30">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="font-extrabold text-indigo-800 dark:text-indigo-200">
                        {isAr ? "🎧 اقرأ أو استمع للمحور صوتياً" : "🎧 Read or Listen — Audio Narration"}
                      </span>
                      <div className="flex flex-wrap items-center gap-2">
                        {audioSources.arUrl && audioSources.enUrl && (
                          <div className="flex rounded-lg border border-indigo-200 bg-white/80 p-0.5 dark:border-indigo-500/30 dark:bg-slate-900">
                            <button
                              type="button"
                              onClick={() => setAudioLang("ar")}
                              className={`rounded px-2 py-0.5 text-[11px] font-bold ${
                                effectiveAudioLang === "ar" ? "bg-indigo-600 text-white" : "text-slate-600 dark:text-slate-300"
                              }`}
                            >
                              العربية
                            </button>
                            <button
                              type="button"
                              onClick={() => setAudioLang("en")}
                              className={`rounded px-2 py-0.5 text-[11px] font-bold ${
                                effectiveAudioLang === "en" ? "bg-indigo-600 text-white" : "text-slate-600 dark:text-slate-300"
                              }`}
                            >
                              EN
                            </button>
                          </div>
                        )}
                        <div className="flex items-center gap-1 rounded-lg border border-indigo-200 bg-white/80 p-0.5 dark:border-indigo-500/30 dark:bg-slate-900">
                          {PLAYBACK_SPEEDS.map((spd) => (
                            <button
                              key={spd}
                              type="button"
                              onClick={() => setPlaybackSpeed(spd)}
                              className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                                playbackSpeed === spd
                                  ? "bg-indigo-600 text-white"
                                  : "text-slate-600 dark:text-slate-300"
                              }`}
                            >
                              {spd}x
                            </button>
                          ))}
                        </div>
                      </div>
                    </div>
                    <audio
                      ref={audioRef}
                      key={`${currentTopic.id}-${effectiveAudioLang}`}
                      controls
                      preload="metadata"
                      src={activeAudioUrl}
                      onLoadedMetadata={handleAudioLoadedMetadata}
                      onTimeUpdate={handleAudioTimeUpdate}
                      onPause={handleAudioPause}
                      className="h-9 w-full"
                    />
                  </div>
                )}

                {/* Visual Process-Loop Mental Model Diagram Pills */}
                {currentChapter.process_steps_json && currentChapter.process_steps_json.length > 0 && (
                  <div className="mt-4 flex flex-wrap items-center gap-2 rounded-2xl border border-amber-300/40 bg-amber-50/60 p-3 dark:border-amber-500/30 dark:bg-amber-950/20">
                    <span className="text-[11px] font-extrabold text-amber-800 dark:text-amber-300">
                      {isAr ? "النموذج الذهني:" : "Process Loop:"}
                    </span>
                    {currentChapter.process_steps_json.map((step, idx) => (
                      <React.Fragment key={`${currentChapter.id}-pill-${idx}`}>
                        <span className="rounded-lg bg-white px-3 py-1 text-xs font-extrabold text-amber-900 shadow-2xs dark:bg-slate-900 dark:text-amber-300">
                          {step}
                        </span>
                        {idx + 1 < (currentChapter.process_steps_json?.length || 0) && (
                          <span className="font-bold text-amber-600">{isAr ? "←" : "→"}</span>
                        )}
                      </React.Fragment>
                    ))}
                  </div>
                )}

                {/* Main Reading Canvas */}
                <article className={`mt-5 max-w-none ${textSizeClass}`}>
                  {renderSafeMarkdown(
                    isAr
                      ? currentTopic.body_markdown_ar || currentTopic.body_markdown_en
                      : currentTopic.body_markdown_en || currentTopic.body_markdown_ar,
                  )}
                </article>

                {/* Real-World Case Callout Card */}
                {hasRealWorldCase && rwCase && (
                  <div className="mt-6 rounded-2xl border border-amber-300/60 bg-amber-50/70 p-4 space-y-2 dark:border-amber-500/30 dark:bg-amber-950/20">
                    <div className="text-xs font-extrabold text-amber-900 dark:text-amber-300">
                      💼 {isAr ? rwCase.title_ar || rwCase.title_en || "دراسة حالة عملية" : rwCase.title_en || rwCase.title_ar || "Real-World Case"}
                    </div>
                    {(rwCase.scenario_ar || rwCase.scenario_en) && (
                      <p className="text-xs leading-relaxed opacity-90">
                        {isAr ? rwCase.scenario_ar || rwCase.scenario_en : rwCase.scenario_en || rwCase.scenario_ar}
                      </p>
                    )}
                    {(rwCase.takeaway_ar || rwCase.takeaway_en) && (
                      <div className="rounded-xl bg-white/80 p-2.5 text-xs font-bold text-emerald-900 dark:bg-slate-900/70 dark:text-emerald-300">
                        💡 {isAr ? rwCase.takeaway_ar || rwCase.takeaway_en : rwCase.takeaway_en || rwCase.takeaway_ar}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Bottom Completion & Auto-Save Footer */}
              <div className="mt-8 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200/70 pt-4 text-xs dark:border-white/10">
                <span className="opacity-70">
                  {isAr
                    ? "يتم حفظ موضع القراءة والاستماع تلقائياً على السحابة للاستئناف من أي جهاز."
                    : "Reading & audio timestamps auto-save to the cloud for instant cross-device resume."}
                </span>
                <button
                  type="button"
                  onClick={markCompleteAndContinue}
                  className="rounded-xl bg-emerald-600 px-5 py-2.5 font-extrabold text-white shadow-xs hover:bg-emerald-500"
                >
                  {completedTopicIds.includes(currentTopic.id)
                    ? isAr
                      ? "✓ مكتمل — الانتقال للتالي ←"
                      : "✓ Completed — Continue →"
                    : isAr
                      ? "إكمال المحور والانتقال للتالي ←"
                      : "Complete & Continue →"}
                </button>
              </div>
            </>
          ) : null}
        </section>
      </div>
    </div>
  );
}
