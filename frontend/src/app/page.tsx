import React from "react";
import { headers } from "next/headers";
import { fetchTenantBranding } from "./layout";
import { DEFAULT_LANDING_PAGE, type SchoolLandingData } from "@/lib/api";
import PlatformLandingPage from "@/components/public/PlatformLandingPage";
import SchoolLandingPage from "@/components/public/SchoolLandingPage";
import {
  buildDefaultNextPlatformDeck,
  buildDefaultNextTenantDeck,
  type NextLandingMotionConfig,
} from "@/lib/phaseE91LandingMotionApi";

function isRootPlatformHost(host: string): boolean {
  const clean = (host || "").toLowerCase().split(":")[0];
  return clean === "edu-ye.online" || clean === "www.edu-ye.online";
}

async function fetchPlatformMotion(): Promise<{
  platform_name_en?: string;
  platform_name_ar?: string;
  logo_light_url?: string | null;
  landing_motion_config: NextLandingMotionConfig;
}> {
  const apiInternalUrl = process.env.INTERNAL_API_URL || "http://api:8000";
  try {
    const res = await fetch(`${apiInternalUrl}/api/v1/platform/landing-motion`, {
      next: { revalidate: 60 },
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
    platform_name_en: "School Education Cloud",
    platform_name_ar: "سحابة التعليم المدرسي",
    logo_light_url: "/media/platform/branding/logo-light.svg",
    landing_motion_config: buildDefaultNextPlatformDeck(),
  };
}

async function fetchSchoolLandingPage(): Promise<SchoolLandingData> {
  const hdrs = await headers();
  const host = hdrs.get("host") || "";
  const tenantSlug = hdrs.get("x-tenant-slug") || host.split(".")[0] || "future-academy-ye";
  const apiInternalUrl = process.env.INTERNAL_API_URL || "http://api:8000";

  try {
    const res = await fetch(`${apiInternalUrl}/api/v1/cms/landing-page`, {
      headers: { Host: host, "X-Tenant-Slug": tenantSlug },
      next: { revalidate: 60 },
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
  const host = hdrs.get("host") || "";
  const apiInternalUrl = process.env.INTERNAL_API_URL || "http://api:8000";

  try {
    const res = await fetch(`${apiInternalUrl}/api/v1/public/cms/landing-motion`, {
      headers: { Host: host, "X-Tenant-Slug": tenantSlug },
      next: { revalidate: 60 },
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
  return buildDefaultNextTenantDeck(tenantSlug, schoolNameEn, schoolNameAr);
}

export default async function HomePage() {
  const hdrs = await headers();
  const host = hdrs.get("host") || "";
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

  const [brand, page] = await Promise.all([
    fetchTenantBranding(),
    fetchSchoolLandingPage(),
  ]);
  const motionConfig = await fetchTenantLandingMotion(
    brand.slug || "future-academy-ye",
    brand.brand_name_en,
    brand.brand_name_ar,
  );

  return <SchoolLandingPage brand={brand} page={page} motionConfig={motionConfig} />;
}
