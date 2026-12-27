"use client";

import React from "react";
import Link from "next/link";
import { useLocale } from "@/lib/i18n";
import { NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import PanoramicDeckLanding from "@/components/shared/PanoramicDeckLanding";
import type { NextLandingMotionConfig } from "@/lib/phaseE91LandingMotionApi";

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
      "Every school runs in an isolated PostgreSQL database behind PgBouncer with external DB wizard and AES-256 GFS backups.",
    bodyAr:
      "كل مدرسة تعمل بقاعدة بيانات PostgreSQL مستقلة عبر PgBouncer مع دعم الخوادم الخارجية والنسخ الاحتياطي المشفر.",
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
    titleEn: "Offline Campus Edge (.apk / .exe)",
    titleAr: "التشغيل المحلي بدون إنترنت (.apk / .exe)",
    bodyEn:
      "Uninterrupted attendance, canteen POS, and grading on Android and Windows campus nodes with signed cloud delta sync.",
    bodyAr:
      "استمرارية تسجيل الحضور والمقصف والدرجات عبر تطبيقات الأندرويد وخوادم الويندوز مع مزامنة سحابية آمنة.",
  },
];

export default function PlatformLandingPage({
  platformNameEn = "School Education Cloud",
  platformNameAr = "سحابة التعليم المدرسي",
  logoLightUrl,
  motionConfig,
}: PlatformLandingPageProps) {
  const { locale, dir, isAr, toggleLocale } = useLocale();
  const title = isAr ? platformNameAr : platformNameEn;

  return (
    <div dir={dir} data-landing-scope="platform" className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-8 px-6 py-4">
          <Link
            href="/"
            className="flex items-center gap-3 text-lg font-bold tracking-tight text-slate-900 whitespace-nowrap shrink-0"
          >
            {logoLightUrl && logoLightUrl.startsWith("/media/platform/branding/") ? (
              <img
                src={logoLightUrl}
                alt={title}
                referrerPolicy="no-referrer"
                className="h-8 w-auto object-contain"
              />
            ) : (
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-xs font-extrabold text-white">
                SE
              </span>
            )}
            <span>{title}</span>
          </Link>

          <nav className="hidden items-center gap-6 text-sm font-medium text-slate-600 md:flex">
            <a href="#capabilities" className="whitespace-nowrap hover:text-slate-900">
              {isAr ? "القدرات" : "Capabilities"}
            </a>
            <Link href="/register-school" className="whitespace-nowrap font-semibold text-indigo-600 hover:text-indigo-800">
              {isAr ? "سجّل مدرستك" : "Register School"}
            </Link>
            <Link href="/super-admin" className="whitespace-nowrap hover:text-slate-900">
              {isAr ? "لوحة Super Admin" : "Super Admin"}
            </Link>
            <Link href="/apply" className="whitespace-nowrap hover:text-slate-900">
              {isAr ? "اطلب عرضاً" : "Request Demo"}
            </Link>
            <button
              type="button"
              onClick={toggleLocale}
              className="whitespace-nowrap text-slate-700 hover:underline"
            >
              {isAr ? "English" : "العربية"}
            </button>
          </nav>

          <div className="flex items-center gap-2 shrink-0">
            <NextThemeSwitcher compact />
            <Link
              href="/register-school"
              className="shrink-0 whitespace-nowrap rounded-full bg-indigo-600 px-4 py-2 text-xs font-semibold text-white transition hover:opacity-90"
            >
              {isAr ? "سجّل مدرستك الآن" : "Register Your School"}
            </Link>
          </div>
        </div>
      </header>

      <PanoramicDeckLanding
        config={motionConfig}
        locale={locale}
        scope="platform"
        secondaryCta={{
          labelEn: "Register Your School",
          labelAr: "سجّل مدرستك الآن",
          href: "/register-school",
        }}
      />

      {/* Live Platform Stats Strip */}
      <section className="border-b border-slate-200 bg-white py-10">
        <div className="mx-auto grid max-w-7xl grid-cols-2 gap-6 px-6 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5">
            <div className="text-2xl font-extrabold text-slate-900 tabular-nums">100%</div>
            <div className="mt-1 text-xs font-semibold text-slate-600">
              {isAr ? "عزل قواعد البيانات لكل مدرسة" : "Database-per-Tenant Isolation"}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5">
            <div className="text-2xl font-extrabold text-slate-900 tabular-nums">27+</div>
            <div className="mt-1 text-xs font-semibold text-slate-600">
              {isAr ? "وحدة ERP وتعليم إلكتروني" : "ERP & Online Learning Modules"}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5">
            <div className="text-2xl font-extrabold text-slate-900 tabular-nums">.apk / .exe</div>
            <div className="mt-1 text-xs font-semibold text-slate-600">
              {isAr ? "مزامنة محلية بدون إنترنت" : "Offline Campus Edge Sync"}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-5">
            <div className="text-2xl font-extrabold text-slate-900 tabular-nums">RTL / LTR</div>
            <div className="mt-1 text-xs font-semibold text-slate-600">
              {isAr ? "عربي وإنجليزي متكامل" : "Full Arabic & English Parity"}
            </div>
          </div>
        </div>
      </section>

      <section id="capabilities" className="mx-auto max-w-7xl px-6 py-16">
        <div className="grid gap-6 md:grid-cols-2">
          {CAPABILITIES.map((cap) => (
            <article key={cap.num} className="rounded-2xl border border-slate-200 bg-white p-6 space-y-2.5">
              <div className="font-mono text-xs font-bold text-indigo-500">{cap.num}</div>
              <h2 className="text-lg font-bold text-slate-900">
                {isAr ? cap.titleAr : cap.titleEn}
              </h2>
              <p className="text-sm leading-relaxed text-slate-600">
                {isAr ? cap.bodyAr : cap.bodyEn}
              </p>
            </article>
          ))}
        </div>
      </section>

      <footer className="border-t border-slate-200 bg-white px-6 py-10">
        <div className="mx-auto flex max-w-7xl flex-col justify-between gap-4 text-xs text-slate-500 sm:flex-row sm:items-center">
          <div>
            © {new Date().getFullYear()} {title} (edu-ye.online)
          </div>
          <div className="flex items-center gap-4">
            <Link href="/login" className="hover:underline">
              {isAr ? "تسجيل الدخول" : "Login"}
            </Link>
            <Link href="/super-admin" className="hover:underline">
              {isAr ? "إدارة المنصة" : "Super Admin"}
            </Link>
            <Link href="/apply" className="hover:underline">
              {isAr ? "طلب عرض" : "Request Demo"}
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
