"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  getPaymentProviderDefinition,
  resolveCollectionAccountForCurrency,
  type PaymentProviderCategory,
} from "@/lib/paymentProviders";

export interface PortalPaymentMethodItem {
  id: string;
  provider_code: string;
  category: PaymentProviderCategory;
  settlement_flow?: string;
  accent_color?: string;
  name_ar: string;
  name_en: string;
  supported_currencies: string[];
  public_config: Record<string, string>;
  is_sandbox: boolean;
  require_transfer_proof: boolean;
}

export interface PortalSubmissionItem {
  id: string;
  invoice_id: string;
  invoice_no: string;
  student_id: string;
  payment_method_id: string;
  provider_code: string;
  method_name_ar: string;
  method_name_en: string;
  amount: number;
  currency_code: string;
  reference_number: string;
  payer_phone_or_account?: string | null;
  proof_file_url?: string | null;
  flow_type: "ONLINE_API" | "TRANSFER_PROOF";
  status: "PENDING_REVIEW" | "APPROVED_POSTED" | "REJECTED" | "FAILED";
  review_note?: string | null;
  receipt_id?: string | null;
  receipt_number?: string | null;
  receipt_pdf_url?: string | null;
  created_at: string;
}

export interface PortalPayableInvoice {
  id: string;
  invoice_no: string;
  status: string;
  total_amount: number;
  paid_amount: number;
  currency_code: string;
  due_date?: string | null;
}

interface PortalCheckoutDrawerProps {
  open: boolean;
  invoice: PortalPayableInvoice | null;
  onClose: () => void;
  onSubmitted: () => Promise<void> | void;
}

export function PortalPaymentCheckoutDrawer({
  open,
  invoice,
  onClose,
  onSubmitted,
}: PortalCheckoutDrawerProps) {
  const { locale, isAr } = useLocale();
  const [methods, setMethods] = useState<PortalPaymentMethodItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [selectedMethodId, setSelectedMethodId] = useState<string>("");
  const [amount, setAmount] = useState<string>("");
  const [currencyCode, setCurrencyCode] = useState<string>("YER");
  const [referenceNo, setReferenceNo] = useState<string>("");
  const [payerPhone, setPayerPhone] = useState<string>("");
  const [proofFile, setProofFile] = useState<File | null>(null);
  const [copiedAccount, setCopiedAccount] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successInfo, setSuccessInfo] = useState<{
    status: string;
    receipt_number?: string | null;
    receipt_pdf_url?: string | null;
  } | null>(null);

  useEffect(() => {
    if (!open || !invoice) return;
    setErrorMsg(null);
    setSuccessInfo(null);
    const remaining = Math.max(0, Number(invoice.total_amount) - Number(invoice.paid_amount));
    setAmount(remaining > 0 ? remaining.toFixed(2) : "");
    setCurrencyCode((invoice.currency_code || "YER").toUpperCase());
    setReferenceNo("");
    setPayerPhone("");
    setProofFile(null);

    setLoading(true);
    clientApiFetch<PortalPaymentMethodItem[]>("/api/v1/portal/payment-methods", { locale })
      .then((res) => {
        const list = Array.isArray(res) ? res : [];
        setMethods(list);
        if (list.length > 0) {
          setSelectedMethodId((prev) => (list.some((x) => x.id === prev) ? prev : list[0].id));
        }
      })
      .catch((err: unknown) => {
        setErrorMsg(err instanceof Error ? err.message : "Failed to load payment methods.");
      })
      .finally(() => setLoading(false));
  }, [open, invoice, locale]);

  const activeMethod = useMemo(
    () => methods.find((m) => m.id === selectedMethodId) || null,
    [methods, selectedMethodId],
  );

  const collectionAccount = useMemo(
    () => resolveCollectionAccountForCurrency(activeMethod?.public_config, currencyCode),
    [activeMethod, currencyCode],
  );

  const isInstantCard = Boolean(
    activeMethod &&
      (activeMethod.category === "CARD_GATEWAY" ||
        (activeMethod.is_sandbox && activeMethod.settlement_flow === "INSTANT_API")),
  );

  async function copyCollectionAccount() {
    if (!collectionAccount?.value) return;
    try {
      await navigator.clipboard.writeText(collectionAccount.value);
      setCopiedAccount(true);
      setTimeout(() => setCopiedAccount(false), 2000);
    } catch {
      // ignore clipboard errors
    }
  }

  async function handleSubmit(flowOverride?: "ONLINE_API" | "TRANSFER_PROOF") {
    if (!invoice || !activeMethod || submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    setSuccessInfo(null);
    try {
      const flow = flowOverride || (isInstantCard ? "ONLINE_API" : "TRANSFER_PROOF");
      const fd = new FormData();
      fd.append("invoice_id", invoice.id);
      fd.append("payment_method_id", activeMethod.id);
      fd.append("amount", amount);
      fd.append("currency_code", currencyCode);
      fd.append("flow_type", flow);
      if (referenceNo.trim()) fd.append("reference_number", referenceNo.trim());
      if (payerPhone.trim()) fd.append("payer_phone_or_account", payerPhone.trim());
      if (proofFile) fd.append("proof_file", proofFile);

      const res = await clientApiFetch<{
        status: string;
        receipt_number?: string | null;
        portal_receipt_pdf_url?: string | null;
        receipt_pdf_url?: string | null;
      }>("/api/v1/portal/payments/submit", {
        method: "POST",
        body: fd,
        locale,
      });

      setSuccessInfo({
        status: res.status,
        receipt_number: res.receipt_number,
        receipt_pdf_url: res.portal_receipt_pdf_url || res.receipt_pdf_url,
      });
      await onSubmitted();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Payment submission failed.");
    } finally {
      setSubmitting(false);
    }
  }

  if (!open || !invoice) return null;

  const remaining = Math.max(0, Number(invoice.total_amount) - Number(invoice.paid_amount));

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-end bg-slate-950/60 backdrop-blur-xs sm:items-center sm:justify-center sm:p-4"
      onClick={onClose}
    >
      <div
        className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-t-3xl border border-slate-200 bg-white p-5 shadow-2xl sm:rounded-3xl dark:border-white/10 dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b pb-3 dark:border-white/10">
          <div>
            <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
              {isAr ? "💳 سداد الرسوم الدراسية" : "💳 Pay Tuition Invoice"}
            </h3>
            <p className="mt-0.5 font-mono text-xs text-slate-500">
              {invoice.invoice_no} · {isAr ? "المتبقي:" : "Due:"}{" "}
              <strong className="text-indigo-600 dark:text-indigo-400">
                {remaining.toFixed(2)} {invoice.currency_code}
              </strong>
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border px-2.5 py-1 text-xs font-bold hover:bg-slate-100 dark:border-white/15"
          >
            ✕
          </button>
        </div>

        {errorMsg && (
          <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-semibold text-rose-800">
            {errorMsg}
          </div>
        )}

        {successInfo ? (
          <div className="mt-4 space-y-4 rounded-2xl border border-emerald-200 bg-emerald-50 p-5 text-center text-xs text-emerald-950 dark:border-emerald-500/30 dark:bg-emerald-950/30 dark:text-emerald-100">
            <div className="text-2xl">{successInfo.status === "APPROVED_POSTED" ? "🎉" : "✅"}</div>
            <div className="text-sm font-extrabold">
              {successInfo.status === "APPROVED_POSTED"
                ? isAr
                  ? `تم السداد والترحيل الفوري وإصدار سند القبض ${successInfo.receipt_number || ""}!`
                  : `Payment Settled Instantly — Receipt ${successInfo.receipt_number || ""} Issued!`
                : isAr
                  ? "تم استلام إشعار السداد بنجاح وبانتظار مراجعة المحاسب"
                  : "Transfer Proof Submitted — Pending Accountant Verification"}
            </div>
            <p className="opacity-85">
              {successInfo.status === "APPROVED_POSTED"
                ? isAr
                  ? "يمكنك الآن تحميل سند القبض الرسمي المزود برمز التحقق QR."
                  : "You can download your Official QR-verified Receipt PDF immediately."
                : isAr
                  ? "بمجرد اعتماد المحاسب سيظهر سند القبض الرسمي (PDF + QR) تلقائياً في سجل الدفعات أدناه."
                  : "Once approved by Finance, your Official QR Receipt PDF will appear automatically below."}
            </p>
            <div className="flex flex-wrap justify-center gap-2 pt-1">
              {successInfo.receipt_pdf_url && (
                <a
                  href={`${successInfo.receipt_pdf_url}?lang=${locale}`}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-xl bg-emerald-600 px-4 py-2 font-bold text-white shadow-sm hover:bg-emerald-700"
                >
                  📄 {isAr ? "تحميل سند القبض الرسمي (QR PDF)" : "Download Official QR Receipt PDF"}
                </a>
              )}
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl border border-emerald-300 bg-white px-4 py-2 font-bold text-emerald-900"
              >
                {isAr ? "إغلاق" : "Close"}
              </button>
            </div>
          </div>
        ) : loading ? (
          <div className="py-10 text-center text-xs text-slate-500">
            {isAr ? "جاري تحميل قنوات الدفع المتاحة..." : "Loading available payment methods..."}
          </div>
        ) : methods.length === 0 ? (
          <div className="mt-4 rounded-xl border border-dashed p-6 text-center text-xs text-slate-500">
            {isAr
              ? "لم تقم الإدارة المالية بتفعيل طرق الدفع الإلكتروني في البوابة بعد."
              : "No portal payment methods have been enabled by Finance yet."}
          </div>
        ) : (
          <div className="mt-4 space-y-4 text-xs">
            {/* Step 1: Pick Method */}
            <div className="space-y-2">
              <div className="font-bold text-slate-700 dark:text-slate-200">
                {isAr ? "1. اختر طريقة الدفع" : "1. Choose Payment Method"}
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                {methods.map((m) => {
                  const defn = getPaymentProviderDefinition(m.provider_code);
                  const active = m.id === selectedMethodId;
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => setSelectedMethodId(m.id)}
                      className={`flex items-center gap-2.5 rounded-xl border p-3 text-start transition ${
                        active
                          ? "border-indigo-600 bg-indigo-50/80 ring-2 ring-indigo-500/20 dark:bg-indigo-950/50"
                          : "border-slate-200 hover:border-indigo-300 dark:border-white/10"
                      }`}
                    >
                      <span
                        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-base text-white"
                        style={{ backgroundColor: m.accent_color || defn?.accent_color || "#4F46E5" }}
                      >
                        {defn?.icon || "💳"}
                      </span>
                      <div className="min-w-0">
                        <div className="truncate font-bold text-slate-900 dark:text-white">
                          {isAr ? m.name_ar : m.name_en}
                        </div>
                        <div className="font-mono text-[10px] text-slate-500">
                          {(m.supported_currencies || []).join(" / ")}
                          {m.is_sandbox ? " · SANDBOX" : ""}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Step 2: Copyable Institution Collection Details */}
            {activeMethod && (
              <div className="rounded-2xl border border-indigo-200 bg-indigo-50/60 p-3.5 dark:border-indigo-500/30 dark:bg-indigo-950/30 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-bold text-indigo-950 dark:text-indigo-100">
                    {isAr ? activeMethod.name_ar : activeMethod.name_en}
                  </div>
                  {activeMethod.public_config?.bank_name && (
                    <span className="rounded bg-white px-2 py-0.5 text-[11px] font-semibold text-indigo-800 dark:bg-slate-900 dark:text-indigo-200">
                      {activeMethod.public_config.bank_name}
                    </span>
                  )}
                </div>

                {activeMethod.public_config?.account_name && (
                  <div className="text-[11px] text-slate-700 dark:text-slate-300">
                    {isAr ? "اسم المستفيد:" : "Account Name:"}{" "}
                    <strong>{activeMethod.public_config.account_name}</strong>
                  </div>
                )}

                {collectionAccount && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-200 bg-white px-3 py-2 dark:border-white/10 dark:bg-slate-950">
                    <div>
                      <div className="text-[10px] font-semibold text-slate-500">
                        {isAr ? collectionAccount.label_ar : collectionAccount.label_en}
                      </div>
                      <code dir="ltr" className="font-mono text-sm font-extrabold text-indigo-700 dark:text-indigo-300">
                        {collectionAccount.value}
                      </code>
                    </div>
                    <button
                      type="button"
                      onClick={() => void copyCollectionAccount()}
                      className="rounded-lg bg-indigo-600 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-indigo-700"
                    >
                      {copiedAccount ? (isAr ? "✓ تم النسخ" : "✓ Copied") : isAr ? "📋 نسخ الرقم" : "📋 Copy"}
                    </button>
                  </div>
                )}

                {(isAr ? activeMethod.public_config?.instructions_ar : activeMethod.public_config?.instructions_en) && (
                  <p className="text-[11px] leading-relaxed text-slate-700 dark:text-slate-300">
                    {isAr
                      ? activeMethod.public_config.instructions_ar
                      : activeMethod.public_config.instructions_en}
                  </p>
                )}
              </div>
            )}

            {/* Step 3: Payment Details & Proof Upload */}
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="font-semibold text-slate-600 dark:text-slate-300">
                  {isAr ? "المبلغ المسدد" : "Amount"} *
                </span>
                <input
                  required
                  type="number"
                  step="0.01"
                  min="0.01"
                  max={remaining > 0 ? remaining : undefined}
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                  className="w-full rounded-xl border px-3 py-2 font-mono dark:bg-slate-950"
                />
              </label>

              <label className="space-y-1">
                <span className="font-semibold text-slate-600 dark:text-slate-300">
                  {isAr ? "العملة" : "Currency"}
                </span>
                <select
                  value={currencyCode}
                  onChange={(e) => setCurrencyCode(e.target.value)}
                  className="w-full rounded-xl border px-3 py-2 font-mono dark:bg-slate-950"
                >
                  {(activeMethod?.supported_currencies?.length
                    ? activeMethod.supported_currencies
                    : [invoice.currency_code || "YER"]
                  ).map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </label>

              {!isInstantCard && (
                <>
                  <label className="space-y-1">
                    <span className="font-semibold text-slate-600 dark:text-slate-300">
                      {isAr ? "رقم العملية / السند / الحوالة" : "Transfer / Transaction Reference"} *
                    </span>
                    <input
                      required
                      dir="ltr"
                      value={referenceNo}
                      onChange={(e) => setReferenceNo(e.target.value)}
                      placeholder="e.g. KRM-88920144"
                      className="w-full rounded-xl border px-3 py-2 font-mono dark:bg-slate-950"
                    />
                  </label>

                  <label className="space-y-1">
                    <span className="font-semibold text-slate-600 dark:text-slate-300">
                      {isAr ? "رقم الجوال أو الحساب المحوّل منه" : "Sender Phone / Account"}
                    </span>
                    <input
                      dir="ltr"
                      value={payerPhone}
                      onChange={(e) => setPayerPhone(e.target.value)}
                      placeholder="77XXXXXXX"
                      className="w-full rounded-xl border px-3 py-2 font-mono dark:bg-slate-950"
                    />
                  </label>

                  <label className="space-y-1 sm:col-span-2">
                    <span className="font-semibold text-slate-600 dark:text-slate-300">
                      {isAr
                        ? `صورة إيصال التحويل أو ملف PDF (حتى 4 MB)${activeMethod?.require_transfer_proof ? " *" : " (اختياري)"}`
                        : `Receipt Image or PDF (max 4 MB)${activeMethod?.require_transfer_proof ? " *" : " (optional)"}`}
                    </span>
                    <input
                      type="file"
                      accept="image/png,image/jpeg,image/webp,application/pdf"
                      onChange={(e) => setProofFile(e.target.files?.[0] || null)}
                      className="w-full rounded-xl border border-dashed p-2.5 text-xs dark:bg-slate-950"
                    />
                  </label>
                </>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2 border-t pt-3 dark:border-white/10">
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl border px-4 py-2 font-bold text-slate-600 hover:bg-slate-50 dark:border-white/15 dark:text-slate-300"
              >
                {isAr ? "إلغاء" : "Cancel"}
              </button>

              {activeMethod?.is_sandbox && (
                <button
                  type="button"
                  disabled={submitting || !amount}
                  onClick={() => void handleSubmit("ONLINE_API")}
                  className="rounded-xl bg-emerald-600 px-4 py-2 font-bold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-60"
                >
                  {submitting
                    ? isAr
                      ? "جاري السداد..."
                      : "Processing..."
                    : isAr
                      ? "⚡ سداد إلكتروني فوري (Sandbox)"
                      : "⚡ Instant Sandbox Pay"}
                </button>
              )}

              {!isInstantCard && (
                <button
                  type="button"
                  disabled={submitting || !amount || !referenceNo.trim()}
                  onClick={() => void handleSubmit("TRANSFER_PROOF")}
                  className="rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-60"
                >
                  {submitting
                    ? isAr
                      ? "جاري الإرسال..."
                      : "Submitting..."
                    : isAr
                      ? "📤 إرسال إشعار السداد للمراجعة"
                      : "📤 Submit Transfer Proof"}
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export function PortalPaymentSubmissionsTracker({
  studentId,
  refreshKey,
}: {
  studentId?: string;
  refreshKey: number;
}) {
  const { locale, isAr } = useLocale();
  const [items, setItems] = useState<PortalSubmissionItem[]>([]);

  const load = useCallback(async () => {
    if (!studentId) {
      setItems([]);
      return;
    }
    try {
      const res = await clientApiFetch<PortalSubmissionItem[]>(
        `/api/v1/portal/payments/submissions?student_id=${encodeURIComponent(studentId)}`,
        { locale },
      );
      setItems(Array.isArray(res) ? res : []);
    } catch {
      setItems([]);
    }
  }, [studentId, locale]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  if (items.length === 0) return null;

  return (
    <div className="space-y-3 rounded-xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-bold">
          {isAr ? "🧾 سجل طلبات السداد الإلكتروني وسندات القبض الرسمية" : "🧾 Electronic Payment Submissions & Official Receipts"}
        </h3>
        <span className="font-mono text-xs text-slate-500">{items.length}</span>
      </div>
      <div className="space-y-2 text-xs">
        {items.map((sub) => (
          <div
            key={sub.id}
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3 dark:border-white/10"
          >
            <div className="space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono font-bold">{sub.invoice_no}</span>
                <span>· {isAr ? sub.method_name_ar : sub.method_name_en}</span>
                <span className="font-mono font-bold text-indigo-700 dark:text-indigo-300">
                  {sub.amount.toFixed(2)} {sub.currency_code}
                </span>
              </div>
              <div className="text-[11px] text-slate-500">
                {isAr ? "المرجع:" : "Ref:"} <span className="font-mono">{sub.reference_number}</span>
                {sub.review_note && (
                  <span className="ms-2 text-rose-600 dark:text-rose-400">
                    · {isAr ? "ملاحظة:" : "Note:"} {sub.review_note}
                  </span>
                )}
              </div>
            </div>
            <div className="flex items-center gap-2">
              <span
                className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                  sub.status === "APPROVED_POSTED"
                    ? "bg-emerald-100 text-emerald-800"
                    : sub.status === "REJECTED"
                      ? "bg-rose-100 text-rose-800"
                      : "bg-amber-100 text-amber-800"
                }`}
              >
                {sub.status === "APPROVED_POSTED"
                  ? isAr
                    ? "معتمد ومرحّل"
                    : "Approved"
                  : sub.status === "REJECTED"
                    ? isAr
                      ? "مرفوض"
                      : "Rejected"
                    : isAr
                      ? "بانتظار مراجعة المحاسب"
                      : "Pending Review"}
              </span>
              {sub.status === "APPROVED_POSTED" && sub.receipt_pdf_url && (
                <a
                  href={`${sub.receipt_pdf_url}?lang=${locale}`}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-lg bg-indigo-600 px-3 py-1 text-[11px] font-bold text-white hover:bg-indigo-700"
                >
                  📄 {isAr ? `سند القبض QR (${sub.receipt_number})` : `QR Receipt (${sub.receipt_number})`}
                </a>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
