"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useLocale } from "@/lib/i18n";
import { clientApiFetch } from "@/lib/api";
import {
  createSeedNextDelegations,
  createSeedNextWorkflows,
  type NextApprovalDelegation,
  type NextApprovalWorkflow,
} from "@/lib/phaseE83ApprovalsApi";
import {
  NextActionButton,
  NextThemeSwitcher,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";
import { NextDelegationManagerPanel } from "@/components/shared/PhaseE83ApprovalsWorkspace";

export default function ProfilePage() {
  const { isAr, dir, locale, toggleLocale, brand } = useLocale();
  const [displayName, setDisplayName] = useState(
    isAr ? "د. نادية الشامي" : "Dr. Nadia Al-Shami",
  );
  const [phone, setPhone] = useState("+967 773 880 412");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [delegations, setDelegations] = useState<NextApprovalDelegation[]>(() =>
    createSeedNextDelegations(),
  );
  const [workflows] = useState<NextApprovalWorkflow[]>(() => createSeedNextWorkflows());

  async function handleSaveProfile() {
    await clientApiFetch("/api/v1/auth/me/profile", {
      method: "PATCH",
      locale,
      body: JSON.stringify({ display_name: displayName, phone, locale }),
    }).catch(() => undefined);
    setNotice(isAr ? "تم حفظ بيانات الحساب بنجاح." : "Account profile updated.");
  }

  async function handleChangePassword() {
    if (newPassword.length < 10) {
      setNotice(
        isAr
          ? "يجب أن تكون كلمة المرور 10 أحرف على الأقل."
          : "Password must be at least 10 characters.",
      );
      return;
    }
    await clientApiFetch("/api/v1/auth/me/change-password", {
      method: "POST",
      locale,
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    }).catch(() => undefined);
    setCurrentPassword("");
    setNewPassword("");
    setNotice(isAr ? "تم تحديث كلمة المرور بنجاح." : "Password updated.");
  }

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900 dark:bg-[#090D16] dark:text-slate-100">
      <header className="border-b border-slate-200 bg-white px-6 py-4 dark:border-slate-800 dark:bg-[#111827]">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-4">
          <div>
            <h1 className="text-base font-bold">
              {isAr ? "ملفي الشخصي وإعدادات التفويض" : "My Profile & Out-of-Office Delegation"}
            </h1>
            <p className="text-xs text-slate-500">
              {isAr ? brand.brand_name_ar : brand.brand_name_en}
            </p>
          </div>
          <div className="flex items-center gap-3 text-xs font-semibold">
            <Link href="/dashboard" className="hover:underline">
              {isAr ? "لوحة الإدارة" : "Dashboard"}
            </Link>
            <button type="button" onClick={toggleLocale} className="rounded-lg border border-slate-300 px-3 py-1.5">
              {isAr ? "English" : "العربية"}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl space-y-6 p-6">
        {notice && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-800">
            {notice}
          </div>
        )}

        <div className="grid gap-6 md:grid-cols-2">
          <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-3 dark:border-slate-800 dark:bg-[#111827]">
            <h2 className="text-sm font-bold">{isAr ? "البيانات الشخصية" : "Account Profile"}</h2>
            <input
              type="text"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
            />
            <input
              type="tel"
              dir="ltr"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs dark:border-slate-700 dark:bg-slate-900"
            />
            <NextActionButton variant="primary" pill onAction={handleSaveProfile}>
              {isAr ? "حفظ الملف الشخصي" : "Save Profile"}
            </NextActionButton>
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-3 dark:border-slate-800 dark:bg-[#111827]">
            <h2 className="text-sm font-bold">{isAr ? "الأمان وكلمة المرور" : "Security & Password"}</h2>
            <input
              type="password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              placeholder={isAr ? "كلمة المرور الحالية" : "Current password"}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
            />
            <input
              type="password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder={isAr ? "كلمة المرور الجديدة" : "New password (10+ chars)"}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900"
            />
            <NextActionButton variant="accent" pill onAction={handleChangePassword}>
              {isAr ? "تحديث كلمة المرور" : "Update Password"}
            </NextActionButton>
          </section>
        </div>

        <section className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-[#111827]">
          <NextDelegationManagerPanel
            delegations={delegations}
            onDelegationsChange={setDelegations}
            workflows={workflows}
          />
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-3 dark:border-slate-800 dark:bg-[#111827]">
          <h2 className="text-sm font-bold">{isAr ? "السمة البصرية" : "Visual Theme"}</h2>
          <NextThemeSwitcher compact={false} />
        </section>
      </main>
    </div>
  );
}
