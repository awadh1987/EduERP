"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface EarnedCredential {
  id: string;
  verification_code: string;
  credential_kind: string;
  holder_full_name: string;
  title_ar: string;
  title_en: string;
  score_percent?: number | null;
  total_hours?: number | null;
  status: string;
  issued_at: string;
  verify_url: string;
  linkedin_add_url: string;
  pdf_url_ar: string;
  pdf_url_en: string;
}

interface ProgramCourseProgress {
  lms_course_id: string;
  code: string;
  title_ar: string;
  title_en: string;
  estimated_hours: number;
  sort_order: number;
  is_required: boolean;
  progress_percent: number;
  completed: boolean;
  score_percent?: number | null;
  course_credential?: EarnedCredential | null;
}

interface StackableProgramProgress {
  id: string;
  code: string;
  program_type: string;
  title_ar: string;
  title_en: string;
  description_ar?: string | null;
  description_en?: string | null;
  estimated_total_hours: number;
  include_confirmation_letter: boolean;
  completed_required_count: number;
  total_required_count: number;
  progress_percent: number;
  unlocked: boolean;
  courses: ProgramCourseProgress[];
  program_credential?: EarnedCredential | null;
  confirmation_letter?: EarnedCredential | null;
}

interface MyCredentialsResponse {
  holder: {
    user_id: string;
    full_name_en: string;
    full_name_ar: string;
    canonical_full_name: string;
    email?: string | null;
  };
  credentials: EarnedCredential[];
  programs: StackableProgramProgress[];
}

export default function PortalStackableCredentialsTab({
  onOpenCourseInLms,
}: {
  onOpenCourseInLms?: (courseId: string) => void;
}) {
  const { locale, isAr } = useLocale();
  const [data, setData] = useState<MyCredentialsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [reconciling, setReconciling] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [copiedCode, setCopiedCode] = useState<string | null>(null);

  // Inline Name-Correction Helper
  const [editNameOpen, setEditNameOpen] = useState(false);
  const [nameArInput, setNameArInput] = useState("");
  const [nameEnInput, setNameEnInput] = useState("");
  const [savingName, setSavingName] = useState(false);

  const loadMyCredentials = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<MyCredentialsResponse>("/api/v1/credentials/my", { locale });
      setData(res);
      setNameArInput(res.holder?.full_name_ar || "");
      setNameEnInput(res.holder?.full_name_en || "");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load credentials.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    void loadMyCredentials();
  }, [loadMyCredentials]);

  async function handleReconcile() {
    setReconciling(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{ newly_issued?: EarnedCredential[] }>(
        "/api/v1/credentials/reconcile-my-stack",
        { method: "POST", locale },
      );
      const added = res.newly_issued?.length || 0;
      setNotice(
        added > 0
          ? isAr
            ? `🎉 تم إصدار ${added} شهادة / وثيقة جديدة بناءً على مقرراتك المكتملة!`
            : `🎉 Issued ${added} new credential(s) from your completed courses!`
          : isAr
            ? "تم فحص جميع مقرراتك — محفظة شهاداتك محدثة بالكامل."
            : "All completed courses checked — your credentials wallet is up to date.",
      );
      await loadMyCredentials();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Sync failed.");
    } finally {
      setReconciling(false);
    }
  }

  async function handleSaveNameCorrection(e: React.FormEvent) {
    e.preventDefault();
    setSavingName(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/auth/me/profile", {
        method: "PATCH",
        locale,
        body: JSON.stringify({
          full_name_ar: nameArInput.trim() || undefined,
          full_name_en: nameEnInput.trim() || undefined,
        }),
      });
      setNotice(
        isAr
          ? "✓ تم تحديث اسمك الرسمي! يمكنك الآن إعادة تحميل أي شهادة PDF بالاسم المصحّح مع الحفاظ على نفس رقم التحقق."
          : "✓ Profile name updated! Re-downloading any certificate PDF will immediately print your corrected name while preserving the exact same Verification ID.",
      );
      setEditNameOpen(false);
      await loadMyCredentials();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update profile name.");
    } finally {
      setSavingName(false);
    }
  }

  function copyCode(code: string) {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(code);
      setCopiedCode(code);
      window.setTimeout(() => setCopiedCode(null), 2000);
    }
  }

  if (loading) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
        {isAr ? "جاري تحميل محفظة الشهادات والبرامج التراكمية..." : "Loading your stackable programs & certificates..."}
      </div>
    );
  }

  const programs = data?.programs || [];
  const credentials = data?.credentials || [];

  return (
    <div className="space-y-6 text-xs">
      {/* Header & Retroactive Sync CTA */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-indigo-200 bg-gradient-to-r from-indigo-50 via-white to-amber-50 p-5 dark:border-indigo-500/30 dark:from-indigo-950/40 dark:via-slate-900 dark:to-amber-950/30">
        <div>
          <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
            🎓 {isAr ? "الشهادات والبرامج التراكمية" : "My Stackable Programs & Certificates"}
          </h2>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
            {isAr
              ? "كل مقرر تنجزه يُحتسب تلقائياً في جميع البرامج التراكمية والماجستير المهني المصغر بأي ترتيب — مع شهادات PDF موثّقة وخطابات تأكيد موقّعة."
              : "Every mastered course automatically stacks toward Mini-MBA & Executive programs in any order—unlocking signed PDF certificates and Confirmation Letters."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleReconcile}
            disabled={reconciling}
            className="rounded-xl bg-indigo-600 px-4 py-2 font-extrabold text-white hover:bg-indigo-500 disabled:opacity-60"
          >
            {reconciling
              ? isAr
                ? "جاري الفحص..."
                : "Checking..."
              : isAr
                ? "↻ فحص وتحديث الاستحقاق التراكمي"
                : "↻ Check Retroactive Progress"}
          </button>
          <Link
            href="/verify"
            target="_blank"
            className="rounded-xl border border-slate-300 bg-white px-3.5 py-2 font-bold text-slate-700 hover:bg-slate-50 dark:border-white/15 dark:bg-slate-800 dark:text-slate-200"
          >
            {isAr ? "بوابة التحقق /verify" : "Public /verify"}
          </Link>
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

      {/* 1. Stackable Programs Progress */}
      <section className="space-y-3">
        <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
          {isAr ? "مسارات البرامج التراكمية النشطة" : "Active Stackable Program Pathways"}
        </h3>
        {programs.length === 0 ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-6 text-center text-slate-500 dark:border-white/10 dark:bg-slate-900">
            {isAr ? "لا توجد برامج تراكمية مفعّلة حالياً." : "No active stackable programs available yet."}
          </div>
        ) : (
          <div className="space-y-4">
            {programs.map((prog) => (
              <div
                key={prog.id}
                className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 shadow-2xs dark:border-white/10 dark:bg-slate-900"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <span className="inline-block rounded-full bg-amber-100 px-2.5 py-0.5 font-mono text-[10px] font-extrabold text-amber-900 dark:bg-amber-950/60 dark:text-amber-300">
                      {prog.program_type} · {prog.code}
                    </span>
                    <h4 className="mt-1.5 text-base font-extrabold text-slate-900 dark:text-white">
                      {isAr ? prog.title_ar : prog.title_en}
                    </h4>
                    {(prog.description_ar || prog.description_en) && (
                      <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                        {isAr ? prog.description_ar || prog.description_en : prog.description_en || prog.description_ar}
                      </p>
                    )}
                  </div>

                  <div className="text-end">
                    <div className="text-sm font-extrabold text-emerald-700 dark:text-emerald-400">
                      {prog.completed_required_count} / {prog.total_required_count}{" "}
                      {isAr ? "مقررات مكتملة" : "Courses Completed"}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {prog.estimated_total_hours}h · {prog.progress_percent}%
                    </div>
                  </div>
                </div>

                {/* Progress Bar */}
                <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                  <div
                    className={`h-full transition-all ${prog.unlocked ? "bg-amber-500" : "bg-emerald-500"}`}
                    style={{ width: `${prog.progress_percent}%` }}
                  />
                </div>

                {/* Constituent Courses Grid */}
                <div className="grid gap-2.5 md:grid-cols-2">
                  {prog.courses.map((c) => (
                    <div
                      key={c.lms_course_id}
                      className={`flex items-center justify-between gap-3 rounded-xl border p-3 ${
                        c.completed
                          ? "border-emerald-300 bg-emerald-50/50 dark:border-emerald-700/50 dark:bg-emerald-950/20"
                          : "border-slate-200 bg-slate-50/70 dark:border-white/10 dark:bg-slate-800/40"
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="font-bold text-slate-900 dark:text-white">
                          {c.sort_order}. {isAr ? c.title_ar : c.title_en}
                        </div>
                        <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                          {c.estimated_hours}h ·{" "}
                          {c.completed
                            ? isAr
                              ? `✓ مجتاز (${c.score_percent ?? 100}%)`
                              : `✓ Passed (${c.score_percent ?? 100}%)`
                            : isAr
                              ? `قيد الدراسة (${c.progress_percent}%)`
                              : `In Progress (${c.progress_percent}%)`}
                        </div>
                      </div>
                      {c.completed && c.course_credential ? (
                        <a
                          href={isAr ? c.course_credential.pdf_url_ar : c.course_credential.pdf_url_en}
                          target="_blank"
                          rel="noreferrer"
                          className="shrink-0 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-emerald-500"
                        >
                          PDF
                        </a>
                      ) : onOpenCourseInLms ? (
                        <button
                          type="button"
                          onClick={() => onOpenCourseInLms(c.lms_course_id)}
                          className="shrink-0 rounded-lg border border-indigo-300 bg-white px-2.5 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-700 dark:bg-slate-900 dark:text-indigo-300"
                        >
                          {isAr ? "ابدأ المقرر" : "Open Course"}
                        </button>
                      ) : null}
                    </div>
                  ))}
                </div>

                {/* Unlocked Program Celebration Strip */}
                {prog.unlocked && prog.program_credential && (
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-400 bg-amber-50 p-4 dark:border-amber-500/50 dark:bg-amber-950/30">
                    <div>
                      <div className="font-extrabold text-amber-900 dark:text-amber-200">
                        🏆{" "}
                        {isAr
                          ? `تم فتح شهادة البرنامج! رقم التحقق: ${prog.program_credential.verification_code}`
                          : `Program Credential Unlocked! ID: ${prog.program_credential.verification_code}`}
                      </div>
                      <div className="mt-0.5 text-[11px] text-amber-800/80 dark:text-amber-300/80">
                        {isAr
                          ? "شهادة البرنامج الذهبية وخطاب التأكيد الرسمي الموقّع بالدرجات جاهزان للتحميل."
                          : "Your executive Program Certificate and Signed Confirmation Letter are ready."}
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <a
                        href={isAr ? prog.program_credential.pdf_url_ar : prog.program_credential.pdf_url_en}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg bg-amber-600 px-3 py-1.5 font-extrabold text-white hover:bg-amber-500"
                      >
                        📄 {isAr ? "شهادة البرنامج PDF" : "Program Cert PDF"}
                      </a>
                      {prog.confirmation_letter && (
                        <a
                          href={isAr ? prog.confirmation_letter.pdf_url_ar : prog.confirmation_letter.pdf_url_en}
                          target="_blank"
                          rel="noreferrer"
                          className="rounded-lg bg-emerald-600 px-3 py-1.5 font-extrabold text-white hover:bg-emerald-500"
                        >
                          📜 {isAr ? "خطاب التأكيد PDF" : "Confirmation Letter PDF"}
                        </a>
                      )}
                      <a
                        href={prog.program_credential.linkedin_add_url}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-lg bg-[#0A66C2] px-3 py-1.5 font-extrabold text-white hover:opacity-90"
                      >
                        in · LinkedIn
                      </a>
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 2. Earned Credentials Wallet */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
            {isAr ? `محفظة الشهادات والوثائق المكتسبة (${credentials.length})` : `Earned Credentials Wallet (${credentials.length})`}
          </h3>
          <button
            type="button"
            onClick={() => setEditNameOpen((v) => !v)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[11px] font-bold text-slate-700 hover:bg-slate-50 dark:border-white/15 dark:bg-slate-800 dark:text-slate-200"
          >
            ✏️ {isAr ? "تصحيح الاسم في الشهادة" : "Update Profile Name for Certificate"}
          </button>
        </div>

        {/* Inline Name-Correction Helper Box */}
        {editNameOpen && (
          <form
            onSubmit={handleSaveNameCorrection}
            className="rounded-2xl border border-indigo-200 bg-indigo-50/60 p-4 space-y-3 dark:border-indigo-700/50 dark:bg-indigo-950/30"
          >
            <div className="text-xs font-bold text-indigo-900 dark:text-indigo-200">
              {isAr
                ? "تصحيح تهجئة اسمك الرسمي على الشهادات (مع الحفاظ التلقائي على نفس رقم التحقق ورمز QR)"
                : "Correct your official name spelling on certificates (preserves your exact Verification ID & QR code)"}
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="font-semibold">{isAr ? "الاسم الكامل بالعربية" : "Full Name (Arabic)"}</span>
                <input
                  value={nameArInput}
                  onChange={(e) => setNameArInput(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-900"
                />
              </label>
              <label className="space-y-1">
                <span className="font-semibold">{isAr ? "الاسم الكامل بالإنجليزية" : "Full Name (English)"}</span>
                <input
                  value={nameEnInput}
                  onChange={(e) => setNameEnInput(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-900"
                />
              </label>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Link href="/profile" className="text-[11px] font-bold text-indigo-700 underline dark:text-indigo-300">
                {isAr ? "أو افتح صفحة الملف الشخصي الكاملة" : "Or open full Profile Settings"}
              </Link>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setEditNameOpen(false)}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-bold dark:border-white/15 dark:bg-slate-800"
                >
                  {isAr ? "إلغاء" : "Cancel"}
                </button>
                <button
                  type="submit"
                  disabled={savingName}
                  className="rounded-lg bg-indigo-600 px-4 py-1.5 font-extrabold text-white hover:bg-indigo-500 disabled:opacity-60"
                >
                  {savingName ? "..." : isAr ? "حفظ الاسم المصحّح" : "Save Corrected Name"}
                </button>
              </div>
            </div>
          </form>
        )}

        {credentials.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-slate-500 dark:border-white/15 dark:bg-slate-900">
            {isAr
              ? "اجتز اختبار الإتقان النهائي في أي مقرر لإصدار أول شهادة موثّقة تلقائياً."
              : "Pass any course Mastery Final Quiz to automatically receive your first verifiable certificate."}
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {credentials.map((cred) => (
              <article
                key={cred.id}
                className="rounded-2xl border border-slate-200 bg-white p-4 space-y-3 shadow-2xs dark:border-white/10 dark:bg-slate-900"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-mono text-[10px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                      {cred.credential_kind}
                    </span>
                    <h4 className="mt-1.5 text-sm font-extrabold text-slate-900 dark:text-white">
                      {isAr ? cred.title_ar : cred.title_en}
                    </h4>
                    <div className="text-[11px] text-slate-500">
                      {cred.holder_full_name} · {cred.issued_at.slice(0, 10)}
                      {cred.score_percent != null ? ` · ${cred.score_percent}%` : ""}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => copyCode(cred.verification_code)}
                    className="shrink-0 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 font-mono text-[11px] font-extrabold text-indigo-800 hover:bg-indigo-100 dark:border-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-300"
                    title={isAr ? "نسخ رقم التحقق" : "Copy Verification ID"}
                  >
                    {copiedCode === cred.verification_code ? "✓ Copied" : cred.verification_code}
                  </button>
                </div>

                <div className="flex flex-wrap gap-1.5 pt-1">
                  <a
                    href={cred.pdf_url_ar}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-lg bg-slate-900 px-3 py-1.5 font-bold text-white hover:opacity-90 dark:bg-indigo-600"
                  >
                    📄 PDF عربي
                  </a>
                  <a
                    href={cred.pdf_url_en}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-bold text-slate-800 hover:bg-slate-50 dark:border-white/15 dark:bg-slate-800 dark:text-slate-200"
                  >
                    📄 PDF EN
                  </a>
                  <a
                    href={`/verify?code=${encodeURIComponent(cred.verification_code)}`}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 font-bold text-emerald-800 hover:bg-emerald-100 dark:border-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300"
                  >
                    🔍 {isAr ? "معاينة التحقق" : "Verify Link"}
                  </a>
                  {cred.status === "VALID" && (
                    <a
                      href={cred.linkedin_add_url}
                      target="_blank"
                      rel="noreferrer"
                      className="rounded-lg bg-[#0A66C2] px-3 py-1.5 font-bold text-white hover:opacity-90"
                    >
                      in · {isAr ? "إضافة إلى LinkedIn" : "Add to LinkedIn"}
                    </a>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
