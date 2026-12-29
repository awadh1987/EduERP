"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import { CrudModal } from "@/components/shared/CrudPrimitives";

interface RoleCatalogItem {
  id: string;
  code: string;
  name_en: string;
  name_ar: string;
  description_en: string;
  description_ar: string;
  is_system: boolean;
  user_count: number;
  permissions: string[];
  module_enabled?: boolean;
}

interface TenantUserItem {
  id: string;
  username: string;
  email: string | null;
  phone: string | null;
  full_name_en: string;
  full_name_ar: string;
  job_title_ar: string | null;
  job_title_en: string | null;
  bio_ar: string | null;
  bio_en: string | null;
  preferred_locale: "ar" | "en";
  avatar_url: string | null;
  is_active: boolean;
  must_change_password: boolean;
  pending_password_setup: boolean;
  has_recovery_code: boolean;
  last_login_at: string | null;
  password_changed_at: string | null;
  created_at: string | null;
  role_codes: string[];
  employee_code: string | null;
  admission_no: string | null;
}

interface UsersSummary {
  total_users: number;
  active_users: number;
  inactive_users: number;
  admins_finance_registrars: number;
  faculty_teachers: number;
  pending_password_setup: number;
}

interface ResetSharePayload {
  userName: string;
  purpose: string;
  reset_url: string;
  whatsapp_url: string;
  expires_in_minutes: number;
  smtp_configured: boolean;
  email_dispatched: boolean;
}

interface SmtpSettingsState {
  host: string;
  port: number;
  username: string;
  password: string;
  has_password: boolean;
  from_email: string;
  from_name: string;
  use_tls: boolean;
  use_ssl: boolean;
  is_enabled: boolean;
  last_tested_at: string | null;
  last_test_status: string | null;
  effective_source?: string;
  smtp_configured?: boolean;
}

function getInitials(nameAr?: string | null, nameEn?: string | null, isAr?: boolean): string {
  const src = (isAr ? nameAr || nameEn : nameEn || nameAr) || "U";
  const parts = src.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  return src.slice(0, 2).toUpperCase();
}

export default function TenantUsersAndRolesPanel() {
  const { isAr, dir, locale, brand } = useLocale();
  const [subTab, setSubTab] = useState<"directory" | "smtp">("directory");
  const [loading, setLoading] = useState(true);
  const [users, setUsers] = useState<TenantUserItem[]>([]);
  const [roles, setRoles] = useState<RoleCatalogItem[]>([]);
  const [summary, setSummary] = useState<UsersSummary>({
    total_users: 0,
    active_users: 0,
    inactive_users: 0,
    admins_finance_registrars: 0,
    faculty_teachers: 0,
    pending_password_setup: 0,
  });
  const [smtpConfigured, setSmtpConfigured] = useState(false);

  // Filters
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "inactive" | "pending">("all");

  // Alerts
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Create/Edit User Modal
  const [userModalOpen, setUserModalOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<TenantUserItem | null>(null);
  const [modalBusy, setModalBusy] = useState(false);
  const [modalErr, setModalErr] = useState<string | null>(null);
  const [avatarFile, setAvatarFile] = useState<File | null>(null);
  const [avatarPreview, setAvatarPreview] = useState<string | null>(null);
  const initialUserForm = useMemo(
    () => ({
      full_name_ar: "",
      full_name_en: "",
      email: "",
      phone: "",
      job_title_ar: "",
      job_title_en: "",
      preferred_locale: "ar" as "ar" | "en",
      is_active: true,
      role_codes: ["TEACHER"] as string[],
      credential_mode: "invite_link" as "invite_link" | "temp_password",
      initial_password: "",
      must_change_password: true,
    }),
    [],
  );
  const userDraft = usePersistedFormDraft("tenant_new_user", initialUserForm, {
    excludeKeys: ["initial_password"],
    enabled: !editingUser,
    tenantSlug: brand.slug,
  });
  const userForm = userDraft.values;
  const setUserForm = userDraft.setValues;

  // 1-Click Share Reset / Invite Link Modal
  const [shareModal, setShareModal] = useState<ResetSharePayload | null>(null);
  const [copiedLink, setCopiedLink] = useState(false);

  // SMTP Settings Tab (draft persists host/port/username/from fields, NEVER password)
  const initialSmtpForm = useMemo(
    () => ({
      host: "",
      port: 587,
      username: "",
      password: "",
      has_password: false,
      from_email: "",
      from_name: "",
      use_tls: true,
      use_ssl: false,
      is_enabled: false,
      last_tested_at: null as string | null,
      last_test_status: null as string | null,
    }),
    [],
  );
  const smtpDraft = usePersistedFormDraft<SmtpSettingsState & Record<string, unknown>>(
    "tenant_smtp_settings",
    initialSmtpForm,
    {
      excludeKeys: [
        "password",
        "has_password",
        "last_tested_at",
        "last_test_status",
        "effective_source",
        "smtp_configured",
      ],
      enabled: true,
      tenantSlug: brand.slug,
    },
  );
  const smtpForm = smtpDraft.values;
  const setSmtpForm = smtpDraft.setValues;
  const [smtpTestRecipient, setSmtpTestRecipient] = useState("");
  const [smtpBusy, setSmtpBusy] = useState(false);

  const roleMap = useMemo(() => {
    const m = new Map<string, RoleCatalogItem>();
    for (const r of roles) m.set(r.code, r);
    return m;
  }, [roles]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const qs = new URLSearchParams();
      if (search.trim()) qs.set("search", search.trim());
      if (roleFilter) qs.set("role", roleFilter);
      if (statusFilter === "active") qs.set("is_active", "true");
      else if (statusFilter === "inactive") qs.set("is_active", "false");
      else if (statusFilter === "pending") qs.set("pending_setup", "true");

      const [usersRes, rolesRes] = await Promise.all([
        clientApiFetch<{
          items?: TenantUserItem[];
          summary?: UsersSummary;
          smtp_configured?: boolean;
        }>(`/api/v1/users${qs.toString() ? `?${qs.toString()}` : ""}`, { locale }),
        clientApiFetch<RoleCatalogItem[]>("/api/v1/users/roles", { locale }).catch(() => []),
      ]);
      setUsers(Array.isArray(usersRes.items) ? usersRes.items : []);
      if (usersRes.summary) setSummary(usersRes.summary);
      setSmtpConfigured(Boolean(usersRes.smtp_configured));
      setRoles(Array.isArray(rolesRes) ? rolesRes : []);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load users.");
    } finally {
      setLoading(false);
    }
  }, [search, roleFilter, statusFilter, locale]);

  const loadSmtp = useCallback(async () => {
    try {
      const res = await clientApiFetch<SmtpSettingsState>("/api/v1/users/smtp-settings", { locale });
      setSmtpForm((prev) => {
        if (smtpDraft.hasRestoredDraft || smtpDraft.isDirty) {
          return {
            ...prev,
            has_password: Boolean(res.has_password),
            last_tested_at: res.last_tested_at || null,
            last_test_status: res.last_test_status || null,
            effective_source: res.effective_source,
            smtp_configured: res.smtp_configured,
          };
        }
        return {
          host: res.host || "",
          port: res.port || 587,
          username: res.username || "",
          password: "",
          has_password: Boolean(res.has_password),
          from_email: res.from_email || "",
          from_name: res.from_name || "",
          use_tls: res.use_tls !== false,
          use_ssl: Boolean(res.use_ssl),
          is_enabled: Boolean(res.is_enabled),
          last_tested_at: res.last_tested_at || null,
          last_test_status: res.last_test_status || null,
          effective_source: res.effective_source,
          smtp_configured: res.smtp_configured,
        };
      });
    } catch {
      // ignore if user lacks smtp read
    }
  }, [locale, setSmtpForm, smtpDraft.hasRestoredDraft, smtpDraft.isDirty]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (subTab === "smtp") void loadSmtp();
  }, [subTab, loadSmtp]);

  function openCreateUser() {
    setEditingUser(null);
    setModalErr(null);
    setAvatarFile(null);
    setAvatarPreview(null);
    userDraft.hydrateDraft(initialUserForm);
    setUserModalOpen(true);
  }

  function openEditUser(u: TenantUserItem) {
    setEditingUser(u);
    setModalErr(null);
    setAvatarFile(null);
    setAvatarPreview(u.avatar_url || null);
    setUserForm({
      full_name_ar: u.full_name_ar || "",
      full_name_en: u.full_name_en || "",
      email: u.email || "",
      phone: u.phone || "",
      job_title_ar: u.job_title_ar || "",
      job_title_en: u.job_title_en || "",
      preferred_locale: u.preferred_locale || "ar",
      is_active: u.is_active,
      role_codes: u.role_codes.length > 0 ? [...u.role_codes] : ["TEACHER"],
      credential_mode: "invite_link",
      initial_password: "",
      must_change_password: u.must_change_password,
    });
    setUserModalOpen(true);
  }

  function toggleRoleCode(code: string) {
    setUserForm((prev) => {
      const exists = prev.role_codes.includes(code);
      if (exists && prev.role_codes.length === 1) return prev;
      return {
        ...prev,
        role_codes: exists ? prev.role_codes.filter((c) => c !== code) : [...prev.role_codes, code],
      };
    });
  }

  function handleAvatarFilePick(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      setModalErr(isAr ? "الحد الأقصى لحجم الصورة 2 ميجابايت." : "Maximum image size is 2 MB.");
      return;
    }
    setModalErr(null);
    setAvatarFile(file);
    setAvatarPreview((prev) => {
      if (prev && prev.startsWith("blob:")) URL.revokeObjectURL(prev);
      return URL.createObjectURL(file);
    });
  }

  async function handleSaveUser() {
    setModalBusy(true);
    setModalErr(null);
    setNotice(null);
    try {
      if (!userForm.full_name_ar.trim() || !userForm.full_name_en.trim()) {
        setModalErr(isAr ? "الاسم بالعربية والإنجليزية مطلوب." : "Both Arabic and English names are required.");
        setModalBusy(false);
        return;
      }

      if (editingUser) {
        await clientApiFetch(`/api/v1/users/${editingUser.id}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify({
            full_name_ar: userForm.full_name_ar.trim(),
            full_name_en: userForm.full_name_en.trim(),
            email: userForm.email.trim() || undefined,
            phone: userForm.phone.trim(),
            job_title_ar: userForm.job_title_ar.trim(),
            job_title_en: userForm.job_title_en.trim(),
            preferred_locale: userForm.preferred_locale,
            is_active: userForm.is_active,
            must_change_password: userForm.must_change_password,
            role_codes: userForm.role_codes,
          }),
        });
        if (avatarFile) {
          const fd = new FormData();
          fd.append("file", avatarFile);
          await clientApiFetch(`/api/v1/users/${editingUser.id}/avatar`, {
            method: "POST",
            locale,
            body: fd,
          });
        }
        setNotice(isAr ? "تم تحديث بيانات المستخدم وصلاحياته بنجاح." : "User profile & roles updated.");
        setUserModalOpen(false);
      } else {
        if (userForm.credential_mode === "temp_password" && userForm.initial_password.length < 8) {
          setModalErr(
            isAr
              ? "كلمة المرور المؤقتة يجب أن لا تقل عن 8 أحرف مع حرف كبير وصغير ورقم ورمز."
              : "Temporary password must be at least 8 chars with upper, lower, digit, and symbol.",
          );
          setModalBusy(false);
          return;
        }
        const created = await clientApiFetch<{
          id: string;
          full_name_ar: string;
          full_name_en: string;
          invite?: {
            reset_url: string;
            whatsapp_url: string;
            expires_in_minutes: number;
            purpose: string;
            smtp_configured: boolean;
            email_dispatched: boolean;
          };
        }>("/api/v1/users", {
          method: "POST",
          locale,
          body: JSON.stringify({
            full_name_ar: userForm.full_name_ar.trim(),
            full_name_en: userForm.full_name_en.trim(),
            email: userForm.email.trim() || undefined,
            phone: userForm.phone.trim() || undefined,
            job_title_ar: userForm.job_title_ar.trim() || undefined,
            job_title_en: userForm.job_title_en.trim() || undefined,
            preferred_locale: userForm.preferred_locale,
            is_active: userForm.is_active,
            role_codes: userForm.role_codes,
            initial_password:
              userForm.credential_mode === "temp_password" ? userForm.initial_password : undefined,
            must_change_password: userForm.must_change_password,
            generate_invite_link: userForm.credential_mode === "invite_link",
          }),
        });
        if (avatarFile && created.id) {
          const fd = new FormData();
          fd.append("file", avatarFile);
          await clientApiFetch(`/api/v1/users/${created.id}/avatar`, {
            method: "POST",
            locale,
            body: fd,
          }).catch(() => {});
        }
        userDraft.clearDraft(initialUserForm);
        setUserModalOpen(false);
        setNotice(
          isAr
            ? `تم إنشاء حساب "${created.full_name_ar}" بنجاح.`
            : `User "${created.full_name_en}" created successfully.`,
        );
        if (created.invite) {
          setCopiedLink(false);
          setShareModal({
            userName: isAr ? created.full_name_ar : created.full_name_en,
            purpose: created.invite.purpose,
            reset_url: created.invite.reset_url,
            whatsapp_url: created.invite.whatsapp_url,
            expires_in_minutes: created.invite.expires_in_minutes,
            smtp_configured: created.invite.smtp_configured,
            email_dispatched: created.invite.email_dispatched,
          });
        }
      }
      await loadData();
    } catch (err: unknown) {
      setModalErr(err instanceof Error ? err.message : "Failed to save user.");
    } finally {
      setModalBusy(false);
    }
  }

  async function handleToggleActive(u: TenantUserItem) {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/users/${u.id}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ is_active: !u.is_active }),
      });
      setNotice(
        isAr
          ? `تم ${u.is_active ? "تعطيل" : "تفعيل"} حساب ${u.full_name_ar}.`
          : `${u.full_name_en} is now ${u.is_active ? "inactive" : "active"}.`,
      );
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update user status.");
    }
  }

  async function handleQuickPhotoUpload(u: TenantUserItem, e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setNotice(null);
    setErrorMsg(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      await clientApiFetch(`/api/v1/users/${u.id}/avatar`, {
        method: "POST",
        locale,
        body: fd,
      });
      setNotice(isAr ? `تم تحديث صورة ${u.full_name_ar} بنجاح.` : `Updated photo for ${u.full_name_en}.`);
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Photo upload failed.");
    }
  }

  async function handleIssueResetLink(u: TenantUserItem) {
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{
        purpose: string;
        reset_url: string;
        whatsapp_url: string;
        expires_in_minutes: number;
        smtp_configured: boolean;
        email_dispatched: boolean;
      }>(`/api/v1/users/${u.id}/issue-password-reset`, {
        method: "POST",
        locale,
      });
      setCopiedLink(false);
      setShareModal({
        userName: isAr ? u.full_name_ar : u.full_name_en,
        purpose: res.purpose,
        reset_url: res.reset_url,
        whatsapp_url: res.whatsapp_url,
        expires_in_minutes: res.expires_in_minutes,
        smtp_configured: res.smtp_configured,
        email_dispatched: res.email_dispatched,
      });
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to issue password reset link.");
    }
  }

  async function handleCopyResetLink(url: string) {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedLink(true);
      window.setTimeout(() => setCopiedLink(false), 2500);
    } catch {
      // fallback ignored
    }
  }

  async function handleSaveSmtp(e: React.FormEvent) {
    e.preventDefault();
    setSmtpBusy(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      const saved = await clientApiFetch<SmtpSettingsState>("/api/v1/users/smtp-settings", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          host: smtpForm.host.trim(),
          port: Number(smtpForm.port) || 587,
          username: smtpForm.username.trim() || null,
          password: smtpForm.password.trim() || undefined,
          from_email: smtpForm.from_email.trim() || null,
          from_name: smtpForm.from_name.trim() || null,
          use_tls: smtpForm.use_tls,
          use_ssl: smtpForm.use_ssl,
          is_enabled: smtpForm.is_enabled,
        }),
      });
      const savedSmtpState: SmtpSettingsState & Record<string, unknown> = {
        ...smtpForm,
        password: "",
        has_password: Boolean(saved.has_password),
        is_enabled: Boolean(saved.is_enabled),
        effective_source: saved.effective_source,
        smtp_configured: saved.smtp_configured,
      };
      smtpDraft.clearDraft(savedSmtpState);
      setSmtpConfigured(Boolean(saved.smtp_configured));
      setNotice(isAr ? "تم حفظ إعدادات خادم البريد SMTP للمنشأة بنجاح." : "Tenant SMTP settings saved.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save SMTP settings.");
    } finally {
      setSmtpBusy(false);
    }
  }

  async function handleTestSmtp() {
    setSmtpBusy(true);
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{ recipient: string }>("/api/v1/users/smtp-settings/test", {
        method: "POST",
        locale,
        body: JSON.stringify({ recipient_email: smtpTestRecipient.trim() || undefined }),
      });
      setNotice(
        isAr
          ? `تم إرسال رسالة الاختبار بنجاح إلى ${res.recipient}.`
          : `Test email sent successfully to ${res.recipient}.`,
      );
      await loadSmtp();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "SMTP test failed.");
    } finally {
      setSmtpBusy(false);
    }
  }

  return (
    <div dir={dir} className="space-y-4">
      {/* Header & Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
        <div>
          <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
            {isAr ? "👥 المستخدمون والصلاحيات (إدارة الحسابات والدخول)" : "👥 Users, Roles & Access Provisioning"}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            {isAr
              ? "أنشئ حسابات الإدارة والمالية والقبول والهيئة التدريسية، خصّص الأدوار، ارفع الصور الشخصية، وأرسل روابط التفعيل بضغطة واحدة عبر واتساب أو البريد."
              : "Provision admin, finance, registrar, and faculty accounts with multi-role RBAC, profile photos, and 1-click WhatsApp/Email password links."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <button
            type="button"
            onClick={() => setSubTab("directory")}
            className={`rounded-xl px-3.5 py-2 font-bold transition ${
              subTab === "directory"
                ? "bg-indigo-600 text-white shadow-xs"
                : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
            }`}
          >
            {isAr ? `دليل المستخدمين (${summary.total_users})` : `User Directory (${summary.total_users})`}
          </button>
          <button
            type="button"
            onClick={() => setSubTab("smtp")}
            className={`rounded-xl px-3.5 py-2 font-bold transition ${
              subTab === "smtp"
                ? "bg-indigo-600 text-white shadow-xs"
                : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
            }`}
          >
            ✉️ {isAr ? "إعدادات البريد SMTP للمنشأة" : "Tenant SMTP Settings"}
            <span
              className={`ms-1.5 inline-block h-2 w-2 rounded-full ${
                smtpConfigured ? "bg-emerald-400" : "bg-amber-400"
              }`}
            />
          </button>
          <button
            type="button"
            onClick={openCreateUser}
            className="rounded-xl bg-emerald-600 px-4 py-2 font-bold text-white shadow-xs hover:bg-emerald-700"
          >
            + {isAr ? "إضافة مستخدم جديد" : "Add New User"}
          </button>
        </div>
      </div>

      {/* KPI Ribbon */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-[11px] font-semibold text-slate-500">{isAr ? "إجمالي الحسابات" : "Total Users"}</div>
          <div className="mt-1 text-2xl font-extrabold text-slate-900 dark:text-white">{summary.total_users}</div>
          <div className="mt-0.5 text-[11px] text-emerald-600">
            {isAr ? `${summary.active_users} نشط · ${summary.inactive_users} معطّل` : `${summary.active_users} active · ${summary.inactive_users} inactive`}
          </div>
        </div>
        <div className="rounded-xl border border-indigo-200 bg-indigo-50/50 p-4 dark:border-indigo-500/30 dark:bg-indigo-950/20">
          <div className="text-[11px] font-semibold text-indigo-700 dark:text-indigo-300">
            {isAr ? "الإدارة والمالية والتسجيل" : "Admins, Finance & Registrars"}
          </div>
          <div className="mt-1 text-2xl font-extrabold text-indigo-900 dark:text-indigo-100">
            {summary.admins_finance_registrars}
          </div>
          <div className="mt-0.5 text-[11px] text-indigo-600 dark:text-indigo-400">
            {isAr ? "صلاحيات تنفيذية ومالية وأكاديمية" : "Executive, bursar & registrar roles"}
          </div>
        </div>
        <div className="rounded-xl border border-teal-200 bg-teal-50/50 p-4 dark:border-teal-500/30 dark:bg-teal-950/20">
          <div className="text-[11px] font-semibold text-teal-700 dark:text-teal-300">
            {isAr ? "الكادر التدريسي / المعلمون" : "Faculty / Teachers"}
          </div>
          <div className="mt-1 text-2xl font-extrabold text-teal-900 dark:text-teal-100">
            {summary.faculty_teachers}
          </div>
          <div className="mt-0.5 text-[11px] text-teal-600 dark:text-teal-400">
            {isAr ? "حسابات التدريس وLMS والدرجات" : "Teaching, LMS & gradebook accounts"}
          </div>
        </div>
        <div className="rounded-xl border border-amber-200 bg-amber-50/50 p-4 dark:border-amber-500/30 dark:bg-amber-950/20">
          <div className="text-[11px] font-semibold text-amber-800 dark:text-amber-300">
            {isAr ? "بانتظار تعيين كلمة المرور" : "Pending Password Setup"}
          </div>
          <div className="mt-1 text-2xl font-extrabold text-amber-900 dark:text-amber-100">
            {summary.pending_password_setup}
          </div>
          <div className="mt-0.5 text-[11px] text-amber-700 dark:text-amber-400">
            {isAr ? "استخدم رابط واتساب الفوري للتفعيل" : "Use 1-click WhatsApp link to activate"}
          </div>
        </div>
      </div>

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

      {subTab === "directory" && (
        <div className="space-y-3">
          {/* Search & Filters */}
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3 text-xs dark:border-white/10 dark:bg-slate-900">
            <input
              id="users-directory-search"
              name="users_search"
              aria-label={isAr ? "بحث في دليل المستخدمين" : "Search user directory"}
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={
                isAr
                  ? "ابحث بالاسم، البريد الإلكتروني، الهاتف، أو المسمى الوظيفي..."
                  : "Search by name, email, phone, or job title..."
              }
              className="min-w-[220px] flex-1 rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
            <select
              id="users-directory-role-filter"
              name="users_role_filter"
              aria-label={isAr ? "تصفية حسب الدور" : "Filter by role"}
              value={roleFilter}
              onChange={(e) => setRoleFilter(e.target.value)}
              className="rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            >
              <option value="">{isAr ? "جميع الأدوار" : "All Roles"}</option>
              {roles.map((r) => (
                <option key={r.code} value={r.code}>
                  {isAr ? r.name_ar : r.name_en} ({r.user_count})
                </option>
              ))}
            </select>
            <select
              id="users-directory-status-filter"
              name="users_status_filter"
              aria-label={isAr ? "تصفية حسب الحالة" : "Filter by status"}
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as "all" | "active" | "inactive" | "pending")}
              className="rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            >
              <option value="all">{isAr ? "كل الحالات" : "All Statuses"}</option>
              <option value="active">{isAr ? "نشط فقط" : "Active Only"}</option>
              <option value="pending">{isAr ? "بانتظار التفعيل" : "Pending Setup"}</option>
              <option value="inactive">{isAr ? "معطّل" : "Inactive"}</option>
            </select>
            <button
              type="button"
              onClick={() => void loadData()}
              className="rounded-lg border border-slate-300 px-3 py-2 font-semibold hover:bg-slate-50 dark:border-white/15"
            >
              {isAr ? "تحديث" : "Refresh"}
            </button>
          </div>

          {/* Directory Table */}
          {loading ? (
            <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
              {isAr ? "جاري تحميل دليل المستخدمين..." : "Loading user directory..."}
            </div>
          ) : users.length === 0 ? (
            <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
              {isAr ? "لا توجد حسابات مطابقة لمعايير البحث." : "No matching users found."}
            </div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
              <table className="w-full text-start text-xs">
                <thead className="border-b bg-slate-50 text-slate-600 dark:border-white/10 dark:bg-slate-800 dark:text-slate-300">
                  <tr>
                    <th className="px-4 py-3">{isAr ? "المستخدم والمسمى" : "User & Title"}</th>
                    <th className="px-4 py-3">{isAr ? "التواصل" : "Contact"}</th>
                    <th className="px-4 py-3">{isAr ? "الأدوار والصلاحيات" : "Roles"}</th>
                    <th className="px-4 py-3">{isAr ? "آخر دخول / الحالة" : "Last Login / Status"}</th>
                    <th className="px-4 py-3">{isAr ? "إجراءات سريعة" : "Quick Actions"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y dark:divide-white/5">
                  {users.map((u) => (
                    <tr key={u.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-3">
                          {u.avatar_url ? (
                            <img
                              src={u.avatar_url}
                              alt={isAr ? u.full_name_ar : u.full_name_en}
                              className="h-10 w-10 shrink-0 rounded-full border border-slate-200 object-cover dark:border-white/15"
                            />
                          ) : (
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-indigo-100 text-xs font-extrabold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                              {getInitials(u.full_name_ar, u.full_name_en, isAr)}
                            </div>
                          )}
                          <div>
                            <div className="font-bold text-slate-900 dark:text-white">
                              {isAr ? u.full_name_ar : u.full_name_en}
                            </div>
                            <div className="text-[11px] text-slate-500">
                              {isAr ? u.job_title_ar || u.full_name_en : u.job_title_en || u.full_name_ar}
                            </div>
                            {u.employee_code && (
                              <span className="mt-0.5 inline-block rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                {u.employee_code}
                              </span>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3 font-mono text-[11px]">
                        <div>{u.email || "—"}</div>
                        {u.phone && <div className="text-slate-500">{u.phone}</div>}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1">
                          {u.role_codes.length === 0 ? (
                            <span className="text-slate-400">—</span>
                          ) : (
                            u.role_codes.map((rc) => {
                              const meta = roleMap.get(rc);
                              return (
                                <span
                                  key={rc}
                                  className="rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-bold text-indigo-700 dark:border-indigo-500/30 dark:bg-indigo-500/15 dark:text-indigo-200"
                                >
                                  {meta ? (isAr ? meta.name_ar : meta.name_en) : rc}
                                </span>
                              );
                            })
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-col gap-1">
                          <span
                            className={`inline-flex w-fit items-center rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              u.is_active
                                ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-200"
                                : "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400"
                            }`}
                          >
                            {u.is_active ? (isAr ? "نشط" : "Active") : isAr ? "معطّل" : "Inactive"}
                          </span>
                          {u.must_change_password && (
                            <span className="inline-flex w-fit items-center rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-800 dark:bg-amber-500/20 dark:text-amber-200">
                              {isAr ? "بانتظار تعيين كلمة المرور" : "Pending Password"}
                            </span>
                          )}
                          <span className="text-[10px] text-slate-500">
                            {u.last_login_at
                              ? new Date(u.last_login_at).toLocaleDateString(isAr ? "ar-YE" : "en-US")
                              : isAr
                                ? "لم يسجل دخول بعد"
                                : "Never signed in"}
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => openEditUser(u)}
                            className="rounded-lg border border-slate-200 px-2.5 py-1 font-semibold text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:text-slate-200"
                          >
                            {isAr ? "تعديل الأدوار/الملف" : "Edit Roles"}
                          </button>
                          <label className="cursor-pointer rounded-lg border border-sky-200 bg-sky-50 px-2.5 py-1 font-semibold text-sky-700 hover:bg-sky-100 dark:border-sky-500/30 dark:bg-sky-500/15 dark:text-sky-200">
                            📷 {isAr ? "صورة" : "Photo"}
                            <input
                              id={`user-photo-upload-${u.id}`}
                              name={`user_photo_${u.id}`}
                              type="file"
                              accept="image/png,image/jpeg,image/webp"
                              className="hidden"
                              onChange={(e) => void handleQuickPhotoUpload(u, e)}
                            />
                          </label>
                          {u.is_active && (
                            <button
                              type="button"
                              onClick={() => void handleIssueResetLink(u)}
                              className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 font-bold text-emerald-700 hover:bg-emerald-100 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200"
                            >
                              🔑 {isAr ? "رابط تعيين + واتساب" : "Reset Link + WA"}
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => void handleToggleActive(u)}
                            className={`rounded-lg border px-2.5 py-1 font-semibold ${
                              u.is_active
                                ? "border-rose-200 text-rose-700 hover:bg-rose-50"
                                : "border-emerald-200 text-emerald-700 hover:bg-emerald-50"
                            }`}
                          >
                            {u.is_active ? (isAr ? "تعطيل" : "Disable") : isAr ? "تفعيل" : "Enable"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {subTab === "smtp" && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3 dark:border-white/10">
            <div>
              <h3 className="text-sm font-bold">
                {isAr ? "✉️ إعدادات خادم البريد الصادر (Tenant SMTP)" : "✉️ Tenant Outbound SMTP Settings"}
              </h3>
              <p className="mt-0.5 text-slate-500">
                {isAr
                  ? "اختياري: اربط بريد مؤسستك لإرسال روابط التفعيل واستعادة كلمة المرور تلقائياً عبر البريد (وبدونها تعمل روابط واتساب ومفاتيح الاستعادة الشخصية 100%)."
                  : "Optional: Connect your institution's SMTP server to email invite and reset links automatically (WhatsApp links and Personal Recovery Keys work 100% without SMTP)."}
              </p>
            </div>
            <span
              className={`rounded-full px-3 py-1 font-bold ${
                smtpConfigured
                  ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-200"
                  : "bg-amber-50 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200"
              }`}
            >
              {smtpConfigured
                ? isAr
                  ? "البريد مفعّل وجاهز"
                  : "SMTP Active"
                : isAr
                  ? "غير مفعّل (وضع واتساب/مفتاح الأمان)"
                  : "Not Configured (WhatsApp / Key Mode)"}
            </span>
          </div>

          <form onSubmit={handleSaveSmtp} className="mt-4 grid gap-3 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <DraftStatusBar
                isAr={isAr}
                hasRestoredDraft={smtpDraft.hasRestoredDraft}
                isDirty={smtpDraft.isDirty}
                lastSavedAt={smtpDraft.lastSavedAt}
                onReset={() => smtpDraft.clearDraft(initialSmtpForm)}
              />
            </div>
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "خادم SMTP (Host)" : "SMTP Host"}</span>
              <input
                id="tenant-smtp-host"
                name="smtp_host"
                dir="ltr"
                value={smtpForm.host}
                onChange={(e) => setSmtpForm({ ...smtpForm, host: e.target.value })}
                placeholder="smtp.gmail.com"
                className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "المنفذ (Port)" : "Port"}</span>
              <input
                id="tenant-smtp-port"
                name="smtp_port"
                type="number"
                dir="ltr"
                value={smtpForm.port}
                onChange={(e) => setSmtpForm({ ...smtpForm, port: Number(e.target.value) })}
                className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "اسم المستخدم (Username)" : "SMTP Username"}</span>
              <input
                id="tenant-smtp-username"
                name="smtp_username"
                autoComplete="username"
                dir="ltr"
                value={smtpForm.username}
                onChange={(e) => setSmtpForm({ ...smtpForm, username: e.target.value })}
                placeholder="noreply@institution.edu"
                className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold">
                {isAr ? "كلمة المرور / App Password" : "Password / App Password"}
                {smtpForm.has_password && (
                  <span className="ms-1.5 text-[10px] font-normal text-emerald-600">
                    ({isAr ? "محفوظة ومشفّرة" : "Saved & Encrypted"})
                  </span>
                )}
              </span>
              <input
                id="tenant-smtp-password"
                name="smtp_password"
                autoComplete="new-password"
                type="password"
                dir="ltr"
                value={smtpForm.password}
                onChange={(e) => setSmtpForm({ ...smtpForm, password: e.target.value })}
                placeholder={smtpForm.has_password ? "••••••••••••" : "App Password"}
                className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "البريد المرسل (From Email)" : "From Email"}</span>
              <input
                id="tenant-smtp-from-email"
                name="smtp_from_email"
                type="email"
                autoComplete="email"
                dir="ltr"
                value={smtpForm.from_email}
                onChange={(e) => setSmtpForm({ ...smtpForm, from_email: e.target.value })}
                placeholder="noreply@institution.edu"
                className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "اسم المرسل (From Name)" : "From Display Name"}</span>
              <input
                id="tenant-smtp-from-name"
                name="smtp_from_name"
                value={smtpForm.from_name}
                onChange={(e) => setSmtpForm({ ...smtpForm, from_name: e.target.value })}
                placeholder={isAr ? "إدارة المنشأة" : "Institution Portal"}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </label>

            <div className="flex flex-wrap items-center gap-4 pt-1 sm:col-span-2">
              <label className="flex items-center gap-2 font-semibold">
                <input
                  id="tenant-smtp-use-tls"
                  name="smtp_use_tls"
                  type="checkbox"
                  checked={smtpForm.use_tls}
                  onChange={(e) => setSmtpForm({ ...smtpForm, use_tls: e.target.checked })}
                />
                <span>STARTTLS (Port 587)</span>
              </label>
              <label className="flex items-center gap-2 font-semibold">
                <input
                  id="tenant-smtp-use-ssl"
                  name="smtp_use_ssl"
                  type="checkbox"
                  checked={smtpForm.use_ssl}
                  onChange={(e) => setSmtpForm({ ...smtpForm, use_ssl: e.target.checked })}
                />
                <span>SSL/TLS (Port 465)</span>
              </label>
              <label className="flex items-center gap-2 font-bold text-emerald-700 dark:text-emerald-300">
                <input
                  id="tenant-smtp-is-enabled"
                  name="smtp_is_enabled"
                  type="checkbox"
                  checked={smtpForm.is_enabled}
                  onChange={(e) => setSmtpForm({ ...smtpForm, is_enabled: e.target.checked })}
                />
                <span>{isAr ? "تفعيل الإرسال عبر هذا الخادم" : "Enable Tenant SMTP Delivery"}</span>
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-3 pt-2 sm:col-span-2">
              <button
                type="submit"
                disabled={smtpBusy}
                className="rounded-xl bg-indigo-600 px-5 py-2 font-bold text-white hover:bg-indigo-700 disabled:opacity-60"
              >
                {isAr ? "حفظ إعدادات SMTP" : "Save SMTP Settings"}
              </button>
              <div className="flex flex-1 items-center gap-2">
                <input
                  id="tenant-smtp-test-recipient"
                  name="smtp_test_recipient"
                  aria-label={isAr ? "بريد لاختبار الإرسال" : "Test recipient email"}
                  type="email"
                  dir="ltr"
                  value={smtpTestRecipient}
                  onChange={(e) => setSmtpTestRecipient(e.target.value)}
                  placeholder={isAr ? "بريد لاختبار الإرسال..." : "Test recipient email..."}
                  className="min-w-[180px] flex-1 rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
                />
                <button
                  type="button"
                  disabled={smtpBusy}
                  onClick={() => void handleTestSmtp()}
                  className="rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-2 font-bold text-emerald-800 hover:bg-emerald-100 disabled:opacity-60"
                >
                  {isAr ? "اختبار الإرسال" : "Send Test Email"}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {/* Create / Edit User Modal */}
      <CrudModal
        open={userModalOpen}
        isAr={isAr}
        title={
          editingUser
            ? isAr
              ? `تعديل المستخدم والصلاحيات (${editingUser.full_name_ar})`
              : `Edit User & Roles (${editingUser.full_name_en})`
            : isAr
              ? "إضافة مستخدم جديد وتعيين الصلاحيات"
              : "Add New User & Assign Roles"
        }
        onClose={() => setUserModalOpen(false)}
        onSubmit={handleSaveUser}
        submitLabelAr={editingUser ? "حفظ التغييرات" : "إنشاء الحساب"}
        submitLabelEn={editingUser ? "Save Changes" : "Create User"}
        hasUnsavedDraft={!editingUser && (userDraft.isDirty || userDraft.hasRestoredDraft)}
        busy={modalBusy}
        error={modalErr}
        maxWidthClass="max-w-2xl"
      >
        <div className="space-y-4 text-xs">
          {!editingUser && (
            <DraftStatusBar
              isAr={isAr}
              hasRestoredDraft={userDraft.hasRestoredDraft}
              isDirty={userDraft.isDirty}
              lastSavedAt={userDraft.lastSavedAt}
              onReset={() => userDraft.clearDraft(initialUserForm)}
            />
          )}
          {/* Avatar Upload Preview */}
          <div className="flex items-center gap-4 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-800/50">
            {avatarPreview ? (
              <img
                src={avatarPreview}
                alt="Avatar preview"
                className="h-14 w-14 rounded-full border object-cover"
              />
            ) : (
              <div className="flex h-14 w-14 items-center justify-center rounded-full bg-indigo-100 text-base font-extrabold text-indigo-700">
                {getInitials(userForm.full_name_ar, userForm.full_name_en, isAr)}
              </div>
            )}
            <div className="flex-1">
              <div className="font-bold">{isAr ? "الصورة الشخصية (PNG / JPG / WEBP حتى 2MB)" : "Profile Photo (PNG / JPG / WEBP, max 2 MB)"}</div>
              <label className="mt-1.5 inline-block cursor-pointer rounded-lg border border-indigo-300 bg-white px-3 py-1 font-semibold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-500/40 dark:bg-slate-900 dark:text-indigo-200">
                {isAr ? "اختيار صورة" : "Choose Image"}
                <input
                  id="user-modal-avatar-file"
                  name="avatar_file"
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="hidden"
                  onChange={handleAvatarFilePick}
                />
              </label>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "الاسم الكامل (عربي)" : "Full Name (AR)"}</span>
              <input
                id="user-modal-full-name-ar"
                name="full_name_ar"
                autoComplete="name"
                required
                dir="rtl"
                value={userForm.full_name_ar}
                onChange={(e) => setUserForm({ ...userForm, full_name_ar: e.target.value })}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "الاسم الكامل (إنجليزي)" : "Full Name (EN)"}</span>
              <input
                id="user-modal-full-name-en"
                name="full_name_en"
                autoComplete="name"
                required
                dir="ltr"
                value={userForm.full_name_en}
                onChange={(e) => setUserForm({ ...userForm, full_name_en: e.target.value })}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "البريد الإلكتروني" : "Email"}</span>
              <input
                id="user-modal-email"
                name="email"
                autoComplete="email"
                type="email"
                dir="ltr"
                value={userForm.email}
                onChange={(e) => setUserForm({ ...userForm, email: e.target.value })}
                placeholder="name@institution.edu"
                className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "رقم الهاتف / واتساب" : "Phone / WhatsApp"}</span>
              <input
                id="user-modal-phone"
                name="phone"
                autoComplete="tel"
                type="tel"
                dir="ltr"
                value={userForm.phone}
                onChange={(e) => setUserForm({ ...userForm, phone: e.target.value })}
                placeholder="+967..."
                className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "المسمى الوظيفي (عربي)" : "Job Title (AR)"}</span>
              <input
                id="user-modal-job-title-ar"
                name="job_title_ar"
                autoComplete="organization-title"
                dir="rtl"
                value={userForm.job_title_ar}
                onChange={(e) => setUserForm({ ...userForm, job_title_ar: e.target.value })}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </label>
            <label className="space-y-1">
              <span className="font-semibold">{isAr ? "المسمى الوظيفي (إنجليزي)" : "Job Title (EN)"}</span>
              <input
                id="user-modal-job-title-en"
                name="job_title_en"
                autoComplete="organization-title"
                dir="ltr"
                value={userForm.job_title_en}
                onChange={(e) => setUserForm({ ...userForm, job_title_en: e.target.value })}
                className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </label>
          </div>

          {/* Multi-Role Checkboxes */}
          <div className="space-y-2 rounded-xl border border-slate-200 p-3 dark:border-white/10">
            <div className="font-bold text-indigo-700 dark:text-indigo-300">
              {isAr ? "🛡️ الأدوار والصلاحيات (يمكن اختيار أكثر من دور)" : "🛡️ Assigned Roles (Multi-Role Supported)"}
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              {roles.map((r) => {
                const checked = userForm.role_codes.includes(r.code);
                return (
                  <label
                    key={r.code}
                    className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2 transition ${
                      checked
                        ? "border-indigo-500 bg-indigo-50/70 dark:border-indigo-400 dark:bg-indigo-950/40"
                        : "border-slate-200 hover:bg-slate-50 dark:border-white/10"
                    }`}
                  >
                    <input
                      id={`user-role-${r.code}`}
                      name="role_codes"
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleRoleCode(r.code)}
                      className="mt-0.5"
                    />
                    <div>
                      <div className="flex flex-wrap items-center gap-1.5 font-bold">
                        <span>{isAr ? r.name_ar : r.name_en}</span>
                        {r.module_enabled === false && (
                          <span className="rounded-full bg-amber-100 px-1.5 py-0.5 text-[9px] font-bold text-amber-800 dark:bg-amber-500/20 dark:text-amber-200">
                            {isAr ? "الوحدة معطّلة" : "Module Disabled"}
                          </span>
                        )}
                      </div>
                      <div className="text-[10px] text-slate-500">{isAr ? r.description_ar : r.description_en}</div>
                    </div>
                  </label>
                );
              })}
            </div>
          </div>

          {/* Onboarding Credentials (Create Mode Only) */}
          {!editingUser && (
            <div className="space-y-3 rounded-xl border border-emerald-200 bg-emerald-50/40 p-3 dark:border-emerald-500/30 dark:bg-emerald-950/20">
              <div className="font-bold text-emerald-800 dark:text-emerald-200">
                {isAr ? "🔑 تهيئة كلمة المرور وتفعيل الدخول" : "🔑 Password Onboarding Method"}
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => setUserForm({ ...userForm, credential_mode: "invite_link" })}
                  className={`flex-1 rounded-lg border px-3 py-2 font-bold ${
                    userForm.credential_mode === "invite_link"
                      ? "border-emerald-600 bg-emerald-600 text-white"
                      : "border-slate-300 bg-white text-slate-700 dark:bg-slate-900 dark:text-slate-200"
                  }`}
                >
                  🔗 {isAr ? "توليد رابط تفعيل فوري (واتساب / بريد)" : "1-Click Activation Link (WhatsApp / Email)"}
                </button>
                <button
                  type="button"
                  onClick={() => setUserForm({ ...userForm, credential_mode: "temp_password" })}
                  className={`flex-1 rounded-lg border px-3 py-2 font-bold ${
                    userForm.credential_mode === "temp_password"
                      ? "border-indigo-600 bg-indigo-600 text-white"
                      : "border-slate-300 bg-white text-slate-700 dark:bg-slate-900 dark:text-slate-200"
                  }`}
                >
                  🔒 {isAr ? "تعيين كلمة مرور مؤقتة" : "Set Temporary Password"}
                </button>
              </div>
              {userForm.credential_mode === "temp_password" ? (
                <div className="space-y-2">
                  <input
                    id="user-modal-initial-password"
                    name="initial_password"
                    autoComplete="new-password"
                    aria-label={isAr ? "كلمة المرور المؤقتة" : "Temporary Password"}
                    type="text"
                    dir="ltr"
                    value={userForm.initial_password}
                    onChange={(e) => setUserForm({ ...userForm, initial_password: e.target.value })}
                    placeholder="TempPass#2026!"
                    className="w-full rounded-lg border bg-white px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
                  />
                  <label className="flex items-center gap-2">
                    <input
                      id="user-modal-must-change-password"
                      name="must_change_password"
                      type="checkbox"
                      checked={userForm.must_change_password}
                      onChange={(e) => setUserForm({ ...userForm, must_change_password: e.target.checked })}
                    />
                    <span>
                      {isAr
                        ? "إلزام المستخدم بتغيير كلمة المرور عند أول تسجيل دخول"
                        : "Require user to change password on first sign-in"}
                    </span>
                  </label>
                </div>
              ) : (
                <div className="text-[11px] text-emerald-800 dark:text-emerald-200">
                  {isAr
                    ? "سيتم إنشاء رابط تفعيل آمن صالح لمدة 72 ساعة مع زر نسخ مباشر وزر إرسال عبر واتساب (وإرسال بالبريد تلقائياً إن كان SMTP مفعّلاً)."
                    : "Generates a secure 72-hour one-time setup link with instant Copy & WhatsApp share buttons (plus automatic email if SMTP is configured)."}
                </div>
              )}
            </div>
          )}
        </div>
      </CrudModal>

      {/* 1-Click Share Reset / Activation Link Dialog */}
      {shareModal && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/60 px-4 pt-6 pb-6 backdrop-blur-xs"
          onClick={() => setShareModal(null)}
        >
          <div
            className="erp-thin-scroll max-h-[88vh] w-full max-w-lg space-y-4 overflow-y-auto rounded-2xl border border-emerald-200 bg-white p-5 text-xs shadow-2xl dark:border-emerald-500/30 dark:bg-slate-900"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b pb-3 dark:border-white/10">
              <div className="text-sm font-extrabold text-emerald-800 dark:text-emerald-200">
                🔑 {isAr ? `رابط تعيين كلمة المرور — ${shareModal.userName}` : `Password Setup Link — ${shareModal.userName}`}
              </div>
              <button type="button" onClick={() => setShareModal(null)} className="text-slate-500">
                ✕
              </button>
            </div>
            <p className="text-slate-600 dark:text-slate-300">
              {isAr
                ? `رابط آمن يستخدم لمرة واحدة فقط (صالح لمدة ${
                    shareModal.expires_in_minutes >= 120
                      ? `${Math.round(shareModal.expires_in_minutes / 60)} ساعة`
                      : `${shareModal.expires_in_minutes} دقيقة`
                  }).`
                : `One-time secure link (valid for ${
                    shareModal.expires_in_minutes >= 120
                      ? `${Math.round(shareModal.expires_in_minutes / 60)} hours`
                      : `${shareModal.expires_in_minutes} minutes`
                  }).`}
            </p>
            <div className="rounded-xl border bg-slate-50 p-3 font-mono text-[11px] break-all dark:border-white/10 dark:bg-slate-950">
              {shareModal.reset_url}
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void handleCopyResetLink(shareModal.reset_url)}
                className="flex-1 rounded-xl bg-indigo-600 px-4 py-2.5 font-bold text-white hover:bg-indigo-700"
              >
                {copiedLink
                  ? isAr
                    ? "✓ تم النسخ!"
                    : "✓ Copied!"
                  : isAr
                    ? "📋 نسخ الرابط"
                    : "📋 Copy Link"}
              </button>
              <a
                href={shareModal.whatsapp_url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex-1 rounded-xl bg-emerald-600 px-4 py-2.5 text-center font-bold text-white hover:bg-emerald-700"
              >
                💬 {isAr ? "إرسال عبر واتساب (wa.me)" : "Share via WhatsApp"}
              </a>
            </div>
            <div className="text-[11px] text-slate-500">
              {shareModal.email_dispatched
                ? isAr
                  ? "✓ تم إرسال الرابط أيضاً إلى البريد الإلكتروني للمستخدم."
                  : "✓ Link was also emailed to the user."
                : isAr
                  ? "ℹ️ لم يُربط خادم SMTP بعد — استخدم زر واتساب أو النسخ أعلاه لإرسال الرابط فوراً."
                  : "ℹ️ SMTP is not configured yet — share directly using Copy or WhatsApp above."}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
