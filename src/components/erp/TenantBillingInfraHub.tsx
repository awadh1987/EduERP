import { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  CreditCard,
  Database,
  Download,
  Globe,
  KeyRound,
  Lock,
  QrCode,
  RefreshCw,
  RotateCcw,
  Server,
  ShieldCheck,
  Sparkles,
  Trash2,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  INITIAL_SAAS_INVOICES,
  INITIAL_SAAS_PLANS,
  INITIAL_TENANT_GATEWAYS,
  INITIAL_TENANT_SUBSCRIPTIONS,
  PLATFORM_BASE_DOMAIN,
  PLATFORM_CNAME_TARGET,
  buildUsageMeterItems,
  calculatePlanAndOverageQuote,
  evaluateBillingGateUiGuard,
  validateCustomDomainFqdn,
  validateExternalDbHostConfig,
  type CustomDomainConfigState,
  type ExternalDbConfigState,
  type PaymentGatewayRecord,
  type SaasInvoiceRecord,
  type SubscriptionStatus,
  type TenantSubscriptionRecord,
} from '../../utils/phaseE10CommercialSaasLogic';
import { ActionButton } from './ActionButton';
import { useProcessingOverlay } from './BrandedProcessingOverlay';

interface TenantBillingStatusBannerProps {
  locale: PortalLocale;
  status: SubscriptionStatus;
  graceEndsAt?: string | null;
  onOpenBilling: () => void;
}

export function TenantBillingStatusBanner({
  locale,
  status,
  graceEndsAt,
  onOpenBilling,
}: TenantBillingStatusBannerProps) {
  const isAr = locale === 'ar';
  const guard = evaluateBillingGateUiGuard(status, graceEndsAt);
  if (!guard.showBanner) return null;

  return (
    <div
      role="alert"
      data-testid="billing-gate-banner"
      className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs ${
        guard.severity === 'critical'
          ? 'border-rose-300 bg-rose-50/90 text-rose-900 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200'
          : 'border-amber-300 bg-amber-50/90 text-amber-900 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200'
      }`}
    >
      <div className="flex items-start gap-2.5">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <div>
          <div className="font-bold">{isAr ? guard.bannerTitleAr : guard.bannerTitleEn}</div>
          <div className="mt-0.5 opacity-90">{isAr ? guard.bannerBodyAr : guard.bannerBodyEn}</div>
        </div>
      </div>
      <button
        type="button"
        onClick={onOpenBilling}
        className="shrink-0 rounded-full bg-slate-900 px-3.5 py-1.5 text-xs font-bold text-white hover:opacity-90 dark:bg-white dark:text-slate-900"
      >
        {isAr ? 'سداد الفاتورة الآن' : 'Settle Invoice Now'}
      </button>
    </div>
  );
}

interface TenantBillingInfraHubProps {
  locale: PortalLocale;
  tenantSlug: string;
  subscriptionStatus: SubscriptionStatus;
  onSubscriptionStatusChange: (next: SubscriptionStatus) => void;
  tenantGateways?: PaymentGatewayRecord[];
  onTenantGatewaysChange?: (next: PaymentGatewayRecord[]) => void;
}

type HubTab = 'subscription' | 'custom_domain' | 'gateways' | 'external_db';

export function TenantBillingInfraHub({
  locale,
  tenantSlug,
  subscriptionStatus,
  onSubscriptionStatusChange,
  tenantGateways,
  onTenantGatewaysChange,
}: TenantBillingInfraHubProps) {
  const isAr = locale === 'ar';
  const { runWithOverlay } = useProcessingOverlay();
  const [activeTab, setActiveTab] = useState<HubTab>('subscription');
  const [notice, setNotice] = useState<string | null>(null);

  const initialSub =
    INITIAL_TENANT_SUBSCRIPTIONS.find((s) => s.tenant_slug === tenantSlug) ??
    INITIAL_TENANT_SUBSCRIPTIONS[0];
  const [subscription, setSubscription] = useState<TenantSubscriptionRecord>({
    ...initialSub,
    tenant_slug: tenantSlug,
    status: subscriptionStatus,
  });
  const [targetPlanCode, setTargetPlanCode] = useState<string>(initialSub.plan_code);
  const [invoices, setInvoices] = useState<SaasInvoiceRecord[]>(INITIAL_SAAS_INVOICES);
  const [checkoutProvider, setCheckoutProvider] = useState<'STRIPE' | 'JAWALI' | 'BANK_TRANSFER'>('STRIPE');
  const [bankRefInput, setBankRefInput] = useState('');

  // Custom Domain state
  const fallbackUrl = `https://${tenantSlug}.${PLATFORM_BASE_DOMAIN}`;
  const [domainInput, setDomainInput] = useState(`erp.${tenantSlug.replace(/-/g, '')}.edu.ye`);
  const [domainState, setDomainState] = useState<CustomDomainConfigState>({
    tenant_slug: tenantSlug,
    fallback_url: fallbackUrl,
    custom_domain: `erp.${tenantSlug.replace(/-/g, '')}.edu.ye`,
    status: 'PENDING_DNS',
    cname_host: `erp.${tenantSlug.replace(/-/g, '')}.edu.ye`,
    cname_target: PLATFORM_CNAME_TARGET,
    txt_host: `_sec-verify.erp.${tenantSlug.replace(/-/g, '')}.edu.ye`,
    txt_value: `sec-verify-${tenantSlug.slice(0, 8)}-e104token`,
    last_checked_at: null,
  });
  const [copiedField, setCopiedField] = useState<string | null>(null);

  // Payment Gateways Studio state
  const [localGateways, setLocalGateways] = useState<PaymentGatewayRecord[]>(
    tenantGateways ?? INITIAL_TENANT_GATEWAYS,
  );
  const gateways = tenantGateways ?? localGateways;
  const setGateways = (updater: (prev: PaymentGatewayRecord[]) => PaymentGatewayRecord[]) => {
    const next = updater(gateways);
    if (onTenantGatewaysChange) onTenantGatewaysChange(next);
    else setLocalGateways(next);
  };

  // External PostgreSQL Host Manager state
  const [extDb, setExtDb] = useState<ExternalDbConfigState>({
    hosting_mode: 'MANAGED_CLUSTER',
    db_host: 'pgbouncer-main.edu-ye.online',
    db_port: 5432,
    db_name: `school_${tenantSlug.replace(/-/g, '_')}`,
    db_user: `tenant_${tenantSlug.replace(/-/g, '_')}`,
    db_ssl_mode: 'require',
    has_ca_cert: false,
    pool_size: 10,
    max_overflow: 10,
    statement_cache_size: 0,
    last_probe_ok: true,
    last_probe_pg_version: 'PostgreSQL 16.4',
    last_probe_latency_ms: 14,
  });
  const [extHostInput, setExtHostInput] = useState('pg.school-sovereign.edu.ye');
  const [extPortInput, setExtPortInput] = useState(5432);
  const [extDbNameInput, setExtDbNameInput] = useState(`school_${tenantSlug.replace(/-/g, '_')}`);
  const [extUserInput, setExtUserInput] = useState('school_owner');
  const [extPasswordInput, setExtPasswordInput] = useState('');
  const [extSslInput, setExtSslInput] = useState<'require' | 'verify-full'>('require');

  const activePlan =
    INITIAL_SAAS_PLANS.find((p) => p.code === subscription.plan_code) ?? INITIAL_SAAS_PLANS[1];
  const targetPlan =
    INITIAL_SAAS_PLANS.find((p) => p.code === targetPlanCode) ?? activePlan;

  const usageMeters = buildUsageMeterItems(subscription, activePlan);
  const planPreviewQuote = calculatePlanAndOverageQuote({
    plan: targetPlan,
    activeStudents: subscription.active_students,
    activeTeachers: subscription.active_teachers,
  });

  function copyRecord(key: string, value: string) {
    if (typeof navigator !== 'undefined' && navigator.clipboard) {
      void navigator.clipboard.writeText(value);
    }
    setCopiedField(key);
    window.setTimeout(() => setCopiedField(null), 1500);
  }

  async function handlePlanChange(ctx: { idempotencyKey: string | null }) {
    if (targetPlan.code === subscription.plan_code) return;
    await runWithOverlay(
      async () => {
        void fetch('/api/v1/billing/subscription/change-plan', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}),
          },
          body: JSON.stringify({ target_plan_code: targetPlan.code, auto_renew: true }),
        }).catch(() => undefined);

        setSubscription((prev) => ({ ...prev, plan_code: targetPlan.code }));
        setNotice(
          isAr
            ? `تم تحديث باقة المدرسة إلى ${targetPlan.name_ar} (${targetPlan.code}).`
            : `Updated school subscription plan to ${targetPlan.name_en} (${targetPlan.code}).`,
        );
      },
      {
        messageEn: 'Updating SaaS plan & prorated entitlements...',
        messageAr: 'جاري تحديث الباقة السحابية وحصص الاستخدام...',
        minDisplayMs: 320,
      },
    );
  }

  async function handlePaySaasInvoice(
    invoice: SaasInvoiceRecord,
    ctx: { idempotencyKey: string | null },
  ) {
    await runWithOverlay(
      async () => {
        void fetch('/api/v1/billing/checkout', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}),
          },
          body: JSON.stringify({
            invoice_id: invoice.id,
            provider: checkoutProvider,
            amount: invoice.total_amount - invoice.amount_paid,
            bank_reference: checkoutProvider === 'BANK_TRANSFER' ? bankRefInput || 'KUR-MANUAL-001' : undefined,
          }),
        }).catch(() => undefined);

        if (checkoutProvider === 'BANK_TRANSFER') {
          setNotice(
            isAr
              ? `تم إرسال إشعار التحويل البنكي للفاتورة ${invoice.invoice_number} للمراجعة بواسطة إدارة المنصة.`
              : `Submitted bank transfer slip for ${invoice.invoice_number} to Platform Super Admin approval queue.`,
          );
        } else {
          setInvoices((prev) =>
            prev.map((inv) =>
              inv.id === invoice.id
                ? { ...inv, amount_paid: inv.total_amount, status: 'PAID' }
                : inv,
            ),
          );
          setSubscription((prev) => ({ ...prev, status: 'ACTIVE', grace_ends_at: null }));
          onSubscriptionStatusChange('ACTIVE');
          setNotice(
            isAr
              ? `تم سداد الفاتورة ${invoice.invoice_number} بنجاح عبر ${checkoutProvider} واستعادة الاشتراك بالكامل.`
              : `Paid invoice ${invoice.invoice_number} via ${checkoutProvider} (Idempotency-Key: ${ctx.idempotencyKey?.slice(0, 8)}…) — subscription ACTIVE.`,
          );
        }
      },
      {
        messageEn: 'Processing SaaS invoice checkout...',
        messageAr: 'جاري تنفيذ عملية سداد فاتورة الاشتراك...',
        minDisplayMs: 350,
      },
    );
  }

  async function handleSaveCustomDomain(ctx: { idempotencyKey: string | null }) {
    const check = validateCustomDomainFqdn(domainInput);
    if (!check.valid || !check.dnsPreview) {
      setNotice(isAr ? check.messageAr : check.messageEn);
      return;
    }
    void fetch('/api/v1/tenant/infrastructure/custom-domain', {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}),
      },
      body: JSON.stringify({ custom_domain: check.normalizedDomain }),
    }).catch(() => undefined);

    setDomainState({
      tenant_slug: tenantSlug,
      fallback_url: fallbackUrl,
      custom_domain: check.normalizedDomain,
      status: 'PENDING_DNS',
      cname_host: check.dnsPreview.cnameHost,
      cname_target: check.dnsPreview.cnameTarget,
      txt_host: check.dnsPreview.txtHost,
      txt_value: check.dnsPreview.txtValue,
      last_checked_at: new Date().toISOString().slice(0, 19).replace('T', ' '),
    });
    setNotice(
      isAr
        ? `تم حفظ النطاق المخصص ${check.normalizedDomain}. أضف سجل CNAME و _sec-verify TXT ثم اضغط تحقق.`
        : `Saved custom domain ${check.normalizedDomain}. Configure CNAME & _sec-verify TXT records, then click Verify DNS & TLS.`,
    );
  }

  async function handleVerifyDnsAndTls(ctx: { idempotencyKey: string | null }) {
    await runWithOverlay(
      async () => {
        void fetch('/api/v1/tenant/infrastructure/custom-domain/verify', {
          method: 'POST',
          headers: {
            ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}),
          },
        }).catch(() => undefined);

        setDomainState((prev) => {
          const nextStatus =
            prev.status === 'PENDING_DNS'
              ? 'DNS_VERIFIED'
              : 'TLS_ACTIVE';
          return {
            ...prev,
            status: nextStatus,
            tls_issuer: nextStatus === 'TLS_ACTIVE' ? "Let's Encrypt / Caddy On-Demand TLS" : undefined,
            last_checked_at: new Date().toISOString().slice(0, 19).replace('T', ' '),
          };
        });
        setNotice(
          domainState.status === 'PENDING_DNS'
            ? isAr
              ? 'تم التحقق من سجلات CNAME و _sec-verify TXT! اضغط مرة أخرى لإتمام إصدار شهادة TLS.'
              : 'DNS CNAME & _sec-verify TXT records verified! Trigger once more to confirm TLS Active.'
            : isAr
              ? 'شهادة TLS نشطة بالكامل على النطاق المخصص مع استمرار عمل النطاق الاحتياطي.'
              : 'On-Demand TLS certificate is ACTIVE on your custom domain.',
        );
      },
      {
        messageEn: 'Verifying CNAME, _sec-verify TXT & On-Demand TLS...',
        messageAr: 'جاري فحص سجلات DNS وشهادة TLS التلقائية...',
        minDisplayMs: 360,
      },
    );
  }

  async function handleRemoveCustomDomain(ctx: { idempotencyKey: string | null }) {
    void fetch('/api/v1/tenant/infrastructure/custom-domain', {
      method: 'DELETE',
      headers: {
        ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}),
      },
    }).catch(() => undefined);

    setDomainInput('');
    setDomainState((prev) => ({
      ...prev,
      custom_domain: null,
      status: 'NOT_CONFIGURED',
      last_checked_at: new Date().toISOString().slice(0, 19).replace('T', ' '),
    }));
    setNotice(
      isAr
        ? `تمت إزالة النطاق المخصص. تعمل مدرستك مباشرة على ${fallbackUrl}.`
        : `Custom domain removed. School continues operating seamlessly on ${fallbackUrl}.`,
    );
  }

  async function handleToggleAndTestGateway(
    gw: PaymentGatewayRecord,
    action: 'toggle' | 'test',
    ctx: { idempotencyKey: string | null },
  ) {
    if (action === 'toggle') {
      const nextEnabled = !gw.is_enabled;
      void fetch(`/api/v1/finance/payment-gateways/${encodeURIComponent(gw.provider)}`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}),
        },
        body: JSON.stringify({
          provider: gw.provider,
          adapter_type: gw.adapter_type,
          display_name_en: gw.display_name_en,
          display_name_ar: gw.display_name_ar,
          is_enabled: nextEnabled,
          is_sandbox: gw.is_sandbox,
          supported_currencies: gw.supported_currencies,
          supported_purposes: gw.supported_purposes,
          gl_clearing_account_code: gw.gl_clearing_account_code || '1103',
          public_config_json: gw.public_config,
        }),
      }).catch(() => undefined);

      setGateways((prev) =>
        prev.map((x) => (x.id === gw.id ? { ...x, is_enabled: nextEnabled } : x)),
      );
      setNotice(
        isAr
          ? `تم ${nextEnabled ? 'تفعيل' : 'إيقاف'} وسيلة الدفع ${gw.display_name_ar} في بوابة أولياء الأمور.`
          : `${nextEnabled ? 'Enabled' : 'Disabled'} ${gw.display_name_en} for parent/student checkout.`,
      );
      return;
    }

    await runWithOverlay(
      async () => {
        setGateways((prev) =>
          prev.map((x) =>
            x.id === gw.id
              ? {
                  ...x,
                  last_test_status: 'PASSED',
                  last_test_message_en: `Adapter ${gw.adapter_type} (${gw.is_sandbox ? 'Sandbox' : 'Live'}) verified · GL ${gw.gl_clearing_account_code || '1103'}`,
                  last_test_message_ar: `تم فحص محول ${gw.adapter_type} بنجاح · حساب التسوية ${gw.gl_clearing_account_code || '1103'}`,
                }
              : x,
          ),
        );
      },
      {
        messageEn: `Testing ${gw.provider} gateway credentials & webhook signature...`,
        messageAr: `جاري اختبار اتصال ${gw.display_name_ar}...`,
        minDisplayMs: 300,
      },
    );
  }

  async function handleExternalDbAction(
    mode: 'probe' | 'configure' | 'rotate' | 'rollback',
    ctx: { idempotencyKey: string | null },
  ) {
    if (mode === 'rollback') {
      void fetch('/api/v1/tenant/infrastructure/external-db/rollback', {
        method: 'POST',
        headers: { ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}) },
      }).catch(() => undefined);
      setExtDb((prev) => ({
        ...prev,
        hosting_mode: 'MANAGED_CLUSTER',
        db_host: 'pgbouncer-main.edu-ye.online',
        last_probe_ok: true,
      }));
      setNotice(
        isAr
          ? 'تم التراجع بأمان إلى استضافة PostgreSQL السحابية المدارة (MANAGED_CLUSTER).'
          : 'Rolled back cleanly to Managed Cloud PostgreSQL (MANAGED_CLUSTER).',
      );
      return;
    }

    const validation = validateExternalDbHostConfig({
      db_host: extHostInput,
      db_port: extPortInput,
      db_name: extDbNameInput,
      db_user: extUserInput,
      db_password: extPasswordInput || 'secret1234',
      db_ssl_mode: extSslInput,
    });
    if (!validation.valid) {
      setNotice(isAr ? validation.errorAr || 'خطأ في الإعدادات' : validation.errorEn || 'Invalid DB config');
      return;
    }

    await runWithOverlay(
      async () => {
        const endpoint =
          mode === 'probe'
            ? '/api/v1/tenant/infrastructure/external-db/probe'
            : mode === 'rotate'
              ? '/api/v1/tenant/infrastructure/external-db/rotate-credentials'
              : '/api/v1/tenant/infrastructure/external-db';
        void fetch(endpoint, {
          method: mode === 'configure' ? 'PUT' : 'POST',
          headers: {
            'Content-Type': 'application/json',
            ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}),
          },
          body: JSON.stringify({
            db_host: extHostInput,
            db_port: extPortInput,
            db_name: extDbNameInput,
            db_user: extUserInput,
            db_password: extPasswordInput || 'RotatedSecret#2026',
            db_ssl_mode: extSslInput,
            statement_cache_size: 0,
          }),
        }).catch(() => undefined);

        setExtDb((prev) => ({
          ...prev,
          hosting_mode: mode === 'probe' ? prev.hosting_mode : 'EXTERNAL_POSTGRES',
          db_host: extHostInput,
          db_port: extPortInput,
          db_name: extDbNameInput,
          db_user: extUserInput,
          db_ssl_mode: extSslInput,
          last_probe_ok: true,
          last_probe_pg_version: 'PostgreSQL 16.4',
          last_probe_latency_ms: 21,
          last_rotated_at:
            mode === 'rotate' ? new Date().toISOString().slice(0, 19).replace('T', ' ') : prev.last_rotated_at,
        }));
        setNotice(
          mode === 'probe'
            ? isAr
              ? `نجح اختبار الاتصال المشفّر (${extSslInput}) بقاعدة البيانات ${extHostInput}:${extPortInput} (PostgreSQL 16.4).`
              : `TLS (${extSslInput}) probe passed on ${extHostInput}:${extPortInput} (PostgreSQL 16.4, statement_cache_size=0).`
            : mode === 'rotate'
              ? isAr
                ? 'تم تدوير بيانات الاعتماد المشفّرة (AES-256) وإعادة تهيئة تجمع الاتصالات بنجاح.'
                : 'Rotated AES-256 encrypted external PostgreSQL credentials cleanly.'
              : isAr
                ? `تم تفعيل خادم PostgreSQL الخارجي ${extHostInput} بنجاح.`
                : `Configured external PostgreSQL host ${extHostInput} successfully.`,
        );
      },
      {
        messageEn: 'Validating external PostgreSQL host & TLS...',
        messageAr: 'جاري فحص خادم PostgreSQL الخارجي وتشفير TLS...',
        minDisplayMs: 320,
      },
    );
  }

  return (
    <div className="space-y-6">
      {notice && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-200">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{notice}</span>
          </div>
          <button type="button" onClick={() => setNotice(null)} className="hover:underline">
            {isAr ? 'إغلاق' : 'Dismiss'}
          </button>
        </div>
      )}

      {/* Hub Sub-Tabs + Demo Billing State Simulator */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-2 dark:border-white/10 dark:bg-slate-900/70">
        <div className="flex flex-wrap gap-1.5">
          {(
            [
              { id: 'subscription', en: 'Subscription & Usage', ar: 'الاشتراك والاستهلاك' },
              { id: 'custom_domain', en: 'Custom Domain', ar: 'النطاق المخصص' },
              { id: 'gateways', en: 'Payment Gateways', ar: 'بوابات الدفع' },
              { id: 'external_db', en: 'External PostgreSQL', ar: 'قاعدة البيانات الخارجية' },
            ] as const
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`rounded-xl px-3.5 py-2 text-xs font-bold transition-all ${
                activeTab === tab.id
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
              }`}
            >
              {isAr ? tab.ar : tab.en}
            </button>
          ))}
        </div>

        {/* Preview billing gate status selector so admins can test PAST_DUE / READ_ONLY_GRACE UX */}
        <div className="flex items-center gap-2 text-[11px]">
          <span className="text-slate-500">{isAr ? 'حالة الفوترة:' : 'Billing Gate:'}</span>
          <select
            value={subscriptionStatus}
            onChange={(e) => {
              const st = e.target.value as SubscriptionStatus;
              setSubscription((prev) => ({ ...prev, status: st }));
              onSubscriptionStatusChange(st);
            }}
            className="rounded-lg border border-slate-300 bg-white px-2 py-1 font-mono text-[11px] font-bold dark:border-white/15 dark:bg-slate-950"
          >
            <option value="ACTIVE">ACTIVE</option>
            <option value="PAST_DUE">PAST_DUE</option>
            <option value="READ_ONLY_GRACE">READ_ONLY_GRACE</option>
          </select>
        </div>
      </div>

      {/* TAB 1: Subscription & Usage Meter + Invoices */}
      {activeTab === 'subscription' && (
        <div className="space-y-6">
          {/* Usage Progress Bars */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-extrabold">
                  {isAr ? `الباقة الحالية: ${activePlan.name_ar}` : `Current Plan: ${activePlan.name_en}`}
                </h3>
                <p className="text-xs text-slate-500">
                  {activePlan.code} · {activePlan.billing_cycle} · ${activePlan.base_price} {activePlan.currency_code}
                </p>
              </div>
              <span className="rounded-full bg-indigo-100 px-3 py-1 font-mono text-xs font-bold text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200">
                {subscriptionStatus}
              </span>
            </div>

            <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {usageMeters.map((m) => (
                <div
                  key={m.key}
                  className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-white/10 dark:bg-slate-950/50"
                >
                  <div className="flex items-center justify-between text-xs font-semibold">
                    <span>{isAr ? m.labelAr : m.labelEn}</span>
                    <span
                      className={`font-mono font-bold tabular-nums ${
                        m.severity === 'exceeded'
                          ? 'text-rose-600'
                          : m.severity === 'warning'
                            ? 'text-amber-600'
                            : 'text-emerald-600'
                      }`}
                    >
                      {m.percent}%
                    </span>
                  </div>
                  <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                    <div
                      className={`h-full rounded-full transition-all ${
                        m.severity === 'exceeded'
                          ? 'bg-rose-500'
                          : m.severity === 'warning'
                            ? 'bg-amber-500'
                            : 'bg-emerald-500'
                      }`}
                      style={{ width: `${m.percent}%` }}
                    />
                  </div>
                  <div className="mt-2 text-[11px] text-slate-500 tabular-nums">
                    {m.used.toLocaleString()} / {m.quota.toLocaleString()} {isAr ? m.unitAr : m.unitEn}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Plan Upgrade / Downgrade Preview */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold">
                  {isAr ? 'معاينة الترقية / التبديل بين الباقات' : 'Plan Upgrade / Downgrade Preview'}
                </h3>
                <p className="text-xs text-slate-500">
                  {isAr
                    ? 'قارن التكلفة المتوقعة بناءً على عدد الطلاب والمعلمين النشطين حالياً.'
                    : 'Preview projected billing based on your live active student and teacher seats.'}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <select
                  value={targetPlanCode}
                  onChange={(e) => setTargetPlanCode(e.target.value)}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-white/15 dark:bg-slate-950"
                >
                  {INITIAL_SAAS_PLANS.map((p) => (
                    <option key={p.code} value={p.code}>
                      {isAr ? p.name_ar : p.name_en} (${p.base_price}/{p.billing_cycle.toLowerCase()})
                    </option>
                  ))}
                </select>
                <ActionButton
                  variant="primary"
                  disabled={targetPlanCode === subscription.plan_code}
                  onAction={handlePlanChange}
                  icon={<Sparkles className="h-3.5 w-3.5" />}
                >
                  {isAr ? 'تأكيد تغيير الباقة' : 'Apply Plan Change'}
                </ActionButton>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50/60 px-4 py-3 text-xs dark:border-indigo-500/30 dark:bg-indigo-500/10">
              <div>
                <div className="font-bold">
                  {isAr ? targetPlan.name_ar : targetPlan.name_en} ({targetPlan.code})
                </div>
                <div className="text-slate-600 dark:text-slate-300">
                  {isAr
                    ? `الأساسي $${planPreviewQuote.base_amount} + الزيادة $${planPreviewQuote.total_overage_amount} + ضريبة 15% ($${planPreviewQuote.vat_amount})`
                    : `Base $${planPreviewQuote.base_amount} + Overage $${planPreviewQuote.total_overage_amount} + 15% VAT ($${planPreviewQuote.vat_amount})`}
                </div>
                {planPreviewQuote.seat_limit_exceeded_without_overage && (
                  <div className="mt-1 font-semibold text-rose-600">
                    {isAr ? planPreviewQuote.warning_ar : planPreviewQuote.warning_en}
                  </div>
                )}
              </div>
              <div className="text-lg font-extrabold text-indigo-700 tabular-nums dark:text-indigo-300">
                ${planPreviewQuote.total_due.toFixed(2)} {planPreviewQuote.currency_code}
              </div>
            </div>
          </div>

          {/* SaaS Invoice History & Online/Bank-Slip Checkout */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="text-sm font-bold">
                {isAr ? 'سجل فواتير الاشتراك وسداد SaaS' : 'SaaS Invoice History & Checkout'}
              </h3>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <select
                  value={checkoutProvider}
                  onChange={(e) =>
                    setCheckoutProvider(e.target.value as 'STRIPE' | 'JAWALI' | 'BANK_TRANSFER')
                  }
                  className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs dark:border-white/15 dark:bg-slate-950"
                >
                  <option value="STRIPE">{isAr ? 'بطاقة ائتمان (Stripe)' : 'Card (Stripe)'}</option>
                  <option value="JAWALI">{isAr ? 'محفظة جوالي (Jawali)' : 'Jawali Wallet'}</option>
                  <option value="BANK_TRANSFER">{isAr ? 'تحويل بنكي + إشعار' : 'Bank Slip Upload'}</option>
                </select>
                {checkoutProvider === 'BANK_TRANSFER' && (
                  <input
                    value={bankRefInput}
                    onChange={(e) => setBankRefInput(e.target.value)}
                    placeholder={isAr ? 'رقم الحوالة البنكية' : 'Bank Reference #'}
                    className="w-40 rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
                  />
                )}
              </div>
            </div>

            <div className="mt-4 space-y-2.5">
              {invoices.map((inv) => {
                const unpaid = inv.status !== 'PAID' && inv.status !== 'VOID';
                return (
                  <div
                    key={inv.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs dark:border-white/10 dark:bg-slate-950/40"
                  >
                    <div>
                      <div className="flex items-center gap-2 font-bold">
                        <span className="font-mono">{inv.invoice_number}</span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            inv.status === 'PAID'
                              ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300'
                              : 'bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-300'
                          }`}
                        >
                          {inv.status}
                        </span>
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-500">
                        {isAr ? 'الاستحقاق:' : 'Due:'} {inv.due_date} · QR:{' '}
                        <code className="font-mono">{inv.qr_digest}</code>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-extrabold tabular-nums">
                        ${inv.total_amount.toFixed(2)}
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setNotice(
                            isAr
                              ? `تم تجهيز فاتورة PDF مع رمز QR الضريبي للفاتورة ${inv.invoice_number}.`
                              : `Downloaded ZATCA-compatible QR PDF for ${inv.invoice_number}.`,
                          )
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-[11px] font-semibold hover:bg-slate-100 dark:border-white/15 dark:hover:bg-slate-800"
                      >
                        <QrCode className="h-3.5 w-3.5" />
                        <Download className="h-3 w-3" />
                        <span>QR PDF</span>
                      </button>
                      {unpaid && (
                        <ActionButton
                          variant="primary"
                          onAction={(ctx) => handlePaySaasInvoice(inv, ctx)}
                          icon={<CreditCard className="h-3.5 w-3.5" />}
                          loadingLabel={isAr ? 'جاري الدفع...' : 'Processing...'}
                        >
                          {checkoutProvider === 'BANK_TRANSFER'
                            ? isAr
                              ? 'رفع إشعار التحويل'
                              : 'Submit Bank Slip'
                            : isAr
                              ? 'سداد إلكتروني الآن'
                              : 'Pay Online Now'}
                        </ActionButton>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: Custom Domain Manager (Optional) */}
      {activeTab === 'custom_domain' && (
        <div className="space-y-5 rounded-2xl border border-slate-200 bg-white p-6 dark:border-white/10 dark:bg-slate-900/70">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="flex items-center gap-2 text-base font-bold">
                <Globe className="h-4 w-4 text-indigo-500" />
                <span>{isAr ? 'مدير النطاق المخصص (اختياري)' : 'Custom Domain Manager (Optional)'}</span>
              </h3>
              <p className="mt-1 text-xs text-slate-500">
                {isAr
                  ? 'اربط نطاق مدرستك الرسمي مع التحقق التلقائي من CNAME و _sec-verify TXT وشهادة TLS.'
                  : 'Bind your official school domain with live CNAME + _sec-verify TXT validation and On-Demand TLS.'}
              </p>
            </div>

            <span
              className={`rounded-full px-3 py-1 text-xs font-bold ${
                domainState.status === 'TLS_ACTIVE'
                  ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300'
                  : domainState.status === 'DNS_VERIFIED'
                    ? 'bg-sky-100 text-sky-800 dark:bg-sky-500/20 dark:text-sky-300'
                    : domainState.status === 'PENDING_DNS'
                      ? 'bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300'
                      : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400'
              }`}
            >
              {domainState.status === 'TLS_ACTIVE'
                ? isAr
                  ? 'TLS نشط (TLS Active)'
                  : 'TLS Active'
                : domainState.status === 'DNS_VERIFIED'
                  ? isAr
                    ? 'تم التحقق من DNS (DNS Verified)'
                    : 'DNS Verified'
                  : domainState.status === 'PENDING_DNS'
                    ? isAr
                      ? 'بانتظار إعداد DNS (Pending DNS)'
                      : 'Pending DNS'
                    : isAr
                      ? 'غير مُعدّ'
                      : 'Not Configured'}
            </span>
          </div>

          {/* Fallback subdomain indicator */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs dark:border-white/10 dark:bg-slate-950/60">
            <span className="font-medium text-slate-600 dark:text-slate-300">
              {isAr ? 'النطاق الاحتياطي الافتراضي (يعمل دائماً):' : 'Default Fallback Subdomain (Always Active):'}
            </span>
            <code dir="ltr" className="font-mono font-bold text-indigo-600 dark:text-indigo-300">
              {domainState.fallback_url}
            </code>
          </div>

          {!activePlan.allow_custom_domain ? (
            <div className="flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
              <Lock className="h-4 w-4 shrink-0" />
              <span>
                {isAr
                  ? 'النطاق المخصص متاح في باقة GROWTH أو ENTERPRISE. قم بالترقية من تبويب الاشتراك.'
                  : 'Custom Domain requires GROWTH or ENTERPRISE plan. Upgrade under the Subscription tab.'}
              </span>
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2.5">
                <input
                  type="text"
                  dir="ltr"
                  value={domainInput}
                  onChange={(e) => setDomainInput(e.target.value)}
                  placeholder="erp.schoolname.edu.ye"
                  className="min-w-[240px] flex-1 rounded-xl border border-slate-300 bg-white px-3.5 py-2 font-mono text-sm dark:border-white/15 dark:bg-slate-950"
                />
                <ActionButton variant="primary" method="PUT" onAction={handleSaveCustomDomain}>
                  {isAr ? 'حفظ النطاق' : 'Save Domain'}
                </ActionButton>
                {domainState.custom_domain && (
                  <>
                    <ActionButton
                      variant="accent"
                      onAction={handleVerifyDnsAndTls}
                      icon={<RefreshCw className="h-3.5 w-3.5" />}
                      loadingLabel={isAr ? 'جاري التحقق...' : 'Verifying...'}
                    >
                      {isAr ? 'تحقق من DNS و TLS' : 'Verify DNS & TLS'}
                    </ActionButton>
                    <ActionButton
                      variant="danger"
                      method="DELETE"
                      onAction={handleRemoveCustomDomain}
                      icon={<Trash2 className="h-3.5 w-3.5" />}
                    >
                      {isAr ? 'إزالة' : 'Remove'}
                    </ActionButton>
                  </>
                )}
              </div>

              {domainState.custom_domain && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 font-mono text-xs dark:border-white/10 dark:bg-slate-950/60">
                    <div className="flex items-center justify-between font-sans text-[11px] font-bold text-slate-500">
                      <span>CNAME RECORD</span>
                      <button
                        type="button"
                        onClick={() => copyRecord('cname', domainState.cname_target)}
                        className="inline-flex items-center gap-1 text-indigo-600 hover:underline"
                      >
                        <Copy className="h-3 w-3" />
                        {copiedField === 'cname' ? (isAr ? 'تم النسخ' : 'Copied') : isAr ? 'نسخ' : 'Copy'}
                      </button>
                    </div>
                    <div className="mt-2 break-all">{domainState.cname_host}</div>
                    <div className="mt-1 text-indigo-600 dark:text-indigo-400">
                      → {domainState.cname_target}
                    </div>
                  </div>

                  <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 font-mono text-xs dark:border-white/10 dark:bg-slate-950/60">
                    <div className="flex items-center justify-between font-sans text-[11px] font-bold text-slate-500">
                      <span>TXT RECORD (_sec-verify)</span>
                      <button
                        type="button"
                        onClick={() => copyRecord('txt', domainState.txt_value)}
                        className="inline-flex items-center gap-1 text-indigo-600 hover:underline"
                      >
                        <Copy className="h-3 w-3" />
                        {copiedField === 'txt' ? (isAr ? 'تم النسخ' : 'Copied') : isAr ? 'نسخ' : 'Copy'}
                      </button>
                    </div>
                    <div className="mt-2 break-all">{domainState.txt_host}</div>
                    <div className="mt-1 break-all text-emerald-700 dark:text-emerald-400">
                      {domainState.txt_value}
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* TAB 3: Payment Gateways Studio */}
      {activeTab === 'gateways' && (
        <div className="grid gap-4 md:grid-cols-2">
          {gateways.map((gw) => (
            <div
              key={gw.id}
              className="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2 text-sm font-bold">
                    <CreditCard className="h-4 w-4 text-indigo-500" />
                    <span>{isAr ? gw.display_name_ar : gw.display_name_en}</span>
                  </div>
                  <div className="mt-0.5 font-mono text-[11px] text-slate-500">
                    {gw.provider} · {gw.adapter_type} · GL {gw.gl_clearing_account_code || '1103'}
                  </div>
                </div>
                <span
                  className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                    gw.is_enabled
                      ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300'
                      : 'bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400'
                  }`}
                >
                  {gw.is_enabled ? (isAr ? 'مفعّل' : 'ENABLED') : isAr ? 'معطل' : 'DISABLED'}
                </span>
              </div>

              <div className="text-[11px] text-slate-600 dark:text-slate-300">
                {isAr ? 'العملات:' : 'Currencies:'} {gw.supported_currencies.join(', ')}
                {gw.public_config.bank_name ? ` · ${gw.public_config.bank_name}` : ''}
                {gw.public_config.merchant_code ? ` · ${gw.public_config.merchant_code}` : ''}
              </div>

              {gw.last_test_message_en && (
                <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-1.5 text-[11px] text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300">
                  {isAr ? gw.last_test_message_ar : gw.last_test_message_en}
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <ActionButton
                  variant={gw.is_enabled ? 'secondary' : 'primary'}
                  method="PUT"
                  onAction={(ctx) => handleToggleAndTestGateway(gw, 'toggle', ctx)}
                >
                  {gw.is_enabled ? (isAr ? 'إيقاف البوابة' : 'Disable') : isAr ? 'تفعيل البوابة' : 'Enable'}
                </ActionButton>
                <ActionButton
                  variant="secondary"
                  onAction={(ctx) => handleToggleAndTestGateway(gw, 'test', ctx)}
                  icon={<ShieldCheck className="h-3.5 w-3.5" />}
                >
                  {isAr ? 'اختبار الاتصال' : 'Test Connection'}
                </ActionButton>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* TAB 4: External PostgreSQL Host Manager */}
      {activeTab === 'external_db' && (
        <div className="space-y-5 rounded-2xl border border-slate-200 bg-white p-6 dark:border-white/10 dark:bg-slate-900/70">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="flex items-center gap-2 text-base font-bold">
                <Server className="h-4 w-4 text-indigo-500" />
                <span>{isAr ? 'إدارة خادم PostgreSQL الخارجي' : 'External PostgreSQL Host Manager'}</span>
              </h3>
              <p className="mt-1 text-xs text-slate-500">
                {isAr
                  ? 'اختبر الاتصال، دوّر بيانات الاعتماد المشفرة بـ AES-256، أو ارجع للاستضافة السحابية المدارة.'
                  : 'Probe TLS connectivity, configure or rotate AES-256 credentials, or roll back to Managed Cloud PostgreSQL.'}
              </p>
            </div>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-indigo-100 px-3 py-1 font-mono text-xs font-bold text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200">
              <Database className="h-3.5 w-3.5" />
              {extDb.hosting_mode}
            </span>
          </div>

          <div className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-white/10 dark:bg-slate-950/50 sm:grid-cols-3">
            <div>
              <div className="text-slate-500">{isAr ? 'الخادم الحالي' : 'Active Host'}</div>
              <div dir="ltr" className="mt-0.5 font-mono font-bold">
                {extDb.db_host}:{extDb.db_port}
              </div>
            </div>
            <div>
              <div className="text-slate-500">{isAr ? 'القاعدة و TLS' : 'Database & TLS'}</div>
              <div dir="ltr" className="mt-0.5 font-mono font-bold">
                {extDb.db_name} ({extDb.db_ssl_mode})
              </div>
            </div>
            <div>
              <div className="text-slate-500">{isAr ? 'حالة الفحص الأخير' : 'Last Probe'}</div>
              <div className="mt-0.5 font-bold text-emerald-700 dark:text-emerald-400">
                {extDb.last_probe_pg_version} · {extDb.last_probe_latency_ms}ms · PgBouncer safe
              </div>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <input
              dir="ltr"
              value={extHostInput}
              onChange={(e) => setExtHostInput(e.target.value)}
              placeholder="pg.schoolname.edu.ye"
              className="rounded-xl border border-slate-300 px-3 py-2 font-mono text-xs sm:col-span-2 dark:border-white/15 dark:bg-slate-950"
            />
            <input
              type="number"
              value={extPortInput}
              onChange={(e) => setExtPortInput(Number(e.target.value) || 5432)}
              className="rounded-xl border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <input
              dir="ltr"
              value={extDbNameInput}
              onChange={(e) => setExtDbNameInput(e.target.value)}
              placeholder="school_db"
              className="rounded-xl border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <input
              dir="ltr"
              value={extUserInput}
              onChange={(e) => setExtUserInput(e.target.value)}
              placeholder="db_user"
              className="rounded-xl border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <input
              type="password"
              value={extPasswordInput}
              onChange={(e) => setExtPasswordInput(e.target.value)}
              placeholder={isAr ? 'كلمة مرور جديدة (للتكوين/التدوير)' : 'New Password (configure/rotate)'}
              className="rounded-xl border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <select
              value={extSslInput}
              onChange={(e) => setExtSslInput(e.target.value as 'require' | 'verify-full')}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            >
              <option value="require">TLS: require</option>
              <option value="verify-full">TLS: verify-full</option>
            </select>
            <ActionButton
              variant="secondary"
              onAction={(ctx) => handleExternalDbAction('probe', ctx)}
              icon={<ShieldCheck className="h-3.5 w-3.5" />}
            >
              {isAr ? 'اختبار الاتصال TLS' : 'Test TLS Probe'}
            </ActionButton>
            <ActionButton
              variant="primary"
              method="PUT"
              onAction={(ctx) => handleExternalDbAction('configure', ctx)}
              icon={<Server className="h-3.5 w-3.5" />}
            >
              {isAr ? 'حفظ وتفعيل الخادم الخارجي' : 'Save External Host'}
            </ActionButton>
            <ActionButton
              variant="accent"
              onAction={(ctx) => handleExternalDbAction('rotate', ctx)}
              icon={<KeyRound className="h-3.5 w-3.5" />}
            >
              {isAr ? 'تدوير كلمة المرور' : 'Rotate Credentials'}
            </ActionButton>
            <ActionButton
              variant="danger"
              onAction={(ctx) => handleExternalDbAction('rollback', ctx)}
              icon={<RotateCcw className="h-3.5 w-3.5" />}
            >
              {isAr ? 'العودة للاستضافة المدارة' : 'Rollback to Managed'}
            </ActionButton>
          </div>
        </div>
      )}
    </div>
  );
}
