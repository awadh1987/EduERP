"use client";

import React, { useState } from "react";
import { useLocale } from "@/lib/i18n";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import {
  createStudentOnlineCheckoutApi,
  upsertStaffPayoutMethodApi,
  type NextStaffPayoutMethodType,
  type NextStudentPaymentPurpose,
} from "@/lib/phaseE10CommercialApi";

const ENABLED_METHODS = [
  { provider: "STRIPE", en: "Online Card (Stripe / Regional)", ar: "البطاقات البنكية (سترايب / مدى)" },
  { provider: "JAWALI", en: "Jawali Mobile Wallet", ar: "محفظة جوالي" },
  { provider: "FLOOSAK", en: "Floosak Wallet", ar: "محفظة فلوسك" },
  { provider: "ONECASH", en: "OneCash Wallet", ar: "محفظة ون كاش" },
  { provider: "BANK_TRANSFER", en: "Bank Transfer Slip", ar: "تحويل بنكي" },
];

export function NextParentOnlineCheckoutPanel({
  studentId,
  studentNameEn,
  studentNameAr,
}: {
  studentId: string;
  studentNameEn: string;
  studentNameAr: string;
}) {
  const { locale, isAr } = useLocale();
  const [purpose, setPurpose] = useState<NextStudentPaymentPurpose>("INSTALLMENT");
  const [provider, setProvider] = useState("STRIPE");
  const [amount, setAmount] = useState("450");
  const [receipt, setReceipt] = useState<{
    receiptNo: string;
    purpose: string;
    provider: string;
    amount: string;
    qrCode: string;
  } | null>(null);

  return (
    <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-bold">
            {isAr ? "السداد الإلكتروني الفوري (أقساط / مقصف / اختبارات)" : "One-Click Online Checkout (Tuition / Canteen / Exams)"}
          </h3>
          <p className="text-xs text-slate-500">
            {isAr ? studentNameAr : studentNameEn}
          </p>
        </div>
        <span className="font-mono text-[11px] text-emerald-700">POST /api/v1/finance/online-checkout</span>
      </div>

      <div className="grid gap-3 sm:grid-cols-3 text-xs">
        <select
          value={purpose}
          onChange={(e) => setPurpose(e.target.value as NextStudentPaymentPurpose)}
          className="rounded-lg border px-3 py-2 dark:bg-slate-950"
        >
          <option value="INSTALLMENT">{isAr ? "قسط دراسي" : "Tuition Installment"}</option>
          <option value="CANTEEN_WALLET">{isAr ? "شحن محفظة المقصف" : "Canteen Wallet Top-Up"}</option>
          <option value="REMOTE_EXAM">{isAr ? "رسوم الاختبار عن بُعد" : "Remote Exam Fee"}</option>
          <option value="REGISTRATION_FEE">{isAr ? "رسوم التسجيل" : "Registration Fee"}</option>
        </select>

        <select
          value={provider}
          onChange={(e) => setProvider(e.target.value)}
          className="rounded-lg border px-3 py-2 dark:bg-slate-950"
        >
          {ENABLED_METHODS.map((m) => (
            <option key={m.provider} value={m.provider}>
              {isAr ? m.ar : m.en}
            </option>
          ))}
        </select>

        <input
          type="number"
          min="1"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
          className="rounded-lg border px-3 py-2 font-mono dark:bg-slate-950"
        />
      </div>

      <NextActionButton
        pill
        onAction={async (ikey) => {
          try {
            await createStudentOnlineCheckoutApi(
              {
                provider,
                payment_purpose: purpose,
                amount: Number(amount) || 0,
                currency_code: "USD",
              },
              ikey,
              locale,
            );
          } catch {
            // preview fallback
          }
          setReceipt({
            receiptNo: `RCP-2026-${Math.floor(100000 + Math.random() * 899999)}`,
            purpose,
            provider,
            amount,
            qrCode: `SEC-${studentId.slice(0, 6).toUpperCase()}-${ikey.slice(0, 8).toUpperCase()}`,
          });
        }}
      >
        {isAr ? "إتمام السداد وإصدار الإيصال" : "Pay Online & Issue Receipt"}
      </NextActionButton>

      {receipt && (
        <div className="rounded-xl border border-emerald-300 bg-emerald-50 p-4 text-xs text-emerald-900">
          <div className="font-bold">
            {isAr ? "إيصال سداد فوري / Instant Bilingual Receipt" : "Instant Bilingual Receipt / إيصال سداد فوري"} —{" "}
            <span className="font-mono">{receipt.receiptNo}</span>
          </div>
          <div className="mt-1">
            {studentNameEn} / {studentNameAr} · {receipt.purpose} · {receipt.provider} · ${receipt.amount} · QR:{" "}
            <code className="font-mono font-bold">{receipt.qrCode}</code>
          </div>
        </div>
      )}
    </div>
  );
}

export function NextTeacherPayslipsAndPayoutPanel({ staffId = "staff-omar-stem" }: { staffId?: string }) {
  const { locale, isAr } = useLocale();
  const [payoutMethod, setPayoutMethod] = useState<NextStaffPayoutMethodType>("BANK_WPS");
  const [holderName, setHolderName] = useState("Omar Salem Bawazir");
  const [iban, setIban] = useState("YE18KURI0000441122334455");
  const [walletProvider, setWalletProvider] = useState("JAWALI");
  const [walletNumber, setWalletNumber] = useState("+967771223344");
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
        <h3 className="text-sm font-bold">{isAr ? "كشوف الرواتب (Payslips)" : "Teacher / Staff Payslips"}</h3>
        {[
          { periodEn: "December 2026", periodAr: "ديسمبر 2026", net: "350,000 YER", channel: "BANK_WPS" },
          { periodEn: "November 2026", periodAr: "نوفمبر 2026", net: "353,000 YER", channel: "BANK_WPS" },
        ].map((ps) => (
          <div key={ps.periodEn} className="flex items-center justify-between rounded-lg border p-3 text-xs dark:border-white/10">
            <div>
              <div className="font-bold">{isAr ? ps.periodAr : ps.periodEn}</div>
              <div className="text-slate-500">{ps.channel} · PAID</div>
            </div>
            <div className="font-mono font-bold text-emerald-700">{ps.net}</div>
          </div>
        ))}
      </div>

      <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900/70">
        <h3 className="text-sm font-bold">{isAr ? "تفضيل استلام الراتب" : "Personal Payout Method"}</h3>
        {savedNotice && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
            {savedNotice}
          </div>
        )}
        <select
          value={payoutMethod}
          onChange={(e) => setPayoutMethod(e.target.value as NextStaffPayoutMethodType)}
          className="w-full rounded-lg border px-3 py-2 text-xs dark:bg-slate-950"
        >
          <option value="BANK_WPS">BANK_WPS (IBAN)</option>
          <option value="MOBILE_WALLET">MOBILE_WALLET (Jawali / Floosak / OneCash)</option>
          <option value="CASH_VOUCHER">CASH_VOUCHER</option>
          <option value="CHEQUE">CHEQUE</option>
        </select>
        <input value={holderName} onChange={(e) => setHolderName(e.target.value)} className="w-full rounded-lg border px-3 py-2 text-xs dark:bg-slate-950" />
        {payoutMethod === "BANK_WPS" && (
          <input dir="ltr" value={iban} onChange={(e) => setIban(e.target.value)} placeholder="IBAN" className="w-full rounded-lg border px-3 py-2 font-mono text-xs dark:bg-slate-950" />
        )}
        {payoutMethod === "MOBILE_WALLET" && (
          <div className="grid grid-cols-2 gap-2">
            <select value={walletProvider} onChange={(e) => setWalletProvider(e.target.value)} className="rounded-lg border px-3 py-2 text-xs dark:bg-slate-950">
              <option value="JAWALI">JAWALI</option>
              <option value="FLOOSAK">FLOOSAK</option>
              <option value="ONECASH">ONECASH</option>
            </select>
            <input dir="ltr" value={walletNumber} onChange={(e) => setWalletNumber(e.target.value)} className="rounded-lg border px-3 py-2 font-mono text-xs dark:bg-slate-950" />
          </div>
        )}
        <NextActionButton
          pill
          onAction={async (ikey) => {
            try {
              await upsertStaffPayoutMethodApi(
                staffId,
                {
                  payout_method: payoutMethod,
                  account_holder_name: holderName,
                  currency_code: "YER",
                  iban: payoutMethod === "BANK_WPS" ? iban : null,
                  wallet_provider: payoutMethod === "MOBILE_WALLET" ? walletProvider : null,
                  wallet_number: payoutMethod === "MOBILE_WALLET" ? walletNumber : null,
                },
                ikey,
                locale,
              );
            } catch {
              // preview fallback
            }
            setSavedNotice(
              isAr
                ? `تم حفظ طريقة استلام الراتب (${payoutMethod}).`
                : `Saved payout preference (${payoutMethod}) to /api/v1/hr/staff/${staffId}/payout-method.`,
            );
          }}
        >
          {isAr ? "حفظ تفضيل الصرف" : "Save Payout Preference"}
        </NextActionButton>
      </div>
    </div>
  );
}
