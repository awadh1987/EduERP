import React from "react";
import { headers } from "next/headers";
import { fetchTenantBranding, resolveTenantBootstrapStatus } from "./layout";
import { DEFAULT_LANDING_PAGE, type SchoolLandingData } from "@/lib/api";
import PlatformLandingPage from "@/components/public/PlatformLandingPage";
import SchoolLandingPage from "@/components/public/SchoolLandingPage";
import YemeniUniversityPublicPortal from "@/components/public/YemeniUniversityPublicPortal";
import UnregisteredSubdomainScreen from "@/components/public/UnregisteredSubdomainScreen";
import {
  buildDefaultNextPlatformDeck,
  buildDefaultNextTenantDeck,
  type NextLandingMotionConfig,
} from "@/lib/phaseE91LandingMotionApi";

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

async function fetchPlatformMotion(): Promise<{
  platform_name_en?: string;
  platform_name_ar?: string;
  logo_light_url?: string | null;
  landing_motion_config: NextLandingMotionConfig;
}> {
  const apiInternalUrl = resolveInternalApiUrl();
  try {
    const res = await fetch(`${apiInternalUrl}/api/v1/platform/landing-motion`, {
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) {
      const data = await res.json();
      if (data?.landing_motion_config?.slides?.length) {
        return data;
      }
    }
  } catch {
    // Offline fallback
  }
  return {
    platform_name_en: "EduCloud ERP",
    platform_name_ar: "سحابة التعليم المؤسسي",
    logo_light_url: "/media/platform/branding/logo-light.svg",
    landing_motion_config: buildDefaultNextPlatformDeck(),
  };
}

async function fetchSchoolLandingPage(): Promise<SchoolLandingData> {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || "";
  const tenantSlug = resolveTenantSlugFromHost(host, hdrs.get("x-tenant-slug"));
  const apiInternalUrl = resolveInternalApiUrl();

  try {
    const reqHeaders: Record<string, string> = {
      Host: host,
      "X-Forwarded-Host": host,
    };
    if (tenantSlug) {
      reqHeaders["X-Tenant-Slug"] = tenantSlug;
    }
    const res = await fetch(`${apiInternalUrl}/api/v1/cms/landing-page`, {
      headers: reqHeaders,
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) {
      return (await res.json()) as SchoolLandingData;
    }
  } catch {
    // Fallback to default landing page content when backend is offline
  }
  return DEFAULT_LANDING_PAGE;
}

async function fetchTenantLandingMotion(
  tenantSlug: string,
  schoolNameEn: string,
  schoolNameAr: string,
): Promise<NextLandingMotionConfig> {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || "";
  const resolvedSlug = resolveTenantSlugFromHost(host, hdrs.get("x-tenant-slug")) || tenantSlug;
  const apiInternalUrl = resolveInternalApiUrl();

  try {
    const reqHeaders: Record<string, string> = {
      Host: host,
      "X-Forwarded-Host": host,
    };
    if (resolvedSlug) {
      reqHeaders["X-Tenant-Slug"] = resolvedSlug;
    }
    const res = await fetch(`${apiInternalUrl}/api/v1/public/cms/landing-motion`, {
      headers: reqHeaders,
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) {
      const data = await res.json();
      if (data?.landing_motion_config?.slides?.length) {
        return data.landing_motion_config as NextLandingMotionConfig;
      }
    }
  } catch {
    // Offline fallback
  }
  return buildDefaultNextTenantDeck(resolvedSlug, schoolNameEn, schoolNameAr);
}

export default async function HomePage() {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || "";
  const explicitTenant = hdrs.get("x-tenant-slug");

  if (isRootPlatformHost(host) && !explicitTenant) {
    const platformData = await fetchPlatformMotion();
    return (
      <PlatformLandingPage
        platformNameEn={platformData.platform_name_en}
        platformNameAr={platformData.platform_name_ar}
        logoLightUrl={platformData.logo_light_url}
        motionConfig={platformData.landing_motion_config}
      />
    );
  }

  const tenantSlug = resolveTenantSlugFromHost(host, explicitTenant);
  const bootstrapStatus = await resolveTenantBootstrapStatus(host, tenantSlug);
  if (bootstrapStatus.status === "not_found") {
    return (
      <UnregisteredSubdomainScreen
        slug={tenantSlug || host.split(".")[0] || "institution"}
        baseDomain={getBaseDomain()}
      />
    );
  }

  const [brand, page] = await Promise.all([
    fetchTenantBranding(),
    fetchSchoolLandingPage(),
  ]);
  const motionConfig = await fetchTenantLandingMotion(
    brand.slug || "school",
    brand.brand_name_en,
    brand.brand_name_ar,
  );

  const resolvedInstType = String(
    bootstrapStatus.data?.institution_type || brand.institution_type || "",
  ).toUpperCase();
  if (resolvedInstType === "COLLEGE_UNIVERSITY" || resolvedInstType === "COLLEGE") {
    return (
      <YemeniUniversityPublicPortal
        brand={brand}
        page={page}
        motionConfig={motionConfig}
      />
    );
  }

  return <SchoolLandingPage brand={brand} page={page} motionConfig={motionConfig} />;
}
