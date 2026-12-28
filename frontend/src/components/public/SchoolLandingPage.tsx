"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch, sanitizePublicAssetUrl, type LandingSection, type SchoolLandingData } from "@/lib/api";
import { useLocale, type SchoolBranding } from "@/lib/i18n";
import { NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import PanoramicDeckLanding from "@/components/shared/PanoramicDeckLanding";
import {
  buildDefaultNextTenantDeck,
  type NextLandingMotionConfig,
} from "@/lib/phaseE91LandingMotionApi";

export type { LandingSection };

export interface SchoolLandingProps {
  locale?: "ar" | "en";
  brand?: Pick<
    SchoolBranding,
    | "slug"
    | "brand_name_en"
    | "brand_name_ar"
    | "logo_light_url"
    | "login_banner_url"
    | "primary_color"
    | "secondary_color"
    | "accent_color"
    | "hide_platform_branding"
  >;
  page: SchoolLandingData;
  motionConfig?: NextLandingMotionConfig;
}

interface LiveStageProgram {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  level_type?: string;
}

export default function SchoolLandingPage({
  locale: propLocale,
  brand: propBrand,
  page,
  motionConfig,
}: SchoolLandingProps) {
  const ctx = useLocale();
  const locale = propLocale ?? ctx.locale;
  const brand = propBrand ?? ctx.brand;
  const isAr = locale === "ar";
  const dir = isAr ? "rtl" : "ltr";

  const schoolName = isAr ? brand.brand_name_ar : brand.brand_name_en;
  const aboutText = isAr ? page.about_ar : page.about_en;
  const addressText = isAr
    ? page.contact_json?.address_ar
    : page.contact_json?.address_en;
  const rawLogo =
    brand.logo_light_url &&
    !brand.logo_light_url.endsWith("/default-school-logo.svg") &&
    !brand.logo_light_url.endsWith("/logo-light.svg")
      ? brand.logo_light_url
      : "/brand/eduerp-logo.png";
  const safeLogoUrl = sanitizePublicAssetUrl(rawLogo) || "/brand/eduerp-logo.png";
  const resolvedMotionConfig =
    motionConfig ??
    buildDefaultNextTenantDeck(
      brand.slug || "school",
      brand.brand_name_en,
      brand.brand_name_ar,
    );

  const [livePrograms, setLivePrograms] = useState<LiveStageProgram[]>([]);

  useEffect(() => {
    let active = true;
    clientApiFetch<{ programs?: LiveStageProgram[] }>("/api/v1/public/admissions/catalog", { locale })
      .then((res) => {
        if (active && Array.isArray(res?.programs)) {
          setLivePrograms(res.programs.slice(0, 12));
        }
      })
      .catch(() => {
        // graceful fallback
      });
    return () => {
      active = false;
    };
  }, [locale]);

  return (
    <div dir={dir} data-landing-scope="tenant" className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Frosted-Glass RTL/LTR Top Navigation */}
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/85 backdrop-blur-md dark:border-white/10 dark:bg-slate-900/85">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-6 px-6 py-4">
          <Link
            href="/"
            style={{ color: "var(--brand-primary)" }}
            className="flex shrink-0 items-center gap-3 whitespace-nowrap text-lg font-extrabold tracking-tight"
          >
            {safeLogoUrl && (
              <img
                src={safeLogoUrl}
                alt={schoolName}
                referrerPolicy="no-referrer"
                onError={(e) => {
                  const img = e.currentTarget;
                  if (!img.dataset.fallback) {
                    img.dataset.fallback = "1";
                    img.src = "/brand/eduerp-logo-128.png";
                  }
                }}
                className="h-9 w-auto rounded-lg object-contain"
              />
            )}
            <span>{schoolName}</span>
          </Link>

          <nav
            aria-label={isAr ? "التنقل الرئيسي" : "Primary navigation"}
            className="hidden items-center gap-6 text-sm font-semibold text-slate-600 dark:text-slate-300 md:flex"
          >
            <a href="#about" className="whitespace-nowrap hover:text-slate-900 dark:hover:text-white">
              {isAr ? "عن المؤسسة" : "About"}
            </a>
            <a href="#stages" className="whitespace-nowrap hover:text-slate-900 dark:hover:text-white">
              {isAr ? "المراحل والبرامج" : "Stages & Programs"}
            </a>
            {page.admissions_open && (
              <Link href="/apply" className="whitespace-nowrap font-bold text-indigo-600 hover:underline dark:text-indigo-400">
                {isAr ? "التقديم الإلكتروني" : "Apply Online"}
              </Link>
            )}
            <Link href="/verify" className="whitespace-nowrap text-emerald-700 hover:underline dark:text-emerald-400">
              {isAr ? "التحقق من الشهادات" : "Verify"}
            </Link>
            <Link href="/portal" className="whitespace-nowrap hover:text-slate-900 dark:hover:text-white">
              {isAr ? "بوابة الأسرة" : "Family Portal"}
            </Link>
            <button
              type="button"
              onClick={ctx.toggleLocale}
              className="whitespace-nowrap text-slate-700 underline-offset-4 hover:underline dark:text-slate-200"
            >
              {isAr ? "English" : "العربية"}
            </button>
          </nav>

          <div className="flex shrink-0 items-center gap-2">
            <NextThemeSwitcher compact />
            {page.admissions_open && (
              <Link
                href="/apply"
                className="hidden shrink-0 whitespace-nowrap rounded-full border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-bold text-indigo-700 transition hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300 sm:inline-flex"
              >
                {isAr ? "التسجيل الإلكتروني" : "Apply Now"}
              </Link>
            )}
            <Link
              href="/login"
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="shrink-0 whitespace-nowrap rounded-full px-4 py-2 text-xs font-bold text-white shadow-sm transition hover:opacity-90"
            >
              {isAr ? "بوابة الدخول" : "Portal Login"}
            </Link>
          </div>
        </div>
      </header>

      {/* Panoramic Hero Deck */}
      <PanoramicDeckLanding
        config={resolvedMotionConfig}
        locale={locale}
        scope="tenant"
        brandLogoUrl={safeLogoUrl}
        brandName={schoolName}
        secondaryCta={{
          labelEn: "Online Admissions & Status Tracker",
          labelAr: "التقديم الإلكتروني ومتابعة القبول",
          href: "/apply",
        }}
      />

      {/* Quick Action Glass Strip */}
      <section className="border-b border-slate-200 bg-white/80 py-6 backdrop-blur dark:border-white/10 dark:bg-slate-900/80">
        <div className="mx-auto grid max-w-7xl gap-4 px-6 sm:grid-cols-2 lg:grid-cols-4">
          <Link
            href="/apply"
            className="rounded-2xl border border-slate-200 bg-slate-50/90 p-4 transition hover:-translate-y-0.5 hover:border-indigo-300 dark:border-white/10 dark:bg-slate-800/70"
          >
            <div className="text-xs font-extrabold text-indigo-600 dark:text-indigo-400">01 · /apply</div>
            <div className="mt-1 text-sm font-bold">{isAr ? "تقديم طلب التحاق جديد" : "New Student Application"}</div>
          </Link>
          <Link
            href="/portal"
            className="rounded-2xl border border-slate-200 bg-slate-50/90 p-4 transition hover:-translate-y-0.5 hover:border-indigo-300 dark:border-white/10 dark:bg-slate-800/70"
          >
            <div className="text-xs font-extrabold text-sky-600 dark:text-sky-400">02 · /portal</div>
            <div className="mt-1 text-sm font-bold">{isAr ? "بوابة أولياء الأمور والطلاب" : "Parent & Student Portal"}</div>
          </Link>
          <Link
            href="/verify"
            className="rounded-2xl border border-slate-200 bg-slate-50/90 p-4 transition hover:-translate-y-0.5 hover:border-emerald-300 dark:border-white/10 dark:bg-slate-800/70"
          >
            <div className="text-xs font-extrabold text-emerald-600 dark:text-emerald-400">03 · /verify</div>
            <div className="mt-1 text-sm font-bold">{isAr ? "التحقق من الشهادات والوثائق" : "Verify Certificates & QR"}</div>
          </Link>
          <Link
            href="/login"
            className="rounded-2xl border border-slate-200 bg-slate-50/90 p-4 transition hover:-translate-y-0.5 hover:border-indigo-300 dark:border-white/10 dark:bg-slate-800/70"
          >
            <div className="text-xs font-extrabold text-slate-600 dark:text-slate-300">04 · /login</div>
            <div className="mt-1 text-sm font-bold">{isAr ? "دخول الإدارة والمعلمين" : "Staff & Faculty Login"}</div>
          </Link>
        </div>
      </section>

      {/* About Section */}
      {aboutText && (
        <section id="about" className="mx-auto max-w-4xl px-6 py-14 text-center">
          <h2 style={{ color: "var(--brand-primary)" }} className="text-2xl font-extrabold">
            {isAr ? "عن المؤسسة التعليمية" : "About Our Institution"}
          </h2>
          <p className="mt-4 text-base leading-relaxed text-slate-600 dark:text-slate-300">{aboutText}</p>
        </section>
      )}

      {/* Live DB-Driven Stages / Programs */}
      {livePrograms.length > 0 && (
        <section id="stages" className="border-y border-slate-200 bg-white px-6 py-14 dark:border-white/10 dark:bg-slate-900">
          <div className="mx-auto max-w-7xl">
            <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
              <div>
                <h2 style={{ color: "var(--brand-primary)" }} className="text-2xl font-extrabold">
                  {isAr ? "المراحل والصفوف الدراسية المتاحة" : "Available Academic Stages & Programs"}
                </h2>
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {isAr
                    ? "بيانات حية ومباشرة من نظام القبول والتسجيل للمؤسسة."
                    : "Live academic stages and tracks synced directly from the registrar."}
                </p>
              </div>
              {page.admissions_open && (
                <Link
                  href="/apply"
                  style={{ backgroundColor: "var(--brand-primary)" }}
                  className="rounded-full px-5 py-2.5 text-xs font-bold text-white shadow-sm hover:opacity-90"
                >
                  {isAr ? "التسجيل الإلكتروني الآن" : "Apply Online Now"}
                </Link>
              )}
            </div>
            <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
              {livePrograms.map((prog) => (
                <div
                  key={prog.id}
                  className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-slate-50/80 p-4 dark:border-white/10 dark:bg-slate-950/70"
                >
                  <div>
                    <span className="font-mono text-[11px] font-bold text-indigo-600 dark:text-indigo-400">
                      {prog.code}
                    </span>
                    <h3 className="mt-1 text-sm font-bold text-slate-900 dark:text-white">
                      {isAr ? prog.name_ar : prog.name_en}
                    </h3>
                  </div>
                  {page.admissions_open && (
                    <Link
                      href="/apply"
                      className="mt-3 text-xs font-bold text-indigo-600 hover:underline dark:text-indigo-400"
                    >
                      {isAr ? "تقديم طلب ←" : "Apply →"}
                    </Link>
                  )}
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      {/* Dynamic CMS Sections */}
      {page.sections_json?.map((section, idx) => (
        <section
          key={`${section.type}-${idx}`}
          id={idx === 0 ? "programs" : undefined}
          className={
            idx % 2 === 0
              ? "border-b border-slate-200 bg-slate-50 px-6 py-16 dark:border-white/10 dark:bg-slate-950"
              : "px-6 py-16 dark:bg-slate-900"
          }
        >
          <div className="mx-auto max-w-7xl">
            <h2
              style={{ color: "var(--brand-primary)" }}
              className="mb-8 text-center text-2xl font-extrabold"
            >
              {isAr ? section.title_ar : section.title_en}
            </h2>
            <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
              {section.items?.map((item, itemIdx) => {
                const safeImg = sanitizePublicAssetUrl(item.image_url);
                return (
                  <article
                    key={itemIdx}
                    className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-white/10 dark:bg-slate-900"
                  >
                    {safeImg && (
                      <img
                        src={safeImg}
                        alt={isAr ? item.title_ar : item.title_en}
                        referrerPolicy="no-referrer"
                        className="h-44 w-full object-cover"
                      />
                    )}
                    <div className="p-6">
                      {item.badge && (
                        <div
                          style={{ color: "var(--brand-secondary)" }}
                          className="text-xs font-semibold"
                        >
                          {item.badge}
                        </div>
                      )}
                      <h3 className="mt-1 text-lg font-bold text-slate-900 dark:text-white">
                        {isAr ? item.title_ar : item.title_en}
                      </h3>
                      {(item.description_ar || item.description_en) && (
                        <p className="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                          {isAr ? item.description_ar : item.description_en}
                        </p>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          </div>
        </section>
      ))}

      {/* Contact & Footer */}
      <footer
        style={{ backgroundColor: "var(--brand-primary)" }}
        className="px-6 py-12 text-white"
      >
        <div className="mx-auto flex max-w-7xl flex-col justify-between gap-6 sm:flex-row sm:items-center">
          <div className="flex items-start gap-3.5">
            {safeLogoUrl && (
              <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-white/95 p-1.5 shadow-sm">
                <img
                  src={safeLogoUrl}
                  alt={schoolName}
                  referrerPolicy="no-referrer"
                  onError={(e) => {
                    const img = e.currentTarget;
                    if (!img.dataset.fallback) {
                      img.dataset.fallback = "1";
                      img.src = "/brand/eduerp-logo-128.png";
                    }
                  }}
                  className="h-full w-full object-contain"
                />
              </div>
            )}
            <div>
              <h3 className="text-lg font-bold">{schoolName}</h3>
              {addressText && <p className="mt-1 text-sm text-white/80">{addressText}</p>}
              <div className="mt-2 flex flex-wrap gap-4 text-sm text-white/90 tabular-nums">
                {page.contact_json?.phone && (
                  <span>
                    {isAr ? "الهاتف:" : "Phone:"} {page.contact_json.phone}
                  </span>
                )}
                {page.contact_json?.email && (
                  <span>
                    {isAr ? "البريد:" : "Email:"} {page.contact_json.email}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="space-y-1 text-sm text-white/85">
            <div className="flex flex-wrap gap-4 text-xs font-semibold">
              <Link href="/apply" className="hover:underline">{isAr ? "التقديم الإلكتروني" : "Apply"}</Link>
              <Link href="/portal" className="hover:underline">{isAr ? "بوابة الأسرة" : "Portal"}</Link>
              <Link href="/verify" className="hover:underline">{isAr ? "التحقق من الشهادات" : "Verify"}</Link>
              <Link href="/login" className="hover:underline">{isAr ? "الدخول" : "Login"}</Link>
            </div>
            <div>
              © {new Date().getFullYear()} {schoolName}.{" "}
              {isAr ? "جميع الحقوق محفوظة." : "All rights reserved."}
            </div>
            {!brand.hide_platform_branding && (
              <div className="text-xs text-white/65">
                {isAr
                  ? "مدعوم من سحابة التعليم المؤسسي"
                  : "Powered by EduCloud ERP"}
              </div>
            )}
          </div>
        </div>
      </footer>
    </div>
  );
}
