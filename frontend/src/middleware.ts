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

function getCleanHost(request: NextRequest): string {
  const raw =
    request.headers.get("x-forwarded-host") ||
    request.headers.get("host") ||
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

interface DecodedJwtClaims {
  tenant_slug?: string;
  scope?: string;
  is_platform_admin?: boolean;
  roles?: string[];
  exp?: number;
}

function decodeJwtPayload(token: string | undefined): DecodedJwtClaims | null {
  if (!token) return null;
  const parts = token.split(".");
  if (parts.length !== 3) return null;
  try {
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    const json = atob(padded);
    const parsed = JSON.parse(json) as DecodedJwtClaims;
    if (typeof parsed.exp === "number" && parsed.exp * 1000 < Date.now()) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function middleware(request: NextRequest) {
  const baseDomain = getBaseDomain();
  const cleanHost = getCleanHost(request);
  const { pathname, search } = request.nextUrl;
  const isLocal = cleanHost === "localhost" || cleanHost === "127.0.0.1";
  const isApex = cleanHost === baseDomain || cleanHost === `www.${baseDomain}`;

  const accessCookie = request.cookies.get("erp_access_token")?.value;
  const claims = decodeJwtPayload(accessCookie);
  const isPlatformAdmin =
    claims?.is_platform_admin === true ||
    claims?.scope === "platform" ||
    (Array.isArray(claims?.roles) && claims.roles.includes("PLATFORM_SUPER_ADMIN"));

  // 1. Strict Root-Domain Isolation: school /dashboard and /portal MUST NEVER render on edu-ye.online
  if (isApex && (pathname === "/dashboard" || pathname.startsWith("/dashboard/") || pathname === "/portal" || pathname.startsWith("/portal/"))) {
    const claimSlug = typeof claims?.tenant_slug === "string" ? claims.tenant_slug.trim().toLowerCase() : "";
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
  const subSlug = extractSubdomainSlug(cleanHost, baseDomain);
  const isCustomTenantHost = !isApex && !isLocal && !subSlug;
  if (pathname === "/super-admin" || pathname.startsWith("/super-admin/")) {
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
  if (
    (subSlug || isCustomTenantHost) &&
    (pathname === "/dashboard" ||
      pathname.startsWith("/dashboard/") ||
      pathname === "/portal" ||
      pathname.startsWith("/portal/") ||
      pathname === "/profile" ||
      pathname.startsWith("/profile/"))
  ) {
    const claimSlug = typeof claims?.tenant_slug === "string" ? claims.tenant_slug.trim().toLowerCase() : "";
    if (!claims || (subSlug && claimSlug && claimSlug !== subSlug)) {
      const loginUrl = new URL("/login", externalOrigin);
      loginUrl.searchParams.set("next", pathname);
      return NextResponse.redirect(loginUrl, 307);
    }
  }

  // 4. Propagate resolved subdomain slug header downstream to App Router Server Components
  if (subSlug && !isLocal) {
    const requestHeaders = new Headers(request.headers);
    requestHeaders.set("x-tenant-slug", subSlug);
    return NextResponse.next({
      request: {
        headers: requestHeaders,
      },
    });
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    "/dashboard/:path*",
    "/portal/:path*",
    "/super-admin/:path*",
    "/login",
    "/profile/:path*",
  ],
};
