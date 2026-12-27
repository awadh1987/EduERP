"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  BulkActionBar,
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  downloadBulkBinary,
  useBulkSelection,
} from "@/components/shared/CrudPrimitives";

type AssetsCcTab = "fixed_assets" | "cost_centers";

interface FixedAssetRow {
  id: string;
  asset_tag: string;
  campus_id: string;
  name_en: string;
  name_ar: string;
  category: string;
  acquisition_date: string;
  currency_code: string;
  acquisition_cost: number;
  base_acquisition_cost: number;
  residual_value: number;
  useful_life_months: number;
  accumulated_depreciation: number;
  net_book_value: number;
  monthly_depreciation: number;
  asset_gl_code: string;
  accum_depr_gl_code: string;
  depr_expense_gl_code: string;
  cost_center_id?: string | null;
  cost_center_code?: string | null;
  status: string;
  disposal_date?: string | null;
  disposal_proceeds?: number | null;
  depreciation_months_posted: number;
}

interface DeprPreview {
  period_month: string;
  eligible_count: number;
  total_depreciation: number;
  items: Array<{
    asset_id: string;
    asset_tag: string;
    name_en: string;
    name_ar: string;
    monthly_amount: number;
    already_posted: boolean;
    will_post: boolean;
  }>;
}

interface CostCenterRow {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  campus_id?: string | null;
  center_type: "CAMPUS" | "DEPARTMENT" | "PROGRAM" | "TRANSPORT" | "FACILITIES" | "ADMIN";
  manager_name?: string | null;
  budget_annual: number;
  is_active: boolean;
  total_revenue: number;
  total_expense: number;
  net_surplus: number;
  active_asset_count: number;
  journal_line_count: number;
}

interface CostCenterPnl {
  start_date: string;
  end_date: string;
  base_currency: string;
  total_revenue: number;
  total_expense: number;
  total_net_surplus: number;
  centers: Array<{
    cost_center_id?: string | null;
    code: string;
    name_en: string;
    name_ar: string;
    center_type: string;
    budget_annual: number;
    revenue: number;
    expense: number;
    net_surplus: number;
    budget_utilization_pct: number;
  }>;
}

interface CampusOpt {
  id: string;
  name_en?: string;
  name_ar?: string;
}

const fmt = (n: number | undefined | null) =>
  Number(n ?? 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export default function FinanceAssetsCostCentersHub({
  activeCampusId = "",
}: {
  activeCampusId?: string;
}) {
  const { locale, isAr } = useLocale();
  const [tab, setTab] = useState<AssetsCcTab>("fixed_assets");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [modalErr, setModalErr] = useState<string | null>(null);

  const [campuses, setCampuses] = useState<CampusOpt[]>([]);
  const effectiveCampusId = activeCampusId || campuses[0]?.id || "";
  const todayStr = useMemo(() => new Date().toISOString().slice(0, 10), []);
  const yearStartStr = useMemo(() => `${new Date().getFullYear()}-01-01`, []);
  const curMonthStr = useMemo(() => new Date().toISOString().slice(0, 7), []);

  // Fixed Assets state
  const [assets, setAssets] = useState<FixedAssetRow[]>([]);
  const [aSearch, setASearch] = useState("");
  const [aStatus, setAStatus] = useState("");
  const [assetModalOpen, setAssetModalOpen] = useState(false);
  const [editingAsset, setEditingAsset] = useState<FixedAssetRow | null>(null);
  const [assetForm, setAssetForm] = useState({
    asset_tag: "",
    name_en: "",
    name_ar: "",
    category: "SCHOOL_BUSES",
    acquisition_date: todayStr,
    currency_code: "YER",
    acquisition_cost: "",
    residual_value: "0.00",
    useful_life_months: "60",
    funding_account_code: "1102" as "2010" | "1102" | "1101",
    cost_center_id: "",
  });

  // Monthly Depreciation state
  const [deprMonth, setDeprMonth] = useState(curMonthStr);
  const [deprPreview, setDeprPreview] = useState<DeprPreview | null>(null);

  // Disposal modal
  const [disposingAsset, setDisposingAsset] = useState<FixedAssetRow | null>(null);
  const [dispForm, setDispForm] = useState({
    disposal_date: todayStr,
    disposal_proceeds: "0.00",
    proceeds_account_code: "1102" as "1102" | "1101",
  });

  // Cost Centers state
  const [costCenters, setCostCenters] = useState<CostCenterRow[]>([]);
  const [ccPnl, setCcPnl] = useState<CostCenterPnl | null>(null);
  const [pnlStart, setPnlStart] = useState(yearStartStr);
  const [pnlEnd, setPnlEnd] = useState(todayStr);
  const [ccSearch, setCcSearch] = useState("");
  const [ccModalOpen, setCcModalOpen] = useState(false);
  const [editingCc, setEditingCc] = useState<CostCenterRow | null>(null);
  const [deletingCc, setDeletingCc] = useState<CostCenterRow | null>(null);
  const [ccForm, setCcForm] = useState({
    code: "",
    name_en: "",
    name_ar: "",
    center_type: "DEPARTMENT" as CostCenterRow["center_type"],
    manager_name: "",
    budget_annual: "0.00",
    is_active: true,
  });

  useEffect(() => {
    clientApiFetch<CampusOpt[]>("/api/v1/sis/campuses", { locale })
      .then((list) => {
        if (Array.isArray(list)) setCampuses(list);
      })
      .catch(() => {});
  }, [locale]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    const cq = activeCampusId ? `campus_id=${encodeURIComponent(activeCampusId)}` : "";
    try {
      const ccList = await clientApiFetch<CostCenterRow[]>(`/api/v1/finance/cost-centers${cq ? `?${cq}` : ""}`, { locale });
      setCostCenters(Array.isArray(ccList) ? ccList : []);
      if (tab === "fixed_assets") {
        const qs = new URLSearchParams();
        if (activeCampusId) qs.set("campus_id", activeCampusId);
        if (aStatus) qs.set("status", aStatus);
        if (aSearch.trim()) qs.set("search", aSearch.trim());
        const aList = await clientApiFetch<FixedAssetRow[]>(`/api/v1/finance/assets?${qs}`, { locale });
        setAssets(Array.isArray(aList) ? aList : []);
      } else {
        const qs = new URLSearchParams({ start_date: pnlStart, end_date: pnlEnd });
        if (activeCampusId) qs.set("campus_id", activeCampusId);
        const pnl = await clientApiFetch<CostCenterPnl>(`/api/v1/finance/cost-centers/pnl?${qs}`, { locale });
        setCcPnl(pnl);
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load assets & cost centers.");
    } finally {
      setLoading(false);
    }
  }, [aSearch, aStatus, activeCampusId, locale, pnlEnd, pnlStart, tab]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const assetKpis = useMemo(
    () =>
      assets.reduce(
        (acc, a) => ({
          cost: acc.cost + (a.status !== "DISPOSED" ? a.base_acquisition_cost : 0),
          accum: acc.accum + (a.status !== "DISPOSED" ? a.accumulated_depreciation : 0),
          nbv: acc.nbv + (a.status !== "DISPOSED" ? a.net_book_value : 0),
          active: acc.active + (a.status === "ACTIVE" ? 1 : 0),
        }),
        { cost: 0, accum: 0, nbv: 0, active: 0 },
      ),
    [assets],
  );

  async function handleSaveAsset(e: React.FormEvent) {
    e.preventDefault();
    if (!effectiveCampusId) return;
    setBusy(true);
    setModalErr(null);
    try {
      if (editingAsset) {
        await clientApiFetch(`/api/v1/finance/assets/${editingAsset.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: assetForm.name_en.trim(),
            name_ar: assetForm.name_ar.trim(),
            category: assetForm.category,
            cost_center_id: assetForm.cost_center_id || null,
          }),
        });
        setNotice(isAr ? `تم تحديث بيانات الأصل ${editingAsset.asset_tag}.` : `Updated asset ${editingAsset.asset_tag}.`);
      } else {
        const res = await clientApiFetch<{ asset_tag: string }>("/api/v1/finance/assets", {
          method: "POST",
          locale,
          body: JSON.stringify({
            asset_tag: assetForm.asset_tag.trim().toUpperCase(),
            campus_id: effectiveCampusId,
            name_en: assetForm.name_en.trim(),
            name_ar: assetForm.name_ar.trim(),
            category: assetForm.category,
            acquisition_date: assetForm.acquisition_date,
            currency_code: assetForm.currency_code.trim().toUpperCase(),
            acquisition_cost: Number(assetForm.acquisition_cost),
            residual_value: Number(assetForm.residual_value) || 0,
            useful_life_months: Number(assetForm.useful_life_months),
            funding_account_code: assetForm.funding_account_code,
            cost_center_id: assetForm.cost_center_id || null,
          }),
        });
        setNotice(isAr ? `تم رسملة الأصل ${res.asset_tag} وترحيل قيد الاستحواذ.` : `Capitalized asset ${res.asset_tag} and posted GL entry.`);
      }
      setAssetModalOpen(false);
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save fixed asset.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePreviewDepreciation() {
    if (!effectiveCampusId) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const prev = await clientApiFetch<DeprPreview>(
        `/api/v1/finance/assets/depreciation/preview?campus_id=${encodeURIComponent(effectiveCampusId)}&period_month=${encodeURIComponent(deprMonth)}`,
        { locale },
      );
      setDeprPreview(prev);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to preview depreciation.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRunDepreciation() {
    if (!effectiveCampusId) return;
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ assets_depreciated: number; total_depreciation: number }>(
        "/api/v1/finance/assets/depreciation/run",
        {
          method: "POST",
          locale,
          body: JSON.stringify({ campus_id: effectiveCampusId, period_month: deprMonth }),
        },
      );
      setNotice(
        isAr
          ? `تم تشغيل الإهلاك الشهري (${deprMonth}): ${res.assets_depreciated} أصل بإجمالي ${fmt(res.total_depreciation)}.`
          : `Posted monthly depreciation (${deprMonth}): ${res.assets_depreciated} asset(s), total ${fmt(res.total_depreciation)}.`,
      );
      setDeprPreview(null);
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Depreciation run failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDisposeAsset(e: React.FormEvent) {
    e.preventDefault();
    if (!disposingAsset) return;
    setBusy(true);
    setModalErr(null);
    try {
      const res = await clientApiFetch<{ asset_tag: string; gain: number; loss: number }>(
        `/api/v1/finance/assets/${disposingAsset.id}/dispose`,
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            disposal_date: dispForm.disposal_date,
            disposal_proceeds: Number(dispForm.disposal_proceeds) || 0,
            proceeds_account_code: dispForm.proceeds_account_code,
          }),
        },
      );
      setDisposingAsset(null);
      setNotice(
        isAr
          ? `تم استبعاد الأصل ${res.asset_tag} (ربح: ${fmt(res.gain)} · خسارة: ${fmt(res.loss)}).`
          : `Disposed asset ${res.asset_tag} (Gain: ${fmt(res.gain)} · Loss: ${fmt(res.loss)}).`,
      );
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Asset disposal failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveCostCenter(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      if (editingCc) {
        await clientApiFetch(`/api/v1/finance/cost-centers/${editingCc.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: ccForm.name_en.trim(),
            name_ar: ccForm.name_ar.trim(),
            center_type: ccForm.center_type,
            manager_name: ccForm.manager_name.trim() || null,
            budget_annual: Number(ccForm.budget_annual) || 0,
            is_active: ccForm.is_active,
          }),
        });
        setNotice(isAr ? `تم تحديث مركز التكلفة ${editingCc.code}.` : `Updated cost center ${editingCc.code}.`);
      } else {
        await clientApiFetch("/api/v1/finance/cost-centers", {
          method: "POST",
          locale,
          body: JSON.stringify({
            code: ccForm.code.trim().toUpperCase(),
            name_en: ccForm.name_en.trim(),
            name_ar: ccForm.name_ar.trim(),
            campus_id: activeCampusId || null,
            center_type: ccForm.center_type,
            manager_name: ccForm.manager_name.trim() || null,
            budget_annual: Number(ccForm.budget_annual) || 0,
          }),
        });
        setNotice(isAr ? "تم إنشاء مركز التكلفة بنجاح." : "Cost center created.");
      }
      setCcModalOpen(false);
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save cost center.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteCostCenter() {
    if (!deletingCc) return;
    setBusy(true);
    setModalErr(null);
    try {
      await clientApiFetch(`/api/v1/finance/cost-centers/${deletingCc.id}`, { method: "DELETE", locale });
      setDeletingCc(null);
      setNotice(isAr ? "تم حذف مركز التكلفة." : "Cost center deleted.");
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to delete cost center.");
    } finally {
      setBusy(false);
    }
  }

  const filteredCcs = useMemo(() => {
    const q = ccSearch.trim().toLowerCase();
    if (!q) return costCenters;
    return costCenters.filter(
      (c) => c.code.toLowerCase().includes(q) || c.name_en.toLowerCase().includes(q) || c.name_ar.toLowerCase().includes(q),
    );
  }, [ccSearch, costCenters]);

  const assetSel = useBulkSelection(assets, (a) => a.id);
  const ccSel = useBulkSelection(filteredCcs, (c) => c.id);

  function exportRowsCsv(filename: string, headers: string[], dataRows: Array<Array<string | number>>) {
    const csvBody =
      "\uFEFF" +
      [headers, ...dataRows]
        .map((r) => r.map((cell) => `"${String(cell ?? "").replace(/"/g, '""')}"`).join(","))
        .join("\n");
    const blob = new Blob([csvBody], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-4 text-xs">
      <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900">
        <button
          type="button"
          onClick={() => { setTab("fixed_assets"); setNotice(null); setErrorMsg(null); }}
          className={`rounded-lg px-3.5 py-2 font-bold ${tab === "fixed_assets" ? "bg-indigo-600 text-white" : "text-slate-700 hover:bg-slate-100"}`}
        >
          {isAr ? "الأصول الثابتة والإهلاك (Fixed Assets)" : "Fixed Assets & Depreciation"}
        </button>
        <button
          type="button"
          onClick={() => { setTab("cost_centers"); setNotice(null); setErrorMsg(null); }}
          className={`rounded-lg px-3.5 py-2 font-bold ${tab === "cost_centers" ? "bg-indigo-600 text-white" : "text-slate-700 hover:bg-slate-100"}`}
        >
          {isAr ? "مراكز التكلفة (Cost Centers)" : "Cost Centers & P&L"}
        </button>
      </div>

      {notice && <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 font-semibold text-emerald-900">{notice}</div>}
      {errorMsg && <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 font-semibold text-rose-800">{errorMsg}</div>}

      {/* TAB 1: Fixed Assets */}
      {tab === "fixed_assets" && (
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-4">
            <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "الأصول النشطة" : "Active Assets"}</div>
              <div className="mt-1 font-mono text-lg font-extrabold">{assetKpis.active}</div>
            </div>
            <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "التكلفة التاريخية" : "Acquisition Cost"}</div>
              <div className="mt-1 font-mono text-lg font-extrabold">{fmt(assetKpis.cost)}</div>
            </div>
            <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "مجمع الإهلاك (1590)" : "Accum. Depreciation"}</div>
              <div className="mt-1 font-mono text-lg font-extrabold text-amber-700">{fmt(assetKpis.accum)}</div>
            </div>
            <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
              <div className="text-slate-500">{isAr ? "صافي القيمة الدفترية (NBV)" : "Net Book Value"}</div>
              <div className="mt-1 font-mono text-lg font-extrabold text-indigo-700">{fmt(assetKpis.nbv)}</div>
            </div>
          </div>

          {/* Monthly Straight-Line Depreciation Run Card */}
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h4 className="text-sm font-bold">{isAr ? "تشغيل الإهلاك الشهري (القسط الثابت IAS 16)" : "Monthly Straight-Line Depreciation Run"}</h4>
                <p className="text-slate-500">{isAr ? "قيد آلي متوازن: من ح/ 5500 مصروف الإهلاك إلى ح/ 1590 مجمع الإهلاك (محمي ضد التكرار لنفس الشهر)." : "Idempotent monthly GL posting: DR 5500 Depreciation Expense / CR 1590 Accumulated Depreciation."}</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input type="month" value={deprMonth} onChange={(e) => setDeprMonth(e.target.value)} className="rounded-lg border px-2.5 py-1.5 font-mono dark:bg-slate-950" />
                <button type="button" disabled={busy || !effectiveCampusId} onClick={handlePreviewDepreciation} className="rounded-lg border px-3 py-1.5 font-bold hover:bg-slate-50">
                  {isAr ? "معاينة الإهلاك" : "Preview Run"}
                </button>
                <button type="button" disabled={busy || !effectiveCampusId} onClick={handleRunDepreciation} className="rounded-lg bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-700">
                  {isAr ? "ترحيل الإهلاك الشهري" : "Post Depreciation"}
                </button>
              </div>
            </div>

            {deprPreview && (
              <div className="mt-3 rounded-lg border bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-800/40">
                <div className="mb-2 flex justify-between font-bold">
                  <span>{isAr ? `معاينة شهر ${deprPreview.period_month}` : `Preview for ${deprPreview.period_month}`} ({deprPreview.eligible_count} {isAr ? "أصل مستحق" : "eligible"})</span>
                  <span className="font-mono text-indigo-700">{isAr ? "الإجمالي للترحيل" : "Total to Post"}: {fmt(deprPreview.total_depreciation)}</span>
                </div>
                <div className="grid gap-1.5 sm:grid-cols-2">
                  {deprPreview.items.map((it) => (
                    <div key={it.asset_id} className="flex items-center justify-between rounded bg-white px-2.5 py-1.5 font-mono text-[11px] dark:bg-slate-900">
                      <span><b>{it.asset_tag}</b> · {isAr ? it.name_ar : it.name_en}</span>
                      <span className={it.already_posted ? "text-slate-400" : "font-bold text-emerald-700"}>
                        {it.already_posted ? (isAr ? "مُرحّل مسبقاً" : "Already Posted") : fmt(it.monthly_amount)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          <CrudToolbar
            isAr={isAr}
            title={isAr ? "سجل الأصول الثابتة وتجهيزات المنشأة (IAS 16)" : "Fixed Assets Register (IAS 16)"}
            totalCount={assets.length}
            search={aSearch}
            onSearchChange={setASearch}
            filterValue={aStatus}
            onFilterChange={setAStatus}
            filterOptions={[
              { value: "", labelAr: "كل الحالات", labelEn: "All Statuses" },
              { value: "ACTIVE", labelAr: "نشط", labelEn: "ACTIVE" },
              { value: "FULLY_DEPRECIATED", labelAr: "مهلك بالكامل", labelEn: "FULLY_DEPRECIATED" },
              { value: "DISPOSED", labelAr: "مستبعد", labelEn: "DISPOSED" },
            ]}
            addLabelAr="رسملة أصل جديد"
            addLabelEn="Capitalize Asset"
            onAdd={() => {
              setEditingAsset(null);
              setModalErr(null);
              setAssetForm({
                asset_tag: "",
                name_en: "",
                name_ar: "",
                category: "IT_EQUIPMENT",
                acquisition_date: todayStr,
                currency_code: "YER",
                acquisition_cost: "",
                residual_value: "0.00",
                useful_life_months: "60",
                funding_account_code: "1102",
                cost_center_id: "",
              });
              setAssetModalOpen(true);
            }}
            onRefresh={loadData}
            refreshing={loading}
            bulkModuleKey="fixed_assets"
            bulkCampusId={effectiveCampusId}
            onBulkComplete={loadData}
          />
          <BulkActionBar
            isAr={isAr}
            selectedCount={assetSel.selectedCount}
            totalMatchingCount={assets.length}
            onSelectAllMatching={() => assetSel.selectAllMatching(assets.map((a) => a.id))}
            onClear={assetSel.clearSelection}
            onExportXlsx={() => {
              void downloadBulkBinary("/api/v1/documents/bulk/export/fixed_assets", {
                locale,
                body: { format: "XLSX", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "fixed_assets.xlsx",
              })
                .then(({ filename }) => setNotice(isAr ? `تم التصدير: ${filename}` : `Exported: ${filename}`))
                .catch((err) => setErrorMsg(err instanceof Error ? err.message : "Export failed"));
            }}
            onExportCsv={() => {
              void downloadBulkBinary("/api/v1/documents/bulk/export/fixed_assets", {
                locale,
                body: { format: "CSV", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "fixed_assets.csv",
              })
                .then(({ filename }) => setNotice(isAr ? `تم التصدير: ${filename}` : `Exported: ${filename}`))
                .catch((err) => setErrorMsg(err instanceof Error ? err.message : "Export failed"));
            }}
            onPrintPdfPack={() => {
              void downloadBulkBinary("/api/v1/documents/bulk/export/fixed_assets", {
                locale,
                body: { format: "PDF", campus_id: effectiveCampusId || undefined },
                fallbackFilename: "fixed_assets_register.pdf",
              })
                .then(({ filename }) => setNotice(isAr ? `تم توليد PDF: ${filename}` : `Generated: ${filename}`))
                .catch((err) => setErrorMsg(err instanceof Error ? err.message : "PDF export failed"));
            }}
          />

          <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
            {assets.length === 0 ? (
              <CrudEmptyState isAr={isAr} titleAr="لا توجد أصول ثابتة" titleEn="No fixed assets registered" descAr="سجّل أول أصل ثابت لبدء الإهلاك الآلي." descEn="Capitalize an asset to start straight-line depreciation." />
            ) : (
              <table className="w-full text-start">
                <thead className="bg-slate-50 dark:bg-slate-800">
                  <tr>
                    <th className="w-10 px-3 py-2">
                      <input type="checkbox" checked={assetSel.allVisibleSelected} onChange={assetSel.selectAllVisible} />
                    </th>
                    <th className="px-3 py-2">{isAr ? "الوسم" : "Tag"}</th>
                    <th className="px-3 py-2">{isAr ? "الأصل والفئة" : "Asset & Category"}</th>
                    <th className="px-3 py-2">{isAr ? "تاريخ الاستحواذ" : "Acquired"}</th>
                    <th className="px-3 py-2">{isAr ? "التكلفة" : "Cost"}</th>
                    <th className="px-3 py-2">{isAr ? "مجمع الإهلاك" : "Accum. Depr"}</th>
                    <th className="px-3 py-2">{isAr ? "القيمة الدفترية" : "NBV"}</th>
                    <th className="px-3 py-2">{isAr ? "الإهلاك الشهري" : "Monthly"}</th>
                    <th className="px-3 py-2">{isAr ? "الحالة" : "Status"}</th>
                    <th className="px-3 py-2">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y font-mono dark:divide-white/5">
                  {assets.map((a) => (
                    <tr key={a.id} className={`${a.status === "DISPOSED" ? "opacity-60" : ""} ${assetSel.isSelected(a.id) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}`}>
                      <td className="px-3 py-2">
                        <input type="checkbox" checked={assetSel.isSelected(a.id)} onChange={() => assetSel.toggleOne(a.id)} />
                      </td>
                      <td className="px-3 py-2 font-bold text-indigo-700">{a.asset_tag}</td>
                      <td className="px-3 py-2 font-sans">
                        <div className="font-bold">{isAr ? a.name_ar : a.name_en}</div>
                        <div className="text-[10px] text-slate-500">{a.category} {a.cost_center_code ? `· ${a.cost_center_code}` : ""}</div>
                      </td>
                      <td className="px-3 py-2">{a.acquisition_date} ({a.useful_life_months}m)</td>
                      <td className="px-3 py-2">{fmt(a.base_acquisition_cost)}</td>
                      <td className="px-3 py-2 text-amber-700">{fmt(a.accumulated_depreciation)}</td>
                      <td className="px-3 py-2 font-bold text-indigo-700">{fmt(a.net_book_value)}</td>
                      <td className="px-3 py-2">{fmt(a.monthly_depreciation)}</td>
                      <td className="px-3 py-2 font-sans">
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${a.status === "ACTIVE" ? "bg-emerald-100 text-emerald-800" : a.status === "DISPOSED" ? "bg-rose-100 text-rose-800" : "bg-slate-200 text-slate-700"}`}>
                          {a.status}
                        </span>
                      </td>
                      <td className="px-3 py-2 font-sans">
                        {a.status !== "DISPOSED" && (
                          <div className="flex gap-1">
                            <button
                              type="button"
                              onClick={() => {
                                setEditingAsset(a);
                                setModalErr(null);
                                setAssetForm({
                                  asset_tag: a.asset_tag,
                                  name_en: a.name_en,
                                  name_ar: a.name_ar,
                                  category: a.category,
                                  acquisition_date: a.acquisition_date,
                                  currency_code: a.currency_code,
                                  acquisition_cost: String(a.acquisition_cost),
                                  residual_value: String(a.residual_value),
                                  useful_life_months: String(a.useful_life_months),
                                  funding_account_code: "1102",
                                  cost_center_id: a.cost_center_id || "",
                                });
                                setAssetModalOpen(true);
                              }}
                              className="rounded border px-2 py-0.5 text-[10px] font-semibold"
                            >
                              {isAr ? "تعديل" : "Edit"}
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setModalErr(null);
                                setDisposingAsset(a);
                                setDispForm({ disposal_date: todayStr, disposal_proceeds: String(a.net_book_value), proceeds_account_code: "1102" });
                              }}
                              className="rounded border border-rose-200 px-2 py-0.5 text-[10px] font-bold text-rose-700 hover:bg-rose-50"
                            >
                              {isAr ? "استبعاد/بيع" : "Dispose"}
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: Cost Centers */}
      {tab === "cost_centers" && (
        <div className="space-y-4">
          <CrudToolbar
            isAr={isAr}
            title={isAr ? "مراكز التكلفة للأقسام والفروع والبرامج" : "Cost Centers Directory"}
            totalCount={filteredCcs.length}
            search={ccSearch}
            onSearchChange={setCcSearch}
            addLabelAr="إضافة مركز تكلفة"
            addLabelEn="Add Cost Center"
            onAdd={() => {
              setEditingCc(null);
              setModalErr(null);
              setCcForm({ code: "", name_en: "", name_ar: "", center_type: "DEPARTMENT", manager_name: "", budget_annual: "0.00", is_active: true });
              setCcModalOpen(true);
            }}
            onRefresh={loadData}
            refreshing={loading}
            bulkModuleKey="coa_accounts"
            bulkCampusId={effectiveCampusId}
            onBulkComplete={loadData}
          />
          <BulkActionBar
            isAr={isAr}
            selectedCount={ccSel.selectedCount}
            totalMatchingCount={filteredCcs.length}
            onSelectAllMatching={() => ccSel.selectAllMatching(filteredCcs.map((c) => c.id))}
            onClear={ccSel.clearSelection}
            onExportCsv={() =>
              exportRowsCsv(
                "cost_centers_selected.csv",
                ["Code", "Name (EN)", "Name (AR)", "Type", "Budget", "Revenue", "Expense", "Net"],
                ccSel.selectedItems.map((c) => [c.code, c.name_en, c.name_ar, c.center_type, c.budget_annual, c.total_revenue, c.total_expense, c.net_surplus]),
              )
            }
          />

          <div className="overflow-x-auto rounded-xl border bg-white dark:border-white/10 dark:bg-slate-900">
            {filteredCcs.length === 0 ? (
              <CrudEmptyState isAr={isAr} titleAr="لا توجد مراكز تكلفة" titleEn="No cost centers" descAr="أضف مركز تكلفة لتتبع الربحية والمصروفات لكل قسم." descEn="Create a cost center to analyze departmental P&L." />
            ) : (
              <table className="w-full text-start">
                <thead className="bg-slate-50 dark:bg-slate-800">
                  <tr>
                    <th className="w-10 px-3 py-2">
                      <input type="checkbox" checked={ccSel.allVisibleSelected} onChange={ccSel.selectAllVisible} />
                    </th>
                    <th className="px-3 py-2">{isAr ? "الكود" : "Code"}</th>
                    <th className="px-3 py-2">{isAr ? "الاسم" : "Name"}</th>
                    <th className="px-3 py-2">{isAr ? "النوع" : "Type"}</th>
                    <th className="px-3 py-2">{isAr ? "الميزانية السنوية" : "Annual Budget"}</th>
                    <th className="px-3 py-2">{isAr ? "الإيرادات" : "Revenue"}</th>
                    <th className="px-3 py-2">{isAr ? "المصروفات" : "Expense"}</th>
                    <th className="px-3 py-2">{isAr ? "الصافي" : "Net"}</th>
                    <th className="px-3 py-2">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y font-mono dark:divide-white/5">
                  {filteredCcs.map((cc) => (
                    <tr key={cc.id} className={`${!cc.is_active ? "opacity-55" : ""} ${ccSel.isSelected(cc.id) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}`}>
                      <td className="px-3 py-2">
                        <input type="checkbox" checked={ccSel.isSelected(cc.id)} onChange={() => ccSel.toggleOne(cc.id)} />
                      </td>
                      <td className="px-3 py-2 font-bold text-indigo-700">{cc.code}</td>
                      <td className="px-3 py-2 font-sans">
                        <div className="font-bold">{isAr ? cc.name_ar : cc.name_en}</div>
                        <div className="text-[10px] text-slate-500">{cc.manager_name || (isAr ? cc.name_en : cc.name_ar)}</div>
                      </td>
                      <td className="px-3 py-2">{cc.center_type}</td>
                      <td className="px-3 py-2">{fmt(cc.budget_annual)}</td>
                      <td className="px-3 py-2 text-emerald-700">{fmt(cc.total_revenue)}</td>
                      <td className="px-3 py-2 text-rose-700">{fmt(cc.total_expense)}</td>
                      <td className="px-3 py-2 font-bold">{fmt(cc.net_surplus)}</td>
                      <td className="px-3 py-2 font-sans">
                        <div className="flex gap-1">
                          <button
                            type="button"
                            onClick={() => {
                              setEditingCc(cc);
                              setModalErr(null);
                              setCcForm({
                                code: cc.code,
                                name_en: cc.name_en,
                                name_ar: cc.name_ar,
                                center_type: cc.center_type,
                                manager_name: cc.manager_name || "",
                                budget_annual: String(cc.budget_annual),
                                is_active: cc.is_active,
                              });
                              setCcModalOpen(true);
                            }}
                            className="rounded border px-2 py-0.5 text-[10px] font-semibold"
                          >
                            {isAr ? "تعديل" : "Edit"}
                          </button>
                          {cc.journal_line_count === 0 && cc.active_asset_count === 0 && (
                            <button type="button" onClick={() => { setModalErr(null); setDeletingCc(cc); }} className="rounded border border-rose-200 px-2 py-0.5 text-[10px] font-semibold text-rose-700">
                              {isAr ? "حذف" : "Delete"}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {/* Cost Center P&L Breakdown */}
          <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-sm font-bold">{isAr ? "تحليل الأرباح والخسائر حسب مركز التكلفة" : "P&L Breakdown by Cost Center"}</h4>
              <div className="flex flex-wrap items-center gap-2">
                <input type="date" value={pnlStart} onChange={(e) => setPnlStart(e.target.value)} className="rounded-lg border px-2 py-1 font-mono dark:bg-slate-950" />
                <input type="date" value={pnlEnd} onChange={(e) => setPnlEnd(e.target.value)} className="rounded-lg border px-2 py-1 font-mono dark:bg-slate-950" />
                <button type="button" onClick={loadData} className="rounded-lg bg-indigo-600 px-3 py-1 font-bold text-white">
                  {isAr ? "تحديث" : "Apply"}
                </button>
              </div>
            </div>
            {ccPnl && (
              <div className="overflow-x-auto">
                <table className="w-full text-start font-mono">
                  <thead className="bg-slate-50 font-sans dark:bg-slate-800">
                    <tr>
                      <th className="px-3 py-2">{isAr ? "مركز التكلفة" : "Cost Center"}</th>
                      <th className="px-3 py-2">{isAr ? "الإيرادات" : "Revenue"}</th>
                      <th className="px-3 py-2">{isAr ? "المصروفات" : "Expense"}</th>
                      <th className="px-3 py-2">{isAr ? "صافي النتيجة" : "Net Surplus"}</th>
                      <th className="px-3 py-2">{isAr ? "استهلاك الميزانية" : "Budget Used %"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y dark:divide-white/5">
                    {ccPnl.centers.map((c) => (
                      <tr key={c.code}>
                        <td className="px-3 py-1.5 font-sans font-bold">{c.code} — {isAr ? c.name_ar : c.name_en}</td>
                        <td className="px-3 py-1.5 text-emerald-700">{fmt(c.revenue)}</td>
                        <td className="px-3 py-1.5 text-rose-700">{fmt(c.expense)}</td>
                        <td className="px-3 py-1.5 font-bold">{fmt(c.net_surplus)}</td>
                        <td className="px-3 py-1.5">{c.budget_annual > 0 ? `${c.budget_utilization_pct.toFixed(1)}%` : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot className="bg-slate-100 font-bold dark:bg-slate-800">
                    <tr>
                      <td className="px-3 py-2 font-sans">{isAr ? "الإجمالي العام" : "Grand Total"}</td>
                      <td className="px-3 py-2">{fmt(ccPnl.total_revenue)}</td>
                      <td className="px-3 py-2">{fmt(ccPnl.total_expense)}</td>
                      <td className="px-3 py-2 text-indigo-700">{fmt(ccPnl.total_net_surplus)}</td>
                      <td className="px-3 py-2" />
                    </tr>
                  </tfoot>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* MODAL: Fixed Asset CRUD */}
      <CrudModal
        open={assetModalOpen}
        isAr={isAr}
        title={editingAsset ? (isAr ? `تعديل الأصل ${editingAsset.asset_tag}` : `Edit Asset ${editingAsset.asset_tag}`) : isAr ? "رسملة أصل ثابت جديد" : "Capitalize Fixed Asset"}
        onClose={() => setAssetModalOpen(false)}
        onSubmit={handleSaveAsset}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          {!editingAsset && (
            <label className="space-y-1">
              <span className="font-bold">{isAr ? "رقم/وسم الأصل" : "Asset Tag"}</span>
              <input required value={assetForm.asset_tag} onChange={(e) => setAssetForm({ ...assetForm, asset_tag: e.target.value })} placeholder="BUS-001" className="w-full rounded-lg border px-3 py-2 font-mono" />
            </label>
          )}
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الفئة" : "Category"}</span>
            <select value={assetForm.category} onChange={(e) => setAssetForm({ ...assetForm, category: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              <option value="SCHOOL_BUSES">{isAr ? "حافلات مدرسية" : "School Buses"}</option>
              <option value="LAB_EQUIPMENT">{isAr ? "تجهيزات المختبرات" : "Science & Computer Labs"}</option>
              <option value="IT_EQUIPMENT">{isAr ? "أجهزة تقنية وشبكات" : "IT Equipment"}</option>
              <option value="BUILDINGS">{isAr ? "مبانٍ وإنشاءات" : "Buildings"}</option>
              <option value="FURNITURE">{isAr ? "أثاث وتجهيزات صفية" : "Classroom Furniture"}</option>
            </select>
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الاسم بالإنجليزية" : "English Name"}</span>
            <input required value={assetForm.name_en} onChange={(e) => setAssetForm({ ...assetForm, name_en: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الاسم بالعربية" : "Arabic Name"}</span>
            <input required value={assetForm.name_ar} onChange={(e) => setAssetForm({ ...assetForm, name_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          {!editingAsset && (
            <>
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "تاريخ الاستحواذ" : "Acquisition Date"}</span>
                <input type="date" required value={assetForm.acquisition_date} onChange={(e) => setAssetForm({ ...assetForm, acquisition_date: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "التكلفة" : "Acquisition Cost"}</span>
                <input type="number" step="0.01" min="0.01" required value={assetForm.acquisition_cost} onChange={(e) => setAssetForm({ ...assetForm, acquisition_cost: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "قيمة الخردة (Salvage)" : "Salvage Value"}</span>
                <input type="number" step="0.01" min="0" value={assetForm.residual_value} onChange={(e) => setAssetForm({ ...assetForm, residual_value: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "العمر الإنتاجي (أشهر)" : "Useful Life (Months)"}</span>
                <input type="number" min={1} max={600} required value={assetForm.useful_life_months} onChange={(e) => setAssetForm({ ...assetForm, useful_life_months: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "حساب التمويل/السداد" : "Funding GL Account"}</span>
                <select value={assetForm.funding_account_code} onChange={(e) => setAssetForm({ ...assetForm, funding_account_code: e.target.value as "2010" | "1102" | "1101" })} className="w-full rounded-lg border px-3 py-2">
                  <option value="1102">{isAr ? "البنك (1102)" : "Bank Current (1102)"}</option>
                  <option value="1101">{isAr ? "الصندوق (1101)" : "Main Cash (1101)"}</option>
                  <option value="2010">{isAr ? "ذمم موردين (2010)" : "Accounts Payable (2010)"}</option>
                </select>
              </label>
            </>
          )}
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "مركز التكلفة" : "Cost Center"}</span>
            <select value={assetForm.cost_center_id} onChange={(e) => setAssetForm({ ...assetForm, cost_center_id: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              <option value="">{isAr ? "غير محدد" : "None"}</option>
              {costCenters.filter((c) => c.is_active).map((cc) => (
                <option key={cc.id} value={cc.id}>{cc.code} — {isAr ? cc.name_ar : cc.name_en}</option>
              ))}
            </select>
          </label>
        </div>
      </CrudModal>

      {/* MODAL: Asset Disposal */}
      <CrudModal
        open={Boolean(disposingAsset)}
        isAr={isAr}
        title={disposingAsset ? (isAr ? `استبعاد الأصل ${disposingAsset.asset_tag}` : `Dispose Fixed Asset ${disposingAsset.asset_tag}`) : ""}
        subtitle={
          disposingAsset
            ? `${isAr ? "القيمة الدفترية الحالية (NBV)" : "Current NBV"}: ${fmt(disposingAsset.net_book_value)}`
            : undefined
        }
        onClose={() => setDisposingAsset(null)}
        onSubmit={handleDisposeAsset}
        submitLabelAr="تأكيد الاستبعاد وترحيل الربح/الخسارة"
        submitLabelEn="Confirm Disposal & Post GL"
        busy={busy}
        error={modalErr}
      >
        {disposingAsset && (
          <div className="space-y-3 text-xs">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "تاريخ الاستبعاد" : "Disposal Date"}</span>
                <input type="date" required value={dispForm.disposal_date} onChange={(e) => setDispForm({ ...dispForm, disposal_date: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label className="space-y-1">
                <span className="font-bold">{isAr ? "متحصلات البيع" : "Sale Proceeds"}</span>
                <input type="number" step="0.01" min="0" required value={dispForm.disposal_proceeds} onChange={(e) => setDispForm({ ...dispForm, disposal_proceeds: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
              </label>
              <label className="space-y-1 sm:col-span-2">
                <span className="font-bold">{isAr ? "حساب إيداع المتحصلات" : "Proceeds Account"}</span>
                <select value={dispForm.proceeds_account_code} onChange={(e) => setDispForm({ ...dispForm, proceeds_account_code: e.target.value as "1102" | "1101" })} className="w-full rounded-lg border px-3 py-2">
                  <option value="1102">{isAr ? "البنك الجاري (1102)" : "Bank Current (1102)"}</option>
                  <option value="1101">{isAr ? "الصندوق الرئيسي (1101)" : "Main Cash (1101)"}</option>
                </select>
              </label>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 font-mono font-bold">
              {(() => {
                const diff = (Number(dispForm.disposal_proceeds) || 0) - disposingAsset.net_book_value;
                return diff >= 0
                  ? `${isAr ? "ربح استبعاد متوقع (GL 4420)" : "Estimated Gain on Disposal (GL 4420)"}: +${fmt(diff)}`
                  : `${isAr ? "خسارة استبعاد متوقعة (GL 5460)" : "Estimated Loss on Disposal (GL 5460)"}: ${fmt(diff)}`;
              })()}
            </div>
          </div>
        )}
      </CrudModal>

      {/* MODAL: Cost Center CRUD */}
      <CrudModal
        open={ccModalOpen}
        isAr={isAr}
        title={editingCc ? (isAr ? `تعديل مركز التكلفة ${editingCc.code}` : `Edit Cost Center ${editingCc.code}`) : isAr ? "إضافة مركز تكلفة جديد" : "Add Cost Center"}
        onClose={() => setCcModalOpen(false)}
        onSubmit={handleSaveCostCenter}
        busy={busy}
        error={modalErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          {!editingCc && (
            <label className="space-y-1">
              <span className="font-bold">{isAr ? "الكود" : "Code"}</span>
              <input required value={ccForm.code} onChange={(e) => setCcForm({ ...ccForm, code: e.target.value })} placeholder="CC-STEM" className="w-full rounded-lg border px-3 py-2 font-mono" />
            </label>
          )}
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "النوع" : "Center Type"}</span>
            <select value={ccForm.center_type} onChange={(e) => setCcForm({ ...ccForm, center_type: e.target.value as CostCenterRow["center_type"] })} className="w-full rounded-lg border px-3 py-2">
              {["CAMPUS", "DEPARTMENT", "PROGRAM", "TRANSPORT", "FACILITIES", "ADMIN"].map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الاسم بالإنجليزية" : "English Name"}</span>
            <input required value={ccForm.name_en} onChange={(e) => setCcForm({ ...ccForm, name_en: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الاسم بالعربية" : "Arabic Name"}</span>
            <input required value={ccForm.name_ar} onChange={(e) => setCcForm({ ...ccForm, name_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "المسؤول" : "Manager"}</span>
            <input value={ccForm.manager_name} onChange={(e) => setCcForm({ ...ccForm, manager_name: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-bold">{isAr ? "الميزانية السنوية" : "Annual Budget"}</span>
            <input type="number" step="0.01" min="0" value={ccForm.budget_annual} onChange={(e) => setCcForm({ ...ccForm, budget_annual: e.target.value })} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          {editingCc && (
            <label className="flex items-center gap-2 sm:col-span-2">
              <input type="checkbox" checked={ccForm.is_active} onChange={(e) => setCcForm({ ...ccForm, is_active: e.target.checked })} />
              <span className="font-semibold">{isAr ? "مركز التكلفة نشط" : "Active"}</span>
            </label>
          )}
        </div>
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deletingCc)}
        isAr={isAr}
        itemLabel={deletingCc ? `${deletingCc.code} — ${isAr ? deletingCc.name_ar : deletingCc.name_en}` : ""}
        busy={busy}
        error={modalErr}
        onCancel={() => setDeletingCc(null)}
        onConfirm={handleDeleteCostCenter}
      />
    </div>
  );
}
