"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";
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

  // Plan form
  const [newPlanCode, setNewPlanCode] = useState("");
  const [newPlanNameEn, setNewPlanNameEn] = useState("");
  const [newPlanNameAr, setNewPlanNameAr] = useState("");
  const [newPlanBase, setNewPlanBase] = useState(299);
  const [newPlanCycle, setNewPlanCycle] = useState<"MONTHLY" | "ANNUAL" | "TERM">("MONTHLY");

  // Coupon form
  const [newCouponCode, setNewCouponCode] = useState("");
  const [newCouponPct, setNewCouponPct] = useState(15);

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
              ["bank_slips", "Bank-Slip Approvals", "اعتماد التحويلات"],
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
              <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
                <input
                  value={newPlanCode}
                  onChange={(e) => setNewPlanCode(e.target.value.toUpperCase())}
                  placeholder="CODE"
                  className="rounded-lg border px-3 py-1.5 font-mono text-xs dark:bg-slate-950"
                />
                <input
                  value={newPlanNameEn}
                  onChange={(e) => setNewPlanNameEn(e.target.value)}
                  placeholder="Plan Name (EN)"
                  className="rounded-lg border px-3 py-1.5 text-xs dark:bg-slate-950"
                />
                <input
                  dir="rtl"
                  value={newPlanNameAr}
                  onChange={(e) => setNewPlanNameAr(e.target.value)}
                  placeholder="اسم الباقة (عربي)"
                  className="rounded-lg border px-3 py-1.5 text-xs dark:bg-slate-950"
                />
                <select
                  value={newPlanCycle}
                  onChange={(e) => setNewPlanCycle(e.target.value as "MONTHLY" | "ANNUAL" | "TERM")}
                  className="rounded-lg border px-3 py-1.5 text-xs dark:bg-slate-950"
                >
                  <option value="MONTHLY">MONTHLY</option>
                  <option value="TERM">TERM</option>
                  <option value="ANNUAL">ANNUAL</option>
                </select>
                <input
                  type="number"
                  value={newPlanBase}
                  onChange={(e) => setNewPlanBase(Number(e.target.value) || 0)}
                  className="w-28 rounded-lg border px-3 py-1.5 text-xs dark:bg-slate-950"
                />
                <NextActionButton
                  onAction={async (ikey) => {
                    setErrorMsg(null);
                    setNotice(null);
                    if (!newPlanCode.trim() || !newPlanNameEn.trim()) return;
                    try {
                      await createSuperAdminPlanApi(
                        {
                          code: newPlanCode.trim(),
                          name_en: newPlanNameEn.trim(),
                          name_ar: newPlanNameAr.trim() || newPlanNameEn.trim(),
                          billing_cycle: newPlanCycle,
                          base_price: newPlanBase,
                          allow_custom_domain: true,
                          allow_external_db: false,
                          hide_platform_branding: true,
                        },
                        ikey,
                        locale,
                      );
                      setNewPlanCode("");
                      setNewPlanNameEn("");
                      setNewPlanNameAr("");
                      setNotice(isAr ? "تم إنشاء الباقة وحفظها في قاعدة البيانات." : "Plan created and persisted.");
                      await loadAll();
                    } catch (err: unknown) {
                      setErrorMsg(err instanceof Error ? err.message : "Failed to create plan.");
                    }
                  }}
                >
                  {isAr ? "إضافة باقة" : "Create Plan"}
                </NextActionButton>
              </div>
              {plans.length === 0 ? (
                <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                  {isAr ? "لا توجد باقات مسجلة." : "No SaaS plans configured."}
                </div>
              ) : (
                <div className="grid gap-3 md:grid-cols-2">
                  {plans.map((p) => (
                    <div
                      key={p.id}
                      className="rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900/70"
                    >
                      <div className="flex justify-between font-bold">
                        <span>
                          {isAr ? p.name_ar : p.name_en} ({p.code})
                        </span>
                        <span>
                          ${Number(p.base_price).toFixed(2)} / {p.billing_cycle}
                        </span>
                      </div>
                      <div className="mt-1 text-xs text-slate-500">
                        {p.included_students} stu · {p.included_teachers} tchr · domain:{String(p.allow_custom_domain)} · extDB:{String(p.allow_external_db)} · whiteLabel:{String(p.hide_platform_branding)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "coupons" && (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900/70">
                <input
                  value={newCouponCode}
                  onChange={(e) => setNewCouponCode(e.target.value.toUpperCase())}
                  placeholder="PROMO20"
                  className="rounded-lg border px-3 py-1.5 font-mono text-xs dark:bg-slate-950"
                />
                <input
                  type="number"
                  value={newCouponPct}
                  onChange={(e) => setNewCouponPct(Number(e.target.value) || 10)}
                  className="w-24 rounded-lg border px-3 py-1.5 text-xs dark:bg-slate-950"
                />
                <NextActionButton
                  onAction={async (ikey) => {
                    setErrorMsg(null);
                    setNotice(null);
                    if (newCouponCode.trim().length < 3) return;
                    try {
                      await createSuperAdminCouponApi(
                        {
                          code: newCouponCode.trim(),
                          name_en: `${newCouponPct}% Promo`,
                          name_ar: `خصم ${newCouponPct}%`,
                          discount_type: "PERCENT",
                          discount_value: newCouponPct,
                        },
                        ikey,
                        locale,
                      );
                      setNewCouponCode("");
                      setNotice(isAr ? "تم إنشاء الكوبون في قاعدة البيانات." : "Coupon created and persisted.");
                      await loadAll();
                    } catch (err: unknown) {
                      setErrorMsg(err instanceof Error ? err.message : "Failed to create coupon.");
                    }
                  }}
                >
                  {isAr ? "إنشاء كوبون" : "Create Coupon"}
                </NextActionButton>
              </div>
              {coupons.length === 0 ? (
                <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                  {isAr ? "لا توجد كوبونات خصم مسجلة حالياً." : "No promotional coupons created yet."}
                </div>
              ) : (
                coupons.map((c) => (
                  <div
                    key={c.id}
                    className="flex items-center justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70"
                  >
                    <div className="text-xs font-bold">
                      {c.code} — {c.discount_value}
                      {c.discount_type === "PERCENT" ? "%" : ` ${c.currency_code}`}
                    </div>
                    <span className="text-xs text-emerald-700">{c.is_active ? "ACTIVE" : "PAUSED"}</span>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "gateways" && (
            <div className="space-y-3">
              {gateways.length === 0 ? (
                <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                  {isAr ? "لا توجد بوابات دفع مضافة بعد." : "No platform payment gateways configured yet."}
                </div>
              ) : (
                <div className="grid gap-3 md:grid-cols-2">
                  {gateways.map((gw) => (
                    <div
                      key={gw.id || gw.provider}
                      className="flex items-center justify-between rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70"
                    >
                      <div>
                        <div className="text-sm font-bold">{isAr ? gw.display_name_ar : gw.display_name_en}</div>
                        <div className="font-mono text-xs text-slate-500">
                          {gw.provider} · {gw.adapter_type} · {gw.is_sandbox ? "SANDBOX" : "LIVE"}
                        </div>
                      </div>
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
                    </div>
                  ))}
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
              {invoices.length === 0 ? (
                <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                  {isAr ? "لا توجد فواتير SaaS صادرة بعد." : "No SaaS invoices issued yet."}
                </div>
              ) : (
                invoices.map((inv) => (
                  <div
                    key={inv.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70"
                  >
                    <div>
                      <div className="font-mono text-xs font-bold">{inv.invoice_number}</div>
                      <div className="text-xs text-slate-600">
                        {isAr ? inv.tenant_name_ar : inv.tenant_name_en} ({inv.tenant_slug})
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
              {slips.length === 0 ? (
                <div className="rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
                  {isAr ? "لا توجد إيصالات تحويل بنكي بانتظار المراجعة." : "No SaaS bank transfer slips pending review."}
                </div>
              ) : (
                slips.map((slip) => (
                  <div
                    key={slip.payment_id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900/70"
                  >
                    <div>
                      <div className="text-sm font-bold">
                        {isAr ? slip.tenant_name_ar : slip.tenant_name_en}
                      </div>
                      <div className="text-xs text-slate-500">
                        {slip.invoice_number} · ${Number(slip.amount).toFixed(2)} {slip.currency_code} · Ref:{" "}
                        {slip.bank_reference}
                      </div>
                    </div>
                    {slip.status === "PENDING_VERIFICATION" ? (
                      <div className="flex gap-2">
                        <NextActionButton
                          onAction={async (ikey) => {
                            setErrorMsg(null);
                            setNotice(null);
                            try {
                              await verifyPlatformBankSlipApi(slip.payment_id, "VERIFIED", "Approved", ikey, locale);
                              setNotice(`Verified ${slip.bank_reference} and restored tenant.`);
                              await loadAll();
                            } catch (err: unknown) {
                              setErrorMsg(err instanceof Error ? err.message : "Failed to verify bank slip.");
                            }
                          }}
                        >
                          {isAr ? "اعتماد" : "Verify"}
                        </NextActionButton>
                        <NextActionButton
                          variant="danger"
                          onAction={async (ikey) => {
                            setErrorMsg(null);
                            setNotice(null);
                            try {
                              await verifyPlatformBankSlipApi(slip.payment_id, "REJECTED", "Mismatch", ikey, locale);
                              setNotice(`Rejected ${slip.bank_reference}.`);
                              await loadAll();
                            } catch (err: unknown) {
                              setErrorMsg(err instanceof Error ? err.message : "Failed to reject bank slip.");
                            }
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
                ))
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
