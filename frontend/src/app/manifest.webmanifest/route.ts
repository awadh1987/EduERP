import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

function resolveInternalApiUrl(): string {
  return (
    process.env.INTERNAL_API_URL ||
    process.env.INTERNAL_API_BASE_URL ||
    "http://127.0.0.1:8120"
  ).replace(/\/+$/, "");
}

function getBaseDomain(): string {
  return (process.env.NEXT_PUBLIC_BASE_DOMAIN || "edu-ye.online")
    .trim()
    .toLowerCase()
    .replace(/^\.+/, "");
}

export async function GET(request: NextRequest) {
  const apiBase = resolveInternalApiUrl();
  const host =
    request.headers.get("x-forwarded-host") ||
    request.headers.get("host") ||
    getBaseDomain();
  const referer = request.headers.get("referer") || "";
  const cookieLocale = request.cookies.get("eduerp_locale")?.value;
  const acceptLang =
    cookieLocale === "en"
      ? "en"
      : cookieLocale === "ar"
        ? "ar"
        : request.headers.get("accept-language") || "ar";

  const scopeParam = request.nextUrl.searchParams.get("scope");
  const backendUrl = new URL(`${apiBase}/manifest.webmanifest`);
  if (scopeParam) {
    backendUrl.searchParams.set("scope", scopeParam);
  }

  try {
    const upstream = await fetch(backendUrl.toString(), {
      method: "GET",
      headers: {
        Host: host,
        "X-Forwarded-Host": host,
        "Accept-Language": acceptLang,
        ...(referer ? { Referer: referer } : {}),
      },
      cache: "no-store",
    });

    if (upstream.ok) {
      const data = (await upstream.json()) as Record<string, unknown>;
      const enriched = {
        id: "/",
        scope: "/",
        orientation: "any",
        ...data,
      };
      return new NextResponse(JSON.stringify(enriched), {
        status: 200,
        headers: {
          "Content-Type": "application/manifest+json; charset=utf-8",
          "Cache-Control": "public, max-age=300",
          Vary: "Host, Accept-Language",
        },
      });
    }
  } catch {
    // Fallback below if backend is momentarily restarting
  }

  const isEn = acceptLang.toLowerCase().startsWith("en");
  const fallbackManifest = {
    id: "/",
    scope: "/",
    name: isEn ? "EduCloud ERP" : "سحابة التعليم المؤسسي",
    short_name: isEn ? "EduCloud" : "سحابة التعليم",
    start_url: "/",
    display: "standalone",
    orientation: "any",
    background_color: "#1E1B4B",
    theme_color: "#3730A3",
    dir: isEn ? "ltr" : "rtl",
    lang: isEn ? "en" : "ar",
    branding_scope: "platform",
    icons: [
      {
        src: "/brand/icon-192.png",
        sizes: "192x192",
        type: "image/png",
      },
      {
        src: "/brand/icon-512.png",
        sizes: "512x512",
        type: "image/png",
      },
      {
        src: "/brand/icon-maskable-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
    ],
  };

  return new NextResponse(JSON.stringify(fallbackManifest), {
    status: 200,
    headers: {
      "Content-Type": "application/manifest+json; charset=utf-8",
      "Cache-Control": "public, max-age=60",
      Vary: "Host, Accept-Language",
    },
  });
}
