/**
 * Phase E9.1 + E9.2 — Next.js App Router Landing Panoramic Motion API Client,
 * Security Validators, RTL Transition Helpers & Default Bilingual Decks.
 * Strictly isolated inside frontend/ (zero imports from root src/).
 */

export type NextPresentationMode =
  | "PANORAMIC_SHOWCASE"
  | "POWERPOINT_DECK"
  | "HYBRID_SCROLL_DECK";

export type NextTransitionPreset =
  | "MORPH_FADE"
  | "SLIDE_PUSH"
  | "CUBE_3D"
  | "CURTAIN_WIPE"
  | "ZOOM_PANORAMA";

export type NextEffectiveTransition = NextTransitionPreset | "REDUCED_FADE";

export type NextPanoramicMotionMode =
  | "KEN_BURNS"
  | "HORIZONTAL_PAN"
  | "PARALLAX_DEPTH";

export interface NextLandingSlideItem {
  id: string;
  order: number;
  title_en: string;
  title_ar: string;
  subtitle_en: string;
  subtitle_ar: string;
  badge_en: string;
  badge_ar: string;
  cta_label_en: string;
  cta_label_ar: string;
  cta_href: string | null;
  media_url: string | null;
  media_type: "PANORAMA_IMAGE" | "VIDEO_LOOP";
  focal_point: string;
  overlay_opacity: number;
  transition_override: NextTransitionPreset | null;
}

export interface NextLandingMotionConfig {
  presentation_mode: NextPresentationMode;
  transition_preset: NextTransitionPreset;
  panoramic_motion: {
    enabled: boolean;
    mode: NextPanoramicMotionMode;
    speed_seconds: number;
    auto_play: boolean;
    interval_ms: number;
  };
  slides: NextLandingSlideItem[];
}

const TENANT_SLUG_RE = /^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$/;
const SAFE_FILENAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;
const ALLOWED_EXTS = new Set([".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm"]);
const BAD_SCHEMES = ["javascript:", "vbscript:", "data:", "file:", "blob:"];

export function validateNextSafeCtaHref(href: string | null | undefined): string | null {
  if (!href || !href.trim()) return null;
  const raw = href.trim();
  if (raw.includes("\\") || raw.startsWith("//")) return null;
  const collapsed = raw.replace(/\s+/g, "").toLowerCase();
  if (BAD_SCHEMES.some((s) => collapsed.startsWith(s))) return null;
  if (
    raw.startsWith("/") ||
    raw.startsWith("#") ||
    collapsed.startsWith("https://") ||
    collapsed.startsWith("http://")
  ) {
    return raw;
  }
  return null;
}

export function isConfinedNextLandingMediaUrl(
  mediaUrl: string | null | undefined,
  scope: "platform" | "tenant",
  tenantSlug?: string,
): boolean {
  if (!mediaUrl || !mediaUrl.trim()) return true;
  const cleaned = mediaUrl.trim();
  if (cleaned.includes("..") || cleaned.includes("\\") || cleaned.includes("?") || cleaned.includes("#")) {
    return false;
  }
  const prefix =
    scope === "platform"
      ? "/media/platform/landing/"
      : `/media/${(tenantSlug || "").toLowerCase()}/landing/`;
  if (scope === "tenant") {
    const slug = (tenantSlug || "").toLowerCase();
    if (!slug || slug === "platform" || !TENANT_SLUG_RE.test(slug)) return false;
  }
  if (!cleaned.startsWith(prefix)) return false;
  const filename = cleaned.slice(prefix.length);
  if (filename.includes("/") || !SAFE_FILENAME_RE.test(filename)) return false;
  const dot = filename.lastIndexOf(".");
  return dot >= 0 && ALLOWED_EXTS.has(filename.slice(dot).toLowerCase());
}

export function wrapNextSlideIndex(current: number, delta: number, total: number): number {
  if (total <= 1) return 0;
  const raw = (current + delta) % total;
  return raw < 0 ? raw + total : raw;
}

export function resolveNextDirectionalTransition(
  preset: NextEffectiveTransition,
  stepDirection: 1 | -1,
  isRtl: boolean,
) {
  const visualSign: 1 | -1 = stepDirection * (isRtl ? -1 : 1) >= 0 ? 1 : -1;
  if (preset === "REDUCED_FADE") {
    return {
      enterTranslateX: "0%",
      cubeEnterRotateY: "0deg",
      curtainClipFrom: "inset(0% 0% 0% 0%)",
    };
  }
  return {
    enterTranslateX: visualSign > 0 ? "100%" : "-100%",
    cubeEnterRotateY: visualSign > 0 ? "68deg" : "-68deg",
    curtainClipFrom: visualSign > 0 ? "inset(0% 0% 0% 100%)" : "inset(0% 100% 0% 0%)",
  };
}

export function buildDefaultNextPlatformDeck(): NextLandingMotionConfig {
  return {
    presentation_mode: "HYBRID_SCROLL_DECK",
    transition_preset: "ZOOM_PANORAMA",
    panoramic_motion: {
      enabled: true,
      mode: "KEN_BURNS",
      speed_seconds: 18,
      auto_play: true,
      interval_ms: 6500,
    },
    slides: [
      {
        id: "platform-isolation",
        order: 0,
        badge_en: "Database-per-Tenant Isolation",
        badge_ar: "عزل كامل بقواعد بيانات مستقلة",
        title_en: "One Sovereign PostgreSQL Database for Every School",
        title_ar: "قاعدة بيانات PostgreSQL مستقلة لكل مدرسة وكلية",
        subtitle_en:
          "PgBouncer pooling, zero cross-tenant leakage, external PostgreSQL host support, and automated encrypted GFS backups.",
        subtitle_ar:
          "توجيه فوري عبر PgBouncer مع عزل تام للبيانات ودعم خوادم قواعد البيانات الخارجية والنسخ الاحتياطي المشفّر GFS.",
        cta_label_en: "Open Super Admin",
        cta_label_ar: "لوحة إدارة المنصة",
        cta_href: "/super-admin",
        media_url: "/media/platform/landing/platform-multitenant-panorama.jpg",
        media_type: "PANORAMA_IMAGE",
        focal_point: "50% 45%",
        overlay_opacity: 0.54,
        transition_override: null,
      },
      {
        id: "platform-lms-jitsi",
        order: 1,
        badge_en: "Online Learning & Jitsi Live",
        badge_ar: "التعليم الإلكتروني والفصول المباشرة",
        title_en: "Unified LMS, SCORM Labs & Live Jitsi Classrooms",
        title_ar: "منصة تعليم إلكتروني متكاملة وفصول Jitsi تفاعلية",
        subtitle_en:
          "Stream interactive courses, run proctored remote exams with browser lock, and sync grades automatically.",
        subtitle_ar:
          "بث الدروس المباشرة، إدارة الاختبارات عن بُعد بمراقبة ذكية، ومزامنة الحضور والدرجات تلقائياً.",
        cta_label_en: "Portal Login",
        cta_label_ar: "دخول البوابات",
        cta_href: "/login",
        media_url: "/media/platform/landing/platform-online-learning-panorama.jpg",
        media_type: "PANORAMA_IMAGE",
        focal_point: "50% 50%",
        overlay_opacity: 0.52,
        transition_override: "SLIDE_PUSH",
      },
      {
        id: "platform-ai-copilot",
        order: 2,
        badge_en: "Gemini & Ollama AI Copilot",
        badge_ar: "المساعد الذكي عبر Gemini و Ollama",
        title_en: "Maker-Checker Governed AI Across Finance & Academics",
        title_ar: "ذكاء اصطناعي محكوم بمسارات اعتماد للمالية والأكاديمية",
        subtitle_en:
          "Draft lesson plans, generate bilingual insights, and route proposed mutations through auditable multi-stage approvals.",
        subtitle_ar:
          "إعداد الخطط الدراسية وتحليل الأداء وتقديم مقترحات ذكية تمر عبر محرك الاعتمادات والتدقيق.",
        cta_label_en: "Sign In to Workspace",
        cta_label_ar: "الدخول إلى مساحة العمل",
        cta_href: "/login",
        media_url: "/media/platform/landing/platform-ai-copilot-panorama.jpg",
        media_type: "PANORAMA_IMAGE",
        focal_point: "50% 40%",
        overlay_opacity: 0.56,
        transition_override: "MORPH_FADE",
      },
      {
        id: "platform-offline-edge",
        order: 3,
        badge_en: "Offline Campus Edge (.apk / .exe)",
        badge_ar: "التشغيل المحلي بدون إنترنت (.apk / .exe)",
        title_en: "Uninterrupted Campus Operations Even When Offline",
        title_ar: "استمرارية العمل المدرسي والجامعي حتى عند انقطاع الإنترنت",
        subtitle_en:
          "Run local attendance, canteen POS, and exam grading on Android tablets or Windows campus servers with signed cloud sync.",
        subtitle_ar:
          "سجّل الحضور والرسوم والاختبارات محلياً عبر تطبيقات الأندرويد وخوادم الويندوز مع مزامنة سحابية آمنة.",
        cta_label_en: "Request Demo",
        cta_label_ar: "اطلب عرضاً تجريبياً",
        cta_href: "/apply",
        media_url: "/media/platform/landing/platform-campus-edge-panorama.jpg",
        media_type: "PANORAMA_IMAGE",
        focal_point: "50% 55%",
        overlay_opacity: 0.5,
        transition_override: "CURTAIN_WIPE",
      },
    ],
  };
}

export function buildDefaultNextTenantDeck(
  tenantSlug: string,
  schoolNameEn: string,
  schoolNameAr: string,
  sector: "PRIVATE" | "PUBLIC" = "PRIVATE",
): NextLandingMotionConfig {
  const safeSlug = TENANT_SLUG_RE.test(tenantSlug.toLowerCase())
    ? tenantSlug.toLowerCase()
    : "future-academy-ye";
  const prefix = `/media/${safeSlug}/landing`;

  return {
    presentation_mode: "HYBRID_SCROLL_DECK",
    transition_preset: sector === "PUBLIC" ? "MORPH_FADE" : "ZOOM_PANORAMA",
    panoramic_motion: {
      enabled: true,
      mode: sector === "PUBLIC" ? "HORIZONTAL_PAN" : "KEN_BURNS",
      speed_seconds: sector === "PUBLIC" ? 22 : 18,
      auto_play: true,
      interval_ms: 6500,
    },
    slides: [
      {
        id: "campus-panorama",
        order: 0,
        badge_en:
          sector === "PUBLIC"
            ? "Ministry-Aligned Public Education · 2026–2027"
            : "Bilingual Accredited Campus · 2026–2027",
        badge_ar:
          sector === "PUBLIC"
            ? "التعليم الحكومي المعتمد · 2026–2027"
            : "حرم تعليمي معتمد ثنائي اللغة · 2026–2027",
        title_en: `${schoolNameEn} — Excellence in Every Classroom`,
        title_ar: `${schoolNameAr} — التميز التعليمي لبناء المستقبل`,
        subtitle_en:
          "Structured bilingual learning, separated boys & girls sections, live parent updates, and digital safety.",
        subtitle_ar:
          "بيئة تعليمية متطورة بشعب منفصلة للبنين والبنات ومتابعة لحظية لأولياء الأمور.",
        cta_label_en: "Start Online Admission",
        cta_label_ar: "ابدأ طلب القبول الإلكتروني",
        cta_href: "/apply",
        media_url: `${prefix}/campus-panorama.jpg`,
        media_type: "PANORAMA_IMAGE",
        focal_point: "50% 45%",
        overlay_opacity: 0.52,
        transition_override: null,
      },
      {
        id: "academic-excellence",
        order: 1,
        badge_en: "STEM Labs & Accredited Curricula",
        badge_ar: "المختبرات العلمية والمناهج المعتمدة",
        title_en: "Hands-On Discovery & QR-Verified Bilingual Report Cards",
        title_ar: "تعلم تطبيقي حديث وكشوف درجات موثّقة برمز QR",
        subtitle_en:
          "Specialist faculty, modern laboratories, and transparent progress tracking across every term.",
        subtitle_ar:
          "كادر تعليمي متخصص ومختبرات مجهزة ومتابعة شفافة لتقدم الطالب طوال العام الدراسي.",
        cta_label_en: "Portal Login",
        cta_label_ar: "بوابة الدخول",
        cta_href: "/login",
        media_url: `${prefix}/stem-lab.jpg`,
        media_type: "PANORAMA_IMAGE",
        focal_point: "50% 50%",
        overlay_opacity: 0.5,
        transition_override: "SLIDE_PUSH",
      },
      {
        id: "student-life",
        order: 2,
        badge_en: "Library & Family Connection",
        badge_ar: "المكتبة المركزية وتواصل الأسرة",
        title_en: "Unified Parent, Student & Educator Digital Portal",
        title_ar: "بوابة رقمية موحدة لولي الأمر والطالب والمعلم",
        subtitle_en:
          "Access schedules, assignments, library loans, and instant notifications in Arabic and English.",
        subtitle_ar:
          "متابعة الجداول الدراسية والواجبات والإعارة المكتبية والإشعارات الفورية باللغتين.",
        cta_label_en: "Open Family Portal",
        cta_label_ar: "دخول بوابة الأسرة",
        cta_href: "/login",
        media_url: `${prefix}/library-hall.jpg`,
        media_type: "PANORAMA_IMAGE",
        focal_point: "50% 50%",
        overlay_opacity: 0.5,
        transition_override: "CURTAIN_WIPE",
      },
    ],
  };
}

export async function patchPlatformLandingMotionApi(
  config: NextLandingMotionConfig,
  idempotencyKey?: string,
) {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Requested-With": "school-erp-web",
  };
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  const res = await fetch("/api/v1/super-admin/platform-landing-motion", {
    method: "PATCH",
    credentials: "include",
    headers,
    body: JSON.stringify(config),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(typeof err?.detail === "string" ? err.detail : `HTTP ${res.status}`);
  }
  return res.json();
}

export async function uploadPlatformLandingMediaApi(file: File) {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch("/api/v1/super-admin/platform-landing-motion/media", {
    method: "POST",
    credentials: "include",
    headers: { "X-Requested-With": "school-erp-web" },
    body: fd,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(typeof err?.detail === "string" ? err.detail : `HTTP ${res.status}`);
  }
  return res.json() as Promise<{ public_url: string; media_type: "PANORAMA_IMAGE" | "VIDEO_LOOP" }>;
}

export async function patchTenantLandingMotionApi(
  config: NextLandingMotionConfig,
  idempotencyKey?: string,
) {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Requested-With": "school-erp-web",
  };
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  const res = await fetch("/api/v1/cms/landing-motion", {
    method: "PATCH",
    credentials: "include",
    headers,
    body: JSON.stringify(config),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(typeof err?.detail === "string" ? err.detail : `HTTP ${res.status}`);
  }
  return res.json();
}

export async function uploadTenantLandingMediaApi(file: File) {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch("/api/v1/cms/landing-motion/media", {
    method: "POST",
    credentials: "include",
    headers: { "X-Requested-With": "school-erp-web" },
    body: fd,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(typeof err?.detail === "string" ? err.detail : `HTTP ${res.status}`);
  }
  return res.json() as Promise<{ public_url: string; media_type: "PANORAMA_IMAGE" | "VIDEO_LOOP" }>;
}
