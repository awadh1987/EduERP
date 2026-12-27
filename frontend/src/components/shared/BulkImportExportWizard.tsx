"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";

interface BulkColumnMeta {
  key: string;
  label_en: string;
  label_ar: string;
  required: boolean;
  lookup_key?: string | null;
  enum_values?: string[] | null;
}

interface BulkModuleMeta {
  module_key: string;
  title_en: string;
  title_ar: string;
  category_en: string;
  category_ar: string;
  supports_zip_media: boolean;
  columns: BulkColumnMeta[];
}

interface PreviewRowItem {
  row_index: number;
  status: "CREATE" | "UPDATE" | "ERROR";
  data: Record<string, unknown>;
  errors: Array<{ field: string; message_en: string; message_ar: string }>;
}

interface PreviewResponse {
  job_id: string;
  status: string;
  module_key: string;
  file_name: string;
  file_format: string;
  total_rows: number;
  valid_rows: number;
  error_rows: number;
  create_count: number;
  update_count: number;
  can_commit_all: boolean;
  can_commit_skip_errors: boolean;
  error_report_available: boolean;
  error_report_url?: string | null;
  rows: PreviewRowItem[];
  errors: Array<{ row_index: number; field: string; message_en: string; message_ar: string }>;
}

interface BulkJobHistoryItem {
  id: string;
  module_key: string;
  file_name?: string | null;
  file_format: string;
  status: string;
  total_rows: number;
  valid_rows: number;
  error_rows: number;
  created_count: number;
  updated_count: number;
  committed_rows: number;
  error_report_available: boolean;
  error_report_url?: string | null;
  created_at?: string | null;
  completed_at?: string | null;
}

interface SimpleOption {
  id: string;
  code?: string;
  name_en?: string;
  name_ar?: string;
  section_code?: string;
}

export interface BulkImportExportWizardProps {
  isOpen: boolean;
  onClose: () => void;
  activeCampusId?: string;
  activeYearId?: string;
  initialModule?: string;
  initialMode?: "import" | "export";
  onCommitted?: () => void;
}

const FALLBACK_MODULES: BulkModuleMeta[] = [
  { module_key: "students_and_guardians", title_en: "Students & Guardians", title_ar: "الطلاب وأولياء الأمور", category_en: "SIS", category_ar: "شؤون الطلاب", supports_zip_media: true, columns: [] },
  { module_key: "admissions", title_en: "Admission Applications", title_ar: "طلبات القبول والتسجيل", category_en: "SIS", category_ar: "شؤون الطلاب", supports_zip_media: false, columns: [] },
  { module_key: "hr_staff", title_en: "HR & Staff Directory", title_ar: "الموارد البشرية والكادر الوظيفي", category_en: "HR", category_ar: "الموارد البشرية", supports_zip_media: true, columns: [] },
  { module_key: "academics_structure", title_en: "Academics Structure", title_ar: "الهيكل الأكاديمي", category_en: "Academics", category_ar: "الشؤون الأكاديمية", supports_zip_media: false, columns: [] },
  { module_key: "attendance", title_en: "Student Attendance", title_ar: "حضور وغياب الطلاب", category_en: "Academics", category_ar: "الشؤون الأكاديمية", supports_zip_media: false, columns: [] },
  { module_key: "gradebook_marks", title_en: "Gradebook & Exam Marks", title_ar: "سجل الدرجات والاختبارات", category_en: "Academics", category_ar: "الشؤون الأكاديمية", supports_zip_media: false, columns: [] },
  { module_key: "coa_accounts", title_en: "Chart of Accounts (CoA)", title_ar: "دليل الحسابات (CoA)", category_en: "Finance", category_ar: "المالية والمحاسبة", supports_zip_media: false, columns: [] },
  { module_key: "journal_entries", title_en: "Journal Entries (Balanced)", title_ar: "قيود اليومية (متوازنة)", category_en: "Finance", category_ar: "المالية والمحاسبة", supports_zip_media: false, columns: [] },
  { module_key: "fee_structures", title_en: "Fee Structures", title_ar: "هياكل الرسوم والتسعير", category_en: "Tuition", category_ar: "الرسوم الدراسية", supports_zip_media: false, columns: [] },
  { module_key: "student_tuition_assignments", title_en: "Student Tuition Assignments", title_ar: "تخصيص الرسوم والأقساط للطلاب", category_en: "Tuition", category_ar: "الرسوم الدراسية", supports_zip_media: false, columns: [] },
  { module_key: "vendors", title_en: "Vendors & Suppliers", title_ar: "الموردون والذمم الدائنة", category_en: "Procurement", category_ar: "المشتريات", supports_zip_media: false, columns: [] },
  { module_key: "budget_lines", title_en: "Annual Budget Lines (12-Month)", title_ar: "بنود الموازنة السنوية (12 شهراً)", category_en: "Finance", category_ar: "المالية والموازنة", supports_zip_media: false, columns: [] },
  { module_key: "fixed_assets", title_en: "Fixed Assets Register", title_ar: "سجل الأصول الثابتة", category_en: "Finance", category_ar: "المالية والأصول", supports_zip_media: false, columns: [] },
  { module_key: "library_books", title_en: "Library Books", title_ar: "كتب وفهرس المكتبة", category_en: "Library", category_ar: "المكتبة", supports_zip_media: false, columns: [] },
  { module_key: "inventory_items", title_en: "Inventory Items", title_ar: "المخزون والمستودعات", category_en: "Operations", category_ar: "المستودعات", supports_zip_media: false, columns: [] },
];

export function BulkImportExportWizard({
  isOpen,
  onClose,
  activeCampusId = "",
  activeYearId = "",
  initialModule,
  initialMode,
  onCommitted,
}: BulkImportExportWizardProps) {
  const { isAr, dir, locale, brand } = useLocale();
  const terms = getInstitutionTerms(brand.institution_type, locale);
  const [modeTab, setModeTab] = useState<"import" | "export">(initialMode || "import");
  const [step, setStep] = useState<1 | 2 | 3>(1);

  const [modules, setModules] = useState<BulkModuleMeta[]>(FALLBACK_MODULES);
  const [selectedModule, setSelectedModule] = useState<string>(initialModule || "students_and_guardians");
  const [campuses, setCampuses] = useState<SimpleOption[]>([]);
  const [years, setYears] = useState<SimpleOption[]>([]);
  const [grades, setGrades] = useState<SimpleOption[]>([]);
  const [sections, setSections] = useState<SimpleOption[]>([]);

  const [campusId, setCampusId] = useState<string>(activeCampusId);
  const [yearId, setYearId] = useState<string>(activeYearId);
  const [gradeId, setGradeId] = useState<string>("");
  const [sectionId, setSectionId] = useState<string>("");

  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [commitMode, setCommitMode] = useState<"all_or_nothing" | "skip_errors">("all_or_nothing");
  const [commitResult, setCommitResult] = useState<Record<string, unknown> | null>(null);
  const [history, setHistory] = useState<BulkJobHistoryItem[]>([]);

  const [exportFormat, setExportFormat] = useState<"XLSX" | "CSV" | "PDF">("XLSX");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const currentModule = modules.find((m) => m.module_key === selectedModule) || modules[0];

  const loadHistory = useCallback(async () => {
    try {
      const rows = await clientApiFetch<BulkJobHistoryItem[]>("/api/v1/documents/bulk/import/jobs?limit=25", { locale });
      if (Array.isArray(rows)) setHistory(rows);
    } catch {
      // ignore non-fatal history load error
    }
  }, [locale]);

  useEffect(() => {
    if (!isOpen) return;
    if (initialModule) setSelectedModule(initialModule);
    if (initialMode) setModeTab(initialMode);
    setStep(1);
    setPreview(null);
    setCommitResult(null);
    setNotice(null);
    setErrorMsg(null);
    setCampusId((prev) => prev || activeCampusId);
    setYearId((prev) => prev || activeYearId);

    Promise.all([
      clientApiFetch<BulkModuleMeta[]>("/api/v1/documents/bulk/modules", { locale }).catch(() => FALLBACK_MODULES),
      clientApiFetch<SimpleOption[]>("/api/v1/campuses", { locale }).catch(() => []),
      clientApiFetch<SimpleOption[]>("/api/v1/academics/years", { locale }).catch(() => []),
      clientApiFetch<SimpleOption[]>("/api/v1/academics/programs", { locale }).catch(() => []),
      clientApiFetch<SimpleOption[]>("/api/v1/academics/sections", { locale }).catch(() => []),
    ]).then(([mods, cList, yList, gList, sList]) => {
      if (Array.isArray(mods) && mods.length > 0) setModules(mods);
      if (Array.isArray(cList)) setCampuses(cList);
      if (Array.isArray(yList)) setYears(yList);
      if (Array.isArray(gList)) setGrades(gList);
      if (Array.isArray(sList)) setSections(sList);
    });
    void loadHistory();
  }, [isOpen, locale, activeCampusId, activeYearId, initialModule, initialMode, loadHistory]);

  // Poll async Celery job when commitResult.status === "PROCESSING"
  useEffect(() => {
    if (!isOpen || !commitResult || commitResult.status !== "PROCESSING" || !commitResult.job_id) return;
    const jid = String(commitResult.job_id);
    const timer = window.setInterval(() => {
      clientApiFetch<BulkJobHistoryItem>(`/api/v1/documents/bulk/import/jobs/${encodeURIComponent(jid)}`, { locale })
        .then((job) => {
          if (job.status !== "PROCESSING") {
            setCommitResult({
              job_id: job.id,
              status: job.status,
              created_count: job.created_count,
              updated_count: job.updated_count,
              committed_rows: job.committed_rows,
            });
            void loadHistory();
            if (job.status === "COMMITTED") onCommitted?.();
          }
        })
        .catch(() => {});
    }, 2000);
    return () => window.clearInterval(timer);
  }, [isOpen, commitResult, locale, loadHistory, onCommitted]);

  if (!isOpen) return null;

  async function downloadBinary(url: string, fallbackFilename: string, init?: RequestInit, openInTab = false) {
    const res = await fetch(url, {
      credentials: "include",
      ...init,
      headers: {
        "Accept-Language": locale,
        "X-Requested-With": "school-erp-web",
        ...(init?.headers || {}),
      },
    });
    if (!res.ok) {
      let msg = `Download failed (${res.status})`;
      try {
        const j = await res.json();
        if (typeof j?.detail === "string") msg = j.detail;
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    const blob = await res.blob();
    const disp = res.headers.get("Content-Disposition") || "";
    const match = disp.match(/filename="?([^"]+)"?/i);
    const filename = match?.[1] || fallbackFilename;
    const objUrl = URL.createObjectURL(blob);
    if (openInTab) {
      window.open(objUrl, "_blank", "noopener,noreferrer");
    } else {
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
    }
    return {
      filename,
      rowCount: res.headers.get("X-Export-Row-Count"),
      verifyToken: res.headers.get("X-Document-Verification-Token"),
    };
  }

  async function handleDownloadTemplate(fmt: "xlsx" | "csv") {
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const qs = new URLSearchParams({ format: fmt });
      if (campusId) qs.set("campus_id", campusId);
      const { filename } = await downloadBinary(
        `/api/v1/documents/bulk/templates/${encodeURIComponent(selectedModule)}?${qs.toString()}`,
        `${selectedModule}_template.${fmt}`,
      );
      setNotice(
        isAr
          ? `تم تحميل القالب الذكي بنجاح: ${filename}`
          : `Smart template downloaded: ${filename}`,
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Template download failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUploadPreview(fileToUse?: File | null) {
    const file = fileToUse || selectedFile;
    if (!file) {
      setErrorMsg(isAr ? "يرجى اختيار ملف أولاً." : "Please select a file first.");
      return;
    }
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    setCommitResult(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      if (campusId) fd.append("campus_id", campusId);
      if (yearId) fd.append("academic_year_id", yearId);
      const res = await clientApiFetch<PreviewResponse>(
        `/api/v1/documents/bulk/import/${encodeURIComponent(selectedModule)}/preview`,
        { method: "POST", locale, body: fd },
      );
      setPreview(res);
      setCommitMode(res.error_rows > 0 ? "skip_errors" : "all_or_nothing");
      setStep(2);
      setNotice(
        isAr
          ? `تم فحص ${res.total_rows} صف: ${res.valid_rows} صالح (${res.create_count} جديد / ${res.update_count} تحديث) و ${res.error_rows} أخطاء.`
          : `Validated ${res.total_rows} rows: ${res.valid_rows} valid (${res.create_count} create / ${res.update_count} update), ${res.error_rows} errors.`,
      );
      void loadHistory();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Preview validation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCommitJob() {
    if (!preview?.job_id) return;
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<Record<string, unknown>>(
        `/api/v1/documents/bulk/import/jobs/${encodeURIComponent(preview.job_id)}/commit`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({ mode: commitMode }),
        },
      );
      setCommitResult(res);
      setStep(3);
      if (res.status === "PROCESSING") {
        setNotice(
          isAr
            ? "جاري معالجة الدفعة الكبيرة في الخلفية (Celery) — يتم تحديث الحالة تلقائياً..."
            : "Large batch queued for background Celery processing — live status polling active...",
        );
      } else if (res.status === "ROLLED_BACK") {
        setErrorMsg(
          isAr
            ? "تم التراجع الذري عن العملية (Rolled Back) بسبب وجود أخطاء في وضع الكل أو لا شيء."
            : "Import rolled back atomically due to validation errors in all-or-nothing mode.",
        );
      } else {
        setNotice(
          isAr
            ? `تم الاعتماد بنجاح! إضافة: ${res.created_count ?? 0} | تحديث: ${res.updated_count ?? 0}`
            : `Committed successfully! Created: ${res.created_count ?? 0} | Updated: ${res.updated_count ?? 0}`,
        );
        onCommitted?.();
      }
      void loadHistory();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Commit failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDownloadErrors(jobId: string) {
    setBusy(true);
    setErrorMsg(null);
    try {
      await downloadBinary(
        `/api/v1/documents/bulk/import/jobs/${encodeURIComponent(jobId)}/errors.xlsx`,
        `import_errors_${jobId.slice(0, 8)}.xlsx`,
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to download error report.");
    } finally {
      setBusy(false);
    }
  }

  async function handleScopedExport() {
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const { filename, rowCount, verifyToken } = await downloadBinary(
        `/api/v1/documents/bulk/export/${encodeURIComponent(selectedModule)}`,
        `${selectedModule}_export.${exportFormat.toLowerCase()}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            format: exportFormat,
            campus_id: campusId || null,
            academic_year_id: yearId || null,
            grade_id: gradeId || null,
            section_id: sectionId || null,
            locale,
          }),
        },
        exportFormat === "PDF",
      );
      setNotice(
        isAr
          ? `تم تصدير ${rowCount || ""} سجل (${filename})${verifyToken ? ` · رمز التحقق: ${verifyToken}` : ""}`
          : `Exported ${rowCount || ""} records (${filename})${verifyToken ? ` · QR Token: ${verifyToken}` : ""}`,
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Scoped export failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      dir={dir}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-3 backdrop-blur-xs sm:p-5"
      onClick={onClose}
    >
      <div
        className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-5 py-4 dark:border-slate-800 dark:bg-slate-950">
          <div>
            <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
              {isAr ? "مركز الاستيراد والتصدير الذكي والوثائق الرسمية" : "Smart Enterprise Bulk Import & Export Wizard"}
            </h2>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              {isAr
                ? "قوالب Excel بقوائم منسدلة حية · فحص مسبق لكل صف · اعتماد ذري · تصدير PDF موثّق بـ QR"
                : "Live DB-dropdown Excel templates · Row-by-row dry-run preview · Atomic commit · QR-verified Branded PDF"}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-xs dark:border-slate-700 dark:bg-slate-900">
              <button
                type="button"
                onClick={() => {
                  setModeTab("import");
                  setErrorMsg(null);
                }}
                className={`rounded-md px-3 py-1.5 font-bold transition ${
                  modeTab === "import" ? "bg-indigo-600 text-white" : "text-slate-600 dark:text-slate-300"
                }`}
              >
                {isAr ? "استيراد ذكي (3 خطوات)" : "Smart Import (3 Steps)"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setModeTab("export");
                  setErrorMsg(null);
                }}
                className={`rounded-md px-3 py-1.5 font-bold transition ${
                  modeTab === "export" ? "bg-indigo-600 text-white" : "text-slate-600 dark:text-slate-300"
                }`}
              >
                {isAr ? "تصدير نطاقي (XLSX/CSV/PDF)" : "Scoped Export"}
              </button>
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-bold text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300"
            >
              ✕
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-4 overflow-y-auto p-5 text-xs">
          {notice && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 font-semibold text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
              {notice}
            </div>
          )}
          {errorMsg && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 font-semibold text-rose-800 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
              {errorMsg}
            </div>
          )}

          {modeTab === "import" ? (
            <>
              {/* 3-Step Progress Bar */}
              <div className="grid grid-cols-3 gap-2">
                {[
                  { n: 1 as const, ar: "1. اختيار الوحدة والقالب الذكي", en: "1. Module & Smart Template" },
                  { n: 2 as const, ar: "2. رفع الملف ومعاينة الفحص", en: "2. Upload & Validation Preview" },
                  { n: 3 as const, ar: "3. الاعتماد وسجل العمليات", en: "3. Commit & Import History" },
                ].map((s) => (
                  <button
                    key={s.n}
                    type="button"
                    onClick={() => setStep(s.n)}
                    className={`rounded-xl border px-3 py-2.5 text-start font-bold transition ${
                      step === s.n
                        ? "border-indigo-600 bg-indigo-50 text-indigo-900 dark:bg-indigo-950/40 dark:text-indigo-200"
                        : step > s.n
                          ? "border-emerald-300 bg-emerald-50/60 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/20 dark:text-emerald-300"
                          : "border-slate-200 bg-white text-slate-500 dark:border-slate-800 dark:bg-slate-900"
                    }`}
                  >
                    {isAr ? s.ar : s.en}
                  </button>
                ))}
              </div>

              {/* STEP 1: Select Module & Download Smart Template */}
              {step === 1 && (
                <div className="space-y-4">
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="sm:col-span-1">
                      <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                        {isAr ? "اختر الوحدة (13 وحدة)" : "Select Module (13 Modules)"}
                      </label>
                      <select
                        value={selectedModule}
                        onChange={(e) => {
                          setSelectedModule(e.target.value);
                          setPreview(null);
                          setSelectedFile(null);
                        }}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 font-semibold dark:border-slate-700 dark:bg-slate-950"
                      >
                        {modules.map((m) => (
                          <option key={m.module_key} value={m.module_key}>
                            {isAr ? `${m.title_ar} (${m.category_ar})` : `${m.title_en} (${m.category_en})`}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                        {isAr ? "الفرع الافتراضي" : "Default Campus"}
                      </label>
                      <select
                        value={campusId}
                        onChange={(e) => setCampusId(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
                      >
                        <option value="">{isAr ? "جميع الفروع المصرح بها" : "All Authorized Campuses"}</option>
                        {campuses.map((c) => (
                          <option key={c.id} value={c.id}>
                            {isAr ? c.name_ar || c.name_en : c.name_en || c.name_ar} ({c.code})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block font-bold text-slate-700 dark:text-slate-200">
                        {isAr ? "السنة الدراسية" : "Academic Year"}
                      </label>
                      <select
                        value={yearId}
                        onChange={(e) => setYearId(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-950"
                      >
                        <option value="">{isAr ? "الحالية تلقائياً" : "Auto Current Year"}</option>
                        {years.map((y) => (
                          <option key={y.id} value={y.id}>
                            {y.code} — {isAr ? y.name_ar : y.name_en}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {/* Template Download Card */}
                  <div className="rounded-xl border border-indigo-200 bg-indigo-50/50 p-4 dark:border-indigo-900 dark:bg-indigo-950/20">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <div className="text-sm font-extrabold text-indigo-950 dark:text-indigo-100">
                          {isAr ? currentModule?.title_ar : currentModule?.title_en}
                        </div>
                        <div className="mt-0.5 text-[11px] text-slate-600 dark:text-slate-300">
                          {isAr
                            ? "يتضمن القالب عناوين عربية/إنجليزية، تنسيق الأعمدة الإلزامية، قوائم منسدلة حية من قاعدة بيانات المدرسة، وصفي مثال."
                            : "Includes bilingual AR/EN headers, required-column styling, live DB Excel dropdowns (Campuses/Grades/CoA/Plans), and 2 example rows."}
                        </div>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleDownloadTemplate("xlsx")}
                          className="rounded-lg bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
                        >
                          {isAr ? "تحميل قالب Excel الذكي (.xlsx)" : "Download Smart Template (.xlsx)"}
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleDownloadTemplate("csv")}
                          className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 font-bold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                        >
                          {isAr ? "قالب CSV (UTF-8)" : "CSV Template (UTF-8)"}
                        </button>
                      </div>
                    </div>

                    {currentModule && currentModule.columns.length > 0 && (
                      <div className="mt-3 flex flex-wrap gap-1.5">
                        {currentModule.columns.map((col) => (
                          <span
                            key={col.key}
                            className={`rounded-md px-2 py-0.5 text-[10px] font-semibold ${
                              col.required
                                ? "bg-indigo-700 text-white"
                                : "bg-white text-slate-600 ring-1 ring-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-700"
                            }`}
                          >
                            {isAr ? col.label_ar : col.label_en}
                            {col.required ? " *" : ""}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={() => setStep(2)}
                      className="rounded-lg bg-slate-900 px-5 py-2 font-bold text-white hover:bg-slate-800 dark:bg-indigo-600"
                    >
                      {isAr ? "التالي: رفع الملف ومعاينة الفحص ←" : "Next: Upload & Preview →"}
                    </button>
                  </div>
                </div>
              )}

              {/* STEP 2: Drag-and-Drop Upload & Row Validation Preview */}
              {step === 2 && (
                <div className="space-y-4">
                  <div
                    onDragOver={(e) => {
                      e.preventDefault();
                      setDragActive(true);
                    }}
                    onDragLeave={() => setDragActive(false)}
                    onDrop={(e) => {
                      e.preventDefault();
                      setDragActive(false);
                      const f = e.dataTransfer.files?.[0];
                      if (f) {
                        setSelectedFile(f);
                        void handleUploadPreview(f);
                      }
                    }}
                    onClick={() => fileInputRef.current?.click()}
                    className={`cursor-pointer rounded-xl border-2 border-dashed p-6 text-center transition ${
                      dragActive
                        ? "border-indigo-600 bg-indigo-50/70 dark:bg-indigo-950/30"
                        : "border-slate-300 bg-slate-50/60 hover:border-indigo-400 dark:border-slate-700 dark:bg-slate-950/40"
                    }`}
                  >
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept={currentModule?.supports_zip_media ? ".xlsx,.csv,.json,.zip" : ".xlsx,.csv,.json"}
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0] || null;
                        setSelectedFile(f);
                        if (f) void handleUploadPreview(f);
                      }}
                    />
                    <div className="text-sm font-extrabold text-slate-800 dark:text-slate-100">
                      {busy
                        ? isAr ? "جاري فحص الملف والتحقق من قاعدة البيانات..." : "Validating file against live database..."
                        : isAr
                          ? "اسحب وأفلت الملف هنا أو اضغط للاختيار"
                          : "Drag & Drop your file here, or click to browse"}
                    </div>
                    <div className="mt-1 text-[11px] text-slate-500">
                      {currentModule?.supports_zip_media
                        ? isAr
                          ? "الصيغ المدعومة: .xlsx / .csv / .json / .zip (صور ومرفقات بالرقم الوظيفي أو رقم القيد)"
                          : "Accepted: .xlsx, .csv, .json, or .zip (bulk photos/docs matched by admission_no / employee_code)"
                        : isAr
                          ? "الصيغ المدعومة: .xlsx / .csv / .json (يتم التعرف التلقائي على العناوين العربية والإنجليزية)"
                          : "Accepted: .xlsx, .csv, .json (auto-maps Arabic & English headers)"}
                    </div>
                    {selectedFile && (
                      <div className="mt-2 inline-block rounded-md bg-white px-3 py-1 font-mono text-[11px] font-bold text-indigo-700 shadow-xs dark:bg-slate-800 dark:text-indigo-300">
                        {selectedFile.name} ({Math.max(1, Math.round(selectedFile.size / 1024))} KB)
                      </div>
                    )}
                  </div>

                  {preview && (
                    <div className="space-y-3">
                      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-5">
                        <div className="rounded-xl border bg-white p-3 dark:border-slate-800 dark:bg-slate-950">
                          <div className="text-[10px] text-slate-500">{isAr ? "إجمالي الصفوف" : "Total Rows"}</div>
                          <div className="mt-0.5 font-mono text-lg font-extrabold">{preview.total_rows}</div>
                        </div>
                        <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-3 dark:border-emerald-900 dark:bg-emerald-950/20">
                          <div className="text-[10px] text-emerald-700">{isAr ? "إضافة جديدة" : "Create"}</div>
                          <div className="mt-0.5 font-mono text-lg font-extrabold text-emerald-800 dark:text-emerald-300">{preview.create_count}</div>
                        </div>
                        <div className="rounded-xl border border-sky-200 bg-sky-50/60 p-3 dark:border-sky-900 dark:bg-sky-950/20">
                          <div className="text-[10px] text-sky-700">{isAr ? "تحديث" : "Update"}</div>
                          <div className="mt-0.5 font-mono text-lg font-extrabold text-sky-800 dark:text-sky-300">{preview.update_count}</div>
                        </div>
                        <div className="rounded-xl border border-rose-200 bg-rose-50/60 p-3 dark:border-rose-900 dark:bg-rose-950/20">
                          <div className="text-[10px] text-rose-700">{isAr ? "أخطاء" : "Errors"}</div>
                          <div className="mt-0.5 font-mono text-lg font-extrabold text-rose-800 dark:text-rose-300">{preview.error_rows}</div>
                        </div>
                        <div className="flex items-center justify-center rounded-xl border bg-white p-2 dark:border-slate-800 dark:bg-slate-950">
                          {preview.error_report_available ? (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => void handleDownloadErrors(preview.job_id)}
                              className="w-full rounded-lg bg-rose-600 px-3 py-2 text-[11px] font-bold text-white hover:bg-rose-700"
                            >
                              {isAr ? "تحميل ملف الأخطاء (.xlsx)" : "Download Errors (.xlsx)"}
                            </button>
                          ) : (
                            <span className="font-bold text-emerald-700">{isAr ? "✓ بلا أخطاء" : "✓ Zero Errors"}</span>
                          )}
                        </div>
                      </div>

                      {/* Row-by-Row Preview Table */}
                      <div className="max-h-64 overflow-auto rounded-xl border border-slate-200 dark:border-slate-800">
                        <table className="w-full text-start text-[11px]">
                          <thead className="sticky top-0 bg-slate-100 dark:bg-slate-800">
                            <tr>
                              <th className="px-3 py-2">#</th>
                              <th className="px-3 py-2">{isAr ? "الحالة" : "Action"}</th>
                              <th className="px-3 py-2">{isAr ? "بيانات الصف" : "Row Summary"}</th>
                              <th className="px-3 py-2">{isAr ? "ملاحظات التحقق" : "Validation Details"}</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y dark:divide-slate-800">
                            {preview.rows.map((r) => (
                              <tr
                                key={r.row_index}
                                className={r.status === "ERROR" ? "bg-rose-50/50 dark:bg-rose-950/15" : ""}
                              >
                                <td className="px-3 py-2 font-mono">{r.row_index}</td>
                                <td className="px-3 py-2">
                                  <span
                                    className={`inline-block rounded-md px-2 py-0.5 text-[10px] font-extrabold ${
                                      r.status === "CREATE"
                                        ? "bg-emerald-100 text-emerald-800"
                                        : r.status === "UPDATE"
                                          ? "bg-sky-100 text-sky-800"
                                          : "bg-rose-100 text-rose-800"
                                    }`}
                                  >
                                    {r.status}
                                  </span>
                                </td>
                                <td className="max-w-xs truncate px-3 py-2 font-mono text-[10px] text-slate-600 dark:text-slate-300">
                                  {Object.entries(r.data)
                                    .filter(([, v]) => String(v || "").trim() !== "")
                                    .slice(0, 4)
                                    .map(([k, v]) => `${k}=${v}`)
                                    .join(" · ")}
                                </td>
                                <td className="px-3 py-2 text-rose-700 dark:text-rose-300">
                                  {r.errors.length === 0
                                    ? isAr ? "صالح للاعتماد" : "Valid"
                                    : r.errors.map((e) => (isAr ? e.message_ar : e.message_en)).join(" | ")}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950">
                        <div className="flex flex-wrap items-center gap-4">
                          <label className="flex items-center gap-1.5 font-semibold">
                            <input
                              type="radio"
                              name="commit_mode"
                              checked={commitMode === "all_or_nothing"}
                              onChange={() => setCommitMode("all_or_nothing")}
                            />
                            <span>{isAr ? "ذري بالكامل (الكل أو لا شيء)" : "All-or-Nothing Atomic"}</span>
                          </label>
                          <label className="flex items-center gap-1.5 font-semibold">
                            <input
                              type="radio"
                              name="commit_mode"
                              checked={commitMode === "skip_errors"}
                              onChange={() => setCommitMode("skip_errors")}
                            />
                            <span>{isAr ? "اعتماد الصفوف الصالحة وتجاوز الأخطاء" : "Commit Valid Rows (Skip Errors)"}</span>
                          </label>
                        </div>
                        <button
                          type="button"
                          disabled={busy || preview.valid_rows === 0}
                          onClick={() => void handleCommitJob()}
                          className="rounded-lg bg-emerald-600 px-5 py-2 font-extrabold text-white hover:bg-emerald-700 disabled:opacity-50"
                        >
                          {busy
                            ? isAr ? "جاري الاعتماد..." : "Committing..."
                            : isAr ? `اعتماد وحفظ (${preview.valid_rows} صف)` : `Commit Import (${preview.valid_rows} rows)`}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* STEP 3: Commit Result & Live Import History */}
              {step === 3 && (
                <div className="space-y-4">
                  {commitResult && (
                    <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 dark:border-emerald-900 dark:bg-emerald-950/20">
                      <div className="text-sm font-extrabold text-emerald-900 dark:text-emerald-200">
                        {isAr ? "ملخص تنفيذ الدفعة" : "Batch Execution Summary"} — {String(commitResult.status || "")}
                      </div>
                      <div className="mt-2 flex flex-wrap gap-4 font-mono text-xs">
                        <span>{isAr ? "جديد:" : "Created:"} <strong>{String(commitResult.created_count ?? 0)}</strong></span>
                        <span>{isAr ? "محدّث:" : "Updated:"} <strong>{String(commitResult.updated_count ?? 0)}</strong></span>
                        <span>{isAr ? "إجمالي المعتمد:" : "Committed:"} <strong>{String(commitResult.committed_rows ?? 0)}</strong></span>
                      </div>
                    </div>
                  )}

                  <div className="flex items-center justify-between">
                    <div className="font-bold text-slate-800 dark:text-slate-100">
                      {isAr ? `سجل عمليات الاستيراد (${history.length})` : `Import History (${history.length})`}
                    </div>
                    <button
                      type="button"
                      onClick={() => void loadHistory()}
                      className="rounded-lg border px-2.5 py-1 text-[11px] font-semibold hover:bg-slate-50 dark:border-slate-700"
                    >
                      {isAr ? "تحديث" : "Refresh"}
                    </button>
                  </div>

                  <div className="max-h-72 overflow-auto rounded-xl border border-slate-200 dark:border-slate-800">
                    <table className="w-full text-start text-[11px]">
                      <thead className="sticky top-0 bg-slate-100 dark:bg-slate-800">
                        <tr>
                          <th className="px-3 py-2">{isAr ? "الوحدة" : "Module"}</th>
                          <th className="px-3 py-2">{isAr ? "الملف" : "File"}</th>
                          <th className="px-3 py-2">{isAr ? "الحالة" : "Status"}</th>
                          <th className="px-3 py-2">{isAr ? "إضافة / تحديث / أخطاء" : "Create / Update / Err"}</th>
                          <th className="px-3 py-2">{isAr ? "التاريخ" : "Date"}</th>
                          <th className="px-3 py-2">{isAr ? "التقرير" : "Report"}</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y dark:divide-slate-800">
                        {history.length === 0 ? (
                          <tr>
                            <td colSpan={6} className="px-3 py-6 text-center text-slate-400">
                              {isAr ? "لا توجد عمليات استيراد سابقة." : "No import history yet."}
                            </td>
                          </tr>
                        ) : (
                          history.map((h) => (
                            <tr key={h.id}>
                              <td className="px-3 py-2 font-mono font-bold">{h.module_key}</td>
                              <td className="max-w-[160px] truncate px-3 py-2">{h.file_name || h.file_format}</td>
                              <td className="px-3 py-2">
                                <span
                                  className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                                    h.status === "COMPLETED" || h.status === "COMMITTED"
                                      ? "bg-emerald-100 text-emerald-800"
                                      : h.status === "PROCESSING"
                                        ? "bg-amber-100 text-amber-800"
                                        : h.status === "PREVIEWED"
                                          ? "bg-sky-100 text-sky-800"
                                          : "bg-rose-100 text-rose-800"
                                  }`}
                                >
                                  {h.status}
                                </span>
                              </td>
                              <td className="px-3 py-2 font-mono">
                                {h.created_count} / {h.updated_count} / <span className="text-rose-600">{h.error_rows}</span>
                              </td>
                              <td className="px-3 py-2 font-mono text-[10px] text-slate-500">
                                {(h.created_at || "").slice(0, 16).replace("T", " ")}
                              </td>
                              <td className="px-3 py-2">
                                {h.error_report_available && (
                                  <button
                                    type="button"
                                    onClick={() => void handleDownloadErrors(h.id)}
                                    className="font-bold text-rose-700 hover:underline"
                                  >
                                    errors.xlsx
                                  </button>
                                )}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </>
          ) : (
            /* SCOPED EXPORT TAB */
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <div>
                  <label className="mb-1 block font-bold">{isAr ? "الوحدة" : "Module"}</label>
                  <select
                    value={selectedModule}
                    onChange={(e) => setSelectedModule(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-semibold dark:border-slate-700 dark:bg-slate-950"
                  >
                    {modules.map((m) => (
                      <option key={m.module_key} value={m.module_key}>
                        {isAr ? m.title_ar : m.title_en}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-bold">{isAr ? "الفرع" : "Campus Scope"}</label>
                  <select
                    value={campusId}
                    onChange={(e) => setCampusId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "جميع الفروع المصرح بها" : "All Authorized Campuses"}</option>
                    {campuses.map((c) => (
                      <option key={c.id} value={c.id}>
                        {isAr ? c.name_ar || c.name_en : c.name_en || c.name_ar} ({c.code})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-bold">{isAr ? "السنة الدراسية" : "Academic Year"}</label>
                  <select
                    value={yearId}
                    onChange={(e) => setYearId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "جميع السنوات" : "All Years"}</option>
                    {years.map((y) => (
                      <option key={y.id} value={y.id}>
                        {y.code}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-bold">{terms.programSingular} ({isAr ? "اختياري" : "Optional"})</label>
                  <select
                    value={gradeId}
                    onChange={(e) => setGradeId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="">{terms.allPrograms}</option>
                    {grades.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.code} — {isAr ? g.name_ar : g.name_en}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-bold">{terms.sectionSingular} ({isAr ? "اختياري" : "Optional"})</label>
                  <select
                    value={sectionId}
                    onChange={(e) => setSectionId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
                  >
                    <option value="">{terms.allSections}</option>
                    {sections.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.section_code || s.name_en} — {isAr ? s.name_ar : s.name_en}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-bold">{isAr ? "صيغة التصدير" : "Export Format"}</label>
                  <div className="grid grid-cols-3 gap-1.5">
                    {(["XLSX", "CSV", "PDF"] as const).map((fmt) => (
                      <button
                        key={fmt}
                        type="button"
                        onClick={() => setExportFormat(fmt)}
                        className={`rounded-lg border py-2 font-bold ${
                          exportFormat === fmt
                            ? "border-indigo-600 bg-indigo-600 text-white"
                            : "border-slate-300 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
                        }`}
                      >
                        {fmt}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950">
                <div className="text-[11px] text-slate-600 dark:text-slate-300">
                  {exportFormat === "PDF"
                    ? isAr
                      ? "تقرير PDF رسمي بهوية المدرسة والختم والتوقيعات ورمز تحقق رقمي QR."
                      : "Official Tenant-Branded PDF with school letterhead, stamp, signatures & scannable QR verification."
                    : exportFormat === "XLSX"
                      ? isAr
                        ? "ملف Excel منسّق بترويسة المدرسة وعناوين ثنائية اللغة."
                        : "Styled Excel workbook with school header banner & bilingual columns."
                      : isAr
                        ? "ملف CSV بترميز UTF-8 BOM متوافق مع Excel العربي."
                        : "UTF-8 BOM CSV compatible with Arabic & English Excel."}
                </div>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleScopedExport()}
                  className="shrink-0 rounded-lg bg-indigo-600 px-5 py-2.5 font-extrabold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {busy
                    ? isAr ? "جاري التصدير..." : "Exporting..."
                    : isAr ? `تصدير الآن (${exportFormat})` : `Export Now (${exportFormat})`}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
