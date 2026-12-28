"use client";

import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

export type Locale = "ar" | "en";

export interface BrandThemeTokens {
  primaryColor: string;
  secondaryColor: string;
  accentColor: string;
}

export interface SchoolBranding {
  slug: string;
  institution_type?: string;
  brand_name_en: string;
  brand_name_ar: string;
  logo_light_url: string;
  logo_dark_url?: string | null;
  favicon_url: string;
  apple_touch_icon_url?: string | null;
  login_banner_url?: string | null;
  official_stamp_url?: string | null;
  principal_signature_url?: string | null;
  primary_color: string;
  secondary_color: string;
  accent_color: string;
  logo_scale_pct?: number;
  sidebar_tone_preset?: string;
  sidebar_bg_hex?: string | null;
  hide_platform_branding: boolean;
}

const DICTIONARY: Record<Locale, Record<string, string>> = {
  ar: {
    onlineAdmission: "التقديم الإلكتروني",
    portalLogin: "بوابة الدخول",
    adminDashboard: "لوحة الإدارة",
    parentPortal: "بوابة ولي الأمر والطالب",
    superAdmin: "إدارة المنصة",
    switchLang: "English",
    admissionsOpenBanner: "باب القبول والتسجيل مفتوح للعام الدراسي الجديد",
    applyNow: "قدّم طلب التحاق الآن",
    loginSubtitle: "سجّل الدخول بحساب المؤسسة للوصول إلى البوابة التعليمية",
    emailOrUsername: "البريد الإلكتروني أو اسم المستخدم",
    password: "كلمة المرور",
    signIn: "تسجيل الدخول",
    forgotPassword: "نسيت كلمة المرور؟",
    submitApplication: "إرسال طلب الالتحاق",
    trackApplication: "تتبع حالة الطلب",
    downloadReportCard: "تحميل كشف الدرجات PDF",
    uploadTransferSlip: "رفع إيصال الحوالة البنكية",
    saveChanges: "حفظ التغييرات",
    triggerBackup: "إنشاء نسخة احتياطية مشفرة",
    poweredBy: "مدعوم بواسطة سحابة التعليم المؤسسي (EduCloud ERP)",
  },
  en: {
    onlineAdmission: "Online Admission",
    portalLogin: "ERP Portal Login",
    adminDashboard: "Admin Dashboard",
    parentPortal: "Parent & Student Portal",
    superAdmin: "Super Admin",
    switchLang: "العربية",
    admissionsOpenBanner: "Admissions Open for the New Academic Year",
    applyNow: "Apply Now",
    loginSubtitle: "Sign in with your institutional account to access your ERP workspace",
    emailOrUsername: "Email or Username",
    password: "Password",
    signIn: "Sign In",
    forgotPassword: "Forgot password?",
    submitApplication: "Submit Admission Application",
    trackApplication: "Track Application Status",
    downloadReportCard: "Download Report Card PDF",
    uploadTransferSlip: "Upload Bank Transfer Slip",
    saveChanges: "Save Changes",
    triggerBackup: "Create Encrypted Backup",
    poweredBy: "Powered by EduCloud ERP",
  },
};

const HEX_COLOR_RE = /^#[0-9A-Fa-f]{6}$/;

export function sanitizeHexColor(value: string | undefined | null, fallback: string): string {
  if (value && HEX_COLOR_RE.test(value.trim())) {
    return value.trim();
  }
  return fallback;
}

interface LocaleContextValue {
  locale: Locale;
  dir: "rtl" | "ltr";
  isAr: boolean;
  brand: SchoolBranding;
  setLocale: (next: Locale) => void;
  toggleLocale: () => void;
  updateBrandTheme: (tokens: Partial<BrandThemeTokens>) => void;
  updateBrandMeta: (patch: Partial<SchoolBranding>) => void;
  t: (key: string) => string;
}

const LocaleContext = createContext<LocaleContextValue | null>(null);

export function LocaleProvider({
  initialLocale,
  initialBrand,
  children,
}: {
  initialLocale: Locale;
  initialBrand: SchoolBranding;
  children: React.ReactNode;
}) {
  const [locale, setLocaleState] = useState<Locale>(initialLocale);
  const [brand, setBrand] = useState<SchoolBranding>(initialBrand);

  const dir: "rtl" | "ltr" = locale === "ar" ? "rtl" : "ltr";

  useEffect(() => {
    document.documentElement.lang = locale;
    document.documentElement.dir = dir;
    document.cookie = `eduerp_locale=${locale}; path=/; max-age=31536000; SameSite=Lax`;
  }, [locale, dir]);

  useEffect(() => {
    const root = document.documentElement.style;
    root.setProperty("--brand-primary", sanitizeHexColor(brand.primary_color, "#3730A3"));
    root.setProperty("--brand-secondary", sanitizeHexColor(brand.secondary_color, "#0D9488"));
    root.setProperty("--brand-accent", sanitizeHexColor(brand.accent_color, "#6366F1"));
    const scaleNum = Number(brand.logo_scale_pct ?? 100);
    const clampedScale = Number.isFinite(scaleNum) ? Math.min(150, Math.max(50, scaleNum)) : 100;
    root.setProperty("--logo-scale", String(clampedScale / 100));
    if (brand.sidebar_bg_hex && HEX_COLOR_RE.test(brand.sidebar_bg_hex.trim())) {
      root.setProperty("--sidebar-bg-tone", brand.sidebar_bg_hex.trim());
    } else {
      root.removeProperty("--sidebar-bg-tone");
    }
  }, [
    brand.primary_color,
    brand.secondary_color,
    brand.accent_color,
    brand.logo_scale_pct,
    brand.sidebar_bg_hex,
  ]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    if (window.location.pathname.startsWith("/super-admin")) return;
    const titleName = locale === "ar" ? brand.brand_name_ar : brand.brand_name_en;
    if (titleName && titleName.trim()) {
      document.title = titleName.trim();
    }
  }, [locale, brand.brand_name_ar, brand.brand_name_en]);

  useEffect(() => {
    if (typeof document === "undefined" || typeof window === "undefined") return;
    if (window.location.pathname.startsWith("/super-admin") || brand.slug === "platform") return;

    const isPlaceholder = (u?: string | null) => {
      if (!u) return true;
      const clean = u.trim().toLowerCase();
      return (
        !clean ||
        clean.endsWith("/default-favicon.svg") ||
        clean.endsWith("/default-school-logo.svg") ||
        clean.endsWith("/favicon.svg") ||
        clean.endsWith("/logo-light.svg") ||
        clean === "/favicon.ico" ||
        clean === "/brand/eduerp-logo.png" ||
        clean === "/brand/eduerp-logo-128.png"
      );
    };

    const targetIcon = !isPlaceholder(brand.favicon_url)
      ? brand.favicon_url
      : !isPlaceholder(brand.logo_light_url)
        ? brand.logo_light_url
        : null;

    if (!targetIcon) return;

    const upsertLink = (rel: string, href: string) => {
      let el = document.querySelector<HTMLLinkElement>(`link[rel="${rel}"]`);
      if (!el) {
        el = document.createElement("link");
        el.rel = rel;
        document.head.appendChild(el);
      }
      if (el.getAttribute("href") !== href) {
        el.href = href;
      }
    };

    upsertLink("icon", targetIcon);
    upsertLink("shortcut icon", targetIcon);
    const appleHref =
      brand.apple_touch_icon_url && !isPlaceholder(brand.apple_touch_icon_url)
        ? brand.apple_touch_icon_url
        : targetIcon;
    upsertLink("apple-touch-icon", appleHref);
  }, [brand.slug, brand.favicon_url, brand.logo_light_url, brand.apple_touch_icon_url]);

  const setLocale = useCallback((next: Locale) => setLocaleState(next), []);
  const toggleLocale = useCallback(
    () => setLocaleState((prev) => (prev === "ar" ? "en" : "ar")),
    [],
  );
  const updateBrandTheme = useCallback((tokens: Partial<BrandThemeTokens>) => {
    setBrand((prev) => {
      const nextPrimary = sanitizeHexColor(tokens.primaryColor ?? prev.primary_color, prev.primary_color);
      const nextSecondary = sanitizeHexColor(tokens.secondaryColor ?? prev.secondary_color, prev.secondary_color);
      const nextAccent = sanitizeHexColor(tokens.accentColor ?? prev.accent_color, prev.accent_color);
      if (
        prev.primary_color === nextPrimary &&
        prev.secondary_color === nextSecondary &&
        prev.accent_color === nextAccent
      ) {
        return prev;
      }
      return {
        ...prev,
        primary_color: nextPrimary,
        secondary_color: nextSecondary,
        accent_color: nextAccent,
      };
    });
  }, []);

  const updateBrandMeta = useCallback((patch: Partial<SchoolBranding>) => {
    setBrand((prev) => {
      const keys = Object.keys(patch) as Array<keyof SchoolBranding>;
      const changed = keys.some((k) => prev[k] !== patch[k]);
      return changed ? { ...prev, ...patch } : prev;
    });
  }, []);

  const translate = useCallback(
    (key: string) => DICTIONARY[locale][key] ?? key,
    [locale],
  );

  const value = useMemo<LocaleContextValue>(
    () => ({
      locale,
      dir,
      isAr: locale === "ar",
      brand,
      setLocale,
      toggleLocale,
      updateBrandTheme,
      updateBrandMeta,
      t: translate,
    }),
    [locale, dir, brand, setLocale, toggleLocale, updateBrandTheme, updateBrandMeta, translate],
  );

  return React.createElement(LocaleContext.Provider, { value }, children);
}

export function useLocale(): LocaleContextValue {
  const ctx = useContext(LocaleContext);
  if (!ctx) {
    throw new Error("useLocale must be used inside LocaleProvider.");
  }
  return ctx;
}
