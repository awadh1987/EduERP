"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  CrudEmptyState,
  CrudModal,
  downloadBulkBinary,
} from "@/components/shared/CrudPrimitives";

interface YearOpt { id: string; code: string; name_en: string; name_ar: string; is_current?: boolean }
interface TermOpt { id: string; academic_year_id: string; name_en: string; name_ar: string }
interface SubjectOpt { id: string; code: string; name_en: string; name_ar: string }
interface SectionOpt { id: string; program_grade_id: string; name_en: string; name_ar: string; program_name_en?: string; program_name_ar?: string }
interface ScaleBand { letter: string; min_pct: number; max_pct: number; gpa: number; label_en: string; label_ar: string }
interface GradingScaleItem { id: string; code: string; name_en: string; name_ar: string; is_default: boolean; bands_json: ScaleBand[] }

interface CategoryItem {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  weight_pct: number;
  drop_lowest_count: number;
  display_order: number;
}

interface EntryItem {
  id: string;
  category_id: string;
  title_en: string;
  title_ar: string;
  max_score: number;
  entry_date: string;
  exam_session_id?: string | null;
  lms_assignment_id?: string | null;
  is_published: boolean;
  is_locked: boolean;
}

interface StudentRow {
  student_id: string;
  admission_no: string;
  full_name_en: string;
  full_name_ar: string;
  roll_number: string;
  scores: Record<string, { raw_score: number | null; excused: boolean; comment?: string | null; locked_at?: string | null; source_type?: string }>;
  category_averages: Record<string, number | null>;
  active_weight_pct: number;
  weighted_percentage: number;
  letter_grade: string;
  gpa_points: number;
  class_rank: number | null;
}

interface GridPayload {
  subject_id: string;
  academic_year_id: string;
  grading_scale: GradingScaleItem;
  categories: CategoryItem[];
  total_weight_pct: number;
  is_valid_100_pct: boolean;
  entries: EntryItem[];
  students: StudentRow[];
  available_exam_sessions: Array<{ id: string; exam_code: string; title_en: string; title_ar: string; graded_count: number }>;
  available_lms_assignments: Array<{ id: string; course_code: string; title_en: string; title_ar: string; max_score: number; graded_count: number }>;
}

const CAT_COLORS = [
  "bg-blue-50 border-blue-200 text-blue-900",
  "bg-teal-50 border-teal-200 text-teal-900",
  "bg-amber-50 border-amber-200 text-amber-900",
  "bg-indigo-50 border-indigo-200 text-indigo-900",
  "bg-rose-50 border-rose-200 text-rose-900",
];

function resolveLocalGrade(pct: number, bands: ScaleBand[]): { letter: string; gpa: number } {
  const sorted = [...bands].sort((a, b) => b.min_pct - a.min_pct);
  for (const b of sorted) {
    if (pct >= b.min_pct) return { letter: b.letter, gpa: b.gpa };
  }
  return { letter: "F", gpa: 0 };
}

interface TranscriptCourseItem {
  subject_id: string;
  course_code: string;
  course_name_en: string;
  course_name_ar: string;
  credit_hours: number;
  year_code: string;
  year_en: string;
  year_ar: string;
  percentage: number | null;
  letter_grade: string;
  gpa_points: number | null;
  quality_points: number;
  status: string;
}

interface TranscriptSummaryPayload {
  student: {
    id: string;
    admission_no: string;
    full_name_en: string;
    full_name_ar: string;
    program_en?: string | null;
    program_ar?: string | null;
    campus_en?: string | null;
    campus_ar?: string | null;
    required_credit_hours: number;
  };
  grading_scale: { code: string; name_en: string; name_ar: string };
  enrolled_credit_hours: number;
  graded_credit_hours: number;
  earned_credit_hours: number;
  total_quality_points: number;
  cumulative_gpa: number;
  academic_standing_en: string;
  academic_standing_ar: string;
  courses: TranscriptCourseItem[];
}

export default function GradebookStudioPanel({
  campusId,
  yearId,
  showCreditHourTab = false,
}: {
  campusId?: string | null;
  yearId?: string | null;
  showCreditHourTab?: boolean;
}) {
  const { locale, brand } = useLocale();
  const instTerms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const isAr = locale === "ar";
  const [studioTab, setStudioTab] = useState<"gradebook" | "credit_transcript">("gradebook");
  const [transcriptStudents, setTranscriptStudents] = useState<
    Array<{ id: string; admission_no?: string; full_name_en?: string; full_name_ar?: string }>
  >([]);
  const [selectedTranscriptStudentId, setSelectedTranscriptStudentId] = useState("");
  const [transcriptData, setTranscriptData] = useState<TranscriptSummaryPayload | null>(null);
  const [loadingTranscript, setLoadingTranscript] = useState(false);

  const [years, setYears] = useState<YearOpt[]>([]);
  const [terms, setTerms] = useState<TermOpt[]>([]);
  const [subjects, setSubjects] = useState<SubjectOpt[]>([]);
  const [sections, setSections] = useState<SectionOpt[]>([]);
  const [scales, setScales] = useState<GradingScaleItem[]>([]);

  const [selectedYearId, setSelectedYearId] = useState(yearId || "");
  const [selectedTermId, setSelectedTermId] = useState("");
  const [selectedSubjectId, setSelectedSubjectId] = useState("");
  const [selectedSectionId, setSelectedSectionId] = useState("");
  const [selectedScaleId, setSelectedScaleId] = useState("");

  const [grid, setGrid] = useState<GridPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [banner, setBanner] = useState<{ kind: "ok" | "err" | "info"; text: string } | null>(null);

  // Dirty spreadsheet cells keyed by `${student_id}::${entry_id}`
  const [dirtyCells, setDirtyCells] = useState<
    Record<string, { student_id: string; entry_id: string; raw_score: number | null; excused: boolean; comment: string }>
  >({});
  const [savingBulk, setSavingBulk] = useState(false);

  // Modals
  const [catModalOpen, setCatModalOpen] = useState(false);
  const [catForm, setCatForm] = useState({ name_en: "", name_ar: "", weight_pct: "20", drop_lowest_count: "0" });
  const [entryModalOpen, setEntryModalOpen] = useState(false);
  const [entryForm, setEntryForm] = useState({ category_id: "", title_en: "", title_ar: "", max_score: "100", entry_date: new Date().toISOString().slice(0, 10) });
  const [syncModalOpen, setSyncModalOpen] = useState(false);
  const [syncForm, setSyncForm] = useState({ source_type: "REMOTE_EXAM" as "REMOTE_EXAM" | "LMS_ASSIGNMENT", source_id: "", category_id: "" });
  const [scaleModalOpen, setScaleModalOpen] = useState(false);
  const [modalBusy, setModalBusy] = useState(false);
  const [printingPdf, setPrintingPdf] = useState(false);

  const cellInputRefs = useRef<Record<string, HTMLInputElement | null>>({});

  const loadRefs = useCallback(async () => {
    try {
      const [ys, ts, subjs, secs, scs] = await Promise.all([
        clientApiFetch<YearOpt[]>("/api/v1/academics/years").catch(() => []),
        clientApiFetch<TermOpt[]>("/api/v1/academics/terms").catch(() => []),
        clientApiFetch<SubjectOpt[]>("/api/v1/academics/subjects").catch(() => []),
        clientApiFetch<SectionOpt[]>("/api/v1/academics/sections").catch(() => []),
        clientApiFetch<GradingScaleItem[]>("/api/v1/academics/gradebook/scales").catch(() => []),
      ]);
      const yList = Array.isArray(ys) ? ys : [];
      const sList = Array.isArray(subjs) ? subjs : [];
      setYears(yList);
      setTerms(Array.isArray(ts) ? ts : []);
      setSubjects(sList);
      setSections(Array.isArray(secs) ? secs : []);
      setScales(Array.isArray(scs) ? scs : []);

      if (!selectedYearId && yList.length > 0) {
        const curr = yList.find((y) => y.is_current) || yList[0];
        setSelectedYearId(curr.id);
      }
      if (!selectedSubjectId && sList.length > 0) {
        setSelectedSubjectId(sList[0].id);
      }
    } catch {
      // ignore
    }
  }, [selectedYearId, selectedSubjectId]);

  const loadGrid = useCallback(async () => {
    if (!selectedSubjectId || !selectedYearId) return;
    setLoading(true);
    try {
      const qs = new URLSearchParams({
        subject_id: selectedSubjectId,
        academic_year_id: selectedYearId,
      });
      if (selectedTermId) qs.set("academic_term_id", selectedTermId);
      if (selectedSectionId) qs.set("section_id", selectedSectionId);
      if (campusId) qs.set("campus_id", campusId);
      if (selectedScaleId) qs.set("grading_scale_id", selectedScaleId);
      const data = await clientApiFetch<GridPayload>(`/api/v1/academics/gradebook/grid?${qs.toString()}`);
      setGrid(data);
      setDirtyCells({});
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to load gradebook" });
    } finally {
      setLoading(false);
    }
  }, [selectedSubjectId, selectedYearId, selectedTermId, selectedSectionId, campusId, selectedScaleId]);

  useEffect(() => {
    loadRefs();
  }, [loadRefs]);

  useEffect(() => {
    loadGrid();
  }, [loadGrid]);

  useEffect(() => {
    if (!showCreditHourTab || studioTab !== "credit_transcript") return;
    clientApiFetch<
      | Array<{ id: string; admission_no?: string; full_name_en?: string; full_name_ar?: string }>
      | { items?: Array<{ id: string; admission_no?: string; full_name_en?: string; full_name_ar?: string }> }
    >("/api/v1/sis/students", { locale })
      .then((res) => {
        const list = Array.isArray(res) ? res : res.items || [];
        setTranscriptStudents(list);
        if (list.length > 0 && !selectedTranscriptStudentId) {
          setSelectedTranscriptStudentId(list[0].id);
        }
      })
      .catch(() => {});
  }, [showCreditHourTab, studioTab, locale, selectedTranscriptStudentId]);

  useEffect(() => {
    if (!showCreditHourTab || studioTab !== "credit_transcript" || !selectedTranscriptStudentId) return;
    setLoadingTranscript(true);
    clientApiFetch<TranscriptSummaryPayload>(
      `/api/v1/academics/students/${selectedTranscriptStudentId}/transcript-summary`,
      { locale },
    )
      .then((res) => setTranscriptData(res))
      .catch((e) => {
        setTranscriptData(null);
        setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to load transcript summary." });
      })
      .finally(() => setLoadingTranscript(false));
  }, [showCreditHourTab, studioTab, selectedTranscriptStudentId, locale]);

  // Flat ordered columns (grouped by category)
  const groupedColumns = useMemo(() => {
    if (!grid) return [];
    const byCat: Record<string, EntryItem[]> = {};
    for (const e of grid.entries) {
      (byCat[e.category_id] ||= []).push(e);
    }
    return grid.categories.map((cat, idx) => ({
      category: cat,
      colorCls: CAT_COLORS[idx % CAT_COLORS.length],
      entries: byCat[cat.id] || [],
    }));
  }, [grid]);

  const flatEntries = useMemo(
    () => groupedColumns.flatMap((g) => g.entries),
    [groupedColumns],
  );

  // Live recalculated rows (incorporating unsaved edits in real time!)
  const computedStudents = useMemo(() => {
    if (!grid) return [];
    const bands = grid.grading_scale?.bands_json || [];
    const entriesByCat: Record<string, EntryItem[]> = {};
    for (const e of grid.entries) {
      (entriesByCat[e.category_id] ||= []).push(e);
    }

    const rows = grid.students.map((st) => {
      let wNum = 0;
      let actW = 0;
      const catAvgs: Record<string, number | null> = {};

      for (const cat of grid.categories) {
        const cEnts = entriesByCat[cat.id] || [];
        let sumR = 0;
        let sumM = 0;
        for (const ent of cEnts) {
          const key = `${st.student_id}::${ent.id}`;
          const dirty = dirtyCells[key];
          const base = st.scores[ent.id];
          const excused = dirty ? dirty.excused : Boolean(base?.excused);
          const raw = dirty ? dirty.raw_score : (base?.raw_score ?? null);
          if (!excused && raw !== null && !Number.isNaN(raw)) {
            sumR += raw;
            sumM += ent.max_score;
          }
        }
        if (sumM > 0) {
          const avg = Number(((sumR / sumM) * 100).toFixed(2));
          catAvgs[cat.id] = avg;
          wNum += avg * cat.weight_pct;
          actW += cat.weight_pct;
        } else {
          catAvgs[cat.id] = null;
        }
      }

      const wPct = actW > 0 ? Number((wNum / actW).toFixed(2)) : 0;
      const { letter, gpa } = actW > 0 ? resolveLocalGrade(wPct, bands) : { letter: "—", gpa: 0 };
      return {
        ...st,
        live_cat_avgs: catAvgs,
        live_active_weight: actW,
        live_pct: wPct,
        live_letter: letter,
        live_gpa: gpa,
        live_rank: null as number | null,
      };
    });

    const ranked = [...rows]
      .filter((r) => r.live_active_weight > 0)
      .map((r) => r.live_pct)
      .sort((a, b) => b - a);
    const rankMap = new Map<number, number>();
    ranked.forEach((v, i) => {
      if (!rankMap.has(v)) rankMap.set(v, i + 1);
    });
    rows.forEach((r) => {
      if (r.live_active_weight > 0) r.live_rank = rankMap.get(r.live_pct) ?? null;
    });
    return rows;
  }, [grid, dirtyCells]);

  function updateCell(studentId: string, entry: EntryItem, nextRaw: number | null, nextExcused: boolean, nextComment: string) {
    const key = `${studentId}::${entry.id}`;
    setDirtyCells((prev) => ({
      ...prev,
      [key]: { student_id: studentId, entry_id: entry.id, raw_score: nextRaw, excused: nextExcused, comment: nextComment },
    }));
  }

  function handleCellKeyDown(e: React.KeyboardEvent<HTMLInputElement>, rowIdx: number, colIdx: number) {
    const totalRows = computedStudents.length;
    const totalCols = flatEntries.length;
    let nextR = rowIdx;
    let nextC = colIdx;
    if (e.key === "ArrowDown" || e.key === "Enter") {
      e.preventDefault();
      nextR = Math.min(totalRows - 1, rowIdx + 1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      nextR = Math.max(0, rowIdx - 1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      nextC = Math.min(totalCols - 1, colIdx + 1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      nextC = Math.max(0, colIdx - 1);
    } else {
      return;
    }
    const target = cellInputRefs.current[`${nextR}-${nextC}`];
    if (target) {
      target.focus();
      target.select();
    }
  }

  async function handleBulkSave() {
    const items = Object.values(dirtyCells);
    if (items.length === 0) return;
    setSavingBulk(true);
    try {
      const res = await clientApiFetch<{ saved_count: number }>("/api/v1/academics/gradebook/scores/bulk", {
        method: "POST",
        body: JSON.stringify({ items }),
      });
      setBanner({
        kind: "ok",
        text: isAr ? `تم حفظ ${res.saved_count} درجة بنجاح.` : `Saved ${res.saved_count} score(s) successfully.`,
      });
      await loadGrid();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Bulk save failed" });
    } finally {
      setSavingBulk(false);
    }
  }

  async function handleApplyPreset() {
    if (!selectedSubjectId || !selectedYearId) return;
    setModalBusy(true);
    try {
      await clientApiFetch("/api/v1/academics/gradebook/categories/apply-preset", {
        method: "POST",
        body: JSON.stringify({
          campus_id: campusId || null,
          subject_id: selectedSubjectId,
          academic_year_id: selectedYearId,
          academic_term_id: selectedTermId || null,
        }),
      });
      setBanner({ kind: "ok", text: isAr ? "تم تطبيق توزيع الأوزان القياسي (15% / 15% / 25% / 45%)." : "Applied standard 15/15/25/45 weighted categories (100%)." });
      await loadGrid();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Preset failed" });
    } finally {
      setModalBusy(false);
    }
  }

  async function handleAddCategory() {
    if (!selectedSubjectId || !selectedYearId) return;
    setModalBusy(true);
    try {
      await clientApiFetch("/api/v1/academics/gradebook/categories", {
        method: "POST",
        body: JSON.stringify({
          campus_id: campusId || null,
          subject_id: selectedSubjectId,
          academic_year_id: selectedYearId,
          academic_term_id: selectedTermId || null,
          name_en: catForm.name_en.trim(),
          name_ar: catForm.name_ar.trim() || catForm.name_en.trim(),
          weight_pct: Number(catForm.weight_pct) || 10,
          drop_lowest_count: Number(catForm.drop_lowest_count) || 0,
        }),
      });
      setCatForm({ name_en: "", name_ar: "", weight_pct: "20", drop_lowest_count: "0" });
      setBanner({ kind: "ok", text: isAr ? "تمت إضافة فئة التقييم." : "Assessment category added." });
      await loadGrid();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to add category" });
    } finally {
      setModalBusy(false);
    }
  }

  async function handleDeleteCategory(catId: string) {
    try {
      await clientApiFetch(`/api/v1/academics/gradebook/categories/${catId}`, { method: "DELETE" });
      await loadGrid();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Delete failed" });
    }
  }

  async function handleAddEntry() {
    if (!entryForm.category_id || !selectedSubjectId || !selectedYearId) return;
    setModalBusy(true);
    try {
      await clientApiFetch("/api/v1/academics/gradebook/entries", {
        method: "POST",
        body: JSON.stringify({
          campus_id: campusId || null,
          category_id: entryForm.category_id,
          subject_id: selectedSubjectId,
          academic_year_id: selectedYearId,
          academic_term_id: selectedTermId || null,
          section_id: selectedSectionId || null,
          title_en: entryForm.title_en.trim(),
          title_ar: entryForm.title_ar.trim() || entryForm.title_en.trim(),
          max_score: Number(entryForm.max_score) || 100,
          entry_date: entryForm.entry_date,
        }),
      });
      setEntryModalOpen(false);
      setEntryForm({ category_id: "", title_en: "", title_ar: "", max_score: "100", entry_date: new Date().toISOString().slice(0, 10) });
      setBanner({ kind: "ok", text: isAr ? "تمت إضافة عمود التقييم." : "Gradebook column created." });
      await loadGrid();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to add column" });
    } finally {
      setModalBusy(false);
    }
  }

  async function handleSyncFromSource() {
    if (!syncForm.source_id) return;
    setModalBusy(true);
    try {
      const res = await clientApiFetch<{ synced_count: number }>("/api/v1/academics/gradebook/sync-source", {
        method: "POST",
        body: JSON.stringify({
          source_type: syncForm.source_type,
          source_id: syncForm.source_id,
          category_id: syncForm.category_id || null,
          subject_id: selectedSubjectId || null,
          academic_year_id: selectedYearId || null,
          academic_term_id: selectedTermId || null,
          section_id: selectedSectionId || null,
          campus_id: campusId || null,
        }),
      });
      setSyncModalOpen(false);
      setBanner({
        kind: "ok",
        text: isAr
          ? `تمت مزامنة ${res.synced_count} درجة تلقائياً بنجاح.`
          : `Synced ${res.synced_count} student score(s) from ${syncForm.source_type}.`,
      });
      await loadGrid();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Sync failed" });
    } finally {
      setModalBusy(false);
    }
  }

  async function handleToggleLock(lock: boolean) {
    if (!selectedSubjectId || !selectedYearId) return;
    try {
      const res = await clientApiFetch<{ affected_entry_count: number }>("/api/v1/academics/gradebook/moderate-lock", {
        method: "POST",
        body: JSON.stringify({
          subject_id: selectedSubjectId,
          academic_year_id: selectedYearId,
          section_id: selectedSectionId || null,
          lock,
        }),
      });
      setBanner({
        kind: "info",
        text: lock
          ? isAr ? `تم قفل ${res.affected_entry_count} عمود للمراجعة والاعتماد.` : `Locked ${res.affected_entry_count} column(s) for moderation.`
          : isAr ? `تم فتح القفل عن ${res.affected_entry_count} عمود.` : `Unlocked ${res.affected_entry_count} column(s).`,
      });
      await loadGrid();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Lock toggle failed" });
    }
  }

  async function handleTogglePublish(publish: boolean) {
    if (!selectedSubjectId || !selectedYearId) return;
    try {
      const res = await clientApiFetch<{ affected_entry_count: number }>("/api/v1/academics/gradebook/publish", {
        method: "POST",
        body: JSON.stringify({
          subject_id: selectedSubjectId,
          academic_year_id: selectedYearId,
          section_id: selectedSectionId || null,
          publish,
        }),
      });
      setBanner({
        kind: "ok",
        text: publish
          ? isAr ? `تم نشر ${res.affected_entry_count} عمود لبوابة ولي الأمر والطالب.` : `Published ${res.affected_entry_count} column(s) to Parent & Student Portal.`
          : isAr ? "تم إخفاء الدرجات من البوابة." : "Unpublished columns from portal.",
      });
      await loadGrid();
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Publish toggle failed" });
    }
  }

  async function handleBatchPrintReportCards(format: "merged_pdf" | "zip") {
    setPrintingPdf(true);
    try {
      await downloadBulkBinary("/api/v1/documents/batch/print-report-cards", {
        method: "POST",
        locale,
        fallbackFilename: format === "zip" ? "report_cards.zip" : "report_cards.pdf",
        body: {
          term_id: selectedTermId || null,
          academic_year_id: selectedYearId || null,
          section_id: selectedSectionId || null,
          campus_id: campusId || null,
          output_format: format,
          locale,
        },
      });
      setBanner({ kind: "ok", text: isAr ? `تم توليد حزمة الشهادات الرسمية بهوية ${instTerms.entityDefiniteAr}.` : "Generated Tenant-Branded Report Cards pack." });
    } catch (e) {
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Report card print failed" });
    } finally {
      setPrintingPdf(false);
    }
  }

  const dirtyCount = Object.keys(dirtyCells).length;
  const anyLocked = Boolean(grid?.entries.some((e) => e.is_locked));
  const allPublished = Boolean(grid && grid.entries.length > 0 && grid.entries.every((e) => e.is_published));
  const filteredTerms = useMemo(
    () => terms.filter((t) => !selectedYearId || t.academic_year_id === selectedYearId),
    [terms, selectedYearId],
  );

  return (
    <div className="space-y-5" dir={isAr ? "rtl" : "ltr"}>
      {/* Header */}
      <div className="rounded-2xl border border-slate-200 bg-gradient-to-r from-emerald-950 via-teal-900 to-slate-900 p-5 text-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1 text-[11px] font-bold text-emerald-200">
              {isAr ? "سجل الدرجات المؤسسي الموزون · أوزان الفئات والمعدل والترتيب" : "Enterprise Weighted Gradebook · Categories, GPA & Class Rank"}
            </div>
            <h2 className="mt-2 text-xl font-extrabold">
              {isAr ? "استوديو سجل الدرجات والشهادات الرسمية" : "Weighted Gradebook & Report Cards Studio"}
            </h2>
            <p className="mt-1 text-xs text-emerald-100/80">
              {isAr
                ? "جدول تفاعلي يدعم التنقل بلوحة المفاتيح (الأسهم/Enter)، المزامنة المباشرة من الاختبارات الإلكترونية والواجبات، قفل الاعتماد، وطباعة الشهادات الجماعية."
                : "Keyboard-navigable Excel-like grid (Arrow keys / Enter), 1-click Online Exam & LMS sync, moderation lock, Portal publish, and Batch Branded Report Cards."}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {showCreditHourTab && (
              <div className="flex rounded-xl bg-white/10 p-1 text-xs font-bold">
                <button
                  type="button"
                  onClick={() => setStudioTab("gradebook")}
                  className={`rounded-lg px-3 py-1.5 transition ${
                    studioTab === "gradebook" ? "bg-white text-slate-900" : "text-white hover:bg-white/10"
                  }`}
                >
                  {isAr ? "جدول الدرجات" : "Gradebook Grid"}
                </button>
                <button
                  type="button"
                  onClick={() => setStudioTab("credit_transcript")}
                  className={`rounded-lg px-3 py-1.5 transition ${
                    studioTab === "credit_transcript" ? "bg-white text-slate-900" : "text-white hover:bg-white/10"
                  }`}
                >
                  🎓 {isAr ? "الساعات المعتمدة والسجل الأكاديمي" : "Credit Hours & Transcript"}
                </button>
              </div>
            )}
            <button
              type="button"
              onClick={() => setScaleModalOpen(true)}
              className="rounded-xl bg-white/10 px-3 py-2 text-xs font-bold text-white hover:bg-white/20"
            >
              ⚖️ {isAr ? "مقاييس التقدير" : "Grading Scales"}
            </button>
            <button
              type="button"
              disabled={printingPdf}
              onClick={() => handleBatchPrintReportCards("merged_pdf")}
              className="rounded-xl bg-white px-3.5 py-2 text-xs font-extrabold text-slate-900 shadow hover:bg-emerald-50 disabled:opacity-60"
            >
              🖨️ {isAr ? "طباعة الشهادات (PDF)" : "Batch Report Cards (PDF)"}
            </button>
            <button
              type="button"
              disabled={printingPdf}
              onClick={() => handleBatchPrintReportCards("zip")}
              className="rounded-xl bg-emerald-500 px-3 py-2 text-xs font-bold text-white hover:bg-emerald-600 disabled:opacity-60"
            >
              📦 ZIP
            </button>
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

      {/* University Credit-Hour Registration & Official Transcript Summary View */}
      {showCreditHourTab && studioTab === "credit_transcript" && (
        <div className="space-y-4 rounded-2xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-3 dark:border-white/10">
            <div>
              <h3 className="text-sm font-extrabold">
                🎓 {isAr ? "تسجيل الساعات المعتمدة وملخص السجل الأكاديمي (GPA)" : "Credit-Hour Registration & Official Transcript Summary"}
              </h3>
              <p className="text-[11px] text-slate-500">
                {isAr
                  ? "احتساب تلقائي للساعات المسجلة والمكتسبة والمعدل التراكمي مع طباعة السجل الأكاديمي الرسمي PDF بختم المنشأة ورمز QR."
                  : "Live enrolled/earned credit hours and cumulative GPA calculation with one-click Tenant-Branded Official Transcript PDF."}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={selectedTranscriptStudentId}
                onChange={(e) => setSelectedTranscriptStudentId(e.target.value)}
                className="rounded-lg border px-3 py-1.5 font-semibold dark:bg-slate-950"
              >
                <option value="">{isAr ? "اختر الطالب الجامعي..." : "Select Student..."}</option>
                {transcriptStudents.map((s) => (
                  <option key={s.id} value={s.id}>
                    {isAr ? s.full_name_ar || s.full_name_en : s.full_name_en || s.full_name_ar} ({s.admission_no})
                  </option>
                ))}
              </select>
              {selectedTranscriptStudentId && (
                <a
                  href={`/api/v1/academics/students/${selectedTranscriptStudentId}/transcript-pdf?lang=${locale}`}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-lg bg-indigo-600 px-3.5 py-1.5 font-bold text-white hover:bg-indigo-700"
                >
                  🖨️ {isAr ? "السجل الأكاديمي الرسمي PDF" : "Official Transcript PDF"}
                </a>
              )}
            </div>
          </div>

          {loadingTranscript ? (
            <div className="py-8 text-center text-slate-500">
              {isAr ? "جاري احتساب الساعات المعتمدة والمعدل التراكمي..." : "Computing enrolled credits & cumulative GPA..."}
            </div>
          ) : !transcriptData ? (
            <div className="py-8 text-center text-slate-400">
              {isAr ? "اختر طالباً لعرض ملخص الساعات المعتمدة والسجل الأكاديمي." : "Select a student to inspect credit hours & transcript summary."}
            </div>
          ) : (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-4">
                <div className="rounded-xl border bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-800">
                  <div className="text-[11px] text-slate-500">{isAr ? "الساعات المسجلة" : "Enrolled Credits"}</div>
                  <div className="mt-1 font-mono text-lg font-extrabold text-indigo-700 dark:text-indigo-300">
                    {transcriptData.enrolled_credit_hours.toFixed(1)}
                  </div>
                </div>
                <div className="rounded-xl border bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-800">
                  <div className="text-[11px] text-slate-500">{isAr ? "الساعات المكتسبة" : "Earned Credits"}</div>
                  <div className="mt-1 font-mono text-lg font-extrabold text-emerald-700 dark:text-emerald-400">
                    {transcriptData.earned_credit_hours.toFixed(1)} / {transcriptData.student.required_credit_hours}
                  </div>
                </div>
                <div className="rounded-xl border bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-800">
                  <div className="text-[11px] text-slate-500">{isAr ? "المعدل التراكمي (CGPA)" : "Cumulative GPA"}</div>
                  <div className="mt-1 font-mono text-lg font-extrabold text-slate-900 dark:text-white">
                    {transcriptData.cumulative_gpa.toFixed(2)} / 4.00
                  </div>
                </div>
                <div className="rounded-xl border bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-800">
                  <div className="text-[11px] text-slate-500">{isAr ? "الوضع الأكاديمي" : "Academic Standing"}</div>
                  <div className="mt-1 text-xs font-extrabold text-teal-700 dark:text-teal-300">
                    {isAr ? transcriptData.academic_standing_ar : transcriptData.academic_standing_en}
                  </div>
                </div>
              </div>

              {transcriptData.courses.length === 0 ? (
                <div className="rounded-xl border border-dashed p-6 text-center text-slate-500">
                  {isAr ? "لا توجد مقررات مسجلة أو مرصودة لهذا الطالب بعد." : "No courses registered or graded for this student yet."}
                </div>
              ) : (
                <div className="overflow-x-auto rounded-xl border dark:border-white/10">
                  <table className="w-full text-start">
                    <thead className="border-b bg-slate-50 dark:bg-slate-800">
                      <tr>
                        <th className="px-3 py-2">{isAr ? "الرمز" : "Code"}</th>
                        <th className="px-3 py-2">{isAr ? "المقرر" : "Course"}</th>
                        <th className="px-3 py-2">{isAr ? "الساعات" : "Credits"}</th>
                        <th className="px-3 py-2">{isAr ? "النسبة %" : "Score %"}</th>
                        <th className="px-3 py-2">{isAr ? "التقدير" : "Grade"}</th>
                        <th className="px-3 py-2">{isAr ? "النقاط" : "GPA"}</th>
                        <th className="px-3 py-2">{isAr ? "نقاط الجودة" : "Quality Pts"}</th>
                        <th className="px-3 py-2">{isAr ? "الحالة" : "Status"}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y dark:divide-white/5">
                      {transcriptData.courses.map((c, idx) => (
                        <tr key={`${c.subject_id}-${idx}`}>
                          <td className="px-3 py-2 font-mono font-bold">{c.course_code}</td>
                          <td className="px-3 py-2 font-semibold">{isAr ? c.course_name_ar : c.course_name_en}</td>
                          <td className="px-3 py-2 font-mono">{c.credit_hours.toFixed(1)}</td>
                          <td className="px-3 py-2 font-mono">{c.percentage !== null ? `${c.percentage.toFixed(1)}%` : "—"}</td>
                          <td className="px-3 py-2 font-mono font-bold">{c.letter_grade}</td>
                          <td className="px-3 py-2 font-mono">{c.gpa_points !== null ? c.gpa_points.toFixed(2) : "—"}</td>
                          <td className="px-3 py-2 font-mono">{c.quality_points.toFixed(2)}</td>
                          <td className="px-3 py-2">
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                c.status === "PASSED"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : c.status === "FAILED"
                                    ? "bg-rose-100 text-rose-800"
                                    : "bg-sky-100 text-sky-800"
                              }`}
                            >
                              {c.status}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {(!showCreditHourTab || studioTab === "gradebook") && (
      <>
      {/* Filter Selectors */}
      <div className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs md:grid-cols-5">
        <div>
          <label className="text-[11px] font-bold text-slate-500">{isAr ? "العام الدراسي" : "Academic Year"}</label>
          <select
            value={selectedYearId}
            onChange={(e) => { setSelectedYearId(e.target.value); setSelectedTermId(""); }}
            className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold"
          >
            {years.map((y) => (
              <option key={y.id} value={y.id}>{isAr ? y.name_ar : y.name_en}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="text-[11px] font-bold text-slate-500">{isAr ? "الفصل الدراسي" : "Academic Term"}</label>
          <select
            value={selectedTermId}
            onChange={(e) => setSelectedTermId(e.target.value)}
            className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold"
          >
            <option value="">{isAr ? "كل الفصول" : "All Terms"}</option>
            {filteredTerms.map((t) => (
              <option key={t.id} value={t.id}>{isAr ? t.name_ar : t.name_en}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="text-[11px] font-bold text-slate-500">{isAr ? "المادة الدراسية" : "Subject"}</label>
          <select
            value={selectedSubjectId}
            onChange={(e) => setSelectedSubjectId(e.target.value)}
            className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold"
          >
            {subjects.map((s) => (
              <option key={s.id} value={s.id}>{isAr ? s.name_ar : s.name_en} ({s.code})</option>
            ))}
          </select>
        </div>
        <div>
          <label className="text-[11px] font-bold text-slate-500">{isAr ? "الشعبة" : "Section"}</label>
          <select
            value={selectedSectionId}
            onChange={(e) => setSelectedSectionId(e.target.value)}
            className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold"
          >
            <option value="">{instTerms.allSections}</option>
            {sections.map((s) => (
              <option key={s.id} value={s.id}>
                {(isAr ? s.program_name_ar : s.program_name_en) ? `${isAr ? s.program_name_ar : s.program_name_en} — ` : ""}
                {isAr ? s.name_ar : s.name_en}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="text-[11px] font-bold text-slate-500">{isAr ? "مقياس التقدير" : "Grading Scale"}</label>
          <select
            value={selectedScaleId}
            onChange={(e) => setSelectedScaleId(e.target.value)}
            className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold"
          >
            <option value="">{isAr ? "المقياس الافتراضي" : "Default Scale"}</option>
            {scales.map((sc) => (
              <option key={sc.id} value={sc.id}>{isAr ? sc.name_ar : sc.name_en}</option>
            ))}
          </select>
        </div>
      </div>

      {/* Category Weights Strip + Action Toolbar */}
      {grid && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="flex flex-wrap items-center gap-2">
            {grid.categories.map((cat, idx) => (
              <span
                key={cat.id}
                className={`rounded-full border px-3 py-1 text-xs font-bold ${CAT_COLORS[idx % CAT_COLORS.length]}`}
              >
                {isAr ? cat.name_ar : cat.name_en}: {cat.weight_pct}%
              </span>
            ))}
            <span
              className={`rounded-full px-3 py-1 text-xs font-extrabold ${
                grid.is_valid_100_pct
                  ? "bg-emerald-100 text-emerald-800"
                  : "bg-amber-100 text-amber-800"
              }`}
            >
              {isAr ? "المجموع:" : "Sum:"} {grid.total_weight_pct}% {grid.is_valid_100_pct ? "✓" : "⚠"}
            </span>
            <button
              type="button"
              onClick={() => setCatModalOpen(true)}
              className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-100"
            >
              ⚙️ {isAr ? "إدارة الأوزان" : "Manage Weights"}
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setEntryForm((f) => ({ ...f, category_id: grid.categories[0]?.id || "" }));
                setEntryModalOpen(true);
              }}
              disabled={grid.categories.length === 0}
              className="rounded-xl border border-blue-200 bg-blue-50 px-3 py-2 text-xs font-bold text-blue-700 hover:bg-blue-100 disabled:opacity-50"
            >
              + {isAr ? "عمود جديد" : "Add Column"}
            </button>
            <button
              type="button"
              onClick={() => {
                setSyncForm({
                  source_type: "REMOTE_EXAM",
                  source_id: grid.available_exam_sessions[0]?.id || "",
                  category_id: grid.categories[0]?.id || "",
                });
                setSyncModalOpen(true);
              }}
              className="rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-700"
            >
              🔄 {isAr ? "مزامنة من اختبار / واجب LMS" : "Sync from Exam / LMS"}
            </button>
            <button
              type="button"
              onClick={() => handleToggleLock(!anyLocked)}
              className={`rounded-xl border px-3 py-2 text-xs font-bold ${
                anyLocked
                  ? "border-amber-300 bg-amber-50 text-amber-800"
                  : "border-slate-200 bg-white text-slate-700"
              }`}
            >
              {anyLocked ? (isAr ? "🔓 فتح القفل" : "🔓 Unlock") : (isAr ? "🔒 قفل للاعتماد" : "🔒 Lock")}
            </button>
            <button
              type="button"
              onClick={() => handleTogglePublish(!allPublished)}
              className={`rounded-xl px-3 py-2 text-xs font-bold text-white ${
                allPublished ? "bg-slate-600 hover:bg-slate-700" : "bg-emerald-600 hover:bg-emerald-700"
              }`}
            >
              {allPublished ? (isAr ? "✓ منشور للبوابة" : "✓ Published") : (isAr ? "📢 نشر للبوابة" : "📢 Publish to Portal")}
            </button>
            <button
              type="button"
              disabled={dirtyCount === 0 || savingBulk}
              onClick={handleBulkSave}
              className="rounded-xl bg-blue-600 px-4 py-2 text-xs font-extrabold text-white shadow hover:bg-blue-700 disabled:opacity-40"
            >
              💾 {isAr ? `حفظ التعديلات (${dirtyCount})` : `Save Changes (${dirtyCount})`}
            </button>
          </div>
        </div>
      )}

      {/* Main Excel-Like Spreadsheet Grid */}
      {loading ? (
        <div className="rounded-2xl border bg-white p-10 text-center text-xs text-slate-500">
          {isAr ? "جاري تحميل سجل الدرجات الموزون..." : "Loading weighted gradebook spreadsheet..."}
        </div>
      ) : !grid || grid.categories.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr="لم يتم إعداد فئات الأوزان لهذه المادة بعد"
          titleEn="No weighted assessment categories configured yet"
          descAr="ابدأ بتطبيق التوزيع القياسي (الواجبات 15%، الاختبارات القصيرة 15%، النصفي 25%، النهائي 45%) أو أضف فئاتك المخصصة."
          descEn="Start with the 1-click preset (Homework 15%, Quizzes 15%, Midterm 25%, Final 45%) or create custom categories."
          ctaLabelAr="تطبيق التوزيع القياسي (100%)"
          ctaLabelEn="Apply 15/15/25/45 Preset (100%)"
          onAdd={handleApplyPreset}
        />
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs">
          <table className="w-full border-collapse text-xs">
            <thead>
              {/* Row 1: Category Group Headers */}
              <tr className="border-b bg-slate-100">
                <th rowSpan={2} className="sticky start-0 z-10 min-w-[200px] border-e bg-slate-100 p-3 text-start font-extrabold text-slate-800">
                  {isAr ? "الطالب / الرقم الأكاديمي" : "Student / Admission No"}
                </th>
                {groupedColumns.map((g) => (
                  <th
                    key={g.category.id}
                    colSpan={Math.max(1, g.entries.length) + 1}
                    className={`border-e p-2 text-center font-extrabold ${g.colorCls}`}
                  >
                    {isAr ? g.category.name_ar : g.category.name_en} ({g.category.weight_pct}%)
                  </th>
                ))}
                <th rowSpan={2} className="min-w-[85px] border-e bg-slate-900 p-2 text-center font-extrabold text-white">
                  {isAr ? "الموزون %" : "Weighted %"}
                </th>
                <th rowSpan={2} className="min-w-[65px] border-e bg-slate-900 p-2 text-center font-extrabold text-white">
                  {isAr ? "التقدير" : "Grade"}
                </th>
                <th rowSpan={2} className="min-w-[60px] border-e bg-slate-900 p-2 text-center font-extrabold text-white">
                  GPA
                </th>
                <th rowSpan={2} className="min-w-[60px] bg-slate-900 p-2 text-center font-extrabold text-white">
                  {isAr ? "الترتيب" : "Rank"}
                </th>
              </tr>

              {/* Row 2: Individual Assessment Columns */}
              <tr className="border-b bg-slate-50 text-[11px]">
                {groupedColumns.map((g) => (
                  <React.Fragment key={g.category.id}>
                    {g.entries.length === 0 ? (
                      <th className="border-e p-2 text-center text-slate-400 italic">
                        {isAr ? "بلا أعمدة" : "No cols"}
                      </th>
                    ) : (
                      g.entries.map((ent) => (
                        <th key={ent.id} className="min-w-[115px] border-e p-2 text-center">
                          <div className="font-bold text-slate-800">
                            {isAr ? ent.title_ar : ent.title_en}
                          </div>
                          <div className="mt-0.5 flex items-center justify-center gap-1 font-mono text-[10px] text-slate-500">
                            <span>/{ent.max_score}</span>
                            {ent.exam_session_id && <span title="Online Exam">🖥️</span>}
                            {ent.lms_assignment_id && <span title="LMS Assignment">📚</span>}
                            {ent.is_locked && <span title="Locked">🔒</span>}
                            {ent.is_published && <span title="Published">📢</span>}
                          </div>
                        </th>
                      ))
                    )}
                    <th className="min-w-[68px] border-e bg-slate-100/80 p-2 text-center font-bold text-slate-600">
                      {isAr ? "معدل الفئة" : "Cat %"}
                    </th>
                  </React.Fragment>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y">
              {computedStudents.length === 0 ? (
                <tr>
                  <td colSpan={100} className="p-8 text-center text-xs text-slate-500">
                    {isAr ? "لا يوجد طلاب مسجلون في هذا النطاق." : "No enrolled students found in this scope."}
                  </td>
                </tr>
              ) : (
                computedStudents.map((st, rowIdx) => {
                  let colCursor = 0;
                  return (
                    <tr key={st.student_id} className="hover:bg-blue-50/30">
                      <td className="sticky start-0 z-10 border-e bg-white p-2.5">
                        <div className="font-bold text-slate-900">{isAr ? st.full_name_ar : st.full_name_en}</div>
                        <div className="font-mono text-[10px] text-slate-500">
                          {st.admission_no} {st.roll_number ? `· #${st.roll_number}` : ""}
                        </div>
                      </td>
                      {groupedColumns.map((g) => (
                        <React.Fragment key={g.category.id}>
                          {g.entries.length === 0 ? (
                            <td className="border-e p-2 text-center text-slate-300">—</td>
                          ) : (
                            g.entries.map((ent) => {
                              const myCol = colCursor++;
                              const cellKey = `${st.student_id}::${ent.id}`;
                              const dirty = dirtyCells[cellKey];
                              const base = st.scores[ent.id];
                              const rawVal = dirty ? dirty.raw_score : (base?.raw_score ?? null);
                              const isExcused = dirty ? dirty.excused : Boolean(base?.excused);
                              const comment = dirty ? dirty.comment : (base?.comment || "");
                              const isDirty = Boolean(dirty);
                              const locked = ent.is_locked || Boolean(base?.locked_at);

                              return (
                                <td
                                  key={ent.id}
                                  className={`border-e p-1.5 text-center ${
                                    isDirty ? "bg-amber-50" : isExcused ? "bg-slate-100" : ""
                                  }`}
                                >
                                  <div className="flex items-center justify-center gap-1">
                                    <input
                                      ref={(el) => {
                                        cellInputRefs.current[`${rowIdx}-${myCol}`] = el;
                                      }}
                                      type="number"
                                      min={0}
                                      max={ent.max_score}
                                      step="0.5"
                                      disabled={locked || isExcused}
                                      value={rawVal === null ? "" : String(rawVal)}
                                      onKeyDown={(e) => handleCellKeyDown(e, rowIdx, myCol)}
                                      onChange={(e) => {
                                        const txt = e.target.value.trim();
                                        const parsed = txt === "" ? null : Number(txt);
                                        updateCell(st.student_id, ent, parsed, isExcused, comment);
                                      }}
                                      className="w-16 rounded-lg border border-slate-200 px-1.5 py-1 text-center font-mono text-xs font-bold focus:border-blue-500 focus:outline-none disabled:bg-slate-100"
                                    />
                                    {!locked && (
                                      <button
                                        type="button"
                                        title={isAr ? "عذر (استثناء من المتوسط)" : "Toggle Excused"}
                                        onClick={() => updateCell(st.student_id, ent, rawVal, !isExcused, comment)}
                                        className={`rounded px-1 py-0.5 text-[9px] font-bold ${
                                          isExcused ? "bg-slate-700 text-white" : "bg-slate-100 text-slate-500 hover:bg-slate-200"
                                        }`}
                                      >
                                        EX
                                      </button>
                                    )}
                                  </div>
                                </td>
                              );
                            })
                          )}
                          <td className="border-e bg-slate-50/70 p-2 text-center font-mono text-[11px] font-bold text-slate-700">
                            {st.live_cat_avgs[g.category.id] !== null && st.live_cat_avgs[g.category.id] !== undefined
                              ? `${st.live_cat_avgs[g.category.id]}%`
                              : "—"}
                          </td>
                        </React.Fragment>
                      ))}
                      <td className="border-e bg-slate-50 p-2 text-center font-mono font-extrabold text-slate-900">
                        {st.live_active_weight > 0 ? `${st.live_pct}%` : "—"}
                      </td>
                      <td className="border-e p-2 text-center">
                        <span
                          className={`rounded-full px-2 py-0.5 font-mono text-[11px] font-extrabold ${
                            st.live_letter.startsWith("A")
                              ? "bg-emerald-100 text-emerald-800"
                              : st.live_letter.startsWith("B")
                                ? "bg-blue-100 text-blue-800"
                                : st.live_letter.startsWith("C")
                                  ? "bg-amber-100 text-amber-800"
                                  : st.live_letter === "F"
                                    ? "bg-rose-100 text-rose-800"
                                    : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {st.live_letter}
                        </span>
                      </td>
                      <td className="border-e p-2 text-center font-mono font-bold text-indigo-700">
                        {st.live_active_weight > 0 ? st.live_gpa.toFixed(2) : "—"}
                      </td>
                      <td className="p-2 text-center font-mono font-extrabold text-slate-700">
                        {st.live_rank ? `#${st.live_rank}` : "—"}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* Manage Categories & Weights Modal */}
      <CrudModal
        open={catModalOpen}
        isAr={isAr}
        title={isAr ? "إدارة فئات التقييم وأوزانها (المجموع = 100%)" : "Manage Assessment Categories & Weights (Total = 100%)"}
        onClose={() => setCatModalOpen(false)}
        onSubmit={handleAddCategory}
        submitLabelAr="إضافة فئة"
        submitLabelEn="Add Category"
        busy={modalBusy}
        maxWidthClass="max-w-xl"
      >
        <div className="space-y-3">
          {grid && grid.categories.length === 0 && (
            <button
              type="button"
              onClick={handleApplyPreset}
              className="w-full rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white"
            >
              ⚡ {isAr ? "تطبيق التوزيع القياسي (واجبات 15% + قصيرة 15% + نصفي 25% + نهائي 45%)" : "Apply Standard Preset (HW 15% + Quizzes 15% + Midterm 25% + Final 45%)"}
            </button>
          )}
          {grid && grid.categories.length > 0 && (
            <div className="space-y-1.5">
              {grid.categories.map((c) => (
                <div key={c.id} className="flex items-center justify-between rounded-xl border bg-slate-50 px-3 py-2 text-xs">
                  <span className="font-bold">
                    {isAr ? c.name_ar : c.name_en} — <span className="font-mono text-blue-700">{c.weight_pct}%</span>
                  </span>
                  <button
                    type="button"
                    onClick={() => handleDeleteCategory(c.id)}
                    className="rounded-lg border border-rose-200 bg-white px-2 py-0.5 text-[11px] font-bold text-rose-600"
                  >
                    {isAr ? "حذف" : "Delete"}
                  </button>
                </div>
              ))}
              <div className="text-end font-mono text-xs font-bold text-slate-600">
                {isAr ? "إجمالي الأوزان:" : "Total Weight:"} {grid.total_weight_pct}% / 100%
              </div>
            </div>
          )}
          <div className="grid gap-2 border-t pt-3 md:grid-cols-3">
            <input
              required
              placeholder={isAr ? "اسم الفئة (EN)" : "Category (EN)"}
              value={catForm.name_en}
              onChange={(e) => setCatForm({ ...catForm, name_en: e.target.value })}
              className="rounded-xl border px-3 py-2 text-xs"
            />
            <input
              placeholder={isAr ? "اسم الفئة (AR)" : "Category (AR)"}
              value={catForm.name_ar}
              onChange={(e) => setCatForm({ ...catForm, name_ar: e.target.value })}
              className="rounded-xl border px-3 py-2 text-xs"
            />
            <input
              type="number"
              required
              min={1}
              max={100}
              placeholder="Weight %"
              value={catForm.weight_pct}
              onChange={(e) => setCatForm({ ...catForm, weight_pct: e.target.value })}
              className="rounded-xl border px-3 py-2 text-xs"
            />
          </div>
        </div>
      </CrudModal>

      {/* Add Gradebook Column Modal */}
      <CrudModal
        open={entryModalOpen}
        isAr={isAr}
        title={isAr ? "إضافة عمود تقييم جديد" : "Add Gradebook Column"}
        onClose={() => setEntryModalOpen(false)}
        onSubmit={handleAddEntry}
        submitLabelAr="إضافة العمود"
        submitLabelEn="Create Column"
        busy={modalBusy}
      >
        <div className="grid gap-3 md:grid-cols-2">
          <div className="md:col-span-2">
            <label className="text-[11px] font-bold">{isAr ? "الفئة" : "Category"} *</label>
            <select
              required
              value={entryForm.category_id}
              onChange={(e) => setEntryForm({ ...entryForm, category_id: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              {grid?.categories.map((c) => (
                <option key={c.id} value={c.id}>{isAr ? c.name_ar : c.name_en} ({c.weight_pct}%)</option>
              ))}
            </select>
          </div>
          <input
            required
            placeholder={isAr ? "العنوان (EN)" : "Column Title (EN)"}
            value={entryForm.title_en}
            onChange={(e) => setEntryForm({ ...entryForm, title_en: e.target.value })}
            className="rounded-xl border px-3 py-2 text-xs"
          />
          <input
            placeholder={isAr ? "العنوان (AR)" : "Column Title (AR)"}
            value={entryForm.title_ar}
            onChange={(e) => setEntryForm({ ...entryForm, title_ar: e.target.value })}
            className="rounded-xl border px-3 py-2 text-xs"
          />
          <input
            type="number"
            required
            min={1}
            value={entryForm.max_score}
            onChange={(e) => setEntryForm({ ...entryForm, max_score: e.target.value })}
            className="rounded-xl border px-3 py-2 text-xs"
            placeholder="Max Score"
          />
          <input
            type="date"
            value={entryForm.entry_date}
            onChange={(e) => setEntryForm({ ...entryForm, entry_date: e.target.value })}
            className="rounded-xl border px-3 py-2 text-xs"
          />
        </div>
      </CrudModal>

      {/* Sync from Online Exam / LMS Assignment Modal */}
      <CrudModal
        open={syncModalOpen}
        isAr={isAr}
        title={isAr ? "مزامنة الدرجات من اختبار إلكتروني أو واجب LMS" : "Sync Scores from Online Exam / LMS Assignment"}
        onClose={() => setSyncModalOpen(false)}
        onSubmit={handleSyncFromSource}
        submitLabelAr="مزامنة الآن"
        submitLabelEn="Sync Scores Now"
        busy={modalBusy}
      >
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2">
            {(["REMOTE_EXAM", "LMS_ASSIGNMENT"] as const).map((st) => (
              <button
                key={st}
                type="button"
                onClick={() =>
                  setSyncForm({
                    ...syncForm,
                    source_type: st,
                    source_id:
                      st === "REMOTE_EXAM"
                        ? grid?.available_exam_sessions[0]?.id || ""
                        : grid?.available_lms_assignments[0]?.id || "",
                  })
                }
                className={`rounded-xl border p-2.5 text-xs font-bold ${
                  syncForm.source_type === st ? "border-indigo-600 bg-indigo-50 text-indigo-800" : "bg-white text-slate-600"
                }`}
              >
                {st === "REMOTE_EXAM"
                  ? isAr ? "🖥️ اختبار إلكتروني" : "🖥️ Online Exam"
                  : isAr ? "📚 واجب LMS" : "📚 LMS Assignment"}
              </button>
            ))}
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "اختر المصدر" : "Select Source"} *</label>
            <select
              required
              value={syncForm.source_id}
              onChange={(e) => setSyncForm({ ...syncForm, source_id: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              <option value="">—</option>
              {syncForm.source_type === "REMOTE_EXAM"
                ? grid?.available_exam_sessions.map((ex) => (
                    <option key={ex.id} value={ex.id}>
                      {ex.exam_code} — {isAr ? ex.title_ar : ex.title_en} ({ex.graded_count} graded)
                    </option>
                  ))
                : grid?.available_lms_assignments.map((asg) => (
                    <option key={asg.id} value={asg.id}>
                      {asg.course_code} — {isAr ? asg.title_ar : asg.title_en} ({asg.graded_count} graded)
                    </option>
                  ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] font-bold">{isAr ? "فئة سجل الدرجات المستهدفة" : "Target Gradebook Category"}</label>
            <select
              value={syncForm.category_id}
              onChange={(e) => setSyncForm({ ...syncForm, category_id: e.target.value })}
              className="mt-1 w-full rounded-xl border px-3 py-2 text-xs"
            >
              {grid?.categories.map((c) => (
                <option key={c.id} value={c.id}>{isAr ? c.name_ar : c.name_en} ({c.weight_pct}%)</option>
              ))}
            </select>
          </div>
        </div>
      </CrudModal>

      {/* Grading Scale Viewer Modal */}
      <CrudModal
        open={scaleModalOpen}
        isAr={isAr}
        title={isAr ? "مقياس التقديرات والمعدل التراكمي (GPA)" : "Tenant Grading Scale & GPA Bands"}
        onClose={() => setScaleModalOpen(false)}
      >
        {grid?.grading_scale && (
          <div className="space-y-2">
            <div className="text-xs font-bold text-slate-700">
              {isAr ? grid.grading_scale.name_ar : grid.grading_scale.name_en} ({grid.grading_scale.code})
            </div>
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b bg-slate-50">
                  <th className="p-2 text-start">{isAr ? "التقدير" : "Letter"}</th>
                  <th className="p-2 text-center">{isAr ? "النطاق %" : "Range %"}</th>
                  <th className="p-2 text-center">GPA</th>
                  <th className="p-2 text-start">{isAr ? "الوصف" : "Label"}</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {(grid.grading_scale.bands_json || []).map((b, i) => (
                  <tr key={i}>
                    <td className="p-2 font-mono font-extrabold text-blue-700">{b.letter}</td>
                    <td className="p-2 text-center font-mono">{b.min_pct}% – {b.max_pct}%</td>
                    <td className="p-2 text-center font-mono font-bold">{Number(b.gpa).toFixed(2)}</td>
                    <td className="p-2">{isAr ? b.label_ar : b.label_en}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CrudModal>
      </>
      )}
    </div>
  );
}
