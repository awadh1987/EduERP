"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useLocale } from "@/lib/i18n";
import {
  getPublicApplicationStatusApi,
  type PublicApplicationStatusPayload,
} from "@/lib/phaseE4Api";
import { NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";

function resolveTimelineStage(rawStatus: string): {
  stepIndex: 0 | 1 | 2;
  isRejected: boolean;
  isProvisioned: boolean;
  badgeAr: string;
  badgeEn: string;
  badgeCls: string;
} {
  const st = (rawStatus || "").toUpperCase();
  if (st === "REJECTED") {
    return {
      stepIndex: 1,
      isRejected: true,
      isProvisioned: false,
      badgeAr: "ملاحظات استكمال النواقص / مرفوض",
      badgeEn: "Action Needed / Declined",
      badgeCls: "bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/60 dark:text-rose-200 dark:border-rose-800",
    };
  }
  if (st === "PROVISIONED_STUDENT" || st === "ENROLLED" || st === "ACCEPTED") {
    return {
      stepIndex: 2,
      isRejected: false,
      isProvisioned: st === "PROVISIONED_STUDENT" || st === "ENROLLED",
      badgeAr:
        st === "PROVISIONED_STUDENT" || st === "ENROLLED"
          ? "مقبول وتم إصدار الرقم الأكاديمي"
          : "مقبول مبدئياً",
      badgeEn:
        st === "PROVISIONED_STUDENT" || st === "ENROLLED"
          ? "Accepted & Academic ID Issued"
          : "Conditionally Accepted",
      badgeCls: "bg-emerald-100 text-emerald-900 border-emerald-300 dark:bg-emerald-950/60 dark:text-emerald-200 dark:border-emerald-700",
    };
  }
  if (st === "UNDER_REVIEW" || st === "DOC_REVIEW" || st === "EXAM") {
    return {
      stepIndex: 1,
      isRejected: false,
      isProvisioned: false,
      badgeAr: "قيد المراجعة وتدقيق الوثائق",
      badgeEn: "Under Review & Document Audit",
      badgeCls: "bg-amber-100 text-amber-900 border-amber-300 dark:bg-amber-950/60 dark:text-amber-200 dark:border-amber-700",
    };
  }
  return {
    stepIndex: 0,
    isRejected: false,
    isProvisioned: false,
    badgeAr: "تم استلام الطلب",
    badgeEn: "Application Received",
    badgeCls: "bg-sky-100 text-sky-900 border-sky-200 dark:bg-sky-950/60 dark:text-sky-200 dark:border-sky-800",
  };
}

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

  const stage = resolveTimelineStage(statusData?.status || "SUBMITTED");
  const isUni = statusData?.application_type === "UNIVERSITY";
  const displayName = isAr ? brand.brand_name_ar : brand.brand_name_en;

  const timelineSteps = [
    {
      titleAr: "تم استلام الطلب",
      titleEn: "Application Received",
      descAr: "تم تسجيل الاستمارة إلكترونياً وإصدار الرقم المرجعي.",
      descEn: "Digital intake recorded with a verified reference number.",
    },
    {
      titleAr: "قيد المراجعة وتدقيق الوثائق",
      titleEn: "Document Audit & Review",
      descAr: isUni
        ? "تقوم عمادة القبول والتسجيل بمطابقة المعدل والوثائق."
        : "The admissions committee is reviewing documents and seat capacity.",
      descEn: isUni
        ? "The university registrar is auditing transcripts and MOHE eligibility."
        : "The school registrar is auditing uploaded documents and availability.",
    },
    {
      titleAr: stage.isRejected ? "ملاحظات استكمال النواقص" : "مقبول وتم إصدار الرقم الأكاديمي",
      titleEn: stage.isRejected ? "Missing Requirements / Notes" : "Accepted & Academic ID Issued",
      descAr: stage.isRejected
        ? "يرجى مراجعة ملاحظات لجنة القبول بالأسفل."
        : "يمكنك الآن الدخول إلى البوابة الإلكترونية باستخدام بياناتك.",
      descEn: stage.isRejected
        ? "Please check the registrar notes below to complete your file."
        : "You can now sign in to the electronic portal and activate your password.",
    },
  ];

  return (
    <div dir={dir} className="min-h-screen bg-gradient-to-b from-slate-50 via-white to-slate-100 px-6 py-10 text-slate-900 dark:from-slate-950 dark:via-slate-950 dark:to-slate-900 dark:text-slate-100">
      <div className="mx-auto max-w-3xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200/80 bg-white/85 px-6 py-4 shadow-sm backdrop-blur dark:border-white/10 dark:bg-slate-900/85">
          <div>
            <Link href="/" style={{ color: "var(--brand-primary)" }} className="text-xs font-extrabold uppercase tracking-wider">
              {displayName}
            </Link>
            <h1 className="mt-0.5 text-xl font-extrabold">
              {isAr ? "متابعة حالة طلب القبول الإلكتروني" : "Live Application Status Timeline"}
            </h1>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <NextThemeSwitcher compact />
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-semibold dark:border-white/10 dark:bg-slate-800"
            >
              {isAr ? "English" : "العربية"}
            </button>
          </div>
        </header>

        <section className="space-y-6 rounded-2xl border border-slate-200/90 bg-white/95 p-6 shadow-sm backdrop-blur dark:border-white/10 dark:bg-slate-900/90">
          {loading ? (
            <div className="py-10 text-center text-sm text-slate-500">
              {isAr ? "جاري التحقق من حالة الطلب..." : "Checking live application status..."}
            </div>
          ) : errorMsg || !statusData ? (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm font-semibold text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/50 dark:text-rose-200">
              {errorMsg || (isAr ? "رمز التتبع غير صالح." : "Invalid tracking token.")}
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4 dark:border-white/10">
                <div>
                  <div className="text-xs text-slate-500">
                    {isAr ? "الرقم المرجعي للطلب" : "Application Reference No."}
                  </div>
                  <div className="font-mono text-xl font-extrabold">{statusData.reference_no}</div>
                </div>
                <span className={`rounded-full border px-3.5 py-1.5 text-xs font-extrabold ${stage.badgeCls}`}>
                  {isAr ? stage.badgeAr : stage.badgeEn}
                </span>
              </div>

              {/* 3-Step Visual Status Timeline */}
              <ol className="grid gap-3 sm:grid-cols-3">
                {timelineSteps.map((step, idx) => {
                  const completed = idx < stage.stepIndex || (idx === 2 && stage.stepIndex === 2 && !stage.isRejected);
                  const current = idx === stage.stepIndex;
                  const alertState = idx === 2 && stage.isRejected;
                  return (
                    <li
                      key={idx}
                      className={`rounded-xl border p-4 transition ${
                        alertState
                          ? "border-rose-300 bg-rose-50/80 dark:border-rose-800 dark:bg-rose-950/40"
                          : completed
                            ? "border-emerald-300 bg-emerald-50/70 dark:border-emerald-800 dark:bg-emerald-950/40"
                            : current
                              ? "border-indigo-400 bg-indigo-50/80 ring-2 ring-indigo-500/20 dark:border-indigo-700 dark:bg-indigo-950/50"
                              : "border-slate-200 bg-slate-50/60 opacity-70 dark:border-white/10 dark:bg-slate-950/40"
                      }`}
                    >
                      <div className="flex items-center gap-2 text-xs font-extrabold">
                        <span
                          className={`flex h-6 w-6 items-center justify-center rounded-full text-[11px] font-bold ${
                            alertState
                              ? "bg-rose-600 text-white"
                              : completed
                                ? "bg-emerald-600 text-white"
                                : current
                                  ? "bg-indigo-600 text-white"
                                  : "bg-slate-300 text-slate-700 dark:bg-slate-700 dark:text-slate-200"
                          }`}
                        >
                          {completed ? "✓" : alertState ? "!" : idx + 1}
                        </span>
                        <span>{isAr ? step.titleAr : step.titleEn}</span>
                      </div>
                      <p className="mt-2 text-[11px] leading-relaxed text-slate-600 dark:text-slate-400">
                        {isAr ? step.descAr : step.descEn}
                      </p>
                    </li>
                  );
                })}
              </ol>

              {/* Issued Academic ID Highlight when provisioned */}
              {statusData.issued_academic_no && (
                <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border-2 border-emerald-300 bg-emerald-50 p-4 dark:border-emerald-700 dark:bg-emerald-950/50">
                  <div>
                    <div className="text-xs font-bold text-emerald-800 dark:text-emerald-300">
                      {isAr ? "تم إصدار رقمك الأكاديمي بنجاح" : "Your Official Academic ID is Ready"}
                    </div>
                    <div className="mt-1 font-mono text-2xl font-black text-emerald-950 dark:text-white">
                      {statusData.issued_academic_no}
                    </div>
                  </div>
                  <Link
                    href="/login"
                    className="rounded-xl bg-emerald-700 px-4 py-2.5 text-xs font-bold text-white hover:opacity-90"
                  >
                    {isAr ? "تفعيل الحساب والدخول للبوابة" : "Sign In to Student Portal"}
                  </Link>
                </div>
              )}

              {/* Reviewer Notes / Missing Requirements */}
              {statusData.reviewer_notes && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-950 dark:border-amber-800/60 dark:bg-amber-950/40 dark:text-amber-200">
                  <div className="font-extrabold">
                    {isAr ? "ملاحظات لجنة القبول والتسجيل:" : "Registrar Review Notes:"}
                  </div>
                  <p className="mt-1 whitespace-pre-line leading-relaxed">{statusData.reviewer_notes}</p>
                </div>
              )}

              {/* Zero-PII Metadata Summary */}
              <div className="grid gap-3 text-xs sm:grid-cols-2">
                <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-950/70">
                  <div className="text-slate-500">
                    {isUni ? (isAr ? "الكلية" : "Faculty") : isAr ? "الفرع" : "Campus"}
                  </div>
                  <div className="mt-1 font-bold">
                    {isAr
                      ? statusData.faculty_name_ar || statusData.campus_name_ar || statusData.campus_code || "-"
                      : statusData.faculty_name_en || statusData.campus_name_en || statusData.campus_code || "-"}
                  </div>
                </div>
                <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-950/70">
                  <div className="text-slate-500">
                    {isUni ? (isAr ? "التخصص الجامعي" : "Specialization") : isAr ? "الصف / البرنامج" : "Target Grade / Program"}
                  </div>
                  <div className="mt-1 font-bold">
                    {isAr
                      ? statusData.specialization_name_ar || statusData.grade_label_ar || statusData.grade_code || "-"
                      : statusData.specialization_name_en || statusData.grade_label || statusData.grade_code || "-"}
                  </div>
                </div>
                {!isUni && (
                  <>
                    <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-950/70">
                      <div className="text-slate-500">{isAr ? "موعد المقابلة" : "Interview Slot"}</div>
                      <div className="mt-1 font-bold">
                        {statusData.interview_scheduled_at || (isAr ? "غير مجدول بعد" : "Not scheduled yet")}
                      </div>
                    </div>
                    <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-950/70">
                      <div className="text-slate-500">{isAr ? "حالة حجز المقعد" : "Seat Deposit"}</div>
                      <div className="mt-1 font-bold">{statusData.seat_deposit_status || "NOT_REQUIRED"}</div>
                    </div>
                  </>
                )}
              </div>
            </>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4 text-xs dark:border-white/10">
            <Link href="/apply" className="font-bold text-indigo-600 hover:underline dark:text-indigo-400">
              {isAr ? "← العودة إلى بوابة القبول الإلكتروني" : "← Back to Online Admissions"}
            </Link>
            <div className="flex items-center gap-4">
              <Link href="/verify" className="font-semibold text-emerald-700 hover:underline dark:text-emerald-400">
                {isAr ? "التحقق من الشهادات" : "Verify Credentials"}
              </Link>
              <Link href="/login" className="font-semibold text-slate-700 hover:underline dark:text-slate-300">
                {isAr ? "تسجيل الدخول" : "Portal Login"}
              </Link>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
