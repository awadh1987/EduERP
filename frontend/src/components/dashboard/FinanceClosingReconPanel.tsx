"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface ReconSection {
  control_account: string;
  name_en: string;
  name_ar: string;
  subledger_total: number;
  gl_total: number;
  variance: number;
  is_reconciled: boolean;
  mismatches: Array<{ entry_no: string; entry_date: string; description: string; base_amount: number }>;
}

interface SubledgerReconData {
  as_of_date: string;
  base_currency: string;
  all_reconciled: boolean;
  sections: ReconSection[];
}

interface FiscalPeriodRow {
  id: string;
  campus_id?: string | null;
  period_code: string;
  name_en: string;
  name_ar: string;
  start_date: string;
  end_date: string;
  status: string;
}

interface PostClosingTB {
  as_of_date: string;
  base_currency: string;
  is_balanced: boolean;
  all_temporary_accounts_closed: boolean;
  total_debit: number;
  total_credit: number;
  accounts: Array<{ code: string; name_en: string; name_ar: string; account_type: string; net_debit: number; net_credit: number }>;
}

export default function FinanceClosingReconPanel({
  campusId,
  yearId,
}: {
  campusId: string;
  yearId: string;
}) {
  const { locale, isAr } = useLocale();
  const [recon, setRecon] = useState<SubledgerReconData | null>(null);
  const [periods, setPeriods] = useState<FiscalPeriodRow[]>([]);
  const [postTb, setPostTb] = useState<PostClosingTB | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [yeStart, setYeStart] = useState(() => `${new Date().getFullYear()}-01-01`);
  const [yeEnd, setYeEnd] = useState(() => `${new Date().getFullYear()}-12-31`);

  const loadData = useCallback(async () => {
    setErrorMsg(null);
    const cq = campusId ? `?campus_id=${encodeURIComponent(campusId)}` : "";
    try {
      const [rc, pd, tb] = await Promise.all([
        clientApiFetch<SubledgerReconData>(`/api/v1/finance/reports/subledger-reconciliation${cq}`, { locale }).catch(() => null),
        clientApiFetch<FiscalPeriodRow[]>(`/api/v1/finance/periods${cq}`, { locale }).catch(() => []),
        clientApiFetch<PostClosingTB>(`/api/v1/finance/reports/post-closing-trial-balance${cq}`, { locale }).catch(() => null),
      ]);
      setRecon(rc);
      setPeriods(Array.isArray(pd) ? pd : []);
      setPostTb(tb);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load reconciliation & closing data.");
    }
  }, [campusId, locale]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleClosePeriod(periodId: string, targetStatus: "SOFT_CLOSED" | "LOCKED") {
    setBusy(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/finance/periods/${periodId}/close`, {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId || null,
          target_status: targetStatus,
        }),
      });
      setNotice(
        isAr
          ? `تم تغيير حالة الفترة للفرع المحدد إلى ${targetStatus} دون التأثير على الفروع الأخرى.`
          : `Period updated to ${targetStatus} for this campus (other campuses unaffected).`,
      );
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Period close failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleYearEndClose() {
    if (!campusId) return;
    setBusy(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{
        net_surplus_transferred: number;
        retained_earnings_account: string;
      }>("/api/v1/finance/periods/year-end-close", {
        method: "POST",
        locale,
        body: JSON.stringify({
          campus_id: campusId,
          academic_year_id: yearId || null,
          start_date: yeStart,
          end_date: yeEnd,
          lock_all_campuses: false,
        }),
      });
      setNotice(
        isAr
          ? `تم الإقفال السنوي بنجاح وترحيل صافي النتيجة (${res.net_surplus_transferred.toFixed(2)}) إلى الأرباح المحتجزة (${res.retained_earnings_account}).`
          : `Year-End Close posted: transferred ${res.net_surplus_transferred.toFixed(2)} to GL ${res.retained_earnings_account}.`,
      );
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Year-end closing failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      {notice && <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 font-semibold text-emerald-900">{notice}</div>}
      {errorMsg && <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 font-semibold text-rose-800">{errorMsg}</div>}

      {/* 1. Subledger-to-GL Reconciliation */}
      <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-bold">
              {isAr ? "مطابقة الدفاتر الفرعية مع دفتر الأستاذ العام (AR / AP / 2100)" : "Subledger-to-GL Control Account Reconciliation"}
            </h3>
            {recon && (
              <p className="text-slate-500">
                {recon.as_of_date} · {recon.base_currency} ·{" "}
                <span className={recon.all_reconciled ? "font-bold text-emerald-700" : "font-bold text-rose-700"}>
                  {recon.all_reconciled ? (isAr ? "متطابق 100%" : "100% Reconciled") : isAr ? "يوجد فرق يتطلب مراجعة" : "Variance Detected"}
                </span>
              </p>
            )}
          </div>
          <div className="flex gap-2">
            <a
              href={`/api/v1/finance/reports/subledger-reconciliation/export?format=csv${campusId ? `&campus_id=${campusId}` : ""}`}
              target="_blank"
              rel="noreferrer"
              className="rounded-lg border px-3 py-1.5 font-semibold hover:bg-slate-50"
            >
              CSV
            </a>
            <a
              href={`/api/v1/finance/reports/subledger-reconciliation/export?format=pdf${campusId ? `&campus_id=${campusId}` : ""}`}
              target="_blank"
              rel="noreferrer"
              className="rounded-lg border border-indigo-200 px-3 py-1.5 font-semibold text-indigo-700 hover:bg-indigo-50"
            >
              PDF
            </a>
          </div>
        </div>

        {recon && (
          <div className="mt-3 grid gap-3 md:grid-cols-3">
            {recon.sections.map((s) => (
              <div key={s.control_account} className="rounded-xl border bg-slate-50/70 p-3.5 dark:border-white/10 dark:bg-slate-800/50">
                <div className="flex items-center justify-between">
                  <span className="font-mono font-bold text-indigo-600">GL {s.control_account}</span>
                  <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${s.is_reconciled ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"}`}>
                    {s.is_reconciled ? "OK (Δ 0.00)" : `Δ ${s.variance.toFixed(2)}`}
                  </span>
                </div>
                <div className="mt-1 font-bold">{isAr ? s.name_ar : s.name_en}</div>
                <div className="mt-2 space-y-0.5 font-mono text-[11px]">
                  <div className="flex justify-between"><span>{isAr ? "الفرعي" : "Subledger"}:</span><b>{s.subledger_total.toFixed(2)}</b></div>
                  <div className="flex justify-between"><span>{isAr ? "الأستاذ العام" : "GL Control"}:</span><b>{s.gl_total.toFixed(2)}</b></div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 2. Per-Campus Fiscal Periods & Year-End Close */}
      <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-3 dark:border-white/10">
          <div>
            <h3 className="text-sm font-bold">{isAr ? "إقفال الفترات المالية والإقفال السنوي للفرع" : "Per-Campus Fiscal Periods & Year-End Closing"}</h3>
            <p className="text-slate-500">
              {isAr ? "ترحيل صافي الربح/الخسارة إلى الأرباح المحتجزة (3200) مع الحفاظ على قائمة الدخل للسنوات المقفلة" : "Closes 4xxx/5xxx to Retained Earnings (3200) while preserving closed-year P&L"}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input type="date" value={yeStart} onChange={(e) => setYeStart(e.target.value)} className="rounded-lg border px-2 py-1 font-mono dark:bg-slate-950" />
            <input type="date" value={yeEnd} onChange={(e) => setYeEnd(e.target.value)} className="rounded-lg border px-2 py-1 font-mono dark:bg-slate-950" />
            <button type="button" disabled={busy || !campusId} onClick={handleYearEndClose} className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white disabled:opacity-50">
              {isAr ? "تنفيذ الإقفال السنوي" : "Execute Year-End Close"}
            </button>
          </div>
        </div>

        <div className="mt-3 max-h-60 overflow-y-auto">
          <table className="w-full text-start">
            <thead className="bg-slate-50 dark:bg-slate-800">
              <tr>
                <th className="px-3 py-2">{isAr ? "الفترة" : "Period"}</th>
                <th className="px-3 py-2">{isAr ? "النطاق" : "Scope"}</th>
                <th className="px-3 py-2">{isAr ? "التواريخ" : "Dates"}</th>
                <th className="px-3 py-2">{isAr ? "الحالة" : "Status"}</th>
                <th className="px-3 py-2">{isAr ? "إجراءات" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y font-mono dark:divide-white/5">
              {periods.slice(0, 18).map((p) => (
                <tr key={p.id}>
                  <td className="px-3 py-1.5 font-bold">{p.period_code}</td>
                  <td className="px-3 py-1.5">{p.campus_id ? (isAr ? "خاص بالفرع" : "Campus") : (isAr ? "عام" : "Shared")}</td>
                  <td className="px-3 py-1.5">{p.start_date} → {p.end_date}</td>
                  <td className="px-3 py-1.5 font-bold">{p.status}</td>
                  <td className="px-3 py-1.5">
                    {p.status !== "LOCKED" && (
                      <div className="flex gap-1">
                        <button type="button" disabled={busy} onClick={() => handleClosePeriod(p.id, "SOFT_CLOSED")} className="rounded border px-2 py-0.5 text-[11px] font-semibold">
                          Soft Close
                        </button>
                        <button type="button" disabled={busy} onClick={() => handleClosePeriod(p.id, "LOCKED")} className="rounded bg-slate-900 px-2 py-0.5 text-[11px] font-bold text-white">
                          Lock
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* 3. Post-Closing Trial Balance */}
      {postTb && (
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-bold">{isAr ? "ميزان المراجعة بعد الإقفال (Post-Closing TB)" : "Post-Closing Trial Balance"}</h3>
            <span className={`rounded-full px-2.5 py-0.5 font-mono text-[11px] font-bold ${postTb.is_balanced ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"}`}>
              DR {postTb.total_debit.toFixed(2)} = CR {postTb.total_credit.toFixed(2)} · {postTb.all_temporary_accounts_closed ? (isAr ? "حسابات النتيجة مقفلة" : "P&L Closed") : (isAr ? "قبل الإقفال" : "P&L Open")}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
