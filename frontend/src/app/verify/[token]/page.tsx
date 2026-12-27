"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useLocale } from "@/lib/i18n";
import { publicVerifyDocumentApi } from "@/lib/phaseE2Api";

interface PublicDocumentVerificationResult {
  valid?: boolean;
  reason?: string;
  is_revoked?: boolean;
  token?: string;
  document_no?: string;
  doc_type?: string;
  title?: string;
  title_ar?: string;
  title_en?: string;
  issued_to?: string | null;
  status?: string;
  issued_at?: string | null;
  sha256_hash?: string | null;
  pdf_sha256_prefix?: string | null;
  campus_name_en?: string | null;
  campus_name_ar?: string | null;
  school_slug?: string | null;
}

export default function PublicDocumentVerifyPage() {
  const params = useParams<{ token: string }>();
  const token = String(params?.token || "");
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const [loading, setLoading] = useState(true);
  const [result, setResult] = useState<PublicDocumentVerificationResult | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!token) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setErrorMsg(null);
    publicVerifyDocumentApi(token)
      .then((res) => {
        if (!cancelled) setResult(res);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setResult(null);
          setErrorMsg(
            err instanceof Error
              ? err.message
              : isAr
                ? "تعذر التحقق من الوثيقة حالياً."
                : "Unable to verify document.",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [token, locale, isAr]);

  const isValid = Boolean(result?.valid);

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 px-6 py-12 text-slate-900">
      <div className="mx-auto max-w-2xl space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-xs font-bold text-indigo-700">
              {isAr ? brand.brand_name_ar : brand.brand_name_en}
            </div>
            <h1 className="text-2xl font-bold">
              {isAr ? "التحقق الرسمي من الوثائق (QR)" : "Official Document QR Verification"}
            </h1>
          </div>
          <button
            type="button"
            onClick={toggleLocale}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold"
          >
            {isAr ? "English" : "العربية"}
          </button>
        </div>

        <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
          {loading ? (
            <div className="text-sm text-slate-500">
              {isAr ? "جاري التحقق من التوقيع الرقمي..." : "Verifying document authenticity..."}
            </div>
          ) : errorMsg ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
              {errorMsg}
            </div>
          ) : (
            <>
              <div
                className={`rounded-lg border p-4 text-sm font-bold ${
                  isValid
                    ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                    : "border-rose-200 bg-rose-50 text-rose-900"
                }`}
              >
                {isValid
                  ? isAr
                    ? "✓ وثيقة رسمية معتمدة وصالحة"
                    : "✓ Verified Official Institutional Document"
                  : isAr
                    ? "✕ وثيقة غير صالحة أو ملغاة"
                    : "✕ Invalid, Revoked, or Unrecognized Document"}
              </div>
              {(result?.document_no || result?.token) && (
                <div className="grid gap-3 text-xs sm:grid-cols-2">
                  <div className="rounded-lg bg-slate-50 p-3">
                    <div className="text-slate-500">{isAr ? "رقم الوثيقة" : "Document No"}</div>
                    <div className="mt-1 font-mono font-bold">{result.document_no || result.token}</div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3">
                    <div className="text-slate-500">{isAr ? "نوع الوثيقة / الحالة" : "Type / Status"}</div>
                    <div className="mt-1 font-bold">
                      {result.doc_type ? `${result.doc_type} · ` : ""}
                      {result.status}
                    </div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3">
                    <div className="text-slate-500">{isAr ? "العنوان" : "Title"}</div>
                    <div className="mt-1 font-bold">{isAr ? result.title_ar || result.title : result.title_en || result.title}</div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3">
                    <div className="text-slate-500">SHA-256</div>
                    <div className="mt-1 font-mono font-bold">{result.pdf_sha256_prefix || result.sha256_hash?.slice(0, 16) || "-"}</div>
                  </div>
                  {result.issued_to && (
                    <div className="rounded-lg bg-slate-50 p-3">
                      <div className="text-slate-500">{isAr ? "صادرة إلى" : "Issued To"}</div>
                      <div className="mt-1 font-bold">{result.issued_to}</div>
                    </div>
                  )}
                  {(result.campus_name_ar || result.campus_name_en) && (
                    <div className="rounded-lg bg-slate-50 p-3">
                      <div className="text-slate-500">{isAr ? "الفرع" : "Campus"}</div>
                      <div className="mt-1 font-bold">{isAr ? result.campus_name_ar || result.campus_name_en : result.campus_name_en || result.campus_name_ar}</div>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
          <div className="pt-2 text-xs">
            <Link href="/" className="font-semibold text-indigo-600 hover:underline">
              {isAr ? "← العودة إلى الصفحة الرئيسية" : "← Back to Home"}
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
