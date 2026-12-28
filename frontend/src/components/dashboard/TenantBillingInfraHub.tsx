"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import { CrudModal } from "@/components/shared/CrudPrimitives";
import {
  NEXT_PLATFORM_BASE_DOMAIN,
  NEXT_PLATFORM_CNAME_TARGET,
  changeTenantPlanApi,
  configureTenantExternalDbApi,
  createSaasBillingCheckoutApi,
  deleteTenantCustomDomainApi,
  probeTenantExternalDbApi,
  rollbackTenantExternalDbApi,
  rotateTenantExternalDbApi,
  setTenantCustomDomainApi,
  validateNextCustomDomain,
  verifyTenantCustomDomainApi,
  type NextCustomDomainStatus,
  type NextSaasPlan,
  type NextSubscriptionStatus,
} from "@/lib/phaseE10CommercialApi";
import {
  getPaymentProviderDefinition,
  resolveCollectionAccountForCurrency,
} from "@/lib/paymentProviders";
import TenantPaymentMethodsPanel from "@/components/dashboard/TenantPaymentMethodsPanel";

export function NextTenantBillingStatusBanner({
  status,
  onOpenBilling,
}: {
  status: NextSubscriptionStatus;
  onOpenBilling: () => void;
}) {
  const { isAr } = useLocale();
  if (status !== "PAST_DUE" && status !== "READ_ONLY_GRACE" && status !== "SUSPENDED") return null;
  const critical = status === "READ_ONLY_GRACE" || status === "SUSPENDED";
  return (
    <div
      role="alert"
      className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs ${
        critical
          ? "border-rose-300 bg-rose-50 text-rose-900"
          : "border-amber-300 bg-amber-50 text-amber-900"
      }`}
    >
      <div>
        <div className="font-bold">
          {status === "READ_ONLY_GRACE"
            ? isAr
              ? "وضع فترة السماح للقراءة فقط (READ_ONLY_GRACE)"
              : "Read-Only Grace Mode Active (HTTP 402 on writes)"
            : isAr
              ? "فاتورة الاشتراك متأخرة السداد (PAST_DUE)"
              : "SaaS Subscription Invoice Past Due (PAST_DUE)"}
        </div>
        <div className="mt-0.5 opacity-90">
          {isAr
            ? "يمكنك السداد الإلكتروني أو رفع إشعار التحويل البنكي في الفوترة والبنية التحتية دون انقطاع."
            : "Viewing, data exports, and invoice settlement remain available in Billing & Infrastructure."}
        </div>
      </div>
      <button
        type="button"
        onClick={onOpenBilling}
        className="rounded-full bg-slate-900 px-3.5 py-1.5 text-xs font-bold text-white"
      >
        {isAr ? "سداد الآن" : "Settle Now"}
      </button>
    </div>
  );
}

interface TenantSubscriptionPayload {
  slug: string;
  entitlements?: {
    plan_code?: string;
    status?: NextSubscriptionStatus;
    included_students?: number;
    included_teachers?: number;
    storage_quota_mb?: number;
    ai_token_quota?: number;
    allow_external_db?: boolean;
    allow_custom_domain?: boolean;
  } | null;
  live_usage?: {
    active_students_count: number;
    active_teachers_count: number;
    storage_used_mb: number;
  };
}

interface TenantSaasInvoice {
  id: string;
  invoice_number: string;
  status: string;
  currency_code: string;
  total_amount: number;
  amount_paid: number;
  due_date?: string | null;
}

export default function TenantBillingInfraHub({
  subscriptionStatus,
  onSubscriptionStatusChange,
}: {
  subscriptionStatus: NextSubscriptionStatus;
  onSubscriptionStatusChange: (next: NextSubscriptionStatus) => void;
}) {
  const { locale, isAr, brand } = useLocale();
  const terms = getInstitutionTerms(brand.institution_type, locale);
  const slug =
    brand.slug ||
    (typeof window !== "undefined" &&
    window.location.hostname.toLowerCase().endsWith(`.${NEXT_PLATFORM_BASE_DOMAIN}`)
      ? window.location.hostname.toLowerCase().slice(0, -(NEXT_PLATFORM_BASE_DOMAIN.length + 1))
      : "school");
  const fallbackUrl = `https://${slug}.${NEXT_PLATFORM_BASE_DOMAIN}`;
  const [tab, setTab] = useState<"subscription" | "custom_domain" | "gateways" | "external_db" | "backups_health">("subscription");
  const [backupHealth, setBackupHealth] = useState<{
    encryption?: string;
    timer?: { unit: string; schedule: string; active_state: string; next_run?: string | null };
    snapshots?: Array<{ bundle_name: string; size_mb: number; created_at_utc?: string; database_sha256?: string | null }>;
    system_snapshots?: Array<{
      bundle_name: string;
      tier: string;
      created_at_utc?: string;
      status?: string;
      encryption?: string;
      schema_version?: string | null;
      db_sha256?: string | null;
      total_size_mb?: number;
    }>;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [subInfo, setSubInfo] = useState<TenantSubscriptionPayload | null>(null);
  const [plans, setPlans] = useState<NextSaasPlan[]>([]);
  const [invoices, setInvoices] = useState<TenantSaasInvoice[]>([]);
  const [targetPlanCode, setTargetPlanCode] = useState("");

  const [domainInput, setDomainInput] = useState("");
  const [activeDomain, setActiveDomain] = useState<string | null>(null);
  const [domainStatus, setDomainStatus] = useState<NextCustomDomainStatus>("NOT_CONFIGURED");
  const [dnsRecords, setDnsRecords] = useState<Record<string, unknown> | null>(null);

  // Active Platform Payment Methods & Tenant Remittance Requests
  const [platformMethods, setPlatformMethods] = useState<
    Array<{
      id: string;
      provider: string;
      adapter_type: string;
      category?: string;
      settlement_flow?: string;
      accent_color?: string;
      display_name_en: string;
      display_name_ar: string;
      is_sandbox: boolean;
      supported_currencies: string[];
      public_config_json: Record<string, string>;
    }>
  >([]);
  const [subPayments, setSubPayments] = useState<
    Array<{
      payment_id: string;
      invoice_number?: string;
      provider: string;
      amount: number;
      currency_code: string;
      reference_no: string;
      payer_phone_or_account?: string | null;
      verification_status: string;
      notes?: string | null;
      created_at?: string;
    }>
  >([]);
  const [remitOpen, setRemitOpen] = useState(false);
  const [remitProvider, setRemitProvider] = useState("");
  const [remitInvoiceId, setRemitInvoiceId] = useState("");
  const [remitAmount, setRemitAmount] = useState("");
  const [remitCurrency, setRemitCurrency] = useState("USD");
  const [remitRef, setRemitRef] = useState("");
  const [remitPayer, setRemitPayer] = useState("");
  const [remitFile, setRemitFile] = useState<File | null>(null);
  const [remitBusy, setRemitBusy] = useState(false);
  const [remitErr, setRemitErr] = useState<string | null>(null);
  const [copiedPlatAcct, setCopiedPlatAcct] = useState<string | null>(null);

  const [dbMode, setDbMode] = useState<"MANAGED_CLUSTER" | "EXTERNAL_POSTGRES">("MANAGED_CLUSTER");
  const [extHost, setExtHost] = useState("");
  const [extDbName, setExtDbName] = useState("");
  const [extUser, setExtUser] = useState("");
  const [extPassword, setExtPassword] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [subRes, plRes, invRes, domRes, platMethodsRes, subPaysRes, dbRes, bkpRes] = await Promise.all([
        clientApiFetch<TenantSubscriptionPayload>("/api/v1/billing/subscription", { locale }),
        clientApiFetch<NextSaasPlan[]>("/api/v1/billing/plans", { locale }).catch(() => []),
        clientApiFetch<TenantSaasInvoice[]>("/api/v1/billing/invoices", { locale }).catch(() => []),
        clientApiFetch<{
          custom_domain?: string | null;
          domain_status?: NextCustomDomainStatus;
          dns_instructions?: Record<string, unknown> | null;
        }>("/api/v1/tenant/infrastructure/custom-domain", { locale }).catch(() => ({})),
        clientApiFetch<typeof platformMethods>("/api/v1/billing/payment-methods", { locale }).catch(() => []),
        clientApiFetch<typeof subPayments>("/api/v1/billing/subscription-payments", { locale }).catch(() => []),
        clientApiFetch<{
          db_hosting_mode?: string;
          db_host?: string;
          db_name?: string;
          db_user?: string;
        }>("/api/v1/tenant/infrastructure/external-db", { locale }).catch(() => ({})),
        clientApiFetch<typeof backupHealth>("/api/v1/system/backups", { locale }).catch(() => null),
      ]);
      setBackupHealth(bkpRes);
      setSubInfo(subRes);
      if (subRes?.entitlements?.status) {
        onSubscriptionStatusChange(subRes.entitlements.status);
      }
      const planList = Array.isArray(plRes) ? plRes : [];
      setPlans(planList);
      setTargetPlanCode((prev) => prev || subRes?.entitlements?.plan_code || planList[0]?.code || "");
      setInvoices(Array.isArray(invRes) ? invRes : []);
      if (domRes && "custom_domain" in domRes) {
        setActiveDomain(domRes.custom_domain || null);
        setDomainInput(domRes.custom_domain || "");
        setDomainStatus(domRes.domain_status || (domRes.custom_domain ? "PENDING_DNS" : "NOT_CONFIGURED"));
        setDnsRecords(domRes.dns_instructions || null);
      }
      const pmList = Array.isArray(platMethodsRes) ? platMethodsRes : [];
      setPlatformMethods(pmList);
      if (pmList.length > 0) {
        setRemitProvider((prev) => prev || pmList[0].provider);
      }
      setSubPayments(Array.isArray(subPaysRes) ? subPaysRes : []);
      if (dbRes && "db_hosting_mode" in dbRes) {
        setDbMode(dbRes.db_hosting_mode === "EXTERNAL_POSTGRES" ? "EXTERNAL_POSTGRES" : "MANAGED_CLUSTER");
        if (dbRes.db_host) setExtHost(dbRes.db_host);
        if (dbRes.db_name) setExtDbName(dbRes.db_name);
        if (dbRes.db_user) setExtUser(dbRes.db_user);
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load billing & infrastructure settings.");
    } finally {
      setLoading(false);
    }
  }, [locale, onSubscriptionStatusChange]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const ent = subInfo?.entitlements;
  const usage = subInfo?.live_usage;
  const currentPlanCode = ent?.plan_code || "STARTER";

  return (
    <div className="space-y-5">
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
        <div className="flex flex-wrap gap-1.5">
          {(
            [
              ["subscription", "Subscription & Usage", "الاشتراك والاستهلاك"],
              ["custom_domain", "Custom Domain", "النطاق المخصص"],
              ["gateways", "Payment Gateways", "بوابات الدفع"],
              ["external_db", "External PostgreSQL", "PostgreSQL خارجي"],
              ["backups_health", "Backup Health", "سلامة النسخ الاحتياطي"],
            ] as const
          ).map(([id, en, ar]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`rounded-lg px-3 py-1.5 text-xs font-bold ${
                tab === id ? "bg-indigo-600 text-white" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300"
              }`}
            >
              {isAr ? ar : en}
            </button>
          ))}
        </div>
        <span className="rounded-full bg-slate-100 px-3 py-1 font-mono text-[11px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
          {currentPlanCode} · {subscriptionStatus}
        </span>
      </div>

      {loading ? (
        <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500">
          {isAr ? "جاري تحميل بيانات الاشتراك والبنية التحتية..." : "Loading live subscription and infrastructure..."}
        </div>
      ) : (
        <>
          {tab === "subscription" && (
            <div className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-4">
                {[
                  {
                    en: "Active Students",
                    ar: "الطلاب النشطون",
                    used: usage?.active_students_count ?? 0,
                    max: ent?.included_students ?? 250,
                  },
                  {
                    en: "Teachers/Staff",
                    ar: "المعلمون والكادر",
                    used: usage?.active_teachers_count ?? 0,
                    max: ent?.included_teachers ?? 25,
                  },
                  {
                    en: "Storage MB",
                    ar: "التخزين (MB)",
                    used: usage?.storage_used_mb ?? 0,
                    max: ent?.storage_quota_mb ?? 5120,
                  },
                  {
                    en: "AI Token Quota",
                    ar: "حصة الذكاء",
                    used: 0,
                    max: ent?.ai_token_quota ?? 100000,
                  },
                ].map((item) => {
                  const pct = Math.min(100, Math.round((item.used / Math.max(1, item.max)) * 100));
                  return (
                    <div key={item.en} className="rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
                      <div className="flex justify-between text-xs font-semibold">
                        <span>{isAr ? item.ar : item.en}</span>
                        <span>{pct}%</span>
                      </div>
                      <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                        <div className="h-full bg-indigo-600" style={{ width: `${pct}%` }} />
                      </div>
                      <div className="mt-1.5 text-[11px] text-slate-500">
                        {item.used.toLocaleString()} / {item.max.toLocaleString()}
                      </div>
                    </div>
                  );
                })}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
                <div className="text-xs">
                  <div className="font-bold">{isAr ? "تغيير الباقة السحابية" : "Upgrade / Change Plan"}</div>
                  <div className="text-slate-500">
                    {currentPlanCode} → {targetPlanCode}
                  </div>
                </div>
                <div className="flex gap-2">
                  <select
                    value={targetPlanCode}
                    onChange={(e) => setTargetPlanCode(e.target.value)}
                    className="rounded-lg border px-2.5 py-1.5 text-xs dark:bg-slate-950"
                  >
                    {plans.map((p) => (
                      <option key={p.code} value={p.code}>
                        {p.code} (${p.base_price} / {p.billing_cycle})
                      </option>
                    ))}
                  </select>
                  <NextActionButton
                    onAction={async (ikey) => {
                      setNotice(null);
                      setErrorMsg(null);
                      try {
                        await changeTenantPlanApi(targetPlanCode, null, ikey, locale);
                        setNotice(isAr ? `تم تغيير الباقة إلى ${targetPlanCode}.` : `Switched plan to ${targetPlanCode}.`);
                        await loadAll();
                      } catch (err: unknown) {
                        setErrorMsg(err instanceof Error ? err.message : "Plan change failed.");
                      }
                    }}
                  >
                    {isAr ? "تطبيق الباقة" : "Change Plan"}
                  </NextActionButton>
                </div>
              </div>

              {/* Active Platform Payment Channels & Subscription Remittance */}
              <div className="space-y-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold">
                      {isAr ? "💳 قنوات سداد اشتراك المنصة (الكريمي، المحافظ اليمنية، والبطاقات)" : "💳 Platform Subscription Payment Channels"}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {isAr
                        ? "حوّل رسوم الاشتراك عبر إحدى القنوات المفعّلة وأرفق إشعار التحويل لتفعيل الاشتراك."
                        : "Settle your subscription via an active platform wallet, bank transfer, or online gateway."}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      const unpaid = invoices.find((i) => i.status !== "PAID");
                      if (unpaid) {
                        setRemitInvoiceId(unpaid.id);
                        setRemitAmount(String(Math.max(0, Number(unpaid.total_amount) - Number(unpaid.amount_paid))));
                        setRemitCurrency(unpaid.currency_code || "USD");
                      }
                      setRemitErr(null);
                      setRemitOpen(true);
                    }}
                    className="rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-indigo-700"
                  >
                    {isAr ? "📤 إرسال إشعار سداد اشتراك" : "📤 Submit Subscription Transfer Proof"}
                  </button>
                </div>

                {platformMethods.length === 0 ? (
                  <div className="rounded-lg border border-dashed p-3 text-xs text-slate-500">
                    {isAr
                      ? "لم يتم نشر قنوات دفع منصة عامة بعد — تواصل مع إدارة المنصة."
                      : "No active platform payment channels published yet."}
                  </div>
                ) : (
                  <div className="grid gap-2.5 sm:grid-cols-2">
                    {platformMethods.map((pm) => {
                      const defn = getPaymentProviderDefinition(pm.provider);
                      const acct = resolveCollectionAccountForCurrency(
                        pm.public_config_json,
                        pm.supported_currencies?.[0] || "YER",
                      );
                      return (
                        <div
                          key={pm.id}
                          className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-xs dark:border-white/10 dark:bg-slate-950/60"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2 font-bold">
                              <span>{defn?.icon || "💳"}</span>
                              <span>{isAr ? pm.display_name_ar : pm.display_name_en}</span>
                            </div>
                            <span className="font-mono text-[10px] text-slate-500">
                              {(pm.supported_currencies || []).join("/")}
                            </span>
                          </div>
                          {acct && (
                            <div className="mt-2 flex items-center justify-between gap-2 rounded-lg border bg-white px-2.5 py-1.5 dark:border-white/10 dark:bg-slate-900">
                              <code dir="ltr" className="font-mono text-[11px] font-bold text-indigo-700 dark:text-indigo-300">
                                {acct.value}
                              </code>
                              <button
                                type="button"
                                onClick={async () => {
                                  try {
                                    await navigator.clipboard.writeText(acct.value);
                                    setCopiedPlatAcct(pm.provider);
                                    setTimeout(() => setCopiedPlatAcct(null), 1800);
                                  } catch {
                                    // ignore
                                  }
                                }}
                                className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-bold hover:bg-slate-200 dark:bg-slate-800"
                              >
                                {copiedPlatAcct === pm.provider ? (isAr ? "✓ نُسخ" : "✓ Copied") : isAr ? "نسخ" : "Copy"}
                              </button>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}

                {subPayments.length > 0 && (
                  <div className="space-y-1.5 border-t pt-3 dark:border-white/10">
                    <div className="text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "طلبات سداد الاشتراك المرسلة:" : "Submitted Subscription Payments:"}
                    </div>
                    {subPayments.map((sp) => (
                      <div
                        key={sp.payment_id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-2.5 text-xs dark:border-white/10"
                      >
                        <div>
                          <span className="font-mono font-bold">{sp.provider}</span> ·{" "}
                          <span className="font-mono font-bold text-emerald-700">
                            {Number(sp.amount).toFixed(2)} {sp.currency_code}
                          </span>{" "}
                          · {isAr ? "المرجع:" : "Ref:"} <span className="font-mono">{sp.reference_no}</span>
                        </div>
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                            sp.verification_status === "VERIFIED"
                              ? "bg-emerald-100 text-emerald-800"
                              : sp.verification_status === "REJECTED"
                                ? "bg-rose-100 text-rose-800"
                                : "bg-amber-100 text-amber-800"
                          }`}
                        >
                          {sp.verification_status}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="space-y-2 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
                <div className="text-xs font-bold">{isAr ? "فواتير الاشتراك السحابي" : "SaaS Subscription Invoices"}</div>
                {invoices.length === 0 ? (
                  <div className="text-xs text-slate-500">
                    {isAr ? "لا توجد فواتير اشتراك مستحقة حالياً." : "No SaaS invoices issued yet."}
                  </div>
                ) : (
                  invoices.map((inv) => (
                    <div key={inv.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3 text-xs dark:border-white/10">
                      <div>
                        <div className="font-mono font-bold">
                          {inv.invoice_number} · {Number(inv.total_amount).toFixed(2)} {inv.currency_code}
                        </div>
                        <div className="text-slate-500">
                          {inv.status} {inv.due_date ? `· Due: ${inv.due_date}` : ""}
                        </div>
                      </div>
                      {inv.status !== "PAID" && (
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              setRemitInvoiceId(inv.id);
                              setRemitAmount(String(Math.max(0, Number(inv.total_amount) - Number(inv.amount_paid))));
                              setRemitCurrency(inv.currency_code || "USD");
                              setRemitErr(null);
                              setRemitOpen(true);
                            }}
                            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-indigo-700"
                          >
                            {isAr ? "سداد بحوالة / محفظة" : "Pay via Wallet / Bank"}
                          </button>
                          <NextActionButton
                            variant="secondary"
                            onAction={async (ikey) => {
                              setNotice(null);
                              setErrorMsg(null);
                              try {
                                await createSaasBillingCheckoutApi(
                                  { invoice_id: inv.id, provider: platformMethods[0]?.provider || "BANK_TRANSFER" },
                                  ikey,
                                  locale,
                                );
                                setNotice(isAr ? "تم بدء سداد الفاتورة بنجاح." : "SaaS invoice checkout created.");
                                await loadAll();
                              } catch (err: unknown) {
                                setErrorMsg(err instanceof Error ? err.message : "Checkout failed.");
                              }
                            }}
                          >
                            {isAr ? "دفع إلكتروني" : "Online Checkout"}
                          </NextActionButton>
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>

              <CrudModal
                open={remitOpen}
                isAr={isAr}
                title={isAr ? "إرسال إشعار سداد اشتراك المنصة" : "Submit Subscription Payment Proof"}
                onClose={() => setRemitOpen(false)}
                onSubmit={async () => {
                  setRemitBusy(true);
                  setRemitErr(null);
                  try {
                    const fd = new FormData();
                    fd.append("provider", remitProvider || platformMethods[0]?.provider || "BANK_EXCHANGE_TRANSFER");
                    fd.append("amount", remitAmount);
                    fd.append("currency_code", remitCurrency);
                    fd.append("reference_no", remitRef.trim());
                    if (remitPayer.trim()) fd.append("payer_phone_or_account", remitPayer.trim());
                    if (remitInvoiceId) fd.append("invoice_id", remitInvoiceId);
                    if (remitFile) fd.append("proof_file", remitFile);
                    await clientApiFetch("/api/v1/billing/subscription-payments", {
                      method: "POST",
                      body: fd,
                      locale,
                    });
                    setRemitOpen(false);
                    setRemitRef("");
                    setRemitPayer("");
                    setRemitFile(null);
                    setNotice(
                      isAr
                        ? "تم إرسال إشعار سداد الاشتراك لمراجعة إدارة المنصة بنجاح."
                        : "Subscription payment proof submitted for platform verification.",
                    );
                    await loadAll();
                  } catch (err: unknown) {
                    setRemitErr(err instanceof Error ? err.message : "Failed to submit subscription payment.");
                  } finally {
                    setRemitBusy(false);
                  }
                }}
                busy={remitBusy}
                error={remitErr}
              >
                <div className="grid gap-3 text-xs sm:grid-cols-2">
                  <select
                    required
                    value={remitProvider}
                    onChange={(e) => setRemitProvider(e.target.value)}
                    className="rounded-lg border px-3 py-2 dark:bg-slate-950"
                  >
                    {platformMethods.length > 0 ? (
                      platformMethods.map((pm) => (
                        <option key={pm.provider} value={pm.provider}>
                          {isAr ? pm.display_name_ar : pm.display_name_en} ({pm.provider})
                        </option>
                      ))
                    ) : (
                      <option value="KURAIMI_MFLOOS">KURAIMI_MFLOOS</option>
                    )}
                  </select>
                  <select
                    value={remitCurrency}
                    onChange={(e) => setRemitCurrency(e.target.value)}
                    className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950"
                  >
                    <option value="USD">USD</option>
                    <option value="SAR">SAR</option>
                    <option value="YER">YER</option>
                  </select>
                  <input
                    required
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={remitAmount}
                    onChange={(e) => setRemitAmount(e.target.value)}
                    placeholder={isAr ? "المبلغ المحوّل" : "Transferred Amount"}
                    className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950"
                  />
                  <input
                    required
                    dir="ltr"
                    value={remitRef}
                    onChange={(e) => setRemitRef(e.target.value)}
                    placeholder={isAr ? "رقم العملية / الحوالة" : "Transfer Reference No."}
                    className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950"
                  />
                  <input
                    dir="ltr"
                    value={remitPayer}
                    onChange={(e) => setRemitPayer(e.target.value)}
                    placeholder={isAr ? "رقم الجوال أو الحساب المحوّل منه" : "Payer Phone or Account"}
                    className="rounded-lg border px-3 py-2 font-mono sm:col-span-2 dark:bg-slate-950"
                  />
                  <label className="space-y-1 sm:col-span-2">
                    <span className="font-semibold text-slate-600">
                      {isAr ? "إرفاق صورة الإيصال أو PDF (اختياري، حتى 4 MB)" : "Upload Receipt Image/PDF (optional, max 4 MB)"}
                    </span>
                    <input
                      type="file"
                      accept="image/png,image/jpeg,image/webp,application/pdf"
                      onChange={(e) => setRemitFile(e.target.files?.[0] || null)}
                      className="w-full rounded-lg border border-dashed p-2 text-xs"
                    />
                  </label>
                </div>
              </CrudModal>
            </div>
          )}

          {tab === "custom_domain" && (
            <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-bold">
                  {isAr ? `النطاق المخصص ${terms.entityForAr}` : `${terms.entityName} Custom Domain Manager`}
                </div>
                <span className="rounded-full bg-indigo-100 px-3 py-1 text-xs font-bold text-indigo-800">{domainStatus}</span>
              </div>
              <div className="text-xs text-slate-500">
                {isAr ? "النطاق الافتراضي النشط دائماً:" : "Default subdomain always active:"}{" "}
                <code dir="ltr" className="font-mono font-bold text-indigo-600">{fallbackUrl}</code>
              </div>
              <div className="flex flex-wrap gap-2">
                <input
                  value={domainInput}
                  onChange={(e) => setDomainInput(e.target.value)}
                  placeholder="erp.yourschool.edu.ye"
                  dir="ltr"
                  className="flex-1 rounded-lg border px-3 py-2 font-mono text-xs dark:bg-slate-950"
                />
                <NextActionButton
                  onAction={async (ikey) => {
                    setNotice(null);
                    setErrorMsg(null);
                    const check = validateNextCustomDomain(domainInput);
                    if (!check.valid) {
                      setErrorMsg(check.error || "Invalid FQDN");
                      return;
                    }
                    try {
                      await setTenantCustomDomainApi(check.domain, ikey, locale);
                      setNotice(`Saved custom domain ${check.domain}.`);
                      await loadAll();
                    } catch (err: unknown) {
                      setErrorMsg(err instanceof Error ? err.message : "Failed to save custom domain.");
                    }
                  }}
                >
                  {isAr ? "حفظ" : "Save"}
                </NextActionButton>
                <NextActionButton
                  variant="accent"
                  onAction={async (ikey) => {
                    setNotice(null);
                    setErrorMsg(null);
                    try {
                      const res = await verifyTenantCustomDomainApi(ikey, locale);
                      setNotice(`DNS/TLS verification: ${JSON.stringify(res.domain_status || res)}`);
                      await loadAll();
                    } catch (err: unknown) {
                      setErrorMsg(err instanceof Error ? err.message : "Verification failed.");
                    }
                  }}
                >
                  {isAr ? "تحقق من DNS و TLS" : "Verify DNS & TLS"}
                </NextActionButton>
                {activeDomain && (
                  <NextActionButton
                    variant="danger"
                    onAction={async (ikey) => {
                      setNotice(null);
                      setErrorMsg(null);
                      try {
                        await deleteTenantCustomDomainApi(ikey, locale);
                        setNotice("Removed custom domain.");
                        await loadAll();
                      } catch (err: unknown) {
                        setErrorMsg(err instanceof Error ? err.message : "Failed to remove domain.");
                      }
                    }}
                  >
                    {isAr ? "إزالة" : "Remove"}
                  </NextActionButton>
                )}
              </div>
              {activeDomain && (
                <div className="rounded-lg border bg-slate-50 p-3 font-mono text-[11px] dark:bg-slate-950" dir="ltr">
                  <div>CNAME: {activeDomain} → {NEXT_PLATFORM_CNAME_TARGET}</div>
                  {dnsRecords && <pre className="mt-1 overflow-x-auto">{JSON.stringify(dnsRecords, null, 2)}</pre>}
                </div>
              )}
            </div>
          )}

          {tab === "gateways" && <TenantPaymentMethodsPanel />}

          {tab === "external_db" && (
            <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
              <div className="flex items-center justify-between">
                <div className="text-sm font-bold">{isAr ? "خادم PostgreSQL الخارجي" : "External PostgreSQL Host Manager"}</div>
                <span className="font-mono text-xs font-bold text-indigo-600">{dbMode}</span>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <input value={extHost} onChange={(e) => setExtHost(e.target.value)} placeholder="pg.school.edu.ye" dir="ltr" className="rounded-lg border px-3 py-2 font-mono text-xs dark:bg-slate-950" />
                <input value={extDbName} onChange={(e) => setExtDbName(e.target.value)} placeholder="school_db" dir="ltr" className="rounded-lg border px-3 py-2 font-mono text-xs dark:bg-slate-950" />
                <input value={extUser} onChange={(e) => setExtUser(e.target.value)} placeholder="db_user" dir="ltr" className="rounded-lg border px-3 py-2 font-mono text-xs dark:bg-slate-950" />
                <input type="password" value={extPassword} onChange={(e) => setExtPassword(e.target.value)} placeholder="Password" className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950" />
              </div>
              <div className="flex flex-wrap gap-2">
                <NextActionButton
                  variant="secondary"
                  onAction={async (ikey) => {
                    setNotice(null);
                    setErrorMsg(null);
                    try {
                      await probeTenantExternalDbApi(
                        { db_host: extHost, db_port: 5432, db_name: extDbName, db_user: extUser, db_password: extPassword, db_ssl_mode: "require" },
                        ikey,
                        locale,
                      );
                      setNotice(`TLS probe passed for ${extHost}.`);
                    } catch (err: unknown) {
                      setErrorMsg(err instanceof Error ? err.message : "Probe failed.");
                    }
                  }}
                >
                  {isAr ? "اختبار TLS" : "Probe TLS"}
                </NextActionButton>
                <NextActionButton
                  onAction={async (ikey) => {
                    setNotice(null);
                    setErrorMsg(null);
                    try {
                      await configureTenantExternalDbApi(
                        { db_host: extHost, db_port: 5432, db_name: extDbName, db_user: extUser, db_password: extPassword, db_ssl_mode: "require" },
                        ikey,
                        locale,
                      );
                      setNotice("Configured External PostgreSQL host.");
                      await loadAll();
                    } catch (err: unknown) {
                      setErrorMsg(err instanceof Error ? err.message : "Configuration failed.");
                    }
                  }}
                >
                  {isAr ? "تفعيل" : "Configure"}
                </NextActionButton>
                <NextActionButton
                  variant="accent"
                  onAction={async (ikey) => {
                    setNotice(null);
                    setErrorMsg(null);
                    try {
                      await rotateTenantExternalDbApi({ db_user: extUser, db_password: extPassword }, ikey, locale);
                      setNotice("Rotated encrypted DB credentials.");
                    } catch (err: unknown) {
                      setErrorMsg(err instanceof Error ? err.message : "Credential rotation failed.");
                    }
                  }}
                >
                  {isAr ? "تدوير المفاتيح" : "Rotate Credentials"}
                </NextActionButton>
                <NextActionButton
                  variant="danger"
                  onAction={async (ikey) => {
                    setNotice(null);
                    setErrorMsg(null);
                    try {
                      await rollbackTenantExternalDbApi(ikey, locale);
                      setNotice("Rolled back to MANAGED_CLUSTER.");
                      await loadAll();
                    } catch (err: unknown) {
                      setErrorMsg(err instanceof Error ? err.message : "Rollback failed.");
                    }
                  }}
                >
                  {isAr ? "عودة للمدارة" : "Rollback Managed"}
                </NextActionButton>
              </div>
            </div>
          )}

          {tab === "backups_health" && (
            <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 dark:border-white/10">
                <div>
                  <h3 className="text-sm font-extrabold">
                    {isAr ? "سلامة النسخ الاحتياطي المشفر للمنشأة (للقراءة فقط)" : "Read-Only Tenant Encrypted Snapshot Health"}
                  </h3>
                  <p className="text-slate-500">
                    {isAr
                      ? `التشفير: ${backupHealth?.encryption || "AES-256-CBC-PBKDF2"} · الجدولة الليلية: ${backupHealth?.timer?.schedule || "02:45 UTC"} (${backupHealth?.timer?.active_state || "active"})`
                      : `Encryption: ${backupHealth?.encryption || "AES-256-CBC-PBKDF2"} · Schedule: ${backupHealth?.timer?.schedule || "02:45 UTC"} (${backupHealth?.timer?.active_state || "active"})`}
                  </p>
                </div>
              </div>

              {!backupHealth?.system_snapshots?.length && !backupHealth?.snapshots?.length ? (
                <div className="rounded-lg border border-dashed p-6 text-center text-slate-400">
                  {isAr ? "لا توجد لقطات احتياطية مسجلة بعد." : "No encrypted snapshots recorded yet."}
                </div>
              ) : (
                <div className="space-y-2">
                  {(backupHealth?.system_snapshots || []).map((s) => (
                    <div
                      key={`${s.tier}-${s.bundle_name}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-950"
                    >
                      <div>
                        <div className="font-mono font-bold">
                          {s.bundle_name} <span className="uppercase text-indigo-600">[{s.tier}]</span>
                        </div>
                        <div className="mt-0.5 text-[11px] text-slate-500">
                          {s.encryption || "AES-256"} · {s.total_size_mb ?? 0} MB · {s.schema_version || "0037+"}
                        </div>
                        {s.db_sha256 && (
                          <div className="mt-0.5 font-mono text-[10px] text-emerald-700 dark:text-emerald-400">
                            SHA-256: {s.db_sha256.slice(0, 24)}…
                          </div>
                        )}
                      </div>
                      <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-bold text-emerald-800">
                        {s.status || "OK"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
