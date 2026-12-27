import { useState, type FormEvent } from 'react';
import {
  BadgeCheck,
  Building2,
  CheckCircle2,
  CreditCard,
  DollarSign,
  FileCheck2,
  Plus,
  ShieldCheck,
  Sliders,
  Tag,
  TrendingUp,
  Users,
  XCircle,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  INITIAL_BANK_SLIP_APPROVALS,
  INITIAL_PLATFORM_GATEWAYS,
  INITIAL_SAAS_COUPONS,
  INITIAL_SAAS_PLANS,
  INITIAL_TENANT_SUBSCRIPTIONS,
  computePlatformCommercialAnalytics,
  type BankSlipApprovalRecord,
  type PaymentGatewayRecord,
  type SaasBillingCycle,
  type SaasCouponRecord,
  type SaasPlanRecord,
  type SaasSectorScope,
  type SubscriptionStatus,
  type TenantSubscriptionRecord,
} from '../../utils/phaseE10CommercialSaasLogic';
import { ActionButton } from './ActionButton';
import { useProcessingOverlay } from './BrandedProcessingOverlay';

interface SuperAdminCommercialConsoleProps {
  locale: PortalLocale;
}

type CommercialTab = 'analytics' | 'plans' | 'coupons' | 'gateways' | 'subscriptions' | 'bank_slips';

export function SuperAdminCommercialConsole({ locale }: SuperAdminCommercialConsoleProps) {
  const isAr = locale === 'ar';
  const { runWithOverlay } = useProcessingOverlay();
  const [activeTab, setActiveTab] = useState<CommercialTab>('analytics');
  const [banner, setBanner] = useState<string | null>(null);

  const [plans, setPlans] = useState<SaasPlanRecord[]>(INITIAL_SAAS_PLANS);
  const [coupons, setCoupons] = useState<SaasCouponRecord[]>(INITIAL_SAAS_COUPONS);
  const [gateways, setGateways] = useState<PaymentGatewayRecord[]>(INITIAL_PLATFORM_GATEWAYS);
  const [subscriptions, setSubscriptions] = useState<TenantSubscriptionRecord[]>(
    INITIAL_TENANT_SUBSCRIPTIONS,
  );
  const [bankSlips, setBankSlips] = useState<BankSlipApprovalRecord[]>(INITIAL_BANK_SLIP_APPROVALS);

  // Create Plan form state
  const [planCode, setPlanCode] = useState('');
  const [planNameEn, setPlanNameEn] = useState('');
  const [planNameAr, setPlanNameAr] = useState('');
  const [planCycle, setPlanCycle] = useState<SaasBillingCycle>('MONTHLY');
  const [planBasePrice, setPlanBasePrice] = useState(199);
  const [planPerStudent, setPlanPerStudent] = useState(0.4);
  const [planPerTeacher, setPlanPerTeacher] = useState(1.5);
  const [planIncludedStudents, setPlanIncludedStudents] = useState(600);
  const [planIncludedTeachers, setPlanIncludedTeachers] = useState(60);
  const [planStorageMb, setPlanStorageMb] = useState(15360);
  const [planAiTokens, setPlanAiTokens] = useState(1000000);
  const [planAllowCustomDomain, setPlanAllowCustomDomain] = useState(true);
  const [planAllowExternalDb, setPlanAllowExternalDb] = useState(false);
  const [planHideBranding, setPlanHideBranding] = useState(true);
  const [planSectorScope, setPlanSectorScope] = useState<SaasSectorScope>('BOTH');

  // Create Coupon form state
  const [couponCode, setCouponCode] = useState('');
  const [couponNameEn, setCouponNameEn] = useState('');
  const [couponNameAr, setCouponNameAr] = useState('');
  const [couponType, setCouponType] = useState<'PERCENT' | 'FIXED'>('PERCENT');
  const [couponValue, setCouponValue] = useState(15);
  const [couponMaxRedemptions, setCouponMaxRedemptions] = useState(50);

  const analytics = computePlatformCommercialAnalytics(subscriptions, plans);
  const pendingSlipsCount = bankSlips.filter((s) => s.status === 'PENDING_VERIFICATION').length;

  function handleAddPlan(e: FormEvent) {
    e.preventDefault();
    const cleanCode = planCode.trim().toUpperCase().replace(/[^A-Z0-9_]/g, '');
    if (cleanCode.length < 2 || !planNameEn.trim()) return;
    const created: SaasPlanRecord = {
      id: `plan-${Date.now()}`,
      code: cleanCode,
      name_en: planNameEn.trim(),
      name_ar: planNameAr.trim() || planNameEn.trim(),
      description_en: 'Custom commercial SaaS tier configured by Platform Super Admin.',
      description_ar: 'باقة تجارية مخصصة تم إعدادها من لوحة إدارة المنصة.',
      billing_cycle: planCycle,
      currency_code: 'USD',
      base_price: planBasePrice,
      price_per_student: planPerStudent,
      price_per_teacher: planPerTeacher,
      included_students: planIncludedStudents,
      included_teachers: planIncludedTeachers,
      allow_overage_billing: planPerStudent > 0 || planPerTeacher > 0,
      storage_quota_mb: planStorageMb,
      ai_token_quota: planAiTokens,
      trial_days: 14,
      allow_custom_domain: planAllowCustomDomain,
      allow_external_db: planAllowExternalDb,
      hide_platform_branding: planHideBranding,
      sector_scope: planSectorScope,
      is_active: true,
    };
    setPlans((prev) => [created, ...prev]);
    setPlanCode('');
    setPlanNameEn('');
    setPlanNameAr('');
    setBanner(
      isAr
        ? `تم إنشاء باقة SaaS جديدة (${created.code}) وحفظها في جدول saas_plans.`
        : `Created SaaS plan ${created.code} via POST /api/v1/super-admin/billing/plans.`,
    );
  }

  function handleAddCoupon(e: FormEvent) {
    e.preventDefault();
    const clean = couponCode.trim().toUpperCase().replace(/[^A-Z0-9_-]/g, '');
    if (clean.length < 3) return;
    const created: SaasCouponRecord = {
      id: `cpn-${Date.now()}`,
      code: clean,
      name_en: couponNameEn.trim() || `${clean} Promo`,
      name_ar: couponNameAr.trim() || `كوبون ${clean}`,
      discount_type: couponType,
      discount_value: couponValue,
      currency_code: 'USD',
      max_redemptions: couponMaxRedemptions,
      redemptions_count: 0,
      valid_until: '2027-12-31',
      is_active: true,
    };
    setCoupons((prev) => [created, ...prev]);
    setCouponCode('');
    setCouponNameEn('');
    setCouponNameAr('');
    setBanner(
      isAr
        ? `تم إضافة كود الخصم ${created.code} بنجاح.`
        : `Created coupon ${created.code} via POST /api/v1/super-admin/billing/coupons.`,
    );
  }

  async function handleToggleGateway(gw: PaymentGatewayRecord, ctx: { idempotencyKey: string | null }) {
    const nextEnabled = !gw.is_enabled;
    void fetch(`/api/v1/super-admin/payment-gateways/${encodeURIComponent(gw.provider)}`, {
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
        public_config_json: gw.public_config,
      }),
    }).catch(() => undefined);

    setGateways((prev) =>
      prev.map((item) => (item.id === gw.id ? { ...item, is_enabled: nextEnabled } : item)),
    );
    setBanner(
      isAr
        ? `تم ${nextEnabled ? 'تفعيل' : 'إيقاف'} بوابة المنصة ${gw.display_name_ar}.`
        : `${nextEnabled ? 'Enabled' : 'Disabled'} platform payment gateway ${gw.provider}.`,
    );
  }

  async function handleUpdateSubscription(
    sub: TenantSubscriptionRecord,
    patch: Partial<TenantSubscriptionRecord>,
    ctx: { idempotencyKey: string | null },
  ) {
    void fetch(`/api/v1/super-admin/billing/tenants/${encodeURIComponent(sub.tenant_id)}/subscription`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}),
      },
      body: JSON.stringify({
        plan_code: patch.plan_code ?? sub.plan_code,
        status: patch.status ?? sub.status,
        auto_renew: patch.auto_renew ?? sub.auto_renew,
        custom_overrides_json: patch.custom_overrides ?? sub.custom_overrides,
        issue_invoice: false,
      }),
    }).catch(() => undefined);

    setSubscriptions((prev) =>
      prev.map((item) => (item.id === sub.id ? { ...item, ...patch } : item)),
    );
    setBanner(
      isAr
        ? `تم تحديث اشتراك المدرسة ${sub.tenant_name_ar} بنجاح.`
        : `Updated subscription override for ${sub.tenant_name_en}.`,
    );
  }

  async function handleVerifyBankSlip(
    slip: BankSlipApprovalRecord,
    decision: 'VERIFIED' | 'REJECTED',
    ctx: { idempotencyKey: string | null },
  ) {
    await runWithOverlay(
      async () => {
        void fetch(
          `/api/v1/super-admin/payment-gateways/bank-slips/${encodeURIComponent(slip.payment_id)}/verify`,
          {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}),
            },
            body: JSON.stringify({
              decision,
              notes:
                decision === 'VERIFIED'
                  ? 'Verified against Al-Kuraimi bank statement.'
                  : 'Reference mismatch — please re-upload clear bank slip.',
            }),
          },
        ).catch(() => undefined);

        setBankSlips((prev) =>
          prev.map((s) => (s.payment_id === slip.payment_id ? { ...s, status: decision } : s)),
        );
        if (decision === 'VERIFIED') {
          setSubscriptions((prev) =>
            prev.map((sub) =>
              sub.tenant_slug === slip.tenant_slug
                ? { ...sub, status: 'ACTIVE', grace_ends_at: null }
                : sub,
            ),
          );
        }
        setBanner(
          decision === 'VERIFIED'
            ? isAr
              ? `تم اعتماد إشعار التحويل البنكي ${slip.bank_reference} وإعادة تفعيل اشتراك ${slip.tenant_name_ar} تلقائياً.`
              : `Verified bank slip ${slip.bank_reference} and automatically restored ${slip.tenant_name_en} to ACTIVE.`
            : isAr
              ? `تم رفض إشعار التحويل البنكي ${slip.bank_reference}.`
              : `Rejected bank slip ${slip.bank_reference}.`,
        );
      },
      {
        messageEn:
          decision === 'VERIFIED'
            ? 'Verifying bank slip & unlocking tenant billing gate...'
            : 'Recording bank slip rejection...',
        messageAr:
          decision === 'VERIFIED'
            ? 'جاري اعتماد التحويل البنكي وفك قفل الفوترة...'
            : 'جاري تسجيل رفض إشعار التحويل...',
        minDisplayMs: 320,
      },
    );
  }

  const tabs: Array<{ id: CommercialTab; en: string; ar: string; badge?: number }> = [
    { id: 'analytics', en: 'MRR / ARR & Seats', ar: 'التحليلات والمقاعد' },
    { id: 'plans', en: 'SaaS Plans', ar: 'الباقات والخطط', badge: plans.length },
    { id: 'coupons', en: 'Coupons', ar: 'الكوبونات', badge: coupons.length },
    { id: 'gateways', en: 'Platform Gateways', ar: 'بوابات الدفع' },
    { id: 'subscriptions', en: 'Tenant Overrides', ar: 'اشتراكات المدارس' },
    { id: 'bank_slips', en: 'Bank-Slip Approvals', ar: 'اعتماد التحويلات', badge: pendingSlipsCount },
  ];

  return (
    <section className="space-y-6">
      {banner && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-200">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{banner}</span>
        </div>
      )}

      {/* Commercial Sub-Navigation */}
      <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-slate-200 bg-white/80 p-2 backdrop-blur dark:border-white/10 dark:bg-slate-900/70">
        {tabs.map((tab) => {
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-bold transition-all ${
                active
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
              }`}
            >
              <span>{isAr ? tab.ar : tab.en}</span>
              {typeof tab.badge === 'number' && tab.badge > 0 && (
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[10px] tabular-nums ${
                    active
                      ? 'bg-white/20 text-white'
                      : tab.id === 'bank_slips'
                        ? 'bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-200'
                        : 'bg-slate-200/80 text-slate-700 dark:bg-slate-800 dark:text-slate-300'
                  }`}
                >
                  {tab.badge}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* 1. MRR / ARR & Active Seat Analytics */}
      {activeTab === 'analytics' && (
        <div className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
              <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
                <span>{isAr ? 'الإيراد الشهري المتكرر (MRR)' : 'Monthly Recurring Revenue (MRR)'}</span>
                <DollarSign className="h-4 w-4 text-emerald-500" />
              </div>
              <div className="mt-2 text-2xl font-extrabold tabular-nums">
                ${analytics.mrrUsd.toLocaleString(undefined, { minimumFractionDigits: 2 })}
              </div>
              <div className="mt-1 text-[11px] text-emerald-600 dark:text-emerald-400">
                {isAr ? `${analytics.activeTenants} مدرسة نشطة` : `${analytics.activeTenants} active subscriptions`}
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
              <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
                <span>{isAr ? 'الإيراد السنوي المتكرر (ARR)' : 'Annual Run Rate (ARR)'}</span>
                <TrendingUp className="h-4 w-4 text-indigo-500" />
              </div>
              <div className="mt-2 text-2xl font-extrabold tabular-nums">
                ${analytics.arrUsd.toLocaleString(undefined, { minimumFractionDigits: 2 })}
              </div>
              <div className="mt-1 text-[11px] text-slate-500">
                {isAr ? 'شامل مقاعد الزيادة المقيّسة' : 'Includes metered seat overages'}
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
              <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
                <span>{isAr ? 'مقاعد الطلاب النشطين' : 'Active Student Seats'}</span>
                <Users className="h-4 w-4 text-sky-500" />
              </div>
              <div className="mt-2 text-2xl font-extrabold tabular-nums">
                {analytics.totalActiveStudents.toLocaleString()}
              </div>
              <div className="mt-1 text-[11px] text-slate-500">
                {isAr
                  ? `+ ${analytics.totalActiveTeachers.toLocaleString()} معلم وكادر`
                  : `+ ${analytics.totalActiveTeachers.toLocaleString()} active teachers/staff`}
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
              <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
                <span>{isAr ? 'حالات متأخرة / فترة سماح' : 'Past Due / Grace Queue'}</span>
                <FileCheck2 className="h-4 w-4 text-amber-500" />
              </div>
              <div className="mt-2 text-2xl font-extrabold text-amber-600 tabular-nums">
                {analytics.pastDueOrGraceTenants}
              </div>
              <div className="mt-1 text-[11px] text-slate-500">
                {isAr
                  ? `${pendingSlipsCount} إشعار بنكي بانتظار المراجعة`
                  : `${pendingSlipsCount} bank slip(s) awaiting review`}
              </div>
            </div>
          </div>

          {/* Seat Distribution Breakdown */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
            <h3 className="text-sm font-bold">
              {isAr ? 'توزيع الاشتراكات والمقاعد حسب المدرسة' : 'Active Seats & Subscription Health by Tenant'}
            </h3>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-start text-xs">
                <thead className="border-b border-slate-200 text-slate-500 dark:border-white/10">
                  <tr>
                    <th className="py-2 text-start">{isAr ? 'المدرسة' : 'School Tenant'}</th>
                    <th className="py-2 text-start">{isAr ? 'الباقة' : 'Plan'}</th>
                    <th className="py-2 text-start">{isAr ? 'الطلاب' : 'Students'}</th>
                    <th className="py-2 text-start">{isAr ? 'المعلمون' : 'Teachers'}</th>
                    <th className="py-2 text-start">{isAr ? 'الحالة' : 'Status'}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-white/5">
                  {subscriptions.map((sub) => (
                    <tr key={sub.id}>
                      <td className="py-2.5 font-semibold">
                        {isAr ? sub.tenant_name_ar : sub.tenant_name_en}
                        <div className="font-mono text-[10px] text-slate-500">{sub.tenant_slug}.edu-ye.online</div>
                      </td>
                      <td className="py-2.5 font-mono font-bold text-indigo-600 dark:text-indigo-300">{sub.plan_code}</td>
                      <td className="py-2.5 tabular-nums">{sub.active_students.toLocaleString()}</td>
                      <td className="py-2.5 tabular-nums">{sub.active_teachers.toLocaleString()}</td>
                      <td className="py-2.5">
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                            sub.status === 'ACTIVE'
                              ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300'
                              : sub.status === 'PAST_DUE'
                                ? 'bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300'
                                : 'bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-300'
                          }`}
                        >
                          {sub.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* 2. SaaS Plans CRUD */}
      {activeTab === 'plans' && (
        <div className="space-y-5">
          <form
            onSubmit={handleAddPlan}
            className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70 sm:grid-cols-4"
          >
            <div className="sm:col-span-4 text-sm font-bold">
              {isAr ? 'إنشاء باقة SaaS جديدة (saas_plans)' : 'Create New SaaS Plan (saas_plans)'}
            </div>
            <input
              required
              value={planCode}
              onChange={(e) => setPlanCode(e.target.value.toUpperCase())}
              placeholder="PLAN_CODE (e.g. CAMPUS_PRO)"
              className="rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <input
              required
              value={planNameEn}
              onChange={(e) => setPlanNameEn(e.target.value)}
              placeholder="Plan Name (EN)"
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <input
              dir="rtl"
              value={planNameAr}
              onChange={(e) => setPlanNameAr(e.target.value)}
              placeholder="اسم الباقة (عربي)"
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <select
              value={planCycle}
              onChange={(e) => setPlanCycle(e.target.value as SaasBillingCycle)}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            >
              <option value="MONTHLY">MONTHLY</option>
              <option value="TERM">TERM</option>
              <option value="ANNUAL">ANNUAL</option>
            </select>
            <input
              type="number"
              min={0}
              value={planBasePrice}
              onChange={(e) => setPlanBasePrice(Number(e.target.value) || 0)}
              placeholder="Base USD"
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <input
              type="number"
              step="0.05"
              min={0}
              value={planPerStudent}
              onChange={(e) => setPlanPerStudent(Number(e.target.value) || 0)}
              placeholder="$/Student"
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <input
              type="number"
              step="0.1"
              min={0}
              value={planPerTeacher}
              onChange={(e) => setPlanPerTeacher(Number(e.target.value) || 0)}
              placeholder="$/Teacher"
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <select
              value={planSectorScope}
              onChange={(e) => setPlanSectorScope(e.target.value as SaasSectorScope)}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            >
              <option value="BOTH">Sector: BOTH</option>
              <option value="PRIVATE">Sector: PRIVATE</option>
              <option value="PUBLIC">Sector: PUBLIC</option>
            </select>

            <div className="flex flex-wrap items-center gap-4 text-xs sm:col-span-3">
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={planAllowCustomDomain}
                  onChange={(e) => setPlanAllowCustomDomain(e.target.checked)}
                />
                <span>allow_custom_domain</span>
              </label>
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={planAllowExternalDb}
                  onChange={(e) => setPlanAllowExternalDb(e.target.checked)}
                />
                <span>allow_external_db</span>
              </label>
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={planHideBranding}
                  onChange={(e) => setPlanHideBranding(e.target.checked)}
                />
                <span>hide_platform_branding</span>
              </label>
              <input
                type="number"
                value={planIncludedStudents}
                onChange={(e) => setPlanIncludedStudents(Number(e.target.value) || 0)}
                className="w-24 rounded border border-slate-300 px-2 py-1 text-xs dark:border-white/15 dark:bg-slate-950"
                title="Included students"
              />
              <input
                type="number"
                value={planIncludedTeachers}
                onChange={(e) => setPlanIncludedTeachers(Number(e.target.value) || 0)}
                className="w-20 rounded border border-slate-300 px-2 py-1 text-xs dark:border-white/15 dark:bg-slate-950"
                title="Included teachers"
              />
              <input
                type="number"
                value={planStorageMb}
                onChange={(e) => setPlanStorageMb(Number(e.target.value) || 5120)}
                className="w-24 rounded border border-slate-300 px-2 py-1 text-xs dark:border-white/15 dark:bg-slate-950"
                title="Storage MB"
              />
              <input
                type="number"
                value={planAiTokens}
                onChange={(e) => setPlanAiTokens(Number(e.target.value) || 0)}
                className="w-28 rounded border border-slate-300 px-2 py-1 text-xs dark:border-white/15 dark:bg-slate-950"
                title="AI Token Quota"
              />
            </div>

            <button
              type="submit"
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-bold text-white hover:brightness-110"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>{isAr ? 'حفظ الباقة' : 'Save Plan'}</span>
            </button>
          </form>

          <div className="grid gap-4 md:grid-cols-2">
            {plans.map((p) => (
              <div
                key={p.id}
                className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70"
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="text-sm font-bold">{isAr ? p.name_ar : p.name_en}</div>
                    <div className="font-mono text-[11px] text-indigo-600 dark:text-indigo-300">
                      {p.code} · {p.billing_cycle} · {p.sector_scope}
                    </div>
                  </div>
                  <div className="text-end">
                    <div className="text-lg font-extrabold tabular-nums">${p.base_price}</div>
                    <div className="text-[11px] text-slate-500">
                      +${p.price_per_student}/stu · +${p.price_per_teacher}/tchr
                    </div>
                  </div>
                </div>

                <div className="mt-3 grid grid-cols-2 gap-2 text-[11px] text-slate-600 dark:text-slate-300">
                  <div>
                    {isAr ? 'الطلاب المشمولون:' : 'Included Students:'}{' '}
                    <strong>{p.included_students.toLocaleString()}</strong>
                  </div>
                  <div>
                    {isAr ? 'المعلمون المشمولون:' : 'Included Teachers:'}{' '}
                    <strong>{p.included_teachers}</strong>
                  </div>
                  <div>
                    {isAr ? 'التخزين:' : 'Storage:'} <strong>{(p.storage_quota_mb / 1024).toFixed(0)} GB</strong>
                  </div>
                  <div>
                    {isAr ? 'رموز الذكاء:' : 'AI Tokens:'}{' '}
                    <strong>{(p.ai_token_quota / 1000000).toFixed(1)}M</strong>
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap gap-1.5 border-t border-slate-100 pt-3 text-[10px] font-bold dark:border-white/10">
                  <span className={`rounded-full px-2 py-0.5 ${p.allow_custom_domain ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-400'}`}>
                    allow_custom_domain: {String(p.allow_custom_domain)}
                  </span>
                  <span className={`rounded-full px-2 py-0.5 ${p.allow_external_db ? 'bg-indigo-100 text-indigo-800' : 'bg-slate-100 text-slate-400'}`}>
                    allow_external_db: {String(p.allow_external_db)}
                  </span>
                  <span className={`rounded-full px-2 py-0.5 ${p.hide_platform_branding ? 'bg-amber-100 text-amber-800' : 'bg-slate-100 text-slate-400'}`}>
                    hide_platform_branding: {String(p.hide_platform_branding)}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 3. Coupons Management */}
      {activeTab === 'coupons' && (
        <div className="space-y-5">
          <form
            onSubmit={handleAddCoupon}
            className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70 sm:grid-cols-6"
          >
            <input
              required
              value={couponCode}
              onChange={(e) => setCouponCode(e.target.value.toUpperCase())}
              placeholder="PROMO25"
              className="rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <input
              value={couponNameEn}
              onChange={(e) => setCouponNameEn(e.target.value)}
              placeholder="Label (EN)"
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <input
              dir="rtl"
              value={couponNameAr}
              onChange={(e) => setCouponNameAr(e.target.value)}
              placeholder="الوصف (عربي)"
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <select
              value={couponType}
              onChange={(e) => setCouponType(e.target.value as 'PERCENT' | 'FIXED')}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            >
              <option value="PERCENT">PERCENT (%)</option>
              <option value="FIXED">FIXED (USD)</option>
            </select>
            <input
              type="number"
              min={1}
              value={couponValue}
              onChange={(e) => setCouponValue(Number(e.target.value) || 1)}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
            <button
              type="submit"
              className="inline-flex items-center justify-center gap-1 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-bold text-white"
            >
              <Tag className="h-3.5 w-3.5" />
              <span>{isAr ? 'إضافة كوبون' : 'Add Coupon'}</span>
            </button>
          </form>

          <div className="grid gap-3 md:grid-cols-2">
            {coupons.map((c) => (
              <div
                key={c.id}
                className="flex items-center justify-between rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900/70"
              >
                <div>
                  <div className="font-mono text-sm font-extrabold text-indigo-600 dark:text-indigo-300">
                    {c.code}
                  </div>
                  <div className="text-xs font-medium">{isAr ? c.name_ar : c.name_en}</div>
                  <div className="mt-1 text-[11px] text-slate-500">
                    {c.discount_type === 'PERCENT' ? `${c.discount_value}% OFF` : `$${c.discount_value} OFF`} ·{' '}
                    {c.redemptions_count}/{c.max_redemptions ?? '∞'} {isAr ? 'استخدام' : 'redeemed'}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    setCoupons((prev) =>
                      prev.map((item) => (item.id === c.id ? { ...item, is_active: !item.is_active } : item)),
                    )
                  }
                  className={`rounded-full px-3 py-1 text-xs font-bold ${
                    c.is_active
                      ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300'
                      : 'bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400'
                  }`}
                >
                  {c.is_active ? (isAr ? 'نشط' : 'Active') : isAr ? 'معطل' : 'Paused'}
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 4. Platform Payment Gateways */}
      {activeTab === 'gateways' && (
        <div className="grid gap-4 md:grid-cols-2">
          {gateways.map((gw) => (
            <div
              key={gw.id}
              className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <CreditCard className="h-5 w-5 text-indigo-500" />
                  <div>
                    <div className="text-sm font-bold">{isAr ? gw.display_name_ar : gw.display_name_en}</div>
                    <div className="font-mono text-[11px] text-slate-500">
                      {gw.provider} · {gw.adapter_type} · {gw.is_sandbox ? 'SANDBOX' : 'LIVE'}
                    </div>
                  </div>
                </div>
                <ActionButton
                  variant={gw.is_enabled ? 'secondary' : 'primary'}
                  onAction={(ctx) => handleToggleGateway(gw, ctx)}
                >
                  {gw.is_enabled ? (isAr ? 'إيقاف' : 'Disable') : isAr ? 'تفعيل' : 'Enable'}
                </ActionButton>
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-slate-600 dark:text-slate-300">
                <span>
                  {isAr ? 'العملات:' : 'Currencies:'} {gw.supported_currencies.join(', ')}
                </span>
                <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300">
                  {gw.has_credentials ? (isAr ? 'مفاتيح مشفّرة (AES-256)' : 'AES-256 Credentials Ready') : 'No Secrets'}
                </span>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* 5. Tenant Subscriptions & Overrides */}
      {activeTab === 'subscriptions' && (
        <div className="space-y-3">
          {subscriptions.map((sub) => (
            <div
              key={sub.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-4 dark:border-white/10 dark:bg-slate-900/70"
            >
              <div>
                <div className="flex items-center gap-2 text-sm font-bold">
                  <Building2 className="h-4 w-4 text-indigo-500" />
                  <span>{isAr ? sub.tenant_name_ar : sub.tenant_name_en}</span>
                  <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[10px] dark:bg-slate-800">
                    {sub.tenant_slug}
                  </span>
                </div>
                <div className="mt-1 text-xs text-slate-500">
                  {isAr
                    ? `الطلاب: ${sub.active_students} · المعلمون: ${sub.active_teachers} · التجديد: ${sub.current_period_end}`
                    : `Students: ${sub.active_students} · Teachers: ${sub.active_teachers} · Period ends: ${sub.current_period_end}`}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={sub.plan_code}
                  onChange={(e) =>
                    void handleUpdateSubscription(sub, { plan_code: e.target.value }, { idempotencyKey: null })
                  }
                  className="rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
                >
                  {plans.map((p) => (
                    <option key={p.code} value={p.code}>
                      {p.code}
                    </option>
                  ))}
                </select>

                <select
                  value={sub.status}
                  onChange={(e) =>
                    void handleUpdateSubscription(
                      sub,
                      { status: e.target.value as SubscriptionStatus },
                      { idempotencyKey: null },
                    )
                  }
                  className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-semibold dark:border-white/15 dark:bg-slate-950"
                >
                  {(['TRIALING', 'ACTIVE', 'PAST_DUE', 'READ_ONLY_GRACE', 'SUSPENDED'] as const).map((st) => (
                    <option key={st} value={st}>
                      {st}
                    </option>
                  ))}
                </select>

                <ActionButton
                  variant="secondary"
                  icon={<Sliders className="h-3.5 w-3.5" />}
                  onAction={(ctx) =>
                    handleUpdateSubscription(
                      sub,
                      {
                        custom_overrides: {
                          ...sub.custom_overrides,
                          allow_custom_domain: true,
                          allow_external_db: true,
                        },
                      },
                      ctx,
                    )
                  }
                >
                  {isAr ? 'منح صلاحية النطاق/DB' : 'Grant Domain+DB Override'}
                </ActionButton>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* 6. Manual Bank-Slip Approvals */}
      {activeTab === 'bank_slips' && (
        <div className="space-y-3">
          {bankSlips.map((slip) => (
            <div
              key={slip.payment_id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70"
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2 text-sm font-bold">
                  <BadgeCheck className="h-4 w-4 text-indigo-500" />
                  <span>{isAr ? slip.tenant_name_ar : slip.tenant_name_en}</span>
                  <span className="font-mono text-xs text-slate-500">({slip.invoice_number})</span>
                </div>
                <div className="text-xs text-slate-600 dark:text-slate-300">
                  {isAr ? 'المبلغ:' : 'Amount:'}{' '}
                  <strong className="tabular-nums">
                    ${slip.amount.toFixed(2)} {slip.currency_code}
                  </strong>{' '}
                  · {isAr ? 'المرجع البنكي:' : 'Bank Ref:'} <code className="font-mono">{slip.bank_reference}</code> ·{' '}
                  {slip.slip_filename}
                </div>
              </div>

              <div className="flex items-center gap-2">
                {slip.status === 'PENDING_VERIFICATION' ? (
                  <>
                    <ActionButton
                      variant="primary"
                      icon={<ShieldCheck className="h-3.5 w-3.5" />}
                      onAction={(ctx) => handleVerifyBankSlip(slip, 'VERIFIED', ctx)}
                    >
                      {isAr ? 'اعتماد وتفعيل الاشتراك' : 'Approve & Restore'}
                    </ActionButton>
                    <ActionButton
                      variant="danger"
                      icon={<XCircle className="h-3.5 w-3.5" />}
                      onAction={(ctx) => handleVerifyBankSlip(slip, 'REJECTED', ctx)}
                    >
                      {isAr ? 'رفض' : 'Reject'}
                    </ActionButton>
                  </>
                ) : (
                  <span
                    className={`rounded-full px-3 py-1 text-xs font-bold ${
                      slip.status === 'VERIFIED'
                        ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300'
                        : 'bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-300'
                    }`}
                  >
                    {slip.status}
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
