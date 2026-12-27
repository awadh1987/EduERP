"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  NextActionButton,
  NextThemeSwitcher,
  useNextThemeEngine,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";
import {
  NEXT_PLATFORM_BASE_DOMAIN,
  checkSchoolSlugApi,
  pollSchoolRegistrationStatusApi,
  registerSchoolTenantApi,
  validateNextCustomDomain,
  validateNextSlugLocal,
  verifySchoolRegistrationOtpApi,
  type NextDbHostingMode,
  type NextSaasPlan,
} from "@/lib/phaseE10CommercialApi";

const PROVISIONING_MILESTONES = [
  { pct: 20, en: "OTP verified & control-plane record locked", ar: "تم تأكيد OTP وحجز سجل المنصة" },
  { pct: 50, en: "Provisioning isolated PostgreSQL tenant database", ar: "تجهيز قاعدة بيانات PostgreSQL معزولة" },
  { pct: 75, en: "Applying Alembic tenant migrations (0016 head)", ar: "تشغيل ترحيلات مخطط قاعدة البيانات (0016)" },
  { pct: 100, en: "School tenant live on edu-ye.online!", ar: "المدرسة جاهزة على edu-ye.online!" },
];

export default function SchoolSelfRegistrationWizard() {
  const { locale, dir, isAr, toggleLocale } = useLocale();
  const { runWithOverlay } = useNextThemeEngine();
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [plans, setPlans] = useState<NextSaasPlan[]>([]);
  const [plansLoading, setPlansLoading] = useState(true);
  const [pollTick, setPollTick] = useState(0);
  const [serverDnsInstructions, setServerDnsInstructions] = useState<Record<string, unknown> | null>(null);
  const [probeErr, setProbeErr] = useState<string | null>(null);

  // Step 1
  const [schoolNameEn, setSchoolNameEn] = useState("");
  const [schoolNameAr, setSchoolNameAr] = useState("");
  const [slug, setSlug] = useState("");
  const [institutionType, setInstitutionType] = useState<"K12" | "COLLEGE" | "MULTI_CAMPUS">("K12");
  const [slugStatus, setSlugStatus] = useState<{ available: boolean; reason?: string; checking: boolean }>({
    available: false,
    checking: false,
  });

  // Step 2
  const [sector, setSector] = useState<"PRIVATE" | "PUBLIC">("PRIVATE");
  const [planCode, setPlanCode] = useState("GROWTH");
  const [couponCode, setCouponCode] = useState("");

  // Step 3
  const [dbHostingMode, setDbHostingMode] = useState<NextDbHostingMode>("MANAGED_CLUSTER");
  const [extHost, setExtHost] = useState("");
  const [extPort, setExtPort] = useState(5432);
  const [extDbName, setExtDbName] = useState("");
  const [extUser, setExtUser] = useState("");
  const [extPassword, setExtPassword] = useState("");
  const [extSslMode, setExtSslMode] = useState<"require" | "verify-full">("require");
  const [probeMsg, setProbeMsg] = useState<string | null>(null);
  const [customDomain, setCustomDomain] = useState("");

  // Step 4
  const [adminNameEn, setAdminNameEn] = useState("");
  const [adminNameAr, setAdminNameAr] = useState("");
  const [adminEmail, setAdminEmail] = useState("");
  const [adminPhone, setAdminPhone] = useState("");
  const [adminPassword, setAdminPassword] = useState("");
  const [regToken, setRegToken] = useState<string | null>(null);
  const [devOtp, setDevOtp] = useState<string | null>(null);
  const [otpInput, setOtpInput] = useState("");
  const [provIdx, setProvIdx] = useState(-1);
  const [provPercent, setProvPercent] = useState(0);
  const [provStatus, setProvStatus] = useState<string | null>(null);
  const [provStepLabel, setProvStepLabel] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const localSlug = validateNextSlugLocal(slug);
  const filteredPlans = plans.filter((p) => p.sector_scope === "BOTH" || p.sector_scope === sector);
  const selectedPlan = filteredPlans.find((p) => p.code === planCode) ?? filteredPlans[0] ?? plans[0] ?? null;
  const domainCheck = customDomain.trim() ? validateNextCustomDomain(customDomain) : null;

  useEffect(() => {
    let active = true;
    const urlPlan =
      typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("plan") : null;
    if (urlPlan) setPlanCode(urlPlan.toUpperCase());
    clientApiFetch<NextSaasPlan[]>("/api/v1/public/onboarding/plans", { locale })
      .then((rows) => {
        if (active) setPlans(Array.isArray(rows) ? rows : []);
      })
      .catch((err: unknown) => {
        if (active) {
          setErrorMsg(
            err instanceof Error
              ? err.message
              : isAr
                ? "تعذر تحميل باقات الاشتراك."
                : "Could not load SaaS plans.",
          );
        }
      })
      .finally(() => {
        if (active) setPlansLoading(false);
      });
    return () => {
      active = false;
    };
  }, [locale, isAr]);

  useEffect(() => {
    if (!localSlug.available) {
      setSlugStatus({ available: false, reason: localSlug.reason, checking: false });
      return;
    }
    setSlugStatus({ available: false, checking: true });
    const timer = window.setTimeout(async () => {
      try {
        const res = await checkSchoolSlugApi(localSlug.slug, locale);
        setSlugStatus({ available: res.available, reason: res.reason, checking: false });
      } catch (err: unknown) {
        setSlugStatus({
          available: false,
          reason: err instanceof Error ? err.message : isAr ? "تعذر التحقق من المعرف." : "Slug check failed.",
          checking: false,
        });
      }
    }, 280);
    return () => window.clearTimeout(timer);
  }, [slug, localSlug.available, localSlug.slug, localSlug.reason, locale, isAr]);

  useEffect(() => {
    if (provIdx < 0 || !regToken || provStatus === "COMPLETED" || provStatus === "FAILED") return;
    let cancelled = false;
    const t = window.setTimeout(async () => {
      try {
        const statusRes = await pollSchoolRegistrationStatusApi(regToken, locale);
        if (cancelled) return;
        const pct = Math.max(0, Math.min(100, Number(statusRes.progress_percent ?? 25)));
        setProvPercent(pct);
        setProvStatus(statusRes.status);
        setProvStepLabel(statusRes.current_step || null);

        if (statusRes.status === "FAILED") {
          setErrorMsg(
            (statusRes as { error_message?: string }).error_message ||
              (isAr ? "فشل تجهيز مساحة المدرسة. يرجى التواصل مع الدعم." : "Tenant provisioning failed."),
          );
          return;
        }
        if (statusRes.status === "COMPLETED" || pct >= 100) {
          setProvStatus("COMPLETED");
          setProvPercent(100);
          setProvIdx(PROVISIONING_MILESTONES.length - 1);
          return;
        }
        const nextIdx = pct >= 75 ? 2 : pct >= 45 ? 1 : 0;
        setProvIdx(nextIdx);
        setPollTick((n) => n + 1);
      } catch (err) {
        if (cancelled) return;
        setErrorMsg(
          err instanceof Error
            ? err.message
            : isAr
              ? "تعذر التحقق من حالة التجهيز."
              : "Could not poll provisioning status.",
        );
      }
    }, 1500);
    return () => {
      cancelled = true;
      window.clearTimeout(t);
    };
  }, [provIdx, provStatus, regToken, locale, isAr, pollTick]);

  function advanceStep() {
    setErrorMsg(null);
    if (step === 1) {
      if (schoolNameEn.trim().length < 2 || schoolNameAr.trim().length < 2) {
        setErrorMsg(isAr ? "يرجى إدخال اسم المدرسة باللغتين." : "Enter school name in both English and Arabic.");
        return;
      }
      if (!slugStatus.available) {
        setErrorMsg(slugStatus.reason || (isAr ? "المعرف غير متاح." : "Subdomain slug is unavailable."));
        return;
      }
      setStep(2);
    } else if (step === 2) {
      if (!selectedPlan) {
        setErrorMsg(isAr ? "يرجى اختيار باقة اشتراك." : "Please select a SaaS plan.");
        return;
      }
      setStep(3);
    } else if (step === 3) {
      if (customDomain.trim() && selectedPlan?.allow_custom_domain && domainCheck && !domainCheck.valid) {
        setErrorMsg(domainCheck.error || "Invalid custom domain.");
        return;
      }
      setStep(4);
    }
  }

  async function handleSubmitRegistration(idempotencyKey: string) {
    setErrorMsg(null);
    const hasStrongPassword =
      adminPassword.length >= 8 &&
      /[A-Z]/.test(adminPassword) &&
      /[a-z]/.test(adminPassword) &&
      /[0-9]/.test(adminPassword) &&
      /[^A-Za-z0-9\s]/.test(adminPassword);
    if (!adminEmail.includes("@") || !hasStrongPassword) {
      setErrorMsg(
        isAr
          ? "أدخل بريداً صحيحاً وكلمة مرور قوية (8 أحرف على الأقل تشمل حرفاً كبيراً وصغيراً ورقماً ورمزاً خاصاً مثل !@#)."
          : "Enter a valid email and strong password (8+ chars with uppercase, lowercase, number, and special symbol).",
      );
      return;
    }
    if (!selectedPlan) {
      setErrorMsg(isAr ? "يرجى اختيار باقة." : "Please select a plan first.");
      return;
    }
    await runWithOverlay(
      async () => {
        try {
          const res = await registerSchoolTenantApi(
            {
              school_name_en: schoolNameEn.trim(),
              school_name_ar: schoolNameAr.trim(),
              slug: localSlug.slug,
              sector,
              institution_type: institutionType,
              default_locale: locale,
              currency_code: selectedPlan.currency_code,
              admin_full_name_en: adminNameEn.trim() || undefined,
              admin_full_name_ar: adminNameAr.trim() || undefined,
              admin_email: adminEmail.trim().toLowerCase(),
              admin_phone: adminPhone.trim() || undefined,
              admin_password: adminPassword,
              saas_plan_code: selectedPlan.code,
              coupon_code: couponCode.trim() || undefined,
              db_hosting_mode: dbHostingMode,
              external_db_config:
                dbHostingMode === "EXTERNAL_POSTGRES"
                  ? {
                      db_host: extHost.trim(),
                      db_port: extPort,
                      db_name: extDbName.trim(),
                      db_user: extUser.trim(),
                      db_password: extPassword,
                      db_ssl_mode: extSslMode,
                      statement_cache_size: 0,
                    }
                  : null,
              custom_domain:
                selectedPlan.allow_custom_domain && domainCheck?.valid ? domainCheck.domain : null,
            },
            idempotencyKey,
            locale,
          );
          setRegToken(res.registration_token);
          if (res.dev_otp_code) setDevOtp(res.dev_otp_code);
          const dnsInstr = (res as unknown as { dns_instructions?: Record<string, unknown> }).dns_instructions;
          if (dnsInstr) setServerDnsInstructions(dnsInstr);
        } catch (err) {
          setErrorMsg(
            err instanceof Error
              ? err.message
              : isAr
                ? "فشل إرسال طلب التسجيل. يرجى التحقق من البيانات والمحاولة مجدداً."
                : "School registration failed. Please verify your details and try again.",
          );
        }
      },
      {
        messageEn: "Submitting registration & dispatching OTP...",
        messageAr: "جاري إرسال طلب التسجيل ورمز التحقق OTP...",
      },
    );
  }

  async function handleVerifyOtp(idempotencyKey: string) {
    setErrorMsg(null);
    if (otpInput.trim().length < 6 || !regToken) {
      setErrorMsg(isAr ? "أدخل رمز OTP المكون من 6 أرقام." : "Enter the 6-digit OTP code.");
      return;
    }
    try {
      const verifyRes = await verifySchoolRegistrationOtpApi(
        regToken,
        otpInput.trim(),
        idempotencyKey,
        locale,
      );
      setProvStatus(verifyRes.status || "QUEUED");
      setProvPercent(Number(verifyRes.progress_percent ?? 25));
      setProvStepLabel(verifyRes.current_step || null);
      setProvIdx(verifyRes.status === "COMPLETED" ? PROVISIONING_MILESTONES.length - 1 : 0);
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : isAr
            ? "رمز التحقق غير صحيح أو منتهي الصلاحية."
            : "Verification failed. Check your OTP code and try again.",
      );
    }
  }

  const liveUrl = `https://${localSlug.slug || "your-school"}.${NEXT_PLATFORM_BASE_DOMAIN}`;
  const isComplete = provStatus === "COMPLETED";

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur dark:border-white/10 dark:bg-slate-900/80">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-4">
          <Link href="/" className="flex items-center gap-2.5 text-sm font-bold">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-xs font-extrabold text-white">
              SE
            </span>
            <span>{isAr ? "سحابة التعليم المدرسي" : "School Education Cloud"}</span>
          </Link>
          <div className="flex items-center gap-2">
            <NextThemeSwitcher compact />
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold dark:border-white/10"
            >
              {isAr ? "English" : "العربية"}
            </button>
            <Link
              href="/"
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold dark:border-white/10"
            >
              {isAr ? "الرئيسية" : "Home"}
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-6 py-10">
        <div className="mb-8 text-center">
          <h1 className="text-2xl font-extrabold sm:text-3xl">
            {isAr ? "تسجيل مدرسة جديدة على edu-ye.online" : "Register Your School on edu-ye.online"}
          </h1>
          <p className="mt-1.5 text-sm text-slate-600 dark:text-slate-400">
            {isAr
              ? "4 خطوات لإطلاق نظامك المدرسي المعزول مع اختيار الباقة، النطاق المخصص، وقاعدة البيانات."
              : "4 guided steps to launch your isolated school ERP with plan selection, custom domain, and optional external PostgreSQL."}
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white/85 p-6 shadow-sm backdrop-blur dark:border-white/10 dark:bg-slate-900/75 sm:p-8">
          {errorMsg && (
            <div className="mb-4 rounded-xl border border-rose-300 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200">
              {errorMsg}
            </div>
          )}

          {step === 1 && (
            <div className="space-y-5">
              <h2 className="text-lg font-bold">
                {isAr ? "الخطوة 1: هوية المدرسة وفحص المعرف" : "Step 1: School Identity & Live Slug Check"}
              </h2>
              <div className="grid gap-4 sm:grid-cols-2">
                <input
                  type="text"
                  value={schoolNameEn}
                  onChange={(e) => setSchoolNameEn(e.target.value)}
                  placeholder={isAr ? "اسم المدرسة بالإنجليزية" : "School Name (English)"}
                  className="rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm dark:border-white/15 dark:bg-slate-950"
                />
                <input
                  type="text"
                  dir="rtl"
                  value={schoolNameAr}
                  onChange={(e) => setSchoolNameAr(e.target.value)}
                  placeholder="اسم المدرسة بالعربية"
                  className="rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm dark:border-white/15 dark:bg-slate-950"
                />
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="flex overflow-hidden rounded-xl border border-slate-300 dark:border-white/15">
                  <input
                    type="text"
                    dir="ltr"
                    value={slug}
                    onChange={(e) => setSlug(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ""))}
                    placeholder="alamal-school"
                    className="w-full px-3.5 py-2.5 font-mono text-sm dark:bg-slate-950"
                  />
                  <span className="border-s border-slate-200 bg-slate-100 px-3 py-2.5 font-mono text-xs text-slate-600 dark:border-white/10 dark:bg-slate-800 dark:text-slate-300">
                    .{NEXT_PLATFORM_BASE_DOMAIN}
                  </span>
                </div>
                <select
                  value={institutionType}
                  onChange={(e) => setInstitutionType(e.target.value as "K12" | "COLLEGE" | "MULTI_CAMPUS")}
                  className="rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm dark:border-white/15 dark:bg-slate-950"
                >
                  <option value="K12">K-12 School</option>
                  <option value="MULTI_CAMPUS">Multi-Campus Group</option>
                  <option value="COLLEGE">College / University</option>
                </select>
              </div>
              <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 px-4 py-3 text-xs dark:border-indigo-500/30 dark:bg-indigo-500/10">
                <span className="font-semibold">
                  {slugStatus.checking
                    ? isAr
                      ? "جاري فحص التوفر..."
                      : "Checking availability..."
                    : slugStatus.available
                      ? isAr
                        ? `متاح: ${liveUrl}`
                        : `Available: ${liveUrl}`
                      : slugStatus.reason || liveUrl}
                </span>
              </div>
            </div>
          )}

          {step === 2 && (
            <div className="space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-lg font-bold">
                  {isAr ? "الخطوة 2: القطاع ومقارنة الباقات" : "Step 2: Sector & SaaS Plans"}
                </h2>
                <div className="flex gap-2">
                  {(["PRIVATE", "PUBLIC"] as const).map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => setSector(s)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-bold ${
                        sector === s ? "bg-indigo-600 text-white" : "border border-slate-300 dark:border-white/15"
                      }`}
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>

              {plansLoading ? (
                <div className="rounded-xl border border-slate-200 p-6 text-center text-xs text-slate-500">
                  {isAr ? "جاري تحميل الباقات..." : "Loading live plans..."}
                </div>
              ) : filteredPlans.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-xs text-slate-500">
                  {isAr ? "لا توجد باقات متاحة لهذا القطاع." : "No active plans available for this sector."}
                </div>
              ) : (
              <div className="grid gap-4 md:grid-cols-3">
                {filteredPlans.map((p) => (
                  <button
                    key={p.code}
                    type="button"
                    onClick={() => setPlanCode(p.code)}
                    className={`rounded-xl border p-4 text-start ${
                      selectedPlan?.code === p.code
                        ? "border-indigo-500 bg-indigo-50/70 dark:bg-indigo-500/15"
                        : "border-slate-200 dark:border-white/10"
                    }`}
                  >
                    <div className="text-sm font-bold">{isAr ? p.name_ar : p.name_en}</div>
                    <div className="mt-1 text-xl font-extrabold">${p.base_price}</div>
                    <div className="mt-1 text-[11px] text-slate-500">
                      ${p.price_per_student}/stu · ${p.price_per_teacher}/tchr
                    </div>
                    <div className="mt-2 flex flex-wrap gap-1 text-[10px] font-bold">
                      {p.allow_custom_domain && (
                        <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-emerald-800">
                          Custom Domain
                        </span>
                      )}
                      {p.allow_external_db && (
                        <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-indigo-800">
                          External DB
                        </span>
                      )}
                    </div>
                  </button>
                ))}
              </div>
              )}

              <input
                type="text"
                value={couponCode}
                onChange={(e) => setCouponCode(e.target.value.toUpperCase())}
                placeholder={isAr ? "كود الخصم (اختياري مثل LAUNCH20)" : "Coupon code (optional, e.g. LAUNCH20)"}
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 font-mono text-sm dark:border-white/15 dark:bg-slate-950"
              />
            </div>
          )}

          {step === 3 && (
            <div className="space-y-5">
              <h2 className="text-lg font-bold">
                {isAr ? "الخطوة 3: قاعدة البيانات والنطاق المخصص (اختياري)" : "Step 3: Database Hosting & Optional Custom Domain"}
              </h2>
              <div className="grid gap-3 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={() => setDbHostingMode("MANAGED_CLUSTER")}
                  className={`rounded-xl border p-4 text-start ${
                    dbHostingMode === "MANAGED_CLUSTER" ? "border-indigo-500 bg-indigo-50/70 dark:bg-indigo-500/15" : "border-slate-200 dark:border-white/10"
                  }`}
                >
                  <div className="text-sm font-bold">{isAr ? "PostgreSQL سحابي مُدار" : "Managed Cloud PostgreSQL"}</div>
                  <div className="mt-1 text-xs text-slate-500">{isAr ? "معزول تلقائياً عبر PgBouncer" : "Automatic isolated cluster via PgBouncer"}</div>
                </button>
                <button
                  type="button"
                  disabled={!selectedPlan?.allow_external_db}
                  onClick={() => setDbHostingMode("EXTERNAL_POSTGRES")}
                  className={`rounded-xl border p-4 text-start disabled:opacity-50 ${
                    dbHostingMode === "EXTERNAL_POSTGRES" ? "border-indigo-500 bg-indigo-50/70 dark:bg-indigo-500/15" : "border-slate-200 dark:border-white/10"
                  }`}
                >
                  <div className="text-sm font-bold">{isAr ? "خادم PostgreSQL خارجي" : "External PostgreSQL Host"}</div>
                  <div className="mt-1 text-xs text-slate-500">{isAr ? "مع فحص TLS و PostgreSQL 16+" : "Live TLS & PostgreSQL 16+ readiness check"}</div>
                </button>
              </div>

              {dbHostingMode === "EXTERNAL_POSTGRES" && (
                <div className="space-y-3 rounded-xl border border-slate-200 p-4 dark:border-white/10">
                  <div className="grid gap-3 sm:grid-cols-3">
                    <input value={extHost} onChange={(e) => setExtHost(e.target.value)} placeholder="pg.school.edu.ye" className="rounded-lg border px-3 py-2 text-xs sm:col-span-2 dark:bg-slate-950" />
                    <input type="number" value={extPort} onChange={(e) => setExtPort(Number(e.target.value) || 5432)} className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950" />
                    <input value={extDbName} onChange={(e) => setExtDbName(e.target.value)} placeholder="school_db" className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950" />
                    <input value={extUser} onChange={(e) => setExtUser(e.target.value)} placeholder="db_user" className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950" />
                    <input type="password" value={extPassword} onChange={(e) => setExtPassword(e.target.value)} placeholder="Password" className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950" />
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <select value={extSslMode} onChange={(e) => setExtSslMode(e.target.value as "require" | "verify-full")} className="rounded-lg border px-3 py-1.5 text-xs dark:bg-slate-950">
                      <option value="require">TLS: require</option>
                      <option value="verify-full">TLS: verify-full</option>
                    </select>
                    <NextActionButton
                      variant="secondary"
                      onAction={async () => {
                        setProbeMsg(null);
                        setProbeErr(null);
                        try {
                          const res = await clientApiFetch<{ server_version?: string; latency_ms?: number }>(
                            "/api/v1/public/onboarding/probe-external-db",
                            {
                              method: "POST",
                              locale,
                              body: JSON.stringify({
                                db_host: extHost.trim(),
                                db_port: extPort,
                                db_name: extDbName.trim(),
                                db_user: extUser.trim(),
                                db_password: extPassword,
                                db_ssl_mode: extSslMode,
                                statement_cache_size: 0,
                              }),
                            },
                          );
                          setProbeMsg(
                            isAr
                              ? `نجح فحص TLS (${extSslMode}) — ${res.server_version || "PostgreSQL"} (${res.latency_ms ?? 0}ms)`
                              : `TLS (${extSslMode}) probe passed — ${res.server_version || "PostgreSQL"} (${res.latency_ms ?? 0}ms)`,
                          );
                        } catch (err: unknown) {
                          setProbeErr(err instanceof Error ? err.message : "Probe failed.");
                        }
                      }}
                    >
                      {isAr ? "اختبار اتصال TLS" : "Test TLS Connection"}
                    </NextActionButton>
                  </div>
                  {probeMsg && <div className="text-xs font-semibold text-emerald-700">{probeMsg}</div>}
                  {probeErr && <div className="text-xs font-semibold text-rose-600">{probeErr}</div>}
                </div>
              )}

              {selectedPlan?.allow_custom_domain && (
                <div className="space-y-2 border-t border-slate-200 pt-4 dark:border-white/10">
                  <div className="text-xs font-bold">{isAr ? "النطاق المخصص (اختياري)" : "Optional Custom Domain"}</div>
                  <input
                    type="text"
                    dir="ltr"
                    value={customDomain}
                    onChange={(e) => setCustomDomain(e.target.value)}
                    placeholder="erp.schoolname.edu.ye"
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 font-mono text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                  {domainCheck?.valid && (
                    <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-3 font-mono text-[11px] dark:border-indigo-500/30 dark:bg-indigo-500/10" dir="ltr">
                      <div>CNAME: {domainCheck.domain} → {domainCheck.cnameTarget}</div>
                      <div>TXT: {domainCheck.txtHost} = {domainCheck.txtValue}</div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {step === 4 && (
            <div className="space-y-5">
              <h2 className="text-lg font-bold">
                {isAr ? "الخطوة 4: حساب المدير والتحقق OTP والتشغيل" : "Step 4: Admin Account, OTP & Provisioning"}
              </h2>
              {!regToken ? (
                <div className="space-y-3">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <input value={adminNameEn} onChange={(e) => setAdminNameEn(e.target.value)} placeholder="Admin Name (EN)" className="rounded-xl border px-3.5 py-2.5 text-sm dark:bg-slate-950" />
                    <input dir="rtl" value={adminNameAr} onChange={(e) => setAdminNameAr(e.target.value)} placeholder="اسم المدير (عربي)" className="rounded-xl border px-3.5 py-2.5 text-sm dark:bg-slate-950" />
                    <input type="email" value={adminEmail} onChange={(e) => setAdminEmail(e.target.value)} placeholder="principal@school.edu.ye" className="rounded-xl border px-3.5 py-2.5 text-sm dark:bg-slate-950" />
                    <input type="tel" value={adminPhone} onChange={(e) => setAdminPhone(e.target.value)} placeholder="+967 771 234 567" className="rounded-xl border px-3.5 py-2.5 text-sm dark:bg-slate-950" />
                  </div>
                  <input type="password" value={adminPassword} onChange={(e) => setAdminPassword(e.target.value)} placeholder={isAr ? "كلمة المرور (8+ أحرف مع حرف كبير وصغير ورقم ورمز مثل !@#)" : "Strong Password (8+ chars, Upper, lower, digit, symbol)"} className="w-full rounded-xl border px-3.5 py-2.5 text-sm dark:bg-slate-950" />
                  <NextActionButton pill onAction={handleSubmitRegistration}>
                    {isAr ? "إرسال رمز التحقق OTP" : "Register & Send OTP"}
                  </NextActionButton>
                </div>
              ) : provIdx < 0 ? (
                <div className="space-y-3 rounded-xl border border-indigo-200 bg-indigo-50/70 p-4 dark:border-indigo-500/30 dark:bg-indigo-500/10">
                  <div className="text-xs font-semibold">
                    {devOtp
                      ? isAr
                        ? `أدخل رمز OTP المكون من 6 أرقام (رمز التحقق: ${devOtp}):`
                        : `Enter 6-digit OTP (code: ${devOtp}):`
                      : isAr
                        ? "أدخل رمز التحقق OTP المكون من 6 أرقام المرسل إلى بريدك الإلكتروني:"
                        : "Enter the 6-digit OTP sent to your admin email:"}
                  </div>
                  <div className="flex gap-3">
                    <input value={otpInput} onChange={(e) => setOtpInput(e.target.value)} placeholder="123456" className="w-40 rounded-xl border px-3 py-2 font-mono text-sm dark:bg-slate-950" />
                    <NextActionButton pill onAction={handleVerifyOtp}>
                      {isAr ? "تأكيد والتجهيز" : "Verify & Provision"}
                    </NextActionButton>
                  </div>
                </div>
              ) : (
                <div className="space-y-4 rounded-xl border border-emerald-200 bg-emerald-50/70 p-5 dark:border-emerald-500/30 dark:bg-emerald-500/10">
                  <div className="flex items-center justify-between text-sm font-bold">
                    <span>
                      {isAr ? PROVISIONING_MILESTONES[provIdx].ar : PROVISIONING_MILESTONES[provIdx].en}
                      {provStepLabel && !isComplete ? ` (${provStepLabel})` : ""}
                    </span>
                    <span>{provPercent || PROVISIONING_MILESTONES[provIdx].pct}%</span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                    <div
                      className="h-full bg-emerald-500 transition-all"
                      style={{ width: `${provPercent || PROVISIONING_MILESTONES[provIdx].pct}%` }}
                    />
                  </div>
                  {isComplete && (
                    <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
                      <code dir="ltr" className="text-xs font-bold text-indigo-700 dark:text-indigo-300">
                        {liveUrl}
                      </code>
                      <div className="flex gap-2">
                        <a
                          href={`${liveUrl}/dashboard`}
                          className="rounded-full bg-indigo-600 px-4 py-2 text-xs font-bold text-white"
                        >
                          {isAr ? "فتح لوحة تحكم المدرسة" : "Open School Dashboard"}
                        </a>
                        <a
                          href={liveUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="rounded-full border border-indigo-600 px-4 py-2 text-xs font-bold text-indigo-700 dark:text-indigo-300"
                        >
                          {isAr ? "موقع المدرسة" : "School Site"}
                        </a>
                      </div>
                      {serverDnsInstructions && (
                        <pre dir="ltr" className="mt-3 w-full overflow-x-auto rounded-lg bg-slate-900 p-3 font-mono text-[11px] text-emerald-300">
                          {JSON.stringify(serverDnsInstructions, null, 2)}
                        </pre>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {!isComplete && (
            <div className="mt-6 flex items-center justify-between border-t border-slate-200 pt-4 dark:border-white/10">
              {step > 1 ? (
                <button
                  type="button"
                  onClick={() => setStep((s) => Math.max(1, s - 1) as 1 | 2 | 3 | 4)}
                  className="rounded-full border border-slate-300 px-4 py-2 text-xs font-semibold dark:border-white/15"
                >
                  {isAr ? "السابق" : "Back"}
                </button>
              ) : (
                <div />
              )}
              {step < 4 && (
                <button
                  type="button"
                  onClick={advanceStep}
                  className="rounded-full bg-indigo-600 px-5 py-2 text-xs font-bold text-white"
                >
                  {isAr ? "التالي" : "Continue"}
                </button>
              )}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
