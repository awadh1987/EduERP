"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  NextActionButton,
  NextThemeSwitcher,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";

export default function LoginForm() {
  const router = useRouter();
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [resetRequested, setResetRequested] = useState(false);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setSubmitting(true);
    try {
      const data = await clientApiFetch<{
        access_token: string;
        user: { roles: string[] };
      }>("/api/v1/auth/login", {
        method: "POST",
        locale,
        body: JSON.stringify({ identifier: identifier.trim(), password }),
      });

      const roles = data.user?.roles ?? [];
      const isFamily = roles.every((r) => r === "PARENT" || r === "STUDENT");
      router.push(isFamily ? "/portal" : "/dashboard");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Invalid credentials.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handlePasswordReset() {
    if (!identifier.trim()) {
      setErrorMsg(
        isAr
          ? "أدخل بريدك الإلكتروني أولاً لطلب إعادة تعيين كلمة المرور."
          : "Enter your email first to request a password reset.",
      );
      return;
    }
    try {
      await clientApiFetch("/api/v1/auth/forgot-password", {
        method: "POST",
        locale,
        body: JSON.stringify({ email: identifier.trim() }),
      });
      setResetRequested(true);
    } catch {
      setResetRequested(true);
    }
  }

  return (
    <div dir={dir} className="flex min-h-screen flex-col justify-between bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-4">
          <Link
            href="/"
            style={{ color: "var(--brand-primary)" }}
            className="text-base font-bold"
          >
            {isAr ? brand.brand_name_ar : brand.brand_name_en}
          </Link>
          <div className="flex items-center gap-2">
            <NextThemeSwitcher compact />
            <button
              type="button"
              onClick={toggleLocale}
              className="text-xs font-semibold text-slate-600 hover:text-slate-900"
            >
              {isAr ? "English" : "العربية"}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-md flex-1 items-center px-6 py-12">
        <div className="w-full rounded-lg border border-slate-200 bg-white p-7">
          <h1
            style={{ color: "var(--brand-primary)" }}
            className="text-xl font-bold"
          >
            {isAr ? "تسجيل الدخول إلى البوابة" : "Sign In to Institutional Portal"}
          </h1>
          <p className="mt-1 text-xs text-slate-500">
            {isAr
              ? "حسابات الإدارة، المعلمين، أولياء الأمور، والطلاب"
              : "Unified access for Administrators, Teachers, Parents, and Students"}
          </p>

          {errorMsg && (
            <div className="mt-4 rounded-md border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
              {errorMsg}
            </div>
          )}

          {resetRequested && (
            <div className="mt-4 rounded-md border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">
              {isAr
                ? "إذا كان الحساب مسجلاً، فقد تم إرسال رابط استعادة كلمة المرور عبر القنوات المفعلة."
                : "If an account matches, password reset instructions have been queued."}
            </div>
          )}

          <form onSubmit={handleLogin} className="mt-5 space-y-4 text-sm">
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {isAr ? "البريد الإلكتروني أو اسم المستخدم" : "Email or Username"}
              </label>
              <input
                required
                dir="ltr"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="principal@alnoor.edu.ye"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {isAr ? "كلمة المرور" : "Password"}
              </label>
              <input
                required
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <NextActionButton
              type="submit"
              variant="primary"
              pill
              disabled={submitting}
              className="w-full py-2.5 text-sm"
            >
              {submitting
                ? isAr
                  ? "جارٍ التحقق..."
                  : "Signing in..."
                : isAr
                  ? "دخول"
                  : "Sign In"}
            </NextActionButton>

            <div className="flex items-center justify-between pt-2 text-xs">
              <button
                type="button"
                onClick={handlePasswordReset}
                className="font-medium text-slate-600 hover:underline"
              >
                {isAr ? "نسيت كلمة المرور؟" : "Forgot password?"}
              </button>
              <Link href="/apply" className="font-medium text-slate-600 hover:underline">
                {isAr ? "تقديم طالب جديد" : "New Student Application"}
              </Link>
            </div>
          </form>
        </div>
      </main>

      {!brand.hide_platform_branding && (
        <footer className="py-4 text-center text-xs text-slate-400">
          {isAr ? "مدعوم من سحابة التعليم المدرسي" : "Powered by School Education Cloud"}
        </footer>
      )}
    </div>
  );
}
