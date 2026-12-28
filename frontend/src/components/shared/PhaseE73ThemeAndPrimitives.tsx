"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ChangeEvent,
  type FormEvent,
  type ReactNode,
} from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { clientApiFetch } from "@/lib/api";
import { clearAllFormDrafts } from "@/lib/useFormDraft";
import { useLocale } from "@/lib/i18n";
import { getInstitutionTerms } from "@/lib/institutionTerms";

export type NextThemePresetId =
  | "obsidian-glass"
  | "crystal-light-glass"
  | "aurora-slate-glass"
  | "pearl-sand-glass";

export interface NextThemeMeta {
  id: NextThemePresetId;
  nameEn: string;
  nameAr: string;
  subtitleEn: string;
  subtitleAr: string;
  isDark: boolean;
  canvasBg: string;
  glassBg: string;
  swatches: [string, string, string];
}

export const NEXT_THEME_STORAGE_KEY = "eduerp_theme";

export const NEXT_THEME_LIST: NextThemeMeta[] = [
  {
    id: "obsidian-glass",
    nameEn: "Obsidian Glass",
    nameAr: "زجاج أوبسيديان الداكن",
    subtitleEn: "Dark Enterprise Glass",
    subtitleAr: "زجاجي داكن مؤسسي",
    isDark: true,
    canvasBg: "#070B14",
    glassBg: "rgba(15, 23, 42, 0.62)",
    swatches: ["#070B14", "#111827", "#6366F1"],
  },
  {
    id: "crystal-light-glass",
    nameEn: "Crystal Light Glass",
    nameAr: "زجاج كريستال الفاتح",
    subtitleEn: "Modern Light Glass",
    subtitleAr: "زجاجي فاتح نقي",
    isDark: false,
    canvasBg: "#F1F5F9",
    glassBg: "rgba(255, 255, 255, 0.72)",
    swatches: ["#E0E7FF", "#FFFFFF", "#1E3A8A"],
  },
  {
    id: "aurora-slate-glass",
    nameEn: "Aurora Slate Glass",
    nameAr: "زجاج أورورا الفولاذي",
    subtitleEn: "Cool Translucent Dark",
    subtitleAr: "داكن فولاذي بشفق فيروزي",
    isDark: true,
    canvasBg: "#0B1320",
    glassBg: "rgba(22, 34, 54, 0.64)",
    swatches: ["#0B1320", "#162236", "#22D3EE"],
  },
  {
    id: "pearl-sand-glass",
    nameEn: "Pearl Sand Glass",
    nameAr: "زجاج اللؤلؤ الرملي",
    subtitleEn: "Warm Translucent Light",
    subtitleAr: "عاجي دافئ للقراءة والاختبارات",
    isDark: false,
    canvasBg: "#F9F5EE",
    glassBg: "rgba(255, 252, 245, 0.76)",
    swatches: ["#FEF3C7", "#FFFCF5", "#C2410C"],
  },
];

const LEGACY_NEXT_ALIASES: Record<string, NextThemePresetId> = {
  "obsidian-midnight": "obsidian-glass",
  "classic-light": "crystal-light-glass",
  "executive-slate": "aurora-slate-glass",
  "warm-sand": "pearl-sand-glass",
};

function normalizeNextTheme(raw?: string | null): NextThemePresetId {
  const cleaned = (raw || "").trim().toLowerCase();
  const mapped = LEGACY_NEXT_ALIASES[cleaned] || cleaned;
  const valid = NEXT_THEME_LIST.find((t) => t.id === mapped);
  return valid ? valid.id : "obsidian-glass";
}

function generateUuidV4(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export interface NextPlatformBrandingState {
  platform_name_en: string;
  platform_name_ar: string;
  logo_light_url: string;
  logo_dark_url: string;
  favicon_url: string;
  apple_touch_icon_url: string;
}

const DEFAULT_NEXT_PLATFORM_BRANDING: NextPlatformBrandingState = {
  platform_name_en: "EduCloud ERP",
  platform_name_ar: "سحابة التعليم المؤسسي",
  logo_light_url: "/brand/eduerp-logo.png",
  logo_dark_url: "/brand/eduerp-logo.png",
  favicon_url: "/favicon.ico",
  apple_touch_icon_url: "/brand/apple-touch-icon.png",
};

interface NextThemeAndOverlayContextValue {
  theme: NextThemePresetId;
  isDark: boolean;
  setTheme: (next: NextThemePresetId) => void;
  platformBranding: NextPlatformBrandingState;
  updatePlatformBranding: (patch: Partial<NextPlatformBrandingState>) => void;
  isProcessing: boolean;
  runWithOverlay: <T>(
    task: () => Promise<T> | T,
    opts?: { messageEn?: string; messageAr?: string; minDisplayMs?: number },
  ) => Promise<T>;
  flashTransitionOverlay: (opts?: { messageEn?: string; messageAr?: string; durationMs?: number }) => void;
}

const NextThemeAndOverlayContext = createContext<NextThemeAndOverlayContextValue | null>(null);

const SEGMENTS_12 = Array.from({ length: 12 }, (_, idx) => idx);

function upsertLink(rel: string, href: string) {
  if (typeof document === "undefined" || !href) return;
  let link = document.querySelector(`link[rel="${rel}"]`) as HTMLLinkElement | null;
  if (!link) {
    link = document.createElement("link");
    link.rel = rel;
    document.head.appendChild(link);
  }
  link.href = href;
}

export function NextThemeAndOverlayProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname() || "/";
  const { isAr, brand } = useLocale();
  // Keep initial SSR and first client render 100% deterministic to prevent React #418 hydration mismatches.
  // The inline ZERO_FOUC_THEME_SCRIPT in <head> already sets <html data-theme> before paint.
  const [theme, setThemeState] = useState<NextThemePresetId>("obsidian-glass");
  const [mounted, setMounted] = useState(false);
  const [clientHostname, setClientHostname] = useState<string | null>(null);
  const [platformBranding, setPlatformBranding] = useState<NextPlatformBrandingState>(
    DEFAULT_NEXT_PLATFORM_BRANDING,
  );
  const [overlayCount, setOverlayCount] = useState(0);
  const [overlayMsg, setOverlayMsg] = useState({ en: "Processing...", ar: "جاري المعالجة..." });
  const prevPathRef = useRef<string>(pathname);

  useEffect(() => {
    try {
      const attr = document.documentElement.getAttribute("data-theme");
      const stored = attr || window.localStorage.getItem(NEXT_THEME_STORAGE_KEY);
      if (stored) {
        setThemeState(normalizeNextTheme(stored));
      }
      setClientHostname(window.location.hostname || null);
    } catch {
      // ignore storage access errors
    } finally {
      setMounted(true);
    }
  }, []);

  const isDark = theme === "obsidian-glass" || theme === "aurora-slate-glass";
  const isPlatformScope =
    pathname.startsWith("/super-admin") ||
    brand.slug === "platform" ||
    clientHostname === "edu-ye.online" ||
    clientHostname === "www.edu-ye.online";

  // Sync theme to <html data-theme="..." class="dark"> + localStorage only after mount
  useEffect(() => {
    if (!mounted) return;
    const el = document.documentElement;
    el.setAttribute("data-theme", theme);
    if (isDark) el.classList.add("dark");
    else el.classList.remove("dark");
    try {
      window.localStorage.setItem(NEXT_THEME_STORAGE_KEY, theme);
    } catch {
      // ignore storage quota errors
    }
  }, [theme, isDark, mounted]);

  // Dynamic <title>, <link rel="icon">, <link rel="apple-touch-icon">, manifest per isolated scope
  useEffect(() => {
    const isDashboard = pathname === "/dashboard" || pathname.startsWith("/dashboard/");
    const isSuperAdmin = pathname.startsWith("/super-admin");
    const isLogin = pathname === "/login";
    const instTerms = getInstitutionTerms(brand.institution_type, isAr ? "ar" : "en");
    const title = isPlatformScope
      ? isSuperAdmin
        ? isAr
          ? `${platformBranding.platform_name_ar} — لوحة إدارة المنصة`
          : `${platformBranding.platform_name_en} — Platform Console`
        : isLogin
          ? isAr
            ? `تسجيل الدخول | ${platformBranding.platform_name_ar}`
            : `Sign In | ${platformBranding.platform_name_en}`
          : isAr
            ? `${platformBranding.platform_name_ar} | ${platformBranding.platform_name_en}`
            : `${platformBranding.platform_name_en} | ${platformBranding.platform_name_ar}`
      : isDashboard
        ? isAr
          ? `${brand.brand_name_ar} — ${instTerms.dashboardSubtitle}`
          : `${brand.brand_name_en} — ${instTerms.dashboardSubtitle}`
        : isLogin
          ? isAr
            ? `تسجيل الدخول | ${brand.brand_name_ar}`
            : `Sign In | ${brand.brand_name_en}`
          : isAr
            ? `${brand.brand_name_ar} — ${instTerms.portalTitle}`
            : `${brand.brand_name_en} — ${instTerms.portalTitle}`;
    document.title = title;

    const iconHref = isPlatformScope
      ? platformBranding.favicon_url
      : brand.favicon_url;
    const appleHref = isPlatformScope
      ? platformBranding.apple_touch_icon_url
      : brand.apple_touch_icon_url || brand.favicon_url;

    if (iconHref) upsertLink("icon", iconHref);
    if (appleHref) upsertLink("apple-touch-icon", appleHref);
    upsertLink("manifest", "/manifest.webmanifest");
  }, [isPlatformScope, isAr, platformBranding, brand]);

  // Trigger brief branded 12-cycle overlay automatically on Next.js route changes
  useEffect(() => {
    if (prevPathRef.current !== pathname) {
      prevPathRef.current = pathname;
      setOverlayMsg({ en: "Loading view...", ar: "جاري تحميل الصفحة..." });
      setOverlayCount((c) => c + 1);
      const t = window.setTimeout(() => {
        setOverlayCount((c) => Math.max(0, c - 1));
      }, 220);
      return () => window.clearTimeout(t);
    }
  }, [pathname]);

  // Escape & safety timeout dismissal for overlay
  useEffect(() => {
    if (overlayCount <= 0) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOverlayCount(0);
    }
    const timer = window.setTimeout(() => setOverlayCount(0), 12000);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.clearTimeout(timer);
    };
  }, [overlayCount]);

  const setTheme = useCallback((next: NextThemePresetId) => {
    const normalized = normalizeNextTheme(next);
    setThemeState(normalized);
    clientApiFetch("/api/v1/auth/me/profile", {
      method: "PATCH",
      body: JSON.stringify({ theme_preference: normalized }),
    }).catch(() => {
      // Unauthenticated / preview fallback uses localStorage cleanly
    });
  }, []);

  const updatePlatformBranding = useCallback((patch: Partial<NextPlatformBrandingState>) => {
    setPlatformBranding((prev) => ({ ...prev, ...patch }));
  }, []);

  const runWithOverlay = useCallback(
    async <T,>(
      task: () => Promise<T> | T,
      opts?: { messageEn?: string; messageAr?: string; minDisplayMs?: number },
    ): Promise<T> => {
      setOverlayMsg({
        en: opts?.messageEn || "Processing...",
        ar: opts?.messageAr || "جاري المعالجة...",
      });
      setOverlayCount((c) => c + 1);
      const start = Date.now();
      const minMs = opts?.minDisplayMs ?? 300;
      try {
        const result = await task();
        const elapsed = Date.now() - start;
        if (elapsed < minMs) {
          await new Promise((r) => window.setTimeout(r, minMs - elapsed));
        }
        return result;
      } finally {
        setOverlayCount((c) => Math.max(0, c - 1));
      }
    },
    [],
  );

  const flashTransitionOverlay = useCallback(
    (opts?: { messageEn?: string; messageAr?: string; durationMs?: number }) => {
      setOverlayMsg({
        en: opts?.messageEn || "Processing...",
        ar: opts?.messageAr || "جاري المعالجة...",
      });
      setOverlayCount((c) => c + 1);
      window.setTimeout(() => {
        setOverlayCount((c) => Math.max(0, c - 1));
      }, opts?.durationMs ?? 240);
    },
    [],
  );

  const value = useMemo<NextThemeAndOverlayContextValue>(
    () => ({
      theme,
      isDark,
      setTheme,
      platformBranding,
      updatePlatformBranding,
      isProcessing: overlayCount > 0,
      runWithOverlay,
      flashTransitionOverlay,
    }),
    [theme, isDark, setTheme, platformBranding, updatePlatformBranding, overlayCount, runWithOverlay, flashTransitionOverlay],
  );

  const activeLogoUrl = isPlatformScope
    ? isDark
      ? platformBranding.logo_dark_url
      : platformBranding.logo_light_url
    : isDark
      ? brand.logo_dark_url || brand.logo_light_url
      : brand.logo_light_url;

  return (
    <NextThemeAndOverlayContext.Provider value={value}>
      {children}

      {overlayCount > 0 && (
        <div
          role="status"
          aria-live="polite"
          data-testid="branded-processing-overlay"
          className="fixed inset-0 z-[90] flex items-center justify-center bg-slate-950/45 backdrop-blur-xs p-4"
        >
          <div
            className="flex w-full max-w-xs flex-col items-center gap-4 rounded-2xl border px-7 py-6 text-center transition-all duration-200"
            style={{
              backgroundColor: "var(--glass-bg-elevated, var(--theme-glass-bg))",
              borderColor: "var(--glass-border-hover, var(--theme-glass-border))",
              backdropFilter: "blur(20px) saturate(180%)",
              WebkitBackdropFilter: "blur(20px) saturate(180%)",
              boxShadow: "var(--glass-specular), var(--glass-glow)",
            }}
          >
            <div className="relative flex h-20 w-20 items-center justify-center">
              <svg viewBox="0 0 80 80" className="h-20 w-20" aria-hidden="true">
                {SEGMENTS_12.map((i) => (
                  <rect
                    key={i}
                    x="37.5"
                    y="4"
                    width="5"
                    height="13"
                    rx="2.5"
                    className="erp-cycle-segment"
                    style={{
                      fill:
                        i % 3 === 0
                          ? "var(--theme-cta-accent, var(--brand-accent, #F97316))"
                          : "var(--theme-cta-primary, var(--brand-primary, #6366F1))",
                      transformOrigin: "40px 40px",
                      transform: `rotate(${i * 30}deg)`,
                      animationDelay: `${-(1.08 - i * 0.09).toFixed(2)}s`,
                    }}
                  />
                ))}
              </svg>
              <div
                className="absolute flex h-10 w-10 items-center justify-center overflow-hidden rounded-xl border border-slate-200/80 bg-white text-xs font-extrabold text-slate-800 shadow-sm"
              >
                {activeLogoUrl &&
                !activeLogoUrl.endsWith("/default-school-logo.svg") &&
                !activeLogoUrl.endsWith("/logo-light.svg") ? (
                  <img
                    src={activeLogoUrl}
                    alt="Brand logo"
                    onError={(e) => {
                      const img = e.currentTarget;
                      if (!img.dataset.fallback) {
                        img.dataset.fallback = "1";
                        img.src = "/brand/eduerp-logo-128.png";
                      }
                    }}
                    className="h-full w-full object-contain p-1"
                  />
                ) : (
                  <span>{isPlatformScope ? "ERP" : (brand.brand_name_en || "SC").slice(0, 2).toUpperCase()}</span>
                )}
              </div>
            </div>
            <div className="space-y-1">
              <div className="text-sm font-bold text-slate-900 dark:text-slate-100">
                {isAr ? overlayMsg.ar : overlayMsg.en}
              </div>
              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                {isPlatformScope
                  ? isAr
                    ? platformBranding.platform_name_ar
                    : platformBranding.platform_name_en
                  : isAr
                    ? brand.brand_name_ar
                    : brand.brand_name_en}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setOverlayCount(0)}
              className="text-[11px] font-medium text-slate-500 hover:underline dark:text-slate-400"
            >
              {isAr ? "متابعة بالخلفية (ESC)" : "Dismiss to background (ESC)"}
            </button>
          </div>
        </div>
      )}
    </NextThemeAndOverlayContext.Provider>
  );
}

export function useNextThemeEngine() {
  const ctx = useContext(NextThemeAndOverlayContext);
  if (!ctx) {
    throw new Error("useNextThemeEngine must be used inside NextThemeAndOverlayProvider.");
  }
  return ctx;
}

/**
 * Single-flight mutation hook preventing double-clicks + 350ms post-settle cooldown
 * and supplying a fresh UUIDv4 `Idempotency-Key`.
 */
export function useNextSingleFlightAction(cooldownMs = 350) {
  const inFlightRef = useRef(false);
  const cooldownUntilRef = useRef(0);
  const timerRef = useRef<number | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    };
  }, []);

  const execute = useCallback(
    async <T,>(action: (idempotencyKey: string) => Promise<T> | T): Promise<T | undefined> => {
      const now = Date.now();
      if (inFlightRef.current || now < cooldownUntilRef.current) return undefined;
      inFlightRef.current = true;
      setBusy(true);
      const key = generateUuidV4();
      try {
        return await action(key);
      } finally {
        inFlightRef.current = false;
        cooldownUntilRef.current = Date.now() + cooldownMs;
        if (timerRef.current !== null) window.clearTimeout(timerRef.current);
        timerRef.current = window.setTimeout(() => setBusy(false), cooldownMs);
      }
    },
    [cooldownMs],
  );

  return { busy, execute };
}

export interface NextActionButtonProps
  extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "onClick"> {
  onAction?: (idempotencyKey: string) => Promise<unknown> | unknown;
  variant?: "primary" | "accent" | "secondary" | "danger";
  pill?: boolean;
  loadingLabel?: string;
}

export function NextActionButton({
  onAction,
  variant = "primary",
  pill = false,
  loadingLabel,
  disabled,
  className = "",
  children,
  type = "button",
  style,
  ...rest
}: NextActionButtonProps) {
  const { busy, execute } = useNextSingleFlightAction(350);

  const variantClasses: Record<NonNullable<NextActionButtonProps["variant"]>, string> = {
    primary: "text-white hover:opacity-95",
    accent: "text-white hover:opacity-95",
    secondary:
      "border border-slate-300 bg-white text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100",
    danger:
      "border border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300",
  };

  const inlineStyle =
    variant === "primary"
      ? { backgroundColor: "var(--theme-cta-primary, var(--brand-primary, #1E3A8A))", ...style }
      : variant === "accent"
        ? { backgroundColor: "var(--theme-cta-accent, var(--brand-accent, #F97316))", ...style }
        : style;

  return (
    <button
      type={type}
      disabled={Boolean(disabled || busy)}
      aria-busy={busy ? "true" : undefined}
      onClick={onAction ? () => void execute(onAction) : undefined}
      style={inlineStyle}
      className={`inline-flex items-center justify-center gap-1.5 ${pill ? "rounded-full" : "rounded-lg"} px-3.5 py-2 text-xs font-semibold transition-all whitespace-nowrap disabled:cursor-not-allowed disabled:opacity-60 ${variantClasses[variant]} ${className}`}
      {...rest}
    >
      {busy && (
        <span
          className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"
          aria-hidden="true"
        />
      )}
      <span>{busy && loadingLabel ? loadingLabel : children}</span>
    </button>
  );
}

export function NextThemeSwitcher({ compact = true }: { compact?: boolean }) {
  const { isAr } = useLocale();
  const { theme, setTheme } = useNextThemeEngine();
  const [open, setOpen] = useState(false);

  if (!compact) {
    return (
      <div className="grid gap-2 sm:grid-cols-2" role="radiogroup">
        {NEXT_THEME_LIST.map((preset) => {
          const active = preset.id === theme;
          return (
            <button
              key={preset.id}
              type="button"
              role="radio"
              aria-checked={active}
              onClick={() => setTheme(preset.id)}
              className={`flex items-center justify-between gap-2 rounded-xl border p-3 text-start text-xs ${
                active
                  ? "border-indigo-500 bg-indigo-50/70 dark:bg-indigo-500/20"
                  : "border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900"
              }`}
            >
              <span className="flex items-center gap-2.5">
                <span
                  className="relative flex h-7 w-7 shrink-0 items-center justify-center overflow-hidden rounded-md border border-white/25"
                  style={{ backgroundColor: preset.canvasBg }}
                >
                  <span
                    className="h-4 w-5 rounded-[3px] border border-white/30"
                    style={{ backgroundColor: preset.glassBg }}
                  />
                  <span
                    className="absolute bottom-0.5 end-0.5 h-1.5 w-1.5 rounded-full"
                    style={{ backgroundColor: preset.swatches[2] }}
                  />
                </span>
                <span className="font-bold">{isAr ? preset.nameAr : preset.nameEn}</span>
              </span>
              {active && <span className="text-indigo-500 font-bold">✓</span>}
            </button>
          );
        })}
      </div>
    );
  }

  const activePreset = NEXT_THEME_LIST.find((p) => p.id === theme) ?? NEXT_THEME_LIST[0];

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        data-testid="next-theme-switcher-btn"
        className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 whitespace-nowrap transition-all duration-200"
      >
        {isAr ? activePreset.nameAr : activePreset.nameEn}
      </button>
      {open && (
        <div role="menu" className="absolute end-0 top-full z-50 mt-1.5 w-60 rounded-xl border border-slate-200 bg-white p-1.5 shadow-xl dark:border-slate-700 dark:bg-[#111827]">
          {NEXT_THEME_LIST.map((preset) => (
            <button
              key={preset.id}
              type="button"
              onClick={() => {
                setTheme(preset.id);
                setOpen(false);
              }}
              className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-start text-xs transition-all duration-200 ${
                preset.id === theme
                  ? "bg-indigo-50 font-bold text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-300"
                  : "text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800"
              }`}
            >
              <span className="flex items-center gap-2 min-w-0">
                <span
                  className="relative flex h-5 w-5 shrink-0 items-center justify-center overflow-hidden rounded border border-white/25"
                  style={{ backgroundColor: preset.canvasBg }}
                >
                  <span className="h-3 w-3.5 rounded-[2px] border border-white/30" style={{ backgroundColor: preset.glassBg }} />
                </span>
                <span className="truncate">{isAr ? preset.nameAr : preset.nameEn}</span>
              </span>
              {preset.id === theme && <span>✓</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function NextMyProfileDrawer({
  isOpen,
  onClose,
}: {
  isOpen: boolean;
  onClose: () => void;
}) {
  const { isAr, locale, toggleLocale, brand } = useLocale();
  const [tab, setTab] = useState<"profile" | "security" | "theme">("profile");
  const [fullNameEn, setFullNameEn] = useState("");
  const [fullNameAr, setFullNameAr] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [avatarUrl, setAvatarUrl] = useState<string | null>(null);
  const [roles, setRoles] = useState<string[]>([]);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [forgotEmail, setForgotEmail] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    let active = true;
    setErrorMsg(null);
    clientApiFetch<{
      full_name_en?: string;
      full_name_ar?: string;
      email?: string;
      phone?: string | null;
      avatar_url?: string | null;
      roles?: string[];
    }>("/api/v1/auth/me/profile", { locale })
      .then((me) => {
        if (!active) return;
        setFullNameEn(me.full_name_en || "");
        setFullNameAr(me.full_name_ar || "");
        setEmail(me.email || "");
        setForgotEmail(me.email || "");
        setPhone(me.phone || "");
        setAvatarUrl(me.avatar_url || null);
        setRoles(Array.isArray(me.roles) ? me.roles : []);
      })
      .catch(() => {
        // Unauthenticated
      });
    return () => {
      active = false;
    };
  }, [isOpen, locale]);

  if (!isOpen) return null;

  async function handleAvatarUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setNotice(null);
    setErrorMsg(null);
    const form = new FormData();
    form.append("file", file);
    try {
      const endpoint = brand.slug === "platform" ? "/api/v1/auth/me/avatar" : "/api/v1/users/me/avatar";
      const res = await clientApiFetch<{ avatar_url?: string }>(endpoint, {
        method: "POST",
        locale,
        body: form,
      });
      if (res.avatar_url) setAvatarUrl(res.avatar_url);
      window.dispatchEvent(new Event("erp:profile-updated"));
      setNotice(isAr ? "تم رفع الصورة الشخصية وحفظها بنجاح." : "Avatar uploaded and saved.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Avatar upload failed.");
    }
  }

  async function handleSaveProfile(e?: FormEvent) {
    e?.preventDefault();
    setNotice(null);
    setErrorMsg(null);
    try {
      await clientApiFetch("/api/v1/auth/me/profile", {
        method: "PATCH",
        locale,
        body: JSON.stringify({
          full_name_en: fullNameEn.trim() || undefined,
          full_name_ar: fullNameAr.trim() || undefined,
          phone: phone.trim(),
          preferred_locale: locale,
        }),
      });
      window.dispatchEvent(new Event("erp:profile-updated"));
      setNotice(isAr ? "تم حفظ بيانات الحساب بنجاح." : "Profile updated and persisted.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Profile update failed.");
    }
  }

  async function handleChangePassword() {
    setNotice(null);
    setErrorMsg(null);
    if (newPassword.length < 8) {
      setErrorMsg(
        isAr
          ? "يجب أن تتكون كلمة المرور من 8 أحرف على الأقل مع حرف كبير وصغير ورقم ورمز."
          : "New password must be at least 8 characters with uppercase, lowercase, digit, and symbol.",
      );
      return;
    }
    try {
      await clientApiFetch("/api/v1/auth/me/change-password", {
        method: "POST",
        locale,
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setCurrentPassword("");
      setNewPassword("");
      setNotice(isAr ? "تم تحديث كلمة المرور بنجاح." : "Password updated successfully.");
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Password update failed.");
    }
  }

  async function handleForgotPassword() {
    setNotice(null);
    setErrorMsg(null);
    if (!forgotEmail.trim()) return;
    try {
      await clientApiFetch("/api/v1/auth/forgot-password", {
        method: "POST",
        locale,
        body: JSON.stringify({ identifier: forgotEmail.trim() }),
      });
      setNotice(
        isAr
          ? "تم إرسال تعليمات استعادة كلمة المرور إلى القنوات المفعلة."
          : "Password reset instructions have been queued.",
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Password reset request failed.");
    }
  }

  async function handleLogout() {
    clearAllFormDrafts();
    try {
      await clientApiFetch("/api/v1/auth/logout", { method: "POST", locale });
    } catch {
      // Clear local navigation regardless
    }
    onClose();
    window.location.assign("/login");
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      className="fixed inset-0 z-[110] flex justify-end bg-slate-950/50 backdrop-blur-xs"
      onClick={onClose}
    >
      <div
        className="erp-thin-scroll flex h-full w-full max-w-md flex-col space-y-4 overflow-y-auto border-s border-slate-200 bg-white p-5 shadow-2xl dark:border-slate-800 dark:bg-[#111827]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-200 pb-3 dark:border-slate-800">
          <div>
            <h2 className="text-sm font-bold">{isAr ? "ملفي الشخصي وإعدادات الحساب" : "My Profile & Settings"}</h2>
            {email && <div className="font-mono text-[11px] text-slate-500">{email}</div>}
            {roles.length > 0 && <div className="text-[10px] font-semibold text-indigo-600">{roles.join(" · ")}</div>}
          </div>
          <button type="button" onClick={onClose} className="text-xs text-slate-500">
            ✕
          </button>
        </div>

        <div className="flex gap-2 border-b border-slate-200 pb-2 text-xs font-semibold dark:border-slate-800">
          {(["profile", "security", "theme"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => {
                setTab(t);
                setNotice(null);
                setErrorMsg(null);
              }}
              className={`rounded-lg px-2.5 py-1.5 ${
                tab === t
                  ? "bg-indigo-600 text-white"
                  : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              {t === "profile"
                ? isAr
                  ? "البيانات"
                  : "Profile"
                : t === "security"
                  ? isAr
                    ? "الأمان"
                    : "Security"
                  : isAr
                    ? "السمة"
                    : "Theme"}
            </button>
          ))}
        </div>

        {notice && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">
            {notice}
          </div>
        )}
        {errorMsg && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-800">
            {errorMsg}
          </div>
        )}

        {tab === "profile" && (
          <form onSubmit={handleSaveProfile} className="space-y-3 text-xs">
            {avatarUrl && (
              <img src={avatarUrl} alt="Avatar" className="mx-auto h-14 w-14 rounded-full object-cover" />
            )}
            <label className="block cursor-pointer rounded-lg border border-dashed border-slate-300 p-3 text-center">
              <span className="font-semibold">
                {isAr ? "رفع صورة شخصية (PNG/JPG/WebP ≤ 2MB)" : "Upload Account Avatar (PNG/JPG/WebP ≤ 2MB)"}
              </span>
              <input type="file" accept="image/png,image/jpeg,image/webp" onChange={handleAvatarUpload} className="hidden" />
            </label>
            <input
              type="text"
              value={fullNameEn}
              onChange={(e) => setFullNameEn(e.target.value)}
              placeholder={isAr ? "الاسم بالإنجليزية" : "Full Name (English)"}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:bg-slate-950"
            />
            <input
              type="text"
              dir="rtl"
              value={fullNameAr}
              onChange={(e) => setFullNameAr(e.target.value)}
              placeholder="الاسم بالعربية"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:bg-slate-950"
            />
            <input
              type="tel"
              dir="ltr"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="+967 ..."
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:bg-slate-950"
            />
            <NextActionButton variant="primary" pill onAction={() => handleSaveProfile()} className="w-full">
              {isAr ? "حفظ الملف الشخصي" : "Save Profile"}
            </NextActionButton>
          </form>
        )}

        {tab === "security" && (
          <div className="space-y-4 text-xs">
            <div className="space-y-2">
              <div className="font-bold">{isAr ? "تغيير كلمة المرور" : "Change Password"}</div>
              <input
                type="password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                placeholder={isAr ? "كلمة المرور الحالية" : "Current password"}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:bg-slate-950"
              />
              <input
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder={isAr ? "كلمة المرور الجديدة" : "New password (8+ chars, strong)"}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 dark:bg-slate-950"
              />
              <NextActionButton variant="primary" pill onAction={handleChangePassword} className="w-full">
                {isAr ? "تحديث كلمة المرور" : "Update Password"}
              </NextActionButton>
            </div>
            <div className="space-y-2 border-t border-slate-200 pt-4 dark:border-slate-800">
              <div className="font-bold">{isAr ? "رابط استعادة كلمة المرور" : "Forgot Password Reset"}</div>
              <input
                type="email"
                dir="ltr"
                value={forgotEmail}
                onChange={(e) => setForgotEmail(e.target.value)}
                placeholder="name@school.edu-ye.online"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono dark:bg-slate-950"
              />
              <NextActionButton variant="accent" pill onAction={handleForgotPassword} className="w-full">
                {isAr ? "إرسال رابط الاستعادة" : "Send Reset Link"}
              </NextActionButton>
            </div>
          </div>
        )}

        {tab === "theme" && (
          <div className="space-y-4 text-xs">
            <NextThemeSwitcher compact={false} />
            <div className="flex items-center justify-between border-t border-slate-200 pt-3 dark:border-slate-800">
              <span>{isAr ? "اللغة والاتجاه" : "Language & Direction"}</span>
              <button
                type="button"
                onClick={toggleLocale}
                className="rounded-lg border border-slate-300 px-3 py-1.5 font-semibold"
              >
                {isAr ? "English (LTR)" : "العربية (RTL)"}
              </button>
            </div>
            {brand.slug !== "platform" && (
              <div className="flex items-center justify-between border-t border-slate-200 pt-3 dark:border-slate-800">
                <span>{isAr ? "تفويض الاعتمادات خارج المكتب" : "Out-of-Office Delegation"}</span>
                <Link
                  href="/profile"
                  onClick={onClose}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 font-semibold hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
                >
                  {isAr ? "إدارة التفويضات (/profile)" : "Manage (/profile)"}
                </Link>
              </div>
            )}
          </div>
        )}

        <div className="mt-auto space-y-2 border-t border-slate-200 pt-4 dark:border-slate-800">
          <Link
            href="/profile"
            onClick={onClose}
            className="block w-full rounded-full border border-indigo-300 bg-indigo-50 py-2 text-center text-xs font-bold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/40 dark:bg-indigo-500/15 dark:text-indigo-200"
          >
            🔑 {isAr ? "صفحة الملف الشخصي ومفتاح الاستعادة (/profile)" : "Full Profile & Recovery Key (/profile)"}
          </Link>
          <NextActionButton variant="danger" pill onAction={handleLogout} className="w-full">
            {isAr ? "تسجيل الخروج" : "Sign Out"}
          </NextActionButton>
        </div>
      </div>
    </div>
  );
}

const PLATFORM_SLOT_TO_ASSET_TYPE: Record<
  "logo_light_url" | "logo_dark_url" | "favicon_url" | "apple_touch_icon_url",
  string
> = {
  logo_light_url: "logo-light",
  logo_dark_url: "logo-dark",
  favicon_url: "favicon",
  apple_touch_icon_url: "touch-icon",
};

export function NextPlatformBrandingPanel() {
  const { isAr, locale } = useLocale();
  const { platformBranding, updatePlatformBranding, runWithOverlay } = useNextThemeEngine();
  const [nameEn, setNameEn] = useState(platformBranding.platform_name_en);
  const [nameAr, setNameAr] = useState(platformBranding.platform_name_ar);
  const [primaryColor, setPrimaryColor] = useState("#1E3A8A");
  const [secondaryColor, setSecondaryColor] = useState("#0F766E");
  const [accentColor, setAccentColor] = useState("#D97706");
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    clientApiFetch<{
      platform_name_en?: string;
      platform_name_ar?: string;
      primary_color?: string;
      secondary_color?: string;
      accent_color?: string;
    }>("/api/v1/platform/bootstrap", { locale })
      .then((data) => {
        if (!active) return;
        if (data.platform_name_en) setNameEn(data.platform_name_en);
        if (data.platform_name_ar) setNameAr(data.platform_name_ar);
        if (data.primary_color) setPrimaryColor(data.primary_color);
        if (data.secondary_color) setSecondaryColor(data.secondary_color);
        if (data.accent_color) setAccentColor(data.accent_color);
      })
      .catch(() => {
        // Ignore bootstrap read error
      });
    return () => {
      active = false;
    };
  }, [locale]);

  async function handleSave() {
    setNotice(null);
    setErrorMsg(null);
    await runWithOverlay(
      async () => {
        try {
          await clientApiFetch("/api/v1/super-admin/platform-branding", {
            method: "PATCH",
            locale,
            body: JSON.stringify({
              platform_name_en: nameEn,
              platform_name_ar: nameAr,
              primary_color: primaryColor,
              secondary_color: secondaryColor,
              accent_color: accentColor,
            }),
          });
          updatePlatformBranding({ platform_name_en: nameEn, platform_name_ar: nameAr });
          setNotice(
            isAr
              ? "تم حفظ هوية المنصة المعزولة في قاعدة البيانات."
              : "Isolated Platform Branding saved to Control Plane.",
          );
        } catch (err: unknown) {
          setErrorMsg(err instanceof Error ? err.message : "Failed to save platform branding.");
        }
      },
      { messageEn: "Updating isolated platform branding...", messageAr: "جاري حفظ هوية المنصة المعزولة..." },
    );
  }

  async function handleAssetUpload(
    slot: "logo_light_url" | "logo_dark_url" | "favicon_url" | "apple_touch_icon_url",
    e: ChangeEvent<HTMLInputElement>,
  ) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setNotice(null);
    setErrorMsg(null);
    const form = new FormData();
    form.append("asset_type", PLATFORM_SLOT_TO_ASSET_TYPE[slot]);
    form.append("file", file);
    try {
      const res = await clientApiFetch<{ public_url?: string }>(
        "/api/v1/super-admin/platform-branding/assets",
        { method: "POST", locale, body: form },
      );
      if (res.public_url) updatePlatformBranding({ [slot]: res.public_url });
      setNotice(
        isAr
          ? `تم رفع الأصل بنجاح: ${res.public_url || slot}`
          : `Uploaded asset: ${res.public_url || slot}`,
      );
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Asset upload failed.");
    }
  }

  return (
    <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-[#111827]">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-3 dark:border-slate-800">
        <div>
          <h2 className="text-base font-bold">
            {isAr ? "هوية منصة ERP المعزولة (/media/platform/branding/)" : "Isolated ERP Platform Branding"}
          </h2>
          <p className="text-xs text-slate-500">
            {isAr
              ? "مخصصة للنطاق الجذري ولوحة Super Admin فقط ومعزولة تماماً عن شعارات المدارس."
              : "Strictly confined to root domain & /super-admin; completely isolated from school tenant logos."}
          </p>
        </div>
        <NextActionButton variant="primary" pill onAction={handleSave}>
          {isAr ? "حفظ هوية المنصة" : "Save Platform Branding"}
        </NextActionButton>
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-800">
          {errorMsg}
        </div>
      )}

      <div className="grid gap-3 md:grid-cols-2">
        <input
          id="sa-platform-brand-name-en"
          name="platform_brand_name_en"
          aria-label="Platform Name (EN)"
          type="text"
          value={nameEn}
          onChange={(e) => setNameEn(e.target.value)}
          placeholder="Platform Name (EN)"
          className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:bg-slate-950"
        />
        <input
          id="sa-platform-brand-name-ar"
          name="platform_brand_name_ar"
          aria-label="اسم المنصة (عربي)"
          type="text"
          value={nameAr}
          onChange={(e) => setNameAr(e.target.value)}
          placeholder="اسم المنصة (عربي)"
          className="rounded-lg border border-slate-300 px-3 py-2 text-xs dark:bg-slate-950"
        />
      </div>

      <div className="grid gap-3 sm:grid-cols-3 text-xs">
        <label htmlFor="sa-platform-brand-primary" className="flex items-center justify-between rounded-lg border px-3 py-2">
          <span>Primary</span>
          <input id="sa-platform-brand-primary" name="platform_primary_color" type="color" value={primaryColor} onChange={(e) => setPrimaryColor(e.target.value)} />
        </label>
        <label htmlFor="sa-platform-brand-secondary" className="flex items-center justify-between rounded-lg border px-3 py-2">
          <span>Secondary</span>
          <input id="sa-platform-brand-secondary" name="platform_secondary_color" type="color" value={secondaryColor} onChange={(e) => setSecondaryColor(e.target.value)} />
        </label>
        <label htmlFor="sa-platform-brand-accent" className="flex items-center justify-between rounded-lg border px-3 py-2">
          <span>Accent</span>
          <input id="sa-platform-brand-accent" name="platform_accent_color" type="color" value={accentColor} onChange={(e) => setAccentColor(e.target.value)} />
        </label>
      </div>

      <div className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
        {(
          [
            { slot: "logo_light_url", en: "Light Logo", ar: "شعار فاتح" },
            { slot: "logo_dark_url", en: "Dark Logo", ar: "شعار داكن" },
            { slot: "favicon_url", en: "Favicon", ar: "أيقونة المتصفح" },
            { slot: "apple_touch_icon_url", en: "Apple Touch Icon", ar: "أيقونة Apple" },
          ] as const
        ).map((item) => (
          <label
            key={item.slot}
            htmlFor={`sa-platform-brand-upload-${item.slot}`}
            className="flex cursor-pointer flex-col gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-900/60"
          >
            <span className="font-bold">{isAr ? item.ar : item.en}</span>
            <span className="truncate font-mono text-[10px] text-slate-500" dir="ltr">
              /media/platform/branding/
            </span>
            <span className="inline-flex justify-center rounded-md border border-slate-300 bg-white px-2 py-1 font-semibold dark:border-slate-700 dark:bg-slate-800">
              {isAr ? "رفع ملف" : "Upload"}
            </span>
            <input
              id={`sa-platform-brand-upload-${item.slot}`}
              name={`platform_brand_${item.slot}`}
              type="file"
              accept="image/png,image/jpeg,image/webp,image/svg+xml,image/x-icon"
              onChange={(e) => void handleAssetUpload(item.slot, e)}
              className="hidden"
            />
          </label>
        ))}
      </div>
    </section>
  );
}
