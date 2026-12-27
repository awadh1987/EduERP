import React from "react";
import type { Metadata } from "next";
import { cookies, headers } from "next/headers";
import "./globals.css";
import { DEFAULT_BRANDING } from "@/lib/api";
import {
  LocaleProvider,
  type Locale,
  type SchoolBranding,
} from "@/lib/i18n";

const HEX_COLOR_RE = /^#[0-9A-Fa-f]{6}$/;

function sanitizeServerHexColor(color: string | undefined | null, fallback: string): string {
  if (!color) return fallback;
  return HEX_COLOR_RE.test(color.trim()) ? color.trim() : fallback;
}
import { NextThemeAndOverlayProvider } from "@/components/shared/PhaseE73ThemeAndPrimitives";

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
  if (explicitSlug && explicitSlug.trim()) {
    return explicitSlug.trim().toLowerCase();
  }
  const clean = (host || "").toLowerCase().split(":")[0];
  const base = getBaseDomain();
  if (!clean || isRootPlatformHost(clean)) {
    return null;
  }
  if (clean.endsWith(`.${base}`)) {
    const sub = clean.slice(0, -(base.length + 1));
    if (sub && !sub.includes(".")) {
      return sub;
    }
  }
  return null;
}

export async function fetchTenantBranding(): Promise<SchoolBranding> {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || "";
  const tenantSlug = resolveTenantSlugFromHost(host, hdrs.get("x-tenant-slug"));
  const apiInternalUrl = resolveInternalApiUrl();

  if (!tenantSlug && isRootPlatformHost(host)) {
    return DEFAULT_BRANDING;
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
    });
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

export async function generateMetadata(): Promise<Metadata> {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || "";
  const explicitTenant = hdrs.get("x-tenant-slug");
  if (isRootPlatformHost(host) && !explicitTenant) {
    return {
      title: {
        default: "سحابة التعليم المدرسي | School Education Cloud",
        template: "%s — School Education Cloud",
      },
      manifest: "/api/v1/platform/manifest.webmanifest",
      icons: {
        icon: "/media/platform/branding/favicon.svg",
        shortcut: "/media/platform/branding/favicon.svg",
        apple: "/media/platform/branding/logo-light.svg",
      },
    };
  }

  const brand = await fetchTenantBranding();
  const title = `${brand.brand_name_ar} | ${brand.brand_name_en}`;

  return {
    title: {
      default: title,
      template: `%s — ${brand.brand_name_en}`,
    },
    manifest: "/api/v1/branding/manifest.webmanifest",
    icons: {
      icon: brand.favicon_url,
      shortcut: brand.favicon_url,
      apple: brand.apple_touch_icon_url || brand.favicon_url,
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

  const themeVariables = {
    "--brand-primary": brand.primary_color,
    "--brand-secondary": brand.secondary_color,
    "--brand-accent": brand.accent_color,
  } as React.CSSProperties;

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
        <LocaleProvider initialLocale={locale} initialBrand={brand}>
          <NextThemeAndOverlayProvider>{children}</NextThemeAndOverlayProvider>
        </LocaleProvider>
      </body>
    </html>
  );
}
