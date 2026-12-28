"use client";

import React, { useCallback, useEffect, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { NextActionButton } from "@/components/shared/PhaseE73ThemeAndPrimitives";

interface PlatformNotificationSettingsState {
  smtp_enabled: boolean;
  smtp_host: string;
  smtp_port: number;
  smtp_username: string;
  has_smtp_password: boolean;
  smtp_password_masked: string | null;
  smtp_from_email: string;
  smtp_from_name: string;
  smtp_use_tls: boolean;
  smtp_use_ssl: boolean;
  effective_smtp_source: string;
  whatsapp_enabled: boolean;
  whatsapp_provider: "NONE" | "EVOLUTION_API" | "META_CLOUD" | "ULTRAMSG" | "TWILIO" | "WEBHOOK_HMAC";
  whatsapp_endpoint_url: string;
  whatsapp_sender_id: string;
  has_whatsapp_api_token: boolean;
  whatsapp_api_token_masked: string | null;
  webhook_enabled: boolean;
  webhook_url: string;
  has_webhook_secret: boolean;
  webhook_secret_masked: string | null;
  effective_whatsapp_source: string;
  allow_tenant_fallback: boolean;
  last_smtp_test_at: string | null;
  last_smtp_test_status: string | null;
  last_smtp_test_error: string | null;
  last_whatsapp_test_at: string | null;
  last_whatsapp_test_status: string | null;
  last_whatsapp_test_error: string | null;
}

export function SuperAdminNotificationProvidersPanel() {
  const { locale, isAr } = useLocale();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [cfg, setCfg] = useState<PlatformNotificationSettingsState | null>(null);
  const [smtpPasswordInput, setSmtpPasswordInput] = useState("");
  const [waTokenInput, setWaTokenInput] = useState("");
  const [whSecretInput, setWhSecretInput] = useState("");

  const [testEmail, setTestEmail] = useState("");
  const [testPhone, setTestPhone] = useState("+967770000000");

  const loadSettings = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await clientApiFetch<PlatformNotificationSettingsState>(
        "/api/v1/super-admin/notification-settings",
        { locale },
      );
      setCfg(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load notification settings.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    loadSettings();
  }, [loadSettings]);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!cfg) return;
    setSaving(true);
    setBanner(null);
    setError(null);
    try {
      const updated = await clientApiFetch<PlatformNotificationSettingsState>(
        "/api/v1/super-admin/notification-settings",
        {
          method: "PUT",
          locale,
          body: JSON.stringify({
            smtp_enabled: cfg.smtp_enabled,
            smtp_host: cfg.smtp_host,
            smtp_port: Number(cfg.smtp_port) || 587,
            smtp_username: cfg.smtp_username || null,
            smtp_password: smtpPasswordInput.trim() || null,
            smtp_from_email: cfg.smtp_from_email || null,
            smtp_from_name: cfg.smtp_from_name || "EduCloud ERP",
            smtp_use_tls: cfg.smtp_use_tls,
            smtp_use_ssl: cfg.smtp_use_ssl,
            whatsapp_enabled: cfg.whatsapp_enabled,
            whatsapp_provider: cfg.whatsapp_provider,
            whatsapp_endpoint_url: cfg.whatsapp_endpoint_url || null,
            whatsapp_sender_id: cfg.whatsapp_sender_id || null,
            whatsapp_api_token: waTokenInput.trim() || null,
            webhook_enabled: cfg.webhook_enabled,
            webhook_url: cfg.webhook_url || null,
            webhook_secret: whSecretInput.trim() || null,
            allow_tenant_fallback: cfg.allow_tenant_fallback,
          }),
        },
      );
      setCfg(updated);
      setSmtpPasswordInput("");
      setWaTokenInput("");
      setWhSecretInput("");
      setBanner(
        isAr
          ? "تم حفظ وتشفير إعدادات البريد والواتساب والويب هوك للمنصة بنجاح."
          : "Encrypted platform SMTP, WhatsApp & HMAC Webhook settings saved.",
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save settings.");
    } finally {
      setSaving(false);
    }
  }

  if (loading || !cfg) {
    return (
      <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
        {isAr ? "جاري تحميل إعدادات مزودي الإشعارات..." : "Loading platform notification providers..."}
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {banner && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-bold text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          {banner}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-bold text-rose-800 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
          {error}
        </div>
      )}

      <form onSubmit={handleSave} className="space-y-5">
        {/* Platform SMTP Relay */}
        <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3 dark:border-white/10">
            <div>
              <h2 className="text-sm font-extrabold">
                {isAr ? "خادم البريد الإلكتروني للمنصة (Platform SMTP Relay)" : "Platform SMTP Relay (Encrypted at Rest)"}
              </h2>
              <p className="text-xs text-slate-500">
                {isAr
                  ? `المصدر النشط حالياً: ${cfg.effective_smtp_source} · جميع كلمات المرور مشفرة بـ Fernet ولا تُعرض أبداً بنص صريح.`
                  : `Active source: ${cfg.effective_smtp_source} · Falls back to .env SMTP_* when disabled.`}
              </p>
            </div>
            <label className="flex items-center gap-2 text-xs font-bold">
              <input
                id="plat-smtp-enabled"
                name="smtp_enabled"
                type="checkbox"
                checked={cfg.smtp_enabled}
                onChange={(e) => setCfg({ ...cfg, smtp_enabled: e.target.checked })}
              />
              {isAr ? "تفعيل SMTP المنصة" : "Enable Platform SMTP"}
            </label>
          </div>

          <div className="mt-4 grid gap-3 text-xs sm:grid-cols-3">
            <div>
              <label htmlFor="plat-smtp-host" className="block font-semibold">SMTP Host</label>
              <input
                id="plat-smtp-host"
                name="smtp_host"
                type="text"
                value={cfg.smtp_host}
                onChange={(e) => setCfg({ ...cfg, smtp_host: e.target.value })}
                placeholder="smtp.mailgun.org"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div>
              <label htmlFor="plat-smtp-port" className="block font-semibold">Port</label>
              <input
                id="plat-smtp-port"
                name="smtp_port"
                type="number"
                value={cfg.smtp_port}
                onChange={(e) => setCfg({ ...cfg, smtp_port: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div>
              <label htmlFor="plat-smtp-username" className="block font-semibold">Username</label>
              <input
                id="plat-smtp-username"
                name="smtp_username"
                type="text"
                value={cfg.smtp_username}
                onChange={(e) => setCfg({ ...cfg, smtp_username: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div>
              <label htmlFor="plat-smtp-password" className="block font-semibold">
                {isAr ? "كلمة المرور (تُحفظ مشفّرة)" : "SMTP Password (Fernet Encrypted)"}
              </label>
              <input
                id="plat-smtp-password"
                name="smtp_password"
                type="password"
                autoComplete="new-password"
                value={smtpPasswordInput}
                onChange={(e) => setSmtpPasswordInput(e.target.value)}
                placeholder={cfg.has_smtp_password ? `${cfg.smtp_password_masked || "••••••••"} (unchanged)` : "Enter password"}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div>
              <label htmlFor="plat-smtp-from-email" className="block font-semibold">From Email</label>
              <input
                id="plat-smtp-from-email"
                name="smtp_from_email"
                type="email"
                value={cfg.smtp_from_email}
                onChange={(e) => setCfg({ ...cfg, smtp_from_email: e.target.value })}
                placeholder="noreply@edu-ye.online"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div>
              <label htmlFor="plat-smtp-from-name" className="block font-semibold">From Name</label>
              <input
                id="plat-smtp-from-name"
                name="smtp_from_name"
                type="text"
                value={cfg.smtp_from_name}
                onChange={(e) => setCfg({ ...cfg, smtp_from_name: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-4 text-xs">
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={cfg.smtp_use_tls}
                onChange={(e) => setCfg({ ...cfg, smtp_use_tls: e.target.checked })}
              />
              STARTTLS
            </label>
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={cfg.smtp_use_ssl}
                onChange={(e) => setCfg({ ...cfg, smtp_use_ssl: e.target.checked })}
              />
              SSL (Port 465)
            </label>
            <label className="flex items-center gap-1.5 font-semibold text-indigo-700 dark:text-indigo-300">
              <input
                type="checkbox"
                checked={cfg.allow_tenant_fallback}
                onChange={(e) => setCfg({ ...cfg, allow_tenant_fallback: e.target.checked })}
              />
              {isAr ? "السماح للمنشآت باستخدام خادم المنصة المشترك كبديل احتياطي" : "Allow tenants to inherit Platform shared relay"}
            </label>
          </div>
        </section>

        {/* Platform WhatsApp & Signed Webhook */}
        <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3 dark:border-white/10">
            <div>
              <h2 className="text-sm font-extrabold">
                {isAr ? "بوابة الواتساب والويب هوك الموقّع (WhatsApp & X-EduERP-Signature Webhook)" : "Platform WhatsApp & Signed HMAC-SHA256 Webhook"}
              </h2>
              <p className="text-xs text-slate-500">
                {isAr
                  ? "يدعم Evolution API و Meta WhatsApp Cloud و UltraMsg و Twilio و Custom HMAC-SHA256 Signed Webhook."
                  : "Supports Evolution API, Meta Cloud API, UltraMsg, Twilio, and Custom HMAC-SHA256 Webhook (X-EduERP-Signature)."}
              </p>
            </div>
            <label className="flex items-center gap-2 text-xs font-bold">
              <input
                id="plat-wa-enabled"
                name="whatsapp_enabled"
                type="checkbox"
                checked={cfg.whatsapp_enabled}
                onChange={(e) => setCfg({ ...cfg, whatsapp_enabled: e.target.checked })}
              />
              {isAr ? "تفعيل بوابة الواتساب / Webhook" : "Enable WhatsApp / Webhook"}
            </label>
          </div>

          <div className="mt-4 grid gap-3 text-xs sm:grid-cols-2">
            <div>
              <label htmlFor="plat-wa-provider" className="block font-semibold">
                {isAr ? "مزود الخدمة" : "Provider"}
              </label>
              <select
                id="plat-wa-provider"
                name="whatsapp_provider"
                value={cfg.whatsapp_provider}
                onChange={(e) =>
                  setCfg({ ...cfg, whatsapp_provider: e.target.value as PlatformNotificationSettingsState["whatsapp_provider"] })
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              >
                <option value="NONE">{isAr ? "معطّل (NONE)" : "Disabled (NONE)"}</option>
                <option value="EVOLUTION_API">Evolution API (Self-Hosted WhatsApp)</option>
                <option value="META_CLOUD">Meta WhatsApp Cloud API</option>
                <option value="ULTRAMSG">UltraMsg Gateway</option>
                <option value="TWILIO">Twilio Programmable WhatsApp</option>
                <option value="WEBHOOK_HMAC">Custom HMAC-SHA256 JSON Webhook (X-EduERP-Signature)</option>
              </select>
            </div>

            <div>
              <label htmlFor="plat-wa-endpoint" className="block font-semibold">
                {isAr ? "رابط Endpoint (HTTPS)" : "Endpoint / Webhook URL (HTTPS)"}
              </label>
              <input
                id="plat-wa-endpoint"
                name="whatsapp_endpoint_url"
                type="url"
                value={cfg.whatsapp_endpoint_url}
                onChange={(e) => setCfg({ ...cfg, whatsapp_endpoint_url: e.target.value })}
                placeholder="https://evo.edu-ye.online"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </div>

            <div>
              <label htmlFor="plat-wa-sender" className="block font-semibold">
                {isAr ? "معرف المرسل / Instance / Phone ID" : "Sender ID / Instance Name / Phone Number ID"}
              </label>
              <input
                id="plat-wa-sender"
                name="whatsapp_sender_id"
                type="text"
                value={cfg.whatsapp_sender_id}
                onChange={(e) => setCfg({ ...cfg, whatsapp_sender_id: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
              />
            </div>

            <div>
              <label htmlFor="plat-wa-token" className="block font-semibold">
                {isAr ? "مفتاح API / سر توقيع HMAC (مشفّر)" : "API Token / HMAC Secret (Fernet Encrypted)"}
              </label>
              <input
                id="plat-wa-token"
                name="whatsapp_api_token"
                type="password"
                autoComplete="new-password"
                value={waTokenInput}
                onChange={(e) => setWaTokenInput(e.target.value)}
                placeholder={cfg.has_whatsapp_api_token ? `${cfg.whatsapp_api_token_masked || "••••••••"} (unchanged)` : "Enter API token or HMAC secret"}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
          </div>

          <div className="mt-4 flex justify-end">
            <button
              type="submit"
              disabled={saving}
              className="rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-bold text-white hover:opacity-90 disabled:opacity-50"
            >
              {saving
                ? isAr
                  ? "جاري الحفظ والتشفير..."
                  : "Encrypting & Saving..."
                : isAr
                  ? "حفظ إعدادات الإشعارات للمنصة"
                  : "Save Platform Notification Settings"}
            </button>
          </div>
        </section>
      </form>

      {/* Live Test Controls */}
      <section className="grid gap-4 md:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
          <div className="font-extrabold">{isAr ? "اختبار البريد الإلكتروني الفوري" : "Live SMTP Test"}</div>
          <p className="mt-1 text-slate-500">
            {cfg.last_smtp_test_status
              ? `${isAr ? "آخر اختبار:" : "Last test:"} ${cfg.last_smtp_test_status}`
              : isAr
                ? "لم يتم الاختبار بعد"
                : "Not tested yet"}
          </p>
          <div className="mt-3 flex gap-2">
            <input
              id="plat-test-email"
              name="test_email"
              type="email"
              value={testEmail}
              onChange={(e) => setTestEmail(e.target.value)}
              placeholder="admin@edu-ye.online"
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 dark:border-white/15 dark:bg-slate-950"
            />
            <NextActionButton
              onAction={async () => {
                setBanner(null);
                setError(null);
                try {
                  const res = await clientApiFetch<{ recipient: string }>("/api/v1/super-admin/notification-settings/test-smtp", {
                    method: "POST",
                    locale,
                    body: JSON.stringify({ recipient_email: testEmail.trim() }),
                  });
                  setBanner(isAr ? `✓ تم إرسال البريد التجريبي إلى ${res.recipient}` : `✓ Test email sent to ${res.recipient}`);
                  await loadSettings();
                } catch (err: unknown) {
                  setError(err instanceof Error ? err.message : "SMTP test failed.");
                }
              }}
            >
              ⚡ {isAr ? "إرسال بريد تجريبي" : "Send Test Email"}
            </NextActionButton>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900">
          <div className="font-extrabold">{isAr ? "اختبار الواتساب / Webhook الموقّع" : "Live WhatsApp / Webhook Test"}</div>
          <p className="mt-1 text-slate-500">
            {cfg.last_whatsapp_test_status
              ? `${isAr ? "آخر اختبار:" : "Last test:"} ${cfg.last_whatsapp_test_status}`
              : isAr
                ? "لم يتم الاختبار بعد"
                : "Not tested yet"}
          </p>
          <div className="mt-3 flex gap-2">
            <input
              id="plat-test-wa-recipient"
              name="test_whatsapp_recipient"
              type="text"
              value={testPhone}
              onChange={(e) => setTestPhone(e.target.value)}
              placeholder="+96777..."
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
            <NextActionButton
              onAction={async () => {
                setBanner(null);
                setError(null);
                try {
                  const res = await clientApiFetch<{ provider: string; recipient: string }>(
                    "/api/v1/super-admin/notification-settings/test-whatsapp",
                    {
                      method: "POST",
                      locale,
                      body: JSON.stringify({ recipient: testPhone.trim() }),
                    },
                  );
                  setBanner(
                    isAr
                      ? `✓ تم الإرسال عبر ${res.provider} إلى ${res.recipient}`
                      : `✓ Dispatched via ${res.provider} to ${res.recipient}`,
                  );
                  await loadSettings();
                } catch (err: unknown) {
                  setError(err instanceof Error ? err.message : "WhatsApp/Webhook test failed.");
                }
              }}
            >
              ⚡ {isAr ? "إرسال رسالة واتساب / Webhook تجريبية" : "Send Test WhatsApp / Webhook"}
            </NextActionButton>
          </div>
        </div>
      </section>
    </div>
  );
}

interface BackupBundleItem {
  bundle_name: string;
  size_mb: number;
  created_at_utc?: string | null;
  encryption?: string;
  control_sha256?: string | null;
  schools_total?: number;
  schools?: Array<{
    slug: string;
    status: string;
    schema_version?: string | null;
    db_sha256?: string | null;
  }>;
}

interface BackupConsolePayload {
  encryption: string;
  timer: {
    unit: string;
    schedule: string;
    active_state: string;
    enabled_state: string;
    next_run?: string | null;
    last_run?: string | null;
  };
  offsite: {
    s3_enabled: boolean;
    endpoint_url: string;
    bucket: string;
    region: string;
    prefix: string;
    access_key_id: string;
    has_secret: boolean;
    secret_masked: string | null;
    retention_daily_days: number;
    retention_weekly_weeks: number;
    retention_days: number;
    last_test_status?: string | null;
    last_test_message?: string | null;
    last_sync_at?: string | null;
    last_sync_status?: string | null;
    last_verify_at?: string | null;
    last_verify_status?: string | null;
  };
  daily: BackupBundleItem[];
  weekly: BackupBundleItem[];
  monthly: BackupBundleItem[];
}

export function SuperAdminBackupHealthPanel() {
  const { locale, isAr } = useLocale();
  const [data, setData] = useState<BackupConsolePayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [verifyReport, setVerifyReport] = useState<Record<string, unknown> | null>(null);
  const [s3SecretInput, setS3SecretInput] = useState("");
  const [savingS3, setSavingS3] = useState(false);

  const loadBackups = useCallback(async () => {
    setLoading(true);
    try {
      const res = await clientApiFetch<BackupConsolePayload>("/api/v1/super-admin/backups", { locale });
      setData(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load backups.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    loadBackups();
  }, [loadBackups]);

  if (loading || !data) {
    return (
      <div className="rounded-xl border bg-white p-6 text-center text-xs text-slate-500 dark:border-white/10 dark:bg-slate-900">
        {isAr ? "جاري تحميل حالة النسخ الاحتياطي..." : "Loading backup health..."}
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {banner && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-bold text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
          {banner}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-bold text-rose-800 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
          {error}
        </div>
      )}

      {/* Systemd Timer + Encryption Telemetry */}
      <div className="grid gap-4 sm:grid-cols-3 text-xs">
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-slate-500">{isAr ? "المؤقت الليلي (Systemd Timer)" : "Nightly Systemd Timer"}</div>
          <div className="mt-1 font-mono text-sm font-extrabold text-emerald-700 dark:text-emerald-400">
            {data.timer.unit} ({data.timer.active_state})
          </div>
          <div className="mt-1 text-[11px] text-slate-500">{data.timer.schedule}</div>
          {data.timer.next_run && (
            <div className="mt-1 text-[11px] text-slate-500">
              {isAr ? "التشغيل القادم:" : "Next run:"} <span className="font-mono">{data.timer.next_run}</span>
            </div>
          )}
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-slate-500">{isAr ? "التشفير والتحقق (At-Rest)" : "Encryption & Integrity"}</div>
          <div className="mt-1 font-mono text-sm font-extrabold text-indigo-700 dark:text-indigo-300">
            {data.encryption} + SHA-256
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {isAr ? "آخر فحص Dry-Run:" : "Last Dry-Run Verify:"}{" "}
            <strong>{data.offsite.last_verify_status || (isAr ? "جاهز للفحص" : "Ready")}</strong>
          </div>
        </div>
        <div className="rounded-xl border bg-white p-4 dark:border-white/10 dark:bg-slate-900">
          <div className="text-slate-500">{isAr ? "النسخ الخارجي (S3 / Cloudflare R2)" : "Off-Site S3 / R2 Mirror"}</div>
          <div className="mt-1 font-mono text-sm font-extrabold">
            {data.offsite.s3_enabled ? `ACTIVE · ${data.offsite.bucket}` : isAr ? "غير مفعّل (محلي فقط)" : "Local Only"}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {isAr ? "آخر مزامنة:" : "Last sync:"} {data.offsite.last_sync_status || "—"}
          </div>
        </div>
      </div>

      {/* Action Buttons & Snapshots */}
      <div className="rounded-2xl border bg-white p-5 dark:border-white/10 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-extrabold">
            {isAr ? "النسخ الاحتياطي الشامل للمنصة (Control Plane + Tenants + Media)" : "Platform Encrypted GFS Backups"}
          </h2>
          <div className="flex flex-wrap gap-2">
            <NextActionButton
              onAction={async () => {
                setBanner(null);
                setError(null);
                try {
                  await clientApiFetch("/api/v1/super-admin/backups/trigger-system", { method: "POST", locale });
                  setBanner(isAr ? "⚡ تم تشغيل نسخة احتياطية فورية في الخلفية." : "⚡ Immediate full system backup started.");
                } catch (err: unknown) {
                  setError(err instanceof Error ? err.message : "Backup trigger failed.");
                }
              }}
            >
              ⚡ {isAr ? "تشغيل نسخة احتياطية فورية" : "Run Immediate Backup"}
            </NextActionButton>
            <NextActionButton
              variant="secondary"
              onAction={async () => {
                setBanner(null);
                setError(null);
                try {
                  const rep = await clientApiFetch<Record<string, unknown>>("/api/v1/super-admin/backups/verify", {
                    method: "POST",
                    locale,
                  });
                  setVerifyReport(rep);
                  setBanner(
                    rep.valid
                      ? isAr
                        ? `🛡️ نجح الفحص غير التدميري: ${String(rep.archives_passed)}/${String(rep.archives_checked)} أرشيفات سليمة (SHA-256 + فك التشفير + pg_restore --list).`
                        : `🛡️ Dry-Run Verify PASSED: ${String(rep.archives_passed)}/${String(rep.archives_checked)} archives verified.`
                      : isAr
                        ? "⚠️ تم اكتشاف خلل في سلامة النسخة الاحتياطية!"
                        : "⚠️ Backup integrity verification reported errors!",
                  );
                  await loadBackups();
                } catch (err: unknown) {
                  setError(err instanceof Error ? err.message : "Verification failed.");
                }
              }}
            >
              🛡️ {isAr ? "فحص سلامة النسخة (Dry-Run Verify)" : "Dry-Run Restore Verify"}
            </NextActionButton>
            <NextActionButton
              variant="secondary"
              onAction={async () => {
                setBanner(null);
                setError(null);
                try {
                  await clientApiFetch("/api/v1/super-admin/backups/cleanup-now", { method: "POST", locale });
                  setBanner(isAr ? "تم تنظيف النسخ المنتهية وفق سياسة GFS." : "GFS retention cleanup completed.");
                  await loadBackups();
                } catch (err: unknown) {
                  setError(err instanceof Error ? err.message : "Cleanup failed.");
                }
              }}
            >
              {isAr ? "تنظيف GFS" : "Prune GFS"}
            </NextActionButton>
          </div>
        </div>

        {verifyReport && (
          <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50/70 p-4 text-xs dark:border-emerald-800 dark:bg-emerald-950/30">
            <div className="font-extrabold">
              {isAr ? "تقرير فحص سلامة النسخة (بدون مساس بقواعد البيانات الحية):" : "Non-Destructive Dry-Run Verification Report:"}{" "}
              <span className="font-mono">{String(verifyReport.bundle_name || "")}</span>
            </div>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {Array.isArray(verifyReport.archives) &&
                verifyReport.archives.map((a: Record<string, unknown>, idx: number) => (
                  <div key={idx} className="rounded-lg border border-emerald-200/80 bg-white/90 p-2.5 font-mono text-[11px] dark:border-white/10 dark:bg-slate-900">
                    <div className="font-bold">{String(a.scope || a.file)}</div>
                    <div className="text-slate-600 dark:text-slate-300">
                      SHA256: {a.sha256_valid ? "OK" : "FAIL"} · Decrypt: {a.decryption_valid ? "OK" : "FAIL"} · TOC: {String(a.toc_entries || 0)}
                    </div>
                  </div>
                ))}
            </div>
          </div>
        )}

        <div className="mt-4 grid gap-4 md:grid-cols-3">
          {(["daily", "weekly", "monthly"] as const).map((tier) => (
            <div key={tier} className="rounded-xl border border-slate-200 p-3.5 dark:border-white/10">
              <div className="text-xs font-extrabold uppercase text-slate-500">{tier}</div>
              {!data[tier]?.length ? (
                <div className="mt-2 text-xs text-slate-400">{isAr ? "لا توجد نسخ" : "No bundles"}</div>
              ) : (
                <ul className="mt-2 space-y-2 text-xs">
                  {data[tier].slice(0, 6).map((b) => (
                    <li key={b.bundle_name} className="rounded-lg bg-slate-50 p-2.5 dark:bg-slate-950">
                      <div className="font-mono font-bold text-slate-900 dark:text-white">
                        {b.bundle_name} ({b.size_mb} MB)
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-500">
                        {b.encryption || "AES-256"} · {b.schools_total || 0} {isAr ? "منشآت" : "tenants"}
                      </div>
                      {b.control_sha256 && (
                        <div className="mt-0.5 truncate font-mono text-[10px] text-emerald-700 dark:text-emerald-400">
                          SHA-256: {b.control_sha256.slice(0, 16)}…
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* Encrypted Off-Site S3 / Cloudflare R2 Settings */}
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setSavingS3(true);
          setBanner(null);
          setError(null);
          try {
            await clientApiFetch("/api/v1/super-admin/backups/s3-settings", {
              method: "PUT",
              locale,
              body: JSON.stringify({
                s3_enabled: data.offsite.s3_enabled,
                endpoint_url: data.offsite.endpoint_url || null,
                bucket: data.offsite.bucket,
                region: data.offsite.region || "auto",
                prefix: data.offsite.prefix || "eduerp-backups",
                access_key_id: data.offsite.access_key_id || null,
                secret_access_key: s3SecretInput.trim() || null,
                retention_daily_days: Number(data.offsite.retention_daily_days) || 14,
                retention_weekly_weeks: Number(data.offsite.retention_weekly_weeks) || 4,
                retention_days: Number(data.offsite.retention_days) || 30,
              }),
            });
            setS3SecretInput("");
            setBanner(isAr ? "تم حفظ وتشفير إعدادات S3 / Cloudflare R2 بنجاح." : "Encrypted S3/R2 settings saved.");
            await loadBackups();
          } catch (err: unknown) {
            setError(err instanceof Error ? err.message : "Failed to save S3/R2 settings.");
          } finally {
            setSavingS3(false);
          }
        }}
        className="rounded-2xl border bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 dark:border-white/10">
          <div>
            <h3 className="text-sm font-extrabold">
              {isAr ? "إعدادات النسخ الخارجي المشفر (AWS S3 / Cloudflare R2)" : "Off-Site Encrypted S3 / Cloudflare R2 Mirror"}
            </h3>
            <p className="text-slate-500">
              {isAr ? "يُشفّر Secret Access Key بـ Fernet ولا يُعرض بنص صريح أبداً." : "Secret Access Key is Fernet-encrypted and masked on read."}
            </p>
          </div>
          <label className="flex items-center gap-2 font-bold">
            <input
              id="s3-mirror-enabled"
              name="s3_enabled"
              type="checkbox"
              checked={data.offsite.s3_enabled}
              onChange={(e) =>
                setData({ ...data, offsite: { ...data.offsite, s3_enabled: e.target.checked } })
              }
            />
            {isAr ? "تفعيل المزامنة الخارجية" : "Enable Off-Site Mirror"}
          </label>
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          <div>
            <label htmlFor="s3-endpoint-url" className="block font-semibold">Endpoint URL (R2 / S3)</label>
            <input
              id="s3-endpoint-url"
              name="endpoint_url"
              type="url"
              value={data.offsite.endpoint_url}
              onChange={(e) => setData({ ...data, offsite: { ...data.offsite, endpoint_url: e.target.value } })}
              placeholder="https://<account>.r2.cloudflarestorage.com"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div>
            <label htmlFor="s3-bucket" className="block font-semibold">Bucket</label>
            <input
              id="s3-bucket"
              name="bucket"
              type="text"
              value={data.offsite.bucket}
              onChange={(e) => setData({ ...data, offsite: { ...data.offsite, bucket: e.target.value } })}
              placeholder="eduerp-offsite-backups"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div>
            <label htmlFor="s3-prefix" className="block font-semibold">Prefix</label>
            <input
              id="s3-prefix"
              name="prefix"
              type="text"
              value={data.offsite.prefix}
              onChange={(e) => setData({ ...data, offsite: { ...data.offsite, prefix: e.target.value } })}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div>
            <label htmlFor="s3-access-key" className="block font-semibold">Access Key ID</label>
            <input
              id="s3-access-key"
              name="access_key_id"
              type="text"
              value={data.offsite.access_key_id}
              onChange={(e) => setData({ ...data, offsite: { ...data.offsite, access_key_id: e.target.value } })}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div>
            <label htmlFor="s3-secret-key" className="block font-semibold">Secret Access Key</label>
            <input
              id="s3-secret-key"
              name="secret_access_key"
              type="password"
              autoComplete="new-password"
              value={s3SecretInput}
              onChange={(e) => setS3SecretInput(e.target.value)}
              placeholder={data.offsite.has_secret ? `${data.offsite.secret_masked || "••••••••"} (unchanged)` : "Enter secret access key"}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-950"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label htmlFor="s3-ret-daily" className="block font-semibold">{isAr ? "يومي (أيام)" : "Daily Keep"}</label>
              <input
                id="s3-ret-daily"
                name="retention_daily_days"
                type="number"
                value={data.offsite.retention_daily_days}
                onChange={(e) =>
                  setData({ ...data, offsite: { ...data.offsite, retention_daily_days: Number(e.target.value) } })
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
            <div>
              <label htmlFor="s3-ret-weekly" className="block font-semibold">{isAr ? "أسبوعي" : "Weekly Keep"}</label>
              <input
                id="s3-ret-weekly"
                name="retention_weekly_weeks"
                type="number"
                value={data.offsite.retention_weekly_weeks}
                onChange={(e) =>
                  setData({ ...data, offsite: { ...data.offsite, retention_weekly_weeks: Number(e.target.value) } })
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 dark:border-white/15 dark:bg-slate-950"
              />
            </div>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
          <NextActionButton
            variant="secondary"
            onAction={async () => {
              setBanner(null);
              setError(null);
              try {
                const res = await clientApiFetch<{ message: string }>("/api/v1/super-admin/backups/s3-settings/test", {
                  method: "POST",
                  locale,
                });
                setBanner(`✓ ${res.message}`);
                await loadBackups();
              } catch (err: unknown) {
                setError(err instanceof Error ? err.message : "S3/R2 connection test failed.");
              }
            }}
          >
            {isAr ? "اختبار اتصال S3 / R2" : "Test S3/R2 Connection"}
          </NextActionButton>
          <NextActionButton
            variant="secondary"
            onAction={async () => {
              setBanner(null);
              setError(null);
              try {
                const res = await clientApiFetch<{ uploaded?: number; bucket?: string }>("/api/v1/super-admin/backups/sync-offsite", {
                  method: "POST",
                  locale,
                });
                setBanner(
                  isAr
                    ? `☁️ تمت مزامنة S3/R2 (تم رفع ${res.uploaded ?? 0} ملفات).`
                    : `☁️ S3/R2 sync completed (uploaded ${res.uploaded ?? 0} objects).`,
                );
                await loadBackups();
              } catch (err: unknown) {
                setError(err instanceof Error ? err.message : "Off-site sync failed.");
              }
            }}
          >
            ☁️ {isAr ? "مزامنة الآن" : "Sync Off-Site Now"}
          </NextActionButton>
          <button
            type="submit"
            disabled={savingS3}
            className="rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white hover:opacity-90 disabled:opacity-50"
          >
            {savingS3 ? (isAr ? "جاري الحفظ..." : "Saving...") : isAr ? "حفظ إعدادات S3/R2" : "Save S3/R2 Settings"}
          </button>
        </div>
      </form>
    </div>
  );
}
