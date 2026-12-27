"use client";

import React, { useState } from "react";
import { useLocale } from "@/lib/i18n";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import {
  NEXT_SEED_SAAS_PLANS,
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

const SEED_COUPONS: NextSaasCoupon[] = [
  {
    id: "cpn-1",
    code: "LAUNCH20",
    name_en: "20% Academic Launch Promo",
    name_ar: "خصم إطلاق العام الدراسي 20%",
    discount_type: "PERCENT",
    discount_value: 20,
    currency_code: "USD",
    max_redemptions: 100,
    redemptions_count: 14,
    valid_until: "2027-09-01",
    is_active: true,
  },
];

const SEED_GATEWAYS: NextPaymentGateway[] = [
  {
    id: "pg-stripe",
    provider: "STRIPE",
    adapter_type: "STRIPE",
    display_name_en: "Stripe Global Cards",
    display_name_ar: "سترايب للبطاقات العالمية",
    is_enabled: true,
    is_sandbox: true,
    supported_currencies: ["USD", "SAR"],
    public_config_json: { publishable_key_hint: "pk_test_****9102" },
    has_credentials: true,
  },
  {
    id: "pg-jawali",
    provider: "JAWALI",
    adapter_type: "MOBILE_WALLET",
    display_name_en: "Jawali Mobile Wallet",
    display_name_ar: "محفظة جوالي الإلكترونية",
    is_enabled: true,
    is_sandbox: true,
    supported_currencies: ["YER", "SAR"],
    public_config_json: { merchant_code: "SEC-JWL-001" },
    has_credentials: true,
  },
  {
    id: "pg-bank",
    provider: "BANK_TRANSFER",
    adapter_type: "BANK_TRANSFER",
    display_name_en: "Bank Wire / Al-Kuraimi Slip",
    display_name_ar: "تحويل بنكي / إشعار الكريمي",
    is_enabled: true,
    is_sandbox: false,
    supported_currencies: ["USD", "SAR", "YER"],
    public_config_json: { iban: "YE18KURI0000123456789012" },
    has_credentials: true,
  },
];

const SEED_SUBSCRIPTIONS: NextTenantSubscription[] = [
  {
    id: "sub-1",
    tenant_id: "t-future-academy",
    tenant_slug: "future-academy-ye",
    tenant_name_en: "Future Model Academy",
    tenant_name_ar: "أكاديمية المستقبل النموذجية",
    sector: "PRIVATE",
    plan_code: "ENTERPRISE",
    status: "ACTIVE",
    auto_renew: true,
    current_period_start: "2026-09-01",
    current_period_end: "2027-09-01",
    grace_ends_at: null,
    active_students: 1840,
    active_teachers: 142,
    storage_used_mb: 34200,
    ai_tokens_used: 4820000,
    coupon_code: null,
  },
  {
    id: "sub-2",
    tenant_id: "t-alnoor",
    tenant_slug: "alnoor-academy",
    tenant_name_en: "Al-Noor International Academy",
    tenant_name_ar: "أكاديمية النور الدولية",
    sector: "PRIVATE",
    plan_code: "GROWTH",
    status: "PAST_DUE",
    auto_renew: true,
    current_period_start: "2026-11-27",
    current_period_end: "2026-12-27",
    grace_ends_at: "2027-01-03",
    active_students: 1085,
    active_teachers: 94,
    storage_used_mb: 19400,
    ai_tokens_used: 1620000,
    coupon_code: "LAUNCH20",
  },
];

const SEED_SLIPS: NextBankSlipApproval[] = [
  {
    payment_id: "pay-slip-9001",
    invoice_id: "inv-saas-2026-1202",
    invoice_number: "SEC-INV-202612-B72D1E",
    tenant_slug: "alnoor-academy",
    tenant_name_en: "Al-Noor International Academy",
    tenant_name_ar: "أكاديمية النور الدولية",
    amount: 268.18,
    currency_code: "USD",
    bank_reference: "KUR-SAAS-882419",
    slip_filename: "kuraimi_wire_alnoor_dec2026.pdf",
    submitted_at: "2026-12-26",
    status: "PENDING_VERIFICATION",
  },
];

export default function SuperAdminCommercialConsole() {
  const { locale, isAr } = useLocale();
  const [tab, setTab] = useState<"analytics" | "plans" | "coupons" | "gateways" | "subscriptions" | "bank_slips">("analytics");
  const [plans, setPlans] = useState<NextSaasPlan[]>(NEXT_SEED_SAAS_PLANS);
  const [coupons, setCoupons] = useState<NextSaasCoupon[]>(SEED_COUPONS);
  const [gateways, setGateways] = useState<NextPaymentGateway[]>(SEED_GATEWAYS);
  const [subscriptions, setSubscriptions] = useState<NextTenantSubscription[]>(SEED_SUBSCRIPTIONS);
  const [slips, setSlips] = useState<NextBankSlipApproval[]>(SEED_SLIPS);
  const [notice, setNotice] = useState<string | null>(null);

  const [newPlanCode, setNewPlanCode] = useState("");
  const [newPlanNameEn, setNewPlanNameEn] = useState("");
  const [newPlanBase, setNewPlanBase] = useState(299);
  const [newCouponCode, setNewCouponCode] = useState("");
  const [newCouponPct, setNewCouponPct] = useState(15);

  const mrr = subscriptions.reduce((acc, s) => {
    const p = plans.find((x) => x.code === s.plan_code);
    if (!p) return acc;
    const divisor = p.billing_cycle === "ANNUAL" ? 12 : p.billing_cycle === "TERM" ? 4 : 1;
    return acc + p.base_price / divisor;
  }, 0);
  const totalStudents = subscriptions.reduce((acc, s) => acc + s.active_students, 0);
  const totalTeachers = subscriptions.reduce((acc, s) => acc + s.active_teachers, 0);

  return (
    <div className="space-y-6">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
          {notice}
        </div>
      )}

      <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900/70">
        {(
          [
            ["analytics", "MRR / ARR & Seats", "التحليلات والمقاعد"],
            ["plans", "SaaS Plans", "الباقات"],
            ["coupons", "Coupons", "الكوبونات"],
            ["gateways", "Platform Gateways", "بوابات الدفع"],
            ["subscriptions", "Tenant Overrides", "اشتراكات المدارس"],
            ["bank_slips", "Bank-Slip Approvals", "اعتماد التحويلات"],
          ] as const
        ).map(([id, en, ar]) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`rounded-lg px-3.5 py-2 text-xs font-bold ${
              tab === id ? "bg-indigo-600 text-white" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300"
            }`}
          >
            {isAr ? ar : en}
          </button>
        ))}
      </div>

      {tab === "analytics" && (
        <div className="grid gap-4 sm:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
            <div className="text-xs text-slate-500">MRR</div>
            <div className="mt-1 text-2xl font-extrabold">${mrr.toFixed(2)}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
            <div className="text-xs text-slate-500">ARR</div>
            <div className="mt-1 text-2xl font-extrabold">${(mrr * 12).toFixed(2)}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
            <div className="text-xs text-slate-500">{isAr ? "مقاعد الطلاب" : "Active Students"}</div>
            <div className="mt-1 text-2xl font-extrabold">{totalStudents.toLocaleString()}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
            <div className="text-xs text-slate-500">{isAr ? "مقاعد المعلمين" : "Active Teachers"}</div>
            <div className="mt-1 text-2xl font-extrabold">{totalTeachers.toLocaleString()}</div>
          </div>
        </div>
      )}

      {tab === "plans" && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
            <input value={newPlanCode} onChange={(e) => setNewPlanCode(e.target.value.toUpperCase())} placeholder="CODE" className="rounded-lg border px-3 py-1.5 font-mono text-xs dark:bg-slate-950" />
            <input value={newPlanNameEn} onChange={(e) => setNewPlanNameEn(e.target.value)} placeholder="Plan Name" className="rounded-lg border px-3 py-1.5 text-xs dark:bg-slate-950" />
            <input type="number" value={newPlanBase} onChange={(e) => setNewPlanBase(Number(e.target.value) || 0)} className="w-28 rounded-lg border px-3 py-1.5 text-xs dark:bg-slate-950" />
            <NextActionButton
              onAction={async (ikey) => {
                if (!newPlanCode.trim() || !newPlanNameEn.trim()) return;
                const payload = {
                  code: newPlanCode.trim(),
                  name_en: newPlanNameEn.trim(),
                  name_ar: newPlanNameEn.trim(),
                  base_price: newPlanBase,
                  allow_custom_domain: true,
                  allow_external_db: false,
                  hide_platform_branding: true,
                };
                try {
                  await createSuperAdminPlanApi(payload, ikey, locale);
                } catch {
                  // preview fallback
                }
                setPlans((prev) => [
                  {
                    ...NEXT_SEED_SAAS_PLANS[1],
                    id: `plan-${Date.now()}`,
                    code: newPlanCode.trim(),
                    name_en: newPlanNameEn.trim(),
                    name_ar: newPlanNameEn.trim(),
                    base_price: newPlanBase,
                  },
                  ...prev,
                ]);
                setNewPlanCode("");
                setNewPlanNameEn("");
                setNotice(`Created plan ${payload.code}.`);
              }}
            >
              {isAr ? "إضافة باقة" : "Create Plan"}
            </NextActionButton>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {plans.map((p) => (
              <div key={p.id} className="rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
                <div className="flex justify-between font-bold">
                  <span>{isAr ? p.name_ar : p.name_en} ({p.code})</span>
                  <span>${p.base_price}</span>
                </div>
                <div className="mt-1 text-xs text-slate-500">
                  {p.included_students} stu · {p.included_teachers} tchr · domain:{String(p.allow_custom_domain)} · extDB:{String(p.allow_external_db)} · whiteLabel:{String(p.hide_platform_branding)}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "coupons" && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
            <input value={newCouponCode} onChange={(e) => setNewCouponCode(e.target.value.toUpperCase())} placeholder="PROMO20" className="rounded-lg border px-3 py-1.5 font-mono text-xs dark:bg-slate-950" />
            <input type="number" value={newCouponPct} onChange={(e) => setNewCouponPct(Number(e.target.value) || 10)} className="w-24 rounded-lg border px-3 py-1.5 text-xs dark:bg-slate-950" />
            <NextActionButton
              onAction={async (ikey) => {
                if (newCouponCode.trim().length < 3) return;
                try {
                  await createSuperAdminCouponApi(
                    { code: newCouponCode.trim(), discount_type: "PERCENT", discount_value: newCouponPct },
                    ikey,
                    locale,
                  );
                } catch {
                  // fallback
                }
                setCoupons((prev) => [
                  {
                    id: `cpn-${Date.now()}`,
                    code: newCouponCode.trim(),
                    name_en: `${newCouponPct}% Off`,
                    name_ar: `خصم ${newCouponPct}%`,
                    discount_type: "PERCENT",
                    discount_value: newCouponPct,
                    currency_code: "USD",
                    max_redemptions: 100,
                    redemptions_count: 0,
                    valid_until: "2027-12-31",
                    is_active: true,
                  },
                  ...prev,
                ]);
                setNewCouponCode("");
                setNotice("Coupon created.");
              }}
            >
              {isAr ? "إنشاء كوبون" : "Create Coupon"}
            </NextActionButton>
          </div>
          {coupons.map((c) => (
            <div key={c.id} className="flex items-center justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
              <div className="text-xs font-bold">{c.code} — {c.discount_value}{c.discount_type === "PERCENT" ? "%" : " USD"}</div>
              <span className="text-xs text-emerald-700">{c.is_active ? "ACTIVE" : "PAUSED"}</span>
            </div>
          ))}
        </div>
      )}

      {tab === "gateways" && (
        <div className="grid gap-3 md:grid-cols-2">
          {gateways.map((gw) => (
            <div key={gw.id} className="flex items-center justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
              <div>
                <div className="text-sm font-bold">{isAr ? gw.display_name_ar : gw.display_name_en}</div>
                <div className="font-mono text-xs text-slate-500">{gw.provider} · {gw.adapter_type}</div>
              </div>
              <NextActionButton
                variant={gw.is_enabled ? "secondary" : "primary"}
                onAction={async (ikey) => {
                  const next = !gw.is_enabled;
                  try {
                    await upsertPlatformPaymentGatewayApi({ ...gw, is_enabled: next }, ikey, locale);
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

      {tab === "subscriptions" && (
        <div className="space-y-3">
          {subscriptions.map((sub) => (
            <div key={sub.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
              <div>
                <div className="text-sm font-bold">{isAr ? sub.tenant_name_ar : sub.tenant_name_en}</div>
                <div className="text-xs text-slate-500">{sub.plan_code} · {sub.status}</div>
              </div>
              <div className="flex items-center gap-2">
                <select
                  value={sub.status}
                  onChange={(e) => {
                    const st = e.target.value as NextSubscriptionStatus;
                    setSubscriptions((prev) => prev.map((x) => (x.id === sub.id ? { ...x, status: st } : x)));
                  }}
                  className="rounded-lg border px-2 py-1 text-xs dark:bg-slate-950"
                >
                  {(["TRIALING", "ACTIVE", "PAST_DUE", "READ_ONLY_GRACE", "SUSPENDED"] as const).map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
                <NextActionButton
                  variant="secondary"
                  onAction={async (ikey) => {
                    try {
                      await assignTenantSubscriptionApi(
                        sub.tenant_id,
                        { plan_code: sub.plan_code, status: sub.status, issue_invoice: false },
                        ikey,
                        locale,
                      );
                    } catch {
                      // fallback
                    }
                    setNotice(`Saved override for ${sub.tenant_slug}.`);
                  }}
                >
                  {isAr ? "حفظ" : "Save"}
                </NextActionButton>
              </div>
            </div>
          ))}
        </div>
      )}

      {tab === "bank_slips" && (
        <div className="space-y-3">
          {slips.map((slip) => (
            <div key={slip.payment_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
              <div>
                <div className="text-sm font-bold">{isAr ? slip.tenant_name_ar : slip.tenant_name_en}</div>
                <div className="text-xs text-slate-500">
                  {slip.invoice_number} · ${slip.amount.toFixed(2)} · Ref: {slip.bank_reference}
                </div>
              </div>
              {slip.status === "PENDING_VERIFICATION" ? (
                <div className="flex gap-2">
                  <NextActionButton
                    onAction={async (ikey) => {
                      try {
                        await verifyPlatformBankSlipApi(slip.payment_id, "VERIFIED", "Approved", ikey, locale);
                      } catch {
                        // fallback
                      }
                      setSlips((prev) => prev.map((x) => (x.payment_id === slip.payment_id ? { ...x, status: "VERIFIED" } : x)));
                      setNotice(`Verified ${slip.bank_reference} and restored tenant.`);
                    }}
                  >
                    {isAr ? "اعتماد" : "Verify"}
                  </NextActionButton>
                  <NextActionButton
                    variant="danger"
                    onAction={async (ikey) => {
                      try {
                        await verifyPlatformBankSlipApi(slip.payment_id, "REJECTED", "Mismatch", ikey, locale);
                      } catch {
                        // fallback
                      }
                      setSlips((prev) => prev.map((x) => (x.payment_id === slip.payment_id ? { ...x, status: "REJECTED" } : x)));
                    }}
                  >
                    {isAr ? "رفض" : "Reject"}
                  </NextActionButton>
                </div>
              ) : (
                <span className="rounded-full bg-emerald-100 px-3 py-1 text-xs font-bold text-emerald-800">
                  {slip.status}
                </span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
