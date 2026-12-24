import React from "react";
import type { Metadata } from "next";
import { headers } from "next/headers";

interface SchoolBranding {
  slug: string;
  brand_name_en: string;
  brand_name_ar: string;
  logo_light_url: string;
  logo_dark_url?: string;
  favicon_url: string;
  apple_touch_icon_url?: string;
  primary_color: string;
  secondary_color: string;
  accent_color: string;
  hide_platform_branding: boolean;
}

async function fetchTenantBranding(): Promise<SchoolBranding> {
  const hdrs = await headers();
  const host = hdrs.get("host") || "";
  const tenantSlug = hdrs.get("x-tenant-slug") || host.split(".")[0] || "default";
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
      return await res.json();
    }
  } catch {
    // Fallback to default platform branding if backend is unreachable during build
  }

  return {
    slug: tenantSlug,
    brand_name_en: "School ERP Portal",
    brand_name_ar: "البوابة التعليمية",
    logo_light_url: "/assets/default-school-logo.svg",
    favicon_url: "/assets/default-favicon.ico",
    primary_color: "#1E3A8A",
    secondary_color: "#0D9488",
    accent_color: "#D97706",
    hide_platform_branding: false,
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
  const locale = hdrs.get("x-locale") === "en" ? "en" : "ar";
  const dir = locale === "ar" ? "rtl" : "ltr";

  const themeVariables = {
    "--brand-primary": brand.primary_color,
    "--brand-secondary": brand.secondary_color,
    "--brand-accent": brand.accent_color,
  } as React.CSSProperties;

  return (
    <html lang={locale} dir={dir} style={themeVariables}>
      <body className="min-h-screen bg-slate-50 text-slate-900 antialiased">
        <header
          style={{ borderBottomColor: "var(--brand-primary)" }}
          className="flex items-center justify-between border-b-2 bg-white px-6 py-3 shadow-sm"
        >
          <div className="flex items-center gap-3">
            <img
              src={brand.logo_light_url}
              alt={locale === "ar" ? brand.brand_name_ar : brand.brand_name_en}
              className="h-10 w-auto object-contain"
            />
            <span
              style={{ color: "var(--brand-primary)" }}
              className="text-lg font-bold"
            >
              {locale === "ar" ? brand.brand_name_ar : brand.brand_name_en}
            </span>
          </div>
        </header>

        <main className="mx-auto max-w-7xl p-6">{children}</main>

        {!brand.hide_platform_branding && (
          <footer className="py-4 text-center text-xs text-slate-400">
            Powered by EduERP Cloud
          </footer>
        )}
      </body>
    </html>
  );
}
