"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { clientApiFetch, sanitizeSafeRedirectUrl } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface PricingTier {
  tier_code: string;
  min_seats: number;
  max_seats: number;
  price_per_seat: number;
  discount_pct: number;
  label_en: string;
  label_ar: string;
}

interface PublicPricingPayload {
  tenant_slug: string;
  institution: {
    institution_name_en: string;
    institution_name_ar: string;
    institution_logo_url?: string | null;
    primary_color?: string;
  };
  currency_code: string;
  min_seats: number;
  max_seats: number;
  default_vat_rate_percent: number;
  tiers: PricingTier[];
  included_catalog: {
    published_courses: number;
    published_cefr_tests: number;
    stackable_programs: number;
  };
}

export default function ForTeamsPublicPage() {
  const router = useRouter();
  const { locale, isAr, toggleLocale } = useLocale();
  const dir = isAr ? "rtl" : "ltr";

  const [pricing, setPricing] = useState<PublicPricingPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [seats, setSeats] = useState(10);
  const [vatRate, setVatRate] = useState(0);

  // Organization & Manager Form
  const [orgName, setOrgName] = useState("");
  const [taxVat, setTaxVat] = useState("");
  const [billingEmail, setBillingEmail] = useState("");
  const [billingAddress, setBillingAddress] = useState("");
  const [managerName, setManagerName] = useState("");
  const [managerEmail, setManagerEmail] = useState("");
  const [managerPassword, setManagerPassword] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    clientApiFetch<PublicPricingPayload>("/api/v1/teams/public/pricing", { locale })
      .then((res) => {
        setPricing(res);
        setVatRate(res.default_vat_rate_percent || 0);
      })
      .catch((err) => {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load team licensing pricing.");
      })
      .finally(() => setLoading(false));
  }, [locale]);

  const activeTier = useMemo(() => {
    const tiers = pricing?.tiers || [
      { tier_code: "STARTER_TEAM", min_seats: 3, max_seats: 19, price_per_seat: 49, discount_pct: 0, label_en: "Starter Team", label_ar: "فريق متنامٍ" },
      { tier_code: "GROWTH_ORG", min_seats: 20, max_seats: 99, price_per_seat: 39, discount_pct: 20, label_en: "Organization", label_ar: "مؤسسات وإدارات" },
      { tier_code: "ENTERPRISE_MINISTRY", min_seats: 100, max_seats: 5000, price_per_seat: 29, discount_pct: 41, label_en: "Enterprise & Ministry", label_ar: "وزارات ومؤسسات كبرى" },
    ];
    return tiers.find((t) => seats >= t.min_seats && seats <= t.max_seats) || tiers[tiers.length - 1];
  }, [pricing, seats]);

  const subtotal = seats * activeTier.price_per_seat;
  const vatAmount = +(subtotal * (vatRate / 100)).toFixed(2);
  const totalAmount = +(subtotal + vatAmount).toFixed(2);
  const currency = pricing?.currency_code || "USD";
  const instName = isAr
    ? pricing?.institution.institution_name_ar || "المؤسسة التعليمية"
    : pricing?.institution.institution_name_en || "Institution";

  async function handleCheckout(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{ redirect_url?: string }>("/api/v1/teams/public/checkout", {
        method: "POST",
        locale,
        body: JSON.stringify({
          organization_name: orgName,
          tax_vat_number: taxVat || null,
          billing_email: billingEmail || managerEmail,
          billing_address: billingAddress || null,
          purchased_seats: seats,
          price_per_seat: activeTier.price_per_seat,
          vat_rate_percent: vatRate,
          currency_code: currency,
          lifetime_access: true,
          manager_full_name: managerName,
          manager_email: managerEmail,
          manager_password: managerPassword,
        }),
      });
      const safeNext = sanitizeSafeRedirectUrl(res.redirect_url, { allowSameDomainHttps: false });
      router.push(safeNext || "/portal?tab=my_team");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Checkout failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Header */}
      <header className="border-b border-slate-200 bg-white/95 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3.5">
          <Link href="/" className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-900 text-sm font-black text-white">
              {(pricing?.institution.institution_name_en || "E").slice(0, 1).toUpperCase()}
            </div>
            <div>
              <div className="text-sm font-extrabold text-indigo-900 dark:text-white">{instName}</div>
              <div className="text-[11px] font-semibold text-slate-500">
                {isAr ? "بوابة تدريب المؤسسات والفرق (For Teams)" : "Corporate & Ministry Training Portal (For Teams)"}
              </div>
            </div>
          </Link>

          <div className="flex items-center gap-2">
            <Link
              href="/verify"
              className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-bold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300"
            >
              ✓ {isAr ? "التحقق من الشهادات" : "Verify"}
            </Link>
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-bold dark:border-slate-700"
            >
              {isAr ? "English" : "العربية"}
            </button>
            <Link
              href="/login"
              className="rounded-xl bg-indigo-700 px-4 py-1.5 text-xs font-bold text-white hover:bg-indigo-800"
            >
              {isAr ? "دخول مديري الفرق" : "Manager Login"}
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-10">
        {/* Hero */}
        <div className="rounded-3xl bg-gradient-to-br from-indigo-950 via-slate-900 to-teal-950 p-8 text-white shadow-xl">
          <div className="inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1 text-xs font-bold text-amber-300">
            🏢 {isAr ? "تراخيص مقاعد قابلة لإعادة التعيين للوزارات والشركات" : "Transferable Seat Licensing for Organizations & Ministries"}
          </div>
          <h1 className="mt-3 text-3xl font-black leading-tight md:text-4xl">
            {isAr
              ? "درّب فريقك بالكامل واحصل على شهادات موثّقة وفاتورة ضريبية فورية"
              : "Upskill Your Entire Organization with Verifiable Credentials & Instant VAT Invoicing"}
          </h1>
          <p className="mt-2 max-w-2xl text-sm text-slate-200">
            {isAr
              ? "حساب مدير الفريق مجاني تماماً ولا يستهلك مقعداً. أدر موظفيك من لوحة (فريقي)، راقب تقدمهم ونتائج CEFR، وأعد تعيين أي مقعد عند الحاجة مع حفظ 100% من شهادات الموظفين السابقة."
              : "Your Team Manager account is 100% free and never consumes a seat. Invite employees via single form or CSV, monitor live progress and CEFR placement badges, and reassign seats anytime while preserving earned personal credentials."}
          </p>

          {pricing && (
            <div className="mt-6 grid gap-3 sm:grid-cols-3">
              <div className="rounded-2xl border border-white/15 bg-white/5 p-3.5">
                <div className="text-2xl font-black text-amber-300">{pricing.included_catalog.published_courses}</div>
                <div className="text-xs text-slate-200">{isAr ? "مقررات ذاتية التعلم مشمولة" : "Published Courses Included"}</div>
              </div>
              <div className="rounded-2xl border border-white/15 bg-white/5 p-3.5">
                <div className="text-2xl font-black text-teal-300">{pricing.included_catalog.published_cefr_tests}</div>
                <div className="text-xs text-slate-200">{isAr ? "اختبارات CEFR للغات (A1–C2)" : "CEFR Language Placement Tests"}</div>
              </div>
              <div className="rounded-2xl border border-white/15 bg-white/5 p-3.5">
                <div className="text-2xl font-black text-emerald-300">{pricing.included_catalog.stackable_programs}</div>
                <div className="text-xs text-slate-200">{isAr ? "برامج ومسارات شهادات تراكمية" : "Stackable Credential Tracks"}</div>
              </div>
            </div>
          )}
        </div>

        {/* Interactive Seat Slider + Checkout Grid */}
        <div className="mt-8 grid gap-6 lg:grid-cols-12">
          {/* Left: Interactive Seat Slider & Pricing Calculator */}
          <div className="space-y-5 lg:col-span-6">
            <div className="rounded-3xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <div className="flex items-center justify-between">
                <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
                  {isAr ? "1. اختر عدد مقاعد الفريق (3–500 مقعد)" : "1. Select Team Seat Volume (3–500 Seats)"}
                </h2>
                <span className="rounded-full bg-indigo-100 px-3 py-1 font-mono text-sm font-black text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200">
                  {seats} {isAr ? "مقاعد" : "Seats"}
                </span>
              </div>

              <div className="mt-5">
                <input
                  type="range"
                  min={3}
                  max={500}
                  value={seats}
                  onChange={(e) => setSeats(Number(e.target.value))}
                  className="h-2.5 w-full cursor-pointer accent-indigo-600"
                />
                <div className="mt-2 flex justify-between font-mono text-[11px] font-bold text-slate-400">
                  <span>3</span>
                  <span>20</span>
                  <span>100</span>
                  <span>250</span>
                  <span>500</span>
                </div>
              </div>

              {/* Volume Tiers */}
              <div className="mt-5 grid gap-2 sm:grid-cols-3">
                {(pricing?.tiers || []).map((t) => {
                  const selected = t.tier_code === activeTier.tier_code;
                  return (
                    <button
                      key={t.tier_code}
                      type="button"
                      onClick={() => setSeats(Math.max(t.min_seats, Math.min(500, seats < t.min_seats ? t.min_seats : t.min_seats)))}
                      className={`rounded-2xl border p-3 text-start transition ${
                        selected
                          ? "border-indigo-600 bg-indigo-50 dark:border-indigo-500 dark:bg-indigo-950/40"
                          : "border-slate-200 bg-slate-50/50 dark:border-slate-800 dark:bg-slate-800/30"
                      }`}
                    >
                      <div className="text-[11px] font-extrabold text-slate-800 dark:text-slate-200">
                        {isAr ? t.label_ar : t.label_en}
                      </div>
                      <div className="mt-1 font-mono text-lg font-black text-indigo-700 dark:text-indigo-300">
                        {t.price_per_seat} {currency}
                      </div>
                      <div className="text-[10px] font-semibold text-emerald-700 dark:text-emerald-400">
                        {t.discount_pct > 0
                          ? isAr
                            ? `خصم كميات ${t.discount_pct}%`
                            : `Save ${t.discount_pct}%`
                          : isAr
                            ? "سعر قياسي للمقعد"
                            : "Standard per seat"}
                      </div>
                    </button>
                  );
                })}
              </div>

              {/* Live Price Breakdown */}
              <div className="mt-5 space-y-2 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-xs dark:border-slate-800 dark:bg-slate-800/40">
                <div className="flex justify-between">
                  <span className="text-slate-600 dark:text-slate-300">
                    {seats} × {activeTier.price_per_seat.toFixed(2)} {currency}
                  </span>
                  <span className="font-mono font-bold">
                    {subtotal.toFixed(2)} {currency}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-600 dark:text-slate-300">
                    {isAr ? "حساب مدير الفريق (لوحة فريقي)" : "Team Manager Seat (My Team Workspace)"}
                  </span>
                  <span className="font-bold text-emerald-700 dark:text-emerald-400">
                    {isAr ? "مجاني (0 مقعد)" : "FREE (0 seats)"}
                  </span>
                </div>
                {vatAmount > 0 && (
                  <div className="flex justify-between">
                    <span className="text-slate-600 dark:text-slate-300">VAT ({vatRate}%)</span>
                    <span className="font-mono font-bold">
                      {vatAmount.toFixed(2)} {currency}
                    </span>
                  </div>
                )}
                <div className="flex justify-between border-t border-slate-200 pt-2 text-base font-black text-indigo-900 dark:border-slate-700 dark:text-white">
                  <span>{isAr ? "الإجمالي (وصول دائم مدى الحياة)" : "Total (Lifetime Access)"}</span>
                  <span className="font-mono">
                    {totalAmount.toFixed(2)} {currency}
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* Right: Organization & Tax/VAT Checkout Form */}
          <div className="lg:col-span-6">
            <form
              onSubmit={handleCheckout}
              className="space-y-4 rounded-3xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900"
            >
              <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
                {isAr ? "2. بيانات المؤسسة والفاتورة الضريبية وحساب المدير" : "2. Organization, Tax/VAT & Team Manager Checkout"}
              </h2>

              {errorMsg && (
                <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-bold text-rose-700 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
                  {errorMsg}
                </div>
              )}

              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "اسم المؤسسة / الوزارة / الشركة *" : "Organization / Ministry Name *"}
                  </label>
                  <input
                    required
                    value={orgName}
                    onChange={(e) => setOrgName(e.target.value)}
                    placeholder={isAr ? "مثال: مؤسسة الاتصالات الوطنية" : "e.g. National Telecom Corp"}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "الرقم الضريبي (Tax / VAT ID)" : "Tax / VAT Number"}
                  </label>
                  <input
                    value={taxVat}
                    onChange={(e) => setTaxVat(e.target.value)}
                    placeholder="YE-VAT-900241"
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "بريد الفوترة *" : "Billing Email *"}
                  </label>
                  <input
                    type="email"
                    required
                    value={billingEmail}
                    onChange={(e) => setBillingEmail(e.target.value)}
                    placeholder="finance@company.org"
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "عنوان الفوترة" : "Billing Address"}
                  </label>
                  <input
                    value={billingAddress}
                    onChange={(e) => setBillingAddress(e.target.value)}
                    placeholder={isAr ? "صنعاء / عدن — اليمن" : "Sana'a / Aden, Yemen"}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
              </div>

              <div className="border-t border-slate-200 pt-3 dark:border-slate-800">
                <div className="mb-2 text-xs font-extrabold text-indigo-800 dark:text-indigo-300">
                  {isAr ? "حساب مدير الفريق (لا يستهلك مقعداً)" : "Team Manager Account (Consumes 0 Seats)"}
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "اسم مدير الفريق *" : "Manager Full Name *"}
                    </label>
                    <input
                      required
                      value={managerName}
                      onChange={(e) => setManagerName(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                      {isAr ? "البريد الإلكتروني للمدير *" : "Manager Email *"}
                    </label>
                    <input
                      type="email"
                      required
                      value={managerEmail}
                      onChange={(e) => setManagerEmail(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                    />
                  </div>
                </div>
                <div className="mt-3">
                  <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300">
                    {isAr ? "كلمة المرور (8 أحرف فأكثر) *" : "Password (8+ characters) *"}
                  </label>
                  <input
                    type="password"
                    required
                    minLength={8}
                    value={managerPassword}
                    onChange={(e) => setManagerPassword(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={submitting || loading}
                className="w-full rounded-2xl bg-indigo-700 px-5 py-3 text-sm font-extrabold text-white shadow-md transition hover:bg-indigo-800 disabled:opacity-60"
              >
                {submitting
                  ? isAr
                    ? "جاري تفعيل المقاعد وإصدار الفاتورة..."
                    : "Provisioning Seats & Issuing Invoice..."
                  : isAr
                    ? `شراء ${seats} مقاعد (${totalAmount.toFixed(2)} ${currency}) والانتقال إلى فريقي`
                    : `Purchase ${seats} Seats (${totalAmount.toFixed(2)} ${currency}) & Open My Team`}
              </button>
            </form>
          </div>
        </div>
      </main>
    </div>
  );
}
