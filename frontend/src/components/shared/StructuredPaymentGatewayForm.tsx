"use client";

import React, { useMemo, useState } from "react";
import {
  PAYMENT_PROVIDER_CATALOG,
  SUPPORTED_CURRENCY_CHIPS,
  getPaymentProviderDefinition,
  getProviderCategoryLabel,
  type PaymentAdapterType,
  type PaymentProviderCategory,
  type PaymentProviderDefinition,
} from "@/lib/paymentProviders";

export interface StructuredGatewayDraftState extends Record<string, unknown> {
  provider_code: string;
  category: PaymentProviderCategory;
  adapter_type: PaymentAdapterType;
  name_ar: string;
  name_en: string;
  supported_currencies: string[];
  public_config: Record<string, string>;
  extra_public_json: string;
  gl_account_id: string;
  is_enabled: boolean;
  is_sandbox: boolean;
  allow_portal_checkout: boolean;
  require_transfer_proof: boolean;
  sort_order: number;
}

export interface GlAccountOption {
  id: string;
  code: string;
  name_ar?: string;
  name_en?: string;
}

export interface GatewayTestResult {
  ok: boolean;
  message_ar?: string;
  message_en?: string;
  warnings?: string[];
  errors?: string[];
  checks?: Array<{ check: string; ok: boolean; detail: string }>;
}

export function createEmptyGatewayDraft(): StructuredGatewayDraftState {
  const preset = PAYMENT_PROVIDER_CATALOG[0]; // KURAIMI_MFLOOS
  return {
    provider_code: preset.code,
    category: preset.category,
    adapter_type: preset.adapter_type,
    name_ar: preset.name_ar,
    name_en: preset.name_en,
    supported_currencies: [...preset.default_currencies],
    public_config: {},
    extra_public_json: "",
    gl_account_id: "",
    is_enabled: true,
    is_sandbox: true,
    allow_portal_checkout: true,
    require_transfer_proof: preset.default_require_proof,
    sort_order: 20,
  };
}

export function buildPublicConfigPayload(draft: StructuredGatewayDraftState): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(draft.public_config || {})) {
    if (v !== undefined && v !== null && String(v).trim() !== "") {
      out[k] = String(v).trim();
    }
  }
  if (draft.extra_public_json && draft.extra_public_json.trim()) {
    const parsed = JSON.parse(draft.extra_public_json.trim());
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("Advanced JSON config must be a valid JSON object.");
    }
    Object.assign(out, parsed);
  }
  return out;
}

interface StructuredPaymentGatewayFormProps {
  mode: "platform" | "tenant";
  isAr: boolean;
  isEditing: boolean;
  draft: StructuredGatewayDraftState;
  onDraftChange: (patch: Partial<StructuredGatewayDraftState>) => void;
  secrets: Record<string, string>;
  onSecretsChange: (next: Record<string, string>) => void;
  maskedSecrets?: Record<string, string>;
  webhookUrl?: string;
  glAccounts?: GlAccountOption[];
  onTestConfig?: () => Promise<GatewayTestResult | null>;
  testing?: boolean;
  testResult?: GatewayTestResult | null;
}

export default function StructuredPaymentGatewayForm({
  mode,
  isAr,
  isEditing,
  draft,
  onDraftChange,
  secrets,
  onSecretsChange,
  maskedSecrets = {},
  webhookUrl,
  glAccounts = [],
  onTestConfig,
  testing = false,
  testResult = null,
}: StructuredPaymentGatewayFormProps) {
  const [revealedSecrets, setRevealedSecrets] = useState<Record<string, boolean>>({});
  const [showAdvancedJson, setShowAdvancedJson] = useState(Boolean(draft.extra_public_json?.trim()));
  const [copiedWebhook, setCopiedWebhook] = useState(false);

  const selectedDef = useMemo(
    () => getPaymentProviderDefinition(draft.provider_code),
    [draft.provider_code],
  );

  const localPresets = useMemo(
    () =>
      PAYMENT_PROVIDER_CATALOG.filter(
        (p) => p.category === "MOBILE_WALLET" || p.category === "BANK_TRANSFER" || p.category === "CASHIER_POS",
      ),
    [],
  );
  const globalPresets = useMemo(
    () => PAYMENT_PROVIDER_CATALOG.filter((p) => p.category === "CARD_GATEWAY"),
    [],
  );

  function applyPreset(preset: PaymentProviderDefinition) {
    const matchingGl = glAccounts.find((g) => g.code === preset.default_gl_code);
    onDraftChange({
      provider_code: preset.code,
      category: preset.category,
      adapter_type: preset.adapter_type,
      name_ar: preset.name_ar,
      name_en: preset.name_en,
      supported_currencies: [...preset.default_currencies],
      require_transfer_proof: preset.default_require_proof,
      ...(matchingGl ? { gl_account_id: matchingGl.id } : {}),
    });
  }

  function toggleCurrency(cur: string) {
    const current = draft.supported_currencies || [];
    const next = current.includes(cur) ? current.filter((c) => c !== cur) : [...current, cur];
    onDraftChange({ supported_currencies: next.length > 0 ? next : [cur] });
  }

  function updatePublicField(key: string, val: string) {
    onDraftChange({
      public_config: {
        ...(draft.public_config || {}),
        [key]: val,
      },
    });
  }

  function updateSecretField(key: string, val: string) {
    onSecretsChange({
      ...secrets,
      [key]: val,
    });
  }

  async function copyWebhook() {
    if (!webhookUrl) return;
    try {
      await navigator.clipboard.writeText(webhookUrl);
      setCopiedWebhook(true);
      setTimeout(() => setCopiedWebhook(false), 2000);
    } catch {
      // ignore clipboard errors
    }
  }

  return (
    <div className="space-y-4 text-xs">
      {/* 1. Visual Provider Preset Picker Grid */}
      {!isEditing && (
        <div className="space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="font-bold text-slate-800 dark:text-slate-100">
              {isAr ? "1. اختر المزوّد / المحفظة / البوابة" : "1. Select Payment Provider Preset"}
            </span>
            <span className="text-[11px] text-slate-500">
              {isAr ? "تعبئة تلقائية للاسم والعملات والحقول" : "Auto-fills names, currencies & fields"}
            </span>
          </div>

          <div className="space-y-2">
            <div className="text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">
              {isAr ? "المحافظ اليمنية والقنوات المحلية (YER / SAR / USD)" : "Yemeni Wallets & Local Channels"}
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {localPresets.map((preset) => {
                const active = draft.provider_code === preset.code;
                return (
                  <button
                    key={preset.code}
                    type="button"
                    onClick={() => applyPreset(preset)}
                    className={`flex items-start gap-2 rounded-xl border p-2.5 text-start transition ${
                      active
                        ? "border-indigo-600 bg-indigo-50/80 ring-2 ring-indigo-500/25 dark:bg-indigo-950/50"
                        : "border-slate-200 bg-white hover:border-indigo-300 dark:border-white/10 dark:bg-slate-900"
                    }`}
                  >
                    <span
                      className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-sm text-white"
                      style={{ backgroundColor: preset.accent_color }}
                    >
                      {preset.icon}
                    </span>
                    <div className="min-w-0">
                      <div className="truncate font-bold text-slate-900 dark:text-white">
                        {isAr ? preset.name_ar : preset.name_en}
                      </div>
                      <div className="truncate font-mono text-[10px] text-slate-500">{preset.code}</div>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-2">
            <div className="text-[11px] font-semibold text-indigo-700 dark:text-indigo-300">
              {isAr ? "بوابات البطاقات الإقليمية والعالمية (Online API)" : "Regional & Global Online Card Gateways"}
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {globalPresets.map((preset) => {
                const active = draft.provider_code === preset.code;
                return (
                  <button
                    key={preset.code}
                    type="button"
                    onClick={() => applyPreset(preset)}
                    className={`flex items-start gap-2 rounded-xl border p-2.5 text-start transition ${
                      active
                        ? "border-indigo-600 bg-indigo-50/80 ring-2 ring-indigo-500/25 dark:bg-indigo-950/50"
                        : "border-slate-200 bg-white hover:border-indigo-300 dark:border-white/10 dark:bg-slate-900"
                    }`}
                  >
                    <span
                      className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-sm text-white"
                      style={{ backgroundColor: preset.accent_color }}
                    >
                      {preset.icon}
                    </span>
                    <div className="min-w-0">
                      <div className="truncate font-bold text-slate-900 dark:text-white">
                        {isAr ? preset.name_ar : preset.name_en}
                      </div>
                      <div className="truncate font-mono text-[10px] text-slate-500">{preset.code}</div>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* 2. Core Identity, Currencies & GL Account */}
      <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-white/10 dark:bg-slate-900/50 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="font-bold text-slate-800 dark:text-slate-100">
            {isAr ? "2. البيانات الأساسية والعملات" : "2. Identity, Currencies & Mapping"}
          </div>
          {selectedDef && (
            <span
              className="rounded-full px-2.5 py-0.5 text-[10px] font-bold text-white"
              style={{ backgroundColor: selectedDef.accent_color }}
            >
              {getProviderCategoryLabel(selectedDef.category, isAr)} · {selectedDef.settlement_flow}
            </span>
          )}
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1">
            <span className="font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "الاسم المعروض (عربي)" : "Display Name (Arabic)"} *
            </span>
            <input
              id={`${mode}-gw-name-ar`}
              name="name_ar"
              required
              dir="rtl"
              value={draft.name_ar}
              onChange={(e) => onDraftChange({ name_ar: e.target.value })}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "الاسم المعروض (إنجليزي)" : "Display Name (English)"} *
            </span>
            <input
              id={`${mode}-gw-name-en`}
              name="name_en"
              required
              dir="ltr"
              value={draft.name_en}
              onChange={(e) => onDraftChange({ name_en: e.target.value })}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
          </label>
          <label className="space-y-1">
            <span className="font-semibold text-slate-600 dark:text-slate-300">
              {isAr ? "رمز المزوّد (Provider Code)" : "Provider Code"} *
            </span>
            <input
              id={`${mode}-gw-provider-code`}
              name="provider_code"
              required
              disabled={isEditing}
              dir="ltr"
              value={draft.provider_code}
              onChange={(e) => onDraftChange({ provider_code: e.target.value.toUpperCase() })}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono disabled:bg-slate-100 dark:border-white/15 dark:bg-slate-950 dark:disabled:bg-slate-900"
            />
          </label>
          {mode === "tenant" ? (
            <label className="space-y-1">
              <span className="font-semibold text-slate-600 dark:text-slate-300">
                {isAr ? "حساب الأستاذ العام (الصندوق / البنك / المحفظة)" : "Mapped GL Asset Account (11xx)"}
              </span>
              <select
                id="tenant-gw-gl-account"
                name="gl_account_id"
                value={draft.gl_account_id}
                onChange={(e) => onDraftChange({ gl_account_id: e.target.value })}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              >
                <option value="">
                  {isAr ? "تلقائي (1102 البنك / 1101 الصندوق)" : "Auto-resolve (1102 Bank / 1101 Cash)"}
                </option>
                {glAccounts.map((acc) => (
                  <option key={acc.id} value={acc.id}>
                    {acc.code} — {isAr ? acc.name_ar || acc.name_en : acc.name_en || acc.name_ar}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <label className="space-y-1">
              <span className="font-semibold text-slate-600 dark:text-slate-300">
                {isAr ? "نوع المحوّل (Adapter)" : "Adapter Type"}
              </span>
              <select
                id="platform-gw-adapter"
                name="adapter_type"
                value={draft.adapter_type}
                onChange={(e) => onDraftChange({ adapter_type: e.target.value as PaymentAdapterType })}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              >
                <option value="MOBILE_WALLET">MOBILE_WALLET</option>
                <option value="BANK_TRANSFER">BANK_TRANSFER</option>
                <option value="STRIPE">STRIPE</option>
                <option value="REGIONAL_CARD">REGIONAL_CARD</option>
                <option value="CASH">CASH</option>
                <option value="CHEQUE">CHEQUE</option>
              </select>
            </label>
          )}
        </div>

        {/* Currency Chips */}
        <div className="space-y-1.5">
          <span className="font-semibold text-slate-600 dark:text-slate-300">
            {isAr ? "العملات المدعومة" : "Supported Currencies"}
          </span>
          <div className="flex flex-wrap gap-1.5">
            {SUPPORTED_CURRENCY_CHIPS.map((cur) => {
              const active = (draft.supported_currencies || []).includes(cur);
              return (
                <button
                  key={cur}
                  type="button"
                  onClick={() => toggleCurrency(cur)}
                  className={`rounded-full px-3 py-1 font-mono text-[11px] font-bold transition ${
                    active
                      ? "bg-indigo-600 text-white shadow-sm"
                      : "border border-slate-300 bg-white text-slate-600 hover:bg-slate-100 dark:border-white/15 dark:bg-slate-950 dark:text-slate-300"
                  }`}
                >
                  {cur}
                </button>
              );
            })}
          </div>
        </div>

        {/* Toggles */}
        <div className="flex flex-wrap gap-4 pt-1">
          <label className="flex items-center gap-1.5 font-semibold">
            <input
              type="checkbox"
              checked={draft.is_enabled}
              onChange={(e) => onDraftChange({ is_enabled: e.target.checked })}
            />
            <span>{isAr ? "مفعّلة للتحصيل" : "Enabled"}</span>
          </label>
          <label className="flex items-center gap-1.5 font-semibold">
            <input
              type="checkbox"
              checked={draft.is_sandbox}
              onChange={(e) => onDraftChange({ is_sandbox: e.target.checked })}
            />
            <span>{isAr ? "وضع التجربة (Sandbox)" : "Sandbox Mode"}</span>
          </label>
          {mode === "tenant" && (
            <>
              <label className="flex items-center gap-1.5 font-semibold">
                <input
                  type="checkbox"
                  checked={draft.allow_portal_checkout}
                  onChange={(e) => onDraftChange({ allow_portal_checkout: e.target.checked })}
                />
                <span>{isAr ? "إظهار في بوابة الطالب / ولي الأمر" : "Show in Student/Parent Portal"}</span>
              </label>
              <label className="flex items-center gap-1.5 font-semibold">
                <input
                  type="checkbox"
                  checked={draft.require_transfer_proof}
                  onChange={(e) => onDraftChange({ require_transfer_proof: e.target.checked })}
                />
                <span>{isAr ? "إلزام إرفاق صورة سند الحوالة" : "Require Transfer Receipt Upload"}</span>
              </label>
            </>
          )}
        </div>
      </div>

      {/* 3. Dynamic Structured Public Fields */}
      {selectedDef && selectedDef.public_fields.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 dark:border-white/10 dark:bg-slate-900/60 space-y-3">
          <div className="font-bold text-slate-800 dark:text-slate-100">
            {isAr
              ? "3. بيانات التحصيل العامة وأرقام الحسابات (تظهر للعميل / الطالب)"
              : "3. Public Collection Details & Account Numbers"}
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {selectedDef.public_fields.map((fld) => {
              const val = draft.public_config?.[fld.key] || "";
              const isFullWidth = fld.type === "textarea";
              return (
                <label
                  key={fld.key}
                  className={`space-y-1 ${isFullWidth ? "sm:col-span-2" : ""}`}
                >
                  <span className="flex items-center justify-between font-semibold text-slate-600 dark:text-slate-300">
                    <span>
                      {isAr ? fld.label_ar : fld.label_en}
                      {fld.required ? " *" : ""}
                    </span>
                    {fld.currency && (
                      <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200">
                        {fld.currency}
                      </span>
                    )}
                  </span>
                  {fld.type === "textarea" ? (
                    <textarea
                      rows={2}
                      dir={fld.key.endsWith("_ar") ? "rtl" : "ltr"}
                      value={val}
                      onChange={(e) => updatePublicField(fld.key, e.target.value)}
                      placeholder={isAr ? fld.placeholder_ar : fld.placeholder_en}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                    />
                  ) : fld.type === "select" && fld.options ? (
                    <select
                      value={val || fld.options[0]}
                      onChange={(e) => updatePublicField(fld.key, e.target.value)}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-950"
                    >
                      {fld.options.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type={fld.type === "tel" ? "tel" : "text"}
                      dir={fld.key === "bank_name" || fld.key === "account_name" || fld.key.endsWith("_ar") ? "auto" : "ltr"}
                      value={val}
                      onChange={(e) => updatePublicField(fld.key, e.target.value)}
                      placeholder={isAr ? fld.placeholder_ar : fld.placeholder_en}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
                    />
                  )}
                </label>
              );
            })}
          </div>
        </div>
      )}

      {/* 4. Dynamic Structured Masked Secret Fields (NEVER persisted in browser drafts) */}
      {selectedDef && selectedDef.secret_fields.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50/50 p-3.5 dark:border-amber-500/30 dark:bg-amber-950/20 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="font-bold text-amber-900 dark:text-amber-200">
              {isAr ? "4. مفاتيح الاعتماد السرية (تُشفّر بـ Fernet ولا تُعرض أبداً)" : "4. Encrypted Secret Credentials (Fernet at Rest)"}
            </div>
            <span className="text-[11px] text-amber-800 dark:text-amber-300">
              {isEditing
                ? isAr
                  ? "اترك الحقل فارغاً للإبقاء على المفتاح المشفّر الحالي"
                  : "Leave blank when editing to keep existing encrypted secret"
                : isAr
                  ? "لا تُحفظ المفاتيح السرية في مسودات المتصفح"
                  : "Secrets are never saved to browser drafts"}
            </span>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            {selectedDef.secret_fields.map((sfld) => {
              const existingMask = maskedSecrets[sfld.key];
              const revealed = Boolean(revealedSecrets[sfld.key]);
              return (
                <label key={sfld.key} className="space-y-1">
                  <span className="flex items-center justify-between font-semibold text-slate-700 dark:text-slate-200">
                    <span>{isAr ? sfld.label_ar : sfld.label_en}</span>
                    {existingMask && (
                      <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-800">
                        {existingMask}
                      </span>
                    )}
                  </span>
                  <div className="relative flex items-center">
                    <input
                      type={revealed ? "text" : "password"}
                      autoComplete="new-password"
                      dir="ltr"
                      value={secrets[sfld.key] || ""}
                      onChange={(e) => updateSecretField(sfld.key, e.target.value)}
                      placeholder={
                        existingMask
                          ? isAr
                            ? `محفوظ (${existingMask}) — اتركه فارغاً للإبقاء`
                            : `Saved (${existingMask}) — leave blank to keep`
                          : isAr
                            ? sfld.placeholder_ar
                            : sfld.placeholder_en
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 pe-9 font-mono text-xs dark:border-white/15 dark:bg-slate-950"
                    />
                    <button
                      type="button"
                      onClick={() =>
                        setRevealedSecrets((prev) => ({ ...prev, [sfld.key]: !prev[sfld.key] }))
                      }
                      className="absolute end-2 text-sm text-slate-500 hover:text-slate-800"
                      title={isAr ? "إظهار / إخفاء" : "Show / Hide"}
                    >
                      {revealed ? "🙈" : "👁️"}
                    </button>
                  </div>
                </label>
              );
            })}
          </div>
        </div>
      )}

      {/* 5. Webhook URL + Test Connection + Collapsible Advanced JSON */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-white/10 dark:bg-slate-900/50">
        {webhookUrl ? (
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <span className="shrink-0 font-semibold text-slate-600 dark:text-slate-300">Webhook:</span>
            <code
              dir="ltr"
              className="truncate rounded bg-white px-2 py-1 font-mono text-[11px] text-indigo-700 dark:bg-slate-950 dark:text-indigo-300"
            >
              {webhookUrl}
            </code>
            <button
              type="button"
              onClick={copyWebhook}
              className="shrink-0 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-bold hover:bg-slate-100 dark:border-white/15 dark:bg-slate-950"
            >
              {copiedWebhook ? (isAr ? "✓ تم النسخ" : "✓ Copied") : isAr ? "نسخ الرابط" : "Copy URL"}
            </button>
          </div>
        ) : (
          <div className="text-[11px] text-slate-500">
            {isAr ? "يمكنك فحص جاهزية الإعدادات قبل الحفظ." : "Validate configuration before saving."}
          </div>
        )}

        {onTestConfig && (
          <button
            type="button"
            disabled={testing}
            onClick={() => void onTestConfig()}
            className="rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] font-bold text-white hover:bg-slate-800 disabled:opacity-60 dark:bg-indigo-600"
          >
            {testing
              ? isAr
                ? "جاري الفحص..."
                : "Testing..."
              : isAr
                ? "⚡ اختبار الاتصال / فحص الإعدادات"
                : "⚡ Test Connection / Validate"}
          </button>
        )}
      </div>

      {testResult && (
        <div
          className={`rounded-xl border p-3 text-xs ${
            testResult.ok
              ? "border-emerald-300 bg-emerald-50 text-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200"
              : "border-rose-300 bg-rose-50 text-rose-900 dark:bg-rose-950/30 dark:text-rose-200"
          }`}
        >
          <div className="font-bold">
            {testResult.ok ? "✅ " : "⚠️ "}
            {isAr ? testResult.message_ar : testResult.message_en}
          </div>
          {testResult.errors && testResult.errors.length > 0 && (
            <ul className="mt-1 list-disc ps-5 text-[11px]">
              {testResult.errors.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          )}
          {testResult.warnings && testResult.warnings.length > 0 && (
            <ul className="mt-1 list-disc ps-5 text-[11px] opacity-85">
              {testResult.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* Collapsible Advanced JSON */}
      <div className="rounded-xl border border-slate-200 dark:border-white/10">
        <button
          type="button"
          onClick={() => setShowAdvancedJson((v) => !v)}
          className="flex w-full items-center justify-between px-3.5 py-2 text-[11px] font-bold text-slate-600 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-900"
        >
          <span>{isAr ? "⚙️ إعدادات JSON متقدمة (اختياري لمفاتيح مخصصة)" : "⚙️ Advanced JSON Settings (optional custom keys)"}</span>
          <span>{showAdvancedJson ? "▲" : "▼"}</span>
        </button>
        {showAdvancedJson && (
          <div className="border-t border-slate-200 p-3 dark:border-white/10">
            <textarea
              rows={3}
              dir="ltr"
              value={draft.extra_public_json}
              onChange={(e) => onDraftChange({ extra_public_json: e.target.value })}
              placeholder='{"custom_branch_code": "SANAA-01"}'
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-[11px] dark:border-white/15 dark:bg-slate-950"
            />
          </div>
        )}
      </div>
    </div>
  );
}
