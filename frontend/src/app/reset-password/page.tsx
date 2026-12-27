"use client";

import React, { Suspense, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { clientApiFetch, sanitizePublicAssetUrl } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { NextActionButton, NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";

function ResetPasswordInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const initialToken = searchParams.get("token") || searchParams.get("reset_token") || "";

  const [mode, setMode] = useState<"token" | "otp">(initialToken ? "token" : "token");
  const [resetToken, setResetToken] = useState(initialToken);
  const [identifier, setIdentifier] = useState("");
  const [otpCode, setOtpCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const displayName = isAr ? brand.brand_name_ar : brand.brand_name_en;
  const safeLogoUrl = sanitizePublicAssetUrl(brand.logo_light_url);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setSuccessMsg(null);
    if (newPassword !== confirmPassword) {
      setErrorMsg(isAr ? "كلمتا المرور غير متطابقتين." : "Passwords do not match.");
      return;
    }
    const payload: Record<string, string> = { new_password: newPassword };
    if (mode === "token") {
      if (!resetToken.trim()) {
        setErrorMsg(isAr ? "أدخل رمز الاستعادة." : "Enter your reset token.");
        return;
      }
      payload.reset_token = resetToken.trim();
    } else {
      if (!identifier.trim() || !otpCode.trim()) {
        setErrorMsg(isAr ? "أدخل المعرّف ورمز التحقق OTP." : "Enter your identifier and 6-digit OTP.");
        return;
      }
      payload.identifier = identifier.trim();
      payload.otp_code = otpCode.trim();
    }

    setSubmitting(true);
    try {
      await clientApiFetch("/api/v1/auth/reset-password", {
        method: "POST",
        locale,
        body: JSON.stringify(payload),
      });
      setSuccessMsg(
        isAr
          ? "تم تحديث كلمة المرور بنجاح. جاري التحويل إلى صفحة تسجيل الدخول..."
          : "Password updated successfully. Redirecting to sign in...",
      );
      window.setTimeout(() => router.push("/login"), 1600);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : isAr ? "فشل تحديث كلمة المرور." : "Password reset failed.");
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
            {isAr ? "تعيين كلمة مرور جديدة" : "Reset Password"}
          </h1>
          <div className="mt-4 flex gap-2">
            <button
              type="button"
              onClick={() => setMode("token")}
              className={`flex-1 rounded-lg px-3 py-1.5 text-xs font-bold ${
                mode === "token" ? "bg-indigo-600 text-white" : "border border-slate-300 dark:border-white/15"
              }`}
            >
              {isAr ? "باستخدام رمز الرابط" : "Reset Token"}
            </button>
            <button
              type="button"
              onClick={() => setMode("otp")}
              className={`flex-1 rounded-lg px-3 py-1.5 text-xs font-bold ${
                mode === "otp" ? "bg-indigo-600 text-white" : "border border-slate-300 dark:border-white/15"
              }`}
            >
              {isAr ? "باستخدام رمز OTP" : "6-Digit OTP"}
            </button>
          </div>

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
            {mode === "token" ? (
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                  {isAr ? "رمز إعادة التعيين" : "Reset Token"}
                </label>
                <input
                  required
                  dir="ltr"
                  value={resetToken}
                  onChange={(e) => setResetToken(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
                />
              </div>
            ) : (
              <>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                    {isAr ? "البريد الإلكتروني أو الهاتف" : "Email or Phone"}
                  </label>
                  <input
                    required
                    dir="ltr"
                    value={identifier}
                    onChange={(e) => setIdentifier(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                    {isAr ? "رمز التحقق OTP (6 أرقام)" : "6-Digit OTP"}
                  </label>
                  <input
                    required
                    dir="ltr"
                    value={otpCode}
                    onChange={(e) => setOtpCode(e.target.value)}
                    placeholder="123456"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm dark:border-white/15 dark:bg-slate-950"
                  />
                </div>
              </>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                {isAr ? "كلمة المرور الجديدة" : "New Password"}
              </label>
              <input
                required
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder={isAr ? "8+ أحرف مع حرف كبير وصغير ورقم ورمز" : "8+ chars, Upper, lower, digit, symbol"}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                {isAr ? "تأكيد كلمة المرور الجديدة" : "Confirm New Password"}
              </label>
              <input
                required
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
              />
            </div>

            <NextActionButton type="submit" variant="primary" pill disabled={submitting} className="w-full py-2.5 text-sm">
              {submitting
                ? isAr
                  ? "جارٍ الحفظ..."
                  : "Updating..."
                : isAr
                  ? "تحديث كلمة المرور"
                  : "Update Password"}
            </NextActionButton>

            <div className="pt-2 text-center text-xs">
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

export default function ResetPasswordPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-slate-50" />}>
      <ResetPasswordInner />
    </Suspense>
  );
}
