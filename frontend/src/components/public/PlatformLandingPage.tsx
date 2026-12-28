"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  SECTOR_CATALOG,
  SUPER_ADMIN_SECTOR_FILTER_OPTIONS,
  getSectorPortalMeta,
  normalizeInstitutionType,
  normalizeSectorType,
  type CanonicalInstitutionType,
} from "@/lib/institutionTerms";
import { NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import PanoramicDeckLanding from "@/components/shared/PanoramicDeckLanding";
import { usePwaInstallPrompt } from "@/lib/usePwaInstall";
import { PwaInstallDialog } from "@/components/shared/PwaInstallDialog";
import type { NextLandingMotionConfig } from "@/lib/phaseE91LandingMotionApi";
import type { NextSaasPlan } from "@/lib/phaseE10CommercialApi";

interface PublicInstitutionCard {
  id: string;
  slug: string;
  custom_domain: string | null;
  portal_url: string;
  name_ar: string;
  name_en: string;
  brand_name_ar: string;
  brand_name_en: string;
  institution_type: string;
  institution_sector: string;
  logo_light_url?: string | null;
  primary_color?: string | null;
}

interface PlatformLandingPageProps {
  platformNameEn?: string;
  platformNameAr?: string;
  logoLightUrl?: string | null;
  motionConfig: NextLandingMotionConfig;
}

const CAPABILITIES = [
  {
    num: "01.",
    titleEn: "Database-per-Tenant Isolation",
    titleAr: "عزل كامل بقواعد بيانات مستقلة",
    bodyEn:
      "Every educational institution runs in an isolated PostgreSQL database behind PgBouncer with external DB wizard and AES-256 GFS backups.",
    bodyAr:
      "كل منشأة تعليمية تعمل بقاعدة بيانات PostgreSQL مستقلة عبر PgBouncer مع دعم الخوادم الخارجية والنسخ الاحتياطي المشفر.",
  },
  {
    num: "02.",
    titleEn: "Online Learning & Live Jitsi",
    titleAr: "التعليم الإلكتروني وفصول Jitsi",
    bodyEn:
      "Unified LMS courses, SCORM modules, live Jitsi classrooms, and proctored remote exams synced directly to gradebooks.",
    bodyAr:
      "مقررات تفاعلية وفصول Jitsi مرئية مباشرة واختبارات عن بُعد بمراقبة ذكية متصلة بسجل الدرجات.",
  },
  {
    num: "03.",
    titleEn: "Gemini & Ollama AI Copilot",
    titleAr: "المساعد الذكي عبر Gemini و Ollama",
    bodyEn:
      "Governed AI assistance across finance, curricula, and governance where every mutation routes through multi-stage approvals.",
    bodyAr:
      "مساعدة ذكية محكومة بمسارات اعتماد للمالية والمناهج والحوكمة مع تسجيل كامل في سجل التدقيق.",
  },
  {
    num: "04.",
    isOfflineCard: true,
    titleEn: "Offline Campus Edge",
    titleAr: "التشغيل المحلي بدون إنترنت",
    bodyEn:
      "Uninterrupted attendance, canteen POS, and grading on Android, Windows, and PWA campus nodes with signed cloud delta sync.",
    bodyAr:
      "استمرارية تسجيل الحضور والمقصف والدرجات عبر تطبيقات الأندرويد والويندوز وتطبيق الويب التقدمي PWA مع مزامنة سحابية آمنة.",
  },
];

export default function PlatformLandingPage({
  platformNameEn = "EduCloud ERP",
  platformNameAr = "سحابة التعليم المؤسسي",
  logoLightUrl,
  motionConfig,
}: PlatformLandingPageProps) {
  const { locale, dir, isAr, toggleLocale } = useLocale();
  const title = isAr ? platformNameAr : platformNameEn;
  const [plans, setPlans] = useState<NextSaasPlan[]>([]);
  const [plansLoading, setPlansLoading] = useState(true);
  const [institutions, setInstitutions] = useState<PublicInstitutionCard[]>([]);
  const [directoryLoading, setDirectoryLoading] = useState(true);
  const [directorySectorFilter, setDirectorySectorFilter] = useState<"" | CanonicalInstitutionType>("");
  const [directorySearch, setDirectorySearch] = useState("");
  const pwa = usePwaInstallPrompt();

  useEffect(() => {
    let active = true;
    clientApiFetch<NextSaasPlan[] | { plans?: NextSaasPlan[] }>("/api/v1/public/onboarding/plans", { locale })
      .then((res) => {
        if (!active) return;
        const rows = Array.isArray(res) ? res : Array.isArray(res?.plans) ? res.plans : [];
        setPlans(rows);
      })
      .catch(() => {
        if (active) setPlans([]);
      })
      .finally(() => {
        if (active) setPlansLoading(false);
      });

    clientApiFetch<{ institutions?: PublicInstitutionCard[] }>("/api/v1/platform/directory", { locale })
      .then((res) => {
        if (!active) return;
        setInstitutions(Array.isArray(res?.institutions) ? res.institutions : []);
      })
      .catch(() => {
        if (active) setInstitutions([]);
      })
      .finally(() => {
        if (active) setDirectoryLoading(false);
      });

    return () => {
      active = false;
    };
  }, [locale]);

  const filteredInstitutions = useMemo(() => {
    const q = directorySearch.trim().toLowerCase();
    return institutions.filter((inst) => {
      if (
        directorySectorFilter &&
        normalizeInstitutionType(inst.institution_type) !== directorySectorFilter
      ) {
        return false;
      }
      if (!q) return true;
      return (
        inst.slug.toLowerCase().includes(q) ||
        inst.brand_name_ar.toLowerCase().includes(q) ||
        inst.brand_name_en.toLowerCase().includes(q) ||
        inst.name_ar.toLowerCase().includes(q) ||
        inst.name_en.toLowerCase().includes(q) ||
        (inst.custom_domain || "").toLowerCase().includes(q)
      );
    });
  }, [institutions, directorySectorFilter, directorySearch]);

  return (
    <div dir={dir} data-landing-scope="platform" className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur dark:border-white/10 dark:bg-slate-900/90">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-6 py-4">
          <Link
            href="/"
            className="flex shrink-0 items-center gap-3 whitespace-nowrap text-lg font-bold tracking-tight text-slate-900 dark:text-white"
          >
            <img
              src={
                logoLightUrl &&
                (logoLightUrl.startsWith("/media/platform/branding/") ||
                  logoLightUrl.startsWith("/brand/")) &&
                !logoLightUrl.endsWith("/logo-light.svg")
                  ? logoLightUrl
                  : "/brand/eduerp-logo-128.png"
              }
              alt={title}
              referrerPolicy="no-referrer"
              className="h-9 w-9 shrink-0 rounded-lg object-contain"
            />
            <span>{title}</span>
          </Link>

          <nav className="hidden items-center gap-6 text-sm font-medium text-slate-600 dark:text-slate-300 lg:flex">
            <a href="#institutions" className="whitespace-nowrap hover:text-slate-900 dark:hover:text-white">
              {isAr ? "دليل المؤسسات" : "Institutions"}
            </a>
            <a href="#capabilities" className="whitespace-nowrap hover:text-slate-900 dark:hover:text-white">
              {isAr ? "القدرات" : "Capabilities"}
            </a>
            <a href="#pricing" className="whitespace-nowrap hover:text-slate-900 dark:hover:text-white">
              {isAr ? "الباقات والأسعار" : "Plans & Pricing"}
            </a>
            <Link href="/verify" className="whitespace-nowrap font-semibold text-emerald-700 hover:text-emerald-900 dark:text-emerald-400">
              {isAr ? "التحقق من الشهادات" : "Verify Certificate"}
            </Link>
            <Link href="/downloads" className="whitespace-nowrap font-semibold text-indigo-600 hover:text-indigo-800 dark:text-indigo-400">
              {isAr ? "مركز التحميل" : "Downloads"}
            </Link>
            <button
              type="button"
              onClick={toggleLocale}
              className="whitespace-nowrap text-slate-700 hover:underline dark:text-slate-200"
            >
              {isAr ? "English" : "العربية"}
            </button>
          </nav>

          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-700 dark:border-white/15 dark:text-slate-200 lg:hidden"
            >
              {isAr ? "EN" : "ع"}
            </button>
            <NextThemeSwitcher compact />
            <Link
              href="/login"
              className="shrink-0 whitespace-nowrap rounded-full border border-slate-300 px-4 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-100 dark:border-white/15 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {isAr ? "تسجيل الدخول" : "Sign In"}
            </Link>
            <Link
              href="/register-school"
              className="shrink-0 whitespace-nowrap rounded-full bg-indigo-600 px-4 py-2 text-xs font-semibold text-white transition hover:opacity-90"
            >
              {isAr ? "تسجيل منشأة تعليمية" : "Register Institution"}
            </Link>
          </div>
        </div>
      </header>

      <PanoramicDeckLanding
        config={motionConfig}
        locale={locale}
        scope="platform"
        secondaryCta={{
          labelEn: "Register Educational Institution",
          labelAr: "تسجيل منشأة تعليمية",
          href: "/register-school",
        }}
      />

      <section className="border-b border-slate-200 bg-white py-10 dark:border-white/10 dark:bg-slate-900">
        <div className="mx-auto grid max-w-7xl grid-cols-2 gap-6 px-6 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 dark:border-white/10 dark:bg-slate-800/60">
            <div className="text-2xl font-extrabold tabular-nums">100%</div>
            <div className="mt-1 text-xs font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "عزل قواعد البيانات لكل منشأة" : "Database-per-Tenant Isolation"}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 dark:border-white/10 dark:bg-slate-800/60">
            <div className="text-2xl font-extrabold tabular-nums">27+</div>
            <div className="mt-1 text-xs font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "وحدة ERP وتعليم إلكتروني" : "ERP & Online Learning Modules"}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 dark:border-white/10 dark:bg-slate-800/60">
            <div className="text-2xl font-extrabold tabular-nums">
              <span dir="ltr" className="inline-block">.apk / .exe / PWA</span>
            </div>
            <div className="mt-1 text-xs font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "مزامنة محلية بدون إنترنت" : "Offline Campus Edge Sync"}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 dark:border-white/10 dark:bg-slate-800/60">
            <div className="text-2xl font-extrabold tabular-nums">
              <span dir="ltr" className="inline-block">RTL / LTR</span>
            </div>
            <div className="mt-1 text-xs font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "عربي وإنجليزي متكامل" : "Full Arabic & English Parity"}
            </div>
          </div>
        </div>
      </section>

      {/* Live Public Educational Institutions Directory Showcase */}
      <section id="institutions" className="border-b border-slate-200 bg-slate-50 py-14 dark:border-white/10 dark:bg-slate-950">
        <div className="mx-auto max-w-7xl px-6">
          <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 className="text-2xl font-extrabold">
                {isAr ? "دليل المؤسسات التعليمية النشطة" : "Live Educational Institutions Directory"}
              </h2>
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
                {isAr
                  ? "جامعات وكليات ومدارس ومعاهد وروضات تعمل على بنية معزولة مستقلة عبر السحابة التعليمية."
                  : "Universities, K-12 schools, training institutes, and nurseries running on isolated institutional portals."}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="search"
                value={directorySearch}
                onChange={(e) => setDirectorySearch(e.target.value)}
                placeholder={
                  isAr
                    ? "بحث باسم المؤسسة (جامعة، مدرسة، معهد، روضة) أو النطاق الفرعي..."
                    : "Search institution name (university, school, institute, nursery) or subdomain..."
                }
                className="w-72 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs text-slate-800 outline-none focus:border-indigo-500 dark:border-white/15 dark:bg-slate-900 dark:text-slate-100"
              />
              <select
                aria-label={isAr ? "تصفية الدليل حسب القطاع التعليمي" : "Filter directory by educational sector"}
                value={directorySectorFilter}
                onChange={(e) =>
                  setDirectorySectorFilter(e.target.value as "" | CanonicalInstitutionType)
                }
                className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 outline-none focus:border-indigo-500 dark:border-white/15 dark:bg-slate-900 dark:text-slate-200"
              >
                {SUPER_ADMIN_SECTOR_FILTER_OPTIONS.map((opt) => (
                  <option key={opt.value || "ALL"} value={opt.value}>
                    {isAr ? opt.labelAr : opt.labelEn}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {directoryLoading ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
              {isAr ? "جاري تحميل دليل المؤسسات التعليمية..." : "Loading educational institutions directory..."}
            </div>
          ) : filteredInstitutions.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-xs text-slate-500 dark:border-white/15 dark:bg-slate-900">
              {isAr
                ? "لا توجد مؤسسات مطابقة لخيارات البحث الحالية."
                : "No institutions match the current filter."}
            </div>
          ) : (
            <div className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
              {filteredInstitutions.map((inst) => {
                const portalMeta = getSectorPortalMeta(inst.institution_type);
                const sectorMeta = SECTOR_CATALOG.find(
                  (s) => s.code === normalizeSectorType(inst.institution_sector),
                );
                return (
                  <article
                    key={inst.id}
                    className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-xs transition hover:border-indigo-300 dark:border-white/10 dark:bg-slate-900 dark:hover:border-indigo-500/40"
                  >
                    <div className="space-y-3">
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex items-center gap-3">
                          <img
                            src={inst.logo_light_url || "/brand/eduerp-logo.png"}
                            alt={isAr ? inst.brand_name_ar : inst.brand_name_en}
                            referrerPolicy="no-referrer"
                            className="h-11 w-11 shrink-0 rounded-xl border border-slate-200 bg-slate-50 object-contain p-1 dark:border-white/10 dark:bg-slate-800"
                          />
                          <div>
                            <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                              {isAr ? inst.brand_name_ar : inst.brand_name_en}
                            </h3>
                            <div className="text-[11px] text-slate-500 dark:text-slate-400">
                              {isAr ? inst.brand_name_en : inst.brand_name_ar}
                            </div>
                          </div>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${portalMeta.badgeClass}`}>
                          {portalMeta.icon} {isAr ? portalMeta.badgeAr : portalMeta.badgeEn}
                        </span>
                        {sectorMeta && (
                          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[10px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                            {isAr ? sectorMeta.short_ar : sectorMeta.short_en}
                          </span>
                        )}
                      </div>

                      <div dir="ltr" className="truncate font-mono text-[11px] text-slate-500 dark:text-slate-400">
                        {inst.custom_domain || `${inst.slug}.edu-ye.online`}
                      </div>
                    </div>

                    <a
                      href={inst.portal_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      style={{ backgroundColor: inst.primary_color || "#1E3A8A" }}
                      className="mt-5 inline-flex items-center justify-center gap-1.5 rounded-xl px-4 py-2.5 text-xs font-bold text-white transition hover:opacity-90"
                    >
                      <span>{isAr ? `${portalMeta.portalButtonAr} ↗` : `${portalMeta.icon} ${portalMeta.portalButtonEn} ↗`}</span>
                    </a>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </section>

      <section id="capabilities" className="mx-auto max-w-7xl px-6 py-16">
        <div className="grid gap-6 md:grid-cols-2">
          {CAPABILITIES.map((cap) => (
            <article key={cap.num} className="flex flex-col justify-between space-y-3 rounded-2xl border border-slate-200 bg-white p-6 dark:border-white/10 dark:bg-slate-900">
              <div className="space-y-2.5">
                <div className="font-mono text-xs font-bold text-indigo-500">{cap.num}</div>
                <h2 className="text-lg font-bold">
                  {isAr ? cap.titleAr : cap.titleEn}
                  {cap.isOfflineCard && (
                    <>
                      {" "}
                      <span dir="ltr" className="inline-block">
                        (.apk / .exe / PWA)
                      </span>
                    </>
                  )}
                </h2>
                <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                  {isAr ? cap.bodyAr : cap.bodyEn}
                </p>
              </div>

              {cap.isOfflineCard && (
                <div className="flex flex-wrap items-center gap-2.5 pt-2">
                  <Link
                    href="/downloads"
                    className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-bold text-white transition hover:bg-indigo-700"
                  >
                    <span>
                      {isAr
                        ? "📥 مركز التحميل والتشغيل المحلي (/downloads)"
                        : "📥 Downloads & Local Edge Hub (/downloads)"}
                    </span>
                  </Link>
                  <button
                    type="button"
                    onClick={() => void pwa.promptInstall()}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2 text-xs font-bold text-emerald-800 transition hover:bg-emerald-100 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
                  >
                    <span>
                      {pwa.isInstalled
                        ? isAr
                          ? "✅ مثبّت كتطبيق (PWA)"
                          : "✅ Installed as PWA"
                        : isAr
                          ? "📲 تثبيت فوري على الجهاز (PWA)"
                          : "📲 Instant Device Install (PWA)"}
                    </span>
                  </button>
                </div>
              )}
            </article>
          ))}
        </div>
      </section>

      {/* Live SaaS Plans from Control Plane DB */}
      <section id="pricing" className="border-t border-slate-200 bg-white py-16 dark:border-white/10 dark:bg-slate-900">
        <div className="mx-auto max-w-7xl px-6">
          <div className="mb-10 flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 className="text-2xl font-extrabold">
                {isAr ? "باقات الاشتراك السحابي للمنشآت التعليمية" : "Live Institutional SaaS Plans"}
              </h2>
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
                {isAr
                  ? "إطلاق نظامك التعليمي المعزول للمدارس والجامعات والمعاهد بأسعار شفافة وفترة تجريبية مجانية."
                  : "Launch your isolated institutional ERP for schools, universities, and institutes with free trial provisioning."}
              </p>
            </div>
            <Link
              href="/register-school"
              className="rounded-full bg-indigo-600 px-5 py-2.5 text-xs font-bold text-white hover:opacity-90"
            >
              {isAr ? "ابدأ التسجيل الذاتي" : "Start Self-Registration"}
            </Link>
          </div>

          {plansLoading ? (
            <div className="rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-500 dark:border-white/10">
              {isAr ? "جاري تحميل الباقات المتاحة..." : "Loading available plans..."}
            </div>
          ) : plans.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500 dark:border-white/15">
              {isAr ? "لا توجد باقات مفعّلة حالياً." : "No active SaaS plans are published yet."}
            </div>
          ) : (
            <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-4">
              {plans.map((p) => (
                <div
                  key={p.id}
                  className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-slate-50 p-6 dark:border-white/10 dark:bg-slate-950"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-bold text-indigo-600 dark:text-indigo-400">
                        {p.code}
                      </span>
                      <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[10px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        {p.billing_cycle}
                      </span>
                    </div>
                    <h3 className="mt-2 text-base font-bold">{isAr ? p.name_ar : p.name_en}</h3>
                    <div className="mt-3 text-3xl font-extrabold tabular-nums">
                      ${Number(p.base_price).toLocaleString()}
                      <span className="ms-1 text-xs font-medium text-slate-500">{p.currency_code}</span>
                    </div>
                    <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                      {isAr ? p.description_ar : p.description_en}
                    </p>
                    <ul className="mt-4 space-y-1.5 text-xs text-slate-700 dark:text-slate-300">
                      <li>• {p.included_students.toLocaleString()} {isAr ? "طالب مشمول" : "included students"}</li>
                      <li>• {p.included_teachers.toLocaleString()} {isAr ? "معلم مشمول" : "included teachers"}</li>
                      <li>• {Math.round(p.storage_quota_mb / 1024)} GB {isAr ? "تخزين سحابي" : "cloud storage"}</li>
                      {p.allow_custom_domain && <li>• {isAr ? "نطاق مخصص مع TLS" : "Custom Domain + TLS"}</li>}
                      {p.allow_external_db && <li>• {isAr ? "قاعدة بيانات PostgreSQL خارجية" : "External PostgreSQL DB"}</li>}
                      {p.hide_platform_branding && <li>• {isAr ? "هوية بيضاء كاملة" : "Full White-Label"}</li>}
                    </ul>
                  </div>
                  <Link
                    href={`/register-school?plan=${encodeURIComponent(p.code)}`}
                    className="mt-6 block rounded-xl bg-indigo-600 px-4 py-2.5 text-center text-xs font-bold text-white transition hover:opacity-90"
                  >
                    {isAr ? `اختيار الباقة (${p.trial_days} يوم تجربة)` : `Choose Plan (${p.trial_days}-day trial)`}
                  </Link>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>

      <footer className="border-t border-slate-200 bg-white px-6 py-10 dark:border-white/10 dark:bg-slate-900">
        <div className="mx-auto flex max-w-7xl flex-col justify-between gap-4 text-xs text-slate-500 sm:flex-row sm:items-center">
          <div suppressHydrationWarning>
            © {new Date().getFullYear()} {title} (<span dir="ltr" className="inline-block">edu-ye.online</span>)
          </div>
          <div className="flex flex-wrap items-center gap-4">
            <Link href="/downloads" className="font-semibold text-indigo-600 hover:underline dark:text-indigo-400">
              {isAr ? "مركز التحميل" : "Downloads Hub"}
            </Link>
            <Link href="/verify" className="hover:underline">
              {isAr ? "التحقق من الشهادات" : "Verify Certificate"}
            </Link>
            <Link href="/login" className="hover:underline">
              {isAr ? "تسجيل الدخول" : "Sign In"}
            </Link>
            <Link href="/register-school" className="hover:underline">
              {isAr ? "تسجيل منشأة تعليمية" : "Register Institution"}
            </Link>
            <Link href="/super-admin" className="hover:underline">
              {isAr ? "إدارة المنصة" : "Super Admin"}
            </Link>
          </div>
        </div>
      </footer>

      <PwaInstallDialog
        open={pwa.instructionsOpen}
        onClose={() => pwa.setInstructionsOpen(false)}
        os={pwa.os}
        canNativePrompt={pwa.canNativePrompt}
        isInstalled={pwa.isInstalled}
        onTriggerNative={() => void pwa.promptInstall()}
      />
    </div>
  );
}
