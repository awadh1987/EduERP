import React from "react";
import type { Metadata } from "next";
import { cookies, headers } from "next/headers";
import "./globals.css";
import { DEFAULT_BRANDING, PLATFORM_DEFAULT_BRANDING } from "@/lib/api";
import {
  LocaleProvider,
  type Locale,
  type SchoolBranding,
} from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";

const HEX_COLOR_RE = /^#[0-9A-Fa-f]{6}$/;

function sanitizeServerHexColor(color: string | undefined | null, fallback: string): string {
  if (!color) return fallback;
  return HEX_COLOR_RE.test(color.trim()) ? color.trim() : fallback;
}
import { NextThemeAndOverlayProvider } from "@/components/shared/PhaseE73ThemeAndPrimitives";
import { PwaRuntimeRegistrar } from "@/components/shared/PwaInstallDialog";

const ZERO_FOUC_THEME_SCRIPT = `(function(){try{var k="eduerp_theme";var alias={"obsidian-midnight":"obsidian-glass","classic-light":"crystal-light-glass","executive-slate":"aurora-slate-glass","warm-sand":"pearl-sand-glass"};var allowed={"obsidian-glass":1,"crystal-light-glass":1,"aurora-slate-glass":1,"pearl-sand-glass":1};var raw=localStorage.getItem(k);var mapped=alias[raw]||raw;var t=allowed[mapped]?mapped:"obsidian-glass";var el=document.documentElement;el.setAttribute("data-theme",t);if(t==="obsidian-glass"||t==="aurora-slate-glass"){el.classList.add("dark");}else{el.classList.remove("dark");}}catch(e){}})();`;

function resolveInternalApiUrl(): string {
  return (
    process.env.INTERNAL_API_URL ||
    process.env.INTERNAL_API_BASE_URL ||
    "http://127.0.0.1:8120"
  ).replace(/\/+$/, "");
}

function getBaseDomain(): string {
  return (process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online")
    .trim()
    .toLowerCase()
    .replace(/^\.+/, "");
}

function isRootPlatformHost(host: string): boolean {
  const clean = (host || "").toLowerCase().split(":")[0];
  const base = getBaseDomain();
  return clean === base || clean === `www.${base}` || clean === "localhost" || clean === "127.0.0.1";
}

function resolveTenantSlugFromHost(host: string, explicitSlug: string | null): string | null {
  const clean = (host || "").toLowerCase().split(":")[0];
  const base = getBaseDomain();
  const isLocalHost = clean === "localhost" || clean === "127.0.0.1";
  const isApex = clean === base || clean === `www.${base}`;
  // SCH-HIGH-008: Never allow x-tenant-slug header to spoof a tenant on apex platform hosts.
  if (isApex) {
    return null;
  }
  if (clean && clean.endsWith(`.${base}`)) {
    const sub = clean.slice(0, -(base.length + 1));
    if (sub && !sub.includes(".")) {
      return sub;
    }
  }
  if (isLocalHost && explicitSlug && explicitSlug.trim()) {
    return explicitSlug.trim().toLowerCase();
  }
  return null;
}

export async function fetchPlatformBranding(): Promise<SchoolBranding> {
  const apiInternalUrl = resolveInternalApiUrl();
  try {
    const res = await fetch(`${apiInternalUrl}/api/v1/platform/bootstrap`, {
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) {
      const payload = await res.json();
      const b = payload?.branding || {};
      return {
        ...PLATFORM_DEFAULT_BRANDING,
        slug: "platform",
        brand_name_en: b.platform_name_en || PLATFORM_DEFAULT_BRANDING.brand_name_en,
        brand_name_ar: b.platform_name_ar || PLATFORM_DEFAULT_BRANDING.brand_name_ar,
        logo_light_url: b.logo_light_url || PLATFORM_DEFAULT_BRANDING.logo_light_url,
        logo_dark_url: b.logo_dark_url || null,
        favicon_url: b.favicon_url || PLATFORM_DEFAULT_BRANDING.favicon_url,
        apple_touch_icon_url:
          b.apple_touch_icon_url || PLATFORM_DEFAULT_BRANDING.apple_touch_icon_url,
        primary_color: sanitizeServerHexColor(
          b.primary_color,
          PLATFORM_DEFAULT_BRANDING.primary_color,
        ),
        secondary_color: sanitizeServerHexColor(
          b.secondary_color,
          PLATFORM_DEFAULT_BRANDING.secondary_color,
        ),
        accent_color: sanitizeServerHexColor(
          b.accent_color,
          PLATFORM_DEFAULT_BRANDING.accent_color,
        ),
        hide_platform_branding: false,
      };
    }
  } catch {
    // Fallback to platform defaults
  }
  return PLATFORM_DEFAULT_BRANDING;
}

export async function resolveTenantBootstrapStatus(
  host: string,
  tenantSlug: string | null,
): Promise<{
  status: "root" | "active" | "not_found" | "suspended" | "error";
  slug: string | null;
  data?: Record<string, unknown>;
}> {
  if (!tenantSlug && isRootPlatformHost(host)) {
    return { status: "root", slug: null };
  }
  const apiInternalUrl = resolveInternalApiUrl();
  try {
    const reqHeaders: Record<string, string> = {
      Host: host,
      "X-Forwarded-Host": host,
    };
    if (tenantSlug) {
      reqHeaders["X-Tenant-Slug"] = tenantSlug;
    }
    const res = await fetch(`${apiInternalUrl}/api/v1/tenant/bootstrap`, {
      headers: reqHeaders,
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
    if (res.status === 404) {
      return { status: "not_found", slug: tenantSlug };
    }
    if (res.status === 403) {
      return { status: "suspended", slug: tenantSlug };
    }
    if (res.ok) {
      const data = (await res.json()) as Record<string, unknown>;
      return { status: "active", slug: (data.slug as string) || tenantSlug, data };
    }
  } catch {
    // Offline fallback
  }
  return { status: "error", slug: tenantSlug };
}

export async function fetchTenantBranding(): Promise<SchoolBranding> {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || "";
  const tenantSlug = resolveTenantSlugFromHost(host, hdrs.get("x-tenant-slug"));
  const apiInternalUrl = resolveInternalApiUrl();

  if (!tenantSlug && isRootPlatformHost(host)) {
    return fetchPlatformBranding();
  }

  try {
    const reqHeaders: Record<string, string> = {
      Host: host,
      "X-Forwarded-Host": host,
    };
    if (tenantSlug) {
      reqHeaders["X-Tenant-Slug"] = tenantSlug;
    }
    const res = await fetch(`${apiInternalUrl}/api/v1/branding/public`, {
      headers: reqHeaders,
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
    if (res.status === 404) {
      return fetchPlatformBranding();
    }
    if (res.ok) {
      const data = await res.json();
      return {
        ...DEFAULT_BRANDING,
        ...data,
        slug: data.slug || tenantSlug || DEFAULT_BRANDING.slug,
        primary_color: sanitizeServerHexColor(data.primary_color, DEFAULT_BRANDING.primary_color),
        secondary_color: sanitizeServerHexColor(data.secondary_color, DEFAULT_BRANDING.secondary_color),
        accent_color: sanitizeServerHexColor(data.accent_color, DEFAULT_BRANDING.accent_color),
      };
    }
  } catch {
    // Fallback to default school branding during static build or local preview
  }

  return {
    ...DEFAULT_BRANDING,
    slug: tenantSlug || DEFAULT_BRANDING.slug,
  };
}

function resolvePublicOrigin(host: string, protoHeader: string | null): string {
  const cleanHost = (host || "").split(",")[0].trim().toLowerCase() || getBaseDomain();
  const isLocal = cleanHost.startsWith("localhost") || cleanHost.startsWith("127.0.0.1");
  const cleanProto = (protoHeader || "").split(",")[0].trim().toLowerCase();
  const scheme = cleanProto === "http" && isLocal ? "http" : isLocal ? "http" : "https";
  return `${scheme}://${cleanHost}`;
}

function isRasterImageUrl(url: string | null | undefined): boolean {
  if (!url) return false;
  const cleaned = url.trim().toLowerCase().split("?")[0].split("#")[0];
  return (
    cleaned.endsWith(".jpg") ||
    cleaned.endsWith(".jpeg") ||
    cleaned.endsWith(".png") ||
    cleaned.endsWith(".webp")
  );
}

function resolveRasterMimeType(url: string): string {
  const cleaned = url.trim().toLowerCase().split("?")[0].split("#")[0];
  if (cleaned.endsWith(".png")) return "image/png";
  if (cleaned.endsWith(".webp")) return "image/webp";
  return "image/jpeg";
}

function toAbsoluteUrl(urlOrPath: string, origin: string): string {
  const trimmed = (urlOrPath || "").trim();
  if (trimmed.startsWith("https://") || trimmed.startsWith("http://")) {
    return trimmed;
  }
  const normalizedPath = trimmed.startsWith("/") ? trimmed : `/${trimmed}`;
  return `${origin.replace(/\/+$/, "")}${normalizedPath}`;
}

async function fetchTenantLandingMeta(
  host: string,
  tenantSlug: string | null,
): Promise<{
  hero_subtitle_ar?: string | null;
  hero_subtitle_en?: string | null;
  about_ar?: string | null;
  about_en?: string | null;
  first_slide_media_url?: string | null;
}> {
  const apiInternalUrl = resolveInternalApiUrl();
  const reqHeaders: Record<string, string> = {
    Host: host,
    "X-Forwarded-Host": host,
  };
  if (tenantSlug) {
    reqHeaders["X-Tenant-Slug"] = tenantSlug;
  }

  const [landingResult, motionResult] = await Promise.all([
    fetch(`${apiInternalUrl}/api/v1/cms/landing-page`, {
      headers: reqHeaders,
      cache: "no-store",
    })
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null),
    fetch(`${apiInternalUrl}/api/v1/public/cms/landing-motion`, {
      headers: reqHeaders,
      cache: "no-store",
    })
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null),
  ]);

  const slides = motionResult?.landing_motion_config?.slides;
  const firstSlideUrl =
    Array.isArray(slides) && slides.length > 0 ? slides[0]?.media_url ?? null : null;

  return {
    hero_subtitle_ar: landingResult?.hero_subtitle_ar ?? null,
    hero_subtitle_en: landingResult?.hero_subtitle_en ?? null,
    about_ar: landingResult?.about_ar ?? null,
    about_en: landingResult?.about_en ?? null,
    first_slide_media_url: firstSlideUrl,
  };
}

export async function generateMetadata(): Promise<Metadata> {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || getBaseDomain();
  const proto = hdrs.get("x-forwarded-proto");
  const origin = resolvePublicOrigin(host, proto);
  const metadataBase = new URL(origin);
  const explicitTenant = hdrs.get("x-tenant-slug");

  if (isRootPlatformHost(host) && !explicitTenant) {
    const platBrand = await fetchPlatformBranding();
    const title = `${platBrand.brand_name_ar} | ${platBrand.brand_name_en}`;
    const description =
      "منصة سحابية متعددة المنشآت التعليمية (المدارس، الجامعات، المعاهد، والمجموعات التعليمية) بقواعد بيانات PostgreSQL معزولة، تعليم إلكتروني متكامل، وفصول مباشرة — Multi-tenant Educational Institution ERP Cloud with isolated databases, LMS, and AI Copilot.";
    const ogImageUrl = toAbsoluteUrl("/media/platform/branding/og-image.jpg", origin);

    return {
      metadataBase,
      title: {
        default: title,
        template: "%s — EduCloud ERP",
      },
      description,
      alternates: {
        canonical: `${origin}/`,
      },
      manifest: "/manifest.webmanifest",
      icons: {
        icon: [
          { url: "/favicon.ico", sizes: "any" },
          { url: "/brand/favicon-32x32.png", type: "image/png", sizes: "32x32" },
          { url: "/brand/icon-192.png", type: "image/png", sizes: "192x192" },
        ],
        shortcut: "/favicon.ico",
        apple: [
          {
            url: "/brand/apple-touch-icon.png",
            sizes: "180x180",
            type: "image/png",
          },
        ],
      },
      openGraph: {
        type: "website",
        url: `${origin}/`,
        siteName: title,
        title,
        description,
        locale: "ar_YE",
        alternateLocale: ["en_US"],
        images: [
          {
            url: ogImageUrl,
            width: 1200,
            height: 630,
            alt: title,
            type: "image/jpeg",
          },
        ],
      },
      twitter: {
        card: "summary_large_image",
        title,
        description,
        images: [ogImageUrl],
      },
    };
  }

  const tenantSlug = resolveTenantSlugFromHost(host, explicitTenant);
  const bootstrapCheck = await resolveTenantBootstrapStatus(host, tenantSlug);
  if (bootstrapCheck.status === "not_found") {
    return {
      metadataBase,
      title: "المنشأة غير مسجلة | Institution Subdomain Not Found — EduCloud ERP",
      description:
        "النطاق الفرعي المطلوب غير مسجل بعد في منصة سحابة التعليم المؤسسي. سجّل منشأتك التعليمية الآن.",
      icons: {
        icon: [
          { url: "/favicon.ico", sizes: "any" },
          { url: "/brand/favicon-32x32.png", type: "image/png", sizes: "32x32" },
        ],
        shortcut: "/favicon.ico",
      },
      robots: { index: false, follow: false },
    };
  }

  const [brand, landingMeta] = await Promise.all([
    fetchTenantBranding(),
    fetchTenantLandingMeta(host, tenantSlug),
  ]);
  const title = `${brand.brand_name_ar} | ${brand.brand_name_en}`;
  const termsAr = getInstitutionTerms(brand.institution_type, "ar");
  const termsEn = getInstitutionTerms(brand.institution_type, "en");

  const arDesc = (landingMeta.hero_subtitle_ar || landingMeta.about_ar || "").trim();
  const enDesc = (landingMeta.hero_subtitle_en || landingMeta.about_en || "").trim();
  const description =
    arDesc && enDesc
      ? `${arDesc} — ${enDesc}`.slice(0, 260)
      : arDesc ||
      enDesc ||
      `${brand.brand_name_ar} — ${termsAr.portalTitle} | ${brand.brand_name_en} ${termsEn.portalTitle}`;

  const slug = brand.slug && brand.slug !== "alnoor-academy" ? brand.slug : tenantSlug;
  let ogImagePath = slug ? `/media/${slug}/branding/og-image.jpg` : "/assets/og-school-default.jpg";
  if (
    landingMeta.first_slide_media_url &&
    isRasterImageUrl(landingMeta.first_slide_media_url) &&
    !landingMeta.first_slide_media_url.endsWith("/campus-panorama.jpg")
  ) {
    // Use custom-uploaded raster slide when customized; default tenants use optimized 1200x630 og-image.jpg
    ogImagePath = landingMeta.first_slide_media_url;
  } else if (brand.login_banner_url && isRasterImageUrl(brand.login_banner_url)) {
    ogImagePath = brand.login_banner_url;
  }
  const ogImageUrl = toAbsoluteUrl(ogImagePath, origin);

  const hasCustomTenantFavicon = Boolean(
    brand.favicon_url &&
    !brand.favicon_url.endsWith("/default-favicon.svg") &&
    !brand.favicon_url.endsWith("/default-school-logo.svg") &&
    !brand.favicon_url.endsWith("/favicon.svg") &&
    brand.favicon_url !== "/favicon.ico",
  );
  const hasCustomTenantLogo = Boolean(
    brand.logo_light_url &&
    !brand.logo_light_url.endsWith("/default-school-logo.svg") &&
    !brand.logo_light_url.endsWith("/logo-light.svg") &&
    brand.logo_light_url !== "/brand/eduerp-logo.png" &&
    brand.logo_light_url !== "/brand/eduerp-logo-128.png",
  );
  const preferredTenantIcon = hasCustomTenantFavicon
    ? brand.favicon_url
    : hasCustomTenantLogo
      ? brand.logo_light_url
      : "/favicon.ico";
  const tenantIco = preferredTenantIcon;
  const tenantPng32 = hasCustomTenantFavicon || hasCustomTenantLogo ? preferredTenantIcon : "/brand/favicon-32x32.png";
  const tenantAppleIcon =
    brand.apple_touch_icon_url && isRasterImageUrl(brand.apple_touch_icon_url)
      ? brand.apple_touch_icon_url
      : hasCustomTenantLogo && isRasterImageUrl(brand.logo_light_url)
        ? brand.logo_light_url
        : "/brand/apple-touch-icon.png";

  const iconList: Array<{ url: string; sizes?: string; type?: string }> = [];
  if (preferredTenantIcon.toLowerCase().endsWith(".svg")) {
    iconList.push({ url: preferredTenantIcon, type: "image/svg+xml" });
  } else if (isRasterImageUrl(preferredTenantIcon)) {
    iconList.push({ url: preferredTenantIcon, type: resolveRasterMimeType(preferredTenantIcon) });
  } else {
    iconList.push({ url: tenantIco, sizes: "any" });
  }
  if (!hasCustomTenantFavicon && !hasCustomTenantLogo) {
    iconList.push({ url: tenantPng32, type: "image/png", sizes: "32x32" });
  }

  return {
    metadataBase,
    title: {
      default: title,
      template: `%s — ${brand.brand_name_en}`,
    },
    description,
    alternates: {
      canonical: `${origin}/`,
    },
    manifest: "/manifest.webmanifest",
    icons: {
      icon: iconList,
      shortcut: tenantIco,
      apple: [{ url: tenantAppleIcon, sizes: "180x180", type: "image/png" }],
    },
    openGraph: {
      type: "website",
      url: `${origin}/`,
      siteName: title,
      title,
      description,
      locale: "ar_YE",
      alternateLocale: ["en_US"],
      images: [
        {
          url: ogImageUrl,
          width: 1200,
          height: 630,
          alt: title,
          type: resolveRasterMimeType(ogImageUrl),
        },
      ],
    },
    twitter: {
      card: "summary_large_image",
      title,
      description,
      images: [ogImageUrl],
    },
  };
}

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const brand = await fetchTenantBranding();
  const hdrs = await headers();
  const cookieStore = await cookies();
  const cookieLocale = cookieStore.get("eduerp_locale")?.value;
  const headerLocale = hdrs.get("x-locale");
  const locale: Locale =
    cookieLocale === "en" || (!cookieLocale && headerLocale === "en") ? "en" : "ar";
  const dir = locale === "ar" ? "rtl" : "ltr";

  const logoScalePct = Number(brand.logo_scale_pct ?? 100);
  const clampedScale = Number.isFinite(logoScalePct)
    ? Math.min(150, Math.max(50, logoScalePct))
    : 100;
  const themeVariables: Record<string, string> = {
    "--brand-primary": brand.primary_color,
    "--brand-secondary": brand.secondary_color,
    "--brand-accent": brand.accent_color,
    "--logo-scale": String(clampedScale / 100),
  };
  if (brand.sidebar_bg_hex && HEX_COLOR_RE.test(brand.sidebar_bg_hex.trim())) {
    themeVariables["--sidebar-bg-tone"] = brand.sidebar_bg_hex.trim();
  }

  return (
    <html lang={locale} dir={dir} style={themeVariables} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: ZERO_FOUC_THEME_SCRIPT }} />
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800&family=JetBrains+Mono:wght@400;600&family=Plus+Jakarta+Sans:wght@400;600;700;800&display=swap"
          rel="stylesheet"
        />
      </head>
      <body className="min-h-screen bg-slate-50 text-slate-900 antialiased">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:start-4 focus:top-4 focus:z-[100] focus:rounded-lg focus:bg-indigo-600 focus:px-4 focus:py-2 focus:text-xs focus:font-bold focus:text-white focus:shadow-lg"
        >
          {locale === "ar" ? "تخطي إلى المحتوى الرئيسي" : "Skip to main content"}
        </a>
        <LocaleProvider initialLocale={locale} initialBrand={brand}>
          <PwaRuntimeRegistrar />
          <NextThemeAndOverlayProvider>
            <div id="main-content">{children}</div>
          </NextThemeAndOverlayProvider>
        </LocaleProvider>
      </body>
    </html>
  );
}
