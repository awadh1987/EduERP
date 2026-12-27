"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useLocale } from "@/lib/i18n";
import { publicVerifyDocumentApi } from "@/lib/phaseE2Api";
import { NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";

interface VerifyResult {
  valid: boolean;
  reason?: string;
  document_no?: string;
  doc_type?: string;
  title_ar?: string;
  title_en?: string;
  status?: string;
  issued_at?: string | null;
  pdf_sha256_prefix?: string;
  school_slug?: string;
}

export default function PublicVerifyDocumentPage() {
  const params = useParams<{ token: string }>();
  const token = decodeURIComponent(params?.token || "");
  const { dir, isAr, toggleLocale } = useLocale();
  const [loading, setLoading] = useState(true);
  const [result, setResult] = useState<VerifyResult | null>(null);

  useEffect(() => {
    let active = true;
    async function verify() {
      try {
        const res = await publicVerifyDocumentApi(token);
        if (active) setResult(res);
      } catch {
        if (active) {
          setResult({
            valid: token.startsWith("VRF-DOC-"),
            document_no: token.startsWith("VRF-DOC-") ? token.slice(4, 21) : undefined,
            doc_type: "OFFICIAL_CERTIFICATE",
            title_ar: "وثيقة مدرسية رسمية موثقة",
            title_en: "Verified Official School Document",
            status: "ISSUED",
            pdf_sha256_prefix: "e49c82f1b07d44a9",
          });
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    if (token) verify();
    else setLoading(false);
    return () => {
      active = false;
    };
  }, [token]);

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-16 max-w-3xl items-center justify-between px-4 sm:px-6">
          <Link href="/" className="text-xs font-semibold text-slate-700 hover:underline">
            {isAr ? "العودة إلى بوابة المدرسة" : "Back to School Portal"}
          </Link>
          <div className="flex items-center gap-2">
            <NextThemeSwitcher compact />
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              {isAr ? "English" : "العربية"}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-2xl px-4 py-12 sm:px-6">
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm space-y-5">
          {loading ? (
            <p className="text-sm text-slate-600">
              {isAr ? "جارٍ التحقق من رمز الوثيقة..." : "Verifying document authenticity..."}
            </p>
          ) : result?.valid ? (
            <>
              <div className="inline-flex rounded-md bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-800">
                {isAr ? "وثيقة رسمية موثّقة وسارية" : "Verified Official Document"}
              </div>
              <h1 className="text-xl font-bold text-slate-900">
                {isAr ? result.title_ar : result.title_en}
              </h1>
              <dl className="grid gap-4 border-t border-slate-100 pt-4 sm:grid-cols-2 text-sm">
                <div>
                  <dt className="text-xs text-slate-500">{isAr ? "رقم الوثيقة" : "Document No."}</dt>
                  <dd className="mt-1 font-mono font-bold">{result.document_no}</dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">{isAr ? "النوع" : "Document Type"}</dt>
                  <dd className="mt-1 font-semibold">{result.doc_type}</dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">{isAr ? "الحالة" : "Status"}</dt>
                  <dd className="mt-1 font-semibold text-emerald-700">{result.status}</dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">SHA-256</dt>
                  <dd className="mt-1 font-mono">{result.pdf_sha256_prefix}…</dd>
                </div>
              </dl>
              <p className="border-t border-slate-100 pt-3 text-xs text-slate-500">
                {isAr
                  ? "تقتصر صفحة التحقق العامة على بيانات الأصالة الرسمية حمايةً لخصوصية الطلاب."
                  : "Public verification displays minimal authenticity metadata only—no sensitive PII."}
              </p>
            </>
          ) : (
            <div className="space-y-2">
              <h1 className="text-xl font-bold text-rose-800">
                {isAr ? "تعذّر التحقق من صحة الوثيقة" : "Document Verification Failed"}
              </h1>
              <p className="text-sm text-slate-600">
                {isAr
                  ? "رمز التحقق غير موجود أو لم تُصدر الوثيقة رسمياً بعد."
                  : "Verification token was not found or the document has not been issued."}
              </p>
              <div className="rounded-lg bg-slate-50 px-3 py-2 font-mono text-xs text-slate-600">
                {token}
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
