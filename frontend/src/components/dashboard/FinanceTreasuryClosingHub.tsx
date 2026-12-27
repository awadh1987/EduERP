"use client";

import React, { useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import FinanceCashBankPanel from "@/components/dashboard/FinanceCashBankPanel";
import FinanceClosingReconPanel from "@/components/dashboard/FinanceClosingReconPanel";

export default function FinanceTreasuryClosingHub({
  activeCampusId = "",
  activeYearId = "",
}: {
  activeCampusId?: string;
  activeYearId?: string;
}) {
  const { locale, isAr } = useLocale();
  const [tab, setTab] = useState<"cash_bank" | "closing_recon">("cash_bank");
  const [fallbackCampusId, setFallbackCampusId] = useState("");
  const [fallbackYearId, setFallbackYearId] = useState("");

  useEffect(() => {
    if (!activeCampusId) {
      clientApiFetch<Array<{ id: string }>>("/api/v1/sis/campuses", { locale })
        .then((list) => {
          if (Array.isArray(list) && list[0]?.id) setFallbackCampusId(list[0].id);
        })
        .catch(() => {});
    }
    if (!activeYearId) {
      clientApiFetch<Array<{ id: string; is_current?: boolean }>>("/api/v1/academics/years", { locale })
        .then((list) => {
          if (Array.isArray(list) && list.length > 0) {
            const cur = list.find((y) => y.is_current) || list[0];
            if (cur?.id) setFallbackYearId(cur.id);
          }
        })
        .catch(() => {});
    }
  }, [activeCampusId, activeYearId, locale]);

  const effectiveCampusId = activeCampusId || fallbackCampusId;
  const effectiveYearId = activeYearId || fallbackYearId;

  return (
    <div className="space-y-4 text-xs">
      <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900">
        <button
          type="button"
          onClick={() => setTab("cash_bank")}
          className={`rounded-lg px-3.5 py-2 font-bold transition ${
            tab === "cash_bank"
              ? "bg-indigo-600 text-white shadow-xs"
              : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
          }`}
        >
          {isAr ? "الخزينة والبنوك والشيكات والعُهد" : "Cash, Banks, Cheques & Petty Cash"}
        </button>
        <button
          type="button"
          onClick={() => setTab("closing_recon")}
          className={`rounded-lg px-3.5 py-2 font-bold transition ${
            tab === "closing_recon"
              ? "bg-indigo-600 text-white shadow-xs"
              : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
          }`}
        >
          {isAr ? "مطابقة الدفاتر وإقفال الفترات المالية" : "Subledger Reconciliation & Fiscal Closing"}
        </button>
      </div>

      {tab === "cash_bank" ? (
        <FinanceCashBankPanel campusId={effectiveCampusId} />
      ) : (
        <FinanceClosingReconPanel campusId={effectiveCampusId} yearId={effectiveYearId} />
      )}
    </div>
  );
}
