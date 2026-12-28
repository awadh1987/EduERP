"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import {
  getPaymentProviderDefinition,
  getProviderCategoryLabel,
  resolveCollectionAccountForCurrency,
  type PaymentProviderCategory,
} from "@/lib/paymentProviders";
import { DraftStatusBar, usePersistedFormDraft } from "@/lib/useFormDraft";
import { ConfirmDeleteModal, CrudEmptyState, CrudModal, CrudToolbar } from "@/components/shared/CrudPrimitives";
import StructuredPaymentGatewayForm, {
  buildPublicConfigPayload,
  createEmptyGatewayDraft,
  type GatewayTestResult,
  type GlAccountOption,
  type StructuredGatewayDraftState,
} from "@/components/shared/StructuredPaymentGatewayForm";

export interface TenantPaymentMethodRow {
  id: string;
  provider_code: string;
  category: PaymentProviderCategory;
  settlement_flow?: string;
  accent_color?: string;
  name_ar: string;
  name_en: string;
  supported_currencies: string[];
  public_config: Record<string, string>;
  gl_account_id?: string | null;
  gl_account_code?: string | null;
  gl_account_name_ar?: string | null;
  gl_account_name_en?: string | null;
  is_enabled: boolean;
  is_sandbox: boolean;
  allow_portal_checkout: boolean;
  require_transfer_proof: boolean;
  sort_order: number;
  has_secret: boolean;
  secret_masked?: string | null;
  masked_secrets?: Record<string, string>;
}

export interface StudentPaymentSubmissionRow {
  id: string;
  invoice_id: string;
  invoice_no: string;
  invoice_net_amount: number;
  invoice_paid_amount: number;
  invoice_remaining_balance: number;
  invoice_status: string;
  student_id: string;
  admission_no: string;
  student_name_ar: string;
  student_name_en: string;
  payment_method_id: string;
  provider_code: string;
  method_category: string;
  method_name_ar: string;
  method_name_en: string;
  gl_account_code?: string | null;
  amount: number;
  currency_code: string;
  reference_number: string;
  payer_phone_or_account?: string | null;
  proof_file_url?: string | null;
  flow_type: "ONLINE_API" | "TRANSFER_PROOF";
  status: "PENDING_REVIEW" | "APPROVED_POSTED" | "REJECTED" | "FAILED";
  review_note?: string | null;
  reviewed_at?: string | null;
  receipt_id?: string | null;
  receipt_number?: string | null;
  receipt_pdf_url?: string | null;
  journal_entry_id?: string | null;
  created_at: string;
}

// =====================================================================
// 1. Tenant Payment Methods Manager Tab (`💳 بوابات وطرق الدفع الإلكتروني`)
// =====================================================================
export function TenantPaymentMethodsTab() {
  const { locale, isAr, brand } = useLocale();
  const [methods, setMethods] = useState<TenantPaymentMethodRow[]>([]);
  const [glAccounts, setGlAccounts] = useState<GlAccountOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingMethod, setEditingMethod] = useState<TenantPaymentMethodRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [formErr, setFormErr] = useState<string | null>(null);
  const [deletingMethod, setDeletingMethod] = useState<TenantPaymentMethodRow | null>(null);

  // Secret fields live in volatile React state ONLY — never written to Web Storage
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<GatewayTestResult | null>(null);

  const initialDraft = useMemo(() => createEmptyGatewayDraft(), []);
  const methodDraft = usePersistedFormDraft<StructuredGatewayDraftState>(
    "tenant_payment_method",
    initialDraft,
    {
      enabled: !editingMethod,
      excludeKeys: ["secrets", "api_secret", "secret_key", "webhook_secret", "server_key", "api_key"],
    },
  );

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [mRes, gRes] = await Promise.all([
        clientApiFetch<TenantPaymentMethodRow[]>("/api/v1/finance/payment-methods", { locale }),
        clientApiFetch<GlAccountOption[]>("/api/v1/finance/payment-methods/gl-accounts", { locale }).catch(() => []),
      ]);
      setMethods(Array.isArray(mRes) ? mRes : []);
      setGlAccounts(Array.isArray(gRes) ? gRes : []);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load tenant payment methods.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  function openCreate() {
    setEditingMethod(null);
    setFormErr(null);
    setSecrets({});
    setTestResult(null);
    methodDraft.hydrateDraft(createEmptyGatewayDraft());
    setModalOpen(true);
  }

  function openEdit(m: TenantPaymentMethodRow) {
    setEditingMethod(m);
    setFormErr(null);
    setSecrets({});
    setTestResult(null);
    const defn = getPaymentProviderDefinition(m.provider_code);
    const knownKeys = new Set((defn?.public_fields || []).map((f) => f.key));
    const structuredPub: Record<string, string> = {};
    const extraPub: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(m.public_config || {})) {
      if (knownKeys.size === 0 || knownKeys.has(k)) {
        structuredPub[k] = String(v ?? "");
      } else {
        extraPub[k] = v;
      }
    }
    methodDraft.setValues({
      provider_code: m.provider_code,
      category: m.category,
      adapter_type: defn?.adapter_type || "MOBILE_WALLET",
      name_ar: m.name_ar,
      name_en: m.name_en,
      supported_currencies: m.supported_currencies?.length ? m.supported_currencies : ["YER", "SAR", "USD"],
      public_config: structuredPub,
      extra_public_json: Object.keys(extraPub).length ? JSON.stringify(extraPub, null, 2) : "",
      gl_account_id: m.gl_account_id || "",
      is_enabled: Boolean(m.is_enabled),
      is_sandbox: Boolean(m.is_sandbox),
      allow_portal_checkout: Boolean(m.allow_portal_checkout),
      require_transfer_proof: Boolean(m.require_transfer_proof),
      sort_order: m.sort_order ?? 100,
    });
    setModalOpen(true);
  }

  async function handleSave() {
    setBusy(true);
    setFormErr(null);
    try {
      const publicConfig = buildPublicConfigPayload(methodDraft.values);
      const nonEmptySecrets: Record<string, string> = {};
      for (const [k, v] of Object.entries(secrets)) {
        if (v && v.trim()) nonEmptySecrets[k] = v.trim();
      }
      const body = {
        provider_code: methodDraft.values.provider_code.trim().toUpperCase(),
        category: methodDraft.values.category,
        name_ar: methodDraft.values.name_ar.trim(),
        name_en: methodDraft.values.name_en.trim() || methodDraft.values.name_ar.trim(),
        supported_currencies: methodDraft.values.supported_currencies,
        public_config: publicConfig,
        ...(Object.keys(nonEmptySecrets).length > 0 ? { secrets: nonEmptySecrets } : {}),
        gl_account_id: methodDraft.values.gl_account_id || null,
        is_enabled: methodDraft.values.is_enabled,
        is_sandbox: methodDraft.values.is_sandbox,
        allow_portal_checkout: methodDraft.values.allow_portal_checkout,
        require_transfer_proof: methodDraft.values.require_transfer_proof,
        sort_order: Number(methodDraft.values.sort_order) || 100,
      };

      if (editingMethod) {
        await clientApiFetch(`/api/v1/finance/payment-methods/${editingMethod.id}`, {
          method: "PUT",
          body: JSON.stringify(body),
          locale,
        });
      } else {
        await clientApiFetch("/api/v1/finance/payment-methods", {
          method: "POST",
          body: JSON.stringify(body),
          locale,
        });
        methodDraft.clearDraft(createEmptyGatewayDraft());
      }
      setSecrets({});
      setModalOpen(false);
      setNotice(isAr ? "تم حفظ بوابة / طريقة الدفع بنجاح." : "Payment method saved successfully.");
      await loadData();
    } catch (err: unknown) {
      setFormErr(err instanceof Error ? err.message : "Failed to save payment method.");
    } finally {
      setBusy(false);
    }
  }

  async function handleToggle(m: TenantPaymentMethodRow, patch: Partial<TenantPaymentMethodRow>) {
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/finance/payment-methods/${m.id}/toggle`, {
        method: "PATCH",
        body: JSON.stringify(patch),
        locale,
      });
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to toggle payment method.");
    }
  }

  async function handleTestConfig(): Promise<GatewayTestResult | null> {
    if (!editingMethod) {
      setTestResult({
        ok: true,
        message_ar: "احفظ القناة أولاً لتشغيل فحص الاعتماد المشفّر من الخادم، أو تأكد من تعبئة أرقام الحسابات أعلاه.",
        message_en: "Save the method first to run live encrypted credential validation on the server.",
      });
      return null;
    }
    setTesting(true);
    try {
      const publicConfig = buildPublicConfigPayload(methodDraft.values);
      const res = await clientApiFetch<GatewayTestResult>(
        `/api/v1/finance/payment-methods/${editingMethod.id}/test`,
        {
          method: "POST",
          body: JSON.stringify({
            public_config: publicConfig,
            secrets,
            supported_currencies: methodDraft.values.supported_currencies,
            is_sandbox: methodDraft.values.is_sandbox,
          }),
          locale,
        },
      );
      setTestResult(res);
      return res;
    } catch (err: unknown) {
      const failRes: GatewayTestResult = {
        ok: false,
        message_ar: err instanceof Error ? err.message : "فشل اختبار الإعدادات.",
        message_en: err instanceof Error ? err.message : "Configuration validation failed.",
      };
      setTestResult(failRes);
      return failRes;
    } finally {
      setTesting(false);
    }
  }

  const tenantWebhookUrl = useMemo(() => {
    const slug = brand.slug || "tenant";
    const prov = (methodDraft.values.provider_code || "provider").toLowerCase();
    return `https://${slug}.edu-ye.online/api/v1/webhooks/tenant-payments/${slug}/${prov}`;
  }, [brand.slug, methodDraft.values.provider_code]);

  return (
    <div className="space-y-4">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
          {errorMsg}
        </div>
      )}

      <CrudToolbar
        isAr={isAr}
        title={isAr ? "💳 بوابات وطرق الدفع الإلكتروني (محافظ يمنية، بنوك، وبطاقات)" : "💳 Payment Methods & Gateways (Yemeni Wallets, Banks & Cards)"}
        totalCount={methods.length}
        addLabelAr="إضافة طريقة / بوابة دفع"
        addLabelEn="Add Payment Method"
        onAdd={openCreate}
        onRefresh={loadData}
      />

      {loading ? (
        <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500">
          {isAr ? "جاري تحميل بوابات وطرق الدفع..." : "Loading payment methods..."}
        </div>
      ) : methods.length === 0 ? (
        <CrudEmptyState
          isAr={isAr}
          titleAr="لم يتم تفعيل أي طريقة دفع إلكتروني بعد"
          titleEn="No payment methods configured yet"
          ctaLabelAr="إضافة الكريمي / جوالي / بوابة دفع"
          ctaLabelEn="Add Kuraimi / Jawali / Card Gateway"
          onAdd={openCreate}
        />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {methods.map((m) => {
            const defn = getPaymentProviderDefinition(m.provider_code);
            const acct = resolveCollectionAccountForCurrency(m.public_config, m.supported_currencies?.[0] || "YER");
            return (
              <div
                key={m.id}
                className="flex flex-col justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900/70"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-start gap-3">
                    <span
                      className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-lg text-white shadow-sm"
                      style={{ backgroundColor: m.accent_color || defn?.accent_color || "#4F46E5" }}
                    >
                      {defn?.icon || "💳"}
                    </span>
                    <div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-sm font-bold text-slate-900 dark:text-white">
                          {isAr ? m.name_ar : m.name_en}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            m.is_enabled
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200"
                              : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                          }`}
                        >
                          {m.is_enabled ? (isAr ? "مفعّلة" : "Active") : isAr ? "معطّلة" : "Disabled"}
                        </span>
                        {m.is_sandbox && (
                          <span className="rounded-full bg-amber-100 px-2 py-0.5 font-mono text-[10px] font-bold text-amber-800">
                            SANDBOX
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 font-mono text-[11px] text-slate-500">
                        {m.provider_code} · {getProviderCategoryLabel(m.category, isAr)}
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                        <span className="rounded bg-indigo-50 px-2 py-0.5 font-mono font-semibold text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-200">
                          GL {m.gl_account_code || "1102"}
                        </span>
                        {(m.supported_currencies || []).map((cur) => (
                          <span
                            key={cur}
                            className="rounded bg-slate-100 px-1.5 py-0.5 font-mono font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-200"
                          >
                            {cur}
                          </span>
                        ))}
                        {m.has_secret && (
                          <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-emerald-700">
                            🔐 {m.secret_masked || "••••"}
                          </span>
                        )}
                      </div>
                      {acct && (
                        <div className="mt-1.5 text-[11px] text-slate-600 dark:text-slate-300">
                          {isAr ? acct.label_ar : acct.label_en}:{" "}
                          <code dir="ltr" className="font-mono font-bold text-slate-900 dark:text-white">
                            {acct.value}
                          </code>
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-[11px] dark:border-white/10">
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => void handleToggle(m, { is_enabled: !m.is_enabled })}
                      className={`rounded-lg px-2.5 py-1 font-bold ${
                        m.is_enabled
                          ? "border border-slate-200 text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:text-slate-200"
                          : "bg-emerald-600 text-white hover:bg-emerald-700"
                      }`}
                    >
                      {m.is_enabled ? (isAr ? "إيقاف" : "Disable") : isAr ? "تفعيل" : "Enable"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleToggle(m, { allow_portal_checkout: !m.allow_portal_checkout })}
                      className="rounded-lg border border-slate-200 px-2.5 py-1 font-semibold text-slate-600 hover:bg-slate-50 dark:border-white/10 dark:text-slate-300"
                    >
                      {m.allow_portal_checkout
                        ? isAr
                          ? "✓ ظاهر بالبوابة"
                          : "✓ Portal On"
                        : isAr
                          ? "مخفي بالبوابة"
                          : "Portal Off"}
                    </button>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => openEdit(m)}
                      className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/30 dark:bg-indigo-950/50 dark:text-indigo-200"
                    >
                      {isAr ? "إعدادات وحسابات" : "Configure"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeletingMethod(m)}
                      className="rounded-lg border border-rose-200 px-2.5 py-1 font-semibold text-rose-700 hover:bg-rose-50"
                    >
                      {isAr ? "حذف" : "Delete"}
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <CrudModal
        open={modalOpen}
        isAr={isAr}
        maxWidthClass="max-w-3xl"
        hasUnsavedDraft={!editingMethod && methodDraft.isDirty}
        title={
          editingMethod
            ? isAr
              ? `تعديل بوابة / طريقة الدفع (${editingMethod.name_ar})`
              : `Configure Payment Method (${editingMethod.name_en})`
            : isAr
              ? "إضافة بوابة أو محفظة دفع إلكتروني"
              : "Add Payment Method / Gateway"
        }
        onClose={() => setModalOpen(false)}
        onSubmit={handleSave}
        busy={busy}
        error={formErr}
      >
        {!editingMethod && (
          <DraftStatusBar
            isAr={isAr}
            hasRestoredDraft={methodDraft.hasRestoredDraft}
            isDirty={methodDraft.isDirty}
            lastSavedAt={methodDraft.lastSavedAt}
            onReset={() => methodDraft.clearDraft(createEmptyGatewayDraft())}
          />
        )}
        <StructuredPaymentGatewayForm
          mode="tenant"
          isAr={isAr}
          isEditing={Boolean(editingMethod)}
          draft={methodDraft.values}
          onDraftChange={(patch) => methodDraft.patchValues(patch)}
          secrets={secrets}
          onSecretsChange={setSecrets}
          maskedSecrets={editingMethod?.masked_secrets || {}}
          webhookUrl={tenantWebhookUrl}
          glAccounts={glAccounts}
          onTestConfig={handleTestConfig}
          testing={testing}
          testResult={testResult}
        />
      </CrudModal>

      <ConfirmDeleteModal
        open={Boolean(deletingMethod)}
        isAr={isAr}
        itemLabel={deletingMethod ? `${deletingMethod.name_ar} (${deletingMethod.provider_code})` : ""}
        busy={busy}
        onCancel={() => setDeletingMethod(null)}
        onConfirm={async () => {
          if (!deletingMethod) return;
          setBusy(true);
          try {
            await clientApiFetch(`/api/v1/finance/payment-methods/${deletingMethod.id}`, {
              method: "DELETE",
              locale,
            });
            setDeletingMethod(null);
            setNotice(isAr ? "تم حذف طريقة الدفع." : "Payment method deleted.");
            await loadData();
          } catch (err: unknown) {
            setErrorMsg(err instanceof Error ? err.message : "Failed to delete payment method.");
            setDeletingMethod(null);
          } finally {
            setBusy(false);
          }
        }}
      />
    </div>
  );
}

// =====================================================================
// 2. Accountant Payment Submissions Verification Queue (`🧾 مراجعة إشعارات السداد الإلكتروني`)
// =====================================================================
export function TenantPaymentSubmissionsTab({
  onPendingCountChange,
}: {
  onPendingCountChange?: (count: number) => void;
}) {
  const { locale, isAr } = useLocale();
  const [statusFilter, setStatusFilter] = useState<"PENDING_REVIEW" | "APPROVED_POSTED" | "REJECTED" | "ALL">(
    "PENDING_REVIEW",
  );
  const [items, setItems] = useState<StudentPaymentSubmissionRow[]>([]);
  const [pendingCount, setPendingCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [actionBusyId, setActionBusyId] = useState<string | null>(null);

  const [previewItem, setPreviewItem] = useState<StudentPaymentSubmissionRow | null>(null);
  const [rejectItem, setRejectItem] = useState<StudentPaymentSubmissionRow | null>(null);
  const [rejectNote, setRejectNote] = useState("");

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{
        pending_count: number;
        items: StudentPaymentSubmissionRow[];
      }>(`/api/v1/finance/payment-submissions?status=${statusFilter}`, { locale });
      setItems(Array.isArray(res?.items) ? res.items : []);
      const pc = Number(res?.pending_count || 0);
      setPendingCount(pc);
      onPendingCountChange?.(pc);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load payment submissions.");
    } finally {
      setLoading(false);
    }
  }, [locale, statusFilter, onPendingCountChange]);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  async function handleApprove(sub: StudentPaymentSubmissionRow) {
    if (actionBusyId) return;
    setActionBusyId(sub.id);
    setNotice(null);
    setErrorMsg(null);
    try {
      const res = await clientApiFetch<{
        receipt_number: string;
        debit_account_code: string;
        invoice_status: string;
      }>(`/api/v1/finance/payment-submissions/${sub.id}/approve`, {
        method: "POST",
        body: JSON.stringify({ review_note: isAr ? "معتمد ومرحّل للأستاذ العام" : "Approved & posted to GL" }),
        locale,
      });
      setNotice(
        isAr
          ? `✅ تم اعتماد السداد وإصدار سند القبض ${res.receipt_number} وترحيل القيد لحساب GL ${res.debit_account_code}.`
          : `✅ Approved payment, issued receipt ${res.receipt_number}, and posted GL debit to ${res.debit_account_code}.`,
      );
      setPreviewItem(null);
      await loadQueue();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to approve payment submission.");
    } finally {
      setActionBusyId(null);
    }
  }

  async function handleReject() {
    if (!rejectItem || actionBusyId) return;
    setActionBusyId(rejectItem.id);
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch(`/api/v1/finance/payment-submissions/${rejectItem.id}/reject`, {
        method: "POST",
        body: JSON.stringify({
          review_note:
            rejectNote.trim() ||
            (isAr ? "تعذر مطابقة رقم الحوالة أو صورة الإيصال." : "Unable to verify transfer reference/proof."),
        }),
        locale,
      });
      setNotice(
        isAr
          ? `تم رفض إشعار السداد (${rejectItem.reference_number}) وإشعار الطالب بالملاحظة.`
          : `Rejected submission ${rejectItem.reference_number}.`,
      );
      setRejectItem(null);
      setRejectNote("");
      await loadQueue();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to reject submission.");
    } finally {
      setActionBusyId(null);
    }
  }

  return (
    <div className="space-y-4">
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800">
          {errorMsg}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-3 dark:border-white/10 dark:bg-slate-900/70">
        <div className="flex flex-wrap items-center gap-1.5">
          {(
            [
              ["PENDING_REVIEW", isAr ? `بانتظار المراجعة (${pendingCount})` : `Pending (${pendingCount})`],
              ["APPROVED_POSTED", isAr ? "معتمد ومرحّل" : "Approved & Posted"],
              ["REJECTED", isAr ? "مرفوض" : "Rejected"],
              ["ALL", isAr ? "الكل" : "All"],
            ] as const
          ).map(([st, label]) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`rounded-xl px-3 py-1.5 text-xs font-bold transition ${
                statusFilter === st
                  ? "bg-indigo-600 text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={() => void loadQueue()}
          className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold hover:bg-slate-50 dark:border-white/10"
        >
          {isAr ? "↻ تحديث القائمة" : "↻ Refresh"}
        </button>
      </div>

      {loading ? (
        <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500">
          {isAr ? "جاري تحميل إشعارات السداد..." : "Loading payment submissions..."}
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 p-8 text-center text-xs text-slate-500 dark:border-white/15">
          {isAr
            ? "لا توجد إشعارات سداد إلكتروني ضمن هذا الفلتر حالياً."
            : "No student payment submissions match this filter."}
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((sub) => (
            <div
              key={sub.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-white/10 dark:bg-slate-900/70"
            >
              <div className="space-y-1 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-bold text-slate-900 dark:text-white">
                    {isAr ? sub.student_name_ar : sub.student_name_en}
                  </span>
                  <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                    {sub.admission_no}
                  </span>
                  <span className="rounded bg-indigo-50 px-2 py-0.5 font-mono text-[11px] font-bold text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-200">
                    {sub.invoice_no}
                  </span>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                      sub.status === "APPROVED_POSTED"
                        ? "bg-emerald-100 text-emerald-800"
                        : sub.status === "REJECTED"
                          ? "bg-rose-100 text-rose-800"
                          : "bg-amber-100 text-amber-800"
                    }`}
                  >
                    {sub.status === "PENDING_REVIEW"
                      ? isAr
                        ? "بانتظار المراجعة"
                        : "Pending Review"
                      : sub.status === "APPROVED_POSTED"
                        ? isAr
                          ? "معتمد ومرحّل للأستاذ العام"
                          : "Approved & Posted"
                        : isAr
                          ? "مرفوض"
                          : "Rejected"}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-3 text-slate-600 dark:text-slate-300">
                  <span className="font-mono text-sm font-extrabold text-emerald-700 dark:text-emerald-400">
                    {sub.amount.toLocaleString(undefined, { minimumFractionDigits: 2 })} {sub.currency_code}
                  </span>
                  <span>· {isAr ? sub.method_name_ar : sub.method_name_en}</span>
                  <span className="font-mono">
                    · {isAr ? "المرجع:" : "Ref:"} <strong>{sub.reference_number}</strong>
                  </span>
                  {sub.payer_phone_or_account && (
                    <span className="font-mono">
                      · {isAr ? "المحول:" : "From:"} {sub.payer_phone_or_account}
                    </span>
                  )}
                  <span className="font-mono text-[11px] text-slate-500">
                    GL DR {sub.gl_account_code || "1102"}
                  </span>
                </div>

                {sub.review_note && (
                  <div className="text-[11px] text-slate-500">
                    {isAr ? "ملاحظة المراجعة:" : "Review note:"} {sub.review_note}
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2 text-xs">
                {sub.proof_file_url && (
                  <button
                    type="button"
                    onClick={() => setPreviewItem(sub)}
                    className="rounded-xl border border-slate-300 bg-slate-50 px-3 py-1.5 font-bold text-slate-700 hover:bg-slate-100 dark:border-white/15 dark:bg-slate-800 dark:text-slate-200"
                  >
                    🖼️ {isAr ? "معاينة الإيصال" : "Preview Proof"}
                  </button>
                )}

                {sub.status === "PENDING_REVIEW" && (
                  <>
                    <button
                      type="button"
                      disabled={actionBusyId === sub.id}
                      onClick={() => void handleApprove(sub)}
                      className="rounded-xl bg-emerald-600 px-3.5 py-1.5 font-bold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-60"
                    >
                      {actionBusyId === sub.id
                        ? isAr
                          ? "جاري الترحيل..."
                          : "Posting..."
                        : isAr
                          ? "✓ اعتماد وترحيل للأستاذ العام وإصدار سند قبض"
                          : "✓ Approve, Post GL & Issue Receipt"}
                    </button>
                    <button
                      type="button"
                      disabled={actionBusyId === sub.id}
                      onClick={() => {
                        setRejectItem(sub);
                        setRejectNote("");
                      }}
                      className="rounded-xl border border-rose-300 bg-rose-50 px-3 py-1.5 font-bold text-rose-700 hover:bg-rose-100 disabled:opacity-60"
                    >
                      {isAr ? "رفض مع ملاحظة" : "Reject"}
                    </button>
                  </>
                )}

                {sub.status === "APPROVED_POSTED" && sub.receipt_pdf_url && (
                  <a
                    href={`${sub.receipt_pdf_url}?lang=${locale}`}
                    target="_blank"
                    rel="noreferrer"
                    className="rounded-xl bg-indigo-600 px-3 py-1.5 font-bold text-white hover:bg-indigo-700"
                  >
                    📄 {isAr ? `سند القبض (${sub.receipt_number})` : `Receipt PDF (${sub.receipt_number})`}
                  </a>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Proof Preview Modal */}
      {previewItem && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm"
          onClick={() => setPreviewItem(null)}
        >
          <div
            className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl dark:border-white/10 dark:bg-slate-900"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b pb-3 dark:border-white/10">
              <div>
                <h3 className="text-sm font-bold">
                  {isAr ? "معاينة إشعار / سند الحوالة" : "Transfer Proof Preview"} —{" "}
                  <span className="font-mono">{previewItem.reference_number}</span>
                </h3>
                <p className="text-xs text-slate-500">
                  {isAr ? previewItem.student_name_ar : previewItem.student_name_en} ·{" "}
                  {previewItem.amount.toFixed(2)} {previewItem.currency_code}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setPreviewItem(null)}
                className="rounded-lg border px-2.5 py-1 text-xs font-bold"
              >
                ✕
              </button>
            </div>

            <div className="mt-4">
              {previewItem.proof_file_url?.toLowerCase().endsWith(".pdf") ? (
                <iframe
                  src={previewItem.proof_file_url}
                  title="Transfer Proof PDF"
                  className="h-[60vh] w-full rounded-xl border"
                />
              ) : (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={previewItem.proof_file_url || ""}
                  alt="Transfer Receipt Proof"
                  className="mx-auto max-h-[60vh] rounded-xl border object-contain"
                />
              )}
            </div>

            {previewItem.status === "PENDING_REVIEW" && (
              <div className="mt-4 flex flex-wrap justify-end gap-2 border-t pt-3 dark:border-white/10">
                <button
                  type="button"
                  onClick={() => {
                    setRejectItem(previewItem);
                    setPreviewItem(null);
                  }}
                  className="rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2 text-xs font-bold text-rose-700"
                >
                  {isAr ? "رفض مع ملاحظة" : "Reject with Note"}
                </button>
                <button
                  type="button"
                  disabled={actionBusyId === previewItem.id}
                  onClick={() => void handleApprove(previewItem)}
                  className="rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-700"
                >
                  {isAr ? "✓ اعتماد وترحيل للأستاذ العام" : "✓ Approve & Post to GL"}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Reject Note Modal */}
      <CrudModal
        open={Boolean(rejectItem)}
        isAr={isAr}
        title={isAr ? "رفض إشعار السداد مع توضيح السبب" : "Reject Payment Submission"}
        onClose={() => setRejectItem(null)}
        onSubmit={handleReject}
        busy={Boolean(rejectItem && actionBusyId === rejectItem.id)}
      >
        <div className="space-y-2 text-xs">
          <p className="text-slate-600 dark:text-slate-300">
            {isAr
              ? `سيتم إظهار سبب الرفض للطالب / ولي الأمر في بوابة الدفع لإعادة رفع الإيصال الصحيح (المرجع: ${rejectItem?.reference_number || ""}).`
              : `The rejection reason will be shown to the student/guardian in the portal (Ref: ${rejectItem?.reference_number || ""}).`}
          </p>
          <textarea
            required
            rows={3}
            value={rejectNote}
            onChange={(e) => setRejectNote(e.target.value)}
            placeholder={
              isAr
                ? "مثال: صورة الإيصال غير واضحة أو رقم المرجع لا يطابق كشف الحساب."
                : "e.g. Receipt screenshot is unclear or reference does not match bank statement."
            }
            className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
          />
        </div>
      </CrudModal>
    </div>
  );
}

export default function TenantPaymentMethodsPanel() {
  const { isAr } = useLocale();
  const [subTab, setSubTab] = useState<"methods" | "submissions">("methods");
  const [pendingCount, setPendingCount] = useState(0);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setSubTab("methods")}
          className={`rounded-xl px-4 py-2 text-xs font-bold ${
            subTab === "methods" ? "bg-indigo-600 text-white" : "border bg-white text-slate-700 dark:bg-slate-900 dark:text-slate-200"
          }`}
        >
          {isAr ? "💳 بوابات وطرق الدفع الإلكتروني" : "💳 Payment Methods & Gateways"}
        </button>
        <button
          type="button"
          onClick={() => setSubTab("submissions")}
          className={`flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold ${
            subTab === "submissions" ? "bg-indigo-600 text-white" : "border bg-white text-slate-700 dark:bg-slate-900 dark:text-slate-200"
          }`}
        >
          <span>{isAr ? "🧾 مراجعة إشعارات السداد الإلكتروني" : "🧾 Transfer Proof Verification Queue"}</span>
          {pendingCount > 0 && (
            <span className="rounded-full bg-rose-500 px-2 py-0.5 text-[10px] font-extrabold text-white">
              {pendingCount}
            </span>
          )}
        </button>
      </div>
      {subTab === "methods" ? (
        <TenantPaymentMethodsTab />
      ) : (
        <TenantPaymentSubmissionsTab onPendingCountChange={setPendingCount} />
      )}
    </div>
  );
}
