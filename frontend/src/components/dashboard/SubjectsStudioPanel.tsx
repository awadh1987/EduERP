"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
} from "@/components/shared/CrudPrimitives";
import BookDocumentPreviewModal, {
  type PreviewableDocument,
} from "@/components/shared/BookDocumentPreviewModal";

interface AssignedTeacher {
  id: string;
  teacher_id: string;
  teacher_name_en: string;
  teacher_name_ar: string;
  section_id: string | null;
  section_name_en?: string | null;
  section_name_ar?: string | null;
  is_primary: boolean;
  weekly_periods: number | null;
}

interface SubjectResource extends PreviewableDocument {
  subject_id: string;
  resource_type: string;
  size_bytes: number;
  visibility: string;
}

interface SubjectRow {
  id: string;
  program_grade_id: string | null;
  grade_code?: string | null;
  grade_name_en?: string | null;
  grade_name_ar?: string | null;
  code: string;
  name_en: string;
  name_ar: string;
  description_en: string | null;
  description_ar: string | null;
  credit_hours: number;
  weekly_periods: number;
  pass_mark: number;
  max_mark: number;
  grading_weights_json: Record<string, number>;
  color_hex: string;
  is_elective: boolean;
  assigned_teachers: AssignedTeacher[];
  resources: SubjectResource[];
  resources_count: number;
}

const COLOR_SWATCHES = [
  "#4F46E5",
  "#0EA5E9",
  "#0D9488",
  "#10B981",
  "#D97706",
  "#E11D48",
  "#7C3AED",
  "#334155",
];

const WEIGHT_COLORS: Record<string, string> = {
  exams: "#4F46E5",
  classwork: "#0EA5E9",
  homework: "#10B981",
  labs: "#F59E0B",
  attendance: "#EC4899",
};

export default function SubjectsStudioPanel() {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [subjects, setSubjects] = useState<SubjectRow[]>([]);
  const [programs, setPrograms] = useState<Array<Record<string, unknown>>>([]);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);
  const [staff, setStaff] = useState<Array<Record<string, unknown>>>([]);

  const [viewMode, setViewMode] = useState<"cards" | "table">("cards");
  const [search, setSearch] = useState("");
  const [gradeFilter, setGradeFilter] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  // Add/Edit Subject Modal
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<SubjectRow | null>(null);
  const [form, setForm] = useState({
    code: "",
    name_en: "",
    name_ar: "",
    description_en: "",
    description_ar: "",
    program_grade_id: "",
    credit_hours: 3,
    weekly_periods: 4,
    pass_mark: 50,
    max_mark: 100,
    color_hex: "#4F46E5",
    is_elective: false,
    weights: { exams: 40, classwork: 20, homework: 15, labs: 15, attendance: 10 },
  });

  // Assign Teacher Modal
  const [assignTarget, setAssignTarget] = useState<SubjectRow | null>(null);
  const [assignForm, setAssignForm] = useState({ teacher_id: "", section_id: "", weekly_periods: 4, is_primary: true });

  // Docs Drawer Modal
  const [docsTarget, setDocsTarget] = useState<SubjectRow | null>(null);
  const [docType, setDocType] = useState("SYLLABUS");
  const [docVisibility, setDocVisibility] = useState("STUDENT_PARENT");
  const [docDownloadable, setDocDownloadable] = useState(true);

  const [previewDoc, setPreviewDoc] = useState<PreviewableDocument | null>(null);
  const [deleting, setDeleting] = useState<{ url: string; label: string } | null>(null);

  const load = useCallback(async () => {
    setError(null);
    const [sub, prog, sec, st] = await Promise.all([
      clientApiFetch<SubjectRow[]>("/api/v1/academics/subjects", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/hr/staff", { locale }).catch(() => []),
    ]);
    const list = Array.isArray(sub) ? sub : [];
    setSubjects(list);
    setPrograms(Array.isArray(prog) ? prog : []);
    setSections(Array.isArray(sec) ? sec : []);
    setStaff(Array.isArray(st) ? st : []);
    setDocsTarget((prev) => (prev ? list.find((x) => x.id === prev.id) || null : null));
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return subjects.filter((s) => {
      if (gradeFilter && s.program_grade_id !== gradeFilter) return false;
      if (
        q &&
        !(
          s.code.toLowerCase().includes(q) ||
          s.name_en.toLowerCase().includes(q) ||
          s.name_ar.toLowerCase().includes(q)
        )
      ) {
        return false;
      }
      return true;
    });
  }, [subjects, search, gradeFilter]);

  const weightsSum = useMemo(
    () =>
      Object.values(form.weights).reduce((acc, v) => acc + (Number.isFinite(v) ? Number(v) : 0), 0),
    [form.weights],
  );

  function openAdd() {
    setEditing(null);
    setModalErr(null);
    setForm({
      code: "",
      name_en: "",
      name_ar: "",
      description_en: "",
      description_ar: "",
      program_grade_id: String(programs[0]?.id || ""),
      credit_hours: 3,
      weekly_periods: 4,
      pass_mark: 50,
      max_mark: 100,
      color_hex: "#4F46E5",
      is_elective: false,
      weights: { exams: 40, classwork: 20, homework: 15, labs: 15, attendance: 10 },
    });
    setModalOpen(true);
  }

  function openEdit(sub: SubjectRow) {
    setEditing(sub);
    setModalErr(null);
    const w = sub.grading_weights_json || {};
    setForm({
      code: sub.code,
      name_en: sub.name_en,
      name_ar: sub.name_ar,
      description_en: sub.description_en || "",
      description_ar: sub.description_ar || "",
      program_grade_id: sub.program_grade_id || "",
      credit_hours: Number(sub.credit_hours) || 1,
      weekly_periods: Number(sub.weekly_periods) || 3,
      pass_mark: Number(sub.pass_mark) || 50,
      max_mark: Number(sub.max_mark) || 100,
      color_hex: sub.color_hex || "#4F46E5",
      is_elective: Boolean(sub.is_elective),
      weights: {
        exams: Number(w.exams ?? 40),
        classwork: Number(w.classwork ?? 20),
        homework: Number(w.homework ?? 15),
        labs: Number(w.labs ?? 15),
        attendance: Number(w.attendance ?? 10),
      },
    });
    setModalOpen(true);
  }

  async function handleSaveSubject() {
    if (Math.abs(weightsSum - 100) > 0.05) {
      setModalErr(isAr ? `يجب أن يساوي مجموع أوزان التقييم 100% (الحالي: ${weightsSum}%).` : `Grading weights must sum to 100% (currently ${weightsSum}%).`);
      return;
    }
    setBusy(true);
    setModalErr(null);
    try {
      const payload = {
        program_grade_id: form.program_grade_id || null,
        code: form.code.trim().toUpperCase(),
        name_en: form.name_en.trim(),
        name_ar: form.name_ar.trim(),
        description_en: form.description_en.trim() || null,
        description_ar: form.description_ar.trim() || null,
        credit_hours: Number(form.credit_hours),
        weekly_periods: Number(form.weekly_periods),
        pass_mark: Number(form.pass_mark),
        max_mark: Number(form.max_mark),
        grading_weights_json: form.weights,
        color_hex: form.color_hex,
        is_elective: form.is_elective,
      };
      if (editing) {
        await clientApiFetch(`/api/v1/academics/subjects/${editing.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(payload),
        });
      } else {
        await clientApiFetch("/api/v1/academics/subjects", {
          method: "POST",
          locale,
          body: JSON.stringify(payload),
        });
      }
      setModalOpen(false);
      setNotice(isAr ? "تم حفظ المادة الدراسية بنجاح." : "Subject saved.");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save subject.");
    } finally {
      setBusy(false);
    }
  }

  async function handleAssignTeacher() {
    if (!assignTarget || !assignForm.teacher_id) return;
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch(`/api/v1/academics/subjects/${assignTarget.id}/teachers`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          teacher_id: assignForm.teacher_id,
          section_id: assignForm.section_id || null,
          program_grade_id: assignTarget.program_grade_id || null,
          weekly_periods: Number(assignForm.weekly_periods) || null,
          is_primary: assignForm.is_primary,
        }),
      });
      setAssignTarget(null);
      setNotice(isAr ? "تم إسناد المعلم للمادة بنجاح." : "Teacher assigned to subject.");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to assign teacher.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUploadSubjectDocs(subjectId: string, files: FileList | null) {
    if (!files || files.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const fd = new FormData();
      for (const f of Array.from(files)) fd.append("files", f);
      fd.append("resource_type", docType);
      fd.append("visibility", docVisibility);
      fd.append("is_downloadable", String(docDownloadable));
      const res = await clientApiFetch<{ uploaded_count: number }>(
        `/api/v1/academics/subjects/${subjectId}/resources/upload`,
        { method: "POST", locale, body: fd },
      );
      setNotice(isAr ? `تم رفع ${res.uploaded_count} مرفق للمادة.` : `Uploaded ${res.uploaded_count} document(s).`);
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to upload subject documents.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(deleting.url, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم الحذف بنجاح." : "Deleted.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  function renderWeightsBar(weights: Record<string, number>) {
    const entries = Object.entries(weights || {}).filter(([, v]) => Number(v) > 0);
    return (
      <div className="space-y-1">
        <div className="flex h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
          {entries.map(([k, v]) => (
            <div
              key={k}
              style={{ width: `${v}%`, backgroundColor: WEIGHT_COLORS[k] || "#64748b" }}
              title={`${k}: ${v}%`}
            />
          ))}
        </div>
        <div className="flex flex-wrap gap-1.5 text-[10px] text-slate-500">
          {entries.map(([k, v]) => (
            <span key={k} className="inline-flex items-center gap-1">
              <span
                className="inline-block h-1.5 w-1.5 rounded-full"
                style={{ backgroundColor: WEIGHT_COLORS[k] || "#64748b" }}
              />
              {k} {v}%
            </span>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="space-y-4">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}

      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900">
        <div>
          <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
            {terms.subjectsStudioTitle}
          </h2>
          <p className="text-xs text-slate-500">
            {isAr
              ? `${filtered.length} مادة دراسية — إدارة المعلمين، الساعات، الحصص الأسبوعية، أوزان الدرجات، والملفات المرفقة.`
              : `${filtered.length} subjects — manage teachers, credits, weekly periods, grading weights, and syllabus docs.`}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={isAr ? "بحث بالمادة أو الرمز..." : "Search subjects..."}
            className="rounded-xl border border-slate-200 px-3 py-2 dark:border-white/10 dark:bg-slate-950"
          />
          <select
            value={gradeFilter}
            onChange={(e) => setGradeFilter(e.target.value)}
            className="rounded-xl border border-slate-200 px-2.5 py-2 dark:border-white/10 dark:bg-slate-950"
          >
            <option value="">{terms.allPrograms}</option>
            {programs.map((p) => (
              <option key={String(p.id)} value={String(p.id)}>
                {String(isAr ? p.name_ar : p.name_en)}
              </option>
            ))}
          </select>

          <div className="flex overflow-hidden rounded-xl border border-slate-200 dark:border-white/10">
            <button
              type="button"
              onClick={() => setViewMode("cards")}
              className={`px-3 py-2 font-bold ${viewMode === "cards" ? "bg-indigo-600 text-white" : "bg-white text-slate-600 dark:bg-slate-900 dark:text-slate-300"}`}
            >
              {isAr ? "بطاقات" : "Cards"}
            </button>
            <button
              type="button"
              onClick={() => setViewMode("table")}
              className={`px-3 py-2 font-bold ${viewMode === "table" ? "bg-indigo-600 text-white" : "bg-white text-slate-600 dark:bg-slate-900 dark:text-slate-300"}`}
            >
              {isAr ? "جدول" : "Table"}
            </button>
          </div>

          <button
            type="button"
            onClick={openAdd}
            className="rounded-xl bg-indigo-600 px-3.5 py-2 font-bold text-white hover:bg-indigo-500"
          >
            {isAr ? "+ إضافة مادة" : "+ Add Subject"}
          </button>
        </div>
      </div>

      {/* Empty / Cards / Table View */}
      {filtered.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr="لا توجد مواد دراسية بعد"
          titleEn="No subjects configured yet"
          ctaLabelAr="إضافة أول مادة"
          ctaLabelEn="Add First Subject"
          onAdd={openAdd}
        />
      ) : viewMode === "cards" ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((sub) => (
            <div
              key={sub.id}
              className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-4 shadow-sm transition hover:shadow-md dark:border-white/10 dark:bg-slate-900"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <span
                      className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl font-mono text-xs font-extrabold text-white shadow-sm"
                      style={{ backgroundColor: sub.color_hex || "#4F46E5" }}
                    >
                      {sub.code.slice(0, 4)}
                    </span>
                    <div>
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono text-[11px] font-bold text-slate-500">{sub.code}</span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            sub.is_elective
                              ? "bg-amber-50 text-amber-700"
                              : "bg-indigo-50 text-indigo-700"
                          }`}
                        >
                          {sub.is_elective ? (isAr ? "اختيارية" : "Elective") : isAr ? "أساسية" : "Core"}
                        </span>
                      </div>
                      <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                        {isAr ? sub.name_ar : sub.name_en}
                      </h3>
                    </div>
                  </div>
                  <div className="flex gap-1 text-[11px]">
                    <button type="button" onClick={() => openEdit(sub)} className="rounded-lg border px-2 py-1 font-semibold hover:bg-slate-50">
                      {isAr ? "تعديل" : "Edit"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeleting({ url: `/api/v1/academics/subjects/${sub.id}`, label: isAr ? sub.name_ar : sub.name_en })}
                      className="rounded-lg border border-rose-200 px-2 py-1 font-semibold text-rose-600 hover:bg-rose-50"
                    >
                      ✕
                    </button>
                  </div>
                </div>

                {/* Metrics Row */}
                <div className="mt-3 grid grid-cols-3 gap-2 rounded-xl bg-slate-50 p-2.5 text-center text-[11px] dark:bg-slate-800/60">
                  <div>
                    <div className="text-slate-400">{isAr ? "الساعات" : "Credits"}</div>
                    <div className="font-mono font-extrabold">{sub.credit_hours}</div>
                  </div>
                  <div>
                    <div className="text-slate-400">{isAr ? "حصص/أسبوع" : "Periods/Wk"}</div>
                    <div className="font-mono font-extrabold">{sub.weekly_periods}</div>
                  </div>
                  <div>
                    <div className="text-slate-400">{isAr ? "النجاح/العظمى" : "Pass/Max"}</div>
                    <div className="font-mono font-extrabold">
                      {sub.pass_mark}/{sub.max_mark}
                    </div>
                  </div>
                </div>

                {/* Grading Weights Bar */}
                <div className="mt-3">{renderWeightsBar(sub.grading_weights_json)}</div>

                {/* Assigned Teachers */}
                <div className="mt-3">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "المعلمون المسندون" : "Assigned Teachers"}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setModalErr(null);
                        setAssignForm({
                          teacher_id: String(staff[0]?.user_id || staff[0]?.id || ""),
                          section_id: String(sections[0]?.id || ""),
                          weekly_periods: sub.weekly_periods || 4,
                          is_primary: true,
                        });
                        setAssignTarget(sub);
                      }}
                      className="font-bold text-indigo-600 hover:underline"
                    >
                      + {isAr ? "إسناد معلم" : "Assign"}
                    </button>
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {sub.assigned_teachers.length === 0 ? (
                      <span className="text-[11px] text-slate-400">{isAr ? "لم يُسند معلم بعد" : "No teachers assigned"}</span>
                    ) : (
                      sub.assigned_teachers.map((t) => (
                        <span
                          key={t.id}
                          className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-semibold text-slate-700 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
                        >
                          <span>
                            {isAr ? t.teacher_name_ar : t.teacher_name_en}
                            {t.section_name_en ? ` (${isAr ? t.section_name_ar : t.section_name_en})` : ""}
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              setDeleting({
                                url: `/api/v1/academics/subjects/${sub.id}/teachers/${t.id}`,
                                label: isAr ? t.teacher_name_ar : t.teacher_name_en,
                              })
                            }
                            className="text-rose-500 hover:text-rose-700"
                          >
                            ×
                          </button>
                        </span>
                      ))
                    )}
                  </div>
                </div>
              </div>

              {/* Footer: Documents & Inline Preview */}
              <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3 text-xs dark:border-white/10">
                <button
                  type="button"
                  onClick={() => setDocsTarget(sub)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 font-bold text-indigo-700 hover:bg-indigo-100"
                >
                  📎 {isAr ? `ملفات وتوصيف (${sub.resources_count})` : `Docs & Syllabus (${sub.resources_count})`}
                </button>
                {sub.resources[0] && (
                  <button
                    type="button"
                    onClick={() => setPreviewDoc(sub.resources[0])}
                    className="font-bold text-slate-600 hover:text-indigo-600"
                  >
                    👁️ {isAr ? "معاينة سريعة" : "Quick Preview"}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
          <table className="w-full text-start text-xs">
            <thead className="border-b bg-slate-50 dark:bg-slate-800">
              <tr>
                <th className="px-4 py-3">{isAr ? "المادة" : "Subject"}</th>
                <th className="px-4 py-3">{isAr ? "الساعات / الحصص" : "Credits / Periods"}</th>
                <th className="px-4 py-3">{isAr ? "النجاح / العظمى" : "Pass / Max"}</th>
                <th className="px-4 py-3">{isAr ? "أوزان التقييم" : "Grading Weights"}</th>
                <th className="px-4 py-3">{isAr ? "المعلمون" : "Teachers"}</th>
                <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y dark:divide-white/5">
              {filtered.map((sub) => (
                <tr key={sub.id}>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <span className="h-3 w-3 rounded-full" style={{ backgroundColor: sub.color_hex }} />
                      <div>
                        <div className="font-bold">{isAr ? sub.name_ar : sub.name_en}</div>
                        <div className="font-mono text-[10px] text-slate-400">{sub.code}</div>
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3 font-mono">
                    {sub.credit_hours} cr · {sub.weekly_periods} p/wk
                  </td>
                  <td className="px-4 py-3 font-mono">
                    {sub.pass_mark} / {sub.max_mark}
                  </td>
                  <td className="w-56 px-4 py-3">{renderWeightsBar(sub.grading_weights_json)}</td>
                  <td className="px-4 py-3">{sub.assigned_teachers.length}</td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-1.5">
                      <button type="button" onClick={() => setDocsTarget(sub)} className="rounded border border-indigo-200 px-2 py-1 font-semibold text-indigo-700">
                        📎 ({sub.resources_count})
                      </button>
                      <button type="button" onClick={() => openEdit(sub)} className="rounded border px-2 py-1 font-semibold">
                        {isAr ? "تعديل" : "Edit"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setDeleting({ url: `/api/v1/academics/subjects/${sub.id}`, label: isAr ? sub.name_ar : sub.name_en })}
                        className="rounded border border-rose-200 px-2 py-1 font-semibold text-rose-600"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Add/Edit Subject Modal */}
      <CrudModal
        open={modalOpen}
        isAr={isAr}
        title={editing ? (isAr ? "تعديل المادة الدراسية" : "Edit Subject") : isAr ? "إضافة مادة دراسية" : "Add Subject"}
        onClose={() => setModalOpen(false)}
        onSubmit={handleSaveSubject}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input
            required
            disabled={Boolean(editing)}
            value={form.code}
            onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase() })}
            placeholder="MATH-101"
            className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100"
          />
          <select
            value={form.program_grade_id}
            onChange={(e) => setForm({ ...form, program_grade_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{isAr ? `عام لـ${terms.allPrograms}` : `${terms.allPrograms} / General`}</option>
            {programs.map((p) => (
              <option key={String(p.id)} value={String(p.id)}>
                {String(isAr ? p.name_ar : p.name_en)}
              </option>
            ))}
          </select>
          <input
            required
            value={form.name_en}
            onChange={(e) => setForm({ ...form, name_en: e.target.value })}
            placeholder="Subject Name (EN)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            required
            dir="rtl"
            value={form.name_ar}
            onChange={(e) => setForm({ ...form, name_ar: e.target.value })}
            placeholder="اسم المادة (عربي)"
            className="rounded-lg border px-3 py-2"
          />
          <input
            type="number"
            min={0.5}
            step="0.5"
            value={form.credit_hours}
            onChange={(e) => setForm({ ...form, credit_hours: Number(e.target.value) })}
            placeholder="Credit Hours"
            className="rounded-lg border px-3 py-2"
          />
          <input
            type="number"
            min={0}
            max={40}
            value={form.weekly_periods}
            onChange={(e) => setForm({ ...form, weekly_periods: Number(e.target.value) })}
            placeholder="Weekly Periods"
            className="rounded-lg border px-3 py-2"
          />
          <input
            type="number"
            min={0}
            value={form.pass_mark}
            onChange={(e) => setForm({ ...form, pass_mark: Number(e.target.value) })}
            placeholder="Pass Mark"
            className="rounded-lg border px-3 py-2"
          />
          <input
            type="number"
            min={1}
            value={form.max_mark}
            onChange={(e) => setForm({ ...form, max_mark: Number(e.target.value) })}
            placeholder="Max Mark"
            className="rounded-lg border px-3 py-2"
          />

          {/* Color Swatches */}
          <div className="sm:col-span-2">
            <div className="mb-1.5 font-semibold text-slate-600">{isAr ? "لون شارة المادة" : "Subject Badge Color"}</div>
            <div className="flex flex-wrap items-center gap-2">
              {COLOR_SWATCHES.map((hex) => (
                <button
                  key={hex}
                  type="button"
                  onClick={() => setForm({ ...form, color_hex: hex })}
                  className={`h-7 w-7 rounded-full border-2 ${form.color_hex === hex ? "border-slate-900 scale-110" : "border-transparent"}`}
                  style={{ backgroundColor: hex }}
                />
              ))}
              <label className="ms-auto flex items-center gap-2 font-semibold">
                <input
                  type="checkbox"
                  checked={form.is_elective}
                  onChange={(e) => setForm({ ...form, is_elective: e.target.checked })}
                />
                <span>{isAr ? "مادة اختيارية" : "Elective Subject"}</span>
              </label>
            </div>
          </div>

          {/* Grading Weights Editor */}
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 sm:col-span-2 dark:border-white/10 dark:bg-slate-800/50">
            <div className="mb-2 flex items-center justify-between font-bold">
              <span>{isAr ? "أوزان التقييم (%)" : "Grading Category Weights (%)"}</span>
              <span className={Math.abs(weightsSum - 100) <= 0.05 ? "text-emerald-600" : "text-rose-600"}>
                {isAr ? `المجموع: ${weightsSum}%` : `Total: ${weightsSum}%`}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
              {(Object.keys(form.weights) as Array<keyof typeof form.weights>).map((k) => (
                <label key={k} className="block">
                  <span className="block text-[10px] font-semibold uppercase text-slate-500">{k}</span>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    value={form.weights[k]}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        weights: { ...form.weights, [k]: Number(e.target.value) },
                      })
                    }
                    className="mt-0.5 w-full rounded-lg border bg-white px-2 py-1.5 font-mono text-xs"
                  />
                </label>
              ))}
            </div>
          </div>
        </div>
      </CrudModal>

      {/* Assign Teacher Modal */}
      <CrudModal
        open={Boolean(assignTarget)}
        isAr={isAr}
        title={isAr ? `إسناد معلم — ${assignTarget?.name_ar || ""}` : `Assign Teacher — ${assignTarget?.name_en || ""}`}
        onClose={() => setAssignTarget(null)}
        onSubmit={handleAssignTeacher}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select
            required
            value={assignForm.teacher_id}
            onChange={(e) => setAssignForm({ ...assignForm, teacher_id: e.target.value })}
            className="rounded-lg border px-3 py-2 sm:col-span-2"
          >
            <option value="">{isAr ? "اختر المعلم..." : "Select Teacher..."}</option>
            {staff.map((st) => (
              <option key={String(st.user_id || st.id)} value={String(st.user_id || st.id)}>
                {String(isAr ? st.full_name_ar : st.full_name_en)}
              </option>
            ))}
          </select>
          <select
            value={assignForm.section_id}
            onChange={(e) => setAssignForm({ ...assignForm, section_id: e.target.value })}
            className="rounded-lg border px-3 py-2"
          >
            <option value="">{terms.allSections}</option>
            {sections.map((s) => (
              <option key={String(s.id)} value={String(s.id)}>
                {String(isAr ? s.name_ar : s.name_en)}
              </option>
            ))}
          </select>
          <input
            type="number"
            min={0}
            max={40}
            value={assignForm.weekly_periods}
            onChange={(e) => setAssignForm({ ...assignForm, weekly_periods: Number(e.target.value) })}
            placeholder="Weekly Periods"
            className="rounded-lg border px-3 py-2"
          />
        </div>
      </CrudModal>

      {/* Subject Multi-Document Manager Modal */}
      {docsTarget && (
        <div
          dir={isAr ? "rtl" : "ltr"}
          className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm"
          onClick={(e) => {
            if (e.target === e.currentTarget) setDocsTarget(null);
          }}
        >
          <div className="w-full max-w-2xl rounded-2xl border bg-white p-5 shadow-2xl dark:border-white/10 dark:bg-slate-900">
            <div className="flex items-center justify-between border-b pb-3 dark:border-white/10">
              <div>
                <h3 className="text-sm font-extrabold">
                  {isAr ? `ملفات ومصادر المادة: ${docsTarget.name_ar}` : `Subject Documents: ${docsTarget.name_en}`}
                </h3>
                <div className="font-mono text-[11px] text-slate-400">{docsTarget.code}</div>
              </div>
              <button type="button" onClick={() => setDocsTarget(null)} className="rounded-lg border px-2.5 py-1 text-xs font-bold">
                ✕
              </button>
            </div>

            {/* Multi-file Uploader */}
            <div className="mt-4 rounded-xl border border-dashed border-indigo-300 bg-indigo-50/40 p-3.5 text-xs dark:border-indigo-500/30 dark:bg-indigo-500/10">
              <div className="grid gap-2 sm:grid-cols-3">
                <select value={docType} onChange={(e) => setDocType(e.target.value)} className="rounded-lg border bg-white px-2 py-1.5 dark:bg-slate-900">
                  <option value="SYLLABUS">SYLLABUS</option>
                  <option value="TEXTBOOK">TEXTBOOK</option>
                  <option value="WORKSHEET">WORKSHEET</option>
                  <option value="SLIDES">SLIDES</option>
                  <option value="TEACHER_GUIDE">TEACHER_GUIDE</option>
                </select>
                <select value={docVisibility} onChange={(e) => setDocVisibility(e.target.value)} className="rounded-lg border bg-white px-2 py-1.5 dark:bg-slate-900">
                  <option value="STUDENT_PARENT">{isAr ? "الطلاب وأولياء الأمور" : "Students & Parents"}</option>
                  <option value="TEACHER_ONLY">{isAr ? "المعلمون فقط" : "Teachers Only"}</option>
                  <option value="ADMIN_ONLY">{isAr ? "الإدارة فقط" : "Admin Only"}</option>
                </select>
                <label className="flex items-center gap-1.5 px-2 font-semibold">
                  <input type="checkbox" checked={docDownloadable} onChange={(e) => setDocDownloadable(e.target.checked)} />
                  <span>{isAr ? "قابل للتحميل" : "Downloadable"}</span>
                </label>
              </div>
              <input
                type="file"
                multiple
                disabled={busy}
                accept=".pdf,.docx,.pptx,.epub,.jpg,.jpeg,.png,.webp"
                onChange={(e) => {
                  void handleUploadSubjectDocs(docsTarget.id, e.target.files);
                  e.target.value = "";
                }}
                className="mt-3 w-full text-xs"
              />
            </div>

            {/* Existing Docs List */}
            <div className="mt-4 max-h-72 space-y-2 overflow-y-auto text-xs">
              {docsTarget.resources.length === 0 ? (
                <div className="py-6 text-center text-slate-400">
                  {isAr ? "لا توجد ملفات مرفقة لهذه المادة بعد." : "No documents attached to this subject yet."}
                </div>
              ) : (
                docsTarget.resources.map((r) => (
                  <div key={r.id} className="flex items-center justify-between rounded-xl border p-2.5 dark:border-white/10">
                    <div className="min-w-0">
                      <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-bold text-indigo-700">
                        {r.resource_type}
                      </span>
                      <div className="mt-0.5 truncate font-bold">{isAr ? r.title_ar : r.title_en}</div>
                      <div className="text-[10px] text-slate-400">
                        {r.original_filename} {r.page_count ? `· ${r.page_count}p` : ""}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setPreviewDoc(r)}
                        className="rounded-lg bg-indigo-600 px-2.5 py-1 font-bold text-white"
                      >
                        👁️ {isAr ? "معاينة" : "Preview"}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setDeleting({
                            url: `/api/v1/academics/subjects/resources/${r.id}`,
                            label: isAr ? r.title_ar : r.title_en,
                          })
                        }
                        className="rounded-lg border border-rose-200 px-2 py-1 font-semibold text-rose-600"
                      >
                        ✕
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      <BookDocumentPreviewModal
        open={Boolean(previewDoc)}
        doc={previewDoc}
        isAr={isAr}
        allowDownloadOverride
        onClose={() => setPreviewDoc(null)}
      />

      <ConfirmDeleteModal
        open={Boolean(deleting)}
        isAr={isAr}
        itemLabel={deleting?.label || ""}
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
