"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { clientApiFetch, sanitizePublicAssetUrl } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface CourseBreakdownItem {
  lms_course_id?: string;
  code?: string;
  title_ar?: string;
  title_en?: string;
  hours?: number;
  score_percent?: number;
  completed_at?: string;
}

interface VerifiedCredentialRecord {
  id: string;
  verification_code: string;
  credential_kind: string;
  holder_full_name: string;
  holder_email_masked?: string | null;
  title_ar: string;
  title_en: string;
  score_percent?: number | null;
  total_hours?: number | null;
  cefr_level?: string | null;
  course_breakdown_json?: CourseBreakdownItem[];
  issued_at: string;
  revoked_at?: string | null;
  revoke_reason?: string | null;
  status: "VALID" | "REVOKED" | string;
  signature_valid: boolean;
  verified: boolean;
  verify_url: string;
  linkedin_add_url: string;
  openbadge_url: string;
  tenant_slug: string;
  institution_name_en: string;
  institution_name_ar: string;
  institution_logo_url?: string | null;
}

interface VerifyApiResponse {
  lookup_mode: "CODE" | "EMAIL";
  query: string;
  status: "VALID" | "REVOKED" | "NOT_FOUND";
  verified: boolean;
  signature_valid: boolean;
  total_matches: number;
  credential: VerifiedCredentialRecord | null;
  matches: VerifiedCredentialRecord[];
}

const KIND_LABELS: Record<string, { ar: string; en: string; cls: string }> = {
  COURSE_CERT: {
    ar: "شهادة إتقان مقرر",
    en: "Course Mastery Certificate",
    cls: "bg-indigo-100 text-indigo-800 border-indigo-200 dark:bg-indigo-950/60 dark:text-indigo-200 dark:border-indigo-800",
  },
  PROGRAM_CERT: {
    ar: "شهادة برنامج تراكمي / Mini-MBA",
    en: "Stackable Program Certificate",
    cls: "bg-amber-100 text-amber-900 border-amber-300 dark:bg-amber-950/60 dark:text-amber-200 dark:border-amber-700",
  },
  MASTER_TRACK_CERT: {
    ar: "شهادة ماجستير تنفيذي",
    en: "Executive Master Track Certificate",
    cls: "bg-amber-100 text-amber-900 border-amber-300 dark:bg-amber-950/60 dark:text-amber-200 dark:border-amber-700",
  },
  CONFIRMATION_LETTER: {
    ar: "خطاب تأكيد رسمي بالدرجات",
    en: "Signed Letter of Confirmation",
    cls: "bg-emerald-100 text-emerald-900 border-emerald-300 dark:bg-emerald-950/60 dark:text-emerald-200 dark:border-emerald-700",
  },
  CEFR_LANGUAGE_CERT: {
    ar: "شهادة مستوى لغة (CEFR)",
    en: "CEFR Language Certificate",
    cls: "bg-sky-100 text-sky-900 border-sky-300 dark:bg-sky-950/60 dark:text-sky-200 dark:border-sky-700",
  },
};

export default function PublicCredentialVerifier() {
  const searchParams = useSearchParams();
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();

  const initialQuery =
    searchParams.get("code") ||
    searchParams.get("query") ||
    searchParams.get("email") ||
    "";

  const [queryInput, setQueryInput] = useState(initialQuery);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<VerifyApiResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [copiedCode, setCopiedCode] = useState<string | null>(null);

  const runVerification = useCallback(
    async (raw: string) => {
      const cleaned = raw.trim();
      if (!cleaned) return;
      setLoading(true);
      setErrorMsg(null);
      try {
        const qs = new URLSearchParams({ query: cleaned });
        const data = await clientApiFetch<VerifyApiResponse>(
          `/api/v1/public/credentials/verify?${qs.toString()}`,
          { locale },
        );
        setResult(data);
      } catch (err: unknown) {
        setResult(null);
        setErrorMsg(
          err instanceof Error
            ? err.message
            : isAr
              ? "تعذر إتمام التحقق حالياً، يرجى المحاولة مجدداً."
              : "Unable to verify credential at this time.",
        );
      } finally {
        setLoading(false);
      }
    },
    [locale, isAr],
  );

  useEffect(() => {
    if (initialQuery.trim()) {
      setQueryInput(initialQuery.trim());
      void runVerification(initialQuery.trim());
    }
  }, [initialQuery, runVerification]);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    void runVerification(queryInput);
  }

  function handleCopy(code: string) {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(code);
      setCopiedCode(code);
      window.setTimeout(() => setCopiedCode(null), 2000);
    }
  }

  const headerInstName =
    brand?.brand_name_ar || brand?.brand_name_en
      ? isAr
        ? brand.brand_name_ar
        : brand.brand_name_en
      : isAr
        ? "منصة سحابة التعليم المؤسسي"
        : "EduCloud Institutional Verification";
  const headerLogoUrl =
    brand?.logo_light_url &&
    !brand.logo_light_url.endsWith("/default-school-logo.svg") &&
    !brand.logo_light_url.endsWith("/logo-light.svg")
      ? brand.logo_light_url
      : "/brand/eduerp-logo-128.png";

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Top Bar */}
      <header className="border-b border-slate-200 bg-white/95 backdrop-blur dark:border-white/10 dark:bg-slate-900/90">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-5 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-white p-1 shadow-2xs dark:border-white/15">
              <img
                src={headerLogoUrl}
                alt={headerInstName}
                referrerPolicy="no-referrer"
                onError={(e) => {
                  const img = e.currentTarget;
                  if (!img.dataset.fallback) {
                    img.dataset.fallback = "1";
                    img.src = "/brand/eduerp-logo-128.png";
                  }
                }}
                className="h-full w-full object-contain"
              />
            </div>
            <div>
              <div className="text-xs font-bold text-indigo-700 dark:text-indigo-400">
                {headerInstName}
              </div>
              <h1 className="text-base font-extrabold md:text-lg">
                {isAr
                  ? "بوابة التحقق الفوري من الشهادات والخطابات الرسمية"
                  : "Instant Public Credential Verification Portal"}
              </h1>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:bg-slate-800 dark:text-slate-200"
            >
              {isAr ? "English" : "العربية"}
            </button>
            <Link
              href="/"
              className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-bold text-white hover:opacity-90 dark:bg-indigo-600"
            >
              {isAr ? "الرئيسية" : "Home"}
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl space-y-6 px-5 py-8">
        {/* Hero Search Card */}
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-white/10 dark:bg-slate-900">
          <div className="max-w-2xl">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-3 py-1 text-[11px] font-extrabold text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
              <span>🔐</span>
              <span>
                {isAr
                  ? "تحقق مشفّر بتوقيع HMAC-SHA256 • بدون تسجيل دخول"
                  : "Cryptographically Signed (HMAC-SHA256) • Zero Login Required"}
              </span>
            </span>
            <h2 className="mt-3 text-xl font-extrabold md:text-2xl">
              {isAr
                ? "تحقّق من صحة أي شهادة أو خطاب تأكيد خلال ثوانٍ"
                : "Verify Any Certificate or Confirmation Letter in Seconds"}
            </h2>
            <p className="mt-1.5 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
              {isAr
                ? "أدخل رقم التحقق المطبوع أسفل يمين الشهادة (مثل MSU-482-910-375) أو البريد الإلكتروني لحامل الشهادة للتحقق الفوري من مصداقيتها ودرجاتها."
                : "Enter the dashed Verification ID printed in the bottom-right corner of the certificate (e.g., MSU-482-910-375) or the holder's email address."}
            </p>
          </div>

          <form onSubmit={handleSubmit} className="mt-5 flex flex-col gap-3 sm:flex-row">
            <input
              dir="ltr"
              type="text"
              value={queryInput}
              onChange={(e) => setQueryInput(e.target.value)}
              placeholder="MSU-482-910-375  or  learner@domain.com"
              className="flex-1 rounded-xl border border-slate-300 bg-slate-50 px-4 py-3 font-mono text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none dark:border-white/15 dark:bg-slate-800 dark:text-white"
              required
            />
            <button
              type="submit"
              disabled={loading}
              className="rounded-xl bg-indigo-600 px-6 py-3 text-sm font-extrabold text-white shadow-xs transition hover:bg-indigo-500 disabled:opacity-60"
            >
              {loading
                ? isAr
                  ? "جاري التحقق..."
                  : "Verifying..."
                : isAr
                  ? "تحقق الآن"
                  : "Verify Now"}
            </button>
          </form>
        </section>

        {/* Verification Results */}
        {errorMsg && (
          <div className="rounded-2xl border border-rose-300 bg-rose-50 p-5 text-sm font-semibold text-rose-900 dark:border-rose-700 dark:bg-rose-950/40 dark:text-rose-200">
            {errorMsg}
          </div>
        )}

        {result && (
          <section className="space-y-4">
            {/* Overall Status Banner */}
            <div
              className={`rounded-2xl border-2 p-5 ${
                result.status === "VALID" && result.verified
                  ? "border-emerald-400 bg-emerald-50 text-emerald-950 dark:border-emerald-500/60 dark:bg-emerald-950/40 dark:text-emerald-100"
                  : result.status === "REVOKED"
                    ? "border-rose-400 bg-rose-50 text-rose-950 dark:border-rose-500/60 dark:bg-rose-950/40 dark:text-rose-100"
                    : "border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-600/60 dark:bg-amber-950/30 dark:text-amber-100"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="text-lg font-extrabold">
                    {result.status === "VALID" && result.verified
                      ? isAr
                        ? "✓ شهادة رسمية موثّقة وصالحة (توقيع رقمي سليم)"
                        : "✓ Cryptographically Verified Authentic Credential"
                      : result.status === "REVOKED"
                        ? isAr
                          ? "✕ هذه الشهادة ملغاة رسمياً (REVOKED)"
                          : "✕ Credential Officially Revoked"
                        : isAr
                          ? "⚠ لم يتم العثور على شهادة مطابقة لبيانات البحث"
                          : "⚠ No Matching Credential Found"}
                  </div>
                  <p className="mt-1 text-xs opacity-85">
                    {result.total_matches > 0
                      ? isAr
                        ? `عدد السجلات المطابقة: ${result.total_matches} • نمط البحث: ${result.lookup_mode === "CODE" ? "رقم التحقق" : "البريد الإلكتروني"}`
                        : `Matched records: ${result.total_matches} • Lookup mode: ${result.lookup_mode}`
                      : isAr
                        ? "تأكد من كتابة رقم التحقق مع الشرطات كما هو مطبوع أسفل يمين الشهادة."
                        : "Double-check the dashed Verification ID printed in the bottom-right corner of the certificate."}
                  </p>
                </div>
                <span className="rounded-full bg-white/80 px-3.5 py-1 font-mono text-xs font-extrabold text-slate-900 dark:bg-slate-900 dark:text-white">
                  {result.status}
                </span>
              </div>
            </div>

            {/* Matched Credential Cards */}
            {result.matches.map((cred) => {
              const kindMeta = KIND_LABELS[cred.credential_kind] || KIND_LABELS.COURSE_CERT;
              const safeLogo = sanitizePublicAssetUrl(cred.institution_logo_url || null);
              const isValidCard = cred.status === "VALID" && cred.signature_valid;
              return (
                <article
                  key={cred.id}
                  className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs space-y-5 dark:border-white/10 dark:bg-slate-900"
                >
                  <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4 dark:border-white/10">
                    <div className="flex items-center gap-3">
                      {safeLogo ? (
                        <img
                          src={safeLogo}
                          alt={cred.institution_name_en}
                          referrerPolicy="no-referrer"
                          className="h-12 w-12 rounded-xl border border-slate-200 object-contain p-1 dark:border-white/10"
                        />
                      ) : (
                        <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-600 text-sm font-extrabold text-white">
                          {(cred.institution_name_en || cred.tenant_slug || "EC").slice(0, 2).toUpperCase()}
                        </div>
                      )}
                      <div>
                        <div className="text-xs font-bold text-slate-500 dark:text-slate-400">
                          {isAr ? cred.institution_name_ar : cred.institution_name_en}
                        </div>
                        <h3 className="text-lg font-extrabold text-slate-900 dark:text-white">
                          {isAr ? cred.title_ar : cred.title_en}
                        </h3>
                        <div className="text-xs text-slate-500 dark:text-slate-400">
                          {isAr ? cred.title_en : cred.title_ar}
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`rounded-full border px-3 py-1 text-[11px] font-bold ${kindMeta.cls}`}>
                        {isAr ? kindMeta.ar : kindMeta.en}
                      </span>
                      <span
                        className={`rounded-full px-3 py-1 text-[11px] font-extrabold ${
                          isValidCard
                            ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-300"
                            : "bg-rose-100 text-rose-800 dark:bg-rose-950/70 dark:text-rose-300"
                        }`}
                      >
                        {isValidCard
                          ? isAr
                            ? "✓ صالحة"
                            : "✓ VALID"
                          : isAr
                            ? "✕ ملغاة"
                            : "✕ REVOKED"}
                      </span>
                    </div>
                  </div>

                  {/* Revocation Notice */}
                  {cred.status === "REVOKED" && (
                    <div className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-900 dark:border-rose-800 dark:bg-rose-950/30 dark:text-rose-200">
                      <strong>{isAr ? "سبب الإلغاء:" : "Revocation Reason:"}</strong>{" "}
                      {cred.revoke_reason || (isAr ? "تم إلغاء الشهادة من قبل الجهة المانحة." : "Revoked by issuing institution.")}
                      {cred.revoked_at ? ` (${cred.revoked_at.slice(0, 10)})` : ""}
                    </div>
                  )}

                  {/* Key Metadata Grid */}
                  <div className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
                    <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-800/70">
                      <div className="text-[11px] text-slate-500 dark:text-slate-400">
                        {isAr ? "اسم حامل الشهادة" : "Credential Holder"}
                      </div>
                      <div className="mt-1 text-sm font-extrabold">{cred.holder_full_name}</div>
                      {cred.holder_email_masked && (
                        <div dir="ltr" className="mt-0.5 font-mono text-[11px] text-slate-500">
                          {cred.holder_email_masked}
                        </div>
                      )}
                    </div>

                    <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-800/70">
                      <div className="text-[11px] text-slate-500 dark:text-slate-400">
                        {isAr ? "رقم التحقق الرسمي" : "Verification ID"}
                      </div>
                      <div className="mt-1 flex items-center gap-2">
                        <span dir="ltr" className="font-mono text-sm font-extrabold text-indigo-700 dark:text-indigo-300">
                          {cred.verification_code}
                        </span>
                        <button
                          type="button"
                          onClick={() => handleCopy(cred.verification_code)}
                          className="rounded border border-slate-300 px-1.5 py-0.5 text-[10px] font-bold hover:bg-slate-200 dark:border-white/20 dark:hover:bg-slate-700"
                        >
                          {copiedCode === cred.verification_code
                            ? isAr
                              ? "تم النسخ"
                              : "Copied"
                            : isAr
                              ? "نسخ"
                              : "Copy"}
                        </button>
                      </div>
                    </div>

                    <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-800/70">
                      <div className="text-[11px] text-slate-500 dark:text-slate-400">
                        {isAr ? "تاريخ الإصدار" : "Issue Date"}
                      </div>
                      <div className="mt-1 font-mono text-sm font-extrabold">
                        {cred.issued_at.slice(0, 10)}
                      </div>
                      <div className="mt-0.5 text-[11px] text-emerald-700 dark:text-emerald-400">
                        {cred.signature_valid
                          ? isAr
                            ? "✓ التوقيع التشفيري سليم"
                            : "✓ HMAC Signature Valid"
                          : isAr
                            ? "✕ خلل في التوقيع"
                            : "✕ Signature Mismatch"}
                      </div>
                    </div>

                    <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-800/70">
                      <div className="text-[11px] text-slate-500 dark:text-slate-400">
                        {isAr ? "الدرجة والساعات" : "Score & Hours"}
                      </div>
                      <div className="mt-1 text-sm font-extrabold text-emerald-700 dark:text-emerald-400">
                        {cred.score_percent != null ? `${cred.score_percent}%` : "—"}
                        {cred.total_hours != null && cred.total_hours > 0 ? ` · ${cred.total_hours}h` : ""}
                      </div>
                      {cred.cefr_level && (
                        <div className="mt-0.5 font-mono text-[11px] font-bold text-sky-700 dark:text-sky-300">
                          CEFR {cred.cefr_level}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Course Breakdown Table (Confirmation Letters & Program Certs) */}
                  {Array.isArray(cred.course_breakdown_json) && cred.course_breakdown_json.length > 0 && (
                    <div className="space-y-2">
                      <h4 className="text-xs font-extrabold text-slate-700 dark:text-slate-300">
                        {isAr
                          ? "كشف المقررات المكتملة والدرجات الموثّقة"
                          : "Verified Constituent Courses & Scores"}
                      </h4>
                      <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-white/10">
                        <table className="w-full text-start text-xs">
                          <thead className="bg-slate-50 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                            <tr>
                              <th className="px-3 py-2">#</th>
                              <th className="px-3 py-2">{isAr ? "المقرر" : "Course"}</th>
                              <th className="px-3 py-2 text-center">{isAr ? "الساعات" : "Hours"}</th>
                              <th className="px-3 py-2 text-center">{isAr ? "تاريخ الإتمام" : "Completed"}</th>
                              <th className="px-3 py-2 text-center">{isAr ? "الدرجة %" : "Score %"}</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-white/10">
                            {cred.course_breakdown_json.map((row, idx) => (
                              <tr key={`${cred.id}-bk-${idx}`}>
                                <td className="px-3 py-2 font-mono">{idx + 1}</td>
                                <td className="px-3 py-2">
                                  <div className="font-bold">
                                    {isAr ? row.title_ar || row.title_en : row.title_en || row.title_ar}
                                  </div>
                                  {row.code && (
                                    <div className="font-mono text-[10px] text-slate-400">{row.code}</div>
                                  )}
                                </td>
                                <td className="px-3 py-2 text-center font-mono">
                                  {row.hours != null ? `${row.hours}h` : "—"}
                                </td>
                                <td className="px-3 py-2 text-center font-mono">
                                  {row.completed_at ? String(row.completed_at).slice(0, 10) : "—"}
                                </td>
                                <td className="px-3 py-2 text-center font-mono font-extrabold text-emerald-700 dark:text-emerald-400">
                                  {row.score_percent != null ? `${row.score_percent}%` : "—"}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {/* LinkedIn & W3C Open Badges 3.0 Actions */}
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {isValidCard && (
                      <a
                        href={cred.linkedin_add_url}
                        target="_blank"
                        rel="noreferrer"
                        className="rounded-xl bg-[#0A66C2] px-4 py-2 text-xs font-extrabold text-white shadow-xs hover:opacity-90"
                      >
                        in · {isAr ? "إضافة إلى ملف LinkedIn" : "Add to LinkedIn Profile"}
                      </a>
                    )}
                    <a
                      href={`/api/v1/public/credentials/openbadge/${encodeURIComponent(cred.verification_code)}`}
                      target="_blank"
                      rel="noreferrer"
                      className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 dark:border-white/15 dark:bg-slate-800 dark:text-slate-200"
                    >
                      {isAr ? "بيانات W3C Open Badges 3.0 (JSON-LD)" : "W3C Open Badges 3.0 (JSON-LD)"}
                    </a>
                  </div>
                </article>
              );
            })}
          </section>
        )}

        {/* Illustrated Guide Card: Where to find the Certificate ID (bottom-right corner) */}
        <section className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-white/10 dark:bg-slate-900">
          <div className="grid items-center gap-6 md:grid-cols-12">
            <div className="space-y-2 md:col-span-7">
              <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
                {isAr
                  ? "أين أجد رقم التحقق على الشهادة؟"
                  : "Where to Find the Certificate ID?"}
              </h3>
              <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                {isAr
                  ? "يُطبع رقم التحقق الفريد (مثل MSU-482-910-375) بوضوح في الزاوية السفلية اليمنى من كل شهادة مقرر، شهادة برنامج تراكمي (Mini-MBA)، أو خطاب تأكيد رسمي، بجانب رمز الاستجابة السريعة (QR) القابل للمسح المباشر بالكاميرا."
                  : "The permanent dashed Verification ID (e.g., MSU-482-910-375) is printed prominently in the bottom-right corner of every Course Certificate, Stackable Program / Mini-MBA Certificate, and Signed Letter of Confirmation right next to the scannable QR code."}
              </p>
              <ul className="space-y-1 text-xs text-slate-600 dark:text-slate-400">
                <li>• {isAr ? "امسح رمز QR لفتح نتيجة التحقق تلقائياً." : "Scan the QR code to auto-verify immediately."}</li>
                <li>• {isAr ? "أو أدخل رقم التحقق مع الشرطات أو البريد الإلكتروني أعلاه." : "Or enter the dashed Verification ID or holder email above."}</li>
                <li>• {isAr ? "يبقى رقم التحقق ثابتاً حتى عند تصحيح تهجئة الاسم وإعادة تحميل ملف PDF." : "The Verification ID remains permanent even after profile name-spelling corrections."}</li>
              </ul>
            </div>

            {/* Miniature Illustrated Certificate Diagram Highlighting Bottom-Right Corner */}
            <div className="md:col-span-5" dir="ltr">
              <div className="relative rounded-xl border-2 border-amber-500/70 bg-gradient-to-br from-amber-50/60 via-white to-slate-50 p-4 shadow-sm dark:border-amber-500/40 dark:from-slate-800 dark:to-slate-900">
                <div className="flex items-center justify-between border-b border-slate-200 pb-2 dark:border-white/10">
                  <div className="h-3 w-20 rounded bg-indigo-600/30" />
                  <div className="h-3 w-14 rounded-full bg-amber-500/40" />
                </div>
                <div className="my-5 space-y-2 text-center">
                  <div className="mx-auto h-2 w-24 rounded bg-slate-300 dark:bg-slate-700" />
                  <div className="mx-auto h-4 w-40 rounded bg-slate-800/80 dark:bg-white/80" />
                  <div className="mx-auto h-2.5 w-32 rounded bg-indigo-500/40" />
                </div>
                <div className="flex items-end justify-between border-t border-slate-200 pt-2.5 dark:border-white/10">
                  <div className="space-y-1">
                    <div className="h-2 w-16 rounded bg-slate-300 dark:bg-slate-600" />
                    <div className="h-1.5 w-12 rounded bg-slate-200 dark:bg-slate-700" />
                  </div>
                  {/* Highlighted Bottom-Right Verification Box */}
                  <div className="relative flex items-center gap-2 rounded-lg border-2 border-emerald-500 bg-emerald-50 px-2.5 py-1.5 shadow-sm ring-4 ring-emerald-500/20 dark:bg-emerald-950/70">
                    <div className="text-right">
                      <div className="text-[8px] font-bold uppercase text-emerald-700 dark:text-emerald-300">
                        Verification ID
                      </div>
                      <div className="font-mono text-[11px] font-extrabold text-emerald-900 dark:text-emerald-200">
                        MSU-482-910-375
                      </div>
                    </div>
                    <div className="grid h-7 w-7 grid-cols-3 gap-0.5 rounded bg-white p-0.5 border border-emerald-400">
                      <span className="bg-slate-900" /><span className="bg-white" /><span className="bg-slate-900" />
                      <span className="bg-white" /><span className="bg-slate-900" /><span className="bg-white" />
                      <span className="bg-slate-900" /><span className="bg-slate-900" /><span className="bg-slate-900" />
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
