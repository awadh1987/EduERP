import React from "react";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import SuperAdminDashboard, {
  type SchoolTenantSummary,
} from "@/components/super-admin/SuperAdminDashboard";

export const dynamic = "force-dynamic";

async function fetchInitialTenants(accessToken: string): Promise<SchoolTenantSummary[] | null> {
  const apiInternalUrl =
    process.env.INTERNAL_API_URL ||
    process.env.INTERNAL_API_BASE_URL ||
    "http://127.0.0.1:8120";

  const res = await fetch(`${apiInternalUrl}/api/v1/super-admin/tenants`, {
    headers: {
      Authorization: `Bearer ${accessToken}`,
    },
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });
  if (res.status === 401 || res.status === 403) {
    return null;
  }
  if (!res.ok) {
    throw new Error(`Super-Admin backend returned HTTP ${res.status}`);
  }
  return (await res.json()) as SchoolTenantSummary[];
}

export default async function SuperAdminPage() {
  const cookieStore = await cookies();
  const accessToken = cookieStore.get("erp_access_token")?.value;
  if (!accessToken) {
    redirect("/login?next=/super-admin");
  }

  const initialSchools = await fetchInitialTenants(accessToken);
  if (initialSchools === null) {
    redirect("/login?next=/super-admin");
  }

  return <SuperAdminDashboard initialSchools={initialSchools} />;
}
