import React from "react";
import type { Metadata } from "next";
import { cookies, headers } from "next/headers";
import "./globals.css";
import { DEFAULT_BRANDING } from "@/lib/api";
import {
  LocaleProvider,
  sanitizeHexColor,
  type Locale,
  type SchoolBranding,
} from "@/lib/i18n";

export async function fetchTenantBranding(): Promise<SchoolBranding> {
  const hdrs = await headers();
  const host = hdrs.get("host") || "";
  const tenantSlug = hdrs.get("x-tenant-slug") || host.split(".")[0] || "alnoor-academy";
  const apiInternalUrl = process.env.INTERNAL_API_URL || "http://api:8000";

  try {
    const res = await fetch(`${apiInternalUrl}/api/v1/branding/public`, {
      headers: {
        Host: host,
        "X-Tenant-Slug": tenantSlug,
      },
      next: { revalidate: 60 },
    });
    if (res.ok) {
      const data = await res.json();
      return {
        ...DEFAULT_BRANDING,
        ...data,
        slug: tenantSlug,
        primary_color: sanitizeHexColor(data.primary_color, DEFAULT_BRANDING.primary_color),
        secondary_color: sanitizeHexColor(data.secondary_color, DEFAULT_BRANDING.secondary_color),
        accent_color: sanitizeHexColor(data.accent_color, DEFAULT_BRANDING.accent_color),
      };
    }
  } catch {
    // Fallback to default school branding during static build or local preview
  }

  return {
    ...DEFAULT_BRANDING,
    slug: tenantSlug,
  };
}

export async function generateMetadata(): Promise<Metadata> {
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
    <html lang={locale} dir={dir} style={themeVariables}>
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800&family=JetBrains+Mono:wght@400;600&family=Plus+Jakarta+Sans:wght@400;600;700;800&display=swap"
          rel="stylesheet"
        />
      </head>
      <body className="min-h-screen bg-slate-50 text-slate-900 antialiased">
        <LocaleProvider initialLocale={locale} initialBrand={brand}>
          {children}
        </LocaleProvider>
      </body>
    </html>
  );
}
