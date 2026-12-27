"use client";

import React, { useState } from "react";
import Link from "next/link";
import { clientApiFetch, sanitizePublicAssetUrl } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { NextActionButton, NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";

export default function ForgotPasswordPage() {
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const [identifier, setIdentifier] = useState("");
  const [channel, setChannel] = useState<"EMAIL" | "WHATSAPP" | "SMS">("EMAIL");
  const [submitting, setSubmitting] = useState(false);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const displayName = isAr ? brand.brand_name_ar : brand.brand_name_en;
  const safeLogoUrl = sanitizePublicAssetUrl(brand.logo_light_url);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setSuccessMsg(null);
    if (!identifier.trim()) return;
    setSubmitting(true);
    try {
      const res = await clientApiFetch<{ message?: string }>("/api/v1/auth/forgot-password", {
        method: "POST",
        locale,
        body: JSON.stringify({
          identifier: identifier.trim(),
          preferred_channel: channel,
        }),
      });
      setSuccessMsg(
        res.message ||
          (isAr
            ? "إذا كان هناك حساب نشط يطابق المعرّف المدخل، فقد تم إرسال تعليمات إعادة تعيين كلمة المرور."
            : "If an active account matches that identifier, password reset instructions have been queued."),
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : isAr ? "تعذر إرسال الطلب." : "Request failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div dir={dir} className="flex min-h-screen flex-col justify-between bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="border-b border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-4">
          <Link href="/" style={{ color: "var(--brand-primary)" }} className="flex items-center gap-2.5 text-base font-bold">
            {safeLogoUrl && (
              <img src={safeLogoUrl} alt={displayName} referrerPolicy="no-referrer" className="h-8 w-auto object-contain" />
            )}
            <span>{displayName}</span>
          </Link>
          <div className="flex items-center gap-2">
            <NextThemeSwitcher compact />
            <button type="button" onClick={toggleLocale} className="text-xs font-semibold text-slate-600 hover:underline dark:text-slate-300">
              {isAr ? "English" : "العربية"}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-md flex-1 items-center px-6 py-12">
        <div className="w-full rounded-xl border border-slate-200 bg-white p-7 shadow-sm dark:border-white/10 dark:bg-slate-900">
          <h1 style={{ color: "var(--brand-primary)" }} className="text-xl font-bold">
            {isAr ? "استعادة كلمة المرور" : "Forgot Password"}
          </h1>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            {isAr
              ? "أدخل بريدك الإلكتروني أو رقم هاتفك لاستلام رابط أو رمز OTP لإعادة التعيين."
              : "Enter your email, username, or phone to receive a one-time reset link and 6-digit OTP."}
          </p>

          {errorMsg && (
            <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/10 dark:text-rose-200">
              {errorMsg}
            </div>
          )}
          {successMsg && (
            <div className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/10 dark:text-emerald-200">
              {successMsg}
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-5 space-y-4 text-sm">
            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                {isAr ? "البريد الإلكتروني أو اسم المستخدم أو الهاتف" : "Email, Username, or Phone"}
              </label>
              <input
                required
                dir="ltr"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="name@school.edu-ye.online"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                {isAr ? "قناة الاستلام المفضلة" : "Preferred Delivery Channel"}
              </label>
              <select
                value={channel}
                onChange={(e) => setChannel(e.target.value as "EMAIL" | "WHATSAPP" | "SMS")}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
              >
                <option value="EMAIL">{isAr ? "البريد الإلكتروني" : "Email"}</option>
                <option value="WHATSAPP">{isAr ? "واتساب" : "WhatsApp"}</option>
                <option value="SMS">{isAr ? "رسالة نصية SMS" : "SMS"}</option>
              </select>
            </div>

            <NextActionButton type="submit" variant="primary" pill disabled={submitting} className="w-full py-2.5 text-sm">
              {submitting
                ? isAr
                  ? "جارٍ الإرسال..."
                  : "Sending..."
                : isAr
                  ? "إرسال تعليمات الاستعادة"
                  : "Send Reset Instructions"}
            </NextActionButton>

            <div className="flex items-center justify-between pt-2 text-xs">
              <Link href="/reset-password" className="font-semibold text-indigo-600 hover:underline">
                {isAr ? "لدي رمز OTP / رابط استعادة" : "I have a reset token / OTP"}
              </Link>
              <Link href="/login" className="text-slate-600 hover:underline dark:text-slate-300">
                {isAr ? "العودة لتسجيل الدخول" : "Back to Sign In"}
              </Link>
            </div>
          </form>
        </div>
      </main>
    </div>
  );
}
