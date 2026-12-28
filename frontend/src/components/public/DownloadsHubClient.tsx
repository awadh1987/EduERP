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
  target_platform: "ANDROID_APK" | "WINDOWS_EXE" | "CAMPUS_EDGE_KIT";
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
  download_count: number;
  download_url?: string | null;
  created_at?: string;
}

export interface BuiltInCampusEdgeKitMeta {
  version: string;
  file_name: string;
  file_size_bytes: number;
  sha256_checksum: string;
  download_url: string;
  contents: string[];
  min_os_requirements?: string;
}

interface PublicReleasesPayload {
  base_domain?: string;
  latest: {
    ANDROID_APK: PublicClientReleaseItem | null;
    WINDOWS_EXE: PublicClientReleaseItem | null;
    CAMPUS_EDGE_KIT: PublicClientReleaseItem | null;
  };
  releases: PublicClientReleaseItem[];
  campus_edge_kit: BuiltInCampusEdgeKitMeta;
}

function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function DownloadsHubClient() {
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const pwa = usePwaInstallPrompt();
  const [data, setData] = useState<PublicReleasesPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [edgeTab, setEdgeTab] = useState<"windows" | "linux">("windows");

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
  const customEdgeRel = data?.latest?.CAMPUS_EDGE_KIT ?? null;
  const edgeKit = data?.campus_edge_kit ?? null;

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
                <span>📥 {isAr ? "مركز التحميل والتشغيل المحلي" : "Downloads & Offline Edge Hub"}</span>
                <span>·</span>
                <span dir="ltr" className="inline-block font-mono">
                  PWA / .apk / .exe / Campus Edge
                </span>
              </div>
              <h1 className="text-2xl font-extrabold sm:text-3xl">
                {isAr
                  ? `تطبيقات ${brandTitle} والعمل المستمر بدون إنترنت`
                  : `${brandTitle} Client Apps & Offline Campus Edge`}
              </h1>
              <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                {isAr
                  ? "ثبّت النظام فوراً على هاتفك أو حاسوبك كتطبيق ويب تقدمي (PWA) مع طابور مزامنة محلي IndexedDB، أو حمّل الحزم الأصلية للأندرويد والويندوز وحزمة خادم الحرم المحلي الموقّعة ببصمة SHA-256."
                  : "Install immediately on mobile or desktop as an offline-first PWA with IndexedDB queuing, or download verified Android (.apk), Windows (.exe), and Campus Edge Server Kit (.zip) packages with SHA-256 integrity checksums."}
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

        {/* 4 Download Cards */}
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
              <h2 className="text-lg font-extrabold">
                {isAr
                  ? "تثبيت فوري بدون متجر (Windows / Android / macOS / iOS)"
                  : "Instant App Install (Windows / Android / macOS / iOS)"}
              </h2>
              <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                {isAr
                  ? "يعمل مباشرة من المتصفح بملء الشاشة مع أيقونة منشأتك التعليمية وهويتها الخاصة، وتحديثات تلقائية، وطابور IndexedDB لحفظ الحضور وإيصالات التحصيل والمقصف عند انقطاع الإنترنت."
                  : "Installs directly from your browser with your institution's white-label icon, automatic updates, and an IndexedDB outbox for offline attendance and POS receipts."}
              </p>
              <ul className="space-y-1.5 text-xs text-slate-700 dark:text-slate-300">
                <li>• {isAr ? "حجم تنزيل شبه فوري وتحديثات صامتة تلقائية" : "Near-zero install footprint & silent automatic updates"}</li>
                <li>• {isAr ? "طابور مزامنة IndexedDB محلي مع UUIDv7 لمنع التكرار" : "Local IndexedDB outbox with idempotent UUIDv7 replay"}</li>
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
                    ? "تطبيق Flutter الأصلي لنظام Android مزوّد بقاعدة بيانات SQLCipher مشفّرة للعمل الميداني ومسح QR للحضور دون إنترنت. لم يتم رفع حزمة .apk موقّعة بعد؛ يمكنك استخدام التثبيت الفوري PWA على Android الآن."
                    : "Native Flutter Android app with encrypted SQLCipher storage for offline QR attendance and cashier desks. No signed .apk has been uploaded yet — install the instant PWA on Android today."}
              </p>

              {androidRel && (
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
                    ? "مثبّت سطح مكتب أصلي لنظام Windows 10/11 لشبابيك التحصيل والمحاسبة وشؤون الطلاب مع خزنة محلية مشفّرة بـ Windows DPAPI. لم يتم رفع ملف .exe بعد؛ يمكنك التثبيت الفوري كتطبيق سطح مكتب Windows (PWA) الآن."
                    : "Native Windows 10/11 desktop installer for cashier desks and registrars with Windows DPAPI-encrypted local vault. No .exe installer uploaded yet — use 1-click Windows Desktop PWA install immediately."}
              </p>

              {windowsRel && (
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

          {/* Card 4: Campus Edge Server Kit (.zip) */}
          <article className="flex flex-col justify-between rounded-3xl border border-amber-200/80 bg-white/85 p-6 shadow-sm backdrop-blur-md dark:border-amber-500/25 dark:bg-slate-900/80">
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <span className="rounded-full bg-amber-100 px-3 py-1 text-[11px] font-extrabold text-amber-900 dark:bg-amber-500/20 dark:text-amber-200">
                  {isAr ? "جاهز للتحميل المباشر" : "Live Download Ready"}{" "}
                  {edgeKit ? `· v${edgeKit.version}` : ""}
                </span>
                <span dir="ltr" className="font-mono text-xs font-bold text-slate-500">
                  campus-edge-kit.zip
                </span>
              </div>
              <h2 className="text-lg font-extrabold">
                {isAr ? "خادم الحرم المحلي بدون إنترنت" : "Offline Campus Edge Server Kit"}{" "}
                <span dir="ltr" className="inline-block font-mono text-base text-amber-600 dark:text-amber-400">
                  (.zip)
                </span>
              </h2>
              <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                {isAr
                  ? "حزمة تشغيل محلي نظيفة وخالية من الأسرار لتشغيل النظام داخل الشبكة المحلية للمدرسة أو الجامعة (LAN) لمدة تصل إلى 14 يوماً بدون إنترنت مع مزامنة تفاضلية تلقائية عبر edge_agent.py."
                  : "Deterministic, secret-free LAN server bundle allowing up to 14 days of autonomous campus operation with automatic cloud delta sync via edge_agent.py."}
              </p>

              {loading ? (
                <div className="rounded-xl border border-dashed border-slate-200 p-4 text-center text-xs text-slate-500">
                  {isAr ? "جاري حساب بصمة الحزمة..." : "Computing live package digest..."}
                </div>
              ) : (
                edgeKit && (
                  <div className="space-y-2 rounded-2xl border border-slate-200 bg-slate-50 p-3.5 text-[11px] dark:border-white/10 dark:bg-slate-800/60">
                    <div className="flex flex-wrap justify-between gap-2">
                      <span className="text-slate-500">{isAr ? "الملف والحجم" : "Package & Size"}:</span>
                      <span dir="ltr" className="font-mono font-bold">
                        {edgeKit.file_name} ({formatBytes(edgeKit.file_size_bytes)})
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {edgeKit.contents.map((fname) => (
                        <span
                          key={fname}
                          dir="ltr"
                          className="rounded-md bg-white px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-700 shadow-2xs ring-1 ring-slate-200 dark:bg-slate-900 dark:text-slate-300 dark:ring-white/10"
                        >
                          {fname}
                        </span>
                      ))}
                    </div>
                    <div className="space-y-1 border-t border-slate-200 pt-2 dark:border-white/10">
                      <div className="flex items-center justify-between">
                        <span className="font-mono font-bold text-slate-500">SHA-256</span>
                        <button
                          type="button"
                          onClick={() => void copySha("edge", edgeKit.sha256_checksum)}
                          className="font-bold text-amber-700 hover:underline dark:text-amber-300"
                        >
                          {copiedKey === "edge"
                            ? isAr
                              ? "✅ تم النسخ"
                              : "✅ Copied"
                            : isAr
                              ? "نسخ البصمة"
                              : "Copy SHA-256"}
                        </button>
                      </div>
                      <code dir="ltr" className="block break-all font-mono text-[10px] text-slate-600 dark:text-slate-300">
                        {edgeKit.sha256_checksum}
                      </code>
                    </div>
                  </div>
                )
              )}
            </div>

            <div className="mt-6 flex flex-wrap items-center gap-2.5 border-t border-slate-200 pt-4 dark:border-white/10">
              <a
                href={edgeKit?.download_url || "/api/v1/public/client-releases/campus-edge-kit.zip"}
                className="rounded-xl bg-amber-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-amber-700"
              >
                ⬇️ {isAr ? "تحميل حزمة خادم الحرم (campus-edge-kit.zip)" : "Download Campus Edge Kit (.zip)"}
              </a>
              {customEdgeRel && customEdgeRel.download_url && (
                <a
                  href={customEdgeRel.download_url}
                  className="rounded-xl border border-amber-300 px-3 py-2 text-[11px] font-bold text-amber-800 hover:bg-amber-50 dark:border-amber-500/40 dark:text-amber-200"
                >
                  {isAr ? `حزمة مخصصة v${customEdgeRel.version}` : `Custom Kit v${customEdgeRel.version}`}
                </a>
              )}
            </div>
          </article>
        </section>

        {/* Bilingual Windows / Ubuntu Campus Edge Deployment Steps */}
        <section className="rounded-3xl border border-slate-200/80 bg-white/85 p-6 shadow-sm backdrop-blur-md dark:border-white/10 dark:bg-slate-900/80">
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-4 dark:border-white/10">
            <div>
              <h2 className="text-base font-extrabold">
                {isAr
                  ? "دليل تشغيل خادم الحرم المحلي على الشبكة الداخلية (LAN)"
                  : "Campus Edge LAN Deployment Steps (Windows & Ubuntu)"}
              </h2>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                {isAr
                  ? "أربع خطوات لتشغيل قاعدة بيانات محلية ومزامنة آمنة مع سحابة edu-ye.online."
                  : "Four steps to launch an offline LAN campus node with signed delta sync to edu-ye.online."}
              </p>
            </div>
            <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-bold dark:border-white/10 dark:bg-slate-800">
              <button
                type="button"
                onClick={() => setEdgeTab("windows")}
                className={`rounded-lg px-3 py-1.5 ${
                  edgeTab === "windows"
                    ? "bg-white text-slate-900 shadow-2xs dark:bg-slate-900 dark:text-white"
                    : "text-slate-500"
                }`}
              >
                Windows 10/11 & Server
              </button>
              <button
                type="button"
                onClick={() => setEdgeTab("linux")}
                className={`rounded-lg px-3 py-1.5 ${
                  edgeTab === "linux"
                    ? "bg-white text-slate-900 shadow-2xs dark:bg-slate-900 dark:text-white"
                    : "text-slate-500"
                }`}
              >
                Ubuntu / Debian Linux
              </button>
            </div>
          </div>

          <div className="mt-4 grid gap-6 md:grid-cols-2">
            <ol className="list-decimal space-y-2.5 ps-5 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
              <li>
                {isAr
                  ? "حمّل ملف campus-edge-kit.zip وفكّ ضغطه على جهاز الخادم داخل شبكة المنشأة (LAN)."
                  : "Download campus-edge-kit.zip and extract it onto your campus LAN server."}
              </li>
              <li>
                {isAr
                  ? "من لوحة تحكم منشأتك (/dashboard) أنشئ عقدة Edge Node وانسخ رمز EDGE_SYNC_TOKEN."
                  : "In your institution /dashboard, register an Edge Node and copy your EDGE_SYNC_TOKEN."}
              </li>
              <li>
                {isAr
                  ? "انسخ .env.edge.example إلى .env.edge وأدخل نطاق المنشأة (EDGE_TENANT_SLUG) وكلمة مرور القاعدة المحلية ورمز المزامنة."
                  : "Copy .env.edge.example to .env.edge and fill in EDGE_TENANT_SLUG, EDGE_DB_PASSWORD, and EDGE_SYNC_TOKEN."}
              </li>
              <li>
                {isAr
                  ? "شغّل سكربت الإطلاق المرفق ليبدأ العمل المحلي والمزامنة التلقائية كل 30 ثانية."
                  : "Run the bundled launcher script to start local LAN operation and 30-second cloud delta sync."}
              </li>
            </ol>

            <pre
              dir="ltr"
              className="overflow-x-auto rounded-2xl border border-slate-800 bg-slate-950 p-4 font-mono text-[11px] leading-relaxed text-emerald-300"
            >
              {edgeTab === "windows"
                ? `# PowerShell (Windows 10/11 / Server)
Expand-Archive .\\campus-edge-kit.zip -DestinationPath C:\\EduCloudEdge
cd C:\\EduCloudEdge
Copy-Item .env.edge.example .env.edge
notepad .env.edge   # Fill EDGE_TENANT_SLUG, EDGE_SYNC_TOKEN, EDGE_DB_PASSWORD
.\\start-edge-windows.ps1`
                : `# Bash (Ubuntu 22.04+ / Debian 12+)
unzip campus-edge-kit.zip -d ~/educloud-edge
cd ~/educloud-edge
cp .env.edge.example .env.edge
nano .env.edge      # Fill EDGE_TENANT_SLUG, EDGE_SYNC_TOKEN, EDGE_DB_PASSWORD
chmod +x start-edge-linux.sh
./start-edge-linux.sh`}
            </pre>
          </div>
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
