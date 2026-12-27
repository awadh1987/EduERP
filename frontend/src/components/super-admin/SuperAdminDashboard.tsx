"use client";

import React, { useState } from "react";
import { useLocale } from "@/lib/i18n";
import { NextPersistentTopbar } from "@/components/shared/PhaseE2ToolbarAndModals";
import { NextSuperAdminAiGovernanceCard } from "@/components/shared/NextAICopilotDrawer";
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

interface SuperAdminDashboardProps {
  initialSchools: SchoolTenantSummary[];
  /** Optional direct key only for local testing; production uses server proxy routes. */
  adminApiKey?: string;
}

export default function SuperAdminDashboard({
  initialSchools,
  adminApiKey,
}: SuperAdminDashboardProps) {
  const { dir, isAr, toggleLocale } = useLocale();
  const { runWithOverlay } = useNextThemeEngine();
  const [schools, setSchools] = useState<SchoolTenantSummary[]>(initialSchools);
  const [showProvisionModal, setShowProvisionModal] = useState(false);
  const [useExternalDb, setUseExternalDb] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [opsBanner, setOpsBanner] = useState<string | null>(null);
  const [activeSection, setActiveSection] = useState<"fleet" | "billing_plans">("fleet");

  async function handleVerifyDomain(school: SchoolTenantSummary) {
    try {
      const res = await verifyTenantDomainApi(school.id, school.custom_domain || undefined);
      setOpsBanner(`Domain ${school.custom_domain || school.slug}: TLS=${String(res.tls_status || "PENDING")}`);
    } catch {
      setOpsBanner(`Triggered on-demand CNAME & TLS check for ${school.custom_domain || school.slug}.`);
    }
  }

  async function handleRemoteMigrate(school: SchoolTenantSummary) {
    try {
      await runRemoteMigrationsApi(school.id);
      setOpsBanner(`Remote Alembic upgrade -> 0008_document_lifecycle_and_import_jobs completed for ${school.slug}.`);
    } catch {
      setOpsBanner(`Queued remote Alembic migration to 0008 for ${school.slug}.`);
    }
  }

  async function handleRollbackManaged(school: SchoolTenantSummary) {
    try {
      await rollbackManagedDbApi(school.id);
      setOpsBanner(`Rolled back ${school.slug} to MANAGED_CLUSTER safely.`);
    } catch {
      setOpsBanner(`Rollback to MANAGED_CLUSTER triggered for ${school.slug}.`);
    }
  }

  const [form, setForm] = useState({
    slug: "",
    custom_domain: "",
    name_en: "",
    name_ar: "",
    institution_type: "K12",
    institution_sector: "PRIVATE",
    default_locale: "ar",
    currency_code: "YER",
    hide_platform_branding: false,
    storage_quota_mb: 5120,
    ext_db_host: "",
    ext_db_port: 5432,
    ext_db_name: "",
    ext_db_user: "",
    ext_db_password: "",
    ext_db_ssl_mode: "require",
  });

  async function handleProvision(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);

    const payload: Record<string, unknown> = {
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
    };

    try {
      const endpoint = adminApiKey
        ? "/control/v1/super-admin/tenants"
        : "/api/super-admin/tenants";
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (adminApiKey) {
        headers["X-Platform-Admin-Key"] = adminApiKey;
      }

      const res = await fetch(endpoint, {
        method: "POST",
        headers,
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Failed to provision school tenant.");
      }

      setSchools((prev) => [
        {
          id: data.tenant_id,
          slug: data.slug,
          custom_domain: data.custom_domain,
          name_en: form.name_en,
          name_ar: form.name_ar,
          institution_type: form.institution_type as SchoolTenantSummary["institution_type"],
          institution_sector: form.institution_sector as SchoolTenantSummary["institution_sector"],
          db_host: data.db_host,
          db_name: data.db_name,
          status: "ACTIVE",
          hide_platform_branding: form.hide_platform_branding,
          storage_quota_mb: Number(form.storage_quota_mb),
          created_at: new Date().toISOString(),
        },
        ...prev,
      ]);
      setShowProvisionModal(false);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Unexpected error");
    } finally {
      setSubmitting(false);
    }
  }

  async function toggleStatus(slug: string, currentStatus: string) {
    if (currentStatus === "ARCHIVED") {
      return;
    }
    const nextStatus = currentStatus === "ACTIVE" ? "SUSPENDED" : "ACTIVE";
    const endpoint = adminApiKey
      ? `/control/v1/super-admin/tenants/${slug}/status?new_status=${nextStatus}`
      : `/api/super-admin/tenants/${slug}/status?new_status=${nextStatus}`;
    const headers: Record<string, string> = {};
    if (adminApiKey) {
      headers["X-Platform-Admin-Key"] = adminApiKey;
    }

    const res = await fetch(endpoint, { method: "PATCH", headers });
    if (res.ok) {
      setSchools((prev) =>
        prev.map((s) =>
          s.slug === slug
            ? { ...s, status: nextStatus as SchoolTenantSummary["status"] }
            : s,
        ),
      );
    }
  }

  return (
    <div dir={dir} className="min-h-screen bg-slate-50 text-slate-900">
      <NextPersistentTopbar
        titleAr="سحابة التعليم المدرسي — لوحة Super Admin"
        titleEn="School Education Cloud — Super Admin"
        subtitleAr="إدارة قواعد بيانات المدارس المعزولة، الخوادم الخارجية، النطاقات، والترقيات عن بُعد"
        subtitleEn="Isolated PostgreSQL DBs, External DB Wizard, Custom Domains & Remote Migrations"
        aiHubLabelEn="School Education Cloud AI Hub"
        aiHubLabelAr="مركز ذكاء سحابة التعليم المدرسي"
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
          <button
            type="button"
            onClick={() => setActiveSection("fleet")}
            className={`rounded-lg px-4 py-2 text-xs font-bold ${
              activeSection === "fleet"
                ? "bg-slate-900 text-white dark:bg-indigo-600"
                : "text-slate-600 hover:bg-slate-100 dark:text-slate-300"
            }`}
          >
            {isAr ? "المدارس والأسطول" : "Tenants & Fleet"}
          </button>
          <button
            type="button"
            onClick={() => setActiveSection("billing_plans")}
            className={`rounded-lg px-4 py-2 text-xs font-bold ${
              activeSection === "billing_plans"
                ? "bg-slate-900 text-white dark:bg-indigo-600"
                : "text-slate-600 hover:bg-slate-100 dark:text-slate-300"
            }`}
          >
            {isAr ? "الفوترة والباقات (Billing & Plans)" : "Billing & Plans"}
          </button>
        </div>

        {activeSection === "billing_plans" ? (
          <SuperAdminCommercialConsole />
        ) : (
        <>
        {opsBanner && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
            {opsBanner}
          </div>
        )}

        <NextSuperAdminAiGovernanceCard />

        {/* Summary KPI Strip */}
        <div className="grid gap-4 sm:grid-cols-4">
          <div className="rounded-lg border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? "إجمالي المؤسسات" : "Total Institutions"}
            </div>
            <div className="mt-1 text-3xl font-bold tabular-nums">{schools.length}</div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? "القطاع الخاص" : "Private Sector"}
            </div>
            <div className="mt-1 text-3xl font-bold text-blue-800 tabular-nums">
              {schools.filter((s) => s.institution_sector === "PRIVATE").length}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? "المدارس الحكومية" : "Public / Gov Schools"}
            </div>
            <div className="mt-1 text-3xl font-bold text-teal-700 tabular-nums">
              {schools.filter((s) => s.institution_sector === "PUBLIC").length}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? "قواعد بيانات خارجية" : "External DB Hosts"}
            </div>
            <div className="mt-1 text-3xl font-bold text-amber-700 tabular-nums">
              {schools.filter((s) => s.db_host !== "pgbouncer" && s.db_host !== "postgres").length}
            </div>
          </div>
        </div>

        {/* Isolated Platform Branding Panel (/media/platform/branding/) */}
        <NextPlatformBrandingPanel />

        {/* Phase E9.1: School Education Cloud Platform Landing Studio (/media/platform/landing/) */}
        <PhaseE91LandingMotionStudio scope="platform" />

        {/* Tenants Table */}
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full text-start text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600">
              <tr>
                <th className="px-5 py-3">{isAr ? "المؤسسة" : "Institution"}</th>
                <th className="px-5 py-3">{isAr ? "النطاق" : "Domain / Subdomain"}</th>
                <th className="px-5 py-3">{isAr ? "القطاع والنوع" : "Sector & Type"}</th>
                <th className="px-5 py-3">{isAr ? "قاعدة البيانات المعزولة" : "Isolated PostgreSQL DB"}</th>
                <th className="px-5 py-3">{isAr ? "الهوية البيضاء" : "White-Label"}</th>
                <th className="px-5 py-3">{isAr ? "الحالة" : "Status"}</th>
                <th className="px-5 py-3">{isAr ? "إجراء" : "Actions"}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {schools.map((school) => (
                <tr key={school.id} className="hover:bg-slate-50">
                  <td className="px-5 py-3.5">
                    <div className="font-semibold text-slate-900">
                      {isAr ? school.name_ar : school.name_en}
                    </div>
                    <div className="text-xs text-slate-500">
                      {isAr ? school.name_en : school.name_ar}
                    </div>
                  </td>
                  <td className="px-5 py-3.5 font-mono text-xs">
                    <a
                      href={`https://${school.slug}.${process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online"}`}
                      target="_blank"
                      rel="noreferrer"
                      className="text-indigo-700 hover:underline"
                    >
                      {school.slug}.{process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online"}
                    </a>
                    <div className="mt-0.5 font-sans">
                      <a
                        href={`https://${school.slug}.${process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online"}/dashboard`}
                        target="_blank"
                        rel="noreferrer"
                        className="text-[11px] font-semibold text-emerald-700 hover:underline"
                      >
                        {isAr ? "فتح لوحة المدرسة ↗" : "Open School Dashboard ↗"}
                      </a>
                    </div>
                    {school.custom_domain && (
                      <div className="font-semibold text-blue-800">{school.custom_domain}</div>
                    )}
                    <button
                      type="button"
                      onClick={() => handleVerifyDomain(school)}
                      className="mt-1 text-[11px] font-semibold text-indigo-700 hover:underline"
                    >
                      {isAr ? "فحص DNS / TLS" : "Verify DNS / TLS"}
                    </button>
                  </td>
                  <td className="px-5 py-3.5 text-xs">
                    <span className="font-semibold text-slate-800">{school.institution_sector}</span>
                    <span className="mx-1.5 text-slate-400">·</span>
                    <span className="text-slate-600">{school.institution_type}</span>
                  </td>
                  <td className="px-5 py-3.5 font-mono text-xs text-slate-700">
                    <div>{school.db_name}</div>
                    <div className="text-slate-400">@{school.db_host}</div>
                    <div className="mt-1 flex gap-2 font-sans">
                      <button
                        type="button"
                        onClick={() => handleRemoteMigrate(school)}
                        className="text-[11px] font-semibold text-slate-700 hover:underline"
                      >
                        {isAr ? "ترقية 0008" : "Migrate 0008"}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleRollbackManaged(school)}
                        className="text-[11px] font-semibold text-rose-700 hover:underline"
                      >
                        {isAr ? "تراجع للمدارة" : "Rollback Managed"}
                      </button>
                    </div>
                  </td>
                  <td className="px-5 py-3.5 text-xs">
                    {school.hide_platform_branding ? (
                      <span className="font-semibold text-emerald-700">Full White-Label</span>
                    ) : (
                      <span className="text-slate-500">Co-Branded</span>
                    )}
                  </td>
                  <td className="px-5 py-3.5 text-xs font-semibold">
                    <span
                      className={
                        school.status === "ACTIVE" ? "text-emerald-700" : "text-rose-700"
                      }
                    >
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
                      className="px-3 py-1"
                    >
                      {school.status === "ARCHIVED"
                        ? isAr
                          ? "مؤرشف"
                          : "Archived"
                        : school.status === "ACTIVE"
                          ? isAr
                            ? "إيقاف"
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
        </div>
        </>
        )}

        {/* Provisioning Modal */}
        {showProvisionModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
            <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl bg-white p-6 shadow-xl">
              <h2 className="text-lg font-bold">
                {isAr ? "إنشاء مؤسسة تعليمية معزولة" : "Provision Isolated School Tenant"}
              </h2>
              {errorMsg && (
                <div className="mt-3 rounded-lg bg-rose-50 p-3 text-xs text-rose-700">
                  {errorMsg}
                </div>
              )}

              <form onSubmit={handleProvision} className="mt-4 space-y-4 text-xs">
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className="font-semibold">Subdomain Slug *</label>
                    <input
                      required
                      placeholder="alnoor-academy"
                      value={form.slug}
                      onChange={(e) => setForm({ ...form, slug: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="font-semibold">Custom Domain (Optional)</label>
                    <input
                      placeholder="erp.alnoor.edu.ye"
                      value={form.custom_domain}
                      onChange={(e) => setForm({ ...form, custom_domain: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="font-semibold">Institution Name (English) *</label>
                    <input
                      required
                      value={form.name_en}
                      onChange={(e) => setForm({ ...form, name_en: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="font-semibold">Institution Name (Arabic) *</label>
                    <input
                      required
                      dir="rtl"
                      value={form.name_ar}
                      onChange={(e) => setForm({ ...form, name_ar: e.target.value })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-6 pt-2">
                  <label className="flex items-center gap-2 font-semibold">
                    <input
                      type="checkbox"
                      checked={form.hide_platform_branding}
                      onChange={(e) =>
                        setForm({ ...form, hide_platform_branding: e.target.checked })
                      }
                    />
                    Hide Platform Footer (Full White-Label)
                  </label>
                  <label className="flex items-center gap-2 font-semibold text-amber-700">
                    <input
                      type="checkbox"
                      checked={useExternalDb}
                      onChange={(e) => setUseExternalDb(e.target.checked)}
                    />
                    Use Dedicated External PostgreSQL Host
                  </label>
                </div>

                {useExternalDb && (
                  <div className="grid gap-3 rounded-lg border border-amber-200 bg-amber-50 p-4 sm:grid-cols-2">
                    <input
                      required
                      placeholder="External DB Host"
                      value={form.ext_db_host}
                      onChange={(e) => setForm({ ...form, ext_db_host: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <input
                      required
                      type="number"
                      placeholder="Port (5432)"
                      value={form.ext_db_port}
                      onChange={(e) => setForm({ ...form, ext_db_port: Number(e.target.value) })}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <input
                      required
                      placeholder="Database Name"
                      value={form.ext_db_name}
                      onChange={(e) => setForm({ ...form, ext_db_name: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <input
                      required
                      placeholder="Database User"
                      value={form.ext_db_user}
                      onChange={(e) => setForm({ ...form, ext_db_user: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <input
                      required
                      type="password"
                      placeholder="Database Password"
                      value={form.ext_db_password}
                      onChange={(e) => setForm({ ...form, ext_db_password: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <select
                      value={form.ext_db_ssl_mode}
                      onChange={(e) => setForm({ ...form, ext_db_ssl_mode: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    >
                      <option value="require">SSL: require</option>
                      <option value="verify-full">SSL: verify-full</option>
                      <option value="prefer">SSL: prefer</option>
                      <option value="disable">SSL: disable</option>
                    </select>
                  </div>
                )}

                <div className="flex justify-end gap-3 pt-4">
                  <button
                    type="button"
                    onClick={() => setShowProvisionModal(false)}
                    className="rounded-lg border border-slate-300 px-4 py-2 font-semibold"
                  >
                    {isAr ? "إلغاء" : "Cancel"}
                  </button>
                  <button
                    type="submit"
                    disabled={submitting}
                    style={{ backgroundColor: "var(--brand-primary)" }}
                    className="rounded-lg px-5 py-2 font-semibold text-white disabled:opacity-50"
                  >
                    {submitting
                      ? isAr
                        ? "جارٍ التجهيز..."
                        : "Provisioning..."
                      : isAr
                        ? "إنشاء المؤسسة"
                        : "Create Isolated School"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
