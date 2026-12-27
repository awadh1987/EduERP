"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

type CefrSkill = "LISTENING" | "READING" | "GRAMMAR" | "VOCABULARY";
type LangCode = "en" | "ar" | "de" | "fr" | "es";

interface CefrOption {
  id: string;
  text_en: string;
  text_ar: string;
}

interface CefrQuestion {
  id: string;
  skill: CefrSkill;
  prompt_en: string;
  prompt_ar: string;
  passage_en?: string | null;
  passage_ar?: string | null;
  audio_file_path?: string | null;
  audio_transcript_hint?: string | null;
  options: CefrOption[];
  correct_option_id: string;
  points: number;
}

interface CefrTestRow {
  id: string;
  code: string;
  language_code: LangCode;
  title_ar: string;
  title_en: string;
  description_ar?: string | null;
  description_en?: string | null;
  duration_minutes: number;
  free_retakes: boolean;
  is_placement_exam: boolean;
  price_amount: number;
  currency_code: string;
  questions_json: CefrQuestion[];
  is_published: boolean;
  question_count?: number;
  skill_counts?: Record<CefrSkill, number>;
  total_attempts?: number;
  completed_attempts?: number;
}

interface PlacementDistributionItem {
  level: string;
  count: number;
  avg_score: number;
}

interface RecentAttemptRow {
  attempt_id: string;
  test_code: string;
  language_code: string;
  test_title_ar: string;
  test_title_en: string;
  learner_name_ar: string;
  learner_name_en: string;
  learner_email?: string | null;
  listening_score?: number | null;
  reading_score?: number | null;
  grammar_score?: number | null;
  vocabulary_score?: number | null;
  total_score_100?: number | null;
  cefr_level?: string | null;
  completed_at?: string | null;
  verification_code?: string | null;
}

const SKILLS: Array<{ id: CefrSkill; ar: string; en: string }> = [
  { id: "LISTENING", ar: "الاستماع", en: "Listening" },
  { id: "READING", ar: "القراءة", en: "Reading" },
  { id: "GRAMMAR", ar: "القواعد", en: "Grammar" },
  { id: "VOCABULARY", ar: "المفردات", en: "Vocabulary" },
];

const LANGUAGES: Array<{ code: LangCode; ar: string; en: string }> = [
  { code: "en", ar: "الإنجليزية (EN)", en: "English (EN)" },
  { code: "ar", ar: "العربية (AR)", en: "Arabic (AR)" },
  { code: "de", ar: "الألمانية (DE)", en: "German (DE)" },
  { code: "fr", ar: "الفرنسية (FR)", en: "French (FR)" },
  { code: "es", ar: "الإسبانية (ES)", en: "Spanish (ES)" },
];

function makeEmptyQuestion(idx: number, skill: CefrSkill = "GRAMMAR"): CefrQuestion {
  return {
    id: `${skill[0]}${idx + 1}`,
    skill,
    prompt_en: "",
    prompt_ar: "",
    passage_en: "",
    passage_ar: "",
    audio_file_path: null,
    options: [
      { id: "A", text_en: "", text_ar: "" },
      { id: "B", text_en: "", text_ar: "" },
      { id: "C", text_en: "", text_ar: "" },
      { id: "D", text_en: "", text_ar: "" },
    ],
    correct_option_id: "A",
    points: 1,
  };
}

export default function CefrLanguageStudioPanel() {
  const { locale, isAr } = useLocale();
  const [subTab, setSubTab] = useState<"tests" | "analytics">("tests");
  const [tests, setTests] = useState<CefrTestRow[]>([]);
  const [distribution, setDistribution] = useState<PlacementDistributionItem[]>([]);
  const [recentAttempts, setRecentAttempts] = useState<RecentAttemptRow[]>([]);
  const [totalCompleted, setTotalCompleted] = useState(0);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Create / Edit Modal
  const [modalOpen, setModalOpen] = useState(false);
  const [editingTest, setEditingTest] = useState<CefrTestRow | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploadingQid, setUploadingQid] = useState<string | null>(null);

  const [form, setForm] = useState({
    code: "",
    language_code: "en" as LangCode,
    title_ar: "",
    title_en: "",
    description_ar: "",
    description_en: "",
    duration_minutes: 45,
    free_retakes: true,
    is_placement_exam: true,
    price_amount: "0.00",
    currency_code: "USD",
    is_published: true,
  });
  const [questions, setQuestions] = useState<CefrQuestion[]>([]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [testsRes, analyticsRes] = await Promise.all([
        clientApiFetch<{ tests: CefrTestRow[] }>("/api/v1/cefr/admin/tests", { locale }),
        clientApiFetch<{
          distribution: PlacementDistributionItem[];
          total_completed: number;
          recent_attempts: RecentAttemptRow[];
        }>("/api/v1/cefr/admin/placement-analytics", { locale }),
      ]);
      setTests(testsRes.tests || []);
      setDistribution(analyticsRes.distribution || []);
      setTotalCompleted(analyticsRes.total_completed || 0);
      setRecentAttempts(analyticsRes.recent_attempts || []);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load CEFR studio.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  function openCreateModal() {
    setEditingTest(null);
    setForm({
      code: `CEFR-EN-${Math.floor(100 + Math.random() * 900)}`,
      language_code: "en",
      title_ar: "",
      title_en: "",
      description_ar: "",
      description_en: "",
      duration_minutes: 45,
      free_retakes: true,
      is_placement_exam: true,
      price_amount: "0.00",
      currency_code: "USD",
      is_published: true,
    });
    setQuestions([
      makeEmptyQuestion(0, "LISTENING"),
      makeEmptyQuestion(1, "READING"),
      makeEmptyQuestion(2, "GRAMMAR"),
      makeEmptyQuestion(3, "VOCABULARY"),
    ]);
    setModalOpen(true);
  }

  function openEditModal(t: CefrTestRow) {
    setEditingTest(t);
    setForm({
      code: t.code,
      language_code: t.language_code,
      title_ar: t.title_ar,
      title_en: t.title_en,
      description_ar: t.description_ar || "",
      description_en: t.description_en || "",
      duration_minutes: t.duration_minutes,
      free_retakes: t.free_retakes,
      is_placement_exam: t.is_placement_exam,
      price_amount: String(t.price_amount ?? 0),
      currency_code: t.currency_code || "USD",
      is_published: t.is_published,
    });
    setQuestions(t.questions_json ? JSON.parse(JSON.stringify(t.questions_json)) : []);
    setModalOpen(true);
  }

  async function handleSaveTest(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const payload = {
        ...form,
        price_amount: parseFloat(form.price_amount || "0"),
        questions_json: questions.map((q) => ({
          id: q.id,
          skill: q.skill,
          prompt_en: q.prompt_en || q.prompt_ar || "Question",
          prompt_ar: q.prompt_ar || q.prompt_en || "سؤال",
          passage_en: q.passage_en || null,
          passage_ar: q.passage_ar || null,
          audio_file_path: q.audio_file_path || null,
          options: q.options.map((o) => ({
            id: o.id,
            text_en: o.text_en || o.text_ar || o.id,
            text_ar: o.text_ar || o.text_en || o.id,
          })),
          correct_option_id: q.correct_option_id || "A",
          points: q.points || 1,
        })),
      };
      if (editingTest) {
        await clientApiFetch(`/api/v1/cefr/admin/tests/${editingTest.id}`, {
          method: "PUT",
          locale,
          body: JSON.stringify(payload),
        });
        setNotice(isAr ? "تم تحديث اختبار CEFR بنجاح." : "CEFR test updated successfully.");
      } else {
        await clientApiFetch("/api/v1/cefr/admin/tests", {
          method: "POST",
          locale,
          body: JSON.stringify(payload),
        });
        setNotice(isAr ? "تم إنشاء اختبار CEFR بنجاح." : "CEFR test created successfully.");
      }
      setModalOpen(false);
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save CEFR test.");
    } finally {
      setSaving(false);
    }
  }

  async function handleUploadListeningAudio(testId: string, questionId: string, file: File) {
    setUploadingQid(questionId);
    setErrorMsg(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await clientApiFetch<{ audio_file_path: string }>(
        `/api/v1/cefr/tests/${testId}/listening-audio?question_id=${encodeURIComponent(questionId)}`,
        {
          method: "POST",
          locale,
          body: fd,
        },
      );
      setQuestions((prev) =>
        prev.map((q) => (q.id === questionId ? { ...q, audio_file_path: res.audio_file_path } : q)),
      );
      setNotice(
        isAr
          ? `تم رفع المقطع الصوتي وربطه بالسؤال ${questionId}.`
          : `Listening clip uploaded and bound to question ${questionId}.`,
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Audio upload failed.");
    } finally {
      setUploadingQid(null);
    }
  }

  async function handleDeleteTest(testId: string) {
    if (!window.confirm(isAr ? "هل تريد حذف اختبار تحديد المستوى هذا؟" : "Delete this CEFR test?")) return;
    try {
      await clientApiFetch(`/api/v1/cefr/admin/tests/${testId}`, { method: "DELETE", locale });
      setNotice(isAr ? "تم حذف الاختبار." : "Test deleted.");
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to delete test.");
    }
  }

  const maxDistCount = Math.max(1, ...distribution.map((d) => d.count));

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div>
          <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">
            {isAr
              ? "استوديو اختبارات اللغات وتحديد المستوى (CEFR A1–C2)"
              : "CEFR Language & University Placement Studio (A1–C2)"}
          </h2>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            {isAr
              ? "أنشئ اختبارات من 4 مهارات (استماع، قراءة، قواعد، مفردات) مع مقاطع صوتية وإصدار فوري لشهادات CEFR الموثّقة."
              : "Author 4-skill tests (Listening, Reading, Grammar, Vocabulary), upload listening clips, and review CEFR placement distributions."}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-1 dark:border-slate-700 dark:bg-slate-800">
            <button
              type="button"
              onClick={() => setSubTab("tests")}
              className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                subTab === "tests"
                  ? "bg-white text-indigo-700 shadow-xs dark:bg-slate-900 dark:text-indigo-300"
                  : "text-slate-600 dark:text-slate-300"
              }`}
            >
              {isAr ? "بنك الاختبارات" : "Test Authoring"} ({tests.length})
            </button>
            <button
              type="button"
              onClick={() => setSubTab("analytics")}
              className={`rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                subTab === "analytics"
                  ? "bg-white text-indigo-700 shadow-xs dark:bg-slate-900 dark:text-indigo-300"
                  : "text-slate-600 dark:text-slate-300"
              }`}
            >
              {isAr ? "توزيع مستويات CEFR" : "Placement Analytics"} ({totalCompleted})
            </button>
          </div>
          <button
            type="button"
            onClick={openCreateModal}
            className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-bold text-white shadow-xs transition hover:bg-indigo-700"
          >
            + {isAr ? "اختبار CEFR جديد" : "New CEFR Test"}
          </button>
        </div>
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
          {isAr ? "جاري تحميل اختبارات CEFR..." : "Loading CEFR assessments..."}
        </div>
      ) : subTab === "tests" ? (
        <div className="grid gap-4 md:grid-cols-2">
          {tests.map((t) => (
            <div
              key={t.id}
              className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
            >
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="rounded-md bg-indigo-50 px-2.5 py-1 font-mono text-[11px] font-extrabold text-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-300">
                    {t.code} • {t.language_code.toUpperCase()}
                  </span>
                  <div className="flex items-center gap-1.5">
                    {t.is_placement_exam && (
                      <span className="rounded-full bg-teal-50 px-2.5 py-0.5 text-[10px] font-bold text-teal-700 dark:bg-teal-950/50 dark:text-teal-300">
                        {isAr ? "اختبار تحديد مستوى جامعي" : "University Placement"}
                      </span>
                    )}
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                        t.is_published
                          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
                          : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                      }`}
                    >
                      {t.is_published ? (isAr ? "منشور" : "Published") : isAr ? "مسودة" : "Draft"}
                    </span>
                  </div>
                </div>
                <h3 className="mt-3 text-base font-extrabold text-slate-900 dark:text-white">
                  {isAr ? t.title_ar : t.title_en}
                </h3>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr ? t.description_ar || t.title_en : t.description_en || t.title_ar}
                </p>

                <div className="mt-4 grid grid-cols-4 gap-2">
                  {SKILLS.map((sk) => (
                    <div
                      key={sk.id}
                      className="rounded-xl border border-slate-100 bg-slate-50 p-2 text-center dark:border-slate-800 dark:bg-slate-800/50"
                    >
                      <div className="text-[10px] font-semibold text-slate-500">{isAr ? sk.ar : sk.en}</div>
                      <div className="mt-0.5 text-sm font-black text-slate-900 dark:text-white">
                        {t.skill_counts?.[sk.id] ?? 0}
                      </div>
                    </div>
                  ))}
                </div>

                <div className="mt-3 flex flex-wrap gap-3 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                  <span>⏱ {t.duration_minutes} {isAr ? "دقيقة" : "min"}</span>
                  <span>• {t.free_retakes ? (isAr ? "إعادة مجانية" : "Free Retakes") : (isAr ? "محاولة واحدة" : "Single Attempt")}</span>
                  <span>• {t.completed_attempts || 0} {isAr ? "محاولة مكتملة" : "completed"}</span>
                </div>
              </div>

              <div className="mt-4 flex items-center justify-end gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
                <button
                  type="button"
                  onClick={() => openEditModal(t)}
                  className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/40 dark:text-indigo-300"
                >
                  {isAr ? "تعديل الأسئلة والصوتيات" : "Edit Questions & Audio"}
                </button>
                <button
                  type="button"
                  onClick={() => handleDeleteTest(t.id)}
                  className="rounded-lg border border-rose-200 px-3 py-1.5 text-xs font-bold text-rose-600 hover:bg-rose-50 dark:border-rose-900 dark:text-rose-400"
                >
                  {isAr ? "حذف" : "Delete"}
                </button>
              </div>
            </div>
          ))}
          {tests.length === 0 && (
            <div className="col-span-full rounded-2xl border border-dashed border-slate-300 p-10 text-center text-xs text-slate-500 dark:border-slate-700">
              {isAr ? "لا توجد اختبارات CEFR بعد. ابدأ بإنشاء اختبار جديد." : "No CEFR tests authored yet."}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-5">
          {/* Distribution A1-C2 */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
              {isAr ? "توزيع مستويات الطلبة والمتقدمين (A1–C2)" : "Student & Applicant CEFR Distribution (A1–C2)"}
            </h3>
            <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-6">
              {distribution.map((d) => {
                const pct = Math.round((d.count / maxDistCount) * 100);
                return (
                  <div
                    key={d.level}
                    className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-center dark:border-slate-800 dark:bg-slate-800/40"
                  >
                    <div className="text-xl font-black text-indigo-700 dark:text-indigo-300">{d.level}</div>
                    <div className="mt-1 text-lg font-extrabold text-slate-900 dark:text-white">{d.count}</div>
                    <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
                      <div className="h-full rounded-full bg-indigo-600" style={{ width: `${pct}%` }} />
                    </div>
                    <div className="mt-1.5 text-[10px] font-semibold text-slate-500">
                      {isAr ? "المتوسط" : "Avg"}: {d.avg_score}%
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Recent Completed Attempts */}
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <table className="w-full text-start text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-extrabold text-slate-600 dark:border-slate-800 dark:bg-slate-800/60 dark:text-slate-300">
                <tr>
                  <th className="px-4 py-3 text-start">{isAr ? "الطالب / المتعلم" : "Learner"}</th>
                  <th className="px-4 py-3 text-start">{isAr ? "الاختبار" : "Test"}</th>
                  <th className="px-3 py-3 text-center">{isAr ? "استماع" : "Listen"}</th>
                  <th className="px-3 py-3 text-center">{isAr ? "قراءة" : "Read"}</th>
                  <th className="px-3 py-3 text-center">{isAr ? "قواعد" : "Gram"}</th>
                  <th className="px-3 py-3 text-center">{isAr ? "مفردات" : "Vocab"}</th>
                  <th className="px-3 py-3 text-center">{isAr ? "المجموع" : "Total"}</th>
                  <th className="px-3 py-3 text-center">CEFR</th>
                  <th className="px-4 py-3 text-start">{isAr ? "رمز التحقق" : "Verify Code"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {recentAttempts.map((a) => (
                  <tr key={a.attempt_id}>
                    <td className="px-4 py-3">
                      <div className="font-bold text-slate-900 dark:text-white">
                        {isAr ? a.learner_name_ar : a.learner_name_en}
                      </div>
                      <div className="text-[11px] text-slate-500">{a.learner_email || "—"}</div>
                    </td>
                    <td className="px-4 py-3 font-semibold">{a.test_code}</td>
                    <td className="px-3 py-3 text-center font-mono">{a.listening_score ?? "—"}%</td>
                    <td className="px-3 py-3 text-center font-mono">{a.reading_score ?? "—"}%</td>
                    <td className="px-3 py-3 text-center font-mono">{a.grammar_score ?? "—"}%</td>
                    <td className="px-3 py-3 text-center font-mono">{a.vocabulary_score ?? "—"}%</td>
                    <td className="px-3 py-3 text-center font-mono font-bold">{a.total_score_100 ?? 0}%</td>
                    <td className="px-3 py-3 text-center">
                      <span className="rounded-full bg-indigo-600 px-2.5 py-0.5 text-[11px] font-black text-white">
                        {a.cefr_level}
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-emerald-700 dark:text-emerald-300">
                      {a.verification_code || "—"}
                    </td>
                  </tr>
                ))}
                {recentAttempts.length === 0 && (
                  <tr>
                    <td colSpan={9} className="px-4 py-8 text-center text-slate-500">
                      {isAr ? "لا توجد محاولات مكتملة بعد." : "No completed CEFR attempts yet."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Create/Edit Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs">
          <div className="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-700 dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3 dark:border-slate-800">
              <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
                {editingTest
                  ? isAr
                    ? `تعديل اختبار: ${editingTest.code}`
                    : `Edit CEFR Test: ${editingTest.code}`
                  : isAr
                    ? "إنشاء اختبار CEFR جديد من 4 مهارات"
                    : "Create New 4-Skill CEFR Test"}
              </h3>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="rounded-lg px-2 py-1 text-xs font-bold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleSaveTest} className="mt-4 space-y-4">
              <div className="grid gap-3 md:grid-cols-3">
                <div>
                  <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "رمز الاختبار" : "Test Code"}
                  </label>
                  <input
                    required
                    disabled={Boolean(editingTest)}
                    value={form.code}
                    onChange={(e) => setForm({ ...form, code: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-mono dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "اللغة" : "Language"}
                  </label>
                  <select
                    value={form.language_code}
                    onChange={(e) => setForm({ ...form, language_code: e.target.value as LangCode })}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                  >
                    {LANGUAGES.map((l) => (
                      <option key={l.code} value={l.code}>
                        {isAr ? l.ar : l.en}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "المدة (دقائق)" : "Duration (Minutes)"}
                  </label>
                  <input
                    type="number"
                    min={5}
                    max={300}
                    value={form.duration_minutes}
                    onChange={(e) => setForm({ ...form, duration_minutes: Number(e.target.value) })}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
              </div>

              <div className="grid gap-3 md:grid-cols-2">
                <div>
                  <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "عنوان الاختبار (عربي)" : "Title (Arabic)"}
                  </label>
                  <input
                    required
                    value={form.title_ar}
                    onChange={(e) => setForm({ ...form, title_ar: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "عنوان الاختبار (إنجليزي)" : "Title (English)"}
                  </label>
                  <input
                    required
                    value={form.title_en}
                    onChange={(e) => setForm({ ...form, title_en: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
              </div>

              <div className="flex flex-wrap gap-4 text-xs font-semibold">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={form.free_retakes}
                    onChange={(e) => setForm({ ...form, free_retakes: e.target.checked })}
                  />
                  {isAr ? "السماح بإعادة مجانية" : "Allow Free Retakes"}
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={form.is_placement_exam}
                    onChange={(e) => setForm({ ...form, is_placement_exam: e.target.checked })}
                  />
                  {isAr ? "اختبار تحديد مستوى للقبول الجامعي" : "University Placement Exam"}
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={form.is_published}
                    onChange={(e) => setForm({ ...form, is_published: e.target.checked })}
                  />
                  {isAr ? "منشور للطلبة" : "Published"}
                </label>
              </div>

              {/* 4-Skill Questions Builder */}
              <div className="space-y-3 border-t border-slate-200 pt-4 dark:border-slate-800">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-xs font-extrabold text-slate-800 dark:text-slate-200">
                    {isAr ? `أسئلة المهارات الأربع (${questions.length})` : `4-Skill Questions (${questions.length})`}
                  </h4>
                  <div className="flex flex-wrap gap-1.5">
                    {SKILLS.map((sk) => (
                      <button
                        key={sk.id}
                        type="button"
                        onClick={() => setQuestions((prev) => [...prev, makeEmptyQuestion(prev.length, sk.id)])}
                        className="rounded-lg border border-slate-300 px-2.5 py-1 text-[11px] font-bold hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                      >
                        + {isAr ? sk.ar : sk.en}
                      </button>
                    ))}
                  </div>
                </div>

                {questions.map((q, qIdx) => (
                  <div
                    key={q.id + "_" + qIdx}
                    className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-slate-800/40"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <input
                          value={q.id}
                          onChange={(e) =>
                            setQuestions((prev) =>
                              prev.map((item, i) => (i === qIdx ? { ...item, id: e.target.value } : item)),
                            )
                          }
                          className="w-20 rounded-lg border border-slate-300 bg-white px-2 py-1 font-mono text-[11px] font-bold dark:border-slate-700 dark:bg-slate-900"
                        />
                        <select
                          value={q.skill}
                          onChange={(e) =>
                            setQuestions((prev) =>
                              prev.map((item, i) =>
                                i === qIdx ? { ...item, skill: e.target.value as CefrSkill } : item,
                              ),
                            )
                          }
                          className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-[11px] font-bold dark:border-slate-700 dark:bg-slate-900"
                        >
                          {SKILLS.map((sk) => (
                            <option key={sk.id} value={sk.id}>
                              {isAr ? sk.ar : sk.en}
                            </option>
                          ))}
                        </select>
                        <select
                          value={q.correct_option_id}
                          onChange={(e) =>
                            setQuestions((prev) =>
                              prev.map((item, i) =>
                                i === qIdx ? { ...item, correct_option_id: e.target.value } : item,
                              ),
                            )
                          }
                          className="rounded-lg border border-emerald-300 bg-emerald-50 px-2 py-1 text-[11px] font-bold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300"
                        >
                          {q.options.map((o) => (
                            <option key={o.id} value={o.id}>
                              {isAr ? `الصحيح: ${o.id}` : `Answer: ${o.id}`}
                            </option>
                          ))}
                        </select>
                      </div>
                      <button
                        type="button"
                        onClick={() => setQuestions((prev) => prev.filter((_, i) => i !== qIdx))}
                        className="text-[11px] font-bold text-rose-600 hover:underline"
                      >
                        {isAr ? "إزالة" : "Remove"}
                      </button>
                    </div>

                    <div className="grid gap-2 md:grid-cols-2">
                      <input
                        placeholder={isAr ? "نص السؤال بالإنجليزية" : "Question prompt (EN)"}
                        value={q.prompt_en}
                        onChange={(e) =>
                          setQuestions((prev) =>
                            prev.map((item, i) => (i === qIdx ? { ...item, prompt_en: e.target.value } : item)),
                          )
                        }
                        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
                      />
                      <input
                        placeholder={isAr ? "نص السؤال بالعربية" : "Question prompt (AR)"}
                        value={q.prompt_ar}
                        onChange={(e) =>
                          setQuestions((prev) =>
                            prev.map((item, i) => (i === qIdx ? { ...item, prompt_ar: e.target.value } : item)),
                          )
                        }
                        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
                      />
                    </div>

                    {q.skill === "READING" && (
                      <textarea
                        rows={2}
                        placeholder={isAr ? "نص فقرة القراءة (Reading Passage)..." : "Reading passage text..."}
                        value={q.passage_en || ""}
                        onChange={(e) =>
                          setQuestions((prev) =>
                            prev.map((item, i) => (i === qIdx ? { ...item, passage_en: e.target.value } : item)),
                          )
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
                      />
                    )}

                    {q.skill === "LISTENING" && (
                      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-indigo-200 bg-indigo-50/50 p-2 text-[11px] dark:border-indigo-900 dark:bg-indigo-950/30">
                        <span className="font-bold text-indigo-700 dark:text-indigo-300">
                          🎧 {q.audio_file_path ? q.audio_file_path.split("/").pop() : isAr ? "لا يوجد مقطع صوتي بعد" : "No audio clip yet"}
                        </span>
                        {editingTest ? (
                          <label className="cursor-pointer rounded-md bg-indigo-600 px-2.5 py-1 font-bold text-white hover:bg-indigo-700">
                            {uploadingQid === q.id
                              ? isAr
                                ? "جاري الرفع..."
                                : "Uploading..."
                              : isAr
                                ? "رفع مقطع صوتي (.mp3/.wav/.ogg/.m4a)"
                                : "Upload Audio (.mp3/.wav/.ogg/.m4a)"}
                            <input
                              type="file"
                              accept=".mp3,.wav,.ogg,.m4a,audio/*"
                              className="hidden"
                              onChange={(e) => {
                                const f = e.target.files?.[0];
                                if (f) handleUploadListeningAudio(editingTest.id, q.id, f);
                                e.target.value = "";
                              }}
                            />
                          </label>
                        ) : (
                          <span className="text-slate-500">
                            {isAr ? "(احفظ الاختبار أولاً لرفع المقاطع الصوتية)" : "(Save test first to upload listening clips)"}
                          </span>
                        )}
                      </div>
                    )}

                    <div className="grid gap-1.5 md:grid-cols-2">
                      {q.options.map((opt, oIdx) => (
                        <div key={opt.id} className="flex items-center gap-1.5">
                          <span className="w-5 text-center font-mono text-[11px] font-bold text-slate-500">
                            {opt.id}
                          </span>
                          <input
                            placeholder={`Option ${opt.id}`}
                            value={opt.text_en}
                            onChange={(e) =>
                              setQuestions((prev) =>
                                prev.map((item, i) =>
                                  i === qIdx
                                    ? {
                                        ...item,
                                        options: item.options.map((oo, oi) =>
                                          oi === oIdx ? { ...oo, text_en: e.target.value, text_ar: e.target.value } : oo,
                                        ),
                                      }
                                    : item,
                                ),
                              )
                            }
                            className="flex-1 rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
                          />
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>

              <div className="flex justify-end gap-2 border-t border-slate-200 pt-4 dark:border-slate-800">
                <button
                  type="button"
                  onClick={() => setModalOpen(false)}
                  className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-bold text-slate-700 dark:border-slate-700 dark:text-slate-200"
                >
                  {isAr ? "إلغاء" : "Cancel"}
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="rounded-xl bg-indigo-600 px-5 py-2 text-xs font-bold text-white shadow-xs hover:bg-indigo-700 disabled:opacity-60"
                >
                  {saving ? (isAr ? "جاري الحفظ..." : "Saving...") : isAr ? "حفظ الاختبار" : "Save Test"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
