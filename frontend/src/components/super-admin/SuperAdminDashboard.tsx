"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  INSTITUTION_TYPE_CATALOG,
  POLICY_LABELS,
  SECTOR_CATALOG,
  WORKSPACE_MODULE_CATALOG,
  getInstitutionTerms,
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
  storage_quota_mb: number;
  currency_code?: string;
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
    "fleet" | "platform_users" | "billing_plans" | "branding_cms" | "template_packs" | "health_backups" | "audit_logs"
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
  });
  const [editTenantBusy, setEditTenantBusy] = useState(false);
  const [editTenantError, setEditTenantError] = useState<string | null>(null);
  const [archivingTenant, setArchivingTenant] = useState<SchoolTenantSummary | null>(null);
  const [archiveBusy, setArchiveBusy] = useState(false);
  const [archiveError, setArchiveError] = useState<string | null>(null);

  // Platform Users CRUD state
  const [platformUsers, setPlatformUsers] = useState<PlatformUserRow[]>([]);
  const [userSearch, setUserSearch] = useState("");
  const [userStatusFilter, setUserStatusFilter] = useState("");
  const [showUserModal, setShowUserModal] = useState(false);
  const [editingUser, setEditingUser] = useState<PlatformUserRow | null>(null);
  const [userForm, setUserForm] = useState({
    email: "",
    full_name_en: "",
    full_name_ar: "",
    phone: "",
    platform_role: "PLATFORM_SUPER_ADMIN",
    password: "",
    is_active: true,
  });
  const [userBusy, setUserBusy] = useState(false);
  const [userError, setUserError] = useState<string | null>(null);
  const [deactivatingUser, setDeactivatingUser] = useState<PlatformUserRow | null>(null);
  const [deactivateUserBusy, setDeactivateUserBusy] = useState(false);

  const [health, setHealth] = useState<SystemHealthData | null>(null);
  const [backups, setBackups] = useState<
    Record<string, Array<{ bundle_name: string; size_mb: number; created_at_utc?: string }>> | null
  >(null);
  const [auditLogs, setAuditLogs] = useState<AuditLogRow[]>([]);
  const [loadingSubTab, setLoadingSubTab] = useState(false);

  const [form, setForm] = useState({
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
  });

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

  function openEditTenant(school: SchoolTenantSummary) {
    setEditTenantError(null);
    setEditingTenant(school);
    setEditTenantForm({
      name_en: school.name_en,
      name_ar: school.name_ar,
      custom_domain: school.custom_domain || "",
      institution_type: normalizeInstitutionType(school.institution_type),
      institution_sector: school.institution_sector,
      currency_code: school.currency_code || "USD",
      storage_quota_mb: school.storage_quota_mb || 5120,
      hide_platform_branding: Boolean(school.hide_platform_branding),
    });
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
        }),
      });
      await refreshTenants();
      setEditingTenant(null);
      setOpsBanner(
        isAr
          ? `تم تحديث بيانات المدرسة (${editingTenant.slug}) وحفظها في قاعدة البيانات.`
          : `Updated tenant "${editingTenant.slug}" successfully.`,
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
    setUserError(null);
    setUserForm({
      email: "",
      full_name_en: "",
      full_name_ar: "",
      phone: "",
      platform_role: "PLATFORM_SUPER_ADMIN",
      password: "",
      is_active: true,
    });
    setShowUserModal(true);
  }

  function openEditUserModal(u: PlatformUserRow) {
    setEditingUser(u);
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

  async function handleSaveUser() {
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
        };
        if (userForm.password.trim()) {
          body.new_password = userForm.password;
        }
        await clientApiFetch(`/api/v1/super-admin/users/${encodeURIComponent(editingUser.id)}`, {
          method: "PATCH",
          locale,
          body: JSON.stringify(body),
        });
        setOpsBanner(isAr ? "تم تحديث حساب مشرف المنصة." : "Platform admin account updated.");
      } else {
        await clientApiFetch("/api/v1/super-admin/users", {
          method: "POST",
          locale,
          body: JSON.stringify({
            email: userForm.email.trim().toLowerCase(),
            full_name_en: userForm.full_name_en.trim(),
            full_name_ar: userForm.full_name_ar.trim() || userForm.full_name_en.trim(),
            phone: userForm.phone.trim() || null,
            platform_role: userForm.platform_role,
            password: userForm.password,
          }),
        });
        setOpsBanner(isAr ? "تم إنشاء مشرف المنصة وحفظه." : "Platform admin user created.");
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
      window.open(res.handoff_url, "_blank", "noopener,noreferrer");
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
      await refreshTenants();
      setShowProvisionModal(false);
      setOpsBanner(isAr ? "تم إنشاء المدرسة بنجاح." : "School tenant registered.");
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
              ["health_backups", "System Health & Backups", "صحة النظام والنسخ الاحتياطي"],
              ["audit_logs", "Audit Logs", "سجل التدقيق"],
            ] as const
          ).map(([id, en, ar]) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveSection(id)}
              className={`rounded-lg px-4 py-2 text-xs font-bold ${
                activeSection === id
                  ? "bg-slate-900 text-white dark:bg-indigo-600"
                  : "text-slate-600 hover:bg-slate-100 dark:text-slate-300"
              }`}
            >
              {isAr ? ar : en}
            </button>
          ))}
        </div>

        {opsBanner && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
            {opsBanner}
          </div>
        )}
        {opsError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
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
                            className={`rounded-full px-2.5 py-0.5 font-bold ${
                              u.is_active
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
                              onClick={() => openEditUserModal(u)}
                              className="rounded-lg border border-slate-200 px-2.5 py-1 font-semibold text-slate-700 hover:bg-slate-100"
                            >
                              {isAr ? "تعديل" : "Edit"}
                            </button>
                            {u.is_active && (
                              <button
                                type="button"
                                onClick={() => setDeactivatingUser(u)}
                                className="rounded-lg border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50"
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

                <div className="rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <h2 className="text-sm font-bold">{isAr ? "النسخ الاحتياطي الشامل للمنصة (GFS)" : "Platform GFS System Backups"}</h2>
                    <div className="flex gap-2">
                      <NextActionButton
                        onAction={async () => {
                          setOpsBanner(null);
                          setOpsError(null);
                          try {
                            await clientApiFetch("/api/v1/super-admin/backups/trigger-system", { method: "POST", locale });
                            setOpsBanner(isAr ? "تم جدولة نسخة احتياطية شاملة للنظام." : "Full system backup scheduled.");
                          } catch (err: unknown) {
                            setOpsError(err instanceof Error ? err.message : "Failed to trigger backup.");
                          }
                        }}
                      >
                        {isAr ? "تشغيل نسخة احتياطية الآن" : "Trigger System Backup"}
                      </NextActionButton>
                      <NextActionButton
                        variant="secondary"
                        onAction={async () => {
                          setOpsBanner(null);
                          setOpsError(null);
                          try {
                            await clientApiFetch("/api/v1/super-admin/backups/cleanup-now", { method: "POST", locale });
                            setOpsBanner(isAr ? "تم تنظيف النسخ المنتهية بنجاح." : "GFS retention cleanup completed.");
                          } catch (err: unknown) {
                            setOpsError(err instanceof Error ? err.message : "Cleanup failed.");
                          }
                        }}
                      >
                        {isAr ? "تنظيف GFS" : "Run Retention Cleanup"}
                      </NextActionButton>
                    </div>
                  </div>
                  <div className="mt-4 grid gap-4 md:grid-cols-3">
                    {(["daily", "weekly", "monthly"] as const).map((tier) => (
                      <div key={tier} className="rounded-lg border p-3 dark:border-white/10">
                        <div className="text-xs font-bold uppercase text-slate-500">{tier}</div>
                        {!backups?.[tier]?.length ? (
                          <div className="mt-2 text-xs text-slate-400">{isAr ? "لا توجد نسخ" : "No bundles"}</div>
                        ) : (
                          <ul className="mt-2 space-y-1 text-xs font-mono">
                            {backups[tier].map((b) => (
                              <li key={b.bundle_name}>
                                {b.bundle_name} ({b.size_mb} MB)
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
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

            {/* Institution Type & Sector Type Filter Chips */}
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3.5 text-xs dark:border-white/10 dark:bg-slate-900">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-bold text-slate-500">{isAr ? "القطاع:" : "Sector:"}</span>
                <button
                  type="button"
                  onClick={() => setTenantSectorFilter("")}
                  className={`rounded-full px-2.5 py-1 text-[11px] font-bold transition ${
                    tenantSectorFilter === ""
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
                    className={`rounded-full px-2.5 py-1 text-[11px] font-bold transition ${
                      tenantSectorFilter === sec.code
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
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-bold text-slate-500">{isAr ? "نوع المنشأة:" : "Institution:"}</span>
                <button
                  type="button"
                  onClick={() => setTenantTypeFilter("")}
                  className={`rounded-full px-2.5 py-1 text-[11px] font-bold transition ${
                    tenantTypeFilter === ""
                      ? "bg-slate-900 text-white dark:bg-indigo-600"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300"
                  }`}
                >
                  {isAr ? "الكل" : "All"}
                </button>
                {INSTITUTION_TYPE_CATALOG.map((it) => (
                  <button
                    key={it.code}
                    type="button"
                    onClick={() => setTenantTypeFilter(tenantTypeFilter === it.code ? "" : it.code)}
                    className={`rounded-full px-2.5 py-1 text-[11px] font-bold transition ${
                      tenantTypeFilter === it.code
                        ? "bg-indigo-600 text-white"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300"
                    }`}
                  >
                    {isAr ? it.label_ar : it.label_en}
                  </button>
                ))}
              </div>
            </div>

            <CrudToolbar
              isAr={isAr}
              title={isAr ? "سجل المؤسسات التعليمية" : "Registered School Tenants"}
              totalCount={filteredSchools.length}
              search={tenantSearch}
              onSearchChange={setTenantSearch}
              searchPlaceholderAr="بحث باسم المدرسة أو النطاق الفرعي..."
              searchPlaceholderEn="Search school name, slug, or domain..."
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
                  <button
                    type="button"
                    disabled={tenantBulkBusy}
                    onClick={() => void handleBulkTenantExport("XLSX", false)}
                    className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-bold text-emerald-800 hover:bg-emerald-100"
                  >
                    {isAr ? "📊 تصدير المؤسسات XLSX" : "📊 Export Tenants XLSX"}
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
                    titleAr="لا توجد مؤسسات مطابقة"
                    titleEn="No matching school tenants"
                    ctaLabelAr="إنشاء مؤسسة جديدة"
                    ctaLabelEn="Provision First School"
                    onAdd={() => setShowProvisionModal(true)}
                  />
                </div>
              ) : (
                <table className="w-full text-start text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600 dark:border-white/10 dark:bg-slate-800">
                    <tr>
                      <th className="w-10 px-3 py-3">
                        <input
                          type="checkbox"
                          aria-label="Select all tenants"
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
                    {filteredSchools.map((school) => (
                      <tr key={school.id} className={`hover:bg-slate-50 dark:hover:bg-slate-800/40 ${tenantSel.isSelected(school.id) ? "bg-blue-50/50 dark:bg-blue-950/20" : ""}`}>
                        <td className="px-3 py-3.5">
                          <input
                            type="checkbox"
                            checked={tenantSel.isSelected(school.id)}
                            onChange={() => tenantSel.toggleOne(school.id)}
                          />
                        </td>
                        <td className="px-5 py-3.5">
                          <div className="font-semibold">{isAr ? school.name_ar : school.name_en}</div>
                          <div className="text-xs text-slate-500">{isAr ? school.name_en : school.name_ar}</div>
                        </td>
                        <td className="px-5 py-3.5 font-mono text-xs">
                          <a href={`https://${school.slug}.${baseDomain}`} target="_blank" rel="noreferrer" className="text-indigo-700 hover:underline">
                            {school.slug}.{baseDomain}
                          </a>
                          {school.custom_domain && (
                            <div className="font-semibold text-blue-800">{school.custom_domain}</div>
                          )}
                          <div className="mt-1 flex flex-wrap gap-2 font-sans">
                            <button type="button" onClick={() => handleImpersonate(school)} className="text-[11px] font-semibold text-emerald-700 hover:underline">
                              {isAr ? "فتح لوحة المدرسة ↗" : "Impersonate / Open ↗"}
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
                              className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                                school.institution_sector === "PUBLIC"
                                  ? "bg-teal-100 text-teal-800"
                                  : school.institution_sector === "NON_PROFIT"
                                    ? "bg-amber-100 text-amber-800"
                                    : "bg-indigo-100 text-indigo-800"
                              }`}
                            >
                              {school.institution_sector}
                            </span>
                            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                              {getInstitutionTerms(school.institution_type, locale).entityTypeLabel}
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
                                  messageEn: "Updating tenant status...",
                                  messageAr: "جاري تحديث حالة المدرسة...",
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
                    ))}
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
        busy={submitting}
        error={errorMsg}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <input required dir="ltr" value={form.slug} onChange={(e) => setForm({ ...form, slug: e.target.value })} placeholder="institution-slug" className="rounded-lg border px-3 py-2 font-mono" />
          <input dir="ltr" value={form.custom_domain} onChange={(e) => setForm({ ...form, custom_domain: e.target.value })} placeholder="erp.institution.edu.ye (optional)" className="rounded-lg border px-3 py-2 font-mono" />
          <input required value={form.name_en} onChange={(e) => setForm({ ...form, name_en: e.target.value })} placeholder="Institution Name (EN)" className="rounded-lg border px-3 py-2" />
          <input required dir="rtl" value={form.name_ar} onChange={(e) => setForm({ ...form, name_ar: e.target.value })} placeholder="اسم المنشأة التعليمية (عربي)" className="rounded-lg border px-3 py-2" />
          <select value={form.institution_sector} onChange={(e) => setForm({ ...form, institution_sector: e.target.value })} className="rounded-lg border px-3 py-2">
            <option value="PRIVATE">PRIVATE</option>
            <option value="PUBLIC">PUBLIC</option>
            <option value="NON_PROFIT">NON_PROFIT</option>
          </select>
          <select value={form.institution_type} onChange={(e) => setForm({ ...form, institution_type: e.target.value })} className="rounded-lg border px-3 py-2">
            {INSTITUTION_TYPE_CATALOG.map((it) => (
              <option key={it.code} value={it.code}>
                {isAr ? it.label_ar : it.label_en}
              </option>
            ))}
          </select>
          <input value={form.currency_code} onChange={(e) => setForm({ ...form, currency_code: e.target.value.toUpperCase() })} placeholder="USD" maxLength={3} className="rounded-lg border px-3 py-2 font-mono" />
          <input type="number" value={form.storage_quota_mb} onChange={(e) => setForm({ ...form, storage_quota_mb: Number(e.target.value) || 5120 })} className="rounded-lg border px-3 py-2" />
        </div>
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={form.hide_platform_branding} onChange={(e) => setForm({ ...form, hide_platform_branding: e.target.checked })} />
          <span>{isAr ? "تفعيل الهوية البيضاء الكاملة" : "Enable Full White-Label"}</span>
        </label>
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={useExternalDb} onChange={(e) => setUseExternalDb(e.target.checked)} />
          <span>{isAr ? "استخدام خادم PostgreSQL خارجي مخصص" : "Connect External Dedicated PostgreSQL Server"}</span>
        </label>
        {useExternalDb && (
          <div className="grid gap-2 rounded-lg border p-3 text-xs sm:grid-cols-2">
            <input required value={form.ext_db_host} onChange={(e) => setForm({ ...form, ext_db_host: e.target.value })} placeholder="db host" className="rounded border px-2 py-1.5" />
            <input type="number" value={form.ext_db_port} onChange={(e) => setForm({ ...form, ext_db_port: Number(e.target.value) || 5432 })} className="rounded border px-2 py-1.5" />
            <input required value={form.ext_db_name} onChange={(e) => setForm({ ...form, ext_db_name: e.target.value })} placeholder="db name" className="rounded border px-2 py-1.5" />
            <input required value={form.ext_db_user} onChange={(e) => setForm({ ...form, ext_db_user: e.target.value })} placeholder="db user" className="rounded border px-2 py-1.5" />
            <input required type="password" value={form.ext_db_password} onChange={(e) => setForm({ ...form, ext_db_password: e.target.value })} placeholder="db password" className="rounded border px-2 py-1.5" />
            <select value={form.ext_db_ssl_mode} onChange={(e) => setForm({ ...form, ext_db_ssl_mode: e.target.value })} className="rounded border px-2 py-1.5">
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
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الاسم بالإنجليزية" : "Name (EN)"}</span>
            <input required value={editTenantForm.name_en} onChange={(e) => setEditTenantForm({ ...editTenantForm, name_en: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الاسم بالعربية" : "Name (AR)"}</span>
            <input required dir="rtl" value={editTenantForm.name_ar} onChange={(e) => setEditTenantForm({ ...editTenantForm, name_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "النطاق المخصص" : "Custom Domain"}</span>
            <input dir="ltr" value={editTenantForm.custom_domain} onChange={(e) => setEditTenantForm({ ...editTenantForm, custom_domain: e.target.value })} placeholder="erp.school.edu.ye" className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "العملة" : "Currency"}</span>
            <input value={editTenantForm.currency_code} onChange={(e) => setEditTenantForm({ ...editTenantForm, currency_code: e.target.value.toUpperCase() })} maxLength={3} className="w-full rounded-lg border px-3 py-2 font-mono" />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "القطاع" : "Sector"}</span>
            <select value={editTenantForm.institution_sector} onChange={(e) => setEditTenantForm({ ...editTenantForm, institution_sector: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              <option value="PRIVATE">PRIVATE</option>
              <option value="PUBLIC">PUBLIC</option>
              <option value="NON_PROFIT">NON_PROFIT</option>
            </select>
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "نوع المنشأة التعليمية" : "Institution Type"}</span>
            <select value={editTenantForm.institution_type} onChange={(e) => setEditTenantForm({ ...editTenantForm, institution_type: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              {INSTITUTION_TYPE_CATALOG.map((it) => (
                <option key={it.code} value={it.code}>
                  {isAr ? it.label_ar : it.label_en}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1 sm:col-span-2">
            <span className="font-semibold text-slate-600">{isAr ? "حد التخزين (MB)" : "Storage Quota (MB)"}</span>
            <input type="number" min={256} value={editTenantForm.storage_quota_mb} onChange={(e) => setEditTenantForm({ ...editTenantForm, storage_quota_mb: Number(e.target.value) || 5120 })} className="w-full rounded-lg border px-3 py-2" />
          </label>
        </div>
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={editTenantForm.hide_platform_branding} onChange={(e) => setEditTenantForm({ ...editTenantForm, hide_platform_branding: e.target.checked })} />
          <span>{isAr ? "إخفاء شعار المنصة (White-Label)" : "Hide Platform Branding (White-Label)"}</span>
        </label>
      </CrudModal>

      {/* Archive Tenant Confirm Modal */}
      {/* Tenant Policy Inspector & Module Override Drawer */}
      {policyDrawerTenant && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-xs">
          <div className="flex h-full w-full max-w-xl flex-col bg-white shadow-2xl dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4 dark:border-white/10">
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
              <button
                type="button"
                onClick={() => setPolicyDrawerTenant(null)}
                className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-bold hover:bg-slate-100 dark:border-white/10 dark:hover:bg-slate-800"
              >
                ✕
              </button>
            </div>

            <div className="flex-1 space-y-5 overflow-y-auto p-6 text-xs">
              {policyDrawerErr && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 font-semibold text-rose-800">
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
                    <label className="space-y-1">
                      <span className="font-bold text-slate-600">{isAr ? "نوع المنشأة" : "Institution Type"}</span>
                      <select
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
                    <label className="space-y-1">
                      <span className="font-bold text-slate-600">{isAr ? "القطاع" : "Sector Type"}</span>
                      <select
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
                    <label className="space-y-1">
                      <span className="font-bold text-slate-600">{isAr ? "المعيار المحاسبي" : "Accounting Mode"}</span>
                      <select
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
                    <label className="space-y-1">
                      <span className="font-bold text-slate-600">{isAr ? "إنفاذ الميزانية" : "Budget Enforcement"}</span>
                      <select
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
                            className={`flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-start transition ${
                              isOn
                                ? "border-emerald-300 bg-emerald-50/70 dark:border-emerald-500/40 dark:bg-emerald-500/10"
                                : "border-slate-200 bg-white dark:border-white/10 dark:bg-slate-950"
                            }`}
                          >
                            <span className="font-semibold text-slate-800 dark:text-slate-200">
                              {isAr ? mod.label_ar : mod.label_en}
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-extrabold ${
                                isOn ? "bg-emerald-600 text-white" : "bg-slate-200 text-slate-600"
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

      {/* Platform User Create / Edit Modal */}
      <CrudModal
        open={showUserModal}
        isAr={isAr}
        title={
          editingUser
            ? isAr
              ? "تعديل مشرف المنصة"
              : "Edit Platform Admin"
            : isAr
              ? "إضافة مشرف منصة جديد"
              : "Add Platform Admin"
        }
        onClose={() => setShowUserModal(false)}
        onSubmit={handleSaveUser}
        submitLabelAr={editingUser ? "حفظ التعديلات" : "إنشاء الحساب"}
        submitLabelEn={editingUser ? "Save Changes" : "Create Admin"}
        busy={userBusy}
        error={userError}
      >
        <div className="grid gap-3 text-xs sm:grid-cols-2">
          <label className="space-y-1 sm:col-span-2">
            <span className="font-semibold text-slate-600">{isAr ? "البريد الإلكتروني" : "Email"}</span>
            <input
              required
              type="email"
              dir="ltr"
              disabled={Boolean(editingUser)}
              value={userForm.email}
              onChange={(e) => setUserForm({ ...userForm, email: e.target.value })}
              placeholder="admin@edu-ye.online"
              className="w-full rounded-lg border px-3 py-2 font-mono disabled:bg-slate-100"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الاسم بالإنجليزية" : "Full Name (EN)"}</span>
            <input required value={userForm.full_name_en} onChange={(e) => setUserForm({ ...userForm, full_name_en: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الاسم بالعربية" : "Full Name (AR)"}</span>
            <input required dir="rtl" value={userForm.full_name_ar} onChange={(e) => setUserForm({ ...userForm, full_name_ar: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "رقم الهاتف" : "Phone"}</span>
            <input dir="ltr" value={userForm.phone} onChange={(e) => setUserForm({ ...userForm, phone: e.target.value })} className="w-full rounded-lg border px-3 py-2" />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600">{isAr ? "الدور" : "Platform Role"}</span>
            <select value={userForm.platform_role} onChange={(e) => setUserForm({ ...userForm, platform_role: e.target.value })} className="w-full rounded-lg border px-3 py-2">
              <option value="PLATFORM_SUPER_ADMIN">PLATFORM_SUPER_ADMIN</option>
              <option value="SUPPORT_ENGINEER">SUPPORT_ENGINEER</option>
              <option value="BILLING_ADMIN">BILLING_ADMIN</option>
              <option value="MINISTRY_AUDITOR">MINISTRY_AUDITOR</option>
            </select>
          </label>
          <label className="space-y-1 sm:col-span-2">
            <span className="font-semibold text-slate-600">
              {editingUser
                ? isAr
                  ? "كلمة مرور جديدة (اختياري)"
                  : "New Password (optional)"
                : isAr
                  ? "كلمة المرور (10+ أحرف مع رمز ورقم)"
                  : "Password (10+ chars, upper/lower/digit/symbol)"}
            </span>
            <input
              type="password"
              required={!editingUser}
              value={userForm.password}
              onChange={(e) => setUserForm({ ...userForm, password: e.target.value })}
              className="w-full rounded-lg border px-3 py-2"
            />
          </label>
        </div>
        {editingUser && (
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={userForm.is_active} onChange={(e) => setUserForm({ ...userForm, is_active: e.target.checked })} />
            <span>{isAr ? "الحساب نشط" : "Account Active"}</span>
          </label>
        )}
      </CrudModal>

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
