"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { NextPersistentTopbar } from "@/components/shared/PhaseE2ToolbarAndModals";
import {
  NextActionButton,
  NextPlatformBrandingPanel,
  useNextThemeEngine,
} from "@/components/shared/PhaseE73ThemeAndPrimitives";
import PhaseE91LandingMotionStudio from "@/components/shared/PhaseE91LandingMotionStudio";
import SuperAdminCommercialConsole from "./SuperAdminCommercialConsole";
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
  institution_type: "K12" | "COLLEGE" | "MULTI_CAMPUS";
  institution_sector: "PRIVATE" | "PUBLIC";
  db_host: string;
  db_name: string;
  status: "PROVISIONING" | "ACTIVE" | "SUSPENDED" | "ARCHIVED";
  hide_platform_branding: boolean;
  storage_quota_mb: number;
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
  const [showProvisionModal, setShowProvisionModal] = useState(false);
  const [useExternalDb, setUseExternalDb] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [opsBanner, setOpsBanner] = useState<string | null>(null);
  const [opsError, setOpsError] = useState<string | null>(null);
  const [activeSection, setActiveSection] = useState<
    "fleet" | "billing_plans" | "branding_cms" | "health_backups" | "audit_logs"
  >("fleet");

  const [health, setHealth] = useState<SystemHealthData | null>(null);
  const [backups, setBackups] = useState<Record<string, Array<{ bundle_name: string; size_mb: number; created_at_utc?: string }>> | null>(null);
  const [auditLogs, setAuditLogs] = useState<AuditLogRow[]>([]);
  const [loadingSubTab, setLoadingSubTab] = useState(false);

  const [form, setForm] = useState({
    slug: "",
    custom_domain: "",
    name_en: "",
    name_ar: "",
    institution_type: "K12",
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

  useEffect(() => {
    if (activeSection === "health_backups") {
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
  }, [activeSection, locale]);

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

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <NextPersistentTopbar
        titleAr="سحابة التعليم المدرسي — لوحة Super Admin"
        titleEn="School Education Cloud — Super Admin"
        subtitleAr="إدارة قواعد بيانات المدارس المعزولة، الفوترة، الهوية، الصحة، وسجل التدقيق"
        subtitleEn="Isolated PostgreSQL DBs, SaaS Billing, Platform CMS, System Health & Audit Logs"
        hideTenantSelectors
        rightSlot={
          <button
            type="button"
            onClick={() => setShowProvisionModal(true)}
            style={{ backgroundColor: "var(--brand-primary)" }}
            className="rounded-lg px-4 py-1.5 text-xs font-semibold text-white hover:opacity-90"
          >
            {isAr ? "+ إنشاء مؤسسة جديدة" : "+ Provision New School"}
          </button>
        }
      />

      <div className="mx-auto max-w-7xl space-y-6 p-6 sm:p-8">
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900/70">
          {(
            [
              ["fleet", "Tenants & Fleet", "المدارس والأسطول"],
              ["billing_plans", "Billing, Plans & Gateways", "الفوترة والباقات وبوابات الدفع"],
              ["branding_cms", "Platform Branding & CMS", "هوية المنصة والموقع"],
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
                      <div className="mt-1 text-lg font-bold">{health.tenants.active_subscriptions} / {health.tenants.total}</div>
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
            <div className="grid gap-4 sm:grid-cols-4">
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
                <div className="text-xs font-medium text-slate-500">{isAr ? "المدارس الحكومية" : "Public / Gov Schools"}</div>
                <div className="mt-1 text-3xl font-bold text-teal-700 tabular-nums">
                  {schools.filter((s) => s.institution_sector === "PUBLIC").length}
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
                <div className="text-xs font-medium text-slate-500">{isAr ? "قواعد بيانات خارجية" : "External DB Hosts"}</div>
                <div className="mt-1 text-3xl font-bold text-amber-700 tabular-nums">
                  {schools.filter((s) => s.db_host !== "pgbouncer" && s.db_host !== "postgres" && s.db_host !== "127.0.0.1").length}
                </div>
              </div>
            </div>

            <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
              {schools.length === 0 ? (
                <div className="p-10 text-center text-sm text-slate-500">
                  {isAr ? "لا توجد مؤسسات مسجلة بعد. اضغط على (+ إنشاء مؤسسة جديدة)." : "No school tenants registered yet."}
                </div>
              ) : (
                <table className="w-full text-start text-sm">
                  <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600 dark:border-white/10 dark:bg-slate-800">
                    <tr>
                      <th className="px-5 py-3">{isAr ? "المؤسسة" : "Institution"}</th>
                      <th className="px-5 py-3">{isAr ? "النطاق" : "Domain / Subdomain"}</th>
                      <th className="px-5 py-3">{isAr ? "القطاع والنوع" : "Sector & Type"}</th>
                      <th className="px-5 py-3">{isAr ? "قاعدة البيانات المعزولة" : "Isolated PostgreSQL DB"}</th>
                      <th className="px-5 py-3">{isAr ? "الحالة" : "Status"}</th>
                      <th className="px-5 py-3">{isAr ? "إجراء" : "Actions"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                    {schools.map((school) => (
                      <tr key={school.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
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
                          <span className="font-semibold">{school.institution_sector}</span>
                          <span className="mx-1.5 text-slate-400">·</span>
                          <span className="text-slate-600">{school.institution_type}</span>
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

      {/* Provision New School Modal */}
      {showProvisionModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-xl border border-slate-200 bg-white p-6 shadow-xl dark:border-white/10 dark:bg-slate-900">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold">{isAr ? "تسجيل مؤسسة تعليمية جديدة" : "Provision New School Tenant"}</h2>
              <button type="button" onClick={() => setShowProvisionModal(false)} className="text-xs font-bold text-slate-500">
                ✕
              </button>
            </div>
            {errorMsg && (
              <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-2.5 text-xs text-rose-700">
                {errorMsg}
              </div>
            )}
            <form onSubmit={handleProvision} className="mt-4 space-y-3 text-xs">
              <div className="grid gap-3 sm:grid-cols-2">
                <input required dir="ltr" value={form.slug} onChange={(e) => setForm({ ...form, slug: e.target.value })} placeholder="school-slug" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
                <input dir="ltr" value={form.custom_domain} onChange={(e) => setForm({ ...form, custom_domain: e.target.value })} placeholder="erp.school.edu.ye (optional)" className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
                <input required value={form.name_en} onChange={(e) => setForm({ ...form, name_en: e.target.value })} placeholder="School Name (EN)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                <input required dir="rtl" value={form.name_ar} onChange={(e) => setForm({ ...form, name_ar: e.target.value })} placeholder="اسم المدرسة (عربي)" className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
                <select value={form.institution_sector} onChange={(e) => setForm({ ...form, institution_sector: e.target.value })} className="rounded-lg border px-3 py-2 dark:bg-slate-950">
                  <option value="PRIVATE">PRIVATE</option>
                  <option value="PUBLIC">PUBLIC</option>
                </select>
                <select value={form.institution_type} onChange={(e) => setForm({ ...form, institution_type: e.target.value })} className="rounded-lg border px-3 py-2 dark:bg-slate-950">
                  <option value="K12">K12</option>
                  <option value="MULTI_CAMPUS">MULTI_CAMPUS</option>
                  <option value="COLLEGE">COLLEGE</option>
                </select>
                <input value={form.currency_code} onChange={(e) => setForm({ ...form, currency_code: e.target.value.toUpperCase() })} placeholder="USD" maxLength={3} className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950" />
                <input type="number" value={form.storage_quota_mb} onChange={(e) => setForm({ ...form, storage_quota_mb: Number(e.target.value) || 5120 })} className="rounded-lg border px-3 py-2 dark:bg-slate-950" />
              </div>

              <label className="flex items-center gap-2">
                <input type="checkbox" checked={form.hide_platform_branding} onChange={(e) => setForm({ ...form, hide_platform_branding: e.target.checked })} />
                <span>{isAr ? "تفعيل الهوية البيضاء الكاملة" : "Enable Full White-Label"}</span>
              </label>

              <label className="flex items-center gap-2">
                <input type="checkbox" checked={useExternalDb} onChange={(e) => setUseExternalDb(e.target.checked)} />
                <span>{isAr ? "استخدام خادم PostgreSQL خارجي مخصص" : "Connect External Dedicated PostgreSQL Server"}</span>
              </label>

              {useExternalDb && (
                <div className="grid gap-2 rounded-lg border p-3 sm:grid-cols-2 dark:border-white/10">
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

              <div className="flex justify-end gap-2 pt-3">
                <button type="button" onClick={() => setShowProvisionModal(false)} className="rounded-lg border px-4 py-2 font-semibold">
                  {isAr ? "إلغاء" : "Cancel"}
                </button>
                <button type="submit" disabled={submitting} className="rounded-lg bg-indigo-600 px-4 py-2 font-semibold text-white disabled:opacity-60">
                  {submitting ? (isAr ? "جارٍ الإنشاء..." : "Provisioning...") : isAr ? "إنشاء المؤسسة" : "Create Tenant"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
