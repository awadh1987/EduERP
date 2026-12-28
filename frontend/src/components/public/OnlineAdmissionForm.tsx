"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import { NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";

interface CatalogCampus {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
}

interface CatalogProgram {
  id: string;
  campus_id: string;
  code: string;
  name_en: string;
  name_ar: string;
}

interface AdmissionsCatalog {
  tenant_slug: string;
  institution_sector: "PRIVATE" | "PUBLIC";
  admissions_open: boolean;
  campuses: CatalogCampus[];
  programs: CatalogProgram[];
  academic_years: Array<{ id: string; code: string; name_en: string; name_ar: string; is_current: boolean }>;
}

export default function OnlineAdmissionForm() {
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const [catalog, setCatalog] = useState<AdmissionsCatalog | null>(null);
  const [loadingCatalog, setLoadingCatalog] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  const initialAdmissionForm = useMemo(
    () => ({
      campus_id: "",
      target_program_grade_id: "",
      student_name_ar: "",
      student_name_en: "",
      date_of_birth: "",
      gender: "MALE" as "MALE" | "FEMALE",
      guardian_name_ar: "",
      guardian_name_en: "",
      guardian_phone: "",
      guardian_relationship: "FATHER" as "FATHER" | "MOTHER" | "GUARDIAN" | "SPONSOR",
      public_zoning_code: "",
    }),
    [],
  );
  const admissionDraft = usePersistedFormDraft(
    "public_online_admission",
    initialAdmissionForm,
    {
      tenantSlug: brand.slug || undefined,
      userId: "public",
    },
  );
  const form = admissionDraft.values;
  const setForm = admissionDraft.setValues;

  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [submittedResult, setSubmittedResult] = useState<{
    application_no: string;
    status: string;
    status_tracking_token?: string;
  } | null>(null);

  const [trackRef, setTrackRef] = useState("");
  const [trackPhone, setTrackPhone] = useState("");
  const [trackResult, setTrackResult] = useState<Record<string, unknown> | null>(null);
  const [trackError, setTrackError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    clientApiFetch<AdmissionsCatalog>("/api/v1/public/admissions/catalog", { locale })
      .then((cat) => {
        if (!active) return;
        setCatalog(cat);
        const firstCampus = cat.campuses[0]?.id || "";
        const matchingPrograms = cat.programs.filter((p) => p.campus_id === firstCampus);
        setForm((prev) => ({
          ...prev,
          campus_id: prev.campus_id || firstCampus,
          target_program_grade_id: prev.target_program_grade_id || matchingPrograms[0]?.id || cat.programs[0]?.id || "",
        }));
      })
      .catch((err: unknown) => {
        if (active) setCatalogError(err instanceof Error ? err.message : "Unable to load admissions catalog.");
      })
      .finally(() => {
        if (active) setLoadingCatalog(false);
      });
    return () => {
      active = false;
    };
  }, [locale]);

  const campusPrograms = (catalog?.programs || []).filter(
    (p) => !form.campus_id || p.campus_id === form.campus_id,
  );

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    if (!form.campus_id || !form.target_program_grade_id) {
      setErrorMsg(
        isAr
          ? "يرجى اختيار الفرع والصف الدراسي المتاح."
          : "Please select an available campus and grade/program.",
      );
      return;
    }
    setSubmitting(true);
    try {
      const res = await clientApiFetch<{
        application_no: string;
        status: string;
        status_tracking_token?: string;
      }>("/api/v1/public/admissions", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: form.campus_id,
          target_program_grade_id: form.target_program_grade_id,
          student_name_en: form.student_name_en.trim(),
          student_name_ar: form.student_name_ar.trim(),
          date_of_birth: form.date_of_birth,
          gender: form.gender,
          guardian_info: {
            full_name_en: form.guardian_name_en.trim() || form.guardian_name_ar.trim(),
            full_name_ar: form.guardian_name_ar.trim() || form.guardian_name_en.trim(),
            phone_primary: form.guardian_phone.trim(),
            relationship: form.guardian_relationship,
          },
          public_zoning_code: form.public_zoning_code.trim() || null,
        }),
      });
      setSubmittedResult(res);
      admissionDraft.clearDraft({
        ...initialAdmissionForm,
        campus_id: form.campus_id,
        target_program_grade_id: form.target_program_grade_id,
      });
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit application.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleTrack(e: React.FormEvent) {
    e.preventDefault();
    setTrackError(null);
    setTrackResult(null);
    try {
      const data = await clientApiFetch<Record<string, unknown>>(
        `/api/v1/public/admissions/${encodeURIComponent(trackRef.trim())}/status?guardian_phone=${encodeURIComponent(trackPhone.trim())}`,
        { locale },
      );
      setTrackResult(data);
    } catch (err: unknown) {
      setTrackError(
        err instanceof Error
          ? err.message
          : isAr
            ? "لم يتم العثور على الطلب. تأكد من الرقم وهاتف ولي الأمر."
            : "Application not found. Check reference number and phone.",
      );
    }
  }

  const displayName = isAr ? brand.brand_name_ar : brand.brand_name_en;

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="border-b border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-4">
          <Link href="/" style={{ color: "var(--brand-primary)" }} className="text-base font-bold">
            {displayName}
          </Link>
          <div className="flex items-center gap-3 text-xs">
            <NextThemeSwitcher compact />
            <button type="button" onClick={toggleLocale} className="font-semibold text-slate-600 hover:underline dark:text-slate-300">
              {isAr ? "English" : "العربية"}
            </button>
            <Link href="/login" className="rounded-lg border border-slate-200 px-3 py-1.5 font-semibold dark:border-white/10">
              {isAr ? "تسجيل الدخول" : "Sign In"}
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto grid max-w-5xl gap-8 px-6 py-10 lg:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-6 dark:border-white/10 dark:bg-slate-900 lg:col-span-2">
          <h1 style={{ color: "var(--brand-primary)" }} className="text-xl font-bold">
            {isAr ? "تقديم طلب التحاق إلكتروني" : "Online Student Admission Application"}
          </h1>
          <p className="mt-1 text-xs text-slate-500">
            {isAr
              ? "يتم حفظ الطلب مباشرة في سجل القبول والتسجيل للمدرسة وإصدار رقم مرجعي فوري."
              : "Applications are persisted directly to the school registrar queue with an instant reference number."}
          </p>

          {loadingCatalog ? (
            <div className="mt-6 rounded-lg border p-6 text-center text-xs text-slate-500">
              {isAr ? "جاري تحميل الفروع والصفوف المتاحة..." : "Loading campuses and grades..."}
            </div>
          ) : catalogError ? (
            <div className="mt-6 rounded-lg border border-rose-200 bg-rose-50 p-4 text-xs text-rose-700">
              {catalogError}
            </div>
          ) : catalog && !catalog.admissions_open ? (
            <div className="mt-6 rounded-lg border border-amber-200 bg-amber-50 p-4 text-xs font-semibold text-amber-900">
              {isAr ? "باب القبول الإلكتروني مغلق حالياً لهذه المدرسة." : "Online admissions are currently closed."}
            </div>
          ) : submittedResult ? (
            <div className="mt-6 space-y-3 rounded-xl border border-emerald-200 bg-emerald-50 p-5 text-sm text-emerald-900">
              <div className="font-bold">
                {isAr ? "تم استلام طلب الالتحاق بنجاح!" : "Admission Application Submitted!"}
              </div>
              <div>
                {isAr ? "رقم الطلب المرجعي:" : "Application Reference No:"}{" "}
                <strong className="font-mono">{submittedResult.application_no}</strong>
              </div>
              <div>
                {isAr ? "الحالة الحالية:" : "Status:"} <strong>{submittedResult.status}</strong>
              </div>
              {submittedResult.status_tracking_token && (
                <div>
                  <Link
                    href={`/apply/status/${encodeURIComponent(submittedResult.status_tracking_token)}`}
                    className="inline-block rounded-lg bg-emerald-700 px-4 py-2 text-xs font-bold text-white hover:opacity-90"
                  >
                    {isAr ? "متابعة حالة الطلب عبر الرابط المباشر" : "Open Live Status Tracker"}
                  </Link>
                </div>
              )}
              <button
                type="button"
                onClick={() => setSubmittedResult(null)}
                className="text-xs font-semibold underline"
              >
                {isAr ? "تقديم طلب آخر" : "Submit another application"}
              </button>
            </div>
          ) : (
            <form onSubmit={handleSubmit} className="mt-6 space-y-4 text-sm">
              <DraftStatusBar
                isAr={isAr}
                hasRestoredDraft={admissionDraft.hasRestoredDraft}
                isDirty={admissionDraft.isDirty}
                lastSavedAt={admissionDraft.lastSavedAt}
                onReset={() =>
                  admissionDraft.clearDraft({
                    ...initialAdmissionForm,
                    campus_id: catalog?.campuses[0]?.id || "",
                    target_program_grade_id: catalog?.programs[0]?.id || "",
                  })
                }
              />
              {errorMsg && (
                <div dir="auto" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                  {errorMsg}
                </div>
              )}

              {catalog && catalog.programs.length === 0 && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
                  {isAr
                    ? "لم تقم المدرسة بعد بإضافة الصفوف الدراسية في الإعدادات الأكاديمية."
                    : "This school has not published academic grades/programs yet."}
                </div>
              )}

              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="apply-campus-id" className="block text-xs font-semibold">{isAr ? "الفرع الدراسي" : "Campus"}</label>
                  <select
                    id="apply-campus-id"
                    name="campus_id"
                    required
                    value={form.campus_id}
                    onChange={(e) => {
                      const cid = e.target.value;
                      const progs = (catalog?.programs || []).filter((p) => p.campus_id === cid);
                      setForm({
                        ...form,
                        campus_id: cid,
                        target_program_grade_id: progs[0]?.id || "",
                      });
                    }}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  >
                    {(catalog?.campuses || []).map((c) => (
                      <option key={c.id} value={c.id}>
                        {isAr ? c.name_ar : c.name_en} ({c.code})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="apply-program-id" className="block text-xs font-semibold">{isAr ? "الصف / البرنامج المطلوب" : "Target Grade / Program"}</label>
                  <select
                    id="apply-program-id"
                    name="target_program_grade_id"
                    required
                    value={form.target_program_grade_id}
                    onChange={(e) => setForm({ ...form, target_program_grade_id: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="">{isAr ? "-- اختر الصف --" : "-- Select Grade --"}</option>
                    {campusPrograms.map((p) => (
                      <option key={p.id} value={p.id}>
                        {isAr ? p.name_ar : p.name_en} ({p.code})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="apply-student-name-ar" className="block text-xs font-semibold">{isAr ? "اسم الطالب الرباعي (عربي)" : "Student Full Name (Arabic)"}</label>
                  <input
                    id="apply-student-name-ar"
                    name="student_name_ar"
                    autoComplete="name"
                    required
                    dir="rtl"
                    value={form.student_name_ar}
                    onChange={(e) => setForm({ ...form, student_name_ar: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-student-name-en" className="block text-xs font-semibold">{isAr ? "اسم الطالب (إنجليزي)" : "Student Full Name (English)"}</label>
                  <input
                    id="apply-student-name-en"
                    name="student_name_en"
                    autoComplete="name"
                    required
                    dir="ltr"
                    value={form.student_name_en}
                    onChange={(e) => setForm({ ...form, student_name_en: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-date-of-birth" className="block text-xs font-semibold">{isAr ? "تاريخ الميلاد" : "Date of Birth"}</label>
                  <input
                    id="apply-date-of-birth"
                    name="date_of_birth"
                    autoComplete="bday"
                    required
                    type="date"
                    value={form.date_of_birth}
                    onChange={(e) => setForm({ ...form, date_of_birth: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-gender" className="block text-xs font-semibold">{isAr ? "الجنس" : "Gender"}</label>
                  <select
                    id="apply-gender"
                    name="gender"
                    value={form.gender}
                    onChange={(e) => setForm({ ...form, gender: e.target.value as "MALE" | "FEMALE" })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="MALE">{isAr ? "ذكر" : "Male"}</option>
                    <option value="FEMALE">{isAr ? "أنثى" : "Female"}</option>
                  </select>
                </div>

                <div>
                  <label htmlFor="apply-guardian-name-ar" className="block text-xs font-semibold">{isAr ? "اسم ولي الأمر (عربي)" : "Guardian Full Name (Arabic)"}</label>
                  <input
                    id="apply-guardian-name-ar"
                    name="guardian_name_ar"
                    autoComplete="name"
                    required
                    dir="rtl"
                    value={form.guardian_name_ar}
                    onChange={(e) => setForm({ ...form, guardian_name_ar: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-guardian-name-en" className="block text-xs font-semibold">{isAr ? "اسم ولي الأمر (إنجليزي)" : "Guardian Full Name (English)"}</label>
                  <input
                    id="apply-guardian-name-en"
                    name="guardian_name_en"
                    autoComplete="name"
                    required
                    dir="ltr"
                    value={form.guardian_name_en}
                    onChange={(e) => setForm({ ...form, guardian_name_en: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-guardian-phone" className="block text-xs font-semibold">{isAr ? "رقم هاتف ولي الأمر" : "Guardian Phone"}</label>
                  <input
                    id="apply-guardian-phone"
                    name="guardian_phone"
                    type="tel"
                    autoComplete="tel"
                    required
                    dir="ltr"
                    value={form.guardian_phone}
                    onChange={(e) => setForm({ ...form, guardian_phone: e.target.value })}
                    placeholder="+967 77..."
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>

                <div>
                  <label htmlFor="apply-guardian-relationship" className="block text-xs font-semibold">{isAr ? "صلة القرابة" : "Relationship"}</label>
                  <select
                    id="apply-guardian-relationship"
                    name="guardian_relationship"
                    value={form.guardian_relationship}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        guardian_relationship: e.target.value as "FATHER" | "MOTHER" | "GUARDIAN" | "SPONSOR",
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  >
                    <option value="FATHER">{isAr ? "الأب" : "Father"}</option>
                    <option value="MOTHER">{isAr ? "الأم" : "Mother"}</option>
                    <option value="GUARDIAN">{isAr ? "ولي أمر" : "Guardian"}</option>
                    <option value="SPONSOR">{isAr ? "كفيل" : "Sponsor"}</option>
                  </select>
                </div>
              </div>

              {catalog?.institution_sector === "PUBLIC" && (
                <div>
                  <label htmlFor="apply-zoning-code" className="block text-xs font-semibold">
                    {isAr ? "رمز التوزيع الجغرافي (للمدارس الحكومية)" : "Public Catchment Zoning Code"}
                  </label>
                  <input
                    id="apply-zoning-code"
                    name="public_zoning_code"
                    required
                    dir="ltr"
                    value={form.public_zoning_code}
                    onChange={(e) => setForm({ ...form, public_zoning_code: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>
              )}

              <button
                type="submit"
                disabled={submitting || campusPrograms.length === 0}
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="w-full rounded-full py-2.5 text-sm font-bold text-white hover:opacity-90 disabled:opacity-50"
              >
                {submitting
                  ? isAr
                    ? "جاري إرسال الطلب..."
                    : "Submitting..."
                  : isAr
                    ? "إرسال طلب الالتحاق"
                    : "Submit Admission Application"}
              </button>
            </form>
          )}
        </div>

        {/* Track Existing Application */}
        <aside className="h-fit rounded-xl border border-slate-200 bg-white p-6 dark:border-white/10 dark:bg-slate-900">
          <h2 className="text-base font-bold">{isAr ? "متابعة حالة طلب سابق" : "Track Existing Application"}</h2>
          <form onSubmit={handleTrack} className="mt-4 space-y-3 text-xs">
            <input
              id="apply-track-ref"
              name="application_no"
              required
              dir="ltr"
              value={trackRef}
              onChange={(e) => setTrackRef(e.target.value)}
              placeholder="APP-2026-XXXXXX"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
            <input
              id="apply-track-phone"
              name="guardian_phone"
              type="tel"
              autoComplete="tel"
              required
              dir="ltr"
              value={trackPhone}
              onChange={(e) => setTrackPhone(e.target.value)}
              placeholder="+967 77..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
            <button
              type="submit"
              className="w-full rounded-lg bg-slate-900 py-2 font-semibold text-white hover:opacity-90 dark:bg-indigo-600"
            >
              {isAr ? "استعلام عن الحالة" : "Check Status"}
            </button>
          </form>

          {trackError && (
            <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
              {trackError}
            </div>
          )}

          {trackResult && (
            <div className="mt-4 space-y-1.5 rounded-lg border border-indigo-200 bg-indigo-50 p-3 text-xs text-indigo-950">
              <div className="font-mono font-bold">{String(trackResult.application_no || trackRef)}</div>
              <div>
                {isAr ? "الطالب:" : "Student:"}{" "}
                <strong>{String(isAr ? trackResult.student_name_ar : trackResult.student_name_en)}</strong>
              </div>
              <div>
                {isAr ? "الحالة:" : "Status:"} <strong>{String(trackResult.status)}</strong>
              </div>
            </div>
          )}
        </aside>
      </main>
    </div>
  );
}
