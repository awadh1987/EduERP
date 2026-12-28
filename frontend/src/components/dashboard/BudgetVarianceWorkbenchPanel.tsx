"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import {
  getInstitutionTerms,
  type CanonicalSectorType,
  type EquityModuleMode,
} from "@/lib/institutionTerms";
import { ConfirmDeleteModal, CrudModal } from "@/components/shared/CrudPrimitives";

type BudgetCategory =
  | "REVENUE_TUITION"
  | "PAYROLL_WAGES"
  | "PROCUREMENT_CAPEX"
  | "OPERATING_EXPENSES";

type WorkbenchTab = "CONSOLIDATED" | BudgetCategory | "CAPEX_RECOVERY";
type ViewMode = "compact" | "full_12m";
type CurrencyDisplay = "LOCAL" | "USD" | "DUAL";

interface BudgetLineItem {
  id: string;
  academic_year_id: string;
  campus_id: string;
  gl_account_id?: string | null;
  gl_code: string;
  gl_account_name_ar?: string;
  gl_account_name_en?: string;
  budget_category: BudgetCategory;
  cost_class: string;
  fiscal_year_label: string;
  line_name_ar: string;
  line_name_en: string;
  program_grade_id?: string | null;
  program_grade_code?: string | null;
  program_grade_name_ar?: string | null;
  program_grade_name_en?: string | null;
  gender_segment: "ALL" | "MALE" | "FEMALE";
  planned_headcount?: number | null;
  rate_mode: "DIRECT_AMOUNT" | "PER_STUDENT_MONTHLY";
  monthly_amounts_json: Record<string, number>;
  effective_monthly_amounts: Record<string, number>;
  h1_total: number;
  h2_total: number;
  annual_total: number;
  encumbered_amount: number;
  currency_code: string;
  fx_rate_to_usd: number;
  annual_total_usd: number;
  actual_monthly: Record<string, number>;
  actual_h1: number;
  actual_h2: number;
  actual_annual: number;
  actual_annual_usd: number;
  variance_amount: number;
  remaining_budget: number;
  utilization_percent: number;
  status: "ON_TRACK" | "NEAR_LIMIT_85" | "OVER_BUDGET";
  notes?: string | null;
}

interface SummaryBucket {
  budget_category: string;
  label_ar: string;
  label_en: string;
  monthly: Record<string, number>;
  actual_monthly: Record<string, number>;
  h1_total: number;
  h2_total: number;
  annual_total: number;
  annual_total_usd: number;
  actual_h1: number;
  actual_h2: number;
  actual_annual: number;
  actual_annual_usd: number;
  variance_amount: number;
  utilization_percent: number;
  line_count: number;
  over_budget_count: number;
  near_limit_count: number;
}

interface ConsolidatedSummary {
  fiscal_year_label: string;
  institution_type: string;
  institution_sector: string;
  equity_module_mode: string;
  base_currency: string;
  fx_rate_to_usd: number;
  categories: Record<BudgetCategory, SummaryBucket>;
  total_outflows: SummaryBucket;
  total_inflows: SummaryBucket;
  net_surplus: {
    monthly: Record<string, number>;
    monthly_usd: Record<string, number>;
    actual_monthly: Record<string, number>;
    h1_total: number;
    h1_total_usd: number;
    h2_total: number;
    h2_total_usd: number;
    annual_total: number;
    annual_total_usd: number;
    actual_h1: number;
    actual_h2: number;
    actual_annual: number;
    actual_annual_usd: number;
  };
  capex_recovery_summary: {
    item_count: number;
    funded_from_capital: number;
    funded_from_revenue: number;
    total_cost: number;
    total_cost_usd: number;
    annual_recovery_target: number;
    annual_recovery_target_usd: number;
    recovered_to_date: number;
    remaining_to_recover: number;
    recovery_pct: number;
    shareholders_total_capital: number;
    shareholders_total_capital_usd: number;
  };
  alert_counts: { over_budget: number; near_limit_85: number; total: number };
  alerts: Array<{
    id: string;
    gl_code: string;
    budget_category: string;
    line_name_ar: string;
    line_name_en: string;
    status: string;
    utilization_percent: number;
    annual_total: number;
    actual_annual: number;
    variance_amount: number;
  }>;
  total_lines: number;
}

interface CapexRecoveryItem {
  id: string;
  fiscal_year_label: string;
  item_name_ar: string;
  item_name_en: string;
  funded_from_capital: number;
  funded_from_revenue: number;
  total_cost: number;
  total_cost_usd: number;
  recovery_years: number;
  annual_recovery_target: number;
  annual_recovery_target_usd: number;
  recovered_to_date: number;
  remaining_to_recover: number;
  recovery_pct: number;
  notes?: string | null;
}

interface GlDrilldownData {
  budget_line_id: string;
  gl_code: string;
  line_name_ar: string;
  line_name_en: string;
  annual_total: number;
  currency_code: string;
  total_gl_actual: number;
  entry_count: number;
  entries: Array<{
    journal_entry_id: string;
    entry_no: string;
    entry_date: string;
    month_num: number;
    reference_type: string;
    description: string;
    status: string;
    debit: number;
    credit: number;
    net_actual: number;
    currency_code: string;
  }>;
}

interface ProgramOption {
  id: string;
  code: string;
  name_ar: string;
  name_en: string;
}

interface GlOption {
  id: string;
  code: string;
  name_ar: string;
  name_en: string;
  account_type: string;
}

const MONTHS_AR = [
  "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
  "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
];
const MONTHS_EN = [
  "Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

const EMPTY_MONTHS: Record<string, number> = {
  "1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6": 0,
  "7": 0, "8": 0, "9": 0, "10": 0, "11": 0, "12": 0,
};

function fmtNum(n: number | undefined | null, digits = 0): string {
  return Number(n ?? 0).toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function statusBadge(status: string, isAr: boolean) {
  if (status === "OVER_BUDGET") {
    return (
      <span className="inline-flex items-center rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800 dark:bg-rose-500/20 dark:text-rose-200">
        {isAr ? "تجاوز >100%" : "Over Budget"}
      </span>
    );
  }
  if (status === "NEAR_LIMIT_85") {
    return (
      <span className="inline-flex items-center rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800 dark:bg-amber-500/20 dark:text-amber-200">
        {isAr ? "قرب الحد ≥85%" : "Near Limit"}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200">
      {isAr ? "ضمن المسار" : "On Track"}
    </span>
  );
}

export default function BudgetVarianceWorkbenchPanel({
  activeCampusId = "",
  sectorType = "PRIVATE",
  equityModuleMode = "SHAREHOLDERS_EQUITY",
  currencyCode = "YER",
}: {
  activeCampusId?: string;
  sectorType?: CanonicalSectorType;
  equityModuleMode?: EquityModuleMode;
  currencyCode?: string;
}) {
  const { locale, isAr, brand } = useLocale();
  const terms = useMemo(
    () => getInstitutionTerms(brand.institution_type, locale),
    [brand.institution_type, locale],
  );
  const isPrivate =
    sectorType === "PRIVATE" || equityModuleMode === "SHAREHOLDERS_EQUITY";

  const [tab, setTab] = useState<WorkbenchTab>("CONSOLIDATED");
  const [viewMode, setViewMode] = useState<ViewMode>("compact");
  const [currencyDisplay, setCurrencyDisplay] = useState<CurrencyDisplay>("DUAL");
  const [fiscalYear, setFiscalYear] = useState<string>("2026-2027");
  const [fxRateInput, setFxRateInput] = useState<string>("530");
  const [search, setSearch] = useState<string>("");

  const [summary, setSummary] = useState<ConsolidatedSummary | null>(null);
  const [lines, setLines] = useState<BudgetLineItem[]>([]);
  const [capexItems, setCapexItems] = useState<CapexRecoveryItem[]>([]);
  const [programs, setPrograms] = useState<ProgramOption[]>([]);
  const [glAccounts, setGlAccounts] = useState<GlOption[]>([]);

  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Create / Edit Budget Line Modal
  const [lineModalOpen, setLineModalOpen] = useState(false);
  const [editingLine, setEditingLine] = useState<BudgetLineItem | null>(null);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const initialBudgetLineForm = useMemo(
    () => ({
      budget_category: "OPERATING_EXPENSES" as BudgetCategory,
      gl_code: "5300",
      line_name_ar: "",
      line_name_en: "",
      program_grade_id: "",
      gender_segment: "ALL" as "ALL" | "MALE" | "FEMALE",
      planned_headcount: "",
      rate_mode: "DIRECT_AMOUNT" as "DIRECT_AMOUNT" | "PER_STUDENT_MONTHLY",
      monthly: { ...EMPTY_MONTHS } as Record<string, number>,
      currency_code: currencyCode || "YER",
      notes: "",
    }),
    [currencyCode],
  );
  const lineDraft = usePersistedFormDraft("budget_new_line", initialBudgetLineForm, {
    enabled: !editingLine,
    tenantSlug: brand.slug,
  });
  const lineForm = lineDraft.values;
  const setLineForm = lineDraft.setValues;

  // CapEx Recovery Create / Edit Modal
  const [capexModalOpen, setCapexModalOpen] = useState(false);
  const [editingCapex, setEditingCapex] = useState<CapexRecoveryItem | null>(null);
  const [capexForm, setCapexForm] = useState({
    item_name_ar: "",
    item_name_en: "",
    funded_from_capital: "0",
    funded_from_revenue: "0",
    recovery_years: "5",
    recovered_to_date: "0",
    notes: "",
  });

  // GL Drilldown Modal
  const [drilldownOpen, setDrilldownOpen] = useState(false);
  const [drilldownLoading, setDrilldownLoading] = useState(false);
  const [drilldownData, setDrilldownData] = useState<GlDrilldownData | null>(null);

  // 6-Sheet XLSX / CSV Import Modal
  const [importOpen, setImportOpen] = useState(false);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importPreview, setImportPreview] = useState<{
    budget_lines_count: number;
    capex_items_count: number;
    warnings: string[];
    budget_lines: Array<Record<string, unknown>>;
    capex_items: Array<Record<string, unknown>>;
  } | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Delete confirmation
  const [deletingItem, setDeletingItem] = useState<{ url: string; label: string } | null>(null);

  const parsedFx = useMemo(() => {
    const n = Number(fxRateInput);
    return Number.isFinite(n) && n > 0 ? n : 530;
  }, [fxRateInput]);

  const effectiveBaseCurrency = summary?.base_currency || currencyCode || "YER";

  const formatMoneyCell = useCallback(
    (localVal: number, usdVal?: number) => {
      const computedUsd =
        usdVal !== undefined
          ? usdVal
          : effectiveBaseCurrency === "USD"
            ? localVal
            : localVal / parsedFx;
      if (currencyDisplay === "USD") {
        return <span className="font-mono">${fmtNum(computedUsd, 2)}</span>;
      }
      if (currencyDisplay === "LOCAL") {
        return (
          <span className="font-mono">
            {fmtNum(localVal, effectiveBaseCurrency === "USD" ? 2 : 0)}
          </span>
        );
      }
      return (
        <div className="leading-tight">
          <div className="font-mono font-semibold">
            {fmtNum(localVal, effectiveBaseCurrency === "USD" ? 2 : 0)}
          </div>
          <div className="font-mono text-[10px] text-slate-400">
            ${fmtNum(computedUsd, 0)}
          </div>
        </div>
      );
    },
    [currencyDisplay, effectiveBaseCurrency, parsedFx],
  );

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const qs = new URLSearchParams();
      if (fiscalYear.trim()) qs.set("fiscal_year_label", fiscalYear.trim());
      if (activeCampusId) qs.set("campus_id", activeCampusId);
      qs.set("fx_rate_override", String(parsedFx));

      const [sumRes, linesRes, capexRes] = await Promise.all([
        clientApiFetch<ConsolidatedSummary>(
          `/api/v1/finance/budgets/consolidated-summary?${qs.toString()}`,
          { locale },
        ),
        clientApiFetch<{ items: BudgetLineItem[] }>(
          `/api/v1/finance/budgets?${qs.toString()}`,
          { locale },
        ),
        clientApiFetch<{ items: CapexRecoveryItem[] }>(
          `/api/v1/finance/capex-recovery?${qs.toString()}`,
          { locale },
        ).catch(() => ({ items: [] })),
      ]);

      setSummary(sumRes);
      setLines(Array.isArray(linesRes.items) ? linesRes.items : []);
      setCapexItems(Array.isArray(capexRes.items) ? capexRes.items : []);
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : "Failed to load budget workbench.",
      );
    } finally {
      setLoading(false);
    }
  }, [fiscalYear, activeCampusId, parsedFx, locale]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // Load lookup options (programs/grades + GL accounts) once
  useEffect(() => {
    Promise.all([
      clientApiFetch<ProgramOption[]>("/api/v1/academics/programs", { locale }).catch(() => []),
      clientApiFetch<{ accounts?: GlOption[] }>("/api/v1/finance/coa", { locale }).catch(() => ({ accounts: [] })),
    ]).then(([pgList, coaRes]) => {
      if (Array.isArray(pgList)) setPrograms(pgList);
      if (Array.isArray(coaRes?.accounts)) setGlAccounts(coaRes.accounts);
    });
  }, [locale]);

  async function downloadEndpoint(path: string, fallbackName: string) {
    setBusy(true);
    setErrorMsg(null);
    try {
      const qs = new URLSearchParams();
      if (fiscalYear.trim()) qs.set("fiscal_year_label", fiscalYear.trim());
      if (activeCampusId) qs.set("campus_id", activeCampusId);
      qs.set("fx_rate_override", String(parsedFx));
      qs.set("locale", locale);
      const res = await fetch(`${path}?${qs.toString()}`, {
        credentials: "include",
        headers: {
          "Accept-Language": locale,
          "X-Requested-With": "school-erp-web",
        },
      });
      if (!res.ok) {
        let msg = `Download failed (${res.status})`;
        try {
          const j = await res.json();
          if (typeof j?.detail === "string") msg = j.detail;
        } catch {
          // ignore
        }
        throw new Error(msg);
      }
      const blob = await res.blob();
      const disp = res.headers.get("Content-Disposition") || "";
      const match = disp.match(/filename="?([^"]+)"?/i);
      const filename = match?.[1] || fallbackName;
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
      setNotice(isAr ? `تم تنزيل الملف: ${filename}` : `Downloaded: ${filename}`);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Download failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleInitializeFromInstitution() {
    setBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{
        created_count: number;
        skipped_count: number;
        capex_recovery_created: number;
      }>("/api/v1/finance/budgets/initialize-from-institution", {
        method: "POST",
        locale,
        body: JSON.stringify({
          fiscal_year_label: fiscalYear.trim() || "2026-2027",
          campus_id: activeCampusId || undefined,
          currency_code: effectiveBaseCurrency,
          fx_rate_to_usd: parsedFx,
        }),
      });
      setNotice(
        isAr
          ? `تمت التهيئة التلقائية لـ ${terms.entityName}: أُضيف ${res.created_count} بند موازنة و${res.capex_recovery_created} بند تأسيس (تجاوز ${res.skipped_count} مكرر).`
          : `Auto-initialized for ${terms.entityName}: +${res.created_count} budget lines, +${res.capex_recovery_created} CapEx recovery items (${res.skipped_count} skipped).`,
      );
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error ? err.message : "Failed to initialize budget.",
      );
    } finally {
      setBusy(false);
    }
  }

  function openNewLineModal(defaultCat?: BudgetCategory) {
    const cat: BudgetCategory =
      defaultCat ||
      (tab !== "CONSOLIDATED" && tab !== "CAPEX_RECOVERY"
        ? tab
        : "OPERATING_EXPENSES");
    const defaultGl =
      cat === "REVENUE_TUITION"
        ? "4100"
        : cat === "PAYROLL_WAGES"
          ? "5100"
          : cat === "PROCUREMENT_CAPEX"
            ? "1500"
            : "5300";
    setEditingLine(null);
    setModalErr(null);
    lineDraft.hydrateDraft({
      budget_category: cat,
      gl_code: defaultGl,
      line_name_ar: "",
      line_name_en: "",
      program_grade_id: "",
      gender_segment: "ALL",
      planned_headcount: cat === "REVENUE_TUITION" ? "50" : "",
      rate_mode: cat === "REVENUE_TUITION" ? "PER_STUDENT_MONTHLY" : "DIRECT_AMOUNT",
      monthly: { ...EMPTY_MONTHS },
      currency_code: effectiveBaseCurrency,
      notes: "",
    });
    setLineModalOpen(true);
  }

  function openEditLineModal(it: BudgetLineItem) {
    setEditingLine(it);
    setModalErr(null);
    setLineForm({
      budget_category: it.budget_category,
      gl_code: it.gl_code,
      line_name_ar: it.line_name_ar,
      line_name_en: it.line_name_en,
      program_grade_id: it.program_grade_id || "",
      gender_segment: it.gender_segment || "ALL",
      planned_headcount:
        it.planned_headcount !== null && it.planned_headcount !== undefined
          ? String(it.planned_headcount)
          : "",
      rate_mode: it.rate_mode || "DIRECT_AMOUNT",
      monthly: { ...EMPTY_MONTHS, ...(it.monthly_amounts_json || {}) },
      currency_code: it.currency_code || effectiveBaseCurrency,
      notes: it.notes || "",
    });
    setLineModalOpen(true);
  }

  async function handleSaveLine(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      const payload = {
        campus_id: activeCampusId || undefined,
        fiscal_year_label: fiscalYear.trim() || "2026-2027",
        budget_category: lineForm.budget_category,
        gl_code: lineForm.gl_code.trim(),
        line_name_ar: lineForm.line_name_ar.trim(),
        line_name_en: (lineForm.line_name_en || lineForm.line_name_ar).trim(),
        program_grade_id: lineForm.program_grade_id || null,
        gender_segment: lineForm.gender_segment,
        planned_headcount:
          lineForm.planned_headcount.trim() !== ""
            ? Number(lineForm.planned_headcount)
            : null,
        rate_mode: lineForm.rate_mode,
        monthly_amounts_json: lineForm.monthly,
        currency_code: lineForm.currency_code,
        fx_rate_to_usd: parsedFx,
        notes: lineForm.notes.trim() || null,
      };
      if (editingLine) {
        await clientApiFetch(`/api/v1/finance/budgets/${editingLine.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(payload),
        });
        setNotice(isAr ? "تم تحديث بند الموازنة." : "Budget line updated.");
      } else {
        await clientApiFetch("/api/v1/finance/budgets", {
          method: "POST",
          locale,
          body: JSON.stringify(payload),
        });
        lineDraft.clearDraft(initialBudgetLineForm);
        setNotice(isAr ? "تم إضافة بند الموازنة بنجاح." : "Budget line created.");
      }
      setLineModalOpen(false);
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save budget line.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveCapex(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setModalErr(null);
    try {
      const payload = {
        campus_id: activeCampusId || undefined,
        fiscal_year_label: fiscalYear.trim() || "2026-2027",
        item_name_ar: capexForm.item_name_ar.trim(),
        item_name_en: (capexForm.item_name_en || capexForm.item_name_ar).trim(),
        funded_from_capital: Number(capexForm.funded_from_capital) || 0,
        funded_from_revenue: Number(capexForm.funded_from_revenue) || 0,
        recovery_years: Number(capexForm.recovery_years) || 5,
        recovered_to_date: Number(capexForm.recovered_to_date) || 0,
        notes: capexForm.notes.trim() || null,
      };
      if (editingCapex) {
        await clientApiFetch(`/api/v1/finance/capex-recovery/${editingCapex.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(payload),
        });
        setNotice(isAr ? "تم تحديث بند نفقات التأسيس." : "CapEx recovery item updated.");
      } else {
        await clientApiFetch("/api/v1/finance/capex-recovery", {
          method: "POST",
          locale,
          body: JSON.stringify(payload),
        });
        setNotice(isAr ? "تم إضافة بند نفقات التأسيس." : "CapEx recovery item created.");
      }
      setCapexModalOpen(false);
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save CapEx item.");
    } finally {
      setBusy(false);
    }
  }

  async function openGlDrilldown(line: BudgetLineItem) {
    setDrilldownOpen(true);
    setDrilldownLoading(true);
    setDrilldownData(null);
    try {
      const data = await clientApiFetch<GlDrilldownData>(
        `/api/v1/finance/budgets/${line.id}/gl-drilldown`,
        { locale },
      );
      setDrilldownData(data);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load GL drill-down.");
      setDrilldownOpen(false);
    } finally {
      setDrilldownLoading(false);
    }
  }

  async function handleRunImport(dryRun: boolean) {
    if (!importFile) return;
    setBusy(true);
    setModalErr(null);
    try {
      const fd = new FormData();
      fd.append("file", importFile);
      fd.append("dry_run", dryRun ? "true" : "false");
      fd.append("fiscal_year_label", fiscalYear.trim() || "2026-2027");
      fd.append("fx_rate_to_usd", String(parsedFx));
      if (activeCampusId) fd.append("campus_id", activeCampusId);

      const res = await fetch("/api/v1/finance/budgets/import-xlsx", {
        method: "POST",
        credentials: "include",
        headers: {
          "Accept-Language": locale,
          "X-Requested-With": "school-erp-web",
        },
        body: fd,
      });
      const json = await res.json();
      if (!res.ok) {
        throw new Error(json?.detail || `Import failed (${res.status})`);
      }
      if (dryRun) {
        setImportPreview(json);
      } else {
        setImportOpen(false);
        setImportFile(null);
        setImportPreview(null);
        setNotice(
          isAr
            ? `تم الاستيراد بنجاح: إنشاء ${json.created_lines} وتحديث ${json.updated_lines} بند موازنة، و(${json.created_capex + json.updated_capex}) بند تأسيس.`
            : `Imported successfully: ${json.created_lines} created, ${json.updated_lines} updated budget lines; ${json.created_capex + json.updated_capex} CapEx items.`,
        );
        await loadData();
      }
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Import failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmDelete() {
    if (!deletingItem) return;
    setBusy(true);
    try {
      await clientApiFetch(deletingItem.url, { method: "DELETE", locale });
      setDeletingItem(null);
      setNotice(isAr ? "تم الحذف بنجاح." : "Deleted successfully.");
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Delete failed.");
      setDeletingItem(null);
    } finally {
      setBusy(false);
    }
  }

  // Live preview of modal line math
  const lineFormPreview = useMemo(() => {
    const hc = Number(lineForm.planned_headcount) || 0;
    const isPerStudent =
      lineForm.budget_category === "REVENUE_TUITION" &&
      lineForm.rate_mode === "PER_STUDENT_MONTHLY" &&
      hc > 0;
    let h1 = 0;
    let h2 = 0;
    for (let m = 1; m <= 12; m++) {
      const raw = Number(lineForm.monthly[String(m)]) || 0;
      const eff = isPerStudent ? raw * hc : raw;
      if (m <= 6) h1 += eff;
      else h2 += eff;
    }
    const ann = h1 + h2;
    const usd = lineForm.currency_code === "USD" ? ann : ann / parsedFx;
    return { h1, h2, ann, usd };
  }, [lineForm, parsedFx]);

  const filteredCategoryLines = useMemo(() => {
    if (tab === "CONSOLIDATED" || tab === "CAPEX_RECOVERY") return [];
    const q = search.trim().toLowerCase();
    return lines.filter((l) => {
      if (l.budget_category !== tab) return false;
      if (!q) return true;
      return (
        l.line_name_ar.toLowerCase().includes(q) ||
        l.line_name_en.toLowerCase().includes(q) ||
        l.gl_code.toLowerCase().includes(q) ||
        (l.program_grade_name_ar || "").toLowerCase().includes(q)
      );
    });
  }, [lines, tab, search]);

  const tabs: Array<{ id: WorkbenchTab; labelAr: string; labelEn: string }> = [
    {
      id: "CONSOLIDATED",
      labelAr: "📊 ملخص الموازنة الشامل",
      labelEn: "📊 Consolidated Summary",
    },
    {
      id: "REVENUE_TUITION",
      labelAr: "💰 موازنة الإيرادات والرسوم",
      labelEn: "💰 Revenue Forecast",
    },
    {
      id: "PAYROLL_WAGES",
      labelAr: "👩‍🏫 موازنة المرتبات والأجور",
      labelEn: "👩‍🏫 Payroll & Wages",
    },
    {
      id: "PROCUREMENT_CAPEX",
      labelAr: "🖥️ موازنة المشتريات والأصول",
      labelEn: "🖥️ Procurement & CapEx",
    },
    {
      id: "OPERATING_EXPENSES",
      labelAr: "⚡ موازنة المصروفات التشغيلية",
      labelEn: "⚡ Operating Expenses",
    },
    ...(isPrivate
      ? [
          {
            id: "CAPEX_RECOVERY" as WorkbenchTab,
            labelAr: "🏛️ نفقات التأسيس واستعادة رأس المال",
            labelEn: "🏛️ Founding CapEx & Recovery",
          },
        ]
      : []),
  ];

  const monthLabels = isAr ? MONTHS_AR : MONTHS_EN;

  return (
    <div className="space-y-4 text-xs">
      {/* Notices & Errors */}
      {notice && (
        <div className="flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-950/30 dark:text-emerald-200">
          <span className="font-semibold">{notice}</span>
          <button type="button" onClick={() => setNotice(null)} className="text-xs font-bold opacity-70 hover:opacity-100">✕</button>
        </div>
      )}
      {errorMsg && (
        <div className="flex items-center justify-between rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-rose-900 dark:border-rose-500/30 dark:bg-rose-950/30 dark:text-rose-200">
          <span className="font-semibold">{errorMsg}</span>
          <button type="button" onClick={() => setErrorMsg(null)} className="text-xs font-bold opacity-70 hover:opacity-100">✕</button>
        </div>
      )}

      {/* Header & Controls Bar */}
      <div className="rounded-2xl border bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
              {isAr
                ? `منصة الموازنة التقديرية السنوية (6 أوراق) — ${terms.entityName}`
                : `6-Sheet Annual Master Budget Workbench — ${terms.entityName}`}
            </h2>
            <p className="text-[11px] text-slate-500">
              {isAr
                ? "تحليل 12 شهراً (يناير–ديسمبر) + النصف الأول والثاني H1/H2 + محرك صرف YER/USD + ربط حي بالأستاذ العام (Live GL)"
                : "12-Month Jan–Dec + H1/H2 + YER/USD FX Engine + Real-Time General Ledger Variance & Drill-Down"}
            </p>
          </div>

          {/* Fiscal Year + FX + View Switcher */}
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1.5 rounded-lg border bg-slate-50 px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-800">
              <span className="text-slate-500">{isAr ? "السنة المالية:" : "FY:"}</span>
              <input
                type="text"
                value={fiscalYear}
                onChange={(e) => setFiscalYear(e.target.value)}
                className="w-24 bg-transparent font-mono font-bold outline-none"
              />
            </label>

            <label className="flex items-center gap-1.5 rounded-lg border bg-slate-50 px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-800">
              <span className="text-slate-500">FX (1 USD =):</span>
              <input
                type="number"
                step="0.5"
                min="1"
                value={fxRateInput}
                onChange={(e) => setFxRateInput(e.target.value)}
                className="w-20 bg-transparent font-mono font-bold outline-none"
              />
              <span className="font-mono text-[10px] text-slate-500">{effectiveBaseCurrency}</span>
            </label>

            {/* Currency Display Toggle */}
            <div className="inline-flex overflow-hidden rounded-lg border dark:border-white/10">
              {(["LOCAL", "USD", "DUAL"] as CurrencyDisplay[]).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  onClick={() => setCurrencyDisplay(mode)}
                  className={`px-2.5 py-1.5 font-bold transition ${
                    currencyDisplay === mode
                      ? "bg-indigo-600 text-white"
                      : "bg-white text-slate-600 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-300"
                  }`}
                >
                  {mode === "LOCAL" ? effectiveBaseCurrency : mode === "USD" ? "USD" : isAr ? "مزدوج" : "Dual"}
                </button>
              ))}
            </div>

            {/* View Switcher */}
            <div className="inline-flex overflow-hidden rounded-lg border dark:border-white/10">
              <button
                type="button"
                onClick={() => setViewMode("compact")}
                className={`px-2.5 py-1.5 font-bold transition ${
                  viewMode === "compact"
                    ? "bg-slate-900 text-white dark:bg-white dark:text-slate-900"
                    : "bg-white text-slate-600 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-300"
                }`}
              >
                {isAr ? "عرض مختصر (H1 + H2 + سنوي)" : "Compact (H1/H2/Annual)"}
              </button>
              <button
                type="button"
                onClick={() => setViewMode("full_12m")}
                className={`px-2.5 py-1.5 font-bold transition ${
                  viewMode === "full_12m"
                    ? "bg-slate-900 text-white dark:bg-white dark:text-slate-900"
                    : "bg-white text-slate-600 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-300"
                }`}
              >
                {isAr ? "جدول الـ 12 شهراً كاملاً (يناير–ديسمبر)" : "Full 12-Month Matrix (Jan–Dec)"}
              </button>
            </div>
          </div>
        </div>

        {/* Full Action Toolbar */}
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t pt-3 dark:border-white/10">
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              tab === "CAPEX_RECOVERY"
                ? (setEditingCapex(null),
                  setModalErr(null),
                  setCapexForm({
                    item_name_ar: "",
                    item_name_en: "",
                    funded_from_capital: "0",
                    funded_from_revenue: "0",
                    recovery_years: "5",
                    recovered_to_date: "0",
                    notes: "",
                  }),
                  setCapexModalOpen(true))
                : openNewLineModal()
            }
            className="rounded-xl bg-indigo-600 px-3 py-2 font-bold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
          >
            {tab === "CAPEX_RECOVERY"
              ? isAr
                ? "+ إضافة بند تأسيس"
                : "+ Add CapEx Item"
              : isAr
                ? "+ إضافة بند موازنة"
                : "+ Add Budget Line"}
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() => void handleInitializeFromInstitution()}
            className="rounded-xl bg-teal-600 px-3 py-2 font-bold text-white shadow-sm hover:bg-teal-700 disabled:opacity-50"
          >
            {isAr ? "⚡ تهيئة تلقائية للمنشأة" : "⚡ Auto-Initialize Institution Budget"}
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setImportPreview(null);
              setImportFile(null);
              setModalErr(null);
              setImportOpen(true);
            }}
            className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 font-bold text-indigo-800 hover:bg-indigo-100 dark:border-indigo-500/30 dark:bg-indigo-950/30 dark:text-indigo-200"
          >
            {isAr ? "📥 استيراد (6-Sheet XLSX / CSV)" : "📥 Import (6-Sheet XLSX / CSV)"}
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void downloadEndpoint(
                "/api/v1/finance/budgets/template-xlsx",
                `budget_6sheet_template_${fiscalYear}.xlsx`,
              )
            }
            className="rounded-xl border px-3 py-2 font-bold text-slate-700 hover:bg-slate-50 dark:border-white/10 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            {isAr ? "📄 تحميل قالب Excel متعدد الأوراق" : "📄 Download 6-Sheet Template"}
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void downloadEndpoint(
                "/api/v1/finance/budgets/export-xlsx",
                `budget_6sheet_${fiscalYear}.xlsx`,
              )
            }
            className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 font-bold text-emerald-800 hover:bg-emerald-100 dark:border-emerald-500/30 dark:bg-emerald-950/30 dark:text-emerald-200"
          >
            {isAr ? "📤 تصدير Excel (.xlsx)" : "📤 Export 6-Sheet Excel"}
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void downloadEndpoint(
                "/api/v1/finance/budgets/export-csv",
                `budget_${fiscalYear}.csv`,
              )
            }
            className="rounded-xl border px-3 py-2 font-bold text-slate-700 hover:bg-slate-50 dark:border-white/10 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            {isAr ? "📤 تصدير CSV" : "📤 Export CSV"}
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void downloadEndpoint(
                "/api/v1/finance/budgets/report-pdf",
                `budget_variance_report_${fiscalYear}.pdf`,
              )
            }
            className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 font-bold text-rose-800 hover:bg-rose-100 dark:border-rose-500/30 dark:bg-rose-950/30 dark:text-rose-200"
          >
            {isAr ? "🖨️ تقرير الانحرافات PDF" : "🖨️ Variance Report PDF"}
          </button>

          <button
            type="button"
            disabled={loading}
            onClick={() => void loadData()}
            className="ms-auto rounded-xl border px-3 py-2 font-bold text-slate-600 hover:bg-slate-50 dark:border-white/10 dark:text-slate-300"
          >
            {loading ? "..." : isAr ? "🔄 تحديث" : "🔄 Refresh"}
          </button>
        </div>
      </div>

      {/* Top 5 KPI Summary Ribbon */}
      {summary && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div className="rounded-2xl border bg-white p-3.5 shadow-sm dark:border-white/10 dark:bg-slate-900">
            <div className="text-[11px] font-semibold text-slate-500">
              {isAr ? "إجمالي موازنة الإيرادات" : "Total Budgeted Revenue"}
            </div>
            <div className="mt-1 font-mono text-lg font-extrabold text-emerald-700 dark:text-emerald-400">
              {fmtNum(summary.total_inflows.annual_total, 0)} {effectiveBaseCurrency}
            </div>
            <div className="font-mono text-[11px] text-slate-400">
              USD ${fmtNum(summary.total_inflows.annual_total_usd, 2)}
            </div>
          </div>

          <div className="rounded-2xl border bg-white p-3.5 shadow-sm dark:border-white/10 dark:bg-slate-900">
            <div className="text-[11px] font-semibold text-slate-500">
              {isAr ? "إجمالي المصروفات والمرتبات والمشتريات" : "Total Outflows (OpEx + Payroll + CapEx)"}
            </div>
            <div className="mt-1 font-mono text-lg font-extrabold text-amber-700 dark:text-amber-400">
              {fmtNum(summary.total_outflows.annual_total, 0)} {effectiveBaseCurrency}
            </div>
            <div className="font-mono text-[11px] text-slate-400">
              USD ${fmtNum(summary.total_outflows.annual_total_usd, 2)}
            </div>
          </div>

          <div className="rounded-2xl border bg-white p-3.5 shadow-sm dark:border-white/10 dark:bg-slate-900">
            <div className="text-[11px] font-semibold text-slate-500">
              {isAr ? "صافي الفائض / الربح التقديري" : "Projected Net Surplus / Profit"}
            </div>
            <div
              className={`mt-1 font-mono text-lg font-extrabold ${
                summary.net_surplus.annual_total >= 0
                  ? "text-indigo-700 dark:text-indigo-400"
                  : "text-rose-700 dark:text-rose-400"
              }`}
            >
              {fmtNum(summary.net_surplus.annual_total, 0)} {effectiveBaseCurrency}
            </div>
            <div className="font-mono text-[11px] text-slate-400">
              USD ${fmtNum(summary.net_surplus.annual_total_usd, 2)}
            </div>
          </div>

          <div className="rounded-2xl border bg-white p-3.5 shadow-sm dark:border-white/10 dark:bg-slate-900">
            <div className="text-[11px] font-semibold text-slate-500">
              {isAr ? "المحقق والمنصرف الفعلي (Live GL)" : "Live GL Actual (In / Out)"}
            </div>
            <div className="mt-1 font-mono text-sm font-extrabold text-slate-900 dark:text-white">
              <span className="text-emerald-600">+{fmtNum(summary.total_inflows.actual_annual, 0)}</span>
              {" / "}
              <span className="text-rose-600">-{fmtNum(summary.total_outflows.actual_annual, 0)}</span>
            </div>
            <div className="font-mono text-[11px] text-slate-500">
              {isAr ? "الصافي الفعلي:" : "Net:"} {fmtNum(summary.net_surplus.actual_annual, 0)} {effectiveBaseCurrency}
            </div>
          </div>

          <div className="rounded-2xl border bg-white p-3.5 shadow-sm dark:border-white/10 dark:bg-slate-900">
            <div className="text-[11px] font-semibold text-slate-500">
              {isAr ? "تنبيهات تجاوز البنود" : "Budget Overrun Alerts"}
            </div>
            <div className="mt-1 flex items-center gap-2">
              <span className="rounded-lg bg-rose-100 px-2 py-0.5 font-mono text-sm font-extrabold text-rose-800">
                {summary.alert_counts.over_budget} {isAr ? "تجاوز" : "Over"}
              </span>
              <span className="rounded-lg bg-amber-100 px-2 py-0.5 font-mono text-sm font-extrabold text-amber-800">
                {summary.alert_counts.near_limit_85} ≥85%
              </span>
            </div>
            <div className="mt-1 text-[11px] text-slate-400">
              {isAr ? `إجمالي البنود: ${summary.total_lines}` : `Total lines: ${summary.total_lines}`}
            </div>
          </div>
        </div>
      )}

      {/* 6 Interactive Sub-Tabs */}
      <div className="flex flex-wrap gap-1.5 rounded-2xl border bg-slate-50 p-1.5 dark:border-white/10 dark:bg-slate-900/60">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`rounded-xl px-3 py-2 text-xs font-bold transition ${
              tab === t.id
                ? "bg-white text-indigo-700 shadow-sm dark:bg-slate-800 dark:text-indigo-300"
                : "text-slate-600 hover:bg-white/60 dark:text-slate-300"
            }`}
          >
            {isAr ? t.labelAr : t.labelEn}
          </button>
        ))}
      </div>

      {/* TAB 1: Consolidated Master Summary */}
      {tab === "CONSOLIDATED" && summary && (
        <div className="space-y-4">
          {summary.total_lines === 0 ? (
            <div className="rounded-2xl border border-dashed bg-white p-8 text-center dark:border-white/10 dark:bg-slate-900">
              <div className="text-base font-extrabold text-slate-800 dark:text-white">
                {isAr
                  ? `لم يتم إعداد بنود الموازنة السنوية لـ ${terms.entityName} بعد`
                  : `No annual budget lines configured for ${terms.entityName} yet`}
              </div>
              <p className="mx-auto mt-1 max-w-xl text-slate-500">
                {isAr
                  ? "اضغط على «تهيئة تلقائية للمنشأة» لتوليد موازنة واقعية متكاملة من 6 أوراق (إيرادات، مرتبات، مشتريات، مصروفات، ونفقات تأسيس) مرتبطة بدليل الحسابات."
                  : "Click 'Auto-Initialize Institution Budget' to generate a realistic 6-sheet starter budget linked to your Chart of Accounts and active programs."}
              </p>
              <div className="mt-4 flex justify-center gap-2">
                <button
                  type="button"
                  onClick={() => void handleInitializeFromInstitution()}
                  className="rounded-xl bg-teal-600 px-4 py-2 font-bold text-white hover:bg-teal-700"
                >
                  {isAr ? "⚡ تهيئة تلقائية للمنشأة الآن" : "⚡ Auto-Initialize Now"}
                </button>
                <button
                  type="button"
                  onClick={() => openNewLineModal("REVENUE_TUITION")}
                  className="rounded-xl border px-4 py-2 font-bold text-slate-700 dark:border-white/10 dark:text-slate-200"
                >
                  {isAr ? "+ إضافة بند يدوياً" : "+ Add Manual Line"}
                </button>
              </div>
            </div>
          ) : (
            <>
              <div className="overflow-x-auto rounded-2xl border bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
                <table className="w-full text-start">
                  <thead className="border-b bg-slate-50 text-[11px] dark:border-white/10 dark:bg-slate-800">
                    <tr>
                      <th className="sticky start-0 bg-slate-50 px-3 py-2.5 dark:bg-slate-800">
                        {isAr ? "قسم الموازنة" : "Budget Section"}
                      </th>
                      {viewMode === "full_12m" &&
                        monthLabels.map((ml, i) => (
                          <th key={i} className="px-2 py-2.5 text-end font-mono">
                            {ml}
                          </th>
                        ))}
                      <th className="px-3 py-2.5 text-end">{isAr ? "النصف الأول H1" : "H1"}</th>
                      <th className="px-3 py-2.5 text-end">{isAr ? "النصف الثاني H2" : "H2"}</th>
                      <th className="px-3 py-2.5 text-end">{isAr ? "الإجمالي السنوي" : "Annual"}</th>
                      <th className="px-3 py-2.5 text-end">{isAr ? "الفعلي (Live GL)" : "Live GL Actual"}</th>
                      <th className="px-3 py-2.5 text-end">{isAr ? "الانحراف" : "Variance"}</th>
                      <th className="px-3 py-2.5 text-center">{isAr ? "الإنجاز %" : "Util %"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y dark:divide-white/5">
                    {(["OPERATING_EXPENSES", "PAYROLL_WAGES", "PROCUREMENT_CAPEX"] as BudgetCategory[]).map(
                      (code, idx) => {
                        const b = summary.categories[code];
                        return (
                          <tr
                            key={code}
                            onClick={() => setTab(code)}
                            className="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/50"
                          >
                            <td className="sticky start-0 bg-white px-3 py-2.5 font-bold dark:bg-slate-900">
                              {idx + 1}. {isAr ? b.label_ar : b.label_en}
                              <span className="ms-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500 dark:bg-slate-800">
                                {b.line_count}
                              </span>
                            </td>
                            {viewMode === "full_12m" &&
                              monthLabels.map((_, mIdx) => (
                                <td key={mIdx} className="px-2 py-2.5 text-end">
                                  {formatMoneyCell(b.monthly[String(mIdx + 1)] || 0)}
                                </td>
                              ))}
                            <td className="px-3 py-2.5 text-end">{formatMoneyCell(b.h1_total)}</td>
                            <td className="px-3 py-2.5 text-end">{formatMoneyCell(b.h2_total)}</td>
                            <td className="px-3 py-2.5 text-end font-bold">
                              {formatMoneyCell(b.annual_total, b.annual_total_usd)}
                            </td>
                            <td className="px-3 py-2.5 text-end text-indigo-700 dark:text-indigo-300">
                              {formatMoneyCell(b.actual_annual, b.actual_annual_usd)}
                            </td>
                            <td className="px-3 py-2.5 text-end font-mono">
                              {fmtNum(b.variance_amount, 0)}
                            </td>
                            <td className="px-3 py-2.5 text-center font-mono font-bold">
                              {b.utilization_percent.toFixed(1)}%
                            </td>
                          </tr>
                        );
                      },
                    )}

                    {/* Total Outflows */}
                    <tr className="bg-amber-50/70 font-extrabold dark:bg-amber-950/20">
                      <td className="sticky start-0 bg-amber-50/90 px-3 py-2.5 dark:bg-amber-950/40">
                        {isAr ? "إجمالي النفقات والتدفقات الخارجة (Total Outflows)" : "Total Budgeted Outflows"}
                      </td>
                      {viewMode === "full_12m" &&
                        monthLabels.map((_, mIdx) => (
                          <td key={mIdx} className="px-2 py-2.5 text-end">
                            {formatMoneyCell(summary.total_outflows.monthly[String(mIdx + 1)] || 0)}
                          </td>
                        ))}
                      <td className="px-3 py-2.5 text-end">{formatMoneyCell(summary.total_outflows.h1_total)}</td>
                      <td className="px-3 py-2.5 text-end">{formatMoneyCell(summary.total_outflows.h2_total)}</td>
                      <td className="px-3 py-2.5 text-end">
                        {formatMoneyCell(summary.total_outflows.annual_total, summary.total_outflows.annual_total_usd)}
                      </td>
                      <td className="px-3 py-2.5 text-end">
                        {formatMoneyCell(summary.total_outflows.actual_annual, summary.total_outflows.actual_annual_usd)}
                      </td>
                      <td className="px-3 py-2.5 text-end font-mono">
                        {fmtNum(summary.total_outflows.variance_amount, 0)}
                      </td>
                      <td className="px-3 py-2.5 text-center font-mono">
                        {summary.total_outflows.utilization_percent.toFixed(1)}%
                      </td>
                    </tr>

                    {/* Total Revenue / Inflows */}
                    <tr
                      onClick={() => setTab("REVENUE_TUITION")}
                      className="cursor-pointer bg-emerald-50/60 font-extrabold hover:bg-emerald-50 dark:bg-emerald-950/20"
                    >
                      <td className="sticky start-0 bg-emerald-50/90 px-3 py-2.5 dark:bg-emerald-950/40">
                        4. {isAr ? summary.categories.REVENUE_TUITION.label_ar : summary.categories.REVENUE_TUITION.label_en}
                      </td>
                      {viewMode === "full_12m" &&
                        monthLabels.map((_, mIdx) => (
                          <td key={mIdx} className="px-2 py-2.5 text-end">
                            {formatMoneyCell(summary.total_inflows.monthly[String(mIdx + 1)] || 0)}
                          </td>
                        ))}
                      <td className="px-3 py-2.5 text-end">{formatMoneyCell(summary.total_inflows.h1_total)}</td>
                      <td className="px-3 py-2.5 text-end">{formatMoneyCell(summary.total_inflows.h2_total)}</td>
                      <td className="px-3 py-2.5 text-end">
                        {formatMoneyCell(summary.total_inflows.annual_total, summary.total_inflows.annual_total_usd)}
                      </td>
                      <td className="px-3 py-2.5 text-end">
                        {formatMoneyCell(summary.total_inflows.actual_annual, summary.total_inflows.actual_annual_usd)}
                      </td>
                      <td className="px-3 py-2.5 text-end font-mono">
                        {fmtNum(summary.total_inflows.variance_amount, 0)}
                      </td>
                      <td className="px-3 py-2.5 text-center font-mono">
                        {summary.total_inflows.utilization_percent.toFixed(1)}%
                      </td>
                    </tr>

                    {/* Net Surplus / Profit */}
                    <tr className="bg-indigo-50 font-extrabold text-indigo-950 dark:bg-indigo-950/40 dark:text-indigo-100">
                      <td className="sticky start-0 bg-indigo-100 px-3 py-3 dark:bg-indigo-950/70">
                        {isAr ? "صافي الفائض / الأرباح التقديرية (Net Surplus)" : "Projected Net Surplus / Profit"}
                      </td>
                      {viewMode === "full_12m" &&
                        monthLabels.map((_, mIdx) => {
                          const v = summary.net_surplus.monthly[String(mIdx + 1)] || 0;
                          return (
                            <td
                              key={mIdx}
                              className={`px-2 py-3 text-end ${v < 0 ? "text-rose-700 dark:text-rose-300" : "text-emerald-800 dark:text-emerald-300"}`}
                            >
                              {formatMoneyCell(v, summary.net_surplus.monthly_usd[String(mIdx + 1)])}
                            </td>
                          );
                        })}
                      <td className="px-3 py-3 text-end">
                        {formatMoneyCell(summary.net_surplus.h1_total, summary.net_surplus.h1_total_usd)}
                      </td>
                      <td className="px-3 py-3 text-end">
                        {formatMoneyCell(summary.net_surplus.h2_total, summary.net_surplus.h2_total_usd)}
                      </td>
                      <td className="px-3 py-3 text-end">
                        {formatMoneyCell(summary.net_surplus.annual_total, summary.net_surplus.annual_total_usd)}
                      </td>
                      <td className="px-3 py-3 text-end">
                        {formatMoneyCell(summary.net_surplus.actual_annual, summary.net_surplus.actual_annual_usd)}
                      </td>
                      <td className="px-3 py-3 text-end font-mono">
                        {fmtNum(summary.net_surplus.actual_annual - summary.net_surplus.annual_total, 0)}
                      </td>
                      <td className="px-3 py-3 text-center">—</td>
                    </tr>
                  </tbody>
                </table>
              </div>

              {/* 12-Month Visual Cash-Flow Bar Chart */}
              <div className="rounded-2xl border bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900">
                <div className="mb-3 flex items-center justify-between">
                  <div className="font-extrabold text-slate-800 dark:text-white">
                    {isAr ? "التدفق النقدي الشهري التقديري (الإيرادات مقابل النفقات)" : "12-Month Projected Cash-Flow (Inflows vs. Outflows)"}
                  </div>
                  <div className="flex items-center gap-3 text-[11px]">
                    <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded bg-emerald-500" /> {isAr ? "إيرادات" : "Inflows"}</span>
                    <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded bg-amber-500" /> {isAr ? "نفقات" : "Outflows"}</span>
                  </div>
                </div>
                <div className="grid grid-cols-12 items-end gap-1.5 pt-2" style={{ height: 140 }}>
                  {(() => {
                    const maxVal = Math.max(
                      1,
                      ...Array.from({ length: 12 }, (_, i) =>
                        Math.max(
                          summary.total_inflows.monthly[String(i + 1)] || 0,
                          summary.total_outflows.monthly[String(i + 1)] || 0,
                        ),
                      ),
                    );
                    return monthLabels.map((lbl, i) => {
                      const mk = String(i + 1);
                      const rev = summary.total_inflows.monthly[mk] || 0;
                      const out = summary.total_outflows.monthly[mk] || 0;
                      const hRev = Math.max(3, Math.round((rev / maxVal) * 100));
                      const hOut = Math.max(3, Math.round((out / maxVal) * 100));
                      return (
                        <div key={mk} className="flex h-full flex-col items-center justify-end gap-1">
                          <div className="flex h-24 w-full items-end justify-center gap-0.5">
                            <div
                              title={`${lbl} Inflows: ${fmtNum(rev, 0)}`}
                              className="w-2.5 rounded-t bg-emerald-500 transition-all"
                              style={{ height: `${hRev}%` }}
                            />
                            <div
                              title={`${lbl} Outflows: ${fmtNum(out, 0)}`}
                              className="w-2.5 rounded-t bg-amber-500 transition-all"
                              style={{ height: `${hOut}%` }}
                            />
                          </div>
                          <span className="truncate text-[10px] font-semibold text-slate-500">{lbl}</span>
                        </div>
                      );
                    });
                  })()}
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* TABS 2-5: Category Detail Tables */}
      {tab !== "CONSOLIDATED" && tab !== "CAPEX_RECOVERY" && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={isAr ? "بحث باسم البند أو رقم الحساب GL..." : "Search line name or GL code..."}
              className="w-72 rounded-xl border bg-white px-3 py-2 text-xs dark:border-white/10 dark:bg-slate-900"
            />
            <span className="text-[11px] text-slate-500">
              {isAr
                ? "💡 انقر على خلية «الفعلي (GL)» لأي بند لفتح القيود المحاسبية التفصيلية."
                : "💡 Click any row's Live GL Actual cell to drill down into posted Journal Entries."}
            </span>
          </div>

          <div className="overflow-x-auto rounded-2xl border bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
            {filteredCategoryLines.length === 0 ? (
              <div className="p-8 text-center text-slate-500">
                {isAr ? "لا توجد بنود في هذه الفئة بعد." : "No budget lines in this category yet."}
              </div>
            ) : (
              <table className="w-full text-start">
                <thead className="border-b bg-slate-50 text-[11px] dark:border-white/10 dark:bg-slate-800">
                  <tr>
                    <th className="px-3 py-2.5">GL</th>
                    <th className="px-3 py-2.5">{isAr ? "اسم البند" : "Budget Line"}</th>
                    {tab === "REVENUE_TUITION" && (
                      <>
                        <th className="px-3 py-2.5">{terms.programSingular}</th>
                        <th className="px-2 py-2.5 text-center">{isAr ? "العدد" : "Qty"}</th>
                      </>
                    )}
                    {viewMode === "full_12m" &&
                      monthLabels.map((ml, i) => (
                        <th key={i} className="px-2 py-2.5 text-end font-mono">
                          {ml}
                        </th>
                      ))}
                    <th className="px-3 py-2.5 text-end">H1</th>
                    <th className="px-3 py-2.5 text-end">H2</th>
                    <th className="px-3 py-2.5 text-end">{isAr ? "السنوي المقدر" : "Annual"}</th>
                    <th className="px-3 py-2.5 text-end">{isAr ? "الفعلي (GL)" : "Live GL Actual"}</th>
                    <th className="px-3 py-2.5 text-center">{isAr ? "الحالة" : "Status"}</th>
                    <th className="px-3 py-2.5 text-center">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {filteredCategoryLines.map((it) => (
                    <tr key={it.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="px-3 py-2 font-mono font-bold text-indigo-700 dark:text-indigo-300">
                        {it.gl_code}
                      </td>
                      <td className="px-3 py-2">
                        <div className="font-bold text-slate-900 dark:text-white">
                          {isAr ? it.line_name_ar : it.line_name_en}
                        </div>
                        {it.rate_mode === "PER_STUDENT_MONTHLY" && (
                          <div className="text-[10px] text-teal-600">
                            {isAr ? "احتساب: العدد × الرسم الشهري" : "Headcount × Monthly Rate"}
                          </div>
                        )}
                      </td>
                      {tab === "REVENUE_TUITION" && (
                        <>
                          <td className="px-3 py-2 text-slate-600 dark:text-slate-300">
                            {isAr
                              ? it.program_grade_name_ar || "—"
                              : it.program_grade_name_en || "—"}
                          </td>
                          <td className="px-2 py-2 text-center font-mono font-bold">
                            {it.planned_headcount ?? "—"}
                          </td>
                        </>
                      )}
                      {viewMode === "full_12m" &&
                        monthLabels.map((_, mIdx) => (
                          <td key={mIdx} className="px-2 py-2 text-end">
                            {formatMoneyCell(it.effective_monthly_amounts[String(mIdx + 1)] || 0)}
                          </td>
                        ))}
                      <td className="px-3 py-2 text-end">{formatMoneyCell(it.h1_total)}</td>
                      <td className="px-3 py-2 text-end">{formatMoneyCell(it.h2_total)}</td>
                      <td className="px-3 py-2 text-end font-bold">
                        {formatMoneyCell(it.annual_total, it.annual_total_usd)}
                      </td>
                      <td className="px-3 py-2 text-end">
                        <button
                          type="button"
                          onClick={() => void openGlDrilldown(it)}
                          className="rounded-lg border border-indigo-200 bg-indigo-50/70 px-2 py-1 font-mono font-bold text-indigo-800 hover:bg-indigo-100 dark:border-indigo-500/30 dark:bg-indigo-950/30 dark:text-indigo-200"
                          title={isAr ? "عرض قيود الأستاذ العام" : "Open GL Journal Entries Drill-Down"}
                        >
                          {fmtNum(it.actual_annual, 0)}
                          <span className="ms-1 text-[10px] opacity-75">
                            ({it.utilization_percent.toFixed(0)}%)
                          </span>
                        </button>
                      </td>
                      <td className="px-3 py-2 text-center">{statusBadge(it.status, isAr)}</td>
                      <td className="px-3 py-2 text-center">
                        <div className="flex justify-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => openEditLineModal(it)}
                            className="rounded-lg border px-2 py-1 font-semibold hover:bg-slate-100 dark:border-white/10 dark:hover:bg-slate-800"
                          >
                            {isAr ? "تعديل" : "Edit"}
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setDeletingItem({
                                url: `/api/v1/finance/budgets/${it.id}`,
                                label: isAr ? it.line_name_ar : it.line_name_en,
                              })
                            }
                            className="rounded-lg border border-rose-200 px-2 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                          >
                            {isAr ? "حذف" : "Delete"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* TAB 6: Founding CapEx & Capital Recovery (PRIVATE) */}
      {tab === "CAPEX_RECOVERY" && isPrivate && (
        <div className="space-y-4">
          {summary && (
            <div className="grid gap-3 sm:grid-cols-4">
              <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                <div className="text-[11px] text-slate-500">{isAr ? "إجمالي نفقات التأسيس" : "Total Founding CapEx"}</div>
                <div className="mt-1 font-mono text-base font-extrabold text-slate-900 dark:text-white">
                  {fmtNum(summary.capex_recovery_summary.total_cost, 0)} {effectiveBaseCurrency}
                </div>
                <div className="font-mono text-[10px] text-slate-400">
                  USD ${fmtNum(summary.capex_recovery_summary.total_cost_usd, 0)}
                </div>
              </div>
              <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                <div className="text-[11px] text-slate-500">{isAr ? "الاسترداد السنوي المستهدف" : "Annual Recovery Target"}</div>
                <div className="mt-1 font-mono text-base font-extrabold text-indigo-700 dark:text-indigo-400">
                  {fmtNum(summary.capex_recovery_summary.annual_recovery_target, 0)} {effectiveBaseCurrency}
                </div>
              </div>
              <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                <div className="text-[11px] text-slate-500">{isAr ? "المسترد حتى الآن" : "Recovered To Date"}</div>
                <div className="mt-1 font-mono text-base font-extrabold text-emerald-700 dark:text-emerald-400">
                  {fmtNum(summary.capex_recovery_summary.recovered_to_date, 0)} ({summary.capex_recovery_summary.recovery_pct.toFixed(1)}%)
                </div>
              </div>
              <div className="rounded-xl border bg-white p-3.5 dark:border-white/10 dark:bg-slate-900">
                <div className="text-[11px] text-slate-500">{isAr ? "رأس مال الشركاء المدفوع" : "Paid-In Partner Capital"}</div>
                <div className="mt-1 font-mono text-base font-extrabold text-purple-700 dark:text-purple-400">
                  {fmtNum(summary.capex_recovery_summary.shareholders_total_capital, 0)} {effectiveBaseCurrency}
                </div>
              </div>
            </div>
          )}

          <div className="overflow-x-auto rounded-2xl border bg-white shadow-sm dark:border-white/10 dark:bg-slate-900">
            {capexItems.length === 0 ? (
              <div className="p-8 text-center text-slate-500">
                {isAr ? "لا توجد بنود لنفقات التأسيس واستعادة رأس المال بعد." : "No founding CapEx recovery items recorded yet."}
              </div>
            ) : (
              <table className="w-full text-start">
                <thead className="border-b bg-slate-50 text-[11px] dark:border-white/10 dark:bg-slate-800">
                  <tr>
                    <th className="px-3 py-2.5">{isAr ? "بند التأسيس" : "Founding CapEx Item"}</th>
                    <th className="px-3 py-2.5 text-end">{isAr ? "من رأس المال" : "From Capital"}</th>
                    <th className="px-3 py-2.5 text-end">{isAr ? "من الإيرادات" : "From Revenue"}</th>
                    <th className="px-3 py-2.5 text-end">{isAr ? "التكلفة الإجمالية" : "Total Cost"}</th>
                    <th className="px-3 py-2.5 text-center">{isAr ? "السنوات" : "Years"}</th>
                    <th className="px-3 py-2.5 text-end">{isAr ? "الاسترداد السنوي" : "Annual Target"}</th>
                    <th className="px-3 py-2.5 text-end">{isAr ? "المسترد" : "Recovered"}</th>
                    <th className="px-3 py-2.5 text-center">{isAr ? "إجراءات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {capexItems.map((ci) => (
                    <tr key={ci.id}>
                      <td className="px-3 py-2.5 font-bold">
                        {isAr ? ci.item_name_ar : ci.item_name_en}
                      </td>
                      <td className="px-3 py-2.5 text-end font-mono">{fmtNum(ci.funded_from_capital, 0)}</td>
                      <td className="px-3 py-2.5 text-end font-mono">{fmtNum(ci.funded_from_revenue, 0)}</td>
                      <td className="px-3 py-2.5 text-end">{formatMoneyCell(ci.total_cost, ci.total_cost_usd)}</td>
                      <td className="px-3 py-2.5 text-center font-mono">{ci.recovery_years}</td>
                      <td className="px-3 py-2.5 text-end font-mono font-bold text-indigo-700">
                        {fmtNum(ci.annual_recovery_target, 0)}
                      </td>
                      <td className="px-3 py-2.5 text-end font-mono text-emerald-700">
                        {fmtNum(ci.recovered_to_date, 0)} ({ci.recovery_pct.toFixed(0)}%)
                      </td>
                      <td className="px-3 py-2.5 text-center">
                        <div className="flex justify-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => {
                              setEditingCapex(ci);
                              setModalErr(null);
                              setCapexForm({
                                item_name_ar: ci.item_name_ar,
                                item_name_en: ci.item_name_en,
                                funded_from_capital: String(ci.funded_from_capital),
                                funded_from_revenue: String(ci.funded_from_revenue),
                                recovery_years: String(ci.recovery_years),
                                recovered_to_date: String(ci.recovered_to_date),
                                notes: ci.notes || "",
                              });
                              setCapexModalOpen(true);
                            }}
                            className="rounded border px-2 py-0.5 font-semibold"
                          >
                            {isAr ? "تعديل" : "Edit"}
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setDeletingItem({
                                url: `/api/v1/finance/capex-recovery/${ci.id}`,
                                label: isAr ? ci.item_name_ar : ci.item_name_en,
                              })
                            }
                            className="rounded border border-rose-200 px-2 py-0.5 font-semibold text-rose-700"
                          >
                            {isAr ? "حذف" : "Delete"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* MODAL 1: Add / Edit 12-Month Budget Line */}
      <CrudModal
        open={lineModalOpen}
        onClose={() => setLineModalOpen(false)}
        isAr={isAr}
        title={
          editingLine
            ? isAr
              ? "تعديل بند الموازنة التقديرية"
              : "Edit Budget Line"
            : isAr
              ? "إضافة بند موازنة تقديرية (12 شهراً)"
              : "Add 12-Month Budget Line"
        }
        maxWidthClass="max-w-2xl"
        hasUnsavedDraft={!editingLine && (lineDraft.isDirty || lineDraft.hasRestoredDraft)}
        error={modalErr}
        busy={busy}
        onSubmit={handleSaveLine}
      >
        {!editingLine && (
          <DraftStatusBar
            isAr={isAr}
            hasRestoredDraft={lineDraft.hasRestoredDraft}
            isDirty={lineDraft.isDirty}
            lastSavedAt={lineDraft.lastSavedAt}
            onReset={() => lineDraft.clearDraft(initialBudgetLineForm)}
          />
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <label htmlFor="budget-line-category" className="block">
            <span className="mb-1 block font-bold">{isAr ? "فئة الموازنة" : "Budget Category"}</span>
            <select
              id="budget-line-category"
              name="budget_category"
              value={lineForm.budget_category}
              onChange={(e) => {
                const c = e.target.value as BudgetCategory;
                setLineForm((f) => ({
                  ...f,
                  budget_category: c,
                  rate_mode: c === "REVENUE_TUITION" ? f.rate_mode : "DIRECT_AMOUNT",
                }));
              }}
              className="w-full rounded-lg border px-2.5 py-2 dark:border-white/10 dark:bg-slate-800"
            >
              <option value="REVENUE_TUITION">{isAr ? "موازنة الإيرادات والرسوم" : "Revenue & Tuition"}</option>
              <option value="PAYROLL_WAGES">{isAr ? "موازنة المرتبات والأجور" : "Payroll & Wages"}</option>
              <option value="PROCUREMENT_CAPEX">{isAr ? "موازنة المشتريات والأصول" : "Procurement & CapEx"}</option>
              <option value="OPERATING_EXPENSES">{isAr ? "موازنة المصروفات التشغيلية" : "Operating Expenses"}</option>
            </select>
          </label>

          <label htmlFor="budget-line-gl-code" className="block">
            <span className="mb-1 block font-bold">{isAr ? "رقم الحساب المحاسبي (GL)" : "GL Account"}</span>
            {glAccounts.length > 0 ? (
              <select
                id="budget-line-gl-code"
                name="gl_code"
                value={lineForm.gl_code}
                onChange={(e) => setLineForm((f) => ({ ...f, gl_code: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 font-mono dark:border-white/10 dark:bg-slate-800"
              >
                {glAccounts.map((g) => (
                  <option key={g.id} value={g.code}>
                    {g.code} — {isAr ? g.name_ar : g.name_en}
                  </option>
                ))}
              </select>
            ) : (
              <input
                id="budget-line-gl-code"
                name="gl_code"
                type="text"
                required
                value={lineForm.gl_code}
                onChange={(e) => setLineForm((f) => ({ ...f, gl_code: e.target.value }))}
                className="w-full rounded-lg border px-2.5 py-2 font-mono dark:border-white/10 dark:bg-slate-800"
              />
            )}
          </label>

          <label htmlFor="budget-line-name-ar" className="block">
            <span className="mb-1 block font-bold">{isAr ? "اسم البند (عربي) *" : "Line Name (AR) *"}</span>
            <input
              id="budget-line-name-ar"
              name="line_name_ar"
              type="text"
              required
              value={lineForm.line_name_ar}
              onChange={(e) => setLineForm((f) => ({ ...f, line_name_ar: e.target.value }))}
              className="w-full rounded-lg border px-2.5 py-2 dark:border-white/10 dark:bg-slate-800"
            />
          </label>

          <label htmlFor="budget-line-name-en" className="block">
            <span className="mb-1 block font-bold">{isAr ? "اسم البند (إنجليزي)" : "Line Name (EN)"}</span>
            <input
              id="budget-line-name-en"
              name="line_name_en"
              type="text"
              value={lineForm.line_name_en}
              onChange={(e) => setLineForm((f) => ({ ...f, line_name_en: e.target.value }))}
              className="w-full rounded-lg border px-2.5 py-2 dark:border-white/10 dark:bg-slate-800"
            />
          </label>

          {lineForm.budget_category === "REVENUE_TUITION" && (
            <>
              <label htmlFor="budget-line-program" className="block">
                <span className="mb-1 block font-bold">{terms.programSingular}</span>
                <select
                  id="budget-line-program"
                  name="program_grade_id"
                  value={lineForm.program_grade_id}
                  onChange={(e) => setLineForm((f) => ({ ...f, program_grade_id: e.target.value }))}
                  className="w-full rounded-lg border px-2.5 py-2 dark:border-white/10 dark:bg-slate-800"
                >
                  <option value="">{isAr ? "— عام / بدون ربط —" : "— Unlinked —"}</option>
                  {programs.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.code} — {isAr ? p.name_ar : p.name_en}
                    </option>
                  ))}
                </select>
              </label>

              <div className="grid grid-cols-2 gap-2">
                <label htmlFor="budget-line-headcount" className="block">
                  <span className="mb-1 block font-bold">{isAr ? "العدد المخطط" : "Headcount"}</span>
                  <input
                    id="budget-line-headcount"
                    name="planned_headcount"
                    type="number"
                    min="0"
                    value={lineForm.planned_headcount}
                    onChange={(e) => setLineForm((f) => ({ ...f, planned_headcount: e.target.value }))}
                    className="w-full rounded-lg border px-2.5 py-2 font-mono dark:border-white/10 dark:bg-slate-800"
                  />
                </label>
                <label htmlFor="budget-line-rate-mode" className="block">
                  <span className="mb-1 block font-bold">{isAr ? "نمط الاحتساب" : "Rate Mode"}</span>
                  <select
                    id="budget-line-rate-mode"
                    name="rate_mode"
                    value={lineForm.rate_mode}
                    onChange={(e) =>
                      setLineForm((f) => ({
                        ...f,
                        rate_mode: e.target.value as "DIRECT_AMOUNT" | "PER_STUDENT_MONTHLY",
                      }))
                    }
                    className="w-full rounded-lg border px-2 py-2 dark:border-white/10 dark:bg-slate-800"
                  >
                    <option value="PER_STUDENT_MONTHLY">{isAr ? "العدد × الرسم" : "Headcount × Rate"}</option>
                    <option value="DIRECT_AMOUNT">{isAr ? "مبلغ مباشر" : "Direct Amount"}</option>
                  </select>
                </label>
              </div>
            </>
          )}
        </div>

        {/* 12-Month Matrix Inputs */}
        <div className="mt-3 rounded-xl border bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-800/60">
          <div className="mb-2 flex items-center justify-between">
            <span className="font-bold">
              {lineForm.rate_mode === "PER_STUDENT_MONTHLY" && lineForm.budget_category === "REVENUE_TUITION"
                ? isAr
                  ? "الرسم الشهري لكل مستفيد (يناير – ديسمبر)"
                  : "Monthly Fee Rate per Student (Jan–Dec)"
                : isAr
                  ? "المبالغ الشهرية التقديرية (يناير – ديسمبر)"
                  : "Monthly Planned Amounts (Jan–Dec)"}
            </span>
            <button
              type="button"
              onClick={() => {
                const v = Number(lineForm.monthly["1"]) || 0;
                const filled: Record<string, number> = {};
                for (let m = 1; m <= 12; m++) filled[String(m)] = v;
                setLineForm((f) => ({ ...f, monthly: filled }));
              }}
              className="rounded border bg-white px-2 py-0.5 text-[10px] font-bold text-indigo-700 dark:bg-slate-900"
            >
              {isAr ? "نسخ يناير لكل الأشهر" : "Copy Jan to All 12"}
            </button>
          </div>
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
            {monthLabels.map((ml, idx) => {
              const mk = String(idx + 1);
              return (
                <label key={mk} htmlFor={`budget-line-month-${mk}`} className="block">
                  <span className="text-[10px] font-semibold text-slate-500">{ml}</span>
                  <input
                    id={`budget-line-month-${mk}`}
                    name={`budget_month_${mk}`}
                    type="number"
                    min="0"
                    step="0.01"
                    value={lineForm.monthly[mk] ?? 0}
                    onChange={(e) =>
                      setLineForm((f) => ({
                        ...f,
                        monthly: { ...f.monthly, [mk]: Number(e.target.value) || 0 },
                      }))
                    }
                    className="w-full rounded border bg-white px-2 py-1 font-mono text-xs dark:border-white/10 dark:bg-slate-900"
                  />
                </label>
              );
            })}
          </div>
          <div className="mt-2.5 flex flex-wrap justify-between gap-2 border-t pt-2 font-mono text-[11px] font-bold dark:border-white/10">
            <span>H1: {fmtNum(lineFormPreview.h1, 2)}</span>
            <span>H2: {fmtNum(lineFormPreview.h2, 2)}</span>
            <span className="text-indigo-700 dark:text-indigo-300">
              {isAr ? "السنوي:" : "Annual:"} {fmtNum(lineFormPreview.ann, 2)} {lineForm.currency_code}
            </span>
            <span className="text-emerald-700 dark:text-emerald-300">
              USD ${fmtNum(lineFormPreview.usd, 2)}
            </span>
          </div>
        </div>
      </CrudModal>

      {/* MODAL 2: Add / Edit Founding CapEx Recovery Item */}
      <CrudModal
        open={capexModalOpen}
        onClose={() => setCapexModalOpen(false)}
        isAr={isAr}
        title={
          editingCapex
            ? isAr
              ? "تعديل بند نفقات التأسيس"
              : "Edit CapEx Recovery Item"
            : isAr
              ? "إضافة بند نفقات تأسيس واستعادة رأس مال"
              : "Add Founding CapEx Recovery Item"
        }
        error={modalErr}
        busy={busy}
        onSubmit={handleSaveCapex}
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1 block font-bold">{isAr ? "اسم البند (عربي) *" : "Item Name (AR) *"}</span>
            <input
              type="text"
              required
              value={capexForm.item_name_ar}
              onChange={(e) => setCapexForm((f) => ({ ...f, item_name_ar: e.target.value }))}
              className="w-full rounded-lg border px-2.5 py-2 dark:border-white/10 dark:bg-slate-800"
            />
          </label>
          <label className="block">
            <span className="mb-1 block font-bold">{isAr ? "اسم البند (إنجليزي)" : "Item Name (EN)"}</span>
            <input
              type="text"
              value={capexForm.item_name_en}
              onChange={(e) => setCapexForm((f) => ({ ...f, item_name_en: e.target.value }))}
              className="w-full rounded-lg border px-2.5 py-2 dark:border-white/10 dark:bg-slate-800"
            />
          </label>
          <label className="block">
            <span className="mb-1 block font-bold">{isAr ? "ممول من رأس المال" : "Funded from Capital"}</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={capexForm.funded_from_capital}
              onChange={(e) => setCapexForm((f) => ({ ...f, funded_from_capital: e.target.value }))}
              className="w-full rounded-lg border px-2.5 py-2 font-mono dark:border-white/10 dark:bg-slate-800"
            />
          </label>
          <label className="block">
            <span className="mb-1 block font-bold">{isAr ? "ممول من الإيرادات" : "Funded from Revenue"}</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={capexForm.funded_from_revenue}
              onChange={(e) => setCapexForm((f) => ({ ...f, funded_from_revenue: e.target.value }))}
              className="w-full rounded-lg border px-2.5 py-2 font-mono dark:border-white/10 dark:bg-slate-800"
            />
          </label>
          <label className="block">
            <span className="mb-1 block font-bold">{isAr ? "سنوات الاسترداد" : "Recovery Years"}</span>
            <input
              type="number"
              min="0.5"
              step="0.5"
              value={capexForm.recovery_years}
              onChange={(e) => setCapexForm((f) => ({ ...f, recovery_years: e.target.value }))}
              className="w-full rounded-lg border px-2.5 py-2 font-mono dark:border-white/10 dark:bg-slate-800"
            />
          </label>
          <label className="block">
            <span className="mb-1 block font-bold">{isAr ? "المسترد حتى الآن" : "Recovered to Date"}</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={capexForm.recovered_to_date}
              onChange={(e) => setCapexForm((f) => ({ ...f, recovered_to_date: e.target.value }))}
              className="w-full rounded-lg border px-2.5 py-2 font-mono dark:border-white/10 dark:bg-slate-800"
            />
          </label>
        </div>
      </CrudModal>

      {/* MODAL 3: Live GL Journal Entries Drill-Down */}
      {drilldownOpen && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-900/60 px-4 pt-6 pb-6 backdrop-blur-sm"
        >
          <div className="erp-thin-scroll max-h-[88vh] w-full max-w-3xl overflow-y-auto rounded-2xl bg-white p-5 shadow-2xl dark:bg-slate-900">
            <div className="flex items-center justify-between border-b pb-3 dark:border-white/10">
              <div>
                <h3 className="text-sm font-extrabold">
                  {isAr ? "تفاصيل قيود الأستاذ العام (Live GL Drill-Down)" : "Live GL Journal Entries Drill-Down"}
                </h3>
                {drilldownData && (
                  <p className="text-[11px] text-slate-500">
                    GL <b className="font-mono">{drilldownData.gl_code}</b> —{" "}
                    {isAr ? drilldownData.line_name_ar : drilldownData.line_name_en} ·{" "}
                    {isAr ? "الإجمالي الفعلي:" : "Total GL Actual:"}{" "}
                    <b className="font-mono text-indigo-700">{fmtNum(drilldownData.total_gl_actual, 2)}</b>
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setDrilldownOpen(false)}
                className="rounded-lg border px-2.5 py-1 font-bold"
              >
                ✕
              </button>
            </div>

            {drilldownLoading ? (
              <div className="py-10 text-center text-slate-500">
                {isAr ? "جارٍ تحميل قيود اليومية..." : "Loading posted journal entries..."}
              </div>
            ) : !drilldownData || drilldownData.entries.length === 0 ? (
              <div className="py-10 text-center text-slate-500">
                {isAr
                  ? "لا توجد قيود يومية مرحّلة على هذا الحساب خلال السنة المالية الحالية."
                  : "No posted journal entries found for this GL account in this fiscal year."}
              </div>
            ) : (
              <table className="mt-3 w-full text-start text-xs">
                <thead className="border-b bg-slate-50 dark:border-white/10 dark:bg-slate-800">
                  <tr>
                    <th className="px-2.5 py-2">{isAr ? "رقم القيد" : "Entry No"}</th>
                    <th className="px-2.5 py-2">{isAr ? "التاريخ" : "Date"}</th>
                    <th className="px-2.5 py-2">{isAr ? "البيان" : "Description"}</th>
                    <th className="px-2.5 py-2 text-end">{isAr ? "مدين" : "Debit"}</th>
                    <th className="px-2.5 py-2 text-end">{isAr ? "دائن" : "Credit"}</th>
                    <th className="px-2.5 py-2 text-end">{isAr ? "الأثر الفعلي" : "Net Actual"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {drilldownData.entries.map((en, i) => (
                    <tr key={`${en.journal_entry_id}-${i}`}>
                      <td className="px-2.5 py-2 font-mono font-bold">{en.entry_no}</td>
                      <td className="px-2.5 py-2 font-mono">{en.entry_date}</td>
                      <td className="px-2.5 py-2">{en.description}</td>
                      <td className="px-2.5 py-2 text-end font-mono">{fmtNum(en.debit, 2)}</td>
                      <td className="px-2.5 py-2 text-end font-mono">{fmtNum(en.credit, 2)}</td>
                      <td className="px-2.5 py-2 text-end font-mono font-bold text-indigo-700">
                        {fmtNum(en.net_actual, 2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* MODAL 4: 6-Sheet XLSX / CSV Import Wizard */}
      {importOpen && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-900/60 px-4 pt-6 pb-6 backdrop-blur-sm"
        >
          <div className="erp-thin-scroll max-h-[88vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-5 shadow-2xl dark:bg-slate-900">
            <div className="flex items-center justify-between border-b pb-3 dark:border-white/10">
              <h3 className="text-sm font-extrabold">
                {isAr ? "استيراد الموازنة (ملف Excel من 6 أوراق أو CSV)" : "Import Budget (6-Sheet XLSX or CSV)"}
              </h3>
              <button
                type="button"
                onClick={() => setImportOpen(false)}
                className="rounded-lg border px-2.5 py-1 font-bold"
              >
                ✕
              </button>
            </div>
            {modalErr && (
              <div className="mt-3 rounded-lg bg-rose-50 px-3 py-2 font-semibold text-rose-800">
                {modalErr}
              </div>
            )}
            <div className="mt-4 space-y-3">
              <input
                ref={fileInputRef}
                type="file"
                accept=".xlsx,.csv"
                onChange={(e) => {
                  setImportFile(e.target.files?.[0] || null);
                  setImportPreview(null);
                }}
                className="block w-full rounded-xl border p-2.5 text-xs dark:border-white/10"
              />
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={!importFile || busy}
                  onClick={() => void handleRunImport(true)}
                  className="rounded-xl border border-indigo-300 bg-indigo-50 px-4 py-2 font-bold text-indigo-800 disabled:opacity-50"
                >
                  {isAr ? "🔍 معاينة قبل الاعتماد (Dry-Run)" : "🔍 Dry-Run Preview"}
                </button>
                <button
                  type="button"
                  disabled={!importFile || busy}
                  onClick={() => void handleRunImport(false)}
                  className="rounded-xl bg-emerald-600 px-4 py-2 font-bold text-white disabled:opacity-50"
                >
                  {isAr ? "✅ اعتماد وحفظ (Upsert)" : "✅ Commit & Upsert"}
                </button>
              </div>

              {importPreview && (
                <div className="rounded-xl border bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-800">
                  <div className="font-bold">
                    {isAr
                      ? `نتيجة المعاينة: ${importPreview.budget_lines_count} بند موازنة + ${importPreview.capex_items_count} بند تأسيس`
                      : `Preview: ${importPreview.budget_lines_count} budget lines + ${importPreview.capex_items_count} CapEx items`}
                  </div>
                  {importPreview.warnings.length > 0 && (
                    <ul className="mt-1 list-disc ps-5 text-amber-700">
                      {importPreview.warnings.map((w, idx) => (
                        <li key={idx}>{w}</li>
                      ))}
                    </ul>
                  )}
                  <div className="mt-2 max-h-48 overflow-y-auto">
                    <table className="w-full text-start text-[11px]">
                      <thead>
                        <tr className="border-b">
                          <th className="py-1">GL</th>
                          <th className="py-1">{isAr ? "الفئة" : "Category"}</th>
                          <th className="py-1">{isAr ? "البند" : "Line"}</th>
                          <th className="py-1 text-end">{isAr ? "السنوي" : "Annual"}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {importPreview.budget_lines.slice(0, 25).map((r, i) => (
                          <tr key={i} className="border-b dark:border-white/5">
                            <td className="py-1 font-mono">{String(r.gl_code)}</td>
                            <td className="py-1">{String(r.budget_category)}</td>
                            <td className="py-1">{String(isAr ? r.line_name_ar : r.line_name_en)}</td>
                            <td className="py-1 text-end font-mono">{fmtNum(Number(r.annual_total), 0)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      <ConfirmDeleteModal
        open={Boolean(deletingItem)}
        onCancel={() => setDeletingItem(null)}
        onConfirm={() => void handleConfirmDelete()}
        isAr={isAr}
        itemLabel={deletingItem?.label || ""}
        busy={busy}
      />
    </div>
  );
}
