"use client";

import React, { useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  NextActionButton,
  NextThemeSwitcher,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";

export default function OnlineAdmissionForm() {
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const [form, setForm] = useState({
    campus_code: "MAIN",
    program_code: "GRADE_4",
    student_full_name_ar: "",
    student_full_name_en: "",
    date_of_birth: "",
    gender: "MALE" as "MALE" | "FEMALE",
    guardian_name_ar: "",
    guardian_name_en: "",
    guardian_phone: "",
    guardian_relationship: "FATHER" as "FATHER" | "MOTHER" | "GUARDIAN",
    public_zoning_code: "",
    previous_school: "",
  });
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [submittedRef, setSubmittedRef] = useState<string | null>(null);

  const [trackRef, setTrackRef] = useState("");
  const [trackPhone, setTrackPhone] = useState("");
  const [trackResult, setTrackResult] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    if (!form.student_full_name_ar.trim() || !form.student_full_name_en.trim() || !form.guardian_phone.trim()) {
      setErrorMsg(
        isAr
          ? "يرجى تعبئة اسم الطالب باللغتين ورقم هاتف ولي الأمر."
          : "Please fill in the student's bilingual name and guardian phone number.",
      );
      return;
    }

    setSubmitting(true);
    try {
      const data = await clientApiFetch<{ application_no: string }>("/api/v1/public/admissions", {
        method: "POST",
        locale,
        body: JSON.stringify(form),
      });
      setSubmittedRef(data.application_no);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to submit application.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleTrack(e: React.FormEvent) {
    e.preventDefault();
    setTrackResult(null);
    if (!trackRef.trim() || !trackPhone.trim()) return;
    try {
      const data = await clientApiFetch<{ status: string }>(
        `/api/v1/public/admissions/${encodeURIComponent(trackRef.trim())}/status?guardian_phone=${encodeURIComponent(trackPhone.trim())}`,
        { locale },
      );
      setTrackResult(
        isAr ? `حالة الطلب الحالية: ${data.status}` : `Current Application Status: ${data.status}`,
      );
    } catch (err: unknown) {
      setTrackResult(err instanceof Error ? err.message : "Application not found.");
    }
  }

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-6 py-4">
          <Link
            href="/"
            style={{ color: "var(--brand-primary)" }}
            className="text-base font-bold whitespace-nowrap"
          >
            {isAr ? brand.brand_name_ar : brand.brand_name_en}
          </Link>
          <div className="flex items-center gap-3 text-sm">
            <NextThemeSwitcher compact />
            <button
              type="button"
              onClick={toggleLocale}
              className="font-medium text-slate-600 hover:text-slate-900"
            >
              {isAr ? "English" : "العربية"}
            </button>
            <Link
              href="/login"
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="rounded-full px-4 py-2 text-xs font-semibold text-white whitespace-nowrap"
            >
              {isAr ? "بوابة الدخول" : "Portal Login"}
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto grid max-w-5xl gap-8 px-6 py-10 lg:grid-cols-12">
        <section className="rounded-lg border border-slate-200 bg-white p-6 lg:col-span-8">
          <h1
            style={{ color: "var(--brand-primary)" }}
            className="text-xl font-bold"
          >
            {isAr ? "نموذج القبول والتسجيل الإلكتروني" : "Online Student Admission Application"}
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            {isAr
              ? "أدخل بيانات الطالب وولي الأمر وسيتم إرسال رقم المتابعة فوراً."
              : "Complete student and guardian details to receive your application tracking number."}
          </p>

          {submittedRef ? (
            <div className="mt-6 rounded-lg border border-emerald-200 bg-emerald-50 p-5 text-sm text-emerald-900">
              <div className="font-bold">
                {isAr ? "تم استلام طلب الالتحاق بنجاح" : "Admission Application Submitted"}
              </div>
              <div className="mt-1 font-mono text-base font-bold tabular-nums">
                {submittedRef}
              </div>
              <p className="mt-2 text-xs text-emerald-800">
                {isAr
                  ? "يرجى الاحتفاظ برقم الطلب لمتابعة المراجعة والمقابلة."
                  : "Keep this reference number to track document review and enrollment."}
              </p>
            </div>
          ) : (
            <form onSubmit={handleSubmit} className="mt-6 space-y-5 text-sm">
              {errorMsg && (
                <div className="rounded-md border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                  {errorMsg}
                </div>
              )}

              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? "اسم الطالب الكامل (عربي) *" : "Student Full Name (Arabic) *"}
                  </label>
                  <input
                    required
                    dir="rtl"
                    value={form.student_full_name_ar}
                    onChange={(e) => setForm({ ...form, student_full_name_ar: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? "اسم الطالب الكامل (إنجليزي) *" : "Student Full Name (English) *"}
                  </label>
                  <input
                    required
                    dir="ltr"
                    value={form.student_full_name_en}
                    onChange={(e) => setForm({ ...form, student_full_name_en: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? "تاريخ الميلاد *" : "Date of Birth *"}
                  </label>
                  <input
                    required
                    type="date"
                    value={form.date_of_birth}
                    onChange={(e) => setForm({ ...form, date_of_birth: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? "الجنس" : "Gender"}
                  </label>
                  <select
                    value={form.gender}
                    onChange={(e) =>
                      setForm({ ...form, gender: e.target.value as "MALE" | "FEMALE" })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  >
                    <option value="MALE">{isAr ? "ذكر" : "Male"}</option>
                    <option value="FEMALE">{isAr ? "أنثى" : "Female"}</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? "الفرع الدراسي" : "Campus"}
                  </label>
                  <select
                    value={form.campus_code}
                    onChange={(e) => setForm({ ...form, campus_code: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  >
                    <option value="MAIN">{isAr ? "الفرع الرئيسي" : "Main Campus"}</option>
                    <option value="NORTH">{isAr ? "فرع الشمال للبنات" : "North Girls Campus"}</option>
                    <option value="STEM">{isAr ? "فرع العلوم والتقنية" : "STEM High School"}</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? "الصف / البرنامج المطلوب" : "Target Grade / Program"}
                  </label>
                  <select
                    value={form.program_code}
                    onChange={(e) => setForm({ ...form, program_code: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  >
                    <option value="GRADE_4">{isAr ? "الصف الرابع الابتدائي" : "Grade 4 Primary"}</option>
                    <option value="GRADE_7">{isAr ? "الصف السابع الأساسي" : "Grade 7 Preparatory"}</option>
                    <option value="GRADE_11">{isAr ? "الصف الثاني الثانوي" : "Grade 11 Science"}</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? "اسم ولي الأمر (عربي) *" : "Guardian Full Name (Arabic) *"}
                  </label>
                  <input
                    required
                    dir="rtl"
                    value={form.guardian_name_ar}
                    onChange={(e) => setForm({ ...form, guardian_name_ar: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr ? "رقم هاتف ولي الأمر (واتساب) *" : "Guardian Phone (WhatsApp) *"}
                  </label>
                  <input
                    required
                    dir="ltr"
                    placeholder="+967771234567"
                    value={form.guardian_phone}
                    onChange={(e) => setForm({ ...form, guardian_phone: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-xs font-semibold text-slate-700">
                    {isAr
                      ? "رمز الرقعة الجغرافية (للمدارس الحكومية - اختياري)"
                      : "Public School Zoning Code (Optional)"}
                  </label>
                  <input
                    dir="ltr"
                    placeholder="ZONE-SN-04"
                    value={form.public_zoning_code}
                    onChange={(e) => setForm({ ...form, public_zoning_code: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm"
                  />
                </div>
              </div>

              <NextActionButton
                type="submit"
                variant="primary"
                pill
                disabled={submitting}
                className="px-5 py-2.5 text-sm"
              >
                {submitting
                  ? isAr
                    ? "جارٍ إرسال الطلب..."
                    : "Submitting..."
                  : isAr
                    ? "إرسال طلب الالتحاق"
                    : "Submit Admission Application"}
              </NextActionButton>
            </form>
          )}
        </section>

        <aside className="rounded-lg border border-slate-200 bg-white p-6 lg:col-span-4 h-fit">
          <h2 className="text-base font-bold text-slate-900">
            {isAr ? "تتبع حالة طلب سابق" : "Track Existing Application"}
          </h2>
          <form onSubmit={handleTrack} className="mt-4 space-y-3 text-sm">
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {isAr ? "رقم الطلب" : "Application Reference"}
              </label>
              <input
                dir="ltr"
                placeholder="APP-2026-4F9A12"
                value={trackRef}
                onChange={(e) => setTrackRef(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {isAr ? "هاتف ولي الأمر" : "Guardian Phone"}
              </label>
              <input
                dir="ltr"
                placeholder="+967771234567"
                value={trackPhone}
                onChange={(e) => setTrackPhone(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
              />
            </div>
            <button
              type="submit"
              style={{ backgroundColor: "var(--brand-secondary)" }}
              className="w-full rounded-lg px-4 py-2 text-xs font-semibold text-white"
            >
              {isAr ? "استعلام عن الحالة" : "Check Status"}
            </button>
            {trackResult && (
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
                {trackResult}
              </div>
            )}
          </form>
        </aside>
      </main>
    </div>
  );
}
