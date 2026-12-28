"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { clientApiFetch } from "@/lib/api";
import { useLocale } from "@/lib/i18n";
import { normalizeInstitutionType } from "@/lib/institutionTerms";
import TenantUsersAndRolesPanel from "@/components/dashboard/TenantUsersAndRolesPanel";
import EnterpriseOrgManagementPanel from "@/components/dashboard/EnterpriseOrgManagementPanel";
import CommsWebhooksPanel from "@/components/dashboard/CommsWebhooksPanel";
import { CrudModal } from "@/components/shared/CrudPrimitives";

type GovernanceTabId =
  | "rbac"
  | "org_tree"
  | "basic_info"
  | "custom_domains"
  | "branding"
  | "database"
  | "webhooks"
  | "api_keys";

const ACCENT_PRESETS = [
  { id: "royal_indigo", nameAr: "نيلي ملكي (افتراضي)", nameEn: "Royal Indigo", hex: "#3730A3" },
  { id: "oxen_flame", nameAr: "برتقالي أوكسن", nameEn: "Flame Orange", hex: "#F05627" },
  { id: "sapphire_blue", nameAr: "أزرق ياقوتي", nameEn: "Sapphire Blue", hex: "#2563EB" },
  { id: "emerald_green", nameAr: "أخضر زمردي", nameEn: "Emerald Green", hex: "#10B981" },
  { id: "indigo_violet", nameAr: "بنفسجي عصري", nameEn: "Indigo Violet", hex: "#6366F1" },
  { id: "crimson_red", nameAr: "أحمر قرمزي", nameEn: "Crimson Red", hex: "#DC2626" },
  { id: "amber_gold", nameAr: "ذهبي عنبري", nameEn: "Amber Gold", hex: "#D97706" },
  { id: "teal_ocean", nameAr: "تركوازي مؤسسي", nameEn: "Institutional Teal", hex: "#0D9488" },
];

const SIDEBAR_TONES = [
  { id: "edu_midnight", nameAr: "ليلي تعليمي", nameEn: "Edu Midnight", hex: "#090f1c" },
  { id: "obsidian_night", nameAr: "أوبسيديان داكن", nameEn: "Obsidian Night", hex: "#0b0d19" },
  { id: "deep_slate", nameAr: "سليت عميق", nameEn: "Deep Slate", hex: "#0f172a" },
  { id: "carbon_coal", nameAr: "فحم كربوني", nameEn: "Carbon Coal", hex: "#18181b" },
  { id: "dark_petrol", nameAr: "بترولي داكن", nameEn: "Dark Petrol", hex: "#04171d" },
];

interface BrandingStudioState {
  slug: string;
  brand_name_en: string;
  brand_name_ar: string;
  logo_light_url: string | null;
  effective_logo_url: string;
  has_custom_logo: boolean;
  logo_scale_pct: number;
  favicon_url: string | null;
  effective_favicon_url: string;
  has_custom_favicon: boolean;
  official_stamp_url: string | null;
  primary_color: string;
  secondary_color: string;
  accent_color: string;
  sidebar_tone_preset: string;
  sidebar_bg_hex: string;
  report_header_en: string | null;
  report_header_ar: string | null;
  report_footer_en: string | null;
  report_footer_ar: string | null;
  hide_platform_branding: boolean;
}

interface CustomDomainRow {
  id: string;
  domain: string;
  is_primary: boolean;
  verification_token: string;
  dns_status: "PENDING" | "VERIFIED" | "FAILED";
  ssl_status: "PENDING" | "ACTIVE" | "ERROR";
  cname_target: string;
  txt_host: string;
  last_checked_at?: string | null;
  last_error?: string | null;
}

interface DatabaseStatusPayload {
  tenant_slug: string;
  isolated_database_name: string;
  db_provisioning_mode: string;
  db_ssl_mode: string;
  db_host_masked: string;
  pgbouncer_statement_cache_size: number;
  schema_revision: string;
  latest_schema_head: string;
  is_up_to_date: boolean;
  table_count: number;
  db_size_mb: number;
  latency_ms: number;
  external_db_active: boolean;
  edge_kit_entitlement?: {
    entitled: boolean;
    can_provision_role: boolean;
    reason_code: string;
    plan_code: string;
    plan_name_ar?: string;
    plan_name_en?: string;
    subscription_status: string;
    edge_kit_entitled: boolean;
    lease_duration_days: number;
    message_ar?: string;
    message_en?: string;
    latest_issuance?: {
      kit_jti: string;
      action: string;
      plan_code: string;
      issued_by_email: string | null;
      issued_at: string;
      expires_at: string;
    } | null;
  };
  backup_badge: {
    enabled: boolean;
    encryption: string;
    storage_provider: string;
    retention_days: number;
    last_run_status: string;
    last_run_at: string | null;
    latest_snapshot: { file_name: string; size_bytes: number; created_at: string } | null;
  };
}

interface ApiKeyRow {
  id: string;
  name: string;
  key_prefix: string;
  scopes: string[];
  expires_at: string | null;
  last_used_at: string | null;
  last_used_ip: string | null;
  is_active: boolean;
  created_at: string;
  revoked_at: string | null;
}

interface ApiScopeDef {
  code: string;
  label_ar: string;
  label_en: string;
}

export default function TenantSettingsAndDomainsHub({
  initialTab = "branding",
}: {
  initialTab?: GovernanceTabId;
}) {
  const { isAr, dir, locale, brand, updateBrandTheme, updateBrandMeta } = useLocale();
  const [activeTab, setActiveTab] = useState<GovernanceTabId>(initialTab);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Branding studio state
  const [branding, setBranding] = useState<BrandingStudioState | null>(null);
  const [previewTab, setPreviewTab] = useState<"navbar" | "documents" | "emblem" | "landing">("navbar");
  const [savingBranding, setSavingBranding] = useState(false);
  const [uploadingAsset, setUploadingAsset] = useState<string | null>(null);
  const logoInputRef = useRef<HTMLInputElement | null>(null);
  const faviconInputRef = useRef<HTMLInputElement | null>(null);
  const stampInputRef = useRef<HTMLInputElement | null>(null);

  // Basic Info (Org Profile) state
  const [profileForm, setProfileForm] = useState({
    name_ar: brand.brand_name_ar || "",
    name_en: brand.brand_name_en || "",
    currency_code: "YER",
    default_locale: "ar",
    license_ministry_no: "",
    commercial_registration: "",
    tax_id: "",
    phone: "",
    email: "",
    website: "",
    address_ar: "",
    address_en: "",
    executive_head_ar: "",
    executive_head_en: "",
  });
  const [savingProfile, setSavingProfile] = useState(false);

  // Custom Domains state
  const [primarySubdomain, setPrimarySubdomain] = useState("");
  const [cnameTarget, setCnameTarget] = useState("cname.edu-ye.online");
  const [domains, setDomains] = useState<CustomDomainRow[]>([]);
  const [newDomain, setNewDomain] = useState("");
  const [domainBusyId, setDomainBusyId] = useState<string | null>(null);

  // Database telemetry state
  const [dbStatus, setDbStatus] = useState<DatabaseStatusPayload | null>(null);
  const [dbLoading, setDbLoading] = useState(false);
  const [provisioningEdgeKit, setProvisioningEdgeKit] = useState(false);

  // API Keys state
  const [apiKeys, setApiKeys] = useState<ApiKeyRow[]>([]);
  const [availableScopes, setAvailableScopes] = useState<ApiScopeDef[]>([]);
  const [newKeyName, setNewKeyName] = useState("");
  const [newKeyScopes, setNewKeyScopes] = useState<string[]>(["sis:read", "academics:read"]);
  const [newKeyExpiryDays, setNewKeyExpiryDays] = useState(365);
  const [creatingKey, setCreatingKey] = useState(false);
  const [revealedSecret, setRevealedSecret] = useState<{ name: string; secret: string } | null>(null);

  const instType = normalizeInstitutionType(brand.institution_type);

  const copyText = useCallback((key: string, val: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(val).catch(() => {});
    }
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey(null), 2000);
  }, []);

  const loadBranding = useCallback(async () => {
    try {
      const res = await clientApiFetch<BrandingStudioState>("/api/v1/tenant-settings/branding", {
        locale,
      });
      setBranding(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load branding studio.");
    }
  }, [locale]);

  const loadOrgProfile = useCallback(async () => {
    try {
      const res = await clientApiFetch<{
        name_ar: string;
        name_en: string;
        currency_code: string;
        default_locale: string;
        org_legal_metadata?: Record<string, string>;
      }>("/api/v1/tenant-settings/org-profile", { locale });
      const meta = res.org_legal_metadata || {};
      setProfileForm({
        name_ar: res.name_ar || "",
        name_en: res.name_en || "",
        currency_code: res.currency_code || "YER",
        default_locale: res.default_locale || "ar",
        license_ministry_no: meta.license_ministry_no || "",
        commercial_registration: meta.commercial_registration || "",
        tax_id: meta.tax_id || "",
        phone: meta.phone || "",
        email: meta.email || "",
        website: meta.website || "",
        address_ar: meta.address_ar || "",
        address_en: meta.address_en || "",
        executive_head_ar: meta.executive_head_ar || "",
        executive_head_en: meta.executive_head_en || "",
      });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load org profile.");
    }
  }, [locale]);

  const loadDomains = useCallback(async () => {
    try {
      const res = await clientApiFetch<{
        primary_subdomain: string;
        cname_target: string;
        domains: CustomDomainRow[];
      }>("/api/v1/tenant-settings/domains", { locale });
      setPrimarySubdomain(res.primary_subdomain);
      setCnameTarget(res.cname_target);
      setDomains(res.domains || []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load domains.");
    }
  }, [locale]);

  const loadDbStatus = useCallback(async () => {
    setDbLoading(true);
    try {
      const res = await clientApiFetch<DatabaseStatusPayload>(
        "/api/v1/tenant-settings/database-status",
        { locale },
      );
      setDbStatus(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load database telemetry.");
    } finally {
      setDbLoading(false);
    }
  }, [locale]);

  const loadApiKeys = useCallback(async () => {
    try {
      const res = await clientApiFetch<{ available_scopes: ApiScopeDef[]; items: ApiKeyRow[] }>(
        "/api/v1/tenant-settings/api-keys",
        { locale },
      );
      setAvailableScopes(res.available_scopes || []);
      setApiKeys(res.items || []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load API keys.");
    }
  }, [locale]);

  useEffect(() => {
    setNotice(null);
    setError(null);
    if (activeTab === "branding") {
      loadBranding();
    } else if (activeTab === "basic_info") {
      loadOrgProfile();
      loadBranding();
    } else if (activeTab === "custom_domains") {
      loadDomains();
    } else if (activeTab === "database") {
      loadDbStatus();
    } else if (activeTab === "api_keys") {
      loadApiKeys();
    }
  }, [activeTab, loadBranding, loadOrgProfile, loadDomains, loadDbStatus, loadApiKeys]);

  // Apply live branding studio preview to app CSS vars immediately
  function applyLiveBrandState(next: BrandingStudioState) {
    setBranding(next);
    updateBrandTheme({
      primaryColor: next.primary_color,
      secondaryColor: next.secondary_color,
      accentColor: next.accent_color,
    });
    updateBrandMeta({
      brand_name_ar: next.brand_name_ar,
      brand_name_en: next.brand_name_en,
      logo_light_url: next.effective_logo_url,
      favicon_url: next.effective_favicon_url,
      official_stamp_url: next.official_stamp_url,
      logo_scale_pct: next.logo_scale_pct,
      sidebar_tone_preset: next.sidebar_tone_preset,
      sidebar_bg_hex: next.sidebar_bg_hex,
      hide_platform_branding: next.hide_platform_branding,
    });
    if (typeof document !== "undefined" && next.effective_favicon_url) {
      let link = document.querySelector<HTMLLinkElement>("link[rel='icon']");
      if (!link) {
        link = document.createElement("link");
        link.rel = "icon";
        document.head.appendChild(link);
      }
      link.href = next.effective_favicon_url;
    }
  }

  async function handleSaveBranding() {
    if (!branding) return;
    setSavingBranding(true);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ branding: BrandingStudioState }>(
        "/api/v1/tenant-settings/branding",
        {
          method: "PUT",
          locale,
          body: JSON.stringify({
            brand_name_en: branding.brand_name_en,
            brand_name_ar: branding.brand_name_ar,
            primary_color: branding.primary_color,
            secondary_color: branding.secondary_color,
            accent_color: branding.accent_color,
            logo_scale_pct: branding.logo_scale_pct,
            sidebar_tone_preset: branding.sidebar_tone_preset,
            sidebar_bg_hex: branding.sidebar_bg_hex,
            hide_platform_branding: branding.hide_platform_branding,
          }),
        },
      );
      applyLiveBrandState(res.branding);
      setNotice(
        isAr
          ? "تم حفظ الهوية البصرية ولون القائمة الجانبية ومقياس الشعار بنجاح."
          : "Enterprise branding, logo scaling, and sidebar tone saved successfully.",
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save branding.");
    } finally {
      setSavingBranding(false);
    }
  }

  async function handleUploadAsset(assetType: "logo" | "favicon" | "stamp", file: File | null) {
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      setError(isAr ? "الحد الأقصى لحجم الملف هو 2 ميجابايت." : "Maximum file size is 2MB.");
      return;
    }
    setUploadingAsset(assetType);
    setError(null);
    setNotice(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await clientApiFetch<{ branding: BrandingStudioState }>(
        `/api/v1/tenant-settings/branding/assets/${assetType}`,
        { method: "POST", locale, body: fd },
      );
      applyLiveBrandState(res.branding);
      setNotice(isAr ? "تم رفع الأصل البصري والتحقق من بصمته بنجاح." : "Brand asset uploaded & verified.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Asset upload failed.");
    } finally {
      setUploadingAsset(null);
    }
  }

  async function handleDeleteAsset(assetType: "logo" | "favicon" | "stamp") {
    setUploadingAsset(assetType);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ branding: BrandingStudioState }>(
        `/api/v1/tenant-settings/branding/assets/${assetType}`,
        { method: "DELETE", locale },
      );
      applyLiveBrandState(res.branding);
      setNotice(
        isAr
          ? "تمت إزالة الأصل المخصص والعودة للهوية الرسمية للمنصة."
          : "Custom asset removed; platform default identity restored.",
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Asset removal failed.");
    } finally {
      setUploadingAsset(null);
    }
  }

  async function handleSaveOrgProfile(e: React.FormEvent) {
    e.preventDefault();
    setSavingProfile(true);
    setError(null);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/tenant-settings/org-profile", {
        method: "PUT",
        locale,
        body: JSON.stringify(profileForm),
      });
      updateBrandMeta({
        brand_name_ar: profileForm.name_ar,
        brand_name_en: profileForm.name_en,
      });
      setNotice(isAr ? "تم حفظ البيانات القانونية والترخيص بنجاح." : "Legal profile & license saved.");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save org profile.");
    } finally {
      setSavingProfile(false);
    }
  }

  async function handleRegisterDomain(e: React.FormEvent) {
    e.preventDefault();
    if (!newDomain.trim()) return;
    setError(null);
    setNotice(null);
    try {
      await clientApiFetch("/api/v1/tenant-settings/domains", {
        method: "POST",
        locale,
        body: JSON.stringify({ domain: newDomain.trim().toLowerCase(), is_primary: domains.length === 0 }),
      });
      setNewDomain("");
      setNotice(
        isAr
          ? "تم تسجيل النطاق المخصص. أضف سجلات CNAME و TXT ثم اضغط فحص DNS و SSL."
          : "Custom domain registered. Add the CNAME & TXT records then click Verify DNS & SSL.",
      );
      await loadDomains();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Domain registration failed.");
    }
  }

  async function handleVerifyDomain(domainId: string) {
    setDomainBusyId(domainId);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ domain: CustomDomainRow }>(
        `/api/v1/tenant-settings/domains/${domainId}/verify-dns`,
        { method: "POST", locale },
      );
      setNotice(
        res.domain.dns_status === "VERIFIED"
          ? isAr
            ? `✅ تم التحقق من DNS للنطاق ${res.domain.domain} (حالة SSL: ${res.domain.ssl_status}).`
            : `✅ DNS verified for ${res.domain.domain} (SSL: ${res.domain.ssl_status}).`
          : isAr
            ? `ℹ️ تم فحص ${res.domain.domain}: حالة DNS هي ${res.domain.dns_status}. تأكد من انتشار سجل CNAME.`
            : `ℹ️ Checked ${res.domain.domain}: DNS status is ${res.domain.dns_status}. Verify CNAME propagation.`,
      );
      await loadDomains();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "DNS check failed.");
    } finally {
      setDomainBusyId(null);
    }
  }

  async function handleDeleteDomain(domainId: string, domainName: string) {
    if (!window.confirm(isAr ? `حذف النطاق "${domainName}"؟` : `Remove custom domain "${domainName}"?`)) {
      return;
    }
    setDomainBusyId(domainId);
    setError(null);
    try {
      await clientApiFetch(`/api/v1/tenant-settings/domains/${domainId}`, {
        method: "DELETE",
        locale,
      });
      await loadDomains();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete domain.");
    } finally {
      setDomainBusyId(null);
    }
  }

  async function handleProvisionEdgeKit() {
    setProvisioningEdgeKit(true);
    setError(null);
    setNotice(null);
    try {
      const res = await fetch("/api/v1/tenant-settings/edge-node/provision-kit", {
        method: "POST",
        credentials: "include",
        headers: {
          "Accept-Language": locale,
          "X-Requested-With": "school-erp-web",
        },
      });
      if (!res.ok) {
        let msg = `Request failed (${res.status})`;
        try {
          const err = await res.json();
          if (typeof err?.detail === "string") {
            msg = err.detail;
          } else if (err?.detail && typeof err.detail === "object") {
            msg =
              (isAr ? err.detail.message_ar : err.detail.message_en) ||
              err.detail.message_en ||
              msg;
          }
        } catch {
          // ignore parse error
        }
        throw new Error(msg);
      }

      const blob = await res.blob();
      const kitJti = res.headers.get("X-Edge-Kit-JTI") || "";
      const expiresAt = res.headers.get("X-Edge-Lease-Expires-At") || "";
      const cd = res.headers.get("Content-Disposition") || "";
      const match = cd.match(/filename="?([^"]+)"?/i);
      const filename = match?.[1] || `campus-edge-kit-${dbStatus?.tenant_slug || brand.slug || "campus"}.zip`;

      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);

      setNotice(
        isAr
          ? `✅ تم توليد وتحميل حزمة خادم الحرم المحلي المرخّصة (${filename}) برخصة 14 يوماً (JTI: ${kitJti.slice(0, 8)}… — تنتهي ${expiresAt.slice(0, 10)}).`
          : `✅ Provisioned & downloaded licensed Campus Edge Kit (${filename}) with 14-day lease (JTI: ${kitJti.slice(0, 8)}…, expires ${expiresAt.slice(0, 10)}).`,
      );
      await loadDbStatus();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to provision Campus Edge Kit.");
    } finally {
      setProvisioningEdgeKit(false);
    }
  }

  async function handleCreateApiKey(e: React.FormEvent) {
    e.preventDefault();
    if (!newKeyName.trim()) return;
    setCreatingKey(true);
    setError(null);
    setNotice(null);
    try {
      const res = await clientApiFetch<{ plaintext_key: string; api_key: ApiKeyRow }>(
        "/api/v1/tenant-settings/api-keys",
        {
          method: "POST",
          locale,
          body: JSON.stringify({
            name: newKeyName.trim(),
            scopes: newKeyScopes,
            expires_in_days: Number(newKeyExpiryDays) || 365,
          }),
        },
      );
      setRevealedSecret({ name: res.api_key.name, secret: res.plaintext_key });
      setNewKeyName("");
      await loadApiKeys();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to create API key.");
    } finally {
      setCreatingKey(false);
    }
  }

  async function handleRevokeApiKey(keyId: string, name: string) {
    if (!window.confirm(isAr ? `إلغاء تفعيل المفتاح "${name}" فوراً؟` : `Revoke API key "${name}" immediately?`)) {
      return;
    }
    setError(null);
    try {
      await clientApiFetch(`/api/v1/tenant-settings/api-keys/${keyId}/revoke`, {
        method: "POST",
        locale,
      });
      setNotice(isAr ? "تم إلغاء تفعيل المفتاح بنجاح." : "API key revoked.");
      await loadApiKeys();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to revoke API key.");
    }
  }

  const tabs: Array<{ id: GovernanceTabId; icon: string; labelAr: string; labelEn: string }> = [
    { id: "rbac", icon: "🛡️", labelAr: "التحكم والصلاحيات (RBAC)", labelEn: "Admin Control Center" },
    { id: "org_tree", icon: "🏛️", labelAr: "الهيكل والفروع (الشجرة)", labelEn: "Org Profile & Branches" },
    { id: "basic_info", icon: "📋", labelAr: "البيانات القانونية", labelEn: "Basic Info" },
    { id: "custom_domains", icon: "🌐", labelAr: "النطاقات المخصصة (SSL)", labelEn: "Custom Domains" },
    { id: "branding", icon: "🎨", labelAr: "استوديو الهوية والمظهر", labelEn: "Enterprise Branding" },
    { id: "database", icon: "🗄️", labelAr: "قاعدة البيانات والترحيل", labelEn: "Database & Migration" },
    { id: "webhooks", icon: "🔗", labelAr: "Webhooks والإشعارات", labelEn: "Webhooks" },
    { id: "api_keys", icon: "🔑", labelAr: "مفاتيح API", labelEn: "API Keys" },
  ];

  const effectivePrimary = branding?.primary_color || brand.primary_color || "#3730A3";
  const effectiveSidebar = branding?.sidebar_bg_hex || "#090f1c";
  const effectiveLogo = branding?.effective_logo_url || "/brand/eduerp-logo.png";
  const effectiveScale = branding?.logo_scale_pct ?? 100;
  const displayName = isAr
    ? branding?.brand_name_ar || brand.brand_name_ar
    : branding?.brand_name_en || brand.brand_name_en;

  return (
    <div dir={dir} className="space-y-5">
      {/* Header Banner */}
      <div className="rounded-2xl border border-slate-200/80 bg-white/85 p-5 shadow-xs backdrop-blur-md dark:border-white/10 dark:bg-slate-900/75">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3.5">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-indigo-400/30 bg-indigo-950/10 p-1.5 dark:bg-slate-950">
              <img
                src={effectiveLogo}
                alt={displayName}
                className="h-full w-full object-contain"
              />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-lg font-extrabold text-slate-900 dark:text-white">
                  {isAr ? "إعدادات المنشأة والنطاقات والحوكمة المؤسسية" : "Tenant Settings, Domains & Enterprise Governance"}
                </h1>
                <span className="rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2.5 py-0.5 font-mono text-[11px] font-bold text-indigo-700 dark:text-indigo-300">
                  {brand.slug}
                </span>
              </div>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                {isAr
                  ? "مركز الحوكمة الموحّد لإدارة الصلاحيات، الشجرة المؤسسية، النطاقات المخصصة، استوديو الهوية، قاعدة البيانات المعزولة، ومفاتيح API."
                  : "Unified governance control center for RBAC, Org Hierarchy, Custom Domains, Branding Studio, Isolated DB Telemetry, Webhooks & Scoped API Keys."}
              </p>
            </div>
          </div>
        </div>

        {/* 8-Tab Pill Navigation */}
        <div className="mt-4 flex flex-wrap gap-1.5 border-t border-slate-200/70 pt-4 dark:border-white/10">
          {tabs.map((tab) => {
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-2 text-xs font-bold transition ${
                  active
                    ? "text-white shadow-md"
                    : "border border-slate-200/80 bg-slate-100/70 text-slate-700 hover:bg-slate-200/70 dark:border-white/10 dark:bg-slate-800/70 dark:text-slate-200 dark:hover:bg-slate-800"
                }`}
                style={active ? { backgroundColor: effectivePrimary } : undefined}
              >
                <span>{tab.icon}</span>
                <span>{isAr ? tab.labelAr : tab.labelEn}</span>
              </button>
            );
          })}
        </div>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-300/60 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-emerald-200">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-xl border border-rose-300/60 bg-rose-50 px-4 py-3 text-xs font-semibold text-rose-700 dark:border-rose-500/30 dark:bg-rose-950/40 dark:text-rose-200">
          ⚠️ {error}
        </div>
      )}

      {/* TAB 1: Admin Control Center (RBAC) */}
      {activeTab === "rbac" && <TenantUsersAndRolesPanel />}

      {/* TAB 2: Org Profile & Branches (Tree) */}
      {activeTab === "org_tree" && <EnterpriseOrgManagementPanel />}

      {/* TAB 3: Basic Info (Legal Identity & Official Stamp) */}
      {activeTab === "basic_info" && (
        <form
          onSubmit={handleSaveOrgProfile}
          className="grid grid-cols-1 gap-5 lg:grid-cols-12"
        >
          <div className="space-y-4 rounded-2xl border border-slate-200/80 bg-white/85 p-5 dark:border-white/10 dark:bg-slate-900/75 lg:col-span-8">
            <h2 className="text-sm font-extrabold text-slate-900 dark:text-white">
              {isAr ? "الهوية القانونية والتراخيص الرسمية" : "Legal Identity & Ministry Licensing"}
            </h2>

            <div className="grid grid-cols-1 gap-3.5 text-xs sm:grid-cols-2">
              <div>
                <label className="mb-1 block font-bold">{isAr ? "الاسم الرسمي (عربي)" : "Official Name (AR)"}</label>
                <input
                  type="text"
                  required
                  value={profileForm.name_ar}
                  onChange={(e) => setProfileForm({ ...profileForm, name_ar: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block font-bold">{isAr ? "الاسم الرسمي (إنجليزي)" : "Official Name (EN)"}</label>
                <input
                  type="text"
                  required
                  dir="ltr"
                  value={profileForm.name_en}
                  onChange={(e) => setProfileForm({ ...profileForm, name_en: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block font-bold">
                  {instType === "COLLEGE_UNIVERSITY"
                    ? isAr
                      ? "رقم ترخيص وزارة التعليم العالي (MOHE)"
                      : "Ministry of Higher Education License No."
                    : isAr
                      ? "رقم ترخيص وزارة التربية والتعليم"
                      : "Ministry of Education License No."}
                </label>
                <input
                  type="text"
                  dir="ltr"
                  value={profileForm.license_ministry_no}
                  onChange={(e) => setProfileForm({ ...profileForm, license_ministry_no: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block font-bold">{isAr ? "السجل التجاري / الرقم الضريبي" : "Commercial Reg / Tax ID"}</label>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="text"
                    dir="ltr"
                    placeholder="CR No."
                    value={profileForm.commercial_registration}
                    onChange={(e) => setProfileForm({ ...profileForm, commercial_registration: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                  />
                  <input
                    type="text"
                    dir="ltr"
                    placeholder="Tax ID"
                    value={profileForm.tax_id}
                    onChange={(e) => setProfileForm({ ...profileForm, tax_id: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                  />
                </div>
              </div>
              <div>
                <label className="mb-1 block font-bold">{isAr ? "العملة الأساسية" : "Base Currency"}</label>
                <select
                  value={profileForm.currency_code}
                  onChange={(e) => setProfileForm({ ...profileForm, currency_code: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                >
                  <option value="YER">YER — Yemeni Rial</option>
                  <option value="SAR">SAR — Saudi Riyal</option>
                  <option value="USD">USD — US Dollar</option>
                  <option value="AED">AED — UAE Dirham</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block font-bold">{isAr ? "اللغة الافتراضية" : "Default Locale"}</label>
                <select
                  value={profileForm.default_locale}
                  onChange={(e) => setProfileForm({ ...profileForm, default_locale: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                >
                  <option value="ar">العربية (RTL)</option>
                  <option value="en">English (LTR)</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block font-bold">{isAr ? "الهاتف الرسمي" : "Official Phone"}</label>
                <input
                  type="text"
                  dir="ltr"
                  value={profileForm.phone}
                  onChange={(e) => setProfileForm({ ...profileForm, phone: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block font-bold">{isAr ? "البريد الرسمي" : "Official Email"}</label>
                <input
                  type="email"
                  dir="ltr"
                  value={profileForm.email}
                  onChange={(e) => setProfileForm({ ...profileForm, email: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block font-bold">
                  {instType === "COLLEGE_UNIVERSITY"
                    ? isAr
                      ? "رئيس الجامعة (عربي)"
                      : "University President (AR)"
                    : isAr
                      ? "مدير المنشأة (عربي)"
                      : "Executive Director (AR)"}
                </label>
                <input
                  type="text"
                  value={profileForm.executive_head_ar}
                  onChange={(e) => setProfileForm({ ...profileForm, executive_head_ar: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block font-bold">
                  {instType === "COLLEGE_UNIVERSITY"
                    ? isAr
                      ? "رئيس الجامعة (إنجليزي)"
                      : "University President (EN)"
                    : isAr
                      ? "مدير المنشأة (إنجليزي)"
                      : "Executive Director (EN)"}
                </label>
                <input
                  type="text"
                  dir="ltr"
                  value={profileForm.executive_head_en}
                  onChange={(e) => setProfileForm({ ...profileForm, executive_head_en: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block font-bold">{isAr ? "العنوان (عربي)" : "Address (AR)"}</label>
                <input
                  type="text"
                  value={profileForm.address_ar}
                  onChange={(e) => setProfileForm({ ...profileForm, address_ar: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block font-bold">{isAr ? "العنوان (إنجليزي)" : "Address (EN)"}</label>
                <input
                  type="text"
                  dir="ltr"
                  value={profileForm.address_en}
                  onChange={(e) => setProfileForm({ ...profileForm, address_en: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>
            </div>

            <div className="flex justify-end pt-2">
              <button
                type="submit"
                disabled={savingProfile}
                className="rounded-xl px-5 py-2.5 text-xs font-bold text-white shadow-sm disabled:opacity-50"
                style={{ backgroundColor: effectivePrimary }}
              >
                {savingProfile ? (isAr ? "جاري الحفظ..." : "Saving...") : isAr ? "حفظ البيانات القانونية" : "Save Legal Profile"}
              </button>
            </div>
          </div>

          {/* Official Stamp Card */}
          <div className="space-y-4 rounded-2xl border border-slate-200/80 bg-white/85 p-5 dark:border-white/10 dark:bg-slate-900/75 lg:col-span-4">
            <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
              {isAr ? "الختم الرسمي للوثائق والشهادات" : "Official Institutional Stamp"}
            </h3>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {isAr
                ? "يُدمج تلقائياً في إيصالات الرسوم وكشوف الدرجات والشهادات الصادرة عبر WeasyPrint PDF."
                : "Embedded automatically into tuition receipts, transcripts & official WeasyPrint PDFs."}
            </p>
            <div className="flex h-36 items-center justify-center rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-950/60">
              {branding?.official_stamp_url ? (
                <img
                  src={branding.official_stamp_url}
                  alt="Official Stamp"
                  className="max-h-28 max-w-full object-contain"
                />
              ) : (
                <span className="text-xs text-slate-400">
                  {isAr ? "لم يتم رفع الختم الرسمي بعد" : "No official stamp uploaded yet"}
                </span>
              )}
            </div>
            <input
              ref={stampInputRef}
              type="file"
              accept=".png,.svg,.webp,.jpg,.jpeg"
              className="hidden"
              onChange={(e) => {
                void handleUploadAsset("stamp", e.target.files?.[0] || null);
                e.target.value = "";
              }}
            />
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={uploadingAsset === "stamp"}
                onClick={() => stampInputRef.current?.click()}
                className="flex-1 rounded-xl border border-indigo-500/40 bg-indigo-500/15 px-3 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-500/25 dark:text-indigo-200"
              >
                {uploadingAsset === "stamp"
                  ? isAr
                    ? "جاري الرفع..."
                    : "Uploading..."
                  : isAr
                    ? "رفع صورة الختم (PNG/SVG)"
                    : "Upload Official Stamp"}
              </button>
              {branding?.official_stamp_url && (
                <button
                  type="button"
                  onClick={() => handleDeleteAsset("stamp")}
                  className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs font-bold text-rose-600 dark:text-rose-300"
                >
                  {isAr ? "حذف" : "Remove"}
                </button>
              )}
            </div>
          </div>
        </form>
      )}

      {/* TAB 4: Custom Domains (SSL) */}
      {activeTab === "custom_domains" && (
        <div className="space-y-5 rounded-2xl border border-slate-200/80 bg-white/85 p-5 dark:border-white/10 dark:bg-slate-900/75">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200/70 pb-4 dark:border-white/10">
            <div>
              <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
                {isAr ? "إدارة النطاقات المخصصة وشهادات SSL" : "Custom Domains & Automated SSL/TLS"}
              </h2>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                {isAr
                  ? "اربط نطاق مؤسستك الرسمي مباشرة بقاعدة بياناتك المعزولة مع توجيه Host تلقائي."
                  : "Bind your institutional FQDN directly to your isolated tenant database with verified Host routing."}
              </p>
            </div>
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2 text-xs">
              <div className="text-[10px] font-bold uppercase text-emerald-700 dark:text-emerald-300">
                {isAr ? "النطاق الفرعي الأساسي النشط" : "Primary Platform Subdomain"}
              </div>
              <div dir="ltr" className="font-mono font-bold text-slate-900 dark:text-white">
                https://{primarySubdomain || `${brand.slug}.edu-ye.online`}
              </div>
            </div>
          </div>

          <form onSubmit={handleRegisterDomain} className="flex flex-wrap items-center gap-2.5">
            <input
              type="text"
              dir="ltr"
              required
              value={newDomain}
              onChange={(e) => setNewDomain(e.target.value)}
              placeholder="e.g. erp.msu.edu.ye or portal.alwaha.edu.ye"
              className="min-w-[260px] flex-1 rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 font-mono text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-white"
            />
            <button
              type="submit"
              className="rounded-xl px-5 py-2.5 text-xs font-bold text-white shadow-sm"
              style={{ backgroundColor: effectivePrimary }}
            >
              + {isAr ? "ربط نطاق مخصص" : "Register Custom Domain"}
            </button>
          </form>

          {domains.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-xs text-slate-500 dark:border-slate-700">
              {isAr ? "لا توجد نطاقات مخصصة مسجلة حتى الآن." : "No custom domains registered yet."}
            </div>
          ) : (
            <div className="space-y-3">
              {domains.map((d) => (
                <div
                  key={d.id}
                  className="rounded-xl border border-slate-200 bg-slate-50/80 p-4 dark:border-slate-800 dark:bg-slate-950/70"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span dir="ltr" className="font-mono text-sm font-extrabold text-slate-900 dark:text-white">
                        {d.domain}
                      </span>
                      {d.is_primary && (
                        <span className="rounded-full bg-indigo-500/15 px-2 py-0.5 text-[10px] font-bold text-indigo-700 dark:text-indigo-300">
                          {isAr ? "أساسي" : "Primary"}
                        </span>
                      )}
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          d.dns_status === "VERIFIED"
                            ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                            : d.dns_status === "FAILED"
                              ? "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                              : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                        }`}
                      >
                        DNS: {d.dns_status}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          d.ssl_status === "ACTIVE"
                            ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                            : "bg-sky-500/15 text-sky-700 dark:text-sky-300"
                        }`}
                      >
                        SSL: {d.ssl_status}
                      </span>
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={domainBusyId === d.id}
                        onClick={() => handleVerifyDomain(d.id)}
                        className="rounded-xl border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-bold text-indigo-700 hover:bg-indigo-500/25 disabled:opacity-50 dark:text-indigo-200"
                      >
                        {domainBusyId === d.id
                          ? isAr
                            ? "جاري الفحص..."
                            : "Checking..."
                          : isAr
                            ? "🔍 فحص DNS و SSL"
                            : "🔍 Verify DNS & SSL"}
                      </button>
                      <button
                        type="button"
                        disabled={domainBusyId === d.id}
                        onClick={() => handleDeleteDomain(d.id, d.domain)}
                        className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs font-bold text-rose-600 dark:text-rose-300"
                      >
                        {isAr ? "حذف" : "Delete"}
                      </button>
                    </div>
                  </div>

                  {/* DNS CNAME / TXT Copy Records */}
                  <div className="mt-3 grid grid-cols-1 gap-2 text-[11px] sm:grid-cols-2">
                    <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 dark:border-slate-800 dark:bg-slate-900">
                      <div className="min-w-0">
                        <span className="font-bold text-indigo-600 dark:text-indigo-400">CNAME</span>{" "}
                        <span dir="ltr" className="font-mono text-slate-600 dark:text-slate-300">
                          {d.domain} → {d.cname_target || cnameTarget}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => copyText(`cname-${d.id}`, d.cname_target || cnameTarget)}
                        className="shrink-0 rounded bg-slate-100 px-2 py-1 text-[10px] font-bold hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200"
                      >
                        {copiedKey === `cname-${d.id}` ? "✓" : isAr ? "نسخ" : "Copy"}
                      </button>
                    </div>

                    <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 dark:border-slate-800 dark:bg-slate-900">
                      <div className="min-w-0 truncate">
                        <span className="font-bold text-amber-600 dark:text-amber-400">TXT</span>{" "}
                        <span dir="ltr" className="font-mono text-slate-600 dark:text-slate-300">
                          {d.verification_token}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => copyText(`txt-${d.id}`, d.verification_token)}
                        className="shrink-0 rounded bg-slate-100 px-2 py-1 text-[10px] font-bold hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200"
                      >
                        {copiedKey === `txt-${d.id}` ? "✓" : isAr ? "نسخ" : "Copy"}
                      </button>
                    </div>
                  </div>
                  {d.last_error && (
                    <div className="mt-2 text-[11px] text-amber-600 dark:text-amber-400">
                      {d.last_error}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 5: Enterprise Branding Studio + 4-Tab Live UI Previews */}
      {activeTab === "branding" && branding && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Left 7 Cols: Controls */}
          <div className="space-y-5 lg:col-span-7">
            {/* Corporate Logo + Scaling Slider */}
            <div className="rounded-2xl border border-slate-200/80 bg-white/85 p-5 dark:border-white/10 dark:bg-slate-900/75">
              <div className="mb-3 flex items-center justify-between">
                <span className="text-xs font-extrabold uppercase tracking-wider text-slate-700 dark:text-slate-200">
                  🖼️ {isAr ? "شعار المنشأة الرسمي (Corporate Logo)" : "Corporate Logo Asset"}
                </span>
                {branding.has_custom_logo && (
                  <button
                    type="button"
                    onClick={() => handleDeleteAsset("logo")}
                    className="text-xs font-bold text-rose-600 hover:underline dark:text-rose-400"
                  >
                    {isAr ? "إزالة والعودة لشعار المنصة" : "Remove & Restore Default"}
                  </button>
                )}
              </div>

              <div
                onClick={() => logoInputRef.current?.click()}
                className="flex cursor-pointer flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed border-slate-300 bg-slate-50/70 p-6 text-center transition hover:border-indigo-500 dark:border-slate-700 dark:bg-slate-950/60"
              >
                <input
                  ref={logoInputRef}
                  type="file"
                  accept=".png,.svg,.jpg,.jpeg,.webp"
                  className="hidden"
                  onChange={(e) => {
                    void handleUploadAsset("logo", e.target.files?.[0] || null);
                    e.target.value = "";
                  }}
                />
                <div className="flex h-24 w-48 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
                  <img
                    src={effectiveLogo}
                    alt={displayName}
                    style={{ transform: `scale(${effectiveScale / 100})` }}
                    className="max-h-full max-w-full object-contain transition-transform"
                  />
                </div>
                <div className="text-xs font-bold text-slate-700 dark:text-slate-200">
                  {uploadingAsset === "logo"
                    ? isAr
                      ? "جاري رفع ومعالجة الشعار..."
                      : "Uploading & verifying magic bytes..."
                    : isAr
                      ? "انقر لرفع شعار جديد (PNG, SVG, JPG, WEBP — بحد أقصى 2MB)"
                      : "Click to upload corporate logo (PNG, SVG, JPG, WEBP — Max 2MB)"}
                </div>
              </div>

              {/* Logo Scaling Slider 50% - 150% */}
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200/70 pt-3.5 dark:border-white/10">
                <div className="flex items-center gap-2 text-xs font-bold text-slate-700 dark:text-slate-200">
                  <span>📐 {isAr ? "مقياس وتكبير الشعار (Logo Scaling):" : "Logo Scaling:"}</span>
                  <span className="rounded bg-indigo-500/15 px-2 py-0.5 font-mono text-indigo-700 dark:text-indigo-300">
                    {effectiveScale}%
                  </span>
                </div>
                <div className="flex items-center gap-3">
                  <input
                    type="range"
                    min={50}
                    max={150}
                    step={5}
                    value={effectiveScale}
                    onChange={(e) =>
                      applyLiveBrandState({
                        ...branding,
                        logo_scale_pct: Number(e.target.value),
                      })
                    }
                    className="w-44 accent-indigo-600"
                  />
                  <button
                    type="button"
                    onClick={() => applyLiveBrandState({ ...branding, logo_scale_pct: 100 })}
                    className="font-mono text-[11px] font-bold text-slate-500 underline hover:text-indigo-600"
                  >
                    100%
                  </button>
                </div>
              </div>
            </div>

            {/* Custom Favicon Upload */}
            <div className="rounded-2xl border border-slate-200/80 bg-white/85 p-5 dark:border-white/10 dark:bg-slate-900/75">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="flex items-center gap-3.5">
                  <div className="flex h-12 w-12 items-center justify-center rounded-xl border border-slate-200 bg-slate-100 p-2 dark:border-slate-700 dark:bg-slate-950">
                    <img
                      src={branding.effective_favicon_url}
                      alt="Favicon"
                      className="h-8 w-8 object-contain"
                    />
                  </div>
                  <div>
                    <div className="text-xs font-extrabold text-slate-900 dark:text-white">
                      {isAr ? "أيقونة المتصفح (Custom Favicon)" : "Custom Browser Favicon"}
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                      {isAr
                        ? "تظهر في تبويب المتصفح وتطبيق PWA (.ico, .svg, .png — حد أقصى 2MB)"
                        : "Displayed in browser tabs & PWA manifest (.ico, .svg, .png — Max 2MB)"}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <input
                    ref={faviconInputRef}
                    type="file"
                    accept=".ico,.svg,.png"
                    className="hidden"
                    onChange={(e) => {
                      void handleUploadAsset("favicon", e.target.files?.[0] || null);
                      e.target.value = "";
                    }}
                  />
                  <button
                    type="button"
                    disabled={uploadingAsset === "favicon"}
                    onClick={() => faviconInputRef.current?.click()}
                    className="rounded-xl border border-slate-300 bg-slate-100 px-3.5 py-2 text-xs font-bold text-slate-800 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
                  >
                    {uploadingAsset === "favicon"
                      ? isAr
                        ? "جاري الرفع..."
                        : "Uploading..."
                      : isAr
                        ? "رفع Favicon"
                        : "Upload Favicon"}
                  </button>
                  {branding.has_custom_favicon && (
                    <button
                      type="button"
                      onClick={() => handleDeleteAsset("favicon")}
                      className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-2.5 py-2 text-xs font-bold text-rose-600 dark:text-rose-300"
                    >
                      {isAr ? "حذف" : "Reset"}
                    </button>
                  )}
                </div>
              </div>
            </div>

            {/* Primary Accent Color Swatches + Dark Sidebar Tone Presets */}
            <div className="space-y-5 rounded-2xl border border-slate-200/80 bg-white/85 p-5 dark:border-white/10 dark:bg-slate-900/75">
              <div>
                <div className="mb-3 flex items-center justify-between">
                  <span className="text-xs font-extrabold uppercase tracking-wider text-slate-700 dark:text-slate-200">
                    🎨 {isAr ? "لون السمة والتركيز الرئيسي (Primary Accent)" : "Primary Brand Accent Color"}
                  </span>
                  <span dir="ltr" className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs font-bold dark:bg-slate-800">
                    {effectivePrimary.toUpperCase()}
                  </span>
                </div>

                <div className="grid grid-cols-4 gap-2 sm:grid-cols-8">
                  {ACCENT_PRESETS.map((swatch) => {
                    const selected = effectivePrimary.toLowerCase() === swatch.hex.toLowerCase();
                    return (
                      <button
                        key={swatch.id}
                        type="button"
                        title={isAr ? swatch.nameAr : swatch.nameEn}
                        onClick={() => applyLiveBrandState({ ...branding, primary_color: swatch.hex })}
                        className={`flex h-10 w-full items-center justify-center rounded-xl transition ${
                          selected ? "scale-105 ring-2 ring-indigo-400 ring-offset-2 dark:ring-offset-slate-900" : "opacity-90 hover:scale-105"
                        }`}
                        style={{ backgroundColor: swatch.hex }}
                      >
                        {selected && <span className="text-sm font-black text-white">✓</span>}
                      </button>
                    );
                  })}
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-3">
                  <span className="text-xs text-slate-500 dark:text-slate-400">
                    {isAr ? "أو اختر كود لون HEX مخصص:" : "Or custom brand HEX:"}
                  </span>
                  <div className="flex items-center gap-2 rounded-xl border border-slate-300 bg-slate-50 px-2.5 py-1 dark:border-slate-700 dark:bg-slate-950">
                    <input
                      type="color"
                      value={effectivePrimary}
                      onChange={(e) => applyLiveBrandState({ ...branding, primary_color: e.target.value })}
                      className="h-6 w-6 cursor-pointer border-0 bg-transparent"
                    />
                    <input
                      type="text"
                      dir="ltr"
                      value={effectivePrimary}
                      onChange={(e) => {
                        const v = e.target.value;
                        setBranding({ ...branding, primary_color: v });
                        if (/^#[0-9A-Fa-f]{6}$/.test(v)) {
                          updateBrandTheme({ primaryColor: v });
                        }
                      }}
                      className="w-20 bg-transparent font-mono text-xs font-bold uppercase outline-none"
                    />
                  </div>
                </div>
              </div>

              {/* 5 Dark Sidebar Tone Presets */}
              <div className="border-t border-slate-200/70 pt-4 dark:border-white/10">
                <div className="mb-3 flex items-center justify-between">
                  <span className="text-xs font-extrabold uppercase tracking-wider text-slate-700 dark:text-slate-200">
                    🧭 {isAr ? "نغمة القائمة الجانبية الداكنة (Dark Sidebar Tone)" : "Dark Sidebar Tone Presets"}
                  </span>
                  <span dir="ltr" className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs font-bold dark:bg-slate-800">
                    {effectiveSidebar.toUpperCase()}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                  {SIDEBAR_TONES.map((tone) => {
                    const selected = branding.sidebar_tone_preset === tone.id;
                    return (
                      <button
                        key={tone.id}
                        type="button"
                        onClick={() =>
                          applyLiveBrandState({
                            ...branding,
                            sidebar_tone_preset: tone.id,
                            sidebar_bg_hex: tone.hex,
                          })
                        }
                        className={`flex items-center gap-2 rounded-xl border px-2.5 py-2 text-start text-[11px] font-bold transition ${
                          selected
                            ? "border-indigo-500 bg-indigo-500/15 text-indigo-700 dark:text-white"
                            : "border-slate-200 bg-slate-50 text-slate-600 hover:border-slate-400 dark:border-slate-800 dark:bg-slate-950/70 dark:text-slate-300"
                        }`}
                      >
                        <span
                          className="h-4 w-4 shrink-0 rounded-full border border-white/25"
                          style={{ backgroundColor: tone.hex }}
                        />
                        <span className="truncate">{isAr ? tone.nameAr : tone.nameEn}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200/70 pt-4 dark:border-white/10">
                <label className="flex items-center gap-2 text-xs font-semibold text-slate-700 dark:text-slate-200">
                  <input
                    type="checkbox"
                    checked={branding.hide_platform_branding}
                    onChange={(e) =>
                      setBranding({ ...branding, hide_platform_branding: e.target.checked })
                    }
                  />
                  <span>{isAr ? "إخفاء علامة المنصة (الهوية البيضاء الكاملة)" : "Hide Platform Branding (White-Label)"}</span>
                </label>

                <button
                  type="button"
                  disabled={savingBranding}
                  onClick={handleSaveBranding}
                  className="rounded-xl px-5 py-2.5 text-xs font-bold text-white shadow-md transition hover:brightness-110 disabled:opacity-50"
                  style={{ backgroundColor: effectivePrimary }}
                >
                  {savingBranding ? (isAr ? "جاري الحفظ..." : "Saving...") : isAr ? "💾 حفظ تخصيص الهوية" : "💾 Save Branding"}
                </button>
              </div>
            </div>
          </div>

          {/* Right 5 Cols: 4-Tab LIVE UI PREVIEWS */}
          <div className="lg:col-span-5">
            <div className="sticky top-20 space-y-4 rounded-2xl border border-slate-200/80 bg-white/85 p-5 shadow-sm dark:border-white/10 dark:bg-slate-900/75">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/70 pb-3 dark:border-white/10">
                <span className="text-xs font-extrabold uppercase tracking-wider text-emerald-600 dark:text-emerald-400">
                  👁️ {isAr ? "معاينة الواجهة الحية" : "LIVE UI PREVIEWS"}
                </span>
                <div className="flex rounded-xl border border-slate-200 bg-slate-100 p-0.5 text-[11px] font-bold dark:border-slate-800 dark:bg-slate-950">
                  {(
                    [
                      ["navbar", isAr ? "الشريط" : "Navbar"],
                      ["documents", isAr ? "الوثائق" : "Documents"],
                      ["emblem", isAr ? "الشعار" : "Full Emblem"],
                      ["landing", isAr ? "الهبوط" : "Landing"],
                    ] as const
                  ).map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setPreviewTab(id)}
                      className={`rounded-lg px-2.5 py-1 transition ${
                        previewTab === id
                          ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-white"
                          : "text-slate-500 hover:text-slate-800 dark:text-slate-400"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Preview 1: Navbar & Glass Sidebar */}
              {previewTab === "navbar" && (
                <div className="overflow-hidden rounded-xl border border-slate-800 shadow-lg" style={{ backgroundColor: effectiveSidebar }}>
                  <div className="flex h-12 items-center justify-between border-b border-white/10 bg-black/30 px-3">
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-8 w-8 items-center justify-center overflow-hidden rounded-lg bg-white/95 p-1">
                        <img
                          src={effectiveLogo}
                          alt="Preview"
                          style={{ transform: `scale(${effectiveScale / 100})` }}
                          className="h-full w-full object-contain"
                        />
                      </div>
                      <div className="leading-tight">
                        <div className="max-w-[140px] truncate text-xs font-bold text-white">{displayName}</div>
                        <div className="font-mono text-[9px] text-slate-400">{branding.slug}.edu-ye.online</div>
                      </div>
                    </div>
                    <span className="rounded-md px-2.5 py-1 text-[10px] font-bold text-white" style={{ backgroundColor: effectivePrimary }}>
                      {isAr ? "بوابة الإدارة" : "Live Portal"}
                    </span>
                  </div>
                  <div className="grid grid-cols-12 gap-2 p-3 text-xs">
                    <div className="col-span-5 space-y-1.5 border-e border-white/10 pe-2">
                      <div
                        className="rounded-lg px-2 py-1.5 text-[10px] font-bold text-white"
                        style={{ backgroundColor: `${effectivePrimary}55`, borderInlineStart: `3px solid ${effectivePrimary}` }}
                      >
                        {isAr ? "القيادة والحوكمة" : "Governance Hub"}
                      </div>
                      <div className="rounded-lg px-2 py-1 text-[10px] text-slate-400">
                        {isAr ? "الشؤون الأكاديمية" : "Academics"}
                      </div>
                      <div className="rounded-lg px-2 py-1 text-[10px] text-slate-400">
                        {isAr ? "المالية والرسوم" : "Finance & GL"}
                      </div>
                    </div>
                    <div className="col-span-7 flex flex-col items-center justify-center rounded-lg border border-white/10 bg-white/5 p-3 text-center">
                      <span className="text-[10px] text-slate-400">{isAr ? "مساحة العمل المعزولة" : "Isolated Workspace"}</span>
                      <span className="mt-1 text-xs font-bold text-white">{displayName}</span>
                      <span
                        className="mt-2 rounded-md px-2.5 py-1 text-[10px] font-bold text-white"
                        style={{ backgroundColor: effectivePrimary }}
                      >
                        {isAr ? "إجراء فوري" : "Primary CTA"}
                      </span>
                    </div>
                  </div>
                </div>
              )}

              {/* Preview 2: Official Documents / WeasyPrint Letterhead */}
              {previewTab === "documents" && (
                <div className="rounded-xl border border-slate-200 bg-white p-4 text-slate-900 shadow-md">
                  <div className="flex items-center justify-between border-b-2 pb-3" style={{ borderColor: effectivePrimary }}>
                    <div>
                      <div className="text-sm font-black" style={{ color: effectivePrimary }}>
                        {displayName}
                      </div>
                      <div className="font-mono text-[10px] text-slate-500">
                        {profileForm.license_ministry_no || "LIC-2026-EDU"} • {branding.slug}.edu-ye.online
                      </div>
                    </div>
                    <div className="flex h-12 w-20 items-center justify-end overflow-hidden">
                      <img
                        src={effectiveLogo}
                        alt="Letterhead Logo"
                        style={{ transform: `scale(${effectiveScale / 100})` }}
                        className="max-h-full max-w-full object-contain"
                      />
                    </div>
                  </div>
                  <div className="mt-3 space-y-1.5 text-[11px] text-slate-600">
                    <div className="flex justify-between">
                      <span className="font-bold">{isAr ? "إيصال رسوم / شهادة رسمية" : "Official Receipt / Transcript"}</span>
                      <span className="font-mono">PDF-2026-0042</span>
                    </div>
                    <div className="h-2 w-4/5 rounded bg-slate-100" />
                    <div className="h-2 w-3/5 rounded bg-slate-100" />
                  </div>
                  <div className="mt-4 flex items-end justify-between border-t border-slate-100 pt-2 text-[10px] text-slate-400">
                    <span>QR SHA-256 Verified</span>
                    {branding.official_stamp_url && (
                      <img src={branding.official_stamp_url} alt="Stamp" className="h-10 w-10 object-contain opacity-90" />
                    )}
                  </div>
                </div>
              )}

              {/* Preview 3: Full Emblem */}
              {previewTab === "emblem" && (
                <div className="flex flex-col items-center gap-3 rounded-xl border border-slate-800 bg-slate-950 p-6 text-center">
                  <div className="flex h-32 w-44 items-center justify-center overflow-hidden rounded-2xl border border-white/10 bg-white/5 p-4">
                    <img
                      src={effectiveLogo}
                      alt="Full Emblem"
                      style={{ transform: `scale(${effectiveScale / 100})` }}
                      className="max-h-24 max-w-full object-contain drop-shadow-xl"
                    />
                  </div>
                  <div className="text-sm font-extrabold text-white">{displayName}</div>
                  <div className="flex items-center gap-2 font-mono text-[10px] text-slate-400">
                    <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ backgroundColor: effectivePrimary }} />
                    <span>{effectivePrimary.toUpperCase()}</span>
                    <span>•</span>
                    <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ backgroundColor: effectiveSidebar }} />
                    <span>{effectiveSidebar.toUpperCase()}</span>
                    <span>•</span>
                    <span>{effectiveScale}%</span>
                  </div>
                </div>
              )}

              {/* Preview 4: Public Landing Card */}
              {previewTab === "landing" && (
                <div className="overflow-hidden rounded-xl border border-slate-200 bg-white text-slate-900 shadow-md dark:border-slate-800 dark:bg-slate-950 dark:text-white">
                  <div className="flex items-center justify-between border-b border-slate-200 px-3.5 py-2.5 dark:border-slate-800">
                    <div className="flex items-center gap-2">
                      <img src={effectiveLogo} alt="Landing" className="h-7 w-7 object-contain" />
                      <span className="truncate text-xs font-bold">{displayName}</span>
                    </div>
                    <span className="rounded-full px-2.5 py-0.5 text-[10px] font-bold text-white" style={{ backgroundColor: effectivePrimary }}>
                      {isAr ? "تسجيل الدخول" : "Sign In"}
                    </span>
                  </div>
                  <div
                    className="p-5"
                    style={{
                      background: `radial-gradient(85% 85% at 0% 0%, ${effectivePrimary}28, transparent 70%)`,
                    }}
                  >
                    <div className="text-sm font-black leading-snug">
                      {isAr ? `البوابة الرقمية الرسمية — ${displayName}` : `Official Digital Campus — ${displayName}`}
                    </div>
                    <p className="mt-1.5 text-[11px] text-slate-600 dark:text-slate-400">
                      {isAr
                        ? "التقديم الإلكتروني، بوابة الطلاب وأولياء الأمور، والتعلم الإلكتروني المباشر."
                        : "Online admissions, student & guardian portals, LMS, and verified digital transcripts."}
                    </p>
                    <span
                      className="mt-3 inline-block rounded-lg px-3 py-1.5 text-[10px] font-bold text-white"
                      style={{ backgroundColor: effectivePrimary }}
                    >
                      {isAr ? "قدّم طلب التحاق الآن" : "Apply Online Now"}
                    </span>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 6: Database & Migration Telemetry */}
      {activeTab === "database" && (
        <div className="space-y-4 rounded-2xl border border-slate-200/80 bg-white/85 p-5 dark:border-white/10 dark:bg-slate-900/75">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
                {isAr ? "حالة قاعدة البيانات المعزولة وترحيلات Alembic" : "Isolated PostgreSQL Database & Migration Telemetry"}
              </h2>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                {isAr
                  ? "فحص حي لقاعدة بيانات منشأتك المستقلة عبر PgBouncer وإصدار المخطط والنسخ الاحتياطي المشفر."
                  : "Live telemetry for your dedicated tenant PostgreSQL database, Alembic head, and encrypted backups."}
              </p>
            </div>
            <button
              type="button"
              disabled={dbLoading}
              onClick={loadDbStatus}
              className="rounded-xl border border-indigo-500/40 bg-indigo-500/15 px-4 py-2 text-xs font-bold text-indigo-700 hover:bg-indigo-500/25 dark:text-indigo-200"
            >
              {dbLoading ? (isAr ? "جاري الفحص..." : "Probing...") : isAr ? "🔄 تحديث الفحص الحي" : "🔄 Refresh Live Probe"}
            </button>
          </div>

          {dbStatus && (
            <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/70">
                <div className="text-[11px] font-semibold text-slate-500">{isAr ? "قاعدة البيانات المعزولة" : "Isolated Database"}</div>
                <div dir="ltr" className="mt-1 font-mono text-sm font-extrabold text-indigo-600 dark:text-indigo-400">
                  {dbStatus.isolated_database_name}
                </div>
                <div className="mt-1 text-[10px] text-slate-500">
                  {dbStatus.db_provisioning_mode} • SSL: {dbStatus.db_ssl_mode}
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/70">
                <div className="text-[11px] font-semibold text-slate-500">{isAr ? "رأس المخطط (Alembic Head)" : "Schema Revision"}</div>
                <div dir="ltr" className="mt-1 truncate font-mono text-xs font-extrabold text-emerald-600 dark:text-emerald-400" title={dbStatus.schema_revision}>
                  {dbStatus.schema_revision}
                </div>
                <div className="mt-1 text-[10px] font-bold text-emerald-600 dark:text-emerald-400">
                  {dbStatus.is_up_to_date
                    ? isAr
                      ? "✅ محدّث بالكامل"
                      : "✅ Up to Date"
                    : isAr
                      ? "⚠️ يتوفر تحديث"
                      : "⚠️ Update Pending"}
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/70">
                <div className="text-[11px] font-semibold text-slate-500">{isAr ? "الجداول وزمن الاستجابة" : "Tables & Live Latency"}</div>
                <div className="mt-1 font-mono text-sm font-extrabold text-slate-900 dark:text-white">
                  {dbStatus.table_count} tables • {dbStatus.latency_ms} ms
                </div>
                <div className="mt-1 text-[10px] text-slate-500">
                  {dbStatus.db_size_mb} MB • PgBouncer cache={dbStatus.pgbouncer_statement_cache_size}
                </div>
              </div>

              <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-4">
                <div className="text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">
                  {isAr ? "النسخ الاحتياطي المشفّر" : "Encrypted Backup Shield"}
                </div>
                <div className="mt-1 text-sm font-extrabold text-emerald-800 dark:text-emerald-200">
                  🔒 {dbStatus.backup_badge.encryption}
                </div>
                <div className="mt-1 text-[10px] text-emerald-700/80 dark:text-emerald-300/80">
                  {dbStatus.backup_badge.storage_provider} • {dbStatus.backup_badge.retention_days}d retention
                </div>
              </div>
            </div>
          )}

          {/* Licensed Campus Edge Local Server Kit Provisioning (Phase P9.1) */}
          {dbStatus?.edge_kit_entitlement && (
            <div
              className={`mt-4 rounded-2xl border p-5 ${
                dbStatus.edge_kit_entitlement.entitled
                  ? "border-indigo-300/80 bg-indigo-50/60 dark:border-indigo-500/35 dark:bg-indigo-950/30"
                  : "border-amber-300/70 bg-amber-50/50 dark:border-amber-500/30 dark:bg-amber-950/20"
              }`}
            >
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="max-w-2xl space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-extrabold text-slate-900 dark:text-white">
                      {dbStatus.edge_kit_entitlement.entitled
                        ? isAr
                          ? "📦 حزمة خادم الحرم المحلي المرخّصة (Campus Edge Kit)"
                          : "📦 Licensed Campus Edge Local Server Kit"
                        : isAr
                          ? "🔒 خادم الحرم المحلي (يتطلب باقة Enterprise مفعّلة)"
                          : "🔒 Campus Edge Local Server (Enterprise Subscription Required)"}
                    </h3>
                    <span className="rounded-full bg-white px-2.5 py-0.5 font-mono text-[10px] font-bold text-indigo-700 ring-1 ring-indigo-200 dark:bg-slate-900 dark:text-indigo-300 dark:ring-indigo-500/30">
                      {dbStatus.edge_kit_entitlement.plan_code} · {dbStatus.edge_kit_entitlement.subscription_status}
                    </span>
                  </div>
                  <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                    {dbStatus.edge_kit_entitlement.entitled
                      ? isAr
                        ? "حزمة تشغيل محلي داخل شبكة المنشأة (LAN) موسوماً ببيانات منشأتك ومزوّداً برخصة رقمية موقّعة لمدة 14 يوماً تتجدد تلقائياً مع استمرار اشتراكك السحابي."
                        : "Per-institution watermarked LAN continuity kit containing a cryptographically signed 14-day Offline License Lease that auto-renews while your cloud subscription remains active."
                      : isAr
                        ? dbStatus.edge_kit_entitlement.message_ar ||
                          "رخصة خادم الحرم المحلي مقفلة على هذه الباقة. يرجى الترقية إلى باقة Enterprise."
                        : dbStatus.edge_kit_entitlement.message_en ||
                          "Campus Edge Kit is locked on your current plan. Upgrade to Enterprise in /billing."}
                  </p>
                  {dbStatus.edge_kit_entitlement.latest_issuance && (
                    <div className="pt-1 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                      {isAr ? "آخر إصدار مرخّص:" : "Latest licensed lease:"}{" "}
                      <span>JTI {dbStatus.edge_kit_entitlement.latest_issuance.kit_jti.slice(0, 12)}…</span>
                      {" · "}
                      <span>
                        {isAr ? "ينتهي" : "Expires"}{" "}
                        {dbStatus.edge_kit_entitlement.latest_issuance.expires_at.slice(0, 10)}
                      </span>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {dbStatus.edge_kit_entitlement.entitled &&
                  dbStatus.edge_kit_entitlement.can_provision_role ? (
                    <button
                      type="button"
                      disabled={provisioningEdgeKit}
                      onClick={() => void handleProvisionEdgeKit()}
                      className="rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-bold text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
                    >
                      {provisioningEdgeKit
                        ? isAr
                          ? "جاري توقيع وتجهيز الحزمة..."
                          : "Signing & Packaging Kit..."
                        : isAr
                          ? "📦 تحميل حزمة خادم الحرم المحلي المرخصة (Campus Edge Kit)"
                          : "📦 Download Licensed Campus Edge Kit"}
                    </button>
                  ) : !dbStatus.edge_kit_entitlement.entitled ? (
                    <a
                      href="/billing"
                      className="rounded-xl bg-amber-600 px-4 py-2.5 text-xs font-bold text-white shadow-sm transition hover:bg-amber-700"
                    >
                      🚀 {isAr ? "الترقية إلى باقة Enterprise" : "Upgrade to Enterprise"}
                    </a>
                  ) : (
                    <span className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-[11px] font-semibold text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
                      {isAr
                        ? "التحميل مقتصر على مدير المنشأة (SCHOOL_ADMIN)"
                        : "Download restricted to SCHOOL_ADMIN"}
                    </span>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 7: Webhooks (Unified with Phase P7 HMAC-SHA256) */}
      {activeTab === "webhooks" && <CommsWebhooksPanel />}

      {/* TAB 8: Scoped API Keys */}
      {activeTab === "api_keys" && (
        <div className="space-y-5 rounded-2xl border border-slate-200/80 bg-white/85 p-5 dark:border-white/10 dark:bg-slate-900/75">
          <div>
            <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
              {isAr ? "مفاتيح واجهة البرمجة المخصصة (Scoped Tenant API Keys)" : "Scoped Tenant API Keys (SHA-256)"}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              {isAr
                ? "تُحفظ المفاتيح مشفرة ببصمة SHA-256 داخل قاعدة بيانات منشأتك المعزولة فقط، ويُعرض المفتاح الكامل مرة واحدة عند الإنشاء."
                : "Keys are stored exclusively as SHA-256 digests in your isolated tenant database; the plaintext secret is shown only once."}
            </p>
          </div>

          <form onSubmit={handleCreateApiKey} className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs font-bold">{isAr ? "اسم المفتاح / النظام المتكامل" : "Key Label / Integration Name"}</label>
                <input
                  type="text"
                  required
                  value={newKeyName}
                  onChange={(e) => setNewKeyName(e.target.value)}
                  placeholder={isAr ? "مثال: تكامل أجهزة البصمة أو البوابة المالية" : "e.g. Biometric Gate Sync or ERP BI Connector"}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-bold">{isAr ? "الصلاحية (بالأيام)" : "Expires In (Days)"}</label>
                <input
                  type="number"
                  min={1}
                  max={3650}
                  value={newKeyExpiryDays}
                  onChange={(e) => setNewKeyExpiryDays(Number(e.target.value))}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 font-mono text-xs dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                />
              </div>
            </div>

            <div>
              <div className="mb-1.5 text-xs font-bold">{isAr ? "نطاقات الصلاحيات (Scopes)" : "Allowed Scopes"}</div>
              <div className="flex flex-wrap gap-2">
                {availableScopes.map((sc) => {
                  const checked = newKeyScopes.includes(sc.code);
                  return (
                    <label
                      key={sc.code}
                      className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-semibold ${
                        checked
                          ? "border-indigo-500 bg-indigo-500/15 text-indigo-700 dark:text-indigo-200"
                          : "border-slate-300 bg-white text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setNewKeyScopes((prev) =>
                            prev.includes(sc.code)
                              ? prev.filter((x) => x !== sc.code)
                              : [...prev, sc.code],
                          )
                        }
                      />
                      <span dir="ltr" className="font-mono">{sc.code}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={creatingKey || newKeyScopes.length === 0}
                className="rounded-xl px-5 py-2 text-xs font-bold text-white disabled:opacity-50"
                style={{ backgroundColor: effectivePrimary }}
              >
                {creatingKey ? (isAr ? "جاري التوليد..." : "Generating...") : isAr ? "🔑 توليد مفتاح eduerp_live" : "🔑 Generate eduerp_live Key"}
              </button>
            </div>
          </form>

          {/* API Keys Table */}
          <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
            <table className="w-full text-start text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-[11px] uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-950">
                <tr>
                  <th className="px-4 py-2.5 text-start">{isAr ? "الاسم" : "Name"}</th>
                  <th className="px-4 py-2.5 text-start">{isAr ? "بادئة المفتاح" : "Prefix"}</th>
                  <th className="px-4 py-2.5 text-start">{isAr ? "النطاقات" : "Scopes"}</th>
                  <th className="px-4 py-2.5 text-start">{isAr ? "الحالة" : "Status"}</th>
                  <th className="px-4 py-2.5 text-end">{isAr ? "إجراء" : "Action"}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {apiKeys.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                      {isAr ? "لا توجد مفاتيح API صادرة حتى الآن." : "No tenant API keys issued yet."}
                    </td>
                  </tr>
                ) : (
                  apiKeys.map((k) => (
                    <tr key={k.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="px-4 py-3 font-bold text-slate-900 dark:text-white">{k.name}</td>
                      <td className="px-4 py-3">
                        <bdi className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] dark:bg-slate-800">
                          {k.key_prefix}••••••••
                        </bdi>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1">
                          {(k.scopes || []).map((s) => (
                            <span key={s} dir="ltr" className="rounded bg-indigo-500/10 px-1.5 py-0.5 font-mono text-[10px] text-indigo-700 dark:text-indigo-300">
                              {s}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        {k.is_active ? (
                          <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-bold text-emerald-700 dark:text-emerald-300">
                            {isAr ? "نشط" : "Active"}
                          </span>
                        ) : (
                          <span className="rounded-full bg-rose-500/15 px-2 py-0.5 text-[10px] font-bold text-rose-700 dark:text-rose-300">
                            {isAr ? "ملغى" : "Revoked"}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-end">
                        {k.is_active && (
                          <button
                            type="button"
                            onClick={() => handleRevokeApiKey(k.id, k.name)}
                            className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-[11px] font-bold text-rose-600 hover:bg-rose-500/20 dark:text-rose-300"
                          >
                            {isAr ? "إلغاء فوري" : "Revoke"}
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

      {/* One-Time API Key Secret Modal */}
      <CrudModal
        open={Boolean(revealedSecret)}
        isAr={isAr}
        onClose={() => setRevealedSecret(null)}
        title={
          isAr
            ? "احفظ مفتاح API الآن — يُعرض مرة واحدة فقط"
            : "Copy Your API Key Now — Displayed Once Only"
        }
        maxWidthClass="max-w-lg"
      >
        {revealedSecret && (
          <div className="space-y-4 text-xs">
            <div className="rounded-xl border border-amber-400/50 bg-amber-50 p-3 font-semibold text-amber-900 dark:border-amber-500/30 dark:bg-amber-950/50 dark:text-amber-200">
              ⚠️{" "}
              {isAr
                ? `تم تخزين المفتاح "${revealedSecret.name}" ببصمة SHA-256 فقط. لن تتمكن من رؤيته مرة أخرى بعد إغلاق هذه النافذة.`
                : `Key "${revealedSecret.name}" is stored solely as a SHA-256 hash. You will not be able to view this secret again after closing.`}
            </div>
            <div className="flex items-center justify-between gap-2 rounded-xl border border-slate-700 bg-slate-950 p-3">
              <bdi className="break-all font-mono text-xs font-bold text-emerald-400">
                {revealedSecret.secret}
              </bdi>
              <button
                type="button"
                onClick={() => copyText("revealed-secret", revealedSecret.secret)}
                className="shrink-0 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-500"
              >
                {copiedKey === "revealed-secret" ? "✓ Copied" : isAr ? "نسخ" : "Copy"}
              </button>
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setRevealedSecret(null)}
                className="rounded-xl bg-slate-900 px-4 py-2 font-bold text-white dark:bg-slate-800"
              >
                {isAr ? "تم النسخ والإغلاق" : "I Have Saved It"}
              </button>
            </div>
          </div>
        )}
      </CrudModal>
    </div>
  );
}
