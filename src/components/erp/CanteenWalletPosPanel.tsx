import { useState } from 'react';
import {
  AlertOctagon,
  CheckCircle2,
  CreditCard,
  PlusCircle,
  QrCode,
  ShoppingBag,
  Wallet,
} from 'lucide-react';
import type { PortalLocale } from '../../utils/frontendPortalsLogic';
import {
  buildWalletTopupGlJournal,
  CANTEEN_MENU_ITEMS,
  evaluateCanteenPosCheckout,
  INITIAL_STUDENT_WALLETS,
  type BalancedGlJournalEntry,
  type CanteenMenuItem,
  type StudentWalletAccount,
} from '../../utils/phaseE4CampusLifeLogic';

interface CanteenWalletPosPanelProps {
  locale: PortalLocale;
}

export function CanteenWalletPosPanel({ locale }: CanteenWalletPosPanelProps) {
  const isAr = locale === 'ar';
  const [wallets, setWallets] = useState<StudentWalletAccount[]>(INITIAL_STUDENT_WALLETS);
  const [selectedWalletId, setSelectedWalletId] = useState<string>(INITIAL_STUDENT_WALLETS[0].walletId);
  const [badgeScanInput, setBadgeScanInput] = useState<string>(INITIAL_STUDENT_WALLETS[0].badgeQrCode);
  const [topupAmount, setTopupAmount] = useState<number>(5000);
  const [checkoutFeedback, setCheckoutFeedback] = useState<{
    type: 'ok' | 'blocked';
    text: string;
    journal?: BalancedGlJournalEntry;
  } | null>(null);
  const [txHistory, setTxHistory] = useState<
    Array<{ id: string; time: string; student: string; item: string; amount: number; glRef: string }>
  >([]);

  const activeWallet = wallets.find((w) => w.walletId === selectedWalletId) ?? wallets[0];

  function handleSelectBadge(code: string) {
    setBadgeScanInput(code);
    const match = wallets.find(
      (w) =>
        w.badgeQrCode.toLowerCase() === code.trim().toLowerCase() ||
        w.studentNo.toLowerCase() === code.trim().toLowerCase(),
    );
    if (match) {
      setSelectedWalletId(match.walletId);
      setCheckoutFeedback(null);
    }
  }

  function handlePurchase(item: CanteenMenuItem) {
    const res = evaluateCanteenPosCheckout(activeWallet, item);
    if (!res.allowed || !res.updatedWallet || !res.glJournal) {
      setCheckoutFeedback({
        type: 'blocked',
        text: isAr ? res.messageAr : res.messageEn,
      });
      return;
    }

    setWallets((prev) =>
      prev.map((w) => (w.walletId === activeWallet.walletId ? res.updatedWallet! : w)),
    );
    setCheckoutFeedback({
      type: 'ok',
      text: isAr ? res.messageAr : res.messageEn,
      journal: res.glJournal,
    });
    setTxHistory((prev) => [
      {
        id: `tx-${Date.now()}`,
        time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        student: isAr ? activeWallet.studentNameAr : activeWallet.studentNameEn,
        item: isAr ? item.nameAr : item.nameEn,
        amount: item.priceYer,
        glRef: res.glJournal!.journalRef,
      },
      ...prev,
    ]);
  }

  function handleTopup() {
    if (!Number.isFinite(topupAmount) || topupAmount <= 0) return;
    const gl = buildWalletTopupGlJournal(activeWallet.studentNo, topupAmount);
    setWallets((prev) =>
      prev.map((w) =>
        w.walletId === activeWallet.walletId ? { ...w, balanceYer: w.balanceYer + topupAmount } : w,
      ),
    );
    setCheckoutFeedback({
      type: 'ok',
      text: isAr
        ? `تم شحن المحفظة بمبلغ ${topupAmount.toLocaleString()} ر.ي وترحيل القيد المتوازن (مدين 1110 / دائن 2150).`
        : `Wallet topped up by ${topupAmount.toLocaleString()} YER — posted balanced GL (DR 1110 / CR 2150).`,
      journal: gl,
    });
  }

  function handleUpdateDailyCap(newCap: number) {
    if (!Number.isFinite(newCap) || newCap < 500) return;
    setWallets((prev) =>
      prev.map((w) => (w.walletId === activeWallet.walletId ? { ...w, dailyCapYer: newCap } : w)),
    );
  }

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-2.5">
            <Wallet className="h-5 w-5 text-slate-800" aria-hidden="true" />
            <div>
              <h2 className="font-display text-lg font-bold text-slate-900">
                {isAr
                  ? 'المحفظة الرقمية للطالب ونقطة بيع المقصف (POS)'
                  : 'Student Digital Wallet & Campus Canteen POS'}
              </h2>
              <p className="text-xs text-slate-500">
                {isAr
                  ? 'حساب التزامات المحافظ (GL 2150) · سقف إنفاق يومي · حظر تلقائي لمسببات الحساسية من ملف العيادة · مسح QR/RFID.'
                  : 'Prepaid Liability GL 2150 · Daily Spend Cap · Automatic Health/Clinic Allergen Blocking · QR/RFID Badge Checkout.'}
              </p>
            </div>
          </div>

          {/* QR / RFID Badge Scanner Input */}
          <div className="flex items-center gap-2">
            <div className="relative">
              <QrCode className="pointer-events-none absolute top-2.5 start-2.5 h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
              <input
                type="text"
                dir="ltr"
                value={badgeScanInput}
                onChange={(e) => handleSelectBadge(e.target.value)}
                placeholder="Scan RFID-FA-0412"
                className="rounded-lg border border-slate-300 py-1.5 ps-8 pe-3 font-mono text-xs text-slate-900 focus:border-slate-900 focus:outline-none"
              />
            </div>
          </div>
        </div>

        {/* Student Wallet Selector Cards */}
        <div className="grid gap-3 md:grid-cols-2">
          {wallets.map((w) => {
            const active = w.walletId === activeWallet.walletId;
            return (
              <button
                key={w.walletId}
                type="button"
                onClick={() => {
                  setSelectedWalletId(w.walletId);
                  setBadgeScanInput(w.badgeQrCode);
                  setCheckoutFeedback(null);
                }}
                className={`rounded-xl border p-4 text-start transition ${
                  active ? 'border-slate-900 bg-slate-50' : 'border-slate-200 bg-white hover:bg-slate-50'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="text-sm font-bold text-slate-900">
                    {isAr ? w.studentNameAr : w.studentNameEn}
                  </div>
                  <span className="font-mono text-[11px] font-semibold text-slate-600">
                    {w.badgeQrCode}
                  </span>
                </div>
                <div className="mt-2 grid grid-cols-3 gap-2 text-xs tabular-nums">
                  <div>
                    <div className="text-[11px] text-slate-500">{isAr ? 'الرصيد' : 'Balance'}</div>
                    <div className="font-mono font-bold text-slate-900">
                      {w.balanceYer.toLocaleString()} YER
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-500">{isAr ? 'الإنفاق اليومي' : 'Spent Today'}</div>
                    <div className="font-mono font-semibold text-slate-800">
                      {w.spentTodayYer.toLocaleString()} / {w.dailyCapYer.toLocaleString()}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-500">{isAr ? 'حساسية العيادة' : 'Clinic Allergies'}</div>
                    <div className="font-mono font-bold text-rose-700">
                      {w.allergies.join(', ')}
                    </div>
                  </div>
                </div>
              </button>
            );
          })}
        </div>

        {/* Feedback Banner */}
        {checkoutFeedback && (
          <div
            role="status"
            className={`rounded-xl border p-4 text-xs ${
              checkoutFeedback.type === 'blocked'
                ? 'border-rose-300 bg-rose-50 text-rose-900'
                : 'border-emerald-200 bg-emerald-50 text-emerald-900'
            }`}
          >
            <div className="flex items-start gap-2.5 font-semibold">
              {checkoutFeedback.type === 'blocked' ? (
                <AlertOctagon className="h-4 w-4 shrink-0 text-rose-600 mt-0.5" aria-hidden="true" />
              ) : (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600 mt-0.5" aria-hidden="true" />
              )}
              <div className="space-y-1">
                <div>{checkoutFeedback.text}</div>
                {checkoutFeedback.journal && (
                  <div className="font-mono text-[11px] text-emerald-800">
                    {checkoutFeedback.journal.journalRef} · DR {checkoutFeedback.journal.lines[0].accountCode}{' '}
                    {checkoutFeedback.journal.totalDebit.toLocaleString()} / CR{' '}
                    {checkoutFeedback.journal.lines[1].accountCode}{' '}
                    {checkoutFeedback.journal.totalCredit.toLocaleString()} YER
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Top-up & Daily Cap Controls */}
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <CreditCard className="h-4 w-4 text-slate-600" aria-hidden="true" />
            <span className="font-semibold text-slate-700">
              {isAr ? 'شحن المحفظة (DR 1110 / CR 2150):' : 'Top-Up Wallet (DR 1110 / CR 2150):'}
            </span>
            <input
              type="number"
              min={500}
              step={500}
              value={topupAmount}
              onChange={(e) => setTopupAmount(Number(e.target.value) || 0)}
              className="w-28 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs tabular-nums"
            />
            <button
              type="button"
              onClick={handleTopup}
              className="inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-semibold text-white whitespace-nowrap"
              style={{ backgroundColor: 'var(--brand-primary)' }}
            >
              <PlusCircle className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{isAr ? 'شحن فوري' : 'Post Top-Up'}</span>
            </button>
          </div>

          <div className="flex items-center gap-2">
            <span className="font-semibold text-slate-700">
              {isAr ? 'السقف اليومي (YER):' : 'Daily Cap (YER):'}
            </span>
            <input
              type="number"
              min={500}
              step={250}
              value={activeWallet.dailyCapYer}
              onChange={(e) => handleUpdateDailyCap(Number(e.target.value) || 1500)}
              className="w-24 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs tabular-nums"
            />
          </div>
        </div>

        {/* Canteen POS Catalog Grid */}
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-xs font-bold text-slate-900">
            <ShoppingBag className="h-4 w-4 text-slate-700" aria-hidden="true" />
            <span>
              {isAr
                ? `قائمة أصناف المقصف — مسح فوري لبطاقة ${activeWallet.badgeQrCode}`
                : `Canteen POS Menu — Instant Checkout for Badge ${activeWallet.badgeQrCode}`}
            </span>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {CANTEEN_MENU_ITEMS.map((item) => {
              const hasAllergyMatch = item.allergens.some((a) =>
                activeWallet.allergies.includes(a),
              );
              return (
                <div
                  key={item.sku}
                  className={`flex flex-col justify-between rounded-xl border p-4 ${
                    hasAllergyMatch ? 'border-rose-200 bg-rose-50/40' : 'border-slate-200 bg-white'
                  }`}
                >
                  <div>
                    <div className="flex items-center justify-between gap-2 text-[11px] font-mono text-slate-500">
                      <span>{item.sku}</span>
                      <span className="font-bold text-slate-900 tabular-nums">
                        {item.priceYer.toLocaleString()} YER
                      </span>
                    </div>
                    <div className="mt-1.5 text-xs font-bold text-slate-900">
                      {isAr ? item.nameAr : item.nameEn}
                    </div>
                    {item.allergens.length > 0 && (
                      <div className="mt-1 font-mono text-[11px] font-semibold text-rose-700">
                        {isAr ? 'مسببات حساسية:' : 'Allergens:'} {item.allergens.join(', ')}
                      </div>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => handlePurchase(item)}
                    className={`mt-3 w-full rounded-lg px-3 py-2 text-xs font-semibold transition ${
                      hasAllergyMatch
                        ? 'border border-rose-300 bg-white text-rose-700 hover:bg-rose-50'
                        : 'text-white hover:opacity-90'
                    }`}
                    style={hasAllergyMatch ? undefined : { backgroundColor: 'var(--brand-primary)' }}
                  >
                    {hasAllergyMatch
                      ? isAr
                        ? 'اختبار الحظر التلقائي للحساسية'
                        : 'Test Allergy Auto-Block'
                      : isAr
                        ? 'دفع عبر المحفظة (QR/RFID)'
                        : 'Checkout via Badge (GL 2150)'}
                  </button>
                </div>
              );
            })}
          </div>
        </div>

        {txHistory.length > 0 && (
          <div className="border-t border-slate-200 pt-4 space-y-2">
            <div className="text-xs font-bold text-slate-900">
              {isAr ? 'آخر عمليات نقطة البيع المرحلة للأستاذ العام' : 'Recent POS Transactions Posted to GL'}
            </div>
            <div className="divide-y divide-slate-100 text-xs">
              {txHistory.map((t) => (
                <div key={t.id} className="flex items-center justify-between py-2">
                  <span>
                    <span className="font-semibold text-slate-900">{t.student}</span> · {t.item}
                  </span>
                  <span className="font-mono text-slate-700 tabular-nums">
                    -{t.amount.toLocaleString()} YER · <span className="text-emerald-700">{t.glRef}</span>
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
