import React, { Suspense } from "react";
import type { Metadata } from "next";
import { headers } from "next/headers";
import { fetchPlatformBranding, fetchTenantBranding } from "@/app/layout";
import LoginForm from "@/components/public/LoginForm";

export const dynamic = "force-dynamic";

function isRootHost(host: string): boolean {
  const clean = (host || "").split(",")[0].trim().toLowerCase().split(":")[0];
  const base = (process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online")
    .trim()
    .toLowerCase()
    .replace(/^\.+/, "");
  return clean === base || clean === `www.${base}` || clean === "localhost" || clean === "127.0.0.1";
}

export async function generateMetadata(): Promise<Metadata> {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || "";
  const explicitTenant = hdrs.get("x-tenant-slug");

  if (isRootHost(host) && !explicitTenant) {
    const plat = await fetchPlatformBranding();
    return {
      title: {
        absolute: `تسجيل الدخول | ${plat.brand_name_ar} — ${plat.brand_name_en}`,
      },
    };
  }

  const brand = await fetchTenantBranding();
  return {
    title: {
      absolute: `تسجيل الدخول | ${brand.brand_name_ar} — ${brand.brand_name_en}`,
    },
  };
}

export default async function LoginPage() {
  const hdrs = await headers();
  const host = hdrs.get("x-forwarded-host") || hdrs.get("host") || "";
  const explicitTenant = hdrs.get("x-tenant-slug");
  const isPlatformHost = isRootHost(host) && !explicitTenant;

  return (
    <Suspense fallback={<div className="min-h-screen bg-slate-50" />}>
      <LoginForm isPlatformHost={isPlatformHost} />
    </Suspense>
  );
}
