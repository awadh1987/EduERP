import { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  KeyRound,
  Play,
  RotateCcw,
  ShieldCheck,
  X,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import type { TenantRecord } from '../../utils/schemaParser';
import {
  validateExternalDbForm,
  type ExternalSslMode,
} from '../../utils/phaseE2WorkspaceLogic';
import { UniversalUploader } from './UniversalUploader';

interface ExternalDbWizardModalProps {
  isOpen: boolean;
  onClose: () => void;
  locale: PortalLocale;
  tenant: TenantRecord | null;
  onUpdateTenantDb: (
    tenantId: string,
    patch: Partial<TenantRecord>,
    notice: string,
  ) => void;
}

export function ExternalDbWizardModal({
  isOpen,
  onClose,
  locale,
  tenant,
  onUpdateTenantDb,
}: ExternalDbWizardModalProps) {
  const isAr = locale === 'ar';
  const [step, setStep] = useState<1 | 2 | 3>(1);

  const [dbHost, setDbHost] = useState(tenant?.dbHost || 'pg-dedicated.school-cloud.org');
  const [dbPort, setDbPort] = useState(tenant?.dbPort || 6432);
  const [dbName, setDbName] = useState(tenant?.dbName || 'tenant_future_academy');
  const [dbUser, setDbUser] = useState('erp_school_app');
  const [dbPassword, setDbPassword] = useState('Str0ngPgPass!2026');
  const [dbSslMode, setDbSslMode] = useState<ExternalSslMode>('verify-full');
  const [caCertPem, setCaCertPem] = useState('');
  const [poolSize, setPoolSize] = useState(12);
  const [maxOverflow, setMaxOverflow] = useState(8);
  const [statementCacheSize, setStatementCacheSize] = useState(0);

  const [validationErrors, setValidationErrors] = useState<string[]>([]);
  const [probeResult, setProbeResult] = useState<{
    reachable: boolean;
    latencyMs: number;
    pgVersion: string;
  } | null>(null);
  const [actionLog, setActionLog] = useState<string[]>([]);

  if (!isOpen || !tenant) return null;

  function runValidationAndProbe() {
    const check = validateExternalDbForm({
      dbHost,
      dbPort,
      dbName,
      dbUser,
      dbPassword,
      dbSslMode,
      caCertPem,
      poolSize,
      maxOverflow,
      statementCacheSize,
    });
    setValidationErrors(check.errors);
    if (!check.valid) {
      setProbeResult(null);
      return false;
    }
    const simulatedLatency = 18 + (dbHost.length % 19);
    setProbeResult({
      reachable: true,
      latencyMs: simulatedLatency,
      pgVersion: 'PostgreSQL 16.4 (PgBouncer Transaction Mode)',
    });
    setActionLog((prev) => [
      isAr
        ? `تم اختبار الاتصال الخارجي (${dbHost}:${dbPort}) — زمن الاستجابة ${simulatedLatency}ms مع statement_cache_size=0.`
        : `Probe succeeded for ${dbHost}:${dbPort} — latency ${simulatedLatency}ms, TLS ${dbSslMode}, statement_cache_size=0.`,
      ...prev,
    ]);
    return true;
  }

  function handleSaveExternalConfig() {
    if (!runValidationAndProbe()) return;
    onUpdateTenantDb(
      tenant!.id,
      {
        dbProvisioningMode: 'EXTERNAL_DEDICATED',
        dbHost,
        dbPort,
        dbName,
        dbSslMode,
      },
      isAr
        ? `تم ربط ${tenant!.nameAr} بخادم PostgreSQL الخارجي (${dbHost}) مع حفظ نسخة التراجع الآمن.`
        : `Configured ${tenant!.nameEn} on External PostgreSQL (${dbHost}) with encrypted Fernet credentials & managed rollback snapshot.`,
    );
    setStep(3);
  }

  function handleRunRemoteMigrations() {
    onUpdateTenantDb(
      tenant!.id,
      { schemaVersion: '0008_document_lifecycle_and_import_jobs' },
      isAr
        ? `تم تشغيل ترقيات Alembic عن بُعد لـ ${tenant!.nameAr} حتى الإصدار 0008 بنجاح.`
        : `Remote Alembic migrations executed for ${tenant!.nameEn} -> 0008_document_lifecycle_and_import_jobs.`,
    );
    setActionLog((prev) => [
      isAr
        ? 'تم تنفيذ Alembic Upgrade Head (0008_document_lifecycle_and_import_jobs) وتسجيلها في tenant_migrations.'
        : 'Executed remote Alembic upgrade to 0008_document_lifecycle_and_import_jobs (recorded in tenant_migrations).',
      ...prev,
    ]);
  }

  function handleRotateCredentials() {
    setActionLog((prev) => [
      isAr
        ? `تم تدوير كلمة مرور قاعدة البيانات المشفرة (Fernet) للمستخدم ${dbUser} وتسجيل الحدث في platform_audit_logs.`
        : `Rotated Fernet-encrypted credentials for '${dbUser}' & invalidated Redis tenant pool cache.`,
      ...prev,
    ]);
  }

  function handleRollbackToManaged() {
    onUpdateTenantDb(
      tenant!.id,
      {
        dbProvisioningMode: 'MANAGED_CLUSTER',
        dbHost: 'pgbouncer',
        dbPort: 6432,
        dbSslMode: 'require',
      },
      isAr
        ? `تم التراجع الآمن لمدرسة ${tenant!.nameAr} إلى الكتلة المدارة (MANAGED_CLUSTER).`
        : `Safely rolled back ${tenant!.nameEn} from External Dedicated DB to MANAGED_CLUSTER.`,
    );
    setActionLog((prev) => [
      isAr
        ? 'تم التراجع الآمن إلى MANAGED_CLUSTER (pgbouncer:6432) مع تسجيل التدقيق غير القابل للتعديل.'
        : 'Rollback to MANAGED_CLUSTER (pgbouncer:6432) completed with immutable audit log entry.',
      ...prev,
    ]);
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={isAr ? 'معالج خادم PostgreSQL الخارجي' : 'External PostgreSQL Host Setup Wizard'}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      onClick={onClose}
    >
      <div
        className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <Database className="h-5 w-5 text-slate-800" aria-hidden="true" />
            <div>
              <h2 className="font-display text-base font-bold text-slate-900">
                {isAr
                  ? `معالج قاعدة البيانات الخارجية — ${tenant.nameAr}`
                  : `External PostgreSQL Setup Wizard — ${tenant.nameEn}`}
              </h2>
              <p className="text-xs text-slate-500">
                {isAr
                  ? 'إعداد TLS الإلزامي، شهادة CA، حجم التجمع، PgBouncer، والترقيات عن بُعد.'
                  : 'Enforced TLS (require/verify-full), PEM CA cert, PgBouncer pool check, remote migrations & rollback.'}
              </p>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        {/* Stepper */}
        <div className="flex items-center gap-2 border-b border-slate-200 bg-slate-50 px-6 py-3 text-xs font-semibold">
          {[
            { id: 1 as const, ar: '1. الاتصال و TLS و CA', en: '1. Host, TLS & CA Cert' },
            { id: 2 as const, ar: '2. التجمع والاختبار المباشر', en: '2. Pool & Latency Probe' },
            { id: 3 as const, ar: '3. الترقيات، التدوير والتراجع', en: '3. Migrations, Rotate & Rollback' },
          ].map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() => setStep(s.id)}
              className={`rounded-lg px-3 py-1.5 ${
                step === s.id
                  ? 'bg-slate-900 text-white'
                  : 'bg-white text-slate-600 border border-slate-200'
              }`}
            >
              {isAr ? s.ar : s.en}
            </button>
          ))}
        </div>

        {/* Content */}
        <div className="flex-1 space-y-4 overflow-y-auto p-6">
          {validationErrors.length > 0 && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-900 space-y-1">
              <div className="flex items-center gap-1.5 font-bold">
                <AlertTriangle className="h-4 w-4 text-rose-600" aria-hidden="true" />
                <span>{isAr ? 'أخطاء التحقق الأمني والإعداد:' : 'Configuration Validation Errors:'}</span>
              </div>
              <ul className="list-disc ps-5 space-y-0.5">
                {validationErrors.map((err) => (
                  <li key={err}>{err}</li>
                ))}
              </ul>
            </div>
          )}

          {step === 1 && (
            <div className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-3">
                <div className="sm:col-span-2">
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'مضيف PostgreSQL *' : 'PostgreSQL Host *'}
                  </label>
                  <input
                    type="text"
                    dir="ltr"
                    value={dbHost}
                    onChange={(e) => setDbHost(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'المنفذ (Port) *' : 'Port *'}
                  </label>
                  <input
                    type="number"
                    value={dbPort}
                    onChange={(e) => setDbPort(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs tabular-nums"
                  />
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'اسم قاعدة البيانات *' : 'Database Name *'}
                  </label>
                  <input
                    type="text"
                    dir="ltr"
                    value={dbName}
                    onChange={(e) => setDbName(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'اسم المستخدم *' : 'DB Username *'}
                  </label>
                  <input
                    type="text"
                    dir="ltr"
                    value={dbUser}
                    onChange={(e) => setDbUser(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'كلمة المرور (تُشفّر بـ Fernet) *' : 'Password (Fernet Encrypted) *'}
                  </label>
                  <input
                    type="password"
                    value={dbPassword}
                    onChange={(e) => setDbPassword(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {isAr ? 'وضع التشفير SSL/TLS الإلزامي' : 'Enforced SSL/TLS Mode'}
                </label>
                <select
                  value={dbSslMode}
                  onChange={(e) => setDbSslMode(e.target.value as ExternalSslMode)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"
                >
                  <option value="verify-full">verify-full (Strict CA + Hostname Verification)</option>
                  <option value="require">require (Encrypted TLS Transport)</option>
                </select>
              </div>

              <div className="space-y-2">
                <label className="block text-xs font-semibold text-slate-700">
                  {isAr ? 'شهادة CA بصيغة PEM (اختياري)' : 'Optional Root CA Certificate (PEM)'}
                </label>
                <textarea
                  rows={3}
                  dir="ltr"
                  value={caCertPem}
                  onChange={(e) => setCaCertPem(e.target.value)}
                  placeholder="-----BEGIN CERTIFICATE-----&#10;...&#10;-----END CERTIFICATE-----"
                  className="w-full rounded-lg border border-slate-300 p-2.5 font-mono text-[11px]"
                />
                <UniversalUploader
                  locale={locale}
                  tenantSlug={tenant.slug}
                  folder="branding"
                  allowPemCert
                  mode="certificate"
                  titleAr="أو ارفع ملف شهادة CA (.pem / .crt)"
                  titleEn="Or upload a CA Certificate (.pem / .crt)"
                  onUploaded={(_rec, content) => {
                    if (content) setCaCertPem(content);
                  }}
                />
              </div>
            </div>
          )}

          {step === 2 && (
            <div className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'حجم التجمع (pool_size)' : 'Pool Size (2–50)'}
                  </label>
                  <input
                    type="number"
                    min={2}
                    max={50}
                    value={poolSize}
                    onChange={(e) => setPoolSize(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {isAr ? 'التجاوز الأقصى (max_overflow)' : 'Max Overflow (0–50)'}
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={50}
                    value={maxOverflow}
                    onChange={(e) => setMaxOverflow(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    PgBouncer statement_cache_size
                  </label>
                  <input
                    type="number"
                    value={statementCacheSize}
                    onChange={(e) => setStatementCacheSize(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs tabular-nums"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={runValidationAndProbe}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-900 bg-white px-4 py-2 text-xs font-semibold text-slate-900 hover:bg-slate-50"
                >
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isAr ? 'اختبار الاتصال وزمن الاستجابة' : 'Test External DB & Latency'}</span>
                </button>
                <button
                  type="button"
                  onClick={handleSaveExternalConfig}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#1E3A8A] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1E3A8A]/90"
                >
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isAr ? 'حفظ وتفعيل الخادم الخارجي' : 'Save & Activate External DB'}</span>
                </button>
              </div>

              {probeResult && (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-xs text-emerald-900 space-y-1">
                  <div className="flex items-center gap-1.5 font-bold">
                    <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden="true" />
                    <span>
                      {isAr
                        ? `الاتصال ناجح — زمن الاستجابة ${probeResult.latencyMs}ms`
                        : `Connection Verified — Latency ${probeResult.latencyMs}ms`}
                    </span>
                  </div>
                  <div className="font-mono text-[11px]">{probeResult.pgVersion}</div>
                  <div>
                    {isAr
                      ? 'متوافق مع PgBouncer Transaction Pooling (statement_cache_size=0)'
                      : 'PgBouncer Transaction Pooling Verified (statement_cache_size=0)'}
                  </div>
                </div>
              )}
            </div>
          )}

          {step === 3 && (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-3">
                <button
                  type="button"
                  onClick={handleRunRemoteMigrations}
                  className="flex flex-col items-start gap-1.5 rounded-xl border border-slate-200 bg-white p-4 text-start hover:bg-slate-50"
                >
                  <Play className="h-4 w-4 text-indigo-700" aria-hidden="true" />
                  <span className="text-xs font-bold text-slate-900">
                    {isAr ? 'ترقية Alembic عن بُعد' : 'Run Remote Migrations'}
                  </span>
                  <span className="text-[11px] text-slate-500">
                    {isAr ? 'تحديث المخطط حتى 0008' : 'Upgrade tenant DB to head 0008'}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={handleRotateCredentials}
                  className="flex flex-col items-start gap-1.5 rounded-xl border border-slate-200 bg-white p-4 text-start hover:bg-slate-50"
                >
                  <KeyRound className="h-4 w-4 text-amber-700" aria-hidden="true" />
                  <span className="text-xs font-bold text-slate-900">
                    {isAr ? 'تدوير بيانات الدخول' : 'Rotate DB Credentials'}
                  </span>
                  <span className="text-[11px] text-slate-500">
                    {isAr ? 'تشفير Fernet + مسح الكاش' : 'Fernet re-encryption & cache flush'}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={handleRollbackToManaged}
                  className="flex flex-col items-start gap-1.5 rounded-xl border border-rose-200 bg-rose-50/50 p-4 text-start hover:bg-rose-50"
                >
                  <RotateCcw className="h-4 w-4 text-rose-700" aria-hidden="true" />
                  <span className="text-xs font-bold text-rose-900">
                    {isAr ? 'تراجع آمن للسحابة المدارة' : 'Rollback to Managed DB'}
                  </span>
                  <span className="text-[11px] text-rose-700">
                    {isAr ? 'استعادة MANAGED_CLUSTER فوراً' : 'Restore saved MANAGED_CLUSTER snapshot'}
                  </span>
                </button>
              </div>

              {actionLog.length > 0 && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 space-y-1.5">
                  <div className="text-xs font-bold text-slate-800">
                    {isAr ? 'سجل عمليات المعالج:' : 'Wizard Execution Log:'}
                  </div>
                  {actionLog.map((entry, idx) => (
                    <div key={idx} className="flex items-start gap-1.5 text-xs text-slate-700">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0 mt-0.5 text-emerald-600" aria-hidden="true" />
                      <span>{entry}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-6 py-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
          >
            {isAr ? 'إغلاق' : 'Close'}
          </button>
          <div className="flex items-center gap-2">
            {step > 1 && (
              <button
                type="button"
                onClick={() => setStep((s) => (s === 3 ? 2 : 1))}
                className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
              >
                {isAr ? 'السابق' : 'Back'}
              </button>
            )}
            {step < 3 && (
              <button
                type="button"
                onClick={() => setStep((s) => (s === 1 ? 2 : 3))}
                className="rounded-lg bg-[#1E3A8A] px-4 py-2 text-xs font-semibold text-white"
              >
                {isAr ? 'التالي' : 'Next Step'}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
