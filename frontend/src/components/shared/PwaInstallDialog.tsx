"use client";

import React, { useEffect } from "react";
import { useLocale } from "@/lib/i18n";
import {
  registerPwaServiceWorker,
  type PwaClientOs,
} from "@/lib/usePwaInstall";

export function PwaRuntimeRegistrar() {
  useEffect(() => {
    registerPwaServiceWorker();
  }, []);
  return null;
}

interface PwaInstallDialogProps {
  open: boolean;
  onClose: () => void;
  os: PwaClientOs;
  canNativePrompt: boolean;
  isInstalled: boolean;
  onTriggerNative?: () => void;
}

export function PwaInstallDialog({
  open,
  onClose,
  os,
  canNativePrompt,
  isInstalled,
  onTriggerNative,
}: PwaInstallDialogProps) {
  const { isAr, dir, brand } = useLocale();
  if (!open) return null;

  const appName = isAr ? brand.brand_name_ar : brand.brand_name_en;

  return (
    <div
      dir={dir}
      role="dialog"
      aria-modal="true"
      className="fixed inset-0 z-[120] flex items-center justify-center bg-slate-950/65 p-4 backdrop-blur-xs"
      onClick={onClose}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 text-slate-900 shadow-2xl dark:border-white/15 dark:bg-slate-900 dark:text-slate-100"
      >
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 pb-3 dark:border-white/10">
          <div className="flex items-center gap-3">
            <img
              src={
                brand.apple_touch_icon_url &&
                !brand.apple_touch_icon_url.endsWith("/default-school-logo.svg")
                  ? brand.apple_touch_icon_url
                  : "/brand/icon-192.png"
              }
              alt={appName}
              className="h-11 w-11 shrink-0 rounded-xl border border-indigo-200/60 bg-indigo-950/10 object-cover shadow-xs"
            />
            <div>
              <h3 className="text-base font-extrabold">
                {isAr ? `تثبيت تطبيق ${appName} (PWA)` : `Install ${appName} App (PWA)`}
              </h3>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                {isAr
                  ? "يعمل كتطبيق مستقل على الشاشة الرئيسية وسطح المكتب مع دعم العمل دون اتصال بالإنترنت."
                  : "Runs as a standalone desktop or mobile app with offline-first IndexedDB queuing."}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-lg px-2 py-1 text-sm font-bold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            ✕
          </button>
        </div>

        <div className="mt-4 space-y-3 text-xs leading-relaxed">
          {isInstalled ? (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 font-semibold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-950/50 dark:text-emerald-200">
              {isAr
                ? "✅ التطبيق مثبّت ويعمل حالياً بوضع التطبيق المستقل على هذا الجهاز."
                : "✅ The app is already installed and running in standalone mode on this device."}
            </div>
          ) : canNativePrompt && onTriggerNative ? (
            <div className="rounded-xl border border-indigo-200 bg-indigo-50 p-4 dark:border-indigo-500/30 dark:bg-indigo-950/40">
              <p className="font-semibold text-indigo-900 dark:text-indigo-200">
                {isAr
                  ? "متصفحك يدعم التثبيت المباشر بنقرة واحدة!"
                  : "Your browser supports 1-click native installation!"}
              </p>
              <button
                type="button"
                onClick={onTriggerNative}
                className="mt-3 rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white hover:bg-indigo-700"
              >
                📲 {isAr ? "تثبيت التطبيق الآن" : "Install App Now"}
              </button>
            </div>
          ) : null}

          {os === "ios" ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-white/10 dark:bg-slate-800/60">
              <div className="font-bold text-slate-900 dark:text-white">
                {isAr ? "خطوات التثبيت على iPhone / iPad (Safari):" : "Install on iPhone / iPad (Safari):"}
              </div>
              <ol className="mt-2 list-decimal space-y-1.5 ps-5 text-slate-700 dark:text-slate-300">
                <li>
                  {isAr
                    ? "افتح هذا الرابط في متصفح Safari ثم اضغط على زر المشاركة (Share ⬆️) أسفل الشاشة."
                    : "Open this page in Safari and tap the Share button (⬆️) at the bottom bar."}
                </li>
                <li>
                  {isAr
                    ? 'اختر "إضافة إلى الشاشة الرئيسية" (Add to Home Screen).'
                    : 'Scroll down and select "Add to Home Screen".'}
                </li>
                <li>
                  {isAr
                    ? 'اضغط "إضافة" (Add) ليظهر التطبيق بأيقونة منشأتك التعليمية مباشرة.'
                    : 'Tap "Add" to launch directly from your Home Screen.'}
                </li>
              </ol>
            </div>
          ) : os === "android" ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-white/10 dark:bg-slate-800/60">
              <div className="font-bold text-slate-900 dark:text-white">
                {isAr ? "خطوات التثبيت على Android (Chrome / Edge):" : "Install on Android (Chrome / Edge):"}
              </div>
              <ol className="mt-2 list-decimal space-y-1.5 ps-5 text-slate-700 dark:text-slate-300">
                <li>
                  {isAr
                    ? "اضغط على قائمة المتصفح (⋮) في أعلى الزاوية."
                    : "Tap the browser menu icon (⋮) in the top corner."}
                </li>
                <li>
                  {isAr
                    ? 'اختر "تثبيت التطبيق" (Install app) أو "إضافة إلى الشاشة الرئيسية".'
                    : 'Select "Install app" or "Add to Home screen".'}
                </li>
                <li>
                  {isAr
                    ? "أكّد التثبيت ليعمل التطبيق بملء الشاشة ويدعم المزامنة دون اتصال."
                    : "Confirm to install as a full-screen offline-ready Android app."}
                </li>
              </ol>
            </div>
          ) : (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-white/10 dark:bg-slate-800/60">
              <div className="font-bold text-slate-900 dark:text-white">
                {isAr
                  ? "خطوات التثبيت على Windows / macOS (Chrome أو Edge):"
                  : "Install on Windows / macOS (Chrome or Edge):"}
              </div>
              <ol className="mt-2 list-decimal space-y-1.5 ps-5 text-slate-700 dark:text-slate-300">
                <li>
                  {isAr
                    ? "انظر إلى أيقونة التثبيت (🖥️⬇) في شريط العنوان أعلى المتصفح."
                    : "Click the Install App icon (🖥️⬇) on the right side of the browser address bar."}
                </li>
                <li>
                  {isAr
                    ? 'أو افتح قائمة المتصفح ← "التطبيقات" ← "تثبيت هذا الموقع كتطبيق".'
                    : 'Or open Browser Menu → Apps → "Install this site as an app".'}
                </li>
                <li>
                  {isAr
                    ? "سيظهر اختصار مستقل على سطح المكتب وقائمة ابدأ بوضع نافذة تطبيق."
                    : "A dedicated shortcut will appear on your Desktop and Start Menu."}
                </li>
              </ol>
            </div>
          )}
        </div>

        <div className="mt-5 flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-bold text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            {isAr ? "إغلاق" : "Close"}
          </button>
        </div>
      </div>
    </div>
  );
}
