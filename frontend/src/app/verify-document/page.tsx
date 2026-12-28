"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useLocale } from "@/lib/i18n";

interface OfficialVerifyResponse {
  valid: boolean;
  status: "VALID" | "REVOKED";
  certificate_serial: string;
  document_type: string;
  title_ar: string;
  title_en: string;
  holder_name_ar: string;
  holder_name_en: string;
  institution_name_ar: string;
  institution_name_en: string;
  institution_logo_url?: string | null;
  logo_light_url?: string | null;
  institution_type: string;
  tenant_slug: string;
  issued_at: string | null;
  revoked_reason: string | null;
}

function VerifyDocumentContent() {
  const searchParams = useSearchParams();
  const { dir, isAr, brand, toggleLocale } = useLocale();

  const initialTenant = searchParams.get("tenant") || searchParams.get("tenant_slug") || "";
  const initialSerial = searchParams.get("serial") || "";
  const initialSig = searchParams.get("sig") || "";

  const [tenantInput, setTenantInput] = useState(initialTenant);
  const [serialInput, setSerialInput] = useState(initialSerial);
  const [sigInput, setSigInput] = useState(initialSig);

  const [loading, setLoading] = useState(Boolean(initialSerial && initialSig));
  const [result, setResult] = useState<OfficialVerifyResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [hasChecked, setHasChecked] = useState(false);

  const runVerification = useCallback(
    async (tenant: string, serial: string, sig: string) => {
      const cleanSerial = serial.trim();
      const cleanSig = sig.trim();
      const cleanTenant = tenant.trim().toLowerCase();
      if (!cleanSerial || !cleanSig) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setErrorMsg(null);
      setResult(null);
      setHasChecked(true);
      try {
        const qs = new URLSearchParams({
          serial: cleanSerial,
          sig: cleanSig,
        });
        if (cleanTenant) {
          qs.set("tenant", cleanTenant);
        }
        const res = await fetch(`/api/v1/public/verify-document?${qs.toString()}`, {
          method: "GET",
          headers: { Accept: "application/json" },
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          const detail = data?.detail;
          const msg =
            typeof detail === "string"
              ? detail
              : (isAr ? detail?.message_ar : detail?.message_en) ||
                detail?.message_ar ||
                detail?.message_en ||
                (isAr
                  ? "توقيع غير صالح أو وثيقة غير موجودة في السجل الرسمي."
                  : "Invalid signature or document not found.");
          setErrorMsg(msg);
          return;
        }
        setResult(data as OfficialVerifyResponse);
      } catch {
        setErrorMsg(
          isAr
            ? "تعذر الاتصال بخدمة التحقق الرقمي حالياً."
            : "Unable to reach the cryptographic verification service.",
        );
      } finally {
        setLoading(false);
      }
    },
    [isAr],
  );

  useEffect(() => {
    if (initialSerial && initialSig) {
      void runVerification(initialTenant, initialSerial, initialSig);
    }
  }, [initialTenant, initialSerial, initialSig, runVerification]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void runVerification(tenantInput, serialInput, sigInput);
  };

  const rawLogo = result?.institution_logo_url || result?.logo_light_url || brand.logo_light_url;
  const effectiveLogo =
    rawLogo && !rawLogo.endsWith("/default-school-logo.svg") && !rawLogo.endsWith("/logo-light.svg")
      ? rawLogo
      : "/brand/eduerp-logo-128.png";

  return (
    <div
      dir={dir}
      className="min-h-screen bg-gradient-to-b from-indigo-950 via-slate-900 to-slate-950 px-4 py-10 text-slate-100"
    >
      <div className="mx-auto max-w-2xl space-y-6">
        {/* Top Header */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3.5">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-white/20 bg-white/95 p-1.5 shadow-sm">
              <img
                src={effectiveLogo}
                alt={isAr ? result?.institution_name_ar || brand.brand_name_ar : result?.institution_name_en || brand.brand_name_en}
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
              <div className="text-xs font-bold uppercase tracking-wider text-indigo-300">
                {isAr ? "بوابة التحقق الرقمي المشفّر (HMAC-SHA256)" : "Cryptographic QR Authenticity Portal (HMAC-SHA256)"}
              </div>
              <h1 className="mt-1 text-2xl font-black text-white">
                {isAr ? "التحقق من صحة الوثائق والشهادات الرسمية" : "Official Document & Certificate Verification"}
              </h1>
            </div>
          </div>
          <button
            type="button"
            onClick={toggleLocale}
            className="rounded-xl border border-white/20 bg-white/10 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-white/20"
          >
            {isAr ? "English" : "العربية"}
          </button>
        </div>

        {/* Result Card */}
        {loading && (
          <div className="rounded-2xl border border-white/15 bg-white/10 p-6 text-center text-sm font-semibold text-indigo-100 backdrop-blur">
            {isAr ? "⏳ جاري فحص التوقيع المشفّر في السجل الرسمي..." : "⏳ Verifying HMAC-SHA256 signature against official registry..."}
          </div>
        )}

        {!loading && result && result.valid && (
          <div className="space-y-4 rounded-2xl border-2 border-emerald-400/70 bg-emerald-950/60 p-6 shadow-xl backdrop-blur">
            <div className="flex items-center gap-3">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-emerald-500 text-2xl text-white shadow">
                ✅
              </div>
              <div>
                <div className="text-lg font-black text-emerald-200">
                  {isAr ? "✅ وثيقة رسمية صحيحة ومعتمدة" : "✅ Verified Genuine Official Document"}
                </div>
                <div className="text-xs text-emerald-100/80">
                  {isAr
                    ? "تم التطابق الكامل مع التوقيع الرقمي والسجل الرسمي للمؤسسة التعليمية."
                    : "Cryptographic HMAC signature and institutional registry status confirmed VALID."}
                </div>
              </div>
            </div>

            <div className="grid gap-3 pt-2 text-xs sm:grid-cols-2">
              <div className="rounded-xl border border-white/10 bg-black/25 p-3">
                <div className="text-[10px] text-emerald-300/80">{isAr ? "المؤسسة المُصدِرة" : "Issuing Institution"}</div>
                <div className="mt-0.5 text-sm font-extrabold text-white">
                  {isAr ? result.institution_name_ar : result.institution_name_en}
                </div>
              </div>
              <div className="rounded-xl border border-white/10 bg-black/25 p-3">
                <div className="text-[10px] text-emerald-300/80">{isAr ? "نوع وعنوان الوثيقة" : "Document Title"}</div>
                <div className="mt-0.5 text-sm font-extrabold text-white">
                  {isAr ? result.title_ar : result.title_en}
                </div>
              </div>
              <div className="rounded-xl border border-white/10 bg-black/25 p-3">
                <div className="text-[10px] text-emerald-300/80">{isAr ? "صاحب الوثيقة" : "Recipient / Graduate"}</div>
                <div className="mt-0.5 text-sm font-extrabold text-white">
                  {isAr ? result.holder_name_ar : result.holder_name_en}
                </div>
              </div>
              <div className="rounded-xl border border-white/10 bg-black/25 p-3">
                <div className="text-[10px] text-emerald-300/80">{isAr ? "الرقم التسلسلي وتاريخ الإصدار" : "Serial & Issue Date"}</div>
                <div className="mt-0.5 font-mono text-xs font-bold text-white" dir="ltr">
                  {result.certificate_serial}
                </div>
                <div className="mt-0.5 text-[11px] text-emerald-100/80" dir="ltr">
                  {result.issued_at ? result.issued_at.slice(0, 19).replace("T", " ") + " UTC" : "—"}
                </div>
              </div>
            </div>
          </div>
        )}

        {!loading && ((result && !result.valid) || errorMsg) && (
          <div className="space-y-3 rounded-2xl border-2 border-rose-400/70 bg-rose-950/60 p-6 shadow-xl backdrop-blur">
            <div className="flex items-center gap-3">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-rose-600 text-2xl text-white shadow">
                ⛔
              </div>
              <div>
                <div className="text-lg font-black text-rose-200">
                  {isAr ? "⛔ وثيقة ملغاة أو توقيع غير صالح" : "⛔ Document Revoked or Invalid Signature"}
                </div>
                <div className="text-xs text-rose-100/90">
                  {errorMsg ||
                    (isAr
                      ? `هذه الوثيقة مسجلة كملغاة رسمياً (${result?.revoked_reason || "تم السحب بواسطة المسجل"}).`
                      : `This document has been officially REVOKED (${result?.revoked_reason || "Revoked by Registrar"}).`)}
                </div>
              </div>
            </div>

            {result && (
              <div className="grid gap-2 pt-2 text-xs sm:grid-cols-2">
                <div className="rounded-xl border border-white/10 bg-black/25 p-3">
                  <div className="text-[10px] text-rose-300/80">{isAr ? "الرقم التسلسلي" : "Certificate Serial"}</div>
                  <div className="mt-0.5 font-mono font-bold text-white" dir="ltr">
                    {result.certificate_serial}
                  </div>
                </div>
                <div className="rounded-xl border border-white/10 bg-black/25 p-3">
                  <div className="text-[10px] text-rose-300/80">{isAr ? "الحالة" : "Registry Status"}</div>
                  <div className="mt-0.5 font-black text-rose-300">{result.status}</div>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Manual / Fallback Verification Form */}
        <form
          onSubmit={handleSubmit}
          className="space-y-3 rounded-2xl border border-white/15 bg-white/5 p-5 text-xs backdrop-blur"
        >
          <div className="font-bold text-indigo-200">
            {hasChecked
              ? isAr
                ? "التحقق من وثيقة أخرى"
                : "Verify Another Official Document"
              : isAr
                ? "أدخل بيانات الوثيقة أو امسح رمز QR المطبوع عليها للتحقق الفوري"
                : "Scan any printed certificate QR code or enter verification parameters below"}
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <input
              value={tenantInput}
              onChange={(e) => setTenantInput(e.target.value)}
              placeholder={isAr ? "رمز المؤسسة (مثل msu)" : "Tenant slug (e.g. msu)"}
              className="rounded-xl border border-white/15 bg-slate-950/70 px-3 py-2 text-white placeholder-slate-400"
              dir="ltr"
            />
            <input
              required
              value={serialInput}
              onChange={(e) => setSerialInput(e.target.value)}
              placeholder={isAr ? "الرقم التسلسلي (DOC-...)" : "Serial (DOC-...)"}
              className="rounded-xl border border-white/15 bg-slate-950/70 px-3 py-2 font-mono text-white placeholder-slate-400"
              dir="ltr"
            />
            <input
              required
              value={sigInput}
              onChange={(e) => setSigInput(e.target.value)}
              placeholder={isAr ? "توقيع HMAC الرقمي" : "HMAC Signature"}
              className="rounded-xl border border-white/15 bg-slate-950/70 px-3 py-2 font-mono text-white placeholder-slate-400"
              dir="ltr"
            />
          </div>
          <div className="flex items-center justify-between pt-1">
            <Link href="/" className="text-xs font-semibold text-indigo-300 hover:text-white">
              {isAr ? "← العودة إلى الصفحة الرئيسية" : "← Back to Home"}
            </Link>
            <button
              type="submit"
              disabled={loading}
              className="rounded-xl bg-indigo-500 px-5 py-2 font-black text-white shadow hover:bg-indigo-400 disabled:opacity-50"
            >
              {isAr ? "🔍 تحقق الآن" : "🔍 Verify Document"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export default function VerifyOfficialDocumentPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-slate-950 text-sm text-indigo-200">
          Loading verification portal...
        </div>
      }
    >
      <VerifyDocumentContent />
    </Suspense>
  );
}
