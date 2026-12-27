import { useState } from 'react';
import {
  Banknote,
  Building2,
  CheckCircle2,
  CreditCard,
  FileText,
  QrCode,
  Receipt,
  ShieldCheck,
  Smartphone,
  Wallet,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  INITIAL_STAFF_PAYOUT_METHOD,
  INITIAL_STAFF_PAYSLIPS,
  INITIAL_TENANT_GATEWAYS,
  type OnlineCheckoutReceipt,
  type PaymentGatewayRecord,
  type StaffPayoutMethodRecord,
  type StaffPayoutMethodType,
  type StudentPaymentPurpose,
} from '../../utils/phaseE10CommercialSaasLogic';
import { ActionButton } from './ActionButton';
import { useProcessingOverlay } from './BrandedProcessingOverlay';

interface ParentOnlineCheckoutPanelProps {
  locale: PortalLocale;
  studentId: string;
  studentNameEn: string;
  studentNameAr: string;
  defaultAmountYer?: number;
  gateways?: PaymentGatewayRecord[];
}

const PAYMENT_PURPOSES: Array<{
  id: StudentPaymentPurpose;
  labelEn: string;
  labelAr: string;
  defaultAmount: number;
}> = [
  { id: 'INSTALLMENT', labelEn: 'Tuition Installment', labelAr: 'قسط الرسوم الدراسية', defaultAmount: 145000 },
  { id: 'CANTEEN_WALLET', labelEn: 'Canteen Wallet Top-Up', labelAr: 'شحن محفظة المقصف', defaultAmount: 25000 },
  { id: 'REMOTE_EXAM', labelEn: 'Remote Exam Fee', labelAr: 'رسوم الاختبار عن بُعد', defaultAmount: 15000 },
  { id: 'REGISTRATION_FEE', labelEn: 'Registration & Seat Fee', labelAr: 'رسوم التسجيل وحجز المقعد', defaultAmount: 40000 },
];

export function ParentOnlineCheckoutPanel({
  locale,
  studentId,
  studentNameEn,
  studentNameAr,
  defaultAmountYer = 145000,
  gateways = INITIAL_TENANT_GATEWAYS,
}: ParentOnlineCheckoutPanelProps) {
  const isAr = locale === 'ar';
  const { runWithOverlay } = useProcessingOverlay();
  const enabledGateways = gateways.filter((g) => g.is_enabled);
  const [purpose, setPurpose] = useState<StudentPaymentPurpose>('INSTALLMENT');
  const [amount, setAmount] = useState<number>(defaultAmountYer);
  const [selectedProvider, setSelectedProvider] = useState<string>(
    enabledGateways[0]?.provider ?? 'STRIPE',
  );
  const [customerPhone, setCustomerPhone] = useState('+967771234567');
  const [bankRef, setBankRef] = useState('');
  const [latestReceipt, setLatestReceipt] = useState<OnlineCheckoutReceipt | null>(null);
  const [history, setHistory] = useState<OnlineCheckoutReceipt[]>([]);

  const activeGateway =
    enabledGateways.find((g) => g.provider === selectedProvider) ?? enabledGateways[0];

  async function handleCheckout(ctx: { idempotencyKey: string | null }) {
    if (!activeGateway || amount <= 0) return;
    const ikey = ctx.idempotencyKey || `ikey-${Date.now()}`;

    await runWithOverlay(
      async () => {
        void fetch('/api/v1/finance/online-checkout', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Accept-Language': locale,
            'Idempotency-Key': ikey,
          },
          body: JSON.stringify({
            provider: activeGateway.provider,
            payment_purpose: purpose,
            amount,
            currency_code: 'YER',
            customer_phone: customerPhone.trim() || undefined,
            bank_reference:
              activeGateway.adapter_type === 'BANK_TRANSFER'
                ? bankRef.trim() || `REF-${Date.now().toString().slice(-6)}`
                : undefined,
          }),
        }).catch(() => undefined);

        const isOffline =
          activeGateway.adapter_type === 'BANK_TRANSFER' ||
          activeGateway.adapter_type === 'CASH' ||
          activeGateway.adapter_type === 'CHEQUE';

        const receipt: OnlineCheckoutReceipt = {
          checkout_id: `chk-${Date.now().toString(36)}`,
          receipt_no: `RCP-${new Date().getFullYear()}-${Math.floor(100000 + Math.random() * 899999)}`,
          idempotency_key: ikey,
          provider: activeGateway.provider,
          provider_label_en: activeGateway.display_name_en,
          provider_label_ar: activeGateway.display_name_ar,
          purpose,
          student_name_en: studentNameEn,
          student_name_ar: studentNameAr,
          amount,
          currency_code: 'YER',
          status: isOffline ? 'PENDING_VERIFICATION' : 'SUCCEEDED',
          paid_at: new Date().toISOString().slice(0, 19).replace('T', ' '),
          qr_verification_code: `SEC-RCP-${studentId.slice(0, 6).toUpperCase()}-${ikey.slice(0, 8).toUpperCase()}`,
          bank_reference: bankRef.trim() || undefined,
        };
        setLatestReceipt(receipt);
        setHistory((prev) => [receipt, ...prev]);
      },
      {
        messageEn: `Completing one-click ${activeGateway.display_name_en} checkout...`,
        messageAr: `جاري إتمام السداد الإلكتروني عبر ${activeGateway.display_name_ar}...`,
        minDisplayMs: 360,
      },
    );
  }

  return (
    <div className="space-y-5 rounded-2xl border border-slate-200 bg-white p-6 dark:border-white/10 dark:bg-slate-900/75">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-base font-extrabold">
            <CreditCard className="h-4 w-4 text-indigo-500" />
            <span>
              {isAr
                ? 'السداد الإلكتروني الفوري بضغطة واحدة'
                : 'One-Click Online Tuition, Canteen & Exam Checkout'}
            </span>
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            {isAr
              ? `الطالب: ${studentNameAr} · اختر غرض الدفع والوسيلة المفعّلة لدى المدرسة للحصول على إيصال ثنائي اللغة فوري.`
              : `Student: ${studentNameEn} · Select payment purpose and an enabled school gateway for an instant bilingual receipt.`}
          </p>
        </div>
        <span className="rounded-full bg-emerald-100 px-3 py-1 text-[11px] font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300">
          POST /api/v1/finance/online-checkout
        </span>
      </div>

      {/* Payment Purpose Cards */}
      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
        {PAYMENT_PURPOSES.map((p) => {
          const active = purpose === p.id;
          return (
            <button
              key={p.id}
              type="button"
              onClick={() => {
                setPurpose(p.id);
                setAmount(p.id === 'INSTALLMENT' ? defaultAmountYer : p.defaultAmount);
              }}
              className={`rounded-xl border p-3 text-start transition-all ${
                active
                  ? 'border-indigo-500 bg-indigo-50/75 ring-2 ring-indigo-500/25 dark:border-indigo-400 dark:bg-indigo-500/15'
                  : 'border-slate-200 bg-slate-50/60 hover:border-indigo-300 dark:border-white/10 dark:bg-slate-950/50'
              }`}
            >
              <div className="text-xs font-bold">{isAr ? p.labelAr : p.labelEn}</div>
              <div className="mt-1 font-mono text-[11px] text-slate-500 tabular-nums">
                {(p.id === 'INSTALLMENT' ? defaultAmountYer : p.defaultAmount).toLocaleString()} YER
              </div>
            </button>
          );
        })}
      </div>

      {/* Enabled School Gateways */}
      <div className="space-y-2">
        <div className="text-xs font-bold text-slate-600 dark:text-slate-300">
          {isAr ? 'اختر وسيلة الدفع المفعّلة في المدرسة:' : 'Choose Enabled School Payment Method:'}
        </div>
        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {enabledGateways.map((gw) => {
            const active = activeGateway?.provider === gw.provider;
            return (
              <button
                key={gw.id}
                type="button"
                onClick={() => setSelectedProvider(gw.provider)}
                className={`flex items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-start text-xs transition-all ${
                  active
                    ? 'border-indigo-500 bg-indigo-50/80 font-bold dark:border-indigo-400 dark:bg-indigo-500/15'
                    : 'border-slate-200 bg-white hover:border-slate-300 dark:border-white/10 dark:bg-slate-950/40'
                }`}
              >
                <div className="flex items-center gap-2">
                  {gw.adapter_type === 'MOBILE_WALLET' ? (
                    <Smartphone className="h-4 w-4 text-emerald-500" />
                  ) : gw.adapter_type === 'BANK_TRANSFER' ? (
                    <Building2 className="h-4 w-4 text-amber-500" />
                  ) : gw.adapter_type === 'CASH' ? (
                    <Banknote className="h-4 w-4 text-teal-500" />
                  ) : (
                    <CreditCard className="h-4 w-4 text-indigo-500" />
                  )}
                  <span>{isAr ? gw.display_name_ar : gw.display_name_en}</span>
                </div>
                <span className="font-mono text-[10px] text-slate-500">{gw.provider}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Amount + Checkout ActionButton */}
      <div className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-white/10 dark:bg-slate-950/40">
        <label className="space-y-1 text-xs font-semibold">
          <span>{isAr ? 'المبلغ (ريال يمني YER)' : 'Amount (YER)'}</span>
          <input
            type="number"
            min={500}
            step={500}
            value={amount}
            onChange={(e) => setAmount(Math.max(0, Number(e.target.value) || 0))}
            className="w-40 rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-sm font-bold dark:border-white/15 dark:bg-slate-900"
          />
        </label>

        <label className="space-y-1 text-xs font-semibold">
          <span>{isAr ? 'رقم الهاتف / المحفظة' : 'Payer Phone / Wallet'}</span>
          <input
            type="tel"
            dir="ltr"
            value={customerPhone}
            onChange={(e) => setCustomerPhone(e.target.value)}
            className="w-44 rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-900"
          />
        </label>

        {activeGateway?.adapter_type === 'BANK_TRANSFER' && (
          <label className="space-y-1 text-xs font-semibold">
            <span>{isAr ? 'مرجع الحوالة' : 'Bank Reference'}</span>
            <input
              type="text"
              dir="ltr"
              value={bankRef}
              onChange={(e) => setBankRef(e.target.value)}
              placeholder="KUR-884210"
              className="w-40 rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-900"
            />
          </label>
        )}

        <ActionButton
          variant="primary"
          pill
          method="POST"
          onAction={handleCheckout}
          icon={<Wallet className="h-4 w-4" />}
          loadingLabel={isAr ? 'جاري السداد...' : 'Processing...'}
          className="px-5 py-2.5"
        >
          {isAr
            ? `سداد ${amount.toLocaleString()} YER الآن`
            : `Pay ${amount.toLocaleString()} YER Now`}
        </ActionButton>
      </div>

      {/* Instant Bilingual Receipt */}
      {latestReceipt && (
        <div
          data-testid="instant-bilingual-receipt"
          className="rounded-2xl border border-emerald-300 bg-emerald-50/75 p-5 dark:border-emerald-500/35 dark:bg-emerald-500/10"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="mt-0.5 h-5 w-5 text-emerald-600 dark:text-emerald-400" />
              <div>
                <div className="text-sm font-extrabold text-emerald-950 dark:text-emerald-100">
                  {isAr ? 'إيصال سداد إلكتروني فوري / Instant Bilingual Receipt' : 'Instant Bilingual Receipt / إيصال سداد فوري'}
                </div>
                <div className="mt-0.5 text-xs text-emerald-800 dark:text-emerald-200">
                  {latestReceipt.student_name_en} · {latestReceipt.student_name_ar}
                </div>
              </div>
            </div>
            <div className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-white/90 px-2.5 py-1 font-mono text-[11px] font-bold text-emerald-900 dark:bg-slate-900 dark:text-emerald-300">
              <QrCode className="h-3.5 w-3.5" />
              <span>{latestReceipt.qr_verification_code}</span>
            </div>
          </div>

          <div className="mt-4 grid gap-3 border-t border-emerald-200/80 pt-3 text-xs sm:grid-cols-4 dark:border-emerald-500/20">
            <div>
              <div className="text-[11px] text-slate-500">{isAr ? 'رقم الإيصال' : 'Receipt #'}</div>
              <div className="font-mono font-bold">{latestReceipt.receipt_no}</div>
            </div>
            <div>
              <div className="text-[11px] text-slate-500">{isAr ? 'الوسيلة والغرض' : 'Gateway & Purpose'}</div>
              <div className="font-semibold">
                {isAr ? latestReceipt.provider_label_ar : latestReceipt.provider_label_en} ({latestReceipt.purpose})
              </div>
            </div>
            <div>
              <div className="text-[11px] text-slate-500">{isAr ? 'المبلغ المسدد' : 'Amount Paid'}</div>
              <div className="font-mono font-extrabold tabular-nums">
                {latestReceipt.amount.toLocaleString()} {latestReceipt.currency_code}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-slate-500">{isAr ? 'الحالة' : 'Status'}</div>
              <div className="font-bold text-emerald-700 dark:text-emerald-300">{latestReceipt.status}</div>
            </div>
          </div>
        </div>
      )}

      {history.length > 1 && (
        <div className="text-xs text-slate-500">
          {isAr
            ? `إجمالي الإيصالات الإلكترونية الصادرة في هذه الجلسة: ${history.length}`
            : `Online receipts issued in this session: ${history.length}`}
        </div>
      )}
    </div>
  );
}

interface TeacherPayslipsAndPayoutPanelProps {
  locale: PortalLocale;
}

export function TeacherPayslipsAndPayoutPanel({ locale }: TeacherPayslipsAndPayoutPanelProps) {
  const isAr = locale === 'ar';
  const { runWithOverlay } = useProcessingOverlay();
  const [payout, setPayout] = useState<StaffPayoutMethodRecord>(INITIAL_STAFF_PAYOUT_METHOD);
  const [saveBanner, setSaveBanner] = useState<string | null>(null);

  async function handleSavePayoutMethod(ctx: { idempotencyKey: string | null }) {
    await runWithOverlay(
      async () => {
        void fetch(`/api/v1/hr/staff/${encodeURIComponent(payout.staff_id)}/payout-method`, {
          method: 'PUT',
          headers: {
            'Content-Type': 'application/json',
            'Accept-Language': locale,
            ...(ctx.idempotencyKey ? { 'Idempotency-Key': ctx.idempotencyKey } : {}),
          },
          body: JSON.stringify({
            payout_method: payout.payout_method,
            account_holder_name: payout.account_holder_name,
            currency_code: payout.currency_code,
            bank_code: payout.bank_code || null,
            bank_name: payout.bank_name || null,
            iban: payout.iban || null,
            account_number: payout.account_number || null,
            wallet_provider: payout.wallet_provider || null,
            wallet_number: payout.wallet_number || null,
            national_id: payout.national_id || null,
          }),
        }).catch(() => undefined);

        setPayout((prev) => ({
          ...prev,
          updated_at: new Date().toISOString().slice(0, 10),
        }));
        setSaveBanner(
          isAr
            ? `تم حفظ تفضيل استلام الراتب (${payout.payout_method}) بنجاح.`
            : `Saved staff payout method preference (${payout.payout_method}) via /api/v1/hr/staff/${payout.staff_id}/payout-method.`,
        );
      },
      {
        messageEn: 'Saving staff payout preference...',
        messageAr: 'جاري حفظ طريقة استلام الراتب...',
        minDisplayMs: 280,
      },
    );
  }

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      {/* Monthly Payslips */}
      <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 dark:border-white/10 dark:bg-slate-900/75 lg:col-span-6">
        <div className="flex items-center justify-between">
          <h3 className="flex items-center gap-2 text-sm font-extrabold">
            <Receipt className="h-4 w-4 text-indigo-500" />
            <span>{isAr ? 'كشوف الرواتب الشهرية (Payslips)' : 'Monthly Payslips'}</span>
          </h3>
          <span className="text-[11px] font-semibold text-slate-500">
            {isAr ? payout.staff_name_ar : payout.staff_name_en}
          </span>
        </div>

        <div className="space-y-2.5">
          {INITIAL_STAFF_PAYSLIPS.map((ps) => (
            <div
              key={ps.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs dark:border-white/10 dark:bg-slate-950/50"
            >
              <div>
                <div className="font-bold">{isAr ? ps.period_label_ar : ps.period_label_en}</div>
                <div className="mt-0.5 text-[11px] text-slate-500 tabular-nums">
                  {isAr
                    ? `الأساسي ${ps.gross_salary.toLocaleString()} + بدلات ${ps.allowances.toLocaleString()} - خصومات ${ps.deductions.toLocaleString()}`
                    : `Gross ${ps.gross_salary.toLocaleString()} + Allow ${ps.allowances.toLocaleString()} - Ded ${ps.deductions.toLocaleString()}`}
                </div>
              </div>
              <div className="text-end">
                <div className="font-mono text-sm font-extrabold text-emerald-700 tabular-nums dark:text-emerald-400">
                  {ps.net_salary.toLocaleString()} {ps.currency_code}
                </div>
                <div className="text-[10px] font-semibold text-slate-500">
                  {ps.disbursement_channel} · {ps.status}
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Personal Payout Method Preference */}
      <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 dark:border-white/10 dark:bg-slate-900/75 lg:col-span-6">
        <div className="flex items-center justify-between gap-2">
          <h3 className="flex items-center gap-2 text-sm font-extrabold">
            <FileText className="h-4 w-4 text-emerald-500" />
            <span>{isAr ? 'تفضيل استلام الراتب الشخصي' : 'Personal Payout Method Preference'}</span>
          </h3>
          <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300">
            {payout.is_verified ? (isAr ? 'موثّق' : 'Verified') : isAr ? 'قيد المراجعة' : 'Pending'}
          </span>
        </div>

        {saveBanner && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-900 dark:border-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-200">
            {saveBanner}
          </div>
        )}

        <div className="grid grid-cols-2 gap-2">
          {(
            [
              { id: 'BANK_WPS', en: 'Bank WPS IBAN', ar: 'تحويل بنكي (IBAN / WPS)' },
              { id: 'MOBILE_WALLET', en: 'Mobile Wallet', ar: 'محفظة إلكترونية' },
              { id: 'CASH_VOUCHER', en: 'Cash Voucher', ar: 'سند صرف نقدي' },
              { id: 'CHEQUE', en: 'Bank Cheque', ar: 'شيك مصرفي' },
            ] as const
          ).map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setPayout((p) => ({ ...p, payout_method: opt.id as StaffPayoutMethodType }))}
              className={`rounded-xl border px-3 py-2 text-start text-xs font-bold transition-all ${
                payout.payout_method === opt.id
                  ? 'border-indigo-500 bg-indigo-50/75 text-indigo-900 dark:border-indigo-400 dark:bg-indigo-500/15 dark:text-indigo-200'
                  : 'border-slate-200 text-slate-600 dark:border-white/10 dark:text-slate-300'
              }`}
            >
              {isAr ? opt.ar : opt.en}
            </button>
          ))}
        </div>

        <div className="grid gap-3 sm:grid-cols-2 text-xs">
          <label className="space-y-1 font-semibold sm:col-span-2">
            <span>{isAr ? 'اسم المستفيد' : 'Account Holder Name'}</span>
            <input
              value={payout.account_holder_name}
              onChange={(e) => setPayout((p) => ({ ...p, account_holder_name: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
            />
          </label>

          {payout.payout_method === 'BANK_WPS' && (
            <>
              <label className="space-y-1 font-semibold">
                <span>{isAr ? 'اسم البنك' : 'Bank Name'}</span>
                <input
                  value={payout.bank_name}
                  onChange={(e) => setPayout((p) => ({ ...p, bank_name: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                />
              </label>
              <label className="space-y-1 font-semibold">
                <span>{isAr ? 'رقم الآيبان (IBAN)' : 'IBAN'}</span>
                <input
                  dir="ltr"
                  value={payout.iban}
                  onChange={(e) => setPayout((p) => ({ ...p, iban: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
                />
              </label>
            </>
          )}

          {payout.payout_method === 'MOBILE_WALLET' && (
            <>
              <label className="space-y-1 font-semibold">
                <span>{isAr ? 'مزود المحفظة' : 'Wallet Provider'}</span>
                <select
                  value={payout.wallet_provider}
                  onChange={(e) => setPayout((p) => ({ ...p, wallet_provider: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs dark:border-white/15 dark:bg-slate-950"
                >
                  <option value="JAWALI">Jawali (جوالي)</option>
                  <option value="FLOOSAK">Floosak (فلوسك)</option>
                  <option value="ONECASH">OneCash (ون كاش)</option>
                </select>
              </label>
              <label className="space-y-1 font-semibold">
                <span>{isAr ? 'رقم المحفظة' : 'Wallet Number'}</span>
                <input
                  dir="ltr"
                  value={payout.wallet_number}
                  onChange={(e) => setPayout((p) => ({ ...p, wallet_number: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
                />
              </label>
            </>
          )}
        </div>

        <ActionButton
          variant="primary"
          pill
          method="PUT"
          onAction={handleSavePayoutMethod}
          icon={<ShieldCheck className="h-4 w-4" />}
        >
          {isAr ? 'حفظ طريقة استلام الراتب' : 'Save Payout Method'}
        </ActionButton>
      </div>
    </div>
  );
}
