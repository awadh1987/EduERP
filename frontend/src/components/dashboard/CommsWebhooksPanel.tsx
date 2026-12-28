"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface TenantProvidersPayload {
  smtp: {
    host: string;
    port: number;
    username: string;
    has_password: boolean;
    password_masked: string | null;
    from_email: string;
    from_name: string;
    use_tls: boolean;
    use_ssl: boolean;
    is_enabled: boolean;
    last_test_status: string | null;
    effective_source: string;
    platform_fallback_available: boolean;
  };
  whatsapp: {
    provider_name: "NONE" | "EVOLUTION_API" | "META_CLOUD" | "ULTRAMSG" | "TWILIO" | "WEBHOOK_HMAC";
    endpoint_url: string;
    sender_id: string;
    has_secret: boolean;
    secret_masked: string | null;
    is_active: boolean;
    use_platform_fallback: boolean;
    effective_source: string;
    effective_provider: string;
    platform_fallback_available: boolean;
  };
}

interface BilingualTemplateRow {
  id: string | null;
  event_code: string;
  channel: "EMAIL" | "WHATSAPP" | "SMS" | "PUSH" | "TELEGRAM";
  subject_en: string | null;
  subject_ar: string | null;
  body_en: string;
  body_ar: string;
  is_active: boolean;
  is_custom?: boolean;
}

interface OutboxRow {
  id: string;
  channel: string;
  recipient: string;
  subject: string | null;
  body?: string;
  status: string;
  retry_count: number;
  provider_message_id: string | null;
  error_message: string | null;
  created_at: string;
  sent_at: string | null;
}

interface OutboxSummaryPayload {
  counts: { SENT: number; DELIVERED: number; QUEUED: number; FAILED: number; DEAD_LETTER: number };
  items: OutboxRow[];
}

export default function CommsWebhooksPanel() {
  const { isAr, locale } = useLocale();
  const [subTab, setSubTab] = useState<"providers" | "templates" | "outbox">("providers");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [providers, setProviders] = useState<TenantProvidersPayload | null>(null);
  const [smtpPwdInput, setSmtpPwdInput] = useState("");
  const [waSecretInput, setWaSecretInput] = useState("");
  const [testEmail, setTestEmail] = useState("");
  const [testPhone, setTestPhone] = useState("+967770000000");

  const [templates, setTemplates] = useState<BilingualTemplateRow[]>([]);
  const [editingTpl, setEditingTpl] = useState<BilingualTemplateRow | null>(null);

  const [outbox, setOutbox] = useState<OutboxSummaryPayload | null>(null);
  const [statusFilter, setStatusFilter] = useState<"" | "SENT" | "QUEUED" | "FAILED">("");

  const loadProviders = useCallback(async () => {
    try {
      const res = await clientApiFetch<TenantProvidersPayload>("/api/v1/communications/providers", { locale });
      setProviders(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load providers.");
    }
  }, [locale]);

  const loadTemplates = useCallback(async () => {
    try {
      const res = await clientApiFetch<BilingualTemplateRow[]>("/api/v1/communications/templates/catalog", { locale });
      setTemplates(Array.isArray(res) ? res : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load templates.");
    }
  }, [locale]);

  const loadOutbox = useCallback(async () => {
    try {
      const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : "";
      const res = await clientApiFetch<OutboxSummaryPayload>(`/api/v1/communications/outbox/summary${qs}`, { locale });
      setOutbox(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load outbox.");
    }
  }, [locale, statusFilter]);

  useEffect(() => {
    if (subTab === "providers") loadProviders();
    else if (subTab === "templates") loadTemplates();
    else loadOutbox();
  }, [subTab, loadProviders, loadTemplates, loadOutbox]);

  async function saveTenantSmtp(e: React.FormEvent) {
    e.preventDefault();
    if (!providers) return;
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/users/smtp-settings", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          host: providers.smtp.host,
          port: Number(providers.smtp.port) || 587,
          username: providers.smtp.username || null,
          password: smtpPwdInput.trim() || null,
          from_email: providers.smtp.from_email || null,
          from_name: providers.smtp.from_name || null,
          use_tls: providers.smtp.use_tls,
          use_ssl: providers.smtp.use_ssl,
          is_enabled: providers.smtp.is_enabled,
        }),
      });
      setSmtpPwdInput("");
      setNotice(isAr ? "تم حفظ إعدادات SMTP المشفرة للمؤسسة بنجاح." : "Encrypted Tenant SMTP settings saved.");
      await loadProviders();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save SMTP.");
    }
  }

  async function saveTenantWhatsApp(e: React.FormEvent) {
    e.preventDefault();
    if (!providers) return;
    setNotice(null);
    setError(null);
    try {
      const updated = await clientApiFetch<TenantProvidersPayload>("/api/v1/communications/providers/whatsapp", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          provider_name: providers.whatsapp.provider_name,
          endpoint_url: providers.whatsapp.endpoint_url || null,
          sender_id: providers.whatsapp.sender_id || null,
          api_token: waSecretInput.trim() || null,
          is_active: providers.whatsapp.is_active,
          use_platform_fallback: providers.whatsapp.use_platform_fallback,
        }),
      });
      setProviders(updated);
      setWaSecretInput("");
      setNotice(
        isAr
          ? "تم حفظ وتشفير إعدادات الواتساب / Webhook للمؤسسة بنجاح."
          : "Encrypted Tenant WhatsApp / Webhook settings saved.",
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save WhatsApp provider.");
    }
  }

  async function saveTemplate(e: React.FormEvent) {
    e.preventDefault();
    if (!editingTpl) return;
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch("/api/v1/communications/templates", {
        method: "PUT",
        locale,
        body: JSON.stringify({
          event_code: editingTpl.event_code,
          channel: editingTpl.channel,
          subject_en: editingTpl.subject_en,
          subject_ar: editingTpl.subject_ar,
          body_en: editingTpl.body_en,
          body_ar: editingTpl.body_ar,
          is_active: editingTpl.is_active,
        }),
      });
      setEditingTpl(null);
      setNotice(isAr ? "تم حفظ القالب ثنائي اللغة بنجاح." : "Bilingual template saved.");
      await loadTemplates();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save template.");
    }
  }

  async function handleRetry(outboxId: string) {
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/communications/outbox/${encodeURIComponent(outboxId)}/retry`, {
        method: "POST",
        locale,
      });
      setNotice(isAr ? "تمت جدولة إعادة الإرسال الفورية." : "Immediate retry triggered.");
      await loadOutbox();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Retry failed.");
    }
  }

  return (
    <section className="space-y-5 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3 dark:border-white/10">
        <div>
          <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
            {isAr ? "مركز الإشعارات الشامل (SMTP + واتساب / Webhook + سجل الإرسال)" : "Tenant Omnichannel Communications Hub"}
          </h2>
          <p className="text-xs text-slate-500">
            {isAr
              ? "إعداد مزودي البريد والواتساب (مع إمكانية الاعتماد على خادم المنصة)، القوالب ثنائية اللغة، وسجل الإشعارات المرسلة."
              : "Configure Tenant SMTP & WhatsApp/HMAC Webhook providers, bilingual templates, and live delivery outbox."}
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5 text-xs">
          {(
            [
              ["providers", "Providers (SMTP & WA)", "المزودون (SMTP وواتساب)"],
              ["templates", "Bilingual Templates", "القوالب ثنائية اللغة"],
              ["outbox", "Delivery Outbox Log", "سجل الإشعارات المرسلة"],
            ] as const
          ).map(([id, en, ar]) => (
            <button
              key={id}
              type="button"
              onClick={() => setSubTab(id)}
              style={subTab === id ? { backgroundColor: "var(--brand-primary)" } : undefined}
              className={`rounded-xl px-3.5 py-2 font-bold transition ${
                subTab === id
                  ? "text-white shadow-sm"
                  : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
              }`}
            >
              {isAr ? ar : en}
            </button>
          ))}
        </div>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-bold text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-bold text-rose-800 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
          {error}
        </div>
      )}

      {subTab === "providers" && providers && (
        <div className="grid gap-5 lg:grid-cols-2">
          {/* Tenant SMTP */}
          <form onSubmit={saveTenantSmtp} className="space-y-3 rounded-xl border border-slate-200 p-4 text-xs dark:border-white/10">
            <div className="flex items-center justify-between">
              <div className="font-extrabold">SMTP ({providers.smtp.effective_source})</div>
              <label className="flex items-center gap-1.5 font-semibold">
                <input
                  type="checkbox"
                  checked={providers.smtp.is_enabled}
                  onChange={(e) => setProviders({ ...providers, smtp: { ...providers.smtp, is_enabled: e.target.checked } })}
                />
                {isAr ? "مفعّل" : "Enabled"}
              </label>
            </div>
            <div className="grid gap-2.5 sm:grid-cols-2">
              <input
                type="text"
                placeholder="smtp.school.org"
                value={providers.smtp.host}
                onChange={(e) => setProviders({ ...providers, smtp: { ...providers.smtp, host: e.target.value } })}
                className="rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
              <input
                type="number"
                placeholder="587"
                value={providers.smtp.port}
                onChange={(e) => setProviders({ ...providers, smtp: { ...providers.smtp, port: Number(e.target.value) } })}
                className="rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
              <input
                type="text"
                placeholder="SMTP Username"
                value={providers.smtp.username}
                onChange={(e) => setProviders({ ...providers, smtp: { ...providers.smtp, username: e.target.value } })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
              <input
                type="password"
                autoComplete="new-password"
                placeholder={providers.smtp.has_password ? `${providers.smtp.password_masked || "••••••••"}` : "SMTP Password"}
                value={smtpPwdInput}
                onChange={(e) => setSmtpPwdInput(e.target.value)}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
              <input
                type="email"
                placeholder="From Email"
                value={providers.smtp.from_email}
                onChange={(e) => setProviders({ ...providers, smtp: { ...providers.smtp, from_email: e.target.value } })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
              <input
                type="text"
                placeholder="From Name"
                value={providers.smtp.from_name}
                onChange={(e) => setProviders({ ...providers, smtp: { ...providers.smtp, from_name: e.target.value } })}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <button
                type="submit"
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="rounded-lg px-4 py-2 font-bold text-white"
              >
                {isAr ? "حفظ SMTP" : "Save SMTP"}
              </button>
              <div className="flex gap-1.5">
                <input
                  type="email"
                  value={testEmail}
                  onChange={(e) => setTestEmail(e.target.value)}
                  placeholder="test@domain.com"
                  className="w-40 rounded-lg border border-slate-300 px-2.5 py-1.5 dark:border-white/15 dark:bg-slate-950"
                />
                <button
                  type="button"
                  onClick={async () => {
                    setNotice(null);
                    setError(null);
                    try {
                      const res = await clientApiFetch<{ recipient: string }>("/api/v1/users/smtp-settings/test", {
                        method: "POST",
                        locale,
                        body: JSON.stringify({ recipient_email: testEmail.trim() }),
                      });
                      setNotice(isAr ? `✓ تم إرسال بريد تجريبي إلى ${res.recipient}` : `✓ Test email sent to ${res.recipient}`);
                    } catch (err: unknown) {
                      setError(err instanceof Error ? err.message : "SMTP test failed.");
                    }
                  }}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 font-bold hover:bg-slate-50 dark:border-white/15"
                >
                  ⚡ {isAr ? "اختبار" : "Test"}
                </button>
              </div>
            </div>
          </form>

          {/* Tenant WhatsApp / HMAC Webhook */}
          <form onSubmit={saveTenantWhatsApp} className="space-y-3 rounded-xl border border-slate-200 p-4 text-xs dark:border-white/10">
            <div className="flex items-center justify-between">
              <div className="font-extrabold">
                WhatsApp / Webhook ({providers.whatsapp.effective_source} · {providers.whatsapp.effective_provider})
              </div>
              <label className="flex items-center gap-1.5 font-semibold">
                <input
                  type="checkbox"
                  checked={providers.whatsapp.is_active}
                  onChange={(e) =>
                    setProviders({ ...providers, whatsapp: { ...providers.whatsapp, is_active: e.target.checked } })
                  }
                />
                {isAr ? "مفعّل" : "Active"}
              </label>
            </div>
            <div className="grid gap-2.5 sm:grid-cols-2">
              <select
                value={providers.whatsapp.provider_name}
                onChange={(e) =>
                  setProviders({
                    ...providers,
                    whatsapp: {
                      ...providers.whatsapp,
                      provider_name: e.target.value as TenantProvidersPayload["whatsapp"]["provider_name"],
                    },
                  })
                }
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              >
                <option value="NONE">{isAr ? "معطّل (NONE)" : "Disabled"}</option>
                <option value="EVOLUTION_API">Evolution API</option>
                <option value="META_CLOUD">Meta WhatsApp Cloud API</option>
                <option value="ULTRAMSG">UltraMsg</option>
                <option value="TWILIO">Twilio WhatsApp</option>
                <option value="WEBHOOK_HMAC">Custom HMAC-SHA256 Webhook (X-EduERP-Signature)</option>
              </select>
              <input
                type="url"
                placeholder="https://evo.example.com"
                value={providers.whatsapp.endpoint_url}
                onChange={(e) =>
                  setProviders({ ...providers, whatsapp: { ...providers.whatsapp, endpoint_url: e.target.value } })
                }
                className="rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
              <input
                type="text"
                placeholder="Sender / Instance / Phone ID"
                value={providers.whatsapp.sender_id}
                onChange={(e) =>
                  setProviders({ ...providers, whatsapp: { ...providers.whatsapp, sender_id: e.target.value } })
                }
                className="rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
              <input
                type="password"
                autoComplete="new-password"
                placeholder={providers.whatsapp.has_secret ? `${providers.whatsapp.secret_masked || "••••••••"}` : "API Token / HMAC Secret"}
                value={waSecretInput}
                onChange={(e) => setWaSecretInput(e.target.value)}
                className="rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <label className="flex items-center gap-2 text-[11px] font-semibold text-indigo-700 dark:text-indigo-300">
              <input
                type="checkbox"
                checked={providers.whatsapp.use_platform_fallback}
                onChange={(e) =>
                  setProviders({
                    ...providers,
                    whatsapp: { ...providers.whatsapp, use_platform_fallback: e.target.checked },
                  })
                }
              />
              {isAr
                ? "استخدام بوابة المنصة المشتركة كبديل احتياطي عند الحاجة"
                : "Fallback to Platform shared relay when tenant provider is disabled"}
            </label>
            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <button
                type="submit"
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="rounded-lg px-4 py-2 font-bold text-white"
              >
                {isAr ? "حفظ واتساب / Webhook" : "Save WhatsApp / Webhook"}
              </button>
              <div className="flex gap-1.5">
                <input
                  type="text"
                  value={testPhone}
                  onChange={(e) => setTestPhone(e.target.value)}
                  placeholder="+96777..."
                  className="w-36 rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono dark:border-white/15 dark:bg-slate-950"
                />
                <button
                  type="button"
                  onClick={async () => {
                    setNotice(null);
                    setError(null);
                    try {
                      const res = await clientApiFetch<{ provider: string; recipient: string }>(
                        "/api/v1/communications/providers/test-whatsapp",
                        {
                          method: "POST",
                          locale,
                          body: JSON.stringify({ recipient: testPhone.trim() }),
                        },
                      );
                      setNotice(
                        isAr
                          ? `✓ تم الإرسال التجريبي عبر ${res.provider} إلى ${res.recipient}`
                          : `✓ Sent test via ${res.provider} to ${res.recipient}`,
                      );
                    } catch (err: unknown) {
                      setError(err instanceof Error ? err.message : "Test failed.");
                    }
                  }}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 font-bold hover:bg-slate-50 dark:border-white/15"
                >
                  ⚡ {isAr ? "اختبار" : "Test"}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {subTab === "templates" && (
        <div className="space-y-4 text-xs">
          <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-3 text-[11px] text-indigo-900 dark:border-indigo-800 dark:bg-indigo-950/30 dark:text-indigo-200">
            <strong>{isAr ? "المتغيرات المتاحة:" : "Supported Placeholders:"}</strong>{" "}
            <span className="font-mono">
              {"{{student_name}}, {{institution_name}}, {{application_no}}, {{tracking_url}}, {{receipt_no}}, {{amount}}, {{course_name}}, {{absence_pct}}"}
            </span>
          </div>

          {editingTpl && (
            <form onSubmit={saveTemplate} className="space-y-3 rounded-xl border-2 border-indigo-300 bg-slate-50 p-4 dark:border-indigo-700 dark:bg-slate-950">
              <div className="flex items-center justify-between font-extrabold">
                <span>
                  {editingTpl.event_code} · {editingTpl.channel}
                </span>
                <button type="button" onClick={() => setEditingTpl(null)} className="text-slate-500 hover:underline">
                  {isAr ? "إغلاق" : "Cancel"}
                </button>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="block font-semibold">Subject (AR)</label>
                  <input
                    type="text"
                    value={editingTpl.subject_ar || ""}
                    onChange={(e) => setEditingTpl({ ...editingTpl, subject_ar: e.target.value })}
                    className="mt-1 w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-900"
                  />
                </div>
                <div>
                  <label className="block font-semibold">Subject (EN)</label>
                  <input
                    type="text"
                    value={editingTpl.subject_en || ""}
                    onChange={(e) => setEditingTpl({ ...editingTpl, subject_en: e.target.value })}
                    className="mt-1 w-full rounded-lg border px-3 py-2 dark:border-white/15 dark:bg-slate-900"
                  />
                </div>
                <div>
                  <label className="block font-semibold">Body (AR)</label>
                  <textarea
                    rows={4}
                    value={editingTpl.body_ar}
                    onChange={(e) => setEditingTpl({ ...editingTpl, body_ar: e.target.value })}
                    className="mt-1 w-full rounded-lg border p-2.5 dark:border-white/15 dark:bg-slate-900"
                  />
                </div>
                <div>
                  <label className="block font-semibold">Body (EN)</label>
                  <textarea
                    rows={4}
                    value={editingTpl.body_en}
                    onChange={(e) => setEditingTpl({ ...editingTpl, body_en: e.target.value })}
                    className="mt-1 w-full rounded-lg border p-2.5 dark:border-white/15 dark:bg-slate-900"
                  />
                </div>
              </div>
              <button
                type="submit"
                style={{ backgroundColor: "var(--brand-primary)" }}
                className="rounded-lg px-4 py-2 font-bold text-white"
              >
                {isAr ? "حفظ التعديلات" : "Save Template"}
              </button>
            </form>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            {templates.map((t) => (
              <div key={`${t.event_code}-${t.channel}`} className="rounded-xl border border-slate-200 p-3.5 dark:border-white/10">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-bold text-indigo-700 dark:text-indigo-300">
                    {t.event_code} · {t.channel}
                  </span>
                  <button
                    type="button"
                    onClick={() => setEditingTpl(t)}
                    className="rounded-lg border px-2.5 py-1 text-[11px] font-bold hover:bg-slate-50 dark:border-white/15"
                  >
                    {isAr ? "تعديل" : "Edit"}
                  </button>
                </div>
                <p className="mt-1.5 line-clamp-2 whitespace-pre-line text-slate-600 dark:text-slate-300">
                  {isAr ? t.body_ar : t.body_en}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {subTab === "outbox" && (
        <div className="space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-2">
              {(
                [
                  ["", isAr ? "الكل" : "ALL"],
                  ["SENT", `${isAr ? "مرسل" : "SENT"} (${outbox?.counts.SENT ?? 0})`],
                  ["QUEUED", `${isAr ? "بالانتظار" : "QUEUED"} (${outbox?.counts.QUEUED ?? 0})`],
                  [
                    "FAILED",
                    `${isAr ? "فشل" : "FAILED"} (${(outbox?.counts.FAILED ?? 0) + (outbox?.counts.DEAD_LETTER ?? 0)})`,
                  ],
                ] as const
              ).map(([st, label]) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setStatusFilter(st)}
                  className={`rounded-full px-3 py-1 font-bold ${
                    statusFilter === st
                      ? "bg-slate-900 text-white dark:bg-indigo-600"
                      : "border border-slate-200 bg-slate-50 text-slate-700 dark:border-white/10 dark:bg-slate-800 dark:text-slate-200"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => loadOutbox()}
              className="rounded-lg border px-3 py-1 font-semibold hover:bg-slate-50 dark:border-white/15"
            >
              {isAr ? "تحديث" : "Refresh"}
            </button>
          </div>

          <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-white/10">
            <table className="w-full text-start text-xs">
              <thead className="bg-slate-50 text-[11px] uppercase text-slate-500 dark:bg-slate-950">
                <tr>
                  <th className="px-3 py-2.5">{isAr ? "القناة" : "Channel"}</th>
                  <th className="px-3 py-2.5">{isAr ? "المستلم" : "Recipient"}</th>
                  <th className="px-3 py-2.5">{isAr ? "الموضوع" : "Subject"}</th>
                  <th className="px-3 py-2.5">{isAr ? "الحالة" : "Status"}</th>
                  <th className="px-3 py-2.5">{isAr ? "سبب الخطأ" : "Error Reason"}</th>
                  <th className="px-3 py-2.5">{isAr ? "إجراء" : "Action"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/10">
                {!outbox?.items.length ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                      {isAr ? "لا توجد إشعارات في السجل بعد." : "No notifications in the delivery outbox yet."}
                    </td>
                  </tr>
                ) : (
                  outbox.items.map((row) => (
                    <tr key={row.id}>
                      <td className="px-3 py-2.5 font-mono font-bold">{row.channel}</td>
                      <td className="px-3 py-2.5 font-mono">{row.recipient}</td>
                      <td className="px-3 py-2.5 max-w-[220px] truncate">{row.subject || "—"}</td>
                      <td className="px-3 py-2.5">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            row.status === "SENT" || row.status === "DELIVERED"
                              ? "bg-emerald-100 text-emerald-800"
                              : row.status === "QUEUED"
                                ? "bg-sky-100 text-sky-800"
                                : "bg-rose-100 text-rose-800"
                          }`}
                        >
                          {row.status}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 max-w-[220px] truncate text-rose-600">
                        {row.error_message || "—"}
                      </td>
                      <td className="px-3 py-2.5">
                        {row.status !== "SENT" && row.status !== "DELIVERED" && (
                          <button
                            type="button"
                            onClick={() => handleRetry(row.id)}
                            className="rounded-lg border border-indigo-300 bg-indigo-50 px-2.5 py-1 text-[11px] font-bold text-indigo-700 hover:bg-indigo-100"
                          >
                            {isAr ? "إعادة الإرسال" : "Retry"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
