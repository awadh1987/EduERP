"use client";

import React, { useState } from "react";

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
  status: "ACTIVE" | "SUSPENDED" | "PROVISIONING";
  hide_platform_branding: boolean;
  storage_quota_mb: number;
  created_at: string;
}

interface SuperAdminDashboardProps {
  initialSchools: SchoolTenantSummary[];
  adminApiKey: string;
}

export default function SuperAdminDashboard({
  initialSchools,
  adminApiKey,
}: SuperAdminDashboardProps) {
  const [schools, setSchools] = useState<SchoolTenantSummary[]>(initialSchools);
  const [showProvisionModal, setShowProvisionModal] = useState(false);
  const [useExternalDb, setUseExternalDb] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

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
      const res = await fetch("/control/v1/super-admin/tenants", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Platform-Admin-Key": adminApiKey,
        },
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
    const nextStatus = currentStatus === "ACTIVE" ? "SUSPENDED" : "ACTIVE";
    const res = await fetch(
      `/control/v1/super-admin/tenants/${slug}/status?new_status=${nextStatus}`,
      {
        method: "PATCH",
        headers: { "X-Platform-Admin-Key": adminApiKey },
      }
    );
    if (res.ok) {
      setSchools((prev) =>
        prev.map((s) =>
          s.slug === slug
            ? { ...s, status: nextStatus as SchoolTenantSummary["status"] }
            : s
        )
      );
    }
  }

  return (
    <div className="min-h-screen bg-slate-100 p-8 text-slate-900">
      <div className="mx-auto max-w-7xl">
        {/* Header */}
        <div className="mb-8 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-extrabold text-slate-900">
              Platform Super Admin Control Plane
            </h1>
            <p className="text-sm text-slate-600">
              Manage isolated school PostgreSQL databases, custom domains, white-label settings, and SaaS quotas.
            </p>
          </div>
          <button
            onClick={() => setShowProvisionModal(true)}
            className="rounded-xl bg-blue-900 px-5 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-blue-800"
          >
            + Provision New School / University
          </button>
        </div>

        {/* Summary KPI Cards */}
        <div className="mb-8 grid gap-4 sm:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-semibold uppercase text-slate-500">Total Institutions</div>
            <div className="mt-1 text-3xl font-extrabold">{schools.length}</div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-semibold uppercase text-slate-500">Private Sector</div>
            <div className="mt-1 text-3xl font-extrabold text-blue-700">
              {schools.filter((s) => s.institution_sector === "PRIVATE").length}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-semibold uppercase text-slate-500">Public / Gov Schools</div>
            <div className="mt-1 text-3xl font-extrabold text-teal-700">
              {schools.filter((s) => s.institution_sector === "PUBLIC").length}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-semibold uppercase text-slate-500">External DB Hosts</div>
            <div className="mt-1 text-3xl font-extrabold text-amber-600">
              {schools.filter((s) => s.db_host !== "pgbouncer" && s.db_host !== "postgres").length}
            </div>
          </div>
        </div>

        {/* Tenants Table */}
        <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs font-bold uppercase text-slate-600">
              <tr>
                <th className="px-5 py-3.5">Institution</th>
                <th className="px-5 py-3.5">Domain / Subdomain</th>
                <th className="px-5 py-3.5">Sector & Type</th>
                <th className="px-5 py-3.5">Isolated PostgreSQL DB</th>
                <th className="px-5 py-3.5">White-Label</th>
                <th className="px-5 py-3.5">Status</th>
                <th className="px-5 py-3.5">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {schools.map((school) => (
                <tr key={school.id} className="hover:bg-slate-50">
                  <td className="px-5 py-4">
                    <div className="font-bold text-slate-900">{school.name_en}</div>
                    <div className="text-xs text-slate-500">{school.name_ar}</div>
                  </td>
                  <td className="px-5 py-4 font-mono text-xs">
                    <div>{school.slug}.erpdomain.com</div>
                    {school.custom_domain && (
                      <div className="font-semibold text-blue-700">{school.custom_domain}</div>
                    )}
                  </td>
                  <td className="px-5 py-4">
                    <span
                      className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-bold ${
                        school.institution_sector === "PUBLIC"
                          ? "bg-teal-100 text-teal-800"
                          : "bg-blue-100 text-blue-800"
                      }`}
                    >
                      {school.institution_sector}
                    </span>
                    <span className="ml-1.5 text-xs text-slate-600">
                      {school.institution_type}
                    </span>
                  </td>
                  <td className="px-5 py-4 font-mono text-xs text-slate-700">
                    <div>{school.db_name}</div>
                    <div className="text-slate-400">@{school.db_host}</div>
                  </td>
                  <td className="px-5 py-4 text-xs">
                    {school.hide_platform_branding ? (
                      <span className="font-semibold text-emerald-700">Full White-Label</span>
                    ) : (
                      <span className="text-slate-500">Co-Branded</span>
                    )}
                  </td>
                  <td className="px-5 py-4">
                    <span
                      className={`rounded-full px-2.5 py-1 text-xs font-bold ${
                        school.status === "ACTIVE"
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-rose-100 text-rose-800"
                      }`}
                    >
                      {school.status}
                    </span>
                  </td>
                  <td className="px-5 py-4">
                    <button
                      onClick={() => toggleStatus(school.slug, school.status)}
                      className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold hover:bg-slate-100"
                    >
                      {school.status === "ACTIVE" ? "Suspend" : "Activate"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Provisioning Modal */}
        {showProvisionModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
            <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-6 shadow-xl">
              <h2 className="text-xl font-bold">Provision Isolated School Tenant</h2>
              {errorMsg && (
                <div className="mt-3 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">
                  {errorMsg}
                </div>
              )}

              <form onSubmit={handleProvision} className="mt-4 space-y-4 text-sm">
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
                  <div>
                    <label className="font-semibold">Sector</label>
                    <select
                      value={form.institution_sector}
                      onChange={(e) =>
                        setForm({ ...form, institution_sector: e.target.value })
                      }
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    >
                      <option value="PRIVATE">Private / Commercial</option>
                      <option value="PUBLIC">Public / Government</option>
                    </select>
                  </div>
                  <div>
                    <label className="font-semibold">Institution Type</label>
                    <select
                      value={form.institution_type}
                      onChange={(e) =>
                        setForm({ ...form, institution_type: e.target.value })
                      }
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    >
                      <option value="K12">K-12 School</option>
                      <option value="COLLEGE">College / University</option>
                      <option value="MULTI_CAMPUS">Multi-Campus Network</option>
                    </select>
                  </div>
                </div>

                <div className="flex items-center gap-6 pt-2">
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
                  <div className="grid gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 sm:grid-cols-2">
                    <input
                      required
                      placeholder="External DB Host (e.g. db.school.edu.ye)"
                      value={form.ext_db_host}
                      onChange={(e) => setForm({ ...form, ext_db_host: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <input
                      required
                      type="number"
                      placeholder="Port (5432)"
                      value={form.ext_db_port}
                      onChange={(e) =>
                        setForm({ ...form, ext_db_port: Number(e.target.value) })
                      }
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
                      onChange={(e) =>
                        setForm({ ...form, ext_db_password: e.target.value })
                      }
                      className="rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                    <select
                      value={form.ext_db_ssl_mode}
                      onChange={(e) =>
                        setForm({ ...form, ext_db_ssl_mode: e.target.value })
                      }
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
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={submitting}
                    className="rounded-lg bg-blue-900 px-5 py-2 font-bold text-white hover:bg-blue-800 disabled:opacity-50"
                  >
                    {submitting ? "Provisioning DB..." : "Create Isolated School"}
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
