import { useMemo, useState, type FormEvent } from 'react';
import { Check, Copy, X } from 'lucide-react';
import {
  buildTenantProvisionCommands,
  validateTenantForm,
  type TenantFormInput,
  type TenantRecord,
} from '../utils/schemaParser';

interface ControlPlaneTenantsViewProps {
  tenants: TenantRecord[];
  onAddTenant: (tenant: TenantRecord) => void;
  onToggleStatus: (id: string) => void;
  showModal: boolean;
  onCloseModal: () => void;
}

const DEFAULT_FORM: TenantFormInput = {
  slug: '',
  customDomain: '',
  nameEn: '',
  nameAr: '',
  institutionType: 'K12',
  institutionSector: 'PRIVATE',
  deploymentMode: 'CLOUD',
  useExternalDb: false,
  extDbHost: '',
  extDbPort: 5432,
  extDbName: '',
  extDbUser: '',
  extDbSslMode: 'require',
  hidePlatformBranding: false,
  storageQuotaMb: 5120,
  defaultLocale: 'ar',
  currencyCode: 'USD',
};

export function ControlPlaneTenantsView({
  tenants,
  onAddTenant,
  onToggleStatus,
  showModal,
  onCloseModal,
}: ControlPlaneTenantsViewProps) {
  const [sectorFilter, setSectorFilter] = useState<'ALL' | 'PRIVATE' | 'PUBLIC'>('ALL');
  const [selectedTenantId, setSelectedTenantId] = useState<string>(tenants[0]?.id ?? '');
  const [form, setForm] = useState<TenantFormInput>(DEFAULT_FORM);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [copiedCmd, setCopiedCmd] = useState<string | null>(null);

  const visibleTenants = useMemo(() => {
    if (sectorFilter === 'ALL') return tenants;
    return tenants.filter((t) => t.institutionSector === sectorFilter);
  }, [tenants, sectorFilter]);

  const selectedTenant = useMemo(() => {
    return (
      visibleTenants.find((t) => t.id === selectedTenantId) ??
      visibleTenants[0] ??
      tenants[0]
    );
  }, [visibleTenants, selectedTenantId, tenants]);

  const provisionCommands = useMemo(() => {
    return selectedTenant ? buildTenantProvisionCommands(selectedTenant) : null;
  }, [selectedTenant]);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const validationErrors = validateTenantForm(
      form,
      tenants.map((t) => t.slug),
    );
    setErrors(validationErrors);
    if (Object.keys(validationErrors).length > 0) return;

    const cleanSlug = form.slug.trim().toLowerCase();
    const newRecord: TenantRecord = {
      id: crypto.randomUUID(),
      slug: cleanSlug,
      customDomain: form.customDomain.trim().toLowerCase() || null,
      nameEn: form.nameEn.trim(),
      nameAr: form.nameAr.trim(),
      institutionType: form.institutionType,
      institutionSector: form.institutionSector,
      deploymentMode: form.deploymentMode,
      dbProvisioningMode: form.useExternalDb ? 'EXTERNAL_DEDICATED' : 'MANAGED_CLUSTER',
      dbHost: form.useExternalDb ? form.extDbHost.trim() : 'pgbouncer',
      dbPort: form.useExternalDb ? Number(form.extDbPort) : 6432,
      dbName: form.useExternalDb
        ? form.extDbName.trim()
        : `tenant_${cleanSlug.replace(/-/g, '_')}`,
      dbSslMode: form.useExternalDb ? form.extDbSslMode : 'prefer',
      status: 'ACTIVE',
      hidePlatformBranding: form.hidePlatformBranding,
      storageQuotaMb: Number(form.storageQuotaMb),
      defaultLocale: form.defaultLocale,
      currencyCode: form.currencyCode.trim().toUpperCase(),
      schemaVersion: '0001_init_tenant_schema',
    };

    onAddTenant(newRecord);
    setSelectedTenantId(newRecord.id);
    setForm(DEFAULT_FORM);
    setErrors({});
    onCloseModal();
  }

  async function copyText(key: string, value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedCmd(key);
      window.setTimeout(() => setCopiedCmd(null), 1800);
    } catch {
      setCopiedCmd(null);
    }
  }

  const externalCount = tenants.filter(
    (t) => t.dbProvisioningMode === 'EXTERNAL_DEDICATED',
  ).length;
  const publicCount = tenants.filter((t) => t.institutionSector === 'PUBLIC').length;
  const whiteLabelCount = tenants.filter((t) => t.hidePlatformBranding).length;

  return (
    <div className="space-y-6">
      {/* Control Plane KPI Strip */}
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-slate-200 bg-slate-200 lg:grid-cols-4">
        <div className="bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Registered Institutions</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-slate-900 tabular-nums">
            {tenants.length}
          </div>
        </div>
        <div className="bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Public / Ministry Schools</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-slate-900 tabular-nums">
            {publicCount}
          </div>
        </div>
        <div className="bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">External Dedicated DBs</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-slate-900 tabular-nums">
            {externalCount}
          </div>
        </div>
        <div className="bg-white px-5 py-4">
          <div className="text-xs font-medium text-slate-500">Full White-Label</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-slate-900 tabular-nums">
            {whiteLabelCount}
          </div>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Filter institutions by sector"
          className="inline-flex items-center gap-1 rounded-lg bg-slate-200/70 p-1"
        >
          {(['ALL', 'PRIVATE', 'PUBLIC'] as const).map((sec) => (
            <button
              key={sec}
              type="button"
              role="tab"
              aria-selected={sectorFilter === sec}
              onClick={() => setSectorFilter(sec)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap shrink-0 transition-colors ${
                sectorFilter === sec
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {sec === 'ALL' ? 'All Sectors' : sec === 'PRIVATE' ? 'Private' : 'Public / Gov'}
            </button>
          ))}
        </div>

        <span className="text-xs text-slate-500">
          Select any institution row to inspect its Alembic CLI and SQL commands.
        </span>
      </div>

      {/* Tenants Table */}
      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50/70 text-xs font-medium text-slate-500">
              <tr>
                <th className="px-5 py-3">Institution</th>
                <th className="px-4 py-3">Routing Domain</th>
                <th className="px-4 py-3">Isolated PostgreSQL DB</th>
                <th className="px-4 py-3 text-right">Quota (MB)</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-5 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {visibleTenants.map((tenant) => {
                const isSelected = selectedTenant?.id === tenant.id;
                return (
                  <tr
                    key={tenant.id}
                    className={isSelected ? 'bg-[#1E3A8A]/4' : 'hover:bg-slate-50/80'}
                  >
                    <td className="px-5 py-3.5">
                      <button
                        type="button"
                        onClick={() => setSelectedTenantId(tenant.id)}
                        className="text-left focus:outline-none"
                      >
                        <div className="font-medium text-slate-900">{tenant.nameEn}</div>
                        <div className="mt-0.5 text-xs text-slate-500">
                          {tenant.nameAr} · {tenant.institutionSector} · {tenant.institutionType}
                        </div>
                      </button>
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-700">
                      <div>{tenant.slug}.erpdomain.com</div>
                      {tenant.customDomain && (
                        <div className="text-[#1E3A8A]">{tenant.customDomain}</div>
                      )}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-xs text-slate-700">
                      <div>{tenant.dbName}</div>
                      <div className="text-slate-500">
                        {tenant.dbHost}:{tenant.dbPort} · ssl={tenant.dbSslMode}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-right font-mono text-xs text-slate-700 tabular-nums">
                      {tenant.storageQuotaMb.toLocaleString()}
                    </td>
                    <td className="px-4 py-3.5 text-xs font-medium">
                      <span
                        className={
                          tenant.status === 'ACTIVE' ? 'text-emerald-700' : 'text-red-700'
                        }
                      >
                        {tenant.status}
                      </span>
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <button
                        type="button"
                        onClick={() => onToggleStatus(tenant.id)}
                        className="rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap hover:bg-slate-50"
                      >
                        {tenant.status === 'ACTIVE'
                          ? `Suspend ${tenant.slug}`
                          : `Activate ${tenant.slug}`}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Selected Tenant Provisioning CLI & SQL Preview */}
      {selectedTenant && provisionCommands && (
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-3.5">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                Provisioning Commands for {selectedTenant.nameEn}
              </h3>
              <p className="mt-0.5 text-xs text-slate-500">
                {selectedTenant.dbProvisioningMode} · White-Label:{' '}
                {selectedTenant.hidePlatformBranding ? 'Hidden Platform Footer' : 'Co-Branded'} ·
                Schema: {selectedTenant.schemaVersion}
              </p>
            </div>
          </div>

          <div className="divide-y divide-slate-200">
            <div className="p-5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-slate-700">
                  1. Run Isolated Tenant Alembic Migration
                </span>
                <button
                  type="button"
                  onClick={() => copyText('alembic', provisionCommands.alembicUpgradeCmd)}
                  className="inline-flex items-center gap-1 text-xs font-medium text-[#1E3A8A] hover:underline"
                >
                  {copiedCmd === 'alembic' ? (
                    <>
                      <Check className="h-3.5 w-3.5" aria-hidden="true" />
                      Copied
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                      Copy CLI
                    </>
                  )}
                </button>
              </div>
              <pre className="mt-2 overflow-x-auto rounded-md bg-slate-950 p-3.5 font-mono text-xs text-slate-100">
                <code>{provisionCommands.alembicUpgradeCmd}</code>
              </pre>
            </div>

            <div className="p-5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-slate-700">
                  2. Control Plane Registry Record (erp_control_plane.tenants)
                </span>
                <button
                  type="button"
                  onClick={() => copyText('sql', provisionCommands.controlInsertSql)}
                  className="inline-flex items-center gap-1 text-xs font-medium text-[#1E3A8A] hover:underline"
                >
                  {copiedCmd === 'sql' ? (
                    <>
                      <Check className="h-3.5 w-3.5" aria-hidden="true" />
                      Copied
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                      Copy SQL
                    </>
                  )}
                </button>
              </div>
              <pre className="mt-2 overflow-x-auto rounded-md bg-slate-950 p-3.5 font-mono text-xs text-slate-100">
                <code>{provisionCommands.controlInsertSql}</code>
              </pre>
            </div>
          </div>
        </div>
      )}

      {/* Provision Tenant Modal */}
      {showModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="provision-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
        >
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-200 bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
              <h2 id="provision-modal-title" className="text-base font-semibold text-slate-900">
                Provision Isolated School Tenant
              </h2>
              <button
                type="button"
                aria-label="Close provisioning dialog"
                onClick={onCloseModal}
                className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <form onSubmit={handleSubmit} noValidate className="space-y-4 p-6 text-sm">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="tenant-slug" className="block text-xs font-medium text-slate-700">
                    Subdomain Slug *
                  </label>
                  <input
                    id="tenant-slug"
                    value={form.slug}
                    onChange={(e) => setForm({ ...form, slug: e.target.value })}
                    placeholder="taiz-modern-school"
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                  />
                  {errors.slug && <p className="mt-1 text-xs text-red-700">{errors.slug}</p>}
                </div>

                <div>
                  <label
                    htmlFor="tenant-custom-domain"
                    className="block text-xs font-medium text-slate-700"
                  >
                    Custom Domain (Optional)
                  </label>
                  <input
                    id="tenant-custom-domain"
                    value={form.customDomain}
                    onChange={(e) => setForm({ ...form, customDomain: e.target.value })}
                    placeholder="erp.taizschool.edu.ye"
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                  />
                  {errors.customDomain && (
                    <p className="mt-1 text-xs text-red-700">{errors.customDomain}</p>
                  )}
                </div>

                <div>
                  <label htmlFor="tenant-name-en" className="block text-xs font-medium text-slate-700">
                    Institution Name (English) *
                  </label>
                  <input
                    id="tenant-name-en"
                    value={form.nameEn}
                    onChange={(e) => setForm({ ...form, nameEn: e.target.value })}
                    placeholder="Taiz Modern Academy"
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                  />
                  {errors.nameEn && <p className="mt-1 text-xs text-red-700">{errors.nameEn}</p>}
                </div>

                <div>
                  <label htmlFor="tenant-name-ar" className="block text-xs font-medium text-slate-700">
                    Institution Name (Arabic) *
                  </label>
                  <input
                    id="tenant-name-ar"
                    dir="rtl"
                    value={form.nameAr}
                    onChange={(e) => setForm({ ...form, nameAr: e.target.value })}
                    placeholder="أكاديمية تعز الحديثة"
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                  />
                  {errors.nameAr && <p className="mt-1 text-xs text-red-700">{errors.nameAr}</p>}
                </div>

                <div>
                  <label htmlFor="tenant-sector" className="block text-xs font-medium text-slate-700">
                    Institution Sector
                  </label>
                  <select
                    id="tenant-sector"
                    value={form.institutionSector}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        institutionSector: e.target.value as TenantFormInput['institutionSector'],
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                  >
                    <option value="PRIVATE">Private / Commercial</option>
                    <option value="PUBLIC">Public / Government</option>
                  </select>
                </div>

                <div>
                  <label htmlFor="tenant-type" className="block text-xs font-medium text-slate-700">
                    Institution Type
                  </label>
                  <select
                    id="tenant-type"
                    value={form.institutionType}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        institutionType: e.target.value as TenantFormInput['institutionType'],
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                  >
                    <option value="K12">K-12 School</option>
                    <option value="COLLEGE">College / University</option>
                    <option value="MULTI_CAMPUS">Multi-Campus Network</option>
                  </select>
                </div>

                <div>
                  <label htmlFor="tenant-quota" className="block text-xs font-medium text-slate-700">
                    Storage Quota (MB)
                  </label>
                  <input
                    id="tenant-quota"
                    type="number"
                    min={256}
                    value={form.storageQuotaMb}
                    onChange={(e) =>
                      setForm({ ...form, storageQuotaMb: Number(e.target.value) })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-sm text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                  />
                  {errors.storageQuotaMb && (
                    <p className="mt-1 text-xs text-red-700">{errors.storageQuotaMb}</p>
                  )}
                </div>

                <div>
                  <label htmlFor="tenant-currency" className="block text-xs font-medium text-slate-700">
                    Currency Code
                  </label>
                  <input
                    id="tenant-currency"
                    maxLength={3}
                    value={form.currencyCode}
                    onChange={(e) => setForm({ ...form, currencyCode: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-sm uppercase text-slate-900 focus:border-[#1E3A8A] focus:outline-none"
                  />
                  {errors.currencyCode && (
                    <p className="mt-1 text-xs text-red-700">{errors.currencyCode}</p>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-6 border-t border-slate-100 pt-3">
                <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={form.hidePlatformBranding}
                    onChange={(e) =>
                      setForm({ ...form, hidePlatformBranding: e.target.checked })
                    }
                  />
                  Hide Platform Branding (Enterprise White-Label)
                </label>

                <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={form.useExternalDb}
                    onChange={(e) => setForm({ ...form, useExternalDb: e.target.checked })}
                  />
                  Dedicated External PostgreSQL Server
                </label>
              </div>

              {form.useExternalDb && (
                <div className="grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2">
                  <div>
                    <label htmlFor="ext-host" className="block text-xs font-medium text-slate-700">
                      External DB Host *
                    </label>
                    <input
                      id="ext-host"
                      value={form.extDbHost}
                      onChange={(e) => setForm({ ...form, extDbHost: e.target.value })}
                      placeholder="pg.school.edu.ye"
                      className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-xs"
                    />
                    {errors.extDbHost && (
                      <p className="mt-1 text-xs text-red-700">{errors.extDbHost}</p>
                    )}
                  </div>
                  <div>
                    <label htmlFor="ext-port" className="block text-xs font-medium text-slate-700">
                      Port *
                    </label>
                    <input
                      id="ext-port"
                      type="number"
                      value={form.extDbPort}
                      onChange={(e) =>
                        setForm({ ...form, extDbPort: Number(e.target.value) })
                      }
                      className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-xs"
                    />
                    {errors.extDbPort && (
                      <p className="mt-1 text-xs text-red-700">{errors.extDbPort}</p>
                    )}
                  </div>
                  <div>
                    <label htmlFor="ext-db" className="block text-xs font-medium text-slate-700">
                      Database Name *
                    </label>
                    <input
                      id="ext-db"
                      value={form.extDbName}
                      onChange={(e) => setForm({ ...form, extDbName: e.target.value })}
                      placeholder="school_erp_prod"
                      className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-xs"
                    />
                    {errors.extDbName && (
                      <p className="mt-1 text-xs text-red-700">{errors.extDbName}</p>
                    )}
                  </div>
                  <div>
                    <label htmlFor="ext-user" className="block text-xs font-medium text-slate-700">
                      Database User *
                    </label>
                    <input
                      id="ext-user"
                      value={form.extDbUser}
                      onChange={(e) => setForm({ ...form, extDbUser: e.target.value })}
                      placeholder="erp_tenant_admin"
                      className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-xs"
                    />
                    {errors.extDbUser && (
                      <p className="mt-1 text-xs text-red-700">{errors.extDbUser}</p>
                    )}
                  </div>
                  <div className="sm:col-span-2">
                    <label htmlFor="ext-ssl" className="block text-xs font-medium text-slate-700">
                      PostgreSQL SSL Mode
                    </label>
                    <select
                      id="ext-ssl"
                      value={form.extDbSslMode}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          extDbSslMode: e.target.value as TenantFormInput['extDbSslMode'],
                        })
                      }
                      className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-xs"
                    >
                      <option value="require">require</option>
                      <option value="verify-full">verify-full</option>
                      <option value="verify-ca">verify-ca</option>
                      <option value="prefer">prefer</option>
                      <option value="disable">disable</option>
                    </select>
                  </div>
                </div>
              )}

              <div className="flex justify-end gap-3 border-t border-slate-100 pt-4">
                <button
                  type="button"
                  onClick={onCloseModal}
                  className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#1E3A8A]/90"
                >
                  Create Isolated Tenant
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
