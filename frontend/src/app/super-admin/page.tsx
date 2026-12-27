import React from "react";
import SuperAdminDashboard, {
  type SchoolTenantSummary,
} from "@/components/super-admin/SuperAdminDashboard";

async function fetchInitialTenants(): Promise<SchoolTenantSummary[]> {
  const apiInternalUrl =
    process.env.INTERNAL_API_URL ||
    process.env.INTERNAL_API_BASE_URL ||
    "http://127.0.0.1:8120";
  const adminKey = process.env.PLATFORM_ADMIN_API_KEY || "";

  if (!adminKey) {
    return [];
  }

  try {
    const res = await fetch(`${apiInternalUrl}/control/v1/super-admin/tenants`, {
      headers: { "X-Platform-Admin-Key": adminKey },
      cache: "no-store",
    });
    if (res.ok) {
      return (await res.json()) as SchoolTenantSummary[];
    }
  } catch {
    // Fallback gracefully if backend is unavailable during build
  }
  return [];
}

export default async function SuperAdminPage() {
  const initialSchools = await fetchInitialTenants();
  return <SuperAdminDashboard initialSchools={initialSchools} />;
}
