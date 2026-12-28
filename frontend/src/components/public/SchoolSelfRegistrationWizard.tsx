"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import {
  INSTITUTION_TYPE_CATALOG,
  POLICY_LABELS,
  SECTOR_CATALOG,
  WORKSPACE_MODULE_CATALOG,
  getInstitutionTerms,
  getSectorInstitutionPolicyClient,
  type CanonicalInstitutionType,
  type CanonicalSectorType,
  type InstitutionTypeCatalogItem,
  type SectorCatalogItem,
  type SectorInstitutionPolicy,
} from "@/lib/institutionTerms";
import {
  NextActionButton,
  NextThemeSwitcher,
  useNextThemeEngine,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";
import {
  NEXT_PLATFORM_BASE_DOMAIN,
  checkSchoolSlugApi,
  fetchPublicOnboardingCatalogApi,
  pollSchoolRegistrationStatusApi,
  registerSchoolTenantApi,
  validateNextCustomDomain,
  validateNextSlugLocal,
  verifySchoolRegistrationOtpApi,
  type NextDbHostingMode,
  type NextSaasPlan,
} from "@/lib/phaseE10CommercialApi";

const PROVISIONING_MILESTONES = [
  {
    pct: 25,
    en: "Registration confirmed & provisioning queued",
    ar: "تم تأكيد التسجيل وجدولة التجهيز السحابي",
  },
  {
    pct: 50,
    en: "Provisioning isolated PostgreSQL tenant database",
    ar: "تجهيز قاعدة بيانات PostgreSQL معزولة",
  },
  {
    pct: 75,
    en: "Applying tenant schema migrations & seeding workspace",
    ar: "تشغيل ترحيلات قاعدة البيانات وتهيئة بيئة العمل",
  },
  {
    pct: 100,
    en: "Your educational institution is live on edu-ye.online!",
    ar: "منشأتك التعليمية جاهزة الآن على edu-ye.online!",
  },
];

function InstitutionIcon({ kind, active }: { kind: InstitutionTypeCatalogItem["icon"]; active: boolean }) {
  const cls = `h-5 w-5 ${active ? "text-white" : "text-indigo-600 dark:text-indigo-400"}`;
  switch (kind) {
    case "university":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" className={cls} aria-hidden="true">
          <path strokeLinecap="round" strokeLinejoin="round" d="M12 3 2 8l10 5 10-5-10-5Z" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M6 10.5v5.5c0 1.66 2.69 3 6 3s6-1.34 6-3v-5.5" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M22 10v6" />
        </svg>
      );
    case "campuses":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" className={cls} aria-hidden="true">
          <path strokeLinecap="round" strokeLinejoin="round" d="M3 21h18M5 21V7l6-4v18M13 21V11l6-3v13M8 10h.01M8 14h.01M16 14h.01M16 17h.01" />
        </svg>
      );
    case "institute":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" className={cls} aria-hidden="true">
          <rect x="3" y="4" width="18" height="12" rx="2" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M8 20h8M12 16v4M8 9h8M8 12h5" />
        </svg>
      );
    case "kindergarten":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" className={cls} aria-hidden="true">
          <circle cx="12" cy="8" r="3.5" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M5 20a7 7 0 0 1 14 0" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M12 2v1M4.9 4.9l.7.7M19.1 4.9l-.7.7" />
        </svg>
      );
    case "school":
    default:
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" className={cls} aria-hidden="true">
          <path strokeLinecap="round" strokeLinejoin="round" d="M3 10.5 12 4l9 6.5M5 9.5V20h14V9.5M10 20v-5h4v5" />
        </svg>
      );
  }
}

export default function SchoolSelfRegistrationWizard() {
  const { locale, dir, isAr, toggleLocale } = useLocale();
  const { runWithOverlay } = useNextThemeEngine();
  // Persisted draft across steps 1–4 (strictly excludes passwords & OTP secrets)
  const initialRegDraft = useMemo(
    () => ({
      step: 1 as 1 | 2 | 3 | 4,
      schoolNameEn: "",
      schoolNameAr: "",
      slug: "",
      institutionType: "K12_SCHOOL" as CanonicalInstitutionType,
      sector: "PRIVATE" as CanonicalSectorType,
      planCode: "GROWTH",
      couponCode: "",
      dbHostingMode: "MANAGED_CLUSTER" as NextDbHostingMode,
      extHost: "",
      extPort: 5432,
      extDbName: "",
      extUser: "",
      extSslMode: "require" as "require" | "verify-full",
      customDomain: "",
      adminNameEn: "",
      adminNameAr: "",
      adminEmail: "",
      adminPhone: "",
    }),
    [],
  );
  const regDraft = usePersistedFormDraft(
    "public_school_registration",
    initialRegDraft,
    {
      tenantSlug: "platform",
      userId: "public",
      enabled: true,
    },
  );
  const {
    step,
    schoolNameEn,
    schoolNameAr,
    slug,
    institutionType,
    sector,
    planCode,
    couponCode,
    dbHostingMode,
    extHost,
    extPort,
    extDbName,
    extUser,
    extSslMode,
    customDomain,
    adminNameEn,
    adminNameAr,
    adminEmail,
    adminPhone,
  } = regDraft.values;

  const setStep = (v: 1 | 2 | 3 | 4) => regDraft.patchValues({ step: v });
  const setSchoolNameEn = (v: string) => regDraft.patchValues({ schoolNameEn: v });
  const setSchoolNameAr = (v: string) => regDraft.patchValues({ schoolNameAr: v });
  const setSlug = (v: string) => regDraft.patchValues({ slug: v });
  const setInstitutionType = (v: CanonicalInstitutionType) => regDraft.patchValues({ institutionType: v });
  const setSector = (v: CanonicalSectorType) => regDraft.patchValues({ sector: v });
  const setPlanCode = (v: string) => regDraft.patchValues({ planCode: v });
  const setCouponCode = (v: string) => regDraft.patchValues({ couponCode: v });
  const setDbHostingMode = (v: NextDbHostingMode) => regDraft.patchValues({ dbHostingMode: v });
  const setExtHost = (v: string) => regDraft.patchValues({ extHost: v });
  const setExtPort = (v: number) => regDraft.patchValues({ extPort: v });
  const setExtDbName = (v: string) => regDraft.patchValues({ extDbName: v });
  const setExtUser = (v: string) => regDraft.patchValues({ extUser: v });
  const setExtSslMode = (v: "require" | "verify-full") => regDraft.patchValues({ extSslMode: v });
  const setCustomDomain = (v: string) => regDraft.patchValues({ customDomain: v });
  const setAdminNameEn = (v: string) => regDraft.patchValues({ adminNameEn: v });
  const setAdminNameAr = (v: string) => regDraft.patchValues({ adminNameAr: v });
  const setAdminEmail = (v: string) => regDraft.patchValues({ adminEmail: v });
  const setAdminPhone = (v: string) => regDraft.patchValues({ adminPhone: v });

  // Ephemeral secrets — NEVER stored in Web Storage
  const [extPassword, setExtPassword] = useState("");
  const [adminPassword, setAdminPassword] = useState("");
  const [plans, setPlans] = useState<NextSaasPlan[]>([]);
  const [plansLoading, setPlansLoading] = useState(true);
  const [requireOtp, setRequireOtp] = useState<boolean>(false);
  const [institutionCatalog, setInstitutionCatalog] = useState<InstitutionTypeCatalogItem[]>(
    INSTITUTION_TYPE_CATALOG,
  );
  const [sectorCatalog, setSectorCatalog] = useState<SectorCatalogItem[]>(SECTOR_CATALOG);
  const [policyMatrix, setPolicyMatrix] = useState<
    Record<string, Record<string, SectorInstitutionPolicy>> | null
  >(null);
  const [pollTick, setPollTick] = useState(0);
  const [serverDnsInstructions, setServerDnsInstructions] = useState<Record<string, unknown> | null>(null);
  const [probeErr, setProbeErr] = useState<string | null>(null);
  const [slugStatus, setSlugStatus] = useState<{
    available: boolean;
    reason?: string;
    messageAr?: string;
    messageEn?: string;
    checking: boolean;
  }>({
    available: false,
    checking: false,
  });
  const [probeMsg, setProbeMsg] = useState<string | null>(null);
  const [regToken, setRegToken] = useState<string | null>(null);
  const [devOtp, setDevOtp] = useState<string | null>(null);
  const [otpInput, setOtpInput] = useState("");
  const [provIdx, setProvIdx] = useState(-1);
  const [provPercent, setProvPercent] = useState(0);
  const [provStatus, setProvStatus] = useState<string | null>(null);
  const [provStepLabel, setProvStepLabel] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const selectedTerms = useMemo(
    () => getInstitutionTerms(institutionType, locale),
    [institutionType, locale],
  );
  const selectedCatalogItem = useMemo(
    () => institutionCatalog.find((c) => c.code === institutionType) ?? INSTITUTION_TYPE_CATALOG[0],
    [institutionCatalog, institutionType],
  );

  const localSlug = validateNextSlugLocal(slug);
  const filteredPlans = plans.filter(
    (p) => p.sector_scope === "BOTH" || p.sector_scope === "ALL" || p.sector_scope === sector,
  );
  const selectedPlan = filteredPlans.find((p) => p.code === planCode) ?? filteredPlans[0] ?? plans[0] ?? null;
  const domainCheck = customDomain.trim() ? validateNextCustomDomain(customDomain) : null;
  const livePolicyPreview = useMemo<SectorInstitutionPolicy>(() => {
    const serverPolicy = policyMatrix?.[institutionType]?.[sector];
    return serverPolicy || getSectorInstitutionPolicyClient(institutionType, sector);
  }, [policyMatrix, institutionType, sector]);

  const wizardSteps = useMemo(
    () => [
      {
        num: 1 as const,
        ar: "هوية المنشأة",
        en: "Institution",
      },
      {
        num: 2 as const,
        ar: "القطاع والباقة",
        en: "Plan",
      },
      {
        num: 3 as const,
        ar: "البنية والنطاق",
        en: "Infrastructure",
      },
      {
        num: 4 as const,
        ar: requireOtp ? "المدير و OTP" : "المدير والتشغيل",
        en: requireOtp ? "Admin & OTP" : "Admin & Launch",
      },
    ],
    [requireOtp],
  );

  function clearStepBanners() {
    setErrorMsg(null);
    setStatusMessage(null);
    setProbeErr(null);
  }

  function goToStep(target: 1 | 2 | 3 | 4) {
    clearStepBanners();
    setStep(target);
  }

  useEffect(() => {
    let active = true;
    if (typeof window !== "undefined") {
      const qs = new URLSearchParams(window.location.search);
      const urlPlan = qs.get("plan");
      if (urlPlan) setPlanCode(urlPlan.toUpperCase());
      const urlSlug = qs.get("slug");
      if (urlSlug) {
        const cleaned = urlSlug
          .trim()
          .toLowerCase()
          .replace(/[^a-z0-9-]/g, "")
          .slice(0, 63);
        if (cleaned) setSlug(cleaned);
      }
    }

    fetchPublicOnboardingCatalogApi(locale)
      .then((catalog) => {
        if (!active) return;
        setPlans(catalog.plans);
        setRequireOtp(Boolean(catalog.require_otp));
        if (catalog.institution_types.length > 0) {
          setInstitutionCatalog(catalog.institution_types);
        }
        if (catalog.sectors && catalog.sectors.length > 0) {
          setSectorCatalog(catalog.sectors);
        }
        if (catalog.policy_matrix) {
          setPolicyMatrix(catalog.policy_matrix);
        }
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
    if (!slug.trim()) {
      setSlugStatus({ available: false, checking: false });
      return;
    }
    if (!localSlug.available) {
      setSlugStatus({
        available: false,
        reason: localSlug.reason,
        messageAr:
          localSlug.slug.length < 3
            ? "المعرف يجب أن يتكون من 3 أحرف إنجليزية أو أرقام على الأقل."
            : "صيغة النطاق الفرعي غير صالحة أو محجوزة للمنصة.",
        messageEn: localSlug.reason,
        checking: false,
      });
      return;
    }
    setSlugStatus({ available: false, checking: true });
    const timer = window.setTimeout(async () => {
      try {
        const res = await checkSchoolSlugApi(localSlug.slug, locale);
        setSlugStatus({
          available: res.available,
          reason: res.reason,
          messageAr: res.message_ar,
          messageEn: res.message_en,
          checking: false,
        });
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
              (isAr
                ? "فشل تجهيز مساحة المنشأة التعليمية. يرجى التواصل مع الدعم."
                : "Tenant provisioning failed."),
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
    clearStepBanners();
    if (step === 1) {
      if (schoolNameEn.trim().length < 2 || schoolNameAr.trim().length < 2) {
        setErrorMsg(
          isAr
            ? "يرجى إدخال اسم المنشأة التعليمية باللغتين العربية والإنجليزية."
            : "Enter the educational institution name in both English and Arabic.",
        );
        return;
      }
      if (!slugStatus.available) {
        setErrorMsg(
          (isAr ? slugStatus.messageAr : slugStatus.messageEn) ||
            slugStatus.reason ||
            (isAr ? "المعرف غير متاح. يرجى اختيار معرف آخر." : "Subdomain slug is unavailable."),
        );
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
    clearStepBanners();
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
          regDraft.clearDraft({ ...regDraft.values, step: 4 });
          if (res.dev_otp_code) setDevOtp(res.dev_otp_code);
          if (res.dns_instructions) setServerDnsInstructions(res.dns_instructions);

          const otpNeeded = res.otp_required === undefined ? requireOtp : Boolean(res.otp_required);
          if (!otpNeeded) {
            setRequireOtp(false);
            setProvStatus(res.status || "QUEUED");
            setProvPercent(Number(res.progress_percent ?? 25));
            setProvStepLabel(res.current_step || "QUEUED_FOR_PROVISIONING");
            setProvIdx(res.status === "COMPLETED" ? PROVISIONING_MILESTONES.length - 1 : 0);
            setStatusMessage(
              isAr
                ? "تم استلام طلب التسجيل وبدأ تجهيز النظام التعليمي المعزول مباشرة."
                : "Registration confirmed. Provisioning your isolated institutional workspace now.",
            );
          } else {
            setStatusMessage(
              isAr
                ? "تم إرسال رمز التحقق OTP إلى بريد المدير الإلكتروني."
                : "A 6-digit OTP verification code has been sent to your admin email.",
            );
          }
        } catch (err) {
          setErrorMsg(
            err instanceof Error
              ? err.message
              : isAr
                ? "فشل إرسال طلب التسجيل. يرجى التحقق من البيانات والمحاولة مجدداً."
                : "Institution registration failed. Please verify your details and try again.",
          );
        }
      },
      {
        messageEn: requireOtp
          ? "Submitting registration & dispatching OTP..."
          : "Creating institution & starting provisioning...",
        messageAr: requireOtp
          ? "جاري إرسال طلب التسجيل ورمز التحقق OTP..."
          : "جاري إنشاء المنشأة التعليمية وبدء التجهيز المباشر...",
      },
    );
  }

  async function handleVerifyOtp(idempotencyKey: string) {
    clearStepBanners();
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

  const previewSlug = localSlug.slug || selectedCatalogItem.example_slug || "your-institution";
  const liveUrl = `https://${previewSlug}.${NEXT_PLATFORM_BASE_DOMAIN}`;
  const isComplete = provStatus === "COMPLETED";

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur dark:border-white/10 dark:bg-slate-900/80">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-4">
          <Link href="/" className="flex items-center gap-2.5 text-sm font-bold">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-xs font-extrabold text-white">
              EC
            </span>
            <span>{isAr ? "سحابة التعليم المؤسسي" : "EduCloud ERP"}</span>
          </Link>
          <div className="flex items-center gap-2">
            <NextThemeSwitcher compact />
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-white/10 dark:hover:bg-slate-800"
            >
              {isAr ? "English" : "العربية"}
            </button>
            <Link
              href="/"
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold hover:bg-slate-100 dark:border-white/10 dark:hover:bg-slate-800"
            >
              {isAr ? "الرئيسية" : "Home"}
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-6 py-10">
        <div className="mb-8 text-center">
          <h1 className="text-2xl font-extrabold sm:text-3xl">
            {isAr
              ? "تسجيل منشأة تعليمية جديدة على edu-ye.online"
              : "Register Your Educational Institution on edu-ye.online"}
          </h1>
          <p className="mt-1.5 text-sm text-slate-600 dark:text-slate-400">
            {isAr
              ? "4 خطوات لإطلاق نظامك التعليمي المعزول مع اختيار نوع المنشأة، الباقة، النطاق المخصص، وقاعدة البيانات."
              : "4 guided steps to launch your isolated educational ERP with institution profile, plan selection, custom domain, and optional external PostgreSQL."}
          </p>
        </div>

        {/* Visual 4-Step Progress Indicator Bar */}
        <nav aria-label={isAr ? "خطوات التسجيل" : "Registration steps"} className="mb-6">
          <div className="rounded-2xl border border-slate-200 bg-white/85 p-4 shadow-xs backdrop-blur dark:border-white/10 dark:bg-slate-900/75">
            <div className="mb-3 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
              <div
                className="h-full rounded-full bg-indigo-600 transition-all duration-300"
                style={{ width: `${(step / 4) * 100}%` }}
              />
            </div>
            <ol className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {wizardSteps.map((s) => {
                const done = step > s.num || isComplete;
                const active = step === s.num && !isComplete;
                const canJumpBack = s.num < step && !regToken;
                return (
                  <li key={s.num}>
                    <button
                      type="button"
                      disabled={!canJumpBack}
                      onClick={() => {
                        if (canJumpBack) goToStep(s.num);
                      }}
                      className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-start transition ${
                        active
                          ? "bg-indigo-50 text-indigo-700 ring-1 ring-indigo-500/40 dark:bg-indigo-500/15 dark:text-indigo-200"
                          : done
                            ? "bg-emerald-50/70 text-emerald-700 hover:bg-emerald-50 dark:bg-emerald-500/10 dark:text-emerald-300"
                            : "text-slate-500 dark:text-slate-400"
                      } ${canJumpBack ? "cursor-pointer" : "cursor-default"}`}
                    >
                      <span
                        className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-extrabold ${
                          done
                            ? "bg-emerald-600 text-white"
                            : active
                              ? "bg-indigo-600 text-white"
                              : "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                        }`}
                      >
                        {done ? "✓" : s.num}
                      </span>
                      <span className="truncate text-xs font-bold">{isAr ? s.ar : s.en}</span>
                    </button>
                  </li>
                );
              })}
            </ol>
          </div>
        </nav>

        <div className="rounded-2xl border border-slate-200 bg-white/85 p-6 shadow-sm backdrop-blur dark:border-white/10 dark:bg-slate-900/75 sm:p-8">
          {errorMsg && (
            <div
              role="alert"
              className="mb-4 rounded-xl border border-rose-300 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200"
            >
              {errorMsg}
            </div>
          )}

          {statusMessage && !errorMsg && (
            <div
              role="status"
              className="mb-4 rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
            >
              {statusMessage}
            </div>
          )}

          {step === 1 && (
            <div className="space-y-6">
              <div>
                <h2 className="text-lg font-bold">
                  {isAr
                    ? "الخطوة 1: هوية المنشأة التعليمية وفحص المعرف"
                    : "Step 1: Educational Institution Identity & Live Slug Check"}
                </h2>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr
                    ? "اختر نوع المنشأة التعليمية لتكييف المصطلحات الأكاديمية والإدارية تلقائياً في نظامك."
                    : "Choose your institution type so academic and administrative terminology adapts automatically."}
                </p>
              </div>

              {/* Visual Bilingual Icon-Badged Institution Type Selector */}
              <div className="space-y-2.5">
                <div className="text-xs font-bold text-slate-700 dark:text-slate-200">
                  {isAr ? "نوع المنشأة التعليمية" : "Educational Institution Type"}
                </div>
                <div
                  role="radiogroup"
                  aria-label={isAr ? "نوع المنشأة التعليمية" : "Educational Institution Type"}
                  className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
                >
                  {institutionCatalog.map((item) => {
                    const active = institutionType === item.code;
                    return (
                      <button
                        key={item.code}
                        type="button"
                        role="radio"
                        aria-checked={active}
                        onClick={() => setInstitutionType(item.code)}
                        className={`flex items-start gap-3 rounded-xl border p-3.5 text-start transition ${
                          active
                            ? "border-indigo-500 bg-indigo-50/80 ring-2 ring-indigo-500/25 dark:border-indigo-400 dark:bg-indigo-500/15"
                            : "border-slate-200 bg-white/70 hover:border-indigo-300 hover:bg-slate-50 dark:border-white/10 dark:bg-slate-950/50 dark:hover:border-indigo-400/50"
                        }`}
                      >
                        <span
                          className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl transition ${
                            active
                              ? "bg-indigo-600 shadow-xs"
                              : "bg-indigo-50 dark:bg-indigo-500/15"
                          }`}
                        >
                          <InstitutionIcon kind={item.icon} active={active} />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="flex items-center justify-between gap-1.5">
                            <span className="text-xs font-extrabold text-slate-900 dark:text-white">
                              {isAr ? item.label_ar : item.label_en}
                            </span>
                            {active && (
                              <span className="text-xs font-extrabold text-indigo-600 dark:text-indigo-300">
                                ✓
                              </span>
                            )}
                          </span>
                          <span className="mt-1 block text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
                            {isAr ? item.description_ar : item.description_en}
                          </span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Dynamic Name Inputs */}
              <DraftStatusBar
                isAr={isAr}
                hasRestoredDraft={regDraft.hasRestoredDraft}
                isDirty={regDraft.isDirty}
                lastSavedAt={regDraft.lastSavedAt}
                onReset={() => {
                  regDraft.clearDraft(initialRegDraft);
                  setExtPassword("");
                  setAdminPassword("");
                }}
              />
              <div className="grid gap-4 sm:grid-cols-2">
                <label htmlFor="reg-school-name-ar" className="space-y-1.5">
                  <span className="block text-xs font-semibold text-slate-700 dark:text-slate-200">
                    {isAr
                      ? `اسم ${selectedTerms.entityDefiniteAr} بالعربية`
                      : `${selectedTerms.entityName} Name (Arabic)`}
                  </span>
                  <input
                    id="reg-school-name-ar"
                    name="school_name_ar"
                    autoComplete="organization"
                    type="text"
                    dir="rtl"
                    value={schoolNameAr}
                    onChange={(e) => setSchoolNameAr(e.target.value)}
                    placeholder={
                      isAr
                        ? `مثال: ${selectedCatalogItem.example_name_ar}`
                        : selectedCatalogItem.example_name_ar
                    }
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-indigo-500 focus:outline-none dark:border-white/15 dark:bg-slate-950"
                  />
                </label>

                <label htmlFor="reg-school-name-en" className="space-y-1.5">
                  <span className="block text-xs font-semibold text-slate-700 dark:text-slate-200">
                    {isAr
                      ? `اسم ${selectedTerms.entityDefiniteAr} بالإنجليزية`
                      : `${selectedTerms.entityName} Name (English)`}
                  </span>
                  <input
                    id="reg-school-name-en"
                    name="school_name_en"
                    autoComplete="organization"
                    type="text"
                    dir="ltr"
                    value={schoolNameEn}
                    onChange={(e) => setSchoolNameEn(e.target.value)}
                    placeholder={
                      isAr
                        ? `e.g. ${selectedCatalogItem.example_name_en}`
                        : `e.g. ${selectedCatalogItem.example_name_en}`
                    }
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-indigo-500 focus:outline-none dark:border-white/15 dark:bg-slate-950"
                  />
                </label>
              </div>

              {/* Subdomain Input Group (strict LTR, non-wrapping suffix) & Live Availability Pill */}
              <div className="space-y-2.5">
                <label htmlFor="reg-school-slug" className="block text-xs font-semibold text-slate-700 dark:text-slate-200">
                  {isAr ? "النطاق الفرعي المعزول (Subdomain)" : "Isolated Subdomain Address"}
                </label>
                <div
                  dir="ltr"
                  className="flex w-full items-stretch overflow-hidden rounded-xl border border-slate-300 bg-white focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-500/20 dark:border-white/15 dark:bg-slate-950"
                >
                  <span className="hidden items-center border-e border-slate-200 bg-slate-50 px-3 font-mono text-xs text-slate-500 whitespace-nowrap shrink-0 sm:inline-flex dark:border-white/10 dark:bg-slate-900 dark:text-slate-400">
                    https://
                  </span>
                  <input
                    id="reg-school-slug"
                    name="slug"
                    type="text"
                    dir="ltr"
                    value={slug}
                    onChange={(e) => setSlug(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ""))}
                    placeholder={selectedCatalogItem.example_slug}
                    className="min-w-0 flex-1 bg-transparent px-3.5 py-2.5 font-mono text-sm focus:outline-none"
                  />
                  <span
                    dir="ltr"
                    className="inline-flex items-center border-s border-slate-200 bg-slate-100 px-3.5 py-2.5 font-mono text-xs font-semibold text-slate-700 whitespace-nowrap shrink-0 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
                  >
                    .{NEXT_PLATFORM_BASE_DOMAIN}
                  </span>
                </div>

                {/* Live Availability Pill */}
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-200 bg-indigo-50/70 px-4 py-2.5 text-xs dark:border-indigo-500/30 dark:bg-indigo-500/10">
                  <div className="flex items-center gap-2 min-w-0">
                    <span
                      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-bold whitespace-nowrap shrink-0 ${
                        !slug.trim()
                          ? "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                          : slugStatus.checking
                            ? "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
                            : slugStatus.available
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                              : "bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-200"
                      }`}
                    >
                      {!slug.trim()
                        ? isAr
                          ? "معاينة الرابط"
                          : "URL Preview"
                        : slugStatus.checking
                          ? isAr
                            ? "جاري الفحص..."
                            : "Checking..."
                          : slugStatus.available
                            ? isAr
                              ? "متاح للتسجيل ✓"
                              : "Available ✓"
                            : isAr
                              ? "غير متاح"
                              : "Unavailable"}
                    </span>
                    <span className="truncate font-medium text-slate-600 dark:text-slate-300">
                      {!slug.trim()
                        ? isAr
                          ? `أدخل معرفاً فريداً ${selectedTerms.entityForAr}`
                          : `Enter a unique slug for your ${selectedTerms.entityName.toLowerCase()}`
                        : slugStatus.checking
                          ? isAr
                            ? "جاري التحقق من توفر المعرف..."
                            : "Checking live availability..."
                          : slugStatus.available
                            ? isAr
                              ? "جاهز للحجز الفوري"
                              : "Ready to reserve"
                            : (isAr ? slugStatus.messageAr : slugStatus.messageEn) || slugStatus.reason || ""}
                    </span>
                  </div>
                  <code
                    dir="ltr"
                    className="rounded-lg bg-white/90 px-2.5 py-1 font-mono text-[11px] font-bold text-indigo-700 whitespace-nowrap shrink-0 dark:bg-slate-900 dark:text-indigo-300"
                  >
                    {liveUrl}
                  </code>
                </div>
              </div>
            </div>
          )}

          {step === 2 && (
            <div className="space-y-6">
              <div>
                <h2 className="text-lg font-bold">
                  {isAr ? "الخطوة 2: القطاع والباقة" : "Step 2: Sector Governance & SaaS Plans"}
                </h2>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr
                    ? "اختر قطاع المنشأة التعليمية ليتم تكييف المعايير المحاسبية، نموذج التمويل، وضوابط الميزانية تلقائياً."
                    : "Choose your institutional sector to auto-configure accounting standards, funding model, and budget controls."}
                </p>
              </div>

              {/* 3 Visual Sector Cards */}
              <div
                role="radiogroup"
                aria-label={isAr ? "قطاع المنشأة" : "Institutional Sector"}
                className="grid gap-3 md:grid-cols-3"
              >
                {sectorCatalog.map((sec) => {
                  const active = sector === sec.code;
                  const tone =
                    sec.code === "PUBLIC"
                      ? active
                        ? "border-teal-500 bg-teal-50/80 ring-2 ring-teal-500/25 dark:border-teal-400 dark:bg-teal-500/15"
                        : "border-slate-200 hover:border-teal-300 dark:border-white/10"
                      : sec.code === "NON_PROFIT"
                        ? active
                          ? "border-amber-500 bg-amber-50/80 ring-2 ring-amber-500/25 dark:border-amber-400 dark:bg-amber-500/15"
                          : "border-slate-200 hover:border-amber-300 dark:border-white/10"
                        : active
                          ? "border-indigo-500 bg-indigo-50/80 ring-2 ring-indigo-500/25 dark:border-indigo-400 dark:bg-indigo-500/15"
                          : "border-slate-200 hover:border-indigo-300 dark:border-white/10";
                  const badgeTone =
                    sec.code === "PUBLIC"
                      ? "bg-teal-100 text-teal-800 dark:bg-teal-500/20 dark:text-teal-200"
                      : sec.code === "NON_PROFIT"
                        ? "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
                        : "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200";
                  return (
                    <button
                      key={sec.code}
                      type="button"
                      role="radio"
                      aria-checked={active}
                      onClick={() => setSector(sec.code)}
                      className={`flex flex-col justify-between rounded-xl border p-4 text-start transition ${tone}`}
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-extrabold ${badgeTone}`}>
                            {sec.code}
                          </span>
                          {active && (
                            <span className="text-xs font-extrabold text-indigo-600 dark:text-indigo-300">
                              ✓
                            </span>
                          )}
                        </div>
                        <div className="mt-2.5 text-sm font-extrabold text-slate-900 dark:text-white">
                          {isAr ? sec.label_ar : sec.label_en}
                        </div>
                        <p className="mt-1.5 text-[11px] leading-relaxed text-slate-600 dark:text-slate-300">
                          {isAr ? sec.description_ar : sec.description_en}
                        </p>
                      </div>
                    </button>
                  );
                })}
              </div>

              {/* Live Architecture Preview Box ("معاينة البنية التلقائية لنظامك") */}
              <div className="rounded-2xl border border-indigo-200/80 bg-gradient-to-br from-indigo-50/80 via-white to-teal-50/60 p-4 dark:border-indigo-500/30 dark:from-indigo-950/40 dark:via-slate-900 dark:to-teal-950/30">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="inline-flex h-6 w-6 items-center justify-center rounded-lg bg-indigo-600 text-xs font-bold text-white">
                      ⚡
                    </span>
                    <span className="text-xs font-extrabold text-slate-900 dark:text-white">
                      {isAr
                        ? "معاينة البنية التلقائية لنظامك"
                        : "Live Architecture Preview"}
                    </span>
                  </div>
                  <span className="rounded-full bg-white/90 px-2.5 py-0.5 text-[11px] font-bold text-indigo-700 ring-1 ring-indigo-200 dark:bg-slate-900 dark:text-indigo-300 dark:ring-indigo-500/30">
                    {isAr
                      ? `${selectedCatalogItem.label_ar} × ${sectorCatalog.find((s) => s.code === sector)?.short_ar || sector}`
                      : `${selectedCatalogItem.label_en} × ${sectorCatalog.find((s) => s.code === sector)?.short_en || sector}`}
                  </span>
                </div>

                <div className="mt-3 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                  <div className="rounded-xl border border-slate-200/80 bg-white/90 p-2.5 dark:border-white/10 dark:bg-slate-950/70">
                    <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">
                      {isAr ? "المعيار المحاسبي" : "Accounting Standard"}
                    </div>
                    <div className="mt-1 text-xs font-extrabold text-slate-900 dark:text-white">
                      {isAr
                        ? POLICY_LABELS.accounting_mode[livePolicyPreview.accounting_mode].ar
                        : POLICY_LABELS.accounting_mode[livePolicyPreview.accounting_mode].en}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200/80 bg-white/90 p-2.5 dark:border-white/10 dark:bg-slate-950/70">
                    <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">
                      {isAr ? "نموذج التمويل والملكية" : "Equity / Funding Model"}
                    </div>
                    <div className="mt-1 text-xs font-extrabold text-slate-900 dark:text-white">
                      {isAr
                        ? POLICY_LABELS.equity_module_mode[livePolicyPreview.equity_module_mode].ar
                        : POLICY_LABELS.equity_module_mode[livePolicyPreview.equity_module_mode].en}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200/80 bg-white/90 p-2.5 dark:border-white/10 dark:bg-slate-950/70">
                    <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">
                      {isAr ? "نمط الرسوم والفوترة" : "Billing Mode"}
                    </div>
                    <div className="mt-1 text-xs font-extrabold text-slate-900 dark:text-white">
                      {isAr
                        ? POLICY_LABELS.tuition_billing_mode[livePolicyPreview.tuition_billing_mode].ar
                        : POLICY_LABELS.tuition_billing_mode[livePolicyPreview.tuition_billing_mode].en}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200/80 bg-white/90 p-2.5 dark:border-white/10 dark:bg-slate-950/70">
                    <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">
                      {isAr ? "نمط البوابة الإلكترونية" : "Portal Mode"}
                    </div>
                    <div className="mt-1 text-xs font-extrabold text-slate-900 dark:text-white">
                      {isAr
                        ? POLICY_LABELS.portal_mode[livePolicyPreview.portal_mode].ar
                        : POLICY_LABELS.portal_mode[livePolicyPreview.portal_mode].en}
                    </div>
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-1.5">
                  <span className="text-[10px] font-bold text-slate-500">
                    {isAr ? "الوحدات المفعّلة تلقائياً:" : "Auto-enabled modules:"}
                  </span>
                  {WORKSPACE_MODULE_CATALOG.filter(
                    (m) => livePolicyPreview.default_enabled_modules[m.key],
                  ).map((m) => (
                    <span
                      key={m.key}
                      className="rounded-full bg-emerald-100/90 px-2 py-0.5 text-[10px] font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200"
                    >
                      ✓ {isAr ? m.label_ar : m.label_en}
                    </span>
                  ))}
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                      livePolicyPreview.budget_enforcement === "STRICT_ENCUMBRANCE_BLOCK"
                        ? "bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-200"
                        : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                    }`}
                  >
                    {isAr
                      ? POLICY_LABELS.budget_enforcement[livePolicyPreview.budget_enforcement].ar
                      : POLICY_LABELS.budget_enforcement[livePolicyPreview.budget_enforcement].en}
                  </span>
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
                      className={`rounded-xl border p-4 text-start transition ${
                        selectedPlan?.code === p.code
                          ? "border-indigo-500 bg-indigo-50/70 ring-2 ring-indigo-500/20 dark:bg-indigo-500/15"
                          : "border-slate-200 hover:border-indigo-300 dark:border-white/10"
                      }`}
                    >
                      <div className="text-sm font-bold">{isAr ? p.name_ar : p.name_en}</div>
                      <div className="mt-1 text-xl font-extrabold">${p.base_price}</div>
                      <div className="mt-1 text-[11px] text-slate-500">
                        ${p.price_per_student}/stu · ${p.price_per_teacher}/tchr
                      </div>
                      <div className="mt-2 flex flex-wrap gap-1 text-[10px] font-bold">
                        {p.allow_custom_domain && (
                          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200">
                            {isAr ? "نطاق مخصص" : "Custom Domain"}
                          </span>
                        )}
                        {p.allow_external_db && (
                          <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200">
                            {isAr ? "قاعدة بيانات خارجية" : "External DB"}
                          </span>
                        )}
                      </div>
                    </button>
                  ))}
                </div>
              )}

              <input
                id="reg-coupon-code"
                name="coupon_code"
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
                {isAr
                  ? "الخطوة 3: قاعدة البيانات والنطاق المخصص (اختياري)"
                  : "Step 3: Database Hosting & Optional Custom Domain"}
              </h2>
              <div className="grid gap-3 sm:grid-cols-2">
                <button
                  type="button"
                  onClick={() => setDbHostingMode("MANAGED_CLUSTER")}
                  className={`rounded-xl border p-4 text-start transition ${
                    dbHostingMode === "MANAGED_CLUSTER"
                      ? "border-indigo-500 bg-indigo-50/70 ring-2 ring-indigo-500/20 dark:bg-indigo-500/15"
                      : "border-slate-200 dark:border-white/10"
                  }`}
                >
                  <div className="text-sm font-bold">{isAr ? "PostgreSQL سحابي مُدار" : "Managed Cloud PostgreSQL"}</div>
                  <div className="mt-1 text-xs text-slate-500">
                    {isAr ? "معزول تلقائياً عبر PgBouncer" : "Automatic isolated cluster via PgBouncer"}
                  </div>
                </button>
                <button
                  type="button"
                  disabled={!selectedPlan?.allow_external_db}
                  onClick={() => setDbHostingMode("EXTERNAL_POSTGRES")}
                  className={`rounded-xl border p-4 text-start transition disabled:opacity-50 ${
                    dbHostingMode === "EXTERNAL_POSTGRES"
                      ? "border-indigo-500 bg-indigo-50/70 ring-2 ring-indigo-500/20 dark:bg-indigo-500/15"
                      : "border-slate-200 dark:border-white/10"
                  }`}
                >
                  <div className="text-sm font-bold">{isAr ? "خادم PostgreSQL خارجي" : "External PostgreSQL Host"}</div>
                  <div className="mt-1 text-xs text-slate-500">
                    {isAr ? "مع فحص TLS و PostgreSQL 16+" : "Live TLS & PostgreSQL 16+ readiness check"}
                  </div>
                </button>
              </div>

              {dbHostingMode === "EXTERNAL_POSTGRES" && (
                <div className="space-y-3 rounded-xl border border-slate-200 p-4 dark:border-white/10">
                  <div className="grid gap-3 sm:grid-cols-3">
                    <input
                      id="reg-ext-host"
                      name="ext_db_host"
                      dir="ltr"
                      value={extHost}
                      onChange={(e) => setExtHost(e.target.value)}
                      placeholder="pg.institution.edu.ye"
                      className="rounded-lg border px-3 py-2 text-xs sm:col-span-2 dark:bg-slate-950"
                    />
                    <input
                      id="reg-ext-port"
                      name="ext_db_port"
                      type="number"
                      value={extPort}
                      onChange={(e) => setExtPort(Number(e.target.value) || 5432)}
                      className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950"
                    />
                    <input
                      id="reg-ext-db-name"
                      name="ext_db_name"
                      dir="ltr"
                      value={extDbName}
                      onChange={(e) => setExtDbName(e.target.value)}
                      placeholder="tenant_db"
                      className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950"
                    />
                    <input
                      id="reg-ext-db-user"
                      name="ext_db_user"
                      dir="ltr"
                      value={extUser}
                      onChange={(e) => setExtUser(e.target.value)}
                      placeholder="db_user"
                      className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950"
                    />
                    <input
                      id="reg-ext-db-password"
                      name="ext_db_password"
                      autoComplete="new-password"
                      type="password"
                      value={extPassword}
                      onChange={(e) => setExtPassword(e.target.value)}
                      placeholder="Password"
                      className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950"
                    />
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <select
                      id="reg-ext-ssl-mode"
                      name="ext_db_ssl_mode"
                      value={extSslMode}
                      onChange={(e) => setExtSslMode(e.target.value as "require" | "verify-full")}
                      className="rounded-lg border px-3 py-1.5 text-xs dark:bg-slate-950"
                    >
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
                  {probeMsg && <div className="text-xs font-semibold text-emerald-700 dark:text-emerald-300">{probeMsg}</div>}
                  {probeErr && <div className="text-xs font-semibold text-rose-600 dark:text-rose-300">{probeErr}</div>}
                </div>
              )}

              {selectedPlan?.allow_custom_domain && (
                <div className="space-y-2 border-t border-slate-200 pt-4 dark:border-white/10">
                  <label htmlFor="reg-custom-domain" className="block text-xs font-bold">{isAr ? "النطاق المخصص (اختياري)" : "Optional Custom Domain"}</label>
                  <input
                    id="reg-custom-domain"
                    name="custom_domain"
                    type="text"
                    dir="ltr"
                    value={customDomain}
                    onChange={(e) => setCustomDomain(e.target.value)}
                    placeholder="erp.institution.edu.ye"
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 font-mono text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                  {domainCheck?.valid && (
                    <div
                      className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-3 font-mono text-[11px] dark:border-indigo-500/30 dark:bg-indigo-500/10"
                      dir="ltr"
                    >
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
              <div>
                <h2 className="text-lg font-bold">
                  {requireOtp
                    ? isAr
                      ? "الخطوة 4: حساب المدير والتحقق OTP والتشغيل"
                      : "Step 4: Admin Account, OTP & Provisioning"
                    : isAr
                      ? "الخطوة 4: حساب المدير والتشغيل"
                      : "Step 4: Admin Account & Provisioning"}
                </h2>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr
                    ? `سيتم إنشاء حساب ${selectedTerms.leaderTitle} بصلاحيات الإدارة الكاملة للمنشأة.`
                    : `Creates the primary ${selectedTerms.leaderTitle} account with full administrative access.`}
                </p>
              </div>

              {!regToken ? (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    void handleSubmitRegistration(
                      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
                        ? crypto.randomUUID()
                        : `${Date.now()}`,
                    );
                  }}
                  className="space-y-3"
                >
                  <DraftStatusBar
                    isAr={isAr}
                    hasRestoredDraft={regDraft.hasRestoredDraft}
                    isDirty={regDraft.isDirty}
                    lastSavedAt={regDraft.lastSavedAt}
                    onReset={() => {
                      regDraft.clearDraft(initialRegDraft);
                      setExtPassword("");
                      setAdminPassword("");
                    }}
                  />
                  <div className="grid gap-3 sm:grid-cols-2">
                    <input
                      id="reg-admin-name-ar"
                      name="admin_name_ar"
                      autoComplete="name"
                      dir="rtl"
                      value={adminNameAr}
                      onChange={(e) => setAdminNameAr(e.target.value)}
                      placeholder={isAr ? `اسم ${selectedTerms.leaderTitle} (عربي)` : "Admin Full Name (Arabic)"}
                      className="rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm dark:border-white/15 dark:bg-slate-950"
                    />
                    <input
                      id="reg-admin-name-en"
                      name="admin_name_en"
                      autoComplete="name"
                      dir="ltr"
                      value={adminNameEn}
                      onChange={(e) => setAdminNameEn(e.target.value)}
                      placeholder={isAr ? "اسم المدير بالإنجليزية" : `${selectedTerms.leaderTitle} Name (EN)`}
                      className="rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm dark:border-white/15 dark:bg-slate-950"
                    />
                    <input
                      id="reg-admin-email"
                      name="admin_email"
                      autoComplete="email"
                      type="email"
                      dir="ltr"
                      value={adminEmail}
                      onChange={(e) => setAdminEmail(e.target.value)}
                      placeholder={selectedTerms.adminEmailPlaceholder}
                      className="rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm dark:border-white/15 dark:bg-slate-950"
                    />
                    <input
                      id="reg-admin-phone"
                      name="admin_phone"
                      autoComplete="tel"
                      type="tel"
                      dir="ltr"
                      value={adminPhone}
                      onChange={(e) => setAdminPhone(e.target.value)}
                      placeholder="+967 771 234 567"
                      className="rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm dark:border-white/15 dark:bg-slate-950"
                    />
                  </div>
                  <input
                    id="reg-admin-password"
                    name="admin_password"
                    autoComplete="new-password"
                    type="password"
                    value={adminPassword}
                    onChange={(e) => setAdminPassword(e.target.value)}
                    placeholder={
                      isAr
                        ? "كلمة المرور (8+ أحرف مع حرف كبير وصغير ورقم ورمز مثل !@#)"
                        : "Strong Password (8+ chars, Upper, lower, digit, symbol)"
                    }
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                  <NextActionButton type="submit" pill>
                    {requireOtp
                      ? isAr
                        ? "إرسال رمز التحقق OTP"
                        : "Register & Send OTP"
                      : isAr
                        ? "إنشاء وتشغيل النظام التعليمي"
                        : "Create & Launch Workspace"}
                  </NextActionButton>
                </form>
              ) : provIdx < 0 && requireOtp ? (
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
                    <input
                      id="reg-otp-code"
                      name="otp_code"
                      autoComplete="one-time-code"
                      dir="ltr"
                      value={otpInput}
                      onChange={(e) => setOtpInput(e.target.value)}
                      placeholder="123456"
                      className="w-40 rounded-xl border px-3 py-2 font-mono text-sm dark:bg-slate-950"
                    />
                    <NextActionButton pill onAction={handleVerifyOtp}>
                      {isAr ? "تأكيد والتجهيز" : "Verify & Provision"}
                    </NextActionButton>
                  </div>
                </div>
              ) : (
                <div className="space-y-4 rounded-xl border border-emerald-200 bg-emerald-50/70 p-5 dark:border-emerald-500/30 dark:bg-emerald-500/10">
                  <div className="flex items-center justify-between text-sm font-bold">
                    <span>
                      {isAr
                        ? PROVISIONING_MILESTONES[Math.max(0, provIdx)].ar
                        : PROVISIONING_MILESTONES[Math.max(0, provIdx)].en}
                      {provStepLabel && !isComplete ? ` (${provStepLabel})` : ""}
                    </span>
                    <span>{provPercent || PROVISIONING_MILESTONES[Math.max(0, provIdx)].pct}%</span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                    <div
                      className="h-full bg-emerald-500 transition-all duration-300"
                      style={{ width: `${provPercent || PROVISIONING_MILESTONES[Math.max(0, provIdx)].pct}%` }}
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
                          className="rounded-full bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:opacity-90"
                        >
                          {isAr ? `فتح ${selectedTerms.dashboardSubtitle}` : `Open ${selectedTerms.dashboardSubtitle}`}
                        </a>
                        <a
                          href={liveUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="rounded-full border border-indigo-600 px-4 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-50 dark:text-indigo-300 dark:hover:bg-indigo-500/10"
                        >
                          {selectedTerms.publicSiteLabel}
                        </a>
                      </div>
                      {serverDnsInstructions && (
                        <pre
                          dir="ltr"
                          className="mt-3 w-full overflow-x-auto rounded-lg bg-slate-900 p-3 font-mono text-[11px] text-emerald-300"
                        >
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
                  onClick={() => goToStep(Math.max(1, step - 1) as 1 | 2 | 3 | 4)}
                  className="rounded-full border border-slate-300 px-4 py-2 text-xs font-semibold hover:bg-slate-100 dark:border-white/15 dark:hover:bg-slate-800"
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
                  className="rounded-full bg-indigo-600 px-5 py-2 text-xs font-bold text-white hover:opacity-90"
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
