"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  NextActionButton,
  NextThemeSwitcher,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";

interface ProfileResponse {
  user_id?: string;
  tenant_id?: string;
  username?: string;
  full_name_en?: string;
  full_name_ar?: string;
  email?: string | null;
  phone?: string | null;
  job_title_ar?: string | null;
  job_title_en?: string | null;
  bio_ar?: string | null;
  bio_en?: string | null;
  preferred_locale?: "ar" | "en";
  avatar_url?: string | null;
  roles?: string[];
  role_details?: Array<{ code: string; name_ar: string; name_en: string; description_ar?: string; description_en?: string }>;
  must_change_password?: boolean;
  has_recovery_code?: boolean;
  recovery_code_updated_at?: string | null;
  last_login_at?: string | null;
  password_changed_at?: string | null;
  staff_profile?: {
    employee_code?: string;
    designation_ar?: string;
    designation_en?: string;
    contract_type?: string;
  } | null;
  student_profile?: {
    admission_no?: string;
    status?: string;
  } | null;
}

export default function UserProfilePage() {
  const { isAr, dir, locale, toggleLocale } = useLocale();
  const [loading, setLoading] = useState(true);
  const [isPlatformUser, setIsPlatformUser] = useState(false);

  const [fullNameEn, setFullNameEn] = useState("");
  const [fullNameAr, setFullNameAr] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [jobTitleAr, setJobTitleAr] = useState("");
  const [jobTitleEn, setJobTitleEn] = useState("");
  const [bioAr, setBioAr] = useState("");
  const [bioEn, setBioEn] = useState("");
  const [avatarUrl, setAvatarUrl] = useState<string | null>(null);
  const [roles, setRoles] = useState<string[]>([]);
  const [roleDetails, setRoleDetails] = useState<Array<{ code: string; name_ar: string; name_en: string }>>([]);
  const [mustChangePassword, setMustChangePassword] = useState(false);
  const [hasRecoveryCode, setHasRecoveryCode] = useState(false);
  const [recoveryUpdatedAt, setRecoveryUpdatedAt] = useState<string | null>(null);
  const [lastLoginAt, setLastLoginAt] = useState<string | null>(null);
  const [staffSummary, setStaffSummary] = useState<ProfileResponse["staff_profile"]>(null);
  const [studentSummary, setStudentSummary] = useState<ProfileResponse["student_profile"]>(null);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  const [generatedRecoveryKey, setGeneratedRecoveryKey] = useState<string | null>(null);
  const [copiedRecoveryKey, setCopiedRecoveryKey] = useState(false);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const [generatingKey, setGeneratingKey] = useState(false);

  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadProfile = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      let me: ProfileResponse;
      try {
        me = await clientApiFetch<ProfileResponse>("/api/v1/users/me/profile", { locale });
        setIsPlatformUser(false);
      } catch {
        me = await clientApiFetch<ProfileResponse>("/api/v1/auth/me/profile", { locale });
        setIsPlatformUser(me.tenant_id === "platform");
      }
      setFullNameEn(me.full_name_en || "");
      setFullNameAr(me.full_name_ar || "");
      setEmail(me.email || "");
      setPhone(me.phone || "");
      setJobTitleAr(me.job_title_ar || "");
      setJobTitleEn(me.job_title_en || "");
      setBioAr(me.bio_ar || "");
      setBioEn(me.bio_en || "");
      setAvatarUrl(me.avatar_url || null);
      setRoles(Array.isArray(me.roles) ? me.roles : []);
      setRoleDetails(Array.isArray(me.role_details) ? me.role_details : []);
      setMustChangePassword(Boolean(me.must_change_password));
      setHasRecoveryCode(Boolean(me.has_recovery_code));
      setRecoveryUpdatedAt(me.recovery_code_updated_at || null);
      setLastLoginAt(me.last_login_at || null);
      setStaffSummary(me.staff_profile || null);
      setStudentSummary(me.student_profile || null);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load profile.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    void loadProfile();
  }, [loadProfile]);

  async function handleAvatarUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      setErrorMsg(isAr ? "الحد الأقصى لحجم الصورة 2 ميجابايت." : "Maximum avatar size is 2 MB.");
      return;
    }
    setUploadingAvatar(true);
    setNotice(null);
    setErrorMsg(null);
    const form = new FormData();
    form.append("file", file);
    try {
      const endpoint = isPlatformUser ? "/api/v1/auth/me/avatar" : "/api/v1/users/me/avatar";
      const res = await clientApiFetch<{ avatar_url?: string }>(endpoint, {
        method: "POST",
        locale,
        body: form,
      });
      setAvatarUrl(res.avatar_url || null);
      window.dispatchEvent(new Event("erp:profile-updated"));
      setNotice(isAr ? "تم رفع الصورة الشخصية وحفظها بنجاح." : "Profile picture uploaded and saved.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to upload avatar.");
    } finally {
      setUploadingAvatar(false);
    }
  }

  async function handleDeleteAvatar() {
    if (isPlatformUser) return;
    setUploadingAvatar(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/users/me/avatar", {
        method: "DELETE",
        locale,
      });
      setAvatarUrl(null);
      window.dispatchEvent(new Event("erp:profile-updated"));
      setNotice(isAr ? "تمت إزالة الصورة الشخصية." : "Profile picture removed.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to remove avatar.");
    } finally {
      setUploadingAvatar(false);
    }
  }

  async function handleSaveProfile() {
    setNotice(null);
    setErrorMsg(null);
    try {
      const endpoint = isPlatformUser ? "/api/v1/auth/me/profile" : "/api/v1/users/me/profile";
      await clientApiFetch(endpoint, {
        method: "PATCH",
        locale,
        body: JSON.stringify({
          full_name_en: fullNameEn.trim(),
          full_name_ar: fullNameAr.trim(),
          email: email.trim() || undefined,
          phone: phone.trim(),
          job_title_ar: jobTitleAr.trim(),
          job_title_en: jobTitleEn.trim(),
          bio_ar: bioAr.trim(),
          bio_en: bioEn.trim(),
          preferred_locale: locale,
        }),
      });
      window.dispatchEvent(new Event("erp:profile-updated"));
      setNotice(isAr ? "تم تحديث بيانات الحساب وحفظها بنجاح." : "Account profile updated and persisted.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save profile.");
    }
  }

  async function handleChangePassword() {
    setNotice(null);
    setErrorMsg(null);
    if (newPassword !== confirmPassword) {
      setErrorMsg(isAr ? "كلمتا المرور غير متطابقتين." : "New passwords do not match.");
      return;
    }
    if (newPassword.length < 8) {
      setErrorMsg(
        isAr
          ? "كلمة المرور الجديدة يجب أن لا تقل عن 8 أحرف وتشمل حرفاً كبيراً وصغيراً ورقماً ورمزاً."
          : "New password must be at least 8 characters with uppercase, lowercase, digit, and symbol.",
      );
      return;
    }
    try {
      const endpoint = isPlatformUser ? "/api/v1/auth/me/change-password" : "/api/v1/users/me/change-password";
      await clientApiFetch(endpoint, {
        method: "POST",
        locale,
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setMustChangePassword(false);
      window.dispatchEvent(new Event("erp:profile-updated"));
      setNotice(isAr ? "تم تحديث كلمة المرور بنجاح." : "Password updated successfully.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to change password.");
    }
  }

  async function handleGenerateRecoveryKey() {
    setGeneratingKey(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{
        recovery_code: string;
        recovery_code_updated_at?: string;
      }>("/api/v1/users/me/recovery-code", {
        method: "POST",
        locale,
      });
      setGeneratedRecoveryKey(res.recovery_code);
      setHasRecoveryCode(true);
      setRecoveryUpdatedAt(res.recovery_code_updated_at || new Date().toISOString());
      setCopiedRecoveryKey(false);
      setNotice(
        isAr
          ? "تم توليد مفتاح الاستعادة الشخصي بنجاح. يرجى حفظه الآن في مكان آمن."
          : "Personal Recovery Key generated. Save it securely right now.",
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to generate recovery key.");
    } finally {
      setGeneratingKey(false);
    }
  }

  async function copyRecoveryKey() {
    if (!generatedRecoveryKey) return;
    try {
      await navigator.clipboard.writeText(generatedRecoveryKey);
      setCopiedRecoveryKey(true);
      window.setTimeout(() => setCopiedRecoveryKey(false), 2500);
    } catch {
      // ignore
    }
  }

  const isFamily = roles.length > 0 && roles.every((r) => r === "PARENT" || r === "STUDENT");
  const initials = ((isAr ? fullNameAr : fullNameEn) || email || "U").slice(0, 2).toUpperCase();

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 px-4 py-8 text-slate-900 dark:bg-[#0B0F1A] dark:text-slate-100">
      <div className="mx-auto max-w-5xl space-y-6">
        {/* Top Header Card */}
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-[#111827]">
          <div className="flex items-center gap-4">
            {avatarUrl ? (
              <img
                src={avatarUrl}
                alt={isAr ? fullNameAr : fullNameEn}
                className="h-16 w-16 rounded-full border-2 border-indigo-200 object-cover dark:border-indigo-500/40"
              />
            ) : (
              <div className="flex h-16 w-16 items-center justify-center rounded-full bg-indigo-100 text-lg font-extrabold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                {initials}
              </div>
            )}
            <div>
              <h1 className="text-lg font-extrabold">{isAr ? "ملفي الشخصي وأمان الحساب" : "My Profile & Account Security"}</h1>
              <p className="font-mono text-xs text-slate-500">{email || "—"}</p>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {roleDetails.length > 0
                  ? roleDetails.map((r) => (
                      <span
                        key={r.code}
                        className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200"
                      >
                        {isAr ? r.name_ar : r.name_en}
                      </span>
                    ))
                  : roles.map((r) => (
                      <span
                        key={r}
                        className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200"
                      >
                        {r}
                      </span>
                    ))}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Link
              href={isPlatformUser ? "/super-admin" : isFamily ? "/portal" : "/dashboard"}
              className="rounded-xl border border-slate-300 px-3.5 py-2 text-xs font-semibold hover:bg-slate-50 dark:border-slate-700"
            >
              {isAr ? "العودة للوحة" : "Back to Workspace"}
            </Link>
            <button
              type="button"
              onClick={toggleLocale}
              className="rounded-xl border border-slate-300 px-3.5 py-2 text-xs font-semibold dark:border-slate-700"
            >
              {isAr ? "English" : "العربية"}
            </button>
          </div>
        </div>

        {mustChangePassword && (
          <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs font-bold text-amber-900 dark:border-amber-500/40 dark:bg-amber-950/40 dark:text-amber-200">
            ⚠️{" "}
            {isAr
              ? "يرجى تحديث كلمة المرور المؤقتة الآن لتأمين حسابك وإزالة تنبيه التفعيل."
              : "Please update your temporary password now to secure your account."}
          </div>
        )}

        {notice && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/40 dark:text-emerald-200">
            {notice}
          </div>
        )}
        {errorMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800 dark:border-rose-500/40 dark:bg-rose-950/40 dark:text-rose-200">
            {errorMsg}
          </div>
        )}

        {loading ? (
          <div className="rounded-2xl border bg-white p-8 text-center text-xs text-slate-500 dark:border-slate-800 dark:bg-[#111827]">
            {isAr ? "جاري تحميل بيانات الملف الشخصي..." : "Loading profile..."}
          </div>
        ) : (
          <>
            {/* Avatar Upload & Linked Record Card */}
            <div className="grid gap-6 md:grid-cols-3">
              <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 text-xs dark:border-slate-800 dark:bg-[#111827]">
                <h2 className="text-sm font-bold">{isAr ? "📷 الصورة الشخصية" : "📷 Profile Picture"}</h2>
                <div className="flex items-center gap-4">
                  {avatarUrl ? (
                    <img src={avatarUrl} alt="Avatar" className="h-20 w-20 rounded-full border object-cover" />
                  ) : (
                    <div className="flex h-20 w-20 items-center justify-center rounded-full bg-slate-100 text-xl font-extrabold text-slate-500 dark:bg-slate-800">
                      {initials}
                    </div>
                  )}
                  <div className="space-y-2">
                    <label className="inline-block cursor-pointer rounded-xl bg-indigo-600 px-3.5 py-2 font-bold text-white hover:bg-indigo-700">
                      {uploadingAvatar ? (isAr ? "جاري الرفع..." : "Uploading...") : isAr ? "رفع صورة جديدة" : "Upload Photo"}
                      <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp"
                        disabled={uploadingAvatar}
                        className="hidden"
                        onChange={(e) => void handleAvatarUpload(e)}
                      />
                    </label>
                    {avatarUrl && !isPlatformUser && (
                      <div>
                        <button
                          type="button"
                          disabled={uploadingAvatar}
                          onClick={() => void handleDeleteAvatar()}
                          className="rounded-lg border border-rose-200 px-3 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                        >
                          {isAr ? "حذف الصورة" : "Remove Photo"}
                        </button>
                      </div>
                    )}
                    <div className="text-[11px] text-slate-500">PNG / JPEG / WEBP · Max 2 MB</div>
                  </div>
                </div>
                {lastLoginAt && (
                  <div className="border-t pt-2.5 text-[11px] text-slate-500 dark:border-slate-800">
                    {isAr ? "آخر تسجيل دخول: " : "Last Sign-In: "}
                    <span className="font-mono">{new Date(lastLoginAt).toLocaleString(isAr ? "ar-YE" : "en-US")}</span>
                  </div>
                )}
                {staffSummary && (
                  <div className="rounded-lg bg-slate-50 p-2.5 text-[11px] dark:bg-slate-900">
                    <div className="font-bold text-indigo-700 dark:text-indigo-300">
                      {isAr ? "ملف الموظف المرتبط" : "Linked Staff Record"}
                    </div>
                    <div>
                      {staffSummary.employee_code} · {isAr ? staffSummary.designation_ar : staffSummary.designation_en}
                    </div>
                  </div>
                )}
                {studentSummary && (
                  <div className="rounded-lg bg-slate-50 p-2.5 text-[11px] dark:bg-slate-900">
                    <div className="font-bold text-emerald-700 dark:text-emerald-300">
                      {isAr ? "الملف الأكاديمي المرتبط" : "Linked Student Record"}
                    </div>
                    <div className="font-mono">
                      {studentSummary.admission_no} · {studentSummary.status}
                    </div>
                  </div>
                )}
              </section>

              {/* Personal & Bilingual Profile Fields */}
              <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 text-xs md:col-span-2 dark:border-slate-800 dark:bg-[#111827]">
                <h2 className="text-sm font-bold">{isAr ? "البيانات الشخصية والمهنية" : "Personal & Professional Details"}</h2>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="space-y-1">
                    <span className="font-semibold text-slate-600 dark:text-slate-300">{isAr ? "الاسم الكامل (عربي)" : "Full Name (AR)"}</span>
                    <input
                      type="text"
                      dir="rtl"
                      value={fullNameAr}
                      onChange={(e) => setFullNameAr(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="font-semibold text-slate-600 dark:text-slate-300">{isAr ? "الاسم الكامل (إنجليزي)" : "Full Name (EN)"}</span>
                    <input
                      type="text"
                      dir="ltr"
                      value={fullNameEn}
                      onChange={(e) => setFullNameEn(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="font-semibold text-slate-600 dark:text-slate-300">{isAr ? "البريد الإلكتروني" : "Email"}</span>
                    <input
                      type="email"
                      dir="ltr"
                      disabled={isPlatformUser}
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="font-semibold text-slate-600 dark:text-slate-300">{isAr ? "رقم الهاتف / واتساب" : "Phone / WhatsApp"}</span>
                    <input
                      type="tel"
                      dir="ltr"
                      value={phone}
                      onChange={(e) => setPhone(e.target.value)}
                      placeholder="+967 ..."
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-900"
                    />
                  </label>
                  {!isPlatformUser && (
                    <>
                      <label className="space-y-1">
                        <span className="font-semibold text-slate-600 dark:text-slate-300">{isAr ? "المسمى الوظيفي (عربي)" : "Job Title (AR)"}</span>
                        <input
                          type="text"
                          dir="rtl"
                          value={jobTitleAr}
                          onChange={(e) => setJobTitleAr(e.target.value)}
                          className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                        />
                      </label>
                      <label className="space-y-1">
                        <span className="font-semibold text-slate-600 dark:text-slate-300">{isAr ? "المسمى الوظيفي (إنجليزي)" : "Job Title (EN)"}</span>
                        <input
                          type="text"
                          dir="ltr"
                          value={jobTitleEn}
                          onChange={(e) => setJobTitleEn(e.target.value)}
                          className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                        />
                      </label>
                      <label className="space-y-1">
                        <span className="font-semibold text-slate-600 dark:text-slate-300">{isAr ? "نبذة تعريفية (عربي)" : "Bio (AR)"}</span>
                        <textarea
                          rows={2}
                          dir="rtl"
                          value={bioAr}
                          onChange={(e) => setBioAr(e.target.value)}
                          className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                        />
                      </label>
                      <label className="space-y-1">
                        <span className="font-semibold text-slate-600 dark:text-slate-300">{isAr ? "نبذة تعريفية (إنجليزي)" : "Bio (EN)"}</span>
                        <textarea
                          rows={2}
                          dir="ltr"
                          value={bioEn}
                          onChange={(e) => setBioEn(e.target.value)}
                          className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                        />
                      </label>
                    </>
                  )}
                </div>
                <NextActionButton variant="primary" pill onAction={handleSaveProfile} className="w-full sm:w-auto px-6">
                  {isAr ? "حفظ الملف الشخصي" : "Save Profile"}
                </NextActionButton>
              </section>
            </div>

            {/* Password & Personal Recovery Key */}
            <div className="grid gap-6 md:grid-cols-2">
              <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 text-xs dark:border-slate-800 dark:bg-[#111827]">
                <h2 className="text-sm font-bold">{isAr ? "🔒 تغيير كلمة المرور" : "🔒 Change Password"}</h2>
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
                  placeholder={isAr ? "كلمة المرور الجديدة (8+ أحرف، كبير، صغير، رقم، رمز)" : "New password (8+ chars, Upper, lower, digit, symbol)"}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                />
                <input
                  type="password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder={isAr ? "تأكيد كلمة المرور الجديدة" : "Confirm new password"}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                />
                <NextActionButton variant="primary" pill onAction={handleChangePassword} className="w-full">
                  {isAr ? "تحديث كلمة المرور" : "Update Password"}
                </NextActionButton>
              </section>

              {!isPlatformUser && (
                <section className="space-y-3 rounded-2xl border border-emerald-200 bg-white p-5 text-xs dark:border-emerald-500/30 dark:bg-[#111827]">
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-sm font-bold text-emerald-800 dark:text-emerald-200">
                      🔑 {isAr ? "مفتاح الاستعادة الشخصي (بدون بريد SMTP)" : "Personal Recovery Key (No-SMTP Self-Reset)"}
                    </h2>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                        hasRecoveryCode
                          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-200"
                          : "bg-amber-50 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
                      }`}
                    >
                      {hasRecoveryCode ? (isAr ? "مفعّل" : "Active") : isAr ? "غير مُولّد بعد" : "Not Set"}
                    </span>
                  </div>
                  <p className="text-slate-600 dark:text-slate-300">
                    {isAr
                      ? "قم بتوليد مفتاح أمان شخصي لمرة واحدة واحفظه في مكان آمن. يمكنك استخدامه في صفحة «نسيت كلمة المرور» لإعادة تعيين كلمة مرورك فوراً حتى لو لم يكن البريد الإلكتروني مفعّلاً."
                      : "Generate a one-time Personal Recovery Key and store it safely. Use it on Forgot Password to reset your password instantly even when SMTP email is not configured."}
                  </p>
                  {recoveryUpdatedAt && (
                    <div className="text-[11px] text-slate-500">
                      {isAr ? "آخر توليد: " : "Last generated: "}
                      <span className="font-mono">{new Date(recoveryUpdatedAt).toLocaleString(isAr ? "ar-YE" : "en-US")}</span>
                    </div>
                  )}

                  {generatedRecoveryKey && (
                    <div className="space-y-2 rounded-xl border-2 border-emerald-400 bg-emerald-50 p-3.5 dark:bg-emerald-950/40">
                      <div className="text-[11px] font-bold text-emerald-900 dark:text-emerald-200">
                        {isAr ? "⚠️ احفظ هذا المفتاح الآن (يظهر مرة واحدة فقط):" : "⚠️ Save this key now (shown only once):"}
                      </div>
                      <div
                        dir="ltr"
                        className="rounded-lg bg-white px-3 py-2 text-center font-mono text-base font-extrabold tracking-widest text-slate-900 dark:bg-slate-900 dark:text-white"
                      >
                        {generatedRecoveryKey}
                      </div>
                      <button
                        type="button"
                        onClick={() => void copyRecoveryKey()}
                        className="w-full rounded-lg bg-emerald-600 px-3 py-2 font-bold text-white hover:bg-emerald-700"
                      >
                        {copiedRecoveryKey
                          ? isAr
                            ? "✓ تم نسخ المفتاح!"
                            : "✓ Recovery Key Copied!"
                          : isAr
                            ? "📋 نسخ مفتاح الاستعادة"
                            : "📋 Copy Recovery Key"}
                      </button>
                    </div>
                  )}

                  <button
                    type="button"
                    disabled={generatingKey}
                    onClick={() => void handleGenerateRecoveryKey()}
                    className="w-full rounded-xl border border-emerald-600 bg-emerald-600 px-4 py-2.5 font-bold text-white hover:bg-emerald-700 disabled:opacity-60"
                  >
                    {generatingKey
                      ? isAr
                        ? "جاري التوليد..."
                        : "Generating..."
                      : hasRecoveryCode
                        ? isAr
                          ? "🔄 إعادة توليد مفتاح استعادة جديد"
                          : "🔄 Rotate Personal Recovery Key"
                        : isAr
                          ? "🔑 توليد مفتاح الاستعادة الشخصي"
                          : "🔑 Generate Personal Recovery Key"}
                  </button>
                </section>
              )}
            </div>

            <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-[#111827]">
              <h2 className="text-sm font-bold">{isAr ? "المظهر البصري" : "Visual Theme"}</h2>
              <NextThemeSwitcher compact={false} />
            </section>
          </>
        )}
      </div>
    </div>
  );
}
