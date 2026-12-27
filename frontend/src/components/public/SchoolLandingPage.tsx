"use client";

import React from "react";
import Link from "next/link";
import { sanitizePublicAssetUrl, type LandingSection, type SchoolLandingData } from "@/lib/api";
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
  const safeLogoUrl = sanitizePublicAssetUrl(brand.logo_light_url);
  const resolvedMotionConfig =
    motionConfig ??
    buildDefaultNextTenantDeck(
      brand.slug || "future-academy-ye",
      brand.brand_name_en,
      brand.brand_name_ar,
    );

  return (
    <div dir={dir} data-landing-scope="tenant" className="min-h-screen bg-white text-slate-900">
      {/* Top Navigation — 3-zone contract */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-8 px-6 py-4">
          <Link
            href="/"
            style={{ color: "var(--brand-primary)" }}
            className="flex items-center gap-3 text-lg font-bold tracking-tight whitespace-nowrap shrink-0"
          >
            {safeLogoUrl && (
              <img
                src={safeLogoUrl}
                alt={schoolName}
                referrerPolicy="no-referrer"
                className="h-9 w-auto object-contain"
              />
            )}
            <span>{schoolName}</span>
          </Link>

          <nav
            aria-label={isAr ? "التنقل الرئيسي" : "Primary navigation"}
            className="hidden items-center gap-6 text-sm font-medium text-slate-600 md:flex"
          >
            <a href="#about" className="whitespace-nowrap hover:text-slate-900">
              {isAr ? "عن المؤسسة" : "About"}
            </a>
            <a href="#programs" className="whitespace-nowrap hover:text-slate-900">
              {isAr ? "البرامج" : "Programs"}
            </a>
            {page.admissions_open && (
              <Link href="/apply" className="whitespace-nowrap hover:text-slate-900">
                {isAr ? "التقديم الإلكتروني" : "Admissions"}
              </Link>
            )}
            <Link href="/portal" className="whitespace-nowrap hover:text-slate-900">
              {isAr ? "بوابة الأسرة" : "Family Portal"}
            </Link>
            <button
              type="button"
              onClick={ctx.toggleLocale}
              className="whitespace-nowrap text-slate-700 underline-offset-4 hover:underline"
            >
              {isAr ? "English" : "العربية"}
            </button>
          </nav>

          <div className="flex items-center gap-2 shrink-0">
            <NextThemeSwitcher compact />
            <Link
              href="/login"
              style={{ backgroundColor: "var(--brand-primary)" }}
              className="shrink-0 whitespace-nowrap rounded-full px-4 py-2 text-xs font-semibold text-white transition hover:opacity-90"
            >
              {isAr ? "بوابة الدخول" : "Portal Login"}
            </Link>
          </div>
        </div>
      </header>

      {/* Phase E9.2 Panoramic PowerPoint-Style Hero Deck */}
      <PanoramicDeckLanding
        config={resolvedMotionConfig}
        locale={locale}
        scope="tenant"
        secondaryCta={{
          labelEn: "Parent, Student & Staff Login",
          labelAr: "دخول أولياء الأمور والطلاب والمعلمين",
          href: "/login",
        }}
      />

      {/* About Section */}
      {aboutText && (
        <section id="about" className="mx-auto max-w-4xl px-6 py-16 text-center">
          <h2
            style={{ color: "var(--brand-primary)" }}
            className="text-2xl font-bold"
          >
            {isAr ? "عن المؤسسة التعليمية" : "About Our Institution"}
          </h2>
          <p className="mt-4 text-base leading-relaxed text-slate-600">{aboutText}</p>
        </section>
      )}

      {/* Dynamic CMS Sections */}
      {page.sections_json?.map((section, idx) => (
        <section
          key={`${section.type}-${idx}`}
          id={idx === 0 ? "programs" : undefined}
          className={idx % 2 === 0 ? "border-y border-slate-200 bg-slate-50 px-6 py-16" : "px-6 py-16"}
        >
          <div className="mx-auto max-w-7xl">
            <h2
              style={{ color: "var(--brand-primary)" }}
              className="mb-8 text-center text-2xl font-bold"
            >
              {isAr ? section.title_ar : section.title_en}
            </h2>
            <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
              {section.items?.map((item, itemIdx) => {
                const safeImg = sanitizePublicAssetUrl(item.image_url);
                return (
                  <article
                    key={itemIdx}
                    className="overflow-hidden rounded-lg border border-slate-200 bg-white"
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
                      <h3 className="mt-1 text-lg font-bold text-slate-900">
                        {isAr ? item.title_ar : item.title_en}
                      </h3>
                      {(item.description_ar || item.description_en) && (
                        <p className="mt-2 text-sm leading-relaxed text-slate-600">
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

          <div className="text-sm text-white/80">
            <div>
              © {new Date().getFullYear()} {schoolName}.{" "}
              {isAr ? "جميع الحقوق محفوظة." : "All rights reserved."}
            </div>
            {!brand.hide_platform_branding && (
              <div className="mt-1 text-xs text-white/65">
                {isAr
                  ? "مدعوم من سحابة التعليم المدرسي"
                  : "Powered by School Education Cloud"}
              </div>
            )}
          </div>
        </div>
      </footer>
    </div>
  );
}
