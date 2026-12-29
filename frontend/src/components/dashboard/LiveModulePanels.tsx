"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import {
  BulkActionBar,
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  downloadBulkBinary,
  useBulkSelection,
} from "@/components/shared/CrudPrimitives";
import { HrBiometricPayrollWorkbench } from "@/components/dashboard/HrBiometricPayrollWorkbench";
import { ContextualMiniVault } from "@/components/dashboard/DocumentVaultPanel";
import CurriculumStudioPanel from "@/components/dashboard/CurriculumStudioPanel";
import SubjectsStudioPanel from "@/components/dashboard/SubjectsStudioPanel";
import TimetableStudioPanel from "@/components/dashboard/TimetableStudioPanel";

export {
  LiveCampusLifeModulePanel,
  LiveLibraryInventoryPanel,
  LiveTransportPanel,
} from "./LiveOperationsPanels";

interface GenericModuleProps {
  campusId?: string;
  yearId?: string;
  onApprovalsChanged?: () => void;
}

function Banner({ notice, error }: { notice: string | null; error: string | null }) {
  return (
    <>
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}
    </>
  );
}

async function resolveCampusAndYear(
  campusId: string | undefined,
  yearId: string | undefined,
  locale: "ar" | "en",
): Promise<{ cid?: string; yid?: string }> {
  let cid = campusId || undefined;
  let yid = yearId || undefined;
  if (!cid) {
    try {
      const list = await clientApiFetch<Array<{ id: string }>>("/api/v1/campuses", { locale });
      if (Array.isArray(list) && list[0]?.id) cid = String(list[0].id);
    } catch { }
  }
  if (!yid) {
    try {
      const list = await clientApiFetch<Array<{ id: string; is_current?: boolean }>>("/api/v1/academics/years", { locale });
      if (Array.isArray(list) && list.length > 0) {
        const cur = list.find((y) => y.is_current) || list[0];
        yid = String(cur.id);
      }
    } catch { }
  }
  return { cid, yid };
}

// ------------------------------------------------------------------
// 1. Live Students Panel (Full CRUD: Add, Search, Filter, Edit, Withdraw)
// ------------------------------------------------------------------
export function LiveStudentsPanel({ campusId }: GenericModuleProps) {
  const { locale, isAr } = useLocale();
  const [rows, setRows] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [withdrawing, setWithdrawing] = useState<Record<string, unknown> | null>(null);
  const [vaultStudent, setVaultStudent] = useState<Record<string, unknown> | null>(null);

  const [form, setForm] = useState({
    full_name_en: "",
    full_name_ar: "",
    date_of_birth: "2014-05-01",
    gender: "MALE" as "MALE" | "FEMALE",
    national_id: "",
    status: "ACTIVE",
  });

  // Phase B: Bulk Selection, Assign Section, Promote & Branded PDF Packs
  const [programs, setPrograms] = useState<Array<Record<string, unknown>>>([]);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);
  const [years, setYears] = useState<Array<Record<string, unknown>>>([]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [assignModalOpen, setAssignModalOpen] = useState(false);
  const [assignForm, setAssignForm] = useState({ program_grade_id: "", section_id: "", academic_year_id: "" });
  const [promoteModalOpen, setPromoteModalOpen] = useState(false);
  const [promoteForm, setPromoteForm] = useState({ target_academic_year_id: "", target_program_grade_id: "", target_section_id: "" });

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (campusId) qs.set("campus_id", campusId);
      const [res, progList, secList, yrList] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>(
          `/api/v1/sis/students${qs.toString() ? `?${qs.toString()}` : ""}`,
          { locale },
        ),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/years", { locale }).catch(() => []),
      ]);
      setRows(Array.isArray(res) ? res : res.items || []);
      setPrograms(Array.isArray(progList) ? progList : []);
      setSections(Array.isArray(secList) ? secList : []);
      setYears(Array.isArray(yrList) ? yrList : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load students.");
    } finally {
      setLoading(false);
    }
  }, [campusId, locale]);

  useEffect(() => {
    load();
  }, [load]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return rows.filter((s) => {
      if (statusFilter && String(s.status || "ACTIVE") !== statusFilter) return false;
      if (!q) return true;
      return (
        String(s.admission_no || "").toLowerCase().includes(q) ||
        String(s.full_name_en || "").toLowerCase().includes(q) ||
        String(s.full_name_ar || "").toLowerCase().includes(q) ||
        String(s.national_id || "").toLowerCase().includes(q)
      );
    });
  }, [rows, search, statusFilter]);

  const sel = useBulkSelection(filtered, (s) => String(s.id || ""));

  async function handleStudentBatchPrint(
    endpoint: string,
    payload: Record<string, unknown>,
    fallbackFilename: string,
  ) {
    setBulkBusy(true);
    setError(null);
    setNotice(null);
    try {
      const { filename, docCount } = await downloadBulkBinary(endpoint, {
        locale,
        body: {
          ...payload,
          campus_id: campusId || undefined,
          locale,
        },
        fallbackFilename,
      });
      setNotice(
        isAr
          ? `تم توليد الحزمة الرسمية بنجاح (${docCount || sel.selectedCount} وثيقة): ${filename}`
          : `Branded batch pack generated (${docCount || sel.selectedCount} docs): ${filename}`,
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Batch print failed.");
    } finally {
      setBulkBusy(false);
    }
  }

  async function handleExportStudents(format: "XLSX" | "CSV") {
    setBulkBusy(true);
    setError(null);
    try {
      const { filename } = await downloadBulkBinary("/api/v1/documents/bulk/export/students_and_guardians", {
        locale,
        body: { format, campus_id: campusId || undefined },
        fallbackFilename: `students.${format.toLowerCase()}`,
      });
      setNotice(isAr ? `تم التصدير: ${filename}` : `Exported: ${filename}`);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Export failed.");
    } finally {
      setBulkBusy(false);
    }
  }

  async function submitBulkAssignSection() {
    setBulkBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ updated_count: number }>("/api/v1/sis/students/bulk-assign-section", {
        method: "POST",
        locale,
        body: JSON.stringify({
          student_ids: sel.selectedIds,
          program_grade_id: assignForm.program_grade_id,
          section_id: assignForm.section_id,
          academic_year_id: assignForm.academic_year_id || undefined,
        }),
      });
      setAssignModalOpen(false);
      sel.clearSelection();
      setNotice(
        isAr
          ? `تم توزيع/نقل ${res.updated_count} طالب إلى الشعبة المحددة بنجاح.`
          : `Assigned ${res.updated_count} student(s) to target section.`,
      );
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Bulk section assignment failed.");
    } finally {
      setBulkBusy(false);
    }
  }

  async function submitBulkPromote() {
    setBulkBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ promoted_count: number }>("/api/v1/sis/students/bulk-promote", {
        method: "POST",
        locale,
        body: JSON.stringify({
          student_ids: sel.selectedIds,
          target_academic_year_id: promoteForm.target_academic_year_id,
          target_program_grade_id: promoteForm.target_program_grade_id,
          target_section_id: promoteForm.target_section_id || undefined,
        }),
      });
      setPromoteModalOpen(false);
      sel.clearSelection();
      setNotice(
        isAr
          ? `تمت ترقية ${res.promoted_count} طالب إلى العام والصف الجديد بنجاح.`
          : `Promoted ${res.promoted_count} student(s) successfully.`,
      );
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Bulk promotion failed.");
    } finally {
      setBulkBusy(false);
    }
  }

  async function handleBulkWithdrawStudents() {
    const failed: string[] = [];
    for (const id of sel.selectedIds) {
      try {
        await clientApiFetch(`/api/v1/sis/students/${id}`, { method: "DELETE", locale });
      } catch (err) {
        failed.push(err instanceof Error ? err.message : id);
      }
    }
    sel.clearSelection();
    if (failed.length > 0) {
      setError(
        isAr
          ? `فشل سحب ${failed.length} طالب: ${failed[0]}`
          : `Failed to withdraw ${failed.length} student(s): ${failed[0]}`,
      );
    } else {
      setNotice(isAr ? "تمت أرشفة / سحب الطلاب المحددين." : "Selected students withdrawn / archived.");
    }
    await load();
  }

  function openAdd() {
    setEditing(null);
    setModalErr(null);
    setForm({ full_name_en: "", full_name_ar: "", date_of_birth: "2014-05-01", gender: "MALE", national_id: "", status: "ACTIVE" });
    setModalOpen(true);
  }

  function openEdit(s: Record<string, unknown>) {
    setEditing(s);
    setModalErr(null);
    setForm({
      full_name_en: String(s.full_name_en || ""),
      full_name_ar: String(s.full_name_ar || ""),
      date_of_birth: String(s.date_of_birth || "2014-05-01").slice(0, 10),
      gender: (String(s.gender || "MALE") === "FEMALE" ? "FEMALE" : "MALE"),
      national_id: String(s.national_id || ""),
      status: String(s.status || "ACTIVE"),
    });
    setModalOpen(true);
  }

  async function handleSave() {
    setBusy(true);
    setModalErr(null);
    try {
      if (editing) {
        await clientApiFetch(`/api/v1/sis/students/${String(editing.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            full_name_en: form.full_name_en.trim(),
            full_name_ar: form.full_name_ar.trim(),
            date_of_birth: form.date_of_birth,
            gender: form.gender,
            national_id: form.national_id.trim() || null,
            status: form.status,
          }),
        });
        setNotice(isAr ? "تم تحديث ملف الطالب وحفظه." : "Student profile updated.");
      } else {
        await clientApiFetch("/api/v1/sis/students", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: campusId || undefined,
            full_name_en: form.full_name_en.trim(),
            full_name_ar: form.full_name_ar.trim(),
            date_of_birth: form.date_of_birth,
            gender: form.gender,
            national_id: form.national_id.trim() || undefined,
          }),
        });
        setNotice(isAr ? "تم إضافة الطالب وحفظه في قاعدة البيانات." : "Student created and persisted to PostgreSQL.");
      }
      setModalOpen(false);
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save student.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmWithdraw() {
    if (!withdrawing) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/sis/students/${String(withdrawing.id)}`, { method: "DELETE", locale });
      setWithdrawing(null);
      setNotice(isAr ? "تم سحب/أرشفة ملف الطالب." : "Student withdrawn / archived.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to withdraw student.");
      setWithdrawing(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <CrudToolbar
        isAr={isAr}
        title={isAr ? "دليل وملفات الطلاب" : "Student Affairs & Directory"}
        totalCount={filtered.length}
        search={search}
        onSearchChange={setSearch}
        searchPlaceholderAr="بحث بالاسم أو الرقم الأكاديمي أو الهوية..."
        searchPlaceholderEn="Search name, admission no, or national ID..."
        filterValue={statusFilter}
        onFilterChange={setStatusFilter}
        filterOptions={[
          { value: "", labelAr: "جميع الحالات", labelEn: "All Statuses" },
          { value: "ACTIVE", labelAr: "نشط", labelEn: "Active" },
          { value: "SUSPENDED", labelAr: "موقوف", labelEn: "Suspended" },
          { value: "GRADUATED", labelAr: "متخرج", labelEn: "Graduated" },
          { value: "WITHDRAWN", labelAr: "منسحب", labelEn: "Withdrawn" },
        ]}
        addLabelAr="إضافة طالب"
        addLabelEn="Add Student"
        onAdd={openAdd}
        onRefresh={load}
        refreshing={loading}
        bulkModuleKey="students_and_guardians"
        bulkCampusId={campusId}
        onBulkComplete={load}
        onQuickPdfPack={() =>
          void handleStudentBatchPrint(
            "/api/v1/documents/batch/print-students",
            { doc_kind: "SECTION_ROSTER", output_format: "merged_pdf" },
            "section_roster.pdf",
          )
        }
        quickPdfLabelAr="كشف الشعبة PDF"
        quickPdfLabelEn="Section Roster PDF"
      />

      <BulkActionBar
        isAr={isAr}
        selectedCount={sel.selectedCount}
        totalMatchingCount={filtered.length}
        onSelectAllMatching={() => sel.selectAllMatching(filtered.map((s) => String(s.id || "")))}
        onClear={sel.clearSelection}
        busy={bulkBusy}
        onExportXlsx={() => void handleExportStudents("XLSX")}
        onExportCsv={() => void handleExportStudents("CSV")}
        pdfPackOptions={[
          {
            id: "id-cards-pdf",
            labelAr: "بطاقات الهوية (PDF مدمج)",
            labelEn: "Student ID Cards (Merged PDF)",
            onClick: () =>
              void handleStudentBatchPrint(
                "/api/v1/documents/batch/print-students",
                { doc_kind: "ID_CARDS", output_format: "merged_pdf", student_ids: sel.selectedIds },
                "student_id_cards.pdf",
              ),
          },
          {
            id: "id-cards-zip",
            labelAr: "بطاقات الهوية (حزمة ZIP)",
            labelEn: "Student ID Cards (ZIP Pack)",
            onClick: () =>
              void handleStudentBatchPrint(
                "/api/v1/documents/batch/print-students",
                { doc_kind: "ID_CARDS", output_format: "zip", student_ids: sel.selectedIds },
                "student_id_cards.zip",
              ),
          },
          {
            id: "enr-certs-pdf",
            labelAr: "شهادات القيد والانتظام (PDF)",
            labelEn: "Enrollment Certificates (PDF)",
            onClick: () =>
              void handleStudentBatchPrint(
                "/api/v1/documents/batch/print-students",
                { doc_kind: "ENROLLMENT_CERTIFICATES", output_format: "merged_pdf", student_ids: sel.selectedIds },
                "enrollment_certificates.pdf",
              ),
          },
          {
            id: "section-roster-pdf",
            labelAr: "كشف الشعبة الرسمي (PDF)",
            labelEn: "Section Roster (PDF)",
            onClick: () =>
              void handleStudentBatchPrint(
                "/api/v1/documents/batch/print-students",
                { doc_kind: "SECTION_ROSTER", output_format: "merged_pdf", student_ids: sel.selectedIds },
                "section_roster.pdf",
              ),
          },
          {
            id: "report-cards-pdf",
            labelAr: "كشوف الدرجات (PDF مدمج)",
            labelEn: "Report Cards Pack (Merged PDF)",
            onClick: () =>
              void handleStudentBatchPrint(
                "/api/v1/documents/batch/print-report-cards",
                { output_format: "merged_pdf", student_ids: sel.selectedIds },
                "report_cards_pack.pdf",
              ),
          },
          {
            id: "tuition-stmts-pdf",
            labelAr: "كشوف الرسوم الدراسية (PDF)",
            labelEn: "Tuition Statements Pack (PDF)",
            onClick: () =>
              void handleStudentBatchPrint(
                "/api/v1/documents/batch/print-tuition-statements",
                { doc_kind: "TUITION_STATEMENTS", output_format: "merged_pdf", student_ids: sel.selectedIds },
                "tuition_statements.pdf",
              ),
          },
        ]}
        workflowActions={[
          {
            id: "assign-section",
            labelAr: "توزيع / نقل شعبة",
            labelEn: "Assign Section",
            icon: "⇄",
            tone: "primary",
            onClick: () => {
              setModalErr(null);
              setAssignModalOpen(true);
            },
          },
          {
            id: "promote",
            labelAr: "ترقية جماعية",
            labelEn: "Bulk Promote",
            icon: "⬆",
            tone: "emerald",
            onClick: () => {
              setModalErr(null);
              setPromoteModalOpen(true);
            },
          },
        ]}
        onBulkDelete={handleBulkWithdrawStudents}
        deleteActionType="archive"
        deleteLabelAr="سحب / أرشفة المحدد"
        deleteLabelEn="Withdraw Selected"
      />

      {loading ? (
        <div className="text-xs text-slate-500">{isAr ? "جاري التحميل..." : "Loading..."}</div>
      ) : filtered.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr="لا يوجد طلاب مسجلون بعد"
          titleEn="No students enrolled yet"
          ctaLabelAr="إضافة أول طالب"
          ctaLabelEn="Add First Student"
          onAdd={openAdd}
        />
      ) : (
        <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
          <table className="w-full text-start text-xs">
            <thead className="border-b bg-slate-50 text-slate-600 dark:border-white/10 dark:bg-slate-800">
              <tr>
                <th className="w-10 px-3 py-3">
                  <input
                    type="checkbox"
                    aria-label="Select all students"
                    checked={sel.allVisibleSelected}
                    onChange={sel.selectAllVisible}
                  />
                </th>
                <th className="px-4 py-3">{isAr ? "الرقم الأكاديمي" : "Admission No"}</th>
                <th className="px-4 py-3">{isAr ? "الاسم" : "Student Name"}</th>
                <th className="px-4 py-3">{isAr ? "الجنس" : "Gender"}</th>
                <th className="px-4 py-3">{isAr ? "الحالة" : "Status"}</th>
                <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y dark:divide-white/5">
              {filtered.map((s) => (
                <tr key={String(s.id)} className={sel.isSelected(String(s.id)) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}>
                  <td className="px-3 py-2.5">
                    <input
                      type="checkbox"
                      checked={sel.isSelected(String(s.id))}
                      onChange={() => sel.toggleOne(String(s.id))}
                    />
                  </td>
                  <td className="px-4 py-2.5 font-mono font-bold">{String(s.admission_no || "")}</td>
                  <td className="px-4 py-2.5">
                    <div className="font-semibold">{String(isAr ? s.full_name_ar : s.full_name_en)}</div>
                    <div className="text-[11px] text-slate-500">{String(isAr ? s.full_name_en : s.full_name_ar)}</div>
                  </td>
                  <td className="px-4 py-2.5">{String(s.gender || "")}</td>
                  <td className="px-4 py-2.5 font-semibold">{String(s.status || "ACTIVE")}</td>
                  <td className="px-4 py-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <button type="button" onClick={() => openEdit(s)} className="rounded border px-2.5 py-1 font-semibold hover:bg-slate-50">
                        {isAr ? "تعديل" : "Edit"}
                      </button>
                      <button type="button" onClick={() => setVaultStudent(s)} className="rounded border border-emerald-200 px-2.5 py-1 font-semibold text-emerald-700 hover:bg-emerald-50">
                        {isAr ? "ملفات الطالب" : "Docs Vault"}
                      </button>
                      <a href={`/api/v1/sis/students/${String(s.id)}/id-card-pdf?locale=${locale}`} target="_blank" rel="noreferrer" className="rounded border border-indigo-200 px-2.5 py-1 font-semibold text-indigo-700 hover:bg-indigo-50">
                        {isAr ? "بطاقة الطالب" : "ID Card"}
                      </a>
                      {String(s.status) !== "WITHDRAWN" && (
                        <button type="button" onClick={() => setWithdrawing(s)} className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50">
                          {isAr ? "أرشفة / سحب" : "Withdraw"}
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <CrudModal open={modalOpen} isAr={isAr} title={editing ? (isAr ? "تعديل ملف الطالب" : "Edit Student Profile") : isAr ? "إضافة طالب جديد" : "Add New Student"} onClose={() => setModalOpen(false)} onSubmit={handleSave} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required value={form.full_name_en} onChange={(e) => setForm({ ...form, full_name_en: e.target.value })} placeholder="Student Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={form.full_name_ar} onChange={(e) => setForm({ ...form, full_name_ar: e.target.value })} placeholder="اسم الطالب (عربي)" className="rounded-lg border px-3 py-2" />
          <input required type="date" value={form.date_of_birth} onChange={(e) => setForm({ ...form, date_of_birth: e.target.value })} className="rounded-lg border px-3 py-2" />
          <select value={form.gender} onChange={(e) => setForm({ ...form, gender: e.target.value as "MALE" | "FEMALE" })} className="rounded-lg border px-3 py-2">
            <option value="MALE">{isAr ? "ذكر" : "Male"}</option>
            <option value="FEMALE">{isAr ? "أنثى" : "Female"}</option>
          </select>
          <input value={form.national_id} onChange={(e) => setForm({ ...form, national_id: e.target.value })} placeholder="National ID / Passport" className="rounded-lg border px-3 py-2 font-mono" />
          {editing && (
            <select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })} className="rounded-lg border px-3 py-2">
              <option value="ACTIVE">ACTIVE</option>
              <option value="SUSPENDED">SUSPENDED</option>
              <option value="GRADUATED">GRADUATED</option>
              <option value="WITHDRAWN">WITHDRAWN</option>
            </select>
          )}
        </div>
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(withdrawing)}
        isAr={isAr}
        actionType="archive"
        itemLabel={withdrawing ? String(isAr ? withdrawing.full_name_ar : withdrawing.full_name_en) : ""}
        busy={busy}
        onCancel={() => setWithdrawing(null)}
        onConfirm={confirmWithdraw}
      />

      <CrudModal
        open={assignModalOpen}
        isAr={isAr}
        title={isAr ? `توزيع / نقل ${sel.selectedCount} طالب إلى شعبة` : `Assign ${sel.selectedCount} Student(s) to Section`}
        onClose={() => setAssignModalOpen(false)}
        onSubmit={submitBulkAssignSection}
        submitLabelAr="تأكيد التوزيع"
        submitLabelEn="Assign Section"
        busy={bulkBusy}
        error={modalErr}
      >
        <div className="space-y-3 text-xs">
          <select required value={assignForm.program_grade_id} onChange={(e) => setAssignForm({ ...assignForm, program_grade_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
            <option value="">{isAr ? "اختر الصف المستهدف..." : "Select Target Grade..."}</option>
            {programs.map((p) => (
              <option key={String(p.id)} value={String(p.id)}>{String(isAr ? p.name_ar : p.name_en)}</option>
            ))}
          </select>
          <select required value={assignForm.section_id} onChange={(e) => setAssignForm({ ...assignForm, section_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
            <option value="">{isAr ? "اختر الشعبة المستهدفة..." : "Select Target Section..."}</option>
            {sections
              .filter((sec) => !assignForm.program_grade_id || String(sec.program_grade_id) === assignForm.program_grade_id)
              .map((sec) => (
                <option key={String(sec.id)} value={String(sec.id)}>{String(isAr ? sec.name_ar : sec.name_en)}</option>
              ))}
          </select>
        </div>
      </CrudModal>

      <CrudModal
        open={promoteModalOpen}
        isAr={isAr}
        title={isAr ? `ترقية جماعية (${sel.selectedCount} طالب)` : `Bulk Promote (${sel.selectedCount} Students)`}
        onClose={() => setPromoteModalOpen(false)}
        onSubmit={submitBulkPromote}
        submitLabelAr="تنفيذ الترقية"
        submitLabelEn="Promote Students"
        busy={bulkBusy}
        error={modalErr}
      >
        <div className="space-y-3 text-xs">
          <select required value={promoteForm.target_academic_year_id} onChange={(e) => setPromoteForm({ ...promoteForm, target_academic_year_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
            <option value="">{isAr ? "اختر العام الدراسي الجديد..." : "Select Target Academic Year..."}</option>
            {years.map((y) => (
              <option key={String(y.id)} value={String(y.id)}>{String(y.code)} — {String(isAr ? y.name_ar : y.name_en)}</option>
            ))}
          </select>
          <select required value={promoteForm.target_program_grade_id} onChange={(e) => setPromoteForm({ ...promoteForm, target_program_grade_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
            <option value="">{isAr ? "اختر الصف المستهدف..." : "Select Target Grade..."}</option>
            {programs.map((p) => (
              <option key={String(p.id)} value={String(p.id)}>{String(isAr ? p.name_ar : p.name_en)}</option>
            ))}
          </select>
          <select value={promoteForm.target_section_id} onChange={(e) => setPromoteForm({ ...promoteForm, target_section_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
            <option value="">{isAr ? "الشعبة المستهدفة (اختياري)..." : "Target Section (Optional)..."}</option>
            {sections
              .filter((sec) => (!promoteForm.target_program_grade_id || String(sec.program_grade_id) === promoteForm.target_program_grade_id) && (!promoteForm.target_academic_year_id || String(sec.academic_year_id) === promoteForm.target_academic_year_id))
              .map((sec) => (
                <option key={String(sec.id)} value={String(sec.id)}>{String(isAr ? sec.name_ar : sec.name_en)}</option>
              ))}
          </select>
        </div>
      </CrudModal>

      {vaultStudent && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/60 px-4 pt-6 pb-6 backdrop-blur-xs"
        >
          <div className="erp-thin-scroll max-h-[88vh] w-full max-w-3xl overflow-y-auto rounded-2xl border bg-white p-5 shadow-2xl dark:border-white/10 dark:bg-slate-900">
            <div className="mb-3 flex items-center justify-between border-b pb-3 dark:border-white/10">
              <div>
                <h3 className="text-sm font-extrabold">
                  {isAr ? "خزنة وثائق ملف الطالب:" : "Student Dossier Document Vault:"}{" "}
                  {String(isAr ? vaultStudent.full_name_ar : vaultStudent.full_name_en)}
                </h3>
                <div className="font-mono text-[11px] text-slate-500">
                  {String(vaultStudent.admission_no || "")}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setVaultStudent(null)}
                className="rounded-lg border px-3 py-1.5 text-xs font-semibold"
              >
                {isAr ? "إغلاق" : "Close"}
              </button>
            </div>
            <ContextualMiniVault
              ownerType="STUDENT"
              ownerId={String(vaultStudent.id)}
              ownerName={String(isAr ? vaultStudent.full_name_ar : vaultStudent.full_name_en)}
              campusId={campusId}
            />
          </div>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------
// 2. Live Academic Structure Panel (Campuses, Years, Grades, Sections, Subjects CRUD)
// ------------------------------------------------------------------
export function LiveAcademicGradesPanel({ campusId, yearId }: GenericModuleProps) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const [subTab, setSubTab] = useState<"programs" | "sections" | "subjects" | "campuses" | "years">("programs");
  const [campuses, setCampuses] = useState<Array<Record<string, unknown>>>([]);
  const [years, setYears] = useState<Array<Record<string, unknown>>>([]);
  const [programs, setPrograms] = useState<Array<Record<string, unknown>>>([]);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Record<string, unknown> | null>(null);
  const [deleting, setDeleting] = useState<{ url: string; label: string } | null>(null);

  // Unified entity forms
  const [progForm, setProgForm] = useState({ code: "", name_en: "", name_ar: "", level_type: terms.defaultLevelType as string, stage_code: terms.defaultStageCode, sequence_order: 1 });
  const [secForm, setSecForm] = useState({ program_grade_id: "", name_en: "", name_ar: "", capacity: 30 });
  const [subForm, setSubForm] = useState({ code: "", name_en: "", name_ar: "", program_grade_id: "", credit_hours: 1 });
  const [campForm, setCampForm] = useState({ code: "", name_en: "", name_ar: "", phone: "", address_en: "" });
  const [yearForm, setYearForm] = useState({ code: "2027-2028", name_en: "", name_ar: "", start_date: "2027-09-01", end_date: "2028-06-30", is_current: false });

  const load = useCallback(async () => {
    setError(null);
    const [c, y, p, s, sub] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/campuses", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/years", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
    ]);
    const pList = Array.isArray(p) ? p : [];
    setCampuses(Array.isArray(c) ? c : []);
    setYears(Array.isArray(y) ? y : []);
    setPrograms(pList);
    setSections(Array.isArray(s) ? s : []);
    setSubjects(Array.isArray(sub) ? sub : []);
    if (pList[0]?.id) {
      setSecForm((sf) => (sf.program_grade_id ? sf : { ...sf, program_grade_id: String(pList[0].id) }));
    }
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  function openAdd() {
    setEditing(null);
    setModalErr(null);
    if (subTab === "programs") setProgForm({ code: "", name_en: "", name_ar: "", level_type: terms.defaultLevelType, stage_code: terms.defaultStageCode, sequence_order: programs.length + 1 });
    if (subTab === "sections") setSecForm({ program_grade_id: String(programs[0]?.id || ""), name_en: "", name_ar: "", capacity: 30 });
    if (subTab === "subjects") setSubForm({ code: "", name_en: "", name_ar: "", program_grade_id: "", credit_hours: 1 });
    if (subTab === "campuses") setCampForm({ code: "", name_en: "", name_ar: "", phone: "", address_en: "" });
    if (subTab === "years") setYearForm({ code: "2027-2028", name_en: "", name_ar: "", start_date: "2027-09-01", end_date: "2028-06-30", is_current: false });
    setModalOpen(true);
  }

  function openEdit(row: Record<string, unknown>) {
    setEditing(row);
    setModalErr(null);
    if (subTab === "programs") {
      setProgForm({
        code: String(row.code || ""),
        name_en: String(row.name_en || ""),
        name_ar: String(row.name_ar || ""),
        level_type: String(row.level_type || "K12_GRADE"),
        stage_code: String(row.stage_code || "PRIMARY"),
        sequence_order: Number(row.sequence_order) || 1,
      });
    } else if (subTab === "sections") {
      setSecForm({
        program_grade_id: String(row.program_grade_id || ""),
        name_en: String(row.name_en || ""),
        name_ar: String(row.name_ar || ""),
        capacity: Number(row.capacity) || 30,
      });
    } else if (subTab === "subjects") {
      setSubForm({
        code: String(row.code || ""),
        name_en: String(row.name_en || ""),
        name_ar: String(row.name_ar || ""),
        program_grade_id: String(row.program_grade_id || ""),
        credit_hours: Number(row.credit_hours) || 1,
      });
    } else if (subTab === "campuses") {
      setCampForm({
        code: String(row.code || ""),
        name_en: String(row.name_en || ""),
        name_ar: String(row.name_ar || ""),
        phone: String(row.phone || ""),
        address_en: String(row.address_en || ""),
      });
    } else if (subTab === "years") {
      setYearForm({
        code: String(row.code || ""),
        name_en: String(row.name_en || ""),
        name_ar: String(row.name_ar || ""),
        start_date: String(row.start_date || "").slice(0, 10),
        end_date: String(row.end_date || "").slice(0, 10),
        is_current: Boolean(row.is_current),
      });
    }
    setModalOpen(true);
  }

  async function handleSave() {
    setBusy(true);
    setModalErr(null);
    try {
      const { cid, yid } = await resolveCampusAndYear(campusId, yearId, locale);
      if (subTab === "programs") {
        if (editing) {
          await clientApiFetch(`/api/v1/academics/programs/${String(editing.id)}`, {
            method: "PATCH",
            locale,
            body: JSON.stringify({ name_en: progForm.name_en.trim(), name_ar: progForm.name_ar.trim(), stage_code: progForm.stage_code, sequence_order: Number(progForm.sequence_order) }),
          });
        } else {
          await clientApiFetch("/api/v1/academics/programs", {
            method: "POST",
            locale,
            body: JSON.stringify({ campus_id: cid, ...progForm, code: progForm.code.trim().toUpperCase(), sequence_order: Number(progForm.sequence_order) }),
          });
        }
      } else if (subTab === "sections") {
        if (editing) {
          await clientApiFetch(`/api/v1/academics/sections/${String(editing.id)}`, {
            method: "PATCH",
            locale,
            body: JSON.stringify({ name_en: secForm.name_en.trim(), name_ar: secForm.name_ar.trim(), capacity: Number(secForm.capacity) }),
          });
        } else {
          await clientApiFetch("/api/v1/academics/sections", {
            method: "POST",
            locale,
            body: JSON.stringify({ program_grade_id: secForm.program_grade_id, academic_year_id: yid, name_en: secForm.name_en.trim(), name_ar: secForm.name_ar.trim() || secForm.name_en.trim(), capacity: Number(secForm.capacity) }),
          });
        }
      } else if (subTab === "subjects") {
        if (editing) {
          await clientApiFetch(`/api/v1/academics/subjects/${String(editing.id)}`, {
            method: "PATCH",
            locale,
            body: JSON.stringify({ name_en: subForm.name_en.trim(), name_ar: subForm.name_ar.trim(), credit_hours: Number(subForm.credit_hours) }),
          });
        } else {
          await clientApiFetch("/api/v1/academics/subjects", {
            method: "POST",
            locale,
            body: JSON.stringify({ program_grade_id: subForm.program_grade_id || null, code: subForm.code.trim().toUpperCase(), name_en: subForm.name_en.trim(), name_ar: subForm.name_ar.trim(), credit_hours: Number(subForm.credit_hours) }),
          });
        }
      } else if (subTab === "campuses") {
        if (editing) {
          await clientApiFetch(`/api/v1/campuses/${String(editing.id)}`, {
            method: "PATCH",
            locale,
            body: JSON.stringify({ name_en: campForm.name_en.trim(), name_ar: campForm.name_ar.trim(), phone: campForm.phone.trim() || null, address_en: campForm.address_en.trim() || null }),
          });
        } else {
          await clientApiFetch("/api/v1/campuses", {
            method: "POST",
            locale,
            body: JSON.stringify({ code: campForm.code.trim().toUpperCase(), name_en: campForm.name_en.trim(), name_ar: campForm.name_ar.trim(), phone: campForm.phone.trim() || null, address_en: campForm.address_en.trim() || null }),
          });
        }
      } else if (subTab === "years") {
        if (editing) {
          await clientApiFetch(`/api/v1/academics/years/${String(editing.id)}`, {
            method: "PATCH",
            locale,
            body: JSON.stringify(yearForm),
          });
        } else {
          await clientApiFetch("/api/v1/academics/years", {
            method: "POST",
            locale,
            body: JSON.stringify(yearForm),
          });
        }
      }
      setModalOpen(false);
      setNotice(isAr ? "تم الحفظ في قاعدة البيانات بنجاح." : "Saved successfully.");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save record.");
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
      setNotice(isAr ? "تم حذف السجل." : "Record deleted.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  const activeRows = useMemo(() => {
    const src =
      subTab === "programs"
        ? programs
        : subTab === "sections"
          ? sections
          : subTab === "subjects"
            ? subjects
            : subTab === "campuses"
              ? campuses
              : years;
    const q = search.trim().toLowerCase();
    return src.filter((r) => !q || JSON.stringify(r).toLowerCase().includes(q));
  }, [subTab, programs, sections, subjects, campuses, years, search]);

  const deleteBase =
    subTab === "programs"
      ? "/api/v1/academics/programs"
      : subTab === "sections"
        ? "/api/v1/academics/sections"
        : subTab === "subjects"
          ? "/api/v1/academics/subjects"
          : subTab === "campuses"
            ? "/api/v1/campuses"
            : "/api/v1/academics/years";

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <div className="relative z-10 mt-1 flex flex-wrap items-center gap-2.5">
        {(
          [
            ["programs", `${terms.academicUnits} (${programs.length})`],
            ["sections", `${terms.sectionPlural} (${sections.length})`],
            ["subjects", `${terms.subjectPlural} (${subjects.length})`],
            ["campuses", `${isAr ? "الفروع" : "Campuses"} (${campuses.length})`],
            ["years", `${isAr ? "الأعوام الدراسية" : "Academic Years"} (${years.length})`],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setSubTab(id)}
            className={`rounded-xl px-3.5 py-2 text-xs font-bold transition ${subTab === id
              ? "bg-indigo-600 text-white shadow-xs"
              : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-white/10 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
              }`}
          >
            {label}
          </button>
        ))}
      </div>

      {subTab === "subjects" ? (
        <SubjectsStudioPanel />
      ) : (
        <>
          <CrudToolbar
            isAr={isAr}
            title={terms.academicStructureTitle}
            totalCount={activeRows.length}
            search={search}
            onSearchChange={setSearch}
            addLabelAr="إضافة جديد"
            addLabelEn="Add New"
            onAdd={openAdd}
            onRefresh={load}
            bulkModuleKey="academics_structure"
            bulkCampusId={campusId}
            bulkYearId={yearId}
            onBulkComplete={load}
          />

          {activeRows.length === 0 ? (
            <CrudEmptyState isAr={isAr} titleAr="لا توجد سجلات بعد" titleEn="No records yet" onAdd={openAdd} />
          ) : (
            <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
              <table className="w-full text-start text-xs">
                <thead className="border-b bg-slate-50 dark:bg-slate-800">
                  <tr>
                    <th className="px-4 py-3">{isAr ? "الكود / المعرّف" : "Code"}</th>
                    <th className="px-4 py-3">{isAr ? "الاسم" : "Name"}</th>
                    <th className="px-4 py-3">{isAr ? "التفاصيل" : "Details"}</th>
                    <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {activeRows.map((r) => (
                    <tr key={String(r.id)}>
                      <td className="px-4 py-2.5 font-mono font-bold">{String(r.code || r.stage_code || "—")}</td>
                      <td className="px-4 py-2.5 font-semibold">{String(isAr ? r.name_ar : r.name_en)}</td>
                      <td className="px-4 py-2.5 text-slate-500">
                        {subTab === "programs" && `${String(r.level_type || "")} · ${String(r.stage_code || "")}`}
                        {subTab === "sections" && `Cap: ${String(r.capacity || 30)}`}
                        {subTab === "campuses" && String(r.phone || r.address_en || "ACTIVE")}
                        {subTab === "years" && `${String(r.start_date || "")} → ${String(r.end_date || "")} ${r.is_current ? "(CURRENT)" : ""}`}
                      </td>
                      <td className="px-4 py-2.5 flex flex-wrap gap-2">
                        {subTab === "sections" && (
                          <>
                            <button
                              type="button"
                              onClick={() =>
                                void downloadBulkBinary("/api/v1/documents/batch/print-students", {
                                  locale,
                                  body: { doc_kind: "SECTION_ROSTER", section_id: String(r.id), output_format: "merged_pdf", locale },
                                  fallbackFilename: `roster_${String(r.name_en || "section")}.pdf`,
                                }).catch((err) => setError(err instanceof Error ? err.message : "Print failed"))
                              }
                              className="rounded border border-indigo-200 px-2 py-1 font-semibold text-indigo-700 hover:bg-indigo-50"
                            >
                              {isAr ? "كشف الشعبة PDF" : "Roster PDF"}
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                void downloadBulkBinary("/api/v1/documents/batch/print-report-cards", {
                                  locale,
                                  body: { section_id: String(r.id), output_format: "merged_pdf", locale },
                                  fallbackFilename: `report_cards_${String(r.name_en || "section")}.pdf`,
                                }).catch((err) => setError(err instanceof Error ? err.message : "Print failed"))
                              }
                              className="rounded border border-emerald-200 px-2 py-1 font-semibold text-emerald-700 hover:bg-emerald-50"
                            >
                              {isAr ? "كشوف الدرجات PDF" : "Report Cards"}
                            </button>
                          </>
                        )}
                        <button type="button" onClick={() => openEdit(r)} className="rounded border px-2.5 py-1 font-semibold hover:bg-slate-50">
                          {isAr ? "تعديل" : "Edit"}
                        </button>
                        <button type="button" onClick={() => setDeleting({ url: `${deleteBase}/${String(r.id)}`, label: String(isAr ? r.name_ar : r.name_en) })} className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50">
                          {isAr ? "حذف" : "Delete"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      <CrudModal open={modalOpen} isAr={isAr} title={editing ? (isAr ? "تعديل السجل" : "Edit Record") : isAr ? "إضافة سجل جديد" : "Add New Record"} onClose={() => setModalOpen(false)} onSubmit={handleSave} busy={busy} error={modalErr}>
        {subTab === "programs" && (
          <div className="grid gap-3 text-xs sm:grid-cols-2">
            <input required disabled={Boolean(editing)} value={progForm.code} onChange={(e) => setProgForm({ ...progForm, code: e.target.value.toUpperCase() })} placeholder={terms.type === "COLLEGE_UNIVERSITY" ? "CS-BSC / BUS-BBA" : terms.type === "TRAINING_INSTITUTE" ? "IT-BOOT / ENG-PRO" : "G1 / KG1"} className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
            <select disabled={Boolean(editing)} value={progForm.level_type} onChange={(e) => setProgForm({ ...progForm, level_type: e.target.value })} className="rounded-lg border px-3 py-2 disabled:bg-slate-100">
              <option value="K12_GRADE">K12_GRADE</option>
              <option value="UNIVERSITY_PROGRAM">UNIVERSITY_PROGRAM</option>
              <option value="COLLEGE_PROGRAM">COLLEGE_PROGRAM</option>
              <option value="TRAINING_PROGRAM">TRAINING_PROGRAM</option>
              <option value="EARLY_CHILDHOOD">EARLY_CHILDHOOD</option>
            </select>
            <input required value={progForm.name_en} onChange={(e) => setProgForm({ ...progForm, name_en: e.target.value })} placeholder={`${terms.programSingular} (EN)`} className="rounded-lg border px-3 py-2" />
            <input required dir="rtl" value={progForm.name_ar} onChange={(e) => setProgForm({ ...progForm, name_ar: e.target.value })} placeholder={`اسم ${terms.programSingular} (عربي)`} className="rounded-lg border px-3 py-2" />
            <select value={progForm.stage_code} onChange={(e) => setProgForm({ ...progForm, stage_code: e.target.value })} className="rounded-lg border px-3 py-2 font-mono">
              <option value="PRE_K">PRE_K</option>
              <option value="PRIMARY">PRIMARY</option>
              <option value="PREP">PREP</option>
              <option value="SECONDARY">SECONDARY</option>
              <option value="COLLEGE">COLLEGE</option>
              <option value="POSTGRAD">POSTGRAD</option>
              <option value="TRAINING">TRAINING</option>
            </select>
            <input type="number" min={1} value={progForm.sequence_order} onChange={(e) => setProgForm({ ...progForm, sequence_order: Number(e.target.value) })} placeholder="Order" className="rounded-lg border px-3 py-2" />
          </div>
        )}
        {subTab === "sections" && (
          <div className="grid gap-3 text-xs sm:grid-cols-2">
            {!editing && (
              <select required value={secForm.program_grade_id} onChange={(e) => setSecForm({ ...secForm, program_grade_id: e.target.value })} className="rounded-lg border px-3 py-2 sm:col-span-2">
                <option value="">{isAr ? `اختر ${terms.programSingular}...` : `Select ${terms.programSingular}...`}</option>
                {programs.map((p) => <option key={String(p.id)} value={String(p.id)}>{String(isAr ? p.name_ar : p.name_en)}</option>)}
              </select>
            )}
            <input required value={secForm.name_en} onChange={(e) => setSecForm({ ...secForm, name_en: e.target.value })} placeholder={terms.type === "COLLEGE_UNIVERSITY" ? "Cohort 1 / Hall A" : "Section A"} className="rounded-lg border px-3 py-2" />
            <input required dir="rtl" value={secForm.name_ar} onChange={(e) => setSecForm({ ...secForm, name_ar: e.target.value })} placeholder={terms.type === "COLLEGE_UNIVERSITY" ? "المجموعة 1 / القاعة أ" : "شعبة أ"} className="rounded-lg border px-3 py-2" />
            <input type="number" min={1} max={500} value={secForm.capacity} onChange={(e) => setSecForm({ ...secForm, capacity: Number(e.target.value) })} placeholder="Capacity" className="rounded-lg border px-3 py-2" />
          </div>
        )}
        {subTab === "subjects" && (
          <div className="grid gap-3 text-xs sm:grid-cols-2">
            <input required disabled={Boolean(editing)} value={subForm.code} onChange={(e) => setSubForm({ ...subForm, code: e.target.value.toUpperCase() })} placeholder={terms.type === "COLLEGE_UNIVERSITY" ? "CS101" : "MATH101"} className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
            <input type="number" min={0.5} step="0.5" value={subForm.credit_hours} onChange={(e) => setSubForm({ ...subForm, credit_hours: Number(e.target.value) })} placeholder="Credit Hours" className="rounded-lg border px-3 py-2" />
            <input required value={subForm.name_en} onChange={(e) => setSubForm({ ...subForm, name_en: e.target.value })} placeholder={`${terms.subjectSingular} (EN)`} className="rounded-lg border px-3 py-2" />
            <input required dir="rtl" value={subForm.name_ar} onChange={(e) => setSubForm({ ...subForm, name_ar: e.target.value })} placeholder={`اسم ${terms.subjectSingular} (عربي)`} className="rounded-lg border px-3 py-2" />
          </div>
        )}
        {subTab === "campuses" && (
          <div className="grid gap-3 text-xs sm:grid-cols-2">
            <input required disabled={Boolean(editing)} value={campForm.code} onChange={(e) => setCampForm({ ...campForm, code: e.target.value.toUpperCase() })} placeholder="NORTH" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
            <input value={campForm.phone} onChange={(e) => setCampForm({ ...campForm, phone: e.target.value })} placeholder="Phone" className="rounded-lg border px-3 py-2" />
            <input required value={campForm.name_en} onChange={(e) => setCampForm({ ...campForm, name_en: e.target.value })} placeholder="Campus Name (EN)" className="rounded-lg border px-3 py-2" />
            <input required dir="rtl" value={campForm.name_ar} onChange={(e) => setCampForm({ ...campForm, name_ar: e.target.value })} placeholder="اسم الفرع (عربي)" className="rounded-lg border px-3 py-2" />
            <input value={campForm.address_en} onChange={(e) => setCampForm({ ...campForm, address_en: e.target.value })} placeholder="Address" className="rounded-lg border px-3 py-2 sm:col-span-2" />
          </div>
        )}
        {subTab === "years" && (
          <div className="grid gap-3 text-xs sm:grid-cols-2">
            <input required value={yearForm.code} onChange={(e) => setYearForm({ ...yearForm, code: e.target.value })} placeholder="2027-2028" className="rounded-lg border px-3 py-2 font-mono" />
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={yearForm.is_current} onChange={(e) => setYearForm({ ...yearForm, is_current: e.target.checked })} />
              <span>{isAr ? "العام الدراسي الحالي" : "Current Academic Year"}</span>
            </label>
            <input required value={yearForm.name_en} onChange={(e) => setYearForm({ ...yearForm, name_en: e.target.value })} placeholder="Academic Year (EN)" className="rounded-lg border px-3 py-2" />
            <input required dir="rtl" value={yearForm.name_ar} onChange={(e) => setYearForm({ ...yearForm, name_ar: e.target.value })} placeholder="اسم العام الدراسي (عربي)" className="rounded-lg border px-3 py-2" />
            <input required type="date" value={yearForm.start_date} onChange={(e) => setYearForm({ ...yearForm, start_date: e.target.value })} className="rounded-lg border px-3 py-2" />
            <input required type="date" value={yearForm.end_date} onChange={(e) => setYearForm({ ...yearForm, end_date: e.target.value })} className="rounded-lg border px-3 py-2" />
          </div>
        )}
      </CrudModal>

      <ConfirmDeleteModal open={Boolean(deleting)} isAr={isAr} itemLabel={deleting?.label || ""} busy={busy} onCancel={() => setDeleting(null)} onConfirm={confirmDelete} />
    </div>
  );
}

// ------------------------------------------------------------------
// 3. Live Attendance, Timetable & Gradebook Panels (Full CRUD)
// ------------------------------------------------------------------
export function LiveAttendancePanel() {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const isHigherEd = terms.type === "COLLEGE_UNIVERSITY" || terms.type === "TRAINING_INSTITUTE";
  const [dateVal, setDateVal] = useState(new Date().toISOString().slice(0, 10));
  const [rows, setRows] = useState<Array<Record<string, unknown>>>([]);
  const [behavior, setBehavior] = useState<Array<Record<string, unknown>>>([]);
  const [students, setStudents] = useState<Array<Record<string, unknown>>>([]);
  const [sections, setSections] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  const [attModal, setAttModal] = useState(false);
  const [attForm, setAttForm] = useState({ section_id: "", student_id: "", status: "PRESENT" });
  const [behModal, setBehModal] = useState(false);
  const [behForm, setBehForm] = useState({ student_id: "", log_type: "MERIT", severity: "LOW", description_en: "" });
  const [deleting, setDeleting] = useState<{ url: string; label: string } | null>(null);

  const load = useCallback(async () => {
    setError(null);
    const [a, b, stu, sec] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>(`/api/v1/attendance/daily?attendance_date=${dateVal}`, { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/behavior/logs", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>("/api/v1/sis/students", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/sections", { locale }).catch(() => []),
    ]);
    setRows(Array.isArray(a) ? a : []);
    setBehavior(Array.isArray(b) ? b : []);
    const sList = Array.isArray(stu) ? stu : stu.items || [];
    const secList = Array.isArray(sec) ? sec : [];
    setStudents(sList);
    setSections(secList);
    if (sList[0]?.id) {
      setAttForm((f) => (f.student_id ? f : { ...f, student_id: String(sList[0].id) }));
      setBehForm((f) => (f.student_id ? f : { ...f, student_id: String(sList[0].id) }));
    }
    if (secList[0]?.id) setAttForm((f) => (f.section_id ? f : { ...f, section_id: String(secList[0].id) }));
  }, [dateVal, locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function saveAttendance() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/attendance/bulk", {
        method: "POST",
        locale,
        body: JSON.stringify({
          section_id: attForm.section_id,
          attendance_date: dateVal,
          entries: [{ student_id: attForm.student_id, status: attForm.status }],
        }),
      });
      setAttModal(false);
      setNotice(isAr ? "تم تسجيل الحضور." : "Attendance recorded.");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to record attendance.");
    } finally {
      setBusy(false);
    }
  }

  async function cycleStatus(r: Record<string, unknown>) {
    const order = ["PRESENT", "LATE", "ABSENT", "EXCUSED"];
    const next = order[(order.indexOf(String(r.status || "PRESENT")) + 1) % order.length];
    try {
      await clientApiFetch(`/api/v1/attendance/${String(r.id)}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ status: next }),
      });
      setNotice(`Status → ${next}`);
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update status.");
    }
  }

  async function saveBehavior() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/behavior/logs", {
        method: "POST",
        locale,
        body: JSON.stringify(behForm),
      });
      setBehModal(false);
      setNotice(isAr ? `تم تسجيل ${terms.behaviorLogLabel}.` : `${terms.behaviorLogLabel} saved.`);
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save behavior log.");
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
      setNotice(isAr ? "تم الحذف." : "Deleted.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <CrudToolbar
        isAr={isAr}
        title={
          isHigherEd
            ? isAr
              ? "الحضور والغياب والانضباط الأكاديمي"
              : "Attendance & Academic Conduct"
            : isAr
              ? "الحضور والغياب والسلوك"
              : "Attendance & Behavior"
        }
        totalCount={rows.length}
        addLabelAr="تسجيل حضور"
        addLabelEn="Record Attendance"
        onAdd={() => {
          setModalErr(null);
          setAttModal(true);
        }}
        onRefresh={load}
        bulkModuleKey="attendance"
        onBulkComplete={load}
        onQuickPdfPack={() =>
          void downloadBulkBinary("/api/v1/documents/batch/print-attendance-sheet", {
            locale,
            body: { section_id: attForm.section_id || undefined, attendance_date: dateVal, output_format: "pdf", locale },
            fallbackFilename: `attendance_${dateVal}.pdf`,
          })
            .then(({ filename }) => setNotice(isAr ? `تم تحميل كشف الحضور: ${filename}` : `Downloaded: ${filename}`))
            .catch((err) => setError(err instanceof Error ? err.message : "Attendance sheet failed"))
        }
        quickPdfLabelAr="كشف الحضور PDF"
        quickPdfLabelEn="Attendance Sheet PDF"
        extraActions={
          <div className="flex items-center gap-2">
            <input type="date" value={dateVal} onChange={(e) => setDateVal(e.target.value)} className="rounded-xl border bg-white px-3 py-1.5 text-xs" />
            <button
              type="button"
              onClick={() =>
                void downloadBulkBinary("/api/v1/documents/batch/print-attendance-sheet", {
                  locale,
                  body: { section_id: attForm.section_id || undefined, attendance_date: dateVal, output_format: "xlsx", locale },
                  fallbackFilename: `attendance_${dateVal}.xlsx`,
                })
                  .then(({ filename }) => setNotice(isAr ? `تم التصدير: ${filename}` : `Exported: ${filename}`))
                  .catch((err) => setError(err instanceof Error ? err.message : "Attendance export failed"))
              }
              className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-bold text-emerald-700"
            >
              {isAr ? "كشف الحضور XLSX" : "Sheet XLSX"}
            </button>
            <button type="button" onClick={() => { setModalErr(null); setBehModal(true); }} className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-bold text-indigo-700">
              {`+ ${terms.behaviorLogLabel}`}
            </button>
          </div>
        }
      />

      {rows.length === 0 ? (
        <CrudEmptyState isAr={isAr} titleAr="لا توجد سجلات حضور لهذا التاريخ" titleEn="No attendance records for this date" ctaLabelAr="تسجيل حضور" ctaLabelEn="Record Attendance" onAdd={() => setAttModal(true)} />
      ) : (
        <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
          <table className="w-full text-start text-xs">
            <thead className="border-b bg-slate-50 dark:bg-slate-800">
              <tr>
                <th className="px-4 py-2.5">{isAr ? "الطالب" : "Student"}</th>
                <th className="px-4 py-2.5">{isAr ? "التاريخ" : "Date"}</th>
                <th className="px-4 py-2.5">{isAr ? "الحالة" : "Status"}</th>
                <th className="px-4 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y dark:divide-white/5">
              {rows.map((r) => (
                <tr key={String(r.id)}>
                  <td className="px-4 py-2 font-semibold">{String(isAr ? r.full_name_ar : r.full_name_en)}</td>
                  <td className="px-4 py-2 font-mono">{String(r.attendance_date)}</td>
                  <td className="px-4 py-2 font-bold">{String(r.status)}</td>
                  <td className="px-4 py-2 flex gap-2">
                    <button type="button" onClick={() => cycleStatus(r)} className="rounded border px-2 py-0.5 font-semibold">{isAr ? "تغيير الحالة" : "Cycle Status"}</button>
                    <button type="button" onClick={() => setDeleting({ url: `/api/v1/attendance/${String(r.id)}`, label: String(isAr ? r.full_name_ar : r.full_name_en) })} className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700">{isAr ? "حذف" : "Delete"}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="rounded-xl border bg-white p-4 text-xs dark:border-white/10 dark:bg-slate-900">
        <div className="font-bold">
          {isHigherEd
            ? isAr
              ? `سجل الانضباط والتفوق الأكاديمي (${behavior.length})`
              : `Academic Conduct & Advising Notes (${behavior.length})`
            : isAr
              ? `سجل السلوك والمخالفات (${behavior.length})`
              : `Behavior Logs (${behavior.length})`}
        </div>
        {behavior.length === 0 ? (
          <div className="mt-2 text-slate-400">
            {isHigherEd
              ? isAr
                ? "لا توجد ملاحظات انضباطية أو أكاديمية مسجلة."
                : "No academic conduct or advising notes recorded."
              : isAr
                ? "لا توجد ملاحظات سلوكية."
                : "No behavior logs recorded."}
          </div>
        ) : (
          <div className="mt-2 space-y-1.5">
            {behavior.map((b) => (
              <div key={String(b.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                <span><strong>{String(isAr ? b.full_name_ar : b.full_name_en)}</strong> — {String(b.log_type)} ({String(b.severity)})</span>
                <button type="button" onClick={() => setDeleting({ url: `/api/v1/behavior/logs/${String(b.id)}`, label: String(b.log_type) })} className="text-rose-600 hover:underline">{isAr ? "حذف" : "Delete"}</button>
              </div>
            ))}
          </div>
        )}
      </div>

      <CrudModal open={attModal} isAr={isAr} title={isAr ? "تسجيل حضور طالب" : "Record Student Attendance"} onClose={() => setAttModal(false)} onSubmit={saveAttendance} busy={busy} error={modalErr}>
        <div className="space-y-3 text-xs">
          <select required value={attForm.section_id} onChange={(e) => setAttForm({ ...attForm, section_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
            <option value="">{isAr ? `اختر ${terms.sectionSingular}...` : `Select ${terms.sectionSingular}...`}</option>
            {sections.map((s) => <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.name_ar : s.name_en)}</option>)}
          </select>
          <select required value={attForm.student_id} onChange={(e) => setAttForm({ ...attForm, student_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
            <option value="">{isAr ? "اختر الطالب..." : "Select Student..."}</option>
            {students.map((s) => <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.full_name_ar : s.full_name_en)}</option>)}
          </select>
          <select value={attForm.status} onChange={(e) => setAttForm({ ...attForm, status: e.target.value })} className="w-full rounded-lg border px-3 py-2">
            <option value="PRESENT">PRESENT</option>
            <option value="LATE">LATE</option>
            <option value="ABSENT">ABSENT</option>
            <option value="EXCUSED">EXCUSED</option>
          </select>
        </div>
      </CrudModal>

      <CrudModal open={behModal} isAr={isAr} title={isAr ? `إضافة ${terms.behaviorLogLabel}` : `Add ${terms.behaviorLogLabel}`} onClose={() => setBehModal(false)} onSubmit={saveBehavior} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select required value={behForm.student_id} onChange={(e) => setBehForm({ ...behForm, student_id: e.target.value })} className="rounded-lg border px-3 py-2 sm:col-span-2">
            <option value="">{isAr ? "اختر الطالب..." : "Select Student..."}</option>
            {students.map((s) => <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.full_name_ar : s.full_name_en)}</option>)}
          </select>
          <select value={behForm.log_type} onChange={(e) => setBehForm({ ...behForm, log_type: e.target.value })} className="rounded-lg border px-3 py-2">
            <option value="MERIT">MERIT</option>
            <option value="DISCIPLINE">DISCIPLINE</option>
            <option value="WARNING">WARNING</option>
          </select>
          <select value={behForm.severity} onChange={(e) => setBehForm({ ...behForm, severity: e.target.value })} className="rounded-lg border px-3 py-2">
            <option value="LOW">LOW</option>
            <option value="MEDIUM">MEDIUM</option>
            <option value="HIGH">HIGH</option>
          </select>
          <textarea required rows={2} value={behForm.description_en} onChange={(e) => setBehForm({ ...behForm, description_en: e.target.value })} placeholder="Description" className="rounded-lg border px-3 py-2 sm:col-span-2" />
        </div>
      </CrudModal>

      <ConfirmDeleteModal open={Boolean(deleting)} isAr={isAr} itemLabel={deleting?.label || ""} busy={busy} onCancel={() => setDeleting(null)} onConfirm={confirmDelete} />
    </div>
  );
}

export function LiveTimetablePanel({ campusId, yearId }: GenericModuleProps) {
  return <TimetableStudioPanel campusId={campusId} yearId={yearId} />;
}

export function LiveGradebookPanel() {
  const { locale, isAr } = useLocale();
  const [exams, setExams] = useState<Array<Record<string, unknown>>>([]);
  const [terms, setTerms] = useState<Array<Record<string, unknown>>>([]);
  const [programs, setPrograms] = useState<Array<Record<string, unknown>>>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Record<string, unknown> | null>(null);
  const [deleting, setDeleting] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [form, setForm] = useState({ academic_term_id: "", program_grade_id: "", subject_id: "", title_en: "", title_ar: "", max_marks: 100, weight_percent: 50, exam_date: "" });

  const load = useCallback(async () => {
    setError(null);
    const [ex, t, p, s] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/exams", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/terms", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
    ]);
    setExams(Array.isArray(ex) ? ex : []);
    const tList = Array.isArray(t) ? t : [];
    const pList = Array.isArray(p) ? p : [];
    const sList = Array.isArray(s) ? s : [];
    setTerms(tList);
    setPrograms(pList);
    setSubjects(sList);
    setForm((f) => ({
      ...f,
      academic_term_id: f.academic_term_id || String(tList[0]?.id || ""),
      program_grade_id: f.program_grade_id || String(pList[0]?.id || ""),
      subject_id: f.subject_id || String(sList[0]?.id || ""),
    }));
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return exams.filter((e) => !q || String(e.title_en || "").toLowerCase().includes(q) || String(e.title_ar || "").toLowerCase().includes(q));
  }, [exams, search]);

  async function saveExam() {
    setBusy(true);
    setModalErr(null);
    try {
      if (editing) {
        await clientApiFetch(`/api/v1/academics/exams/${String(editing.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({ title_en: form.title_en.trim(), title_ar: form.title_ar.trim(), max_marks: Number(form.max_marks), weight_percent: Number(form.weight_percent), exam_date: form.exam_date || null }),
        });
        setNotice(isAr ? "تم تحديث الاختبار." : "Exam updated.");
      } else {
        await clientApiFetch("/api/v1/academics/exams", {
          method: "POST",
          locale,
          body: JSON.stringify({ ...form, max_marks: Number(form.max_marks), weight_percent: Number(form.weight_percent), exam_date: form.exam_date || null }),
        });
        setNotice(isAr ? "تم إنشاء الاختبار في سجل الدرجات." : "Exam created.");
      }
      setModalOpen(false);
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save exam.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/academics/exams/${String(deleting.id)}`, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم حذف الاختبار." : "Exam deleted.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete exam.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <CrudToolbar
        isAr={isAr}
        title={isAr ? "سجل الاختبارات والدرجات" : "Gradebook & Exams"}
        totalCount={filtered.length}
        search={search}
        onSearchChange={setSearch}
        addLabelAr="إنشاء اختبار"
        addLabelEn="Create Exam"
        onAdd={() => { setEditing(null); setModalErr(null); setModalOpen(true); }}
        onRefresh={load}
        bulkModuleKey="gradebook_marks"
        onBulkComplete={load}
        onQuickPdfPack={() =>
          void downloadBulkBinary("/api/v1/documents/batch/print-report-cards", {
            locale,
            body: { output_format: "merged_pdf", locale },
            fallbackFilename: "report_cards_pack.pdf",
          })
            .then(({ filename }) => setNotice(isAr ? `تم تحميل حزمة الشهادات: ${filename}` : `Downloaded: ${filename}`))
            .catch((err) => setError(err instanceof Error ? err.message : "Report cards batch failed"))
        }
        quickPdfLabelAr="حزمة الشهادات PDF"
        quickPdfLabelEn="Report Cards Pack PDF"
      />
      {filtered.length === 0 ? (
        <CrudEmptyState isAr={isAr} titleAr="لا توجد اختبارات مسجلة بعد" titleEn="No gradebook exams created yet" ctaLabelAr="إنشاء أول اختبار" ctaLabelEn="Create First Exam" onAdd={() => { setEditing(null); setModalOpen(true); }} />
      ) : (
        <div className="grid gap-3 md:grid-cols-2 text-xs">
          {filtered.map((ex) => (
            <div key={String(ex.id)} className="flex items-center justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div>
                <div className="font-bold">{String(isAr ? ex.title_ar : ex.title_en)}</div>
                <div className="mt-1 text-slate-500">Max: {String(ex.max_marks)} · Weight: {String(ex.weight_percent)}% · {String(ex.exam_date || "—")}</div>
              </div>
              <div className="flex gap-1.5">
                <button type="button" onClick={() => { setEditing(ex); setForm((f) => ({ ...f, title_en: String(ex.title_en || ""), title_ar: String(ex.title_ar || ""), max_marks: Number(ex.max_marks) || 100, weight_percent: Number(ex.weight_percent) || 50, exam_date: String(ex.exam_date || "").slice(0, 10) })); setModalOpen(true); }} className="rounded border px-2 py-1 font-semibold">{isAr ? "تعديل" : "Edit"}</button>
                <button type="button" onClick={() => setDeleting(ex)} className="rounded border border-rose-200 px-2 py-1 font-semibold text-rose-700">{isAr ? "حذف" : "Delete"}</button>
              </div>
            </div>
          ))}
        </div>
      )}

      <CrudModal open={modalOpen} isAr={isAr} title={editing ? (isAr ? "تعديل الاختبار" : "Edit Exam") : isAr ? "إنشاء اختبار جديد" : "Create Exam"} onClose={() => setModalOpen(false)} onSubmit={saveExam} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          {!editing && (
            <>
              <select required value={form.academic_term_id} onChange={(e) => setForm({ ...form, academic_term_id: e.target.value })} className="rounded-lg border px-3 py-2">
                <option value="">{isAr ? "الفصل الدراسي..." : "Academic Term..."}</option>
                {terms.map((t) => <option key={String(t.id)} value={String(t.id)}>{String(isAr ? t.name_ar : t.name_en)}</option>)}
              </select>
              <select required value={form.program_grade_id} onChange={(e) => setForm({ ...form, program_grade_id: e.target.value })} className="rounded-lg border px-3 py-2">
                <option value="">{isAr ? "الصف..." : "Grade..."}</option>
                {programs.map((p) => <option key={String(p.id)} value={String(p.id)}>{String(isAr ? p.name_ar : p.name_en)}</option>)}
              </select>
              <select required value={form.subject_id} onChange={(e) => setForm({ ...form, subject_id: e.target.value })} className="rounded-lg border px-3 py-2 sm:col-span-2">
                <option value="">{isAr ? "المادة..." : "Subject..."}</option>
                {subjects.map((s) => <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.name_ar : s.name_en)}</option>)}
              </select>
            </>
          )}
          <input required value={form.title_en} onChange={(e) => setForm({ ...form, title_en: e.target.value })} placeholder="Exam Title (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={form.title_ar} onChange={(e) => setForm({ ...form, title_ar: e.target.value })} placeholder="عنوان الاختبار (عربي)" className="rounded-lg border px-3 py-2" />
          <input type="number" min={1} value={form.max_marks} onChange={(e) => setForm({ ...form, max_marks: Number(e.target.value) })} placeholder="Max Marks" className="rounded-lg border px-3 py-2" />
          <input type="number" min={0} max={100} value={form.weight_percent} onChange={(e) => setForm({ ...form, weight_percent: Number(e.target.value) })} placeholder="Weight %" className="rounded-lg border px-3 py-2" />
          <input type="date" value={form.exam_date} onChange={(e) => setForm({ ...form, exam_date: e.target.value })} className="rounded-lg border px-3 py-2 sm:col-span-2" />
        </div>
      </CrudModal>

      <ConfirmDeleteModal open={Boolean(deleting)} isAr={isAr} itemLabel={deleting ? String(isAr ? deleting.title_ar : deleting.title_en) : ""} busy={busy} onCancel={() => setDeleting(null)} onConfirm={confirmDelete} />
    </div>
  );
}

// ------------------------------------------------------------------
// 4. Live Curricula, Remote Exams, LMS & Approvals Panels (Full CRUD)
// ------------------------------------------------------------------
export function LiveCurriculaPanel() {
  return <CurriculumStudioPanel />;
}

export function LiveRemoteExamsPanel() {
  const { locale, isAr } = useLocale();
  const [sessions, setSessions] = useState<Array<Record<string, unknown>>>([]);
  const [policies, setPolicies] = useState<Array<Record<string, unknown>>>([]);
  const [submissions, setSubmissions] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [deleting, setDeleting] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [form, setForm] = useState({ exam_code: "", grade_code: "G10", title_en: "", title_ar: "", window_start_at: "", window_end_at: "", duration_minutes: 60 });

  const load = useCallback(async () => {
    setError(null);
    const [p, s, sub] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/remote-exams/policies", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/remote-exams/sessions", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/remote-exams/submissions", { locale }).catch(() => []),
    ]);
    setPolicies(Array.isArray(p) ? p : []);
    setSessions(Array.isArray(s) ? s : []);
    setSubmissions(Array.isArray(sub) ? sub : []);
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function saveSession() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/remote-exams/sessions", {
        method: "POST",
        locale,
        body: JSON.stringify({
          ...form,
          exam_code: form.exam_code.trim().toUpperCase(),
          window_start_at: new Date(form.window_start_at).toISOString(),
          window_end_at: new Date(form.window_end_at).toISOString(),
          duration_minutes: Number(form.duration_minutes),
        }),
      });
      setModalOpen(false);
      setNotice(isAr ? "تمت جدولة الاختبار عن بُعد." : "Remote exam session created.");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create session.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/remote-exams/sessions/${String(deleting.id)}`, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم حذف الجلسة." : "Session deleted.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4 text-xs">
      <Banner notice={notice} error={error} />
      <CrudToolbar isAr={isAr} title={isAr ? "الاختبارات عن بُعد والمراقبة" : "Online Exams & Proctoring"} totalCount={sessions.length} addLabelAr="جدولة اختبار عن بُعد" addLabelEn="Schedule Remote Exam" onAdd={() => { setModalErr(null); setModalOpen(true); }} onRefresh={load} />
      <div className="grid gap-4 md:grid-cols-3">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `جلسات الاختبار (${sessions.length})` : `Exam Sessions (${sessions.length})`}</div>
          {sessions.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد جلسات مجدولة." : "No sessions scheduled."}</p> : (
            <ul className="mt-2 space-y-1.5">
              {sessions.map((s) => (
                <li key={String(s.id)} className="flex items-center justify-between rounded border p-2 dark:border-white/10">
                  <span><strong>{String(s.exam_code)}</strong> — {String(isAr ? s.title_ar : s.title_en)}</span>
                  <button type="button" onClick={() => setDeleting(s)} className="text-rose-600 hover:underline">{isAr ? "حذف" : "Delete"}</button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `سياسات المراقبة (${policies.length})` : `Proctoring Policies (${policies.length})`}</div>
          {policies.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد سياسات مخصصة." : "No custom policies."}</p> : (
            <ul className="mt-2 space-y-1">{policies.map((p, i) => <li key={i} className="rounded border p-2 font-mono dark:border-white/10">{String(p.grade_code)} · {String(p.proctor_tier)}</li>)}</ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `التسليمات (${submissions.length})` : `Submissions (${submissions.length})`}</div>
          {submissions.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد تسليمات بعد." : "No submissions yet."}</p> : (
            <ul className="mt-2 space-y-1">{submissions.map((sub) => <li key={String(sub.id)} className="rounded border p-2 dark:border-white/10">{String(sub.exam_code)} · {String(sub.status)}</li>)}</ul>
          )}
        </div>
      </div>

      <CrudModal open={modalOpen} isAr={isAr} title={isAr ? "جدولة جلسة اختبار عن بُعد" : "Schedule Remote Exam Session"} onClose={() => setModalOpen(false)} onSubmit={saveSession} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required value={form.exam_code} onChange={(e) => setForm({ ...form, exam_code: e.target.value.toUpperCase() })} placeholder="EXM-2026-01" className="rounded-lg border px-3 py-2 font-mono" />
          <input required value={form.grade_code} onChange={(e) => setForm({ ...form, grade_code: e.target.value.toUpperCase() })} placeholder="G10" className="rounded-lg border px-3 py-2 font-mono" />
          <input required value={form.title_en} onChange={(e) => setForm({ ...form, title_en: e.target.value })} placeholder="Exam Title (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={form.title_ar} onChange={(e) => setForm({ ...form, title_ar: e.target.value })} placeholder="عنوان الاختبار (عربي)" className="rounded-lg border px-3 py-2" />
          <input required type="datetime-local" value={form.window_start_at} onChange={(e) => setForm({ ...form, window_start_at: e.target.value })} className="rounded-lg border px-3 py-2" />
          <input required type="datetime-local" value={form.window_end_at} onChange={(e) => setForm({ ...form, window_end_at: e.target.value })} className="rounded-lg border px-3 py-2" />
          <input type="number" min={5} value={form.duration_minutes} onChange={(e) => setForm({ ...form, duration_minutes: Number(e.target.value) })} placeholder="Duration (mins)" className="rounded-lg border px-3 py-2" />
        </div>
      </CrudModal>

      <ConfirmDeleteModal open={Boolean(deleting)} isAr={isAr} itemLabel={deleting ? String(deleting.exam_code) : ""} busy={busy} onCancel={() => setDeleting(null)} onConfirm={confirmDelete} />
    </div>
  );
}

export function LiveLmsPanel({ mode, campusId }: { mode: "studio" | "insights"; campusId?: string }) {
  const { locale, isAr } = useLocale();
  const [courses, setCourses] = useState<Array<Record<string, unknown>>>([]);
  const [liveSessions, setLiveSessions] = useState<Array<Record<string, unknown>>>([]);
  const [programs, setPrograms] = useState<Array<Record<string, unknown>>>([]);
  const [subjects, setSubjects] = useState<Array<Record<string, unknown>>>([]);
  const [terms, setTerms] = useState<Array<Record<string, unknown>>>([]);
  const [insights, setInsights] = useState<Record<string, number> | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [courseModal, setCourseModal] = useState(false);
  const [editingCourse, setEditingCourse] = useState<Record<string, unknown> | null>(null);
  const [deleting, setDeleting] = useState<{ url: string; label: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [form, setForm] = useState({ code: "", title_en: "", title_ar: "", program_grade_id: "", subject_id: "", academic_term_id: "", is_published: true });

  const load = useCallback(async () => {
    setError(null);
    if (mode === "insights") {
      clientApiFetch<Record<string, number>>("/api/v1/lms/insights", { locale })
        .then(setInsights)
        .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load LMS insights."));
      return;
    }
    const [c, ls, p, s, t] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/lms/courses", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/lms/live-sessions", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/programs", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/subjects", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>>>("/api/v1/academics/terms", { locale }).catch(() => []),
    ]);
    setCourses(Array.isArray(c) ? c : []);
    setLiveSessions(Array.isArray(ls) ? ls : []);
    const pL = Array.isArray(p) ? p : [];
    const sL = Array.isArray(s) ? s : [];
    const tL = Array.isArray(t) ? t : [];
    setPrograms(pL);
    setSubjects(sL);
    setTerms(tL);
    setForm((f) => ({
      ...f,
      program_grade_id: f.program_grade_id || String(pL[0]?.id || ""),
      subject_id: f.subject_id || String(sL[0]?.id || ""),
      academic_term_id: f.academic_term_id || String(tL[0]?.id || ""),
    }));
  }, [mode, locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function saveCourse() {
    setBusy(true);
    setModalErr(null);
    try {
      if (editingCourse) {
        await clientApiFetch(`/api/v1/lms/courses/${String(editingCourse.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({ title_en: form.title_en.trim(), title_ar: form.title_ar.trim(), is_published: form.is_published }),
        });
        setNotice(isAr ? "تم تحديث المقرر الإلكتروني." : "LMS course updated.");
      } else {
        await clientApiFetch("/api/v1/lms/courses", {
          method: "POST",
          locale,
          body: JSON.stringify({ campus_id: campusId || undefined, ...form, code: form.code.trim().toUpperCase() }),
        });
        setNotice(isAr ? "تم إنشاء المقرر الإلكتروني." : "LMS course created.");
      }
      setCourseModal(false);
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save course.");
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
      setNotice(isAr ? "تم الحذف." : "Deleted.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  if (mode === "insights") {
    return (
      <div className="space-y-4">
        <Banner notice={null} error={error} />
        <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
          {[
            { k: "total_courses", en: "Total Courses", ar: "إجمالي المقررات" },
            { k: "published_courses", en: "Published", ar: "المنشورة" },
            { k: "total_lessons", en: "Lessons", ar: "الدروس" },
            { k: "completion_rate_pct", en: "Completion %", ar: "نسبة الإنجاز %" },
            { k: "live_sessions_count", en: "Live Classes", ar: "فصول مباشرة" },
            { k: "submissions_count", en: "Submissions", ar: "الواجبات المسلّمة" },
          ].map((m) => (
            <div key={m.k} className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="text-xs text-slate-500">{isAr ? m.ar : m.en}</div>
              <div className="mt-1 text-2xl font-extrabold tabular-nums">{insights?.[m.k] ?? 0}</div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <CrudToolbar isAr={isAr} title={isAr ? "المقررات والفصول الإلكترونية (LMS)" : "E-Learning / LMS Courses"} totalCount={courses.length} addLabelAr="إنشاء مقرر" addLabelEn="Create Course" onAdd={() => { setEditingCourse(null); setModalErr(null); setCourseModal(true); }} onRefresh={load} />
      <div className="grid gap-4 md:grid-cols-2 text-xs">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `المقررات الإلكترونية (${courses.length})` : `Courses (${courses.length})`}</div>
          {courses.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد مقررات بعد." : "No LMS courses yet."}</p> : (
            <ul className="mt-2 space-y-1.5">
              {courses.map((c) => (
                <li key={String(c.id)} className="flex items-center justify-between rounded border p-2.5 dark:border-white/10">
                  <span><strong className="font-mono">{String(c.code)}</strong> — {String(isAr ? c.title_ar : c.title_en)}</span>
                  <div className="flex gap-1.5">
                    <button type="button" onClick={() => { setEditingCourse(c); setForm((f) => ({ ...f, code: String(c.code || ""), title_en: String(c.title_en || ""), title_ar: String(c.title_ar || ""), is_published: Boolean(c.is_published) })); setCourseModal(true); }} className="rounded border px-2 py-0.5 font-semibold">{isAr ? "تعديل" : "Edit"}</button>
                    <button type="button" onClick={() => setDeleting({ url: `/api/v1/lms/courses/${String(c.id)}`, label: String(c.code) })} className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700">{isAr ? "حذف" : "Delete"}</button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="font-bold">{isAr ? `الفصول المباشرة (${liveSessions.length})` : `Live Sessions (${liveSessions.length})`}</div>
          {liveSessions.length === 0 ? <p className="mt-2 text-slate-400">{isAr ? "لا توجد فصول مباشرة مجدولة." : "No live sessions scheduled."}</p> : (
            <ul className="mt-2 space-y-1.5">
              {liveSessions.map((s) => (
                <li key={String(s.id)} className="flex items-center justify-between rounded border p-2.5 dark:border-white/10">
                  <span>{String(isAr ? s.title_ar : s.title_en)} · {String(s.provider)}</span>
                  <button type="button" onClick={() => setDeleting({ url: `/api/v1/lms/live-sessions/${String(s.id)}`, label: String(isAr ? s.title_ar : s.title_en) })} className="text-rose-600 hover:underline">{isAr ? "حذف" : "Delete"}</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <CrudModal open={courseModal} isAr={isAr} title={editingCourse ? (isAr ? "تعديل المقرر" : "Edit LMS Course") : isAr ? "إنشاء مقرر إلكتروني" : "Create LMS Course"} onClose={() => setCourseModal(false)} onSubmit={saveCourse} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required disabled={Boolean(editingCourse)} value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase() })} placeholder="MATH-7" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <label className="flex items-center gap-2"><input type="checkbox" checked={form.is_published} onChange={(e) => setForm({ ...form, is_published: e.target.checked })} /><span>{isAr ? "منشور" : "Published"}</span></label>
          <input required value={form.title_en} onChange={(e) => setForm({ ...form, title_en: e.target.value })} placeholder="Course Title (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={form.title_ar} onChange={(e) => setForm({ ...form, title_ar: e.target.value })} placeholder="عنوان المقرر (عربي)" className="rounded-lg border px-3 py-2" />
          {!editingCourse && (
            <>
              <select required value={form.program_grade_id} onChange={(e) => setForm({ ...form, program_grade_id: e.target.value })} className="rounded-lg border px-3 py-2">
                <option value="">{isAr ? "الصف..." : "Grade..."}</option>
                {programs.map((p) => <option key={String(p.id)} value={String(p.id)}>{String(isAr ? p.name_ar : p.name_en)}</option>)}
              </select>
              <select required value={form.subject_id} onChange={(e) => setForm({ ...form, subject_id: e.target.value })} className="rounded-lg border px-3 py-2">
                <option value="">{isAr ? "المادة..." : "Subject..."}</option>
                {subjects.map((s) => <option key={String(s.id)} value={String(s.id)}>{String(isAr ? s.name_ar : s.name_en)}</option>)}
              </select>
              <select required value={form.academic_term_id} onChange={(e) => setForm({ ...form, academic_term_id: e.target.value })} className="rounded-lg border px-3 py-2 sm:col-span-2">
                <option value="">{isAr ? "الفصل الدراسي..." : "Academic Term..."}</option>
                {terms.map((t) => <option key={String(t.id)} value={String(t.id)}>{String(isAr ? t.name_ar : t.name_en)}</option>)}
              </select>
            </>
          )}
        </div>
      </CrudModal>

      <ConfirmDeleteModal open={Boolean(deleting)} isAr={isAr} itemLabel={deleting?.label || ""} busy={busy} onCancel={() => setDeleting(null)} onConfirm={confirmDelete} />
    </div>
  );
}

export function LiveApprovalsPanel({ mode, onApprovalsChanged }: { mode: "inbox" | "workflows"; onApprovalsChanged?: () => void }) {
  const { locale, isAr } = useLocale();
  const [instances, setInstances] = useState<Array<Record<string, unknown>>>([]);
  const [workflows, setWorkflows] = useState<Array<Record<string, unknown>>>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [wfModal, setWfModal] = useState(false);
  const [wfForm, setWfForm] = useState({ code: "", name_en: "", name_ar: "", entity_type: "DISCOUNT_GRANT" });
  const [deleting, setDeleting] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    const [inst, wf] = await Promise.all([
      clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>("/api/v1/approvals/instances", { locale }).catch(() => []),
      clientApiFetch<Array<Record<string, unknown>> | { items?: Array<Record<string, unknown>> }>("/api/v1/approvals/workflows", { locale }).catch(() => []),
    ]);
    setInstances(Array.isArray(inst) ? inst : inst.items || []);
    setWorkflows(Array.isArray(wf) ? wf : wf.items || []);
  }, [locale]);

  useEffect(() => {
    load();
  }, [load]);

  async function decide(id: string, action: "approve" | "reject" | "request-changes") {
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/approvals/instances/${id}/${action}`, { method: "POST", locale, body: JSON.stringify({ comment: `Action: ${action}` }) });
      setNotice(isAr ? "تم تنفيذ قرار الاعتماد." : `Approval ${action} recorded.`);
      await load();
      onApprovalsChanged?.();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : `Failed to ${action}.`);
    }
  }

  async function saveWorkflow() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/approvals/workflows", {
        method: "POST",
        locale,
        body: JSON.stringify({ ...wfForm, code: wfForm.code.trim().toUpperCase() }),
      });
      setWfModal(false);
      setNotice(isAr ? "تم إنشاء مسار الاعتماد." : "Approval workflow created.");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create workflow.");
    } finally {
      setBusy(false);
    }
  }

  async function deleteWorkflow() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/approvals/workflows/${String(deleting.id)}`, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم تعطيل/حذف مسار الاعتماد." : "Workflow removed.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete workflow.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  if (mode === "workflows") {
    return (
      <div className="space-y-4">
        <Banner notice={notice} error={error} />
        <CrudToolbar isAr={isAr} title={isAr ? "مسارات الاعتماد والحدود" : "Approval Workflows & Thresholds"} totalCount={workflows.length} addLabelAr="إضافة مسار اعتماد" addLabelEn="Add Workflow" onAdd={() => { setModalErr(null); setWfForm({ code: "", name_en: "", name_ar: "", entity_type: "DISCOUNT_GRANT" }); setWfModal(true); }} onRefresh={load} />
        {workflows.length === 0 ? (
          <CrudEmptyState isAr={isAr} titleAr="لا توجد مسارات اعتماد مخصصة" titleEn="No approval workflows configured" ctaLabelAr="إنشاء أول مسار" ctaLabelEn="Create First Workflow" onAdd={() => setWfModal(true)} />
        ) : (
          <div className="grid gap-3 md:grid-cols-2 text-xs">
            {workflows.map((w) => (
              <div key={String(w.id)} className="flex items-center justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                <div>
                  <div className="font-bold">{String(isAr ? w.name_ar || w.code : w.name_en || w.code)}</div>
                  <div className="font-mono text-slate-500">{String(w.code || "")} · {String(w.entity_type || "")}</div>
                </div>
                <button type="button" onClick={() => setDeleting(w)} className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700">{isAr ? "حذف" : "Delete"}</button>
              </div>
            ))}
          </div>
        )}

        <CrudModal open={wfModal} isAr={isAr} title={isAr ? "إنشاء مسار اعتماد" : "Create Approval Workflow"} onClose={() => setWfModal(false)} onSubmit={saveWorkflow} busy={busy} error={modalErr}>
          <div className="grid gap-3 text-xs sm:grid-cols-2">
            <input required value={wfForm.code} onChange={(e) => setWfForm({ ...wfForm, code: e.target.value.toUpperCase() })} placeholder="WF_FEE_DISCOUNT" className="rounded-lg border px-3 py-2 font-mono" />
            <select value={wfForm.entity_type} onChange={(e) => setWfForm({ ...wfForm, entity_type: e.target.value })} className="rounded-lg border px-3 py-2">
              <option value="DISCOUNT_GRANT">DISCOUNT_GRANT</option>
              <option value="INVOICE_VOID">INVOICE_VOID</option>
              <option value="PAYROLL_RUN">PAYROLL_RUN</option>
              <option value="STAFF_LEAVE">STAFF_LEAVE</option>
              <option value="CURRICULUM_PUBLISH">CURRICULUM_PUBLISH</option>
            </select>
            <input required value={wfForm.name_en} onChange={(e) => setWfForm({ ...wfForm, name_en: e.target.value })} placeholder="Workflow Name (EN)" className="rounded-lg border px-3 py-2" />
            <input required dir="rtl" value={wfForm.name_ar} onChange={(e) => setWfForm({ ...wfForm, name_ar: e.target.value })} placeholder="اسم المسار (عربي)" className="rounded-lg border px-3 py-2" />
          </div>
        </CrudModal>

        <ConfirmDeleteModal open={Boolean(deleting)} isAr={isAr} itemLabel={deleting ? String(deleting.code || deleting.name_en) : ""} busy={busy} onCancel={() => setDeleting(null)} onConfirm={deleteWorkflow} />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <CrudToolbar isAr={isAr} title={isAr ? "صندوق الاعتمادات التنفيذية" : "Executive Approvals Inbox"} totalCount={instances.length} onRefresh={load} />
      {instances.length === 0 ? (
        <CrudEmptyState isAr={isAr} titleAr="صندوق الاعتمادات فارغ" titleEn="Approval inbox is empty" descAr="لا توجد طلبات بانتظار الاعتماد التنفيذي حالياً." descEn="Zero pending approval requests." />
      ) : (
        <div className="space-y-3 text-xs">
          {instances.map((inst) => (
            <div key={String(inst.id)} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div>
                <div className="font-bold">{String(inst.entity_type)} · {String(inst.entity_id)}</div>
                <div className="text-slate-500">Status: <strong>{String(inst.status)}</strong> · Step: {String(inst.current_step_order ?? 1)}</div>
              </div>
              {String(inst.status) === "PENDING" && (
                <div className="flex gap-2">
                  <button type="button" onClick={() => decide(String(inst.id), "approve")} className="rounded-lg bg-emerald-600 px-3 py-1.5 font-bold text-white">{isAr ? "اعتماد" : "Approve"}</button>
                  <button type="button" onClick={() => decide(String(inst.id), "request-changes")} className="rounded-lg bg-amber-500 px-3 py-1.5 font-bold text-white">{isAr ? "طلب تعديل" : "Request Changes"}</button>
                  <button type="button" onClick={() => decide(String(inst.id), "reject")} className="rounded-lg bg-rose-600 px-3 py-1.5 font-bold text-white">{isAr ? "رفض" : "Reject"}</button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------
// 5. Live HR & Payroll Panel (Full 3-Tab CRUD: Staff, Leaves, Payroll Runs)
// ------------------------------------------------------------------
const UNIVERSITY_ACADEMIC_RANKS: Array<{ ar: string; en: string }> = [
  { ar: "أستاذ", en: "Professor" },
  { ar: "أستاذ مشارك", en: "Associate Professor" },
  { ar: "أستاذ مساعد", en: "Assistant Professor" },
  { ar: "محاضر", en: "Lecturer" },
  { ar: "معيد", en: "Teaching Assistant" },
  { ar: "إداري", en: "Administrative Staff" },
];

export function LiveHrPayrollPanel({ campusId }: GenericModuleProps) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(() => getInstitutionTerms(brand.institution_type, locale), [brand.institution_type, locale]);
  const isUniversity = terms.type === "COLLEGE_UNIVERSITY";
  const isInstitute = terms.type === "TRAINING_INSTITUTE";
  const defaultDesigEn = isUniversity ? "Assistant Professor" : isInstitute ? "Trainer" : "Teacher";
  const defaultDesigAr = isUniversity ? "أستاذ مساعد" : isInstitute ? "مدرب" : "معلم";
  const [subTab, setSubTab] = useState<"staff" | "staff_matrix" | "biometric_payroll" | "leaves" | "payroll">("staff");
  const [staff, setStaff] = useState<Array<Record<string, unknown>>>([]);
  const [leaves, setLeaves] = useState<Array<Record<string, unknown>>>([]);
  const [runs, setRuns] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [contractFilter, setContractFilter] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);

  // Staff Create / Edit-Amend Modal
  const [staffModal, setStaffModal] = useState(false);
  const [editingStaff, setEditingStaff] = useState<Record<string, unknown> | null>(null);
  const [availableRoles, setAvailableRoles] = useState<Array<{ code: string; name_ar: string; name_en: string; description_ar?: string; description_en?: string }>>([]);
  const [staffAvatarFile, setStaffAvatarFile] = useState<File | null>(null);
  const [staffAvatarPreview, setStaffAvatarPreview] = useState<string | null>(null);
  const [staffInviteShare, setStaffInviteShare] = useState<{
    name: string;
    reset_url: string;
    whatsapp_url: string;
    email_dispatched: boolean;
  } | null>(null);
  const initialStaffForm = useMemo(
    () => ({
      email: "",
      full_name_en: "",
      full_name_ar: "",
      phone: "",
      employee_code: "",
      designation_en: defaultDesigEn,
      designation_ar: defaultDesigAr,
      contract_type: "FULL_TIME",
      civil_service_grade: "",
      basic_salary: 600,
      bank_iban: "",
      max_weekly_periods: isUniversity ? 12 : 24,
      biometric_enroll_id: "",
      rfid_card_uid: "",
      shift_start_time: "08:00",
      shift_end_time: "14:00",
      grace_minutes: 15,
      working_days_per_month: 26,
      hourly_overtime_rate: 0,
      credit_hour_teaching_rate: 0,
      academic_rank: isUniversity ? "ASST_PROFESSOR" : "TEACHER",
      is_active: true,
      role_codes: ["TEACHER"] as string[],
      credential_mode: "invite_link" as "none" | "invite_link" | "temp_password",
      initial_password: "",
      must_change_password: true,
    }),
    [defaultDesigEn, defaultDesigAr, isUniversity],
  );
  const staffDraft = usePersistedFormDraft("hr_new_staff", initialStaffForm, {
    excludeKeys: ["initial_password"],
    enabled: !editingStaff,
    tenantSlug: brand.slug,
  });
  const staffForm = staffDraft.values;
  const setStaffForm = staffDraft.setValues;

  // Leave Create Modal
  const [leaveModal, setLeaveModal] = useState(false);
  const [leaveForm, setLeaveForm] = useState({ staff_id: "", leave_type: "ANNUAL", start_date: new Date().toISOString().slice(0, 10), end_date: new Date().toISOString().slice(0, 10), reason: "" });

  // Payroll Generate Modal
  const [payrollModal, setPayrollModal] = useState(false);
  const [payrollMonth, setPayrollMonth] = useState(`${new Date().toISOString().slice(0, 7)}-01`);

  const [deleting, setDeleting] = useState<{ url: string; label: string; actionType?: "delete" | "deactivate" } | null>(null);
  const [vaultStaff, setVaultStaff] = useState<Record<string, unknown> | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (campusId) qs.set("campus_id", campusId);
      if (showInactive) qs.set("include_inactive", "true");
      const [st, lv, pr, rl] = await Promise.all([
        clientApiFetch<Array<Record<string, unknown>>>(`/api/v1/hr/staff${qs.toString() ? `?${qs.toString()}` : ""}`, { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/hr/leaves", { locale }).catch(() => []),
        clientApiFetch<Array<Record<string, unknown>>>("/api/v1/hr/payroll/runs", { locale }).catch(() => []),
        clientApiFetch<Array<{ code: string; name_ar: string; name_en: string; description_ar?: string; description_en?: string }>>("/api/v1/users/roles", { locale }).catch(() => []),
      ]);
      const stList = Array.isArray(st) ? st : [];
      setStaff(stList);
      setLeaves(Array.isArray(lv) ? lv : []);
      setRuns(Array.isArray(pr) ? pr : []);
      setAvailableRoles(Array.isArray(rl) ? rl : []);
      if (stList[0]?.id) setLeaveForm((lf) => (lf.staff_id ? lf : { ...lf, staff_id: String(stList[0].id) }));
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load HR & Payroll data.");
    } finally {
      setLoading(false);
    }
  }, [campusId, showInactive, locale]);

  useEffect(() => {
    load();
  }, [load]);

  const filteredStaff = useMemo(() => {
    const q = search.trim().toLowerCase();
    return staff.filter((s) => {
      if (contractFilter && String(s.contract_type || "") !== contractFilter) return false;
      if (!q) return true;
      return (
        String(s.employee_code || "").toLowerCase().includes(q) ||
        String(s.full_name_en || "").toLowerCase().includes(q) ||
        String(s.full_name_ar || "").toLowerCase().includes(q) ||
        String(s.email || "").toLowerCase().includes(q) ||
        String(s.designation_en || "").toLowerCase().includes(q) ||
        String(s.designation_ar || "").toLowerCase().includes(q)
      );
    });
  }, [staff, search, contractFilter]);

  function openAddStaff() {
    setEditingStaff(null);
    setModalErr(null);
    setStaffAvatarFile(null);
    setStaffAvatarPreview(null);
    staffDraft.hydrateDraft(initialStaffForm);
    setStaffModal(true);
  }

  function openEditStaff(s: Record<string, unknown>) {
    setEditingStaff(s);
    setModalErr(null);
    setStaffAvatarFile(null);
    setStaffAvatarPreview(typeof s.avatar_url === "string" && s.avatar_url ? s.avatar_url : null);
    const existingRoles = Array.isArray(s.role_codes) && s.role_codes.length > 0 ? s.role_codes.map(String) : ["TEACHER"];
    setStaffForm({
      email: String(s.email || ""),
      full_name_en: String(s.full_name_en || ""),
      full_name_ar: String(s.full_name_ar || ""),
      phone: String(s.phone || ""),
      employee_code: String(s.employee_code || ""),
      designation_en: String(s.designation_en || ""),
      designation_ar: String(s.designation_ar || ""),
      contract_type: String(s.contract_type || "FULL_TIME"),
      civil_service_grade: String(s.civil_service_grade || ""),
      basic_salary: Number(s.basic_salary) || 0,
      bank_iban: String(s.bank_iban || ""),
      max_weekly_periods: Number(s.max_weekly_periods) || 24,
      biometric_enroll_id: String(s.biometric_enroll_id || ""),
      rfid_card_uid: String(s.rfid_card_uid || ""),
      shift_start_time: String(s.shift_start_time || "08:00").slice(0, 5),
      shift_end_time: String(s.shift_end_time || "14:00").slice(0, 5),
      grace_minutes: Number(s.grace_minutes ?? 15),
      working_days_per_month: Number(s.working_days_per_month || 26),
      hourly_overtime_rate: Number(s.hourly_overtime_rate || 0),
      credit_hour_teaching_rate: Number(s.credit_hour_teaching_rate || 0),
      academic_rank: String(s.academic_rank || ""),
      is_active: s.is_active !== false,
      role_codes: existingRoles,
      credential_mode: "none",
      initial_password: "",
      must_change_password: Boolean(s.must_change_password),
    });
    setStaffModal(true);
  }

  function toggleStaffRole(code: string) {
    setStaffForm((prev) => {
      const exists = prev.role_codes.includes(code);
      if (exists && prev.role_codes.length === 1) return prev;
      return {
        ...prev,
        role_codes: exists ? prev.role_codes.filter((c) => c !== code) : [...prev.role_codes, code],
      };
    });
  }

  async function handleSaveStaff() {
    setBusy(true);
    setModalErr(null);
    try {
      if (staffForm.credential_mode === "temp_password" && staffForm.initial_password.length < 8) {
        setModalErr(
          isAr
            ? "كلمة المرور المؤقتة يجب أن لا تقل عن 8 أحرف وتشمل حرفاً كبيراً وصغيراً ورقماً ورمزاً."
            : "Temporary password must be at least 8 chars with upper, lower, digit, and symbol.",
        );
        setBusy(false);
        return;
      }

      if (editingStaff) {
        const updated = await clientApiFetch<{
          user_id?: string;
          invite?: { reset_url: string; whatsapp_url: string; email_dispatched: boolean };
        }>(`/api/v1/hr/staff/${String(editingStaff.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            full_name_en: staffForm.full_name_en.trim(),
            full_name_ar: staffForm.full_name_ar.trim(),
            phone: staffForm.phone.trim(),
            designation_en: staffForm.designation_en.trim(),
            designation_ar: staffForm.designation_ar.trim(),
            contract_type: staffForm.contract_type,
            civil_service_grade: staffForm.civil_service_grade.trim() || null,
            basic_salary: Number(staffForm.basic_salary),
            bank_iban: staffForm.bank_iban.trim() || null,
            max_weekly_periods: Number(staffForm.max_weekly_periods),
            biometric_enroll_id: staffForm.biometric_enroll_id.trim() || null,
            rfid_card_uid: staffForm.rfid_card_uid.trim() || null,
            shift_start_time: staffForm.shift_start_time || "08:00",
            shift_end_time: staffForm.shift_end_time || "14:00",
            grace_minutes: Number(staffForm.grace_minutes),
            working_days_per_month: Number(staffForm.working_days_per_month),
            hourly_overtime_rate: Number(staffForm.hourly_overtime_rate),
            credit_hour_teaching_rate: Number(staffForm.credit_hour_teaching_rate),
            academic_rank: staffForm.academic_rank || null,
            is_active: staffForm.is_active,
            role_codes: staffForm.role_codes,
            initial_password:
              staffForm.credential_mode === "temp_password" ? staffForm.initial_password : undefined,
            must_change_password:
              staffForm.credential_mode === "temp_password" ? staffForm.must_change_password : undefined,
            generate_invite_link: staffForm.credential_mode === "invite_link",
          }),
        });
        const targetUid = updated.user_id || (editingStaff.user_id ? String(editingStaff.user_id) : "");
        if (staffAvatarFile && targetUid) {
          const fd = new FormData();
          fd.append("file", staffAvatarFile);
          await clientApiFetch(`/api/v1/users/${targetUid}/avatar`, { method: "POST", locale, body: fd }).catch(() => { });
        }
        if (updated.invite) {
          setStaffInviteShare({
            name: isAr ? staffForm.full_name_ar : staffForm.full_name_en,
            reset_url: updated.invite.reset_url,
            whatsapp_url: updated.invite.whatsapp_url,
            email_dispatched: updated.invite.email_dispatched,
          });
        }
        setNotice(isAr ? "تم تعديل بيانات وعقد وصلاحيات الموظف بنجاح." : "Employee profile, contract & roles amended.");
      } else {
        const created = await clientApiFetch<{
          user_id?: string;
          invite?: { reset_url: string; whatsapp_url: string; email_dispatched: boolean };
        }>("/api/v1/hr/staff", {
          method: "POST",
          locale,
          body: JSON.stringify({
            campus_id: campusId || undefined,
            employee_code: staffForm.employee_code.trim() || undefined,
            email: staffForm.email.trim().toLowerCase(),
            full_name_en: staffForm.full_name_en.trim(),
            full_name_ar: staffForm.full_name_ar.trim() || staffForm.full_name_en.trim(),
            phone: staffForm.phone.trim() || undefined,
            designation_en: staffForm.designation_en.trim(),
            designation_ar: staffForm.designation_ar.trim(),
            contract_type: staffForm.contract_type,
            civil_service_grade: staffForm.civil_service_grade.trim() || undefined,
            basic_salary: Number(staffForm.basic_salary),
            bank_iban: staffForm.bank_iban.trim() || undefined,
            max_weekly_periods: Number(staffForm.max_weekly_periods),
            biometric_enroll_id: staffForm.biometric_enroll_id.trim() || undefined,
            rfid_card_uid: staffForm.rfid_card_uid.trim() || undefined,
            shift_start_time: staffForm.shift_start_time || "08:00",
            shift_end_time: staffForm.shift_end_time || "14:00",
            grace_minutes: Number(staffForm.grace_minutes),
            working_days_per_month: Number(staffForm.working_days_per_month),
            hourly_overtime_rate: Number(staffForm.hourly_overtime_rate),
            credit_hour_teaching_rate: Number(staffForm.credit_hour_teaching_rate),
            academic_rank: staffForm.academic_rank || undefined,
            role_codes: staffForm.role_codes,
            initial_password:
              staffForm.credential_mode === "temp_password" ? staffForm.initial_password : undefined,
            must_change_password: staffForm.must_change_password,
            generate_invite_link: staffForm.credential_mode === "invite_link",
          }),
        });
        if (staffAvatarFile && created.user_id) {
          const fd = new FormData();
          fd.append("file", staffAvatarFile);
          await clientApiFetch(`/api/v1/users/${created.user_id}/avatar`, { method: "POST", locale, body: fd }).catch(() => { });
        }
        if (created.invite) {
          setStaffInviteShare({
            name: isAr ? staffForm.full_name_ar || staffForm.full_name_en : staffForm.full_name_en,
            reset_url: created.invite.reset_url,
            whatsapp_url: created.invite.whatsapp_url,
            email_dispatched: created.invite.email_dispatched,
          });
        }
        staffDraft.clearDraft(initialStaffForm);
        setNotice(isAr ? "تم إضافة الموظف وحفظ حسابه وصلاحياته في قاعدة البيانات." : "Employee created with user account & roles.");
      }
      setStaffModal(false);
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save employee.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveLeave() {
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch("/api/v1/hr/leaves", {
        method: "POST",
        locale,
        body: JSON.stringify(leaveForm),
      });
      setLeaveModal(false);
      setNotice(isAr ? "تم تسجيل طلب الإجازة." : "Leave request created.");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to create leave.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLeaveDecision(id: string, decision: "APPROVED" | "REJECTED") {
    setError(null);
    try {
      await clientApiFetch(`/api/v1/hr/leaves/${id}/decision`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ decision }),
      });
      setNotice(`Leave ${decision}.`);
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to decide leave.");
    }
  }

  async function handleGeneratePayroll() {
    setBusy(true);
    setModalErr(null);
    try {
      const { cid } = await resolveCampusAndYear(campusId, undefined, locale);
      await clientApiFetch("/api/v1/hr/payroll/runs/generate", {
        method: "POST",
        locale,
        body: JSON.stringify({ campus_id: cid, period_month: payrollMonth }),
      });
      setPayrollModal(false);
      setNotice(isAr ? "تم إنشاء مسير الرواتب (مسودة)." : "Monthly payroll run generated (DRAFT).");
      await load();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to generate payroll run.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePostPayrollGl(runId: string) {
    setError(null);
    try {
      await clientApiFetch(`/api/v1/hr/payroll/runs/${runId}/post-gl`, {
        method: "POST",
        locale,
        body: JSON.stringify({ disburse_immediately: false }),
      });
      setNotice(isAr ? "تم ترحيل مسير الرواتب إلى دفتر الأستاذ العام." : "Payroll run posted to General Ledger.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to post payroll to GL.");
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setBusy(true);
    try {
      await clientApiFetch(deleting.url, { method: "DELETE", locale });
      setDeleting(null);
      setNotice(isAr ? "تم تنفيذ الإجراء بنجاح." : "Action completed.");
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Delete failed.");
      setDeleting(null);
    } finally {
      setBusy(false);
    }
  }

  const staffSel = useBulkSelection(filteredStaff, (s) => String(s.id || ""));
  const leavesSel = useBulkSelection(leaves, (l) => String(l.id || ""));
  const [hrBulkBusy, setHrBulkBusy] = useState(false);

  async function handleHrBatchPrint(
    docKind: "PAYSLIPS" | "STAFF_ID_CARDS",
    format: "merged_pdf" | "zip",
    opts?: { runId?: string; staffIds?: string[] },
  ) {
    setHrBulkBusy(true);
    setError(null);
    setNotice(null);
    try {
      const { filename, docCount } = await downloadBulkBinary("/api/v1/documents/batch/print-payslips", {
        locale,
        body: {
          doc_kind: docKind,
          payroll_run_id: opts?.runId || undefined,
          staff_ids: opts?.staffIds && opts.staffIds.length > 0 ? opts.staffIds : undefined,
          campus_id: campusId || undefined,
          output_format: format,
          locale,
        },
        fallbackFilename: `${docKind.toLowerCase()}.${format === "zip" ? "zip" : "pdf"}`,
      });
      setNotice(
        isAr
          ? `تم توليد الحزمة (${docCount || 1} وثيقة): ${filename}`
          : `Generated HR pack (${docCount || 1} docs): ${filename}`,
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "HR batch print failed.");
    } finally {
      setHrBulkBusy(false);
    }
  }

  async function handleBulkLeavesDecision(decision: "APPROVED" | "REJECTED") {
    if (leavesSel.selectedCount === 0) return;
    setHrBulkBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ updated_count: number; failed_count: number }>(
        "/api/v1/hr/leaves/bulk-decision",
        {
          method: "POST",
          locale,
          body: JSON.stringify({ leave_ids: leavesSel.selectedIds, decision }),
        },
      );
      setNotice(
        isAr
          ? `تم تحديث ${res.updated_count} طلب إجازة (${decision}).`
          : `Updated ${res.updated_count} leave request(s) (${decision}).`,
      );
      leavesSel.clearSelection();
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Bulk leave decision failed.");
    } finally {
      setHrBulkBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <Banner notice={notice} error={error} />
      <div className="flex flex-wrap gap-2">
        {(
          [
            ["staff", `Employees (${staff.length})`, `الكادر الوظيفي (${staff.length})`],
            ["staff_matrix", "Staff 30-Day Biometrics", "البصمة الشهرية للكادر"],
            ["biometric_payroll", "Biometric Payroll & GL", "مسير الرواتب بالبصمة"],
            ["leaves", `Leaves (${leaves.length})`, `الإجازات (${leaves.length})`],
            ["payroll", `Legacy Payroll Runs (${runs.length})`, `مسيرات الرواتب (${runs.length})`],
          ] as const
        ).map(([id, en, ar]) => (
          <button key={id} type="button" onClick={() => setSubTab(id)} className={`rounded-lg px-3.5 py-2 text-xs font-bold ${subTab === id ? "bg-indigo-600 text-white" : "border bg-white text-slate-700"}`}>
            {isAr ? ar : en}
          </button>
        ))}
      </div>

      {subTab === "staff" && (
        <>
          <CrudToolbar
            isAr={isAr}
            title={
              isUniversity
                ? isAr
                  ? "أعضاء هيئة التدريس والكادر الإداري والعقود والرواتب"
                  : "Faculty, Academic Ranks, Staff Contracts & Payroll"
                : isInstitute
                  ? isAr
                    ? "المدربون وكادر المعهد والعقود والرواتب"
                    : "Trainers, Institute Staff & Compensation"
                  : isAr
                    ? "إدارة الموظفين والعقود والرواتب"
                    : "Employees, Contracts & Compensation"
            }
            totalCount={filteredStaff.length}
            search={search}
            onSearchChange={setSearch}
            searchPlaceholderAr="بحث باسم الموظف أو الكود أو البريد أو الوظيفة..."
            searchPlaceholderEn="Search employee name, code, email, or designation..."
            filterValue={contractFilter}
            onFilterChange={setContractFilter}
            filterOptions={[
              { value: "", labelAr: "كل العقود", labelEn: "All Contracts" },
              { value: "FULL_TIME", labelAr: "دوام كامل", labelEn: "Full Time" },
              { value: "PART_TIME", labelAr: "دوام جزئي", labelEn: "Part Time" },
              { value: "ADJUNCT", labelAr: "متعاقد / ساعات", labelEn: "Adjunct" },
              { value: "CIVIL_SERVICE", labelAr: "خدمة مدنية", labelEn: "Civil Service" },
            ]}
            addLabelAr="إضافة موظف"
            addLabelEn="Add Employee"
            onAdd={openAddStaff}
            onRefresh={load}
            refreshing={loading}
            bulkModuleKey="hr_staff"
            bulkCampusId={campusId}
            onBulkComplete={load}
            onQuickPdfPack={() => void handleHrBatchPrint("STAFF_ID_CARDS", "merged_pdf")}
            quickPdfLabelAr="بطاقات الموظفين PDF"
            quickPdfLabelEn="Staff ID Cards PDF"
            extraActions={
              <label className="flex items-center gap-1.5 rounded-xl border bg-white px-3 py-2 text-xs font-medium text-slate-700">
                <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
                <span>{isAr ? "إظهار المعطّلين" : "Show Inactive"}</span>
              </label>
            }
          />

          <BulkActionBar
            isAr={isAr}
            selectedCount={staffSel.selectedCount}
            totalMatchingCount={filteredStaff.length}
            onSelectAllMatching={() => staffSel.selectAllMatching(filteredStaff.map((s) => String(s.id || "")))}
            onClear={staffSel.clearSelection}
            busy={hrBulkBusy}
            onExportXlsx={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/hr_staff", {
                locale,
                body: { format: "XLSX", campus_id: campusId || undefined },
                fallbackFilename: "hr_staff.xlsx",
              }).catch((err) => setError(err instanceof Error ? err.message : "Export failed"))
            }
            onExportCsv={() =>
              void downloadBulkBinary("/api/v1/documents/bulk/export/hr_staff", {
                locale,
                body: { format: "CSV", campus_id: campusId || undefined },
                fallbackFilename: "hr_staff.csv",
              }).catch((err) => setError(err instanceof Error ? err.message : "Export failed"))
            }
            pdfPackOptions={[
              {
                id: "staff-ids-pdf",
                labelAr: "بطاقات الموظفين (PDF مدمج)",
                labelEn: "Staff ID Cards (Merged PDF)",
                onClick: () => void handleHrBatchPrint("STAFF_ID_CARDS", "merged_pdf", { staffIds: staffSel.selectedIds }),
              },
              {
                id: "staff-ids-zip",
                labelAr: "بطاقات الموظفين (حزمة ZIP)",
                labelEn: "Staff ID Cards (ZIP Pack)",
                onClick: () => void handleHrBatchPrint("STAFF_ID_CARDS", "zip", { staffIds: staffSel.selectedIds }),
              },
              {
                id: "payslips-pdf",
                labelAr: "قسائم الرواتب (PDF مدمج)",
                labelEn: "Employee Payslips (Merged PDF)",
                onClick: () => void handleHrBatchPrint("PAYSLIPS", "merged_pdf", { staffIds: staffSel.selectedIds }),
              },
              {
                id: "payslips-zip",
                labelAr: "قسائم الرواتب (حزمة ZIP)",
                labelEn: "Employee Payslips (ZIP Pack)",
                onClick: () => void handleHrBatchPrint("PAYSLIPS", "zip", { staffIds: staffSel.selectedIds }),
              },
            ]}
            onBulkDelete={async () => {
              const failed: string[] = [];
              for (const id of staffSel.selectedIds) {
                try {
                  await clientApiFetch(`/api/v1/hr/staff/${id}`, { method: "DELETE", locale });
                } catch (err) {
                  failed.push(err instanceof Error ? err.message : id);
                }
              }
              staffSel.clearSelection();
              if (failed.length > 0) {
                setError(
                  isAr
                    ? `فشل تعطيل ${failed.length} موظف: ${failed[0]}`
                    : `Failed to deactivate ${failed.length} staff member(s): ${failed[0]}`,
                );
              }
              await load();
            }}
            deleteActionType="deactivate"
            deleteLabelAr="تعطيل المحددين"
            deleteLabelEn="Deactivate Selected"
          />

          {loading ? (
            <div className="text-xs text-slate-500">{isAr ? "جاري التحميل..." : "Loading staff directory..."}</div>
          ) : filteredStaff.length === 0 ? (
            <CrudEmptyState
              isAr={isAr}
              titleAr="لا يوجد موظفون مسجلون بعد"
              titleEn="No employees recorded yet"
              ctaLabelAr="إضافة أول موظف"
              ctaLabelEn="Add First Employee"
              onAdd={openAddStaff}
            />
          ) : (
            <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
              <table className="w-full text-start text-xs">
                <thead className="border-b bg-slate-50 text-slate-600 dark:bg-slate-800">
                  <tr>
                    <th className="w-10 px-3 py-3">
                      <input type="checkbox" checked={staffSel.allVisibleSelected} onChange={staffSel.selectAllVisible} />
                    </th>
                    <th className="px-4 py-3">{isAr ? "الرقم الوظيفي" : "Emp Code"}</th>
                    <th className="px-4 py-3">{isAr ? "الموظف" : "Employee"}</th>
                    <th className="px-4 py-3">{isAr ? "المسمى والعقد" : "Designation & Contract"}</th>
                    <th className="px-4 py-3">{isAr ? "الراتب الأساسي" : "Basic Salary"}</th>
                    <th className="px-4 py-3">{isAr ? "الحالة" : "Status"}</th>
                    <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {filteredStaff.map((st) => (
                    <tr key={String(st.id)} className={`hover:bg-slate-50 dark:hover:bg-slate-800/40 ${staffSel.isSelected(String(st.id)) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}`}>
                      <td className="px-3 py-3">
                        <input type="checkbox" checked={staffSel.isSelected(String(st.id))} onChange={() => staffSel.toggleOne(String(st.id))} />
                      </td>
                      <td className="px-4 py-3 font-mono font-bold">{String(st.employee_code || "")}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          {typeof st.avatar_url === "string" && st.avatar_url ? (
                            <img src={st.avatar_url} alt="" className="h-9 w-9 shrink-0 rounded-full border object-cover" />
                          ) : (
                            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-indigo-100 text-[11px] font-extrabold text-indigo-700">
                              {String(isAr ? st.full_name_ar : st.full_name_en).slice(0, 2).toUpperCase()}
                            </div>
                          )}
                          <div>
                            <div className="font-bold">{String(isAr ? st.full_name_ar : st.full_name_en)}</div>
                            <div className="font-mono text-[11px] text-slate-500">{String(st.email || "")} {st.phone ? `· ${String(st.phone)}` : ""}</div>
                            {Array.isArray(st.role_codes) && st.role_codes.length > 0 && (
                              <div className="mt-0.5 flex flex-wrap gap-1">
                                {(st.role_codes as string[]).map((rc) => (
                                  <span key={rc} className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-bold text-indigo-700">{rc}</span>
                                ))}
                              </div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-semibold">{String(isAr ? st.designation_ar : st.designation_en)}</div>
                        <div className="text-[11px] text-slate-500">
                          {String(st.contract_type || "FULL_TIME")}
                          {st.civil_service_grade ? ` · Grade ${String(st.civil_service_grade)}` : ""}
                        </div>
                      </td>
                      <td className="px-4 py-3 font-mono font-bold">{Number(st.basic_salary || 0).toLocaleString()}</td>
                      <td className="px-4 py-3">
                        <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${st.is_active !== false ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                          {st.is_active !== false ? (isAr ? "نشط" : "ACTIVE") : isAr ? "معطّل" : "INACTIVE"}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1.5">
                          <button type="button" onClick={() => openEditStaff(st)} className="rounded-lg border border-slate-200 px-2.5 py-1 font-semibold text-slate-700 hover:bg-slate-100">
                            {isAr ? "تعديل العقد والراتب" : "Edit / Amend"}
                          </button>
                          <button type="button" onClick={() => setVaultStaff(st)} className="rounded-lg border border-emerald-200 px-2.5 py-1 font-semibold text-emerald-700 hover:bg-emerald-50">
                            {isAr ? "ملفات الموظف" : "Docs Vault"}
                          </button>
                          {st.is_active !== false && (
                            <button
                              type="button"
                              onClick={() => setDeleting({ url: `/api/v1/hr/staff/${String(st.id)}`, label: String(isAr ? st.full_name_ar : st.full_name_en), actionType: "deactivate" })}
                              className="rounded-lg border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                            >
                              {isAr ? "تعطيل" : "Deactivate"}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {subTab === "staff_matrix" && <HrBiometricPayrollWorkbench mode="staff_matrix" campusId={campusId} />}
      {subTab === "biometric_payroll" && <HrBiometricPayrollWorkbench mode="biometric_payroll" campusId={campusId} />}

      {subTab === "leaves" && (
        <>
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "إجازات الموظفين" : "Staff Leave Requests"}
            totalCount={leaves.length}
            addLabelAr="تسجيل إجازة"
            addLabelEn="Record Leave"
            onAdd={() => { setModalErr(null); setLeaveModal(true); }}
            onRefresh={load}
            extraActions={
              leaves.length > 0 ? (
                <button
                  type="button"
                  onClick={leavesSel.selectAllVisible}
                  className="rounded-xl border bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  {leavesSel.allVisibleSelected ? (isAr ? "إلغاء تحديد الكل" : "Unselect All") : isAr ? "تحديد كل الإجازات" : "Select All Leaves"}
                </button>
              ) : undefined
            }
          />
          <BulkActionBar
            isAr={isAr}
            selectedCount={leavesSel.selectedCount}
            totalMatchingCount={leaves.length}
            onSelectAllMatching={() => leavesSel.selectAllMatching(leaves.map((l) => String(l.id || "")))}
            onClear={leavesSel.clearSelection}
            busy={hrBulkBusy}
            workflowActions={[
              {
                id: "approve-leaves",
                labelAr: "اعتماد الإجازات المحددة",
                labelEn: "Bulk Approve Leaves",
                icon: "✓",
                tone: "emerald",
                onClick: () => void handleBulkLeavesDecision("APPROVED"),
              },
              {
                id: "reject-leaves",
                labelAr: "رفض الإجازات المحددة",
                labelEn: "Bulk Reject Leaves",
                icon: "✕",
                tone: "rose",
                onClick: () => void handleBulkLeavesDecision("REJECTED"),
              },
            ]}
          />
          {leaves.length === 0 ? (
            <CrudEmptyState isAr={isAr} titleAr="لا توجد طلبات إجازة" titleEn="No leave requests yet" ctaLabelAr="تسجيل أول إجازة" ctaLabelEn="Record First Leave" onAdd={() => setLeaveModal(true)} />
          ) : (
            <div className="space-y-2 text-xs">
              {leaves.map((l) => (
                <div key={String(l.id)} className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900 ${leavesSel.isSelected(String(l.id)) ? "ring-2 ring-blue-400" : ""}`}>
                  <div className="flex items-start gap-3">
                    <input
                      type="checkbox"
                      className="mt-1"
                      checked={leavesSel.isSelected(String(l.id))}
                      onChange={() => leavesSel.toggleOne(String(l.id))}
                    />
                    <div>
                      <div className="font-bold">{String(l.leave_type)} · {String(l.start_date)} → {String(l.end_date)}</div>
                      <div className="text-slate-500">Status: <strong>{String(l.status)}</strong> {l.reason ? `· ${String(l.reason)}` : ""}</div>
                    </div>
                  </div>
                  <div className="flex gap-1.5">
                    {String(l.status) === "PENDING" && (
                      <>
                        <button type="button" onClick={() => handleLeaveDecision(String(l.id), "APPROVED")} className="rounded bg-emerald-600 px-2.5 py-1 font-bold text-white">{isAr ? "اعتماد" : "Approve"}</button>
                        <button type="button" onClick={() => handleLeaveDecision(String(l.id), "REJECTED")} className="rounded bg-rose-600 px-2.5 py-1 font-bold text-white">{isAr ? "رفض" : "Reject"}</button>
                      </>
                    )}
                    <button type="button" onClick={() => setDeleting({ url: `/api/v1/hr/leaves/${String(l.id)}`, label: `${String(l.leave_type)} (${String(l.start_date)})` })} className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700">{isAr ? "حذف" : "Delete"}</button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {subTab === "payroll" && (
        <>
          <CrudToolbar isAr={isAr} title={isAr ? "مسيرات الرواتب الشهرية" : "Monthly Payroll Runs"} totalCount={runs.length} addLabelAr="توليد مسير رواتب" addLabelEn="Generate Payroll Run" onAdd={() => { setModalErr(null); setPayrollModal(true); }} onRefresh={load} />
          {runs.length === 0 ? (
            <CrudEmptyState isAr={isAr} titleAr="لا توجد مسيرات رواتب بعد" titleEn="No payroll runs generated yet" ctaLabelAr="توليد أول مسير رواتب" ctaLabelEn="Generate First Payroll Run" onAdd={() => setPayrollModal(true)} />
          ) : (
            <div className="space-y-2 text-xs">
              {runs.map((r) => (
                <div key={String(r.id)} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
                  <div>
                    <div className="font-mono font-bold">{String(r.period_month)} · Net: {Number(r.total_net || 0).toLocaleString()}</div>
                    <div className="text-slate-500">Gross: {Number(r.total_gross || 0).toLocaleString()} · Deductions: {Number(r.total_deductions || 0).toLocaleString()} · Status: <strong>{String(r.status)}</strong></div>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      disabled={hrBulkBusy}
                      onClick={() => void handleHrBatchPrint("PAYSLIPS", "merged_pdf", { runId: String(r.id) })}
                      className="rounded border border-indigo-200 bg-indigo-50 px-2.5 py-1 font-bold text-indigo-700 hover:bg-indigo-100"
                    >
                      {isAr ? "قسائم الرواتب PDF" : "Payslips PDF"}
                    </button>
                    <button
                      type="button"
                      disabled={hrBulkBusy}
                      onClick={() => void handleHrBatchPrint("PAYSLIPS", "zip", { runId: String(r.id) })}
                      className="rounded border border-emerald-200 bg-emerald-50 px-2.5 py-1 font-bold text-emerald-700 hover:bg-emerald-100"
                    >
                      {isAr ? "حزمة ZIP" : "Payslips ZIP"}
                    </button>
                    {String(r.status) === "DRAFT" && (
                      <>
                        <button type="button" onClick={() => handlePostPayrollGl(String(r.id))} className="rounded bg-indigo-600 px-3 py-1 font-bold text-white">{isAr ? "اعتماد وترحيل GL" : "Post to GL"}</button>
                        <button type="button" onClick={() => setDeleting({ url: `/api/v1/hr/payroll/runs/${String(r.id)}`, label: String(r.period_month) })} className="rounded border border-rose-200 px-2.5 py-1 font-semibold text-rose-700">{isAr ? "حذف المسودة" : "Delete Draft"}</button>
                      </>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {/* Employee Create / Edit-Amend Modal */}
      <CrudModal
        open={staffModal}
        isAr={isAr}
        title={editingStaff ? (isAr ? `تعديل ملف وعقد الموظف (${String(editingStaff.employee_code || "")})` : `Edit & Amend Employee (${String(editingStaff.employee_code || "")})`) : isAr ? "إضافة موظف جديد" : "Add New Employee"}
        onClose={() => setStaffModal(false)}
        onSubmit={handleSaveStaff}
        submitLabelAr={editingStaff ? "حفظ التعديلات" : "إضافة الموظف"}
        submitLabelEn={editingStaff ? "Save Amendments" : "Add Employee"}
        hasUnsavedDraft={!editingStaff && (staffDraft.isDirty || staffDraft.hasRestoredDraft)}
        busy={busy}
        error={modalErr}
        maxWidthClass="max-w-2xl"
      >
        {!editingStaff && (
          <DraftStatusBar
            isAr={isAr}
            hasRestoredDraft={staffDraft.hasRestoredDraft}
            isDirty={staffDraft.isDirty}
            lastSavedAt={staffDraft.lastSavedAt}
            onReset={() => staffDraft.clearDraft(initialStaffForm)}
          />
        )}
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          {/* Phase P4: Staff Avatar Upload */}
          <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 sm:col-span-2 dark:border-white/10 dark:bg-slate-800/50">
            {staffAvatarPreview ? (
              <img src={staffAvatarPreview} alt="Avatar" className="h-12 w-12 rounded-full border object-cover" />
            ) : (
              <div className="flex h-12 w-12 items-center justify-center rounded-full bg-indigo-100 text-sm font-extrabold text-indigo-700">
                {(staffForm.full_name_ar || staffForm.full_name_en || "ST").slice(0, 2).toUpperCase()}
              </div>
            )}
            <div className="flex-1">
              <div className="font-bold">{isAr ? "📷 الصورة الشخصية (Avatar)" : "📷 Profile Picture (Avatar)"}</div>
              <label className="mt-1 inline-block cursor-pointer rounded-lg border border-indigo-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-50">
                {isAr ? "رفع / تغيير الصورة (PNG/JPG/WEBP ≤ 2MB)" : "Upload / Change Photo (PNG/JPG/WEBP ≤ 2MB)"}
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    e.target.value = "";
                    if (!f) return;
                    if (f.size > 2 * 1024 * 1024) {
                      setModalErr(isAr ? "الحد الأقصى لحجم الصورة 2 ميجابايت." : "Max avatar size is 2 MB.");
                      return;
                    }
                    setStaffAvatarFile(f);
                    setStaffAvatarPreview((prev) => {
                      if (prev && prev.startsWith("blob:")) URL.revokeObjectURL(prev);
                      return URL.createObjectURL(f);
                    });
                  }}
                />
              </label>
            </div>
          </div>

          <label htmlFor="hr-staff-email" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "البريد الإلكتروني" : "Email"}</span>
            <input id="hr-staff-email" name="email" autoComplete="email" required type="email" dir="ltr" disabled={Boolean(editingStaff)} value={staffForm.email} onChange={(e) => setStaffForm({ ...staffForm, email: e.target.value })} placeholder={isUniversity ? "faculty@university.edu" : isInstitute ? "trainer@institute.edu" : "teacher@school.edu"} className="w-full rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          </label>
          <label htmlFor="hr-staff-phone" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "رقم الهاتف" : "Phone"}</span>
            <input id="hr-staff-phone" name="phone" type="tel" autoComplete="tel" dir="ltr" value={staffForm.phone} onChange={(e) => setStaffForm({ ...staffForm, phone: e.target.value })} placeholder="+967..." className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label htmlFor="hr-staff-full-name-en" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الاسم بالإنجليزية" : "Full Name (EN)"}</span>
            <input id="hr-staff-full-name-en" name="full_name_en" autoComplete="name" required value={staffForm.full_name_en} onChange={(e) => setStaffForm({ ...staffForm, full_name_en: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label htmlFor="hr-staff-full-name-ar" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الاسم بالعربية" : "Full Name (AR)"}</span>
            <input id="hr-staff-full-name-ar" name="full_name_ar" autoComplete="name" required dir="rtl" value={staffForm.full_name_ar} onChange={(e) => setStaffForm({ ...staffForm, full_name_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          {isUniversity && (
            <div className="space-y-1 sm:col-span-2">
              <span className="font-semibold text-slate-600">
                {isAr ? "الرتبة الأكاديمية / الوظيفية (اختيار سريع)" : "Academic Rank / Faculty Title (Quick Select)"}
              </span>
              <div className="flex flex-wrap gap-1.5">
                {UNIVERSITY_ACADEMIC_RANKS.map((rk) => {
                  const active = staffForm.designation_ar === rk.ar || staffForm.designation_en === rk.en;
                  return (
                    <button
                      key={rk.en}
                      type="button"
                      onClick={() =>
                        setStaffForm((prev) => ({ ...prev, designation_ar: rk.ar, designation_en: rk.en }))
                      }
                      className={`rounded-full border px-2.5 py-1 text-[11px] font-bold transition ${active
                        ? "border-indigo-600 bg-indigo-600 text-white"
                        : "border-slate-200 bg-slate-50 text-slate-700 hover:border-indigo-300 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
                        }`}
                    >
                      {isAr ? rk.ar : rk.en}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
          <label htmlFor="hr-staff-designation-en" className="space-y-1">
            <span className="font-semibold text-slate-600">
              {isUniversity ? (isAr ? "الرتبة الأكاديمية / المسمى (EN)" : "Academic Rank / Designation (EN)") : isAr ? "المسمى الوظيفي (EN)" : "Designation (EN)"}
            </span>
            <input id="hr-staff-designation-en" name="designation_en" autoComplete="organization-title" required value={staffForm.designation_en} onChange={(e) => setStaffForm({ ...staffForm, designation_en: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label htmlFor="hr-staff-designation-ar" className="space-y-1">
            <span className="font-semibold text-slate-600">
              {isUniversity ? (isAr ? "الرتبة الأكاديمية / المسمى (AR)" : "Academic Rank / Designation (AR)") : isAr ? "المسمى الوظيفي (AR)" : "Designation (AR)"}
            </span>
            <input id="hr-staff-designation-ar" name="designation_ar" autoComplete="organization-title" required dir="rtl" value={staffForm.designation_ar} onChange={(e) => setStaffForm({ ...staffForm, designation_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label htmlFor="hr-staff-contract-type" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "نوع العقد" : "Contract Type"}</span>
            <select id="hr-staff-contract-type" name="contract_type" value={staffForm.contract_type} onChange={(e) => setStaffForm({ ...staffForm, contract_type: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              <option value="FULL_TIME">FULL_TIME</option>
              <option value="PART_TIME">PART_TIME</option>
              <option value="ADJUNCT">ADJUNCT</option>
              <option value="CIVIL_SERVICE">CIVIL_SERVICE</option>
            </select>
          </label>
          <label htmlFor="hr-staff-civil-grade" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الدرجة الوظيفية (للخدمة المدنية)" : "Civil Service Grade"}</span>
            <input id="hr-staff-civil-grade" name="civil_service_grade" value={staffForm.civil_service_grade} onChange={(e) => setStaffForm({ ...staffForm, civil_service_grade: e.target.value })} placeholder="G-IV (optional)" className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label htmlFor="hr-staff-basic-salary" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الراتب الأساسي" : "Basic Salary"}</span>
            <input id="hr-staff-basic-salary" name="basic_salary" required type="number" min={0} step="0.01" value={staffForm.basic_salary} onChange={(e) => setStaffForm({ ...staffForm, basic_salary: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label htmlFor="hr-staff-max-periods" className="space-y-1">
            <span className="font-semibold text-slate-600">
              {isUniversity
                ? isAr
                  ? "النصاب الأسبوعي للساعات التدريسية"
                  : "Max Weekly Teaching Hours"
                : isAr
                  ? "النصاب الأسبوعي للحصص"
                  : "Max Weekly Periods"}
            </span>
            <input id="hr-staff-max-periods" name="max_weekly_periods" type="number" min={1} max={60} value={staffForm.max_weekly_periods} onChange={(e) => setStaffForm({ ...staffForm, max_weekly_periods: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label htmlFor="hr-staff-bank-iban" className="space-y-1 sm:col-span-2">
            <span className="font-semibold text-slate-600">{isAr ? "رقم الحساب البنكي (IBAN)" : "Bank IBAN"}</span>
            <input id="hr-staff-bank-iban" name="bank_iban" dir="ltr" value={staffForm.bank_iban} onChange={(e) => setStaffForm({ ...staffForm, bank_iban: e.target.value })} placeholder="YE00..." className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <div className="mt-1 border-t pt-2 sm:col-span-2">
            <div className="mb-2 text-[11px] font-extrabold text-indigo-700">
              {isAr ? "🔐 إعدادات جهاز البصمة والدوام والأجور الإضافية" : "🔐 Biometric Identity, Shift Rules & Overtime Rates"}
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label htmlFor="hr-staff-biometric-id" className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? "رقم البصمة (Biometric Enroll ID)" : "Biometric Enroll ID"}</span>
                <input id="hr-staff-biometric-id" name="biometric_enroll_id" dir="ltr" value={staffForm.biometric_enroll_id} onChange={(e) => setStaffForm({ ...staffForm, biometric_enroll_id: e.target.value })} placeholder="e.g. 2001" className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label htmlFor="hr-staff-rfid" className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? "بطاقة RFID (اختياري)" : "RFID Card UID"}</span>
                <input id="hr-staff-rfid" name="rfid_card_uid" dir="ltr" value={staffForm.rfid_card_uid} onChange={(e) => setStaffForm({ ...staffForm, rfid_card_uid: e.target.value })} placeholder="e.g. RF-8841" className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label htmlFor="hr-staff-shift-start" className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? "بداية الدوام" : "Shift Start"}</span>
                <input id="hr-staff-shift-start" name="shift_start_time" type="time" value={staffForm.shift_start_time} onChange={(e) => setStaffForm({ ...staffForm, shift_start_time: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label htmlFor="hr-staff-shift-end" className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? "نهاية الدوام" : "Shift End"}</span>
                <input id="hr-staff-shift-end" name="shift_end_time" type="time" value={staffForm.shift_end_time} onChange={(e) => setStaffForm({ ...staffForm, shift_end_time: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label htmlFor="hr-staff-grace-minutes" className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? "دقائق السماح للتأخير" : "Grace Minutes"}</span>
                <input id="hr-staff-grace-minutes" name="grace_minutes" type="number" min={0} max={180} value={staffForm.grace_minutes} onChange={(e) => setStaffForm({ ...staffForm, grace_minutes: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label htmlFor="hr-staff-working-days" className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? "أيام العمل بالشهر" : "Working Days / Month"}</span>
                <input id="hr-staff-working-days" name="working_days_per_month" type="number" min={1} max={31} value={staffForm.working_days_per_month} onChange={(e) => setStaffForm({ ...staffForm, working_days_per_month: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label htmlFor="hr-staff-overtime-rate" className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? "أجر ساعة العمل الإضافي" : "Hourly Overtime Rate"}</span>
                <input id="hr-staff-overtime-rate" name="hourly_overtime_rate" type="number" min={0} step="0.01" value={staffForm.hourly_overtime_rate} onChange={(e) => setStaffForm({ ...staffForm, hourly_overtime_rate: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label htmlFor="hr-staff-credit-rate" className="space-y-1">
                <span className="font-semibold text-slate-600">{isAr ? "أجر الساعة التدريسية المعتمدة" : "Credit-Hour Teaching Rate"}</span>
                <input id="hr-staff-credit-rate" name="credit_hour_teaching_rate" type="number" min={0} step="0.01" value={staffForm.credit_hour_teaching_rate} onChange={(e) => setStaffForm({ ...staffForm, credit_hour_teaching_rate: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label htmlFor="hr-staff-academic-rank" className="space-y-1 sm:col-span-2">
                <span className="font-semibold text-slate-600">{isAr ? "الرتبة الأكاديمية / الفئة" : "Academic Rank / Category"}</span>
                <select id="hr-staff-academic-rank" name="academic_rank" value={staffForm.academic_rank} onChange={(e) => setStaffForm({ ...staffForm, academic_rank: e.target.value })} className="w-full rounded-lg border px-3 py-2">
                  <option value="">{isAr ? "غير محدد" : "Unspecified"}</option>
                  <option value="PROFESSOR">{isAr ? "أستاذ (PROFESSOR)" : "PROFESSOR"}</option>
                  <option value="ASSOC_PROFESSOR">{isAr ? "أستاذ مشارك (ASSOC_PROFESSOR)" : "ASSOC_PROFESSOR"}</option>
                  <option value="ASST_PROFESSOR">{isAr ? "أستاذ مساعد (ASST_PROFESSOR)" : "ASST_PROFESSOR"}</option>
                  <option value="LECTURER">{isAr ? "محاضر (LECTURER)" : "LECTURER"}</option>
                  <option value="TEACHING_ASSISTANT">{isAr ? "معيد (TEACHING_ASSISTANT)" : "TEACHING_ASSISTANT"}</option>
                  <option value="TEACHER">{isAr ? "معلم (TEACHER)" : "TEACHER"}</option>
                  <option value="ADMIN_STAFF">{isAr ? "كادر إداري (ADMIN_STAFF)" : "ADMIN_STAFF"}</option>
                </select>
              </label>
            </div>
          </div>

          {/* Phase P4: System Login Roles & Password / WhatsApp Activation Link */}
          <div className="mt-1 space-y-3 border-t pt-3 sm:col-span-2">
            <div>
              <div className="mb-1.5 text-[11px] font-extrabold text-indigo-700">
                {isAr ? "🛡️ صلاحيات الدخول للنظام (Role Selector)" : "🛡️ System Login Roles"}
              </div>
              <div className="grid gap-1.5 sm:grid-cols-2">
                {(availableRoles.length > 0
                  ? availableRoles.filter((r) => r.code !== "STUDENT" && r.code !== "PARENT")
                  : [
                    { code: "TEACHER", name_ar: "معلم / عضو هيئة تدريس", name_en: "Teacher / Faculty" },
                    { code: "PRINCIPAL", name_ar: "مدير / عميد", name_en: "Principal / Dean" },
                    { code: "REGISTRAR", name_ar: "قبول وتسجيل", name_en: "Registrar" },
                    { code: "FINANCE_MANAGER", name_ar: "المدير المالي", name_en: "Finance Manager" },
                    { code: "ACCOUNTANT", name_ar: "محاسب", name_en: "Accountant" },
                    { code: "HR_MANAGER", name_ar: "مدير الموارد البشرية", name_en: "HR Manager" },
                  ]
                ).map((r) => {
                  const checked = staffForm.role_codes.includes(r.code);
                  return (
                    <label
                      key={r.code}
                      className={`flex cursor-pointer items-center gap-2 rounded-lg border px-2.5 py-1.5 ${checked ? "border-indigo-500 bg-indigo-50/70" : "border-slate-200"
                        }`}
                    >
                      <input type="checkbox" checked={checked} onChange={() => toggleStaffRole(r.code)} />
                      <span className="font-semibold">{isAr ? r.name_ar : r.name_en}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            <div className="space-y-2 rounded-xl border border-emerald-200 bg-emerald-50/40 p-3">
              <div className="text-[11px] font-extrabold text-emerald-800">
                {isAr ? "🔑 تهيئة كلمة المرور (كلمة مرور مؤقتة / رابط تفعيل عبر واتساب أو البريد)" : "🔑 Password Setup (Temporary Password / WhatsApp & Email Activation Link)"}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {editingStaff && (
                  <button
                    type="button"
                    onClick={() => setStaffForm({ ...staffForm, credential_mode: "none" })}
                    className={`rounded-lg border px-2.5 py-1.5 font-bold ${staffForm.credential_mode === "none" ? "border-slate-700 bg-slate-700 text-white" : "bg-white text-slate-700"
                      }`}
                  >
                    {isAr ? "الإبقاء على كلمة المرور الحالية" : "Keep Current Password"}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setStaffForm({ ...staffForm, credential_mode: "invite_link" })}
                  className={`flex-1 rounded-lg border px-2.5 py-1.5 font-bold ${staffForm.credential_mode === "invite_link" ? "border-emerald-600 bg-emerald-600 text-white" : "bg-white text-slate-700"
                    }`}
                >
                  🔗 {isAr ? "توليد رابط تفعيل (واتساب / بريد)" : "Generate Activation Link (WhatsApp / Email)"}
                </button>
                <button
                  type="button"
                  onClick={() => setStaffForm({ ...staffForm, credential_mode: "temp_password" })}
                  className={`flex-1 rounded-lg border px-2.5 py-1.5 font-bold ${staffForm.credential_mode === "temp_password" ? "border-indigo-600 bg-indigo-600 text-white" : "bg-white text-slate-700"
                    }`}
                >
                  🔒 {isAr ? "كلمة مرور مؤقتة" : "Temporary Password"}
                </button>
              </div>
              {staffForm.credential_mode === "temp_password" && (
                <div className="space-y-1.5">
                  <input
                    id="hr-staff-initial-password"
                    name="initial_password"
                    autoComplete="new-password"
                    type="text"
                    dir="ltr"
                    value={staffForm.initial_password}
                    onChange={(e) => setStaffForm({ ...staffForm, initial_password: e.target.value })}
                    placeholder="Faculty#2026!"
                    className="w-full rounded-lg border bg-white px-3 py-2 font-mono"
                  />
                  <label htmlFor="hr-staff-must-change-pwd" className="flex items-center gap-2 text-[11px]">
                    <input
                      id="hr-staff-must-change-pwd"
                      name="must_change_password"
                      type="checkbox"
                      checked={staffForm.must_change_password}
                      onChange={(e) => setStaffForm({ ...staffForm, must_change_password: e.target.checked })}
                    />
                    <span>{isAr ? "إلزام الموظف بتغيير كلمة المرور عند أول دخول" : "Require password change on first login"}</span>
                  </label>
                </div>
              )}
            </div>
          </div>
        </div>
        {editingStaff && (
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={staffForm.is_active} onChange={(e) => setStaffForm({ ...staffForm, is_active: e.target.checked })} />
            <span>{isAr ? "الموظف على رأس العمل (نشط)" : "Employee Active"}</span>
          </label>
        )}
      </CrudModal>

      {staffInviteShare && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/60 px-4 pt-6 pb-6 backdrop-blur-xs"
          onClick={() => setStaffInviteShare(null)}
        >
          <div
            className="erp-thin-scroll max-h-[88vh] w-full max-w-lg space-y-3 overflow-y-auto rounded-2xl border border-emerald-200 bg-white p-5 text-xs shadow-2xl dark:border-emerald-500/30 dark:bg-slate-900"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b pb-2.5">
              <div className="text-sm font-extrabold text-emerald-800">
                🔑 {isAr ? `رابط تفعيل حساب الموظف — ${staffInviteShare.name}` : `Employee Activation Link — ${staffInviteShare.name}`}
              </div>
              <button type="button" onClick={() => setStaffInviteShare(null)} className="text-slate-500">✕</button>
            </div>
            <div className="rounded-xl border bg-slate-50 p-3 font-mono text-[11px] break-all dark:bg-slate-950">
              {staffInviteShare.reset_url}
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => void navigator.clipboard.writeText(staffInviteShare.reset_url).catch(() => { })}
                className="flex-1 rounded-xl bg-indigo-600 px-3 py-2 font-bold text-white hover:bg-indigo-700"
              >
                📋 {isAr ? "نسخ الرابط" : "Copy Link"}
              </button>
              <a
                href={staffInviteShare.whatsapp_url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex-1 rounded-xl bg-emerald-600 px-3 py-2 text-center font-bold text-white hover:bg-emerald-700"
              >
                💬 {isAr ? "إرسال عبر واتساب" : "Send via WhatsApp"}
              </a>
            </div>
          </div>
        </div>
      )}

      <CrudModal open={leaveModal} isAr={isAr} title={isAr ? "تسجيل طلب إجازة" : "Record Staff Leave"} onClose={() => setLeaveModal(false)} onSubmit={handleSaveLeave} busy={busy} error={modalErr}>
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <select required value={leaveForm.staff_id} onChange={(e) => setLeaveForm({ ...leaveForm, staff_id: e.target.value })} className="rounded-lg border px-3 py-2 sm:col-span-2">
            <option value="">{isAr ? "اختر الموظف..." : "Select Employee..."}</option>
            {staff.map((st) => <option key={String(st.id)} value={String(st.id)}>{String(st.employee_code)} — {String(isAr ? st.full_name_ar : st.full_name_en)}</option>)}
          </select>
          <select value={leaveForm.leave_type} onChange={(e) => setLeaveForm({ ...leaveForm, leave_type: e.target.value })} className="rounded-lg border px-3 py-2 sm:col-span-2">
            <option value="ANNUAL">ANNUAL</option>
            <option value="SICK">SICK</option>
            <option value="EMERGENCY">EMERGENCY</option>
            <option value="MATERNITY">MATERNITY</option>
            <option value="UNPAID">UNPAID</option>
          </select>
          <input required type="date" value={leaveForm.start_date} onChange={(e) => setLeaveForm({ ...leaveForm, start_date: e.target.value })} className="rounded-lg border px-3 py-2" />
          <input required type="date" value={leaveForm.end_date} onChange={(e) => setLeaveForm({ ...leaveForm, end_date: e.target.value })} className="rounded-lg border px-3 py-2" />
          <input value={leaveForm.reason} onChange={(e) => setLeaveForm({ ...leaveForm, reason: e.target.value })} placeholder={isAr ? "السبب (اختياري)" : "Reason (optional)"} className="rounded-lg border px-3 py-2 sm:col-span-2" />
        </div>
      </CrudModal>

      <CrudModal open={payrollModal} isAr={isAr} title={isAr ? "توليد مسير رواتب شهري" : "Generate Monthly Payroll Run"} onClose={() => setPayrollModal(false)} onSubmit={handleGeneratePayroll} busy={busy} error={modalErr}>
        <div className="space-y-2 text-xs">
          <label className="block font-semibold text-slate-600">{isAr ? "شهر المسير (YYYY-MM-01)" : "Payroll Month (YYYY-MM-01)"}</label>
          <input required type="date" value={payrollMonth} onChange={(e) => setPayrollMonth(e.target.value)} className="w-full rounded-lg border px-3 py-2 font-mono" />
        </div>
      </CrudModal>

      <ConfirmDeleteModal open={Boolean(deleting)} isAr={isAr} actionType={deleting?.actionType || "delete"} itemLabel={deleting?.label || ""} busy={busy} onCancel={() => setDeleting(null)} onConfirm={confirmDelete} />

      {vaultStaff && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/60 px-4 pt-6 pb-6 backdrop-blur-xs"
        >
          <div className="erp-thin-scroll max-h-[88vh] w-full max-w-3xl overflow-y-auto rounded-2xl border bg-white p-5 shadow-2xl dark:border-white/10 dark:bg-slate-900">
            <div className="mb-3 flex items-center justify-between border-b pb-3 dark:border-white/10">
              <div>
                <h3 className="text-sm font-extrabold">
                  {isAr ? "خزنة وثائق ملف الموظف:" : "Staff Dossier Document Vault:"}{" "}
                  {String(isAr ? vaultStaff.full_name_ar : vaultStaff.full_name_en)}
                </h3>
                <div className="font-mono text-[11px] text-slate-500">
                  {String(vaultStaff.employee_code || "")}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setVaultStaff(null)}
                className="rounded-lg border px-3 py-1.5 text-xs font-semibold"
              >
                {isAr ? "إغلاق" : "Close"}
              </button>
            </div>
            <ContextualMiniVault
              ownerType="STAFF"
              ownerId={String(vaultStaff.id)}
              ownerName={String(isAr ? vaultStaff.full_name_ar : vaultStaff.full_name_en)}
              campusId={campusId}
            />
          </div>
        </div>
      )}
    </div>
  );
}
