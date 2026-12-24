"use client";

import React from "react";
import Link from "next/link";

export interface LandingSection {
  type: "PROGRAMS" | "GALLERY" | "NEWS" | "STATS";
  title_en: string;
  title_ar: string;
  items: Array<{
    title_en: string;
    title_ar: string;
    description_en?: string;
    description_ar?: string;
    image_url?: string;
    badge?: string;
  }>;
}

export interface SchoolLandingProps {
  locale: "ar" | "en";
  brand: {
    brand_name_en: string;
    brand_name_ar: string;
    logo_light_url: string;
    login_banner_url?: string | null;
    primary_color: string;
    secondary_color: string;
    accent_color: string;
    hide_platform_branding?: boolean;
  };
  page: {
    hero_title_en: string;
    hero_title_ar: string;
    hero_subtitle_en?: string | null;
    hero_subtitle_ar?: string | null;
    about_en?: string | null;
    about_ar?: string | null;
    admissions_open: boolean;
    sections_json: LandingSection[];
    contact_json: {
      phone?: string;
      whatsapp?: string;
      email?: string;
      address_en?: string;
      address_ar?: string;
    };
  };
}

export default function SchoolLandingPage({
  locale,
  brand,
  page,
}: SchoolLandingProps) {
  const isAr = locale === "ar";
  const dir = isAr ? "rtl" : "ltr";

  const schoolName = isAr ? brand.brand_name_ar : brand.brand_name_en;
  const heroTitle = isAr ? page.hero_title_ar : page.hero_title_en;
  const heroSubtitle = isAr ? page.hero_subtitle_ar : page.hero_subtitle_en;
  const aboutText = isAr ? page.about_ar : page.about_en;
  const addressText = isAr
    ? page.contact_json?.address_ar
    : page.contact_json?.address_en;

  return (
    <div dir={dir} className="min-h-screen bg-white text-slate-900">
      {/* Top Navigation */}
      <nav className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-4">
          <div className="flex items-center gap-3">
            <img
              src={brand.logo_light_url}
              alt={schoolName}
              className="h-11 w-auto object-contain"
            />
            <div>
              <h1
                style={{ color: brand.primary_color }}
                className="text-lg font-extrabold leading-tight"
              >
                {schoolName}
              </h1>
              <p className="text-xs text-slate-500">
                {isAr ? brand.brand_name_en : brand.brand_name_ar}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {page.admissions_open && (
              <Link
                href="/apply"
                style={{ backgroundColor: brand.accent_color }}
                className="rounded-lg px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:opacity-90"
              >
                {isAr ? "التقديم الإلكتروني" : "Online Admission"}
              </Link>
            )}
            <Link
              href="/login"
              style={{ backgroundColor: brand.primary_color }}
              className="rounded-lg px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:opacity-90"
            >
              {isAr ? "بوابة الدخول" : "ERP Portal Login"}
            </Link>
          </div>
        </div>
      </nav>

      {/* Hero Section */}
      <section
        style={{
          background: brand.login_banner_url
            ? `linear-gradient(rgba(15, 23, 42, 0.72), rgba(15, 23, 42, 0.72)), url(${brand.login_banner_url}) center/cover`
            : `linear-gradient(135deg, ${brand.primary_color}, ${brand.secondary_color})`,
        }}
        className="px-6 py-24 text-white"
      >
        <div className="mx-auto max-w-4xl text-center">
          {page.admissions_open && (
            <span
              style={{ backgroundColor: brand.accent_color }}
              className="mb-4 inline-block rounded-full px-4 py-1 text-xs font-bold uppercase tracking-wider text-white"
            >
              {isAr
                ? "باب القبول والتسجيل مفتوح للعام الدراسي الجديد"
                : "Admissions Open for the New Academic Year"}
            </span>
          )}
          <h2 className="text-3xl font-extrabold tracking-tight sm:text-5xl">
            {heroTitle}
          </h2>
          {heroSubtitle && (
            <p className="mx-auto mt-5 max-w-2xl text-base text-slate-100 sm:text-lg">
              {heroSubtitle}
            </p>
          )}
          <div className="mt-8 flex flex-wrap justify-center gap-4">
            {page.admissions_open && (
              <Link
                href="/apply"
                style={{ backgroundColor: brand.accent_color }}
                className="rounded-xl px-6 py-3 text-base font-bold text-white shadow-lg transition hover:opacity-95"
              >
                {isAr ? "قدّم طلب التحاق الآن" : "Apply Now"}
              </Link>
            )}
            <Link
              href="/login"
              className="rounded-xl border border-white/40 bg-white/10 px-6 py-3 text-base font-semibold text-white backdrop-blur transition hover:bg-white/20"
            >
              {isAr
                ? "دخول أولياء الأمور والطلاب والمعلمين"
                : "Parent, Student & Staff Login"}
            </Link>
          </div>
        </div>
      </section>

      {/* About Section */}
      {aboutText && (
        <section className="mx-auto max-w-5xl px-6 py-16 text-center">
          <h3
            style={{ color: brand.primary_color }}
            className="text-2xl font-bold"
          >
            {isAr ? "عن المؤسسة التعليمية" : "About Our Institution"}
          </h3>
          <p className="mt-4 text-base leading-relaxed text-slate-600">
            {aboutText}
          </p>
        </section>
      )}

      {/* Dynamic CMS Sections (Programs, News, Gallery, Stats) */}
      {page.sections_json?.map((section, idx) => (
        <section
          key={idx}
          className={idx % 2 === 0 ? "bg-slate-50 px-6 py-16" : "px-6 py-16"}
        >
          <div className="mx-auto max-w-7xl">
            <h3
              style={{ color: brand.primary_color }}
              className="mb-8 text-center text-2xl font-bold"
            >
              {isAr ? section.title_ar : section.title_en}
            </h3>
            <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
              {section.items?.map((item, itemIdx) => (
                <div
                  key={itemIdx}
                  className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm transition hover:shadow-md"
                >
                  {item.image_url && (
                    <img
                      src={item.image_url}
                      alt={isAr ? item.title_ar : item.title_en}
                      className="h-48 w-full object-cover"
                    />
                  )}
                  <div className="p-6">
                    {item.badge && (
                      <span
                        style={{ color: brand.secondary_color }}
                        className="text-xs font-bold uppercase"
                      >
                        {item.badge}
                      </span>
                    )}
                    <h4 className="mt-1 text-lg font-bold text-slate-900">
                      {isAr ? item.title_ar : item.title_en}
                    </h4>
                    {(item.description_ar || item.description_en) && (
                      <p className="mt-2 text-sm text-slate-600">
                        {isAr ? item.description_ar : item.description_en}
                      </p>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      ))}

      {/* Contact & Footer */}
      <footer
        style={{ backgroundColor: brand.primary_color }}
        className="px-6 py-12 text-white"
      >
        <div className="mx-auto flex max-w-7xl flex-col justify-between gap-6 sm:flex-row sm:items-center">
          <div>
            <h4 className="text-lg font-bold">{schoolName}</h4>
            {addressText && (
              <p className="mt-1 text-sm text-white/80">{addressText}</p>
            )}
            <div className="mt-2 flex flex-wrap gap-4 text-sm text-white/90">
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

          <div className="text-sm text-white/75">
            © {new Date().getFullYear()} {schoolName}.{" "}
            {isAr ? "جميع الحقوق محفوظة." : "All rights reserved."}
            {!brand.hide_platform_branding && (
              <div className="mt-1 text-xs text-white/60">
                Powered by EduERP Multi-Tenant Cloud
              </div>
            )}
          </div>
        </div>
      </footer>
    </div>
  );
}
