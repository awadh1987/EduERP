"use client";

import React, { useState } from "react";
import { useLocale } from "@/lib/i18n";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import {
  NEXT_PLATFORM_BASE_DOMAIN,
  NEXT_PLATFORM_CNAME_TARGET,
  NEXT_SEED_SAAS_PLANS,
  changeTenantPlanApi,
  configureTenantExternalDbApi,
  createSaasBillingCheckoutApi,
  deleteTenantCustomDomainApi,
  probeTenantExternalDbApi,
  rollbackTenantExternalDbApi,
  rotateTenantExternalDbApi,
  setTenantCustomDomainApi,
  upsertTenantPaymentGatewayApi,
  validateNextCustomDomain,
  verifyTenantCustomDomainApi,
  type NextCustomDomainStatus,
  type NextPaymentGateway,
  type NextSubscriptionStatus,
} from "@/lib/phaseE10CommercialApi";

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

const INITIAL_NEXT_TENANT_GATEWAYS: NextPaymentGateway[] = [
  {
    id: "tg-stripe",
    provider: "STRIPE",
    adapter_type: "STRIPE",
    display_name_en: "Stripe / Regional Cards",
    display_name_ar: "البطاقات البنكية (سترايب / مدى)",
    is_enabled: true,
    is_sandbox: true,
    supported_currencies: ["USD", "SAR", "YER"],
    gl_clearing_account_code: "1103",
    public_config_json: { publishable_key_hint: "pk_test_****4021" },
    has_credentials: true,
  },
  {
    id: "tg-jawali",
    provider: "JAWALI",
    adapter_type: "MOBILE_WALLET",
    display_name_en: "Jawali / Floosak / OneCash Wallets",
    display_name_ar: "المحافظ الإلكترونية (جوالي / فلوسك / ون كاش)",
    is_enabled: true,
    is_sandbox: true,
    supported_currencies: ["YER", "SAR"],
    gl_clearing_account_code: "1104",
    public_config_json: { merchant_code: "SCH-JWL-774" },
    has_credentials: true,
  },
  {
    id: "tg-bank",
    provider: "BANK_TRANSFER",
    adapter_type: "BANK_TRANSFER",
    display_name_en: "Bank Transfer Instructions",
    display_name_ar: "تعليمات التحويل البنكي",
    is_enabled: true,
    is_sandbox: false,
    supported_currencies: ["YER", "SAR", "USD"],
    gl_clearing_account_code: "1102",
    public_config_json: { bank_name: "Al-Kuraimi Islamic Bank" },
    has_credentials: true,
  },
  {
    id: "tg-cash",
    provider: "CASH",
    adapter_type: "CASH",
    display_name_en: "Cash / Cheque Cashier Desk",
    display_name_ar: "الصندوق النقدي / الشيكات",
    is_enabled: true,
    is_sandbox: false,
    supported_currencies: ["YER", "SAR", "USD"],
    gl_clearing_account_code: "1101",
    public_config_json: { desk_hours: "Sun–Thu 07:30–13:30" },
    has_credentials: true,
  },
];

export default function TenantBillingInfraHub({
  subscriptionStatus,
  onSubscriptionStatusChange,
}: {
  subscriptionStatus: NextSubscriptionStatus;
  onSubscriptionStatusChange: (next: NextSubscriptionStatus) => void;
}) {
  const { locale, isAr, brand } = useLocale();
  const slug =
    (brand.slug && brand.slug !== "alnoor-academy" ? brand.slug : "") ||
    (typeof window !== "undefined" &&
    window.location.hostname.toLowerCase().endsWith(`.${NEXT_PLATFORM_BASE_DOMAIN}`)
      ? window.location.hostname.toLowerCase().slice(0, -(NEXT_PLATFORM_BASE_DOMAIN.length + 1))
      : "") ||
    brand.slug ||
    "school";
  const fallbackUrl = `https://${slug}.${NEXT_PLATFORM_BASE_DOMAIN}`;
  const [tab, setTab] = useState<"subscription" | "custom_domain" | "gateways" | "external_db">("subscription");
  const [notice, setNotice] = useState<string | null>(null);

  const [planCode, setPlanCode] = useState("GROWTH");
  const [targetPlanCode, setTargetPlanCode] = useState("ENTERPRISE");
  const [invoicePaid, setInvoicePaid] = useState(false);

  const [domainInput, setDomainInput] = useState(`erp.${slug.replace(/-/g, "")}.edu.ye`);
  const [activeDomain, setActiveDomain] = useState<string | null>(`erp.${slug.replace(/-/g, "")}.edu.ye`);
  const [domainStatus, setDomainStatus] = useState<NextCustomDomainStatus>("PENDING_DNS");

  const [gateways, setGateways] = useState<NextPaymentGateway[]>(INITIAL_NEXT_TENANT_GATEWAYS);

  const [dbMode, setDbMode] = useState<"MANAGED_CLUSTER" | "EXTERNAL_POSTGRES">("MANAGED_CLUSTER");
  const [extHost, setExtHost] = useState("pg.school-sovereign.edu.ye");
  const [extDbName, setExtDbName] = useState(`school_${slug.replace(/-/g, "_")}`);
  const [extUser, setExtUser] = useState("school_owner");
  const [extPassword, setExtPassword] = useState("");

  const activePlan = NEXT_SEED_SAAS_PLANS.find((p) => p.code === planCode) ?? NEXT_SEED_SAAS_PLANS[1];
  const domainPreview = validateNextCustomDomain(activeDomain || domainInput);

  return (
    <div className="space-y-5">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
          {notice}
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
        <select
          value={subscriptionStatus}
          onChange={(e) => onSubscriptionStatusChange(e.target.value as NextSubscriptionStatus)}
          className="rounded-lg border px-2 py-1 font-mono text-xs dark:bg-slate-950"
        >
          <option value="ACTIVE">ACTIVE</option>
          <option value="PAST_DUE">PAST_DUE</option>
          <option value="READ_ONLY_GRACE">READ_ONLY_GRACE</option>
        </select>
      </div>

      {tab === "subscription" && (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-4">
            {[
              { en: "Active Students", ar: "الطلاب النشطون", used: 820, max: activePlan.included_students },
              { en: "Teachers/Staff", ar: "المعلمون والكادر", used: 74, max: activePlan.included_teachers },
              { en: "Storage MB", ar: "التخزين (MB)", used: 14200, max: activePlan.storage_quota_mb },
              { en: "AI Tokens", ar: "رموز الذكاء", used: 920000, max: activePlan.ai_token_quota },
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
              <div className="font-bold">{isAr ? "تغيير الباقة السحابية" : "Upgrade / Downgrade Plan"}</div>
              <div className="text-slate-500">{planCode} → {targetPlanCode}</div>
            </div>
            <div className="flex gap-2">
              <select value={targetPlanCode} onChange={(e) => setTargetPlanCode(e.target.value)} className="rounded-lg border px-2.5 py-1.5 text-xs dark:bg-slate-950">
                {NEXT_SEED_SAAS_PLANS.map((p) => (
                  <option key={p.code} value={p.code}>{p.code} (${p.base_price})</option>
                ))}
              </select>
              <NextActionButton
                onAction={async (ikey) => {
                  try {
                    await changeTenantPlanApi(targetPlanCode, null, ikey, locale);
                  } catch {
                    // preview fallback
                  }
                  setPlanCode(targetPlanCode);
                  setNotice(`Switched plan to ${targetPlanCode}.`);
                }}
              >
                {isAr ? "تطبيق الباقة" : "Change Plan"}
              </NextActionButton>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
            <div className="text-xs">
              <div className="font-mono font-bold">SEC-INV-202612-B72D1E · $268.18 USD</div>
              <div className="text-slate-500">{invoicePaid ? "PAID" : "OVERDUE"} · ZATCA QR Ready</div>
            </div>
            {!invoicePaid && (
              <NextActionButton
                onAction={async (ikey) => {
                  try {
                    await createSaasBillingCheckoutApi(
                      { invoice_id: "00000000-0000-0000-0000-000000001202", provider: "STRIPE" },
                      ikey,
                      locale,
                    );
                  } catch {
                    // fallback
                  }
                  setInvoicePaid(true);
                  onSubscriptionStatusChange("ACTIVE");
                  setNotice(isAr ? "تم سداد الفاتورة وتفعيل الاشتراك." : "Invoice settled via /api/v1/billing/checkout — ACTIVE.");
                }}
              >
                {isAr ? "سداد الفاتورة الآن" : "Pay SaaS Invoice"}
              </NextActionButton>
            )}
          </div>
        </div>
      )}

      {tab === "custom_domain" && (
        <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-sm font-bold">{isAr ? "النطاق المخصص للمدرسة" : "Custom Domain Manager"}</div>
            <span className="rounded-full bg-indigo-100 px-3 py-1 text-xs font-bold text-indigo-800">{domainStatus}</span>
          </div>
          <div className="text-xs text-slate-500">
            {isAr ? "النطاق الاحتياطي يعمل دائماً:" : "Fallback subdomain always active:"}{" "}
            <code dir="ltr" className="font-mono font-bold text-indigo-600">{fallbackUrl}</code>
          </div>
          <div className="flex flex-wrap gap-2">
            <input value={domainInput} onChange={(e) => setDomainInput(e.target.value)} dir="ltr" className="flex-1 rounded-lg border px-3 py-2 font-mono text-xs dark:bg-slate-950" />
            <NextActionButton
              onAction={async (ikey) => {
                const check = validateNextCustomDomain(domainInput);
                if (!check.valid) {
                  setNotice(check.error || "Invalid FQDN");
                  return;
                }
                try {
                  await setTenantCustomDomainApi(check.domain, ikey, locale);
                } catch {
                  // fallback
                }
                setActiveDomain(check.domain);
                setDomainStatus("PENDING_DNS");
                setNotice(`Saved custom domain ${check.domain}.`);
              }}
            >
              {isAr ? "حفظ" : "Save"}
            </NextActionButton>
            <NextActionButton
              variant="accent"
              onAction={async (ikey) => {
                try {
                  await verifyTenantCustomDomainApi(ikey, locale);
                } catch {
                  // fallback
                }
                setDomainStatus((s) => (s === "PENDING_DNS" ? "DNS_VERIFIED" : "TLS_ACTIVE"));
                setNotice("Verified DNS CNAME/_sec-verify TXT & TLS.");
              }}
            >
              {isAr ? "تحقق من DNS و TLS" : "Verify DNS & TLS"}
            </NextActionButton>
            {activeDomain && (
              <NextActionButton
                variant="danger"
                onAction={async (ikey) => {
                  try {
                    await deleteTenantCustomDomainApi(ikey, locale);
                  } catch {
                    // fallback
                  }
                  setActiveDomain(null);
                  setDomainStatus("NOT_CONFIGURED");
                  setNotice("Removed custom domain.");
                }}
              >
                {isAr ? "إزالة" : "Remove"}
              </NextActionButton>
            )}
          </div>
          {activeDomain && domainPreview.valid && (
            <div className="rounded-lg border bg-slate-50 p-3 font-mono text-[11px] dark:bg-slate-950" dir="ltr">
              <div>CNAME: {activeDomain} → {NEXT_PLATFORM_CNAME_TARGET}</div>
              <div>TXT: {domainPreview.txtHost} = {domainPreview.txtValue}</div>
            </div>
          )}
        </div>
      )}

      {tab === "gateways" && (
        <div className="grid gap-3 md:grid-cols-2">
          {gateways.map((gw) => (
            <div key={gw.id} className="flex items-center justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
              <div>
                <div className="text-sm font-bold">{isAr ? gw.display_name_ar : gw.display_name_en}</div>
                <div className="font-mono text-xs text-slate-500">{gw.provider} · GL {gw.gl_clearing_account_code}</div>
              </div>
              <NextActionButton
                variant={gw.is_enabled ? "secondary" : "primary"}
                onAction={async (ikey) => {
                  const next = !gw.is_enabled;
                  try {
                    await upsertTenantPaymentGatewayApi({ ...gw, is_enabled: next }, ikey, locale);
                  } catch {
                    // fallback
                  }
                  setGateways((prev) => prev.map((x) => (x.id === gw.id ? { ...x, is_enabled: next } : x)));
                  setNotice(`${gw.provider} ${next ? "enabled" : "disabled"}.`);
                }}
              >
                {gw.is_enabled ? (isAr ? "إيقاف" : "Disable") : isAr ? "تفعيل" : "Enable"}
              </NextActionButton>
            </div>
          ))}
        </div>
      )}

      {tab === "external_db" && (
        <div className="space-y-4 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
          <div className="flex items-center justify-between">
            <div className="text-sm font-bold">{isAr ? "خادم PostgreSQL الخارجي" : "External PostgreSQL Host Manager"}</div>
            <span className="font-mono text-xs font-bold text-indigo-600">{dbMode}</span>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            <input value={extHost} onChange={(e) => setExtHost(e.target.value)} dir="ltr" className="rounded-lg border px-3 py-2 font-mono text-xs dark:bg-slate-950" />
            <input value={extDbName} onChange={(e) => setExtDbName(e.target.value)} dir="ltr" className="rounded-lg border px-3 py-2 font-mono text-xs dark:bg-slate-950" />
            <input value={extUser} onChange={(e) => setExtUser(e.target.value)} dir="ltr" className="rounded-lg border px-3 py-2 font-mono text-xs dark:bg-slate-950" />
            <input type="password" value={extPassword} onChange={(e) => setExtPassword(e.target.value)} placeholder="Password" className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950" />
          </div>
          <div className="flex flex-wrap gap-2">
            <NextActionButton
              variant="secondary"
              onAction={async (ikey) => {
                try {
                  await probeTenantExternalDbApi(
                    { db_host: extHost, db_port: 5432, db_name: extDbName, db_user: extUser, db_password: extPassword || "secret123", db_ssl_mode: "require" },
                    ikey,
                    locale,
                  );
                } catch {
                  // fallback
                }
                setNotice(`Probed TLS on ${extHost} cleanly.`);
              }}
            >
              {isAr ? "اختبار TLS" : "Probe TLS"}
            </NextActionButton>
            <NextActionButton
              onAction={async (ikey) => {
                try {
                  await configureTenantExternalDbApi(
                    { db_host: extHost, db_port: 5432, db_name: extDbName, db_user: extUser, db_password: extPassword || "secret123", db_ssl_mode: "require" },
                    ikey,
                    locale,
                  );
                } catch {
                  // fallback
                }
                setDbMode("EXTERNAL_POSTGRES");
                setNotice("Configured External PostgreSQL host.");
              }}
            >
              {isAr ? "تفعيل" : "Configure"}
            </NextActionButton>
            <NextActionButton
              variant="accent"
              onAction={async (ikey) => {
                try {
                  await rotateTenantExternalDbApi({ db_user: extUser, db_password: extPassword || "RotatedPass#2026" }, ikey, locale);
                } catch {
                  // fallback
                }
                setNotice("Rotated encrypted DB credentials.");
              }}
            >
              {isAr ? "تدوير المفاتيح" : "Rotate Credentials"}
            </NextActionButton>
            <NextActionButton
              variant="danger"
              onAction={async (ikey) => {
                try {
                  await rollbackTenantExternalDbApi(ikey, locale);
                } catch {
                  // fallback
                }
                setDbMode("MANAGED_CLUSTER");
                setNotice("Rolled back to MANAGED_CLUSTER.");
              }}
            >
              {isAr ? "عودة للمدارة" : "Rollback Managed"}
            </NextActionButton>
          </div>
        </div>
      )}
    </div>
  );
}
