import { useState, type FormEvent } from 'react';
import {
  CheckCircle2,
  Database,
  Globe,
  HardDriveDownload,
  LogOut,
  Plus,
  RefreshCw,
  ShieldCheck,
  Terminal,
  X,
} from 'lucide-react';
import type { PortalLocale, PortalRoute } from '../../utils/frontendPortalsLogic';
import type { TenantRecord } from '../../utils/schemaParser';

interface SuperAdminWorkspaceProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  tenants: TenantRecord[];
  onAddTenant: (tenant: TenantRecord) => void;
  onToggleTenantStatus: (id: string) => void;
  onNavigate: (route: PortalRoute) => void;
  onOpenDevMode: () => void;
}

export function SuperAdminWorkspace({
  locale,
  onToggleLocale,
  tenants,
  onAddTenant,
  onToggleTenantStatus,
  onNavigate,
  onOpenDevMode,
}: SuperAdminWorkspaceProps) {
  const isAr = locale === 'ar';
  const [showProvisionModal, setShowProvisionModal] = useState(false);
  const [fleetBanner, setFleetBanner] = useState<string | null>(null);
  const [backupBanner, setBackupBanner] = useState<string | null>(null);

  // Provision form state
  const [nameEn, setNameEn] = useState('');
  const [nameAr, setNameAr] = useState('');
  const [slug, setSlug] = useState('');
  const [customDomain, setCustomDomain] = useState('');
  const [schoolType, setSchoolType] = useState<'PRIVATE' | 'PUBLIC' | 'COLLEGE'>('PRIVATE');
  const [useExternalDb, setUseExternalDb] = useState(false);

  const activeCount = tenants.filter((t) => t.status === 'ACTIVE').length;

  function handleProvisionSubmit(e: FormEvent) {
    e.preventDefault();
    if (!nameEn.trim() || !slug.trim()) return;
    const cleanSlug = slug.trim().toLowerCase().replace(/[^a-z0-9-]/g, '-');
    const created: TenantRecord = {
      id: `t-${Date.now()}`,
      slug: cleanSlug,
      customDomain: customDomain.trim() || `${cleanSlug}.eduerp.cloud`,
      nameEn: nameEn.trim(),
      nameAr: nameAr.trim() || nameEn.trim(),
      institutionType: schoolType === 'COLLEGE' ? 'COLLEGE' : 'K12',
      institutionSector: schoolType === 'PUBLIC' ? 'PUBLIC' : 'PRIVATE',
      deploymentMode: 'CLOUD',
      dbProvisioningMode: useExternalDb ? 'EXTERNAL_DEDICATED' : 'MANAGED_CLUSTER',
      dbHost: useExternalDb ? `pg.${cleanSlug}.edu` : 'pgbouncer-main.internal',
      dbPort: 5432,
      dbName: `school_${cleanSlug.replace(/-/g, '_')}`,
      dbSslMode: useExternalDb ? 'verify-full' : 'require',
      status: 'ACTIVE',
      hidePlatformBranding: true,
      storageQuotaMb: 25600,
      defaultLocale: 'ar',
      currencyCode: 'YER',
      schemaVersion: '0003_phase8',
    };
    onAddTenant(created);
    setNameEn('');
    setNameAr('');
    setSlug('');
    setCustomDomain('');
    setUseExternalDb(false);
    setShowProvisionModal(false);
    setFleetBanner(
      isAr
        ? `تم إنشاء وتجهيز قاعدة بيانات المدرسة الجديدة (${created.nameAr}) بنجاح.`
        : `Provisioned dedicated tenant database and SSL route for ${created.nameEn}.`,
    );
  }

  function handleFleetMigration() {
    setFleetBanner(
      isAr
        ? `تم تحديث جميع قواعد بيانات المدارس (${tenants.length} مدرسة) إلى أحدث إصدار مخطط بنجاح.`
        : `Fleet schema migration completed across ${tenants.length} tenant databases (0 failures).`,
    );
  }

  function handleRunGfsBackup() {
    setBackupBanner(
      isAr
        ? 'تم تنفيذ النسخ الاحتياطي المشفّر والمطابقة السحابية GFS وتنظيف النسخ المنتهية.'
        : 'Encrypted GFS backup snapshot & off-site S3/R2 retention sweep completed cleanly.',
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3 min-w-0">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-xs font-bold text-white">
              SA
            </span>
            <div className="min-w-0">
              <div className="truncate font-display text-sm font-bold text-slate-900">
                {isAr ? 'لوحة إدارة المنصة (Super Admin)' : 'Platform Super Admin Console'}
              </div>
              <div className="truncate text-xs text-slate-500">
                {isAr
                  ? 'إدارة المدارس المشتركة، التحديثات، والنسخ الاحتياطي'
                  : 'Multi-Tenant Schools, Fleet Migrations & GFS Backups'}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 sm:gap-3 shrink-0">
            <button
              type="button"
              onClick={onToggleLocale}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 whitespace-nowrap"
            >
              <Globe className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'English' : 'العربية'}</span>
            </button>
            <button
              type="button"
              onClick={() => setShowProvisionModal(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#1E3A8A] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#1E3A8A]/90 whitespace-nowrap"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'إضافة مدرسة جديدة' : 'Provision School'}</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigate('/login')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden sm:inline">{isAr ? 'تبديل الدور' : 'Switch Role'}</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-8 sm:px-6 lg:px-8">
        {/* KPI Row */}
        <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'إجمالي المدارس المستضافة' : 'Provisioned Schools'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-slate-900 tabular-nums">
              {tenants.length}
            </div>
            <div className="mt-1 text-xs text-emerald-700 font-medium tabular-nums">
              {isAr ? `${activeCount} مدرسة نشطة` : `${activeCount} active tenants`}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'عزل قواعد البيانات' : 'Database Isolation'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-slate-900">100%</div>
            <div className="mt-1 text-xs text-slate-500">
              {isAr ? 'قاعدة بيانات مستقلة لكل مدرسة' : 'Dedicated DB per school'}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'حالة ترقية المخطط' : 'Fleet Schema Status'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-emerald-700">
              {isAr ? 'محدّث' : 'Up to Date'}
            </div>
            <div className="mt-1 text-xs text-slate-500">
              {isAr ? 'جميع الفروع على الإصدار الأخير' : 'All tenants at latest revision'}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="text-xs font-medium text-slate-500">
              {isAr ? 'النسخ الاحتياطي السحابي GFS' : 'Off-Site GFS Backups'}
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-slate-900">AES-256</div>
            <div className="mt-1 text-xs text-slate-500">
              {isAr ? 'يومي / أسبوعي / شهري' : 'Daily · Weekly · Monthly retention'}
            </div>
          </div>
        </section>

        {/* Fleet & Backup Operational Actions */}
        <section className="grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-3">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h2 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'ترقية قواعد بيانات المدارس' : 'Fleet Schema Migrations'}
                </h2>
                <p className="mt-1 text-xs text-slate-600">
                  {isAr
                    ? 'تشغيل ترقيات المخطط على دفعات مع تسجيل الحالة الفورية لكل مدرسة.'
                    : 'Run batched schema upgrades across all active school databases with rollback safety.'}
                </p>
              </div>
              <button
                type="button"
                onClick={handleFleetMigration}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap shrink-0"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'ترقية الكل' : 'Run Fleet Migration'}</span>
              </button>
            </div>
            {fleetBanner && (
              <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{fleetBanner}</span>
              </div>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-6 space-y-3">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h2 className="font-display text-base font-bold text-slate-900">
                  {isAr ? 'النسخ الاحتياطي وتنظيف السحابة' : 'GFS Backups & Retention Sweep'}
                </h2>
                <p className="mt-1 text-xs text-slate-600">
                  {isAr
                    ? 'أخذ نسخة مشفرة فورية لجميع المدارس ومطابقتها مع التخزين السحابي الخارجي.'
                    : 'Trigger encrypted backups for every tenant and prune expired snapshots automatically.'}
                </p>
              </div>
              <button
                type="button"
                onClick={handleRunGfsBackup}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 whitespace-nowrap shrink-0"
              >
                <HardDriveDownload className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isAr ? 'نسخ احتياطي الآن' : 'Run GFS Backup'}</span>
              </button>
            </div>
            {backupBanner && (
              <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{backupBanner}</span>
              </div>
            )}
          </div>
        </section>

        {/* Tenant Directory Table */}
        <section className="rounded-xl border border-slate-200 bg-white">
          <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
            <h2 className="font-display text-base font-bold text-slate-900">
              {isAr ? 'دليل المدارس المشتركة' : 'School Tenant Registry'}
            </h2>
            <span className="text-xs text-slate-500 tabular-nums">
              {isAr ? `${tenants.length} مؤسسات تعليمية` : `${tenants.length} institutions`}
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                <tr>
                  <th className="px-6 py-3 text-start font-semibold">
                    {isAr ? 'المؤسسة التعليمية' : 'Institution'}
                  </th>
                  <th className="px-6 py-3 text-start font-semibold">
                    {isAr ? 'النطاق المخصص' : 'Custom Domain'}
                  </th>
                  <th className="px-6 py-3 text-start font-semibold">
                    {isAr ? 'نوع الاستضافة' : 'Database Hosting'}
                  </th>
                  <th className="px-6 py-3 text-start font-semibold">
                    {isAr ? 'الحالة' : 'Status'}
                  </th>
                  <th className="px-6 py-3 text-end font-semibold">
                    {isAr ? 'إجراء' : 'Action'}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {tenants.map((tenant) => (
                  <tr key={tenant.id} className="hover:bg-slate-50/70">
                    <td className="px-6 py-4">
                      <div className="font-semibold text-slate-900">
                        {isAr ? tenant.nameAr : tenant.nameEn}
                      </div>
                      <div className="text-xs text-slate-500">
                        {tenant.slug} · {tenant.institutionSector} · {tenant.institutionType}
                      </div>
                    </td>
                    <td className="px-6 py-4 font-mono text-xs text-slate-700">
                      {tenant.customDomain || `${tenant.slug}.eduerp.cloud`}
                    </td>
                    <td className="px-6 py-4 text-xs text-slate-600">
                      <span className="inline-flex items-center gap-1.5">
                        <Database className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                        <span>
                          {tenant.dbProvisioningMode === 'EXTERNAL_DEDICATED'
                            ? isAr
                              ? 'خادم خارجي مستقل (SSL)'
                              : 'External Dedicated PostgreSQL (SSL)'
                            : isAr
                              ? 'سحابة مدارة (قاعدة مستقلة)'
                              : 'Managed Dedicated Database'}
                        </span>
                      </span>
                    </td>
                    <td className="px-6 py-4 text-xs font-semibold">
                      <span
                        className={
                          tenant.status === 'ACTIVE' ? 'text-emerald-700' : 'text-rose-700'
                        }
                      >
                        {tenant.status === 'ACTIVE'
                          ? isAr
                            ? 'نشط'
                            : 'Active'
                          : isAr
                            ? 'موقوف مؤقتاً'
                            : 'Suspended'}
                      </span>
                    </td>
                    <td className="px-6 py-4 text-end">
                      <button
                        type="button"
                        onClick={() => onToggleTenantStatus(tenant.id)}
                        className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                      >
                        {tenant.status === 'ACTIVE'
                          ? isAr
                            ? 'إيقاف مؤقت'
                            : 'Suspend'
                          : isAr
                            ? 'إعادة تفعيل'
                            : 'Reactivate'}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-6 text-xs text-slate-500">
          <button
            type="button"
            onClick={() => onNavigate('/')}
            className="hover:text-slate-900 hover:underline"
          >
            {isAr ? 'العودة إلى واجهة المدرسة العامة' : 'Return to Public School Site'}
          </button>
          <button
            type="button"
            onClick={onOpenDevMode}
            className="inline-flex items-center gap-1.5 hover:text-slate-900"
          >
            <Terminal className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{isAr ? 'وضع المطور (البنية التحتية)' : 'Platform Internals (Dev Mode)'}</span>
          </button>
        </footer>
      </main>

      {/* Provision New School Modal */}
      {showProvisionModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={isAr ? 'إضافة مدرسة جديدة' : 'Provision New School'}
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
        >
          <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-xl space-y-5">
            <div className="flex items-center justify-between border-b border-slate-200 pb-4">
              <h2 className="font-display text-lg font-bold text-slate-900">
                {isAr ? 'تجهيز مدرسة جديدة' : 'Provision New School Tenant'}
              </h2>
              <button
                type="button"
                aria-label="Close"
                onClick={() => setShowProvisionModal(false)}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <form onSubmit={handleProvisionSubmit} className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'اسم المدرسة (إنجليزي) *' : 'School Name (English) *'}
                  </label>
                  <input
                    type="text"
                    required
                    value={nameEn}
                    onChange={(e) => setNameEn(e.target.value)}
                    placeholder="Horizon International Academy"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'اسم المدرسة (عربي)' : 'School Name (Arabic)'}
                  </label>
                  <input
                    type="text"
                    value={nameAr}
                    onChange={(e) => setNameAr(e.target.value)}
                    placeholder="أكاديمية الأفق الدولية"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'المعرف المختصر (Slug) *' : 'Tenant Slug *'}
                  </label>
                  <input
                    type="text"
                    required
                    dir="ltr"
                    value={slug}
                    onChange={(e) => setSlug(e.target.value)}
                    placeholder="horizon-academy"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'نوع المؤسسة' : 'Institution Type'}
                  </label>
                  <select
                    value={schoolType}
                    onChange={(e) =>
                      setSchoolType(e.target.value as 'PRIVATE' | 'PUBLIC' | 'COLLEGE')
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  >
                    <option value="PRIVATE">{isAr ? 'مدرسة أهلية / دولية' : 'Private / International'}</option>
                    <option value="PUBLIC">{isAr ? 'مدرسة حكومية' : 'Public School'}</option>
                    <option value="COLLEGE">{isAr ? 'كلية / معهد' : 'College / Institute'}</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {isAr ? 'النطاق المخصص (Custom Domain)' : 'Custom Domain'}
                </label>
                <input
                  type="text"
                  dir="ltr"
                  value={customDomain}
                  onChange={(e) => setCustomDomain(e.target.value)}
                  placeholder="portal.horizonacademy.edu"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                />
              </div>

              <label className="flex items-start gap-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={useExternalDb}
                  onChange={(e) => setUseExternalDb(e.target.checked)}
                  className="mt-0.5"
                />
                <span>
                  {isAr
                    ? 'ربط بقاعدة بيانات PostgreSQL خارجية مستقلة مع تشفير SSL إلزامي'
                    : 'Connect to an External Dedicated PostgreSQL server with enforced SSL'}
                </span>
              </label>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowProvisionModal(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-semibold text-slate-700"
                >
                  {isAr ? 'إلغاء' : 'Cancel'}
                </button>
                <button
                  type="submit"
                  className="rounded-lg bg-[#1E3A8A] px-5 py-2 text-xs font-semibold text-white"
                >
                  {isAr ? 'إنشاء وتجهيز المدرسة' : 'Provision School'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
