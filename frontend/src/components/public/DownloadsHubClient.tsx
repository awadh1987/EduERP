"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import { usePwaInstallPrompt } from "@/lib/usePwaInstall";
import { PwaInstallDialog } from "@/components/shared/PwaInstallDialog";

export interface PublicClientReleaseItem {
  id: string;
  target_platform: "ANDROID_APK" | "WINDOWS_EXE";
  version: string;
  channel: string;
  title_ar: string;
  title_en: string;
  notes_ar?: string | null;
  notes_en?: string | null;
  file_name?: string | null;
  has_local_binary?: boolean;
  external_url?: string | null;
  file_size_bytes?: number | null;
  sha256_checksum?: string | null;
  min_os_requirements?: string | null;
  requires_active_subscription?: boolean;
  download_count: number;
  download_url?: string | null;
  created_at?: string;
}

interface EnterpriseEdgeSummary {
  enterprise_only: boolean;
  requires_active_subscription: boolean;
  public_download_disabled: boolean;
  lease_duration_days?: number;
  provision_portal_path?: string;
}

interface PublicReleasesPayload {
  base_domain?: string;
  latest: {
    ANDROID_APK: PublicClientReleaseItem | null;
    WINDOWS_EXE: PublicClientReleaseItem | null;
    CAMPUS_EDGE_KIT?: null;
  };
  releases: PublicClientReleaseItem[];
  campus_edge_kit?: EnterpriseEdgeSummary;
}

function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function SubscriptionRequiredBadge({ isAr }: { isAr: boolean }) {
  return (
    <div className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300/70 bg-amber-50/90 px-2.5 py-1 text-[11px] font-bold text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/15 dark:text-amber-200">
      <span>🔐</span>
      <span>
        {isAr
          ? "يتطلب حساب منشأة مفعّل واشتراك ساري · Requires Active Institution Subscription"
          : "Requires Active Institution Subscription · يتطلب حساب منشأة مفعّل واشتراك ساري"}
      </span>
    </div>
  );
}

export default function DownloadsHubClient() {
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const pwa = usePwaInstallPrompt();
  const [data, setData] = useState<PublicReleasesPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    clientApiFetch<PublicReleasesPayload>("/api/v1/public/client-releases", { locale })
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load releases.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [locale]);

  async function copySha(key: string, sha: string | null | undefined) {
    if (!sha) return;
    try {
      if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(sha);
      }
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(null), 2200);
    } catch {
      // ignore clipboard errors
    }
  }

  const brandTitle = isAr ? brand.brand_name_ar : brand.brand_name_en;
  const androidRel = data?.latest?.ANDROID_APK ?? null;
  const windowsRel = data?.latest?.WINDOWS_EXE ?? null;

  return (
    <div
      dir={dir}
      className="min-h-screen bg-gradient-to-b from-slate-50 via-white to-slate-100 text-slate-900 dark:from-slate-950 dark:via-slate-900 dark:to-slate-950 dark:text-slate-100"
    >
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/85 backdrop-blur-md dark:border-white/10 dark:bg-slate-950/85">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-6 py-4">
          <Link href="/" className="flex items-center gap-3 font-extrabold text-slate-900 dark:text-white">
            <img
              src={
                brand.logo_light_url &&
                !brand.logo_light_url.endsWith("/logo-light.svg") &&
                !brand.logo_light_url.endsWith("/default-school-logo.svg")
                  ? brand.logo_light_url
                  : "/brand/eduerp-logo-128.png"
              }
              alt={brandTitle}
              referrerPolicy="no-referrer"
              className="h-9 w-9 shrink-0 rounded-lg object-contain"
            />
            <span className="truncate">{brandTitle}</span>
          </Link>

          <div className="flex items-center gap-2">
            <NextThemeSwitcher compact />
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-bold text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {isAr ? "English" : "العربية"}
            </button>
            <Link
              href="/login"
              className="rounded-full bg-indigo-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-indigo-700"
            >
              {isAr ? "تسجيل الدخول" : "Sign In"}
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-10 px-6 py-12">
        {/* Hero */}
        <section className="rounded-3xl border border-slate-200/80 bg-white/80 p-8 shadow-sm backdrop-blur-md dark:border-white/10 dark:bg-slate-900/70">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="max-w-3xl space-y-2.5">
              <div className="inline-flex items-center gap-2 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-bold text-indigo-700 dark:border-indigo-500/30 dark:bg-indigo-500/15 dark:text-indigo-200">
                <span>📥 {isAr ? "مركز تحميل تطبيقات العملاء" : "Official Client Downloads Hub"}</span>
                <span>·</span>
                <span dir="ltr" className="inline-block font-mono">
                  PWA / .apk / .exe
                </span>
              </div>
              <h1 className="text-2xl font-extrabold sm:text-3xl">
                {isAr
                  ? `تطبيقات ${brandTitle} للمنشآت التعليمية المشتركة`
                  : `${brandTitle} Client Apps for Subscribed Institutions`}
              </h1>
              <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                {isAr
                  ? "ثبّت تطبيق الويب التقدمي (PWA) أو حمّل تطبيقات الأندرويد والويندوز الرسمية الموثّقة ببصمة SHA-256 للاتصال بحساب منشأتك التعليمية المفعّل."
                  : "Install the instant PWA or download verified Android (.apk) and Windows (.exe) client apps with SHA-256 integrity digests to connect to your active institution workspace."}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void pwa.promptInstall()}
                className="rounded-xl bg-emerald-600 px-5 py-2.5 text-xs font-bold text-white shadow-xs transition hover:bg-emerald-700"
              >
                {pwa.isInstalled
                  ? isAr
                    ? "✅ التطبيق مثبّت (PWA)"
                    : "✅ Installed as PWA"
                  : isAr
                    ? "📲 تثبيت فوري بنقرة واحدة (PWA)"
                    : "📲 1-Click Instant Install (PWA)"}
              </button>
              <Link
                href="/"
                className="rounded-xl border border-slate-300 px-4 py-2.5 text-xs font-bold text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:text-slate-200 dark:hover:bg-slate-800"
              >
                {isAr ? "العودة للرئيسية" : "Back Home"}
              </Link>
            </div>
          </div>
        </section>

        {error && (
          <div className="rounded-2xl border border-rose-200 bg-rose-50 px-5 py-4 text-xs font-semibold text-rose-800 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200">
            {error}
          </div>
        )}

        {/* 4 Cards: PWA, Android APK, Windows EXE, Locked Enterprise Campus Edge */}
        <section className="grid gap-6 md:grid-cols-2">
          {/* Card 1: Instant PWA */}
          <article className="flex flex-col justify-between rounded-3xl border border-emerald-200/80 bg-white/85 p-6 shadow-sm backdrop-blur-md dark:border-emerald-500/25 dark:bg-slate-900/80">
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <span className="rounded-full bg-emerald-100 px-3 py-1 text-[11px] font-extrabold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200">
                  {isAr ? "متاح فوراً · بدون متجر" : "Instant · No App Store"}
                </span>
                <span dir="ltr" className="font-mono text-xs font-bold text-slate-500">
                  PWA
                </span>
              </div>
              <SubscriptionRequiredBadge isAr={isAr} />
              <h2 className="text-lg font-extrabold">
                {isAr
                  ? "تثبيت فوري بدون متجر (Windows / Android / macOS / iOS)"
                  : "Instant App Install (Windows / Android / macOS / iOS)"}
              </h2>
              <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                {isAr
                  ? "يعمل مباشرة من المتصفح بملء الشاشة مع أيقونة منشأتك التعليمية وهويتها الخاصة، وتحديثات تلقائية، وطابور مزامنة محلي مرخّص لحفظ الحضور وإيصالات التحصيل عند انقطاع الإنترنت المؤقت."
                  : "Installs directly from your browser with your institution's white-label icon, automatic updates, and a licensed offline sync outbox for temporary internet interruptions."}
              </p>
              <ul className="space-y-1.5 text-xs text-slate-700 dark:text-slate-300">
                <li>• {isAr ? "حجم تنزيل شبه فوري وتحديثات صامتة تلقائية" : "Near-zero install footprint & silent automatic updates"}</li>
                <li>• {isAr ? "طابور مزامنة محلي مرخّص لمدة 14 يوماً مرتبط بالاشتراك الساري" : "14-day authenticated offline lease tied to active subscription"}</li>
                <li>• {isAr ? "متوافق مع Chrome و Edge و Safari و Android و Windows" : "Works on Chrome, Edge, Safari, Android & Windows"}</li>
              </ul>
            </div>

            <div className="mt-6 flex flex-wrap items-center gap-2.5 border-t border-slate-200 pt-4 dark:border-white/10">
              <button
                type="button"
                disabled={pwa.isInstalling}
                onClick={() => void pwa.promptInstall()}
                className="rounded-xl bg-emerald-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-emerald-700 disabled:opacity-60"
              >
                {pwa.isInstalled
                  ? isAr
                    ? "✅ مثبّت بالفعل على هذا الجهاز"
                    : "✅ Already Installed"
                  : pwa.canNativePrompt
                    ? isAr
                      ? "📲 تثبيت التطبيق الآن (نقرة واحدة)"
                      : "📲 Install App Now (1-Click)"
                    : isAr
                      ? "📲 خطوات التثبيت الفوري (PWA)"
                      : "📲 Instant Install Guide (PWA)"}
              </button>
              <a
                href="/manifest.webmanifest"
                target="_blank"
                rel="noopener noreferrer"
                className="rounded-xl border border-slate-200 px-3 py-2 text-[11px] font-semibold text-slate-600 hover:bg-slate-50 dark:border-white/15 dark:text-slate-300 dark:hover:bg-slate-800"
              >
                <span dir="ltr" className="inline-block font-mono">
                  manifest.webmanifest
                </span>
              </a>
            </div>
          </article>

          {/* Card 2: Android .apk */}
          <article className="flex flex-col justify-between rounded-3xl border border-slate-200/80 bg-white/85 p-6 shadow-sm backdrop-blur-md dark:border-white/10 dark:bg-slate-900/80">
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <span className="rounded-full bg-indigo-100 px-3 py-1 text-[11px] font-extrabold text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200">
                  {androidRel
                    ? `${isAr ? "الإصدار" : "v"}${androidRel.version} · ${androidRel.channel}`
                    : isAr
                      ? "بانتظار رفع الحزمة الأصلية"
                      : "Native APK Pending Upload"}
                </span>
                <span dir="ltr" className="font-mono text-xs font-bold text-slate-500">
                  Android .apk
                </span>
              </div>
              {(!androidRel || androidRel.requires_active_subscription !== false) && (
                <SubscriptionRequiredBadge isAr={isAr} />
              )}
              <h2 className="text-lg font-extrabold">
                {isAr ? "تطبيق الأندرويد الأصلي" : "Native Android App"}{" "}
                <span dir="ltr" className="inline-block font-mono text-base text-indigo-600 dark:text-indigo-400">
                  (.apk)
                </span>
              </h2>
              <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                {androidRel
                  ? isAr
                    ? androidRel.notes_ar || androidRel.title_ar
                    : androidRel.notes_en || androidRel.title_en
                  : isAr
                    ? "تطبيق Android الأصلي للمعلمين والمشرفين وأولياء الأمور والطلاب بمسح QR للحضور والتكامل الكامل مع حساب منشأتك السحابي. يمكنك استخدام التثبيت الفوري PWA على Android الآن."
                    : "Native Android client for staff, guardians, and students with QR attendance and full cloud workspace sync. You can install the instant PWA on Android today."}
              </p>

              {!loading && androidRel && (
                <div className="space-y-2 rounded-2xl border border-slate-200 bg-slate-50 p-3.5 text-[11px] dark:border-white/10 dark:bg-slate-800/60">
                  <div className="flex flex-wrap justify-between gap-2">
                    <span className="text-slate-500">{isAr ? "الحجم" : "Size"}:</span>
                    <span className="font-mono font-bold">{formatBytes(androidRel.file_size_bytes)}</span>
                  </div>
                  {androidRel.min_os_requirements && (
                    <div className="flex flex-wrap justify-between gap-2">
                      <span className="text-slate-500">{isAr ? "المتطلبات" : "Requirements"}:</span>
                      <span className="font-semibold">{androidRel.min_os_requirements}</span>
                    </div>
                  )}
                  <div className="flex flex-wrap justify-between gap-2">
                    <span className="text-slate-500">{isAr ? "التحميلات" : "Downloads"}:</span>
                    <span className="font-mono font-bold">{androidRel.download_count.toLocaleString()}</span>
                  </div>
                  {androidRel.sha256_checksum && (
                    <div className="space-y-1 border-t border-slate-200 pt-2 dark:border-white/10">
                      <div className="flex items-center justify-between">
                        <span className="font-mono font-bold text-slate-500">SHA-256</span>
                        <button
                          type="button"
                          onClick={() => void copySha("android", androidRel.sha256_checksum)}
                          className="font-bold text-indigo-600 hover:underline dark:text-indigo-400"
                        >
                          {copiedKey === "android"
                            ? isAr
                              ? "✅ تم النسخ"
                              : "✅ Copied"
                            : isAr
                              ? "نسخ البصمة"
                              : "Copy SHA-256"}
                        </button>
                      </div>
                      <code dir="ltr" className="block break-all font-mono text-[10px] text-slate-600 dark:text-slate-300">
                        {androidRel.sha256_checksum}
                      </code>
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="mt-6 flex flex-wrap items-center gap-2.5 border-t border-slate-200 pt-4 dark:border-white/10">
              {androidRel && androidRel.download_url ? (
                <a
                  href={androidRel.download_url}
                  className="rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-indigo-700"
                >
                  ⬇️ {isAr ? `تحميل Android APK (${androidRel.version})` : `Download Android APK (${androidRel.version})`}
                </a>
              ) : (
                <button
                  type="button"
                  onClick={() => void pwa.promptInstall()}
                  className="rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-indigo-700"
                >
                  📲 {isAr ? "تثبيت فوري على Android عبر PWA" : "Instant Install on Android (PWA)"}
                </button>
              )}
            </div>
          </article>

          {/* Card 3: Windows .exe */}
          <article className="flex flex-col justify-between rounded-3xl border border-slate-200/80 bg-white/85 p-6 shadow-sm backdrop-blur-md dark:border-white/10 dark:bg-slate-900/80">
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <span className="rounded-full bg-sky-100 px-3 py-1 text-[11px] font-extrabold text-sky-800 dark:bg-sky-500/20 dark:text-sky-200">
                  {windowsRel
                    ? `${isAr ? "الإصدار" : "v"}${windowsRel.version} · ${windowsRel.channel}`
                    : isAr
                      ? "تثبيت PWA متاح الآن · EXE قيد النشر"
                      : "PWA Ready · EXE Pending Upload"}
                </span>
                <span dir="ltr" className="font-mono text-xs font-bold text-slate-500">
                  Windows .exe
                </span>
              </div>
              {(!windowsRel || windowsRel.requires_active_subscription !== false) && (
                <SubscriptionRequiredBadge isAr={isAr} />
              )}
              <h2 className="text-lg font-extrabold">
                {isAr ? "تطبيق سطح المكتب للويندوز" : "Windows Desktop Application"}{" "}
                <span dir="ltr" className="inline-block font-mono text-base text-sky-600 dark:text-sky-400">
                  (.exe)
                </span>
              </h2>
              <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                {windowsRel
                  ? isAr
                    ? windowsRel.notes_ar || windowsRel.title_ar
                    : windowsRel.notes_en || windowsRel.title_en
                  : isAr
                    ? "مثبّت سطح مكتب أصلي لنظام Windows 10/11 لشبابيك التحصيل والمحاسبة وشؤون الطلاب متصل بمساحة عمل منشأتك المفعّلة. يمكنك التثبيت الفوري كتطبيق سطح مكتب Windows (PWA) الآن."
                    : "Native Windows 10/11 desktop client for cashier desks, accounting, and registrars connected to your active institution workspace. Install immediately via Windows Desktop PWA."}
              </p>

              {!loading && windowsRel && (
                <div className="space-y-2 rounded-2xl border border-slate-200 bg-slate-50 p-3.5 text-[11px] dark:border-white/10 dark:bg-slate-800/60">
                  <div className="flex flex-wrap justify-between gap-2">
                    <span className="text-slate-500">{isAr ? "الحجم" : "Size"}:</span>
                    <span className="font-mono font-bold">{formatBytes(windowsRel.file_size_bytes)}</span>
                  </div>
                  {windowsRel.min_os_requirements && (
                    <div className="flex flex-wrap justify-between gap-2">
                      <span className="text-slate-500">{isAr ? "المتطلبات" : "Requirements"}:</span>
                      <span className="font-semibold">{windowsRel.min_os_requirements}</span>
                    </div>
                  )}
                  <div className="flex flex-wrap justify-between gap-2">
                    <span className="text-slate-500">{isAr ? "التحميلات" : "Downloads"}:</span>
                    <span className="font-mono font-bold">{windowsRel.download_count.toLocaleString()}</span>
                  </div>
                  {windowsRel.sha256_checksum && (
                    <div className="space-y-1 border-t border-slate-200 pt-2 dark:border-white/10">
                      <div className="flex items-center justify-between">
                        <span className="font-mono font-bold text-slate-500">SHA-256</span>
                        <button
                          type="button"
                          onClick={() => void copySha("windows", windowsRel.sha256_checksum)}
                          className="font-bold text-sky-600 hover:underline dark:text-sky-400"
                        >
                          {copiedKey === "windows"
                            ? isAr
                              ? "✅ تم النسخ"
                              : "✅ Copied"
                            : isAr
                              ? "نسخ البصمة"
                              : "Copy SHA-256"}
                        </button>
                      </div>
                      <code dir="ltr" className="block break-all font-mono text-[10px] text-slate-600 dark:text-slate-300">
                        {windowsRel.sha256_checksum}
                      </code>
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="mt-6 flex flex-wrap items-center gap-2.5 border-t border-slate-200 pt-4 dark:border-white/10">
              {windowsRel && windowsRel.download_url && (
                <a
                  href={windowsRel.download_url}
                  className="rounded-xl bg-sky-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-sky-700"
                >
                  ⬇️ {isAr ? `تحميل Windows (.exe ${windowsRel.version})` : `Download Windows (.exe ${windowsRel.version})`}
                </a>
              )}
              <button
                type="button"
                onClick={() => void pwa.promptInstall()}
                className="rounded-xl border border-sky-300 bg-sky-50 px-4 py-2.5 text-xs font-bold text-sky-800 transition hover:bg-sky-100 dark:border-sky-500/40 dark:bg-sky-500/15 dark:text-sky-200"
              >
                🖥️ {isAr ? "تثبيت تطبيق Windows (PWA)" : "Install Windows Desktop App (PWA)"}
              </button>
            </div>
          </article>

          {/* Card 4: Locked Enterprise SaaS Feature Card (Campus Edge Local Server) */}
          <article className="flex flex-col justify-between rounded-3xl border-2 border-indigo-300/80 bg-gradient-to-br from-indigo-50/90 via-white to-slate-50 p-6 shadow-sm backdrop-blur-md dark:border-indigo-500/40 dark:from-indigo-950/50 dark:via-slate-900 dark:to-slate-950">
            <div className="space-y-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="rounded-full bg-indigo-600 px-3 py-1 text-[11px] font-extrabold text-white shadow-2xs">
                  {isAr ? "🔒 حصري لباقة Enterprise" : "🔒 Enterprise Exclusive"}
                </span>
                <span className="rounded-full border border-indigo-300 bg-indigo-50 px-2.5 py-0.5 text-[10px] font-bold text-indigo-800 dark:border-indigo-500/30 dark:bg-indigo-500/15 dark:text-indigo-200">
                  {isAr ? "رخصة مشفّرة متجددة" : "Signed 14-Day Lease"}
                </span>
              </div>

              <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">
                {isAr
                  ? "🔒 خادم الحرم المحلي — حصري للمنشآت المشتركة بباقة Enterprise"
                  : "🔒 Local Campus Edge Server — Exclusive to Enterprise Subscribers"}
              </h2>

              <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                {isAr
                  ? "تُجهَّز عقد الاستمرارية المحلية داخل الشبكة الداخلية للمنشأة (LAN Continuity Nodes) حصرياً من داخل لوحة إدارة المنشأة بعد تفعيل الاشتراك السحابي، مع رخصة تشغيل موقّعة رقمياً وعلامة مائية خاصة بكل منشأة."
                  : "Local LAN Continuity Nodes are provisioned exclusively from inside the Institution Admin Dashboard after subscription activation, complete with per-institution watermarking and cryptographically signed 14-day offline license leases."}
              </p>

              <ul className="space-y-1.5 rounded-2xl border border-indigo-200/70 bg-white/80 p-3.5 text-xs text-slate-700 dark:border-indigo-500/20 dark:bg-slate-900/60 dark:text-slate-300">
                <li>
                  •{" "}
                  {isAr
                    ? "استمرارية التشغيل داخل الشبكة المحلية حتى 14 يوماً عند انقطاع الإنترنت"
                    : "Up to 14 days of autonomous LAN campus continuity during outages"}
                </li>
                <li>
                  •{" "}
                  {isAr
                    ? "توقيع رقمي متجدد تلقائياً مرتبط بحالة الاشتراك السحابي الفعلي"
                    : "Cryptographically signed rolling lease bound to live cloud subscription status"}
                </li>
                <li>
                  •{" "}
                  {isAr
                    ? "متاح لمديري المنشآت المفعّلة عبر: إعدادات المنشأة ← قاعدة البيانات والترحيل"
                    : "Provisioned by active Institution Admins via Tenant Settings → Database & Migration"}
                </li>
              </ul>
            </div>

            <div className="mt-6 flex flex-wrap items-center gap-2.5 border-t border-indigo-200/70 pt-4 dark:border-indigo-500/20">
              <Link
                href="/login"
                className="rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-bold text-white shadow-xs transition hover:bg-indigo-700"
              >
                🔐 {isAr ? "تسجيل دخول مدير المنشأة" : "Institution Admin Sign In"}
              </Link>
              <Link
                href="/register-school"
                className="rounded-xl border border-indigo-300 bg-white px-4 py-2.5 text-xs font-bold text-indigo-800 transition hover:bg-indigo-50 dark:border-indigo-500/40 dark:bg-indigo-950/40 dark:text-indigo-200 dark:hover:bg-indigo-950/70"
              >
                🚀 {isAr ? "الاشتراك وتسجيل منشأة جديدة" : "Subscribe & Register Institution"}
              </Link>
            </div>
          </article>
        </section>
      </main>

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
