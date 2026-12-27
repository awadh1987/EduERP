"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { CrudEmptyState, CrudModal } from "@/components/shared/CrudPrimitives";

interface CourseOption {
  id: string;
  code: string;
  title_en: string;
  title_ar: string;
  delivery_mode?: string;
  estimated_hours?: number;
  mastery_pass_percent?: number;
  self_paced_retakes_unlimited?: boolean;
}

interface RealWorldCase {
  title_ar?: string;
  title_en?: string;
  scenario_ar?: string;
  scenario_en?: string;
  takeaway_ar?: string;
  takeaway_en?: string;
}

interface SelfPacedTopicItem {
  id: string;
  chapter_id: string;
  topic_order: number;
  title_ar: string;
  title_en: string;
  body_markdown_ar: string;
  body_markdown_en: string;
  real_world_case_json: RealWorldCase;
  has_audio_ar: boolean;
  has_audio_en: boolean;
  audio_stream_url_ar: string | null;
  audio_stream_url_en: string | null;
}

interface SelfPacedChapterItem {
  id: string;
  lms_course_id: string;
  chapter_order: number;
  title_ar: string;
  title_en: string;
  estimated_minutes: number;
  summary_ar?: string | null;
  summary_en?: string | null;
  process_steps_json: string[];
  is_published: boolean;
  has_audio_ar: boolean;
  has_audio_en: boolean;
  audio_stream_url_ar: string | null;
  audio_stream_url_en: string | null;
  topics: SelfPacedTopicItem[];
}

interface MasteryQuestionDraft {
  prompt_ar: string;
  prompt_en: string;
  options: Array<{ key: string; label_ar: string; label_en: string }>;
  correct_key: string;
  marks: number;
  explanation_ar: string;
  explanation_en: string;
}

interface MasteryQuizAdminData {
  configured: boolean;
  template_id: string | null;
  title_ar: string | null;
  title_en: string | null;
  instructions_ar?: string | null;
  instructions_en?: string | null;
  pass_percent: number;
  retakes_unlimited: boolean;
  max_attempts: number | null;
  duration_minutes?: number;
  questions: Array<{
    id: string;
    prompt_ar: string;
    prompt_en: string;
    options: Array<{ key: string; label_ar: string; label_en: string }>;
    correct_key?: string;
    marks: number;
    explanation_ar?: string;
    explanation_en?: string;
  }>;
}

function createBlankQuestion(): MasteryQuestionDraft {
  return {
    prompt_ar: "",
    prompt_en: "",
    options: [
      { key: "A", label_ar: "", label_en: "" },
      { key: "B", label_ar: "", label_en: "" },
      { key: "C", label_ar: "", label_en: "" },
      { key: "D", label_ar: "", label_en: "" },
    ],
    correct_key: "A",
    marks: 20,
    explanation_ar: "",
    explanation_en: "",
  };
}

export default function SelfPacedChaptersStudioTab({
  courses,
  selectedCourseId,
  onSelectCourse,
  onChanged,
}: {
  courses: CourseOption[];
  selectedCourseId: string;
  onSelectCourse: (id: string) => void;
  onChanged?: () => void;
}) {
  const { locale, isAr } = useLocale();
  const [chapters, setChapters] = useState<SelfPacedChapterItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [audioBust, setAudioBust] = useState<number>(0);

  // Chapter Create / Edit Modal
  const [chapterModalOpen, setChapterModalOpen] = useState(false);
  const [editingChapter, setEditingChapter] = useState<SelfPacedChapterItem | null>(null);
  const [chapterForm, setChapterForm] = useState({
    title_ar: "",
    title_en: "",
    estimated_minutes: 15,
    summary_ar: "",
    summary_en: "",
    process_steps_text: "Plan, Ask, Rate, Decide",
    is_published: true,
  });

  // Topic Create / Edit Modal
  const [topicModalChapterId, setTopicModalChapterId] = useState<string | null>(null);
  const [editingTopic, setEditingTopic] = useState<SelfPacedTopicItem | null>(null);
  const [topicForm, setTopicForm] = useState({
    title_ar: "",
    title_en: "",
    body_markdown_ar: "",
    body_markdown_en: "",
    case_title_ar: "",
    case_title_en: "",
    case_scenario_ar: "",
    case_scenario_en: "",
    case_takeaway_ar: "",
    case_takeaway_en: "",
  });

  // AI Generate Chapters Modal
  const [aiModalOpen, setAiModalOpen] = useState(false);
  const [aiForm, setAiForm] = useState({
    chapter_count: 3,
    topics_per_chapter: 2,
    focus_prompt: "",
  });

  // Mastery Quiz Drawer/Modal
  const [quizModalOpen, setQuizModalOpen] = useState(false);
  const [quizForm, setQuizForm] = useState({
    title_ar: "",
    title_en: "",
    mastery_pass_percent: 70,
    self_paced_retakes_unlimited: true,
    max_attempts: 3,
    duration_minutes: 30,
    questions: [createBlankQuestion()],
  });

  const loadChapters = useCallback(async () => {
    if (!selectedCourseId) {
      setChapters([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const list = await clientApiFetch<SelfPacedChapterItem[]>(
        `/api/v1/lms/courses/${selectedCourseId}/chapters?include_unpublished=true`,
        { locale },
      );
      setChapters(Array.isArray(list) ? list : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load self-paced chapters.");
    } finally {
      setLoading(false);
    }
  }, [selectedCourseId, locale]);

  useEffect(() => {
    loadChapters();
  }, [loadChapters]);

  function openChapterModal(ch: SelfPacedChapterItem | null) {
    setEditingChapter(ch);
    setModalErr(null);
    if (ch) {
      setChapterForm({
        title_ar: ch.title_ar,
        title_en: ch.title_en,
        estimated_minutes: ch.estimated_minutes || 15,
        summary_ar: ch.summary_ar || "",
        summary_en: ch.summary_en || "",
        process_steps_text: (ch.process_steps_json || []).join(", "),
        is_published: ch.is_published,
      });
    } else {
      setChapterForm({
        title_ar: "",
        title_en: "",
        estimated_minutes: 15,
        summary_ar: "",
        summary_en: "",
        process_steps_text: "تخطيط / Plan, سؤال / Ask, تقييم / Rate, قرار / Decide",
        is_published: true,
      });
    }
    setChapterModalOpen(true);
  }

  async function handleSaveChapter() {
    if (!selectedCourseId) return;
    setBusy(true);
    setModalErr(null);
    try {
      const steps = chapterForm.process_steps_text
        .split(/[,،\n]/)
        .map((s) => s.trim())
        .filter(Boolean);
      const body = {
        title_ar: chapterForm.title_ar.trim() || chapterForm.title_en.trim(),
        title_en: chapterForm.title_en.trim() || chapterForm.title_ar.trim(),
        estimated_minutes: Math.max(1, Number(chapterForm.estimated_minutes) || 15),
        summary_ar: chapterForm.summary_ar.trim() || null,
        summary_en: chapterForm.summary_en.trim() || null,
        process_steps_json: steps,
        is_published: chapterForm.is_published,
      };
      if (editingChapter) {
        await clientApiFetch(`/api/v1/lms/chapters/${editingChapter.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(body),
        });
        setNotice(isAr ? "تم تحديث الفصل الذاتي بنجاح." : "Self-paced chapter updated.");
      } else {
        await clientApiFetch(`/api/v1/lms/courses/${selectedCourseId}/chapters`, {
          method: "POST",
          locale,
          body: JSON.stringify(body),
        });
        setNotice(isAr ? "تمت إضافة الفصل الذاتي بنجاح." : "Self-paced chapter created.");
      }
      setChapterModalOpen(false);
      await loadChapters();
      onChanged?.();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save chapter.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteChapter(ch: SelfPacedChapterItem) {
    setBusy(true);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/lms/chapters/${ch.id}`, { method: "DELETE", locale });
      setNotice(isAr ? "تم حذف الفصل." : "Chapter deleted.");
      await loadChapters();
      onChanged?.();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete chapter.");
    } finally {
      setBusy(false);
    }
  }

  async function moveChapter(idx: number, delta: -1 | 1) {
    const target = idx + delta;
    if (target < 0 || target >= chapters.length || !selectedCourseId) return;
    const next = [...chapters];
    [next[idx], next[target]] = [next[target], next[idx]];
    try {
      await clientApiFetch(`/api/v1/lms/courses/${selectedCourseId}/chapters/reorder`, {
        method: "PUT",
        locale,
        body: JSON.stringify({ ordered_ids: next.map((c) => c.id) }),
      });
      await loadChapters();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to reorder chapters.");
    }
  }

  function openTopicModal(chapterId: string, tp: SelfPacedTopicItem | null) {
    setTopicModalChapterId(chapterId);
    setEditingTopic(tp);
    setModalErr(null);
    if (tp) {
      const rw = tp.real_world_case_json || {};
      setTopicForm({
        title_ar: tp.title_ar,
        title_en: tp.title_en,
        body_markdown_ar: tp.body_markdown_ar || "",
        body_markdown_en: tp.body_markdown_en || "",
        case_title_ar: rw.title_ar || "",
        case_title_en: rw.title_en || "",
        case_scenario_ar: rw.scenario_ar || "",
        case_scenario_en: rw.scenario_en || "",
        case_takeaway_ar: rw.takeaway_ar || "",
        case_takeaway_en: rw.takeaway_en || "",
      });
    } else {
      setTopicForm({
        title_ar: "",
        title_en: "",
        body_markdown_ar: "",
        body_markdown_en: "",
        case_title_ar: "",
        case_title_en: "",
        case_scenario_ar: "",
        case_scenario_en: "",
        case_takeaway_ar: "",
        case_takeaway_en: "",
      });
    }
  }

  async function handleSaveTopic() {
    if (!topicModalChapterId) return;
    setBusy(true);
    setModalErr(null);
    try {
      const hasCase = Boolean(
        topicForm.case_title_ar.trim() ||
          topicForm.case_title_en.trim() ||
          topicForm.case_scenario_ar.trim() ||
          topicForm.case_scenario_en.trim(),
      );
      const real_world_case_json: RealWorldCase = hasCase
        ? {
            title_ar: topicForm.case_title_ar.trim(),
            title_en: topicForm.case_title_en.trim(),
            scenario_ar: topicForm.case_scenario_ar.trim(),
            scenario_en: topicForm.case_scenario_en.trim(),
            takeaway_ar: topicForm.case_takeaway_ar.trim(),
            takeaway_en: topicForm.case_takeaway_en.trim(),
          }
        : {};
      const body = {
        title_ar: topicForm.title_ar.trim() || topicForm.title_en.trim(),
        title_en: topicForm.title_en.trim() || topicForm.title_ar.trim(),
        body_markdown_ar: topicForm.body_markdown_ar,
        body_markdown_en: topicForm.body_markdown_en,
        real_world_case_json,
      };
      if (editingTopic) {
        await clientApiFetch(`/api/v1/lms/topics/${editingTopic.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(body),
        });
        setNotice(isAr ? "تم تحديث المحور بنجاح." : "Topic updated.");
      } else {
        await clientApiFetch(`/api/v1/lms/chapters/${topicModalChapterId}/topics`, {
          method: "POST",
          locale,
          body: JSON.stringify(body),
        });
        setNotice(isAr ? "تمت إضافة المحور بنجاح." : "Topic created.");
      }
      setTopicModalChapterId(null);
      setEditingTopic(null);
      await loadChapters();
      onChanged?.();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save topic.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteTopic(tp: SelfPacedTopicItem) {
    setBusy(true);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/lms/topics/${tp.id}`, { method: "DELETE", locale });
      setNotice(isAr ? "تم حذف المحور." : "Topic deleted.");
      await loadChapters();
      onChanged?.();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete topic.");
    } finally {
      setBusy(false);
    }
  }

  async function moveTopic(ch: SelfPacedChapterItem, idx: number, delta: -1 | 1) {
    const target = idx + delta;
    if (target < 0 || target >= ch.topics.length) return;
    const next = [...ch.topics];
    [next[idx], next[target]] = [next[target], next[idx]];
    try {
      await clientApiFetch(`/api/v1/lms/chapters/${ch.id}/topics/reorder`, {
        method: "PUT",
        locale,
        body: JSON.stringify({ ordered_ids: next.map((t) => t.id) }),
      });
      await loadChapters();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to reorder topics.");
    }
  }

  async function handleAudioUpload(
    entityType: "chapters" | "topics",
    entityId: string,
    lang: "ar" | "en",
    file: File | null,
  ) {
    if (!file) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      await clientApiFetch(`/api/v1/lms/${entityType}/${entityId}/audio?lang=${lang}`, {
        method: "POST",
        locale,
        body: fd,
      });
      setAudioBust((v) => v + 1);
      setNotice(
        isAr
          ? `تم رفع الملف الصوتي (${lang.toUpperCase()}) والتحقق من توقيعه بنجاح.`
          : `Uploaded and verified ${lang.toUpperCase()} audio narration.`,
      );
      await loadChapters();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Audio upload failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteAudio(entityType: "chapters" | "topics", entityId: string, lang: "ar" | "en") {
    setBusy(true);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/lms/${entityType}/${entityId}/audio?lang=${lang}`, {
        method: "DELETE",
        locale,
      });
      setNotice(isAr ? "تم إزالة التسجيل الصوتي." : "Audio track removed.");
      await loadChapters();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to remove audio.");
    } finally {
      setBusy(false);
    }
  }

  async function handleAiGenerate() {
    if (!selectedCourseId) return;
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ provider: string; persisted_chapter_ids: string[] }>(
        `/api/v1/lms/courses/${selectedCourseId}/ai-generate-chapters`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            chapter_count: Number(aiForm.chapter_count) || 3,
            topics_per_chapter: Number(aiForm.topics_per_chapter) || 2,
            focus_prompt: aiForm.focus_prompt.trim() || null,
            persist: true,
          }),
        },
      );
      setAiModalOpen(false);
      setNotice(
        isAr
          ? `تم توليد وحفظ ${res.persisted_chapter_ids.length} فصول ذكية (${res.provider}).`
          : `Generated & saved ${res.persisted_chapter_ids.length} bilingual chapters (${res.provider}).`,
      );
      await loadChapters();
      onChanged?.();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "AI generation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function openMasteryQuizModal() {
    if (!selectedCourseId) return;
    setModalErr(null);
    setBusy(true);
    try {
      const existing = await clientApiFetch<MasteryQuizAdminData>(
        `/api/v1/lms/courses/${selectedCourseId}/mastery-quiz?include_answers=true`,
        { locale },
      );
      const courseMeta = courses.find((c) => c.id === selectedCourseId);
      setQuizForm({
        title_ar:
          existing.title_ar ||
          `اختبار الإتقان النهائي — ${courseMeta?.title_ar || ""}`.trim(),
        title_en:
          existing.title_en ||
          `Mastery Final Quiz — ${courseMeta?.title_en || ""}`.trim(),
        mastery_pass_percent: existing.pass_percent ?? courseMeta?.mastery_pass_percent ?? 70,
        self_paced_retakes_unlimited:
          existing.retakes_unlimited ?? courseMeta?.self_paced_retakes_unlimited ?? true,
        max_attempts: existing.max_attempts ?? 3,
        duration_minutes: existing.duration_minutes ?? 30,
        questions:
          existing.questions && existing.questions.length > 0
            ? existing.questions.map((q) => ({
                prompt_ar: q.prompt_ar,
                prompt_en: q.prompt_en,
                options:
                  q.options && q.options.length >= 2
                    ? q.options
                    : createBlankQuestion().options,
                correct_key: q.correct_key || "A",
                marks: q.marks || 20,
                explanation_ar: q.explanation_ar || "",
                explanation_en: q.explanation_en || "",
              }))
            : [createBlankQuestion()],
      });
      setQuizModalOpen(true);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load mastery quiz settings.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveMasteryQuiz() {
    if (!selectedCourseId) return;
    setBusy(true);
    setModalErr(null);
    try {
      const cleanedQuestions = quizForm.questions.map((q) => ({
        question_type: "MCQ",
        prompt_ar: q.prompt_ar.trim() || q.prompt_en.trim(),
        prompt_en: q.prompt_en.trim() || q.prompt_ar.trim(),
        options: q.options
          .filter((o) => o.label_ar.trim() || o.label_en.trim())
          .map((o) => ({
            key: o.key.trim().toUpperCase(),
            label_ar: o.label_ar.trim() || o.label_en.trim(),
            label_en: o.label_en.trim() || o.label_ar.trim(),
          })),
        correct_key: q.correct_key.trim().toUpperCase(),
        marks: Number(q.marks) || 20,
        explanation_ar: q.explanation_ar.trim() || null,
        explanation_en: q.explanation_en.trim() || null,
      }));
      await clientApiFetch(`/api/v1/lms/courses/${selectedCourseId}/mastery-quiz/configure`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          title_ar: quizForm.title_ar.trim(),
          title_en: quizForm.title_en.trim(),
          mastery_pass_percent: Number(quizForm.mastery_pass_percent) || 70,
          self_paced_retakes_unlimited: quizForm.self_paced_retakes_unlimited,
          max_attempts: Number(quizForm.max_attempts) || 3,
          duration_minutes: Number(quizForm.duration_minutes) || 30,
          questions: cleanedQuestions,
        }),
      });
      setQuizModalOpen(false);
      setNotice(isAr ? "تم حفظ إعدادات وأسئلة اختبار الإتقان النهائي." : "Mastery Final Quiz saved.");
      onChanged?.();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to configure mastery quiz.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4 text-xs">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
          {error}
        </div>
      )}

      {/* Header Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-bold text-slate-700 dark:text-slate-200">
            {isAr ? "المقرر المختار:" : "Active Course:"}
          </span>
          <select
            value={selectedCourseId}
            onChange={(e) => onSelectCourse(e.target.value)}
            className="min-w-[260px] rounded-xl border px-3 py-2 font-semibold dark:border-white/10 dark:bg-slate-950"
          >
            <option value="">{isAr ? "اختر مقرراً..." : "Select course..."}</option>
            {courses.map((c) => (
              <option key={c.id} value={c.id}>
                {c.code} — {isAr ? c.title_ar : c.title_en} ({c.delivery_mode || "BLENDED_HYBRID"})
              </option>
            ))}
          </select>
        </div>

        {selectedCourseId && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => openChapterModal(null)}
              className="rounded-xl bg-indigo-600 px-3.5 py-2 font-bold text-white hover:bg-indigo-500"
            >
              {isAr ? "+ فصل جديد" : "+ New Chapter"}
            </button>
            <button
              type="button"
              onClick={() => {
                setModalErr(null);
                setAiModalOpen(true);
              }}
              className="rounded-xl border border-indigo-300 bg-indigo-50 px-3.5 py-2 font-bold text-indigo-800 hover:bg-indigo-100 dark:border-indigo-500/40 dark:bg-indigo-500/15 dark:text-indigo-200"
            >
              {isAr ? "✨ توليد فصول بالذكاء الاصطناعي" : "✨ AI Generate Chapters"}
            </button>
            <button
              type="button"
              onClick={openMasteryQuizModal}
              className="rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2 font-bold text-emerald-800 hover:bg-emerald-100 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
            >
              {isAr ? "🎓 اختبار الإتقان النهائي" : "🎓 Mastery Final Quiz"}
            </button>
          </div>
        )}
      </div>

      {!selectedCourseId ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr="اختر مقرراً للبدء"
          titleEn="Select a Course"
          descAr="اختر مقرراً لإدارة الفصول الذاتية والمحاور الصوتية واختبار الإتقان."
          descEn="Select a course above to author self-paced chapters, bilingual audio narration, and the mastery quiz."
        />
      ) : loading ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-slate-400 dark:border-white/10 dark:bg-slate-900">
          {isAr ? "جاري تحميل الفصول والمحاور الصوتية..." : "Loading self-paced chapters & audio..."}
        </div>
      ) : chapters.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr="لا توجد فصول ذاتية بعد"
          titleEn="No Self-Paced Chapters Yet"
          descAr="أضف فصلاً يدوياً أو استخدم زر التوليد الذكي لإنشاء مخطط ثنائي اللغة فوراً."
          descEn="Add a chapter manually or click AI Generate Chapters to scaffold a bilingual outline instantly."
        />
      ) : (
        <div className="space-y-4">
          {chapters.map((ch, cIdx) => (
            <div
              key={ch.id}
              className="rounded-2xl border border-slate-200 bg-white p-4 space-y-3 dark:border-white/10 dark:bg-slate-900"
            >
              {/* Chapter Header */}
              <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-3 dark:border-white/10">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-indigo-100 px-2 py-0.5 font-mono font-bold text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200">
                      CH {ch.chapter_order}
                    </span>
                    <span className="text-sm font-extrabold text-slate-900 dark:text-white">
                      {isAr ? ch.title_ar : ch.title_en}
                    </span>
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 font-mono text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                      ⏱ {ch.estimated_minutes}m
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        ch.is_published
                          ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                          : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      {ch.is_published ? (isAr ? "منشور" : "Published") : isAr ? "مسودة" : "Draft"}
                    </span>
                  </div>
                  {(ch.summary_ar || ch.summary_en) && (
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">
                      {isAr ? ch.summary_ar || ch.summary_en : ch.summary_en || ch.summary_ar}
                    </p>
                  )}
                  {ch.process_steps_json && ch.process_steps_json.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 pt-1">
                      {ch.process_steps_json.map((step, sIdx) => (
                        <React.Fragment key={`${ch.id}-s-${sIdx}`}>
                          <span className="rounded-lg bg-amber-50 px-2.5 py-0.5 text-[11px] font-bold text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">
                            {step}
                          </span>
                          {sIdx + 1 < ch.process_steps_json.length && (
                            <span className="text-slate-400">{isAr ? "←" : "→"}</span>
                          )}
                        </React.Fragment>
                      ))}
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={cIdx === 0}
                    onClick={() => moveChapter(cIdx, -1)}
                    className="rounded-lg border px-2 py-1 font-bold disabled:opacity-40 dark:border-white/10"
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    disabled={cIdx === chapters.length - 1}
                    onClick={() => moveChapter(cIdx, 1)}
                    className="rounded-lg border px-2 py-1 font-bold disabled:opacity-40 dark:border-white/10"
                  >
                    ↓
                  </button>
                  <button
                    type="button"
                    onClick={() => openTopicModal(ch.id, null)}
                    className="rounded-lg bg-emerald-600 px-3 py-1 font-bold text-white hover:bg-emerald-500"
                  >
                    {isAr ? "+ إضافة محور" : "+ Add Topic"}
                  </button>
                  <button
                    type="button"
                    onClick={() => openChapterModal(ch)}
                    className="rounded-lg border px-2.5 py-1 font-semibold dark:border-white/10"
                  >
                    {isAr ? "تعديل" : "Edit"}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDeleteChapter(ch)}
                    className="rounded-lg border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 dark:border-rose-500/30"
                  >
                    {isAr ? "حذف" : "Delete"}
                  </button>
                </div>
              </div>

              {/* Chapter-Level Bilingual Audio Row */}
              <div className="grid gap-2 rounded-xl border border-slate-100 bg-slate-50/70 p-2.5 sm:grid-cols-2 dark:border-white/10 dark:bg-slate-950/60">
                {(["ar", "en"] as const).map((lang) => {
                  const hasAud = lang === "ar" ? ch.has_audio_ar : ch.has_audio_en;
                  const streamUrl = lang === "ar" ? ch.audio_stream_url_ar : ch.audio_stream_url_en;
                  return (
                    <div key={lang} className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-slate-600 dark:text-slate-300">
                        🎧 {isAr ? `صوت الفصل (${lang.toUpperCase()})` : `Chapter Audio (${lang.toUpperCase()})`}
                      </span>
                      <div className="flex items-center gap-2">
                        <label className="cursor-pointer rounded-lg border border-indigo-200 bg-white px-2.5 py-1 font-bold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-500/30 dark:bg-slate-900 dark:text-indigo-300">
                          {hasAud ? (isAr ? "استبدال" : "Replace") : isAr ? "رفع صوت" : "Upload Audio"}
                          <input
                            type="file"
                            accept=".mp3,.m4a,.ogg,.wav,audio/*"
                            className="hidden"
                            onChange={(e) => handleAudioUpload("chapters", ch.id, lang, e.target.files?.[0] || null)}
                          />
                        </label>
                        {hasAud && (
                          <button
                            type="button"
                            onClick={() => handleDeleteAudio("chapters", ch.id, lang)}
                            className="text-rose-600 hover:underline"
                          >
                            ✕
                          </button>
                        )}
                      </div>
                      {hasAud && streamUrl && (
                        <audio
                          controls
                          preload="none"
                          src={`${streamUrl}&v=${audioBust}`}
                          className="h-7 w-full"
                        />
                      )}
                    </div>
                  );
                })}
              </div>

              {/* Topics List */}
              {ch.topics.length === 0 ? (
                <div className="py-3 text-center text-slate-400">
                  {isAr ? "لا توجد محاور في هذا الفصل بعد." : "No topics in this chapter yet."}
                </div>
              ) : (
                <div className="space-y-2.5">
                  {ch.topics.map((tp, tIdx) => (
                    <div
                      key={tp.id}
                      className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-2 dark:border-white/10 dark:bg-slate-950"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-[11px] font-bold text-slate-400">
                            {ch.chapter_order}.{tp.topic_order}
                          </span>
                          <span className="font-bold text-slate-900 dark:text-white">
                            {isAr ? tp.title_ar : tp.title_en}
                          </span>
                          {(tp.real_world_case_json?.title_ar || tp.real_world_case_json?.title_en) && (
                            <span className="rounded bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800 dark:bg-amber-500/20 dark:text-amber-300">
                              💼 {isAr ? "دراسة حالة" : "Case Study"}
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={tIdx === 0}
                            onClick={() => moveTopic(ch, tIdx, -1)}
                            className="rounded border px-1.5 py-0.5 disabled:opacity-40 dark:border-white/10"
                          >
                            ↑
                          </button>
                          <button
                            type="button"
                            disabled={tIdx === ch.topics.length - 1}
                            onClick={() => moveTopic(ch, tIdx, 1)}
                            className="rounded border px-1.5 py-0.5 disabled:opacity-40 dark:border-white/10"
                          >
                            ↓
                          </button>
                          <button
                            type="button"
                            onClick={() => openTopicModal(ch.id, tp)}
                            className="rounded border px-2 py-0.5 font-semibold dark:border-white/10"
                          >
                            {isAr ? "تعديل" : "Edit"}
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDeleteTopic(tp)}
                            className="rounded border border-rose-200 px-2 py-0.5 text-rose-700 dark:border-rose-500/30"
                          >
                            ✕
                          </button>
                        </div>
                      </div>

                      {/* Topic AR & EN Audio Upload / Preview */}
                      <div className="grid gap-2 sm:grid-cols-2">
                        {(["ar", "en"] as const).map((lang) => {
                          const hasAud = lang === "ar" ? tp.has_audio_ar : tp.has_audio_en;
                          const streamUrl = lang === "ar" ? tp.audio_stream_url_ar : tp.audio_stream_url_en;
                          return (
                            <div
                              key={lang}
                              className="flex flex-col gap-1.5 rounded-lg border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900"
                            >
                              <div className="flex items-center justify-between">
                                <span className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                                  🎙 {lang === "ar" ? "سرد صوتي (عربي)" : "Narration Audio (EN)"}
                                </span>
                                <div className="flex items-center gap-2">
                                  <label className="cursor-pointer font-bold text-indigo-600 hover:underline dark:text-indigo-300">
                                    {hasAud ? (isAr ? "تغيير" : "Change") : isAr ? "+ رفع MP3/WAV" : "+ Upload Audio"}
                                    <input
                                      type="file"
                                      accept=".mp3,.m4a,.ogg,.wav,audio/*"
                                      className="hidden"
                                      onChange={(e) =>
                                        handleAudioUpload("topics", tp.id, lang, e.target.files?.[0] || null)
                                      }
                                    />
                                  </label>
                                  {hasAud && (
                                    <button
                                      type="button"
                                      onClick={() => handleDeleteAudio("topics", tp.id, lang)}
                                      className="text-rose-600"
                                    >
                                      ✕
                                    </button>
                                  )}
                                </div>
                              </div>
                              {hasAud && streamUrl && (
                                <audio
                                  controls
                                  preload="none"
                                  src={`${streamUrl}&v=${audioBust}`}
                                  className="h-7 w-full"
                                />
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Chapter Create/Edit Modal */}
      <CrudModal
        open={chapterModalOpen}
        isAr={isAr}
        title={editingChapter ? (isAr ? "تعديل الفصل الذاتي" : "Edit Self-Paced Chapter") : isAr ? "إضافة فصل ذاتي جديد" : "Add Self-Paced Chapter"}
        onClose={() => setChapterModalOpen(false)}
        onSubmit={handleSaveChapter}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            dir="rtl"
            value={chapterForm.title_ar}
            onChange={(e) => setChapterForm({ ...chapterForm, title_ar: e.target.value })}
            placeholder="عنوان الفصل (عربي)"
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <input
            required
            value={chapterForm.title_en}
            onChange={(e) => setChapterForm({ ...chapterForm, title_en: e.target.value })}
            placeholder="Chapter Title (EN)"
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <input
            type="number"
            min={1}
            value={chapterForm.estimated_minutes}
            onChange={(e) => setChapterForm({ ...chapterForm, estimated_minutes: Number(e.target.value) || 15 })}
            placeholder="Estimated minutes"
            className="rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
          />
          <label className="flex items-center gap-2 font-semibold">
            <input
              type="checkbox"
              checked={chapterForm.is_published}
              onChange={(e) => setChapterForm({ ...chapterForm, is_published: e.target.checked })}
            />
            <span>{isAr ? "منشور للمتعلمين" : "Published to learners"}</span>
          </label>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-[11px] font-bold text-slate-500">
              {isAr
                ? "مراحل النموذج الذهني البصري (Process Loop Pills — افصل بينها بفاصلة):"
                : "Visual Process-Loop Diagram Pills (comma-separated):"}
            </label>
            <input
              value={chapterForm.process_steps_text}
              onChange={(e) => setChapterForm({ ...chapterForm, process_steps_text: e.target.value })}
              placeholder="Plan, Ask, Rate, Decide"
              className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
          </div>
          <textarea
            dir="rtl"
            rows={2}
            value={chapterForm.summary_ar}
            onChange={(e) => setChapterForm({ ...chapterForm, summary_ar: e.target.value })}
            placeholder="ملخص الفصل (عربي)"
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <textarea
            rows={2}
            value={chapterForm.summary_en}
            onChange={(e) => setChapterForm({ ...chapterForm, summary_en: e.target.value })}
            placeholder="Chapter Summary (EN)"
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
        </div>
      </CrudModal>

      {/* Topic Create/Edit Modal */}
      <CrudModal
        open={Boolean(topicModalChapterId)}
        isAr={isAr}
        title={editingTopic ? (isAr ? "تعديل المحور التعليمي" : "Edit Topic") : isAr ? "إضافة محور جديد" : "Add Topic"}
        onClose={() => {
          setTopicModalChapterId(null);
          setEditingTopic(null);
        }}
        onSubmit={handleSaveTopic}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            dir="rtl"
            value={topicForm.title_ar}
            onChange={(e) => setTopicForm({ ...topicForm, title_ar: e.target.value })}
            placeholder="عنوان المحور (عربي)"
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <input
            required
            value={topicForm.title_en}
            onChange={(e) => setTopicForm({ ...topicForm, title_en: e.target.value })}
            placeholder="Topic Title (EN)"
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <textarea
            dir="rtl"
            rows={5}
            value={topicForm.body_markdown_ar}
            onChange={(e) => setTopicForm({ ...topicForm, body_markdown_ar: e.target.value })}
            placeholder="محتوى المحور (Markdown عربي)..."
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <textarea
            rows={5}
            value={topicForm.body_markdown_en}
            onChange={(e) => setTopicForm({ ...topicForm, body_markdown_en: e.target.value })}
            placeholder="Topic Content (Markdown EN)..."
            className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <div className="sm:col-span-2 rounded-xl border border-amber-200 bg-amber-50/50 p-3 space-y-2 dark:border-amber-500/30 dark:bg-amber-500/10">
            <div className="font-bold text-amber-800 dark:text-amber-300">
              💼 {isAr ? "بطاقة دراسة الحالة العملية (اختياري)" : "Real-World Case Callout Card (Optional)"}
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              <input
                dir="rtl"
                value={topicForm.case_title_ar}
                onChange={(e) => setTopicForm({ ...topicForm, case_title_ar: e.target.value })}
                placeholder="عنوان الحالة (عربي)"
                className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
              />
              <input
                value={topicForm.case_title_en}
                onChange={(e) => setTopicForm({ ...topicForm, case_title_en: e.target.value })}
                placeholder="Case Title (EN)"
                className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
              />
              <textarea
                dir="rtl"
                rows={2}
                value={topicForm.case_scenario_ar}
                onChange={(e) => setTopicForm({ ...topicForm, case_scenario_ar: e.target.value })}
                placeholder="السيناريو الواقعي (عربي)"
                className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
              />
              <textarea
                rows={2}
                value={topicForm.case_scenario_en}
                onChange={(e) => setTopicForm({ ...topicForm, case_scenario_en: e.target.value })}
                placeholder="Scenario (EN)"
                className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
              />
              <input
                dir="rtl"
                value={topicForm.case_takeaway_ar}
                onChange={(e) => setTopicForm({ ...topicForm, case_takeaway_ar: e.target.value })}
                placeholder="الدرس المستفاد (عربي)"
                className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
              />
              <input
                value={topicForm.case_takeaway_en}
                onChange={(e) => setTopicForm({ ...topicForm, case_takeaway_en: e.target.value })}
                placeholder="Key Takeaway (EN)"
                className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-950"
              />
            </div>
          </div>
        </div>
      </CrudModal>

      {/* AI Chapter Outline Generator Modal */}
      <CrudModal
        open={aiModalOpen}
        isAr={isAr}
        title={isAr ? "✨ توليد الفصول والمحاور بالذكاء الاصطناعي" : "✨ AI Generate Self-Paced Chapters"}
        onClose={() => setAiModalOpen(false)}
        onSubmit={handleAiGenerate}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <div>
            <label className="mb-1 block font-bold text-slate-600 dark:text-slate-300">
              {isAr ? "عدد الفصول" : "Number of Chapters"}
            </label>
            <input
              type="number"
              min={1}
              max={8}
              value={aiForm.chapter_count}
              onChange={(e) => setAiForm({ ...aiForm, chapter_count: Number(e.target.value) || 3 })}
              className="w-full rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
            />
          </div>
          <div>
            <label className="mb-1 block font-bold text-slate-600 dark:text-slate-300">
              {isAr ? "عدد المحاور في كل فصل" : "Topics per Chapter"}
            </label>
            <input
              type="number"
              min={1}
              max={5}
              value={aiForm.topics_per_chapter}
              onChange={(e) => setAiForm({ ...aiForm, topics_per_chapter: Number(e.target.value) || 2 })}
              className="w-full rounded-xl border px-3 py-2 font-mono dark:border-white/10 dark:bg-slate-950"
            />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block font-bold text-slate-600 dark:text-slate-300">
              {isAr ? "توجيهات إضافية (اختياري)" : "Focus Prompt / Learning Outcomes (Optional)"}
            </label>
            <textarea
              rows={3}
              value={aiForm.focus_prompt}
              onChange={(e) => setAiForm({ ...aiForm, focus_prompt: e.target.value })}
              placeholder={
                isAr
                  ? "مثال: ركّز على التطبيقات العملية ودراسات الحالة في السوق الإقليمي..."
                  : "e.g., Focus on practical frameworks and regional case studies..."
              }
              className="w-full rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
          </div>
        </div>
      </CrudModal>

      {/* Mastery Final Quiz Builder Modal */}
      <CrudModal
        open={quizModalOpen}
        isAr={isAr}
        title={isAr ? "🎓 إعداد اختبار الإتقان النهائي (Mastery Quiz)" : "🎓 Configure Mastery Final Quiz"}
        onClose={() => setQuizModalOpen(false)}
        onSubmit={handleSaveMasteryQuiz}
        busy={busy}
        error={modalErr}
      >
        <div className="max-h-[68vh] space-y-3 overflow-y-auto pe-1 text-xs">
          <div className="grid gap-2.5 sm:grid-cols-2">
            <input
              dir="rtl"
              value={quizForm.title_ar}
              onChange={(e) => setQuizForm({ ...quizForm, title_ar: e.target.value })}
              placeholder="عنوان الاختبار (عربي)"
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
            <input
              value={quizForm.title_en}
              onChange={(e) => setQuizForm({ ...quizForm, title_en: e.target.value })}
              placeholder="Quiz Title (EN)"
              className="rounded-xl border px-3 py-2 dark:border-white/10 dark:bg-slate-950"
            />
            <div>
              <label className="block text-[11px] font-bold text-slate-500">
                {isAr ? "نسبة النجاح للإتقان (%)" : "Mastery Pass %"}
              </label>
              <input
                type="number"
                min={0}
                max={100}
                value={quizForm.mastery_pass_percent}
                onChange={(e) => setQuizForm({ ...quizForm, mastery_pass_percent: Number(e.target.value) || 70 })}
                className="mt-1 w-full rounded-xl border px-3 py-1.5 font-mono dark:border-white/10 dark:bg-slate-950"
              />
            </div>
            <div className="flex flex-col justify-end gap-1.5">
              <label className="flex items-center gap-2 font-semibold">
                <input
                  type="checkbox"
                  checked={quizForm.self_paced_retakes_unlimited}
                  onChange={(e) =>
                    setQuizForm({ ...quizForm, self_paced_retakes_unlimited: e.target.checked })
                  }
                />
                <span>{isAr ? "إعادة مجانية غير محدودة" : "Unlimited Free Retakes"}</span>
              </label>
              {!quizForm.self_paced_retakes_unlimited && (
                <input
                  type="number"
                  min={1}
                  max={50}
                  value={quizForm.max_attempts}
                  onChange={(e) => setQuizForm({ ...quizForm, max_attempts: Number(e.target.value) || 3 })}
                  placeholder="Max attempts"
                  className="rounded-lg border px-2.5 py-1 font-mono dark:border-white/10 dark:bg-slate-950"
                />
              )}
            </div>
          </div>

          <div className="flex items-center justify-between border-t border-slate-100 pt-2 dark:border-white/10">
            <span className="font-extrabold">
              {isAr ? `الأسئلة (${quizForm.questions.length})` : `Questions (${quizForm.questions.length})`}
            </span>
            <button
              type="button"
              onClick={() =>
                setQuizForm({ ...quizForm, questions: [...quizForm.questions, createBlankQuestion()] })
              }
              className="rounded-lg bg-indigo-600 px-3 py-1 font-bold text-white"
            >
              {isAr ? "+ إضافة سؤال" : "+ Add Question"}
            </button>
          </div>

          {quizForm.questions.map((q, qIdx) => (
            <div
              key={qIdx}
              className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-2 dark:border-white/10 dark:bg-slate-950"
            >
              <div className="flex items-center justify-between">
                <span className="font-mono font-bold text-indigo-600">Q{qIdx + 1}</span>
                {quizForm.questions.length > 1 && (
                  <button
                    type="button"
                    onClick={() =>
                      setQuizForm({
                        ...quizForm,
                        questions: quizForm.questions.filter((_, i) => i !== qIdx),
                      })
                    }
                    className="text-rose-600 hover:underline"
                  >
                    {isAr ? "حذف السؤال" : "Remove"}
                  </button>
                )}
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <input
                  dir="rtl"
                  value={q.prompt_ar}
                  onChange={(e) => {
                    const next = [...quizForm.questions];
                    next[qIdx] = { ...q, prompt_ar: e.target.value };
                    setQuizForm({ ...quizForm, questions: next });
                  }}
                  placeholder="نص السؤال (عربي)"
                  className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-900"
                />
                <input
                  value={q.prompt_en}
                  onChange={(e) => {
                    const next = [...quizForm.questions];
                    next[qIdx] = { ...q, prompt_en: e.target.value };
                    setQuizForm({ ...quizForm, questions: next });
                  }}
                  placeholder="Question Prompt (EN)"
                  className="rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-900"
                />
              </div>
              <div className="grid gap-1.5 sm:grid-cols-2">
                {q.options.map((opt, oIdx) => (
                  <div key={opt.key} className="flex items-center gap-1.5">
                    <span className="w-5 font-mono font-bold text-slate-500">{opt.key}</span>
                    <input
                      dir="rtl"
                      value={opt.label_ar}
                      onChange={(e) => {
                        const next = [...quizForm.questions];
                        const opts = [...q.options];
                        opts[oIdx] = { ...opt, label_ar: e.target.value };
                        next[qIdx] = { ...q, options: opts };
                        setQuizForm({ ...quizForm, questions: next });
                      }}
                      placeholder={`خيار ${opt.key} (عربي)`}
                      className="flex-1 rounded border bg-white px-2 py-1 dark:border-white/10 dark:bg-slate-900"
                    />
                    <input
                      value={opt.label_en}
                      onChange={(e) => {
                        const next = [...quizForm.questions];
                        const opts = [...q.options];
                        opts[oIdx] = { ...opt, label_en: e.target.value };
                        next[qIdx] = { ...q, options: opts };
                        setQuizForm({ ...quizForm, questions: next });
                      }}
                      placeholder={`Option ${opt.key} (EN)`}
                      className="flex-1 rounded border bg-white px-2 py-1 dark:border-white/10 dark:bg-slate-900"
                    />
                  </div>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-1.5 font-semibold">
                  <span>{isAr ? "الإجابة الصحيحة:" : "Correct Answer:"}</span>
                  <select
                    value={q.correct_key}
                    onChange={(e) => {
                      const next = [...quizForm.questions];
                      next[qIdx] = { ...q, correct_key: e.target.value };
                      setQuizForm({ ...quizForm, questions: next });
                    }}
                    className="rounded border bg-white px-2 py-1 font-mono dark:border-white/10 dark:bg-slate-900"
                  >
                    {q.options.map((o) => (
                      <option key={o.key} value={o.key}>
                        {o.key}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex items-center gap-1.5 font-semibold">
                  <span>{isAr ? "الدرجة:" : "Marks:"}</span>
                  <input
                    type="number"
                    min={1}
                    value={q.marks}
                    onChange={(e) => {
                      const next = [...quizForm.questions];
                      next[qIdx] = { ...q, marks: Number(e.target.value) || 20 };
                      setQuizForm({ ...quizForm, questions: next });
                    }}
                    className="w-16 rounded border bg-white px-2 py-1 font-mono dark:border-white/10 dark:bg-slate-900"
                  />
                </label>
              </div>
            </div>
          ))}
        </div>
      </CrudModal>
    </div>
  );
}
