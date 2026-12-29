import React from "react";
import type { Metadata } from "next";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { fetchTenantBranding } from "@/app/layout";
import SchoolAdminDashboard from "@/components/dashboard/SchoolAdminDashboard";
import { getInstitutionTerms } from "@/lib/institutionTerms";
import type { SchoolLandingData } from "@/lib/api";
import type { NextLandingMotionConfig } from "@/lib/phaseE91LandingMotionApi";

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

function isApexPlatformHost(host: string): boolean {
  const clean = (host || "").split(",")[0].trim().toLowerCase().split(":")[0];
  const base = getBaseDomain();
  return clean === base || clean === `www.${base}`;
}

function extractSlugFromHost(host: string, explicitSlug: string | null): string | null {
  const clean = (host || "").split(",")[0].trim().toLowerCase().split(":")[0];
  const base = getBaseDomain();
  const isLocalHost = clean === "localhost" || clean === "127.0.0.1";
  if (isApexPlatformHost(clean)) {
    return null;
  }
  if (clean.endsWith(`.${base}`)) {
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

export async function generateMetadata(): Promise<Metadata> {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || "";
  if (isApexPlatformHost(host)) {
    return {
      title: "سحابة التعليم المؤسسي | EduCloud ERP",
    };
  }
  const brand = await fetchTenantBranding();
  const termsAr = getInstitutionTerms(brand.institution_type, "ar");
  return {
    title: {
      absolute: `${brand.brand_name_ar} — ${termsAr.dashboardSubtitle} | ${brand.brand_name_en}`,
    },
  };
}

export default async function DashboardPage() {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || "";
  const explicitSlug = hdrs.get("x-tenant-slug");

  // Defense-in-depth: never render a school control panel on the root platform domain
  if (isApexPlatformHost(host)) {
    redirect(`https://${getBaseDomain()}/login`);
  }

  const resolvedSlug = extractSlugFromHost(host, explicitSlug);
  const apiInternalUrl = resolveInternalApiUrl();
  const reqHeaders: Record<string, string> = {
    Host: host,
    "X-Forwarded-Host": host,
  };
  if (resolvedSlug) {
    reqHeaders["X-Tenant-Slug"] = resolvedSlug;
  }

  const [brand, landingPage, landingMotion] = await Promise.all([
    fetchTenantBranding(),
    fetch(`${apiInternalUrl}/api/v1/cms/landing-page`, {
      headers: reqHeaders,
      cache: "no-store",
    })
      .then((res) => (res.ok ? (res.json() as Promise<SchoolLandingData>) : null))
      .catch(() => null),
    fetch(`${apiInternalUrl}/api/v1/public/cms/landing-motion`, {
      headers: reqHeaders,
      cache: "no-store",
    })
      .then(async (res) => {
        if (!res.ok) return null;
        const data = await res.json();
        return (data?.landing_motion_config as NextLandingMotionConfig) ?? null;
      })
      .catch(() => null),
  ]);

  const activeSlug = resolvedSlug || (brand.slug && brand.slug !== "alnoor-academy" ? brand.slug : "");

  return (
    <SchoolAdminDashboard
      tenantSlug={activeSlug || undefined}
      initialLandingPage={landingPage}
      initialLandingMotion={landingMotion}
    />
  );
}
