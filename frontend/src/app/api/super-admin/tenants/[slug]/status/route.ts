import { NextRequest, NextResponse } from "next/server";

const INTERNAL_API_URL =
  process.env.INTERNAL_API_URL ||
  process.env.INTERNAL_API_BASE_URL ||
  "http://127.0.0.1:8120";

export async function PATCH(
  request: NextRequest,
  context: { params: Promise<{ slug: string }> },
) {
  const adminKey = process.env.PLATFORM_ADMIN_API_KEY;
  if (!adminKey) {
    return NextResponse.json(
      { detail: "PLATFORM_ADMIN_API_KEY is not configured on the server." },
      { status: 500 },
    );
  }

  const { slug } = await context.params;
  const newStatus = request.nextUrl.searchParams.get("new_status") || "ACTIVE";
  const res = await fetch(
    `${INTERNAL_API_URL}/control/v1/super-admin/tenants/${encodeURIComponent(slug)}/status?new_status=${encodeURIComponent(newStatus)}`,
    {
      method: "PATCH",
      headers: { "X-Platform-Admin-Key": adminKey },
    },
  );
  const data = await res.json();
  return NextResponse.json(data, { status: res.status });
}
