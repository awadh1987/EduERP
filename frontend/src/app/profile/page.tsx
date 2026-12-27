"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  NextActionButton,
  NextThemeSwitcher,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";

export default function UserProfilePage() {
  const { isAr, dir, locale, toggleLocale } = useLocale();
  const [loading, setLoading] = useState(true);
  const [fullNameEn, setFullNameEn] = useState("");
  const [fullNameAr, setFullNameAr] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [roles, setRoles] = useState<string[]>([]);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    clientApiFetch<{
      full_name_en?: string;
      full_name_ar?: string;
      email?: string;
      phone?: string | null;
      roles?: string[];
    }>("/api/v1/auth/me/profile", { locale })
      .then((me) => {
        if (!active) return;
        setFullNameEn(me.full_name_en || "");
        setFullNameAr(me.full_name_ar || "");
        setEmail(me.email || "");
        setPhone(me.phone || "");
        setRoles(Array.isArray(me.roles) ? me.roles : []);
      })
      .catch((err: unknown) => {
        if (active) setErrorMsg(err instanceof Error ? err.message : "Failed to load profile.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [locale]);

  async function handleSaveProfile() {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/auth/me/profile", {
        method: "PATCH",
        locale,
        body: JSON.stringify({
          full_name_en: fullNameEn.trim(),
          full_name_ar: fullNameAr.trim(),
          phone: phone.trim(),
          preferred_locale: locale,
        }),
      });
      setNotice(isAr ? "تم تحديث بيانات الحساب وحفظها بنجاح." : "Account profile updated and persisted.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save profile.");
    }
  }

  async function handleChangePassword() {
    setNotice(null);
    setErrorMsg(null);
    if (newPassword.length < 8) {
      setErrorMsg(
        isAr
          ? "كلمة المرور الجديدة يجب أن لا تقل عن 8 أحرف وتشمل حرفاً كبيراً وصغيراً ورقماً ورمزاً."
          : "New password must be at least 8 characters with uppercase, lowercase, digit, and symbol.",
      );
      return;
    }
    try {
      await clientApiFetch("/api/v1/auth/me/change-password", {
        method: "POST",
        locale,
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setCurrentPassword("");
      setNewPassword("");
      setNotice(isAr ? "تم تحديث كلمة المرور بنجاح." : "Password updated successfully.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to change password.");
    }
  }

  const isFamily = roles.length > 0 && roles.every((r) => r === "PARENT" || r === "STUDENT");

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 px-4 py-8 text-slate-900 dark:bg-[#0B0F1A] dark:text-slate-100">
      <div className="mx-auto max-w-4xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-[#111827]">
          <div>
            <h1 className="text-lg font-bold">{isAr ? "ملفي الشخصي وإعدادات الحساب" : "My Profile & Account Security"}</h1>
            <p className="text-xs text-slate-500">{email} {roles.length > 0 ? `· ${roles.join(", ")}` : ""}</p>
          </div>
          <div className="flex items-center gap-2">
            <Link
              href={isFamily ? "/portal" : "/dashboard"}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold hover:bg-slate-50 dark:border-slate-700"
            >
              {isAr ? "العودة" : "Back"}
            </Link>
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700"
            >
              {isAr ? "English" : "العربية"}
            </button>
          </div>
        </div>

        {notice && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800">
            {notice}
          </div>
        )}
        {errorMsg && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-800">
            {errorMsg}
          </div>
        )}

        {loading ? (
          <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500">
            {isAr ? "جاري تحميل بيانات الملف الشخصي..." : "Loading profile..."}
          </div>
        ) : (
          <>
            <div className="grid gap-6 md:grid-cols-2">
              <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 text-xs dark:border-slate-800 dark:bg-[#111827]">
                <h2 className="text-sm font-bold">{isAr ? "البيانات الشخصية" : "Personal Details"}</h2>
                <input
                  type="text"
                  value={fullNameEn}
                  onChange={(e) => setFullNameEn(e.target.value)}
                  placeholder="Full Name (English)"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                />
                <input
                  type="text"
                  dir="rtl"
                  value={fullNameAr}
                  onChange={(e) => setFullNameAr(e.target.value)}
                  placeholder="الاسم الكامل (عربي)"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                />
                <input
                  type="tel"
                  dir="ltr"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  placeholder="+967 ..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-900"
                />
                <NextActionButton variant="primary" pill onAction={handleSaveProfile} className="w-full">
                  {isAr ? "حفظ الملف الشخصي" : "Save Profile"}
                </NextActionButton>
              </section>

              <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 text-xs dark:border-slate-800 dark:bg-[#111827]">
                <h2 className="text-sm font-bold">{isAr ? "تغيير كلمة المرور" : "Change Password"}</h2>
                <input
                  type="password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  placeholder={isAr ? "كلمة المرور الحالية" : "Current password"}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                />
                <input
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder={isAr ? "كلمة المرور الجديدة" : "New password"}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                />
                <NextActionButton variant="primary" pill onAction={handleChangePassword} className="w-full">
                  {isAr ? "تحديث كلمة المرور" : "Update Password"}
                </NextActionButton>
              </section>
            </div>

            <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-[#111827]">
              <h2 className="text-sm font-bold">{isAr ? "المظهر البصري" : "Visual Theme"}</h2>
              <NextThemeSwitcher compact={false} />
            </section>
          </>
        )}
      </div>
    </div>
  );
}
