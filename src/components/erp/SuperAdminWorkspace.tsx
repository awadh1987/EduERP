import { useState, type FormEvent } from 'react';
import {
  CheckCircle2,
  Database,
  Globe,
  HardDriveDownload,
  LogOut,
  Plus,
  RefreshCw,
  ServerCog,
  ShieldCheck,
  Terminal,
  Webhook,
  X,
} from 'lucide-react';
import type { PortalLocale, PortalRoute } from '../../utils/frontendPortalsLogic';
import type { TenantRecord } from '../../utils/schemaParser';
import {
  evaluateCustomDomainStatus,
  type CustomDomainCheckResult,
} from '../../utils/phaseE2WorkspaceLogic';
import { ActionButton } from './ActionButton';
import { useProcessingOverlay } from './BrandedProcessingOverlay';
import { ExternalDbWizardModal } from './ExternalDbWizardModal';
import { LandingMotionStudioPanel } from './LandingMotionStudioPanel';
import { PersistentTopbar } from './PersistentTopbar';
import { PlatformBrandingPanel } from './PlatformBrandingPanel';
import { SuperAdminAiGovernanceSection } from './AiCopilotWorkspacePanel';
import { SuperAdminCommercialConsole } from './SuperAdminCommercialConsole';
import { UniversalUploader } from './UniversalUploader';
import type { LandingMotionConfig } from '../../utils/phaseE91LandingMotionLogic';

interface SuperAdminWorkspaceProps {
  locale: PortalLocale;
  onToggleLocale: () => void;
  tenants: TenantRecord[];
  onAddTenant: (tenant: TenantRecord) => void;
  onUpdateTenant?: (id: string, patch: Partial<TenantRecord>) => void;
  onToggleTenantStatus: (id: string) => void;
  platformMotionConfig: LandingMotionConfig;
  onSavePlatformMotionConfig: (next: LandingMotionConfig) => void;
  localMediaPreviews?: Record<string, string>;
  onRegisterLocalMediaPreview?: (logicalUrl: string, objectUrl: string) => void;
  onOpenPlatformLanding?: () => void;
  onNavigate: (route: PortalRoute) => void;
  onOpenDevMode: () => void;
}

export function SuperAdminWorkspace({
  locale,
  onToggleLocale,
  tenants,
  onAddTenant,
  onUpdateTenant,
  onToggleTenantStatus,
  platformMotionConfig,
  onSavePlatformMotionConfig,
  localMediaPreviews,
  onRegisterLocalMediaPreview,
  onOpenPlatformLanding,
  onNavigate,
  onOpenDevMode,
}: SuperAdminWorkspaceProps) {
  const isAr = locale === 'ar';
  const { runWithOverlay } = useProcessingOverlay();
  const [showProvisionModal, setShowProvisionModal] = useState(false);
  const [wizardTenant, setWizardTenant] = useState<TenantRecord | null>(null);
  const [domainStatusMap, setDomainStatusMap] = useState<Record<string, CustomDomainCheckResult>>({});
  const [fleetBanner, setFleetBanner] = useState<string | null>(null);
  const [backupBanner, setBackupBanner] = useState<string | null>(null);
  const [webhookReplayNote, setWebhookReplayNote] = useState<string | null>(null);
  const [saCopilotOpen, setSaCopilotOpen] = useState(false);
  const [consoleView, setConsoleView] = useState<'fleet' | 'billing_plans'>('fleet');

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

  function handleVerifyDomain(tenant: TenantRecord) {
    const domain = tenant.customDomain || `${tenant.slug}.eduerp.cloud`;
    const isVerifiedSample = !domain.includes('pending');
    const result = evaluateCustomDomainStatus(
      domain,
      'cname.erpdomain.com',
      isVerifiedSample ? 'cname.erpdomain.com' : null,
      isVerifiedSample,
    );
    setDomainStatusMap((prev) => ({ ...prev, [tenant.id]: result }));
    setFleetBanner(
      isAr
        ? `تم فحص CNAME و TLS للنطاق ${result.domain} — الحالة: ${result.tlsStatus}`
        : `Verified CNAME & TLS for ${result.domain} — CNAME ${result.cnameVerified ? 'MATCHED' : 'PENDING'}, TLS ${result.tlsStatus}.`,
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <PersistentTopbar
        locale={locale}
        onToggleLocale={onToggleLocale}
        titleAr="سحابة التعليم المدرسي — لوحة Super Admin"
        titleEn="School Education Cloud — Super Admin"
        subtitleAr="إدارة المدارس، قواعد البيانات الخارجية، النطاقات، والنسخ الاحتياطي"
        subtitleEn="Multi-Tenant Schools, External PostgreSQL Wizard, Custom Domains & GFS Backups"
        edgeSyncMode="HYBRID_EDGE"
        aiCopilotEnabled={true}
        aiRole="SUPER_ADMIN"
        aiTenantSlug="future-academy-ye"
        aiDrawerOpenControlled={saCopilotOpen}
        onAiDrawerOpenChange={setSaCopilotOpen}
        leadingIcon={
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-xs font-bold text-white">
            SA
          </span>
        }
        rightActions={
          <div className="flex items-center gap-2">
            <ActionButton
              variant="primary"
              pill
              onAction={() => setShowProvisionModal(true)}
              icon={<Plus className="h-3.5 w-3.5" aria-hidden="true" />}
              className="px-3 py-1.5"
            >
              {isAr ? 'إضافة مدرسة' : 'Provision School'}
            </ActionButton>
            <button
              type="button"
              onClick={() => onNavigate('/login')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden sm:inline">{isAr ? 'تبديل الدور' : 'Switch Role'}</span>
            </button>
          </div>
        }
        commandItems={[
          { id: 'sa-prov', labelEn: 'Provision New School Tenant', labelAr: 'إنشاء وتجهيز مدرسة جديدة', categoryEn: 'Tenants', categoryAr: 'المدارس', onSelect: () => setShowProvisionModal(true) },
          { id: 'sa-extdb', labelEn: 'Open External PostgreSQL Host Wizard', labelAr: 'فتح معالج خادم PostgreSQL الخارجي', categoryEn: 'Database', categoryAr: 'قواعد البيانات', onSelect: () => tenants[0] && setWizardTenant(tenants[0]) },
          { id: 'sa-mig', labelEn: 'Run Fleet Schema Migrations (0008)', labelAr: 'تشغيل ترقيات المخطط للجميع (0008)', categoryEn: 'Database', categoryAr: 'قواعد البيانات', onSelect: handleFleetMigration },
          { id: 'sa-bkp', labelEn: 'Trigger Encrypted GFS Backup Sweep', labelAr: 'تشغيل النسخ الاحتياطي المشفّر GFS', categoryEn: 'Backups', categoryAr: 'النسخ الاحتياطي', onSelect: handleRunGfsBackup },
          { id: 'sa-dom', labelEn: 'Verify Custom Domain CNAME & TLS', labelAr: 'فحص سجل CNAME وشهادة TLS للنطاق', categoryEn: 'Domains', categoryAr: 'النطاقات', onSelect: () => tenants[0] && handleVerifyDomain(tenants[0]) },
        ]}
      />

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-8 sm:px-6 lg:px-8">
        {/* Phase E10.4 Top Workspace Switcher: Fleet Ops vs. Billing & Plans */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900/70">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setConsoleView('fleet')}
              className={`rounded-xl px-4 py-2 text-xs font-bold transition-all ${
                consoleView === 'fleet'
                  ? 'bg-slate-900 text-white dark:bg-indigo-600'
                  : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300'
              }`}
            >
              {isAr ? 'المدارس والأسطول السحابي' : 'Schools & Fleet Ops'}
            </button>
            <button
              type="button"
              onClick={() => setConsoleView('billing_plans')}
              className={`rounded-xl px-4 py-2 text-xs font-bold transition-all ${
                consoleView === 'billing_plans'
                  ? 'bg-slate-900 text-white dark:bg-indigo-600'
                  : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300'
              }`}
            >
              {isAr ? 'الفوترة والباقات وبوابات الدفع' : 'Billing & Plans'}
            </button>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('/register-school')}
            className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
          >
            {isAr ? 'معاينة معالج التسجيل الذاتي (/register-school)' : 'Preview Self-Registration (/register-school)'}
          </button>
        </div>

        {consoleView === 'billing_plans' ? (
          <SuperAdminCommercialConsole locale={locale} />
        ) : (
        <>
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
              <ActionButton
                variant="secondary"
                pill
                method="POST"
                onAction={() =>
                  runWithOverlay(() => handleFleetMigration(), {
                    messageEn: 'Running Alembic fleet migrations...',
                    messageAr: 'جاري تشغيل ترقيات قواعد بيانات المدارس...',
                    minDisplayMs: 750,
                  })
                }
                loadingLabel={isAr ? 'جاري الترقية...' : 'Migrating...'}
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
              >
                {isAr ? 'ترقية الكل' : 'Run Fleet Migration'}
              </ActionButton>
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
              <ActionButton
                variant="accent"
                pill
                method="POST"
                onAction={() =>
                  runWithOverlay(() => handleRunGfsBackup(), {
                    messageEn: 'Running encrypted GFS backup drill...',
                    messageAr: 'جاري تنفيذ النسخ الاحتياطي المشفّر GFS...',
                    minDisplayMs: 750,
                  })
                }
                loadingLabel={isAr ? 'جاري النسخ...' : 'Backing up...'}
                icon={<HardDriveDownload className="h-3.5 w-3.5" aria-hidden="true" />}
              >
                {isAr ? 'نسخ احتياطي الآن' : 'Run GFS Backup'}
              </ActionButton>
            </div>
            {backupBanner && (
              <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{backupBanner}</span>
              </div>
            )}
          </div>
        </section>

        {/* Phase E7.1 + E7.3: Isolated ERP Platform Branding Panel (/media/platform/branding/) */}
        <PlatformBrandingPanel locale={locale} />

        {/* Phase E9.1: School Education Cloud Platform Landing Studio (/media/platform/landing/) */}
        <LandingMotionStudioPanel
          scope="platform"
          locale={locale}
          config={platformMotionConfig}
          onSaveConfig={onSavePlatformMotionConfig}
          localMediaPreviews={localMediaPreviews}
          onRegisterLocalMediaPreview={onRegisterLocalMediaPreview}
          onOpenLandingPreview={onOpenPlatformLanding}
        />

        {/* Phase E5: Super Admin AI Governance, System Health Digest & Safe NL Filter Builder */}
        <SuperAdminAiGovernanceSection
          locale={locale}
          tenantCount={tenants.length}
          onOpenCopilot={() => setSaCopilotOpen(true)}
        />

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
                    <td className="px-6 py-4 text-xs text-slate-700">
                      <div className="font-mono">
                        {tenant.customDomain || `${tenant.slug}.eduerp.cloud`}
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-2">
                        {domainStatusMap[tenant.id] ? (
                          <span
                            className={`inline-flex items-center gap-1 font-semibold ${
                              domainStatusMap[tenant.id].readyForTraffic
                                ? 'text-emerald-700'
                                : 'text-amber-700'
                            }`}
                          >
                            <Globe className="h-3 w-3" aria-hidden="true" />
                            <span>
                              CNAME: {domainStatusMap[tenant.id].cnameVerified ? 'OK' : 'PENDING'} · TLS:{' '}
                              {domainStatusMap[tenant.id].tlsStatus}
                            </span>
                          </span>
                        ) : (
                          <span className="text-[11px] text-slate-400">
                            CNAME → cname.erpdomain.com
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={() => handleVerifyDomain(tenant)}
                          className="text-[11px] font-semibold text-[#1E3A8A] hover:underline"
                        >
                          {isAr ? 'فحص DNS/TLS' : 'Verify DNS/TLS'}
                        </button>
                      </div>
                    </td>
                    <td className="px-6 py-4 text-xs text-slate-600">
                      <div className="inline-flex items-center gap-1.5">
                        <Database className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                        <span>
                          {tenant.dbProvisioningMode === 'EXTERNAL_DEDICATED'
                            ? isAr
                              ? `خادم خارجي (${tenant.dbHost})`
                              : `External Dedicated (${tenant.dbHost})`
                            : isAr
                              ? 'سحابة مدارة (PgBouncer)'
                              : 'Managed Cluster (PgBouncer)'}
                        </span>
                      </div>
                      <div className="mt-1 text-[11px] font-mono text-slate-400">
                        TLS: {tenant.dbSslMode} · {tenant.schemaVersion}
                      </div>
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
                      <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                        <button
                          type="button"
                          onClick={() => setWizardTenant(tenant)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100"
                        >
                          <ServerCog className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>{isAr ? 'معالج DB الخارجي' : 'External DB Wizard'}</span>
                        </button>
                        <ActionButton
                          variant="secondary"
                          method="PATCH"
                          onAction={() => onToggleTenantStatus(tenant.id)}
                          className="px-3 py-1.5"
                        >
                          {tenant.status === 'ACTIVE'
                            ? isAr
                              ? 'إيقاف مؤقت'
                              : 'Suspend'
                            : isAr
                              ? 'إعادة تفعيل'
                              : 'Reactivate'}
                        </ActionButton>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {/* Platform Webhooks & Universal Media Pipeline */}
        <section className="grid gap-4 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Webhook className="h-4 w-4 text-slate-700" aria-hidden="true" />
                <h2 className="font-display text-sm font-bold text-slate-900">
                  {isAr ? 'مراقبة Webhooks الموقّعة (HMAC-SHA256)' : 'Platform Signed Webhooks (HMAC-SHA256)'}
                </h2>
              </div>
              <button
                type="button"
                onClick={() =>
                  setWebhookReplayNote(
                    isAr
                      ? 'تمت إعادة إرسال 2 حدث من قائمة Dead-Letter بنجاح مع توقيع HMAC-SHA256.'
                      : 'Replayed 2 dead-letter webhook deliveries with HMAC-SHA256 signatures.',
                  )
                }
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                {isAr ? 'إعادة إرسال الفاشلة' : 'Replay Dead-Letter'}
              </button>
            </div>
            <p className="text-xs text-slate-600">
              {isAr
                ? 'تسليم أحداث الفواتير والحضور والقبول للأنظمة الخارجية مع إعادة محاولة أسّية وحماية من عناوين الشبكة الداخلية.'
                : 'Delivers tuition, attendance, and admissions events with exponential backoff and private-network endpoint blocking.'}
            </p>
            {webhookReplayNote && (
              <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{webhookReplayNote}</span>
              </div>
            )}
          </div>

          <UniversalUploader
            locale={locale}
            tenantSlug="platform-control"
            folder="branding"
            allowPemCert
            titleAr="الرفع الموحّد لملفات المنصة وشهادات CA"
            titleEn="Platform Media & Root CA Certificate Uploader"
          />
        </section>
        </>
        )}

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
                <ActionButton
                  type="submit"
                  variant="primary"
                  pill
                  method="POST"
                  className="px-5 py-2"
                >
                  {isAr ? 'إنشاء وتجهيز المدرسة' : 'Provision School'}
                </ActionButton>
              </div>
            </form>
          </div>
        </div>
      )}
      {/* External PostgreSQL Host Setup Wizard */}
      <ExternalDbWizardModal
        isOpen={Boolean(wizardTenant)}
        onClose={() => setWizardTenant(null)}
        locale={locale}
        tenant={wizardTenant}
        onUpdateTenantDb={(tid, patch, notice) => {
          onUpdateTenant?.(tid, patch);
          setFleetBanner(notice);
        }}
      />
    </div>
  );
}
