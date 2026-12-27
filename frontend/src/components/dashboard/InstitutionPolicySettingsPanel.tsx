"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  POLICY_LABELS,
  SECTOR_CATALOG,
  getAdaptiveWorkspaceModules,
  getInstitutionTerms,
  type AccountingMode,
  type BudgetEnforcementMode,
  type CanonicalSectorType,
  type EquityModuleMode,
  type PortalMode,
  type TuitionBillingMode,
} from "@/lib/institutionTerms";

interface WorkspaceSettingsResponse {
  id: string;
  tenant_id: string;
  slug: string;
  institution_type: string;
  sector_type: CanonicalSectorType;
  campus_count?: number;
  accounting_mode: AccountingMode;
  equity_module_mode: EquityModuleMode;
  budget_enforcement: BudgetEnforcementMode;
  tuition_billing_mode: TuitionBillingMode;
  portal_mode: PortalMode;
  enabled_modules_json: Record<string, boolean>;
  enabled_modules: Record<string, boolean>;
  ministry_license_no: string | null;
  tax_or_treasury_id: string | null;
  accreditation_body: string | null;
  allow_late_fees: boolean;
  default_grading_scale_code: string;
  updated_at: string | null;
  plan_entitlements?: {
    plan_code: string | null;
    included_modules: Record<string, boolean>;
    locked_disabled_modules: string[];
  };
}

interface InstitutionPolicySettingsPanelProps {
  onPolicySaved?: (enabledModules: Record<string, boolean>) => void;
}

const GROUP_LABELS: Record<
  "academics" | "finance" | "operations" | "portal",
  { ar: string; en: string; badgeCls: string }
> = {
  academics: {
    ar: "الوحدات الأكاديمية والتعلم",
    en: "Academics & Learning",
    badgeCls: "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200",
  },
  finance: {
    ar: "الوحدات المالية والحوكمة",
    en: "Finance & Governance",
    badgeCls: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200",
  },
  operations: {
    ar: "العمليات والخدمات الطلابية",
    en: "Operations & Campus Services",
    badgeCls: "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200",
  },
  portal: {
    ar: "البوابة وتجربة المستفيد",
    en: "Portal & Care Experience",
    badgeCls: "bg-teal-100 text-teal-800 dark:bg-teal-500/20 dark:text-teal-200",
  },
};

export default function InstitutionPolicySettingsPanel({
  onPolicySaved,
}: InstitutionPolicySettingsPanelProps) {
  const { locale, isAr } = useLocale();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [data, setData] = useState<WorkspaceSettingsResponse | null>(null);

  const [form, setForm] = useState({
    ministry_license_no: "",
    tax_or_treasury_id: "",
    accreditation_body: "",
    default_grading_scale_code: "STANDARD_4_0",
    accounting_mode: "IFRS_COMMERCIAL" as AccountingMode,
    equity_module_mode: "SHAREHOLDERS_EQUITY" as EquityModuleMode,
    budget_enforcement: "ADVISORY" as BudgetEnforcementMode,
    tuition_billing_mode: "COMMERCIAL_INSTALLMENTS" as TuitionBillingMode,
    portal_mode: "PARENT_AND_STUDENT" as PortalMode,
    allow_late_fees: true,
    enabled_modules_json: {} as Record<string, boolean>,
  });

  const loadSettings = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<WorkspaceSettingsResponse>(
        "/api/v1/tenant/workspace-settings",
        { locale },
      );
      setData(res);
      setForm({
        ministry_license_no: res.ministry_license_no || "",
        tax_or_treasury_id: res.tax_or_treasury_id || "",
        accreditation_body: res.accreditation_body || "",
        default_grading_scale_code: res.default_grading_scale_code || "STANDARD_4_0",
        accounting_mode: res.accounting_mode,
        equity_module_mode: res.equity_module_mode,
        budget_enforcement: res.budget_enforcement,
        tuition_billing_mode: res.tuition_billing_mode,
        portal_mode: res.portal_mode,
        allow_late_fees: Boolean(res.allow_late_fees),
        enabled_modules_json: { ...(res.enabled_modules_json || res.enabled_modules || {}) },
      });
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : isAr
            ? "تعذر تحميل إعدادات المنشأة والقطاع."
            : "Failed to load institution policy settings.",
      );
    } finally {
      setLoading(false);
    }
  }, [locale, isAr]);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  const lockedDisabled = new Set(data?.plan_entitlements?.locked_disabled_modules || []);

  function toggleModule(key: string) {
    if (lockedDisabled.has(key) && !form.enabled_modules_json[key]) {
      setErrorMsg(
        isAr
          ? `الوحدة (${key}) غير مشمولة في باقة الاشتراك الحالية. يرجى ترقية الباقة أولاً.`
          : `Module "${key}" is excluded by your current subscription plan. Upgrade your plan to enable it.`,
      );
      return;
    }
    setErrorMsg(null);
    setForm((prev) => ({
      ...prev,
      enabled_modules_json: {
        ...prev.enabled_modules_json,
        [key]: !prev.enabled_modules_json[key],
      },
    }));
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const updated = await clientApiFetch<WorkspaceSettingsResponse>(
        "/api/v1/tenant/workspace-settings",
        {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            ministry_license_no: form.ministry_license_no.trim() || null,
            tax_or_treasury_id: form.tax_or_treasury_id.trim() || null,
            accreditation_body: form.accreditation_body.trim() || null,
            default_grading_scale_code: form.default_grading_scale_code.trim() || "STANDARD_4_0",
            accounting_mode: form.accounting_mode,
            equity_module_mode: form.equity_module_mode,
            budget_enforcement: form.budget_enforcement,
            tuition_billing_mode: form.tuition_billing_mode,
            portal_mode: form.portal_mode,
            allow_late_fees: form.allow_late_fees,
            enabled_modules_json: form.enabled_modules_json,
          }),
        },
      );
      setData(updated);
      setForm((prev) => ({
        ...prev,
        enabled_modules_json: { ...(updated.enabled_modules_json || updated.enabled_modules || {}) },
      }));
      onPolicySaved?.(updated.enabled_modules || updated.enabled_modules_json || {});
      setNotice(
        isAr
          ? "تم حفظ إعدادات المنشأة والقطاع وتفعيل الوحدات بنجاح وتحديث الكاش الفوري."
          : "Institution, sector financial policy, and module toggles saved successfully.",
      );
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : isAr
            ? "فشل حفظ إعدادات السياسة. يرجى التحقق من الصلاحيات وحدود الباقة."
            : "Failed to save workspace policy settings.",
      );
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
        {isAr ? "جاري تحميل إعدادات المنشأة والقطاع والوحدات..." : "Loading institution & sector policy settings..."}
      </div>
    );
  }

  const sectorMeta = SECTOR_CATALOG.find((s) => s.code === data?.sector_type) || SECTOR_CATALOG[0];
  const instTerms = getInstitutionTerms(data?.institution_type, locale);
  const adaptiveModules = getAdaptiveWorkspaceModules(
    data?.institution_type,
    data?.sector_type,
    data?.campus_count ?? 1,
  );
  const activeVisibleCount = adaptiveModules.filter((m) => Boolean(form.enabled_modules_json[m.key])).length;

  return (
    <form onSubmit={handleSave} className="space-y-6 text-xs">
      {/* Live Status Header Badges */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-white/10 dark:bg-slate-900">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
              {isAr
                ? "إعدادات المنشأة والقطاع والوحدات (Sector × Institution Policy)"
                : "Institution, Sector Financial Policy & Workspace Modules"}
            </h2>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {isAr
                ? "تحكم مركزي في بيانات الترخيص والاعتماد، المعايير المحاسبية، صرامة الميزانية، وتفعيل أو تعطيل وحدات النظام ضمن حدود الباقة."
                : "Central control panel for accreditation, accounting standard, budget enforcement, and workspace feature flags within plan boundaries."}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-indigo-100 px-3 py-1 text-[11px] font-bold text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200">
              {instTerms.entityTypeLabel}
            </span>
            <span
              className={`rounded-full px-3 py-1 text-[11px] font-bold ${
                data?.sector_type === "PUBLIC"
                  ? "bg-teal-100 text-teal-800 dark:bg-teal-500/20 dark:text-teal-200"
                  : data?.sector_type === "NON_PROFIT"
                    ? "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
                    : "bg-blue-100 text-blue-800 dark:bg-blue-500/20 dark:text-blue-200"
              }`}
            >
              {isAr ? sectorMeta.label_ar : sectorMeta.label_en}
            </span>
            {data?.plan_entitlements?.plan_code && (
              <span className="rounded-full bg-slate-100 px-3 py-1 font-mono text-[11px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                PLAN: {data.plan_entitlements.plan_code}
              </span>
            )}
          </div>
        </div>

        {/* Live Active Policy Summary Strip */}
        <div className="mt-4 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 dark:border-white/10 dark:bg-slate-950/60">
            <div className="text-[10px] font-bold text-slate-500">{isAr ? "المعيار المحاسبي" : "Accounting"}</div>
            <div className="mt-0.5 font-extrabold text-slate-900 dark:text-white">
              {isAr
                ? POLICY_LABELS.accounting_mode[form.accounting_mode].ar
                : POLICY_LABELS.accounting_mode[form.accounting_mode].en}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 dark:border-white/10 dark:bg-slate-950/60">
            <div className="text-[10px] font-bold text-slate-500">{isAr ? "ضبط الميزانية" : "Budget Control"}</div>
            <div className="mt-0.5 font-extrabold text-slate-900 dark:text-white">
              {isAr
                ? POLICY_LABELS.budget_enforcement[form.budget_enforcement].ar
                : POLICY_LABELS.budget_enforcement[form.budget_enforcement].en}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 dark:border-white/10 dark:bg-slate-950/60">
            <div className="text-[10px] font-bold text-slate-500">{isAr ? "نمط الرسوم" : "Billing Mode"}</div>
            <div className="mt-0.5 font-extrabold text-slate-900 dark:text-white">
              {isAr
                ? POLICY_LABELS.tuition_billing_mode[form.tuition_billing_mode].ar
                : POLICY_LABELS.tuition_billing_mode[form.tuition_billing_mode].en}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 dark:border-white/10 dark:bg-slate-950/60">
            <div className="text-[10px] font-bold text-slate-500">{isAr ? "البوابة النشطة" : "Active Portal"}</div>
            <div className="mt-0.5 font-extrabold text-slate-900 dark:text-white">
              {isAr
                ? POLICY_LABELS.portal_mode[form.portal_mode].ar
                : POLICY_LABELS.portal_mode[form.portal_mode].en}
            </div>
          </div>
        </div>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-bold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-bold text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-200">
          {errorMsg}
        </div>
      )}

      {/* 1. Identity & Accreditation Form */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
        <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
          {isAr ? "1. الهوية الرسمية والترخيص والاعتماد" : "1. Institutional Identity & Accreditation"}
        </h3>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <label className="space-y-1">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? "رقم الترخيص الوزاري / التعليمي" : "Ministry / Education License No."}
            </span>
            <input
              value={form.ministry_license_no}
              onChange={(e) => setForm({ ...form, ministry_license_no: e.target.value })}
              placeholder={instTerms.licensePlaceholder}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? "الرقم الضريبي أو رقم الخزانة العامة" : "Tax ID / Treasury Code"}
            </span>
            <input
              value={form.tax_or_treasury_id}
              onChange={(e) => setForm({ ...form, tax_or_treasury_id: e.target.value })}
              placeholder="TAX-901288 / TR-440"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? "جهة الاعتماد الأكاديمي" : "Accreditation Body"}
            </span>
            <input
              value={form.accreditation_body}
              onChange={(e) => setForm({ ...form, accreditation_body: e.target.value })}
              placeholder={isAr ? instTerms.accreditationPlaceholderAr : instTerms.accreditationPlaceholderEn}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? "كود مقياس الدرجات الافتراضي" : "Default Grading Scale Code"}
            </span>
            <input
              value={form.default_grading_scale_code}
              onChange={(e) => setForm({ ...form, default_grading_scale_code: e.target.value })}
              placeholder="STANDARD_4_0"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
          </label>
        </div>
      </div>

      {/* 2. Sector Financial Policy Switches */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
        <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
          {isAr ? "2. السياسة المالية وضوابط الميزانية والقطاع" : "2. Sector Financial & Governance Policy"}
        </h3>
        <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <label className="space-y-1">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? "المعيار المحاسبي" : "Accounting Standard"}
            </span>
            <select
              value={form.accounting_mode}
              onChange={(e) => setForm({ ...form, accounting_mode: e.target.value as AccountingMode })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            >
              {(Object.keys(POLICY_LABELS.accounting_mode) as AccountingMode[]).map((k) => (
                <option key={k} value={k}>
                  {isAr ? POLICY_LABELS.accounting_mode[k].ar : POLICY_LABELS.accounting_mode[k].en}
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? "نموذج الملكية / التمويل" : "Equity / Funding Module"}
            </span>
            <select
              value={form.equity_module_mode}
              onChange={(e) => setForm({ ...form, equity_module_mode: e.target.value as EquityModuleMode })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            >
              {(Object.keys(POLICY_LABELS.equity_module_mode) as EquityModuleMode[]).map((k) => (
                <option key={k} value={k}>
                  {isAr ? POLICY_LABELS.equity_module_mode[k].ar : POLICY_LABELS.equity_module_mode[k].en}
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? "آلية إنفاذ الميزانية" : "Budget Enforcement"}
            </span>
            <select
              value={form.budget_enforcement}
              onChange={(e) => setForm({ ...form, budget_enforcement: e.target.value as BudgetEnforcementMode })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            >
              {(Object.keys(POLICY_LABELS.budget_enforcement) as BudgetEnforcementMode[]).map((k) => (
                <option key={k} value={k}>
                  {isAr ? POLICY_LABELS.budget_enforcement[k].ar : POLICY_LABELS.budget_enforcement[k].en}
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? "نمط فوترة الرسوم" : "Tuition Billing Mode"}
            </span>
            <select
              value={form.tuition_billing_mode}
              onChange={(e) => setForm({ ...form, tuition_billing_mode: e.target.value as TuitionBillingMode })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            >
              {(Object.keys(POLICY_LABELS.tuition_billing_mode) as TuitionBillingMode[]).map((k) => (
                <option key={k} value={k}>
                  {isAr ? POLICY_LABELS.tuition_billing_mode[k].ar : POLICY_LABELS.tuition_billing_mode[k].en}
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              {isAr ? "نمط البوابة الإلكترونية" : "Portal Experience Mode"}
            </span>
            <select
              value={form.portal_mode}
              onChange={(e) => setForm({ ...form, portal_mode: e.target.value as PortalMode })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            >
              {(Object.keys(POLICY_LABELS.portal_mode) as PortalMode[]).map((k) => (
                <option key={k} value={k}>
                  {isAr ? POLICY_LABELS.portal_mode[k].ar : POLICY_LABELS.portal_mode[k].en}
                </option>
              ))}
            </select>
          </label>

          <label className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 dark:border-white/10 dark:bg-slate-950">
            <div>
              <div className="font-bold text-slate-800 dark:text-slate-100">
                {isAr ? "السماح بغرامات التأخير التجارية" : "Allow Commercial Late Fees"}
              </div>
              <div className="text-[11px] text-slate-500">
                {isAr ? "معطّل افتراضياً للقطاع الحكومي والوقفي" : "Disabled by default for Public & Non-Profit"}
              </div>
            </div>
            <input
              type="checkbox"
              checked={form.allow_late_fees}
              onChange={(e) => setForm({ ...form, allow_late_fees: e.target.checked })}
              className="h-4 w-4 accent-indigo-600"
            />
          </label>
        </div>

        {/* Active Sector Funding Engine Explanation */}
        <div className="mt-4 rounded-xl border border-indigo-200/80 bg-indigo-50/70 px-4 py-3 text-[11px] text-indigo-950 dark:border-indigo-500/30 dark:bg-indigo-950/40 dark:text-indigo-100">
          <div className="font-extrabold">
            {isAr
              ? `محرك التمويل والملكية النشط للقطاع (${sectorMeta.short_ar}): ${POLICY_LABELS.equity_module_mode[form.equity_module_mode].ar}`
              : `Active Sector Funding Engine (${sectorMeta.short_en}): ${POLICY_LABELS.equity_module_mode[form.equity_module_mode].en}`}
          </div>
          <p className="mt-1 text-indigo-800/90 dark:text-indigo-200/90">
            {data?.sector_type === "PUBLIC"
              ? isAr
                ? "تم تفعيل محرك المخصصات والمنح الحكومية (4115) مع إخفاء بطاقات حقوق الشركاء والأوقاف غير المتوافقة تلقائياً، وتطبيق معايير IPSAS ورقابة الموازنة الصارمة."
                : "Government Appropriations (GL 4115) is active under IPSAS strict budget controls; non-applicable Private equity and Non-Profit donor cards are automatically hidden."
              : data?.sector_type === "NON_PROFIT"
                ? isAr
                  ? "تم تفعيل محرك الأوقاف وصناديق المانحين (3115/4125) مع إخفاء بطاقات الشركاء والمخصصات الحكومية غير المتوافقة تلقائياً، وتطبيق رقابة الصناديق المقيدة."
                  : "Endowments & Donor Funds (GL 3115/4125) is active under fund-restricted controls; non-applicable Private equity and Government appropriation cards are hidden."
                : isAr
                  ? "تم تفعيل محرك الشركاء وحقوق الملكية (3100) وفق معايير IFRS التجارية، مع إخفاء بطاقات المخصصات الحكومية والأوقاف غير المتوافقة تلقائياً للحفاظ على بساطة مساحة العمل."
                  : "Shareholders & Equity (GL 3100) is active under IFRS commercial standards; non-applicable Public appropriations and Non-Profit fund cards are automatically hidden."}
          </p>
        </div>
      </div>

      {/* 3. Interactive Module Feature Toggles Grid (Smart Institution-Filtered) */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
              {isAr ? "3. وحدات مساحة العمل والميزات الفعّالة" : "3. Interactive Workspace Module Toggles"}
            </h3>
            <p className="mt-0.5 text-[11px] text-slate-500">
              {isAr
                ? `يتم عرض الوحدات المتوافقة هيكلياً مع (${instTerms.entityTypeLabel} • ${sectorMeta.short_ar}) فقط. الوحدات المقفلة تتطلب ترقية الباقة.`
                : `Showing only modules structurally compatible with (${instTerms.entityTypeLabel} • ${sectorMeta.short_en}). Plan-locked modules require an upgrade.`}
            </p>
          </div>
          <span className="rounded-full bg-emerald-100 px-3 py-1 text-[11px] font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200">
            {activeVisibleCount} / {adaptiveModules.length} {isAr ? "وحدة مفعّلة" : "Active Modules"}
          </span>
        </div>

        <div className="mt-5 space-y-5">
          {(["academics", "finance", "operations", "portal"] as const).map((groupKey) => {
            const mods = adaptiveModules.filter((m) => m.group === groupKey);
            if (mods.length === 0) return null;
            const gMeta = GROUP_LABELS[groupKey];
            return (
              <div key={groupKey} className="space-y-2.5">
                <div className="flex items-center gap-2">
                  <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-extrabold ${gMeta.badgeCls}`}>
                    {isAr ? gMeta.ar : gMeta.en}
                  </span>
                </div>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {mods.map((mod) => {
                    const enabled = Boolean(form.enabled_modules_json[mod.key]);
                    const isPlanLocked = lockedDisabled.has(mod.key) && !enabled;
                    return (
                      <button
                        key={mod.key}
                        type="button"
                        onClick={() => toggleModule(mod.key)}
                        className={`flex items-start justify-between gap-3 rounded-xl border p-3.5 text-start transition ${
                          isPlanLocked
                            ? "cursor-not-allowed border-slate-200 bg-slate-100/70 opacity-70 dark:border-white/5 dark:bg-slate-950/40"
                            : enabled
                              ? "border-emerald-300 bg-emerald-50/60 dark:border-emerald-500/40 dark:bg-emerald-500/10"
                              : "border-slate-200 bg-white hover:border-slate-300 dark:border-white/10 dark:bg-slate-950/60"
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="font-bold text-slate-900 dark:text-white">
                            {isAr ? mod.label_ar : mod.label_en}
                          </div>
                          <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                            {isAr ? mod.description_ar : mod.description_en}
                          </div>
                          {isPlanLocked && (
                            <span className="mt-1.5 inline-block rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800">
                              🔒 {isAr ? "مقفل بالباقة" : "Plan Locked"}
                            </span>
                          )}
                        </div>
                        <span
                          className={`mt-0.5 inline-flex shrink-0 rounded-full px-2.5 py-0.5 text-[10px] font-extrabold ${
                            enabled
                              ? "bg-emerald-600 text-white"
                              : "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                          }`}
                        >
                          {enabled ? (isAr ? "مفعّل" : "ON") : isAr ? "معطّل" : "OFF"}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Save Action Footer */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
        <div className="text-[11px] text-slate-500">
          {data?.updated_at
            ? `${isAr ? "آخر تحديث:" : "Last updated:"} ${data.updated_at.slice(0, 19).replace("T", " ")}`
            : isAr
              ? "يتم الحفظ مباشرة في قاعدة بيانات المنشأة ومزامنة لوحة التحكم."
              : "Changes persist directly to your isolated tenant database."}
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadSettings()}
            className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-bold hover:bg-slate-50 dark:border-white/15 dark:hover:bg-slate-800"
          >
            {isAr ? "إعادة تحميل" : "Reload"}
          </button>
          <button
            type="submit"
            disabled={saving}
            className="rounded-xl bg-indigo-600 px-5 py-2 text-xs font-extrabold text-white shadow-xs hover:bg-indigo-700 disabled:opacity-60"
          >
            {saving
              ? isAr
                ? "جاري الحفظ..."
                : "Saving..."
              : isAr
                ? "حفظ إعدادات المنشأة والوحدات"
                : "Save Institution & Module Policy"}
          </button>
        </div>
      </div>
    </form>
  );
}
