import { NextRequest, NextResponse } from "next/server";

const INTERNAL_API_URL =
  process.env.INTERNAL_API_URL ||
  process.env.INTERNAL_API_BASE_URL ||
  "http://127.0.0.1:8120";

const TENANT_SLUG_RE = /^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$/;
const ALLOWED_STATUSES = new Set(["ACTIVE", "SUSPENDED", "ARCHIVED"]);

function buildAuthHeaders(request: NextRequest): Record<string, string> | null {
  const cookieToken = request.cookies.get("erp_access_token")?.value;
  const authHdr = request.headers.get("authorization");
  const adminKey = request.headers.get("x-platform-admin-key");

  if (authHdr) {
    return { Authorization: authHdr };
  }
  if (cookieToken) {
    return { Authorization: `Bearer ${cookieToken}` };
  }
  if (adminKey) {
    return { "X-Platform-Admin-Key": adminKey };
  }
  return null;
}

export async function PATCH(
  request: NextRequest,
  context: { params: Promise<{ slug: string }> },
) {
  const headers = buildAuthHeaders(request);
  if (!headers) {
    return NextResponse.json(
      { detail: "Platform Super Admin authentication required." },
      { status: 401 },
    );
  }

  const { slug } = await context.params;
  const cleanSlug = (slug || "").trim().toLowerCase();
  if (!TENANT_SLUG_RE.test(cleanSlug)) {
    return NextResponse.json({ detail: "Invalid tenant slug." }, { status: 400 });
  }

  const newStatus = (request.nextUrl.searchParams.get("new_status") || "").trim().toUpperCase();
  if (!ALLOWED_STATUSES.has(newStatus)) {
    return NextResponse.json({ detail: "Invalid tenant status." }, { status: 400 });
  }

  try {
    const res = await fetch(
      `${INTERNAL_API_URL}/api/v1/super-admin/tenants/${encodeURIComponent(cleanSlug)}/status?new_status=${encodeURIComponent(newStatus)}`,
      {
        method: "PATCH",
        headers,
      },
    );
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err: unknown) {
    return NextResponse.json(
      { detail: err instanceof Error ? err.message : "Proxy error" },
      { status: 502 },
    );
  }
}
