"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

type TabId = "catalog" | "admissions" | "affairs";
type HsStream = "SCIENTIFIC" | "LITERARY" | "TECHNICAL";

interface FacultyRow {
  id: string;
  code: string;
  name_ar: string;
  name_en: string;
  dean_name_ar?: string | null;
  dean_name_en?: string | null;
  is_active: boolean;
  specializations_count?: number;
}

interface SpecRow {
  id: string;
  faculty_id: string;
  faculty_name_ar: string;
  faculty_name_en: string;
  code: string;
  name_ar: string;
  name_en: string;
  degree_level: string;
  allowed_high_school_streams: HsStream[];
  min_high_school_gpa: number;
  total_credit_hours: number;
  credit_hour_fee: number;
  annual_tuition_fee: number;
  seat_capacity: number;
  is_published_online: boolean;
}

interface AdmissionAppRow {
  id: string;
  application_no: string;
  academic_year_label: string;
  first_name_ar: string;
  last_name_ar: string;
  full_name_en?: string | null;
  phone_whatsapp: string;
  email?: string | null;
  national_id_no?: string | null;
  high_school_seat_no?: string | null;
  high_school_grad_year?: number | null;
  high_school_percentage: number;
  high_school_stream: string;
  high_school_name?: string | null;
  specialization_name_ar: string;
  specialization_name_en: string;
  faculty_name_ar: string;
  eligibility_passed: boolean;
  documents_json: Array<{ url: string; filename: string }>;
  status: string;
  issued_academic_no?: string | null;
  reviewer_notes?: string | null;
  created_at?: string | null;
}

interface ServiceRequestRow {
  id: string;
  student_id: string;
  academic_no: string;
  student_name_ar: string;
  student_name_en: string;
  program_name_ar?: string | null;
  request_type: string;
  request_label_ar: string;
  request_label_en: string;
  semester_label?: string | null;
  payload_json: Record<string, unknown>;
  financial_clearance_ok: boolean;
  status: string;
  decision_notes?: string | null;
  created_at?: string | null;
}

interface ProvisionedCredentialsCard {
  application_no: string;
  issued_academic_no: string;
  initial_password: string;
  initial_password_source: string;
  full_name_ar: string;
  full_name_en: string;
  faculty_name_ar: string;
  specialization_name_ar: string;
  specialization_name_en: string;
}

export default function UniversityAdmissionsAndAffairsPanel({ campusId }: { campusId?: string }) {
  const { locale, isAr } = useLocale();
  const [tab, setTab] = useState<TabId>("admissions");
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [faculties, setFaculties] = useState<FacultyRow[]>([]);
  const [specs, setSpecs] = useState<SpecRow[]>([]);
  const [apps, setApps] = useState<AdmissionAppRow[]>([]);
  const [requests, setRequests] = useState<ServiceRequestRow[]>([]);

  const [appStatusFilter, setAppStatusFilter] = useState("");
  const [appSearch, setAppSearch] = useState("");
  const [provisionedCard, setProvisionedCard] = useState<ProvisionedCredentialsCard | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  // Create Faculty modal/inline form
  const [showFacForm, setShowFacForm] = useState(false);
  const [facForm, setFacForm] = useState({ code: "", name_ar: "", name_en: "", dean_name_ar: "" });

  // Create Specialization inline form
  const [showSpecForm, setShowSpecForm] = useState(false);
  const [specForm, setSpecForm] = useState({
    faculty_id: "",
    code: "",
    name_ar: "",
    name_en: "",
    min_high_school_gpa: 65,
    total_credit_hours: 132,
    annual_tuition_fee: 1000,
    allowed_high_school_streams: ["SCIENTIFIC"] as HsStream[],
  });

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      if (tab === "catalog") {
        const [fRes, sRes] = await Promise.all([
          clientApiFetch<FacultyRow[]>(
            `/api/v1/higher-ed/faculties${campusId ? `?campus_id=${encodeURIComponent(campusId)}` : ""}`,
            { locale },
          ),
          clientApiFetch<SpecRow[]>("/api/v1/higher-ed/specializations", { locale }),
        ]);
        setFaculties(Array.isArray(fRes) ? fRes : []);
        setSpecs(Array.isArray(sRes) ? sRes : []);
      } else if (tab === "admissions") {
        const qs = new URLSearchParams();
        if (appStatusFilter) qs.set("status", appStatusFilter);
        if (appSearch.trim()) qs.set("search", appSearch.trim());
        const res = await clientApiFetch<AdmissionAppRow[]>(
          `/api/v1/higher-ed/admissions/applications${qs.toString() ? `?${qs.toString()}` : ""}`,
          { locale },
        );
        setApps(Array.isArray(res) ? res : []);
      } else {
        const res = await clientApiFetch<ServiceRequestRow[]>(
          "/api/v1/higher-ed/student-affairs/requests",
          { locale },
        );
        setRequests(Array.isArray(res) ? res : []);
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load Higher-Ed data.");
    } finally {
      setLoading(false);
    }
  }, [tab, campusId, appStatusFilter, appSearch, locale]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleCreateFaculty(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/higher-ed/faculties", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || undefined,
          code: facForm.code.trim().toUpperCase(),
          name_ar: facForm.name_ar.trim(),
          name_en: facForm.name_en.trim(),
          dean_name_ar: facForm.dean_name_ar.trim() || undefined,
        }),
      });
      setFacForm({ code: "", name_ar: "", name_en: "", dean_name_ar: "" });
      setShowFacForm(false);
      setNotice(isAr ? "تمت إضافة الكلية بنجاح." : "Faculty created.");
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create faculty.");
    }
  }

  async function handleCreateSpec(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/higher-ed/specializations", {
        method: "POST",
        locale,
        body: JSON.stringify({
          faculty_id: specForm.faculty_id,
          code: specForm.code.trim().toUpperCase(),
          name_ar: specForm.name_ar.trim(),
          name_en: specForm.name_en.trim(),
          min_high_school_gpa: Number(specForm.min_high_school_gpa),
          total_credit_hours: Number(specForm.total_credit_hours),
          annual_tuition_fee: Number(specForm.annual_tuition_fee),
          allowed_high_school_streams: specForm.allowed_high_school_streams,
          is_published_online: true,
        }),
      });
      setShowSpecForm(false);
      setNotice(isAr ? "تمت إضافة التخصص وربطه بالبرامج الأكاديمية." : "Specialization created and linked.");
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create specialization.");
    }
  }

  async function handleTogglePublish(spec: SpecRow) {
    setBusyId(spec.id);
    try {
      await clientApiFetch(`/api/v1/higher-ed/specializations/${spec.id}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ is_published_online: !spec.is_published_online }),
      });
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Update failed.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleAcceptAndProvision(appId: string) {
    setBusyId(appId);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<ProvisionedCredentialsCard>(
        `/api/v1/higher-ed/admissions/applications/${appId}/accept-and-provision`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({}),
        },
      );
      setProvisionedCard(res);
      setNotice(
        isAr
          ? `تم قبول الطالب وإصدار الرقم الأكاديمي (${res.issued_academic_no}) بنجاح.`
          : `Student accepted and provisioned with Academic ID ${res.issued_academic_no}.`,
      );
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Provisioning failed.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleReviewApp(appId: string, nextStatus: "UNDER_REVIEW" | "REJECTED") {
    setBusyId(appId);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/higher-ed/admissions/applications/${appId}/review`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ status: nextStatus }),
      });
      setNotice(isAr ? "تم تحديث حالة الطلب." : `Application marked ${nextStatus}.`);
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Review failed.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDecideRequest(reqId: string, statusVal: "APPROVED" | "REJECTED") {
    setBusyId(reqId);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/higher-ed/student-affairs/requests/${reqId}/decide`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({
          status: statusVal,
          decision_notes: statusVal === "APPROVED" ? "Approved by Registrar / Student Affairs" : "Rejected by Student Affairs",
        }),
      });
      setNotice(isAr ? "تم اعتماد قرار شؤون الطلاب." : `Request ${statusVal}.`);
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Decision failed.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDownloadStudentPdf(studentId: string, docKind: "ENROLLMENT_PROOF" | "EXAM_ENTRY_CARD") {
    setErrorMsg(null);
    try {
      const res = await fetch(
        `/api/v1/higher-ed/student-affairs/exam-entry-permit-pdf?doc_kind=${docKind}&student_id=${encodeURIComponent(studentId)}&locale=${locale}`,
        { credentials: "include" },
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        const msg =
          typeof err?.detail === "string"
            ? err.detail
            : (isAr ? err?.detail?.message_ar : err?.detail?.message_en) || `PDF failed (${res.status})`;
        throw new Error(msg);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${docKind.toLowerCase()}_${studentId.slice(0, 8)}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "PDF download failed.");
    }
  }

  function toggleStream(st: HsStream) {
    setSpecForm((prev) => {
      const exists = prev.allowed_high_school_streams.includes(st);
      const next = exists
        ? prev.allowed_high_school_streams.filter((x) => x !== st)
        : [...prev.allowed_high_school_streams, st];
      return { ...prev, allowed_high_school_streams: next.length ? next : [st] };
    });
  }

  return (
    <div className="space-y-5">
      {/* Header & Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
        <div>
          <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">
            {isAr ? "عمادة القبول والتسجيل وشؤون الطلاب الجامعيين" : "University Admissions, MOHE Catalog & Student Affairs"}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            {isAr
              ? "إدارة الكليات ومعدلات القبول، فرز طلبات التنسيق وإصدار الأرقام الأكاديمية بنقرة واحدة، واعتماد نماذج شؤون الطلاب."
              : "Manage faculties & MOHE GPAs, 1-click accept & issue sequential Academic IDs, and decide Student Affairs requests."}
          </p>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {(
            [
              ["catalog", "Faculties & Admission Rules", "الكليات والتخصصات وشروط القبول"],
              ["admissions", "Electronic Admissions", "طلبات القبول والتنسيق الإلكتروني"],
              ["affairs", "Student Affairs & Clearance", "طلبات شؤون الطلاب وإخلاء الطرف"],
            ] as Array<[TabId, string, string]>
          ).map(([id, en, ar]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              style={tab === id ? { backgroundColor: "var(--brand-primary)" } : undefined}
              className={`rounded-xl px-3.5 py-2 text-xs font-bold transition ${
                tab === id
                  ? "text-white shadow-xs"
                  : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
              }`}
            >
              {isAr ? ar : en}
            </button>
          ))}
        </div>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-xs font-bold text-emerald-800 dark:border-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-xs font-bold text-rose-800 dark:border-rose-700 dark:bg-rose-950/50 dark:text-rose-200">
          {errorMsg}
        </div>
      )}

      {/* Issued Academic ID Credentials Dispatch Card */}
      {provisionedCard && (
        <div className="rounded-2xl border-2 border-emerald-400 bg-emerald-50/80 p-5 dark:border-emerald-700 dark:bg-emerald-950/40">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-extrabold text-emerald-900 dark:text-emerald-200">
              {isAr ? "بطاقة تفعيل حساب الطالب الجامعي (جاهزة للطباعة أو الإرسال)" : "Issued Student Academic Credentials Card"}
            </h3>
            <button
              type="button"
              onClick={() => setProvisionedCard(null)}
              className="text-xs font-bold text-emerald-700 hover:underline dark:text-emerald-300"
            >
              {isAr ? "إغلاق" : "Dismiss"}
            </button>
          </div>
          <div className="mt-3 grid gap-3 text-xs sm:grid-cols-4">
            <div className="rounded-xl bg-white p-3 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "اسم الطالب" : "Student"}</div>
              <div className="mt-1 font-extrabold">{provisionedCard.full_name_ar}</div>
            </div>
            <div className="rounded-xl bg-white p-3 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "التخصص" : "Specialization"}</div>
              <div className="mt-1 font-extrabold">
                {isAr ? provisionedCard.specialization_name_ar : provisionedCard.specialization_name_en}
              </div>
            </div>
            <div className="rounded-xl bg-white p-3 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "الرقم الأكاديمي الموحد" : "University Academic ID"}</div>
              <div dir="ltr" className="mt-1 text-base font-black text-emerald-700 tabular-nums dark:text-emerald-300">
                {provisionedCard.issued_academic_no}
              </div>
            </div>
            <div className="rounded-xl bg-white p-3 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "كلمة المرور المبدئية (تُغيّر عند أول دخول)" : "Initial Password (Reset on 1st Login)"}</div>
              <div dir="ltr" className="mt-1 font-mono text-sm font-extrabold text-indigo-700 dark:text-indigo-300">
                {provisionedCard.initial_password}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 1: FACULTIES & SPECIALIZATIONS */}
      {tab === "catalog" && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setShowFacForm((v) => !v)}
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="rounded-xl px-4 py-2 text-xs font-bold text-white"
            >
              {isAr ? "+ إضافة كلية جديدة" : "+ Add Faculty"}
            </button>
            <button
              type="button"
              onClick={() => {
                if (faculties[0] && !specForm.faculty_id) {
                  setSpecForm((p) => ({ ...p, faculty_id: faculties[0].id }));
                }
                setShowSpecForm((v) => !v);
              }}
              className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-bold text-slate-800 dark:border-white/15 dark:bg-slate-800 dark:text-white"
            >
              {isAr ? "+ إضافة تخصص جديد" : "+ Add Specialization"}
            </button>
          </div>

          {showFacForm && (
            <form
              onSubmit={handleCreateFaculty}
              className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 text-xs sm:grid-cols-4 dark:border-white/10 dark:bg-slate-900"
            >
              <input
                required
                placeholder={isAr ? "الرمز (مثال: FAC-DENT)" : "Code (FAC-DENT)"}
                value={facForm.code}
                onChange={(e) => setFacForm({ ...facForm, code: e.target.value })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
              <input
                required
                placeholder={isAr ? "اسم الكلية بالعربية *" : "Faculty Name (AR) *"}
                value={facForm.name_ar}
                onChange={(e) => setFacForm({ ...facForm, name_ar: e.target.value })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
              <input
                required
                placeholder={isAr ? "اسم الكلية بالإنجليزية *" : "Faculty Name (EN) *"}
                value={facForm.name_en}
                onChange={(e) => setFacForm({ ...facForm, name_en: e.target.value })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
              <button type="submit" style={{ backgroundColor: "var(--brand-primary)" }} className="rounded-lg px-4 py-2 font-bold text-white">
                {isAr ? "حفظ الكلية" : "Save Faculty"}
              </button>
            </form>
          )}

          {showSpecForm && (
            <form
              onSubmit={handleCreateSpec}
              className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 text-xs sm:grid-cols-3 dark:border-white/10 dark:bg-slate-900"
            >
              <select
                required
                value={specForm.faculty_id}
                onChange={(e) => setSpecForm({ ...specForm, faculty_id: e.target.value })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
              >
                <option value="">{isAr ? "اختر الكلية *" : "Select Faculty *"}</option>
                {faculties.map((f) => (
                  <option key={f.id} value={f.id}>
                    {isAr ? f.name_ar : f.name_en}
                  </option>
                ))}
              </select>
              <input
                required
                placeholder={isAr ? "رمز التخصص (مثال: MED-LAB)" : "Code (MED-LAB)"}
                value={specForm.code}
                onChange={(e) => setSpecForm({ ...specForm, code: e.target.value })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
              <input
                required
                placeholder={isAr ? "اسم التخصص بالعربية *" : "Major Name (AR) *"}
                value={specForm.name_ar}
                onChange={(e) => setSpecForm({ ...specForm, name_ar: e.target.value })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
              <input
                required
                placeholder={isAr ? "اسم التخصص بالإنجليزية *" : "Major Name (EN) *"}
                value={specForm.name_en}
                onChange={(e) => setSpecForm({ ...specForm, name_en: e.target.value })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
              <input
                type="number"
                step="0.5"
                min={50}
                max={100}
                placeholder={isAr ? "الحد الأدنى للمعدل %" : "Min GPA %"}
                value={specForm.min_high_school_gpa}
                onChange={(e) => setSpecForm({ ...specForm, min_high_school_gpa: Number(e.target.value) })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
              <input
                type="number"
                min={30}
                max={240}
                placeholder={isAr ? "الساعات المعتمدة" : "Credit Hours"}
                value={specForm.total_credit_hours}
                onChange={(e) => setSpecForm({ ...specForm, total_credit_hours: Number(e.target.value) })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-950"
              />
              <div className="sm:col-span-2 flex flex-wrap items-center gap-3">
                <span className="font-bold">{isAr ? "الأقسام المسموحة:" : "Allowed Streams:"}</span>
                {(["SCIENTIFIC", "LITERARY", "TECHNICAL"] as HsStream[]).map((st) => (
                  <label key={st} className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={specForm.allowed_high_school_streams.includes(st)}
                      onChange={() => toggleStream(st)}
                    />
                    <span>{st}</span>
                  </label>
                ))}
              </div>
              <button type="submit" style={{ backgroundColor: "var(--brand-primary)" }} className="rounded-lg px-4 py-2 font-bold text-white">
                {isAr ? "حفظ التخصص" : "Save Specialization"}
              </button>
            </form>
          )}

          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
            <table className="min-w-full divide-y divide-slate-200 text-xs dark:divide-white/10">
              <thead className="bg-slate-50 dark:bg-slate-800/60">
                <tr>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "الكلية" : "Faculty"}</th>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "التخصص" : "Specialization"}</th>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "الحد الأدنى %" : "Min GPA"}</th>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "الأقسام المسموحة" : "Streams"}</th>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "الساعات / الرسوم" : "Credits / Fee"}</th>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "منشور إلكترونياً" : "Published"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                {specs.map((sp) => (
                  <tr key={sp.id}>
                    <td className="px-4 py-3 font-medium">{isAr ? sp.faculty_name_ar : sp.faculty_name_en}</td>
                    <td className="px-4 py-3">
                      <div className="font-bold">{isAr ? sp.name_ar : sp.name_en}</div>
                      <div className="text-[11px] text-slate-500">{sp.code}</div>
                    </td>
                    <td className="px-4 py-3 font-extrabold tabular-nums">{sp.min_high_school_gpa}%</td>
                    <td className="px-4 py-3">{sp.allowed_high_school_streams.join(", ")}</td>
                    <td className="px-4 py-3 tabular-nums">
                      {sp.total_credit_hours} cr • {sp.annual_tuition_fee.toLocaleString()}
                    </td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        disabled={busyId === sp.id}
                        onClick={() => handleTogglePublish(sp)}
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                          sp.is_published_online
                            ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                            : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                        }`}
                      >
                        {sp.is_published_online ? (isAr ? "منشور" : "Live") : isAr ? "مخفي" : "Hidden"}
                      </button>
                    </td>
                  </tr>
                ))}
                {!loading && specs.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                      {isAr ? "لا توجد تخصصات مضافة بعد." : "No specializations configured yet."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 2: ELECTRONIC ADMISSIONS QUEUE */}
      {tab === "admissions" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <input
              value={appSearch}
              onChange={(e) => setAppSearch(e.target.value)}
              placeholder={isAr ? "بحث بالاسم، رقم الاستمارة، الهاتف، أو الرقم الأكاديمي..." : "Search name, ADM ref, phone, Academic ID..."}
              className="w-72 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
            />
            <select
              value={appStatusFilter}
              onChange={(e) => setAppStatusFilter(e.target.value)}
              className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
            >
              <option value="">{isAr ? "كل الحالات" : "All Statuses"}</option>
              <option value="SUBMITTED">SUBMITTED</option>
              <option value="UNDER_REVIEW">UNDER_REVIEW</option>
              <option value="ACCEPTED">ACCEPTED</option>
              <option value="PROVISIONED_STUDENT">PROVISIONED_STUDENT</option>
              <option value="REJECTED">REJECTED</option>
            </select>
            <button
              type="button"
              onClick={() => void loadData()}
              className="rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold dark:border-slate-700 dark:bg-slate-900"
            >
              {isAr ? "تحديث" : "Refresh"}
            </button>
          </div>

          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
            <table className="min-w-full divide-y divide-slate-200 text-xs dark:divide-white/10">
              <thead className="bg-slate-50 dark:bg-slate-800/60">
                <tr>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "رقم الاستمارة" : "Ref"}</th>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "المتقدم والهاتف" : "Applicant"}</th>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "الثانوية والمعدل" : "High School & GPA"}</th>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "التخصص المطلوب" : "Specialization"}</th>
                  <th className="px-4 py-3 text-start font-bold">{isAr ? "الحالة / الرقم الأكاديمي" : "Status / Academic ID"}</th>
                  <th className="px-4 py-3 text-end font-bold">{isAr ? "إجراءات القبول" : "Actions"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                {apps.map((a) => (
                  <tr key={a.id}>
                    <td className="px-4 py-3 font-mono font-bold">{a.application_no}</td>
                    <td className="px-4 py-3">
                      <div className="font-bold">
                        {a.first_name_ar} {a.last_name_ar}
                      </div>
                      <div dir="ltr" className="text-[11px] text-slate-500">
                        {a.phone_whatsapp}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-extrabold tabular-nums">
                        {a.high_school_percentage}% • {a.high_school_stream}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {a.high_school_seat_no ? `#${a.high_school_seat_no}` : ""} {a.high_school_name || ""}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-bold">{isAr ? a.specialization_name_ar : a.specialization_name_en}</div>
                      <div className="text-[11px] text-slate-500">{a.faculty_name_ar}</div>
                    </td>
                    <td className="px-4 py-3">
                      <span className="inline-block rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-bold dark:bg-slate-800">
                        {a.status}
                      </span>
                      {a.issued_academic_no && (
                        <div dir="ltr" className="mt-1 font-mono font-extrabold text-emerald-700 dark:text-emerald-300">
                          ID: {a.issued_academic_no}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-end">
                      {a.status !== "PROVISIONED_STUDENT" && a.status !== "REJECTED" ? (
                        <div className="flex flex-wrap justify-end gap-1.5">
                          <button
                            type="button"
                            disabled={busyId === a.id}
                            onClick={() => handleAcceptAndProvision(a.id)}
                            className="rounded-lg bg-emerald-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                          >
                            {isAr ? "قبول وإصدار الرقم الأكاديمي" : "Accept & Issue Academic ID"}
                          </button>
                          <button
                            type="button"
                            disabled={busyId === a.id}
                            onClick={() => handleReviewApp(a.id, "REJECTED")}
                            className="rounded-lg border border-rose-300 px-2.5 py-1.5 text-[11px] font-bold text-rose-700 hover:bg-rose-50 dark:border-rose-700 dark:text-rose-300"
                          >
                            {isAr ? "رفض" : "Reject"}
                          </button>
                        </div>
                      ) : (
                        <span className="text-[11px] text-slate-400">—</span>
                      )}
                    </td>
                  </tr>
                ))}
                {!loading && apps.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                      {isAr ? "لا توجد طلبات قبول إلكتروني حالياً." : "No electronic admission applications found."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 3: STUDENT AFFAIRS REQUESTS & FINANCIAL CLEARANCE */}
      {tab === "affairs" && (
        <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
          <table className="min-w-full divide-y divide-slate-200 text-xs dark:divide-white/10">
            <thead className="bg-slate-50 dark:bg-slate-800/60">
              <tr>
                <th className="px-4 py-3 text-start font-bold">{isAr ? "الطالب والرقم الأكاديمي" : "Student & Academic ID"}</th>
                <th className="px-4 py-3 text-start font-bold">{isAr ? "نوع الطلب" : "Request Type"}</th>
                <th className="px-4 py-3 text-start font-bold">{isAr ? "إخلاء الطرف المالي" : "Financial Clearance"}</th>
                <th className="px-4 py-3 text-start font-bold">{isAr ? "الحالة" : "Status"}</th>
                <th className="px-4 py-3 text-end font-bold">{isAr ? "القرار والوثائق" : "Decision & PDFs"}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-white/5">
              {requests.map((r) => (
                <tr key={r.id}>
                  <td className="px-4 py-3">
                    <div className="font-bold">{isAr ? r.student_name_ar : r.student_name_en}</div>
                    <div dir="ltr" className="font-mono text-[11px] text-slate-500">
                      {r.academic_no}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="font-bold">{isAr ? r.request_label_ar : r.request_label_en}</div>
                    <div className="text-[11px] text-slate-500">{r.semester_label || ""}</div>
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                        r.financial_clearance_ok
                          ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                          : "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300"
                      }`}
                    >
                      {r.financial_clearance_ok ? (isAr ? "مُخلى مالياً ✓" : "Cleared ✓") : isAr ? "عليه مستحقات" : "Balance Due"}
                    </span>
                  </td>
                  <td className="px-4 py-3 font-bold">{r.status}</td>
                  <td className="px-4 py-3 text-end">
                    <div className="flex flex-wrap justify-end gap-1.5">
                      {r.status === "PENDING" && (
                        <>
                          <button
                            type="button"
                            disabled={busyId === r.id}
                            onClick={() => handleDecideRequest(r.id, "APPROVED")}
                            className="rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-emerald-700"
                          >
                            {isAr ? "اعتماد" : "Approve"}
                          </button>
                          <button
                            type="button"
                            disabled={busyId === r.id}
                            onClick={() => handleDecideRequest(r.id, "REJECTED")}
                            className="rounded-lg border border-rose-300 px-2.5 py-1 text-[11px] font-bold text-rose-700"
                          >
                            {isAr ? "رفض" : "Reject"}
                          </button>
                        </>
                      )}
                      <button
                        type="button"
                        onClick={() => handleDownloadStudentPdf(r.student_id, "ENROLLMENT_PROOF")}
                        className="rounded-lg border border-slate-300 px-2.5 py-1 text-[11px] font-bold hover:bg-slate-100 dark:border-slate-700"
                      >
                        {isAr ? "إفادة قيد PDF" : "Enrollment PDF"}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDownloadStudentPdf(r.student_id, "EXAM_ENTRY_CARD")}
                        className="rounded-lg border border-indigo-300 px-2.5 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-700 dark:text-indigo-300"
                      >
                        {isAr ? "بطاقة امتحان PDF" : "Exam Permit PDF"}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {!loading && requests.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-slate-500">
                    {isAr ? "لا توجد طلبات شؤون طلاب حالياً." : "No Student Affairs requests yet."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
