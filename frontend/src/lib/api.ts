import type { SchoolBranding } from "./i18n";
import { clearAllFormDrafts } from "./useFormDraft";
import {
  clearOfflineLease,
  haltOfflineLease,
  recordAuthenticatedOfflineLease,
} from "./offlineLease";

export interface LandingSection {
  type: "PROGRAMS" | "GALLERY" | "NEWS" | "STATS";
  title_en: string;
  title_ar: string;
  items: Array<{
    title_en: string;
    title_ar: string;
    description_en?: string;
    description_ar?: string;
    image_url?: string;
    badge?: string;
  }>;
}

export interface SchoolLandingData {
  hero_title_en: string;
  hero_title_ar: string;
  hero_subtitle_en?: string | null;
  hero_subtitle_ar?: string | null;
  about_en?: string | null;
  about_ar?: string | null;
  admissions_open: boolean;
  sections_json: LandingSection[];
  contact_json: {
    phone?: string;
    whatsapp?: string;
    email?: string;
    address_en?: string;
    address_ar?: string;
  };
}

export const PLATFORM_DEFAULT_BRANDING: SchoolBranding = {
  slug: "platform",
  brand_name_en: "EduCloud ERP",
  brand_name_ar: "سحابة التعليم المؤسسي",
  logo_light_url: "/brand/eduerp-logo.png",
  logo_dark_url: "/brand/eduerp-logo.png",
  favicon_url: "/favicon.ico",
  apple_touch_icon_url: "/brand/apple-touch-icon.png",
  primary_color: "#3730A3",
  secondary_color: "#1E1B4B",
  accent_color: "#6366F1",
  logo_scale_pct: 100,
  sidebar_tone_preset: "edu_midnight",
  sidebar_bg_hex: "#090f1c",
  hide_platform_branding: false,
};

export const DEFAULT_BRANDING: SchoolBranding = {
  slug: "",
  brand_name_en: "EduCloud ERP",
  brand_name_ar: "سحابة التعليم المؤسسي",
  logo_light_url: "/brand/eduerp-logo.png",
  logo_dark_url: "/brand/eduerp-logo.png",
  favicon_url: "/favicon.ico",
  apple_touch_icon_url: "/brand/apple-touch-icon.png",
  primary_color: "#3730A3",
  secondary_color: "#0D9488",
  accent_color: "#6366F1",
  logo_scale_pct: 100,
  sidebar_tone_preset: "edu_midnight",
  sidebar_bg_hex: "#090f1c",
  hide_platform_branding: false,
};

export const DEFAULT_LANDING_PAGE: SchoolLandingData = {
  hero_title_en: "Empowering Bilingual Excellence from K-12 to University",
  hero_title_ar: "نصنع التميز التعليمي ثنائي اللغة من التمهيدي حتى الجامعة",
  hero_subtitle_en:
    "Accredited STEM & bilingual programs with integrated parent communication, transparent tuition tracking, and campus safety.",
  hero_subtitle_ar:
    "برامج تعليمية معتمدة ثنائية اللغة مع متابعة فورية لأولياء الأمور وشفافية كاملة في الرسوم والحضور المدرسي.",
  about_en:
    "Delivering modern K-12 and university curricula, computer science labs, and accredited Arabic and English tracks on a unified digital campus.",
  about_ar:
    "بيئة تعليمية متطورة مجهزة بمختبرات العلوم والحاسوب وتقدم مسارات معتمدة باللغتين العربية والإنجليزية عبر بوابة رقمية موحدة.",
  admissions_open: true,
  sections_json: [
    {
      type: "PROGRAMS",
      title_en: "Academic Stages & Programs",
      title_ar: "المراحل والبرامج الدراسية",
      items: [
        {
          title_en: "Primary & Elementary (Grades 1–6)",
          title_ar: "المرحلة الابتدائية (الصفوف 1–6)",
          description_en: "Foundational Arabic literacy, English immersion, and interactive numeracy.",
          description_ar: "تأسيس متكامل في اللغة العربية والإنجليزية والرياضيات التفاعلية.",
          badge: "K-12",
        },
        {
          title_en: "Preparatory & Middle School (Grades 7–9)",
          title_ar: "المرحلة الإعدادية (الصفوف 7–9)",
          description_en: "Inquiry-driven STEM labs, robotics, and bilingual academic coaching.",
          description_ar: "مختبرات علوم وروبوتات وتوجيه أكاديمي متقدم.",
          badge: "STEM",
        },
        {
          title_en: "High School & Honors Track (Grades 10–12)",
          title_ar: "المرحلة الثانوية ومسار التفوق (الصفوف 10–12)",
          description_en: "University readiness, exam preparation, and career counseling.",
          description_ar: "تأهيل جامعي واختبارات دولية وإرشاد مهني متكامل.",
          badge: "HONORS",
        },
      ],
    },
    {
      type: "STATS",
      title_en: "Institution at a Glance",
      title_ar: "الأكاديمية بالأرقام",
      items: [
        {
          title_en: "3 Campuses",
          title_ar: "3 فروع تعليمية",
          description_en: "Main, North Girls, and STEM High School campuses.",
          description_ar: "الفرع الرئيسي، فرع البنات، وفرع العلوم والتقنية.",
        },
        {
          title_en: "98.4% Graduation Rate",
          title_ar: "نسبة نجاح 98.4%",
          description_en: "Consistent regional distinction in national and international exams.",
          description_ar: "نتائج متميزة في الاختبارات الوزارية والدولية.",
        },
        {
          title_en: "100% Digital Parent Access",
          title_ar: "متابعة إلكترونية متكاملة",
          description_en: "Instant WhatsApp absence alerts, PDF report cards, and online receipts.",
          description_ar: "إشعارات حضور فورية عبر واتساب وكشوف درجات إلكترونية.",
        },
      ],
    },
  ],
  contact_json: {
    phone: "",
    whatsapp: "",
    email: "",
    address_en: "",
    address_ar: "",
  },
};

export function sanitizePublicAssetUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (trimmed.startsWith("/") && !trimmed.startsWith("//")) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "https:") {
      return parsed.toString();
    }
  } catch {
    return null;
  }
  return null;
}

function generateNextUuidV4(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

const MUTATION_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export function sanitizeSafeRedirectUrl(
  rawUrl: string | null | undefined,
  options: { allowSameDomainHttps?: boolean; baseDomain?: string } = {},
): string | null {
  if (!rawUrl) return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  if (trimmed.startsWith("/")) {
    if (trimmed.startsWith("//") || trimmed.includes("\\") || /[\r\n]/.test(trimmed)) {
      return null;
    }
    return trimmed;
  }
  const allowSameDomain = options.allowSameDomainHttps ?? true;
  if (!allowSameDomain) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "https:") return null;
    const host = parsed.hostname.toLowerCase();
    const base = (options.baseDomain || "edu-ye.online").trim().toLowerCase().replace(/^\.+/, "");
    const currentHost =
      typeof window !== "undefined" ? window.location.hostname.toLowerCase() : "";
    if (
      host === base ||
      host.endsWith(`.${base}`) ||
      (currentHost && host === currentHost)
    ) {
      return parsed.toString();
    }
    return null;
  } catch {
    return null;
  }
}

export async function clientApiFetch<T>(
  path: string,
  options: RequestInit & { locale?: "ar" | "en"; token?: string | null; timeoutMs?: number } = {},
): Promise<T> {
  const { locale = "ar", token, timeoutMs = 15000, headers, signal, ...rest } = options;
  const mergedHeaders = new Headers(headers);
  mergedHeaders.set("Accept-Language", locale);
  if (!mergedHeaders.has("X-Requested-With")) {
    mergedHeaders.set("X-Requested-With", "school-erp-web");
  }
  const methodUpper = (rest.method ?? "GET").toUpperCase();
  if (MUTATION_METHODS.has(methodUpper) && !mergedHeaders.has("Idempotency-Key")) {
    mergedHeaders.set("Idempotency-Key", generateNextUuidV4());
  }
  if (token) {
    mergedHeaders.set("Authorization", `Bearer ${token}`);
  }
  if (rest.body && !(rest.body instanceof FormData) && !mergedHeaders.has("Content-Type")) {
    mergedHeaders.set("Content-Type", "application/json");
  }

  const isLogoutCall = path.includes("/auth/logout");
  if (isLogoutCall) {
    clearAllFormDrafts();
    clearOfflineLease();
  }
  const isPublicEndpoint =
    path.includes("/api/v1/public/") ||
    path.includes("/api/v1/branding/public") ||
    path.includes("/api/v1/tenant/bootstrap") ||
    path.includes("/manifest.webmanifest") ||
    path.includes("/api/v1/auth/discover-login");

  const effectiveSignal =
    signal ??
    (typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function"
      ? AbortSignal.timeout(timeoutMs)
      : undefined);

  const res = await fetch(path, {
    credentials: rest.credentials ?? "include",
    ...rest,
    signal: effectiveSignal,
    headers: mergedHeaders,
  });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (typeof err?.detail === "string") {
        message = err.detail;
      } else if (err?.detail && typeof err.detail === "object" && !Array.isArray(err.detail)) {
        message =
          (locale === "ar" ? err.detail.message_ar : err.detail.message_en) ||
          err.detail.message_en ||
          err.detail.message_ar ||
          message;
      } else if (Array.isArray(err?.detail) && err.detail.length > 0) {
        const first = err.detail[0];
        if (typeof first?.msg === "string") {
          message = first.loc ? `${first.loc.slice(-1)[0]}: ${first.msg}` : first.msg;
        }
      }
    } catch {
      // ignore json parse error
    }
    if (!isPublicEndpoint && (res.status === 401 || res.status === 402)) {
      haltOfflineLease(
        undefined,
        res.status === 401 ? "UNAUTHORIZED_401" : "PAYMENT_REQUIRED_402",
        message,
      );
    }
    throw new Error(message);
  }
  if (!isPublicEndpoint && !isLogoutCall) {
    recordAuthenticatedOfflineLease();
  }
  return (await res.json()) as T;
}
