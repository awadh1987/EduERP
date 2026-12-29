"use client";

import React, { useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface TenantMinistryRow {
  tenant_id: string;
  slug: string;
  name_ar: string;
  name_en: string;
  institution_type: string;
  institution_sector: string;
  status: string;
  profile_configured: boolean;
  ministry_authority: string | null;
  statistical_institution_code?: string | null;
  license_number: string | null;
  license_expiry_date: string | null;
  license_days_remaining: number | null;
  governorate_name_ar: string | null;
  directorate_name_ar: string | null;
  accreditation_status: string | null;
  active_api_clients: number;
  latest_batch_status: string | null;
}

export default function SuperAdminMinistryCompliancePanel() {
  const { locale } = useLocale();
  const isAr = locale !== "en";
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [summary, setSummary] = useState<{
    total_tenants: number;
    configured_tenants: number;
    expiring_within_90_days: number;
    total_active_api_clients: number;
  } | null>(null);
  const [rows, setRows] = useState<TenantMinistryRow[]>([]);

  useEffect(() => {
    setLoading(true);
    setError(null);
    clientApiFetch<{
      summary: {
        total_tenants: number;
        configured_tenants: number;
        expiring_within_90_days: number;
        total_active_api_clients: number;
      };
      tenants: TenantMinistryRow[];
    }>("/api/v1/super-admin/ministry/overview", { locale })
      .then((res) => {
        setSummary(res.summary);
        setRows(res.tenants || []);
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "Failed to load ministry compliance."))
      .finally(() => setLoading(false));
  }, [locale]);

  return (
    <div className="space-y-4">
      {summary && (
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="text-xs font-semibold text-slate-500">{isAr ? "إجمالي المنشآت" : "Total Tenants"}</div>
            <div className="mt-1 text-2xl font-extrabold">{summary.total_tenants}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="text-xs font-semibold text-slate-500">{isAr ? "مرتبطة بملف وزاري" : "Configured Profiles"}</div>
            <div className="mt-1 text-2xl font-extrabold text-emerald-700">{summary.configured_tenants}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="text-xs font-semibold text-slate-500">{isAr ? "تراخيص تنتهي خلال 90 يوم" : "Expiring ≤ 90 Days"}</div>
            <div className="mt-1 text-2xl font-extrabold text-amber-600">{summary.expiring_within_90_days}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="text-xs font-semibold text-slate-500">{isAr ? "مفاتيح بوابة الوزارة النشطة" : "Active Gateway Keys"}</div>
            <div className="mt-1 text-2xl font-extrabold text-indigo-700">{summary.total_active_api_clients}</div>
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">{error}</div>
      )}

      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
        <h3 className="mb-3 text-sm font-extrabold">
          {isAr ? "حالة الربط الوزاري والاعتماد الأكاديمي عبر المنشآت" : "Ministry Compliance & Gateway Health Across Tenants"}
        </h3>
        {loading ? (
          <div className="p-6 text-center text-xs text-slate-500">{isAr ? "جاري التحميل..." : "Loading..."}</div>
        ) : (
          <table className="w-full text-start text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="p-2">{isAr ? "المنشأة" : "Institution"}</th>
                <th className="p-2">{isAr ? "الجهة الوزارية" : "Authority"}</th>
                <th className="p-2">{isAr ? "رقم الترخيص" : "License No."}</th>
                <th className="p-2">{isAr ? "المحافظة / المديرية" : "Governorate"}</th>
                <th className="p-2">{isAr ? "الاعتماد" : "Accreditation"}</th>
                <th className="p-2">{isAr ? "مفاتيح API" : "API Keys"}</th>
                <th className="p-2">{isAr ? "آخر دفعة" : "Latest Sync"}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.tenant_id} className="border-b border-slate-100 dark:border-white/5">
                  <td className="p-2 font-bold">
                    {isAr ? r.name_ar : r.name_en} <span className="font-mono text-[10px] text-slate-400">({r.slug})</span>
                  </td>
                  <td className="p-2">{r.ministry_authority || "—"}</td>
                  <td className="p-2 font-mono">{r.license_number || "—"}</td>
                  <td className="p-2">
                    {r.governorate_name_ar || "—"} {r.directorate_name_ar ? `/ ${r.directorate_name_ar}` : ""}
                  </td>
                  <td className="p-2">{r.accreditation_status || "UNCONFIGURED"}</td>
                  <td className="p-2 font-bold">{r.active_api_clients}</td>
                  <td className="p-2">{r.latest_batch_status || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
