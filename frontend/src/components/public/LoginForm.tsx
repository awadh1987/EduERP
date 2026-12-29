"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { clientApiFetch, sanitizePublicAssetUrl, sanitizeSafeRedirectUrl } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  NextActionButton,
  NextThemeSwitcher,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";

function isRootPlatformHostname(): boolean {
  if (typeof window === "undefined") return false;
  const host = window.location.hostname.toLowerCase();
  const base = (process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online").toLowerCase();
  return host === base || host === `www.${base}`;
}

export default function LoginForm({ isPlatformHost }: { isPlatformHost?: boolean } = {}) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const isPlatform = isPlatformHost ?? (brand.slug === "platform" || isRootPlatformHostname());
  const rawLogo = isPlatform
    ? brand.logo_light_url && !brand.logo_light_url.endsWith("/logo-light.svg")
      ? brand.logo_light_url
      : "/brand/eduerp-logo.png"
    : brand.logo_light_url && !brand.logo_light_url.endsWith("/default-school-logo.svg")
      ? brand.logo_light_url
      : "/brand/eduerp-logo.png";
  const safeLogoUrl = sanitizePublicAssetUrl(rawLogo) || "/brand/eduerp-logo.png";
  const displayName = isAr ? brand.brand_name_ar : brand.brand_name_en;
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [handoffPending, setHandoffPending] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [resetRequested, setResetRequested] = useState(false);
  const [forcePasswordModal, setForcePasswordModal] = useState<{ open: boolean; roles: string[] }>({
    open: false,
    roles: [],
  });
  const [newPersonalPassword, setNewPersonalPassword] = useState("");
  const [confirmPersonalPassword, setConfirmPersonalPassword] = useState("");
  const [activateBusy, setActivateBusy] = useState(false);
  const [activateError, setActivateError] = useState<string | null>(null);

  // Forward ?reset_token=... links directly to /reset-password
  useEffect(() => {
    const resetTok = searchParams.get("reset_token");
    if (resetTok) {
      router.replace(`/reset-password?reset_token=${encodeURIComponent(resetTok)}`);
    }
  }, [searchParams, router]);

  // Handle cross-subdomain session handoff (?handoff=<token>&next=/dashboard)
  useEffect(() => {
    const handoffToken = searchParams.get("handoff");
    if (!handoffToken || isPlatform) return;
    let cancelled = false;
    setHandoffPending(true);
    setErrorMsg(null);
    clientApiFetch<{ redirect_path?: string }>("/api/v1/auth/handoff/exchange", {
      method: "POST",
      locale,
      body: JSON.stringify({ handoff_token: handoffToken }),
    })
      .then((res) => {
        if (cancelled) return;
        const nextParam = searchParams.get("next");
        const safeNext =
          nextParam && nextParam.startsWith("/") && !nextParam.startsWith("//")
            ? nextParam
            : res.redirect_path || "/dashboard";
        router.replace(safeNext);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setHandoffPending(false);
        setErrorMsg(
          err instanceof Error
            ? err.message
            : isAr
              ? "انتهت صلاحية رمز التحويل. يرجى تسجيل الدخول مرة أخرى."
              : "Session handoff expired. Please sign in again.",
        );
      });
    return () => {
      cancelled = true;
    };
  }, [searchParams, locale, router, isAr]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setSubmitting(true);
    try {
      if (isPlatform) {
        const discovery = await clientApiFetch<{
          scope: "platform" | "tenant";
          redirect_url?: string;
          handoff_url?: string;
          dashboard_url?: string;
        }>("/api/v1/auth/discover-login", {
          method: "POST",
          locale,
          body: JSON.stringify({ identifier: identifier.trim(), password }),
        });

        if (discovery.scope === "platform" && discovery.redirect_url) {
          const safe = sanitizeSafeRedirectUrl(discovery.redirect_url, { allowSameDomainHttps: true });
          window.location.assign(safe || "/super-admin");
          return;
        }
        if (discovery.handoff_url) {
          const safe = sanitizeSafeRedirectUrl(discovery.handoff_url, { allowSameDomainHttps: true });
          if (safe) {
            window.location.assign(safe);
            return;
          }
          throw new Error("Blocked untrusted handoff redirect URL.");
        }
        if (discovery.dashboard_url) {
          const safe = sanitizeSafeRedirectUrl(discovery.dashboard_url, { allowSameDomainHttps: true });
          window.location.assign(safe || "/dashboard");
          return;
        }
      }

      const data = await clientApiFetch<{
        access_token: string;
        must_change_password?: boolean;
        dashboard_url?: string;
        portal_url?: string;
        user: { roles: string[]; must_change_password?: boolean };
      }>("/api/v1/auth/login", {
        method: "POST",
        locale,
        body: JSON.stringify({ identifier: identifier.trim(), password }),
      });

      const roles = data.user?.roles ?? [];
      if (data.must_change_password || data.user?.must_change_password) {
        setForcePasswordModal({ open: true, roles });
        return;
      }
      const isFamily = roles.length > 0 && roles.every((r) => r === "PARENT" || r === "STUDENT");
      const targetPath = isFamily ? "/portal" : "/dashboard";
      router.push(targetPath);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Invalid credentials.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleActivateFirstLoginPassword(e: React.FormEvent) {
    e.preventDefault();
    setActivateError(null);
    if (newPersonalPassword !== confirmPersonalPassword) {
      setActivateError(isAr ? "كلمتا المرور غير متطابقتين." : "Passwords do not match.");
      return;
    }
    setActivateBusy(true);
    try {
      await clientApiFetch("/api/v1/auth/complete-first-login-password", {
        method: "POST",
        locale,
        body: JSON.stringify({ new_password: newPersonalPassword }),
      });
      const roles = forcePasswordModal.roles;
      setForcePasswordModal({ open: false, roles: [] });
      const isFamily = roles.length > 0 && roles.every((r) => r === "PARENT" || r === "STUDENT");
      router.push(isFamily ? "/portal" : "/dashboard");
    } catch (err: unknown) {
      setActivateError(err instanceof Error ? err.message : "Password activation failed.");
    } finally {
      setActivateBusy(false);
    }
  }

  async function handlePasswordReset() {
    setErrorMsg(null);
    if (!identifier.trim()) {
      router.push("/forgot-password");
      return;
    }
    try {
      await clientApiFetch("/api/v1/auth/forgot-password", {
        method: "POST",
        locale,
        body: JSON.stringify({ identifier: identifier.trim() }),
      });
      setResetRequested(true);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : isAr ? "تعذر إرسال طلب الاستعادة." : "Password reset request failed.");
    }
  }

  return (
    <div dir={dir} className="flex min-h-screen flex-col justify-between bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-4">
          <Link
            href="/"
            style={{ color: "var(--brand-primary)" }}
            className="flex items-center gap-2.5 text-base font-bold"
          >
            {safeLogoUrl && (
              <img
                src={safeLogoUrl}
                alt={displayName}
                referrerPolicy="no-referrer"
                style={{ transform: "scale(var(--logo-scale, 1))" }}
                onError={(e) => {
                  const img = e.currentTarget;
                  if (!img.dataset.fallback) {
                    img.dataset.fallback = "1";
                    img.src = "/brand/eduerp-logo-128.png";
                  }
                }}
                className="h-9 w-auto object-contain transition-transform"
              />
            )}
            <span>{displayName}</span>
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
        <div className="w-full rounded-xl border border-slate-200 bg-white p-7 shadow-xs">
          {safeLogoUrl && (
            <div className="mb-4 flex items-center gap-3 border-b border-slate-100 pb-4">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200/80 bg-white p-1.5 shadow-2xs">
                <img
                  src={safeLogoUrl}
                  alt={displayName}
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
              <div className="min-w-0">
                <div className="truncate text-sm font-extrabold text-slate-900">{displayName}</div>
                {!isPlatform && (
                  <div className="truncate text-[11px] font-medium text-slate-500">
                    {isAr ? brand.brand_name_en : brand.brand_name_ar}
                  </div>
                )}
              </div>
            </div>
          )}
          <h1
            style={{ color: "var(--brand-primary)" }}
            className="text-xl font-bold"
          >
            {isPlatform
              ? isAr
                ? `تسجيل الدخول إلى ${brand.brand_name_ar}`
                : `Sign In to ${brand.brand_name_en}`
              : isAr
                ? "تسجيل الدخول إلى البوابة"
                : "Sign In to Institutional Portal"}
          </h1>
          <p className="mt-1 text-xs text-slate-500">
            {isPlatform
              ? isAr
                ? "أدخل بريدك الإلكتروني المؤسسي أو حساب إدارة المنصة ليتم توجيهك تلقائياً إلى نطاق منشأتك"
                : "Enter your school email or platform admin account to route automatically to your school subdomain"
              : isAr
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
              <label htmlFor="login-identifier" className="block text-xs font-semibold text-slate-700">
                {isAr ? "البريد الإلكتروني أو الرقم الأكاديمي أو اسم المستخدم" : "Email, Academic ID, or Username"}
              </label>
              <input
                id="login-identifier"
                name="username"
                autoComplete="username"
                required
                dir="ltr"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="principal@school.edu-ye.online"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div>
              <label htmlFor="login-password" className="block text-xs font-semibold text-slate-700">
                {isAr ? "كلمة المرور" : "Password"}
              </label>
              <input
                id="login-password"
                name="password"
                autoComplete="current-password"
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
              disabled={submitting || handoffPending}
              className="w-full py-2.5 text-sm"
            >
              {handoffPending
                ? isAr
                  ? "جارٍ نقلك إلى لوحة التحكم..."
                  : "Opening your school workspace..."
                : submitting
                  ? isAr
                    ? "جارٍ التحقق..."
                    : "Signing in..."
                  : isAr
                    ? "دخول"
                    : "Sign In"}
            </NextActionButton>

            <div className="flex items-center justify-between pt-2 text-xs">
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={handlePasswordReset}
                  className="font-medium text-slate-600 hover:underline"
                >
                  {isAr ? "نسيت كلمة المرور؟" : "Forgot password?"}
                </button>
                <Link href="/forgot-password" className="text-indigo-600 hover:underline">
                  {isAr ? "صفحة الاستعادة" : "Reset page"}
                </Link>
              </div>
              {isPlatform ? (
                <Link href="/register-school" className="font-semibold text-indigo-600 hover:underline">
                  {isAr ? "تسجيل منشأة تعليمية جديدة" : "Register Educational Institution"}
                </Link>
              ) : (
                <Link href="/apply" className="font-medium text-slate-600 hover:underline">
                  {isAr ? "تقديم طالب جديد" : "New Student Application"}
                </Link>
              )}
            </div>
          </form>
        </div>
      </main>

      {forcePasswordModal.open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-2xl">
            <h2 style={{ color: "var(--brand-primary)" }} className="text-lg font-bold">
              {isAr ? "تعيين كلمة المرور الشخصية (الدخول الأول)" : "Set Personal Password (First Login)"}
            </h2>
            <p className="mt-1 text-xs text-slate-600">
              {isAr
                ? "يرجى تعيين كلمة مرور شخصية قوية لتفعيل حسابك الجامعي قبل الدخول إلى البوابة."
                : "Please set a strong personal password to activate your account before entering."}
            </p>
            {activateError && (
              <div className="mt-3 rounded-md border border-rose-200 bg-rose-50 p-2.5 text-xs text-rose-700">
                {activateError}
              </div>
            )}
            <form onSubmit={handleActivateFirstLoginPassword} className="mt-4 space-y-3 text-sm">
              <div>
                <label htmlFor="login-new-password" className="block text-xs font-semibold text-slate-700">
                  {isAr ? "كلمة المرور الجديدة" : "New Password"}
                </label>
                <input
                  id="login-new-password"
                  name="new_password"
                  autoComplete="new-password"
                  required
                  type="password"
                  minLength={8}
                  dir="ltr"
                  value={newPersonalPassword}
                  onChange={(e) => setNewPersonalPassword(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label htmlFor="login-confirm-password" className="block text-xs font-semibold text-slate-700">
                  {isAr ? "تأكيد كلمة المرور" : "Confirm Password"}
                </label>
                <input
                  id="login-confirm-password"
                  name="confirm_password"
                  autoComplete="new-password"
                  required
                  type="password"
                  minLength={8}
                  dir="ltr"
                  value={confirmPersonalPassword}
                  onChange={(e) => setConfirmPersonalPassword(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <NextActionButton type="submit" variant="primary" pill disabled={activateBusy} className="w-full py-2 text-sm">
                {activateBusy ? (isAr ? "جارٍ التفعيل..." : "Activating...") : isAr ? "حفظ والدخول" : "Activate & Continue"}
              </NextActionButton>
            </form>
          </div>
        </div>
      )}

      {!brand.hide_platform_branding && (
        <footer className="py-4 text-center text-xs text-slate-400">
          {isAr ? "مدعوم من سحابة التعليم المؤسسي (EduCloud ERP)" : "Powered by EduCloud ERP"}
        </footer>
      )}
    </div>
  );
}
