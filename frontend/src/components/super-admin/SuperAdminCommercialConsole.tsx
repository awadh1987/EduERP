"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import {
  BulkActionBar,
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  downloadBulkBinary,
  useBulkSelection,
} from "@/components/shared/CrudPrimitives";
import {
  assignTenantSubscriptionApi,
  createSuperAdminCouponApi,
  createSuperAdminPlanApi,
  upsertPlatformPaymentGatewayApi,
  verifyPlatformBankSlipApi,
  type NextBankSlipApproval,
  type NextPaymentGateway,
  type NextSaasCoupon,
  type NextSaasPlan,
  type NextSubscriptionStatus,
  type NextTenantSubscription,
} from "@/lib/phaseE10CommercialApi";
import {
  getPaymentProviderDefinition,
  resolveCollectionAccountForCurrency,
} from "@/lib/paymentProviders";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import StructuredPaymentGatewayForm, {
  buildPublicConfigPayload,
  createEmptyGatewayDraft,
  type GatewayTestResult,
  type StructuredGatewayDraftState,
} from "@/components/shared/StructuredPaymentGatewayForm";

interface PlatformBillingAnalytics {
  mrr_usd: number;
  arr_usd: number;
  total_tenants: number;
  active_count: number;
  trialing_count: number;
  past_due_count: number;
  total_students: number;
  total_teachers: number;
  total_storage_mb: number;
}

interface PlatformSaasInvoiceRow {
  id: string;
  invoice_number: string;
  tenant_slug: string;
  tenant_name_en: string;
  tenant_name_ar: string;
  status: string;
  currency_code: string;
  total_amount: number;
  amount_paid: number;
  due_date: string | null;
}

export default function SuperAdminCommercialConsole() {
  const { locale, isAr } = useLocale();
  const [tab, setTab] = useState<
    "analytics" | "plans" | "coupons" | "gateways" | "subscriptions" | "invoices" | "bank_slips"
  >("analytics");

  const [loading, setLoading] = useState(true);
  const [analytics, setAnalytics] = useState<PlatformBillingAnalytics | null>(null);
  const [plans, setPlans] = useState<NextSaasPlan[]>([]);
  const [coupons, setCoupons] = useState<NextSaasCoupon[]>([]);
  const [gateways, setGateways] = useState<NextPaymentGateway[]>([]);
  const [subscriptions, setSubscriptions] = useState<NextTenantSubscription[]>([]);
  const [invoices, setInvoices] = useState<PlatformSaasInvoiceRow[]>([]);
  const [slips, setSlips] = useState<NextBankSlipApproval[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Search filters
  const [planSearch, setPlanSearch] = useState("");
  const [couponSearch, setCouponSearch] = useState("");
  const [gwSearch, setGwSearch] = useState("");

  // Plan modal state
  const [showPlanModal, setShowPlanModal] = useState(false);
  const [editingPlan, setEditingPlan] = useState<NextSaasPlan | null>(null);
  const [planForm, setPlanForm] = useState({
    code: "",
    name_en: "",
    name_ar: "",
    billing_cycle: "MONTHLY" as "MONTHLY" | "ANNUAL" | "TERM",
    base_price: 299,
    included_students: 500,
    included_teachers: 50,
    allow_custom_domain: true,
    allow_external_db: false,
    hide_platform_branding: true,
    is_active: true,
  });
  const [planBusy, setPlanBusy] = useState(false);
  const [planErr, setPlanErr] = useState<string | null>(null);
  const [deletingPlan, setDeletingPlan] = useState<NextSaasPlan | null>(null);

  // Coupon modal state
  const [showCouponModal, setShowCouponModal] = useState(false);
  const [editingCoupon, setEditingCoupon] = useState<NextSaasCoupon | null>(null);
  const [couponForm, setCouponForm] = useState({
    code: "",
    name_en: "",
    name_ar: "",
    discount_type: "PERCENT" as "PERCENT" | "FIXED",
    discount_value: 15,
    is_active: true,
  });
  const [couponBusy, setCouponBusy] = useState(false);
  const [couponErr, setCouponErr] = useState<string | null>(null);
  const [deletingCoupon, setDeletingCoupon] = useState<NextSaasCoupon | null>(null);

  // Gateway modal state (Structured form + persisted non-secret draft + volatile secrets)
  const [showGwModal, setShowGwModal] = useState(false);
  const [editingGw, setEditingGw] = useState<NextPaymentGateway | null>(null);
  const initialGwDraft = useMemo(() => createEmptyGatewayDraft(), []);
  const gwDraft = usePersistedFormDraft<StructuredGatewayDraftState>(
    "super_admin_payment_gateway",
    initialGwDraft,
    {
      enabled: !editingGw,
      excludeKeys: ["secrets", "api_secret", "secret_key", "webhook_secret", "server_key", "api_key"],
    },
  );
  const [gwSecrets, setGwSecrets] = useState<Record<string, string>>({});
  const [gwTesting, setGwTesting] = useState(false);
  const [gwTestResult, setGwTestResult] = useState<GatewayTestResult | null>(null);
  const [gwBusy, setGwBusy] = useState(false);
  const [gwErr, setGwErr] = useState<string | null>(null);
  const [deletingGw, setDeletingGw] = useState<NextPaymentGateway | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  // Subscription transfer proof preview & reject modal state
  const [previewSlip, setPreviewSlip] = useState<NextBankSlipApproval | null>(null);
  const [rejectingSlip, setRejectingSlip] = useState<NextBankSlipApproval | null>(null);
  const [rejectSlipNote, setRejectSlipNote] = useState("");
  const [slipActionBusy, setSlipActionBusy] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [anRes, plRes, cpRes, gwRes, subRes, invRes, slRes] = await Promise.all([
        clientApiFetch<PlatformBillingAnalytics>("/api/v1/super-admin/billing/analytics", { locale }),
        clientApiFetch<NextSaasPlan[]>("/api/v1/super-admin/billing/plans", { locale }),
        clientApiFetch<NextSaasCoupon[]>("/api/v1/super-admin/billing/coupons", { locale }),
        clientApiFetch<NextPaymentGateway[]>("/api/v1/super-admin/payment-gateways", { locale }),
        clientApiFetch<NextTenantSubscription[]>("/api/v1/super-admin/billing/subscriptions", { locale }),
        clientApiFetch<PlatformSaasInvoiceRow[]>("/api/v1/super-admin/billing/invoices", { locale }),
        clientApiFetch<NextBankSlipApproval[]>("/api/v1/super-admin/payment-gateways/bank-slips", { locale }),
      ]);
      setAnalytics(anRes);
      setPlans(Array.isArray(plRes) ? plRes : []);
      setCoupons(Array.isArray(cpRes) ? cpRes : []);
      setGateways(Array.isArray(gwRes) ? gwRes : []);
      setSubscriptions(Array.isArray(subRes) ? subRes : []);
      setInvoices(Array.isArray(invRes) ? invRes : []);
      setSlips(Array.isArray(slRes) ? slRes : []);
    } catch (err: unknown) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : isAr
            ? "تعذر تحميل بيانات الفوترة من الخادم."
            : "Failed to load Control Plane billing data.",
      );
    } finally {
      setLoading(false);
    }
  }, [locale, isAr]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const filteredPlans = useMemo(() => {
    const q = planSearch.trim().toLowerCase();
    return plans.filter(
      (p) => !q || p.code.toLowerCase().includes(q) || p.name_en.toLowerCase().includes(q) || p.name_ar.toLowerCase().includes(q),
    );
  }, [plans, planSearch]);

  const filteredCoupons = useMemo(() => {
    const q = couponSearch.trim().toLowerCase();
    return coupons.filter(
      (c) => !q || c.code.toLowerCase().includes(q) || (c.name_en || "").toLowerCase().includes(q),
    );
  }, [coupons, couponSearch]);

  const filteredGateways = useMemo(() => {
    const q = gwSearch.trim().toLowerCase();
    return gateways.filter(
      (g) =>
        !q ||
        g.provider.toLowerCase().includes(q) ||
        g.display_name_en.toLowerCase().includes(q) ||
        g.display_name_ar.toLowerCase().includes(q),
    );
  }, [gateways, gwSearch]);

  function openCreatePlan() {
    setEditingPlan(null);
    setPlanErr(null);
    setPlanForm({
      code: "",
      name_en: "",
      name_ar: "",
      billing_cycle: "MONTHLY",
      base_price: 299,
      included_students: 500,
      included_teachers: 50,
      allow_custom_domain: true,
      allow_external_db: false,
      hide_platform_branding: true,
      is_active: true,
    });
    setShowPlanModal(true);
  }

  function openEditPlan(p: NextSaasPlan) {
    setEditingPlan(p);
    setPlanErr(null);
    setPlanForm({
      code: p.code,
      name_en: p.name_en,
      name_ar: p.name_ar,
      billing_cycle: (p.billing_cycle as "MONTHLY" | "ANNUAL" | "TERM") || "MONTHLY",
      base_price: Number(p.base_price) || 0,
      included_students: p.included_students || 500,
      included_teachers: p.included_teachers || 50,
      allow_custom_domain: Boolean(p.allow_custom_domain),
      allow_external_db: Boolean(p.allow_external_db),
      hide_platform_branding: Boolean(p.hide_platform_branding),
      is_active: p.is_active !== false,
    });
    setShowPlanModal(true);
  }

  async function handleSavePlan() {
    setPlanBusy(true);
    setPlanErr(null);
    try {
      if (editingPlan) {
        await clientApiFetch(`/api/v1/super-admin/billing/plans/${encodeURIComponent(editingPlan.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: planForm.name_en.trim(),
            name_ar: planForm.name_ar.trim() || planForm.name_en.trim(),
            billing_cycle: planForm.billing_cycle,
            base_price: Number(planForm.base_price),
            included_students: Number(planForm.included_students),
            included_teachers: Number(planForm.included_teachers),
            allow_custom_domain: planForm.allow_custom_domain,
            allow_external_db: planForm.allow_external_db,
            hide_platform_branding: planForm.hide_platform_branding,
            is_active: planForm.is_active,
          }),
        });
        setNotice(isAr ? "تم تحديث الباقة بنجاح." : "SaaS plan updated.");
      } else {
        await createSuperAdminPlanApi(
          {
            code: planForm.code.trim().toUpperCase(),
            name_en: planForm.name_en.trim(),
            name_ar: planForm.name_ar.trim() || planForm.name_en.trim(),
            billing_cycle: planForm.billing_cycle,
            base_price: Number(planForm.base_price),
            included_students: Number(planForm.included_students),
            included_teachers: Number(planForm.included_teachers),
            allow_custom_domain: planForm.allow_custom_domain,
            allow_external_db: planForm.allow_external_db,
            hide_platform_branding: planForm.hide_platform_branding,
          },
          crypto.randomUUID(),
          locale,
        );
        setNotice(isAr ? "تم إنشاء الباقة وحفظها في قاعدة البيانات." : "SaaS plan created and persisted.");
      }
      setShowPlanModal(false);
      await loadAll();
    } catch (err: unknown) {
      setPlanErr(err instanceof Error ? err.message : "Failed to save plan.");
    } finally {
      setPlanBusy(false);
    }
  }

  async function handleConfirmDeletePlan() {
    if (!deletingPlan) return;
    setDeleteBusy(true);
    try {
      await clientApiFetch(`/api/v1/super-admin/billing/plans/${encodeURIComponent(deletingPlan.id)}`, {
        method: "DELETE",
        locale,
      });
      setDeletingPlan(null);
      setNotice(isAr ? "تم تعطيل الباقة." : "Plan deactivated.");
      await loadAll();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to deactivate plan.");
      setDeletingPlan(null);
    } finally {
      setDeleteBusy(false);
    }
  }

  function openCreateCoupon() {
    setEditingCoupon(null);
    setCouponErr(null);
    setCouponForm({
      code: "",
      name_en: "",
      name_ar: "",
      discount_type: "PERCENT",
      discount_value: 15,
      is_active: true,
    });
    setShowCouponModal(true);
  }

  function openEditCoupon(c: NextSaasCoupon) {
    setEditingCoupon(c);
    setCouponErr(null);
    setCouponForm({
      code: c.code,
      name_en: c.name_en || "",
      name_ar: c.name_ar || "",
      discount_type: (c.discount_type as "PERCENT" | "FIXED") || "PERCENT",
      discount_value: Number(c.discount_value) || 10,
      is_active: Boolean(c.is_active),
    });
    setShowCouponModal(true);
  }

  async function handleSaveCoupon() {
    setCouponBusy(true);
    setCouponErr(null);
    try {
      if (editingCoupon) {
        await clientApiFetch(`/api/v1/super-admin/billing/coupons/${encodeURIComponent(editingCoupon.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            name_en: couponForm.name_en.trim() || `${couponForm.discount_value}% Promo`,
            name_ar: couponForm.name_ar.trim() || `خصم ${couponForm.discount_value}%`,
            discount_value: Number(couponForm.discount_value),
            is_active: couponForm.is_active,
          }),
        });
        setNotice(isAr ? "تم تحديث الكوبون." : "Coupon updated.");
      } else {
        await createSuperAdminCouponApi(
          {
            code: couponForm.code.trim().toUpperCase(),
            name_en: couponForm.name_en.trim() || `${couponForm.discount_value}% Promo`,
            name_ar: couponForm.name_ar.trim() || `خصم ${couponForm.discount_value}%`,
            discount_type: couponForm.discount_type,
            discount_value: Number(couponForm.discount_value),
          },
          crypto.randomUUID(),
          locale,
        );
        setNotice(isAr ? "تم إنشاء الكوبون في قاعدة البيانات." : "Coupon created and persisted.");
      }
      setShowCouponModal(false);
      await loadAll();
    } catch (err: unknown) {
      setCouponErr(err instanceof Error ? err.message : "Failed to save coupon.");
    } finally {
      setCouponBusy(false);
    }
  }

  async function handleConfirmDeleteCoupon() {
    if (!deletingCoupon) return;
    setDeleteBusy(true);
    try {
      await clientApiFetch(`/api/v1/super-admin/billing/coupons/${encodeURIComponent(deletingCoupon.id)}`, {
        method: "DELETE",
        locale,
      });
      setDeletingCoupon(null);
      setNotice(isAr ? "تم تعطيل الكوبون." : "Coupon deactivated.");
      await loadAll();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to deactivate coupon.");
      setDeletingCoupon(null);
    } finally {
      setDeleteBusy(false);
    }
  }

  function openCreateGateway() {
    setEditingGw(null);
    setGwErr(null);
    setGwSecrets({});
    setGwTestResult(null);
    gwDraft.hydrateDraft(createEmptyGatewayDraft());
    setShowGwModal(true);
  }

  function openEditGateway(gw: NextPaymentGateway) {
    setEditingGw(gw);
    setGwErr(null);
    setGwSecrets({});
    setGwTestResult(null);
    const defn = getPaymentProviderDefinition(gw.provider);
    const knownKeys = new Set((defn?.public_fields || []).map((f) => f.key));
    const structuredPub: Record<string, string> = {};
    const extraPub: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(gw.public_config_json || {})) {
      if (knownKeys.size === 0 || knownKeys.has(k)) {
        structuredPub[k] = String(v ?? "");
      } else {
        extraPub[k] = v;
      }
    }
    gwDraft.setValues({
      provider_code: gw.provider,
      category: defn?.category || "MOBILE_WALLET",
      adapter_type: gw.adapter_type,
      name_ar: gw.display_name_ar || gw.display_name_en,
      name_en: gw.display_name_en,
      supported_currencies: gw.supported_currencies?.length ? gw.supported_currencies : ["YER", "SAR", "USD"],
      public_config: structuredPub,
      extra_public_json: Object.keys(extraPub).length ? JSON.stringify(extraPub, null, 2) : "",
      gl_account_id: "",
      is_enabled: Boolean(gw.is_enabled),
      is_sandbox: Boolean(gw.is_sandbox),
      allow_portal_checkout: true,
      require_transfer_proof: defn?.default_require_proof ?? true,
      sort_order: 20,
    });
    setShowGwModal(true);
  }

  async function handleTestPlatformGateway(): Promise<GatewayTestResult | null> {
    setGwTesting(true);
    setGwTestResult(null);
    try {
      const publicCfg = buildPublicConfigPayload(gwDraft.values);
      const nonEmptySecrets: Record<string, string> = {};
      for (const [k, v] of Object.entries(gwSecrets)) {
        if (v && v.trim()) nonEmptySecrets[k] = v.trim();
      }
      const res = await clientApiFetch<GatewayTestResult>(
        "/api/v1/super-admin/payment-gateways/test-config",
        {
          method: "POST",
          body: JSON.stringify({
            provider: gwDraft.values.provider_code.trim().toUpperCase(),
            is_sandbox: gwDraft.values.is_sandbox,
            supported_currencies: gwDraft.values.supported_currencies,
            public_config_json: publicCfg,
            credentials: Object.keys(nonEmptySecrets).length > 0 ? nonEmptySecrets : undefined,
          }),
          locale,
        },
      );
      setGwTestResult(res);
      return res;
    } catch (err: unknown) {
      const failRes: GatewayTestResult = {
        ok: false,
        message_ar: err instanceof Error ? err.message : "فشل فحص الإعدادات.",
        message_en: err instanceof Error ? err.message : "Configuration validation failed.",
      };
      setGwTestResult(failRes);
      return failRes;
    } finally {
      setGwTesting(false);
    }
  }

  async function handleSaveGateway() {
    setGwBusy(true);
    setGwErr(null);
    try {
      const publicCfg = buildPublicConfigPayload(gwDraft.values);
      const creds: Record<string, string> = {};
      for (const [k, v] of Object.entries(gwSecrets)) {
        if (v && v.trim()) creds[k] = v.trim();
      }
      await upsertPlatformPaymentGatewayApi(
        {
          provider: gwDraft.values.provider_code.trim().toUpperCase(),
          adapter_type: gwDraft.values.adapter_type,
          display_name_en: gwDraft.values.name_en.trim() || gwDraft.values.name_ar.trim(),
          display_name_ar: gwDraft.values.name_ar.trim() || gwDraft.values.name_en.trim(),
          is_enabled: gwDraft.values.is_enabled,
          is_sandbox: gwDraft.values.is_sandbox,
          supported_currencies: gwDraft.values.supported_currencies,
          public_config_json: publicCfg,
          ...(Object.keys(creds).length > 0 ? { credentials: creds } : {}),
        },
        crypto.randomUUID(),
        locale,
      );
      if (!editingGw) {
        gwDraft.clearDraft(createEmptyGatewayDraft());
      }
      setGwSecrets({});
      setShowGwModal(false);
      setNotice(isAr ? "تم حفظ إعدادات بوابة الدفع وتشفير المفاتيح بنجاح." : "Payment gateway saved and secrets encrypted.");
      await loadAll();
    } catch (err: unknown) {
      setGwErr(err instanceof Error ? err.message : "Invalid configuration or failed to save gateway.");
    } finally {
      setGwBusy(false);
    }
  }

  async function handleConfirmDeleteGateway() {
    if (!deletingGw) return;
    setDeleteBusy(true);
    try {
      await clientApiFetch(`/api/v1/super-admin/payment-gateways/${encodeURIComponent(deletingGw.provider)}`, {
        method: "DELETE",
        locale,
      });
      setDeletingGw(null);
      setNotice(isAr ? "تم حذف بوابة الدفع." : "Payment gateway deleted.");
      await loadAll();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to delete payment gateway.");
      setDeletingGw(null);
    } finally {
      setDeleteBusy(false);
    }
  }

  const invoiceSel = useBulkSelection(invoices, (inv) => inv.id);
  const [invBatchBusy, setInvBatchBusy] = useState(false);

  async function handlePrintSaasInvoicesPack(format: "merged_pdf" | "zip", invoiceIds?: string[]) {
    setInvBatchBusy(true);
    setErrorMsg(null);
    setNotice(null);
    try {
      const { filename, docCount } = await downloadBulkBinary(
        "/api/v1/documents/batch/super-admin/print-saas-invoices",
        {
          locale,
          body: {
            invoice_ids: invoiceIds && invoiceIds.length > 0 ? invoiceIds : undefined,
            output_format: format,
            locale,
          },
          fallbackFilename: `platform_saas_invoices.${format === "zip" ? "zip" : "pdf"}`,
        },
      );
      setNotice(
        isAr
          ? `تم توليد حزمة فواتير المنصة الرسمية (${docCount || 1} فاتورة): ${filename}`
          : `Generated Platform-Branded SaaS Invoices Pack (${docCount || 1} invoices): ${filename}`,
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to generate Platform SaaS Invoices PDF pack.");
    } finally {
      setInvBatchBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
          {errorMsg}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900/70">
        <div className="flex flex-wrap gap-2">
          {(
            [
              ["analytics", "MRR / ARR & Seats", "التحليلات والمقاعد"],
              ["plans", "SaaS Plans", "الباقات"],
              ["coupons", "Coupons", "الكوبونات"],
              ["gateways", "Platform Gateways", "بوابات الدفع"],
              ["subscriptions", "Subscriptions", "اشتراكات المدارس"],
              ["invoices", "SaaS Invoices", "فواتير المنصة"],
              [
                "bank_slips",
                `Subscription Payments (${slips.filter((s) => (s.verification_status || s.status) === "PENDING_VERIFICATION").length})`,
                `طلبات سداد الاشتراكات (${slips.filter((s) => (s.verification_status || s.status) === "PENDING_VERIFICATION").length})`,
              ],
            ] as const
          ).map(([id, en, ar]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`rounded-lg px-3.5 py-2 text-xs font-bold ${
                tab === id
                  ? "bg-indigo-600 text-white"
                  : "text-slate-600 hover:bg-slate-100 dark:text-slate-300"
              }`}
            >
              {isAr ? ar : en}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={loadAll}
          className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:border-white/10 dark:text-slate-300"
        >
          {isAr ? "تحديث" : "Refresh"}
        </button>
      </div>

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
          {isAr ? "جاري تحميل البيانات المباشرة..." : "Loading live Control Plane data..."}
        </div>
      ) : (
        <>
          {tab === "analytics" && (
            <div className="grid gap-4 sm:grid-cols-4">
              <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
                <div className="text-xs text-slate-500">MRR</div>
                <div className="mt-1 text-2xl font-extrabold">${(analytics?.mrr_usd ?? 0).toFixed(2)}</div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
                <div className="text-xs text-slate-500">ARR</div>
                <div className="mt-1 text-2xl font-extrabold">${(analytics?.arr_usd ?? 0).toFixed(2)}</div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
                <div className="text-xs text-slate-500">{isAr ? "مقاعد الطلاب" : "Active Students"}</div>
                <div className="mt-1 text-2xl font-extrabold">
                  {(analytics?.total_students ?? 0).toLocaleString()}
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
                <div className="text-xs text-slate-500">{isAr ? "مقاعد المعلمين" : "Active Teachers"}</div>
                <div className="mt-1 text-2xl font-extrabold">
                  {(analytics?.total_teachers ?? 0).toLocaleString()}
                </div>
              </div>
            </div>
          )}

          {tab === "plans" && (
            <div className="space-y-4">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "باقات واشتراكات المنصة" : "SaaS Plans & Pricing"}
                totalCount={filteredPlans.length}
                search={planSearch}
                onSearchChange={setPlanSearch}
                addLabelAr="إضافة باقة"
                addLabelEn="Add Plan"
                onAdd={openCreatePlan}
                onRefresh={loadAll}
              />
              {filteredPlans.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد باقات مسجلة"
                  titleEn="No SaaS plans configured"
                  ctaLabelAr="إضافة أول باقة"
                  ctaLabelEn="Add First Plan"
                  onAdd={openCreatePlan}
                />
              ) : (
                <div className="grid gap-3 md:grid-cols-2">
                  {filteredPlans.map((p) => (
                    <div
                      key={p.id}
                      className="rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900/70"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="font-bold">
                            {isAr ? p.name_ar : p.name_en} ({p.code})
                          </div>
                          <div className="mt-1 text-xs text-slate-500">
                            {p.included_students} stu · {p.included_teachers} tchr · domain:{String(p.allow_custom_domain)} · extDB:{String(p.allow_external_db)} · whiteLabel:{String(p.hide_platform_branding)}
                          </div>
                        </div>
                        <div className="text-end">
                          <div className="font-bold">
                            ${Number(p.base_price).toFixed(2)} / {p.billing_cycle}
                          </div>
                          <span
                            className={`text-[11px] font-bold ${
                              p.is_active !== false ? "text-emerald-700" : "text-slate-400"
                            }`}
                          >
                            {p.is_active !== false ? "ACTIVE" : "INACTIVE"}
                          </span>
                        </div>
                      </div>
                      <div className="mt-3 flex justify-end gap-2 border-t border-slate-100 pt-3">
                        <button
                          type="button"
                          onClick={() => openEditPlan(p)}
                          className="rounded-lg border border-slate-200 px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                        >
                          {isAr ? "تعديل" : "Edit"}
                        </button>
                        {p.is_active !== false && (
                          <button
                            type="button"
                            onClick={() => setDeletingPlan(p)}
                            className="rounded-lg border border-rose-200 px-3 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                          >
                            {isAr ? "تعطيل" : "Deactivate"}
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "coupons" && (
            <div className="space-y-4">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "كوبونات الخصم" : "Promotional Coupons"}
                totalCount={filteredCoupons.length}
                search={couponSearch}
                onSearchChange={setCouponSearch}
                addLabelAr="إنشاء كوبون"
                addLabelEn="Add Coupon"
                onAdd={openCreateCoupon}
                onRefresh={loadAll}
              />
              {filteredCoupons.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد كوبونات خصم"
                  titleEn="No promotional coupons created yet"
                  ctaLabelAr="إنشاء أول كوبون"
                  ctaLabelEn="Create First Coupon"
                  onAdd={openCreateCoupon}
                />
              ) : (
                filteredCoupons.map((c) => (
                  <div
                    key={c.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70"
                  >
                    <div>
                      <div className="text-xs font-bold">
                        {c.code} — {c.discount_value}
                        {c.discount_type === "PERCENT" ? "%" : ` ${c.currency_code}`}
                      </div>
                      <div className="text-[11px] text-slate-500">{isAr ? c.name_ar : c.name_en}</div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className={`text-xs font-bold ${c.is_active ? "text-emerald-700" : "text-slate-400"}`}>
                        {c.is_active ? "ACTIVE" : "PAUSED"}
                      </span>
                      <button
                        type="button"
                        onClick={() => openEditCoupon(c)}
                        className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                      >
                        {isAr ? "تعديل" : "Edit"}
                      </button>
                      {c.is_active && (
                        <button
                          type="button"
                          onClick={() => setDeletingCoupon(c)}
                          className="rounded-lg border border-rose-200 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                        >
                          {isAr ? "تعطيل" : "Deactivate"}
                        </button>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "gateways" && (
            <div className="space-y-4">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "بوابات الدفع للمنصة" : "Platform Payment Gateways"}
                totalCount={filteredGateways.length}
                search={gwSearch}
                onSearchChange={setGwSearch}
                addLabelAr="إضافة بوابة دفع"
                addLabelEn="Add Gateway"
                onAdd={openCreateGateway}
                onRefresh={loadAll}
              />
              {filteredGateways.length === 0 ? (
                <CrudEmptyState
                  isAr={isAr}
                  titleAr="لا توجد بوابات دفع مضافة"
                  titleEn="No platform payment gateways configured"
                  ctaLabelAr="إضافة أول بوابة دفع"
                  ctaLabelEn="Add First Gateway"
                  onAdd={openCreateGateway}
                />
              ) : (
                <div className="grid gap-3 md:grid-cols-2">
                  {filteredGateways.map((gw) => {
                    const defn = getPaymentProviderDefinition(gw.provider);
                    const acct = resolveCollectionAccountForCurrency(
                      gw.public_config_json,
                      gw.supported_currencies?.[0] || "YER",
                    );
                    return (
                      <div
                        key={gw.id || gw.provider}
                        className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 shadow-xs dark:border-white/10 dark:bg-slate-900/70"
                      >
                        <div className="flex items-start gap-3">
                          <span
                            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-base text-white"
                            style={{ backgroundColor: gw.accent_color || defn?.accent_color || "#4F46E5" }}
                          >
                            {defn?.icon || "💳"}
                          </span>
                          <div>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-sm font-bold">{isAr ? gw.display_name_ar : gw.display_name_en}</span>
                              {gw.has_secret && (
                                <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-700">
                                  🔐 {gw.secret_masked || "••••"}
                                </span>
                              )}
                            </div>
                            <div className="font-mono text-[11px] text-slate-500">
                              {gw.provider} · {gw.adapter_type} · {gw.is_sandbox ? "SANDBOX" : "LIVE"} ·{" "}
                              {(gw.supported_currencies || []).join("/")}
                            </div>
                            {acct && (
                              <div className="mt-1 text-[11px] text-slate-600 dark:text-slate-300">
                                {isAr ? acct.label_ar : acct.label_en}:{" "}
                                <code dir="ltr" className="font-mono font-bold">
                                  {acct.value}
                                </code>
                              </div>
                            )}
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => openEditGateway(gw)}
                            className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                          >
                            {isAr ? "تعديل" : "Edit"}
                          </button>
                          <NextActionButton
                            variant={gw.is_enabled ? "secondary" : "primary"}
                            onAction={async (ikey) => {
                              setErrorMsg(null);
                              setNotice(null);
                              const next = !gw.is_enabled;
                              try {
                                await upsertPlatformPaymentGatewayApi({ ...gw, is_enabled: next }, ikey, locale);
                                setNotice(`${gw.provider} ${next ? "enabled" : "disabled"}.`);
                                await loadAll();
                              } catch (err: unknown) {
                                setErrorMsg(err instanceof Error ? err.message : "Failed to update gateway.");
                              }
                            }}
                          >
                            {gw.is_enabled ? (isAr ? "إيقاف" : "Disable") : isAr ? "تفعيل" : "Enable"}
                          </NextActionButton>
                          <button
                            type="button"
                            onClick={() => setDeletingGw(gw)}
                            className="rounded-lg border border-rose-200 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                          >
                            {isAr ? "حذف" : "Delete"}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {tab === "subscriptions" && (
            <div className="space-y-3">
              {subscriptions.length === 0 ? (
                <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                  {isAr ? "لا توجد اشتراكات مدارس حالياً." : "No tenant subscriptions found."}
                </div>
              ) : (
                subscriptions.map((sub) => (
                  <div
                    key={sub.tenant_id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70"
                  >
                    <div>
                      <div className="text-sm font-bold">
                        {isAr ? sub.tenant_name_ar : sub.tenant_name_en} ({sub.tenant_slug})
                      </div>
                      <div className="text-xs text-slate-500">
                        {sub.plan_code} · {sub.status} · {sub.active_students} stu · {sub.active_teachers} tchr
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <select
                        id={`sa-sub-plan-${sub.tenant_id}`}
                        name={`sub_plan_${sub.tenant_id}`}
                        aria-label={isAr ? `باقة ${sub.tenant_slug}` : `Plan for ${sub.tenant_slug}`}
                        value={sub.plan_code}
                        onChange={(e) => {
                          const pc = e.target.value;
                          setSubscriptions((prev) =>
                            prev.map((x) => (x.tenant_id === sub.tenant_id ? { ...x, plan_code: pc } : x)),
                          );
                        }}
                        className="rounded-lg border px-2 py-1 text-xs dark:bg-slate-950"
                      >
                        {plans.map((p) => (
                          <option key={p.code} value={p.code}>
                            {p.code}
                          </option>
                        ))}
                      </select>
                      <select
                        id={`sa-sub-status-${sub.tenant_id}`}
                        name={`sub_status_${sub.tenant_id}`}
                        aria-label={isAr ? `حالة اشتراك ${sub.tenant_slug}` : `Status for ${sub.tenant_slug}`}
                        value={sub.status}
                        onChange={(e) => {
                          const st = e.target.value as NextSubscriptionStatus;
                          setSubscriptions((prev) =>
                            prev.map((x) => (x.tenant_id === sub.tenant_id ? { ...x, status: st } : x)),
                          );
                        }}
                        className="rounded-lg border px-2 py-1 text-xs dark:bg-slate-950"
                      >
                        {(["TRIALING", "ACTIVE", "PAST_DUE", "READ_ONLY_GRACE", "SUSPENDED"] as const).map((s) => (
                          <option key={s} value={s}>
                            {s}
                          </option>
                        ))}
                      </select>
                      <NextActionButton
                        variant="secondary"
                        onAction={async (ikey) => {
                          setErrorMsg(null);
                          setNotice(null);
                          try {
                            await assignTenantSubscriptionApi(
                              sub.tenant_id,
                              { plan_code: sub.plan_code, status: sub.status, issue_invoice: false },
                              ikey,
                              locale,
                            );
                            setNotice(
                              isAr
                                ? `تم حفظ اشتراك ${sub.tenant_slug} بنجاح.`
                                : `Saved subscription for ${sub.tenant_slug}.`,
                            );
                            await loadAll();
                          } catch (err: unknown) {
                            setErrorMsg(err instanceof Error ? err.message : "Failed to save subscription.");
                          }
                        }}
                      >
                        {isAr ? "حفظ" : "Save"}
                      </NextActionButton>
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "invoices" && (
            <div className="space-y-3">
              <CrudToolbar
                isAr={isAr}
                title={isAr ? "فواتير اشتراكات SaaS (هوية المنصة الرسمية)" : "Platform SaaS Invoices (Platform-Branded)"}
                totalCount={invoices.length}
                onRefresh={loadAll}
                onQuickPdfPack={() => void handlePrintSaasInvoicesPack("merged_pdf")}
                quickPdfLabelAr="حزمة فواتير المنصة PDF"
                quickPdfLabelEn="Platform Invoices PDF Pack"
                extraActions={
                  invoices.length > 0 ? (
                    <button
                      type="button"
                      onClick={invoiceSel.selectAllVisible}
                      className="rounded-xl border bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      {invoiceSel.allVisibleSelected
                        ? isAr
                          ? "إلغاء تحديد الكل"
                          : "Unselect All"
                        : isAr
                          ? "تحديد كل الفواتير"
                          : "Select All Invoices"}
                    </button>
                  ) : undefined
                }
              />
              <BulkActionBar
                isAr={isAr}
                selectedCount={invoiceSel.selectedCount}
                totalMatchingCount={invoices.length}
                onSelectAllMatching={() => invoiceSel.selectAllMatching(invoices.map((i) => i.id))}
                onClear={invoiceSel.clearSelection}
                busy={invBatchBusy}
                pdfPackOptions={[
                  {
                    id: "saas-inv-pdf",
                    labelAr: "فواتير المنصة المحددة (PDF مدمج)",
                    labelEn: "Selected Platform Invoices (Merged PDF)",
                    onClick: () => void handlePrintSaasInvoicesPack("merged_pdf", invoiceSel.selectedIds),
                  },
                  {
                    id: "saas-inv-zip",
                    labelAr: "فواتير المنصة المحددة (حزمة ZIP)",
                    labelEn: "Selected Platform Invoices (ZIP Pack)",
                    onClick: () => void handlePrintSaasInvoicesPack("zip", invoiceSel.selectedIds),
                  },
                ]}
              />
              {invoices.length === 0 ? (
                <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                  {isAr ? "لا توجد فواتير SaaS صادرة بعد." : "No SaaS invoices issued yet."}
                </div>
              ) : (
                invoices.map((inv) => (
                  <div
                    key={inv.id}
                    className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70 ${invoiceSel.isSelected(inv.id) ? "ring-2 ring-blue-400" : ""}`}
                  >
                    <div className="flex items-start gap-3">
                      <input
                        id={`sa-invoice-select-${inv.id}`}
                        name={`invoice_select_${inv.id}`}
                        aria-label={isAr ? `تحديد الفاتورة ${inv.invoice_number}` : `Select invoice ${inv.invoice_number}`}
                        type="checkbox"
                        className="mt-1"
                        checked={invoiceSel.isSelected(inv.id)}
                        onChange={() => invoiceSel.toggleOne(inv.id)}
                      />
                      <div>
                        <div className="font-mono text-xs font-bold">{inv.invoice_number}</div>
                        <div className="text-xs text-slate-600">
                          {isAr ? inv.tenant_name_ar : inv.tenant_name_en} ({inv.tenant_slug})
                        </div>
                      </div>
                    </div>
                    <div className="text-end text-xs">
                      <div className="font-bold">
                        {Number(inv.total_amount).toFixed(2)} {inv.currency_code}
                      </div>
                      <div className="text-slate-500">{inv.status}</div>
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "bank_slips" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold">
                  {isAr ? "طلبات سداد الاشتراكات والتحويلات البنكية / المحافظ" : "Pending Subscription Payments & Transfer Proofs"}
                </h3>
                <span className="text-xs text-slate-500">
                  {slips.length} {isAr ? "طلب" : "records"}
                </span>
              </div>
              {slips.length === 0 ? (
                <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                  {isAr ? "لا توجد طلبات سداد اشتراكات بانتظار المراجعة." : "No subscription payment proofs pending review."}
                </div>
              ) : (
                slips.map((slip) => {
                  const vStatus = slip.verification_status || slip.status;
                  return (
                    <div
                      key={slip.payment_id}
                      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 shadow-xs dark:border-white/10 dark:bg-slate-900/70"
                    >
                      <div className="space-y-1 text-xs">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-bold">
                            {isAr ? slip.tenant_name_ar : slip.tenant_name_en}
                          </span>
                          <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                            {slip.tenant_slug}
                          </span>
                          <span className="rounded bg-indigo-50 px-2 py-0.5 font-mono text-[11px] font-bold text-indigo-700">
                            {slip.gateway_provider || slip.payment_method || "BANK_TRANSFER"}
                          </span>
                        </div>
                        <div className="text-slate-600 dark:text-slate-300">
                          <span className="font-mono font-bold text-emerald-700">
                            {Number(slip.amount).toLocaleString(undefined, { minimumFractionDigits: 2 })} {slip.currency_code}
                          </span>
                          {" · "}
                          <span className="font-mono">{slip.invoice_number}</span>
                          {" · "}
                          {isAr ? "المرجع:" : "Ref:"} <strong className="font-mono">{slip.bank_reference}</strong>
                          {slip.payer_phone_or_account && (
                            <>
                              {" · "}
                              {isAr ? "المحول:" : "From:"} <span className="font-mono">{slip.payer_phone_or_account}</span>
                            </>
                          )}
                        </div>
                        {slip.notes && (
                          <div className="text-[11px] text-slate-500">
                            {isAr ? "ملاحظة:" : "Note:"} {slip.notes}
                          </div>
                        )}
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        {slip.proof_attachment_url && (
                          <button
                            type="button"
                            onClick={() => setPreviewSlip(slip)}
                            className="rounded-lg border border-slate-300 bg-slate-50 px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:bg-slate-800 dark:text-slate-200"
                          >
                            🖼️ {isAr ? "معاينة الإيصال" : "Preview Receipt"}
                          </button>
                        )}
                        {vStatus === "PENDING_VERIFICATION" ? (
                          <>
                            <NextActionButton
                              onAction={async (ikey) => {
                                setErrorMsg(null);
                                setNotice(null);
                                try {
                                  await verifyPlatformBankSlipApi(
                                    slip.payment_id,
                                    "VERIFIED",
                                    isAr ? "معتمد وتم تفعيل الاشتراك" : "Approved & subscription activated",
                                    ikey,
                                    locale,
                                  );
                                  setNotice(
                                    isAr
                                      ? `تم اعتماد سداد ${slip.tenant_slug} وتفعيل الاشتراك بنجاح.`
                                      : `Verified ${slip.bank_reference} and activated ${slip.tenant_slug}.`,
                                  );
                                  await loadAll();
                                } catch (err: unknown) {
                                  setErrorMsg(err instanceof Error ? err.message : "Failed to verify payment.");
                                }
                              }}
                            >
                              {isAr ? "✓ اعتماد وتفعيل الاشتراك" : "✓ Approve & Activate"}
                            </NextActionButton>
                            <button
                              type="button"
                              onClick={() => {
                                setRejectingSlip(slip);
                                setRejectSlipNote("");
                              }}
                              className="rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-bold text-rose-700 hover:bg-rose-100"
                            >
                              {isAr ? "رفض مع ملاحظة" : "Reject"}
                            </button>
                          </>
                        ) : (
                          <span
                            className={`rounded-full px-3 py-1 text-xs font-bold ${
                              vStatus === "VERIFIED"
                                ? "bg-emerald-100 text-emerald-800"
                                : "bg-rose-100 text-rose-800"
                            }`}
                          >
                            {vStatus}
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })
              )}

              {previewSlip && (
                <div
                  className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm"
                  onClick={() => setPreviewSlip(null)}
                >
                  <div
                    className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border bg-white p-5 shadow-2xl dark:border-white/10 dark:bg-slate-900"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <div className="flex items-center justify-between border-b pb-3">
                      <div className="text-sm font-bold">
                        {isAr ? "معاينة إيصال سداد الاشتراك" : "Subscription Payment Receipt"} —{" "}
                        <span className="font-mono">{previewSlip.bank_reference}</span>
                      </div>
                      <button
                        type="button"
                        onClick={() => setPreviewSlip(null)}
                        className="rounded-lg border px-2.5 py-1 text-xs font-bold"
                      >
                        ✕
                      </button>
                    </div>
                    <div className="mt-4">
                      {previewSlip.proof_attachment_url?.toLowerCase().endsWith(".pdf") ? (
                        <iframe
                          src={previewSlip.proof_attachment_url}
                          title="Subscription Receipt PDF"
                          className="h-[60vh] w-full rounded-xl border"
                        />
                      ) : (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={previewSlip.proof_attachment_url || ""}
                          alt="Subscription Receipt Proof"
                          className="mx-auto max-h-[60vh] rounded-xl border object-contain"
                        />
                      )}
                    </div>
                  </div>
                </div>
              )}

              <CrudModal
                open={Boolean(rejectingSlip)}
                isAr={isAr}
                title={isAr ? "رفض طلب سداد الاشتراك" : "Reject Subscription Payment"}
                onClose={() => setRejectingSlip(null)}
                onSubmit={async () => {
                  if (!rejectingSlip) return;
                  setSlipActionBusy(true);
                  try {
                    await verifyPlatformBankSlipApi(
                      rejectingSlip.payment_id,
                      "REJECTED",
                      rejectSlipNote.trim() || "Mismatch",
                      crypto.randomUUID(),
                      locale,
                    );
                    setNotice(isAr ? `تم رفض الطلب (${rejectingSlip.bank_reference}).` : `Rejected ${rejectingSlip.bank_reference}.`);
                    setRejectingSlip(null);
                    await loadAll();
                  } catch (err: unknown) {
                    setErrorMsg(err instanceof Error ? err.message : "Failed to reject payment.");
                  } finally {
                    setSlipActionBusy(false);
                  }
                }}
                busy={slipActionBusy}
              >
                <textarea
                  required
                  rows={3}
                  value={rejectSlipNote}
                  onChange={(e) => setRejectSlipNote(e.target.value)}
                  placeholder={isAr ? "سبب الرفض (سيظهر لمدير المؤسسة)" : "Rejection reason (shown to tenant admin)"}
                  className="w-full rounded-lg border px-3 py-2 text-xs dark:bg-slate-950"
                />
              </CrudModal>
            </div>
          )}
        </>
      )}

      {/* Plan Create / Edit Modal */}
      <CrudModal
        open={showPlanModal}
        isAr={isAr}
        title={editingPlan ? (isAr ? `تعديل الباقة (${editingPlan.code})` : `Edit Plan (${editingPlan.code})`) : isAr ? "إضافة باقة جديدة" : "Create SaaS Plan"}
        onClose={() => setShowPlanModal(false)}
        onSubmit={handleSavePlan}
        busy={planBusy}
        error={planErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input id="sa-plan-code" name="plan_code" required disabled={Boolean(editingPlan)} value={planForm.code} onChange={(e) => setPlanForm({ ...planForm, code: e.target.value.toUpperCase() })} placeholder="PLAN_CODE" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <select id="sa-plan-billing-cycle" name="billing_cycle" value={planForm.billing_cycle} onChange={(e) => setPlanForm({ ...planForm, billing_cycle: e.target.value as "MONTHLY" | "ANNUAL" | "TERM" })} className="rounded-lg border px-3 py-2">
            <option value="MONTHLY">MONTHLY</option>
            <option value="TERM">TERM</option>
            <option value="ANNUAL">ANNUAL</option>
          </select>
          <input id="sa-plan-name-en" name="plan_name_en" required value={planForm.name_en} onChange={(e) => setPlanForm({ ...planForm, name_en: e.target.value })} placeholder="Plan Name (EN)" className="rounded-lg border px-3 py-2" />
          <input id="sa-plan-name-ar" name="plan_name_ar" required dir="rtl" value={planForm.name_ar} onChange={(e) => setPlanForm({ ...planForm, name_ar: e.target.value })} placeholder="اسم الباقة (عربي)" className="rounded-lg border px-3 py-2" />
          <label htmlFor="sa-plan-base-price" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "السعر الأساسي ($)" : "Base Price (USD)"}</span>
            <input id="sa-plan-base-price" name="base_price" type="number" min={0} step="0.01" value={planForm.base_price} onChange={(e) => setPlanForm({ ...planForm, base_price: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label htmlFor="sa-plan-included-students" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "حد الطلاب" : "Included Students"}</span>
            <input id="sa-plan-included-students" name="included_students" type="number" min={10} value={planForm.included_students} onChange={(e) => setPlanForm({ ...planForm, included_students: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label htmlFor="sa-plan-included-teachers" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "حد المعلمين" : "Included Teachers"}</span>
            <input id="sa-plan-included-teachers" name="included_teachers" type="number" min={1} value={planForm.included_teachers} onChange={(e) => setPlanForm({ ...planForm, included_teachers: Number(e.target.value) })} className="w-full rounded-lg border px-3 py-2" />
          </label>
        </div>
        <div className="flex flex-wrap gap-4 text-xs">
          <label htmlFor="sa-plan-allow-domain" className="flex items-center gap-1.5">
            <input id="sa-plan-allow-domain" name="allow_custom_domain" type="checkbox" checked={planForm.allow_custom_domain} onChange={(e) => setPlanForm({ ...planForm, allow_custom_domain: e.target.checked })} />
            <span>{isAr ? "نطاق مخصص" : "Custom Domain"}</span>
          </label>
          <label htmlFor="sa-plan-allow-ext-db" className="flex items-center gap-1.5">
            <input id="sa-plan-allow-ext-db" name="allow_external_db" type="checkbox" checked={planForm.allow_external_db} onChange={(e) => setPlanForm({ ...planForm, allow_external_db: e.target.checked })} />
            <span>{isAr ? "قاعدة خارجية" : "External DB"}</span>
          </label>
          <label htmlFor="sa-plan-white-label" className="flex items-center gap-1.5">
            <input id="sa-plan-white-label" name="hide_platform_branding" type="checkbox" checked={planForm.hide_platform_branding} onChange={(e) => setPlanForm({ ...planForm, hide_platform_branding: e.target.checked })} />
            <span>{isAr ? "هوية بيضاء" : "White-Label"}</span>
          </label>
          {editingPlan && (
            <label htmlFor="sa-plan-is-active" className="flex items-center gap-1.5">
              <input id="sa-plan-is-active" name="plan_is_active" type="checkbox" checked={planForm.is_active} onChange={(e) => setPlanForm({ ...planForm, is_active: e.target.checked })} />
              <span>{isAr ? "نشطة" : "Active"}</span>
            </label>
          )}
        </div>
      </CrudModal>

      {/* Coupon Create / Edit Modal */}
      <CrudModal
        open={showCouponModal}
        isAr={isAr}
        title={editingCoupon ? (isAr ? `تعديل الكوبون (${editingCoupon.code})` : `Edit Coupon (${editingCoupon.code})`) : isAr ? "إنشاء كوبون جديد" : "Create Coupon"}
        onClose={() => setShowCouponModal(false)}
        onSubmit={handleSaveCoupon}
        busy={couponBusy}
        error={couponErr}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input id="sa-coupon-code" name="coupon_code" required disabled={Boolean(editingCoupon)} value={couponForm.code} onChange={(e) => setCouponForm({ ...couponForm, code: e.target.value.toUpperCase() })} placeholder="PROMO20" className="rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100" />
          <select id="sa-coupon-discount-type" name="discount_type" disabled={Boolean(editingCoupon)} value={couponForm.discount_type} onChange={(e) => setCouponForm({ ...couponForm, discount_type: e.target.value as "PERCENT" | "FIXED" })} className="rounded-lg border px-3 py-2 disabled:bg-slate-100">
            <option value="PERCENT">PERCENT (%)</option>
            <option value="FIXED">FIXED (USD)</option>
          </select>
          <input id="sa-coupon-name-en" name="coupon_name_en" value={couponForm.name_en} onChange={(e) => setCouponForm({ ...couponForm, name_en: e.target.value })} placeholder="Coupon Label (EN)" className="rounded-lg border px-3 py-2" />
          <input id="sa-coupon-name-ar" name="coupon_name_ar" dir="rtl" value={couponForm.name_ar} onChange={(e) => setCouponForm({ ...couponForm, name_ar: e.target.value })} placeholder="وصف الكوبون (عربي)" className="rounded-lg border px-3 py-2" />
          <input id="sa-coupon-discount-value" name="discount_value" type="number" min={1} value={couponForm.discount_value} onChange={(e) => setCouponForm({ ...couponForm, discount_value: Number(e.target.value) })} className="rounded-lg border px-3 py-2" />
          {editingCoupon && (
            <label htmlFor="sa-coupon-is-active" className="flex items-center gap-2">
              <input id="sa-coupon-is-active" name="coupon_is_active" type="checkbox" checked={couponForm.is_active} onChange={(e) => setCouponForm({ ...couponForm, is_active: e.target.checked })} />
              <span>{isAr ? "نشط" : "Active"}</span>
            </label>
          )}
        </div>
      </CrudModal>

      {/* Gateway Create / Edit Modal (Structured Preset Picker + Masked Secrets + Draft Persistence) */}
      <CrudModal
        open={showGwModal}
        isAr={isAr}
        maxWidthClass="max-w-3xl"
        hasUnsavedDraft={!editingGw && gwDraft.isDirty}
        title={
          editingGw
            ? isAr
              ? `تعديل بوابة الدفع للمنصة (${editingGw.display_name_ar || editingGw.provider})`
              : `Edit Platform Gateway (${editingGw.display_name_en || editingGw.provider})`
            : isAr
              ? "إضافة بوابة دفع للمنصة"
              : "Add Platform Payment Gateway"
        }
        onClose={() => setShowGwModal(false)}
        onSubmit={handleSaveGateway}
        busy={gwBusy}
        error={gwErr}
      >
        {!editingGw && (
          <DraftStatusBar
            isAr={isAr}
            hasRestoredDraft={gwDraft.hasRestoredDraft}
            isDirty={gwDraft.isDirty}
            lastSavedAt={gwDraft.lastSavedAt}
            onReset={() => gwDraft.clearDraft(createEmptyGatewayDraft())}
          />
        )}
        <StructuredPaymentGatewayForm
          mode="platform"
          isAr={isAr}
          isEditing={Boolean(editingGw)}
          draft={gwDraft.values}
          onDraftChange={(patch) => gwDraft.patchValues(patch)}
          secrets={gwSecrets}
          onSecretsChange={setGwSecrets}
          maskedSecrets={editingGw?.masked_secrets || {}}
          webhookUrl={
            typeof window !== "undefined"
              ? `${window.location.origin}/api/v1/webhooks/saas-payments/${(gwDraft.values.provider_code || "provider").toLowerCase()}`
              : `https://edu-ye.online/api/v1/webhooks/saas-payments/${(gwDraft.values.provider_code || "provider").toLowerCase()}`
          }
          onTestConfig={handleTestPlatformGateway}
          testing={gwTesting}
          testResult={gwTestResult}
        />
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deletingPlan)}
        isAr={isAr}
        actionType="deactivate"
        itemLabel={deletingPlan ? `${deletingPlan.name_ar} (${deletingPlan.code})` : ""}
        busy={deleteBusy}
        onCancel={() => setDeletingPlan(null)}
        onConfirm={handleConfirmDeletePlan}
      />
      <ConfirmDeleteModal
        open={Boolean(deletingCoupon)}
        isAr={isAr}
        actionType="deactivate"
        itemLabel={deletingCoupon?.code || ""}
        busy={deleteBusy}
        onCancel={() => setDeletingCoupon(null)}
        onConfirm={handleConfirmDeleteCoupon}
      />
      <ConfirmDeleteModal
        open={Boolean(deletingGw)}
        isAr={isAr}
        actionType="delete"
        itemLabel={deletingGw?.provider || ""}
        busy={deleteBusy}
        onCancel={() => setDeletingGw(null)}
        onConfirm={handleConfirmDeleteGateway}
      />
    </div>
  );
}
