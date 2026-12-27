import { NextRequest, NextResponse } from "next/server";

const INTERNAL_API_URL =
  process.env.INTERNAL_API_URL ||
  process.env.INTERNAL_API_BASE_URL ||
  "http://127.0.0.1:8120";

function getAdminKey(): string {
  const key = process.env.PLATFORM_ADMIN_API_KEY;
  if (!key) {
    throw new Error("PLATFORM_ADMIN_API_KEY is not configured on the server.");
  }
  return key;
}

export async function GET() {
  try {
    const res = await fetch(`${INTERNAL_API_URL}/control/v1/super-admin/tenants`, {
      headers: { "X-Platform-Admin-Key": getAdminKey() },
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
  try {
    const body = await request.json();
    const res = await fetch(`${INTERNAL_API_URL}/control/v1/super-admin/tenants`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Platform-Admin-Key": getAdminKey(),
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
