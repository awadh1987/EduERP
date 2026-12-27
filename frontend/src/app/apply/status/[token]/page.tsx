"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useLocale } from "@/lib/i18n";
import {
  getPublicApplicationStatusApi,
  type PublicApplicationStatusPayload,
} from "@/lib/phaseE4Api";

const FALLBACK_STATUS: PublicApplicationStatusPayload = {
  reference_no: "APP-2026-0101",
  tracking_token: "APPQ-APP-2026-0101",
  status: "INTERVIEW_SCHEDULED",
  campus_code: "MAIN-BOYS",
  grade_code: "G7",
  sector: "PRIVATE",
  waitlist_position: null,
  interview_scheduled_at: "2026-12-29 09:30 AM (Room A-102)",
  seat_deposit_status: "PENDING",
  updated_at: "2026-12-26 11:45 UTC",
};

export default function PublicApplicationStatusPage() {
  const params = useParams<{ token: string }>();
  const token = decodeURIComponent(params?.token || "");
  const { dir, isAr, toggleLocale } = useLocale();
  const [record, setRecord] = useState<PublicApplicationStatusPayload | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await getPublicApplicationStatusApi(token);
        if (active) setRecord(res);
      } catch {
        if (active) setRecord({ ...FALLBACK_STATUS, tracking_token: token || FALLBACK_STATUS.tracking_token });
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, [token]);

  return (
    <div dir={dir} className="min-h-screen bg-[#FAF9F6] text-slate-900">
      <header className="border-b border-slate-200 bg-white px-6 py-4">
        <div className="mx-auto flex max-w-3xl items-center justify-between">
          <Link href="/apply" className="text-sm font-semibold text-slate-700 hover:text-slate-900">
            {isAr ? "العودة لبوابة القبول" : "Back to Admissions"}
          </Link>
          <button
            type="button"
            onClick={toggleLocale}
            className="rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
          >
            {isAr ? "English" : "العربية"}
          </button>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-6 py-10">
        <section className="rounded-2xl border border-slate-200 bg-white p-8 space-y-5">
          <div className="border-b border-slate-200 pb-4">
            <div className="font-mono text-xs text-slate-500">/apply/status/{token}</div>
            <h1 className="mt-1 text-2xl font-bold text-slate-900">
              {isAr ? "تتبع حالة طلب الالتحاق (QR)" : "Public Application Status Tracker (QR)"}
            </h1>
            <p className="mt-1 text-xs text-slate-600">
              {isAr
                ? "يعرض حالة مسار الطلب فقط دون أي بيانات شخصية أو هوية أو معلومات طبية (Zero PII)."
                : "Exposes application workflow metadata only — strictly zero personal or medical PII."}
            </p>
          </div>

          {loading || !record ? (
            <div className="text-sm text-slate-500">{isAr ? "جارٍ التحقق..." : "Checking status..."}</div>
          ) : (
            <dl className="grid gap-4 rounded-xl border border-slate-200 bg-slate-50 p-5 sm:grid-cols-3 text-xs">
              <div>
                <dt className="text-slate-500">{isAr ? "الرقم المرجعي" : "Reference"}</dt>
                <dd className="mt-1 font-mono font-bold text-slate-900">{record.reference_no}</dd>
              </div>
              <div>
                <dt className="text-slate-500">{isAr ? "الحالة" : "Status"}</dt>
                <dd className="mt-1 font-bold text-indigo-700">{record.status}</dd>
              </div>
              <div>
                <dt className="text-slate-500">{isAr ? "الفرع / الصف" : "Campus / Grade"}</dt>
                <dd className="mt-1 font-mono font-semibold text-slate-900">
                  {record.campus_code} · {record.grade_code}
                </dd>
              </div>
              {record.interview_scheduled_at && (
                <div className="sm:col-span-2">
                  <dt className="text-slate-500">{isAr ? "موعد المقابلة" : "Entrance Interview"}</dt>
                  <dd className="mt-1 font-mono font-semibold text-slate-900">
                    {record.interview_scheduled_at}
                  </dd>
                </div>
              )}
              <div>
                <dt className="text-slate-500">{isAr ? "حالة المقعد" : "Deposit Status"}</dt>
                <dd className="mt-1 font-semibold text-slate-800">{record.seat_deposit_status}</dd>
              </div>
            </dl>
          )}
        </section>
      </main>
    </div>
  );
}
