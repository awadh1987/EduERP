"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch, sanitizeSafeRedirectUrl } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import {
  INSTITUTION_TYPE_CATALOG,
  POLICY_LABELS,
  SECTOR_CATALOG,
  SUPER_ADMIN_SECTOR_FILTER_OPTIONS,
  WORKSPACE_MODULE_CATALOG,
  getSectorPortalMeta,
  normalizeInstitutionType,
  normalizeSectorType,
  type AccountingMode,
  type BudgetEnforcementMode,
  type CanonicalInstitutionType,
  type CanonicalSectorType,
  type EquityModuleMode,
  type InstitutionTypeCode,
  type PortalMode,
  type TuitionBillingMode,
} from "@/lib/institutionTerms";
import { NextPersistentTopbar } from "@/components/shared/PhaseE2ToolbarAndModals";
import {
  NextActionButton,
  NextPlatformBrandingPanel,
  useNextThemeEngine,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";
import PhaseE91LandingMotionStudio from "@/components/shared/PhaseE91LandingMotionStudio";
import {
  BulkActionBar,
  ConfirmDeleteModal,
  CrudEmptyState,
  CrudModal,
  CrudToolbar,
  downloadBulkBinary,
  useBulkSelection,
} from "@/components/shared/CrudPrimitives";
import SuperAdminCommercialConsole from "./SuperAdminCommercialConsole";
import SuperAdminTemplatePacksPanel from "./SuperAdminTemplatePacksPanel";
import {
  SuperAdminBackupHealthPanel,
  SuperAdminNotificationProvidersPanel,
} from "./SuperAdminCommsAndBackupConsole";
import SuperAdminClientReleasesPanel from "./SuperAdminClientReleasesPanel";
import SuperAdminMinistryCompliancePanel from "./SuperAdminMinistryCompliancePanel";
import {
  rollbackManagedDbApi,
  runRemoteMigrationsApi,
  verifyTenantDomainApi,
} from "@/lib/phaseE2Api";

export interface SchoolTenantSummary {
  id: string;
  slug: string;
  custom_domain: string | null;
  name_en: string;
  name_ar: string;
  institution_type: InstitutionTypeCode | string;
  institution_sector: CanonicalSectorType;
  sector_type?: CanonicalSectorType;
  enabled_modules?: Record<string, boolean>;
  workspace_policy_json?: Record<string, unknown>;
  policy?: {
    accounting_mode?: AccountingMode;
    equity_module_mode?: EquityModuleMode;
    budget_enforcement?: BudgetEnforcementMode;
    tuition_billing_mode?: TuitionBillingMode;
    portal_mode?: PortalMode;
  };
  db_host: string;
  db_name: string;
  status: "PROVISIONING" | "ACTIVE" | "SUSPENDED" | "ARCHIVED";
  hide_platform_branding: boolean;
  edge_kit_entitled?: boolean;
  storage_quota_mb: number;
  currency_code?: string;
  logo_light_url?: string | null;
  effective_logo_url?: string | null;
  has_custom_logo?: boolean;
  branding_config?: Record<string, unknown>;
  created_at: string;
}

interface PlatformUserRow {
  id: string;
  email: string;
  phone: string | null;
  full_name_en: string;
  full_name_ar: string;
  platform_role: string;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

interface SystemHealthData {
  status: string;
  control_db: { ok: boolean; latency_ms: number };
  redis: { ok: boolean; latency_ms: number };
  tenants: { total: number; by_status: Record<string, number>; active_subscriptions: number };
  storage: { total_gb: number; used_gb: number; free_gb: number };
  base_domain: string;
  edge_mode: boolean;
}

interface AuditLogRow {
  id: string;
  actor_label: string;
  tenant_slug: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  new_values: Record<string, unknown> | null;
  created_at: string;
}

interface SuperAdminDashboardProps {
  initialSchools: SchoolTenantSummary[];
  adminApiKey?: string;
}

interface PlatformCredentialsHandoff {
  fullNameAr: string;
  fullNameEn: string;
  email: string;
  phone: string | null;
  role: string;
  password: string;
  isReset: boolean;
}

const PLATFORM_PASSWORD_MIN_LEN = 10;

function evaluatePlatformPassword(pwd: string) {
  const minLen = pwd.length >= PLATFORM_PASSWORD_MIN_LEN;
  const hasUpper = /[A-Z]/.test(pwd);
  const hasLower = /[a-z]/.test(pwd);
  const hasDigit = /[0-9]/.test(pwd);
  const hasSymbol = /[^A-Za-z0-9\s]/.test(pwd);
  return {
    minLen,
    hasUpper,
    hasLower,
    hasDigit,
    hasSymbol,
    allValid: minLen && hasUpper && hasLower && hasDigit && hasSymbol,
  };
}

function generateStrongPlatformPassword(length = 14): string {
  const upper = "ABCDEFGHJKLMNPQRSTUVWXYZ";
  const lower = "abcdefghijkmnopqrstuvwxyz";
  const digits = "23456789";
  const symbols = "!@#$%^&*?";
  const all = upper + lower + digits + symbols;

  const pick = (charset: string): string => {
    const arr = new Uint32Array(1);
    if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
      crypto.getRandomValues(arr);
      return charset[arr[0] % charset.length];
    }
    return charset[Math.floor(Math.random() * charset.length)];
  };

  const chars: string[] = [
    pick(upper),
    pick(upper),
    pick(lower),
    pick(lower),
    pick(digits),
    pick(digits),
    pick(symbols),
    pick(symbols),
  ];
  while (chars.length < Math.max(length, PLATFORM_PASSWORD_MIN_LEN)) {
    chars.push(pick(all));
  }
  for (let i = chars.length - 1; i > 0; i -= 1) {
    const arr = new Uint32Array(1);
    let j = Math.floor(Math.random() * (i + 1));
    if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
      crypto.getRandomValues(arr);
      j = arr[0] % (i + 1);
    }
    [chars[i], chars[j]] = [chars[j], chars[i]];
  }
  return chars.join("");
}

function normalizeWhatsAppPhone(phone: string | null | undefined): string {
  if (!phone) return "";
  let digits = phone.replace(/[^\d]/g, "");
  if (digits.startsWith("00")) digits = digits.slice(2);
  if (digits.length === 9 && digits.startsWith("7")) {
    digits = `967${digits}`;
  }
  return digits;
}

function buildPlatformCredentialsText(
  handoff: PlatformCredentialsHandoff,
  loginUrl: string,
  isAr: boolean,
): string {
  if (isAr) {
    const header = handoff.isReset
      ? `تم إعادة تعيين كلمة المرور لحساب مشرف المنصة (${handoff.fullNameAr}):`
      : `مرحباً ${handoff.fullNameAr}، تم إنشاء حسابك كمشرف منصة على سحابة التعليم المؤسسي:`;
    return [
      header,
      `رابط الدخول: ${loginUrl}`,
      `البريد الإلكتروني: ${handoff.email}`,
      `الدور: ${handoff.role}`,
      `كلمة المرور: ${handoff.password}`,
      `يرجى حفظ البيانات في مكان آمن وتغيير كلمة المرور بعد تسجيل الدخول الأول.`,
    ].join("\n");
  }
  const header = handoff.isReset
    ? `Your Platform Admin password has been reset (${handoff.fullNameEn}):`
    : `Hello ${handoff.fullNameEn}, your EduCloud ERP Platform Admin account is ready:`;
  return [
    header,
    `Login URL: ${loginUrl}`,
    `Email: ${handoff.email}`,
    `Role: ${handoff.role}`,
    `Password: ${handoff.password}`,
    `Please keep these credentials secure and update your password after first sign-in.`,
  ].join("\n");
}

function buildPlatformWhatsAppUrl(
  handoff: PlatformCredentialsHandoff,
  loginUrl: string,
  isAr: boolean,
): string {
  const digits = normalizeWhatsAppPhone(handoff.phone);
  const msg = buildPlatformCredentialsText(handoff, loginUrl, isAr);
  return digits
    ? `https://wa.me/${digits}?text=${encodeURIComponent(msg)}`
    : `https://wa.me/?text=${encodeURIComponent(msg)}`;
}

export default function SuperAdminDashboard({
  initialSchools,
}: SuperAdminDashboardProps) {
  const { locale, dir, isAr } = useLocale();
  const { runWithOverlay } = useNextThemeEngine();
  const [schools, setSchools] = useState<SchoolTenantSummary[]>(initialSchools);
  const [tenantSearch, setTenantSearch] = useState("");
  const [tenantStatusFilter, setTenantStatusFilter] = useState("");
  const [tenantTypeFilter, setTenantTypeFilter] = useState<"" | CanonicalInstitutionType>("");
  const [tenantSectorFilter, setTenantSectorFilter] = useState<"" | CanonicalSectorType>("");
  const [policyDrawerTenant, setPolicyDrawerTenant] = useState<SchoolTenantSummary | null>(null);
  const [policyDrawerLoading, setPolicyDrawerLoading] = useState(false);
  const [policyDrawerBusy, setPolicyDrawerBusy] = useState(false);
  const [policyDrawerErr, setPolicyDrawerErr] = useState<string | null>(null);
  const [policyDrawerForm, setPolicyDrawerForm] = useState<{
    institution_type: CanonicalInstitutionType;
    institution_sector: CanonicalSectorType;
    accounting_mode: AccountingMode;
    equity_module_mode: EquityModuleMode;
    budget_enforcement: BudgetEnforcementMode;
    tuition_billing_mode: TuitionBillingMode;
    portal_mode: PortalMode;
    allow_late_fees: boolean;
    enabled_modules: Record<string, boolean>;
  } | null>(null);
  const [showProvisionModal, setShowProvisionModal] = useState(false);
  const [useExternalDb, setUseExternalDb] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [opsBanner, setOpsBanner] = useState<string | null>(null);
  const [opsError, setOpsError] = useState<string | null>(null);
  const [activeSection, setActiveSection] = useState<
    "fleet" | "platform_users" | "billing_plans" | "branding_cms" | "template_packs" | "client_releases" | "ministry_compliance" | "notifications" | "health_backups" | "audit_logs"
  >("fleet");

  // Edit / Archive Tenant Modals
  const [editingTenant, setEditingTenant] = useState<SchoolTenantSummary | null>(null);
  const [editTenantForm, setEditTenantForm] = useState({
    name_en: "",
    name_ar: "",
    custom_domain: "",
    institution_type: "K12_SCHOOL",
    institution_sector: "PRIVATE",
    currency_code: "USD",
    storage_quota_mb: 5120,
    hide_platform_branding: false,
    edge_kit_entitled: false,
  });
  const [editTenantBusy, setEditTenantBusy] = useState(false);
  const [editTenantError, setEditTenantError] = useState<string | null>(null);
  const [editTenantLogoBusy, setEditTenantLogoBusy] = useState(false);
  const [editTenantLogoUrl, setEditTenantLogoUrl] = useState<string | null>(null);
  const [provisionLogoFile, setProvisionLogoFile] = useState<File | null>(null);
  const [archivingTenant, setArchivingTenant] = useState<SchoolTenantSummary | null>(null);
  const [archiveBusy, setArchiveBusy] = useState(false);
  const [archiveError, setArchiveError] = useState<string | null>(null);

  // Platform Users CRUD state
  const [platformUsers, setPlatformUsers] = useState<PlatformUserRow[]>([]);
  const [userSearch, setUserSearch] = useState("");
  const [userStatusFilter, setUserStatusFilter] = useState("");
  const [showUserModal, setShowUserModal] = useState(false);
  const [editingUser, setEditingUser] = useState<PlatformUserRow | null>(null);
  const initialPlatformUserForm = useMemo(
    () => ({
      email: "",
      full_name_en: "",
      full_name_ar: "",
      phone: "",
      platform_role: "PLATFORM_SUPER_ADMIN",
      password: "",
      is_active: true,
    }),
    [],
  );
  const platformUserDraft = usePersistedFormDraft(
    "super_admin_new_user",
    initialPlatformUserForm,
    {
      excludeKeys: ["password"],
      enabled: !editingUser,
      tenantSlug: "platform",
    },
  );
  const userForm = platformUserDraft.values;
  const setUserForm = platformUserDraft.setValues;
  const [userBusy, setUserBusy] = useState(false);
  const [userError, setUserError] = useState<string | null>(null);
  const [showUserPassword, setShowUserPassword] = useState(false);
  const [passwordCopiedHint, setPasswordCopiedHint] = useState(false);
  const [passwordResetMode, setPasswordResetMode] = useState(false);
  const [credentialsHandoff, setCredentialsHandoff] = useState<PlatformCredentialsHandoff | null>(null);
  const [showHandoffPassword, setShowHandoffPassword] = useState(true);
  const [copiedHandoff, setCopiedHandoff] = useState(false);
  const [deactivatingUser, setDeactivatingUser] = useState<PlatformUserRow | null>(null);
  const [deactivateUserBusy, setDeactivateUserBusy] = useState(false);

  const userPasswordEval = useMemo(
    () => evaluatePlatformPassword(userForm.password),
    [userForm.password],
  );
  const isUserSubmitDisabled = useMemo(() => {
    if (editingUser) {
      if (passwordResetMode) {
        return !userPasswordEval.allValid;
      }
      return userForm.password.length > 0 && !userPasswordEval.allValid;
    }
    return !userPasswordEval.allValid;
  }, [editingUser, passwordResetMode, userForm.password.length, userPasswordEval.allValid]);

  const [health, setHealth] = useState<SystemHealthData | null>(null);
  const [backups, setBackups] = useState<
    Record<string, Array<{ bundle_name: string; size_mb: number; created_at_utc?: string }>> | null
  >(null);
  const [auditLogs, setAuditLogs] = useState<AuditLogRow[]>([]);
  const [loadingSubTab, setLoadingSubTab] = useState(false);

  const initialProvisionForm = useMemo(
    () => ({
      slug: "",
      custom_domain: "",
      name_en: "",
      name_ar: "",
      institution_type: "K12_SCHOOL",
      institution_sector: "PRIVATE",
      default_locale: "ar",
      currency_code: "USD",
      hide_platform_branding: false,
      storage_quota_mb: 5120,
      ext_db_host: "",
      ext_db_port: 5432,
      ext_db_name: "",
      ext_db_user: "",
      ext_db_password: "",
      ext_db_ssl_mode: "require",
    }),
    [],
  );
  const provisionDraft = usePersistedFormDraft(
    "super_admin_provision_tenant",
    initialProvisionForm,
    {
      excludeKeys: ["ext_db_password"],
      enabled: true,
      tenantSlug: "platform",
    },
  );
  const form = provisionDraft.values;
  const setForm = provisionDraft.setValues;

  const refreshTenants = useCallback(async () => {
    try {
      const list = await clientApiFetch<SchoolTenantSummary[]>("/api/v1/super-admin/tenants", { locale });
      if (Array.isArray(list)) setSchools(list);
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Failed to refresh tenants.");
    }
  }, [locale]);

  const loadPlatformUsers = useCallback(async () => {
    setLoadingSubTab(true);
    setOpsError(null);
    try {
      const rows = await clientApiFetch<PlatformUserRow[]>("/api/v1/super-admin/users", { locale });
      setPlatformUsers(Array.isArray(rows) ? rows : []);
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Failed to load platform users.");
    } finally {
      setLoadingSubTab(false);
    }
  }, [locale]);

  useEffect(() => {
    if (activeSection === "platform_users") {
      loadPlatformUsers();
    } else if (activeSection === "health_backups") {
      setLoadingSubTab(true);
      setOpsError(null);
      Promise.all([
        clientApiFetch<SystemHealthData>("/api/v1/super-admin/system-health", { locale }),
        clientApiFetch<Record<string, Array<{ bundle_name: string; size_mb: number; created_at_utc?: string }>>>(
          "/api/v1/super-admin/backups",
          { locale },
        ),
      ])
        .then(([h, b]) => {
          setHealth(h);
          setBackups(b);
        })
        .catch((err: unknown) => setOpsError(err instanceof Error ? err.message : "Failed to load health."))
        .finally(() => setLoadingSubTab(false));
    } else if (activeSection === "audit_logs") {
      setLoadingSubTab(true);
      setOpsError(null);
      clientApiFetch<AuditLogRow[]>("/api/v1/super-admin/audit-logs?limit=100", { locale })
        .then((rows) => setAuditLogs(Array.isArray(rows) ? rows : []))
        .catch((err: unknown) => setOpsError(err instanceof Error ? err.message : "Failed to load audit logs."))
        .finally(() => setLoadingSubTab(false));
    }
  }, [activeSection, locale, loadPlatformUsers]);

  const filteredSchools = useMemo(() => {
    const q = tenantSearch.trim().toLowerCase();
    return schools.filter((s) => {
      if (tenantStatusFilter && s.status !== tenantStatusFilter) return false;
      if (tenantTypeFilter && normalizeInstitutionType(s.institution_type) !== tenantTypeFilter) return false;
      if (tenantSectorFilter && normalizeSectorType(s.institution_sector) !== tenantSectorFilter) return false;
      if (!q) return true;
      return (
        s.slug.toLowerCase().includes(q) ||
        s.name_en.toLowerCase().includes(q) ||
        s.name_ar.toLowerCase().includes(q) ||
        (s.custom_domain || "").toLowerCase().includes(q) ||
        s.db_name.toLowerCase().includes(q)
      );
    });
  }, [schools, tenantSearch, tenantStatusFilter, tenantTypeFilter, tenantSectorFilter]);

  async function openPolicyDrawer(school: SchoolTenantSummary) {
    setPolicyDrawerTenant(school);
    setPolicyDrawerErr(null);
    setPolicyDrawerLoading(true);
    try {
      const res = await clientApiFetch<{
        institution_type: string;
        institution_sector: string;
        canonical_policy: {
          accounting_mode: AccountingMode;
          equity_module_mode: EquityModuleMode;
          budget_enforcement: BudgetEnforcementMode;
          tuition_billing_mode: TuitionBillingMode;
          portal_mode: PortalMode;
          allow_commercial_late_fees: boolean;
        };
        workspace_policy_json: Record<string, unknown>;
        enabled_modules: Record<string, boolean>;
      }>(`/api/v1/super-admin/tenants/${encodeURIComponent(school.slug)}/policy`, { locale });
      const wp = res.workspace_policy_json || {};
      const cp = res.canonical_policy;
      setPolicyDrawerForm({
        institution_type: normalizeInstitutionType(res.institution_type),
        institution_sector: normalizeSectorType(res.institution_sector),
        accounting_mode: (wp.accounting_mode as AccountingMode) || cp.accounting_mode,
        equity_module_mode: (wp.equity_module_mode as EquityModuleMode) || cp.equity_module_mode,
        budget_enforcement: (wp.budget_enforcement as BudgetEnforcementMode) || cp.budget_enforcement,
        tuition_billing_mode: (wp.tuition_billing_mode as TuitionBillingMode) || cp.tuition_billing_mode,
        portal_mode: (wp.portal_mode as PortalMode) || cp.portal_mode,
        allow_late_fees:
          wp.allow_late_fees !== undefined
            ? Boolean(wp.allow_late_fees)
            : Boolean(cp.allow_commercial_late_fees),
        enabled_modules: { ...(res.enabled_modules || {}) },
      });
    } catch (err: unknown) {
      setPolicyDrawerErr(err instanceof Error ? err.message : "Failed to load tenant policy.");
    } finally {
      setPolicyDrawerLoading(false);
    }
  }

  async function handleSavePolicyOverride(resetToCanonical = false) {
    if (!policyDrawerTenant || !policyDrawerForm) return;
    setPolicyDrawerBusy(true);
    setPolicyDrawerErr(null);
    try {
      await clientApiFetch(
        `/api/v1/super-admin/tenants/${encodeURIComponent(policyDrawerTenant.slug)}/policy`,
        {
          method: "PATCH",
          locale,
          body: JSON.stringify(
            resetToCanonical
              ? {
                institution_type: policyDrawerForm.institution_type,
                institution_sector: policyDrawerForm.institution_sector,
                reset_to_canonical: true,
              }
              : {
                institution_type: policyDrawerForm.institution_type,
                institution_sector: policyDrawerForm.institution_sector,
                accounting_mode: policyDrawerForm.accounting_mode,
                equity_module_mode: policyDrawerForm.equity_module_mode,
                budget_enforcement: policyDrawerForm.budget_enforcement,
                tuition_billing_mode: policyDrawerForm.tuition_billing_mode,
                portal_mode: policyDrawerForm.portal_mode,
                allow_late_fees: policyDrawerForm.allow_late_fees,
                enabled_modules: policyDrawerForm.enabled_modules,
              },
          ),
        },
      );
      await refreshTenants();
      setOpsBanner(
        isAr
          ? `تم تحديث سياسة ووحدات المنشأة (${policyDrawerTenant.slug}) ومزامنة الكاش بنجاح.`
          : `Updated workspace policy & modules for "${policyDrawerTenant.slug}".`,
      );
      setPolicyDrawerTenant(null);
    } catch (err: unknown) {
      setPolicyDrawerErr(err instanceof Error ? err.message : "Failed to save policy override.");
    } finally {
      setPolicyDrawerBusy(false);
    }
  }

  const filteredUsers = useMemo(() => {
    const q = userSearch.trim().toLowerCase();
    return platformUsers.filter((u) => {
      if (userStatusFilter === "ACTIVE" && !u.is_active) return false;
      if (userStatusFilter === "INACTIVE" && u.is_active) return false;
      if (!q) return true;
      return (
        u.email.toLowerCase().includes(q) ||
        u.full_name_en.toLowerCase().includes(q) ||
        u.full_name_ar.toLowerCase().includes(q) ||
        u.platform_role.toLowerCase().includes(q)
      );
    });
  }, [platformUsers, userSearch, userStatusFilter]);

  function resolveSchoolLogo(school: SchoolTenantSummary): string {
    const raw =
      school.effective_logo_url ||
      school.logo_light_url ||
      (typeof school.branding_config?.logo_light_url === "string"
        ? school.branding_config.logo_light_url
        : null);
    if (
      raw &&
      !raw.endsWith("/default-school-logo.svg") &&
      !raw.endsWith("/logo-light.svg")
    ) {
      return raw;
    }
    return "/brand/eduerp-logo-128.png";
  }

  function openEditTenant(school: SchoolTenantSummary) {
    setEditTenantError(null);
    setEditingTenant(school);
    setEditTenantLogoUrl(resolveSchoolLogo(school));
    setEditTenantForm({
      name_en: school.name_en,
      name_ar: school.name_ar,
      custom_domain: school.custom_domain || "",
      institution_type: normalizeInstitutionType(school.institution_type),
      institution_sector: school.institution_sector,
      currency_code: school.currency_code || "USD",
      storage_quota_mb: school.storage_quota_mb || 5120,
      hide_platform_branding: Boolean(school.hide_platform_branding),
      edge_kit_entitled: Boolean(school.edge_kit_entitled),
    });
  }

  async function handleSuperAdminUploadTenantLogo(slug: string, file: File | null) {
    if (!file) return;
    setEditTenantLogoBusy(true);
    setEditTenantError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await clientApiFetch<{ url?: string; public_url?: string }>(
        `/api/v1/super-admin/tenants/${encodeURIComponent(slug)}/branding/assets/logo-light`,
        { method: "POST", locale, body: fd },
      );
      const uploadedUrl = res.url || res.public_url || null;
      if (uploadedUrl) {
        setEditTenantLogoUrl(uploadedUrl);
        setSchools((prev) =>
          prev.map((s) =>
            s.slug === slug
              ? {
                ...s,
                logo_light_url: uploadedUrl,
                effective_logo_url: uploadedUrl,
                has_custom_logo: true,
              }
              : s,
          ),
        );
      }
      await refreshTenants();
      setOpsBanner(
        isAr
          ? `تم رفع الشعار الرسمي للمنشأة (${slug}) ومزامنته مع قاعدة البيانات والكاش.`
          : `Uploaded official brand logo for "${slug}" and synced to control plane & tenant DB.`,
      );
    } catch (err: unknown) {
      setEditTenantError(err instanceof Error ? err.message : "Failed to upload tenant logo.");
    } finally {
      setEditTenantLogoBusy(false);
    }
  }

  async function handleToggleEdgeKitEntitlement(school: SchoolTenantSummary) {
    setOpsBanner(null);
    setOpsError(null);
    const nextVal = !Boolean(school.edge_kit_entitled);
    try {
      await clientApiFetch(`/api/v1/super-admin/tenants/${encodeURIComponent(school.slug)}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ edge_kit_entitled: nextVal }),
      });
      setSchools((prev) =>
        prev.map((s) => (s.slug === school.slug ? { ...s, edge_kit_entitled: nextVal } : s)),
      );
      setOpsBanner(
        isAr
          ? `${nextVal ? "تم تفعيل" : "تم إيقاف"} رخصة خادم الحرم المحلي للمنشأة (${school.slug}).`
          : `${nextVal ? "Enabled" : "Disabled"} Campus Edge Entitlement for "${school.slug}".`,
      );
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Failed to update Campus Edge entitlement.");
    }
  }

  async function handleSaveTenantEdit() {
    if (!editingTenant) return;
    setEditTenantBusy(true);
    setEditTenantError(null);
    try {
      await clientApiFetch(`/api/v1/super-admin/tenants/${encodeURIComponent(editingTenant.slug)}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({
          name_en: editTenantForm.name_en.trim(),
          name_ar: editTenantForm.name_ar.trim(),
          custom_domain: editTenantForm.custom_domain.trim(),
          institution_type: editTenantForm.institution_type,
          institution_sector: editTenantForm.institution_sector,
          currency_code: editTenantForm.currency_code.trim().toUpperCase(),
          storage_quota_mb: Number(editTenantForm.storage_quota_mb) || 5120,
          hide_platform_branding: editTenantForm.hide_platform_branding,
          edge_kit_entitled: editTenantForm.edge_kit_entitled,
        }),
      });
      await refreshTenants();
      setEditingTenant(null);
      setOpsBanner(
        isAr
          ? `تم تحديث بيانات المؤسسة (${editingTenant.slug}) ومزامنة هويتها في قاعدة البيانات والكاش بنجاح.`
          : `Updated institution "${editingTenant.slug}" and synchronized tenant identity & cache.`,
      );
    } catch (err: unknown) {
      setEditTenantError(err instanceof Error ? err.message : "Failed to update tenant.");
    } finally {
      setEditTenantBusy(false);
    }
  }

  async function handleConfirmArchiveTenant() {
    if (!archivingTenant) return;
    setArchiveBusy(true);
    setArchiveError(null);
    try {
      await clientApiFetch(`/api/v1/super-admin/tenants/${encodeURIComponent(archivingTenant.slug)}`, {
        method: "DELETE",
        locale,
      });
      await refreshTenants();
      setOpsBanner(
        isAr
          ? `تمت أرشفة المؤسسة (${archivingTenant.slug}) بنجاح.`
          : `Tenant "${archivingTenant.slug}" has been archived.`,
      );
      setArchivingTenant(null);
    } catch (err: unknown) {
      setArchiveError(err instanceof Error ? err.message : "Failed to archive tenant.");
    } finally {
      setArchiveBusy(false);
    }
  }

  function openCreateUserModal() {
    setEditingUser(null);
    setPasswordResetMode(false);
    setShowUserPassword(false);
    setPasswordCopiedHint(false);
    setUserError(null);
    platformUserDraft.hydrateDraft(initialPlatformUserForm);
    setShowUserModal(true);
  }

  function openEditUserModal(u: PlatformUserRow, resetPasswordOnly = false) {
    setEditingUser(u);
    setPasswordResetMode(resetPasswordOnly);
    setShowUserPassword(false);
    setPasswordCopiedHint(false);
    setUserError(null);
    setUserForm({
      email: u.email,
      full_name_en: u.full_name_en,
      full_name_ar: u.full_name_ar,
      phone: u.phone || "",
      platform_role: u.platform_role,
      password: "",
      is_active: u.is_active,
    });
    setShowUserModal(true);
  }

  async function handleGenerateAndCopyPassword() {
    const generated = generateStrongPlatformPassword(14);
    setUserForm((prev) => ({ ...prev, password: generated }));
    setShowUserPassword(true);
    setUserError(null);
    try {
      if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(generated);
      }
    } catch {
      // Clipboard may be unavailable in non-secure contexts
    }
    setPasswordCopiedHint(true);
    window.setTimeout(() => setPasswordCopiedHint(false), 2600);
  }

  async function handleCopyHandoffCredentials(handoff: PlatformCredentialsHandoff) {
    const loginUrl =
      typeof window !== "undefined"
        ? `${window.location.origin}/login?next=/super-admin`
        : `https://${baseDomain}/login?next=/super-admin`;
    const text = buildPlatformCredentialsText(handoff, loginUrl, isAr);
    try {
      if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      }
    } catch {
      // Ignore clipboard failure
    }
    setCopiedHandoff(true);
    window.setTimeout(() => setCopiedHandoff(false), 2400);
  }

  async function handleSaveUser() {
    if (isUserSubmitDisabled) {
      setUserError(
        isAr
          ? "يجب استيفاء جميع شروط كلمة المرور (10+ أحرف تشمل حرفاً كبيراً A-Z وصغيراً ورقماً ورمزاً)."
          : "Password must meet all 5 requirements (10+ chars, uppercase A-Z, lowercase a-z, digit 0-9, and special symbol).",
      );
      return;
    }
    setUserBusy(true);
    setUserError(null);
    try {
      if (editingUser) {
        const body: Record<string, unknown> = {
          full_name_en: userForm.full_name_en.trim(),
          full_name_ar: userForm.full_name_ar.trim() || userForm.full_name_en.trim(),
          phone: userForm.phone.trim(),
          platform_role: userForm.platform_role,
          is_active: userForm.is_active,
          locale,
        };
        const submittedPassword = userForm.password;
        if (submittedPassword.trim()) {
          body.new_password = submittedPassword;
        }
        await clientApiFetch(`/api/v1/super-admin/users/${encodeURIComponent(editingUser.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(body),
        });
        setOpsBanner(
          submittedPassword.trim()
            ? isAr
              ? "تم تحديث حساب مشرف المنصة وإعادة تعيين كلمة المرور بنجاح."
              : "Platform admin updated and password reset successfully."
            : isAr
              ? "تم تحديث حساب مشرف المنصة."
              : "Platform admin account updated.",
        );
        if (submittedPassword.trim()) {
          setShowHandoffPassword(true);
          setCopiedHandoff(false);
          setCredentialsHandoff({
            fullNameAr: userForm.full_name_ar.trim() || userForm.full_name_en.trim(),
            fullNameEn: userForm.full_name_en.trim(),
            email: editingUser.email,
            phone: userForm.phone.trim() || null,
            role: userForm.platform_role,
            password: submittedPassword,
            isReset: true,
          });
        }
      } else {
        const createdEmail = userForm.email.trim().toLowerCase();
        const createdPassword = userForm.password;
        await clientApiFetch("/api/v1/super-admin/users", {
          method: "POST",
          locale,
          body: JSON.stringify({
            email: createdEmail,
            full_name_en: userForm.full_name_en.trim(),
            full_name_ar: userForm.full_name_ar.trim() || userForm.full_name_en.trim(),
            phone: userForm.phone.trim() || null,
            platform_role: userForm.platform_role,
            password: createdPassword,
            locale,
          }),
        });
        setOpsBanner(isAr ? "تم إنشاء مشرف المنصة وحفظه." : "Platform admin user created.");
        setShowHandoffPassword(true);
        setCopiedHandoff(false);
        setCredentialsHandoff({
          fullNameAr: userForm.full_name_ar.trim() || userForm.full_name_en.trim(),
          fullNameEn: userForm.full_name_en.trim(),
          email: createdEmail,
          phone: userForm.phone.trim() || null,
          role: userForm.platform_role,
          password: createdPassword,
          isReset: false,
        });
        platformUserDraft.clearDraft(initialPlatformUserForm);
      }
      setShowUserModal(false);
      await loadPlatformUsers();
    } catch (err: unknown) {
      setUserError(err instanceof Error ? err.message : "Failed to save platform user.");
    } finally {
      setUserBusy(false);
    }
  }

  async function handleConfirmDeactivateUser() {
    if (!deactivatingUser) return;
    setDeactivateUserBusy(true);
    try {
      await clientApiFetch(`/api/v1/super-admin/users/${encodeURIComponent(deactivatingUser.id)}`, {
        method: "DELETE",
        locale,
      });
      setDeactivatingUser(null);
      setOpsBanner(isAr ? "تم تعطيل حساب مشرف المنصة." : "Platform user deactivated.");
      await loadPlatformUsers();
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Failed to deactivate user.");
      setDeactivatingUser(null);
    } finally {
      setDeactivateUserBusy(false);
    }
  }

  async function handleVerifyDomain(school: SchoolTenantSummary) {
    setOpsBanner(null);
    setOpsError(null);
    try {
      const res = await verifyTenantDomainApi(school.id, school.custom_domain || undefined);
      setOpsBanner(`Domain ${school.custom_domain || school.slug}: TLS=${String(res.tls_status || "PENDING")}`);
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Domain verification failed.");
    }
  }

  async function handleRemoteMigrate(school: SchoolTenantSummary) {
    setOpsBanner(null);
    setOpsError(null);
    try {
      const res = await runRemoteMigrationsApi(school.id);
      setOpsBanner(`Remote migration status for ${school.slug}: ${JSON.stringify(res.status || "OK")}`);
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Remote migration failed.");
    }
  }

  async function handleRollbackManaged(school: SchoolTenantSummary) {
    setOpsBanner(null);
    setOpsError(null);
    try {
      await rollbackManagedDbApi(school.id);
      setOpsBanner(`Rolled back ${school.slug} to MANAGED_CLUSTER safely.`);
      await refreshTenants();
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Rollback failed.");
    }
  }

  async function handleVerifyIsolation(school: SchoolTenantSummary) {
    setOpsBanner(null);
    setOpsError(null);
    try {
      const res = await clientApiFetch<{
        isolated: boolean;
        connected_db: string;
        schema_version: string;
        users_count: number;
        students_count: number;
      }>(`/api/v1/super-admin/tenants/${encodeURIComponent(school.slug)}/isolation-check`, { locale });
      setOpsBanner(
        isAr
          ? `عزل قاعدة البيانات ${res.connected_db}: ${res.isolated ? "سليم ومستقل" : "تحذير"} | الإصدار: ${res.schema_version} | المستخدمون: ${res.users_count} | الطلاب: ${res.students_count}`
          : `DB Isolation (${res.connected_db}): ${res.isolated ? "VERIFIED ISOLATED" : "WARNING"} | Schema: ${res.schema_version} | Users: ${res.users_count} | Students: ${res.students_count}`,
      );
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Isolation check failed.");
    }
  }

  async function handleImpersonate(school: SchoolTenantSummary) {
    setOpsBanner(null);
    setOpsError(null);
    try {
      const res = await clientApiFetch<{ handoff_url: string; target_email: string }>(
        `/api/v1/super-admin/tenants/${encodeURIComponent(school.slug)}/impersonate`,
        { method: "POST", locale },
      );
      const safeHandoff = sanitizeSafeRedirectUrl(res.handoff_url, { allowSameDomainHttps: true });
      if (!safeHandoff) {
        throw new Error("Blocked untrusted impersonation handoff URL.");
      }
      window.open(safeHandoff, "_blank", "noopener,noreferrer");
      setOpsBanner(
        isAr
          ? `تم فتح لوحة ${school.slug} بحساب (${res.target_email}).`
          : `Opened ${school.slug} dashboard via single-use handoff (${res.target_email}).`,
      );
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Impersonation handoff failed.");
    }
  }

  async function handleProvision(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/super-admin/tenants", {
        method: "POST",
        locale,
        body: JSON.stringify({
          slug: form.slug.trim().toLowerCase(),
          custom_domain: form.custom_domain.trim() || null,
          name_en: form.name_en.trim(),
          name_ar: form.name_ar.trim(),
          institution_type: form.institution_type,
          institution_sector: form.institution_sector,
          default_locale: form.default_locale,
          currency_code: form.currency_code,
          hide_platform_branding: form.hide_platform_branding,
          storage_quota_mb: Number(form.storage_quota_mb),
          external_db: useExternalDb
            ? {
              db_host: form.ext_db_host.trim(),
              db_port: Number(form.ext_db_port),
              db_name: form.ext_db_name.trim(),
              db_user: form.ext_db_user.trim(),
              db_password: form.ext_db_password,
              db_ssl_mode: form.ext_db_ssl_mode,
            }
            : null,
        }),
      });
      const createdSlug = form.slug.trim().toLowerCase();
      if (provisionLogoFile && createdSlug) {
        const fd = new FormData();
        fd.append("file", provisionLogoFile);
        await clientApiFetch(
          `/api/v1/super-admin/tenants/${encodeURIComponent(createdSlug)}/branding/assets/logo-light`,
          { method: "POST", locale, body: fd },
        ).catch(() => { });
      }
      await refreshTenants();
      provisionDraft.clearDraft(initialProvisionForm);
      setProvisionLogoFile(null);
      setUseExternalDb(false);
      setShowProvisionModal(false);
      setOpsBanner(isAr ? "تم إنشاء المؤسسة التعليمية بنجاح." : "Educational institution registered.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to provision tenant.");
    } finally {
      setSubmitting(false);
    }
  }

  async function toggleStatus(slug: string, currentStatus: string) {
    if (currentStatus === "ARCHIVED") return;
    setOpsBanner(null);
    setOpsError(null);
    const nextStatus = currentStatus === "ACTIVE" ? "SUSPENDED" : "ACTIVE";
    try {
      await clientApiFetch(
        `/api/v1/super-admin/tenants/${encodeURIComponent(slug)}/status?new_status=${nextStatus}`,
        { method: "PATCH", locale },
      );
      setSchools((prev) =>
        prev.map((s) =>
          s.slug === slug ? { ...s, status: nextStatus as SchoolTenantSummary["status"] } : s,
        ),
      );
      setOpsBanner(`${slug} → ${nextStatus}`);
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Status update failed.");
    }
  }

  const baseDomain = process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online";

  const tenantSel = useBulkSelection(filteredSchools, (s) => s.id);
  const [tenantBulkBusy, setTenantBulkBusy] = useState(false);

  async function handleBulkTenantExport(format: "XLSX" | "CSV", onlySelected = false) {
    setTenantBulkBusy(true);
    setOpsError(null);
    setOpsBanner(null);
    try {
      const { filename } = await downloadBulkBinary("/api/v1/super-admin/tenants/bulk-export", {
        locale,
        body: {
          format,
          tenant_ids: onlySelected && tenantSel.selectedCount > 0 ? tenantSel.selectedIds : undefined,
          status: tenantStatusFilter || undefined,
        },
        fallbackFilename: `platform_tenants.${format.toLowerCase()}`,
      });
      setOpsBanner(isAr ? `تم تصدير بيانات المؤسسات بنجاح: ${filename}` : `Exported tenants: ${filename}`);
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Tenant export failed.");
    } finally {
      setTenantBulkBusy(false);
    }
  }

  async function handleBulkTenantStatus(newStatus: "ACTIVE" | "SUSPENDED") {
    if (tenantSel.selectedCount === 0) return;
    setTenantBulkBusy(true);
    setOpsError(null);
    setOpsBanner(null);
    try {
      const res = await clientApiFetch<{ updated_count: number; failed_count: number }>(
        "/api/v1/super-admin/tenants/bulk-status",
        {
          method: "POST",
          locale,
          body: JSON.stringify({ tenant_ids: tenantSel.selectedIds, new_status: newStatus }),
        },
      );
      setOpsBanner(
        isAr
          ? `تم تحديث حالة ${res.updated_count} مؤسسة إلى ${newStatus} (فشل: ${res.failed_count}).`
          : `Updated ${res.updated_count} tenant(s) to ${newStatus} (failed: ${res.failed_count}).`,
      );
      tenantSel.clearSelection();
      await refreshTenants();
    } catch (err: unknown) {
      setOpsError(err instanceof Error ? err.message : "Bulk tenant status update failed.");
    } finally {
      setTenantBulkBusy(false);
    }
  }

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <NextPersistentTopbar
        titleAr="سحابة التعليم المؤسسي — لوحة Super Admin"
        titleEn="EduCloud ERP — Super Admin"
        subtitleAr="إدارة قواعد بيانات المنشآت التعليمية المعزولة، مشرفي المنصة، الفوترة، الهوية، الصحة، وسجل التدقيق"
        subtitleEn="Isolated Institutional PostgreSQL DBs, Platform Admins, SaaS Billing, CMS, Health & Audit Logs"
        hideTenantSelectors
        enableAiCopilot
        aiSurface="super_admin"
        aiModuleScope={activeSection}
        aiUserRoleHint="PLATFORM_SUPER_ADMIN"
        onNavigateModule={(sec) => {
          const valid = new Set([
            "fleet",
            "platform_users",
            "billing_plans",
            "branding_cms",
            "template_packs",
            "client_releases",
            "ministry_compliance",
            "notifications",
            "health_backups",
            "audit_logs",
          ]);
          if (valid.has(sec)) {
            setActiveSection(sec as typeof activeSection);
          }
        }}
        rightSlot={
          <button
            type="button"
            onClick={() => setShowProvisionModal(true)}
            style={{ backgroundColor: "var(--brand-primary)" }}
            className="rounded-lg px-4 py-1.5 text-xs font-semibold text-white hover:opacity-90"
          >
            {isAr ? "+ إنشاء منشأة تعليمية جديدة" : "+ Provision New Institution"}
          </button>
        }
      />

      <div className="mx-auto max-w-7xl space-y-6 p-6 sm:p-8">
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900/70">
          {(
            [
              ["fleet", "Institutions & Fleet", "المنشآت والأسطول"],
              ["platform_users", "Platform Admins", "مشرفو المنصة"],
              ["billing_plans", "Billing, Plans & Gateways", "الفوترة والباقات وبوابات الدفع"],
              ["branding_cms", "Platform Branding & CMS", "هوية المنصة والموقع"],
              ["template_packs", "Global Template Packs", "مكتبة القوالب العالمية"],
              ["client_releases", "📦 Client Releases (.apk / .exe)", "📦 إصدارات التطبيقات (.apk / .exe)"],
              ["ministry_compliance", "🏛 Ministry Compliance", "🏛 الربط الوزاري والاعتماد"],
              ["notifications", "SMTP, WhatsApp & Webhooks", "البريد والواتساب والويب هوك"],
              ["health_backups", "System Health & Backups", "صحة النظام والنسخ الاحتياطي"],
              ["audit_logs", "Audit Logs", "سجل التدقيق"],
            ] as const
          ).map(([id, en, ar]) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveSection(id)}
              className={`rounded-lg px-4 py-2 text-xs font-bold ${activeSection === id
                ? "bg-slate-900 text-white dark:bg-indigo-600"
                : "text-slate-600 hover:bg-slate-100 dark:text-slate-300"
                }`}
            >
              {isAr ? ar : en}
            </button>
          ))}
        </div>

        {opsBanner && (
          <div dir="auto" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
            {opsBanner}
          </div>
        )}
        {opsError && (
          <div dir="auto" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
            {opsError}
          </div>
        )}

        {activeSection === "billing_plans" && <SuperAdminCommercialConsole />}

        {activeSection === "branding_cms" && (
          <div className="space-y-6">
            <NextPlatformBrandingPanel />
            <PhaseE91LandingMotionStudio scope="platform" />
          </div>
        )}

        {activeSection === "template_packs" && <SuperAdminTemplatePacksPanel />}

        {activeSection === "client_releases" && <SuperAdminClientReleasesPanel />}

        {activeSection === "ministry_compliance" && <SuperAdminMinistryCompliancePanel />}

        {activeSection === "platform_users" && (
          <div className="space-y-4">
            <CrudToolbar
              isAr={isAr}
              title={isAr ? "مشرفو المنصة (Control Plane Users)" : "Platform Super Admins"}
              subtitle={
                isAr
                  ? "إضافة وتعديل أدوار وصلاحيات مشرفي السحابة مع سياسة كلمات المرور القوية."
                  : "Create, amend roles/passwords, and deactivate platform-level administrators."
              }
              totalCount={filteredUsers.length}
              search={userSearch}
              onSearchChange={setUserSearch}
              filterValue={userStatusFilter}
              onFilterChange={setUserStatusFilter}
              filterOptions={[
                { value: "", labelAr: "جميع الحالات", labelEn: "All Statuses" },
                { value: "ACTIVE", labelAr: "نشط", labelEn: "Active" },
                { value: "INACTIVE", labelAr: "معطّل", labelEn: "Inactive" },
              ]}
              addLabelAr="إضافة مشرف منصة"
              addLabelEn="Add Platform Admin"
              onAdd={openCreateUserModal}
              onRefresh={loadPlatformUsers}
              refreshing={loadingSubTab}
            />

            {loadingSubTab ? (
              <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500">
                {isAr ? "جاري تحميل مشرفي المنصة..." : "Loading platform users..."}
              </div>
            ) : filteredUsers.length === 0 ? (
              <CrudEmptyState
                isAr={isAr}
                titleAr="لا يوجد مشرفو منصة مطابقون"
                titleEn="No matching platform admins"
                ctaLabelAr="إضافة مشرف منصة"
                ctaLabelEn="Add Platform Admin"
                onAdd={openCreateUserModal}
              />
            ) : (
              <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
                <table className="w-full text-start text-xs">
                  <thead className="border-b bg-slate-50 text-slate-600 dark:border-white/10 dark:bg-slate-800">
                    <tr>
                      <th className="px-4 py-3">{isAr ? "الاسم" : "Name"}</th>
                      <th className="px-4 py-3">{isAr ? "البريد الإلكتروني" : "Email"}</th>
                      <th className="px-4 py-3">{isAr ? "الدور" : "Role"}</th>
                      <th className="px-4 py-3">{isAr ? "الحالة" : "Status"}</th>
                      <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                    {filteredUsers.map((u) => (
                      <tr key={u.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                        <td className="px-4 py-3">
                          <div className="font-bold">{isAr ? u.full_name_ar : u.full_name_en}</div>
                          <div className="text-[11px] text-slate-500">{u.phone || "-"}</div>
                        </td>
                        <td className="px-4 py-3 font-mono">{u.email}</td>
                        <td className="px-4 py-3">
                          <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 font-semibold text-indigo-700">
                            {u.platform_role}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`rounded-full px-2.5 py-0.5 font-bold ${u.is_active
                              ? "bg-emerald-50 text-emerald-700"
                              : "bg-slate-100 text-slate-500"
                              }`}
                          >
                            {u.is_active ? (isAr ? "نشط" : "ACTIVE") : isAr ? "معطّل" : "INACTIVE"}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap gap-2">
                            <button
                              type="button"
                              onClick={() => openEditUserModal(u, false)}
                              className="rounded-lg border border-slate-200 px-2.5 py-1 font-semibold text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:text-slate-200 dark:hover:bg-slate-800"
                            >
                              {isAr ? "تعديل" : "Edit"}
                            </button>
                            <button
                              type="button"
                              onClick={() => openEditUserModal(u, true)}
                              className="rounded-lg border border-indigo-200 bg-indigo-50/70 px-2.5 py-1 font-semibold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/30 dark:bg-indigo-500/10 dark:text-indigo-200"
                            >
                              🔑 {isAr ? "إعادة تعيين كلمة المرور" : "Reset Password"}
                            </button>
                            {u.is_active && (
                              <button
                                type="button"
                                onClick={() => setDeactivatingUser(u)}
                                className="rounded-lg border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-500/30 dark:text-rose-300"
                              >
                                {isAr ? "تعطيل" : "Deactivate"}
                              </button>
                            )}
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

        {activeSection === "notifications" && <SuperAdminNotificationProvidersPanel />}

        {activeSection === "health_backups" && (
          <div className="space-y-6">
            {loadingSubTab ? (
              <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500">
                {isAr ? "جاري فحص حالة النظام..." : "Checking live system health..."}
              </div>
            ) : (
              <>
                {health && (
                  <div className="grid gap-4 sm:grid-cols-4">
                    <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">Control PostgreSQL</div>
                      <div className={`mt-1 text-lg font-bold ${health.control_db.ok ? "text-emerald-700" : "text-rose-700"}`}>
                        {health.control_db.ok ? `OK (${health.control_db.latency_ms}ms)` : "DOWN"}
                      </div>
                    </div>
                    <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">Redis Cache / Queue</div>
                      <div className={`mt-1 text-lg font-bold ${health.redis.ok ? "text-emerald-700" : "text-rose-700"}`}>
                        {health.redis.ok ? `OK (${health.redis.latency_ms}ms)` : "DOWN"}
                      </div>
                    </div>
                    <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">{isAr ? "الاشتراكات النشطة" : "Active Subscriptions"}</div>
                      <div className="mt-1 text-lg font-bold">
                        {health.tenants.active_subscriptions} / {health.tenants.total}
                      </div>
                    </div>
                    <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                      <div className="text-xs text-slate-500">{isAr ? "المساحة المتاحة" : "Disk Free / Total"}</div>
                      <div className="mt-1 text-lg font-bold">
                        {health.storage.free_gb} GB / {health.storage.total_gb} GB
                      </div>
                    </div>
                  </div>
                )}

                <SuperAdminBackupHealthPanel />
              </>
            )}
          </div>
        )}

        {activeSection === "audit_logs" && (
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
            {loadingSubTab ? (
              <div className="p-8 text-center text-xs text-slate-500">
                {isAr ? "جاري تحميل سجل التدقيق..." : "Loading audit logs..."}
              </div>
            ) : auditLogs.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">
                {isAr ? "لا توجد سجلات تدقيق بعد." : "No platform audit logs recorded yet."}
              </div>
            ) : (
              <table className="w-full text-start text-xs">
                <thead className="border-b bg-slate-50 text-slate-600 dark:border-white/10 dark:bg-slate-800">
                  <tr>
                    <th className="px-4 py-3">{isAr ? "الوقت" : "Timestamp"}</th>
                    <th className="px-4 py-3">{isAr ? "المنفّذ" : "Actor"}</th>
                    <th className="px-4 py-3">{isAr ? "الإجراء" : "Action"}</th>
                    <th className="px-4 py-3">{isAr ? "المدرسة" : "Tenant"}</th>
                    <th className="px-4 py-3">{isAr ? "التفاصيل" : "Details"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                  {auditLogs.map((log) => (
                    <tr key={log.id}>
                      <td className="px-4 py-2.5 font-mono">{log.created_at?.slice(0, 19).replace("T", " ")}</td>
                      <td className="px-4 py-2.5">{log.actor_label}</td>
                      <td className="px-4 py-2.5 font-bold">{log.action}</td>
                      <td className="px-4 py-2.5 font-mono">{log.tenant_slug || "platform"}</td>
                      <td className="px-4 py-2.5 font-mono text-[11px] text-slate-500">
                        {log.new_values ? JSON.stringify(log.new_values).slice(0, 120) : "-"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {activeSection === "fleet" && (
          <>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
              <div className="rounded-lg border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                <div className="text-xs font-medium text-slate-500">{isAr ? "إجمالي المؤسسات" : "Total Institutions"}</div>
                <div className="mt-1 text-3xl font-bold tabular-nums">{schools.length}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                <div className="text-xs font-medium text-slate-500">{isAr ? "القطاع الخاص" : "Private Sector"}</div>
                <div className="mt-1 text-3xl font-bold text-blue-800 tabular-nums">
                  {schools.filter((s) => s.institution_sector === "PRIVATE").length}
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                <div className="text-xs font-medium text-slate-500">{isAr ? "القطاع الحكومي" : "Public / Gov"}</div>
                <div className="mt-1 text-3xl font-bold text-teal-700 tabular-nums">
                  {schools.filter((s) => s.institution_sector === "PUBLIC").length}
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                <div className="text-xs font-medium text-slate-500">{isAr ? "أهلي / وقفي / خيري" : "Non-Profit"}</div>
                <div className="mt-1 text-3xl font-bold text-amber-700 tabular-nums">
                  {schools.filter((s) => s.institution_sector === "NON_PROFIT").length}
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                <div className="text-xs font-medium text-slate-500">{isAr ? "قواعد بيانات خارجية" : "External DB Hosts"}</div>
                <div className="mt-1 text-3xl font-bold text-indigo-700 tabular-nums">
                  {schools.filter((s) => s.db_host !== "pgbouncer" && s.db_host !== "postgres" && s.db_host !== "127.0.0.1").length}
                </div>
              </div>
            </div>

            {/* Sector Summary KPI Pills (Universities vs. K-12 Schools vs. Institutes vs. Nurseries) */}
            <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3.5 text-xs dark:border-white/10 dark:bg-slate-900">
              <span className="font-bold text-slate-500">
                {isAr ? "توزيع القطاعات التعليمية:" : "Educational Sectors:"}
              </span>
              {(
                [
                  {
                    code: "COLLEGE_UNIVERSITY" as CanonicalInstitutionType,
                    icon: "🏛️",
                    ar: "الجامعات والكليات",
                    en: "Universities & Colleges",
                    activeCls: "border-purple-500 bg-purple-600 text-white",
                    idleCls: "border-purple-200 bg-purple-50 text-purple-800 hover:bg-purple-100 dark:border-purple-500/30 dark:bg-purple-500/15 dark:text-purple-200",
                  },
                  {
                    code: "K12_SCHOOL" as CanonicalInstitutionType,
                    icon: "🏫",
                    ar: "مدارس التعليم العام (K-12)",
                    en: "K-12 Schools",
                    activeCls: "border-emerald-500 bg-emerald-600 text-white",
                    idleCls: "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200",
                  },
                  {
                    code: "TRAINING_INSTITUTE" as CanonicalInstitutionType,
                    icon: "🏢",
                    ar: "معاهد التدريب والتأهيل",
                    en: "Training Institutes",
                    activeCls: "border-sky-500 bg-sky-600 text-white",
                    idleCls: "border-sky-200 bg-sky-50 text-sky-800 hover:bg-sky-100 dark:border-sky-500/30 dark:bg-sky-500/15 dark:text-sky-200",
                  },
                  {
                    code: "KINDERGARTEN_NURSERY" as CanonicalInstitutionType,
                    icon: "🧸",
                    ar: "الروضات والحضانات",
                    en: "Kindergartens & Nurseries",
                    activeCls: "border-pink-500 bg-pink-600 text-white",
                    idleCls: "border-pink-200 bg-pink-50 text-pink-800 hover:bg-pink-100 dark:border-pink-500/30 dark:bg-pink-500/15 dark:text-pink-200",
                  },
                ] as const
              ).map((pill) => {
                const count = schools.filter(
                  (s) => normalizeInstitutionType(s.institution_type) === pill.code,
                ).length;
                const active = tenantTypeFilter === pill.code;
                return (
                  <button
                    key={pill.code}
                    type="button"
                    onClick={() => setTenantTypeFilter(active ? "" : pill.code)}
                    className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-bold transition ${active ? pill.activeCls : pill.idleCls
                      }`}
                  >
                    <span>{pill.icon}</span>
                    <span>{isAr ? pill.ar : pill.en}</span>
                    <span className="rounded-full bg-black/10 px-1.5 py-0.5 text-[10px] font-extrabold tabular-nums">
                      {count}
                    </span>
                  </button>
                );
              })}

              <div className="ms-auto flex flex-wrap items-center gap-1.5">
                <span className="font-bold text-slate-500">{isAr ? "القطاع المالي:" : "Sector:"}</span>
                <button
                  type="button"
                  onClick={() => setTenantSectorFilter("")}
                  className={`rounded-full px-2.5 py-1 text-[11px] font-bold transition ${tenantSectorFilter === ""
                    ? "bg-slate-900 text-white dark:bg-indigo-600"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300"
                    }`}
                >
                  {isAr ? "الكل" : "All"}
                </button>
                {SECTOR_CATALOG.map((sec) => (
                  <button
                    key={sec.code}
                    type="button"
                    onClick={() => setTenantSectorFilter(tenantSectorFilter === sec.code ? "" : sec.code)}
                    className={`rounded-full px-2.5 py-1 text-[11px] font-bold transition ${tenantSectorFilter === sec.code
                      ? sec.code === "PUBLIC"
                        ? "bg-teal-600 text-white"
                        : sec.code === "NON_PROFIT"
                          ? "bg-amber-600 text-white"
                          : "bg-indigo-600 text-white"
                      : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300"
                      }`}
                  >
                    {isAr ? sec.short_ar : sec.short_en}
                  </button>
                ))}
              </div>
            </div>

            <CrudToolbar
              isAr={isAr}
              title={isAr ? "سجل المؤسسات التعليمية" : "Educational Institutions Registry"}
              totalCount={filteredSchools.length}
              search={tenantSearch}
              onSearchChange={setTenantSearch}
              searchPlaceholderAr="بحث باسم المؤسسة (جامعة، مدرسة، معهد، روضة) أو النطاق الفرعي..."
              searchPlaceholderEn="Search institution name (university, school, institute, nursery) or subdomain..."
              filterValue={tenantStatusFilter}
              onFilterChange={setTenantStatusFilter}
              filterOptions={[
                { value: "", labelAr: "جميع الحالات", labelEn: "All Statuses" },
                { value: "ACTIVE", labelAr: "نشطة", labelEn: "Active" },
                { value: "SUSPENDED", labelAr: "موقوفة مؤقتاً", labelEn: "Suspended" },
                { value: "PROVISIONING", labelAr: "قيد التجهيز", labelEn: "Provisioning" },
                { value: "ARCHIVED", labelAr: "مؤرشفة", labelEn: "Archived" },
              ]}
              addLabelAr="إنشاء منشأة تعليمية جديدة"
              addLabelEn="Provision New Institution"
              onAdd={() => setShowProvisionModal(true)}
              onRefresh={refreshTenants}
              extraActions={
                <div className="flex flex-wrap items-center gap-1.5">
                  <select
                    id="sa-filter-institution-type"
                    name="sa_filter_institution_type"
                    aria-label={isAr ? "تصفية حسب القطاع التعليمي" : "Filter by educational sector"}
                    value={tenantTypeFilter}
                    onChange={(e) =>
                      setTenantTypeFilter(e.target.value as "" | CanonicalInstitutionType)
                    }
                    className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 outline-none focus:border-indigo-500 dark:border-white/15 dark:bg-slate-900 dark:text-slate-200"
                  >
                    {SUPER_ADMIN_SECTOR_FILTER_OPTIONS.map((opt) => (
                      <option key={opt.value || "ALL"} value={opt.value}>
                        {isAr ? opt.labelAr : opt.labelEn}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={tenantBulkBusy}
                    onClick={() => void handleBulkTenantExport("XLSX", false)}
                    className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-bold text-emerald-800 hover:bg-emerald-100"
                  >
                    {isAr ? "📊 تصدير المؤسسات XLSX" : "📊 Export Institutions XLSX"}
                  </button>
                  <button
                    type="button"
                    disabled={tenantBulkBusy}
                    onClick={() => void handleBulkTenantExport("CSV", false)}
                    className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    {isAr ? "📄 تصدير CSV" : "📄 Export CSV"}
                  </button>
                </div>
              }
            />

            <BulkActionBar
              isAr={isAr}
              selectedCount={tenantSel.selectedCount}
              totalMatchingCount={filteredSchools.length}
              onSelectAllMatching={() => tenantSel.selectAllMatching(filteredSchools.map((s) => s.id))}
              onClear={tenantSel.clearSelection}
              busy={tenantBulkBusy}
              onExportXlsx={() => void handleBulkTenantExport("XLSX", true)}
              onExportCsv={() => void handleBulkTenantExport("CSV", true)}
              workflowActions={[
                {
                  id: "bulk-activate",
                  labelAr: "تفعيل المؤسسات المحددة",
                  labelEn: "Bulk Activate",
                  icon: "✓",
                  tone: "emerald",
                  onClick: () => void handleBulkTenantStatus("ACTIVE"),
                },
                {
                  id: "bulk-suspend",
                  labelAr: "تعليق المؤسسات المحددة",
                  labelEn: "Bulk Suspend",
                  icon: "⏸",
                  tone: "amber",
                  onClick: () => void handleBulkTenantStatus("SUSPENDED"),
                },
              ]}
            />

            <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
              {filteredSchools.length === 0 ? (
                <div className="p-6">
                  <CrudEmptyState
                    isAr={isAr}
                    titleAr="لا توجد مؤسسات تعليمية مطابقة"
                    titleEn="No matching educational institutions"
                    ctaLabelAr="إنشاء مؤسسة جديدة"
                    ctaLabelEn="Provision First Institution"
                    onAdd={() => setShowProvisionModal(true)}
                  />
                </div>
              ) : (
                <table className="w-full text-start text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600 dark:border-white/10 dark:bg-slate-800">
                    <tr>
                      <th className="w-10 px-3 py-3">
                        <input
                          id="sa-tenants-select-all"
                          name="sa_tenants_select_all"
                          type="checkbox"
                          aria-label={isAr ? "تحديد كل المؤسسات" : "Select all tenants"}
                          checked={tenantSel.allVisibleSelected}
                          onChange={tenantSel.selectAllVisible}
                        />
                      </th>
                      <th className="px-5 py-3">{isAr ? "المؤسسة" : "Institution"}</th>
                      <th className="px-5 py-3">{isAr ? "النطاق" : "Domain / Subdomain"}</th>
                      <th className="px-5 py-3">{isAr ? "القطاع والنوع" : "Sector & Type"}</th>
                      <th className="px-5 py-3">{isAr ? "قاعدة البيانات المعزولة" : "Isolated PostgreSQL DB"}</th>
                      <th className="px-5 py-3">{isAr ? "الحالة" : "Status"}</th>
                      <th className="px-5 py-3">{isAr ? "إجراءات" : "Actions"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                    {filteredSchools.map((school) => {
                      const portalMeta = getSectorPortalMeta(school.institution_type);
                      const sectorMeta = SECTOR_CATALOG.find(
                        (s) => s.code === normalizeSectorType(school.institution_sector),
                      );
                      return (
                        <tr key={school.id} className={`hover:bg-slate-50 dark:hover:bg-slate-800/40 ${tenantSel.isSelected(school.id) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}`}>
                          <td className="px-3 py-3.5">
                            <input
                              id={`sa-tenant-select-${school.id}`}
                              name={`sa_tenant_select_${school.id}`}
                              type="checkbox"
                              aria-label={isAr ? `تحديد ${school.name_ar}` : `Select ${school.name_en}`}
                              checked={tenantSel.isSelected(school.id)}
                              onChange={() => tenantSel.toggleOne(school.id)}
                            />
                          </td>
                          <td className="px-5 py-3.5">
                            <div className="flex items-center gap-3">
                              <div className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200/80 bg-white p-1 shadow-2xs dark:border-white/15">
                                <img
                                  src={resolveSchoolLogo(school)}
                                  alt={isAr ? school.name_ar : school.name_en}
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
                                <div className="font-semibold">{isAr ? school.name_ar : school.name_en}</div>
                                <div className="text-xs text-slate-500">{isAr ? school.name_en : school.name_ar}</div>
                              </div>
                            </div>
                          </td>
                          <td className="px-5 py-3.5 font-mono text-xs">
                            <a href={`https://${school.slug}.${baseDomain}`} target="_blank" rel="noreferrer" className="text-indigo-700 hover:underline">
                              {school.slug}.{baseDomain}
                            </a>
                            {school.custom_domain && (
                              <div className="font-semibold text-blue-800">{school.custom_domain}</div>
                            )}
                            <div className="mt-1 flex flex-wrap gap-2 font-sans">
                              <button type="button" onClick={() => handleImpersonate(school)} className="text-[11px] font-semibold text-emerald-700 hover:underline dark:text-emerald-400">
                                {isAr ? `${portalMeta.portalButtonAr} ↗` : `${portalMeta.icon} ${portalMeta.portalButtonEn} ↗`}
                              </button>
                              {school.custom_domain && (
                                <button type="button" onClick={() => handleVerifyDomain(school)} className="text-[11px] font-semibold text-indigo-700 hover:underline">
                                  {isAr ? "فحص DNS / TLS" : "Verify DNS / TLS"}
                                </button>
                              )}
                            </div>
                          </td>
                          <td className="px-5 py-3.5 text-xs">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span
                                className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${school.institution_sector === "PUBLIC"
                                  ? "bg-teal-100 text-teal-800"
                                  : school.institution_sector === "NON_PROFIT"
                                    ? "bg-amber-100 text-amber-800"
                                    : "bg-indigo-100 text-indigo-800"
                                  }`}
                              >
                                {sectorMeta ? (isAr ? sectorMeta.short_ar : sectorMeta.short_en) : school.institution_sector}
                              </span>
                              <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${portalMeta.badgeClass}`}>
                                {portalMeta.icon} {isAr ? portalMeta.badgeAr : portalMeta.badgeEn}
                              </span>
                            </div>
                            <div className="mt-1 text-[11px] text-slate-400">
                              {school.storage_quota_mb} MB · {school.currency_code || "USD"}
                            </div>
                          </td>
                          <td className="px-5 py-3.5 font-mono text-xs">
                            <div>{school.db_name}</div>
                            <div className="text-slate-400">@{school.db_host}</div>
                            <div className="mt-1 flex flex-wrap gap-2 font-sans">
                              <button type="button" onClick={() => handleVerifyIsolation(school)} className="text-[11px] font-semibold text-indigo-700 hover:underline">
                                {isAr ? "فحص العزل" : "Verify Isolation"}
                              </button>
                              <button type="button" onClick={() => handleRemoteMigrate(school)} className="text-[11px] font-semibold text-slate-700 hover:underline">
                                {isAr ? "ترقية المخطط" : "Migrate"}
                              </button>
                              <button type="button" onClick={() => handleRollbackManaged(school)} className="text-[11px] font-semibold text-rose-700 hover:underline">
                                {isAr ? "تراجع للمدارة" : "Rollback"}
                              </button>
                            </div>
                          </td>
                          <td className="px-5 py-3.5 text-xs font-semibold">
                            <span className={school.status === "ACTIVE" ? "text-emerald-700" : "text-rose-700"}>
                              {school.status}
                            </span>
                          </td>
                          <td className="px-5 py-3.5">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => void handleToggleEdgeKitEntitlement(school)}
                                title={
                                  isAr
                                    ? "تفعيل رخصة خادم الحرم المحلي · Campus Edge Entitlement"
                                    : "Campus Edge Entitlement · تفعيل رخصة خادم الحرم المحلي"
                                }
                                className={`rounded-lg border px-2.5 py-1 text-xs font-bold transition ${school.edge_kit_entitled
                                  ? "border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
                                  : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100 dark:border-white/15 dark:bg-slate-800 dark:text-slate-300"
                                  }`}
                              >
                                {school.edge_kit_entitled
                                  ? isAr
                                    ? "🖥️ رخصة Edge مفعّلة ✓"
                                    : "🖥️ Campus Edge ON ✓"
                                  : isAr
                                    ? "🔒 تفعيل رخصة خادم الحرم المحلي"
                                    : "🔒 Campus Edge Entitlement"}
                              </button>
                              <button
                                type="button"
                                onClick={() => void openPolicyDrawer(school)}
                                className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-bold text-indigo-700 hover:bg-indigo-100"
                              >
                                {isAr ? "السياسة والوحدات" : "Policy & Modules"}
                              </button>
                              <button
                                type="button"
                                onClick={() => openEditTenant(school)}
                                className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                              >
                                {isAr ? "تعديل" : "Edit"}
                              </button>
                              <NextActionButton
                                variant="secondary"
                                disabled={school.status === "ARCHIVED"}
                                onAction={() =>
                                  runWithOverlay(() => toggleStatus(school.slug, school.status), {
                                    messageEn: "Updating institution status...",
                                    messageAr: "جاري تحديث حالة المؤسسة...",
                                  })
                                }
                              >
                                {school.status === "ACTIVE"
                                  ? isAr
                                    ? "إيقاف مؤقت"
                                    : "Suspend"
                                  : isAr
                                    ? "تفعيل"
                                    : "Activate"}
                              </NextActionButton>
                              {school.status !== "ARCHIVED" && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setArchiveError(null);
                                    setArchivingTenant(school);
                                  }}
                                  className="rounded-lg border border-rose-200 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                                >
                                  {isAr ? "أرشفة" : "Archive"}
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </>
        )}
      </div>

      {/* Provision New Institution Modal */}
      <CrudModal
        open={showProvisionModal}
        isAr={isAr}
        title={isAr ? "تسجيل منشأة تعليمية جديدة" : "Provision New Educational Institution"}
        onClose={() => setShowProvisionModal(false)}
        onSubmit={handleProvision}
        submitLabelAr="إنشاء المنشأة"
        submitLabelEn="Create Tenant"
        hasUnsavedDraft={provisionDraft.isDirty || provisionDraft.hasRestoredDraft}
        busy={submitting}
        error={errorMsg}
      >
        <DraftStatusBar
          isAr={isAr}
          hasRestoredDraft={provisionDraft.hasRestoredDraft}
          isDirty={provisionDraft.isDirty}
          lastSavedAt={provisionDraft.lastSavedAt}
          onReset={() => {
            provisionDraft.clearDraft(initialProvisionForm);
            setUseExternalDb(false);
          }}
        />
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input id="sa-provision-slug" name="slug" required dir="ltr" value={form.slug} onChange={(e) => setForm({ ...form, slug: e.target.value })} placeholder="institution-slug" className="rounded-lg border px-3 py-2 font-mono" />
          <input id="sa-provision-custom-domain" name="custom_domain" dir="ltr" value={form.custom_domain} onChange={(e) => setForm({ ...form, custom_domain: e.target.value })} placeholder="erp.institution.edu.ye (optional)" className="rounded-lg border px-3 py-2 font-mono" />
          <input id="sa-provision-name-en" name="name_en" required value={form.name_en} onChange={(e) => setForm({ ...form, name_en: e.target.value })} placeholder="Institution Name (EN)" className="rounded-lg border px-3 py-2" />
          <input id="sa-provision-name-ar" name="name_ar" required dir="rtl" value={form.name_ar} onChange={(e) => setForm({ ...form, name_ar: e.target.value })} placeholder="اسم المنشأة التعليمية (عربي)" className="rounded-lg border px-3 py-2" />
          <select id="sa-provision-sector" name="institution_sector" value={form.institution_sector} onChange={(e) => setForm({ ...form, institution_sector: e.target.value })} className="rounded-lg border px-3 py-2">
            {SECTOR_CATALOG.map((sec) => (
              <option key={sec.code} value={sec.code}>
                {isAr ? sec.label_ar : sec.label_en}
              </option>
            ))}
          </select>
          <select id="sa-provision-type" name="institution_type" value={form.institution_type} onChange={(e) => setForm({ ...form, institution_type: e.target.value })} className="rounded-lg border px-3 py-2">
            {INSTITUTION_TYPE_CATALOG.map((it) => {
              const pm = getSectorPortalMeta(it.code);
              return (
                <option key={it.code} value={it.code}>
                  {pm.icon} {isAr ? pm.badgeAr : pm.badgeEn}
                </option>
              );
            })}
          </select>
          <input id="sa-provision-currency" name="currency_code" value={form.currency_code} onChange={(e) => setForm({ ...form, currency_code: e.target.value.toUpperCase() })} placeholder="USD" maxLength={3} className="rounded-lg border px-3 py-2 font-mono" />
          <input id="sa-provision-storage-quota" name="storage_quota_mb" type="number" value={form.storage_quota_mb} onChange={(e) => setForm({ ...form, storage_quota_mb: Number(e.target.value) || 5120 })} className="rounded-lg border px-3 py-2" />
        </div>
        <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50/70 p-3 text-xs dark:border-white/15 dark:bg-slate-800/40">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "الشعار الرسمي للمؤسسة (اختياري)" : "Official Institution Logo (Optional)"}
              </div>
              <div className="text-[11px] text-slate-500">
                {provisionLogoFile
                  ? provisionLogoFile.name
                  : isAr
                    ? "PNG / JPG / WebP / SVG بحد أقصى 2MB"
                    : "PNG / JPG / WebP / SVG up to 2MB"}
              </div>
            </div>
            <label className="cursor-pointer rounded-lg border border-indigo-200 bg-white px-3 py-1.5 font-semibold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-500/30 dark:bg-slate-900 dark:text-indigo-300">
              {isAr ? "اختيار شعار" : "Choose Logo"}
              <input
                type="file"
                accept="image/png,image/jpeg,image/webp,image/svg+xml"
                className="hidden"
                onChange={(e) => setProvisionLogoFile(e.target.files?.[0] || null)}
              />
            </label>
          </div>
        </div>
        <label htmlFor="sa-provision-hide-branding" className="flex items-center gap-2 text-xs">
          <input id="sa-provision-hide-branding" name="hide_platform_branding" type="checkbox" checked={form.hide_platform_branding} onChange={(e) => setForm({ ...form, hide_platform_branding: e.target.checked })} />
          <span>{isAr ? "تفعيل الهوية البيضاء الكاملة" : "Enable Full White-Label"}</span>
        </label>
        <label htmlFor="sa-provision-use-ext-db" className="flex items-center gap-2 text-xs">
          <input id="sa-provision-use-ext-db" name="use_external_db" type="checkbox" checked={useExternalDb} onChange={(e) => setUseExternalDb(e.target.checked)} />
          <span>{isAr ? "استخدام خادم PostgreSQL خارجي مخصص" : "Connect External Dedicated PostgreSQL Server"}</span>
        </label>
        {useExternalDb && (
          <div className="grid gap-2 rounded-lg border p-3 text-xs sm:grid-cols-2">
            <input id="sa-provision-ext-host" name="ext_db_host" required value={form.ext_db_host} onChange={(e) => setForm({ ...form, ext_db_host: e.target.value })} placeholder="db host" className="rounded border px-2 py-1.5" />
            <input id="sa-provision-ext-port" name="ext_db_port" type="number" value={form.ext_db_port} onChange={(e) => setForm({ ...form, ext_db_port: Number(e.target.value) || 5432 })} className="rounded border px-2 py-1.5" />
            <input id="sa-provision-ext-name" name="ext_db_name" required value={form.ext_db_name} onChange={(e) => setForm({ ...form, ext_db_name: e.target.value })} placeholder="db name" className="rounded border px-2 py-1.5" />
            <input id="sa-provision-ext-user" name="ext_db_user" required value={form.ext_db_user} onChange={(e) => setForm({ ...form, ext_db_user: e.target.value })} placeholder="db user" className="rounded border px-2 py-1.5" />
            <input id="sa-provision-ext-password" name="ext_db_password" required type="password" autoComplete="new-password" value={form.ext_db_password} onChange={(e) => setForm({ ...form, ext_db_password: e.target.value })} placeholder="db password" className="rounded border px-2 py-1.5" />
            <select id="sa-provision-ext-ssl" name="ext_db_ssl_mode" value={form.ext_db_ssl_mode} onChange={(e) => setForm({ ...form, ext_db_ssl_mode: e.target.value })} className="rounded border px-2 py-1.5">
              <option value="require">require</option>
              <option value="verify-full">verify-full</option>
            </select>
          </div>
        )}
      </CrudModal>

      {/* Edit Tenant Modal */}
      <CrudModal
        open={Boolean(editingTenant)}
        isAr={isAr}
        title={isAr ? `تعديل بيانات المؤسسة (${editingTenant?.slug || ""})` : `Edit Tenant (${editingTenant?.slug || ""})`}
        onClose={() => setEditingTenant(null)}
        onSubmit={handleSaveTenantEdit}
        busy={editTenantBusy}
        error={editTenantError}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          {editingTenant && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50/80 p-3 sm:col-span-2 dark:border-white/10 dark:bg-slate-800/50">
              <div className="flex items-center gap-3">
                <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-white p-1.5 shadow-2xs">
                  <img
                    src={editTenantLogoUrl || resolveSchoolLogo(editingTenant)}
                    alt={editingTenant.name_en}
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
                <div>
                  <div className="font-bold text-slate-800 dark:text-slate-100">
                    {isAr ? "الشعار الرسمي للمؤسسة (تحديث فوري ثنائي الاتجاه)" : "Official Tenant Brand Logo (Two-Way Sync)"}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    {isAr
                      ? "PNG / JPG / WebP / SVG ≤ 2MB · ينعكس تلقائياً في PDF والواجهات والأيقونة"
                      : "PNG / JPG / WebP / SVG ≤ 2MB · Auto-syncs across PDFs, Portals & Favicon"}
                  </div>
                </div>
              </div>
              <label className="cursor-pointer rounded-lg bg-indigo-600 px-3.5 py-2 font-bold text-white shadow-2xs hover:bg-indigo-700">
                {editTenantLogoBusy
                  ? isAr
                    ? "جاري الرفع..."
                    : "Uploading..."
                  : isAr
                    ? "رفع / تغيير الشعار"
                    : "Upload / Change Logo"}
                <input
                  id="sa-edit-tenant-logo-file"
                  type="file"
                  accept="image/png,image/jpeg,image/webp,image/svg+xml"
                  disabled={editTenantLogoBusy}
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    e.target.value = "";
                    void handleSuperAdminUploadTenantLogo(editingTenant.slug, f);
                  }}
                />
              </label>
            </div>
          )}
          <label htmlFor="sa-edit-tenant-name-en" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الاسم بالإنجليزية" : "Name (EN)"}</span>
            <input id="sa-edit-tenant-name-en" name="edit_name_en" required value={editTenantForm.name_en} onChange={(e) => setEditTenantForm({ ...editTenantForm, name_en: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label htmlFor="sa-edit-tenant-name-ar" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الاسم بالعربية" : "Name (AR)"}</span>
            <input id="sa-edit-tenant-name-ar" name="edit_name_ar" required dir="rtl" value={editTenantForm.name_ar} onChange={(e) => setEditTenantForm({ ...editTenantForm, name_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label htmlFor="sa-edit-tenant-custom-domain" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "النطاق المخصص" : "Custom Domain"}</span>
            <input id="sa-edit-tenant-custom-domain" name="edit_custom_domain" dir="ltr" value={editTenantForm.custom_domain} onChange={(e) => setEditTenantForm({ ...editTenantForm, custom_domain: e.target.value })} placeholder="erp.school.edu.ye" className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label htmlFor="sa-edit-tenant-currency" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "العملة" : "Currency"}</span>
            <input id="sa-edit-tenant-currency" name="edit_currency_code" value={editTenantForm.currency_code} onChange={(e) => setEditTenantForm({ ...editTenantForm, currency_code: e.target.value.toUpperCase() })} maxLength={3} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label htmlFor="sa-edit-tenant-sector" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "القطاع" : "Sector"}</span>
            <select id="sa-edit-tenant-sector" name="edit_institution_sector" value={editTenantForm.institution_sector} onChange={(e) => setEditTenantForm({ ...editTenantForm, institution_sector: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              {SECTOR_CATALOG.map((sec) => (
                <option key={sec.code} value={sec.code}>
                  {isAr ? sec.label_ar : sec.label_en}
                </option>
              ))}
            </select>
          </label>
          <label htmlFor="sa-edit-tenant-type" className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "نوع المنشأة التعليمية" : "Institution Type"}</span>
            <select id="sa-edit-tenant-type" name="edit_institution_type" value={editTenantForm.institution_type} onChange={(e) => setEditTenantForm({ ...editTenantForm, institution_type: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              {INSTITUTION_TYPE_CATALOG.map((it) => {
                const pm = getSectorPortalMeta(it.code);
                return (
                  <option key={it.code} value={it.code}>
                    {pm.icon} {isAr ? pm.badgeAr : pm.badgeEn}
                  </option>
                );
              })}
            </select>
          </label>
          <label htmlFor="sa-edit-tenant-storage-quota" className="space-y-1 sm:col-span-2">
            <span className="font-semibold text-slate-600">{isAr ? "حد التخزين (MB)" : "Storage Quota (MB)"}</span>
            <input id="sa-edit-tenant-storage-quota" name="edit_storage_quota_mb" type="number" min={256} value={editTenantForm.storage_quota_mb} onChange={(e) => setEditTenantForm({ ...editTenantForm, storage_quota_mb: Number(e.target.value) || 5120 })} className="w-full rounded-lg border px-3 py-2" />
          </label>
        </div>
        <label htmlFor="sa-edit-tenant-hide-branding" className="flex items-center gap-2 text-xs">
          <input id="sa-edit-tenant-hide-branding" name="edit_hide_platform_branding" type="checkbox" checked={editTenantForm.hide_platform_branding} onChange={(e) => setEditTenantForm({ ...editTenantForm, hide_platform_branding: e.target.checked })} />
          <span>{isAr ? "إخفاء شعار المنصة (White-Label)" : "Hide Platform Branding (White-Label)"}</span>
        </label>
        <label htmlFor="sa-edit-tenant-edge-kit-entitled" className="flex items-center gap-2 text-xs font-semibold">
          <input
            id="sa-edit-tenant-edge-kit-entitled"
            name="edit_edge_kit_entitled"
            type="checkbox"
            checked={editTenantForm.edge_kit_entitled}
            onChange={(e) =>
              setEditTenantForm({ ...editTenantForm, edge_kit_entitled: e.target.checked })
            }
          />
          <span>
            {isAr
              ? "تفعيل رخصة خادم الحرم المحلي · Campus Edge Entitlement"
              : "Campus Edge Entitlement · تفعيل رخصة خادم الحرم المحلي"}
          </span>
        </label>
      </CrudModal>

      {/* Archive Tenant Confirm Modal */}
      {/* Tenant Policy Inspector & Module Override Drawer */}
      {policyDrawerTenant && (
        <div role="dialog" aria-modal="true" className="fixed inset-0 z-[110] flex justify-end bg-slate-950/50 backdrop-blur-xs">
          <div className="flex h-full w-full max-w-xl flex-col bg-white shadow-2xl dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4 dark:border-white/10">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-white p-1 shadow-2xs dark:border-white/15">
                  <img
                    src={resolveSchoolLogo(policyDrawerTenant)}
                    alt={policyDrawerTenant.name_en}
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
                <div>
                  <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                    {isAr
                      ? `فاحص سياسة المنشأة والوحدات (${policyDrawerTenant.slug})`
                      : `Tenant Policy & Module Inspector (${policyDrawerTenant.slug})`}
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    {isAr ? policyDrawerTenant.name_ar : policyDrawerTenant.name_en}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setPolicyDrawerTenant(null)}
                className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-bold hover:bg-slate-100 dark:border-white/10 dark:hover:bg-slate-800"
              >
                ✕
              </button>
            </div>

            <div className="erp-thin-scroll flex-1 space-y-5 overflow-y-auto p-6 text-xs">
              {policyDrawerErr && (
                <div dir="auto" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 font-semibold text-rose-800">
                  {policyDrawerErr}
                </div>
              )}
              {policyDrawerLoading || !policyDrawerForm ? (
                <div className="py-10 text-center text-slate-500">
                  {isAr ? "جاري تحميل السياسة والوحدات..." : "Loading tenant policy & modules..."}
                </div>
              ) : (
                <>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label htmlFor="sa-policy-institution-type" className="space-y-1">
                      <span className="font-bold text-slate-600">{isAr ? "نوع المنشأة" : "Institution Type"}</span>
                      <select
                        id="sa-policy-institution-type"
                        name="policy_institution_type"
                        value={policyDrawerForm.institution_type}
                        onChange={(e) =>
                          setPolicyDrawerForm({
                            ...policyDrawerForm,
                            institution_type: e.target.value as CanonicalInstitutionType,
                          })
                        }
                        className="w-full rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                      >
                        {INSTITUTION_TYPE_CATALOG.map((it) => (
                          <option key={it.code} value={it.code}>
                            {isAr ? it.label_ar : it.label_en}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label htmlFor="sa-policy-institution-sector" className="space-y-1">
                      <span className="font-bold text-slate-600">{isAr ? "القطاع" : "Sector Type"}</span>
                      <select
                        id="sa-policy-institution-sector"
                        name="policy_institution_sector"
                        value={policyDrawerForm.institution_sector}
                        onChange={(e) =>
                          setPolicyDrawerForm({
                            ...policyDrawerForm,
                            institution_sector: e.target.value as CanonicalSectorType,
                          })
                        }
                        className="w-full rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                      >
                        {SECTOR_CATALOG.map((sec) => (
                          <option key={sec.code} value={sec.code}>
                            {isAr ? sec.label_ar : sec.label_en}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label htmlFor="sa-policy-accounting-mode" className="space-y-1">
                      <span className="font-bold text-slate-600">{isAr ? "المعيار المحاسبي" : "Accounting Mode"}</span>
                      <select
                        id="sa-policy-accounting-mode"
                        name="policy_accounting_mode"
                        value={policyDrawerForm.accounting_mode}
                        onChange={(e) =>
                          setPolicyDrawerForm({
                            ...policyDrawerForm,
                            accounting_mode: e.target.value as AccountingMode,
                          })
                        }
                        className="w-full rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                      >
                        {(Object.keys(POLICY_LABELS.accounting_mode) as AccountingMode[]).map((k) => (
                          <option key={k} value={k}>
                            {isAr ? POLICY_LABELS.accounting_mode[k].ar : POLICY_LABELS.accounting_mode[k].en}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label htmlFor="sa-policy-budget-enforcement" className="space-y-1">
                      <span className="font-bold text-slate-600">{isAr ? "إنفاذ الميزانية" : "Budget Enforcement"}</span>
                      <select
                        id="sa-policy-budget-enforcement"
                        name="policy_budget_enforcement"
                        value={policyDrawerForm.budget_enforcement}
                        onChange={(e) =>
                          setPolicyDrawerForm({
                            ...policyDrawerForm,
                            budget_enforcement: e.target.value as BudgetEnforcementMode,
                          })
                        }
                        className="w-full rounded-lg border px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
                      >
                        {(Object.keys(POLICY_LABELS.budget_enforcement) as BudgetEnforcementMode[]).map((k) => (
                          <option key={k} value={k}>
                            {isAr ? POLICY_LABELS.budget_enforcement[k].ar : POLICY_LABELS.budget_enforcement[k].en}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>

                  <div className="space-y-2">
                    <div className="font-extrabold text-slate-800 dark:text-slate-100">
                      {isAr ? "تخصيص الوحدات المفعّلة (Super Admin Override)" : "Enabled Modules Override"}
                    </div>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {WORKSPACE_MODULE_CATALOG.map((mod) => {
                        const isOn = Boolean(policyDrawerForm.enabled_modules[mod.key]);
                        return (
                          <button
                            key={mod.key}
                            type="button"
                            onClick={() =>
                              setPolicyDrawerForm({
                                ...policyDrawerForm,
                                enabled_modules: {
                                  ...policyDrawerForm.enabled_modules,
                                  [mod.key]: !isOn,
                                },
                              })
                            }
                            className={`flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-start transition ${isOn
                              ? "border-emerald-300 bg-emerald-50/70 dark:border-emerald-500/40 dark:bg-emerald-500/10"
                              : "border-slate-200 bg-white dark:border-white/10 dark:bg-slate-950"
                              }`}
                          >
                            <span className="font-semibold text-slate-800 dark:text-slate-200">
                              {isAr ? mod.label_ar : mod.label_en}
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${isOn ? "bg-emerald-600 text-white" : "bg-slate-200 text-slate-600"
                                }`}
                            >
                              {isOn ? "ON" : "OFF"}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                </>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 px-6 py-4 dark:border-white/10">
              <button
                type="button"
                disabled={policyDrawerBusy || policyDrawerLoading}
                onClick={() => void handleSavePolicyOverride(true)}
                className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-bold text-amber-800 hover:bg-amber-100 disabled:opacity-50"
              >
                {isAr ? "استعادة الإعداد القياسي" : "Reset to Canonical Preset"}
              </button>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setPolicyDrawerTenant(null)}
                  className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold hover:bg-slate-100"
                >
                  {isAr ? "إلغاء" : "Cancel"}
                </button>
                <button
                  type="button"
                  disabled={policyDrawerBusy || policyDrawerLoading}
                  onClick={() => void handleSavePolicyOverride(false)}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-extrabold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {policyDrawerBusy
                    ? isAr
                      ? "جاري الحفظ..."
                      : "Saving..."
                    : isAr
                      ? "حفظ وتطبيق السياسة"
                      : "Save Policy Override"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      <ConfirmDeleteModal
        open={Boolean(archivingTenant)}
        isAr={isAr}
        actionType="archive"
        itemLabel={archivingTenant ? `${archivingTenant.name_ar} (${archivingTenant.slug})` : ""}
        detailMessage={
          isAr
            ? "سيتم نقل حالة المؤسسة إلى ARCHIVED وإيقاف الوصول إلى لوحتها مع الاحتفاظ بقاعدة البيانات."
            : "This marks the tenant ARCHIVED and disables access while preserving its isolated database."
        }
        busy={archiveBusy}
        error={archiveError}
        onCancel={() => setArchivingTenant(null)}
        onConfirm={handleConfirmArchiveTenant}
      />

      {/* Platform User Create / Edit / Password Reset Modal */}
      <CrudModal
        open={showUserModal}
        isAr={isAr}
        title={
          editingUser
            ? passwordResetMode
              ? isAr
                ? "إعادة تعيين كلمة مرور مشرف المنصة"
                : "Reset Platform Admin Password"
              : isAr
                ? "تعديل مشرف المنصة"
                : "Edit Platform Admin"
            : isAr
              ? "إضافة مشرف منصة جديد"
              : "Add Platform Admin"
        }
        subtitle={
          editingUser
            ? editingUser.email
            : isAr
              ? "تُطبق سياسة كلمات المرور القوية (10+ أحرف مع 5 قواعد أمان) على جميع حسابات مشرفي المنصة."
              : "Strong 5-rule password policy (10+ chars) is enforced on all Control-Plane admin accounts."
        }
        onClose={() => setShowUserModal(false)}
        onSubmit={handleSaveUser}
        submitLabelAr={
          editingUser
            ? passwordResetMode
              ? "تحديث كلمة المرور"
              : "حفظ التعديلات"
            : "إنشاء الحساب"
        }
        submitLabelEn={
          editingUser
            ? passwordResetMode
              ? "Update Password"
              : "Save Changes"
            : "Create Admin"
        }
        submitDisabled={isUserSubmitDisabled}
        hasUnsavedDraft={!editingUser && (platformUserDraft.isDirty || platformUserDraft.hasRestoredDraft)}
        busy={userBusy}
        error={userError}
      >
        {!editingUser && (
          <DraftStatusBar
            isAr={isAr}
            hasRestoredDraft={platformUserDraft.hasRestoredDraft}
            isDirty={platformUserDraft.isDirty}
            lastSavedAt={platformUserDraft.lastSavedAt}
            onReset={() => platformUserDraft.clearDraft(initialPlatformUserForm)}
          />
        )}
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <label htmlFor="sa-user-email" className="space-y-1 sm:col-span-2">
            <span className="font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "البريد الإلكتروني" : "Email"}
            </span>
            <input
              id="sa-user-email"
              name="email"
              autoComplete="email"
              required
              type="email"
              dir="ltr"
              disabled={Boolean(editingUser)}
              value={userForm.email}
              onChange={(e) => setUserForm({ ...userForm, email: e.target.value })}
              placeholder="admin@edu-ye.online"
              className="w-full rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100 dark:border-white/15 dark:bg-slate-950 dark:disabled:bg-slate-800"
            />
          </label>
          <label htmlFor="sa-user-full-name-en" className="space-y-1">
            <span className="font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "الاسم بالإنجليزية" : "Full Name (EN)"}
            </span>
            <input
              id="sa-user-full-name-en"
              name="full_name_en"
              autoComplete="name"
              required
              value={userForm.full_name_en}
              onChange={(e) => setUserForm({ ...userForm, full_name_en: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
          </label>
          <label htmlFor="sa-user-full-name-ar" className="space-y-1">
            <span className="font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "الاسم بالعربية" : "Full Name (AR)"}
            </span>
            <input
              id="sa-user-full-name-ar"
              name="full_name_ar"
              required
              dir="rtl"
              value={userForm.full_name_ar}
              onChange={(e) => setUserForm({ ...userForm, full_name_ar: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
          </label>
          <label htmlFor="sa-user-phone" className="space-y-1">
            <span className="font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "رقم الهاتف (لواتساب)" : "Phone (for WhatsApp)"}
            </span>
            <input
              id="sa-user-phone"
              name="phone"
              type="tel"
              autoComplete="tel"
              dir="ltr"
              placeholder="+967770000000"
              value={userForm.phone}
              onChange={(e) => setUserForm({ ...userForm, phone: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
          </label>
          <label htmlFor="sa-user-platform-role" className="space-y-1">
            <span className="font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "الدور" : "Platform Role"}
            </span>
            <select
              id="sa-user-platform-role"
              name="platform_role"
              value={userForm.platform_role}
              onChange={(e) => setUserForm({ ...userForm, platform_role: e.target.value })}
              className="w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            >
              <option value="PLATFORM_SUPER_ADMIN">PLATFORM_SUPER_ADMIN</option>
              <option value="SUPPORT_ENGINEER">SUPPORT_ENGINEER</option>
              <option value="BILLING_ADMIN">BILLING_ADMIN</option>
              <option value="MINISTRY_AUDITOR">MINISTRY_AUDITOR</option>
            </select>
          </label>

          {/* Password Field with Live 5-Rule Checklist, Show/Hide Toggle & 1-Click Strong Generator */}
          <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3 sm:col-span-2 dark:border-white/10 dark:bg-slate-950/60">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label
                htmlFor="sa-user-password"
                className="font-semibold text-slate-700 dark:text-slate-200"
              >
                {editingUser && !passwordResetMode
                  ? isAr
                    ? "كلمة مرور جديدة — اختياري (10+ أحرف تشمل حرفاً كبيراً A-Z وصغيراً ورقماً ورمزاً)"
                    : "New Password — optional (10+ chars including A-Z uppercase, a-z lowercase, 0-9 digit & symbol)"
                  : isAr
                    ? "كلمة المرور (10+ أحرف تشمل حرفاً كبيراً A-Z وصغيراً ورقماً ورمزاً)"
                    : "Password (10+ chars including A-Z uppercase, a-z lowercase, 0-9 digit & symbol)"}
              </label>
              <button
                type="button"
                onClick={() => void handleGenerateAndCopyPassword()}
                className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-bold text-indigo-700 transition hover:bg-indigo-100 dark:border-indigo-500/40 dark:bg-indigo-500/15 dark:text-indigo-200"
              >
                <span>⚡</span>
                <span>
                  {passwordCopiedHint
                    ? isAr
                      ? "✓ تم التوليد والنسخ"
                      : "✓ Generated & Copied"
                    : isAr
                      ? "توليد كلمة مرور قوية + نسخ"
                      : "Generate Strong Password + Copy"}
                </span>
              </button>
            </div>

            <div className="flex items-stretch gap-2">
              <input
                id="sa-user-password"
                name="password"
                type={showUserPassword ? "text" : "password"}
                dir="ltr"
                autoComplete="new-password"
                required={!editingUser || passwordResetMode}
                value={userForm.password}
                onChange={(e) => setUserForm({ ...userForm, password: e.target.value })}
                placeholder={
                  isAr ? "مثال: Sanaa@2026#Admin" : "e.g. Sanaa@2026#Admin"
                }
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 dark:border-white/15 dark:bg-slate-900 dark:text-slate-100"
              />
              <button
                type="button"
                onClick={() => setShowUserPassword((prev) => !prev)}
                aria-pressed={showUserPassword}
                className="shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-[11px] font-bold text-slate-700 transition hover:bg-slate-100 dark:border-white/15 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
              >
                {showUserPassword
                  ? isAr
                    ? "🙈 إخفاء"
                    : "🙈 Hide"
                  : isAr
                    ? "👁️ إظهار"
                    : "👁️ Show"}
              </button>
            </div>

            {/* Live 5-Rule Requirement Pills */}
            <div
              className="flex flex-wrap items-center gap-1.5 pt-0.5"
              aria-live="polite"
              data-testid="sa-password-checklist"
            >
              {(
                [
                  { ok: userPasswordEval.minLen, ar: "10+ أحرف", en: "10+ chars" },
                  { ok: userPasswordEval.hasUpper, ar: "A-Z كبير", en: "A-Z upper" },
                  { ok: userPasswordEval.hasLower, ar: "a-z صغير", en: "a-z lower" },
                  { ok: userPasswordEval.hasDigit, ar: "0-9 رقم", en: "0-9 digit" },
                  { ok: userPasswordEval.hasSymbol, ar: "!@# رمز", en: "!@# symbol" },
                ] as const
              ).map((rule) => (
                <span
                  key={rule.en}
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-bold transition ${rule.ok
                    ? "border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-200"
                    : "border-slate-200 bg-slate-100 text-slate-500 dark:border-white/10 dark:bg-slate-800 dark:text-slate-400"
                    }`}
                >
                  <span>{rule.ok ? "✓" : "•"}</span>
                  <span>{isAr ? rule.ar : rule.en}</span>
                </span>
              ))}
            </div>
            {isUserSubmitDisabled && (
              <p dir="auto" className="text-[11px] font-medium text-amber-700 dark:text-amber-300">
                {isAr
                  ? "زر الحفظ سيتفعّل تلقائياً فور استيفاء جميع القواعد الخمس أعلاه."
                  : "Submit unlocks automatically once all 5 password requirements turn green."}
              </p>
            )}
          </div>
        </div>
        {editingUser && (
          <label htmlFor="sa-user-is-active" className="flex items-center gap-2 text-xs">
            <input
              id="sa-user-is-active"
              name="is_active"
              type="checkbox"
              checked={userForm.is_active}
              onChange={(e) => setUserForm({ ...userForm, is_active: e.target.checked })}
            />
            <span>{isAr ? "الحساب نشط" : "Account Active"}</span>
          </label>
        )}
      </CrudModal>

      {/* Post-Creation / Password-Reset 1-Click Credentials & WhatsApp (wa.me) Handoff Modal */}
      {credentialsHandoff && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/60 px-4 pt-6 pb-6 backdrop-blur-xs"
          dir={isAr ? "rtl" : "ltr"}
          onClick={() => setCredentialsHandoff(null)}
        >
          <div
            className="erp-thin-scroll max-h-[88vh] w-full max-w-lg space-y-4 overflow-y-auto rounded-2xl border border-emerald-200 bg-white p-5 text-xs shadow-2xl dark:border-emerald-500/30 dark:bg-slate-900"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-200 pb-3 dark:border-white/10">
              <div className="text-sm font-extrabold text-emerald-800 dark:text-emerald-200">
                🔑{" "}
                {credentialsHandoff.isReset
                  ? isAr
                    ? `تم تحديث كلمة المرور — ${credentialsHandoff.fullNameAr}`
                    : `Password Updated — ${credentialsHandoff.fullNameEn}`
                  : isAr
                    ? `تم إنشاء مشرف المنصة — ${credentialsHandoff.fullNameAr}`
                    : `Platform Admin Created — ${credentialsHandoff.fullNameEn}`}
              </div>
              <button
                type="button"
                aria-label={isAr ? "إغلاق" : "Close"}
                onClick={() => setCredentialsHandoff(null)}
                className="rounded-lg border border-slate-200 px-2 py-1 font-bold text-slate-500 hover:bg-slate-100 dark:border-white/10 dark:hover:bg-slate-800"
              >
                ✕
              </button>
            </div>

            <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3.5 dark:border-white/10 dark:bg-slate-950">
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-500">{isAr ? "البريد الإلكتروني:" : "Email:"}</span>
                <span className="font-mono font-bold text-slate-900 dark:text-white" dir="ltr">
                  {credentialsHandoff.email}
                </span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-500">{isAr ? "الدور:" : "Role:"}</span>
                <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-mono text-[11px] font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                  {credentialsHandoff.role}
                </span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-500">{isAr ? "كلمة المرور:" : "Password:"}</span>
                <div className="flex items-center gap-2">
                  <span className="font-mono font-bold text-emerald-700 dark:text-emerald-300" dir="ltr">
                    {showHandoffPassword ? credentialsHandoff.password : "••••••••••••"}
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowHandoffPassword((v) => !v)}
                    className="rounded border border-slate-300 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600 hover:bg-slate-100 dark:border-white/15 dark:text-slate-300"
                  >
                    {showHandoffPassword
                      ? isAr
                        ? "إخفاء"
                        : "Hide"
                      : isAr
                        ? "إظهار"
                        : "Show"}
                  </button>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void handleCopyHandoffCredentials(credentialsHandoff)}
                className="flex-1 rounded-xl bg-indigo-600 px-4 py-2.5 font-bold text-white transition hover:bg-indigo-700"
              >
                {copiedHandoff
                  ? isAr
                    ? "✓ تم نسخ بيانات الدخول!"
                    : "✓ Credentials Copied!"
                  : isAr
                    ? "📋 نسخ بيانات الدخول"
                    : "📋 Copy Credentials"}
              </button>
              <a
                href={buildPlatformWhatsAppUrl(
                  credentialsHandoff,
                  typeof window !== "undefined"
                    ? `${window.location.origin}/login?next=/super-admin`
                    : `https://${baseDomain}/login?next=/super-admin`,
                  isAr,
                )}
                target="_blank"
                rel="noopener noreferrer"
                className="flex-1 rounded-xl bg-emerald-600 px-4 py-2.5 text-center font-bold text-white transition hover:bg-emerald-700"
              >
                💬 {isAr ? "إرسال بيانات الدخول عبر واتساب (wa.me)" : "Send Login via WhatsApp (wa.me)"}
              </a>
            </div>

            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              {credentialsHandoff.phone
                ? isAr
                  ? `سيفتح واتساب مباشرة لرقم المشرف (${credentialsHandoff.phone}) مع رسالة بيانات الدخول الجاهزة.`
                  : `Opens WhatsApp directly to ${credentialsHandoff.phone} with pre-filled login details.`
                : isAr
                  ? "لم يُدخل رقم هاتف — سيفتح واتساب لاختيار جهة الاتصال مع رسالة بيانات الدخول الجاهزة."
                  : "No phone was supplied — WhatsApp will open contact picker with pre-filled login details."}
            </p>
          </div>
        </div>
      )}

      <ConfirmDeleteModal
        open={Boolean(deactivatingUser)}
        isAr={isAr}
        actionType="deactivate"
        itemLabel={deactivatingUser?.email || ""}
        busy={deactivateUserBusy}
        onCancel={() => setDeactivatingUser(null)}
        onConfirm={handleConfirmDeactivateUser}
      />
    </div>
  );
}
