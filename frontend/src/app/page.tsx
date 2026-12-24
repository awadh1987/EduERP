import React from "react";
import { headers } from "next/headers";
import { fetchTenantBranding } from "./layout";
import { DEFAULT_LANDING_PAGE, type SchoolLandingData } from "@/lib/api";
import SchoolLandingPage from "@/components/public/SchoolLandingPage";

async function fetchSchoolLandingPage(): Promise<SchoolLandingData> {
  const hdrs = await headers();
  const host = hdrs.get("host") || "";
  const tenantSlug = hdrs.get("x-tenant-slug") || host.split(".")[0] || "alnoor-academy";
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

export default async function HomePage() {
  const [brand, page] = await Promise.all([
    fetchTenantBranding(),
    fetchSchoolLandingPage(),
  ]);

  return <SchoolLandingPage brand={brand} page={page} />;
}
