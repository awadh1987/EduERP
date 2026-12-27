"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch, sanitizePublicAssetUrl } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { NextActionButton, NextThemeSwitcher } from "@/components/shared/PhaseE73ThemeAndPrimitives";

interface RecoveryOptions {
  smtp_configured?: boolean;
  supports_recovery_code?: boolean;
  support_phone?: string | null;
  support_email?: string | null;
  support_whatsapp_url?: string | null;
}

export default function ForgotPasswordPage() {
  const { locale, dir, isAr, brand, toggleLocale } = useLocale();
  const [tab, setTab] = useState<"email" | "recovery_key">("email");
  const [options, setOptions] = useState<RecoveryOptions | null>(null);

  // Mode A: Email / Channel Reset
  const [identifier, setIdentifier] = useState("");
  const [channel, setChannel] = useState<"EMAIL" | "WHATSAPP" | "SMS">("EMAIL");

  // Mode B: Instant Self-Reset via Personal Recovery Key (Works 100% without SMTP)
  const [rkIdentifier, setRkIdentifier] = useState("");
  const [recoveryCode, setRecoveryCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [rotatedKey, setRotatedKey] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const displayName = isAr ? brand.brand_name_ar : brand.brand_name_en;
  const safeLogoUrl = sanitizePublicAssetUrl(brand.logo_light_url);

  useEffect(() => {
    clientApiFetch<RecoveryOptions>("/api/v1/auth/recovery-options", { locale })
      .then((res) => {
        setOptions(res);
      })
      .catch(() => {});
  }, [locale]);

  async function handleEmailSubmit(e: React.FormEvent) {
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

  async function handleRecoveryKeySubmit(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setSuccessMsg(null);
    setRotatedKey(null);
    if (!rkIdentifier.trim() || !recoveryCode.trim()) return;
    if (newPassword !== confirmPassword) {
      setErrorMsg(isAr ? "كلمتا المرور غير متطابقتين." : "Passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      const res = await clientApiFetch<{ status: string; new_recovery_code?: string }>(
        "/api/v1/auth/reset-password-with-recovery-code",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            identifier: rkIdentifier.trim(),
            recovery_code: recoveryCode.trim(),
            new_password: newPassword,
          }),
        },
      );
      setSuccessMsg(
        isAr
          ? "تم تعيين كلمة المرور الجديدة بنجاح! يمكنك تسجيل الدخول الآن."
          : "Password updated instantly! You can now sign in with your new password.",
      );
      if (res.new_recovery_code) {
        setRotatedKey(res.new_recovery_code);
      }
      setRecoveryCode("");
      setNewPassword("");
      setConfirmPassword("");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : isAr ? "بيانات الاستعادة غير صحيحة." : "Recovery failed.");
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

      <main className="mx-auto flex w-full max-w-lg flex-1 items-center px-6 py-10">
        <div className="w-full space-y-5 rounded-2xl border border-slate-200 bg-white p-7 shadow-sm dark:border-white/10 dark:bg-slate-900">
          <div>
            <h1 style={{ color: "var(--brand-primary)" }} className="text-xl font-extrabold">
              {isAr ? "استعادة كلمة المرور" : "Password Recovery"}
            </h1>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {isAr
                ? "اختر طريقة الاستعادة المناسبة: عبر البريد الإلكتروني أو الاستعادة الفورية بمفتاح الأمان الشخصي."
                : "Choose your recovery method: Email Reset Link or Instant Reset via Personal Recovery Key."}
            </p>
          </div>

          {/* Two Clean Tabs */}
          <div className="grid grid-cols-2 gap-2 rounded-xl bg-slate-100 p-1 text-xs dark:bg-slate-800">
            <button
              type="button"
              onClick={() => {
                setTab("email");
                setErrorMsg(null);
                setSuccessMsg(null);
              }}
              className={`rounded-lg px-3 py-2 font-bold transition ${
                tab === "email"
                  ? "bg-white text-indigo-700 shadow-xs dark:bg-slate-900 dark:text-indigo-300"
                  : "text-slate-600 dark:text-slate-300"
              }`}
            >
              ✉️ {isAr ? "استعادة عبر البريد الإلكتروني" : "Email Reset Link"}
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("recovery_key");
                setErrorMsg(null);
                setSuccessMsg(null);
              }}
              className={`rounded-lg px-3 py-2 font-bold transition ${
                tab === "recovery_key"
                  ? "bg-white text-emerald-700 shadow-xs dark:bg-slate-900 dark:text-emerald-300"
                  : "text-slate-600 dark:text-slate-300"
              }`}
            >
              🔑 {isAr ? "استعادة فورية بمفتاح الأمان الشخصي" : "Instant Recovery Key"}
            </button>
          </div>

          {errorMsg && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs font-semibold text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/10 dark:text-rose-200">
              {errorMsg}
            </div>
          )}
          {successMsg && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs font-semibold text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/10 dark:text-emerald-200">
              {successMsg}
            </div>
          )}

          {rotatedKey && (
            <div className="space-y-2 rounded-xl border-2 border-emerald-400 bg-emerald-50 p-3.5 text-xs dark:bg-emerald-950/40">
              <div className="font-bold text-emerald-900 dark:text-emerald-200">
                {isAr
                  ? "🔑 تم تدوير مفتاح الأمان الشخصي — احفظ المفتاح الجديد الآن:"
                  : "🔑 Your Personal Recovery Key has been rotated — save the new key now:"}
              </div>
              <div dir="ltr" className="rounded-lg bg-white px-3 py-2 text-center font-mono text-sm font-extrabold tracking-widest text-slate-900">
                {rotatedKey}
              </div>
              <button
                type="button"
                onClick={async () => {
                  await navigator.clipboard.writeText(rotatedKey).catch(() => {});
                  setCopiedKey(true);
                }}
                className="w-full rounded-lg bg-emerald-600 py-1.5 font-bold text-white"
              >
                {copiedKey ? (isAr ? "✓ تم النسخ" : "✓ Copied") : isAr ? "📋 نسخ المفتاح الجديد" : "📋 Copy New Key"}
              </button>
            </div>
          )}

          {tab === "email" ? (
            <form onSubmit={handleEmailSubmit} className="space-y-4 text-sm">
              {options && options.smtp_configured === false && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-950/30 dark:text-amber-200">
                  {isAr
                    ? "ملاحظة: خادم البريد SMTP غير مربوط حالياً. يمكنك استخدام تبويب «استعادة فورية بمفتاح الأمان الشخصي» أو طلب رابط استعادة فوري عبر واتساب من الإدارة أدناه."
                    : "Note: Outbound SMTP is not configured yet. Use the Instant Recovery Key tab or request a 1-click WhatsApp reset link from your administration below."}
                </div>
              )}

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
            </form>
          ) : (
            <form onSubmit={handleRecoveryKeySubmit} className="space-y-3.5 text-sm">
              <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-3 text-xs text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-950/30 dark:text-emerald-200">
                {isAr
                  ? "يعمل 100% بدون الحاجة للبريد الإلكتروني! أدخل بريدك أو رقم هاتفك ومفتاح الأمان الشخصي الذي حفظته من صفحة «حسابي»."
                  : "Works 100% without SMTP! Enter your email/phone and the Personal Recovery Key saved from your Profile."}
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                  {isAr ? "البريد الإلكتروني أو الهاتف أو اسم المستخدم" : "Email, Phone, or Username"}
                </label>
                <input
                  required
                  dir="ltr"
                  value={rkIdentifier}
                  onChange={(e) => setRkIdentifier(e.target.value)}
                  placeholder="name@school.edu-ye.online"
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-white/15 dark:bg-slate-950"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                  {isAr ? "مفتاح الأمان الشخصي" : "Personal Recovery Key"}
                </label>
                <input
                  required
                  dir="ltr"
                  value={recoveryCode}
                  onChange={(e) => setRecoveryCode(e.target.value)}
                  placeholder="MSU-7K9P4-2X8MQ"
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm uppercase dark:border-white/15 dark:bg-slate-950"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                  {isAr ? "كلمة المرور الجديدة" : "New Password"}
                </label>
                <input
                  required
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder={isAr ? "8+ أحرف مع كبير وصغير ورقم ورمز" : "8+ chars, Upper, lower, digit, symbol"}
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
                    ? "جارٍ التحديث..."
                    : "Updating..."
                  : isAr
                    ? "🔑 تعيين كلمة المرور الجديدة فوراً"
                    : "🔑 Reset Password Instantly"}
              </NextActionButton>
            </form>
          )}

          {/* Helper Option: Contact Institution Admin via WhatsApp */}
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs dark:border-white/10 dark:bg-slate-950">
            <div className="font-bold text-slate-800 dark:text-slate-200">
              {isAr ? "تواصل مع إدارة المنشأة لإرسال رابط الاستعادة عبر واتساب" : "Need help? Request a 1-click WhatsApp reset link from your admin"}
            </div>
            <p className="mt-1 text-[11px] text-slate-500">
              {isAr
                ? "يمكن لمدير النظام أو الموارد البشرية توليد رابط استعادة فوري وإرساله لك مباشرة عبر واتساب."
                : "Your institution admin can generate a one-time password reset link and send it to you directly on WhatsApp."}
            </p>
            {options?.support_whatsapp_url && (
              <a
                href={options.support_whatsapp_url}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-2.5 inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 font-bold text-white hover:bg-emerald-700"
              >
                💬 {isAr ? "تواصل مع إدارة المنشأة عبر واتساب" : "Message Administration on WhatsApp"}
              </a>
            )}
          </div>

          <div className="flex items-center justify-between pt-1 text-xs">
            <Link href="/reset-password" className="font-semibold text-indigo-600 hover:underline">
              {isAr ? "لدي رمز OTP / رابط استعادة" : "I have a reset link / OTP"}
            </Link>
            <Link href="/login" className="text-slate-600 hover:underline dark:text-slate-300">
              {isAr ? "العودة لتسجيل الدخول" : "Back to Sign In"}
            </Link>
          </div>
        </div>
      </main>
    </div>
  );
}
