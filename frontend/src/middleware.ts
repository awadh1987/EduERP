import { NextRequest, NextResponse } from "next/server";

const TENANT_SLUG_RE = /^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$/;
const RESERVED_SLUGS = new Set([
  "www",
  "api",
  "admin",
  "platform",
  "super-admin",
  "superadmin",
  "mail",
  "cdn",
  "static",
  "media",
]);

function getBaseDomain(): string {
  return (process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online")
    .trim()
    .toLowerCase()
    .replace(/^\.+/, "");
}

function getInternalApiUrl(): string {
  return (
    process.env.INTERNAL_API_URL ||
    process.env.INTERNAL_API_BASE_URL ||
    "http://127.0.0.1:8120"
  ).replace(/\/+$/, "");
}

function getCleanHost(request: NextRequest): string {
  const raw =
    request.headers.get("host") ||
    request.headers.get("x-forwarded-host") ||
    request.nextUrl.host ||
    "";
  return raw.split(",")[0].trim().toLowerCase().split(":")[0];
}

function isRootPlatformHost(cleanHost: string, baseDomain: string): boolean {
  return (
    cleanHost === baseDomain ||
    cleanHost === `www.${baseDomain}` ||
    cleanHost === "localhost" ||
    cleanHost === "127.0.0.1"
  );
}

function extractSubdomainSlug(cleanHost: string, baseDomain: string): string | null {
  if (!cleanHost || isRootPlatformHost(cleanHost, baseDomain)) {
    return null;
  }
  const suffix = `.${baseDomain}`;
  if (cleanHost.endsWith(suffix)) {
    const sub = cleanHost.slice(0, -suffix.length);
    if (sub && !sub.includes(".") && TENANT_SLUG_RE.test(sub) && !RESERVED_SLUGS.has(sub)) {
      return sub;
    }
  }
  return null;
}

interface VerifiedSession {
  tenant_id?: string;
  tenant_slug?: string;
  roles?: string[];
}

async function verifySessionWithBackend(
  request: NextRequest,
  opts: { subSlug: string | null; cleanHost: string; isApex: boolean; isLocal: boolean },
): Promise<VerifiedSession | null> {
  const accessCookie = request.cookies.get("erp_access_token")?.value;
  if (!accessCookie) {
    return null;
  }

  // SCH-HIGH-007: Verify cryptographic JWT signature, revocation, password-change invalidation,
  // and tenant binding against the authoritative FastAPI backend (fail-closed).
  const reqHeaders = new Headers();
  reqHeaders.set("Cookie", `erp_access_token=${accessCookie}`);
  if (opts.subSlug && !opts.isLocal) {
    reqHeaders.set("X-Tenant-Slug", opts.subSlug);
  } else if (!opts.isApex && !opts.isLocal && opts.cleanHost) {
    reqHeaders.set("Host", opts.cleanHost);
  }

  try {
    const res = await fetch(`${getInternalApiUrl()}/api/v1/auth/me`, {
      method: "GET",
      headers: reqHeaders,
      cache: "no-store",
      signal: AbortSignal.timeout(3000),
    });
    if (!res.ok) {
      return null;
    }
    const data = (await res.json()) as VerifiedSession;
    return data && typeof data === "object" ? data : null;
  } catch {
    return null;
  }
}

function buildSanitizedNext(request: NextRequest, subSlug: string | null, isLocal: boolean): NextResponse {
  // SCH-HIGH-008: Always strip client-supplied x-tenant-slug before optionally setting verified subdomain slug.
  const requestHeaders = new Headers(request.headers);
  requestHeaders.delete("x-tenant-slug");
  if (subSlug && !isLocal) {
    requestHeaders.set("x-tenant-slug", subSlug);
  }
  return NextResponse.next({
    request: {
      headers: requestHeaders,
    },
  });
}

export async function middleware(request: NextRequest) {
  const baseDomain = getBaseDomain();
  const cleanHost = getCleanHost(request);
  const { pathname, search } = request.nextUrl;
  const isLocal = cleanHost === "localhost" || cleanHost === "127.0.0.1";
  const isApex = cleanHost === baseDomain || cleanHost === `www.${baseDomain}`;
  const subSlug = extractSubdomainSlug(cleanHost, baseDomain);
  const isCustomTenantHost = !isApex && !isLocal && !subSlug;

  const isApexTenantRoute =
    isApex &&
    (pathname === "/dashboard" ||
      pathname.startsWith("/dashboard/") ||
      pathname === "/portal" ||
      pathname.startsWith("/portal/"));
  const isSuperAdminRoute = pathname === "/super-admin" || pathname.startsWith("/super-admin/");
  const isTenantProtectedRoute =
    (subSlug !== null || isCustomTenantHost) &&
    (pathname === "/dashboard" ||
      pathname.startsWith("/dashboard/") ||
      pathname === "/portal" ||
      pathname.startsWith("/portal/") ||
      pathname === "/profile" ||
      pathname.startsWith("/profile/"));

  // Only invoke backend session verification on protected routes
  let session: VerifiedSession | null = null;
  if (isApexTenantRoute || isSuperAdminRoute || isTenantProtectedRoute) {
    session = await verifySessionWithBackend(request, { subSlug, cleanHost, isApex, isLocal });
  }

  const isPlatformAdmin =
    session?.tenant_id === "platform" &&
    Array.isArray(session?.roles) &&
    session.roles.includes("PLATFORM_SUPER_ADMIN");

  // 1. Strict Root-Domain Isolation: school /dashboard and /portal MUST NEVER render on edu-ye.online
  if (isApexTenantRoute) {
    const claimSlug =
      typeof session?.tenant_slug === "string" ? session.tenant_slug.trim().toLowerCase() : "";
    if (claimSlug && TENANT_SLUG_RE.test(claimSlug) && !RESERVED_SLUGS.has(claimSlug)) {
      return NextResponse.redirect(
        new URL(`https://${claimSlug}.${baseDomain}${pathname}${search}`),
        307,
      );
    }

    if (isPlatformAdmin) {
      return NextResponse.redirect(new URL(`https://${baseDomain}/super-admin`), 307);
    }

    return NextResponse.redirect(new URL(`https://${baseDomain}/login`), 307);
  }

  const externalOrigin = isLocal ? request.nextUrl.origin : `https://${cleanHost}`;

  // 2. Protect /super-admin on root host and redirect away on tenant subdomains / custom domains
  if (isSuperAdminRoute) {
    if (subSlug || isCustomTenantHost) {
      return NextResponse.redirect(new URL(`https://${baseDomain}${pathname}${search}`), 307);
    }
    if (!isPlatformAdmin) {
      const loginUrl = new URL("/login", externalOrigin);
      loginUrl.searchParams.set("next", pathname);
      return NextResponse.redirect(loginUrl, 307);
    }
  }

  // 3. Protect tenant /dashboard, /portal, and /profile routes on subdomains & verified custom domains
  if (isTenantProtectedRoute) {
    if (!session || session.tenant_id === "platform") {
      const loginUrl = new URL("/login", externalOrigin);
      loginUrl.searchParams.set("next", pathname);
      return NextResponse.redirect(loginUrl, 307);
    }
    const claimSlug =
      typeof session.tenant_slug === "string" ? session.tenant_slug.trim().toLowerCase() : "";
    if (subSlug && claimSlug && claimSlug !== subSlug) {
      const loginUrl = new URL("/login", externalOrigin);
      loginUrl.searchParams.set("next", pathname);
      return NextResponse.redirect(loginUrl, 307);
    }
  }

  // 4. Strip/sanitize x-tenant-slug downstream to ALL App Router Server Components
  return buildSanitizedNext(request, subSlug, isLocal);
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon\\.ico|media/).*)"],
};
