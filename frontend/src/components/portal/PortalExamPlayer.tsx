"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";

interface PortalExamSummary {
  session_id: string;
  exam_code: string;
  title_en: string;
  title_ar: string;
  subject_name_en?: string | null;
  subject_name_ar?: string | null;
  duration_minutes: number;
  session_status: string;
  window_start_at: string;
  window_end_at: string;
  results_published: boolean;
  attempt_id?: string | null;
  attempt_status?: string | null;
  attempt_version_code?: string | null;
  total_score?: number | null;
  max_score?: number | null;
  proctoring_config_json?: {
    require_fullscreen?: boolean;
    block_copy_paste?: boolean;
    max_tab_switches?: number;
  };
}

interface RunnerQuestion {
  position: number;
  template_question_id: string;
  marks: number;
  question_type: string;
  prompt_en: string;
  prompt_ar: string;
  options_json: Array<Record<string, unknown>>;
  saved_answer?: Record<string, unknown> | null;
  uploaded_filename?: string | null;
  // Only populated in published results view
  correct_answer_json?: Record<string, unknown>;
  final_score?: number | null;
  grader_feedback?: string | null;
}

interface ActiveAttemptState {
  attempt_id: string;
  session_id: string;
  title_en?: string;
  title_ar?: string;
  version_code: string;
  status: string;
  remaining_seconds: number;
  risk_score: number;
  proctoring_config: {
    require_fullscreen?: boolean;
    block_copy_paste?: boolean;
    max_tab_switches?: number;
  };
  warnings?: Array<{ id: string; payload_json?: { message_en?: string; message_ar?: string }; created_at: string }>;
  questions: RunnerQuestion[];
}

interface PublishedResultState {
  attempt_id: string;
  exam_code: string;
  title_en: string;
  title_ar: string;
  version_code: string;
  status: string;
  objective_score: number;
  manual_score: number;
  total_score: number;
  max_score: number;
  percentage: number;
  questions: RunnerQuestion[];
}

function fmtClock(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return h > 0
    ? `${h}:${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`
    : `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

export default function PortalExamPlayer({
  studentId,
  isAr,
}: {
  studentId?: string | null;
  isAr: boolean;
}) {
  const [exams, setExams] = useState<PortalExamSummary[]>([]);
  const [canTake, setCanTake] = useState(true);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  // Active Fullscreen Runner State
  const [attempt, setAttempt] = useState<ActiveAttemptState | null>(null);
  const [answersMap, setAnswersMap] = useState<Record<string, Record<string, unknown>>>({});
  const [flaggedQs, setFlaggedQs] = useState<Record<string, boolean>>({});
  const [activeIdx, setActiveIdx] = useState(0);
  const [remainingSec, setRemainingSec] = useState(0);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [proctorAlert, setProctorAlert] = useState<string | null>(null);
  const [confirmSubmitOpen, setConfirmSubmitOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  // Post-Publish Result View
  const [resultView, setResultView] = useState<PublishedResultState | null>(null);

  const runnerRef = useRef<HTMLDivElement | null>(null);
  const saveTimerRef = useRef<number | null>(null);

  const loadMyExams = useCallback(async () => {
    setLoading(true);
    try {
      const qs = studentId ? `?student_id=${encodeURIComponent(studentId)}` : "";
      const res = await clientApiFetch<{ can_take_exams: boolean; exams: PortalExamSummary[] }>(
        `/api/v1/remote-exams/portal/my-exams${qs}`,
      );
      setCanTake(Boolean(res?.can_take_exams));
      setExams(Array.isArray(res?.exams) ? res.exams : []);
    } catch {
      setExams([]);
    } finally {
      setLoading(false);
    }
  }, [studentId]);

  useEffect(() => {
    loadMyExams();
  }, [loadMyExams]);

  const logProctorEvent = useCallback(
    async (attemptId: string, eventType: "TAB_SWITCH" | "FULLSCREEN_EXIT" | "COPY_ATTEMPT", payload?: Record<string, unknown>) => {
      try {
        const res = await clientApiFetch<{ risk_score: number; flagged: boolean }>(
          `/api/v1/remote-exams/attempts/${attemptId}/log-proctor-event`,
          {
            method: "POST",
            body: JSON.stringify({ event_type: eventType, payload_json: payload || {} }),
          },
        );
        setAttempt((prev) => (prev ? { ...prev, risk_score: res.risk_score } : prev));
        setProctorAlert(
          isAr
            ? `تنبيه مراقبة: تم رصد (${eventType}) — مؤشر المخاطرة: ${res.risk_score}`
            : `Proctoring telemetry recorded (${eventType}) — Risk Score: ${res.risk_score}`,
        );
      } catch {
        // ignore telemetry network glitch
      }
    },
    [isAr],
  );

  // Submit attempt (server-authoritative scoring!)
  const handleFinalSubmit = useCallback(async () => {
    if (!attempt || submitting) return;
    setSubmitting(true);
    try {
      await clientApiFetch(`/api/v1/remote-exams/attempts/${attempt.attempt_id}/submit`, {
        method: "POST",
        body: JSON.stringify({ answers: answersMap }),
      });
      if (document.fullscreenElement) {
        document.exitFullscreen().catch(() => {});
      }
      setConfirmSubmitOpen(false);
      setAttempt(null);
      setNotice(
        isAr
          ? "تم تسليم الاختبار بنجاح! سيتم عرض الدرجة فور نشر النتائج من قِبل المعلم."
          : "Exam submitted successfully! Results will appear once published by your teacher.",
      );
      await loadMyExams();
    } catch (e) {
      setProctorAlert(e instanceof Error ? e.message : "Submit failed");
    } finally {
      setSubmitting(false);
    }
  }, [attempt, submitting, answersMap, isAr, loadMyExams]);

  // Countdown timer tick
  useEffect(() => {
    if (!attempt) return;
    const id = window.setInterval(() => {
      setRemainingSec((prev) => {
        if (prev <= 1) {
          window.clearInterval(id);
          handleFinalSubmit();
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [attempt, handleFinalSubmit]);

  // Proctoring telemetry listeners (Tab Switch, Fullscreen Exit, Copy/Paste block)
  useEffect(() => {
    if (!attempt) return;
    const aid = attempt.attempt_id;
    const blockCopy = attempt.proctoring_config?.block_copy_paste !== false;

    const onVisibility = () => {
      if (document.hidden) {
        logProctorEvent(aid, "TAB_SWITCH", { reason: "document_hidden" });
      }
    };
    const onFullscreen = () => {
      if (!document.fullscreenElement && attempt.proctoring_config?.require_fullscreen) {
        logProctorEvent(aid, "FULLSCREEN_EXIT", { reason: "exited_fullscreen" });
      }
    };
    const onCopyOrPaste = (e: Event) => {
      if (blockCopy) {
        e.preventDefault();
        logProctorEvent(aid, "COPY_ATTEMPT", { action: e.type });
      }
    };

    document.addEventListener("visibilitychange", onVisibility);
    document.addEventListener("fullscreenchange", onFullscreen);
    document.addEventListener("copy", onCopyOrPaste);
    document.addEventListener("paste", onCopyOrPaste);
    document.addEventListener("contextmenu", onCopyOrPaste);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      document.removeEventListener("fullscreenchange", onFullscreen);
      document.removeEventListener("copy", onCopyOrPaste);
      document.removeEventListener("paste", onCopyOrPaste);
      document.removeEventListener("contextmenu", onCopyOrPaste);
    };
  }, [attempt, logProctorEvent]);

  async function startExam(ex: PortalExamSummary) {
    try {
      const data = await clientApiFetch<ActiveAttemptState>(
        `/api/v1/remote-exams/sessions/${ex.session_id}/attempts/start`,
        {
          method: "POST",
          body: JSON.stringify({ student_id: studentId || null }),
        },
      );
      const initAnswers: Record<string, Record<string, unknown>> = {};
      for (const q of data.questions || []) {
        if (q.saved_answer && Object.keys(q.saved_answer).length > 0) {
          initAnswers[q.template_question_id] = q.saved_answer;
        }
      }
      setAnswersMap(initAnswers);
      setFlaggedQs({});
      setActiveIdx(0);
      setRemainingSec(data.remaining_seconds || ex.duration_minutes * 60);
      setProctorAlert(null);
      setAttempt({ ...data, title_en: ex.title_en, title_ar: ex.title_ar });

      // Request fullscreen on start if required
      window.setTimeout(() => {
        if (data.proctoring_config?.require_fullscreen && runnerRef.current && !document.fullscreenElement) {
          runnerRef.current.requestFullscreen?.().catch(() => {});
        }
      }, 150);
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Could not start exam");
    }
  }

  async function openPublishedResult(attemptId: string) {
    try {
      const data = await clientApiFetch<PublishedResultState>(`/api/v1/remote-exams/attempts/${attemptId}/result`);
      setResultView(data);
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Results unavailable");
    }
  }

  function persistAnswer(tqid: string, ansObj: Record<string, unknown>) {
    if (!attempt) return;
    setAnswersMap((prev) => ({ ...prev, [tqid]: ansObj }));
    setSaveState("saving");
    if (saveTimerRef.current) window.clearTimeout(saveTimerRef.current);
    saveTimerRef.current = window.setTimeout(async () => {
      try {
        const res = await clientApiFetch<{ remaining_seconds: number }>(
          `/api/v1/remote-exams/attempts/${attempt.attempt_id}/save-answer`,
          {
            method: "POST",
            body: JSON.stringify({ template_question_id: tqid, answer_json: ansObj }),
          },
        );
        if (typeof res.remaining_seconds === "number") {
          setRemainingSec(res.remaining_seconds);
        }
        setSaveState("saved");
      } catch {
        setSaveState("error");
      }
    }, 350);
  }

  async function handleFileAnswerUpload(tqid: string, file: File) {
    if (!attempt) return;
    setSaveState("saving");
    try {
      const fd = new FormData();
      fd.append("template_question_id", tqid);
      fd.append("file", file);
      const res = await fetch(`/api/v1/remote-exams/attempts/${attempt.attempt_id}/upload-answer-file`, {
        method: "POST",
        credentials: "include",
        headers: { "X-Requested-With": "school-erp-web" },
        body: fd,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "File upload failed");
      setAnswersMap((prev) => ({ ...prev, [tqid]: { uploaded_file: data.filename } }));
      setSaveState("saved");
    } catch (e) {
      setSaveState("error");
      setProctorAlert(e instanceof Error ? e.message : "Upload failed");
    }
  }

  // ------------------------------------------------------------------
  // Render: Fullscreen Proctored Exam Runner Overlay
  // ------------------------------------------------------------------
  if (attempt) {
    const currQ = attempt.questions[activeIdx];
    const currAns = currQ ? answersMap[currQ.template_question_id] || {} : {};
    const answeredCount = attempt.questions.filter(
      (q) => answersMap[q.template_question_id] && Object.keys(answersMap[q.template_question_id]).length > 0,
    ).length;

    return (
      <div
        ref={runnerRef}
        dir={isAr ? "rtl" : "ltr"}
        className="fixed inset-0 z-[70] flex flex-col bg-slate-100 text-slate-900"
      >
        {/* Top Proctored Exam Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b bg-slate-900 px-5 py-3 text-white">
          <div>
            <div className="text-sm font-extrabold">
              {isAr ? attempt.title_ar : attempt.title_en} ·{" "}
              <span className="rounded bg-blue-600 px-2 py-0.5 text-[11px]">V-{attempt.version_code}</span>
            </div>
            <div className="text-[11px] text-slate-300">
              {saveState === "saving"
                ? isAr ? "جاري الحفظ التلقائي..." : "Autosaving..."
                : saveState === "saved"
                  ? isAr ? "✓ تم الحفظ تلقائياً" : "✓ All answers autosaved"
                  : saveState === "error"
                    ? isAr ? "⚠ تعذر الحفظ التلقائي" : "⚠ Autosave error"
                    : isAr ? "وضع الاختبار المراقَب" : "Proctored Exam Mode"}
            </div>
          </div>

          <div className="flex items-center gap-3">
            {attempt.proctoring_config?.require_fullscreen && !document.fullscreenElement && (
              <button
                type="button"
                onClick={() => runnerRef.current?.requestFullscreen?.().catch(() => {})}
                className="rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-bold text-white"
              >
                ⛶ {isAr ? "تفعيل ملء الشاشة" : "Enter Fullscreen"}
              </button>
            )}
            <div
              className={`rounded-xl px-4 py-1.5 font-mono text-base font-extrabold ${
                remainingSec < 300 ? "animate-pulse bg-rose-600 text-white" : "bg-white/15 text-white"
              }`}
            >
              ⏱ {fmtClock(remainingSec)}
            </div>
            <button
              type="button"
              onClick={() => setConfirmSubmitOpen(true)}
              className="rounded-xl bg-emerald-600 px-4 py-2 text-xs font-extrabold text-white hover:bg-emerald-700"
            >
              {isAr ? "تسليم الاختبار" : "Submit Exam"}
            </button>
          </div>
        </div>

        {proctorAlert && (
          <div className="bg-rose-600 px-5 py-2 text-xs font-bold text-white">
            ⚠️ {proctorAlert}
          </div>
        )}

        {/* Runner Body + Question Palette */}
        <div className="grid flex-1 gap-4 overflow-y-auto p-5 lg:grid-cols-12">
          {/* Question Card */}
          <div className="lg:col-span-9 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs flex flex-col justify-between">
            {currQ && (
              <div className="space-y-5">
                <div className="flex items-center justify-between border-b pb-3">
                  <div className="flex items-center gap-2 text-xs font-bold">
                    <span className="rounded-full bg-blue-100 px-3 py-1 text-blue-800">
                      {isAr ? `السؤال ${activeIdx + 1} من ${attempt.questions.length}` : `Question ${activeIdx + 1} of ${attempt.questions.length}`}
                    </span>
                    <span className="rounded-full bg-slate-100 px-2.5 py-1 text-slate-700">{currQ.question_type}</span>
                    <span className="rounded-full bg-indigo-50 px-2.5 py-1 text-indigo-700">
                      {currQ.marks} {isAr ? "درجة" : "pts"}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      setFlaggedQs((f) => ({
                        ...f,
                        [currQ.template_question_id]: !f[currQ.template_question_id],
                      }))
                    }
                    className={`rounded-lg border px-3 py-1 text-xs font-bold ${
                      flaggedQs[currQ.template_question_id]
                        ? "border-amber-400 bg-amber-100 text-amber-900"
                        : "bg-white text-slate-600"
                    }`}
                  >
                    🚩 {isAr ? "مراجعة لاحقاً" : "Flag for Review"}
                  </button>
                </div>

                <h3 className="text-base font-bold leading-relaxed text-slate-900">
                  {isAr ? currQ.prompt_ar : currQ.prompt_en}
                </h3>

                {/* Question Type Inputs */}
                {currQ.question_type === "MCQ" && (
                  <div className="space-y-2.5">
                    {(currQ.options_json || []).map((opt) => {
                      const k = String(opt.key || "");
                      const chosen = String(currAns.selected || "") === k;
                      return (
                        <button
                          key={k}
                          type="button"
                          onClick={() => persistAnswer(currQ.template_question_id, { selected: k })}
                          className={`flex w-full items-center gap-3 rounded-xl border-2 p-3.5 text-start text-sm transition ${
                            chosen ? "border-blue-600 bg-blue-50 font-bold" : "border-slate-200 hover:bg-slate-50"
                          }`}
                        >
                          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border font-mono text-xs font-extrabold">
                            {k}
                          </span>
                          <span>{String(isAr ? opt.text_ar || opt.text_en : opt.text_en || opt.text_ar)}</span>
                        </button>
                      );
                    })}
                  </div>
                )}

                {currQ.question_type === "MULTI_SELECT" && (
                  <div className="space-y-2.5">
                    {(currQ.options_json || []).map((opt) => {
                      const k = String(opt.key || "");
                      const list = Array.isArray(currAns.selected) ? (currAns.selected as string[]) : [];
                      const checked = list.includes(k);
                      return (
                        <button
                          key={k}
                          type="button"
                          onClick={() => {
                            const next = checked ? list.filter((x) => x !== k) : [...list, k];
                            persistAnswer(currQ.template_question_id, { selected: next });
                          }}
                          className={`flex w-full items-center gap-3 rounded-xl border-2 p-3.5 text-start text-sm ${
                            checked ? "border-blue-600 bg-blue-50 font-bold" : "border-slate-200"
                          }`}
                        >
                          <input type="checkbox" readOnly checked={checked} />
                          <span className="font-mono font-bold">({k})</span>
                          <span>{String(isAr ? opt.text_ar || opt.text_en : opt.text_en || opt.text_ar)}</span>
                        </button>
                      );
                    })}
                  </div>
                )}

                {currQ.question_type === "TRUE_FALSE" && (
                  <div className="grid grid-cols-2 gap-3">
                    {[true, false].map((val) => (
                      <button
                        key={String(val)}
                        type="button"
                        onClick={() => persistAnswer(currQ.template_question_id, { value: val })}
                        className={`rounded-xl border-2 p-4 text-sm font-extrabold ${
                          currAns.value === val ? "border-blue-600 bg-blue-50 text-blue-900" : "border-slate-200"
                        }`}
                      >
                        {val ? (isAr ? "✓ صحيح (True)" : "✓ True") : (isAr ? "✕ خطأ (False)" : "✕ False")}
                      </button>
                    ))}
                  </div>
                )}

                {["SHORT_ANSWER", "ESSAY", "FILL_BLANK"].includes(currQ.question_type) && (
                  <textarea
                    rows={currQ.question_type === "ESSAY" ? 8 : 3}
                    value={String(currAns.text || "")}
                    onChange={(e) => persistAnswer(currQ.template_question_id, { text: e.target.value })}
                    placeholder={isAr ? "اكتب إجابتك هنا..." : "Type your answer here..."}
                    className="w-full rounded-xl border-2 border-slate-200 p-4 text-sm focus:border-blue-600 focus:outline-none"
                  />
                )}

                {currQ.question_type === "MATCHING" && (
                  <div className="space-y-2.5">
                    {(currQ.options_json || []).map((row) => {
                      const leftKey = String(row.left || "");
                      const pairs = (currAns.pairs as Record<string, string>) || {};
                      return (
                        <div key={leftKey} className="flex items-center justify-between gap-3 rounded-xl border p-3 text-sm">
                          <span className="font-bold">
                            {leftKey}. {String(isAr ? row.left_ar || row.left_en : row.left_en || row.left_ar)}
                          </span>
                          <select
                            value={pairs[leftKey] || ""}
                            onChange={(e) =>
                              persistAnswer(currQ.template_question_id, {
                                pairs: { ...pairs, [leftKey]: e.target.value },
                              })
                            }
                            className="rounded-lg border px-3 py-1.5 text-xs font-bold"
                          >
                            <option value="">—</option>
                            {(currQ.options_json || []).map((opt) => (
                              <option key={String(opt.right)} value={String(opt.right)}>
                                {String(opt.right)}. {String(isAr ? opt.right_ar || opt.right_en : opt.right_en || opt.right_ar)}
                              </option>
                            ))}
                          </select>
                        </div>
                      );
                    })}
                  </div>
                )}

                {currQ.question_type === "FILE_UPLOAD" && (
                  <div className="rounded-xl border-2 border-dashed border-slate-300 p-6 text-center space-y-2">
                    <div className="text-xs font-bold text-slate-700">
                      {isAr ? "ارفع ملف الحل (PDF، صورة، أو DOCX)" : "Upload your worked solution (PDF, Image, or DOCX)"}
                    </div>
                    <input
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg,.webp,.docx,.txt"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) handleFileAnswerUpload(currQ.template_question_id, f);
                      }}
                      className="text-xs"
                    />
                    {(currAns.uploaded_file || currQ.uploaded_filename) && (
                      <div className="text-xs font-bold text-emerald-700">
                        ✓ {String(currAns.uploaded_file || currQ.uploaded_filename)}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* Prev / Next Navigation */}
            <div className="mt-6 flex items-center justify-between border-t pt-4">
              <button
                type="button"
                disabled={activeIdx === 0}
                onClick={() => setActiveIdx((i) => Math.max(0, i - 1))}
                className="rounded-xl border px-4 py-2 text-xs font-bold disabled:opacity-40"
              >
                {isAr ? "السؤال السابق" : "Previous"}
              </button>
              <button
                type="button"
                onClick={() => {
                  if (activeIdx < attempt.questions.length - 1) {
                    setActiveIdx((i) => i + 1);
                  } else {
                    setConfirmSubmitOpen(true);
                  }
                }}
                className="rounded-xl bg-blue-600 px-5 py-2 text-xs font-bold text-white"
              >
                {activeIdx < attempt.questions.length - 1
                  ? isAr ? "السؤال التالي" : "Next Question"
                  : isAr ? "مراجعة وتسليم" : "Review & Submit"}
              </button>
            </div>
          </div>

          {/* Question Navigator Palette */}
          <div className="lg:col-span-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs space-y-4">
            <div>
              <div className="text-xs font-extrabold text-slate-900">
                {isAr ? "خريطة الأسئلة" : "Question Navigator"}
              </div>
              <div className="mt-1 text-[11px] text-slate-500">
                {isAr ? `تمت الإجابة على ${answeredCount} من ${attempt.questions.length}` : `Answered ${answeredCount} of ${attempt.questions.length}`}
              </div>
            </div>
            <div className="grid grid-cols-5 gap-2">
              {attempt.questions.map((q, idx) => {
                const isAns = Boolean(answersMap[q.template_question_id] && Object.keys(answersMap[q.template_question_id]).length > 0);
                const isFlag = Boolean(flaggedQs[q.template_question_id]);
                const isCurr = idx === activeIdx;
                return (
                  <button
                    key={q.template_question_id}
                    type="button"
                    onClick={() => setActiveIdx(idx)}
                    className={`h-9 rounded-lg font-mono text-xs font-extrabold transition ${
                      isCurr
                        ? "bg-blue-600 text-white ring-2 ring-blue-300"
                        : isFlag
                          ? "bg-amber-100 text-amber-900 border border-amber-400"
                          : isAns
                            ? "bg-emerald-100 text-emerald-800 border border-emerald-300"
                            : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {idx + 1}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {/* Submit Confirmation Modal */}
        {confirmSubmitOpen && (
          <div className="fixed inset-0 z-[80] flex items-center justify-center bg-slate-950/60 p-4">
            <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl space-y-4">
              <h3 className="text-base font-extrabold text-slate-900">
                {isAr ? "تأكيد تسليم الاختبار النهائي" : "Confirm Final Exam Submission"}
              </h3>
              <p className="text-xs text-slate-600">
                {isAr
                  ? `لقد أجبت على ${answeredCount} من أصل ${attempt.questions.length} سؤال. بعد التسليم لا يمكنك تعديل إجاباتك.`
                  : `You have answered ${answeredCount} out of ${attempt.questions.length} questions. You cannot change answers after submitting.`}
              </p>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setConfirmSubmitOpen(false)}
                  className="rounded-xl border px-4 py-2 text-xs font-bold"
                >
                  {isAr ? "العودة للاختبار" : "Continue Exam"}
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={handleFinalSubmit}
                  className="rounded-xl bg-emerald-600 px-5 py-2 text-xs font-extrabold text-white"
                >
                  {submitting ? "..." : isAr ? "تأكيد التسليم الآن" : "Submit Now"}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  }

  // ------------------------------------------------------------------
  // Render: Post-Publish Result & Feedback Review
  // ------------------------------------------------------------------
  if (resultView) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4" dir={isAr ? "rtl" : "ltr"}>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-3">
          <div>
            <h3 className="text-sm font-extrabold text-slate-900">
              {isAr ? resultView.title_ar : resultView.title_en} · V-{resultView.version_code}
            </h3>
            <p className="text-xs text-slate-500">{resultView.exam_code}</p>
          </div>
          <div className="flex items-center gap-3">
            <span className="rounded-xl bg-emerald-100 px-3 py-1.5 font-mono text-sm font-extrabold text-emerald-800">
              {resultView.total_score} / {resultView.max_score} ({resultView.percentage}%)
            </span>
            <button
              type="button"
              onClick={() => setResultView(null)}
              className="rounded-xl border px-3 py-1.5 text-xs font-bold"
            >
              {isAr ? "رجوع" : "Back"}
            </button>
          </div>
        </div>
        <div className="space-y-3">
          {resultView.questions.map((q) => (
            <div key={q.template_question_id} className="rounded-xl border border-slate-200 p-3.5 text-xs space-y-1.5">
              <div className="flex items-center justify-between font-bold">
                <span>Q{q.position}. {isAr ? q.prompt_ar : q.prompt_en}</span>
                <span className="font-mono text-blue-700">{q.final_score ?? 0} / {q.marks}</span>
              </div>
              {q.grader_feedback && (
                <div className="rounded-lg bg-blue-50 px-3 py-1.5 text-[11px] text-blue-800">
                  💬 <strong>{isAr ? "ملاحظة المعلم:" : "Teacher Feedback:"}</strong> {q.grader_feedback}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    );
  }

  // ------------------------------------------------------------------
  // Render: Available & Completed Online Exams List
  // ------------------------------------------------------------------
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3 dark:border-white/10 dark:bg-slate-900">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-extrabold">
          🖥️ {isAr ? "الاختبارات الإلكترونية المراقَبة" : "Online Proctored Exams"}
        </h3>
        <button type="button" onClick={loadMyExams} className="text-xs font-bold text-blue-600">
          {isAr ? "تحديث" : "Refresh"}
        </button>
      </div>
      {notice && (
        <div className="rounded-xl border border-sky-200 bg-sky-50 px-3 py-2 text-xs font-semibold text-sky-800">
          {notice}
        </div>
      )}
      {loading ? (
        <div className="text-xs text-slate-500">{isAr ? "جاري تحميل الاختبارات..." : "Loading exams..."}</div>
      ) : exams.length === 0 ? (
        <div className="text-xs text-slate-500">
          {isAr ? "لا توجد اختبارات إلكترونية مجدولة حالياً." : "No online exams scheduled right now."}
        </div>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {exams.map((ex) => {
            const isSubmitted = ex.attempt_status && ["SUBMITTED", "AUTO_SUBMITTED", "GRADED"].includes(ex.attempt_status);
            const canStartOrResume =
              canTake &&
              ["SCHEDULED", "OPEN"].includes(ex.session_status) &&
              !isSubmitted;
            return (
              <div key={ex.session_id} className="rounded-xl border border-slate-200 p-4 text-xs space-y-2 dark:border-white/10">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="font-extrabold text-slate-900 dark:text-white">
                      {isAr ? ex.title_ar : ex.title_en}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {(isAr ? ex.subject_name_ar : ex.subject_name_en) || ex.exam_code} · {ex.duration_minutes} {isAr ? "دقيقة" : "min"}
                    </div>
                  </div>
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-700">
                    {ex.attempt_status || ex.session_status}
                  </span>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  {ex.results_published && ex.total_score !== null && ex.total_score !== undefined ? (
                    <span className="font-mono font-extrabold text-emerald-700">
                      {ex.total_score} / {ex.max_score}
                    </span>
                  ) : (
                    <span className="text-[10px] text-slate-400">{ex.exam_code}</span>
                  )}
                  <div className="flex gap-2">
                    {canStartOrResume && (
                      <button
                        type="button"
                        onClick={() => startExam(ex)}
                        className="rounded-lg bg-blue-600 px-3 py-1.5 text-[11px] font-extrabold text-white hover:bg-blue-700"
                      >
                        {ex.attempt_id
                          ? isAr ? "متابعة الاختبار" : "Resume Exam"
                          : isAr ? "بدء الاختبار الآن" : "Start Exam"}
                      </button>
                    )}
                    {ex.results_published && ex.attempt_id && (
                      <button
                        type="button"
                        onClick={() => openPublishedResult(ex.attempt_id!)}
                        className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-[11px] font-bold text-emerald-800"
                      >
                        {isAr ? "عرض النتيجة والملاحظات" : "View Result & Feedback"}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
