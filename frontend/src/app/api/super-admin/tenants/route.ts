import { NextRequest, NextResponse } from "next/server";

const INTERNAL_API_URL =
  process.env.INTERNAL_API_URL ||
  process.env.INTERNAL_API_BASE_URL ||
  "http://127.0.0.1:8120";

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

export async function GET(request: NextRequest) {
  const headers = buildAuthHeaders(request);
  if (!headers) {
    return NextResponse.json({ detail: "Platform Super Admin authentication required." }, { status: 401 });
  }
  try {
    const res = await fetch(`${INTERNAL_API_URL}/api/v1/super-admin/tenants`, {
      headers,
      cache: "no-store",
    });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err: unknown) {
    return NextResponse.json(
      { detail: err instanceof Error ? err.message : "Proxy error" },
      { status: 502 },
    );
  }
}

export async function POST(request: NextRequest) {
  const headers = buildAuthHeaders(request);
  if (!headers) {
    return NextResponse.json({ detail: "Platform Super Admin authentication required." }, { status: 401 });
  }
  try {
    const body = await request.json();
    const res = await fetch(`${INTERNAL_API_URL}/api/v1/super-admin/tenants`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...headers,
      },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch (err: unknown) {
    return NextResponse.json(
      { detail: err instanceof Error ? err.message : "Proxy error" },
      { status: 502 },
    );
  }
}
