"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface CampusExecutiveRow {
  campus_id: string;
  code: string;
  name_en: string;
  name_ar: string;
  city?: string | null;
  enrolled_students: number;
  attendance_records: number;
  attendance_rate_pct: number;
  invoiced_net: number;
  collected_amount: number;
  collection_rate_pct: number;
  invoice_count: number;
  budget_planned: number;
  budget_actual: number;
  budget_execution_pct: number;
  appropriations_allocated: number;
  appropriations_disbursed: number;
}

interface CrossCampusOverviewPayload {
  tenant_slug: string;
  institution_type: string;
  sector_type: string;
  currency_code: string;
  attendance_window_days: number;
  totals: {
    total_campuses: number;
    total_enrolled_students: number;
    avg_attendance_rate_pct: number;
    total_invoiced_net: number;
    total_collected_amount: number;
    collection_rate_pct: number;
    total_budget_planned: number;
    total_budget_actual: number;
    budget_execution_pct: number;
    total_appropriations_allocated: number;
    total_appropriations_disbursed: number;
  };
  campuses: CampusExecutiveRow[];
}

export default function GroupExecutiveOverviewPanel({
  academicYearId,
}: {
  academicYearId?: string;
}) {
  const { locale, isAr } = useLocale();
  const [data, setData] = useState<CrossCampusOverviewPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [windowDays, setWindowDays] = useState(30);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const qs = new URLSearchParams({ attendance_days: String(windowDays) });
      if (academicYearId) qs.set("academic_year_id", academicYearId);
      const res = await clientApiFetch<CrossCampusOverviewPayload>(
        `/api/v1/analytics/cross-campus-overview?${qs.toString()}`,
        { locale },
      );
      setData(res);
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : isAr
            ? "تعذر تحميل النظرة التنفيذية الموحدة للفروع."
            : "Failed to load cross-campus executive overview.",
      );
    } finally {
      setLoading(false);
    }
  }, [academicYearId, windowDays, locale, isAr]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const cur = data?.currency_code || "USD";

  return (
    <div className="space-y-5 text-xs">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-indigo-200 bg-gradient-to-r from-indigo-50 to-sky-50 p-4 dark:border-indigo-500/30 dark:from-indigo-950/40 dark:to-sky-950/30">
        <div>
          <span className="rounded-full bg-indigo-600 px-2.5 py-0.5 text-[10px] font-extrabold text-white">
            {isAr ? "الإدارة المركزية للمجموعة (Group HQ)" : "Multi-Campus Group HQ"}
          </span>
          <h2 className="mt-1.5 text-sm font-extrabold text-slate-900 dark:text-white">
            {isAr
              ? "النظرة التنفيذية الموحدة لمقارنة الفروع"
              : "Cross-Campus Executive Overview & Consolidation"}
          </h2>
          <p className="text-[11px] text-slate-600 dark:text-slate-300">
            {isAr
              ? "مقارنة فورية للتسجيل الطلابي، نسب الحضور، التحصيل المالي، وتنفيذ الموازنة عبر جميع الفروع النشطة."
              : "Live side-by-side comparison of enrollment, attendance, fee collections & budget execution across all active campuses."}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={windowDays}
            onChange={(e) => setWindowDays(Number(e.target.value))}
            className="rounded-lg border bg-white px-3 py-1.5 font-semibold dark:border-white/15 dark:bg-slate-900"
          >
            <option value={14}>{isAr ? "آخر 14 يوماً" : "Last 14 Days"}</option>
            <option value={30}>{isAr ? "آخر 30 يوماً" : "Last 30 Days"}</option>
            <option value={90}>{isAr ? "آخر 90 يوماً" : "Last 90 Days"}</option>
          </select>
          <button
            type="button"
            onClick={() => void loadOverview()}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-700"
          >
            {isAr ? "تحديث" : "Refresh"}
          </button>
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 font-semibold text-rose-800">
          {errorMsg}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border bg-white p-10 text-center text-slate-500 dark:border-white/10 dark:bg-slate-900">
          {isAr ? "جاري تجميع مؤشرات الأداء لجميع الفروع..." : "Aggregating live KPIs across all campuses..."}
        </div>
      ) : !data ? null : (
        <>
          {/* Group Totals KPI Strip */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="text-[11px] text-slate-500">{isAr ? "الفروع النشطة" : "Active Campuses"}</div>
              <div className="mt-1 font-mono text-xl font-extrabold text-indigo-700 dark:text-indigo-300">
                {data.totals.total_campuses}
              </div>
            </div>
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="text-[11px] text-slate-500">{isAr ? "إجمالي الطلاب المسجلين" : "Total Enrollment"}</div>
              <div className="mt-1 font-mono text-xl font-extrabold">
                {data.totals.total_enrolled_students.toLocaleString()}
              </div>
            </div>
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="text-[11px] text-slate-500">{isAr ? "متوسط نسبة الحضور" : "Avg Attendance"}</div>
              <div className="mt-1 font-mono text-xl font-extrabold text-emerald-700 dark:text-emerald-400">
                {data.totals.avg_attendance_rate_pct}%
              </div>
            </div>
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="text-[11px] text-slate-500">{isAr ? "التحصيل المالي / المفوتر" : "Collected / Invoiced"}</div>
              <div className="mt-1 font-mono text-sm font-extrabold text-sky-700 dark:text-sky-400">
                {data.totals.total_collected_amount.toLocaleString()} / {data.totals.total_invoiced_net.toLocaleString()} {cur}
              </div>
              <div className="mt-0.5 text-[10px] font-semibold text-slate-500">
                {data.totals.collection_rate_pct}% {isAr ? "نسبة التحصيل" : "collected"}
              </div>
            </div>
            <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
              <div className="text-[11px] text-slate-500">{isAr ? "تنفيذ الموازنة الموحدة" : "Budget Execution"}</div>
              <div className="mt-1 font-mono text-xl font-extrabold text-amber-700 dark:text-amber-400">
                {data.totals.budget_execution_pct}%
              </div>
              <div className="mt-0.5 font-mono text-[10px] text-slate-500">
                {data.totals.total_budget_actual.toLocaleString()} / {data.totals.total_budget_planned.toLocaleString()} {cur}
              </div>
            </div>
          </div>

          {/* Per-Campus Comparison Matrix */}
          <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
            <table className="w-full text-start">
              <thead className="border-b bg-slate-50 dark:bg-slate-800">
                <tr>
                  <th className="px-4 py-3">{isAr ? "الفرع / المجمع" : "Campus"}</th>
                  <th className="px-4 py-3">{isAr ? "الطلاب" : "Enrolled"}</th>
                  <th className="px-4 py-3">{isAr ? "نسبة الحضور" : "Attendance"}</th>
                  <th className="px-4 py-3">{isAr ? "الإيرادات والتحصيل" : "Revenue / Collections"}</th>
                  <th className="px-4 py-3">{isAr ? "الموازنة مقابل الفعلي" : "Budget Execution"}</th>
                </tr>
              </thead>
              <tbody className="divide-y dark:divide-white/5">
                {data.campuses.map((c) => (
                  <tr key={c.campus_id}>
                    <td className="px-4 py-3">
                      <div className="font-bold">{isAr ? c.name_ar : c.name_en}</div>
                      <div className="font-mono text-[10px] text-slate-500">
                        {c.code} {c.city ? `· ${c.city}` : ""}
                      </div>
                    </td>
                    <td className="px-4 py-3 font-mono font-extrabold">{c.enrolled_students}</td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-bold">{c.attendance_rate_pct}%</span>
                        <div className="h-1.5 w-20 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                          <div
                            className="h-full rounded-full bg-emerald-500"
                            style={{ width: `${Math.min(100, c.attendance_rate_pct)}%` }}
                          />
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-mono font-bold">
                        {c.collected_amount.toLocaleString()} / {c.invoiced_net.toLocaleString()} {cur}
                      </div>
                      <div className="mt-1 flex items-center gap-2">
                        <div className="h-1.5 w-24 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                          <div
                            className="h-full rounded-full bg-sky-500"
                            style={{ width: `${Math.min(100, c.collection_rate_pct)}%` }}
                          />
                        </div>
                        <span className="font-mono text-[10px] text-slate-500">{c.collection_rate_pct}%</span>
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-mono font-bold">
                        {c.budget_actual.toLocaleString()} / {c.budget_planned.toLocaleString()} {cur}
                      </div>
                      <div className="mt-1 flex items-center gap-2">
                        <div className="h-1.5 w-24 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                          <div
                            className={`h-full rounded-full ${
                              c.budget_execution_pct > 95
                                ? "bg-rose-600"
                                : c.budget_execution_pct > 75
                                  ? "bg-amber-500"
                                  : "bg-indigo-600"
                            }`}
                            style={{ width: `${Math.min(100, c.budget_execution_pct)}%` }}
                          />
                        </div>
                        <span className="font-mono text-[10px] text-slate-500">{c.budget_execution_pct}%</span>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
