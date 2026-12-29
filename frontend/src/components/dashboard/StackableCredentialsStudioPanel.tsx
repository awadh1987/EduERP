"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface LmsCourseSummary {
  id: string;
  code: string;
  title_ar: string;
  title_en: string;
  estimated_hours?: number;
  delivery_mode?: string;
  is_published?: boolean;
}

interface ProgramCourseItem {
  link_id?: string;
  lms_course_id: string;
  sort_order: number;
  is_required: boolean;
  course_code?: string;
  course_title_ar?: string;
  course_title_en?: string;
  estimated_hours?: number;
}

interface StackableProgram {
  id: string;
  code: string;
  program_type: "PROGRAM_CERTIFICATE" | "MINI_MBA" | "EXECUTIVE_MASTER" | "PROFESSIONAL_DIPLOMA";
  title_ar: string;
  title_en: string;
  description_ar?: string | null;
  description_en?: string | null;
  badge_color: string;
  estimated_total_hours: number;
  auto_issue_on_completion: boolean;
  include_confirmation_letter: boolean;
  is_active: boolean;
  issued_count?: number;
  courses: ProgramCourseItem[];
}

interface IssuedCredentialRow {
  id: string;
  verification_code: string;
  credential_kind: string;
  holder_full_name: string;
  holder_email?: string | null;
  title_ar: string;
  title_en: string;
  score_percent?: number | null;
  total_hours?: number | null;
  status: "VALID" | "REVOKED" | string;
  issued_at: string;
  revoked_at?: string | null;
  revoke_reason?: string | null;
  pdf_url_ar: string;
  pdf_url_en: string;
  verify_url: string;
}

const PROGRAM_TYPES = [
  { value: "PROGRAM_CERTIFICATE", ar: "شهادة برنامج تراكمي", en: "Program Certificate" },
  { value: "MINI_MBA", ar: "ماجستير مهني مصغر (Mini-MBA)", en: "Executive Mini-MBA" },
  { value: "EXECUTIVE_MASTER", ar: "ماجستير تنفيذي متخصص", en: "Executive Master Track" },
  { value: "PROFESSIONAL_DIPLOMA", ar: "دبلوم مهني متخصص", en: "Professional Diploma" },
] as const;

export default function StackableCredentialsStudioPanel() {
  const { locale, isAr } = useLocale();
  const [subTab, setSubTab] = useState<"programs" | "issued">("programs");
  const [programs, setPrograms] = useState<StackableProgram[]>([]);
  const [courses, setCourses] = useState<LmsCourseSummary[]>([]);
  const [issued, setIssued] = useState<IssuedCredentialRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Create/Edit Program Modal State
  const [modalOpen, setModalOpen] = useState(false);
  const [editingProg, setEditingProg] = useState<StackableProgram | null>(null);
  const [formState, setFormState] = useState({
    code: "",
    program_type: "MINI_MBA" as StackableProgram["program_type"],
    title_ar: "",
    title_en: "",
    description_ar: "",
    description_en: "",
    badge_color: "amber",
    estimated_total_hours: "20",
    auto_issue_on_completion: true,
    include_confirmation_letter: true,
    is_active: true,
  });

  // Course Mapping Modal
  const [coursesModalProg, setCoursesModalProg] = useState<StackableProgram | null>(null);
  const [courseSelection, setCourseSelection] = useState<
    Array<{ lms_course_id: string; sort_order: number; is_required: boolean }>
  >([]);

  // Issued Ledger Filters & Revoke Modal
  const [issuedSearch, setIssuedSearch] = useState("");
  const [issuedStatus, setIssuedStatus] = useState<"ALL" | "VALID" | "REVOKED">("ALL");
  const [revokeTarget, setRevokeTarget] = useState<IssuedCredentialRow | null>(null);
  const [revokeReason, setRevokeReason] = useState("");
  const [busy, setBusy] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [progsRes, coursesRes, issuedRes] = await Promise.all([
        clientApiFetch<StackableProgram[]>("/api/v1/credentials/programs?include_inactive=true", { locale }),
        clientApiFetch<LmsCourseSummary[] | { items?: LmsCourseSummary[] }>("/api/v1/lms/courses", { locale }),
        clientApiFetch<IssuedCredentialRow[]>(
          `/api/v1/credentials/issued?status_filter=${issuedStatus}${issuedSearch.trim() ? `&search=${encodeURIComponent(issuedSearch.trim())}` : ""}`,
          { locale },
        ),
      ]);
      setPrograms(Array.isArray(progsRes) ? progsRes : []);
      const cList = Array.isArray(coursesRes) ? coursesRes : coursesRes?.items || [];
      setCourses(cList);
      setIssued(Array.isArray(issuedRes) ? issuedRes : []);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load credentials studio.");
    } finally {
      setLoading(false);
    }
  }, [locale, issuedStatus, issuedSearch]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  function openCreateModal() {
    setEditingProg(null);
    setFormState({
      code: "",
      program_type: "MINI_MBA",
      title_ar: "",
      title_en: "",
      description_ar: "",
      description_en: "",
      badge_color: "amber",
      estimated_total_hours: "20",
      auto_issue_on_completion: true,
      include_confirmation_letter: true,
      is_active: true,
    });
    setModalOpen(true);
  }

  function openEditModal(prog: StackableProgram) {
    setEditingProg(prog);
    setFormState({
      code: prog.code,
      program_type: prog.program_type,
      title_ar: prog.title_ar,
      title_en: prog.title_en,
      description_ar: prog.description_ar || "",
      description_en: prog.description_en || "",
      badge_color: prog.badge_color || "amber",
      estimated_total_hours: String(prog.estimated_total_hours || 0),
      auto_issue_on_completion: prog.auto_issue_on_completion,
      include_confirmation_letter: prog.include_confirmation_letter,
      is_active: prog.is_active,
    });
    setModalOpen(true);
  }

  async function handleSaveProgram(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErrorMsg(null);
    try {
      const payload = {
        ...formState,
        estimated_total_hours: Number(formState.estimated_total_hours || 0),
      };
      if (editingProg) {
        await clientApiFetch(`/api/v1/credentials/programs/${editingProg.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(payload),
        });
        setNotice(isAr ? "تم تحديث البرنامج التراكمي بنجاح." : "Stackable program updated.");
      } else {
        await clientApiFetch("/api/v1/credentials/programs", {
          method: "POST",
          locale,
          body: JSON.stringify(payload),
        });
        setNotice(isAr ? "تم إنشاء البرنامج التراكمي بنجاح." : "Stackable program created.");
      }
      setModalOpen(false);
      await loadAll();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save program.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteProgram(prog: StackableProgram) {
    if (!window.confirm(isAr ? `هل أنت متأكد من حذف البرنامج "${prog.title_ar}"؟` : `Delete program "${prog.title_en}"?`)) {
      return;
    }
    setBusy(true);
    try {
      await clientApiFetch(`/api/v1/credentials/programs/${prog.id}`, {
        method: "DELETE",
        locale,
      });
      setNotice(isAr ? "تم حذف البرنامج." : "Program deleted.");
      await loadAll();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
    } finally {
      setBusy(false);
    }
  }

  function openCoursesModal(prog: StackableProgram) {
    setCoursesModalProg(prog);
    setCourseSelection(
      (prog.courses || []).map((c) => ({
        lms_course_id: c.lms_course_id,
        sort_order: c.sort_order,
        is_required: c.is_required,
      })),
    );
  }

  function toggleCourseAttached(courseId: string) {
    setCourseSelection((prev) => {
      const exists = prev.find((x) => x.lms_course_id === courseId);
      if (exists) {
        return prev.filter((x) => x.lms_course_id !== courseId);
      }
      return [...prev, { lms_course_id: courseId, sort_order: prev.length + 1, is_required: true }];
    });
  }

  async function handleSaveProgramCourses(e: React.FormEvent) {
    e.preventDefault();
    if (!coursesModalProg) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/credentials/programs/${coursesModalProg.id}/courses`, {
        method: "PUT",
        locale,
        body: JSON.stringify({ courses: courseSelection }),
      });
      setNotice(isAr ? "تم حفظ مقررات البرنامج التراكمي." : "Program courses updated.");
      setCoursesModalProg(null);
      await loadAll();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update courses.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRevokeSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!revokeTarget) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/credentials/issued/${revokeTarget.id}/revoke`, {
        method: "POST",
        locale,
        body: JSON.stringify({ reason: revokeReason }),
      });
      setNotice(isAr ? "تم إلغاء الشهادة وتحديث سجل التحقق العام فوراً." : "Credential revoked and public registry updated.");
      setRevokeTarget(null);
      setRevokeReason("");
      await loadAll();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Revocation failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5 text-xs">
      {/* Studio Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
        <div>
          <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
            {isAr
              ? "استوديو البرامج التراكمية والشهادات الموثّقة (Mini-MBA & Verify)"
              : "Stackable Programs & Verifiable Credentials Studio"}
          </h2>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            {isAr
              ? "أنشئ برامج الشهادات التراكمية والماجستير المهني المصغر، اربط المقررات المطلوبة، وتابع أو ألغِ الشهادات الموقّعة رقمياً."
              : "Configure stackable Mini-MBA & Executive Master pathways, map required courses, inspect issued credentials, and manage revocations."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <a
            href="/verify"
            target="_blank"
            rel="noreferrer"
            className="rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2 font-bold text-emerald-800 hover:bg-emerald-100 dark:border-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300"
          >
            🔍 {isAr ? "فتح بوابة التحقق (/verify)" : "Open Public /verify Portal"}
          </a>
          <button
            type="button"
            onClick={openCreateModal}
            className="rounded-xl bg-indigo-600 px-4 py-2 font-extrabold text-white hover:bg-indigo-500"
          >
            + {isAr ? "برنامج تراكمي جديد" : "New Stackable Program"}
          </button>
        </div>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 font-semibold text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 font-semibold text-rose-800 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
          {errorMsg}
        </div>
      )}

      {/* Sub-tabs */}
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => setSubTab("programs")}
          className={`rounded-xl px-4 py-2 font-bold ${
            subTab === "programs"
              ? "bg-indigo-600 text-white"
              : "border border-slate-200 bg-white text-slate-700 dark:border-white/10 dark:bg-slate-900 dark:text-slate-300"
          }`}
        >
          {isAr ? `البرامج التراكمية (${programs.length})` : `Stackable Programs (${programs.length})`}
        </button>
        <button
          type="button"
          onClick={() => setSubTab("issued")}
          className={`rounded-xl px-4 py-2 font-bold ${
            subTab === "issued"
              ? "bg-indigo-600 text-white"
              : "border border-slate-200 bg-white text-slate-700 dark:border-white/10 dark:bg-slate-900 dark:text-slate-300"
          }`}
        >
          {isAr ? `سجل الشهادات الصادرة (${issued.length})` : `Issued Credentials Ledger (${issued.length})`}
        </button>
      </div>

      {loading ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-slate-500 dark:border-white/10 dark:bg-slate-900">
          {isAr ? "جاري التحميل..." : "Loading..."}
        </div>
      ) : subTab === "programs" ? (
        <div className="grid gap-4 lg:grid-cols-2">
          {programs.length === 0 ? (
            <div className="col-span-full rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center dark:border-white/15 dark:bg-slate-900">
              <p className="text-sm font-bold text-slate-600 dark:text-slate-300">
                {isAr ? "لا توجد برامج تراكمية مضافة بعد." : "No stackable programs configured yet."}
              </p>
              <button
                type="button"
                onClick={openCreateModal}
                className="mt-3 rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white"
              >
                + {isAr ? "إنشاء أول برنامج تراكمي" : "Create First Program"}
              </button>
            </div>
          ) : (
            programs.map((prog) => (
              <div
                key={prog.id}
                className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 dark:border-white/10 dark:bg-slate-900"
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="rounded-full bg-amber-100 px-2.5 py-0.5 font-mono text-[10px] font-extrabold text-amber-900 dark:bg-amber-950/60 dark:text-amber-300">
                        {prog.program_type}
                      </span>
                      <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-mono text-[10px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                        {prog.code}
                      </span>
                      {!prog.is_active && (
                        <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-700">
                          {isAr ? "معطّل" : "Inactive"}
                        </span>
                      )}
                    </div>
                    <h3 className="mt-1.5 text-sm font-extrabold text-slate-900 dark:text-white">
                      {isAr ? prog.title_ar : prog.title_en}
                    </h3>
                    <div className="text-[11px] text-slate-500">
                      {isAr ? prog.title_en : prog.title_ar}
                    </div>
                  </div>
                  <div className="text-end font-mono text-[11px] text-slate-500">
                    <div>{prog.estimated_total_hours}h</div>
                    <div className="font-bold text-emerald-700 dark:text-emerald-400">
                      {prog.issued_count ?? 0} {isAr ? "صادرة" : "issued"}
                    </div>
                  </div>
                </div>

                <div className="space-y-1.5">
                  <div className="text-[11px] font-bold text-slate-600 dark:text-slate-400">
                    {isAr ? `المقررات المرتبطة (${prog.courses.length}):` : `Mapped Courses (${prog.courses.length}):`}
                  </div>
                  {prog.courses.length === 0 ? (
                    <div className="rounded-lg bg-slate-50 p-2.5 text-[11px] text-slate-400 dark:bg-slate-800">
                      {isAr ? "لم يتم ربط مقررات بعد." : "No courses mapped yet."}
                    </div>
                  ) : (
                    <div className="space-y-1">
                      {prog.courses.map((c) => (
                        <div
                          key={c.lms_course_id}
                          className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50 px-3 py-1.5 dark:border-white/5 dark:bg-slate-800/70"
                        >
                          <span>
                            <strong className="font-mono text-indigo-600 dark:text-indigo-400">
                              #{c.sort_order}
                            </strong>{" "}
                            {isAr ? c.course_title_ar : c.course_title_en}
                          </span>
                          <span className="text-[10px] font-bold text-slate-500">
                            {c.is_required ? (isAr ? "إلزامي" : "Required") : isAr ? "اختياري" : "Optional"}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap gap-2 border-t border-slate-100 pt-3 dark:border-white/10">
                  <button
                    type="button"
                    onClick={() => openCoursesModal(prog)}
                    className="rounded-lg bg-indigo-50 px-3 py-1.5 font-bold text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-950/50 dark:text-indigo-300"
                  >
                    📚 {isAr ? "إدارة المقررات" : "Map Courses"}
                  </button>
                  <button
                    type="button"
                    onClick={() => openEditModal(prog)}
                    className="rounded-lg border border-slate-200 px-3 py-1.5 font-bold hover:bg-slate-50 dark:border-white/15 dark:hover:bg-slate-800"
                  >
                    {isAr ? "تعديل" : "Edit"}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDeleteProgram(prog)}
                    className="rounded-lg border border-rose-200 px-3 py-1.5 font-bold text-rose-700 hover:bg-rose-50 dark:border-rose-800 dark:text-rose-300"
                  >
                    {isAr ? "حذف" : "Delete"}
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      ) : (
        /* Issued Credentials Ledger */
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3 dark:border-white/10 dark:bg-slate-900">
            <input
              type="text"
              value={issuedSearch}
              onChange={(e) => setIssuedSearch(e.target.value)}
              placeholder={isAr ? "بحث برقم التحقق أو اسم المتعلم أو البريد..." : "Search by Verification ID, holder name, or email..."}
              className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-800"
            />
            <select
              value={issuedStatus}
              onChange={(e) => setIssuedStatus(e.target.value as "ALL" | "VALID" | "REVOKED")}
              className="rounded-lg border border-slate-200 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-800"
            >
              <option value="ALL">{isAr ? "جميع الحالات" : "All Statuses"}</option>
              <option value="VALID">{isAr ? "صالحة فقط" : "Valid Only"}</option>
              <option value="REVOKED">{isAr ? "ملغاة فقط" : "Revoked Only"}</option>
            </select>
            <button
              type="button"
              onClick={() => void loadAll()}
              className="rounded-lg bg-slate-900 px-3.5 py-2 font-bold text-white dark:bg-indigo-600"
            >
              {isAr ? "تحديث" : "Refresh"}
            </button>
          </div>

          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-start">
              <thead className="border-b bg-slate-50 text-[11px] dark:border-white/10 dark:bg-slate-800">
                <tr>
                  <th className="px-3 py-2.5">{isAr ? "رقم التحقق" : "Verification ID"}</th>
                  <th className="px-3 py-2.5">{isAr ? "النوع" : "Kind"}</th>
                  <th className="px-3 py-2.5">{isAr ? "حامل الشهادة" : "Holder"}</th>
                  <th className="px-3 py-2.5">{isAr ? "العنوان" : "Credential Title"}</th>
                  <th className="px-3 py-2.5 text-center">{isAr ? "الدرجة" : "Score"}</th>
                  <th className="px-3 py-2.5 text-center">{isAr ? "الحالة" : "Status"}</th>
                  <th className="px-3 py-2.5">{isAr ? "إجراءات" : "Actions"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/10">
                {issued.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-8 text-center text-slate-400">
                      {isAr ? "لا توجد شهادات صادرة مطابقة." : "No issued credentials match."}
                    </td>
                  </tr>
                ) : (
                  issued.map((row) => (
                    <tr key={row.id}>
                      <td className="px-3 py-2.5 font-mono font-bold text-indigo-700 dark:text-indigo-300">
                        {row.verification_code}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[10px]">{row.credential_kind}</td>
                      <td className="px-3 py-2.5">
                        <div className="font-bold">{row.holder_full_name}</div>
                        {row.holder_email && (
                          <div className="text-[10px] text-slate-400">{row.holder_email}</div>
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="font-semibold">{isAr ? row.title_ar : row.title_en}</div>
                        <div className="text-[10px] text-slate-400">{row.issued_at.slice(0, 10)}</div>
                      </td>
                      <td className="px-3 py-2.5 text-center font-mono font-bold">
                        {row.score_percent != null ? `${row.score_percent}%` : "—"}
                      </td>
                      <td className="px-3 py-2.5 text-center">
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[10px] font-extrabold ${
                            row.status === "VALID"
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                              : "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300"
                          }`}
                        >
                          {row.status}
                        </span>
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="flex flex-wrap gap-1.5">
                          <a
                            href={row.pdf_url_ar}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded border border-slate-200 px-2 py-1 text-[10px] font-bold hover:bg-slate-50 dark:border-white/15"
                          >
                            PDF AR
                          </a>
                          <a
                            href={row.pdf_url_en}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded border border-slate-200 px-2 py-1 text-[10px] font-bold hover:bg-slate-50 dark:border-white/15"
                          >
                            PDF EN
                          </a>
                          <a
                            href={`/verify?code=${encodeURIComponent(row.verification_code)}`}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded border border-emerald-200 px-2 py-1 text-[10px] font-bold text-emerald-700 hover:bg-emerald-50 dark:border-emerald-800 dark:text-emerald-300"
                          >
                            {isAr ? "تحقق" : "Verify"}
                          </a>
                          {row.status === "VALID" && (
                            <button
                              type="button"
                              onClick={() => {
                                setRevokeTarget(row);
                                setRevokeReason("");
                              }}
                              className="rounded border border-rose-200 px-2 py-1 text-[10px] font-bold text-rose-700 hover:bg-rose-50 dark:border-rose-800 dark:text-rose-300"
                            >
                              {isAr ? "إلغاء" : "Revoke"}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Program Create/Edit Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <form
            onSubmit={handleSaveProgram}
            className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 space-y-3 shadow-xl dark:border-white/10 dark:bg-slate-900"
          >
            <h3 className="text-base font-extrabold">
              {editingProg
                ? isAr
                  ? "تعديل البرنامج التراكمي"
                  : "Edit Stackable Program"
                : isAr
                  ? "إنشاء برنامج تراكمي جديد"
                  : "Create Stackable Program"}
            </h3>

            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "الرمز (Code)" : "Code"}</span>
                <input
                  required
                  disabled={Boolean(editingProg)}
                  value={formState.code}
                  onChange={(e) => setFormState((p) => ({ ...p, code: e.target.value }))}
                  placeholder="MINI-MBA-EXEC"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-800"
                />
              </label>
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "نوع البرنامج" : "Program Type"}</span>
                <select
                  value={formState.program_type}
                  onChange={(e) =>
                    setFormState((p) => ({
                      ...p,
                      program_type: e.target.value as StackableProgram["program_type"],
                    }))
                  }
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-800"
                >
                  {PROGRAM_TYPES.map((t) => (
                    <option key={t.value} value={t.value}>
                      {isAr ? t.ar : t.en}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <label className="block space-y-1">
              <span className="font-bold">{isAr ? "العنوان بالعربية" : "Arabic Title"}</span>
              <input
                required
                value={formState.title_ar}
                onChange={(e) => setFormState((p) => ({ ...p, title_ar: e.target.value }))}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-800"
              />
            </label>
            <label className="block space-y-1">
              <span className="font-bold">{isAr ? "العنوان بالإنجليزية" : "English Title"}</span>
              <input
                required
                value={formState.title_en}
                onChange={(e) => setFormState((p) => ({ ...p, title_en: e.target.value }))}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-800"
              />
            </label>

            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "إجمالي الساعات التقديرية" : "Estimated Hours"}</span>
                <input
                  type="number"
                  min={0}
                  step="0.5"
                  value={formState.estimated_total_hours}
                  onChange={(e) => setFormState((p) => ({ ...p, estimated_total_hours: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-800"
                />
              </label>
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "لون الشارة" : "Badge Color"}</span>
                <select
                  value={formState.badge_color}
                  onChange={(e) => setFormState((p) => ({ ...p, badge_color: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-800"
                >
                  <option value="amber">Amber / Gold</option>
                  <option value="indigo">Indigo</option>
                  <option value="emerald">Emerald</option>
                  <option value="sky">Sky</option>
                </select>
              </label>
            </div>

            <div className="flex flex-wrap gap-4 pt-1">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={formState.auto_issue_on_completion}
                  onChange={(e) => setFormState((p) => ({ ...p, auto_issue_on_completion: e.target.checked }))}
                />
                <span>{isAr ? "إصدار تلقائي عند الإتمام" : "Auto-issue on completion"}</span>
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={formState.include_confirmation_letter}
                  onChange={(e) => setFormState((p) => ({ ...p, include_confirmation_letter: e.target.checked }))}
                />
                <span>{isAr ? "إصدار خطاب تأكيد موقّع" : "Include Confirmation Letter"}</span>
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={formState.is_active}
                  onChange={(e) => setFormState((p) => ({ ...p, is_active: e.target.checked }))}
                />
                <span>{isAr ? "نشط" : "Active"}</span>
              </label>
            </div>

            <div className="flex justify-end gap-2 pt-3">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="rounded-xl border border-slate-200 px-4 py-2 font-bold dark:border-white/15"
              >
                {isAr ? "إلغاء" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-xl bg-indigo-600 px-5 py-2 font-extrabold text-white hover:bg-indigo-500 disabled:opacity-60"
              >
                {busy ? "..." : isAr ? "حفظ" : "Save"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Course Mapping Modal */}
      {coursesModalProg && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <form
            onSubmit={handleSaveProgramCourses}
            className="w-full max-w-xl rounded-2xl border border-slate-200 bg-white p-6 space-y-4 shadow-xl dark:border-white/10 dark:bg-slate-900"
          >
            <div>
              <h3 className="text-base font-extrabold">
                {isAr ? "ربط مقررات البرنامج التراكمي" : "Map Courses to Stackable Program"}
              </h3>
              <p className="text-xs text-slate-500">
                {isAr ? coursesModalProg.title_ar : coursesModalProg.title_en}
              </p>
            </div>

            <div className="max-h-72 space-y-2 overflow-y-auto pe-1">
              {courses.map((c) => {
                const picked = courseSelection.find((x) => x.lms_course_id === c.id);
                return (
                  <div
                    key={c.id}
                    className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border p-3 ${
                      picked
                        ? "border-indigo-400 bg-indigo-50/50 dark:border-indigo-600 dark:bg-indigo-950/30"
                        : "border-slate-200 dark:border-white/10"
                    }`}
                  >
                    <label className="flex items-center gap-2.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(picked)}
                        onChange={() => toggleCourseAttached(c.id)}
                      />
                      <div>
                        <div className="font-bold">{isAr ? c.title_ar : c.title_en}</div>
                        <div className="font-mono text-[10px] text-slate-500">
                          {c.code} · {c.estimated_hours ?? 10}h
                        </div>
                      </div>
                    </label>
                    {picked && (
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min={1}
                          value={picked.sort_order}
                          onChange={(e) =>
                            setCourseSelection((prev) =>
                              prev.map((x) =>
                                x.lms_course_id === c.id
                                  ? { ...x, sort_order: Math.max(1, Number(e.target.value) || 1) }
                                  : x,
                              ),
                            )
                          }
                          className="w-16 rounded border border-slate-300 px-2 py-1 font-mono text-xs dark:border-white/15 dark:bg-slate-800"
                        />
                        <label className="flex items-center gap-1 text-[11px]">
                          <input
                            type="checkbox"
                            checked={picked.is_required}
                            onChange={(e) =>
                              setCourseSelection((prev) =>
                                prev.map((x) =>
                                  x.lms_course_id === c.id ? { ...x, is_required: e.target.checked } : x,
                                ),
                              )
                            }
                          />
                          <span>{isAr ? "إلزامي" : "Required"}</span>
                        </label>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setCoursesModalProg(null)}
                className="rounded-xl border border-slate-200 px-4 py-2 font-bold dark:border-white/15"
              >
                {isAr ? "إلغاء" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-xl bg-indigo-600 px-5 py-2 font-extrabold text-white hover:bg-indigo-500 disabled:opacity-60"
              >
                {busy ? "..." : isAr ? "حفظ المقررات" : "Save Mapped Courses"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Revoke Modal */}
      {revokeTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <form
            onSubmit={handleRevokeSubmit}
            className="w-full max-w-md rounded-2xl border border-rose-200 bg-white p-6 space-y-4 shadow-xl dark:border-rose-800 dark:bg-slate-900"
          >
            <h3 className="text-base font-extrabold text-rose-700 dark:text-rose-400">
              {isAr ? "إلغاء شهادة رسمية صادرة" : "Revoke Issued Credential"}
            </h3>
            <p className="text-xs text-slate-600 dark:text-slate-300">
              {isAr ? "رقم التحقق:" : "Verification ID:"}{" "}
              <strong className="font-mono">{revokeTarget.verification_code}</strong> —{" "}
              {revokeTarget.holder_full_name}
            </p>
            <label className="block space-y-1">
              <span className="font-bold">{isAr ? "سبب الإلغاء (يُحفظ في سجل التدقيق)" : "Revocation Audit Reason"}</span>
              <textarea
                required
                minLength={3}
                rows={3}
                value={revokeReason}
                onChange={(e) => setRevokeReason(e.target.value)}
                className="w-full rounded-xl border border-slate-300 p-3 text-xs dark:border-white/15 dark:bg-slate-800"
              />
            </label>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setRevokeTarget(null)}
                className="rounded-xl border border-slate-200 px-4 py-2 font-bold dark:border-white/15"
              >
                {isAr ? "تراجع" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-xl bg-rose-600 px-4 py-2 font-extrabold text-white hover:bg-rose-500 disabled:opacity-60"
              >
                {busy ? "..." : isAr ? "تأكيد الإلغاء" : "Confirm Revocation"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
