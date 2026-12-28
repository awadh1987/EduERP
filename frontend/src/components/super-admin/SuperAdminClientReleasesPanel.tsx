"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";

interface ClientReleaseRow {
  id: string;
  target_platform: "ANDROID_APK" | "WINDOWS_EXE" | "CAMPUS_EDGE_KIT";
  version: string;
  channel: "STABLE" | "BETA" | "NIGHTLY";
  title_ar: string;
  title_en: string;
  notes_ar?: string | null;
  notes_en?: string | null;
  file_name?: string | null;
  has_local_binary: boolean;
  external_url?: string | null;
  file_size_bytes?: number | null;
  sha256_checksum?: string | null;
  min_os_requirements?: string | null;
  is_published: boolean;
  is_latest: boolean;
  requires_active_subscription?: boolean;
  download_count: number;
  download_url?: string | null;
  created_at?: string;
}

interface BuiltInKitMeta {
  version: string;
  file_name: string;
  file_size_bytes: number;
  sha256_checksum: string;
  download_url: string;
  contents: string[];
}

function formatSize(bytes?: number | null): string {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function SuperAdminClientReleasesPanel() {
  const { locale, isAr } = useLocale();
  const [releases, setReleases] = useState<ClientReleaseRow[]>([]);
  const [builtInKit, setBuiltInKit] = useState<BuiltInKitMeta | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const [sourceMode, setSourceMode] = useState<"upload" | "external">("upload");
  const [file, setFile] = useState<File | null>(null);
  const [form, setForm] = useState({
    target_platform: "ANDROID_APK" as "ANDROID_APK" | "WINDOWS_EXE" | "CAMPUS_EDGE_KIT",
    version: "2.8.0",
    channel: "STABLE" as "STABLE" | "BETA" | "NIGHTLY",
    title_ar: "",
    title_en: "",
    notes_ar: "",
    notes_en: "",
    min_os_requirements: "Android 10+ (API 29+)",
    external_url: "",
    sha256_checksum: "",
    is_published: true,
    is_latest: true,
    requires_active_subscription: true,
  });

  const loadReleases = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await clientApiFetch<{
        releases: ClientReleaseRow[];
        built_in_campus_edge_kit: BuiltInKitMeta;
      }>("/api/v1/super-admin/client-releases", { locale });
      setReleases(Array.isArray(res.releases) ? res.releases : []);
      setBuiltInKit(res.built_in_campus_edge_kit || null);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load client releases.");
    } finally {
      setLoading(false);
    }
  }, [locale]);

  useEffect(() => {
    void loadReleases();
  }, [loadReleases]);

  async function handlePublishRelease(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setNotice(null);
    setError(null);
    try {
      if (sourceMode === "upload" && !file) {
        throw new Error(
          isAr
            ? "يرجى اختيار ملف .apk أو .exe/.msi أو .zip صالح أولاً."
            : "Please select a valid .apk, .exe/.msi, or .zip binary file first.",
        );
      }
      if (sourceMode === "external" && !form.external_url.trim().startsWith("https://")) {
        throw new Error(
          isAr
            ? "يرجى إدخال رابط إصدار خارجي يبدأ بـ https://"
            : "Please provide a valid https:// external release URL.",
        );
      }

      const fd = new FormData();
      fd.append("target_platform", form.target_platform);
      fd.append("version", form.version.trim());
      fd.append("channel", form.channel);
      fd.append(
        "title_ar",
        form.title_ar.trim() ||
          (form.target_platform === "ANDROID_APK"
            ? `تطبيق الأندرويد ${form.version.trim()}`
            : form.target_platform === "WINDOWS_EXE"
              ? `تطبيق الويندوز ${form.version.trim()}`
              : `حزمة خادم الحرم ${form.version.trim()}`),
      );
      fd.append(
        "title_en",
        form.title_en.trim() ||
          (form.target_platform === "ANDROID_APK"
            ? `Android App ${form.version.trim()}`
            : form.target_platform === "WINDOWS_EXE"
              ? `Windows Desktop ${form.version.trim()}`
              : `Campus Edge Kit ${form.version.trim()}`),
      );
      if (form.notes_ar.trim()) fd.append("notes_ar", form.notes_ar.trim());
      if (form.notes_en.trim()) fd.append("notes_en", form.notes_en.trim());
      if (form.min_os_requirements.trim()) fd.append("min_os_requirements", form.min_os_requirements.trim());
      fd.append("is_published", String(form.is_published));
      fd.append("is_latest", String(form.is_latest));
      fd.append("requires_active_subscription", String(form.requires_active_subscription));

      if (sourceMode === "upload" && file) {
        fd.append("file", file);
      } else {
        fd.append("external_url", form.external_url.trim());
        if (form.sha256_checksum.trim()) {
          fd.append("sha256_checksum", form.sha256_checksum.trim());
        }
      }

      await clientApiFetch("/api/v1/super-admin/client-releases", {
        method: "POST",
        locale,
        body: fd,
      });

      setNotice(
        isAr
          ? "تم التحقق من سلامة الملف وحساب SHA-256 ونشر الإصدار بنجاح."
          : "Release binary validated, SHA-256 computed, and published successfully.",
      );
      setFile(null);
      setForm((prev) => ({
        ...prev,
        title_ar: "",
        title_en: "",
        notes_ar: "",
        notes_en: "",
        external_url: "",
        sha256_checksum: "",
      }));
      await loadReleases();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to publish release.");
    } finally {
      setBusy(false);
    }
  }

  async function handleTogglePublished(row: ClientReleaseRow) {
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/super-admin/client-releases/${encodeURIComponent(row.id)}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ is_published: !row.is_published }),
      });
      await loadReleases();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to toggle publication.");
    }
  }

  async function handleToggleSubscriptionGate(row: ClientReleaseRow) {
    setNotice(null);
    setError(null);
    const nextVal = !(row.requires_active_subscription ?? true);
    try {
      await clientApiFetch(`/api/v1/super-admin/client-releases/${encodeURIComponent(row.id)}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ requires_active_subscription: nextVal }),
      });
      setNotice(
        isAr
          ? `تم تحديث شارة اشتراك المنشأة للإصدار ${row.version}.`
          : `Updated subscription badge requirement for ${row.version}.`,
      );
      await loadReleases();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update subscription gate.");
    }
  }

  async function handleMarkLatest(row: ClientReleaseRow) {
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/super-admin/client-releases/${encodeURIComponent(row.id)}`, {
        method: "PATCH",
        locale,
        body: JSON.stringify({ is_latest: true, is_published: true }),
      });
      setNotice(
        isAr
          ? `تم اعتماد الإصدار ${row.version} كأحدث إصدار لـ ${row.target_platform}.`
          : `Marked ${row.version} as latest for ${row.target_platform}.`,
      );
      await loadReleases();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to mark as latest.");
    }
  }

  async function handleDelete(row: ClientReleaseRow) {
    if (
      typeof window !== "undefined" &&
      !window.confirm(
        isAr
          ? `هل أنت متأكد من حذف الإصدار ${row.version} (${row.target_platform})؟`
          : `Delete release ${row.version} (${row.target_platform})?`,
      )
    ) {
      return;
    }
    setNotice(null);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/super-admin/client-releases/${encodeURIComponent(row.id)}`, {
        method: "DELETE",
        locale,
      });
      setNotice(isAr ? "تم حذف الإصدار بنجاح." : "Release deleted.");
      await loadReleases();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete release.");
    }
  }

  async function copyDigest(id: string, sha: string | null | undefined) {
    if (!sha) return;
    try {
      await navigator.clipboard.writeText(sha);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(null), 2000);
    } catch {
      // ignore clipboard errors
    }
  }

  return (
    <div className="space-y-6">
      {/* Header & Built-in Campus Edge Kit Card */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-white/10 dark:bg-slate-900">
        <div>
          <h2 className="text-base font-extrabold">
            📦 {isAr ? "إدارة إصدارات التطبيقات" : "Native Client Releases Manager"}{" "}
            <span dir="ltr" className="inline-block font-mono text-indigo-600 dark:text-indigo-400">
              (.apk / .exe / .zip)
            </span>
          </h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            {isAr
              ? "تحقق تلقائي من Magic Bytes (PE/MSI للويندوز، ZIP+AndroidManifest.xml للأندرويد) مع حساب SHA-256 فوري وعداد تحميلات."
              : "Strict magic-byte validation (PE/MSI for Windows, ZIP + AndroidManifest.xml for Android) with automatic SHA-256 digests and download telemetry."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/downloads"
            target="_blank"
            className="rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/30 dark:bg-indigo-500/15 dark:text-indigo-200"
          >
            🌐 {isAr ? "معاينة مركز التحميل (/downloads)" : "Preview /downloads Hub"}
          </Link>
          {builtInKit && (
            <span className="rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs font-bold text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/15 dark:text-amber-200">
              🔒{" "}
              {isAr
                ? `حزمة خادم الحرم v${builtInKit.version} مقفلة لباقة Enterprise (${formatSize(builtInKit.file_size_bytes)})`
                : `Campus Edge Kit v${builtInKit.version} Enterprise-Gated (${formatSize(builtInKit.file_size_bytes)})`}
            </span>
          )}
        </div>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-900 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-800 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200">
          {error}
        </div>
      )}

      {/* Publish New Release Form */}
      <form
        onSubmit={handlePublishRelease}
        className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 text-xs dark:border-white/10 dark:bg-slate-900"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3 dark:border-white/10">
          <div className="text-sm font-extrabold">
            {isAr ? "+ نشر إصدار تطبيق جديد" : "+ Publish New Client Release"}
          </div>
          <div className="flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 dark:border-white/10 dark:bg-slate-800">
            <button
              type="button"
              onClick={() => setSourceMode("upload")}
              className={`rounded-md px-3 py-1 font-bold ${
                sourceMode === "upload" ? "bg-white text-slate-900 shadow-2xs dark:bg-slate-900 dark:text-white" : "text-slate-500"
              }`}
            >
              {isAr ? "رفع ملف ثنائي (.apk / .exe / .zip)" : "Upload Binary (.apk / .exe / .zip)"}
            </button>
            <button
              type="button"
              onClick={() => setSourceMode("external")}
              className={`rounded-md px-3 py-1 font-bold ${
                sourceMode === "external" ? "bg-white text-slate-900 shadow-2xs dark:bg-slate-900 dark:text-white" : "text-slate-500"
              }`}
            >
              {isAr ? "رابط GitHub Release (HTTPS)" : "GitHub Release URL (HTTPS)"}
            </button>
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <label className="space-y-1">
            <span className="font-bold text-slate-600 dark:text-slate-300">
              {isAr ? "المنصة المستهدفة" : "Target Platform"}
            </span>
            <select
              value={form.target_platform}
              onChange={(e) => {
                const tp = e.target.value as "ANDROID_APK" | "WINDOWS_EXE" | "CAMPUS_EDGE_KIT";
                setForm((prev) => ({
                  ...prev,
                  target_platform: tp,
                  min_os_requirements:
                    tp === "ANDROID_APK"
                      ? "Android 10+ (API 29+)"
                      : tp === "WINDOWS_EXE"
                        ? "Windows 10 / 11 (x64)"
                        : "Docker Desktop / Ubuntu 22.04+",
                }));
              }}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-800"
            >
              <option value="ANDROID_APK">ANDROID_APK (.apk)</option>
              <option value="WINDOWS_EXE">WINDOWS_EXE (.exe / .msi)</option>
              <option value="CAMPUS_EDGE_KIT">CAMPUS_EDGE_KIT (.zip)</option>
            </select>
          </label>

          <label className="space-y-1">
            <span className="font-bold text-slate-600 dark:text-slate-300">
              {isAr ? "رقم الإصدار" : "Version"}
            </span>
            <input
              type="text"
              required
              value={form.version}
              onChange={(e) => setForm((p) => ({ ...p, version: e.target.value }))}
              placeholder="2.8.0"
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-800"
            />
          </label>

          <label className="space-y-1">
            <span className="font-bold text-slate-600 dark:text-slate-300">
              {isAr ? "القناة" : "Channel"}
            </span>
            <select
              value={form.channel}
              onChange={(e) => setForm((p) => ({ ...p, channel: e.target.value as "STABLE" | "BETA" | "NIGHTLY" }))}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-800"
            >
              <option value="STABLE">STABLE</option>
              <option value="BETA">BETA</option>
              <option value="NIGHTLY">NIGHTLY</option>
            </select>
          </label>

          <label className="space-y-1">
            <span className="font-bold text-slate-600 dark:text-slate-300">
              {isAr ? "العنوان بالعربية" : "Arabic Title"}
            </span>
            <input
              type="text"
              value={form.title_ar}
              onChange={(e) => setForm((p) => ({ ...p, title_ar: e.target.value }))}
              placeholder={isAr ? "تطبيق الأندرويد الميداني v2.8.0" : "Android Field App v2.8.0"}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-800"
            />
          </label>

          <label className="space-y-1">
            <span className="font-bold text-slate-600 dark:text-slate-300">
              {isAr ? "العنوان بالإنجليزية" : "English Title"}
            </span>
            <input
              type="text"
              value={form.title_en}
              onChange={(e) => setForm((p) => ({ ...p, title_en: e.target.value }))}
              placeholder="EduCloud Android Client v2.8.0"
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-800"
            />
          </label>

          <label className="space-y-1">
            <span className="font-bold text-slate-600 dark:text-slate-300">
              {isAr ? "متطلبات النظام" : "Min OS Requirements"}
            </span>
            <input
              type="text"
              value={form.min_os_requirements}
              onChange={(e) => setForm((p) => ({ ...p, min_os_requirements: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-800"
            />
          </label>
        </div>

        {sourceMode === "upload" ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 dark:border-white/15 dark:bg-slate-800/50">
            <label className="block space-y-1.5">
              <span className="font-bold text-slate-700 dark:text-slate-200">
                {isAr
                  ? "ملف الحزمة الموقّع (.apk أو .exe / .msi أو .zip)"
                  : "Signed Release Binary (.apk, .exe / .msi, or .zip)"}
              </span>
              <input
                type="file"
                accept=".apk,.exe,.msi,.zip"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
                className="block w-full text-xs"
              />
              <span className="block text-[11px] text-slate-500">
                {isAr
                  ? "يتم فحص Magic Bytes تلقائياً ورفض أي ملف غير مطابق، ثم حفظه في /media/platform/releases وحساب SHA-256."
                  : "Magic bytes are strictly validated before storage in /media/platform/releases with real SHA-256 calculation."}
              </span>
            </label>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1">
              <span className="font-bold text-slate-600 dark:text-slate-300">
                {isAr ? "رابط التحميل الخارجي (HTTPS)" : "External Release URL (HTTPS)"}
              </span>
              <input
                type="url"
                value={form.external_url}
                onChange={(e) => setForm((p) => ({ ...p, external_url: e.target.value }))}
                placeholder="https://github.com/org/repo/releases/download/release-clients-v2.8.0/app-release.apk"
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-800"
              />
            </label>
            <label className="space-y-1">
              <span className="font-bold text-slate-600 dark:text-slate-300">
                {isAr ? "بصمة SHA-256 (64 حرفاً اختيارياً)" : "SHA-256 Checksum (64 hex chars, optional)"}
              </span>
              <input
                type="text"
                value={form.sha256_checksum}
                onChange={(e) => setForm((p) => ({ ...p, sha256_checksum: e.target.value }))}
                placeholder="64-char hex sha256..."
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono dark:border-white/15 dark:bg-slate-800"
              />
            </label>
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <textarea
            rows={2}
            value={form.notes_ar}
            onChange={(e) => setForm((p) => ({ ...p, notes_ar: e.target.value }))}
            placeholder={isAr ? "ملاحظات الإصدار بالعربية (اختياري)..." : "Arabic release notes (optional)..."}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-800"
          />
          <textarea
            rows={2}
            value={form.notes_en}
            onChange={(e) => setForm((p) => ({ ...p, notes_en: e.target.value }))}
            placeholder="English release notes (optional)..."
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 dark:border-white/15 dark:bg-slate-800"
          />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="flex flex-wrap items-center gap-4">
            <label className="flex items-center gap-2 font-semibold">
              <input
                type="checkbox"
                checked={form.is_published}
                onChange={(e) => setForm((p) => ({ ...p, is_published: e.target.checked }))}
              />
              <span>{isAr ? "نشر فوراً على /downloads" : "Publish immediately on /downloads"}</span>
            </label>
            <label className="flex items-center gap-2 font-semibold">
              <input
                type="checkbox"
                checked={form.is_latest}
                onChange={(e) => setForm((p) => ({ ...p, is_latest: e.target.checked }))}
              />
              <span>{isAr ? "اعتماد كأحدث إصدار لهذه المنصة" : "Mark as Latest for platform"}</span>
            </label>
            <label className="flex items-center gap-2 font-semibold">
              <input
                type="checkbox"
                checked={form.requires_active_subscription}
                onChange={(e) =>
                  setForm((p) => ({ ...p, requires_active_subscription: e.target.checked }))
                }
              />
              <span>
                {isAr
                  ? "يتطلب اشتراك منشأة ساري (requires_active_subscription)"
                  : "Requires Active Institution Subscription"}
              </span>
            </label>
          </div>

          <button
            type="submit"
            disabled={busy}
            className="rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {busy
              ? isAr
                ? "جاري التحقق والرفع..."
                : "Validating & Publishing..."
              : isAr
                ? "🚀 نشر الإصدار"
                : "🚀 Publish Release"}
          </button>
        </div>
      </form>

      {/* Published Releases Table */}
      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-white/10 dark:bg-slate-900">
        <table className="w-full text-start text-xs">
          <thead className="border-b bg-slate-50 text-slate-600 dark:border-white/10 dark:bg-slate-800 dark:text-slate-300">
            <tr>
              <th className="px-4 py-3">{isAr ? "المنصة / الإصدار" : "Platform / Version"}</th>
              <th className="px-4 py-3">{isAr ? "الملف والحجم" : "Binary / Source"}</th>
              <th className="px-4 py-3">SHA-256</th>
              <th className="px-4 py-3">{isAr ? "التحميلات" : "Downloads"}</th>
              <th className="px-4 py-3">{isAr ? "الحالة" : "Status"}</th>
              <th className="px-4 py-3">{isAr ? "إجراءات" : "Actions"}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-white/5">
            {loading ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                  {isAr ? "جاري تحميل سجل الإصدارات..." : "Loading release registry..."}
                </td>
              </tr>
            ) : releases.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                  {isAr
                    ? "لا توجد إصدارات .apk أو .exe مرفوعة بعد. حزمة خادم الحرم المحلي متاحة حصرياً عبر لوحة إدارة المنشآت المشتركة بباقة Enterprise."
                    : "No .apk or .exe releases uploaded yet. Campus Edge Server Kits are provisioned exclusively inside Enterprise institution dashboards."}
                </td>
              </tr>
            ) : (
              releases.map((r) => (
                <tr key={r.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                        {r.target_platform}
                      </span>
                      <span className="font-mono font-bold">v{r.version}</span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold dark:bg-slate-800">
                        {r.channel}
                      </span>
                      {r.is_latest && (
                        <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200">
                          LATEST
                        </span>
                      )}
                    </div>
                    <div className="mt-1 text-[11px] font-semibold text-slate-700 dark:text-slate-300">
                      {isAr ? r.title_ar : r.title_en}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="font-mono text-[11px]">{r.file_name || "external-url"}</div>
                    <div className="text-[10px] text-slate-500">
                      {r.has_local_binary ? formatSize(r.file_size_bytes) : "HTTPS Redirect"}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    {r.sha256_checksum ? (
                      <button
                        type="button"
                        onClick={() => void copyDigest(r.id, r.sha256_checksum)}
                        className="font-mono text-[10px] text-indigo-600 hover:underline dark:text-indigo-400"
                        title={r.sha256_checksum}
                      >
                        {copiedId === r.id
                          ? "✅ Copied"
                          : `${r.sha256_checksum.slice(0, 14)}…`}
                      </button>
                    ) : (
                      <span className="text-slate-400">—</span>
                    )}
                  </td>
                  <td className="px-4 py-3 font-mono font-bold tabular-nums">
                    {r.download_count.toLocaleString()}
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex flex-col items-start gap-1">
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                          r.is_published
                            ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-200"
                            : "bg-slate-100 text-slate-500 dark:bg-slate-800"
                        }`}
                      >
                        {r.is_published ? (isAr ? "منشور" : "PUBLISHED") : isAr ? "مخفي" : "DRAFT"}
                      </span>
                      <button
                        type="button"
                        onClick={() => void handleToggleSubscriptionGate(r)}
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold transition ${
                          (r.requires_active_subscription ?? true)
                            ? "bg-amber-50 text-amber-800 hover:bg-amber-100 dark:bg-amber-500/15 dark:text-amber-200"
                            : "bg-slate-100 text-slate-500 hover:bg-slate-200 dark:bg-slate-800"
                        }`}
                        title={
                          isAr
                            ? "تبديل شارة تطلب اشتراك منشأة ساري"
                            : "Toggle requires_active_subscription badge"
                        }
                      >
                        {(r.requires_active_subscription ?? true)
                          ? isAr
                            ? "🔐 يتطلب اشتراكاً سارياً"
                            : "🔐 Active Sub Required"
                          : isAr
                            ? "🌐 بدون شارة اشتراك"
                            : "🌐 Public Client"}
                      </button>
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        onClick={() => void handleTogglePublished(r)}
                        className="rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-semibold hover:bg-slate-100 dark:border-white/15 dark:hover:bg-slate-800"
                      >
                        {r.is_published ? (isAr ? "إخفاء" : "Unpublish") : isAr ? "نشر" : "Publish"}
                      </button>
                      {!r.is_latest && (
                        <button
                          type="button"
                          onClick={() => void handleMarkLatest(r)}
                          className="rounded-lg border border-emerald-200 bg-emerald-50 px-2 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-100 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200"
                        >
                          {isAr ? "تعيين كأحدث" : "Set Latest"}
                        </button>
                      )}
                      {r.download_url && r.is_published && (
                        <a
                          href={r.download_url}
                          className="rounded-lg border border-indigo-200 px-2 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-500/30 dark:text-indigo-300"
                        >
                          ⬇️
                        </a>
                      )}
                      <button
                        type="button"
                        onClick={() => void handleDelete(r)}
                        className="rounded-lg border border-rose-200 px-2 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-500/30 dark:text-rose-300"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
