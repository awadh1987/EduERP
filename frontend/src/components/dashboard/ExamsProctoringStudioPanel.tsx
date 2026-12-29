"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  downloadBulkBinary,
} from "@/components/shared/CrudPrimitives";
import BookDocumentPreviewModal, {
  type PreviewableDocument,
} from "@/components/shared/BookDocumentPreviewModal";

interface SubjectOpt {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
}
interface GradeOpt {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
}
interface SectionOpt {
  id: string;
  program_grade_id: string;
  name_en: string;
  name_ar: string;
}
interface CategoryOpt {
  id: string;
  name_en: string;
  name_ar: string;
  weight_pct: number;
}

interface QuestionItem {
  id: string;
  subject_id: string;
  subject_code?: string;
  subject_name_en?: string;
  subject_name_ar?: string;
  grade_id?: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  question_type: string;
  prompt_en: string;
  prompt_ar: string;
  options_json: Array<Record<string, unknown>>;
  correct_answer_json: Record<string, unknown>;
  rubric_json: Array<{ criterion_en: string; criterion_ar: string; max_points: number }>;
  difficulty: string;
  blooms_level: string;
  default_marks: number;
}

interface TemplateQuestion {
  id?: string;
  question_id?: string | null;
  question_type: string;
  difficulty: string;
  blooms_level: string;
  marks: number;
  prompt_en: string;
  prompt_ar: string;
  options_json: Array<Record<string, unknown>>;
  correct_answer_json: Record<string, unknown>;
  rubric_json: Array<{ criterion_en: string; criterion_ar: string; max_points: number }>;
}

interface ExamTemplateItem {
  id: string;
  subject_id: string;
  subject_name_en?: string;
  subject_name_ar?: string;
  grade_id?: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  code: string;
  title_en: string;
  title_ar: string;
  generation_mode: string;
  version_code: string;
  parent_group_id?: string | null;
  duration_minutes: number;
  total_marks: number;
  question_count?: number;
  grading_category_id?: string | null;
  proctoring_config_json?: Record<string, unknown>;
  questions?: TemplateQuestion[];
}

interface ExamSessionItem {
  id: string;
  exam_code: string;
  grade_code: string;
  title_en: string;
  title_ar: string;
  subject_id?: string | null;
  subject_name_en?: string | null;
  subject_name_ar?: string | null;
  program_grade_id?: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  section_id?: string | null;
  section_name_en?: string | null;
  section_name_ar?: string | null;
  template_id?: string | null;
  grading_category_id?: string | null;
  duration_minutes: number;
  status: string;
  window_start_at: string;
  window_end_at: string;
  results_published?: boolean;
  attempt_count?: number;
  flagged_count?: number;
  proctoring_config_json?: Record<string, unknown>;
}

interface MonitorStudent {
  attempt_id: string;
  student_id: string;
  admission_no: string;
  full_name_en: string;
  full_name_ar: string;
  version_code: string;
  status: string;
  elapsed_seconds: number;
  remaining_seconds: number;
  extra_minutes: number;
  answered_count: number;
  total_questions: number;
  objective_score: number;
  manual_score: number;
  total_score: number;
  max_score: number;
  risk_score: number;
  tab_switch_count: number;
  fullscreen_exit_count: number;
  copy_attempt_count: number;
  warning_count: number;
  gradebook_synced_at?: string | null;
  recent_events: Array<{
    id: string;
    event_type: string;
    severity: string;
    risk_delta: number;
    snapshot_url?: string;
    payload_json?: Record<string, unknown>;
    created_at: string;
  }>;
}

interface GradingQueueItem {
  answer_id: string;
  attempt_id: string;
  template_question_id: string;
  session_id: string;
  exam_code: string;
  session_title_en: string;
  session_title_ar: string;
  student_name_en: string;
  student_name_ar: string;
  admission_no: string;
  version_code: string;
  question_type: string;
  prompt_en: string;
  prompt_ar: string;
  rubric_json: Array<{ criterion_en: string; criterion_ar: string; max_points: number }>;
  max_marks: number;
  answer_json: Record<string, unknown>;
  original_filename?: string | null;
  mime_type?: string | null;
  file_stream_url?: string | null;
  manual_score: number | null;
  grader_feedback?: string | null;
}

const QUESTION_TYPES = [
  "MCQ",
  "MULTI_SELECT",
  "TRUE_FALSE",
  "SHORT_ANSWER",
  "ESSAY",
  "MATCHING",
  "FILL_BLANK",
  "FILE_UPLOAD",
];
const DIFFICULTIES = ["EASY", "MEDIUM", "HARD"];
const BLOOMS = ["REMEMBER", "UNDERSTAND", "APPLY", "ANALYZE", "EVALUATE", "CREATE"];

function formatSec(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

export default function ExamsProctoringStudioPanel({
  campusId,
}: {
  campusId?: string | null;
}) {
  const { locale, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const isAr = locale === "ar";

  const [activeTab, setActiveTab] = useState<"bank" | "builder" | "monitor" | "grading">("bank");
  const [banner, setBanner] = useState<{ kind: "ok" | "err" | "info"; text: string } | null>(null);
  const [previewDoc, setPreviewDoc] = useState<PreviewableDocument | null>(null);

  // Reference catalogs
  const [subjects, setSubjects] = useState<SubjectOpt[]>([]);
  const [grades, setGrades] = useState<GradeOpt[]>([]);
  const [sections, setSections] = useState<SectionOpt[]>([]);
  const [categories, setCategories] = useState<CategoryOpt[]>([]);

  // Tab 1: Question Bank state
  const [questions, setQuestions] = useState<QuestionItem[]>([]);
  const [qbLoading, setQbLoading] = useState(false);
  const [qbSubject, setQbSubject] = useState("");
  const [qbGrade, setQbGrade] = useState("");
  const [qbDifficulty, setQbDifficulty] = useState("");
  const [qbBlooms, setQbBlooms] = useState("");
  const [qbType, setQbType] = useState("");
  const [qbSearch, setQbSearch] = useState("");
  const [qModalOpen, setQModalOpen] = useState(false);
  const [editingQ, setEditingQ] = useState<QuestionItem | null>(null);
  const [qBusy, setQBusy] = useState(false);
  const [qForm, setQForm] = useState({
    subject_id: "",
    grade_id: "",
    question_type: "MCQ",
    difficulty: "MEDIUM",
    blooms_level: "UNDERSTAND",
    default_marks: "2",
    prompt_en: "",
    prompt_ar: "",
    optA_en: "",
    optA_ar: "",
    optB_en: "",
    optB_ar: "",
    optC_en: "",
    optC_ar: "",
    optD_en: "",
    optD_ar: "",
    correct_key: "A",
    tf_value: "true",
    fill_accepted: "",
    rubric_text: "Conceptual accuracy|دقة المفاهيم|3\nClarity & examples|الوضوح والأمثلة|2",
  });
  const [xlsxOpen, setXlsxOpen] = useState(false);
  const [xlsxSubjectId, setXlsxSubjectId] = useState("");
  const [xlsxGradeId, setXlsxGradeId] = useState("");
  const [xlsxFile, setXlsxFile] = useState<File | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<{ kind: "question" | "template"; id: string; label: string } | null>(null);

  // Tab 2: Dual-Mode Create Exam (Manual/Bank vs AI Multi-Exam Generator)
  const [builderMode, setBuilderMode] = useState<"manual" | "ai">("ai");
  const [templates, setTemplates] = useState<ExamTemplateItem[]>([]);
  const [selectedBankIds, setSelectedBankIds] = useState<string[]>([]);
  const [manualForm, setManualForm] = useState({
    subject_id: "",
    grade_id: "",
    title_en: "",
    title_ar: "",
    duration_minutes: "60",
    num_versions: "2",
    grading_category_id: "",
    require_fullscreen: true,
    block_copy_paste: true,
    max_tab_switches: "3",
    shuffle_questions: true,
    shuffle_options: true,
  });
  const [aiForm, setAiForm] = useState({
    subject_id: "",
    grade_id: "",
    title_en: "",
    title_ar: "",
    topics_csv: "",
    syllabus_text: "",
    num_versions: "3",
    language: "bilingual" as "ar" | "en" | "bilingual",
    duration_minutes: "60",
    grading_category_id: "",
    save_to_bank: true,
    mix: [
      { question_type: "MCQ", difficulty: "EASY", count: 3, marks: 2 },
      { question_type: "MCQ", difficulty: "MEDIUM", count: 2, marks: 2 },
      { question_type: "TRUE_FALSE", difficulty: "EASY", count: 2, marks: 1 },
      { question_type: "ESSAY", difficulty: "HARD", count: 1, marks: 5 },
    ],
  });
  const [aiBusy, setAiBusy] = useState(false);
  const [aiPreviewResult, setAiPreviewResult] = useState<{
    notice_en: string;
    notice_ar: string;
    generation_source: string;
    versions: Array<{
      id?: string;
      version_code: string;
      title_en: string;
      title_ar: string;
      total_marks: number;
      questions: TemplateQuestion[];
    }>;
  } | null>(null);
  const [aiPreviewVerIdx, setAiPreviewVerIdx] = useState(0);

  // Tab 3: Sessions & Live Proctor Monitor
  const [sessions, setSessions] = useState<ExamSessionItem[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState("");
  const [monitorData, setMonitorData] = useState<{
    session: ExamSessionItem;
    summary: { total_attempts: number; in_progress: number; flagged: number; submitted: number; graded: number; high_risk: number };
    students: MonitorStudent[];
  } | null>(null);
  const [drawerStudent, setDrawerStudent] = useState<MonitorStudent | null>(null);
  const [schedModalOpen, setSchedModalOpen] = useState(false);
  const [schedBusy, setSchedBusy] = useState(false);
  const [schedForm, setSchedForm] = useState({
    template_id: "",
    subject_id: "",
    program_grade_id: "",
    section_id: "",
    title_en: "",
    title_ar: "",
    window_start_at: new Date().toISOString().slice(0, 16),
    window_end_at: new Date(Date.now() + 7200_000).toISOString().slice(0, 16),
    late_entry_cutoff_at: "",
    duration_minutes: "60",
    grading_category_id: "",
    require_fullscreen: true,
    block_copy_paste: true,
    max_tab_switches: "3",
    webcam_interval_sec: "0",
    status: "OPEN",
  });
  const [warnTarget, setWarnTarget] = useState<MonitorStudent | null>(null);
  const [warnMessage, setWarnMessage] = useState("");

  // Tab 4: Grading Queue
  const [gradingQueue, setGradingQueue] = useState<GradingQueueItem[]>([]);
  const [gradingOnlyPending, setGradingOnlyPending] = useState(true);
  const [selectedGradeItem, setSelectedGradeItem] = useState<GradingQueueItem | null>(null);
  const [gradeScoreInput, setGradeScoreInput] = useState("");
  const [gradeFeedbackInput, setGradeFeedbackInput] = useState("");
  const [gradeRubricPicks, setGradeRubricPicks] = useState<Record<number, number>>({});
  const [gradeBusy, setGradeBusy] = useState(false);

  const loadRefs = useCallback(async () => {
    try {
      const [subjs, progs, secs, catsRes] = await Promise.all([
        clientApiFetch<SubjectOpt[]>("/api/v1/academics/subjects").catch(() => []),
        clientApiFetch<GradeOpt[]>("/api/v1/academics/programs").catch(() => []),
        clientApiFetch<SectionOpt[]>("/api/v1/academics/sections").catch(() => []),
        clientApiFetch<{ categories: CategoryOpt[] }>("/api/v1/academics/gradebook/categories").catch(() => ({ categories: [] })),
      ]);
      setSubjects(Array.isArray(subjs) ? subjs : []);
      setGrades(Array.isArray(progs) ? progs : []);
      setSections(Array.isArray(secs) ? secs : []);
      setCategories(catsRes?.categories || []);
    } catch {
      // ignore initial ref errors
    }
  }, []);

  const loadQuestionBank = useCallback(async () => {
    setQbLoading(true);
    try {
      const qs = new URLSearchParams();
      if (campusId) qs.set("campus_id", campusId);
      if (qbSubject) qs.set("subject_id", qbSubject);
      if (qbGrade) qs.set("grade_id", qbGrade);
      if (qbDifficulty) qs.set("difficulty", qbDifficulty);
      if (qbBlooms) qs.set("blooms_level", qbBlooms);
      if (qbType) qs.set("question_type", qbType);
      if (qbSearch.trim()) qs.set("q", qbSearch.trim());
      const rows = await clientApiFetch<QuestionItem[]>(`/api/v1/remote-exams/question-bank?${qs.toString()}`);
      setQuestions(Array.isArray(rows) ? rows : []);
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to load question bank" });
    } finally {
      setQbLoading(false);
    }
  }, [campusId, qbSubject, qbGrade, qbDifficulty, qbBlooms, qbType, qbSearch]);

  const loadTemplates = useCallback(async () => {
    try {
      const qs = new URLSearchParams();
      if (campusId) qs.set("campus_id", campusId);
      const rows = await clientApiFetch<ExamTemplateItem[]>(`/api/v1/remote-exams/templates?${qs.toString()}`);
      setTemplates(Array.isArray(rows) ? rows : []);
    } catch {
      // ignore
    }
  }, [campusId]);

  const loadSessions = useCallback(async () => {
    try {
      const qs = new URLSearchParams();
      if (campusId) qs.set("campus_id", campusId);
      const rows = await clientApiFetch<ExamSessionItem[]>(`/api/v1/remote-exams/sessions?${qs.toString()}`);
      const list = Array.isArray(rows) ? rows : [];
      setSessions(list);
      if (!selectedSessionId && list.length > 0) {
        setSelectedSessionId(list[0].id);
      }
    } catch {
      // ignore
    }
  }, [campusId, selectedSessionId]);

  const loadMonitor = useCallback(async (sid: string) => {
    if (!sid) return;
    try {
      const data = await clientApiFetch<{
        session: ExamSessionItem;
        summary: { total_attempts: number; in_progress: number; flagged: number; submitted: number; graded: number; high_risk: number };
        students: MonitorStudent[];
      }>(`/api/v1/remote-exams/sessions/${sid}/monitor`);
      setMonitorData(data);
      if (drawerStudent) {
        const refreshed = data.students.find((s) => s.attempt_id === drawerStudent.attempt_id);
        if (refreshed) setDrawerStudent(refreshed);
      }
    } catch {
      // ignore transient monitor errors
    }
  }, [drawerStudent]);

  const loadGradingQueue = useCallback(async () => {
    try {
      const qs = new URLSearchParams();
      if (campusId) qs.set("campus_id", campusId);
      qs.set("only_pending", String(gradingOnlyPending));
      const rows = await clientApiFetch<GradingQueueItem[]>(`/api/v1/remote-exams/grading-queue?${qs.toString()}`);
      const list = Array.isArray(rows) ? rows : [];
      setGradingQueue(list);
      if (list.length > 0 && (!selectedGradeItem || !list.some((i) => i.answer_id === selectedGradeItem.answer_id))) {
        const first = list[0];
        setSelectedGradeItem(first);
        setGradeScoreInput(first.manual_score !== null ? String(first.manual_score) : "");
        setGradeFeedbackInput(first.grader_feedback || "");
        setGradeRubricPicks({});
      } else if (list.length === 0) {
        setSelectedGradeItem(null);
      }
    } catch {
      // ignore
    }
  }, [campusId, gradingOnlyPending, selectedGradeItem]);

  useEffect(() => {
    loadRefs();
    loadQuestionBank();
    loadTemplates();
    loadSessions();
  }, [loadRefs, loadQuestionBank, loadTemplates, loadSessions]);

  useEffect(() => {
    if (activeTab === "grading") loadGradingQueue();
  }, [activeTab, loadGradingQueue]);

  // Live 10s polling on Monitor tab
  useEffect(() => {
    if (activeTab !== "monitor" || !selectedSessionId) return;
    loadMonitor(selectedSessionId);
    const id = window.setInterval(() => loadMonitor(selectedSessionId), 10_000);
    return () => window.clearInterval(id);
  }, [activeTab, selectedSessionId, loadMonitor]);

  // Question Bank Create / Update handler
  function openCreateQuestion() {
    setEditingQ(null);
    setQForm({
      subject_id: qbSubject || subjects[0]?.id || "",
      grade_id: qbGrade || "",
      question_type: "MCQ",
      difficulty: "MEDIUM",
      blooms_level: "UNDERSTAND",
      default_marks: "2",
      prompt_en: "",
      prompt_ar: "",
      optA_en: "",
      optA_ar: "",
      optB_en: "",
      optB_ar: "",
      optC_en: "",
      optC_ar: "",
      optD_en: "",
      optD_ar: "",
      correct_key: "A",
      tf_value: "true",
      fill_accepted: "",
      rubric_text: "Conceptual accuracy|دقة المفاهيم|3\nClarity & reasoning|الوضوح وتسلسل الحل|2",
    });
    setQModalOpen(true);
  }

  function openEditQuestion(q: QuestionItem) {
    setEditingQ(q);
    const optMap: Record<string, { en: string; ar: string }> = {};
    for (const o of q.options_json || []) {
      const k = String(o.key || "").toUpperCase();
      optMap[k] = { en: String(o.text_en || ""), ar: String(o.text_ar || "") };
    }
    const corr = q.correct_answer_json || {};
    const selKey = Array.isArray(corr.selected)
      ? corr.selected.join(",")
      : String(corr.selected || corr.correct || "A");
    const rubricStr = (q.rubric_json || [])
      .map((r) => `${r.criterion_en}|${r.criterion_ar}|${r.max_points}`)
      .join("\n");
    setQForm({
      subject_id: q.subject_id,
      grade_id: q.grade_id || "",
      question_type: q.question_type,
      difficulty: q.difficulty,
      blooms_level: q.blooms_level,
      default_marks: String(q.default_marks),
      prompt_en: q.prompt_en,
      prompt_ar: q.prompt_ar,
      optA_en: optMap.A?.en || "",
      optA_ar: optMap.A?.ar || "",
      optB_en: optMap.B?.en || "",
      optB_ar: optMap.B?.ar || "",
      optC_en: optMap.C?.en || "",
      optC_ar: optMap.C?.ar || "",
      optD_en: optMap.D?.en || "",
      optD_ar: optMap.D?.ar || "",
      correct_key: selKey,
      tf_value: corr.value === false ? "false" : "true",
      fill_accepted: Array.isArray(corr.blanks) ? String(corr.blanks.flat().join("|")) : "",
      rubric_text: rubricStr,
    });
    setQModalOpen(true);
  }

  async function saveQuestion() {
    setQBusy(true);
    try {
      const opts: Array<Record<string, unknown>> = [];
      if (qForm.question_type === "MCQ" || qForm.question_type === "MULTI_SELECT") {
        ([
          ["A", qForm.optA_en, qForm.optA_ar],
          ["B", qForm.optB_en, qForm.optB_ar],
          ["C", qForm.optC_en, qForm.optC_ar],
          ["D", qForm.optD_en, qForm.optD_ar],
        ] as const).forEach(([k, en, ar]) => {
          if (en.trim() || ar.trim()) {
            opts.push({ key: k, text_en: en.trim() || ar.trim(), text_ar: ar.trim() || en.trim() });
          }
        });
      }
      let correctJson: Record<string, unknown> = {};
      if (qForm.question_type === "MCQ") {
        correctJson = { selected: qForm.correct_key.trim().toUpperCase() || "A" };
      } else if (qForm.question_type === "MULTI_SELECT") {
        correctJson = {
          selected: qForm.correct_key
            .split(",")
            .map((s) => s.trim().toUpperCase())
            .filter(Boolean),
          partial_credit: true,
        };
      } else if (qForm.question_type === "TRUE_FALSE") {
        correctJson = { value: qForm.tf_value === "true" };
      } else if (qForm.question_type === "FILL_BLANK") {
        correctJson = {
          blanks: [
            qForm.fill_accepted
              .split("|")
              .map((s) => s.trim())
              .filter(Boolean),
          ],
        };
      }

      const rubricJson = qForm.rubric_text
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean)
        .map((line) => {
          const [en, ar, pts] = line.split("|");
          return {
            criterion_en: (en || "").trim(),
            criterion_ar: (ar || en || "").trim(),
            max_points: Number(pts) || 1,
          };
        });

      const body = {
        campus_id: campusId || null,
        subject_id: qForm.subject_id,
        grade_id: qForm.grade_id || null,
        question_type: qForm.question_type,
        difficulty: qForm.difficulty,
        blooms_level: qForm.blooms_level,
        default_marks: Number(qForm.default_marks) || 2,
        prompt_en: qForm.prompt_en.trim() || qForm.prompt_ar.trim(),
        prompt_ar: qForm.prompt_ar.trim() || qForm.prompt_en.trim(),
        options_json: opts,
        correct_answer_json: correctJson,
        rubric_json: ["ESSAY", "SHORT_ANSWER", "FILE_UPLOAD"].includes(qForm.question_type) ? rubricJson : [],
      };
      if (editingQ) {
        await clientApiFetch(`/api/v1/remote-exams/question-bank/${editingQ.id}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
      } else {
        await clientApiFetch("/api/v1/remote-exams/question-bank", {
          method: "POST",
          body: JSON.stringify(body),
        });
      }
      setQModalOpen(false);
      setBanner({ kind: "ok", text: isAr ? "تم حفظ السؤال في بنك الأسئلة." : "Question saved to Question Bank." });
      await loadQuestionBank();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Save failed" });
    } finally {
      setQBusy(false);
    }
  }

  async function handleXlsxUpload() {
    if (!xlsxFile || !xlsxSubjectId) return;
    setQBusy(true);
    try {
      const fd = new FormData();
      fd.append("subject_id", xlsxSubjectId);
      if (xlsxGradeId) fd.append("grade_id", xlsxGradeId);
      if (campusId) fd.append("campus_id", campusId);
      fd.append("file", xlsxFile);
      const res = await fetch("/api/v1/remote-exams/question-bank/import-xlsx", {
        method: "POST",
        credentials: "include",
        headers: { "X-Requested-With": "school-erp-web" },
        body: fd,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "Import failed");
      setXlsxOpen(false);
      setXlsxFile(null);
      setBanner({
        kind: "ok",
        text: isAr
          ? `تم استيراد ${data.imported_count} سؤال بنجاح (أخطاء: ${data.error_count}).`
          : `Imported ${data.imported_count} questions successfully (${data.error_count} errors).`,
      });
      await loadQuestionBank();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "XLSX import failed" });
    } finally {
      setQBusy(false);
    }
  }

  async function handleSyllabusPdfExtract(file: File) {
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await fetch("/api/v1/remote-exams/extract-pdf-text", {
        method: "POST",
        credentials: "include",
        headers: { "X-Requested-With": "school-erp-web" },
        body: fd,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || "PDF extraction failed");
      setAiForm((f) => ({ ...f, syllabus_text: data.extracted_text || "" }));
      setBanner({
        kind: "info",
        text: isAr
          ? `تم استخراج ${data.char_count} حرف من ملف المنهج PDF.`
          : `Extracted ${data.char_count} characters from syllabus PDF.`,
      });
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "PDF extract error" });
    }
  }

  async function handleGenerateAiPreview(saveImmediately: boolean) {
    if (!aiForm.subject_id) {
      setBanner({ kind: "err", text: isAr ? "اختر المادة الدراسية أولاً." : "Select a subject first." });
      return;
    }
    setAiBusy(true);
    try {
      const res = await clientApiFetch<{
        notice_en: string;
        notice_ar: string;
        generation_source: string;
        templates: Array<{
          id?: string;
          version_code: string;
          title_en: string;
          title_ar: string;
          total_marks: number;
          questions: TemplateQuestion[];
        }>;
      }>("/api/v1/remote-exams/generate-ai", {
        method: "POST",
        body: JSON.stringify({
          campus_id: campusId || null,
          subject_id: aiForm.subject_id,
          grade_id: aiForm.grade_id || null,
          title_en: aiForm.title_en.trim() || null,
          title_ar: aiForm.title_ar.trim() || null,
          topics_or_unit_ids: aiForm.topics_csv
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
          syllabus_text: aiForm.syllabus_text.trim() || null,
          question_mix: aiForm.mix,
          num_versions: Number(aiForm.num_versions) || 2,
          language: aiForm.language,
          duration_minutes: Number(aiForm.duration_minutes) || 60,
          grading_category_id: aiForm.grading_category_id || null,
          save_templates: saveImmediately,
          save_to_bank: saveImmediately && aiForm.save_to_bank,
        }),
      });
      setAiPreviewResult({
        notice_en: res.notice_en,
        notice_ar: res.notice_ar,
        generation_source: res.generation_source,
        versions: res.templates || [],
      });
      setAiPreviewVerIdx(0);
      setBanner({ kind: "ok", text: isAr ? res.notice_ar : res.notice_en });
      if (saveImmediately) {
        await loadTemplates();
        await loadQuestionBank();
      }
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "AI generation failed" });
    } finally {
      setAiBusy(false);
    }
  }

  async function saveEditedPreviewVersions() {
    if (!aiPreviewResult || !aiForm.subject_id) return;
    setAiBusy(true);
    try {
      const savedTemplates: ExamTemplateItem[] = [];
      for (const ver of aiPreviewResult.versions) {
        const res = await clientApiFetch<ExamTemplateItem>("/api/v1/remote-exams/templates", {
          method: "POST",
          body: JSON.stringify({
            campus_id: campusId || null,
            subject_id: aiForm.subject_id,
            grade_id: aiForm.grade_id || null,
            title_en: ver.title_en,
            title_ar: ver.title_ar,
            generation_mode: "AI_GENERATED",
            version_code: ver.version_code,
            num_versions: 1,
            duration_minutes: Number(aiForm.duration_minutes) || 60,
            grading_category_id: aiForm.grading_category_id || null,
            questions: ver.questions.map((q, idx) => ({
              question_id: q.question_id || null,
              sequence_order: idx + 1,
              marks: Number(q.marks) || 2,
              question_type: q.question_type,
              prompt_en: q.prompt_en,
              prompt_ar: q.prompt_ar,
              options_json: q.options_json || [],
              correct_answer_json: q.correct_answer_json || {},
              rubric_json: q.rubric_json || [],
              difficulty: q.difficulty || "MEDIUM",
              blooms_level: q.blooms_level || "UNDERSTAND",
            })),
          }),
        });
        savedTemplates.push(res);
      }
      setAiPreviewResult((prev) =>
        prev
          ? {
              ...prev,
              versions: prev.versions.map((v, i) => ({ ...v, id: savedTemplates[i]?.id || v.id })),
            }
          : null,
      );
      setBanner({
        kind: "ok",
        text: isAr
          ? `تم حفظ ${savedTemplates.length} نماذج اختبار بنجاح.`
          : `Saved ${savedTemplates.length} exam template version(s) successfully.`,
      });
      await loadTemplates();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to save templates" });
    } finally {
      setAiBusy(false);
    }
  }

  async function saveManualTemplate() {
    if (!manualForm.subject_id || selectedBankIds.length === 0) {
      setBanner({
        kind: "err",
        text: isAr
          ? "اختر المادة الدراسية وحدد سؤالاً واحداً على الأقل من بنك الأسئلة."
          : "Select a subject and choose at least one question from the Question Bank.",
      });
      return;
    }
    setAiBusy(true);
    try {
      await clientApiFetch("/api/v1/remote-exams/templates", {
        method: "POST",
        body: JSON.stringify({
          campus_id: campusId || null,
          subject_id: manualForm.subject_id,
          grade_id: manualForm.grade_id || null,
          title_en: manualForm.title_en.trim() || "Custom Exam",
          title_ar: manualForm.title_ar.trim() || manualForm.title_en.trim() || "اختبار مخصص",
          generation_mode: "MANUAL",
          num_versions: Number(manualForm.num_versions) || 1,
          duration_minutes: Number(manualForm.duration_minutes) || 60,
          shuffle_questions: manualForm.shuffle_questions,
          shuffle_options: manualForm.shuffle_options,
          grading_category_id: manualForm.grading_category_id || null,
          proctoring_config_json: {
            require_fullscreen: manualForm.require_fullscreen,
            block_copy_paste: manualForm.block_copy_paste,
            max_tab_switches: Number(manualForm.max_tab_switches) || 3,
            webcam_interval_sec: 0,
            ip_lock: false,
          },
          bank_question_ids: selectedBankIds,
        }),
      });
      setSelectedBankIds([]);
      setBanner({ kind: "ok", text: isAr ? "تم إنشاء قالب الاختبار بنجاح." : "Exam template created successfully." });
      await loadTemplates();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Template creation failed" });
    } finally {
      setAiBusy(false);
    }
  }

  function previewTemplatePdf(tpl: { id?: string; title_en: string; title_ar: string; version_code: string }, mode: "student" | "answer_key") {
    if (!tpl.id) return;
    setPreviewDoc({
      id: `${tpl.id}-${mode}`,
      title_en: `${tpl.title_en} (${mode === "answer_key" ? "Answer Key" : "Student Paper"})`,
      title_ar: `${tpl.title_ar} (${mode === "answer_key" ? "نموذج الإجابة" : "ورقة الاختبار"})`,
      mime_type: "application/pdf",
      original_filename: `exam_${tpl.version_code}_${mode}.pdf`,
      is_downloadable: true,
      stream_url: `/api/v1/remote-exams/templates/${tpl.id}/pdf?mode=${mode}&lang=${isAr ? "ar" : "en"}`,
    });
  }

  async function handleScheduleSession() {
    setSchedBusy(true);
    try {
      const tpl = templates.find((t) => t.id === schedForm.template_id);
      const versionMap: Record<string, string> = {};
      if (tpl?.parent_group_id) {
        templates
          .filter((t) => t.parent_group_id === tpl.parent_group_id)
          .forEach((t) => {
            versionMap[t.version_code] = t.id;
          });
      }
      const created = await clientApiFetch<{ id: string }>("/api/v1/remote-exams/sessions", {
        method: "POST",
        body: JSON.stringify({
          campus_id: campusId || null,
          template_id: schedForm.template_id || null,
          subject_id: schedForm.subject_id || tpl?.subject_id || null,
          program_grade_id: schedForm.program_grade_id || tpl?.grade_id || null,
          section_id: schedForm.section_id || null,
          title_en: schedForm.title_en.trim() || tpl?.title_en || "Online Exam Session",
          title_ar: schedForm.title_ar.trim() || tpl?.title_ar || "جلسة اختبار إلكتروني",
          window_start_at: new Date(schedForm.window_start_at).toISOString(),
          window_end_at: new Date(schedForm.window_end_at).toISOString(),
          late_entry_cutoff_at: schedForm.late_entry_cutoff_at
            ? new Date(schedForm.late_entry_cutoff_at).toISOString()
            : null,
          duration_minutes: Number(schedForm.duration_minutes) || 60,
          grading_category_id: schedForm.grading_category_id || tpl?.grading_category_id || null,
          version_code: Object.keys(versionMap).length > 1 ? "MULTI" : tpl?.version_code || "A",
          version_template_map_json: versionMap,
          proctoring_config_json: {
            require_fullscreen: schedForm.require_fullscreen,
            block_copy_paste: schedForm.block_copy_paste,
            max_tab_switches: Number(schedForm.max_tab_switches) || 3,
            webcam_interval_sec: Number(schedForm.webcam_interval_sec) || 0,
            ip_lock: false,
          },
          status: schedForm.status,
        }),
      });
      setSchedModalOpen(false);
      setBanner({ kind: "ok", text: isAr ? "تمت جدولة جلسة الاختبار بنجاح." : "Exam session scheduled." });
      await loadSessions();
      setSelectedSessionId(created.id);
      setActiveTab("monitor");
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to schedule session" });
    } finally {
      setSchedBusy(false);
    }
  }

  async function handleProctorAction(attemptId: string, action: "extend" | "force_submit") {
    try {
      if (action === "extend") {
        await clientApiFetch(`/api/v1/remote-exams/attempts/${attemptId}/extend-time`, {
          method: "POST",
          body: JSON.stringify({ extra_minutes: 10, reason: "Proctor extension" }),
        });
        setBanner({ kind: "ok", text: isAr ? "تم تمديد الوقت +10 دقائق للطالب." : "Extended student timer by +10 minutes." });
      } else {
        await clientApiFetch(`/api/v1/remote-exams/attempts/${attemptId}/force-submit`, { method: "POST" });
        setBanner({ kind: "info", text: isAr ? "تم تسليم المحاولة إجبارياً وتصحيحها آلياً." : "Attempt force-submitted and auto-graded." });
      }
      if (selectedSessionId) await loadMonitor(selectedSessionId);
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Action failed" });
    }
  }

  async function handleSendWarn() {
    if (!warnTarget || !warnMessage.trim()) return;
    try {
      await clientApiFetch(`/api/v1/remote-exams/attempts/${warnTarget.attempt_id}/warn`, {
        method: "POST",
        body: JSON.stringify({ message_en: warnMessage.trim(), message_ar: warnMessage.trim() }),
      });
      setWarnTarget(null);
      setWarnMessage("");
      setBanner({ kind: "ok", text: isAr ? "تم إرسال تحذير المراقب للطالب." : "Proctor warning delivered to student." });
      if (selectedSessionId) await loadMonitor(selectedSessionId);
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Warning failed" });
    }
  }

  async function handleSyncSessionToGradebook(sessionId: string) {
    try {
      const res = await clientApiFetch<{ synced_count: number }>("/api/v1/academics/gradebook/sync-source", {
        method: "POST",
        body: JSON.stringify({ source_type: "REMOTE_EXAM", source_id: sessionId, campus_id: campusId || null }),
      });
      setBanner({
        kind: "ok",
        text: isAr
          ? `تمت مزامنة ${res.synced_count} درجة بنجاح إلى سجل الدرجات الموزون.`
          : `Synced ${res.synced_count} student score(s) to the Weighted Gradebook.`,
      });
      if (selectedSessionId) await loadMonitor(selectedSessionId);
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Sync failed" });
    }
  }

  async function handlePublishResults(sessionId: string) {
    try {
      await clientApiFetch(`/api/v1/remote-exams/sessions/${sessionId}/publish-results`, { method: "POST" });
      setBanner({ kind: "ok", text: isAr ? "تم نشر نتائج الاختبار لبوابة الطالب وولي الأمر." : "Exam results published to Student & Parent Portal." });
      await loadSessions();
      if (selectedSessionId) await loadMonitor(selectedSessionId);
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Publish failed" });
    }
  }

  async function handleSaveManualGrade() {
    if (!selectedGradeItem) return;
    setGradeBusy(true);
    try {
      const rubricScores = (selectedGradeItem.rubric_json || []).map((r, i) => ({
        criterion_en: r.criterion_en,
        criterion_ar: r.criterion_ar,
        awarded: gradeRubricPicks[i] ?? 0,
        max_points: r.max_points,
      }));
      await clientApiFetch(`/api/v1/remote-exams/attempts/${selectedGradeItem.attempt_id}/grade-answer`, {
        method: "POST",
        body: JSON.stringify({
          template_question_id: selectedGradeItem.template_question_id,
          manual_score: Number(gradeScoreInput) || 0,
          grader_feedback: gradeFeedbackInput.trim() || null,
          rubric_scores_json: rubricScores,
        }),
      });
      setBanner({ kind: "ok", text: isAr ? "تم حفظ الدرجة وإعادة احتساب المجموع." : "Manual score saved and attempt total recomputed." });
      await loadGradingQueue();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to save grade" });
    } finally {
      setGradeBusy(false);
    }
  }

  const filteredSections = useMemo(() => {
    if (!schedForm.program_grade_id) return sections;
    return sections.filter((s) => s.program_grade_id === schedForm.program_grade_id);
  }, [sections, schedForm.program_grade_id]);

  return (
    <div className="space-y-5" dir={isAr ? "rtl" : "ltr"}>
      {/* Header & Tabs */}
      <div className="rounded-2xl border border-slate-200 bg-gradient-to-r from-slate-900 via-blue-950 to-indigo-950 p-5 text-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1 text-[11px] font-bold uppercase tracking-wide text-sky-200">
              {isAr ? "الذكاء الاصطناعي والمراقبة المباشرة" : "AI Exam Generator & Live Proctoring"}
            </div>
            <h2 className="mt-2 text-xl font-extrabold">
              {isAr ? "استوديو الاختبارات الإلكترونية والمراقبة المباشرة" : "Online Exams, AI Generator & Proctoring Studio"}
            </h2>
            <p className="mt-1 text-xs text-slate-300">
              {isAr
                ? "بنك الأسئلة، إنشاء اختبارات متعددة النماذج (أ/ب/ج) يدوياً أو بالذكاء الاصطناعي، المراقبة الحية، والتصحيح بالمعايير."
                : "Question Bank, Dual-Mode Manual & AI Multi-Version Exam Generator (A/B/C), Live Proctor Monitor, and Rubric Grading Queue."}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {(
              [
                ["bank", "Question Bank", "بنك الأسئلة", questions.length],
                ["builder", "Create Exam (Manual / AI)", "إنشاء اختبار (يدوي / ذكاء اصطناعي)", templates.length],
                ["monitor", "Sessions & Live Proctor", "الجلسات والمراقبة الحية", sessions.length],
                ["grading", "Grading Queue", "طابور التصحيح اليدوي", gradingQueue.length],
              ] as const
            ).map(([id, en, ar, count]) => (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                className={`rounded-xl px-3.5 py-2 text-xs font-bold transition ${
                  activeTab === id
                    ? "bg-white text-slate-900 shadow"
                    : "bg-white/10 text-white hover:bg-white/20"
                }`}
              >
                {isAr ? ar : en}{" "}
                <span className="ms-1 rounded-full bg-slate-900/15 px-1.5 py-0.5 text-[10px]">{count}</span>
              </button>
            ))}
          </div>
        </div>
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between rounded-xl border px-4 py-2.5 text-xs font-semibold ${
            banner.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : banner.kind === "info"
                ? "border-sky-200 bg-sky-50 text-sky-800"
                : "border-rose-200 bg-rose-50 text-rose-800"
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="px-2 font-bold">✕</button>
        </div>
      )}

      {/* ============================================================
          TAB 1: QUESTION BANK
      ============================================================ */}
      {activeTab === "bank" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={qbSubject}
                onChange={(e) => setQbSubject(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              >
                <option value="">{terms.allSubjects}</option>
                {subjects.map((s) => (
                  <option key={s.id} value={s.id}>
                    {isAr ? s.name_ar : s.name_en} ({s.code})
                  </option>
                ))}
              </select>
              <select
                value={qbGrade}
                onChange={(e) => setQbGrade(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              >
                <option value="">{terms.allPrograms}</option>
                {grades.map((g) => (
                  <option key={g.id} value={g.id}>
                    {isAr ? g.name_ar : g.name_en}
                  </option>
                ))}
              </select>
              <select
                value={qbType}
                onChange={(e) => setQbType(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              >
                <option value="">{isAr ? "كل الأنواع" : "All Types"}</option>
                {QUESTION_TYPES.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
              <select
                value={qbDifficulty}
                onChange={(e) => setQbDifficulty(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              >
                <option value="">{isAr ? "كل المستويات" : "All Difficulty"}</option>
                {DIFFICULTIES.map((d) => (
                  <option key={d} value={d}>{d}</option>
                ))}
              </select>
              <select
                value={qbBlooms}
                onChange={(e) => setQbBlooms(e.target.value)}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              >
                <option value="">{isAr ? "تصنيف بلوم" : "Bloom's Level"}</option>
                {BLOOMS.map((b) => (
                  <option key={b} value={b}>{b}</option>
                ))}
              </select>
              <input
                value={qbSearch}
                onChange={(e) => setQbSearch(e.target.value)}
                placeholder={isAr ? "بحث في نص السؤال..." : "Search question text..."}
                className="rounded-xl border border-slate-200 px-3 py-2 text-xs"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => {
                  setXlsxSubjectId(qbSubject || subjects[0]?.id || "");
                  setXlsxGradeId(qbGrade || "");
                  setXlsxOpen(true);
                }}
                className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100"
              >
                📥 {isAr ? "استيراد XLSX" : "Import XLSX"}
              </button>
              <button
                type="button"
                onClick={openCreateQuestion}
                className="rounded-xl bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-blue-700"
              >
                + {isAr ? "إضافة سؤال جديد" : "New Question"}
              </button>
            </div>
          </div>

          {qbLoading ? (
            <div className="rounded-2xl border bg-white p-8 text-center text-xs text-slate-500">
              {isAr ? "جاري تحميل بنك الأسئلة..." : "Loading question bank..."}
            </div>
          ) : questions.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="بنك الأسئلة فارغ حالياً"
              titleEn="Question Bank is empty"
              descAr="أضف أسئلة يدوياً أو استوردها من Excel لبناء اختبارات متعددة النماذج."
              descEn="Add questions manually or import via XLSX to build multi-version exams."
              ctaLabelAr="إضافة سؤال جديد"
              ctaLabelEn="Add Question"
              onAdd={openCreateQuestion}
            />
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              {questions.map((q) => (
                <div
                  key={q.id}
                  className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs transition hover:border-blue-300"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-bold">
                      <span className="rounded-full bg-blue-100 px-2 py-0.5 text-blue-800">{q.question_type}</span>
                      <span
                        className={`rounded-full px-2 py-0.5 ${
                          q.difficulty === "HARD"
                            ? "bg-rose-100 text-rose-800"
                            : q.difficulty === "MEDIUM"
                              ? "bg-amber-100 text-amber-800"
                              : "bg-emerald-100 text-emerald-800"
                        }`}
                      >
                        {q.difficulty}
                      </span>
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-700">{q.blooms_level}</span>
                      <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-indigo-700">
                        {q.default_marks} {isAr ? "درجة" : "pts"}
                      </span>
                    </div>
                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => openEditQuestion(q)}
                        className="rounded-lg border px-2 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-50"
                      >
                        {isAr ? "تعديل" : "Edit"}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setDeleteTarget({
                            kind: "question",
                            id: q.id,
                            label: (isAr ? q.prompt_ar : q.prompt_en).slice(0, 50),
                          })
                        }
                        className="rounded-lg border border-rose-200 px-2 py-1 text-[11px] font-semibold text-rose-600 hover:bg-rose-50"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </div>
                  </div>
                  <p className="mt-2 text-xs font-semibold text-slate-900">
                    {isAr ? q.prompt_ar : q.prompt_en}
                  </p>
                  <div className="mt-2 flex flex-wrap items-center justify-between text-[11px] text-slate-500">
                    <span>
                      {isAr ? q.subject_name_ar : q.subject_name_en}
                      {q.grade_name_en ? ` · ${isAr ? q.grade_name_ar : q.grade_name_en}` : ""}
                    </span>
                    {q.options_json?.length > 0 && (
                      <span>{q.options_json.length} {isAr ? "خيارات" : "options"}</span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ============================================================
          TAB 2: DUAL-MODE CREATE EXAM (MANUAL/BANK OR AI MULTI-VERSION)
      ============================================================ */}
      {activeTab === "builder" && (
        <div className="space-y-5">
          {/* Dual Mode Switcher */}
          <div className="grid gap-3 md:grid-cols-2">
            <button
              type="button"
              onClick={() => setBuilderMode("manual")}
              className={`rounded-2xl border-2 p-4 text-start transition ${
                builderMode === "manual"
                  ? "border-blue-600 bg-blue-50/70 shadow-sm"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <div className="text-xs font-extrabold text-blue-700">
                {isAr ? "الخيار 1 · البناء اليدوي / بنك الأسئلة" : "Option 1 · Manual / Question Bank Builder"}
              </div>
              <div className="mt-1 text-xs text-slate-600">
                {isAr
                  ? "اختر الأسئلة من بنك الأسئلة وولّد نماذج متكافئة (أ / ب / ج) مع خلط الأسئلة والخيارات."
                  : "Pick curated questions from your Question Bank and auto-generate shuffled versions A / B / C."}
              </div>
            </button>
            <button
              type="button"
              onClick={() => setBuilderMode("ai")}
              className={`rounded-2xl border-2 p-4 text-start transition ${
                builderMode === "ai"
                  ? "border-indigo-600 bg-indigo-50/70 shadow-sm"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <div className="text-xs font-extrabold text-indigo-700">
                ✨ {isAr ? "الخيار 2 · مولّد الاختبارات المتعددة بالذكاء الاصطناعي" : "Option 2 · AI Multi-Exam Generator (A / B / C)"}
              </div>
              <div className="mt-1 text-xs text-slate-600">
                {isAr
                  ? "حدد المادة والصف ومزيج الأسئلة أو ارفع فصل PDF ليولّد الذكاء الاصطناعي (أو مخطط البنك) نماذج متعددة جاهزة للطباعة."
                  : "Choose Subject, Grade, Difficulty mix, or upload a chapter PDF to generate distinct versions A/B/C ready to edit & print."}
              </div>
            </button>
          </div>

          {builderMode === "manual" ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
              <div className="grid gap-3 md:grid-cols-4">
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "المادة" : "Subject"} *</label>
                  <select
                    value={manualForm.subject_id}
                    onChange={(e) => {
                      setManualForm({ ...manualForm, subject_id: e.target.value });
                      setQbSubject(e.target.value);
                    }}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  >
                    <option value="">{isAr ? `اختر ${terms.subjectSingular}` : `Select ${terms.subjectSingular}`}</option>
                    {subjects.map((s) => (
                      <option key={s.id} value={s.id}>{isAr ? s.name_ar : s.name_en}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "الصف" : "Grade"}</label>
                  <select
                    value={manualForm.grade_id}
                    onChange={(e) => setManualForm({ ...manualForm, grade_id: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  >
                    <option value="">{terms.allPrograms}</option>
                    {grades.map((g) => (
                      <option key={g.id} value={g.id}>{isAr ? g.name_ar : g.name_en}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "عنوان الاختبار (EN)" : "Exam Title (EN)"}</label>
                  <input
                    value={manualForm.title_en}
                    onChange={(e) => setManualForm({ ...manualForm, title_en: e.target.value })}
                    placeholder="Midterm Mathematics Exam"
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "عنوان الاختبار (AR)" : "Exam Title (AR)"}</label>
                  <input
                    value={manualForm.title_ar}
                    onChange={(e) => setManualForm({ ...manualForm, title_ar: e.target.value })}
                    placeholder="الاختبار النصفي لمادة الرياضيات"
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  />
                </div>
              </div>
              <div className="grid gap-3 md:grid-cols-4">
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "عدد النماذج (أ/ب/ج)" : "Versions (A/B/C)"}</label>
                  <select
                    value={manualForm.num_versions}
                    onChange={(e) => setManualForm({ ...manualForm, num_versions: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  >
                    <option value="1">1 (A)</option>
                    <option value="2">2 (A, B)</option>
                    <option value="3">3 (A, B, C)</option>
                  </select>
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "المدة (دقيقة)" : "Duration (min)"}</label>
                  <input
                    type="number"
                    value={manualForm.duration_minutes}
                    onChange={(e) => setManualForm({ ...manualForm, duration_minutes: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "فئة سجل الدرجات" : "Gradebook Category"}</label>
                  <select
                    value={manualForm.grading_category_id}
                    onChange={(e) => setManualForm({ ...manualForm, grading_category_id: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  >
                    <option value="">{isAr ? "اختياري" : "Optional"}</option>
                    {categories.map((c) => (
                      <option key={c.id} value={c.id}>{isAr ? c.name_ar : c.name_en} ({c.weight_pct}%)</option>
                    ))}
                  </select>
                </div>
                <div className="flex items-end gap-3 text-xs">
                  <label className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={manualForm.require_fullscreen}
                      onChange={(e) => setManualForm({ ...manualForm, require_fullscreen: e.target.checked })}
                    />
                    {isAr ? "ملء الشاشة" : "Fullscreen"}
                  </label>
                  <label className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={manualForm.block_copy_paste}
                      onChange={(e) => setManualForm({ ...manualForm, block_copy_paste: e.target.checked })}
                    />
                    {isAr ? "منع النسخ" : "No Copy"}
                  </label>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <div className="mb-2 flex items-center justify-between text-xs font-bold">
                  <span>
                    {isAr
                      ? `اختر الأسئلة من بنك الأسئلة (محدد: ${selectedBankIds.length})`
                      : `Select Questions from Question Bank (Selected: ${selectedBankIds.length})`}
                  </span>
                </div>
                <div className="max-h-60 space-y-1.5 overflow-y-auto">
                  {questions.map((q) => {
                    const checked = selectedBankIds.includes(q.id);
                    return (
                      <label
                        key={q.id}
                        className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs ${
                          checked ? "border-blue-500 bg-blue-50" : "border-slate-200 bg-white"
                        }`}
                      >
                        <div className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() =>
                              setSelectedBankIds((prev) =>
                                prev.includes(q.id) ? prev.filter((id) => id !== q.id) : [...prev, q.id],
                              )
                            }
                          />
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold">{q.question_type}</span>
                          <span className="font-medium">{isAr ? q.prompt_ar : q.prompt_en}</span>
                        </div>
                        <span className="shrink-0 font-mono text-[11px] text-slate-500">{q.default_marks} pts</span>
                      </label>
                    );
                  })}
                </div>
              </div>

              <div className="flex justify-end">
                <button
                  type="button"
                  disabled={aiBusy}
                  onClick={saveManualTemplate}
                  className="rounded-xl bg-blue-600 px-5 py-2.5 text-xs font-bold text-white shadow hover:bg-blue-700 disabled:opacity-60"
                >
                  {isAr ? "حفظ قوالب الاختبار" : "Save Exam Template(s)"}
                </button>
              </div>
            </div>
          ) : (
            /* Option 2: AI Multi-Exam Generator */
            <div className="rounded-2xl border border-indigo-200 bg-white p-5 shadow-xs space-y-4">
              <div className="grid gap-3 md:grid-cols-4">
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "المادة الدراسية" : "Subject"} *</label>
                  <select
                    value={aiForm.subject_id}
                    onChange={(e) => setAiForm({ ...aiForm, subject_id: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  >
                    <option value="">{isAr ? `اختر ${terms.subjectSingular}` : `Select ${terms.subjectSingular}`}</option>
                    {subjects.map((s) => (
                      <option key={s.id} value={s.id}>{isAr ? s.name_ar : s.name_en}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "الصف الدراسي" : "Grade"}</label>
                  <select
                    value={aiForm.grade_id}
                    onChange={(e) => setAiForm({ ...aiForm, grade_id: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  >
                    <option value="">{isAr ? "عام" : "General"}</option>
                    {grades.map((g) => (
                      <option key={g.id} value={g.id}>{isAr ? g.name_ar : g.name_en}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "عدد النماذج" : "Versions (A/B/C)"}</label>
                  <select
                    value={aiForm.num_versions}
                    onChange={(e) => setAiForm({ ...aiForm, num_versions: e.target.value })}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  >
                    <option value="2">2 Versions (A, B)</option>
                    <option value="3">3 Versions (A, B, C)</option>
                    <option value="4">4 Versions (A, B, C, D)</option>
                  </select>
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "لغة الاختبار" : "Language"}</label>
                  <select
                    value={aiForm.language}
                    onChange={(e) => setAiForm({ ...aiForm, language: e.target.value as "ar" | "en" | "bilingual" })}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  >
                    <option value="bilingual">{isAr ? "ثنائي اللغة (عربي + إنجليزي)" : "Bilingual (AR + EN)"}</option>
                    <option value="ar">{isAr ? "العربية" : "Arabic"}</option>
                    <option value="en">{isAr ? "الإنجليزية" : "English"}</option>
                  </select>
                </div>
              </div>

              <div className="grid gap-3 md:grid-cols-3">
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "عنوان الاختبار (AR)" : "Exam Title (AR)"}</label>
                  <input
                    value={aiForm.title_ar}
                    onChange={(e) => setAiForm({ ...aiForm, title_ar: e.target.value })}
                    placeholder="الاختبار الفصلي الأول"
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "عنوان الاختبار (EN)" : "Exam Title (EN)"}</label>
                  <input
                    value={aiForm.title_en}
                    onChange={(e) => setAiForm({ ...aiForm, title_en: e.target.value })}
                    placeholder="First Term Assessment"
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">{isAr ? "الموضوعات / الوحدات (مفصولة بفاصلة)" : "Topics / Chapters (comma-separated)"}</label>
                  <input
                    value={aiForm.topics_csv}
                    onChange={(e) => setAiForm({ ...aiForm, topics_csv: e.target.value })}
                    placeholder={isAr ? "الجبر الخطي، الدوال، المصفوفات" : "Linear Algebra, Functions, Matrices"}
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                  />
                </div>
              </div>

              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="text-[11px] font-bold text-slate-600">
                    {isAr ? "نص المنهج / الفصل الدراسي (اختياري أو ارفع PDF)" : "Syllabus / Chapter Reference Text (optional or upload PDF)"}
                  </label>
                  <label className="cursor-pointer rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-100">
                    📄 {isAr ? "استخراج نص من PDF" : "Upload Chapter PDF"}
                    <input
                      type="file"
                      accept=".pdf,application/pdf"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) handleSyllabusPdfExtract(f);
                      }}
                    />
                  </label>
                </div>
                <textarea
                  rows={3}
                  value={aiForm.syllabus_text}
                  onChange={(e) => setAiForm({ ...aiForm, syllabus_text: e.target.value })}
                  placeholder={isAr ? "الصق ملخص الفصل أو الأهداف التعليمية..." : "Paste chapter excerpt or learning objectives..."}
                  className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                />
              </div>

              {/* Question Mix Builder */}
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-slate-700">
                    {isAr ? "مخطط توزيع الأسئلة (النوع × الصعوبة × العدد × الدرجة)" : "Question Blueprint Mix (Type × Difficulty × Count × Marks)"}
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setAiForm((f) => ({
                        ...f,
                        mix: [...f.mix, { question_type: "SHORT_ANSWER", difficulty: "MEDIUM", count: 2, marks: 3 }],
                      }))
                    }
                    className="rounded-lg border bg-white px-2.5 py-1 text-[11px] font-bold text-indigo-700"
                  >
                    + {isAr ? "إضافة صف" : "Add Row"}
                  </button>
                </div>
                {aiForm.mix.map((slot, idx) => (
                  <div key={idx} className="grid grid-cols-5 gap-2">
                    <select
                      value={slot.question_type}
                      onChange={(e) =>
                        setAiForm((f) => ({
                          ...f,
                          mix: f.mix.map((m, i) => (i === idx ? { ...m, question_type: e.target.value } : m)),
                        }))
                      }
                      className="rounded-lg border bg-white px-2 py-1.5 text-xs"
                    >
                      {QUESTION_TYPES.map((t) => (
                        <option key={t} value={t}>{t}</option>
                      ))}
                    </select>
                    <select
                      value={slot.difficulty}
                      onChange={(e) =>
                        setAiForm((f) => ({
                          ...f,
                          mix: f.mix.map((m, i) => (i === idx ? { ...m, difficulty: e.target.value } : m)),
                        }))
                      }
                      className="rounded-lg border bg-white px-2 py-1.5 text-xs"
                    >
                      {DIFFICULTIES.map((d) => (
                        <option key={d} value={d}>{d}</option>
                      ))}
                    </select>
                    <input
                      type="number"
                      min={1}
                      max={30}
                      value={slot.count}
                      onChange={(e) =>
                        setAiForm((f) => ({
                          ...f,
                          mix: f.mix.map((m, i) => (i === idx ? { ...m, count: Number(e.target.value) || 1 } : m)),
                        }))
                      }
                      className="rounded-lg border bg-white px-2 py-1.5 text-xs"
                      placeholder="Count"
                    />
                    <input
                      type="number"
                      min={0.5}
                      step={0.5}
                      value={slot.marks}
                      onChange={(e) =>
                        setAiForm((f) => ({
                          ...f,
                          mix: f.mix.map((m, i) => (i === idx ? { ...m, marks: Number(e.target.value) || 1 } : m)),
                        }))
                      }
                      className="rounded-lg border bg-white px-2 py-1.5 text-xs"
                      placeholder="Marks"
                    />
                    <button
                      type="button"
                      onClick={() => setAiForm((f) => ({ ...f, mix: f.mix.filter((_, i) => i !== idx) }))}
                      className="rounded-lg border border-rose-200 bg-rose-50 px-2 py-1 text-xs font-bold text-rose-700"
                    >
                      {isAr ? "حذف" : "Remove"}
                    </button>
                  </div>
                ))}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3">
                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={aiForm.save_to_bank}
                    onChange={(e) => setAiForm({ ...aiForm, save_to_bank: e.target.checked })}
                  />
                  {isAr ? "إضافة الأسئلة المولّدة تلقائياً إلى بنك الأسئلة" : "Also add generated questions to Question Bank"}
                </label>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={aiBusy}
                    onClick={() => handleGenerateAiPreview(false)}
                    className="rounded-xl border border-indigo-300 bg-indigo-50 px-4 py-2 text-xs font-bold text-indigo-800 hover:bg-indigo-100 disabled:opacity-60"
                  >
                    ✨ {isAr ? "توليد ومعاينة النماذج" : "Generate & Preview"}
                  </button>
                  <button
                    type="button"
                    disabled={aiBusy}
                    onClick={() => handleGenerateAiPreview(true)}
                    className="rounded-xl bg-indigo-600 px-5 py-2 text-xs font-bold text-white shadow hover:bg-indigo-700 disabled:opacity-60"
                  >
                    {aiBusy
                      ? isAr ? "جاري التوليد..." : "Generating..."
                      : isAr ? "توليد وحفظ النماذج مباشرة" : "Generate & Save Versions"}
                  </button>
                </div>
              </div>

              {/* Editable AI Preview Area */}
              {aiPreviewResult && aiPreviewResult.versions.length > 0 && (
                <div className="rounded-2xl border border-indigo-200 bg-indigo-50/40 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex gap-1.5">
                      {aiPreviewResult.versions.map((v, idx) => (
                        <button
                          key={v.version_code}
                          type="button"
                          onClick={() => setAiPreviewVerIdx(idx)}
                          className={`rounded-lg px-3 py-1.5 text-xs font-bold ${
                            aiPreviewVerIdx === idx
                              ? "bg-indigo-600 text-white"
                              : "border bg-white text-slate-700"
                          }`}
                        >
                          {isAr ? `النموذج ${v.version_code}` : `Version ${v.version_code}`} ({v.questions.length} Q · {v.total_marks} pts)
                        </button>
                      ))}
                    </div>
                    <div className="flex gap-2">
                      {aiPreviewResult.versions[aiPreviewVerIdx]?.id ? (
                        <>
                          <button
                            type="button"
                            onClick={() => previewTemplatePdf(aiPreviewResult.versions[aiPreviewVerIdx], "student")}
                            className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-bold text-white"
                          >
                            🖨️ {isAr ? "ورقة الاختبار PDF" : "Exam Paper PDF"}
                          </button>
                          <button
                            type="button"
                            onClick={() => previewTemplatePdf(aiPreviewResult.versions[aiPreviewVerIdx], "answer_key")}
                            className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-bold text-white"
                          >
                            🔑 {isAr ? "نموذج الإجابة PDF" : "Answer Key PDF"}
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          disabled={aiBusy}
                          onClick={saveEditedPreviewVersions}
                          className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-bold text-white"
                        >
                          💾 {isAr ? "حفظ كل النماذج المعدّلة" : "Save All Edited Versions"}
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="space-y-2">
                    {aiPreviewResult.versions[aiPreviewVerIdx]?.questions.map((q, qIdx) => (
                      <div key={qIdx} className="rounded-xl border bg-white p-3 space-y-2">
                        <div className="flex items-center justify-between text-[11px] font-bold text-slate-500">
                          <span>Q{qIdx + 1} · {q.question_type} · {q.difficulty}</span>
                          <span>{q.marks} {isAr ? "درجة" : "pts"}</span>
                        </div>
                        <input
                          value={isAr ? q.prompt_ar : q.prompt_en}
                          onChange={(e) => {
                            const val = e.target.value;
                            setAiPreviewResult((prev) => {
                              if (!prev) return prev;
                              const nextVersions = prev.versions.map((v, vi) =>
                                vi !== aiPreviewVerIdx
                                  ? v
                                  : {
                                      ...v,
                                      questions: v.questions.map((item, qi) =>
                                        qi !== qIdx
                                          ? item
                                          : isAr
                                            ? { ...item, prompt_ar: val }
                                            : { ...item, prompt_en: val },
                                      ),
                                    },
                              );
                              return { ...prev, versions: nextVersions };
                            });
                          }}
                          className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold"
                        />
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Saved Exam Templates Library */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
            <h3 className="text-sm font-extrabold text-slate-900">
              {isAr ? "قوالب الاختبارات المحفوظة (نماذج أ / ب / ج)" : "Saved Exam Templates (Multi-Version A/B/C)"}
            </h3>
            {templates.length === 0 ? (
              <p className="mt-3 text-xs text-slate-500">
                {isAr ? "لا توجد قوالب اختبارات بعد." : "No saved exam templates yet."}
              </p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b bg-slate-50 text-slate-600">
                      <th className="p-2.5 text-start">{isAr ? "القالب" : "Template"}</th>
                      <th className="p-2.5 text-start">{isAr ? "النمط / النموذج" : "Mode / Ver"}</th>
                      <th className="p-2.5 text-start">{isAr ? "المادة" : "Subject"}</th>
                      <th className="p-2.5 text-center">{isAr ? "الأسئلة / الدرجة" : "Questions / Marks"}</th>
                      <th className="p-2.5 text-end">{isAr ? "الإجراءات والطباعة" : "Actions & Branded PDFs"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {templates.map((t) => (
                      <tr key={t.id} className="hover:bg-slate-50/70">
                        <td className="p-2.5">
                          <div className="font-bold text-slate-900">{isAr ? t.title_ar : t.title_en}</div>
                          <div className="font-mono text-[10px] text-slate-500">{t.code}</div>
                        </td>
                        <td className="p-2.5">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              t.generation_mode === "AI_GENERATED"
                                ? "bg-indigo-100 text-indigo-800"
                                : "bg-slate-100 text-slate-700"
                            }`}
                          >
                            {t.generation_mode}
                          </span>{" "}
                          <span className="rounded-full bg-blue-100 px-2 py-0.5 text-[10px] font-extrabold text-blue-800">
                            V-{t.version_code}
                          </span>
                        </td>
                        <td className="p-2.5">{isAr ? t.subject_name_ar : t.subject_name_en}</td>
                        <td className="p-2.5 text-center font-mono">
                          {t.question_count ?? 0} Q · {t.total_marks} pts
                        </td>
                        <td className="p-2.5 text-end">
                          <div className="inline-flex flex-wrap justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => previewTemplatePdf(t, "student")}
                              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-bold text-slate-700 hover:bg-slate-100"
                            >
                              🖨️ {isAr ? "ورقة الطالب" : "Student PDF"}
                            </button>
                            <button
                              type="button"
                              onClick={() => previewTemplatePdf(t, "answer_key")}
                              className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-[11px] font-bold text-amber-800 hover:bg-amber-100"
                            >
                              🔑 {isAr ? "الإجابة" : "Answer Key"}
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setSchedForm((f) => ({
                                  ...f,
                                  template_id: t.id,
                                  subject_id: t.subject_id,
                                  program_grade_id: t.grade_id || "",
                                  title_en: t.title_en,
                                  title_ar: t.title_ar,
                                  duration_minutes: String(t.duration_minutes || 60),
                                  grading_category_id: t.grading_category_id || "",
                                }));
                                setSchedModalOpen(true);
                              }}
                              className="rounded-lg bg-blue-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-blue-700"
                            >
                              📅 {isAr ? "جدولة جلسة" : "Schedule"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeleteTarget({ kind: "template", id: t.id, label: t.title_en })}
                              className="rounded-lg border border-rose-200 px-2 py-1 text-[11px] font-bold text-rose-600 hover:bg-rose-50"
                            >
                              ✕
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ============================================================
          TAB 3: EXAM SESSIONS & LIVE PROCTOR MONITOR
      ============================================================ */}
      {activeTab === "monitor" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={selectedSessionId}
                onChange={(e) => setSelectedSessionId(e.target.value)}
                className="min-w-[260px] rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold"
              >
                <option value="">{isAr ? "اختر جلسة اختبار للمراقبة..." : "Select an exam session to monitor..."}</option>
                {sessions.map((s) => (
                  <option key={s.id} value={s.id}>
                    [{s.status}] {s.exam_code} — {isAr ? s.title_ar : s.title_en} ({s.attempt_count ?? 0})
                  </option>
                ))}
              </select>
              {selectedSessionId && (
                <>
                  <button
                    type="button"
                    onClick={() => loadMonitor(selectedSessionId)}
                    className="rounded-xl border px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50"
                  >
                    🔄 {isAr ? "تحديث مباشر" : "Refresh"}
                  </button>
                  <button
                    type="button"
                    onClick={() => handlePublishResults(selectedSessionId)}
                    className="rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-emerald-700"
                  >
                    📢 {isAr ? "نشر النتائج للبوابة" : "Publish Results"}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSyncSessionToGradebook(selectedSessionId)}
                    className="rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-700"
                  >
                    📊 {isAr ? "مزامنة لسجل الدرجات" : "Sync to Gradebook"}
                  </button>
                </>
              )}
            </div>
            <button
              type="button"
              onClick={() => setSchedModalOpen(true)}
              className="rounded-xl bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-blue-700"
            >
              + {isAr ? "جدولة جلسة اختبار جديدة" : "Schedule Exam Session"}
            </button>
          </div>

          {monitorData ? (
            <>
              {/* Live KPI Bar */}
              <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
                {[
                  { label: isAr ? "إجمالي الطلاب" : "Total Attempts", val: monitorData.summary.total_attempts, cls: "bg-white border-slate-200 text-slate-900" },
                  { label: isAr ? "قيد الاختبار الآن" : "In Progress", val: monitorData.summary.in_progress, cls: "bg-sky-50 border-sky-200 text-sky-900" },
                  { label: isAr ? "مُعلّم / تنبيه" : "Flagged", val: monitorData.summary.flagged, cls: "bg-rose-50 border-rose-200 text-rose-900" },
                  { label: isAr ? "تم التسليم" : "Submitted", val: monitorData.summary.submitted, cls: "bg-amber-50 border-amber-200 text-amber-900" },
                  { label: isAr ? "تم التصحيح" : "Graded", val: monitorData.summary.graded, cls: "bg-emerald-50 border-emerald-200 text-emerald-900" },
                  { label: isAr ? "مخاطرة عالية" : "High Risk (≥50)", val: monitorData.summary.high_risk, cls: "bg-purple-50 border-purple-200 text-purple-900" },
                ].map((k, idx) => (
                  <div key={idx} className={`rounded-2xl border p-3.5 ${k.cls}`}>
                    <div className="text-[11px] font-semibold opacity-75">{k.label}</div>
                    <div className="mt-1 font-mono text-2xl font-extrabold">{k.val}</div>
                  </div>
                ))}
              </div>

              {/* Color-Coded Live Student Tiles */}
              {monitorData.students.length === 0 ? (
                <div className="rounded-2xl border bg-white p-8 text-center text-xs text-slate-500">
                  {isAr ? "لم يبدأ أي طالب هذه الجلسة بعد." : "No student attempts started in this session yet."}
                </div>
              ) : (
                <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
                  {monitorData.students.map((st) => {
                    const tileColor =
                      st.status === "FLAGGED" || st.risk_score >= 60
                        ? "border-rose-300 bg-rose-50/60"
                        : st.status === "IN_PROGRESS"
                          ? "border-sky-300 bg-sky-50/40"
                          : st.status === "GRADED"
                            ? "border-emerald-300 bg-emerald-50/40"
                            : "border-amber-200 bg-amber-50/40";
                    const pctDone = st.total_questions > 0 ? Math.round((st.answered_count / st.total_questions) * 100) : 0;
                    return (
                      <div key={st.attempt_id} className={`rounded-2xl border-2 p-4 shadow-xs ${tileColor}`}>
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <div className="text-sm font-extrabold text-slate-900">
                              {isAr ? st.full_name_ar : st.full_name_en}
                            </div>
                            <div className="font-mono text-[10px] text-slate-500">
                              {st.admission_no} · V-{st.version_code} · {st.status}
                            </div>
                          </div>
                          <span
                            className={`rounded-full px-2.5 py-0.5 font-mono text-[11px] font-extrabold ${
                              st.risk_score >= 60
                                ? "bg-rose-600 text-white"
                                : st.risk_score >= 25
                                  ? "bg-amber-500 text-white"
                                  : "bg-emerald-600 text-white"
                            }`}
                          >
                            {isAr ? "مخاطرة" : "Risk"} {st.risk_score}
                          </span>
                        </div>

                        <div className="mt-3 grid grid-cols-3 gap-2 rounded-xl bg-white/80 p-2 text-center text-[11px]">
                          <div>
                            <div className="text-slate-500">{isAr ? "المتبقي" : "Left"}</div>
                            <div className="font-mono font-bold text-slate-900">{formatSec(st.remaining_seconds)}</div>
                          </div>
                          <div>
                            <div className="text-slate-500">{isAr ? "الإجابات" : "Answered"}</div>
                            <div className="font-mono font-bold text-slate-900">
                              {st.answered_count}/{st.total_questions}
                            </div>
                          </div>
                          <div>
                            <div className="text-slate-500">{isAr ? "الدرجة" : "Score"}</div>
                            <div className="font-mono font-bold text-blue-700">
                              {st.total_score}/{st.max_score}
                            </div>
                          </div>
                        </div>

                        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                          <div className="h-full bg-blue-600 transition-all" style={{ width: `${pctDone}%` }} />
                        </div>

                        <div className="mt-2 flex flex-wrap gap-1.5 text-[10px] font-bold text-slate-600">
                          <span>🔀 Tabs: {st.tab_switch_count}</span>
                          <span>🖥️ FS Exit: {st.fullscreen_exit_count}</span>
                          <span>📋 Copy: {st.copy_attempt_count}</span>
                          <span>⚠️ Warn: {st.warning_count}</span>
                        </div>

                        <div className="mt-3 flex flex-wrap gap-1.5">
                          <button
                            type="button"
                            onClick={() => setDrawerStudent(st)}
                            className="rounded-lg border bg-white px-2.5 py-1 text-[11px] font-bold text-slate-700 hover:bg-slate-100"
                          >
                            🕵️ {isAr ? "السجل" : "Timeline"} ({st.recent_events.length})
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setWarnTarget(st);
                              setWarnMessage(
                                isAr
                                  ? "تنبيه من المراقب: يرجى البقاء داخل شاشة الاختبار."
                                  : "Proctor warning: Please remain inside the exam window.",
                              );
                            }}
                            className="rounded-lg bg-amber-500 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-amber-600"
                          >
                            ⚠️ {isAr ? "تحذير" : "Warn"}
                          </button>
                          {(st.status === "IN_PROGRESS" || st.status === "FLAGGED") && (
                            <>
                              <button
                                type="button"
                                onClick={() => handleProctorAction(st.attempt_id, "extend")}
                                className="rounded-lg bg-sky-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-sky-700"
                              >
                                +10m
                              </button>
                              <button
                                type="button"
                                onClick={() => handleProctorAction(st.attempt_id, "force_submit")}
                                className="rounded-lg bg-rose-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-rose-700"
                              >
                                ⏹ {isAr ? "إنهاء" : "Force-Submit"}
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          ) : (
            <CrudEmptyState
              isAr={isAr}
              titleAr="اختر جلسة اختبار أو أنشئ جلسة جديدة"
              titleEn="Select or schedule an exam session"
              descAr="راقب الطلاب لحظياً، تتبّع تبديل النوافذ واللقطات، وأرسل تحذيرات أو مدّد الوقت."
              descEn="Monitor students in real time, inspect proctor flags & webcam snapshots, warn or extend time."
              ctaLabelAr="جدولة جلسة جديدة"
              ctaLabelEn="Schedule Session"
              onAdd={() => setSchedModalOpen(true)}
            />
          )}
        </div>
      )}

      {/* ============================================================
          TAB 4: GRADING QUEUE (ESSAYS & FILE UPLOADS)
      ============================================================ */}
      {activeTab === "grading" && (
        <div className="grid gap-4 lg:grid-cols-12">
          <div className="lg:col-span-5 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-extrabold text-slate-900">
                {isAr ? "طابور تصحيح الأسئلة المقالية والملفات" : "Subjective & File-Upload Queue"}
              </h3>
              <label className="flex items-center gap-1.5 text-xs">
                <input
                  type="checkbox"
                  checked={gradingOnlyPending}
                  onChange={(e) => setGradingOnlyPending(e.target.checked)}
                />
                {isAr ? "المعلّق فقط" : "Pending only"}
              </label>
            </div>
            {gradingQueue.length === 0 ? (
              <div className="rounded-xl bg-slate-50 p-6 text-center text-xs text-slate-500">
                {isAr ? "لا توجد إجابات مقالية تنتظر التصحيح." : "No subjective exam answers waiting in the queue."}
              </div>
            ) : (
              <div className="max-h-[540px] space-y-2 overflow-y-auto">
                {gradingQueue.map((item) => (
                  <button
                    key={item.answer_id}
                    type="button"
                    onClick={() => {
                      setSelectedGradeItem(item);
                      setGradeScoreInput(item.manual_score !== null ? String(item.manual_score) : "");
                      setGradeFeedbackInput(item.grader_feedback || "");
                      setGradeRubricPicks({});
                    }}
                    className={`w-full rounded-xl border p-3 text-start transition ${
                      selectedGradeItem?.answer_id === item.answer_id
                        ? "border-blue-600 bg-blue-50"
                        : "border-slate-200 bg-white hover:bg-slate-50"
                    }`}
                  >
                    <div className="flex items-center justify-between text-xs font-bold">
                      <span>{isAr ? item.student_name_ar : item.student_name_en}</span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px]">{item.question_type}</span>
                    </div>
                    <div className="mt-1 line-clamp-2 text-[11px] text-slate-600">
                      {isAr ? item.prompt_ar : item.prompt_en}
                    </div>
                    <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-500">
                      <span>{item.exam_code}</span>
                      <span className="font-mono font-bold text-blue-700">
                        {item.manual_score !== null ? `${item.manual_score}/${item.max_marks}` : `${isAr ? "بانتظار التصحيح" : "Pending"} (/${item.max_marks})`}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="lg:col-span-7 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
            {!selectedGradeItem ? (
              <div className="flex h-64 items-center justify-center text-xs text-slate-500">
                {isAr ? "اختر إجابة من القائمة للبدء بالتصحيح." : "Select an answer from the queue to grade."}
              </div>
            ) : (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3">
                  <div>
                    <div className="text-sm font-extrabold text-slate-900">
                      {isAr ? selectedGradeItem.student_name_ar : selectedGradeItem.student_name_en} ({selectedGradeItem.admission_no})
                    </div>
                    <div className="text-xs text-slate-500">
                      {isAr ? selectedGradeItem.session_title_ar : selectedGradeItem.session_title_en} · V-{selectedGradeItem.version_code}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleSyncSessionToGradebook(selectedGradeItem.session_id)}
                    className="rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-700"
                  >
                    📊 {isAr ? "مزامنة الجلسة لسجل الدرجات" : "Sync Session to Gradebook"}
                  </button>
                </div>

                <div className="rounded-xl bg-slate-50 p-3.5">
                  <div className="text-[11px] font-bold text-slate-500">{isAr ? "نص السؤال" : "Question Prompt"}</div>
                  <div className="mt-1 text-xs font-bold text-slate-900">
                    {isAr ? selectedGradeItem.prompt_ar : selectedGradeItem.prompt_en}
                  </div>
                </div>

                <div className="rounded-xl border border-blue-200 bg-blue-50/40 p-3.5">
                  <div className="text-[11px] font-bold text-blue-700">{isAr ? "إجابة الطالب" : "Student Response"}</div>
                  <div className="mt-1 whitespace-pre-wrap text-xs text-slate-800">
                    {String(
                      selectedGradeItem.answer_json?.text ||
                        selectedGradeItem.answer_json?.value ||
                        selectedGradeItem.original_filename ||
                        (isAr ? "لم يتم إدخال نص." : "No text submitted."),
                    )}
                  </div>
                  {selectedGradeItem.file_stream_url && (
                    <button
                      type="button"
                      onClick={() =>
                        setPreviewDoc({
                          id: selectedGradeItem.answer_id,
                          title_en: selectedGradeItem.original_filename || "Uploaded Answer",
                          title_ar: selectedGradeItem.original_filename || "ملف الإجابة المرفق",
                          mime_type: selectedGradeItem.mime_type || "application/pdf",
                          original_filename: selectedGradeItem.original_filename,
                          is_downloadable: true,
                          stream_url: selectedGradeItem.file_stream_url,
                        })
                      }
                      className="mt-2 rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] font-bold text-white"
                    >
                      👁️ {isAr ? "معاينة ملف الطالب" : "Preview Uploaded File"}
                    </button>
                  )}
                </div>

                {/* Clickable Rubric Criteria */}
                {selectedGradeItem.rubric_json && selectedGradeItem.rubric_json.length > 0 && (
                  <div className="space-y-2 rounded-xl border border-slate-200 p-3.5">
                    <div className="text-xs font-bold text-slate-700">
                      {isAr ? "معايير التصحيح السريعة (Rubric)" : "Quick Rubric Scoring"}
                    </div>
                    {selectedGradeItem.rubric_json.map((crit, cIdx) => {
                      const opts = [0, Number((crit.max_points * 0.5).toFixed(2)), crit.max_points];
                      return (
                        <div key={cIdx} className="flex flex-wrap items-center justify-between gap-2 text-xs">
                          <span>{isAr ? crit.criterion_ar : crit.criterion_en} ({crit.max_points} pts)</span>
                          <div className="flex gap-1">
                            {opts.map((pt) => (
                              <button
                                key={pt}
                                type="button"
                                onClick={() => {
                                  const next = { ...gradeRubricPicks, [cIdx]: pt };
                                  setGradeRubricPicks(next);
                                  const sum = Object.values(next).reduce((a, b) => a + b, 0);
                                  setGradeScoreInput(String(Math.min(selectedGradeItem.max_marks, Number(sum.toFixed(2)))));
                                }}
                                className={`rounded-lg px-2.5 py-1 text-[11px] font-bold ${
                                  gradeRubricPicks[cIdx] === pt
                                    ? "bg-blue-600 text-white"
                                    : "border bg-slate-50 text-slate-700"
                                }`}
                              >
                                {pt}
                              </button>
                            ))}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                <div className="grid gap-3 md:grid-cols-3">
                  <div>
                    <label className="text-[11px] font-bold text-slate-600">
                      {isAr ? `الدرجة (من ${selectedGradeItem.max_marks})` : `Score (out of ${selectedGradeItem.max_marks})`}
                    </label>
                    <input
                      type="number"
                      min={0}
                      max={selectedGradeItem.max_marks}
                      step={0.5}
                      value={gradeScoreInput}
                      onChange={(e) => setGradeScoreInput(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 font-mono text-sm font-bold"
                    />
                  </div>
                  <div className="md:col-span-2">
                    <label className="text-[11px] font-bold text-slate-600">{isAr ? "ملاحظات المعلم للطالب" : "Teacher Feedback"}</label>
                    <input
                      value={gradeFeedbackInput}
                      onChange={(e) => setGradeFeedbackInput(e.target.value)}
                      placeholder={isAr ? "أحسنت في تحليل النقطة الأولى..." : "Strong reasoning on the primary argument..."}
                      className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs"
                    />
                  </div>
                </div>

                <div className="flex justify-end">
                  <button
                    type="button"
                    disabled={gradeBusy}
                    onClick={handleSaveManualGrade}
                    className="rounded-xl bg-emerald-600 px-5 py-2 text-xs font-bold text-white shadow hover:bg-emerald-700 disabled:opacity-60"
                  >
                    ✓ {isAr ? "اعتماد الدرجة" : "Save Score"}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ============================================================
          MODALS & DRAWERS
      ============================================================ */}
      {/* Flag Timeline Drawer */}
      {drawerStudent && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={isAr ? "سجل أحداث المراقبة" : "Proctoring Event Timeline"}
          tabIndex={-1}
          onKeyDown={(e) => {
            if (e.key === "Escape") setDrawerStudent(null);
          }}
          className="fixed inset-0 z-50 flex justify-end bg-slate-950/50"
          onClick={() => setDrawerStudent(null)}
        >
          <div
            className="h-full w-full max-w-md overflow-y-auto bg-white p-5 shadow-2xl space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b pb-3">
              <div>
                <h3 className="text-sm font-extrabold text-slate-900">
                  {isAr ? drawerStudent.full_name_ar : drawerStudent.full_name_en}
                </h3>
                <p className="text-xs text-slate-500">
                  {drawerStudent.admission_no} · {isAr ? "سجل أحداث المراقبة" : "Proctoring Event Timeline"}
                </p>
              </div>
              <button type="button" onClick={() => setDrawerStudent(null)} className="rounded-lg border px-2 py-1 text-xs">✕</button>
            </div>
            {drawerStudent.recent_events.length === 0 ? (
              <p className="text-xs text-slate-500">{isAr ? "لا توجد مخالفات مسجلة." : "No proctor events recorded."}</p>
            ) : (
              <div className="space-y-2.5">
                {drawerStudent.recent_events.map((ev) => (
                  <div key={ev.id} className="rounded-xl border border-slate-200 p-3 text-xs">
                    <div className="flex items-center justify-between font-bold">
                      <span>{ev.event_type}</span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] ${
                          ev.severity === "CRITICAL"
                            ? "bg-rose-100 text-rose-800"
                            : ev.severity === "HIGH"
                              ? "bg-orange-100 text-orange-800"
                              : "bg-slate-100 text-slate-700"
                        }`}
                      >
                        {ev.severity} (+{ev.risk_delta})
                      </span>
                    </div>
                    <div className="mt-1 font-mono text-[10px] text-slate-500">{ev.created_at}</div>
                    {ev.snapshot_url && (
                      <img
                        src={ev.snapshot_url}
                        alt="Webcam Snapshot"
                        className="mt-2 max-h-40 w-full rounded-lg border object-cover"
                      />
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Question Editor Modal */}
      <CrudModal
        open={qModalOpen}
        isAr={isAr}
        title={editingQ ? (isAr ? "تعديل السؤال" : "Edit Question") : (isAr ? "إضافة سؤال لبنك الأسئلة" : "Add Question to Bank")}
        onClose={() => setQModalOpen(false)}
        onSubmit={saveQuestion}
        busy={qBusy}
        maxWidthClass="max-w-2xl"
      >
        <div className="grid gap-3 md:grid-cols-3">
          <div>
            <label className="text-[11px] font-bold">{isAr ? "المادة" : "Subject"} *</label>
            <select
              required
              value={qForm.subject_id}
              onChange={(e) => setQForm({ ...qForm, subject_id: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              <option value="">—</option>
              {subjects.map((s) => (
                <option key={s.id} value={s.id}>{isAr ? s.name_ar : s.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "الصف" : "Grade"}</label>
            <select
              value={qForm.grade_id}
              onChange={(e) => setQForm({ ...qForm, grade_id: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              <option value="">{isAr ? "عام" : "General"}</option>
              {grades.map((g) => (
                <option key={g.id} value={g.id}>{isAr ? g.name_ar : g.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "نوع السؤال" : "Question Type"}</label>
            <select
              value={qForm.question_type}
              onChange={(e) => setQForm({ ...qForm, question_type: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              {QUESTION_TYPES.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "الصعوبة" : "Difficulty"}</label>
            <select
              value={qForm.difficulty}
              onChange={(e) => setQForm({ ...qForm, difficulty: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              {DIFFICULTIES.map((d) => (
                <option key={d} value={d}>{d}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "مستوى بلوم" : "Bloom's Level"}</label>
            <select
              value={qForm.blooms_level}
              onChange={(e) => setQForm({ ...qForm, blooms_level: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              {BLOOMS.map((b) => (
                <option key={b} value={b}>{b}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "الدرجة الافتراضية" : "Default Marks"}</label>
            <input
              type="number"
              min={0.5}
              step={0.5}
              value={qForm.default_marks}
              onChange={(e) => setQForm({ ...qForm, default_marks: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            />
          </div>
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <div>
            <label className="text-[11px] font-bold">{isAr ? "نص السؤال (عربي)" : "Prompt (Arabic)"}</label>
            <textarea
              rows={2}
              value={qForm.prompt_ar}
              onChange={(e) => setQForm({ ...qForm, prompt_ar: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            />
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "نص السؤال (إنجليزي)" : "Prompt (English)"}</label>
            <textarea
              rows={2}
              value={qForm.prompt_en}
              onChange={(e) => setQForm({ ...qForm, prompt_en: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            />
          </div>
        </div>

        {(qForm.question_type === "MCQ" || qForm.question_type === "MULTI_SELECT") && (
          <div className="space-y-2 rounded-xl bg-slate-50 p-3">
            <div className="text-[11px] font-bold">{isAr ? "الخيارات والإجابة الصحيحة" : "Options & Correct Key"}</div>
            {(["A", "B", "C", "D"] as const).map((k) => (
              <div key={k} className="grid grid-cols-12 gap-2">
                <span className="col-span-1 flex items-center justify-center font-bold">{k}</span>
                <input
                  placeholder={`Option ${k} (EN)`}
                  value={(qForm as Record<string, string>)[`opt${k}_en`]}
                  onChange={(e) => setQForm({ ...qForm, [`opt${k}_en`]: e.target.value })}
                  className="col-span-5 rounded-lg border bg-white px-2 py-1 text-xs"
                />
                <input
                  placeholder={`الخيار ${k} (AR)`}
                  value={(qForm as Record<string, string>)[`opt${k}_ar`]}
                  onChange={(e) => setQForm({ ...qForm, [`opt${k}_ar`]: e.target.value })}
                  className="col-span-6 rounded-lg border bg-white px-2 py-1 text-xs"
                />
              </div>
            ))}
            <div>
              <label className="text-[11px] font-bold">
                {qForm.question_type === "MULTI_SELECT"
                  ? isAr ? "المفاتيح الصحيحة (مثال: A,C)" : "Correct Keys (e.g. A,C)"
                  : isAr ? "المفتاح الصحيح (A/B/C/D)" : "Correct Key (A/B/C/D)"}
              </label>
              <input
                value={qForm.correct_key}
                onChange={(e) => setQForm({ ...qForm, correct_key: e.target.value })}
                className="mt-1 w-40 rounded-lg border bg-white px-2.5 py-1 text-xs font-bold uppercase"
              />
            </div>
          </div>
        )}

        {qForm.question_type === "TRUE_FALSE" && (
          <div>
            <label className="text-[11px] font-bold">{isAr ? "الإجابة الصحيحة" : "Correct Answer"}</label>
            <select
              value={qForm.tf_value}
              onChange={(e) => setQForm({ ...qForm, tf_value: e.target.value })}
              className="mt-1 rounded-xl border px-3 py-2 text-xs"
            >
              <option value="true">{isAr ? "صحيح (True)" : "True"}</option>
              <option value="false">{isAr ? "خطأ (False)" : "False"}</option>
            </select>
          </div>
        )}

        {qForm.question_type === "FILL_BLANK" && (
          <div>
            <label className="text-[11px] font-bold">
              {isAr ? "الإجابات المقبولة (مفصولة بـ |)" : "Accepted Answers (separated by |)"}
            </label>
            <input
              value={qForm.fill_accepted}
              onChange={(e) => setQForm({ ...qForm, fill_accepted: e.target.value })}
              placeholder="photosynthesis|البناء الضوئي"
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            />
          </div>
        )}

        {["ESSAY", "SHORT_ANSWER", "FILE_UPLOAD"].includes(qForm.question_type) && (
          <div>
            <label className="text-[11px] font-bold">
              {isAr ? "معايير التصحيح (السطر: EN|AR|الدرجة)" : "Grading Rubric (one per line: EN|AR|points)"}
            </label>
            <textarea
              rows={3}
              value={qForm.rubric_text}
              onChange={(e) => setQForm({ ...qForm, rubric_text: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 font-mono text-xs"
            />
          </div>
        )}
      </CrudModal>

      {/* XLSX Bulk Import Modal */}
      <CrudModal
        open={xlsxOpen}
        isAr={isAr}
        title={isAr ? "استيراد أسئلة من ملف Excel (XLSX)" : "Bulk Import Questions (XLSX)"}
        onClose={() => setXlsxOpen(false)}
        onSubmit={handleXlsxUpload}
        submitLabelAr="استيراد الآن"
        submitLabelEn="Import Now"
        busy={qBusy}
      >
        <div className="space-y-3">
          <button
            type="button"
            onClick={() =>
              downloadBulkBinary("/api/v1/remote-exams/question-bank/import-template", {
                method: "GET",
                locale,
                fallbackFilename: "question_bank_template.xlsx",
              })
            }
            className="rounded-xl border border-blue-200 bg-blue-50 px-3 py-2 text-xs font-bold text-blue-700"
          >
            ⬇️ {isAr ? "تحميل قالب Excel الجاهز" : "Download XLSX Template"}
          </button>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "المادة" : "Subject"} *</label>
            <select
              required
              value={xlsxSubjectId}
              onChange={(e) => setXlsxSubjectId(e.target.value)}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              <option value="">—</option>
              {subjects.map((s) => (
                <option key={s.id} value={s.id}>{isAr ? s.name_ar : s.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "ملف XLSX" : "XLSX File"} *</label>
            <input
              type="file"
              accept=".xlsx"
              required
              onChange={(e) => setXlsxFile(e.target.files?.[0] || null)}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            />
          </div>
        </div>
      </CrudModal>

      {/* Schedule Session Modal */}
      <CrudModal
        open={schedModalOpen}
        isAr={isAr}
        title={isAr ? "جدولة جلسة اختبار إلكتروني مراقَب" : "Schedule Proctored Exam Session"}
        onClose={() => setSchedModalOpen(false)}
        onSubmit={handleScheduleSession}
        submitLabelAr="جدولة وفتح الجلسة"
        submitLabelEn="Schedule Session"
        busy={schedBusy}
        maxWidthClass="max-w-2xl"
      >
        <div className="grid gap-3 md:grid-cols-2">
          <div className="md:col-span-2">
            <label className="text-[11px] font-bold">{isAr ? "قالب الاختبار" : "Exam Template"} *</label>
            <select
              required
              value={schedForm.template_id}
              onChange={(e) => {
                const t = templates.find((x) => x.id === e.target.value);
                setSchedForm({
                  ...schedForm,
                  template_id: e.target.value,
                  subject_id: t?.subject_id || schedForm.subject_id,
                  program_grade_id: t?.grade_id || schedForm.program_grade_id,
                  title_en: t?.title_en || schedForm.title_en,
                  title_ar: t?.title_ar || schedForm.title_ar,
                  duration_minutes: String(t?.duration_minutes || 60),
                });
              }}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              <option value="">{isAr ? "اختر قالب الاختبار..." : "Select exam template..."}</option>
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  [{t.version_code}] {isAr ? t.title_ar : t.title_en} ({t.total_marks} pts)
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "الصف" : "Grade"}</label>
            <select
              value={schedForm.program_grade_id}
              onChange={(e) => setSchedForm({ ...schedForm, program_grade_id: e.target.value, section_id: "" })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              <option value="">{isAr ? "الكل" : "All"}</option>
              {grades.map((g) => (
                <option key={g.id} value={g.id}>{isAr ? g.name_ar : g.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "الشعبة" : "Section"}</label>
            <select
              value={schedForm.section_id}
              onChange={(e) => setSchedForm({ ...schedForm, section_id: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              <option value="">{terms.allSections}</option>
              {filteredSections.map((s) => (
                <option key={s.id} value={s.id}>{isAr ? s.name_ar : s.name_en}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "بداية نافذة الاختبار" : "Window Start"}</label>
            <input
              type="datetime-local"
              value={schedForm.window_start_at}
              onChange={(e) => setSchedForm({ ...schedForm, window_start_at: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            />
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "نهاية نافذة الاختبار" : "Window End"}</label>
            <input
              type="datetime-local"
              value={schedForm.window_end_at}
              onChange={(e) => setSchedForm({ ...schedForm, window_end_at: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            />
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "المدة (دقائق)" : "Duration (min)"}</label>
            <input
              type="number"
              value={schedForm.duration_minutes}
              onChange={(e) => setSchedForm({ ...schedForm, duration_minutes: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            />
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "أقصى عدد تبديل نوافذ" : "Max Tab Switches"}</label>
            <input
              type="number"
              value={schedForm.max_tab_switches}
              onChange={(e) => setSchedForm({ ...schedForm, max_tab_switches: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            />
          </div>
        </div>
      </CrudModal>

      {/* Proctor Warning Modal */}
      <CrudModal
        open={Boolean(warnTarget)}
        isAr={isAr}
        title={isAr ? "إرسال تحذير فوري للطالب" : "Send Live Proctor Warning"}
        onClose={() => setWarnTarget(null)}
        onSubmit={handleSendWarn}
        submitLabelAr="إرسال التحذير"
        submitLabelEn="Send Warning"
      >
        <textarea
          rows={3}
          required
          value={warnMessage}
          onChange={(e) => setWarnMessage(e.target.value)}
          className="w-full rounded-xl border px-3 py-2 text-xs"
        />
      </CrudModal>

      {/* Delete Confirmation */}
      <ConfirmDeleteModal
        open={Boolean(deleteTarget)}
        isAr={isAr}
        itemLabel={deleteTarget?.label || ""}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={async () => {
          if (!deleteTarget) return;
          try {
            const path =
              deleteTarget.kind === "question"
                ? `/api/v1/remote-exams/question-bank/${deleteTarget.id}`
                : `/api/v1/remote-exams/templates/${deleteTarget.id}`;
            await clientApiFetch(path, { method: "DELETE" });
            setDeleteTarget(null);
            await loadQuestionBank();
            await loadTemplates();
          } catch (e) {
            setBanner({ kind: "err", text: e instanceof Error ? e.message : "Delete failed" });
          }
        }}
      />

      {/* Branded PDF & File Answer Preview Modal */}
      <BookDocumentPreviewModal
        open={Boolean(previewDoc)}
        doc={previewDoc}
        isAr={isAr}
        allowDownloadOverride
        onClose={() => setPreviewDoc(null)}
      />
    </div>
  );
}
