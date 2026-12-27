"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useLocale } from "@/lib/i18n";
import {
  getPublicApplicationStatusApi,
  type PublicApplicationStatusPayload,
} from "@/lib/phaseE4Api";

export default function PublicApplicationStatusPage() {
  const params = useParams<{ token: string }>();
  const token = decodeURIComponent(params?.token || "");
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const [statusData, setStatusData] = useState<PublicApplicationStatusPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setErrorMsg(null);
    getPublicApplicationStatusApi(token)
      .then((res) => {
        if (active) setStatusData(res);
      })
      .catch((err: unknown) => {
        if (active) {
          setStatusData(null);
          setErrorMsg(
            err instanceof Error
              ? err.message
              : isAr
                ? "لم يتم العثور على رمز تتبع الطلب."
                : "Application tracking token not found.",
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token, locale, isAr]);

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 px-6 py-10 text-slate-900">
      <div className="mx-auto max-w-2xl space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-xs font-bold uppercase tracking-wider text-indigo-700">
              {isAr ? brand.brand_name_ar : brand.brand_name_en}
            </div>
            <h1 className="text-2xl font-bold">
              {isAr ? "متابعة حالة طلب القبول (بدون بيانات شخصية)" : "Public QR Application Status Tracker"}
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
            <div className="text-sm text-slate-500">{isAr ? "جاري التحقق من حالة الطلب..." : "Checking application status..."}</div>
          ) : errorMsg || !statusData ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
              {errorMsg || (isAr ? "الرمز غير صالح." : "Invalid tracking token.")}
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4">
                <div>
                  <div className="text-xs text-slate-500">{isAr ? "الرقم المرجعي للطلب" : "Application Reference"}</div>
                  <div className="font-mono text-lg font-bold">{statusData.reference_no}</div>
                </div>
                <span className="rounded-full bg-indigo-100 px-3 py-1 text-xs font-bold text-indigo-800">
                  {statusData.status}
                </span>
              </div>

              <div className="grid gap-3 text-xs sm:grid-cols-2">
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-slate-500">{isAr ? "الفرع" : "Campus"}</div>
                  <div className="mt-1 font-bold">{statusData.campus_code || "-"}</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-slate-500">{isAr ? "الصف / المرحلة" : "Target Grade"}</div>
                  <div className="mt-1 font-bold">{statusData.grade_code || "-"}</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-slate-500">{isAr ? "موعد المقابلة" : "Interview Slot"}</div>
                  <div className="mt-1 font-bold">
                    {statusData.interview_scheduled_at || (isAr ? "غير مجدول بعد" : "Not scheduled yet")}
                  </div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-slate-500">{isAr ? "حالة حجز المقعد" : "Seat Deposit"}</div>
                  <div className="mt-1 font-bold">{statusData.seat_deposit_status || "NOT_REQUIRED"}</div>
                </div>
              </div>
            </>
          )}

          <div className="pt-2 text-xs">
            <Link href="/apply" className="font-semibold text-indigo-600 hover:underline">
              {isAr ? "← العودة إلى صفحة القبول" : "← Back to Admissions"}
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
